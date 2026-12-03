"""지금 앉아 있는 PC의 AI가 답한다(server/pc_device.py): 관리자가 다른 직원 PC에서 로그인해도 그 PC가 답하고, 일은 관리자 권한으로."""
from fastapi.testclient import TestClient

from test_app import env, client, HEADERS, PASSWORD
from test_agents import pc

READY = {'ready': True, 'engines': {'claude': True, 'codex': False, 'gemini': False}}


def at(app, ip):
    return TestClient(app, base_url='http://127.0.0.1', client=(ip, 1234), headers=HEADERS)


def test_admin_on_another_employees_pc_is_answered_by_that_pc(env):
    app, a, e, f, p, ids = env
    a.post('/automation/api/project/create', json={'name': '자리 PC'})
    wf = pc(app, f)                                   # bob 계정으로 설치된 PC(관리자 PC는 꺼져 있음)
    assert wf.post('/api/automation/worker/poll', json=READY).json()['job'] is None
    assert a.get('/api/me/pc').json()['here'] is None
    assert a.post('/api/automation/jobs', json={'message': '안녕'}).status_code == 409   # 아직 이 PC를 모름
    # 그 PC의 「일봄 대화」 창: 연결 키로 들어오면 그 창에 기기 쿠키가 생긴다
    path = wf.post('/api/connector/chat-login').json()['path']
    win = client(app); r = win.get(path, follow_redirects=False)
    assert r.status_code == 303 and 'ilbom_pc' in r.headers.get('set-cookie', '')
    assert win.get('/api/pc/here').json()['here']['how'] == 'cookie'
    code = win.get('/api/pc/code').json()['code']
    assert a.get('/api/pc/code').status_code == 409                                   # 어느 PC인지 모르는 브라우저는 코드를 못 받는다
    assert a.post('/api/pc/pair', json={'code': '000000' if code != '000000' else '111111'}).status_code == 400
    here = a.post('/api/pc/pair', json={'code': code}).json()['here']
    assert here['owner'] == 'bob' and here['ready'] and not here['mine']
    assert a.post('/api/pc/pair', json={'code': code}).status_code == 400            # 한 번 쓰면 끝
    assert a.get('/api/me/pc').json()['online'] is True
    assert a.get('/automation/api/projects').json()['personal_ai']['cli'] is True
    r = a.post('/api/automation/jobs', json={'message': '현황 알려 줘', 'project': '자리 PC'})
    assert r.status_code == 200, r.text
    job = wf.post('/api/automation/worker/poll', json=READY).json()['job']
    assert job and job['message'] == '현황 알려 줘'
    tools = {t['name'] for t in wf.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert 'work_list_tasks' in tools
    assert wf.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'work_list_tasks', 'arguments': {}}).status_code == 200
    assert wf.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': '끝'}}).json() == {'ok': True}
    turns = a.get('/api/chat-sessions').json()['sessions']
    assert turns, '관리자 대화 목록에 남는다'
    # 다른 사람(bob)의 일 목록에는 안 보이고, bob이 그 일을 열 수도 없다
    assert f.get(f"/api/automation/jobs/{job['id']}").status_code in (403, 404)
    # 직원 관리의 관리자 줄은 이 자리 PC로 바뀌지 않는다
    me = next(u for u in a.get('/api/users').json() if u['username'] == 'admin')
    assert me['pc']['online'] is False
    # 그만 쓰기
    a.post('/api/pc/forget')
    a.cookies.delete('ilbom_pc')
    assert a.get('/api/me/pc').json()['here'] is None


def test_same_office_ip_finds_the_pc_but_router_address_does_not(env):
    app, a, *_ = env
    tok = client(app).post  # noqa
    owner = at(app, '192.168.0.58'); owner.post('/api/login', json={'username': 'bob', 'password': PASSWORD})
    token = owner.post('/api/connections', json={'app': 'code', 'label': 'worker'}).json()['token']
    w = at(app, '192.168.0.58'); w.headers['Authorization'] = 'Bearer ' + token
    w.post('/api/automation/worker/poll', json=READY)
    browser = at(app, '192.168.0.58'); browser.post('/api/login', json={'username': 'admin', 'password': PASSWORD})
    assert browser.get('/api/me/pc').json()['here']['how'] == 'ip'
    other = at(app, '192.168.0.77'); other.post('/api/login', json={'username': 'admin', 'password': PASSWORD})
    assert other.get('/api/me/pc').json()['here'] is None
    # 공유기 주소(회사 안에서 도메인으로 들어온 PC들이 같이 쓰는 주소)는 PC를 가리키지 않는다
    w2 = at(app, '192.168.0.1'); w2.headers['Authorization'] = 'Bearer ' + token
    w2.post('/api/automation/worker/poll', json=READY)
    gw = at(app, '192.168.0.1'); gw.post('/api/login', json={'username': 'admin', 'password': PASSWORD})
    assert gw.get('/api/me/pc').json()['here'] is None


def test_wrong_codes_are_limited(env):
    app, a, *_ = env
    for _ in range(8): assert a.post('/api/pc/pair', json={'code': '123456'}).status_code == 400
    assert a.post('/api/pc/pair', json={'code': '123456'}).status_code == 429
