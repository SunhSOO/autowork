"""에이전트 오피스: 사람마다 대표 에이전트 하나와, 분야별로 직접 꾸리는 팀(팀원 에이전트들).

- 대표 에이전트는 챗봇이다. 일봄 화면의 대화창과 Claude·Codex 연결 대화에서 대표가 응대하고,
  팀원에게 일을 나눠 맡긴다(team_delegate / work_agent_delegate).
- 팀원 에이전트는 역할·지침·권한(읽기만 / 기록까지)을 가진다. 맡긴 일은 「대기」로 쌓이고,
  그 직원 PC의 연결 프로그램(자기 Claude Code)이 하나씩 가져가 처리한다(automation_jobs 와 같은 실행기).
- 서버에는 Claude 자격 증명이 없다. 일은 맡긴 사람 본인의 PC·본인 Claude로만 돈다.
"""
import copy
import datetime as dt
import json
import time
import uuid

from fastapi import Depends, HTTPException, Request

from . import instructions, local_ai
from .db import connection
from .reports import now
from .security import authenticate
from . import pc_device

# 에이전트마다 고르는 AI. 맡긴 일은 그 직원 PC에 설치·로그인된 CLI로 처리된다(서버에는 어떤 AI 자격 증명도 없다).
ENGINES = {'claude': 'Claude', 'codex': 'Codex', 'gemini': 'Gemini'}
ENGINE_HELP = {'claude': 'Claude Code 설치·로그인', 'codex': 'Codex CLI 설치·로그인(codex login)', 'gemini': 'Gemini CLI + API 키(GEMINI_API_KEY) — 개인 Google 로그인은 Gemini CLI가 더 이상 받지 않음'}
STATUS = {'waiting': '대기', 'running': '작업 중', 'done': '완료', 'error': '실패', 'canceled': '취소'}
NAME_MAX, TEXT_MAX, REQUEST_MAX = 30, 2000, 8000

