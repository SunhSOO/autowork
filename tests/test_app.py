import io
import copy
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

WEEK = '2026-10-12'
PASSWORD = 'correct-horse-2026!'
HEADERS = {'X-Requested-With': 'Weeknote'}

def join(admin, c, body):
    """가입 → 관리자 승인 → 로그인. 새 계정은 관리자가 승인해야 쓸 수 있다(2.14.1, 회사 밖에서도 열리면서)."""
    r = c.post('/api/signup', json=body)
    assert r.status_code == 200 and r.json().get('pending'), r.text
    uid = next(u['id'] for u in admin.get('/api/users').json() if u['username'] == body['username'].strip().lower())
    assert admin.put(f'/api/users/{uid}', json={'active': True}).status_code == 200
    assert c.post('/api/login', json={'username': body['username'], 'password': body['password']}).status_code == 200
    return r


from contextlib import contextmanager


@contextmanager
def admin_http(base_url, password='admin'):
    import httpx
    with httpx.Client(base_url=base_url, headers={'X-Requested-With': 'Weeknote'}) as h:
        assert h.post('/api/login', json={'username': 'admin', 'password': password}).status_code == 200
        yield h


def client(app):
    return TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234), headers=HEADERS)

@pytest.fixture
def env(tmp_path):
    from server.app import create_app
    app = create_app(tmp_path / 'test.sqlite3')
    a, e, f = client(app), client(app), client(app)
    assert a.post('/api/setup', json={'username':'admin','name':'관리자','password':PASSWORD}).status_code == 200
    for c, name in [(e,'alice'),(f,'bob')]:
        join(a, c, {'username':name,'name':name,'password':PASSWORD,'role':'admin','team':'SI팀','position':'사원'})
    users = a.get('/api/users').json()
    ids = {u['username']:u['id'] for u in users}
    p = a.post('/api/projects',json={'name':'프로젝트 A','description':'내부 업무','members':[ids['alice'],ids['bob']]}).json()
    return app,a,e,f,p,ids

def sections(title='인증 개발'):
    return [{'key':k,'none': k != 'done','items':[{'title':title,'details':['인증 기능 완료','테스트 진행']} ] if k=='done' else []} for k in ['done','progress','next','other','issues']]

def save(e,p,body=None,version=0):
    return e.put(f"/api/projects/{p['id']}/report",json={'week':WEEK,'version':version,'guideline_version':p['guideline_version'],'sections':body or sections()})

def submit(e,p,v):
    return e.post(f"/api/projects/{p['id']}/submit",json={'week':WEEK,'version':v,'confirmed':True,'request_key':'submit-1'})

