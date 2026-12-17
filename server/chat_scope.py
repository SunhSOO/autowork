"""일봄 화면 대화창(대표 에이전트)과 팀원 에이전트가 쓰는 도구 범위.

Claude Desktop·Code·Codex 연결 대화에서 되는 일은 화면 대화창에서도 되게 한다.
연결 프로그램이 일마다 서버에 도구 목록을 물으므로(/api/automation/worker/tools), 여기서 붙인 도구는 다시 설치하지 않아도 쓰인다.
- 업무 도구(work_*): server/automation_tools.py · server/chat_tools.py 와 같은 것
- 주간보고 도구(report_*): 연결 프로그램의 주간보고 도구(weekly_tools.json = connectors/bridge.mjs 와 같은 정의)에 report_ 를 붙인 것
한 프로젝트에 묶인 원본 업무 도구(list_tasks 등)는 같은 일을 하는 work_* 와 겹쳐 주지 않는다. 화면 대화의 실행 카드(propose_action)만 따로 붙인다(server/automation_jobs.py).
팀원 에이전트에게는 읽기 도구만, 기록을 맡긴 팀원에게는 작업 메모·문서 초안 등록을 더 준다.
지시문은 server/instructions.py 한 벌을 쓴다.
"""
import copy
import json
import re
from pathlib import Path

from fastapi import HTTPException

from . import automation_tools

WEEKLY = json.loads(Path(__file__).with_name('weekly_tools.json').read_text(encoding='utf-8'))
PREFIX = 'report_'
WEEKLY_ADMIN = {'create_summary', 'save_summary'}
# 제출된 보고 원문 읽기는 관리자와 대표(server/roles.py)
WEEKLY_LEAD = {'get_project_reports'}
# 웹 요청 번호로 시작하는 작성 요청은 연결 대화 전용이다.
WEEKLY_SKIP = {'get_writing_request'}
# 대화창에서 빼는 업무 도구: 실행 카드(propose_action)·팀 도구(team_*)가 대신하는 것, PC 파일 경로·PC 저장·첨부 화면 전용인 것.
WORK_SKIP = {'work_task_action', 'work_add_files', 'work_save_to_pc', 'work_attach_upload',
             'work_agent_team', 'work_agent_delegate', 'work_agent_task'}
_NAMES = re.compile(r'(?<![A-Za-z_])(' + '|'.join(sorted((t['name'] for t in WEEKLY), key=len, reverse=True)) + r')(?![A-Za-z_])')


def _weekly(user):
    out = []
    for t in WEEKLY:
        if t['name'] in WEEKLY_SKIP or (t['name'] in WEEKLY_ADMIN and user['role'] != 'admin') or (t['name'] in WEEKLY_LEAD and user['role'] not in ('admin', 'ceo')):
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
BACKGROUND_SKIP = {'work_order_reply', 'work_create_project', 'work_set_project_status', 'work_set_project_role', 'work_github_register', 'work_github_ignore', 'work_attach_files', 'work_client_form_add'}


# 기록을 맡긴 팀원(can_write)에게 더 주는 쓰기 도구.
MEMBER_WRITE = {'work_add_task_note', 'work_save_document'}
# 모든 팀원이 쓰는 파일 만들기 도구. 회사 서버의 kordoc·양식 엔진으로 02_작업본에 새 파일을 만들 뿐(같은 이름은 _이전버전으로 보관),
# 기록·결정·원본을 바꾸지 않는다. 2026-12-07 문서기획 담당이 양식 쓰기 도구가 없어 결과보고서를 못 채운 일로 붙였다.
MEMBER_MAKE = {'work_form_write', 'work_export_hwpx', 'work_make_wbs_excel', 'work_weekly_standard_hwpx', 'work_company_info'}


def tools(runtime, user, agent, home=False):
    """대화창(agent None)은 전부. 맡긴 일은 확인이 필요한 도구를 빼고, 팀원은 그중 읽기 도구만(기록 담당은 메모·초안 등록까지).
    home: 처음 화면 대화. 프로젝트에 묶인 실행 카드(propose_action)가 없으니 작업 변경은 work_task_action(되묻기·확인)으로."""
    extra = _work(runtime, user, keep={'work_task_action'} if home else ()) + _weekly(user)
    if agent is None:
        return extra
    extra = [t for t in extra if t['name'] not in BACKGROUND_SKIP and 'confirmed' not in t['inputSchema'].get('properties', {})]
    if not agent['lead']:
        extra = [t for t in extra if t['annotations'].get('readOnlyHint') or t['name'] in MEMBER_MAKE or (agent['can_write'] and t['name'] in MEMBER_WRITE)]
    return extra


