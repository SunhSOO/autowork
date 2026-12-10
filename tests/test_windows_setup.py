import json
import os
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from server.app import create_app
from test_app import env, client


def payload(content):
    assert content.startswith(b'MZ') and content.endswith(b'GAILABSETUP1')
    end=len(content)-len(b'GAILABSETUP1')-4
    size=struct.unpack('<I',content[end:end+4])[0]
    return json.loads(content[end-size:end])


def test_windows_download_is_personal_and_two_connections_revocable(env):
    app,a,e,f,p,ids=env
    assert client(app).post('/api/connections/windows').status_code==401
    r=e.post('/api/connections/windows',json={'user_id':ids['bob']})
    assert r.status_code==200
    assert r.headers['cache-control']=='no-store'
    assert '.exe' in r.headers['content-disposition']
    data=payload(r.content)
    assert data['username']=='alice'
    assert data['desktopToken']!=data['codeToken']
    for kind in ('desktop','code'):
        c=client(app); c.headers['Authorization']='Bearer '+data[kind+'Token']
        assert c.post('/api/mcp/whoami',json={}).json()['user']['id']==ids['alice']
        cid=data[kind+'Id']
        assert f.delete('/api/connections/'+str(cid)).status_code==404
        e.delete('/api/connections/'+str(cid))
        assert c.post('/api/mcp/whoami',json={}).status_code==401


@pytest.fixture
def installer(tmp_path,monkeypatch):
    monkeypatch.delenv('WEEKNOTE_PUBLIC_URL',raising=False)
    app=create_app(tmp_path/'test.sqlite3')
    sock=socket.socket(); sock.bind(('127.0.0.1',0)); port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',ws='none'))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True); thread.start()
    try:
        for _ in range(100):
            if server.started: break
            time.sleep(.02)
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',headers={'X-Requested-With':'Weeknote'}) as c:
            c.post('/api/setup',json={'username':'admin','name':'관리자','password':'admin'})
            from test_app import join
            join(c,c,{'username':'worker','name':'직원','password':'password-long-123','team':'SI팀','position':'팀원'})
            r=c.post('/api/connections/windows',json={}); assert r.status_code==200
            exe=tmp_path/'설치 프로그램.exe'; exe.write_bytes(r.content)
            yield exe,payload(r.content),c
    finally:
        server.should_exit=True; thread.join(5); sock.close()


def run_install(exe,root):
    return subprocess.run([str(exe),'--test-install',str(root)],capture_output=True,encoding='utf-8',timeout=35)


def apply_pending(entry,root):
    # PC 연결(--worker)이 15초마다 하는 「미뤄 둔 Claude Desktop 설정 쓰기」를 한 번 (설치된 연결 프로그램으로)
    return subprocess.run([entry['command'],'--test-desktop-pending',entry['args'][1],str(root)],capture_output=True,encoding='utf-8',timeout=35)


