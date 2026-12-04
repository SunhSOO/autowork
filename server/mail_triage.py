"""메일이 오면 대표 에이전트(회사 AI)가 정리해 알린다: 보낸 사람·넣을 프로젝트·요약·할 일·업무 지시.

흐름 (server/automation.py 의 background 가 15초마다 triage_tick)
1. 하이웍스에서 가져온 메일(mail_inbox/*.eml) 중 아직 정리하지 않은 것을 최신부터 몇 통씩 읽는다.
2. 키워드로 프로젝트를 찾는다(예전 방식). 못 찾으면 회사 AI가 프로젝트 목록을 보고 고른다. 그래도 모르면 「미분류」로 남겨
   버리지 않는다(예전에는 키워드가 없으면 조용히 건너뛰어 10월 말 이후 메일 대부분이 사라졌다).
3. 회사 AI가 요약·할 일·업무 지시 여부·누구에게 온 지시인지를 적는다. AI가 없으면 본문 앞부분을 요약으로 쓴다.
4. 프로젝트에 넣었으면 원문 노트 머리말 agent 에 같은 정리를 남기고 현황 노트를 다시 쓴다.
5. 알림(server/notices.py): 관리자에게 새 메일·미분류 메일, 업무 지시를 받은 사람에게 「업무 지시」. 오래된 밀린 메일은 알리지 않는다.
일봄에서 작업 담당자로 정해져도 그 사람에게 「업무 지시」 알림이 간다(note_assignment).
"""
import datetime as dt
import email.utils
import json
import re
import time
import urllib.request
from pathlib import Path

from fastapi import Depends, HTTPException, Request

from .db import connection
from .security import authenticate

TABLE = ('CREATE TABLE IF NOT EXISTS mail_triage(id INTEGER PRIMARY KEY, file TEXT UNIQUE NOT NULL, received TEXT, sender TEXT, sender_email TEXT, '
         'subject TEXT, recipients TEXT, project TEXT, how TEXT, reason TEXT, summary TEXT, todos TEXT, instruction INTEGER DEFAULT 0, assignee TEXT, '
         'source TEXT, status TEXT, notify INTEGER DEFAULT 1, created REAL NOT NULL)')
BACKLOG_DAYS = 45      # 처음 켤 때 이만큼 지난 메일까지 정리한다(프로젝트에 넣기·요약)
NOTIFY_DAYS = 3        # 알림은 최근 메일만 (밀린 메일이 한꺼번에 울리지 않게)
PER_TICK = 2
NOISE = re.compile(r'인증\s*번호|인증\s*코드|verification code|광고|newsletter|뉴스레터|unsubscribe|수신\s*거부|자동\s*발신|no-?reply', re.I)


def _sender(raw):
    name, addr = email.utils.parseaddr(str(raw or ''))
    return (name or addr or '').strip().strip('"'), (addr or '').strip().lower()


def _fallback_summary(text):
    lines = [l.strip() for l in str(text or '').splitlines() if l.strip() and not l.strip().startswith('>')]
    return ' '.join(lines)[:240]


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
    if 'teams' not in {r[1] for r in c.execute('PRAGMA table_info(mail_triage)')}:
        c.execute("ALTER TABLE mail_triage ADD COLUMN teams TEXT DEFAULT ''")   # 2.34.0: 이 일에 필요한 팀(대표가 맡길 때 참고)


