"""일봄 웹 대화창 첨부 (server/chat_attach.py)와 첨부 파일을 자료로 넣기(work_record_file)."""
import base64
from test_app import env, client
from test_chat_sessions import worker


def b64(text): return base64.b64encode(text.encode('utf-8')).decode()


def test_attach_saves_original_and_tools_use_it(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '첨부 시험'})
    files = [{'name': '회의록.txt', 'data': b64('11월 30일 회의. 납기를 12월 20일로 바꾸기로 함.')}, {'name': '../나쁜 이름.md', 'data': b64('# 메모')}]
    r = e.post('/api/chat-attach', json={'project': '첨부 시험', 'files': files})
    assert r.status_code == 200, r.text
    saved = [f['file'] for f in r.json()['files']]
    assert saved[0].startswith('01_수신원본/') and saved[0].endswith('_회의록.txt') and '..' not in saved[1] and '/' not in saved[1].split('/', 1)[1]
    again = e.post('/api/chat-attach', json={'project': '첨부 시험', 'files': files[:1]}).json()['files'][0]['file']
    assert again != saved[0] and again.endswith('(1).txt')   # 같은 이름은 덮어쓰지 않는다
    # 거절: 로그인 없음, 없는 프로젝트, 실행 파일, 머리글 없는 요청
    assert client(app).post('/api/chat-attach', json={'project': '첨부 시험', 'files': files}).status_code == 401
    assert e.post('/api/chat-attach', json={'project': '없는 프로젝트', 'files': files}).status_code == 404
    assert e.post('/api/chat-attach', json={'project': '첨부 시험', 'files': [{'name': 'x.exe', 'data': b64('MZ')}]}).status_code == 422
    # 대표 에이전트: 읽기, 자료로 넣기
    w = worker(app, e, version='2.8.0')
    e.post('/api/automation/jobs', json={'project': '첨부 시험', 'message': f'확인해 줘\n\n[첨부] 프로젝트 「첨부 시험」에 올린 파일: {saved[0]}'})
    job = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True}}).json()['job']
    assert '[첨부]' in job['system_prompt'] and 'work_record_file' in job['system_prompt']
    call = lambda n, args: w.post('/api/automation/worker/call', json={'id': job['id'], 'name': n, 'arguments': args})
    assert '납기' in call('work_read_file', {'file': saved[0]}).json()['text']
    made = call('work_record_file', {'file': saved[0], 'kind': 'meeting'}).json()
    assert made['added'] == 1, made
    recs = e.get('/automation/api/state', params={'p': '첨부 시험'}).json()['records']
    assert any(r['kind'] == 'meeting' for r in recs)
    assert call('work_record_file', {'file': '../../etc/passwd'}).status_code == 400
