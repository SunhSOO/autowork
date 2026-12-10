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
using System.Windows.Forms;
using Microsoft.Win32;

partial class Setup {
    static string GoogleLogin(Dictionary<string,object> payload) {
        var listener=new TcpListener(IPAddress.Loopback,0); listener.Start();
        try {
            int port=((IPEndPoint)listener.LocalEndpoint).Port;
            var auth=Obj(Api(S(payload,"url"),S(payload,"token"),"/api/automation/google/start",new {port=port}));
            Uri url=new Uri(S(auth,"url"));
            if(url.Scheme!="https" || url.Host!="accounts.google.com")throw new Exception("Google 로그인 주소가 올바르지 않아요.");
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
                    string html="<html><meta charset='utf-8'><body>"+(valid?"로그인을 확인하고 있어요. 연결 프로그램 창에서 결과를 확인하세요.":"로그인을 확인하지 못했어요. Google 로그인 창에서 다시 진행하세요.")+"</body></html>";
                    byte[] bytes=Utf8.GetBytes(html),header=Utf8.GetBytes("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: "+bytes.Length+"\r\nConnection: close\r\n\r\n");
                    stream.Write(header,0,header.Length);stream.Write(bytes,0,bytes.Length);stream.Flush();
                    if(valid) return S(Obj(Api(S(payload,"url"),S(payload,"token"),"/api/automation/google/finish",new {state=state,code=code})),"message");
                }
            }
            throw new Exception("Google 로그인 대기 시간이 초과됐어요. 웹에서 새 연결 프로그램을 받아 주세요.");
        } finally { listener.Stop(); }
    }
    static string WorkerKey { get { string test=Environment.GetEnvironmentVariable("GAILAB_TEST_WORKER_KEY"); return "Local\\"+(String.IsNullOrEmpty(test) ? "GailabAutomation-"+WindowsIdentity.GetCurrent().User.Value : test); } }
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
                if(!held) throw new Exception("기존 업무자동화 연결이 응답하지 않아요. 잠시 후 다시 설치해 주세요.");
                stop.Reset(); mutex.ReleaseMutex();
            }
        }
        using(var run=Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run"))
            run.SetValue("GailabAutomation",Quote(exe)+" --worker "+Quote(credential));
        Process.Start(new ProcessStartInfo(exe,"--worker "+Quote(credential)) {
            UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden
        });
    }
    // ---- 에이전트가 쓰는 AI: Claude Code · Codex · Gemini (직원이 에이전트마다 고른다) ----
    // npm 으로 설치한 Codex·Gemini 는 .cmd 껍데기라, 인자를 cmd 가 다시 해석하지 않도록 node 로 실제 스크립트를 직접 실행한다.
    class Engine { public string Exe; public string[] Prefix=new string[0]; public bool Ready; public string Note=""; public string Plan=""; public string Expires=""; public bool Keep; public Dictionary<string,string> Env=new Dictionary<string,string>(); }
    // 그 AI를 실행할 명령. Env(예: 1년 로그인 토큰)는 이 프로세스에만 준다.
    static ProcessStartInfo Command(Engine e,IEnumerable<string> args) {
        var info=Command(e.Exe,e.Prefix.Concat(args)); foreach(var kv in e.Env) info.EnvironmentVariables[kv.Key]=kv.Value; return info;
    }
    static string FindNode() {
        var choices=new List<string>();
        foreach(var dir in (Environment.GetEnvironmentVariable("PATH")??"").Split(Path.PathSeparator))
            if(!String.IsNullOrWhiteSpace(dir)) choices.Add(Path.Combine(dir.Trim('"'),"node.exe"));
        choices.Add(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),@"nodejs\node.exe"));
        return choices.FirstOrDefault(File.Exists);
    }
    static Engine NodeEngine(string package,string script) {
        string node=FindNode(), path=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),"npm","node_modules",package,script);
        return node!=null && File.Exists(path) ? new Engine{Exe=node,Prefix=new[]{path}} : null;
    }
    static int RunQuiet(Engine e,string[] args,int ms) {
        try {
            using(var p=Process.Start(Command(e,args))) {
                p.StandardInput.Close(); var o=p.StandardOutput.ReadToEndAsync(); var x=p.StandardError.ReadToEndAsync();
                if(!p.WaitForExit(ms)) { p.Kill(); return -1; }
                return p.ExitCode;
            }
        } catch { return -1; }
    }
    // 경로 목록(PATH)과 자주 쓰는 설치 위치에서 실행 파일을 찾는다.
    static string Which(params string[] names) {
        var dirs=(Environment.GetEnvironmentVariable("PATH")??"").Split(Path.PathSeparator).ToList();
        dirs.AddRange((Environment.GetEnvironmentVariable("PATH",EnvironmentVariableTarget.User)??"").Split(Path.PathSeparator));
        string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        dirs.Add(Path.Combine(local,@"Microsoft\WinGet\Links")); dirs.Add(Path.Combine(local,@"Microsoft\WindowsApps"));
        foreach(var dir in dirs.Where(d=>!String.IsNullOrWhiteSpace(d)).Select(d=>d.Trim().Trim('"')).Distinct(StringComparer.OrdinalIgnoreCase))
            foreach(var name in names) { try { string p=Path.Combine(dir,name); if(File.Exists(p)) return p; } catch { } }
        return null;
    }
    // Claude Code: 공식 설치(~/.local/bin/claude.exe) → PATH·WinGet의 claude.exe → npm 전역(claude.cmd의 실제 cli.js) → 예전 로컬 설치 → 편집기 확장(VS Code·Cursor·Windsurf).
    static Engine ClaudeEngine() {
        string home=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var exe=new[]{Path.Combine(home,@".local\bin\claude.exe"),Which("claude.exe"),Path.Combine(home,@".claude\local\claude.exe")}.FirstOrDefault(p=>p!=null && File.Exists(p));
        if(exe!=null) return new Engine{Exe=exe,Note=exe};
        var npm=NodeEngine(@"@anthropic-ai\claude-code","cli.js");
        if(npm!=null) { npm.Note="npm "+npm.Prefix[0]; return npm; }
        string node=FindNode(), localCli=Path.Combine(home,@".claude\local\node_modules\@anthropic-ai\claude-code\cli.js");
        if(node!=null && File.Exists(localCli)) return new Engine{Exe=node,Prefix=new[]{localCli},Note=localCli};
        foreach(var root in new[]{@".vscode\extensions",@".vscode-insiders\extensions",@".cursor\extensions",@".windsurf\extensions"}.Select(r=>Path.Combine(home,r)).Where(Directory.Exists))
            foreach(var ext in Directory.GetDirectories(root,"anthropic.claude-code-*").OrderByDescending(Directory.GetLastWriteTimeUtc)) {
                string p=Path.Combine(ext,@"resources\native-binary\claude.exe"); if(File.Exists(p)) return new Engine{Exe=p,Note=p};
            }
        return null;
    }
    // Codex: npm 전역(@openai/codex) → PATH·WinGet·앱 실행 별칭의 codex.exe.
    static Engine CodexEngine() {
        var npm=NodeEngine(@"@openai\codex",@"bin\codex.js");
        if(npm!=null) { npm.Note="npm "+npm.Prefix[0]; return npm; }
        string exe=Which("codex.exe");
        return exe!=null ? new Engine{Exe=exe,Note=exe} : null;
    }
    static string Output(Engine e,string[] args,int ms,out int code) {
        code=-1;
        try {
            using(var p=Process.Start(Command(e,args))) {
                p.StandardInput.Close(); var o=p.StandardOutput.ReadToEndAsync(); var x=p.StandardError.ReadToEndAsync();
                if(!p.WaitForExit(ms)) { try { p.Kill(); } catch { } return ""; }
                code=p.ExitCode; return (o.Result??"")+(x.Result??"");
            }
        } catch(Exception ex) { return ex.Message; }
    }
    // Ready와 Note(서버에 알리는 이유: 찾은 곳 또는 안 되는 까닭)를 채운다. 직원 관리·대화창 안내에 그대로 보인다.
    static Dictionary<string,Engine> Engines() { return Engines(null); }
    // keep: 이 PC에 저장한 Claude 1년 로그인(KeepRead). 있으면 일봄 작업의 Claude는 그 토큰으로 돈다.
    static Dictionary<string,Engine> Engines(Dictionary<string,object> keep) {
        var all=new Dictionary<string,Engine>();
        string home=Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var claude=ClaudeEngine();
        if(claude==null) claude=new Engine{Note="Claude Code를 찾지 못했어요. 연결 프로그램을 다시 받아 실행하면 설치돼요."};
        else {
            string where=claude.Note; int code; string text=Output(claude,new[]{"auth","status","--json"},12000,out code);
            Dictionary<string,object> status=null; try { status=Read(text.Substring(Math.Max(0,text.IndexOf('{')))); } catch { }
            if(status!=null && status.ContainsKey("loggedIn")) {
                claude.Ready=Convert.ToBoolean(status["loggedIn"]);
                claude.Plan=status.ContainsKey("planTier")?S(status,"planTier"):(status.ContainsKey("subscriptionType")?S(status,"subscriptionType"):"");
                claude.Expires=status.ContainsKey("loginExpiresAt")?S(status,"loginExpiresAt"):"";
                claude.Note=claude.Ready ? "준비됨: "+where : "Claude Code 로그인이 필요해요. 연결 프로그램의 「AI 로그인」이나 명령 프롬프트의 claude auth login 으로 로그인하세요. ("+where+")";
            } else {
                // 예전 Claude Code는 auth status가 없다 → 로그인 정보 파일이나 API 키가 있으면 쓴다.
                bool creds=File.Exists(Path.Combine(home,@".claude\.credentials.json")) || !String.IsNullOrEmpty(Environment.GetEnvironmentVariable("ANTHROPIC_API_KEY"));
                claude.Ready=creds;
                claude.Note=creds ? "준비됨(예전 버전, 로그인 정보 있음): "+where : "Claude Code 로그인 상태를 확인하지 못했어요. claude update 후 claude를 실행해 로그인하세요. ("+where+")";
            }
            if(keep!=null) {   // 1년 로그인: 일반 로그인(30일마다 갱신·다른 창과 갱신이 엇갈리면 풀림)과 따로, 일봄 작업에만 쓴다
                claude.Env["CLAUDE_CODE_OAUTH_TOKEN"]=S(keep,"token"); claude.Keep=true; claude.Ready=true;
                DateTime made; claude.Expires=DateTime.TryParse(S(keep,"created"),null,System.Globalization.DateTimeStyles.RoundtripKind,out made) ? made.ToUniversalTime().AddDays(365).ToString("yyyy-MM-ddTHH:mm:ssZ") : "";
                claude.Note="준비됨(1년 로그인): "+where;
            }
        }
        all["claude"]=claude;
        var codex=CodexEngine();
        if(codex==null) codex=new Engine{Note=File.Exists(Path.Combine(home,@".codex\models_cache.json")) ? "Codex 앱은 있지만 대화에 쓸 Codex CLI가 없어요. 연결 프로그램을 다시 받아 실행하면 설치돼요." : "Codex CLI를 찾지 못했어요. 연결 프로그램을 다시 받아 실행하면 설치돼요."};
        else {
            string where=codex.Note; int code; Output(codex,new[]{"login","status"},15000,out code);
            codex.Ready=code==0;
            codex.Plan=CodexPlan(home);
            codex.Note=codex.Ready ? "준비됨: "+where : "Codex 로그인이 필요해요. 연결 프로그램의 「AI 로그인」이나 명령 프롬프트의 codex login 으로 로그인하세요. ("+where+")";
        }
        all["codex"]=codex;
        // 개인 Google 계정 로그인은 Gemini CLI 에서 더 이상 받지 않는다 → API 키나 회사(Vertex) 설정이 있어야 쓸 수 있다.
        var gemini=NodeEngine(@"@google\gemini-cli",@"bundle\gemini.js");
        if(gemini!=null) {
            gemini.Ready=new[]{"GEMINI_API_KEY","GOOGLE_API_KEY","GOOGLE_GENAI_USE_VERTEXAI"}.Any(k=>!String.IsNullOrEmpty(Environment.GetEnvironmentVariable(k)) || !String.IsNullOrEmpty(Environment.GetEnvironmentVariable(k,EnvironmentVariableTarget.User)));
            gemini.Note=gemini.Ready ? "준비됨" : "Gemini는 API 키(GEMINI_API_KEY)가 있어야 해요.";
        }
        all["gemini"]=gemini ?? new Engine{Note="Gemini CLI 없음"};
        return all;
    }
    // ~/.codex/auth.json 의 id_token(JWT) 가운데 부분에서 chatgpt_plan_type 만 읽는다. 토큰 자체는 읽기만 하고 어디에도 보내지 않는다.
    static string CodexPlan(string home) {
        try {
            string file=Path.Combine(home,@".codex\auth.json"); if(!File.Exists(file)) return "";
            var auth=Read(File.ReadAllText(file,Utf8)); var tokens=auth.ContainsKey("tokens")?auth["tokens"] as Dictionary<string,object>:null;
            if(tokens==null || !tokens.ContainsKey("id_token")) return "";
            var parts=S(tokens,"id_token").Split('.'); if(parts.Length<2) return "";
            string p=parts[1].Replace('-','+').Replace('_','/'); while(p.Length%4!=0) p+="=";
            var claims=Read(Utf8.GetString(Convert.FromBase64String(p)));
            var openai=claims.ContainsKey("https://api.openai.com/auth")?claims["https://api.openai.com/auth"] as Dictionary<string,object>:null;
            return openai!=null && openai.ContainsKey("chatgpt_plan_type")?S(openai,"chatgpt_plan_type"):"";
        } catch { return ""; }
    }
    // 이번 Codex 실행이 남긴 세션 기록(~/.codex/sessions)에서 마지막 사용량(rate_limits)만 읽는다.
    static Dictionary<string,object> CodexUsage(DateTime since) {
        try {
            string dir=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),@".codex\sessions"); if(!Directory.Exists(dir)) return null;
            var file=new DirectoryInfo(dir).GetFiles("rollout-*.jsonl",SearchOption.AllDirectories).Where(x=>x.LastWriteTimeUtc>=since.AddSeconds(-5)).OrderByDescending(x=>x.LastWriteTimeUtc).FirstOrDefault();
            if(file==null || file.Length>50000000) return null;
            Dictionary<string,object> got=null;
            foreach(var line in File.ReadLines(file.FullName,Utf8)) {
                if(line.IndexOf("\"rate_limits\"",StringComparison.Ordinal)<0) continue;
                try { var e=Read(line); var p=e.ContainsKey("payload")?e["payload"] as Dictionary<string,object>:e; if(p!=null && p.ContainsKey("rate_limits") && p["rate_limits"] is Dictionary<string,object>) got=(Dictionary<string,object>)p["rate_limits"]; } catch { }
            }
            return got;
        } catch { return null; }
    }
    // 로그인이 풀려서 실패한 것 같으면 서버에 알려 대화창에 「다시 로그인」 단추가 뜨게 한다.
    // 예전에는 "login"·"oauth" 같은 낱말만 있어도 로그인이 풀렸다고 봐서, 다른 이유로 실패해도 「다시 로그인」이 떴다 → 인증 실패 문구만 본다.
    static readonly string[] LoginSigns={"error: 401","status 401","401 unauthorized","unauthorized","failed to authenticate","oauth access token","oauth token has expired","token has expired","access token could not be refreshed",
        "refresh token","refresh_token","invalid_grant","not logged in","please run /login","run /login","invalid api key","sign in again","log in again","login again","logged out"};
    static bool LooksLikeLogin(string text) {
        string t=(text??"").ToLowerInvariant();
        return LoginSigns.Any(x=>t.Contains(x));
    }
    // ---- Claude Code 1년 로그인(claude setup-token) ----
    // 일반 로그인은 30일 안에 갱신하지 않거나, 같은 계정을 쓰는 다른 Claude 창과 갱신이 엇갈리면 풀린다.
    // setup-token 은 Claude 구독 계정으로 1년짜리 토큰을 만든다. 이 PC 사용자만 풀 수 있게(DPAPI) 연결 정보 옆에 두고,
    // 일봄 작업의 Claude 프로세스에만 환경 변수로 준다(직원이 쓰는 Claude Code 창에는 영향 없음). 서버로 보내지 않는다.
    static string KeepFile(string credential) { return Path.Combine(Path.GetDirectoryName(credential),"claude-keep.bin"); }
    static Dictionary<string,object> KeepRead(string credential) {
        try {
            string f=KeepFile(credential); if(!File.Exists(f)) return null;
            var d=Read(Utf8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(f),null,DataProtectionScope.CurrentUser)));
            return d.ContainsKey("token") && !String.IsNullOrEmpty(S(d,"token")) ? d : null;
        } catch { return null; }
    }
    static void KeepSave(string credential,string token) {
        var data=Utf8.GetBytes(Json.Serialize(new Dictionary<string,object>{{"token",token},{"created",DateTime.UtcNow.ToString("o")}}));
        File.WriteAllBytes(KeepFile(credential),ProtectedData.Protect(data,null,DataProtectionScope.CurrentUser));
    }
    static void KeepDrop(string credential) { try { File.Delete(KeepFile(credential)); } catch { } }
    static readonly System.Text.RegularExpressions.Regex KeepShape=new System.Text.RegularExpressions.Regex(@"^sk-ant-oat[0-9]{2}-[A-Za-z0-9_-]{20,}$");
    // 토큰으로 아주 짧게 한 번 물어 진짜 쓸 수 있는지 본다(잘못 붙여 넣으면 401). 돌려주는 값: null=됨, 아니면 안 되는 까닭.
    static string KeepCheck(Engine claude,string token) {
        var e=new Engine{Exe=claude.Exe,Prefix=claude.Prefix}; e.Env["CLAUDE_CODE_OAUTH_TOKEN"]=token;
        try {
            var info=Command(e,new[]{"-p","--output-format","json","--model","haiku","--tools","","--strict-mcp-config","--disable-slash-commands"});
            info.WorkingDirectory=Path.GetTempPath();
            using(var p=Process.Start(info)) {
                var o=p.StandardOutput.ReadToEndAsync(); var x=p.StandardError.ReadToEndAsync(); WriteInput(p,"Reply with OK only.");
                if(!p.WaitForExit(90000)) { try { p.Kill(); } catch { } return "확인 시간이 지났어요. 인터넷 연결을 확인하세요."; }
                string text=o.Result??""; Dictionary<string,object> r=null; try { r=Read(text.Substring(Math.Max(0,text.IndexOf('{')))); } catch { }
                if(r!=null && !(r.ContainsKey("is_error") && Convert.ToBoolean(r["is_error"]))) return null;
                string why=(r!=null && r.ContainsKey("result")?S(r,"result"):"")+" "+(x.Result??"");
                return LooksLikeLogin(why) ? "붙여 넣은 값으로 로그인되지 않았어요. 창에 나온 sk-ant-oat01- 로 시작하는 값 전체를 다시 복사해 주세요." : "확인하지 못했어요: "+why.Trim();
            }
        } catch(Exception ex) { return "확인하지 못했어요: "+ex.Message; }
    }
    // setup-token 창(브라우저에서 승인 → 창에 토큰이 나온다)을 열고, 그 값을 붙여 넣는 작은 창을 띄운다. 끝나면 true.
    static bool KeepLogin(Engine claude,string credential) {
        if(claude==null || claude.Exe==null) { MessageBox.Show("이 PC에서 Claude Code를 찾지 못했어요. 연결 프로그램을 다시 받아 실행하세요.",ChatTitle); return false; }
        string cmd=String.Join(" ",new[]{claude.Exe}.Concat(claude.Prefix).Concat(new[]{"setup-token"}).Select(Quote));
        string script="/c title Claude Code 1년 로그인 & echo 브라우저가 열리면 회사에서 쓰는 Claude 계정으로 승인하세요. & echo 승인하면 이 창에 sk-ant-oat01- 로 시작하는 값이 나와요. 그 값을 끌어 선택해 복사(Ctrl+C)한 뒤 「Claude 1년 로그인」 창에 붙여 넣으세요. & echo. & "+cmd+" & echo. & echo 붙여 넣었으면 이 창을 닫아도 돼요. & pause";
        Process console=null;
        try { console=Process.Start(new ProcessStartInfo("cmd.exe",script){UseShellExecute=true}); } catch { }
        try {
            while(true) {
                string token=AskKeepToken(); if(token==null) return false;
                string why=KeepCheck(claude,token);
                if(why==null) {
                    KeepSave(credential,token);
                    MessageBox.Show("됐어요. 일봄 작업의 Claude는 "+DateTime.Now.AddDays(365).ToString("yyyy-MM-dd")+"까지 다시 로그인하지 않아도 돼요.\r\n(내가 쓰는 Claude Code 창의 로그인은 그대로예요.)",ChatTitle);
                    return true;
                }
                if(MessageBox.Show(why+"\r\n\r\n다시 붙여 넣을까요?",ChatTitle,MessageBoxButtons.RetryCancel,MessageBoxIcon.Warning)!=DialogResult.Retry) return false;
            }
        } finally { try { if(console!=null && !console.HasExited) console.CloseMainWindow(); } catch { } }
    }
    static string AskKeepToken() {
        string got=null;
        var ui=new Thread(()=>{
            using(var f=new Form{Text="Claude 1년 로그인",Width=560,Height=230,FormBorderStyle=FormBorderStyle.FixedDialog,MaximizeBox=false,MinimizeBox=false,StartPosition=FormStartPosition.CenterScreen,TopMost=true,Font=new System.Drawing.Font("Malgun Gothic",9.5f)}) {
                var label=new Label{Left=16,Top=14,Width=510,Height=64,Text="검은 창에 나온 sk-ant-oat01- 로 시작하는 값을 붙여 넣으세요(Ctrl+V).\r\n이 값은 이 PC에만 암호화해 두고 일봄 작업에만 써요. 회사 서버나 다른 곳에 보내지 않아요."};
                var box=new TextBox{Left=16,Top=84,Width=510,UseSystemPasswordChar=true};
                var ok=new Button{Text="확인",Left=346,Top=126,Width=86,DialogResult=DialogResult.OK}; var no=new Button{Text="취소",Left=440,Top=126,Width=86,DialogResult=DialogResult.Cancel};
                var warn=new Label{Left=16,Top=128,Width=320,Height=40,ForeColor=System.Drawing.Color.Firebrick};
                f.Controls.AddRange(new Control[]{label,box,ok,no,warn}); f.AcceptButton=ok; f.CancelButton=no;
                f.FormClosing+=(s,e)=>{
                    if(f.DialogResult!=DialogResult.OK) return;
                    string v=System.Text.RegularExpressions.Regex.Replace(box.Text??"",@"\s","");   // 창 너비에서 줄이 나뉘어 복사돼도 붙인다
                    if(!KeepShape.IsMatch(v)) { warn.Text="sk-ant-oat01- 로 시작하는 값 전체를 붙여 넣어 주세요."; e.Cancel=true; return; }
                    got=v;
                };
                f.ShowDialog();
            }
        });
        ui.SetApartmentState(ApartmentState.STA); ui.Start(); ui.Join();
        return got;
    }
    static string Toml(string s) {
        var b=new StringBuilder("\"");
        foreach(char c in s) {
            if(c=='\\') b.Append("\\\\"); else if(c=='"') b.Append("\\\""); else if(c=='\n') b.Append("\\n"); else if(c=='\r') b.Append("\\r"); else if(c=='\t') b.Append("\\t");
            else if(c<0x20) b.Append("\\u"+((int)c).ToString("x4")); else b.Append(c);
        }
        return b.Append('"').ToString();
    }
    // 요청은 UTF-8로 보낸다. 창 없는 프로그램의 기본 입력 인코딩은 Windows 코드 페이지(CP949)라, 그대로 쓰면 한글 요청이 깨져 AI에게 간다.
    static void WriteInput(Process proc,string text) {
        var bytes=Utf8.GetBytes(text??"");
        proc.StandardInput.BaseStream.Write(bytes,0,bytes.Length); proc.StandardInput.BaseStream.Flush(); proc.StandardInput.Close();
    }
    static Dictionary<string,object> Credential(string path) {
        return Read(Utf8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(path),null,DataProtectionScope.CurrentUser)));
    }
    // 이 PC의 Codex가 받아 둔 모델 목록(~/.codex/models_cache.json 중 목록에 보이는 것). 대화창의 모델 고르기에 쓴다.
    static Dictionary<string,object> PcModels() {
        var all=new Dictionary<string,object>();
        try {
            string cache=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),@".codex\models_cache.json");
            if(!File.Exists(cache) || new FileInfo(cache).Length>5000000) return all;
            var data=Read(File.ReadAllText(cache,Utf8)); var list=data.ContainsKey("models")?data["models"] as object[]:null;
            if(list==null) return all;
            var codex=new List<object>();
            foreach(var raw in list) {
                var m=raw as Dictionary<string,object>; if(m==null || !m.ContainsKey("slug")) continue;
                if(m.ContainsKey("visibility") && S(m,"visibility")!="list") continue;
                codex.Add(new Dictionary<string,object>{{"slug",S(m,"slug")},{"name",m.ContainsKey("display_name")?S(m,"display_name"):S(m,"slug")}});
                if(codex.Count>=30) break;
            }
            if(codex.Count>0) all["codex"]=codex;
        } catch { }
        return all;
    }
    static object WorkerApi(Dictionary<string,object> config,string route,object body) {
        return Api(S(config,"url"),S(config,"token"),"/api/automation/worker/"+route,body);
    }
    static int Worker(string credential) {
        // next: 연결 잠금을 놓은 뒤 할 일. "update"=방금 바꿔 끼운 새 exe에 넘겨주기, "revert"=되돌린 이전 exe 띄우기 (Updater.cs)
        string next=null;
        using(var mutex=new Mutex(false,WorkerKey)) {
            bool held=false; try { held=mutex.WaitOne(0); } catch(AbandonedMutexException) { held=true; }
            if(!held) return 0;
            if(!WorkerTest) StartChatTray(credential);   // 알림 영역 아이콘·Ctrl+Alt+B 대화창 (ChatWindow.cs)
            UpdateSweep(credential);
            DateTime lastJob=DateTime.MinValue, unconfirmed=UpdatePending(credential) ? DateTime.UtcNow : DateTime.MaxValue;
            try {
                using(var stop=new EventWaitHandle(false,EventResetMode.ManualReset,WorkerKey+"-stop")) {
                    DateTime checkedAt=DateTime.MinValue, pendingAt=DateTime.MinValue; var engines=new Dictionary<string,Engine>(); bool ready=false, pendingFailed=false; var models=new Dictionary<string,object>();
                    while(!stop.WaitOne(0)) {
                        // 새 버전으로 뜬 뒤 10분이 지나도록 서버 확인에 한 번도 성공하지 못했고 이전 버전은 서버에 닿는다 → 새 버전 고장으로 보고 되돌린다.
                        if(unconfirmed!=DateTime.MaxValue && (DateTime.UtcNow-unconfirmed).TotalSeconds>=UpdateSeconds("CONFIRM",600)) {
                            unconfirmed=DateTime.UtcNow;
                            try {
                                if(UpdateOldReaches(credential)) {
                                    string failed=Text(ReadJsonFile(UpdateFile(credential,"update.json")),"version");
                                    if(UpdateRevert(credential)) { UpdateFailed(credential,failed,"새 버전이 서버에 연결하지 못해 이전 버전으로 되돌렸어요."); next="revert"; break; }
                                }
                            } catch { }
                        }
                        try {
                            // 설치 때 Claude Desktop이 켜져 있어 미룬 Desktop 연결을, Desktop이 꺼진 틈에 대신 등록한다(로그인 직후 Desktop보다 먼저 쓰도록 맨 앞에서).
                            if((DateTime.UtcNow-pendingAt).TotalSeconds>=15) { pendingAt=DateTime.UtcNow; DesktopPendingTick(credential,engines,ref pendingFailed); }
                            if((DateTime.UtcNow-checkedAt).TotalSeconds>60) { engines=Engines(KeepRead(credential)); ready=engines.Values.Any(x=>x.Ready); models=PcModels(); checkedAt=DateTime.UtcNow; }
                            var config=Credential(credential);
                            // 서버는 이 PC에서 준비된 AI(engines)에 맞는 일만 넘겨준다.
                            var account=engines.ToDictionary(x=>x.Key,x=>(object)new Dictionary<string,object>{{"plan",x.Value.Plan??""},{"expires",x.Value.Expires??""},{"ready",x.Value.Ready},{"keep",x.Value.Keep}});
                            var reply=Obj(WorkerApi(config,"poll",new { ready=ready,engines=engines.ToDictionary(x=>x.Key,x=>(object)x.Value.Ready),models=models,notes=engines.ToDictionary(x=>x.Key,x=>(object)(x.Value.Note??"")),account=account }));
                            if(reply.ContainsKey("login") && reply["login"]!=null) {
                                lastJob=DateTime.UtcNow;   // 로그인 창이 떠 있는 동안에는 새 버전으로 바꾸지 않는다
                                string which=Convert.ToString(reply["login"]); Engine le; engines.TryGetValue(which=="claude-keep"?"claude":which,out le);
                                if(which=="claude-keep") { var ce=le; new Thread(()=>{ KeepLogin(ce,credential); }){IsBackground=true}.Start(); checkedAt=DateTime.MinValue; le=null; }
                                if(le!=null && le.Exe!=null) { var title=which=="codex"?"Codex 다시 로그인":"Claude Code 다시 로그인"; var largs=which=="codex"?new[]{"login"}:new[]{"auth","login"};
                                    new Thread(()=>{ LoginWindow(le,title,largs); }){IsBackground=true}.Start(); checkedAt=DateTime.MinValue; }
                            }
                            try { UpdateReport(config,credential); if(!File.Exists(UpdateFile(credential,"update.json"))) unconfirmed=DateTime.MaxValue; } catch { }
                            if(reply["job"]!=null) { RunJob(config,credential,engines,Obj(reply["job"]),stop); lastJob=DateTime.UtcNow; }
                            // 새 버전 안내: 일을 마친 지 10분이 지나 한가할 때만 바꾼다(대화하는 중간에 끊기지 않게).
                            else if(reply.ContainsKey("update") && reply["update"]!=null && unconfirmed==DateTime.MaxValue && (DateTime.UtcNow-lastJob).TotalSeconds>=UpdateSeconds("IDLE",600)) {
                                if(TryUpdate(config,credential,Obj(reply["update"]))) { next="update"; break; }
                            }
                        } catch { /* Retry on network loss; never write credentials or prompt text to a log. */ }
                        if(stop.WaitOne(5000)) break;
                    }
                }
            } finally { StopChatTray(); mutex.ReleaseMutex(); }
        }
        if(next=="update") return UpdateHandOver(credential);
        if(next=="revert") { try { UpdateSpawn(credential); } catch { } }
        return 0;
    }
    // 결과(등록·실패)는 관리자가 직원 관리에서 보도록 서버에 알린다. 실패는 이 연결이 켜져 있는 동안 한 번만 알린다.
    static void DesktopPendingTick(string credential,Dictionary<string,Engine> engines,ref bool failed) {
        string said=null; bool ok=true;
        try { said=ApplyPendingDesktop(credential,null); }
        catch(Exception ex) { if(failed) return; failed=true; ok=false; said="미뤄 둔 Claude Desktop 연결을 등록하지 못했어요: "+ex.Message; }
        if(String.IsNullOrEmpty(said)) return;
        try { var config=Credential(credential); Report(S(config,"url"),S(config,"token"),"desktop",ok,said,engines); } catch { }
    }
    // Isolated integration hook: one poll, caller-supplied fake CLI, no registry/startup changes.
    static int WorkerOnce(string credential,string cli,string kind="claude") {
        try {
            var config=Credential(credential);
            var one=new Engine{Exe=cli,Ready=true}; var keep=kind=="claude"?KeepRead(credential):null;
            if(keep!=null) { one.Env["CLAUDE_CODE_OAUTH_TOKEN"]=S(keep,"token"); one.Keep=true; }
            var engines=new Dictionary<string,Engine>{{kind,one}};
            var reply=Obj(WorkerApi(config,"poll",new {ready=true,engines=new Dictionary<string,object>{{kind,true}}}));
            if(reply["job"]!=null) using(var stop=new EventWaitHandle(false,EventResetMode.ManualReset))
                RunJob(config,credential,engines,Obj(reply["job"]),stop);
            return 0;
        } catch { return 1; }
    }
    static void RunJob(Dictionary<string,object> config,string credential,Dictionary<string,Engine> engines,Dictionary<string,object> job,EventWaitHandle stop) {
        string id=S(job,"id"), sid=S(job,"session");
        string kind=job.ContainsKey("engine") && job["engine"]!=null ? S(job,"engine") : "claude";
        Action<object> emit=e=>WorkerApi(config,"event",new {id=id,@event=e});
        string root=Path.Combine(Path.GetDirectoryName(credential),"jobs",Guid.NewGuid().ToString("N"));
        PrivateDir(root);
        var made=new List<string>();   // 이 요청에 만든 파일만 지운다 (폴더째 지우는 일은 하지 않는다)
        Process proc=null;
        try {
            emit(new {t="session",id=sid});
            Engine engine; engines.TryGetValue(kind,out engine);
            string name=kind=="codex"?"Codex":kind=="gemini"?"Gemini":"Claude Code";
            if(engine==null || engine.Exe==null || !engine.Ready)
                throw new Exception("이 PC에서 "+name+"를 쓸 수 없어요. "+(kind=="gemini"?"Gemini는 API 키(GEMINI_API_KEY)나 회사 Google Cloud 설정이 필요해요.":name+" 설치와 로그인을 확인하세요."));
            string projectKey;
            using(var hash=SHA256.Create()) projectKey=BitConverter.ToString(hash.ComputeHash(Utf8.GetBytes(S(job,"project")))).Replace("-","");
            string workspace=Path.Combine(Path.GetDirectoryName(credential),"workspace",projectKey);
            PrivateDir(workspace);
            string self=Assembly.GetExecutingAssembly().Location;
            var mcpArgs=new[]{"--automation-mcp",credential,id};
            Func<IEnumerable<string>,string,ProcessStartInfo> start=(args,dir)=>{ var s=Command(engine,args); s.WorkingDirectory=dir; return s; };
            DateTime began=DateTime.UtcNow;
            Func<string> readLine=()=>{
                var line=proc.StandardOutput.ReadLineAsync();
                while(!line.Wait(500)) if(stop.WaitOne(0) || (DateTime.UtcNow-began).TotalSeconds>600) throw new Exception("PC 연결이 중지되었거나 응답 시간이 초과됐어요.");
                return line.Result;
            };
            var text=new StringBuilder(); DateTime sent=DateTime.UtcNow;
            Action flush=()=>{ if(text.Length>0){ emit(new {t="text",v=text.ToString()}); text.Clear(); sent=DateTime.UtcNow; } };
            string result;
            // 대화창에서 고른 모델(서버가 허용 목록으로 확인한 값). 비어 있으면 그 AI의 기본 모델.
            string model=job.ContainsKey("model")?S(job,"model"):"";
            if(!System.Text.RegularExpressions.Regex.IsMatch(model??"","^[A-Za-z0-9._-]{1,60}$")) model="";
            // 노력(생각 깊이): Claude Code --effort, Codex model_reasoning_effort. 서버가 허용 목록으로 확인한 값.
            string effort=job.ContainsKey("effort")?S(job,"effort"):"";
            if(!System.Text.RegularExpressions.Regex.IsMatch(effort??"","^[a-z]{1,10}$")) effort="";
            if(kind=="codex") {
                // Codex: 내 설정(다른 MCP 서버 등)은 읽지 않고, 셸·브라우저·화면 조작 도구를 끄고, 업무 도구(gailab)만 붙인다.
                // 업무 도구는 미리 승인한다(승인 정책 never 에서는 승인 없는 도구 호출이 거부된다). 어떤 도구를 쓸 수 있는지는 서버가 에이전트 권한으로 정한다.
                string last=Path.Combine(root,"last.txt"); made.Add(last);
                var args=new List<string>{"exec","--json","--skip-git-repo-check","--ignore-user-config","--sandbox","read-only",
                    "--disable","shell_tool","--disable","apps","--disable","browser_use","--disable","computer_use",
                    "-c","approval_policy=\"never\"","-c","web_search=\"disabled\"",
                    "-c","mcp_servers.gailab.command="+Toml(self),"-c","mcp_servers.gailab.default_tools_approval_mode=\"approve\"","-c","mcp_servers.gailab.args=["+String.Join(",",mcpArgs.Select(Toml))+"]",
                    "-c","developer_instructions="+Toml(S(job,"system_prompt")),"-o",last,"-"};
                if(model!="") args.InsertRange(1,new[]{"-m",model});
                if(effort!="") args.InsertRange(1,new[]{"-c","model_reasoning_effort="+Toml(effort)});
                proc=Process.Start(start(args,workspace)); var errors=proc.StandardError.ReadToEndAsync();
                WriteInput(proc,S(job,"message"));
                bool finished=false; string failure=null; string line;
                while((line=readLine())!=null) {
                    Dictionary<string,object> e; try { e=Read(line); } catch { continue; }
                    string type=e.ContainsKey("type")?S(e,"type"):"";
                    var item=e.ContainsKey("item")?e["item"] as Dictionary<string,object>:null;
                    string itemType=item!=null && item.ContainsKey("type")?S(item,"type"):"";
                    if(type=="item.started" && itemType=="mcp_tool_call") emit(new {t="tool",name=item.ContainsKey("tool")?S(item,"tool"):"",label="프로젝트 기록 확인"});
                    if(type=="item.completed" && itemType=="agent_message" && item.ContainsKey("text")) { text.Append(S(item,"text")).Append("\n\n"); flush(); }
                    if(type=="turn.completed") finished=true;
                    if(type=="turn.failed" || type=="error") failure=e.ContainsKey("message")?S(e,"message"):"Codex 작업이 실패했어요.";
                }
                if(!proc.WaitForExit(5000)) throw new Exception("Codex 응답을 마무리하지 못했어요.");
                var usage=CodexUsage(began); if(usage!=null) emit(new {t="usage",engine="codex",v=usage});
                if(failure!=null || !finished || proc.ExitCode!=0) {
                    if(LooksLikeLogin((failure??"")+" "+(errors.IsCompleted?errors.Result:""))) emit(new {t="login",engine="codex"});
                    throw new Exception("Codex 작업을 완료하지 못했어요. Codex 로그인(codex login)과 사용량을 확인하세요.");
                }
                result=File.Exists(last)?File.ReadAllText(last,Utf8):"";
            } else if(kind=="gemini") {
                // Gemini: 이 요청만의 폴더에 설정(.gemini/settings.json)과 지침(GEMINI.md)을 두고 실행한다.
                // 기본 도구는 허용 목록을 없는 이름 하나로 막고, 제외 목록에도 넣고, 자동 승인을 하지 않는다. 업무 도구(gailab)만 신뢰한다.
                string dir=Path.Combine(root,".gemini"); Directory.CreateDirectory(dir);
                string settings=Path.Combine(dir,"settings.json"), memo=Path.Combine(root,"GEMINI.md"); made.Add(settings); made.Add(memo);
                File.WriteAllText(settings,Json.Serialize(new Dictionary<string,object>{
                    {"mcpServers",new Dictionary<string,object>{{"gailab",new Dictionary<string,object>{{"command",self},{"args",mcpArgs},{"trust",true}}}}},
                    {"tools",new Dictionary<string,object>{{"core",new[]{"__gailab_none__"}},{"exclude",new[]{"run_shell_command","write_file","replace","read_file","read_many_files","list_directory","glob","search_file_content","grep_search","web_fetch","google_web_search","save_memory","write_todos"}}}}}),Utf8);
                File.WriteAllText(memo,S(job,"system_prompt"),Utf8);
                var args=new List<string>{"--skip-trust","--allowed-mcp-server-names","gailab","-o","stream-json","-p","위 지침에 따라 아래 요청을 처리해."};
                if(model!="") args.InsertRange(0,new[]{"-m",model});
                var info=start(args,root);
                foreach(var k in new[]{"GEMINI_API_KEY","GOOGLE_API_KEY","GOOGLE_GENAI_USE_VERTEXAI","GOOGLE_CLOUD_PROJECT","GOOGLE_CLOUD_LOCATION"}) {
                    string v=Environment.GetEnvironmentVariable(k,EnvironmentVariableTarget.User);
                    if(!String.IsNullOrEmpty(v) && String.IsNullOrEmpty(info.EnvironmentVariables[k])) info.EnvironmentVariables[k]=v;
                }
                proc=Process.Start(info); var errors=proc.StandardError.ReadToEndAsync();
                WriteInput(proc,S(job,"message"));
                var answer=new StringBuilder(); string status=null; string line;
                while((line=readLine())!=null) {
                    Dictionary<string,object> e; try { e=Read(line); } catch { continue; }
                    string type=e.ContainsKey("type")?S(e,"type"):"";
                    if(type=="message" && e.ContainsKey("role") && S(e,"role")=="assistant" && e.ContainsKey("content")) {
                        string part=S(e,"content"); answer.Append(part); text.Append(part);
                        if((DateTime.UtcNow-sent).TotalMilliseconds>400) flush();
                    }
                    if(type=="tool_use") emit(new {t="tool",name=e.ContainsKey("tool_name")?S(e,"tool_name"):"",label="프로젝트 기록 확인"});
                    if(type=="result") status=e.ContainsKey("status")?S(e,"status"):"success";
                    if(type=="error") throw new Exception("Gemini 오류: "+(e.ContainsKey("message")?S(e,"message"):"알 수 없음"));
                }
                flush();
                if(!proc.WaitForExit(5000)) throw new Exception("Gemini 응답을 마무리하지 못했어요.");
                if(status!="success" || proc.ExitCode!=0) throw new Exception("Gemini 작업을 완료하지 못했어요. Gemini API 키(GEMINI_API_KEY)와 사용량을 확인하세요.");
                result=answer.ToString();
            } else {
                string conf=Path.Combine(root,"mcp.json"), prompt=Path.Combine(root,"prompt.txt"); made.Add(conf); made.Add(prompt);
                File.WriteAllText(conf,Json.Serialize(new {mcpServers=new {gailab=new {command=self,args=mcpArgs}}}),Utf8);
                File.WriteAllText(prompt,S(job,"system_prompt"),Utf8);
                var args=new List<string>{"-p","--output-format","stream-json","--verbose","--include-partial-messages","--mcp-config",conf,"--strict-mcp-config","--tools","","--allowedTools","mcp__gailab","--disable-slash-commands",Convert.ToBoolean(job["resume"])?"--resume":"--session-id",sid,"--append-system-prompt-file",prompt};
                if(model!="") args.AddRange(new[]{"--model",model});
                if(effort!="") args.AddRange(new[]{"--effort",effort});
                proc=Process.Start(start(args,workspace)); var errors=proc.StandardError.ReadToEndAsync();
                WriteInput(proc,S(job,"message"));
                Dictionary<string,object> final=null; bool connected=false; string line;
                while((line=readLine())!=null) {
                    Dictionary<string,object> e; try { e=Read(line); } catch { continue; }
                    string type=e.ContainsKey("type")?S(e,"type"):"";
                    if(type=="system" && e.ContainsKey("subtype") && S(e,"subtype")=="init") {
                        var servers=e.ContainsKey("mcp_servers")? e["mcp_servers"] as object[] : null;
                        connected=servers!=null && servers.Any(s=>S(Obj(s),"name")=="gailab" && S(Obj(s),"status")=="connected");
                        if(!connected) throw new Exception("업무 도구에 연결하지 못했어요. 최신 연결 프로그램으로 다시 연결하세요.");
                    }
                    if(type=="stream_event") {
                        var ev=Obj(e["event"]);
                        if(S(ev,"type")=="content_block_delta" && ev.ContainsKey("delta")) {
                            var delta=Obj(ev["delta"]); if(S(delta,"type")=="text_delta") text.Append(S(delta,"text"));
                        }
                        if(S(ev,"type")=="content_block_start" && ev.ContainsKey("content_block")) {
                            var block=Obj(ev["content_block"]); if(S(block,"type")=="tool_use") emit(new {t="tool",name=S(block,"name"),label="프로젝트 기록 확인"});
                        }
                        if(text.Length>0 && (DateTime.UtcNow-sent).TotalMilliseconds>400) flush();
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
                    if(type=="rate_limit_event" && e.ContainsKey("rate_limit_info")) emit(new {t="usage",engine="claude",v=e["rate_limit_info"]});
                    if(type=="result") final=e;
                }
                flush();
                if(!proc.WaitForExit(5000))throw new Exception("Claude 응답을 마무리하지 못했어요.");
                if(!connected || final==null || (final.ContainsKey("is_error") && Convert.ToBoolean(final["is_error"])) || proc.ExitCode!=0) {
                    string why=(final!=null && final.ContainsKey("result")?S(final,"result"):"")+" "+(final!=null && final.ContainsKey("api_error_status")?S(final,"api_error_status"):"")+" "+(errors.IsCompleted?errors.Result:"");
                    bool authFail=(final!=null && final.ContainsKey("api_error_status") && S(final,"api_error_status")=="401") || LooksLikeLogin(why);
                    if(authFail && engine.Keep) { KeepDrop(credential); engine.Keep=false; engine.Env.Remove("CLAUDE_CODE_OAUTH_TOKEN"); }   // 1년 로그인이 취소·만료됐으면 지우고 일반 로그인으로 돌아간다
                    if(authFail) emit(new {t="login",engine="claude"});
                    throw new Exception("Claude 작업을 완료하지 못했어요. Claude Code 로그인 상태를 확인한 뒤 새 대화로 다시 시도하세요.");
                }
                result=final.ContainsKey("result")?S(final,"result"):"";
            }
            flush();
            emit(new {t="done",text=result,engine=kind});
        } catch(Exception ex) {
            try { emit(new {t="error",v=ex.Message}); } catch { }
        } finally {
            if(proc!=null) { try { if(!proc.HasExited)proc.Kill(); } catch {} proc.Dispose(); }
            foreach(var f in made) if(File.Exists(f)) File.Delete(f);
            string gem=Path.Combine(root,".gemini"); if(Directory.Exists(gem) && !Directory.EnumerateFileSystemEntries(gem).Any())Directory.Delete(gem);
            if(Directory.Exists(root) && !Directory.EnumerateFileSystemEntries(root).Any())Directory.Delete(root);
        }
    }
}
