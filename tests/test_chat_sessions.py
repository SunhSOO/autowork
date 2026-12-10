"""대화창 대화 목록(세션)·다시 열기·지우기, 대화마다 AI·모델 고르기 (server/chat_sessions.py)."""
from test_app import env, client
from test_agents import pc

CID = 'a1b2c3d4e5f60718293a4b5c6d7e8f90'


def worker(app, e, version='2.7.0', engines=None):
    w = pc(app, e); w.headers['X-Gailab-Connector'] = version
    w.post('/api/automation/worker/poll', json={'ready': True, 'engines': engines or {'claude': True, 'codex': True, 'gemini': False}})
    return w


def ask(e, w, message, **extra):
    made = e.post('/api/automation/jobs', json={'project': '세션 시험', 'message': message, **extra})
    assert made.status_code == 200, made.text
    job = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True, 'gemini': False}}).json()['job']
    assert job['id'] == made.json()['id']
    return made.json(), job


def done(w, job, text, session=None):
    if session: w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'session', 'id': session}})
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'tool', 'name': 'mcp__gailab__work_get_status', 'label': 'x'}})
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'text', 'v': text}})
    assert w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': text}}).status_code == 200


def test_sessions_list_open_continue_and_delete(env):
    app, a, e, f, *_ = env
    e.post('/automation/api/project/create', json={'name': '세션 시험'})
    w = worker(app, e)
    opts = e.get('/api/chat-sessions/options').json()
    assert opts['model_choice'] is True and opts['default'] == {'engine': 'claude', 'model': '', 'effort': ''}
    claude = next(x for x in opts['engines'] if x['key'] == 'claude')
    assert claude['ready'] and {m['key'] for m in claude['models']} == {'', 'fable', 'opus', 'sonnet', 'haiku'}
    assert next(x for x in opts['engines'] if x['key'] == 'gemini')['ready'] is False
    # 첫 질문: Claude Sonnet. PC에 모델이 넘어간다.
    first, job = ask(e, w, '[시스템 알림] 카드 실행됨\n\n이번 주 현황 알려 줘', conversation=CID, engine='claude', model='sonnet')
    assert first['conversation'] == CID and job['model'] == 'sonnet' and job['engine'] == 'claude'
    assert '[화면 이름](ilbom:화면)' in job['system_prompt'] and 'agents=에이전트 오피스' in job['system_prompt']   # 답에 화면 여는 단추를 넣게 한다
    done(w, job, '이번 주는 3건 마감입니다.')
    # 같은 대화를 Codex로 이어 물으면 Codex는 앞 대화를 기억하지 못하니 앞부분이 지시문에 붙는다.
    second, job2 = ask(e, w, '그중 제일 급한 건?', conversation=CID, engine='codex', session=first['session'])
    assert job2['engine'] == 'codex' and job2['model'] == '' and not job2['resume']
    assert '이 대화의 앞부분' in job2['system_prompt'] and '이번 주는 3건 마감입니다.' in job2['system_prompt']
    done(w, job2, 'WBS-4입니다.')
    # 다른 대화 하나 더
    other, job3 = ask(e, w, '새 이야기', engine='claude')
    assert other['conversation'] != CID
    done(w, job3, '네.')
    listed = e.get('/api/chat-sessions').json()['sessions']
    assert [s['id'] for s in listed] == [other['conversation'], CID]
    mine = listed[1]
    assert (mine['title'], mine['turns'], mine['project'], mine['ai']) == ('이번 주 현황 알려 줘', 2, '세션 시험', 'Codex · 기본')
    assert [s['id'] for s in e.get('/api/chat-sessions?q=급한').json()['sessions']] == [CID]
    opened = e.get('/api/chat-sessions/' + CID).json()
    assert [t['q'] for t in opened['turns']] == ['이번 주 현황 알려 줘', '그중 제일 급한 건?']
    assert opened['turns'][0]['a'] == '이번 주는 3건 마감입니다.' and opened['turns'][0]['tools'] == ['프로젝트 현황']
    assert opened['turns'][0]['id'] == job['id']   # 화면이 답을 기다리던 질문을 다시 따라갈 때 쓴다
    assert (opened['engine'], opened['project']) == ('codex', '세션 시험')
    # 다른 직원은 보지도 지우지도 못한다
    assert f.get('/api/chat-sessions').json()['sessions'] == []
    assert f.get('/api/chat-sessions/' + CID).status_code == 404 and f.delete('/api/chat-sessions/' + CID).status_code == 404
    assert client(app).get('/api/chat-sessions').status_code == 401
    # 지우기: 답하는 중인 대화는 못 지운다
    busy, _ = (e.post('/api/automation/jobs', json={'project': '세션 시험', 'message': '진행 중', 'conversation': CID}).json(), None)
    assert e.delete('/api/chat-sessions/' + CID).status_code == 409
    w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True}})
    w.post('/api/automation/worker/event', json={'id': busy['id'], 'event': {'t': 'done', 'text': '끝'}})
    assert e.delete('/api/chat-sessions/' + CID).json()['deleted'] == 3
    assert [s['id'] for s in e.get('/api/chat-sessions').json()['sessions']] == [other['conversation']]


def test_model_and_ai_choice_are_checked(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '세션 시험'})
    w = worker(app, e, version='2.6.0', engines={'claude': True, 'codex': False, 'gemini': False})
    assert e.get('/api/chat-sessions/options').json()['model_choice'] is False   # 예전 연결 프로그램은 모델을 넘기지 못한다
    bad = e.post('/api/automation/jobs', json={'project': '세션 시험', 'message': 'x', 'engine': 'claude', 'model': 'gpt-9'})
    assert bad.status_code == 422
    assert e.post('/api/automation/jobs', json={'project': '세션 시험', 'message': 'x', 'engine': 'codex', 'model': 'opus'}).status_code == 422
    off = e.post('/api/automation/jobs', json={'project': '세션 시험', 'message': 'x', 'engine': 'codex'})
    assert off.status_code == 409 and 'Codex' in off.json()['detail']
    ok = e.post('/api/automation/jobs', json={'project': '세션 시험', 'message': 'x', 'conversation': 'bad id!'})
    assert ok.status_code == 200 and ok.json()['conversation'] != 'bad id!'   # 이상한 대화 번호는 새로 만든다


def test_text_after_tool_starts_new_paragraph():
    """도구를 쓴 뒤 이어지는 글은 새 문단: 「확인할게요.### 결론」처럼 붙지 않는다. 글이 조각으로 와도 낱말은 이어 붙인다."""
    import json
    from server.chat_sessions import answer_of
    ev = [{'t': 'text', 'v': '먼저 확인할게요.'}, {'t': 'tool', 'label': '프로젝트 현황'}, {'t': 'text', 'v': '### 결'}, {'t': 'text', 'v': '론\n내용'}]
    assert answer_of(json.dumps(ev))[0].startswith('먼저 확인할게요.\n\n### 결론\n내용')
    ev = [{'t': 'tool', 'label': '프로젝트 현황'}, {'t': 'text', 'v': '바로 답'}]
    assert answer_of(json.dumps(ev))[0] == '바로 답'
