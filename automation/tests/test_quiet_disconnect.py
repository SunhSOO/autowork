"""브라우저가 연결을 먼저 끊어도 서버 창에 오류가 쏟아지지 않는지 시험 (진짜 오류는 계속 보여야 함).

    python tests/test_quiet_disconnect.py
"""
import contextlib
import io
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
    srv = webapp.QuietServer.__new__(webapp.QuietServer)   # 소켓 없이 handle_error 만 시험

    # 1) 연결이 끊긴 정상 상황은 출력하지 않음 (윈도우 10053 포함)
    for exc in (ConnectionAbortedError(10053, "중단"), ConnectionResetError(), BrokenPipeError()):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
            try:
                raise exc
            except ConnectionError:
                srv.handle_error(None, ("127.0.0.1", 1))
        assert err.getvalue() == "", f"{type(exc).__name__} 는 조용해야 함: {err.getvalue()[:80]}"
    print("1) 연결 끊김은 조용히 OK")

    # 2) 진짜 오류는 그대로 보임
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
        try:
            raise RuntimeError("진짜 오류")
        except RuntimeError:
            srv.handle_error(None, ("127.0.0.1", 1))
    assert "진짜 오류" in err.getvalue() and "Traceback" in err.getvalue()
    print("2) 진짜 오류는 계속 출력 OK")

    # 3) 요청 처리(_run) 중 연결이 끊겨도 트레이스백을 찍거나 오류 응답을 다시 보내려 하지 않음
    h = webapp.Handler.__new__(webapp.Handler)
    sent = []
    h._json = lambda obj, code=200: sent.append((obj, code))

    def abort():
        raise ConnectionAbortedError(10053, "중단")

    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
        h._run(abort)
    assert err.getvalue() == "" and sent == [], (err.getvalue()[:80], sent)
    # 일반 오류는 여전히 500 응답
    with contextlib.redirect_stderr(io.StringIO()):   # 일부러 낸 오류의 출력은 숨김
        h._run(lambda: 1 / 0)
    assert sent and sent[-1][1] == 500
    print("3) _run: 끊김은 무시, 일반 오류는 500 OK")
    print("모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
