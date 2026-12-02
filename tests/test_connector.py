import json
import io
import zipfile
import pytest
import os
import socket
import subprocess
import threading
import time
from pathlib import Path
import httpx
import uvicorn
from server.app import create_app

@pytest.mark.parametrize('kind',['desktop','code'])
def test_stdio_bridge_authenticates_and_cannot_create_admin_summary(tmp_path,kind,monkeypatch):
    monkeypatch.delenv('WEEKNOTE_PUBLIC_URL',raising=False)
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
            from test_app import join
            join(c,c,{'username':'worker','name':'테스트 직원','password':'password-long-123','team':'SI팀','position':'사원'})
            package=c.post('/api/connections/package',json={'app':kind})
            assert package.status_code==200
            archive=zipfile.ZipFile(io.BytesIO(package.content)); archive.extractall(tmp_path/'package')
            if kind=='desktop':
                settings=json.loads(archive.read('manifest.json'))['server']['mcp_config']['env']
                entry=tmp_path/'package/bridge.mjs'
            else:
                settings=json.loads(archive.read('weeknote/.mcp.json'))['mcpServers']['weeknote']['env']
                entry=tmp_path/'package/weeknote/bridge.mjs'
            token=settings['WEEKNOTE_TOKEN']
            worker_id=c.get('/api/me').json()['user']['id']
            with httpx.Client(base_url=c.base_url,headers={'X-Requested-With':'Weeknote'}) as admin:
                admin.post('/api/login',json={'username':'admin','password':'admin'})
                project=admin.post('/api/projects',json={'name':'연결 검증','members':[worker_id]}).json()
            writing=c.post(f"/api/projects/{project['id']}/claude-request",json={'week':'2026-10-12'}).json()
            messages=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26','capabilities':{},'clientInfo':{'name':'test','version':'1'}}},{'jsonrpc':'2.0','method':'notifications/initialized'}, {'jsonrpc':'2.0','id':2,'method':'tools/list'}, {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'whoami','arguments':{}}},{'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'create_summary','arguments':{'project_id':1,'week':'2026-10-12'}}}]
            messages.append({'jsonrpc':'2.0','id':5,'method':'tools/call','params':{'name':'get_writing_request','arguments':{'request_id':writing['id']}}})
            # 업무자동화 도구는 서버가 알려 주는 목록으로 붙고, 같은 연결 키로 호출된다.
            messages.append({'jsonrpc':'2.0','id':6,'method':'tools/call','params':{'name':'work_create_project','arguments':{'name':'연결 업무'}}})
            messages.append({'jsonrpc':'2.0','id':7,'method':'tools/call','params':{'name':'work_review_change','arguments':{'project':'연결 업무','id':'x','decision':'reject','confirmed':True}}})
            messages.append({'jsonrpc':'2.0','id':8,'method':'tools/call','params':{'name':'work_../../login','arguments':{}}})
            # 파일 경로를 받으면 연결 프로그램이 이 PC의 문서 파일만 읽어 보낸다. 한 파일이 안 되어도 나머지는 등록된다.
            assert c.post('/automation/api/project/create',json={'name':'파일 업무'}).status_code==200
            docs=tmp_path/'내 문서'; docs.mkdir()
            (docs/'주간 회의록.txt').write_text('최종보고서 일정 논의\n',encoding='utf-8')
            (docs/'과업지시서.md').write_text('# 제7조 산출물\n최종보고서를 2026년 10월 30일까지 제출한다.\n',encoding='utf-8')
            (docs/'연결 키.pem').write_text('secret-key-material',encoding='utf-8')
            files=[str(docs/'주간 회의록.txt'),str(docs/'과업지시서.md'),str(docs/'연결 키.pem'),str(docs/'없는 파일.pdf'),'상대 경로.txt']
            messages.append({'jsonrpc':'2.0','id':9,'method':'tools/call','params':{'name':'work_add_files','arguments':{'project':'파일 업무','files':files}}})
            proc=subprocess.run(['node',str(entry)],input='\n'.join(json.dumps(x) for x in messages)+'\n',capture_output=True,text=True,encoding='utf-8',env={**os.environ,**settings},timeout=20)
            assert proc.returncode==0,proc.stderr
            replies={x['id']:x for x in map(json.loads,proc.stdout.splitlines())}
            assert replies[1]['result']['protocolVersion']=='2025-03-26'
            assert any(t['name']=='submit_my_report' for t in replies[2]['result']['tools'])
            names=[t['name'] for t in replies[2]['result']['tools']]
            assert 'work_task_action' in names and 'work_review_change' not in names and len(names)==len(set(names))
            assert json.loads(replies[6]['result']['content'][0]['text'])['name']=='연결 업무'
            assert replies[7]['result']['isError'] is True and '관리자' in replies[7]['result']['content'][0]['text']
            assert replies[8]['error']['code']==-32602
            added=json.loads(replies[9]['result']['content'][0]['text'])
            assert (added['added'],added['failed'])==(2,3),added
            outcome={r['file']:r for r in added['results']}
            assert outcome['과업지시서.md']['candidates']==['최종보고서-납기'] and outcome['주간 회의록.txt']['ok']
            assert '문서 파일만' in outcome['연결 키.pem']['error'] and '찾을 수 없' in outcome['없는 파일.pdf']['error'] and '전체 경로' in outcome['상대 경로.txt']['error']
            assert 'secret-key-material' not in proc.stdout and all('localFiles' not in t for t in replies[2]['result']['tools'])
            assert json.loads(replies[3]['result']['content'][0]['text'])['user']['username']=='worker'
            assert replies[4]['result']['isError'] is True
            context=json.loads(replies[5]['result']['content'][0]['text'])
            assert context['request_id']==writing['id'] and context['user']['id']==worker_id
            assert context['project']['id']==project['id'] and context['report']['version']==0
            assert token not in proc.stdout+proc.stderr
    finally:
        server.should_exit=True; thread.join(5); sock.close()
