"""일봄 화면 대화창(대표 에이전트)과 팀원 에이전트가 쓰는 도구 범위.

Claude Desktop·Code·Codex 연결 대화에서 되는 일은 화면 대화창에서도 되게 한다.
연결 프로그램이 일마다 서버에 도구 목록을 물으므로(/api/automation/worker/tools), 여기서 붙인 도구는 다시 설치하지 않아도 쓰인다.
- 업무 도구(work_*): server/automation_tools.py · server/chat_tools.py 와 같은 것
- 주간보고 도구(report_*): 연결 프로그램의 주간보고 도구(weekly_tools.json = connectors/bridge.mjs 와 같은 정의)에 report_ 를 붙인 것
팀원 에이전트에게는 읽기 도구만 더 준다(기록은 원래대로 add_task_note·save_document_draft 만).
"""
import copy
import json
import re
from pathlib import Path

from fastapi import HTTPException

from . import automation_tools

WEEKLY = json.loads(Path(__file__).with_name('weekly_tools.json').read_text(encoding='utf-8'))
PREFIX = 'report_'
WEEKLY_ADMIN = {'get_project_reports', 'create_summary', 'save_summary'}
# 웹 요청 번호로 시작하는 작성 요청은 연결 대화 전용이다.
WEEKLY_SKIP = {'get_writing_request'}
# 대화창에서 빼는 업무 도구: 실행 카드(propose_action)·팀 도구(team_*)가 대신하는 것, PC 파일 경로·PC 저장·첨부 화면 전용인 것.
WORK_SKIP = {'work_task_action', 'work_add_files', 'work_save_to_pc', 'work_attach_upload',
             'work_agent_team', 'work_agent_delegate', 'work_agent_task'}
_NAMES = re.compile(r'(?<![A-Za-z_])(' + '|'.join(sorted((t['name'] for t in WEEKLY), key=len, reverse=True)) + r')(?![A-Za-z_])')


def _weekly(user):
    out = []
    for t in WEEKLY:
        if t['name'] in WEEKLY_SKIP or (t['name'] in WEEKLY_ADMIN and user['role'] != 'admin'):
            continue
        item = copy.deepcopy(t)
        item['name'] = PREFIX + t['name']
        item['description'] = '[주간보고] ' + _NAMES.sub(lambda m: PREFIX + m[1], t['description'])
        for prop in item['inputSchema']['properties'].values():
            if isinstance(prop.get('description'), str):
                prop['description'] = _NAMES.sub(lambda m: PREFIX + m[1], prop['description'])
        out.append(item)
    return out


def _work(runtime, user, keep=()):
    out = []
    for t in automation_tools.listing(runtime, user):
        if t['name'] in WORK_SKIP and t['name'] not in keep:
            continue
        out.append({k: t[k] for k in ('name', 'description', 'inputSchema', 'annotations')})
    return out


# 맡긴 일은 PC에서 혼자 돌아 확인해 줄 사람이 없다. confirmed가 필요한 도구(확정·반려·제출)와 사람이 고를 일은 주지 않는다.
BACKGROUND_SKIP = {'work_create_project', 'work_set_project_status', 'work_github_register', 'work_github_ignore', 'work_attach_files'}


def tools(runtime, user, agent, home=False):
    """대화창(agent None)은 전부. 맡긴 일은 확인이 필요한 도구를 빼고, 팀원은 그중 읽기 도구만.
    home: 처음 화면 대화. 프로젝트에 묶인 실행 카드(propose_action)가 없으니 작업 변경은 work_task_action(되묻기·확인)으로."""
    extra = _work(runtime, user, keep={'work_task_action'} if home else ()) + _weekly(user)
    if agent is None:
        return extra
    extra = [t for t in extra if t['name'] not in BACKGROUND_SKIP and 'confirmed' not in t['inputSchema'].get('properties', {})]
    if not agent['lead']:
        extra = [t for t in extra if t['annotations'].get('readOnlyHint')]
    return extra


