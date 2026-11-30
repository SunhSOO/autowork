"""팀 기여도 계산 (관리자 화면용). 합산 점수·순위는 만들지 않고 항목별 숫자만 보여 준다.

두 종류의 자료를 사람(이름)별로 모으고, 마지막에 항목별 비중의 가중 평균으로 '종합 기여도(%)'를 계산한다 (shares).
  업무(노트 기준)   : 담당 작업 수·완료·진행·기한 초과 — 볼트 tasks/ 의 담당·상태·기한
  개발(GitHub 기준) : 커밋 수, PR 수(병합 수), 코드 리뷰(승인 수 / 의견 수)
노트의 담당자 이름과 GitHub 아이디는 서로 달라서, 연결 설정의 'GitHub 아이디 표'(이름 → 아이디)로 이어 준다.
숫자는 일의 크기·난이도를 반영하지 못하므로 참고용이다. 종합 기여도도 같은 이유로 단순 계산 값일 뿐이다.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from ..domain import core
from ..server import settings as local_settings
from ..domain.vault import Project, to_date

COMMIT_PAGES, PR_PAGES, REVIEW_PRS = 10, 5, 60   # GitHub 호출 상한: 커밋 페이지 수, PR 페이지 수, 리뷰를 읽는 PR 수 (넘으면 truncated)
DAY_CHOICES = (30, 90, 0)                        # 화면의 기간 선택 (0 = 전체)


def owners_of(value) -> list[str]:
    """담당 칸의 이름들. 예: '신은지, 권현재' → ['신은지', '권현재']"""
    return [x.strip() for x in str(value or "").split(",") if x.strip()]


def task_stats(p: Project, today: dt.date) -> dict[str, dict]:
    """사람별 담당 작업 현황 {이름: {total, done, doing, todo, late, tasks[]}}. 담당자가 여러 명이면 각자에게 센다."""
    out: dict[str, dict] = {}
    for tid, m in sorted(p.tasks().items()):
        due = to_date(m.get("due"))
        late = bool(due and due < today and m.get("status") != "done")
        for name in owners_of(m.get("owner")):
            s = out.setdefault(name, {"total": 0, "done": 0, "doing": 0, "todo": 0, "late": 0, "tasks": []})
            s["total"] += 1
            key = {"done": "done", "in_progress": "doing"}.get(m.get("status"), "todo")
            s[key] += 1
            s["late"] += late
            s["tasks"].append({"id": tid, "name": m.get("name"), "status": m.get("status"), "due": str(m.get("due") or ""), "late": late})
    return out


def _mine(base, project) -> dict:
    """프로젝트별 팀 기여도 설정 {github_ids, weights}. 저장 위치: contrib.projects.<프로젝트>."""
    return ((local_settings.load(base).get("contrib") or {}).get("projects") or {}).get(project) or {}


def github_ids(base, project=None) -> dict[str, str]:
    """연결 설정에 저장된 {이름: GitHub 아이디}. 프로젝트마다 따로 저장한다.
    아직 이 프로젝트에 저장한 적이 없으면, 프로젝트별로 나누기 전에 저장했던 공통 표를 보여 준다 (저장하면 그때부터 이 프로젝트만의 표)."""
    mine = _mine(base, project).get("github_ids")
    if mine is not None:
        return dict(mine)
    return dict((local_settings.load(base).get("contrib") or {}).get("github_ids") or {})


def save_ids(base, project, ids: dict) -> None:
    """이 프로젝트의 GitHub 아이디 표를 저장한다 (다른 프로젝트·가중치는 그대로 둠)."""
    data = local_settings.load(base)
    data.setdefault("contrib", {}).setdefault("projects", {}).setdefault(project, {})["github_ids"] = ids
    local_settings.save(base, data)


def parse_ids(text: str) -> dict[str, str]:
    """'이름 = 아이디' 한 줄씩 → {이름: 아이디}. 구분은 = : 탭 중 아무거나. 예: '신은지 = gm2256'"""
    out = {}
    for line in (text or "").splitlines():
        for sep in ("=", ":", "\t"):
            if sep in line:
                name, _, login = line.partition(sep)
                if name.strip() and login.strip():
                    out[name.strip()] = login.strip().lstrip("@")
                break
    return out


def _pages(fetch, path: str, cap: int, stop=None):
    """100개씩 페이지를 넘겨 모은다. stop(rows) 가 True 면 거기서 멈춘다 (기간을 벗어난 PR 부터는 읽지 않음). → (행들, 호출 수)"""
    out, calls = [], 0
    for page in range(1, cap + 1):
        rows = fetch(f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
        calls += 1
        out += rows
        if len(rows) < 100 or (stop and stop(rows)):
            break
    return out, calls


def github_counts(repo: str, days: int, fetch=None) -> dict:
    """GitHub 에서 기간 안의 커밋·PR·리뷰를 아이디(소문자)별로 센다. fetch 는 core.github_get 과 같은 모양 (시험에서 가짜로 바꿔 끼움).
    호출 수는 커밋 ≤10 + PR ≤5 + PR 마다 1(≤60). 호출이 막히면(한도 초과 등) SystemExit 이 그대로 올라간다."""
    fetch = fetch or core.github_get
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ") if days else ""
    calls, truncated = 0, False
    users: dict[str, dict] = {}

    def u(login: str) -> dict:
        return users.setdefault(login.lower(), {"commits": 0, "prs": 0, "merged": 0, "approved": 0, "opinions": 0, "pr_list": []})

    commits, c = _pages(fetch, f"/repos/{repo}/commits" + (f"?since={since}" if since else ""), COMMIT_PAGES)
    calls += c
    truncated |= len(commits) >= COMMIT_PAGES * 100
    for x in commits:
        login = (x.get("author") or {}).get("login") or ((x.get("commit") or {}).get("author") or {}).get("name")
        if login:   # GitHub 계정과 이어지지 않은 커밋은 커밋 작성자 이름으로 센다
            u(login)["commits"] += 1

    def old(rows):
        return bool(since) and rows and min(r["created_at"] for r in rows) < since   # 이 페이지에 기간 밖 PR 이 있으면 더 읽을 필요 없음

    prs, c = _pages(fetch, f"/repos/{repo}/pulls?state=all&sort=created&direction=desc", PR_PAGES, old)
    calls += c
    truncated |= len(prs) >= PR_PAGES * 100 and not old(prs)
    prs = [x for x in prs if not since or x["created_at"] >= since]
    for x in prs:
        s = u((x.get("user") or {}).get("login") or "?")
        s["prs"] += 1
        s["merged"] += bool(x.get("merged_at"))
        if len(s["pr_list"]) < 5:
            s["pr_list"].append({"number": x["number"], "title": x["title"], "state": "merged" if x.get("merged_at") else x["state"], "url": x.get("html_url")})

    for x in prs[:REVIEW_PRS]:
        author = ((x.get("user") or {}).get("login") or "").lower()
        reviews = fetch(f"/repos/{repo}/pulls/{x['number']}/reviews?per_page=100")
        calls += 1
        for r in reviews:
            who = ((r.get("user") or {}).get("login") or "").lower()
            if not who or who == author or r.get("state") == "PENDING" or (since and (r.get("submitted_at") or "") < since):
                continue   # 자기 PR 에 단 리뷰, 제출 전 리뷰, 기간 밖 리뷰는 세지 않는다
            if r.get("state") == "APPROVED":
                u(who)["approved"] += 1
            elif r.get("state") in ("COMMENTED", "CHANGES_REQUESTED"):
                u(who)["opinions"] += 1
    truncated |= len(prs) > REVIEW_PRS
    return {"users": users, "api_calls": calls, "truncated": truncated, "days": days}


def _cache_file(cfg: dict, p: Project, days: int) -> Path:
    return Path(cfg["files_dir"]) / p.name / ".기여도" / f"github-{days}.json"   # 점(.)으로 시작해 문서 파일 목록에는 보이지 않는다


def _github(cfg: dict, p: Project, days: int, refresh: bool, fetch) -> tuple[dict | None, str]:
    """GitHub 집계 (캐시 우선). → (집계 또는 None, 안내 문구). 새로고침을 누르거나 캐시가 없을 때만 GitHub 를 부른다 (호출 한도 아끼기)."""
    repo = core.github_repo(cfg, p)
    if not repo:
        return None, "GitHub 저장소가 연결되지 않아 개발 칸은 비어 있어요. 연결 설정 → GitHub에서 이 프로젝트의 저장소를 입력하세요."
    f = _cache_file(cfg, p, days)
    cached = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
    if cached and cached.get("repo") != repo:
        cached = None
    if cached and not refresh:
        return cached, ""
    try:
        data = {**github_counts(repo, days, fetch), "repo": repo, "fetched_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M")}
    except SystemExit as e:   # 한도 초과·인증 실패 등: 있으면 예전 결과를 보여 주고 이유를 알린다
        return cached, f"GitHub 에서 가져오지 못했어요: {e}" + (" (저장된 예전 결과를 보여 줘요)" if cached else "")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data, ""


# 종합 기여도에 쓰는 항목과 값을 꺼내는 규칙. 코드 리뷰는 승인+의견을 합친 수. 항목을 추가하면 화면(index.html)의 가중치 입력 칸도 같이 늘려야 한다.
METRICS = (
    ("담당", lambda r: r["tasks"]["total"]),
    ("완료", lambda r: r["tasks"]["done"]),
    ("커밋", lambda r: (r["github"] or {}).get("commits", 0)),
    ("PR", lambda r: (r["github"] or {}).get("prs", 0)),
    ("리뷰", lambda r: (r["github"] or {}).get("approved", 0) + (r["github"] or {}).get("opinions", 0)),
)
DEV_METRICS = ("커밋", "PR", "리뷰")   # GitHub 자료가 있는 사람에게만 해당되는 항목


def clean_weights(raw) -> dict[str, float]:
    """화면에서 보낸 항목별 가중치를 검사한다 (0~10, 빠진 항목은 1). 0 이면 그 항목은 계산에서 빠진다."""
    out = {}
    for key, _ in METRICS:
        try:
            v = float((raw or {}).get(key, 1))
        except (TypeError, ValueError):
            raise SystemExit("가중치는 숫자로 입력하세요.") from None
        if not 0 <= v <= 10:
            raise SystemExit("가중치는 0~10 사이로 입력하세요. (0 = 그 항목은 계산하지 않음)")
        out[key] = int(v) if v == int(v) else round(v, 2)
    return out


def get_weights(base, project=None) -> dict[str, float]:
    """이 프로젝트에 저장된 가중치 (프로젝트마다 따로. 저장한 적이 없으면 예전 공통 값, 그것도 없으면 모두 1)."""
    mine = _mine(base, project).get("weights")
    return clean_weights(mine if mine is not None else (local_settings.load(base).get("contrib") or {}).get("weights"))


def save_weights(base, project, weights: dict) -> None:
    """이 프로젝트의 가중치를 이 PC 설정에 저장한다 (다른 프로젝트·GitHub 아이디 표는 그대로 둠)."""
    data = local_settings.load(base)
    data.setdefault("contrib", {}).setdefault("projects", {}).setdefault(project, {})["weights"] = weights
    local_settings.save(base, data)


def shares(rows: list[dict], weights: dict | None = None) -> dict | None:
    """종합 기여도(%): 항목별 '팀 대비 내 비중'을 가중 평균한 값을 전체 100%로 맞춘 것.
    - 개발 항목(커밋·PR·리뷰)은 GitHub 자료가 있는 사람들 사이에서만 비중을 구하고, 자료가 없는 사람은 업무 항목(담당·완료)만으로 계산한다.
    - 가중치가 0 이거나 해당자 전체의 합이 0 인 항목은 계산에서 뺀다. 계산할 항목이 없으면 None.
    예: 담당 [2,2,2] → 각 33.3%, 커밋 [3,0] → 100/0%. 연결된 X 는 (담당·완료·커밋…) 평균, 미연결 Y 는 (담당·완료) 평균, 마지막에 합이 100 이 되게 비율 조정."""
    w = clean_weights(weights)
    parts: dict[str, dict] = {r["name"]: {} for r in rows}
    used = []
    for key, get in METRICS:
        if w[key] <= 0:
            continue
        pool = [r for r in rows if key not in DEV_METRICS or r["github"] is not None]
        total = sum(get(r) for r in pool)
        if total <= 0:
            continue
        used.append(key)
        for r in pool:
            parts[r["name"]][key] = 100 * get(r) / total
    if not used:
        return None
    raw = {}
    for r in rows:
        ks = [k for k in used if k in parts[r["name"]]]   # 이 사람에게 해당되는 항목
        wsum = sum(w[k] for k in ks)
        raw[r["name"]] = sum(w[k] * parts[r["name"]][k] for k in ks) / wsum if wsum else 0
    whole = sum(raw.values()) or 1
    people = [{"name": r["name"], "linked": r["github"] is not None,
               "parts": {k: round(parts[r["name"]][k], 1) for k in used if k in parts[r["name"]]},
               "total": round(100 * raw[r["name"]] / whole, 1)} for r in rows]
    return {"metrics": used, "people": people, "weights": w, "dev_excluded": any(not x["linked"] for x in people) and any(m in used for m in DEV_METRICS)}


def build(cfg: dict, p: Project, days: int, today: dt.date, refresh: bool = False, fetch=None, weights: dict | None = None) -> dict:
    """팀 기여도 화면 데이터. 사람은 이름순으로 나열한다. weights 를 주면 그 가중치로, 없으면 저장된 가중치(없으면 모두 1)로 종합 기여도를 계산한다."""
    if days not in DAY_CHOICES:
        raise SystemExit("기간은 30일, 90일, 전체 중에서 고르세요.")
    base = cfg["_base"]
    ids = github_ids(base, p.name)
    tasks = task_stats(p, today)
    names = sorted(set(tasks) | set(ids))
    gh, note = _github(cfg, p, days, refresh, fetch)
    users = (gh or {}).get("users", {})
    linked = {v.lower() for v in ids.values()}
    rows = []
    for n in names:
        t = tasks.get(n) or {"total": 0, "done": 0, "doing": 0, "todo": 0, "late": 0, "tasks": []}
        login = ids.get(n, "")
        g = users.get(login.lower(), {}) if login and gh else None
        rows.append({"name": n, "tasks": {k: v for k, v in t.items() if k != "tasks"}, "task_list": t["tasks"], "login": login,
                     "github": None if g is None else {k: g.get(k, 0) for k in ("commits", "prs", "merged", "approved", "opinions")},
                     "pr_list": (g or {}).get("pr_list", [])})
    unlinked = sorted(((k, v["commits"] + v["prs"] + v["approved"] + v["opinions"]) for k, v in users.items() if k not in linked), key=lambda x: -x[1])[:8]
    w = clean_weights(weights) if weights is not None else get_weights(base, p.name)
    return {"days": days, "rows": rows, "weights": w, "shares": shares(rows, w), "note": note, "unlinked": [{"login": k, "activity": n} for k, n in unlinked],
            "github": None if not gh else {"repo": gh.get("repo"), "fetched_at": gh.get("fetched_at"), "api_calls": gh.get("api_calls"), "truncated": gh.get("truncated")}}
