import base64
import json
from urllib.parse import urlsplit, parse_qs

from test_app import env,client
from test_windows_setup import payload


def test_google_helper_is_admin_only_scoped_and_pkce_bound(env):
    app,a,e,_,_,_=env
    assert e.post('/api/automation/drive-connector').status_code==403
    runtime=app.state.automation;runtime.activate()
    settings={'installed':{'client_id':'test-client','client_secret':'test-secret'}}
    result=a.post('/automation/api/settings/drive',json={'folder':'folder-id','credentials':base64.b64encode(json.dumps(settings).encode()).decode()})
    assert result.status_code==200,result.text
    response=a.post('/api/automation/drive-connector')
    assert response.status_code==200
    data=payload(response.content)
    helper=client(app);helper.headers['Authorization']='Bearer '+data['token']
    assert helper.post('/api/mcp/whoami',json={}).status_code==401
    auth=helper.post('/api/automation/google/start',json={'port':38889}).json()
    query=parse_qs(urlsplit(auth['url']).query)
    assert query['redirect_uri']==['http://127.0.0.1:38889/']
    assert query['code_challenge_method']==['S256']
    assert len(query['code_challenge'][0])==43
    assert 'test-secret' not in auth['url']
    assert helper.post('/api/automation/google/finish',json={'state':'wrong','code':'not-real'}).status_code==400
    assert helper.post('/api/automation/google/start',json={'port':'http://external.test'}).status_code==400