def test_employee_revises_and_deletes_own_report_after_finalization(env):
    _,a,e,f,p,ids=env
    r=submit(e,p,save(e,p).json()['version']).json()
    req=e.post(f"/api/projects/{p['id']}/claude-request",json={'week':WEEK})
    assert req.status_code==409
    s=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    s=a.post(f"/api/summaries/{s['id']}/finalize",json={'version':s['version'],'allow_missing':True}).json()
    frozen=copy.deepcopy(s['sources'])
    url=f"/api/projects/{p['id']}/report"
    body={'week':WEEK,'version':r['version'],'confirmed':True,'user_id':ids['alice']}
    assert f.post(url+'/revise',json=body).status_code in (404,409)
    assert f.request('DELETE',url,json=body).status_code in (404,409)
    assert e.post(url+'/revise',json={**body,'version':0}).status_code==409
    assert e.post(url+'/revise',json={**body,'confirmed':False}).status_code==422
    revised=e.post(url+'/revise',json=body)
    assert revised.status_code==200, revised.text
    revised=revised.json()
    assert revised['state']=='draft' and revised['version']>r['version']
    assert revised['sections']==r['sections']
    assert save(f,p).status_code==409  # Closed week stays closed for never-submitted employees.
    assert save(e,p,version=r['version']).status_code==409
    assert a.get(f"/api/summaries/{s['id']}").json()['stale']
    review=a.get(f"/api/projects/{p['id']}/review?week={WEEK}").json()
    assert review['closed'] and review['summaries'][0]['stale']
    saved=save(e,p,sections('수정 후 재제출'),revised['version']).json()
    submitted=submit(e,p,saved['version']).json()
    assert submitted['state']=='submitted'
    assert e.request('DELETE',url,json=body).status_code==409
    body['version']=submitted['version']
    assert e.request('DELETE',url,json={**body,'confirmed':False}).status_code==422
    deleted=e.request('DELETE',url,json=body)
    assert deleted.status_code==200,deleted.text
    deleted=deleted.json()
    assert deleted['deleted'] and all(not x['items'] for x in deleted['sections'])
    assert submit(e,p,deleted['version']).status_code==409
    assert e.get(f'/api/reporting?week={WEEK}').json()['reports']==[]
    assert e.get(f'/api/reporting?week={WEEK}').json()['targets'][0]['state']=='empty'
    old=a.get(f"/api/summaries/{s['id']}").json()
    assert old['state']=='final' and old['stale'] and old['sources']==frozen
    wb=load_workbook(io.BytesIO(a.get(f"/api/summaries/{s['id']}/export").content))
    assert any('인증 개발' in str(c.value) for sh in wb for row in sh for c in row)
    assert not any('수정 후 재제출' in str(c.value) for sh in wb for row in sh for c in row)
    assert save(e,p,version=0).status_code==409
    recreated=save(e,p,sections('삭제 후 새 보고'),deleted['version']).json()
    assert not recreated.get('deleted') and recreated['version']>deleted['version']
    assert submit(e,p,recreated['version']).status_code==200

def test_delete_invalidates_requests_and_cannot_target_another_employee(env):
    app,a,e,f,p,ids=env
    r=save(e,p).json()
    other=save(f,p,sections('다른 직원 업무')).json()
    request=e.post(f"/api/projects/{p['id']}/claude-request",json={'week':WEEK}).json()
    from urllib.parse import urlparse,parse_qs
    link=urlparse(request['vscode_url'])
    assert link.scheme=='vscode' and link.netloc=='anthropic.claude-code' and link.path=='/open'
    assert parse_qs(link.query)=={'prompt':[request['prompt']]}
    conn=e.post('/api/connections',json={'app':'code','label':'test'}).json()
    m=TestClient(app,headers={'Authorization':'Bearer '+conn['token']})
    deleted=e.request('DELETE',f"/api/projects/{p['id']}/report",json={'week':WEEK,'version':r['version'],'confirmed':True,'user_id':ids['bob']})
    assert deleted.status_code==200
    assert f.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()==other
    assert m.post('/api/mcp/get_writing_request',json={'request_id':request['id']}).status_code==404
    assert m.post('/api/mcp/save_my_report',json={'project_id':p['id'],'week':WEEK,'version':r['version'],'guideline_version':1,'sections':sections()}).status_code==409

def test_signup_does_not_grant_admin_and_duplicate_rejected(env):
    _,a,e,f,p,ids=env
    assert e.get('/api/me').json()['user']['role']=='employee'
    assert e.put(f"/api/projects/{p['id']}",json={'name':'권한 없는 수정'}).status_code==403
    assert e.get('/api/users').status_code==403
    assert e.post('/api/signup',json={'username':'ALICE','name':'duplicate','password':PASSWORD,'team':'SI팀','position':'사원'}).status_code==409
    assert a.post('/api/setup',json={'username':'newadmin','name':'x','password':PASSWORD}).status_code==409

def test_setup_is_local_only_and_cross_origin_mutation_rejected(tmp_path):
    from server.app import create_app
    app=create_app(tmp_path/'remote.sqlite3')
    remote=TestClient(app,client=('10.0.0.8',3),headers=HEADERS)
    assert remote.post('/api/setup',json={'username':'admin','name':'a','password':PASSWORD}).status_code==403
    local=client(app)
    assert local.post('/api/setup',json={'username':'admin','name':'a','password':PASSWORD},headers={'Origin':'https://evil.example'}).status_code==403

