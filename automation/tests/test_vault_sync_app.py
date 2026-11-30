"""볼트 동기화가 앱(webapp)에 제대로 붙었는지 시험 — 가짜 드라이브, 임시 폴더.

    python tests/test_vault_sync_app.py
"""
import datetime as dt
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

TMP = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "sample_data" / "config.yaml", TMP / "config.yaml")   # 예시 프로젝트(정수장A)가 든 시험용 설정
shutil.copytree(ROOT / "sample_data", TMP / "sample_data")
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.domain import core
from gailab_automation.integrations import drive, vault_sync
from gailab_automation.server import settings, webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402
from test_vault_sync import FakeDrive, make_drive  # noqa: E402


def wait(pred, sec=5):
    for _ in range(int(sec / 0.05)):
        if pred():
            return True
        time.sleep(0.05)
    return False


def expect_exit(fn, contains):
    try:
        fn()
    except SystemExit as e:
        assert contains in str(e), e
        return
    raise AssertionError("SystemExit 가 나야 함")


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    load_sample(webapp)
    fake = FakeDrive()
    drive.Drive = lambda cfg: make_drive(fake, TMP)      # vault_sync 가 Drive(cfg) 로 만드는 것을 가짜로
    (TMP / "token.json").write_text("{}")
    settings.update(TMP, {"drive": {"enabled": True, "root_folder_id": "ROOT"}})
    webapp._reload()

    # 1) 꺼져 있으면 아무 일도 안 함
    assert webapp.state({"p": "정수장A"})["sync"]["on"] is False
    webapp.act("/api/task-dates", {"p": "정수장A", "id": "WBS-3.1", "due": "2026-10-25", "by": "화면"})
    time.sleep(0.3)
    assert fake.writes == 0
    print("1) 꺼짐 → 동기화 안 함 OK")

    # 2) 켜면 지금 한 번 맞춰짐 (전체 올림)
    r = webapp.set_vault_sync({"on": True})
    assert "켰어요" in r["message"]
    assert wait(lambda: webapp.SYNC["status"] in ("done", "error") and webapp.SYNC["pushed"] > 0), webapp.SYNC
    assert webapp.SYNC["status"] == "done", webapp.SYNC
    print("2) 켜기 → 첫 동기화 OK:", webapp.SYNC["message"])

    # 3) 변경(기간 수정) 뒤 자동으로 그 노트만 올라감
    n0 = fake.writes
    webapp.act("/api/task-dates", {"p": "정수장A", "id": "WBS-3.1", "due": "2026-11-03", "by": "화면"})
    assert wait(lambda: fake.writes > n0 and webapp.SYNC["status"] == "done" and not webapp._SYNC_GATE.locked()), (fake.writes, webapp.SYNC)
    assert "2026-11-03" in fake.remote_text("정수장A/tasks/WBS-3.1.md")
    assert fake.writes - n0 <= 3, "바뀐 노트(작업 노트·log.md)만 올라가야 함"
    s = webapp.state({"p": "정수장A"})["sync"]
    assert s["on"] and s["pending"] == 0 and not s["blocked"], s
    print("3) 변경 후 자동 올리기 OK (쓰기", fake.writes - n0, "건)")

    # 4) '지금 동기화' API: 락 밖에서 실행돼도 막히지 않고 결과를 돌려줌
    r = webapp.vault_sync_now({})
    assert "바뀐 내용 없음" in r["message"], r
    print("4) 지금 동기화 OK:", r["message"])

    # 5) 조회 전용이면 동기화하지 않음
    settings.update(TMP, {"vault_readonly": True, "drive": {"vault_sync": True}})
    webapp._reload()
    assert "조회 전용" in webapp.state({"p": "정수장A"})["sync"]["blocked"]
    n0 = fake.writes
    webapp.sync_run()
    assert fake.writes == n0
    d = settings.load(TMP)
    d.pop("vault_readonly")
    settings.save(TMP, d)
    webapp._reload()
    print("5) 조회 전용 → 동기화 안 함 OK")

    # 6) 진행 중에 변경이 또 생기면 끝난 뒤 한 번 더 (놓치지 않음)
    calls = []
    orig = vault_sync.sync

    def slow(cfg, drive=None, lock=None):
        calls.append(1)
        time.sleep(0.4)
        return orig(cfg, drive, lock)

    vault_sync.sync = slow
    t = __import__("threading").Thread(target=webapp.sync_run)
    t.start()
    time.sleep(0.1)
    webapp.sync_run()          # 실행 중 → 대기열에만 넣고 돌아옴
    t.join()
    vault_sync.sync = orig
    assert len(calls) == 2, calls
    print("6) 실행 중 요청은 끝난 뒤 한 번 더 OK")
    print("모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
