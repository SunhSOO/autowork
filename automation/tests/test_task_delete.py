"""WBS 작업 삭제 시험 — 한 건 삭제, 하위 처리(남기기/함께 삭제), GitHub 후보 제외, 변경 기록, 없는 번호 거절, 조회 전용 차단, 화면 구조 (임시 폴더에서만 동작).

    python tests/test_task_delete.py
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

from gailab_automation.domain import core, wbs_tree as wt
from gailab_automation.integrations import github_wbs
from gailab_automation.server import webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402

TODAY = dt.date(2026, 10, 17)


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    p = load_sample(webapp)
    cfg = webapp.CFG
    by = "담당A"
    for tid, name in (("WBS-9", "대분류"), ("WBS-9.1", "중분류"), ("WBS-9.1.1", "세부 A"), ("WBS-9.1.2", "세부 B"), ("WBS-9.2", "다른 중분류")):
        core.add_task(cfg, p, name, by, TODAY, owner=by, start="2026-10-20", due="2026-10-30", task_id=tid, force=True)

    # 1) 하위 없는 작업 한 건 삭제 → 파일이 사라지고 변경 기록에 남는다
    msg = core.delete_task(p, "WBS-9.2", by, TODAY)
    assert "WBS-9.2" in msg and not p.path("tasks", "WBS-9.2").exists() and "WBS-9.2" not in p.tasks()
    assert "작업 삭제" in (p.root / "log.md").read_text(encoding="utf-8").splitlines()[-1]
    print("1) 한 건 삭제 + 변경 기록 OK")

    # 2) 없는 번호는 거절
    try:
        core.delete_task(p, "WBS-404", by, TODAY)
        raise AssertionError("거절돼야 함")
    except SystemExit as e:
        assert "찾을 수 없" in str(e)

    # 3) 하위는 남기고 삭제: 직접 연결로 이 작업을 가리키던 하위는 연결을 지워 번호로 자동 판단
    core.set_task_parent(p, "WBS-9.1.2", "WBS-9.1", by, TODAY)
    core.delete_task(p, "WBS-9.1", by, TODAY)
    left = p.tasks()
    assert "WBS-9.1" not in left and "WBS-9.1.1" in left and "WBS-9.1.2" in left
    assert not left["WBS-9.1.2"].get("parent"), "삭제된 작업을 가리키는 직접 연결은 지운다"
    assert wt.resolve_parents(left)["WBS-9.1.2"] == "WBS-9", "번호로 자동 판단 (WBS-9.1 이 없어졌으니 그 위 WBS-9 로 올라간다)"
    print("3) 하위 남기고 삭제 OK")

    # 4) 하위까지 함께 삭제
    core.add_task(cfg, p, "중분류", by, TODAY, owner=by, task_id="WBS-8.1", force=True)
    core.add_task(cfg, p, "세부", by, TODAY, owner=by, task_id="WBS-8.1.1", force=True)
    core.add_task(cfg, p, "세부 2", by, TODAY, owner=by, task_id="WBS-8.1.2", force=True)
    msg = core.delete_task(p, "WBS-8.1", by, TODAY, with_children=True)
    assert "3건" not in msg and "2건" in msg and not any(t.startswith("WBS-8.1") for t in p.tasks()), msg
    assert "하위 포함" in (p.root / "log.md").read_text(encoding="utf-8").splitlines()[-1]
    print("4) 하위 함께 삭제 OK")

    # 5) GitHub 에서 온 작업: 제외를 고르면 번호·커밋이 제외 목록에 들어가 후보로 다시 나오지 않는다 (고르지 않으면 제외하지 않음)
    p.put("tasks", "WBS-7.1", {"type": "task", "id": "WBS-7.1", "name": "이슈에서 온 작업", "status": "todo", "depends_on": [], "github": {"number": 41, "kind": "issue"}}, "# x\n")
    p.put("tasks", "WBS-7.2", {"type": "task", "id": "WBS-7.2", "name": "커밋에서 온 작업", "status": "todo", "depends_on": [], "github": {"sha": "abcdef1234567", "kind": "commit"}}, "# x\n")
    core.delete_task(p, "WBS-7.1", by, TODAY)
    assert 41 not in github_wbs.ignored_numbers(p), "제외를 고르지 않으면 후보에 다시 나올 수 있다"
    p.put("tasks", "WBS-7.1", {"type": "task", "id": "WBS-7.1", "name": "이슈에서 온 작업", "status": "todo", "depends_on": [], "github": {"number": 41, "kind": "issue"}}, "# x\n")
    core.delete_task(p, "WBS-7.1", by, TODAY, exclude_github=True)
    core.delete_task(p, "WBS-7.2", by, TODAY, exclude_github=True)
    assert 41 in github_wbs.ignored_numbers(p) and "abcdef1234567" in github_wbs.ignored_shas(p)
    print("5) GitHub 후보 제외 OK")

    # 6) API: 삭제 + 화면 데이터에 github 여부, 조회 전용이면 막힌다
    core.add_task(cfg, p, "API 삭제", by, TODAY, owner=by, task_id="WBS-6", force=True)
    rows = webapp.state({"p": "정수장A", "today": TODAY.isoformat()})["tasks"]
    assert any(t["id"] == "WBS-6" and t["github"] is False for t in rows), "화면 데이터에 GitHub 출신 여부가 있다"
    r = webapp.act("/api/task-delete", {"id": "WBS-6", "by": by})
    assert "WBS-6" in r["message"] and "WBS-6" not in p.tasks()
    assert "/api/task-delete" in webapp.VAULT_WRITES, "조회 전용 차단·자동 동기화 대상"
    print("6) API OK")

    # 7) 화면: 삭제 버튼과 확인 절차(하위·GitHub·동기화 안내)가 있다
    ui = (ROOT / "gailab_automation" / "server" / "web" / "index.html").read_text(encoding="utf-8")
    body = ui[ui.index("async function deleteTask("):ui.index("// 상위 작업 고르기")]
    assert "onclick=\"deleteTask(" in ui and "/api/task-delete" in body
    assert "하위 작업이" in body and "GitHub 후보에서도 제외" in body and "되돌릴 수 없어요" in body and "팀원 PC" in body
    print("7) 화면 OK")


main()
print("ALL OK")
