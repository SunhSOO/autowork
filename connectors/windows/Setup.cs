using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using System.Drawing;
using System.Diagnostics;

// Windows .NET Framework 4.8: the same executable installs and serves stdio MCP.
// No elevation or global PATH changes. 2.9.0부터 대화에 쓰는 Claude Code·Codex CLI가 없으면 공식 설치(사용자 폴더)로 설치한다.
partial class Setup {
    static JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };   // 여러 파일(합계 40MB)을 한 번에 보낼 수 있어야 한다
    static UTF8Encoding Utf8 = new UTF8Encoding(false);
    const string Marker = "GAILABSETUP1", ServerName = "gailab-weekly-report";
    // 서버가 예전 연결 프로그램을 알아보고 다시 설치하라고 안내할 수 있게 요청마다 이 버전을 보낸다 (server/setup_packages.py CONNECTOR_VERSION).
    const string Version = "2.13.0";
    static Dictionary<string,object> Obj(object o) { return (Dictionary<string,object>)o; }
    static Dictionary<string,object> Read(string s) { return Obj(Json.DeserializeObject(s)); }
    static string S(Dictionary<string,object> o,string k) { return Convert.ToString(o[k]); }
    static byte[] Self() { return File.ReadAllBytes(Assembly.GetExecutingAssembly().Location); }
    static Dictionary<string,object> Payload(byte[] bytes, out int baseLength) {
        int end=bytes.Length-Marker.Length-4;
        if(end<1 || Utf8.GetString(bytes,bytes.Length-Marker.Length,Marker.Length)!=Marker) throw new Exception("웹페이지에서 본인 전용 연결 프로그램을 다시 다운로드해 주세요.");
        int length=BitConverter.ToInt32(bytes,end);
        if(length<1 || length>65536 || length>end) throw new Exception("연결 파일이 손상됐어요. 다시 다운로드해 주세요.");
        baseLength=end-length;
        return Read(Utf8.GetString(bytes,baseLength,length));
    }
    static object Call(string url,string token,string tool,object args) {
        return Api(url,token,"/api/mcp/"+tool,args);
    }
    static object Api(string url,string token,string route,object args,int timeout=15000) {
        Uri uri;
        if(!Uri.TryCreate(url,UriKind.Absolute,out uri) || (uri.Scheme!="http" && uri.Scheme!="https") || uri.UserInfo!="" || uri.Query!="" || uri.Fragment!="") throw new Exception("서버 주소가 올바르지 않아요.");
        var req=(HttpWebRequest)WebRequest.Create(new Uri(uri,route));
        req.Method="POST"; req.AllowAutoRedirect=false; req.Timeout=timeout; req.ReadWriteTimeout=timeout;
        req.ContentType="application/json"; req.Headers["Authorization"]="Bearer "+token; req.Headers["X-Gailab-Connector"]=Version;
        byte[] body=Utf8.GetBytes(Json.Serialize(args)); req.ContentLength=body.Length;
        try {
            using(var stream=req.GetRequestStream()) stream.Write(body,0,body.Length);
            using(var res=(HttpWebResponse)req.GetResponse()) {
                if((int)res.StatusCode!=200) throw new Exception("서버 응답을 확인할 수 없어요.");
                using(var reader=new StreamReader(res.GetResponseStream(),Utf8)) return Json.DeserializeObject(reader.ReadToEnd());
            }
        } catch(WebException ex) {
            var response=ex.Response as HttpWebResponse;
            int code=response==null ? 0 : (int)response.StatusCode;
            string detail=null;
            if(response!=null) {
                try {
                    using(var reader=new StreamReader(response.GetResponseStream(),Utf8)) {
                        char[] buffer=new char[8192]; int count=reader.ReadBlock(buffer,0,buffer.Length);
                        var error=Read(new string(buffer,0,count)); object value;
                        if(error.TryGetValue("detail",out value) && value is string) detail=(string)value;
                    }
                } catch { /* Non-JSON proxy errors are summarized by status below. */ }
                finally { response.Dispose(); }
            }
            if(code>=400 && code<500 && !String.IsNullOrWhiteSpace(detail))
                throw new Exception("HTTP "+code+" · "+detail.Replace(token,"[연결 키]")+(code==404 && route.EndsWith("/get_writing_request") ? " 웹에서 로그인한 보고 계정과 whoami 결과를 비교하세요. 계정이 다르면 본인 계정으로 연결 프로그램을 다시 받고 Claude를 완전히 종료한 뒤 설치·재실행해 주세요." : ""));
            if(code==401) throw new Exception("연결 키가 만료되었거나 해제됐어요. 웹에서 프로그램을 다시 받아 실행해 주세요.");
            if(code==403) throw new Exception("이 작업을 실행할 권한이 없어요.");
            if(code!=0) throw new Exception("보고 서버가 HTTP "+code+" 오류를 반환했어요. 관리자에게 오류 코드와 작업 내용을 알려 주세요.");
            throw new Exception("보고 서버에 연결하지 못했어요. 회사 네트워크와 서버 실행 상태를 확인해 주세요.");
        }
    }
    static void PrivateDir(string path) {
        Directory.CreateDirectory(path);
        var acl=new DirectorySecurity(); acl.SetAccessRuleProtection(true,false);
        foreach(var sid in new[]{WindowsIdentity.GetCurrent().User,new SecurityIdentifier(WellKnownSidType.LocalSystemSid,null)})
            acl.AddAccessRule(new FileSystemAccessRule(sid,FileSystemRights.FullControl,InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit,PropagationFlags.None,AccessControlType.Allow));
        new DirectoryInfo(path).SetAccessControl(acl);
    }
    class ConfigEdit {
        public string PathName, Original, Updated, Backup, OldCredential;
        public bool Existed;
    }
    static ConfigEdit Prepare(string path,string command,string credential,string ownedDir) {
        var edit=new ConfigEdit { PathName=path, Existed=File.Exists(path) };
        edit.Original=edit.Existed ? File.ReadAllText(path,Utf8) : null;
        Dictionary<string,object> config;
        try { config=edit.Existed ? Read(edit.Original) : new Dictionary<string,object>(); }
        catch { throw new Exception("기존 설정 파일 형식을 확인해 주세요. 변경하지 않았어요: "+path); }
        object raw;
        var servers=config.TryGetValue("mcpServers",out raw) ? raw as Dictionary<string,object> : new Dictionary<string,object>();
        if(servers==null) throw new Exception("기존 mcpServers 설정 형식이 올바르지 않아요: "+path);
        if(servers.TryGetValue(ServerName,out raw)) {
            var old=raw as Dictionary<string,object>;
            string oldCommand=old!=null && old.ContainsKey("command") ? S(old,"command") : "";
            if(!oldCommand.StartsWith(ownedDir+System.IO.Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))
                throw new Exception("같은 이름의 기존 연결이 있어 덮어쓰지 않았어요: "+ServerName);
            // 바꿔 끼우는 이전 연결의 키 파일. 설치가 끝나면 서버에서 그 연결을 해제한다.
            object oldArgs; var list=old.TryGetValue("args",out oldArgs) ? oldArgs as object[] : null;
            if(list!=null && list.Length==2 && Convert.ToString(list[0])=="--mcp") edit.OldCredential=Convert.ToString(list[1]);
        }
        servers[ServerName]=new { command=command, args=new[]{"--mcp",credential} };
        config["mcpServers"]=servers; edit.Updated=Json.Serialize(config);
        return edit;
    }
    static void Commit(List<ConfigEdit> edits) {
        var done=new List<ConfigEdit>();
        try {
            foreach(var edit in edits) {
                Directory.CreateDirectory(System.IO.Path.GetDirectoryName(edit.PathName));
                string temporary=edit.PathName+".gailab-"+Guid.NewGuid().ToString("N")+".tmp";
                try {
                    File.WriteAllText(temporary,edit.Updated,Utf8);
                    if(File.Exists(edit.PathName)!=edit.Existed || (edit.Existed && File.ReadAllText(edit.PathName,Utf8)!=edit.Original))
                        throw new ConfigChanged();
                    if(edit.Existed) {
                        edit.Backup=edit.PathName+".gailab-"+Guid.NewGuid().ToString("N")+".bak";
                        File.Replace(temporary,edit.PathName,edit.Backup);
                    } else File.Move(temporary,edit.PathName);
                    done.Add(edit);
                } finally { if(File.Exists(temporary)) File.Delete(temporary); }
            }
        } catch {
            // Restore only files still containing exactly what this installation wrote.
            foreach(var edit in done.AsEnumerable().Reverse()) {
                if(File.ReadAllText(edit.PathName,Utf8)!=edit.Updated) continue;
                if(edit.Existed) File.Replace(edit.Backup,edit.PathName,null);
                else File.Delete(edit.PathName);
            }
            throw;
        }
    }
    // 읽은 뒤 쓰기 전에 다른 프로그램(켜져 있는 Claude Code 등)이 설정 파일을 바꿨다. 다시 읽어 쓴다.
    class ConfigChanged : Exception { public ConfigChanged() : base("Claude가 설정을 바꾸는 중이었어요. 잠시 후 다시 시도해 주세요.") {} }
    static List<ConfigEdit> WriteConfigs(Func<List<ConfigEdit>> prepare) {
        for(int i=0;;i++) {
            var edits=prepare();
            try { Commit(edits); return edits; }
            catch(ConfigChanged) { if(i>=4) throw; Thread.Sleep(400); }
        }
    }
    // Claude Desktop이 읽는 설정 파일들(예전 설치판·스토어판·신형 스토어판).
    static List<string> DesktopConfigs(string roaming,string local) {
        var paths=new List<string>{Path.Combine(roaming,"Claude","claude_desktop_config.json")};
        string packages=Path.Combine(local,"Packages");
        if(Directory.Exists(packages)) foreach(string package in Directory.GetDirectories(packages,"Claude_*"))
            paths.Add(Path.Combine(package,"LocalCache","Roaming","Claude","claude_desktop_config.json"));
        // 신형 스토어판 Claude Desktop은 %LOCALAPPDATA%\Claude-Data\claude_<패키지 ID>\claude_desktop_config.json을 읽는다(설정 → 개발자 → 구성 편집이 여는 파일).
        string dataRoot=Path.Combine(local,"Claude-Data");
        if(Directory.Exists(dataRoot)) foreach(string profile in Directory.GetDirectories(dataRoot,"claude_*"))
            paths.Add(Path.Combine(profile,"claude_desktop_config.json"));
        return paths;
    }
    // 바꿔 끼운 설정이 가리키던 이전 연결 키(이번 설치의 키는 빼고).
    static List<string> OldTokens(IEnumerable<ConfigEdit> edits,params string[] keep) {
        var old=new List<string>();
        foreach(var path in edits.Select(e=>e.OldCredential).Where(p=>p!=null).Distinct(StringComparer.OrdinalIgnoreCase)) {
            try { string token=S(Credential(path),"token"); if(!keep.Contains(token) && !old.Contains(token)) old.Add(token); } catch { }
        }
        return old;
    }
    // ---- Claude Desktop 연결은 Desktop이 꺼져 있을 때만 쓴다 ----
    // Claude Desktop은 끝날 때 기억하던 설정으로 파일을 덮어쓸 수 있어, 켜진 채로 쓰면 연결이 사라진다.
    // 그래서 설치 때 Desktop이 켜져 있으면 Desktop 설정만 미뤄 두고(desktop-pending.json), PC 연결(--worker)이 Desktop이 꺼진 틈에 대신 쓴다.
    const string PendingName="desktop-pending.json";
    // 이 Windows 로그인 세션의 claude.exe만 본다. 다른 계정의 Claude는 이 사용자의 설정과 무관하다.
    static List<Process> ClaudeProcesses() {
        int session=Process.GetCurrentProcess().SessionId; var list=new List<Process>();
        // 시험용으로만 다른 프로세스 이름을 쓴다(개발 PC의 실제 Claude를 끄지 않기 위해).
        string name=Environment.GetEnvironmentVariable("GAILAB_TEST_CLAUDE_NAME"); if(String.IsNullOrEmpty(name)) name="claude";
        foreach(var process in Process.GetProcessesByName(name)) {
            bool mine=false; try { mine=process.SessionId==session; } catch { }
            if(mine) list.Add(process); else process.Dispose();
        }
        return list;
    }
    static string PathOf(Process process) { try { return process.MainModule.FileName; } catch { return ""; } }
    static bool IsDesktop(string path) {
        return path.IndexOf(@"\WindowsApps\Claude_",StringComparison.OrdinalIgnoreCase)>=0 || path.IndexOf(@"\AnthropicClaude\",StringComparison.OrdinalIgnoreCase)>=0;
    }
    static string Describe(string path) {
        if(IsDesktop(path)) return "Claude Desktop";
        if(path.IndexOf(@"\Claude\claude-code",StringComparison.OrdinalIgnoreCase)>=0) return "Claude Desktop 내장 Code·Cowork";
        if(path.IndexOf(@"\.vscode",StringComparison.OrdinalIgnoreCase)>=0 || path.IndexOf(@"\extensions\",StringComparison.OrdinalIgnoreCase)>=0) return "VS Code의 Claude Code";
        return path.Length>0 ? "Claude Code ("+path+")" : "Claude (위치 확인 불가)";
    }
    // Claude Desktop 본체와 그 안의 Code·Cowork. 경로를 못 읽은 claude.exe도 Desktop일 수 있어 같이 본다.
    static bool DesktopPath(string path) { return path=="" || IsDesktop(path) || path.IndexOf(@"\Claude\claude-code",StringComparison.OrdinalIgnoreCase)>=0; }
    // desktopOnly=false면 VS Code·터미널의 Claude Code까지 모두.
    static List<Process> Running(bool desktopOnly) {
        var keep=new List<Process>();
        foreach(var p in ClaudeProcesses()) { if(!desktopOnly || DesktopPath(PathOf(p))) keep.Add(p); else p.Dispose(); }
        return keep;
    }
    static bool DesktopRunning(string testRoot) {
        if(testRoot!=null) return File.Exists(Path.Combine(testRoot,"claude-running"));   // 시험: 이 파일이 있으면 Desktop이 켜져 있다고 본다
        var list=Running(true); bool any=list.Count>0; foreach(var p in list) p.Dispose(); return any;
    }
    static void WaitGone(bool desktopOnly,int milliseconds) {
        var until=DateTime.Now.AddMilliseconds(milliseconds);
        while(DateTime.Now<until) { var left=Running(desktopOnly); bool any=left.Count>0; foreach(var p in left) p.Dispose(); if(!any) return; Thread.Sleep(300); }
    }
    // 사용자가 버튼으로 동의했을 때만 쓴다: 창을 닫고, 남은 백그라운드 프로세스는 끝낸다. 다시 열 Claude Desktop 경로를 돌려준다.
    static string CloseClaude(bool desktopOnly) {
        var processes=Running(desktopOnly);
        try {
            if(processes.Count==0) return null;
            string desktop=processes.Select(PathOf).FirstOrDefault(IsDesktop);
            foreach(var p in processes) { try { p.CloseMainWindow(); } catch { } }
            WaitGone(desktopOnly,6000);
            foreach(var p in Running(desktopOnly)) { try { p.Kill(); } catch { } p.Dispose(); }
            WaitGone(desktopOnly,10000);
            var left=Running(desktopOnly); bool stuck=left.Count>0; foreach(var p in left) p.Dispose();
            if(stuck) throw new Exception("Claude를 끄지 못했어요. 작업 관리자 → 세부 정보에서 claude.exe를 끝낸 뒤 다시 눌러 주세요.");
            return desktop;
        } finally { foreach(var p in processes) p.Dispose(); }
    }
    // 미뤄 둔 Claude Desktop 설정을 쓴다. credential: 이번 설치의 code.dat(같은 폴더에 desktop.dat·연결 프로그램이 있다).
    // 돌려주는 값: null=할 일 없음, ""=Desktop이 아직 켜져 있어 다음에, 그 밖=등록한 결과 문구.
    static string ApplyPendingDesktop(string credential,string testRoot) {
        string run=Path.GetDirectoryName(credential), file=Path.Combine(run,PendingName);
        if(!File.Exists(file)) return null;
        using(var mutex=new Mutex(false,"Local\\GailabDesktopPending")) {
            bool held=false; try { held=mutex.WaitOne(30000); } catch(AbandonedMutexException) { held=true; }
            if(!held) return "";
            try {
                if(!File.Exists(file)) return null;
                if(DesktopRunning(testRoot)) return "";
                var pending=Read(File.ReadAllText(file,Utf8));
                string owned=Path.GetDirectoryName(run), binary=Path.Combine(run,"GailabConnector.exe"), desktopCred=Path.Combine(run,"desktop.dat");
                var edits=WriteConfigs(()=>DesktopConfigs(S(pending,"roaming"),S(pending,"local")).Select(p=>Prepare(p,binary,desktopCred,owned)).ToList());
                File.Delete(file);
                // Desktop이 쓰던 이전 연결 키는 이제야 안 쓰이므로 여기서 해제한다.
                var code=Credential(credential);
                var old=OldTokens(edits,S(Credential(desktopCred),"token"),S(code,"token"));
                if(old.Count>0) { try { Api(S(code,"url"),S(code,"token"),"/api/connector/retire",new { tokens=old.ToArray() }); } catch { } }
                return "Claude Desktop 연결 등록 완료 — Claude Desktop을 열면 일봄 도구가 보여요.";
            } finally { mutex.ReleaseMutex(); }
        }
    }
    // 「지금 다시 열기」: Desktop만 닫고(VS Code·터미널의 Claude Code는 그대로) 설정을 쓴 뒤 다시 연다.
    static string RestartDesktop(string credential) {
        string path=CloseClaude(true);
        string said=ApplyPendingDesktop(credential,null);
        if(said=="") throw new Exception("Claude Desktop이 아직 켜져 있어요. 잠시 후 다시 눌러 주세요.");
        bool opened=Launch(path ?? FindDesktop());
        return (said ?? "Claude Desktop 연결 등록 완료")+(opened ? "" : "\r\nClaude Desktop을 직접 열어 주세요.");
    }
    static string FindDesktop() {
        string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string classic=Path.Combine(local,"AnthropicClaude","claude.exe");
        return File.Exists(classic) ? classic : null;
    }
    static bool Launch(string path) {
        if(String.IsNullOrEmpty(path)) return false;
        try { Process.Start(new ProcessStartInfo(path){ UseShellExecute=true }); return true; } catch { }
        // 스토어(MSIX)판은 실행 파일을 직접 열 수 없어 앱 ID로 연다.
        var match=System.Text.RegularExpressions.Regex.Match(path,@"\\WindowsApps\\(Claude)_[^\\]*__([a-z0-9]+)\\",System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        if(!match.Success) return false;
        try { Process.Start("explorer.exe",@"shell:AppsFolder\"+match.Groups[1].Value+"_"+match.Groups[2].Value+"!Claude"); return true; } catch { return false; }
    }
    // Claude Desktop이 등록한 연결을 실제로 실행했는지 본다(이 설치의 desktop.dat로 뜬 연결 프로그램).
    static bool DesktopLoaded(string credential,int milliseconds) {
        var until=DateTime.Now.AddMilliseconds(milliseconds);
        while(DateTime.Now<until) {
            try {
                using(var search=new System.Management.ManagementObjectSearcher("SELECT CommandLine FROM Win32_Process WHERE Name LIKE 'GailabConnector%'"))
                    foreach(System.Management.ManagementObject row in search.Get())
                        using(row) { var line=Convert.ToString(row["CommandLine"]); if(line.IndexOf(credential,StringComparison.OrdinalIgnoreCase)>=0) return true; }
            } catch { }
            Thread.Sleep(1000);
        }
        return false;
    }
    // ---- AI 프로그램 준비(2.9.0) ----
    // 대화는 이 PC의 Claude Code·Codex CLI가 답한다. Claude Desktop·Codex 앱만 있는 PC가 많아서(앱으로는 대화에 답할 수 없음)
    // 연결 등록 뒤에 없는 CLI를 이 사용자 계정에만 설치하고(관리자 권한 없이), 로그인이 안 됐으면 로그인 창을 띄운다.
    static int RunHidden(string file,string args,int ms) {
        try {
            using(var p=Process.Start(new ProcessStartInfo(file,args){UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden,RedirectStandardOutput=true,RedirectStandardError=true,RedirectStandardInput=true})) {
                p.StandardInput.Close(); var o=p.StandardOutput.ReadToEndAsync(); var x=p.StandardError.ReadToEndAsync();
                if(!p.WaitForExit(ms)) { try { p.Kill(); } catch { } return -1; }
                return p.ExitCode;
            }
        } catch { return -1; }
    }
    static bool EditorOnly(Engine e) { return e!=null && e.Exe!=null && e.Exe.IndexOf(@"\extensions\",StringComparison.OrdinalIgnoreCase)>=0; }
    static string Winget(string id) {
        string winget=Which("winget.exe"); if(winget==null) return "winget 없음";
        string common="install -e --id "+id+" --silent --disable-interactivity --accept-package-agreements --accept-source-agreements";
        int code=RunHidden(winget,common+" --scope user",900000);   // 이 사용자에게만(관리자 권한 없이)
        if(code!=0) code=RunHidden(winget,common,900000);           // 사용자 범위 설치가 없는 패키지
        return code==0 ? "" : "winget 실패("+code+")";
    }
    // 단계 하나의 결과. State: done=완료, check=확인 필요, skip=건너뜀. Line: 화면에 보일 한 줄.
    class StepResult { public string State, Line; public StepResult(string state,string line) { State=state; Line=line; } }
    // 기본 AI인 Claude Code가 없으면 이 사용자 계정에만 설치한다(관리자 권한 없이).
    static StepResult InstallClaude(Action<string> progress) {
        var claude=ClaudeEngine();
        if(claude!=null && !EditorOnly(claude)) return new StepResult("done","이미 설치돼 있어요.");
        progress("설치하고 있어요(1~3분 걸려요)…");
        // Anthropic 공식 설치(사용자 폴더 ~/.local/bin, 관리자 권한 없음). 안 되면 winget.
        RunHidden("powershell.exe","-NoProfile -ExecutionPolicy Bypass -Command \"irm https://claude.ai/install.ps1 | iex\"",900000);
        string why="";
        if(ClaudeEngine()==null || EditorOnly(ClaudeEngine())) why=Winget("Anthropic.ClaudeCode");
        var now=ClaudeEngine();
        if(now!=null && !EditorOnly(now)) return new StepResult("done","설치했어요.");
        if(now!=null) return new StepResult("done","VS Code의 Claude Code로 답해요. (따로 설치하지 못함: "+why+")");
        return new StepResult("check","설치하지 못했어요. 인터넷 연결을 확인하고 「다시 확인」을 눌러 주세요. ("+why+")");
    }
    // Codex는 골라 쓰는 추가 AI(선택)다. Node.js(npm)가 있거나 Codex 앱을 쓰던 PC에서만 설치해 보고, 안 돼도 설치 실패로 보지 않는다.
    // 돌려주는 값: 화면에 보일 한 줄(이미 있으면 "").
    static string InstallCodex(Action<string> progress) {
        if(CodexEngine()!=null) return "";
        bool app=Directory.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),".codex"));
        string npm=Which("npm.cmd");
        if(!app && npm==null) return "Node.js가 없어 설치하지 않았어요.";
        progress("설치하고 있어요…");
        string why="";
        if(app) why=Winget("OpenAI.Codex");
        if(CodexEngine()==null && npm!=null) { int code=RunHidden("cmd.exe","/c "+Quote(npm)+" install -g @openai/codex",900000); if(code!=0) why+=(why==""?"":", ")+"npm 실패("+code+")"; }
        return CodexEngine()!=null ? "설치했어요." : "설치하지 못했어요 ("+why+").";
    }
    // 로그인 창(명령 창)을 띄우고 닫힐 때까지 기다린다. 브라우저에서 로그인하면 창이 저절로 끝난다.
    static void LoginWindow(Engine e,string title,string[] args) {
        if(e==null || e.Exe==null) return;
        string cmd=String.Join(" ",new[]{e.Exe}.Concat(e.Prefix).Concat(args).Select(Quote));
        string script="/c title "+title+" & echo "+title+": 브라우저가 열리면 회사 계정으로 로그인하세요. & echo. & "+cmd+" & echo. & echo 끝났어요. 이 창을 닫아도 돼요. & timeout /t 8";
        try { using(var p=Process.Start(new ProcessStartInfo("cmd.exe",script){UseShellExecute=true})) p.WaitForExit(15*60*1000); } catch { }
    }
    // 로그인 창: Claude Code(기본)가 로그인 안 됐으면 그것만 연다. Claude Code가 없을 때만 Codex 로그인 창을 연다.
    static void LoginAi(Dictionary<string,Engine> engines,Action<string> progress) {
        Engine claude=engines["claude"], codex=engines["codex"];
        if(!claude.Ready && claude.Exe!=null) { progress("로그인 창을 열었어요. 브라우저에서 로그인을 마쳐 주세요…"); LoginWindow(claude,"Claude Code 로그인",new[]{"auth","login"}); }
        else if(claude.Exe==null && !codex.Ready && codex.Exe!=null) { progress("Claude Code가 없어 Codex 로그인 창을 열었어요. 브라우저에서 로그인을 마쳐 주세요…"); LoginWindow(codex,"Codex 로그인",new[]{"login"}); }
    }
    // AI가 하나라도 준비되면 대화할 수 있다.
    static bool AnyReady(Dictionary<string,Engine> engines) { return engines.Values.Any(e=>e.Ready); }
    static string CodexLine(Dictionary<string,Engine> engines) {
        var codex=engines["codex"];
        if(codex.Ready) return "준비됨";
        if(codex.Exe!=null) return "설치됨 · 쓰려면 명령 프롬프트에서 codex login";
        return "안 써도 돼요. 쓰려면 Node.js를 설치하고 이 프로그램을 다시 실행하세요.";
    }
    static string AiSummary(out bool ready) { return AiSummary(Engines(),out ready); }
    static string AiSummary(Dictionary<string,Engine> engines,out bool ready) {
        ready=AnyReady(engines);
        var claude=engines["claude"];
        return "AI 준비 상태\r\n"+(claude.Ready?"✔ ":"✘ ")+"Claude Code: "+(claude.Ready?"준비됨":claude.Note)
            +"\r\n· Codex(선택): "+CodexLine(engines)
            +(ready?"\r\n\r\n일봄 대화창에서 바로 물어볼 수 있어요.":"\r\n\r\n「AI 로그인」을 눌러 로그인을 마친 뒤 「다시 확인」을 눌러 주세요.");
    }
    // 설치 결과(성공·실패 이유와 이 PC의 AI 상태)를 서버에 알린다. 관리자가 직원 관리에서 본다. 알리지 못해도 설치는 그대로.
    static void Report(string url,string token,string stage,bool ok,string text,Dictionary<string,Engine> engines) {
        try {
            text=text??""; if(text.Length>3000) text=text.Substring(0,3000);
            Api(url,token,"/api/connector/report",new { stage=stage,ok=ok,text=text,os=Environment.OSVersion.VersionString,
                notes=engines.ToDictionary(x=>x.Key,x=>(object)((x.Value.Ready?"O ":"X ")+x.Value.Note)) },10000);
        } catch { }
    }
    static void ReportInstall(Dictionary<string,object> data,string stage,bool ok,string text) {
        try { Report(S(data,"url"),S(data,"codeToken"),stage,ok,text,Engines()); } catch { }
    }
    // 설치 결과. DesktopLater: Claude Desktop이 켜져 있어 Desktop 설정만 미뤘다(PC 연결이 Desktop이 꺼진 틈에 쓴다).
    class Installed { public string Text, Credential; public bool DesktopLater; }
    static Installed Install(string testRoot) {
        int baseLength; byte[] bytes=Self(); var data=Payload(bytes,out baseLength);
        try {
            var done=InstallSteps(testRoot,bytes,baseLength,data);
            if(testRoot==null) ReportInstall(data,"install",true,done.Text);
            return done;
        } catch(Exception ex) { if(testRoot==null) ReportInstall(data,"install",false,ex.Message); throw; }
    }
    static Installed InstallSteps(string testRoot,byte[] bytes,int baseLength,Dictionary<string,object> data) {
        string url=S(data,"url"), username=S(data,"username");
        // Authenticate BOTH personal tokens before touching any app configuration.
        foreach(string kind in new[]{"desktop","code"}) {
            var who=Obj(Call(url,S(data,kind+"Token"),"whoami",new {}));
            if(S(Obj(who["user"]),"username")!=username) throw new Exception("보고 계정 정보가 일치하지 않아요. 다시 다운로드해 주세요.");
        }
        string roaming=testRoot==null ? Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData) : Path.Combine(testRoot,"Roaming");
        string local=testRoot==null ? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData) : Path.Combine(testRoot,"Local");
        string home=testRoot==null ? Environment.GetFolderPath(Environment.SpecialFolder.UserProfile) : Path.Combine(testRoot,"Home");
        string configDir=testRoot==null ? Environment.GetEnvironmentVariable("CLAUDE_CONFIG_DIR") : null;
        // Refuse ambiguous non-default installations rather than writing a config Claude won't read.
        if(!String.IsNullOrEmpty(configDir)) throw new Exception("이 PC는 CLAUDE_CONFIG_DIR 사용자 지정 설정을 사용해요. 관리자에게 연결 설정을 요청해 주세요.");
        string owned=Path.Combine(local,"GailabWeeklyReport");
        string run=Path.Combine(owned,Guid.NewGuid().ToString("N"));
        string binary=Path.Combine(run,"GailabConnector.exe");
        string desktopCred=Path.Combine(run,"desktop.dat"), codeCred=Path.Combine(run,"code.dat");
        string codeConfig=Path.Combine(home,".claude.json");
        // Claude Desktop이 켜져 있으면 Desktop 설정만 미룬다. Claude Code 설정과 PC 연결은 Claude를 끄지 않고 바로 등록한다.
        bool later=DesktopRunning(testRoot);
        Func<List<ConfigEdit>> prepare=()=>{
            var list=later ? new List<ConfigEdit>() : DesktopConfigs(roaming,local).Select(p=>Prepare(p,binary,desktopCred,owned)).ToList();
            list.Add(Prepare(codeConfig,binary,codeCred,owned));
            return list;
        };
        prepare();   // 설정 파일 형식을 먼저 확인한다(틀리면 아무것도 바꾸지 않는다)
        PrivateDir(owned); PrivateDir(run);
        File.WriteAllBytes(binary,bytes.Take(baseLength).ToArray());
        foreach(string kind in new[]{"desktop","code"}) {
            byte[] plain=Utf8.GetBytes(Json.Serialize(new { url=url, token=S(data,kind+"Token") }));
            File.WriteAllBytes(Path.Combine(run,kind+".dat"),ProtectedData.Protect(plain,null,DataProtectionScope.CurrentUser));
        }
        if(!later && DesktopRunning(testRoot)) later=true;   // 그사이 Desktop이 켜졌으면 Desktop은 미룬다
        var edits=WriteConfigs(prepare);
        if(later) File.WriteAllText(Path.Combine(run,PendingName),Json.Serialize(new Dictionary<string,object>{{"roaming",roaming},{"local",local},{"created",DateTime.UtcNow.ToString("o")}}),Utf8);
        // 다시 설치하면 이전 설치의 Claude 1년 로그인을 이어 쓴다(같은 Windows 사용자만 풀 수 있는 파일이라 그대로 옮긴다).
        foreach(var oldCred in edits.Select(e=>e.OldCredential).Where(p=>p!=null)) {
            try { string from=KeepFile(oldCred), to=KeepFile(codeCred); if(!File.Exists(to) && File.Exists(from)) File.Copy(from,to); } catch { }
        }
        // 이 PC에서 쓰던 이전 연결 키는 더 쓰이지 않으므로 서버에서 해제해 내 정보 화면에 남지 않게 한다.
        // Desktop을 미뤘으면 Desktop이 아직 이전 키를 쓰므로, 그 키는 Desktop 설정을 쓸 때 해제한다(ApplyPendingDesktop).
        var old=OldTokens(edits,S(data,"desktopToken"),S(data,"codeToken"));
        if(old.Count>0) { try { Api(url,S(data,"desktopToken"),"/api/connector/retire",new { tokens=old.ToArray() }); } catch { } }
        string text="보고 계정: "+username+"\r\n\r\nClaude Code 설정 등록 완료\r\n"
            +(later ? "Claude Desktop 설정은 Desktop이 켜져 있어 미뤘어요. 다음에 Claude Desktop을 닫았다 열거나 PC를 다시 켜면 저절로 연결돼요.\r\n" : "Claude Desktop 설정 등록 완료\r\n");
        if(testRoot==null) {
            StartWorker(binary,codeCred);
            text+="일봄 PC 연결 등록 완료 (Windows 로그인 시 자동 시작)\r\n";
        }
        text+="새 버전이 나오면 이 연결 프로그램이 저절로 바뀌어요. 다시 설치하지 않아도 돼요. (끄려면 웹의 「내 정보 → 자동 업데이트」)\r\n";
        text+="\r\nVS Code·터미널의 Claude Code는 새 세션을 열면 일봄 도구가 보여요.\r\n웹 브라우저의 claude.ai에는 이 PC 연결이 적용되지 않아요.\r\n다운로드한 파일은 본인 전용이에요. 설치 후 삭제해도 연결은 유지돼요.";
        return new Installed{Text=text,Credential=codeCred,DesktopLater=later};
    }
    static readonly System.Text.RegularExpressions.Regex WorkTool=new System.Text.RegularExpressions.Regex(@"\Awork_[a-z0-9_]{1,60}\z");
    static object ToolResult(object data,bool error) {
        return new { isError=error,content=new[]{new { type="text",text=error ? Convert.ToString(data) : Json.Serialize(data) }} };
    }
    // 대화창에 화면을 그리는 도구(MCP Apps)는 화면이 바로 쓰도록 같은 결과를 structuredContent로도 준다.
    static object UiResult(object data) {
        var result=new Dictionary<string,object>{{"isError",false},{"content",new[]{new { type="text",text=Json.Serialize(data) }}}};
        if(data is Dictionary<string,object>) result["structuredContent"]=data;
        return result;
    }
    // 서버가 localSave로 표시한 도구: 받기 링크의 파일을 이 PC의 다운로드 폴더에 저장한다.
    // 다른 사이트의 파일을 받게 만들 수 없도록 보고 서버의 /dl/ 링크만 받는다.
    static object SaveToPc(string server,object link) {
        Uri baseUri,uri;
        if(!Uri.TryCreate(server,UriKind.Absolute,out baseUri)) throw new Exception("서버 주소가 올바르지 않아요.");
        if(!Uri.TryCreate(Convert.ToString(link),UriKind.Absolute,out uri)) throw new Exception("도구가 돌려준 받기 링크를 그대로 넣어 주세요.");
        if(Uri.Compare(uri,baseUri,UriComponents.SchemeAndServer,UriFormat.Unescaped,StringComparison.OrdinalIgnoreCase)!=0 || !uri.AbsolutePath.StartsWith("/dl/"))
            throw new Exception("회사 보고 서버의 받기 링크만 PC에 저장할 수 있어요.");
        var req=(HttpWebRequest)WebRequest.Create(uri); req.Method="GET"; req.AllowAutoRedirect=false; req.Timeout=120000; req.ReadWriteTimeout=120000;
        byte[] data; string disposition;
        try {
            using(var res=(HttpWebResponse)req.GetResponse()) {
                if((int)res.StatusCode!=200) throw new Exception("파일을 받지 못했어요.");
                disposition=res.Headers["Content-Disposition"] ?? "";
                using(var stream=res.GetResponseStream()) using(var copy=new MemoryStream()) { stream.CopyTo(copy); data=copy.ToArray(); }
            }
        } catch(WebException ex) {
            string reason="파일을 받지 못했어요.";
            var response=ex.Response as HttpWebResponse;
            if(response!=null) try {
                using(var reader=new StreamReader(response.GetResponseStream(),Utf8)) {
                    var m=System.Text.RegularExpressions.Regex.Match(reader.ReadToEnd(),"<p>([^<]+)</p>");
                    if(m.Success) reason=WebUtility.HtmlDecode(m.Groups[1].Value);
                }
            } catch { }
            throw new Exception(reason);
        }
        string name="받은 파일";
        var star=System.Text.RegularExpressions.Regex.Match(disposition,@"filename\*=UTF-8''([^;]+)",System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        var plain=System.Text.RegularExpressions.Regex.Match(disposition,"filename=\"?([^\";]+)\"?",System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        if(star.Success) name=Uri.UnescapeDataString(star.Groups[1].Value); else if(plain.Success) name=plain.Groups[1].Value;
        foreach(var c in Path.GetInvalidFileNameChars()) name=name.Replace(c,' ');
        name=name.Trim().TrimStart('.'); if(name=="") name="받은 파일";
        string folder=Environment.GetEnvironmentVariable("GAILAB_DOWNLOAD_DIR");   // 시험용. 평소에는 비어 있어 본인 다운로드 폴더를 쓴다.
        if(String.IsNullOrEmpty(folder)) folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),"Downloads");
        Directory.CreateDirectory(folder);
        string stem=Path.GetFileNameWithoutExtension(name), ext=Path.GetExtension(name);
        for(int i=0;i<100;i++) {
            string target=Path.Combine(folder,i==0 ? name : stem+" ("+i+")"+ext);
            if(File.Exists(target)) continue;
            try {
                using(var file=new FileStream(target,FileMode.CreateNew,FileAccess.Write)) file.Write(data,0,data.Length);
                return new Dictionary<string,object>{{"saved",target},{"size",data.Length},{"message","다운로드 폴더에 저장했어요: "+target}};
            } catch(IOException) { if(!File.Exists(target)) throw new Exception("다운로드 폴더에 저장하지 못했어요."); }
        }
        throw new Exception("같은 이름의 파일이 너무 많아요. 다운로드 폴더를 정리해 주세요.");
    }
    // 서버가 localFiles로 표시한 인자는 이 PC의 파일 경로 목록이다. 파일을 읽어 {name,data}로 바꿔 보내고, 읽지 못한 파일은 {name,error}로 알린다.
    // 대화가 엉뚱한 파일(키·설정 파일 등)을 보내게 만들 수 없도록 문서 형식만 읽고 개수와 크기를 제한한다.
    static readonly HashSet<string> Docs=new HashSet<string>(StringComparer.OrdinalIgnoreCase){".eml",".txt",".md",".csv",".docx",".pdf",".xlsx",".xls",".hwp",".hwpx"};
    const long MB=1024*1024;
    static object[] ReadFiles(object value) {
        var list=value as object[];
        if(list==null || list.Length<1 || list.Length>20) throw new Exception("파일은 한 번에 1~20개까지 넣을 수 있어요.");
        var result=new List<object>(); long total=0;
        foreach(var item in list) {
            string file=item as string, name=null, error=null; byte[] data=null;
            try {
                if(String.IsNullOrWhiteSpace(file) || !Path.IsPathRooted(file)) error="파일의 전체 경로가 필요해요.";
                else {
                    name=Path.GetFileName(file); var info=new FileInfo(file);
                    if(!Docs.Contains(Path.GetExtension(name))) error="문서 파일만 넣을 수 있어요. (메일 .eml, 텍스트, CSV, Word, PDF, 엑셀, 한글)";
                    else if(!info.Exists) error="이 PC에서 파일을 찾을 수 없어요.";
                    else if(info.Length>20*MB) error="20MB가 넘는 파일은 웹의 자료 넣기에서 올려 주세요.";
                    else if(total+info.Length>40*MB) error="한 번에 보내는 파일 합계가 40MB를 넘어요. 나눠서 요청해 주세요.";
                    else { data=File.ReadAllBytes(file); total+=data.Length; }
                }
            } catch(Exception ex) {
                error=ex is IOException || ex is UnauthorizedAccessException ? "파일을 읽지 못했어요. 다른 프로그램에서 열려 있으면 닫고 다시 시도해 주세요." : "파일의 전체 경로가 필요해요.";
            }
            if(String.IsNullOrEmpty(name)) {
                name=Convert.ToString(item) ?? "";
                try { name=Path.GetFileName(name); } catch { }
                if(name.Length>200) name=name.Substring(0,200);
                if(name=="") name="(이름 없음)";
            }
            var entry=new Dictionary<string,object>{{"name",name}};
            if(error!=null) entry["error"]=error; else entry["data"]=Convert.ToBase64String(data);
            result.Add(entry);
        }
        return result.ToArray();
    }
    static int Bridge(string path,string job=null) {
        var config=Read(Utf8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(path),null,DataProtectionScope.CurrentUser)));
        object[] tools;
        if(job!=null) tools=(object[])Obj(Api(S(config,"url"),S(config,"token"),"/api/automation/worker/tools",new { id=job }))["tools"];
        else using(var resource=Assembly.GetExecutingAssembly().GetManifestResourceStream("tools.json"))
        using(var reader=new StreamReader(resource,Utf8)) tools=(object[])Json.DeserializeObject(reader.ReadToEnd());
        var names=new HashSet<string>(tools.Select(t=>S(Obj(t),"name")));
        // 업무자동화 도구(work_*)는 서버가 알려 준다: 서버에 기능이 늘어도 다시 설치하지 않는다.
        // 주간보고 도구와 겹치지 않게 work_ 이름만 받고, 서버에 닿지 못하면 다음 목록 요청 때 다시 묻는다.
        bool asked=job!=null;
        var local=new Dictionary<string,string>();   // 도구 이름 → 이 PC의 파일 경로를 받는 인자 이름 (Claude에는 알리지 않는다)
        var save=new Dictionary<string,string>();    // 도구 이름 → 받기 링크를 받는 인자 이름 (이 PC의 다운로드 폴더에 저장)
        var screens=new HashSet<string>();           // 대화창에 화면을 그리는 도구 (MCP Apps)
        object[] resources=null;                     // 그 화면들(ui://). 서버가 내려주므로 화면을 고쳐도 다시 설치하지 않는다.
        Func<object[]> ui=()=> {
            if(resources==null && job==null) try { resources=(object[])Obj(Api(S(config,"url"),S(config,"token"),"/api/connector/ui",new {},8000))["resources"]; } catch { }
            return resources ?? new object[0];
        };
        Action extend=()=> {
            if(asked) return;
            try {
                var added=new List<object>();
                foreach(var item in (object[])Obj(Api(S(config,"url"),S(config,"token"),"/api/connector/tools",new {},8000))["tools"]) {
                    var tool=Obj(item); string toolName=S(tool,"name"); object field;
                    if(!WorkTool.IsMatch(toolName)) continue;
                    if(tool.TryGetValue("localFiles",out field)) { if(field is string) local[toolName]=(string)field; tool.Remove("localFiles"); }
                    if(tool.TryGetValue("localSave",out field)) { if(field is string) save[toolName]=(string)field; tool.Remove("localSave"); }
                    if(tool.TryGetValue("_meta",out field) && field is Dictionary<string,object> && Obj(field).ContainsKey("ui")) screens.Add(toolName);
                    added.Add(tool);
                }
                tools=tools.Concat(added).ToArray(); asked=true;
            } catch { }
        };
        using(var input=new StreamReader(Console.OpenStandardInput(),Utf8))
        using(var output=new StreamWriter(Console.OpenStandardOutput(),Utf8){AutoFlush=true}) {
            string line;
            while((line=input.ReadLine())!=null) {
                Dictionary<string,object> req;
                try { req=Read(line); } catch { output.WriteLine(Json.Serialize(new {jsonrpc="2.0",id=(object)null,error=new {code=-32700,message="Parse error"}})); continue; }
                if(!req.ContainsKey("id")) continue;
                object result=null; string method=req.ContainsKey("method") ? S(req,"method") : "";
                var par=req.ContainsKey("params") ? req["params"] as Dictionary<string,object> : null;
                if(method=="initialize") {
                    string version=par!=null && par.ContainsKey("protocolVersion") ? S(par,"protocolVersion") : "2025-03-26";
                    if(!new[]{"2024-11-05","2025-03-26","2025-06-18"}.Contains(version)) version="2025-03-26";
                    result=new {protocolVersion=version,capabilities=new {tools=new {},resources=new {}},serverInfo=new {name=ServerName,version=Version},instructions="지아이랩 주간보고와 업무자동화 도구입니다. 주간보고: 웹의 작성 요청 번호는 get_writing_request로 확인하세요. 본인 프로젝트와 가이드라인을 읽고 근거가 있는 업무만 초안으로 저장합니다. 최종 제출은 직원이 내용을 확인하고 명시적으로 지시한 뒤 수행합니다. 업무자동화(프로젝트 현황·WBS 작업·결정·회의록·문서): work_list_projects로 시작하고 반환된 guide를 따르세요."};
                } else if(method=="ping") result=new {};
                else if(method=="tools/list") { extend(); result=new {tools=tools}; }
                else if(method=="resources/list") {
                    result=new {resources=ui().Select(r=>Obj(r).Where(kv=>kv.Key!="text").ToDictionary(kv=>kv.Key,kv=>kv.Value)).ToArray()};
                }
                else if(method=="resources/templates/list") result=new {resourceTemplates=new object[0]};
                else if(method=="resources/read") {
                    string uri=par!=null && par.ContainsKey("uri") ? S(par,"uri") : "";
                    var found=ui().Select(Obj).FirstOrDefault(r=>S(r,"uri")==uri);
                    if(found==null) { output.WriteLine(Json.Serialize(new {jsonrpc="2.0",id=req["id"],error=new {code=-32002,message="Resource not found"}})); continue; }
                    result=new {contents=new[]{found}};
                }
                else if(method=="tools/call") {
                    string name=par!=null && par.ContainsKey("name") ? S(par,"name") : "";
                    bool work=job==null && WorkTool.IsMatch(name);
                    if(!names.Contains(name) && !work) result=ToolResult("지원하지 않는 도구예요.",true);
                    else try {
                        object arguments=par.ContainsKey("arguments") ? par["arguments"] : new {};
                        if(work) {
                            extend(); string field; var values=arguments as Dictionary<string,object>;
                            if(local.TryGetValue(name,out field) && values!=null && values.ContainsKey(field)) values[field]=ReadFiles(values[field]);
                            if(save.TryGetValue(name,out field)) {
                                output.WriteLine(Json.Serialize(new {jsonrpc="2.0",id=req["id"],result=ToolResult(SaveToPc(S(config,"url"),values!=null && values.ContainsKey(field) ? values[field] : null),false)})); continue;
                            }
                            if(screens.Contains(name)) {
                                output.WriteLine(Json.Serialize(new {jsonrpc="2.0",id=req["id"],result=UiResult(Api(S(config,"url"),S(config,"token"),"/api/mcp/"+name,arguments,180000))})); continue;
                            }
                        }
                        // 문서 변환·GitHub 조회는 오래 걸릴 수 있어 업무자동화 도구는 더 기다린다.
                        result=ToolResult(job==null ? Api(S(config,"url"),S(config,"token"),"/api/mcp/"+name,arguments,work?120000:15000) : Api(S(config,"url"),S(config,"token"),"/api/automation/worker/call",new { id=job,name=name,arguments=arguments }),false);
                    }
                    catch(Exception ex) { result=ToolResult(ex.Message,true); }
                } else { output.WriteLine(Json.Serialize(new {jsonrpc="2.0",id=req["id"],error=new {code=-32601,message="Method not found"}})); continue; }
                output.WriteLine(Json.Serialize(new {jsonrpc="2.0",id=req["id"],result=result}));
            }
        }
        return 0;
    }
    [STAThread] static int Main(string[] args) {
        ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
        if(args.Length==3 && args[0]=="--automation-mcp") { try { return Bridge(args[1],args[2]); } catch { return 1; } }
        if(args.Length==2 && args[0]=="--worker") return Worker(args[1]);
        // 자동 업데이트(Updater.cs): 서명 도구가 이 exe의 버전을 묻고, 새 버전이 서버에 닿지 못할 때 이전 exe에게 닿는지 물어본다.
        if(args.Length==1 && args[0]=="--version") { try { var b=Utf8.GetBytes(Version+"\n"); using(var o=Console.OpenStandardOutput()) o.Write(b,0,b.Length); return 0; } catch { return 1; } }
        if(args.Length==2 && args[0]=="--ping") return Ping(args[1]);
        // 시험용: 서명 확인만. --test-update-verify 파일 버전 sha256 크기 서명 지금버전 (GAILAB_TEST_WORKER_KEY·GAILAB_TEST_UPDATE_KEY 가 있을 때만 다른 열쇠)
        if(args.Length==7 && args[0]=="--test-update-verify") {
            string said; try { said=UpdateProblem(File.ReadAllBytes(args[1]),args[2],args[3],Int64.Parse(args[4]),args[5],args[6]) ?? "ok"; } catch(Exception ex) { said=ex.Message; }
            try { var b=Utf8.GetBytes(said+"\n"); using(var o=Console.OpenStandardOutput()) o.Write(b,0,b.Length); } catch { }
            return said=="ok" ? 0 : 1;
        }
        if(args.Length==2 && args[0]=="--chat") return OpenChatOnce(args[1]);
        // 시험용: 동그라미 그림을 파일로(화면에 띄우지 않음). --test-bubble 결과.png 크기 알림수 [hover]
        if(args.Length>=4 && args[0]=="--test-bubble") { try { int D=int.Parse(args[2]); using(var b=RenderBubble(D+D*16/56,D,args.Length>4,int.Parse(args[3]))) b.Save(args[1],System.Drawing.Imaging.ImageFormat.Png); return 0; } catch { return 1; } }
        if(args.Length==2 && args[0]=="--test-chat-url") { try { var b=Utf8.GetBytes(ChatUrl(args[1])+"\n"); using(var o=Console.OpenStandardOutput()) o.Write(b,0,b.Length); return 0; } catch { return 1; } }
        if(args.Length==3 && args[0]=="--test-worker-once") return WorkerOnce(args[1],args[2]);
        // 시험용: 1년 로그인 토큰 파일을 두거나(있으면 덮어씀) 있는지 본다. 실제 계정에는 닿지 않는다.
        if(args.Length==3 && args[0]=="--test-keep-save") { if(!KeepShape.IsMatch(args[2])) return 2; KeepSave(args[1],args[2]); return 0; }
        if(args.Length==2 && args[0]=="--test-keep-read") return KeepRead(args[1])!=null?0:1;
        if(args.Length==4 && args[0]=="--test-worker-once") return WorkerOnce(args[1],args[2],args[3]);
        if(args.Length==2 && args[0]=="--mcp") { try { return Bridge(args[1]); } catch { return 1; } }
        // 지원용: 아무것도 설치하지 않고 이 PC의 Claude Code·Codex 준비 상태만 보여 준다.
        if(args.Length==1 && args[0]=="--check-ai") {
            bool ready; string report=AiSummary(out ready);
            try { using(var output=new StreamWriter(Console.OpenStandardOutput(),Utf8){AutoFlush=true}) output.WriteLine(report); } catch { }
            return ready ? 0 : 2;
        }
        // 지원용: 아무것도 바꾸지 않고, 이 프로그램이 보는 Claude 프로세스와 다시 열 Claude Desktop 위치를 보여 준다.
        if(args.Length>=1 && args[0]=="--check-claude") {
            var lines=new List<string>();
            foreach(var p in ClaudeProcesses()) { string path=PathOf(p); lines.Add(p.Id+"  "+Describe(path)+"  "+path); p.Dispose(); }
            if(lines.Count==0) lines.Add("실행 중인 Claude 없음");
            lines.Add("Claude Desktop 켜짐(설정을 미룸): "+(DesktopRunning(null) ? "예" : "아니요"));
            lines.Add("다시 열 Claude Desktop: "+(FindDesktop() ?? "(실행 중인 Desktop 경로를 사용)"));
            if(args.Length==2) lines.Add("연결 실행 확인("+args[1]+"): "+DesktopLoaded(args[1],3000));
            string report=String.Join("\r\n",lines);
            try { using(var output=new StreamWriter(Console.OpenStandardOutput(),Utf8){AutoFlush=true}) output.WriteLine(report); } catch { }
            if(args.Length==1) MessageBox.Show(report,"일봄 연결 프로그램 · Claude 확인");
            return 0;
        }
        if(args.Length==1 && args[0]=="--test-close" && !String.IsNullOrEmpty(Environment.GetEnvironmentVariable("GAILAB_TEST_CLAUDE_NAME"))) {
            using(var output=new StreamWriter(Console.OpenStandardOutput(),Utf8){AutoFlush=true}) {
                var now=Running(false); output.WriteLine("ask: "+(now.Count==0 ? "none running" : "실행 중인 Claude: "+String.Join(", ",now.Select(p=>Describe(PathOf(p))).Distinct()))); foreach(var p in now) p.Dispose();
                try { output.WriteLine("close: reopen="+(CloseClaude(false) ?? "(none)")); } catch(Exception ex) { output.WriteLine("close failed: "+ex.Message); return 1; }
                var left=ClaudeProcesses(); output.WriteLine("left: "+left.Count); foreach(var p in left) p.Dispose();
                return 0;
            }
        }
        if(args.Length==2 && args[0]=="--test-install") {
            using(var output=new StreamWriter(Console.OpenStandardOutput(),Utf8){AutoFlush=true}) {
                try { var done=Install(Path.GetFullPath(args[1])); output.WriteLine(done.Text); if(done.DesktopLater) output.WriteLine("desktop: later"); return 0; }
                catch(Exception ex) { output.WriteLine(ex.Message); return 1; }
            }
        }
        // 시험용: PC 연결(--worker)이 하는 「미뤄 둔 Claude Desktop 설정 쓰기」를 한 번 한다. root/claude-running이 있으면 Desktop이 켜져 있다고 본다.
        if(args.Length==3 && args[0]=="--test-desktop-pending") {
            using(var output=new StreamWriter(Console.OpenStandardOutput(),Utf8){AutoFlush=true}) {
                try { string said=ApplyPendingDesktop(Path.GetFullPath(args[1]),Path.GetFullPath(args[2])); output.WriteLine(said==null ? "none" : said=="" ? "waiting" : said); return 0; }
                catch(Exception ex) { output.WriteLine(ex.Message); return 1; }
            }
        }
        // 시험용: 설치 화면을 화면 밖에 그려 그림 파일로 저장한다(아무것도 설치하지 않는다).
        if(args.Length==2 && args[0]=="--test-setup-preview") {
            Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
            var v=new SetupView(); v.Form.StartPosition=FormStartPosition.Manual; v.Form.Location=new Point(-4000,-4000); v.Form.ShowInTaskbar=false;
            v.Step(0,"done","「봄」 대화와 PC 연결을 등록했어요. Windows에 로그인하면 저절로 켜져요.");
            v.Step(1,"done","이미 설치돼 있어요.");
            v.Step(2,"check","로그인이 필요해요. 「AI 로그인」을 눌러 브라우저에서 로그인하세요.");
            v.Step(3,"check","AI 로그인을 마치면 준비돼요.");
            v.Head.Text="거의 다 됐어요 — 로그인만 남았어요"; v.Sub.Text="아래 「AI 로그인」을 눌러 주세요.";
            v.SetNote("Claude Desktop: 켜져 있어서 연결을 미뤘어요. 다음에 Claude Desktop을 닫았다 열거나 PC를 다시 켜면 저절로 붙어요.","Codex(선택): 안 써도 돼요. 쓰려면 Node.js를 설치하고 이 프로그램을 다시 실행하세요.");
            v.DesktopNow.Visible=true; v.Detail("보고 계정: worker\r\n\r\nClaude Code 설정 등록 완료\r\n일봄 PC 연결 등록 완료 (Windows 로그인 시 자동 시작)");
            v.Primary.Text="AI 로그인"; v.Primary.Enabled=true; v.Secondary.Visible=true;
            v.Form.Show(); Application.DoEvents();
            Action<string> shot=file=>{ using(var bmp=new Bitmap(v.Form.Width,v.Form.Height)) { v.Form.DrawToBitmap(bmp,new Rectangle(0,0,bmp.Width,bmp.Height)); bmp.Save(file,System.Drawing.Imaging.ImageFormat.Png); } };
            shot(args[1]); v.ToggleMore(); Application.DoEvents(); shot(Path.ChangeExtension(args[1],".more.png"));
            v.Form.Close(); return 0;
        }
        try {
            int size; var payload=Payload(Self(),out size);
            if(payload.ContainsKey("mode") && S(payload,"mode")=="google-drive") {
                try { MessageBox.Show(GoogleLogin(payload),"지아이랩 · 구글 드라이브");return 0; }
                catch(Exception ex) { MessageBox.Show(ex.Message,"지아이랩 · 구글 드라이브");return 1; }
            }
        } catch { }
        Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
        using(var mutex=new Mutex(false,"Local\\GailabWeeklyReportSetup")) {
            bool acquired=false; try { acquired=mutex.WaitOne(0); } catch(AbandonedMutexException) { acquired=true; }
            if(!acquired) { MessageBox.Show("연결 프로그램이 이미 실행 중이에요.","일봄 연결 프로그램"); return 1; }
            try { return SetupWindow(); } finally { mutex.ReleaseMutex(); }
        }
    }
    // ---- 설치 화면: ① 일봄 연결 ② Claude Code 설치 ③ Claude 로그인 ④ 준비 완료를 한 줄씩 보여 준다 ----
    // 긴 설명은 「자세히 보기」 안에 둔다. Claude가 켜져 있어도 멈추지 않는다(Desktop 설정만 나중에 저절로).
    class SetupView {
        public Form Form; public Label Head, Sub, Note; public Label[] Marks=new Label[4], Lines=new Label[4];
        public LinkLabel More, DesktopNow; public TextBox Details; public Button Primary, Secondary;
        string desktopNote="", codexNote="";
        static readonly string[] Titles={"① 일봄 연결","② Claude Code 설치","③ Claude 로그인","④ 준비 완료"};
        const int Width=640, Collapsed=440, Expanded=630;
        public SetupView() {
            Form=new Form { Text="일봄 연결 프로그램",ClientSize=new Size(Width,Collapsed),StartPosition=FormStartPosition.CenterScreen,Font=new Font("맑은 고딕",10),MaximizeBox=false,FormBorderStyle=FormBorderStyle.FixedDialog,BackColor=Color.White };
            try { Form.Icon=AppIcon(SystemInformation.IconSize); } catch { }
            Head=new Label{Text="이 PC를 일봄에 연결하고 있어요",Location=new Point(24,18),Size=new Size(592,28),Font=new Font("맑은 고딕",12.5f,FontStyle.Bold)};
            Sub=new Label{Text="Claude는 켜 둔 채로 기다리면 돼요. 보통 1~3분 걸려요.",Location=new Point(24,48),Size=new Size(592,22),ForeColor=Color.DimGray};
            Form.Controls.Add(Head); Form.Controls.Add(Sub);
            for(int i=0;i<4;i++) {
                int y=84+i*56;
                Marks[i]=new Label{Location=new Point(24,y+1),Size=new Size(108,22),Font=new Font("맑은 고딕",9.5f,FontStyle.Bold)};
                var title=new Label{Text=Titles[i],Location=new Point(136,y),Size=new Size(480,22),Font=new Font("맑은 고딕",10.5f,FontStyle.Bold)};
                Lines[i]=new Label{Location=new Point(136,y+23),Size=new Size(480,30),ForeColor=Color.DimGray,Font=new Font("맑은 고딕",9),AutoEllipsis=true};
                Form.Controls.Add(Marks[i]); Form.Controls.Add(title); Form.Controls.Add(Lines[i]);
                Step(i,"wait","");
            }
            Note=new Label{Location=new Point(24,314),Size=new Size(592,44),ForeColor=Color.DimGray,Font=new Font("맑은 고딕",9),AutoEllipsis=true};
            DesktopNow=new LinkLabel{Text="Claude Desktop 지금 닫았다 다시 열기",Location=new Point(24,360),AutoSize=true,Visible=false,Font=new Font("맑은 고딕",9)};
            Details=new TextBox{Multiline=true,ReadOnly=true,ScrollBars=ScrollBars.Vertical,Location=new Point(24,392),Size=new Size(592,176),Visible=false,BackColor=SystemColors.Control,Font=new Font("맑은 고딕",9)};
            More=new LinkLabel{Text="자세히 보기",Location=new Point(24,Collapsed-38),AutoSize=true,Anchor=AnchorStyles.Bottom|AnchorStyles.Left};
            Primary=new Button{Text="기다려 주세요",Enabled=false,Location=new Point(Width-24-140,Collapsed-50),Size=new Size(140,36),Anchor=AnchorStyles.Bottom|AnchorStyles.Right};
            Secondary=new Button{Text="다시 확인",Visible=false,Location=new Point(Width-24-140-10-130,Collapsed-50),Size=new Size(130,36),Anchor=AnchorStyles.Bottom|AnchorStyles.Right};
            More.LinkClicked+=(s,e)=>ToggleMore();
            Form.Controls.AddRange(new Control[]{Note,DesktopNow,Details,More,Primary,Secondary});
            Form.AcceptButton=Primary;
        }
        public void ToggleMore() {
            bool open=!Details.Visible; Details.Visible=open;
            Form.ClientSize=new Size(Width,open?Expanded:Collapsed); More.Text=open?"자세히 닫기":"자세히 보기";
        }
        // state: wait=기다림, run=진행 중, done=완료, check=확인 필요, skip=건너뜀. line이 null이면 설명은 그대로 둔다.
        public void Step(int i,string state,string line) {
            if(Form.IsHandleCreated && Form.InvokeRequired) { Form.BeginInvoke((Action)(()=>Step(i,state,line))); return; }
            string mark; Color color;
            if(state=="run") { mark="◐ 진행 중"; color=Color.FromArgb(37,99,235); }
            else if(state=="done") { mark="✔ 완료"; color=Color.FromArgb(21,128,61); }
            else if(state=="check") { mark="! 확인 필요"; color=Color.FromArgb(194,65,12); }
            else if(state=="skip") { mark="– 건너뜀"; color=Color.Gray; }
            else { mark="○ 기다림"; color=Color.Silver; }
            Marks[i].Text=mark; Marks[i].ForeColor=color; if(line!=null) Lines[i].Text=line;
        }
        // 아래 참고 두 줄: Claude Desktop 연결, Codex(선택). null이면 그대로 둔다.
        public void SetNote(string desktop,string codex) {
            if(Form.IsHandleCreated && Form.InvokeRequired) { Form.BeginInvoke((Action)(()=>SetNote(desktop,codex))); return; }
            if(desktop!=null) desktopNote=desktop; if(codex!=null) codexNote=codex;
            Note.Text=String.Join("\r\n",new[]{desktopNote,codexNote}.Where(x=>x!=""));
        }
        public void Detail(string text) {
            if(Form.IsHandleCreated && Form.InvokeRequired) { Form.BeginInvoke((Action)(()=>Detail(text))); return; }
            if(String.IsNullOrEmpty(text)) return;
            Details.AppendText((Details.TextLength>0?"\r\n\r\n────────\r\n":"")+text);
        }
    }
    static string FirstLine(string text) { text=(text??"").Trim(); int n=text.IndexOfAny(new[]{'\r','\n'}); return n<0 ? text : text.Substring(0,n); }
    static int SetupWindow() {
        var v=new SetupView(); bool busy=true; Installed done=null; Action next=null, other=null;
        v.Form.FormClosing+=(s,e)=>{ if(busy) e.Cancel=true; };
        v.Primary.Click+=(s,e)=>{ if(next!=null) next(); };
        v.Secondary.Click+=(s,e)=>{ if(other!=null) other(); };
        Action wait=()=>{ busy=true; v.Primary.Text="기다려 주세요"; v.Primary.Enabled=false; v.Secondary.Visible=false; v.DesktopNow.Enabled=false; next=other=null; };
        Action<string,Action,string,Action> buttons=(primary,primaryAction,secondary,secondaryAction)=>{
            busy=false; v.DesktopNow.Enabled=true;
            v.Primary.Text=primary; v.Primary.Enabled=true; next=primaryAction;
            v.Secondary.Visible=secondary!=null; if(secondary!=null) v.Secondary.Text=secondary; other=secondaryAction;
            v.Primary.Focus();
        };
        Func<bool,Task> ai=null;
        // ②~④: Claude Code 설치 → (Codex는 선택, 함께 설치해 봄) → 로그인 → 준비 확인
        ai=async doLogin=>{
            wait(); v.Head.Text="AI를 준비하고 있어요"; v.Sub.Text="로그인 창이 뜨면 브라우저에서 로그인을 마쳐 주세요.";
            for(int i=1;i<4;i++) v.Step(i,"wait",i==1?"확인하고 있어요…":"");
            string cred=done.Credential; Action login=()=>{ var t=ai(true); }, recheck=()=>{ var t=ai(false); };
            try {
                v.Step(1,"run",null);
                var claude=await Task.Run(()=>InstallClaude(msg=>v.Step(1,"run",msg)));
                v.Step(1,claude.State,claude.Line);
                var codexTask=Task.Run(()=>InstallCodex(msg=>v.SetNote(null,"Codex(선택): "+msg)));
                v.Step(2,"run","로그인 상태를 확인하고 있어요…");
                var engines=await Task.Run(()=>Engines(KeepRead(cred)));
                bool changed=false;
                if(doLogin && !engines["claude"].Ready) {
                    if(engines["claude"].Exe==null) { await codexTask; engines=await Task.Run(()=>Engines(KeepRead(cred))); }
                    var now=engines;
                    // Claude Code가 있으면 그 로그인 창, 없고 아무 AI도 준비 안 됐으면 Codex 로그인 창(LoginAi가 고른다)
                    if(now["claude"].Exe!=null || !AnyReady(now)) { await Task.Run(()=>LoginAi(now,msg=>v.Step(2,"run",msg))); changed=true; }
                }
                string codexDid=await codexTask;
                if(changed || codexDid=="설치했어요.") engines=await Task.Run(()=>Engines(KeepRead(cred)));
                var c=engines["claude"]; bool codexReady=engines["codex"].Ready;
                if(c.Ready) v.Step(2,"done",c.Keep ? "1년 로그인을 쓰고 있어요." : "로그인돼 있어요."+(String.IsNullOrEmpty(c.Plan) ? "" : " ("+c.Plan+")"));
                else if(c.Exe==null) v.Step(2,codexReady?"skip":"check",codexReady ? "Claude Code가 없어 Codex로 답해요." : "Claude Code를 설치한 뒤 로그인할 수 있어요.");
                else v.Step(2,"check",codexReady ? "로그인하지 않았어요. 지금은 Codex로 답해요." : "로그인이 필요해요. 「AI 로그인」을 눌러 브라우저에서 로그인하세요.");
                bool ready; string summary=AiSummary(engines,out ready);
                v.Step(3,ready?"done":"check",ready ? "바탕 화면의 「봄」 동그라미나 Ctrl+Alt+B로 일봄에 물어보세요." : "AI 로그인을 마치면 준비돼요.");
                v.SetNote(null,"Codex(선택): "+(codexDid!="" && !codexReady ? codexDid+" " : "")+CodexLine(engines));
                v.Detail("Claude Code 설치: "+claude.Line+(codexDid!="" ? "\r\nCodex(선택) 설치: "+codexDid : "")+"\r\n\r\n"+summary);
                v.Head.Text=ready ? "연결을 마쳤어요" : "거의 다 됐어요 — 로그인만 남았어요";
                v.Sub.Text=ready ? "이 창을 닫아도 돼요. Windows에 로그인할 때마다 연결이 저절로 켜져요." : "아래 「AI 로그인」을 눌러 주세요. 로그인한 뒤에는 「다시 확인」을 눌러요.";
                bool ok=ready; string said=summary;
                var report=Task.Run(()=>{ try { int n; ReportInstall(Payload(Self(),out n),"ai",ok,said); } catch { } });   // 관리자가 직원 관리에서 본다(기다리지 않음)
                if(ready) buttons("닫기",()=>v.Form.Close(),c.Exe!=null && !c.Ready ? "Claude 로그인" : null,login);
                else buttons("AI 로그인",login,"다시 확인",recheck);
            } catch(Exception ex) {
                v.Step(3,"check","AI를 준비하다 문제가 생겼어요: "+FirstLine(ex.Message)); v.Detail("AI 준비 중 문제\r\n"+ex.Message);
                buttons("AI 로그인",login,"다시 확인",recheck);
            }
        };
        Func<Task> install=null;
        // ①: 일봄 PC 연결(자동 시작)·Claude Code 설정. Claude Desktop이 켜져 있으면 Desktop 설정만 나중에 저절로.
        install=async ()=>{
            wait(); v.Head.Text="이 PC를 일봄에 연결하고 있어요"; v.Sub.Text="Claude는 켜 둔 채로 기다리면 돼요. 보통 1~3분 걸려요.";
            v.Step(0,"run","일봄 서버에 이 PC를 등록하고 있어요…");
            try { done=await Task.Run(()=>Install(null)); }
            catch(Exception ex) {
                v.Step(0,"check",FirstLine(ex.Message)); v.Detail("연결 설정 실패\r\n"+ex.Message);
                v.Head.Text="연결하지 못했어요"; v.Sub.Text="「다시 시도」를 눌러 보고, 그래도 안 되면 「자세히 보기」 내용을 관리자에게 보내 주세요.";
                buttons("다시 시도",()=>{ var t=install(); },null,null);
                return;
            }
            v.Step(0,"done","「봄」 대화와 PC 연결을 등록했어요. Windows에 로그인하면 저절로 켜져요.");
            v.Detail(done.Text);
            if(done.DesktopLater) { v.SetNote("Claude Desktop: 켜져 있어서 연결을 미뤘어요. 다음에 Claude Desktop을 닫았다 열거나 PC를 다시 켜면 저절로 붙어요.",null); v.DesktopNow.Visible=true; }
            else v.SetNote("Claude Desktop: 연결 등록 완료(Claude Desktop을 열면 일봄 도구가 보여요).",null);
            await ai(true);
        };
        // 원하면 지금 바로: Claude Desktop만 닫았다 다시 연다(VS Code·터미널의 Claude Code는 그대로).
        v.DesktopNow.LinkClicked+=async (s,e)=>{
            if(busy || done==null) return;
            if(MessageBox.Show("Claude Desktop을 닫았다가 다시 열어요.\r\n작성 중인 내용이 있으면 먼저 저장하세요.\r\n(VS Code·터미널의 Claude Code는 그대로 둬요.)","일봄 연결 프로그램",MessageBoxButtons.OKCancel,MessageBoxIcon.Information)!=DialogResult.OK) return;
            busy=true; v.DesktopNow.Enabled=false; bool primary=v.Primary.Enabled, secondary=v.Secondary.Enabled; v.Primary.Enabled=v.Secondary.Enabled=false;
            v.SetNote("Claude Desktop: 닫았다 다시 여는 중이에요…",null);
            string cred=done.Credential;
            try {
                string said=await Task.Run(()=>RestartDesktop(cred));
                v.SetNote("Claude Desktop: "+FirstLine(said),null); v.DesktopNow.Visible=false; v.Detail(said);
                var report=Task.Run(()=>{ try { int n; ReportInstall(Payload(Self(),out n),"desktop",true,said); } catch { } });
            } catch(Exception ex) { v.SetNote("Claude Desktop: "+FirstLine(ex.Message),null); }
            finally { busy=false; v.DesktopNow.Enabled=true; v.Primary.Enabled=primary; v.Secondary.Enabled=secondary; }
        };
        v.Form.Shown+=async (s,e)=>await install();
        Application.Run(v.Form); return 0;
    }
}
