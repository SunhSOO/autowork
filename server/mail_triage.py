"""메일이 오면 대표 에이전트(회사 AI)가 정리해 알린다: 보낸 사람·넣을 프로젝트·요약·할 일·업무 지시.

흐름 (server/automation.py 의 background 가 15초마다 triage_tick)
1. 가져온 메일 중 아직 정리하지 않은 것을 최신부터 몇 통씩 읽는다.
   - 회사 공용 메일함: mail_inbox/*.eml (box 0)
   - 직원 개인 메일함: mail_inbox/people/<user_id>/*.eml (box = user_id, server/mail_boxes.py 가 받는다)
2. 같은 메일은 한 건으로 묶는다: Message-ID 가 같거나(없으면 보낸 사람·제목·보낸 시각이 같으면) 이미 정리한 건에
   「이 메일함에도 왔다」(mail_copy)만 더한다. 참조로 다섯 명이 받아도 정리·분류는 하나다.
3. 프로젝트 찾기: 키워드 → 답장이면 앞 메일의 프로젝트(In-Reply-To·References) → 회사 AI. 모르면 「미분류」로 남겨 버리지 않는다.
   개인 메일함의 메일은 그 사람이 참여하는 프로젝트에만 저절로 넣는다(아니면 「○○ 같아요」 제안과 함께 미분류).
4. 회사 AI가 요약·할 일·업무 지시 여부·누구에게 온 지시인지를 적는다. AI가 없으면 본문 앞부분을 요약으로 쓴다.
5. 프로젝트에 넣었으면 원문 노트 머리말 agent 에 같은 정리를 남기고 현황 노트를 다시 쓴다.

분류는 메일의 것, 확인은 사람의 것
- 분류(프로젝트·미분류)는 메일 한 건에 하나다. 회사 AI가 정한 대로 두고, 틀렸으면 그 메일을 받은 사람·그 프로젝트 참여자·관리자 누구나
  고친다(직원은 자기가 참여하는 프로젝트로만). 고치면 모두에게 반영되고 이력(mail_log)이 남으며, 함께 받은 사람에게 알린다.
  사람이 정한 것을 다른 사람이 다시 바꾸면 관리자에게 「분류가 엇갈려요」를 알린다.
- 「미분류로 두기」는 모두에게 적용되는 분류 결정이고, 「나와는 상관없음」은 내 알림에서만 지운다(mail_person).
- 「내가 맡을게요」(mail_claim): 할 일마다 맡은 사람을 정해 모두에게 보인다. 남이 맡은 메일은 내 알림에서 「참고」로 낮아진다.
일봄에서 작업 담당자로 정해져도 그 사람에게 「업무 지시」 알림이 간다(note_assignment).
"""
import datetime as dt
import email
import email.policy
import email.utils
import hashlib
import json
import re
import time
import urllib.request
from pathlib import Path

from fastapi import HTTPException, Request

from .db import connection
from .security import authenticate

TABLE = ('CREATE TABLE IF NOT EXISTS mail_triage(id INTEGER PRIMARY KEY, file TEXT UNIQUE NOT NULL, received TEXT, sender TEXT, sender_email TEXT, '
         'subject TEXT, recipients TEXT, project TEXT, how TEXT, reason TEXT, summary TEXT, todos TEXT, instruction INTEGER DEFAULT 0, assignee TEXT, '
         'source TEXT, status TEXT, notify INTEGER DEFAULT 1, created REAL NOT NULL)')
COPY = 'CREATE TABLE IF NOT EXISTS mail_copy(triage_id INTEGER NOT NULL, box INTEGER NOT NULL, file TEXT UNIQUE NOT NULL, created REAL NOT NULL)'
PERSON = 'CREATE TABLE IF NOT EXISTS mail_person(triage_id INTEGER NOT NULL, user_id INTEGER NOT NULL, dismissed REAL DEFAULT 0, PRIMARY KEY(triage_id,user_id))'
CLAIM = 'CREATE TABLE IF NOT EXISTS mail_claim(triage_id INTEGER NOT NULL, todo INTEGER NOT NULL, user_id INTEGER NOT NULL, name TEXT, at REAL, PRIMARY KEY(triage_id,todo))'
LOG = 'CREATE TABLE IF NOT EXISTS mail_log(id INTEGER PRIMARY KEY, triage_id INTEGER NOT NULL, at REAL NOT NULL, user_id INTEGER, name TEXT, action TEXT, detail TEXT)'
BACKLOG_DAYS = 45      # 처음 켤 때 이만큼 지난 메일까지 정리한다(프로젝트에 넣기·요약)
NOTIFY_DAYS = 3        # 알림은 최근 메일만 (밀린 메일이 한꺼번에 울리지 않게)
PER_TICK = 2
NOISE = re.compile(r'인증\s*번호|인증\s*코드|verification code|광고|newsletter|뉴스레터|unsubscribe|수신\s*거부|자동\s*발신|no-?reply', re.I)
MACHINE = ('회사 AI', '규칙', '앞 메일', '')   # 사람이 아닌 결정


