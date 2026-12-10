using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Reflection;
using System.Security.Cryptography;
using System.Threading;

// 자동 업데이트 (docs/v3-design.md 3장, 2.13.0부터).
// PC 연결(--worker)이 서버 확인 요청의 답에서 새 버전 안내를 받으면, 서명된 기본 exe를 받아 같은 자리에 바꿔 끼운다.
//  - 받는 곳: 설치할 때 저장한 서버 주소뿐. 받는 파일에는 연결 키가 없다(연결 키는 이 폴더의 code.dat 그대로).
//  - 믿는 것: 이 exe 안의 공개 열쇠로 확인한 서명뿐. 서버가 준 크기·sha256·버전은 서명된 글에 들어 있다.
//  - 경로가 그대로라 자동 시작 등록과 Claude 설정은 건드리지 않는다. Claude를 끌 필요도 없다.
//  - 새 exe가 뜨지 않거나 서버에 닿지 못하면 이전 exe로 되돌린다.
// 설치 폴더의 파일: GailabConnector.exe(지금) · GailabConnector.old.exe(이전) · update.json(바꾼 뒤 확인 전) · update-last.json(마지막 결과)
partial class Setup {
    const string UpdateHead="ilbom-connector-update";
    const long UpdateMaxBytes=40L*1024*1024;
    // 시험에서만: 이 환경 변수가 있으면 다른 이름의 연결로 돌고(실제 PC 연결과 부딪히지 않음) 알림 영역 아이콘을 띄우지 않는다.
    static bool WorkerTest { get { return !String.IsNullOrEmpty(Environment.GetEnvironmentVariable("GAILAB_TEST_WORKER_KEY")); } }
    static int UpdateSeconds(string name,int normal) {
        int value; string text=Environment.GetEnvironmentVariable("GAILAB_TEST_UPDATE_"+name);
        return WorkerTest && Int32.TryParse(text,out value) ? value : normal;
    }
    static string UpdateKeyXml() {
        string test=Environment.GetEnvironmentVariable("GAILAB_TEST_UPDATE_KEY");
        if(WorkerTest && !String.IsNullOrEmpty(test)) return File.ReadAllText(test,Utf8);
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("update-key.xml")) {
            if(stream==null) return null;
            using(var reader=new StreamReader(stream,Utf8)) return reader.ReadToEnd();
        }
    }
    static readonly System.Text.RegularExpressions.Regex VersionShape=new System.Text.RegularExpressions.Regex(@"\A\d{1,3}\.\d{1,3}\.\d{1,3}\z");
    static int CompareVersion(string a,string b) {
        var x=a.Split('.').Select(Int32.Parse).ToArray(); var y=b.Split('.').Select(Int32.Parse).ToArray();
        for(int i=0;i<3;i++) if(x[i]!=y[i]) return x[i]<y[i] ? -1 : 1;
        return 0;
    }
    static string UpdateFile(string credential,string name) { return Path.Combine(Path.GetDirectoryName(Path.GetFullPath(credential)),name); }
    static Dictionary<string,object> ReadJsonFile(string path) { try { return File.Exists(path) ? Read(File.ReadAllText(path,Utf8)) : null; } catch { return null; } }
    static void WriteJsonFile(string path,Dictionary<string,object> value) { File.WriteAllText(path,Json.Serialize(value),Utf8); }
    static string Text(Dictionary<string,object> o,string key) { object v; return o!=null && o.TryGetValue(key,out v) && v!=null ? Convert.ToString(v) : ""; }

    // 받은 파일을 써도 되는지. 되면 null, 안 되면 까닭.
    static string UpdateProblem(byte[] data,string version,string sha,long size,string signature,string current) {
        if(!VersionShape.IsMatch(version ?? "") || !VersionShape.IsMatch(current ?? "") || CompareVersion(version,current)<=0) return "지금보다 높은 버전이 아니에요.";
        if(data.LongLength!=size) return "받은 파일 크기가 달라요.";
        string actual; using(var hash=SHA256.Create()) actual=BitConverter.ToString(hash.ComputeHash(data)).Replace("-","").ToLowerInvariant();
        if(!String.Equals(actual,sha,StringComparison.Ordinal)) return "받은 파일이 깨졌어요.";
        string xml=UpdateKeyXml();
        if(String.IsNullOrEmpty(xml)) return "이 연결 프로그램에는 서명을 확인할 열쇠가 없어요.";
        try {
            using(var rsa=new RSACryptoServiceProvider()) {
                rsa.FromXmlString(xml.Trim());
                byte[] text=Utf8.GetBytes(UpdateHead+"\n"+version+"\n"+sha+"\n"+size);
                if(!rsa.VerifyData(text,CryptoConfig.MapNameToOID("SHA256"),Convert.FromBase64String(signature ?? ""))) return "서명이 맞지 않아요.";
            }
        } catch { return "서명을 확인하지 못했어요."; }
        return null;
    }
    static byte[] UpdateDownload(Dictionary<string,object> config,long size) {
        var req=(HttpWebRequest)WebRequest.Create(new Uri(new Uri(S(config,"url")),"/api/connector/update/file"));
        req.Method="GET"; req.AllowAutoRedirect=false; req.Timeout=30000; req.ReadWriteTimeout=120000;
        req.Headers["Authorization"]="Bearer "+S(config,"token"); req.Headers["X-Gailab-Connector"]=Version;
        using(var res=(HttpWebResponse)req.GetResponse()) {
            if((int)res.StatusCode!=200) throw new Exception("서버가 파일을 주지 않았어요.");
            using(var stream=res.GetResponseStream()) using(var copy=new MemoryStream()) {
                byte[] buffer=new byte[81920]; int n;
                while((n=stream.Read(buffer,0,buffer.Length))>0) { copy.Write(buffer,0,n); if(copy.Length>size) throw new Exception("받은 파일 크기가 달라요."); }
                return copy.ToArray();
            }
        }
    }
    static void UpdateFailed(string credential,string version,string reason) {
        try { WriteJsonFile(UpdateFile(credential,"update-last.json"),new Dictionary<string,object>{{"version",version},{"ok",false},{"reason",reason ?? ""},{"from",Version},{"at",DateTime.UtcNow.ToString("o")},{"reported",false}}); } catch { }
    }
    // 실행 중인 exe는 지울 수 없지만 이름은 바꿀 수 있다. 못 지운 이전 파일은 다른 이름으로 치워 두고 다음에 지운다.
    static void UpdateSetAside(string path) {
        if(!File.Exists(path)) return;
        try { File.Delete(path); } catch { File.Move(path,Path.Combine(Path.GetDirectoryName(path),"GailabConnector.stale-"+Guid.NewGuid().ToString("N")+".exe")); }
    }
    static void UpdateSweep(string credential) {
        try { foreach(var f in Directory.GetFiles(Path.GetDirectoryName(Path.GetFullPath(credential)),"GailabConnector.stale-*.exe")) { try { File.Delete(f); } catch { } } } catch { }
        try { File.Delete(UpdateFile(credential,"GailabConnector.new")); } catch { }
    }

    // 안내받은 새 버전을 받아 바꿔 끼운다. 바꿨으면 true(이 프로세스는 물러나고 새 exe가 이어받는다).
    static bool TryUpdate(Dictionary<string,object> config,string credential,Dictionary<string,object> offer) {
        string exe=UpdateFile(credential,"GailabConnector.exe"), fresh=UpdateFile(credential,"GailabConnector.new"), old=UpdateFile(credential,"GailabConnector.old.exe");
        string version=Text(offer,"version");
        if(!VersionShape.IsMatch(version) || !File.Exists(exe)) return false;
        // 설치 폴더에서 도는 PC 연결만 스스로 바꾼다(다른 곳에서 띄운 것은 건드리지 않는다).
        if(!WorkerTest && !String.Equals(Path.GetFullPath(Assembly.GetExecutingAssembly().Location),exe,StringComparison.OrdinalIgnoreCase)) return false;
        var last=ReadJsonFile(UpdateFile(credential,"update-last.json"));
        if(last!=null && Text(last,"version")==version) {
            if(Text(last,"ok")=="True") return false;   // 이미 받은 버전을 또 받지 않는다
            DateTime at;
            if(DateTime.TryParse(Text(last,"at"),null,System.Globalization.DateTimeStyles.RoundtripKind,out at) && (DateTime.UtcNow-at.ToUniversalTime()).TotalSeconds<UpdateSeconds("RETRY",6*3600)) return false;
        }
        string problem;
        try {
            long size=Convert.ToInt64(offer["size"]);
            if(size<1 || size>UpdateMaxBytes) problem="새 버전 파일 크기가 이상해요.";
            else {
                byte[] data=UpdateDownload(config,size);
                problem=UpdateProblem(data,version,Text(offer,"sha256"),size,Text(offer,"signature"),Version);
                if(problem==null) {
                    File.WriteAllBytes(fresh,data);
                    UpdateSetAside(old);
                    File.Move(exe,old);
                    try { File.Move(fresh,exe); } catch { File.Move(old,exe); throw; }
                    WriteJsonFile(UpdateFile(credential,"update.json"),new Dictionary<string,object>{{"version",version},{"from",Version},{"sha256",Text(offer,"sha256")},{"at",DateTime.UtcNow.ToString("o")}});
                    return true;
                }
            }
        } catch(Exception ex) { problem="새 버전을 받지 못했어요: "+ex.Message; }
        try { File.Delete(fresh); } catch { }
        UpdateFailed(credential,version,problem);
        return false;
    }
    // 이전 exe를 제자리에 돌려놓는다.
    static bool UpdateRevert(string credential) {
        string exe=UpdateFile(credential,"GailabConnector.exe"), old=UpdateFile(credential,"GailabConnector.old.exe");
        if(!File.Exists(old)) return false;
        if(File.Exists(exe)) File.Move(exe,Path.Combine(Path.GetDirectoryName(exe),"GailabConnector.stale-"+Guid.NewGuid().ToString("N")+".exe"));
        File.Move(old,exe);
        try { File.Delete(UpdateFile(credential,"update.json")); } catch { }
        return true;
    }
    static Process UpdateSpawn(string credential) {
        if(!WorkerTest) Thread.Sleep(1500);   // 물러나는 쪽의 알림 영역 아이콘·단축키(Ctrl+Alt+B)가 풀린 뒤에 띄운다
        return Process.Start(new ProcessStartInfo(UpdateFile(credential,"GailabConnector.exe"),"--worker "+Quote(credential)) { UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden });
    }
    // 바꿔 끼운 뒤(연결 잠금은 이미 놓았다): 새 exe를 띄우고, 그 exe가 서버 확인까지 마칠 때(update.json 이 사라질 때)까지 지켜본다.
    //  - 20초 안에 연결을 잡지 못하거나 중간에 죽으면 되돌린다.
    //  - 2분이 지나도 확인을 못 마쳤는데 이 프로세스(이전 버전)는 서버에 닿으면 새 버전 고장으로 보고 되돌린다. 닿지 않으면 네트워크 문제라 더 기다린다.
    // 되돌린 뒤에는 이 프로세스가 계속 일한다.
    static int UpdateHandOver(string credential) {
        string pendingFile=UpdateFile(credential,"update.json");
        string version=Text(ReadJsonFile(pendingFile),"version"), problem=null;
        Process fresh=null;
        try {
            fresh=UpdateSpawn(credential);
            DateTime started=DateTime.UtcNow, watch=DateTime.UtcNow; bool up=false;
            while(problem==null) {
                Thread.Sleep(500);
                if(!File.Exists(pendingFile)) return 0;   // 새 exe가 서버 확인을 마쳤다
                if(fresh.HasExited) { problem="새 버전이 뜨지 않아 이전 버전으로 되돌렸어요."; break; }
                if(!up) {
                    using(var mutex=new Mutex(false,WorkerKey)) {
                        bool free=false; try { free=mutex.WaitOne(0); } catch(AbandonedMutexException) { free=true; }
                        if(free) mutex.ReleaseMutex(); else { up=true; watch=DateTime.UtcNow; }
                    }
                    if(!up && (DateTime.UtcNow-started).TotalSeconds>=UpdateSeconds("START",20)) problem="새 버전이 뜨지 않아 이전 버전으로 되돌렸어요.";
                } else if((DateTime.UtcNow-watch).TotalSeconds>=UpdateSeconds("WATCH",120)) {
                    if(Ping(credential)==0) problem="새 버전이 서버에 연결하지 못해 이전 버전으로 되돌렸어요.";
                    else watch=DateTime.UtcNow;
                }
            }
        } catch { if(problem==null) problem="새 버전을 띄우지 못해 이전 버전으로 되돌렸어요."; }
        try { if(fresh!=null && !fresh.HasExited) { fresh.Kill(); fresh.WaitForExit(5000); } } catch { }
        try { UpdateRevert(credential); } catch { }
        UpdateFailed(credential,version,problem);
        return Worker(credential);
    }
    // update.json 이 가리키는 새 exe가 지금 이 프로세스인가(파일 내용으로 본다). 되돌리기에 실패해 이전 exe가 다시 일하는 경우를 가른다.
    static bool UpdateIsMe(Dictionary<string,object> pending) {
        try {
            using(var hash=SHA256.Create()) using(var file=new FileStream(Assembly.GetExecutingAssembly().Location,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete))
                return BitConverter.ToString(hash.ComputeHash(file)).Replace("-","").ToLowerInvariant()==Text(pending,"sha256");
        } catch { return false; }
    }
    // PC 연결이 시작할 때: 확인을 기다리는 새 exe로 뜬 것이면 true. 이전 exe인데 update.json 이 남아 있으면(되돌리기가 덜 끝남) 마저 되돌린다.
    static bool UpdatePending(string credential) {
        var pending=ReadJsonFile(UpdateFile(credential,"update.json"));
        if(pending==null) return false;
        if(UpdateIsMe(pending)) return true;
        try { if(UpdateRevert(credential)) UpdateFailed(credential,Text(pending,"version"),"새 버전이 뜨지 않아 이전 버전으로 되돌렸어요."); } catch { }
        return false;
    }
    // 새 exe로 떴는데 오래 서버에 닿지 못할 때: 이전 exe는 닿는지 물어본다(네트워크가 끊긴 것과 새 버전이 고장 난 것을 가른다).
    static bool UpdateOldReaches(string credential) {
        string old=UpdateFile(credential,"GailabConnector.old.exe");
        if(!File.Exists(old)) return false;
        try {
            using(var p=Process.Start(new ProcessStartInfo(old,"--ping "+Quote(credential)) { UseShellExecute=false,CreateNoWindow=true,WindowStyle=ProcessWindowStyle.Hidden })) {
                if(!p.WaitForExit(40000)) { try { p.Kill(); } catch { } return false; }
                return p.ExitCode==0;
            }
        } catch { return false; }
    }
    static int Ping(string credential) {
        try { var config=Credential(credential); Call(S(config,"url"),S(config,"token"),"whoami",new {}); return 0; } catch { return 1; }
    }
    // 서버 확인에 성공한 뒤 부른다: 방금 바꾼 버전이면 「잘 떴어요」를, 지난 실패가 있으면 그 까닭을 한 번 알린다.
    static void UpdateReport(Dictionary<string,object> config,string credential) {
        string pendingFile=UpdateFile(credential,"update.json"), lastFile=UpdateFile(credential,"update-last.json");
        var pending=ReadJsonFile(pendingFile);
        if(pending!=null && !UpdateIsMe(pending)) pending=null;   // 새 exe 자신만 「잘 떴어요」를 알린다
        if(pending!=null) {
            string version=Text(pending,"version");
            Api(S(config,"url"),S(config,"token"),"/api/connector/update/result",new { version=version,ok=true,reason="",from=Text(pending,"from") });
            WriteJsonFile(lastFile,new Dictionary<string,object>{{"version",version},{"ok",true},{"reason",""},{"from",Text(pending,"from")},{"at",DateTime.UtcNow.ToString("o")},{"reported",true}});
            File.Delete(pendingFile);
            TrayTip("일봄 연결 프로그램이 새 버전("+Version+")으로 바뀌었어요.");
            return;
        }
        var last=ReadJsonFile(lastFile);
        if(last!=null && Text(last,"ok")=="False" && Text(last,"reported")=="False") {
            Api(S(config,"url"),S(config,"token"),"/api/connector/update/result",new { version=Text(last,"version"),ok=false,reason=Text(last,"reason"),from=Text(last,"from") });
            last["reported"]=true; WriteJsonFile(lastFile,last);
        }
    }
}
