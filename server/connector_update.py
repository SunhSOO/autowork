"""연결 프로그램 자동 업데이트 (docs/v3-design.md 3장, 연결 프로그램 2.13.0부터).

PC 연결(--worker)이 5초마다 묻는 확인 요청의 답에 「새 버전이 있어요」를 실어 보내고, 그 PC가 서명된 기본 exe를 받아
스스로 바꿔 끼운다. 서버가 하는 일은 안내할지 말지 정하기, 파일 내려주기, 결과 적기뿐이다.

- 서명: 관리자 PC의 비밀 열쇠로 만든 GailabSetup.exe.sig.json(scripts/connector_sign.py). 서버에는 공개 열쇠만 있다.
  서명 파일이 없거나 exe·버전과 맞지 않으면 아무에게도 안내하지 않는다(지금처럼 다시 설치 안내만 뜬다).
- 단계: 멈춤(off) → 내 PC만(mine, 관리자 계정의 PC) → 모두(all). 새 버전이 올라오면 다시 「내 PC만」에서 시작한다.
- 같은 PC에서 같은 버전이 2번 실패하면 더 안내하지 않는다. 한 번 성공한 버전도 다시 안내하지 않는다.
"""
import base64
import hashlib
import json
import time
from pathlib import Path

from fastapi import Depends, HTTPException, Request, Response

from . import setup_packages
from .automation_tools import tool
from .db import connection
from .security import authenticate, digest
from .setup_packages import connector_outdated, version_tuple

DIR = Path(__file__).resolve().parents[1] / 'connectors/windows'
HEAD = 'ilbom-connector-update'
FIRST = (2, 13, 0)        # 스스로 바꿀 줄 아는 첫 버전. 그보다 낮으면 다시 설치해야 한다
MAX_FAILS = 2
STAGES = {'off': '멈춤', 'mine': '내 PC만', 'all': '모두'}
WINDOWS = 'Windows 통합 연결%'
RECENT = 3 * 86400       # PC 연결이 이 안에 온 적이 있어야 「저절로 바뀔 PC」로 본다

TABLES = '''
CREATE TABLE IF NOT EXISTS connector_update(id INTEGER PRIMARY KEY, connection_id INTEGER NOT NULL, version TEXT NOT NULL, ok INTEGER NOT NULL, reason TEXT, from_version TEXT, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS connector_update_setting(key TEXT PRIMARY KEY, value TEXT NOT NULL);
'''


def ensure(c):
    c.executescript(TABLES)


# ---------------- 내려줄 파일 ----------------
_cache = {}


def _verify(xml, sig):
    """공개 열쇠로 서명 확인(scripts/connector_sign.py 와 같은 글 모양)."""
    import re
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    m = re.fullmatch(r'\s*<RSAKeyValue><Modulus>([^<]+)</Modulus><Exponent>([^<]+)</Exponent></RSAKeyValue>\s*', xml)
    if not m:
        return False
    n, e = (int.from_bytes(base64.b64decode(x), 'big') for x in m.groups())
    text = f"{HEAD}\n{sig['version']}\n{sig['sha256']}\n{sig['size']}".encode('utf-8')
    try:
        rsa.RSAPublicNumbers(e, n).public_key().verify(base64.b64decode(sig['signature']), text, padding.PKCS1v15(), hashes.SHA256())
        return True
    except (InvalidSignature, ValueError):
        return False


