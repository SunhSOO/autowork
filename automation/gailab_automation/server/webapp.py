"""버튼으로 쓰는 화면 (로컬 웹 앱).

실행: start.bat 더블클릭  또는  python -m gailab_automation.server.webapp
→ 브라우저에 http://127.0.0.1:8765 가 열립니다. 이 컴퓨터에서만 접속됩니다.
추가 설치 없이 파이썬 기본 기능만 사용합니다.
"""
from __future__ import annotations

import base64
from html import escape as html_escape
import datetime as dt
import json
import re
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlparse, urlencode

from ..assistant import actions
from . import admin
from ..features import ai_eval, contrib, dashboard, overview, wbs_xlsx
from ..domain import core
from ..integrations import github_wbs, kordoc, vault_sync
from ..integrations import weekly   # 주간보고 서버: 로그인·회원가입·주간보고 화면 중계
from ..domain.extract import parse_eml
from ..domain.vault import broken_notes, to_date, unlink
from ..domain.llm import claude_cli, claude_login

# 이 폴더 (server/): 화면 파일 web/index.html 을 여기서 읽는다.
HERE = Path(__file__).resolve().parent
# 고정 포트. 이미 쓰는 중이면 새로 띄우지 않고 기존 창을 연다 (main). 두 개를 동시에 띄우려면 코드에서 바꿔야 한다.
PORT = 8765
# 요청 처리와 노트 쓰기를 한 번에 하나씩 하게 하는 잠금 (노트 파일을 동시에 쓰지 않기 위해). 동기화는 노트 하나를 읽고 쓸 때만 이 잠금을 잠깐 잡는다.
LOCK = threading.Lock()  # 파일 쓰기가 겹치지 않도록 한 번에 한 요청씩 처리
# 현재 설정. 연결 설정을 저장하면 _reload 가 통째로 다시 읽어 채운다 (객체는 그대로 두고 내용만 교체해서 다른 곳의 참조가 유지됨).
CFG: dict = {}


# ---------------- 공통 ----------------
# 요청의 기준 날짜(시연용). 없으면 오늘.
def _today(v) -> dt.date:
    return dt.date.fromisoformat(v) if v else dt.date.today()


# 요청의 프로젝트 이름으로 프로젝트를 연다 (이름이 없으면 첫 프로젝트).
def _proj(name):
    return core.project(CFG, name or None)


# 업로드된 글자 파일 해독: utf-8(BOM 포함) → cp949(한글 윈도우 메모장) → 깨진 글자는 대체.
def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp949"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace")


# 화면으로 보낼 값은 문자열로 (날짜 객체는 JSON 으로 못 보냄). None 은 그대로.
def _s(d) -> str | None:
    return str(d) if d is not None else None


# ---------------- 화면 데이터 ----------------
# 프로젝트별 '드라이브에서 가져오기' 진행 상태. 화면은 상태를 읽어 안내 문구만 보여 준다.
PULL: dict[str, dict] = {}  # 프로젝트별 드라이브 가져오기 상태 {status: running|done|error, message}


# 가져오기 결과를 사람이 읽는 한 줄로.
def _pull_message(r: dict) -> str:
    n = len(r["downloaded"])
    if n:
        msg = f"드라이브에서 {n}개 파일을 가져왔어요."
    elif len(r["missing_folders"]) == len(core.PULL_DIRS):
        msg = "드라이브에 이 프로젝트 폴더가 아직 없어요. (파일을 올리면 만들어져요)"
    else:
        msg = f"새로 가져올 파일이 없어요. (이미 {r['already']}개 있음)"
    if r["too_big"]:
        msg += f" 100MB가 넘는 {len(r['too_big'])}개는 건너뛰었어요."
    return msg


# 백그라운드 실행: 파일을 받고, 기록(log.md)은 잠금 안에서 한 번만 쓴다. 실패해도 화면은 계속 쓸 수 있게 error 상태만 남긴다.
def _pull_run(p) -> None:
    """백그라운드: 드라이브에서 로컬에 없는 파일을 내려받는다. (기록은 잠금 안에서 한 번만)"""
    try:
        r = core.drive_pull(CFG, p, log=False)
        if r["downloaded"] and not core.vault_readonly(CFG):
            with LOCK:
                p.log(f"드라이브에서 {len(r['downloaded'])}개 파일을 내려받음", dt.date.today())
        PULL[p.name] = {"status": "done", "message": _pull_message(r), "n": len(r["downloaded"])}
    except BaseException as e:  # noqa: BLE001 — 실패해도 화면은 그대로 쓸 수 있게
        PULL[p.name] = {"status": "error", "message": _pull_error(e)}


# 구글 오류를 사용자가 할 일로 번역: 로그인 만료 / 폴더 접근 권한 / 그 밖.
def _pull_error(e: BaseException) -> str:
    t = str(e)
    if any(k in t for k in ("Authorized user", "refresh", "invalid_grant", "RefreshError", "credentials")):
        return "구글 로그인이 안 되어 있거나 만료됐어요. 연결 설정 → 구글 드라이브에서 「구글 로그인 및 연결 테스트」를 다시 눌러 주세요."
    if "403" in t or "404" in t or "notFound" in t or "forbidden" in t.lower():
        return "드라이브 폴더에 접근할 수 없어요. 폴더 주소와, 로그인한 구글 계정의 권한(공유 드라이브 멤버인지)을 확인하세요."
    return f"드라이브에서 가져오지 못했어요: {t}"


# 이 프로젝트 파일이 이 PC 에 하나도 없고(새 PC·새 담당자) 드라이브가 연결돼 있으면, 앱을 열 때 한 번만 자동으로 가져온다.
def _auto_pull(p) -> dict | None:
    """이 프로젝트의 파일이 이 컴퓨터에 하나도 없으면 앱이 열릴 때 한 번 자동으로 드라이브에서 가져온다."""
    if p.name not in PULL and core.drive_ready(CFG) and not core.project_files_present(CFG, p):
        PULL[p.name] = {"status": "running", "message": "프로젝트 파일이 없어서 드라이브에서 가져오는 중이에요…"}
        threading.Thread(target=_pull_run, args=(p,), daemon=True).start()
    return PULL.get(p.name)


# 볼트 동기화 상태 (화면 표시용): status = idle|running|done|error|off, 마지막 시각, 올림/받음 수, 충돌·오류 목록.
SYNC: dict = {"status": "idle", "message": "", "last": None, "pushed": 0, "pulled": 0, "conflicts": [], "errors": []}
# 동기화는 한 번에 하나만. 이미 돌고 있을 때 온 요청은 버리지 않고 _SYNC_AGAIN 으로 '끝난 뒤 한 번 더'를 예약한다.
_SYNC_GATE = threading.Lock()   # 동기화는 한 번에 하나
_SYNC_AGAIN = threading.Event()  # 실행 중에 또 변경이 생기면 끝난 뒤 한 번 더


# 동기화에 넘길 설정 (현재 CFG 그대로).
def _sync_cfg() -> dict:
    return CFG


# 볼트 동기화 1회 실행. 반드시 LOCK 밖에서 부른다 (안에서 LOCK 을 다시 잡으면 멈춘다).
# 막는 조건(꺼짐·조회 전용·로그인 없음)이면 이유만 기록하고 돌아간다. 실패해도 예외를 던지지 않고 상태에만 남긴다.
def sync_run() -> dict:
    """볼트 동기화 1회 (잠금 밖에서 부르세요 — 노트 하나를 읽고 쓸 때만 LOCK을 잠깐 잡음)."""
    cfg = _sync_cfg()
    why = vault_sync.blocked_reason(cfg)
    if why:
        SYNC.update(status="off", message=why)
        return SYNC
    if not _SYNC_GATE.acquire(blocking=False):
        _SYNC_AGAIN.set()
        return SYNC
    try:
        SYNC.update(status="running", message="동기화 중…")
        r = vault_sync.sync(cfg, lock=LOCK)
        if r.get("project_deleted") or core.deleted_project_names(cfg):
            with LOCK:
                r["projects_cleaned"] = core.cleanup_deleted_projects(cfg)
        SYNC.update(status="done" if not r["errors"] else "error", last=dt.datetime.now().strftime("%H:%M:%S"),
                    pushed=len(r["pushed"]) + len(r["merged"]), pulled=len(r["pulled"]), conflicts=r["conflicts"], errors=r["errors"],
                    message=_sync_message(r))
    except BaseException as e:  # noqa: BLE001 — 실패해도 화면은 계속 쓸 수 있게
        SYNC.update(status="error", message=_pull_error(e), errors=[str(e)])
    finally:
        _SYNC_GATE.release()
    if _SYNC_AGAIN.is_set():
        _SYNC_AGAIN.clear()
        return sync_run()
    return SYNC


# 결과를 한 줄로. 예: '올림 2건 · 받음 1건 · ⚠ 충돌 1건'
def _sync_message(r: dict) -> str:
    bits = []
    if r["pushed"] or r["merged"]:
        bits.append(f"올림 {len(r['pushed']) + len(r['merged'])}건")
    if r["pulled"]:
        bits.append(f"받음 {len(r['pulled'])}건")
    if r.get("deleted"):
        bits.append(f"다른 PC에서 지운 {len(r['deleted'])}건을 지움 (볼트의 '.삭제됨' 폴더에 보관)")
    if r.get("removed"):
        bits.append(f"내가 지운 {len(r['removed'])}건을 드라이브에서도 지움 (드라이브 휴지통)")
    if r.get("project_deleted"):
        names = sorted({rel.split("/")[0] for rel in r["project_deleted"]})
        bits.append(f"삭제된 프로젝트({', '.join(names)})의 노트 {len(r['project_deleted'])}건을 정리함 (이 PC 는 '.삭제됨' 폴더, 드라이브는 휴지통)")
    if r.get("delete_blocked"):
        bits.append("⚠ " + r["delete_blocked"])
    if r["conflicts"]:
        bits.append(f"⚠ 충돌 {len(r['conflicts'])}건 ('(충돌한 사본)' 파일을 보고 직접 정리하세요)")
    if r["errors"]:
        bits.append(f"실패 {len(r['errors'])}건 (다음 번에 다시 시도)")
    return " · ".join(bits) or "바뀐 내용 없음"


# 변경이 생겼을 때 호출: 켜져 있으면 백그라운드 스레드로 바로 동기화 (요청 응답을 늦추지 않기 위해).
def sync_kick() -> None:
    """변경이 생겼을 때: 켜져 있으면 백그라운드로 곧바로 동기화."""
    if (CFG.get("drive") or {}).get("vault_sync"):
        threading.Thread(target=sync_run, daemon=True).start()


# 앱이 켜져 있는 동안 every 초마다 동기화 (처음 한 번은 바로). main 에서 데몬 스레드로 시작한다.
def sync_loop(every: int = 60) -> None:
    """앱이 켜져 있는 동안 주기적으로 동기화 (처음 한 번은 바로)."""
    while True:
        try:
            if (CFG.get("drive") or {}).get("vault_sync"):
                sync_run()
        except BaseException:  # noqa: BLE001
            pass
        time.sleep(every)


# 화면용 동기화 상태 + '올릴 변경 N건'. 막혀 있으면 이유(blocked)를 함께 준다.
def sync_view() -> dict:
    cfg = _sync_cfg()
    why = vault_sync.blocked_reason(cfg)
    return {**SYNC, "on": bool((CFG.get("drive") or {}).get("vault_sync")), "blocked": why,
            "pending": vault_sync.pending(cfg) if not why else 0}


# '메일과 기록' 화면용: 원문(메일·회의록…)마다 거기서 나온 변경 후보를 묶는다. 후보 노트의 sources 링크를 거꾸로 따라간다.
def _records(p, src_notes) -> list[dict]:
    """「메일과 기록」 화면의 목록: 메일·회의록·통화·카톡 기록·과업지시서 원문과, 거기서 나온 변경 후보. 최근 것이 위."""
    cands: dict[str, list[dict]] = {}
    for cid, m, _ in p.notes("inbox"):
        for s in m.get("sources") or []:
            cands.setdefault(unlink(str(s)), []).append(
                {"id": cid, "title": m.get("title") or cid, "new": _s(m.get("new")), "status": m.get("status")})
    out = []
    for name, m, body in src_notes:
        text = body.split("\n", 2)[-1] if body.startswith("# ") else body
        out.append({"name": name, "kind": m.get("kind"), "subject": m.get("subject") or name,
                    "from": _s(m.get("from")), "received": _s(m.get("received")),
                    "attachments": len(m.get("attachments") or []), "cands": cands.get(name, []),
                    "preview": " ".join(text.split())[:90]})
    return sorted(out, key=lambda r: r["received"] or "", reverse=True)