# 분야별 팀 예시. 만들 때 고르면 팀원까지 채워 주고, 고른 뒤 마음대로 고친다.
PRESETS = {
    # ---- 기본 6팀 (2.34.0 사용자 결정): 회사 서버(WEEKNOTE_AGENT_DEFAULTS=1)에서는 사람마다 한 번 자동으로 만들어진다 ----
    '기획': {'name': '기획팀', 'field': '사업·과업 기획', 'description': '과업 범위·일정·산출물 계획을 세우고 제안서·과업지시서 같은 기획 문서를 써요.', 'members': [
        {'name': '사업기획 담당', 'role': '과업 범위·WBS·일정 계획을 세우고 바뀐 결정을 반영해 계획을 갱신', 'instructions': '확정된 결정·과업지시서를 근거로 단계·산출물·일정을 표로 정리한다. 근거는 [[노트]]로.', 'can_write': True},
        {'name': '문서기획 담당', 'role': '제안서·과업지시서·착수계 같은 기획 문서 초안 작성(표준양식·발주처 양식)', 'instructions': '수주 프로젝트는 발주처 양식, 없으면 표준양식으로 쓴다. 근거 없는 칸은 비워 두고 알린다.', 'can_write': True}]},
    '개발': {'name': '개발팀', 'field': '개발·기술', 'description': '개발 진행·코드 구조·기술 이슈를 점검하고 기술 문서를 정리해요.', 'members': [
        {'name': '개발 현황 담당', 'role': 'WBS 개발 작업·GitHub 후보·개발 구조를 보고 진행·지연·위험을 정리', 'instructions': '작업 번호·담당·기한·상태를 표로, 원인은 작업 이력·GitHub에서 확인된 것만.', 'can_write': False},
        {'name': '기술문서 담당', 'role': 'API 명세·설계서·시험 결과 같은 기술 문서 초안 작성', 'instructions': '확정된 결정과 받은 자료에 있는 사실만 쓰고, 빠진 정보는 「확인 필요」로 남긴다.', 'can_write': True}]},
    '디자인': {'name': '디자인팀', 'field': '화면·시각 자료', 'description': '화면 구성·발표 자료·홍보물의 구성안과 문구를 만들어요.', 'members': [
        {'name': 'UI 담당', 'role': '요구사항에서 화면 목록·흐름·화면별 요소 구성안을 정리', 'instructions': '화면마다 목적·주요 요소·사용 흐름을 표로. 근거가 된 요구 원문을 붙인다.', 'can_write': False},
        {'name': '시각자료 담당', 'role': '발표 자료·홍보물의 장표 구성과 문구 초안 작성', 'instructions': '한 장에 한 메시지, 숫자는 확정된 것만. 장표별 제목·핵심 문장·넣을 그림을 적는다.', 'can_write': True}]},
    '마케팅': {'name': '마케팅팀', 'field': '홍보·제안', 'description': '사업 홍보 문구·보도자료·제안 발표 흐름을 준비해요.', 'members': [
        {'name': '홍보 담당', 'role': '보도자료·소개 문구·SNS 글 초안 작성', 'instructions': '과장하지 않고 확정된 성과·일정만 쓴다. 대상 독자와 핵심 메시지를 먼저 정한다.', 'can_write': True},
        {'name': '제안 전략 담당', 'role': '발주처 요구와 우리 강점을 맞춰 제안 포인트·발표 흐름을 정리', 'instructions': '평가 항목별로 대응 포인트와 근거를 표로 정리한다.', 'can_write': False}]},
    '법무': {'name': '법무팀', 'field': '계약·규정', 'description': '계약서·과업지시서·개인정보 조항을 검토하고 위험을 짚어요.', 'members': [
        {'name': '계약 검토 담당', 'role': '계약서·과업지시서·변경계약의 의무·기한·지체상금·대금 조건을 검토해 위험을 정리', 'instructions': '조항 번호를 붙여 위험·근거·고칠 문장을 제안한다. 법률 자문이 아님을 밝히고 최종 판단은 사람에게 맡긴다.', 'can_write': False},
        {'name': '규정 담당', 'role': '개인정보·보안·저작권 관련 확인 사항을 체크리스트로 정리', 'instructions': '확인된 사실과 확인이 필요한 항목을 나눠 적는다.', 'can_write': False}]},
    '회계': {'name': '회계팀', 'field': '예산·정산', 'description': '계약 금액·대금 지급·예산 집행과 정산 자료를 정리해요.', 'members': [
        {'name': '예산 담당', 'role': '계약 금액·선금·잔금·지급 일정과 집행 현황을 정리', 'instructions': '금액은 원 단위 그대로, 부가세 포함 여부를 밝힌다. 근거 문서를 [[노트]]로.', 'can_write': False},
        {'name': '정산 담당', 'role': '검수·정산에 필요한 서류 목록과 금액 대조표 초안 작성', 'instructions': '서류마다 준비 상태(있음·없음·확인 필요)를 표로 적는다.', 'can_write': True}]},
    '문서': {'name': '문서팀', 'field': '문서 작성', 'description': '보고서·회의록·산출물 초안을 쓰고 검토해요.', 'members': [
        {'name': '보고서 담당', 'role': '확정된 결정과 WBS로 보고서 초안을 쓰고 문서 목록에 등록', 'instructions': '확정된 결정만 사실로 쓰고, 근거 노트를 [[이름]]으로 남긴다. 표는 간결하게.', 'can_write': True},
        {'name': '검토 담당', 'role': '문서 초안이 확정된 결정·일정과 맞는지 확인하고 고칠 점을 정리', 'instructions': '틀린 숫자·날짜·누락을 항목별로 짚고, 고칠 문장을 제안한다.', 'can_write': False}]},
    '일정': {'name': '일정관리팀', 'field': '일정·WBS', 'description': 'WBS 진행을 점검하고 지연·마감 위험을 알려요.', 'members': [
        {'name': '일정 담당', 'role': '기한 초과·이번 주 마감·담당 없는 작업을 찾아 위험 순으로 정리', 'instructions': '작업 번호·담당·마감일을 표로. 원인은 작업 이력에서 확인된 것만.', 'can_write': False},
        {'name': '기록 담당', 'role': '요청받은 작업의 진행 메모를 작업 이력에 남김', 'instructions': '요청에 적힌 사실만 기록하고 추측하지 않는다.', 'can_write': True}]},
    '자료': {'name': '자료분석팀', 'field': '메일·회의록', 'description': '들어온 메일·회의록에서 바뀐 일정·범위를 찾아 정리해요.', 'members': [
        {'name': '변경 분석 담당', 'role': '검토 대기 중인 변경 후보와 근거 원문을 비교해 확정할지 판단 자료를 만듦', 'instructions': '후보마다 이전 값·새 값·근거·영향 받는 작업을 정리한다. 확정은 사람이 한다.', 'can_write': False},
        {'name': '회의록 담당', 'role': '회의록·통화 기록을 결정·할 일·담당으로 요약해 문서 초안으로 등록', 'instructions': '결정과 할 일을 나눠 쓰고 담당과 기한을 붙인다.', 'can_write': True}]},
    '품질': {'name': '품질팀', 'field': '검토·품질', 'description': '산출물과 결정이 서로 맞는지 교차 확인해요.', 'members': [
        {'name': '대조 담당', 'role': '현재 결정과 문서·WBS가 어긋난 곳을 찾음', 'instructions': '어긋난 곳마다 어느 쪽을 고쳐야 하는지 근거와 함께 적는다.', 'can_write': False}]},
}


def _text(value, field, maximum, required=False):
    text = value.strip() if isinstance(value, str) else ''
    if required and not text: raise HTTPException(422, f'{field}을(를) 입력하세요.')
    if len(text) > maximum: raise HTTPException(422, f'{field}은(는) {maximum}자까지 쓸 수 있어요.')
    return text


def engine_value(value):
    if value in (None, ''): return 'claude'
    if value == local_ai.KEY and local_ai.enabled(): return value   # 회사 AI: PC 없이 서버가 처리한다(server/agent_routing.py)
    if value not in ENGINES: raise HTTPException(422, 'AI는 Claude·Codex·Gemini·회사 AI 중에서 고르세요.')
    return value


def engine_name(key):
    return local_ai.NAME if key == local_ai.KEY else ENGINES.get(key or 'claude', key)


def reported_engines(value, ready):
    """연결 프로그램이 알려 준 이 PC의 AI 준비 상태. 예전 프로그램은 알려 주지 않으므로 Claude 하나로 본다."""
    if isinstance(value, dict): return {k: value.get(k) is True for k in ENGINES}
    return {'claude': bool(ready), 'codex': False, 'gemini': False}


def live_workers(c, user_id, within=30, device=True):
    """이 계정으로 연결된 PC 가운데 지금 켜져 있는 것(최근 30초 안에 물어 온 것). 준비된 PC·최근 것 먼저.
    로그인한 본인의 요청이고 이 브라우저가 놓인 PC를 알면(server/pc_device.py) 그 PC가 맨 앞(다른 계정으로 설치된 연결이어도)."""
    rows = c.execute('SELECT w.* FROM automation_workers w JOIN connections k ON k.id=w.connection_id WHERE w.user_id=? AND w.seen>? AND k.revoked=0 AND k.expires>? '
                     'ORDER BY w.ready DESC, w.seen DESC', (user_id, time.time() - within, time.time())).fetchall()
    d = pc_device.device_row(c, user_id) if device else None
    if d and d['ready']: rows = [d] + [r for r in rows if r['connection_id'] != d['connection_id']]
    return rows


