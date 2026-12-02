"""주간보고 → 일봄 프로젝트 기록.

주간보고 프로젝트마다 같은 이름(또는 projects.ilbom_project에 적은 이름)의 일봄 프로젝트가 있고,
직원의 주간보고는 그 프로젝트의 「메일과 기록」에 종류 「주간보고」(kind=weekly) 원문 노트로 남는다.
- 처음 한 번: migrate()가 지금까지의 보고·종합보고·프로젝트 정보를 옮긴다(없는 일봄 프로젝트는 만든다).
- 그 뒤: 보고를 제출하면 sync_later()가 같은 노트를 새로 쓴다(직원·주차마다 노트 하나, 다시 제출하면 덮어씀).
결정 후보는 만들지 않는다(보고는 이미 사람이 정리한 글이라 검토 대기에 쌓지 않는다).
"""
import datetime as dt
import json
import logging
from pathlib import Path

from .reports import KEYS, LABELS

log = logging.getLogger('weeknote.weekly_bridge')
STATE = {'draft': '임시 저장', 'submitted': '제출', 'changes': '수정 요청'}


def target(project):
    """주간보고 프로젝트 → 일봄 프로젝트 이름."""
    return (project['ilbom_project'] if 'ilbom_project' in project.keys() else '') or project['name']


def _lines(sections):
    out = []
    for key, label in zip(KEYS, LABELS):
        sec = next((s for s in sections if s.get('key') == key), None) or {}
        items = sec.get('items') or []
        if not items: continue
        out.append(f'■ {label}')
        for it in items:
            dates = ', '.join(it.get('dates') or [])
            who = f" ({it['author']})" if it.get('author') else ''
            out.append(f"• {it.get('title') or '(제목 없음)'}{who}" + (f'  〔{dates}〕' if dates else ''))
            out += [f'   - {d.lstrip("-•· ").strip()}' for d in (it.get('details') or []) if str(d).strip()]
        out.append('')
    return out


def report_note(project, report, author):
    """(노트 이름, meta, 본문). 직원·주차마다 하나."""
    sections = json.loads(report['sections'] or '[]')
    lines = _lines(sections)
    if not lines: return None
    who = author.get('name') or '직원'
    state = STATE.get(report['state'], report['state'])
    subject = f"{report['week']} 주 · {who}"   # 종류(주간보고)는 목록에 따로 나온다
    head = [f"주간보고 「{project['name']}」 · {who}" + (f" ({author.get('team')} {author.get('rank') or ''})".rstrip() if author.get('team') else '')
            + f" · {state}" + (f" · 제출 {report['submitted'][:16].replace('T', ' ')}" if report['submitted'] else ''), '']
    meta = {'type': 'source', 'kind': 'weekly', 'subject': subject, 'from': who, 'to': None, 'cc': None,
            'received': f"{report['week']}T00:00:00", 'attachments': [], 'weekly_report': report['id'], 'state': report['state']}
    return f"weekly-{report['week']}-{report['user_id']}", meta, f'# {subject}\n\n' + '\n'.join(head + lines) + '\n'


def summary_note(project, summary):
    lines = _lines(json.loads(summary['sections'] or '[]'))
    if not lines: return None
    subject = f"{summary['week']} 주 종합보고 (제{summary['number']}호)"
    meta = {'type': 'source', 'kind': 'weekly', 'subject': subject, 'from': '종합보고', 'to': None, 'cc': None,
            'received': f"{summary['week']}T00:00:00", 'attachments': [], 'weekly_summary': summary['id']}
    return f"weekly-summary-{summary['week']}", meta, f'# {subject}\n\n주간보고 「{project["name"]}」 종합보고 · {STATE.get(summary["state"], summary["state"])}\n\n' + '\n'.join(lines) + '\n'


def info_note(c, project):
    members = [r['name'] for r in c.execute('SELECT u.name FROM members m JOIN users u ON u.id=m.user_id WHERE m.project_id=? ORDER BY u.name', (project['id'],))]
    rows = [('설명', (project['description'] or '').replace('\n', ' / ')), ('부서', project['department']), ('책임자', project['owner_name']),
            ('기간', ' ~ '.join(x for x in (project['start_date'], project['end_date']) if x)), ('보고 대상', ', '.join(members))]
    subject = '프로젝트 정보(주간보고에서 옮김)'
    body = f'# {subject}\n\n주간보고 「{project["name"]}」에서 옮긴 정보\n\n' + '\n'.join(f'• {k}: {v}' for k, v in rows if v) + '\n'
    meta = {'type': 'source', 'kind': 'weekly', 'subject': subject, 'from': '주간보고', 'to': None, 'cc': None,
            'received': (project['created'] or '')[:10] + 'T00:00:00', 'attachments': []}
    return 'weekly-project-info', meta, body


