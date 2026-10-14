import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
import httpx
import uvicorn
from server.app import create_app

def test_stdio_bridge_authenticates_and_cannot_create_admin_summary(tmp_path):
    app=create_app(tmp_path/'mcp.sqlite3')
    sock=socket.socket(); sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
    config=uvicorn.Config(app,log_level='error',ws='none')
    server=uvicorn.Server(config)
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True); thread.start()
    try:
        for _ in range(100):
            if server.started: break
            time.sleep(.02)
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',headers={'X-Requested-With':'Weeknote'}) as c:
            c.post('/api/setup',json={'username':'admin','name':'관리자','password':'admin'})
            c.post('/api/signup',json={'username':'worker','name':'테스트 직원','password':'password-long-123'})
            token=c.post('/api/connections',json={'app':'code','label':'test'}).json()['token']
            messages=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'test','version':'1'}}},{'jsonrpc':'2.0','method':'notifications/initialized'}, {'jsonrpc':'2.0','id':2,'method':'tools/list'}, {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'whoami','arguments':{}}},{'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'create_summary','arguments':{'project_id':1,'week':'2026-10-12'}}}]
            proc=subprocess.run(['node',str(Path(__file__).parents[1]/'connectors'/'bridge.mjs')],input='\n'.join(json.dumps(x) for x in messages)+'\n',capture_output=True,text=True,encoding='utf-8',env={**os.environ,'WEEKNOTE_URL':f'http://127.0.0.1:{port}','WEEKNOTE_TOKEN':token},timeout=20)
            assert proc.returncode==0,proc.stderr
            replies={x['id']:x for x in map(json.loads,proc.stdout.splitlines())}
            assert replies[1]['result']['protocolVersion']=='2025-03-26'
            assert any(t['name']=='submit_my_report' for t in replies[2]['result']['tools'])
            assert json.loads(replies[3]['result']['content'][0]['text'])['user']['username']=='worker'
            assert replies[4]['result']['isError'] is True
            assert token not in proc.stdout+proc.stderr
    finally:
        server.should_exit=True; thread.join(5); sock.close()
