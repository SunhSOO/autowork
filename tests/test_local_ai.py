"""회사 AI(server/local_ai.py): PC가 없어도 사내 올라마 모델이 답하고, 일봄 도구를 연결 프로그램과 같은 규칙으로 쓴다."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from test_app import env, client
from server import local_ai

MODEL = 'qwen-test:7b'


@pytest.fixture
def ollama(monkeypatch):
    """가짜 올라마: 첫 질문에는 work_list_projects 를 부르고, 도구 결과를 받으면 답한다."""
    seen = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, lines):
            self.send_response(200); self.send_header('Content-Type', 'application/x-ndjson'); self.end_headers()
            for x in lines: self.wfile.write((json.dumps(x, ensure_ascii=False) + '\n').encode())

        def do_GET(self):
            if self.path == '/api/tags':
                self._send([{'models': [{'name': MODEL, 'capabilities': ['completion', 'tools']}, {'name': 'embed:1', 'capabilities': ['embedding']}]}])

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            seen.append(body)
            if body['messages'][-1]['role'] == 'tool':
                self._send([{'message': {'role': 'assistant', 'content': '프로젝트를 '}, 'done': False},
                            {'message': {'role': 'assistant', 'content': '확인했어요.'}, 'done': True}])
            else:
                self._send([{'message': {'role': 'assistant', 'content': '', 'tool_calls': [{'function': {'name': 'work_list_projects', 'arguments': {}}}]}, 'done': True}])

    srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv('WEEKNOTE_OLLAMA_URL', f'http://127.0.0.1:{srv.server_address[1]}')
    local_ai._cache['at'] = 0
    yield seen
    srv.shutdown(); local_ai._cache['at'] = 0


def wait_done(c, jid):
    for _ in range(100):
        j = c.get(f'/api/automation/jobs/{jid}').json()
        if j['status'] in ('done', 'error'): return j
        time.sleep(.1)
    raise AssertionError('답이 끝나지 않았어요')


def test_company_ai_answers_without_a_pc_and_uses_tools(env, ollama):
    app, a, e, *_ = env
    opts = a.get('/api/chat-sessions/options').json()
    local = next(x for x in opts['engines'] if x['key'] == 'local')
    assert local['ready'] and opts['local'] and not opts['pc']
    assert [m['key'] for m in local['models']] == ['', MODEL]          # 임베딩 모델은 빼고
    assert opts['default']['engine'] == 'local'                          # PC가 없으면 회사 AI가 기본
    assert a.get('/automation/api/projects').json()['personal_ai']['cli'] is True   # 대화창이 열린다
    assert a.post('/api/automation/jobs', json={'message': '안녕', 'engine': 'claude'}).status_code == 409   # PC AI는 여전히 PC가 있어야
    r = a.post('/api/automation/jobs', json={'message': '프로젝트 뭐 있어?', 'engine': 'local'})
    assert r.status_code == 200, r.text
    job = wait_done(a, r.json()['id'])
    assert job['status'] == 'done', job
    kinds = [x['t'] for x in job['events']]
    assert 'tool' in kinds and kinds[-1] == 'done'
    assert next(x for x in job['events'] if x['t'] == 'tool')['label'] == '프로젝트'
    assert ''.join(x['v'] for x in job['events'] if x['t'] == 'text') == '프로젝트를 확인했어요.'
    first, second = ollama
    assert first['model'] == MODEL and any(t['function']['name'] == 'work_list_projects' for t in first['tools'])
    assert '회사 AI' in first['messages'][0]['content'] and first['think'] is False
    assert second['messages'][-1]['role'] == 'tool' and second['messages'][-1]['tool_name'] == 'work_list_projects'
    # 대화 목록에도 회사 AI로 남고, 같은 대화를 이어 물으면 앞 대화를 지시문에 붙인다
    s = a.get('/api/chat-sessions').json()['sessions'][0]
    assert s['ai'].startswith('회사 AI') and s['engine'] == 'local'
    r2 = a.post('/api/automation/jobs', json={'message': '더 자세히', 'engine': 'local', 'conversation': r.json()['conversation'], 'effort': 'high'})
    wait_done(a, r2.json()['id'])
    assert '프로젝트를 확인했어요.' in ollama[2]['messages'][0]['content'] and ollama[2]['think'] is True


def test_company_ai_is_hidden_when_not_configured_and_refused_when_down(env, monkeypatch):
    app, a, *_ = env
    monkeypatch.delenv('WEEKNOTE_OLLAMA_URL', raising=False); local_ai._cache['at'] = 0
    assert all(x['key'] != 'local' for x in a.get('/api/chat-sessions/options').json()['engines'])
    monkeypatch.setenv('WEEKNOTE_OLLAMA_URL', 'http://127.0.0.1:9'); local_ai._cache['at'] = 0
    local = next(x for x in a.get('/api/chat-sessions/options').json()['engines'] if x['key'] == 'local')
    assert local['ready'] is False
    r = a.post('/api/automation/jobs', json={'message': '안녕', 'engine': 'local'})
    assert r.status_code == 409 and '회사 AI' in r.json()['detail']
    local_ai._cache['at'] = 0


def test_version_endpoint_matches_page(env):
    app, a, *_ = env
    from server.automation import VERSION
    assert a.get('/api/version').json() == {'version': VERSION}
    assert f'connector-update.js?v={VERSION}' in a.get('/automation/').text


def test_weekdays_in_answers_follow_the_calendar():
    import datetime as dt
    t = dt.date(2026, 12, 3)
    assert local_ai.fix_days('12-12(금) 마감, 12-15(월) 시작, 01-16(토), 2026-12-03(수)', t) == '12-12(토) 마감, 12-15(화) 시작, 01-16(토), 2026-12-03(목)'
    assert local_ai.fix_days('13-40(월)', t) == '13-40(월)'


def test_manual_endpoint_serves_the_manual_to_signed_in_users(env):
    app, a, *_ = env
    t = a.get('/api/manual').json()['text']
    assert '## ' in t and '메일·회의 기록' in t and '발주처 양식' in t
    from test_app import client
    assert client(app).get('/api/manual').status_code == 401


def test_ai_evaluation_is_removed_from_ilbom_menus_and_tools(env):
    """2.30.0: AI 평가는 일봄에서 뺐다 — 메뉴·대화 화면 목록·AI 지시문·도구 목록에 없다(기능 코드는 남김)."""
    app, a, *_ = env
    page = a.get('/automation/').text
    assert 'data-tab="ai"' not in page and "ai:['AI 평가'" not in page
    from server import instructions
    assert 'AI 평가' not in instructions.SCOPE and 'ai=' not in instructions.LINKS
    from server.automation_tools import listing
    names = {t['name'] for t in listing(app.state.automation, {'role': 'admin', 'id': 1, 'name': 'x'})}
    assert 'work_ai_eval_status' not in names and 'work_run_ai_eval' not in names and 'work_list_projects' in names
