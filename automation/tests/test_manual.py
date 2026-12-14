"""사용 방법 메뉴얼 시험 — 메뉴얼.md 를 AI 질문하기가 찾아 답할 수 있는지, 메뉴얼이 가리키는 버튼 이름이 실제 화면에 있는지.

    python tests/test_manual.py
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
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.assistant import chat, manual  # noqa: E402


def main():
    text = (ROOT / "docs" / manual.MANUAL_NAME).read_text(encoding="utf-8")
    secs = manual.sections(text)
    assert len(secs) >= 20 and all(t and b for t, b in secs), "항목마다 제목과 내용이 있다"

    # 1) 질문 → 맞는 항목이 맨 앞에 온다
    cases = {"자료 넣기는 어떻게 해?": "자료 넣기", "작업 삭제하는 법 알려줘": "삭제", "작업 지우기": "삭제", "WBS 엑셀 어떻게 만들어?": "WBS 엑셀",
             "깃허브 후보 가져오기": "GitHub", "한글로 저장하려면": "한글", "연결 프로그램 설치하려면": "연결 프로그램", "일봄 어떻게 들어가?": "들어가",
             "대화창은 어떻게 써?": "대화창", "화면 동그라미 숨기기": "동그라미", "대화창에 파일 첨부": "첨부", "팀 기여도 어디서 봐?": "팀 기여도", "하이웍스 메일 가져오기": "하이웍스"}
    for q, key in cases.items():
        got = manual.search(text, q)
        assert got and key in got[0][0], (q, [t for t, _ in got])
    assert manual.search(text, "zzqqxx 없는말") == [], "맞는 게 없으면 비어 있다 (AI 가 목차로 다시 찾거나 '메뉴얼에 없다'고 답)"
    print("1) 질문으로 항목 찾기 OK")

    # 2) 조회 결과: 항목 전문 + 전체 목차, 파일이 없으면 오류 메시지
    r = manual.lookup(ROOT, "작업 삭제")
    assert r["sections"] and "되돌릴 수 없" in r["sections"][0]["text"] and len(r["toc"]) == len(secs)
    assert manual.lookup(ROOT, "")["sections"] == [] and manual.lookup(ROOT, "")["toc"]
    assert manual.manual_path(TMP / "없는폴더").is_file(), "프로젝트 폴더에 없으면 코드 폴더 옆의 메뉴얼을 쓴다"
    print("2) 조회 결과 OK")

    # 3) AI 도구·지침 연결
    os.environ["PM_PROJECT"] = "정수장A"
    from gailab_automation.assistant import mcp_server
    mcp_server.CFG["_base"] = str(ROOT)
    out = mcp_server.get_manual("엑셀 만드는 법")
    assert out["sections"] and "WBS" in out["sections"][0]["title"]
    assert "get_manual" in chat.TOOL_LABEL and chat.TOOL_LABEL["get_manual"]
    sk = chat._skills(ROOT)
    assert "get_manual" in sk and "사용 방법 안내" in sk
    assert "get_manual" in chat.system_prompt(ROOT, "정수장A", "정수장A", "2026-10-14", "담당A")
    print("3) AI 도구·지침 OK")

    # 4) 메뉴얼이 가리키는 버튼·화면 이름이 실제 화면에 있다 (화면 이름을 바꾸면 메뉴얼도 같이 고치게)
    ui = (ROOT / "gailab_automation" / "server" / "web" / "index.html").read_text(encoding="utf-8")
    for label in ("＋ 작업 추가", "GitHub에서 후보 가져오기", "선택한 항목 등록", "WBS 엑셀 만들기", "초안 만들기", "이 양식으로 저장", "제출본 확정", "단계 이름 편집",
                  "지금 동기화", "새 대화", "삭제", "자료 넣기", "처리 안 한 후보만", "일정과 업무", "개발 구조"):
        assert label in ui, label
    # 3.0.0부터 메뉴 이름은 기능 목록(server/features.py) 한 곳에 있다. 메뉴얼의 메뉴 이름이 거기 있어야 한다
    feats = (ROOT.parent / "server" / "features.py").read_text(encoding="utf-8")
    for label in ("메일·회의 기록", "파일 보관함", "작성한 문서", "변경 검토", "양식 찾기", "회사 연결 설정", "내 PC·AI 연결", "주간보고 작성·제출", "내 일정·업무"):
        assert f"'label': '{label}'" in feats and f"**{label}**" in text, label
    for label in ("＋ 작업 추가", "GitHub에서 후보 가져오기", "선택한 항목 등록", "WBS 엑셀 만들기", "초안 만들기", "이 양식으로 저장", "제출본 확정", "단계 이름 편집", "지금 동기화"):
        assert label in text, f"메뉴얼에 '{label}' 설명이 있어야 함"
    print("4) 메뉴얼의 화면 이름 OK")


main()
print("ALL OK")
