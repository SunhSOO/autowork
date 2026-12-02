"""대화창 도구: 서명 받기 링크, 표준양식·05-1 받기, 대화창 첨부, 일정 달력(MCP Apps 화면)과 연결 프로그램 전달."""
import base64
import json
import os
import socket
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from server import chat_links
from server.app import create_app
from test_app import env, client, WEEK, save, submit
from test_work_tools import connect, call, ok, sent

ROOT = Path(__file__).resolve().parents[1]


def link_key(db):
    return bytes.fromhex(db.execute("SELECT value FROM app_secrets WHERE name='chat_links'").fetchone()[0])


def path_of(url):
    return urlsplit(url).path


def test_calendar_returns_screen_data_and_text_fallback(env):
    app, a, e, f, p, ids = env
    b = connect(app, e)
    ok(b, 'create_project', name='달력')
    for params in [{'id': 'WBS-1', 'name': '설계', 'start': '2026-11-02', 'due': '2026-11-20', 'owner': 'alice'},
                   {'id': 'WBS-1.1', 'name': '화면 설계', 'start': '2026-11-03', 'due': '2026-11-10', 'owner': 'bob'},
                   {'id': 'WBS-2', 'name': '개발', 'start': '2026-11-16', 'due': '2026-12-18', 'owner': 'alice'}]:
        assert ok(b, 'task_action', project='달력', action='add_task', params=params, confirmed=True)['status'] == 'done'
    tools = {t['name']: t for t in b.post('/api/connector/tools', json={}).json()['tools']}
    assert tools['work_show_calendar']['_meta'] == {'ui': {'resourceUri': 'ui://gailab/calendar'}}
    assert tools['work_attach_upload']['_meta']['ui']['visibility'] == ['app']
    assert tools['work_save_to_pc']['localSave'] == 'url' and 'work_weekly_standard_hwpx' not in tools

    cal = ok(b, 'show_calendar', project='달력', month='2026-11')
    assert cal['month'] == '2026-11' and {t['id'] for t in cal['tasks']} == {'WBS-1', 'WBS-1.1', 'WBS-2'}
    child = next(t for t in cal['tasks'] if t['id'] == 'WBS-1.1')
    assert child['parent'] == 'WBS-1' and child['level'] == 2 and child['owner'] == 'bob'
    md = cal['markdown']
    assert '| 월 | 화 | 수 | 목 | 금 | 토 | 일 |' in md and '▶설계' in md and 'WBS 간트' in md and '```text' in md
    assert '이 달에 걸친 작업 3건' in cal['summary']
    only = ok(b, 'show_calendar', project='달력', month='2026-11', owner='bob')
    assert [t['id'] for t in only['tasks']] == ['WBS-1.1']
    assert call(b, 'show_calendar', project='달력', month='2026-13').status_code in (400, 422)

    screens = {r['uri']: r for r in b.post('/api/connector/ui', json={}).json()['resources']}
    assert set(screens) == {'ui://gailab/calendar', 'ui://gailab/attach'}
    assert all(r['mimeType'] == 'text/html;profile=mcp-app' and r['text'].startswith('<!DOCTYPE html>') for r in screens.values())
    assert client(app).post('/api/connector/ui', json={}).status_code == 401