# 화면이 한 번에 쓰는 모든 데이터를 요청 때마다 계산해서 돌려준다 (저장된 요약이 없으므로 노트를 고치면 바로 반영).
# 프로젝트가 없거나 폴더가 비어 있으면 empty 로 알려 시작 화면을 보여 준다.
def state(q: dict) -> dict:
    today = _today(q.get("today"))
    overview.refresh_all(CFG, today)   # 5분에 한 번: 다른 길(메일·주간보고 연동)로 바뀐 프로젝트 현황 노트도 맞춘다
    projects = core.list_projects(CFG)
    if not projects:
        return {"projects": [], "empty": True, "today": today.isoformat(), "llm": core.llm_of(CFG).provider,
                "vault": _vault_info(), "sync": sync_view(), "mail_auto": mail_auto_view()}   # 프로젝트가 없어도 연결 설정 화면은 볼트·동기화 상태를 보여야 한다
    p = _proj(q.get("p") or projects[0]["name"])
    pull = _auto_pull(p)
    if not p.root.exists():
        return {"projects": projects, "project": q.get("p") or projects[0]["name"], "empty": True,
                "today": today.isoformat(), "llm": core.llm_of(CFG).provider, "vault": _vault_info(), "sync": sync_view(), "mail_auto": mail_auto_view()}
    if core.project_status(p.root) == core.DELETED:   # 다른 PC 에서 지운 프로젝트를 보고 있던 중
        return {"error": f"'{p.name}' 프로젝트는 삭제됐어요. 위쪽 '처음 화면'에서 다른 프로젝트를 고르세요.", "projects": projects}
    tasks, dec = p.tasks(), p.decisions()
    st = core.status(p, today)
    stale = {s["doc"] for s in st["stale_docs"]}
    task_rows = []
    for t, m in sorted(tasks.items()):
        due = to_date(m.get("due"))
        task_rows.append({"id": t, "name": m.get("name"), "owner": m.get("owner"), "start": _s(m.get("start")),
                          "due": _s(m.get("due")), "status": m["status"], "status_raw": m.get("status_raw"),
                          "late": bool(due and due < today and m["status"] != "done"), "progress": round(core.task_progress(m) * 100),
                          "decision_ref": unlink(m["decision_ref"]) if m.get("decision_ref") else None,
                          "github": bool(isinstance(m.get("github"), dict) and (m["github"].get("number") or m["github"].get("sha"))),
                          "github_url": _s((m.get("github") or {}).get("url")) if isinstance(m.get("github"), dict) else None})
    pending = [{"id": c, "topic": m["topic"], "title": m["title"], "old": _s(m.get("old")), "new": _s(m["new"]),
                "hint": m.get("status_hint"), "reason": m.get("reason"),
                "sources": [unlink(s) for s in m.get("sources", [])],
                "tasks": [t for t, tm in tasks.items() if unlink(tm.get("decision_ref") or "") == m["topic"]],
                "evidence": _evidence(body)}
               for c, m, body in st["pending"]]
    decisions = []
    for t, m in dec.items():
        _, body = p.get("decisions", t)
        decisions.append({"topic": t, "title": m["title"], "value": _s(m["value"]), "previous": _s(m.get("previous")),
                          "reason": m.get("reason"), "confirmed_at": _s(m.get("confirmed_at")),
                          "by": m.get("confirmed_by"), "sources": [unlink(s) for s in m.get("sources", [])],
                          "history": [dashboard.clean(l[2:]) for l in body.splitlines() if l.startswith("- ")]})
    docs = [{"name": n, "status": m.get("status"), "created": _s(m.get("created")), "hwpx": _hwpx(p, n).exists(),
             "origin": m.get("origin"), "original": m.get("original"), "kind": m.get("kind"), "by": m.get("created_by"),
             "versions": len(core.versions(_hwpx(p, n))), "submitted": ({"at": _s(m.get("submitted_at")), "by": m.get("submitted_by"),
             "file": m.get("submitted_file")} if m.get("submitted_at") else None),
             "preset": kordoc.preset_for(CFG, m), "hwpx_preset": m.get("hwpx_preset"),
             "based_on": {k: _s(v) for k, v in (m.get("based_on") or {}).items()}, "stale": n in stale}
            for n, m, _ in reversed(p.notes("documents"))]
    docs.sort(key=lambda d: d["created"] or "", reverse=True)  # 최근 문서가 위로
    try:
        pfiles = project_files(p, {d["name"] for d in docs})
    except OSError:
        pfiles = []
    src_notes = p.notes("sources")
    records = _records(p, src_notes)
    wbs = wbs_xlsx.view(p, CFG["files_dir"])
    leaves = [t for t in wbs["leaves"] if t in tasks]   # 하위가 있는 작업(묶음)은 숫자에서 뺀다
    done = sum(1 for t in leaves if tasks[t]["status"] == "done")
    return {
        "projects": projects, "project": q.get("p") or projects[0]["name"], "folder": p.name,
        "drive_on": core.drive_ready(CFG), "drive_pull": pull, "vault": _vault_info(), "sync": sync_view(), "mail_auto": mail_auto_view(), "records": records,
        "title": p.cfg.get("title", p.name), "today": today.isoformat(), "llm": core.llm_of(CFG).provider,
        "personal_ai": personal_ai(), "presets": kordoc.preset_names(CFG), "forms": kordoc.forms(CFG),   # presets·forms: 문서 작성의 양식 목록 (기본 8가지 + 내 양식)
        "ai": ai_eval.view(CFG["files_dir"], p, _ai_links(p), _ai_log_links(p)), "wbs": wbs,   # wbs: 일정과 업무 화면의 단계 이름·묶음
        "kpi": {"done": done, "total": len(leaves), "overdue": len(st["overdue"]), "pending": len(st["pending"]),
                "unapplied": len(st["mismatch"]) + len(st["stale_docs"])},
        "alerts": {"overdue": [t for t, _ in st["overdue"]], "mismatch": st["mismatch"], "stale": st["stale_docs"],
                   "soon": [t for t, _ in st["soon"]]},
        "tasks": task_rows, "pending": pending, "decisions": decisions, "docs": docs, "files": pfiles,
        "client_forms": core.client_forms(CFG, p),   # 발주처 양식 (문서 작성 화면 위쪽 칸)
    }


# ---------------- 동작 ----------------
# 그대로는 글자로 읽을 수 없어 Kordoc 으로 풀어야 하는 형식.
BINARY_DOC_EXT = {".docx", ".pdf", ".xlsx", ".xls"}  # 글자로 바꿔서 읽어야 하는 문서 형식
# 파일 이름에 '과업'이 없어도 내용에 '과업지시', '제N조'가 있으면 과업지시서로 판단.
SOW_HINT = re.compile(r"과업\s*지시|제\s*\d+\s*조")  # 파일 이름에 '과업'이 없어도 내용으로 과업지시서를 알아봄


# 올린 파일을 글자로: Word·PDF·엑셀 → Kordoc, CSV → 표, md·txt → 그대로.
def _doc_text(name: str, data: bytes) -> str:
    """올린 파일을 글자로: Word·PDF·엑셀은 Kordoc으로, CSV는 표로, md·txt는 그대로."""
    ext = Path(name).suffix.lower()
    if ext in kordoc.CONVERTIBLE and ext not in (".md", ".txt"):
        with tempfile.TemporaryDirectory() as d:
            raw = Path(d) / Path(name).name
            raw.write_bytes(data)
            return kordoc.file_to_md(CFG, raw)
    return _decode(data)


# 자료 넣기: 종류를 자동 판별해 알맞은 경로로 보낸다.
#   .eml → 메일(내용으로 프로젝트 자동 분류), 이름에 과업/SOW 또는 내용이 과업지시서 → 과업지시서, 그 밖 → 회의록.
# 결과는 결정 후보(과업지시서는 초기 결정) 수를 안내한다.
def act_upload(b: dict) -> dict:
    today = _today(b.get("today"))
    data = base64.b64decode(b["data"])
    name = b.get("filename") or "upload.txt"
    kind = b.get("kind") or "auto"
    text = None  # 문서 파일을 한 번 읽은 글자 (아래에서 다시 읽지 않게)
    if kind == "auto":
        low = name.lower()
        if low.endswith(".eml"):
            kind = "mail"
        elif any(k in name for k in ("과업", "sow", "SOW")):
            kind = "sow"
        elif Path(name).suffix.lower() in BINARY_DOC_EXT:
            text = _doc_text(name, data)
            kind = "sow" if SOW_HINT.search(text) else "meeting"
        else:
            kind = "meeting"
    if kind == "mail":
        with tempfile.NamedTemporaryFile(suffix=".eml", delete=False) as f:
            f.write(data)
        item = parse_eml(Path(f.name))
        Path(f.name).unlink(missing_ok=True)
        target = core.classify(CFG, item["subject"] + item["text"]) or b.get("p")
        p = _proj(target)
        p.init()
        src, cands = core.ingest(CFG, p, item, today, core.llm_of(CFG))
        return {"message": f"메일 수집 완료 → 결정 후보 {len(cands)}건", "source": src, "candidates": cands, "project": target}
    p = _proj(b.get("p"))
    p.init()
    if kind == "sow":
        text = text if text is not None else _doc_text(name, data)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / (Path(name).stem + ".md")
            path.write_text(text, encoding="utf-8")
            made = core.import_sow(p, path, today, core.llm_of(CFG))
        return {"message": f"과업지시서 등록 → 초기 결정 {len(made)}건", "candidates": made}
    day = _today(b.get("date")) if b.get("date") else today
    item = {"kind": kind, "subject": b.get("title") or Path(name).stem,
            "text": text if text is not None else _doc_text(name, data),
            "received": dt.datetime.combine(day, dt.time())}
    src, cands = core.ingest(CFG, p, item, today, core.llm_of(CFG))
    return {"message": f"기록 등록 완료 → 결정 후보 {len(cands)}건", "source": src, "candidates": cands}


# 이 PC 에서 직접 고른 로그(파일 또는 폴더) {모델: 경로}. 모델 경로와 같이 이 PC 설정에만 둔다.
def _ai_log_links(p) -> dict:
    return dict(((local_settings.load(CFG["_base"]).get("ai_logs") or {}).get(p.name)) or {})


def _ai_log_link(p, name: str, path) -> None:
    data = local_settings.load(CFG["_base"])
    logs = data.setdefault("ai_logs", {}).setdefault(p.name, {})
    if path:
        logs[name] = str(Path(path))
    else:
        logs.pop(name, None)
    local_settings.save(CFG["_base"], data)
    _reload()


# 볼트(결정·작업·문서 노트)나 작업본을 바꾸는 요청. '조회 전용'이면 막는다.
# 볼트나 작업본을 바꾸는 요청 경로. 조회 전용이면 막고, 성공하면 동기화를 예약한다 (act).
# 새로 노트를 바꾸는 API 를 만들면 여기에 추가해야 조회 전용 차단과 자동 동기화가 적용된다.
VAULT_WRITES = {"/api/project/create", "/api/project/status", "/api/project/role", "/api/project/delete", "/api/task-add", "/api/task-dates", "/api/upload", "/api/wbs/xlsx", "/api/wbs/phases", "/api/github/register", "/api/github/ignore", "/api/github/match", "/api/ai/scan", "/api/ai/add", "/api/ai/link", "/api/ai/log-link", "/api/ai/model", "/api/ai/run", "/api/confirm", "/api/reject",
                "/api/task-status", "/api/task-owner", "/api/task-progress", "/api/task-parent", "/api/task-delete", "/api/chat/execute", "/api/draft",
                "/api/export", "/api/file-export", "/api/submit", "/api/client-form/add", "/api/client-form/remove"}


# 모든 POST 요청의 입구: 실제 처리(_act) 뒤에 볼트를 바꾸는 요청이면 동기화를 예약한다.
def act(path: str, b: dict) -> dict:
    r = _act(path, b)
    if path in VAULT_WRITES:
        sync_kick()   # 바뀐 노트를 드라이브에 올림 (켜져 있을 때, 백그라운드)
        # 옵시디언 지식 최신화: 바뀐 프로젝트의 00_현황.md 와 볼트 맨 위 00_전체현황.md (features/overview.py)
        target = (r.get("project") if isinstance(r, dict) else None) or b.get("p") or b.get("name")
        overview.refresh(CFG, target if target in {x["name"] for x in core.all_projects(CFG)} else None, _today(b.get("today")))
    return r


# 경로별 처리 분기. 설정 저장은 SETTINGS_ACTIONS, 나머지는 아래 if 문. 실패는 SystemExit(사용자용 메시지)로 올려 400 으로 응답된다.
# 관리자만 할 수 있는 요청 (검토 후보 확정·반려). 관리자 비밀번호가 정해져 있으면 로그인 토큰이 있어야 하고, 없으면 예전처럼 누구나 할 수 있다.
# 화면에서 숨기는 데서 그치지 않고 서버가 확인하므로 요청을 직접 보내도 우회할 수 없다 (명령어 CLI 는 이 PC 에서 직접 실행하는 것이라 해당 없음).
ADMIN_ONLY = {"/api/confirm", "/api/reject", "/api/github/match", "/api/project/delete", "/api/storage/fix"}   # match: GitHub 아이디 ↔ 팀원 연결은 팀 기여도 집계를 바꾸므로 같은 잠금 · 프로젝트 삭제는 팀 전체에 전달되므로 같은 잠금


