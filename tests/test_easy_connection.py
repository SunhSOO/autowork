import io
import json
import zipfile
from test_app import env, client, PASSWORD
from test_app import save, submit, WEEK
from openpyxl import load_workbook


def test_signup_rank_position_survive_login_and_profile_reload(env):
    app,a,_,_,_,_=env
    c=client(app)
    assert c.post('/api/signup',json={'username':'profile_test','name':'홍길동','team':'AI개발팀','rank':'주임','position':'팀원','password':PASSWORD}).status_code==200
    c.post('/api/logout',json={})
    assert c.post('/api/login',json={'username':'profile_test','password':PASSWORD}).status_code==200
    me=c.get('/api/me').json()['user']
    assert (me['rank'],me['position'],me['team'])==('주임','팀원','AI개발팀')
    assert c.put('/api/profile',json={'name':'홍길동','team':'SI팀','rank':'선임','position':'팀장'}).status_code==200
    other=client(app); other.post('/api/login',json={'username':'profile_test','password':PASSWORD})
    assert other.get('/api/me').json()['user']['rank']=='선임'
    assert next(u for u in a.get('/api/users').json() if u['username']=='profile_test')['position']=='팀장'
    # Old clients that omit the new field must not erase it.
    c.put('/api/profile',json={'name':'홍길동','team':'SI팀','position':'팀장'})
    assert c.get('/api/me').json()['user']['rank']=='선임'


def test_personal_setup_packages_bind_only_current_user_and_are_revocable(env):
    app,a,e,f,p,ids=env
    assert client(app).post('/api/connections/package',json={'app':'desktop'}).status_code==401
    assert e.post('/api/connections/package',json={'app':'unknown'}).status_code==422
    for kind in ['desktop','code']:
        response=e.post('/api/connections/package',json={'app':kind,'user_id':ids['bob'],'server_url':'https://ignored.invalid'})
        assert response.status_code==200
        assert response.headers['cache-control']=='no-store'
        z=zipfile.ZipFile(io.BytesIO(response.content))
        if kind=='desktop':
            config=json.loads(z.read('manifest.json'))
            assert not config.get('user_config')
            settings=config['server']['mcp_config']['env']
        else:
            settings=json.loads(z.read('weeknote/.mcp.json'))['mcpServers']['weeknote']['env']
            launcher=z.read('start-claude.cmd').decode('utf-8-sig')
            assert '--plugin-dir' in launcher and 'WEEKNOTE_TOKEN' not in launcher
            assert 'weeknote/bridge.mjs' in z.namelist()
        assert settings['WEEKNOTE_URL']=='http://127.0.0.1'
        token=settings['WEEKNOTE_TOKEN']
        c=client(app); c.headers['Authorization']='Bearer '+token
        assert c.post('/api/mcp/whoami',json={}).json()['user']['id']==ids['alice']
        assert token not in e.get('/api/connections').text
        cid=int(response.headers['x-connection-id'])
        assert f.delete('/api/connections/'+str(cid)).status_code==404
        assert e.delete('/api/connections/'+str(cid)).status_code==200
        assert c.post('/api/mcp/whoami',json={}).status_code==401


def test_rank_export_retains_submitted_snapshot(env):
    _,a,e,_,p,_=env
    assert e.put('/api/profile',json={'name':'김직원','team':'SI팀','rank':'주임','position':'팀원'}).status_code==200
    report=save(e,p).json(); assert submit(e,p,report['version']).status_code==200
    e.put('/api/profile',json={'name':'김직원','team':'SI팀','rank':'선임','position':'팀장'})
    data=a.get('/api/reporting',params={'week':WEEK}).json()
    assert data['reports'][0]['rank']=='주임' and data['reports'][0]['position']=='팀원'
    wb=load_workbook(io.BytesIO(a.get('/api/reporting/export',params={'week':WEEK,'format':'both'}).content))
    values=' '.join(str(c.value) for sh in wb for row in sh for c in row)
    assert '직급' in values and '주임' in values and '팀원' in values
    assert '선임' not in values and '팀장' not in values