@pytest.mark.skipif(os.name!='nt',reason='Windows executable integration')
def test_running_claude_desktop_does_not_block_and_is_registered_later(installer,tmp_path):
    exe,first,c=installer
    root=tmp_path/'running PC'
    desktop=root/'Roaming/Claude/claude_desktop_config.json'
    desktop.parent.mkdir(parents=True)
    desktop.write_text('{"theme":"dark"}',encoding='utf-8')
    def whoami(token):
        return c.post('/api/mcp/whoami',json={},headers={'Authorization':'Bearer '+token}).status_code
    # 처음 설치(Desktop 꺼짐): Desktop·Code 둘 다 바로 등록
    assert run_install(exe,root).returncode==0
    old_desktop=json.loads(desktop.read_text(encoding='utf-8-sig'))['mcpServers']['gailab-weekly-report']
    # 다시 설치하는데 Claude Desktop이 켜져 있다 → 멈추지 않고 Code 설정·연결만 바로, Desktop 설정은 미룬다
    second_response=c.post('/api/connections/windows',json={}); second=payload(second_response.content)
    exe.write_bytes(second_response.content)
    marker=root/'claude-running'; marker.touch()
    before=desktop.read_bytes()
    p=run_install(exe,root); assert p.returncode==0,p.stdout
    assert 'desktop: later' in p.stdout and '닫았다 열거나' in p.stdout and '완전히 종료' not in p.stdout
    assert desktop.read_bytes()==before
    entry=json.loads((root/'Home/.claude.json').read_text(encoding='utf-8-sig'))['mcpServers']['gailab-weekly-report']
    run=Path(entry['args'][1]).parent
    assert (run/'desktop-pending.json').exists() and Path(entry['command']).parent==run
    # Code의 이전 키는 해제, Desktop은 아직 이전 키를 쓰고 있어 그대로 둔다
    assert whoami(first['codeToken'])==401 and whoami(first['desktopToken'])==200
    # Desktop이 켜져 있는 동안은 아무것도 쓰지 않는다
    waiting=apply_pending(entry,root); assert waiting.returncode==0 and waiting.stdout.strip()=='waiting',waiting.stdout
    assert desktop.read_bytes()==before and (run/'desktop-pending.json').exists()
    # Desktop이 꺼지면 등록하고, Desktop이 쓰던 이전 키를 해제한다
    marker.unlink()
    applied=apply_pending(entry,root); assert applied.returncode==0 and '등록 완료' in applied.stdout,applied.stdout
    cfg=json.loads(desktop.read_text(encoding='utf-8-sig'))
    assert cfg['theme']=='dark' and cfg['mcpServers']['gailab-weekly-report']=={'command':entry['command'],'args':['--mcp',str(run/'desktop.dat')]}
    assert cfg['mcpServers']['gailab-weekly-report']!=old_desktop
    assert not (run/'desktop-pending.json').exists()
    assert whoami(first['desktopToken'])==401 and whoami(second['desktopToken'])==200 and whoami(second['codeToken'])==200
    assert apply_pending(entry,root).stdout.strip()=='none'
    # 등록한 Desktop 연결이 실제로 동작한다
    req={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'whoami','arguments':{}}}
    proc=subprocess.run([entry['command'],'--mcp',str(run/'desktop.dat')],input=json.dumps(req)+'\n',capture_output=True,encoding='utf-8',timeout=15)
    assert json.loads(json.loads(proc.stdout)['result']['content'][0]['text'])['user']['username']=='worker'


@pytest.mark.skipif(os.name!='nt',reason='Windows executable integration')
def test_reinstall_keeps_claude_one_year_login(installer,tmp_path):
    exe,_,c=installer; root=tmp_path/'keep PC'
    assert run_install(exe,root).returncode==0
    code=root/'Home/.claude.json'
    entry=json.loads(code.read_text(encoding='utf-8-sig'))['mcpServers']['gailab-weekly-report']
    token='sk-ant-oat01-'+'a'*40
    assert subprocess.run([entry['command'],'--test-keep-save',entry['args'][1],token],timeout=15).returncode==0
    exe.write_bytes(c.post('/api/connections/windows',json={}).content)
    assert run_install(exe,root).returncode==0
    fresh=json.loads(code.read_text(encoding='utf-8-sig'))['mcpServers']['gailab-weekly-report']
    assert fresh['args'][1]!=entry['args'][1]
    assert subprocess.run([fresh['command'],'--test-keep-read',fresh['args'][1]],timeout=15).returncode==0


