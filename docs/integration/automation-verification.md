# 업무자동화 통합 배포 검증 — 2026-10-23

- 배포: gailab-weekly-report:2.0.0-20261023, 기존 18765 포트, compose web healthy.
- 기존 계정·데이터: users 10, projects 15, reports 33, summaries 1. 배포 전 SQLite 백업과 모든 행 내용 동일. integrity_check ok.
- 이전: 별도 프로젝트 정수장 / 자치경찰 수요기반 지역문제 해결사업. vault/files/mail_inbox 346개, 495,903,567 bytes. 원본과 서버 모두 SHA256 일치.
- 원본 폴더 유지. 비밀번호/API키/OAuth 토큰 미복사. 연결 설정은 관리자가 별도 등록.
- 기존 및 통합 전체 테스트 83개 통과. 이후 첨부 다운로드 보완 후 해당 통합/안전 테스트 9개 통과. 연결 프로그램 버전 갱신 후 Windows 테스트 7개 통과.
- 원본 독립 기능 테스트 32개 통과.
- Linux 읽기전용 컨테이너에서 로그인·프로젝트·작업·WBS 엑셀·HWPX 변환 확인. Node 22.23.2, Kordoc 4.16.0. 변환 결과 66,488 bytes.
- 운영 사이트 로그인·분리 프로젝트 목록·정수장 기록 37건·원본 문서 목록 확인. 이전 메일 첨부 131,119 bytes 인증 다운로드 성공. 프로젝트 밖 파일 요청 차단 확인.
- 읽기 전용 코드 검토의 첨부 경로, 화면 JavaScript 인수, 동기화 경로, AI 경로, 다이어그램 URL 문제 수정 및 관련 회귀 검증.
- 개인 Claude 실행은 가짜 CLI를 사용해 설치된 연결 프로그램과 서버 간 요청/응답·계정/프로젝트 분리를 검증. 실제 직원 Claude/Google/하이웍스 계정 로그인은 대신 수행하지 않음.
- 최신 통합 연결 프로그램을 직원 PC에서 다시 설치해야 웹 AI 질문 처리 가능. Windows Claude Code 로그인 및 PC 가동 필요.
- 바탕화면 HTML 사용설명서에 업무자동화 안내 추가.

## 복구 자료
서버 /home/administrator/gailab-weekly-report/backups/source-before-2.0.0.tar.gz 및 database-before-2.0.0.sqlite3. 이전 자료 automation-data-2.0.0.tar.gz와 파일별 migration-manifest.json 보관.
