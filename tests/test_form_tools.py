"""양식에 맞춰 문서 쓰기 (server/form_writer.py · server/form_tools.py): 양식 문단을 복제해 들여쓰기·내어쓰기·글자 모양을 지킨다."""
import io
import zipfile
from pathlib import Path

from lxml import etree

from test_app import env, client
from test_work_tools import connect, call, ok
from test_agents import pc
from server.form_writer import Form, SYMBOL

ROOT = Path(__file__).resolve().parents[1]
FORM = ROOT / '표준용역체계_양식/한글/_hwpx/03-1_착수보고서.hwpx'
HP = '{http://www.hancom.co.kr/hwpml/2011/paragraph}'


def para(form, text):
    return next(p for p in form.paras if p.text.strip().startswith(text))


def test_markers_are_not_confused_with_ordinary_text():
    got = {t: (SYMBOL.match(t)['sym'] if SYMBOL.match(t) else None) for t in
           ['**굵게** 문장', '* 주석', '(주)지아이랩', '(가) 항목', '예) 보기', '가. 추진', '  - 항목', '-10% 감소', '1. 개요', '3. 2. ~ 4. 17.', 'ㅇ 항목']}
    assert got == {'**굵게** 문장': None, '* 주석': '*', '(주)지아이랩': None, '(가) 항목': '(가)', '예) 보기': None, '가. 추진': '가.',
                   '  - 항목': '-', '-10% 감소': None, '1. 개요': '1.', '3. 2. ~ 4. 17.': None, 'ㅇ 항목': 'ㅇ'}


def test_new_lines_copy_the_form_paragraph_of_the_same_marker():
    form = Form(FORM.read_bytes())
    proto = para(form, '▪')
    report = form.write([
        {'from': para(form, '▪').id, 'to': para(form, '▪\t범위 (제외)').id,
         'lines': ['▪ 목적: 사내 문서 검색 챗봇 구축', '  ▪ 범위 (포함): 검색·요약', '• 비슷한 부호는 양식 부호로', '- 양식에 없는 부호', '2. 번호는 쓴 대로']},
    ])
    assert report[0]['lines'] == 5 and report[0]['unknown_symbols'] == ['-']
    out = Form(form.save())
    new = [p for p in out.paras if p.text.startswith('▪') and '검색' in p.text]
    assert len(new) == 2
    for p in new:
        # 양식 문단과 같은 문단 모양, 부호 뒤 탭(내어쓰기용 자동 탭)도 그대로, 줄나눔 정보는 없음(한글이 다시 계산)
        assert p.el.get('paraPrIDRef') == proto.el.get('paraPrIDRef') and p.el.get('styleIDRef') == proto.el.get('styleIDRef')
        assert p.text.startswith('▪\t') and p.el.find(HP + 'linesegarray') is None
        assert [r.get('charPrIDRef') for r in p.el.findall(HP + 'run')] == [proto.atoms[0][0]]
    assert any(p.text == '▪\t비슷한 부호는 양식 부호로' for p in out.paras)          # • → 양식의 ▪
    assert any(p.text.startswith('- 양식에 없는 부호') for p in out.paras)            # 모르는 부호는 글자로
    two = next(p for p in out.paras if '번호는 쓴 대로' in p.text)
    assert two.text.startswith('2. ') and two.el.get('paraPrIDRef') == para(Form(FORM.read_bytes()), '1. 사업 개요').el.get('paraPrIDRef')
    # 빈 칸에 쓴 글은 그 칸의 문단·글자 모양 그대로(다른 칸의 모양을 빌리지 않는다)
    blank = Form(FORM.read_bytes()); cell = para(blank, '사업명 / 코드'); value = blank.paras[blank.paras.index(cell) + 1]
    blank.write([{'from': value.id, 'lines': ['가람공사 / GRM26-01']}])
    got = para(Form(blank.save()), '가람공사')
    assert got.el.get('paraPrIDRef') == value.el.get('paraPrIDRef') and got.atoms[0][0] == value._first_cp()
    # 바꾸지 않은 문단은 줄나눔 정보까지 그대로
    before = etree.tostring(para(Form(FORM.read_bytes()), '2. 수행 체계').el)
    assert etree.tostring(para(out, '2. 수행 체계').el) == before


