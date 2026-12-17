"""에이전트마다 고르는 AI (Claude·Codex·Gemini): 서버는 그 AI가 준비된 PC에만 일을 넘기고, 연결 프로그램은 AI마다 맞는 CLI로 처리한다."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from test_app import env, client
from test_agents import pc
from test_windows_setup import installer, run_install


def test_each_agent_picks_its_ai_and_work_goes_only_to_a_pc_that_has_it(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': 'AI 선택'})
    team = e.post('/api/agents/teams', json={'preset': '일정', 'engine': 'codex'}).json()['teams'][0]
    assert {m['engine'] for m in team['agents']} == {'codex'}
    checker, recorder = team['agents']
    assert e.put(f"/api/agents/members/{recorder['id']}", json={'engine': 'gemini'}).json()['teams'][0]['agents'][1]['engine'] == 'gemini'
    assert e.put(f"/api/agents/members/{recorder['id']}", json={'engine': 'gpt'}).status_code == 422
    first = e.get('/api/agents').json()
    assert [x['key'] for x in first['engines']] == ['claude', 'codex', 'gemini'] and first['pc_engines'] == {'claude': False, 'codex': False, 'gemini': False}
    codex_task = e.post('/api/agents/tasks', json={'agent_id': checker['id'], 'project': 'AI 선택', 'request': '위험 점검'}).json()
    gemini_task = e.post('/api/agents/tasks', json={'agent_id': recorder['id'], 'project': 'AI 선택', 'request': '메모 남기기'}).json()
    assert codex_task['engine'] == 'codex' and gemini_task['engine'] == 'gemini'
    w = pc(app, e)
    # Codex가 준비된 PC는 Codex 일을 Codex로 가져간다
    job = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True, 'gemini': False}}).json()['job']
    assert job['engine'] == 'codex' and job['message'] == '위험 점검'
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': '끝', 'engine': 'codex'}})
    assert e.get('/api/agents').json()['pc_engines'] == {'claude': True, 'codex': True, 'gemini': False}
    # 3.4.0: 켜진 PC 어디에도 Gemini가 없으면 기다리지 않고 이 PC의 AI(Claude 먼저)가 대신 처리한다(server/agent_routing.py)
    job = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True, 'gemini': False}}).json()['job']
    assert job['engine'] == 'claude' and job['message'] == '메모 남기기' and job['model'] == ''
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': '끝'}})
    assert e.get(f"/api/agents/tasks/{gemini_task['id']}").json()['ran_engine'] == 'claude'
    # 예전 연결 프로그램(AI 목록을 안 보냄)은 Claude만 있는 PC로 본다 → Gemini 일도 Claude로 대신
    e.post('/api/agents/tasks', json={'agent_id': recorder['id'], 'project': 'AI 선택', 'request': '다시'})
    job = w.post('/api/automation/worker/poll', json={'ready': True}).json()['job']
    assert job['engine'] == 'claude' and job['message'] == '다시'
    # Gemini가 준비된 PC는 Gemini 일을 Gemini로
    w.post('/api/automation/worker/event', json={'id': job['id'], 'event': {'t': 'done', 'text': '끝'}})
    e.post('/api/agents/tasks', json={'agent_id': recorder['id'], 'project': 'AI 선택', 'request': '세 번째'})
    job = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': False, 'codex': False, 'gemini': True}}).json()['job']
    assert job['engine'] == 'gemini' and job['message'] == '세 번째'


def test_lead_ai_decides_the_chat_and_must_be_ready_on_the_pc(env):
    app, a, e, *_ = env
    e.post('/automation/api/project/create', json={'name': '대표 AI'})
    w = pc(app, e)
    w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': False, 'gemini': False}})
    assert e.put('/api/agents/lead', json={'name': '대표', 'engine': 'codex'}).json()['lead']['engine'] == 'codex'
    refused = e.post('/api/automation/jobs', json={'project': '대표 AI', 'message': '안녕'})
    assert refused.status_code == 409 and 'Codex' in refused.json()['detail']
    w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True, 'gemini': False}})
    chat = e.post('/api/automation/jobs', json={'project': '대표 AI', 'message': '안녕'}).json()
    job = w.post('/api/automation/worker/poll', json={'ready': True, 'engines': {'claude': True, 'codex': True, 'gemini': False}}).json()['job']
    assert job['id'] == chat['id'] and job['engine'] == 'codex' and job['resume'] == 0
    # 이름만 고쳐도 AI는 그대로
    assert e.put('/api/agents/lead', json={'name': '대표2'}).json()['lead']['engine'] == 'codex'


FAKE = r'''
using System; using System.IO; using System.Linq;
class Fake { static void Main(string[] args) {
  Console.OutputEncoding=new System.Text.UTF8Encoding(false); Console.InputEncoding=new System.Text.UTF8Encoding(false);   // 실제 CLI(node)처럼 UTF-8
  string all=String.Join("\n",args); string input=Console.In.ReadToEnd();
  File.WriteAllText(Environment.GetEnvironmentVariable("FAKE_LOG"),all+"\n---\n"+input+"\n---\n"+Directory.GetCurrentDirectory());
  if(args.Contains("exec")) {   // Codex
    int o=Array.IndexOf(args,"-o"); File.WriteAllText(args[o+1],"코덱스 결론");
    Console.WriteLine("{\"type\":\"thread.started\"}");
    Console.WriteLine("{\"type\":\"item.started\",\"item\":{\"type\":\"mcp_tool_call\",\"server\":\"gailab\",\"tool\":\"list_tasks\"}}");
    Console.WriteLine("{\"type\":\"item.completed\",\"item\":{\"type\":\"agent_message\",\"text\":\"코덱스 결론\"}}");
    Console.WriteLine("{\"type\":\"turn.completed\"}");
  } else {   // Gemini
    string settings=File.ReadAllText(Path.Combine(".gemini","settings.json")); string memo=File.ReadAllText("GEMINI.md");
    File.AppendAllText(Environment.GetEnvironmentVariable("FAKE_LOG"),"\n---\n"+settings+"\n---\n"+memo);
    Console.WriteLine("{\"type\":\"init\",\"session_id\":\"s\"}");
    Console.WriteLine("{\"type\":\"tool_use\",\"tool_name\":\"list_tasks\"}");
    Console.WriteLine("{\"type\":\"message\",\"role\":\"assistant\",\"content\":\"제미나이 \",\"delta\":true}");
    Console.WriteLine("{\"type\":\"message\",\"role\":\"assistant\",\"content\":\"결론\",\"delta\":true}");
    Console.WriteLine("{\"type\":\"result\",\"status\":\"success\"}");
  }
} }
'''


@pytest.mark.skipif(os.name != 'nt', reason='Windows worker integration')
def test_worker_codex_and_gemini(installer, tmp_path, monkeypatch):
    exe, data, c = installer
    root = tmp_path / 'PC'
    assert run_install(exe, root).returncode == 0
    entry = json.loads((root / 'Home/.claude.json').read_text())['mcpServers']['gailab-weekly-report']
    command, credential = entry['command'], entry['args'][1]
    headers = {'Authorization': 'Bearer ' + data['codeToken']}
    c.post('/automation/api/project/create', json={'name': 'AI 실행'})
    team = c.post('/api/agents/teams', json={'name': 'AI팀'}).json()['teams'][0]
    for name, engine in (('코덱스', 'codex'), ('제미나이', 'gemini')):
        c.post('/api/agents/members', json={'team_id': team['id'], 'name': name, 'role': name + ' 역할', 'engine': engine})
    agents = {a['name']: a for a in c.get('/api/agents').json()['teams'][0]['agents']}
    source = tmp_path / 'Fake.cs'; fake = tmp_path / 'Fake AI.exe'; source.write_text(FAKE, encoding='utf-8-sig')
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([str(compiler), '/nologo', '/out:' + str(fake), str(source)], check=True, capture_output=True)
    for name, engine, answer in (('코덱스', 'codex', '코덱스 결론'), ('제미나이', 'gemini', '제미나이 결론')):
        task = c.post('/api/agents/tasks', json={'agent_id': agents[name]['id'], 'project': 'AI 실행', 'request': f'{name} 요청 "따옴표"'}).json()
        log = tmp_path / f'{engine}.log'
        run = subprocess.run([command, '--test-worker-once', credential, str(fake), engine], capture_output=True, timeout=40, env={**os.environ, 'FAKE_LOG': str(log)})
        assert run.returncode == 0
        done = c.get(f"/api/agents/tasks/{task['id']}").json()
        assert done['status'] == 'done' and done['result'] == answer, done
        text = log.read_text(encoding='utf-8')
        assert f'{name} 요청 "따옴표"' in text   # 요청은 명령줄이 아니라 표준 입력으로
        if engine == 'codex':
            for flag in ('--ignore-user-config', 'read-only', 'shell_tool', 'browser_use', 'computer_use', 'approval_policy="never"', 'mcp_servers.gailab.command=', 'default_tools_approval_mode="approve"', '--automation-mcp', 'developer_instructions='):
                assert flag in text, flag
            assert "팀원 에이전트 '코덱스'" in text   # 역할 지침이 developer_instructions 로 들어간다
        else:
            settings = json.loads(text.split('\n---\n')[3])
            assert settings['mcpServers']['gailab']['trust'] is True and settings['mcpServers']['gailab']['args'][0] == '--automation-mcp'
            assert settings['tools']['core'] == ['__gailab_none__'] and 'run_shell_command' in settings['tools']['exclude']
            assert "팀원 에이전트 '제미나이'" in text.split('\n---\n')[4] and '--yolo' not in text and '--allowed-mcp-server-names' in text
        # 이 요청을 위해 만든 파일은 남기지 않는다
        assert not [p for p in Path(credential).parent.glob('jobs/**/*') if p.is_file()]
