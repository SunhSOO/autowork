"""대화창에서 쓰는 도구: 문서 받기(양식·05-1 주간보고·PC에 저장), 대화창 첨부, 일정 달력·WBS 간트.

달력과 첨부 칸은 MCP Apps(ui:// 화면)로 대화창 안에 그린다. 화면을 그리지 못하는 앱(Codex 등)을 위해
같은 결과에 markdown(달력 표·글자 간트)을 함께 돌려준다. 화면 파일은 connectors/ui/ 에 있고 서버가 연결 프로그램에 내려준다.
"""
import calendar as cal
import re
from datetime import date, timedelta
from pathlib import Path

from fastapi import HTTPException

from .automation_tools import PROJECT, SENT_FILE, add_files, pick, tool

UI_DIR = Path(__file__).resolve().parent.parent / 'connectors' / 'ui'
UI = {'ui://gailab/calendar': ('calendar.html', '일정 달력·WBS 간트'), 'ui://gailab/attach': ('attach.html', '프로젝트 자료 첨부')}
WEEKDAYS = '월화수목금토일'
STATUS = {'todo': '시작 전', 'in_progress': '진행 중', 'done': '완료'}


def ui_resources():
    """연결 프로그램이 resources/list·read 로 그대로 넘길 화면 목록."""
    out = []
    for uri, (file, name) in UI.items():
        out.append({'uri': uri, 'name': name, 'mimeType': 'text/html;profile=mcp-app', 'text': (UI_DIR / file).read_text(encoding='utf-8'),
                    '_meta': {'ui': {'prefersBorder': True, 'csp': {'connectDomains': [], 'resourceDomains': []}}}})
    return out


# ---------------- 문서 받기 ----------------
@tool('work_list_forms', '표준용역체계 양식(86종)을 단계·이름으로 찾고 받기 링크(한글 hwpx·hwp, PDF, 엑셀)를 돌려줍니다. '
      '우리가 수주처일 때와 발주처일 때 쓰는 양식이 다르다: role(수주·발주)을 주거나 project를 주면 그 프로젝트에 정해 둔 우리 역할로 거른다. '
      'query 없이 부르면 단계 목록과 단계별 양식 수만 돌려줍니다. project를 주면 그 프로젝트에 등록된 발주처 양식(client_forms)도 같이 돌려줍니다 — 수주 프로젝트는 이것이 먼저입니다.',
      {'query': {'type': 'string', 'description': '양식 이름·번호·용도의 일부. 예: 착수계, 05-1, 검수'},
       'role': {'type': 'string', 'enum': ['수주', '발주'], 'description': '우리 역할. 수주=우리가 일을 받아 수행, 발주=우리가 업체에 맡김'},
       'project': {'type': 'string', 'description': '일봄 프로젝트 이름. 그 프로젝트의 우리 역할로 거른다(role이 있으면 role 우선)'},
       'stage': {'type': 'string', 'description': '단계 번호(00~08, 90, 99) 또는 이름. 예: 03, 착수'},
       'limit': {'type': 'integer', 'minimum': 1, 'maximum': 40, 'description': '기본 15'}})
