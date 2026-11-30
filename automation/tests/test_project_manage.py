"""프로젝트 상태(진행중·중단·완료)·프로젝트 삭제 시험 — 임시 폴더에서만 (실제 설정·볼트는 건드리지 않음).

    python tests/test_project_manage.py
"""
import datetime as dt
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

TMP = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "sample_data" / "config.yaml", TMP / "config.yaml")   # 예시 프로젝트(정수장A)가 든 시험용 설정
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

import yaml  # noqa: E402

from gailab_automation.domain import core  # noqa: E402
from gailab_automation.domain.vault import Project  # noqa: E402
from gailab_automation.integrations import vault_sync as vs  # noqa: E402
from gailab_automation.server import settings, webapp  # noqa: E402
from test_vault_sync import FakeDrive, make_drive  # noqa: E402

TODAY = dt.date(2026, 10, 22)


def expect_exit(fn, contains):
    try:
        fn()
    except SystemExit as e:
        assert contains in str(e), (contains, str(e))
        return
    raise AssertionError(f"'{contains}' 오류가 나야 함")


def names(r):
    return [p["name"] for p in r["projects"]]


def projects():
    return {p["name"]: p for p in core.all_projects(webapp.CFG)}


def main():
    # 0) 실제 설정(config/config.yaml)에는 예시 프로젝트가 없고, 시험용 설정에만 있다
    real = yaml.safe_load((ROOT / "config" / "config.yaml").read_text(encoding="utf-8"))
    assert real["projects"] == {}, real["projects"]
    assert "정수장A" in yaml.safe_load((ROOT / "sample_data" / "config.yaml").read_text(encoding="utf-8"))["projects"]
    print("0) 실제 설정에서 예시 프로젝트(정수장A) 제거 OK")

    webapp._reload()
    cfg = webapp.CFG
    a = webapp.act("/api/project/create", {"name": "알파 사업"})["name"]
    b = webapp.act("/api/project/create", {"name": "베타"})["name"]
    assert projects()[a]["status"] == "active" and projects()[a]["status_label"] == "진행중"
    info = Project(Path(cfg["vault_dir"]), a).get("wbs", "프로젝트")
    assert info and info[0]["status"] == "active" and "만듦" in info[1], "새 프로젝트는 상태 노트(진행중)와 함께 만든다"
    print("1) 새 프로젝트는 진행중 OK")

    # 2) 상태 바꾸기: 이력·변경 기록, 같은 상태, 잘못된 값, 이름 없음
    r = webapp.act("/api/project/status", {"name": b, "status": "paused", "by": "신은지", "today": TODAY.isoformat()})
    assert "진행중 → 중단" in r["message"], r
    assert projects()[b]["status"] == "paused"
    meta, body = Project(Path(cfg["vault_dir"]), b).get("wbs", "프로젝트")
    assert meta["by"] == "신은지" and "- 2026-10-22 상태 변경: 진행중 → 중단 by 신은지" in body, body
    assert "프로젝트 상태 변경: 진행중 → 중단 (by 신은지)" in (Path(cfg["vault_dir"]) / b / "log.md").read_text(encoding="utf-8")
    assert "이미 중단" in webapp.act("/api/project/status", {"name": b, "status": "paused", "by": "신은지"})["message"]
    webapp.act("/api/project/status", {"name": b, "status": "done", "by": "신은지"})
    assert projects()[b]["status"] == "done"
    expect_exit(lambda: webapp.act("/api/project/status", {"name": b, "status": "deleted", "by": "x"}), "진행중·중단·완료")
    expect_exit(lambda: webapp.act("/api/project/status", {"name": b, "status": "active", "by": ""}), "이름")
    expect_exit(lambda: webapp.act("/api/project/status", {"name": "없는것", "status": "active", "by": "x"}), "찾을 수 없어요")
    st = webapp.state({"p": b, "today": TODAY.isoformat()})
    assert any(p["name"] == b and p["status"] == "done" for p in st["projects"]), "위쪽 프로젝트 고르기에도 상태가 감"
    print("2) 상태 바꾸기 (진행중 → 중단 → 완료) · 이력 OK")

    # 3) 삭제: 이름 확인이 틀리면 아무것도 안 바뀜
    pa = Project(Path(cfg["vault_dir"]), a)
    pa.put("tasks", "WBS-1", {"type": "task", "id": "WBS-1", "name": "할 일", "status": "todo"}, "본문\n")
    fdir = Path(cfg["files_dir"]) / a / "01_수신원본"
    (fdir / "첨부.txt").write_text("첨부", encoding="utf-8")
    expect_exit(lambda: webapp.act("/api/project/delete", {"name": a, "confirm": "알파", "by": "신은지"}), "이름이 프로젝트 이름과 달라서")
    assert pa.path("tasks", "WBS-1").exists() and (fdir / "첨부.txt").exists()
    expect_exit(lambda: webapp.act("/api/project/delete", {"name": a, "confirm": a, "by": ""}), "이름")
    print("3) 이름 확인이 틀리거나 이름이 없으면 지우지 않음 OK")

    # 4) 삭제: 보관함으로 옮기고 묘비만 남김, 목록·분류·등록에서 빠짐
    assert core.classify(cfg, "알파 사업 일정 안내") == a
    r = webapp.act("/api/project/delete", {"name": a, "confirm": a, "by": "신은지", "today": TODAY.isoformat()})
    assert "삭제했어요" in r["message"] and "노트 1개" in r["message"], r
    trash = list((Path(cfg["vault_dir"]) / ".삭제됨").glob(f"*/{a}/tasks/WBS-1.md"))
    assert len(trash) == 1 and "본문" in trash[0].read_text(encoding="utf-8"), "노트는 볼트의 .삭제됨 으로"
    assert list((Path(cfg["files_dir"]) / ".삭제됨").glob(f"*/{a}/01_수신원본/첨부.txt")), "파일 폴더도 보관함으로"
    assert not (Path(cfg["files_dir"]) / a).exists() and not pa.path("tasks", "WBS-1").exists()
    assert pa.get("wbs", "프로젝트")[0]["status"] == "deleted", "묘비(삭제됨 상태 노트)가 남아야 동기화가 팀원에게 전달"
    assert "프로젝트 삭제 (by 신은지)" in (pa.root / "log.md").read_text(encoding="utf-8"), "변경 기록은 남김"
    assert a not in projects() and a not in names({"projects": core.list_projects(cfg)})
    assert a not in (settings.load(cfg["_base"]).get("projects") or {}) and a not in cfg["projects"], "이 PC 등록도 지움"
    assert core.classify(cfg, "알파 사업 일정 안내") is None, "지운 프로젝트로 메일을 보내지 않음"
    expect_exit(lambda: webapp.act("/api/project/enter", {"name": a}), "찾을 수 없어요")
    expect_exit(lambda: webapp.act("/api/task-add", {"p": a, "id": "WBS-2", "name": "x", "by": "x"}), "삭제됐어요")
    assert "삭제됐어요" in webapp.state({"p": a})["error"]
    assert webapp.act("/api/project/status", {"name": b, "status": "active", "by": "x", "p": a})["message"], "지운 프로젝트를 보던 중에도 다른 프로젝트 상태는 바꿀 수 있음"
    print("4) 삭제: 보관함 이동·묘비·목록·메일 분류·등록 해제 OK")

    # 5) 같은 이름으로 다시 만들기 → 진행중으로 새로 시작
    webapp.act("/api/project/create", {"name": a})
    assert projects()[a]["status"] == "active" and "다시 만듦" in pa.get("wbs", "프로젝트")[1]
    print("5) 지운 이름으로 다시 만들기 OK")

    # 6) 관리자 비밀번호가 있으면 삭제에 관리자 로그인이 필요
    webapp.act("/api/settings/admin", {"new": "관리비번1234"})
    expect_exit(lambda: webapp.act("/api/project/delete", {"name": b, "confirm": b, "by": "x"}), "관리자 로그인이 필요")
    tok = webapp.act("/api/admin/login", {"password": "관리비번1234"})["token"]
    assert "삭제했어요" in webapp.act("/api/project/delete", {"name": b, "confirm": b, "by": "x", "token": tok})["message"]
    print("6) 관리자 비밀번호가 있으면 관리자만 삭제 OK")

    # 7) 조회 전용이면 상태 바꾸기·삭제 모두 막음
    webapp.set_readonly({"on": True})
    expect_exit(lambda: webapp.act("/api/project/status", {"name": a, "status": "done", "by": "x"}), "조회 전용")
    expect_exit(lambda: webapp.act("/api/project/delete", {"name": a, "confirm": a, "by": "x", "token": tok}), "조회 전용")
    webapp.set_readonly({"on": False})
    print("7) 조회 전용에서는 막음 OK")

    sync_two_pcs()