def _act(path: str, b: dict) -> dict:
    if path in SETTINGS_ACTIONS:
        return SETTINGS_ACTIONS[path](b)
    if path in VAULT_WRITES:
        core.require_writable(CFG)
    if path in ADMIN_ONLY and admin.is_set(CFG["_base"]):
        admin.require(b.get("token"))
    today = _today(b.get("today"))
    if path == "/api/project/create":
        name = core.create_project(CFG, b.get("name"), b.get("role") or "")
        return {"message": f"「{name}」 프로젝트를 만들었어요.", "name": name}
    if path == "/api/project/enter":
        return {"name": core.enter_project(CFG, b.get("name") or "")}
    if path == "/api/project/status":   # 진행중·중단·완료
        return {"message": core.set_project_status(CFG, b.get("name") or "", b.get("status") or "", b.get("by") or "", today)}
    if path == "/api/project/role":   # 우리 역할: 수주·발주
        return {"message": core.set_project_role(CFG, b.get("name") or "", b.get("role") or "", b.get("by") or "", today)}
    if path == "/api/project/delete":   # 이름을 한 번 더 입력해야(confirm) 지운다
        return {"message": core.delete_project(CFG, b.get("name") or "", b.get("by") or "", today, b.get("confirm") or "")}
    if path in VAULT_WRITES and b.get("p") and core.project_status(Path(CFG["vault_dir"]) / str(b["p"])) == core.DELETED:
        raise SystemExit(f"'{b['p']}' 프로젝트는 삭제됐어요. 처음 화면에서 다른 프로젝트를 고르세요.")
    if path == "/api/upload":
        return act_upload(b)
    if path == "/api/storage/fix":   # 저장 규칙 밖 파일을 01_수신원본 으로 (관리자)
        r = core.storage_fix(CFG, today)
        return {"message": f"규칙 밖 파일 {len(r['moved'])}개를 01_수신원본으로 옮겼어요." if r["moved"] else "규칙 밖 파일이 없어요.", **r}
    p = _proj(b.get("p"))
    if path == "/api/client-form/add":   # 발주처 양식 등록: 파일 여러 개를 한 번에. 자료(결정 후보)로는 읽지 않는다
        files = b.get("files") or [{"filename": b.get("filename"), "data": b.get("data")}]
        added, failed = [], []
        for x in files:
            try:
                added.append(core.add_client_form(CFG, p, x.get("filename") or "", base64.b64decode(x.get("data") or "")))
            except (ValueError, OSError) as e:
                failed.append(f"{x.get('filename')}: {e}")
        if not added:
            raise SystemExit("양식을 등록하지 못했어요. " + " / ".join(failed))
        names = ", ".join(a["name"] for a in added)
        later = [a["name"] for a in added if not a["usable"]]
        return {"message": f"발주처 양식 {len(added)}개를 등록했어요: {names}" + (f" — {', '.join(later)}은 hwpx로 바꿔야 대화로 바로 쓸 수 있어요." if later else "")
                + (f" (등록 못 함: {' / '.join(failed)})" if failed else ""), "added": added, "failed": failed}
    if path == "/api/client-form/remove":   # 지우지 않고 _뺀양식 폴더로 옮긴다
        r = core.remove_client_form(CFG, p, b.get("name") or "")
        return {"message": f"'{r['name']}'을 발주처 양식에서 뺐어요. 파일은 {r['kept']}에 남아 있어요.", **r}
    if path == "/api/confirm":
        r = core.confirm(p, b["id"], b["by"], today, b.get("value") or None, b.get("reason") or None, b.get("tasks") or None)
        msg = f"확정: {r['old']} → {r['new']}"
        if r["tasks"]:
            msg += f" / 작업 기한 변경: {', '.join(r['tasks'])}"
        if r["stale_docs"]:
            msg += f" / 다시 써야 할 문서 {len(r['stale_docs'])}건"
        return {"message": msg, **r}
    if path == "/api/reject":
        core.reject(p, b["id"], b["by"], today, b.get("why", ""))
        return {"message": "반려했어요."}
    if path == "/api/task-status":
        core.set_task_status(p, b["id"], b["status"], b["by"], today)
        return {"message": f"{b['id']} 상태 변경"}
    if path == "/api/drive-pull":
        if not core.drive_ready(CFG):
            raise SystemExit("연결 설정 → 구글 드라이브에서 폴더 주소를 입력하고 「구글 로그인 및 연결 테스트」를 먼저 하세요.")
        r = core.drive_pull(CFG, p, log=not core.vault_readonly(CFG))
        msg = _pull_message(r)
        PULL[p.name] = {"status": "done", "message": msg, "n": len(r["downloaded"])}
        return {"message": msg, "downloaded": r["downloaded"]}
    # 비슷한 이름이 있으면 오류가 아니라 duplicate 로 되돌려 화면이 '그래도 추가할까요?'를 묻게 한다 (force 로 다시 요청).
    if path == "/api/task-add":
        try:
            tid = core.add_task(CFG, p, b.get("name"), b["by"], today, b.get("owner") or "", b.get("start") or "",
                                b.get("due") or "", b.get("id") or "", b.get("decision_ref") or "", force=bool(b.get("force")), parent=b.get("parent") or "")
        except core.TaskExists as e:  # 오류가 아니라 '확인해 주세요' — 화면이 물어보고 force 로 다시 보냄
            return {"duplicate": e.tid, "duplicate_name": e.name, "message": str(e)}
        return {"message": f"작업 {tid} 추가: {(b.get('name') or '').strip()}", "id": tid}
    if path == "/api/task-dates":
        return {"message": core.set_task_dates(CFG, p, b["id"], b.get("start") or "", b.get("due") or "", b["by"], today)}
    if path == "/api/task-progress":
        pct = core.set_task_progress(p, b["id"], b.get("progress"), b["by"], today)
        return {"message": f"{b['id']} 진행률 {pct}%"}
    if path == "/api/chat/execute":   # 대화창의 실행 카드에서 사용자가 '실행'을 누름 (AI 가 아니라 사람이 누른 요청만 여기로 온다)
        return {"message": actions.execute(CFG, p, b.get("action") or "", b.get("params") or {}, b.get("by") or "", today)}
    if path == "/api/task-delete":   # 작업 삭제 (하위 포함 여부·GitHub 후보 제외 여부는 화면에서 물어 보고 보낸다)
        return {"message": core.delete_task(p, b["id"], b["by"], today, bool(b.get("with_children")), bool(b.get("exclude_github")))}
    if path == "/api/task-parent":
        return {"message": core.set_task_parent(p, b["id"], b.get("parent") or "", b["by"], today)}
    if path == "/api/task-owner":
        new = core.set_task_owner(p, b["id"], b.get("owner") or "", b["by"], today)
        return {"message": f"{b['id']} 담당 변경: {new or '미정'}"}
    if path == "/api/draft":
        out = core.draft_report(CFG, p, today, core.llm_of(CFG), b.get("kind") or "주간보고")
        return {"message": f"초안 작성: {out.stem}", "doc": out.stem}
    if path == "/api/export":
        r = core.export_hwp(CFG, p, b["doc"], b.get("preset"))
        return {"message": f"한글 변환 완료 ({b.get('preset') or '기본 양식'}): {Path(r['path']).name}" + (" (드라이브 업로드됨)" if r["url"] else ""), **r}
    if path == "/api/file-export":
        return file_export(p, b)
    if path == "/api/preview":
        return preview(p, b)
    if path == "/api/submit":
        return submit_doc(p, b)
    if path == "/api/open":
        return open_file(p, b)
    if path.startswith("/api/ai/"):
        return act_ai(path, p, b, today)
    if path == "/api/wbs/prepare":
        return wbs_xlsx.suggest(CFG["files_dir"], p)
    if path == "/api/wbs/xlsx":
        return wbs_make(p, b, today)
    if path == "/api/github/register":   # GitHub 이슈 후보 중 고른 것을 WBS 작업으로 등록
        made = github_wbs.register(CFG, p, b.get("picks") or [], b["by"], today)
        return {"message": f"GitHub 이슈에서 작업 {len(made)}건 등록: {', '.join(made)}" if made else "등록할 이슈를 고르세요 (이미 등록된 이슈는 건너뛰어요).", "made": made}
    if path == "/api/github/match":   # 매칭 안 된 GitHub 아이디를 팀원 이름과 연결 (관리자 비밀번호가 있으면 로그인 필요)
        return {"message": github_wbs.match(CFG, p, b.get("login") or "", b.get("name") or "", b.get("by") or "", today)}
    if path == "/api/github/ignore":   # 'WBS 로 만들지 않을' 이슈를 후보에서 뺌
        n = github_wbs.ignore(p, [int(x) for x in b.get("numbers") or []], b.get("by") or "", today, shas=b.get("shas") or [])
        return {"message": f"이슈 {n}건을 후보에서 뺐어요. 다시 보이지 않아요." if n else "제외할 이슈를 고르세요."}
    if path == "/api/wbs/phases":   # 단계 이름 저장: 한 줄에 하나, 1단계부터 (비우면 이름 없음)
        names = wbs_xlsx.parse_phases(b.get("phases") or "")
        wbs_xlsx.save_phases(p, names, (b.get("by") or "").strip(), today)
        return {"message": f"단계 이름 {len(names)}개를 저장했어요." if names else "단계 이름을 비웠어요.", "phases": names}
    raise SystemExit(f"알 수 없는 요청: {path}")


# ---------------- WBS 엑셀 ----------------
# 작업 노트(WBS)를 발주처 제출용 엑셀로: files/<프로젝트>/02_작업본/<프로젝트>_WBS_<버전>_<월>_<일>.xlsx. 같은 이름이 있으면 이전 파일은 _이전버전/ 에 보관한다.
# 개정 이력은 가장 최근에 만든 엑셀에서 이어받는다. 드라이브가 연결돼 있으면 같이 올린다. 노트(WBS)는 바꾸지 않고 log.md 에 한 줄만 남긴다.
def wbs_make(p, b: dict, today: dt.date) -> dict:
    ver = (b.get("version") or "").strip()
    if not ver:
        raise SystemExit("버전을 입력하세요. 예: 0.0.1")
    phases = wbs_xlsx.load_phases(p, _files_root(p))   # 단계 이름은 WBS 정보(일정과 업무 화면에서 편집)에서 가져온다
    root = _files_root(p)
    out_dir = root / wbs_xlsx.OUT_DIR
    out = out_dir / wbs_xlsx.file_name(p.name, ver, today)
    prev = wbs_xlsx.existing_files(out_dir, p.name)
    opts = {"version": ver, "writer": (b.get("writer") or "").strip(), "approver": (b.get("approver") or "").strip(),
            "change": (b.get("change") or "").strip(), "phases": phases}
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / out.name
        info = wbs_xlsx.build(CFG, p, tmp, opts, today, prev[-1] if prev else None)
        core.save_version(tmp, out)   # 같은 이름의 이전 파일은 _이전버전/ 에 보관
    url = None
    if CFG.get("drive", {}).get("enabled"):
        from ..integrations.drive import Drive

        url = Drive(CFG).upload_bytes(out.read_bytes(), out.name, [p.name, wbs_xlsx.OUT_DIR])
    p.log(f"WBS 엑셀 {ver}: {out.name} (작업 {info['tasks']}개, 개정 이력 {info['revisions']}줄)", today)
    return {**info, "message": f"WBS 엑셀 완료: {out.name}" + (" (드라이브 업로드됨)" if url else ""), "file": out.name, "path": str(out)}   # info 의 path 는 임시 파일이라 뒤에서 덮어씀


# ---------------- AI 자동 평가 ----------------
# 모델 폴더 등록(선택 창 → 등록·연결) · 모델 설정(종류·WBS·목표) 저장 · WBS 에서 목표 찾기 · 평가 실행. 계산은 ai_eval, 결과는 vault 의 evals 노트로 남아 동기화된다.
# 이 PC 에서 고른 모델 폴더 {모델: 경로}. 팀원과 공유하지 않는 이 PC 설정(local_settings.yaml)에만 둔다.
def _ai_links(p) -> dict:
    return dict(((local_settings.load(CFG["_base"]).get("ai_models") or {}).get(p.name)) or {})


def _ai_link(p, name: str, folder) -> None:
    data = local_settings.load(CFG["_base"])
    data.setdefault("ai_models", {}).setdefault(p.name, {})[name] = str(Path(folder))
    local_settings.save(CFG["_base"], data)
    _reload()


# 모델 파일 선택 창(윈도우 탐색기식)을 띄워 고른 경로를 돌려준다. 이 앱은 사용자 PC 에서 도는 프로그램이라 서버가 창을 띄울 수 있다.
# tkinter 를 별도 프로세스로 실행해 서버와 섞이지 않게 하고, 창을 닫으면 '취소'(빈 경로). do_POST 가 LOCK 밖에서 부른다 (사람이 고를 때까지 기다리므로).
def ai_pick(b: dict) -> dict:
    head = "import tkinter as t, tkinter.filedialog as f\nr=t.Tk(); r.withdraw(); r.attributes('-topmost', True)\n"
    mode = b.get("mode") or "model"
    if mode == "log":   # 평가 로그 파일 하나
        code = head + "print(f.askopenfilename(title='평가 로그 파일을 고르세요', filetypes=[('로그 파일', ['*.jsonl','*.ndjson','*.json','*.csv']), ('모든 파일', '*.*')]))"
    elif mode == "logdir":   # 로그가 들어 있는 폴더
        code = head + "print(f.askdirectory(title='평가 로그가 들어 있는 폴더를 고르세요'))"
    else:   # 모델 파일
        code = (head + "ext=['*.pt','*.pth','*.onnx','*.pkl','*.joblib','*.h5','*.keras','*.safetensors','*.bin','*.gguf','*.pb','*.tflite','*.ckpt','*.mar','*.model']\n"
                "print(f.askopenfilename(title='평가할 AI 모델 파일을 고르세요', filetypes=[('AI 모델 파일', ext), ('모든 파일', '*.*')]))")
    out = _run_picker(code)
    return {"path": str(Path(out)) if out else "", "name": (Path(out).name if mode == "logdir" else Path(out).stem) if out else ""}


# 선택 창 프로그램을 따로 실행해 고른 경로 한 줄을 받는다. 윈도우에서 파이프로 받는 파이썬의 출력은 기본이 cp949 라서(한글 경로가 깨져 UnicodeDecodeError)
# 자식 프로세스를 UTF-8 로 고정하고, 그래도 이상한 글자가 오면 깨뜨리지 않고 대체 문자로 읽는다. 출력이 없거나 오류면 '취소'(빈 문자열)로 본다.
def _run_picker(code: str) -> str:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit("모델 선택 창을 열지 못했어요.") from None
    if r.returncode != 0 and not (r.stdout or "").strip():
        raise SystemExit("모델 선택 창을 열지 못했어요. (" + ((r.stderr or "").strip().splitlines() or ["알 수 없는 오류"])[-1][:120] + ")")
    return (r.stdout or "").strip()


