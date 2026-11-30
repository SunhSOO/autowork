"""'내 양식'(기본 틀 + 글꼴·크기·표지·결재란 옵션) 시험 — 검사, 저장·삭제, kordoc 옵션 변환, 실제 변환(Kordoc 이 설치돼 있을 때) (임시 폴더에서만 동작).

    python tests/test_custom_forms.py
"""
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp())
shutil.copy(ROOT / "sample_data" / "config.yaml", TMP / "config.yaml")   # 예시 프로젝트(정수장A)가 든 시험용 설정
shutil.copytree(ROOT / "sample_data", TMP / "sample_data")
os.environ["GAILAB_CONFIG"] = str(TMP / "config.yaml")

from gailab_automation.integrations import kordoc
from gailab_automation.server import webapp  # noqa: E402
from sample_helper import load_sample  # noqa: E402


def bad(fn, word):
    try:
        fn()
    except SystemExit as e:
        assert word in str(e), (word, str(e))
        return
    raise AssertionError("거절돼야 함: " + word)


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    load_sample(webapp)   # 프로젝트가 있어야 state 가 문서 작성 화면용 값(presets·forms)을 준다

    # 1) 검사: 이름·기본 틀·범위·색 번호
    name, f = kordoc.clean_form(" 우리 보고서 ", {"base": "보고서", "font": "gothic", "pt": "11", "line_spacing": "160", "approval": "담당, 팀장", "page_numbers": "on", "band_color": "#DFE6F7"})
    assert name == "우리 보고서" and f["pt"] == 11 and f["approval"] == "담당,팀장" and f["cover"] == "" and f["org"] == ""
    bad(lambda: kordoc.clean_form("", {}), "1~20자")
    bad(lambda: kordoc.clean_form("보고서", {}), "기본 양식 이름")
    bad(lambda: kordoc.clean_form("x", {"base": "없는틀"}), "8가지")
    bad(lambda: kordoc.clean_form("x", {"font": "궁서"}), "글꼴")
    bad(lambda: kordoc.clean_form("x", {"pt": "99"}), "8~20")
    bad(lambda: kordoc.clean_form("x", {"pt": "크게"}), "숫자")
    bad(lambda: kordoc.clean_form("x", {"line_spacing": "10"}), "100~250")
    bad(lambda: kordoc.clean_form("x", {"approval": "가,나,다,라,마,바,사"}), "6칸")
    bad(lambda: kordoc.clean_form("x", {"cover": "maybe"}), "표지")
    bad(lambda: kordoc.clean_form("x", {"band_color": "red"}), "색 번호")
    print("1) 입력 검사 OK")

    # 2) kordoc 옵션: 빈 칸은 넘기지 않음, on/off 는 켜기·끄기 플래그
    assert kordoc.form_args({"base": "보고서", "font": "", "pt": "", "cover": ""}) == []
    a = kordoc.form_args(f)
    assert a[:2] == ["--font", "gothic"] and "--pt" in a and "11" in a and "--page-numbers" in a and "--cover" not in a, a
    assert "--no-toc" in kordoc.form_args({"toc": "off"}) and "--cover" in kordoc.form_args({"cover": "on"})
    print("2) kordoc 옵션 변환 OK")

    # 3) 저장·삭제 (화면 API). 저장하면 양식 목록에 나타나고, 다른 설정은 그대로
    r = webapp.act("/api/settings/kordoc-form", {"name": "우리 보고서", "form": {"base": "보고서", "font": "gothic", "pt": "11", "approval": "담당,팀장", "page_numbers": "on"}})
    assert "저장" in r["message"]
    assert "우리 보고서" in kordoc.preset_names(webapp.CFG) and kordoc.preset_names(webapp.CFG)[:8] == kordoc.PRESETS
    st = webapp.state({"p": "정수장A"})
    assert "우리 보고서" in st["forms"] and "우리 보고서" in st["presets"], "문서 작성 화면(미리보기 창)이 쓰는 목록"
    webapp.act("/api/settings/kordoc-form", {"name": "우리 보고서", "form": {"base": "개조식"}})   # 같은 이름은 통째로 교체
    assert kordoc.forms(webapp.CFG)["우리 보고서"]["base"] == "개조식" and kordoc.forms(webapp.CFG)["우리 보고서"]["pt"] == ""
    bad(lambda: webapp.act("/api/settings/kordoc-form", {"name": "개조식", "form": {}}), "기본 양식 이름")
    # 미리보기에 저장 전 옵션을 보낼 때도 같은 검사를 거친다 (잘못된 값은 변환하기 전에 거절)
    bad(lambda: webapp.preview(webapp._proj(None), {"doc": "없는문서", "form": {"pt": "99"}}), "8~20")
    print("3) 저장·교체 OK")

    # 4) 양식 고르기: 내 양식 이름도 문서에 기억되고, 지우면 기본값으로 돌아감
    assert kordoc.preset_for(webapp.CFG, {"preset": "우리 보고서"}) == "우리 보고서"
    webapp.act("/api/settings/kordoc-form", {"name": "우리 보고서", "delete": True})
    assert "우리 보고서" not in kordoc.preset_names(webapp.CFG)
    assert kordoc.preset_for(webapp.CFG, {"preset": "우리 보고서", "kind": "회의록"}) == "회의록", "지운 양식은 종류별 기본값으로"
    bad(lambda: webapp.act("/api/settings/kordoc-form", {"name": "우리 보고서", "delete": True}), "지울 양식")
    print("4) 선택·삭제 후 대체 OK")

    # 5) 변환 호출: 내 양식이면 '기본 틀 이름 + 옵션'으로 kordoc 을 부른다 (실행은 가짜로 받아 확인)
    webapp.act("/api/settings/kordoc-form", {"name": "내 개조식", "form": {"base": "개조식", "font": "gothic", "org": "지아이랩", "approval": "담당,팀장"}})
    seen = {}
    real_run, real_need = kordoc._run, kordoc._need
    def fake_run(args, timeout=180, cwd=None):
        seen["args"] = args
        Path(args[args.index("-o") + 1]).write_bytes(b"x")
        class R: returncode, stdout, stderr = 0, "", ""
        return R
    kordoc._run, kordoc._need = fake_run, lambda base: "node"
    try:
        md = TMP / "a.md"; md.write_text("# 제목\n\n본문", encoding="utf-8")
        kordoc.convert(webapp.CFG, md, TMP / "o.hwpx", "내 개조식")
        a = seen["args"]
        assert a[a.index("--preset") + 1] == "개조식" and "--font" in a and a[a.index("--org") + 1] == "지아이랩" and a.count("--org") == 1 and "--approval" in a, a
        kordoc.convert(webapp.CFG, md, TMP / "o.hwpx", "회의록")
        assert "--font" not in seen["args"] and seen["args"][seen["args"].index("--preset") + 1] == "회의록", "기본 양식은 옵션 없이"
        # 저장하지 않은 옵션(form)으로도 변환된다 (미리보기 창의 '미리보기에 적용')
        kordoc.convert(webapp.CFG, md, TMP / "o.hwpx", "(설정 미리보기)", {"base": "계획서", "pt": 12, "toc": "on"})
        a = seen["args"]
        assert a[a.index("--preset") + 1] == "계획서" and "--toc" in a and "--font" not in a, a
    finally:
        kordoc._run, kordoc._need = real_run, real_need
    print("5) 변환 호출 OK")

    # 6) 실제 Kordoc 으로 변환 (설치돼 있을 때만): 모르는 옵션이 있으면 여기서 실패한다
    live = ROOT / "gailab_automation" / ".." / "tools" / "kordoc" / "node_modules" / "kordoc" / "dist" / "cli.js"
    if live.exists() and kordoc.find_node():
        webapp.CFG["_base"] = str(ROOT)   # 설치된 Kordoc 사용 (이 PC 의 tools/kordoc, 결과물은 임시 폴더에만 씀)
        form = {"base": "보고서", "font": "gothic", "pt": 11, "line_spacing": 160, "org": "지아이랩", "approval": "담당,팀장", "cover": "on", "toc": "on", "page_numbers": "on", "band_color": "#DFE6F7", "band_text_color": "#000000"}
        webapp.CFG.setdefault("kordoc", {}).setdefault("forms", {})["실전"] = form
        md = TMP / "b.md"; md.write_text("# 보고서 제목\n\n## 1. 개요\n\n- 항목 하나\n- 항목 둘\n\n## 2. 일정\n\n| 작업 | 기한 |\n|---|---|\n| 설계 | 10/30 |\n", encoding="utf-8")
        out = kordoc.convert(webapp.CFG, md, TMP / "live.hwpx", "실전")
        assert zipfile.is_zipfile(out) and out.stat().st_size > 2000
        print("6) 실제 Kordoc 변환 OK (", out.stat().st_size, "bytes )")
    else:
        print("6) Kordoc 미설치 — 실제 변환 시험은 건너뜀")


main()
print("ALL OK")
