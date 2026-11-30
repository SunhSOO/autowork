from test_app import env, client, save, WEEK
from server.reports import DEFAULT_GUIDELINES


def test_employee_creates_visible_project_and_joins_only_self(env,monkeypatch):
    monkeypatch.setattr('server.app.current_week',lambda:WEEK)
    app,a,e,f,_,ids=env
    response=e.post('/api/projects',json={'name':'직원 신규 프로젝트','description':'업무 범위',
        'members':[ids['bob'],ids['admin']], 'owner_name':'다른 담당자',
        'guidelines':'임의 기준','status':'closed'})
    assert response.status_code==200
    p=response.json()
    assert [m['id'] for m in p['members']]==[ids['alice']]
    assert p['is_member'] and p['status']=='active'
    assert p['owner_name']=='alice' and p['guidelines']==DEFAULT_GUIDELINES
    assert p['department']=='SI팀'
    assert any(row['id']==p['id'] for row in f.get('/api/projects').json())
    assert save(e,p).status_code==200
    assert save(f,p).status_code==403
    assert f.post(f"/api/projects/{p['id']}/join").status_code==200
    assert save(f,p).status_code==200
    assert e.put(f"/api/projects/{p['id']}",json={'name':'수정'}).status_code==403
    assert e.request('DELETE',f"/api/projects/{p['id']}",json={'confirm_name':p['name']}).status_code==403
    assert e.get('/api/users').status_code==403
    assert a.put(f"/api/projects/{p['id']}",json={'name':'관리자 수정'}).status_code==200
    assert client(app).post('/api/projects',json={'name':'비로그인'}).status_code==401


def test_employee_invalid_project_does_not_create_rows(env):
    _,_,e,_,_,_=env
    count=len(e.get('/api/projects').json())
    assert e.post('/api/projects',json={'name':'   '}).status_code==422
    assert len(e.get('/api/projects').json())==count