def test_membership_and_project_writes_enforced(env):
    _,a,e,f,p,ids=env
    assert len(e.get('/api/projects').json())==1
    assert e.put(f"/api/projects/{p['id']}",json={'name':'hacked'}).status_code==403
    q=a.post('/api/projects',json={'name':'비공개','members':[ids['bob']]}).json()
    assert e.get(f"/api/projects/{q['id']}").status_code==200
    assert save(e,q).status_code==403

def test_report_is_owned_and_optimistic(env):
    _,a,e,f,p,ids=env
    r=save(e,p); assert r.status_code==200
    assert save(e,p,version=0).status_code==409
    assert f.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['version']==0
    assert e.get(f"/api/projects/{p['id']}/review?week={WEEK}").status_code==403
    assert a.get(f"/api/projects/{p['id']}/review?week={WEEK}").json()['reports'][0]['state']=='draft'

def test_submit_normalizes_empty_sections_requires_confirm_and_is_idempotent(env):
    _,a,e,f,p,ids=env
    incomplete=sections(); incomplete[-1]['none']=False
    r=save(e,p,incomplete).json()
    assert r['sections'][-1]['none'] is True
    assert e.post(f"/api/projects/{p['id']}/submit",json={'week':WEEK,'version':r['version'],'confirmed':False,'request_key':'no'}).status_code==422
    submitted=submit(e,p,r['version']); assert submitted.status_code==200
    assert submit(e,p,r['version']).json()['version']==submitted.json()['version']
    assert save(e,p,version=submitted.json()['version']).status_code==409

def test_summary_export_freezes_sources_and_text_not_formula(env):
    _,a,e,f,p,ids=env
    r=save(e,p,sections('=SUM(1,2)')).json(); submit(e,p,r['version'])
    s=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    assert s['source_count']==1 and s['target_count']==2
    assert a.post(f"/api/summaries/{s['id']}/finalize",json={'version':s['version'],'allow_missing':False}).status_code==409
    s=a.post(f"/api/summaries/{s['id']}/finalize",json={'version':s['version'],'allow_missing':True}).json()
    assert s['state']=='final'
    raw=a.get(f"/api/summaries/{s['id']}/export"); assert raw.status_code==200
    wb=load_workbook(io.BytesIO(raw.content))
    assert wb.sheetnames==['요약 대시보드','종합 주간보고','직원별 상세','이슈사항','제출 현황']
    assert any('=SUM(1,2)' in str(c.value) for row in wb['종합 주간보고'] for c in row)
    assert not any(c.data_type=='f' for sh in wb for row in sh for c in row)
    assert e.get(f"/api/summaries/{s['id']}/export").status_code==403
    assert a.post(f"/api/projects/{p['id']}/reopen",json={'week':WEEK}).status_code==200
    report=a.get(f"/api/projects/{p['id']}/review?week={WEEK}").json()['reports'][0]
    assert a.post(f"/api/reports/{report['id']}/request-changes",json={'reason':'내용 보완'}).status_code==200
    revised=save(e,p,sections('수정된 내용'),report['version']+1).json(); submit(e,p,revised['version'])
    old=a.get(f"/api/summaries/{s['id']}").json()
    assert old['stale'] is True
    assert '=SUM(1,2)' in str(old['sources']) and '수정된 내용' not in str(old['sources'])

def test_connector_revocation_and_membership_apply_immediately(env):
    app,a,e,f,p,ids=env
    conn=e.post('/api/connections',json={'app':'desktop','label':'내 컴퓨터'}).json()
    m=TestClient(app,headers={'Authorization':'Bearer '+conn['token']})
    assert m.post('/api/mcp/whoami',json={}).status_code==200
    assert e.get('/api/connections').json()[0]['last_seen']
    assert 'token' not in e.get('/api/connections').json()[0]
    assert m.post('/api/mcp/list_projects',json={}).json()[0]['id']==p['id']
    assert f.delete(f"/api/connections/{conn['id']}").status_code==404
    assert a.put(f"/api/projects/{p['id']}",json={'members':[ids['bob']]}).status_code==200
    assert m.post('/api/mcp/get_guidelines',json={'project_id':p['id']}).status_code==200
    assert m.post('/api/mcp/get_my_report',json={'project_id':p['id'],'week':WEEK}).status_code==403
    assert e.delete(f"/api/connections/{conn['id']}").status_code==200
    assert m.post('/api/mcp/whoami',json={}).status_code==401

