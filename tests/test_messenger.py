"""직원 메신저(3.3.0): 대화방·메시지·참여자만 보기·실시간·업무 대화 에이전트 (docs/integration/messenger.md)."""
import pytest
from starlette.websockets import WebSocketDisconnect

from test_app import PASSWORD, client, env, join


@pytest.fixture
def m(env):
    """alice·bob(프로젝트 A 참여자) + carol(참여자 아님), 관리자 a."""
    app, a, e, f, p, ids = env
    g = client(app)
    join(a, g, {'username': 'carol', 'name': 'carol', 'password': PASSWORD, 'team': 'SI팀', 'position': '사원'})
    ids['carol'] = next(u['id'] for u in a.get('/api/users').json() if u['username'] == 'carol')
    return app, a, e, f, g, p, ids


def _ws(c, origin='http://testserver'):
    """시험 클라이언트의 웹소켓은 주소가 testserver 라 쿠키를 직접 실어 보낸다(실제 브라우저는 같은 주소라 저절로 감)."""
    h = {'cookie': 'weeknote_session=' + (c.cookies.get('weeknote_session') or '')}
    if origin: h['origin'] = origin
    return c.websocket_connect('/api/messenger/ws', headers=h)


def _room(c, kind='project'):
    # 다른 시험이 같은 일봄 폴더에 프로젝트를 남길 수 있어 시험용 「프로젝트 A」 방을 이름으로 고른다
    rooms = [r for r in c.get('/api/messenger/rooms').json()['rooms'] if r['kind'] == kind]
    return next((r for r in rooms if kind != 'project' or r['name'] == '프로젝트 A'), rooms[0] if rooms else None)


def test_project_room_only_participants_even_admin_cannot_read(m):
    app, a, e, f, g, p, ids = m
    room = _room(e)
    assert room['name'] == '프로젝트 A' and room['work'] is True and room['member_count'] == 2
    r = e.post(f"/api/messenger/rooms/{room['id']}/messages", json={'body': '안녕하세요', 'client_id': 'x1'})
    assert r.status_code == 200 and r.json()['mine']
    # 같은 client_id 는 한 번만
    assert e.post(f"/api/messenger/rooms/{room['id']}/messages", json={'body': '안녕하세요', 'client_id': 'x1'}).json()['id'] == r.json()['id']
    assert _room(f)['unread'] == 1
    # 관리자·참여자 아닌 직원은 못 본다(대표로 지정해도)
    for c in (a, g):
        assert c.get(f"/api/messenger/rooms/{room['id']}").status_code == 403
        assert c.post(f"/api/messenger/rooms/{room['id']}/messages", json={'body': '몰래'}).status_code == 403
        assert all(x['id'] != room['id'] for x in c.get('/api/messenger/rooms').json()['rooms'])
        assert not any(x['room'] == room['id'] for x in c.get('/api/messenger/updates', params={'after': 0}).json()['messages'])
    a.put(f"/api/users/{ids['carol']}/role", json={'role': 'ceo'})
    assert g.get(f"/api/messenger/rooms/{room['id']}").status_code == 403
    # 읽음
    d = f.get(f"/api/messenger/rooms/{room['id']}").json()
    assert [x['body'] for x in d['messages']] == ['안녕하세요'] and not d['messages'][0]['mine']
    f.post(f"/api/messenger/rooms/{room['id']}/read", json={'last_read': d['messages'][-1]['id']})
    assert _room(f)['unread'] == 0
    assert e.get(f"/api/messenger/rooms/{room['id']}").json()['messages'][0]['unread'] == 0


