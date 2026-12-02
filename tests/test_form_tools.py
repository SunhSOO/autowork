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
    assert {'work_form_outline', 'work_read_file'} <= member and 'work_form_write' not in member   # 읽기만 하는 팀원은 만들지 못한다
