"""주간보고 쓰기를 돕는 후보(docs/ux-improvement.md 2순위 B).

GET /api/projects/{pid}/hints?week=YYYY-MM-DD 가 돌려주는 것:
- plan: 지난주 내 보고의 「다음 주 계획」 → 이번 주 「수행 업무」 후보
- tasks: 이번 주에 바뀐 일봄 작업(진행률·상태 이력). 내가 담당이거나 내가 바꾼 것만.
  완료된 작업은 「수행 업무」, 나머지는 「진행 중인 업무」 후보.
- records: 이번 주에 일봄 프로젝트에 들어온 기록(메일·회의록 등, 주간보고 원문 제외) → 「기타 업무」 후보(기본은 안 고름)
일봄 노트는 잠금 없이 읽기만 하고, DB 거래를 닫은 뒤에 읽는다.
"""
import datetime as dt
import json
import re
from pathlib import Path

from fastapi import Request

from .db import connection
from .reports import project_for, week_value
from .security import authenticate
from .weekly_bridge import target

LOG = re.compile(r'^- (\d{4}-\d{2}-\d{2}) (진행률|상태) (.+?) by (.+?)(?:\s|$)')
STATUS = {'todo': '시작 전', 'in_progress': '진행 중', 'done': '완료'}
KINDS = {'mail': '메일', 'meeting': '회의록', 'call': '통화', 'kakao': '카카오톡', 'note': '메모'}


def _plan(c, pid, user_id, week):
    prev = (dt.date.fromisoformat(week) - dt.timedelta(days=7)).isoformat()
    r = c.execute("SELECT sections FROM reports WHERE project_id=? AND user_id=? AND week=? AND state!='deleted'", (pid, user_id, prev)).fetchone()
    if not r: return prev, []
    try: sections = json.loads(r['sections'] or '[]')
    except ValueError: return prev, []
    nxt = next((s for s in sections if s.get('key') == 'next'), None) or {}
    return prev, [{'section': 'done', 'title': it.get('title') or '', 'details': list(it.get('details') or [])}
                  for it in nxt.get('items') or [] if (it.get('title') or it.get('details'))]


def _status_text(change):
    return re.sub(r'\b(todo|in_progress|done)\b', lambda m: STATUS[m[1]], change)


def _vault(runtime, name, me, week):
    if runtime is None: return [], []
    runtime.activate()
    from gailab_automation.domain.vault import DELETED, Project, project_status
    d = Path(runtime.root) / 'vault' / name
    if not d.is_dir():
        return [], []
    try:
        if project_status(d) == DELETED: return [], []
        p = Project(d.parent, name, {})
        task_notes, source_notes = p.notes('tasks'), p.notes('sources')
    except Exception:
        return [], []
    start = dt.date.fromisoformat(week); end = start + dt.timedelta(days=6)
    tasks = []
    for tid, m, body in task_notes:
        owners = [o.strip() for o in str(m.get('owner') or '').replace('/', ',').split(',') if o.strip()]
        lines = []
        for line in body.splitlines():
            g = LOG.match(line.strip())
            if not g: continue
            try: day = dt.date.fromisoformat(g[1])
            except ValueError: continue
            if start <= day <= end: lines.append((g[1], g[2], g[3].strip(), g[4].strip()))
        if not lines or not (me in owners or any(by == me for *_, by in lines)): continue
        done = m.get('status') == 'done'
        details = list(dict.fromkeys(f'{kind} {_status_text(change)}' for _, kind, change, _ in lines))
        tasks.append({'section': 'done' if done else 'progress', 'title': str(m.get('name') or tid), 'task': tid,
                      'details': details[-4:], 'dates': sorted({d for d, *_ in lines})})
    records = []
    for sid, m, body in source_notes:
        kind = m.get('kind') or ''
        if kind in ('weekly', 'sow'): continue
        day = str(m.get('received') or '')[:10]
        if not (start.isoformat() <= day <= end.isoformat()): continue
        subject = str(m.get('subject') or '').strip() or (body.strip().splitlines() or [''])[0].lstrip('# ').strip()[:60] or sid
        records.append({'section': 'other', 'title': f"{KINDS.get(kind, '기록')} · {subject}"[:100], 'details': [], 'dates': [day]})
    tasks.sort(key=lambda x: (x['section'] != 'done', x['dates'][0]))
    records.sort(key=lambda x: x['dates'][0])
    return tasks[:20], records[:12]


def mount_weekly_hints(app, db_path):
    @app.get('/api/projects/{pid}/hints')
    def weekly_hints(pid: int, week: str, request: Request):
        with connection(db_path) as c:
            u = authenticate(c, request)
            week = week_value(week)
            p = project_for(c, pid, u)
            prev, plan = _plan(c, pid, u['id'], week)
        name = target(p)
        tasks, records = _vault(getattr(app.state, 'automation', None), name, u['name'], week)
        return {'week': week, 'prev_week': prev, 'ilbom': name, 'plan': plan, 'tasks': tasks, 'records': records}
