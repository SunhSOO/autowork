"""명령어 모음.  python -m gailab_automation <명령> --help"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

from .domain import core
from .domain.extract import parse_eml


# 기준 날짜: --today > 환경변수 PM_TODAY > 오늘. 시연·시험에서 '현재'를 고정할 때 쓴다.
# 예: --today 2026-10-15 → date(2026, 10, 15)
def _today(a) -> dt.date:
    v = a.today or os.getenv("PM_TODAY")
    return dt.date.fromisoformat(v) if v else dt.date.today()


# 명령줄 진입점: 서브명령을 읽어 core·dashboard·vault_sync 등으로 넘긴다.
# 화면(webapp.py)과 같은 core 함수를 부르므로 두 방법의 동작은 같다.
def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # 윈도우 터미널에서 특수문자 출력 오류 방지
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    # --- 명령 정의 --- 새 명령은 여기에 add_parser 로 추가하고, 아래 if/elif 분기에 처리 코드를 붙인다.
    ap = argparse.ArgumentParser(prog="gailab_automation", description="GAILAB Work Automation - 지아이랩 프로젝트 업무·문서 관리")
    ap.add_argument("--config")
    ap.add_argument("--project", "-p", help="프로젝트 이름 (생략 시 config의 첫 프로젝트)")
    ap.add_argument("--today", help="기준 날짜 YYYY-MM-DD (시연용)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    # 프로젝트 시작: 볼트 폴더 → WBS → 과업지시서 순서로 등록한다.
    sub.add_parser("init", help="볼트에 프로젝트 폴더 생성")
    s = sub.add_parser("import-wbs", help="WBS CSV 등록"); s.add_argument("csv")
    s = sub.add_parser("import-sow", help="과업지시서 등록 ('~까지 제출' 기한 → 초기 결정)"); s.add_argument("file")
    s = sub.add_parser("ingest-mail", help=".eml 메일 수집"); s.add_argument("eml", nargs="+")
    s = sub.add_parser("ingest-note", help="회의록·통화·카톡 기록 등록")
    s.add_argument("file"); s.add_argument("--kind", default="meeting", choices=["meeting", "call", "kakao", "note"])
    s.add_argument("--date", help="YYYY-MM-DD"); s.add_argument("--title")
    # 자료 수집: 메일(.eml 또는 하이웍스 POP3)과 회의·통화·카톡 기록을 '결정 후보'로 바꾼다.
    sub.add_parser("fetch-mail", help="하이웍스 POP3에서 새 메일 가져와 수집")
    # 검토·확정: 후보를 사람이 확정/반려한다. 확정해야 결정 노트와 WBS 기한이 바뀐다.
    sub.add_parser("review", help="검토 대기 결정 후보 보기")
    s = sub.add_parser("confirm", help="후보 확정"); s.add_argument("id"); s.add_argument("--by", required=True); s.add_argument("--value"); s.add_argument("--reason", help="변경 이유 직접 입력")
    s.add_argument("--task", action="append", help="이 결정으로 기한을 바꿀 작업 ID (여러 번 가능, 예: --task TSK-1364)")
    s = sub.add_parser("reject", help="후보 반려"); s.add_argument("id"); s.add_argument("--by", required=True); s.add_argument("--why", default="")
    # 작업 변경 (모두 이력에 남는다).
    s = sub.add_parser("task-status", help="작업 상태 변경"); s.add_argument("id"); s.add_argument("status", choices=["todo", "in_progress", "done"])
    s.add_argument("--by", required=True); s.add_argument("--note", default="")
    s = sub.add_parser("task-progress", help="작업 진행율 변경 (0~100)"); s.add_argument("id"); s.add_argument("percent", help="진행율 퍼센트. 예: 70")
    s = sub.add_parser("task-parent", help="상위 작업 연결 (WBS 트리)"); s.add_argument("id"); s.add_argument("parent", help="상위 작업 번호. 비우려면 ''")
    s = sub.add_parser("task-delete", help="작업 삭제 (되돌릴 수 없음)"); s.add_argument("id"); s.add_argument("--with-children", action="store_true", help="하위 작업도 함께 삭제")
    s.add_argument("--exclude-github", action="store_true", help="GitHub 에서 가져온 작업이면 후보에서 제외"); s.add_argument("--by", required=True)
    s = sub.add_parser("task-owner", help="작업 담당 변경"); s.add_argument("id"); s.add_argument("owner", help="새 담당 (여러 명은 쉼표, 비우려면 '')")
    s.add_argument("--by", required=True)
    s = sub.add_parser("task-dates", help="작업 기간(시작~기한) 변경"); s.add_argument("id")
    s.add_argument("--start", default="", help="YYYY-MM-DD (비우면 미정)"); s.add_argument("--due", default="", help="YYYY-MM-DD (비우면 미정)")
    s.add_argument("--by", required=True)
    # 확인·문서·제출: 관리자 확인 화면, 보고서 초안 → 한글 변환 → 제출본 확정.
    sub.add_parser("status", help="관리자 확인 화면")
    s = sub.add_parser("draft", help="보고서 초안 작성"); s.add_argument("--kind", default="주간보고")
    s = sub.add_parser("export", help="초안을 한글(Kordoc)로 변환"); s.add_argument("doc")
    s = sub.add_parser("submit", help="제출본 확정"); s.add_argument("doc"); s.add_argument("--by", required=True)
    # 구글 드라이브: 로그인, 파일 가져오기(읽기 전용), 볼트 동기화 (자세한 규칙은 vault_sync.py).
    sub.add_parser("drive-login", help="구글 드라이브 로그인 (token.json 생성)")
    sub.add_parser("drive-pull", help="드라이브에는 있고 이 컴퓨터에 없는 프로젝트 파일 내려받기 (읽기 전용)")
    sub.add_parser("vault-sync", help="볼트 동기화: 바뀐 노트만 드라이브와 주고받기 (연결 설정에서 켜 둔 경우)")
    sub.add_parser("projects", help="프로젝트 목록")

    # 설정은 config.yaml + 화면에서 저장한 local_settings.yaml. llm_of 는 쓸 수 있는 AI가 없으면 규칙 기반으로 동작한다.
    a = ap.parse_args(argv)
    cfg = core.load_config(a.config)
    today = _today(a)
    llm = core.llm_of(cfg)
    _proj = {}

    # 프로젝트는 필요할 때 한 번만 열어 재사용 (projects·drive-login 처럼 프로젝트가 필요 없는 명령을 위해 늦게 만든다).
    def p():
        if "v" not in _proj:
            _proj["v"] = core.project(cfg, a.project)
        return _proj["v"]

    # --- 명령 처리 ---
    if a.cmd == "init":
        p().init(); print(f"✔ 볼트 생성: {p().root}  (LLM: {llm.provider})")
    elif a.cmd == "import-wbs":
        print(f"✔ WBS {core.import_wbs(p(), Path(a.csv), today)}건 등록")
    elif a.cmd == "import-sow":
        print(f"✔ 과업지시서 등록, 초기 결정: {core.import_sow(p(), Path(a.file), today)}")
    # 메일마다 제목·본문 키워드로 프로젝트를 고른다. 못 고르면 건너뛰고 안내한다 (keywords 는 config 의 projects).
    elif a.cmd in ("ingest-mail", "fetch-mail"):
        files = [Path(x) for x in a.eml] if a.cmd == "ingest-mail" else core.fetch_mail(cfg)
        for f in files:
            item = parse_eml(f)
            name = core.classify(cfg, item["subject"] + item["text"])
            if not name:
                print(f"? 프로젝트 분류 실패: {item['subject']} (keywords 확인)"); continue
            proj = core.project(cfg, name)
            src, cands = core.ingest(cfg, proj, item, today, llm)
            print(f"✔ [{name}] {src}\n  첨부 {len(item['attachments'])}건 보관, 결정 후보 {len(cands)}건: {cands}")
    # 회의록·통화·카톡은 메일과 같은 경로(core.ingest)로 등록한다. 날짜를 안 주면 기준 날짜로 기록.
    elif a.cmd == "ingest-note":
        text = Path(a.file).read_text(encoding="utf-8")
        d = dt.date.fromisoformat(a.date) if a.date else today
        item = {"kind": a.kind, "subject": a.title or Path(a.file).stem, "text": text,
                "received": dt.datetime.combine(d, dt.time())}
        src, cands = core.ingest(cfg, p(), item, today, llm)
        print(f"✔ {src}\n  결정 후보 {len(cands)}건: {cands}")
    elif a.cmd == "review":
        pend = p().pending()
        if not pend:
            print("검토 대기 후보 없음")
        for cid, m, _ in pend:
            cur = p().decisions().get(m["topic"], {}).get("value")
            print(f"■ {cid}\n  {m['title']}: 현재 {cur} → 제안 {m['new']}  [{m['status_hint']}]\n"
                  f"  이유: {m['reason']}\n  근거: {', '.join(m['sources'])}")
    # 확정: 결정 노트 갱신 + 연결된 작업의 기한 반영 + 이전 기준으로 쓴 문서에 '재작성 필요' 표시.
    elif a.cmd == "confirm":
        r = core.confirm(p(), a.id, a.by, today, a.value, a.reason, a.task)
        print(f"✔ 확정 {r['topic']}: {r['old']} → {r['new']}\n  WBS 반영: {r['tasks'] or '없음'}")
        for s in r["stale_docs"]:
            print(f"  ⚠ 문서 재작성 필요: {s['doc']} ({s['topic']} {s['used']} → {s['current']})")
    elif a.cmd == "reject":
        core.reject(p(), a.id, a.by, today, a.why); print("✔ 반려")
    elif a.cmd == "task-status":
        core.set_task_status(p(), a.id, a.status, a.by, today, a.note); print("✔ 변경")
    elif a.cmd == "task-dates":
        print("✔", core.set_task_dates(cfg, p(), a.id, a.start, a.due, a.by, today))
    elif a.cmd == "task-progress":
        print(f"✔ {a.id} 진행율 → {core.set_task_progress(p(), a.id, a.percent, a.by, today)}%")
    elif a.cmd == "task-parent":
        print("✔", core.set_task_parent(p(), a.id, a.parent, a.by, today))
    elif a.cmd == "task-delete":
        print("✔", core.delete_task(p(), a.id, a.by, today, a.with_children, a.exclude_github))
    elif a.cmd == "task-owner":
        new = core.set_task_owner(p(), a.id, a.owner, a.by, today); print(f"✔ {a.id} 담당 → {new or '미정'}")
    # 관리자 확인 화면: 기한 지남·검토 대기·WBS 미반영·문서 미반영·2주 내 마감을 한 번에 요약.
    elif a.cmd == "status":
        s = core.status(p(), today)
        print(f"=== {p().name} 확인 필요 항목 ({today}) ===")
        print(f"\n[기한 지난 작업] {len(s['overdue'])}건")
        for t, m in s["overdue"]: print(f"  - {t} {m['name']} / {m.get('owner')} / 기한 {m['due']}")
        print(f"\n[검토 대기 변경] {len(s['pending'])}건")
        for cid, m, _ in s["pending"]: print(f"  - {m['title']}: {m['old']} → {m['new']} ({cid})")
        print(f"\n[WBS 미반영] {len(s['mismatch'])}건")
        for x in s["mismatch"]: print(f"  - {x['task']} 기한 {x['due']} ≠ 결정 {x['decision']}")
        print(f"\n[문서 미반영] {len(s['stale_docs'])}건")
        for x in s["stale_docs"]: print(f"  - {x['doc']}: {x['topic']} {x['used']} → 현재 {x['current']}")
        print(f"\n[검토 대기 문서] {len(s['drafts'])}건")
        for n, m in s["drafts"]: print(f"  - {n}")
        print(f"\n[2주 내 마감] {len(s['soon'])}건")
        for t, m in s["soon"]: print(f"  - {t} {m['name']} / {m.get('owner')} / ~{m['due']}")
    elif a.cmd == "draft":
        print(f"✔ 초안: {core.draft_report(cfg, p(), today, llm, a.kind)}")
    # 초안 → 한글(HWPX) 변환. 드라이브가 연결돼 있으면 같이 올라가 링크가 나온다.
    elif a.cmd == "export":
        r = core.export_hwp(cfg, p(), a.doc)
        print(f"✔ 한글 변환: {r['path']}" + (f"\n  드라이브: {r['url']}" if r["url"] else ""))
    elif a.cmd == "submit":
        core.submit(cfg, p(), a.doc, a.by, today); print("✔ 제출본 확정")
    elif a.cmd == "projects":
        for x in core.list_projects(cfg):
            print(f"  - {x['name']}  ({x.get('status') or '-'})")
    elif a.cmd == "drive-login":
        from .integrations.drive import Drive
        Drive(cfg); print("✔ 로그인 완료 (token.json)")
    # 볼트 동기화 1회: 켜져 있고 조회 전용이 아닐 때만 실행. ↑올림 ⇅log.md 합침 ↓받음 ⚠충돌(사본으로 남김).
    elif a.cmd == "vault-sync":
        from .integrations import vault_sync
        why = vault_sync.blocked_reason(cfg)
        if why:
            raise SystemExit(f"동기화할 수 없어요: {why}")
        r = vault_sync.sync(cfg)
        print(f"✔ 올림 {len(r['pushed']) + len(r['merged'])} · 받음 {len(r['pulled'])} · 충돌 {len(r['conflicts'])} · 실패 {len(r['errors'])}")
        for k, mark in (("pushed", "↑"), ("merged", "⇅"), ("pulled", "↓"), ("conflicts", "⚠")):
            for f in r[k]: print(f"  {mark} {f}")
        for f in r["errors"]: print("  ! ", f)
    # 드라이브에만 있는 프로젝트 파일을 내려받는다. 이미 있는 파일은 덮어쓰지 않고 100MB 넘는 파일은 건너뛴다.
    elif a.cmd == "drive-pull":
        r = core.drive_pull(cfg, p())
        print(f"✔ {len(r['downloaded'])}개 내려받음, 이미 있음 {r['already']}개")
        for f in r["downloaded"]: print("  +", f)
        for f in r["too_big"]: print("  ! 100MB 초과로 건너뜀:", f)


if __name__ == "__main__":
    main()
