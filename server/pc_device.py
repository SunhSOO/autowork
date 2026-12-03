"""「지금 앉아 있는 PC의 AI가 답하게」(2.25.0).

대화는 원래 로그인한 계정에 연결된 PC가 답한다. 관리자가 다른 직원 PC에서 로그인하면 그 자리 PC가 아니라
관리자 본인 PC가 답해서, 본인 PC가 꺼져 있으면 「연결 안 됨」이 됐다. 이제 이 브라우저가 놓인 PC를 알 수 있으면
그 PC(연결 프로그램은 다른 계정으로 설치돼 있어도 됨)가 먼저 답하고, 일은 로그인한 계정의 권한으로 한다.

이 브라우저가 어느 PC 위에 있는지는 원격에서 흉내 낼 수 없는 방법으로만 정한다(아무나 남의 PC에 일을 보내지 못하게):
1. 그 PC의 「일봄 대화」 창(연결 프로그램이 자기 연결 키로 연 창)으로 들어왔다 → 그 창에 기기 쿠키를 심는다.
2. 그 창에 보이는 6자리 코드를 이 브라우저에 넣었다 → 이 브라우저에 기기 쿠키를 심는다.
3. 회사 안에서 이 브라우저의 주소(IP)가 연결 프로그램 한 대의 주소와 같다(공유기 주소처럼 여러 PC가 같이 쓰는 주소는 뺌).
"""
import contextvars
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException

COOKIE = 'ilbom_pc'
COOKIE_AGE = 365 * 86400
CODE_SECONDS = 180
REQ = contextvars.ContextVar('pc_device_request', default=None)   # (브라우저 주소, 기기 쿠키, 서명 키, 로그인 쿠키) — app.py 미들웨어가 넣는다
_codes, _lock, _tries = {}, threading.Lock(), defaultdict(deque)


def shared_ips():
    # 회사 안에서 도메인으로 들어오면 공유기 주소(NAT 루프백)로 보인다 → 여러 PC가 같이 쓰므로 PC를 가리키지 않는다.
    return {x.strip() for x in os.environ.get('WEEKNOTE_SHARED_IPS', '192.168.0.1').split(',') if x.strip()}


def sign(key, cid):
    body = f'{int(cid)}.{int(time.time())}'
    return body + '.' + hmac.new(key, ('pc:' + body).encode(), hashlib.sha256).hexdigest()[:32]


def unsign(key, value):
    m = re.fullmatch(r'(\d{1,9})\.(\d{1,12})\.([0-9a-f]{32})', value or '')
    if not m: return None
    good = hmac.new(key, f'pc:{m[1]}.{m[2]}'.encode(), hashlib.sha256).hexdigest()[:32]
    return int(m[1]) if hmac.compare_digest(good, m[3]) else None


def worker_cid(c, conn):
    """연결 프로그램은 Code·Desktop 연결을 한 쌍으로 만든다. 대화를 받는 쪽은 Code 연결."""
    if conn['app'] == 'code': return conn['id']
    row = c.execute("SELECT id FROM connections WHERE user_id=? AND app='code' AND created=? AND revoked=0 ORDER BY id DESC LIMIT 1",
                    (conn['user_id'], conn['created'])).fetchone()
    return row['id'] if row else None


def private(ip):
    # 사무실 망(192.168.x.x·10.x.x.x)만. 이 서버 자신(127.0.0.1)·도커 내부(172.16~31)는 여러 연결이 같은 주소로 보일 수 있어 뺀다.
    try: a = ipaddress.ip_address(ip)
    except ValueError: return False
    return any(a in ipaddress.ip_network(n) for n in ('192.168.0.0/16', '10.0.0.0/8'))


def here(c):
    """이 요청의 브라우저가 놓인 PC의 Code 연결 id와 어떻게 알았는지. 모르면 (None, '')."""
    req = REQ.get()
    if not req: return None, ''
    ip, cookie, key, _ = req
    cid = unsign(key, cookie) if cookie else None
    if cid and c.execute('SELECT 1 FROM connections WHERE id=? AND revoked=0 AND expires>?', (cid, time.time())).fetchone():
        return cid, 'cookie'
    if ip and private(ip) and ip not in shared_ips():
        rows = c.execute('SELECT DISTINCT w.connection_id FROM automation_workers w JOIN connections k ON k.id=w.connection_id '
                         'WHERE w.ip=? AND w.seen>? AND k.revoked=0 AND k.expires>?', (ip, time.time() - 60, time.time())).fetchall()
        if len(rows) == 1: return rows[0][0], 'ip'
    return None, ''


def session_user(c):
    req = REQ.get()
    if not req or not req[3]: return None
    from .security import digest
    row = c.execute('SELECT user_id FROM sessions WHERE token=? AND expires>?', (digest(req[3]), time.time())).fetchone()
    return row[0] if row else None


def device_row(c, user_id):
    """이 브라우저로 로그인한 본인 요청일 때만: 이 PC의 연결(켜져 있으면). 직원 관리처럼 남의 상태를 볼 때는 쓰지 않는다."""
    if user_id is None or session_user(c) != user_id: return None
    cid, _ = here(c)
    if not cid: return None
    return c.execute('SELECT w.* FROM automation_workers w JOIN connections k ON k.id=w.connection_id WHERE w.connection_id=? AND w.seen>? AND k.revoked=0',
                     (cid, time.time() - 30)).fetchone()


def pc_name(notes):
    m = re.search(r'[A-Za-z]:\\\\?Users\\\\?([^\\"]+)', notes or '')
    return m[1] if m else ''


def issue_code(cid):
    code = f'{secrets.randbelow(1000000):06d}'
    with _lock:
        now = time.time()
        for k in [k for k, (_, until) in _codes.items() if until < now]: _codes.pop(k, None)
        _codes[code] = (cid, now + CODE_SECONDS)
    return code


def take_code(user_id, code):
    req = REQ.get(); scope = (req[2][:8] if req and req[2] else b'')   # 서버(서명 키)마다 따로 센다
    q, now = _tries[(scope, user_id)], time.time()
    while q and q[0] < now - 600: q.popleft()
    if len(q) >= 8: raise HTTPException(429, '코드를 너무 많이 틀렸어요. 10분 뒤 다시 해 주세요.')
    q.append(now)
    if not re.fullmatch(r'\d{6}', str(code or '')): return None
    with _lock: got = _codes.pop(str(code), None)
    return got[0] if got and got[1] >= now else None