# 8) 볼트 동기화: A 가 지운 프로젝트가 드라이브(휴지통)와 B(.삭제됨)에서도 지워지고, 되살아나지 않음
def pc(tmp, name):
    base = tmp / name
    (base / "vault").mkdir(parents=True)
    (base / "files").mkdir()
    return {"_base": str(base), "vault_dir": str(base / "vault"), "files_dir": str(base / "files"), "projects": {},
            "drive": {"vault_sync": True, "root_folder_id": "ROOT"}}


def sync_two_pcs():
    tmp = Path(tempfile.mkdtemp())
    try:
        fake = FakeDrive()
        drv = make_drive(fake, tmp)
        A, B = pc(tmp, "A"), pc(tmp, "B")
        core.create_project(A, "감마")
        pg = Project(Path(A["vault_dir"]), "감마")
        for i in range(15):   # 안전장치(한 번에 10건·30%)를 넘는 개수
            pg.put("tasks", f"WBS-{i}", {"type": "task", "id": f"WBS-{i}", "name": f"작업{i}", "status": "todo"}, "x\n")
        core.create_project(A, "델타")   # 함께 있는 다른 프로젝트는 그대로여야 함
        vs.sync(A, drv)
        vs.sync(B, drv)
        assert (Path(B["vault_dir"]) / "감마" / "tasks" / "WBS-3.md").exists()
        core.register_project(B, "감마")
        (Path(B["files_dir"]) / "감마" / "02_작업본").mkdir(parents=True)

        core.delete_project(A, "감마", "신은지", TODAY, "감마")
        ra = vs.sync(A, drv)
        assert not ra["delete_blocked"] and len(ra["project_deleted"]) == 15, ra
        live = [i for i in fake.items.values() if not i.get("trashed") and i["mimeType"] != "application/vnd.google-apps.folder"]
        assert not any(i["name"].startswith("WBS-") for i in live), "드라이브의 노트는 휴지통으로"
        rb = vs.sync(B, drv)
        assert not rb["delete_blocked"] and len(rb["project_deleted"]) == 15 and not rb["errors"], rb
        assert not (Path(B["vault_dir"]) / "감마" / "tasks" / "WBS-3.md").exists()
        assert list((Path(B["vault_dir"]) / ".삭제됨").glob("*/감마/tasks/WBS-3.md")), "B 에서는 .삭제됨 으로 옮겨 보관"
        assert "감마" not in [p["name"] for p in core.all_projects(B)] and "델타" in [p["name"] for p in core.all_projects(B)]
        cleaned = core.cleanup_deleted_projects(B)
        assert cleaned == ["감마"] and not (Path(B["files_dir"]) / "감마").exists() and "감마" not in B["projects"], cleaned
        assert "프로젝트 삭제" in (Path(B["vault_dir"]) / "감마" / "log.md").read_text(encoding="utf-8"), "변경 기록은 B 에도"
        for c in (A, B, A):   # 몇 번 더 돌려도 되살아나지 않음
            r = vs.sync(c, drv)
            assert not r["pushed"] or all(not x.startswith("감마/tasks") for x in r["pushed"]), r
        assert not (Path(A["vault_dir"]) / "감마" / "tasks" / "WBS-3.md").exists()
        print("8) 동기화: 지운 프로젝트가 드라이브·팀원 PC 에서도 정리되고 되살아나지 않음 OK")

        # 9) B 가 같은 이름으로 다시 만들면 A 에도 새 프로젝트로 전달
        core.create_project(B, "감마")
        Project(Path(B["vault_dir"]), "감마").put("tasks", "NEW-1", {"type": "task", "id": "NEW-1", "name": "새 작업", "status": "todo"}, "y\n")
        vs.sync(B, drv)
        r = vs.sync(A, drv)
        assert (Path(A["vault_dir"]) / "감마" / "tasks" / "NEW-1.md").exists() and not r["project_deleted"], r
        assert "감마" in [p["name"] for p in core.all_projects(A)]
        print("9) 지운 이름으로 다시 만들면 팀원에게도 새 프로젝트로 OK")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    try:
        main()
        print("모두 통과")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
