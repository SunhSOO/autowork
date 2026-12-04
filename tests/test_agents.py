"""내 에이전트: 대표 에이전트 + 분야별 팀, 맡긴 일이 직원 PC 실행기로 처리되는 흐름 (server/agents.py)."""
from test_app import env, client
from test_work_tools import connect, ok, call


def pc(app, c):
    token = c.post('/api/connections', json={'app': 'code', 'label': 'worker'}).json()['token']
    w = client(app); w.headers['Authorization'] = 'Bearer ' + token
    return w


def test_lead_and_teams_are_personal_and_editable(env):
    app, a, e, f, *_ = env
    first = e.get('/api/agents').json()
    assert first['lead']['name'] == 'alice의 대표' and first['teams'] == [] and first['pc_ready'] is False
    assert {p['key'] for p in first['presets']} >= {'문서', '일정'}
    made = e.post('/api/agents/teams', json={'preset': '일정'}).json()
    team = made['teams'][0]
    assert team['name'] == '일정관리팀' and [m['name'] for m in team['agents']] == ['일정 담당', '기록 담당']
    assert [m['can_write'] for m in team['agents']] == [False, True]
    custom = e.post('/api/agents/teams', json={'name': '제안서팀', 'field': '사업 제안'}).json()['teams'][1]
    added = e.post('/api/agents/members', json={'team_id': custom['id'], 'name': '발표자료', 'role': '제안 발표 흐름 정리', 'can_write': False}).json()
    member = added['teams'][1]['agents'][0]
    assert member['name'] == '발표자료' and not member['can_write']
    assert e.put(f"/api/agents/members/{member['id']}", json={'can_write': True}).json()['teams'][1]['agents'][0]['can_write']
    assert e.put('/api/agents/lead', json={'name': '앨리스 비서', 'instructions': '세 줄 요약부터'}).json()['lead']['name'] == '앨리스 비서'
    # 다른 직원은 내 팀·에이전트를 보지도 고치지도 못한다
    assert f.get('/api/agents').json()['teams'] == []
    assert f.put(f"/api/agents/teams/{custom['id']}", json={'name': 'x'}).status_code == 404
    assert f.delete(f"/api/agents/members/{member['id']}").status_code == 404
    assert f.post('/api/agents/members', json={'team_id': custom['id'], 'name': 'x'}).status_code == 404
    assert e.delete(f"/api/agents/members/{e.get('/api/agents').json()['lead']['id']}").status_code == 400   # 대표는 지울 수 없다
    assert e.post('/api/agents/teams', json={'name': ''}).status_code == 422
    assert client(app).get('/api/agents').status_code == 401
    assert len(e.delete(f"/api/agents/teams/{custom['id']}").json()['teams']) == 1


def test_delegated_work_runs_on_the_employees_pc_with_role_limits(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '에이전트 시험'})
    team = e.post('/api/agents/teams', json={'preset': '문서'}).json()['teams'][0]
    writer, reviewer = team['agents']
    assert e.post('/api/agents/tasks', json={'agent_id': reviewer['id'], 'project': '없는 프로젝트', 'request': 'x'}).status_code in (400, 404)
    t1 = e.post('/api/agents/tasks', json={'agent_id': reviewer['id'], 'project': '에이전트 시험', 'request': '주간보고 초안이 결정과 맞는지 검토해 줘'}).json()
    t2 = e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': '에이전트 시험', 'request': '주간보고 초안을 써서 등록해 줘', 'title': '주간보고 초안'}).json()
    assert (t1['status'], t1['status_label'], t1['agent'], t1['title']) == ('waiting', '대기', '검토 담당', '주간보고 초안이 결정과 맞는지 검토해 줘')
    w = pc(app, e)
    job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    assert job['message'].startswith('주간보고 초안이 결정과') and "팀원 에이전트 '검토 담당'" in job['system_prompt'] and '읽기만' in job['system_prompt']
    names = {t['name'] for t in w.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert 'work_list_tasks' in names and not names & {'list_tasks', 'work_save_document', 'work_add_task_note', 'propose_action', 'team_delegate'}
    assert w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'work_save_document', 'arguments': {'project': '에이전트 시험', 'title': 'x', 'content': 'y'}}).status_code == 400
    assert w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'team_delegate', 'arguments': {'agent_id': writer['id'], 'request': 'x'}}).status_code == 400
    # 일하는 동안 다음 일은 기다리고, 끝나면 결과가 남는다
    assert w.post('/api/automation/worker/poll', json={'ready': True}).json()['job'] is None
    assert w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': '### 결론\n맞습니다.'}}).status_code == 200
    done = e.get(f"/api/agents/tasks/{t1['id']}").json()
    assert done['status'] == 'done' and done['result'] == '### 결론\n맞습니다.' and 'prompt' not in done
    job2 = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    names = {t['name'] for t in w.post('/api/automation/worker/tools', json={'id': job2['id']}).json()['tools']}
    assert {'work_save_document', 'work_add_task_note'} <= names and 'propose_action' not in names
    w.post('/api/automation/worker/event', json={'id': job2['id'], 'event': {'t': 'error', 'v': 'Claude 사용량 초과'}})
    assert e.get(f"/api/agents/tasks/{t2['id']}").json()['status'] == 'error'
    # 대기 중인 일만 취소된다
    t3 = e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': '에이전트 시험', 'request': '다시'}).json()
    assert e.post(f"/api/agents/tasks/{t3['id']}/cancel").json()['status'] == 'canceled'
    assert e.post(f"/api/agents/tasks/{t2['id']}/cancel").status_code == 409