def _ilbom(runtime, name, create):
    """일봄 프로젝트(vault Project). 없으면 만든다(create)."""
    w = runtime.activate()
    w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
    names = {p['name'] for p in w.core.all_projects(w.CFG)}
    if name not in names:
        if not create: return w, None
        w.core.create_project(w.CFG, name)
    from gailab_automation.domain.vault import Project
    return w, Project(Path(w.CFG['vault_dir']), name, {})


def _put(p, note, today):
    if not note: return False
    name, meta, body = note
    existed = p.path('sources', name).exists()
    p.put('sources', name, meta, body)
    p.log(f"주간보고 {'고침' if existed else '옮김'}: {meta['subject']}", today)
    return True


def snapshot(c, report_id):
    """제출 요청 안에서 읽어 두는 값(보고·프로젝트·작성자). 일봄 쓰기는 DB 없이 이것만 쓴다."""
    r = c.execute('SELECT * FROM reports WHERE id=?', (report_id,)).fetchone()
    if not r: return None
    project = c.execute('SELECT * FROM projects WHERE id=?', (r['project_id'],)).fetchone()
    author = json.loads(r['author_snapshot'] or '{}') or dict(c.execute('SELECT name,team,rank FROM users WHERE id=?', (r['user_id'],)).fetchone() or {})
    return dict(project), dict(r), author


def write_snapshot(runtime, snap):
    """보고 하나를 일봄 기록에 쓴다(제출·다시 제출 때). DB를 잡지 않는다. 실패해도 주간보고 제출은 그대로."""
    if not snap: return False
    project, report, author = snap
    try:
        w = runtime.activate()
        with w.LOCK:
            w, p = _ilbom(runtime, target(project), create=True)
            return _put(p, report_note(project, report, author), dt.date.today())
    except Exception:
        log.exception('주간보고 → 일봄 기록 실패 (report %s)', report.get('id'))
        return False


_last = None


def sync_later(c, runtime, report_id):
    """제출 요청 안에서 부른다: 값만 읽고, 일봄 쓰기는 따로 도는 스레드에서(요청의 DB 거래와 일봄 잠금을 함께 잡지 않게)."""
    global _last
    import threading
    snap = snapshot(c, report_id)
    _last = threading.Thread(target=write_snapshot, args=(runtime, snap), daemon=True, name='weekly-to-ilbom')
    _last.start()
    return _last


def wait(timeout=10):
    """시험용: 마지막으로 시작한 일봄 쓰기가 끝날 때까지 기다린다."""
    if _last: _last.join(timeout)


def migrate(c, runtime, mapping=None):
    """지금까지의 주간보고를 일봄 프로젝트로 옮긴다. mapping: {주간보고 프로젝트 이름: 일봄 프로젝트 이름}. 여러 번 해도 같은 결과."""
    mapping = mapping or {}
    for old, new in mapping.items():
        c.execute('UPDATE projects SET ilbom_project=? WHERE name=?', (new, old))
    done = []
    w = runtime.activate()
    with w.LOCK:
        for project in c.execute('SELECT * FROM projects ORDER BY id').fetchall():
            name = target(project)
            w, p = _ilbom(runtime, name, create=True)
            today = dt.date.today()
            n = int(_put(p, info_note(c, project), today))
            for r in c.execute('SELECT * FROM reports WHERE project_id=? ORDER BY week,user_id', (project['id'],)).fetchall():
                author = json.loads(r['author_snapshot'] or '{}') or {}
                if not author:
                    u = c.execute('SELECT name,team,rank FROM users WHERE id=?', (r['user_id'],)).fetchone()
                    author = dict(u) if u else {}
                n += int(_put(p, report_note(project, r, author), today))
            for s in c.execute('SELECT * FROM summaries WHERE project_id=?', (project['id'],)).fetchall():
                n += int(_put(p, summary_note(project, s), today))
            done.append({'weekly': project['name'], 'ilbom': name, 'notes': n})
    return done
