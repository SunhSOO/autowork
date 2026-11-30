"""GitHub 이슈 → WBS 등록 후보 시험 — 가짜 GitHub 이슈 목록 사용 (실제 GitHub·볼트는 건드리지 않음).

    python tests/test_github_wbs.py
"""
import datetime as dt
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

from openpyxl import load_workbook  # noqa: E402

from gailab_automation.features import contrib, wbs_xlsx
from gailab_automation.domain import core
from gailab_automation.integrations import github_wbs as gw
from gailab_automation.server import webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402

TODAY = dt.date(2026, 10, 14)


def bad(fn, word):
    try:
        fn()
    except SystemExit as e:
        assert word in str(e), (word, str(e))
        return
    raise AssertionError("거절돼야 함: " + word)


ISSUES = [
    {"number": 11, "title": "1.1.3 요구사항 분석", "state": "open", "assignee": {"login": "Alice"}, "created_at": "2026-10-01T09:00:00Z",
     "milestone": {"title": "M1", "due_on": "2026-10-30T00:00:00Z"}, "labels": [{"name": "진행중"}, {"name": "분석"}], "body": "기능 요구사항을\n정리한다. " + "가" * 300},
    {"number": 12, "title": "로그인 만들기", "state": "closed", "assignee": None, "created_at": "2026-10-02T09:00:00Z", "closed_at": "2026-10-05T12:00:00Z", "labels": [], "body": None},
    {"number": 13, "title": "수정 PR", "state": "open", "pull_request": {"url": "x"}, "created_at": "2026-10-03T00:00:00Z", "labels": []},
    {"number": 14, "title": "[WBS-9.1] 데이터 구축", "state": "open", "assignee": {"login": "bob"}, "created_at": "2026-10-04T00:00:00Z", "labels": [{"name": "wip"}]},
    {"number": 15, "title": "2024 업데이트 계획", "state": "open", "created_at": "2026-10-06T00:00:00Z", "labels": []},
]


PULLS = [
    {"number": 20, "title": "1.2.1 데이터 수집기 설계", "user": {"login": "Bob", "type": "User"}, "created_at": "2026-10-06T00:00:00Z", "merged_at": "2026-10-08T10:00:00Z", "labels": [], "body": ""},
    {"number": 21, "title": "로그인 구현 (#12)", "user": {"login": "alice", "type": "User"}, "created_at": "2026-10-03T00:00:00Z", "merged_at": "2026-10-05T10:00:00Z", "labels": [], "body": "Closes #12"},
    {"number": 22, "title": "닫기만 한 PR", "user": {"login": "alice", "type": "User"}, "created_at": "2026-10-03T00:00:00Z", "merged_at": None, "labels": [], "body": ""},
    {"number": 23, "title": "Bump deps", "user": {"login": "dependabot[bot]", "type": "Bot"}, "created_at": "2026-10-03T00:00:00Z", "merged_at": "2026-10-04T10:00:00Z", "labels": [], "body": ""},
    {"number": 24, "title": "WBS-1.1 과업지시서 분석 반영", "user": {"login": "alice", "type": "User"}, "created_at": "2026-10-03T00:00:00Z", "merged_at": "2026-10-04T10:00:00Z", "labels": [], "body": ""},
]


def commit(sha, msg, login=None, name="작성자", day="2026-10-10T09:00:00Z", parents=1, typ="User"):
    return {"sha": sha, "commit": {"message": msg, "author": {"name": name, "date": day}}, "parents": [{}] * parents,
            "author": {"login": login, "type": typ} if login else None}


COMMITS = [
    commit("a1b2c3d4e5f6", "feat(ai): 1.5.1 AI 평가 추가\n\n본문 설명", "alice"),
    commit("b2c3d4e5f6a1", "수정", None, "홍길동", "2026-10-09T09:00:00Z"),
    commit("c3d4e5f6a1b2", "Merge pull request #20 from x/y", "Bob", parents=2),
    commit("d4e5f6a1b2c3", "1.2.1 데이터 수집기 설계 (#20)", "Bob", day="2026-10-08T10:00:00Z"),
    commit("e5f6a1b2c3d4", "feat: PR 기간 안에 올린 커밋", "Bob", day="2026-10-07T10:00:00Z"),
    commit("f6a1b2c3d4e5", "Bump deps", "dependabot[bot]", typ="Bot"),
    commit("0123456789ab", "docs: 문서 보강", "alice", day="2026-10-11T09:00:00Z"),
]
WITH_COMMITS = {"on": False}   # 앞 시험들은 이슈·PR 만 보도록 커밋은 꺼 둔다 (8 번에서 켬)


