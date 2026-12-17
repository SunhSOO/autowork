# 에이전트 오피스 (대표 에이전트 · 분야별 팀)

사람마다 **대표 에이전트** 하나와, 직접 꾸리는 **분야별 팀**(팀원 에이전트)이 있다. 이전에 시험한 Agent Office 연동은 걷어냈다.

```
대화창 · Claude 연결 대화      ──▶ 대표 에이전트 ──team_delegate / work_agent_delegate──▶ 팀원 에이전트
                                                                                         │ (대기 → 내 PC가 가져감)
「에이전트 오피스」 ──「맡기기」 ────────────────────────────────────────────────────────────┤
                                                                                         ▼
                                              직원 PC 연결 프로그램 · 본인 Claude Code (업무 도구만) ──▶ 결과 → 「맡긴 일」
```

## 화면 (일봄 왼쪽 메뉴 「내 업무 › 에이전트 오피스」, `automation/agents.js`)
- 위쪽 대표 카드: 세 단계 설명과 「일 맡기기」 단추 하나. 누르면 대화창이 「맡겨 두기」로 열린다(chat.js `cxMode('task')`). 맡겨 두기는 한 번만 쓰는 모드라 저장하지 않고, 맡기거나 창을 닫으면 「바로 답」으로 돌아간다. 입력칸 위 띠에 맡길 사람·프로젝트가 보인다.
- 맡기면 대화 안에 「#번호 ○○에게 맡겼어요」 카드가 화면에만 남는다(서버 대화 기록에는 저장하지 않음).
- 팀원 카드: 「맡기기」(대화창에서 그 팀원을 골라 둔다) · 「설정」(이름·역할·지침·AI·권한, 팀에서 빼기). 팀은 「팀 설정」에서 고치거나 지운다. 이미 있는 추천 팀은 다시 만들 수 없다.
- 맡긴 일: 대기 · 작업 중 · 완료 · 실패 · 취소. 모든 줄을 열 수 있고(Enter로도), 결과가 없으면 `agWhy`가 이유(PC 꺼짐·그 AI 준비 안 됨·몇 분째 작업 중)를 보여 준다. 대표가 나눈 일(`parent_id`)은 부모 아래 └ 줄로 묶는다.
- 알림의 「맡긴 일 끝남」에는 `task_id`가 실려 누르면 그 일의 결과 창이 열린다(`server/notices.py`).
- 내 PC 연결 상태가 오른쪽 위에 보이고, 팀이 쓰는 AI 중 이 PC에서 못 쓰는 것만 ⚠로 알린다. 대화창이 열려 있으면 오피스 화면 밖에서도 처리 중인 일을 8초마다 새로 읽는다.

## 실행 (`server/agents.py`, `server/automation_jobs.py`)
- 맡긴 일은 `agent_tasks`에 대기로 쌓이고, 그 직원 PC가 쉴 때(poll) 하나씩 `automation_jobs`로 바뀌어 처리된다. 대화가 먼저다.
- 에이전트 지침 = 화면 대화와 같은 규칙(`server/instructions.py`의 `task`) + 역할 블록(대표: 팀 명단·나눠 맡기는 법 / 팀원: 보고 형식·권한).
- 도구 권한: 맡긴 일에는 실행 카드(`propose_action`)와 확인이 필요한 도구(`confirmed` 인자·프로젝트 만들기·상태 바꾸기 등)를 주지 않는다. 팀원은 읽기 도구만, 「기록까지」 팀원은 `work_add_task_note`·`work_save_document`도. 대표는 `team_status`·`team_delegate`·`team_result`가 더 있다.
- 일정 변경·삭제·확정·제출 같은 실행은 맡긴 일에서 하지 못한다. 대표는 바꿀 내용을 결과의 「확인이 필요한 일」에 적고, 사람이 화면이나 대화(카드·"실행해")에서 한다.
- 15분 넘게 끝나지 않은 일은 실패로 바꾼다.

## 사람이 보낸 업무 지시 → 내 에이전트 (`server/person_orders.py`, 3.3.0)
- 업무 지시(`person_order`)는 대화(`work_order_person`), 메신저 에이전트(`source='messenger'`, 방·메시지 번호를 함께 둠), 메신저의 「업무 지시로」에서 생긴다. 만들기는 모두 `create()` 하나.
- 받은 사람의 선택: 「내 에이전트에게 맡기기」(`delegate`, 프로젝트가 비면 내가 참여하는 프로젝트를 골라야 함), 「내가 할게요」(`accept`), 「지시 아니에요」(`dismiss` → `dismissed`, 보낸 사람에게 알림). 보낸 사람은 「지시 취소」.
- 「나에게 온 업무 지시는 바로 처리」(`order_pref.auto_delegate`): 본인만 화면에서 켠다(`PUT /api/orders/prefs`, 대화 도구 없음). 켜면 지시가 생기는 즉시 `auto_delegate()`가 내 대표 에이전트에게 맡긴다. 프로젝트가 없거나 대표 에이전트가 없으면 맡기지 않고 그 이유를 남긴다.
- 맡긴 일이 끝나면(`finish`) 지시가 메신저에서 왔을 때 그 방에 결과 첫 문단을 알린다(`messenger_agent.task_finished`). 자세한 것은 [messenger.md](messenger.md).

