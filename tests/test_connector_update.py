"""연결 프로그램 자동 업데이트의 서버 쪽 (server/connector_update.py, docs/v3-design.md 3장)."""
import importlib.util
import json
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from test_app import env, client, HEADERS
from test_windows_setup import payload

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('connector_sign', ROOT / 'scripts/connector_sign.py')
sign = importlib.util.module_from_spec(spec); spec.loader.exec_module(sign)
NEW = '9.9.9'


@pytest.fixture
def pkg(tmp_path, monkeypatch):
    """서명된 새 버전(9.9.9)이 서버에 올라와 있는 상태."""
    from server import connector_update, setup_packages
    folder = tmp_path / 'pkg'; folder.mkdir()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    data = b'MZ' + os.urandom(3000)
    (folder / 'GailabSetup.exe').write_bytes(data)
    (folder / 'update-key.xml').write_text(sign.public_xml(key.public_key()), encoding='utf-8')
    (folder / 'GailabSetup.exe.sig.json').write_text(json.dumps(sign.manifest(key, data, NEW)), encoding='utf-8')
    monkeypatch.setattr(connector_update, 'DIR', folder)
    monkeypatch.setattr(setup_packages, 'CONNECTOR_VERSION', NEW)
    return folder, key, data


def pc(app, web, version='2.13.0'):
    """그 직원이 연결 프로그램을 설치한 PC 한 대: (PC 연결, Claude Desktop이 띄운 연결)."""
    data = payload(web.post('/api/connections/windows', json={}).content)
    def link(token):
        c = TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 1234))
        c.headers['Authorization'] = 'Bearer ' + token
        if version: c.headers['X-Gailab-Connector'] = version
        return c
    return link(data['codeToken']), link(data['desktopToken'])


def poll(worker):
    r = worker.post('/api/automation/worker/poll', json={'ready': False}); assert r.status_code == 200, r.text
    return r.json().get('update')


def test_offer_follows_stage_and_version(env, pkg):
    app, a, e, f, p, ids = env
    mine, _ = pc(app, a); staff, _ = pc(app, e); old, _ = pc(app, f, '2.12.0')
    assert a.get('/api/admin/connector-update').json()['stage'] == 'mine'       # 새 버전은 「내 PC만」에서 시작한다
    offer = poll(mine)
    assert offer['version'] == NEW and offer['size'] == len(pkg[2]) and set(offer) == {'version', 'size', 'sha256', 'signature'}
    assert poll(staff) is None and poll(old) is None
    assert e.put('/api/admin/connector-update', json={'stage': 'all'}).status_code == 403
    assert a.put('/api/admin/connector-update', json={'stage': 'all'}).json()['stage'] == 'all'
    assert poll(staff)['version'] == NEW
    assert poll(old) is None                                                      # 2.13.0보다 낮으면 스스로 못 바꾼다 → 다시 설치
    seen = {x['username']: x for x in a.get('/api/admin/connector-update').json()['pcs']}
    assert seen['alice']['state'] == 'updating' and seen['bob']['state'] == 'manual' and seen['bob']['version'] == '2.12.0'
    assert a.put('/api/admin/connector-update', json={'stage': 'off'}).json()['stage'] == 'off'
    assert poll(mine) is None and poll(staff) is None
    assert a.put('/api/admin/connector-update', json={'stage': 'nope'}).status_code == 422
    assert e.get('/api/admin/connector-update').status_code == 403
    done, _ = pc(app, e, NEW)
    a.put('/api/admin/connector-update', json={'stage': 'all'})
    assert poll(done) is None                                                     # 이미 최신


def test_new_version_goes_back_to_my_pc_only(env, pkg, monkeypatch):
    app, a, e, f, p, ids = env
    from server import setup_packages
    a.put('/api/admin/connector-update', json={'stage': 'all'})
    monkeypatch.setattr(setup_packages, 'CONNECTOR_VERSION', '9.9.10')            # 다음 버전이 올라오면
    assert a.get('/api/admin/connector-update').json()['stage'] == 'mine'


