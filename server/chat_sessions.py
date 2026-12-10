"""일봄 대화창의 대화 목록(세션)과 AI·모델 고르기.

- 대화 하나 = conversation 번호 하나. 질문마다 automation_jobs 한 줄이 쌓이고, 같은 번호끼리 묶어 목록·다시 열기·지우기를 한다.
  (예전 줄은 conversation 이 비어 있어 Claude 세션 번호로 묶는다.)
- 대화마다 AI(Claude·Codex·Gemini)와 모델·노력을 고른다. 모델은 연결 프로그램 2.7.0부터, 노력은 2.8.0부터 PC에서 쓰인다(그 전 것은 무시하고 기본으로 답한다).
- Claude가 아니거나 다른 PC에서 이어 묻는 등 AI가 앞 대화를 기억하지 못할 때는 앞 대화를 지시문에 붙여 준다.
"""
import re
import time

from fastapi import Depends, HTTPException, Request

from . import agents, local_ai
from .db import connection
from .security import authenticate
from .setup_packages import version_tuple

# AI마다 고를 수 있는 모델. '' = 그 AI의 기본 모델(PC의 설정). Claude Code는 별칭(fable·opus·sonnet·haiku)을 받는다.
# Codex는 PC의 Codex가 받아 둔 모델 목록(~/.codex/models_cache.json)을 연결 프로그램 2.8.0부터 알려 주고, 그 전에는 아래 목록을 쓴다.
MODELS = {
    'claude': [('', '기본'), ('fable', 'Fable 5.2'), ('opus', 'Opus 5.5'), ('sonnet', 'Sonnet 5.5'), ('haiku', 'Haiku 5.5 — 가장 빠름')],
    'codex': [('', '기본'), ('gpt-6.2-astra', 'GPT-6.2-Astra — 가장 뛰어남'), ('gpt-6.2-sol', 'GPT-6.2-Sol — 빠르고 균형'),
              ('gpt-6.1-terra', 'GPT-6.1 Terra — 그림·화면 이해'), ('gpt-6.1-sol', 'GPT-6.1-Sol'), ('gpt-6-astra', 'GPT-6-Astra'),
              ('gpt-6-sol', 'GPT-6-Sol'), ('gpt-6-luna', 'GPT-6-Luna — 가볍고 빠름')],
    'gemini': [('', '기본')],
}
# 생각을 얼마나 깊게 할지(노력). Claude Code --effort, Codex model_reasoning_effort. Gemini CLI는 받지 않는다.
EFFORT_NAMES = {'': '기본', 'low': '낮음', 'medium': '보통', 'high': '높음', 'xhigh': '매우 높음', 'max': '최대'}
EFFORTS = {'claude': ['low', 'medium', 'high', 'xhigh', 'max'], 'codex': ['low', 'medium', 'high', 'xhigh', 'max'], 'gemini': [],
           'local': ['high']}   # 회사 AI: 높음 = 생각하고 답하기(느려짐)
MODEL_CONNECTOR = '2.7.0'    # 모델을 PC에 넘기는 연결 프로그램 버전
EFFORT_CONNECTOR = '2.8.0'   # 노력을 넘기고 Codex 모델 목록을 알려 주는 연결 프로그램 버전
SLUG = re.compile(r'^[A-Za-z0-9._-]{1,60}$')
CID = re.compile(r'^[A-Za-z0-9-]{8,64}$')
NOTE = re.compile(r'^(\[시스템 알림\][^\n]*\n)+\n?')
HISTORY_MAX = 6000


def reported_models(c, user_id):
    """연결 프로그램 2.8.0이 알려 준 이 PC의 AI별 모델 목록. {'codex': [(slug, 이름), ...]}"""
    import json
    row = agents.best_worker(c, user_id)
    try: data = json.loads(row['models'] or '{}') if row else {}
    except (ValueError, TypeError): data = {}
    out = {}
    for engine, items in (data.items() if isinstance(data, dict) else []):
        if engine not in MODELS or not isinstance(items, list): continue
        out[engine] = [(str(m.get('slug')), str(m.get('name') or m.get('slug'))[:60]) for m in items[:40]
                       if isinstance(m, dict) and SLUG.match(str(m.get('slug') or ''))]
    return out