def test_ranges_must_stay_in_one_place_and_skip_objects():
    form = Form(FORM.read_bytes())
    table = next(p for p in form.paras if 'tbl' in p.objects and not p.cell and p.id != 'p1')
    for bad, msg in [([{'from': table.id, 'lines': ['x']}], '개체'), ([{'from': 'p21', 'to': 'p23', 'lines': ['x']}], '같은 칸'),
                     ([{'from': 'p999', 'lines': []}], '없는 문단'), ([{'from': 'p24', 'lines': ['a']}, {'from': 'p24', 'lines': ['b']}], '겹쳐')]:
        try:
            Form(FORM.read_bytes()).write(bad); raise AssertionError(bad)
        except ValueError as e:
            assert msg in str(e), e


def test_chat_writes_a_form_into_the_project(env):
    app, a, e, *_ = env
    b = connect(app, e)
    ok(b, 'create_project', name='양식 시험')
    outline = ok(b, 'form_outline', project='양식 시험', standard='03-1')
    assert '「▪」' in outline['outline'] and 'p24 ▪' in outline['outline'] and '부호' in outline['how_to_write']
    assert {'계약 기간 / 금액', '보고일 / 작성자 (PM)'} <= set(outline['fields'])   # kordoc fill이 찾은 「라벨 │ 값」 칸
    cell = next(l for l in outline['outline'].splitlines() if '사업명 / 코드' in l).split('│')[2].split()[0]
    made = ok(b, 'form_write', project='양식 시험', standard='03-1', name='착수보고서_가람',
              edits=[{'from': 'p24', 'to': 'p26', 'lines': ['▪ 목적: **사내 문서 검색** 챗봇 구축', '▪ 범위 (포함): 검색·요약']},
                     {'from': cell, 'lines': ['가람공사 문서 검색 / GRM26-01']}],
              fields={'보고일 / 작성자 (PM)': '2026-12-02 / 김지아'})
    assert made['file'] == '02_작업본/착수보고서_가람.hwpx' and made['download'] and made['filled_fields'] == ['보고일 / 작성자 (PM)']
    saved = app.state.automation.root / 'files/양식 시험/02_작업본/착수보고서_가람.hwpx'
    text = '\n'.join(p.text for p in Form(saved.read_bytes()).paras)
    assert '사내 문서 검색 챗봇' in text and 'GRM26-01' in text and '김지아' in text
    # 다시 쓰면 이전 것은 보관
    again = ok(b, 'form_write', project='양식 시험', standard='03-1', name='착수보고서_가람', edits=[{'from': 'p24', 'lines': ['▪ 목적: 고침']}])
    assert '보관' in again['message']
    # 만든 파일을 다시 양식으로 쓰고, kordoc으로 읽는다
    assert '▪\t목적: 고침'.replace('\t', ' ') in ok(b, 'form_outline', project='양식 시험', file='02_작업본/착수보고서_가람.hwpx')['outline'].replace('\t', ' ')
    read = ok(b, 'read_file', project='양식 시험', file='02_작업본/착수보고서_가람.hwpx')
    assert '고침' in read['text'] and read['chars'] > 0
    # .hwp 양식·없는 파일·둘 다 지정은 알기 쉽게 거절
    hwp = app.state.automation.root / 'files/양식 시험/01_수신원본/옛양식.hwp'
    hwp.parent.mkdir(parents=True, exist_ok=True); hwp.write_bytes(b'HWP Document File')
    assert 'HWPX' in call(b, 'form_outline', project='양식 시험', file='01_수신원본/옛양식.hwp').json()['detail']
    assert call(b, 'form_outline', project='양식 시험', file='01_수신원본/없음.hwpx').status_code == 404
    assert call(b, 'form_outline', project='양식 시험', file='x.hwpx', standard='03-1').status_code == 422
    assert call(b, 'form_write', project='양식 시험', standard='03-1', name='x', edits=[{'from': 'p999', 'lines': []}]).status_code == 422


