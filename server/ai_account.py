"""사람마다 다른 AI 계정 상태: 요금제·로그인 만료·남은 사용량·다시 로그인 (연결 프로그램 2.10.0).

- 연결 프로그램이 poll 때 account={claude:{plan,expires,ready}, codex:{...}} 를 보낸다 → save_account
- 일을 처리하며 사용량 이벤트 {t:'usage', engine, v} 를 보낸다(Claude rate_limit_info, Codex rate_limits) → save_usage
- 로그인이 풀려 실패하면 {t:'login', engine} → mark_login. 대화창에 「다시 로그인」 단추가 뜬다.
- 단추를 누르면 request_login → 다음 poll 답에 login=engine → 그 PC에 로그인 창이 열린다. 로그인되면(ready) 표시가 풀린다.
- 2.11.0: Claude 「로그인 1년 유지」(claude setup-token). request_login(kind='keep') → poll 답 login='claude-keep'. 연결 프로그램이 알려 주는 keep=True 면 1년 로그인을 쓰는 중.
  토큰은 그 PC에만 암호화해 두고 서버로 오지 않는다(connectors/windows/Worker.cs KeepLogin).
"""
import json
import time

TABLE = ('CREATE TABLE IF NOT EXISTS ai_account(user_id INTEGER NOT NULL, engine TEXT NOT NULL, plan TEXT DEFAULT \'\', expires TEXT DEFAULT \'\', '
         'ready INTEGER DEFAULT 0, usage TEXT DEFAULT \'\', usage_at REAL DEFAULT 0, login_needed INTEGER DEFAULT 0, login_request REAL DEFAULT 0, '
         'updated REAL DEFAULT 0, PRIMARY KEY(user_id, engine))')
ENGINES = ('claude', 'codex', 'gemini')
KEEP_CONNECTOR = '2.11.0'   # 1년 로그인을 여는 연결 프로그램


def _table(c):
    c.execute(TABLE)
    have = {r[1] for r in c.execute('PRAGMA table_info(ai_account)')}
    for name, kind in (('keep', 'INTEGER DEFAULT 0'), ('login_kind', "TEXT DEFAULT ''")):
        if name not in have: c.execute(f'ALTER TABLE ai_account ADD COLUMN {name} {kind}')


def _row(c, user_id, engine):
    _table(c)
    c.execute('INSERT OR IGNORE INTO ai_account(user_id,engine,updated) VALUES(?,?,?)', (user_id, engine, time.time()))


def save_account(c, user_id, account):
    if not isinstance(account, dict): return
    for k, v in account.items():
        if k not in ENGINES or not isinstance(v, dict): continue
        _row(c, user_id, k)
        ready = 1 if v.get('ready') is True else 0
        # 로그인되어 있으면 「다시 로그인」 표시를 푼다
        c.execute('UPDATE ai_account SET plan=?, expires=?, ready=?, keep=?, updated=?, login_needed=CASE WHEN ?=1 THEN 0 ELSE login_needed END WHERE user_id=? AND engine=?',
                  (str(v.get('plan') or '')[:40], str(v.get('expires') or '')[:40], ready, 1 if v.get('keep') is True else 0, time.time(), ready, user_id, k))


def save_usage(c, user_id, engine, value):
    if engine not in ENGINES or not isinstance(value, dict): return
    _row(c, user_id, engine)
    c.execute('UPDATE ai_account SET usage=?, usage_at=? WHERE user_id=? AND engine=?', (json.dumps(value, ensure_ascii=False)[:4000], time.time(), user_id, engine))


def mark_login(c, user_id, engine):
    if engine not in ENGINES: return
    _row(c, user_id, engine)
    c.execute('UPDATE ai_account SET login_needed=1 WHERE user_id=? AND engine=?', (user_id, engine))


def request_login(c, user_id, engine, kind=''):
    _row(c, user_id, engine)
    c.execute('UPDATE ai_account SET login_request=?, login_kind=? WHERE user_id=? AND engine=?', (time.time(), 'keep' if kind == 'keep' else '', user_id, engine))


def take_login(c, user_id):
    """연결 프로그램에 넘길 「다시 로그인」 요청 하나(10분 안의 것). 넘기면 지운다."""
    _table(c)
    r = c.execute('SELECT engine, login_kind FROM ai_account WHERE user_id=? AND login_request>? ORDER BY login_request LIMIT 1', (user_id, time.time() - 600)).fetchone()
    if not r: return None
    c.execute("UPDATE ai_account SET login_request=0, login_kind='' WHERE user_id=? AND engine=?", (user_id, r['engine']))
    return r['engine'] + ('-keep' if r['login_kind'] == 'keep' else '')


def _windows(engine, u):
    """사용량 → [{name, used(0~100), resets_at}] (Claude: 5시간·7일, Codex: primary·secondary)."""
    out = []
    if engine == 'claude':
        for key, name in (('five_hour', '5시간'), ('seven_day', '7일'), ('seven_day_opus', '7일 Opus')):
            w = (u.get('unifiedWindows') or {}).get(key)
            if isinstance(w, dict) and w.get('utilization') is not None:
                out.append({'name': name, 'used': round(float(w['utilization']) * 100), 'resets_at': w.get('resetsAt'), 'status': w.get('status')})
    elif engine == 'codex':
        for key in ('primary', 'secondary'):
            w = u.get(key)
            if isinstance(w, dict) and w.get('used_percent') is not None:
                mins = int(w.get('window_minutes') or 0)
                name = '5시간' if mins == 300 else '7일' if mins == 10080 else (f'{mins // 60}시간' if mins else key)
                out.append({'name': name, 'used': round(float(w['used_percent'])), 'resets_at': w.get('resets_at')})
    return out


def view(c, user_id):
    """{engine: {plan, expires, login_needed, usage:[...], usage_at}}"""
    _table(c)
    out = {}
    for r in c.execute('SELECT * FROM ai_account WHERE user_id=?', (user_id,)):
        try: u = json.loads(r['usage'] or '{}')
        except ValueError: u = {}
        plan = r['plan'] or (u.get('plan_type') if isinstance(u, dict) else '') or ''
        out[r['engine']] = {'plan': plan, 'expires': r['expires'] or '', 'login_needed': bool(r['login_needed']), 'keep': bool(r['keep']),
                            'usage': _windows(r['engine'], u) if isinstance(u, dict) else [], 'usage_at': r['usage_at'] or 0}
    return out