def _sender(raw):
    name, addr = email.utils.parseaddr(str(raw or ''))
    return (name or addr or '').strip().strip('"'), (addr or '').strip().lower()


def _fallback_summary(text):
    lines = [l.strip() for l in str(text or '').splitlines() if l.strip() and not l.strip().startswith('>')]
    return ' '.join(lines)[:240]


def _ids(path):
    """(Message-ID, 앞 메일 Message-ID 들). 소문자·<> 없이."""
    try:
        h = email.message_from_bytes(Path(path).read_bytes(), policy=email.policy.compat32)
    except OSError:
        return '', []
    mid = str(h.get('Message-ID') or '').strip().strip('<>').strip().lower()
    refs = re.findall(r'<([^<>\s]+)>', f"{h.get('In-Reply-To') or ''} {h.get('References') or ''}")
    return mid, list(dict.fromkeys(x.lower() for x in refs if x.lower() != mid))


def _mkey(sender_email, subject, received):
    """Message-ID 가 없을 때 같은 메일을 알아보는 열쇠: 보낸 사람·제목·보낸 시각."""
    return hashlib.sha1(f'{sender_email}|{subject}|{str(received)[:19]}'.encode('utf-8', 'replace')).hexdigest()


def _ask_ai(item, projects):
    """회사 AI(사내 올라마)에게 JSON 정리를 받는다. 실패하면 None."""
    from . import local_ai
    if not local_ai.available():
        return None
    names = '\n'.join(f'- {p}' for p in projects)
    prompt = (
        '너는 회사 업무 시스템 「일봄」의 대표 에이전트다. 회사 메일 한 통을 읽고 아래 JSON 하나만 답한다(설명 없이).\n'
        '{"project": 프로젝트 목록 중 정확히 하나의 이름, 맞는 것이 없으면 "",\n'
        ' "reason": 그 프로젝트로 고른 이유 한 문장(해요체),\n'
        ' "summary": 메일 내용 요약 2~3문장(해요체, 날짜·금액·마감은 그대로),\n'
        ' "todos": 우리 회사가 해야 할 일 목록(최대 5개, 각 한 줄, 없으면 []),\n'
        ' "instruction": 우리 회사 직원에게 일을 시키거나 요청하는 메일이면 true,\n'
        ' "assignee": 그 일을 맡은 우리 직원 이름(메일에 이름이 있을 때만, 없으면 ""),\n'
        ' "notify": 인증번호·광고·자동 안내처럼 사람이 볼 필요 없는 메일이면 false, 아니면 true,\n'
        f' "teams": 할 일에 꼭 필요한 팀만 골라 목록으로(없으면 []). 고를 수 있는 팀: {", ".join(TEAM_NAMES)}}}\n\n'
        f'프로젝트 목록:\n{names}\n\n'
        f'보낸 사람: {item.get("from")}\n받는 사람: {item.get("to")}\n참조: {item.get("cc")}\n'
        f'제목: {item.get("subject")}\n본문:\n{str(item.get("text") or "")[:4000]}')
    body = {'model': local_ai.default_model(), 'messages': [{'role': 'user', 'content': prompt}], 'stream': False, 'think': False,
            'format': 'json', 'keep_alive': '30m', 'options': {'temperature': 0.2}}
    try:
        req = urllib.request.Request(local_ai.url() + '/api/chat', json.dumps(body, ensure_ascii=False).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode('utf-8'))
        got = json.loads((data.get('message') or {}).get('content') or '{}')
        return got if isinstance(got, dict) else None
    except Exception:
        return None


TEAM_NAMES = ('기획팀', '개발팀', '디자인팀', '마케팅팀', '법무팀', '회계팀')


def _table(c):
    c.execute(TABLE)
    for t in (COPY, PERSON, CLAIM, LOG):
        c.execute(t)
    cols = {r[1] for r in c.execute('PRAGMA table_info(mail_triage)')}
    if 'teams' not in cols:
        c.execute("ALTER TABLE mail_triage ADD COLUMN teams TEXT DEFAULT ''")   # 2.34.0: 이 일에 필요한 팀(대표가 맡길 때 참고)
    # 2.37.0: 같은 메일 묶기(message_id·mkey·refs), 어느 메일함에서 처음 왔는지(box), 누가 분류를 정했는지, 개인 메일함의 제안 프로젝트
    for name, kind in (('message_id', 'TEXT'), ('mkey', "TEXT DEFAULT ''"), ('refs', "TEXT DEFAULT ''"), ('box', 'INTEGER DEFAULT 0'),
                       ('decided_by', "TEXT DEFAULT ''"), ('decided_at', 'REAL DEFAULT 0'), ('suggest', "TEXT DEFAULT ''")):
        if name not in cols:
            c.execute(f'ALTER TABLE mail_triage ADD COLUMN {name} {kind}')
    if 'box' not in cols:   # 예전 메일은 모두 회사 공용 메일함에서 온 것
        c.execute("INSERT OR IGNORE INTO mail_copy(triage_id,box,file,created) SELECT id,0,file,created FROM mail_triage WHERE status!='error'")
        c.execute("UPDATE mail_triage SET decided_by=CASE how WHEN 'ai' THEN '회사 AI' WHEN 'keyword' THEN '규칙' ELSE '' END")
    c.execute('CREATE INDEX IF NOT EXISTS mail_triage_mid ON mail_triage(message_id)')
    c.execute('CREATE INDEX IF NOT EXISTS mail_copy_tid ON mail_copy(triage_id)')


