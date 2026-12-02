"""연결 프로그램 2.8.1 진단: AI마다 안 되는 까닭(notes)·설치 결과 보고 → 대화창 안내와 직원 관리 「PC 연결」."""
from test_app import env
from test_chat_sessions import worker


def test_notes_and_install_report_show_for_admin(env):
    app, a, e, f, p, ids = env
    w = worker(app, e, version='2.8.1', engines={'claude': False, 'codex': False, 'gemini': False})
    w.post('/api/automation/worker/poll', json={'ready': False, 'engines': {'claude': False, 'codex': False, 'gemini': False},
                                               'notes': {'claude': 'Claude Code를 찾지 못했어요. 설치: …', 'codex': 'Codex 로그인이 필요해요.', 'bad': 'x'}})
    opts = e.get('/api/chat-sessions/options').json()
    claude = next(x for x in opts['engines'] if x['key'] == 'claude')
    assert claude['help'].startswith('Claude Code를 찾지 못했어요')   # 대화창 안내에 이 PC의 까닭이 나온다
    assert w.post('/api/connector/report', json={'stage': 'install', 'ok': False, 'text': '보고 계정 정보가 일치하지 않아요.', 'os': 'Windows 11',
                                                  'notes': {'claude': 'X 없음'}}).json() == {'ok': True}
    assert e.post('/api/connector/report', json={'ok': True}).status_code in (401, 403)   # 로그인 쿠키로는 못 보냄
    users = {u['username']: u for u in a.get('/api/users').json()}
    pc = users['alice']['pc']
    assert pc['online'] and pc['notes']['codex'] == 'Codex 로그인이 필요해요.' and 'bad' not in pc['notes']
    assert pc['report']['ok'] is False and '일치하지' in pc['report']['text'] and pc['report']['notes'] == {'claude': 'X 없음'}
    assert users['bob']['pc']['report'] is None and not users['bob']['pc']['online']
    assert e.get('/api/users').status_code == 403
