"""GitHub → WBS 등록 후보: 프로젝트에 연결한 저장소의 이슈와 '병합된 PR(완성된 코드)'을 읽어 아직 WBS에 없는 것을 후보로 보여 주고,
담당자가 고른 것만 작업으로 등록한다. GitHub 아이디는 팀원 이름과 매칭해서 같은 사람이 둘로 갈라지지 않게 한다.

흐름 (후보는 저장하지 않고 요청 때마다 GitHub 에서 읽는다. 확정은 항상 사람이 한다)
  1) overview()/candidates() — 이슈 + 병합된 PR 을 후보로 바꾼다. 이미 등록했거나 '제외'한 것, 이미 WBS 번호가 있는 것은 뺀다.
  2) register()              — 고른 후보를 WBS 작업으로 등록 (이름·담당·기간·번호·상위 작업은 화면에서 고친 값).
  3) ignore()                — 'WBS 로 만들지 않을' 번호를 기억해 다시 후보로 나오지 않게 한다 (볼트의 wbs/GitHub제외.md → 팀원과 공유).
  4) match()                 — 매칭되지 않은 GitHub 아이디를 팀원 이름과 연결한다 (연결 설정의 'GitHub 아이디 표'와 같은 표).
후보 → 작업 규칙
  이름   = 제목 (앞의 번호는 작업 번호 후보로 떼어 낸다: '1.1.3 요구사항 분석' → WBS-1.1.3 · '요구사항 분석', '[WBS-2.1] API 설계' 도 같음)
  담당   = 이슈 담당자 / PR 작성자. 아이디 표에 있으면 그 이름으로 바꾼다 (없으면 아이디 그대로 → 화면에서 매칭하라고 알린다).
  main 커밋: 기본 브랜치(main)에 올라간 커밋 = 이미 완성돼 있는 코드. PR 없이 바로 올린 작업·예전 작업도 후보로 볼 수 있다. 커밋 하나가 후보 하나,
           담당 = 커밋 작성자 · 이름 = 커밋 메시지 첫 줄(feat:·fix: 같은 머리말은 떼어 냄) · 날짜 = 커밋한 날 · 상태 = 완료.
           병합(merge) 커밋·봇·PR 에 이미 들어 있는 커밋(스쿼시 '(#12)' · 같은 작성자가 PR 기간 안에 올린 커밋)은 뺀다.
  이슈   : 시작 = 만든 날 · 기한 = 마일스톤 기한 (없으면 닫은 날) · 상태 = 닫힘 → 완료, '진행'·progress 라벨 → 진행중, 그 밖 → 시작 전
  PR     : 병합된 것만 (완성된 코드). 시작 = PR 만든 날 · 기한 = 병합한 날 · 상태 = 완료. 봇(dependabot 등)은 뺀다.
           'Closes #12' 로 이슈를 닫는 PR 은 그 이슈가 이미 후보·작업이면 따로 후보로 만들지 않는다 (같은 일이 둘로 잡히지 않게).
  연결   = 작업 노트에 github(번호·주소·종류)와 link(주소)를 남긴다 → 엑셀의 '노션 링크' 열에 주소가 들어간다. 같은 번호는 두 번 등록하지 않는다.
"""
from __future__ import annotations

import datetime as dt
import re

from ..features import contrib
from ..domain import core
from ..domain.vault import Project, link, to_date

