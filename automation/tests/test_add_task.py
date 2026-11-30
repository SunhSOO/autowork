"""일정과 업무의 '작업 추가' 시험 — 임시 폴더에서 시연 데이터로 확인 (실제 설정·볼트는 건드리지 않음).

    python tests/test_add_task.py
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
    before = len(p.tasks())

    # 1) 번호를 비우면 WBS-<다음 번호>로 자동 (시연 데이터는 WBS-1.1 ~ 4.1)
    t1 = core.add_task(cfg, p, "  로그 수집기 점검  ", "테스트", TODAY, owner="담당A, 담당B", start="2026-10-13", due="2026-10-20",
                       decision_ref="최종보고서-납기")
    t2 = core.add_task(cfg, p, "운영 매뉴얼 작성", "테스트", TODAY)
    assert (t1, t2) == ("WBS-5", "WBS-6"), (t1, t2)
    m, body = p.get("tasks", t1)
    assert m["name"] == "로그 수집기 점검" and m["owner"] == "담당A, 담당B" and m["status"] == "todo"
    assert m["start"] == "2026-10-13" and m["due"] == "2026-10-20" and m["decision_ref"] == "[[최종보고서-납기]]", m
    assert "직접 추가 by 테스트" in body
    m2, _ = p.get("tasks", t2)
    assert m2["owner"] is None and m2["start"] is None and m2["due"] is None and m2["decision_ref"] is None
    assert len(p.tasks()) == before + 2
    print("1) 자동 번호·저장 내용 OK:", t1, t2)

    # 2) 화면 상태에 나타남, 기록(log.md)에 남음
    s = webapp.state({"p": "정수장A"})
    row = next(r for r in s["tasks"] if r["id"] == t1)
    assert row["name"] == "로그 수집기 점검" and row["owner"] == "담당A, 담당B" and s["kpi"]["total"] == before + 2
    assert f"[[{t1}]] 작업 추가" in (p.root / "log.md").read_text(encoding="utf-8")
    print("2) 화면 상태·기록 OK")

    # 3) 직접 정한 번호 (PR·이슈 제목에 이 번호를 적으면 연결되는 규칙과 같은 모양)
    assert core.add_task(cfg, p, "계층형 번호", "테스트", TODAY, task_id="WBS-2.3") == "WBS-2.3"
    expect_exit(lambda: core.add_task(cfg, p, "중복", "테스트", TODAY, task_id="WBS-2.3"), "이미 있어요")
    expect_exit(lambda: core.add_task(cfg, p, "이상한 번호", "테스트", TODAY, task_id="WBS 5/1"), "번호는")
    print("3) 직접 정한 번호·중복 막기 OK")

    # 4) 입력 검사
    expect_exit(lambda: core.add_task(cfg, p, "   ", "테스트", TODAY), "작업명을 입력")
    expect_exit(lambda: core.add_task(cfg, p, "가" * 101, "테스트", TODAY), "100자")
    expect_exit(lambda: core.add_task(cfg, p, "날짜 오류", "테스트", TODAY, due="10월 20일"), "날짜로 입력")
    expect_exit(lambda: core.add_task(cfg, p, "순서 오류", "테스트", TODAY, start="2026-10-20", due="2026-10-13"), "시작일보다 빠를 수")
    expect_exit(lambda: core.add_task(cfg, p, "없는 결정", "테스트", TODAY, decision_ref="없는결정"), "찾을 수 없어요")
    assert len(p.tasks()) == before + 3, "실패한 요청은 작업을 만들면 안 됨"
    print("4) 입력 검사 OK")

    # 4-2) 이름이 같거나 비슷한 작업이 이미 있으면 확인 없이는 만들지 않음 (시연 데이터에 'API 설계'가 있음)
    n_before = len(p.tasks())
    for same in ("API 설계", "api설계", "수집 API 설계", "로그 수집기 점검"):
        try:
            core.add_task(cfg, p, same, "테스트", TODAY)
        except core.TaskExists as e:
            assert e.tid and e.name
        else:
            raise AssertionError(f"'{same}' 은 비슷한 작업이 있다고 멈춰야 함")
    assert len(p.tasks()) == n_before, "멈춘 요청은 작업을 만들면 안 됨"
    short = core.add_task(cfg, p, "API", "테스트", TODAY)                      # 짧은 이름은 포함 비교를 하지 않음 (오탐 방지)
    try:
        core.add_task(cfg, p, "API", "테스트", TODAY)                          # 그래도 똑같은 이름은 잡음
    except core.TaskExists as e:
        assert e.tid == short
    else:
        raise AssertionError("똑같은 이름은 멈춰야 함")
    forced = core.add_task(cfg, p, "API 설계", "테스트", TODAY, force=True)    # 확인했다면 만들어짐
    assert p.get("tasks", forced)[0]["name"] == "API 설계"
    r = webapp.act("/api/task-add", {"p": "정수장A", "name": "운영 매뉴얼 작성", "by": "화면", "today": "2026-10-12"})
    assert r.get("duplicate") == t2 and r["duplicate_name"] == "운영 매뉴얼 작성" and "id" not in r, r
    r = webapp.act("/api/task-add", {"p": "정수장A", "name": "운영 매뉴얼 작성", "by": "화면", "today": "2026-10-12", "force": True})
    assert r["id"].startswith("WBS-"), r
    print("4-2) 이름이 같거나 비슷하면 확인 요청 OK")

    # 5) 결정에 연결한 작업은 결정이 확정되면 기한이 같이 바뀜
    cid = p.pending()[0][0]
    core.confirm(p, cid, "테스트", TODAY, None, None, None)
    assert p.get("tasks", t1)[0]["due"] == "2026-11-06", p.get("tasks", t1)[0]["due"]
    assert p.get("tasks", t2)[0]["due"] is None, "연결하지 않은 작업은 그대로"
    print("5) 결정 연결 → 확정 시 기한 변경 OK")

    # 6) 화면이 부르는 API 경로
    r = webapp.act("/api/task-add", {"p": "정수장A", "name": "API로 추가", "by": "화면", "owner": "담당C", "due": "2026-10-30", "today": "2026-10-12"})
    assert r["id"].startswith("WBS-") and "추가" in r["message"], r
    print("6) 화면 API OK:", r["id"])

    # 7) 조회 전용이면 막힘
    settings.update(TMP, {"vault_readonly": True})
    webapp._reload()
    n = len(core.project(webapp.CFG, "정수장A").tasks())
    expect_exit(lambda: webapp.act("/api/task-add", {"p": "정수장A", "name": "막혀야 함", "by": "화면"}), "조회 전용")
    assert len(core.project(webapp.CFG, "정수장A").tasks()) == n
    d = settings.load(TMP)
    d.pop("vault_readonly", None)
    settings.save(TMP, d)
    webapp._reload()
    print("7) 조회 전용 차단 OK")

    print("✔ 모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