def act_ai(path: str, p, b: dict, today: dt.date) -> dict:
    files = CFG["files_dir"]
    if path == "/api/ai/scan":
        made = ai_eval.scan(files, p, today)
        return {"message": f"새 모델 {len(made)}개를 등록했어요: {', '.join(made)}" if made else "새로 등록할 모델 폴더가 없어요. 모델마다 폴더를 하나씩 만들어 넣어 주세요."}
    if path == "/api/ai/add":   # 어디에 있든 고른 모델 파일을 등록 (경로는 이 PC 에만 저장)
        name, picked = ai_eval.add_model(p, b.get("path") or "", b.get("name") or "", today)
        _ai_link(p, name, picked)
        return {"message": f"모델 「{name}」을 등록했어요. 종류와 목표를 정하고 평가하세요 (로그는 모델 파일이 있는 폴더, 또는 그 안의 logs 폴더에서 읽어요).", "name": name}
    if path == "/api/ai/link":   # 이미 있는 모델(팀원이 등록한 것 포함)의 파일을 이 PC 에서 연결·변경
        name = b.get("name") or ""
        if not p.get("models", name):
            raise SystemExit("등록된 모델이 아니에요.")
        if not Path(b.get("path") or "").expanduser().exists():
            raise SystemExit("고른 모델을 찾을 수 없어요.")
        _ai_link(p, name, Path(b["path"]).expanduser())
        return {"message": f"「{name}」 모델을 연결했어요: {b['path']}"}
    if path == "/api/ai/log-link":   # 이 PC 에서 이 모델의 평가 로그(파일 또는 폴더)를 직접 지정. path 가 비어 있으면 지정을 풀고 원래 위치(모델 폴더·logs)에서 찾음
        name = b.get("name") or ""
        if not p.get("models", name):
            raise SystemExit("등록된 모델이 아니에요.")
        raw = (b.get("path") or "").strip()
        if not raw:
            _ai_log_link(p, name, "")
            return {"message": f"「{name}」 로그 지정을 풀었어요. 모델 파일이 있는 폴더(또는 logs 폴더)에서 찾아요."}
        lp = Path(raw).expanduser()
        found = ai_eval.picked_log_files(lp)
        if not lp.exists():
            raise SystemExit("고른 로그를 찾을 수 없어요.")
        if lp.is_file() and lp.name.lower() in ai_eval.MODEL_JSON:
            raise SystemExit(f"'{lp.name}'은 " + ai_eval.NOT_LOG)
        if not found:
            raise SystemExit("고른 곳에 로그 파일(.jsonl · .csv · .json)이 없어요.")
        _ai_log_link(p, name, lp)
        return {"message": f"「{name}」 로그를 지정했어요: 로그 파일 {len(found)}개 ({lp})"}
    if path == "/api/ai/model":
        meta = ai_eval.save_model(p, b.get("name") or "", b.get("kind") or "", b.get("wbs") or "", b.get("targets"), today)
        return {"message": f"'{b['name']}' 설정을 저장했어요 (목표 {len(meta['targets'])}개).", "targets": meta["targets"]}
    if path == "/api/ai/targets":
        found = ai_eval.targets_from_wbs(p, b.get("wbs") or "")
        return {"targets": found, "message": f"WBS 에서 목표 {len(found)}개를 찾았어요. 확인하고 「저장」을 누르세요." if found
                else "이 WBS 작업의 이름·내용에서 정량 목표(예: 정확도 90% 이상)를 찾지 못했어요. 직접 입력하세요."}
    if path == "/api/ai/run":
        days = int(b["days"]) if str(b.get("days") or "").isdigit() and int(b["days"]) > 0 else None
        r = ai_eval.run(files, p, b.get("model") or "", today, days=days, links=_ai_links(p), log_links=_ai_log_links(p))
        msg = f"평가 완료: 로그 {r['records']}건" + (f", 목표 {r['passed']}/{r['total']} 달성" if r["total"] else "") + f" → {r['note']}.md"
        return {"message": msg, **r}
    raise SystemExit(f"알 수 없는 요청: {path}")


# ---------------- 연결 설정 ----------------
# --- 연결 설정 --- (이 아래는 화면의 연결 설정 카드에서 부르는 저장·테스트 함수들)
import contextlib  # noqa: E402
import copy  # noqa: E402
import importlib.util  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402

from . import settings as local_settings  # noqa: E402

# '필요한 프로그램 설치' 버튼이 pip 로 설치할 묶음.
PACKAGES = {"xlsx": ["openpyxl"], "drive": ["google-api-python-client", "google-auth-oauthlib"], "anthropic": ["anthropic"], "openai": ["openai"]}


# 라이브러리가 설치돼 있는지 (import 하지 않고 확인).
def _has(*mods) -> bool:
    return all(importlib.util.find_spec(m) is not None for m in mods)


# 설정을 다시 읽는다. 연결 설정을 저장한 직후 호출해 새 값이 바로 적용되게 한다.
def _reload():
    path = CFG.get('_path')
    CFG.clear()
    CFG.update(core.load_config(path))


# 저장하기 전 연결 테스트용: 입력한 키를 잠깐만 환경변수로 쓰고 원래대로 되돌린다 (실패하면 저장하지 않음).
@contextlib.contextmanager
def _temp_env(**kw):
    old = {k: os.environ.get(k) for k in kw}
    for k, v in kw.items():
        if v:
            os.environ[k] = v
    try:
        yield
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _vault_info() -> dict:
    """볼트 위치·조회 전용 여부·충돌 사본 (화면 상단 안내와 연결 설정에 씀)."""
    return {"dir": CFG["vault_dir"], "readonly": core.vault_readonly(CFG),
            "conflicts": core.vault_conflicts(CFG), "broken": broken_notes(CFG["vault_dir"])}


# 연결 설정의 'GitHub 아이디 표' 입력을 돕는 이름 후보: 이 프로젝트 작업의 담당자들.
def _owner_names(project: str) -> list[str]:
    try:
        return sorted(contrib.task_stats(_proj(project), dt.date.today()))
    except SystemExit:
        return []


# 연결 설정 화면 데이터. 비밀값은 값이 아니라 '있음/끝 4자리'만 보낸다 (관리자 비밀번호 해시도 보내지 않음).
def settings_view(q: dict) -> dict:
    base, sec, hint = Path(CFG["_base"]), CFG.get("_secrets", {}), CFG.get("_secret_hint", {})
    d = CFG.get("drive") or {}
    repos = (CFG.get("github") or {}).get("repos") or {}
    proj = q.get("p") or ""
    return {
        "storage": core.storage_audit(CFG),   # 저장 위치·규칙 카드
        "admin": {"set": admin.is_set(base), "ids": "\n".join(f"{n} = {l}" for n, l in contrib.github_ids(base, proj).items()), "names": _owner_names(proj)},
        "github": {"token": sec.get("GITHUB_TOKEN"), "hint": hint.get("GITHUB_TOKEN"), "repos": repos,
                   "project": proj, "repo": repos.get(proj, "")},
        "drive": {"libs": _has("googleapiclient", "google_auth_oauthlib"),
                  "credentials": (local_settings.config_dir(base) / d.get("credentials", "credentials.json")).exists(),
                  "login": (local_settings.config_dir(base) / d.get("token", "token.json")).exists(), "on": bool(d.get("enabled")),
                  "folder": d.get("root_folder_id") or "", "shared": bool(d.get("shared_drive"))},
        "ai": {"provider": (CFG.get("llm") or {}).get("provider", "auto"), "active": core.llm_of(CFG).provider,
               "anthropic": sec.get("ANTHROPIC_API_KEY"), "anthropic_hint": hint.get("ANTHROPIC_API_KEY"),
               "openai": sec.get("OPENAI_API_KEY"), "openai_hint": hint.get("OPENAI_API_KEY"),
               "libs": {"anthropic": _has("anthropic"), "openai": _has("openai")},
               "claude": {"cli": bool(claude_cli()), "login": bool(claude_cli()) and claude_login()}},
        "mail": {"host": core.mail_server(CFG)[0], "port": core.mail_server(CFG)[1],
                 "user": (CFG.get("mail") or {}).get("user") or "",
                 "days": (CFG.get("mail") or {}).get("days") or 7, "password": sec.get("HIWORKS_PASSWORD"),
                 "hint": hint.get("HIWORKS_PASSWORD"),
                 "on": bool((CFG.get("mail") or {}).get("user") and sec.get("HIWORKS_PASSWORD")),
                 "minutes": mail_minutes()},
        "kordoc": {**kordoc.status(base), "preset": (CFG.get("kordoc") or {}).get("preset") or "보고서",
                   "org": (CFG.get("kordoc") or {}).get("org") or "", "profile": (CFG.get("kordoc") or {}).get("profile") or "",
                   "presets": kordoc.preset_names(CFG), "windows": os.name == "nt"},
        "weekly": {"url": weekly.base_url(CFG)},
        "file": str(local_settings.path_of(base)),
    }


# 입력값으로 먼저 접속해 보고, 성공했을 때만 저장한다 (틀린 비밀번호가 저장되지 않게).
def set_mail(b: dict) -> dict:
    """하이웍스 메일(POP3) 저장 + 연결 테스트 (로그인 후 받은편지함 메일 수만 셈, 메일은 받지 않음)."""
    pw = (b.get("password") or "").strip()
    try:
        days = max(1, min(90, int(b.get("days") or 7)))
        port = int(b.get("port") or core.POP_PORT)
    except ValueError:
        raise SystemExit("포트와 기간은 숫자로 입력하세요.") from None
    mail = {"pop_host": (b.get("host") or "").strip() or core.POP_HOST, "pop_port": port,
            "user": (b.get("user") or "").strip(), "days": days}
    trial = copy.deepcopy(CFG)
    trial["mail"] = {**(CFG.get("mail") or {}), **mail}
    box = core.mail_connect(trial, pw or None)
    try:
        n = box.stat()[0]
    finally:
        core._pop_close(box)
    local_settings.update(CFG["_base"], {"mail": mail, "secrets": {"HIWORKS_PASSWORD": pw} if pw else {}})
    _reload()
    MAIL_AUTO.update(fails=0, paused=False)
    return {"message": f"하이웍스 메일 연결 성공 — 받은편지함 메일 {n}건. {mail_minutes()}분마다 최근 {days}일 메일을 자동으로 가져와 「기록」에 저장해요 (서버 메일은 지우지 않음)"}


# 회사 메일 연결 끊기: 아이디·비밀번호를 지워 자동 가져오기를 멈춘다. 이미 가져온 메일 기록은 그대로 둔다
# (빼야 하면 관리자가 서버에서 scripts/mail_box_remove.py 로 옮긴다). 비밀번호는 환경변수에도 올라가 있어 같이 지운다.
def clear_mail(b: dict) -> dict:
    had = bool((CFG.get("mail") or {}).get("user"))
    local_settings.update(CFG["_base"], {"mail": {"user": ""}, "secrets": {"HIWORKS_PASSWORD": ""}})
    os.environ.pop("HIWORKS_PASSWORD", None)
    _reload()
    MAIL_AUTO.update(status="idle", message="", fails=0, paused=False, next=None)
    return {"message": "회사 메일 연결을 끊었어요. 저장된 아이디와 비밀번호를 지웠고, 이제 메일을 가져오지 않아요." if had
            else "연결된 회사 메일이 없어요."}


# ---------------- 하이웍스 메일 자동 가져오기 ----------------
# 메일을 연결(연결 설정에서 아이디·비밀번호 저장)해 두면 앱이 켜져 있는 동안 정해진 간격마다 새 메일을 알아서 가져와
# 프로젝트별로 분류해 '메일과 기록'에 저장한다 (변경 후보는 검토·확정에서 담당자가 확정). 화면에는 켜고 끄는 버튼이 없다.
# 앱이 꺼져 있으면 돌지 않는다 (꺼진 동안 온 메일은 다시 켰을 때 한꺼번에 가져온다). 서버의 메일은 지우지 않는다.
# 간격·끄기는 config.yaml 의 mail: interval_min(분, 기본 10) / auto: false 로만 바꾼다.
MAIL_DEFAULT_MIN = 10
MAIL_MAX_FAILS = 3   # 연속으로 이만큼 실패하면 자동 가져오기를 멈춘다 (틀린 비밀번호로 계속 로그인해 계정이 잠기는 것을 막음)
MAIL_AUTO = {"status": "idle", "message": "", "last": None, "next": None, "run": 0, "new_mails": 0, "cands": 0, "fails": 0, "paused": False}


def mail_ready() -> bool:
    return bool((CFG.get("mail") or {}).get("user") and (CFG.get("_secrets") or {}).get("HIWORKS_PASSWORD"))


# 기본은 켜짐: 메일이 연결돼 있고 config 에서 auto: false 로 끄지 않았으면 돈다.
def mail_auto_enabled() -> bool:
    return mail_ready() and (CFG.get("mail") or {}).get("auto") is not False


def mail_minutes() -> int:
    try:
        v = int((CFG.get("mail") or {}).get("interval_min") or MAIL_DEFAULT_MIN)
    except (TypeError, ValueError):
        v = MAIL_DEFAULT_MIN
    return v if 5 <= v <= 1440 else MAIL_DEFAULT_MIN


# 메일 한 묶음(.eml 파일들)을 프로젝트별로 분류·저장한다. lock 이 있으면 메일 한 통을 저장할 때만 잠깐 잡는다 (화면이 오래 멈추지 않게).
# 반환: (프로젝트별 건수, 변경 후보 수, 프로젝트를 못 찾아 건너뛴 메일 제목들)
def _mail_ingest(files, today, lock=None) -> tuple[Counter, int, list[str]]:
    done, skipped, cands_n = Counter(), [], 0
    for f in files:
        with (lock or contextlib.nullcontext()):
            item = parse_eml(f)
            name = core.classify(CFG, (item.get("subject") or "") + item.get("text", ""))
            if not name:
                skipped.append(item.get("subject") or f.name)
                continue
            p = _proj(name)
            p.init()
            _, cands = core.ingest(CFG, p, item, today, core.llm_of(CFG))
            done[p.name] += 1
            cands_n += len(cands)
    return done, cands_n, skipped


# 결과 한 줄. 예: '새 메일 3건 → 정수장A 2건, 린케우스 1건 / 변경 후보 1건 / 프로젝트를 못 찾아 건너뜀 1건'
def _mail_summary(n_files: int, done, cands: int, skipped: list) -> str:
    msg = f"새 메일 {n_files}건 → " + (", ".join(f"{k} {v}건" for k, v in done.items()) or "분류된 프로젝트 없음") + f" / 변경 후보 {cands}건"
    if skipped:
        msg += f" / 프로젝트를 못 찾아 건너뜀 {len(skipped)}건"
    return msg


# 화면용 상태: 도는 중인지·간격·마지막 결과·다음 예정.
def mail_auto_view() -> dict:
    on = mail_auto_enabled()
    return {**MAIL_AUTO, "on": on, "minutes": mail_minutes(), "ready": mail_ready(), "next": MAIL_AUTO["next"] if on else None}


def _mail_error(e: BaseException) -> str:
    return str(e) if isinstance(e, SystemExit) else f"{type(e).__name__}: {e}"


