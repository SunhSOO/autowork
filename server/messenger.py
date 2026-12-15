"""직원 메신저: 대화방(프로젝트·1:1·그룹)과 메시지 (3.3.0, docs/integration/messenger.md).

- 방 참여자만 읽고 쓴다. 관리자·대표도 참여자가 아니면 못 본다(사용자 결정 2026-12-15).
- 실시간 알림은 server/messenger_live.py(웹소켓·폴링), 업무 지시 찾기는 server/messenger_agent.py.
- async 처리기에서 DB를 잡지 않으려고 화면 API는 모두 보통(def) 처리기다.
"""
import json
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from .automation_tools import CONFIRMED, NOT_YET, tool
from .db import connection
from .security import authenticate
from . import messenger_live as live

TABLES = """
CREATE TABLE IF NOT EXISTS msg_rooms(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT DEFAULT '', project TEXT DEFAULT '',
  work INTEGER DEFAULT 0, work_from INTEGER DEFAULT 0, dm_key TEXT UNIQUE, created_by INTEGER, created REAL, last_id INTEGER DEFAULT 0, last_at REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS msg_members(room_id INTEGER, user_id INTEGER, joined REAL, last_read INTEGER DEFAULT 0, left INTEGER DEFAULT 0,
  PRIMARY KEY(room_id, user_id));
CREATE TABLE IF NOT EXISTS msg_messages(id INTEGER PRIMARY KEY, room_id INTEGER NOT NULL, user_id INTEGER DEFAULT 0, name TEXT DEFAULT '',
  body TEXT DEFAULT '', kind TEXT DEFAULT 'text', client_id TEXT DEFAULT '', meta TEXT DEFAULT '', created REAL, deleted INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS msg_messages_room ON msg_messages(room_id, id);
CREATE INDEX IF NOT EXISTS msg_members_user ON msg_members(user_id, left);
CREATE TABLE IF NOT EXISTS msg_scan(message_id INTEGER PRIMARY KEY, status TEXT, note TEXT DEFAULT '', updated REAL);
"""
BODY_MAX, NAME_MAX, PAGE, RATE = 4000, 40, 60, 60
KIND_LABEL = {'project': '프로젝트', 'dm': '1:1', 'group': '그룹'}
AGENT_NAME = '일봄 에이전트'
RUNTIME = {'rt': None, 'db': None}
_SENT = defaultdict(deque)          # 사람마다 최근 1분 보낸 시각(속도 제한)
_DELETED = {'at': 0.0, 'names': set()}


def ensure(c):
    c.executescript(TABLES)


def _people(c):
    return [dict(u) for u in c.execute("SELECT id,name,username,team,rank,role FROM users WHERE active=1 AND COALESCE(pending,0)=0 ORDER BY name")]


def _deleted_projects():
    """일봄에서 지운 프로젝트 이름(그 대화방은 목록에서 뺀다). 1분 기억."""
    rt = RUNTIME['rt']
    if rt is None: return set()
    if time.time() - _DELETED['at'] < 60: return _DELETED['names']
    try:
        w = rt.activate()
        names = w.core.deleted_project_names(w.core.load_config(rt.root / 'config/config.yaml'))
    except Exception:
        names = set()
    _DELETED.update(at=time.time(), names=set(names))
    return _DELETED['names']


# ---------------- 방과 참여자 ----------------
def _add_member(c, room_id, user_id):
    c.execute('INSERT INTO msg_members(room_id,user_id,joined,last_read,left) VALUES(?,?,?,0,0) '
              'ON CONFLICT(room_id,user_id) DO UPDATE SET left=0', (room_id, user_id, time.time()))


def project_room(c, project):
    r = c.execute("SELECT * FROM msg_rooms WHERE kind='project' AND project=?", (project,)).fetchone()
    if r: return dict(r)
    rid = c.execute("INSERT INTO msg_rooms(kind,name,project,work,work_from,created,last_at) VALUES('project',?,?,1,0,?,?)",
                    (project, project, time.time(), time.time())).lastrowid
    return dict(c.execute('SELECT * FROM msg_rooms WHERE id=?', (rid,)).fetchone())