def engine_name(engine):
    return local_ai.NAME if engine == local_ai.KEY else agents.ENGINES.get(engine, engine)


def model_list(c, user_id, engine):
    """고를 수 있는 모델: PC가 알려 준 목록이 있으면 그것(우리 목록에 있는 모델은 우리 설명을 씀), 없으면 우리 목록."""
    if engine == local_ai.KEY: return local_ai.model_choices()   # 회사 AI: 올라마에 올라와 있는 모델
    ours = dict(MODELS.get(engine, []))
    pc = reported_models(c, user_id).get(engine) if c is not None else None
    if not pc: return MODELS.get(engine, [])
    return [('', '기본')] + [(slug, ours.get(slug) or name) for slug, name in pc if slug]


def model_value(engine, model, c=None, user_id=None):
    model = model or ''
    if model not in {k for k, _ in model_list(c, user_id, engine)} | {k for k, _ in MODELS.get(engine, [])}:
        raise HTTPException(422, f'{engine_name(engine)}에서 고를 수 없는 모델이에요.')
    return model


def effort_value(engine, effort):
    effort = effort or ''
    if effort and effort not in EFFORTS.get(engine, []):
        raise HTTPException(422, f'{engine_name(engine)}에서 고를 수 없는 노력 단계예요.')
    return effort


def model_label(engine, model, effort=''):
    name = dict(MODELS.get(engine, [])).get(model or '', model or '기본').split(' — ')[0]
    return name + (f' · 노력 {EFFORT_NAMES.get(effort, effort)}' if effort else '')


def conversation_value(value):
    return value if isinstance(value, str) and CID.match(value) else None


def worker_version(c, user_id):
    rows = agents.live_workers(c, user_id)
    if not rows: return None
    row = c.execute('SELECT client_version FROM connections WHERE id=?', (rows[0]['connection_id'],)).fetchone()
    return row['client_version'] if row else None


def clean(message):
    """대화창이 붙여 보내는 [시스템 알림](실행 카드 결과) 줄은 목록·다시 열기에서 뺀다."""
    return NOTE.sub('', (message or '').lstrip())


def answer_of(events):
    import json
    try: items = json.loads(events or '[]')
    except ValueError: items = []
    text, tools, err, actions = '', [], '', []
    after_tool = False   # 도구를 쓰고 난 뒤 이어지는 글은 새 문단으로(안 그러면 "확인할게요.### 결론"처럼 붙는다)
    for e in items:
        t = e.get('t')
        if t == 'text':
            if after_tool and text.strip() and not text.rstrip(' \t').endswith('\n'): text += '\n\n'
            after_tool = False; text += e.get('v', '')
        elif t == 'done' and not text.strip(): text = e.get('text', '') or ''
        elif t == 'tool': tools.append(e.get('label') or '기록 확인'); after_tool = True
        elif t in ('error', 'warn'): err = e.get('v', '')
        elif t == 'action' and isinstance(e.get('v'), dict): actions.append(e['v'])
    return text, tools, err, actions


def _rows(c, user):
    return c.execute("SELECT id,COALESCE(conversation,session) cid,project,message,created,status,engine,model,effort,events FROM automation_jobs "
                     "WHERE user_id=? AND agent_task_id IS NULL ORDER BY created", (user['id'],)).fetchall()


def sessions(c, user, query='', limit=80):
    groups = {}
    for r in _rows(c, user):
        if not r['cid']: continue
        g = groups.setdefault(r['cid'], {'id': r['cid'], 'project': r['project'] or '', 'title': '', 'first': r['created'], 'last': r['created'], 'turns': 0,
                                         'engine': r['engine'] or 'claude', 'model': r['model'] or '', 'effort': r['effort'] or '', 'busy': False, 'text': ''})
        q = clean(r['message'])
        if not g['title']: g['title'] = (q.strip().splitlines() or [''])[0][:60] or '(빈 질문)'
        g['last'] = r['created']; g['turns'] += 1; g['engine'] = r['engine'] or 'claude'; g['model'] = r['model'] or ''; g['effort'] = r['effort'] or ''
        g['busy'] = g['busy'] or r['status'] in ('queued', 'running')
        if query: g['text'] += '\n' + q
    out = sorted(groups.values(), key=lambda g: g['last'], reverse=True)
    if query:
        needle = query.strip().lower()
        out = [g for g in out if needle in g['title'].lower() or needle in g['text'].lower() or needle in g['project'].lower()]
    for g in out:
        g.pop('text'); g['ai'] = engine_name(g['engine']) + ' · ' + model_label(g['engine'], g['model'], g['effort'])
    return out[:limit]