# 자동 가져오기 1회. LOCK 밖에서 부른다: 내려받기(네트워크)는 LOCK 없이, 노트 저장은 메일 한 통씩 LOCK 을 잡는다.
def mail_auto_run() -> dict:
    now = dt.datetime.now()
    if core.vault_readonly(CFG):
        MAIL_AUTO.update(status="off", message="조회 전용이라 메일을 가져오지 않아요")
        return MAIL_AUTO
    try:
        MAIL_AUTO.update(status="running", message="메일을 확인하는 중…")
        files = core.fetch_mail(CFG)
    except BaseException as e:  # noqa: BLE001 — 실패해도 앱은 계속 (연결 설정에서 확인하도록 안내)
        MAIL_AUTO["fails"] += 1
        stop = MAIL_AUTO["fails"] >= MAIL_MAX_FAILS
        MAIL_AUTO.update(status="error", last=now.strftime("%H:%M"), paused=stop,
                         message=_mail_error(e) + (f" — 연속 {MAIL_MAX_FAILS}번 실패해서 자동 가져오기를 멈췄어요. 연결 설정에서 확인한 뒤 「저장하고 연결 테스트」를 누르세요." if stop else ""))
        return MAIL_AUTO
    try:
        done, cands, skipped = _mail_ingest(files, now.date(), LOCK)
    except BaseException as e:  # noqa: BLE001
        MAIL_AUTO.update(status="error", last=now.strftime("%H:%M"), message=f"가져온 메일을 저장하지 못했어요: {_mail_error(e)}")
        return MAIL_AUTO
    if files:   # 새 메일이 들어온 프로젝트의 현황 노트를 바로 맞춘다
        with LOCK:
            overview._LAST["at"] = 0; overview.refresh_all(CFG, now.date())
    MAIL_AUTO.update(status="done", last=now.strftime("%H:%M"), fails=0, paused=False, new_mails=len(files), cands=cands,
                     run=MAIL_AUTO["run"] + 1 if files else MAIL_AUTO["run"],
                     message=_mail_summary(len(files), done, cands, skipped) if files else "새 메일이 없어요.")
    if files:
        sync_kick()   # 새로 생긴 노트를 드라이브에 올림 (켜져 있을 때)
    return MAIL_AUTO


# 다음에 돌 시각 계산 (시험하기 쉽게 분리). last: 마지막 실행 시각(초), 없으면 바로 돈다.
def mail_due(last: float | None, minutes: int, now: float) -> bool:
    return last is None or now - last >= minutes * 60


# 앱이 켜져 있는 동안 도는 스레드. 20초 뒤 첫 확인, 이후 간격마다. 메일을 연결하는 순간부터(다음 확인 때) 돌기 시작한다.
def mail_loop(first_delay: float = 20, tick: float = 15) -> None:
    time.sleep(first_delay)
    last = None
    while True:
        try:
            if mail_auto_enabled() and not MAIL_AUTO["paused"]:
                if mail_due(last, mail_minutes(), time.time()):
                    mail_auto_run()
                    last = time.time()
                MAIL_AUTO["next"] = dt.datetime.fromtimestamp(last + mail_minutes() * 60).strftime("%H:%M") if last else None
            else:
                last = None
                MAIL_AUTO["next"] = None
        except BaseException:  # noqa: BLE001
            pass
        time.sleep(tick)


# 저장소 주소는 'owner/repo' 로 정규화하고 실제로 접속해 확인한 뒤 저장. 저장소를 비우면 이 프로젝트의 연결만 해제.
def set_github(b: dict) -> dict:
    token = (b.get("token") or "").strip()
    repo = (b.get("repo") or "").strip()
    m = re.search(r"github\.com[/:]([^/\s]+/[^/\s#?]+?)(?:\.git)?/?$", repo)
    repo = m.group(1) if m else repo
    if repo and not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise SystemExit("저장소는 「소유자/저장소이름」 형식으로 입력하세요. 예: gailab/police-rnd")
    project = b.get("project") or ""
    info = None
    if repo:
        with _temp_env(GITHUB_TOKEN=token):
            info = core.github_get(f"/repos/{repo}")
    elif token:
        with _temp_env(GITHUB_TOKEN=token):
            core.github_get("/user")
    repos = dict((CFG.get("github") or {}).get("repos") or {})
    if project:
        if repo:
            repos[project] = repo
        else:
            repos.pop(project, None)
    data = local_settings.load(CFG["_base"])
    data.setdefault("github", {})["repos"] = repos
    if token:
        data.setdefault("secrets", {})["GITHUB_TOKEN"] = token
    local_settings.save(CFG["_base"], data)
    _reload()
    if not repo:
        return {"message": f"「{project}」 프로젝트의 GitHub 연결을 해제했어요." if project else "토큰을 저장했어요."}
    vis = "비공개" if info.get("private") else "공개"
    return {"message": f"GitHub 연결 성공: {info.get('full_name')} ({vis}). 개발 구조 화면에서 코드와 PR을 볼 수 있어요."}


# 관리자 로그인: 비밀번호가 맞으면 임시 토큰을 준다. 이후 관리자 전용 요청(/api/contrib)은 이 토큰을 같이 보내야 한다.
def admin_login(b: dict) -> dict:
    return {"token": admin.login(CFG["_base"], b.get("password") or "")}


# 팀 기여도 설정 저장: 관리자 비밀번호(처음 정하기·바꾸기, 이 PC 공통)와 'GitHub 아이디 표'(이름 = 아이디, 프로젝트마다 따로).
# 비밀번호가 이미 있으면 현재 비밀번호를 확인해야 바꿀 수 있다 (토큰 없이 설정만 바꿔 우회하지 못하게).
def set_admin(b: dict) -> dict:
    base = CFG["_base"]
    if admin.is_set(base) and not admin.verify(base, b.get("current") or ""):
        raise SystemExit("현재 관리자 비밀번호가 맞지 않아요.")
    msgs = []
    if (b.get("new") or "").strip():
        admin.set_password(base, b["new"].strip())
        msgs.append("관리자 비밀번호를 저장했어요 (기존 로그인은 모두 풀렸어요)")
    elif not admin.is_set(base):
        raise SystemExit("처음에는 새 비밀번호를 정해야 해요.")
    if b.get("ids") is not None:
        project = b.get("p") or ""
        if not project:
            raise SystemExit("프로젝트를 먼저 고르세요. GitHub 아이디 표는 프로젝트마다 따로 저장돼요.")
        ids = contrib.parse_ids(b["ids"])
        contrib.save_ids(base, project, ids)   # 이 프로젝트만 바꿈 (다른 프로젝트·가중치는 유지)
        _reload()
        msgs.append(f"'{project}' 프로젝트의 GitHub 아이디 {len(ids)}명을 저장했어요")
    return {"message": ". ".join(msgs) + "." if msgs else "바뀐 내용이 없어요."}


# 팀 기여도 조회 (관리자 전용). GitHub 를 여러 번 부를 수 있어 느리므로 LOCK 밖에서 실행한다 (do_POST).
def contrib_view(b: dict) -> dict:
    admin.require(b.get("token"))
    p = _proj(b.get("p"))
    days = int(b["days"]) if str(b.get("days")) in ("0", "30", "90") else 30   # 기간: 30·90일 또는 0(전체), 그 밖의 값은 30일
    weights = None
    if b.get("weights") is not None:   # 화면에서 가중치를 바꿨으면 검사한 뒤 저장 (다음에 열어도 유지)
        weights = contrib.clean_weights(b["weights"])
        contrib.save_weights(CFG["_base"], p.name, weights)
    return contrib.build(CFG, p, days, _today(b.get("today")), bool(b.get("refresh")), weights=weights)


# 조회 전용 켜기/끄기 (설정 파일에 저장). 켜면 볼트를 바꾸는 요청과 동기화가 멈춘다.
# 주간보고 서버 주소 저장. 비우면 로그인 기능을 끄고 예전처럼 로그인 없이 쓴다. 저장 전에 서버에 닿는지 확인한다.
def set_weekly(b: dict) -> dict:
    """주간보고 서버(로그인·주간보고) 주소 저장. 예: http://192.168.0.115:18765"""
    url = str(b.get("url") or "").strip().rstrip("/")
    if url and not re.fullmatch(r"https?://[^\s/?#]+", url):
        raise SystemExit("주소는 http://서버주소:포트 형식으로 입력하세요. 예: http://192.168.0.115:18765")
    if url:
        try:
            status, _, _ = weekly.request({"weekly": {"url": url}}, "GET", "/api/me")
        except weekly.Unreachable as e:
            raise SystemExit(str(e))
        if status != 200:
            raise SystemExit(f"그 주소는 주간보고 서버가 아닌 것 같아요 (응답 {status}).")
    local_settings.update(CFG["_base"], {"weekly": {"url": url}})
    _reload()
    weekly.forget()
    return {"message": f"주간보고 서버를 {url} 로 저장했어요. 이 서버의 계정으로 로그인하세요." if url else "로그인 기능을 껐어요. 로그인 없이 써요."}


def set_readonly(b: dict) -> dict:
    """조회 전용 켜기/끄기 (실수 방지용: 확정·수정·자료 넣기를 막음)."""
    on = bool(b.get("on"))
    data = local_settings.load(CFG["_base"])
    if on:
        data["vault_readonly"] = True
    else:
        data.pop("vault_readonly", None)
    local_settings.save(CFG["_base"], data)
    _reload()
    return {"message": "조회 전용을 켰어요. 확정·수정·자료 넣기가 막히고 동기화도 멈춰요." if on else "조회 전용을 껐어요."}


# 드라이브 폴더 주소(주소 전체를 붙여도 폴더 ID 만 뽑음)와 공유 드라이브 여부, credentials.json 저장.
# 로그인은 별도 버튼(drive_login).
def set_drive(b: dict) -> dict:
    base = Path(CFG["_base"])
    folder = (b.get("folder") or "").strip()
    m = re.search(r"folders/([\w-]+)", folder)
    folder = m.group(1) if m else folder
    if b.get("credentials"):
        raw = base64.b64decode(b["credentials"])
        try:
            j = json.loads(raw)
        except json.JSONDecodeError:
            raise SystemExit("credentials.json 파일이 올바르지 않아요.")
        if "installed" not in j:
            raise SystemExit("「데스크톱 앱」 유형의 OAuth 클라이언트 파일이 아니에요. Google Cloud에서 「데스크톱 앱」으로 다시 만드세요.")
        (local_settings.config_dir(base) / (CFG.get("drive") or {}).get("credentials", "credentials.json")).write_bytes(raw)
    patch = {"drive": {"root_folder_id": folder, "shared_drive": bool(b.get("shared"))}}
    if b.get("on") is False:
        patch["drive"]["enabled"] = False
    local_settings.update(CFG["_base"], patch)
    _reload()
    if b.get("on") is False:
        return {"message": "드라이브 업로드를 껐어요. 첨부는 files 폴더에 저장돼요."}
    return {"message": "저장했어요. 「구글 로그인 및 연결 테스트」를 눌러 마무리하세요." if not b.get("credentials") else
            "credentials.json을 저장했어요. 「구글 로그인 및 연결 테스트」를 누르세요."}


# 볼트 동기화 켜기/끄기. 켤 때는 드라이브 연결·조회 전용 여부를 확인하고 바로 한 번 맞춘다. 끄면 이미 올라간 노트는 드라이브에 그대로 남는다.
def set_vault_sync(b: dict) -> dict:
    """볼트 동기화 켜기/끄기."""
    on = bool(b.get("on"))
    if on:
        if not core.drive_ready(CFG):
            raise SystemExit("먼저 구글 드라이브 폴더를 저장하고 「구글 로그인 및 연결 테스트」를 눌러 연결하세요.")
        if core.vault_readonly(CFG):
            raise SystemExit("조회 전용 상태에서는 동기화할 수 없어요.")
    local_settings.update(CFG["_base"], {"drive": {"vault_sync": on}})
    _reload()
    if not on:
        SYNC.update(status="off", message="꺼져 있어요")
        return {"message": "볼트 동기화를 껐어요. 이미 올라간 노트는 드라이브에 그대로 있어요."}
    threading.Thread(target=sync_run, daemon=True).start()
    return {"message": "볼트 동기화를 켰어요. 지금 한 번 맞추는 중이에요 (처음엔 팀원 노트가 내려오고, 이름이 같고 내용이 다른 노트는 「(충돌한 사본)」으로 남아요)."}


# '지금 동기화' 버튼: 끝날 때까지 기다려 결과를 돌려준다. do_POST 가 LOCK 밖에서 부른다.
def vault_sync_now(b: dict) -> dict:
    """'지금 동기화': 끝날 때까지 기다렸다가 결과를 돌려줌. (LOCK 밖에서 실행됨)"""
    cfg = _sync_cfg()
    why = vault_sync.blocked_reason(cfg)
    if why:
        raise SystemExit(f"동기화할 수 없어요: {why}")
    sync_run()
    if SYNC["status"] == "error" and not SYNC["pushed"] and not SYNC["pulled"]:
        raise SystemExit(SYNC["message"])
    return {"message": SYNC["message"], "sync": sync_view(), "mail_auto": mail_auto_view()}


# 구글 로그인(브라우저 창이 뜸) 후 폴더에 실제로 접근되는지 확인하고, 성공하면 드라이브를 켠다.
def drive_login(b: dict) -> dict:
    d = CFG.get("drive") or {}
    base = Path(CFG["_base"])
    if not _has("googleapiclient", "google_auth_oauthlib"):
        raise SystemExit("먼저 「필요한 프로그램 설치」 버튼을 누르세요.")
    if not (local_settings.config_dir(base) / d.get("credentials", "credentials.json")).exists():
        raise SystemExit("credentials.json 파일을 먼저 올리세요.")
    if not d.get("root_folder_id"):
        raise SystemExit("업로드할 드라이브 폴더 주소를 입력하고 저장하세요.")
    from ..integrations.drive import Drive

    drv = Drive(CFG)  # 처음이면 브라우저에 구글 로그인 창이 열림
    name = drv.svc.files().get(fileId=drv.root, fields="name", supportsAllDrives=True).execute()["name"]
    local_settings.update(CFG["_base"], {"drive": {"enabled": True}})
    _reload()
    return {"message": f"구글 드라이브 연결 성공: 「{name}」 폴더. 이제 메일 첨부가 이 폴더에 올라가요."}


