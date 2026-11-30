"""과업지시서를 엑셀(.xlsx)·CSV로 올리기 시험 (읽히는지·과업지시서로 알아보는지·납기 초기 결정) — 임시 폴더에서만 동작 (실제 볼트·설정은 건드리지 않음).

엑셀 파일은 이 파일 안에서 직접 만들고, 읽는 데는 Kordoc(Node.js)이 필요합니다. 없으면 엑셀 부분은 건너뜁니다.

    python tests/test_sow_xlsx.py
"""
import base64
import datetime as dt
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "sample_data" / "config.yaml", TMP / "config.yaml")   # 예시 프로젝트(정수장A)가 든 시험용 설정
shutil.copytree(ROOT / "sample_data", TMP / "sample_data")
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.domain import core
from gailab_automation.integrations import kordoc
from gailab_automation.server import webapp  # noqa: E402

# 설정·볼트는 임시 폴더를 쓰되, Kordoc(tools/kordoc)은 복사하지 않고 원래 위치를 그대로 씀
_cli_path, _need = kordoc.cli_path, kordoc._need
kordoc.cli_path = lambda base: _cli_path(ROOT)
kordoc._need = lambda base: _need(ROOT)

COLS = "ABCDEFGHIJ"
CT = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
      '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
      '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>')
STYLES = ('<?xml version="1.0" encoding="UTF-8"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
          '<fonts count="1"><font><sz val="11"/></font></fonts><fills count="1"><fill><patternFill patternType="none"/></fill></fills><borders count="1"><border/></borders>'
          '<cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14" applyNumberFormat="1"/></cellXfs></styleSheet>')


def make_xlsx(rows, date_cols=()):
    """최소한의 .xlsx 바이트. 문자열은 인라인으로, date_cols 의 열은 진짜 '날짜 칸'(일련번호+날짜 서식)으로 저장."""
    out = []
    for r, row in enumerate(rows, 1):
        cs = []
        for c, v in enumerate(row):
            ref = f"{COLS[c]}{r}"
            if r > 1 and c in date_cols and v:
                serial = (dt.date.fromisoformat(v) - dt.date(1899, 12, 30)).days
                cs.append(f'<c r="{ref}" s="1"><v>{serial}</v></c>')
            else:
                cs.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(v))}</t></is></c>')
        out.append(f'<row r="{r}">{"".join(cs)}</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             f'<sheetData>{"".join(out)}</sheetData></worksheet>')
    path = TMP / f"_{len(list(TMP.glob('_*.xlsx')))}.xlsx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="과업" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml", STYLES)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
    data = path.read_bytes()
    path.unlink()
    return data


def upload(name, data, kind="auto"):
    return webapp.act_upload({"p": "정수장A", "filename": name, "kind": kind, "data": base64.b64encode(data).decode(), "today": "2026-10-12"})