@pytest.mark.skipif(os.name!='nt',reason='Windows executable integration')
def test_installer_preserves_configs_and_both_real_mcp_bridges_work(installer,tmp_path):
    exe,data,c=installer
    root=tmp_path/'개인 PC'
    desktop=root/'Roaming/Claude/claude_desktop_config.json'
    code=root/'Home/.claude.json'
    msix=root/'Local/Packages/Claude_test/LocalCache/Roaming/Claude/claude_desktop_config.json'
    # 신형 스토어판 Desktop이 읽는 파일 (설정 → 개발자 → 구성 편집). 파일이 아직 없는 프로필에도 만들어 넣는다.
    store=root/'Local/Claude-Data/claude_pzs8sxrjxfjjc/claude_desktop_config.json'
    empty=root/'Local/Claude-Data/claude_new/claude_desktop_config.json'; empty.parent.mkdir(parents=True)
    existing={'theme':'dark','projects':{'keep':{'trusted':True}},'mcpServers':{'other':{'command':'keep-me'}}}
    for path in (desktop,code,msix,store):
        path.parent.mkdir(parents=True); path.write_text(json.dumps(existing),encoding='utf-8')
    p=run_install(exe,root); assert p.returncode==0,p.stdout+p.stderr
    assert 'gailab-weekly-report' in json.loads(empty.read_text(encoding='utf-8-sig'))['mcpServers']
    # 파일 경로를 받으면 연결 프로그램이 이 PC의 문서 파일만 읽어 보낸다.
    assert c.post('/automation/api/project/create',json={'name':'파일 업무'}).status_code==200
    docs=tmp_path/'내 문서'; docs.mkdir()
    (docs/'주간 회의록.txt').write_text('최종보고서 일정 논의\n',encoding='utf-8')
    (docs/'과업지시서.md').write_text('# 제7조 산출물\n최종보고서를 2026년 10월 30일까지 제출한다.\n',encoding='utf-8')
    (docs/'연결 키.pem').write_text('secret-key-material',encoding='utf-8')
    files=[str(docs/'주간 회의록.txt'),str(docs/'과업지시서.md'),str(docs/'연결 키.pem'),str(docs/'없는 파일.pdf'),'상대 경로.txt']
    for path in (desktop,store,code,msix):
        cfg=json.loads(path.read_text(encoding='utf-8-sig'))
        assert cfg['theme']=='dark' and cfg['projects']==existing['projects']
        assert cfg['mcpServers']['other']==existing['mcpServers']['other']
        assert list(path.parent.glob(path.name+'.gailab-*.bak'))
        entry=cfg['mcpServers']['gailab-weekly-report']
        requests=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26'}},{'jsonrpc':'2.0','id':2,'method':'tools/list'},{'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'whoami','arguments':{}}},{'jsonrpc':'2.0','id':4,'method':'tools/call','params':{'name':'create_summary','arguments':{'project_id':1,'week':'2026-10-12'}}},
            {'jsonrpc':'2.0','id':5,'method':'tools/call','params':{'name':'work_list_projects','arguments':{}}},{'jsonrpc':'2.0','id':6,'method':'tools/call','params':{'name':'work_/../login','arguments':{}}},
            {'jsonrpc':'2.0','id':7,'method':'tools/call','params':{'name':'work_add_files','arguments':{'project':'파일 업무','files':files}}}]
        proc=subprocess.run([entry['command'],*entry['args']],input='\n'.join(map(json.dumps,requests))+'\n',capture_output=True,encoding='utf-8',timeout=15)
        replies={x['id']:x for x in map(json.loads,proc.stdout.splitlines())}
        assert replies[1]['result']['protocolVersion']=='2025-03-26'
        assert any(t['name']=='save_my_report' for t in replies[2]['result']['tools'])
        # 업무자동화 도구는 서버가 알려 준 목록으로 붙는다 (직원에게 관리자 도구는 보이지 않는다).
        names=[t['name'] for t in replies[2]['result']['tools']]
        assert 'work_task_action' in names and 'work_review_change' not in names and len(names)==len(set(names))
        assert '일봄 대화 규칙' in json.loads(replies[5]['result']['content'][0]['text'])['guide']
        assert replies[6]['result']['isError'] is True
        added=json.loads(replies[7]['result']['content'][0]['text'])
        assert (added['added'],added['failed'])==(2,3),added
        outcome={r['file']:r for r in added['results']}
        assert outcome['과업지시서.md']['candidates']==['최종보고서-납기'] and outcome['주간 회의록.txt']['ok']
        assert '문서 파일만' in outcome['연결 키.pem']['error'] and '찾을 수 없' in outcome['없는 파일.pdf']['error'] and '전체 경로' in outcome['상대 경로.txt']['error']
        assert 'secret-key-material' not in proc.stdout and all('localFiles' not in t for t in replies[2]['result']['tools'])
        assert json.loads(replies[3]['result']['content'][0]['text'])['user']['username']=='worker'
        assert replies[4]['result']['isError'] is True
        assert data['desktopToken'] not in proc.stdout+path.read_text()
        assert data['codeToken'] not in proc.stdout+path.read_text()
        credential=Path(entry['args'][1]).read_bytes()
        assert data['desktopToken'].encode() not in credential and data['codeToken'].encode() not in credential
        # Revoking each installed bridge disables it without changing local settings.
        kind='code' if path==code else 'desktop'
        if path not in (desktop,store):  # The store and MSIX entries share the Desktop credential; revoke it at the last one.
            c.delete('/api/connections/'+str(data[kind+'Id']))
            blocked=subprocess.run([entry['command'],*entry['args']],input=json.dumps(requests[2])+'\n',capture_output=True,encoding='utf-8',timeout=15)
            assert json.loads(blocked.stdout)['result']['isError'] is True
    # Reinstallation updates only our entry, without duplicates or losing other settings.
    fresh=c.post('/api/connections/windows',json={}); exe.write_bytes(fresh.content)
    assert run_install(exe,root).returncode==0
    assert len(json.loads(code.read_text())['mcpServers'])==2


