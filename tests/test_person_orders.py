"""사람 사이 업무 지시: 대화로 같은 프로젝트 참여자에게 일을 맡기고, 받은 사람이 답하거나 자기 에이전트에게 맡긴다 (server/person_orders.py)."""
import time

from test_app import env, client
from server import automation_tools, chat_scope, mail_triage
from server.db import connection


def _user(db, name):
    with connection(db) as c:
        return dict(c.execute('SELECT * FROM users WHERE name=?', (name,)).fetchone())


def test_order_person_through_chat_tool_and_reply(env):
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '협업 시험'})
    for owner in ('alice', 'bob'):
        a.post('/automation/api/task-add', json={'p': '협업 시험', 'name': f'{owner} 작업', 'owner': owner, 'due': '2026-12-30'})
    mail_triage._OWNERS['at'] = 0
    for c in (a, e, f): c.get('/api/notices')
    time.sleep(1.1)
    rt = app.state.automation; db = rt.db_path; svc = {'db_path': db}
    alice, bob = _user(db, 'alice'), _user(db, 'bob')
    call = lambda name, args, u: automation_tools.call(rt, name, args, u, 'http://t', svc)
    args = {'project': '협업 시험', 'to': 'bob', 'title': '센서 연동 시험', 'request': '센서 연동 시험 결과를 금요일까지 표로 정리해 주세요.', 'due': '2026-12-11'}
    # 미리보기 먼저, 보내라는 답을 받은 뒤 confirmed=true
    pre = call('work_order_person', args, alice)
    assert pre['status'] == 'needs_confirmation' and 'bob님에게' in pre['preview']
    assert not [x for x in f.get('/api/notices').json()['items'] if x['kind'] == 'order']
    sent = call('work_order_person', {**args, 'confirmed': True}, alice)
    assert sent['status'] == 'done'
    # 참여자가 아니면 보낼 수 없다(누구에게 보낼 수 있는지 알려 준다)
    try:
        call('work_order_person', {**args, 'to': '관리자', 'confirmed': True}, alice); assert False
    except Exception as err:
        assert getattr(err, 'status_code', 0) == 404 and 'bob' in err.detail
    # 받은 사람: 알림·토글
    got = [x for x in f.get('/api/notices').json()['items'] if x['kind'] == 'order']
    assert [x['label'] for x in got] == ['업무 지시'] and got[0]['detail']['to_me'] and got[0]['detail']['from'] == 'alice'
    oid = got[0]['detail']['id']
    assert e.post(f'/api/orders/{oid}/reply', json={'action': 'accept'}).status_code == 403   # 보낸 사람은 받은 지시에 답할 수 없다
    assert f.post(f'/api/orders/{oid}/reply', json={'action': 'decline'}).status_code == 422  # 못 하면 이유를 적는다
    assert f.post(f'/api/orders/{oid}/reply', json={'action': 'accept'}).status_code == 200
    # 받은 사람이 자기 대표 에이전트에게 맡김 → 받은 사람 PC의 맡긴 일로 쌓인다
    r = f.post(f'/api/orders/{oid}/reply', json={'action': 'delegate'})
    assert r.status_code == 200, r.text
    with connection(db) as c:
        t = c.execute('SELECT * FROM agent_tasks WHERE user_id=? ORDER BY id DESC', (bob['id'],)).fetchone()
        assert t['status'] == 'waiting' and 'alice님이 보낸 업무 지시' in t['request'] and t['project'] == '협업 시험'
        time.sleep(0.01)
        c.execute("UPDATE agent_tasks SET status='done',result='시험 결과 표를 정리했어요.',updated=? WHERE id=?", (time.time(), t['id']))
    # 보낸 사람: 답·에이전트 결과를 알림과 도구로 본다
    ans = [x for x in e.get('/api/notices').json()['items'] if x['kind'] == 'order']
    assert ans and ans[0]['label'] == '지시 답' and ans[0]['detail']['task']['result'].startswith('시험 결과')
    mine = call('work_list_orders', {'box': 'sent'}, alice)['sent'][0]
    assert mine['status_label'] == '에이전트가 끝냄' and mine['to'] == 'bob'
    # 끝난 뒤에는 취소할 수 없고, 받은 사람은 취소할 수 없다
    assert f.post(f'/api/orders/{oid}/reply', json={'action': 'done', 'note': '확인했어요'}).status_code == 200
    assert e.post(f'/api/orders/{oid}/reply', json={'action': 'cancel'}).status_code == 409
    # 혼자 도는 맡긴 일에는 사람에게 지시하거나 답하는 도구를 주지 않는다
    names = {t['name'] for t in chat_scope.tools(rt, alice, {'lead': 0, 'can_write': 1}, False)}
    assert 'work_order_person' not in names and 'work_order_reply' not in names and 'work_list_orders' in names
    chat = {t['name'] for t in chat_scope.tools(rt, alice, None, False)}
    assert {'work_order_person', 'work_order_reply', 'work_list_orders'} <= chat
