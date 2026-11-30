import sqlite3

from test_app import env, client, save, submit, WEEK, PASSWORD


def test_admin_deletes_account_with_reports_and_username_can_sign_up_again(env, tmp_path):
    app, a, e, f, p, ids = env
    r = submit(e, p, save(e, p).json()['version']).json()
    save(f, p)
    token = e.post('/api/connections', json={'app': 'code', 'label': '삭제 전 연결'}).json()['token']
    s = a.post(f"/api/projects/{p['id']}/summaries", json={'week': WEEK}).json()
    final = a.post(f"/api/summaries/{s['id']}/finalize", json={'version': s['version'], 'allow_missing': True}).json()
    url = f"/api/users/{ids['alice']}"
    assert e.request('DELETE', f"/api/users/{ids['bob']}", json={'confirm_username': 'bob'}).status_code == 403
    assert a.request('DELETE', url, json={'confirm_username': 'bob'}).status_code == 422
    assert a.request('DELETE', f"/api/users/{a.get('/api/me').json()['user']['id']}", json={'confirm_username': 'admin'}).status_code == 422
    assert a.request('DELETE', '/api/users/9999', json={'confirm_username': 'x'}).status_code == 404
    done = a.request('DELETE', url, json={'confirm_username': 'ALICE'})
    assert done.status_code == 200 and done.json()['reports'] == 1
    # Everything of the account is gone; the old login and connection no longer work.
    assert e.get('/api/me').json().get('user') is None
    b = client(app); b.headers['Authorization'] = 'Bearer ' + token
    assert b.post('/api/mcp/whoami', json={}).status_code == 401
    db = sqlite3.connect(tmp_path / 'test.sqlite3')
    for table in ('users', 'reports', 'connections', 'members', 'writing_requests', 'sessions'):
        column = 'id' if table == 'users' else 'user_id'
        assert db.execute(f'SELECT COUNT(*) FROM {table} WHERE {column}=?', (ids['alice'],)).fetchone() == (0,), table
    assert db.execute('SELECT COUNT(*) FROM report_versions WHERE report_id=?', (r['id'],)).fetchone() == (0,)
    assert db.execute("SELECT COUNT(*) FROM audit WHERE action='user_deleted'").fetchone() == (1,)
    assert db.execute('PRAGMA foreign_key_check').fetchall() == []
    # Other employees and the finalized summary snapshot are untouched.
    assert f.get(f"/api/projects/{p['id']}/report", params={'week': WEEK}).status_code == 200
    assert a.get(f"/api/summaries/{final['id']}").json()['sources'] == final['sources']
    assert ids['alice'] not in {u['id'] for u in a.get('/api/users').json()}
    # The same username can sign up again as a fresh account.
    again = client(app)
    assert again.post('/api/signup', json={'username': 'alice', 'name': 'alice', 'password': PASSWORD, 'team': 'SI팀', 'position': '사원'}).status_code == 200
    me = again.get('/api/me').json()['user']
    assert me['username'] == 'alice' and me['id'] != ids['alice']


def test_deleted_newest_account_number_is_not_given_to_the_next_signup(env):
    app, a, e, f, p, ids = env
    newest = max(ids.values())
    name = next(k for k, v in ids.items() if v == newest)
    who = {'alice': e, 'bob': f}[name]
    assert who.post('/api/connections', json={'app': 'code', 'label': '기록 남기기'}).status_code == 200  # leaves an audit row under this number
    assert a.request('DELETE', f'/api/users/{newest}', json={'confirm_username': name}).status_code == 200
    fresh = client(app)
    assert fresh.post('/api/signup', json={'username': 'carol', 'name': 'carol', 'password': PASSWORD, 'team': 'SI팀', 'position': '사원'}).status_code == 200
    assert fresh.get('/api/me').json()['user']['id'] > newest
