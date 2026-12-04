"""직원 개인 메일함(하이웍스 POP3) 연결: 사람마다 자기 메일을 서버가 가져와 대표 에이전트가 정리한다.

- 직원이 「내 메일 연결」 창에서 메일 주소·비밀번호를 넣으면 먼저 접속해 보고, 성공할 때만 저장한다.
- 비밀번호는 DB에 암호화해 둔다(키는 서버 DB app_secrets 에 한 번 만든다). 화면·대화로는 다시 내보내지 않는다.
- background(server/automation.py)가 15초마다 box_tick → 10분이 지난 메일함만 새 메일을 mail_inbox/people/<user_id>/ 에 받는다.
  서버의 메일은 지우지 않는다(DELE 안 함). 연속 3번 실패하면 멈추고, 다시 저장하면 풀린다(틀린 비밀번호로 계정이 잠기지 않게).
- 받은 메일은 mail_triage.triage_tick 이 정리한다. 같은 메일(Message-ID)이 여러 메일함에 오면 한 건으로 묶는다.
"""
import copy
import time

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request

from .db import connection
from .security import authenticate

TABLE = ('CREATE TABLE IF NOT EXISTS mail_box(user_id INTEGER PRIMARY KEY, address TEXT NOT NULL, host TEXT, port INTEGER, secret TEXT NOT NULL, '
         'days INTEGER DEFAULT 7, active INTEGER DEFAULT 1, status TEXT DEFAULT \'\', message TEXT DEFAULT \'\', last REAL DEFAULT 0, '
         'fetched INTEGER DEFAULT 0, fails INTEGER DEFAULT 0, updated REAL DEFAULT 0)')
INTERVAL = 600      # 메일함마다 10분에 한 번
MAX_FAILS = 3


def _key(c):
    c.execute("INSERT OR IGNORE INTO app_secrets(name,value) VALUES('mail_box_key',?)", (Fernet.generate_key().decode(),))
    return Fernet(c.execute("SELECT value FROM app_secrets WHERE name='mail_box_key'").fetchone()[0].encode())


def _table(c):
    c.execute(TABLE)


def save_dir(cfg, user_id):
    return f"{(cfg.get('mail') or {}).get('save_dir', 'mail_inbox')}/people/{int(user_id)}"


def _trial(cfg, address, host, port, days, user_id):
    from gailab_automation.domain import core
    t = copy.deepcopy(cfg)
    t['mail'] = {**(cfg.get('mail') or {}), 'user': address, 'pop_host': host or core.POP_HOST, 'pop_port': int(port or core.POP_PORT),
                 'days': int(days or 7), 'save_dir': save_dir(cfg, user_id)}
    return t


def view(c, user_id):
    _table(c)
    r = c.execute('SELECT * FROM mail_box WHERE user_id=?', (user_id,)).fetchone()
    if not r:
        return {'connected': False}
    return {'connected': True, 'address': r['address'], 'days': r['days'], 'active': bool(r['active']), 'status': r['status'] or '',
            'message': r['message'] or '', 'last': r['last'] or 0, 'fetched': r['fetched'] or 0, 'paused': (r['fails'] or 0) >= MAX_FAILS}


def box_owners(c):
    """{user_id: address} 연결된 개인 메일함."""
    _table(c)
    return {r['user_id']: r['address'] for r in c.execute('SELECT user_id,address FROM mail_box')}


def box_tick(runtime, db_path, now=None, fetch=None):
    """때가 된 개인 메일함에서 새 메일을 받는다. 네트워크는 DB 연결 밖에서. 받은 통 수를 돌려준다."""
    now = now or time.time()
    with connection(db_path) as c:
        _table(c)
        rows = [dict(r) for r in c.execute('SELECT * FROM mail_box WHERE active=1 AND fails<? AND last<?', (MAX_FAILS, now - INTERVAL))]
        if not rows:
            return 0
        f = _key(c)
    w = runtime.activate()
    cfg = w.core.load_config(runtime.root / 'config/config.yaml')
    if w.core.vault_readonly(cfg):
        return 0
    total = 0
    for r in rows:
        try:
            pw = f.decrypt(r['secret'].encode()).decode()
        except InvalidToken:
            with connection(db_path) as c:
                c.execute("UPDATE mail_box SET status='error', message=?, fails=?, last=? WHERE user_id=?",
                          ('저장된 비밀번호를 읽을 수 없어요. 다시 연결해 주세요.', MAX_FAILS, now, r['user_id']))
            continue
        try:
            got = (fetch or w.core.fetch_mail)(_trial(cfg, r['address'], r['host'], r['port'], r['days'], r['user_id']), password=pw)
            total += len(got)
            with connection(db_path) as c:
                c.execute("UPDATE mail_box SET status='done', message=?, fails=0, last=?, fetched=fetched+? WHERE user_id=?",
                          (f'새 메일 {len(got)}통' if got else '새 메일이 없어요.', now, len(got), r['user_id']))
        except BaseException as e:   # noqa: BLE001 — 한 사람의 실패가 다른 사람 메일함을 막지 않게
            fails = (r['fails'] or 0) + 1
            msg = str(e) if isinstance(e, SystemExit) else f'{type(e).__name__}: {e}'
            if fails >= MAX_FAILS:
                msg += f' — 연속 {MAX_FAILS}번 실패해서 멈췄어요. 「내 메일 연결」에서 다시 저장하세요.'
            with connection(db_path) as c:
                c.execute("UPDATE mail_box SET status='error', message=?, fails=?, last=? WHERE user_id=?", (msg[:400], fails, now, r['user_id']))
    return total


