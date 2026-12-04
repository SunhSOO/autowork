"""현황 화면 정리 시험 — 변경 기록은 최근 10건만, 문서 표 없음, 시연 버튼은 연결 설정으로 이동 (임시 폴더에서만 동작).

    python tests/test_home_trim.py
"""
import datetime as dt
import os
import re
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

from gailab_automation.features import dashboard, wbs_xlsx as wx
from gailab_automation.server import webapp  # noqa: E402
from gailab_automation.domain.vault import Project  # noqa: E402
from sample_helper import load_sample  # noqa: E402


def core_put(p, topic, title, day):
    p.put("decisions", topic, {"type": "decision", "topic": topic, "title": title, "kind": "deadline", "value": day.isoformat(), "status": "confirmed",
                               "confirmed_at": day.isoformat(), "confirmed_by": "시험", "reason": "시험", "sources": [], "previous": None}, "# x\n\n## 변경 이력\n- 시험\n")


def main():
    webapp._reload()
    webapp.CFG["llm"] = {"provider": "none"}
    load_sample(webapp)
    p = webapp._proj("정수장A")
    today = dt.date(2026, 10, 17)  # 샘플의 마감 순서를 검증하는 고정 기준일

    def log_items(html):
        main_part = html.split("<details class=\"more\"")[0]
        return len(re.findall(r'<li class="lg-', main_part.split('<h2>변경 기록</h2>')[1]))

    # 1) 문서 표는 없다
    html = dashboard.build(p, today)
    assert "<h2>문서</h2>" not in html and "<th>문서</th>" not in html
    print("1) 문서 표 제거 OK")

    # 2) 기록이 많으면 10건만 보이고 나머지는 '더 보기'
    for i in range(15):
        p.log(f"시험 기록 {i}", today)
    html = dashboard.build(p, today)
    shown = log_items(html)
    total = len(re.findall(r'<li class="lg-', html))
    assert total > dashboard.LOG_SHOWN and shown == dashboard.LOG_SHOWN, (total, shown)
    assert f"이전 기록 {total - dashboard.LOG_SHOWN}건 더 보기" in html
    print(f"2) 변경 기록 {total}건 중 {shown}건만 표시 OK")

    # 3) 기록이 적으면 '더 보기'가 없다
    old = dashboard.LOG_SHOWN
    dashboard.LOG_SHOWN = 10_000
    try:
        assert "더 보기" not in dashboard.build(p, today)
    finally:
        dashboard.LOG_SHOWN = old
    print("3) 기록이 적으면 더 보기 없음 OK")

    # 4) 화면: 상단 시연 버튼·'WBS 볼트' 문구·시연 데이터 카드는 없다
    ui = (ROOT / "gailab_automation" / "server" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="demoBtn"' not in ui and "WBS 볼트" not in ui
    assert "loadDemo" not in ui and "/api/demo" not in ui and "시연 데이터" not in ui, "시연 데이터 기능은 없앴다"
    print("4) 시연 버튼·카드 제거 OK")

    # 5) 현재 기준(결정 카드): 최근 확정이 위, 앞의 6건만 바로 보이고 나머지는 '이전 결정 더 보기'
    for i in range(9):
        core_put(p, f"주제{i}", f"결정 {i}", dt.date(2026, 9, 1) + dt.timedelta(days=i))
    html = dashboard.build(p, today)
    box = html.split("<h2>현재 기준")[1].split("<h2>확인 필요")[0]
    shown_part, more_part = box.split('<details class="more">')
    titles = re.findall(r'<div class="c-t">([^<]+)</div>', shown_part)
    assert len(titles) == dashboard.CARDS_SHOWN == 3 and titles == ["결정 8", "결정 7", "결정 6"], titles   # 샘플 결정(9/1 이전·이후)보다 새 것이 위
    n_all = len(re.findall(r'<div class="c-t">', box))
    assert f"이전 결정 {n_all - 3}건 더 보기" in more_part and "결정 0" in more_part
    print(f"5) 현재 기준: 최근순, {n_all}건 중 3건만 표시 OK")

    # 6) 확인 필요: 마감이 급한 순(기한 초과 → 날짜 없는 검토 대기 → 가까운 마감), 4건만, 나머지는 건수
    for tid, due in (("T-91", today - dt.timedelta(days=9)), ("T-92", today - dt.timedelta(days=2)), ("T-93", today + dt.timedelta(days=1)), ("T-94", today + dt.timedelta(days=5)),
                     ("T-95", today + dt.timedelta(days=10)), ("T-96", today + dt.timedelta(days=13)), ("T-97", today + dt.timedelta(days=12))):
        p.put("tasks", tid, {"type": "task", "id": tid, "name": f"작업{tid}", "status": "todo", "due": due.isoformat(), "start": due.isoformat()}, "x\n")
    html = dashboard.build(p, today)
    todo = html.split('<ul class="todo">')[1].split("</ul>")[0]
    items = re.findall(r'<li class="t-(\w+)"><span class="badge">([^<]+)</span>([^<]*)</li>', todo)
    assert len(items) == dashboard.TODO_SHOWN == 4, items
    due_order = [re.search(r"T-\d+", x[2]).group(0) for x in items if "T-" in x[2]]
    assert due_order == sorted(due_order, key=lambda t: {"T-91": 0, "T-92": 1, "T-93": 2, "T-94": 3, "T-95": 4, "T-97": 5, "T-96": 6}[t]), due_order   # 오래 지난 것 → 가까운 것
    assert items[0][1] == "기한 초과" and "T-91" in items[0][2], items[0]
    kinds = [x[0] for x in items]
    assert "late" in kinds and all(k != "late" for k in kinds[kinds.index("late"):][kinds.count("late"):]), kinds   # 기한 초과가 맨 앞에 몰려 있음
    assert re.search(r"외 \d+건", todo), "넘치는 항목은 건수로만"
    print("6) 확인 필요: 마감 임박순·4건 OK")

    # 7) 일정 막대: WBS 트리의 모든 작업 — 상위(WBS-1)·중간(1.1)·하위(1.1.1)·날짜 없는 작업까지, 들여쓰기와 상위 막대
    q = Project(TMP / "vault7", "트리")
    q.init()

    def put(tid, **kw):
        q.put("tasks", tid, {"type": "task", "id": tid, "name": f"이름{tid}", "status": "todo", **kw}, "x\n")

    put("WBS-1")   # 상위: 날짜 없음 → 하위 범위로 그림
    put("WBS-1.1")
    put("WBS-1.1.1", start="2026-10-01", due="2026-10-05", status="done")
    put("WBS-1.1.2", start="2026-10-06", due="2026-10-20")
    put("WBS-1.2", start="2026-10-21", due="2026-10-30")
    put("WBS-2")   # 날짜 전혀 없음
    g = dashboard.gantt(wx.build_tree(q.tasks(), []), {}, dt.date(2026, 10, 25))   # 기준일 10/25: 1.1.2(10/20 마감, 미완료)는 기한 초과
    rows = re.findall(r'<div class="g-row"><div class="g-lbl[^"]*" style="padding-left:(\d+)px"[^>]*><span class="tid">([^<]+)</span>', g)
    assert [(int(a), b) for a, b in rows] == [(0, "1."), (14, "1.1"), (28, "1.1.1"), (28, "1.1.2"), (14, "1.2"), (0, "2.")], rows
    assert g.count('class="g-sep"') == 1 and g.index('class="g-sep"') < g.index("2.</span>") and g.index('class="g-sep"') > g.index("1.2"), "1. 묶음과 2. 묶음 사이에만 구분선"
    assert g.count("bar-sum") == 2 and "일정 없음" in g, "상위(1., 1.1)는 하위 범위 막대, 날짜 없는 작업은 '일정 없음'"
    assert g.count('<b class="bar bar-') == 5, "날짜가 있거나 하위에서 구할 수 있는 5줄에 막대"
    assert "bar-done" in g and "late" in g and "10/1 ~ 10/30" in g, "맨 위 작업의 범위는 하위의 가장 이른 시작 ~ 가장 늦은 기한"
    by_level = {1: [], 2: [], 3: []}   # 막대 title 의 번호로 레벨을 알아내 (두께, 위 간격)을 모은다
    for m in re.finditer(r'<b class="bar [^"]*" style="[^"]*height:(\d+)px;top:(\d+)px" title="(\d+(?:\.\d+)*)\.?[ ]', g):
        by_level[min(3, m.group(3).count(".") + 1)].append((int(m.group(1)), int(m.group(2))))
    assert by_level[1][0][0] > by_level[2][0][0] > by_level[3][0][0], by_level   # 상위 WBS 막대 > 중간 > 하위
    assert all(2 * top + hh == 36 for lv in by_level.values() for hh, top in lv), "세로 가운데 정렬"
    print("7) 일정: 모든 WBS 줄·상위일수록 두꺼운 막대 OK")

    # 8) 현황 배치: 오른쪽에 확인 필요 → 변경 기록을 쌓고(왼쪽 현재 기준과 높이를 맞추는 stack), 확인 필요는 촘촘하게
    html = dashboard.build(p, today)
    grid = html.split('<div class="grid2">')[1]
    cur, right = grid.split('<div class="stack">')
    assert "<h2>현재 기준" in cur and "<h2>확인 필요" not in cur, "왼쪽 = 현재 기준"
    assert right.index("<h2>확인 필요") < right.index("<h2>변경 기록") and 'class="box grow"><h2>변경 기록' in right, "오른쪽 = 확인 필요 아래에 변경 기록 (남는 높이를 채움)"
    assert "align-items:stretch" in html and "ul.todo li{padding:5px 0" in html
    assert html.count("<h2>변경 기록</h2>") == 1 and html.index("<h2>변경 기록") < html.index("</body>")
    print("8) 현황: 확인 필요 아래 변경 기록 OK")

    # 9) 화면 문구·개발 구조: 자료 넣기 안내에서 과업지시서를 뺐고, 다이어그램 iframe 은 내용 높이에 자동으로 맞춘다
    assert "회의록·통화·카톡 기록(.txt/.md)을 끌어다 놓으세요." in ui and "과업지시서(Word·PDF·엑셀)" not in ui
    assert "function cmFit(" in ui and ui.count('onload="cmFit(this)"') == 2 and "height:1150px" not in ui, "다이어그램 두 곳(구조도·병합 전후 비교)이 자동 맞춤"
    body = ui[ui.index("function cmFit("):ui.index("function fitFrame(")]
    assert "ResizeObserver" not in body and "setTimeout(fit" in body and "> 12" in body and "addEventListener('resize'" in body, "계속 감시하지 않고(흔들림 방지) 몇 번만·창 크기 변경 때만, 작은 차이는 무시"
    print("9) 안내 문구·다이어그램 자동 맞춤 OK")

    # 10) 검토·확정 화면의 '현재 기준'도 확정이 쌓여 길어지지 않게: 최근 확정 3건(확정일 내림차순)만 보이고 나머지는 '이전 결정 N건 더 보기'로 접는다
    rv = ui[ui.index("review(){"):ui.index("// 일정과 업무")]
    assert "decs.slice(0,3)" in rv and "decs.slice(3)" in rv and "이전 결정 ${decs.length-3}건 더 보기" in rv
    assert "localeCompare" in rv and "confirmed_at" in rv, "확정일이 최근인 순서"
    print("10) 검토·확정 현재 기준 3건 OK")



main()
print("ALL OK")

