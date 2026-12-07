import json
import os
from pathlib import Path
import subprocess

import pytest
from test_windows_setup import installer, run_install


@pytest.mark.skipif(os.name!='nt',reason='Windows worker integration')
def test_worker_runs_isolated_cli_and_automation_bridge(installer,tmp_path):
    exe,data,c=installer
    root=tmp_path/'isolated PC'
    assert run_install(exe,root).returncode==0
    entry=json.loads((root/'Home/.claude.json').read_text())['mcpServers']['gailab-weekly-report']
    command=entry['command']; credential=entry['args'][1]
    headers={'Authorization':'Bearer '+data['codeToken']}
    c.post('/automation/api/project/create',json={'name':'자동화 검증'})
    c.post('/api/automation/worker/poll',json={'ready':True},headers=headers)
    job=c.post('/api/automation/jobs',json={'project':'자동화 검증','message':'질문 공백과 한글'}).json()
    c.post('/api/automation/worker/poll',json={'ready':True},headers=headers)
    req={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'work_list_tasks','arguments':{}}}
    result=subprocess.run([command,'--automation-mcp',credential,job['id']],input=json.dumps(req)+'\n',capture_output=True,encoding='utf-8',timeout=15)
    assert json.loads(json.loads(result.stdout)['result']['content'][0]['text'])['project']=='자동화 검증'   # project를 빠뜨리면 이 대화의 프로젝트
    c.post('/api/automation/worker/event',json={'id':job['id'],'event':{'t':'done','text':'ok'}},headers=headers)
    # A fake CLI exercises the installed worker protocol without accessing a real Claude account.
    source=tmp_path/'Fake.cs'; fake=tmp_path/'Fake CLI.exe'
    source.write_text(r'''
using System; using System.IO;
class Fake { static void Main(string[] args) {
  int i=Array.IndexOf(args,"--tools"); if(i<0 || args[i+1]!="")Environment.Exit(3);
  int m=Array.IndexOf(args,"--model"); if(m<0 || args[m+1]!="haiku")Environment.Exit(5);   // 대화창에서 고른 모델이 Claude에 넘어간다
  int ef=Array.IndexOf(args,"--effort"); if(ef<0 || args[ef+1]!="high")Environment.Exit(6);   // 노력도 넘어간다 (연결 프로그램 2.8.0)
  Console.InputEncoding=new System.Text.UTF8Encoding(false);   // 실제 CLI처럼 UTF-8로 읽는다 (예전 연결 프로그램은 CP949로 보내 한글이 깨졌다)
  if(Console.ReadLine()!="질문 공백과 한글")Environment.Exit(4);
  Console.WriteLine("{\"type\":\"system\",\"subtype\":\"init\",\"mcp_servers\":[{\"name\":\"gailab\",\"status\":\"connected\"}]}");
  Console.WriteLine("{\"type\":\"result\",\"is_error\":false,\"result\":\"finished\"}");
} }
''',encoding='utf-8-sig')
    compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([str(compiler),'/nologo','/out:'+str(fake),str(source)],check=True,capture_output=True)
    job=c.post('/api/automation/jobs',json={'project':'자동화 검증','message':'질문 공백과 한글','engine':'claude','model':'haiku','effort':'high'}).json()
    process=subprocess.run([command,'--test-worker-once',credential,str(fake)],capture_output=True,timeout=25)
    assert process.returncode==0
    finished=c.get('/api/automation/jobs/'+job['id']).json()
    assert finished['status']=='done',finished
    assert finished['events'][-1]=={'t':'done','text':'finished','engine':'claude'}
    assert not list(Path(credential).parent.glob('jobs/*/prompt.txt'))
    # PC 대화창: 연결 키로 한 번 쓰는 입장 주소를 받는다
    url=subprocess.run([command,'--test-chat-url',credential],capture_output=True,encoding='utf-8',timeout=20).stdout.strip()
    assert '/chat/open?code=' in url
    opened=c.get(url[url.index('/chat/open'):],follow_redirects=False)
    assert opened.status_code==303 and opened.headers['location']=='/automation/?chat=solo'
    c.delete('/api/connections/'+str(data['codeId']))
    assert subprocess.run([command,'--test-worker-once',credential,str(fake)],capture_output=True,timeout=20).returncode==1


