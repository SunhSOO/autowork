"""조회 전용과 충돌 사본 감지 시험 (임시 폴더에서만 동작, 실제 설정은 건드리지 않음).

    python tests/test_readonly_conflicts.py
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 실제 config.yaml / local_settings.yaml 대신 임시 폴더의 복사본을 쓰도록 먼저 지정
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


def main():
    webapp._reload()
    assert Path(webapp.CFG["_base"]) == TMP, "임시 폴더 설정을 읽어야 함"
    vault = Path(webapp.CFG["vault_dir"])
    (vault / "정수장A" / "decisions").mkdir(parents=True)
    (vault / "정수장A" / "log.md").write_text("# 기록\n", encoding="utf-8")
    (vault / "정수장A" / "decisions" / "납기.md").write_text("납기", encoding="utf-8")

    # 1) 충돌 사본 감지 (동기화가 만드는 '(충돌한 사본)' 과 드라이브가 만드는 이름 모양)
    assert core.vault_conflicts(webapp.CFG) == [] and webapp._vault_info()["conflicts"] == []
    (vault / "정수장A" / "decisions" / "납기 (충돌한 사본).md").write_text("충돌", encoding="utf-8")
    (vault / "정수장A" / "decisions" / "납기 (1).md").write_text("충돌", encoding="utf-8")
    (vault / "정수장A" / "log conflict copy.md").write_text("충돌", encoding="utf-8")
    (vault / "정수장A" / "decisions" / "WBS-2.1.md").write_text("정상", encoding="utf-8")
    found = core.vault_conflicts(webapp.CFG)
    assert sorted(found) == ["정수장A/decisions/납기 (1).md", "정수장A/decisions/납기 (충돌한 사본).md", "정수장A/log conflict copy.md"], found
    print("1) 충돌 사본 감지 OK:", len(found), "개")

    # 2) 조회 전용 켜기: 볼트를 바꾸는 요청은 막고, 설정 화면은 계속 쓸 수 있음
    r = webapp.set_readonly({"on": True})
    assert core.vault_readonly(webapp.CFG) and webapp._vault_info()["readonly"] and "조회 전용" in r["message"]
    for path in sorted(webapp.VAULT_WRITES):
        expect_exit(lambda path=path: webapp.act(path, {}), "조회 전용")
    expect_exit(lambda: core.require_writable(webapp.CFG), "조회 전용")
    assert webapp.act("/api/settings/readonly", {"on": True})["message"], "설정 화면은 계속 쓸 수 있어야 함"
    print("2) 조회 전용 차단 OK:", len(webapp.VAULT_WRITES), "개 요청")

    # 3) 끄면 다시 쓸 수 있음
    webapp.set_readonly({"on": False})
    assert not core.vault_readonly(webapp.CFG) and "vault_readonly" not in settings.load(TMP)
    core.require_writable(webapp.CFG)
    print("3) 조회 전용 해제 OK")
    print("✔ 모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
