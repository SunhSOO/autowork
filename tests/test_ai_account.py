"""연결 프로그램 2.10.0: 사람마다 다른 요금제·남은 사용량·로그인 만료와 「다시 로그인」 (server/ai_account.py)."""
from test_app import env, client
from test_agents import pc


def test_plan_usage_and_relogin_flow(env):
    app, a, e, f, *_ = env
    w = pc(app, e)
    account = {'claude': {'plan': 'max_5x', 'expires': '2026-12-04T16:30:01Z', 'ready': True}, 'codex': {'plan': 'prolite', 'expires': '', 'ready': True}}
    assert w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True}, 'account': account}).json()['login'] is None
    e.post('/automation/api/project/create', json={'name': '계정 시험'})
    job = e.post('/api/automation/jobs', json={'project': '계정 시험', 'message': '안녕'}).json()
    got = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True}}).json()['job']
    usage = {'status': 'allowed', 'unifiedWindows': {'five_hour': {'utilization': 0.19, 'resetsAt': 1796380800}, 'seven_day': {'utilization': 0.06, 'resetsAt': 1796936400}}}
    assert w.post('/api/automation/worker/event', json={'id': got['id'], 'event': {'t': 'usage', 'engine': 'claude', 'v': usage}}).json() == {'ok': True}
    w.post('/api/automation/worker/event', json={'id': got['id'], 'event': {'t': 'usage', 'engine': 'codex', 'v': {'primary': {'used_percent': 11.0, 'window_minutes': 10080, 'resets_at': 1793319156}, 'plan_type': 'prolite'}}})
    w.post('/api/automation/worker/event', json={'id': got['id'], 'event': {'t': 'login', 'engine': 'codex'}})
    status = e.get(f"/api/automation/jobs/{job['id']}").json()
    assert all(x['t'] not in ('usage', 'login') for x in status['events'])   # 대화 기록에는 넣지 않는다
    opts = {x['key']: x for x in e.get('/api/chat-sessions/options').json()['engines']}
    cl, cx = opts['claude']['account'], opts['codex']['account']
    assert cl['plan'] == 'max_5x' and [u['name'] for u in cl['usage']] == ['5시간', '7일'] and cl['usage'][0]['used'] == 19
    assert cx['plan'] == 'prolite' and cx['usage'][0] == {'name': '7일', 'used': 11, 'resets_at': 1793319156} and cx['login_needed'] is True
    assert 'account' not in {x['key']: x for x in f.get('/api/chat-sessions/options').json()['engines']}['claude']   # 다른 사람 것은 안 보인다
    # 다시 로그인: 요청 → 그 사람 PC의 다음 poll 에 login, 한 번만. 로그인되면 표시가 풀린다
    assert e.post('/api/ai-login', json={'engine': 'codex'}).status_code == 200
    assert w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True}}).json()['login'] == 'codex'
    assert w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True}}).json()['login'] is None
    w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True}, 'account': account})
    assert not {x['key']: x for x in e.get('/api/chat-sessions/options').json()['engines']}['codex']['account']['login_needed']
    assert e.post('/api/ai-login', json={'engine': 'gemini'}).status_code == 400
    assert 'cxRelogin' in e.get('/automation/').text
