"""일정과 업무의 '기간(시작~기한) 수정' 시험 — 임시 폴더에서 시연 데이터로 확인 (실제 설정·볼트는 건드리지 않음).

    python tests/test_task_dates.py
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

from gailab_automation.domain import core
from gailab_automation.server import settings, webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402

TODAY = dt.date(2026, 10, 12)


def expect_exit(fn, contains):
    try:
        fn()
    except SystemExit as e:
        assert contains in str(e), f"메시지에 '{contains}' 없음: {e}"
        return
    raise AssertionError(f"SystemExit 가 나야 함 ({contains})")


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    load_sample(webapp)
    cfg = webapp.CFG
    p = core.project(cfg, "정수장A")

    # 1) 시작·기한을 바꾸면 노트에 저장되고, 이력(작업 노트·log.md)에 남음
    msg = core.set_task_dates(cfg, p, "WBS-3.2", "2026-10-21", "2026-11-02", "테스트", TODAY)
    m, body = p.get("tasks", "WBS-3.2")
    assert (m["start"], m["due"]) == ("2026-10-21", "2026-11-02") and "2026-11-02" in msg, (m, msg)
    assert "기간 2026-10-20 ~ 2026-10-29 → 2026-10-21 ~ 2026-11-02 by 테스트" in body, body[-200:]
    assert "[[WBS-3.2]] 기간" in (p.root / "log.md").read_text(encoding="utf-8")
    print("1) 기간 변경·이력 OK:", msg)

    # 2) 화면 상태에 반영 (기한 초과 표시도 새 기한 기준)
    s = webapp.state({"p": "정수장A"})
    row = next(r for r in s["tasks"] if r["id"] == "WBS-3.2")
    assert row["start"] == "2026-10-21" and row["due"] == "2026-11-02"
    core.set_task_dates(cfg, p, "WBS-3.2", "2026-10-01", "2026-10-05", "테스트", TODAY)   # 기준일(10/12)보다 과거 → 기한 초과
    assert next(r for r in webapp.state({"p": "정수장A", "today": "2026-10-12"})["tasks"] if r["id"] == "WBS-3.2")["late"]
    print("2) 화면 상태·기한 초과 계산 OK")

    # 3) 비우면 '미정'
    core.set_task_dates(cfg, p, "WBS-3.2", "", "", "테스트", TODAY)
    m, body = p.get("tasks", "WBS-3.2")
    assert m["start"] is None and m["due"] is None and "→ 미정 ~ 미정" in body
    core.set_task_dates(cfg, p, "WBS-3.2", "", "2026-10-29", "테스트", TODAY)             # 기한만
    assert p.get("tasks", "WBS-3.2")[0]["start"] is None and p.get("tasks", "WBS-3.2")[0]["due"] == "2026-10-29"
    print("3) 비우기·기한만 입력 OK")

    # 4) 바뀐 게 없으면 이력을 남기지 않음
    n = p.get("tasks", "WBS-3.2")[1].count("기간")
    assert core.set_task_dates(cfg, p, "WBS-3.2", "", "2026-10-29", "테스트", TODAY) == "바뀐 내용이 없어요."
    assert p.get("tasks", "WBS-3.2")[1].count("기간") == n
    print("4) 변경 없음 OK")

    # 5) 입력 검사 (실패하면 아무것도 바뀌지 않음)
    before = p.get("tasks", "WBS-3.1")
    expect_exit(lambda: core.set_task_dates(cfg, p, "WBS-3.1", "10월 1일", "", "테스트", TODAY), "날짜로 입력")
    expect_exit(lambda: core.set_task_dates(cfg, p, "WBS-3.1", "2026-10-20", "2026-10-13", "테스트", TODAY), "시작일보다 빠를 수")
    expect_exit(lambda: core.set_task_dates(cfg, p, "WBS-99", "", "2026-10-13", "테스트", TODAY), "찾을 수 없어요")
    assert p.get("tasks", "WBS-3.1") == before
    print("5) 입력 검사 OK")

    # 6) 결정에 연결된 작업의 기한을 결정과 다르게 바꾸면 알려 줌 (현황의 '확인 필요'에도 잡힘)
    msg = core.set_task_dates(cfg, p, "WBS-4.1", "2026-10-27", "2026-11-20", "테스트", TODAY)
    assert "⚠" in msg and "최종보고서-납기" in msg, msg
    assert any(x["task"] == "WBS-4.1" for x in webapp.state({"p": "정수장A"})["alerts"]["mismatch"])
    ok = core.set_task_dates(cfg, p, "WBS-4.1", "2026-10-27", "2026-10-30", "테스트", TODAY)  # 결정(10/30)과 같게 되돌림
    assert "⚠" not in ok, ok
    print("6) 결정과 기한이 달라지면 경고 OK")

    # 7) 화면이 부르는 API 경로
    r = webapp.act("/api/task-dates", {"p": "정수장A", "id": "WBS-3.1", "start": "2026-10-14", "due": "2026-10-25", "by": "화면", "today": "2026-10-12"})
    assert "WBS-3.1 기간 변경" in r["message"] and p.get("tasks", "WBS-3.1")[0]["due"] == "2026-10-25", r
    print("7) 화면 API OK")

    # 8) 조회 전용이면 막힘
    settings.update(TMP, {"vault_readonly": True})
    webapp._reload()
    expect_exit(lambda: webapp.act("/api/task-dates", {"p": "정수장A", "id": "WBS-3.1", "due": "2026-12-01", "by": "화면"}), "조회 전용")
    assert core.project(webapp.CFG, "정수장A").get("tasks", "WBS-3.1")[0]["due"] == "2026-10-25"
    d = settings.load(TMP)
    d.pop("vault_readonly", None)
    settings.save(TMP, d)
    webapp._reload()
    print("8) 조회 전용 차단 OK")

    # 9) 담당 수정
    assert core.set_task_owner(p, "WBS-3.1", "담당Z", "테스트", TODAY) == "담당Z"
    assert p.get("tasks", "WBS-3.1")[0]["owner"] == "담당Z"
    print("9) 담당 수정 OK")
    print("✔ 모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
