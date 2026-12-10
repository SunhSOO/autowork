"""연결 프로그램 자동 업데이트: 실제 exe가 받아서 검증하고 바꿔 끼우고, 안 되면 되돌린다 (connectors/windows/Updater.cs).

실제 PC 연결과 부딪히지 않게 GAILAB_TEST_WORKER_KEY 로 다른 이름의 연결을 쓰고(알림 영역 아이콘도 띄우지 않는다),
서명은 시험용 열쇠(GAILAB_TEST_UPDATE_KEY)로 확인한다. 설치 폴더는 임시 폴더다.
"""
import ctypes
import hashlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from test_windows_setup import installer, run_install

pytestmark = pytest.mark.skipif(os.name != 'nt', reason='Windows executable integration')
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('connector_sign', ROOT / 'scripts/connector_sign.py')
sign = importlib.util.module_from_spec(spec); spec.loader.exec_module(sign)
NEW = '9.9.9'
BASE = ROOT / 'connectors/windows/GailabSetup.exe'


@pytest.fixture
def keys(tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = tmp_path / 'test-key.xml'; public.write_text(sign.public_xml(key.public_key()), encoding='utf-8')
    return key, public


def test_exe_tells_its_version_and_has_the_real_public_key(keys, tmp_path):
    from server.setup_packages import CONNECTOR_VERSION
    assert sign.exe_version(BASE) == CONNECTOR_VERSION
    # 시험 환경 변수가 없으면 exe 안의 진짜 공개 열쇠로 확인한다: 시험 열쇠로 한 서명은 통하지 않는다(열쇠가 없다는 말도 아니다)
    key, public = keys
    data = tmp_path / 'new.bin'; data.write_bytes(b'MZ' + os.urandom(2000))
    sig = sign.manifest(key, data.read_bytes(), NEW)
    out = subprocess.run([str(BASE), '--test-update-verify', str(data), NEW, sig['sha256'], str(sig['size']), sig['signature'], '2.13.0'], capture_output=True, encoding='utf-8', timeout=20)
    assert out.returncode == 1 and out.stdout.strip() == '서명이 맞지 않아요.'


def test_signature_size_and_version_are_checked(keys, tmp_path):
    key, public = keys
    env = {**os.environ, 'GAILAB_TEST_WORKER_KEY': 'verify-' + uuid.uuid4().hex, 'GAILAB_TEST_UPDATE_KEY': str(public)}
    data = tmp_path / 'new.bin'; data.write_bytes(b'MZ' + os.urandom(5000))
    sig = sign.manifest(key, data.read_bytes(), NEW)
    def check(file=data, version=NEW, sha=sig['sha256'], size=sig['size'], signature=sig['signature'], current='2.13.0'):
        return subprocess.run([str(BASE), '--test-update-verify', str(file), version, sha, str(size), signature, current], capture_output=True, encoding='utf-8', timeout=20, env=env).stdout.strip()
    assert check() == 'ok'
    assert check(current=NEW) == '지금보다 높은 버전이 아니에요.' and check(current='10.0.0') == '지금보다 높은 버전이 아니에요.'
    assert check(version='9.9.10') == '서명이 맞지 않아요.'                       # 서명된 버전만 통한다
    assert check(version='9.9.9\n') == '지금보다 높은 버전이 아니에요.'
    bad = tmp_path / 'bad.bin'; bad.write_bytes(data.read_bytes()[:-1] + b'!')
    assert check(file=bad) == '받은 파일이 깨졌어요.'
    assert check(file=bad, sha=hashlib.sha256(bad.read_bytes()).hexdigest()) == '서명이 맞지 않아요.'   # sha를 같이 바꿔도 서명에서 걸린다
    assert check(size=sig['size'] + 1) == '받은 파일 크기가 달라요.'
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert check(signature=sign.manifest(other, data.read_bytes(), NEW)['signature']) == '서명이 맞지 않아요.'
    assert check(signature='not base64!') == '서명을 확인하지 못했어요.'


# ---------------- 실제 흐름 ----------------
kernel = ctypes.windll.kernel32 if os.name == 'nt' else None


def held(key):
    """그 이름의 연결(--worker)이 돌고 있는가."""
    kernel.OpenMutexW.restype = ctypes.c_void_p
    h = kernel.OpenMutexW(0x00100000, False, 'Local\\' + key)
    if h: kernel.CloseHandle(ctypes.c_void_p(h))
    return bool(h)


def stop(key, folder):
    kernel.OpenEventW.restype = ctypes.c_void_p
    h = kernel.OpenEventW(0x0002, False, 'Local\\' + key + '-stop')
    if h:
        kernel.SetEvent(ctypes.c_void_p(h)); kernel.CloseHandle(ctypes.c_void_p(h))
    for _ in range(80):
        if not held(key): break
        time.sleep(.25)
    # 남은 시험용 프로세스만 끝낸다(경로가 이 시험의 임시 폴더인 것만. 이 PC의 실제 연결 프로그램은 건드리지 않는다)
    script = "Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($env:GAILAB_TEST_FOLDER) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
    subprocess.run(['powershell', '-NoProfile', '-Command', script], env={**os.environ, 'GAILAB_TEST_FOLDER': str(folder)}, capture_output=True, timeout=60)


@pytest.fixture
def pc(installer, keys, tmp_path, monkeypatch):
    """연결 프로그램을 설치한 임시 PC와, 서명된 새 버전을 올릴 수 있는 시험 서버."""
    exe, data, c = installer
    key, public = keys
    root = tmp_path / 'pc'
    assert run_install(exe, root).returncode == 0
    entry = json.loads((root / 'Home/.claude.json').read_text())['mcpServers']['gailab-weekly-report']
    command, credential = Path(entry['command']), Path(entry['args'][1])
    from server import connector_update, setup_packages
    folder = tmp_path / 'pkg'; folder.mkdir()
    (folder / 'update-key.xml').write_text(public.read_text(encoding='utf-8'), encoding='utf-8')
    def publish(content):
        (folder / 'GailabSetup.exe').write_bytes(content)
        (folder / 'GailabSetup.exe.sig.json').write_text(json.dumps(sign.manifest(key, content, NEW)), encoding='utf-8')
    monkeypatch.setattr(connector_update, 'DIR', folder)
    monkeypatch.setattr(connector_update, 'stage', lambda c: 'all')
    monkeypatch.setattr(setup_packages, 'CONNECTOR_VERSION', NEW)
    name = 'update-test-' + uuid.uuid4().hex
    env = {**os.environ, 'GAILAB_TEST_WORKER_KEY': name, 'GAILAB_TEST_UPDATE_KEY': str(public), 'GAILAB_TEST_UPDATE_IDLE': '0',
           'GAILAB_TEST_UPDATE_START': '15', 'GAILAB_TEST_UPDATE_CONFIRM': '6'}
    def results():
        with sqlite3.connect(tmp_path / 'test.sqlite3') as db:
            return db.execute('SELECT version,ok,reason,from_version FROM connector_update ORDER BY id').fetchall()
    def wait(done, seconds=90):
        until = time.time() + seconds
        while time.time() < until:
            if done(): return True
            time.sleep(.5)
        return False
    try:
        yield {'command': command, 'credential': credential, 'run': command.parent, 'publish': publish, 'env': env, 'results': results, 'wait': wait, 'key': name}
    finally:
        stop(name, tmp_path)


def test_worker_updates_itself_and_reports(pc):
    run, original = pc['run'], pc['command'].read_bytes()
    pc['publish'](BASE.read_bytes() + b'\0' * 16)                # 새 버전(끝에 0을 붙여 지금 파일과 구별)
    first = subprocess.Popen([str(pc['command']), '--worker', str(pc['credential'])], env=pc['env'])
    assert pc['wait'](pc['results']), '새 버전이 떴다는 보고가 오지 않았어요'
    assert pc['results']() == [(NEW, 1, '', '2.13.0')]
    assert first.wait(30) == 0                                    # 이전 프로세스는 넘겨주고 끝난다
    assert held(pc['key'])                                        # 새 프로세스가 연결을 잡고 있다
    assert pc['command'].read_bytes() == BASE.read_bytes() + b'\0' * 16
    assert (run / 'GailabConnector.old.exe').read_bytes() == original
    assert not (run / 'update.json').exists() and not (run / 'GailabConnector.new').exists()
    assert json.loads((run / 'update-last.json').read_text(encoding='utf-8-sig'))['ok'] is True
    time.sleep(7)                                                 # 다음 확인에서 같은 버전을 또 받지 않는다
    assert len(pc['results']()) == 1 and held(pc['key'])
    assert (run / 'code.dat').exists()                            # 연결 키는 그대로


def test_new_exe_that_does_not_start_is_rolled_back(pc, tmp_path):
    original = pc['command'].read_bytes()
    source = tmp_path / 'Dead.cs'; dead = tmp_path / 'dead.exe'
    source.write_text('class Dead { static int Main() { return 3; } }', encoding='utf-8')
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([str(compiler), '/nologo', '/out:' + str(dead), str(source)], check=True, capture_output=True)
    pc['publish'](dead.read_bytes())                              # 서명은 맞지만 연결을 잡지 않고 끝나는 exe
    first = subprocess.Popen([str(pc['command']), '--worker', str(pc['credential'])], env=pc['env'])
    assert pc['wait'](pc['results']), '실패 보고가 오지 않았어요'
    version, ok, reason, _ = pc['results']()[0]
    assert (version, ok) == (NEW, 0) and '되돌렸어요' in reason
    assert pc['command'].read_bytes() == original and first.poll() is None and held(pc['key'])   # 이전 버전이 제자리에서 계속 일한다
    assert not (pc['run'] / 'update.json').exists()
    time.sleep(7)
    assert len(pc['results']()) == 1                              # 바로 다시 받지 않는다(6시간 뒤)


def fail_polls_of_the_new_exe(pc, monkeypatch):
    """새 exe의 확인 요청만 실패하게 한다(update.json 이 있는 동안). whoami 는 그대로 된다."""
    from fastapi import HTTPException
    from server import connector_update
    real = connector_update.record
    def record(c, user_id, cid, version):
        if (pc['run'] / 'update.json').exists(): raise HTTPException(500, '새 버전의 확인 요청만 실패')
        return real(c, user_id, cid, version)
    monkeypatch.setattr(connector_update, 'record', record)


def test_old_process_watches_until_the_new_exe_confirms(pc, monkeypatch):
    """새 exe가 연결은 잡았지만 서버 확인을 못 마치고, 이전 프로세스는 서버에 닿는다 → 이전 프로세스가 새 exe를 끝내고 되돌린 뒤 계속 일한다."""
    original = pc['command'].read_bytes()
    fail_polls_of_the_new_exe(pc, monkeypatch)
    pc['publish'](BASE.read_bytes() + b'\0' * 16)
    env = {**pc['env'], 'GAILAB_TEST_UPDATE_WATCH': '6', 'GAILAB_TEST_UPDATE_CONFIRM': '600'}
    first = subprocess.Popen([str(pc['command']), '--worker', str(pc['credential'])], env=env)
    assert pc['wait'](pc['results'], 120), '되돌린 보고가 오지 않았어요'
    version, ok, reason, _ = pc['results']()[0]
    assert (version, ok) == (NEW, 0) and '연결하지 못해' in reason
    assert first.poll() is None and pc['command'].read_bytes() == original and held(pc['key'])
    assert not (pc['run'] / 'update.json').exists()


def test_new_exe_alone_goes_back_when_only_it_cannot_reach_the_server(pc, monkeypatch):
    """바꾼 직후 PC를 다시 켠 경우(지켜보는 이전 프로세스가 없다): 새 exe가 계속 확인에 실패하고 이전 exe는 서버에 닿으면 스스로 되돌린다."""
    run, original = pc['run'], pc['command'].read_bytes()
    fresh = BASE.read_bytes() + b'\0' * 16
    (run / 'GailabConnector.old.exe').write_bytes(original); pc['command'].write_bytes(fresh)
    (run / 'update.json').write_text(json.dumps({'version': NEW, 'from': '2.13.0', 'sha256': hashlib.sha256(fresh).hexdigest(), 'at': '2026-12-10T00:00:00Z'}), encoding='utf-8')
    fail_polls_of_the_new_exe(pc, monkeypatch)
    first = subprocess.Popen([str(pc['command']), '--worker', str(pc['credential'])], env=pc['env'])
    assert pc['wait'](pc['results'], 120), '되돌린 보고가 오지 않았어요'
    version, ok, reason, _ = pc['results']()[0]
    assert (version, ok) == (NEW, 0) and '연결하지 못해' in reason
    assert first.wait(30) == 0 and pc['command'].read_bytes() == original and held(pc['key'])


def test_old_exe_never_reports_success_for_a_leftover_update(pc):
    """되돌리기가 덜 끝나 update.json 이 남은 채 이전 exe가 다시 일할 때: 「잘 떴어요」라고 알리지 않고 마저 되돌린다."""
    run, original = pc['run'], pc['command'].read_bytes()
    (run / 'update.json').write_text(json.dumps({'version': NEW, 'from': '2.13.0', 'sha256': '0' * 64, 'at': '2026-12-10T00:00:00Z'}), encoding='utf-8')
    subprocess.Popen([str(pc['command']), '--worker', str(pc['credential'])], env=pc['env'])
    time.sleep(12)
    assert all(ok == 0 for _, ok, _, _ in pc['results']()) and held(pc['key'])
    assert pc['command'].read_bytes() == original
