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


def outside(app):
    """회사 밖(인터넷)에서 온 것처럼: 사내망이 아닌 주소."""
    return TestClient(app, base_url='http://127.0.0.1', client=('203.0.113.7', 1234), headers={'X-Requested-With': 'Weeknote'})


def test_outside_sees_request_form_first_and_admin_gets_the_request(env):
    """고장: 회사 밖에서 비밀번호 재설정 창을 다 채워 누른 뒤에야 「회사 안에서만」이라고 막혔다(3.4.0)."""
    app,a,e,f,_,ids=env; o=outside(app)
    assert client(app).get('/api/recovery/where').json()=={'inside':True}
    assert o.get('/api/recovery/where').json()=={'inside':False}
    assert o.post('/api/recovery/password',json={'username':'alice','name':'alice','password':'1234','confirm':'1234'}).status_code==403   # 바로 바꾸기는 여전히 회사 안에서만
    same=o.post('/api/recovery/request',json={'name':'alice','team':'SI팀'}).json()
    nobody=o.post('/api/recovery/request',json={'name':'없는 사람','team':'SI팀'}).json()
    assert same==nobody and '관리자' in same['message']                     # 계정이 있는지 알려 주지 않는다
    assert o.post('/api/recovery/request',json={'name':'alice','team':'다른팀'}).status_code==422
    users={u['username']:u for u in a.get('/api/users').json()}
    assert users['alice']['reset_requested'] and not users['bob']['reset_requested']
    # 아이디까지 맞아야 하는 경우: 다른 아이디면 남기지 않는다
    o.post('/api/recovery/request',json={'name':'bob','team':'SI팀','username':'alice'})
    assert not {u['username']:u for u in a.get('/api/users').json()}['bob']['reset_requested']
    # 관리자 알림·오늘 할 일에 뜬다
    kinds=[x['kind'] for x in a.get('/api/notices',params={'recent':1}).json()['items']]
    assert 'reset' in kinds
    assert a.get('/api/today').json()['admin']['resets']==1
    # 관리자가 초기화하면 요청이 사라진다
    assert a.post(f"/api/users/{ids['alice']}/reset",json={'password':'temp-1234'}).status_code==200
    assert not {u['username']:u for u in a.get('/api/users').json()}['alice']['reset_requested']
    # 직원은 요청 목록을 못 본다
    assert f.get('/api/users').status_code==403


def test_reset_request_rate_limited(env):
    app,*_=env; o=outside(app)
    for _ in range(20): assert o.post('/api/recovery/request',json={'name':'x','team':'SI팀'}).status_code==200
    assert o.post('/api/recovery/request',json={'name':'x','team':'SI팀'}).status_code==429
