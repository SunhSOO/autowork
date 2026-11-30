"""WBS 엑셀 만들기 시험 — 발주처 양식(시트 2개 · 레벨은 열 위치 · 평균 수식 · 날짜로 칠하는 간트 · 조건부서식 · 개정이력) (임시 폴더에서만 동작).

    python tests/test_wbs_xlsx.py
"""
import datetime as dt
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

from openpyxl import load_workbook  # noqa: E402

from gailab_automation.domain import core
from gailab_automation.integrations import vault_sync
from gailab_automation.features import wbs_xlsx as wx
from gailab_automation.server import webapp  # noqa: E402
from gailab_automation.domain.vault import Project  # noqa: E402
from sample_helper import load_sample  # noqa: E402


def bad(fn, word):
    try:
        fn()
    except SystemExit as e:
        assert word in str(e), (word, str(e))
        return
    raise AssertionError("거절돼야 함: " + word)


def rgb(cell):
    return cell.fill.start_color.rgb[-6:] if cell.fill and cell.fill.fill_type == "solid" else None


def edge(cell, side):
    """셀 테두리 한 변의 선 종류 (없으면 None)."""
    x = getattr(cell.border, side)
    return x.style if x else None


def history(path):
    ws = load_workbook(path)["개정이력"]
    return [[c.value for c in row[1:6]] for row in ws.iter_rows(min_row=5) if row[1].value]