def package():
    """내려줄 수 있으면 {'version','size','sha256','signature','path'}, 아니면 {'problem': 까닭}."""
    exe, sig_file, key_file = DIR / 'GailabSetup.exe', DIR / 'GailabSetup.exe.sig.json', DIR / 'update-key.xml'
    latest = setup_packages.CONNECTOR_VERSION
    try:
        stamp = (str(DIR), exe.stat().st_mtime_ns, exe.stat().st_size, sig_file.stat().st_mtime_ns, key_file.stat().st_mtime_ns, latest)
    except OSError:
        return {'problem': '서명 파일이 서버에 없어요. 배포할 때 서명 단계를 거치면 생겨요.'}
    if _cache.get('stamp') == stamp:
        return _cache['value']
    try:
        sig = json.loads(sig_file.read_text(encoding='utf-8'))
        data = exe.read_bytes()
        if not all(isinstance(sig.get(k), t) for k, t in (('version', str), ('sha256', str), ('signature', str), ('size', int))):
            value = {'problem': '서명 파일 모양이 달라요.'}
        elif sig['size'] != len(data) or sig['sha256'] != hashlib.sha256(data).hexdigest():
            value = {'problem': '서명 파일이 서버의 연결 프로그램 파일과 달라요. 다시 서명해 올려야 해요.'}
        elif sig['version'] != latest:
            value = {'problem': f"서명한 버전({sig['version']})이 지금 버전({latest})과 달라요."}
        elif not _verify(key_file.read_text(encoding='utf-8'), sig):
            value = {'problem': '서명이 공개 열쇠와 맞지 않아요.'}
        else:
            value = {**{k: sig[k] for k in ('version', 'size', 'sha256', 'signature')}, 'path': exe}
    except (OSError, ValueError):
        value = {'problem': '서명 파일을 읽지 못했어요.'}
    _cache.update(stamp=stamp, value=value)
    return value


# ---------------- 설정 ----------------
def _get(c, key, default=None):
    row = c.execute('SELECT value FROM connector_update_setting WHERE key=?', (key,)).fetchone()
    return json.loads(row['value']) if row else default