def test_chat_is_the_lead_agent_and_can_hand_work_to_the_team(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '대표 시험'})
    e.put('/api/agents/lead', json={'name': '앨리스 비서', 'instructions': '세 줄 요약부터'})
    member = e.post('/api/agents/teams', json={'preset': '일정'}).json()['teams'][0]['agents'][0]
    w = pc(app, e); w.post('/api/automation/worker/poll', json={'ready': False})
    w.post('/api/automation/worker/poll', json={'ready': True})
    chat = e.post('/api/automation/jobs', json={'project': '대표 시험', 'message': '이번 주 위험 좀 봐 줘'}).json()
    job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    assert job['id'] == chat['id'] and '앨리스 비서' in job['system_prompt'] and f"[{member['id']}] 일정 담당" in job['system_prompt'] and '세 줄 요약부터' in job['system_prompt']
    names = {t['name'] for t in w.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert {'team_status', 'team_delegate', 'team_result', 'propose_action'} <= names
    handed = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'team_delegate', 'arguments': {'agent_id': member['id'], 'request': '이번 주 마감 위험을 표로 정리', 'title': '위험 점검'}})
    assert handed.status_code == 200, handed.text
    tid = handed.json()['task_id']
    status = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'team_status', 'arguments': {}}).json()
    assert '일정관리팀' in status['teams'] and status['recent_tasks'][0]['id'] == tid
    task = e.get(f'/api/agents/tasks/{tid}').json()
    assert (task['origin'], task['project'], task['status']) == ('lead', '대표 시험', 'waiting')
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': '일정 담당에게 맡겼어요'}})
    # 대화가 끝나면 PC가 맡긴 일을 가져가고, 그 사이에도 새 대화는 받는다
    agent_job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    assert agent_job['message'] == '이번 주 마감 위험을 표로 정리'
    assert e.post('/api/automation/jobs', json={'project': '대표 시험', 'message': '다른 질문'}).status_code == 200


def test_claude_connected_chat_talks_as_the_lead_and_delegates(env):
    app, a, e, *_ = env
    b = connect(app, e)
    ok(b, 'create_project', name='연결 에이전트')
    member = e.post('/api/agents/teams', json={'preset': '자료'}).json()['teams'][0]['agents'][1]
    team = ok(b, 'agent_team')
    assert "대표 에이전트 'alice의 대표'" in team['persona'] and team['teams'][0]['agents'][1]['permission'] == '기록까지'
    made = ok(b, 'agent_delegate', project='연결', agent_id=member['id'], request='오늘 회의록을 요약해 문서로 등록')
    assert made['task']['agent'] == '회의록 담당' and made['task']['project'] == '연결 에이전트'
    got = ok(b, 'agent_task', task_id=made['task']['id'])
    assert got['status_label'] == '대기' and got['request'].startswith('오늘 회의록')
    assert call(b, 'agent_delegate', project='연결', agent_id=99999, request='x').status_code == 404
    other = connect(app, a)
    assert call(other, 'agent_task', task_id=made['task']['id']).status_code == 404   # 다른 직원의 일은 보이지 않는다
    assert '대표 에이전트:' in ok(b, 'list_projects')['guide']