def main():
    # 1) 파일 이름 · 번호 분해 · 버전 올리기 · 날짜 글자
    d = dt.date(2026, 10, 13)
    assert wx.file_name("정수장A", "0.0.1", d) == "정수장A_WBS_0.0.1_10_13.xlsx"
    assert wx.file_name("정수장A", " v 1.2/최종 ", dt.date(2026, 3, 5)) == "정수장A_WBS_v1.2최종_03_05.xlsx", "버전의 공백·금지 글자는 뺌"
    assert wx.id_nums("WBS-2.1") == [2, 1] and wx.id_nums("SOW-4-1") == [4, 1] and wx.id_nums("WBS-5") == [5]
    assert wx.parse_phases("1. 분석 및 설계\n2) 상세 설계\n\n데이터 구축") == ["분석 및 설계", "상세 설계", "데이터 구축"]
    assert wx.bump("0.0.11") == "0.0.12" and wx.bump("1.0") == "1.1" and wx.bump("0.0.9") == "0.0.10"
    assert wx.date_text(dt.date(2025, 10, 4)) == "2025.10.04" and wx._text_date("2025.10.24") == dt.date(2025, 10, 24) and wx._text_date("없음") is None
    print("1) 이름·번호·버전 OK")

    # 2) 트리: 직접 연결한 상위 → 없으면 번호 앞부분. 번호 하나짜리 대표 작업(WBS-2)은 그 자체가 L1, 대표 작업이 없는 번호 묶음은 이름 있는 머리 줄 아래로
    tasks = {"WBS-1.1": {"name": "킥오프"}, "WBS-1.2": {"name": "요구사항"}, "WBS-2": {"name": "설계(상위)"}, "WBS-2.1": {"name": "API 설계"}, "WBS-3": {"name": "단독 작업"}}
    tree = wx.build_tree(tasks, ["분석", "설계"])
    assert [(n["kind"], n["number"], n["name"], n["level"]) for n in tree] == [("phase", "1.", "분석", 1), ("task", "2.", "설계(상위)", 1), ("task", "3.", "단독 작업", 1)], "대표 작업이 있으면 단계 이름은 쓰지 않음"
    assert [k["number"] for k in tree[0]["kids"]] == ["1.1", "1.2"] and [k["level"] for k in tree[0]["kids"]] == [2, 2] and [k["number"] for k in tree[1]["kids"]] == ["2.1"]
    assert [n["name"] for n in wx.build_tree({"WBS-1.1": {"name": "a"}, "WBS-1.2": {"name": "b"}}, [])] == ["1단계"], "이름 없으면 N단계"
    assert [n["number"] for n in wx.build_tree({"WBS-1.1": {"name": "a"}}, [])] == ["1.1"], "작업 하나뿐이면 머리 줄 없이 그 작업이 L1"
    deep = {t: {"name": t} for t in ("WBS-1", "WBS-1.1", "WBS-1.1.1", "WBS-1.1.1.1", "WBS-1.1.1.1.1", "WBS-1.2")}
    levels = {n["number"]: n["level"] for n in wx._walk(wx.build_tree(deep, []))}
    assert levels == {"1.": 1, "1.1": 2, "1.1.1": 3, "1.1.1.1": 4, "1.1.1.1.1": 4, "1.2": 2}, levels
    linked = {"WBS-1": {"name": "대분류"}, "WBS-1.1": {"name": "중분류"}, "WBS-7": {"name": "따로 번호 매긴 작업", "parent": "[[WBS-1.1]]"}, "WBS-8": {"name": "자기 자신", "parent": "WBS-8"}, "WBS-9": {"name": "없는 상위", "parent": "WBS-99"}}
    nodes = {n["id"]: n for n in wx._walk(wx.build_tree(linked, []))}
    assert nodes["WBS-7"]["level"] == 3 and nodes["WBS-7"]["number"] == "7", "직접 연결이 번호보다 우선, 번호 하나짜리가 하위면 점 없이"
    assert nodes["WBS-8"]["level"] == 1 and nodes["WBS-9"]["level"] == 1, "자기 자신·없는 작업을 가리키는 연결은 무시"
    print("2) 트리 OK")

    # 3) 진행율
    assert wx.progress_of({"status": "done"}) == 1 and wx.progress_of({"status": "in_progress"}) == 0.5 and wx.progress_of({"status": "todo", "progress": 0.7}) == 0.7
    print("3) 진행율 OK")

    # 4) 통합: 샘플 프로젝트 → 엑셀 (화면 API)
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    p = load_sample(webapp)
    sug = webapp.act("/api/wbs/prepare", {"p": "정수장A"})
    assert sug["version"] == "0.0.1" and sug["ready"] and sug["last_file"] == "" and sug["phases"] == []
    bad(lambda: webapp.act("/api/wbs/xlsx", {"p": "정수장A", "today": "2026-10-17", "version": ""}), "버전")
    phases = "1. 분석 및 설계\n2. 상세 설계\n3. 통합 및 테스트\n4. 문서화 및 이관"
    st0 = webapp.state({"p": "정수장A", "today": "2026-10-17"})["wbs"]
    assert st0["phases"] == [] and [r["title"] for r in st0["rows"] if r["kind"] == "phase"] == ["2단계", "3단계"], st0   # 1.1 과 4.1 은 혼자라 머리 줄 없음
    rs = webapp.act("/api/wbs/phases", {"p": "정수장A", "phases": phases, "by": "담당A", "today": "2026-10-17"})
    assert rs["phases"] == ["분석 및 설계", "상세 설계", "통합 및 테스트", "문서화 및 이관"] and "4개" in rs["message"]
    meta, _ = p.get("wbs", "단계")
    assert meta["phases"] == rs["phases"] and meta["type"] == "wbs_phases" and meta["by"] == "담당A", "볼트 노트로 저장(팀 공유)"
    assert "정수장A/wbs/단계.md" in vault_sync.local_notes(Path(webapp.CFG["vault_dir"])), "동기화 대상"
    stv = webapp.state({"p": "정수장A", "today": "2026-10-17"})["wbs"]
    ph = [r for r in stv["rows"] if r["kind"] == "phase"]
    assert [r["title"] for r in ph] == ["분석 및 설계", "상세 설계", "통합 및 테스트", "문서화 및 이관"] and [r["progress"] for r in ph] == [100, 75, 25, 0], ph
    assert [r["id"] for r in stv["rows"] if r["level"] == 2][:2] == ["WBS-1.1", "WBS-2.1"] and sorted(stv["leaves"]) == sorted(["WBS-1.1", "WBS-2.1", "WBS-2.2", "WBS-3.1", "WBS-3.2", "WBS-4.1"])

    r = webapp.act("/api/wbs/xlsx", {"p": "정수장A", "today": "2026-10-17", "version": "0.0.1", "writer": "담당A", "approver": "팀장", "change": "최초 작성"})
    assert r["file"] == "정수장A_WBS_0.0.1_10_17.xlsx" and Path(r["path"]).parent.name == "02_작업본" and Path(r["path"]).exists(), r
    wb = load_workbook(r["path"])
    assert wb.sheetnames == ["개정이력", "정수장A_WBS_2026"], wb.sheetnames
    print("4a) 시트 구성 OK")

    # 개정이력 시트
    rv = wb["개정이력"]
    assert "B2:F2" in {str(m) for m in rv.merged_cells.ranges} and rv["B2"].value.startswith("WBS (") and rv["B2"].font.size == 22 and rv["B2"].font.bold
    assert [rv[f"{c}4"].value for c in "BCDEF"] == ["날짜", "버전", "작성자", "승인자", "내 용"]
    assert rgb(rv["B4"]) == "000000" and rv["B4"].font.color.rgb[-6:] == "FFFFFF" and rv["B4"].font.bold
    assert history(r["path"])[-1] == ["2026.10.17", "0.0.1", "담당A", "팀장", "최초 작성"], history(r["path"])   # 날짜도 글자
    assert isinstance(rv["B5"].value, str) and rv["B5"].font.size == 10
    legend = [(rgb(rv[f"I{i}"]), rv[f"J{i}"].value) for i in range(4, 10)]
    assert legend == [("FF0000", "업무지연"), ("FFB689", "경고"), ("FFF7CC", "주의"), ("42C7F1", "진행중"), ("BAFF1A", "완료"), (None, "미진행")], legend
    assert [rv.column_dimensions[c].width for c in "ABCDEF"] == [13, 11.4, 10.2, 10.9, 12.2, 51.4]
    print("4b) 개정이력 OK")

    # WBS 시트: 머리 · 병합 · 월/주 · 링크 열
    ws = wb["정수장A_WBS_2026"]
    merged = {str(m) for m in ws.merged_cells.ranges}
    assert {"A1:D2", "E1:E2", "F1:F2", "G1:G2", "H1:H2", "M1:M2"} <= merged, merged   # 9~10월 = 4칸 → 링크는 M
    assert [ws[c].value for c in ("A1", "E1", "F1", "G1", "H1", "M1")] == ["작업명", "시작일", "종료일", "진행율", "비고", "노션 링크"]
    assert (ws["I1"].value, ws["K1"].value, ws["J1"].value) == ("9월", "10월", None), "월은 왼쪽 칸에만 (병합 없음)"
    assert [ws[c].value for c in ("I2", "J2", "K2", "L2")] == ["12주", "34주", "12주", "34주"]
    assert rgb(ws["G1"]) == rgb(ws["H1"]) == "96ACE4" and rgb(ws["I1"]) == rgb(ws["L2"]) == "A0B4E6"
    assert ws.sheet_view.zoomScale == 80 and ws.freeze_panes is None and ws.auto_filter.ref is None
    assert ws["A1"].font.name == "맑은 고딕" and ws["A1"].font.size == 11 and not ws["A1"].font.bold
    assert ws.column_dimensions["E"].width >= 13 and ws.column_dimensions["F"].width >= 13, "날짜 칸이 좁으면 엑셀에 ######## 로 보임"
    assert ws.column_dimensions["I"].width == 7.5 and ws["I2"].font.size == 9, "월 칸(주 열) 너비 7.5, 12주/34주 머리가 겹치지 않게"
    link = [c.column_letter for c in ws[1] if c.value == "노션 링크"]
    assert link and ws.column_dimensions[link[0]].width == 33.13, "노션 링크 열 너비"
    print("4c) WBS 머리 OK")

    # 계층: 레벨 = 열 위치, 번호는 글자에 직접, 날짜는 하위 min/max, 진행율 수식
    assert ws["A3"].value == "1. 분석 및 설계" and ws["B4"].value == "1.1 과업지시서 분석" and ws["A5"].value == "2. 상세 설계"
    assert ws["B6"].value == "2.1 API 설계" and ws["B7"].value == "2.2 기능 구현" and ws["A8"].value == "3. 통합 및 테스트" and ws["A11"].value == "4. 문서화 및 이관"
    assert ws["B3"].value is None and ws["A4"].value is None, "레벨이 다른 열은 비어 있음"
    assert (ws["E3"].value.date(), ws["F3"].value.date()) == (dt.date(2026, 9, 1), dt.date(2026, 9, 5))
    assert (ws["E5"].value.date(), ws["F5"].value.date()) == (dt.date(2026, 9, 8), dt.date(2026, 10, 10)), "상위 날짜 = 하위의 가장 빠른 시작 ~ 가장 늦은 종료"
    assert ws["E4"].number_format == "mm-dd-yy" and ws["G4"].number_format == "0%"
    assert ws["G4"].value == 1 and ws["G7"].value == 0.5, "하위(리프)는 숫자"
    assert ws["G3"].value == "=AVERAGE(G4)" and ws["G5"].value == "=AVERAGE(G6:G7)" and ws["G8"].value == "=AVERAGE(G9:G10)" and ws["G11"].value == "=AVERAGE(G12)", "상위는 바로 아래 자식의 평균 수식"
    assert "산출물: 요구사항 정리표" in ws["H4"].value and "근거: 제3조" in ws["H4"].value
    assert {ws.row_dimensions[r].height for r in range(3, 13)} == {16.5}, "모든 레벨의 작업 행 높이는 16.5 (비고가 길어도 자동으로 커지지 않음)"
    print("4d) 계층·수식 OK")

    # 간트: 날짜로 계산한 반달 칸, 레벨 색 (L1 808080 · L2 BFBFBF)
    assert rgb(ws["I4"]) == "BFBFBF" and rgb(ws["J4"]) is None and rgb(ws["K4"]) is None, "1.1 (9/1~9/5): 9월 앞 반만"
    assert rgb(ws["I6"]) == rgb(ws["J6"]) == "BFBFBF" and rgb(ws["K6"]) is None, "2.1 (9/8~9/19): 9월 앞·뒤 반"
    assert rgb(ws["I7"]) is None and rgb(ws["J7"]) == rgb(ws["K7"]) == "BFBFBF" and rgb(ws["L7"]) is None, "2.2 (9/22~10/10): 9월 뒤 반 + 10월 앞 반"
    assert [rgb(ws[c + "5"]) for c in "IJKL"] == ["808080", "808080", "808080", None], "L1 은 진회색"
    print("4e) 간트 OK")

    # 테두리: A~D 박스, L1 위쪽 선, E~G·간트 칸 thin, 비고(H) 없음
    assert edge(ws["A3"], "top") == "thin" and edge(ws["A3"], "left") == "thin" and edge(ws["D3"], "right") == "thin" and edge(ws["B3"], "top") == "thin"
    assert edge(ws["B4"], "top") is None and edge(ws["A4"], "left") == "thin" and edge(ws["A12"], "bottom") == "thin"
    assert edge(ws["E4"], "left") == "thin" and edge(ws["G4"], "bottom") == "thin" and edge(ws["I4"], "top") == "thin" and edge(ws["H4"], "left") is None
    print("4f) 테두리 OK")

    # 조건부서식: 진행율 칸 G3:G12, 우선순위 순서, 범례와 같은 색, 하루짜리 작업도 0 으로 나누지 않는 경과율
    cf = list(ws.conditional_formatting)
    assert len(cf) == 1 and str(cf[0].sqref) == "G3:G12", [str(c.sqref) for c in cf]
    rules = sorted(cf[0].rules, key=lambda x: x.priority)
    assert [x.dxf.fill.bgColor.rgb[-6:] for x in rules] == ["FF0000", "FFB689", "FFF7CC", "BAFF1A", "42C7F1"], "범례와 같은 색(주의도 FFF7CC)"
    f = [x.formula[0] for x in rules]
    assert f[0] == "AND(G3<1,F3<TODAY())" and f[3] == "G3=1" and f[4] == "AND(E3<=TODAY(),TODAY()<=F3)"
    assert "(F3-E3+1)" in f[1] and "/3" in f[1] and "/2" in f[2] and "F3>=TODAY()" in f[1] and all(x.stopIfTrue for x in rules)
    print("4g) 조건부서식 OK")

    # 5) 두 번째 버전: 버전 제안이 올라가고, 개정이력은 이어받고, 같은 버전·같은 날 다시 만들면 줄이 늘지 않음, 이전 파일은 보관
    sug = webapp.act("/api/wbs/prepare", {"p": "정수장A"})
    assert sug["version"] == "0.0.2" and sug["last_file"] == r["file"] and sug["phases"][0] == "분석 및 설계", sug
    r2 = webapp.act("/api/wbs/xlsx", {"p": "정수장A", "today": "2026-10-20", "version": "0.0.2", "writer": "담당A", "change": "일정 조정"})
    rows2 = history(r2["path"])
    assert [x[1] for x in rows2][-2:] == ["0.0.1", "0.0.2"] and rows2[-1][4] == "일정 조정" and rows2[-1][0] == "2026.10.20", rows2
    assert r2["file"] == "정수장A_WBS_0.0.2_10_20.xlsx" and Path(r["path"]).exists()
    r3 = webapp.act("/api/wbs/xlsx", {"p": "정수장A", "today": "2026-10-20", "version": "0.0.2", "writer": "담당A", "change": "일정 조정(수정)"})
    rows3 = history(r3["path"])
    assert len(rows3) == len(rows2) and rows3[-1][4] == "일정 조정(수정)"
    assert list((Path(r3["path"]).parent / "_이전버전").glob("정수장A_WBS_0.0.2_10_20_*.xlsx")), "이전 파일 보관"
    assert "WBS 엑셀 0.0.2" in (p.root / "log.md").read_text(encoding="utf-8")
    print("5) 개정이력 이어받기·재생성 OK")

    # 6) 상위 수식: 자식이 이어지지 않으면 콤마로 나열 (빠뜨리지 않게), 하루짜리 작업·날짜 없는 작업도 만들어짐, 링크 열
    p3 = Project(TMP / "vault3", "시험")
    p3.init()

    def put(tid, **kw):
        p3.put("tasks", tid, {"type": "task", "id": tid, "name": tid + " 이름", "status": "todo", **kw}, "x\n")

    put("WBS-1", name="헤드", start="2026-10-01", due="2026-10-31")
    put("WBS-1.1", start="2026-10-01", due="2026-10-10")
    put("WBS-1.1.1", start="2026-10-01", due="2026-10-01", progress=0.2)   # 하루짜리
    put("WBS-1.1.2", start="2026-10-02", due="2026-10-10", progress=0.4)
    put("WBS-1.2")                                                       # 날짜 없음
    put("WBS-1.2.1", link="https://example.com/a")
    out = TMP / "x3.xlsx"
    wx.build({}, p3, out, {"version": "1.0", "writer": "a", "phases": []}, dt.date(2026, 10, 5))
    w3 = load_workbook(out)["시험_WBS_2026"]
    assert w3["A3"].value == "1. 헤드" and w3["G3"].value == "=AVERAGE(G4,G7)", w3["G3"].value   # 1.1(4행)과 1.2(7행) 사이에 1.1 의 자식이 끼어 이어지지 않음
    assert w3["G4"].value == "=AVERAGE(G5:G6)" and w3["G7"].value == "=AVERAGE(G8)"
    assert w3["C5"].value == "1.1.1 WBS-1.1.1 이름" and w3["C6"].value == "1.1.2 WBS-1.1.2 이름" and w3["B7"].value == "1.2 WBS-1.2 이름"
    assert w3["E7"].value is None and w3["F7"].value is None, "날짜 없는 작업도 만들어짐"
    assert w3["K1"].value == "노션 링크" and w3["K8"].value == "https://example.com/a" and w3["K8"].hyperlink and w3.row_dimensions[8].height == 49.5   # 10월 한 달 = 2칸(I,J) → 링크 K
    print("6) 수식 나열·빈 날짜·링크 OK")

    # 7) 안전장치: 예전 파일(.WBS설정.json)의 단계 이름은 볼트에 없을 때만, openpyxl 이 없으면 설치 안내, 조회 전용·WBS 없음 거절
    legacy = TMP / "legacy"
    legacy.mkdir()
    (legacy / wx.SETTINGS_FILE).write_text('{"phases": ["예전 단계"]}', encoding="utf-8")
    emptyp = Project(TMP / "vault2", "x")
    assert wx.load_phases(emptyp, legacy) == ["예전 단계"]
    emptyp.put("wbs", "단계", {"phases": ["새 단계"]}, "x")
    assert wx.load_phases(emptyp, legacy) == ["새 단계"]
    real = wx.available
    wx.available = lambda: False
    try:
        bad(lambda: webapp.act("/api/wbs/xlsx", {"p": "정수장A", "today": "2026-10-21", "version": "9.0"}), "openpyxl")
        assert webapp.act("/api/wbs/prepare", {"p": "정수장A"})["ready"] is False
    finally:
        wx.available = real
    orig = core.vault_readonly
    core.vault_readonly = lambda cfg: True
    try:
        bad(lambda: webapp.act("/api/wbs/xlsx", {"p": "정수장A", "version": "9.0"}), "조회 전용")
    finally:
        core.vault_readonly = orig
    shutil.rmtree(p.root / "tasks")
    (p.root / "tasks").mkdir()
    bad(lambda: webapp.act("/api/wbs/xlsx", {"p": "정수장A", "today": "2026-10-21", "version": "9.0"}), "WBS 작업이 없어요")
    print("7) 안전장치 OK")


main()
print("ALL OK")