def test_signed_links_download_without_login_but_follow_account_rights(env):
    app, a, e, f, p, ids = env
    b = connect(app, e)
    listed = ok(b, 'list_forms')
    assert listed['total'] >= 80 and any(s['name'] == '착수' for s in listed['stages'])
    found = ok(b, 'list_forms', query='주간보고')['forms']
    form = next(x for x in found if x['code'] == '05-1')
    hwpx = client(app).get(path_of(form['download']['hwpx']))
    assert hwpx.status_code == 200 and hwpx.content.startswith(b'PK') and 'attachment' in hwpx.headers['content-disposition']

    # 05-1 주간보고: 관리자만. 종합본이 있어야 하고, 링크는 로그인 없이 받힌다.
    admin = connect(app, a)
    assert call(b, 'weekly_standard_hwpx', project='프로젝트 A').status_code == 403
    assert call(admin, 'weekly_standard_hwpx', project='프로젝트 A').status_code == 404
    submit(e, p, save(e, p).json()['version'])
    assert a.post(f"/api/projects/{p['id']}/summaries", json={'week': WEEK}).status_code == 200
    made = ok(admin, 'weekly_standard_hwpx', project='프로젝트')
    assert made['week'] == WEEK and made['state'] == '초안' and made['file'].endswith('_초안.hwpx')
    weekly = client(app).get(path_of(made['download']))
    assert weekly.status_code == 200 and weekly.content.startswith(b'PK')

    # 링크를 만든 계정이 비활성화되면 바로 막힌다. 고친 링크·기한 지난 링크도 열리지 않는다.
    db = sqlite3.connect(app.state.automation.root.parent / 'test.sqlite3'); key = link_key(db)
    old = chat_links.sign(key, ids['alice'], 'form', {'rel': 'md/05-1_주간보고.md'}, ttl=1, now=time.time() - 10)
    assert client(app).get('/dl/' + old).status_code == 410
    forged = chat_links.sign(b'x' * 32, ids['alice'], 'form', {'rel': 'md/05-1_주간보고.md'})
    assert client(app).get('/dl/' + forged).status_code == 404
    escape = chat_links.sign(key, ids['alice'], 'form', {'rel': '../server/app.py'})
    assert client(app).get('/dl/' + escape).status_code == 404
    db.execute('UPDATE users SET active=0 WHERE id=?', (ids['admin'],)); db.commit(); db.close()
    assert client(app).get(path_of(made['download'])).status_code == 403


def test_attach_in_chat_and_upload_page(env):
    app, a, e, f, p, ids = env
    b = connect(app, e)
    ok(b, 'create_project', name='첨부')
    panel = ok(b, 'attach_files', project='첨부')
    assert panel['project'] == '첨부' and path_of(panel['upload']).startswith('/up/')
    # 대화창 첨부 칸이 보내는 내용 (연결 프로그램을 거쳐 그대로 서버로)
    added = ok(b, 'attach_upload', project='첨부', files=[sent('회의록.txt', '최종보고서 일정 논의\n'), sent('그림.png', b'\x89PNG')])
    assert (added['added'], added['failed']) == (1, 1) and '넣을 수 없습니다' in added['results'][1]['error']
    # 경로 문자열은 첨부 칸에서 올 수 없다
    assert call(b, 'attach_upload', project='첨부', files=['C:/secret.txt']).status_code == 422

    page = client(app).get(path_of(panel['upload']))
    assert page.status_code == 200 and '첨부 · 자료 올리기' in page.text and "script-src 'unsafe-inline'" in page.headers['content-security-policy']
    token = path_of(panel['upload']).split('/')[-1]
    anonymous = client(app)
    bare = TestClient(app, base_url='http://127.0.0.1')   # 업로드 페이지가 붙이는 사이트 표시가 없는 요청
    assert bare.post('/api/chat-upload/' + token, json={'files': [sent('메일.txt', '안녕하세요')]}).status_code == 403
    done = anonymous.post('/api/chat-upload/' + token, json={'files': [sent('통화 기록.txt', '일정 변경 없음')], 'kind': 'call'})
    assert done.status_code == 200 and done.json()['added'] == 1, done.text
    records = ok(b, 'list_records', project='첨부')['records']
    assert len(records) == 2 and any(r['kind'] == 'call' for r in records)
    # 받기 링크로는 올릴 수 없다
    file_link = chat_links.sign(link_key(sqlite3.connect(app.state.automation.root.parent / 'test.sqlite3')), ids['alice'], 'file', {'p': '첨부', 'rel': 'x'})
    assert anonymous.post('/api/chat-upload/' + file_link, json={'files': [sent('a.txt', 'a')]}).status_code == 404
    assert client(app).get('/up/' + token[:-3] + 'AAA').status_code == 404


def test_old_connector_cannot_save_to_pc_and_is_told_to_update(env):
    app, a, e, f, p, ids = env
    r = call(connect(app, e), 'save_to_pc', url='http://127.0.0.1/dl/x')
    assert r.status_code == 400 and '연결 프로그램' in r.json()['detail']