def test_work_handed_to_the_lead_never_confirms_or_submits(env):
    """화면 「맡기기」로 대표에게 준 일은 확인해 줄 사람이 없다: 확정·제출·실행 카드 없이 조회·초안·팀 맡기기만."""
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '대표 맡김'})
    lead = e.get('/api/agents').json()['lead']
    member = e.post('/api/agents/teams', json={'preset': '일정'}).json()['teams'][0]['agents'][0]
    t = e.post('/api/agents/tasks', json={'agent_id': lead['id'], 'project': '대표 맡김', 'request': '이번 주 위험 정리하고 주간보고 제출까지'}).json()
    w = pc(app, e)
    job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    assert '맡겨진 일이야' in job['system_prompt'] and '확인이 필요한 일' in job['system_prompt']
    names = {x['name'] for x in w.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert {'team_delegate', 'team_status', 'work_get_status', 'work_save_document', 'report_save_my_report'} <= names
    assert not names & {'propose_action', 'work_submit_document', 'work_review_change', 'report_submit_my_report',
                        'work_set_project_status', 'work_create_project', 'work_attach_files'}
    assert w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'work_set_project_status', 'arguments': {'project': '대표 맡김', 'status': 'done'}}).status_code == 400
    # 대표는 자기 자신에게 다시 맡길 수 없다(되풀이 방지). 팀원에게는 맡긴다.
    again = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'team_delegate', 'arguments': {'agent_id': lead['id'], 'request': 'x'}})
    assert again.status_code == 400 and '대표에게는' in again.json()['detail']
    assert w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'team_delegate', 'arguments': {'agent_id': member['id'], 'request': '위험 표'}}).status_code == 200
    # 작업 중인 일도 중지할 수 있고, 중지하면 PC의 나머지 진행 알림은 받지 않는다
    stopped = e.post(f"/api/agents/tasks/{t['id']}/cancel").json()
    assert stopped['status'] == 'canceled'
    assert w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': '끝'}}).status_code == 409
    assert e.get(f"/api/agents/tasks/{t['id']}").json()['status'] == 'canceled'


def test_stuck_running_work_expires_without_the_pc(env):
    """PC가 꺼져 poll이 없어도 화면을 열면 15분 넘은 「작업 중」은 실패로 정리된다."""
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '멈춘 일'})
    member = e.post('/api/agents/teams', json={'preset': '일정'}).json()['teams'][0]['agents'][0]
    t = e.post('/api/agents/tasks', json={'agent_id': member['id'], 'project': '멈춘 일', 'request': '점검'}).json()
    w = pc(app, e)
    assert w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    from server.db import connection
    with connection(app.state.automation_jobs.db_path) as c:
        c.execute('UPDATE agent_tasks SET updated=updated-1000 WHERE id=?', (t['id'],))
    view = e.get('/api/agents').json()
    assert next(x for x in view['tasks'] if x['id'] == t['id'])['status'] == 'error'


def test_home_chat_works_without_picking_a_project(env):
    """처음 화면 대화: 프로젝트 없이 보내면 모든 프로젝트를 work_ 도구의 project 인자로 다룬다."""
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '처음 화면 시험'})
    member = e.post('/api/agents/teams', json={'preset': '일정'}).json()['teams'][0]['agents'][0]
    assert e.get('/automation/api/projects').json()['personal_ai']['cli'] is False
    w = pc(app, e)
    w.post('/api/automation/worker/poll', json={'ready': True})   # 일이 없으면 PC 준비만 알린다
    assert e.get('/automation/api/projects').json()['personal_ai']['cli'] is True
    chat = e.post('/api/automation/jobs', json={'message': '이번 주 전체 현황 알려 줘'}).json()
    job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    assert job['id'] == chat['id'] and job['project'] == ''
    assert '처음 화면' in job['system_prompt'] and 'work_task_action' in job['system_prompt'] and 'propose_action(실행 카드)' not in job['system_prompt']
    tools = {t['name']: t for t in w.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert {'work_list_projects', 'work_get_status', 'work_task_action', 'report_get_my_report', 'team_status', 'team_delegate'} <= set(tools)
    assert not set(tools) & {'propose_action', 'list_tasks', 'add_task_note'}   # 한 프로젝트에 묶인 기본 도구는 없다
    assert 'project' in tools['team_delegate']['inputSchema']['required']
    status = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'work_get_status', 'arguments': {'project': '처음 화면 시험'}})
    assert status.status_code == 200, status.text
    assert w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'list_tasks', 'arguments': {}}).status_code == 400
    # 실행 카드가 없으니 분명한 변경도 미리보기부터 보여 주고, 확인받은 뒤에만 바꾼다
    add = {'project': '처음 화면 시험', 'action': 'add_task', 'params': {'id': 'WBS-9', 'name': '처음 화면에서 등록'}}
    preview = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'work_task_action', 'arguments': add}).json()
    assert preview['status'] == 'needs_confirmation'
    tasks = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'work_list_tasks', 'arguments': {'project': '처음 화면 시험'}}).text
    assert 'WBS-9' not in tasks
    done = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'work_task_action', 'arguments': {**add, 'confirmed': True}}).json()
    assert done['status'] == 'done'
    missing = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'team_delegate', 'arguments': {'agent_id': member['id'], 'request': 'x'}})
    assert missing.status_code == 422
    handed = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'team_delegate', 'arguments': {'agent_id': member['id'], 'request': '마감 점검', 'project': '처음 화면 시험'}})
    assert handed.status_code == 200, handed.text
    assert e.get(f"/api/agents/tasks/{handed.json()['task_id']}").json()['project'] == '처음 화면 시험'