def test_file_needs_pc_key_and_matches_signature(env, pkg):
    app, a, e, f, p, ids = env
    worker, desktop = pc(app, e)
    got = worker.get('/api/connector/update/file')
    assert got.status_code == 200 and got.content == pkg[2]
    assert sign.verify(pkg[1].public_key(), got.content, {**poll_all(a, worker), 'size': len(got.content)})
    assert desktop.get('/api/connector/update/file').status_code == 401           # PC 연결 키만
    assert TestClient(app, base_url='http://127.0.0.1').get('/api/connector/update/file').status_code == 401
    assert e.get('/api/connector/update/file').status_code == 401                 # 웹 로그인으로는 받지 않는다


def poll_all(a, worker):
    a.put('/api/admin/connector-update', json={'stage': 'all'})
    return poll(worker)


def test_two_failures_or_one_success_stop_the_offer(env, pkg):
    app, a, e, f, p, ids = env
    a.put('/api/admin/connector-update', json={'stage': 'all'})
    one, _ = pc(app, e); two, _ = pc(app, f)
    report = lambda w, ok, reason='': w.post('/api/connector/update/result', json={'version': NEW, 'ok': ok, 'reason': reason, 'from': '2.13.0'})
    assert report(one, False, '새 버전이 뜨지 않았어요').status_code == 200 and poll(one)['version'] == NEW
    report(one, False, '서명이 맞지 않아요')
    assert poll(one) is None                                                      # 2번 실패 → 다시 설치 안내로
    assert report(two, True).status_code == 200 and poll(two) is None             # 성공한 버전은 다시 보내지 않는다
    seen = {x['username']: x for x in a.get('/api/admin/connector-update').json()['pcs']}
    assert seen['alice']['state'] == 'manual' and seen['alice']['last'] == {'version': NEW, 'ok': False, 'reason': '서명이 맞지 않아요', 'at': seen['alice']['last']['at']}
    assert seen['bob']['last']['ok'] is True
    assert one.post('/api/connector/update/result', json={'version': 'x', 'ok': True}).status_code == 422


def test_staff_can_turn_it_off_for_their_pc(env, pkg):
    app, a, e, f, p, ids = env
    a.put('/api/admin/connector-update', json={'stage': 'all'})
    worker, _ = pc(app, e); poll(worker)
    mine = e.get('/api/connector/update/mine').json()['pcs']
    assert len(mine) == 1 and mine[0]['auto_update'] and mine[0]['state'] == 'updating'
    assert f.put('/api/connector/update/mine', json={'id': mine[0]['id'], 'enabled': False}).status_code == 404   # 남의 PC는 못 바꾼다
    off = e.put('/api/connector/update/mine', json={'id': mine[0]['id'], 'enabled': False}).json()['pcs'][0]
    assert off['state'] == 'off' and poll(worker) is None
    assert {x['username']: x['state'] for x in a.get('/api/admin/connector-update').json()['pcs']}['alice'] == 'off'
    e.put('/api/connector/update/mine', json={'id': mine[0]['id'], 'enabled': True})
    assert poll(worker)['version'] == NEW


def test_no_offer_without_a_valid_signature(env, pkg):
    app, a, e, f, p, ids = env
    folder, key, data = pkg
    a.put('/api/admin/connector-update', json={'stage': 'all'})
    worker, _ = pc(app, e)
    assert poll(worker)
    sig = json.loads((folder / 'GailabSetup.exe.sig.json').read_text())
    def broken(change, word):
        (folder / 'GailabSetup.exe.sig.json').write_text(json.dumps({**sig, **change}))
        view = a.get('/api/admin/connector-update').json()
        assert poll(worker) is None and not view['ready'] and word in view['problem'], view
        assert worker.get('/api/connector/update/file').status_code == 404
    broken({'version': '9.9.8'}, '버전')
    broken({'sha256': '0' * 64}, '달라요')
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    broken(sign.manifest(other, data, NEW), '공개 열쇠')                          # 다른 열쇠로 한 서명
    (folder / 'GailabSetup.exe.sig.json').unlink()
    assert poll(worker) is None and '서명 파일' in a.get('/api/admin/connector-update').json()['problem']
    assert a.get('/api/users').status_code == 200                                 # 직원 관리 화면은 그대로 열린다


