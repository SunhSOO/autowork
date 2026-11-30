"""볼트 동기화 — 바뀐 노트만 구글 드라이브와 주고받는다 (앱 방식).

드라이브 구조:  <연결한 폴더>/_vault/<프로젝트>/<decisions|tasks|inbox|sources|documents|models|evals|wbs>/<노트>.md  (+ <프로젝트>/log.md)

안전 규칙
  - 노트마다 '마지막으로 맞춘 시점의 내용(해시)'을 이 컴퓨터에만 기억해 두고, 그 뒤로 어느 쪽이 바뀌었는지 비교한다.
  - 한쪽만 바뀌었으면 그쪽을 반영한다. 양쪽이 모두 바뀌었거나 처음 만났는데 내용이 다르면 어느 쪽도 덮어쓰지 않고
    드라이브 쪽 내용을 '이름 (충돌한 사본).md' 로 저장해 사람이 정리하게 한다 (앱은 이 이름의 파일을 읽지 않고 경고만 한다).
  - log.md 는 줄 단위로 합친다 (서로의 기록이 모두 남음).
  - 삭제는 '마지막으로 맞춘 기록이 있는 노트'에만 전달한다: 내가 지웠고 드라이브가 그대로면 드라이브에서도 지우고(드라이브 휴지통),
    드라이브에서 지워졌고 내 노트가 그대로면 내 쪽도 지운다 (파일은 볼트 안 .삭제됨 폴더로 옮겨 복구할 수 있다).
    지운 뒤 상대가 고쳤다면 고친 쪽이 이긴다 (되살림). 기록이 없는 노트·log.md 는 지우지 않는다.
    드라이브가 비어 보이거나 한꺼번에 너무 많이 지워질 것 같으면 삭제를 멈추고 알린다 (목록 오류로 볼트가 비는 사고 방지).
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
from pathlib import Path

from ..domain.vault import CONFLICT_RE, DELETED, PROJECT_INFO, TRASH_DIR, project_status, readable

# 동기화 대상 노트 종류 (vault.DIRS 와 같아야 한다). 이 밖의 파일(대시보드 html 등)은 올리지 않는다.
KINDS = ("decisions", "tasks", "inbox", "sources", "documents", "models", "evals", "wbs")
# 드라이브에서 볼트를 담는 폴더 이름. 이 이름을 바꾸면 기존 팀원과 서로 안 보인다.
REMOTE_DIR = "_vault"
STATE_FILE = ".vault_sync_state.json"   # 이 컴퓨터 전용 (공유·커밋 대상 아님)
COPY_SUFFIX = " (충돌한 사본)"
# TRASH_DIR(.삭제됨, vault.py): 다른 PC 의 삭제를 따라 지운 노트의 보관함 (볼트 바로 아래, 동기화 대상 아님): .삭제됨/<시각>/<프로젝트>/<종류>/<노트>.md
# 프로젝트 상태 노트(<프로젝트>/wbs/프로젝트.md). 먼저 주고받아 '삭제됨' 프로젝트를 알아낸다.
INFO_SUFFIX = f"/{PROJECT_INFO[0]}/{PROJECT_INFO[1]}.md"
# 한 번의 동기화에서 삭제가 이보다 많고 기록된 노트의 30% 를 넘으면 사고로 보고 삭제를 멈춘다.
DELETE_LIMIT = 10


# 줄바꿈을 LF 로 통일 (윈도우 CRLF 와 맥 LF 의 차이만으로 '바뀐 노트'가 되는 것을 막는다).
def _norm(b: bytes) -> bytes:
    return b.replace(b"\r\n", b"\n")   # 윈도우/맥 줄바꿈 차이로 '바뀐 것처럼' 보이지 않게


# 내용 비교용 해시. 드라이브가 주는 md5Checksum 과 같은 방식이라 업로드 직후 값을 그대로 비교할 수 있다.
def md5(b: bytes) -> str:
    return hashlib.md5(_norm(b)).hexdigest()


# 동기화 스위치가 켜져 있고 구글 로그인까지 된 상태인지 (자동 실행 전 확인용).
def enabled(cfg: dict) -> bool:
    from ..domain import core
    return bool((cfg.get("drive") or {}).get("vault_sync")) and core.drive_ready(cfg)


# 못 돌리는 이유를 사람이 읽을 말로 (화면 상태 표시용). None 이면 실행해도 된다.
def blocked_reason(cfg: dict) -> str | None:
    """동기화를 못 하는 이유 (없으면 None)."""
    from ..domain import core
    d = cfg.get("drive") or {}
    if not d.get("vault_sync"):
        return "꺼져 있어요"
    if core.vault_readonly(cfg):
        return "조회 전용이라 동기화하지 않아요"
    if not core.drive_ready(cfg):
        return "구글 드라이브 로그인·폴더 설정이 필요해요"
    return None


# ---------------- 로컬 / 드라이브 목록 ----------------
# 이 컴퓨터의 동기화 대상 {상대경로: 파일}. 예: '정수장A/tasks/WBS-1.1.md'. 충돌 사본은 제외.
def safe_component(value: str) -> bool:
    return isinstance(value,str) and bool(value) and value not in ('.','..') and not any(c in value for c in '/\\:\x00') and not any(ord(c)<32 for c in value)


def safe_note(root: Path, rel: str) -> Path:
    parts=rel.split('/')
    if not all(safe_component(x) for x in parts) or not (len(parts)==2 and parts[1]=='log.md' or len(parts)==3 and parts[1] in KINDS and parts[2].endswith('.md')):
        raise ValueError('잘못된 동기화 노트 경로입니다.')
    path=(root/rel).resolve()
    if not path.is_relative_to(root.resolve()): raise ValueError('볼트 밖의 노트는 동기화할 수 없습니다.')
    return path


def local_notes(root: Path) -> dict[str, Path]:
    out: dict[str, Path] = {}
    if not root.is_dir():
        return out
    for pd in sorted(root.iterdir()):
        if not pd.is_dir() or pd.name[0] in "._":
            continue
        if (pd / "log.md").is_file():
            out[f"{pd.name}/log.md"] = pd / "log.md"
        for k in KINDS:
            if (pd / k).is_dir():
                for f in sorted((pd / k).glob("*.md")):
                    if not CONFLICT_RE.search(f.stem):
                        out[f"{pd.name}/{k}/{f.name}"] = f
    return {rel:path for rel,path in out.items() if path.resolve().is_relative_to(root.resolve())}


# 드라이브의 _vault 아래 노트 {상대경로: {id, md5}}와 폴더 ID 캐시 (없는 폴더를 나중에 만들 때 재사용).
def remote_notes(drive) -> tuple[dict[str, dict], dict[tuple, str]]:
    """드라이브의 _vault 아래 노트 {상대경로: {id, md5}} 와 폴더 ID 캐시."""
    notes: dict[str, dict] = {}
    root = drive.sub_folder(drive.root, REMOTE_DIR)
    folders: dict[tuple, str] = {}
    if not root:
        return notes, folders
    folders[()] = root
    for proj in drive.children(root):
        if proj["mimeType"] != "application/vnd.google-apps.folder" or not safe_component(proj['name']):
            continue
        folders[(proj["name"],)] = proj["id"]
        for ch in drive.children(proj["id"]):
            if ch["mimeType"] == "application/vnd.google-apps.folder":
                if ch["name"] not in KINDS:
                    continue
                folders[(proj["name"], ch["name"])] = ch["id"]
                for f in drive.children(ch["id"]):
                    if safe_component(f['name']) and f["name"].endswith(".md") and f["mimeType"] != "application/vnd.google-apps.folder" \
                            and not CONFLICT_RE.search(f["name"][:-3]):
                        notes.setdefault(f"{proj['name']}/{ch['name']}/{f['name']}", {"id": f["id"], "md5": f.get("md5Checksum")})
            elif ch["name"] == "log.md":
                notes.setdefault(f"{proj['name']}/log.md", {"id": ch["id"], "md5": ch.get("md5Checksum")})
    return notes, folders


# ---------------- 기억(상태) ----------------
# 상태 파일은 이 컴퓨터에만 둔다 (팀원과 공유하면 서로의 기준이 섞인다).
def _state_path(cfg: dict) -> Path:
    from ..server import settings

    return settings.config_dir(cfg["_base"]) / STATE_FILE


# 드라이브 폴더가 바뀌면 이전 기록은 의미가 없으므로 버리고 새로 시작한다.
def load_state(cfg: dict, root_id: str) -> dict:
    try:
        s = json.loads(_state_path(cfg).read_text(encoding="utf-8"))
        if s.get("root") == root_id and isinstance(s.get("files"), dict):
            return s
    except (OSError, ValueError):
        pass
    return {"root": root_id, "files": {}}


def save_state(cfg: dict, state: dict) -> None:
    p = _state_path(cfg)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)


# 화면의 '올릴 변경 N건' 숫자: 마지막으로 맞춘 내용과 지금 내용이 다른 노트 수.
def pending(cfg: dict) -> int:
    """아직 드라이브에 올리지 못한 이 컴퓨터의 변경 수 (동기화가 켜져 있을 때만 의미 있음)."""
    root = Path(cfg["vault_dir"]).resolve()
    try:
        files = json.loads(_state_path(cfg).read_text(encoding="utf-8")).get("files", {})
    except (OSError, ValueError):
        files = {}
    n = 0
    for rel, p in local_notes(root).items():
        try:
            h = md5(p.read_bytes())
        except OSError:
            continue
        if h != (files.get(rel) or {}).get("local"):
            n += 1
    return n


# ---------------- 판단 ----------------
# 한 노트의 처리 방법 결정 (이 모듈의 핵심 규칙).
#   L=이 컴퓨터 해시, R=드라이브 해시, S=마지막으로 맞춘 기록 {local, remote, conflict}
#   예: L≠R, S.local==L(내가 안 바꿈), S.remote≠R(상대가 바꿈) → 'pull'
#       L≠R 이고 양쪽 다 바뀜 → 'conflict' (어느 쪽도 덮어쓰지 않는다)
#       L 없음 + R==S.remote(드라이브 그대로) → 'del_remote' (내가 지운 것을 드라이브에서도 지움)
#       R 없음 + L==S.local(내 노트 그대로) → 'del_local' (상대가 지운 것을 내 쪽에서도 지움). 바뀐 쪽이 있으면 되살림(pull/push)
def decide(L: str | None, R: str | None, S: dict | None) -> str:
    """L=이 컴퓨터 내용, R=드라이브 내용, S=마지막으로 맞춘 기록 → same|push|pull|skip|conflict"""
    if L == R:
        return "same"
    if R is None:   # 드라이브에 없음: 새 노트면 올림. 마지막으로 맞춘 뒤 내가 안 고쳤다면 상대가 지운 것
        return "del_local" if S and not S.get("conflict") and S.get("local") == L else "push"
    if L is None:   # 이 컴퓨터에서 지운 파일: 드라이브가 그대로면 드라이브에서도 지움, 바뀌었으면 받음(되살림)
        if S and S.get("remote") == R:
            return "skip" if S.get("conflict") else "del_remote"
        return "pull"
    if not S:
        return "conflict"   # 처음 만났는데 내용이 다름
    lc, rc = L != S.get("local"), R != S.get("remote")
    if S.get("conflict"):   # 충돌 이후: 드라이브가 그대로이고 내가 고쳤다면 정리한 것으로 보고 올림
        return "push" if (lc and not rc) else "conflict"
    if lc and not rc:
        return "push"
    if rc and not lc:
        return "pull"
    return "conflict"


# log.md 는 서로 덧붙이기만 하므로 줄 단위 합집합으로 합친다 (순서: 내 줄 먼저, 상대에게만 있는 줄 뒤에).
def merge_log(local: bytes, remote: bytes) -> bytes:
    """log.md: 이 컴퓨터 줄 + 드라이브에만 있는 줄 (줄 단위 합집합)."""
    a = _norm(local).decode("utf-8", "replace").rstrip("\n").split("\n")
    seen = set(a)
    extra = [x for x in _norm(remote).decode("utf-8", "replace").rstrip("\n").split("\n") if x not in seen and x.strip()]
    return ("\n".join(a + extra) + "\n").encode("utf-8")


# 임시 파일에 쓴 뒤 바꿔치기해서, 쓰는 도중 끊겨도 반쯤 쓴 노트가 남지 않게 한다.
def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".sync.part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# 충돌 사본 이름: '이름 (충돌한 사본).md', 이미 있고 내용이 다르면 '(충돌한 사본 2)'… (CONFLICT_RE 에 걸려 앱이 읽지 않는다).
def _copy_path(path: Path, data: bytes) -> Path:
    for i in range(1, 50):
        c = path.with_name(f"{path.stem}{COPY_SUFFIX if i == 1 else COPY_SUFFIX[:-1] + f' {i})'}{path.suffix}")
        if not c.exists() or md5(c.read_bytes()) == md5(data):
            return c
    return path.with_name(f"{path.stem}{COPY_SUFFIX} {os.getpid()}{path.suffix}")


# ---------------- 동기화 ----------------
# 이 PC 볼트에서 '삭제됨' 상태인 프로젝트 이름들 (상태 노트를 주고받은 뒤에 본다).
def deleted_projects(root: Path) -> set[str]:
    if not root.is_dir():
        return set()
    return {pd.name for pd in root.iterdir() if pd.is_dir() and pd.name[0] not in "._" and pd.resolve().is_relative_to(root.resolve()) and project_status(pd) == DELETED}


def trash_path(root: Path, stamp: str, rel: str) -> Path:
    safe_note(root, rel)
    dest = (root / TRASH_DIR / stamp / rel).resolve()
    if not dest.is_relative_to(root.resolve()):
        raise ValueError('볼트 밖으로 노트를 이동할 수 없습니다.')
    return dest


# 바뀐 노트만 주고받는다. 한 노트가 실패해도 나머지는 계속하고, 마지막에 상태를 저장한다.
# 삭제도 전달한다(위 안전 규칙). lock 은 앱의 파일 잠금으로, 노트 하나를 읽고 쓸 때만 잠깐 잡아 화면이 멈추지 않게 한다.
def sync(cfg: dict, drive=None, lock=None) -> dict:
    """바뀐 노트만 주고받는다. lock: 앱의 파일 쓰기 잠금(노트 하나를 읽고 쓸 때만 잠깐 잡음)."""
    if drive is None:
        from .drive import Drive
        drive = Drive(cfg)
    lock = lock or contextlib.nullcontext()
    root = Path(cfg["vault_dir"]).resolve()
    state = load_state(cfg, drive.root)
    files = state["files"]
    for rel in list(files):
        try: safe_note(root,rel)
        except ValueError: files.pop(rel)
    remote, folders = remote_notes(drive)
    rep = {"pushed": [], "pulled": [], "conflicts": [], "merged": [], "errors": []}

    # 드라이브에 없는 폴더(_vault/프로젝트/종류)를 위에서부터 차례로 만들어 ID 를 돌려준다.
    def folder_id(parts: tuple) -> str:
        for i in range(1, len(parts) + 1):
            if parts[:i] not in folders:
                if () not in folders:
                    folders[()] = drive.sub_folder(drive.root, REMOTE_DIR, create=True)
                folders[parts[:i]] = drive.sub_folder(folders[parts[:i - 1]], parts[i - 1], create=True)
        return folders[parts]

    # 노트를 올리고(없으면 만들고, 있으면 갱신) 올린 직후 상태를 기록한다.
    def push(rel: str, data: bytes, h: str) -> None:
        r = remote.get(rel)
        if r:
            res = drive.update_file(r["id"], data)
        else:
            parts = tuple(rel.split("/")[:-1])
            res = drive.create_file(folder_id(parts), rel.split("/")[-1], data)
            remote[rel] = {"id": res["id"], "md5": h}
        files[rel] = {"local": h, "remote": res.get("md5Checksum") or h}
        remote[rel]["md5"] = files[rel]["remote"]
        rep["pushed"].append(rel)

    rep["deleted"], rep["removed"], rep["delete_blocked"] = [], [], ""   # 다른 PC 삭제를 따라 지운 것 / 내 삭제를 드라이브에 반영한 것 / 멈춘 이유
    rep["project_deleted"] = []   # 지운 프로젝트(묘비)의 노트를 정리한 것 (내 PC 는 .삭제됨, 드라이브는 휴지통)

    # 삭제 사전 점검: 드라이브가 통째로 비어 보이거나 삭제가 갑자기 많으면 목록 오류·사고일 수 있어 이번에는 삭제하지 않는다.
    def deletes_allowed(names: set) -> bool:
        n = 0
        for rel in names:
            if rel.endswith("/log.md"):
                continue
            path = safe_note(root, rel)
            L = md5(path.read_bytes()) if path.is_file() else None
            r = remote.get(rel)
            if decide(L, r["md5"] if r else None, files.get(rel)) in ("del_local", "del_remote"):
                n += 1
        tracked = len(files)
        if n and not remote and tracked:
            rep["delete_blocked"] = f"드라이브에서 노트를 하나도 찾지 못해 삭제 {n}건을 반영하지 않았어요 (목록 오류일 수 있어요)"
        elif n > DELETE_LIMIT and n > tracked * 0.3:
            rep["delete_blocked"] = f"삭제 {n}건이 한꺼번에 감지돼 반영하지 않았어요 (실수가 아니면 노트를 직접 지워 주세요)"
        return not rep["delete_blocked"]

    stamp = None
    can_delete = False   # 상태 노트를 주고받는 동안은 삭제하지 않는다 (아래에서 다시 정함)

    # 노트 하나를 비교해서 올리기·받기·합치기·삭제·충돌 사본 중 하나를 한다. 실패해도 나머지는 계속.
    def one(rel: str) -> None:
        nonlocal stamp
        try:
            path = safe_note(root, rel)
            with lock:
                data = _norm(path.read_bytes()) if path.is_file() else None
            L = md5(data) if data is not None else None
            r = remote.get(rel)
            R = r["md5"] if r else None
            S = files.get(rel)
            is_log = rel.endswith("/log.md")
            act = "merge" if (is_log and L and R and L != R) else decide(L, R, S)
            if act in ("del_local", "del_remote") and (is_log or not can_delete):
                act = "push" if act == "del_local" else "skip"   # log.md 는 지우지 않고, 삭제를 멈췄으면 예전처럼 건드리지 않음
            if act == "same":
                files[rel] = {"local": L, "remote": R}
            elif act == "push":
                push(rel, data, L)
            elif act == "del_remote":   # 내가 지운 노트 → 드라이브 휴지통으로 (드라이브에서 복구 가능)
                drive.trash(r["id"])
                files.pop(rel, None)
                rep["removed"].append(rel)
            elif act == "del_local":   # 상대가 지운 노트 → 내 볼트의 .삭제됨 으로 옮김 (복구 가능)
                stamp = stamp or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
                with lock:
                    if not path.is_file() or md5(path.read_bytes()) != L:
                        return   # 그 사이 내가 고쳤으면 지우지 않고 다음 번에 다시 판단
                    dest = trash_path(root, stamp, rel)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(path, dest)
                files.pop(rel, None)
                rep["deleted"].append(rel)
            # 받기 전에 '읽을 수 없는 형식'인지 본다: 드라이브 웹에서 고쳐 머리말이 깨진 노트가 내 정상 노트를 덮는 것을 막는다.
            elif act == "pull":
                rb = _norm(drive.download(r["id"]))
                if not is_log and L and readable(data.decode("utf-8", "replace")) and not readable(rb.decode("utf-8", "replace")):
                    # 드라이브 쪽이 읽을 수 없는 형식(예: 드라이브 웹에서 고쳐 머리말이 깨짐) → 덮어쓰지 않고 사본으로 남김
                    with lock:
                        copy = _copy_path(path, rb)
                        if not copy.exists():
                            _write(copy, rb)
                    files[rel] = {"local": L, "remote": R, "conflict": True}
                    rep["conflicts"].append(rel)
                    return
                with lock:
                    now = md5(path.read_bytes()) if path.is_file() else None
                    if now != L:
                        return   # 받는 사이에 이 컴퓨터에서 바뀜 → 다음 번에 다시 판단
                    _write(path, rb)
                files[rel] = {"local": md5(rb), "remote": R}
                rep["pulled"].append(rel)
            elif act == "merge":
                rb = _norm(drive.download(r["id"]))
                merged = merge_log(data, rb)
                with lock:
                    if md5(path.read_bytes()) != L:
                        return
                    _write(path, merged)
                files[rel] = {"local": md5(merged), "remote": R}
                if md5(merged) != R:
                    push(rel, merged, md5(merged))
                rep["merged"].append(rel)
            # 이미 사본을 만들어 두었고 양쪽이 그대로면 다시 만들지 않는다 (사람이 정리하는 중).
            elif act == "conflict":
                if S and S.get("conflict") and S.get("local") == L and S.get("remote") == R:
                    rep["conflicts"].append(rel)   # 이미 사본을 만들어 둠, 사람이 정리하는 중
                    return
                rb = _norm(drive.download(r["id"]))
                with lock:
                    copy = _copy_path(path, rb)
                    if not copy.exists():
                        _write(copy, rb)
                files[rel] = {"local": L, "remote": R, "conflict": True}
                rep["conflicts"].append(rel)
        except Exception as e:  # noqa: BLE001 — 노트 하나가 실패해도 나머지는 계속
            rep["errors"].append(f"{rel}: {e}")

    # 지운 프로젝트(묘비)의 노트: 내 PC 에 있으면 .삭제됨 으로 옮기고, 드라이브에 있으면 휴지통으로. 묘비는 사람이 일부러 지운 것이라 삭제 안전장치(개수 제한)를 거치지 않는다.
    def drop(rel: str) -> None:
        nonlocal stamp
        try:
            path, r = safe_note(root, rel), remote.get(rel)
            with lock:
                if path.is_file():
                    stamp = stamp or dt.datetime.now().strftime("%Y%m%d-%H%M%S")
                    dest = trash_path(root, stamp, rel)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(path, dest)
            if r:
                drive.trash(r["id"])
            files.pop(rel, None)
            rep["project_deleted"].append(rel)
        except Exception as e:  # noqa: BLE001
            rep["errors"].append(f"{rel}: {e}")

    try:
        with lock:
            names = set(local_notes(root)) | set(remote)
        infos = sorted(n for n in names if n.endswith(INFO_SUFFIX) and n.count("/") == 2)
        for rel in infos:   # 1) 프로젝트 상태 노트 먼저 (다른 PC 에서 지운 프로젝트를 알아내기 위해)
            one(rel)
        gone = deleted_projects(root)
        rest = [n for n in sorted(names) if n not in infos]
        with lock:
            can_delete = deletes_allowed({n for n in rest if n.split("/")[0] not in gone})
        for rel in rest:   # 2) 나머지 노트. 지운 프로젝트의 노트는 정리하고, log.md 는 기록으로 남긴다
            if rel.split("/")[0] in gone and not rel.endswith("/log.md"):
                drop(rel)
            else:
                one(rel)
    finally:
        save_state(cfg, state)
    # 충돌이 남아 있는 노트는 매번 알려 준다 (사본을 지우거나 내 노트를 고칠 때까지).
    # 정리 중인 충돌(예전 기록)도 계속 알려 줌
    for rel, s in files.items():
        if s.get("conflict") and rel not in rep["conflicts"] and (root / rel).exists():
            rep["conflicts"].append(rel)
    return rep
