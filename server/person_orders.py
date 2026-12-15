"""사람 사이 업무 지시: 내 대표 에이전트와의 대화로 같은 프로젝트에 참여하는 직원에게 일을 맡긴다.

- 보내기: 대화에서 「이봄에게 ○○ 맡겨 줘」 → 대표 에이전트가 work_order_person 으로 미리 보여 주고, 사용자가 보내라고 하면 confirmed=true 로 보낸다.
  받는 사람은 그 프로젝트 참여자(주간보고 구성원·작업 담당)여야 하고, 보내는 사람도 참여자이거나 관리자여야 한다.
- 받기: 받는 사람의 「봄」 동그라미·종 알림·「일봄 대화」 창에 「업무 지시」 토글로 뜨고 대표 에이전트가 대화 안에 정리한다.
  단추: 내가 할게요 / 내 에이전트에게 맡기기(받는 사람 PC의 대표 에이전트가 처리 — 결과는 보낸 사람에게도 간다) / 끝났어요 / 못 해요.
- 답이 바뀌면 보낸 사람에게 알림. 받는 사람의 에이전트가 끝내면 보낸 사람은 결과 요약을 토글과 work_list_orders 로 본다.
- 받는 사람의 PC·AI는 받는 사람이 「내 에이전트에게 맡기기」를 눌렀을 때만 쓴다(보낸 사람이 남의 PC를 돌리지 않는다).
"""
import time

from fastapi import HTTPException, Request

from .automation_tools import CONFIRMED, NOT_YET, PROJECT, tool
from .db import connection
from .security import authenticate

TABLE = ('CREATE TABLE IF NOT EXISTS person_order(id INTEGER PRIMARY KEY, from_id INTEGER, from_name TEXT, to_id INTEGER, to_name TEXT, project TEXT, '
         "title TEXT, request TEXT, due TEXT DEFAULT '', status TEXT DEFAULT 'sent', reply TEXT DEFAULT '', agent_task_id INTEGER, created REAL, updated REAL)")
STATUS = {'sent': '답 기다림', 'accepted': '하는 중', 'delegated': '에이전트가 처리 중', 'done': '끝남', 'declined': '못 함', 'canceled': '취소됨', 'dismissed': '지시 아님'}
# 3.3.0: 메신저에서 찾은 지시(source='messenger', room_id·message_id). 열 더하기만.
EXTRA = (('source', "TEXT DEFAULT ''"), ('room_id', 'INTEGER'), ('message_id', 'INTEGER'))
PREF = 'CREATE TABLE IF NOT EXISTS order_pref(user_id INTEGER PRIMARY KEY, auto_delegate INTEGER DEFAULT 0, updated REAL)'
OPEN = ('sent', 'accepted', 'delegated')
TITLE_MAX, REQUEST_MAX, NOTE_MAX = 80, 4000, 500
RUNTIME = {'rt': None, 'db': None}


def _table(c):
    c.execute(TABLE)
    have = {r[1] for r in c.execute('PRAGMA table_info(person_order)')}
    for name, kind in EXTRA:
        if name not in have: c.execute(f'ALTER TABLE person_order ADD COLUMN {name} {kind}')
    c.execute(PREF)


def pref(c, user_id):
    """받은 사람이 직접 켠 「나에게 온 업무 지시는 바로 처리」."""
    c.execute(PREF)
    r = c.execute('SELECT auto_delegate FROM order_pref WHERE user_id=?', (user_id,)).fetchone()
    return bool(r and r['auto_delegate'])


def set_pref(c, user, on):
    c.execute(PREF)
    c.execute('INSERT INTO order_pref(user_id,auto_delegate,updated) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET auto_delegate=excluded.auto_delegate, updated=excluded.updated',
              (user['id'], int(bool(on)), time.time()))
    c.execute("INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,datetime('now'))", (user['id'], 'order_pref_on' if on else 'order_pref_off', str(user['id'])))
    return {'auto_delegate': bool(on)}