def test_claude_started_bridge_is_not_told_to_reinstall(env, pkg, monkeypatch):
    """PC 연결이 스스로 새 버전이 된 뒤, Claude가 띄워 둔 예전 연결에는 「Claude를 닫았다 열기」만 안내한다."""
    app, a, e, f, p, ids = env
    worker, desktop = pc(app, e, NEW)
    poll(worker)
    desktop.headers['X-Gailab-Connector'] = '2.13.0'
    said = desktop.post('/api/mcp/whoami', json={}).json()['connector_update']
    assert '닫았다 열면' in said and '다시 설치할 필요는 없' in said
    status = e.get('/api/connector-status').json()
    assert status['outdated'] == [] and status['restart'] == ['desktop']
    # 같은 키로 Claude Code가 띄운 예전 연결이 요청해도 직원 관리의 버전은 PC 연결 기준이다
    worker.headers['X-Gailab-Connector'] = '2.13.0'; worker.post('/api/mcp/whoami', json={}); worker.headers['X-Gailab-Connector'] = NEW
    row = next(u for u in a.get('/api/users').json() if u['username'] == 'alice')['pc']
    assert row['version'] == NEW and not row['outdated'] and row['update'] == 'current'
    # PC 연결도 예전이고 곧 저절로 바뀔 PC: 대화에는 아무 안내도 붙이지 않는다. 스스로 못 바꾸는 PC만 다시 설치.
    a.put('/api/admin/connector-update', json={'stage': 'all'})
    w2, d2 = pc(app, f, '2.13.0'); poll(w2)
    assert 'connector_update' not in d2.post('/api/mcp/whoami', json={}).json()
    assert f.get('/api/connector-status').json()['outdated'] == [] and f.get('/api/connector-status').json()['auto'] is True
    w3, d3 = pc(app, f, '2.12.0'); poll(w3)
    assert '새 연결 프로그램 받기' in d3.post('/api/mcp/whoami', json={}).json()['connector_update']
    assert [x['client_version'] for x in f.get('/api/connector-status').json()['outdated']] == ['2.12.0', '2.12.0']
    # 한 사람이 PC 두 대를 쓸 때: 두 번 실패한 PC에만 다시 설치를 안내한다(다른 PC가 멀쩡하다고 넘어가지 않는다)
    w4, d4 = pc(app, e, '2.13.0'); poll(w4); w5, d5 = pc(app, e, '2.13.0'); poll(w5)
    for _ in range(2): w4.post('/api/connector/update/result', json={'version': NEW, 'ok': False, 'reason': '시험'})
    poll(w5); poll(w4)
    assert '새 연결 프로그램 받기' in d4.post('/api/mcp/whoami', json={}).json()['connector_update']
    assert 'connector_update' not in d5.post('/api/mcp/whoami', json={}).json()
    a.put('/api/admin/connector-update', json={'stage': 'mine'})                 # 아직 차례가 아닌 PC에도 다시 설치하라고 하지 않는다
    assert 'connector_update' not in d2.post('/api/mcp/whoami', json={}).json()
    assert [x['client_version'] for x in f.get('/api/connector-status').json()['outdated']] == ['2.12.0', '2.12.0']


def test_chat_tool_is_admin_only(env, pkg):
    app, a, e, f, p, ids = env
    worker, _ = pc(app, e); poll(worker)
    admin_pc, _ = pc(app, a, NEW); poll(admin_pc)
    assert worker.post('/api/mcp/work_connector_status', json={}).status_code == 403
    out = admin_pc.post('/api/mcp/work_connector_status', json={}).json()
    assert out['latest'] == NEW and out['stage'] == '내 PC만' and {x['직원'] for x in out['pcs']} == {'관리자', 'alice'}
    assert next(x for x in out['pcs'] if x['직원'] == 'alice')['상태'] == '차례를 기다림'
    from server.chat_scope import LABELS
    assert LABELS['work_connector_status'] == '연결 프로그램 상태'
