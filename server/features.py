"""일봄 기능 목록 한 벌 (docs/ux-navigation-spec-2026-12-14.md 4·6장).

왼쪽 메뉴, 찾기 창(Ctrl+K)의 「기능」 결과, 홈 바로가기, 대화 도구 work_find_feature가 모두 이 목록을 쓴다.
화면마다 이름·권한 조건을 따로 적지 않게 하려는 것이다. 화면에는 server/automation.py가 NAV_FEATURES로 넣어 준다.

칸
- id: 바뀌지 않는 이름(화면 즐겨찾기·최근 기록이 이 값을 기억한다)
- label: 메뉴·찾기에 보이는 이름, group: 메뉴 묶음, path: 「왼쪽 메뉴 › 묶음 › 이름」 안내
- keywords: 찾기 동의어(옛 메뉴 이름 포함). 이름이 바뀌어도 옛 이름으로 찾을 수 있게 남긴다
- target: 화면이 할 일. {'go': 탭, 'wk': 주간보고 메뉴} 또는 {'do': 화면 동작 이름}
- scope: project(프로젝트가 있어야 함) · all(전체 프로젝트) · company(회사 공통) · me(나)
- admin: 관리자에게만 보임(서버도 권한을 따로 검사한다. 여기서 숨기는 것은 안내일 뿐이다)
- lead: 관리자와 대표(server/roles.py)에게만 보임 — 회사 전체를 보는 기능
- staff: 관리자·대표가 아닌 사람에게만 보임(같은 화면을 관리자·대표는 다른 이름으로 본다)
- sub: 메뉴에서 보조 항목(작게, 묶음 끝)
- menu: False면 메뉴에는 없고 찾기·홈 바로가기·「＋ 새로 쓰기」에서만 연다(화면이 아니라 동작이라 메뉴를 짧게 둔다)
"""
from .automation_tools import tool

GROUPS = [
    ('home', '홈'),
    ('mine', '내 업무'),
    ('project', '프로젝트'),
    ('docs', '자료·문서'),
    ('ai', 'AI 도우미'),
    ('settings', '관리·설정'),
]
GROUP_NAME = dict(GROUPS)

