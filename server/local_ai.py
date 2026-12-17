"""회사 AI: 사내 올라마(Ollama) 서버의 로컬 모델이 대화창 질문에 답한다(2.26.0).

Claude·Codex·Gemini는 직원 PC의 연결 프로그램이 답한다. 회사 AI는 이 서버가 올라마에 직접 묻기 때문에
PC가 꺼져 있거나 연결 프로그램이 없는 자리에서도 답한다.
- 도구는 연결 프로그램이 쓰는 것과 같은 목록·같은 처리(Jobs.tool)를 쓴다(권한·확인 규칙이 같다).
- 진행 알림(text·tool·action·done·error)도 연결 프로그램과 같은 모양으로 automation_jobs.events 에 쌓는다 → 화면은 그대로.
- 올라마 주소는 WEEKNOTE_OLLAMA_URL(비어 있으면 회사 AI를 쓰지 않음), 기본 모델은 WEEKNOTE_OLLAMA_MODEL(없으면 도구를 쓰는 첫 모델).
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from fastapi import HTTPException

from .db import connection
from . import chat_scope

KEY, NAME = 'local', '회사 AI'
HELP = '회사 서버의 로컬 모델(올라마)이 답해요. PC 연결이 없어도 되지만 Claude보다 느리고, 여러 단계로 된 일은 틀릴 수 있어요.'
MAX_STEPS = 12            # 도구 부르기 → 다시 묻기를 이만큼까지
RESULT_MAX = 16000        # 도구 결과를 모델에 넘길 때 최대 글자 수
TIME_LIMIT = 600          # 한 질문에 쓰는 최대 시간(초) — 연결 프로그램과 같음
NOTE = ('\n\n# 회사 AI로 답할 때\n너는 회사 서버에서 도는 로컬 모델(회사 AI)이다. 모델 이름을 물으면 「회사 AI({model})」라고 답한다.\n'
        '- 프로젝트·작업·일정·문서·주간보고 내용은 반드시 도구로 확인한 뒤 답한다. 도구 결과에 없는 내용은 지어내지 말고 모른다고 한다.\n'
        '- 도구를 부르기 전에 무엇을 할지 말로 설명하지 말고 바로 부른다. 결과를 받으면 바로 정리해 답한다.\n'
        '- 반드시 해요체(~해요, ~이에요, ~있어요)로 짧고 분명하게 답한다. ~습니다·~합니다·~입니다는 쓰지 않는다.\n'
        '- 요일은 지시문의 오늘 날짜·요일을 기준으로 세고, 자신 없으면 요일을 쓰지 않는다.\n')
_cache, _lock = {'at': 0.0, 'models': [], 'url': None}, threading.Lock()
_slots = threading.BoundedSemaphore(max(1, int(os.environ.get('WEEKNOTE_OLLAMA_PARALLEL', '2') or 2)))


def url():
    return (os.environ.get('WEEKNOTE_OLLAMA_URL') or '').strip().rstrip('/')


def enabled():
    return bool(url())


def _get(path, timeout=4):
    with urllib.request.urlopen(url() + path, timeout=timeout) as r:
        return json.load(r)


def models(force=False):
    """도구를 쓸 수 있는 모델 이름들. 30초 동안 기억한다(대화창이 자주 묻는다). 올라마에 닿지 않으면 []."""
    if not enabled(): return []
    with _lock:
        if not force and _cache['url'] == url() and time.time() - _cache['at'] < 30: return list(_cache['models'])
    try:
        found = [m['name'] for m in _get('/api/tags').get('models', [])
                 if isinstance(m, dict) and m.get('name') and ('tools' in m.get('capabilities', ['tools']))
                 and 'embedding' not in m.get('capabilities', [])]
    except (OSError, ValueError, urllib.error.URLError):
        found = []
    with _lock: _cache.update(at=time.time(), models=found, url=url())
    return found


def default_model():
    names = models()
    want = (os.environ.get('WEEKNOTE_OLLAMA_MODEL') or '').strip()
    return want if want in names else (names[0] if names else '')


def available():
    return bool(models())


IMAGE_EXT = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp', '.bmp': 'image/bmp'}
SEE_PROMPT = ('이 그림을 업무 자료로 읽어 한국어로 적어 줘. 설명 없이 내용만.\n'
              '1) 한 줄 요약(무슨 그림인지: 화면 캡처·문서 사진·표·도면·사진 등)\n'
              '2) 보이는 글자는 빠짐없이 그대로 옮겨 적기(숫자·날짜·금액은 그대로, 읽기 어려운 글자는 [?])\n'
              '3) 표가 있으면 마크다운 표로\n'
              '4) 화면 캡처면 어떤 화면인지·눈에 띄는 오류나 표시, 사진이면 보이는 것')


def see_image(path, question='', timeout=240):
    """그림 파일을 회사 AI(그림을 읽는 모델)가 읽어 글로 돌려준다. 회사 AI가 없거나 그림을 못 읽으면 SystemExit."""
    import base64
    from pathlib import Path
    if not available():
        raise SystemExit('회사 AI에 닿지 않아 그림을 읽을 수 없어요.')
    model = default_model()
    try:
        caps = json.loads(urllib.request.urlopen(urllib.request.Request(url() + '/api/show', json.dumps({'model': model}).encode(), {'Content-Type': 'application/json'}), timeout=10).read()).get('capabilities') or []
    except (OSError, ValueError):
        caps = []
    if caps and 'vision' not in caps:
        raise SystemExit(f'회사 AI({model})는 그림을 읽지 못해요.')
    data = Path(path).read_bytes()
    if len(data) > 15 * 1024 * 1024:
        raise SystemExit('그림이 15MB가 넘어 읽지 않았어요.')
    prompt = SEE_PROMPT + (f'\n\n사용자의 질문(참고): {question}' if question else '')
    body = {'model': model, 'stream': False, 'think': False, 'keep_alive': '30m', 'options': {'temperature': 0.1},
            'messages': [{'role': 'user', 'content': prompt, 'images': [base64.b64encode(data).decode()]}]}
    try:
        req = urllib.request.Request(url() + '/api/chat', json.dumps(body, ensure_ascii=False).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            got = json.loads(r.read().decode('utf-8'))
    except (OSError, ValueError) as e:
        raise SystemExit(f'회사 AI가 그림을 읽지 못했어요: {e}')
    text = ((got.get('message') or {}).get('content') or '').strip()
    if not text:
        raise SystemExit('회사 AI가 그림에서 읽은 내용이 없어요.')
    return text, model


def model_choices():
    d = default_model()
    return [('', f'기본 ({d})' if d else '기본')] + [(m, m) for m in models()]


def calendar(today=None):
    """로컬 모델은 요일을 자주 틀린다 → 지난 1주~앞으로 5주의 날짜별 요일표를 붙인다."""
    import datetime as dt
    base = today or dt.date.today()
    days = [base + dt.timedelta(days=i) for i in range(-7, 36)]
    return '- 날짜별 요일(이 표를 그대로 쓴다): ' + ', '.join(f"{d:%m-%d}({'월화수목금토일'[d.weekday()]})" for d in days) + '\n'


def _tool_specs(listing):
    out = []
    for t in listing:
        schema = t.get('inputSchema') or {'type': 'object', 'properties': {}}
        out.append({'type': 'function', 'function': {'name': t['name'], 'description': (t.get('description') or '')[:1200], 'parameters': schema}})
    return out


def _chat(model, messages, tools, think, on_text, deadline):
    """올라마 /api/chat 을 흘려 받기로 부른다. 답 글은 on_text 로 조금씩 넘기고, (전체 글, 도구 호출들)을 돌려준다."""
    body = {'model': model, 'messages': messages, 'stream': True, 'think': bool(think), 'keep_alive': '30m'}
    if tools: body['tools'] = tools
    req = urllib.request.Request(url() + '/api/chat', json.dumps(body, ensure_ascii=False).encode(), {'Content-Type': 'application/json'})
    text, calls = '', []
    with urllib.request.urlopen(req, timeout=300) as r:
        for line in r:
            if time.time() > deadline: raise TimeoutError
            if not line.strip(): continue
            part = json.loads(line)
            if part.get('error'): raise RuntimeError(str(part['error'])[:300])
            msg = part.get('message') or {}
            if msg.get('content'):
                text += msg['content']; on_text(msg['content'])
            calls += msg.get('tool_calls') or []
            if part.get('done'): break
    return text, calls


DAY = re.compile(r'(?<!\d)(\d{1,2})[-./](\d{1,2})\s?\(([월화수목금토일])\)')


def fix_days(text, today=None):
    """답 글의 「MM-DD(요일)」 요일을 달력대로 고친다(로컬 모델은 요일을 자주 틀린다). 해는 오늘에서 가장 가까운 해."""
    import datetime as dt
    base = today or dt.date.today()

    def one(m):
        try:
            cands = [dt.date(y, int(m[1]), int(m[2])) for y in (base.year - 1, base.year, base.year + 1)]
        except ValueError:
            return m[0]
        d = min(cands, key=lambda x: abs((x - base).days))
        return m[0][:m.start(3) - m.start(0)] + '월화수목금토일'[d.weekday()] + ')'
    return DAY.sub(one, text)


class _Events:
    """automation_jobs.events 에 진행 알림을 쌓는다. 글은 모아서 0.7초마다 한 번 쓴다(DB를 덜 잡게)."""

    def __init__(self, db_path, jid):
        self.db_path, self.jid, self.buf, self.at = db_path, jid, '', 0.0

    def _write(self, events, status=None):
        with connection(self.db_path) as c:
            row = c.execute('SELECT * FROM automation_jobs WHERE id=?', (self.jid,)).fetchone()
            if not row or row['status'] in ('done', 'error'): return
            items = json.loads(row['events'] or '[]') + events
            c.execute('UPDATE automation_jobs SET events=?,status=? WHERE id=?', (json.dumps(items, ensure_ascii=False), status or 'running', self.jid))
            # 에이전트에게 맡긴 일이면 결과를 그 일에 남긴다(연결 프로그램이 끝낼 때와 같은 처리, server/agents.py finish)
            if status in ('done', 'error') and row['agent_task_id']:
                from . import agents
                agents.finish(c, dict(row), items, status)
        if status in ('done', 'error') and row['agent_task_id']:   # 거래를 닫은 뒤 다음 회사 AI 일을 시작한다
            from .agent_routing import local_tick
            local_tick(self.db_path)

    def flush(self, hold=0):
        # hold: 끝의 몇 글자는 남겨 둔다(「12-0」까지 온 날짜가 다음 조각에서 「5(토)」로 이어질 수 있어 요일을 고치려면 한 번에 봐야 한다)
        cut = len(self.buf) - hold
        if cut > 0:
            text, self.buf = fix_days(self.buf[:cut]), self.buf[cut:]
            self._write([{'t': 'text', 'v': text}])
        self.at = time.time()

    def text(self, piece):
        self.buf += piece
        if time.time() - self.at > .7: self.flush(hold=12)

    def add(self, event, status=None):
        self.flush(); self._write([event], status)


def _result_text(result):
    text = json.dumps(result, ensure_ascii=False, default=str)
    return text if len(text) <= RESULT_MAX else text[:RESULT_MAX] + ' …(길어서 뒷부분을 줄였어요. 더 좁혀서 다시 물어보세요)'


def run(jobs, jid, user, base):
    """백그라운드 스레드에서 한 질문을 끝까지 처리한다."""
    ev = _Events(jobs.db_path, jid)
    try:
        with connection(jobs.db_path) as c:
            job = dict(c.execute('SELECT * FROM automation_jobs WHERE id=?', (jid,)).fetchone())
        model = job.get('model') or default_model()
        if not model: raise RuntimeError('회사 AI 서버에 닿지 않아요. 잠시 뒤 다시 하거나 다른 AI를 고르세요.')
        ev.add({'t': 'session', 'id': job['session']})
        listing = jobs.tool(job, user, None, None, base)['tools']
        tools = _tool_specs(listing)
        messages = [{'role': 'system', 'content': (job['system_prompt'] or '') + NOTE.format(model=model) + calendar()},
                    {'role': 'user', 'content': job['message']}]
        deadline, answer = time.time() + TIME_LIMIT, ''
        with _slots:
            for step in range(MAX_STEPS):
                last = step == MAX_STEPS - 1
                text, calls = _chat(model, messages, None if last else tools, job.get('effort') == 'high', ev.text, deadline)
                answer = text
                if not calls: break
                if text.strip(): ev.text('\n\n')   # 도구 앞에 한 말과 뒤에 이어질 답을 띄운다
                messages.append({'role': 'assistant', 'content': text, 'tool_calls': calls})
                for call in calls:
                    fn = call.get('function') or {}
                    name, args = fn.get('name') or '', fn.get('arguments')
                    if isinstance(args, str):
                        try: args = json.loads(args or '{}')
                        except ValueError: args = None
                    ev.add({'t': 'tool', 'name': name, 'label': chat_scope.label(name) or '프로젝트 기록 확인'})
                    try:
                        result = jobs.tool(job, user, name, args if isinstance(args, dict) else {}, base)
                        if name == 'propose_action' and isinstance(result, dict) and result.get('status') == 'ready' and result.get('action'):
                            ev.add({'t': 'action', 'v': result})
                    except HTTPException as e:
                        result = {'error': str(e.detail)}
                    except Exception as e:   # 도구 하나가 실패해도 모델이 다른 길을 찾게 알려 준다
                        result = {'error': f'도구를 실행하지 못했어요: {str(e)[:200]}'}
                    messages.append({'role': 'tool', 'tool_name': name, 'content': _result_text(result)})
        ev.add({'t': 'done', 'text': fix_days(answer), 'engine': KEY}, 'done')
    except TimeoutError:
        ev.add({'t': 'error', 'v': '회사 AI 응답 시간이 초과됐어요. 질문을 좁혀 다시 물어보세요.'}, 'error')
    except (OSError, urllib.error.URLError) as e:
        ev.add({'t': 'error', 'v': f'회사 AI 서버에 닿지 않아요. 잠시 뒤 다시 하거나 다른 AI를 고르세요. ({str(e)[:120]})'}, 'error')
    except Exception as e:
        ev.add({'t': 'error', 'v': f'회사 AI가 답하지 못했어요: {str(e)[:200]}'}, 'error')


def start(jobs, jid, user, base):
    threading.Thread(target=run, args=(jobs, jid, dict(user), base), daemon=True, name='local-ai-' + jid[:8]).start()


def recover(db_path):
    """서버를 다시 켜면 돌던 회사 AI 질문은 이어 갈 수 없다 → 실패로 닫는다(화면이 끝없이 기다리지 않게)."""
    with connection(db_path) as c:
        # 회사 AI가 하던 맡긴 일도 실패로 닫는다(「다시 맡기기」로 다시 보낼 수 있다)
        c.execute("UPDATE agent_tasks SET status='error',result=?,updated=? WHERE status='running' AND job_id IN "
                  "(SELECT id FROM automation_jobs WHERE engine=? AND status IN ('queued','running') AND connection_id IS NULL)",
                  ('서버를 다시 켜는 동안 회사 AI의 작업이 끊겼어요. 다시 맡겨 주세요.', time.time(), KEY))
        c.execute("UPDATE automation_jobs SET status='error',events=? WHERE engine=? AND status IN ('queued','running') AND connection_id IS NULL",
                  (json.dumps([{'t': 'error', 'v': '서버를 다시 켜는 동안 답이 끊겼어요. 다시 물어보세요.'}], ensure_ascii=False), KEY))
