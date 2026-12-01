"""일봄 대화창의 대화 목록(세션)과 AI·모델 고르기.

- 대화 하나 = conversation 번호 하나. 질문마다 automation_jobs 한 줄이 쌓이고, 같은 번호끼리 묶어 목록·다시 열기·지우기를 한다.
  (예전 줄은 conversation 이 비어 있어 Claude 세션 번호로 묶는다.)
- 대화마다 AI(Claude·Codex·Gemini)와 모델을 고른다. 모델은 연결 프로그램 2.7.0부터 PC에서 쓰인다(그 전 것은 무시하고 기본 모델로 답한다).
- Claude가 아니거나 다른 PC에서 이어 묻는 등 AI가 앞 대화를 기억하지 못할 때는 앞 대화를 지시문에 붙여 준다.
"""
import re
import time

from fastapi import Depends, HTTPException, Request

from . import agents
from .db import connection
from .security import authenticate
from .setup_packages import version_tuple

# AI마다 고를 수 있는 모델. '' = 그 AI의 기본 모델(PC의 설정). Claude Code는 별칭(opus·sonnet·haiku)을 받는다.
MODELS = {
    'claude': [('', '기본'), ('opus', 'Opus — 가장 꼼꼼함'), ('sonnet', 'Sonnet — 빠르고 균형'), ('haiku', 'Haiku — 가장 빠름')],
    'codex': [('', '기본')],
    'gemini': [('', '기본')],
}
MODEL_CONNECTOR = '2.7.0'   # 모델을 PC에 넘기는 연결 프로그램 버전
CID = re.compile(r'^[A-Za-z0-9-]{8,64}$')
NOTE = re.compile(r'^(\[시스템 알림\][^\n]*\n)+\n?')
HISTORY_MAX = 6000


def model_value(engine, model):
    model = model or ''
    if model not in {k for k, _ in MODELS.get(engine, [])}:
        raise HTTPException(422, f'{agents.ENGINES.get(engine, engine)}에서 고를 수 없는 모델입니다.')
    return model


def model_label(engine, model):
    return dict(MODELS.get(engine, [])).get(model or '', model or '기본').split(' — ')[0]


def conversation_value(value):
    return value if isinstance(value, str) and CID.match(value) else None


def worker_version(c, user_id):
    row = c.execute('SELECT k.client_version FROM automation_workers w JOIN connections k ON k.id=w.connection_id WHERE w.user_id=? AND w.seen>?',
                    (user_id, time.time() - 30)).fetchone()
    return row['client_version'] if row else None


def clean(message):
    """대화창이 붙여 보내는 [시스템 알림](실행 카드 결과) 줄은 목록·다시 열기에서 뺀다."""
    return NOTE.sub('', (message or '').lstrip())


def answer_of(events):
    import json
    try: items = json.loads(events or '[]')
    except ValueError: items = []
    text, tools, err, actions = '', [], '', []
    for e in items:
        t = e.get('t')
        if t == 'text': text += e.get('v', '')
        elif t == 'done' and not text.strip(): text = e.get('text', '') or ''
        elif t == 'tool': tools.append(e.get('label') or '기록 확인')
        elif t in ('error', 'warn'): err = e.get('v', '')
        elif t == 'action' and isinstance(e.get('v'), dict): actions.append(e['v'])
    return text, tools, err, actions


def _rows(c, user):
    return c.execute("SELECT id,COALESCE(conversation,session) cid,project,message,created,status,engine,model,events FROM automation_jobs "
                     "WHERE user_id=? AND agent_task_id IS NULL ORDER BY created", (user['id'],)).fetchall()


def sessions(c, user, query='', limit=80):
    groups = {}
    for r in _rows(c, user):
        if not r['cid']: continue
        g = groups.setdefault(r['cid'], {'id': r['cid'], 'project': r['project'] or '', 'title': '', 'first': r['created'], 'last': r['created'], 'turns': 0,
                                         'engine': r['engine'] or 'claude', 'model': r['model'] or '', 'busy': False, 'text': ''})
        q = clean(r['message'])
        if not g['title']: g['title'] = (q.strip().splitlines() or [''])[0][:60] or '(빈 질문)'
        g['last'] = r['created']; g['turns'] += 1; g['engine'] = r['engine'] or 'claude'; g['model'] = r['model'] or ''
        g['busy'] = g['busy'] or r['status'] in ('queued', 'running')
        if query: g['text'] += '\n' + q
    out = sorted(groups.values(), key=lambda g: g['last'], reverse=True)
    if query:
        needle = query.strip().lower()
        out = [g for g in out if needle in g['title'].lower() or needle in g['text'].lower() or needle in g['project'].lower()]
    for g in out:
        g.pop('text'); g['ai'] = agents.ENGINES.get(g['engine'], g['engine']) + ' · ' + model_label(g['engine'], g['model'])
    return out[:limit]


