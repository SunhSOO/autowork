# 회사 서버 배포

- 주소: http://192.168.0.115:18765
- SSH: administrator@192.168.0.115, 포트 22
- 경로: /home/administrator/gailab-weekly-report
- Compose 프로젝트: gailab-weekly-report
- 앱: gailab-weekly-report-web-1
- 데이터 볼륨: gailab-weekly-report-data
- 전용 네트워크: gailab-weekly-report-network
- 기존 로컬 사용자와 보고 데이터를 SQLite 일관성 백업으로 이전합니다. 서버 로그인 비밀번호는 배포 파일에 저장하지 않습니다.

## 운영

해당 경로에서 실행합니다. 반드시 이 프로젝트의 compose.yaml을 사용합니다.

```sh
docker compose ps
docker compose logs --tail=100 web
docker compose restart web
```

`docker compose stop`은 이 앱만 중지하며 데이터를 삭제하지 않습니다. 데이터 볼륨을 삭제하는 `down -v`는 사용하지 않습니다.

## 백업

실행 중인 데이터베이스는 SQLite backup으로 복사합니다.

```sh
mkdir -p backups
stamp=$(date +%Y%m%d-%H%M%S)
docker compose exec -T --interactive=false web python -c "import sqlite3; s=sqlite3.connect('/app/data/weeknote.sqlite3'); d=sqlite3.connect('/tmp/report-backup.sqlite3'); s.backup(d); d.close(); s.close()"
docker compose exec -T --interactive=false web python -c "import sys,pathlib; sys.stdout.buffer.write(pathlib.Path('/tmp/report-backup.sqlite3').read_bytes())" > "backups/report-${stamp}.sqlite3"
chmod 600 "backups/report-${stamp}.sqlite3"
```

## 업데이트

먼저 백업하고 소스를 갱신한 뒤 `docker compose up -d --build --wait`를 실행합니다. 데이터는 이미지와 분리된 볼륨에 보존됩니다.

## 서버 재부팅

서버가 꺼졌다 켜지면 앱은 다음 두 단계로 다시 올라옵니다.

1. Docker가 부팅 때 자동으로 시작되고(`docker.service` enabled), `restart: unless-stopped` 설정에 따라 앱 컨테이너를 시작합니다. 앱이 죽었을 때도 이 설정으로 다시 시작됩니다.
2. 1번이 실패했을 때를 대비해 `administrator` 계정의 crontab이 부팅 때마다 `scripts/start_after_boot.sh`를 실행합니다.

```
@reboot /home/administrator/gailab-weekly-report/scripts/start_after_boot.sh >> /home/administrator/gailab-weekly-report/boot-start.log 2>&1
```

2번이 필요한 이유: 이 서버는 주소 192.168.0.115를 공유기(192.168.0.1)에서 DHCP로 받고, 앱은 그 주소에만 포트를 엽니다. 부팅 때 랜이 늦게 연결되면 주소가 없어 컨테이너 시작이 `cannot assign requested address`로 실패하는데, Docker는 시작에 실패한 컨테이너를 다시 시도하지 않습니다. 2026-10-30 11:08 재부팅 때 랜이 4분 30초 늦게 연결되어 실제로 발생했고, 다음 날 18:41 재부팅 때까지 앱이 내려가 있었습니다.

스크립트는 부팅 후 최대 24시간 동안 10초마다 확인하다가 주소가 생기면 컨테이너를 다시 만듭니다. 정상이면 한 줄만 남기고 바로 끝납니다. `docker compose stop`으로 직접 중지했거나 `docker compose down`으로 지운 경우는 건드리지 않습니다. 결과는 `boot-start.log`에 남습니다.

- 확인: `crontab -l`, `cat boot-start.log`
- 손으로 복구: `docker compose up -d --force-recreate`. 시작에 실패한 컨테이너는 네트워크에서 떨어져 있어서 `docker start`나 `docker compose start`로 켜면 실행 중으로 보여도 포트가 열리지 않습니다.
- 해제: `crontab -e`에서 위 줄을 지웁니다.
- 스크립트는 줄 끝이 LF여야 합니다(`.gitattributes`에 지정). 고친 뒤에는 서버에서 `sh -n scripts/start_after_boot.sh`로 확인합니다.

서버 관리자 권한이나 장비 접근이 필요해 확인하지 못한 것: 정전 뒤 전원이 돌아오면 서버가 스스로 켜지는지(BIOS의 Restore AC Power Loss), 공유기에서 192.168.0.115가 이 서버에 고정 할당되어 있는지. 주소가 바뀌면 앱이 포트를 열지 못하고 직원들의 연결 프로그램도 접속하지 못합니다.

## 프로젝트 삭제

관리자는 프로젝트 열기 → 프로젝트 설정 → 프로젝트 삭제에서 프로젝트명을 정확히 입력해 삭제합니다. 모든 주차의 개인보고, 수정 이력, 종합보고, 참여 정보, 작성 가이드라인 및 Claude 작성 요청이 함께 삭제됩니다. 직원 계정, 다른 프로젝트, 관리자 작업 기록은 유지됩니다. 화면에서 복구하는 기능은 없으며 보고를 남겨야 할 때는 상태를 ‘종료’로 변경합니다.

