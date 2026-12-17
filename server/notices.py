"""PC 동그라미 알림: 마지막으로 대화창을 연 뒤 새로 생긴 일의 수와 목록.

- 새 메일: 일봄 프로젝트 「메일과 기록」에 들어온 메일(메일 자동 가져오기·자료 넣기). 노트 파일이 생긴 시각으로 센다.
- 검토 대기: 새로 쌓인 변경 후보(inbox, status pending).
- 맡긴 일: 내 에이전트에게 맡긴 일이 끝났거나(done) 실패함(error).
- 주간보고: 관리자가 내 보고에 수정 요청을 남김.
- 가입 승인 대기: 관리자에게만, 새 가입 신청.
연결 프로그램(2.8.0~)이 연결 키로 1분마다 읽고(GET /api/connector/notices), 대화창을 열면 「봤음」으로 표시한다(POST …/seen).
처음 읽을 때는 그때를 「봤음」으로 두어 쌓여 있던 옛 일이 한꺼번에 뜨지 않게 한다.
"""
import time
from pathlib import Path

from fastapi import HTTPException, Request

from .db import connection
from .security import authenticate

TABLE = 'CREATE TABLE IF NOT EXISTS notice_seen(user_id INTEGER PRIMARY KEY, seen REAL NOT NULL)'
# 관리자가 보낸 안내(예: 연결 프로그램 업데이트). 직원의 알림 목록에 한 번 뜬다.
ADMIN_TABLE = 'CREATE TABLE IF NOT EXISTS admin_notices(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, label TEXT NOT NULL, title TEXT NOT NULL, created REAL NOT NULL)'


def add_admin_notice(c, user_id, kind, label, title):
    c.execute(ADMIN_TABLE)
    c.execute('INSERT INTO admin_notices(user_id,kind,label,title,created) VALUES(?,?,?,?,?)', (user_id, kind, label, title, time.time()))
    c.execute('DELETE FROM admin_notices WHERE user_id=? AND id NOT IN (SELECT id FROM admin_notices WHERE user_id=? ORDER BY id DESC LIMIT 20)', (user_id, user_id))
LIMIT = 8


def _vault_items(root, since):
    """일봄 노트에서 since 뒤에 생긴 메일·검토 대기 후보. 잠금 없이 파일만 읽는다."""
    out = []
    vault = Path(root) / 'vault'
    if not vault.is_dir(): return out
    try:
        from gailab_automation.domain.vault import read_note
    except Exception:
        return out
    for project in vault.iterdir():
        if not project.is_dir() or project.name.startswith('.'): continue
        for kind, folder in (('mail', 'sources'), ('review', 'inbox')):
            d = project / folder
            if not d.is_dir(): continue
            for f in d.glob('*.md'):
                try:
                    at = f.stat().st_mtime
                    if at <= since: continue
                    meta, _ = read_note(f)
                except Exception:
                    continue
                meta = meta or {}
                if kind == 'mail' and meta.get('kind') != 'mail': continue
                if kind == 'mail' and meta.get('agent'): continue   # 대표 에이전트가 정리한 메일은 메일 정리 알림(사람별로 거른 것)으로만
                if kind == 'review' and meta.get('status') not in (None, 'pending'): continue
                title = str(meta.get('subject') or meta.get('title') or f.stem)[:80]
                out.append({'kind': kind, 'label': '새 메일' if kind == 'mail' else '검토 대기', 'title': title, 'project': project.name, 'at': at})
    return out


