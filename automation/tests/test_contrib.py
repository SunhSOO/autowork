"""팀 기여도·관리자 비밀번호 시험 — 가짜 GitHub 와 임시 폴더 사용 (실제 GitHub·설정·볼트는 건드리지 않음).

    python tests/test_contrib.py
"""
import datetime as dt
import json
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

from gailab_automation.server import admin, settings, webapp
from gailab_automation.features import contrib
from gailab_automation.domain import core  # noqa: E402
from sample_helper import load_sample  # noqa: E402

TODAY = dt.date(2026, 10, 13)
NOW = dt.datetime.now(dt.timezone.utc)
ago = lambda d: (NOW - dt.timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731


class FakeGitHub:
    """GitHub API 모양의 가짜. 호출 횟수를 센다."""

    def __init__(self):
        self.calls = []
        self.fail = None

    def __call__(self, path):
        self.calls.append(path)
        if self.fail:
            raise SystemExit(self.fail)
        if "/commits" in path:
            return ([{"author": {"login": "alice"}, "commit": {"author": {"name": "A"}}}] * 3
                    + [{"author": {"login": "Bob"}, "commit": {"author": {"name": "B"}}},
                       {"author": None, "commit": {"author": {"name": "carol"}}}])
        if path.split("?")[0].endswith("/pulls"):
            return [
                {"number": 3, "title": "밥의 PR", "state": "open", "created_at": ago(3), "user": {"login": "bob"}, "merged_at": None, "html_url": "u3"},
                {"number": 2, "title": "앨리스 PR 2", "state": "closed", "created_at": ago(5), "user": {"login": "alice"}, "merged_at": ago(4), "html_url": "u2"},
                {"number": 1, "title": "앨리스 PR 1", "state": "open", "created_at": ago(6), "user": {"login": "alice"}, "merged_at": None, "html_url": "u1"},
                {"number": 0, "title": "아주 옛날 PR", "state": "closed", "created_at": ago(200), "user": {"login": "alice"}, "merged_at": ago(199), "html_url": "u0"},
            ]
        if "/reviews" in path:
            n = int(path.split("/pulls/")[1].split("/")[0])
            if n == 1:   # 앨리스 PR: 밥이 승인·의견, 앨리스 본인 의견(세지 않음), 제출 전(PENDING)
                return [{"user": {"login": "bob"}, "state": "APPROVED", "submitted_at": ago(5)},
                        {"user": {"login": "bob"}, "state": "COMMENTED", "submitted_at": ago(5)},
                        {"user": {"login": "alice"}, "state": "COMMENTED", "submitted_at": ago(5)},
                        {"user": {"login": "bob"}, "state": "PENDING", "submitted_at": None}]
            if n == 3:   # 밥의 PR: 앨리스가 수정 요청
                return [{"user": {"login": "alice"}, "state": "CHANGES_REQUESTED", "submitted_at": ago(2)}]
            return []
        raise AssertionError(path)


def expect_exit(fn, contains):
    try:
        fn()
    except SystemExit as e:
        assert contains in str(e), f"'{contains}' 없음: {e}"
        return
    raise AssertionError(f"SystemExit 가 나야 함 ({contains})")


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    load_sample(webapp)
    cfg = webapp.CFG
    p = core.project(cfg, "정수장A")
    base = cfg["_base"]

    # 1) 이름 = 아이디 표 읽기
    assert contrib.parse_ids("신은지 = gm2256\n담당A: @Alice\n\n잘못된줄\n담당B\t bob") == {"신은지": "gm2256", "담당A": "Alice", "담당B": "bob"}
    print("1) 아이디 표 읽기 OK")

    # 2) 담당 작업 현황 (시연 데이터: 담당A 2건(완료1), 담당B 2건(완료1·진행1·기한초과1), 담당C 2건)
    ts = contrib.task_stats(p, TODAY)
    pick = lambda n: {k: ts[n][k] for k in ("total", "done", "doing", "todo", "late")}  # noqa: E731
    assert pick("담당A") == {"total": 2, "done": 1, "doing": 0, "todo": 1, "late": 0}, pick("담당A")
    assert pick("담당B") == {"total": 2, "done": 1, "doing": 1, "todo": 0, "late": 1}, pick("담당B")
    assert pick("담당C") == {"total": 2, "done": 0, "doing": 1, "todo": 1, "late": 0}, pick("담당C")
    m, body = p.get("tasks", "WBS-3.2")
    p.put("tasks", "WBS-3.2", {**m, "owner": "담당C, 담당A"}, body)   # 담당자가 여러 명이면 각자에게 센다
    assert contrib.task_stats(p, TODAY)["담당A"]["total"] == 3
    p.put("tasks", "WBS-3.2", m, body)
    print("2) 담당 작업 현황 OK")

    # 3) GitHub 집계: 기간·자기 리뷰·제출 전 리뷰 제외, 대소문자 무시
    fake = FakeGitHub()
    g = contrib.github_counts("o/r", 30, fake)["users"]
    assert (g["alice"]["commits"], g["alice"]["prs"], g["alice"]["merged"]) == (3, 2, 1), g["alice"]   # 200일 전 PR 은 제외
    assert (g["bob"]["commits"], g["bob"]["prs"], g["bob"]["approved"], g["bob"]["opinions"]) == (1, 1, 1, 1), g["bob"]
    assert (g["alice"]["approved"], g["alice"]["opinions"]) == (0, 1), g["alice"]   # 자기 PR 리뷰는 안 세고, 밥 PR 수정 요청 1건
    assert g["carol"]["commits"] == 1   # GitHub 계정과 이어지지 않은 커밋은 작성자 이름으로
    all_ = contrib.github_counts("o/r", 0, FakeGitHub())["users"]
    assert all_["alice"]["prs"] == 3   # 전체 기간은 옛 PR 도 포함
    print("3) GitHub 집계 OK")

    # 4) build: 이름 연결, 이름순(순위 없음), 연결 안 된 아이디 안내, 캐시
    settings.update(TMP, {"github": {"repos": {"정수장A": "o/r"}}})
    local = settings.load(TMP)
    local["contrib"] = {"github_ids": {"담당A": "Alice", "담당C": "nobody"}}
    settings.save(TMP, local)
    webapp._reload()
    cfg = webapp.CFG
    fake = FakeGitHub()
    r = contrib.build(cfg, p, 30, TODAY, fetch=fake)
    assert [x["name"] for x in r["rows"]] == ["담당A", "담당B", "담당C"], "이름순"
    a, b, c = r["rows"]
    assert a["github"] == {"commits": 3, "prs": 2, "merged": 1, "approved": 0, "opinions": 1} and a["login"] == "Alice"
    assert b["github"] is None, "아이디가 연결되지 않으면 개발 칸 없음"
    assert c["github"] == {k: 0 for k in ("commits", "prs", "merged", "approved", "opinions")}, "연결됐지만 활동 없음 = 0"
    assert {u["login"] for u in r["unlinked"]} == {"bob", "carol"}, r["unlinked"]
    assert r["github"]["repo"] == "o/r" and r["note"] == "" and len(fake.calls) > 0
    n = len(fake.calls)
    contrib.build(cfg, p, 30, TODAY, fetch=fake)
    assert len(fake.calls) == n, "새로고침이 아니면 캐시 사용 (GitHub 호출 없음)"
    contrib.build(cfg, p, 30, TODAY, refresh=True, fetch=fake)
    assert len(fake.calls) > n, "새로고침이면 다시 호출"
    assert (Path(cfg["files_dir"]) / "정수장A" / ".기여도" / "github-30.json").exists()
    print("4) 이름 연결·이름순·캐시 OK")

    # 5) GitHub 오류: 캐시가 있으면 예전 결과 + 안내, 없으면 업무 칸만
    fake.fail = "GitHub 호출 한도 초과"
    r = contrib.build(cfg, p, 30, TODAY, refresh=True, fetch=fake)
    assert "한도 초과" in r["note"] and "예전 결과" in r["note"] and r["rows"][0]["github"]["commits"] == 3
    r = contrib.build(cfg, p, 90, TODAY, fetch=fake)   # 90일은 캐시 없음
    assert "한도 초과" in r["note"] and r["github"] is None and r["rows"][0]["tasks"]["total"] == 2 and r["rows"][0]["github"] is None
    d = settings.load(TMP)
    d["github"]["repos"] = {}
    settings.save(TMP, d)
    webapp._reload()
    r = contrib.build(webapp.CFG, p, 30, TODAY, fetch=FakeGitHub())
    assert "연결되지 않아" in r["note"] and r["github"] is None
    expect_exit(lambda: contrib.build(webapp.CFG, p, 7, TODAY), "30일")
    print("5) GitHub 오류·미연결·기간 검사 OK")

    # 6) 관리자 비밀번호
    assert not admin.is_set(base)
    expect_exit(lambda: admin.login(base, "x"), "먼저 정해")
    expect_exit(lambda: admin.set_password(base, "abc"), "4자 이상")
    admin.set_password(base, "비밀1234")
    assert admin.is_set(base) and "비밀1234" not in (TMP / "local_settings.yaml").read_text(encoding="utf-8"), "원문 저장 금지"
    expect_exit(lambda: admin.login(base, "틀림"), "맞지 않아요")
    tok = admin.login(base, "비밀1234")
    assert admin.check(tok) and not admin.check("가짜") and not admin.check(None)
    admin.require(tok)
    expect_exit(lambda: admin.require(None), "로그인이 필요")
    for _ in range(admin.MAX_FAILS):
        try:
            admin.login(base, "틀림")
        except SystemExit:
            pass
    expect_exit(lambda: admin.login(base, "비밀1234"), "잠시 막았어요")   # 연속 실패 → 맞는 비밀번호도 잠깐 막힘
    admin._fails.clear()
    admin.set_password(base, "새비밀5678")
    assert not admin.check(tok), "비밀번호를 바꾸면 기존 로그인 해제"
    print("6) 관리자 비밀번호 OK")

    # 7) 화면 API: 토큰 없이는 기여도를 줄 수 없음, 설정 저장은 현재 비밀번호 확인
    core_get = core.github_get
    core.github_get = FakeGitHub()
    try:
        s = json.dumps(webapp.settings_view({"p": "정수장A"}), ensure_ascii=False)
        assert "hash" not in s and "salt" not in s and "새비밀5678" not in s, "해시·비밀번호는 화면으로 보내지 않음"
        assert webapp.settings_view({"p": "정수장A"})["admin"]["set"] is True
        expect_exit(lambda: webapp.contrib_view({"p": "정수장A", "days": 30}), "로그인이 필요")
        expect_exit(lambda: webapp.act("/api/admin/login", {"password": "틀림"}), "맞지 않아요")
        tok = webapp.act("/api/admin/login", {"password": "새비밀5678"})["token"]
        d = settings.load(TMP)
        d["github"] = {"repos": {"정수장A": "o/r"}}
        settings.save(TMP, d)
        webapp._reload()
        r = webapp.contrib_view({"token": tok, "p": "정수장A", "days": 30, "today": "2026-10-13"})
        assert [x["name"] for x in r["rows"]][0] == "담당A" and r["days"] == 30
        assert webapp.contrib_view({"token": tok, "p": "정수장A", "days": "abc"})["days"] == 30, "이상한 기간은 30일"
        expect_exit(lambda: webapp.act("/api/settings/admin", {"p": "정수장A", "current": "틀림", "ids": "신은지 = x"}), "맞지 않아요")
        r = webapp.act("/api/settings/admin", {"p": "정수장A", "current": "새비밀5678", "ids": "담당B = bob\n담당A = alice"})
        assert "2명" in r["message"] and contrib.github_ids(base, "정수장A") == {"담당B": "bob", "담당A": "alice"}
        r = webapp.act("/api/settings/admin", {"current": "새비밀5678", "new": "더새로운비번"})
        assert "저장했어요" in r["message"] and not admin.check(tok)
        assert contrib.github_ids(base, "정수장A")["담당A"] == "alice", "비밀번호만 바꿔도 아이디 표는 유지"
        tok = webapp.act("/api/admin/login", {"password": "더새로운비번"})["token"]
        r = webapp.contrib_view({"token": tok, "p": "정수장A", "days": 30, "weights": {"완료": 3, "커밋": 0}})
        assert r["weights"]["완료"] == 3 and r["weights"]["커밋"] == 0 and r["shares"]["weights"]["완료"] == 3
        r = webapp.contrib_view({"token": tok, "p": "정수장A", "days": 30})
        assert r["weights"]["완료"] == 3, "가중치를 보내지 않으면 저장된 값을 씀"
        expect_exit(lambda: webapp.contrib_view({"token": tok, "p": "정수장A", "weights": {"완료": 99}}), "0~10")
        assert contrib.get_weights(base, "정수장A")["완료"] == 3, "잘못된 값은 저장하지 않음"
        webapp.act("/api/settings/admin", {"p": "정수장A", "current": "더새로운비번", "ids": "담당A = alice"})
        assert contrib.get_weights(base, "정수장A")["완료"] == 3 and contrib.github_ids(base, "정수장A") == {"담당A": "alice"}, "아이디 표를 저장해도 가중치 유지"
        # 프로젝트별: 다른 프로젝트의 아이디 표·가중치는 그대로이고, 프로젝트를 정하지 않으면 거절
        webapp.act("/api/settings/admin", {"p": "다른사업", "current": "더새로운비번", "ids": "담당Z = zed"})
        assert contrib.github_ids(base, "다른사업") == {"담당Z": "zed"} and contrib.github_ids(base, "정수장A") == {"담당A": "alice"}
        assert contrib.get_weights(base, "다른사업")["완료"] == 1 and contrib.get_weights(base, "정수장A")["완료"] == 3, "가중치도 프로젝트별"
        expect_exit(lambda: webapp.act("/api/settings/admin", {"current": "더새로운비번", "ids": "담당A = alice"}), "프로젝트를 먼저")
    finally:
        core.github_get = core_get
    print("7) 화면 API(토큰·현재 비밀번호 확인·비밀 비노출) OK")
    # 8) 종합 기여도(%): 항목별 비중의 가중 평균을 100% 로 맞춤. 개발 항목은 GitHub 연결자끼리만, 미연결자는 업무 항목만
    g0 = {k: 0 for k in ("commits", "prs", "merged", "approved", "opinions")}
    row = lambda n, total, done, g: {"name": n, "tasks": {"total": total, "done": done}, "github": g}  # noqa: E731
    rows = [row("X", 2, 1, {**g0, "commits": 3, "prs": 2, "opinions": 1}), row("Y", 2, 1, None), row("Z", 2, 0, g0)]
    sh = contrib.shares(rows)
    assert sh["metrics"] == ["담당", "완료", "커밋", "PR", "리뷰"] and sh["dev_excluded"] is True
    pc = {x["name"]: x for x in sh["people"]}
    assert pc["X"]["parts"] == {"담당": 33.3, "완료": 50.0, "커밋": 100.0, "PR": 100.0, "리뷰": 100.0}, pc["X"]
    assert pc["Y"]["parts"] == {"담당": 33.3, "완료": 50.0}, "미연결자는 개발 항목이 없음 (0% 가 아니라 계산에서 제외)"
    # X=(33.3+50+100+100+100)/5=76.7, Y=(33.3+50)/2=41.7, Z=33.3/5=6.7 → 합 125 → 100% 로 조정
    assert [x["total"] for x in sh["people"]] == [61.3, 33.3, 5.3], [x["total"] for x in sh["people"]]
    assert abs(sum(x["total"] for x in sh["people"]) - 100) < 0.2, "전원의 합은 100%"
    # 전원이 연결돼 있으면 조정이 필요 없고, 합계가 0 인 항목(PR·리뷰)은 평균에서 빠짐
    allg = contrib.shares([row("A", 2, 1, {**g0, "commits": 3}), row("B", 2, 1, {**g0, "commits": 1})])
    assert allg["metrics"] == ["담당", "완료", "커밋"] and [x["total"] for x in allg["people"]] == [58.3, 41.7] and allg["dev_excluded"] is False
    only = contrib.shares([row("A", 3, 1, None), row("B", 1, 0, None)])   # 아무도 연결 안 됨 → 업무 항목만
    assert only["metrics"] == ["담당", "완료"] and {x["name"]: x["total"] for x in only["people"]} == {"A": 87.5, "B": 12.5}, only
    assert contrib.shares([row("A", 0, 0, None)]) is None and contrib.shares([]) is None, "활동이 없으면 None"
    assert contrib.shares([row("혼자", 2, 1, None)])["people"][0]["total"] == 100.0
    print("8) 종합 기여도(%)·미연결자 처리 OK")

    # 9) 항목별 가중치: 0 이면 그 항목은 계산에서 뺌, 값 검사, 모두 0 이면 None
    sh = contrib.shares(rows, {"완료": 2, "커밋": 0})
    assert "커밋" not in sh["metrics"] and sh["weights"]["완료"] == 2
    # X=(33.3+2*50+100+100)/5=66.7, Y=(33.3+2*50)/3=44.4, Z=33.3/5=6.7 → 합 117.8 → 56.6 / 37.7 / 5.7
    assert [x["total"] for x in sh["people"]] == [56.6, 37.7, 5.7], [x["total"] for x in sh["people"]]
    assert contrib.shares(rows, {k: 0 for k, _ in contrib.METRICS}) is None
    for bad in ({"담당": -1}, {"담당": 11}, {"담당": "abc"}):
        expect_exit(lambda bad=bad: contrib.clean_weights(bad), "가중치")
    assert contrib.clean_weights({"완료": "2.5"})["완료"] == 2.5 and contrib.clean_weights(None)["담당"] == 1
    print("9) 항목별 가중치 OK")

    # 10) 검토·확정(확정·반려)은 관리자 비밀번호가 있으면 서버가 로그인 토큰을 확인 (화면을 거치지 않은 직접 요청도 막음). 비밀번호가 없으면 예전처럼 누구나
    d = settings.load(TMP)
    d.pop("admin", None)
    settings.save(TMP, d)
    webapp._reload()
    admin._sessions.clear()
    cfg = webapp.CFG
    pp = core.project(cfg, "정수장A")
    core.add_candidate(pp, {"topic": "시험주제", "title": "시험 후보", "kind": "other", "old": None, "new": "X", "status_hint": "request",
                            "reason": "시험", "evidence": "시험"}, "meeting-시험", TODAY)   # 후보가 2건 이상 있어야 하므로 시험용 후보를 하나 더 만든다
    pend = [c for c, _, _ in pp.pending()]
    assert len(pend) >= 2, pend
    r = webapp.act("/api/reject", {"p": "정수장A", "id": pend[1], "by": "누구나", "today": "2026-10-13"})
    assert "반려" in r["message"], "비밀번호가 없으면 토큰 없이도 됨"
    admin.set_password(cfg["_base"], "잠금1234")
    expect_exit(lambda: webapp.act("/api/confirm", {"p": "정수장A", "id": pend[0], "by": "해커", "today": "2026-10-13"}), "로그인이 필요")
    expect_exit(lambda: webapp.act("/api/confirm", {"p": "정수장A", "id": pend[0], "by": "해커", "today": "2026-10-13", "token": "가짜"}), "로그인이 필요")
    others = [c for c, _, _ in pp.pending() if c != pend[0]]
    if others:
        expect_exit(lambda: webapp.act("/api/reject", {"p": "정수장A", "id": others[0], "by": "해커", "today": "2026-10-13"}), "로그인이 필요")
    assert pp.get("inbox", pend[0])[0]["status"] == "pending", "막힌 요청은 아무것도 바꾸지 않음"
    tok = webapp.act("/api/admin/login", {"password": "잠금1234"})["token"]
    r = webapp.act("/api/confirm", {"p": "정수장A", "id": pend[0], "by": "관리자", "today": "2026-10-13", "token": tok})
    assert "확정" in r["message"] and pp.get("inbox", pend[0])[0]["status"] == "confirmed"
    print("10) 확정·반려 관리자 잠금(서버 확인) OK")
    print("모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