def sync_project_room(c, room):
    """프로젝트 방 참여자 = 지금 그 프로젝트 참여자. 빠진 사람은 나감으로."""
    from .person_orders import participants
    want = {p['id'] for p in participants(c, room['project'])}
    have = {r['user_id']: r['left'] for r in c.execute('SELECT user_id,left FROM msg_members WHERE room_id=?', (room['id'],))}
    for uid in want:
        if uid not in have or have[uid]: _add_member(c, room['id'], uid)
    for uid, left in have.items():
        if uid not in want and not left: c.execute('UPDATE msg_members SET left=1 WHERE room_id=? AND user_id=?', (room['id'], uid))


def sync_projects(c, user):
    """내 프로젝트 방을 맞추고, 더는 참여하지 않는 프로젝트 방에서는 나를 뺀다(지운 프로젝트 방은 읽기 전용으로 남김)."""
    from .mail_triage import my_projects
    gone = _deleted_projects()
    mine = {n for n in my_projects(c, user) if n}
    for name in sorted(mine - gone):
        sync_project_room(c, project_room(c, name))
    for r in c.execute("SELECT r.id, r.project FROM msg_rooms r JOIN msg_members m ON m.room_id=r.id AND m.user_id=? AND m.left=0 "
                       "WHERE r.kind='project'", (user['id'],)).fetchall():
        if r['project'] not in mine and r['project'] not in gone:
            c.execute('UPDATE msg_members SET left=1 WHERE room_id=? AND user_id=?', (r['id'], user['id']))


def warm():
    """파일을 읽는 기억(지운 프로젝트·작업 담당)을 DB 거래를 열기 *전에* 채운다. 거래 안에서 파일을 읽으면 그동안 다른 쓰기가 모두 기다린다."""
    _deleted_projects()
    try:
        from .mail_triage import _task_owners
        _task_owners()
    except Exception:
        pass


def members_of(c, room_id):
    return [r['user_id'] for r in c.execute('SELECT user_id FROM msg_members WHERE room_id=? AND left=0', (room_id,))]


def member_room(c, room_id, user):
    """참여자면 방을, 아니면 403(관리자·대표도). 프로젝트 방은 참여자를 먼저 맞춘다."""
    r = c.execute('SELECT * FROM msg_rooms WHERE id=?', (room_id,)).fetchone()
    if not r: raise HTTPException(404, '대화방을 찾을 수 없어요.')
    r = dict(r)
    if r['kind'] == 'project': sync_project_room(c, r)
    m = c.execute('SELECT * FROM msg_members WHERE room_id=? AND user_id=? AND left=0', (room_id, user['id'])).fetchone()
    if not m: raise HTTPException(403, '이 대화방 참여자만 볼 수 있어요.')
    return r, dict(m)


def _names(c, ids):
    if not ids: return {}
    q = ','.join('?' * len(ids))
    return {r['id']: r['name'] for r in c.execute(f'SELECT id,name FROM users WHERE id IN ({q})', list(ids))}


