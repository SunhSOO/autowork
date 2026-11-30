"""'메일과 기록' 화면 데이터 시험 — 임시 폴더에서 시연 데이터로 확인 (실제 설정·볼트는 건드리지 않음).

    python tests/test_records.py
"""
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

from gailab_automation.domain import core
from gailab_automation.server import webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402


def main():
    webapp._reload()
    load_sample(webapp)
    s = webapp.state({"p": "정수장A"})
    recs = s["records"]

    # 1) 메일·회의록·과업지시서가 모두 목록에 있고, 최근 것이 위
    kinds = [r["kind"] for r in recs]
    assert sorted(kinds) == ["mail", "meeting", "sow"], kinds
    assert [r["received"] for r in recs] == sorted([r["received"] for r in recs], reverse=True)
    print("1) 목록 종류·정렬 OK:", kinds)

    # 2) 메일: 보낸 사람, 첨부 수, 분석으로 나온 변경 후보가 이어져 있음
    mail = next(r for r in recs if r["kind"] == "mail")
    assert mail["from"] and "client@example" in mail["from"], mail["from"]
    assert mail["attachments"] == 1
    assert len(mail["cands"]) == 1 and mail["cands"][0]["status"] == "pending" and mail["cands"][0]["new"] == "2026-11-06", mail["cands"]
    assert mail["preview"] and len(mail["preview"]) <= 90
    meeting = next(r for r in recs if r["kind"] == "meeting")
    assert meeting["cands"] and meeting["cands"][0]["id"] == mail["cands"][0]["id"], "같은 변경은 메일과 회의록이 한 후보를 같이 가리킴"
    sow = next(r for r in recs if r["kind"] == "sow")
    assert sow["cands"] == []
    print("2) 메일·회의록·과업지시서와 변경 후보 연결 OK")

    # 3) 상세는 기존 노트 조회로 받음: 메타(보낸 사람·첨부)와 본문, 첨부 내용 구역
    d = webapp.note({"p": "정수장A", "kind": "sources", "name": mail["name"]})
    assert d["meta"]["from"] == mail["from"] and d["meta"]["attachments"], d["meta"]
    assert d["body"].startswith("# "), "본문 첫 줄은 제목"
    print("3) 상세(노트 조회) OK")

    # 4) 확정하면 목록의 후보 상태가 '확정'으로 바뀜
    core.confirm(core.project(webapp.CFG, "정수장A"), mail["cands"][0]["id"], "테스트", __import__("datetime").date(2026, 10, 17), None, None, None)
    recs2 = webapp.state({"p": "정수장A"})["records"]
    assert next(r for r in recs2 if r["kind"] == "mail")["cands"][0]["status"] == "confirmed"
    print("4) 확정 후 상태 반영 OK")

    # 5) 충돌 사본·머리말 없는 파일이 섞여 있어도 목록이 깨지지 않음
    src_dir = Path(webapp.CFG["vault_dir"]) / "정수장A" / "sources"
    (src_dir / "mail-2026-10-16-제목 (1).md").write_text("충돌 사본", encoding="utf-8")
    (src_dir / "메모.md").write_text("머리말 없음", encoding="utf-8")
    assert len(webapp.state({"p": "정수장A"})["records"]) == 3
    print("5) 충돌 사본·머리말 없는 파일 제외 OK")

    # 6) 새로 만든 빈 프로젝트는 빈 목록
    core.create_project(webapp.CFG, "빈프로젝트")
    assert webapp.state({"p": "빈프로젝트"})["records"] == []
    print("6) 빈 프로젝트 OK")
    print("✔ 모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
