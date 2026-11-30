"""관리자 비밀번호와 로그인 세션 (팀 기여도 화면용).

- 비밀번호는 원문을 저장하지 않고 PBKDF2 해시(솔트 포함)로 이 PC 의 local_settings.yaml 에만 저장한다 (공유·커밋 대상 아님).
- 로그인하면 임시 토큰을 주고, 서버가 요청마다 토큰을 확인한다 (화면에서 숨기기만 하는 방식이 아님). 토큰은 메모리에만 있어 앱을 다시 켜면 사라진다.
- 한계: 이 PC 의 앱을 보호할 뿐이다. 팀원이 자기 PC 에서 자기 비밀번호를 정해 쓸 수 있고, GitHub 자료는 GitHub 에서 직접 볼 수 있다.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time

from . import settings as local_settings

ITERATIONS = 200_000   # 해시 반복 횟수. 올리면 더 안전하지만 로그인이 느려지고, 이미 저장된 비밀번호는 저장된 횟수로 검사한다.
MIN_LEN = 4
SESSION_SEC = 30 * 60   # 마지막 사용 후 이 시간이 지나면 다시 로그인 (사용할 때마다 연장)
MAX_FAILS, FAIL_WINDOW, LOCK_SEC = 5, 300, 60   # 5분 안에 5번 틀리면 60초 동안 로그인 막음 (무작위 대입 방지)

_sessions: dict[str, float] = {}   # 토큰 → 만료 시각
_fails: list[float] = []           # 최근 실패 시각


def _hash(password: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations).hex()


def is_set(base) -> bool:
    """관리자 비밀번호가 정해져 있는지."""
    return bool((local_settings.load(base).get("admin") or {}).get("hash"))


def set_password(base, password: str) -> None:
    """비밀번호를 정하거나 바꾼다. 바꾸면 기존 로그인 세션은 모두 끊는다."""
    if len(password or "") < MIN_LEN:
        raise SystemExit(f"관리자 비밀번호는 {MIN_LEN}자 이상으로 정해 주세요.")
    salt = os.urandom(16)
    local_settings.update(base, {"admin": {"salt": salt.hex(), "hash": _hash(password, salt, ITERATIONS), "iters": ITERATIONS}})
    _sessions.clear()


def verify(base, password: str) -> bool:
    """비밀번호가 맞는지 (시도 횟수 제한 없음 — 로그인은 login 을 쓴다)."""
    a = local_settings.load(base).get("admin") or {}
    if not a.get("hash"):
        return False
    got = _hash(password or "", bytes.fromhex(a["salt"]), int(a.get("iters") or ITERATIONS))
    return hmac.compare_digest(got, a["hash"])   # 시간 차이로 비밀번호를 짐작하지 못하게 상수 시간 비교


def login(base, password: str) -> str:
    """비밀번호가 맞으면 임시 토큰을 돌려준다. 틀리면 SystemExit (연속으로 틀리면 잠시 막음)."""
    if not is_set(base):
        raise SystemExit("관리자 비밀번호가 아직 없어요. 연결 설정 → 팀 기여도(관리자)에서 먼저 정해 주세요.")
    now = time.time()
    _fails[:] = [t for t in _fails if now - t < FAIL_WINDOW]
    if len(_fails) >= MAX_FAILS and now - _fails[-1] < LOCK_SEC:
        raise SystemExit(f"비밀번호를 여러 번 틀려서 잠시 막았어요. {int(LOCK_SEC - (now - _fails[-1])) + 1}초 뒤에 다시 해 주세요.")
    if not verify(base, password):
        _fails.append(now)
        raise SystemExit("비밀번호가 맞지 않아요.")
    _fails.clear()
    token = secrets.token_urlsafe(24)
    _sessions[token] = now + SESSION_SEC
    return token


def check(token) -> bool:
    """유효한 로그인 토큰인가. 쓸 때마다 만료 시각을 연장한다."""
    now = time.time()
    for t in [t for t, exp in _sessions.items() if exp < now]:
        _sessions.pop(t, None)
    if token and token in _sessions:
        _sessions[token] = now + SESSION_SEC
        return True
    return False


def require(token) -> None:
    """관리자 전용 기능의 맨 앞에서 부른다."""
    if not check(token):
        raise SystemExit("관리자 로그인이 필요해요. (시간이 지나 로그인이 풀렸을 수 있어요)")