def room_view(c, r, user, with_members=False):
    mids = members_of(c, r['id'])
    names = _names(c, mids)
    me = c.execute('SELECT last_read FROM msg_members WHERE room_id=? AND user_id=?', (r['id'], user['id'])).fetchone()
    last_read = me['last_read'] if me else 0
    unread = c.execute("SELECT COUNT(*) FROM msg_messages WHERE room_id=? AND id>? AND user_id<>? AND deleted=0 AND kind IN ('text','agent')",
                       (r['id'], last_read, user['id'])).fetchone()[0]
    name = r['name']
    if r['kind'] == 'dm':
        other = [names[i] for i in mids if i != user['id'] and i in names]
        name = other[0] if other else '(나간 사람)'
    last = c.execute("SELECT user_id,name,body,kind,deleted FROM msg_messages WHERE room_id=? AND kind IN ('text','agent') ORDER BY id DESC LIMIT 1",
                     (r['id'],)).fetchone()
    out = {'id': r['id'], 'kind': r['kind'], 'kind_label': KIND_LABEL.get(r['kind'], ''), 'name': name, 'project': r['project'] or '',
           'work': bool(r['work']), 'unread': unread, 'last_read': last_read, 'last_id': r['last_id'] or 0, 'last_at': r['last_at'] or r['created'] or 0,
           'member_count': len(mids),
           'last': ({'name': last['name'], 'text': '삭제된 메시지예요' if last['deleted'] else last['body'][:80], 'mine': last['user_id'] == user['id']} if last else None)}
    if with_members:
        out['members'] = [{'id': i, 'name': names.get(i, ''), 'me': i == user['id']} for i in mids]
        out['reads'] = {str(x['user_id']): x['last_read'] for x in c.execute('SELECT user_id,last_read FROM msg_members WHERE room_id=? AND left=0', (r['id'],))}
    return out


def my_rooms(c, user):
    sync_projects(c, user)
    gone = _deleted_projects()
    rows = c.execute('SELECT r.* FROM msg_rooms r JOIN msg_members m ON m.room_id=r.id WHERE m.user_id=? AND m.left=0 ORDER BY r.last_at DESC, r.id DESC',
                     (user['id'],)).fetchall()
    return [room_view(c, dict(r), user) for r in rows if not (r['kind'] == 'project' and r['project'] in gone)]


def create_room(c, user, body):
    kind = body.get('kind')
    people = {p['id']: p for p in _people(c)}
    if kind == 'dm':
        other = body.get('user_id')
        if other not in people or other == user['id']: raise HTTPException(422, '대화할 직원을 골라 주세요.')
        key = ':'.join(str(x) for x in sorted((user['id'], other)))
        r = c.execute('SELECT * FROM msg_rooms WHERE dm_key=?', (key,)).fetchone()
        if r:
            for uid in (user['id'], other): _add_member(c, r['id'], uid)
            return dict(r), False
        rid = c.execute("INSERT INTO msg_rooms(kind,name,dm_key,created_by,created,last_at) VALUES('dm','',?,?,?,?)",
                        (key, user['id'], time.time(), time.time())).lastrowid
        for uid in (user['id'], other): _add_member(c, rid, uid)
    elif kind == 'group':
        name = str(body.get('name') or '').strip()[:NAME_MAX]
        ids = {i for i in (body.get('user_ids') or []) if i in people and i != user['id']}
        if not name: raise HTTPException(422, '대화방 이름을 적어 주세요.')
        if len(ids) < 2: raise HTTPException(422, '그룹 대화는 나 말고 두 사람 이상 골라 주세요. 한 사람이면 1:1 대화를 쓰세요.')
        if len(ids) > 50: raise HTTPException(422, '한 방에 50명까지예요.')
        rid = c.execute("INSERT INTO msg_rooms(kind,name,created_by,created,last_at) VALUES('group',?,?,?,?)",
                        (name, user['id'], time.time(), time.time())).lastrowid
        for uid in {user['id'], *ids}: _add_member(c, rid, uid)
    else:
        raise HTTPException(422, '대화 종류는 1:1이나 그룹이에요. 프로젝트 대화방은 저절로 생겨요.')
    c.execute("INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,datetime('now'))", (user['id'], 'msg_room_created', str(rid)))
    return dict(c.execute('SELECT * FROM msg_rooms WHERE id=?', (rid,)).fetchone()), True


