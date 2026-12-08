import hashlib
import re
import secrets
import time
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import HTTPException

hasher=PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()
def check_password(encoded, raw):
    try:
        return hasher.verify(encoded, raw)
    except (VerificationError, InvalidHashError):
        return False
SESSION_AGE=43200        # 기본 로그인: 12시간
KEEP_SESSION_AGE=30*86400   # 「로그인 상태 유지」: 30일
def new_session(c, uid, response, secure=False, keep=False):
    token=secrets.token_urlsafe(32); age=KEEP_SESSION_AGE if keep else SESSION_AGE
    c.execute('DELETE FROM sessions WHERE expires<?',(time.time(),))   # 끝난 로그인은 그때그때 지운다
    c.execute('INSERT INTO sessions VALUES(?,?,?)',(digest(token),uid,time.time()+age))
    response.set_cookie('weeknote_session',token,httponly=True,samesite='strict',secure=secure,max_age=age,path='/')
CONNECTION_AGE=90*86400     # 연결 프로그램 키: 90일, 쓰는 동안은 늘어난다
CONNECTION_RENEW=60*86400
def revoke(c,uid):
    c.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
    c.execute('UPDATE connections SET revoked=1 WHERE user_id=?',(uid,))
def authenticate(c,request, allow_reset=False):
    bearer=request.headers.get('authorization','')
    if bearer.startswith('Bearer '):
        conn=c.execute('SELECT * FROM connections WHERE token=? AND revoked=0 AND expires>?',(digest(bearer[7:]),time.time())).fetchone()
        row=c.execute('SELECT * FROM users WHERE id=?',(conn['user_id'],)).fetchone() if conn else None
        if conn and row and row['active']:
            from .reports import now
            # 연결 프로그램이 알려 준 자기 버전(예전 프로그램은 보내지 않는다). 다시 설치 안내에 쓴다.
            version=request.headers.get('x-gailab-connector','')
            version=version if re.fullmatch(r'\d{1,3}\.\d{1,3}\.\d{1,3}',version) else None
            c.execute('UPDATE connections SET last_seen=?,client_version=? WHERE id=?',(now(),version,conn['id']))
            # 쓰고 있는 연결은 90일 만료로 끊기지 않게 늘린다(남은 기간이 60일 밑이면 오늘부터 90일). 안 쓰는 연결은 그대로 만료되고,
            # 비밀번호 바꾸기·계정 정지·연결 해제(revoked)는 지금처럼 바로 끊는다.
            if conn['expires']<time.time()+CONNECTION_RENEW:
                c.execute('UPDATE connections SET expires=? WHERE id=?',(time.time()+CONNECTION_AGE,conn['id']))
    else:
        token=request.cookies.get('weeknote_session','')
        row=c.execute('SELECT u.* FROM users u JOIN sessions s ON u.id=s.user_id WHERE s.token=? AND s.expires>?',(digest(token),time.time())).fetchone()
    if not row or not row['active']:
        raise HTTPException(401,'로그인이 필요하거나 연결이 만료됐어요.')
    if row['must_change'] and not allow_reset:
        raise HTTPException(403,'임시 비밀번호를 먼저 변경해 주세요.')
    return dict(row)
def admin(user):
    if user['role']!='admin': raise HTTPException(403,'관리자만 사용할 수 있어요.')
def public_user(user):
    return {**{k:user[k] for k in ['id','username','name','role','active','must_change','team','rank','position']},'pending':bool(user['pending']) if 'pending' in user.keys() else False}
