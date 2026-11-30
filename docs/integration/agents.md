# 내 에이전트 (대표 에이전트 · 분야별 팀)

사람마다 **대표 에이전트** 하나와, 직접 꾸리는 **분야별 팀**(팀원 에이전트)이 있다. 이전에 시험한 Agent Office 연동은 걷어냈다.

```
대화창(질문하기) · Claude 연결 대화 ──▶ 대표 에이전트 ──team_delegate / work_agent_delegate──▶ 팀원 에이전트
                                                                                         │ (대기 → 내 PC가 가져감)
「내 에이전트」 화면 ──「일 맡기기」────────────────────────────────────────────────────────────┤
                                                                                         ▼
                                              직원 PC 연결 프로그램 · 본인 Claude Code (업무 도구만) ──▶ 결과 → 「맡긴 일」
```

## 화면 (업무자동화 왼쪽 메뉴 「🤖 에이전트 › 내 에이전트」, `automation/agents.js`)
- 대표 에이전트: 이름·지침 고치기, 대화하기(오른쪽 아래 대화창 제목이 대표 이름으로 바뀐다), 일 맡기기
- 분야별 팀: 예시(문서팀·일정관리팀·자료분석팀·품질팀)로 만들거나 새로 만든다. 팀원마다 이름·역할·지침·권한(읽기만 / 기록까지)
- 맡긴 일: 대기 · 작업 중 · 완료 · 실패 · 취소, 결과 보기(표·제목 그대로), 대기 중 취소
- 내 PC 연결 상태: 꺼져 있으면 맡긴 일은 대기하다가 PC가 켜지면 처리된다

## 실행 (`server/agents.py`, `server/automation_jobs.py`)
- 맡긴 일은 `agent_tasks`에 대기로 쌓이고, 그 직원 PC가 쉴 때(poll) 하나씩 `automation_jobs`로 바뀌어 처리된다. 대화가 먼저다.
- 에이전트 지침 = 업무자동화 대화 기본 지침 + 역할 블록(대표: 팀 명단·나눠 맡기는 법 / 팀원: 보고 형식·권한).
- 도구 권한: 팀원은 실행 카드(propose_action)를 못 쓰고, 「읽기만」이면 작업 메모·문서 초안 등록도 없다. 대표(대화)는 `team_status`·`team_delegate`·`team_result`가 더 있다.
- 일정 변경·삭제·확정 같은 실행은 어떤 에이전트도 하지 못한다(사람이 화면·대화 카드에서 한다).
- 15분 넘게 끝나지 않은 일은 실패로 바꾼다.

## Claude·Codex 연결 대화 (`server/chat_tools.py`)
- `work_agent_team`: 대표 이름·지침(persona), 팀·팀원(agent_id), 최근 맡긴 일
- `work_agent_delegate`: 팀원에게 맡기기 / `work_agent_task`: 결과 보기
- 대화 규칙 11번: 이 대화에서 Claude는 사용자의 대표 에이전트로 응대한다.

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
`agent_teams`, `agents`(lead=1 이 대표, engine), `agent_tasks`(engine, prompt는 화면에 내보내지 않음), `automation_jobs`(agent_task_id, engine), `automation_workers.engines`.
본인 것만 보고 고칠 수 있다.