def create(c, from_user, to, project, title, request, due='', source='', room_id=None, message_id=None):
    """지시 한 줄 저장(보내기·메신저가 같이 쓴다). to = users 행(dict)."""
    _table(c)
    if c.execute("SELECT COUNT(*) FROM person_order WHERE from_id=? AND to_id=? AND status IN ('sent','accepted','delegated')", (from_user['id'], to['id'])).fetchone()[0] >= 30:
        raise HTTPException(429, f"{to['name']}님에게 아직 끝나지 않은 지시가 30건이에요.")
    now = time.time()
    oid = c.execute('INSERT INTO person_order(from_id,from_name,to_id,to_name,project,title,request,due,status,created,updated,source,room_id,message_id) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (from_user['id'], from_user['name'], to['id'], to['name'], project or '', title, request, str(due or '')[:20], 'sent', now, now,
                     source, room_id, message_id)).lastrowid
    c.execute("INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,datetime('now'))",
              (from_user['id'], 'person_order_from_chat' if source == 'messenger' else 'person_order_sent', str(oid)))
    return oid


def auto_delegate(db_path, runtime, oid):
    """받은 사람이 「바로 처리」를 켜 두었으면 그 사람 이름으로 내 에이전트에게 맡기기. (맡겼으면 맡긴 일 번호, 아니면 이유)"""
    with connection(db_path) as c:
        _table(c)
        r = c.execute('SELECT * FROM person_order WHERE id=?', (oid,)).fetchone()
        if not r or r['status'] != 'sent' or not pref(c, r['to_id']): return None, ''
        if not r['project']: return None, '프로젝트가 정해지지 않아 바로 처리하지 못했어요. 받은 사람이 프로젝트를 고르면 시작해요.'
        to = c.execute('SELECT * FROM users WHERE id=? AND active=1', (r['to_id'],)).fetchone()
        if not to: return None, ''
        to = dict(to)
    try:
        out = reply(db_path, runtime, to, oid, 'delegate', '바로 처리 설정으로 맡김')
    except HTTPException as e:
        return None, str(e.detail)
    with connection(db_path) as c:
        t = c.execute('SELECT agent_task_id FROM person_order WHERE id=?', (oid,)).fetchone()
    return (t['agent_task_id'] if t else None), out['message']

def participants(c, project):
    """그 프로젝트에 참여하는 직원(활성)."""
    from .mail_triage import my_projects
    return [dict(u) for u in c.execute("SELECT id,name,username,role FROM users WHERE active=1 AND COALESCE(pending,0)=0 ORDER BY name")
            if project in my_projects(c, dict(u))]


def _person(c, project, to):
    people = participants(c, project)
    key = str(to or '').strip().removesuffix('님').strip()
    hit = [p for p in people if key and (p['name'] == key or (p['username'] or '').lower() == key.lower())]
    if len(hit) != 1:
        names = ', '.join(p['name'] for p in people) or '(참여자 없음)'
        raise HTTPException(404, f"「{key}」님은 「{project}」 참여자가 아니에요. 지시할 수 있는 사람: {names}")
    return hit[0]


def _task(c, tid):
    if not tid: return None
    t = c.execute('SELECT status,result,updated FROM agent_tasks WHERE id=?', (tid,)).fetchone()
    return dict(t) if t else None


def view(c, r, user):
    r = dict(r)
    t = _task(c, r['agent_task_id'])
    label = STATUS.get(r['status'], r['status'])
    if r['status'] == 'delegated' and t:
        label = {'done': '에이전트가 끝냄', 'error': '에이전트가 실패함', 'canceled': '에이전트 일 취소됨'}.get(t['status'], label)
    out = {'id': r['id'], 'from': r['from_name'], 'to': r['to_name'], 'project': r['project'], 'title': r['title'], 'request': r['request'],
           'due': r['due'] or '', 'status': r['status'], 'status_label': label, 'reply': r['reply'] or '', 'created': r['created'], 'updated': r['updated'],
           'to_me': r['to_id'] == user['id'], 'from_me': r['from_id'] == user['id'], 'todos': []}
    if t:
        out['task'] = {'status': t['status'], 'result': (t['result'] or '')[:1500]}
    return out