# ---------------- 메시지 ----------------
def message_view(m, user, reads=None, orders=None):
    m = dict(m)
    meta = {}
    if m.get('meta'):
        try: meta = json.loads(m['meta'])
        except ValueError: meta = {}
    out = {'id': m['id'], 'room': m['room_id'], 'user_id': m['user_id'], 'name': m['name'], 'kind': m['kind'],
           'body': '' if m['deleted'] else m['body'], 'deleted': bool(m['deleted']), 'created': m['created'], 'mine': m['user_id'] == user['id']}
    if out['mine'] and reads is not None and m['kind'] == 'text':
        out['unread'] = sum(1 for uid, lr in reads.items() if int(uid) != user['id'] and lr < m['id'])
    if meta.get('order_id') and orders is not None:
        o = orders.get(meta['order_id'])
        if o: out['order'] = {**o, 'to_me': o['to_id'] == user['id'], 'from_me': o['from_id'] == user['id']}
    return out


def _orders(c, msgs):
    ids = set()
    for m in msgs:
        if m['kind'] == 'agent' and m['meta']:
            try: ids.add(json.loads(m['meta']).get('order_id'))
            except ValueError: pass
    ids.discard(None)
    if not ids: return {}
    from .person_orders import STATUS, _table
    _table(c)
    q = ','.join('?' * len(ids))
    return {r['id']: {'id': r['id'], 'status': r['status'], 'status_label': STATUS.get(r['status'], r['status']), 'title': r['title'],
                      'to_id': r['to_id'], 'from_id': r['from_id'], 'to': r['to_name'], 'project': r['project'] or '', 'task_id': r['agent_task_id']}
            for r in c.execute(f'SELECT * FROM person_order WHERE id IN ({q})', list(ids))}


def messages(c, room_id, user, before=None, after=None, limit=PAGE):
    reads = {str(x['user_id']): x['last_read'] for x in c.execute('SELECT user_id,last_read FROM msg_members WHERE room_id=? AND left=0', (room_id,))}
    if after is not None:
        rows = c.execute('SELECT * FROM msg_messages WHERE room_id=? AND id>? ORDER BY id LIMIT ?', (room_id, after, limit)).fetchall()
    else:
        rows = c.execute('SELECT * FROM msg_messages WHERE room_id=? AND id<? ORDER BY id DESC LIMIT ?', (room_id, before or 2**62, limit)).fetchall()[::-1]
    orders = _orders(c, rows)
    return [message_view(m, user, reads, orders) for m in rows]


def _rate(user):
    q, now = _SENT[user['id']], time.time()
    while q and q[0] < now - 60: q.popleft()
    if len(q) >= RATE: raise HTTPException(429, '1분에 60개까지 보낼 수 있어요. 잠시 뒤에 보내 주세요.')
    q.append(now)


def post(c, room, user, body, kind='text', meta=None, client_id=''):
    """메시지 한 줄 저장. 사람 글(text)·에이전트(agent)·안내(system). (메시지 dict, 새로 저장했는지)"""
    body = str(body or '').strip()
    if kind == 'text':
        if not body: raise HTTPException(422, '보낼 글을 적어 주세요.')
        if len(body) > BODY_MAX: raise HTTPException(422, f'한 번에 {BODY_MAX:,}자까지 보낼 수 있어요.')
        client_id = str(client_id or '')[:40]
        if client_id:
            old = c.execute('SELECT * FROM msg_messages WHERE room_id=? AND user_id=? AND client_id=?', (room['id'], user['id'], client_id)).fetchone()
            if old: return dict(old), False
    uid, name = (user['id'], user['name']) if kind == 'text' else (0, AGENT_NAME if kind == 'agent' else '')
    if room.get('kind') == 'project' and kind != 'text':
        sync_project_room(c, room)   # 에이전트·안내 글은 member_room을 거치지 않으니, 보내기 전에 지금 참여자로 맞춘다
    now = time.time()
    mid = c.execute('INSERT INTO msg_messages(room_id,user_id,name,body,kind,client_id,meta,created) VALUES(?,?,?,?,?,?,?,?)',
                    (room['id'], uid, name, body, kind, client_id or '', json.dumps(meta, ensure_ascii=False) if meta else '', now)).lastrowid
    c.execute('UPDATE msg_rooms SET last_id=?, last_at=? WHERE id=?', (mid, now, room['id']))
    if kind == 'text':   # 내가 쓴 글은 읽은 것
        c.execute('UPDATE msg_members SET last_read=? WHERE room_id=? AND user_id=? AND last_read<?', (mid, room['id'], user['id'], mid))
    return dict(c.execute('SELECT * FROM msg_messages WHERE id=?', (mid,)).fetchone()), True