def list_forms(ctx, a):
    from .standard_forms import catalog
    data = catalog(); forms = data['forms']; query = (a.get('query') or '').strip(); stage = (a.get('stage') or '').strip()
    role = a.get('role') if a.get('role') in ('수주', '발주') else ''
    client = {}
    if a.get('project'):
        name = ctx.project(a)
        hit = [p for p in ctx.get('api/projects').get('projects', []) if p['name'] == name]
        own = hit[0].get('role', '') if hit else ''
        role = role or own
        mine = ctx.locked(lambda w: w.core.client_forms(w.CFG, ctx.runtime.project(w, name)))
        if mine or own == '수주':   # 수주 프로젝트는 발주처 양식이 먼저다 — 없으면 없다고 알려 등록을 권한다
            client = {'client_forms': [pick(x, 'file', 'name', 'usable', 'note') for x in mine],
                      'client_note': (f"「{name}」 프로젝트에 등록된 발주처 양식이에요. 이 프로젝트 문서는 표준양식보다 이것을 먼저 쓰세요"
                                      "(work_form_outline·work_form_write의 file에 그 file 경로). usable=false는 hwpx로 바꿔 다시 올려야 해요." if mine else
                                      f"「{name}」은 수주 프로젝트인데 발주처 양식이 아직 없어요. 발주처가 준 양식이 있으면 [문서 작성](ilbom:docs?p={name})의 「발주처 양식」 칸에 올리거나, "
                                      "대화에 첨부한 파일이면 work_client_form_add로 등록하세요. 없으면 표준양식을 써요.")}
    if role: forms = [f for f in forms if role in f['sides']]
    if stage: forms = [f for f in forms if stage in (f['stage'], f['stage_name']) or (stage in f['stage_name'])]
    if query:
        words = query.lower().split()
        forms = [f for f in forms if all(w in (f['code'] + ' ' + f['title'] + ' ' + f['use']).lower() for w in words)]
    if not query and not stage:
        counts = {}
        for f in forms: counts[f['stage']] = counts.get(f['stage'], 0) + 1
        return {'stages': [{'stage': k, 'name': v, 'forms': counts.get(k, 0)} for k, v in data['stages'].items()], 'total': len(forms),
                'role': role or '전체', 'message': '찾을 양식 이름이나 단계를 query·stage에 넣어 다시 부르세요.', **client}
    limit = a.get('limit') or 15
    shown = [{**pick(f, 'code', 'title', 'stage_name', 'use'), 'extra': f['extra'] or None,
              'download': {kind: ctx.link('form', {'rel': rel}) for kind, rel in f['files'].items() if kind != 'md'}} for f in forms[:limit]]
    return {**client, 'total': len(forms), 'role': role or '전체', 'forms': shown, **({'more': len(forms) - limit} if len(forms) > limit else {})}


@tool('work_weekly_standard_hwpx', '주간보고 종합보고를 표준용역체계 「05-1 주간보고」 한글(hwpx) 양식으로 만들어 받기 링크를 돌려줍니다. '
      'project는 주간보고 프로젝트 이름(list_projects)이고, week를 비우면 가장 최근 종합보고를 씁니다.',
      {'project': {'type': 'string', 'description': '주간보고 프로젝트 이름(일부도 됨)'},
       'week': {'type': 'string', 'format': 'date', 'description': '보고 주차의 월요일 YYYY-MM-DD (비우면 최근)'}}, ['project'], admin=True)
def weekly_standard_hwpx(ctx, a):
    from .db import connection
    wanted = a['project'].strip()
    with connection(ctx.services['db_path']) as c:
        rows = [dict(r) for r in c.execute('SELECT id,name FROM projects')]
        hits = [r for r in rows if r['name'] == wanted] or [r for r in rows if wanted and wanted.lower() in r['name'].lower()]
        if len(hits) != 1:
            raise HTTPException(404, ('주간보고 프로젝트 이름이 여러 개와 맞습니다: ' if hits else '주간보고 프로젝트를 찾을 수 없습니다. 있는 프로젝트: ') + ', '.join(r['name'] for r in (hits or rows)))
        query, args = 'SELECT id,week,number,state,updated FROM summaries WHERE project_id=?', [hits[0]['id']]
        if a.get('week'): query += ' AND week=?'; args.append(a['week'])
        s = c.execute(query + " ORDER BY week DESC, state='final' DESC, number DESC LIMIT 1", args).fetchone()
    if not s: raise HTTPException(404, '이 프로젝트(주차)의 종합보고가 없습니다. 먼저 종합보고를 만드세요 (create_summary).')
    friday = date.fromisoformat(s['week']) + timedelta(days=4)
    return {'project': hits[0]['name'], 'week': s['week'], 'number': s['number'], 'state': '확정' if s['state'] == 'final' else '초안',
            'file': f"{hits[0]['name']}-05-WKR_{friday:%Y%m%d}{'' if s['state'] == 'final' else '_초안'}.hwpx", 'download': ctx.link('weekly', {'sid': s['id']})}