def call(runtime, user, agent, name, args, base, services, weekly_call, home=False):
    spec = next((t for t in tools(runtime, user, agent, home) if t['name'] == name), None)
    if spec is None:
        raise HTTPException(400, '허용되지 않은 업무 도구입니다.')
    if not isinstance(args, dict):
        raise HTTPException(400, '도구 인자를 확인하세요.')
    if name.startswith(PREFIX):
        from jsonschema import ValidationError, validate
        try: validate(args, spec['inputSchema'])
        except ValidationError as e: raise HTTPException(422, '도구에 넣은 값을 확인하세요: ' + e.message) from None
        return weekly_call(user, name[len(PREFIX):], args)
    result = automation_tools.call(runtime, name, args, user, base, {**services, 'always_confirm': home})
    if automation_tools.changed(name, result):
        from .agents import audit
        from .db import connection
        with connection(services['db_path']) as c:
            audit(c, user, 'automation_action', 'chat:' + name)
    return result


def owns(name):
    return isinstance(name, str) and (name.startswith('work_') or name.startswith(PREFIX))


# 대화창 진행 표시("○○ 확인 중")에 쓰는 이름. 연결 프로그램은 모든 도구를 '프로젝트 기록 확인'으로 알려 와서 서버가 바꿔 붙인다.
LABELS = {
    'project_status': '프로젝트 현황', 'work_get_status': '프로젝트 현황', 'list_tasks': 'WBS 작업', 'work_list_tasks': 'WBS 작업',
    'get_current_decisions': '확정된 결정', 'get_decision_history': '결정 이력', 'work_list_decisions': '확정된 결정',
    'list_pending_reviews': '검토 대기 후보', 'work_list_pending': '검토 대기 후보', 'get_source': '원문 노트', 'work_get_note': '원문 노트',
    'work_list_records': '회의록·메일 기록', 'list_documents': '문서 목록', 'work_list_documents': '문서 목록',
    'get_manual': '사용 방법', 'work_get_manual': '사용 방법', 'list_projects': '프로젝트', 'work_list_projects': '프로젝트',
    'propose_action': '실행 준비', 'add_task_note': '작업 메모 기록', 'work_add_task_note': '작업 메모 기록',
    'save_document_draft': '문서 초안 등록', 'work_save_document': '문서 초안 등록', 'work_draft_report': '보고서 초안 작성',
    'work_export_hwpx': '한글 파일 만들기', 'work_submit_document': '제출본 확정', 'work_make_wbs_excel': 'WBS 엑셀 만들기',
    'work_review_change': '변경 후보 확정·반려', 'work_add_record': '기록 넣기', 'work_attach_files': '자료 올리기 링크',
    'work_show_calendar': '일정 달력', 'work_list_forms': '표준양식', 'work_weekly_standard_hwpx': '주간보고 한글 파일',
    'work_github_candidates': 'GitHub 후보', 'work_github_register': 'GitHub 연결', 'work_github_ignore': 'GitHub 후보 숨기기',
    'work_ai_eval_status': 'AI 평가', 'work_run_ai_eval': 'AI 평가 실행', 'work_team_contribution': '팀 기여도',
    'work_create_project': '프로젝트 만들기', 'work_set_project_status': '프로젝트 상태 바꾸기',
    'team_status': '내 팀', 'team_delegate': '팀원에게 맡기기', 'team_result': '맡긴 일 결과',
    'report_whoami': '주간보고 주차', 'report_list_projects': '주간보고 프로젝트', 'report_get_guidelines': '주간보고 가이드라인',
    'report_get_my_report': '내 주간보고', 'report_save_my_report': '주간보고 초안 저장', 'report_submit_my_report': '주간보고 제출',
    'report_get_project_reports': '제출된 주간보고', 'report_create_summary': '종합보고 초안 만들기', 'report_save_summary': '종합보고 저장',
}


def label(tool_name):
    """mcp__gailab__work_list_tasks · gailab.work_list_tasks · work_list_tasks 모두 같은 이름으로."""
    short = re.split(r'__|\.', str(tool_name or ''))[-1]
    return LABELS.get(short)


