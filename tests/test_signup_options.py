from test_app import env, client, PASSWORD


def test_username_availability_normalizes_and_signup_rechecks(env):
    app, a, e, f, p, ids = env
    c = client(app)
    assert c.get('/api/username-availability', params={'username': ' ALICE '}).json() == {'username':'alice','available':False}
    assert c.get('/api/username-availability', params={'username': 'fresh_user'}).json()['available'] is True
    assert c.get('/api/username-availability', params={'username': 'bad name'}).status_code == 422
    body={'username':'fresh_user','name':'신규 직원','password':'1234','team':'SI팀','rank':'연구원','position':'팀원'}
    assert c.post('/api/signup',json=body).status_code == 200
    assert client(app).get('/api/username-availability',params={'username':'FRESH_USER'}).json()['available'] is False
    assert client(app).post('/api/signup',json=body).status_code == 409
    c.post('/api/logout')
    assert c.post('/api/login',json={'username':'fresh_user','password':'1234'}).status_code == 200
    assert c.get('/api/me').json()['user']['rank'] == '연구원'


def test_password_policy_applies_to_signup_change_and_admin_reset(env):
    app,a,e,f,p,ids=env
    c=client(app)
    body={'username':'short_test','name':'직원','team':'SI팀','rank':'주임','position':'팀원'}
    for password in ['', '123', 'a'*129]:
        assert c.post('/api/signup',json={**body,'password':password}).status_code==422
    assert e.post('/api/password',json={'current':PASSWORD,'password':'4321'}).status_code==200
    e.post('/api/logout')
    assert e.post('/api/login',json={'username':'alice','password':'4321'}).status_code==200
    assert a.post(f"/api/users/{ids['alice']}/reset",json={'password':'5678'}).status_code==200
    assert e.post('/api/login',json={'username':'alice','password':'5678'}).status_code==200


def test_only_offered_new_ranks_are_accepted_and_saved(env):
    app,a,e,f,p,ids=env
    for rank in ['연구원','주임','선임','책임']:
        r=e.put('/api/profile',json={'name':'직원','team':'SI팀','position':'팀원','rank':rank})
        assert r.status_code==200 and r.json()['rank']==rank
    assert e.put('/api/profile',json={'name':'직원','team':'SI팀','position':'팀원','rank':'과장'}).status_code==422
    assert client(app).post('/api/signup',json={'username':'invalidrank','name':'직원','team':'SI팀','position':'팀원','rank':'과장','password':'1234'}).status_code==422
