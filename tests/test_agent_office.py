"""에이전트 오피스 연동: 메뉴 주소, WBS 작업 → GitHub 이슈 (GitHub 호출은 가짜로 바꿔 시험)."""
import yaml
from test_app import env, client
from server import agent_office


def setup_project(app, e, repo='SunhSOO/autowork'):
    assert e.post('/automation/api/project/create', json={'name': '오피스 시험'}).status_code == 200
    assert e.post('/automation/api/task-add', json={'p': '오피스 시험', 'name': '로그인 화면', 'id': 'WBS-1.1', 'owner': 'alice',
                                                    'start': '2026-11-30', 'due': '2026-12-04', 'today': '2026-11-30'}).status_code == 200
    config = app.state.automation.root / 'config/config.yaml'
    data = yaml.safe_load(config.read_text(encoding='utf-8'))
    if repo: data.setdefault('github', {}).setdefault('repos', {})['오피스 시험'] = repo
    config.write_text(yaml.safe_dump(data, allow_unicode=True), encoding='utf-8')


def test_menu_address_comes_from_server_setting(env, monkeypatch):
    app, a, e, *_ = env
    assert client(app).get('/automation/api/agent-office').status_code == 401
    monkeypatch.delenv('WEEKNOTE_AGENT_OFFICE_URL', raising=False)
    assert e.get('/automation/api/agent-office').json() == {'url': ''}
    monkeypatch.setenv('WEEKNOTE_AGENT_OFFICE_URL', 'http://192.168.0.115:4600/')
    assert e.get('/automation/api/agent-office').json() == {'url': 'http://192.168.0.115:4600'}
    monkeypatch.setenv('WEEKNOTE_AGENT_OFFICE_URL', 'javascript:alert(1)')
    assert e.get('/automation/api/agent-office').json() == {'url': ''}
    page = e.get('/automation/').text
    assert 'sendIssue(' in page and '에이전트 오피스' in page


def test_task_becomes_github_issue_once_and_is_not_a_candidate_again(env, monkeypatch):
    app, a, e, *_ = env
    setup_project(app, e)
    sent = []
    def fake(path, data):
        sent.append((path, data)); return {'number': 12, 'html_url': 'https://github.com/SunhSOO/autowork/issues/12'}
    monkeypatch.setattr(agent_office, 'github_post', fake)
    monkeypatch.setattr(agent_office.send_issue, '__defaults__', (fake,))
    r = e.post('/automation/api/agent-office/issue', json={'p': '오피스 시험', 'id': 'WBS-1.1', 'today': '2026-11-30'})
    assert r.status_code == 200, r.text
    assert r.json()['number'] == 12 and sent[0][0] == '/repos/SunhSOO/autowork/issues'
    assert sent[0][1]['title'] == '[WBS-1.1] 로그인 화면' and '담당: alice' in sent[0][1]['body'] and '오피스 시험' in sent[0][1]['body']
    again = e.post('/automation/api/agent-office/issue', json={'p': '오피스 시험', 'id': 'WBS-1.1'}).json()
    assert again['existing'] and len(sent) == 1
    task = next(t for t in e.get('/automation/api/state?p=오피스 시험').json()['tasks'] if t['id'] == 'WBS-1.1')
    assert task['github'] and task['github_url'].endswith('/issues/12')
    w = app.state.automation.activate()
    from gailab_automation.integrations import github_wbs
    assert 12 in github_wbs.registered_numbers(w.core.project(w.CFG, '오피스 시험'))
    log = (app.state.automation.root / 'vault/오피스 시험/log.md').read_text(encoding='utf-8')
    assert 'GitHub 이슈 #12로 보냄' in log


def test_issue_needs_repo_and_existing_task(env, monkeypatch):
    app, a, e, *_ = env
    setup_project(app, e, repo='')
    monkeypatch.setattr(agent_office.send_issue, '__defaults__', (lambda *x: (_ for _ in ()).throw(AssertionError('호출되면 안 됨')),))
    r = e.post('/automation/api/agent-office/issue', json={'p': '오피스 시험', 'id': 'WBS-1.1'})
    assert r.status_code == 400 and '저장소' in r.json()['error']
    setup_project_repo = app.state.automation.root / 'config/config.yaml'
    data = yaml.safe_load(setup_project_repo.read_text(encoding='utf-8')); data.setdefault('github', {}).setdefault('repos', {})['오피스 시험'] = 'SunhSOO/autowork'
    setup_project_repo.write_text(yaml.safe_dump(data, allow_unicode=True), encoding='utf-8')
    assert e.post('/automation/api/agent-office/issue', json={'p': '오피스 시험', 'id': 'WBS-404'}).status_code == 404
    assert client(app).post('/automation/api/agent-office/issue', json={'p': '오피스 시험', 'id': 'WBS-1.1'}).status_code == 401


