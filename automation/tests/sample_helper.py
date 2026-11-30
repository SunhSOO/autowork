"""시험용 샘플 데이터 만들기 — sample_data/ 의 가상 예시(정수장A)로 '확정 대기' 상태까지 만든다 (임시 폴더에서만 쓸 것).

앱의 '시연 데이터' 기능은 없앴고, 시험이 같은 출발 상태를 쓰도록 이 도우미만 남겼다.
    from sample_helper import load_sample; load_sample(webapp)
"""
import datetime as dt
from pathlib import Path

from gailab_automation.domain import core
from gailab_automation.domain.extract import parse_eml


def load_sample(webapp):
    """샘플 WBS·과업지시서·초안·메일·회의록을 넣는다. 반환: 프로젝트."""
    cfg = webapp.CFG
    sd = Path(cfg["_base"]) / "sample_data"
    p = webapp._proj("정수장A") if "정수장A" in cfg.get("projects", {}) else webapp._proj(None)
    p.init()
    core.import_wbs(p, sd / "wbs.csv", dt.date(2026, 9, 1))
    core.import_sow(p, sd / "sow.md", dt.date(2026, 9, 1))
    core.draft_report(cfg, p, dt.date(2026, 10, 15))
    core.ingest(cfg, p, parse_eml(sd / "mail_2026-10-16.eml"), dt.date(2026, 10, 16))
    core.ingest(cfg, p, {"kind": "meeting", "subject": "주간회의", "text": (sd / "meeting_2026-10-17.txt").read_text(encoding="utf-8"),
                         "received": dt.datetime(2026, 10, 17)}, dt.date(2026, 10, 17))
    return p