def best_worker(c, user_id, device=True):
    """화면에 보여 줄 PC 하나: (이 자리 PC) → 켜져 있고 준비된 것 → 켜져 있는 것 → 마지막으로 연결됐던 것."""
    rows = live_workers(c, user_id, device=device)
    if rows: return rows[0]
    return c.execute('SELECT w.* FROM automation_workers w JOIN connections k ON k.id=w.connection_id WHERE w.user_id=? AND k.revoked=0 ORDER BY w.seen DESC LIMIT 1', (user_id,)).fetchone()


def engines_of(row):
    try: return reported_engines(json.loads(row['engines']) if row['engines'] else None, row['ready'])
    except ValueError: return reported_engines(None, row['ready'])


def worker_engines(c, user_id):
    """켜져 있는 내 PC들 어디서든 쓸 수 있는 AI."""
    out = {k: False for k in ENGINES}
    for row in live_workers(c, user_id):
        if row['ready']:
            for k, ok in engines_of(row).items(): out[k] = out[k] or ok
    return out


def worker_for(c, user_id, engine, prefer=None):
    """이 AI로 답할 PC 하나(켜져 있고 준비됨). 같은 대화를 이어 온 PC가 있으면 그 PC."""
    rows = [r for r in live_workers(c, user_id) if r['ready'] and engines_of(r).get(engine)]
    d = pc_device.device_row(c, user_id)
    if d and rows and rows[0]['connection_id'] == d['connection_id']: return rows[0]   # 지금 앉아 있는 PC가 먼저
    for r in rows:
        if prefer is not None and r['connection_id'] == prefer: return r
    return rows[0] if rows else None


def lead_engine(c, user):
    return ensure_lead(c, user).get('engine') or 'claude'


def ensure_lead(c, user):
    row = c.execute('SELECT * FROM agents WHERE user_id=? AND lead=1', (user['id'],)).fetchone()
    if row: return dict(row)
    c.execute('INSERT INTO agents(user_id,team_id,lead,name,role,instructions,can_write,created) VALUES(?,NULL,1,?,?,?,1,?)',
              (user['id'], f"{user['name']}의 대표", '요청을 듣고 직접 답하거나, 맞는 팀원에게 일을 나눠 맡기고 결과를 모아 보고', '', time.time()))
    return dict(c.execute('SELECT * FROM agents WHERE user_id=? AND lead=1', (user['id'],)).fetchone())


DEFAULT_TEAMS = ('기획', '개발', '디자인', '마케팅', '법무', '회계')


def seed_default_teams(c, user):
    """회사 서버: 사람마다 기본 6팀을 한 번 만든다(이미 같은 이름의 팀이 있으면 건너뜀). 지운 팀은 다시 만들지 않는다."""
    import os
    if os.environ.get('WEEKNOTE_AGENT_DEFAULTS') != '1': return
    c.execute('CREATE TABLE IF NOT EXISTS agent_seeded(user_id INTEGER PRIMARY KEY, at REAL NOT NULL)')
    if c.execute('SELECT 1 FROM agent_seeded WHERE user_id=?', (user['id'],)).fetchone(): return
    have = {r['name'] for r in c.execute('SELECT name FROM agent_teams WHERE user_id=?', (user['id'],))}
    for key in DEFAULT_TEAMS:
        p = PRESETS[key]
        if p['name'] in have: continue
        tid = c.execute('INSERT INTO agent_teams(user_id,name,field,description,created) VALUES(?,?,?,?,?)', (user['id'], p['name'], p['field'], p['description'], time.time())).lastrowid
        for m in p['members']:
            c.execute('INSERT INTO agents(user_id,team_id,lead,name,role,instructions,can_write,engine,created) VALUES(?,?,0,?,?,?,?,?,?)',
                      (user['id'], tid, m['name'], m['role'], m['instructions'], int(m['can_write']), 'claude', time.time()))
    c.execute('INSERT INTO agent_seeded(user_id,at) VALUES(?,?)', (user['id'], time.time()))


def roster(c, user):
    lead = ensure_lead(c, user)
    seed_default_teams(c, user)
    teams = [dict(t) for t in c.execute('SELECT * FROM agent_teams WHERE user_id=? ORDER BY id', (user['id'],))]
    members = [dict(a) for a in c.execute('SELECT * FROM agents WHERE user_id=? AND lead=0 ORDER BY id', (user['id'],))]
    busy = {r['agent_id']: r['n'] for r in c.execute("SELECT agent_id,COUNT(*) n FROM agent_tasks WHERE user_id=? AND status IN ('waiting','running') GROUP BY agent_id", (user['id'],))}
    for a in [lead] + members: a['can_write'] = bool(a['can_write']); a['open_tasks'] = busy.get(a['id'], 0)
    for t in teams: t['agents'] = [a for a in members if a['team_id'] == t['id']]
    return lead, teams


def task_view(row, names):
    t = dict(row)
    t['status_label'] = STATUS.get(t['status'], t['status']); t['agent'] = names.get(t['agent_id'], '(삭제된 에이전트)')
    t.pop('prompt', None)
    # ran_engine: 실제로 처리한 AI. 팀원의 AI를 쓸 수 없어 다른 AI가 대신 처리했으면 engine 과 다르다(server/agent_routing.py).
    t['engine'] = t.get('engine') or 'claude'
    t['ran_engine'] = t.get('ran_engine') or ''
    t['ai_name'] = engine_name(t['engine'])
    t['ran_ai_name'] = engine_name(t['ran_engine']) if t['ran_engine'] else ''
    return t


