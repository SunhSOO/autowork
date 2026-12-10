using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Windows.Forms;

// 화면 동그라미: 바탕 화면 위에 늘 떠 있는 일봄 단추(로봇 아이콘 bubble.png). 누르면 대화창을 열고 닫고, 끌어서 옮기면 그 자리를 기억한다.
// 다른 창의 입력을 빼앗지 않고(WS_EX_NOACTIVATE), Alt+Tab·작업 표시줄에 나오지 않는다(WS_EX_TOOLWINDOW).
// 가장자리를 부드럽게 그리려고 층 창(UpdateLayeredWindow, 픽셀마다 투명도)으로 그린다.
partial class Setup {
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr hWnd);
    [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr hWnd,IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
    [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc,IntPtr obj);
    [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr obj);
    [DllImport("user32.dll")] static extern bool UpdateLayeredWindow(IntPtr hwnd,IntPtr dst,ref PointI ptDst,ref SizeI size,IntPtr src,ref PointI ptSrc,int key,ref Blend blend,int flags);
    [StructLayout(LayoutKind.Sequential)] struct PointI { public int X,Y; }
    [StructLayout(LayoutKind.Sequential)] struct SizeI { public int W,H; }
    [StructLayout(LayoutKind.Sequential,Pack=1)] struct Blend { public byte Op,Flags,Alpha,Format; }

    static float DpiScale() { try { using(var g=Graphics.FromHwnd(IntPtr.Zero)) return g.DpiX/96f; } catch { return 1f; } }

    class ChatBubble : Form {
        readonly ChatHost host; readonly string file; readonly int D; readonly ToolTip tip=new ToolTip();
        bool down, dragging, hover; Point start, origin; int badge; string hint;
        public ChatBubble(ChatHost host,string file,string hint) {
            this.host=host; this.file=file; this.hint=hint;
            float k=DpiScale(); D=(int)(56*k); int box=D+(int)(16*k);
            FormBorderStyle=FormBorderStyle.None; ShowInTaskbar=false; StartPosition=FormStartPosition.Manual; TopMost=true;
            Size=new Size(box,box); Location=SavedPlace() ?? DefaultPlace();
            tip.SetToolTip(this,ChatTitle+(hint==""?"":" ("+hint+")")+" · 끌어서 옮기기");
        }
        // 빨간 알림 수와 풍선 도움말(새로 생긴 일 목록).
        public void SetBadge(int count,string lines) {
            badge=count; Draw();
            tip.SetToolTip(this,ChatTitle+(hint==""?"":" ("+hint+")")+(count>0?Environment.NewLine+lines:" · 끌어서 옮기기"));
        }
        protected override CreateParams CreateParams { get { var cp=base.CreateParams; cp.ExStyle|=0x80000|0x80|0x8|0x08000000; return cp; } }   // 층·도구 창·맨 위·누르면 앞으로 오지 않음
        protected override bool ShowWithoutActivation { get { return true; } }
        protected override void OnHandleCreated(EventArgs e) { base.OnHandleCreated(e); Draw(); }
        protected override void OnMouseEnter(EventArgs e) { hover=true; Draw(); base.OnMouseEnter(e); }
        protected override void OnMouseLeave(EventArgs e) { hover=false; Draw(); base.OnMouseLeave(e); }
        protected override void OnMouseDown(MouseEventArgs e) {
            if(e.Button==MouseButtons.Left) { down=true; dragging=false; start=Cursor.Position; origin=Location; }
            base.OnMouseDown(e);
        }
        protected override void OnMouseMove(MouseEventArgs e) {
            if(down) {
                var p=Cursor.Position; int dx=p.X-start.X, dy=p.Y-start.Y;
                if(!dragging && Math.Abs(dx)+Math.Abs(dy)>5) dragging=true;
                if(dragging) Location=new Point(origin.X+dx,origin.Y+dy);
            }
            base.OnMouseMove(e);
        }
        protected override void OnMouseUp(MouseEventArgs e) {
            if(e.Button==MouseButtons.Left && down) {
                down=false;
                if(dragging) { Location=KeepOnScreen(Location); Save(); } else host.Toggle();
                dragging=false;
            } else if(e.Button==MouseButtons.Right) host.ShowMenu(Cursor.Position);
            base.OnMouseUp(e);
        }
        // 저장한 자리: 「x,y」. 그 자리가 지금 화면 밖이면(모니터를 뺐을 때) 기본 자리로.
        Point? SavedPlace() {
            try {
                var v=File.ReadAllText(file).Trim().Split(','); var p=new Point(int.Parse(v[0]),int.Parse(v[1]));
                return Screen.AllScreens.Any(s=>s.WorkingArea.Contains(new Rectangle(p,Size))) ? (Point?)p : null;
            } catch { return null; }
        }
        Point DefaultPlace() { var a=Screen.PrimaryScreen.WorkingArea; int m=(int)(14*DpiScale()); return new Point(a.Right-Width-m,a.Bottom-Height-m); }
        Point KeepOnScreen(Point p) {
            var a=Screen.FromPoint(new Point(p.X+Width/2,p.Y+Height/2)).WorkingArea;
            return new Point(Math.Max(a.Left,Math.Min(p.X,a.Right-Width)),Math.Max(a.Top,Math.Min(p.Y,a.Bottom-Height)));
        }
        void Save() { try { File.WriteAllText(file,Left+","+Top); } catch { } }
        void Draw() {
            if(!IsHandleCreated) return;
            using(var bmp=RenderBubble(Width,D,hover,badge)) {
                IntPtr screen=GetDC(IntPtr.Zero), mem=CreateCompatibleDC(screen), hb=bmp.GetHbitmap(Color.FromArgb(0)), old=SelectObject(mem,hb);
                try {
                    var size=new SizeI{W=bmp.Width,H=bmp.Height}; var src=new PointI(); var dst=new PointI{X=Left,Y=Top};
                    var blend=new Blend{Op=0,Flags=0,Alpha=255,Format=1};
                    UpdateLayeredWindow(Handle,screen,ref dst,ref size,mem,ref src,0,ref blend,2);
                } finally { SelectObject(mem,old); DeleteObject(hb); DeleteDC(mem); ReleaseDC(IntPtr.Zero,screen); }
            }
        }
        protected override void Dispose(bool disposing) { if(disposing) tip.Dispose(); base.Dispose(disposing); }
    }
    // 동그라미 그림 한 장(그림자·아이콘·빨간 알림 수). 화면에 띄우지 않고 시험할 때도 쓴다(--test-bubble).
    static Bitmap RenderBubble(int box,int D,bool hover,int badge) {
        var bmp=new Bitmap(box,box,PixelFormat.Format32bppArgb); int Width=box;
        using(var g=Graphics.FromImage(bmp)) {
            g.SmoothingMode=SmoothingMode.AntiAlias; g.Clear(Color.Transparent);
            int pad=(Width-D)/2;
            float rad=D*0.27f; int dy=(int)(3*DpiScale());   // 둥근 네모 아이콘(bubble.png)의 모서리 반지름
            for(int i=7;i>=1;i--) using(var s=new SolidBrush(Color.FromArgb(9,20,10,40))) using(var sh=RoundRect(pad-i,pad-i+dy,D+2*i,D+2*i,rad+i)) g.FillPath(s,sh);   // 그림자
            var icon=BubbleIcon();
            if(icon!=null) {
                g.InterpolationMode=InterpolationMode.HighQualityBicubic; g.PixelOffsetMode=PixelOffsetMode.HighQuality;
                g.DrawImage(icon,new Rectangle(pad,pad,D,D));
                if(hover) using(var w=new SolidBrush(Color.FromArgb(34,255,255,255))) using(var rr=RoundRect(pad,pad,D,D,rad)) g.FillPath(w,rr);   // 마우스를 올리면 살짝 밝게
            } else {   // 그림을 못 읽으면 예전 「봄」 동그라미
                using(var b=new SolidBrush(hover?Color.FromArgb(255,0x6b,0x58,0xa6):Color.FromArgb(255,0x57,0x45,0x8a))) g.FillEllipse(b,pad,pad,D,D);
                g.TextRenderingHint=TextRenderingHint.AntiAliasGridFit;
                using(var f=new Font("Malgun Gothic",D*0.36f,FontStyle.Bold,GraphicsUnit.Pixel))
                using(var sf=new StringFormat{Alignment=StringAlignment.Center,LineAlignment=StringAlignment.Center})
                    g.DrawString("봄",f,Brushes.White,new RectangleF(pad,pad+D*0.03f,D,D),sf);
            }
            if(badge>0) {   // 오른쪽 위 빨간 숫자
                string n=badge>99?"99+":badge.ToString();
                float h=D*0.40f, w=Math.Max(h,h*0.42f*n.Length+h*0.36f), cx=pad+D*0.86f, cy=pad+D*0.14f;
                var r=new RectangleF(cx-w/2,cy-h/2,w,h);
                using(var path=new GraphicsPath()) {
                    path.AddArc(r.X,r.Y,h,h,90,180); path.AddArc(r.Right-h,r.Y,h,h,270,180); path.CloseFigure();
                    using(var white=new Pen(Color.White,Math.Max(1.5f,D*0.04f))) g.DrawPath(white,path);
                    using(var red=new SolidBrush(Color.FromArgb(255,0xe5,0x39,0x35))) g.FillPath(red,path);
                }
                using(var nf=new Font("Segoe UI",h*0.62f,FontStyle.Bold,GraphicsUnit.Pixel))
                using(var sf2=new StringFormat{Alignment=StringAlignment.Center,LineAlignment=StringAlignment.Center})
                    g.DrawString(n,nf,Brushes.White,new RectangleF(r.X,r.Y+h*0.02f,r.Width,r.Height),sf2);
            }
        }
        return bmp;
    }
    // 동그라미 그림: exe 안에 넣은 bubble.png(256px, 투명 바탕). 한 번 읽어 둔다.
    static Bitmap bubbleIcon; static bool bubbleTried;
    static Bitmap BubbleIcon() {
        if(bubbleTried) return bubbleIcon; bubbleTried=true;
        try { using(var st=typeof(Setup).Assembly.GetManifestResourceStream("bubble.png")) if(st!=null) bubbleIcon=new Bitmap(st); } catch { bubbleIcon=null; }
        return bubbleIcon;
    }
    static GraphicsPath RoundRect(float x,float y,float w,float h,float r) {
        var p=new GraphicsPath(); float d=Math.Min(r*2,Math.Min(w,h));
        p.AddArc(x,y,d,d,180,90); p.AddArc(x+w-d,y,d,d,270,90); p.AddArc(x+w-d,y+h-d,d,d,0,90); p.AddArc(x,y+h-d,d,d,90,90); p.CloseFigure(); return p;
    }
}
