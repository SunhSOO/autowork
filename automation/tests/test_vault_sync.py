"""볼트 동기화(앱 방식) 시험 — 가짜 드라이브 + 임시 폴더 두 개(팀원 A, B). 실제 구글 계정·볼트는 건드리지 않음.

    python tests/test_vault_sync.py
"""
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gailab_automation.integrations import vault_sync as vs  # noqa: E402
from gailab_automation.integrations.drive import GFOLDER, Drive  # noqa: E402


class FakeDrive:
    """files().list/create/update/get_media 를 흉내 낸 메모리 드라이브 (md5Checksum 포함)."""

    def __init__(self):
        self.items, self.n, self.writes = {}, 0, 0

    def files(self):
        return self

    def _new(self, name, parent, mime, data=b""):
        self.n += 1
        i = f"id{self.n}"
        self.items[i] = {"id": i, "name": name, "parent": parent, "mimeType": mime, "data": data}
        return i

    def _md5(self, it):
        return hashlib.md5(it["data"]).hexdigest() if it["mimeType"] != GFOLDER else None

    def list(self, q, fields, pageSize=100, pageToken=None, **kw):
        parent = q.split("'")[1]
        rows = sorted((i for i in self.items.values() if i["parent"] == parent and not i.get("trashed")), key=lambda r: r["id"])
        start = int(pageToken or 0)
        out = {"files": [{"id": r["id"], "name": r["name"], "mimeType": r["mimeType"], "md5Checksum": self._md5(r)}
                         for r in rows[start:start + 3]]}
        if start + 3 < len(rows):
            out["nextPageToken"] = str(start + 3)
        return SimpleNamespace(execute=lambda: out)

    def create(self, body, fields="id", media_body=None, **kw):
        self.writes += 1
        data = media_body.getbytes(0, media_body.size()) if media_body else b""
        i = self._new(body["name"], body["parents"][0], body.get("mimeType", "text/markdown"), data)
        return SimpleNamespace(execute=lambda: {"id": i, "md5Checksum": self._md5(self.items[i])})

    def update(self, fileId, media_body=None, body=None, fields="id", **kw):
        self.writes += 1
        if body and body.get("trashed"):   # 드라이브 휴지통으로
            self.items[fileId]["trashed"] = True
            return SimpleNamespace(execute=lambda: {"id": fileId})
        self.items[fileId]["data"] = media_body.getbytes(0, media_body.size())
        return SimpleNamespace(execute=lambda: {"id": fileId, "md5Checksum": self._md5(self.items[fileId])})

    def get_media(self, fileId, **kw):
        return SimpleNamespace(execute=lambda: self.items[fileId]["data"])

    def remote_text(self, rel):
        parts = rel.split("/")
        parent = next(i["id"] for i in self.items.values() if i["name"] == vs.REMOTE_DIR)
        for name in parts:
            it = next(i for i in self.items.values() if i["parent"] == parent and i["name"] == name)
            parent = it["id"]
        return it["data"].decode("utf-8")


def make_drive(fake, tmp):
    d = Drive.__new__(Drive)
    d.cfg = {"shared_drive": True, "root_folder_id": "ROOT"}
    d.base, d.root, d.svc = Path(tmp), "ROOT", fake
    return d


def pc(tmp, name):
    base = tmp / name
    (base / "vault").mkdir(parents=True)
    return {"_base": str(base), "vault_dir": str(base / "vault"), "drive": {"vault_sync": True, "root_folder_id": "ROOT"}}


def put(cfg, rel, text):
    p = Path(cfg["vault_dir"]) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def get(cfg, rel):
    return (Path(cfg["vault_dir"]) / rel).read_text(encoding="utf-8")


