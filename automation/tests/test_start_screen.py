"""시작 화면(새 프로젝트 만들기 / 기존 프로젝트 들어가기) 시험 — 임시 폴더에서만 동작, 실제 설정은 건드리지 않음.

    python tests/test_start_screen.py
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "sample_data" / "config.yaml", TMP / "config.yaml")   # 예시 프로젝트(정수장A)가 든 시험용 설정
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.domain import core
from gailab_automation.server import settings, webapp  # noqa: E402


def expect_exit(fn, contains):
    try:
        fn()
    except SystemExit as e:
        assert contains in str(e), f"메시지에 '{contains}' 없음: {e}"
        return
    raise AssertionError(f"SystemExit 가 나야 함 ({contains})")


def names():
    return [p["name"] for p in core.all_projects(webapp.CFG)]


def main():
    webapp._reload()
    cfg = webapp.CFG
    assert Path(cfg["_base"]) == TMP

    # 1) 처음에는 만든 프로젝트가 없음 (config.yaml 에 적힌 예시 프로젝트도 볼트 폴더가 없으면 안 보임)
    assert names() == [], names()
    print("1) 처음에는 목록이 비어 있음 OK")

    # 2) 새 프로젝트 만들기: 볼트 폴더 + 이 PC 설정에 등록
    n = core.create_project(cfg, "  정수장B 운영 고도화  ")
    assert n == "정수장B 운영 고도화"
    root = Path(cfg["vault_dir"]) / n
    assert (root / "log.md").exists() and (root / "decisions").is_dir() and (root / "tasks").is_dir()
    files_root = Path(cfg["files_dir"]) / n
    assert [d.name for d in sorted(files_root.iterdir())] == ["01_수신원본", "02_작업본", "03_제출본"], "files/프로젝트/ 폴더도 만들어져야 함"
    assert not core.project_files_present(cfg, core.project(cfg, n)), "빈 폴더는 '파일 있음'으로 치지 않음 (드라이브 자동 가져오기에 영향 없음)"
    assert settings.load(TMP)["projects"][n]["keywords"] == [n]
    assert n in cfg["projects"]
    assert names() == [n]
    assert core.classify(cfg, f"[{n}] 일정 공유드립니다") == n, "새 프로젝트 이름으로 메일이 분류돼야 함"
    print("2) 새 프로젝트 만들기 OK:", n)

    # 3) 이름 검사
    for bad, why in [("", "입력"), ("   ", "입력"), ("a/b", "쓸 수 없어요"), ("a:b", "쓸 수 없어요"),
                     ("a" + chr(92) + "b", "쓸 수 없어요"), ("x" * 61, "60자"), (".숨김", "쓸 수 없어요"), ("끝점.", "쓸 수 없어요")]:
        expect_exit(lambda b=bad: core.create_project(cfg, b), why)
    core.create_project(cfg, "Alpha")
    expect_exit(lambda: core.create_project(cfg, "alpha"), "이미 있어요")
    expect_exit(lambda: core.create_project(cfg, n), "이미 있어요")
    assert sorted(names()) == sorted([n, "Alpha"])
    print("3) 이름 검사·중복 막기 OK")

    # 4) 새 프로젝트의 대시보드(현황)가 비어 있어도 오류 없이 열림
    s = webapp.state({"p": n})
    assert s["project"] == n and not s.get("error") and s["tasks"] == [], {k: s.get(k) for k in ("project", "error")}
    print("4) 새 프로젝트 현황 화면 OK (작업 0건)")

    # 5) 기존 프로젝트 들어가기: 공유 볼트에 팀원이 만든 프로젝트(이 PC 설정에는 없음)도 목록에 보이고, 들어가면 등록됨
    mate = Path(cfg["vault_dir"]) / "팀원이만든프로젝트"
    (mate / "decisions").mkdir(parents=True)
    (mate / "log.md").write_text("# 기록\n", encoding="utf-8")
    assert "팀원이만든프로젝트" in names() and "팀원이만든프로젝트" not in cfg["projects"]
    assert not (Path(cfg["files_dir"]) / "팀원이만든프로젝트").exists()
    assert core.enter_project(cfg, "팀원이만든프로젝트") == "팀원이만든프로젝트"
    assert (Path(cfg["files_dir"]) / "팀원이만든프로젝트" / "03_제출본").is_dir(), "들어가면 이 PC에도 파일 폴더가 생겨야 함"
    webapp._reload()
    assert "팀원이만든프로젝트" in webapp.CFG["projects"], "다시 읽어도 등록되어 있어야 함"
    assert core.classify(webapp.CFG, "팀원이만든프로젝트 관련 메일") == "팀원이만든프로젝트"
    expect_exit(lambda: core.enter_project(webapp.CFG, "없는프로젝트"), "찾을 수 없어요")
    print("5) 기존(공유 볼트) 프로젝트 들어가기 OK")

    # 6) 목록은 최근에 바뀐 것이 위, 폴더가 아닌 것·점으로 시작하는 폴더는 제외
    (Path(webapp.CFG["vault_dir"]) / ".git").mkdir()
    (Path(webapp.CFG["vault_dir"]) / "메모.txt").write_text("x", encoding="utf-8")
    (Path(webapp.CFG["vault_dir"]) / "그냥폴더").mkdir()
    os.utime(mate / "log.md", (1, 1))
    got = names()
    assert got[-1] == "팀원이만든프로젝트" and ".git" not in got and "그냥폴더" not in got and "메모.txt" not in got, got
    print("6) 목록 정렬·제외 OK:", got)

    # 7) 조회 전용에서는 새로 만들 수 없지만 들어가는 건 됨
    settings.update(TMP, {"vault_readonly": True})
    webapp._reload()
    expect_exit(lambda: core.create_project(webapp.CFG, "새프로젝트"), "조회 전용")
    expect_exit(lambda: webapp.act("/api/project/create", {"name": "새프로젝트"}), "조회 전용")
    assert core.enter_project(webapp.CFG, "Alpha") == "Alpha"
    assert not (Path(webapp.CFG["vault_dir"]) / "새프로젝트").exists()
    assert not (Path(webapp.CFG["files_dir"]) / "새프로젝트").exists(), "막힌 요청은 파일 폴더도 만들면 안 됨"
    d = settings.load(TMP)
    d.pop("vault_readonly", None)
    settings.save(TMP, d)
    webapp._reload()
    print("7) 조회 전용 OK")

    # 8) API 경로 (화면이 부르는 것)
    r = webapp.act("/api/project/create", {"name": "화면에서만든"})
    assert r["name"] == "화면에서만든" and "만들었어요" in r["message"]
    assert webapp.act("/api/project/enter", {"name": "화면에서만든"}) == {"name": "화면에서만든"}
    print("8) 화면 API OK")

    print("✔ 모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