def test_dm_group_delete_leave_and_limits(m):
    app, a, e, f, g, p, ids = m
    r1 = e.post('/api/messenger/rooms', json={'kind': 'dm', 'user_id': ids['carol']}).json()
    r2 = g.post('/api/messenger/rooms', json={'kind': 'dm', 'user_id': ids['alice']}).json()
    assert r1['id'] == r2['id'] and r1['name'] == 'carol' and r2['name'] == 'alice' and r1['work'] is False
    assert f.get(f"/api/messenger/rooms/{r1['id']}").status_code == 403
    assert e.post('/api/messenger/rooms', json={'kind': 'dm', 'user_id': ids['alice']}).status_code == 422
    assert e.post('/api/messenger/rooms', json={'kind': 'group', 'name': '점심', 'user_ids': [ids['bob']]}).status_code == 422
    grp = e.post('/api/messenger/rooms', json={'kind': 'group', 'name': '점심', 'user_ids': [ids['bob'], ids['carol']]}).json()
    assert grp['member_count'] == 3
    msg = g.post(f"/api/messenger/rooms/{grp['id']}/messages", json={'body': '12시?'}).json()
    assert e.delete(f"/api/messenger/messages/{msg['id']}").status_code == 403      # 남의 글
    assert g.delete(f"/api/messenger/messages/{msg['id']}").status_code == 200
    d = e.get(f"/api/messenger/rooms/{grp['id']}").json()
    assert d['messages'][-1]['deleted'] and d['messages'][-1]['body'] == ''
    assert g.post(f"/api/messenger/rooms/{grp['id']}/leave").status_code == 200
    assert g.get(f"/api/messenger/rooms/{grp['id']}").status_code == 403
    assert '나갔어요' in e.get(f"/api/messenger/rooms/{grp['id']}").json()['messages'][-1]['body']
    assert e.post(f"/api/messenger/rooms/{grp['id']}/messages", json={'body': 'x' * 4001}).status_code == 422
    assert e.post(f"/api/messenger/rooms/{grp['id']}/messages", json={'body': '  '}).status_code == 422
    assert e.post(f"/api/messenger/rooms/{r1['id']}/leave").status_code == 409


def test_work_toggle_notice_and_people(m):
    app, a, e, f, g, p, ids = m
    dm = e.post('/api/messenger/rooms', json={'kind': 'dm', 'user_id': ids['bob']}).json()
    r = f.patch(f"/api/messenger/rooms/{dm['id']}", json={'work': True})
    assert r.status_code == 200 and r.json()['work'] is True
    last = e.get(f"/api/messenger/rooms/{dm['id']}").json()['messages'][-1]
    assert last['kind'] == 'system' and '업무 대화를 켰어요' in last['body']
    names = {x['name'] for x in e.get('/api/messenger/people').json()['people']}
    assert 'alice' not in names and {'bob', 'carol'} <= names
    # 종 알림(연결 프로그램 동그라미와 같은 목록)에 메신저
    from server.notices import db_items
    e.post(f"/api/messenger/rooms/{dm['id']}/messages", json={'body': '회의록 봤어요?'})
    with _conn(app) as c:
        bob = dict(c.execute("SELECT * FROM users WHERE username='bob'").fetchone())
        _, items = db_items(c, bob, since=0)
    assert any(x['kind'] == 'messenger' and '회의록 봤어요?' in x['title'] for x in items)


def _conn(app):
    from server.db import connection
    from server import messenger
    return connection(messenger.RUNTIME['db'])


def test_websocket_rejects_other_site_and_no_login(m):
    app, a, e, f, g, p, ids = m
    from fastapi.testclient import TestClient
    anon = TestClient(app, base_url='http://127.0.0.1')
    with pytest.raises(WebSocketDisconnect):
        with anon.websocket_connect('/api/messenger/ws', headers={'origin': 'http://testserver'}) as ws: ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with _ws(e, 'https://evil.example') as ws: ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with _ws(e, None) as ws: ws.receive_json()
    with _ws(e) as ws:   # 같은 사이트·로그인이면 열린다
        assert ws.receive_json()['t'] == 'hello'


