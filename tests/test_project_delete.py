import sqlite3
from test_app import env, client, save, submit, WEEK


def remove(c, p, **body):
    return c.request('DELETE', f"/api/projects/{p['id']}", json=body)


def test_project_delete_requires_admin_and_exact_name(env):
    app, a, e, _, p, _ = env
    assert remove(client(app), p, confirm_name=p['name']).status_code == 401
    assert remove(e, p, confirm_name=p['name']).status_code == 403
    for body in [{}, {'confirm_name': '잘못된 이름'}, {'confirm_name': True}]:
        assert remove(a, p, **body).status_code == 422
        assert a.get(f"/api/projects/{p['id']}").status_code == 200
    assert remove(a, p, confirm_name=p['name']).status_code == 200
    assert remove(a, p, confirm_name=p['name']).status_code == 404


def test_delete_cleans_related_data_preserves_other_project_and_old_ids(env, tmp_path):
    _, a, e, f, other, ids = env
    keep = save(e, other).json()
    assert submit(e, other, keep['version']).status_code == 200
    keep_summary = a.post(f"/api/projects/{other['id']}/summaries", json={'week': WEEK}).json()
    p = a.post('/api/projects', json={'name': '삭제 대상', 'members': [ids['alice'], ids['bob']]}).json()
    request = e.post(f"/api/projects/{p['id']}/claude-request", json={'week': WEEK}).json()
    r = save(e, p).json()
    assert submit(e, p, r['version']).status_code == 200
    assert save(f, p).status_code == 200
    summary = a.post(f"/api/projects/{p['id']}/summaries", json={'week': WEEK}).json()
    assert a.post(f"/api/summaries/{summary['id']}/finalize", json={'version': summary['version'], 'allow_missing': True}).status_code == 200
    assert a.put(f"/api/projects/{p['id']}", json={'status': 'closed'}).status_code == 200
    assert remove(a, p, confirm_name=p['name']).status_code == 200
    for c in [a, e]:
        assert [x['id'] for x in c.get('/api/projects').json()] == [other['id']]
        assert c.get(f"/api/projects/{p['id']}").status_code == 404
    assert save(e, p).status_code == 404
    assert a.get(f"/api/summaries/{summary['id']}").status_code == 404
    assert a.get(f"/api/summaries/{keep_summary['id']}").status_code == 200
    token = e.post('/api/connections', json={'app': 'code', 'label': '삭제 확인'}).json()['token']
    assert e.post('/api/mcp/get_writing_request', json={'request_id': request['id']}, headers={'Authorization': f'Bearer {token}'}).status_code == 404
    assert {r['project_id'] for r in a.get('/api/reporting', params={'week': WEEK}).json()['reports']} == {other['id']}
    with sqlite3.connect(tmp_path / 'test.sqlite3') as db:
        for table in ['members', 'guidelines', 'periods', 'reports', 'summaries', 'writing_requests']:
            assert db.execute(f'SELECT COUNT(*) FROM {table} WHERE project_id=?', (p['id'],)).fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM report_versions WHERE report_id=?', (r['id'],)).fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM report_versions WHERE report_id=?', (keep['id'],)).fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM audit WHERE action='project_deleted'").fetchone()[0] == 1
        assert db.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 3
        assert db.execute('PRAGMA foreign_key_check').fetchall() == []
    # A stale browser/Claude link must never target a newly created replacement.
    from server.db import initialize
    initialize(tmp_path / 'test.sqlite3')
    q = a.post('/api/projects', json={'name': '새 프로젝트', 'members': [ids['alice']]}).json()
    assert q['id'] > p['id']
    new_report = save(e, q).json()
    assert new_report['id'] > r['id']
    assert submit(e, q, new_report['version']).status_code == 200
    new_summary = a.post(f"/api/projects/{q['id']}/summaries", json={'week': WEEK}).json()
    assert new_summary['id'] > summary['id']


def test_delete_is_atomic_if_related_cleanup_fails(env, tmp_path):
    import pytest
    _, a, e, _, p, _ = env
    r = save(e, p).json()
    assert submit(e, p, r['version']).status_code == 200
    with sqlite3.connect(tmp_path / 'test.sqlite3') as db:
        db.execute("CREATE TRIGGER fail_delete BEFORE DELETE ON projects BEGIN SELECT RAISE(ABORT, 'test failure'); END")
    with pytest.raises(sqlite3.IntegrityError):
        remove(a, p, confirm_name=p['name'])
    assert e.get(f"/api/projects/{p['id']}/report", params={'week': WEEK}).json()['state'] == 'submitted'
    with sqlite3.connect(tmp_path / 'test.sqlite3') as db:
        assert db.execute('SELECT COUNT(*) FROM report_versions WHERE report_id=?', (r['id'],)).fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM audit WHERE action='project_deleted'").fetchone()[0] == 0