def turns(c, user, cid):
    rows = [r for r in _rows(c, user) if r['cid'] == cid]
    if not rows: raise HTTPException(404, '대화를 찾을 수 없어요.')
    out = []
    for r in rows:
        text, tools, err, actions = answer_of(r['events'])
        out.append({'id': r['id'], 'q': clean(r['message']), 'a': text, 'tools': tools, 'err': err, 'actions': actions, 'status': r['status'], 'created': r['created'],
                    'engine': r['engine'] or 'claude', 'model': r['model'] or '', 'effort': r['effort'] or ''})
    last = c.execute("SELECT session FROM automation_jobs WHERE id=?", (rows[-1]['id'],)).fetchone()
    return {'id': cid, 'project': rows[0]['project'] or '', 'session': last['session'] if last else '', 'turns': out,
            'engine': rows[-1]['engine'] or 'claude', 'model': rows[-1]['model'] or '', 'effort': rows[-1]['effort'] or ''}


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


def pc_notes(c, user_id):
    import json
    row = agents.best_worker(c, user_id)
    try: return json.loads(row['notes'] or '{}') if row else {}
    except (ValueError, TypeError): return {}


def options(c, user):
    ready = agents.worker_engines(c, user['id'])
    notes = pc_notes(c, user['id'])
    version = worker_version(c, user['id'])
    at_least = lambda v: bool(version) and version_tuple(version) >= version_tuple(v)
    engines = [{'key': k, 'name': v, 'ready': ready.get(k, False), 'help': (not ready.get(k) and notes.get(k)) or agents.ENGINE_HELP[k],
                'models': [{'key': m, 'name': n} for m, n in model_list(c, user['id'], k)],
                'efforts': [{'key': e, 'name': EFFORT_NAMES[e]} for e in [''] + EFFORTS[k]] if EFFORTS[k] else []}
               for k, v in agents.ENGINES.items()]
    local = local_ai.available()
    if local_ai.enabled():   # 회사 AI(사내 올라마): PC 없이 서버가 답한다
        engines.append({'key': local_ai.KEY, 'name': local_ai.NAME, 'ready': local, 'server': True,
                        'help': local_ai.HELP if local else '회사 AI 서버에 닿지 않아요.',
                        'models': [{'key': m, 'name': n} for m, n in local_ai.model_choices()],
                        'efforts': [{'key': '', 'name': '기본'}, {'key': 'high', 'name': '높음(생각하고 답하기)'}]})
    lead_row = agents.ensure_lead(c, user); lead = lead_row.get('engine') or 'claude'
    from . import ai_account
    account = ai_account.view(c, user['id'])   # 사람마다 다른 요금제·남은 사용량·다시 로그인 필요
    for x in engines:
        if x['key'] in account: x['account'] = account[x['key']]
    return {'engines': engines,
            # PC에서 쓸 수 있는 AI가 없으면 회사 AI가 기본
            # 대표 에이전트 설정(에이전트 오피스)에서 고른 모델·노력이 대화창의 기본
            'default': {'engine': local_ai.KEY, 'model': '', 'effort': ''} if local and not ready.get(lead) else {'engine': lead, 'model': lead_row.get('model') or '', 'effort': lead_row.get('effort') or ''},
            'local': local,
            'pc': any(ready.values()),            # 지금 PC 연결이 켜져 있고 쓸 수 있는 AI가 있는가
            'version': version or '',             # 켜져 있는 연결 프로그램 버전(꺼져 있으면 '')
            'model_choice': at_least(MODEL_CONNECTOR), 'effort_choice': at_least(EFFORT_CONNECTOR),
            'model_connector': MODEL_CONNECTOR, 'effort_connector': EFFORT_CONNECTOR,
            'keep_choice': at_least(ai_account.KEEP_CONNECTOR), 'keep_connector': ai_account.KEEP_CONNECTOR}