@pytest.mark.skipif(os.name!='nt',reason='Windows executable integration')
def test_invalid_config_or_revoked_token_does_not_change_settings(installer,tmp_path):
    exe,data,c=installer; root=tmp_path/'safe'
    desktop=root/'Roaming/Claude/claude_desktop_config.json'; desktop.parent.mkdir(parents=True)
    desktop.write_text('{"keep":true}')
    code=root/'Home/.claude.json'; code.parent.mkdir(parents=True); code.write_text('not json')
    assert run_install(exe,root).returncode!=0
    assert desktop.read_text()=='{"keep":true}' and code.read_text()=='not json'
    code.write_text('{"keep":123}')
    c.delete('/api/connections/'+str(data['codeId']))
    assert run_install(exe,root).returncode!=0
    assert desktop.read_text()=='{"keep":true}' and code.read_text()=='{"keep":123}'


@pytest.mark.skipif(os.name!='nt',reason='Windows executable integration')
def test_commit_failure_rolls_back_already_updated_desktop(installer,tmp_path):
    exe,_,_=installer; root=tmp_path/'rollback'
    desktop=root/'Roaming/Claude/claude_desktop_config.json'; desktop.parent.mkdir(parents=True)
    desktop.write_text('{"keep":"original"}',encoding='utf-8')
    # A directory at the Code file path fails during commit, AFTER Desktop is updated.
    (root/'Home/.claude.json').mkdir(parents=True)
    proc=run_install(exe,root)
    assert proc.returncode!=0
    assert desktop.read_text()=='{"keep":"original"}'
    assert (root/'Home/.claude.json').is_dir()


@pytest.mark.skipif(os.name!='nt',reason='Windows executable integration')
def test_native_writing_request_and_account_mismatch_error(installer,tmp_path):
    from server.reports import current_week
    week=current_week()
    exe,data,c=installer; root=tmp_path/'requests'
    assert run_install(exe,root).returncode==0
    entry=json.loads((root/'Home/.claude.json').read_text())['mcpServers']['gailab-weekly-report']
    project=c.post('/api/projects',json={'name':'작성 요청 검증'}).json()
    own=c.post(f"/api/projects/{project['id']}/claude-request",json={'week':week}).json()
    assert '웹 보고 계정은 worker' in own['prompt'] and '먼저 whoami' in own['prompt']
    with httpx.Client(base_url=c.base_url,headers={'X-Requested-With':'Weeknote'}) as other:
        from test_app import join, admin_http
        with admin_http(c.base_url) as adm: join(adm,other,{'username':'other','name':'다른 직원','password':'password-long-123','team':'SI팀','position':'팀원'})
        other.post(f"/api/projects/{project['id']}/join")
        wrong=other.post(f"/api/projects/{project['id']}/claude-request",json={'week':week}).json()
    def call(rid):
        req={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'get_writing_request','arguments':{'request_id':rid}}}
        proc=subprocess.run([entry['command'],*entry['args']],input=json.dumps(req)+'\n',capture_output=True,encoding='utf-8',timeout=20)
        return json.loads(proc.stdout)['result']
    success=call(own['id']); assert not success['isError']
    assert json.loads(success['content'][0]['text'])['user']['username']=='worker'
    failure=call(wrong['id']); assert failure['isError']
    message=failure['content'][0]['text']
    assert 'HTTP 404' in message and '보고 계정' in message
    assert '회사 네트워크' not in message and data['codeToken'] not in message