def fake(path):
    if path.startswith("/repos/o/r/commits?"):
        assert "&page=" in path
        return [dict(x) for x in COMMITS] if WITH_COMMITS["on"] and path.endswith("&page=1") else []
    if path.startswith("/repos/o/r/pulls?state=closed"):
        return [dict(x) for x in PULLS]
    assert path.startswith("/repos/o/r/issues?state=all"), path
    return [dict(i) for i in ISSUES]


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    p = load_sample(webapp)
    cfg = webapp.CFG

    # 1) 저장소가 연결돼 있지 않으면 안내
    bad(lambda: gw.candidates(cfg, p, fake), "연결된 GitHub 저장소가 없어요")
    from gailab_automation.server import settings as ls
    ls.update(cfg["_base"], {"github": {"repos": {"정수장A": "o/r"}}})   # 연결 설정에 저장하는 것과 같은 방식
    contrib.save_ids(cfg["_base"], "정수장A", {"담당A": "alice"})
    webapp._reload()
    cfg = webapp.CFG
    print("1) 저장소 없음 안내 OK")

    # 2) 제목 번호 읽기: 번호로 보이는 것만
    assert gw.split_title("1.1.3 요구사항 분석") == ("WBS-1.1.3", "요구사항 분석") and gw.split_title("[WBS-2.1] API 설계") == ("WBS-2.1", "API 설계")
    assert gw.split_title("1. 분석") == ("WBS-1", "분석") and gw.split_title("2024 업데이트 계획") == ("", "2024 업데이트 계획") and gw.split_title("v1.2 배포")[0] == ""
    print("2) 제목 번호 OK")

    # 3) 후보: PR 제외, 필드 변환 (담당 이름 매핑·마일스톤 기한·상태·번호·주소)
    cs = {c["number"]: c for c in gw.candidates(cfg, p, fake)}
    assert sorted(cs) == [11, 12, 14, 15, 20], sorted(cs)   # PR 22(병합 안 됨)·23(봇)·24(이미 WBS-1.1 이 있음)·21(이슈 12 를 닫음) 은 후보가 아님
    assert [c["number"] for c in gw.candidates(cfg, p, fake)][0] == 20, "완성된 코드(PR)가 먼저"
    c = cs[11]
    assert (c["name"], c["id"], c["owner"], c["assignee"], c["start"], c["due"], c["status"]) == ("요구사항 분석", "WBS-1.1.3", "담당A", "Alice", "2026-10-01", "2026-10-30", "in_progress"), c
    assert c["url"] == "https://github.com/o/r/issues/11" and c["milestone"] == "M1" and c["labels"] == ["진행중", "분석"] and len(c["evidence"]) == 140
    assert (cs[12]["status"], cs[12]["due"], cs[12]["owner"], cs[12]["id"]) == ("done", "2026-10-05", "", ""), cs[12]   # 닫힘 → 완료, 기한 = 닫은 날
    assert (cs[14]["owner"], cs[14]["status"], cs[14]["id"]) == ("bob", "in_progress", "WBS-9.1"), cs[14]   # 표에 없는 담당자는 GitHub 아이디 그대로, wip 라벨 → 진행중
    assert cs[15]["id"] == "" and cs[15]["name"] == "2024 업데이트 계획"
    pr = cs[20]
    assert (pr["kind"], pr["state"], pr["status"], pr["name"], pr["id"], pr["start"], pr["due"], pr["owner"], pr["assignee"]) == (
        "pr", "merged", "done", "데이터 수집기 설계", "WBS-1.2.1", "2026-10-06", "2026-10-08", "Bob", "Bob"), pr
    assert pr["url"] == "https://github.com/o/r/pull/20", "PR 주소는 pull/"
    assert cs[12]["prs"] == [21] and cs[12]["kind"] == "issue", "이슈를 닫는 PR 은 따로 후보가 되지 않고 이슈 후보에 붙음"
    st = gw.collect(cfg, p, fake)[1]
    assert st == {"issues": 4, "prs": 5, "merged": 4, "done": 0, "ignored": 0, "has_id": 1, "bot": 1, "linked": 1, "commits": 0, "merges": 0, "in_pr": 0}, st   # 후보가 비었을 때 화면이 이유를 숫자로 보여 주는 근거
    print("3) 후보 변환 OK")

    # 3b) 팀원 매칭: 연결되지 않은 GitHub 아이디(대소문자 달라도 한 사람)를 알리고, 연결하면 담당이 이름으로 바뀐다
    ov = gw.overview(cfg, p, fake)
    assert ov["unmatched"] == [{"login": "Bob", "count": 2}], ov["unmatched"]   # bob(이슈 14) + Bob(PR 20)
    assert "담당A" in ov["members"]
    r = webapp.act("/api/github/match", {"p": "정수장A", "login": "Bob", "name": "신은지", "by": "담당A", "today": TODAY.isoformat()})
    assert "연결했어요" in r["message"] and contrib.github_ids(cfg["_base"], "정수장A") == {"담당A": "alice", "신은지": "Bob"}
    assert "GitHub 아이디 Bob = 신은지 연결" in (p.root / "log.md").read_text(encoding="utf-8")
    webapp._reload()
    cfg = webapp.CFG
    cs = {c["number"]: c for c in gw.candidates(cfg, p, fake)}
    assert cs[14]["owner"] == cs[20]["owner"] == "신은지", "같은 사람(bob/Bob)이 한 이름으로 묶임 → 팀원이 둘로 늘지 않음"
    assert gw.overview(cfg, p, fake)["unmatched"] == []
    bad(lambda: webapp.act("/api/github/match", {"p": "정수장A", "login": "carol", "name": "담당A"}), "이미 GitHub 아이디")
    bad(lambda: webapp.act("/api/github/match", {"p": "정수장A", "login": "bob", "name": "담당A"}), "이미 '신은지'님과")
    bad(lambda: webapp.act("/api/github/match", {"p": "정수장A", "login": "", "name": "x"}), "모두 정하세요")
    from gailab_automation.server import admin
    admin.set_password(cfg["_base"], "pw1234")
    bad(lambda: webapp.act("/api/github/match", {"p": "정수장A", "login": "carol", "name": "박신입"}), "관리자 로그인이 필요")
    tok = admin.login(cfg["_base"], "pw1234")
    assert "연결했어요" in webapp.act("/api/github/match", {"p": "정수장A", "login": "carol", "name": "박신입", "token": tok})["message"], "관리자 비밀번호가 있으면 로그인 후에만 연결"
    print("3b) 팀원 매칭 OK")

    # 4) 등록: 고친 값 사용, 번호·상위 작업, 주소는 서버가 다시 만듦, 상태·진행율·이력·링크
    core.add_task(cfg, p, "데이터 구축 묶음", "담당A", TODAY, task_id="WBS-9", force=True)
    picks = [{"number": 11, "name": "요구사항 분석(수정)", "id": "WBS-1.1.3", "owner": "담당A", "start": "2026-10-01", "due": "2026-10-30", "status": "in_progress", "url": "https://evil.example/x"},
             {"number": 12, "name": "로그인 만들기", "id": "", "owner": "", "start": "2026-10-02", "due": "2026-10-05", "status": "done"},
             {"number": 14, "name": "데이터 구축", "id": "WBS-9.1", "parent": "WBS-9", "owner": "신은지", "start": "2026-10-04", "due": "", "status": "bogus"},
             {"number": 20, "kind": "pr", "name": "데이터 수집기 설계", "id": "WBS-1.2.1", "owner": "신은지", "start": "2026-10-06", "due": "2026-10-08", "status": "done"}]
    r = webapp.act("/api/github/register", {"p": "정수장A", "by": "담당A", "today": TODAY.isoformat(), "picks": picks})
    assert len(r["made"]) == 4 and r["made"][0] == "WBS-1.1.3" and r["made"][2] == "WBS-9.1" and r["made"][3] == "WBS-1.2.1", r
    mp = p.get("tasks", "WBS-1.2.1")[0]
    assert mp["github"] == {"number": 20, "url": "https://github.com/o/r/pull/20", "kind": "pr"} and mp["link"].endswith("/pull/20") and mp["status"] == "done" and mp["owner"] == "신은지"
    assert "GitHub PR #20에서 등록" in p.get("tasks", "WBS-1.2.1")[1]
    m, body = p.get("tasks", "WBS-1.1.3")
    assert m["name"] == "요구사항 분석(수정)" and m["status"] == "in_progress" and m["owner"] == "담당A" and m["due"] == "2026-10-30"
    assert m["github"] == {"number": 11, "url": "https://github.com/o/r/issues/11", "kind": "issue"} and m["link"] == "https://github.com/o/r/issues/11", "주소는 저장소+번호로 다시 만든다 (화면이 보낸 값은 무시)"
    assert "GitHub 이슈 #11에서 등록" in body and "GitHub 이슈 #11에서 등록" in (p.root / "log.md").read_text(encoding="utf-8")
    m12 = p.get("tasks", r["made"][1])[0]
    assert m12["status"] == "done" and m12["progress"] == 1.0 and m12["github"]["number"] == 12 and r["made"][1].startswith("WBS-"), m12   # 번호를 비우면 자동
    m14 = p.get("tasks", "WBS-9.1")[0]
    assert m14["parent"] == "[[WBS-9]]" and m14["status"] == "todo", "상위 작업 연결, 알 수 없는 상태는 시작 전"
    print("4) 등록 OK")

    # 5) 같은 이슈는 두 번 만들지 않고, 등록한 이슈는 후보에서 빠진다
    again = webapp.act("/api/github/register", {"p": "정수장A", "by": "담당A", "today": TODAY.isoformat(), "picks": picks[:1]})
    assert again["made"] == [] and "건너뛰어요" in again["message"]
    assert sorted(c["number"] for c in gw.candidates(cfg, p, fake)) == [15]
    bad(lambda: webapp.act("/api/github/register", {"p": "정수장A", "by": "x", "picks": [{"number": "abc", "name": "x"}]}), "번호가 올바르지")
    bad(lambda: webapp.act("/api/github/register", {"p": "정수장A", "by": "x", "picks": [{"number": 15, "name": "새 작업", "id": "WBS-9.1"}]}), "이미 있어요")
    print("5) 중복 방지 OK")

    # 6) 제외: 볼트(wbs/GitHub제외.md)에 기억 → 후보에서 빠지고 팀원도 공유, 두 번 눌러도 그대로
    ri = webapp.act("/api/github/ignore", {"p": "정수장A", "numbers": [15], "by": "담당A", "today": TODAY.isoformat()})
    assert "1건" in ri["message"] and gw.candidates(cfg, p, fake) == []
    assert p.get("wbs", "GitHub제외")[0]["numbers"] == [15]
    assert "제외할 이슈를 고르세요" in webapp.act("/api/github/ignore", {"p": "정수장A", "numbers": []})["message"]
    assert gw.ignore(p, [15], "x", TODAY) == 0, "이미 제외한 이슈는 새로 세지 않음"
    print("6) 제외 OK")

    # 7) 엑셀: 이슈 주소가 '노션 링크' 열에 하이퍼링크로 들어감
    out = TMP / "g.xlsx"
    wbs_xlsx.build(cfg, p, out, {"version": "0.0.1", "writer": "a", "phases": []}, TODAY)
    ws = load_workbook(out).worksheets[1]
    col = next(c for c in range(1, ws.max_column + 1) if ws.cell(1, c).value == "노션 링크")
    links = [ws.cell(r, col).value for r in range(3, ws.max_row + 1) if ws.cell(r, col).value]
    assert {"https://github.com/o/r/issues/11", "https://github.com/o/r/issues/14", "https://github.com/o/r/pull/20"} <= set(links), links
    print("7) 엑셀 링크 OK")


    # 8) main 커밋: PR 없이 올린 완성된 코드도 후보 — 병합 커밋·봇·PR 에 이미 들어 있는 커밋은 뺀다
    WITH_COMMITS["on"] = True
    cs, st = gw.collect(cfg, p, fake, sources=["commit"], days=0)
    assert [c["sha"] for c in cs] == ["0123456789ab", "a1b2c3d4e5f6", "b2c3d4e5f6a1"], [c["sha"] for c in cs]   # 최근 날짜순
    assert (st["commits"], st["merges"], st["bot"], st["in_pr"]) == (7, 1, 1, 2), st   # 병합 1 · 봇 1 · 스쿼시 '(#20)' + PR 기간 안의 Bob 커밋 2
    feat = next(c for c in cs if c["sha"].startswith("a1b2"))
    assert (feat["kind"], feat["name"], feat["id"], feat["owner"], feat["labels"], feat["feature"], feat["status"], feat["due"]) == (
        "commit", "AI 평가 추가", "WBS-1.5.1", "담당A", ["feat", "ai"], True, "done", "2026-10-10"), feat
    assert feat["url"] == "https://github.com/o/r/commit/a1b2c3d4e5f6" and feat["evidence"] == "본문 설명" and feat["number"] is None
    odd = next(c for c in cs if c["sha"].startswith("b2c3"))
    assert (odd["name"], odd["owner"], odd["feature"]) == ("수정", "홍길동", False), odd   # GitHub 아이디가 없으면 git 이름이 담당, 기능으로 보이지 않으면 미리 체크하지 않음
    assert next(c for c in cs if c["sha"].startswith("0123"))["feature"] is False   # docs: 는 기능이 아님
    allc = gw.candidates(cfg, p, fake, days=0)
    kinds = [c["kind"] for c in allc]
    assert kinds == sorted(kinds, key=lambda k: {"pr": 0, "commit": 1, "issue": 2}[k]) and "commit" in kinds, "PR → main 커밋 → 이슈 순"
    assert gw.collect(cfg, p, fake, sources=["issue"])[1]["commits"] == 0, "고르지 않은 곳은 읽지 않는다"

    # 8b) 등록: sha 로 주소를 다시 만들고, 이미 등록한 커밋은 건너뛰고, 후보에서 빠짐. 잘못된 sha 는 거절
    r = webapp.act("/api/github/register", {"p": "정수장A", "by": "담당A", "today": TODAY.isoformat(),
                                            "picks": [{"kind": "commit", "sha": "A1B2C3D4E5F6", "name": "AI 평가 추가", "id": "WBS-1.5.1", "owner": "담당A", "start": "2026-10-10", "due": "2026-10-10", "status": "done"}]})
    assert r["made"] == ["WBS-1.5.1"]
    mc, bc = p.get("tasks", "WBS-1.5.1")
    assert mc["github"] == {"sha": "a1b2c3d4e5f6", "url": "https://github.com/o/r/commit/a1b2c3d4e5f6", "kind": "commit"} and mc["link"].endswith("/commit/a1b2c3d4e5f6") and mc["progress"] == 1.0
    assert "GitHub 커밋 a1b2c3d에서 등록" in bc and "GitHub 커밋 a1b2c3d에서 등록" in (p.root / "log.md").read_text(encoding="utf-8")
    again = webapp.act("/api/github/register", {"p": "정수장A", "by": "x", "picks": [{"kind": "commit", "sha": "a1b2c3d4e5f6", "name": "AI 평가 추가"}]})
    assert again["made"] == []
    bad(lambda: webapp.act("/api/github/register", {"p": "정수장A", "by": "x", "picks": [{"kind": "commit", "sha": "zzz", "name": "x"}]}), "sha")
    assert "a1b2c3d4e5f6" not in [c["sha"] for c in gw.candidates(cfg, p, fake, sources=["commit"], days=0)]

    # 8c) 제외: 커밋(sha)도 기억돼 후보에서 빠지고 볼트에 남음
    n = webapp.act("/api/github/ignore", {"p": "정수장A", "shas": ["B2C3D4E5F6A1", "not-a-sha"], "by": "담당A", "today": TODAY.isoformat()})
    assert "1건" in n["message"] and p.get("wbs", "GitHub제외")[0]["shas"] == ["b2c3d4e5f6a1"]
    assert [c["sha"] for c in gw.candidates(cfg, p, fake, sources=["commit"], days=0)] == ["0123456789ab"]
    print("8) main 커밋 후보·등록·제외 OK")

    # 9) 화면: 후보 + GitHub 아이디 연결은 팝업 창(#gm)에 뜨고, 일정과 업무 화면에 바로 펼쳐지지 않는다
    ui = (ROOT / "gailab_automation" / "server" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="gm"' in ui and 'id="gmBody"' in ui and "function ghRender()" in ui and "function ghClose()" in ui
    assert "${ghCard()}" not in ui, "후보 카드를 일정과 업무 화면에 직접 넣지 않는다"
    assert "${ghMatchPanel()}" in ui[ui.index("function ghCard"):ui.index("function ghRows")], "아이디 연결 패널은 후보와 같은 창 안"
    print("9) 후보·아이디 연결 팝업 창 OK")


main()
print("ALL OK")