def test_screen_chat_and_agents_get_the_form_tools(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '양식 범위'})
    reader = e.post('/api/agents/teams', json={'preset': '문서'}).json()['teams'][0]['agents'][1]
    w = pc(app, e); w.post('/api/automation/worker/poll', json={'ready': True})
    e.post('/api/automation/jobs', json={'project': '양식 범위', 'message': '이 양식에 맞춰 써 줘'})
    job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    names = {t['name'] for t in w.post('/api/automation/worker/tools', json={'id': job['id']}).json()['tools']}
    assert {'work_form_outline', 'work_form_write', 'work_read_file'} <= names and 'work_form_outline' in job['system_prompt']
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': 'x'}})
    e.post('/api/agents/tasks', json={'agent_id': reader['id'], 'project': '양식 범위', 'request': '양식 검토'})
    task = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    member = {t['name'] for t in w.post('/api/automation/worker/tools', json={'id': task['id']}).json()['tools']}
    # 2026-12-08: 팀원도 02_작업본에 새 파일은 만든다(문서기획 담당이 양식을 못 채운 일). 기록·결정은 여전히 못 바꾼다.
    assert {'work_form_outline', 'work_read_file', 'work_form_write'} <= member and 'work_add_record' not in member


def test_company_documents_use_the_blank_standard_form_not_an_attached_contract(env):
    """「과업지시서 우리 양식으로 써 줘」: 첨부된 다른 계약의 완성본에 덮어쓰지 않고 표준용역체계 빈 양식(02-1)에 쓴다."""
    from server import instructions
    rule = next(r for r in instructions.RULES if r.startswith('회사 양식'))
    assert 'work_list_forms' in rule and 'standard' in rule and '참고용' in rule
    assert rule in instructions.connect_guide() and rule in instructions.screen('2026-12-04', '김지아', '양식 시험')
    assert 'work_weekly_standard_hwpx' not in '\n'.join(instructions.RULES)   # 화면 대화창에는 없는 도구는 연결 대화에만
    app, a, e, *_ = env
    b = connect(app, e)
    ok(b, 'create_project', name='발주 양식')
    found = ok(b, 'list_forms', query='과업지시서', role='발주')
    assert [f['code'] for f in found['forms']] == ['02-1']
    outline = ok(b, 'form_outline', project='발주 양식', standard='02-1')
    assert outline['form'].startswith('02-1') and outline['paragraphs'] > 0