def _log(c, tid, user, action, detail=''):
    c.execute('INSERT INTO mail_log(triage_id,at,user_id,name,action,detail) VALUES(?,?,?,?,?,?)',
              (tid, time.time(), (user or {}).get('id'), (user or {}).get('name') or '회사 AI', action, str(detail)[:300]))


def _same(c, message_id, mkey):
    if message_id:
        r = c.execute('SELECT * FROM mail_triage WHERE message_id=? ORDER BY id LIMIT 1', (message_id,)).fetchone()
        if r: return r
    if mkey:
        return c.execute("SELECT * FROM mail_triage WHERE mkey=? AND (message_id IS NULL OR message_id='' OR ?='') ORDER BY id LIMIT 1",
                         (mkey, message_id or '')).fetchone()
    return None


def _user(c, uid):
    r = c.execute('SELECT id,name,role FROM users WHERE id=?', (uid,)).fetchone()
    return dict(r) if r else None


def _add_copy(c, tid, box, key):
    if c.execute('INSERT OR IGNORE INTO mail_copy(triage_id,box,file,created) VALUES(?,?,?,?)', (tid, box, key, time.time())).rowcount and box:
        owner = _user(c, box)
        _log(c, tid, owner, 'copy', f"{(owner or {}).get('name') or box}님 메일함에도 왔어요")