def _put(c, key, value):
    c.execute('INSERT INTO connector_update_setting(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, json.dumps(value, ensure_ascii=False)))


def stage(c):
    """지금 단계. 관리자가 고른 뒤에 새 버전이 올라왔으면 「내 PC만」으로 돌아간다(멈춤은 그대로 멈춤)."""
    saved = _get(c, 'stage') or {}
    value = saved.get('stage') if saved.get('stage') in STAGES else 'mine'
    if value == 'all' and saved.get('version') != setup_packages.CONNECTOR_VERSION:
        value = 'mine'
    return value


def set_stage(c, value):
    if value not in STAGES:
        raise HTTPException(422, '단계를 확인해 주세요.')
    _put(c, 'stage', {'stage': value, 'version': setup_packages.CONNECTOR_VERSION})


# ---------------- 이 PC에 안내할지 ----------------
def record(c, user_id, cid, version):
    """확인 요청에 실려 온 PC 연결의 버전. Claude가 띄운 예전 연결이 같은 키로 요청해도 흔들리지 않게 따로 적는다."""
    version = version if version and version_tuple(version) else None
    c.execute('UPDATE automation_workers SET version=? WHERE user_id=? AND connection_id=?', (version, user_id, cid))
    return version


def _history(c, cid, version):
    rows = c.execute('SELECT ok,COUNT(*) n FROM connector_update WHERE connection_id=? AND version=? GROUP BY ok', (cid, version)).fetchall()
    count = {r['ok']: r['n'] for r in rows}
    return count.get(1, 0), count.get(0, 0)


def state(c, owner_role, conn, version):
    """이 PC 연결의 상태: current(최신) · updating(곧 저절로) · waiting(단계 때문에 아직) · off(본인이 끔) · manual(다시 설치해야)."""
    if not connector_outdated(version):
        return 'current'
    v = version_tuple(version)
    pkg = package()
    if not v or v < FIRST or 'problem' in pkg:
        return 'manual'
    done, failed = _history(c, conn['id'], pkg['version'])
    if done or failed >= MAX_FAILS:
        return 'manual'
    if not conn['auto_update']:
        return 'off'
    now = stage(c)
    return 'updating' if now == 'all' or (now == 'mine' and owner_role == 'admin') else 'waiting'


def offer(c, user, cid, version):
    """확인 요청의 답에 넣을 update. 안내하지 않으면 None."""
    conn = c.execute('SELECT id,auto_update FROM connections WHERE id=?', (cid,)).fetchone()
    if not conn or state(c, user['role'], conn, version) != 'updating':
        return None
    pkg = package()
    return {k: pkg[k] for k in ('version', 'size', 'sha256', 'signature')}


# ---------------- 같은 설치로 만든 연결 ----------------
def install_worker(c, conn):
    """이 연결과 같은 설치(Desktop·Code 한 쌍)의 PC 연결: {id, auto_update, version}. 요 며칠 온 적이 없으면 None."""
    ids = [conn['id']]
    if conn['install']:
        ids = [r['id'] for r in c.execute('SELECT id FROM connections WHERE install=? AND user_id=?', (conn['install'], conn['user_id']))] or ids
    elif (conn['label'] or '').startswith(WINDOWS[:-1]):
        # 2.41 전에 만든 연결: Desktop·Code 키는 연달아 만들어졌다(Code id = Desktop id + 1)
        pair = c.execute('SELECT id FROM connections WHERE id=? AND user_id=? AND label LIKE ?',
                         (conn['id'] + (1 if conn['app'] == 'desktop' else -1), conn['user_id'], WINDOWS)).fetchone()
        if pair:
            ids.append(pair['id'])
    marks = ','.join('?' * len(ids))
    return c.execute(f'SELECT k.id,k.auto_update,w.version FROM automation_workers w JOIN connections k ON k.id=w.connection_id '
                     f'WHERE w.connection_id IN ({marks}) AND w.version IS NOT NULL AND w.seen>? ORDER BY w.seen DESC LIMIT 1', ids + [time.time() - RECENT]).fetchone()


def need(c, conn, version):
    """예전 버전으로 요청한 연결에 무엇을 안내할지: ok · restart(Claude만 다시 열면 됨) · auto(저절로 바뀔 PC: 곧이거나 차례를 기다림) · reinstall.
    그 설치의 PC 연결이 요 며칠 돌고 있을 때만 저절로 바뀐다고 본다(연결 프로그램이 죽어 있는 PC는 다시 설치해야 한다)."""
    if not connector_outdated(version):
        return 'ok'
    pc = install_worker(c, conn)
    if not pc:
        return 'reinstall'
    if not connector_outdated(pc['version']):
        return 'restart'
    role = c.execute('SELECT role FROM users WHERE id=?', (conn['user_id'],)).fetchone()['role']
    return 'auto' if state(c, role, pc, pc['version']) in ('updating', 'waiting') else 'reinstall'   # 차례를 기다리는 PC에 다시 설치하라고 하지 않는다


def notice(c, request, site):
    """예전 연결 프로그램으로 온 대화 요청의 결과에 붙이는 안내(Claude가 사용자에게 전한다)."""
    version = request.headers.get('x-gailab-connector')
    if not connector_outdated(version):
        return {}
    conn = c.execute('SELECT * FROM connections WHERE token=?', (digest(request.headers.get('authorization', '')[7:]),)).fetchone()
    what = need(c, conn, version) if conn else 'reinstall'
    latest = setup_packages.CONNECTOR_VERSION
    if what == 'auto':
        return {}
    if what == 'restart':
        return {'connector_update': f'이 PC의 연결 프로그램은 이미 새 버전({latest})으로 바뀌었습니다. 지금 대화는 예전 버전으로 열려 있어 일부 기능이 보이지 않을 수 있습니다. '
                                    '사용자에게 Claude를 한 번 닫았다 열면 적용된다고 알려 주세요. 다시 설치할 필요는 없습니다.'}
    return {'connector_update': f'이 PC의 연결 프로그램이 예전 버전입니다(최신 {latest}). 대화창 일정 달력·파일 첨부 칸·PC에 저장이 보이지 않습니다. '
            f'사용자에게 먼저 알리고, 회사 사이트({site}/automation/)에 로그인하면 뜨는 안내에서 「새 연결 프로그램 받기」를 눌러 실행하라고 안내하세요. 다시 설치하면 Claude를 다시 열어야 적용됩니다.'}


# ---------------- 목록 ----------------
def _when(at):
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(at)) if at else None


