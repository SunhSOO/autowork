"""모델 선택 창 결과 읽기 시험 — 한글 경로가 윈도우 기본 인코딩(cp949)으로 와도 깨지지 않고, 취소·오류는 '빈 경로'/안내로 처리되는지.
창 자체(tkinter)는 사람이 눌러야 해서 시험하지 않고, 창을 띄우는 자리에 한글을 출력하는 프로그램을 넣어 본다.

    python tests/test_ai_pick.py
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

from gailab_automation.server import webapp  # noqa: E402


def main():
    # 1) 한글 경로: 자식이 기본 인코딩(cp949 등)으로 출력하려 해도 UTF-8 로 읽힌다 (예전에는 UnicodeDecodeError → 결과가 None → AttributeError)
    got = webapp._run_picker("print('C:/모델/감성분석/감성모델.pt')")
    assert got == "C:/모델/감성분석/감성모델.pt", got
    # 2) 창을 닫으면(아무것도 안 고르면) 빈 경로
    assert webapp._run_picker("print('')") == ""
    # 3) 자식이 오류로 끝나면 사람이 읽을 안내 (서버가 죽지 않음)
    try:
        webapp._run_picker("import sys; sys.stderr.write('No module named tkinter'); sys.exit(1)")
        raise AssertionError("안내가 나와야 함")
    except SystemExit as e:
        assert "열지 못했어요" in str(e) and "tkinter" in str(e), str(e)
    # 4) 잘못된 글자가 섞여 와도 깨지지 않는다
    out = webapp._run_picker("import sys; sys.stdout.buffer.write(bytes([0x43, 0x3a, 0x2f, 0xb8, 0xf0, 0x2f, 0x61]))")   # 0xb8 0xf0 는 UTF-8 로는 잘못된 바이트
    assert out.startswith("C:/") and out.endswith("/a"), out
    print("OK 모델 선택 창 결과 읽기")


main()
print("ALL OK")