def mount_mail_boxes(app, db_path, runtime, connect=None):
    def me(request: Request):
        with connection(db_path) as c:
            return authenticate(c, request)

    @app.get('/api/mail-box')
    def mine(request: Request):
        u = me(request)
        with connection(db_path) as c:
            return view(c, u['id'])

    @app.get('/api/mail-box/people')
    def people(request: Request):
        """관리자: 직원마다 내 메일 연결을 했는지(주소·상태만, 비밀번호는 없다)."""
        u = me(request)
        if u.get('role') != 'admin':
            raise HTTPException(403, '관리자만 볼 수 있어요.')
        with connection(db_path) as c:
            out = []
            for x in c.execute('SELECT id,name,role FROM users WHERE active=1 ORDER BY name'):
                v = view(c, x['id'])
                out.append({'id': x['id'], 'name': x['name'], 'admin': x['role'] == 'admin', 'connected': v['connected'], 'address': v.get('address', ''),
                            'paused': v.get('paused', False), 'error': v.get('status') == 'error', 'last': v.get('last', 0)})
        return {'people': out}

    @app.post('/api/mail-box')
    def save(body: dict, request: Request):
        """내 메일 연결: 접속해 보고(받은편지함 메일 수만 센다) 성공하면 저장. 비밀번호를 비우면 저장된 것을 그대로 쓴다."""
        u = me(request)
        address = str(body.get('address') or '').strip()
        pw = str(body.get('password') or '')
        try: days = max(1, min(30, int(body.get('days') or 7)))
        except (TypeError, ValueError): days = 7
        if '@' not in address:
            raise HTTPException(400, '메일 주소 전체를 넣어 주세요(예: name@gailab.co.kr).')
        with connection(db_path) as c:
            _table(c); f = _key(c)
            old = c.execute('SELECT * FROM mail_box WHERE user_id=?', (u['id'],)).fetchone()
            if not pw and old and old['address'] == address:
                pw = f.decrypt(old['secret'].encode()).decode()
        if not pw:
            raise HTTPException(400, '메일 비밀번호를 넣어 주세요.')
        w = runtime.activate()
        cfg = w.core.load_config(runtime.root / 'config/config.yaml')
        host = str(body.get('host') or '').strip() or w.core.POP_HOST
        trial = _trial(cfg, address, host, body.get('port') or w.core.POP_PORT, days, u['id'])
        try:
            box = (connect or w.core.mail_connect)(trial, pw)
            try: n = box.stat()[0]
            finally: w.core._pop_close(box)
        except SystemExit as e:
            raise HTTPException(400, str(e))
        with connection(db_path) as c:
            _table(c)
            c.execute('INSERT INTO mail_box(user_id,address,host,port,secret,days,active,status,message,last,fails,updated) VALUES(?,?,?,?,?,?,1,?,?,0,0,?) '
                      'ON CONFLICT(user_id) DO UPDATE SET address=excluded.address, host=excluded.host, port=excluded.port, secret=excluded.secret, '
                      'days=excluded.days, active=1, status=excluded.status, message=excluded.message, last=0, fails=0, updated=excluded.updated',
                      (u['id'], address, host, int(trial['mail']['pop_port']), _key(c).encrypt(pw.encode()).decode(), days, 'ready',
                       f'연결됐어요. 받은편지함 {n}통 중 최근 {days}일 메일을 가져와요.', time.time()))
        return {'message': f'내 메일을 연결했어요. 곧 최근 {days}일 메일을 가져와 대표 에이전트가 정리해요(서버의 메일은 지우지 않아요).'}

    @app.delete('/api/mail-box')
    def remove(request: Request):
        """연결 끊기: 저장된 주소·비밀번호를 지운다. 이미 가져와 정리한 메일 기록은 남는다."""
        u = me(request)
        with connection(db_path) as c:
            _table(c)
            c.execute('DELETE FROM mail_box WHERE user_id=?', (u['id'],))
        return {'message': '내 메일 연결을 끊었어요. 저장된 비밀번호도 지웠어요.'}
