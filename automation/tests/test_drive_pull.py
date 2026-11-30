"""드라이브 → 이 컴퓨터 가져오기 시험 (가짜 드라이브 사용, 실제 구글 계정 필요 없음).

    python tests/test_drive_pull.py
"""
import re
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gailab_automation.domain import core
from gailab_automation.server import webapp  # noqa: E402
from gailab_automation.integrations.drive import GFOLDER, Drive  # noqa: E402

GDOC = "application/vnd.google-apps.document"


class FakeDrive:
    """구글 드라이브 API(files().list / get_media / export_media)를 흉내 낸 메모리 드라이브."""

    def __init__(self):
        self.items = {}  # id -> {id, name, mimeType, parent, size, data}
        self.calls = []
        self.writes = 0  # 쓰기 호출은 있으면 안 됨

    def add(self, id, name, parent, mime="text/plain", data=b"", size=None):
        self.items[id] = {"id": id, "name": name, "mimeType": mime, "parent": parent,
                          "size": str(len(data) if size is None else size), "data": data, "modifiedTime": "2026-10-07T00:00:00Z"}

    # --- googleapiclient 모양 ---
    def files(self):
        return self

    def list(self, q, fields, pageSize=100, pageToken=None, **kw):
        self.calls.append(q)
        m = re.match(r"name = '(.*)' and '(.*)' in parents and mimeType = '(.*)' and trashed = false", q)
        if m:
            name, parent, mime = m.group(1).replace("\\'", "'"), m.group(2), m.group(3)
            rows = [i for i in self.items.values() if i["name"] == name and i["parent"] == parent and i["mimeType"] == mime]
        else:
            m = re.match(r"'(.*)' in parents and mimeType != '(.*)' and trashed = false", q)
            rows = [i for i in self.items.values() if i["parent"] == m.group(1) and i["mimeType"] != m.group(2)]
        rows = sorted(rows, key=lambda r: r["id"])
        start = int(pageToken or 0)
        page, nxt = rows[start:start + 2], (str(start + 2) if start + 2 < len(rows) else None)  # 2개씩 끊어 페이지 넘김 시험
        out = {"files": [{k: v for k, v in r.items() if k not in ("data", "parent")} for r in page]}
        if nxt:
            out["nextPageToken"] = nxt
        return SimpleNamespace(execute=lambda: out)

    def get_media(self, fileId, **kw):
        return SimpleNamespace(execute=lambda: self.items[fileId]["data"])

    def export_media(self, fileId, mimeType):
        return SimpleNamespace(execute=lambda: b"EXPORTED:" + self.items[fileId]["data"])


def make_drive(fake, tmp):
    d = Drive.__new__(Drive)
    d.cfg = {"shared_drive": True, "root_folder_id": "ROOT"}
    d.base = Path(tmp)
    d.root = "ROOT"
    d.svc = fake
    return d