## Claude·Codex 연결 대화 (`server/chat_tools.py`)
- `work_agent_team`: 대표 이름·지침(persona), 팀·팀원(agent_id), 최근 맡긴 일
- `work_agent_delegate`: 팀원에게 맡기기 / `work_agent_task`: 결과 보기
- 대화 규칙(`work_list_projects`의 guide = `instructions.connect_guide()`)의 「대표 에이전트」 항목: 이 대화에서 Claude는 사용자의 대표 에이전트로 응대한다.

## 에이전트마다 고르는 AI (Claude · Codex · Gemini)
- 대표와 팀원마다 「AI」를 고른다(예시 팀은 만들 때 한 번에). 대표의 AI는 화면 대화창에도 쓰인다(Claude가 아니면 질문마다 새 대화).
- 연결 프로그램(2.6.0, `connectors/windows/Worker.cs`)이 이 PC에서 쓸 수 있는 AI를 1분마다 확인해 서버에 알린다. 서버는 그 PC에서 준비된 AI의 일만 넘긴다.
  예전 연결 프로그램은 알리지 않으므로 Claude 일만 받는다. 화면 위쪽에 ✔ Claude · ✕ Codex · ✕ Gemini 처럼 보인다.
- 실행 방법 (모두 업무 도구 `gailab` 하나만, 요청은 표준 입력 UTF-8)
  - Claude Code: `claude -p --strict-mcp-config --tools "" --allowedTools mcp__gailab` (기존)
  - Codex: `codex exec --json --ignore-user-config --sandbox read-only --disable shell_tool/apps/browser_use/computer_use`,
    `-c approval_policy="never"`, `-c mcp_servers.gailab.default_tools_approval_mode="approve"`, 지침은 `developer_instructions`, 결과는 `-o` 파일.
    npm 껍데기(.cmd)를 거치지 않고 `node …/@openai/codex/bin/codex.js`로 실행한다.
  - Gemini: 요청마다 만든 폴더에 `.gemini/settings.json`(gailab만 trust, 기본 도구는 허용 목록을 없는 이름 하나로 막고 제외 목록에도 넣음)과 `GEMINI.md`(지침),
    `gemini --skip-trust --allowed-mcp-server-names gailab -o stream-json -p …`. 자동 승인(--yolo)은 쓰지 않는다.
- **Gemini는 개인 Google 계정 로그인을 더 이상 받지 않는다**(2026-11 확인: "Gemini Code Assist for individuals" 종료, Antigravity로 안내).
  `GEMINI_API_KEY`(또는 회사 Vertex 설정)가 PC 환경 변수에 있어야 「준비됨」이 된다. Gemini 실제 실행은 API 키가 없어 가짜 CLI로만 시험했다.
- 2026-11-30 이 PC에서 실제 Codex로 맡긴 일을 처리해 확인했다(업무 도구 호출·한국어 요청·세 줄 형식 지킴).
- 고친 버그: 연결 프로그램이 요청을 Windows 코드 페이지(CP949)로 보내 한글 요청·질문이 깨져 AI에게 가던 문제 → UTF-8로 보낸다.

## 데이터
`agent_teams`, `agents`(lead=1 이 대표, engine), `agent_tasks`(engine, prompt는 화면에 내보내지 않음), `automation_jobs`(agent_task_id, engine), `automation_workers.engines`, `person_order`(source·room_id·message_id, 3.3.0), `order_pref`.
본인 것만 보고 고칠 수 있다.