def test_websocket_delivers_to_members_only_and_typing(m):
    app, a, e, f, g, p, ids = m
    room = _room(e)
    _room(f)
    with _ws(f) as wf, _ws(g) as wg, _ws(e) as we:
        for w in (wf, wg, we): assert w.receive_json()['t'] == 'hello'
        e.post(f"/api/messenger/rooms/{room['id']}/messages", json={'body': '실시간이에요'})
        ev = wf.receive_json()
        assert ev['t'] == 'msg' and ev['message']['body'] == '실시간이에요' and not ev['message']['mine']
        assert we.receive_json()['message']['mine'] is True
        we.send_json({'t': 'typing', 'room': room['id']})
        ev = wf.receive_json()
        assert ev == {'t': 'typing', 'room': room['id'], 'user': ids['alice'], 'name': 'alice'}
        # carol(참여자 아님)에게는 아무것도 가지 않았다: 다음 이벤트가 carol 자기 방 것이어야 한다
        dm = g.post('/api/messenger/rooms', json={'kind': 'dm', 'user_id': ids['bob']}).json()
        g.post(f"/api/messenger/rooms/{dm['id']}/messages", json={'body': 'carol 이에요'})
        while True:
            ev = wg.receive_json()
            if ev['t'] == 'msg': break
            assert ev['t'] == 'room'
        assert ev['message']['body'] == 'carol 이에요'


# ---------------- 업무 대화 에이전트 ----------------
@pytest.fixture
def agent(m, monkeypatch):
    app, a, e, f, g, p, ids = m
    from server import messenger_agent
    assert e.post('/automation/api/project/create', json={'name': '프로젝트 A'}).status_code == 200
    monkeypatch.setitem(messenger_agent.SYNC, 'on', True)
    monkeypatch.setattr(messenger_agent, 'ai_ready', lambda: True)
    asked = []

    def fake(prompt):
        asked.append(prompt)
        return ANSWER['v']
    monkeypatch.setattr(messenger_agent, 'ask_ai', fake)
    return app, a, e, f, g, p, ids, asked


ANSWER = {'v': {'orders': []}}


def _say(c, room, text):
    return c.post(f"/api/messenger/rooms/{room['id']}/messages", json={'body': text}).json()


def test_agent_finds_order_in_work_room_and_receiver_delegates(agent):
    app, a, e, f, g, p, ids, asked = agent
    room = _room(e)
    ANSWER['v'] = {'orders': [{'message_id': None, 'to': 'bob', 'title': '센서 위치 표 정리', 'request': '센서 위치를 표로 정리해 주세요.', 'due': '2026-12-18', 'project': ''}]}
    msg = _say(e, room, 'bob님 센서 위치 표 금요일까지 정리해 주세요')
    ANSWER['v'] = {'orders': []}
    assert '센서 위치 표' in asked[0] and '참여자: alice, bob' in asked[0]
    orders = f.get('/api/orders', params={'box': 'received'}).json()['received']
    assert len(orders) == 1 and orders[0]['title'] == '센서 위치 표 정리' and orders[0]['project'] == '프로젝트 A' and orders[0]['from'] == 'alice'
    d = f.get(f"/api/messenger/rooms/{room['id']}").json()
    card = next(x for x in d['messages'] if x['kind'] == 'agent')
    assert 'bob님에게 업무 지시로 정리했어요' in card['body'] and card['order']['to_me'] and card['order']['status'] == 'sent'
    assert e.get(f"/api/messenger/rooms/{room['id']}").json()['messages'][1]['order']['from_me']   # [내 글, 에이전트 카드]
    # 다시 읽지 않는다(같은 메시지로 두 번 만들지 않음)
    from server import messenger_agent
    messenger_agent.process(room['id'])
    assert len(f.get('/api/orders', params={'box': 'received'}).json()['received']) == 1
    # 받은 사람이 「내 에이전트에게 맡기기」 → 맡긴 일, 카드 상태가 바뀜
    r = f.post(f"/api/orders/{orders[0]['id']}/reply", json={'action': 'delegate'})
    assert r.status_code == 200, r.text
    d = f.get(f"/api/messenger/rooms/{room['id']}").json()
    assert next(x for x in d['messages'] if x['kind'] == 'agent')['order']['status'] == 'delegated'
    # 받은 사람의 에이전트가 끝내면 방에 결과
    from server.agents import finish
    with _conn(app) as c:
        tid = c.execute('SELECT agent_task_id FROM person_order WHERE id=?', (orders[0]['id'],)).fetchone()[0]
        finish(c, {'agent_task_id': tid}, [{'t': 'done', 'text': '표로 정리했어요.\n\n자세한 내용'}], 'done')
    last = e.get(f"/api/messenger/rooms/{room['id']}").json()['messages'][-1]
    assert last['kind'] == 'agent' and 'bob님의 에이전트가 끝냈어요' in last['body'] and '표로 정리했어요.' in last['body'] and '자세한 내용' not in last['body']