def call(runtime, user, agent, name, args, base, services, weekly_call, home=False, project=''):
    """project: 대화·맡긴 일의 프로젝트. work_ 도구에 project를 빠뜨리면 이것으로 채운다."""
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
    if project and 'project' in spec['inputSchema']['properties'] and not args.get('project'):
        args = {**args, 'project': project}
    result = automation_tools.call(runtime, name, args, user, base, {**services, 'always_confirm': home})
    if name == 'work_list_projects' and isinstance(result, dict):
        result.pop('guide', None)   # 연결 대화용 규칙. 화면 대화는 같은 규칙을 지시문으로 이미 받았다.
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
    'work_get_status': '프로젝트 현황', 'work_list_tasks': 'WBS 작업', 'work_list_decisions': '확정된 결정', 'work_list_pending': '검토 대기 후보',
    'work_get_note': '원문 노트', 'work_list_records': '회의록·메일 기록', 'work_list_documents': '문서 목록', 'work_list_folder': '자료 폴더', 'work_get_manual': '사용 방법',
    'work_list_projects': '프로젝트', 'propose_action': '실행 준비', 'work_task_action': '작업 바꾸기', 'work_add_task_note': '작업 메모 기록',
    'work_save_document': '문서 초안 등록', 'work_draft_report': '보고서 초안 작성',
    'work_form_outline': '양식 구조 보기', 'work_form_write': '양식에 맞춰 쓰기', 'work_read_file': '파일 읽기', 'work_company_info': '회사 정보', 'work_find_feature': '기능 찾기', 'work_company_info_save': '회사 정보 저장', 'work_company_board': '회사 전체 현황', 'work_list_chat_rooms': '메신저 대화방', 'work_send_chat_message': '메신저 보내기',
    'work_export_hwpx': '한글 파일 만들기', 'work_change_task_ai': '맡긴 일 AI 바꾸기', 'work_list_reset_requests': '비밀번호 초기화 요청', 'work_submit_document': '제출본 확정', 'work_make_wbs_excel': 'WBS 엑셀 만들기',
    'work_review_change': '변경 후보 확정·반려', 'work_add_record': '기록 넣기', 'work_attach_files': '자료 올리기 링크',
    'work_show_calendar': '일정 달력', 'work_list_forms': '표준양식', 'work_weekly_standard_hwpx': '주간보고 한글 파일',
    'work_github_candidates': 'GitHub 후보', 'work_github_register': 'GitHub 연결', 'work_github_ignore': 'GitHub 후보 숨기기',
    'work_ai_eval_status': 'AI 평가', 'work_run_ai_eval': 'AI 평가 실행', 'work_team_contribution': '팀 기여도',
    'work_create_project': '프로젝트 만들기', 'work_set_project_status': '프로젝트 상태 바꾸기', 'work_set_project_role': '우리 역할 정하기', 'work_record_file': '첨부 파일을 자료로', 'work_client_form_add': '발주처 양식 등록',
    'work_connector_status': '연결 프로그램 상태',
    'work_order_person': '직원에게 업무 지시', 'work_list_orders': '업무 지시 보기', 'work_order_reply': '업무 지시 답',
    'team_status': '내 팀', 'team_delegate': '팀원에게 맡기기', 'team_result': '맡긴 일 결과',
    'report_whoami': '주간보고 주차', 'report_list_projects': '주간보고 프로젝트', 'report_get_guidelines': '주간보고 가이드라인',
    'report_get_my_report': '내 주간보고', 'report_save_my_report': '주간보고 초안 저장', 'report_submit_my_report': '주간보고 제출',
    'report_get_project_reports': '제출된 주간보고', 'report_create_summary': '종합보고 초안 만들기', 'report_save_summary': '종합보고 저장',
}


def label(tool_name):
    """mcp__gailab__work_list_tasks · gailab.work_list_tasks · work_list_tasks 모두 같은 이름으로."""
    short = re.split(r'__|\.', str(tool_name or ''))[-1]
    return LABELS.get(short)
