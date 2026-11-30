# 대화창에서 문서 받기·첨부·일정 달력

직원이 자기 Claude(데스크톱·웹·Code)나 Codex에서 연결 프로그램으로 쓰는 기능이다.

| 하고 싶은 일 | 도구 | 대화창에서 보이는 것 |
| --- | --- | --- |
| 일정·WBS 보기 | `work_show_calendar` | 월 달력 ↔ WBS 간트 화면(MCP Apps). 그리지 못하는 앱은 markdown 달력 표 + 글자 간트 |
| 자료 첨부 | `work_attach_files` → 화면이 `work_attach_upload` 호출 | 끌어다 놓는 첨부 칸. 그리지 못하는 앱은 1시간짜리 올리기 링크(`/up/…`) |
| 문서 받기 | 기존 도구의 `download`, `work_list_forms`, `work_weekly_standard_hwpx` | 로그인 없이 12시간 열리는 본인 전용 링크(`/dl/…`) |
| PC에 저장 | `work_save_to_pc` | 연결 프로그램이 링크의 파일을 다운로드 폴더에 저장하고 경로를 알려 줌 |

## 링크 (server/chat_links.py)
- 링크에는 직원 번호·종류·대상·만료 시각이 들어 있고 서버 비밀 키(DB `app_secrets`)로 서명한다. 한 글자만 바뀌어도 열리지 않는다.
- 열 때마다 그 직원이 활성 계정인지, 지금도 그 프로젝트·종합본(관리자)·양식에 권한이 있는지 다시 확인한다.
- 받기 링크로는 올릴 수 없고, 올리기 링크로는 받을 수 없다.

## 화면 (connectors/ui/)
- `calendar.html`, `attach.html`: MCP Apps(`text/html;profile=mcp-app`) 화면. 외부 요청이 없고 데이터는 호스트가 건네는 도구 결과뿐이다.
  링크는 `ui/open-link`로 호스트에게 열어 달라고 한다.
- 서버가 `/api/connector/ui`로 내려주므로 화면을 고쳐도 연결 프로그램을 다시 설치하지 않아도 된다.
- `upload.html`: 브라우저용 올리기 페이지(`/up/…`).

## 연결 프로그램
`connectors/bridge.mjs`(Node), `connectors/windows/Setup.cs`(Windows) 둘 다 2.6.0부터:
- `resources/list`·`resources/read`로 화면을 넘기고, 화면 도구 결과에 `structuredContent`를 붙인다.
- `localSave` 도구는 서버로 보내지 않고 보고 서버의 `/dl/` 링크만 받아 다운로드 폴더에 저장한다.

예전 연결 프로그램에서도 링크·markdown 달력은 그대로 된다. 대화창 달력·첨부 칸·PC 저장은 새 연결 프로그램을 설치해야 보인다.
실제 Claude 앱에서 화면이 뜨는지는 아직 확인하지 못했다. 시험용 호스트(ui/initialize → tool-result → tools/call)로만 확인했다.

## 예전 연결 프로그램 다시 설치 안내
- 연결 프로그램은 요청마다 `X-Gailab-Connector: <버전>`을 보낸다. 서버는 연결마다 `connections.client_version`에 남긴다(예전 프로그램은 비어 있음).
- 지금 버전은 `server/setup_packages.py`의 `CONNECTOR_VERSION`. 연결 프로그램 두 곳의 버전과 같아야 한다(시험이 확인).
- 웹(업무자동화·주간보고)에 로그인하면 `static/connector-update.js`가 `/api/connector-status`를 보고, 쓴 적 있는 예전 연결이 있으면 팝업을 띄운다.
  「새 연결 프로그램 받기」는 바로 Windows 설치 파일을 받는다. 다시 설치하면 그 PC의 이전 연결이 새것으로 바뀌고 이전 키는 해제된다. 「나중에」는 그날만 숨긴다.
- 대화에서도 `whoami`·`work_list_projects` 결과에 `connector_update` 안내가 붙어 Claude가 알려 준다.
- 버전을 올릴 때: 세 곳의 버전을 함께 올리고, 서버에서 Windows 설치 파일을 다시 빌드한다.