def test_client_forms_for_a_contractor_project(env):
    """수주 프로젝트: 발주처가 준 양식을 「발주처 양식」 칸에 올리고, 대화가 표준양식보다 먼저 그 양식에 쓴다."""
    import base64
    app, a, e, *_ = env
    b = connect(app, e)
    ok(b, 'create_project', name='수주 양식')
    assert e.post('/automation/api/project/role', json={'name': '수주 양식', 'role': '수주', 'by': '시험'}).status_code == 200
    # 아직 없으면 없다고 알려 등록을 권한다
    none = ok(b, 'list_forms', project='수주 양식', query='착수보고서')
    assert none['client_forms'] == [] and '발주처 양식이 아직 없어요' in none['client_note']
    # 화면에서 올리기: hwpx는 바로, hwp는 바꿔야 쓸 수 있다고 알림. 자료(결정 후보)로는 읽지 않는다
    up = e.post('/automation/api/client-form/add', json={'p': '수주 양식', 'files': [
        {'filename': '발주처_착수보고서_양식.hwpx', 'data': base64.b64encode(FORM.read_bytes()).decode()},
        {'filename': '발주처_검수_양식.hwp', 'data': base64.b64encode(b'HWP Document File').decode()},
        {'filename': '../나쁜.exe', 'data': base64.b64encode(b'x').decode()}]}).json()
    assert [x['name'] for x in up['added']] == ['발주처_착수보고서_양식.hwpx', '발주처_검수_양식.hwp'] and len(up['failed']) == 1
    assert 'hwpx로 바꿔야' in up['message']
    state = e.get('/automation/api/state', params={'p': '수주 양식'}).json()
    shown = {x['name']: x['usable'] for x in state['client_forms']}
    assert shown == {'발주처_착수보고서_양식.hwpx': True, '발주처_검수_양식.hwp': False}
    assert not any(f['folder'].startswith('00_발주처양식') for f in state['files'])   # 일반 파일 목록에는 겹쳐 보이지 않는다
    assert state['pending'] == []
    # 대화: 발주처 양식이 먼저, 그 file로 바로 쓴다
    got = ok(b, 'list_forms', project='수주 양식', query='착수보고서')
    first = next(x for x in got['client_forms'] if x['usable'])
    assert first['file'] == '00_발주처양식/발주처_착수보고서_양식.hwpx' and '먼저' in got['client_note'] and got['forms']
    made = ok(b, 'form_write', project='수주 양식', file=first['file'], name='착수보고서_발주처양식',
              edits=[{'from': 'p24', 'to': 'p26', 'lines': ['▪ 목적: 발주처 양식 시험']}])
    assert '그대로 따랐어요' in made['shape_check']
    # 대화에 첨부한 파일을 발주처 양식으로 등록
    att = app.state.automation.root / 'files/수주 양식/01_수신원본/2026-12-04_보고서_양식.hwpx'
    att.parent.mkdir(parents=True, exist_ok=True); att.write_bytes(FORM.read_bytes())
    reg = ok(b, 'client_form_add', project='수주 양식', file='01_수신원본/2026-12-04_보고서_양식.hwpx')
    assert reg['name'] == '보고서_양식.hwpx' and reg['usable']
    # 빼면 지우지 않고 옮겨 둔다
    gone = e.post('/automation/api/client-form/remove', json={'p': '수주 양식', 'name': '발주처_검수_양식.hwp'}).json()
    assert gone['kept'].startswith('00_발주처양식/_뺀양식/')
    assert '발주처_검수_양식.hwp' not in {x['name'] for x in e.get('/automation/api/state', params={'p': '수주 양식'}).json()['client_forms']}
    # 규칙: 수주 프로젝트는 발주처 양식부터
    from server import instructions
    assert 'client_forms' in next(r for r in instructions.RULES if r.startswith('회사 양식'))


def test_file_preview_shows_attachments_and_forms_in_place(env):
    """메일 첨부·프로젝트 파일·발주처 양식 미리보기: 형식마다 창 안에서 보이게, 스크립트는 막고, 프로젝트 밖은 거절."""
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '미리보기'})
    base = app.state.automation.root / 'files/미리보기/01_수신원본'
    base.mkdir(parents=True, exist_ok=True)
    (base / '양식.hwpx').write_bytes(FORM.read_bytes())
    (base / '견적.pdf').write_bytes(b'%PDF-1.4\n%\xe2\xe3\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF')
    (base / '메모.md').write_text('# 제목\n\n| 항목 | 값 |\n|---|---|\n| 금액 | <b>100</b> |\n\n- 하나\n<script>alert(1)</script>', encoding='utf-8')
    (base / '메일.eml').write_bytes('From: a@b.c\nTo: d@e.f\nSubject: =?utf-8?b?7Jk7Zeo?=\nContent-Type: text/plain; charset=utf-8\n\n본문입니다'.encode())
    (base / '이상한.bin').write_bytes(b'\x00\x01')
    get = lambda rel: e.get('/automation/file-preview', params={'p': '미리보기', 'rel': '01_수신원본/' + rel})
    r = get('견적.pdf'); assert r.status_code == 200 and r.headers['content-type'] == 'application/pdf' and r.headers['content-disposition'].startswith('inline')
    r = get('양식.hwpx'); assert r.status_code == 200 and 'sandbox' in r.headers['content-security-policy'] and '착수' in r.text
    r = get('메모.md'); assert '<table>' in r.text and '&lt;b&gt;100' in r.text and '<script>' not in r.text and 'sandbox' in r.headers['content-security-policy']
    r = get('메일.eml'); assert '보낸 사람' in r.text and '본문입니다' in r.text
    assert '지원하지 않아요' in get('이상한.bin').text
    assert get('없음.pdf').status_code == 404
    assert e.get('/automation/file-preview', params={'p': '미리보기', 'rel': '../../config/config.yaml'}).status_code == 400
    page = e.get('/automation/').text
    assert 'function previewFile' in page and 'attprev' in page