def test_company_server_seeds_six_default_teams_once(env, monkeypatch):
    """2.34.0: 회사 서버는 기본 6팀(역할 포함)을 사람마다 한 번 만들고, 대표는 필요한 팀만 쓰라는 규칙을 받는다."""
    app, a, e, f, *_ = env
    monkeypatch.setenv('WEEKNOTE_AGENT_DEFAULTS', '1')
    teams = e.get('/api/agents').json()['teams']
    assert [t['name'] for t in teams] == ['기획팀', '개발팀', '디자인팀', '마케팅팀', '법무팀', '회계팀']
    assert all(len(t['agents']) == 2 and all(m['role'] for m in t['agents']) for t in teams)
    law = next(t for t in teams if t['name'] == '법무팀')
    e.delete(f"/api/agents/teams/{law['id']}")
    assert '법무팀' not in [t['name'] for t in e.get('/api/agents').json()['teams']]   # 지운 팀은 다시 만들지 않는다
    from server import agents
    with __import__('server.db', fromlist=['connection']).connection(app.state.automation.db_path) as c:
        u = dict(c.execute("SELECT * FROM users WHERE name='alice'").fetchone())
        lead, ts = agents.roster(c, u)
    block = agents.lead_block(u, lead, ts)
    assert '그 분야 팀에만' in block and '관련 없는 팀은 부르지 마' in block and '개발팀' in block


def test_each_agent_has_its_own_model_and_effort_from_my_pc_account(env):
    """에이전트마다 AI·모델·추론 깊이를 고른다. 모델 목록은 내 PC 연결 프로그램이 알려 준 내 계정의 것, 맡긴 일은 그 모델·노력으로 PC에서 돈다."""
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '모델 시험'})
    w = pc(app, e)
    w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True, 'gemini': False},
                                                'models': {'codex': [{'slug': 'gpt-6.2-astra', 'name': 'GPT-6.2-Astra'}, {'slug': 'my-team-model', 'name': '우리 계정 전용'}]}})
    ov = e.get('/api/agents').json()
    codex = next(x for x in ov['ai'] if x['key'] == 'codex')
    assert 'my-team-model' in [m['key'] for m in codex['models']] and [x['key'] for x in codex['efforts']][:2] == ['', 'low']
    team = e.post('/api/agents/teams', json={'preset': '법무', 'engine': 'claude', 'model': 'opus', 'effort': 'high'}).json()['teams'][0]
    assert {(m['engine'], m['model'], m['effort']) for m in team['agents']} == {('claude', 'opus', 'high')}
    member = team['agents'][0]
    changed = e.put(f"/api/agents/members/{member['id']}", json={'engine': 'codex', 'model': 'my-team-model', 'effort': 'xhigh'}).json()
    got = next(m for m in changed['teams'][0]['agents'] if m['id'] == member['id'])
    assert (got['engine'], got['model'], got['effort']) == ('codex', 'my-team-model', 'xhigh')
    assert e.put(f"/api/agents/members/{member['id']}", json={'engine': 'claude', 'model': 'no-such-model'}).status_code == 422
    assert e.put(f"/api/agents/members/{member['id']}", json={'effort': 'extreme'}).status_code == 422
    lead = e.put('/api/agents/lead', json={'name': '대표', 'instructions': '', 'engine': 'claude', 'model': 'sonnet', 'effort': 'low'}).json()['lead']
    assert (lead['model'], lead['effort']) == ('sonnet', 'low')
    assert e.get('/api/chat-sessions/options').json()['default'] == {'engine': 'claude', 'model': 'sonnet', 'effort': 'low'}
    t = e.post('/api/agents/tasks', json={'agent_id': member['id'], 'project': '모델 시험', 'request': '계약 조항 검토'}).json()
    job = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True, 'gemini': False}}).json()['job']
    assert job and (job['engine'], job['model'], job['effort']) == ('codex', 'my-team-model', 'xhigh')