def main():
    tmp = Path(tempfile.mkdtemp())
    try:
        fake = FakeDrive()
        drv = make_drive(fake, tmp)
        A, B = pc(tmp, "A"), pc(tmp, "B")

        # 1) A가 노트 3개를 만들면 드라이브에 올라가고, B가 받아 감 (폴더 구조 _vault/프로젝트/종류/노트.md)
        put(A, "정수장A/decisions/최종보고서-납기.md", "---\ntopic: x\n---\n납기 11-06\n")
        put(A, "정수장A/tasks/WBS-1.1.md", "---\nname: 설계\n---\n본문\n")
        put(A, "정수장A/log.md", "# 기록\n\n- 10-12 A가 시작\n")
        r = vs.sync(A, drv)
        assert sorted(r["pushed"]) == ["정수장A/decisions/최종보고서-납기.md", "정수장A/log.md", "정수장A/tasks/WBS-1.1.md"], r
        assert "납기 11-06" in fake.remote_text("정수장A/decisions/최종보고서-납기.md")
        r = vs.sync(B, drv)
        assert len(r["pulled"]) == 3 and not r["pushed"], r
        assert "납기 11-06" in get(B, "정수장A/decisions/최종보고서-납기.md")
        print("1) 올리기 → 받기 OK (", len(r["pulled"]), "개 )")

        # 2) 바뀐 게 없으면 아무것도 하지 않음 (쓰기 호출 0)
        w = fake.writes
        r1, r2 = vs.sync(A, drv), vs.sync(B, drv)
        assert fake.writes == w and not any(r1[k] or r2[k] for k in ("pushed", "pulled", "conflicts")), (r1, r2)
        assert vs.pending(A) == 0 and vs.pending(B) == 0
        print("2) 변경 없음 → 아무 것도 안 함 OK")

        # 3) A가 한 노트만 고치면 그 노트만 올라가고, B가 그것만 받음
        put(A, "정수장A/decisions/최종보고서-납기.md", "---\ntopic: x\n---\n납기 11-13\n")
        assert vs.pending(A) == 1
        r = vs.sync(A, drv)
        assert r["pushed"] == ["정수장A/decisions/최종보고서-납기.md"], r
        r = vs.sync(B, drv)
        assert r["pulled"] == ["정수장A/decisions/최종보고서-납기.md"] and "11-13" in get(B, "정수장A/decisions/최종보고서-납기.md")
        print("3) 바뀐 노트만 반영 OK")

        # 4) 같은 노트를 둘 다 고치면 → 어느 쪽도 덮어쓰지 않고 충돌 사본
        put(A, "정수장A/tasks/WBS-1.1.md", "---\nname: 설계\n---\nA가 고침\n")
        put(B, "정수장A/tasks/WBS-1.1.md", "---\nname: 설계\n---\nB가 고침\n")
        vs.sync(A, drv)
        r = vs.sync(B, drv)
        assert r["conflicts"] == ["정수장A/tasks/WBS-1.1.md"] and not r["pushed"], r
        assert "B가 고침" in get(B, "정수장A/tasks/WBS-1.1.md"), "내 노트는 그대로"
        assert "A가 고침" in fake.remote_text("정수장A/tasks/WBS-1.1.md"), "드라이브도 그대로"
        assert "A가 고침" in get(B, "정수장A/tasks/WBS-1.1 (충돌한 사본).md"), "드라이브 쪽 내용은 사본으로"
        from gailab_automation.domain.vault import CONFLICT_RE
        assert CONFLICT_RE.search("WBS-1.1 (충돌한 사본)")
        r = vs.sync(B, drv)   # 다시 돌려도 사본이 늘거나 덮어쓰지 않음
        assert r["conflicts"] == ["정수장A/tasks/WBS-1.1.md"] and not r["pushed"]
        assert len(list((Path(B["vault_dir"]) / "정수장A/tasks").glob("*충돌한*"))) == 1
        print("4) 동시 수정 → 충돌 사본, 덮어쓰기 없음 OK")

        # 5) 충돌을 사람이 정리(내 노트를 고침)하면 그때 올라가고 충돌 표시가 사라짐
        put(B, "정수장A/tasks/WBS-1.1.md", "---\nname: 설계\n---\nA·B 합침\n")
        r = vs.sync(B, drv)
        assert r["pushed"] == ["정수장A/tasks/WBS-1.1.md"] and not r["conflicts"], r
        vs.sync(A, drv)
        assert "합침" in get(A, "정수장A/tasks/WBS-1.1.md")
        (Path(B["vault_dir"]) / "정수장A/tasks/WBS-1.1 (충돌한 사본).md").unlink()
        assert not vs.sync(B, drv)["conflicts"]
        print("5) 충돌 정리 후 반영 OK")

        # 6) log.md 는 줄 단위로 합쳐짐 (둘 다 한 줄씩 추가)
        put(A, "정수장A/log.md", get(A, "정수장A/log.md") + "- 10-13 A 추가\n")
        put(B, "정수장A/log.md", get(B, "정수장A/log.md") + "- 10-13 B 추가\n")
        vs.sync(A, drv)
        r = vs.sync(B, drv)
        assert r["merged"] == ["정수장A/log.md"] and not r["conflicts"], r
        vs.sync(A, drv)
        for cfg in (A, B):
            t = get(cfg, "정수장A/log.md")
            assert "A 추가" in t and "B 추가" in t and "A가 시작" in t and t.count("A 추가") == 1, t
        assert "B 추가" in fake.remote_text("정수장A/log.md") and "A 추가" in fake.remote_text("정수장A/log.md")
        print("6) log.md 줄 단위 합치기 OK")

        # 7) 삭제 전달: A가 지우면 드라이브(휴지통)와 B에서도 지워지고, B 쪽 파일은 .삭제됨 에 보관된다
        put(A, "정수장A/tasks/임시.md", "---\nname: 임시\n---\n본문\n")
        vs.sync(A, drv); vs.sync(B, drv)
        assert (Path(B["vault_dir"]) / "정수장A/tasks/임시.md").exists()
        (Path(A["vault_dir"]) / "정수장A/tasks/임시.md").unlink()
        r = vs.sync(A, drv)
        assert r["removed"] == ["정수장A/tasks/임시.md"] and "정수장A/tasks/임시.md" not in r["pushed"] and not r["pulled"], r
        assert "정수장A/tasks/임시.md" not in vs.remote_notes(drv)[0], "드라이브에서도 사라짐"
        assert any(i.get("trashed") for i in fake.items.values()), "완전 삭제가 아니라 휴지통"
        r = vs.sync(B, drv)
        assert r["deleted"] == ["정수장A/tasks/임시.md"] and not (Path(B["vault_dir"]) / "정수장A/tasks/임시.md").exists()
        kept = list((Path(B["vault_dir"]) / vs.TRASH_DIR).glob("*/정수장A/tasks/임시.md"))
        assert len(kept) == 1 and "본문" in kept[0].read_text(encoding="utf-8"), "복구용 보관"
        assert "정수장A/tasks/임시.md" not in vs.local_notes(Path(B["vault_dir"])) and not vs.sync(B, drv)["deleted"], "보관함은 동기화 대상이 아님"
        assert "정수장A/tasks/임시.md" not in vs.sync(A, drv)["pushed"], "되살리지 않음"
        # 지우지 않은 다른 노트는 그대로
        assert "11-13" in fake.remote_text("정수장A/decisions/최종보고서-납기.md") and "11-13" in get(B, "정수장A/decisions/최종보고서-납기.md")
        print("7) 삭제 전달 OK")

        # 7-1) 지운 뒤 상대가 고쳤으면 고친 쪽이 이김 (되살림)
        put(A, "정수장A/tasks/되살림.md", "---\nname: x\n---\n처음\n")
        vs.sync(A, drv); vs.sync(B, drv)
        (Path(A["vault_dir"]) / "정수장A/tasks/되살림.md").unlink()
        put(B, "정수장A/tasks/되살림.md", "---\nname: x\n---\nB가 고침\n")
        vs.sync(B, drv)   # B 가 먼저 올림
        r = vs.sync(A, drv)
        assert "정수장A/tasks/되살림.md" in r["pulled"] and not r["removed"], r
        assert "B가 고침" in get(A, "정수장A/tasks/되살림.md")
        # 반대: A 가 지우기 전에 드라이브에서 지워졌는데 B 가 안 올린 변경이 있으면 B 의 변경이 이김
        vs.sync(A, drv)
        (Path(A["vault_dir"]) / "정수장A/tasks/되살림.md").unlink()
        vs.sync(A, drv)   # 드라이브에서 지움
        put(B, "정수장A/tasks/되살림.md", "---\nname: x\n---\nB가 또 고침\n")
        r = vs.sync(B, drv)
        assert "정수장A/tasks/되살림.md" in r["pushed"] and not r["deleted"], r
        print("7-1) 지운 뒤 고친 쪽이 이김 OK")

        # 7-2) 안전장치: 드라이브가 통째로 비어 보이면(목록 오류 등) 아무것도 지우지 않고, 많은 삭제는 멈춘다. log.md 는 지우지 않는다.
        before = sorted(vs.local_notes(Path(B["vault_dir"])))
        orig_rn = vs.remote_notes
        vs.remote_notes = lambda d: ({}, {})
        r = vs.sync(B, drv)
        vs.remote_notes = orig_rn
        assert not r["deleted"] and "찾지 못해" in r["delete_blocked"] and sorted(vs.local_notes(Path(B["vault_dir"]))) == before, r
        for i in range(12):
            put(A, f"정수장A/inbox/대량-{i}.md", f"---\nstatus: pending\n---\n{i}\n")
        vs.sync(A, drv); vs.sync(B, drv)
        for i in range(12):
            (Path(A["vault_dir"]) / f"정수장A/inbox/대량-{i}.md").unlink()
        (Path(A["vault_dir"]) / "정수장A/log.md").unlink()
        r = vs.sync(A, drv)
        assert not r["removed"] and "한꺼번에" in r["delete_blocked"], r
        assert "정수장A/inbox/대량-0.md" in vs.remote_notes(drv)[0] and "정수장A/log.md" in vs.remote_notes(drv)[0], "멈췄으니 드라이브는 그대로, log.md 는 어떤 경우에도 지우지 않음"
        vs.sync(A, drv)   # 멈춘 동안 되살리지도 않는다 (예전처럼 건드리지 않음)
        for i in range(12):
            assert not (Path(A["vault_dir"]) / f"정수장A/inbox/대량-{i}.md").exists()
        for i in range(12):   # 뒷정리: 이후 시험이 영향받지 않게 양쪽에서 같은 상태로
            Path(B["vault_dir"], f"정수장A/inbox/대량-{i}.md").unlink(missing_ok=True)
        print("7-2) 삭제 안전장치 OK")

        # 8) 처음 만나는 PC 에 같은 이름·다른 내용 노트가 있으면 충돌로 처리 (덮어쓰지 않음)
        C = pc(tmp, "C")
        put(C, "정수장A/tasks/WBS-1.1.md", "---\nname: 설계\n---\nC의 옛날 내용\n")
        r = vs.sync(C, drv)
        assert r["conflicts"] == ["정수장A/tasks/WBS-1.1.md"], r
        assert "C의 옛날 내용" in get(C, "정수장A/tasks/WBS-1.1.md") and "합침" in fake.remote_text("정수장A/tasks/WBS-1.1.md")
        assert all("충돌한" not in k for k in vs.local_notes(Path(C["vault_dir"]))), "사본은 목록(올리기 대상)에서 제외"
        print("8) 처음 동기화 충돌 OK")

        # 9) 줄바꿈(CRLF/LF) 차이만으로는 바뀐 것으로 보지 않음, 충돌 사본은 올라가지 않음
        p = Path(A["vault_dir"]) / "정수장A/tasks/WBS-1.1.md"
        p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
        assert vs.pending(A) == 0
        assert all("충돌한" not in k for k in vs.remote_notes(drv)[0])
        print("9) 줄바꿈 차이 무시·사본 비업로드 OK")

        # 10) 한 노트가 실패해도 나머지는 계속, 상태는 저장
        put(A, "정수장A/inbox/후보-1.md", "---\nstatus: pending\n---\nx\n")
        put(A, "정수장A/inbox/후보-2.md", "---\nstatus: pending\n---\ny\n")
        orig = drv.create_file
        drv.create_file = lambda parent, name, data: (_ for _ in ()).throw(RuntimeError("네트워크 끊김")) if "후보-1" in name else orig(parent, name, data)
        r = vs.sync(A, drv)
        drv.create_file = orig
        assert r["pushed"] == ["정수장A/inbox/후보-2.md"] and len(r["errors"]) == 1 and "후보-1" in r["errors"][0], r
        assert vs.sync(A, drv)["pushed"] == ["정수장A/inbox/후보-1.md"], "실패한 것은 다음 번에 다시"
        print("10) 일부 실패에도 계속 OK")

        # 11) 막는 조건
        assert vs.blocked_reason({"drive": {}}) == "꺼져 있어요"
        assert "조회 전용" in vs.blocked_reason({"drive": {"vault_sync": True}, "vault_readonly": True})
        print("11) 동기화 불가 조건 안내 OK")
        # 12) 드라이브 쪽 노트가 읽을 수 없는 형식으로 깨지면(드라이브 웹에서 고친 경우) 덮어쓰지 않고 사본으로, 읽을 수 없는 노트는 건너뜀
        from gailab_automation.domain.vault import Project, broken_notes
        good = "---\ntype: source\nkind: sow\n---\n본문\n"
        put(A, "정수장A/sources/과업지시서.md", good)
        vs.sync(A, drv)
        vs.sync(B, drv)
        rid = next(i["id"] for i in fake.items.values() if i["name"] == "과업지시서.md")
        fake.items[rid]["data"] = "---\n\ntype: source kind: sow received: 'x'\n\n---\n본문\n".encode("utf-8")   # 줄바꿈이 무너진 머리말
        r = vs.sync(B, drv)
        assert r["conflicts"] == ["정수장A/sources/과업지시서.md"] and not r["pulled"], r
        assert get(B, "정수장A/sources/과업지시서.md") == good, "내 노트는 그대로"
        assert "kind: sow" in get(B, "정수장A/sources/과업지시서 (충돌한 사본).md")
        put(B, "정수장A/sources/깨진.md", "---\n\ntype: source kind: sow received: 'x'\n---\n")
        assert broken_notes(Path(B["vault_dir"])) == ["정수장A/sources/깨진.md"]
        assert [n for n, _, _ in Project(Path(B["vault_dir"]), "정수장A").notes("sources")] == ["과업지시서"], "깨진 노트는 건너뜀(화면이 죽지 않음)"
        print("12) 깨진 노트 보호 OK")

        # 13) AI 평가: A 가 평가해서 evals·models 노트가 생기면 드라이브로 올라가고, B 가 받아 화면(view)에서 같은 수치를 본다
        from gailab_automation.features import ai_eval
        pa = Project(Path(A["vault_dir"]), "정수장A")
        pa.put("models", "감성분류", {"type": "ai_model", "name": "감성분류", "folder": "감성분류", "kind": "classification", "wbs": "", "targets": [], "created": "2026-10-13"}, "# 감성분류\n")
        pa.put("evals", "classification_2026-10-13", {"type": "ai_eval", "model": "감성분류", "model_kind": "classification", "date": "2026-10-13",
                                                       "time": "2026-10-13T10:00:00+09:00", "timezone": "UTC+09:00", "metrics": {"accuracy": 91.5}, "targets": [], "passed": 0, "total": 0}, "본문\n")
        r = vs.sync(A, drv)
        assert "정수장A/evals/classification_2026-10-13.md" in r["pushed"] and "정수장A/models/감성분류.md" in r["pushed"], r
        r = vs.sync(B, drv)
        assert "정수장A/evals/classification_2026-10-13.md" in r["pulled"], r
        seen = ai_eval.view(str(Path(B["_base"]) / "files"), Project(Path(B["vault_dir"]), "정수장A"))
        assert seen["models"][0]["latest"]["metrics"] == {"accuracy": 91.5}, "팀원 PC 에서도 같은 평가 수치가 보임"
        print("13) AI 평가 노트 공유 OK")
        print("✔ 모두 통과")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
