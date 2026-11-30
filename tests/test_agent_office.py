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
