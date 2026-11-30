from test_app import env,client,PASSWORD
from fastapi.testclient import TestClient

def test_username_lookup_exact_active_minimal_and_limited(env):
    app,a,e,_,_,ids=env; c=client(app)
    assert c.post('/api/recovery/username',json={'name':'alice','team':'SI팀'}).json()['accounts']==[{'username':'alice','rank':'','position':'사원'}]
    assert c.post('/api/recovery/username',json={'name':'ali','team':'SI팀'}).json()['accounts']==[]
    assert c.post('/api/recovery/username',json={'name':'alice','team':'AI개발팀'}).json()['accounts']==[]
    a.put(f"/api/users/{ids['alice']}",json={'active':False})
    assert c.post('/api/recovery/username',json={'name':'alice','team':'SI팀'}).json()['accounts']==[]
    for _ in range(16): assert c.post('/api/recovery/username',json={'name':'alice','team':'SI팀'}).status_code==200
    assert c.post('/api/recovery/username',json={'name':'alice','team':'SI팀'}).status_code==429

def test_self_reset_with_username_name_and_new_password(env):
    app,a,e,f,_,ids=env; c=client(app)
    token=e.post('/api/connections',json={'app':'code','label':'test'}).json()['token']
    m=TestClient(app,headers={'Authorization':'Bearer '+token})
    body={'username':' ALICE ','name':' alice ','password':'1234','confirm':'1234'}
    response=c.post('/api/recovery/password',json=body)
    assert response.status_code==200, response.text
    assert 'message' in response.json()
    assert c.get('/api/me').json()['user'] is None
    assert e.get('/api/projects').status_code==401
    assert m.post('/api/mcp/whoami',json={}).status_code==401
    assert f.get('/api/projects').status_code==200
    assert a.get('/api/users').status_code==200
    assert c.post('/api/login',json={'username':'alice','password':PASSWORD}).status_code==401
    assert c.post('/api/login',json={'username':'alice','password':'1234'}).status_code==200
    assert not c.get('/api/me').json()['user']['must_change']
    assert c.get('/api/projects').status_code==200


def test_invalid_self_reset_preserves_password_and_sessions(env):
    app,a,e,_,_,ids=env; c=client(app)
    base={'username':'alice','name':'alice','password':'new-password','confirm':'new-password'}
    for change in [{'name':'다른 이름'},{'name':'ali'},{'username':'missing'}]:
        r=c.post('/api/recovery/password',json={**base,**change})
        assert r.status_code==400
        assert r.json()['detail']=='아이디와 이름을 확인해 주세요.'
    for change in [{'confirm':'different'},{'confirm':None},{'password':'123','confirm':'123'},{'password':['bad']}]:
        assert c.post('/api/recovery/password',json={**base,**change}).status_code==422
    assert c.post('/api/recovery/password',json=base,headers={'Origin':'http://untrusted.test'}).status_code==403
    assert e.get('/api/projects').status_code==200
    assert c.post('/api/login',json={'username':'alice','password':PASSWORD}).status_code==200
    a.put(f"/api/users/{ids['alice']}",json={'active':False})
    assert c.post('/api/recovery/password',json=base).status_code==400
    a.put(f"/api/users/{ids['alice']}",json={'active':True})
    assert c.post('/api/login',json={'username':'alice','password':PASSWORD}).status_code==200


def test_self_reset_rate_limit_and_retired_request_queue(env):
    app,a,_,_,_,_=env; c=client(app)
    body={'username':'missing','name':'missing','password':'1234','confirm':'1234'}
    for _ in range(20): assert c.post('/api/recovery/password',json=body).status_code==400
    assert c.post('/api/recovery/password',json=body).status_code==429
    assert a.get('/api/recovery/requests').status_code==404
