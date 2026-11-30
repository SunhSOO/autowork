import io
from openpyxl import load_workbook
from test_app import env, save, submit, sections, WEEK, client


def test_blank_sections_and_untouched_rows_become_none(env):
    _,a,e,_,p,_=env
    body=sections()
    for section in body[1:]:
        section.update(none=False,items=[{'title':'  ','details':[' ','\n']}])
    saved=save(e,p,body)
    assert saved.status_code==200
    assert all(s['none'] and not s['items'] for s in saved.json()['sections'][1:])
    assert submit(e,p,saved.json()['version']).status_code==200
    summary=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    empty=[{'key':s['key'],'none':False,'items':[]} for s in body]
    edited=a.put(f"/api/summaries/{summary['id']}",json={'version':summary['version'],'sections':empty})
    assert edited.status_code==200 and all(s['none'] for s in edited.json()['sections'])


def test_detail_or_collaborator_without_title_is_not_silently_discarded(env):
    _,_,e,_,p,ids=env
    for item in [{'title':'','details':['작성한 상세 내용']},
                 {'title':'','details':[],'collaborators':[ids['bob']]}]:
        body=sections(); body[0]['items']=[item]
        assert save(e,p,body).status_code==422
    assert e.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['id'] is None


def test_collaborators_saved_snapshot_export_and_access(env):
    app,a,e,f,p,ids=env
    assert client(app).get('/api/colleagues').status_code==401
    directory=e.get('/api/colleagues').json()
    assert all(set(person)=={'id','name','team','rank','position'} for person in directory)
    body=sections(); body[0]['items'][0]['collaborators']=[{'id':ids['bob'],'name':'위조 이름'},ids['bob']]
    saved=save(e,p,body).json()
    expected=[{'id':ids['bob'],'name':'bob'}]
    assert saved['sections'][0]['items'][0]['collaborators']==expected
    submitted=submit(e,p,saved['version']).json()
    f.put('/api/profile',json={'name':'변경된 이름','team':'AI개발팀','position':'팀원'})
    assert e.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['sections'][0]['items'][0]['collaborators']==expected
    summary=a.post(f"/api/projects/{p['id']}/summaries",json={'week':WEEK}).json()
    assert summary['sections'][0]['items'][0]['collaborators']==expected
    for url in [f'/api/reporting/export?week={WEEK}&format=both',f"/api/summaries/{summary['id']}/export"]:
        w=load_workbook(io.BytesIO(a.get(url).content))
        assert '협업 인원: bob' in ' '.join(str(c.value or '') for s in w for row in s for c in row)
    assert f.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()['id'] is None


def test_mcp_saves_empty_sections_and_collaborators(env):
    app,_,e,_,p,ids=env
    from fastapi.testclient import TestClient
    token=e.post('/api/connections',json={'app':'code','label':'편의 기능 검증'}).json()['token']
    m=TestClient(app,headers={'Authorization':'Bearer '+token})
    body=sections()
    for section in body[1:]: section['none']=False
    body[0]['items'][0]['collaborators']=[ids['bob']]
    r=m.post('/api/mcp/save_my_report',json={'project_id':p['id'],'week':WEEK,'version':0,'guideline_version':p['guideline_version'],'sections':body})
    assert r.status_code==200
    current=e.get(f"/api/projects/{p['id']}/report?week={WEEK}").json()
    assert current['sections'][0]['items'][0]['collaborators']==[{'id':ids['bob'],'name':'bob'}]
    assert all(s['none'] for s in current['sections'][1:])