# AI 연결 저장 전 실제로 한 번 호출해 확인한다 (Claude Code 로그인 / API 키 / 라이브러리 설치 여부를 단계별로 안내). 실패하면 저장하지 않는다.
def set_ai(b: dict) -> dict:
    provider = b.get("provider") or "auto"
    ka, ko = (b.get("anthropic") or "").strip(), (b.get("openai") or "").strip()
    patch = {"llm": {"provider": provider}, "secrets": {**({"ANTHROPIC_API_KEY": ka} if ka else {}), **({"OPENAI_API_KEY": ko} if ko else {})}}
    if provider != "none":
        from ..domain.llm import LLM

        if provider in ("auto", "claude-code"):
            claude_login(refresh=True)  # 방금 로그인했을 수 있으니 다시 확인
        with _temp_env(ANTHROPIC_API_KEY=ka, OPENAI_API_KEY=ko):
            llm = LLM({**(CFG.get("llm") or {}), "provider": provider})
            if llm.provider == "none":
                raise SystemExit("쓸 수 있는 AI가 없어요. Claude Code에 로그인하거나 API 키를 입력하세요.")
            if llm.provider == "claude-code":
                if not claude_cli():
                    raise SystemExit("이 PC에 Claude Code가 없어요. 「질문하기」 화면의 설치 명령으로 먼저 설치하세요.")
                if not claude_login():
                    raise SystemExit("Claude Code에 로그인돼 있지 않아요. 명령 프롬프트에서 claude 를 실행해 로그인한 뒤 다시 누르세요.")
                out = llm.text("한 단어로만 답하세요.", "연결 테스트입니다. '확인'이라고 답하세요.")
                if not out:
                    raise SystemExit(f"Claude Code 연결 실패: {llm.error or '응답 없음'}")
            else:
                env_key = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}.get(llm.provider)
                if env_key and not os.getenv(env_key):
                    raise SystemExit("API 키를 입력하세요.")
                mod = "anthropic" if llm.provider == "anthropic" else "openai"
                if not _has(mod):
                    raise SystemExit(f"먼저 「{mod} 설치」 버튼을 누르세요.")
                try:
                    out = llm.text("한 단어로만 답하세요.", "연결 테스트입니다. '확인'이라고 답하세요.", max_tokens=20)
                except Exception as e:  # noqa: BLE001
                    raise SystemExit(f"AI 연결 실패: {type(e).__name__}: {str(e)[:200]}")
    local_settings.update(CFG["_base"], patch)
    _reload()
    if provider == "none":
        return {"message": "AI를 껐어요. 규칙 기반으로 동작해요."}
    name = {"claude-code": "Claude Code (내 계정)", "anthropic": "Claude API 키", "openai": "OpenAI API 키"}.get(llm.provider, llm.provider)
    return {"message": f"AI 연결 성공 ({name}): 응답 '{(out or '').strip()[:20]}'"}


# 화면의 설치 버튼: 정해진 묶음(PACKAGES)만 pip 로 설치한다 (임의 패키지 설치 방지).
def install(b: dict) -> dict:
    pk = PACKAGES.get(b.get("what"))
    if not pk:
        raise SystemExit("알 수 없는 설치 항목")
    r = subprocess.run([sys.executable, "-m", "pip", "install", *pk], capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise SystemExit("설치 실패:\n" + (r.stderr or r.stdout)[-600:])
    importlib.invalidate_caches()
    return {"message": f"설치 완료: {', '.join(pk)}"}


# 한글 변환 기본 양식·기관명 저장. 회사 양식(.hwpx)을 올리면 표 서식을 뽑아 저장.
def set_kordoc(b: dict) -> dict:
    patch = {"kordoc": {"preset": b.get("preset") or "보고서", "org": (b.get("org") or "").strip()}}
    if b.get("form"):
        patch["kordoc"]["profile"] = kordoc.make_profile(CFG, base64.b64decode(b["form"]), b.get("form_name") or "form.hwpx")
    if b.get("clear_profile"):
        patch["kordoc"]["profile"] = ""
    local_settings.update(CFG["_base"], patch)
    _reload()
    msg = "저장했어요."
    if b.get("form"):
        msg = "회사 양식의 표 서식을 저장했어요. 이제 한글 변환에 이 서식이 적용돼요."
    if b.get("test"):
        return {"message": msg + " " + kordoc_test()["message"]}
    return {"message": msg}


# '내 양식' 저장·삭제. 옵션은 kordoc.clean_form 이 검사한다. 같은 이름으로 저장하면 그 양식을 통째로 바꾼다 (이름을 바꾸려면 지우고 새로 저장).
def set_kordoc_form(b: dict) -> dict:
    base = CFG["_base"]
    data = local_settings.load(base)
    mine = data.setdefault("kordoc", {}).setdefault("forms", {})
    if b.get("delete"):
        name = (b.get("name") or "").strip()
        if name not in mine:
            raise SystemExit("지울 양식이 없어요.")
        del mine[name]
        msg = f"내 양식 '{name}'을 지웠어요. 이 양식을 쓰던 문서는 기본 양식으로 변환돼요."
    else:
        name, form = kordoc.clean_form(b.get("name"), b.get("form"))
        mine[name] = form
        msg = f"내 양식 '{name}'을 저장했어요. 문서 작성 화면의 양식 목록에서 고를 수 있어요."
    local_settings.save(base, data)
    _reload()
    return {"message": msg}


# 작은 샘플 문서를 실제로 한글로 변환해 설치가 되었는지 확인한다.
def kordoc_test() -> dict:
    st = kordoc.status(CFG["_base"])
    if not st["ready"]:
        raise SystemExit("Node.js 20 이상과 Kordoc 설치가 필요해요.")
    with tempfile.TemporaryDirectory() as d:
        md = Path(d) / "t.md"
        md.write_text("# 연결 테스트 보고서\n\n> Kordoc 연결을 확인하고자 함\n\n## 1. 개요\n\n- 테스트 항목\n\n| 항목 | 값 |\n|---|---|\n| 상태 | 정상 |\n", encoding="utf-8")
        out = kordoc.convert(CFG, md, Path(d) / "t.hwpx")
        size = out.stat().st_size
    return {"message": f"Kordoc 변환 테스트 성공 (Node {st['node']}, Kordoc {st['kordoc']}, {size // 1024}KB)"}


def kordoc_install(b: dict) -> dict:
    if b.get("what") == "node":
        return {"message": kordoc.install_node()}
    v = kordoc.install(CFG["_base"])
    return {"message": f"Kordoc {v} 설치 완료"}


# 질문하기 화면의 준비 상태 (Claude Code 설치·로그인 여부).
# 변경 후보 노트의 「## 근거」 줄: '- 2026-11-28 [[meeting-…]] (confirmed) — "원문 문장"' → 화면이 원문을 인용해 보여 준다.
EVIDENCE = re.compile(r'^- (\d{4}-\d{2}-\d{2}) (?:근거 추가: )?\[\[([^\]]+)\]\] \(([^)]*)\) — "(.*)"$')


def _evidence(body: str) -> list[dict]:
    out = []
    for line in (body or "").splitlines():
        m = EVIDENCE.match(line.strip())
        if m and m[4].strip():
            out.append({"date": m[1], "source": m[2], "hint": m[3], "quote": m[4].strip()})
    return out[:5]


def personal_ai() -> dict:
    """질문하기 대화창 준비 상태: 이 PC에 Claude Code가 설치·로그인돼 있는지 (발표자료 슬라이드 23~26)."""
    cli = claude_cli()
    return {"cli": bool(cli), "login": bool(cli) and claude_login()}


# 문서의 한글 변환본 위치는 기록된 경로가 아니라 폴더 규칙(02_작업본/<이름>.hwpx)으로 찾는다 (파일을 옮겨도 깨지지 않게).
def _hwpx(p, doc: str) -> Path:
    """변환된 한글 파일 위치 (기록된 경로가 아니라 폴더 규칙으로 찾음)."""
    return Path(CFG["files_dir"]) / p.name / "02_작업본" / f"{doc}.hwpx"


# 문서 작성 화면 파일 목록에 보여 줄 형식.
LIST_EXT = kordoc.CONVERTIBLE | kordoc.HANGUL_EXT | {".doc", ".ppt", ".pptx"}
# 파일별로 고른 한글 양식·제출 기록을 files/<프로젝트>/ 에 숨김 JSON 으로 기억한다.
PRESET_FILE = ".문서양식.json"  # 파일별로 고른 한글 양식 기억


def _files_root(p) -> Path:
    return Path(CFG["files_dir"]) / p.name


# 보안: 화면이 보낸 상대 경로가 프로젝트 파일 폴더 밖(예: ../../)을 가리키면 거부한다.
def _safe(p, rel: str) -> Path:
    root = _files_root(p).resolve()
    f = (root / (rel or "")).resolve()
    if f != root and root not in f.parents:
        raise SystemExit("프로젝트 폴더 밖의 파일은 열 수 없어요.")
    return f


def _file_presets(p) -> dict:
    f = _files_root(p) / PRESET_FILE
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, json.JSONDecodeError):
        return {}


# 문서 작성 화면의 '폴더 문서 파일' 목록. 숨김(.)·내부(_)·제출본·임시 파일은 빼고, 앱이 만든 변환본은 원본 줄에 붙여 보여 준다.
def project_files(p, doc_names: set) -> list[dict]:
    """files/<프로젝트>/ 안의 문서 파일 (형식 무관). 앱이 만든 한글 결과물(초안·변환본)은 원본 줄에 붙여 보여 줌."""
    root = _files_root(p)
    if not root.exists():
        return []
    presets = _file_presets(p)
    default = (CFG.get("kordoc") or {}).get("preset") or "보고서"
    found = []
    for f in root.rglob("*"):
        rel = f.relative_to(root)
        if (not f.is_file() or any(x.startswith((".", "_")) or x in ("codemap", core.SUBMIT_DIR, core.CLIENT_FORM_DIR) for x in rel.parts)
                or f.name.startswith("~$")):
            continue
        if f.suffix.lower() in LIST_EXT:
            found.append((f, rel))
    sources = {f.stem for f, _ in found if f.suffix.lower() in kordoc.CONVERTIBLE}
    out = []
    for f, rel in found:
        ext = f.suffix.lower()
        if ext == ".hwpx" and rel.parts[0] == "02_작업본" and (f.stem in doc_names or f.stem in sources):
            continue  # 초안·변환 결과물 → 해당 줄의 '한글로 열기'로 보여 줌
        conv = ext in kordoc.CONVERTIBLE
        out.append({"rel": rel.as_posix(), "name": f.name, "stem": f.stem, "ext": ext.lstrip(".").upper(),
                    "folder": rel.parent.as_posix() if rel.parent.as_posix() != "." else "",
                    "date": dt.date.fromtimestamp(f.stat().st_mtime).isoformat(),
                    "convertible": conv, "hangul": ext in kordoc.HANGUL_EXT,
                    "hwpx": conv and (root / "02_작업본" / f"{f.stem}.hwpx").exists(),
                    "preset": presets.get(rel.as_posix(), default) if conv else None,
                    "hwpx_preset": presets.get("@" + rel.as_posix()),
                    "versions": len(core.versions(root / "02_작업본" / f"{f.stem}.hwpx")) if conv else 0,
                    "submitted": presets.get("!" + rel.as_posix())})
    return out


# 미리보기 임시 HTML 보관 폴더 (최근 20개만 유지).
PREVIEW_DIR = ".미리보기"


# 저장 전 미리보기: 같은 문서·양식·시각이면 캐시를 재사용하고, 아니면 임시 .hwpx 를 만들어 HTML 로 그린다. 원본·작업본은 건드리지 않는다.
def preview(p, b: dict) -> dict:
    """저장 전에 미리보기: 선택한 양식으로 임시 .hwpx를 만들고 화면용 HTML로 그림 (원본·작업본은 그대로)."""
    import hashlib

    preset = b.get("preset") if b.get("preset") in kordoc.preset_names(CFG) else None
    trial = None   # 저장하지 않고 먼저 보는 '내 양식' 옵션
    if b.get("form") is not None:
        _, trial = kordoc.clean_form(b.get("form_name") or "미리보기", b["form"])
        preset = "(설정 미리보기)"
    if b.get("doc"):
        src = p.path("documents", b["doc"])
        if not src.exists():
            raise SystemExit("문서가 없어요. 목록을 새로고침해 주세요.")
        meta, _ = core.read_note(src)
        preset = preset or kordoc.preset_for(CFG, meta)
        md_path, label = src, b["doc"]
    else:
        src = _safe(p, b.get("rel"))
        if not src.is_file() or src.suffix.lower() not in kordoc.CONVERTIBLE:
            raise SystemExit("미리보기할 수 없는 파일이에요.")
        preset = preset or (CFG.get("kordoc") or {}).get("preset") or "보고서"
        md_path, label = None, src.name
    pdir = _files_root(p) / PREVIEW_DIR
    pdir.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(json.dumps([str(src), src.stat().st_mtime, preset, trial or kordoc.forms(CFG).get(preset), (CFG.get("kordoc") or {}).get("profile"),
                                  (CFG.get("kordoc") or {}).get("org")], sort_keys=True).encode()).hexdigest()[:12]   # 내 양식을 고치면 미리보기 캐시도 새로 만든다
    html = pdir / f"{key}.html"
    if not html.exists():
        with tempfile.TemporaryDirectory() as d:
            if md_path is None:
                md_path = Path(d) / "input.md"
                md_path.write_text(kordoc.file_to_md(CFG, src), encoding="utf-8")
            hwpx = Path(d) / "preview.hwpx"
            kordoc.convert(CFG, md_path, hwpx, preset, trial)
            kordoc.render_html(CFG, hwpx, html)
        olds = sorted(pdir.glob("*.html"), key=lambda f: f.stat().st_mtime)
        for old in olds[:-20]:  # 최근 20개만 보관
            old.unlink(missing_ok=True)
    return {"id": key, "preset": preset, "label": label}


