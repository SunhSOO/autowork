"""주간보고 서버 로그인·중계 시험 — 가짜 주간보고 서버와 임시 폴더만 씀 (회사 서버·실제 설정은 건드리지 않음).

    python tests/test_weekly_login.py
"""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

TMP = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "sample_data" / "config.yaml", TMP / "config.yaml")   # 예시 프로젝트(정수장A)가 든 시험용 설정
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.domain import core  # noqa: E402
from gailab_automation.domain.vault import Project  # noqa: E402
from gailab_automation.integrations import weekly  # noqa: E402
from gailab_automation.server import webapp  # noqa: E402

USER = {"id": 7, "username": "eunji", "name": "신은지", "role": "employee", "active": 1, "must_change": 0, "team": "AI개발팀", "rank": "선임", "position": "팀원"}
SEEN = []   # 가짜 서버가 받은 요청 (머리글 확인용)


class FakeWeekly(BaseHTTPRequestHandler):
    """주간보고 서버 흉내: /api/me · /api/login · /api/logout · 화면 파일 · 엑셀 내려받기."""

    def log_message(self, *a):
        pass

    def _out(self, code, body, ctype="application/json", extra=()):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in extra:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _logged_in(self):
        return "weeknote_session=GOOD" in (self.headers.get("Cookie") or "")

    def do_GET(self):
        SEEN.append(("GET", self.path, dict(self.headers)))
        if self.path == "/api/me":
            return self._out(200, {"user": USER if self._logged_in() else None, "setup_required": False, "week": "2026-10-19"})
        if self.path == "/":
            return self._out(200, b'<html><head><link rel="stylesheet" href="/static/style.css?v=1"></head><body><script type="module" src="/static/app.js?v=1"></script></body></html>', "text/html; charset=utf-8")
        if self.path.startswith("/static/app.js"):
            return self._out(200, b"async function api(p){return fetch('/api'+p)};const u=location.origin;const l='/static/gailab-logo.svg';const d=\"/api/downloads/x\";", "text/javascript")
        if self.path.startswith("/api/reporting/export"):
            if not self._logged_in():
                return self._out(401, {"detail": "로그인이 필요하거나 연결이 만료되었습니다."})
            return self._out(200, b"PK\x03\x04xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             [("Content-Disposition", "attachment; filename*=UTF-8''report.xlsx")])
        return self._out(404, {"detail": "없음"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        SEEN.append(("POST", self.path, dict(self.headers)))
        if self.headers.get("Origin"):
            return self._out(403, {"detail": "다른 사이트에서의 요청은 허용하지 않습니다."})
        if self.headers.get("X-Requested-With") != "Weeknote":
            return self._out(403, {"detail": "올바른 보고 사이트에서 요청해 주세요."})
        if self.path == "/api/login":
            if body.get("username") == "eunji" and body.get("password") == "pw1234":
                return self._out(200, {"ok": True}, extra=[("Set-Cookie", "weeknote_session=GOOD; HttpOnly; Max-Age=43200; Path=/; SameSite=strict")])
            return self._out(401, {"detail": "아이디 또는 비밀번호를 확인해 주세요."})
        if self.path == "/api/logout":
            return self._out(200, {"ok": True}, extra=[("Set-Cookie", 'weeknote_session=""; Max-Age=0; Path=/')])
        return self._out(404, {"detail": "없음"})

    def do_PUT(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        SEEN.append(("PUT", self.path, dict(self.headers)))
        return self._out(200, {"saved": self._logged_in()})


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def call(port, method, path, body=None, cookie="", origin=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    h = {"Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = cookie
    if origin:
        h["Origin"] = origin
    c.request(method, path, body=json.dumps(body).encode() if body is not None else None, headers=h)
    r = c.getresponse()
    data = r.read()
    out = (r.status, r.getheaders(), data)
    c.close()
    return out


def jbody(r):
    return json.loads(r[2].decode("utf-8"))


def main():
    fake = serve(FakeWeekly)
    app = serve(webapp.Handler)
    port = app.server_address[1]
    try:
        webapp._reload()
        # 1) 서버 주소가 없으면 로그인 없이 예전처럼
        assert not weekly.enabled(webapp.CFG)
        assert call(port, "GET", "/api/projects")[0] == 200
        assert jbody(call(port, "GET", "/api/auth/status")) == {"enabled": False, "user": None}
        print("1) 주간보고 서버를 정하지 않으면 로그인 없이 씀 OK")

        # 2) 서버 주소 저장 (닿는지 확인) → 이제 로그인이 필요
        webapp.CFG.setdefault("_base", str(TMP))
        bad = call(port, "POST", "/api/auth/server", {"url": f"http://127.0.0.1:{fake.server_address[1]}"}, origin="http://evil.example")
        assert bad[0] == 403, "다른 사이트는 서버 주소를 못 바꿈"
        r = call(port, "POST", "/api/auth/server", {"url": f"http://127.0.0.1:{fake.server_address[1]}/"}, origin=f"http://127.0.0.1:{port}")
        assert r[0] == 200 and weekly.enabled(webapp.CFG), r
        r = call(port, "GET", "/api/projects")
        assert r[0] == 401 and jbody(r)["login"], r
        assert call(port, "GET", "/dashboard?p=정수장A".replace("정수장A", "%EC%A0%95%EC%88%98%EC%9E%A5A"))[0] == 401
        st = jbody(call(port, "GET", "/api/auth/status"))
        assert st["enabled"] and st["user"] is None and st["reachable"]
        print("2) 서버 주소를 정하면 로그인 전에는 앱 기능을 막음 OK")

        # 3) 로그인: 비밀번호가 틀리면 그대로 실패, 맞으면 쿠키가 이 앱 주소로 전달됨
        r = call(port, "POST", "/wk/api/login", {"username": "eunji", "password": "x"})
        assert r[0] == 401 and "비밀번호" in jbody(r)["detail"]
        r = call(port, "POST", "/wk/api/login", {"username": "eunji", "password": "pw1234"}, origin=f"http://127.0.0.1:{port}")
        assert r[0] == 200, r
        cookie = [v for k, v in r[1] if k.lower() == "set-cookie"]
        assert cookie and cookie[0].startswith("weeknote_session=GOOD") and "HttpOnly" in cookie[0], cookie
        sent = [h for m, p, h in SEEN if p == "/api/login"][-1]
        assert "Origin" not in sent and sent.get("X-Requested-With") == "Weeknote", "브라우저 Origin 은 넘기지 않고 서버가 요구하는 머리글은 붙임"
        assert call(port, "POST", "/wk/api/login", {"username": "eunji", "password": "pw1234"}, origin="http://evil.example")[0] == 403
        print("3) 로그인 중계 (쿠키 전달 · 다른 사이트 차단) OK")

        # 4) 로그인한 뒤에는 앱 기능을 쓰고, 이력의 이름은 로그인한 계정 이름
        ck = "weeknote_session=GOOD; other=1"
        st = jbody(call(port, "GET", "/api/auth/status", cookie=ck))
        assert st["user"]["name"] == "신은지"
        assert call(port, "GET", "/api/projects", cookie=ck)[0] == 200
        r = call(port, "POST", "/api/project/create", {"name": "로그인시험"}, cookie=ck)
        assert r[0] == 200, r
        r = call(port, "POST", "/api/project/status", {"name": "로그인시험", "status": "paused", "by": "다른사람"}, cookie=ck)
        assert r[0] == 200, r
        meta, body = Project(Path(webapp.CFG["vault_dir"]), "로그인시험").get("wbs", "프로젝트")
        assert meta["by"] == "신은지" and "by 신은지" in body and "다른사람" not in body, body
        gets = [h for m, p, h in SEEN if p == "/api/me"]
        assert all("other=1" not in (h.get("Cookie") or "") for h in gets), "주간보고 로그인 쿠키만 서버로 보냄"
        print("4) 로그인 후 앱 사용 · 이력 이름은 로그인한 계정 OK")

        # 5) 주간보고 화면 파일은 경로를 /wk 아래로 바꿔 보여 줌 (서버 주소는 실제 주간보고 서버)
        r = call(port, "GET", "/wk/", cookie=ck)
        page = r[2].decode()
        assert 'href="/wk/static/style.css?v=1"' in page and 'src="/wk/static/app.js?v=1"' in page and ".sidebar,.topbar{display:none" in page, page
        js = call(port, "GET", "/wk/static/app.js?v=1", cookie=ck)[2].decode()
        assert "fetch('/wk/api'+p)" in js and "'/wk/static/gailab-logo.svg'" in js and '"/wk/api/downloads/x"' in js, js
        assert f'"http://127.0.0.1:{fake.server_address[1]}"' in js and "location.origin" not in js, js
        assert call(port, "GET", "/wk/../config/local_settings.yaml")[0] == 404 and call(port, "GET", "/wk/etc")[0] == 404
        print("5) 주간보고 화면 경로 바꾸기 · 그 밖의 경로 거부 OK")

        # 6) 내려받기(엑셀)·PUT 도 그대로 전달
        r = call(port, "GET", "/wk/api/reporting/export?week=2026-10-19&format=individual", cookie=ck)
        assert r[0] == 200 and r[2].startswith(b"PK") and any(k.lower() == "content-disposition" for k, _ in r[1]), r[:2]
        assert jbody(call(port, "PUT", "/wk/api/projects/1/report", {"sections": {}}, cookie=ck)) == {"saved": True}
        print("6) 엑셀 내려받기 · 저장(PUT) 중계 OK")

        # 7) 로그아웃하면 바로 다시 막힘 (확인 결과 기억을 버림)
        assert call(port, "POST", "/wk/api/logout", {}, cookie=ck)[0] == 200
        FakeWeekly._logged_in = lambda self: False   # 서버 쪽 세션도 끝남
        assert call(port, "GET", "/api/projects", cookie=ck)[0] == 401
        print("7) 로그아웃 뒤 다시 막음 OK")

        # 8) 서버가 꺼져 있으면 안내 (503)
        fake.shutdown()
        fake.server_close()
        weekly.forget()
        r = call(port, "GET", "/api/projects", cookie=ck)
        assert r[0] == 503 and jbody(r)["unreachable"] and "연결할 수 없어요" in jbody(r)["error"], r
        st = jbody(call(port, "GET", "/api/auth/status", cookie=ck))
        assert st["reachable"] is False and st["error"]
        print("8) 주간보고 서버에 닿지 않으면 안내 OK")
    finally:
        app.shutdown()


if __name__ == "__main__":
    try:
        main()
        print("모두 통과")
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
