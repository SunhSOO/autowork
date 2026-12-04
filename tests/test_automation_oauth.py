import base64
import json
from urllib.parse import urlsplit, parse_qs

from test_app import env,client
from test_windows_setup import payload


def test_google_drive_is_off_on_the_company_server(env):
    """2.32.0: 프로젝트 자료는 회사 서버 로컬 폴더에만 — 드라이브 설정·로그인 도우미를 서버가 내주지 않는다(직원은 여전히 403)."""
    app,a,e,_,_,_=env
    assert e.post('/api/automation/drive-connector').status_code==403
    settings={'installed':{'client_id':'test-client','client_secret':'test-secret'}}
    result=a.post('/automation/api/settings/drive',json={'folder':'folder-id','credentials':base64.b64encode(json.dumps(settings).encode()).decode()})
    assert result.status_code==400 and '로컬' in result.text
    response=a.post('/api/automation/drive-connector')
    assert response.status_code==400 and '로컬' in response.text
