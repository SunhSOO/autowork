"""연결 프로그램 자동 업데이트의 서명 도구 (docs/v3-design.md 3.3).

    python scripts/connector_sign.py init          열쇠가 없으면 만들고 공개 열쇠를 connectors/windows/update-key.xml 에 쓴다
    python scripts/connector_sign.py sign <exe>    <exe>.sig.json 을 만든다(버전·크기·sha256·서명)
    python scripts/connector_sign.py check <exe>   <exe>.sig.json 이 그 exe 와 공개 열쇠에 맞는지 본다

비밀 열쇠는 이 PC의 Windows 사용자만 풀 수 있게 잠가(DPAPI) 저장소 밖(%LOCALAPPDATA%/IlbomSigning)에 둔다.
화면에 찍지 않고, 저장소·서버·대화에 올리지 않는다. 열쇠를 잃으면 모든 PC가 한 번 다시 설치해야 한다.
"""
import base64
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / 'connectors/windows/update-key.xml'
HEAD = 'ilbom-connector-update'


def message(version, sha256, size):
    """서명하는 글. 연결 프로그램(Updater.cs)과 서버(connector_update.py)가 같은 모양으로 만든다."""
    return f'{HEAD}\n{version}\n{sha256}\n{size}'.encode('utf-8')


def _b64(number):
    return base64.b64encode(number.to_bytes((number.bit_length() + 7) // 8, 'big')).decode('ascii')


def public_xml(public_key):
    """.NET 의 RSA.FromXmlString 이 읽는 모양."""
    n = public_key.public_numbers()
    return f'<RSAKeyValue><Modulus>{_b64(n.n)}</Modulus><Exponent>{_b64(n.e)}</Exponent></RSAKeyValue>'


def load_public(xml):
    m = re.fullmatch(r'\s*<RSAKeyValue><Modulus>([^<]+)</Modulus><Exponent>([^<]+)</Exponent></RSAKeyValue>\s*', xml)
    if not m:
        raise ValueError('공개 열쇠 파일 모양이 달라요.')
    n, e = (int.from_bytes(base64.b64decode(x), 'big') for x in m.groups())
    return rsa.RSAPublicNumbers(e, n).public_key()


def manifest(private_key, data, version):
    sha = hashlib.sha256(data).hexdigest()
    signature = private_key.sign(message(version, sha, len(data)), padding.PKCS1v15(), hashes.SHA256())
    return {'version': version, 'size': len(data), 'sha256': sha, 'signature': base64.b64encode(signature).decode('ascii')}


def verify(public_key, data, sig):
    """서명 파일이 이 exe 와 열쇠에 맞으면 True."""
    try:
        if sig['size'] != len(data) or sig['sha256'] != hashlib.sha256(data).hexdigest():
            return False
        public_key.verify(base64.b64decode(sig['signature']), message(sig['version'], sig['sha256'], sig['size']), padding.PKCS1v15(), hashes.SHA256())
        return True
    except (InvalidSignature, KeyError, TypeError, ValueError):
        return False


# ---- 이 PC의 Windows 사용자만 풀 수 있게 잠그기 (DPAPI) ----
class _Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    crypt, kernel = ctypes.windll.crypt32, ctypes.windll.kernel32
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    source = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    call = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
    if not call(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError('이 Windows 사용자로는 서명 열쇠를 다룰 수 없어요.')
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel.LocalFree(ctypes.cast(out.data, ctypes.c_void_p))


def key_path():
    return Path(os.environ['LOCALAPPDATA']) / 'IlbomSigning' / 'update-key.dat'


def load_private():
    path = key_path()
    if not path.is_file():
        raise SystemExit('서명 열쇠가 이 PC에 없어요. 열쇠를 만든 관리자 PC에서 실행하세요. (처음이면 init)')
    return serialization.load_der_private_key(_dpapi(path.read_bytes(), False), None)


def init():
    path = key_path()
    if path.is_file():
        key = load_private()
        print('이미 있는 열쇠를 써요.')
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        der = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_dpapi(der, True))
        print('서명 열쇠를 만들었어요:', path)
    xml = public_xml(key.public_key())
    if PUBLIC.is_file() and PUBLIC.read_text(encoding='utf-8').strip() != xml:
        raise SystemExit('저장소의 공개 열쇠가 이 PC의 열쇠와 달라요. 바꾸면 모든 PC가 다시 설치해야 하니 먼저 확인하세요.')
    PUBLIC.write_text(xml + '\n', encoding='utf-8')
    print('공개 열쇠:', PUBLIC.relative_to(ROOT), '· 지문', hashlib.sha256(xml.encode()).hexdigest()[:16])


def connector_version():
    return re.search(r"CONNECTOR_VERSION='([\d.]+)'", (ROOT / 'server/setup_packages.py').read_text(encoding='utf-8'))[1]


def exe_version(exe):
    """exe 가 스스로 말하는 버전. 서명에 적는 버전과 다르면 서명하지 않는다(같은 버전을 끝없이 다시 받는 일을 막는다)."""
    out = subprocess.run([str(exe), '--version'], capture_output=True, encoding='utf-8', timeout=20).stdout.strip()
    return out if re.fullmatch(r'\d{1,3}\.\d{1,3}\.\d{1,3}', out) else None


def sign(exe):
    exe = Path(exe)
    version, said = connector_version(), exe_version(exe)
    if said != version:
        raise SystemExit(f'이 exe 의 버전({said})이 저장소의 연결 프로그램 버전({version})과 달라요. 다시 빌드하세요.')
    sig = manifest(load_private(), exe.read_bytes(), version)
    public = load_public(PUBLIC.read_text(encoding='utf-8'))
    if not verify(public, exe.read_bytes(), sig):
        raise SystemExit('만든 서명이 저장소의 공개 열쇠로 확인되지 않아요. init 으로 열쇠를 맞추세요.')
    out = exe.with_name(exe.name + '.sig.json')
    out.write_text(json.dumps(sig, indent=1) + '\n', encoding='utf-8')
    print(f'서명했어요: {out.name} · 버전 {version} · {sig["size"]:,}바이트 · sha256 {sig["sha256"][:16]}…')


def check(exe):
    exe = Path(exe)
    sig = json.loads(exe.with_name(exe.name + '.sig.json').read_text(encoding='utf-8'))
    ok = verify(load_public(PUBLIC.read_text(encoding='utf-8')), exe.read_bytes(), sig)
    print('서명이 맞아요.' if ok else '서명이 맞지 않아요.', '버전', sig.get('version'))
    return 0 if ok else 1


if __name__ == '__main__':
    args = sys.argv[1:]
    if args == ['init']:
        init()
    elif len(args) == 2 and args[0] == 'sign':
        sign(args[1])
    elif len(args) == 2 and args[0] == 'check':
        sys.exit(check(args[1]))
    else:
        raise SystemExit(__doc__)
