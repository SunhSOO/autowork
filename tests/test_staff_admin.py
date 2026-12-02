"""직원 관리(docs/ux-improvement.md I): 가입 승인 대기 숫자, 예전 연결 프로그램 표시, 업데이트 안내 보내기."""
import time
from test_app import env, client
from test_chat_sessions import worker
from server.db import connection


def test_pending_count_outdated_and_update_notice(env):
    app, a, e, f, p, ids = env
    assert a.get('/api/users/pending-count').json() == {'count': 0}
    assert e.get('/api/users/pending-count').json() == {'count': 0}   # 직원에게는 늘 0
    client(app).post('/api/signup', json={'username': 'newbie', 'name': '박신입', 'password': 'pw-12345678', 'team': 'SI팀', 'position': '팀원'})
    assert a.get('/api/users/pending-count').json() == {'count': 1}
    # alice 의 연결 키를 예전 Windows 연결 프로그램처럼 꾸민다
    w = worker(app, e, version='2.7.0')
    assert w.get('/api/connector/notices').json()['count'] == 0   # 처음 읽으면 지금부터 센다
    with connection(app.state.automation_jobs.db_path) as c:
        c.execute("UPDATE connections SET label='Windows 통합 연결 (시험)', client_version='2.7.0', app='code' WHERE user_id=?", (ids['alice'],))
    users = {u['username']: u for u in a.get('/api/users').json()}
    assert users['alice']['pc']['outdated'] is True and users['alice']['pc']['latest']
    assert e.post(f"/api/users/{ids['alice']}/notice", json={'kind': 'update'}).status_code == 403   # 관리자만
    assert a.post(f"/api/users/{ids['alice']}/notice", json={'kind': 'x'}).status_code == 422
    time.sleep(0.01)
    assert a.post(f"/api/users/{ids['alice']}/notice", json={'kind': 'update'}).json() == {'ok': True}
    got = w.get('/api/connector/notices').json()
    assert got['count'] == 1 and got['items'][0]['kind'] == 'update' and '연결 프로그램' in got['items'][0]['label']

