"""대화창 모델·노력 고르기(연결 프로그램 2.8.0), PC가 알려 준 Codex 모델 목록, 우리 역할(수주·발주)에 맞춘 표준양식."""
from test_app import env, client
from test_chat_sessions import worker, ask, done
from server.standard_forms import sides


def test_effort_and_pc_models_reach_the_pc(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '세션 시험'})
    w = worker(app, e, version='2.8.0')
    opts = e.get('/api/chat-sessions/options').json()
    assert opts['pc'] and opts['model_choice'] and opts['effort_choice'] and opts['default']['effort'] == ''
    claude = next(x for x in opts['engines'] if x['key'] == 'claude')
    assert {'fable', 'opus', 'sonnet', 'haiku'} <= {m['key'] for m in claude['models']}
    assert [x['key'] for x in claude['efforts']] == ['', 'low', 'medium', 'high', 'xhigh', 'max']
    assert next(x for x in opts['engines'] if x['key'] == 'gemini')['efforts'] == []
    # 노력이 PC로 넘어가고 대화 목록에 보인다
    made, job = ask(e, w, '꼼꼼히 봐 줘', engine='claude', model='opus', effort='high')
    assert (job['model'], job['effort']) == ('opus', 'high')
    done(w, job, '네.')
    assert e.get('/api/chat-sessions').json()['sessions'][0]['ai'] == 'Claude · Opus 5.5 · 노력 높음'
    assert e.get('/api/chat-sessions/' + made['conversation']).json()['effort'] == 'high'
    # 잘못된 노력, Gemini 노력은 거절
    assert e.post('/api/automation/jobs', json={'project': '세션 시험', 'message': 'x', 'engine': 'claude', 'effort': 'ultra'}).status_code == 422
    # PC가 알려 준 Codex 모델 목록을 쓰고, 그 목록의 새 모델도 고를 수 있다
    w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True},
                                               'models': {'codex': [{'slug': 'gpt-7-nova', 'name': 'GPT-7 Nova'}, {'slug': 'gpt-6.2-sol', 'name': 'x'},
                                                                    {'slug': 'bad slug!', 'name': 'x'}]}})
    codex = next(x for x in e.get('/api/chat-sessions/options').json()['engines'] if x['key'] == 'codex')
    assert [(m['key'], m['name']) for m in codex['models']] == [('', '기본'), ('gpt-7-nova', 'GPT-7 Nova'), ('gpt-6.2-sol', 'GPT-6.2-Sol — 빠르고 균형')]
    _, job2 = ask(e, w, '새 모델로', engine='codex', model='gpt-7-nova', effort='xhigh')
    assert (job2['engine'], job2['model'], job2['effort']) == ('codex', 'gpt-7-nova', 'xhigh')


def test_old_connector_and_pc_off(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '세션 시험'})
    opts = e.get('/api/chat-sessions/options').json()
    assert opts['pc'] is False and opts['version'] == ''   # PC가 꺼져 있으면 화면은 막지 않는다(버전을 모름)
    worker(app, e, version='2.7.0')
    opts = e.get('/api/chat-sessions/options').json()
    assert opts['pc'] and opts['model_choice'] and not opts['effort_choice'] and opts['version'] == '2.7.0'


def test_form_sides():
    assert sides('공통') == ['수주', '발주'] and sides('') == ['수주', '발주'] and sides('내부') == ['수주', '발주']
    assert sides('수주 (공공)') == ['수주'] and sides('수주 (발주 시 업체에 요구)') == ['수주', '발주']
    assert sides('발주 (하도급형)') == ['발주'] and sides('발주 (수주 시에는 발주처 문서를 대조하는 기준)') == ['발주', '수주']


def test_project_role_filters_forms(env):
    app, a, e, *_ = env
    forms = {f['code']: f for f in e.get('/api/forms').json()['forms']}
    assert forms['00-2']['sides'] == ['수주'] and forms['00-3']['sides'] == ['발주'] and forms['05-1']['sides'] == ['수주', '발주']
    # 처음 화면: 만들 때 우리 역할을 정하고, 나중에 바꾼다(이력에 남음)
    assert 'error' not in e.post('/automation/api/project/create', json={'name': '발주 시험', 'role': '발주'}).json()
    listed = {p['name']: p for p in e.get('/automation/api/projects').json()['projects']}
    assert listed['발주 시험']['role'] == '발주'
    assert 'error' in e.post('/automation/api/project/create', json={'name': '이상한 역할', 'role': '갑'}).json()
    changed = e.post('/automation/api/project/role', json={'name': '발주 시험', 'role': '수주', 'by': '시험'}).json()
    assert '수주처' in changed['message']
    assert {p['name']: p for p in e.get('/automation/api/projects').json()['projects']}['발주 시험']['role'] == '수주'
    # 대화 도구: 프로젝트를 주면 그 역할로 거르고, role을 주면 그것으로
    w = worker(app, e, version='2.8.0')
    made = e.post('/api/automation/jobs', json={'project': '발주 시험', 'message': '양식'}).json()
    job = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True}}).json()['job']
    call = lambda name, args: w.post('/api/automation/worker/call', json={'id': job['id'], 'name': name, 'arguments': args}).json()
    got = call('work_list_forms', {'query': '체크리스트', 'project': '발주 시험', 'limit': 40})
    codes = {f['code'] for f in got['forms']}
    assert got['role'] == '수주' and '02-2' in codes and '02-3' not in codes
    got = call('work_list_forms', {'query': '체크리스트', 'role': '발주', 'limit': 40})
    assert '02-3' in {f['code'] for f in got['forms']} and '02-2' not in {f['code'] for f in got['forms']}
    assert call('work_set_project_role', {'project': '발주 시험', 'role': '발주'})
    assert {p['name']: p for p in e.get('/automation/api/projects').json()['projects']}['발주 시험']['role'] == '발주'


def test_pc_chat_window_login(env):
    app, a, e, *_ = env
    w = worker(app, e, version='2.8.0')
    # 로그인 쿠키로는 입장 주소를 못 만든다(연결 키만)
    assert e.post('/api/connector/chat-login').status_code in (401, 403)
    path = w.post('/api/connector/chat-login').json()['path']
    assert path.startswith('/chat/open?code=')
    fresh = client(app)
    opened = fresh.get(path, follow_redirects=False)
    assert opened.status_code == 303 and opened.headers['location'] == '/automation/?chat=solo' and 'weeknote_session' in opened.cookies
    me = fresh.get('/api/me').json()
    assert me == e.get('/api/me').json() and me.get('user')
    # 한 번 쓰면 끝, 엉뚱한 코드도 거절
    assert client(app).get(path, follow_redirects=False).status_code == 410
    assert client(app).get('/chat/open?code=xxxxxxxxxxxxxxxxxxxx', follow_redirects=False).status_code == 410
    page = fresh.get('/automation/?chat=solo').text
    assert 'CX_SOLO' in page and 'gailab-open-screen' in page