def test_disable_user_revokes_sessions(env):
    _,a,e,f,p,ids=env
    assert a.put(f"/api/users/{ids['alice']}",json={'active':False}).status_code==200
    assert e.get('/api/projects').status_code==401

def test_guidelines_stale_and_project_closed_block_writes(env):
    _,a,e,f,p,ids=env
    new=a.put(f"/api/projects/{p['id']}",json={'guidelines':p['guidelines']+'\n추가 규칙'}).json()
    assert save(e,p).status_code==409
    assert save(e,new).status_code==200
    a.put(f"/api/projects/{p['id']}",json={'status':'closed'})
    assert save(e,new,version=1).status_code==409

def test_report_week_and_sections_validation(env):
    _,a,e,f,p,ids=env
    assert e.get(f"/api/projects/{p['id']}/report?week=2026-10-13").status_code==422
    assert save(e,p,[{'key':'done','none':False,'items':[]}]).status_code==422

def test_password_reset_and_own_password_change(env):
    _,a,e,f,p,ids=env
    assert e.post('/api/password',json={'current':'wrong','password':'new-correct-password'}).status_code==400
    assert a.post(f"/api/users/{ids['alice']}/reset",json={'password':'temporary-password-123'}).status_code==200
    assert e.get('/api/projects').status_code==401
    assert e.post('/api/login',json={'username':'alice','password':'temporary-password-123'}).status_code==200
    assert e.get('/api/projects').status_code==403
    assert e.post('/api/password',json={'current':'temporary-password-123','password':PASSWORD}).status_code==200
    assert e.get('/api/projects').status_code==200

def test_target_changes_invalidate_summary_and_excluded_reports_are_not_compiled(env):
    _,a,e,f,p,ids=env
    r=save(e,p).json(); submit(e,p,r['version'])
    a.put(f"/api/projects/{p['id']}/targets",json={'week':WEEK,'targets':[ids['alice']]})
    s=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    a.put(f"/api/projects/{p['id']}/targets",json={'week':WEEK,'targets':[ids['alice'],ids['bob']]})
    assert a.get(f"/api/summaries/{s['id']}").json()['stale'] is True
    assert a.post(f"/api/summaries/{s['id']}/finalize",json={'version':s['version'],'allow_missing':False}).status_code==409
    r=save(f,p).json(); submit(f,p,r['version'])
    a.put(f"/api/projects/{p['id']}/targets",json={'week':WEEK,'targets':[ids['alice']]})
    s=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    assert [r['user_id'] for r in s['sources']]==[ids['alice']]
    assert s['stale'] is False


def test_summary_accepts_aggregate_larger_than_individual_report(env):
    _,a,e,f,p,ids=env
    body=sections(); body[0]['items']=[{'title':f'업무 {i}','details':['확인 완료']} for i in range(60)]
    for c in [e,f]:
        r=save(c,p,body).json(); submit(c,p,r['version'])
    s=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    assert len(s['sections'][0]['items'])==120
    result=a.put(f"/api/summaries/{s['id']}",json={'version':s['version'],'sections':s['sections']})
    assert result.status_code==200
    assert a.post(f"/api/summaries/{s['id']}/finalize",json={'version':result.json()['version']}).status_code==200


def test_excel_metadata_is_literal(env):
    _,a,e,f,p,ids=env
    a.put(f"/api/projects/{p['id']}",json={'name':'=1+1','department':'=2+2'})
    r=save(e,p).json(); submit(e,p,r['version'])
    s=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    wb=load_workbook(io.BytesIO(a.get(f"/api/summaries/{s['id']}/export").content))
    assert not any(cell.data_type=='f' for sh in wb for row in sh for cell in row)


