"""사용 설명서 화면용 예시 메신저 대화를 시험 서버에 넣는다(운영 서버에 쓰지 않는다).

사용: python scripts/manual/seed_messenger.py http://127.0.0.1:18998
- 사람 이름은 설명용 예시(관리자·김지아·이봄)이고, 비밀번호는 시험 서버를 만들 때 정한 값이다(환경 변수 MANUAL_PW).
- 회사 AI 없이도 에이전트 카드가 보이도록, 김지아가 자기 메시지를 「업무 지시로」 보낸다.
"""
import os, sys
import requests

BASE = sys.argv[1].rstrip('/') if len(sys.argv) > 1 else 'http://127.0.0.1:18998'
PW = os.environ.get('MANUAL_PW', 'demo-pass-2026!')
H = {'X-Requested-With': 'Weeknote', 'Origin': BASE}


def login(user):
    s = requests.Session(); s.headers.update(H)
    r = s.post(BASE + '/api/login', json={'username': user, 'password': PW}); r.raise_for_status()
    return s


def call(s, method, path, **body):
    r = s.request(method, BASE + path, json=body or None); r.raise_for_status(); return r.json()


kim, lee, adm = login('kimjia'), login('leebom'), login('admin')
people = {p['name']: p['id'] for s in (kim, lee) for p in call(s, 'GET', '/api/messenger/people')['people']}   # 목록에는 나를 빼고 나온다
rooms = call(kim, 'GET', '/api/messenger/rooms')['rooms']
proj = next(r for r in rooms if r['kind'] == 'project' and r['name'].startswith('정수장B'))
say = lambda s, rid, text: call(s, 'POST', f'/api/messenger/rooms/{rid}/messages', body=text)

# 1) 프로젝트 방: 업무 대화(기본 켜짐)
say(lee, proj['id'], '발주처에서 센서 후보지 6곳 중 2곳은 배관 공사 때문에 다음 달로 미뤄 달라고 했어요.')
say(kim, proj['id'], '그럼 나머지 4곳 먼저 확정할게요. 설치 일정표는 제가 다시 정리해 둘게요.')
m = say(kim, proj['id'], '이봄님, 통신망 설계안 금요일까지 검토해서 공유해 주세요. 도면은 파일 보관함 01_수신원본에 올려 두었어요.')
call(kim, 'POST', f"/api/messenger/messages/{m['id']}/order", to=people['이봄'], title='통신망 설계안 검토', due='', project='')
say(lee, proj['id'], '네, 도면 받아서 볼게요.')

# 2) 1:1 대화(업무 대화 꺼짐: 에이전트가 읽지 않음)
dm = call(kim, 'POST', '/api/messenger/rooms', kind='dm', user_id=people['이봄'])
say(kim, dm['id'], '오늘 오후 3시 회의실 예약해 뒀어요.')
say(lee, dm['id'], '고마워요. 회의 전에 현장 사진 정리해서 가져갈게요.')
say(kim, dm['id'], '좋아요 👍')

# 3) 그룹 대화
grp = call(adm, 'POST', '/api/messenger/rooms', kind='group', name='SI팀 점심', user_ids=[people['김지아'], people['이봄']])
say(adm, grp['id'], '내일 점심 팀 회식이에요. 12시에 1층에서 만나요.')
say(lee, grp['id'], '네 알겠어요!')
print('ok', proj['name'], dm['id'], grp['id'])