# 미리보기 HTML 을 돌려준다 (id 는 영숫자만 허용해 경로 조작을 막음). 여러 쪽이 한 화면에 보이게 축소한다.
def preview_view(q: dict) -> bytes:
    p = _proj(q.get("p"))
    key = "".join(c for c in (q.get("id") or "") if c.isalnum())
    f = _files_root(p) / PREVIEW_DIR / f"{key}.html"
    if not key or not f.exists():
        raise SystemExit("미리보기가 만료됐어요. 다시 눌러 주세요.")
    zoom = "<style>.kordoc-document{zoom:.72}</style>"  # 한 화면에 여러 쪽이 보이도록 축소
    return f.read_bytes().replace(b"</head>", zoom.encode() + b"</head>", 1).replace(b"</body>", PREVIEW_FIX.encode() + b"</body>", 1)


# Kordoc render는 쪽보다 긴 표를 다음 쪽으로 나누지 못하고 쪽 끝에서 잘라 버림 (실제 한글 파일은 정상).
# 미리보기에서는 잘린 부분까지 쪽을 아래로 늘려 보여 주고, 실제 쪽이 넘어가는 위치를 점선으로 표시.
# 미리보기 HTML 안에서 실행되는 보정 스크립트 (아래 주석 참고). 이 안은 파이썬이 아니라 JS 문자열이다.
PREVIEW_FIX = """<script>
document.querySelectorAll('.kordoc-page').forEach(function (pg) {
  var svg = pg.querySelector('svg'); if (!svg || !svg.viewBox) return;
  var vb = svg.viewBox.baseVal, H = vb.height, W = vb.width;
  var g = svg.querySelector('g[clip-path]'); if (!g) return;
  g.removeAttribute('clip-path');
  var bb; try { bb = g.getBBox(); } catch (e) { return; }
  var bottom = bb.y + bb.height;
  if (bottom <= H + 1) return;
  var NH = Math.ceil(bottom + 36), ns = 'http://www.w3.org/2000/svg';
  svg.setAttribute('viewBox', '0 0 ' + W + ' ' + NH);
  svg.setAttribute('height', NH + 'pt');
  var bg = svg.querySelector('rect'); if (bg) bg.setAttribute('height', NH);
  pg.style.height = NH + 'pt';
  var line = document.createElementNS(ns, 'line');
  [['x1', 0], ['x2', W], ['y1', H], ['y2', H], ['stroke', '#e8590c'], ['stroke-width', 1.2], ['stroke-dasharray', '6 4']].forEach(function (a) { line.setAttribute(a[0], a[1]); });
  var t = document.createElementNS(ns, 'text');
  [['x', W - 12], ['y', H - 5], ['text-anchor', 'end'], ['font-size', 9], ['fill', '#e8590c'], ['font-family', 'sans-serif']].forEach(function (a) { t.setAttribute(a[0], a[1]); });
  t.textContent = '실제 한글 파일에서는 여기부터 다음 쪽으로 넘어가요';
  svg.appendChild(line); svg.appendChild(t);
  try { var tb = t.getBBox(), box = document.createElementNS(ns, 'rect');
    [['x', tb.x - 4], ['y', tb.y - 2], ['width', tb.width + 8], ['height', tb.height + 4], ['rx', 3], ['fill', '#fff4e6'], ['stroke', '#e8590c'], ['stroke-width', .6]].forEach(function (a) { box.setAttribute(a[0], a[1]); });
    svg.insertBefore(box, t); } catch (e) {}
});
</script>"""