def test_mcp_report_mutations_are_audited(env,tmp_path):
    app,a,e,f,p,ids=env
    token=e.post('/api/connections',json={'app':'code','label':'audit-test'}).json()['token']
    m=TestClient(app,headers={'Authorization':'Bearer '+token})
    r=m.post('/api/mcp/save_my_report',json={'project_id':p['id'],'week':WEEK,'version':0,'guideline_version':1,'sections':sections()}).json()
    assert m.post('/api/mcp/submit_my_report',json={'project_id':p['id'],'week':WEEK,'version':r['version'],'confirmed':True,'request_key':'mcp-audit'}).status_code==200
    from server.db import connection
    with connection(tmp_path/'test.sqlite3') as c:
        actions={r[0] for r in c.execute('SELECT action FROM audit WHERE user_id=?',(ids['alice'],))}
    assert {'report_saved','report_submitted'}<=actions


def test_claude_request_is_owned_and_context_uses_latest_report(env):
    app,a,e,f,p,ids=env
    assert e.get('/static/report-merge.mjs').headers['content-type'].startswith('application/javascript')
    r=save(e,p).json()
    response=e.post(f"/api/projects/{p['id']}/claude-request",json={'week':WEEK})
    assert response.status_code==200
    request=response.json()
    assert request['desktop_url'].startswith('claude://claude.ai/new?q=')
    assert request['code_url'].startswith('claude://code/new?q=')
    assert request['id'] in request['prompt']
    assert '인증 개발' not in request['prompt']
    token=e.post('/api/connections',json={'app':'desktop','label':'request-test'}).json()['token']
    m=TestClient(app,headers={'Authorization':'Bearer '+token})
    other=f.post('/api/connections',json={'app':'desktop','label':'other'}).json()['token']
    n=TestClient(app,headers={'Authorization':'Bearer '+other})
    assert n.post('/api/mcp/get_writing_request',json={'request_id':request['id']}).status_code==404
    r=save(e,p,sections('최신 웹 편집'),r['version']).json()
    result=m.post('/api/mcp/get_writing_request',json={'request_id':request['id']})
    assert result.status_code==200
    context=result.json()
    assert context['report']['version']==r['version']
    assert context['report']['sections'][0]['items'][0]['title']=='최신 웹 편집'
    assert context['date_from']==WEEK and context['date_to']=='2026-10-18'
    assert context['user']['id']==ids['alice']
    saved=m.post('/api/mcp/save_my_report',json={'project_id':p['id'],'week':WEEK,'version':r['version'],'guideline_version':1,'sections':sections('Claude 작성 결과')})
    assert saved.status_code==200
    assert e.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['sections'][0]['items'][0]['title']=='Claude 작성 결과'
    assert f.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['version']==0
    submit(e,p,saved.json()['version'])
    assert m.post('/api/mcp/get_writing_request',json={'request_id':request['id']}).status_code==409
    assert e.post(f"/api/projects/{p['id']}/claude-request",json={'week':WEEK}).status_code==409


def test_claude_request_expires_and_rechecks_membership(env,tmp_path):
    app,a,e,f,p,ids=env
    token=e.post('/api/connections',json={'app':'code','label':'request-test'}).json()['token']
    m=TestClient(app,headers={'Authorization':'Bearer '+token})
    response=e.post(f"/api/projects/{p['id']}/claude-request",json={'week':WEEK})
    assert response.status_code==200
    request=response.json()
    from server.db import connection
    with connection(tmp_path/'test.sqlite3') as c:
        c.execute('UPDATE writing_requests SET expires=0 WHERE id=?',(request['id'],))
    assert m.post('/api/mcp/get_writing_request',json={'request_id':request['id']}).status_code==410
    request=e.post(f"/api/projects/{p['id']}/claude-request",json={'week':WEEK}).json()
    a.put(f"/api/projects/{p['id']}",json={'members':[ids['bob']]})
    assert m.post('/api/mcp/get_writing_request',json={'request_id':request['id']}).status_code==403
    assert e.post(f"/api/projects/{p['id']}/claude-request",json={'week':WEEK}).status_code==403
