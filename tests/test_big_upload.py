"""큰 파일 올리기: 본문 그대로 받아 01_수신원본에 저장 (server/big_upload.py, 한 파일 3GB)."""
from test_app import env, client
from server import big_upload


def test_stream_upload_saves_original(env):
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '큰 파일 시험'})
    data = b'\x00\x01' * 600_000   # 1.2MB, 영상처럼 읽을 수 없는 파일
    r = e.post('/api/upload-file', params={'project': '큰 파일 시험', 'name': '현장 촬영.mp4', 'mode': 'chat'}, content=data,
               headers={'Content-Type': 'application/octet-stream'})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j['size'] == len(data) and j['file'].startswith('01_수신원본/') and j['file'].endswith('_현장 촬영.mp4')
    rt = app.state.automation
    w = rt.activate()
    folder = rt.file(w, rt.project(w, '큰 파일 시험'), '01_수신원본')
    assert (folder / j['file'].split('/', 1)[1]).read_bytes() == data
    assert not [p for p in folder.iterdir() if p.name.startswith('.올리는중')]   # 임시 파일이 남지 않는다
    # 같은 이름은 (1)을 붙여 따로 둔다
    again = e.post('/api/upload-file', params={'project': '큰 파일 시험', 'name': '현장 촬영.mp4'}, content=b'x')
    assert again.json()['file'].endswith('_현장 촬영 (1).mp4')
    # 대표가 읽으려 하면 보관만 했다고 알려 준다
    from server import automation_tools
    from server.db import connection
    with connection(rt.db_path) as c: admin = dict(c.execute("SELECT * FROM users WHERE role='admin' ORDER BY id").fetchone())
    got = automation_tools.call(rt, 'work_read_file', {'project': '큰 파일 시험', 'file': j['file']}, admin, 'http://t', {'db_path': rt.db_path})
    assert got['kind'] == 'stored'


def test_stream_upload_refuses(env, monkeypatch):
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '큰 파일 시험'})
    q = {'project': '큰 파일 시험'}
    assert e.post('/api/upload-file', params={**q, 'name': '설치.exe'}, content=b'MZ').status_code == 422      # 실행 파일
    assert e.post('/api/upload-file', params={**q, 'name': '빈.zip'}, content=b'').status_code == 422         # 빈 파일
    assert e.post('/api/upload-file', params={'project': '없는 프로젝트', 'name': 'a.zip'}, content=b'1').status_code == 404
    anon = client(app)
    anon.headers.pop('cookie', None)
    assert anon.post('/api/upload-file', params={**q, 'name': 'a.zip'}, content=b'1').status_code == 401        # 로그인 필요
    # 3GB를 넘으면 받다가 멈추고 지운다(시험에서는 한도를 줄여서)
    monkeypatch.setattr(big_upload, 'MAX', 10)
    assert e.post('/api/upload-file', params={**q, 'name': 'big.zip'}, content=b'0' * 50).status_code == 413
    rt = app.state.automation
    w = rt.activate()
    folder = rt.file(w, rt.project(w, '큰 파일 시험'), '01_수신원본')
    assert not [p.name for p in folder.iterdir() if p.name.endswith('big.zip') or p.name.startswith('.올리는중')]


def test_upload_in_pieces_for_cloudflare(env, monkeypatch):
    """https://ilbomi.com 앞단 Cloudflare 는 요청 하나를 100MB까지만 넘긴다 — 화면은 조각으로 나눠 보낸다."""
    import os, time
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '조각 시험'})
    rt = app.state.automation
    w = rt.activate()
    folder = rt.file(w, rt.project(w, '조각 시험'), '01_수신원본')
    data = bytes(range(256)) * 4000   # 1,024,000 바이트를 세 조각으로
    uid = 'a' * 32
    q = {'project': '조각 시험', 'name': '드론 영상.mp4', 'mode': 'chat', 'upload': uid, 'total': len(data)}
    # 오래 멈춘 남의 조각은 새 올리기를 시작할 때 지운다
    folder.mkdir(parents=True, exist_ok=True)
    stale = folder / ('.올리는중-' + 'b' * 32); stale.write_bytes(b'x'); os.utime(stale, (time.time() - 2 * 86400,) * 2)
    r1 = e.post('/api/upload-file', params={**q, 'offset': 0}, content=data[:400_000])
    assert r1.status_code == 200 and r1.json() == {'next': 400_000, 'total': len(data)}, r1.text
    assert not stale.exists()
    # 자리가 어긋나면 서버가 받은 자리(have)를 알려 준다
    bad = e.post('/api/upload-file', params={**q, 'offset': 10}, content=data[10:20])
    assert bad.status_code == 409 and bad.json()['detail']['have'] == 400_000
    # 알린 크기를 넘는 조각은 거절하고, 그 조각만 되돌린다(앞 조각은 남는다)
    over = e.post('/api/upload-file', params={**q, 'offset': 400_000}, content=b'0' * (len(data) - 400_000 + 1))
    assert over.status_code == 413
    assert (folder / ('.올리는중-' + uid)).stat().st_size == 400_000
    assert e.post('/api/upload-file', params={**q, 'offset': 400_000}, content=data[400_000:800_000]).json()['next'] == 800_000
    done = e.post('/api/upload-file', params={**q, 'offset': 800_000}, content=data[800_000:]).json()
    assert done['size'] == len(data) and done['file'].endswith('_드론 영상.mp4')
    assert (folder / done['file'].split('/', 1)[1]).read_bytes() == data
    assert not [p for p in folder.iterdir() if p.name.startswith('.올리는중')]
    # 번호 모양·전체 크기 확인
    assert e.post('/api/upload-file', params={**q, 'upload': '../x', 'offset': 0}, content=b'1').status_code == 422
    monkeypatch.setattr(big_upload, 'MAX', 10)
    assert e.post('/api/upload-file', params={**q, 'upload': 'c' * 32, 'offset': 0, 'total': 50}, content=b'1').status_code == 413
