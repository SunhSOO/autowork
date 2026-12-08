"""회사 기본정보(server/company_info.py)와 팀원 에이전트의 양식 쓰기 도구."""
from test_app import env
from test_agents import pc
from test_chat_scope import chat_job, use


def test_admin_saves_company_info_and_everyone_reads(env):
    app, a, e, *_ = env
    empty = e.get('/api/company-info').json()
    assert [x['label'] for x in empty['fields']][:3] == ['회사명', '영문 회사명', '대표자'] and not any(x['value'] for x in empty['fields'])
    # 직원은 못 바꾼다
    assert e.put('/api/company-info', json={'values': {'ceo': '홍길동'}}).status_code == 403
    r = a.put('/api/company-info', json={'values': {'name': ' ㈜예시회사 ', '대표자': '홍길동', 'type': '법인'}, 'extra': [{'label': '주거래 은행', 'value': '○○은행'}]})
    assert r.status_code == 200, r.text
    got = {x['key']: x['value'] for x in e.get('/api/company-info').json()['fields']}
    assert got['name'] == '㈜예시회사' and got['ceo'] == '홍길동' and got['type'] == '법인'
    assert e.get('/api/company-info').json()['extra'] == [{'label': '주거래 은행', 'value': '○○은행'}]
    # 빈 값은 지움, 모르는 칸 이름은 거절
    a.put('/api/company-info', json={'values': {'ceo': ''}})
    assert {x['key']: x['value'] for x in a.get('/api/company-info').json()['fields']}['ceo'] == ''
    assert a.put('/api/company-info', json={'values': {'좋아하는 색': '보라'}}).status_code == 422


def test_company_info_tools_in_chat(env):
    app, a, e, *_ = env
    a.put('/api/company-info', json={'values': {'name': '㈜예시회사', 'biz_no': '000-00-00000'}})
    e.post('/automation/api/project/create', json={'name': '회사 칸'})
    w, job = chat_job(app, e, '회사 칸')
    info = use(w, job, 'work_company_info')
    assert info['company'] == {'회사명': '㈜예시회사', '사업자등록번호': '000-00-00000'}
    assert '대표자' in info['empty'] and '회사 정보' in info['where_to_fill']
    assert '회사 정보' in job['system_prompt'] and 'kordoc' in job['system_prompt']
    # 직원(alice)에게는 저장 도구가 없고, 관리자는 대화로 저장한다: 먼저 미리보기, confirmed 뒤 저장
    assert w.post('/api/automation/worker/call', json={'id': job['id'], 'name': 'work_company_info_save', 'arguments': {'values': {'대표자': 'x'}}}).status_code in (400, 403)
    w, job = chat_job(app, a, '회사 칸')
    prev = use(w, job, 'work_company_info_save', values={'대표자': '홍길동'})
    assert prev['status'] == 'needs_confirmation' and prev['changes'][0]['칸'] == '대표자'
    assert {x['key']: x['value'] for x in a.get('/api/company-info').json()['fields']}['ceo'] == ''
    assert use(w, job, 'work_company_info_save', values={'대표자': '홍길동'}, confirmed=True)['status'] == 'saved'
    assert use(w, job, 'work_company_info')['company']['대표자'] == '홍길동'


def test_team_members_can_write_forms(env):
    """2026-12-07: 문서기획 담당이 work_form_write 가 없어 결과보고서 첫 장을 채우지 못했다."""
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '양식 팀원'})
    reader = e.post('/api/agents/teams', json={'preset': '문서'}).json()['teams'][0]['agents'][0]
    e.post('/api/agents/tasks', json={'agent_id': reader['id'], 'project': '양식 팀원', 'request': '첫 장 채우기'})
    w = pc(app, e)
    job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    names = {t['name'] for t in w.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert {'work_form_outline', 'work_form_write', 'work_export_hwpx', 'work_company_info'} <= names
    assert not names & {'work_company_info_save', 'work_review_change', 'work_submit_document'}
