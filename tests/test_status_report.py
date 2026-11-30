import io
import sqlite3

from openpyxl import load_workbook
from server.reporting import reporting_data
from server.status_report import status_model, compact_name, alert
from test_app import env, save, submit, WEEK


def body(done=(), progress=(), plans=(), issues=()):
    """(제목, 날짜들) 묶음으로 보고 내용을 만든다."""
    groups = dict(done=done, progress=progress, next=plans, other=(), issues=issues)
    return [{'key': k, 'none': not groups[k], 'items': [{'title': t, 'details': ['내용'], 'dates': list(d)} for t, d in groups[k]]} for k in groups]


def model(tmp_path, week=WEEK):
    c = sqlite3.connect(tmp_path / 'test.sqlite3'); c.row_factory = sqlite3.Row
    return status_model(reporting_data(c, {'role': 'admin', 'id': 1}, week))


def test_status_counts_days_and_schedule_follow_submitted_reports(env, tmp_path):
    app, a, e, f, p, ids = env
    q = a.post('/api/projects', json={'name': '[기타]', 'members': [ids['alice'], ids['bob']]}).json()
    r = save(e, p, body(done=[('화면 수정', ['2026-10-12', '2026-10-13']), ('날짜 없는 업무', [])],
                        progress=[('연동 진행', ['2026-10-13', '2026-10-14'])],
                        plans=[('차주 미팅', ['2026-10-19']), ('차주 배포', ['2026-10-20', '2026-10-21'])],
                        issues=[('API 미제공', [])])).json()
    assert submit(e, p, r['version']).status_code == 200
    assert save(f, p, body(done=[('작성 중 업무', ['2026-10-12'])])).status_code == 200        # bob: 작성 중
    m = model(tmp_path)
    # 대상 4건(2명×2프로젝트) 중 1건 제출, 전 프로젝트 제출자는 없음.
    assert [k[0] for k in m['kpis']] == ['1 / 4', '0 / 2명', '2 완료 · 1 진행', '2 계획 · 1 이슈']
    assert '미제출 3건 = 작성 중 1건 + 미작성 2건' in m['people_note'] and '일부 제출·작성 중 2명' in m['people_note']
    alice, bob = m['people']                                   # 제출한 사람이 먼저
    assert (alice['name'], alice['submitted'], alice['total'], alice['counts']) == ('alice', 1, 2, [2, 1, 2, 0, 1])
    assert (alice['this'], alice['next']) == ('10/12–14', '10/19–21')
    assert alice['summary'] == [('화면 수정', ' 외 2건'), ('이슈 API 미제공', '')]
    assert '공통 업무' in alice['projects']
    assert (bob['counts'], bob['drafting'], bob['this'], bob['summary']) == (None, 1, None, [])   # 작성 중인 내용은 집계하지 않는다
    submitted, common = m['projects']                          # 제출이 있는 프로젝트가 먼저
    assert (submitted['submitted'], submitted['total'], submitted['counts']) == (1, 2, [2, 1, 2, 0, 1])
    assert submitted['note'] == ['API 미제공', '차주 차주 미팅']
    assert (common['name'], common['counts'], common['note']) == ('공통 업무', None, [])
    assert [g['name'] for g in m['schedule']] == [submitted['name']]        # 제출이 없는 프로젝트는 일정에 없다
    first, second = m['schedule'][0]['rows']
    # 진행 업무가 걸친 날은 '진행', 날짜 없는 업무는 건수에서 빠진다.
    assert first['cells'] == ['done', 'progress', 'progress', None, None, None, None, 'next', 'next', 'next', None, None, None, None]
    assert (first['this'], first['next']) == ((3, 2), (3, 2))
    assert second['submitted'] is False and second['cells'] == [None] * 14
    assert alert(m['schedule']).endswith('API 미제공')


def test_status_pdf_and_excel_share_content_and_stay_admin_only(env, tmp_path):
    app, a, e, f, p, ids = env
    r = save(e, p, body(done=[('=SUM(1,2)', ['2026-10-12'])], issues=[('확인 필요한 이슈', [])])).json(); submit(e, p, r['version'])
    url = f'/api/reporting/export?week={WEEK}&format='
    pdf = a.get(url + 'pdf')
    assert pdf.status_code == 200 and pdf.headers['content-type'] == 'application/pdf' and pdf.content.startswith(b'%PDF')
    assert '.pdf' in pdf.headers['content-disposition']
    assert pdf.content.count(b'/Type /Page\n') + pdf.content.count(b'/Type /Page ') >= 3 or pdf.content.count(b'/Page') >= 3
    assert e.get(url + 'pdf').status_code == 403           # 직원은 본인 개별 보고만
    assert a.get(url + 'hwp').status_code == 422
    wb = load_workbook(io.BytesIO(a.get(url + 'integrated').content))
    assert wb.sheetnames[:3] == ['통합 현황', '프로젝트별 현황', '참여 일정']
    text = lambda name: ' '.join(str(c.value or '') for row in wb[name] for c in row)
    m = model(tmp_path)
    for value, label, _ in m['kpis']: assert value in text('통합 현황') and label in text('통합 현황')
    assert '=SUM(1,2)' in text('통합 현황') and '확인 필요한 이슈' in text('프로젝트별 현황')
    assert '1일 / 1건' in text('참여 일정') and '●' in text('참여 일정') and '미확인' in text('참여 일정')
    assert not any(c.data_type == 'f' for sh in wb for row in sh for c in row)
    assert '통합 현황' not in load_workbook(io.BytesIO(e.get(url + 'individual').content)).sheetnames


def test_empty_week_and_many_rows_render_without_error(env, tmp_path):
    app, a, e, f, p, ids = env
    assert a.get('/api/reporting/export?week=2026-01-05&format=pdf').content.startswith(b'%PDF')
    from server.status_pdf import status_pdf
    m = model(tmp_path)
    row = {'name': '직원', 'submitted': True, 'cells': ['done'] * 14, 'this': (7, 9), 'next': (7, 9)}
    m['schedule'] = [{'name': f'아주 긴 이름의 프로젝트 개발 용역 {i}', 'rows': [row] * n, 'issues': ['이슈 ' * 40]} for i, n in enumerate([1, 30, 5, 13])]
    m['people'] = m['people'] * 20; m['projects'] = m['projects'] * 20
    assert status_pdf(m).startswith(b'%PDF')


def test_compact_project_names():
    assert compact_name('[기타]') == '공통 업무'
    assert compact_name('지능형 수도관제 시스템 개발 용역(EPS-EnE)') == '수도관제'
    assert compact_name('프로젝트형  청년 일경험 사업') == '청년 일경험'
    assert compact_name('H100') == 'H100' and compact_name('용역') == '용역'