def pcs(c, user_id=None):
    """Windows 연결 프로그램을 설치한 PC마다 한 줄(관리자 화면·내 정보·대화 도구가 같이 쓴다)."""
    where, args = ('AND k.user_id=?', [user_id]) if user_id else ('', [])
    rows = c.execute(f"""SELECT k.id,k.user_id,k.label,k.install,k.app,k.auto_update,k.client_version,k.last_seen,u.name,u.username,u.role,
                                w.version worker_version,w.seen FROM connections k JOIN users u ON u.id=k.user_id
                         LEFT JOIN automation_workers w ON w.connection_id=k.id
                         WHERE k.revoked=0 AND k.expires>? AND k.app='code' AND k.label LIKE ? AND k.last_seen IS NOT NULL {where}
                         ORDER BY u.name,k.id DESC""", [time.time(), WINDOWS] + args).fetchall()
    out = []
    for r in rows:
        version = r['worker_version'] or r['client_version']
        last = c.execute('SELECT version,ok,reason,at FROM connector_update WHERE connection_id=? ORDER BY id DESC LIMIT 1', (r['id'],)).fetchone()
        out.append({'id': r['id'], 'user_id': r['user_id'], 'name': r['name'], 'username': r['username'], 'version': version,
                    'online': bool(r['seen'] and r['seen'] > time.time() - 60), 'last_seen': r['last_seen'],
                    'auto_update': bool(r['auto_update']), 'state': state(c, r['role'], r, version),
                    'last': {'version': last['version'], 'ok': bool(last['ok']), 'reason': last['reason'] or '', 'at': _when(last['at'])} if last else None})
    return out


STATE_KO = {'current': '최신', 'updating': '곧 저절로 바뀜', 'waiting': '차례를 기다림', 'off': '본인이 자동 업데이트를 끔', 'manual': '다시 설치해야 함'}


def overview(c):
    pkg = package()
    return {'latest': setup_packages.CONNECTOR_VERSION, 'stage': stage(c), 'stages': STAGES,
            'ready': 'problem' not in pkg, 'problem': pkg.get('problem', ''), 'pcs': pcs(c)}