MAX_ITEMS = 100   # 이슈·PR·커밋 각각 한 번에(한 쪽에) 읽는 수 (최근 순)
MAX_PAGES = 3     # 커밋을 '전체 기간'으로 읽을 때 넘기는 쪽 수 (100건씩, 최대 300건)
SOURCES = ("issue", "pr", "commit")
FEAT_TYPES = {"feat", "feature", "add", "new"}   # 기능 추가로 보는 커밋 머리말 (feat: …)
FEAT_WORDS = re.compile(r"추가|구현|설계|개발|구축|작성|도입|신규|기능|add|implement|create", re.I)   # 머리말이 없는 커밋 메시지에서 기능으로 보는 낱말
COMMIT_TYPE = re.compile(r"^\s*(\w+)(?:\(([^)]*)\))?!?\s*:\s*(\S.*)$")   # 'feat(ai): AI 평가 추가' → feat · ai · 'AI 평가 추가'
SHA_RE = re.compile(r"[0-9a-f]{7,40}")
IGNORE_NOTE = "GitHub제외"   # 볼트 wbs/ 아래 노트 이름
PROGRESS_LABEL = re.compile(r"진행|progress|doing|wip", re.I)
CLOSES = re.compile(r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+(?:[\w.-]+/[\w.-]+)?#(\d+)", re.I)   # 'Closes #12' · 'fixes owner/repo#12'
# 제목 앞의 작업 번호. 'WBS-' 표시가 있거나, 점이 들어간 번호(1.1, 1.1.3), 또는 '1. ' 꼴일 때만 번호로 본다 ('2024 계획'의 2024 는 번호가 아님).
#   예) '1.1.3 제목' · '1.1.3. 제목' · 'WBS-1.1.3 제목' · '[WBS-2.1] 제목' · 'WBS-2.1: 제목' · '1. 제목'
TITLE_IDS = [re.compile(r"^\s*\[?\s*WBS[-\s]?(\d+(?:\.\d+)*)\s*\]?\s*[.:)\-]?\s+(\S.*)$", re.I),
             re.compile(r"^\s*(\d+(?:\.\d+)+)\s*[.:)\-]?\s+(\S.*)$"),
             re.compile(r"^\s*(\d+)\.\s+(\S.*)$")]


def available_repo(cfg: dict, p: Project) -> str:
    repo = core.github_repo(cfg, p)
    if not repo:
        raise SystemExit("이 프로젝트에 연결된 GitHub 저장소가 없어요. 연결 설정 → GitHub에서 저장소를 연결하세요.")
    return repo


# 제목에서 작업 번호 후보와 이름을 나눈다. 예: '1.1.3 요구사항 분석' → ('WBS-1.1.3', '요구사항 분석'), '로그인 만들기' → ('', '로그인 만들기')
def split_title(title: str) -> tuple[str, str]:
    for pat in TITLE_IDS:
        m = pat.match(title or "")
        if m:
            return f"WBS-{m.group(1)}", m.group(2).strip()
    return "", (title or "").strip()


def registered_numbers(p: Project) -> set[int]:
    """이미 WBS 작업으로 등록한 이슈·PR 번호 (이슈와 PR 은 번호를 함께 쓴다)."""
    return {int(m["github"]["number"]) for m in p.tasks().values() if isinstance(m.get("github"), dict) and str(m["github"].get("number", "")).isdigit()}


def ignored_numbers(p: Project) -> set[int]:
    got = p.get("wbs", IGNORE_NOTE)
    return {int(x) for x in ((got[0].get("numbers") if got else None) or [])}


def ignored_shas(p: Project) -> set[str]:
    got = p.get("wbs", IGNORE_NOTE)
    return {str(x).lower() for x in ((got[0].get("shas") if got else None) or [])}


def registered_shas(p: Project) -> set[str]:
    """이미 WBS 작업으로 등록한 커밋 sha."""
    return {str(m["github"]["sha"]).lower() for m in p.tasks().values() if isinstance(m.get("github"), dict) and m["github"].get("sha")}


def ignore(p: Project, numbers: list[int], by: str, today: dt.date, shas: list[str] | None = None) -> int:
    """'WBS 로 만들지 않을' 이슈·PR 번호와 커밋(sha)을 기억한다 (이미 있던 것은 그대로). 반환: 새로 제외한 개수."""
    have, have_sha = ignored_numbers(p), ignored_shas(p)
    new = sorted({int(n) for n in numbers} - have)
    new_sha = sorted({str(x).lower() for x in (shas or []) if SHA_RE.fullmatch(str(x).lower())} - have_sha)
    allnum, allsha = sorted(have | set(new)), sorted(have_sha | set(new_sha))
    p.put("wbs", IGNORE_NOTE, {"type": "wbs_github_ignore", "numbers": allnum, "shas": allsha, "updated": today.isoformat(), "by": by or ""},
          "# WBS 후보에서 제외한 GitHub 이슈·PR·커밋\n\n" + ", ".join([f"#{n}" for n in allnum] + [x[:7] for x in allsha]) + "\n")
    if new or new_sha:
        p.log(f"GitHub {', '.join(['#' + str(n) for n in new] + [x[:7] for x in new_sha])} 을(를) WBS 후보에서 제외 (by {by or '-'})", today)
    return len(new) + len(new_sha)


def _labels(item: dict) -> list[str]:
    return [l.get("name", "") if isinstance(l, dict) else str(l) for l in item.get("labels") or []]


def _evidence(item: dict) -> str:
    return re.sub(r"\s+", " ", (item.get("body") or "")).strip()[:140]


# 이슈 하나 → 후보 한 건. owners: {GitHub 아이디(소문자): 이름}
def to_candidate(issue: dict, repo: str, owners: dict[str, str]) -> dict:
    num = int(issue["number"])
    ident, name = split_title(issue.get("title") or "")
    assignee = ((issue.get("assignee") or {}).get("login") or "")
    labels = _labels(issue)
    ms = issue.get("milestone") or {}
    closed = issue.get("state") == "closed"
    due = to_date(ms.get("due_on")) or (to_date(issue.get("closed_at")) if closed else None)
    status = "done" if closed else ("in_progress" if any(PROGRESS_LABEL.search(x) for x in labels) else "todo")
    return {"kind": "issue", "number": num, "title": issue.get("title") or "", "name": name, "id": ident, "url": f"https://github.com/{repo}/issues/{num}",
            "state": issue.get("state") or "open", "assignee": assignee, "owner": owners.get(assignee.lower(), assignee),
            "start": (to_date(issue.get("created_at")) or dt.date.today()).isoformat(), "due": due.isoformat() if due else "",
            "status": status, "labels": labels, "milestone": ms.get("title") or "", "evidence": _evidence(issue), "prs": []}


# 병합된 PR 하나 → 후보 한 건. 작성자가 담당, 만든 날이 시작, 병합한 날이 기한, 상태는 완료.
def pr_candidate(pr: dict, repo: str, owners: dict[str, str]) -> dict:
    num = int(pr["number"])
    ident, name = split_title(pr.get("title") or "")
    author = ((pr.get("user") or {}).get("login") or "")
    merged = to_date(pr.get("merged_at"))
    return {"kind": "pr", "number": num, "title": pr.get("title") or "", "name": name, "id": ident, "url": f"https://github.com/{repo}/pull/{num}",
            "state": "merged", "assignee": author, "owner": owners.get(author.lower(), author),
            "start": (to_date(pr.get("created_at")) or merged or dt.date.today()).isoformat(), "due": merged.isoformat() if merged else "",
            "status": "done", "labels": _labels(pr), "milestone": (pr.get("milestone") or {}).get("title") or "", "evidence": _evidence(pr), "prs": []}


# main 커밋 하나 → 후보 한 건. 담당 = 커밋 작성자(GitHub 아이디, 없으면 git 이름), 이름 = 메시지 첫 줄(머리말 제외), 날짜 = 커밋한 날, 상태 = 완료.
# feature: 기능 추가로 보이는 커밋(feat: 머리말 또는 '추가·구현·설계…' 낱말) → 화면에서 기본으로 체크한다.
def commit_candidate(c: dict, repo: str, owners: dict[str, str]) -> dict:
    sha = str(c["sha"]).lower()
    msg = ((c.get("commit") or {}).get("message") or "").strip()
    first, _, rest = msg.partition("\n")
    m = COMMIT_TYPE.match(first)
    ctype, scope, text = (m.group(1).lower(), m.group(2) or "", m.group(3).strip()) if m else ("", "", first.strip())
    ident, name = split_title(text)
    who = ((c.get("author") or {}).get("login") or ((c.get("commit") or {}).get("author") or {}).get("name") or "")
    day = to_date(((c.get("commit") or {}).get("author") or {}).get("date")) or dt.date.today()
    return {"kind": "commit", "number": None, "sha": sha, "title": first.strip(), "name": name, "id": ident, "url": f"https://github.com/{repo}/commit/{sha}",
            "state": "merged", "assignee": who, "owner": owners.get(who.lower(), who), "start": day.isoformat(), "due": day.isoformat(), "status": "done",
            "labels": [x for x in (ctype, scope) if x], "milestone": "", "evidence": re.sub(r"\s+", " ", rest).strip()[:140], "prs": [],
            "feature": ctype in FEAT_TYPES or (not ctype and bool(FEAT_WORDS.search(text)))}


# GitHub 의 시각 문자열 → 시각 (비교용). 예: '2026-10-08T10:00:00Z'
def _when(v) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None


# PR 이 닫는(또는 제목에서 가리키는) 이슈 번호들. 예: 'Closes #12', 'fixes o/r#7' → {12, 7}, 제목의 '(#12)' → {12}
def linked_issues(pr: dict) -> set[int]:
    text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
    return {int(n) for n in CLOSES.findall(text)} | {int(n) for n in re.findall(r"\(#(\d+)\)", pr.get("title") or "")}


def _owners(cfg: dict, p: Project) -> dict[str, str]:
    return {login.lower(): name for name, login in contrib.github_ids(cfg["_base"], p.name).items()}


# 후보 목록과 '왜 이만큼인지' 통계. 후보가 비었을 때 화면이 이유를 숫자로 보여 줄 수 있게 읽은 수와 뺀 수를 센다.
#   sources: 어디서 가져올지(issue·pr·commit), days: 커밋을 읽는 기간(0 이면 전체: 최근 순 최대 300건).
#   stats: issues · prs(닫힌 PR) · merged(그중 병합됨) · commits(읽은 main 커밋) · done(이미 등록) · ignored(제외함) · has_id(제목 번호가 이미 WBS 에 있음)
#          · bot · linked(PR 이 닫는 이슈에 합침) · merges(병합 커밋) · in_pr(이미 PR 에 들어 있는 커밋)
def collect(cfg: dict, p: Project, fetch=None, sources=SOURCES, days: int = 0) -> tuple[list[dict], dict]:
    repo = available_repo(cfg, p)
    get = fetch or core.github_get
    want = set(sources or SOURCES) & set(SOURCES)
    owners = _owners(cfg, p)
    done, ign = registered_numbers(p), ignored_numbers(p)
    skip = done | ign
    done_sha, ign_sha = registered_shas(p), ignored_shas(p)
    have_ids = set(p.tasks())   # 제목의 작업 번호가 이미 WBS 에 있으면 이미 관리 중인 일
    st = {"issues": 0, "prs": 0, "merged": 0, "commits": 0, "done": 0, "ignored": 0, "has_id": 0, "bot": 0, "linked": 0, "merges": 0, "in_pr": 0}
    out: list[dict] = []
    # 이슈
    if "issue" in want:
        for i in get(f"/repos/{repo}/issues?state=all&per_page={MAX_ITEMS}&sort=updated&direction=desc"):
            if "pull_request" in i:
                continue
            st["issues"] += 1
            n = int(i["number"])
            if n in done:
                st["done"] += 1
            elif n in ign:
                st["ignored"] += 1
            else:
                c = to_candidate(i, repo, owners)
                if c["id"] in have_ids:
                    st["has_id"] += 1
                else:
                    out.append(c)
    shown = {c["number"]: c for c in out}
    # 병합된 PR (커밋 중복 판단에도 쓰므로 커밋만 고른 경우에도 읽는다)
    pr_info: list[tuple[str, dt.datetime | None, dt.datetime | None]] = []   # (작성자, 만든 때, 병합한 때)
    pr_numbers: set[int] = set()
    if want & {"pr", "commit"}:
        pulls = get(f"/repos/{repo}/pulls?state=closed&per_page={MAX_ITEMS}&sort=updated&direction=desc")
        st["prs"] = len(pulls)
        for pr in pulls:
            if not pr.get("merged_at"):
                continue
            st["merged"] += 1
            n = int(pr["number"])
            pr_numbers.add(n)
            pr_info.append((((pr.get("user") or {}).get("login") or "").lower(), _when(pr.get("created_at")), _when(pr.get("merged_at"))))
            if "pr" not in want:
                continue
            if (pr.get("user") or {}).get("type") == "Bot":
                st["bot"] += 1
            elif n in done:
                st["done"] += 1
            elif n in ign:
                st["ignored"] += 1
            else:
                links = linked_issues(pr)
                if links & (skip | set(shown)):   # 같은 일을 이슈가 이미 나타냄 → 따로 후보로 만들지 않고, 이슈 후보에 'PR #n 병합'을 붙인다
                    for m in links & set(shown):
                        shown[m]["prs"].append(n)
                    st["linked"] += 1
                    continue
                c = pr_candidate(pr, repo, owners)
                if c["id"] in have_ids:
                    st["has_id"] += 1
                else:
                    out.append(c)
    # main(기본 브랜치) 커밋: 이미 완성돼 올라간 코드
    if "commit" in want:
        since = f"&since={(dt.date.today() - dt.timedelta(days=days)).isoformat()}T00:00:00Z" if days else ""
        commits: list[dict] = []
        for page in range(1, (1 if days else MAX_PAGES) + 1):
            got = get(f"/repos/{repo}/commits?per_page={MAX_ITEMS}{since}&page={page}")
            commits += got
            if len(got) < MAX_ITEMS:
                break
        for cm in commits:
            st["commits"] += 1
            sha = str(cm["sha"]).lower()
            msg = ((cm.get("commit") or {}).get("message") or "").strip()
            first = msg.partition("\n")[0]
            who = (cm.get("author") or {}).get("login") or ""
            if len(cm.get("parents") or []) > 1 or first.startswith("Merge "):
                st["merges"] += 1
            elif (cm.get("author") or {}).get("type") == "Bot" or who.endswith("[bot]") or not first:
                st["bot"] += 1
            elif sha in done_sha:
                st["done"] += 1
            elif sha in ign_sha:
                st["ignored"] += 1
            else:
                m = re.search(r"\(#(\d+)\)\s*$", first)   # 스쿼시 병합: '제목 (#12)' = PR 12 번 그 자체
                when = _when(((cm.get("commit") or {}).get("author") or {}).get("date"))
                inside = bool(m and int(m.group(1)) in pr_numbers) or any(
                    a == who.lower() and who and s_ and e_ and when and s_ <= when <= e_ for a, s_, e_ in pr_info)   # 같은 작성자가 PR 기간 안에 올린 커밋
                if inside:
                    st["in_pr"] += 1
                    continue
                c = commit_candidate(cm, repo, owners)
                if c["id"] in have_ids:
                    st["has_id"] += 1
                else:
                    out.append(c)
    out.sort(key=lambda c: c["due"] or c["start"], reverse=True)   # 최근 것부터
    out.sort(key=lambda c: {"pr": 0, "commit": 1, "issue": 2}[c["kind"]])   # 완성된 코드(PR)·main 커밋을 먼저, 이슈는 뒤
    return out, st


def candidates(cfg: dict, p: Project, fetch=None, sources=SOURCES, days: int = 0) -> list[dict]:
    return collect(cfg, p, fetch, sources, days)[0]


# 화면용: 후보 + 매칭 안 된 GitHub 아이디(건수 포함) + 고를 수 있는 팀원 이름들.
def overview(cfg: dict, p: Project, fetch=None, sources=SOURCES, days: int = 0) -> dict:
    cs, stats = collect(cfg, p, fetch, sources, days)
    mapped = {l.lower() for l in contrib.github_ids(cfg["_base"], p.name).values()}
    count: dict[str, list] = {}   # 소문자 아이디 → [처음 본 표기, 건수]  (GitHub 아이디는 대소문자를 구분하지 않는다)
    for c in cs:
        k = c["assignee"].lower()
        if k and k not in mapped:
            count.setdefault(k, [c["assignee"], 0])[1] += 1
    members = sorted({str(x).strip() for m in p.tasks().values() for x in str(m.get("owner") or "").split(",") if x.strip()} | set(contrib.github_ids(cfg["_base"], p.name)))
    return {"candidates": cs, "stats": stats, "repo": available_repo(cfg, p), "unmatched": [{"login": v[0], "count": v[1]} for v in sorted(count.values(), key=lambda v: -v[1])], "members": members}


# GitHub 아이디를 팀원 이름과 연결한다 ('GitHub 아이디 표'에 한 줄 추가). 한 이름에는 아이디 하나, 한 아이디에는 이름 하나만 (겹치면 거절).
def match(cfg: dict, p: Project, login: str, name: str, by: str, today: dt.date) -> str:
    login, name = (login or "").strip().lstrip("@"), (name or "").strip()
    if not login or not name:
        raise SystemExit("GitHub 아이디와 팀원 이름을 모두 정하세요.")
    if len(name) > 40:
        raise SystemExit("팀원 이름은 40자 이내로 입력하세요.")
    ids = contrib.github_ids(cfg["_base"], p.name)
    owner_of = {l.lower(): n for n, l in ids.items()}
    if login.lower() in owner_of and owner_of[login.lower()] != name:
        raise SystemExit(f"'{login}'은(는) 이미 '{owner_of[login.lower()]}'님과 연결돼 있어요. 연결 설정의 GitHub 아이디 표에서 바꾸세요.")
    if name in ids and ids[name].lower() != login.lower():
        raise SystemExit(f"'{name}'님은 이미 GitHub 아이디 '{ids[name]}'와 연결돼 있어요 (한 사람에 아이디 하나만 쓸 수 있어요). 연결 설정의 아이디 표에서 바꾸세요.")
    ids[name] = login
    contrib.save_ids(cfg["_base"], p.name, ids)
    p.log(f"GitHub 아이디 {login} = {name} 연결 (by {by or '-'})", today)
    return f"GitHub 아이디 '{login}'을(를) '{name}'님과 연결했어요."


# 고른 후보를 작업으로 등록한다. picks: [{number | sha, kind, name, id, owner, start, due, parent, status}] (화면에서 고친 값).
# 주소는 믿지 않고 저장소 + 번호(커밋은 sha) + 종류로 다시 만든다. 이미 등록한 것은 건너뛴다. 반환: 만든 작업 번호 목록.
def register(cfg: dict, p: Project, picks: list[dict], by: str, today: dt.date) -> list[str]:
    repo = available_repo(cfg, p)
    seen, seen_sha = registered_numbers(p), registered_shas(p)   # 이미 등록했거나 이번에 등록한 것
    made: list[str] = []
    for pk in picks:
        kind = pk.get("kind") if pk.get("kind") in SOURCES else "issue"
        if kind == "commit":
            sha = str(pk.get("sha") or "").strip().lower()
            if not SHA_RE.fullmatch(sha):
                raise SystemExit("커밋 번호(sha)가 올바르지 않아요.")
            if sha in seen_sha:
                continue
            seen_sha.add(sha)
            url, what, ref = f"https://github.com/{repo}/commit/{sha}", f"커밋 {sha[:7]}", {"sha": sha}
        else:
            try:
                num = int(pk.get("number"))
            except (TypeError, ValueError):
                raise SystemExit("이슈·PR 번호가 올바르지 않아요.") from None
            if num in seen:
                continue
            seen.add(num)
            url = f"https://github.com/{repo}/{'pull' if kind == 'pr' else 'issues'}/{num}"
            what, ref = (f"PR #{num}" if kind == "pr" else f"이슈 #{num}"), {"number": num}
        tid = core.add_task(cfg, p, pk.get("name"), by, today, owner=pk.get("owner") or "", start=pk.get("start") or "", due=pk.get("due") or "",
                            task_id=(pk.get("id") or "").strip(), force=True, parent=pk.get("parent") or "")
        meta, body = p.get("tasks", tid)
        status = pk.get("status") if pk.get("status") in ("todo", "in_progress", "done") else "todo"
        meta["status"] = status
        if status == "done":
            meta["progress"] = 1.0
        meta["github"], meta["link"] = {**ref, "url": url, "kind": kind}, url
        p.put("tasks", tid, meta, body + f"- {today} GitHub {what}에서 등록 ({url})\n")
        p.log(f"{link(tid)} GitHub {what}에서 등록 (by {by})", today)
        made.append(tid)
    return made
