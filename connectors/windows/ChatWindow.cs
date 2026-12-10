using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

// PC 대화창: 업무자동화 연결(--worker)이 켜져 있는 동안 알림 영역에 일봄 아이콘을 두고,
// 아이콘·화면 동그라미(Bubble.cs)를 누르거나 Ctrl+Alt+B(이미 쓰이면 Ctrl+Alt+J)를 누르면 대화 전용 창(Edge 앱 창, 없으면 Chrome)을 열고 닫는다.
// 창은 연결 키로 받은 1분짜리 입장 주소로 열려 따로 로그인하지 않는다(server/chat_window.py).
partial class Setup {
    const string ChatTitle = "일봄 대화";
    static ChatHost chatHost;

    [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr hWnd,int id,uint modifiers,uint vk);
    [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr hWnd,int id);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc proc,IntPtr param);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr hWnd,StringBuilder text,int max);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hWnd,int cmd);
    [DllImport("user32.dll")] static extern void SwitchToThisWindow(IntPtr hWnd,bool altTab);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr hWnd,uint msg,IntPtr w,IntPtr l);
    delegate bool EnumProc(IntPtr hWnd,IntPtr param);

    // 알림 영역 아이콘과 단축키를 받는 보이지 않는 창. 연결(--worker)과 같은 프로세스의 UI 스레드에서 돈다.
    class ChatHost : Form {
        readonly string credential; NotifyIcon icon; DateTime launched=DateTime.MinValue; public bool HotkeyOn; public string Hotkey="";
        ChatBubble bubble; ToolStripMenuItem bubbleItem; ContextMenuStrip menu; bool shown;   // shown: 마지막으로 우리가 창을 띄웠다(다음 누름은 내리기)
        System.Windows.Forms.Timer noticeTimer; int lastCount; string noticeLines="";
        string BubbleFile { get { return Path.Combine(Path.GetDirectoryName(credential),"bubble.txt"); } }       // 동그라미 자리
        string HiddenFile { get { return Path.Combine(Path.GetDirectoryName(credential),"bubble-hidden"); } }   // 있으면 동그라미를 숨김
        public ChatHost(string credential) {
            this.credential=credential; ShowInTaskbar=false; FormBorderStyle=FormBorderStyle.None; Opacity=0; Size=new Size(1,1);
            icon=new NotifyIcon{Text=ChatTitle,Visible=false};
            icon.Icon=AppIcon(SystemInformation.SmallIconSize);
            menu=new ContextMenuStrip();
            menu.Items.Add("대화창 열기·닫기",null,(s,e)=>Toggle());
            menu.Items.Add("일봄 전체 화면 열기",null,(s,e)=>OpenFull());
            bubbleItem=new ToolStripMenuItem("화면에 동그라미 보이기",null,(s,e)=>ShowBubble(!bubbleItem.Checked));
            menu.Items.Add(bubbleItem);
            // Claude 로그인이 자주 풀리면: 1년 로그인(Worker.cs KeepLogin). 이미 쓰고 있으면 끄기.
            var keepItem=new ToolStripMenuItem("Claude 로그인 1년 유지…");
            keepItem.Click+=(s,e)=>{
                if(KeepRead(this.credential)!=null) {
                    if(MessageBox.Show("일봄 작업에 쓰는 Claude 1년 로그인을 끌까요? 끄면 이 PC의 일반 Claude Code 로그인으로 돌아가요.",ChatTitle,MessageBoxButtons.YesNo)==DialogResult.Yes) KeepDrop(this.credential);
                    return;
                }
                string cred=this.credential; new Thread(()=>{ KeepLogin(ClaudeEngine(),cred); }){IsBackground=true}.Start();
            };
            menu.Items.Add(keepItem);
            menu.Opening+=(s,e)=>{ keepItem.Text=KeepRead(this.credential)!=null?"Claude 1년 로그인 끄기":"Claude 로그인 1년 유지…"; };
            icon.ContextMenuStrip=menu;
            icon.MouseClick+=(s,e)=>{ if(e.Button==MouseButtons.Left) Toggle(); };
        }
        protected override void SetVisibleCore(bool value) { if(!IsHandleCreated) CreateHandle(); base.SetVisibleCore(false); }
        protected override void OnHandleCreated(EventArgs e) {
            base.OnHandleCreated(e);
            // Ctrl+Alt+B(봄). Ctrl+Alt+Space는 Claude Desktop의 빠른 입력이 쓴다. 이미 쓰는 프로그램이 있으면 Ctrl+Alt+J.
            foreach(var k in new[]{new{vk=0x42u,name="Ctrl+Alt+B"},new{vk=0x4Au,name="Ctrl+Alt+J"}}) {
                if(RegisterHotKey(Handle,1,0x0002|0x0001|0x4000,k.vk)) { HotkeyOn=true; Hotkey=k.name; break; }   // 누르고 있어도 한 번
            }
            icon.Text=HotkeyOn?ChatTitle+" ("+Hotkey+")":ChatTitle;
            icon.Visible=true;
            try { bubble=new ChatBubble(this,BubbleFile,Hotkey); ShowBubble(!File.Exists(HiddenFile)); } catch { bubble=null; }
            noticeTimer=new System.Windows.Forms.Timer{Interval=5000}; noticeTimer.Tick+=(ts,te)=>{ noticeTimer.Interval=60000; CheckNotices(); }; noticeTimer.Start();
        }
        // 알림: 마지막으로 대화창을 연 뒤 새로 생긴 메일·검토 대기·맡긴 일·주간보고 수정 요청 수(server/notices.py). 1분마다, 네트워크는 UI 밖에서.
        void CheckNotices() {
            ThreadPool.QueueUserWorkItem(_=>{
                try {
                    var config=Credential(credential);
                    var data=Obj(Api(S(config,"url"),S(config,"token"),"/api/connector/notices",new {},10000));
                    int count=Convert.ToInt32(data["count"]); var items=(data["items"] as object[])??new object[0];
                    var lines=items.OfType<Dictionary<string,object>>().Select(x=>S(x,"label")+" · "+S(x,"title")+(S(x,"project")==""?"":" ("+S(x,"project")+")")).ToList();
                    if(count>lines.Count) lines.Add("외 "+(count-lines.Count)+"건");
                    BeginInvoke((Action)(()=>SetNotices(count,lines)));
                } catch { }
            });
        }
        void SetNotices(int count,List<string> lines) {
            noticeLines=String.Join(Environment.NewLine,lines.Take(6));
            if(bubble!=null) bubble.SetBadge(count,noticeLines);
            string t=ChatTitle+(count>0?" · 알림 "+count+"건":"")+(HotkeyOn?" ("+Hotkey+")":"");
            icon.Text=t.Length>63?t.Substring(0,63):t;
            if(count>lastCount && lines.Count>0) icon.ShowBalloonTip(6000,"일봄 알림 "+count+"건",String.Join(Environment.NewLine,lines.Take(3)),ToolTipIcon.Info);
            lastCount=count;
        }
        // 대화창을 열면 「봤음」: 숫자를 지운다.
        void MarkSeen() {
            if(lastCount==0) return;
            SetNotices(0,new List<string>());
            ThreadPool.QueueUserWorkItem(_=>{ try { var config=Credential(credential); Api(S(config,"url"),S(config,"token"),"/api/connector/notices/seen",new {}); } catch { } });
        }
        // 동그라미 보이기·숨기기(그 PC에 기억). 숨겨도 알림 영역 아이콘·단축키는 그대로.
        public void ShowBubble(bool on) {
            bubbleItem.Checked=on && bubble!=null;
            if(bubble!=null) { if(on) bubble.Show(); else bubble.Hide(); }
            try { if(on) File.Delete(HiddenFile); else File.WriteAllText(HiddenFile,"1"); } catch { }
        }
        public void ShowMenu(Point at) { menu.Show(at); }
        protected override void WndProc(ref Message m) { if(m.Msg==0x0312) Toggle(); base.WndProc(ref m); }
        protected override void Dispose(bool disposing) {
            if(disposing) { try { if(IsHandleCreated) UnregisterHotKey(Handle,1); } catch {} if(noticeTimer!=null) noticeTimer.Dispose(); icon.Visible=false; icon.Dispose(); if(bubble!=null) bubble.Dispose(); }
            base.Dispose(disposing);
        }
        public void Tip(string text) { try { icon.ShowBalloonTip(6000,ChatTitle,text,ToolTipIcon.Info); } catch { } }
        public void Quit() { icon.Visible=false; if(bubble!=null) bubble.Hide(); Close(); }
        public void Toggle() {
            try {
                IntPtr found=FindChat(); string title=found==IntPtr.Zero?"":Title(found);
                if(found!=IntPtr.Zero && title.Contains("로그인 필요")) { PostMessage(found,0x0010,IntPtr.Zero,IntPtr.Zero); found=IntPtr.Zero; }   // 세션이 끝난 창은 닫고 새로 연다
                if(found!=IntPtr.Zero) {
                    if(!IsIconic(found) && (GetForegroundWindow()==found || shown)) { ShowWindow(found,6); shown=false; }   // 떠 있으면 내린다
                    else {
                        ShowWindow(found,9); SetForegroundWindow(found); shown=true; MarkSeen();
                        if(GetForegroundWindow()!=found) SwitchToThisWindow(found,true);   // Windows가 다른 프로그램의 앞으로 가져오기를 막을 때
                    }
                    return;
                }
                if((DateTime.UtcNow-launched).TotalSeconds<8) return;   // 여는 중(창 제목이 아직 없음)
                launched=DateTime.UtcNow; shown=true; MarkSeen();
                OpenWindow(ChatUrl(credential));
            } catch(Exception ex) {
                icon.ShowBalloonTip(5000,ChatTitle,"대화창을 열지 못했어요. 회사 서버 연결을 확인하세요. ("+ex.Message+")",ToolTipIcon.Warning);
            }
        }
        void OpenFull() {
            try { var config=Credential(credential); Process.Start(new ProcessStartInfo(S(config,"url").TrimEnd('/')+"/automation/"){UseShellExecute=true}); } catch {}
        }
        public void OpenWindow(string url) {
            string browser=FindBrowser();
            if(browser==null) { Process.Start(new ProcessStartInfo(url){UseShellExecute=true}); return; }
            // 화면 픽셀로 자리를 정하고, 브라우저에는 배율로 나눈 값(DIP)을 넘긴다.
            float k=DpiScale(); var area=Screen.PrimaryScreen.WorkingArea;
            int w=(int)Math.Min(520*k,area.Width), h=(int)Math.Min(820*k,area.Height), gap=(int)(10*k);
            int x=area.Right-w-gap, y=Math.Max(area.Top,area.Bottom-h-gap);
            if(bubble!=null && bubble.Visible) {   // 동그라미 바로 위에(공간이 모자라면 왼쪽에) 열어 동그라미가 입력칸을 가리지 않게
                var r=bubble.Bounds; area=Screen.FromRectangle(r).WorkingArea;
                w=(int)Math.Min(520*k,area.Width); h=(int)Math.Min(820*k,area.Height);
                int room=r.Top-gap-area.Top;
                if(room>=420*k) { h=Math.Min(h,room); x=Math.Max(area.Left,Math.Min(r.Right-w,area.Right-w)); y=r.Top-gap-h; }
                else { x=Math.Max(area.Left,r.Left-gap-w); y=Math.Max(area.Top,Math.Min(r.Bottom-h,area.Bottom-h)); }
            }
            string profile=Path.Combine(Path.GetDirectoryName(credential),"chatwindow"); Directory.CreateDirectory(profile);
            var args=new[]{"--app="+url,"--user-data-dir="+profile,"--window-size="+(int)(w/k)+","+(int)(h/k),"--window-position="+(int)(x/k)+","+(int)(y/k),
                "--no-first-run","--no-default-browser-check","--disable-sync","--disable-features=Translate,msImplicitSignin,msEdgeSyncConsent,msEdgeSyncInfoBubble,msSigninPromo"};
            Process.Start(new ProcessStartInfo(browser,String.Join(" ",args.Select(Quote))){UseShellExecute=false});
        }
    }

    // 연결 키로 받은 1분짜리 한 번 쓰는 입장 주소 (server/chat_window.py).
    static string ChatUrl(string credential) {
        var config=Credential(credential);
        string path=S(Obj(Api(S(config,"url"),S(config,"token"),"/api/connector/chat-login",new {})),"path");
        if(!path.StartsWith("/chat/open?code=")) throw new Exception("입장 주소가 올바르지 않아요.");
        return S(config,"url").TrimEnd('/')+path;
    }
    // --chat <연결 파일>: 알림 영역 없이 대화창만 한 번 연다(바로 가기·지원용).
    static int OpenChatOnce(string credential) {
        try {
            IntPtr found=FindChat();   // 이미 열려 있으면 앞으로
            if(found!=IntPtr.Zero && !Title(found).Contains("로그인 필요")) { ShowWindow(found,9); SetForegroundWindow(found); if(GetForegroundWindow()!=found) SwitchToThisWindow(found,true); return 0; }
            if(found!=IntPtr.Zero) PostMessage(found,0x0010,IntPtr.Zero,IntPtr.Zero);
            using(var host=new ChatHost(credential)) host.OpenWindow(ChatUrl(credential)); return 0;
        } catch { return 1; }
    }
    // exe에 넣은 일봄 아이콘(ilbom.ico)에서 맞는 크기를 꺼낸다. 없으면 exe 아이콘.
    static Icon AppIcon(Size size) {
        try { using(var s=Assembly.GetExecutingAssembly().GetManifestResourceStream("ilbom.ico")) if(s!=null) return new Icon(s,size); } catch { }
        try { return Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch { return SystemIcons.Application; }
    }
    // 시작 메뉴의 「일봄 대화」 바로 가기. 찾아서 작업 표시줄에 고정할 수 있다. 연결이 켜질 때마다 맞춰 둔다.
    static void EnsureShortcut(string credential) {
        try {
            string dir=Environment.GetFolderPath(Environment.SpecialFolder.Programs), link=Path.Combine(dir,ChatTitle+".lnk");
            string exe=Assembly.GetExecutingAssembly().Location;
            var type=Type.GetTypeFromProgID("WScript.Shell"); if(type==null) return;
            object shell=Activator.CreateInstance(type);
            object sc=type.InvokeMember("CreateShortcut",BindingFlags.InvokeMethod,null,shell,new object[]{link});
            Action<string,object> set=(name,value)=>sc.GetType().InvokeMember(name,BindingFlags.SetProperty,null,sc,new[]{value});
            set("TargetPath",exe); set("Arguments","--chat "+Quote(credential)); set("IconLocation",exe+",0");
            set("Description","일봄 대화창 열기 (Ctrl+Alt+B)"); set("WorkingDirectory",Path.GetDirectoryName(exe));
            sc.GetType().InvokeMember("Save",BindingFlags.InvokeMethod,null,sc,null);
        } catch { }
    }
    static string Title(IntPtr hWnd) { var b=new StringBuilder(256); GetWindowText(hWnd,b,b.Capacity); return b.ToString(); }
    static IntPtr FindChat() {
        IntPtr hit=IntPtr.Zero;
        EnumWindows((h,p)=>{ if(IsWindowVisible(h) && Title(h).StartsWith(ChatTitle)) { hit=h; return false; } return true; },IntPtr.Zero);
        return hit;
    }
    static string FindBrowser() {
        foreach(var exe in new[]{"msedge.exe","chrome.exe"}) {
            foreach(var root in new[]{Registry.CurrentUser,Registry.LocalMachine}) {
                try { using(var k=root.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\App Paths\"+exe)) { var v=k==null?null:Convert.ToString(k.GetValue("")); if(!String.IsNullOrEmpty(v) && File.Exists(v.Trim('"'))) return v.Trim('"'); } } catch {}
            }
        }
        foreach(var dir in new[]{Environment.SpecialFolder.ProgramFilesX86,Environment.SpecialFolder.ProgramFiles}) {
            string p=Path.Combine(Environment.GetFolderPath(dir),@"Microsoft\Edge\Application\msedge.exe"); if(File.Exists(p)) return p;
        }
        return null;
    }
    // 연결(--worker)이 시작할 때 부른다. 아이콘이 어떤 이유로 실패해도 업무자동화 연결은 그대로 돈다.
    static void StartChatTray(string credential) {
        EnsureShortcut(credential);
        var ui=new Thread(()=>{
            try {
                try { SetProcessDPIAware(); } catch { }   // 동그라미가 고해상도 화면에서 흐려지지 않게(이 프로세스의 화면은 알림 영역·동그라미뿐)
                Application.EnableVisualStyles();
                using(var host=new ChatHost(credential)) { chatHost=host; Application.Run(host); }
            } catch { } finally { chatHost=null; }
        });
        ui.SetApartmentState(ApartmentState.STA); ui.IsBackground=true; ui.Start();
    }
    // 알림 영역에 한 번 알린다(자동 업데이트 결과 등). 아이콘이 없으면 조용히 넘어간다.
    static void TrayTip(string text) {
        var host=chatHost; if(host==null) return;
        try { host.BeginInvoke((Action)(()=>host.Tip(text))); } catch { }
    }
    static void StopChatTray() {
        var host=chatHost; if(host==null) return;
        try { host.BeginInvoke((Action)host.Quit); } catch { }
    }
}