def mount_sessions(app, db_path):
    # 로그인 확인만 짧게 하고 DB를 놓는다(요청 내내 쓰기 잠금을 잡지 않는다).
    def user_dep(request: Request):
        with connection(db_path) as c: return authenticate(c, request)

    @app.post('/api/ai-login')
    def ai_login(body: dict, u=Depends(user_dep)):
        """대화창 「다시 로그인」: 내 PC의 연결 프로그램이 다음 확인 때(5초 안) 그 AI의 로그인 창을 연다.
        keep=true(Claude만, 연결 프로그램 2.11.0): 「로그인 1년 유지」 — claude setup-token 창과 붙여 넣는 창을 연다."""
        engine = str(body.get('engine') or '')
        keep = body.get('keep') is True
        if engine not in ('claude', 'codex'): raise HTTPException(400, 'Claude나 Codex만 다시 로그인할 수 있어요.')
        if keep and engine != 'claude': raise HTTPException(400, '1년 로그인은 Claude만 돼요. Codex는 로그인이 풀리면 「다시 로그인」을 눌러 주세요.')
        from . import ai_account
        with connection(db_path) as c:
            if not agents.worker_engines(c, u['id']) and not c.execute('SELECT 1 FROM automation_workers WHERE user_id=? AND seen>?', (u['id'], __import__('time').time() - 120)).fetchone():
                raise HTTPException(409, '내 PC 연결 프로그램이 꺼져 있어요. 연결 프로그램을 켠 뒤 다시 눌러 주세요.')
            if keep:
                version = worker_version(c, u['id'])
                if not version or version_tuple(version) < version_tuple(ai_account.KEEP_CONNECTOR):
                    raise HTTPException(409, f'로그인 1년 유지는 연결 프로그램 {ai_account.KEEP_CONNECTOR}부터 돼요. 연결 프로그램을 다시 받아 설치해 주세요.')
            ai_account.request_login(c, u['id'], engine, 'keep' if keep else '')
        if keep:
            return {'message': '내 PC에 「Claude Code 1년 로그인」 창을 열어요. 브라우저에서 승인한 뒤, 검은 창에 나온 값을 「Claude 1년 로그인」 창에 붙여 넣어 주세요.'}
        return {'message': '내 PC에 로그인 창을 열어요. 브라우저에서 로그인을 마치면 1분 안에 다시 쓸 수 있어요.'}

    @app.get('/api/chat-sessions')
    def list_sessions(q: str = '', u=Depends(user_dep)):
        with connection(db_path) as c: return {'sessions': sessions(c, u, q[:100])}

    @app.get('/api/chat-sessions/options')
    def chat_options(u=Depends(user_dep)):
        with connection(db_path) as c: return options(c, u)

    @app.get('/api/chat-sessions/{cid}')
    def open_session(cid: str, u=Depends(user_dep)):
        if not conversation_value(cid): raise HTTPException(404, '대화를 찾을 수 없어요.')
        with connection(db_path) as c: return turns(c, u, cid)

    @app.delete('/api/chat-sessions/{cid}')
    def delete_session(cid: str, u=Depends(user_dep)):
        if not conversation_value(cid): raise HTTPException(404, '대화를 찾을 수 없어요.')
        with connection(db_path) as c:
            ids = [r['id'] for r in _rows(c, u) if r['cid'] == cid]
            if not ids: raise HTTPException(404, '대화를 찾을 수 없어요.')
            if c.execute(f"SELECT 1 FROM automation_jobs WHERE id IN ({','.join('?' * len(ids))}) AND status IN ('queued','running')", ids).fetchone():
                raise HTTPException(409, '답하는 중인 대화는 지울 수 없어요. 끝난 뒤 지우세요.')
            c.execute(f"DELETE FROM automation_jobs WHERE id IN ({','.join('?' * len(ids))})", ids)
            agents.audit(c, u, 'chat_deleted', cid)
        return {'deleted': len(ids)}
