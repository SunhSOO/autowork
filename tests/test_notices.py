"""PC 동그라미 알림 수 (server/notices.py): 처음엔 0, 새 메일·맡긴 일 끝남·수정 요청이 생기면 늘고, 봤음 뒤 0."""
import base64
import time
from test_app import env, save, submit, WEEK
from test_chat_sessions import worker


def test_notice_count_and_seen(env):
    app, a, e, f, p, ids = env
    w = worker(app, e, version='2.8.0')
    assert w.get('/api/connector/notices').json() == {'count': 0, 'items': []}   # 처음 읽으면 지금부터 센다
    assert e.get('/api/connector/notices').status_code in (401, 403)               # 로그인 쿠키로는 못 읽음
    time.sleep(1.1)
    # 새 메일(자료 넣기로 들어온 메일)
    e.post('/automation/api/project/create', json={'name': '알림 시험'})
    eml = 'From: a@x.kr\r\nTo: b@x.kr\r\nSubject: =?utf-8?b?' + base64.b64encode('납기 안내'.encode()).decode() + '?=\r\nDate: Tue, 01 Dec 2026 10:00:00 +0900\r\n\r\nhello\r\n'
    assert e.post('/automation/api/upload', json={'p': '알림 시험', 'kind': 'mail', 'filename': 'm.eml', 'data': base64.b64encode(eml.encode()).decode()}).status_code == 200
    # 관리자가 내 주간보고에 수정 요청
    r = submit(e, p, save(e, p).json()['version']).json()
    assert a.post(f"/api/reports/{r['id']}/request-changes", json={'reason': '수치 보충'}).status_code == 200
    got = w.get('/api/connector/notices').json()
    labels = sorted(x['label'] for x in got['items'])
    assert got['count'] >= 2 and '새 메일' in labels and '주간보고 수정 요청' in labels, got
    assert any(x['title'] == '납기 안내' for x in got['items'])
    assert w.post('/api/connector/notices/seen').json() == {'ok': True}
    assert w.get('/api/connector/notices').json()['count'] == 0
