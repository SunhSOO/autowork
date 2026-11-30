using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Net;
using System.Net.Sockets;
using System.Web;
using Microsoft.Win32;

partial class Setup {
    static string GoogleLogin(Dictionary<string,object> payload) {
        var listener=new TcpListener(IPAddress.Loopback,0); listener.Start();
        try {
            int port=((IPEndPoint)listener.LocalEndpoint).Port;
            var auth=Obj(Api(S(payload,"url"),S(payload,"token"),"/api/automation/google/start",new {port=port}));
            Uri url=new Uri(S(auth,"url"));
            if(url.Scheme!="https" || url.Host!="accounts.google.com")throw new Exception("Google 로그인 주소가 올바르지 않습니다.");
            Process.Start(new ProcessStartInfo(url.AbsoluteUri){UseShellExecute=true});
            DateTime until=DateTime.UtcNow.AddMinutes(10);
            while(DateTime.UtcNow<until) {
                var pending=listener.AcceptTcpClientAsync();
                if(!pending.Wait((int)Math.Max(1,(until-DateTime.UtcNow).TotalMilliseconds)))break;
                using(var client=pending.Result) using(var stream=client.GetStream()) {
                    stream.ReadTimeout=5000;
                    var reader=new StreamReader(stream,Utf8,false,1024,true);
                    string line=reader.ReadLine();
                    string target=(line??"").Split(' ').ElementAtOrDefault(1)??"/";
                    var query=HttpUtility.ParseQueryString(new Uri("http://127.0.0.1"+target).Query);
                    string state=query["state"],code=query["code"];
                    bool valid=state==S(auth,"state") && !String.IsNullOrEmpty(code);
                    string html="<html><meta charset='utf-8'><body>"+(valid?"로그인을 확인하고 있습니다. 연결 프로그램 창에서 결과를 확인하세요.":"로그인을 확인하지 못했습니다. Google 로그인 창에서 다시 진행하세요.")+"</body></html>";
                    byte[] bytes=Utf8.GetBytes(html),header=Utf8.GetBytes("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: "+bytes.Length+"\r\nConnection: close\r\n\r\n");
                    stream.Write(header,0,header.Length);stream.Write(bytes,0,bytes.Length);stream.Flush();
                    if(valid) return S(Obj(Api(S(payload,"url"),S(payload,"token"),"/api/automation/google/finish",new {state=state,code=code})),"message");
                }
            }
            throw new Exception("Google 로그인 대기 시간이 초과되었습니다. 웹에서 새 연결 프로그램을 받아 주세요.");
        } finally { listener.Stop(); }
    }
    static string WorkerKey { get { return "Local\\GailabAutomation-"+WindowsIdentity.GetCurrent().User.Value; } }
    static string Quote(string s) { return "\""+System.Text.RegularExpressions.Regex.Replace(s,@"(\\*)\""", "$1$1\\\"").TrimEnd('\\')+new string('\\',s.Reverse().TakeWhile(c=>c=='\\').Count()*2)+"\""; }
    static ProcessStartInfo Command(string exe,IEnumerable<string> args) {
        var info=new ProcessStartInfo(exe,String.Join(" ",args.Select(Quote))) {
            UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=Utf8,StandardErrorEncoding=Utf8
        };
        info.EnvironmentVariables.Remove("CLAUDECODE");
        info.EnvironmentVariables.Remove("CLAUDE_CODE_ENTRYPOINT");
        return info;
    }
    static void StartWorker(string exe,string credential) {
        using(var stop=new EventWaitHandle(false,EventResetMode.ManualReset,WorkerKey+"-stop")) {
            stop.Set();
            using(var mutex=new Mutex(false,WorkerKey)) {
                bool held=false;
                try { held=mutex.WaitOne(20000); } catch(AbandonedMutexException) { held=true; }
                if(!held) throw new Exception("기존 업무자동화 연결이 응답하지 않습니다. 잠시 후 다시 설치해 주세요.");
                stop.Reset(); mutex.ReleaseMutex();
            }
        }
        using(var run=Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run"))
            run.SetValue("GailabAutomation",Quote(exe)+" --worker "+Quote(credential));
        Process.Start(new ProcessStartInfo(exe,"--worker "+Quote(credential)) {
            UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden
        });
    }
    static string FindClaude() {
        string home=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var choices=new List<string>{Path.Combine(home,@".local\bin\claude.exe")};
        foreach(var dir in (Environment.GetEnvironmentVariable("PATH")??"").Split(Path.PathSeparator))
            if(!String.IsNullOrWhiteSpace(dir)) choices.Add(Path.Combine(dir.Trim('"'),"claude.exe"));
        foreach(var root in new[]{Path.Combine(home,@".vscode\extensions"),Path.Combine(home,@".vscode-insiders\extensions")})
            if(Directory.Exists(root)) foreach(var ext in Directory.GetDirectories(root,"anthropic.claude-code-*").OrderByDescending(Directory.GetLastWriteTimeUtc))
                choices.Add(Path.Combine(ext,@"resources\native-binary\claude.exe"));
        return choices.FirstOrDefault(File.Exists);
    }
    static bool LoggedIn(string cli) {
        if(cli==null) return false;
        try {
            using(var p=Process.Start(Command(cli,new[]{"auth","status","--json"}))) {
                var output=p.StandardOutput.ReadToEndAsync(); var error=p.StandardError.ReadToEndAsync();
                if(!p.WaitForExit(10000)) { p.Kill(); return false; }
                var status=Read(output.Result);
                return p.ExitCode==0 && status.ContainsKey("loggedIn") && Convert.ToBoolean(status["loggedIn"]);
            }
        } catch { return false; }
    }
    static Dictionary<string,object> Credential(string path) {
        return Read(Utf8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(path),null,DataProtectionScope.CurrentUser)));
    }
    static object WorkerApi(Dictionary<string,object> config,string route,object body) {
        return Api(S(config,"url"),S(config,"token"),"/api/automation/worker/"+route,body);
    }
    static int Worker(string credential) {
        using(var mutex=new Mutex(false,WorkerKey)) {
            bool held=false; try { held=mutex.WaitOne(0); } catch(AbandonedMutexException) { held=true; }
            if(!held) return 0;
            try {
                using(var stop=new EventWaitHandle(false,EventResetMode.ManualReset,WorkerKey+"-stop")) {
                    DateTime checkedAt=DateTime.MinValue; string cli=null; bool ready=false;
                    while(!stop.WaitOne(0)) {
                        try {
                            if((DateTime.UtcNow-checkedAt).TotalSeconds>60) { cli=FindClaude(); ready=LoggedIn(cli); checkedAt=DateTime.UtcNow; }
                            var config=Credential(credential);
                            var reply=Obj(WorkerApi(config,"poll",new { ready=ready }));
                            if(reply["job"]!=null) RunJob(config,credential,cli,Obj(reply["job"]),stop);
                        } catch { /* Retry on network loss; never write credentials or prompt text to a log. */ }
                        if(stop.WaitOne(5000)) break;
                    }
                }
            } finally { mutex.ReleaseMutex(); }
        }
        return 0;
    }
    // Isolated integration hook: one poll, caller-supplied fake CLI, no registry/startup changes.
    static int WorkerOnce(string credential,string cli) {
        try {
            var config=Credential(credential);
            var reply=Obj(WorkerApi(config,"poll",new {ready=true}));
            if(reply["job"]!=null) using(var stop=new EventWaitHandle(false,EventResetMode.ManualReset))
                RunJob(config,credential,cli,Obj(reply["job"]),stop);
            return 0;
        } catch { return 1; }
    }
    static void RunJob(Dictionary<string,object> config,string credential,string cli,Dictionary<string,object> job,EventWaitHandle stop) {
        string id=S(job,"id"), sid=S(job,"session");
        Action<object> emit=e=>WorkerApi(config,"event",new {id=id,@event=e});
        string root=Path.Combine(Path.GetDirectoryName(credential),"jobs",Guid.NewGuid().ToString("N"));
        PrivateDir(root);
        string conf=Path.Combine(root,"mcp.json"), prompt=Path.Combine(root,"prompt.txt");
        File.WriteAllText(conf,Json.Serialize(new {mcpServers=new {gailab=new {command=Assembly.GetExecutingAssembly().Location,args=new[]{"--automation-mcp",credential,id}}}}),Utf8);
        File.WriteAllText(prompt,S(job,"system_prompt"),Utf8);
        var args=new List<string>{"-p","--output-format","stream-json","--verbose","--include-partial-messages","--mcp-config",conf,"--strict-mcp-config","--tools","","--allowedTools","mcp__gailab","--disable-slash-commands",Convert.ToBoolean(job["resume"])?"--resume":"--session-id",sid,"--append-system-prompt-file",prompt};
        Process proc=null;
        try {
            emit(new {t="session",id=sid});
            string projectKey;
            using(var hash=SHA256.Create()) projectKey=BitConverter.ToString(hash.ComputeHash(Utf8.GetBytes(S(job,"project")))).Replace("-","");
            string workspace=Path.Combine(Path.GetDirectoryName(credential),"workspace",projectKey);
            PrivateDir(workspace);
            var start=Command(cli,args); start.WorkingDirectory=workspace;
            proc=Process.Start(start); var errors=proc.StandardError.ReadToEndAsync();
            proc.StandardInput.Write(S(job,"message")); proc.StandardInput.Close();
            DateTime began=DateTime.UtcNow;
            Dictionary<string,object> final=null; bool connected=false;
            var text=new StringBuilder(); DateTime sent=DateTime.UtcNow;
            while(true) {
                var line=proc.StandardOutput.ReadLineAsync();
                while(!line.Wait(500)) {
                    if(stop.WaitOne(0) || (DateTime.UtcNow-began).TotalSeconds>600) throw new Exception("PC 연결이 중지되었거나 응답 시간이 초과되었습니다.");
                }
                if(line.Result==null) break;
                Dictionary<string,object> e; try { e=Read(line.Result); } catch { continue; }
                string type=e.ContainsKey("type")?S(e,"type"):"";
                if(type=="system" && e.ContainsKey("subtype") && S(e,"subtype")=="init") {
                    var servers=e.ContainsKey("mcp_servers")? e["mcp_servers"] as object[] : null;
                    connected=servers!=null && servers.Any(s=>S(Obj(s),"name")=="gailab" && S(Obj(s),"status")=="connected");
                    if(!connected) throw new Exception("업무 도구에 연결하지 못했습니다. 최신 연결 프로그램으로 다시 연결하세요.");
                }
                if(type=="stream_event") {
                    var ev=Obj(e["event"]);
                    if(S(ev,"type")=="content_block_delta" && ev.ContainsKey("delta")) {
                        var delta=Obj(ev["delta"]); if(S(delta,"type")=="text_delta") text.Append(S(delta,"text"));
                    }
                    if(S(ev,"type")=="content_block_start" && ev.ContainsKey("content_block")) {
                        var block=Obj(ev["content_block"]); if(S(block,"type")=="tool_use") emit(new {t="tool",name=S(block,"name"),label="프로젝트 기록 확인"});
                    }
                    if(text.Length>0 && (DateTime.UtcNow-sent).TotalMilliseconds>400) { emit(new {t="text",v=text.ToString()});text.Clear();sent=DateTime.UtcNow; }
                }
                if(type=="user" && e.ContainsKey("message")) {
                    var message=Obj(e["message"]); var blocks=message.ContainsKey("content")?message["content"] as object[]:null;
                    if(blocks!=null) foreach(var raw in blocks) {
                        var block=raw as Dictionary<string,object>;
                        if(block==null || !block.ContainsKey("content"))continue;
                        var parts=block["content"] as object[];
                        string value=parts==null?Convert.ToString(block["content"]):String.Join("",parts.OfType<Dictionary<string,object>>().Where(p=>p.ContainsKey("text")).Select(p=>S(p,"text")));
                        try { var proposal=Read(value); if(proposal.ContainsKey("status") && S(proposal,"status")=="ready" && proposal.ContainsKey("action"))emit(new {t="action",v=proposal}); } catch { }
                    }
                }
                if(type=="result") final=e;
            }
            if(text.Length>0)emit(new {t="text",v=text.ToString()});
            if(!proc.WaitForExit(5000))throw new Exception("Claude 응답을 마무리하지 못했습니다.");
            if(!connected || final==null || (final.ContainsKey("is_error") && Convert.ToBoolean(final["is_error"])) || proc.ExitCode!=0)
                throw new Exception("Claude 작업을 완료하지 못했습니다. Claude Code 로그인 상태를 확인한 뒤 새 대화로 다시 시도하세요.");
            emit(new {t="done",text=final.ContainsKey("result")?S(final,"result"):""});
        } catch(Exception ex) {
            try { emit(new {t="error",v=ex.Message}); } catch { }
        } finally {
            if(proc!=null) { try { if(!proc.HasExited)proc.Kill(); } catch {} proc.Dispose(); }
            // Delete only the two files created for this request, no recursive shell deletion.
            if(File.Exists(conf))File.Delete(conf); if(File.Exists(prompt))File.Delete(prompt);
            if(Directory.Exists(root) && !Directory.EnumerateFileSystemEntries(root).Any())Directory.Delete(root);
        }
    }
}
