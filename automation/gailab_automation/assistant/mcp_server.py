"""업무 MCP 서버 (조회 + 결과 기록: 작업 메모, 문서 초안).

웹 화면 '질문하기' 대화창이 내 Claude Code를 실행할 때 이 서버를 붙여 씁니다 (chat.py). 따로 등록할 필요 없음.
"""
from __future__ import annotations

import datetime as dt
import os

# MCP 라이브러리 버전 차이 흡수 (1.x 는 FastMCP, 2.x 는 MCPServer — 사용법은 같다).
try:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP
except ImportError:  # mcp 2.x: FastMCP → MCPServer 로 이름이 바뀜 (사용법은 같음)
    from mcp.server.mcpserver import MCPServer as FastMCP

from ..domain import core
from ..domain.vault import link, unlink

# 내 Claude Code 가 쓰는 업무 도구 모음. 아래 @mcp.tool() 함수의 이름·인자·설명(독스트링)이 그대로 AI 에게 보이므로,
# 도구를 바꾸면 설명도 AI 가 이해하기 쉽게 같이 고친다. chat.py 가 이 서버를 붙여 질문하기 대화창을 연다.
mcp = FastMCP("gailab-work-automation")
# 서버가 시작될 때 한 번 읽은 설정 (조회 전용 여부 등은 서버를 다시 시작해야 바뀐다).
CFG = core.load_config()
# 웹 대화창이 띄울 때는 지금 보고 있는 프로젝트 하나로 고정한다 (chat.py 가 PM_PROJECT 로 알려 줌). 고정되면 도구에 다른 프로젝트 이름을 넣어도
# 무시하고, 목록에도 이 프로젝트만 보여서 프로젝트 기록이 섞이지 않는다. 설정이 없으면(내 Claude Code 에 직접 붙여 쓸 때) 예전처럼 전체.
LOCKED = os.getenv("PM_PROJECT") or None


# 시연 날짜를 고정하고 싶을 때 PM_TODAY 환경변수를 쓴다.
def _today() -> dt.date:
    v = os.getenv("PM_TODAY")
    return dt.date.fromisoformat(v) if v else dt.date.today()


# 프로젝트 열기. 없는 프로젝트여도 서버가 죽지 않게 SystemExit 을 일반 오류로 바꿔 AI 에게 메시지로 돌려준다.
def _p(project: str | None):
    try:
        return core.project(CFG, LOCKED or project)
    except SystemExit as e:  # 서버가 죽지 않도록 일반 오류로 변환
        raise ValueError(str(e)) from None


# --- 조회 도구 (볼트를 바꾸지 않음) --- project 인자를 생략하면 첫 프로젝트.
# '실행해 줘' 요청: 직접 실행하지 않고 점검·미리보기만 한다. 실행은 사용자가 대화창의 실행 카드를 눌러야 한다 (actions.py).
@mcp.tool()
def propose_action(action: str, params: dict | None = None, project: str | None = None) -> dict:
    """작업 등록·수정·삭제 같은 실행 요청을 준비한다. 바로 실행되지 않고, 결과의 status 가 ready 면 대화창에 실행 카드가 떠서 사용자가 누르면 실행된다.
    status=missing 이면 missing 의 항목을 사용자에게 되묻고, 받은 값을 params 에 합쳐 다시 부른다. status=invalid 면 error 를 쉽게 설명한다.
    action 과 params 이름은 시스템 지시문의 '실행할 수 있는 기능' 목록을 따른다. 예: propose_action("add_task", {"id": "WBS-2.3", "name": "인터페이스 설계"})"""
    from . import actions
    return actions.prepare(CFG, _p(project), action, params)


# 사용 방법 질문("이거 어떻게 해?")의 근거. 프로젝트와 상관없이 메뉴얼.md 에서 찾는다.
@mcp.tool()
def get_manual(question: str | None = None) -> dict:
    """이 프로그램의 사용 방법 메뉴얼. '자료 넣기는 어떻게 해?', '엑셀 어떻게 만들어?'처럼 화면·기능 사용법을 물을 때 사용.
    question 에 사용자의 질문을 그대로 넣으면 가장 맞는 항목(sections)과 전체 목차(toc)를 돌려줌."""
    from . import manual
    return manual.lookup(CFG.get("_base"), question)


@mcp.tool()
def list_projects() -> list[dict]:
    """진행 중인 프로젝트 목록 다른 도구의 project 인자에 이름 일부를 넣으면 됨."""
    if LOCKED:
        return [{"name": LOCKED, "status": None}]
    return core.list_projects(CFG)


# '지금 기준'을 묻는 질문의 근거. 이전 값·이유·원문 노트 링크까지 줘서 AI 가 출처를 붙여 답하게 한다.
@mcp.tool()
def get_current_decisions(project: str | None = None, topic: str | None = None) -> list[dict]:
    """현재 유효한(확정된) 결정. 납기·범위 등 '지금 기준'을 물을 때 사용. 이전 값과 변경 이유, 원문 근거 포함."""
    out = []
    for t, m in _p(project).decisions().items():
        if topic and topic not in t and topic not in m.get("title", ""):
            continue
        out.append({"topic": t, "title": m["title"], "value": str(m["value"]), "previous": m.get("previous"),
                    "reason": m.get("reason"), "confirmed_at": str(m.get("confirmed_at")),
                    "confirmed_by": m.get("confirmed_by"), "sources": m.get("sources", []), "note": link(t)})
    return out


