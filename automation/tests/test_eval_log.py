"""평가 로그 도우미(scripts/eval_log.py) 시험 — 폴더·파일 자동 생성, 시간 재기·오류 기록, 종류별 샘플 로그가 앱 평가에서 전부 계산되는지.

    python tests/test_eval_log.py
"""
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import eval_log  # noqa: E402
from eval_log import EvalLog  # noqa: E402
from gailab_automation.features import ai_eval as ae  # noqa: E402

TMP = Path(tempfile.mkdtemp())


def main():
    # 1) 없는 폴더·파일을 알아서 만들고, 폴더 이름만 주면 그 안의 run.jsonl 을 쓴다
    log = EvalLog(TMP / "새폴더" / "하위" / "run.jsonl")
    assert log.path.is_file() and log.path.read_text(encoding="utf-8") == ""
    assert EvalLog(TMP / "폴더만").path == TMP / "폴더만" / "run.jsonl"
    print("1) 폴더·파일 자동 생성 OK")

    # 2) write 는 ts·error 를 채우고 이어서 쓴다, call 은 시간을 재고 오류는 error 로 남긴 채 계속한다
    log.write(label="a", pred="a", latency_ms=5)
    assert log.call(lambda x: x.upper(), "b", label="B") == "B"
    assert log.call(lambda x: 1 / 0, "c", label="C") is None
    rows = [json.loads(x) for x in log.path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3 and all("ts" in r for r in rows)
    assert rows[0]["error"] is False and rows[1]["pred"] == "B" and rows[1]["latency_ms"] >= 0
    assert "ZeroDivisionError" in rows[2]["error"] and "pred" not in rows[2]
    log2 = EvalLog(log.path)   # 있는 파일은 지우지 않고 이어 쓴다
    log2.write(label="x", pred="x")
    assert len(log.path.read_text(encoding="utf-8").splitlines()) == 4
    print("2) write·call·이어쓰기 OK")

    # 3) 종류별 샘플 로그를 만들어 앱이 읽으면, 그 종류의 지표가 하나도 빠짐없이 계산된다
    assert set(eval_log.KINDS) == set(ae.KIND_METRICS), "종류 목록이 앱과 같아야 함"
    for k in eval_log.KINDS:
        p = eval_log.make_sample(k, TMP / "샘플" / f"{k}.jsonl")
        recs, info = ae.read_logs(TMP / "샘플", log_path=p)
        assert len(recs) == 60 and info["bad"] == 0, (k, len(recs), info)
        metrics, why = ae.compute(k, recs)
        miss = [m for m in ae.KIND_METRICS[k] if m not in metrics]
        assert not miss, (k, miss, why)
        assert metrics.get("error_rate", 0) > 0 and "latency_ms" in metrics, (k, "운영 지표도 계산됨")
    print("3) 9종류 샘플 로그 전부 계산 OK")


main()
print("ALL OK")
