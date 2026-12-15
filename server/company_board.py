"""회사 전체 현황판: 대표(와 관리자)가 모든 프로젝트를 한 화면에서 본다(3.2.0).

- 프로젝트마다 진행률, 기한 지난 작업, 이번 주 마감, 검토 대기 변경, 이번 주 주간보고 제출 수와 이슈.
- 사람마다 기한 지난 작업·이번 주 마감·이번 주 안 낸 보고.
- 화면(automation/companyboard.js)과 대화 도구(work_company_board)가 같은 값을 쓴다.
읽기만 한다. DB 거래를 닫은 뒤에 일봄 노트를 읽는다(server/today.py와 같은 방식).
"""
import datetime as dt
from pathlib import Path

from fastapi import HTTPException, Request

from .automation_tools import tool
from .db import connection
from .reporting import reporting_data
from .reports import current_week
from .roles import sees_all
from .security import authenticate

TOP = 3          # 프로젝트마다 보여 줄 작업·후보·이슈 수
STATUS_LABEL = {'active': '진행 중', 'paused': '중단', 'done': '완료'}


def _owners(m):
    return [o.strip() for o in str(m.get('owner') or '').replace('/', ',').split(',') if o.strip()]


def _due(m):
    try:
        return dt.date.fromisoformat(str(m.get('due'))[:10])
    except ValueError:
        return None


def _vault(runtime, today):
    """일봄 노트에서 프로젝트별 작업·검토 대기. {이름: {...}}"""
    runtime.activate()
    from gailab_automation.domain.vault import DELETED, Project, project_status, project_role
    from gailab_automation.domain.core import task_progress
    vault = Path(runtime.root) / 'vault'; out = {}
    if not vault.is_dir():
        return out
    week_end = today + dt.timedelta(days=6 - today.weekday())
    # 프로젝트 목록(core.vault_project_dirs)과 같은 기준: log.md나 결정·작업 폴더가 있어야 프로젝트예요.
    # 00_현황처럼 자동으로 만드는 폴더를 프로젝트로 세지 않으려고요.
    for d in sorted(x for x in vault.iterdir() if x.is_dir() and not x.name.startswith('.')
                    and ((x / 'log.md').exists() or (x / 'decisions').is_dir() or (x / 'tasks').is_dir())):
        try:
            status = project_status(d)
            if status == DELETED:
                out[d.name] = {'status': 'deleted'}   # 주간보고 쪽에 같은 이름이 남아 있어도 현황에서 빼려고 표시만 해 둬요
                continue
            p = Project(vault, d.name, {}); tasks = p.tasks(); pending = p.pending()
        except Exception:
            continue
        progress, overdue, soon, next_due = [], [], [], None
        for tid, m in tasks.items():
            if not m.get('rolled'):
                progress.append(task_progress(m))   # 상위 작업은 하위에서 계산한 값이라 평균에서 뺀다
            if m.get('status') == 'done' or m.get('rolled'):
                continue
            due = _due(m)
            if not due:
                continue
            row = {'id': tid, 'name': str(m.get('name') or tid), 'owner': ', '.join(_owners(m)), 'due': due.isoformat()}
            if due < today:
                overdue.append(row)
            elif due <= week_end:
                soon.append(row)
            if due >= today and (next_due is None or due < next_due):
                next_due = due
        overdue.sort(key=lambda r: r['due']); soon.sort(key=lambda r: r['due'])
        out[d.name] = {'status': status, 'role': project_role(d),
                       'progress': round(sum(progress) / len(progress) * 100) if progress else None,
                       'tasks': len(tasks), 'overdue': overdue, 'soon': soon,
                       'next_due': next_due.isoformat() if next_due else None,
                       'pending': [str(m.get('title') or m.get('topic') or n) for n, m, _ in pending]}
    return out


def _weekly(c, user, week):
    """주간보고 프로젝트별 이번 주 제출·미제출·이슈. 키는 이어진 일봄 프로젝트 이름."""
    link = {r['id']: r['ilbom'] for r in c.execute("SELECT id,COALESCE(NULLIF(ilbom_project,''),name) ilbom FROM projects")}
    data = reporting_data(c, user, week)
    out = {}
    for t in data['targets']:
        if not t['visible']:
            continue
        w = out.setdefault(link.get(t['project_id'], t['project_name']), {'submitted': 0, 'targets': 0, 'missing': [], 'issues': []})
        w['targets'] += 1
        if t['state'] == 'submitted':
            w['submitted'] += 1
        else:
            w['missing'].append(t['name'])
    for r in data['reports']:
        w = out.get(link.get(r['project_id'], r['project_name']))
        if w is None:
            continue
        for s in r['sections']:
            if s.get('key') != 'issues':
                continue
            for item in s.get('items') or []:
                text = str(item.get('title') or '').strip()
                if text:
                    w['issues'].append({'text': text, 'by': r['name']})
    return out


