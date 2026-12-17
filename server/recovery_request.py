"""회사 밖에서 비밀번호를 잊었을 때: 관리자에게 초기화 요청(3.4.0).

아이디 찾기·비밀번호 재설정은 아이디와 이름만으로 되므로 회사 안에서만 받는다(server/app.py internal_only).
예전 화면은 회사 밖에서도 같은 입력칸을 보여 주고, 다 채워 누른 뒤에야 「회사 안에서만」이라고 막았다.
- /api/recovery/where: 창을 열 때 회사 안인지 먼저 알려 준다 → 회사 밖이면 처음부터 「관리자에게 초기화 요청」 창을 보여 준다.
- /api/recovery/request: 이름·팀(아이디는 알면)을 받아 요청을 남긴다. 계정이 있든 없든 같은 답을 준다(계정이 있는지 알려 주지 않는다).
  비밀번호는 바꾸지 않는다. 관리자가 직원 관리에서 보고 본인 확인 뒤 「비밀번호 초기화」를 누른다(사람이 정한다).
- 요청은 예전부터 있던 recovery_requests 표(사람마다 한 줄)에 남기고, 관리자가 초기화하거나 본인이 비밀번호를 바꾸면 지워진다.
"""
import ipaddress
import os

from fastapi import HTTPException, Request

from .db import connection
from .reports import TEAMS, now

REQUEST_MAX = 3   # 같은 이름·팀 계정이 여럿이면 이만큼까지만 요청을 남긴다


def is_internal(request):
    """회사 안(사내망)에서 온 요청인가. 회사 밖 요청은 공유기(게이트웨이) 주소로 보이므로 그 주소는 뺀다."""
    try: ip = ipaddress.ip_address(request.client.host)
    except (ValueError, TypeError, AttributeError): return False
    if ip.is_loopback: return True
    nets = [ipaddress.ip_network(x.strip()) for x in os.environ.get('WEEKNOTE_INTERNAL_NETS', '192.168.0.0/24').split(',') if x.strip()]
    gateways = {x.strip() for x in os.environ.get('WEEKNOTE_GATEWAY_IPS', '192.168.0.1').split(',') if x.strip()}
    return any(ip in n for n in nets) and str(ip) not in gateways


def _text(body, key, maximum):
    value = body.get(key)
    return ' '.join(value.split())[:maximum] if isinstance(value, str) else ''


def pending(c):
    """관리자 화면·알림에 보일 초기화 요청."""
    return [dict(r) for r in c.execute('SELECT r.user_id,r.requested,u.name,u.username,u.team FROM recovery_requests r JOIN users u ON u.id=r.user_id '
                                        'WHERE u.active=1 ORDER BY r.requested DESC')]


def mount_recovery_request(app, db_path):
    @app.get('/api/recovery/where')
    def recovery_where(request: Request):
        return {'inside': is_internal(request)}

    @app.post('/api/recovery/request')
    def recovery_request(body: dict, request: Request):
        name, team, username = _text(body, 'name', 60), _text(body, 'team', 20), _text(body, 'username', 40).lower()
        if not name: raise HTTPException(422, '이름을 입력해 주세요.')
        if team not in TEAMS: raise HTTPException(422, '소속 팀을 선택해 주세요.')
        with connection(db_path) as c:
            sql = 'SELECT id FROM users WHERE name=? AND team=? AND active=1 AND pending=0'
            args = [name, team]
            if username: sql += ' AND username=?'; args.append(username)
            for row in c.execute(sql + ' ORDER BY id LIMIT ?', (*args, REQUEST_MAX)).fetchall():
                c.execute('INSERT INTO recovery_requests(user_id,requested) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET requested=excluded.requested', (row['id'], now()))
                c.execute('INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,?)', (row['id'], 'password_reset_requested', str(row['id']), now()))
        # 계정이 있든 없든 같은 답(이름만으로 계정이 있는지 알아낼 수 없게)
        return {'message': '요청을 남겼어요. 관리자가 본인인지 확인한 뒤 임시 비밀번호를 알려 드려요. 그 비밀번호로 로그인하면 새 비밀번호로 바꾸는 화면이 나와요.'}
