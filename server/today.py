"""처음 화면의 「오늘 할 일」과 프로젝트 요약(docs/ux-improvement.md 2순위 A).

- 직원: 내 작업 중 기한 지남·이번 주 마감(일봄 노트의 담당), 이번 주 주간보고를 아직 내지 않은 프로젝트, 수정 요청.
- 관리자: 위에 더해 프로젝트별 검토 대기, 가입 승인 대기, 이번 주 주간보고 미제출 수.
- 프로젝트마다: 진행률(작업 평균), 다음 마감, 검토 대기 수 → 처음 화면 프로젝트 목록 칸.
일봄 노트는 잠금 없이 읽기만 하고, DB 거래를 닫은 뒤에 읽는다.
"""
import datetime as dt
from pathlib import Path

from fastapi import Request

from .db import connection
from .reports import current_week
from .security import authenticate


def _weekly(c, user):
    week = current_week(); out = []
    rows = c.execute("SELECT p.id,p.name,COALESCE(NULLIF(p.ilbom_project,''),p.name) ilbom,r.state FROM members m JOIN projects p ON p.id=m.project_id "
                     "LEFT JOIN reports r ON r.project_id=p.id AND r.user_id=m.user_id AND r.week=? WHERE m.user_id=? AND p.status='active' ORDER BY p.name",
                     (week, user['id'])).fetchall()
    for r in rows:
        if r['state'] == 'submitted': continue
        out.append({'project_id': r['id'], 'project': r['name'], 'ilbom': r['ilbom'], 'state': {'draft': '임시 저장', 'changes': '수정 요청'}.get(r['state'], '작성 전')})
    return week, out


def _admin(c):
    week = current_week()
    signups = c.execute('SELECT COUNT(*) FROM users WHERE pending=1').fetchone()[0]
    missing = []
    for p in c.execute("SELECT id,name FROM projects WHERE status='active' ORDER BY name").fetchall():
        members = c.execute('SELECT COUNT(*) FROM members m JOIN users u ON u.id=m.user_id WHERE m.project_id=? AND u.active=1', (p['id'],)).fetchone()[0]
        done = c.execute("SELECT COUNT(*) FROM reports WHERE project_id=? AND week=? AND state='submitted'", (p['id'], week)).fetchone()[0]
        if members > done: missing.append({'project_id': p['id'], 'project': p['name'], 'missing': members - done, 'members': members})
    resets = c.execute('SELECT COUNT(*) FROM recovery_requests r JOIN users u ON u.id=r.user_id WHERE u.active=1').fetchone()[0]   # 회사 밖 비밀번호 초기화 요청
    return {'signups': signups, 'resets': resets, 'missing': missing}


def _vault(runtime, name, today):
    """(내 작업 목록, 프로젝트 요약)."""
    w = runtime.activate()
    from gailab_automation.domain.vault import DELETED, Project, project_status
    from gailab_automation.domain.core import task_progress
    vault = Path(runtime.root) / 'vault'; mine, projects = [], {}
    if not vault.is_dir(): return mine, projects
    week_end = today + dt.timedelta(days=6 - today.weekday())
    for d in sorted(x for x in vault.iterdir() if x.is_dir() and not x.name.startswith('.')):
        try:
            if project_status(d) == DELETED: continue
            p = Project(vault, d.name, {}); tasks = p.tasks(); pending = len(p.pending())
        except Exception:
            continue
        open_due, progress = [], []
        for tid, m in tasks.items():
            if not m.get('rolled'): progress.append(task_progress(m))   # 상위 작업은 하위에서 계산한 값이라 평균에서 뺀다
            if m.get('status') == 'done': continue
            try: due = dt.date.fromisoformat(str(m.get('due'))[:10])
            except ValueError: due = None
            if due: open_due.append(due)
            owners = [o.strip() for o in str(m.get('owner') or '').replace('/', ',').split(',') if o.strip()]
            if name and name in owners and due and due <= week_end:
                mine.append({'project': d.name, 'id': tid, 'name': str(m.get('name') or tid), 'due': due.isoformat(), 'state': 'overdue' if due < today else 'soon'})
        projects[d.name] = {'progress': round(sum(progress) / len(progress) * 100) if progress else None,
                            'next_due': min((x for x in open_due if x >= today), default=None), 'overdue': sum(1 for x in open_due if x < today), 'pending': pending}
        if projects[d.name]['next_due']: projects[d.name]['next_due'] = projects[d.name]['next_due'].isoformat()
    mine.sort(key=lambda x: (x['state'] != 'overdue', x['due']))
    return mine, projects


def mount_today(app, db_path):
    @app.get('/api/manual')
    def manual_text(request: Request):
        """왼쪽 메뉴 맨 아래 「사용 설명서」: 메뉴얼.md 전문(로그인한 사람만). 화면이 대화창과 같은 마크다운 그리기로 보여 준다."""
        with connection(db_path) as c:
            authenticate(c, request)
        runtime = getattr(app.state, 'automation', None)
        from gailab_automation.assistant import manual
        path = manual.manual_path(runtime.root if runtime is not None else None)
        return {'text': path.read_text(encoding='utf-8') if path and path.is_file() else ''}

    @app.get('/api/today')
    def today_view(request: Request):
        with connection(db_path) as c:
            u = authenticate(c, request); week, weekly = _weekly(c, u)
            admin = _admin(c) if u['role'] == 'admin' else None   # 대표는 같은 내용을 홈 맨 위 「회사 전체 현황」(server/company_board.py)에서 본다
        runtime = getattr(app.state, 'automation', None)
        mine, projects = _vault(runtime, u['name'], dt.date.today()) if runtime is not None else ([], {})
        return {'week': week, 'mine': mine[:12], 'weekly': weekly, 'admin': admin, 'projects': projects,
                'pending_total': sum(p['pending'] for p in projects.values()) if admin is not None else None}
