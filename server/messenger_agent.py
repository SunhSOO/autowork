"""업무 대화 에이전트: 「업무 대화」 방의 메시지를 회사 AI가 읽고 업무 지시를 찾는다 (3.3.0, docs/integration/messenger.md 5장).

- 회사 AI는 사내 서버(올라마)라 메시지가 회사 밖으로 나가지 않는다. 직원 PC의 AI에는 지시 제목·내용만 간다(받은 사람이 맡길 때).
- 찾은 지시는 person_order(source='messenger')로 만들어 기존 업무 지시 흐름(알림·토글·답·결과)을 그대로 쓴다.
- 받은 사람의 PC·AI는 받은 사람이 「내 에이전트에게 맡기기」를 누르거나 스스로 켠 「바로 처리」 설정이 있을 때만 움직인다(CLAUDE.md 6장).
- 한 번에 하나씩(스레드 하나). 같은 방에 연달아 오면 마지막 메시지 뒤 5초 조용할 때(길어도 20초) 한꺼번에 읽는다.
"""
import json
import logging
import re
import threading
import time
import urllib.request

from fastapi import HTTPException

from .db import connection

LOG = logging.getLogger('weeknote.messenger')
QUIET, LONGEST, CONTEXT, BATCH = 5.0, 20.0, 8, 20
SYNC = {'on': False}          # 시험: 기다리지 않고 바로 처리
_PENDING = {}                 # room_id -> [처음 온 시각, 마지막 온 시각]
_COND = threading.Condition()
_WORKER = {'thread': None}
DATE = re.compile(r'\d{4}-\d{2}-\d{2}')

PROMPT = """너는 회사 메신저의 업무 대화를 읽는 비서야. 새 메시지 중에서 **말한 사람이 이 방의 다른 사람에게 일을 맡기는 업무 지시**만 찾아.
지시가 아닌 것: 잡담·인사, 질문(「~했어요?」), 일정·정보 공유, 「제가 할게요」처럼 스스로 맡는 말, 이미 끝난 일 이야기, 방에 없는 사람에게 하라는 말 전하기.
확신이 없으면 넣지 마(사람이 직접 「업무 지시로 보내기」를 할 수 있어).
받는 사람(to)은 아래 참여자 이름 중 하나로 정확히 적고, 말한 사람 본인이면 안 돼. 「다들」「모두」처럼 여러 명이면 이름마다 한 건씩.
request 는 받는 사람이 이 대화를 보지 않아도 알 수 있게 무엇을·언제까지·어떤 형식으로를 해요체로 적어. due 는 말했을 때만 YYYY-MM-DD(아래 달력 기준), 아니면 빈칸.
project 는 아래 「고를 수 있는 프로젝트」 중 하나이거나 빈칸. 없으면 orders 를 빈 목록으로.
JSON 하나만: {{"orders":[{{"message_id":번호,"to":"이름","title":"한 줄 제목","request":"...","due":"","project":""}}]}}

오늘: {today}
{calendar}
방: {room} ({kind}){project_line}
참여자: {members}
고를 수 있는 프로젝트(받는 사람별): {choices}

앞 대화(참고만):
{context}

새 메시지(여기서만 찾기):
{new}"""


def enqueue(room_id):
    if SYNC['on']:
        process(room_id); return
    now = time.time()
    with _COND:
        first = _PENDING.get(room_id, [now, now])[0]
        _PENDING[room_id] = [first, now]
        if not (_WORKER['thread'] and _WORKER['thread'].is_alive()):
            _WORKER['thread'] = threading.Thread(target=_loop, name='messenger-agent', daemon=True)
            _WORKER['thread'].start()
        _COND.notify()


def _loop():
    while True:
        with _COND:
            while True:
                now = time.time()
                ready = [r for r, (first, last) in _PENDING.items() if now - last >= QUIET or now - first >= LONGEST]
                if ready:
                    room = ready[0]; _PENDING.pop(room); break
                _COND.wait(timeout=1.0 if _PENDING else 30.0)
        try:
            process(room)
        except Exception:
            LOG.exception('messenger agent failed for room %s', room)