## 화면 대화창 = 연결 대화와 같은 기능 (`server/chat_scope.py`)
- 대화창(대표)과 맡긴 일의 도구는 연결 대화와 같은 업무 도구(`work_*`)·주간보고 도구(`report_*`)에 팀 도구(`team_*`)를 더한 것이다. 연결 프로그램이 일마다 도구 목록을 서버에 물으므로 다시 설치할 필요가 없다.
- 한 프로젝트에 묶인 원본 업무 도구(`list_tasks`·`get_current_decisions`·`save_document_draft` 등 11개)는 같은 일을 하는 `work_*`와 겹쳐 주지 않는다(2026-12-02, 질문마다 보내는 도구 정의가 약 3할 줄었다). 원본에서는 실행 카드 `propose_action`만 서버가 직접 준비한다(`automation_jobs.CARD`). `work_*`에 project를 빠뜨리면 대화·맡긴 일의 프로젝트로 채운다.
- 지시문은 한 벌(`server/instructions.py`): 공통 규칙 `RULES`를 화면 대화(`screen`, 프로젝트 화면은 실행 카드, 처음 화면은 `work_task_action` 확인), 맡긴 일(`task`), 연결 대화 guide(`connect_guide` = RULES + PC 파일·대표 에이전트 규칙)가 같이 쓴다. 원본 `assistant/chat.py`의 지시문과 skills 문서는 회사 서버에서 쓰지 않는다.
- 빼는 것: `work_task_action`(대화창은 실행 카드 `propose_action`), `work_add_files`·`work_save_to_pc`(PC 경로 전용 — 대화창은 링크를 바로 누른다), `work_attach_upload`, `work_agent_*`(대표는 `team_*`), `get_writing_request`.
- 주간보고 도구 정의는 `server/weekly_tools.json` = `connectors/bridge.mjs`와 같다(테스트가 비교한다). 이름 앞에 `report_`를 붙여 업무 도구의 `list_projects`와 겹치지 않게 한다.
- 팀원 에이전트에게는 읽기 도구만 준다. 「기록까지」 팀원만 `work_add_task_note`·`work_save_document`를 더 받는다.
- 대화창 진행 표시는 도구마다 이름을 붙인다(일정 달력·주간보고 초안 저장 등).
- 한계: 연결 프로그램 2.6.0은 대화창 도구 호출을 15초까지 기다린다. 아주 큰 한글 파일 변환은 시간이 넘을 수 있다.

## 대화창 대화 목록·AI·모델 (`server/chat_sessions.py`, `automation/chat.js`)
- 대화창은 왼쪽 대화 목록 + 오른쪽 대화 두 칸이다(☰로 목록 숨기기, 처음 화면에 붙은 대화창도 같다). 목록은 오늘·어제·지난 7일·그 전으로 묶고 찾기·다시 열기·지우기(본인 것만, 답하는 중이면 못 지움)가 된다.
- 대화 하나 = `automation_jobs.conversation`(화면이 만든 번호). 예전 줄은 Claude 세션 번호로 묶는다. API: `GET /api/chat-sessions`, `GET·DELETE /api/chat-sessions/{id}`, `GET /api/chat-sessions/options`.
- 입력칸 아래에서 AI·모델을 고른다: Claude(기본·Opus·Sonnet·Haiku), Codex(기본), Gemini(기본). 서버가 허용 목록(`MODELS`)으로 확인하고 `automation_jobs.model`에 남긴다. 연결 프로그램 2.7.0부터 PC에서 `--model`(Claude)·`-m`(Codex·Gemini)로 넘긴다. 그 전 연결 프로그램이면 모델 칸이 막히고 기본 모델로 답한다.
- AI가 앞 대화를 기억하지 못할 때(Claude가 아니거나, 다른 PC·다른 AI로 이어 물을 때) 서버가 앞 대화(최근 6,000자)를 지시문에 붙인다. Claude 세션 이어 묻기는 같은 PC·Claude 세션일 때만.

## 어느 AI가 처리하나 (3.4.0)

- 팀원마다 고른 AI(Claude·Codex·Gemini·회사 AI)가 기본이에요.
- PC가 일을 가져갈 때(`agents.next_job` → `agent_routing.pick_for_pc`): 그 PC에 있는 AI의 일이면 그대로 가져가요. **켜진 내 PC 어디에도 없는 AI**의 일이면 이 PC의 AI가 대신해요(Claude → Codex → Gemini 차례). 다른 PC에 그 AI가 켜져 있으면 그 PC를 기다려요.
- 대신 처리하면 모델은 그 AI의 기본, 노력은 그 AI가 받는 값일 때만 그대로예요. 맡긴 일에는 `engine`(팀원의 AI)과 `ran_engine`(실제로 처리한 AI)이 함께 보여요.
- 회사 AI로 고른 팀원의 일은 PC가 가져가지 않고 서버가 올라마로 처리해요(`agent_routing.local_tick`, 동시에 2건). 회사 AI가 없는 서버에서는 PC가 대신해요.
- 한글 양식·kordoc 도구는 회사 서버 도구라 어느 AI로 처리하든 같은 도구 목록을 받아요(`Jobs.tool`, `chat_scope.tools`).
- 기다리는 일 하나는 `POST /api/agents/tasks/{id}/ai`(화면의 「○○로 처리」, 대화 도구 `work_change_task_ai`)로 다른 AI에 넘겨요. 팀원 설정은 바뀌지 않아요.
