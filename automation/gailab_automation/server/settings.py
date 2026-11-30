"""화면에서 입력한 연결 설정 저장소 (local_settings.yaml).

- config.yaml은 기본 설정(주석 포함)으로 그대로 두고, 화면에서 바꾼 값만 local_settings.yaml에 저장합니다.
- 불러올 때 config.yaml 위에 덮어씁니다.
- 토큰·API 키는 secrets 항목에 저장되고, 실행 시 환경변수로 등록됩니다.
- local_settings.yaml은 .gitignore에 포함되어 저장소에 올라가지 않습니다. 다른 사람에게 공유하지 마세요.
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml

# 화면에서 저장한 값의 파일 이름 (config.yaml 과 같은 폴더, git 에는 올리지 않음).
FILE = "local_settings.yaml"
# 비밀값(토큰·키·비밀번호)으로 다루는 환경변수 이름. 화면에는 끝 4자리만 보여 준다.
SECRET_KEYS = ("GITHUB_TOKEN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "HIWORKS_PASSWORD")


# 설정·비밀 파일(local_settings.yaml · credentials.json · token.json · 동기화 기록)을 두는 폴더.
# 프로젝트 폴더에 config/config.yaml 이 있으면 config/ 를, 아니면(시험용 임시 폴더 등) base 자체를 쓴다.
def config_dir(base: str | Path) -> Path:
    base = Path(base)
    return base / "config" if (base / "config" / "config.yaml").is_file() and not (base / "config.yaml").is_file() else base


def path_of(base: str | Path) -> Path:
    return config_dir(base) / FILE


# 저장된 설정을 dict 로 읽는다. 파일이 없으면 {}.
def load(base) -> dict:
    p = path_of(base)
    if not p.exists():
        return {}
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


# 설정 전체를 덮어쓴다 (머리말 주석 포함). 부분 수정은 update 를 쓴다.
def save(base, data: dict) -> None:
    head = "# 화면(연결 설정)에서 저장한 값입니다. 토큰이 들어 있으니 다른 사람과 공유하지 마세요.\n"
    path_of(base).write_text(head + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


# 일부 항목만 바꿔 저장한다. 예: update(base, {'drive': {'vault_sync': True}}) → drive.vault_sync 만 바뀌고 나머지는 유지.
def update(base, patch: dict) -> dict:
    data = load(base)
    merge(data, patch)
    # 빈 문자열 비밀값은 '변경 없음'으로 취급하지 않고 삭제 요청으로만 처리 (None)
    sec = data.get("secrets") or {}
    data["secrets"] = {k: v for k, v in sec.items() if v}
    save(base, data)
    return data


# 프로젝트 등록 하나를 지운다 (update 는 합치기만 해서 항목을 지울 수 없음). 지웠으면 True.
def remove_project(base, name: str) -> bool:
    data = load(base)
    projects = data.get("projects") or {}
    if name not in projects:
        return False
    projects.pop(name)
    data["projects"] = projects
    save(base, data)
    return True


# src 를 dst 에 깊게 합친다 (dict 는 안쪽까지 합치고, 그 외 값은 덮어씀).
def merge(dst: dict, src: dict) -> dict:
    for k, v in (src or {}).items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            merge(dst[k], v)
        else:
            dst[k] = v
    return dst


# load_config 가 부른다: 화면 설정을 config 위에 덮고, 비밀값은 환경변수로 올려 다른 모듈이 os.getenv 로 쓰게 한다.
# _secrets/_secret_hint 는 화면 표시용 (값 자체는 화면으로 보내지 않음).
def apply(cfg: dict) -> dict:
    """config.yaml 설정 위에 local_settings.yaml을 덮어쓰고, 비밀값을 환경변수로 등록."""
    data = load(cfg["_base"])
    secrets = data.pop("secrets", {}) or {}
    merge(cfg, data)
    for k in SECRET_KEYS:
        if secrets.get(k):
            os.environ[k] = secrets[k]
    cfg["_secrets"] = {k: bool(secrets.get(k) or os.getenv(k)) for k in SECRET_KEYS}
    cfg["_secret_hint"] = {k: ("…" + (secrets.get(k) or os.getenv(k) or "")[-4:]) if (secrets.get(k) or os.getenv(k)) else ""
                           for k in SECRET_KEYS}
    return cfg