def send(db_path, user, project, to, title, request, due='', confirmed=False):
    title = str(title or '').strip()[:TITLE_MAX]
    request = str(request or '').strip()
    if not request: raise HTTPException(422, '무엇을 해 달라는지 내용을 적어 주세요.')
    if len(request) > REQUEST_MAX: raise HTTPException(422, f'내용은 {REQUEST_MAX}자까지예요.')
    title = title or request.splitlines()[0][:60]
    with connection(db_path) as c:
        _table(c)
        from .mail_triage import my_projects
        if user.get('role') not in ('admin', 'ceo') and project not in my_projects(c, user):   # 관리자·대표는 어느 프로젝트에나 지시할 수 있다
            raise HTTPException(403, f'「{project}」에 참여하는 사람만 그 프로젝트 업무를 지시할 수 있어요.')
        p = _person(c, project, to)
        if p['id'] == user['id']: raise HTTPException(400, '나에게는 지시할 수 없어요. 내 일이면 작업으로 등록하거나 맡겨 두기를 쓰세요.')
        preview = f"{p['name']}님에게 「{project}」 업무 지시: {title}" + (f" (기한 {due})" if due else '')
        if not confirmed:
            return {'status': 'needs_confirmation', 'message': NOT_YET, 'preview': preview, 'request': request}
        oid = create(c, user, p, project, title, request, due)
    msg = f"{p['name']}님에게 보냈어요(#{oid}). {p['name']}님의 「봄」 동그라미·종 알림에 「업무 지시」로 떠요. 답이 오면 알려 드려요."
    task, _ = auto_delegate(db_path, RUNTIME['rt'], oid)
    if task: msg += f" {p['name']}님이 켜 둔 「바로 처리」 설정에 따라 {p['name']}님의 에이전트가 바로 맡았어요."
    return {'status': 'done', 'id': oid, 'message': msg}


def listing(c, user, box='all', limit=30):
    _table(c)
    out = {}
    if box in ('all', 'received'):
        out['received'] = [view(c, r, user) for r in c.execute('SELECT * FROM person_order WHERE to_id=? ORDER BY id DESC LIMIT ?', (user['id'], limit))]
    if box in ('all', 'sent'):
        out['sent'] = [view(c, r, user) for r in c.execute('SELECT * FROM person_order WHERE from_id=? ORDER BY id DESC LIMIT ?', (user['id'], limit))]
    return out


def reply(db_path, runtime, user, oid, action, note='', project=''):
    """받는 사람: accept·delegate·done·decline·dismiss(지시 아님). 보낸 사람: cancel.
    delegate 는 지시에 프로젝트가 없으면(메신저 1:1에서 찾은 지시) project 로 받는다."""
    note = str(note or '').strip()[:NOTE_MAX]
    with connection(db_path) as c:
        _table(c)
        r = c.execute('SELECT * FROM person_order WHERE id=?', (oid,)).fetchone()
        if not r: raise HTTPException(404, '업무 지시를 찾을 수 없어요.')
        r = dict(r)
    if action == 'cancel':
        if r['from_id'] != user['id']: raise HTTPException(403, '보낸 사람만 취소할 수 있어요.')
    elif r['to_id'] != user['id']:
        raise HTTPException(403, '받은 사람만 답할 수 있어요.')
    if r['status'] not in OPEN: raise HTTPException(409, f"이미 「{STATUS.get(r['status'])}」인 지시예요.")
    if action == 'decline' and not note: raise HTTPException(422, '못 하는 이유를 한 줄 적어 주세요.')
    if action == 'dismiss':
        if r['status'] != 'sent': raise HTTPException(409, f"이미 「{STATUS.get(r['status'])}」인 지시라 「지시 아님」으로 닫을 수 없어요.")
        note = note or '지시가 아니에요'
    task_id = r['agent_task_id']
    if action == 'delegate' and not r['project']:
        project = str(project or '').strip()
        if not project: raise HTTPException(422, '어느 프로젝트 일인지 골라 주세요. 맡긴 일은 프로젝트가 있어야 해요.')
        with connection(db_path) as c:
            from .mail_triage import my_projects
            if user.get('role') not in ('admin', 'ceo') and project not in my_projects(c, user):
                raise HTTPException(403, f'「{project}」는 내가 참여하는 프로젝트가 아니에요.')
            c.execute('UPDATE person_order SET project=? WHERE id=?', (project, oid))
        r['project'] = project
    if action == 'delegate':
        from . import agents
        with connection(db_path) as c:
            # 먼저 「맡김」으로 잡는다: 두 번 누르거나 「바로 처리」와 겹쳐도 맡긴 일은 하나만 생긴다
            took = c.execute("UPDATE person_order SET status='delegated',updated=? WHERE id=? AND status IN ('sent','accepted')", (time.time(), oid)).rowcount
            if not took: raise HTTPException(409, '이미 내 에이전트에게 맡긴 지시예요.')
            lead = agents.ensure_lead(c, user)
        text = '\n'.join([f"{r['from_name']}님이 보낸 업무 지시예요. 끝까지 처리하고 결과를 보고해 줘. 결과는 {r['from_name']}님에게도 전해져요.",
                          f"제목: {r['title']}", *([f"기한: {r['due']}"] if r['due'] else []), '내용:', r['request'], *([f'내 메모: {note}'] if note else [])])
        try:
            made = agents.add_task(db_path, runtime, user, {'agent_id': lead['id'], 'project': r['project'], 'title': f"[지시] {r['title']}"[:80], 'request': text})
        except Exception:
            with connection(db_path) as c:   # 맡기지 못했으면 원래 상태로 되돌려 다시 누를 수 있게
                c.execute('UPDATE person_order SET status=? WHERE id=?', (r['status'], oid))
            raise
        task_id = made['id']
    status = {'accept': 'accepted', 'delegate': 'delegated', 'done': 'done', 'decline': 'declined', 'cancel': 'canceled', 'dismiss': 'dismissed'}.get(action)
    if not status: raise HTTPException(400, '할 수 있는 답: accept·delegate·done·decline·dismiss·cancel')
    with connection(db_path) as c:
        c.execute('UPDATE person_order SET status=?,reply=?,agent_task_id=?,updated=? WHERE id=?', (status, note or r['reply'] or '', task_id, time.time(), oid))
        c.execute('INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,datetime(\'now\'))', (user['id'], f'person_order_{action}', str(oid)))
    msg = {'accepted': f"「{r['title']}」을 맡았어요. {r['from_name']}님에게 알렸어요.",
           'delegated': f"내 대표 에이전트에게 맡겼어요(맡긴 일 #{task_id}). 내 PC에서 처리되고, 끝나면 결과가 {r['from_name']}님에게도 가요.",
           'done': f"끝났다고 {r['from_name']}님에게 알렸어요.", 'declined': f"못 한다고 {r['from_name']}님에게 알렸어요.",
           'canceled': f"{r['to_name']}님에게 보낸 지시를 취소했어요.", 'dismissed': f"지시가 아니라고 닫았어요. {r['from_name']}님에게 알렸어요."}[status]
    if r.get('room_id'):   # 메신저에서 온 지시면 그 방의 에이전트 메시지 단추를 바꾼다
        from .messenger import refresh_order_messages
        with connection(db_path) as c:
            refresh_order_messages(c, oid)
    return {'status': status, 'message': msg}


