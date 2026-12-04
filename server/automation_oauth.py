"""Administrator-initiated Google Desktop OAuth via a loopback helper on their PC."""
import asyncio
import base64
import hashlib
import json
import os
import secrets
import struct
import time
from pathlib import Path
from urllib.parse import urlencode

from fastapi import HTTPException, Request
from fastapi.responses import Response

from .db import connection
from .security import authenticate, digest


def mount_oauth(app,db_path,runtime):
    with connection(db_path) as c:
        c.execute('CREATE TABLE IF NOT EXISTS automation_oauth(token TEXT PRIMARY KEY,user_id INTEGER,expires REAL,state TEXT,verifier TEXT,redirect TEXT,used INTEGER DEFAULT 0)')

    def config():
        w=runtime.activate()
        cfg=w.core.load_config(runtime.root/'config/config.yaml')
        path=runtime.root/'config/credentials.json'
        if not path.exists() or not cfg.get('drive',{}).get('root_folder_id'):
            raise HTTPException(400,'먼저 Google OAuth 파일과 드라이브 폴더 주소를 저장하세요.')
        data=json.loads(path.read_text(encoding='utf-8'))
        installed=data.get('installed',{})
        if not installed.get('client_id') or not installed.get('client_secret'):
            raise HTTPException(400,'데스크톱 앱용 OAuth 파일을 확인하세요.')
        # Only Google's documented endpoints, never URLs supplied in an uploaded file.
        return cfg,installed

    @app.post('/api/automation/drive-connector')
    def download(request:Request):
        with connection(db_path) as c:
            user=authenticate(c,request)
            if user['role']!='admin': raise HTTPException(403,'관리자만 연결할 수 있어요.')
            # 2.32.0: 회사 서버는 프로젝트 자료를 서버 로컬 폴더에만 둔다 — 구글 드라이브 로그인 도우미를 내주지 않는다.
            raise HTTPException(400,'회사 서버는 프로젝트 자료를 서버 로컬 폴더에만 저장해요. 구글 드라이브는 쓰지 않아요.')
            config()
            token=secrets.token_urlsafe(32)
            c.execute('DELETE FROM automation_oauth WHERE expires<?',(time.time(),))
            c.execute('INSERT INTO automation_oauth(token,user_id,expires,state,verifier) VALUES(?,?,?,?,?)',
                (digest(token),user['id'],time.time()+900,secrets.token_urlsafe(32),secrets.token_urlsafe(64)))
        payload=json.dumps({'mode':'google-drive','url':os.environ.get('WEEKNOTE_PUBLIC_URL') or str(request.base_url).rstrip('/'),'token':token}).encode()
        binary=Path(__file__).resolve().parent.parent/'connectors/windows/GailabSetup.exe'
        content=binary.read_bytes()+payload+struct.pack('<I',len(payload))+b'GAILABSETUP1'
        return Response(content,media_type='application/octet-stream',headers={'Content-Disposition':'attachment; filename="Gailab-Google-Connect.exe"','Cache-Control':'no-store'})

    @app.post('/api/automation/google/{action}')
    def callback(action:str,body:dict,request:Request):      # DB 잠금을 기다리므로 처리 루프가 아닌 스레드에서 돈다
        bearer=request.headers.get('authorization','')
        token=bearer[7:] if bearer.startswith('Bearer ') else ''
        with connection(db_path) as c:
            row=c.execute('SELECT o.* FROM automation_oauth o JOIN users u ON u.id=o.user_id WHERE o.token=? AND o.expires>? AND o.used=0 AND u.active=1 AND u.role=?',
                (digest(token),time.time(),'admin')).fetchone()
            if not row: raise HTTPException(401,'로그인 요청이 만료됐어요. 연결 프로그램을 다시 받아 주세요.')
            row=dict(row)
            cfg,client=config()
            if action=='start':
                port=body.get('port')
                if type(port) is not int or not 1024<=port<=65535: raise HTTPException(400,'PC 로그인 주소를 확인하세요.')
                redirect=f'http://127.0.0.1:{port}/'
                c.execute('UPDATE automation_oauth SET redirect=? WHERE token=?',(redirect,row['token']))
                challenge=base64.urlsafe_b64encode(hashlib.sha256(row['verifier'].encode()).digest()).decode().rstrip('=')
                params={'client_id':client['client_id'],'redirect_uri':redirect,'response_type':'code','scope':'https://www.googleapis.com/auth/drive',
                    'state':row['state'],'code_challenge':challenge,'code_challenge_method':'S256','access_type':'offline','prompt':'consent'}
                return {'url':'https://accounts.google.com/o/oauth2/v2/auth?'+urlencode(params),'state':row['state']}
            if action!='finish': raise HTTPException(404,'지원하지 않는 요청이에요.')
            if not row['redirect'] or not secrets.compare_digest(str(body.get('state','')),row['state']) or not isinstance(body.get('code'),str):
                raise HTTPException(400,'로그인 확인 값이 일치하지 않아요.')
            # One attempt per helper, including a failed exchange.
            c.execute('UPDATE automation_oauth SET used=1 WHERE token=?',(row['token'],))

        def exchange():
            import httpx
            from google.oauth2.credentials import Credentials
            from googleapiclient.discovery import build
            response=httpx.post('https://oauth2.googleapis.com/token',data={'client_id':client['client_id'],'client_secret':client['client_secret'],
                'code':body['code'],'code_verifier':row['verifier'],'redirect_uri':row['redirect'],'grant_type':'authorization_code'},timeout=30)
            if response.status_code!=200: raise HTTPException(400,'Google 로그인을 완료하지 못했어요. 새 연결 프로그램으로 다시 시도하세요.')
            data=response.json()
            creds=Credentials(data['access_token'],refresh_token=data.get('refresh_token'),token_uri='https://oauth2.googleapis.com/token',client_id=client['client_id'],client_secret=client['client_secret'],scopes=['https://www.googleapis.com/auth/drive'])
            service=build('drive','v3',credentials=creds,cache_discovery=False)
            try: service.files().get(fileId=cfg['drive']['root_folder_id'],fields='name',supportsAllDrives=True).execute()
            except Exception: raise HTTPException(400,'선택한 드라이브 폴더에 접근할 수 없어요. 공유 권한을 확인하세요.') from None
            w=runtime.activate()
            with w.LOCK:
                path=runtime.root/'config/token.json'; temporary=path.with_suffix('.tmp')
                temporary.write_text(creds.to_json(),encoding='utf-8'); temporary.replace(path)
                w.local_settings.update(runtime.root,{'drive':{'enabled':True}})
            return {'message':'구글 드라이브 연결이 완료됐어요. 웹 화면을 새로고침하세요.'}
        return exchange()