삭제 기능 배포 버전: `1.2.2-20261014`. 배포 전 백업: `backups/before-project-delete-20261014.sqlite3`.

## 배포 이력

- `2.17.0-20261202`: **사용성 개선 2순위 A·C** — 처음 화면에 「오늘 할 일」 카드(`GET /api/today`, `server/today.py`: 내 담당 작업 기한 지남·이번 주 마감, 이번 주 보고 안 낸 프로젝트, 관리자는 검토 대기·가입 승인·미제출), 프로젝트 목록에 진행률·다음 마감·검토 대기 칸, 처음 화면 대화창은 쓰기 전엔 한 줄 입력칸+최근 대화·추천 질문(누르면 펼침), 메뉴를 프로젝트(현황~AI 평가) / 내 업무(주간보고 작성·보고서·에이전트 오피스) / 회사 공통(표준양식·직원 관리·팀 기여도·연결 설정)으로. 서버 DB 변경 없음. 임시 컨테이너 65개, 교체 약 6초, 오류 0. 되돌릴 때는 이미지 태그 `2.16.0-20261202`.
- `2.16.0-20261202`: **사용성 개선 1순위**(`docs/ux-improvement.md` 1순위 표) — 종 단추가 알림 목록(새 메일·검토 대기·맡긴 일·수정 요청·가입 승인, `GET /api/notices`·`POST /api/notices/seen`, 동그라미와 「봤음」 공유)을 펼치고 누르면 그 화면으로, 브라우저 confirm/prompt 34곳을 앱 대화상자로(삭제·중지 등은 그 이름의 단추), 처음 화면 프로젝트 줄의 역할·상태·삭제를 ⋯ 메뉴로, 왼쪽 위 프로젝트를 두 줄 단추와 찾기 창으로, 검토·확정의 확정자는 로그인 이름 글자, 잠그기 단추 제거, 주간보고의 팀·직책 띠는 작성 화면에서만·닫기, 표준양식 단추 HWP·HWPX·PDF 미리보기, 안내 글자 진하게(주간보고 --muted #5d6877), onclick 카드·목록을 키보드로, 주간보고 화면에서 대화 단추를 위로·화면 아래 여백. 서버 DB 변경 없음. 브라우저 시험(⋯ 메뉴·삭제 확인 취소·종 목록·프로젝트 찾기·잠그기 없음·표준양식 단추·띠), 임시 컨테이너 63개, 교체 약 6초, 오류 0. 되돌릴 때는 이미지 태그 `2.15.1-20261202`.
- `2.15.1-20261202`: **대화창마다 지금 대화 유지** — 전에는 대화가 화면 메모리에만 있어 새로고침·브라우저 다시 열기·왼쪽 위 프로젝트 바꾸기·PC 대화창 다시 열기마다 빈 대화가 됐고, 답하는 중에 새로고침하면 답이 화면에 다시 나오지 않았다. 이제 브라우저 탭은 탭마다(sessionStorage), PC 대화창은 창 하나로(그 창 전용 프로필의 localStorage), 처음 화면·프로젝트마다 마지막 대화를 기억해 돌아오고, 답하던 질문은 `/api/automation/jobs/{id}`로 끝까지 따라간다(대화 내용 turns에 질문 번호). AI 쪽 기억(Claude 세션 이어 쓰기·다른 AI는 앞 대화 붙이기)은 그대로. 브라우저 시험: 새로고침·프로젝트 오가기·답하던 중 새로고침·새 탭·PC 대화창 다시 열기 확인. 임시 컨테이너 59개, 교체 약 6초, 오류 0. 서버 DB 변경 없음. 되돌릴 때는 이미지 태그 `2.15.0-20261202`.
- `2.15.0-20261202`: **연결 프로그램 2.8.1 · PC 연결 진단** — 김담향(192.168.0.58)·서희원 PC에서 연결이 안 된다는 보고. 김담향 PC는 2.8.0 설치·서버 접속은 정상인데 Claude·Codex 모두 「준비 안 됨」(Codex 모델 목록 파일은 있음 → npm 전역 설치가 아닌 Codex로 보임), 서희원 계정은 10-22 이후 새 연결 없음(192.168.0.22에서 admin 계정 설치본이 18:08까지만 접속). 연결 프로그램이 Claude Code를 `~/.local/bin`·PATH·WinGet·앱 실행 별칭의 claude.exe, npm 전역 cli.js, 예전 로컬 설치, VS Code·Cursor·Windsurf 확장에서, Codex를 npm·PATH·WinGet·별칭의 codex.exe에서 찾고, 예전 Claude Code(auth status 없음)는 로그인 정보 파일로 판단. AI마다 찾은 곳·안 되는 까닭(notes)을 1분마다 서버에 보내 대화창 안내에 보이고, 설치 결과(성공·실패·대기와 AI 상태)를 `POST /api/connector/report`로 보냄(표 `connector_reports`, 열 `automation_workers.notes`). 직원 관리에 **PC 연결** 칸(버전·켜짐·대화 준비 AI·까닭·마지막 설치 결과). 전 직원에게 다시 설치 팝업. 임시 컨테이너 57개, 교체 약 6초, 도메인으로 2분 24회 정상·오류 0, 이 PC에서 2.8.1 진단 보고 확인. 배포 전 백업 `backups/before-2.15.0-20261202-20261202-182510.sqlite3`·소스·이전 연결 프로그램 `backups/GailabSetup-before-2.8.1.exe`. 되돌릴 때는 이미지 태그 `2.14.1-20261202`와 백업 exe, `CONNECTOR_VERSION` 2.8.0.
- `2.14.1-20261202`: **회사 밖 접속(ilbom.duckdns.org) 대비** — 공유기 포트포워드(외부 TCP 18765 → 192.168.0.115:18765)로 회사 밖에서도 열림(HTTP). 새 가입은 잠긴 계정으로 만들고 관리자가 직원 관리의 「가입 승인」을 눌러야 로그인(`users.pending`), 아이디 찾기·비밀번호 재설정은 사내 IP(192.168.0.0/24, 공유기 192.168.0.1 제외 — `WEEKNOTE_INTERNAL_NETS`·`WEEKNOTE_GATEWAY_IPS`)에서만, 관리자 동그라미 알림에 가입 승인 대기, `WEEKNOTE_PUBLIC_URL=http://ilbom.duckdns.org:18765`. 열기 전 확인: 회사 밖 가입·로그인·계정 찾기 시도 없었음. 임시 컨테이너 56개, 교체 약 6초. 되돌릴 때는 이미지 태그 `2.14.0-20261202`(가입 승인이 풀리므로 포트를 먼저 닫을 것).
- `2.14.0-20261202`: **대화창 파일 첨부 · 일봄 정리 6단계** — 웹 대화창(PC 대화창 포함)에 클립 단추·끌어다 놓기·붙여넣기 첨부. 파일은 그 프로젝트 `01_수신원본`에 원본 그대로 저장하고(`server/chat_attach.py`, `POST /api/chat-attach`, 10개·파일당 20MB·합계 40MB, 문서·메일 형식만), 메시지의 「[첨부] …」 줄로 대표 에이전트가 읽기(work_read_file)·양식(work_form_*)·자료 넣기(새 도구 `work_record_file`)를 한다. 6단계: index.html에서 주입 스크립트가 통째로 바꾸는 함수 8개 본문과 안 쓰는 CSS 제거, 서버가 보낼 때 바꾸던 옛 이름을 원본에 반영(server/automation.py의 바꾸기 제거), 연결 설정 AI 카드를 회사 서버 기준 안내로, 「진행율」→「진행률」(엑셀 머리글·기록 포함), 연결 프로그램 화면 문구 해요체·「일봄 연결 프로그램」 이름, 사용 설명서(`automation/docs/메뉴얼.md`)를 지금 일봄 기준으로 새로 씀. 연결 프로그램 2.8.0 그대로 exe만 교체(이전 `backups/GailabSetup-before-2.14.0.exe`). 임시 컨테이너 54개 확인, 화면 전체를 돌며 페이지 오류 0, 교체 약 6초, 교체 후 2분 응답 24회 정상·오류 0. 배포 전 백업 `backups/before-2.14.0-20261202-20261202-174610.sqlite3`, 소스 `backups/source-before-2.14.0-20261202-20261202-174610.tar.gz`. 되돌릴 때는 이미지 태그를 `2.13.2-20261202`로.
- `2.13.2-20261202`: **PC 동그라미 알림 수** — 마지막으로 대화창을 연 뒤 새로 생긴 메일·검토 대기 후보·맡긴 일 끝남/실패·주간보고 수정 요청을 동그라미 오른쪽 위 빨간 숫자와 윈도우 알림 풍선으로 보여 준다(`server/notices.py`, `POST /api/connector/notices`·`…/seen`, 표 `notice_seen`). 연결 프로그램이 1분마다 읽고(네트워크는 UI 밖), 대화창을 열면 숫자를 지운다. 처음 읽을 때를 기준으로 삼아 옛 일이 한꺼번에 뜨지 않는다. 일봄 노트는 DB 거래를 닫은 뒤에 읽는다. 연결 프로그램은 2.8.0 그대로 exe만 교체(이전 exe `backups/GailabSetup-before-2.13.2.exe`). 시험 서버로 새 메일 2건 → 숫자 2 확인. 알아 둘 것: 회사 서버의 메일 자동 가져오기는 계정이 설정돼 있지 않아 꺼져 있다(받은편지함 마지막 10-23) — 메일 알림은 연결 설정에서 메일 계정을 넣어야 뜬다. 임시 컨테이너 51개 확인, 교체 약 6초, 오류 0. 배포 전 백업 `backups/before-2.13.2-20261202-20261202-172611.sqlite3`. 되돌릴 때는 이미지 태그를 `2.13.1-20261202`로.
- `2.13.1-20261202`: **PC 화면 동그라미** — 연결 프로그램이 바탕 화면 오른쪽 아래에 보라 「봄」 동그라미를 띄운다(`connectors/windows/Bubble.cs`). 누르면 대화창을 동그라미 바로 위에 열고 다시 누르면 내린다, 끌어서 옮기면 자리 기억, 오른쪽 클릭·알림 영역 메뉴에서 숨기기. 연결 프로그램은 2.8.0 그대로(설치한 곳이 이 PC 하나뿐이라 버전을 올리지 않음)이고 exe만 바꿈(서버 mono 빌드에 `Bubble.cs` 추가, 이전 exe `backups/GailabSetup-before-2.13.1.exe`). 이 PC에서 서버 빌드 exe로 동그라미 누르기·열기 자리·내리기·끌기를 확인, Windows 시험 20개 두 번 통과. 임시 컨테이너 50개 항목 확인, 교체 약 6초, 교체 후 2분 응답 24회 정상·오류 0. 서버 코드·데이터베이스 변경 없음. 되돌릴 때는 이미지 태그를 `2.13.0-20261202`로.
- `2.13.0-20261202`: **일봄 정리 5단계 · 주간보고 → 일봄 프로젝트 기록 · 연결 프로그램 아이콘** — 메뉴를 프로젝트 / 팀과 AI / 주간보고 / 설정으로 다시 묶고(「공용」「관리자 허용」 대신, 메뉴는 숨기지 않음 — 사용자 결정), 위쪽 줄의 저장 위치 표시를 빼고 「처음 화면」→「프로젝트 목록」, 검색칸 → 「대표 에이전트에게 묻기」. 주간보고 보고·종합보고·프로젝트 정보를 일봄 프로젝트 「메일과 기록」에 종류 주간보고로 옮기고(`server/weekly_bridge.py`, 설계 `docs/integration/weekly-to-ilbom.md`, 열 `projects.ilbom_project`), 제출할 때마다 자동으로 남긴다. 운영에서 배포 직후 한 번 옮김: 주간보고 프로젝트 17개 → 일봄 프로젝트 19개(새로 15개, 「지능형 수도관제…」→「정수장」, 「자치경찰」→「자치경찰 수요기반 지역문제 해결사업」), 기록 118건. 연결 프로그램은 2.8.0 그대로(아직 설치한 직원이 없어 버전을 올리지 않음)이고 exe만 바꿈: 일봄 아이콘(exe·알림 영역·대화창, mono `-win32icon:ilbom.ico -resource:ilbom.ico,ilbom.ico`), 시작 메뉴 「일봄 대화」 바로 가기, 다시 설치 안내의 「새로 되는 것」을 2.8.0 내용으로. 임시 컨테이너에서 운영 백업 사본으로 50개 항목 확인(옮기기 포함), 교체 약 6초, 교체 후 2분 응답 24회 정상·오류 0. 배포 전 백업: `backups/before-2.13.0-20261202-20261202-164835.sqlite3`, 소스 `backups/source-before-2.13.0-20261202-20261202-164835.tar.gz`, 일봄 노트·설정 `backups/vault-before-2.13.0-20261202-20261202-164835.tar.gz`. 되돌릴 때는 이미지 태그를 `2.12.1-20261202`로, 옮긴 기록까지 되돌리려면 vault 백업을 `/app/data/automation`에 풀어 넣는다(새 열은 그대로 두어도 된다).
- `2.12.1-20261202` (2.12.0을 같은 날 고쳐 다시 배포): **PC 대화창 · 모델·노력 고르기 · 우리 역할(수주·발주)** — 설계 `docs/integration/chat-window.md`. **Windows 연결 프로그램 2.8.0**: 업무자동화 연결이 켜져 있으면 알림 영역에 일봄 아이콘, 아이콘이나 **Ctrl+Alt+B**(이미 쓰이면 Ctrl+Alt+J)로 대화 전용 창(Edge 앱 창)을 열고 닫는다. 연결 키로 1분짜리 한 번 쓰는 입장 주소를 받아 자동 로그인(`/api/connector/chat-login`, `/chat/open`, `server/chat_window.py`). Ctrl+Alt+Space는 Claude Desktop 빠른 입력이 이미 써서 2.12.0의 단축키가 듣지 않았다 → 2.12.1에서 바꿈. 대화창에 노력(기본~최대, Claude `--effort`·Codex `model_reasoning_effort`), 모델 목록 확대(Claude fable·opus·sonnet·haiku, Codex는 PC의 `~/.codex/models_cache.json`), PC가 꺼져 있을 때 모델이 회색으로 남던 문제 수정. 표준양식 화면 「우리가 수주처/발주처」 거르기, 프로젝트마다 우리 역할(상태 노트 `role`), `work_list_forms` role·project, `work_set_project_role`. 서버 exe는 `mono:6.12` csc로 `Setup.cs Worker.cs ChatWindow.cs`를 빌드(참조 dll은 2.9.0과 같음), 이 PC에서 Windows 시험 20개 통과·운영 서버로 단축키 열기/내리기/다시 열기와 자동 로그인 확인. 2.7.0을 쓰는 직원에게는 로그인할 때 다시 설치 팝업이 뜬다. 데이터베이스는 열 추가만(`automation_jobs.effort`, `automation_workers.models`). 임시 컨테이너에서 운영 백업 사본으로 46개 항목 확인, 교체 약 6초(두 번), 교체 후 2분 응답 24회 정상·오류 0. 배포 전 백업: `backups/before-2.12.0-20261202-20261202-155859.sqlite3`, 소스 `backups/source-before-2.12.0-20261202-20261202-155859.tar.gz`, 이전 연결 프로그램 `backups/GailabSetup-before-2.8.0.exe`. 되돌릴 때는 이미지 태그를 `2.11.0-20261202`로(추가된 열은 그대로 두어도 된다), 연결 프로그램은 백업 exe를 `connectors/windows/GailabSetup.exe`로 되돌리고 `server/setup_packages.py`의 `CONNECTOR_VERSION`을 2.7.0으로.
- `2.11.0-20261202`: **화면 문구 정리(일봄 정리 4단계)** — 화면·서버 메시지를 해요체로(엑셀·PDF·보고 가이드라인 같은 문서 본문, AI 지시문, 주석은 그대로), AI 답도 해요체로(`server/instructions.py`). 따옴표를 「」로 통일하고 그림 이모지를 뺌(⚠ ✔ ✖ ○ ✕ ☰는 유지). 팀원 AI 표시는 대표와 다르거나 그 PC에서 못 쓸 때만. 주간보고 편집·내 정보·에이전트 오피스·대화창의 겹치는 안내를 줄이고 start.bat·localhost·사내 IP 예시·GitHub 호출 수 같은 개발 흔적을 지움. 연결 프로그램은 2.7.0 그대로(다시 설치 불필요), 데이터베이스 변경 없음. 임시 컨테이너에서 운영 백업 사본으로 38개 항목 확인(이모지·합쇼체 남음 검사 포함), 교체 약 6초, 교체 후 2분 응답 24회 정상·오류 0, 이 PC의 연결 프로그램으로 운영 서버 도구 49개·guide 확인. 배포 전 백업: `backups/before-2.11.0-20261202-20261202-145201.sqlite3`, 소스 `backups/source-before-2.11.0-20261202-20261202-145201.tar.gz`. 되돌릴 때는 이미지 태그를 `2.10.0-20261202`로.
- `2.10.0-20261202`: **양식에 맞춰 쓰기** — 대화창(화면 대화·맡긴 일·Claude 연결 대화)에 `work_form_outline`(양식의 부호별 문단 모양·문단 번호·채울 칸), `work_form_write`(줄마다 같은 부호의 양식 문단을 복제해 들여쓰기·내어쓰기·라벨 글자 모양을 지키고 `02_작업본/<이름>.hwpx`로 저장, 칸 값은 kordoc `fill`, 저장 전 kordoc `validate`), `work_read_file`(초안 파일을 kordoc으로 읽기). 읽기만 하는 팀원에게는 쓰기 도구를 주지 않는다. 엔진 `server/form_writer.py`, 도구 `server/form_tools.py`, 설계 `docs/integration/form-writing.md`. 이미지에 `lxml` 추가(requirements). 연결 프로그램은 2.7.0 그대로(다시 설치 불필요), 데이터베이스 변경 없음. 임시 컨테이너에서 운영 백업 사본으로 34개 항목 확인(표준양식 03-1 구조 보기·쓰기·kordoc fill/validate·파일 읽기 포함), 교체 약 6초, 교체 후 2분 응답 24회 정상·오류 0, 이 PC의 연결 프로그램으로 운영 서버의 양식 도구 3개 목록·`work_form_outline` 호출 확인. 배포 전 백업: `backups/before-2.10.0-20261202-20261202-130422.sqlite3`, 소스 `backups/source-before-2.10.0-20261202-20261202-130422.tar.gz`. 되돌릴 때는 이미지 태그를 `2.9.0-20261202`로.
- `2.9.0-20261202`: **AI 지시문 한 벌·중복 도구 정리** — 공통 규칙을 화면 대화·맡긴 일·연결 대화 guide가 같이 쓴다(`server/instructions.py`). 원본 `assistant/chat.py` 지시문·skills·`PROMPT_FIXES`를 쓰지 않고, 화면 대화·맡긴 일 도구는 `work_*`·`report_*`·`team_*`만(원본 `list_tasks` 등 11개 제외, 실행 카드 `propose_action`은 서버가 직접 준비). 질문당 지시문+도구 정의 약 3할 감소(프로젝트 대화 38.3k→27.8k자). 같이 나감(다른 세션 작업 8718392·3853ad8): 대화창 대화 목록·AI·모델 고르기(`server/chat_sessions.py`, `automation_jobs.model`·`conversation` 열 추가), Claude·ChatGPT 같은 대화창 디자인과 답 아래 화면 열기 단추. **Windows 연결 프로그램 2.7.0**(모델을 PC의 AI에 넘김): 서버에서 `mono:6.12` csc로 빌드, 참조는 `/usr/lib/mono/4.8-api/`의 mscorlib·System·System.Core·System.Drawing·System.Windows.Forms·System.Web·System.Web.Extensions·System.Security·System.Management를 전체 경로로. 이 PC에서 Windows 시험 20개 통과(예전부터 실패하던 3개 포함). 2.6.0을 쓰는 직원에게는 로그인할 때 다시 설치 팝업이 뜬다. 데이터베이스는 열 추가만. 임시 컨테이너에서 운영 백업 사본으로 30개 항목 확인, 교체 약 6초, 교체 후 2분 응답 24회 정상·오류 0. 배포 전 백업: `backups/before-2.9.0-20261202-20261202-103028.sqlite3`, 소스 `backups/source-before-2.9.0-20261202-20261202-103028.tar.gz`, 이전 연결 프로그램 `backups/GailabSetup-before-2.7.0.exe`. 되돌릴 때는 이미지 태그를 `2.8.0-20261201`로(추가된 열은 그대로 두어도 된다), 연결 프로그램은 백업 exe를 `connectors/windows/GailabSetup.exe`로 되돌리고 `server/setup_packages.py`의 `CONNECTOR_VERSION`을 2.6.0으로.
- `2.8.0-20261201`: **처음 화면 대화** — 로그인 후 처음 화면(프로젝트 목록) 맨 위에 대표 에이전트 대화창을 붙임(`automation/chat.js` homeDock, 오른쪽 아래 대화창과 같은 대화). 프로젝트 없이 보낸 대화는 `automation_jobs.project=''`로 처리하고 `chat_scope.home_prompt` + `work_*`·`report_*`·`team_*` 도구만 준다(한 프로젝트에 묶인 기본 도구·실행 카드 없음). 이 대화의 작업 변경 `work_task_action`은 항상 미리보기 후 "실행해"로 진행(`always_confirm`), `team_delegate`는 project 인자 필수. 안전·버그: 화면 「맡기기」로 대표에게 준 일(백그라운드)에는 확인이 필요한 도구·실행 카드를 주지 않음, 대표 자기 재위임 차단, 작업 중인 일 중지, 화면을 열면 15분 넘은 일 정리, 실행 카드 결과 알림이 AI에 전달되지 않던 문제, 토스트가 처음 화면에 가려지던 문제, 에이전트 오피스 주기 확인이 입력을 지우던 문제, 결과 복사(http). 이름·용어: 일봄, 연결 프로그램/수동 연결, 내 정보 · AI 연결, 종합보고, 진행률·진행 중, 추천 팀원 이름 「○○ 담당」. 연결 프로그램은 2.6.0 그대로(다시 설치 불필요, exe 안의 옛 이름은 다음 빌드 때). 데이터베이스 변경 없음. 임시 컨테이너에서 운영 백업 사본으로 22개 항목 확인, 교체 약 6초, 교체 후 2분 응답 24회 정상·잠금 오류 0. 배포 전 백업: `backups/before-2.8.0-20261201-20261201-162859.sqlite3`, 소스 `backups/source-before-2.8.0-20261201-20261201-162859.tar.gz`. 되돌릴 때는 이미지 태그를 `2.7.0-20261201`로.
- `2.7.0-20261201`: 이름을 **일봄**으로(로그인·화면 제목·대화 도구 설명). 「내 에이전트」를 **에이전트 오피스**로 바꾸고 현황 바로 아래 메뉴로, 맨 위 입력칸에서 바로 맡기기·대화로 하기, 팀 만들기 한 창, 결과 복사·대화로 이어 가기·다시 맡기기. 화면 대화창(대표 에이전트)에 연결 대화와 같은 업무 도구(`work_*`)와 주간보고 도구(`report_*`)를 서버가 붙인다(`server/chat_scope.py`, 주간보고 도구 정의 `server/weekly_tools.json` — `.dockerignore`에 `!server/*.json` 추가). 연결 프로그램은 2.6.0 그대로(다시 설치 불필요). 데이터베이스 변경 없음. 임시 컨테이너에서 운영 백업 사본으로 19개 항목 확인(대화창이 달력·현황·주간보고 주차·주간보고 프로젝트·표준양식 도구 호출), 교체 약 6초, 교체 후 2분 응답 24회 정상·잠금 오류 0. 배포 전 백업: `backups/before-2.7.0-20261201-20261201-133817.sqlite3`, 소스 `backups/source-before-2.7.0-20261201-20261201-133817.tar.gz`. 되돌릴 때는 이미지 태그를 `2.6.0-20261130`으로.
- `2.6.0-20261130`: 업무자동화를 첫 화면으로(주간보고는 그 안의 하위 메뉴), **내 에이전트**(사람마다 대표 에이전트 + 분야별 팀, 에이전트마다 AI를 Claude·Codex·Gemini 중 선택, 맡긴 일은 직원 PC 연결 프로그램이 처리 — `docs/integration/agents.md`), 대화창 문서 받기·첨부·일정 달력(서명 링크 `/dl/`·`/up/`, MCP Apps 화면 `connectors/ui/` — `docs/integration/chat-documents-calendar.md`), WBS 작업 → GitHub 「이슈로」, 왼쪽 아래 이름 줄바꿈 수정. Windows 연결 프로그램 2.6.0(서버에서 `mono:6.12` csc로 빌드, 참조는 `/usr/lib/mono/4.8-api/*.dll`을 **전체 경로로** 지정 — `-lib:`만 주면 mono 런타임 라이브러리가 잡혀 Windows에서 `String.Split` MissingMethodException으로 죽는다): 대화창 화면·PC에 저장·AI별 실행, 요청을 UTF-8로 보냄(이전에는 CP949라 한글 요청이 깨질 수 있었음). 예전 연결 프로그램을 쓰는 직원에게는 로그인할 때 다시 설치 팝업이 뜬다(`X-Gailab-Connector`, `connections.client_version`). 데이터베이스는 표·열 추가만(agent_teams·agents·agent_tasks·app_secrets, connections.client_version, automation_jobs.agent_task_id·engine, automation_workers.engines). 임시 컨테이너에서 운영 백업 사본으로 22개 항목 확인, 교체 약 6초, 교체 후 2분 응답 24회 정상·잠금 오류 0. 배포 전 백업: `backups/before-2.6.0-20261130-164850.sqlite3`, 소스 `backups/source-before-2.6.0-20261130-164850.tar.gz`, 이전 연결 프로그램 `backups/GailabSetup-before-2.6.0.exe`. 되돌릴 때는 이미지 태그를 `2.5.0-20261130`으로(추가된 표·열은 그대로 두어도 된다), 연결 프로그램은 백업 exe를 `connectors/windows/GailabSetup.exe`로.
- `2.5.0-20261130`: 표준용역체계 양식 연동과 엑셀 디자인 통일. 왼쪽 메뉴 **표준양식**에서 86종을 단계별로 보고 한글·hwpx·엑셀·PDF를 받습니다(로그인 필요, `/api/forms`, `/forms/…`, 안내서 `/forms/`). 양식 파일은 저장소의 `표준용역체계_양식/`을 이미지에 넣습니다(약 19MB). 종합보고의 **표준양식** 버튼은 그 주 종합본을 채운 「05-1 주간보고」 hwpx를 만듭니다(`/api/summaries/{id}/standard`, 관리자, `server/standard_forms.py`, 생성기는 kordoc `scripts/표준용역/hwpx_gen.py` 사본 `server/standard/`). 엑셀 개별 보고·전체 현황·프로젝트 전체 보고·기타 업무·제출 현황과 종합보고 엑셀이 통합 현황과 같은 남색·초록·주황·파랑을 씁니다. 데이터베이스 변경 없음. 배포 전 백업: `backups/before-2.5.0-20261130-105823.sqlite3`, 소스 `backups/source-before-2.5.0-20261130-105823.tar.gz`. 되돌릴 때는 이미지 태그를 `2.4.1-20261119`로.
- `2.4.1-20261119`: 서버 전체 멈춤 수정. 2.4.0 교체 약 1분 뒤(11:32) 모든 요청이 멈춰 11:34에 2.3.2로 되돌렸습니다. 원인은 2.4.0이 아니라 업무자동화 연결 코드였습니다: PC 연결의 확인 요청(`/api/automation/worker/*`), `/automation/*`, 대화 스트림, Google 연결 요청이 처리 루프(async) 안에서 DB 잠금을 최대 15초씩 기다렸고, 그동안 DB를 쓰던 다른 요청도 루프가 풀려야 끝낼 수 있어 서로 막혔습니다. 내보내기처럼 DB를 0.2~0.9초 잡는 요청과 5초마다 오는 PC 연결 2대의 확인 요청이 겹치면 발생합니다. DB 작업을 모두 스레드로 옮겼습니다(`server/automation.py`, `automation_jobs.py`, `automation_oauth.py`). 회귀 테스트 `tests/test_event_loop.py`. 배포 전 백업은 2.4.0과 같고 교체 직전 백업을 하나 더 남겼습니다. 되돌릴 때는 이미지 태그를 `2.3.2-20261113`으로(이 경우 멈춤 결함도 돌아옵니다).
- `2.4.0-20261119`: 통합 현황 내보내기. 보고서 화면의 **통합 현황 PDF**(관리자)가 16:9 PDF로 통합 현황(구성원별) · 프로젝트별 제출·업무 현황 · 프로젝트별 참여 일정을 만듭니다. 엑셀 통합 보고·두 양식 함께에도 같은 내용의 시트 3개(통합 현황, 프로젝트별 현황, 참여 일정)가 맨 앞에 들어갑니다. 내용은 `server/status_report.py`, PDF는 `server/status_pdf.py`, 엑셀은 `server/excel_status.py`. 이미지에 `reportlab`(requirements)과 한글 글꼴 `fonts-nanum`(Dockerfile의 apt)이 추가되어 빌드 때 인터넷이 필요합니다. 다른 글꼴은 `WEEKNOTE_PDF_FONT`·`WEEKNOTE_PDF_FONT_BOLD`로 지정합니다. 데이터베이스 변경 없음. 배포 전 백업: `backups/before-status-pdf-20261119-112142.sqlite3`, 소스 `backups/source-before-status-pdf-20261119-112142.tar.gz`. 되돌릴 때는 이미지 태그를 `2.3.2-20261113`으로.
- `2.3.2-20261113`: Windows 연결 프로그램이 신형 스토어판 Claude Desktop의 설정 파일 `%LOCALAPPDATA%\Claude-Data\claude_<패키지 ID>\claude_desktop_config.json`에도 연결을 등록합니다. 이전 프로그램은 `%APPDATA%\Claude`와 `Packages\Claude_*\LocalCache\Roaming\Claude`에만 써서, 설치는 "등록 완료"인데 Claude Desktop의 설정 → 개발자 → 로컬 MCP 서버에는 아무것도 보이지 않았습니다(oh.hyjn PC에서 확인). `connectors/windows/Setup.cs`만 변경했고 서버 코드와 데이터베이스 변경은 없습니다. `GailabSetup.exe`는 서버에서 `mono:6.12` 이미지의 csc로 .NET Framework 4.8 참조 어셈블리(`/usr/lib/mono/4.8-api`)에 맞춰 빌드했습니다(Windows의 `scripts/build_windows.py`와 같은 소스·같은 tools.json). 개발 PC의 `Setup.cs`에도 같은 변경을 넣어야 다음 Windows 빌드에서 유지됩니다. 배포 전 백업: `backups/before-claude-data-path-20261113-175802.sqlite3`, 소스 `backups/source-before-claude-data-path-20261113-175802.tar.gz`. 되돌릴 때는 소스 백업의 `connectors/windows`를 풀고 이미지 태그를 `2.3.1-20261113`으로.
- `2.3.1-20261113`: 삭제한 계정 번호를 새 가입자에게 다시 주지 않음(작업 기록이 번호로 사람을 가리킴). 되돌릴 때는 이미지 태그를 `2.3.0-20261113`으로.
- `2.3.0-20261113`: 관리자 계정 삭제(직원 관리 → 계정 삭제, 아이디 입력 확인). 계정과 그 직원의 보고·수정 이력·연결·작성 요청·프로젝트 참여를 지우고 같은 아이디로 다시 가입할 수 있습니다. 확정된 종합보고 사본과 audit 기록은 남습니다. 같은 날 서버 작업으로 oh.hyjn 계정을 먼저 삭제했습니다(백업 `backups/before-delete-oh.hyjn-20261113-163029.sqlite3`). 데이터베이스 구조 변경 없음. 되돌릴 때는 이미지 태그를 `2.2.2-20261113`으로.
- `2.2.2-20261113`: 내 정보의 등록한 연결에 해제·만료된 연결을 표시하지 않음. 통합 연결 프로그램을 새로 받으면 Desktop·Code 둘 다 한 번도 쓰이지 않은 이전 다운로드를 해제하고, 설치를 마친 PC는 그 PC에서 쓰던 이전 연결 키를 `/api/connector/retire`로 해제합니다(본인 연결만). 데이터베이스 구조 변경 없음. 되돌릴 때는 이미지 태그를 `2.2.1-20261113`으로.
- `2.2.1-20261113`: Windows 연결 프로그램이 Claude가 켜져 있으면 멈추던 문제 수정. 실행 중인 Claude를 보여 주고 ‘Claude 종료 후 설정’으로 종료 → 등록 → Claude Desktop 다시 열기 → 연결 실행 확인까지 진행합니다. 지원용 `GailabSetup.exe --check-claude`(아무것도 바꾸지 않음). 데이터베이스 변경 없음. 되돌릴 때는 compose.yaml 이미지 태그를 `2.2.0-20261109`로 바꾸고 `docker compose up -d --wait`.

- 2026-11-09 (이미지 변경 없음): 부팅 후 자동 복구 추가. `scripts/start_after_boot.sh`를 올리고 `administrator` crontab에 `@reboot` 줄을 등록했습니다. 자세한 내용은 "서버 재부팅"을 봅니다.
- `2.2.0-20261109`: 대화로 쓰는 업무자동화(`work_*` 도구, 파일 여러 개 넣기). 데이터베이스 구조 변경은 없습니다. 배포 전 백업: `backups/before-work-tools-20261109-161934.sqlite3`, 소스 `backups/source-before-work-tools-20261109-161934.tar.gz`. 되돌릴 때는 `server/automation_tools.py`와 `connectors/plugin/skills/work`를 지우고 소스 백업을 푼 뒤(compose.yaml 이미지 태그가 `2.1.0-20261109`로 돌아옴) `docker compose up -d --wait`를 실행합니다. 직원은 내 정보에서 연결 프로그램을 한 번 다시 받아 실행해야 `work_` 도구가 보입니다. 이전 연결 프로그램도 주간보고 기능은 그대로 동작합니다.
- `2.1.0-20261109`: 보고서 프로젝트 표시 ON/OFF, Codex 연결, ChatGPT 등 다른 AI 결과 불러오기. 배포 전 백업: `backups/before-visibility-codex-20261109-135309.sqlite3`, 소스 `backups/source-before-visibility-codex-20261109-135309.tar.gz`. 되돌릴 때는 소스 백업을 풀고 compose.yaml 이미지 태그를 `2.0.0-20261023`으로 되돌린 뒤 `docker compose up -d --wait`를 실행합니다(추가된 `project_visibility` 표는 이전 버전에서 무시됨).

## 직원 접속 안내

직원은 서버 주소에 접속합니다. Claude 연결 설정의 서버 주소도 위 회사 서버 주소로 변경합니다. 기존 연결 키를 유지하려면 이전한 데이터베이스를 사용해야 합니다. 보고 계정과 서버 SSH 계정은 별개입니다.

이 배포는 사내 IP의 18765 포트만 게시하며 다른 서비스, 프록시, 방화벽 설정을 변경하지 않습니다. 로컬 PC에서 별도로 실행 중인 사이트는 이전 시점의 복사본이므로 배포 후 입력은 회사 서버 주소로 통일합니다.
