"""화면 데이터(state)·연결 설정 데이터의 군더더기 정리 시험 — 같은 점검을 두 번 하지 않는지, 필요한 값은 남아 있는지 (임시 폴더에서만 동작).

    python tests/test_state_payload.py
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
shutil.copytree(ROOT / "sample_data", TMP / "sample_data")
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.server import webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    load_sample(webapp)

    # 1) 화면이 읽지 않던 sources 는 없고, 필요한 값(볼트·동기화)은 그대로
    st = webapp.state({"p": "정수장A"})
    assert "sources" not in st
    assert "vault" in st and "sync" in st and st["records"] and "task_drafts" not in st, list(st)
    print("1) state: sources 제거, 필요한 값 유지 OK")

    # 2) 연결 설정 데이터에는 볼트 점검·동기화 상태가 없다 (state 와 중복이었음)
    se = webapp.settings_view({"p": "정수장A"})
    assert "vault" not in se and "sync" not in se and "admin" in se
    print("2) settings_view: 중복 항목 제거 OK")

    # 3) 화면을 한 번 새로 불러올 때(state + settings) 볼트 점검과 동기화 계산은 한 번만
    calls = {"vault": 0, "sync": 0}
    ov, os_ = webapp._vault_info, webapp.sync_view
    webapp._vault_info = lambda: (calls.__setitem__("vault", calls["vault"] + 1), ov())[1]
    webapp.sync_view = lambda: (calls.__setitem__("sync", calls["sync"] + 1), os_())[1]
    try:
        webapp.state({"p": "정수장A"})
        webapp.settings_view({"p": "정수장A"})
    finally:
        webapp._vault_info, webapp.sync_view = ov, os_
    assert calls == {"vault": 1, "sync": 1}, calls
    print("3) 한 번 불러올 때 볼트 점검·동기화 계산 1회 OK")

    # 4) 프로젝트가 없거나 폴더가 비어도 연결 설정 화면이 읽는 vault·sync 는 들어 있다
    webapp.CFG["projects"] = {}
    empty = webapp.state({})
    assert empty["empty"] and "vault" in empty and "sync" in empty, empty
    webapp.CFG["projects"] = {"정수장A": {}}
    gone = webapp.state({"p": "정수장A"})
    shutil.rmtree(Path(webapp.CFG["vault_dir"]) / "정수장A")
    gone = webapp.state({"p": "정수장A"})
    assert gone["empty"] and "vault" in gone and "sync" in gone, gone
    print("4) 빈 상태에서도 vault·sync 유지 OK")
    print("모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