@pytest.mark.skipif(os.name!='nt',reason='Windows executable integration')
def test_reinstall_retires_replaced_connections_and_list_shows_only_active(installer,tmp_path):
    exe,first,c=installer
    root=tmp_path/'재설치 PC'
    assert run_install(exe,root).returncode==0
    def whoami(token):
        return c.post('/api/mcp/whoami',json={},headers={'Authorization':'Bearer '+token}).status_code
    assert whoami(first['desktopToken'])==200 and whoami(first['codeToken'])==200   # used on this PC
    # Another PC of the same employee keeps working; an abandoned download (never used) is cleaned up on the next download.
    other=c.post('/api/connections/windows',json={}); other_data=payload(other.content); assert whoami(other_data['desktopToken'])==200
    abandoned=payload(c.post('/api/connections/windows',json={}).content)
    second_response=c.post('/api/connections/windows',json={}); second=payload(second_response.content)
    assert whoami(abandoned['desktopToken'])==401 and whoami(other_data['desktopToken'])==200
    exe2=tmp_path/'새 설치 프로그램.exe'; exe2.write_bytes(second_response.content)
    p=run_install(exe2,root); assert p.returncode==0,p.stdout
    # The keys this PC used before are retired; the other PC's key stays.
    assert whoami(first['desktopToken'])==401 and whoami(first['codeToken'])==401
    assert whoami(other_data['desktopToken'])==200 and whoami(second['desktopToken'])==200 and whoami(second['codeToken'])==200
    listed={x['id'] for x in c.get('/api/connections').json()}
    assert listed=={other_data['desktopId'],other_data['codeId'],second['desktopId'],second['codeId']}, listed
    # Retire only touches the caller's own other connections.
    from test_app import join, admin_http
    with httpx.Client(base_url=c.base_url,headers={'X-Requested-With':'Weeknote'}) as s, admin_http(c.base_url) as adm:
        join(adm,s,{'username':'second','name':'다른 직원','password':'password-long-456','team':'SI팀','position':'팀원'})
        theirs=s.post('/api/connections',json={'app':'code','label':'다른 직원'}).json()['token']
    r=c.post('/api/connector/retire',json={'tokens':[theirs,second['codeToken']]},headers={'Authorization':'Bearer '+second['codeToken']})
    assert r.status_code==200 and r.json()['retired']==0
    assert whoami(theirs)==200 and whoami(second['codeToken'])==200
    assert c.post('/api/connector/retire',json={'tokens':'x'},headers={'Authorization':'Bearer '+second['codeToken']}).status_code==422
    assert c.post('/api/connector/retire',json={'tokens':[]}).status_code==401


@pytest.mark.skipif(os.name!='nt',reason='Windows executable integration')
def test_bubble_draws_robot_icon(installer,tmp_path):
    """화면 동그라미는 exe 안의 로봇 아이콘(bubble.png)으로 그린다. 그림을 못 읽으면 예전 「봄」 원으로 돌아간다."""
    from PIL import Image
    exe,_,_=installer; out=tmp_path/'b.png'
    assert subprocess.run([str(exe),'--test-bubble',str(out),'56','3'],timeout=20).returncode==0
    im=Image.open(out).convert('RGBA'); assert im.size==(72,72)
    px=[im.getpixel((x,y)) for x in range(20,52,4) for y in range(26,46,4)]
    assert any(r>200 and g>200 and b>200 for r,g,b,a in px)        # 흰 로봇 머리
    assert any(b>200 and r<120 for r,g,b,a in px)                    # 파란 바탕(예전 보라 원 #57458a 아님)
    assert im.getpixel((62,8))[0]>200 and im.getpixel((62,8))[1]<90  # 오른쪽 위 빨간 알림 수