def broadcast(c, room_id, row):
    """방 참여자마다 자기 기준(내 글인지·안 읽은 수)으로 메시지를 보낸다."""
    ids = members_of(c, room_id)
    orders = _orders(c, [row])
    reads = {str(x['user_id']): x['last_read'] for x in c.execute('SELECT user_id,last_read FROM msg_members WHERE room_id=? AND left=0', (room_id,))}
    for uid in ids:
        live.publish([uid], {'t': 'msg', 'room': room_id, 'message': message_view(row, {'id': uid}, reads, orders)})


def refresh_order_messages(c, order_id):
    """업무 지시 상태가 바뀌면 그 지시를 단 에이전트 메시지를 다시 보낸다(단추가 바뀌게)."""
    for row in c.execute("SELECT * FROM msg_messages WHERE kind='agent' AND meta LIKE '%order_id%'").fetchall():
        try:
            if json.loads(row['meta']).get('order_id') != int(order_id): continue
        except ValueError:
            continue
        ids = members_of(c, row['room_id'])
        orders = _orders(c, [row])
        for uid in ids:
            live.publish([uid], {'t': 'msg_update', 'room': row['room_id'], 'message': message_view(row, {'id': uid}, None, orders)})


def send(db_path, user, room_id, body, client_id=''):
    warm()
    with connection(db_path) as c:
        ensure(c)
        room, _ = member_room(c, room_id, user)
        if room['kind'] == 'project' and room['project'] in _deleted_projects():
            raise HTTPException(409, '지운 프로젝트의 대화방이라 읽기만 할 수 있어요.')
        _rate(user)
        row, new = post(c, room, user, body, client_id=client_id)
        if new: broadcast(c, room['id'], row)
        work = bool(room['work']) and new
        view = message_view(row, user)
    if work:
        from . import messenger_agent
        messenger_agent.enqueue(room['id'])
    return view


def mark_read(c, room_id, user, last_read):
    room, m = member_room(c, room_id, user)
    try:
        last = min(int(last_read or 0), room['last_id'] or 0)
    except (TypeError, ValueError):
        raise HTTPException(422, '읽은 위치는 숫자여야 해요.')
    if last > m['last_read']:
        c.execute('UPDATE msg_members SET last_read=? WHERE room_id=? AND user_id=?', (last, room_id, user['id']))
        live.publish(members_of(c, room_id), {'t': 'read', 'room': room_id, 'user': user['id'], 'last_read': last})
    return {'last_read': max(last, m['last_read'])}


def set_work(c, room, user, on):
    on = bool(on)
    if bool(room['work']) == on: return
    c.execute('UPDATE msg_rooms SET work=?, work_from=? WHERE id=?', (int(on), (room['last_id'] or 0) + 1 if on else room['work_from'], room['id']))
    text = (f"{user['name']}님이 업무 대화를 켰어요. 이제부터 에이전트(회사 AI)가 이 방에서 업무 지시를 찾아 받은 사람에게 알려요."
            if on else f"{user['name']}님이 업무 대화를 껐어요. 에이전트가 이 방의 메시지를 읽지 않아요.")
    row, _ = post(c, room, user, text, kind='system')
    c.execute("INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,datetime('now'))", (user['id'], 'msg_work_on' if on else 'msg_work_off', str(room['id'])))
    broadcast(c, room['id'], row)


