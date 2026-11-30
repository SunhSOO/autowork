"""설정 파일 위치 시험 — 프로젝트 폴더의 config/ 에 설정·비밀 파일을 모아 두는 구조에서, 기준 폴더(vault·files 위치)와 각 파일 위치가 맞는지.
예전 구조(설정이 프로젝트 폴더 바로 아래)도 그대로 동작해야 한다 (시험용 임시 폴더가 이 구조).

    python tests/test_config_layout.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gailab_automation.domain import core  # noqa: E402
from gailab_automation.integrations import vault_sync  # noqa: E402
from gailab_automation.server import settings  # noqa: E402


def main():
    # 1) 새 구조: <프로젝트>/config/config.yaml → 기준 폴더는 프로젝트 폴더 (./vault, ./files 는 거기서 시작), 설정·비밀 파일은 config/
    proj = Path(tempfile.mkdtemp())
    (proj / "config").mkdir()
    shutil.copy(ROOT / "config" / "config.yaml", proj / "config" / "config.yaml")
    cfg = core.load_config(proj / "config" / "config.yaml")
    assert Path(cfg["_base"]) == proj and Path(cfg["vault_dir"]) == (proj / "vault").resolve() and Path(cfg["files_dir"]) == (proj / "files").resolve()
    assert settings.config_dir(proj) == proj / "config" and settings.path_of(proj) == proj / "config" / "local_settings.yaml"
    settings.update(proj, {"mail": {"user": "a@b.c"}})
    assert (proj / "config" / "local_settings.yaml").is_file() and not (proj / "local_settings.yaml").exists(), "화면에서 저장한 설정은 config/ 에"
    assert vault_sync._state_path(core.load_config(proj / "config" / "config.yaml")) == proj / "config" / vault_sync.STATE_FILE
    cfg = core.load_config(proj / "config" / "config.yaml")
    cfg["drive"] = {"enabled": True, "root_folder_id": "X"}
    assert not core.drive_ready(cfg)
    (proj / "config" / "token.json").write_text("{}", encoding="utf-8")
    assert core.drive_ready(cfg), "구글 로그인 확인은 config/token.json"
    print("1) 새 구조(config/) OK")

    # 2) 예전 구조: 설정이 프로젝트 폴더 바로 아래 (시험용 임시 폴더) → 그 폴더 자체가 기준이자 설정 폴더
    old = Path(tempfile.mkdtemp())
    shutil.copy(ROOT / "config" / "config.yaml", old / "config.yaml")
    cfg = core.load_config(old / "config.yaml")
    assert Path(cfg["_base"]) == old and settings.config_dir(old) == old and settings.path_of(old) == old / "local_settings.yaml"
    print("2) 예전 구조 OK")


main()
print("ALL OK")