TASK_LINE = '- 작업 등록·수정·삭제·완료 처리: propose_action(실행 카드). 작업 메모: add_task_note.'
HOME_TASK_LINE = ('- 작업 등록·수정·삭제·완료 처리: work_task_action. 처음에는 confirmed 없이 불러. status=missing이면 빠진 값만 한 번에 되묻고,'
                  ' needs_confirmation이면 preview·warnings를 보여 준 뒤 사용자가 "실행해"라고 답했을 때만 같은 값에 confirmed=true를 넣어 다시 불러. 작업 메모: work_add_task_note.')
GUIDE = '''# 대화창에서 쓸 수 있는 모든 기능 (Claude·Codex 연결 대화와 같은 기능)
사용자가 "이거 대화로 돼?"라고 물으면 아래 목록대로 답하고 바로 해 줘.
- 현황·기록: work_get_status, work_list_tasks, work_list_decisions, work_list_pending, work_list_records, work_get_note, work_list_documents. 다른 프로젝트도 project 인자에 그 프로젝트 이름을 넣어 조회해.
- 일정 달력·WBS 간트: work_show_calendar. 돌려받은 markdown(달력 표·간트)을 고치지 말고 그대로 보여 주고, 눈에 띄는 점(기한 초과, 이번 주 마감)을 2~3줄 덧붙여.
''' + TASK_LINE + '''
- 기록 넣기: 붙여 넣은 회의록·메일·메모 글은 work_add_record. 파일은 work_attach_files가 돌려준 upload 링크를 [자료 올리기](주소)로 보여 줘(누르면 끌어다 놓는 화면이 열려).
- 문서: work_draft_report(보고서 초안), work_save_document(초안 등록), work_export_hwpx(한글 파일), work_make_wbs_excel(WBS 엑셀), work_submit_document(제출본 확정).
- 파일 받기: 도구가 돌려준 download·hwpx·web 주소는 바꾸지 말고 [파일 이름](주소) 링크로 보여 줘. 누르면 바로 받아져(12시간 본인 전용).
- 표준용역체계 양식: work_list_forms. 종합보고의 05-1 주간보고 한글 파일: work_weekly_standard_hwpx(관리자).
- 검토·확정: work_review_change(변경 후보 확정·반려).
- GitHub: work_github_candidates, work_github_register, work_github_ignore. AI 평가: work_ai_eval_status, work_run_ai_eval. 팀 기여도: work_team_contribution.
- 프로젝트: work_create_project, work_set_project_status.
- 주간보고: report_whoami(이번 주차), report_list_projects(주간보고 프로젝트 번호 — 업무 프로젝트 이름과 따로 있으니 꼭 여기서 확인), report_get_guidelines, report_get_my_report, report_save_my_report(초안 저장), report_submit_my_report(제출). 관리자: report_get_project_reports, report_create_summary, report_save_summary.
- 내 팀: team_status, team_delegate, team_result.
- confirmed=true가 필요한 도구(확정·반려·제출·삭제)는 먼저 confirmed 없이 불러 preview를 보여 주고, 사용자가 "실행해"처럼 분명히 답한 뒤에만 다시 불러. 도구가 done을 돌려주기 전에는 했다고 말하지 마. 주간보고 제출도 사용자가 내용을 확인하고 제출하라고 했을 때만.
- 대화로 못 하는 일(메일·GitHub·구글 드라이브·AI 키 연결 설정, 프로젝트 삭제, 계정·권한)은 화면의 어느 메뉴에서 하는지 get_manual로 찾아 안내해. 비밀번호·API 키는 대화로 받지 마.
- 화면 열기: 사용자가 화면을 열어 달라거나 화면에서 할 일을 안내할 때는 답에 [화면 이름](ilbom:화면) 링크를 넣어. 누르면 그 화면이 바로 열려. "대화로 열 수 없다"고 하지 마.
  화면: home=현황, tasks=일정과 업무, upload=자료 넣기, records=메일과 기록, docs=문서 작성, review=검토·확정, code=개발 구조, ai=AI 평가, contrib=팀 기여도,
  agents=에이전트 오피스, weekly=주간보고 작성, reporting=보고서, forms=표준양식, account=내 정보·AI 연결, settings=연결 설정, projects=처음 화면(프로젝트 목록).
  프로젝트 화면은 [일정과 업무](ilbom:tasks?p=프로젝트 이름)처럼 ?p=에 프로젝트 이름을 붙여(지금 대화의 프로젝트면 생략).'''