def triage_one(runtime, db_path, f: Path, today: dt.date, ai=_ask_ai) -> dict:
    """메일 한 통 정리. 프로젝트에 넣고 원문 노트에 agent 정리를 남긴 뒤 표에 기록한다."""
    w = runtime.activate()
    item = w.parse_eml(f)
    received = item.get('received') or dt.datetime.now()
    sender, sender_email = _sender(item.get('from'))
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
        projects = [p['name'] for p in w.core.all_projects(w.CFG) if p.get('status') != 'deleted']
        rule = w.core.classify(w.CFG, (item.get('subject') or '') + item.get('text', ''))
    got = ai(item, projects) or {}
    project, how = (rule, 'keyword') if rule else ('', 'none')
    if not project and got.get('project') in projects:
        project, how = got['project'], 'ai'
    todos = [str(x).strip()[:200] for x in (got.get('todos') or []) if str(x).strip()][:5]
    summary = str(got.get('summary') or '').strip()[:600] or _fallback_summary(item.get('text'))
    notify = bool(got.get('notify', True)) and not NOISE.search(f"{item.get('subject')} {sender_email}")
    agent = {'from': sender or sender_email, 'project': project or '미분류', 'reason': str(got.get('reason') or ('제목·본문 키워드' if how == 'keyword' else ''))[:200],
             'summary': summary, 'todos': todos, 'instruction': bool(got.get('instruction')), 'assignee': str(got.get('assignee') or '').strip()[:40],
             'by': '회사 AI' if got else '규칙', 'teams': [t for t in (got.get('teams') or []) if t in TEAM_NAMES][:3]}
    source = ''
    if project:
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
    fresh = isinstance(received, dt.datetime) and received.date() >= today - dt.timedelta(days=NOTIFY_DAYS)
    row = {'file': f.name, 'received': str(received)[:19], 'sender': sender, 'sender_email': sender_email, 'subject': str(item.get('subject') or '')[:300],
           'recipients': f"{item.get('to') or ''} {item.get('cc') or ''}"[:1000], 'project': project, 'how': how, 'reason': agent['reason'], 'summary': summary,
           'todos': json.dumps(todos, ensure_ascii=False), 'instruction': int(agent['instruction']), 'assignee': agent['assignee'], 'source': source,
           'teams': ','.join(agent['teams']),
           'status': 'filed' if project else ('unassigned' if notify else 'ignored'),   # 인증번호·광고 같은 메일은 미분류 목록에도 올리지 않는다
           'notify': int(notify and fresh), 'created': time.time()}
    with connection(db_path) as c:
        _table(c)
        c.execute(f"INSERT OR IGNORE INTO mail_triage({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))
    return row


def pending_files(runtime, db_path, today: dt.date) -> list[Path]:
    w = runtime.activate()
    cfg = w.core.load_config(runtime.root / 'config/config.yaml')
    inbox = Path(cfg['_base']) / (cfg.get('mail') or {}).get('save_dir', 'mail_inbox')
    if not inbox.is_dir():
        return []
    with connection(db_path) as c:
        _table(c)
        done = {r['file'] for r in c.execute('SELECT file FROM mail_triage')}
    edge = time.time() - BACKLOG_DAYS * 86400
    files = [f for f in inbox.glob('*.eml') if f.name not in done and f.stat().st_mtime >= edge]
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)


def triage_tick(runtime, db_path, limit=PER_TICK) -> int:
    n = 0
    for f in pending_files(runtime, db_path, dt.date.today())[:limit]:
        try:
            triage_one(runtime, db_path, f, dt.date.today()); n += 1
        except Exception:
            with connection(db_path) as c:   # 읽을 수 없는 메일은 다시 시도하지 않게 표시만 한다
                _table(c)
                c.execute("INSERT OR IGNORE INTO mail_triage(file,status,notify,created) VALUES(?,?,0,?)", (f.name, 'error', time.time()))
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


# ---------------- 알림 ----------------
def _view(r):
    try: todos = json.loads(r['todos'] or '[]')
    except ValueError: todos = []
    return {'id': r['id'], 'from': r['sender'] or r['sender_email'] or '', 'email': r['sender_email'] or '', 'project': r['project'] or '미분류',
            'reason': r['reason'] or '', 'summary': r['summary'] or '', 'todos': todos, 'instruction': bool(r['instruction']), 'assignee': r['assignee'] or '',
            'source': r['source'] or '', 'status': r['status'], 'received': r['received'] or '',
            'teams': [t for t in (r['teams'] or '').split(',') if t] if 'teams' in r.keys() else []}