@mcp.tool()
def get_decision_history(topic: str, project: str | None = None) -> str:
    """결정 하나의 전체 변경 이력(노트 본문)."""
    got = _p(project).get("decisions", topic)
    return got[1] if got else f"없음: {topic}"


@mcp.tool()
def list_tasks(project: str | None = None, owner: str | None = None, only_open: bool = True) -> list[dict]:
    """WBS 작업 목록. owner로 '내 작업'만 볼 수 있음."""
    out = []
    for t, m in sorted(_p(project).tasks().items()):
        if owner and owner not in (m.get("owner") or ""):
            continue
        if only_open and m["status"] == "done":
            continue
        out.append({"id": t, "name": m["name"], "owner": m.get("owner"), "due": str(m.get("due")),
                    "status": m.get("status_raw") or m["status"], "priority": m.get("priority"), "clause": m.get("clause"),
                    "decision_ref": unlink(m["decision_ref"]) if m.get("decision_ref") else None})
    return out


@mcp.tool()
def get_source(name: str, project: str | None = None) -> str:
    """원문(메일·회의록 등) 노트 내용. 결정의 sources에 있는 [[이름]]으로 조회."""
    got = _p(project).get("sources", unlink(name))
    return got[1] if got else f"없음: {name}"


# 검토 대기 후보는 확정이 아니므로 별도 도구로 분리 (AI 가 확정 기준과 섞어 답하지 않도록).
@mcp.tool()
def list_pending_reviews(project: str | None = None) -> list[dict]:
    """아직 확정되지 않은 변경 후보 (확정 기준으로 쓰면 안 됨)."""
    return [{"id": c, "title": m["title"], "old": m["old"], "new": m["new"], "hint": m["status_hint"],
             "sources": m["sources"]} for c, m, _ in _p(project).pending()]


# 관리자 확인 항목 요약 (core.status 와 같은 계산).
@mcp.tool()
def project_status(project: str | None = None) -> dict:
    """관리자용 확인 항목: 기한 초과, 검토 대기, WBS·문서 미반영, 2주 내 마감."""
    s = core.status(_p(project), _today())
    return {"overdue": [t for t, _ in s["overdue"]], "pending": [c for c, _, _ in s["pending"]],
            "wbs_mismatch": s["mismatch"], "stale_docs": s["stale_docs"],
            "due_soon": [f"{t} ~{m['due']}" for t, m in s["soon"]]}


# --- 기록 도구 (조회 전용이면 막힘) --- AI 는 메모만 남긴다. 상태·기한 변경이나 결정 확정은 사람이 화면에서 한다.
@mcp.tool()
def add_task_note(task_id: str, note: str, by: str, project: str | None = None) -> str:
    """작업 결과·진행 메모를 작업 노트 이력에 기록 (상태·기한은 바꾸지 않음. 완료 처리는 담당자가 CLI로)."""
    if core.vault_readonly(CFG):
        return core.READONLY_MSG
    p = _p(project)
    got = p.get("tasks", task_id)
    if not got:
        return f"없음: {task_id}"
    m, body = got
    p.put("tasks", task_id, m, body + f"- {_today()} 메모 by {by} (AI 기록): {note}\n")
    return f"기록 완료: {link(task_id)}"


@mcp.tool()
def list_documents(project: str | None = None) -> list[dict]:
    """프로젝트 문서(초안·제출본) 목록. 상태: draft=초안, submitted=제출, superseded=대체됨."""
    out = []
    for n, m, _ in _p(project).notes("documents"):
        out.append({"name": n, "kind": m.get("kind"), "status": m.get("status"), "created": str(m.get("created")),
                    "by": m.get("created_by"), "submitted_at": str(m.get("submitted_at") or "") or None})
    return out


# AI 가 쓴 초안은 항상 status=draft, origin=ai 로 등록 → 사람이 검토·한글 변환·제출.
# 본문의 [[결정이름]] 링크를 찾아 그 시점의 결정 값을 based_on 에 기록하므로, 결정이 바뀌면 '문서 미반영'으로 잡힌다.
# 파일 이름이 겹치면 -2, -3 을 붙인다.
@mcp.tool()
def save_document_draft(title: str, content: str, by: str, kind: str = "작업결과", project: str | None = None) -> str:
    """개인 AI가 작성한 문서 초안(Markdown)을 프로젝트 문서 목록에 '초안'으로 등록.
    담당자가 화면(문서 작성)에서 검토하고 한글 양식으로 변환·제출함. 확정된 결정만 근거로 쓰고, 근거 노트를 [[이름]]으로 남길 것."""
    if core.vault_readonly(CFG):
        return core.READONLY_MSG
    import re as _re

    from ..domain.vault import slug

    p, today = _p(project), _today()
    base = slug(f"{kind}-{title}")[:80] or slug(f"{kind}-{today}")
    name, i = base, 2
    while p.path("documents", name).exists():
        name, i = f"{base}-{i}", i + 1
    body = content if content.lstrip().startswith("#") else f"# {title}\n\n{content}"
    refs = sorted(set(_re.findall(r"\[\[([^\]|#]+)", body)))
    dec = p.decisions()
    meta = {"type": "document", "kind": kind, "status": "draft", "origin": "ai", "created": today.isoformat(),
            "created_by": by, "based_on": {t: str(dec[t]["value"]) for t in refs if t in dec}}
    p.put("documents", name, meta, body)
    p.log(f"개인 AI 문서 초안 등록 {link(name)} by {by}", today)
    return f"등록 완료: {link(name)} (문서 작성 화면에서 검토·한글 변환·제출)"


if __name__ == "__main__":
    mcp.run()