def main():
    tmp = Path(tempfile.mkdtemp())
    cfg = {"files_dir": str(tmp / "files"), "_base": str(tmp),
           "drive": {"enabled": True, "root_folder_id": "ROOT", "token": "token.json"}}
    logs = []
    p = SimpleNamespace(name="정수장A", log=lambda *a, **k: logs.append(a))

    fake = FakeDrive()
    fake.add("F1", "정수장A", "ROOT", GFOLDER)
    fake.add("F2", "01_수신원본", "F1", GFOLDER)
    fake.add("F3", "02_작업본", "F1", GFOLDER)
    # 03_제출본 폴더는 드라이브에 아직 없음
    fake.add("a1", "2026-10-16_수정일정표_v2.csv", "F2", "text/csv", b"id,due\nWBS-4.1,2026-11-06\n")
    fake.add("a2", "회의록.txt", "F2", data="회의 내용".encode("utf-8"))
    fake.add("a3", "주간:보고?.txt", "F2", data=b"bad chars")          # 윈도우에서 못 쓰는 글자
    fake.add("a4", "구글문서", "F2", GDOC, b"doc body")                 # 구글 문서 → .docx 로 변환
    fake.add("a5", "큰파일.pdf", "F2", "application/pdf", b"x", size=500)
    fake.add("b1", "주간보고-2026-10-19.hwpx", "F3", "application/octet-stream", b"HWPX")
    fake.add("z0", "하위", "F2", GFOLDER)                               # 하위 폴더는 건너뜀
    drive = make_drive(fake, tmp)

    # 1) 파일 없음 → 전부 내려받음
    assert not core.project_files_present(cfg, p), "처음엔 로컬 파일이 없어야 함"
    core.PULL_MAX_BYTES = 100
    r = core.drive_pull(cfg, p, drive)
    root = tmp / "files" / "정수장A"
    got = sorted(r["downloaded"])
    assert "01_수신원본/2026-10-16_수정일정표_v2.csv" in got, got
    assert (root / "01_수신원본" / "회의록.txt").read_text(encoding="utf-8") == "회의 내용"
    assert (root / "02_작업본" / "주간보고-2026-10-19.hwpx").read_bytes() == b"HWPX"
    assert (root / "01_수신원본" / "주간_보고_.txt").exists(), "윈도우 금지 문자는 _ 로 바뀌어야 함"
    assert (root / "01_수신원본" / "구글문서.docx").read_bytes() == b"EXPORTED:doc body", "구글 문서는 .docx 로 변환"
    assert r["too_big"] == ["01_수신원본/큰파일.pdf"], r["too_big"]
    assert not (root / "01_수신원본" / "큰파일.pdf").exists()
    assert r["missing_folders"] == ["03_제출본"], r["missing_folders"]
    assert not list(root.rglob("*.part")), "임시 파일이 남으면 안 됨"
    assert core.project_files_present(cfg, p)
    print("1) 처음 가져오기 OK:", len(got), "개")

    # 2) 다시 실행 → 새로 받는 것 없음 (페이지 넘김 포함해 모두 이미 있음으로 집계)
    r2 = core.drive_pull(cfg, p, drive)
    assert r2["downloaded"] == [] and r2["already"] == 5, r2
    print("2) 중복으로 받지 않음 OK (이미 있음", r2["already"], "개)")

    # 3) 로컬 파일이 있으면 덮어쓰지 않음
    (root / "01_수신원본" / "회의록.txt").write_text("내가 고친 내용", encoding="utf-8")
    fake.items["a2"]["data"] = "드라이브에서 바뀐 내용".encode("utf-8")
    core.drive_pull(cfg, p, drive)
    assert (root / "01_수신원본" / "회의록.txt").read_text(encoding="utf-8") == "내가 고친 내용"
    print("3) 로컬 파일 덮어쓰지 않음 OK")

    # 4) 읽기 전용: 폴더를 만들거나 쓰는 호출이 없어야 함 (find_folder 는 새로 만들지 않음)
    assert all("trashed = false" in q for q in fake.calls) and fake.writes == 0
    gone = Drive.find_folder(drive, ["없는프로젝트", "01_수신원본"])
    assert gone is None and "없는프로젝트" not in [i["name"] for i in fake.items.values()]
    print("4) 읽기 전용 OK (폴더를 만들지 않음)")

    # 5) 따옴표가 들어간 이름도 안전하게 찾음
    fake.add("Q1", "O'Brien", "ROOT", GFOLDER)
    assert Drive.find_folder(drive, ["O'Brien"]) == "Q1"
    print("5) 이름의 따옴표 처리 OK")

    # 6) 로그인(token.json)이 없으면 자동 가져오기를 하지 않음 (구글 로그인 창이 뜨면 안 됨)
    assert not core.drive_ready(cfg)
    (tmp / "token.json").write_text("{}")
    assert core.drive_ready(cfg)
    cfg["drive"]["enabled"] = False
    assert not core.drive_ready(cfg)
    cfg["drive"]["enabled"] = True
    print("6) drive_ready 확인 OK")

    # 7) 화면 쪽 자동 가져오기: 파일이 없을 때만 한 번 실행
    empty = tmp / "other"
    cfg2 = dict(cfg, files_dir=str(empty))
    webapp.CFG.clear()
    webapp.CFG.update(cfg2)
    webapp.PULL.clear()
    calls = []
    orig = core.drive_pull
    core.drive_pull = lambda c, pr, drive=None, log=True: (calls.append(1), {"downloaded": ["01_수신원본/x.txt"], "already": 0, "too_big": [], "missing_folders": []})[1]
    p2 = SimpleNamespace(name="정수장A", log=lambda *a, **k: None)
    first = webapp._auto_pull(p2)
    assert first and first["status"] in ("running", "done")
    for _ in range(50):
        if webapp.PULL["정수장A"]["status"] == "done":
            break
        time.sleep(0.05)
    assert webapp.PULL["정수장A"]["status"] == "done" and "1개" in webapp.PULL["정수장A"]["message"], webapp.PULL
    webapp._auto_pull(p2)
    assert len(calls) == 1, "같은 프로젝트는 한 번만 자동 실행"
    # 로컬에 파일이 있는 프로젝트는 건드리지 않음
    webapp.PULL.clear()
    webapp.CFG.update(cfg)
    assert webapp._auto_pull(p) is None and len(calls) == 1
    # 실패해도 화면은 계속 쓸 수 있게 error 상태만 남김
    webapp.PULL.clear()
    webapp.CFG.update(cfg2)

    def boom(*a, **k):
        raise SystemExit("권한 없음")

    core.drive_pull = boom
    webapp._auto_pull(p2)
    for _ in range(50):
        if webapp.PULL["정수장A"]["status"] == "error":
            break
        time.sleep(0.05)
    assert webapp.PULL["정수장A"]["status"] == "error" and "권한 없음" in webapp.PULL["정수장A"]["message"]
    core.drive_pull = orig
    print("7) 화면 자동 가져오기 OK (파일 없을 때만, 한 번만, 실패해도 안전)")
    print("✔ 모두 통과")


if __name__ == "__main__":
    main()