@tool('work_save_to_pc', '다른 도구가 돌려준 받기 링크(download 주소)의 파일을 이 PC의 다운로드 폴더에 저장하고 저장한 경로를 돌려줍니다. '
      '사용자가 PC에 저장해 달라고 할 때만 씁니다.',
      {'url': {'type': 'string', 'description': '도구가 돌려준 download 주소 그대로'}}, ['url'], local_save='url')
def save_to_pc(ctx, a):
    # 새 연결 프로그램은 이 요청을 서버로 보내지 않고 직접 파일을 받아 저장한다. 여기까지 왔다면 예전 연결 프로그램이다.
    raise HTTPException(400, '지금 연결 프로그램은 PC에 바로 저장하지 못합니다. 링크를 눌러 받거나, 웹의 내 정보에서 최신 연결 프로그램을 다시 받아 설치하세요.')


# ---------------- 대화창 첨부 ----------------
ATTACH_FORMATS = '.eml .txt .md .csv .docx .pdf .xlsx .xls .hwp .hwpx (파일당 20MB, 한 번에 20개·합계 40MB)'


@tool('work_attach_files', '대화창에 파일을 끌어다 놓는 첨부 칸을 띄웁니다(대화에 첨부했지만 PC 경로를 모르는 파일용). '
      '칸을 그리지 못하는 앱에서는 돌려준 upload 링크(1시간)를 안내하세요. 넣은 파일은 프로젝트 자료로 등록되고 변경 후보는 검토 대기로 쌓입니다.',
      {'project': PROJECT, 'kind': {'type': 'string', 'enum': ['auto', 'mail', 'meeting', 'call', 'kakao', 'sow'], 'description': '기본 auto'}},
      ['project'], ui='ui://gailab/attach')
def attach_files(ctx, a):
    name = ctx.project(a)
    if ctx.get('api/projects').get('readonly'): raise HTTPException(400, '지금은 자료를 넣을 수 없습니다(조회 전용).')
    return {'project': name, 'kind': a.get('kind') or 'auto', 'formats': ATTACH_FORMATS, 'upload': ctx.link('upload', {'p': name}),
            'message': f'{name} 프로젝트에 넣을 파일을 첨부 칸에 끌어다 놓거나, upload 링크를 브라우저로 열어 올리세요.'}


@tool('work_attach_upload', '대화창 첨부 칸이 파일 내용을 보낼 때 쓰는 도구입니다. 직접 부르지 마세요.',
      {'project': PROJECT, 'files': {'type': 'array', 'minItems': 1, 'maxItems': 20, 'items': SENT_FILE},
       'kind': {'type': 'string', 'enum': ['auto', 'mail', 'meeting', 'call', 'kakao', 'sow']},
       'date': {'type': 'string', 'format': 'date'}}, ['project', 'files'], write=True, ui='ui://gailab/attach', app_only=True)
def attach_upload(ctx, a):
    if any(isinstance(f.get('data'), str) and len(f['data']) > 28_000_000 for f in a['files']):
        raise HTTPException(413, '20MB가 넘는 파일은 일봄 대화창이나 자료 넣기에 끌어다 놓아 원본으로 보관하세요(한 개 3GB까지).')
    return add_files(ctx, a)


# ---------------- 일정 달력 · WBS 간트 ----------------
def _day(text):
    try: return date.fromisoformat(str(text)[:10]) if text else None
    except ValueError: return None


def _md(d):
    return f'{d:%m-%d}({WEEKDAYS[d.weekday()]})'