def bridge_requests():
    return [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {'extensions': {'io.modelcontextprotocol/ui': {'mimeTypes': ['text/html;profile=mcp-app']}}}}},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'resources/list'},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'resources/read', 'params': {'uri': 'ui://gailab/calendar'}},
            {'jsonrpc': '2.0', 'id': 5, 'method': 'resources/read', 'params': {'uri': 'ui://gailab/없음'}},
            {'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call', 'params': {'name': 'work_show_calendar', 'arguments': {'project': '연결 달력', 'month': '2026-11'}}},
            {'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call', 'params': {'name': 'work_list_forms', 'arguments': {'query': '05-1'}}}]


def check_bridge(command, env_vars, tmp_path, c):
    downloads = tmp_path / '받은 파일'; downloads.mkdir(exist_ok=True)
    first = subprocess.run(command, input='\n'.join(map(json.dumps, bridge_requests())) + '\n', capture_output=True, encoding='utf-8',
                           env={**os.environ, **env_vars, 'GAILAB_DOWNLOAD_DIR': str(downloads)}, timeout=30)
    replies = {x['id']: x for x in map(json.loads, first.stdout.splitlines())}
    assert 'resources' in replies[1]['result']['capabilities']
    tools = {t['name']: t for t in replies[2]['result']['tools']}
    assert tools['work_show_calendar']['_meta']['ui']['resourceUri'] == 'ui://gailab/calendar'
    assert all('localSave' not in t and 'localFiles' not in t for t in tools.values())
    assert {r['uri'] for r in replies[3]['result']['resources']} == {'ui://gailab/calendar', 'ui://gailab/attach'}
    assert all('text' not in r for r in replies[3]['result']['resources'])
    content = replies[4]['result']['contents'][0]
    assert content['mimeType'] == 'text/html;profile=mcp-app' and 'ui/initialize' in content['text']
    assert replies[5]['error']['code'] == -32002
    cal = replies[6]['result']
    assert cal['structuredContent']['project'] == '연결 달력' and json.loads(cal['content'][0]['text'])['month'] == '2026-11'
    link = json.loads(replies[7]['result']['content'][0]['text'])['forms'][0]['download']['hwpx']
    other = 'http://example.com/dl/' + link.rsplit('/', 1)[-1]
    saves = [{'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'work_save_to_pc', 'arguments': {'url': link}}},
             {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'work_save_to_pc', 'arguments': {'url': link}}},
             {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'work_save_to_pc', 'arguments': {'url': other}}},
             {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call', 'params': {'name': 'work_save_to_pc', 'arguments': {'url': link[:-4] + 'AAAA'}}}]
    second = subprocess.run(command, input='\n'.join(map(json.dumps, [bridge_requests()[0], {'jsonrpc': '2.0', 'id': 99, 'method': 'tools/list'}] + saves)) + '\n',
                            capture_output=True, encoding='utf-8', env={**os.environ, **env_vars, 'GAILAB_DOWNLOAD_DIR': str(downloads)}, timeout=60)
    out = {x['id']: x for x in map(json.loads, second.stdout.splitlines())}
    one, two = json.loads(out[1]['result']['content'][0]['text']), json.loads(out[2]['result']['content'][0]['text'])
    # 같은 이름은 덮어쓰지 않고 번호를 붙인다 (두 요청이 동시에 처리될 수 있어 순서는 보지 않는다).
    assert {Path(one['saved']).name, Path(two['saved']).name} == {'05-1_주간보고.hwpx', '05-1_주간보고 (1).hwpx'}
    assert Path(one['saved']).read_bytes().startswith(b'PK') and Path(one['saved']).parent == downloads
    assert out[3]['result']['isError'] and '회사 보고 서버' in out[3]['result']['content'][0]['text']
    assert out[4]['result']['isError'] and '링크' in out[4]['result']['content'][0]['text']
    # 새 연결 프로그램은 자기 버전을 알려서 다시 설치 안내에 나오지 않는다.
    assert c.get('/api/connector-status').json()['outdated'] == []


@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.delenv('WEEKNOTE_PUBLIC_URL', raising=False)
    app = create_app(tmp_path / 'live.sqlite3')
    sock = socket.socket(); sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', ws='none'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True); thread.start()
    try:
        for _ in range(100):
            if server.started: break
            time.sleep(.02)
        with httpx.Client(base_url=f'http://127.0.0.1:{port}', headers={'X-Requested-With': 'Weeknote'}, timeout=30) as c:
            c.post('/api/setup', json={'username': 'admin', 'name': '관리자', 'password': 'admin'})
            from test_app import join
            join(c, c, {'username': 'worker', 'name': '직원', 'password': 'password-long-123', 'team': 'SI팀', 'position': '사원'})
            assert c.post('/automation/api/project/create', json={'name': '연결 달력'}).status_code == 200
            yield c
    finally:
        server.should_exit = True; thread.join(5); sock.close()


def test_node_bridge_passes_screens_and_saves_downloads(live, tmp_path):
    import io, zipfile
    package = live.post('/api/connections/package', json={'app': 'code'})
    archive = zipfile.ZipFile(io.BytesIO(package.content)); archive.extractall(tmp_path / 'package')
    settings = json.loads(archive.read('weeknote/.mcp.json'))['mcpServers']['weeknote']['env']
    check_bridge(['node', str(tmp_path / 'package/weeknote/bridge.mjs')], settings, tmp_path, live)


@pytest.mark.skipif(os.name != 'nt', reason='Windows executable integration')
def test_windows_bridge_passes_screens_and_saves_downloads(live, tmp_path):
    from test_windows_setup import run_install
    exe = tmp_path / '설치.exe'; exe.write_bytes(live.post('/api/connections/windows', json={}).content)
    root = tmp_path / 'PC'; (root / 'Home').mkdir(parents=True)
    p = run_install(exe, root); assert p.returncode == 0, p.stdout + p.stderr
    entry = json.loads((root / 'Home/.claude.json').read_text(encoding='utf-8-sig'))['mcpServers']['gailab-weekly-report']
    check_bridge([entry['command'], *entry['args']], {}, tmp_path, live)


def test_old_connectors_are_found_and_told_to_reinstall(env):
    app, a, e, f, p, ids = env
    from server.setup_packages import CONNECTOR_VERSION
    for source in ('connectors/bridge.mjs', 'connectors/windows/Setup.cs'):
        assert f"'{CONNECTOR_VERSION}'" in (ROOT / source).read_text(encoding='utf-8').replace('"', "'"), source
    assert e.get('/api/connector-status').json()['outdated'] == []          # 아직 쓴 연결이 없으면 안내하지 않는다
    old, new = connect(app, e), connect(app, e)
    new.headers['X-Gailab-Connector'] = CONNECTOR_VERSION
    listed = ok(old, 'list_projects')
    assert '예전 버전' in listed['connector_update'] and '/automation/' in listed['connector_update']
    assert 'connector_update' in old.post('/api/mcp/whoami', json={}).json()
    assert 'connector_update' not in ok(new, 'list_projects') and 'connector_update' not in new.post('/api/mcp/whoami', json={}).json()
    status = e.get('/api/connector-status').json()
    assert status['latest'] == CONNECTOR_VERSION and len(status['outdated']) == 1 and status['outdated'][0]['client_version'] is None
    assert status['changes'] and f.get('/api/connector-status').json()['outdated'] == []   # 다른 직원 연결은 보이지 않는다
    old.headers['X-Gailab-Connector'] = '2.5.9'
    ok(old, 'list_projects')
    assert e.get('/api/connector-status').json()['outdated'][0]['client_version'] == '2.5.9'
    old.headers['X-Gailab-Connector'] = '<script>'
    ok(old, 'list_projects')
    assert e.get('/api/connector-status').json()['outdated'][0]['client_version'] is None
    # 해제한 연결은 안내에서 빠진다
    e.delete('/api/connections/' + str(status['outdated'][0]['id']))
    assert e.get('/api/connector-status').json()['outdated'] == []
    assert client(app).get('/api/connector-status').status_code == 401
    assert '/static/connector-update.js' in e.get('/automation/').text and '/static/connector-update.js' in e.get('/').text