def notice_items(c, user, since):
    """알림에 넣을 메일 정리. 관리자: 사람이 볼 새 메일 전부. 직원: 나에게 온 업무 지시·나를 받는 사람으로 넣은 메일."""
    _table(c)
    out = []
    joined = my_projects(c, user)
    for r in c.execute('SELECT * FROM mail_triage WHERE created>? AND notify=1 AND status IN (?,?) ORDER BY created DESC', (since, 'filed', 'unassigned')):
        mine = bool(user.get('name')) and (r['assignee'] == user['name'] or user['name'] in (r['recipients'] or ''))
        member = bool(r['project']) and r['project'] in joined
        # 직원: 나에게 온 업무 지시·나를 받는 사람으로 넣은 메일, 그리고 내가 참여하는 프로젝트의 메일. 관리자: 사람이 볼 메일 전부
        if user.get('role') != 'admin' and not (mine or member):
            continue
        v = _view(r); v['member'] = member
        label = '업무 지시' if r['instruction'] and (mine or user.get('role') == 'admin') else ('미분류 메일' if r['status'] == 'unassigned' else '새 메일')
        out.append({'kind': 'mail', 'label': label, 'title': r['subject'] or '(제목 없음)', 'project': v['project'], 'at': r['created'], 'detail': v})
    return out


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
    def admin(request: Request):
        with connection(db_path) as c:
            u = authenticate(c, request)
        if u['role'] != 'admin': raise HTTPException(403, '관리자만 사용할 수 있어요.')
        return u

    @app.get('/api/mail-triage')
    def listing(status: str = 'unassigned', u=Depends(admin)):
        with connection(db_path) as c:
            _table(c)
            rows = c.execute('SELECT * FROM mail_triage WHERE status=? ORDER BY received DESC LIMIT 100', (status,)).fetchall()
        return {'items': [{**_view(r), 'subject': r['subject']} for r in rows]}

    @app.post('/api/mail-triage/{tid}/keep')
    def keep(tid: int, u=Depends(admin)):
        """프로젝트에 넣지 않고 미분류로 둔다(관리자). 정리·원문은 그대로 남고, 「프로젝트 정할 메일」·알림에서만 빠진다."""
        with connection(db_path) as c:
            _table(c)
            r = c.execute('SELECT subject,status FROM mail_triage WHERE id=?', (tid,)).fetchone()
            if not r: raise HTTPException(404, '메일을 찾을 수 없어요.')
            c.execute("UPDATE mail_triage SET status='kept', notify=0, how='manual' WHERE id=?", (tid,))
        return {'message': f"「{r['subject']}」을 미분류로 뒀어요."}

    @app.post('/api/mail-triage/{tid}/assign')
    def assign(tid: int, body: dict, u=Depends(admin)):
        """미분류 메일을 프로젝트에 넣는다(관리자). 프로젝트 키워드에 보낸 사람 도메인을 더하지는 않는다 — 다음 메일은 다시 AI가 고른다."""
        project = str(body.get('project') or '')
        with connection(db_path) as c:
            _table(c)
            r = c.execute('SELECT * FROM mail_triage WHERE id=?', (tid,)).fetchone()
        if not r: raise HTTPException(404, '메일을 찾을 수 없어요.')
        w = runtime.activate()
        cfg = w.core.load_config(runtime.root / 'config/config.yaml')
        f = Path(cfg['_base']) / (cfg.get('mail') or {}).get('save_dir', 'mail_inbox') / r['file']
        if not f.is_file(): raise HTTPException(404, '메일 원문이 없어요.')
        if project not in {p['name'] for p in w.core.all_projects(cfg)}: raise HTTPException(400, '프로젝트를 골라 주세요.')
        item = w.parse_eml(f); today = dt.date.today()
        with w.LOCK:
            w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
            p = w.core.project(w.CFG, project); p.init()
            source, _ = w.core.ingest(w.CFG, p, item, today, w.core.llm_of(w.CFG))
            got = p.get('sources', source)
            if got:
                meta, b = got
                meta['agent'] = {**_view(r), 'project': project, 'reason': f"{u['name']}님이 정함", 'by': u['name']}
                meta['agent'].pop('id', None); p.put('sources', source, meta, b)
            from gailab_automation.features import overview
            overview.refresh(w.CFG, project, today)
        with connection(db_path) as c:
            c.execute("UPDATE mail_triage SET project=?, status='filed', how='manual', source=? WHERE id=?", (project, source, tid))
        return {'message': f"「{r['subject']}」을 {project}에 넣었어요.", 'source': source}
