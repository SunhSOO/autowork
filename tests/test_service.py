"""정식 서비스(https://ilbomi.com 앞단 nginx·Cloudflare) 준비: 앞단 머리글, HSTS, 연결 키 연장, 대화 연결 유지 신호."""
import socket
import threading
import time

import httpx
import uvicorn

from test_app import env, client, PASSWORD
from test_agents import pc


def test_connection_key_renews_while_used(env):
    app, a, e, *_ = env
    tok = e.post('/api/connections', json={'app': 'code', 'label': 'PC'}).json()['token']
    from server.db import connection
    from server.security import digest
    db = app.state.automation.db_path
    with connection(db) as c: c.execute('UPDATE connections SET expires=? WHERE token=?', (time.time() + 10 * 86400, digest(tok)))
    w = client(app); w.headers['Authorization'] = 'Bearer ' + tok
    assert w.get('/api/me').status_code == 200
    w.post('/api/automation/worker/poll', json={'ready': True})
    with connection(db) as c: left = c.execute('SELECT expires FROM connections WHERE token=?', (digest(tok),)).fetchone()['expires'] - time.time()
    assert left > 89 * 86400
    # 이미 만료된 키는 늘리지 않는다
    with connection(db) as c: c.execute('UPDATE connections SET expires=? WHERE token=?', (time.time() - 1, digest(tok)))
    assert w.post('/api/automation/worker/poll', json={'ready': True}).status_code == 401


def _serve(app, forwarded):
    sock = socket.socket(); sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, log_level='critical', ws='none', proxy_headers=True, forwarded_allow_ips=forwarded))
    threading.Thread(target=srv.run, kwargs={'sockets': [sock]}, daemon=True).start()
    while not srv.started: time.sleep(.05)
    return srv, f'http://127.0.0.1:{port}'


def test_trusted_proxy_headers_give_https_and_real_ip(tmp_path):
    from server.app import create_app
    app = create_app(tmp_path / 'p.sqlite3')
    srv, base = _serve(app, '127.0.0.1')
    try:
        H = {'X-Requested-With': 'Weeknote'}
        with httpx.Client(base_url=base, headers={**H, 'Host': '127.0.0.1'}) as h:
            assert h.post('/api/setup', json={'username': 'admin', 'name': '관리자', 'password': PASSWORD}).status_code == 200
        proxied = {**H, 'X-Forwarded-Proto': 'https', 'X-Forwarded-For': '203.0.113.7', 'Host': 'ilbomi.com', 'Origin': 'https://ilbomi.com'}
        with httpx.Client(base_url=base, headers=proxied) as h:
            r = h.post('/api/login', json={'username': 'admin', 'password': PASSWORD})
            assert r.status_code == 200, r.text
            assert 'secure' in r.headers['set-cookie'].lower()            # https 뒤에서는 Secure 쿠키
            assert r.headers['strict-transport-security'].startswith('max-age=')
            # 바깥 주소로 보이므로 아이디 찾기는 회사 안에서만
            assert h.post('/api/recovery/username', json={'name': '관리자', 'team': 'SI팀'}).status_code == 403
        # 앞단을 거치지 않은 http 요청에는 HSTS 를 붙이지 않는다
        with httpx.Client(base_url=base, headers=H) as h:
            assert 'strict-transport-security' not in h.get('/api/version').headers
    finally:
        srv.should_exit = True


def test_untrusted_forwarded_headers_are_ignored(tmp_path):
    from server.app import create_app
    app = create_app(tmp_path / 'q.sqlite3')
    srv, base = _serve(app, '192.168.0.115')   # 운영과 같은 설정: 이 시험의 127.0.0.1 은 믿지 않는다
    try:
        with httpx.Client(base_url=base, headers={'X-Forwarded-Proto': 'https', 'X-Forwarded-For': '192.168.0.50'}) as h:
            r = h.get('/api/version')
            assert 'strict-transport-security' not in r.headers
    finally:
        srv.should_exit = True


def test_chat_stream_sends_keepalive(env, monkeypatch):
    """Cloudflare 는 100초 동안 아무것도 오지 않는 연결을 끊는다 — 대화 답 흐름은 15초마다 빈 신호를 보낸다."""
    import server.automation_jobs as aj
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '흐름'})
    w = pc(app, e); w.post('/api/automation/worker/poll', json={'ready': True})
    start = time.time(); clock = {'t': start}
    db = app.state.automation_jobs.db_path
    monkeypatch.setattr(aj.time, 'time', lambda: clock['t'])
    async def fast(_):
        clock['t'] += 16
        if clock['t'] - start > 40:   # 빈 신호를 두어 번 보낸 뒤 PC 가 답을 끝낸다
            with aj.connection(db) as c: c.execute("UPDATE automation_jobs SET status='done'")
    monkeypatch.setattr(aj.asyncio, 'sleep', fast)
    with e.stream('POST', '/automation/api/chat', json={'project': '흐름', 'message': '안녕'}) as r:
        assert r.status_code == 200, r.read()
        lines = [x for x in r.iter_lines() if x]
    assert '{"t":"ping"}' in lines
    assert 'no-transform' in r.headers['cache-control'] and r.headers['x-accel-buffering'] == 'no'
