"""업무자동화가 첫 화면이고 주간보고는 그 안의 하위 메뉴로 열린다."""
from pathlib import Path
from test_app import env, client

ROOT = Path(__file__).resolve().parent.parent


def test_weekly_can_be_framed_by_same_site_only(env):
    app, a, *_ = env
    csp = client(app).get('/').headers['content-security-policy']
    assert "frame-ancestors 'self'" in csp and "frame-ancestors 'none'" not in csp


def test_weekly_opens_inside_automation_menu(env):
    app, a, *_ = env
    js = (ROOT / 'static/app.js').read_text(encoding='utf-8')
    assert "location.replace('/automation/'" in js and "QS.has('embed')" in js and "QS.has('classic')" in js
    assert 'weeknoteView' in js and '.embedded .sidebar' in (ROOT / 'static/style.css').read_text(encoding='utf-8')
    page = a.get('/automation/').text
    # 주간보고는 iframe 없이 이 화면 안(shadow root)에 붙는다
    for text in ['WEEKNOTE_MOUNT', "attachShadow", "import('/static/app.js?v='", 'nav-forms', 'nav-thisweek', "WKNAME['nav-forms']='양식 찾기'", 'weeknoteView', "get('wk')"]:
        assert text in page, text
    assert 'wkFrame' not in page and '/?embed=1' not in page
    assert 'MOUNT.go=' in js and 'MOUNT.nav=' in js and 'ROOT.addEventListener(' in js and 'document.addEventListener(' not in js
    assert "location.href='/#/'" not in page
