"""맡긴 일을 어느 AI가 처리할지(server/agent_routing.py, 3.4.0).

고장: Claude가 없는 PC만 켜져 있으면 Claude 팀원(기본 팀은 모두 Claude)에게 맡긴 일이 「대기」에서 끝없이 기다렸다.
한글 양식·kordoc 일은 회사 서버 도구라 어느 AI든 할 수 있는데도 그랬다.
"""
import time

from test_app import env, client
from test_agents import pc
from test_local_ai import ollama, MODEL
from server import agent_routing, agents
from server.db import connection

CODEX_ONLY = {'claude': False, 'codex': True, 'gemini': False}


def _setup(e, name='AI 대신'):
    e.post('/automation/api/project/create', json={'name': name})
    team = e.post('/api/agents/teams', json={'preset': '문서'}).json()['teams'][0]   # 기본은 Claude
    return team['agents'][0]


def test_codex_only_pc_takes_a_claude_members_work_and_says_so(env):
    app, a, e, *_ = env
    writer = _setup(e)
    assert writer['engine'] == 'claude'
    t = e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': 'AI 대신', 'request': '현장실사 보고서를 한글 양식으로 만들어 줘'}).json()
    w = pc(app, e)
    job = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': CODEX_ONLY}).json()['job']
    assert job and job['engine'] == 'codex' and job['model'] == ''           # Codex로 대신, 모델은 Codex 기본
    # kordoc·양식 도구는 대신 처리하는 AI에도 똑같이 간다(회사 서버 도구)
    names = {x['name'] for x in w.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert {'work_form_write', 'work_form_outline', 'work_export_hwpx', 'work_read_file'} <= names
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': '만들었어요.'}})
    done = e.get(f"/api/agents/tasks/{t['id']}").json()
    assert done['status'] == 'done' and done['engine'] == 'claude' and done['ran_engine'] == 'codex'
    assert (done['ai_name'], done['ran_ai_name']) == ('Claude', 'Codex')


def test_waits_for_another_live_pc_that_has_the_ai(env):
    app, a, e, *_ = env
    writer = _setup(e)
    claude_pc, codex_pc = pc(app, e), pc(app, e)
    claude_pc.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': False, 'gemini': False}})
    codex_pc.post('/api/automation/worker/poll', json={'ready': True, 'engines': CODEX_ONLY})
    e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': 'AI 대신', 'request': '초안'})
    uid = e.get('/api/me').json()['user']['id']
    with connection(app.state.automation.db_path) as c:
        assert agent_routing.pick_for_pc(c, uid, ['codex']) == (None, None)     # Claude PC가 켜져 있으니 그 PC를 기다린다
        t, engine = agent_routing.pick_for_pc(c, uid, ['claude'])
        assert engine == 'claude' and t['request'] == '초안'


def test_switch_a_waiting_task_to_another_ai(env):
    app, a, e, f, *_ = env
    writer = _setup(e)
    t = e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': 'AI 대신', 'request': '초안'}).json()
    assert f.post(f"/api/agents/tasks/{t['id']}/ai", json={'engine': 'codex'}).status_code == 404   # 남의 일은 못 바꾼다
    assert e.post(f"/api/agents/tasks/{t['id']}/ai", json={'engine': 'gpt'}).status_code == 422
    assert e.post(f"/api/agents/tasks/{t['id']}/ai", json={'engine': 'local'}).status_code == 422   # 회사 AI 없는 서버
    moved = e.post(f"/api/agents/tasks/{t['id']}/ai", json={'engine': 'gemini'}).json()
    assert moved['engine'] == 'gemini' and moved['status'] == 'waiting'
    # 팀원 설정은 그대로
    assert next(x for x in e.get('/api/agents').json()['teams'][0]['agents'] if x['id'] == writer['id'])['engine'] == 'claude'
    e.post(f"/api/agents/tasks/{t['id']}/cancel")
    assert e.post(f"/api/agents/tasks/{t['id']}/ai", json={'engine': 'codex'}).status_code == 409   # 기다리는 일만


def wait_task(e, tid):
    for _ in range(100):
        t = e.get(f'/api/agents/tasks/{tid}').json()
        if t['status'] in ('done', 'error'): return t
        time.sleep(.1)
    raise AssertionError('맡긴 일이 끝나지 않았어요')


def test_company_ai_member_works_without_any_pc_with_the_same_tools(env, ollama):
    app, a, e, *_ = env
    writer = _setup(e, '회사 AI 문서')
    data = e.get('/api/agents').json()
    assert data['local_ready'] and any(x['key'] == 'local' for x in data['ai']) and any(x['key'] == 'local' for x in data['engines'])
    assert e.put(f"/api/agents/members/{writer['id']}", json={'engine': 'local'}).status_code == 200
    t = e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': '회사 AI 문서', 'request': '프로젝트를 확인해 줘'}).json()
    done = wait_task(e, t['id'])
    assert done['status'] == 'done' and done['result'] == '프로젝트를 확인했어요.' and done['ran_engine'] == 'local'
    first = ollama[0]
    sent = {x['function']['name'] for x in first['tools']}
    assert {'work_form_write', 'work_export_hwpx', 'work_read_file'} <= sent      # kordoc·양식 도구를 회사 AI도 받는다
    assert "팀원 에이전트 '" in first['messages'][0]['content']
    # PC는 회사 AI의 일을 가져가지 않는다
    t2 = e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': '회사 AI 문서', 'request': '다시'}).json()
    assert pc(app, e).post('/api/automation/worker/poll', json={'ready': True, 'engines': CODEX_ONLY}).json()['job'] is None
    wait_task(e, t2['id'])


def test_waiting_pc_task_can_be_sent_to_company_ai(env, ollama):
    app, a, e, *_ = env
    writer = _setup(e, '회사 AI로')
    t = e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': '회사 AI로', 'request': '프로젝트 확인'}).json()
    assert t['status'] == 'waiting'                                    # PC가 없어 기다린다
    moved = e.post(f"/api/agents/tasks/{t['id']}/ai", json={'engine': 'local'}).json()
    assert moved['engine'] == 'local'
    assert wait_task(e, t['id'])['status'] == 'done'


def test_chat_tool_switches_task_ai(env):
    app, a, e, *_ = env
    from test_work_tools import connect, call
    writer = _setup(e, '대화로 바꾸기')
    t = e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': '대화로 바꾸기', 'request': '초안'}).json()
    m = connect(app, e)
    r = call(m, 'change_task_ai', task_id=t['id'], ai='codex')
    assert r.status_code == 200, r.text
    assert e.get(f"/api/agents/tasks/{t['id']}").json()['engine'] == 'codex'
    from server.chat_scope import LABELS
    assert LABELS['work_change_task_ai'] == '맡긴 일 AI 바꾸기'
