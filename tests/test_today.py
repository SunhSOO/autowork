"""처음 화면 「오늘 할 일」(server/today.py)."""
import datetime as dt
from test_app import env


def test_today_lists_my_tasks_weekly_and_admin_items(env):
    app, a, e, f, p, ids = env
    e.post('/automation/api/project/create', json={'name': '오늘 시험'})
    today = dt.date.today(); old = (today - dt.timedelta(days=3)).isoformat(); soon = today.isoformat()
    for tid, name, owner, due in [('WBS-1', '늦은 일', 'alice', old), ('WBS-2', '이번 주 일', 'alice, bob', soon), ('WBS-3', '남의 일', 'bob', old)]:
        r = e.post('/automation/api/task-add', json={'p': '오늘 시험', 'id': tid, 'name': name, 'owner': owner, 'start': old, 'due': due, 'by': 'alice'})
        assert r.status_code == 200, r.text
    me = e.get('/api/today').json()
    assert [x['id'] for x in me['mine']] == ['WBS-1', 'WBS-2'] and me['mine'][0]['state'] == 'overdue'
    assert me['weekly'] and me['weekly'][0]['project'] == '프로젝트 A' and me['weekly'][0]['state'] == '작성 전'
    assert me['admin'] is None and me['projects']['오늘 시험']['overdue'] == 2
    adm = a.get('/api/today').json()
    assert adm['admin']['missing'][0]['missing'] == 2 and adm['pending_total'] == 0