def test_office_menu_signs_the_employee_in_without_office_password(env, monkeypatch):
    from server import office_signin
    app, a, e, *_ = env
    monkeypatch.delenv('WEEKNOTE_AGENT_OFFICE_URL', raising=False)
    assert e.get('/api/agent-office/enter', follow_redirects=False).status_code == 404
    monkeypatch.setenv('WEEKNOTE_AGENT_OFFICE_URL', 'http://127.0.0.1:4600')
    monkeypatch.delenv('WEEKNOTE_AGENT_OFFICE_PASSWORD', raising=False)
    plain = e.get('/api/agent-office/enter', follow_redirects=False)   # 자동 로그인 설정이 없으면 오피스 로그인 화면으로
    assert plain.status_code == 303 and plain.headers['location'] == 'http://127.0.0.1:4600/' and 'set-cookie' not in plain.headers
    monkeypatch.setenv('WEEKNOTE_AGENT_OFFICE_PASSWORD', 'office-shared')
    calls = []
    def fake(user, key):
        calls.append((user['username'], office_signin.account_name(user), office_signin.account_password(key, user['id'])))
        return ('ao_session_4600', 'signed-session')
    monkeypatch.setattr(office_signin, 'sign_in', fake)
    entered = e.get('/api/agent-office/enter', follow_redirects=False)
    assert entered.status_code == 303 and entered.headers['location'] == 'http://127.0.0.1:4600/'
    cookie = entered.headers['set-cookie']
    assert cookie.startswith('ao_session_4600=signed-session') and 'HttpOnly' in cookie and 'SameSite=lax' in cookie and 'Domain' not in cookie
    a.get('/api/agent-office/enter', follow_redirects=False)
    (u1, n1, p1), (u2, n2, p2) = calls
    assert (u1, n1, u2, n2) == ('alice', 'alice', 'admin', '관리자') and p1 != p2 and len(p1) == 40
    anonymous = client(app).get('/api/agent-office/enter', follow_redirects=False)   # 회사 사이트 로그인 전이면 로그인 화면으로
    assert anonymous.status_code == 303 and anonymous.headers['location'] == '/' and 'set-cookie' not in anonymous.headers
    # 오피스가 다른 주소에 있으면 쿠키를 건넬 수 없어 그냥 보낸다
    monkeypatch.setenv('WEEKNOTE_AGENT_OFFICE_URL', 'http://192.168.0.115:4600')
    assert 'set-cookie' not in e.get('/api/agent-office/enter', follow_redirects=False).headers
    monkeypatch.setenv('WEEKNOTE_AGENT_OFFICE_URL', 'http://127.0.0.1:4600')
    def broken(user, key): raise office_signin.OfficeError('에이전트 오피스 공용 비밀번호가 맞지 않습니다.')
    monkeypatch.setattr(office_signin, 'sign_in', broken)
    failed = e.get('/api/agent-office/enter', follow_redirects=False)
    assert failed.status_code == 502 and '공용 비밀번호' in failed.text


def test_office_websocket_frames_round_trip():
    import socket, json as _json
    from server import office_signin
    a, b = socket.socketpair()
    # 서버가 보내는 (마스크 없는) 프레임 두 개와 ping 하나
    for payload in (b'{"t":"welcome"}', _json.dumps({'t': 'accounts.invited', 'invite': {'token': 'x' * 200}}).encode()):
        head = bytes([0x81]) + (bytes([len(payload)]) if len(payload) < 126 else bytes([126]) + len(payload).to_bytes(2, 'big'))
        b.sendall(head + payload)
    got = office_signin._ws_messages(a)
    assert next(got)['t'] == 'welcome' and next(got)['invite']['token'] == 'x' * 200
    frame = office_signin._ws_frame('{"t":"accounts.invite"}')
    assert frame[0] == 0x81 and frame[1] & 0x80   # 클라이언트 프레임은 마스크를 씌운다
    a.close(); b.close()


def test_office_is_framed_inside_automation_only_for_its_address(env, monkeypatch):
    app, a, e, *_ = env
    monkeypatch.delenv('WEEKNOTE_AGENT_OFFICE_URL', raising=False)
    assert "frame-src 'self' blob:;" in e.get('/automation/').headers['content-security-policy']
    monkeypatch.setenv('WEEKNOTE_AGENT_OFFICE_URL', 'http://192.168.0.115:4600')
    page = e.get('/automation/')
    assert "frame-src 'self' blob: http://192.168.0.115:4600;" in page.headers['content-security-policy']
    assert "go('office')" in page.text and 'aoFrame' in page.text and '/api/agent-office/enter' in page.text
    monkeypatch.setenv('WEEKNOTE_AGENT_OFFICE_URL', "http://x:1; script-src *")   # 보안 규칙에 끼어들 글자는 받지 않는다
    assert 'script-src *' not in e.get('/automation/').headers['content-security-policy']