def tasks(c, user, limit=60, task_id=None):
    names = {a['id']: a['name'] for a in c.execute('SELECT id,name FROM agents WHERE user_id=?', (user['id'],))}
    if task_id is not None:
        row = c.execute(TASK_SQL + ' WHERE t.id=? AND t.user_id=?', (task_id, user['id'])).fetchone()
        if not row: raise HTTPException(404, '맡긴 일을 찾을 수 없어요.')
        return task_view(row, names)
    return [task_view(r, names) for r in c.execute(TASK_SQL + ' WHERE t.user_id=? ORDER BY t.id DESC LIMIT ?', (user['id'], limit))]


TASK_SQL = 'SELECT t.*, j.engine AS ran_engine FROM agent_tasks t LEFT JOIN automation_jobs j ON j.id=t.job_id'


def ai_choices(c, user):
    """에이전트마다 고를 AI·모델·노력. 모델은 내 PC의 연결 프로그램이 알려 준 내 계정(로그인한 본인 아이디)의 목록(server/chat_sessions.py)."""
    from . import chat_sessions as cs
    ready = worker_engines(c, user['id'])
    out = [{'key': k, 'name': v, 'ready': bool(ready.get(k)), 'help': ENGINE_HELP[k],
            'models': [{'key': m, 'name': n} for m, n in cs.model_list(c, user['id'], k)],
            'efforts': [{'key': e, 'name': cs.EFFORT_NAMES[e]} for e in [''] + cs.EFFORTS.get(k, [])] if cs.EFFORTS.get(k) else []}
           for k, v in ENGINES.items()]
    if local_ai.enabled():   # 회사 AI: PC 없이 이 서버가 처리한다. 모델 목록은 요청 앞에서 미리 받아 둔 것(mount_agents user_dep)
        out.append({'key': local_ai.KEY, 'name': local_ai.NAME, 'ready': local_ai.available(), 'server': True, 'help': local_ai.HELP,
                    'models': [{'key': m, 'name': n} for m, n in local_ai.model_choices()],
                    'efforts': [{'key': e, 'name': cs.EFFORT_NAMES.get(e, e)} for e in [''] + cs.EFFORTS[local_ai.KEY]]})
    return out


def ai_values(c, user, body, current=None):
    """설정 창이 보낸 AI·모델·노력을 확인한다. 보내지 않은 값은 지금 값을 그대로(AI를 바꾸면 모델·노력은 기본으로)."""
    from . import chat_sessions as cs
    cur = current or {}
    engine = engine_value(body.get('engine', cur.get('engine') or 'claude'))
    same = engine == (cur.get('engine') or 'claude')
    model = str(body['model'] if 'model' in body else (cur.get('model') or '') if same else '')
    effort = str(body['effort'] if 'effort' in body else (cur.get('effort') or '') if same else '')
    model = cs.model_value(engine, model, c, user['id'])
    effort = cs.effort_value(engine, effort) if cs.EFFORTS.get(engine) else ''
    return {'engine': engine, 'model': model, 'effort': effort}


def ai_label(a):
    from . import chat_sessions as cs
    return f"{engine_name(a.get('engine') or 'claude')} · {cs.model_label(a.get('engine') or 'claude', a.get('model') or '', a.get('effort') or '')}"


def overview(c, user):
    expire(c, user['id'])   # PC가 꺼져 poll이 없어도 오래된 「작업 중」은 정리한다
    lead, teams = roster(c, user)
    engines = worker_engines(c, user['id'])
    local = local_ai.enabled()
    return {'lead': lead, 'teams': teams, 'tasks': tasks(c, user), 'pc_ready': any(engines.values()), 'pc_engines': engines,
            'local_ready': local and local_ai.available(),   # 회사 AI: PC가 꺼져 있어도 맡긴 일을 처리한다
            'engines': [{'key': k, 'name': v, 'help': ENGINE_HELP[k]} for k, v in ENGINES.items()]
                       + ([{'key': local_ai.KEY, 'name': local_ai.NAME, 'help': local_ai.HELP, 'server': True}] if local else []), 'ai': ai_choices(c, user), 'presets': [{'key': k, **{x: v[x] for x in ('name', 'field', 'description')}, 'members': len(v['members'])} for k, v in PRESETS.items()],
            'status': STATUS}


# ---------------- 에이전트에게 주는 지침 ----------------
def roster_text(lead, teams):
    lines = []
    for t in teams:
        lines.append(f"- {t['name']} ({t['field'] or '분야 없음'})" + (f": {t['description']}" if t['description'] else ''))
        for a in t['agents']:
            lines.append(f"  - [{a['id']}] {a['name']} — {a['role'] or '역할 없음'} ({'기록까지' if a['can_write'] else '읽기만'}, {ai_label(a)})")
    return '\n'.join(lines) or '(아직 팀이 없음 — 웹의 「에이전트 오피스」에서 팀을 만들 수 있다고 안내해)'