def turns(c, user, cid):
    rows = [r for r in _rows(c, user) if r['cid'] == cid]
    if not rows: raise HTTPException(404, '대화를 찾을 수 없습니다.')
    out = []
    for r in rows:
        text, tools, err, actions = answer_of(r['events'])
        out.append({'q': clean(r['message']), 'a': text, 'tools': tools, 'err': err, 'actions': actions, 'status': r['status'], 'created': r['created'],
                    'engine': r['engine'] or 'claude', 'model': r['model'] or ''})
    last = c.execute("SELECT session FROM automation_jobs WHERE id=?", (rows[-1]['id'],)).fetchone()
    return {'id': cid, 'project': rows[0]['project'] or '', 'session': last['session'] if last else '', 'turns': out,
            'engine': rows[-1]['engine'] or 'claude', 'model': rows[-1]['model'] or ''}


def history_block(c, user, cid):
    """AI가 앞 대화를 기억하지 못할 때 지시문에 붙이는 앞부분(최근 것부터 HISTORY_MAX 글자까지)."""
    if not cid: return ''
    parts, size = [], 0
    for r in reversed([r for r in _rows(c, user) if r['cid'] == cid and r['status'] == 'done']):
        text, *_ = answer_of(r['events'])
        piece = f"사용자: {clean(r['message'])[:1500]}\n답: {text[:2500]}"
        if size + len(piece) > HISTORY_MAX: break
        parts.insert(0, piece); size += len(piece)
    if not parts: return ''
    return '\n\n# 이 대화의 앞부분 (같은 대화에서 이어지는 질문이다. 앞에서 한 말과 맞게 답해)\n' + '\n\n'.join(parts)


def options(c, user):
    ready = agents.worker_engines(c, user['id'])
    version = worker_version(c, user['id'])
    return {'engines': [{'key': k, 'name': v, 'ready': ready.get(k, False), 'help': agents.ENGINE_HELP[k],
                         'models': [{'key': m, 'name': n} for m, n in MODELS[k]]} for k, v in agents.ENGINES.items()],
            'default': {'engine': agents.lead_engine(c, user), 'model': ''},
            'model_choice': bool(version) and version_tuple(version) >= version_tuple(MODEL_CONNECTOR),
            'model_connector': MODEL_CONNECTOR}


def mount_sessions(app, db_path):
    # 로그인 확인만 짧게 하고 DB를 놓는다(요청 내내 쓰기 잠금을 잡지 않는다).
    def user_dep(request: Request):
        with connection(db_path) as c: return authenticate(c, request)

    @app.get('/api/chat-sessions')
    def list_sessions(q: str = '', u=Depends(user_dep)):
        with connection(db_path) as c: return {'sessions': sessions(c, u, q[:100])}

    @app.get('/api/chat-sessions/options')
    def chat_options(u=Depends(user_dep)):
        with connection(db_path) as c: return options(c, u)

    @app.get('/api/chat-sessions/{cid}')
    def open_session(cid: str, u=Depends(user_dep)):
        if not conversation_value(cid): raise HTTPException(404, '대화를 찾을 수 없습니다.')
        with connection(db_path) as c: return turns(c, u, cid)

    @app.delete('/api/chat-sessions/{cid}')
    def delete_session(cid: str, u=Depends(user_dep)):
        if not conversation_value(cid): raise HTTPException(404, '대화를 찾을 수 없습니다.')
        with connection(db_path) as c:
            ids = [r['id'] for r in _rows(c, u) if r['cid'] == cid]
            if not ids: raise HTTPException(404, '대화를 찾을 수 없습니다.')
            if c.execute(f"SELECT 1 FROM automation_jobs WHERE id IN ({','.join('?' * len(ids))}) AND status IN ('queued','running')", ids).fetchone():
                raise HTTPException(409, '답하는 중인 대화는 지울 수 없습니다. 끝난 뒤 지우세요.')
            c.execute(f"DELETE FROM automation_jobs WHERE id IN ({','.join('?' * len(ids))})", ids)
            agents.audit(c, u, 'chat_deleted', cid)
        return {'deleted': len(ids)}