def test_agent_validates_answer_and_skips_non_work_rooms(agent):
    app, a, e, f, g, p, ids, asked = agent
    room = _room(e)
    msg = _say(e, room, '다들 수고했어요')
    # 방에 없는 사람·본인·모르는 번호는 버린다
    ANSWER['v'] = {'orders': [{'message_id': msg['id'], 'to': 'carol', 'title': 'x', 'request': 'x'},
                              {'message_id': msg['id'], 'to': 'alice', 'title': 'y', 'request': 'y'}]}
    _say(e, room, '다음 주에 봬요')
    ANSWER['v'] = {'orders': []}
    assert f.get('/api/orders', params={'box': 'received'}).json()['received'] == []
    # 업무 대화가 꺼진 1:1은 읽지 않는다
    n = len(asked)
    dm = e.post('/api/messenger/rooms', json={'kind': 'dm', 'user_id': ids['bob']}).json()
    _say(e, dm, 'bob님 보고서 써 주세요')
    assert len(asked) == n
    # 회사 AI가 꺼지면 건너뛰고 기록
    from server import messenger_agent
    messenger_agent.ai_ready = lambda: False
    try:
        m2 = _say(e, room, '테스트')
    finally:
        messenger_agent.ai_ready = lambda: True
    with _conn(app) as c:
        assert c.execute('SELECT status FROM msg_scan WHERE message_id=?', (m2['id'],)).fetchone()[0] == 'skipped'


def test_auto_delegate_pref_and_dm_project_choice(agent):
    app, a, e, f, g, p, ids, asked = agent
    assert f.put('/api/orders/prefs', json={'auto_delegate': True}).json() == {'auto_delegate': True}
    assert f.get('/api/messenger/rooms').json()['auto_delegate'] is True
    assert e.get('/api/orders/prefs').json() == {'auto_delegate': False}     # 남의 설정과 따로
    # 프로젝트 방: 바로 맡겨진다
    room = _room(e)
    ANSWER['v'] = {'orders': [{'message_id': None, 'to': 'bob', 'title': '통신망 설계 검토', 'request': '검토해 주세요.'}]}
    msg = _say(e, room, 'bob님 통신망 설계 검토해 주세요')
    ANSWER['v'] = {'orders': []}
    o = f.get('/api/orders', params={'box': 'received'}).json()['received'][0]
    assert o['status'] == 'delegated' and o['task']['status'] == 'waiting'
    assert '바로 처리' in e.get(f"/api/messenger/rooms/{room['id']}").json()['messages'][-1]['body']
    # 1:1 + 후보 프로젝트 하나면 그 프로젝트, 업무 대화 켬
    dm = e.post('/api/messenger/rooms', json={'kind': 'dm', 'user_id': ids['bob']}).json()
    e.patch(f"/api/messenger/rooms/{dm['id']}", json={'work': True})
    ANSWER['v'] = {'orders': [{'message_id': None, 'to': 'bob', 'title': '회의록 정리', 'request': '정리해 주세요.', 'project': '엉뚱한 프로젝트'}]}
    msg = _say(e, dm, 'bob님 회의록 정리해 주세요')
    ANSWER['v'] = {'orders': []}
    o = next(x for x in f.get('/api/orders', params={'box': 'received'}).json()['received'] if x['title'] == '회의록 정리')
    assert o['project'] == '프로젝트 A' and o['status'] == 'delegated'
    # 대화로 보낸 지시(work_order_person)도 바로 처리
    from server.person_orders import send
    from server import messenger
    with _conn(app) as c:
        alice = dict(c.execute("SELECT * FROM users WHERE username='alice'").fetchone())
    out = send(messenger.RUNTIME['db'], alice, '프로젝트 A', 'bob', '견적 비교', '견적 비교해 주세요', confirmed=True)
    assert '바로 처리' in out['message']


