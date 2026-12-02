"""일봄 화면 대화창에서도 연결 대화와 같은 업무·주간보고 기능을 쓴다 (server/chat_scope.py)."""
import json
import os
import subprocess
from pathlib import Path

from test_app import env, client, sections
from test_agents import pc

ROOT = Path(__file__).resolve().parents[1]


def chat_job(app, e, project, message='무엇이든'):
    w = pc(app, e)
    w.post('/api/automation/worker/poll', json={'ready': True})
    made = e.post('/api/automation/jobs', json={'project': project, 'message': message})
    assert made.status_code == 200, made.text
    job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    assert job['id'] == made.json()['id']
    return w, job


def use(w, job, name, **args):
    r = w.post('/api/automation/worker/call', json={'id': job['id'], 'name': name, 'arguments': args})
    assert r.status_code == 200, r.text
    return r.json()


def test_chat_panel_has_every_connector_feature(env):
    app, a, e, f, p, ids = env
    e.post('/automation/api/project/create', json={'name': '대화 전체'})
    e.post('/automation/api/project/create', json={'name': '다른 프로젝트'})
    w, job = chat_job(app, e, '대화 전체')
    prompt = job['system_prompt']
    assert '# 규칙' in prompt and '일봄' in prompt and '지금 화면의 프로젝트: 대화 전체' in prompt and 'add_task' in prompt   # 실행 카드 action 목록
    for gone in ('다른 프로젝트를 물으면 답하지 말고', 'WBS 엑셀 만들기 등은 실행할 수 없어'):
        assert gone not in prompt
    names = {t['name'] for t in w.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert {'propose_action', 'team_delegate', 'work_show_calendar', 'work_make_wbs_excel', 'work_submit_document',
            'work_export_hwpx', 'work_list_forms', 'work_add_record', 'report_whoami', 'report_list_projects', 'report_save_my_report',
            'report_submit_my_report'} <= names
    # 실행 카드·팀 도구가 대신하는 것, PC 경로·PC 저장 전용인 것, 연결 대화 전용 작성 요청은 뺀다. 관리자 도구는 관리자만.
    assert not names & {'work_task_action', 'work_add_files', 'work_save_to_pc', 'work_attach_upload', 'work_agent_delegate',
                        'report_get_writing_request', 'report_create_summary', 'work_weekly_standard_hwpx'}
    # 다른 프로젝트도 project 인자로 본다
    status = use(w, job, 'work_get_status', project='다른')
    assert status['project'] == '다른 프로젝트'
    cal = use(w, job, 'work_show_calendar', project='대화 전체')
    assert 'markdown' in cal
    # 기록 넣기도 대화창에서 실제로 들어간다
    use(w, job, 'work_add_record', project='대화 전체', kind='meeting', title='12월 회의', text='회의: 최종보고서 제출 일정을 2026-12-20로 조정 요청')
    assert '12월 회의' in json.dumps(use(w, job, 'work_list_records', project='대화 전체'), ensure_ascii=False)
    # 주간보고도 대화창에서 쓴다
    week = use(w, job, 'report_whoami')['week']
    projects = use(w, job, 'report_list_projects')
    mine = [x for x in (projects if isinstance(projects, list) else projects.get('projects', [])) if x['id'] == p['id']]
    assert mine
    got = use(w, job, 'report_get_my_report', project_id=p['id'], week=week)
    guide = use(w, job, 'report_get_guidelines', project_id=p['id'])
    saved = use(w, job, 'report_save_my_report', project_id=p['id'], week=week, version=got.get('version') or 0,
                guideline_version=guide['guideline_version'], sections=sections('대화창에서 쓴 업무'))
    assert '대화창에서 쓴 업무' in json.dumps(use(w, job, 'report_get_my_report', project_id=p['id'], week=week), ensure_ascii=False), saved
    assert w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'report_create_summary', 'arguments': {'project_id': p['id'], 'week': week}}).status_code == 400
    assert w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'report_get_my_report', 'arguments': {'project_id': 'x'}}).status_code == 422
    # 진행 표시는 도구마다 알아보기 쉬운 이름으로
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'tool', 'name': 'mcp__gailab__work_show_calendar', 'label': '프로젝트 기록 확인'}})
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'tool', 'name': 'mcp__gailab__unknown', 'label': '프로젝트 기록 확인'}})
    events = e.get('/api/automation/jobs/' + job['id']).json()['events']
    assert [x['label'] for x in events if x['t'] == 'tool'] == ['일정 달력', '프로젝트 기록 확인']


def test_team_members_only_get_extra_read_tools(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '팀원 범위'})
    writer = e.post('/api/agents/teams', json={'preset': '문서'}).json()['teams'][0]['agents'][0]
    e.post('/api/agents/tasks', json={'agent_id': writer['id'], 'project': '팀원 범위', 'request': '현황 정리'})
    w = pc(app, e)
    job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    names = {t['name'] for t in w.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert {'work_get_status', 'work_show_calendar', 'report_get_my_report', 'work_save_document'} <= names
    assert not names & {'work_review_change', 'work_submit_document', 'work_add_record', 'report_save_my_report', 'report_submit_my_report', 'propose_action'}
    assert w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'work_add_record', 'arguments': {'project': '팀원 범위', 'text': 'x'}}).status_code == 400


def test_weekly_tool_definitions_match_the_connector():
    out = subprocess.run(['node', str(ROOT / 'connectors/bridge.mjs')], input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n',
                         capture_output=True, encoding='utf-8', env={**os.environ, 'WEEKNOTE_URL': '', 'WEEKNOTE_TOKEN': ''}, timeout=30)
    tools = json.loads(out.stdout.splitlines()[0])['result']['tools']
    assert tools == json.loads((ROOT / 'server/weekly_tools.json').read_text(encoding='utf-8'))
