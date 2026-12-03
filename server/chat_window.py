"""PC 대화창: 연결 프로그램(2.8.0~)의 알림 영역 아이콘·단축키로 여는 대화 전용 창.

연결 프로그램은 자기 연결 키로 1분짜리 한 번 쓰는 입장 주소를 받아(POST /api/connector/chat-login),
Edge(없으면 Chrome)의 앱 창으로 연다(GET /chat/open?code=…). 그 주소는 로그인 세션을 만들고 대화창만 보이는
/automation/?chat=solo 로 넘긴다. 연결 키를 화면이나 주소에 넣지 않고, 입장 코드는 한 번 쓰면 없어진다.
"""
import secrets
import threading
import time

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import agents
from .db import connection
from .security import authenticate, digest, new_session
from . import pc_device

CODE_SECONDS = 60
_codes = {}            # digest(code) → (user_id, 만료 시각)
_lock = threading.Lock()


def issue(user_id, cid=None):
    code = secrets.token_urlsafe(24)
    with _lock:
        now = time.time()
        for k in [k for k, (_, until) in _codes.items() if until < now]: _codes.pop(k, None)
        if len(_codes) > 500: raise HTTPException(429, '잠시 뒤 다시 시도하세요.')
        _codes[digest(code)] = (user_id, now + CODE_SECONDS, cid)
    return code


def take(code):
    if not isinstance(code, str) or not 10 < len(code) < 100: return None
    with _lock: got = _codes.pop(digest(code), None)
    return (got[0], got[2]) if got and got[1] >= time.time() else None


EXPIRED = '''<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><title>일봄 대화 · 로그인 필요</title>
<style>body{font:15px/1.7 'Malgun Gothic',sans-serif;color:#3b3749;display:grid;place-items:center;height:100vh;margin:0;background:#f7f6fa}
div{max-width:320px;text-align:center}b{display:block;font-size:17px;margin-bottom:6px}</style></head>
<body><div><b>입장 주소가 만료됐어요</b>이 창을 닫고 작업 표시줄의 일봄 아이콘이나 Ctrl+Alt+B로 다시 여세요.</div></body></html>'''


def mount_chat_window(app, db_path, key=None):
    @app.post('/api/connector/chat-login')
    def chat_login(request: Request):
        # 연결 키(Bearer)로만 받는다. 로그인 쿠키로는 입장 주소를 만들 수 없다.
        if not request.headers.get('authorization', '').startswith('Bearer '): raise HTTPException(401, '본인 연결 인증이 필요해요.')
        with connection(db_path) as c:
            u = authenticate(c, request)
            conn = c.execute('SELECT * FROM connections WHERE token=? AND revoked=0', (digest(request.headers['authorization'][7:]),)).fetchone()
            cid = pc_device.worker_cid(c, conn) if conn else None
            c.execute('INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,?)', (u['id'], 'chat_window_login', str(u['id']), time.time())) \
                if c.execute("SELECT 1 FROM sqlite_master WHERE name='audit'").fetchone() else None
        return {'path': '/chat/open?code=' + issue(u['id'], cid)}

    @app.get('/chat/open')
    def chat_open(code: str = '', request: Request = None):
        got = take(code)
        if not got: return HTMLResponse(EXPIRED, status_code=410)
        uid, cid = got
        with connection(db_path) as c:
            row = c.execute('SELECT active FROM users WHERE id=?', (uid,)).fetchone()
            if not row or not row['active']: return HTMLResponse(EXPIRED, status_code=410)
            response = RedirectResponse('/automation/?chat=solo', status_code=303)
            new_session(c, uid, response, request.url.scheme == 'https')
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        # 이 창은 그 PC 위에 있다: 이 창에서 누가 로그인하든 이 PC의 AI가 답하게 기기 쿠키를 심는다.
        if cid and key: response.set_cookie(pc_device.COOKIE, pc_device.sign(key, cid), max_age=pc_device.COOKIE_AGE, httponly=True, samesite='lax', secure=request.url.scheme == 'https')
        return response
