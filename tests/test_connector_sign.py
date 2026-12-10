"""연결 프로그램 자동 업데이트 서명 도구 (scripts/connector_sign.py)."""
import importlib.util
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('connector_sign', ROOT / 'scripts/connector_sign.py')
sign = importlib.util.module_from_spec(spec); spec.loader.exec_module(sign)


def test_sign_and_verify_round_trip():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    data = b'MZ' + os.urandom(4000)
    sig = sign.manifest(key, data, '9.9.9')
    public = sign.load_public(sign.public_xml(key.public_key()))
    assert sign.verify(public, data, sig)
    assert not sign.verify(public, data + b'x', sig)                       # 파일이 바뀌면 안 맞는다
    assert not sign.verify(public, data, {**sig, 'version': '9.9.10'})     # 버전만 바꿔도 안 맞는다(낮은 버전을 새 것처럼 내놓지 못한다)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert not sign.verify(sign.load_public(sign.public_xml(other.public_key())), data, sig)   # 다른 열쇠


@pytest.mark.skipif(os.name != 'nt', reason='Windows DPAPI')
def test_private_key_file_is_locked_to_this_windows_user():
    secret = b'-----secret-----' * 8
    locked = sign._dpapi(secret, True)
    assert secret not in locked and sign._dpapi(locked, False) == secret


def test_repository_holds_only_the_public_key():
    xml = sign.PUBLIC.read_text(encoding='utf-8')
    sign.load_public(xml)                                                   # 모양이 맞고
    assert '<D>' not in xml and '<P>' not in xml and 'PRIVATE' not in xml   # 비밀 쪽은 없다