def updates(c, user, after):
    """폴링(웹소켓이 막혔을 때): 내 방의 새 메시지와 방 목록."""
    rows = c.execute('SELECT g.* FROM msg_messages g JOIN msg_members m ON m.room_id=g.room_id AND m.user_id=? AND m.left=0 '
                     'WHERE g.id>? ORDER BY g.id LIMIT 300', (user['id'], int(after or 0))).fetchall()
    by_room = defaultdict(list)
    for r in rows: by_room[r['room_id']].append(r)
    out = []
    for rid, rs in by_room.items():
        reads = {str(x['user_id']): x['last_read'] for x in c.execute('SELECT user_id,last_read FROM msg_members WHERE room_id=? AND left=0', (rid,))}
        orders = _orders(c, rs)
        out += [message_view(m, user, reads, orders) for m in rs]
    out.sort(key=lambda m: m['id'])
    return {'messages': out, 'rooms': my_rooms(c, user), 'last_id': max([after or 0] + [m['id'] for m in out])}


def notice_items(c, user, since):
    """종 알림·「봄」 동그라미: 내 방에 새로 온 메시지(방마다 마지막 하나)."""
    ensure(c)
    out = {}
    for r in c.execute("SELECT g.*, r.kind AS rkind, r.name AS rname, r.project AS rproject FROM msg_messages g "
                       "JOIN msg_members m ON m.room_id=g.room_id AND m.user_id=? AND m.left=0 JOIN msg_rooms r ON r.id=g.room_id "
                       "WHERE g.created>? AND g.user_id<>? AND g.deleted=0 AND g.kind IN ('text','agent') AND g.id>m.last_read ORDER BY g.id",
                       (user['id'], since, user['id'])):
        room = r['rname'] if r['rkind'] != 'dm' else '1:1'
        out[r['room_id']] = {'kind': 'messenger', 'label': '메신저', 'title': f"{r['name']} · {r['body'][:40]}", 'project': room, 'at': r['created'],
                             'room': r['room_id']}
    return list(out.values())


# ---------------- 대화 도구 ----------------
def _db(ctx):
    db = ctx.services.get('db_path') or RUNTIME['db']
    if not db: raise HTTPException(500, '메신저 저장소를 찾지 못했어요.')
    return db


@tool('work_list_chat_rooms', '직원 메신저에서 내가 들어가 있는 대화방(프로젝트·1:1·그룹)과 안 읽은 메시지 수, 마지막으로 쓴 사람·시각을 봅니다. '
      '「메신저 안 읽은 거 있어?」에 씁니다. 메시지 내용은 회사 AI만 읽기로 해서 이 도구는 내용을 주지 않습니다 — 내용은 메신저 화면에서 직접 보라고 안내하세요.')
def tool_rooms(ctx, a):
    with connection(_db(ctx)) as c:
        ensure(c)
        rooms = my_rooms(c, ctx.user)
    return {'rooms': [{'id': r['id'], 'name': r['name'], 'kind': r['kind_label'], 'work': r['work'], 'unread': r['unread'],
                       'last_by': (r['last'] or {}).get('name', ''), 'last_at': time.strftime('%Y-%m-%d %H:%M', time.localtime(r['last_at']))} for r in rooms],
            'screen': 'ilbom:messenger'}


@tool('work_send_chat_message', '직원 메신저 대화방에 내 이름으로 글을 보냅니다. room 은 대화방 번호나 방 이름, 1:1이면 상대 직원 이름. '
      '처음에는 confirmed 없이 불러 미리보기를 사용자에게 보여 주고, 보내라는 답을 받은 뒤 같은 값에 confirmed=true로 다시 부릅니다. '
      '일을 맡기는 것이면 work_order_person 을 쓰세요.',
      {'room': {'type': 'string', 'minLength': 1, 'maxLength': 80}, 'text': {'type': 'string', 'minLength': 1, 'maxLength': BODY_MAX}, 'confirmed': CONFIRMED},
      ['room', 'text'], write=True)