def calendar_rows(state, owner=None):
    tree = {r['id']: r for r in state['wbs']['rows'] if r.get('id')}
    out = []
    for t in state['tasks']:
        if owner and owner not in (t['owner'] or ''): continue
        node = tree.get(t['id'], {})
        out.append({**pick(t, 'id', 'name', 'owner', 'start', 'due', 'progress', 'late'), 'status': STATUS.get(t['status'], t['status_raw'] or t['status']),
                    'done': t['status'] == 'done', 'number': node.get('number') or '', 'level': node.get('level') or 1, 'parent': node.get('parent'),
                    'has_children': bool(node.get('has_kids')), 'github_url': t.get('github_url')})
    return out


def month_markdown(tasks, year, month, today):
    """달력을 그리지 못하는 앱용: 한 달 달력 표 + 글자 간트."""
    first = date(year, month, 1); last = date(year, month, cal.monthrange(year, month)[1])
    marks = {}
    for t in tasks:
        s, d = _day(t['start']), _day(t['due'])
        if s and first <= s <= last: marks.setdefault(s, []).append('▶' + t['name'][:10])
        if d and first <= d <= last: marks.setdefault(d, []).append(('✔' if t['done'] else '⚠' if t['late'] else '■') + t['name'][:10])
    lines = [f'**{year}년 {month}월 일정** (▶ 시작 · ■ 마감 · ⚠ 기한 초과 · ✔ 완료)', '', '| ' + ' | '.join(WEEKDAYS) + ' |', '|' + '---|' * 7]
    for week in cal.Calendar().monthdatescalendar(year, month):
        cells = []
        for d in week:
            if d.month != month: cells.append(' '); continue
            day = f'**{d.day}**' if d == today else str(d.day)
            items = marks.get(d, [])
            cells.append(day + (' ' + ' · '.join(items[:3]) + (f' 외 {len(items) - 3}' if len(items) > 3 else '') if items else ''))
        lines.append('| ' + ' | '.join(c.replace('|', '/') for c in cells) + ' |')
    active = [t for t in tasks if _day(t['start']) and _day(t['due']) and _day(t['start']) <= last and _day(t['due']) >= first]
    if active:
        days = (last - first).days + 1
        width = max(len(t['number'] or t['id']) for t in active[:30])
        lines += ['', f'WBS 간트 ({first:%m-%d} ~ {last:%m-%d}, 한 칸 = 하루, █ 진행 · ░ 남음 · │ 오늘)', '```text']
        for t in sorted(active, key=lambda t: (t['start'], t['id']))[:30]:
            s, d = max(_day(t['start']), first), min(_day(t['due']), last)
            filled = round(((d - s).days + 1) * (t['progress'] or 0) / 100)
            bar = ''
            for i in range(days):
                x = first + timedelta(days=i)
                bar += ('│' if x == today else '·') if not (s <= x <= d) else ('█' if (x - s).days < filled else '░')
            label = (t['number'] or t['id']).ljust(width)
            lines.append(f"{label} {bar} {t['progress'] or 0:>3}% {'  ' * (t['level'] - 1)}{t['name'][:24]}{' ⚠' if t['late'] else ''}")
        lines.append('```')
    return '\n'.join(lines)


@tool('work_show_calendar', '프로젝트 일정을 대화창에 달력(월)과 WBS 간트로 보여 줍니다. 일정·마감·WBS·달력·간트·"이번 달 할 일" 질문에 씁니다. '
      '대화창에 그림이 뜨지 않는 앱이면 돌려준 markdown을 그대로 보여 주세요.',
      {'project': PROJECT, 'month': {'type': 'string', 'pattern': r'^\d{4}-\d{2}$', 'description': '보여 줄 달 YYYY-MM (비우면 이번 달)'},
       'owner': {'type': 'string', 'description': '담당자 이름(일부)으로 좁히기'},
       'view': {'type': 'string', 'enum': ['month', 'gantt'], 'description': '처음 보여 줄 화면 (기본 month)'}}, ['project'], ui='ui://gailab/calendar')
