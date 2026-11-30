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
    for text in ["fr.src='/?embed=1#/'", 'nav-forms', "WKNAME['nav-forms']='표준양식'", 'weeknoteView', "get('wk')"]:
        assert text in page, text
    assert "location.href='/#/'" not in page