# 제출본 확정: 문서 이름이면 core.submit, 폴더의 파일이면 해당 한글 작업본을 03_제출본에 복사하고 제출 기록을 남긴다.
def submit_doc(p, b: dict) -> dict:
    """문서 줄의 '제출본 확정': 지금 작업본(.hwpx)을 03_제출본에 복사하고 제출 기록을 남김."""
    by = (b.get("by") or "").strip()
    if not by:
        raise SystemExit("제출한 사람 이름을 입력하세요.")
    today = _today(b.get("today"))
    if b.get("doc"):
        r = core.submit(CFG, p, b["doc"], by, today)
        return {"message": f"제출본 확정: {r['file'] or b['doc']}"}
    src = _safe(p, b.get("rel"))
    hwpx = _files_root(p) / "02_작업본" / f"{src.stem}.hwpx"
    if src.suffix.lower() in kordoc.HANGUL_EXT:
        hwpx = src
    dst = core.submit_file(CFG, p, hwpx, by, today)
    pres = _file_presets(p)
    rel = b.get("rel")
    pres["!" + rel] = {"at": today.isoformat(), "by": by, "file": dst.relative_to(_files_root(p)).as_posix()}
    (_files_root(p) / PRESET_FILE).write_text(json.dumps(pres, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"message": f"제출본 확정: {dst.name}"}


# 폴더의 문서 파일 → 한글 변환 (이전 작업본은 버전으로 보관). 고른 양식을 파일별로 기억한다.
def file_export(p, b: dict) -> dict:
    """프로젝트 폴더의 파일 → 한글(.hwpx), files/<프로젝트>/02_작업본/<이름>.hwpx"""
    src = _safe(p, b.get("rel"))
    if not src.is_file():
        raise SystemExit("파일이 없어요. 목록을 새로고침해 주세요.")
    if src.suffix.lower() not in kordoc.CONVERTIBLE:
        raise SystemExit(f"{src.suffix} 파일은 한글로 바꿀 수 없어요." + (" Word에서 .docx로 저장한 뒤 다시 해 주세요." if src.suffix.lower() == ".doc" else ""))
    preset = b.get("preset") if b.get("preset") in kordoc.preset_names(CFG) else (CFG.get("kordoc") or {}).get("preset") or "보고서"
    md = kordoc.file_to_md(CFG, src)
    out = _files_root(p) / "02_작업본" / f"{src.stem}.hwpx"
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "input.md"
        tmp.write_text(md, encoding="utf-8")
        made = Path(d) / out.name
        kordoc.convert(CFG, tmp, made, preset)
        core.save_version(made, out)  # 이전 작업본은 _이전버전/ 에 보관
    rel = src.relative_to(_files_root(p).resolve()).as_posix() if src.is_relative_to(_files_root(p).resolve()) else b.get("rel")
    pres = _file_presets(p)
    pres[rel], pres["@" + rel] = preset, preset
    (_files_root(p) / PRESET_FILE).write_text(json.dumps(pres, ensure_ascii=False, indent=1), encoding="utf-8")
    url = None
    if CFG.get("drive", {}).get("enabled"):
        from ..integrations.drive import Drive

        url = Drive(CFG).upload_bytes(out.read_bytes(), out.name, [p.name, "02_작업본"])
    return {"message": f"한글 변환 완료 ({preset}): {out.name}" + (" (드라이브 업로드됨)" if url else "")}


# 변환된 한글 파일/폴더를 이 PC 에서 연다 (윈도우: os.startfile). 경로는 항상 프로젝트 폴더 안으로 제한.
def open_file(p, b: dict) -> dict:
    """변환된 한글 파일(또는 폴더)을 이 컴퓨터에서 열기."""
    doc = b.get("doc")
    target = _hwpx(p, doc) if doc else Path(CFG["files_dir"]) / p.name / "02_작업본"
    if b.get("versions"):
        target = _files_root(p) / "02_작업본" / core.VERSION_DIR
    elif b.get("file"):
        target = _safe(p, b["file"])
        if b.get("hwpx"):
            target = _files_root(p) / "02_작업본" / f"{target.stem}.hwpx"
    if b.get("folder"):
        target = target.parent if target.is_file() else target
    if not target.exists():
        raise SystemExit("파일이 없어요. 먼저 「한글 변환」을 누르세요.")
    if os.name == "nt":
        os.startfile(str(target))  # noqa: S606 — 한글(또는 탐색기)로 열기
    else:
        subprocess.Popen(["xdg-open", str(target)])
    return {"message": f"열었어요: {target.name}"}


# ---------------- 개발 구조 (GitHub + Archify) ----------------
# --- 개발 구조 (GitHub + Archify) --- 코드를 그림으로 보여 주는 화면. 볼트와 무관하고 GitHub 연결만 필요.
from ..assistant import chat
from ..integrations import codemap  # noqa: E402

# 마지막으로 만든 다이어그램 파일 위치 (프로젝트·보기별). 화면은 이 경로의 HTML 을 /codemap/view 로 받는다.
CODEMAP_LAST: dict = {}


def _codemap_dir(p) -> Path:
    return Path(CFG["files_dir"]) / p.name / "codemap"


# 다이어그램 상태 계산: 저장소 → Archify → Node 순서로 준비 여부를 확인(없으면 need 로 안내)하고, 준비되면 GitHub 에서 가져와 그림을 만든다.
def codemap_state(q: dict) -> dict:
    p = _proj(q.get("p"))
    repo = core.github_repo(CFG, p)
    st = {"repo": repo, "archify": codemap.archify_ready(CFG["_base"]), "node": kordoc.status(CFG["_base"])["node_ok"],
          "token": bool(os.getenv("GITHUB_TOKEN"))}
    if not repo:
        return {**st, "need": "repo"}
    if not st["archify"]:
        return {**st, "need": "archify"}
    if not st["node"]:
        return {**st, "need": "node"}
    pr = q.get("pr") or "all"
    view = q.get("view") if q.get("view") in ("arch", "flow", "folder") else "arch"
    entry = int(q.get("entry") or 0) if str(q.get("entry") or "0").isdigit() else 0
    try:
        llm = core.llm_of(CFG)
    except Exception:  # noqa: BLE001
        llm = None
    try:
        r = codemap.update(CFG["_base"], repo, _codemap_dir(p), pr, force=q.get("force") == "1", view=view, entry=entry, llm=llm)
    except codemap.CodemapError as e:
        raise SystemExit(str(e))
    key = f"{view}-{pr}-{entry}"
    CODEMAP_LAST[(p.name, key)] = r["html"]
    arch = r["graph"].get("arch") or {}
    return {**st, "branch": r["branch"], "sha": r["sha"], "commit": r["commit"], "url": r["url"],
            "checked_at": r["checked_at"], "changed": r["changed"], "api_calls": r["api_calls"], "stale": r.get("stale"),
            "view": '/automation/codemap/view?'+urlencode({'p':q.get('p') or '', 'pr':key, 'v':Path(r['html']).stem}),
            "modules": len(r["graph"]["modules"]),
            "flows": [{"title": f["title"], "entry": f["entry"]} for f in arch.get("flows", [])],
            "diff": r.get("diff"),
            "arch_ai": bool(arch.get("ai")),
            "prs": [{**{k: x[k] for k in ("number", "title", "author", "url", "draft", "files", "updated", "touched", "new_modules")},
                     "impact": (r.get("impacts") or {}).get(x["number"])} for x in r["prs"]]}


def codemap_view(q: dict) -> bytes:
    p = _proj(q.get("p"))
    path = CODEMAP_LAST.get((p.name, q.get("pr") or "all"))
    if not path or not Path(path).exists():
        raise SystemExit("다이어그램을 먼저 불러오세요.")
    return Path(path).read_bytes()


# PR 하나를 병합했을 때 달라지는 구조를 Before/After 로 비교.
def codemap_compare(q: dict) -> dict:
    p = _proj(q.get("p"))
    repo = core.github_repo(CFG, p)
    if not repo:
        raise SystemExit("GitHub 저장소가 지정되지 않았어요.")
    try:
        r = codemap.update_compare(CFG["_base"], repo, _codemap_dir(p), q.get("pr"), view=q.get("view") or "arch")
    except codemap.CodemapError as e:
        raise SystemExit(str(e))
    CODEMAP_LAST[(p.name, "cmp-" + str(q.get("pr")))] = r["html"]
    c, e = r["summary"].get("components", {}), r["summary"].get("connections", {})
    return {"view": '/automation/codemap/view?'+urlencode({'p':q.get('p') or '', 'pr':'cmp-'+str(q.get('pr')), 'v':Path(r['html']).stem}),
            "added": c.get("added", 0) + e.get("added", 0), "removed": c.get("removed", 0) + e.get("removed", 0),
            "changed": c.get("changed", 0) + e.get("changed", 0), "pr": {k: r["pr"][k] for k in ("number", "author", "title", "url")},
            "changes": [{"label": x.get("headLabel") or x.get("baseLabel"), "status": x["status"]} for x in r["summary"].get("changes", [])]}


def codemap_install(b: dict) -> dict:
    try:
        v = codemap.install_archify(CFG["_base"])
    except codemap.CodemapError as e:
        raise SystemExit(str(e))
    return {"message": f"Archify({v}) 설치 완료"}


# 설정 저장 계열 POST 경로 → 처리 함수. 볼트를 바꾸지 않으므로 조회 전용에서도 쓸 수 있다.
SETTINGS_ACTIONS = {"/api/settings/weekly": set_weekly, "/api/settings/mail": set_mail, "/api/settings/mail-off": clear_mail, "/api/settings/github": set_github, "/api/settings/drive": set_drive, "/api/settings/readonly": set_readonly, "/api/admin/login": admin_login, "/api/settings/admin": set_admin, "/api/settings/vault-sync": set_vault_sync,
                    "/api/settings/drive-login": drive_login, "/api/settings/ai": set_ai, "/api/install": install,
                    "/api/settings/kordoc": set_kordoc, "/api/settings/kordoc-form": set_kordoc_form, "/api/codemap/install": codemap_install, "/api/kordoc/install": kordoc_install}


# 자료 폴더: 프로젝트 파일 폴더(files/<프로젝트>/)에 어떤 파일이 있는지 저장 규칙의 네 폴더별로 보여 준다.
# 숨김(.)·내부(_, 예: 00_발주처양식/_뺀양식)·임시(~$)·개발 구조(codemap)는 뺀다. 네 폴더 밖의 파일은 「규칙 밖」으로 따로 모은다.
FOLDER_DESC = {"00_발주처양식": "발주처가 준 양식(수주 프로젝트)", "01_수신원본": "메일 첨부·자료 넣기·대화로 받은 원본",
               "02_작업본": "초안·한글 변환본 등 작업 중인 파일", "03_제출본": "제출한 최종 파일"}
FOLDER_MAX = 500


def folder_view(q: dict) -> dict:
    p = _proj(q.get("p"))
    root = _files_root(p)
    groups = {d: [] for d in core.STORAGE_DIRS}
    other = []
    if root.is_dir():
        for f in root.rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(root)
            if any(x.startswith((".", "_")) for x in rel.parts) or f.name.startswith("~$") or rel.parts[0] == "codemap":
                continue
            st = f.stat()
            item = {"rel": rel.as_posix(), "name": f.name, "sub": "/".join(rel.parts[1:-1]), "size": st.st_size, "at": st.st_mtime,
                    "date": dt.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"), "ext": f.suffix.lstrip(".").upper()}
            (groups[rel.parts[0]] if len(rel.parts) > 1 and rel.parts[0] in groups else other).append(item)
    key = lambda x: -x["at"]
    folders = [{"name": d, "desc": FOLDER_DESC.get(d, ""), "count": len(groups[d]), "files": sorted(groups[d], key=key)[:FOLDER_MAX]} for d in core.STORAGE_DIRS]
    return {"project": p.name, "folders": folders, "other": sorted(other, key=key)[:FOLDER_MAX], "share": os.environ.get("WEEKNOTE_SHARE", ""),
            "total": sum(len(v) for v in groups.values()) + len(other), "size": sum(x["size"] for v in groups.values() for x in v) + sum(x["size"] for x in other)}


# 노트 한 장 보기(화면의 근거 링크 클릭). kind=auto 면 대화 답의 [[이름]]이 어떤 종류인지 몰라서 모든 종류에서 찾는다.
def note(q: dict) -> dict:
    p = _proj(q.get("p"))
    kinds = ("decisions", "sources", "documents", "tasks", "inbox") if q.get("kind") == "auto" else (q["kind"],)
    got = next((g for g in (p.get(k, q["name"]) for k in kinds) if g), None)  # auto: 대화 답의 [[이름]]은 종류를 모름
    if not got:
        raise SystemExit("노트를 찾을 수 없어요.")
    meta, body = got
    return {"name": q["name"], "body": body, "meta": {k: _s(v) if not isinstance(v, (list, dict)) else v for k, v in meta.items()}}


# ---------------- HTTP ----------------
# HTTP 요청 처리. 127.0.0.1 에서만 열려 이 컴퓨터에서만 접속된다.
class QuietServer(ThreadingHTTPServer):
    """브라우저가 응답을 받기 전에 연결을 끊는 정상 상황(ConnectionAbortedError 등)은 출력하지 않고, 그 밖의 오류만 보여 준다."""

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"), "application/json; charset=utf-8")

    # 요청 하나를 LOCK 안에서 실행하고 JSON 으로 응답. SystemExit(사용자용 메시지)→400, 그 밖의 예외→500.
    def _run(self, fn):
        try:
            with LOCK:
                self._json(fn())
        except ConnectionError:
            pass   # 응답을 보내기 전에 브라우저가 연결을 끊음 (탭 새로고침·이동 등) — 정상 상황이라 출력하지 않는다
        except SystemExit as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    # ---------------- 로그인 (주간보고 서버 계정) ----------------
    # 다른 사이트(브라우저의 다른 탭)가 보낸 요청인지. Origin 이 없으면(주소창·같은 화면의 링크) 통과.
    def _origin_ok(self, required: bool = False) -> bool:
        o = self.headers.get("Origin")
        if not o:
            return not required
        return urlparse(o).netloc.lower() == (self.headers.get("Host") or "").lower()

    # 로그인 확인. 통과하면 로그인한 사람(dict, 로그인 기능이 꺼져 있으면 {}), 막으면 응답을 보내고 None.
    # page=True 는 화면 안의 작은 창(현황·미리보기 등)용으로 HTML 안내를 보낸다.
    def _gate(self, page: bool = False) -> dict | None:
        if not weekly.enabled(CFG):
            return {}
        try:
            user = weekly.current_user(CFG, self.headers.get("Cookie"))
        except weekly.Unreachable as e:
            msg, code, extra = str(e), 503, {"unreachable": True}
        else:
            if user and user.get("active", True) and not user.get("must_change"):
                return user
            msg, code, extra = ("임시 비밀번호를 먼저 바꿔 주세요." if user else "로그인이 필요해요. 주간보고 계정으로 로그인하세요."), 401, {}
        if page:
            self._send(code, f"<p style='font-family:sans-serif;color:#696675'>{html_escape(msg)}</p>".encode("utf-8"), "text/html; charset=utf-8")
        else:
            self._json({"error": msg, "login": True, **extra}, code)
        return None

    # 로그인 상태 (로그인 화면이 처음에 묻는다). 로그인 기능이 꺼져 있으면 enabled=False.
    def _auth_status(self) -> None:
        if not weekly.enabled(CFG):
            return self._json({"enabled": False, "user": None})
        try:
            user = weekly.current_user(CFG, self.headers.get("Cookie"))
            return self._json({"enabled": True, "url": weekly.base_url(CFG), "user": user, "reachable": True})
        except weekly.Unreachable as e:
            return self._json({"enabled": True, "url": weekly.base_url(CFG), "user": None, "reachable": False, "error": str(e)})

    # /wk/... → 주간보고 서버로 중계 (화면 파일·API). 쿠키는 전달만 하고 저장하지 않는다.
    def _proxy(self, method: str) -> None:
        u = urlparse(self.path)
        sub = u.path[len(weekly.PREFIX):] or "/"
        if not weekly.enabled(CFG):
            return self._json({"detail": "주간보고 서버가 설정되지 않았어요. 연결 설정에서 주소를 입력하세요."}, 404)
        if not (sub == "/" or sub.startswith("/api/") or sub.startswith("/static/")):
            return self._send(404, b"not found", "text/plain")
        if method != "GET" and not self._origin_ok():
            return self._json({"detail": "다른 사이트에서의 요청은 허용하지 않아요."}, 403)
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20_000_000:
            return self._json({"detail": "요청이 너무 커요."}, 413)
        body = self.rfile.read(n) if n else None
        token = weekly.session_token(self.headers.get("Cookie"))
        try:
            status, headers, data = weekly.request(CFG, method, "/" if sub == "/" else sub, body, token,
                                                   self.headers.get("Content-Type") or "", u.query)
        except weekly.Unreachable as e:
            return self._json({"detail": str(e)}, 502)
        if sub in ("/api/logout", "/api/password", "/api/recovery/password", "/api/login"):
            weekly.forget()   # 로그인 상태가 바뀜 → 기억한 확인 결과를 버린다
        ctype = next((v for k, v in headers if k.lower() == "content-type"), "application/octet-stream")
        if status == 200 and method == "GET":
            data = weekly.rewrite(CFG, sub, ctype, data)
        self.send_response(status)
        for k, v in weekly.passable(headers):
            if k.lower() != "content-length":
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if sub.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_PUT(self):
        if urlparse(self.path).path.startswith(weekly.PREFIX + "/"):
            return self._proxy("PUT")
        self._send(405, b"method not allowed", "text/plain")

    def do_DELETE(self):
        if urlparse(self.path).path.startswith(weekly.PREFIX + "/"):
            return self._proxy("DELETE")
        self._send(405, b"method not allowed", "text/plain")

    # GET: 화면(index.html)과 조회 API. 데이터를 바꾸지 않는다.
    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ("/", "/index.html"):
            return self._send(200, (HERE / "web" / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path == "/web/gailab-logo.svg":   # 회사 로고 (주간보고와 같은 파일)
            return self._send(200, (HERE / "web" / "gailab-logo.svg").read_bytes(), "image/svg+xml")
        if u.path == weekly.PREFIX or u.path.startswith(weekly.PREFIX + "/"):
            return self._proxy("GET")
        if u.path == "/api/auth/status":
            return self._auth_status()
        if self._gate(page=not u.path.startswith("/api/")) is None:
            return
        if u.path == "/api/projects":
            return self._run(lambda: {"projects": core.all_projects(CFG),
                                      "readonly": core.vault_readonly(CFG),
                                      "sync_on": bool((CFG.get("drive") or {}).get("vault_sync"))})
        if u.path == "/api/state":
            return self._run(lambda: state(q))
        if u.path == "/api/codemap":
            return self._run(lambda: codemap_state(q))
        if u.path == "/api/codemap/compare":
            return self._run(lambda: codemap_compare(q))
        if u.path == "/preview":
            try:
                body = preview_view(q)
                return self._send(200, body, "text/html; charset=utf-8")
            except SystemExit as e:
                return self._send(200, f"<p style='font-family:sans-serif;color:#888'>{e}</p>".encode(), "text/html; charset=utf-8")
        if u.path == "/codemap/view":
            try:
                with LOCK:
                    body = codemap_view(q)
                return self._send(200, body, "text/html; charset=utf-8")
            except SystemExit as e:
                return self._send(200, f"<p style='font-family:sans-serif;color:#888'>{e}</p>".encode(), "text/html; charset=utf-8")
        if u.path == "/api/settings":
            return self._run(lambda: settings_view(q))
        if u.path == "/api/note":
            return self._run(lambda: note(q))
        if u.path == "/api/folder":
            return self._run(lambda: folder_view(q))
        if u.path == "/dashboard":
            try:
                with LOCK:
                    html = dashboard.build(_proj(q.get("p")), _today(q.get("today")), embed=q.get("embed") == "1")
                return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
            except SystemExit as e:
                return self._send(200, f"<p style='font-family:sans-serif;color:#888'>{e}</p>".encode(), "text/html; charset=utf-8")
        self._send(404, b"not found", "text/plain")

    # POST: 변경 요청. /api/chat 은 오래 걸려서 LOCK 없이, /api/vault-sync 도 LOCK 밖에서 처리한다 (안에서 LOCK 을 잡기 때문).
    def do_POST(self):
        if urlparse(self.path).path.startswith(weekly.PREFIX + "/"):
            return self._proxy("POST")
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "잘못된 요청"}, 400)
        if urlparse(self.path).path == "/api/auth/server":   # 로그인 화면에서 서버 주소 바꾸기 (로그인 전이라 같은 화면의 요청만 받음)
            if not self._origin_ok(required=True):
                return self._json({"error": "다른 사이트에서의 요청은 허용하지 않아요."}, 403)
            return self._run(lambda: set_weekly(body))
        user = self._gate()
        if user is None:
            return
        if user and isinstance(body, dict) and "by" in body:
            body["by"] = user.get("name") or user.get("username") or body["by"]   # 이력에 남는 이름은 로그인한 계정의 이름
        if urlparse(self.path).path == "/api/chat":
            return self._chat(body)
        if urlparse(self.path).path == "/api/contrib":   # GitHub 호출이 길어질 수 있어 LOCK 밖 (다른 요청을 막지 않게)
            try:
                return self._json(contrib_view(body))
            except SystemExit as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        if urlparse(self.path).path == "/api/github/candidates":   # GitHub 호출은 느릴 수 있어 LOCK 밖 (후보만 읽고 아무것도 쓰지 않음)
            try:
                p = _proj(body.get("p"))
                src = [x for x in (body.get("sources") or github_wbs.SOURCES) if x in github_wbs.SOURCES] or list(github_wbs.SOURCES)
                days = int(body["days"]) if str(body.get("days")) in ("0", "30", "90", "180", "365") else 90   # 커밋을 읽는 기간: 그 밖의 값은 90일
                return self._json(github_wbs.overview(CFG, p, sources=src, days=days))
            except SystemExit as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        if urlparse(self.path).path == "/api/ai/pick":   # 폴더 선택 창: 사람이 고를 때까지 기다리므로 LOCK 밖
            try:
                return self._json(ai_pick(body))
            except SystemExit as e:
                return self._json({"error": str(e)}, 400)
        if urlparse(self.path).path == "/api/vault-sync":   # LOCK 밖에서 실행 (동기화가 노트별로 LOCK을 잡음)
            try:
                return self._json(vault_sync_now(body))
            except SystemExit as e:
                return self._json({"error": str(e)}, 400)
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                return self._json({"error": f"{type(e).__name__}: {e}"}, 500)
        self._run(lambda: act(urlparse(self.path).path, body))

    # 질문하기: 내 Claude Code 를 실행하며 진행 상황을 한 줄씩(JSON) 바로 보낸다. 오래 걸리므로 LOCK 을 잡지 않는다. 출처(Origin) 확인으로 다른 사이트의 접근을 막는다.
    def _chat(self, body: dict):
        """대화하기: 내 Claude Code로 실행하고 진행 상황을 한 줄씩(JSON) 바로바로 보냄. 오래 걸려서 LOCK은 잡지 않음."""
        if not chat.origin_ok(self.headers, PORT):
            return self._json({"error": "허용되지 않은 요청"}, 403)
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def emit(ev: dict):
            self.wfile.write((json.dumps(ev, ensure_ascii=False) + "\n").encode("utf-8"))
            self.wfile.flush()

        try:
            chat.run(CFG, body, emit)
        except (BrokenPipeError, ConnectionError):
            pass
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            try:
                emit({"t": "error", "v": f"{type(e).__name__}: {e}"})
            except OSError:
                pass


# 앱 시작: 설정 읽기 → 서버 열기 → 동기화 스레드 시작 → 브라우저 열기. 이미 실행 중이면 새로 띄우지 않고 기존 주소를 연다.
def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001
            pass
    CFG.update(core.load_config())
    url = f"http://127.0.0.1:{PORT}"
    try:
        srv = QuietServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"이미 실행 중입니다. 브라우저에서 {url} 을 여세요.")
        webbrowser.open(url)
        return
    print("=" * 52)
    print("  GAILAB Work Automation 실행 중")
    print(f"  브라우저 주소: {url}")
    print("  끝내려면 이 창을 닫거나 Ctrl+C 를 누르세요.")
    print("=" * 52)
    threading.Thread(target=sync_loop, daemon=True).start()   # 볼트 동기화가 켜져 있으면 1분마다 맞춤
    threading.Thread(target=mail_loop, daemon=True).start()   # 메일을 연결해 뒀으면 정한 간격(기본 10분)마다 하이웍스 메일을 자동으로 가져옴
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