def _risk(p):
    if p['overdue_n'] or (p['weekly'] and p['weekly']['issues']):
        return 'high'
    if p['pending_n'] or p['soon_n'] or (p['weekly'] and p['weekly']['missing']):
        return 'mid'
    return 'ok'


def build(vault, weekly, today, week):
    projects, people = [], {}
    for name in sorted(set(vault) | set(weekly)):
        if (vault.get(name) or {}).get('status') == 'deleted':
            continue
        v = vault.get(name) or {'status': 'active', 'role': '', 'progress': None, 'tasks': 0, 'overdue': [], 'soon': [], 'next_due': None, 'pending': []}
        w = weekly.get(name)
        p = {'name': name, 'status': v['status'], 'status_label': STATUS_LABEL.get(v['status'], '진행 중'), 'role': v['role'],
             'progress': v['progress'], 'tasks': v['tasks'], 'next_due': v['next_due'],
             'overdue_n': len(v['overdue']), 'overdue': v['overdue'][:TOP],
             'soon_n': len(v['soon']), 'soon': v['soon'][:TOP],
             'pending_n': len(v['pending']), 'pending': v['pending'][:TOP],
             'weekly': ({**w, 'issues': w['issues'][:TOP], 'issues_n': len(w['issues'])} if w else None)}
        p['risk'] = _risk({**p, 'weekly': w})
        projects.append(p)
        if v['status'] != 'active':
            continue
        for kind in ('overdue', 'soon'):
            for t in v[kind]:
                for o in (t['owner'].split(', ') if t['owner'] else []):
                    people.setdefault(o, {'name': o, 'overdue': 0, 'soon': 0, 'missing': 0})[kind] += 1
        for n in (w or {}).get('missing', []):
            people.setdefault(n, {'name': n, 'overdue': 0, 'soon': 0, 'missing': 0})['missing'] += 1
    order = {'high': 0, 'mid': 1, 'ok': 2}
    active = [p for p in projects if p['status'] == 'active']
    active.sort(key=lambda p: (order[p['risk']], -p['overdue_n'], -p['pending_n'], p['name']))
    others = [p for p in projects if p['status'] != 'active']
    totals = {'active': len(active), 'paused': sum(p['status'] == 'paused' for p in others), 'done': sum(p['status'] == 'done' for p in others),
              'overdue': sum(p['overdue_n'] for p in active), 'soon': sum(p['soon_n'] for p in active), 'pending': sum(p['pending_n'] for p in active),
              'submitted': sum((p['weekly'] or {}).get('submitted', 0) for p in active), 'targets': sum((p['weekly'] or {}).get('targets', 0) for p in active),
              'issues': sum((p['weekly'] or {}).get('issues_n', 0) for p in active), 'risky': sum(p['risk'] == 'high' for p in active)}
    people_list = sorted(people.values(), key=lambda x: (-x['overdue'], -x['missing'], -x['soon'], x['name']))
    return {'today': today.isoformat(), 'week': week, 'totals': totals, 'projects': active, 'others': others, 'people': people_list}


def board(db_path, runtime, user, today=None):
    today = today or dt.date.today(); week = current_week()
    with connection(db_path) as c:
        if not sees_all(user):
            raise HTTPException(403, '회사 전체 현황은 대표와 관리자만 볼 수 있어요.')
        weekly = _weekly(c, user, week)
    vault = _vault(runtime, today) if runtime is not None else {}
    return build(vault, weekly, today, week)


def mount_company_board(app, db_path):
    @app.get('/api/company-board')
    def company_board(request: Request):
        with connection(db_path) as c:
            u = authenticate(c, request)
        return board(db_path, getattr(app.state, 'automation', None), u)


@tool('work_company_board', '회사 전체 현황(대표·관리자 전용): 진행 중인 모든 프로젝트의 진행률·기한 지난 작업·이번 주 마감·검토 대기 변경·이번 주 주간보고 제출과 이슈, '
      '사람별 기한 지난 작업·안 낸 보고를 한 번에 봅니다. 「전체 현황」「요즘 회사 어때?」「위험한 프로젝트」「누가 밀렸어?」처럼 회사 전체를 물으면 부릅니다. '
      '답은 위험한 프로젝트(risk=high)부터 짧게 정리하고, 자세한 화면은 [회사 전체 현황](ilbom:board) 링크로 안내합니다.', lead=True)
def company_board_tool(ctx, a):
    path = ctx.services.get('db_path')
    if not path:
        raise HTTPException(503, '현황을 읽을 수 없어요.')
    return board(path, ctx.runtime, ctx.user)
