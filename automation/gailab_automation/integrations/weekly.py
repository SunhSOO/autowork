"""지아이랩 주간보고 서버 연동 — 로그인·회원가입과 주간보고 화면을 회사 주간보고 서버와 같이 쓴다.

- 계정·주간보고 데이터는 회사 주간보고 서버(설정 weekly.url, 예: http://192.168.0.115:18765)에만 있다.
  이 앱은 따로 계정을 만들지 않고, 브라우저 요청을 그 서버로 대신 보내 준다(중계, /wk/... 경로).
- 로그인 쿠키(weeknote_session)는 주간보고 서버가 만들고, 이 앱 주소(127.0.0.1:8765)에 저장된다.
  이 앱은 쿠키를 그대로 전달만 하고 저장·기록하지 않는다. 로그인한 사람은 서버의 /api/me 로 확인한다.
- 주간보고 화면(서버의 index.html·app.js)은 서버에서 받아 경로만 /wk/ 아래로 바꿔 보여 준다.
  그래서 서버를 새 버전으로 올리면 화면도 같이 새 버전이 된다.
- weekly.url 이 비어 있으면 로그인 없이 예전처럼 쓴다 (시험·혼자 쓰는 PC).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.request
from http.cookies import SimpleCookie

COOKIE = "weeknote_session"
PREFIX = "/wk"
TIMEOUT = 30
ME_TTL = 60          # 로그인 확인 결과를 이만큼(초) 기억해 요청마다 서버에 묻지 않는다
_ME: dict[str, tuple[float, dict | None]] = {}
_ME_LOCK = threading.Lock()

# 주간보고 화면 위에 덧씌우는 스타일: 업무자동화 왼쪽 메뉴가 대신하므로 주간보고 자체의 왼쪽 메뉴·윗줄은 숨긴다.
EMBED_CSS = (".sidebar,.topbar{display:none!important}.main{margin-left:0!important}"
             ".content{padding:26px 32px 60px!important;max-width:none!important}body{background:#f7f7f9}")


class Unreachable(Exception):
    """주간보고 서버에 연결할 수 없음."""


def base_url(cfg: dict) -> str:
    return str((cfg.get("weekly") or {}).get("url") or "").strip().rstrip("/")


def enabled(cfg: dict) -> bool:
    return bool(base_url(cfg))


# 브라우저 쿠키 머리글에서 주간보고 로그인 쿠키 값만 꺼낸다 (다른 쿠키는 서버로 보내지 않음).
def session_token(cookie_header: str | None) -> str:
    if not cookie_header:
        return ""
    c = SimpleCookie()
    try:
        c.load(cookie_header)
    except Exception:  # noqa: BLE001 — 이상한 쿠키는 없는 것으로
        return ""
    return c[COOKIE].value if COOKIE in c else ""


def _key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def forget(token: str = "") -> None:
    """로그인 확인 기억을 지운다 (로그아웃·비밀번호 변경 뒤). token 이 없으면 전부."""
    with _ME_LOCK:
        if token:
            _ME.pop(_key(token), None)
        else:
            _ME.clear()


# 로그인한 사람(주간보고 서버의 /api/me 'user'). 로그인 안 했으면 None, 서버에 못 닿으면 Unreachable.
def current_user(cfg: dict, cookie_header: str | None) -> dict | None:
    token = session_token(cookie_header)
    if not token:
        return None
    k, now = _key(token), time.time()
    with _ME_LOCK:
        hit = _ME.get(k)
        if hit and hit[0] > now:
            return hit[1]
    status, _, body = request(cfg, "GET", "/api/me", cookie=token)
    user = None
    if status == 200:
        try:
            user = json.loads(body.decode("utf-8")).get("user")
        except (ValueError, AttributeError):
            user = None
    with _ME_LOCK:
        _ME[k] = (now + ME_TTL, user)
        if len(_ME) > 500:   # 오래된 기억 정리
            for kk in [kk for kk, (t, _) in _ME.items() if t <= now]:
                _ME.pop(kk, None)
    return user


# 주간보고 서버로 요청을 보낸다. 반환: (상태 코드, [(머리글, 값)], 본문). 서버에 못 닿으면 Unreachable.
# 브라우저의 Origin 은 보내지 않는다 (서버는 자기 주소와 다른 Origin 을 막으므로). 다른 사이트 요청은 앱 쪽에서 먼저 막는다.
def request(cfg: dict, method: str, path: str, body: bytes | None = None, cookie: str = "",
            content_type: str = "", query: str = "") -> tuple[int, list[tuple[str, str]], bytes]:
    url = base_url(cfg) + path + (("?" + query) if query else "")
    headers = {"X-Requested-With": "Weeknote", "Accept": "*/*"}
    if cookie:
        headers["Cookie"] = f"{COOKIE}={cookie}"
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=body if method not in ("GET", "HEAD") else None, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status, list(r.headers.items()), r.read()
    except urllib.error.HTTPError as e:
        return e.code, list(e.headers.items()) if e.headers else [], e.read() or b""
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Unreachable(f"주간보고 서버({base_url(cfg)})에 연결할 수 없어요. 회사 네트워크에 연결돼 있는지, 연결 설정의 주간보고 서버 주소가 맞는지 확인하세요. ({e})") from e


# 서버의 화면 파일 안의 '/api', '/static' 경로를 '/wk/api', '/wk/static' 으로 바꾼다.
# 예: fetch('/api'+path → fetch('/wk/api'+path,  src="/static/app.js" → src="/wk/static/app.js"
_PATHS = re.compile(r"""(['"`])/(api|static)(?=[/'"`?])""")


def rewrite(cfg: dict, path: str, content_type: str, body: bytes) -> bytes:
    if not (path == "/" or path.endswith((".js", ".mjs", ".html", ".css"))) and "html" not in content_type:
        return body
    text = body.decode("utf-8", "replace")
    text = _PATHS.sub(lambda m: f"{m.group(1)}{PREFIX}/{m.group(2)}", text)
    if path.endswith((".js", ".mjs")):
        # 연결 안내에 보여 주는 '보고 서버 주소'는 이 앱 주소가 아니라 실제 주간보고 서버 주소여야 한다
        text = text.replace("location.origin", json.dumps(base_url(cfg)))
    if path == "/" or "html" in content_type:
        text = text.replace("</head>", f"<style>{EMBED_CSS}</style></head>", 1)
    return text.encode("utf-8")


# 중계 응답에 넘겨줄 머리글 (보안 머리글은 앱이 따로 붙인다).
PASS_HEADERS = {"content-type", "content-disposition", "set-cookie", "x-connection-id", "cache-control", "last-modified", "etag"}


def passable(headers: list[tuple[str, str]]) -> list[tuple[str, str]]:
    return [(k, v) for k, v in headers if k.lower() in PASS_HEADERS]