def notice_items(c, user, since):
    """받은 새 지시(답 기다림)·취소된 지시, 내가 보낸 지시의 답·에이전트 결과."""
    _table(c)
    out = []
    for r in c.execute("SELECT * FROM person_order WHERE to_id=? AND ((status='sent' AND created>?) OR (status='canceled' AND updated>?)) ORDER BY id DESC LIMIT 30",
                       (user['id'], since, since)):
        v = view(c, r, user)
        out.append({'kind': 'order', 'label': '업무 지시' if r['status'] == 'sent' else '지시 취소', 'title': r['title'], 'project': r['project'],
                    'at': r['created'] if r['status'] == 'sent' else r['updated'], 'detail': v})
    for r in c.execute("SELECT o.*, t.updated AS t_at, t.status AS t_status FROM person_order o LEFT JOIN agent_tasks t ON t.id=o.agent_task_id "
                       "WHERE o.from_id=? AND ((o.status IN ('accepted','delegated','done','declined','dismissed') AND o.updated>?) OR (t.status IN ('done','error') AND t.updated>?)) "
                       "ORDER BY o.id DESC LIMIT 30", (user['id'], since, since)):
        v = view(c, r, user)
        at = max(r['updated'] or 0, (r['t_at'] or 0) if r['t_status'] in ('done', 'error') else 0)
        out.append({'kind': 'order', 'label': '지시 답', 'title': f"{r['to_name']}님 {v['status_label']} · {r['title']}", 'project': r['project'], 'at': at, 'detail': v})
    return out


# ---------------- 대화 도구 (대표 에이전트·Claude·Codex 연결) ----------------
def _db(ctx):
    db = ctx.services.get('db_path') or RUNTIME['db']
    if not db: raise HTTPException(500, '업무 지시 저장소를 찾지 못했어요.')
    return db


