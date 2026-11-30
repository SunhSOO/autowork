"""AI 질문하기 '실행' 기능 시험 — 빠진 정보 되묻기(missing), 잘못된 값(invalid), 실행 카드(ready), 사람이 누른 뒤의 실행, 조회 전용 차단 (임시 폴더에서만 동작).

    python tests/test_chat_actions.py
"""
import datetime as dt
import json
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

from gailab_automation.assistant import actions, chat
from gailab_automation.domain import core
from gailab_automation.server import webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402

TODAY = dt.date(2026, 10, 17)


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    p = load_sample(webapp)
    cfg = webapp.CFG
    prep = lambda a, **kw: actions.prepare(cfg, p, a, kw)   # noqa: E731

    # 1) "WBS2.3 등록해 줘" → 번호는 정리하고, 빠진 작업 이름을 되묻는다 (아무것도 만들지 않음)
    r = prep("add_task", id="WBS2.3")
    assert r["status"] == "missing" and [m["name"] for m in r["missing"]] == ["name"] and r["params"]["id"] == "WBS-2.3", r
    assert "WBS-2.3" not in p.tasks()
    # 이름을 받아 다시 부르면 실행 카드(ready)
    r = prep("add_task", id="WBS2.3", name="인터페이스 설계", owner="담당A", due="2026-10-30")
    assert r["status"] == "ready" and "WBS-2.3" in r["preview"] and r["params"]["due"] == "2026-10-30" and not r["destructive"], r
    assert "WBS-2.3" not in p.tasks(), "ready 만으로는 바뀌지 않는다 (사람이 실행을 눌러야 함)"
    print("1) 빠진 정보 되묻기 → 실행 카드 OK")

    # 2) 잘못된 값은 이유와 함께 invalid
    for a, kw, word in (("add_task", {"name": "x", "due": "10월 말"}, "날짜"), ("add_task", {"name": "x", "start": "2026-11-05", "due": "2026-11-01"}, "늦어요"),
                        ("add_task", {"name": "x", "id": "WBS-1.1"}, "이미 있어요"), ("add_task", {"name": "x", "parent": "WBS-404"}, "찾지 못"),
                        ("set_status", {"id": "WBS-404", "status": "done"}, "찾지 못"), ("set_status", {"id": "WBS-1.1", "status": "거의"}, "상태"),
                        ("set_progress", {"id": "WBS-1.1", "percent": "150"}, "0~100"), ("fly", {}, "실행할 수 없는")):
        r = prep(a, **kw)
        assert r["status"] == "invalid" and word in r["error"], (a, kw, r)
    print("2) 잘못된 값 안내 OK")

    # 3) 실행: 카드에서 사람이 누른 뒤에만 core 함수가 돈다. 이력·변경 기록도 남는다
    r_params = prep("add_task", id="WBS2.3", name="인터페이스 설계", owner="담당A", due="2026-10-30")["params"]
    msg = actions.execute(cfg, p, "add_task", r_params, "담당B", TODAY)
    assert "WBS-2.3" in msg and p.tasks()["WBS-2.3"]["name"] == "인터페이스 설계" and str(p.tasks()["WBS-2.3"]["due"]) == "2026-10-30"
    assert "담당B" in (p.root / "log.md").read_text(encoding="utf-8").splitlines()[-1]
    # 같은 번호를 또 실행하면(이미 있음) 막힌다
    try:
        actions.execute(cfg, p, "add_task", r_params, "담당B", TODAY)
        raise AssertionError("막혀야 함")
    except SystemExit as e:
        assert "이미 있어요" in str(e)
    # 이름 없는 요청·이름(by) 없는 실행은 실행되지 않는다
    for bad in (lambda: actions.execute(cfg, p, "add_task", {"id": "WBS-9"}, "담당B", TODAY), lambda: actions.execute(cfg, p, "set_status", {"id": "WBS-1.1", "status": "done"}, "", TODAY)):
        try:
            bad()
            raise AssertionError("막혀야 함")
        except SystemExit:
            pass
    print("3) 실행(사람이 누른 뒤) OK")

    # 4) 수정 기능: 상태·담당·기간·진행율·상위. 말하지 않은 값은 그대로 둔다
    actions.execute(cfg, p, "set_status", prep("set_status", id="wbs 2.3", status="진행 중")["params"], "담당B", TODAY)
    assert p.tasks()["WBS-2.3"]["status"] == "in_progress"
    actions.execute(cfg, p, "set_owner", prep("set_owner", id="2.3", owner="담당C")["params"], "담당B", TODAY)
    assert p.tasks()["WBS-2.3"]["owner"] == "담당C"
    r = prep("set_dates", id="WBS-2.3")
    assert r["status"] == "missing" and "start" in r["missing"][0]["name"], r
    actions.execute(cfg, p, "set_dates", prep("set_dates", id="WBS-2.3", start="2026-10-20")["params"], "담당B", TODAY)
    assert str(p.tasks()["WBS-2.3"]["start"]) == "2026-10-20" and str(p.tasks()["WBS-2.3"]["due"]) == "2026-10-30", "기한은 그대로"
    actions.execute(cfg, p, "set_progress", prep("set_progress", id="WBS-2.3", percent="70%")["params"], "담당B", TODAY)
    assert round(core.task_progress(p.tasks()["WBS-2.3"]) * 100) == 70
    # 하위가 있는 작업은 진행율을 직접 못 바꾼다 (하위의 평균으로 계산됨)
    core.add_task(cfg, p, "하위", "담당B", TODAY, task_id="WBS-2.3.1", force=True)
    r = prep("set_progress", id="WBS-2.3", percent=10)
    assert r["status"] == "invalid" and "하위 작업" in r["error"], r
    actions.execute(cfg, p, "set_parent", prep("set_parent", id="WBS-2.3.1", parent="WBS-2.3")["params"], "담당B", TODAY)
    assert prep("set_parent", id="WBS-2.3", parent="WBS-2.3.1")["status"] == "invalid", "고리는 미리 막는다"
    print("4) 수정 기능 OK")

    # 5) 삭제: 하위가 있으면 함께 지울지 되묻고, 되돌릴 수 없음을 알리며, 대답대로 실행한다
    r = prep("delete_task", id="WBS-2.3")
    assert r["status"] == "missing" and r["missing"][0]["name"] == "with_children", r
    r = prep("delete_task", id="WBS-2.3", with_children="true")
    assert r["status"] == "ready" and r["destructive"] and any("되돌릴 수 없" in w for w in r["warnings"]), r
    actions.execute(cfg, p, "delete_task", r["params"], "담당B", TODAY)
    assert "WBS-2.3" not in p.tasks() and "WBS-2.3.1" not in p.tasks()
    r = prep("delete_task", id="WBS-1.1")
    assert r["status"] == "ready", "하위·GitHub 출신이 아니면 바로 카드"
    print("5) 삭제(되묻기·경고) OK")

    # 6) 서버 경로: 실행 카드의 실행 → /api/chat/execute. 조회 전용이면 막힌다
    assert "/api/chat/execute" in webapp.VAULT_WRITES
    r = webapp.act("/api/chat/execute", {"p": "정수장A", "action": "add_task", "params": {"id": "WBS-7", "name": "서버 경로 시험"}, "by": "담당B", "today": TODAY.isoformat()})
    assert "WBS-7" in r["message"] and "WBS-7" in p.tasks()
    cfg["vault_readonly"] = True
    try:
        webapp.act("/api/chat/execute", {"p": "정수장A", "action": "set_status", "params": {"id": "WBS-7", "status": "done"}, "by": "담당B", "today": TODAY.isoformat()})
        raise AssertionError("조회 전용이면 막혀야 함")
    except SystemExit as e:
        assert "조회 전용" in str(e)
    finally:
        cfg.pop("vault_readonly", None)
    assert p.tasks()["WBS-7"]["status"] != "done"
    print("6) 서버 경로·조회 전용 차단 OK")

    # 7) 대화 스트림: propose_action 결과가 ready 일 때만 카드로 (missing·invalid·일반 글은 카드 아님)
    ready = prep("add_task", id="WBS-8", name="카드 시험")
    assert chat.proposal_of(json.dumps(ready, ensure_ascii=False))["action"] == "add_task"
    assert chat.proposal_of([{"type": "text", "text": json.dumps(ready, ensure_ascii=False)}])["params"]["id"] == "WBS-8"
    assert chat.proposal_of(json.dumps(prep("add_task", id="WBS-8"))) is None and chat.proposal_of("Error: x") is None and chat.proposal_of(None) is None
    sp = chat.system_prompt(ROOT, "정수장A", "정수장A", "2026-10-17", "담당B")
    assert "propose_action" in sp and "add_task (작업 등록)" in sp and "눌리기 전에는 절대" in sp and "되물어" in sp
    assert "propose_action" in chat.TOOL_LABEL
    print("7) 카드 이벤트·지시문 OK")

    # 8) MCP 도구는 같은 점검을 쓰고, 현재 프로젝트로 고정된다
    os.environ["PM_PROJECT"] = "정수장A"
    from gailab_automation.assistant import mcp_server
    mcp_server.CFG.update(cfg)
    assert mcp_server.propose_action("add_task", {"id": "WBS9"})["status"] == "missing"
    assert "WBS-9" not in p.tasks()
    print("8) MCP 도구 OK")

    # 9) 화면: 카드·실행·취소·시스템 알림
    ui = (ROOT / "gailab_automation" / "server" / "web" / "index.html").read_text(encoding="utf-8")
    for key in ("function actionCard(", "function runAction(", "function cancelAction(", "/api/chat/execute", "ev.t==='action'", "[시스템 알림]", "state:'pending'"):
        assert key in ui, key
    print("9) 실행 카드 화면 OK")


main()
print("ALL OK")
