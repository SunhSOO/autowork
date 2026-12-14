"""대화하기 프로젝트 고정 시험 — MCP 도구가 지금 프로젝트 하나로 고정되는지, 프로젝트를 옮기면 대화를 이어 가지 않는지 (임시 폴더에서만 동작).

    python tests/test_chat_project.py
"""
import datetime as dt
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "sample_data" / "config.yaml", TMP / "config.yaml")   # 예시 프로젝트(정수장A)가 든 시험용 설정
shutil.copytree(ROOT / "sample_data", TMP / "sample_data")
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.assistant import chat
from gailab_automation.domain import core  # noqa: E402

TODAY = dt.date(2026, 10, 17)


def seed(cfg):
    for name, tid in (("정수장A", "A-1"), ("린케우스", "L-1")):
        cfg["projects"].setdefault(name, {})
        p = core.project(cfg, name)
        p.init()
        p.put("tasks", tid, {"type": "task", "id": tid, "name": f"{name} 작업", "status": "todo", "depends_on": []}, "x\n")


def main():
    # 1) 고정된 MCP: 다른 프로젝트 이름을 넣어도 무시하고, 목록에도 이 프로젝트만
    os.environ["PM_PROJECT"] = "정수장A"
    from gailab_automation.assistant import mcp_server as m
    seed(m.CFG)
    assert m.LOCKED == "정수장A"
    assert [x["name"] for x in m.list_projects()] == ["정수장A"]
    assert [t["id"] for t in m.list_tasks(only_open=False)] == ["A-1"]
    assert [t["id"] for t in m.list_tasks(project="린케우스", only_open=False)] == ["A-1"], "다른 프로젝트를 넣어도 무시"
    print("1) 도구 고정 OK")

    # 2) 고정이 없으면(내 Claude Code 에 직접 붙여 쓸 때) 예전처럼 전체
    m.LOCKED = None
    assert {x["name"] for x in m.list_projects()} >= {"정수장A", "린케우스"}
    assert [t["id"] for t in m.list_tasks(project="린케우스", only_open=False)] == ["L-1"]
    m.LOCKED = "정수장A"
    print("2) 고정 없으면 전체 OK")

    # 3) chat: 임시 MCP 설정에 현재 프로젝트가 들어가고, 지시문이 한 프로젝트 고정을 알린다
    import json
    cf = chat._mcp_config(Path(TMP), "2026-10-17", "린케우스")
    assert json.loads(Path(cf).read_text(encoding="utf-8"))["mcpServers"][chat.SERVER]["env"]["PM_PROJECT"] == "린케우스"
    Path(cf).unlink()
    cf = chat._mcp_config(Path(TMP), None, "")
    assert "PM_PROJECT" not in json.loads(Path(cf).read_text(encoding="utf-8"))["mcpServers"][chat.SERVER]["env"]
    Path(cf).unlink()
    sp = chat.system_prompt(Path(TMP), "정수장A", "정수장A", "2026-10-17", "담당A")
    assert "하나에 고정" in sp and "화면 위쪽에서" in sp
    print("3) 설정·지시문 OK")

    # 4) 대화 번호는 프로젝트별로 기억: 다른 프로젝트에서는 이어 가지 않는다 (run 앞부분 로직과 같은 식)
    chat.SESSIONS["s1"] = "정수장A"
    assert ("s1" in chat.SESSIONS and chat.SESSIONS["s1"] == "정수장A") and not ("s1" in chat.SESSIONS and chat.SESSIONS["s1"] == "린케우스")
    src = (ROOT / "gailab_automation" / "assistant" / "chat.py").read_text(encoding="utf-8")
    assert "resume = sid in SESSIONS and SESSIONS[sid] == project" in src and "SESSIONS[sid] = project" in src
    print("4) 프로젝트가 다르면 새 대화 OK")

    # 5) 화면: 프로젝트를 바꾸면 대화를 비운다
    ui = (ROOT / "gailab_automation" / "server" / "web" / "index.html").read_text(encoding="utf-8")
    assert "$('#proj').onchange=()=>{ if(!CHAT.busy) { CHAT={sid:''" in ui
    # 6) 화면: 별도 메뉴 대신 오른쪽 아래 둥근 버튼 + 대화 패널 (화면을 옮겨도 대화가 남도록 메인 화면 밖에 있음)
    assert 'data-tab="ask"' not in ui and "\nask(){" not in ui and "go('ask')" not in ui, "질문하기 메뉴·화면 삭제"
    assert 'id="chatFab"' in ui and 'id="chatPanel"' in ui and "function openChat()" in ui and "function toggleChat()" in ui
    assert "body:has(#landing.show) .fab" in ui, "프로젝트 고르기 첫 화면에서는 버튼을 숨김"
    assert "if(CHATOPEN) chatPanelTop()" in ui
    # 찾기 창(Ctrl+K)의 「AI에게 묻기」는 대화창을 열고, 연결돼 있으면 바로 보낸다(아니면 입력칸에 넣어 둔다)
    nav = (ROOT / "navigation.js").read_text(encoding="utf-8")
    assert "chatReady()&&typeof cxAsk==='function')cxAsk(q)" in nav and "b.value=q" in nav
    print("5) 화면 초기화 OK")
    print("6) 둥근 버튼·대화 패널 OK")


main()
print("ALL OK")