def db_items(c, user, since=None):
    """(since, DB에서 찾은 항목). since가 None이면 「봤음」 뒤로(처음 읽으면 None, 빈 목록). since를 주면 그때부터(최근 알림 보기)."""
    c.execute(TABLE)
    if since is None:
        row = c.execute('SELECT seen FROM notice_seen WHERE user_id=?', (user['id'],)).fetchone()
        if not row:
            c.execute('INSERT INTO notice_seen(user_id,seen) VALUES(?,?)', (user['id'], time.time()))
            return None, []
        since = row['seen']
    items = []
    c.execute(ADMIN_TABLE)
    for n in c.execute('SELECT kind,label,title,created FROM admin_notices WHERE user_id=? AND created>? ORDER BY created DESC', (user['id'], since)):
        items.append({'kind': n['kind'], 'label': n['label'], 'title': n['title'], 'project': '', 'at': n['created']})
    for t in c.execute("SELECT t.id,t.title,t.project,t.status,t.updated,t.result,a.name AS agent FROM agent_tasks t LEFT JOIN agents a ON a.id=t.agent_id "
                       "WHERE t.user_id=? AND t.status IN ('done','error') AND t.updated>? ORDER BY t.updated DESC", (user['id'], since)):
        items.append({'kind': 'task', 'label': '맡긴 일 끝남' if t['status'] == 'done' else '맡긴 일 실패', 'title': t['title'] or '맡긴 일',
                      'project': t['project'] or '', 'at': t['updated'], 'task_id': t['id'],   # 누르면 그 일의 결과 창을 연다
                      'agent': t['agent'] or '', 'result': (t['result'] or '')[:1200]})   # 대표 에이전트가 대화 안에 결과를 보고한다
    for r in c.execute("SELECT p.name,r.week,r.updated FROM reports r JOIN projects p ON p.id=r.project_id WHERE r.user_id=? AND r.state='changes'", (user['id'],)):
        try:
            import datetime as dt
            at = dt.datetime.fromisoformat(r['updated']).timestamp()
        except (TypeError, ValueError):
            continue
        if at > since:
            items.append({'kind': 'weekly', 'label': '주간보고 수정 요청', 'title': f"{r['week']} 주", 'project': r['name'], 'at': at})
    if user.get('role') == 'admin':   # 관리자: 새 가입 신청
        for u in c.execute("SELECT name,team,created FROM users WHERE pending=1"):
            try:
                import datetime as dt
                at = dt.datetime.fromisoformat(u['created']).timestamp()
            except (TypeError, ValueError):
                at = since + 1
            if at > since: items.append({'kind': 'signup', 'label': '가입 승인 대기', 'title': u['name'], 'project': u['team'] or '', 'at': at})
        # 회사 밖에서 보낸 비밀번호 초기화 요청(server/recovery_request.py) — 누르면 직원 관리
        from .recovery_request import pending as reset_pending
        for r in reset_pending(c):
            try:
                import datetime as dt
                at = dt.datetime.fromisoformat(r['requested']).timestamp()
            except (TypeError, ValueError):
                at = since + 1
            if at > since: items.append({'kind': 'reset', 'label': '비밀번호 초기화 요청', 'title': f"{r['name']} ({r['username']})", 'project': r['team'] or '', 'at': at})
    # 하이웍스 메일: 대표 에이전트(회사 AI)가 정리한 보낸 사람·프로젝트·요약·할 일·업무 지시 (server/mail_triage.py)
    from .mail_triage import notice_items
    items += notice_items(c, user, since)
    # 사람 사이 업무 지시: 받은 지시·내가 보낸 지시의 답 (server/person_orders.py)
    from .person_orders import notice_items as order_items
    items += order_items(c, user, since)
    # 직원 메신저: 내 대화방에 새로 온 메시지(방마다 하나) (server/messenger.py)
    from .messenger import notice_items as msg_items
    items += msg_items(c, user, since)
    return since, items


def summary(items):
    triaged = {x['title'] for x in items if x.get('detail')}
    items = [x for x in items if x.get('detail') or not (x['kind'] == 'mail' and x['title'] in triaged)]
    items = sorted(items, key=lambda x: x['at'], reverse=True)
    return {'count': len(items), 'items': items[:LIMIT]}


def mark_seen(c, user):
    c.execute(TABLE)
    c.execute('INSERT INTO notice_seen(user_id,seen) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET seen=excluded.seen', (user['id'], time.time()))


def mount_notices(app, db_path):
    def connected(request):
        if not request.headers.get('authorization', '').startswith('Bearer '): raise HTTPException(401, '본인 연결 인증이 필요해요.')
        with connection(db_path) as c: return authenticate(c, request)

    @app.api_route('/api/connector/notices', methods=['GET', 'POST'])
    def get_notices(request: Request):
        u = connected(request)
        with connection(db_path) as c: since, items = db_items(c, u)
        if since is None: return summary([])
        runtime = getattr(app.state, 'automation', None)   # 일봄 노트는 DB 거래를 닫은 뒤에 읽는다
        if runtime is not None:
            runtime.activate(); items += _vault_items(runtime.root, since)
        out = summary(items)
        # 바탕 화면 동그라미·풍선은 「라벨 · 제목 (프로젝트)」 한 줄만 보여 주므로, 메일은 보낸 사람·할 일 수를 제목에 붙인다
        for x in out['items']:
            d = x.get('detail')
            if d and x['kind'] == 'mail':
                x['title'] = f"{x['title']} — {d.get('from') or ''}" + (f" · 할 일 {len(d.get('todos') or [])}" if d.get('todos') else '')
        return out

    # 웹 화면의 종 알림: 로그인 쿠키로 같은 목록을 본다(동그라미와 「봤음」을 같이 쓴다).
    @app.get('/api/notices')
    def web_notices(request: Request, recent: int = 0):
        # recent=1: 「봤음」과 상관없이 최근 이틀 치(「일봄 대화」 창 맨 위 최근 알림 — 동그라미를 누르면 이미 봤음이 되므로)
        with connection(db_path) as c: u = authenticate(c, request); since, items = db_items(c, u, time.time() - 2 * 86400 if recent else None)
        if since is None: return summary([])
        runtime = getattr(app.state, 'automation', None)
        if runtime is not None:
            runtime.activate(); items += _vault_items(runtime.root, since)
        return summary(items)

    @app.post('/api/notices/seen')
    def web_seen(request: Request):
        with connection(db_path) as c: u = authenticate(c, request); mark_seen(c, u)
        return {'ok': True}

    @app.post('/api/connector/notices/seen')
    def seen(request: Request):
        u = connected(request)
        with connection(db_path) as c: mark_seen(c, u)
        return {'ok': True}