# ---------------- 회사 AI ----------------
def ask_ai(prompt):
    """회사 AI에게 묻고 JSON을 받는다. 시험에서는 이 함수를 바꿔 끼운다."""
    from . import local_ai
    body = {'model': local_ai.default_model(), 'messages': [{'role': 'user', 'content': prompt}], 'stream': False, 'think': False,
            'format': 'json', 'keep_alive': '30m', 'options': {'temperature': 0.1}}
    req = urllib.request.Request(local_ai.url() + '/api/chat', json.dumps(body, ensure_ascii=False).encode(), {'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=180) as r:
        text = (json.load(r).get('message') or {}).get('content') or ''
    return json.loads(text)


def ai_ready():
    from . import local_ai
    try:
        return local_ai.enabled() and local_ai.available()
    except Exception:
        return False


def _choices(c, room, speaker, people):
    """받는 사람 후보마다 고를 수 있는 프로젝트(말한 사람이 지시할 수 있고 받는 사람이 참여하는 것)."""
    if room['kind'] == 'project': return {p['name']: [room['project']] for p in people if p['id'] != speaker['id']}
    from .mail_triage import my_projects
    mine = None if speaker.get('role') in ('admin', 'ceo') else my_projects(c, speaker)
    out = {}
    for p in people:
        if p['id'] == speaker['id']: continue
        theirs = my_projects(c, p)
        out[p['name']] = sorted(theirs if mine is None else (theirs & mine))
    return out


def _line(m):
    return f"#{m['id']} {time.strftime('%m-%d %H:%M', time.localtime(m['created']))} {m['name']}: {m['body'][:1500]}"


def process(room_id):
    """그 방에서 아직 안 읽은 업무 대화 메시지를 읽고 지시를 만든다."""
    from . import messenger as M
    from .person_orders import _table
    db = M.RUNTIME['db']
    M.warm()
    with connection(db) as c:
        M.ensure(c); _table(c)
        room = c.execute('SELECT * FROM msg_rooms WHERE id=?', (room_id,)).fetchone()
        if not room or not room['work']: return
        room = dict(room)
        new = [dict(m) for m in c.execute(
            "SELECT * FROM msg_messages WHERE room_id=? AND kind='text' AND deleted=0 AND id>=? AND id NOT IN (SELECT message_id FROM msg_scan) ORDER BY id LIMIT ?",
            (room_id, room['work_from'] or 0, BATCH))]
        if not new: return
        # 앞 대화도 업무 대화를 켠 뒤의 글만(켜기 전·꺼진 동안의 글은 회사 AI에게 보내지 않는다)
        ctx = [dict(m) for m in c.execute("SELECT * FROM msg_messages WHERE room_id=? AND kind='text' AND deleted=0 AND id<? AND id>=? ORDER BY id DESC LIMIT ?",
                                         (room_id, new[0]['id'], room['work_from'] or 0, CONTEXT))][::-1]
        ids = M.members_of(c, room_id)
        q = ','.join('?' * len(ids))
        people = [dict(u) for u in c.execute(f'SELECT * FROM users WHERE id IN ({q}) AND active=1', ids)] if ids else []
        speakers = {m['user_id'] for m in new}
        choices = {}
        for sid in speakers:
            sp = next((p for p in people if p['id'] == sid), None)
            if sp: choices[sp['name']] = _choices(c, room, sp, people)
        names = {p['name'] for p in people}
        title = M.room_view(c, room, {'id': new[0]['user_id']})['name']
    if not ai_ready():
        _mark(db, new, 'skipped', '회사 AI 꺼짐'); return
    from .local_ai import calendar
    prompt = PROMPT.format(today=time.strftime('%Y-%m-%d'), calendar=calendar(), room=title, kind=M.KIND_LABEL.get(room['kind'], ''),
                           project_line=f" · 프로젝트 「{room['project']}」" if room['project'] else '', members=', '.join(sorted(names)),
                           choices=json.dumps(choices, ensure_ascii=False), context='\n'.join(_line(m) for m in ctx) or '(없음)',
                           new='\n'.join(_line(m) for m in new))
    try:
        answer = ask_ai(prompt)
    except Exception as e:
        LOG.warning('company AI failed: %s', e)
        _mark(db, new, 'error', str(e)[:200]); return
    made = _apply(db, room, new, people, choices, answer)
    _mark(db, new, 'done', f'{len(made)}건')
    for oid in made: _after(db, oid)


def _mark(db, msgs, status, note):
    with connection(db) as c:
        for m in msgs:
            c.execute('INSERT OR REPLACE INTO msg_scan(message_id,status,note,updated) VALUES(?,?,?,?)', (m['id'], status, note, time.time()))


def _apply(db, room, new, people, choices, answer):
    """회사 AI 답을 서버가 다시 확인하고 지시를 만든다. 만든 지시 번호들."""
    from . import messenger as M
    from .person_orders import create
    by_id = {m['id']: m for m in new}
    by_name = {}
    for p in people: by_name.setdefault(p['name'], []).append(p)
    made = []
    items = (answer or {}).get('orders') if isinstance(answer, dict) else None
    with connection(db) as c:
        for o in (items if isinstance(items, list) else [])[:10]:
            if not isinstance(o, dict): continue
            m = by_id.get(o.get('message_id')) or (new[-1] if len(new) == 1 else None)
            to = by_name.get(str(o.get('to') or '').strip().removesuffix('님'))
            if not m or not to or len(to) != 1: continue
            to = to[0]
            speaker = next((p for p in people if p['id'] == m['user_id']), None)
            if not speaker or to['id'] == speaker['id']: continue
            request = str(o.get('request') or '').strip()[:4000] or m['body'][:4000]
            title = (str(o.get('title') or '').strip() or request.splitlines()[0])[:80]
            due = str(o.get('due') or '').strip()
            due = due if DATE.fullmatch(due) else ''
            project = str(o.get('project') or '').strip()
            if room['kind'] == 'project': project = room['project']
            elif project not in (choices.get(speaker['name']) or {}).get(to['name'], []):
                options = (choices.get(speaker['name']) or {}).get(to['name'], [])
                project = options[0] if len(options) == 1 else ''
            if c.execute('SELECT 1 FROM person_order WHERE message_id=? AND to_id=?', (m['id'], to['id'])).fetchone(): continue
            if c.execute("SELECT 1 FROM person_order WHERE from_id=? AND to_id=? AND title=? AND status IN ('sent','accepted','delegated') AND created>?",
                         (speaker['id'], to['id'], title, time.time() - 3600)).fetchone(): continue
            try:
                oid = create(c, speaker, to, project, title, request, due, 'messenger', room['id'], m['id'])
            except HTTPException:
                continue
            made.append(oid)
            text = f"{to['name']}님에게 업무 지시로 정리했어요 · {title}" + (f" (기한 {due[5:].replace('-', '/')})" if due else '')
            text += '' if project else ' — 어느 프로젝트 일인지 받은 사람이 골라야 에이전트에게 맡길 수 있어요.'
            row, _ = M.post(c, room, speaker, text, kind='agent', meta={'order_id': oid, 'message_id': m['id']})
            M.broadcast(c, room['id'], row)
    return made


def _after(db, oid):
    """받은 사람이 켠 「바로 처리」면 바로 맡기고 방에 남긴다."""
    from . import messenger as M
    from .person_orders import auto_delegate
    task, note = auto_delegate(db, M.RUNTIME['rt'], oid)
    if not task and not note: return
    with connection(db) as c:
        o = c.execute('SELECT * FROM person_order WHERE id=?', (oid,)).fetchone()
        room = c.execute('SELECT * FROM msg_rooms WHERE id=?', (o['room_id'],)).fetchone() if o else None
        if not room: return
        text = (f"{o['to_name']}님이 켜 둔 「바로 처리」 설정에 따라 {o['to_name']}님의 대표 에이전트가 맡았어요(맡긴 일 #{task}). {o['to_name']}님 PC에서 처리돼요."
                if task else f"{o['to_name']}님은 「바로 처리」를 켜 두었지만 {note}")
        row, _ = M.post(c, dict(room), {'id': 0, 'name': ''}, text, kind='agent', meta={'order_id': oid})
        M.broadcast(c, room['id'], row)
        M.refresh_order_messages(c, oid)


def task_finished(c, task_id, status, result):
    """받은 사람의 에이전트가 끝내면 메신저에서 온 지시의 방에 결과를 남긴다(agents.finish 가 부른다, 같은 DB 거래 안)."""
    from . import messenger as M
    from .person_orders import _table
    _table(c)
    o = c.execute("SELECT * FROM person_order WHERE agent_task_id=? AND source='messenger'", (task_id,)).fetchone()
    if not o or not o['room_id']: return
    room = c.execute('SELECT * FROM msg_rooms WHERE id=?', (o['room_id'],)).fetchone()
    if not room: return
    head = str(result or '').strip().split('\n\n')[0][:600]
    text = (f"{o['to_name']}님의 에이전트가 끝냈어요 · {o['title']}\n{head}" if status == 'done'
            else f"{o['to_name']}님의 에이전트가 끝내지 못했어요 · {o['title']}\n{head or '이유를 받지 못했어요.'}")
    row, _ = M.post(c, dict(room), {'id': 0, 'name': ''}, text, kind='agent', meta={'order_id': o['id'], 'result': True})
    M.broadcast(c, room['id'], row)


def order_from_message(db_path, runtime, user, mid, body):
    """내가 쓴 메시지를 사람이 직접 업무 지시로(회사 AI가 꺼졌거나 놓쳤을 때). 업무 대화가 꺼진 방에서도 된다."""
    from . import messenger as M
    from .person_orders import create
    with connection(db_path) as c:
        M.ensure(c)
        m = c.execute('SELECT * FROM msg_messages WHERE id=?', (mid,)).fetchone()
        if not m or m['deleted']: raise HTTPException(404, '메시지를 찾을 수 없어요.')
        room, _ = M.member_room(c, m['room_id'], user)
        if m['user_id'] != user['id'] or m['kind'] != 'text': raise HTTPException(403, '내가 쓴 메시지만 업무 지시로 보낼 수 있어요.')
        to = c.execute('SELECT * FROM users WHERE id=? AND active=1', (body.get('to'),)).fetchone()
        if not to or to['id'] not in M.members_of(c, room['id']) or to['id'] == user['id']:
            raise HTTPException(422, '받는 사람은 이 대화방의 다른 참여자여야 해요.')
        to = dict(to)
        project = room['project'] if room['kind'] == 'project' else str(body.get('project') or '').strip()
        if project and room['kind'] != 'project':
            from .mail_triage import my_projects
            if project not in my_projects(c, to): raise HTTPException(422, f"{to['name']}님은 「{project}」 참여자가 아니에요.")
            if user.get('role') not in ('admin', 'ceo') and project not in my_projects(c, user):
                raise HTTPException(403, f'「{project}」에 참여하는 사람만 그 프로젝트 업무를 지시할 수 있어요.')
        title = (str(body.get('title') or '').strip() or m['body'].splitlines()[0])[:80]
        due = str(body.get('due') or '').strip()
        if due and not DATE.fullmatch(due): raise HTTPException(422, '기한은 날짜로 골라 주세요.')
        if c.execute('SELECT 1 FROM person_order WHERE message_id=? AND to_id=?', (mid, to['id'])).fetchone():
            raise HTTPException(409, f"이 메시지로 {to['name']}님에게 이미 업무 지시가 있어요.")
        oid = create(c, user, to, project, title, m['body'][:4000], due, 'messenger', room['id'], mid)
        c.execute('INSERT OR REPLACE INTO msg_scan(message_id,status,note,updated) VALUES(?,?,?,?)', (mid, 'done', '사람이 보냄', time.time()))
        text = f"{user['name']}님이 {to['name']}님에게 업무 지시로 보냈어요 · {title}" + (f" (기한 {due[5:].replace('-', '/')})" if due else '')
        row, _ = M.post(c, room, user, text, kind='agent', meta={'order_id': oid, 'message_id': mid})
        M.broadcast(c, room['id'], row)
    _after(db_path, oid)
    return {'id': oid, 'message': f"{to['name']}님에게 업무 지시로 보냈어요. {to['name']}님의 알림에 떠요."}