@tool('work_order_person', '같은 프로젝트에 참여하는 다른 직원에게 업무 지시를 보냅니다(사람에게 일 맡기기). 「이봄에게 ○○ 해 달라고 해 줘」에 씁니다. '
      '받는 사람의 알림·대화창에 「업무 지시」로 뜨고, 그 사람이 직접 하거나 자기 대표 에이전트에게 맡깁니다. 처음에는 confirmed 없이 불러 미리보기를 사용자에게 보여 주고, '
      '보내라는 답을 받은 뒤 같은 값에 confirmed=true로 다시 부릅니다. request 에는 받는 사람이 대화를 보지 못해도 알 수 있게 무엇을·언제까지·어떤 형식으로를 빠짐없이 씁니다. '
      '내 팀원 에이전트에게 맡길 일은 이 도구가 아니라 team_delegate 입니다.',
      {'project': PROJECT, 'to': {'type': 'string', 'description': '받는 직원 이름(그 프로젝트 참여자)'},
       'title': {'type': 'string', 'maxLength': TITLE_MAX, 'description': '한 줄 제목'}, 'request': {'type': 'string', 'minLength': 1, 'maxLength': REQUEST_MAX},
       'due': {'type': 'string', 'description': '기한 YYYY-MM-DD (말했을 때만)'}, 'confirmed': CONFIRMED}, ['project', 'to', 'request'], write=True)
def order_person(ctx, a):
    name = ctx.project(a)
    return send(_db(ctx), ctx.user, name, a['to'], a.get('title'), a['request'], a.get('due') or '', a.get('confirmed') is True)


@tool('work_list_orders', '사람 사이 업무 지시를 봅니다: 내가 받은 지시(received)와 내가 보낸 지시(sent)의 상태·답·받은 사람 에이전트의 결과 요약. '
      '「이봄한테 맡긴 거 어떻게 됐어?」, 「나한테 온 지시 뭐 있어?」에 씁니다.',
      {'box': {'type': 'string', 'enum': ['all', 'received', 'sent'], 'description': '기본 all'}})
def list_orders(ctx, a):
    with connection(_db(ctx)) as c:
        return listing(c, ctx.user, a.get('box') or 'all', 20)


@tool('work_order_reply', '내가 받은 업무 지시에 답합니다(사용자가 그렇게 하라고 말했을 때만): accept(내가 할게요)·done(끝났어요)·decline(못 해요, note에 이유)·delegate(내 대표 에이전트에게 맡김 — 내 PC에서 처리, 결과는 보낸 사람에게도 감). '
      '내가 보낸 지시를 거둘 때는 cancel. 답하면 상대에게 알림이 갑니다.',
      {'id': {'type': 'integer'}, 'action': {'type': 'string', 'enum': ['accept', 'done', 'decline', 'delegate', 'dismiss', 'cancel']},
       'project': {'type': 'string', 'description': 'delegate 인데 지시에 프로젝트가 없을 때(메신저 1:1에서 찾은 지시) 사용자가 고른 프로젝트'},
       'note': {'type': 'string', 'maxLength': NOTE_MAX, 'description': '상대에게 남길 한 줄(못 하는 이유·끝낸 결과 등)'}}, ['id', 'action'], write=True)
def order_reply(ctx, a):
    return reply(_db(ctx), ctx.runtime, ctx.user, a['id'], a['action'], a.get('note') or '', a.get('project') or '')


# ---------------- 화면 API ----------------
def mount_person_orders(app, db_path, runtime):
    RUNTIME.update(rt=runtime, db=db_path)

    def me(request: Request):
        with connection(db_path) as c:
            return authenticate(c, request)

    @app.get('/api/orders')
    def orders(request: Request, box: str = 'all'):
        u = me(request)
        with connection(db_path) as c:
            return listing(c, u, box if box in ('all', 'received', 'sent') else 'all')

    @app.get('/api/orders/people')
    def people(request: Request, project: str):
        me(request)
        with connection(db_path) as c:
            return {'people': [{'name': p['name']} for p in participants(c, project)]}

    @app.post('/api/orders/{oid}/reply')
    def answer(oid: int, body: dict, request: Request):
        u = me(request)
        return reply(db_path, runtime, u, oid, str(body.get('action') or ''), body.get('note') or '', body.get('project') or '')

    @app.get('/api/orders/prefs')
    def get_prefs(request: Request):
        u = me(request)
        with connection(db_path) as c:
            return {'auto_delegate': pref(c, u['id'])}

    @app.put('/api/orders/prefs')
    def put_prefs(body: dict, request: Request):
        u = me(request)   # 본인 설정만(남의 PC·AI를 쓰는 결정이라 대화 도구로도 바꾸지 않는다)
        with connection(db_path) as c:
            return set_pref(c, u, body.get('auto_delegate') is True)
