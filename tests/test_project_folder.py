"""자료 폴더: 프로젝트 파일 폴더에 어떤 파일이 있는지 네 폴더별로 보여 준다(화면 「자료 폴더」·대화 도구 work_list_folder)."""
from pathlib import Path

from test_app import env, client
from test_work_tools import connect, ok


def test_folder_lists_files_by_storage_folder(env):
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '폴더 시험'})
    w = app.state.automation.activate()
    root = Path(w.core.load_config(app.state.automation.root / 'config/config.yaml')['files_dir']) / '폴더 시험'
    for rel in ('00_발주처양식/착수보고서_양식.hwpx', '01_수신원본/2026-12-04_견적서.pdf', '01_수신원본/메일/2026-12-04_첨부.xlsx',
                '02_작업본/초안.hwpx', '03_제출본/최종.hwpx', '정리안됨.txt', '.미리보기/x.html', '00_발주처양식/_뺀양식/옛양식.hwpx',
                '02_작업본/~$임시.docx', 'codemap/a.json'):
        (root / rel).parent.mkdir(parents=True, exist_ok=True); (root / rel).write_bytes(b'x' * 10)
    r = e.get('/automation/api/folder', params={'p': '폴더 시험'})
    assert r.status_code == 200, r.text
    d = r.json()
    got = {x['name']: sorted(f['rel'] for f in x['files']) for x in d['folders']}
    assert got == {'00_발주처양식': ['00_발주처양식/착수보고서_양식.hwpx'], '01_수신원본': ['01_수신원본/2026-12-04_견적서.pdf', '01_수신원본/메일/2026-12-04_첨부.xlsx'],
                   '02_작업본': ['02_작업본/초안.hwpx'], '03_제출본': ['03_제출본/최종.hwpx']}
    assert [x['rel'] for x in d['other']] == ['정리안됨.txt'] and d['total'] == 6 and d['size'] == 60
    sub = next(x for x in d['folders'][1]['files'] if x['name'] == '2026-12-04_첨부.xlsx')
    assert sub['sub'] == '메일' and sub['ext'] == 'XLSX'
    assert e.get('/automation/api/folder', params={'p': '없는 프로젝트'}).status_code == 404
    page = a.get('/automation/').text
    assert 'data-tab="folder"' in page and "'/automation/api/folder?'" in page and 'cxTaskProj' in page
    # 대화로도: 「폴더 시험 프로젝트 폴더에 뭐 있어?」
    b = connect(app, e)
    t = ok(b, 'list_folder', project='폴더 시험', folder='01_수신원본')
    assert [x['folder'] for x in t['folders']] == ['01_수신원본'] and len(t['folders'][0]['files']) == 2 and t['folders'][0]['files'][0]['download']
    t = ok(b, 'list_folder', project='폴더 시험')
    assert len(t['folders']) == 4 and t['outside_rules'][0]['file'] == '정리안됨.txt'


def test_excel_preview_is_a_real_table_not_markup(env):
    """엑셀 미리보기: 표 코드(<tr><td>…)가 글자로 보이지 않고 시트별 표로. 셀 글자는 escape."""
    import openpyxl
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '엑셀 시험'})
    w = app.state.automation.activate()
    root = Path(w.core.load_config(app.state.automation.root / 'config/config.yaml')['files_dir']) / '엑셀 시험' / '01_수신원본'
    root.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'WBS'
    ws.append(['WBS (정수장 AI 지능화 운영시스템)']); ws.merge_cells('A1:E1'); ws.append(['날짜', '버전', '작성자', '승인자', '<b>내용</b>'])
    wb.save(root / 'wbs.xlsx')
    r = e.get('/automation/file-preview', params={'p': '엑셀 시험', 'rel': '01_수신원본/wbs.xlsx'})
    assert r.status_code == 200 and 'sandbox' in r.headers['content-security-policy']
    assert 'colspan="5"' in r.text and '&lt;b&gt;내용&lt;/b&gt;' in r.text and '&lt;tr&gt;' not in r.text


def test_chat_can_attach_a_picture_and_company_ai_reads_it(env, monkeypatch):
    """대화창에 사진(화면 캡처)을 붙이면 01_수신원본에 저장되고, work_read_file 이 회사 AI로 그림을 읽어 글로 준다."""
    import base64
    from server import local_ai
    app, a, e, f, *_ = env
    a.post('/automation/api/project/create', json={'name': '사진 시험'})
    png = base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'0' * 50).decode()
    r = e.post('/api/chat-attach', json={'project': '사진 시험', 'files': [{'name': 'image.png', 'data': png}]})
    assert r.status_code == 200, r.text
    rel = r.json()['files'][0]['file']
    assert rel.startswith('01_수신원본/') and rel.endswith('_image.png')
    seen = {}
    monkeypatch.setattr(local_ai, 'see_image', lambda path, q='': (seen.update(path=str(path), q=q), ('화면 캡처: 로그인 오류 「비밀번호가 틀렸어요」', 'qwen-test'))[1])
    t = ok(connect(app, e), 'read_file', project='사진 시험', file=rel, question='무슨 오류야?')
    assert t['kind'] == 'image' and '로그인 오류' in t['text'] and seen['q'] == '무슨 오류야?' and seen['path'].endswith('_image.png')
    page = a.get('/automation/').text
    assert 'cxImgs' in page and 'image/*' in page
