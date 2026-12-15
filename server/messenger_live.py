"""메신저 실시간 알림: 웹소켓 `/api/messenger/ws` (3.3.0, docs/integration/messenger.md 4장).

- 서버 프로세스가 하나라 메모리 안의 연결 목록(CONNS)으로 충분하다.
- 메시지 저장은 보통 처리기(스레드)에서 하므로, 스레드에서 알릴 때는 각 연결의 이벤트 루프에 call_soon_threadsafe 로 넣는다.
- async 처리기에서 DB를 잡지 않는다(서버 전체가 멈춘 적이 있음). 인증·참여자 확인은 run_in_threadpool 로 짧게.
- 웹소켓이 막힌 곳(앞단 nginx 등)에서는 화면이 /api/messenger/updates 폴링으로 바꾼다.
"""
import asyncio
import json
import logging
import time
from collections import defaultdict
from urllib.parse import urlsplit

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocket, WebSocketDisconnect

from .db import connection
from .security import authenticate

LOG = logging.getLogger('weeknote.messenger')
PING, REAUTH, PER_USER, QUEUE = 25, 300, 10, 500
CONNS = defaultdict(set)   # user_id -> {Conn}


class Conn:
    def __init__(self, loop, user):
        self.loop, self.user = loop, user
        self.queue = asyncio.Queue(maxsize=QUEUE)
        self.rooms = {}        # 입력 중 알림용 참여자 확인 기억 {room: (확인 시각, 참여자들)}
        self.typing_at = 0.0

    def push(self, event):
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:   # 너무 밀리면 다시 맞추라고만 알린다(화면이 updates 로 채움)
            try:
                while True: self.queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            self.queue.put_nowait({'t': 'resync'})


def publish(user_ids, event):
    """어느 스레드에서 불러도 된다. 연결이 없으면 아무 일도 안 한다(폴링하는 화면은 updates 로 본다)."""
    for uid in set(user_ids):
        for conn in list(CONNS.get(uid, ())):
            try:
                conn.loop.call_soon_threadsafe(conn.push, event)
            except RuntimeError:   # 루프가 닫힘
                CONNS[uid].discard(conn)


def online(user_id):
    return bool(CONNS.get(user_id))


def same_site(ws):
    """다른 사이트가 연 웹소켓은 쿠키가 따라오므로(CSWSH) Origin 이 이 주소와 같을 때만 받는다. HTTP 미들웨어와 같은 비교."""
    origin = ws.headers.get('origin')
    return bool(origin) and urlsplit(origin).netloc.lower() == ws.url.netloc.lower()


def mount(app, db_path):
    def auth(ws):
        if ws.headers.get('authorization', '').startswith('Bearer '):
            raise HTTPException(401, '메신저는 로그인한 화면에서만 열어요.')
        with connection(db_path) as c:
            return authenticate(c, ws)

    def members(room_id, user_id):
        from .messenger import members_of
        with connection(db_path) as c:
            ids = members_of(c, room_id)
        return ids if user_id in ids else None

    @app.websocket('/api/messenger/ws')
    async def messenger_ws(ws: WebSocket):
        if not same_site(ws):
            await ws.close(code=1008); return
        try:
            user = await run_in_threadpool(auth, ws)
        except HTTPException:
            await ws.close(code=4401); return
        if len(CONNS[user['id']]) >= PER_USER:
            await ws.close(code=4429); return
        await ws.accept()
        conn = Conn(asyncio.get_running_loop(), user)
        CONNS[user['id']].add(conn)
        checked = time.time()

        async def sender():
            nonlocal checked
            await ws.send_text(json.dumps({'t': 'hello', 'user': user['id']}))
            while True:
                try:
                    ev = await asyncio.wait_for(conn.queue.get(), PING)
                except asyncio.TimeoutError:
                    ev = {'t': 'ping'}
                if time.time() - checked > REAUTH:   # 로그아웃·계정 정지면 닫는다
                    try:
                        await run_in_threadpool(auth, ws); checked = time.time()
                    except HTTPException:
                        await ws.close(code=4401); return
                await ws.send_text(json.dumps(ev, ensure_ascii=False))

        async def receiver():
            while True:
                text = await ws.receive_text()
                if len(text) > 2000: continue
                try:
                    msg = json.loads(text)
                except ValueError:
                    continue
                if msg.get('t') != 'typing' or not isinstance(msg.get('room'), int): continue
                now = time.time()
                if now - conn.typing_at < 2: continue
                conn.typing_at = now
                room = msg['room']
                seen = conn.rooms.get(room)
                if not seen or now - seen[0] > 15:   # 방에서 나간 사람이 오래 입력 중 표시를 주고받지 않게 짧게
                    seen = (now, await run_in_threadpool(members, room, user['id'])); conn.rooms[room] = seen
                if seen[1]:
                    publish([i for i in seen[1] if i != user['id']], {'t': 'typing', 'room': room, 'user': user['id'], 'name': user['name']})

        tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except Exception:   # 끊김은 흔한 일이라 기록만
            LOG.debug('messenger ws closed', exc_info=True)
        finally:
            for t in tasks: t.cancel()
            for t in tasks:
                try: await t
                except (asyncio.CancelledError, WebSocketDisconnect, Exception): pass
            CONNS[user['id']].discard(conn)
            if not CONNS[user['id']]: CONNS.pop(user['id'], None)