def show_calendar(ctx, a):
    name = ctx.project(a); s = ctx.state(name); today = _day(s['today']) or date.today()
    year, month = (int(x) for x in (a.get('month') or f'{today:%Y-%m}').split('-'))
    if not 1 <= month <= 12: raise HTTPException(422, 'month는 YYYY-MM 형식으로 넣어 주세요.')
    tasks = calendar_rows(s, a.get('owner'))
    first = date(year, month, 1); last = date(year, month, cal.monthrange(year, month)[1])
    in_month = [t for t in tasks if (_day(t['start']) or date.max) <= last and (_day(t['due']) or date.min) >= first]
    overdue = [t for t in tasks if t['late'] and not t['done']]
    week_end = today + timedelta(days=6 - today.weekday())
    this_week = [t for t in tasks if not t['done'] and _day(t['due']) and today <= _day(t['due']) <= week_end]
    summary = (f"{name} {year}년 {month}월: 이 달에 걸친 작업 {len(in_month)}건, 기한 초과 {len(overdue)}건, 이번 주 마감 {len(this_week)}건"
               + (f" (담당 {a['owner']})" if a.get('owner') else ''))
    return {'project': name, 'title': s['title'], 'today': s['today'], 'month': f'{year:04d}-{month:02d}', 'view': a.get('view') or 'month',
            'owner': a.get('owner'), 'summary': summary, 'tasks': tasks,
            'overdue': [f"{t['id']} {t['name']} (마감 {_md(_day(t['due']))})" for t in overdue if _day(t['due'])][:10],
            'due_this_week': [f"{t['id']} {t['name']} (마감 {_md(_day(t['due']))})" for t in this_week][:10],
            'web': ctx.base + '/automation/', 'markdown': month_markdown(tasks, year, month, today)}


# ---------------- 에이전트 오피스 (대표 에이전트 · 분야별 팀) ----------------
def _agents_db(ctx):
    from .db import connection
    return connection(ctx.services['db_path'])


@tool('work_agent_team', '내 대표 에이전트와 분야별 팀(팀원 에이전트, agent_id), 최근 맡긴 일의 상태를 봅니다. 이 대화에서 당신은 사용자의 대표 에이전트로 응대합니다 '
      '(돌려준 lead.name·instructions를 따르세요). 팀원에게 일을 맡기려면 work_agent_delegate.')
def agent_team(ctx, a):
    from . import agents
    with _agents_db(ctx) as c:
        data = agents.overview(c, ctx.user)
    lead = data['lead']
    return {'lead': pick(lead, 'id', 'name', 'instructions'),
            'persona': f"이 대화에서 당신은 {ctx.user['name']}의 대표 에이전트 '{lead['name']}'입니다. 직접 답하거나 맞는 팀원에게 work_agent_delegate로 일을 나눠 맡기세요."
                       + (f" 대표 지침: {lead['instructions']}" if lead['instructions'] else ''),
            'teams': [{**pick(t, 'id', 'name', 'field', 'description'), 'agents': [{**pick(x, 'id', 'name', 'role', 'open_tasks'), 'permission': '기록까지' if x['can_write'] else '읽기만',
                                   'ai': agents.engine_name(x.get('engine') or 'claude'), 'ai_ready_on_pc': data['pc_engines'].get(x.get('engine') or 'claude', False)} for x in t['agents']]} for t in data['teams']],
            'pc_ai': {agents.ENGINES[k]: v for k, v in data['pc_engines'].items()},
            'recent_tasks': [{**pick(t, 'id', 'agent', 'title', 'project', 'status_label'), 'result': (t['result'] or '')[:300]} for t in data['tasks'][:10]],
            'web': ctx.base + '/automation/', 'message': '' if data['teams'] else '아직 팀이 없습니다. 웹의 「에이전트 오피스」에서 분야별 팀을 만들 수 있습니다.'}