def triage_one(runtime, db_path, f: Path, today: dt.date, ai=_ask_ai, box=0, key=None) -> dict:
    """메일 한 통 정리. 이미 정리한 같은 메일이면 「이 메일함에도 왔다」만 더한다.
    아니면 프로젝트에 넣고 원문 노트에 agent 정리를 남긴 뒤 표에 기록한다."""
    key = key or (f.name if not box else f'people/{int(box)}/{f.name}')
    w = runtime.activate()
    item = w.parse_eml(f)
    received = item.get('received') or dt.datetime.now()
    sender, sender_email = _sender(item.get('from'))
    message_id, refs = _ids(f)
    mkey = _mkey(sender_email, item.get('subject') or '', received)
    with connection(db_path) as c:
        _table(c)
        old = _same(c, message_id, mkey)
        if old:
            _add_copy(c, old['id'], box, key)
            return {**dict(old), 'duplicate': True}
        thread = ''
        if refs:   # 답장·전달: 앞 메일이 들어간 프로젝트를 따른다
            q = c.execute(f"SELECT project FROM mail_triage WHERE status='filed' AND message_id IN ({','.join('?' * len(refs))}) ORDER BY created DESC LIMIT 1",
                          refs).fetchone()
            thread = q['project'] if q else ''
        owner = _user(c, box) if box else None
        allowed = None if not box or (owner or {}).get('role') == 'admin' else my_projects(c, owner or {'id': box, 'name': ''})
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
        projects = [p['name'] for p in w.core.all_projects(w.CFG) if p.get('status') != 'deleted']
        rule = w.core.classify(w.CFG, (item.get('subject') or '') + item.get('text', ''))
    got = ai(item, projects) or {}
    project, how = (rule, 'keyword') if rule else ((thread, 'thread') if thread in projects and thread else ('', 'none'))
    if not project and got.get('project') in projects:
        project, how = got['project'], 'ai'
    reason = str(got.get('reason') or ('제목·본문 키워드' if how == 'keyword' else '앞 메일과 같은 대화' if how == 'thread' else ''))[:200]
    suggest = ''
    if project and allowed is not None and project not in allowed:   # 개인 메일: 내가 참여하지 않는 프로젝트에는 저절로 넣지 않는다
        suggest, project, how = project, '', 'none'
        reason = f'「{suggest}」 같지만 내가 참여하지 않는 프로젝트라 넣지 않았어요. 맞으면 넣어 주세요.'
    todos = [str(x).strip()[:200] for x in (got.get('todos') or []) if str(x).strip()][:5]
    summary = str(got.get('summary') or '').strip()[:600] or _fallback_summary(item.get('text'))
    notify = bool(got.get('notify', True)) and not NOISE.search(f"{item.get('subject')} {sender_email}")
    decided = {'ai': '회사 AI', 'keyword': '규칙', 'thread': '앞 메일'}.get(how, '')
    agent = {'from': sender or sender_email, 'project': project or '미분류', 'reason': reason,
             'summary': summary, 'todos': todos, 'instruction': bool(got.get('instruction')), 'assignee': str(got.get('assignee') or '').strip()[:40],
             'by': '회사 AI' if got else '규칙', 'teams': [t for t in (got.get('teams') or []) if t in TEAM_NAMES][:3]}
    source = ''
    if project:
        source = _file_into(w, runtime, project, item, received, today, agent)
    fresh = isinstance(received, dt.datetime) and received.date() >= today - dt.timedelta(days=NOTIFY_DAYS)
    row = {'file': key, 'received': str(received)[:19], 'sender': sender, 'sender_email': sender_email, 'subject': str(item.get('subject') or '')[:300],
           'recipients': f"{item.get('to') or ''} {item.get('cc') or ''}"[:1000], 'project': project, 'how': how, 'reason': agent['reason'], 'summary': summary,
           'todos': json.dumps(todos, ensure_ascii=False), 'instruction': int(agent['instruction']), 'assignee': agent['assignee'], 'source': source,
           'teams': ','.join(agent['teams']),
           'status': 'filed' if project else ('unassigned' if notify else 'ignored'),   # 인증번호·광고 같은 메일은 미분류 목록에도 올리지 않는다
           'notify': int(notify and fresh), 'created': time.time(),
           'message_id': message_id, 'mkey': mkey, 'refs': ' '.join(refs)[:1000], 'box': int(box), 'decided_by': decided if project else '',
           'decided_at': time.time() if project else 0, 'suggest': suggest}
    with connection(db_path) as c:
        _table(c)
        c.execute(f"INSERT OR IGNORE INTO mail_triage({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
        r = c.execute('SELECT id FROM mail_triage WHERE file=?', (key,)).fetchone()
        if r:
            _add_copy(c, r['id'], box, key)
            if project: _log(c, r['id'], None, 'file', f'{project}에 넣음' + (f' — {reason}' if reason else ''))
            elif suggest: _log(c, r['id'], None, 'suggest', reason)
            row['id'] = r['id']
    return row


def _file_into(w, runtime, project, item, received, today, agent):
    """프로젝트에 원문 노트로 넣고(이미 있으면 그대로) 머리말에 agent 정리를 남긴다. 원문 노트 이름을 돌려준다."""
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
        p = w.core.project(w.CFG, project); p.init()
        rdate = received.date() if isinstance(received, dt.datetime) else today
        source = w.core.slug(f"mail-{rdate}-{item.get('subject') or 'note'}")
        if not p.get('sources', source):   # 키워드로 이미 들어간 메일은 다시 넣지 않는다
            source, _ = w.core.ingest(w.CFG, p, item, today, w.core.llm_of(w.CFG))
        got_note = p.get('sources', source)
        if got_note:
            meta, body = got_note
            meta['agent'] = agent
            p.put('sources', source, meta, body)
        from gailab_automation.features import overview
        overview.refresh(w.CFG, project, today)
    return source


def _move_out(w, runtime, project, source, why, today):
    """프로젝트에서 메일 원문 노트를 뺀다. 지우지 않고 그 프로젝트의 숨은 폴더 .옮긴메일/ 로 옮기고 변경 기록을 남긴다."""
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
        p = w.core.project(w.CFG, project)
        try: src = p.path('sources', source)
        except ValueError: return
        if src.exists():
            dst = p.root / '.옮긴메일' / src.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists(): dst = dst.with_name(f'{src.stem}-{int(time.time())}{src.suffix}')
            src.replace(dst)
            p.log(f'메일 [[{source}]] 뺌: {why}', today)
        from gailab_automation.features import overview
        overview.refresh(w.CFG, project, today)


def _inbox(runtime):
    w = runtime.activate()
    cfg = w.core.load_config(runtime.root / 'config/config.yaml')
    return Path(cfg['_base']) / (cfg.get('mail') or {}).get('save_dir', 'mail_inbox')


def pending_files(runtime, db_path, today: dt.date) -> list:
    """[(파일, 메일함, 표에 적는 이름)] 아직 정리하지 않은 메일, 최신부터. 메일함 0 = 회사 공용, 그 밖 = 그 직원."""
    inbox = _inbox(runtime)
    if not inbox.is_dir():
        return []
    with connection(db_path) as c:
        _table(c)
        done = {r['file'] for r in c.execute('SELECT file FROM mail_triage')} | {r['file'] for r in c.execute('SELECT file FROM mail_copy')}
    edge = time.time() - BACKLOG_DAYS * 86400
    found = [(f, 0, f.name) for f in inbox.glob('*.eml')]
    people = inbox / 'people'
    if people.is_dir():
        for d in people.iterdir():
            if d.is_dir() and d.name.isdigit():
                found += [(f, int(d.name), f'people/{d.name}/{f.name}') for f in d.glob('*.eml')]
    files = [x for x in found if x[2] not in done and x[0].stat().st_mtime >= edge]
    return sorted(files, key=lambda x: x[0].stat().st_mtime, reverse=True)


def _backfill(runtime, db_path, limit=40):
    """2.37.0 전에 정리한 메일에 Message-ID 를 채운다(같은 메일 묶기용). 몇 통씩."""
    with connection(db_path) as c:
        _table(c)
        rows = [dict(r) for r in c.execute("SELECT id,file,sender_email,subject,received FROM mail_triage WHERE message_id IS NULL AND status!='error' LIMIT ?", (limit,))]
    if not rows:
        return 0
    inbox = _inbox(runtime)
    with connection(db_path) as c:
        for r in rows:
            mid, refs = _ids(inbox / r['file'])
            c.execute('UPDATE mail_triage SET message_id=?, mkey=?, refs=? WHERE id=?',
                      (mid, _mkey(r['sender_email'] or '', r['subject'] or '', r['received'] or ''), ' '.join(refs)[:1000], r['id']))
    return len(rows)


def triage_tick(runtime, db_path, limit=PER_TICK) -> int:
    n = 0
    try: _backfill(runtime, db_path)
    except Exception: pass
    for f, box, key in pending_files(runtime, db_path, dt.date.today())[:limit]:
        try:
            triage_one(runtime, db_path, f, dt.date.today(), box=box, key=key); n += 1
        except Exception:
            with connection(db_path) as c:   # 읽을 수 없는 메일은 다시 시도하지 않게 표시만 한다
                _table(c)
                c.execute("INSERT OR IGNORE INTO mail_triage(file,status,notify,created,box) VALUES(?,?,0,?,?)", (key, 'error', time.time(), box))
    return n


# ---------------- 내가 참여하는 프로젝트 ----------------
# 참여 = 그 일봄 프로젝트와 이어진 주간보고 프로젝트의 구성원이거나, 일봄 작업의 담당자. 5분 동안 기억한다.
RUNTIME = {'rt': None}
_OWNERS = {'at': 0.0, 'map': {}}


def _task_owners():
    rt = RUNTIME['rt']
    if rt is None: return {}
    if time.time() - _OWNERS['at'] < 300: return _OWNERS['map']
    out = {}
    try:
        w = rt.activate()
        cfg = w.core.load_config(rt.root / 'config/config.yaml')
        from gailab_automation.domain.vault import Project
        for p in w.core.all_projects(cfg):
            if p.get('status') == 'deleted': continue
            names = set()
            for m in Project(Path(cfg['vault_dir']), p['name'], cfg).tasks().values():
                names |= {x.strip() for x in re.split(r'[,/]', str(m.get('owner') or '')) if x.strip()}
            out[p['name']] = names
    except Exception:
        pass
    _OWNERS.update(at=time.time(), map=out)
    return out


def my_projects(c, user):
    mine = set()
    try:
        from .weekly_bridge import target
        for p in c.execute('SELECT p.* FROM projects p JOIN members m ON m.project_id=p.id WHERE m.user_id=?', (user['id'],)):
            mine.add(target(p))
    except Exception:
        pass
    mine |= {n for n, owners in _task_owners().items() if user.get('name') in owners}
    return mine


# ---------------- 누가 보고, 누가 고치나 ----------------
def _boxes(c, tid):
    return {r['box'] for r in c.execute('SELECT box FROM mail_copy WHERE triage_id=?', (tid,))}


def _ordered(r, user):
    """회사 메일함 메일 중 대표 에이전트가 이 사람에게 내린 업무 지시로 읽은 것(받는 사람이 회사 메일함뿐이어도 담당자는 알아야 한다)."""
    name = user.get('name') or ''
    return bool(name) and bool(r['instruction']) and r['assignee'] == name


def _mine(r, user, boxes):
    """이 메일을 받은 사람인가: 내 메일함에 왔거나, 나에게 내린 업무 지시."""
    return user.get('id') in boxes or _ordered(r, user)


def _sees(r, user, boxes, joined):
    """직원은 「내 메일 연결」로 내 메일함에 온 메일과 나에게 온 업무 지시만 본다. 회사 공용 메일함(관리자 메일)은 받는 사람·참조에
    이름이 있거나 내 프로젝트 메일이어도 보이지 않는다 — 같은 메일이면 내 메일함에도 왔을 테니 그쪽으로 묶여 보인다.
    관리자: 회사 공용 메일함 메일과 프로젝트에 들어간 메일. 다른 직원 개인 메일함에만 온 미분류 메일은 그 사람 것이라 보지 않는다."""
    if _mine(r, user, boxes):
        return True
    return user.get('role') == 'admin' and (0 in boxes or not boxes or r['status'] == 'filed')


def _may_decide(r, user, boxes, joined):
    return _sees(r, user, boxes, joined)


def _project_names():
    return sorted(_task_owners())


def detail(c, r, user, boxes=None, joined=None):
    """알림 토글에 보일 정리 한 건."""
    boxes = _boxes(c, r['id']) if boxes is None else boxes
    joined = my_projects(c, user) if joined is None else joined
    try: todos = json.loads(r['todos'] or '[]')
    except ValueError: todos = []
    keys = r.keys()
    people = [b for b in boxes if b]
    names = {x['id']: x['name'] for x in c.execute(f"SELECT id,name FROM users WHERE id IN ({','.join('?' * len(people))})", people)} if people else {}
    got = ['회사 메일함'] if 0 in boxes else []
    got += sorted(names.get(b, str(b)) for b in people if b != user.get('id'))
    claims = [{'todo': x['todo'], 'name': x['name'], 'mine': x['user_id'] == user.get('id')}
              for x in c.execute('SELECT todo,user_id,name FROM mail_claim WHERE triage_id=? ORDER BY todo', (r['id'],))]
    hist = [{'at': x['at'], 'name': x['name'], 'action': x['action'], 'detail': x['detail']}
            for x in c.execute('SELECT at,name,action,detail FROM mail_log WHERE triage_id=? ORDER BY id DESC LIMIT 6', (r['id'],))]
    member = r['status'] == 'filed' and bool(r['project']) and r['project'] in joined
    can = _may_decide(r, user, boxes, joined)
    all_names = _project_names()
    choices = all_names if user.get('role') == 'admin' else [n for n in all_names if n in joined]
    return {'id': r['id'], 'from': r['sender'] or r['sender_email'] or '', 'email': r['sender_email'] or '', 'project': r['project'] or '미분류',
            'reason': r['reason'] or '', 'summary': r['summary'] or '', 'todos': todos, 'instruction': bool(r['instruction']), 'assignee': r['assignee'] or '',
            'source': r['source'] or '', 'status': r['status'], 'received': r['received'] or '',
            'teams': [t for t in (r['teams'] or '').split(',') if t] if 'teams' in keys else [],
            'member': member, 'mine': user.get('id') in boxes, 'with': got, 'claims': claims, 'history': hist,
            'decided_by': (r['decided_by'] if 'decided_by' in keys else '') or '', 'suggest': (r['suggest'] if 'suggest' in keys else '') or '',
            'can_decide': can, 'choices': choices if can else []}


def _view(r):
    """원문 노트 머리말 agent 에 남길 정리(사람마다 다른 것은 뺀다)."""
    try: todos = json.loads(r['todos'] or '[]')
    except ValueError: todos = []
    return {'from': r['sender'] or r['sender_email'] or '', 'email': r['sender_email'] or '', 'project': r['project'] or '미분류',
            'reason': r['reason'] or '', 'summary': r['summary'] or '', 'todos': todos, 'instruction': bool(r['instruction']), 'assignee': r['assignee'] or '',
            'teams': [t for t in (r['teams'] or '').split(',') if t]}


# ---------------- 알림 ----------------
def notice_items(c, user, since):
    """알림에 넣을 메일 정리. 관리자: 회사 메일함의 사람이 볼 새 메일 전부. 직원: 내 메일함에 온 메일·나에게 온 업무 지시만.
    「나와는 상관없음」으로 지운 메일은 빼고, 내 메일함에 나중에 온 같은 메일은 그때 새로 알린다."""
    _table(c)
    out = []
    joined = my_projects(c, user)
    gone = {r[0] for r in c.execute('SELECT triage_id FROM mail_person WHERE user_id=? AND dismissed>0', (user['id'],))}
    rows = c.execute("SELECT t.*, (SELECT MAX(created) FROM mail_copy WHERE triage_id=t.id AND box=?) AS mine_at FROM mail_triage t "
                     "WHERE notify=1 AND status IN ('filed','unassigned') AND (t.created>? OR t.id IN (SELECT triage_id FROM mail_copy WHERE box=? AND created>?)) "
                     "ORDER BY t.created DESC LIMIT 60", (user['id'], since, user['id'], since)).fetchall()
    for r in rows:
        if r['id'] in gone:
            continue
        boxes = _boxes(c, r['id'])
        if not _sees(r, user, boxes, joined):
            continue
        v = detail(c, r, user, boxes, joined)
        mine = _mine(r, user, boxes)
        taken = {x['todo'] for x in v['claims'] if not x['mine']}
        if not any(x['mine'] for x in v['claims']) and (-1 in taken or (v['todos'] and taken >= set(range(len(v['todos']))))):
            label = '참고'   # 할 일을 모두 다른 사람이 맡은 메일
        elif r['instruction'] and (mine or user.get('role') == 'admin'):
            label = '업무 지시'
        else:
            label = '미분류 메일' if r['status'] == 'unassigned' else '새 메일'
        out.append({'kind': 'mail', 'label': label, 'title': r['subject'] or '(제목 없음)', 'project': v['project'],
                    'at': max(r['created'], r['mine_at'] or 0), 'detail': v})
    return out


def _tell(c, r, boxes, by, text, extra_names=()):
    """함께 받은 사람(개인 메일함 주인)과 앞서 정한 사람에게 「메일 분류 바뀜」을 알린다. 나 자신은 빼고."""
    from .notices import add_admin_notice
    ids = {b for b in boxes if b and b != by.get('id')}
    for n in extra_names:
        for x in c.execute('SELECT id FROM users WHERE name=? AND active=1', (n,)):
            if x['id'] != by.get('id'): ids.add(x['id'])
    for uid in ids:
        add_admin_notice(c, uid, 'mail_change', '메일 분류 바뀜', f"「{r['subject'] or '메일'}」 {text}"[:160])


def _conflict(c, r, by, new):
    """사람이 정한 분류를 다른 사람이 바꾸면 관리자에게 알린다."""
    prev = (r['decided_by'] or '') if 'decided_by' in r.keys() else ''
    if prev in MACHINE or prev == by.get('name'):
        return
    from .notices import add_admin_notice
    old = r['project'] or '미분류'
    for x in c.execute("SELECT id FROM users WHERE role='admin' AND active=1"):
        add_admin_notice(c, x['id'], 'mail_change', '메일 분류 엇갈림',
                         f"「{r['subject'] or '메일'}」 {prev}님은 {old}, {by.get('name')}님은 {new or '미분류'} — 확인해 주세요"[:160])


def note_assignment(db_path, path, body, user, result):
    """일봄에서 작업 담당자를 정하면 그 사람에게 「업무 지시」 알림. 내가 나를 정한 것은 알리지 않는다."""
    if path not in ('api/task-add', 'api/task-owner', 'api/chat/execute') or not isinstance(result, dict) or result.get('duplicate'):
        return
    params = body.get('params') if isinstance(body.get('params'), dict) else {}
    owner = body.get('owner') or params.get('owner') or ''
    if not owner:
        return
    names = {x.strip() for x in re.split(r'[,/]', str(owner)) if x.strip()} - {user.get('name')}
    if not names:
        return
    what = body.get('name') or params.get('name') or body.get('id') or params.get('id') or result.get('id') or '작업'
    title = f"{body.get('p') or body.get('project') or ''} · {result.get('id') or body.get('id') or params.get('id') or ''} {what}".strip(' ·')
    from .notices import add_admin_notice
    with connection(db_path) as c:
        for r in c.execute('SELECT id,name FROM users WHERE active=1').fetchall():
            if r['name'] in names:
                add_admin_notice(c, r['id'], 'assign', '업무 지시', f"{title} (담당: {r['name']}, 지시: {user.get('name')})"[:160])


def mount_mail_triage(app, db_path, runtime):
    RUNTIME['rt'] = runtime

    def me(request: Request):
        with connection(db_path) as c:
            return authenticate(c, request)

    def load(c, tid, u, need_decide=True):
        _table(c)
        r = c.execute('SELECT * FROM mail_triage WHERE id=?', (tid,)).fetchone()
        if not r: raise HTTPException(404, '메일을 찾을 수 없어요.')
        boxes, joined = _boxes(c, tid), my_projects(c, u)
        if not _sees(r, u, boxes, joined):
            raise HTTPException(403, '내 메일함에 온 메일이나 나에게 온 업무 지시만 바꿀 수 있어요(관리자는 회사 메일함 메일도).')
        return r, boxes, joined

    @app.get('/api/mail-triage')
    def listing(request: Request, status: str = 'unassigned'):
        """정리한 메일 목록(최근 100통). 관리자는 볼 수 있는 것 전부, 직원은 내 메일·내 프로젝트 메일만."""
        u = me(request)
        with connection(db_path) as c:
            _table(c)
            joined = my_projects(c, u)
            out = []
            for r in c.execute('SELECT * FROM mail_triage WHERE status=? ORDER BY received DESC LIMIT 300', (status,)).fetchall():
                boxes = _boxes(c, r['id'])
                if _sees(r, u, boxes, joined):
                    out.append({**detail(c, r, u, boxes, joined), 'subject': r['subject']})
                if len(out) >= 100: break
        return {'items': out}

    @app.post('/api/mail-triage/{tid}/keep')
    def keep(tid: int, request: Request):
        """모두에게 미분류: 프로젝트에서 빼고(들어가 있었다면 원문 노트를 .옮긴메일 로) 「프로젝트 정할 메일」·알림에서 뺀다. 정리·원문은 남는다."""
        u = me(request)
        with connection(db_path) as c:
            r, boxes, joined = load(c, tid, u)
            r = dict(r)
        if r['status'] == 'filed' and r['project'] and r['source']:
            w = runtime.activate()
            _move_out(w, runtime, r['project'], r['source'], f"{u['name']}님이 미분류로 뒀어요", dt.date.today())
        with connection(db_path) as c:
            c.execute("UPDATE mail_triage SET status='kept', notify=0, how='manual', project='', source='', decided_by=?, decided_at=? WHERE id=?",
                      (u['name'], time.time(), tid))
            _log(c, tid, u, 'keep', f"미분류로 둠{' (' + r['project'] + '에서 뺌)' if r['project'] else ''}")
            _conflict(c, r, u, '')
            _tell(c, r, boxes, u, f"{u['name']}님이 미분류로 뒀어요", [r['decided_by']] if r.get('decided_by') not in MACHINE else [])
        return {'message': f"「{r['subject']}」을 모두에게 미분류로 뒀어요."}

    @app.post('/api/mail-triage/{tid}/assign')
    def assign(tid: int, body: dict, request: Request):
        """프로젝트에 넣거나 다른 프로젝트로 옮긴다. 모두에게 반영되고 이력이 남는다. 직원은 자기가 참여하는 프로젝트로만."""
        u = me(request)
        project = str(body.get('project') or '')
        with connection(db_path) as c:
            r, boxes, joined = load(c, tid, u)
            r = dict(r)
        if u['role'] != 'admin' and project not in joined:
            raise HTTPException(403, '내가 참여하는 프로젝트로만 넣을 수 있어요. 다른 프로젝트라면 그 프로젝트 담당자나 관리자에게 부탁해 주세요.')
        if r['status'] == 'filed' and r['project'] == project:
            return {'message': f"이미 {project}에 들어 있어요.", 'source': r['source']}
        w = runtime.activate()
        cfg = w.core.load_config(runtime.root / 'config/config.yaml')
        f = Path(cfg['_base']) / (cfg.get('mail') or {}).get('save_dir', 'mail_inbox') / r['file']
        if not f.is_file(): raise HTTPException(404, '메일 원문이 없어요.')
        if project not in {p['name'] for p in w.core.all_projects(cfg) if p.get('status') != 'deleted'}: raise HTTPException(400, '프로젝트를 골라 주세요.')
        before = r['project'] if r['status'] == 'filed' else ''
        today = dt.date.today()
        if before and r['source']:
            _move_out(w, runtime, before, r['source'], f"{u['name']}님이 {project}로 옮겼어요", today)
        item = w.parse_eml(f)
        agent = {**_view(r), 'project': project, 'reason': f"{u['name']}님이 정함", 'by': u['name']}
        source = _file_into(w, runtime, project, item, item.get('received') or dt.datetime.now(), today, agent)
        with connection(db_path) as c:
            c.execute("UPDATE mail_triage SET project=?, status='filed', how='manual', source=?, reason=?, decided_by=?, decided_at=? WHERE id=?",
                      (project, source, f"{u['name']}님이 정함", u['name'], time.time(), tid))
            _log(c, tid, u, 'move' if before else 'file', f"{before} → {project}" if before else f'{project}에 넣음')
            _conflict(c, r, u, project)
            _tell(c, r, boxes, u, f"{u['name']}님이 {before + ' → ' if before else ''}{project}에 넣었어요",
                  [r['decided_by']] if r.get('decided_by') not in MACHINE else [])
        _OWNERS['at'] = 0
        return {'message': f"「{r['subject']}」을 {project}에 {'옮겼어요' if before else '넣었어요'}. 함께 받은 사람에게도 반영돼요.", 'source': source}

    @app.post('/api/mail-triage/{tid}/dismiss')
    def dismiss(tid: int, request: Request):
        """나와는 상관없음: 내 알림에서만 지운다. 메일의 분류·다른 사람 알림은 그대로."""
        u = me(request)
        with connection(db_path) as c:
            r, *_ = load(c, tid, u)
            c.execute('INSERT INTO mail_person(triage_id,user_id,dismissed) VALUES(?,?,?) ON CONFLICT(triage_id,user_id) DO UPDATE SET dismissed=excluded.dismissed',
                      (tid, u['id'], time.time()))
            _log(c, tid, u, 'dismiss', '나와는 상관없음')
        return {'message': f"「{r['subject']}」을 내 알림에서 지웠어요. 분류는 그대로예요."}

    @app.post('/api/mail-triage/{tid}/claim')
    def claim(tid: int, body: dict, request: Request):
        """내가 맡을게요: 할 일 하나(todo 번호, 할 일이 없으면 -1 = 메일 전체)를 맡는다. off=true 면 내가 맡은 것을 푼다."""
        u = me(request)
        try: todo = int(body.get('todo', -1))
        except (TypeError, ValueError): todo = -1
        with connection(db_path) as c:
            r, *_ = load(c, tid, u)
            try: todos = json.loads(r['todos'] or '[]')
            except ValueError: todos = []
            if todo != -1 and not 0 <= todo < len(todos):
                raise HTTPException(400, '맡을 할 일을 골라 주세요.')
            what = todos[todo] if todo >= 0 else '이 메일'
            has = c.execute('SELECT user_id,name FROM mail_claim WHERE triage_id=? AND todo=?', (tid, todo)).fetchone()
            if body.get('off'):
                if not has or has['user_id'] != u['id']:
                    raise HTTPException(400, '내가 맡은 일만 풀 수 있어요.')
                c.execute('DELETE FROM mail_claim WHERE triage_id=? AND todo=?', (tid, todo))
                _log(c, tid, u, 'unclaim', f'「{what}」 맡기 취소')
                return {'message': f'「{what}」을 내려놓았어요. 다른 사람이 맡을 수 있어요.'}
            if has and has['user_id'] != u['id']:
                raise HTTPException(409, f"{has['name']}님이 이미 맡았어요.")
            c.execute('INSERT OR REPLACE INTO mail_claim(triage_id,todo,user_id,name,at) VALUES(?,?,?,?,?)', (tid, todo, u['id'], u['name'], time.time()))
            _log(c, tid, u, 'claim', f'「{what}」 맡음')
        return {'message': f'「{what}」을 맡았어요. 함께 받은 사람에게 {u["name"]}님이 맡았다고 보여요.'}