def drafts(src="과업지시서-"):
    p = core.project(webapp.CFG, "정수장A")
    return [(n, m) for n, m, _ in p.notes("sources") if m.get("kind") == "sow"]


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}   # 이 시험은 AI 없이 규칙만으로 읽는 경우를 확인
    webapp.CFG["vault_dir"] = str(TMP / "vault")
    webapp.CFG["files_dir"] = str(TMP / "files")
    core.project(webapp.CFG, "정수장A").init()

    TABLE = [["조항", "과업 내용", "산출물", "제출 기한"],
             ["제4조 1항", "수집 API를 설계한다.", "API 설계서", "2026-09-19"],
             ["제4조 2항", "수집·분석 기능을 구현한다.", "소스코드", "2026-10-10"],
             ["제5조 1항", "운영시험을 실시하고 시험 로그를 제출한다.", "시험 로그", "2026-10-24"],
             ["제7조", "수행사는 최종보고서를 2026년 10월 30일까지 제출한다.", "최종보고서", "2026-10-30"]]

    # 0) CSV 과업지시서는 Node.js 없이도 읽힘 (표 형태): 과업지시서로 등록되고 원문 글자가 남는다. 작업 후보는 만들지 않는다.
    csv = "\n".join(",".join(r) for r in TABLE).encode("utf-8")
    r = upload("과업지시서_csv.csv", csv)
    assert "과업지시서 등록" in r["message"] and "작업 후보" not in r["message"], r
    note = dict(drafts())["과업지시서-과업지시서_csv"]
    assert "task_drafts" not in note, "작업 후보 기능은 없앴다"
    src = core.project(webapp.CFG, "정수장A").get("sources", "과업지시서-과업지시서_csv")[1]
    assert "수집 API를 설계한다." in src and "2026-09-19" in src
    p = core.project(webapp.CFG, "정수장A")
    assert "최종보고서-납기" in p.decisions() and p.decisions()["최종보고서-납기"]["value"] == "2026-10-30", "문장 속 '~까지 제출' 기한은 초기 결정으로"
    print("0) CSV 표 형태 과업지시서 OK")

    try:
        kordoc._need(webapp.CFG["_base"])
    except SystemExit as e:
        print("엑셀 읽기에 필요한 Kordoc(Node.js)이 없어 엑셀 시험은 건너뜀:", str(e)[:60])
        print("✔ 통과 (CSV만)")
        return

    # 1) 표 형태 엑셀: 과업지시서로 등록되고 칸의 글자가 원문에 남는다
    r = upload("과업지시서_표.xlsx", make_xlsx(TABLE))
    assert "과업지시서 등록" in r["message"], r
    src = core.project(webapp.CFG, "정수장A").get("sources", "과업지시서-과업지시서_표")[1]
    assert "수집 API를 설계한다." in src and "API 설계서" in src, src[:300]
    print("1) 표 형태 엑셀 OK")

    # 2) 실제 '날짜 칸'(일련번호+날짜 서식)도 날짜 글자로 읽힘
    rows = [["조항", "과업 내용", "제출 기한"], ["제4조 1항", "수집 API를 설계한다.", "2026-09-19"], ["제4조 2항", "수집·분석 기능을 구현한다.", "2026-10-10"]]
    upload("과업지시서_날짜칸.xlsx", make_xlsx(rows, date_cols=(2,)))
    src = core.project(webapp.CFG, "정수장A").get("sources", "과업지시서-과업지시서_날짜칸")[1]
    assert "2026-09-19" in src and "2026-10-10" in src, src[:300]
    print("2) 날짜 칸 OK")

    # 3) 문장 형태 엑셀(한 칸에 조항 문장): 문장 속 납기 기한이 초기 결정으로
    rows = [["제4조 (과업 범위)"], ["1. 수집 API를 설계한다."], ["제7조 (납품)"], ["수행사는 최종보고서를 2026년 10월 30일까지 제출한다."]]
    upload("과업지시서_문장.xlsx", make_xlsx(rows))
    assert core.project(webapp.CFG, "정수장A").decisions()["최종보고서-납기"]["value"] == "2026-10-30"
    print("3) 문장 형태 엑셀 OK")

    # 4) 파일 이름에 '과업'이 없어도 내용(제n조)으로 과업지시서로 알아봄
    r = upload("계약서_별첨.xlsx", make_xlsx(TABLE))
    assert "과업지시서 등록" in r["message"], r
    print("4) 이름에 '과업' 없어도 내용으로 인식 OK")

    # 5) 과업지시서가 아닌 엑셀(회의록)은 글자가 깨지지 않고 기록으로 등록
    meeting = [["일시", "2026-10-17 10:00"], ["안건", "최종보고서 제출을 11월 6일로 조정"], ["결정", "발주처와 합의함"]]
    r = upload("주간회의.xlsx", make_xlsx(meeting))
    assert "기록 등록" in r["message"], r
    note = next(m_b for m_b in core.project(webapp.CFG, "정수장A").notes("sources") if "주간회의" in m_b[0])
    assert "최종보고서 제출을 11월 6일로 조정" in note[2], note[2][:200]
    print("5) 회의록 엑셀 OK (글자 깨지지 않음)")

    # 6) 종류를 직접 골라도 엑셀이 읽힘 (과업지시서로 지정)
    r = upload("표.xlsx", make_xlsx(TABLE), kind="sow")
    assert "과업지시서 등록" in r["message"], r
    print("6) 종류 직접 선택 OK")
    print("✔ 모두 통과")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
