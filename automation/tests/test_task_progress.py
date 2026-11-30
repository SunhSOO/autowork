"""작업 진행율 시험 — 입력 검사, 상태와의 연동, 이력, CSV 가져오기, 화면 데이터, 엑셀 반영 (임시 폴더에서만 동작).

    python tests/test_task_progress.py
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

from openpyxl import load_workbook  # noqa: E402

from gailab_automation.domain import core
from gailab_automation.server import webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402

TODAY = dt.date(2026, 10, 17)


def bad(fn, word):
    try:
        fn()
    except SystemExit as e:
        assert word in str(e), (word, str(e))
        return
    raise AssertionError("거절돼야 함: " + word)


def main():
    # 1) 기본값(상태), 입력 검사
    assert core.task_progress({"status": "done"}) == 1 and core.task_progress({"status": "in_progress"}) == 0.5 and core.task_progress({"status": "todo"}) == 0
    assert core.task_progress({"status": "todo", "progress": 0.7}) == 0.7 and core.task_progress({"status": "todo", "progress": 9}) == 1
    assert core.parse_percent("70") == 70 and core.parse_percent(" 70.5 % ") == 70.5 and core.parse_percent(0) == 0
    bad(lambda: core.parse_percent("많이"), "숫자")
    bad(lambda: core.parse_percent("101"), "0~100")
    bad(lambda: core.parse_percent("-1"), "0~100")
    print("1) 기본값·입력 검사 OK")

    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    p = load_sample(webapp)
    row = lambda tid: next(t for t in webapp.state({"p": "정수장A", "today": TODAY.isoformat()})["tasks"] if t["id"] == tid)  # noqa: E731

    # 2) 화면 데이터: 직접 입력이 없으면 상태 기본값(WBS-2.2 는 진행중=50)
    assert row("WBS-1.1")["progress"] == 100 and row("WBS-2.2")["progress"] == 50 and row("WBS-3.2")["progress"] == 0
    print("2) 화면 데이터 OK")

    # 3) 입력: 저장·이력·변경 기록, 진행중 작업을 70% 로
    r = webapp.act("/api/task-progress", {"p": "정수장A", "id": "WBS-2.2", "progress": "70", "by": "담당B", "today": TODAY.isoformat()})
    assert "70%" in r["message"] and row("WBS-2.2")["progress"] == 70 and row("WBS-2.2")["status"] == "in_progress"
    meta, body = p.get("tasks", "WBS-2.2")
    assert meta["progress"] == 0.7 and "진행율 50% → 70% by 담당B" in body
    assert "진행율 50% → 70%" in (p.root / "log.md").read_text(encoding="utf-8")
    bad(lambda: webapp.act("/api/task-progress", {"p": "정수장A", "id": "WBS-2.2", "progress": "150", "by": "x"}), "0~100")
    bad(lambda: webapp.act("/api/task-progress", {"p": "정수장A", "id": "없는작업", "progress": "10", "by": "x"}), "찾을 수 없어요")
    assert row("WBS-2.2")["progress"] == 70, "잘못된 입력은 저장하지 않음"
    print("3) 입력·이력 OK")

    # 4) 상태 연동: 미착수 작업에 30% → 진행중, 100% → 완료, 완료 작업을 0% → 미착수, 완료로 바꾸면 100%, 다시 진행중으로 돌리면 직접 입력값은 지움
    core.set_task_progress(p, "WBS-3.2", "30", "담당C", TODAY)
    assert row("WBS-3.2")["status"] == "in_progress" and row("WBS-3.2")["progress"] == 30
    core.set_task_progress(p, "WBS-3.2", "100", "담당C", TODAY)
    assert row("WBS-3.2")["status"] == "done" and row("WBS-3.2")["progress"] == 100
    core.set_task_progress(p, "WBS-3.2", "0", "담당C", TODAY)
    assert row("WBS-3.2")["status"] == "todo" and row("WBS-3.2")["progress"] == 0
    core.set_task_status(p, "WBS-3.2", "done", "담당C", TODAY)
    assert row("WBS-3.2")["progress"] == 100
    core.set_task_status(p, "WBS-3.2", "in_progress", "담당C", TODAY)
    assert row("WBS-3.2")["progress"] == 50, "100% 로 남은 값은 지우고 진행중 기본값(50%)"
    core.set_task_progress(p, "WBS-3.2", "40", "담당C", TODAY)
    core.set_task_status(p, "WBS-3.2", "in_progress", "담당C", TODAY)
    assert row("WBS-3.2")["progress"] == 40, "진행중 안의 값(40%)은 상태를 다시 눌러도 유지"
    print("4) 상태 연동 OK")

    # 5) CSV 가져오기: progress 열 (70, 70%, 0.7 → 70%, 1 → 100%)
    csv = TMP / "w.csv"
    csv.write_text("id,name,owner,start,due,status,progress\nWBS-8.1,가,A,2026-10-01,2026-10-10,in_progress,70\nWBS-8.2,나,A,2026-10-01,2026-10-10,in_progress,70%\n"
                   "WBS-8.3,다,A,2026-10-01,2026-10-10,in_progress,0.7\nWBS-8.4,라,A,2026-10-01,2026-10-10,in_progress,1\nWBS-8.5,마,A,2026-10-01,2026-10-10,todo,\n", encoding="utf-8")
    core.import_wbs(p, csv, TODAY)
    got = {t: round(core.task_progress(m) * 100) for t, m in p.tasks().items() if t.startswith("WBS-8")}
    assert got == {"WBS-8.1": 70, "WBS-8.2": 70, "WBS-8.3": 70, "WBS-8.4": 100, "WBS-8.5": 0}, got
    print("5) CSV 가져오기 OK")

    # 6) 엑셀에 직접 입력한 진행율이 그대로 들어감
    r = webapp.act("/api/wbs/xlsx", {"p": "정수장A", "today": TODAY.isoformat(), "version": "0.0.1", "writer": "담당A"})
    ws = load_workbook(r["path"]).worksheets[1]   # WBS 시트: 작업명은 A~D 열(레벨), 진행율은 G 열
    prog = {}
    for row in ws.iter_rows(min_row=3):
        name = next((c.value for c in row[:4] if c.value), None)
        if name:
            prog[str(name).split()[0]] = row[6].value
    assert prog["2.2"] == 0.7 and prog["1.1"] == 1 and prog["3.2"] == 0.4, prog
    print("6) 엑셀 반영 OK")


main()
print("ALL OK")
