"""한 계정이 PC 두 대에서 연결돼 있을 때(예: 관리자 계정을 다른 직원 PC에도 설치): 서로 덮어쓰지 않고, 준비된 PC가 답한다."""
import sqlite3
import time

from test_app import env, client
from test_agents import pc
from server.db import initialize


def test_two_pcs_on_one_account_do_not_overwrite_each_other(env):
    app, a, e, *_ = env
    mine, other = pc(app, e), pc(app, e)
    ready = {'ready': True, 'engines': {'claude': True, 'codex': False, 'gemini': False}, 'notes': {'claude': '준비됨'}}
    not_ready = {'ready': False, 'engines': {'claude': False, 'codex': False, 'gemini': False}, 'notes': {'claude': 'Claude Code를 찾지 못했어요.'}}
    assert mine.post('/api/automation/worker/poll', json=ready).json()['job'] is None
    # 준비 안 된 PC가 나중에 물어 와도 「연결 안 됨」이 되지 않는다
    assert other.post('/api/automation/worker/poll', json=not_ready).json()['job'] is None
    assert e.get('/api/me/pc').json()['online'] is True
    assert e.get('/api/agents').json()['pc_engines']['claude'] is True
    assert e.get('/api/me/pc').json()['notes']['claude'] == '준비됨'
    r = e.post('/api/automation/jobs', json={'message': '안녕'})
    assert r.status_code == 200, r.text
    # 질문은 준비된 PC로만 간다
    assert other.post('/api/automation/worker/poll', json=not_ready).json()['job'] is None
    job = mine.post('/api/automation/worker/poll', json=ready).json()['job']
    assert job and job['message'] == '안녕'
    mine.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': '끝'}})
    # 두 번째 PC에 AI가 준비되면 그 PC도 받을 수 있다(먼저 연 대화는 같은 PC로 이어 간다)
    other.post('/api/automation/worker/poll', json={**ready, 'notes': {'claude': '준비됨(둘째 PC)'}})
    conv = e.post('/api/automation/jobs', json={'message': '이어서', 'conversation': job.get('conversation') or ''})
    assert conv.status_code == 200


def test_old_one_row_table_is_migrated_without_losing_rows(tmp_path):
    db = tmp_path / 'old.sqlite3'
    with sqlite3.connect(db) as c:
        c.execute('CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT, name TEXT, password TEXT, role TEXT, active INTEGER, must_change INTEGER, created TEXT)')
        c.execute('CREATE TABLE automation_workers(user_id INTEGER PRIMARY KEY REFERENCES users, connection_id INTEGER, seen REAL, ready INTEGER)')
        c.execute("INSERT INTO users VALUES(1,'admin','관리자','x','admin',1,0,'2026-01-01')")
        c.execute('INSERT INTO automation_workers VALUES(1,62,?,1)', (time.time(),))
    initialize(db)
    initialize(db)   # 두 번 불러도 괜찮다
    with sqlite3.connect(db) as c:
        assert [r[1] for r in c.execute('PRAGMA table_info(automation_workers)') if r[5]] == ['user_id', 'connection_id']
        assert c.execute('SELECT user_id,connection_id,ready FROM automation_workers').fetchall() == [(1, 62, 1)]
        assert {'engines', 'models', 'notes'} <= {r[1] for r in c.execute('PRAGMA table_info(automation_workers)')}
