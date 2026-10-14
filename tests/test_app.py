import io
import copy
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

WEEK = '2026-10-12'
PASSWORD = 'correct-horse-2026!'
HEADERS = {'X-Requested-With': 'Weeknote'}

def client(app):
    return TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234), headers=HEADERS)

@pytest.fixture
def env(tmp_path):
    from server.app import create_app
    app = create_app(tmp_path / 'test.sqlite3')
    a, e, f = client(app), client(app), client(app)
    assert a.post('/api/setup', json={'username':'admin','name':'관리자','password':PASSWORD}).status_code == 200
    for c, name in [(e,'alice'),(f,'bob')]:
        assert c.post('/api/signup', json={'username':name,'name':name,'password':PASSWORD,'role':'admin'}).status_code == 200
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

def test_signup_does_not_grant_admin_and_duplicate_rejected(env):
    _,a,e,f,p,ids=env
    assert e.get('/api/me').json()['user']['role']=='employee'
    assert e.post('/api/projects',json={'name':'침입','members':[]}).status_code==403
    assert e.get('/api/users').status_code==403
    assert e.post('/api/signup',json={'username':'ALICE','name':'duplicate','password':PASSWORD}).status_code==409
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
    assert e.get(f"/api/projects/{q['id']}").status_code==403

def test_report_is_owned_and_optimistic(env):
    _,a,e,f,p,ids=env
    r=save(e,p); assert r.status_code==200
    assert save(e,p,version=0).status_code==409
    assert f.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['version']==0
    assert e.get(f"/api/projects/{p['id']}/review?week={WEEK}").status_code==403
    assert a.get(f"/api/projects/{p['id']}/review?week={WEEK}").json()['reports'][0]['state']=='draft'

def test_submit_requires_complete_sections_and_confirm_and_is_idempotent(env):
    _,a,e,f,p,ids=env
    incomplete=sections(); incomplete[-1]['none']=False
    r=save(e,p,incomplete).json()
    assert submit(e,p,r['version']).status_code==422
    r=save(e,p,version=r['version']).json()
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
    assert wb.sheetnames==['종합 주간보고','직원별 상세','이슈사항']
    assert any('=SUM(1,2)' in str(c.value) for row in wb.worksheets[0] for c in row)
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
    assert m.post('/api/mcp/get_guidelines',json={'project_id':p['id']}).status_code==403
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