@tool('work_agent_delegate', '팀원 에이전트에게 일을 맡깁니다. 사용자 PC의 연결 프로그램(본인 Claude)이 차례로 처리하고, 결과는 work_agent_task로 봅니다. '
      '팀원은 이 대화를 볼 수 없으니 request에 무엇을·어떤 형식으로·어떤 기준으로 할지 빠짐없이 쓰세요. 사용자가 맡기라고 했거나 팀원의 분야인 여러 단계 작업일 때 씁니다.',
      {'project': PROJECT, 'agent_id': {'type': 'integer', 'description': 'work_agent_team의 팀원 agent id'},
       'request': {'type': 'string', 'minLength': 1, 'maxLength': 8000}, 'title': {'type': 'string', 'maxLength': 80}}, ['project', 'agent_id', 'request'], write=True)
def agent_delegate(ctx, a):
    from . import agents
    made = agents.add_task(ctx.services['db_path'], ctx.runtime, ctx.user, {**a, 'project': ctx.project(a)}, origin='chat')
    return {'task': pick(made, 'id', 'agent', 'title', 'project', 'status_label'),
            'message': f"'{made['agent']}'에게 맡겼습니다(#{made['id']}). 이 PC의 연결 프로그램이 켜져 있으면 차례로 처리됩니다. 결과는 work_agent_task로 확인하세요."}


@tool('work_agent_task', '맡긴 일 하나의 상태와 전체 결과를 봅니다.', {'task_id': {'type': 'integer'}}, ['task_id'])
def agent_task(ctx, a):
    from . import agents
    with _agents_db(ctx) as c:
        t = agents.tasks(c, ctx.user, task_id=a['task_id'])
    return pick(t, 'id', 'agent', 'title', 'project', 'status_label', 'request', 'result')


@tool('work_change_task_ai', '기다리는 맡긴 일 하나를 다른 AI로 처리하게 바꿉니다(그 일만, 팀원 설정은 그대로). '
      '팀원의 AI가 이 PC에 없어 기다리는 일이나, PC 없이 회사 서버에서 바로 하려는 일(local = 회사 AI)에 씁니다. '
      '켜진 PC 어디에도 팀원의 AI가 없으면 PC가 자기 AI로 알아서 대신 처리하므로 보통은 부를 필요가 없습니다.',
      {'task_id': {'type': 'integer'}, 'ai': {'type': 'string', 'enum': ['claude', 'codex', 'gemini', 'local'], 'description': 'local = 회사 AI(회사 서버, PC 필요 없음)'}},
      ['task_id', 'ai'], write=True)
def change_task_ai(ctx, a):
    from . import agent_routing
    t = agent_routing.change_ai(ctx.services['db_path'], ctx.user, a['task_id'], a['ai'])
    return {'task': pick(t, 'id', 'agent', 'title', 'status_label', 'ai_name'), 'message': f"#{t['id']}을(를) {t['ai_name']}로 처리하게 바꿨어요."}


@tool('work_list_reset_requests', '회사 밖에서 직원이 보낸 비밀번호 초기화 요청을 봅니다. 초기화는 관리자가 본인 확인 뒤 직원 관리 화면에서 직접 합니다'
      '(비밀번호를 대화로 정하거나 알려 주지 않습니다).', admin=True)
def list_reset_requests(ctx, a):
    from .recovery_request import pending
    with _agents_db(ctx) as c:
        rows = pending(c)
    return {'requests': [pick(r, 'name', 'username', 'team', 'requested') for r in rows], 'web': ctx.base + '/',
            'message': '요청이 없어요.' if not rows else '직원 관리에서 본인인지 확인한 뒤 「비밀번호 초기화」를 눌러 주세요.'}
