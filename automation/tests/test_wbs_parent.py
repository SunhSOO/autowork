"""WBS 상위-하위 연결 시험 — 직접 연결 vs 번호로 자동 판단, 고리·4단계 초과 거절, 이력, CSV·작업 추가, 화면 데이터, 엑셀 반영 (임시 폴더에서만 동작).

    python tests/test_wbs_parent.py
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

from gailab_automation.domain import core, wbs_tree as wt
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
    # 1) 순수 계산: 자동(번호 앞부분) · 직접 연결 우선 · 없는 상위/자기 자신 무시 · 고리 끊기 · 깊이
    t = {k: {} for k in ("WBS-1", "WBS-1.1", "WBS-1.1.1", "WBS-1.2", "WBS-2")}
    assert wt.resolve_parents(t) == {"WBS-1": None, "WBS-1.1": "WBS-1", "WBS-1.1.1": "WBS-1.1", "WBS-1.2": "WBS-1", "WBS-2": None}
    t["WBS-1.1.1"]["parent"] = "[[WBS-2]]"
    assert wt.resolve_parents(t)["WBS-1.1.1"] == "WBS-2", "직접 연결이 번호보다 우선"
    t["WBS-1.1.1"]["parent"] = "WBS-1.1.1"
    assert wt.resolve_parents(t)["WBS-1.1.1"] == "WBS-1.1", "자기 자신을 가리키면 무시하고 번호로"
    t["WBS-1.1.1"]["parent"] = "WBS-404"
    assert wt.resolve_parents(t)["WBS-1.1.1"] == "WBS-1.1", "없는 작업을 가리키면 무시"
    loop = {"A-1": {"parent": "A-2"}, "A-2": {"parent": "A-1"}}
    res = wt.resolve_parents(loop)
    assert None in res.values(), "서로 가리키는 고리는 끊는다"
    p4 = {"WBS-1": None, "WBS-1.1": "WBS-1", "WBS-1.1.1": "WBS-1.1", "WBS-1.1.1.1": "WBS-1.1.1"}
    assert wt.depth_of("WBS-1.1.1.1", p4) == 4 and wt.descendants("WBS-1", p4) == {"WBS-1.1", "WBS-1.1.1", "WBS-1.1.1.1"}
    print("1) 계산 OK")

    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    p = load_sample(webapp)
    cfg = webapp.CFG
    by = "담당A"
    for tid, name in (("WBS-9", "대분류"), ("WBS-9.1", "중분류"), ("WBS-9.1.1", "세부 A"), ("WBS-9.1.2", "세부 B")):
        core.add_task(cfg, p, name, by, TODAY, owner="담당A", start="2026-10-20", due="2026-10-30", task_id=tid, force=True)
    row = lambda tid: next(r for r in webapp.state({"p": "정수장A", "today": TODAY.isoformat()})["wbs"]["rows"] if r["id"] == tid)  # noqa: E731

    # 2) 번호로 자동 연결 → 화면 줄: 레벨·상위·직접 연결 여부, 묶음(상위)은 하위 평균
    assert (row("WBS-9")["level"], row("WBS-9.1")["level"], row("WBS-9.1.1")["level"]) == (1, 2, 3)
    assert row("WBS-9.1.1")["parent"] == "WBS-9.1" and row("WBS-9.1.1")["parent_set"] is False and row("WBS-9")["has_kids"] and not row("WBS-9.1.2")["has_kids"]
    core.set_task_progress(p, "WBS-9.1.1", "100", by, TODAY)
    assert row("WBS-9.1")["progress"] == 50 and row("WBS-9")["progress"] == 50, "상위 진행율 = 바로 아래 자식 평균"
    st = webapp.state({"p": "정수장A", "today": TODAY.isoformat()})
    assert st["kpi"]["total"] == 6 + 2, "숫자 카드는 하위가 없는 작업만 센다 (샘플 6 + 세부 2)"
    print("2) 자동 연결·평균 OK")

    # 3) 직접 연결: 번호와 상관없이 다른 작업의 하위로 → 이력·변경 기록, 번호가 안 맞으면 엑셀 번호 안내
    r = webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-3.2", "parent": "WBS-9.1", "by": by, "today": TODAY.isoformat()})
    assert "WBS-3.2 상위: WBS-9.1" in r["message"] and "번호" in r["message"], r
    assert row("WBS-3.2")["parent"] == "WBS-9.1" and row("WBS-3.2")["parent_set"] and row("WBS-3.2")["level"] == 3
    meta, body = p.get("tasks", "WBS-3.2")
    assert meta["parent"] == "[[WBS-9.1]]" and "상위 작업 자동 → WBS-9.1 by 담당A" in body
    assert "상위 작업 자동 → WBS-9.1" in (p.root / "log.md").read_text(encoding="utf-8")
    assert "이미" in webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-3.2", "parent": "WBS-9.1", "by": by})["message"], "같은 값이면 이력을 또 남기지 않음"
    n_log = (p.root / "log.md").read_text(encoding="utf-8").count("상위 작업")
    webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-3.2", "parent": "WBS-9.1", "by": by})
    assert (p.root / "log.md").read_text(encoding="utf-8").count("상위 작업") == n_log
    ok = webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-9.1.2", "parent": "WBS-9", "by": by})   # 번호가 맞는 연결은 경고 없음
    assert "⚠" not in ok["message"]
    print("3) 직접 연결 OK")

    # 4) 거절: 자기 자신, 없는 작업, 자기 하위(고리), 4단계 초과
    bad(lambda: webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-9", "parent": "WBS-9", "by": by}), "자기 자신")
    bad(lambda: webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-9", "parent": "WBS-404", "by": by}), "찾을 수 없어요")
    bad(lambda: webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-404", "parent": "WBS-9", "by": by}), "찾을 수 없어요")
    bad(lambda: webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-9", "parent": "WBS-9.1.1", "by": by}), "하위 작업이라")
    core.add_task(cfg, p, "4단계 작업", by, TODAY, task_id="WBS-9.1.1.1", force=True)
    bad(lambda: core.add_task(cfg, p, "5단계 작업", by, TODAY, task_id="WBS-9.1.1.1.1", parent="WBS-9.1.1.1", force=True), "4단계까지")
    bad(lambda: webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-1.1", "parent": "WBS-9.1.1.1", "by": by}), "4단계")
    assert row("WBS-9")["parent_set"] is False, "거절된 요청은 저장하지 않음"
    print("4) 거절 OK")

    # 5) 연결 지우기 → 번호로 자동
    msg = webapp.act("/api/task-parent", {"p": "정수장A", "id": "WBS-3.2", "parent": "", "by": by, "today": TODAY.isoformat()})["message"]
    assert "지웠어요" in msg and "parent" not in p.get("tasks", "WBS-3.2")[0] and row("WBS-3.2")["parent_set"] is False
    print("5) 연결 지우기 OK")

    # 6) 작업 추가 · CSV 에서 상위 지정
    tid = core.add_task(cfg, p, "새 세부 작업", by, TODAY, task_id="WBS-9.1.3", parent="WBS-9.1", force=True)
    assert p.get("tasks", tid)[0]["parent"] == "[[WBS-9.1]]"
    bad(lambda: core.add_task(cfg, p, "엉뚱한 상위", by, TODAY, parent="WBS-404", force=True), "상위 작업")
    csv = TMP / "w.csv"
    csv.write_text("id,name,owner,start,due,status,parent\nWBS-20,큰 묶음,A,2026-11-01,2026-11-30,todo,\nWBS-21,묶음 안의 일,A,2026-11-02,2026-11-10,todo,WBS-20\nWBS-30,따로 번호,A,2026-11-02,2026-11-10,todo,WBS-20\n", encoding="utf-8")
    core.import_wbs(p, csv, TODAY)
    assert row("WBS-21")["parent"] == "WBS-20" and row("WBS-30")["parent"] == "WBS-20" and row("WBS-21")["parent_set"] and row("WBS-30")["parent_set"], "CSV 의 parent 열은 직접 연결로 저장"
    print("6) 추가·CSV OK")

    # 7) 엑셀: 직접 연결한 하위가 상위 아래에, 맨 위 작업(WBS-9)이 L1(A열 '9.')
    p9 = webapp.act("/api/wbs/xlsx", {"p": "정수장A", "today": TODAY.isoformat(), "version": "0.0.1", "writer": "담당A"})
    ws = load_workbook(p9["path"]).worksheets[1]
    cells = {}
    for rr in range(3, ws.max_row + 1):
        for c in range(1, 5):
            v = ws.cell(rr, c).value
            if v:
                cells[str(v).split()[0]] = (rr, c, ws.cell(rr, 7).value)
    assert cells["9."][1] == 1 and cells["9.1"][1] == 2 and cells["9.1.1"][1] == 3 and cells["9.1.1.1"][1] == 4, cells
    assert cells["9.1.1"][0] == cells["9.1"][0] + 1 and cells["9.1.1.1"][0] == cells["9.1.1"][0] + 1, "상위 바로 아래에 이어서"
    assert cells["9."][2].startswith("=AVERAGE(") and cells["9.1"][2].startswith("=AVERAGE("), "상위는 평균 수식"
    assert cells["30"][1] == 2 and cells["21"][1] == 2 and cells["20."][1] == 1, "번호가 달라도 직접 연결한 대로 (번호 하나짜리 하위는 점 없이)"
    print("7) 엑셀 반영 OK")


main()
print("ALL OK")
