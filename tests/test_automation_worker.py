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
