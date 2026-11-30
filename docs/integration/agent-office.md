# 에이전트 오피스 연동

[Agent Office](https://github.com/AgentSystemLabs/agent-office)(MIT)는 코딩 에이전트(Claude Code 등)가 책상에 앉아
GitHub 이슈를 받아 작업하고 PR을 올리는 3D 사무실이다. 저장소 하나가 한 층이다.
우리 시스템과는 **GitHub 저장소를 사이에 두고** 이어진다.

```
업무자동화 WBS 작업 ──「이슈로」──▶ GitHub 이슈 ──▶ 에이전트 오피스 이슈 게시판 ──▶ 에이전트 작업 ──▶ PR
        ▲                                                                                   │
        └──────── 「개발 구조」 미병합 PR 표시 · 병합되면 GitHub 후보 ◀──────────────────────┘
```

## 우리 쪽 (이 저장소)

| 항목 | 위치 |
| --- | --- |
| 메뉴 「에이전트 오피스」 (새 탭) | `automation/integration.js`, 주소는 `GET /automation/api/agent-office` |
| 작업마다 「이슈로」 단추 → GitHub 이슈 생성 | `POST /automation/api/agent-office/issue` → `server/agent_office.py` |
| 이슈를 작업 노트 `github`(번호·주소)에 기록 → GitHub 후보에 다시 안 나옴, 단추가 「GitHub ↗」로 바뀜 | `server/agent_office.py`, `webapp.state`의 `github_url` |
| 시험 | `tests/test_agent_office.py` (GitHub 호출은 가짜) |

설정
- `WEEKNOTE_AGENT_OFFICE_URL`: 오피스 주소(예: `http://192.168.0.115:4600`). 비우면 메뉴가 숨는다. `http://`·`https://`만 받는다.
- 자동 로그인: `WEEKNOTE_AGENT_OFFICE_PASSWORD`(오피스 공용 비밀번호, 서버 `.env`에만)를 넣으면 메뉴가 `/api/agent-office/enter`를 거친다.
  서버가 직원 이름으로 오피스 계정을 처음 한 번 만들고(초대 → 가입, 우리 관리자는 오피스 관리자), 그다음부터 그 계정으로 대신 로그인해 쿠키를 넣어 준다.
  계정 비밀번호는 서버 비밀 키와 직원 번호로 만들어 저장하지 않는다(`server/office_signin.py`). 쿠키는 포트를 가리지 않으므로 오피스는 업무자동화와 **같은 주소, 다른 포트**에 있어야 한다.
  주소가 다르거나 비밀번호가 없으면 오피스 로그인 화면으로 보낸다. 서버에서 오피스로 가는 주소가 다르면 `WEEKNOTE_AGENT_OFFICE_INTERNAL_URL`.
  오피스 v0.1.211의 로그인·초대 방식(`/api/login`, `/api/join`, `/ws` accounts.invite)에 맞춘 것이라 오피스 버전을 올리면 다시 확인한다.
- 프로젝트 저장소: 업무자동화 **연결 설정 → GitHub**에서 프로젝트마다 연결(예: `SunhSOO/autowork`).
- GitHub 토큰: 같은 화면의 토큰에 **해당 저장소 Issues 쓰기** 권한이 있어야 한다(fine-grained token 권장).

## 오피스 쪽 (별도 프로그램)

- 버전 고정: 릴리스 `v0.1.211`(`agent-office.tgz`). 실행에 필요한 패키지 5개(설치 스크립트 없음, node-pty는 미리 빌드된 바이너리).
- 설치·실행 (시험한 방법)
  ```
  npm install --omit=dev --ignore-scripts agent-office.tgz
  AGENT_OFFICE_HOME=<데이터 폴더> node node_modules/agent-office/bin/agent-office.js setup --projects <클론 폴더> --project SunhSOO/autowork
  AGENT_OFFICE_HOME=<데이터 폴더> node node_modules/agent-office/bin/agent-office.js --port 4600 --no-open
  ```
- 계정: 직원마다 **🔑 Accounts**(또는 `agent-office accounts invite <이름>`)로 초대 링크를 만들고, 각자 자기 Claude·GitHub로 로그인한다.
  공용 비밀번호는 관리자만 안다.
- 보안: 로그인한 사람은 오피스 실행 계정으로 쉘 명령을 실행할 수 있다. **주간보고 컨테이너·DB 볼륨과 분리된 컨테이너(또는 PC)** 에서 돌리고,
  서버 GitHub 토큰은 회사 저장소만 접근하는 제한 토큰으로 준다.
- 음성·화면 공유는 HTTPS가 있어야 한다(도메인 연결 후 Caddy/nginx `--trust-proxy`).
- 하위 경로(`/office/`)는 지원하지 않아 별도 포트로 연다.
- **업무자동화 안에 띄우기 (`deploy/agent-office/gateway.mjs`)**: 오피스는 다른 페이지 안에 뜨지 못하게(X-Frame-Options: DENY) 되어 있다.
  오피스는 내부 포트(4601, `--trust-proxy`)로 띄우고 앞단을 공개 포트(4600)에 둔다. 앞단은
  `GAILAB_FRAME_ANCESTORS`(업무자동화 주소)에서만 화면 안에 띄울 수 있게 하고, 오피스 CSS의 색·글꼴·굵은 테두리를 업무자동화 디자인으로 바꾸고
  `office.css`를 덧붙인다. 웹소켓과 Host 머리글은 그대로 넘긴다. 오피스 코드는 고치지 않는다.
  ```
  agent-office --port 4601 --trust-proxy --no-open
  GAILAB_GATEWAY_HOST=0.0.0.0 GAILAB_GATEWAY_PORT=4600 GAILAB_OFFICE_PORT=4601 GAILAB_FRAME_ANCESTORS="http://192.168.0.115:18765" GAILAB_SIGNIN_URL="http://192.168.0.115:18765/api/agent-office/enter" node gateway.mjs
  ```
  `GAILAB_SIGNIN_URL`이 있으면 오피스 주소로 바로 들어와도 오피스 로그인 화면(/login) 대신 업무자동화 자동 로그인으로 보낸다(회사 사이트에 로그인하지 않았으면 회사 로그인 화면).
  자동 로그인이 실패해 1분 안에 다시 /login 으로 오면 오피스 로그인 화면을 그대로 보여 준다(`/login?manual=1`도 같다).
  업무자동화 화면은 `frame-src`에 오피스 주소를 더해 「에이전트 오피스」 메뉴에서 오피스를 화면 안(주간보고와 같은 자리)에 연다. 「새 창으로」 단추도 있다.

## 회사 서버 반영 전 정할 것
1. 오피스 컨테이너 이미지(Node 22 + git + gh + Claude Code)와 볼륨 위치
2. 오피스용 GitHub 토큰 범위, 직원 초대
3. 동시에 일하는 에이전트 수 제한(비용)