FEATURES = [
    {'id': 'home', 'label': '홈', 'group': 'home', 'scope': 'me', 'target': {'do': 'home'},
     'desc': '바로가기·오늘 할 일·최근 프로젝트·전체 프로젝트 목록',
     'keywords': ['처음 화면', '첫 화면', '시작', '프로젝트 목록', '대시보드']},
    {'id': 'mywork', 'label': '내 일정·업무', 'group': 'mine', 'scope': 'all', 'target': {'go': 'mine'},
     'desc': '모든 프로젝트에서 내가 맡은 기한 지난 일·이번 주 마감·이번 주 보고',
     'keywords': ['내 일', '내 작업', '할 일', '오늘 할 일', '담당', '마감', '내 일정']},
    {'id': 'messenger', 'label': '메신저', 'group': 'mine', 'scope': 'company', 'target': {'go': 'messenger'},
     'desc': '직원끼리 1:1·그룹·프로젝트 대화방에서 이야기해요. 「업무 대화」 방에서는 에이전트가 업무 지시를 찾아 받은 사람에게 알려요',
     'keywords': ['메신저', '채팅', '대화방', '단톡', '톡', '메시지', '1:1', '그룹 대화', '직원 대화', '사내 메신저', '업무 대화']},
    {'id': 'weekly-write', 'label': '주간보고 작성·제출', 'group': 'mine', 'scope': 'me', 'target': {'do': 'weeklyWrite'},
     'desc': '이번 주 아직 안 낸 내 보고를 열어요. 하나면 바로, 여럿이면 목록',
     'keywords': ['주간보고', '보고 쓰기', '보고 작성', '이번 주 보고', '내 주간보고', '주간 업무 보고', '보고 제출', '제출']},
    {'id': 'weekly-history', 'label': '제출 이력', 'group': 'mine', 'scope': 'me', 'staff': True, 'target': {'go': 'weekly', 'wk': 'nav-reporting'},
     'desc': '내가 낸 주간보고를 주차별로 보고 내려받아요',
     'keywords': ['내 보고서', '보고서', '지난 보고', '제출한 보고', '보고 이력', '엑셀', '다운로드', '내려받기']},
    {'id': 'company-board', 'label': '회사 전체 현황', 'group': 'mine', 'scope': 'company', 'lead': True, 'target': {'go': 'board'},
     'desc': '모든 프로젝트의 진행률·기한 지난 작업·이번 주 마감·검토 대기·주간보고 제출과 이슈를 한 화면에',
     'keywords': ['전체 현황', '회사 현황', '현황판', '대시보드', '전체 프로젝트 현황', '대표', '경영', '지연', '이슈', '프로젝트 상황']},
    {'id': 'weekly-collect', 'label': '취합·다운로드', 'group': 'mine', 'scope': 'company', 'lead': True, 'target': {'go': 'weekly', 'wk': 'nav-reporting'},
     'desc': '직원이 제출한 원본 보고를 모아 보고 엑셀·PDF로 내려받아요(제출 원본)',
     'keywords': ['보고서', '취합', '엑셀', '다운로드', '내려받기', '제출 현황', '미제출', '통합 현황', 'pdf', '원본']},
    {'id': 'weekly-summary', 'label': '프로젝트 확정 종합본', 'group': 'mine', 'scope': 'project', 'admin': True, 'menu': False, 'target': {'do': 'weeklySummary'},
     'desc': '관리자가 확정한 프로젝트별 주간 종합보고(05-1 양식)',
     'keywords': ['종합보고', '종합본', '확정본', '프로젝트 종합보고', '05-1', '확정 종합']},
    {'id': 'projects', 'label': '프로젝트 고르기', 'group': 'project', 'scope': 'me', 'target': {'do': 'projectPick'},
     'desc': '다른 프로젝트로 바꾸거나 새 프로젝트를 만들어요',
     'keywords': ['프로젝트', '프로젝트 바꾸기', '다른 프로젝트', '새 프로젝트', '프로젝트 만들기', '프로젝트 목록']},
    {'id': 'status', 'label': '현황', 'group': 'project', 'scope': 'project', 'target': {'go': 'home'},
     'desc': '이 프로젝트의 진행률·기한 지난 작업·검토 대기·일정 그림',
     'keywords': ['프로젝트 현황', '진행률', '요약', '대시보드']},
    {'id': 'tasks', 'label': '일정과 업무', 'group': 'project', 'scope': 'project', 'target': {'go': 'tasks'},
     'desc': 'WBS 작업·담당·기간·진행률',
     'keywords': ['wbs', '일정', '작업', '업무', '간트', '기한', '담당자', '작업 추가']},
    {'id': 'review', 'label': '변경 검토', 'group': 'project', 'scope': 'project', 'target': {'go': 'review'},
     'desc': '메일·회의록에서 찾은 변경 후보를 보고 확정·반려해요(확정은 관리자)',
     'keywords': ['검토', '확정', '검토·확정', '변경 후보', '승인', '결정', '반려']},
    {'id': 'wbs-excel', 'label': 'WBS 엑셀 만들기', 'group': 'project', 'scope': 'project', 'menu': False, 'target': {'do': 'wbsExcel'},
     'desc': '발주처에 보낼 WBS 엑셀(개정이력·WBS 시트)을 만들어요',
     'keywords': ['엑셀', 'wbs 엑셀', '일정표', '공정표']},
    {'id': 'code', 'label': '개발 구조', 'group': 'project', 'scope': 'project', 'sub': True, 'target': {'go': 'code'},
     'desc': '연결한 GitHub 저장소의 코드 구조와 PR',
     'keywords': ['github', '깃허브', '코드', '개발', 'pr', '저장소']},
    {'id': 'records', 'label': '메일·회의 기록', 'group': 'docs', 'scope': 'project', 'target': {'go': 'records'},
     'desc': '메일·회의록·통화·카톡 원문과 거기서 찾은 변경 후보',
     'keywords': ['받은 자료함', '메일', '회의록', '통화', '카톡', '기록', '원문']},
    {'id': 'upload', 'label': '자료 올리기', 'group': 'docs', 'scope': 'project', 'menu': False, 'target': {'do': 'upload'},
     'desc': '메일(.eml)·회의록·통화 기록 파일을 넣어요',
     'keywords': ['자료 넣기', '파일 올리기', '회의록 등록', '업로드', '메일 넣기', '자료 등록']},
    {'id': 'folder', 'label': '파일 보관함', 'group': 'docs', 'scope': 'project', 'target': {'go': 'folder'},
     'desc': '01_수신원본·02_작업본·03_제출본 폴더의 파일',
     'keywords': ['자료 폴더', '파일', '폴더', '수신원본', '작업본', '제출본']},
    {'id': 'docs', 'label': '작성한 문서', 'group': 'docs', 'scope': 'project', 'target': {'go': 'docs'},
     'desc': '초안·한글 양식 변환·제출본 확정',
     'keywords': ['문서 작성', '문서', '보고서', '초안', '한글', 'hwpx', '필요한 양식']},
    {'id': 'doc-new', 'label': '새 문서 만들기', 'group': 'docs', 'scope': 'project', 'menu': False, 'target': {'do': 'docNew'},
     'desc': '이 프로젝트에서 쓸 양식을 고르고 문서를 만들어요',
     'keywords': ['문서 만들기', '초안 만들기', '새 문서', '보고서 쓰기', '문서 쓰기']},
    {'id': 'form-write', 'label': '내 양식으로 쓰기', 'group': 'docs', 'scope': 'project', 'menu': False, 'target': {'do': 'formWrite'},
     'desc': '가진 한글 양식(.hwpx)을 올리고 넣을 내용을 주면 AI가 그 양식 모양대로 채워 한글 파일로 만들어요',
     'keywords': ['양식 채우기', '양식에 맞춰', '양식대로', '내 양식', '양식 올리기', '서식 채우기', 'hwpx 채우기', '양식 작성', '서식 작성', '빈칸 채우기']},
    {'id': 'forms', 'label': '양식 찾기', 'group': 'docs', 'scope': 'company', 'target': {'do': 'forms'},
     'desc': '표준용역체계 양식을 번호·이름으로 찾고 내려받거나 그 양식으로 써요',
     'keywords': ['표준양식', '서식', '양식', '착수계', '템플릿', '표준용역', '한글 양식']},
    {'id': 'chat', 'label': '대화', 'group': 'ai', 'scope': 'me', 'target': {'do': 'chat'},
     'desc': '대표 에이전트(봄)에게 묻고 일을 시켜요',
     'keywords': ['ai', '봄', '대표 에이전트', '질문', '물어보기', '챗봇', 'ai에게 묻기', '대화창']},
    {'id': 'agent-tasks', 'label': '맡긴 일', 'group': 'ai', 'scope': 'me', 'target': {'go': 'agents', 'part': 'tasks'},
     'desc': '에이전트에게 맡긴 일의 진행·결과',
     'keywords': ['에이전트', '맡긴 일', '일 시키기', '진행 상황', '결과']},
    {'id': 'agent-team', 'label': '팀 구성', 'group': 'ai', 'scope': 'me', 'target': {'go': 'agents', 'part': 'teams'},
     'desc': '분야별 에이전트 팀과 팀원의 AI·모델',
     'keywords': ['에이전트 오피스', '오피스', '에이전트 팀', '팀 만들기', '모델']},
    {'id': 'account', 'label': '내 정보', 'group': 'settings', 'scope': 'me', 'target': {'go': 'weekly', 'wk': 'nav-account'},
     'desc': '이름·팀·비밀번호',
     'keywords': ['내 정보', '비밀번호', '계정', '프로필', '비밀번호 바꾸기']},
    {'id': 'pc-ai', 'label': '내 PC·AI 연결', 'group': 'settings', 'scope': 'me', 'target': {'go': 'weekly', 'wk': 'nav-account', 'part': 'ai'},
     'desc': '이 PC의 연결 프로그램 설치·상태, Claude·Codex 로그인, 자동 업데이트',
     'keywords': ['ai 연결', 'pc 연결', '설치', '연결 프로그램', '설치 파일', '로그인', 'claude', '자동 업데이트', '내 정보 · ai 연결']},
    {'id': 'users', 'label': '직원 관리', 'group': 'settings', 'scope': 'company', 'admin': True, 'target': {'go': 'weekly', 'wk': 'nav-users'},
     'desc': '가입 승인·계정·권한, 연결 프로그램 자동 업데이트 단계',
     'keywords': ['직원', '가입 승인', '계정 관리', '권한', '사용자']},
    {'id': 'settings', 'label': '회사 연결 설정', 'group': 'settings', 'scope': 'company', 'admin': True, 'target': {'go': 'settings'},
     'desc': '회사 정보·하이웍스 메일·구글 드라이브·GitHub·회사 AI 연결',
     'keywords': ['연결 설정', '하이웍스', '메일 연결', '구글 드라이브', 'github 토큰', '회사 정보', 'api 키', '설정']},
    {'id': 'contrib', 'label': '팀 기여도', 'group': 'settings', 'scope': 'project', 'admin': True, 'target': {'go': 'contrib'},
     'desc': '팀원별 담당 작업과 GitHub 활동',
     'keywords': ['기여도', '커밋', '팀 성과']},
    {'id': 'manual', 'label': '사용 설명서', 'group': 'help', 'scope': 'me', 'target': {'do': 'manual'},
     'desc': '일봄 사용 설명서를 열어요',
     'keywords': ['도움말', '설명서', '사용법', '매뉴얼', '도움']},
]