def lead_block(user, lead, teams):
    return '\n'.join([
        '', '# 너는 대표 에이전트야',
        f"이름: {lead['name']}. {user['name']}의 대표 에이전트로, 요청을 듣고 직접 답하거나 팀원 에이전트에게 일을 나눠 맡겨.",
        '팀원에게 맡길 때 agent_id는 아래 팀원 중에서 골라. 대표인 너 자신에게는 맡길 수 없어.',
        *([f"대표 지침: {lead['instructions']}"] if lead['instructions'] else []),
        '내 팀 (대괄호 숫자가 agent_id):', roster_text(lead, teams),
        '팀원에게 맡기는 법: team_delegate 도구(agent_id, request, title). 맡긴 일은 사용자 PC에서 차례로 처리되고 결과는 team_status 로 확인해.',
        '너는 이 직원에게 보고하는 에이전트야. 직원은 모드를 고르지 않고 너와 대화만 해. 조회 한두 번으로 끝나는 질문은 직접 답하고, 오래 걸리거나(문서 쓰기·여러 자료 검토) 팀원의 분야인 일, 「맡겨 줘·뒤에서 해 줘·끝나면 알려 줘」라는 말은 team_delegate 로 넘겨.',
        '넘긴 뒤에는 누구에게 무엇을 넘겼는지 한두 줄로 알리고 「끝나면 이 대화에서 보고할게요」라고 말해. 결과는 끝나면 대화창에 보고로 뜨고, 사용자가 물으면 team_status·team_result 로 확인해 정리해 줘.',
        '업무가 들어오거나 지시를 받으면 먼저 필요한 분야를 정하고 **그 분야 팀에만** 맡겨. 예: 계약 조항 검토 → 법무팀, 금액·정산 → 회계팀, 화면 구성 → 디자인팀, 일정·범위 계획 → 기획팀, 개발 진행 → 개발팀, 홍보 문구 → 마케팅팀.',
        '한 팀으로 되는 일은 한 팀만 써. 여러 분야가 필요하면 필요한 팀에만 나눠 맡기고, 앞 팀의 결과가 필요한 일은 결과를 받은 뒤 다음 팀 request 에 넣어. 관련 없는 팀은 부르지 마.',
        '맡길 때는 「필요한 팀: ○○팀(이유)」을 먼저 한 줄로 밝혀.',
        '사람(다른 직원)에게 맡기라는 말이면 팀원이 아니라 work_order_person: 같은 프로젝트 참여자에게 업무 지시를 보내. 먼저 미리보기를 보여 주고 보내라는 답을 받은 뒤 confirmed=true. 보낸 지시·받은 지시는 work_list_orders, 받은 지시에 답하라는 말이면 work_order_reply.',
        '팀원에게 주는 request 에는 필요한 맥락(무엇을, 어떤 형식으로, 기준)을 빠짐없이 적어. 팀원은 대화를 볼 수 없어.',
    ])


def member_block(user, agent, team):
    return '\n'.join([
        '', '# 너는 팀원 에이전트야 (대화가 아니라 맡겨진 일)',
        f"{user['name']}의 '{team['name'] if team else '팀'}'({(team or {}).get('field') or '분야 없음'}) 팀원 에이전트 '{agent['name']}'.",
        f"역할: {agent['role'] or '맡겨진 일 처리'}",
        *([f"지침: {agent['instructions']}"] if agent['instructions'] else []),
        '되묻지 말고, 기록으로 확인할 수 있는 범위에서 끝까지 처리해. 확인할 수 없는 것은 "확인 필요"로 남겨.',
        '마지막 답은 맡긴 사람에게 말로 보고하듯 쓴다: 첫 문단에 결론을 한두 문장으로, 그다음 필요한 것만 ### 확인한 내용(근거 [[노트]]) · ### 남은 문제(없으면 뺀다). 짧고 분명하게, 한국어 해요체로.',
        ('작업 메모(work_add_task_note)·문서 초안 등록(work_save_document)은 맡겨진 일에 필요할 때 써도 돼. 등록했다면 무엇을 등록했는지 보고에 적어.'
         if agent['can_write'] else '너는 읽기만 할 수 있어. 기록을 남기는 도구는 없다.'),
    ])


def build_prompt(project, user, agent, team, lead_teams=None):
    """화면 대화와 같은 규칙(server/instructions.py) + 이 에이전트의 역할."""
    base = instructions.task(dt.date.today().isoformat(), user['name'], project)
    if agent['lead']:
        lead, teams = lead_teams
        return base + '\n' + lead_block(user, lead, teams) + '\n' + LEAD_TASK_BLOCK
    return base + '\n' + member_block(user, agent, team)


# 화면 「맡기기」로 대표에게 준 일은 대화가 아니다. 확인해 줄 사람이 없어 확인이 필요한 도구는 받지 않는다(server/chat_scope.py).
LEAD_TASK_BLOCK = '\n'.join([
    '# 지금은 대화가 아니라 맡겨진 일이야',
    '사용자는 이 일을 맡기고 자리를 떴어. 되묻지 말고, 기록으로 확인할 수 있는 범위에서 끝까지 처리해.',
    '작업 등록·수정, 변경 확정·반려, 제출본 확정, 주간보고 제출처럼 사람이 확인해야 하는 일은 하지 말고,',
    '무엇을 어떻게 바꾸면 되는지 정리해 "### 확인이 필요한 일"에 적어. 사용자가 읽고 대화창에서 실행한다.',
    '마지막 답은 맡긴 사람에게 말로 보고하듯 쓴다: 첫 문단에 결론을 한두 문장으로, 그다음 필요한 것만 ### 확인한 내용(근거 [[노트]]) · ### 확인이 필요한 일(없으면 뺀다). 짧고 분명하게, 한국어 해요체로.',
])


def check_project(runtime, project):
    if not isinstance(project, str) or not project.strip(): raise HTTPException(422, '프로젝트를 고르세요.')
    w = runtime.activate()
    with w.LOCK:
        w.CFG.clear(); w.CFG.update(w.core.load_config(runtime.root / 'config/config.yaml'))
        runtime.project(w, project)
    return w


