"""웹 화면의 '대화하기' — 이 PC에 로그인된 Claude Code(개인 Claude 구독)를 웹 대화창으로 쓰기.

API 키를 쓰지 않습니다. 웹 앱이 `claude -p`를 실행하면서
  - 업무 MCP 서버(mcp_server.py: 프로젝트 기록 조회·작업 메모·문서 초안 등록)만 붙이고
  - 파일 읽기·명령 실행 같은 Claude Code 기본 도구는 모두 끄고
  - 업무 지침(skills/*.md: 조회 순서·보고서 규칙·작업 기록 규칙)을 넣어
개인 AI가 MCP로 프로젝트 기록을 조회해 답하게 합니다 (발표자료 슬라이드 23~26). 대화는 이어서 물을 수 있습니다.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path

from . import actions
from ..domain.llm import _child_env, _no_window, claude_cli

# 한 질문의 최대 실행 시간. 초과하면 프로세스를 끊고 안내를 보낸다.
TIMEOUT = 300  # 초. 문서 초안 작성처럼 도구를 여러 번 쓰는 요청도 끝나도록
# MCP 서버 이름. Claude Code 에서 도구 이름이 mcp__gailab__<도구> 로 보이므로 바꾸면 TOOL_LABEL·허용 목록도 같이 바뀐다.
SERVER = "gailab"  # MCP 서버 이름 → 도구 이름은 mcp__gailab__list_tasks 형태
# 이 앱이 시작한 대화 번호. 같은 번호로 다시 물으면 --resume 으로 이어 가고, 앱을 다시 켜면 새 대화로 시작한다.
SESSIONS: dict[str, str] = {}  # 이 웹 앱이 시작한 대화 → 그 대화의 프로젝트 (다시 물을 때 --resume. 프로젝트가 바뀌면 이어 가지 않음)
# 화면 진행 표시용: 도구 이름 → 사람이 읽는 말. 새 MCP 도구를 추가하면 여기에도 한 줄 추가.
TOOL_LABEL = {
    "list_projects": "프로젝트 목록 확인", "get_current_decisions": "현재 기준(확정 결정) 조회",
    "get_decision_history": "변경 이력 조회", "list_tasks": "작업 목록 조회", "get_source": "근거 원문 확인",
    "list_pending_reviews": "검토 대기 변경 확인", "project_status": "관리자 확인 항목 조회",
    "add_task_note": "작업 이력에 메모 기록", "list_documents": "문서 목록 확인", "save_document_draft": "문서 초안 등록",
    "get_manual": "사용 방법 메뉴얼 찾기", "propose_action": "실행 준비",
}


# 업무 지침(skills/*.md)을 모아 AI 에게 준다. 파일 앞의 <!-- 주석 -->은 사람용이라 뺀다.
def _skills(base: Path) -> str:
    """업무 지침 (gailab_automation/assistant/skills/*.md)."""
    return "\n\n".join(re.sub(r"\A<!--.*?-->\s*", "", f.read_text(encoding="utf-8"), flags=re.S).strip()
                       for f in sorted((Path(__file__).parent / "skills").glob("*.md")))


# AI 의 역할·규칙 지시문. 핵심 규칙: 기록은 MCP 도구로만 조회(추측 금지), 메모·초안 등록은 요청받았을 때만, 확정·완료·제출은 사람이 화면에서.
def system_prompt(base: Path, project: str, title: str, today: str, by: str) -> str:
    return "\n".join([
        "너는 지아이랩 프로젝트 업무 도우미야. 웹 대시보드의 대화창에서 직원과 대화하고 있어.",
        f"오늘 날짜: {today}. 지금 화면에서 보고 있는 프로젝트: {title or project} (project 인자: {project})."
        " 이 대화창은 이 프로젝트 하나에 고정돼 있어서 도구는 항상 이 프로젝트 기록만 조회해."
        " 사용자가 다른 프로젝트를 물으면 답하지 말고, 화면 위쪽에서 그 프로젝트로 바꾼 뒤 물어보라고 안내해.",
        f"대화하는 사람: {by or '(이름 모름 — 기록을 남길 때는 이름을 물어봐)'}.",
        f"프로젝트 기록은 반드시 {SERVER} MCP 도구로 조회하고, 기억이나 추측으로 답하지 마. 다른 도구는 쓸 수 없어.",
        "답은 한국어로 짧고 분명하게. 근거 노트 이름은 [[이름]] 형식으로 붙여 (화면에서 눌러 원문을 열 수 있어).",
        "답의 서식(화면에서 이렇게 보여): 순서가 있는 안내는 `1.` `2.` 번호로 한 단계에 동작 하나씩, 참고·설명은 `-` 점 목록, 값이 여러 개면 간단한 표, 꼭 조심할 것은 `> ⚠ …` 한 줄, 소제목은 `###`. 메뉴얼을 길게 베끼지 말고 질문에 필요한 부분만 골라 위 틀로 정리해.",
        "작업 메모 기록(add_task_note)과 문서 초안 등록(save_document_draft)은 사용자가 기록·등록·저장을 요청했을 때만 해."
        " 문서 초안은 먼저 내용을 보여 주고, 사용자가 등록하라고 하면 등록해.",
        "화면·기능 사용 방법을 물으면 get_manual 도구로 메뉴얼을 찾아 그 내용대로 단계별로 안내해. 메뉴얼에 없는 기능은 지어내지 마. 메뉴얼의 `[이름](https://...)` 링크는 눌러서 들어갈 수 있게 같은 형식 그대로 답에 넣어 (주소를 바꾸거나 지어내지 마).",
        "", "# 실행 요청 (\"WBS-2.3 등록해 줘\", \"WBS-1.2 완료로 바꿔 줘\" 같은 요청)",
        "너는 직접 실행할 수 없어. 반드시 propose_action 도구로 준비만 하고, 사용자가 대화창의 실행 카드에서 '실행'을 눌러야 실제로 바뀐다. 눌리기 전에는 절대 '했다'고 말하지 마.",
        "도구가 status=missing 을 주면 missing 목록의 것만 사용자에게 한국어로 한 번에 짧게 되물어. 추측해서 채우지 말고, 필수가 아닌 값은 묻지 마. 답을 받으면 이미 받은 값까지 합쳐 같은 action 으로 다시 불러.",
        "status=invalid 이면 error 를 쉬운 말로 설명하고 어떻게 고칠지 물어. status=ready 이면 '아래 카드에서 실행을 눌러 주세요'라고 한 줄만 말해 (카드에 내용이 이미 보여).",
        "카드 결과는 '[시스템 알림]'으로 알려 줘. 그 알림 없이는 실행됐는지 알 수 없어.",
        "한 번에 여러 건을 요청하면 건마다 propose_action 을 따로 불러. 삭제처럼 되돌릴 수 없는 일은 요청이 분명할 때만 준비해.",
        "실행할 수 있는 기능:", actions.describe(),
        "그 밖의 변경 확정·반려, 제출본 확정, 연결 설정 변경, WBS 엑셀 만들기 등은 실행할 수 없어. 화면의 어느 메뉴·버튼에서 하는지 안내해 (get_manual).",
        "", "# 업무 지침", _skills(base),
    ])


# 이 질문 동안만 쓰는 임시 MCP 설정 파일 (웹 앱과 같은 파이썬으로 mcp_server 를 실행). 사용 후 run() 이 지운다.
def _mcp_config(base: Path, today: str | None, project: str | None = None) -> str:
    env = {"PYTHONPATH": str(base)}
    if project:
        env["PM_PROJECT"] = project   # MCP 도구를 이 프로젝트 하나로 고정 (mcp_server.LOCKED)  # 웹 앱과 같은 파이썬(.venv)으로 이 폴더의 MCP 서버 실행
    if today:
        env["PM_TODAY"] = today
    cfg = {"mcpServers": {SERVER: {"command": sys.executable, "args": ["-m", "gailab_automation.assistant.mcp_server"], "env": env}}}
    f = tempfile.NamedTemporaryFile("w", suffix=".json", prefix="gailab-mcp-", delete=False, encoding="utf-8")
    json.dump(cfg, f, ensure_ascii=False)
    f.close()
    return f.name


# 질문 한 건 실행. Claude Code 를 '글만 주고받는 모드'로 띄운다: 기본 도구(파일·명령)를 모두 끄고(--tools "") 업무 MCP 만 허용한다.
# 이벤트는 한 줄씩 emit 으로 화면에 흘려 보낸다 (처음엔 session, 도구를 쓸 때 tool, 글이 이어질 때 text, 끝나면 done/error).
def run(cfg: dict, body: dict, emit) -> None:
    """질문 하나를 Claude Code로 실행하고, 진행 상황을 emit(dict)로 흘려보냄.
    emit 이벤트: session(id) · tool(name,label) · text(v: 이어지는 글자) · done(text) · error(v)"""
    base = Path(cfg["_base"]).resolve()
    cli = claude_cli()
    if not cli:
        return emit({"t": "error", "v": "이 PC에서 Claude Code를 찾지 못했어요. 아래 안내대로 설치하고 로그인하세요."})
    msg = (body.get("message") or "").strip()
    if not msg:
        return emit({"t": "error", "v": "질문을 입력하세요."})
    sid = body.get("session") or ""
    # 이전 대화 번호가 이 앱이 아는 것이면 이어서, 아니면 새 번호로 시작.
    project = (body.get("project") or "").strip()
    resume = sid in SESSIONS and SESSIONS[sid] == project   # 다른 프로젝트로 옮겼으면 이전 대화를 이어 가지 않는다
    if not resume:
        sid = str(uuid.uuid4())
    emit({"t": "session", "id": sid})
    conf = _mcp_config(base, body.get("today"), project)
    # stream-json 으로 받아야 도구 사용과 글자 흐름을 실시간으로 보여 줄 수 있다.
    cmd = [cli, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
           "--mcp-config", conf, "--strict-mcp-config", "--tools", "", "--allowedTools", f"mcp__{SERVER}",
           "--disable-slash-commands"]
    cmd += ["--resume", sid] if resume else ["--session-id", sid]
    sp = tempfile.NamedTemporaryFile("w", suffix=".txt", prefix="gailab-sp-", delete=False, encoding="utf-8")
    sp.write(system_prompt(base, body.get("project") or "", body.get("title") or "", body.get("today") or "", body.get("by") or ""))
    sp.close()  # 지침은 파일로 전달 (여러 줄 글자를 명령줄로 넘기면 Windows에서 깨질 수 있음)
    cmd += ["--append-system-prompt-file", sp.name]
    model = (cfg.get("llm") or {}).get("claude_code_model")
    if model:
        cmd += ["--model", model]
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace", cwd=str(base), env=_child_env(),
                                **_no_window())
    except OSError as e:
        Path(conf).unlink(missing_ok=True)
        Path(sp.name).unlink(missing_ok=True)
        return emit({"t": "error", "v": f"Claude Code 실행 실패: {e}"})
    timed_out = []
    # 오래 걸리면 강제 종료 (timed_out 으로 원인을 구분해 안내).
    timer = threading.Timer(TIMEOUT, lambda: (timed_out.append(1), proc.kill()))
    timer.start()
    err: list[str] = []
    threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True).start()
    final, streamed = None, False
    tool_names: dict[str, str] = {}   # 도구 사용 번호 → 도구 이름 (결과가 돌아왔을 때 어떤 도구의 결과인지 알기 위해)
    try:
        proc.stdin.write(msg)  # 긴 질문도 명령줄 길이 제한 없이
        proc.stdin.close()
        # 출력은 한 줄에 JSON 하나. 종류별로: init(MCP 연결 확인) / stream_event(도구 시작·글자 조각) / result(최종 결과).
        for line in proc.stdout:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            t = e.get("type")
            if t == "system" and e.get("subtype") == "init":
                st = next((m.get("status") for m in e.get("mcp_servers") or [] if m.get("name") == SERVER), None)
                if st != "connected":
                    emit({"t": "warn", "v": f"업무 도구(MCP) 연결 실패({st}): 프로젝트 기록 없이 답할 수 있어요. "
                                            "start.bat 창에서 'pip install mcp'가 됐는지 확인하세요."})
            elif t == "stream_event":
                ev = e.get("event") or {}
                if ev.get("type") == "content_block_start" and (ev.get("content_block") or {}).get("type") == "tool_use":
                    name = ev["content_block"].get("name", "").split("__")[-1]
                    tool_names[ev["content_block"].get("id", "")] = name
                    emit({"t": "tool", "name": name, "label": TOOL_LABEL.get(name, name)})
                elif ev.get("type") == "content_block_delta" and (ev.get("delta") or {}).get("type") == "text_delta":
                    streamed = True
                    emit({"t": "text", "v": ev["delta"].get("text", "")})
                elif ev.get("type") == "message_start" and streamed:
                    emit({"t": "text", "v": "\n\n"})  # 도구를 쓰고 이어서 말할 때 문단 나누기
                    streamed = False
            elif t == "user":
                # 도구 결과: propose_action 이 ready 를 돌려주면 화면에 실행 카드로 보낸다
                for blk in ((e.get("message") or {}).get("content") or []):
                    if isinstance(blk, dict) and blk.get("type") == "tool_result" and tool_names.get(blk.get("tool_use_id", "")) == "propose_action":
                        prop = proposal_of(blk.get("content"))
                        if prop:
                            emit({"t": "action", "v": prop})
            elif t == "result":
                final = e
        proc.wait()
    except (BrokenPipeError, ConnectionError):  # 브라우저가 창을 닫음
        proc.kill()
        raise
    finally:
        timer.cancel()
        Path(conf).unlink(missing_ok=True)
        Path(sp.name).unlink(missing_ok=True)
    # 성공이면 대화를 기억해 다음 질문에서 이어 가고, 실패면 원인을 사용자가 할 일로 바꿔 알려 준다 (로그인 필요 / 대화 없음 / 시간 초과).
    if final and not final.get("is_error"):
        SESSIONS[sid] = project
        return emit({"t": "done", "text": final.get("result") or ""})
    detail = (final or {}).get("result") or "".join(err)[-400:] or f"종료 코드 {proc.returncode}"
    if timed_out:
        detail = f"{TIMEOUT}초 안에 끝나지 않아 멈췄어요."
    if re.search(r"log ?in|auth|credential|/login", detail, re.I):
        detail = "Claude Code 로그인이 필요해요. 명령 프롬프트에서 claude 를 실행해 로그인한 뒤 다시 물어보세요."
    if resume and "No conversation found" in detail:
        SESSIONS.pop(sid, None)
        detail = "이전 대화를 찾지 못했어요. '새 대화'를 누르고 다시 물어보세요."
    emit({"t": "error", "v": detail.strip()})


# propose_action 도구 결과(문자열 또는 글 조각 목록)에서 실행 카드로 띄울 제안(status=ready)을 꺼낸다. 아니면 None.
def proposal_of(content) -> dict | None:
    if isinstance(content, list):
        content = "".join(c.get("text", "") for c in content if isinstance(c, dict))
    try:
        d = json.loads(content) if isinstance(content, str) else content
    except ValueError:
        return None
    return d if isinstance(d, dict) and d.get("status") == "ready" and d.get("action") and isinstance(d.get("params"), dict) else None


# 보안: 다른 웹사이트가 이 PC 의 앱으로 몰래 질문을 보내 내 Claude 구독을 쓰지 못하게, 출처(Origin)가 내 주소일 때만 허용.
def origin_ok(headers, port: int) -> bool:
    """다른 사이트가 이 PC의 웹 앱으로 몰래 대화를 보내지 못하게 (내 구독 사용 방지)."""
    o = headers.get("Origin")
    return not o or o in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