def test_dismiss_and_manual_order_from_message(agent):
    app, a, e, f, g, p, ids, asked = agent
    room = _room(e)
    ANSWER['v'] = {'orders': [{'message_id': None, 'to': 'bob', 'title': '점심', 'request': '점심'}]}
    msg = _say(e, room, 'bob님 내일 점심 같이해요')
    ANSWER['v'] = {'orders': []}
    o = f.get('/api/orders', params={'box': 'received'}).json()['received'][0]
    assert e.post(f"/api/orders/{o['id']}/reply", json={'action': 'dismiss'}).status_code == 403   # 받은 사람만
    assert f.post(f"/api/orders/{o['id']}/reply", json={'action': 'dismiss'}).json()['status'] == 'dismissed'
    sent = e.get('/api/orders', params={'box': 'sent'}).json()['sent'][0]
    assert sent['status_label'] == '지시 아님'
    # 사람이 직접: 내 메시지를 업무 지시로 (업무 대화가 꺼진 1:1에서도)
    dm = e.post('/api/messenger/rooms', json={'kind': 'dm', 'user_id': ids['bob']}).json()
    mine = _say(e, dm, '자료 폴더 정리 부탁해요')
    other = _say(f, dm, '네')
    assert e.post(f"/api/messenger/messages/{other['id']}/order", json={'to': ids['bob']}).status_code == 403
    assert e.post(f"/api/messenger/messages/{mine['id']}/order", json={'to': ids['carol']}).status_code == 422
    r = e.post(f"/api/messenger/messages/{mine['id']}/order", json={'to': ids['bob'], 'title': '자료 폴더 정리', 'due': '2026-12-20'})
    assert r.status_code == 200, r.text
    assert e.post(f"/api/messenger/messages/{mine['id']}/order", json={'to': ids['bob']}).status_code == 409
    o = next(x for x in f.get('/api/orders', params={'box': 'received'}).json()['received'] if x['title'] == '자료 폴더 정리')
    assert o['project'] == '' and o['due'] == '2026-12-20'
    # 프로젝트 없는 지시를 맡기려면 프로젝트를 골라야 한다
    assert f.post(f"/api/orders/{o['id']}/reply", json={'action': 'delegate'}).status_code == 422
    assert f.post(f"/api/orders/{o['id']}/reply", json={'action': 'delegate', 'project': '남의 프로젝트'}).status_code == 403
    assert f.post(f"/api/orders/{o['id']}/reply", json={'action': 'delegate', 'project': '프로젝트 A'}).status_code == 200


def test_chat_tools_list_without_content_and_send_with_confirm(m):
    app, a, e, f, g, p, ids = m
    from server import automation_tools, messenger
    room = _room(e)
    e.post(f"/api/messenger/rooms/{room['id']}/messages", json={'body': '비밀 이야기'})
    with _conn(app) as c:
        bob = dict(c.execute("SELECT * FROM users WHERE username='bob'").fetchone())
    rt = app.state.automation
    out = automation_tools.call(rt, 'work_list_chat_rooms', {}, bob, 'http://t', {'db_path': messenger.RUNTIME['db']})
    assert out['rooms'][0]['unread'] == 1 and '비밀 이야기' not in str(out)
    pre = automation_tools.call(rt, 'work_send_chat_message', {'room': '프로젝트 A', 'text': '확인했어요'}, bob, 'http://t', {'db_path': messenger.RUNTIME['db']})
    assert pre['status'] == 'needs_confirmation'
    assert [x['body'] for x in e.get(f"/api/messenger/rooms/{room['id']}").json()['messages']] == ['비밀 이야기']
    done = automation_tools.call(rt, 'work_send_chat_message', {'room': '프로젝트 A', 'text': '확인했어요', 'confirmed': True}, bob, 'http://t', {'db_path': messenger.RUNTIME['db']})
    assert done['status'] == 'done'
    assert [x['body'] for x in e.get(f"/api/messenger/rooms/{room['id']}").json()['messages']] == ['비밀 이야기', '확인했어요']
    from server.chat_scope import LABELS
    assert LABELS['work_list_chat_rooms'] == '메신저 대화방' and LABELS['work_send_chat_message'] == '메신저 보내기'


