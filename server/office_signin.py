"""에이전트 오피스 자동 로그인: 업무자동화에 로그인한 직원은 오피스에 다시 로그인하지 않는다.

오피스(agent-office v0.1.211)는 사람마다 계정(이름·비밀번호)이 있고, 로그인하면 `ao_session_<포트>` 쿠키를 준다.
우리 서버가 직원 대신 오피스의 공개 API로 로그인해 그 쿠키를 브라우저에 넣어 준다.
  - 처음 들어오는 직원: 공용 비밀번호(관리자)로 오피스에 들어가 그 직원 이름의 초대를 만들고(/ws accounts.invite),
    초대로 계정을 만든다(/api/join). 계정 비밀번호는 서버 비밀 키와 직원 번호로 만들어 어디에도 저장하지 않는다.
  - 다음부터: 그 이름·비밀번호로 로그인(/api/login)한다.
쿠키는 포트를 가리지 않으므로, 오피스가 업무자동화와 같은 주소(다른 포트)에 있을 때 브라우저가 그 쿠키를 오피스에 보낸다.

설정
  WEEKNOTE_AGENT_OFFICE_PASSWORD        오피스 공용 비밀번호(관리자 권한). 비어 있으면 자동 로그인을 하지 않고 오피스 로그인 화면으로 보낸다.
  WEEKNOTE_AGENT_OFFICE_INTERNAL_URL    서버에서 오피스로 가는 주소(컨테이너끼리 다를 때). 비우면 WEEKNOTE_AGENT_OFFICE_URL.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import socket
import ssl
import struct
from urllib.parse import urlsplit

import httpx

from .agent_office import office_url

COOKIE = re.compile(r'^(ao_session(?:_\d+)?)=([^;]*)')


class OfficeError(Exception):
    pass


def enabled():
    return bool(office_url() and os.environ.get('WEEKNOTE_AGENT_OFFICE_PASSWORD'))


def _internal():
    url = (os.environ.get('WEEKNOTE_AGENT_OFFICE_INTERNAL_URL') or '').strip().rstrip('/')
    return url if url.startswith(('http://', 'https://')) else office_url()


def _headers():
    # 오피스는 Host 머리글의 포트로 쿠키 이름을 정하고, 같은 출처인지 본다. 브라우저가 보는 주소로 맞춘다.
    public = urlsplit(office_url())
    return {'Host': public.netloc, 'Origin': f'{public.scheme}://{public.netloc}'}


def _post(path, body, timeout=15):
    try:
        r = httpx.post(_internal() + path, json=body, headers=_headers(), timeout=timeout)
    except httpx.HTTPError as e:
        raise OfficeError(f'에이전트 오피스에 연결할 수 없습니다: {e.__class__.__name__}') from None
    cookie = None
    for line in r.headers.get_list('set-cookie'):
        m = COOKIE.match(line)
        if m and m[2]: cookie = (m[1], m[2])
    try: data = r.json()
    except ValueError: data = {}
    return r.status_code, data, cookie


def account_password(key, uid):
    return hmac.new(key, f'agent-office-account:{uid}'.encode(), hashlib.sha256).hexdigest()[:40]


def account_name(user):
    name = re.sub(r'\s+', ' ', re.sub(r'[\x00-\x1f\x7f]', '', str(user.get('name') or user.get('username') or ''))).strip()[:24]
    return name or str(user['username'])[:24]


# ---------------- 오피스 웹소켓 (초대 만들기에만 쓴다) ----------------
def _ws_frame(text):
    data = text.encode(); mask = os.urandom(4); n = len(data)
    head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('>H', n) if n < 65536 else bytes([0x80 | 127]) + struct.pack('>Q', n))
    return head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data))


def _recv_exact(sock, n):
    out = b''
    while len(out) < n:
        chunk = sock.recv(n - len(out))
        if not chunk: raise OfficeError('에이전트 오피스가 연결을 끊었습니다.')
        out += chunk
    return out


def _ws_messages(sock):
    parts = b''
    while True:
        b1, b2 = _recv_exact(sock, 2)
        op, n = b1 & 0x0F, b2 & 0x7F
        if n == 126: n = struct.unpack('>H', _recv_exact(sock, 2))[0]
        elif n == 127: n = struct.unpack('>Q', _recv_exact(sock, 8))[0]
        mask = _recv_exact(sock, 4) if b2 & 0x80 else None
        data = _recv_exact(sock, n)
        if mask: data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        if op == 8: raise OfficeError('에이전트 오피스가 연결을 닫았습니다.')
        if op == 9: sock.sendall(bytes([0x8A, 0x80]) + os.urandom(4)); continue
        if op in (1, 0, 2):
            parts += data
            if b1 & 0x80:
                text, parts = parts, b''
                try: yield json.loads(text)
                except ValueError: pass


def _invite(admin_cookie, name, role):
    """공용 비밀번호 세션(오피스 관리자)으로 /ws 에 들어가 그 이름의 초대를 만든다."""
    url = urlsplit(_internal()); host = _headers()['Host']
    port = url.port or (443 if url.scheme == 'https' else 80)
    sock = socket.create_connection((url.hostname, port), timeout=15)
    try:
        if url.scheme == 'https': sock = ssl.create_default_context().wrap_socket(sock, server_hostname=url.hostname)
        key = base64.b64encode(os.urandom(16)).decode()
        sock.sendall((f'GET /ws?name=gailab-server HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                      f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nOrigin: {_headers()["Origin"]}\r\n'
                      f'Cookie: {admin_cookie[0]}={admin_cookie[1]}\r\n\r\n').encode())
        head = b''
        while b'\r\n\r\n' not in head:
            chunk = sock.recv(4096)
            if not chunk: raise OfficeError('에이전트 오피스가 관리자 연결을 받지 않았습니다.')
            head += chunk
        if b' 101 ' not in head.split(b'\r\n', 1)[0]: raise OfficeError('에이전트 오피스가 관리자 연결을 받지 않았습니다. 공용 비밀번호를 확인하세요.')
        messages = _ws_messages(sock); sent = False
        for msg in messages:
            if msg.get('t') == 'welcome' and not sent:
                sock.sendall(_ws_frame(json.dumps({'t': 'accounts.invite', 'role': role, 'name': name}))); sent = True
            elif msg.get('t') == 'accounts.invited':
                if msg.get('error'): raise OfficeError('에이전트 오피스 계정을 만들지 못했습니다: ' + str(msg['error']))
                return msg['invite']['token']
            elif sent and 'Only admins' in json.dumps(msg):
                raise OfficeError('에이전트 오피스 공용 비밀번호에 관리자 권한이 없습니다.')
    except (OSError, ValueError) as e:
        raise OfficeError(f'에이전트 오피스에 연결할 수 없습니다: {e.__class__.__name__}') from None
    finally:
        try: sock.close()
        except OSError: pass


def sign_in(user, key):
    """그 직원의 오피스 세션 쿠키 (이름, 값). 계정이 없으면 만든다."""
    if not enabled(): raise OfficeError('자동 로그인이 설정되지 않았습니다.')
    name, password = account_name(user), account_password(key, user['id'])
    status, data, cookie = _post('/api/login', {'name': name, 'password': password})
    if status == 200 and cookie: return cookie
    if status == 429: raise OfficeError('에이전트 오피스 로그인 시도가 많습니다. 몇 분 뒤 다시 눌러 주세요.')
    status, data, admin = _post('/api/login', {'password': os.environ['WEEKNOTE_AGENT_OFFICE_PASSWORD']})
    if status != 200 or not admin: raise OfficeError('에이전트 오피스 공용 비밀번호가 맞지 않습니다. 관리자에게 알려 주세요.')
    token = _invite(admin, name, 'admin' if user.get('role') == 'admin' else 'member')
    status, data, cookie = _post('/api/join', {'token': token, 'name': name, 'password': password})
    if status != 200 or not cookie:
        raise OfficeError('에이전트 오피스 계정을 만들지 못했습니다: ' + str(data.get('error') or status))
    return cookie