def tool_send(ctx, a):
    key = str(a['room']).strip()
    with connection(_db(ctx)) as c:
        ensure(c)
        rooms = my_rooms(c, ctx.user)
        hit = [r for r in rooms if str(r['id']) == key or r['name'] == key]
        if not hit:
            p = [x for x in _people(c) if x['name'] == key.removesuffix('님') and x['id'] != ctx.user['id']]
            if len(p) == 1:
                room, _ = create_room(c, ctx.user, {'kind': 'dm', 'user_id': p[0]['id']}) if a.get('confirmed') is True else ({'id': 0}, False)
                hit = [{'id': room['id'], 'name': p[0]['name'], 'kind_label': '1:1'}]
        if len(hit) != 1:
            raise HTTPException(404, f"「{key}」 대화방을 찾지 못했어요. 내 대화방: " + ', '.join(r['name'] for r in rooms[:20]))
    room = hit[0]
    if a.get('confirmed') is not True:
        return {'status': 'needs_confirmation', 'message': NOT_YET, 'preview': f"메신저 「{room['name']}」({room['kind_label']})에 보낼 글", 'text': a['text']}
    m = send(_db(ctx), ctx.user, room['id'], a['text'], client_id=f"tool-{time.time():.3f}")
    return {'status': 'done', 'message': f"「{room['name']}」에 보냈어요.", 'id': m['id']}


