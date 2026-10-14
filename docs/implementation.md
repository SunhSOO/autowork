# Weeknote Implementation Plan
> Execute inline using executing-plans. Requested location: C:/Users/sunhy/Desktop/주간업무보고 통합.
**Goal:** Ship a runnable internal weekly reporting application and Claude connectors.
**Architecture:** FastAPI serves a buildless Korean web UI and authenticated API. SQLite transactions preserve ownership, versions and summary snapshots. A dependency-free Node MCP bridge delegates to the same API; openpyxl is a runtime application dependency for XLSX downloads.
**Tech Stack:** Python 3.12+, FastAPI, SQLite, Argon2, openpyxl, HTML/CSS/JavaScript, Node 18+.
**Spec:** design.md
## Global constraints
- Dedicated employee signup; server-controlled employee role; localhost-only initial administrator setup.
- Project membership and ownership enforced for web and MCP. Five report sections, nested bullet structure.
- Reports unique by project/user/Monday. Optimistic versions, submit confirmation, preserved submissions.
- Frozen summary source snapshots and three-sheet Excel export with no formulas from input.
- Local/LAN deployment only; no publication, credentials or employee data in distribution.
## Review focus
- Cross-user, cross-project and forged-role writes: API rejection.
- Duplicate submits and simultaneous editors: idempotence/version conflict.
- Re-submission after summary creation: export remains tied to source snapshots.
- Revoked user, project membership or connector: existing credentials stop working.
- Long Korean text and formula-like input: safe literal XLSX output and readable wrapping.
## Task 1 Authentication and project administration
Files: server/app.py, server/db.py, server/security.py, tests/test_app.py.
Interfaces: create_app(db_path) -> FastAPI; cookie session and bearer connection authenticate same user.
- [x] Write integration tests for signup, localhost bootstrap, role escalation, project visibility and mutation restrictions.
- [x] Observe missing implementation failures.
- [x] Implement database, auth and admin/project endpoints.
- [x] Run pytest authentication tests.
## Task 2 Reports and compilations
Files: server/reports.py, server/excel.py, tests/test_app.py.
Interfaces: project/user/week reports with version; summaries contain source snapshots and editable sections.
- [x] Add tests for five sections, conflicting saves, submit/reopen, target membership, frozen exports and revocation.
- [x] Observe failures, implement and pass.
## Task 3 Web interface
Files: static/index.html, static/app.js, static/style.css.
Interfaces: same-origin /api JSON with CSRF header; no client-trusted ownership.
- [x] Implement signup/setup/login, sidebar, projects, admin project/member editor, guidelines, structured reports, compilation and personal connections.
- [x] Exercise real browser workflows and responsiveness.
## Task 4 Claude connectors and distribution
Files: connectors/bridge.mjs, connectors/manifest.json, connectors/plugin, scripts/package.py, start.ps1, README.md.
- [x] Test real JSON-RPC handshake, schemas and HTTP authorization through bridge.
- [x] Package mcpb and plugin with no personal credentials.
- [x] Verify XLSX, full suite, source review, startup, backup and restore instructions.