IDS = {f['id'] for f in FEATURES}
SCOPES = {'project', 'all', 'company', 'me'}


def path_of(f):
    if f['group'] == 'help':
        return '왼쪽 메뉴 맨 아래 › ' + f['label']
    return f"왼쪽 메뉴 › {GROUP_NAME[f['group']]}" + ('' if f['group'] == 'home' else f" › {f['label']}")


def visible(user):
    """이 사람에게 보이는 기능. 관리자 전용·관리자와 대표 전용·직원 전용을 거른다."""
    role = (user or {}).get('role')
    admin, lead = role == 'admin', role in ('admin', 'ceo')
    return [f for f in FEATURES if (admin or not f.get('admin')) and (lead or not f.get('lead')) and not (lead and f.get('staff'))]


def _norm(s):
    return ' '.join(str(s or '').lower().replace('·', ' ').split())


def score(f, q):
    """정확 4 → 이름 앞부분 3 → 동의어 정확·앞부분 2 → 이름·동의어·설명 부분 1 → 0(안 맞음). 여러 낱말이면 모두 들어 있어야 한다."""
    q = _norm(q)
    if not q:
        return 0
    label, keys = _norm(f['label']), [_norm(k) for k in f['keywords']]
    if q == label:
        return 4
    if label.startswith(q):
        return 3
    if any(k == q or k.startswith(q) for k in keys):
        return 2
    hay = ' '.join([label, *keys, _norm(f.get('desc'))])
    return 1 if all(w in hay for w in q.split()) else 0


