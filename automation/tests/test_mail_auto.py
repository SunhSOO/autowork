"""하이웍스 메일 자동 가져오기 시험 — 연결만 하면 기본으로 켜짐(화면에 켜고 끄는 버튼·가져오기 버튼 없음), 1회 실행(저장·결과·알림용 횟수),
연속 실패 시 멈춤, 조회 전용, 반복 스레드, 화면에서 버튼이 사라졌는지 (임시 폴더에서만 동작).
실제 하이웍스에는 접속하지 않고 core.fetch_mail 을 가짜로 바꿔서 시험한다.

    python tests/test_mail_auto.py
"""
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "sample_data" / "config.yaml", TMP / "config.yaml")   # 예시 프로젝트(정수장A)가 든 시험용 설정
shutil.copytree(ROOT / "sample_data", TMP / "sample_data")
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.domain import core  # noqa: E402
from gailab_automation.server import settings as ls, webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402

CRLF = chr(13) + chr(10)


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    p = load_sample(webapp)
    A = webapp.MAIL_AUTO

    # 1) 다음 실행 시각 계산
    assert webapp.mail_due(None, 10, 1000.0) and not webapp.mail_due(1000.0, 10, 1000.0 + 9 * 60) and webapp.mail_due(1000.0, 10, 1000.0 + 10 * 60)
    print("1) 실행 시각 계산 OK")

    # 2) 기본 켜짐: 메일이 연결(아이디·비밀번호)돼 있으면 따로 켤 필요 없이 자동으로 돈다. 연결 전에는 안 돈다. 간격 기본 10분
    assert not webapp.mail_ready() and not webapp.mail_auto_enabled() and not webapp.mail_auto_view()["on"]
    ls.update(webapp.CFG["_base"], {"mail": {"user": "a@gailab.test"}, "secrets": {"HIWORKS_PASSWORD": "pw-test"}})
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    assert webapp.mail_ready() and webapp.mail_auto_enabled(), "연결만 하면 기본으로 켜진다"
    v = webapp.mail_auto_view()
    assert v["on"] and v["minutes"] == 10 and v["ready"]
    st = webapp.state({"p": "정수장A", "today": "2026-10-17"})
    assert st["mail_auto"]["on"] and st["mail_auto"]["minutes"] == 10, "화면 상태에 자동 가져오기가 들어 있다"
    sv = webapp.settings_view({"p": "정수장A"})["mail"]
    assert "auto" not in sv and "intervals" not in sv and sv["on"], "연결 설정 화면에는 켜고 끄는 설정이 없다"
    # config.yaml 의 mail: auto: false / interval_min 으로만 끄거나 바꾼다 (화면에는 설정이 없음)
    webapp.CFG["mail"]["auto"] = False
    assert not webapp.mail_auto_enabled()
    webapp.CFG["mail"].pop("auto")
    webapp.CFG["mail"]["interval_min"] = 30
    assert webapp.mail_minutes() == 30
    for wrong in (1, 99999, "abc", None):
        webapp.CFG["mail"]["interval_min"] = wrong
        assert webapp.mail_minutes() == 10, wrong
    webapp.CFG["mail"].pop("interval_min")
    assert "/api/settings/mail-auto" not in webapp.SETTINGS_ACTIONS and not hasattr(webapp, "set_mail_auto") and not hasattr(webapp, "mail_fetch"), "수동 가져오기·켜기 설정은 없앴다"
    print("2) 기본 켜짐·설정 OK")

    # 3) 1회 실행: 새 메일을 받아 원문·변경 후보로 저장하고, 결과·횟수를 남긴다 (새 메일이 없으면 횟수는 그대로)
    def make_eml(n):
        path = TMP / "mail_inbox" / f"2026101{n}_t{n}.eml"
        path.parent.mkdir(exist_ok=True)
        head = f"From: client@example.com{CRLF}To: a@gailab.test{CRLF}Subject: schedule question {n}{CRLF}Date: Fri, 1{n} Oct 2026 10:00:00 +0900{CRLF}Message-ID: <t{n}@example.com>{CRLF}"
        path.write_bytes((head + f"Content-Type: text/plain; charset=utf-8{CRLF}Content-Transfer-Encoding: 8bit{CRLF}{CRLF}정수장 최종보고서 제출 일정을 11월 6일로 조정해 주시기 바랍니다.{CRLF}").encode("utf-8"))
        return path

    eml = make_eml(6)
    calls = []
    real = core.fetch_mail
    core.fetch_mail = lambda cfg, days=None: (calls.append(1), [eml])[1]
    try:
        before = len(p.notes("sources"))
        run0 = A["run"]
        webapp.mail_auto_run()
        assert A["status"] == "done" and A["new_mails"] == 1 and A["run"] == run0 + 1 and "새 메일 1건" in A["message"], A
        assert len(p.notes("sources")) == before + 1, "원문 노트가 저장됨"
        rec = webapp.state({"p": "정수장A", "today": "2026-10-17"})["records"]
        assert any("schedule question 6" in (r["subject"] or "") for r in rec), "'메일과 기록' 목록에 들어감"
        core.fetch_mail = lambda cfg, days=None: []
        webapp.mail_auto_run()
        assert A["message"] == "새 메일이 없어요." and A["run"] == run0 + 1 and A["fails"] == 0
        print("3) 1회 실행·저장 OK")

        # 4) 실패: 연속 3번 실패하면 멈춘다 (틀린 비밀번호로 계속 로그인하지 않게). 연결을 다시 저장하면 살아난다
        def boom(cfg, days=None):
            raise SystemExit("하이웍스 로그인에 실패했어요.")
        core.fetch_mail = boom
        A.update(fails=0, paused=False)
        webapp.mail_auto_run()
        assert A["status"] == "error" and A["fails"] == 1 and not A["paused"] and "로그인" in A["message"]
        webapp.mail_auto_run()
        webapp.mail_auto_run()
        assert A["fails"] == 3 and A["paused"] and "멈췄어요" in A["message"], A
        assert webapp.mail_auto_view()["paused"]
        src = (ROOT / "gailab_automation" / "server" / "webapp.py").read_text(encoding="utf-8")
        assert "MAIL_AUTO.update(fails=0, paused=False)" in src, "연결을 다시 저장하면 멈춤이 풀린다 (set_mail)"
        A.update(fails=0, paused=False)
        core.fetch_mail = lambda cfg, days=None: []
        webapp.mail_auto_run()
        assert A["status"] == "done" and A["fails"] == 0
        print("4) 연속 실패 시 멈춤 OK")

        # 5) 조회 전용이면 가져오지 않는다
        n = len(calls)
        core.fetch_mail = lambda cfg, days=None: (calls.append(1), [])[1]
        webapp.CFG["vault_readonly"] = True
        webapp.mail_auto_run()
        assert A["status"] == "off" and "조회 전용" in A["message"] and len(calls) == n
        webapp.CFG.pop("vault_readonly")
        print("5) 조회 전용 OK")
    finally:
        core.fetch_mail = real

    # 6) 실제 반복 스레드: 연결돼 있으면 바로 한 번 돌고, 간격(10분)이 지나기 전에는 다시 돌지 않는다. 끄면(auto: false) 돌지 않는다
    n_calls = []
    core.fetch_mail = lambda cfg, days=None: (n_calls.append(1), [])[1]
    try:
        threading.Thread(target=webapp.mail_loop, kwargs={"first_delay": 0, "tick": 0.1}, daemon=True).start()
        time.sleep(1.0)
        assert len(n_calls) == 1, n_calls
        time.sleep(0.6)
        assert len(n_calls) == 1, "간격이 지나기 전에는 다시 돌지 않는다"
        assert webapp.MAIL_AUTO["next"], "다음 예정 시각이 표시된다"
        webapp.CFG["mail"]["auto"] = False
        time.sleep(0.5)
        assert webapp.MAIL_AUTO["next"] is None
    finally:
        core.fetch_mail = real
        webapp.CFG["mail"].pop("auto", None)
    print("6) 반복 스레드 OK")

    # 7) 앱 시작·화면 연결: 시작할 때 스레드를 띄우고, 화면에서는 가져오기 버튼·켜고 끄는 설정이 사라졌다
    src = (ROOT / "gailab_automation" / "server" / "webapp.py").read_text(encoding="utf-8")
    assert "threading.Thread(target=mail_loop, daemon=True).start()" in src and '"/api/mail/fetch"' not in src
    ui = (ROOT / "gailab_automation" / "server" / "web" / "index.html").read_text(encoding="utf-8")
    for gone in ("fetchMail", "하이웍스 메일 가져오기", "지금 메일 가져오기", "mailAutoRow", "setMailAuto", "mail-auto", "mAuto"):
        assert gone not in ui, f"화면에서 없애야 함: {gone}"
    for key in ("function mailAutoInfo(", "MAILRUN", "S?.mail_auto?.on", "자동으로 가져와요"):
        assert key in ui, key
    print("7) 시작·화면 OK")


main()
print("ALL OK")