# ---------------- 경로 ----------------
def mount_connector_update(app, db_path):
    with connection(db_path) as c:
        ensure(c)

    def db():
        with connection(db_path) as c:
            yield c

    def user(request: Request, c=Depends(db)):
        return authenticate(c, request)

    def bearer(c, request):
        raw = request.headers.get('authorization', '')
        if not raw.startswith('Bearer '):
            raise HTTPException(401, '본인 연결 인증이 필요해요.')
        u = authenticate(c, request)
        conn = c.execute("SELECT * FROM connections WHERE token=? AND app='code' AND revoked=0 AND expires>?", (digest(raw[7:]), time.time())).fetchone()
        if not conn:
            raise HTTPException(401, 'PC 연결 키가 필요해요.')
        return u, conn

    # 서명된 기본 exe. 개인 정보(연결 키)는 들어 있지 않다. PC 연결 키가 있어야 받는다.
    @app.get('/api/connector/update/file')
    def update_file(request: Request, c=Depends(db)):
        bearer(c, request)
        pkg = package()
        if 'problem' in pkg:
            raise HTTPException(404, '받을 새 버전이 없어요.')
        data = pkg['path'].read_bytes()
        if len(data) != pkg['size']:
            raise HTTPException(404, '받을 새 버전이 없어요.')
        return Response(data, media_type='application/octet-stream', headers={'Cache-Control': 'no-store'})

    @app.post('/api/connector/update/result')
    def update_result(body: dict, request: Request, c=Depends(db)):
        u, conn = bearer(c, request)
        version = str(body.get('version') or '')
        if not version_tuple(version) or len(version) > 11:
            raise HTTPException(422, '버전을 확인해 주세요.')
        ok = body.get('ok') is True
        c.execute('INSERT INTO connector_update(connection_id,version,ok,reason,from_version,at) VALUES(?,?,?,?,?,?)',
                  (conn['id'], version, int(ok), str(body.get('reason') or '')[:300], str(body.get('from') or '')[:11], time.time()))
        c.execute('DELETE FROM connector_update WHERE connection_id=? AND id NOT IN (SELECT id FROM connector_update WHERE connection_id=? ORDER BY id DESC LIMIT 30)', (conn['id'], conn['id']))
        return {'ok': True}

    # 내 정보: 내 PC마다 자동 업데이트를 끄고 켠다.
    @app.get('/api/connector/update/mine')
    def mine(u=Depends(user), c=Depends(db)):
        return {'latest': setup_packages.CONNECTOR_VERSION, 'pcs': pcs(c, u['id'])}

    @app.put('/api/connector/update/mine')
    def set_mine(body: dict, u=Depends(user), c=Depends(db)):
        done = c.execute("UPDATE connections SET auto_update=? WHERE id=? AND user_id=? AND app='code' AND revoked=0",
                         (1 if body.get('enabled') else 0, body.get('id'), u['id'])).rowcount
        if not done:
            raise HTTPException(404, '본인 PC 연결을 찾을 수 없어요.')
        return {'latest': setup_packages.CONNECTOR_VERSION, 'pcs': pcs(c, u['id'])}

    @app.get('/api/admin/connector-update')
    def admin_view(u=Depends(user), c=Depends(db)):
        if u['role'] != 'admin':
            raise HTTPException(403, '관리자만 볼 수 있어요.')
        return overview(c)

    @app.put('/api/admin/connector-update')
    def admin_stage(body: dict, u=Depends(user), c=Depends(db)):
        if u['role'] != 'admin':
            raise HTTPException(403, '관리자만 바꿀 수 있어요.')
        set_stage(c, body.get('stage'))
        from .agents import audit
        audit(c, u, 'connector_update_stage', str(body.get('stage')))
        return overview(c)


# ---------------- 대화 도구 ----------------
@tool('work_connector_status', '직원 PC의 연결 프로그램 버전과 자동 업데이트 상태를 봅니다(PC별 버전·켜져 있는지·마지막 업데이트 결과, 지금 단계: 멈춤·내 PC만·모두). '
      '「누가 아직 예전 버전이야」「자동 업데이트 잘 됐어」 같은 물음에 씁니다. 단계를 바꾸는 것은 관리자가 「직원 관리」 화면에서 직접 합니다.', admin=True)
def connector_status(ctx, a):
    path = ctx.services.get('db_path')
    if not path:
        raise HTTPException(503, '연결 프로그램 상태를 읽을 수 없어요.')
    with connection(path) as c:
        data = overview(c)
    rows = [{'직원': p['name'], '버전': p['version'] or '알 수 없음', '켜짐': p['online'], '상태': STATE_KO[p['state']],
             **({'마지막 업데이트': f"{p['last']['version']} {'성공' if p['last']['ok'] else '실패: ' + p['last']['reason']} ({p['last']['at']})"} if p['last'] else {})}
            for p in data['pcs']]
    out = {'latest': data['latest'], 'stage': STAGES[data['stage']], 'pcs': rows,
           'summary': f"PC {len(rows)}대 중 최신 {sum(p['state'] == 'current' for p in data['pcs'])}대, 다시 설치해야 하는 PC {sum(p['state'] == 'manual' for p in data['pcs'])}대"}
    if not data['ready']:
        out['note'] = '지금은 자동 업데이트를 내보낼 수 없어요: ' + data['problem']
    return out