def find(user, q, limit=6):
    hits = [(score(f, q), i, f) for i, f in enumerate(visible(user))]
    hits = sorted((h for h in hits if h[0]), key=lambda h: (-h[0], h[1]))
    return [h[2] for h in hits[:limit]]


def client_list(user=None):
    """화면에 넣는 목록. user를 주면 그 사람에게 보이는 것만, 없으면 전부(통합 화면은 로그인 전에 만들어지므로
    화면이 로그인한 사람의 역할로 admin·lead·staff를 거른다 — automation/navigation.js navFeatures)."""
    items = FEATURES if user is None else visible(user)
    return {'groups': [{'id': k, 'label': v} for k, v in GROUPS],
            'features': [{**f, 'path': path_of(f)} for f in items]}


@tool('work_find_feature', '일봄 화면에서 어떤 기능이 어디 있는지 찾습니다. 사용자가 「엑셀 어디서 받아?」「회의록 어디에 올려?」「양식은 어디 있어?」처럼 '
      '화면·메뉴 위치를 물으면 부르고, 돌려준 path(왼쪽 메뉴 위치)를 그대로 알려 줍니다. 결과가 없으면 지어내지 말고 찾기(Ctrl+K)를 써 보라고 안내합니다.',
      {'query': {'type': 'string', 'minLength': 1, 'maxLength': 60, 'description': '하려는 일이나 기능 이름(예: 엑셀 다운로드, 회의록 올리기)'}},
      required=('query',))
def find_feature(ctx, a):
    hits = find(ctx.user, a.get('query') or '')
    return {'features': [{'name': f['label'], 'path': path_of(f), 'what': f['desc'],
                          'needs_project': f['scope'] == 'project', 'admin_only': bool(f.get('admin')), 'lead_only': bool(f.get('lead'))} for f in hits],
            'tip': '화면 위쪽 「찾기」(Ctrl+K)에 같은 말을 넣어도 바로 그 화면으로 가요.'}