# ---------------- 독립 리뷰에서 찾은 고장(3.3.0 배포 전) ----------------
def test_agent_context_never_includes_messages_from_before_work_on(agent):
    """업무 대화를 켜기 전 글은 회사 AI에게 앞 대화로도 보내지 않는다(켜고 끄기를 반복해도)."""
    app, a, e, f, g, p, ids, asked = agent
    grp = e.post('/api/messenger/rooms', json={'kind': 'group', 'name': '세 사람', 'user_ids': [ids['bob'], ids['carol']]}).json()
    _say(e, grp, 'PRIVATE-BEFORE-WORK 사적인 이야기')
    assert e.patch(f"/api/messenger/rooms/{grp['id']}", json={'work': True}).status_code == 200
    _say(e, grp, 'bob님 센서 표 정리해 주세요')
    assert e.patch(f"/api/messenger/rooms/{grp['id']}", json={'work': False}).status_code == 200
    _say(e, grp, 'PRIVATE-WHILE-OFF 꺼진 동안')
    assert e.patch(f"/api/messenger/rooms/{grp['id']}", json={'work': True}).status_code == 200
    _say(e, grp, 'carol님 일정표 보내 주세요')
    joined = '\n'.join(asked)
    assert 'bob님 센서 표' in joined and 'carol님 일정표' in joined
    assert 'PRIVATE-BEFORE-WORK' not in joined and 'PRIVATE-WHILE-OFF' not in joined


def test_delegate_twice_makes_one_agent_task(agent):
    """두 번 눌러도(또는 바로 처리와 겹쳐도) 맡긴 일은 하나."""
    app, a, e, f, g, p, ids, asked = agent
    room = _room(e)
    ANSWER['v'] = {'orders': [{'message_id': None, 'to': 'bob', 'title': '도면 검토', 'request': '도면 검토해 주세요.'}]}
    _say(e, room, 'bob님 도면 검토해 주세요')
    ANSWER['v'] = {'orders': []}
    o = f.get('/api/orders', params={'box': 'received'}).json()['received'][0]
    assert f.post(f"/api/orders/{o['id']}/reply", json={'action': 'delegate'}).status_code == 200
    assert f.post(f"/api/orders/{o['id']}/reply", json={'action': 'delegate'}).status_code == 409
    with _conn(app) as c:
        assert c.execute("SELECT COUNT(*) FROM agent_tasks WHERE title LIKE '%도면 검토%'").fetchone()[0] == 1
    # 맡긴 뒤에는 「지시 아니에요」로 닫지 못한다(돌고 있는 일과 어긋나서)
    assert f.post(f"/api/orders/{o['id']}/reply", json={'action': 'dismiss'}).status_code == 409


def test_person_removed_from_project_gets_nothing_more_from_its_room(agent):
    app, a, e, f, g, p, ids, asked = agent
    room = _room(e)
    _say(e, room, '처음 글')
    after = f.get('/api/messenger/updates', params={'after': 0}).json()['last_id']
    with _conn(app) as c:
        c.execute('DELETE FROM members WHERE project_id=? AND user_id=?', (p['id'], ids['bob']))
    from server import messenger, messenger_agent
    from server.db import connection
    with connection(messenger.RUNTIME['db']) as c:
        r = dict(c.execute('SELECT * FROM msg_rooms WHERE id=?', (room['id'],)).fetchone())
        row, _ = messenger.post(c, r, {'id': 0, 'name': ''}, 'AGENT RESULT SECRET', kind='agent')
        messenger.broadcast(c, room['id'], row)
    got = f.get('/api/messenger/updates', params={'after': after}).json()
    assert all('SECRET' not in m['body'] for m in got['messages'])
    assert all(r['id'] != room['id'] for r in got['rooms'])
    from server.notices import db_items
    with _conn(app) as c:
        bob = dict(c.execute('SELECT * FROM users WHERE id=?', (ids['bob'],)).fetchone())
        _, items = db_items(c, bob, since=0)
        assert all('SECRET' not in x['title'] for x in items)


def test_mark_read_rejects_non_number(m):
    app, a, e, f, g, p, ids = m
    room = _room(e)
    assert e.post(f"/api/messenger/rooms/{room['id']}/read", json={'last_read': 'x'}).status_code == 422