def add_task(db_path, runtime, user, body, origin='web', parent=None):
    """일 맡기기: 대기로 쌓는다. 실제 실행은 그 직원 PC가 가져갈 때(next_job)."""
    request = _text(body.get('request'), '맡길 일', REQUEST_MAX, True)
    title = _text(body.get('title'), '제목', 80) or request.splitlines()[0][:60]
    project = body.get('project')
    with connection(db_path) as c:
        lead, teams = roster(c, user)
        agent = c.execute('SELECT * FROM agents WHERE id=? AND user_id=?', (body.get('agent_id'), user['id'])).fetchone()
        if not agent: raise HTTPException(404, '에이전트를 찾을 수 없어요.')
        if agent['lead'] and origin != 'web': raise HTTPException(400, '대표에게는 다시 맡길 수 없어요. 팀원의 agent_id를 고르세요.')
        agent = dict(agent); agent['can_write'] = bool(agent['can_write'])
        team = next((t for t in teams if t['id'] == agent['team_id']), None)
    check_project(runtime, project)
    text = build_prompt(project, user, agent, team, (lead, teams))
    with connection(db_path) as c:
        if c.execute("SELECT COUNT(*) FROM agent_tasks WHERE user_id=? AND status='waiting'", (user['id'],)).fetchone()[0] >= 30:
            raise HTTPException(429, '대기 중인 일이 30건이에요. 끝난 뒤에 더 맡기세요.')
        tid = c.execute('INSERT INTO agent_tasks(user_id,agent_id,project,title,request,status,created,updated,origin,parent_id,prompt,engine,model,effort) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (user['id'], agent['id'], project, title, request, 'waiting', time.time(), time.time(), origin, parent, text, agent.get('engine') or 'claude',
                         agent.get('model') or '', agent.get('effort') or '')).lastrowid
        made = tasks(c, user, task_id=tid)
    if made['engine'] == local_ai.KEY:   # 회사 AI 팀원의 일은 PC를 기다리지 않고 서버가 바로 시작한다
        from .agent_routing import local_tick
        local_tick(db_path)
        with connection(db_path) as c: made = tasks(c, user, task_id=tid)
    return made