# ---------------- 화면 API ----------------
def mount_messenger(app, db_path, runtime):
    RUNTIME.update(rt=runtime, db=db_path)
    with connection(db_path) as c: ensure(c)

    def me(request):
        warm()
        with connection(db_path) as c:
            return authenticate(c, request)

    @app.get('/api/messenger/rooms')
    def rooms(request: Request):
        u = me(request)
        from . import local_ai
        from .person_orders import pref
        warm()
        with connection(db_path) as c:
            return {'rooms': my_rooms(c, u), 'me': {'id': u['id'], 'name': u['name']}, 'auto_delegate': pref(c, u['id']), 'ai': local_ai.enabled()}

    @app.post('/api/messenger/rooms')
    def new_room(body: dict, request: Request):
        u = me(request)
        warm()
        with connection(db_path) as c:
            room, made = create_room(c, u, body)
            view = room_view(c, room, u, True)
            if made: live.publish(members_of(c, room['id']), {'t': 'room', 'room': {'id': room['id']}})
        return view

    @app.get('/api/messenger/rooms/{rid}')
    def open_room(rid: int, request: Request, before: int | None = None):
        u = me(request)
        warm()
        with connection(db_path) as c:
            room, _ = member_room(c, rid, u)
            view = room_view(c, room, u, True)
            view['messages'] = messages(c, rid, u, before=before)
            view['readonly'] = room['kind'] == 'project' and room['project'] in _deleted_projects()
            return view

    @app.patch('/api/messenger/rooms/{rid}')
    def edit_room(rid: int, body: dict, request: Request):
        u = me(request)
        warm()
        with connection(db_path) as c:
            room, _ = member_room(c, rid, u)
            if 'name' in body:
                if room['kind'] != 'group': raise HTTPException(409, '그룹 대화방만 이름을 바꿀 수 있어요.')
                name = str(body.get('name') or '').strip()[:NAME_MAX]
                if not name: raise HTTPException(422, '대화방 이름을 적어 주세요.')
                c.execute('UPDATE msg_rooms SET name=? WHERE id=?', (name, rid))
            if 'work' in body:
                set_work(c, room, u, body.get('work'))
            room = dict(c.execute('SELECT * FROM msg_rooms WHERE id=?', (rid,)).fetchone())
            live.publish(members_of(c, rid), {'t': 'room', 'room': {'id': rid}})
            return room_view(c, room, u, True)

    @app.post('/api/messenger/rooms/{rid}/members')
    def add_members(rid: int, body: dict, request: Request):
        u = me(request)
        warm()
        with connection(db_path) as c:
            room, _ = member_room(c, rid, u)
            if room['kind'] != 'group': raise HTTPException(409, '그룹 대화방에만 사람을 더할 수 있어요.')
            people = {p['id']: p for p in _people(c)}
            ids = [i for i in (body.get('user_ids') or []) if i in people]
            if not ids: raise HTTPException(422, '더할 직원을 골라 주세요.')
            if len(set(members_of(c, rid)) | set(ids)) > 50: raise HTTPException(422, '한 방에 50명까지예요.')
            for i in ids: _add_member(c, rid, i)
            row, _ = post(c, room, u, f"{u['name']}님이 {', '.join(people[i]['name'] for i in ids)}님을 초대했어요.", kind='system')
            c.execute("INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,datetime('now'))", (u['id'], 'msg_member_added', f'{rid}:{ids}'))
            broadcast(c, rid, row)
            live.publish(members_of(c, rid), {'t': 'room', 'room': {'id': rid}})
            return room_view(c, room, u, True)

    @app.post('/api/messenger/rooms/{rid}/leave')
    def leave(rid: int, request: Request):
        u = me(request)
        warm()
        with connection(db_path) as c:
            room, _ = member_room(c, rid, u)
            if room['kind'] != 'group': raise HTTPException(409, '프로젝트·1:1 대화방은 나갈 수 없어요. 알림이 싫으면 읽음으로 두세요.')
            c.execute('UPDATE msg_members SET left=1 WHERE room_id=? AND user_id=?', (rid, u['id']))
            row, _ = post(c, room, u, f"{u['name']}님이 나갔어요.", kind='system')
            broadcast(c, rid, row)
            live.publish(members_of(c, rid) + [u['id']], {'t': 'room', 'room': {'id': rid}})
        return {'ok': True}

    @app.post('/api/messenger/rooms/{rid}/messages')
    def send_message(rid: int, body: dict, request: Request):
        u = me(request)
        return send(db_path, u, rid, body.get('body'), body.get('client_id') or '')

    @app.post('/api/messenger/rooms/{rid}/read')
    def read(rid: int, body: dict, request: Request):
        u = me(request)
        warm()
        with connection(db_path) as c:
            return mark_read(c, rid, u, body.get('last_read'))

    @app.delete('/api/messenger/messages/{mid}')
    def delete_message(mid: int, request: Request):
        u = me(request)
        warm()
        with connection(db_path) as c:
            m = c.execute('SELECT * FROM msg_messages WHERE id=?', (mid,)).fetchone()
            if not m: raise HTTPException(404, '메시지를 찾을 수 없어요.')
            member_room(c, m['room_id'], u)
            if m['user_id'] != u['id'] or m['kind'] != 'text': raise HTTPException(403, '내가 쓴 메시지만 지울 수 있어요.')
            c.execute('UPDATE msg_messages SET deleted=1 WHERE id=?', (mid,))
            row = c.execute('SELECT * FROM msg_messages WHERE id=?', (mid,)).fetchone()
            for uid in members_of(c, m['room_id']):
                live.publish([uid], {'t': 'msg_update', 'room': m['room_id'], 'message': message_view(row, {'id': uid})})
        return {'ok': True}

    @app.post('/api/messenger/messages/{mid}/order')
    def to_order(mid: int, body: dict, request: Request):
        u = me(request)
        from . import messenger_agent
        return messenger_agent.order_from_message(db_path, runtime, u, mid, body)

    @app.get('/api/messenger/updates')
    def poll(request: Request, after: int = 0):
        u = me(request)
        warm()
        with connection(db_path) as c:
            return updates(c, u, after)

    @app.get('/api/messenger/people')
    def people(request: Request):
        u = me(request)
        warm()
        with connection(db_path) as c:
            return {'people': [{'id': p['id'], 'name': p['name'], 'team': p['team'] or '', 'rank': p['rank'] or ''} for p in _people(c) if p['id'] != u['id']]}

    live.mount(app, db_path)