@pytest.mark.skipif(os.name!='nt',reason='Windows worker integration')
def test_claude_keep_login_goes_only_to_job_and_drops_on_401(installer,tmp_path):
    """연결 프로그램 2.11.0: 1년 로그인 토큰은 일봄 작업의 Claude 프로세스에만 환경 변수로 주고, 401이면 지우고 「다시 로그인」을 알린다."""
    exe,data,c=installer
    root=tmp_path/'keep PC'
    assert run_install(exe,root).returncode==0
    entry=json.loads((root/'Home/.claude.json').read_text())['mcpServers']['gailab-weekly-report']
    command=entry['command']; credential=entry['args'][1]
    headers={'Authorization':'Bearer '+data['codeToken']}
    token='sk-ant-oat01-'+'T'*40
    assert subprocess.run([command,'--test-keep-save',credential,'not-a-token'],timeout=20).returncode==2
    assert subprocess.run([command,'--test-keep-save',credential,token],timeout=20).returncode==0
    assert subprocess.run([command,'--test-keep-read',credential],timeout=20).returncode==0
    assert token.encode() not in (Path(credential).parent/'claude-keep.bin').read_bytes()   # 이 PC 사용자 키로 암호화돼 있다
    c.post('/automation/api/project/create',json={'name':'1년 로그인 시험'})
    c.post('/api/automation/worker/poll',json={'ready':True},headers=headers)
    compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    def fake(name,body):
        src=tmp_path/(name+'.cs'); out=tmp_path/(name+'.exe')
        src.write_text('using System; class F { static void Main(string[] a) { Console.ReadLine(); string t=Environment.GetEnvironmentVariable("CLAUDE_CODE_OAUTH_TOKEN")??"";'
                       'Console.WriteLine("{\\"type\\":\\"system\\",\\"subtype\\":\\"init\\",\\"mcp_servers\\":[{\\"name\\":\\"gailab\\",\\"status\\":\\"connected\\"}]}");'+body+' } }',encoding='utf-8-sig')
        subprocess.run([str(compiler),'/nologo','/out:'+str(out),str(src)],check=True,capture_output=True); return out
    ok=fake('keep_ok','Console.WriteLine(t=="'+token+'"?"{\\"type\\":\\"result\\",\\"is_error\\":false,\\"result\\":\\"keep\\"}":"{\\"type\\":\\"result\\",\\"is_error\\":true,\\"result\\":\\"no token\\"}");')
    job=c.post('/api/automation/jobs',json={'project':'1년 로그인 시험','message':'안녕','engine':'claude'}).json()
    assert subprocess.run([command,'--test-worker-once',credential,str(ok)],capture_output=True,timeout=25).returncode==0
    assert c.get('/api/automation/jobs/'+job['id']).json()['events'][-1]=={'t':'done','text':'keep','engine':'claude'}
    # 토큰이 취소·만료돼 401 이면: 파일을 지우고 「다시 로그인」 표시
    bad=fake('keep_401','Console.WriteLine("{\\"type\\":\\"result\\",\\"is_error\\":true,\\"api_error_status\\":401,\\"result\\":\\"Failed to authenticate. API Error: 401 OAuth access token is invalid.\\"}");')
    job=c.post('/api/automation/jobs',json={'project':'1년 로그인 시험','message':'안녕','engine':'claude'}).json()
    subprocess.run([command,'--test-worker-once',credential,str(bad)],capture_output=True,timeout=25)
    assert c.get('/api/automation/jobs/'+job['id']).json()['status']=='error'
    assert subprocess.run([command,'--test-keep-read',credential],timeout=20).returncode==1
    acc={x['key']:x for x in c.get('/api/chat-sessions/options').json()['engines']}['claude'].get('account') or {}
    assert acc.get('login_needed') is True
    # 다른 이유로 실패하면(답에 login 이라는 낱말이 있어도) 「다시 로그인」을 띄우지 않는다
    c.post('/api/ai-login',json={'engine':'claude'}); c.post('/api/automation/worker/poll',json={'ready':True,'account':{'claude':{'ready':True}}},headers=headers)
    other=fake('other_fail','Console.WriteLine("{\\"type\\":\\"result\\",\\"is_error\\":true,\\"result\\":\\"Login page design took too long (max turns)\\"}");')
    job=c.post('/api/automation/jobs',json={'project':'1년 로그인 시험','message':'안녕','engine':'claude'}).json()
    subprocess.run([command,'--test-worker-once',credential,str(other)],capture_output=True,timeout=25)
    acc={x['key']:x for x in c.get('/api/chat-sessions/options').json()['engines']}['claude'].get('account') or {}
    assert acc.get('login_needed') is False