# ---------------- 실행기 연결 (server/automation_jobs.py 가 부른다) ----------------
def next_job(c, user_id, connection_id, engines=None):
    """PC가 쉬고 있을 때 가장 오래 기다린 일을 실행 요청으로 바꾼다. 같은 DB 트랜잭션 안에서 부른다."""
    if c.execute("SELECT 1 FROM automation_jobs WHERE user_id=? AND status IN ('queued','running') AND created>?", (user_id, time.time() - 900)).fetchone():
        return None
    # 그 PC에서 쓸 수 있는 AI의 일만 가져간다. 다른 AI의 일은 그 AI가 준비된 PC가 켜질 때까지 기다린다.
    # 켜진 내 PC 어디에서도 못 쓰는 AI의 일은 이 PC의 AI가 대신 처리한다(server/agent_routing.py).
    from .agent_routing import pick_for_pc, job_values
    usable = [k for k, ok in (engines or {'claude': True}).items() if ok and k in ENGINES]
    if not usable: return None
    t, engine = pick_for_pc(c, user_id, usable)
    if not t: return None
    model, effort = job_values(t, engine)
    jid = uuid.uuid4().hex
    c.execute('INSERT INTO automation_jobs(id,user_id,project,message,session,resume,status,connection_id,created,system_prompt,agent_task_id,engine,model,effort) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (jid, user_id, t['project'], t['request'], str(uuid.uuid4()), 0, 'running', connection_id, time.time(), t['prompt'], t['id'], engine, model, effort))
    c.execute("UPDATE agent_tasks SET status='running',job_id=?,updated=? WHERE id=?", (jid, time.time(), t['id']))
    return c.execute('SELECT * FROM automation_jobs WHERE id=?', (jid,)).fetchone()


def finish(c, job, events, status):
    """실행이 끝나면 맡긴 일에 결과를 남긴다."""
    if not job.get('agent_task_id'): return
    done = next((e for e in reversed(events) if e.get('t') == 'done'), None)
    text = (done or {}).get('text') or ''.join(str(e.get('v', '')) for e in events if e.get('t') == 'text')
    if status == 'error': text = next((str(e.get('v')) for e in reversed(events) if e.get('t') == 'error'), '처리하지 못했어요.')
    c.execute('UPDATE agent_tasks SET status=?,result=?,updated=? WHERE id=?', (status, text[:60000], time.time(), job['agent_task_id']))
    # 메신저에서 찾은 업무 지시였으면 그 대화방에 결과를 남긴다(server/messenger_agent.py)
    from .messenger_agent import task_finished
    task_finished(c, job['agent_task_id'], status, text)


def expire(c, user_id):
    """PC가 15분 넘게 끝내지 못한 일은 실패로."""
    c.execute("UPDATE agent_tasks SET status='error',result='PC 응답 시간이 초과됐어요. 다시 맡겨 주세요.',updated=? WHERE user_id=? AND status='running' AND updated<?",
              (time.time(), user_id, time.time() - 900))


LEAD_TOOLS = [
    {'name': 'team_status', 'description': '내 팀·팀원 에이전트(agent_id)와 최근 맡긴 일의 상태·결과 요약을 본다.',
     'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False}},
    {'name': 'team_delegate', 'description': '팀원 에이전트에게 일을 맡긴다. 사용자 PC에서 차례로 처리되며 결과는 team_status 로 본다. 팀원은 대화를 볼 수 없으니 request 에 맥락을 빠짐없이 쓴다.',
     'inputSchema': {'type': 'object', 'properties': {'agent_id': {'type': 'integer'}, 'request': {'type': 'string', 'minLength': 1, 'maxLength': REQUEST_MAX},
                                                      'title': {'type': 'string', 'maxLength': 80}}, 'required': ['agent_id', 'request'], 'additionalProperties': False}},
    {'name': 'team_result', 'description': '맡긴 일 하나의 전체 결과를 본다.',
     'inputSchema': {'type': 'object', 'properties': {'task_id': {'type': 'integer'}}, 'required': ['task_id'], 'additionalProperties': False}},
]


def lead_tools(home=False):
    """처음 화면 대화는 프로젝트가 정해져 있지 않아 team_delegate에 맡길 프로젝트를 받는다."""
    if not home: return LEAD_TOOLS
    out = copy.deepcopy(LEAD_TOOLS)
    schema = out[1]['inputSchema']
    schema['properties']['project'] = {'type': 'string', 'description': 'work_list_projects가 알려 준 프로젝트 이름 그대로'}
    schema['required'].append('project')
    return out


def lead_tool(db_path, runtime, job, user, name, args):
    if name == 'team_status':
        with connection(db_path) as c:
            lead, teams = roster(c, user)
            recent = [{k: t[k] for k in ('id', 'agent', 'title', 'status_label', 'project')} | {'result': (t['result'] or '')[:400]} for t in tasks(c, user, 15)]
        return {'teams': roster_text(lead, teams), 'recent_tasks': recent}
    if name == 'team_delegate':
        project = job['project'] or args.get('project')   # 처음 화면 대화는 프로젝트를 인자로 받는다
        made = add_task(db_path, runtime, user, {**args, 'project': project}, origin='lead', parent=job.get('agent_task_id'))
        return {'message': f"「{made['agent']}」에게 맡겼어요(#{made['id']}). PC에서 차례로 처리돼요.", 'task_id': made['id']}
    if name == 'team_result':
        with connection(db_path) as c:
            t = tasks(c, user, task_id=args.get('task_id'))
        return {k: t[k] for k in ('id', 'agent', 'title', 'status_label', 'result')}
    raise HTTPException(400, '허용되지 않은 업무 도구예요.')


def chat_block(db_path, user):
    """화면 대화창도 대표 에이전트가 응대한다."""
    with connection(db_path) as c:
        lead, teams = roster(c, user)
    return lead_block(user, lead, teams)


# ---------------- 화면 API ----------------
def audit(c, u, action, target):
    c.execute('INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,?)', (u['id'], action, str(target), now()))


def mount_agents(app, db_path, runtime):
    # 로그인 확인만 짧게 하고 DB를 놓는다(Depends(db)처럼 요청 내내 쓰기 잠금을 잡지 않는다).
    def user_dep(request: Request):
        local_ai.models()   # 회사 AI 모델 목록은 DB 거래 밖에서 미리 받아 둔다(30초 기억). 거래 안에서 올라마를 기다리지 않게
        with connection(db_path) as c: return authenticate(c, request)

    def member_values(body, partial=False):
        out = {}
        if not partial or 'name' in body: out['name'] = _text(body.get('name'), '이름', NAME_MAX, True)
        if not partial or 'role' in body: out['role'] = _text(body.get('role'), '역할', TEXT_MAX)
        if not partial or 'instructions' in body: out['instructions'] = _text(body.get('instructions'), '지침', TEXT_MAX)
        if not partial or 'can_write' in body: out['can_write'] = 1 if body.get('can_write') is True else 0
        return out

    def own(c, table, rid, uid, what):
        row = c.execute(f'SELECT * FROM {table} WHERE id=? AND user_id=?', (rid, uid)).fetchone()
        if not row: raise HTTPException(404, f'{what}을(를) 찾을 수 없어요.')
        return dict(row)

    @app.get('/api/agents')
    def agents_overview(u=Depends(user_dep)):
        with connection(db_path) as c: return overview(c, u)

    @app.put('/api/agents/lead')
    def agents_lead(body: dict, u=Depends(user_dep)):
        with connection(db_path) as c:
            lead = ensure_lead(c, u)
            ai = ai_values(c, u, body, lead)
            c.execute('UPDATE agents SET name=?,instructions=?,engine=?,model=?,effort=? WHERE id=?', (_text(body.get('name'), '이름', NAME_MAX, True), _text(body.get('instructions'), '지침', TEXT_MAX),
                                                                                                    ai['engine'], ai['model'], ai['effort'], lead['id']))
            return overview(c, u)

    @app.post('/api/agents/teams')
    def agents_team_add(body: dict, u=Depends(user_dep)):
        preset = PRESETS.get(body.get('preset')) if body.get('preset') else None
        if body.get('preset') and not preset: raise HTTPException(404, '팀 예시를 찾을 수 없어요.')
        name = _text(body.get('name') or (preset or {}).get('name'), '팀 이름', NAME_MAX, True)
        field = _text(body.get('field') or (preset or {}).get('field'), '분야', NAME_MAX)
        desc = _text(body.get('description') or (preset or {}).get('description'), '설명', TEXT_MAX)
        with connection(db_path) as c:
            if c.execute('SELECT COUNT(*) FROM agent_teams WHERE user_id=?', (u['id'],)).fetchone()[0] >= 20: raise HTTPException(429, '팀은 20개까지 만들 수 있어요.')
            ensure_lead(c, u)
            tid = c.execute('INSERT INTO agent_teams(user_id,name,field,description,created) VALUES(?,?,?,?,?)', (u['id'], name, field, desc, time.time())).lastrowid
            ai = ai_values(c, u, body)
            for m in (preset or {}).get('members', []):
                c.execute('INSERT INTO agents(user_id,team_id,lead,name,role,instructions,can_write,engine,model,effort,created) VALUES(?,?,0,?,?,?,?,?,?,?,?)',
                          (u['id'], tid, m['name'], m['role'], m['instructions'], int(m['can_write']), ai['engine'], ai['model'], ai['effort'], time.time()))
            audit(c, u, 'agent_team_created', name)
            return overview(c, u)

    @app.put('/api/agents/teams/{tid}')
    def agents_team_edit(tid: int, body: dict, u=Depends(user_dep)):
        with connection(db_path) as c:
            own(c, 'agent_teams', tid, u['id'], '팀')
            c.execute('UPDATE agent_teams SET name=?,field=?,description=? WHERE id=?',
                      (_text(body.get('name'), '팀 이름', NAME_MAX, True), _text(body.get('field'), '분야', NAME_MAX), _text(body.get('description'), '설명', TEXT_MAX), tid))
            return overview(c, u)

    @app.delete('/api/agents/teams/{tid}')
    def agents_team_delete(tid: int, u=Depends(user_dep)):
        with connection(db_path) as c:
            team = own(c, 'agent_teams', tid, u['id'], '팀')
            ids = [r['id'] for r in c.execute('SELECT id FROM agents WHERE team_id=? AND user_id=?', (tid, u['id']))]
            if ids and c.execute(f"SELECT 1 FROM agent_tasks WHERE status='running' AND agent_id IN ({','.join('?' * len(ids))})", ids).fetchone():
                raise HTTPException(409, '이 팀의 에이전트가 일하는 중이에요. 끝난 뒤에 지우세요.')
            if ids: c.execute(f"UPDATE agent_tasks SET status='canceled',updated=? WHERE status='waiting' AND agent_id IN ({','.join('?' * len(ids))})", [time.time(), *ids])
            c.execute('DELETE FROM agents WHERE team_id=? AND user_id=?', (tid, u['id'])); c.execute('DELETE FROM agent_teams WHERE id=?', (tid,))
            audit(c, u, 'agent_team_deleted', team['name'])
            return overview(c, u)

    @app.post('/api/agents/members')
    def agents_member_add(body: dict, u=Depends(user_dep)):
        with connection(db_path) as c:
            own(c, 'agent_teams', body.get('team_id'), u['id'], '팀')
            if c.execute('SELECT COUNT(*) FROM agents WHERE team_id=?', (body.get('team_id'),)).fetchone()[0] >= 12: raise HTTPException(429, '한 팀에 에이전트는 12명까지예요.')
            v = member_values(body); ai = ai_values(c, u, body)
            c.execute('INSERT INTO agents(user_id,team_id,lead,name,role,instructions,can_write,engine,model,effort,created) VALUES(?,?,0,?,?,?,?,?,?,?,?)',
                      (u['id'], body['team_id'], v['name'], v['role'], v['instructions'], v['can_write'], ai['engine'], ai['model'], ai['effort'], time.time()))
            return overview(c, u)

    @app.put('/api/agents/members/{aid}')
    def agents_member_edit(aid: int, body: dict, u=Depends(user_dep)):
        with connection(db_path) as c:
            a = own(c, 'agents', aid, u['id'], '에이전트')
            if a['lead']: raise HTTPException(400, '대표 에이전트는 대표 설정에서 고치세요.')
            v = member_values(body, partial=True)
            if {'engine', 'model', 'effort'} & set(body): v.update(ai_values(c, u, body, a))
            if 'team_id' in body: own(c, 'agent_teams', body['team_id'], u['id'], '팀'); v['team_id'] = body['team_id']
            if v: c.execute(f"UPDATE agents SET {','.join(k + '=?' for k in v)} WHERE id=?", [*v.values(), aid])
            return overview(c, u)

    @app.delete('/api/agents/members/{aid}')
    def agents_member_delete(aid: int, u=Depends(user_dep)):
        with connection(db_path) as c:
            a = own(c, 'agents', aid, u['id'], '에이전트')
            if a['lead']: raise HTTPException(400, '대표 에이전트는 지울 수 없어요.')
            if c.execute("SELECT 1 FROM agent_tasks WHERE agent_id=? AND status='running'", (aid,)).fetchone(): raise HTTPException(409, '이 에이전트가 일하는 중이에요. 끝난 뒤에 지우세요.')
            c.execute("UPDATE agent_tasks SET status='canceled',updated=? WHERE agent_id=? AND status='waiting'", (time.time(), aid))
            c.execute('DELETE FROM agents WHERE id=?', (aid,))
            return overview(c, u)

    @app.post('/api/agents/tasks')
    def agents_task_add(body: dict, u=Depends(user_dep)):
        made = add_task(db_path, runtime, u, body)
        with connection(db_path) as c: audit(c, u, 'agent_task_created', made['id'])
        return made

    @app.get('/api/agents/tasks/{task_id}')
    def agents_task(task_id: int, u=Depends(user_dep)):
        with connection(db_path) as c: return tasks(c, u, task_id=task_id)

    @app.post('/api/agents/tasks/{task_id}/cancel')
    def agents_task_cancel(task_id: int, u=Depends(user_dep)):
        with connection(db_path) as c:
            t = own(c, 'agent_tasks', task_id, u['id'], '맡긴 일')
            if t['status'] not in ('waiting', 'running'): raise HTTPException(409, '이미 끝난 일이에요.')
            if t['status'] == 'running' and t['job_id']:
                # PC가 보내는 나머지 진행 알림은 끝난 요청이라 받지 않는다.
                c.execute("UPDATE automation_jobs SET status='error',events=? WHERE id=? AND status IN ('queued','running')",
                          (json.dumps([{'t': 'error', 'v': '사용자가 중지했어요.'}], ensure_ascii=False), t['job_id']))
            c.execute("UPDATE agent_tasks SET status='canceled',updated=? WHERE id=?", (time.time(), task_id))
            return tasks(c, u, task_id=task_id)
