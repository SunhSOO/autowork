# PC 대화창 · 모델·노력 고르기 · 우리 역할(수주·발주) — 2.12.0

## PC 대화창 (연결 프로그램 2.8.0)
- 업무자동화 연결(`GailabSetup.exe --worker`)이 켜져 있으면 알림 영역에 일봄 아이콘이 생긴다. 아이콘을 누르거나 **Ctrl+Alt+B**(이미 다른 프로그램이 쓰면 Ctrl+Alt+J)를 누르면 대화 전용 창이 열리고, 앞에 있을 때 다시 누르면 내려간다(`connectors/windows/ChatWindow.cs`).
- 창은 Edge 앱 창(없으면 Chrome, 둘 다 없으면 기본 브라우저)이고 프로필은 `%LOCALAPPDATA%\GailabWeeklyReport\<연결>\chatwindow`에 따로 둔다. 창 제목 「일봄 대화」로 찾는다.
- 로그인: 연결 프로그램이 자기 연결 키로 `POST /api/connector/chat-login`을 불러 1분짜리 한 번 쓰는 입장 주소(`/chat/open?code=…`)를 받는다. 그 주소가 세션을 만들고 `/automation/?chat=solo`로 넘긴다(`server/chat_window.py`). 연결 키는 주소나 화면에 넣지 않는다. 입장 주소는 로그인 쿠키로는 만들 수 없다.
- `?chat=solo`이면 대화창만 창 가득 보인다(`automation/chat.js` 끝). 답 아래 「화면 열기」는 새 창에서 일봄 전체 화면을 연다. 세션이 끝나 로그인 화면이 뜨면 창 제목이 「일봄 대화 · 로그인 필요」가 되고, 단축키를 누르면 그 창을 닫고 새 입장 주소로 다시 연다.
- **화면 동그라미**(2.13.1, `connectors/windows/Bubble.cs`): 바탕 화면 오른쪽 아래에 늘 떠 있는 보라 「봄」 동그라미. 누르면 대화창을 열고(동그라미 바로 위, 자리가 모자라면 왼쪽) 다시 누르면 내린다. 끌어서 옮기면 `bubble.txt`에 자리를 기억하고, 오른쪽 클릭·알림 영역 메뉴의 「화면에 동그라미 보이기」로 숨길 수 있다(`bubble-hidden`). 다른 창의 입력을 빼앗지 않고(WS_EX_NOACTIVATE) Alt+Tab에 나오지 않는다. 층 창(UpdateLayeredWindow)으로 가장자리를 부드럽게 그리고, 이 프로세스를 DPI 인식으로 바꿔 고해상도에서 흐리지 않게 했다(브라우저에 넘기는 창 크기·자리는 배율로 나눈 값).
- 지원용: `GailabSetup.exe --chat <연결 파일>`은 알림 영역 없이 대화창을 한 번 연다.
- Ctrl+Alt+Space는 Claude Desktop의 빠른 입력이 써서 피했다. 두 단축키를 모두 다른 프로그램이 쓰면 등록하지 못하고, 아이콘 설명에서 단축키가 빠진다(아이콘은 그대로 쓸 수 있다).

## 모델·노력 고르기
- 대화창 아래 AI·모델 고르기 옆에 「노력」(기본·낮음·보통·높음·매우 높음·최대)을 둔다. Claude Code는 `--effort`, Codex는 `-c model_reasoning_effort=…`로 넘긴다. Gemini는 없다.
- 모델 목록(`server/chat_sessions.py` `MODELS`): Claude는 별칭(fable·opus·sonnet·haiku), Codex는 연결 프로그램 2.8.0이 PC의 `~/.codex/models_cache.json`에서 목록에 보이는 모델을 1분마다 알려 주고(`automation_workers.models`), 없으면 서버 목록을 쓴다.
- 모델은 연결 프로그램 2.7.0부터, 노력은 2.8.0부터 PC에 넘어간다. PC 연결이 꺼져 있으면(버전을 모름) 막지 않고 고르게 두고, 켜져 있는데 예전 연결 프로그램이면 「연결 프로그램을 다시 받으세요」 안내를 누르면 내 정보로 간다. 고를 수 있는 목록은 대화창을 열 때마다, PC가 꺼져 있으면 20초마다 다시 읽는다(전에는 처음 한 번만 읽어서 PC가 나중에 켜져도 회색으로 남았다).

## 우리 역할(수주·발주)과 표준양식
- 표준양식 86종의 「사용」 칸으로 그 양식을 쓰는 역할을 붙인다(`server/standard_forms.py` `sides`): 공통·내부 → 둘 다, 「수주 (발주 시 업체에 요구)」처럼 반대 역할에서도 쓰는 것은 둘 다.
- 표준양식 화면에 「전체 / 우리가 수주처 / 우리가 발주처」를 두고 고른 것은 그 PC에 기억한다.
- 프로젝트마다 우리 역할을 정한다: 처음 화면 새 프로젝트(기본 수주처)와 프로젝트 목록의 역할 칸. 상태 노트(`wbs/프로젝트.md`)의 `role`에 저장하고 상태 이력에 남는다(동기화로 팀원에게도).
- 대화 도구: `work_list_forms`에 `role`·`project`(그 프로젝트의 역할로 거름), `work_create_project`에 `role`, 새 도구 `work_set_project_role`.
