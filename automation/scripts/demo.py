"""시연 시나리오 (윈도우·맥·리눅스 공통): 프로젝트 시작 → 메일 수집 → 확정 → 문서 재작성.  python demo.py"""
import os
import shutil
import sys
from pathlib import Path

here = Path(__file__).resolve().parent.parent   # 프로젝트 폴더 (scripts/ 의 위)
sys.path.insert(0, str(here))
os.chdir(here)   # 'sample_data/...' 같은 상대 경로가 프로젝트 폴더 기준이 되게

from gailab_automation.cli import main  # noqa: E402
# 이 스크립트는 vault/ 와 files/ 를 모두 지우고 시연 데이터로 다시 만듭니다. 쓰던 데이터가 있으면 멈춥니다.
used = [d for d in ("vault", "files") if (here / d).is_dir() and any(f.is_file() for f in (here / d).rglob("*"))]
if used and "--yes" not in sys.argv:
    raise SystemExit(f"⚠ {', '.join(used)} 폴더에 파일이 있어요. demo.py 는 이 폴더들을 모두 지우고 시연 데이터로 바꿉니다.\n"
                     "  쓰던 데이터를 잃어도 괜찮을 때만:  python demo.py --yes")
for d in ("vault", "files"):
    shutil.rmtree(here / d, ignore_errors=True)

# 예시 프로젝트(정수장A)는 config/config.yaml 에 없으므로, 시험용 설정(sample_data/config.yaml)의 항목을 이 PC 설정에 등록한다.
import yaml  # noqa: E402
from gailab_automation.server import settings  # noqa: E402

SAMPLE = yaml.safe_load((here / "sample_data" / "config.yaml").read_text(encoding="utf-8"))["projects"]
settings.update(here, {"projects": SAMPLE})


def run(title, *args):
    if title:
        print(f"\n━━━━━━━━ {title} ━━━━━━━━")
    main(list(args))


run("1. 프로젝트 시작 (9/01)", "--today", "2026-09-01", "init")
run("", "--today", "2026-09-01", "import-wbs", "sample_data/wbs.csv")
run("", "--today", "2026-09-01", "import-sow", "sample_data/sow.md")
run("   변경 전 주간보고 초안", "--today", "2026-10-15", "draft")
run("3. 발주처 메일 수집 (10/16)", "--today", "2026-10-16", "ingest-mail", "sample_data/mail_2026-10-16.eml")
run("   회의록 등록 (10/17)", "--today", "2026-10-17", "ingest-note", "sample_data/meeting_2026-10-17.txt",
    "--kind", "meeting", "--date", "2026-10-17", "--title", "주간회의")
run("4. 확정 전 검토", "--today", "2026-10-17", "review")
inbox = sorted((here / "vault" / "정수장A" / "inbox").glob("*.md"))
cid = next((c for c in inbox if "납기" in c.stem), inbox[0]).stem  # AI가 켜져 있으면 후보가 여러 개라 납기 후보를 고름
run("   담당A 확정 → WBS 반영", "--today", "2026-10-17", "confirm", cid, "--by", "담당A",
    "--reason", "추가 운영시험 결과 반영 (10/17 회의 확정)")
run("5. 관리자 화면 (문서 미반영 감지)", "--today", "2026-10-17", "status")
run("6. 문서 재작성 (10/19)", "--today", "2026-10-19", "draft")
print("\n✔ 완료. start.bat 으로 앱을 켜서 '현황'과 '검토·확정'을 보세요. 옵시디언에서는 vault 폴더를 볼트로 열어 보세요.")