# 원본 대화창 지시문 중 이제는 틀린 문장을 바꾼다(테스트가 남아 있지 않은지 확인한다).
PROMPT_FIXES = [
    (' 이 대화창은 이 프로젝트 하나에 고정돼 있어서 도구는 항상 이 프로젝트 기록만 조회해.'
     ' 사용자가 다른 프로젝트를 물으면 답하지 말고, 화면 위쪽에서 그 프로젝트로 바꾼 뒤 물어보라고 안내해.',
     ' 기본 도구(list_tasks 등)는 이 프로젝트 기록만 조회해. 다른 프로젝트를 물으면 work_ 도구의 project 인자에 그 프로젝트 이름을 넣어 조회해.'),
    ('다른 도구는 쓸 수 없어.', '파일·명령 같은 다른 도구는 쓸 수 없어.'),
    ('그 밖의 변경 확정·반려, 제출본 확정, 연결 설정 변경, WBS 엑셀 만들기 등은 실행할 수 없어. 화면의 어느 메뉴·버튼에서 하는지 안내해 (get_manual).',
     '변경 확정·반려, 제출본 확정, WBS 엑셀 만들기 등은 아래 「대화창에서 쓸 수 있는 모든 기능」의 도구로 해. 연결 설정처럼 거기 없는 일만 화면의 어느 메뉴·버튼에서 하는지 안내해 (get_manual).'),
    ('너는 지아이랩 프로젝트 업무 도우미야.', '너는 지아이랩 일봄(업무를 살펴보고 필요한 작업을 처리하는 AI)의 업무 도우미야.'),
]


def prompt(text):
    for old, new in PROMPT_FIXES:
        text = text.replace(old, new)
    return text + '\n\n' + GUIDE


def home_prompt(today, by):
    """처음 화면(프로젝트를 고르기 전) 대화. 한 프로젝트에 묶인 기본 도구 없이 work_·report_·team_ 도구만 쓴다."""
    return '\n'.join([
        '너는 지아이랩 일봄의 업무 도우미야. 일봄 처음 화면(프로젝트를 고르기 전)의 대화창에서 직원과 대화하고 있어.',
        f"오늘 날짜: {today}. 대화하는 사람: {by or '(이름 모름)'}.",
        '이 대화는 한 프로젝트에 묶여 있지 않아. 프로젝트 기록은 work_ 도구의 project 인자에 프로젝트 이름을 넣어 조회해.'
        ' 어느 프로젝트인지 분명하지 않으면 work_list_projects로 목록을 보고, 하나로 좁혀지지 않으면 짧게 물어봐. 여러 프로젝트를 묻는 질문(이번 주 전체 현황 등)은 프로젝트마다 조회해 한 표로 모아.',
        '프로젝트 기록은 도구로 조회한 내용만 답하고 기억이나 추측으로 답하지 마. 파일·명령 같은 다른 도구는 쓸 수 없어.',
        '답은 한국어로 짧고 분명하게. 근거 노트 이름은 [[이름]] 형식으로 붙여.',
        '답의 서식: 순서가 있는 안내는 `1.` `2.` 번호, 참고·설명은 `-` 점 목록, 값이 여러 개면 간단한 표, 꼭 조심할 것은 `> ⚠ …` 한 줄, 소제목은 `###`.',
        '화면·기능 사용 방법은 work_get_manual로 찾아 그 내용대로 안내하고, 메뉴얼에 없는 기능은 지어내지 마.',
        '', GUIDE.replace(TASK_LINE, HOME_TASK_LINE).replace('- 내 팀: team_status, team_delegate, team_result.',
                                                            '- 내 팀: team_status, team_delegate(project에 맡길 프로젝트 이름을 꼭 넣어), team_result.'),
    ])
