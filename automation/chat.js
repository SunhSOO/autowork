// ---- 대화창 (Claude·ChatGPT처럼): 왼쪽 대화 목록 + 가운데 대화, 입력칸 안에 AI·모델 고르기 ----
// 일봄의 모든 기능을 대화로 쓴다(server/chat_scope.py가 연결 대화와 같은 도구를 붙인다).
// 대화 목록·다시 열기·지우기는 server/chat_sessions.py(/api/chat-sessions). 대화 하나 = CHAT.cid(대화 번호).
// 답이 끝나면 쓴 도구에 맞는 화면 단추(「일정과 업무 열기」 등)를 붙이고, 답 속 [이름](ilbom:화면) 링크도 그 화면을 여는 단추로 바꾼다.
// 답에는 스크롤을 두지 않는다(넓은 표만 그 표 안에서 옆으로 민다). 대화 전체만 한 번 스크롤된다.
// [글, 바로 보내기]: 조회만 하는 예시는 바로 보내고, 기록·파일을 만들거나 바꾸는 예시는 입력칸에만 넣어 내용을 채워 보내게 한다.
const CHAT_EXAMPLES=[
  ['현황·일정',[['이번 주 현황 요약해 줘',1],['이번 달 일정 달력 보여 줘',1],['기한 지난 작업 담당자별로 정리해 줘',1]]],
  ['작업',[['새 작업 등록해 줘: ',0],['완료로 바꿔 줘: 작업 번호 ',0],['진행 메모 남겨 줘: 작업 번호 ',0]]],
  ['자료·검토',[['검토 대기 변경 후보 보여 줘',1],['회의록 넣을게',0],['파일 올릴 링크 줘',1]]],
  ['문서',[['보고서 초안 써 줘',0],['이 양식에 맞춰 써 줘: 양식 파일 ',0],['한글 파일로 받게 해 줘: 문서 이름 ',0],['WBS 엑셀 만들어 줘',0],['표준용역 양식 착수계 찾아 줘',1]]],
  ['주간보고',[['이번 주 내 주간보고 초안 써 줘',0],['내 주간보고 지금 상태 보여 줘',1]]],
  ['에이전트',[['내 팀 현황 알려 줘',1],['팀에 맡겨 줘: ',0]]],
];
// 지금 보는 화면에 맞는 예시를 맨 앞에(NN/g: 맥락에 맞는 추천만 눌린다). 처음 화면이면 원래 순서.
const CX_SCREEN_GROUP={home:'현황·일정',tasks:'작업',records:'자료·검토',upload:'자료·검토',review:'자료·검토',docs:'문서',weekly:'주간보고',agents:'에이전트'};
function cxExamples(){
  const g=$('#landing')?.classList.contains('show')?'':CX_SCREEN_GROUP[typeof TAB!=='undefined'?TAB:''];
  if(!g)return CHAT_EXAMPLES;
  const hit=CHAT_EXAMPLES.find(x=>x[0]===g);return hit?[[`이 화면에서 · ${g}`,hit[1]],...CHAT_EXAMPLES.filter(x=>x!==hit)]:CHAT_EXAMPLES;
}
// 화면: [이름, 메뉴(tab), 주간보고 하위 메뉴(wk), 프로젝트 필요]
const CX_SCREENS={home:['현황','home','',1],tasks:['일정과 업무','tasks','',1],upload:['받은 자료함 (자료 넣기)','records','',1],records:['받은 자료함','records','',1],
  docs:['문서 작성','docs','',1],review:['검토·확정','review','',1],code:['개발 구조','code','',1],contrib:['팀 기여도','contrib','',1],settings:['연결 설정','settings','',1],
  agents:['에이전트 오피스','agents','',0],thisweek:['이번 주 보고','weekly','nav-thisweek',1],weekly:['내 주간보고','weekly','nav-projects',0],reporting:['보고서','weekly','nav-reporting',0],forms:['표준양식','weekly','nav-forms',0],
  account:['내 정보·AI 연결','weekly','nav-account',0],projects:['처음 화면','','',0]};
// 답에 쓴 도구(진행 표시 이름) → 이어서 볼 화면
const CX_TOOL_SCREEN={'프로젝트 현황':'home','WBS 작업':'tasks','일정 달력':'tasks','작업 메모 기록':'tasks','실행 준비':'tasks','작업 바꾸기':'tasks','WBS 엑셀 만들기':'tasks',
  '확정된 결정':'review','결정 이력':'review','검토 대기 후보':'review','변경 후보 확정·반려':'review','회의록·메일 기록':'records','원문 노트':'records','기록 넣기':'records',
  '자료 올리기 링크':'upload','문서 목록':'docs','문서 초안 등록':'docs','보고서 초안 작성':'docs','한글 파일 만들기':'docs','제출본 확정':'docs','양식 구조 보기':'docs','양식에 맞춰 쓰기':'docs','파일 읽기':'docs',
  'GitHub 후보':'code','GitHub 연결':'code','GitHub 후보 숨기기':'code','팀 기여도':'contrib',
  '내 팀':'agents','팀원에게 맡기기':'agents','맡긴 일 결과':'agents','표준양식':'forms','주간보고 한글 파일':'reporting',
  '주간보고 주차':'weekly','주간보고 프로젝트':'weekly','주간보고 가이드라인':'weekly','내 주간보고':'weekly','주간보고 초안 저장':'weekly','주간보고 제출':'weekly',
  '제출된 주간보고':'reporting','종합 초안 만들기':'reporting','종합보고 저장':'reporting','프로젝트 만들기':'projects','프로젝트 상태 바꾸기':'projects'};
let CXLIST=[],CXQ='',CXOPT=null,CXSIDE=null;
(()=>{
  const st=document.createElement('style');
  st.textContent=`.cpanel{width:min(960px,calc(100vw - 32px))}
  .cpanel.wide{position:fixed;inset:16px;width:auto;height:auto}
  #chatPanelBody{padding:0}
  .cx{display:flex;flex:1;height:100%;min-height:0;background:#fff}
  .cx-side{width:248px;flex:none;border-right:1px solid #ebe9f0;background:#f8f7fa;display:flex;flex-direction:column;min-height:0}
  .cx.noside .cx-side{display:none}
  .cx-shead{display:none}
  .cx-side .top{padding:14px 12px 8px;display:flex;flex-direction:column;gap:8px;flex:none}
  .cx-new{display:flex;align-items:center;gap:8px;width:100%;border:1px solid #e3e0ea;background:#fff;border-radius:10px;padding:8px 12px;font:inherit;font-size:13.5px;font-weight:600;color:#2b2838;cursor:pointer}
  .cx-new:hover{border-color:var(--ac);color:var(--ac)}.cx-new:disabled{opacity:.5;cursor:default}
  .cx-side input{width:100%;box-sizing:border-box;border:0;border-radius:8px;padding:7px 10px;font:inherit;font-size:12.5px;background:#eeecf2;outline:0}
  .cx-side input:focus{background:#fff;box-shadow:0 0 0 1px var(--ac)}
  .cx-list{flex:1;overflow-y:auto;padding:0 8px 12px}
  .cx-grp{font-size:11px;color:#8a8597;font-weight:600;margin:14px 8px 4px}.cx-grp:first-child{margin-top:4px}
  .cx-item{position:relative;padding:7px 28px 7px 10px;border-radius:8px;cursor:pointer;margin:1px 0}
  .cx-item:hover{background:#efedf4}.cx-item.on{background:#e8e4f3}
  .cx-item .t{font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;color:#2b2838}
  .cx-item .s{font-size:11px;color:#8a8597;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-top:1px}
  .cx-item .del{position:absolute;right:5px;top:8px;border:0;background:none;color:#a19cae;cursor:pointer;font-size:12px;padding:3px 6px;border-radius:6px;display:none}
  .cx-item:hover .del{display:block}.cx-item .del:hover{background:#e1dcea;color:var(--wa)}
  .cx-item .busy,.cv-dots i{display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--ac);animation:cxp 1s infinite alternate}
  .cx-item .busy{margin-right:6px;vertical-align:1px}
  .cx-none{font-size:12.5px;color:#8a8597;padding:14px 10px;line-height:1.7}
  .cx-main{flex:1;min-width:0;display:flex;flex-direction:column;min-height:0}
  .cx-main .cp-head{display:flex;align-items:center;gap:10px;padding:10px 14px;border-bottom:1px solid #f0eef4;margin:0}
  .cx-main .cp-head .who{flex:1;min-width:0;line-height:1.3}.cx-main .cp-head .who b{font-size:14px;color:#2b2838}
  .cx-main .cp-head .who .muted{font-size:12px}
  .cx-tog{border:0;background:none;border-radius:8px;width:32px;height:32px;cursor:pointer;color:#6b6578;flex:none;font-size:16px}
  .cx-tog:hover{background:#f1eff5}
  .cx-main .chat-log{flex:1;min-height:0;overflow-y:auto;overflow-x:hidden;padding:0;display:block;max-height:none}
  .cx-main #cpSetup{padding:0 16px}.cx-main #cpSetup:empty{display:none}.cx-main #cpSetup .card{margin:12px auto 0;max-width:760px}
  .cv{max-width:780px;margin:0 auto;padding:22px 24px 8px}
  .cv-u{display:flex;justify-content:flex-end;margin:6px 0 22px}
  .cv-u .bub{background:#f1eff5;color:#1f1d2b;border-radius:18px;padding:10px 16px;max-width:78%;font-size:14.5px;line-height:1.65;white-space:pre-wrap;word-break:break-word}
  .cv-a{margin:0 0 30px}
  .cv-av{width:22px;height:22px;border-radius:50%;background:var(--ac);color:#fff;display:inline-grid;place-items:center;font-size:11px;font-weight:700;flex:none}
  .cv-body{flex:1;min-width:0}
  .cv-meta{display:flex;align-items:center;gap:6px;font-size:12px;color:#8a8597;margin:0 0 8px}.cv-meta b{color:#4b4659;font-weight:600}
  .cv-tools{font-size:12.5px;color:#6b6578;margin:0 0 8px}
  .cv-tools summary{cursor:pointer;list-style:none;display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:999px;background:#f5f4f8}
  .cv-tools summary::-webkit-details-marker{display:none}.cv-tools summary:hover{background:#eeebf3}
  .cv-tools ul{margin:6px 0 0;padding-left:20px;color:#8a8597}
  .cv-now{display:inline-flex;align-items:center;gap:8px;font-size:12.5px;color:#6b6578;padding:3px 0}
  .cv-dots{display:inline-flex;gap:4px}.cv-dots i:nth-child(2){animation-delay:.2s}.cv-dots i:nth-child(3){animation-delay:.4s}
  @keyframes cxp{to{opacity:.2}}
  .cv-md{font-size:14.5px;line-height:1.7;color:#1f1d2b;word-break:keep-all;overflow-wrap:anywhere}
  .cv-md>div{margin:0}.cv-md .gap{height:8px}
  .cv-md .ch{font-size:14.5px;font-weight:700;margin:16px 0 6px;padding-top:12px;border-top:1px solid #f0eef4;color:#16141f}.cv-md .ch:first-child,.cv-md .gap+.ch:nth-child(2){margin-top:0;padding-top:0;border-top:0}
  .cv-md ul,.cv-md ol{margin:6px 0;padding-left:22px}.cv-md li{margin:3px 0;padding-left:2px}.cv-md li::marker{color:#9b95a8}.cv-md li ul,.cv-md li ol{margin:2px 0}
  .cv-md b{font-weight:700;color:#16141f}
  .cv-md code{background:#f3f1f6;border-radius:5px;padding:1px 5px;font-size:13px}
  .cv-md pre.cb{background:#1f1d2b;color:#f1eff8;border:0;border-radius:10px;padding:12px 14px;margin:10px 0;font-size:12.5px;line-height:1.55;overflow-x:auto;overflow-y:hidden;white-space:pre}
  .cv-md .cq{border-left:3px solid #d9d3e8;background:none;border-radius:0;padding:2px 0 2px 12px;margin:8px 0;color:#4b4659}
  .cv-md .cq.warn{border:0;background:#fff7e8;color:#6b4a10;border-radius:10px;padding:8px 12px 8px 34px;position:relative;font-size:13.5px;line-height:1.6}
  .cv-md .cq.warn::before{content:'!';position:absolute;left:11px;top:9px;width:16px;height:16px;border-radius:50%;background:#e9a23b;color:#fff;font-size:11px;font-weight:800;display:grid;place-items:center}
  .cv-md hr{border:0;border-top:1px solid #ebe9f0;margin:16px 0}
  .cv-md .tw{overflow-x:auto;overflow-y:hidden;margin:10px 0;border:1px solid #e6e3ed;border-radius:10px}
  .cv-md table.ct{border-collapse:collapse;width:100%;font-size:13px;line-height:1.55;margin:0}
  .cv-md table.ct th{background:#f8f7fa;font-weight:600;text-align:left;color:#4b4659}
  .cv-md table.ct td,.cv-md table.ct th{padding:7px 10px;border-bottom:1px solid #eeecf2;white-space:nowrap;vertical-align:top}
  .cv-md table.ct td:first-child{font-weight:600;color:#2b2838;min-width:4.5em}
  @media(max-width:640px){.cv{padding:16px 14px 6px}.cv-md{font-size:14px}}
  .wk-todo{display:flex;flex-direction:column;align-items:flex-start;gap:8px;margin:12px 0 18px}.wk-todo .btn{min-width:280px;justify-content:flex-start}
  #chatFab:not(.on){background:url(/static/ilbom-bubble.png) center/100% no-repeat;border-radius:27%;box-shadow:0 6px 16px rgba(40,30,110,.32)}#chatFab:not(.on) svg{display:none}#chatFab:not(.on):hover{filter:brightness(1.08)}#chatFab.on{border-radius:27%}   /* 대화 단추: PC 동그라미와 같은 로봇 아이콘 */
  .tcrumb{flex:0 1 auto;max-width:min(560px,42vw)}.tcrumb>span:first-child{overflow:hidden;text-overflow:ellipsis;min-width:0}.tcrumb>strong,.tcrumb>span:not(:first-child){flex:none}   /* 경로 줄: 긴 프로젝트 이름만 줄이고 지금 화면 이름(이번 주 보고 등)은 다 보이게 */
  .cv-md table.ct td{white-space:normal;min-width:56px;word-break:keep-all;overflow-wrap:normal}.cv-md table.ct td.nw{white-space:nowrap}.cv-md table.ct tr:last-child td{border-bottom:0}.cv-md table.ct tr:nth-child(even) td{background:#fcfbfd}
  .cv-md a{color:var(--ac);text-decoration:underline;text-underline-offset:2px}
  .cv-md .pill.src{cursor:pointer;font-size:11.5px;padding:0 7px;margin:0 2px;vertical-align:1px;white-space:nowrap;background:#f3f6fd;border-radius:999px}
  .cv-go{display:inline-flex;align-items:center;gap:4px;border:1px solid #d9d3e8;background:#faf9fd;color:var(--ac);border-radius:999px;padding:1px 10px;font:inherit;font-size:13px;font-weight:600;cursor:pointer;vertical-align:1px;text-decoration:none}
  .cv-go:hover{background:var(--ac);color:#fff;border-color:var(--ac)}
  .cv-err{margin-top:8px;color:var(--wa);font-size:13px;background:#fdf3f2;border-radius:8px;padding:8px 12px}
  .cv-acts{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:10px}
  .cv-btn{border:0;background:none;color:#8a8597;font:inherit;font-size:12.5px;cursor:pointer;padding:4px 8px;border-radius:7px}
  .cv-btn:hover{background:#f1eff5;color:#2b2838}
  .cv-acts .sep{width:1px;height:14px;background:#e3e0ea;margin:0 4px}
  .cv-body .acard{margin:10px 0}
  .cv-empty{max-width:720px;margin:0 auto;padding:32px 24px 16px;text-align:center}
  .cv-empty .big{width:44px;height:44px;border-radius:50%;background:var(--ac);color:#fff;display:grid;place-items:center;font-weight:700;margin:0 auto 14px;font-size:16px}
  .cv-empty h2{font-size:22px;margin:0 0 6px;color:#16141f;font-weight:700}
  .cv-empty p{margin:0 0 22px;color:#6b6578;font-size:13.5px}
  .cv-cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;text-align:left}
  .cv-card{border:1px solid #e6e3ed;border-radius:12px;padding:12px 14px;background:#fff}
  .cv-card b{display:block;font-size:12px;color:#8a8597;margin-bottom:6px;font-weight:600}
  .cv-card button{display:block;width:100%;text-align:left;border:0;background:none;font:inherit;font-size:13px;color:#2b2838;padding:4px 6px;margin:0 -6px;border-radius:6px;cursor:pointer}
  .cv-card button:hover{background:#f3f1f7;color:var(--ac)}
  .cx-foot{padding:8px 16px 14px;flex:none}
  .cx-box{max-width:780px;margin:0 auto;border:1px solid #e3e0ea;border-radius:22px;background:#fff;padding:10px 12px 8px 16px;box-shadow:0 2px 12px rgba(30,20,60,.06)}
  .cx-box:focus-within{border-color:#cfc8e2;box-shadow:0 2px 16px rgba(30,20,60,.1)}
  .cx-box textarea{width:100%;box-sizing:border-box;border:0;outline:0;resize:none;font:inherit;font-size:14.5px;line-height:1.6;min-height:26px;max-height:200px;padding:2px 0;background:transparent;overflow-y:auto}
  .cx-bar{display:flex;align-items:center;gap:8px;margin-top:6px}
  .cx-bar select{border:0;border-radius:999px;padding:5px 10px;font:inherit;font-size:12.5px;background:#f3f1f6;color:#4b4659;max-width:240px;cursor:pointer;outline:0}
  .cx-bar select:disabled{cursor:not-allowed;opacity:.6}
  .cx-att{width:30px;height:30px;border:0;border-radius:50%;background:transparent;color:#6b6679;cursor:pointer;display:grid;place-items:center;flex:none}
  .cx-att:hover{background:#f3f1f6}.cx-att svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
  .cx-files{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 6px}.cx-files:empty{display:none}
  .cx-file{display:inline-flex;align-items:center;gap:6px;max-width:260px;background:#f3f1f6;border-radius:8px;padding:4px 6px 4px 10px;font-size:12px;color:#4b4659}
  .cx-file span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.cx-file small{color:#8a8597}
  .cx-file button{border:0;background:transparent;color:#8a8597;cursor:pointer;font-size:13px;padding:0 2px}
  .cx-files select{border:0;border-radius:8px;background:#fff3d6;font-size:12px;padding:4px 8px}
  .cx-box.drop{outline:2px dashed var(--ac);outline-offset:2px}
  .cx-bar select:hover{background:#ebe8f1}
  .cx-bar .hint{font-size:11.5px;line-height:1.35;color:#6b6679;flex:1;min-width:0;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
  .cx-bar .cx-mode,#cxTaskProj,#cxWho,#cxTaskBand{display:none!important}
  .cx-bar #cxModel{max-width:min(240px,44%)}.cx-bar #cxEffort{max-width:120px}
  .cx-bar .hint.warn{color:#a86b12}
  .cx-send{width:34px;height:34px;border-radius:50%;border:0;background:var(--ac);color:#fff;cursor:pointer;display:grid;place-items:center;flex:none}
  .cx-send svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:2.4;stroke-linecap:round;stroke-linejoin:round}
  .cx-send:disabled{background:#d9d5e2;cursor:default}
  .cx-note{max-width:780px;margin:6px auto 0;text-align:center;font-size:11px;color:#77728a}`;
  document.head.appendChild(st);
})();
// ---- 대화 번호·AI·모델 ----
function cxNewId(){const b=new Uint8Array(16);crypto.getRandomValues(b);return [...b].map(x=>x.toString(16).padStart(2,'0')).join('');}
function cxSel(){
  let v=null;try{v=JSON.parse(localStorage.getItem('gailab-chat-ai')||'null');}catch(e){}
  if(CHAT.ai)v=CHAT.ai;   // 다시 연 대화는 그 대화의 AI·모델로 잇는다(바꾸면 바뀐다)
  const s=v&&v.engine?{effort:'',...v}:(CXOPT?.default||{engine:'claude',model:'',effort:''});
  // 내 PC 연결이 꺼져 있으면 회사 AI(사내 올라마)가 답한다. 고른 AI는 그대로 기억해 두고 PC가 켜지면 다시 그것으로.
  if(CXOPT?.local&&!CXOPT.pc&&s.engine!=='local')return {engine:'local',model:'',effort:'',fallback:s.engine};
  return s;
}
function cxAiName(s){
  const e=CXOPT?.engines.find(x=>x.key===s?.engine),m=e?.models.find(x=>x.key===(s?.model||''));
  const ef=s?.effort?e?.efforts?.find(x=>x.key===s.effort)?.name||s.effort:'';
  return `${e?.name||s?.engine||'Claude'} · ${(m?.name||s?.model||'기본').split(' — ')[0]}${ef?' · 노력 '+ef:''}`;
}
function chatExtra(){if(!CHAT.cid)CHAT.cid=cxNewId();const s=cxSel();return {conversation:CHAT.cid,engine:s.engine,model:s.model||'',effort:s.effort||''};}
// 고를 수 있는 AI·모델은 PC 연결 상태에 따라 바뀐다 → 대화창을 열 때마다, PC가 꺼져 있으면 20초마다 다시 읽는다.
let CXOPT_AT=0;
async function cxLoadOptions(force){
  if(!force&&CXOPT&&Date.now()-CXOPT_AT<10000)return cxDrawPicker();
  try{const r=await fetch('/api/chat-sessions/options');if(r.ok){CXOPT=await r.json();CXOPT_AT=Date.now();}}catch(e){}cxDrawPicker();
}
setInterval(()=>{if(CXOPT&&!CXOPT.pc&&$('#cxModel')?.offsetParent)cxLoadOptions(true);},20000);
// 내 계정 상태(연결 프로그램 2.10.0): 요금제·남은 사용량·다시 로그인. ⚙ 안과 입력칸 위 띠에 보인다.
function cxAcctHtml(e){
  const a=e?.account;if(!a)return e&&!e.server?'<div class="muted">요금제·남은 사용량은 연결 프로그램 2.10.0부터 보여요.</div>':'';
  const when=t=>{if(!t)return '';const d=new Date(t*1000),m=Math.round((d-Date.now())/60000);return m<=0?'':m<90?`${m}분 뒤 초기화`:m<48*60?`${Math.round(m/60)}시간 뒤 초기화`:`${d.getMonth()+1}/${d.getDate()} 초기화`;};
  const bars=(a.usage||[]).map(w=>`<div class="cx-u"><span>${esc(w.name)}</span><i><b style="width:${Math.min(100,w.used)}%" class="${w.used>=90?'hi':w.used>=70?'mid':''}"></b></i><span>${100-Math.min(100,w.used)}% 남음</span><small>${esc(when(w.resets_at))}</small></div>`).join('');
  const age=a.usage_at?Math.round((Date.now()/1000-a.usage_at)/60):null;
  return `<div><b>${esc(e.name)}</b>${a.plan?` · 요금제 <b>${esc(a.plan)}</b>`:''}</div>${bars||'<div class="muted">아직 사용량 기록이 없어요. 한 번 물어보면 보여요.</div>'}${age!=null&&bars?`<div class="muted">${age<1?'방금':age+'분 전'} 기준</div>`:''}${a.login_needed?`<div class="cx-relogin">로그인이 풀렸어요 <button type="button" onclick="cxRelogin('${e.key}')">다시 로그인</button></div>`:''}${e.key==='claude'?cxKeepHtml(a):e.key==='codex'?'<div class="muted cx-keep">Codex는 1년 로그인이 없어요. 풀리면 「다시 로그인」 한 번이면 돼요.</div>':''}`;
}
// Claude 「로그인 1년 유지」(연결 프로그램 2.11.0, claude setup-token): 토큰은 내 PC에만 두고 일봄 작업에만 써요.
function cxKeepHtml(a){
  if(a.keep){const d=a.expires?new Date(a.expires):null,left=d&&!isNaN(d)?Math.round((d-Date.now())/86400000):null;
    return `<div class="cx-keep">1년 로그인 사용 중${left!=null?` · ${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}까지`:''}${left!=null&&left<=14?` <b class="cx-relogin">곧 끝나요</b> <button type="button" onclick="cxKeepLogin()">새로 만들기</button>`:''}</div>`;}
  if(CXOPT?.keep_choice)return `<div class="cx-keep">로그인이 자주 풀리면 <button type="button" onclick="cxKeepLogin()">로그인 1년 유지</button></div>`;
  return CXOPT?.version?`<div class="muted cx-keep">연결 프로그램 ${esc(CXOPT.keep_connector||'2.11.0')}부터 Claude 「로그인 1년 유지」를 쓸 수 있어요.</div>`:'';
}
async function cxKeepLogin(){
  if(!await uiConfirm('내 PC에 창이 두 개 열려요.\n1) 검은 창이 브라우저를 열어요 — 회사에서 쓰는 Claude 계정으로 승인하세요.\n2) 검은 창에 나온 sk-ant-oat01- 로 시작하는 값을 복사해 「Claude 1년 로그인」 창에 붙여 넣으세요.\n\n그 값은 내 PC에만 암호화해 두고 일봄 작업에만 써요. 회사 서버로 보내지 않고, 내가 쓰는 Claude Code 창의 로그인은 그대로예요.',{title:'Claude 로그인 1년 유지',ok:'내 PC에 창 열기'}))return;
  try{const r=await fetch('/api/ai-login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({engine:'claude',keep:true})});const j=await r.json();if(!r.ok)throw new Error(j.error||j.detail||'요청하지 못했어요');toast(j.message);}catch(e){toast(e.message,true);}
}
async function cxRelogin(engine){
  try{const r=await fetch('/api/ai-login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({engine})});const j=await r.json();if(!r.ok)throw new Error(j.error||j.detail||'요청하지 못했어요');toast(j.message);}catch(e){toast(e.message,true);}
}
function cxDrawAcct(){
  if(!CXOPT)return;const cur=cxSel(),e=CXOPT.engines.find(x=>x.key===cur.engine),box=$('#cxAcct');if(box)box.innerHTML=cxAcctHtml(e);
  // 로그인이 풀린 AI가 있으면 입력칸 위에 띠로 알린다(⚙ 를 열지 않아도)
  const need=CXOPT.engines.filter(x=>x.account?.login_needed);let band=$('#cxLoginBand');
  if(!band&&$('#cxBox')){band=document.createElement('div');band.id='cxLoginBand';band.className='cx-band';$('#cxBox').before(band);}
  if(band){band.hidden=!need.length;band.innerHTML=need.map(x=>`<b>${esc(x.name)}</b> 로그인이 풀렸어요 <button type="button" onclick="cxRelogin('${x.key}')">다시 로그인</button>${x.key==='claude'&&CXOPT.keep_choice&&!x.account?.keep?` <button type="button" onclick="cxKeepLogin()">1년 유지로 바꾸기</button>`:''}`).join(' · ');}
}
function cxDrawPicker(){
  const sel=$('#cxModel');if(!sel||!CXOPT)return;const cur=cxSel(),pc=CXOPT.pc;setTimeout(cxDrawAcct,0);
  // PC가 꺼져 있으면(연결 프로그램 버전을 모름) 막지 않고 고르게 둔다. 켜져 있는데 예전 연결 프로그램이면 모델은 기본만.
  const local=cur.engine==='local',oldModel=pc&&!local&&!CXOPT.model_choice,oldEffort=pc&&!local&&!CXOPT.effort_choice;
  const pcOff=!pc&&CXOPT.local;   // PC가 꺼져 있고 회사 AI가 있으면 PC의 AI는 고르지 못하게
  sel.innerHTML=CXOPT.engines.map(e=>`<optgroup label="${esc(e.name)}${e.server?(e.ready?' — PC 없이 회사 서버가 답해요':' — 회사 AI 서버에 닿지 않음'):pcOff?' — 내 PC 연결 꺼짐':e.ready||!pc?'':' — 이 PC에서 준비 안 됨'}">${e.models.map(m=>{
    const off=e.server?!e.ready:(pc&&!e.ready)||pcOff||(m.key&&oldModel);
    return `<option value="${e.key}|${esc(m.key)}" ${off?'disabled':''} ${cur.engine===e.key&&(cur.model||'')===m.key?'selected':''}>${esc(e.name)} · ${esc(m.name)}</option>`;}).join('')}</optgroup>`).join('');
  const e=CXOPT.engines.find(x=>x.key===cur.engine),ef=$('#cxEffort');
  if(ef){
    const list=e?.efforts||[];ef.hidden=!list.length;ef.disabled=oldEffort;
    ef.title=oldEffort?`노력은 연결 프로그램 ${CXOPT.effort_connector}부터 고를 수 있어요`:'생각을 얼마나 깊게 할지 — 높을수록 꼼꼼하지만 느려요';
    ef.innerHTML=list.map(x=>`<option value="${x.key}" ${(cur.effort||'')===x.key?'selected':''}>노력 ${esc(x.name)}</option>`).join('');
  }
  const h=$('#cxHint');if(!h)return;h.onclick=null;h.style.cursor='';
  if(local&&e&&!e.ready){h.className='hint warn';h.textContent='회사 AI 서버에 닿지 않아요. 잠시 뒤 다시 하거나 다른 AI를 고르세요.';}
  else if(!pc&&cur.fallback){h.className='hint';h.textContent='내 PC 연결이 꺼져 있어 회사 AI가 답해요';}
  else if(local){h.className='hint';h.textContent='회사 AI는 PC 없이 답해요 · 여러 단계 일은 Claude가 더 정확해요';}
  else if(!pc){h.className='hint';h.textContent='내 PC 연결이 켜지면 답해요';}
  else if(e&&!e.ready){h.className='hint warn';h.textContent=`${e.name}는 이 PC에서 준비가 안 됐어요: ${e.help}`;}
  else if(oldModel||oldEffort){h.className='hint warn';h.textContent=`모델·노력을 고르려면 연결 프로그램을 다시 받으세요 (지금 ${CXOPT.version||'예전 버전'})`;
    h.style.cursor='pointer';h.title='내 정보 · AI 연결에서 연결 프로그램 받기';h.onclick=()=>typeof go==='function'&&go('weekly','nav-account');}
  else{h.className='hint';h.textContent='';}
}
function cxSave(s){CHAT.ai=s;try{localStorage.setItem('gailab-chat-ai',JSON.stringify(s));}catch(e){}cxDrawPicker();}
function cxPick(v){const [engine,model]=v.split('|'),old=cxSel(),e=CXOPT?.engines.find(x=>x.key===engine);
  const effort=e?.efforts?.some(x=>x.key===old.effort)?old.effort:'';cxSave({engine,model:model||'',effort});}
function cxEffort(v){cxSave({...cxSel(),effort:v||''});}
// ---- 화면 열기 (답 아래 단추, 답 속 ilbom: 링크) ----
function cxScreenOk(key){
  const s=CX_SCREENS[key];if(!s)return false;
  if(s[1]&&!document.querySelector(`#nav button[data-tab="${s[1]}"]${s[2]?`[data-wk="${s[2]}"]`:''}`)&&s[1]!=='agents')return false;   // 권한 없어 메뉴에 없는 화면
  const b=s[1]&&document.querySelector(`#nav button[data-tab="${s[1]}"]${s[2]?`[data-wk="${s[2]}"]`:''}`);
  if(b&&b.id==='wkUsers'&&b.hidden)return false;
  return !s[3]||!!(CHAT.proj||$('#proj')?.value);
}
async function cxGo(key,proj){
  const s=CX_SCREENS[key];if(!s)return;
  if(key==='projects'){closeChat();return typeof showLanding==='function'?showLanding():null;}
  if(s[3]){
    const target=proj||CHAT.proj||$('#proj')?.value||'';
    if(!target)return toast('어느 프로젝트인지 처음 화면에서 고르세요.',true);
    if(target!==$('#proj')?.value||$('#landing')?.classList.contains('show')){if(await enterProject(target)===false)return toast(`'${target}' 프로젝트를 열지 못했어요.`,true);}
  }
  go(s[1],s[2]||undefined);
  if(!$('#chatPanel')?.classList.contains('wide')&&window.innerWidth<1700)closeChat();   // 화면을 가리지 않게 닫는다(오른쪽 아래 단추로 다시 열면 대화가 그대로)
}
function cxGoBtn(key,label,proj){return `<button class="cv-go" onclick="cxGo('${key}'${proj?`,${JSON.stringify(proj).replace(/"/g,'&quot;')}`:''})">${esc(label||CX_SCREENS[key][0])} ↗</button>`;}
// 답 글: [이름](ilbom:화면?p=프로젝트) → 화면 여는 단추. WBS-1.2 같은 작업 번호 → 일정과 업무로.
function cxMd(text){
  const links=[];
  const src=cxTidy(text||'').replace(/\[([^\]\n]+)\]\(ilbom:([a-z]+)(?:\?p=([^)\n]+))?\)/g,(all,label,key,p)=>{if(!CX_SCREENS[key])return label;links.push([key,label,p?decodeURIComponent(p.trim()):'']);return `@@CXGO${links.length-1}@@`;});
  let html=chatMd(src);
  html=html.replace(/@@CXGO(\d+)@@/g,(all,i)=>{const [k,l,p]=links[+i];return cxScreenOk(k)||p?cxGoBtn(k,l,p):esc(l);});
  // 근거 노트 칩: 내부 이름(weekly-2026-11-16-7) 대신 읽을 수 있는 이름, 원래 이름은 마우스를 올리면 보인다
  html=html.replace(/<span class="pill src" data-n="([^"]*)"([^>]*)>[^<]*<\/span>/g,(all,n,rest)=>`<span class="pill src" data-n="${n}" title="${n}"${rest}>${esc(cxNoteName(n.replace(/&amp;/g,'&').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&#39;/g,"'")))}</span>`);
  html=html.replace(/<div class="cq">⚠\s*/g,'<div class="cq warn">');
  html=html.replace(/<td>([^<]{1,12})<\/td>/g,'<td class="nw">$1</td>');   // 날짜·이름처럼 짧은 칸은 줄을 바꾸지 않는다(11-30(월)이 붙임표에서 끊기지 않게)   // "> ⚠" 한 줄은 주의 상자로
  return html;
}
// 답 글 다듬기(예전 답에도 적용): 도구 앞뒤 글이 붙은 "확인할게요.### 결론", 도구 이름·[[도구 이름]] 같은 내부 말.
const CX_TOOL_RE=/\b(?:work|report|team)_[a-z0-9_]+\b/;
function cxTool(name){return (typeof CX_TOOL_KO==='object'&&CX_TOOL_KO[name])||'';}
function cxTidy(t){
  let code=false;
  return t.replace(/\r/g,'').split('\n').map(line=>{
    if(/^\s*```/.test(line)){code=!code;return line;}
    if(code)return line;
    line=line.replace(/([^\s#|])[ \t]*(#{2,6}[ \t]+\S)/,'$1\n\n$2');                       // 문장 끝에 붙은 소제목은 줄을 나눈다
    line=line.replace(/\[\[((?:work|report|team)_[a-z0-9_]+)\]\]\s*/g,'');                 // [[도구 이름]]은 근거가 아니다
    line=line.replace(/`((?:work|report|team)_[a-z0-9_]+)`/g,(a,n)=>cxTool(n)?`「${cxTool(n)}」`:'도구');
    line=line.replace(new RegExp(CX_TOOL_RE.source,'g'),n=>cxTool(n)?`「${cxTool(n)}」`:n);
    return line.replace(/\(\s+/g,'(').replace(/\s+\)/g,')');
  }).join('\n');
}
// 근거 노트 이름 → 읽기 좋은 이름
function cxNoteName(n){
  let m=n.match(/^weekly-\d{4}-(\d{2})-(\d{2})-\d+$/);if(m)return `${m[1]}-${m[2]} 주간보고`;
  if(n==='weekly-project-info')return '주간보고 프로젝트 정보';
  m=n.match(/^(\d{4})-(\d{2})-(\d{2})[ _-]+(.+)$/);if(m)n=`${m[2]}-${m[3]} ${m[4]}`;
  n=n.replace(/\.(md|hwpx?|pdf|docx?|xlsx?)$/i,'').replace(/_/g,' ');
  return n.length>26?n.slice(0,25)+'…':n;
}
// 대화 사건을 답 글로 모은다: 도구를 쓰고 난 뒤 이어지는 글은 새 문단으로(안 그러면 "확인할게요.결론"처럼 붙는다).
function cxAddText(m,v){if(m.afterTool&&m.text.trim()&&!/\n\s*$/.test(m.text))m.text+='\n\n';m.afterTool=false;m.text+=v;}
// 답이 끝났을 때: 대화창에서 주간보고 초안을 저장했으면 보고 있는 주간보고 화면을 바로 새로 고친다.
function cxAfterTurn(m){
  if(!m||m.err||!(m.tools||[]).some(x=>x==='주간보고 초안 저장'))return;
  try{window.WEEKNOTE_MOUNT?.reportSaved?.();}catch(e){}
}
// ---- 대화 목록 ----
async function cxLoadList(){
  try{const r=await fetch('/api/chat-sessions'+(CXQ?'?q='+encodeURIComponent(CXQ):''));if(r.ok)CXLIST=(await r.json()).sessions;}catch(e){}
  if(!CXQ&&CXLIST[0])CXSYNC=cxStamp(CXLIST[0]);   // 이 창에서 바뀐 것은 다른 창 변화로 보지 않는다
  cxDrawList();
}
// ---- 두 대화창 맞추기: 일봄 안 대화창과 「봄」 동그라미의 「일봄 대화」 창은 같은 대화를 이어서 보여 준다 ----
// 5초마다 가장 최근 대화를 보고, 다른 창에서 새 대화를 시작했거나 같은 대화에 질문이 늘었으면 그 대화를 연다(쓰는 중·답 받는 중이면 기다림).
let CXSYNC='';
const cxStamp=x=>x?`${x.id}|${x.turns}`:'';
async function cxSync(){
  if(document.hidden||CHAT.busy||CXQ)return;
  if(!CX_SOLO&&!CHATOPEN)return;
  if(($('#chatQ')?.value||'').trim())return;
  let list;try{const r=await fetch('/api/chat-sessions');if(!r.ok)return;list=(await r.json()).sessions||[];}catch(e){return;}
  const top=list[0],stamp=cxStamp(top);if(!top||stamp===CXSYNC)return;
  const first=!CXSYNC;CXSYNC=stamp;CXLIST=list;cxDrawList();
  if(first&&CHAT.cid)return;   // 처음 한 번은 지금 연 대화를 그대로 둔다
  if(top.id===CHAT.cid&&top.turns<=(CHAT.n||0))return;
  cxOpen(top.id,true);
}
setInterval(cxSync,5000);
function cxDrawList(){
  const box=$('#cxList');if(!box)return;
  if(!CXLIST.length){box.innerHTML=`<div class="cx-none">${CXQ?'찾는 대화가 없어요.':'아직 대화가 없어요.<br>물어보면 여기에 쌓여요.'}</div>`;return;}
  const now=new Date(),day=d=>{const x=new Date(d*1000);return Math.floor((new Date(now.getFullYear(),now.getMonth(),now.getDate())-new Date(x.getFullYear(),x.getMonth(),x.getDate()))/86400000);};
  const grp=s=>{const d=day(s.last);return d<=0?'오늘':d===1?'어제':d<7?'지난 7일':'그 전';};
  let last='';box.innerHTML=CXLIST.map(s=>{const g=grp(s),head=g!==last?`<div class="cx-grp">${g}</div>`:'';last=g;
    return `${head}<div class="cx-item ${s.id===CHAT.cid?'on':''}" onclick="cxOpen('${esc(s.id)}')" title="${esc(s.title)}"><div class="t">${s.busy?'<i class="busy"></i>':''}${esc(s.title)}</div>
      <div class="s">${esc(s.project||'모든 프로젝트')} · ${esc(s.ai)}</div><button class="del" title="대화 지우기" onclick="event.stopPropagation();cxDelete('${esc(s.id)}')">✕</button></div>`;}).join('');
}
let CXT=null;function cxSearch(v){CXQ=v.trim();clearTimeout(CXT);CXT=setTimeout(cxLoadList,250);}
async function cxOpen(id,force){
  if(CHAT.busy)return force?undefined:toast('답하는 중에는 다른 대화를 열 수 없어요.',true);
  if(id===CHAT.cid&&!force)return;
  let d;try{const r=await fetch('/api/chat-sessions/'+encodeURIComponent(id));if(!r.ok)throw 0;d=await r.json();}catch(e){return toast('대화를 열지 못했어요.',true);}
  const msgs=[];d.turns.forEach(t=>{msgs.push({role:'u',text:t.q});msgs.push({role:'a',text:t.a||'',tools:t.tools||[],ai:{engine:t.engine,model:t.model,effort:t.effort||''},err:t.status==='done'?'':(t.err||(t.status==='error'?'답을 받지 못했어요':''))});});
  const keep=force&&id===CHAT.cid?CHAT.msgs.filter(m=>m.local):[];   // 대표 에이전트 알림 정리처럼 이 창에만 있는 말은 남긴다
  CHAT={sid:d.session||'',cid:d.id,proj:d.project||'',msgs:[...msgs,...keep],busy:false,note:'',n:d.turns.length,ai:{engine:d.engine,model:d.model||'',effort:d.effort||''}};
  const lastTurn=d.turns[d.turns.length-1];
  if(lastTurn&&['queued','running'].includes(lastTurn.status)){const m=msgs[msgs.length-1];m.busy=true;m.err='';CHAT.busy=true;cxFollow(lastTurn.id,m);}
  cxKeep();chatPanelRender();if(window.innerWidth<760&&!CX_SOLO)cxSide(false);
}
// 다른 곳(새로고침 전·다른 창)에서 보낸 질문의 답을 끝날 때까지 받아 온다.
async function cxFollow(jid,m){
  const cid=CHAT.cid;
  for(let i=0;i<900&&CHAT.cid===cid;i++){
    await new Promise(r=>setTimeout(r,1500));
    let j;try{const r=await fetch('/api/automation/jobs/'+encodeURIComponent(jid));if(!r.ok)break;j=await r.json();}catch(e){continue;}
    let tools=[],err='',doneText='';const acc={text:'',afterTool:false};
    for(const ev of j.events||[]){if(ev.t==='text')cxAddText(acc,ev.v);else if(ev.t==='tool'){tools.push(ev.label||'기록 확인');acc.afterTool=true;}else if(ev.t==='done')doneText=ev.text||'';else if(ev.t==='error'||ev.t==='warn')err=ev.v;else if(ev.t==='session')CHAT.sid=ev.id;}
    m.text=acc.text.trim()?acc.text:doneText;m.tools=tools;m.err=err;
    if(!['queued','running'].includes(j.status)){m.busy=false;if(CHAT.cid===cid)CHAT.busy=false;cxAfterTurn(m);break;}
    if(CHAT.cid===cid&&typeof drawChat==='function')drawChat();
  }
  if(CHAT.cid===cid){m.busy=false;CHAT.busy=false;if(typeof drawChat==='function')drawChat();cxSendState();cxLoadList();}
}
async function cxDelete(id){
  const s=CXLIST.find(x=>x.id===id);if(!await uiConfirm(`'${s?.title||'이 대화'}' 대화를 지울까요? 대화 내용이 목록에서 사라지고 되돌릴 수 없어요. (대화로 바꾼 작업·문서는 그대로 남아요)`))return;
  const r=await fetch('/api/chat-sessions/'+encodeURIComponent(id),{method:'DELETE'});
  if(!r.ok){const j=await r.json().catch(()=>({}));return toast(j.detail||'지우지 못했어요.',true);}
  if(id===CHAT.cid)newChat();toast('대화를 지웠어요.');cxLoadList();
}
function cxSide(show){
  CXSIDE=show===undefined?!(CXSIDE??true):show;try{localStorage.setItem('gailab-chat-side',CXSIDE?'1':'0');}catch(e){}
  $('#chatPanelBody .cx')?.classList.toggle('noside',!CXSIDE);
}
try{const v=localStorage.getItem('gailab-chat-side');CXSIDE=v===null?window.innerWidth>=760:v==='1';}catch(e){CXSIDE=true;}
// 좁은 창(휴대폰·PC 「일봄 대화」 창)에서는 대화 목록이 대화를 덮으므로 처음엔 접어 두고, 대화를 고르거나 바깥을 누르면 접는다(넓은 화면 설정은 그대로 둠).
if(window.innerWidth<860)CXSIDE=false;
function cxSideNarrow(){if(window.innerWidth<860&&CXSIDE){CXSIDE=false;$('#chatPanelBody .cx')?.classList.add('noside');}}
document.addEventListener('click',e=>{if(window.innerWidth>=860||!CXSIDE)return;const cx=e.target.closest?.('#chatPanelBody .cx');if(cx&&!e.target.closest('.cx-side')&&!e.target.closest('[onclick*="cxSide"]'))cxSideNarrow();});
// ---- 대화 그리기 ----
const CX_SEND='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg>';
function cxGrow(t){t.style.height='auto';t.style.height=Math.min(t.scrollHeight,200)+'px';}
chatHtml=function(){
  const who=LEADNAME||'대표 에이전트',av=esc(who.slice(0,1));
  if(!CHAT.msgs.length){
    if(!chatReady())return '';   // 준비 전에는 위의 연결 안내만
    return `<div class="cv-empty"><div class="big">${av}</div><h2>무엇을 도와드릴까요?</h2>
      <p>${esc(who)}가 일봄의 기록을 조회하고, 문서를 만들고, 팀에 일을 맡겨요. 기록을 바꾸는 일은 실행 전에 확인을 받아요.</p>
      <div class="cv-cards">${cxExamples().map(([g,xs])=>`<div class="cv-card"><b>${esc(g)}</b>${xs.map(([x,go])=>`<button onclick="chatExample(this)" title="${go?'누르면 바로 물어봐요':'입력칸에 넣어요. 내용을 채워 보내세요'}">${esc(x.trim())}${go?'':' …'}</button>`).join('')}</div>`).join('')}</div></div>`;
  }
  return `<div class="cv">${CHAT.msgs.map((m,mi)=>{
    if(m.role==='u')return `<div class="cv-u"><div class="bub">${esc(m.text)}${cxImgs(m.text)}</div></div>`;
    const tools=m.tools||[],live=m.busy&&!m.text;
    const toolLine=live?`<div class="cv-now"><span class="cv-dots"><i></i><i></i><i></i></span>${tools.length?esc(tools[tools.length-1])+' 확인 중':'생각하는 중'}</div>`
      :tools.length?`<details class="cv-tools"><summary>✓ 도구 ${tools.length}개 사용 · ${esc([...new Set(tools)].slice(0,3).join(', '))}${new Set(tools).size>3?' 외':''}</summary><ul>${tools.map(x=>`<li>${esc(x)}</li>`).join('')}</ul></details>`:'';
    const screens=m.busy?[]:[...new Set(tools.map(x=>CX_TOOL_SCREEN[x]).filter(Boolean))].filter(cxScreenOk).slice(0,4);
    const prevQ=[...CHAT.msgs.slice(0,mi)].reverse().find(x=>x.role==='u')?.text||'';
    const acts=m.busy?'':`<div class="cv-acts">${m.text?`<button class="cv-btn" onclick="cxCopy(${mi})">복사</button>`:''}${prevQ&&mi===CHAT.msgs.length-1?`<button class="cv-btn" onclick="cxRetry(${mi})">다시 묻기</button>`:''}
      ${screens.length?`<span class="sep"></span>${screens.map(k=>cxGoBtn(k,CX_SCREENS[k][0]+' 열기')).join('')}`:''}</div>`;
    return `<div class="cv-a"><div class="cv-body"><div class="cv-meta"><span class="cv-av">${av}</span><b>${esc(who)}</b> · ${esc(cxAiName(m.ai))}</div>${toolLine}
      ${m.text?`<div class="cv-md">${cxMd(m.text)}</div>`:''}${(m.actions||[]).map((a,ai)=>actionCard(mi,ai,a)).join('')}${m.err?`<div class="cv-err">${esc(m.err)}</div>`:''}${acts}</div></div>`;
  }).join('')}</div>`;
};
drawChat=function(){
  $('#chatFab')?.classList.toggle('busy',CHAT.busy);   // 패널이 닫혀 있어도 답하는 중이면 단추에 점
  const el=$('#chatLog');if(!el)return;const stick=el.scrollHeight-el.scrollTop-el.clientHeight<120;el.innerHTML=chatHtml();if(stick)el.scrollTop=el.scrollHeight;
  cxSendState();
};
function cxSendState(){const b=$('#chatSend');if(b){b.disabled=CHAT.busy||!chatReady();b.title=CHAT.busy?'답하는 중…':'보내기 (Enter)';b.innerHTML=CX_SEND;}}
function cxCopy(i){const m=CHAT.msgs[i];if(m)navigator.clipboard?.writeText(m.text).then(()=>toast('답을 복사했어요.'),()=>toast('복사하지 못했어요.',true));}
function cxRetry(i){const q=[...CHAT.msgs.slice(0,i)].reverse().find(x=>x.role==='u')?.text;if(q)sendChat(q);}
newChat=function(){if(CHAT.busy)return;CHAT={sid:'',cid:'',msgs:[],busy:false,note:''};chatPanelRender();setTimeout(()=>$('#chatQ')?.focus(),0);};
chatPanelRender=function(){
  const keep=$('#chatQ')?.value||'';
  $('#chatPanelBody').innerHTML=`<div class="cx ${CXSIDE?'':'noside'}">
    <aside class="cx-side"><div class="top"><div class="cx-shead"><b>대화 목록</b><button type="button" onclick="cxSideNarrow()" aria-label="목록 닫기" title="목록 닫기">✕</button></div><button class="cx-new" onclick="newChat()" ${CHAT.busy?'disabled':''}>＋ 새 대화</button>
      <div class="cx-stabs" role="tablist"><button role="tab" class="${CXTAB==='chat'?'on':''}" aria-selected="${CXTAB==='chat'}" onclick="cxTab('chat')">대화</button><button role="tab" class="${CXTAB==='tasks'?'on':''}" aria-selected="${CXTAB==='tasks'}" onclick="cxTab('tasks')">맡긴 일 <span id="cxTaskN"></span></button></div>
      <input type="search" placeholder="대화 찾기" value="${esc(CXQ)}" oninput="cxSearch(this.value)" ${CXTAB==='tasks'?'hidden':''}></div><div class="cx-list" id="cxList"></div></aside>
    <section class="cx-main"><div class="cp-head"><button class="cx-tog" onclick="cxSide()" title="대화 목록 보기·숨기기" aria-label="대화 목록">☰</button>
      <div class="who"><b>대표 에이전트</b>${LEADNAME&&!/의 대표$/.test(LEADNAME)?` <span class="muted" style="font-weight:400">· ${esc(LEADNAME)}</span>`:''}<div class="muted" id="cpProj"></div></div>
      <div class="row" style="gap:6px"><button class="btn sm" onclick="closeChat()" aria-label="닫기">✕</button></div></div>
      <div id="cpSetup"></div><div id="chatLog" class="chat-log">${chatHtml()}</div>
      <div class="cx-foot"><div class="cx-box" id="cxBox"><div class="cx-ctx" id="cxCtx"></div><div class="cx-files" id="cxFiles"></div><textarea id="chatQ" rows="1" onkeydown="chatKey(event)" oninput="cxGrow(this)" onpaste="cxPaste(event)"></textarea>
        <div class="cx-bar"><button class="cx-att" onclick="$('#cxFile').click()" title="파일·사진 첨부 — 끌어다 놓거나 화면 캡처를 붙여 넣어도(Ctrl+V) 돼요" aria-label="파일·사진 첨부"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m21 11-8.6 8.6a5 5 0 0 1-7-7l8.5-8.6a3.3 3.3 0 0 1 4.7 4.7l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l8-7.9"/></svg></button><input type="file" id="cxFile" multiple hidden accept=".hwp,.hwpx,.docx,.pdf,.xlsx,.xls,.pptx,.txt,.md,.csv,.eml,.json,.png,.jpg,.jpeg,.gif,.webp,image/*" onchange="cxAddFiles(this.files);this.value=''"><span class="cx-mode" role="group" aria-label="보내는 방식"><button type="button" data-m="chat" onclick="cxMode('chat')" title="대표가 이 대화창에서 바로 답해요">바로 답</button><button type="button" data-m="task" onclick="cxMode('task')" title="대표(또는 고른 팀원)에게 맡겨 두면 뒤에서 처리하고 「맡긴 일」에 결과가 남아요">맡겨 두기</button></span><select id="cxTaskProj" class="cx-who" hidden title="어느 프로젝트의 일인지" aria-label="맡길 프로젝트"></select><select id="cxWho" class="cx-who" hidden title="누구에게 맡길지"></select>
        <button type="button" class="cx-gear" id="cxGear" onclick="cxGear(event)" title="AI·모델·노력 고르기" aria-label="AI·모델·노력 고르기" aria-expanded="false">⚙</button><span class="cx-ai" id="cxAi" onclick="cxGear(event)" title="AI·모델·노력 고르기"></span>
        <div class="cx-pop" id="cxPop" hidden><label>AI · 모델<select id="cxModel" onchange="cxPick(this.value)" title="답할 AI와 모델"></select></label><label id="cxEffortL">노력<select id="cxEffort" onchange="cxEffort(this.value)" hidden></select></label><div class="cx-acct" id="cxAcct"></div><button type="button" class="cx-mailbox" onclick="mailBoxOpen()" title="내 하이웍스 메일을 서버가 가져와 대표 에이전트가 정리해요">내 메일 연결</button></div><span class="hint" id="cxHint"></span>
        <button class="cx-send" id="chatSend" onclick="sendChat()" aria-label="보내기">${CX_SEND}</button></div></div>
        <div class="cx-note">AI 답은 틀릴 수 있어요. 바꾸는 일은 실행 전에 꼭 확인하세요.</div></div></section></div>`;
  const q=$('#chatQ');q.value=keep;cxGrow(q);chatPanelTop();cxDrawList();cxDrawPicker();cxSendState();cxDrawFiles();cxDropZone();cxDrawMode();cxCtxDraw();
  const el=$('#chatLog');if(el)el.scrollTop=CHAT.msgs.length?el.scrollHeight:0;   // 빈 대화는 맨 위(인사·예시)부터
  cxLoadOptions();
};
// 대화 목록은 패널을 열 때와 답이 끝날 때 새로 읽는다. 보낸 질문에는 그때 고른 AI·모델을 적어 둔다.
const companyOpenChat=openChat;
openChat=function(){companyOpenChat();cxLoadList();cxLoadOptions(true);};
const companySendChat=sendChat;
sendChat=async function(text){
  const before=CHAT.msgs.length,ai=cxSel();const run=companySendChat(text);
  if(CHAT.msgs.length>before){CHAT.msgs[CHAT.msgs.length-1].ai={...ai};const q=$('#chatQ');if(q)cxGrow(q);drawChat();setTimeout(cxLoadList,600);}
  await run;cxLoadList();
};
function chatExample(b){
  const [text,go]=CHAT_EXAMPLES.flatMap(([,xs])=>xs).find(([x])=>b.textContent.startsWith(x.trim()))||[b.textContent,0];
  if(go)return sendChat(text);
  const q=$('#chatQ');if(q){q.value=text.endsWith(' ')?text:text+'\n';cxGrow(q);q.focus();q.setSelectionRange(q.value.length,q.value.length);}
}
const companyChatPanelTop=chatPanelTop;
chatPanelTop=function(){
  companyChatPanelTop();
  // 대화가 묶인 곳(처음 화면에서 시작하면 모든 프로젝트). 아직 보내기 전이면 지금 화면 기준.
  const proj=CHAT.proj===undefined?chatContext():CHAT.proj;
  const name=proj&&(proj===S?.project?S?.title||proj:proj);
  const p=$('#cpProj');if(p)p.textContent=proj?`「${name}」 기준 · 다른 프로젝트·주간보고도 물어보세요`:'모든 프로젝트와 주간보고를 다뤄요';
  const q=$('#chatQ');if(q&&chatReady())q.placeholder='무엇이든 물어보세요  (Enter 보내기 · Shift+Enter 줄바꿈)';
  cxSendState();
  const head=document.querySelector('#chatPanelBody .cp-head .row');
  if(head&&!head.querySelector('[data-wide]')){
    const b=document.createElement('button');b.className='btn sm';b.dataset.wide='1';
    const panel=$('#chatPanel'),set=()=>{b.textContent=panel.classList.contains('wide')?'작게':'크게';b.title=panel.classList.contains('wide')?'대화창을 원래 크기로':'대화창을 화면 가득';};
    b.onclick=()=>{panel.classList.toggle('wide');try{localStorage.setItem('gailab-chat-wide',panel.classList.contains('wide')?'1':'');}catch(e){}set();};
    set();head.prepend(b);
  }
};
try{if(localStorage.getItem('gailab-chat-wide'))$('#chatPanel')?.classList.add('wide');}catch(e){}

// ---- 처음 화면은 대화가 중심: 오른쪽 아래 대화창을 처음 화면 맨 위에 붙여 놓는다 ----
// 같은 대화창(같은 대화)을 옮겨 붙이므로 처음 화면에서 시작한 대화를 프로젝트 안의 대화 단추로 이어 갈 수 있다.
(()=>{
  const st=document.createElement('style');
  st.textContent=`body:has(#landing.show) #landing .cpanel{display:block;position:static;inset:auto;width:auto;height:min(660px,calc(100vh - 140px));box-shadow:none;border-radius:14px;margin:0 0 30px;z-index:auto;overflow:hidden}
  #landing .cpanel .cp-head [data-wide],#landing .cpanel .cp-head [aria-label="닫기"]{display:none}
  #landing .lbody .page-head h1{font-size:20px}`;
  document.head.appendChild(st);
})();
function homeDock(){
  const panel=$('#chatPanel'),body=$('#landing .lbody');if(!panel||!body)return;
  if(panel.parentElement!==body){body.prepend(panel);}
  if(!$('#cpProj'))chatPanelRender();else chatPanelTop();
  cxLoadList();cxLoadOptions();
}
function homeUndock(){
  const panel=$('#chatPanel');if(!panel||!panel.closest('#landing'))return;
  $('#chatFab').before(panel);panel.classList.toggle('on',CHATOPEN);chatPanelTop();
}
const companyDrawLanding=drawLanding;
drawLanding=function(){
  const panel=$('#chatPanel'),focused=document.activeElement?.id==='chatQ';
  if(panel?.closest('#landing'))$('#chatFab').before(panel);   // 처음 화면을 다시 그리기 전에 빼 두었다가 다시 붙인다(쓰던 글·대화 유지)
  companyDrawLanding();homeDock();
  if(focused)$('#chatQ')?.focus();
};
// 처음 화면에서 나가면 대화창을 원래 자리(오른쪽 아래)로 돌려 놓는다.
new MutationObserver(()=>{if(!$('#landing').classList.contains('show'))homeUndock();}).observe($('#landing'),{attributes:true,attributeFilter:['class']});
if($('#landing')?.classList.contains('show')&&$('#landing .lbody'))homeDock();

// ---- PC 대화창 (연결 프로그램 2.8.0의 알림 영역 아이콘·Ctrl+Alt+B가 여는 대화 전용 창: /automation/?chat=solo) ----
// 대화창만 창 가득 보이고, 화면 열기 단추는 같은 창 묶음의 새 창에서 일봄 전체 화면으로 연다.
const CX_SOLO=new URLSearchParams(location.search).get('chat')==='solo';
if(CX_SOLO){
  document.body.classList.add('cx-solo');document.title='일봄 대화';
  document.querySelectorAll('link[rel~="icon"]').forEach(x=>x.remove());
  const ic=document.createElement('link');ic.rel='icon';ic.href='/static/ilbom-icon.png';document.head.appendChild(ic);
  const st=document.createElement('style');
  st.textContent=`body.cx-solo>*:not(#chatPanel):not(#toast):not(dialog):not(#verBar){display:none!important}
  body.cx-solo #chatPanel{display:block!important;position:fixed!important;inset:0!important;width:auto!important;height:auto!important;max-height:none!important;border-radius:0!important;box-shadow:none!important;margin:0!important}
  body.cx-solo #chatPanel .cp-head [data-wide],body.cx-solo #chatPanel .cp-head [aria-label="닫기"]{display:none}
  body.cx-solo.cx-auth>*:not(#chatPanel){display:revert!important}body.cx-solo.cx-auth #chatPanel{display:none!important}`;
  document.head.appendChild(st);
  // 처음 화면 정보(PC 준비 여부)가 늦게 오면 빈 대화의 인사·예시를 다시 그린다.
  homeDock=function(){const panel=$('#chatPanel');if(panel&&panel.closest('#landing'))$('#chatFab').before(panel);if(!CHATOPEN)openChat();else if(!CHAT.msgs.length&&!CHAT.busy)chatPanelRender();else chatPanelTop();};
  closeChat=function(){};   // 창을 닫는 것은 창의 ✕ 또는 단축키
  cxGo=async function(key,proj){
    try{localStorage.setItem('gailab-open-screen',JSON.stringify({key,proj:proj||CHAT.proj||'',at:Date.now()}));}catch(e){}
    window.open('/automation/','_blank');
  };
  // 로그인 화면이 떠 있으면(세션 만료) 창 제목으로 알려 연결 프로그램이 새 입장 주소로 다시 열게 한다.
  const watch=setInterval(()=>{
    const auth=document.querySelector('#auth.show');
    const loggedIn=typeof AUTH!=='undefined'&&AUTH?.user&&!AUTH.user.must_change;
    document.body.classList.toggle('cx-auth',!!auth&&!loggedIn);
    document.title=loggedIn||!AUTH?.enabled?'일봄 대화':'일봄 대화 · 로그인 필요';
    if(loggedIn&&!CHATOPEN&&typeof openChat==='function'){homeDock();}
  },400);
  setTimeout(()=>clearInterval(watch),3600*1000*12);
}else{
  // PC 대화창에서 누른 화면 열기: 30초 안에 연 새 창이면 그 화면으로 간다.
  (()=>{let want=null;try{want=JSON.parse(localStorage.getItem('gailab-open-screen')||'null');localStorage.removeItem('gailab-open-screen');}catch(e){}
    if(!want||Date.now()-want.at>30000)return;
    const t=setInterval(()=>{if(typeof AUTH!=='undefined'&&AUTH?.user&&typeof enterProject==='function'&&$('#landing')){clearInterval(t);CHAT.proj=want.proj;cxGo(want.key,want.proj);}},400);
    setTimeout(()=>clearInterval(t),20000);})();
}

// ---- 첨부: 대화창에 파일을 올리면 그 프로젝트의 01_수신원본에 원본 그대로 저장하고(server/chat_attach.py),
// 보내는 메시지에 「[첨부] …」 줄을 붙여 대표 에이전트가 읽기·양식에 맞춰 쓰기·자료로 넣기를 하게 한다.
let CXFILES=[],CXFPROJ='';
// 보낸 메시지의 「[첨부] …」 줄에 사진이 있으면 말풍선 안에 작게 보여 준다(누르면 새 창에서 크게).
function cxImgs(t){const m=String(t||'').match(/\[첨부\] 프로젝트 「([^」]+)」에 올린 파일: (.+)$/m);if(!m)return '';
  const fs=m[2].split(', ').filter(f=>/\.(png|jpe?g|gif|webp)$/i.test(f.trim()));if(!fs.length)return '';
  return `<div class="cx-imgs">${fs.map(f=>{const u='/automation/file-preview?'+new URLSearchParams({p:m[1],rel:f.trim()});return `<a href="${esc(u)}" target="_blank" rel="noopener"><img src="${esc(u)}" alt="${esc(f.split('/').pop())}" loading="lazy"></a>`;}).join('')}</div>`;}
// 파일은 한 개 3GB까지 원본 그대로 흘려 올린다(server/big_upload.py). 실행 파일만 막는다.
// 대표가 내용을 읽는 것은 한글·Word·PDF·엑셀·PPT·텍스트·CSV·메일·사진이고, 다른 파일(영상·압축·도면 등)은 보관만 해요.
const CXF_BAD=/\.(exe|msi|bat|cmd|com|scr|ps1|vbs|js|jse|wsf|hta|lnk|dll|sh)$/i,CXF_IMG=/\.(png|jpe?g|gif|webp)$/i,CXF_MAX=3*1073741824;
function cxSize(n){return n>=1073741824?(n/1073741824).toFixed(2)+'GB':n>=1048576?(n/1048576).toFixed(1)+'MB':Math.max(1,Math.round(n/1024))+'KB';}
function cxAddFiles(list){
  const add=[...(list||[])],bad=[];
  for(const f of add){if(CXF_BAD.test(f.name)){bad.push(f.name+' (실행 파일)');continue;}if(f.size>CXF_MAX){bad.push(f.name+' (3GB 넘음)');continue;}if(!f.size){bad.push(f.name+' (빈 파일)');continue;}if(CXFILES.length>=10){bad.push(f.name+' (한 번에 10개까지)');continue;}CXFILES.push(f);}
  if(bad.length)toast('올릴 수 없는 파일: '+bad.join(', '),true);
  cxDrawFiles();cxSendState();$('#chatQ')?.focus();
}
function cxDrawFiles(){
  const box=$('#cxFiles');if(!box)return;
  const proj=chatProject(),projs=(typeof LAND!=='undefined'&&LAND.list||[]).map(p=>p.name);
  if(!proj&&!CXFPROJ&&projs.length)CXFPROJ='';
  box.innerHTML=CXFILES.map((f,i)=>`<span class="cx-file" title="${esc(f.name)}">${CXF_IMG.test(f.name)?`<img class="cx-thumb" src="${cxThumb(f)}" alt="">`:''}<span>${esc(f.name)}</span><small>${cxSize(f.size)}</small><button onclick="cxDropFile(${i})" aria-label="첨부 빼기">✕</button></span>`).join('')
    +(CXFILES.length&&!proj?`<select onchange="CXFPROJ=this.value" title="첨부를 넣을 프로젝트"><option value="">넣을 프로젝트 고르기</option>${projs.map(n=>`<option ${CXFPROJ===n?'selected':''}>${esc(n)}</option>`).join('')}</select>`:'');
}
function cxThumb(f){if(!f._url)f._url=URL.createObjectURL(f);return f._url;}
function cxDropFile(i){CXFILES.splice(i,1);cxDrawFiles();cxSendState();}
function cxPaste(e){const fs=[...(e.clipboardData?.files||[])];if(fs.length){e.preventDefault();cxAddFiles(fs);}}
function cxDropZone(){
  const box=$('#cxBox'),panel=$('#chatPanel');if(!panel||panel.dataset.drop)return;panel.dataset.drop='1';
  panel.addEventListener('dragover',e=>{if([...(e.dataTransfer?.types||[])].includes('Files')){e.preventDefault();$('#cxBox')?.classList.add('drop');}});
  panel.addEventListener('dragleave',e=>{if(!panel.contains(e.relatedTarget))$('#cxBox')?.classList.remove('drop');});
  panel.addEventListener('drop',e=>{if(e.dataTransfer?.files?.length){e.preventDefault();$('#cxBox')?.classList.remove('drop');cxAddFiles(e.dataTransfer.files);}});
}
// 파일 하나를 본문 그대로 보낸다(base64 로 바꾸지 않아 3GB도 브라우저 메모리에 올리지 않는다). onp(보낸 바이트).
// 큰 파일 올리기(server/big_upload.py). 90MB가 넘으면 48MB씩 나눠 보낸다 — https://ilbomi.com 앞단 Cloudflare 가 요청 하나를 100MB까지만 넘기기 때문.
// 한 조각이 끊기면 세 번까지 같은 자리부터 다시 보낸다.
const CX_PIECE=48*1048576,CX_WHOLE=90*1048576;
function cxSend(url,body,onp){return new Promise((ok,no)=>{
  const x=new XMLHttpRequest();x.open('POST',url);
  x.setRequestHeader('X-Requested-With','Weeknote');x.setRequestHeader('Content-Type','application/octet-stream');
  x.upload.onprogress=e=>{if(e.lengthComputable&&onp)onp(e.loaded);};
  x.onload=()=>{let j={};try{j=JSON.parse(x.responseText||'{}');}catch(e){}if(x.status>=200&&x.status<300)ok(j);else{const d=j.detail;const err=new Error((d&&d.message)||d||'');err.status=x.status;err.have=d&&d.have;no(err);}};
  x.onerror=()=>{const err=new Error('');err.status=0;no(err);};
  x.send(body);});}
async function cxUpload(proj,f,mode,onp){
  const q={project:proj,name:f.name,mode:mode||'chat'},cut=`「${f.name}」을 올리다 연결이 끊겼어요. 다시 올려 주세요.`;
  if(f.size<=CX_WHOLE){
    try{return await cxSend('/api/upload-file?'+new URLSearchParams(q),f,onp);}
    catch(e){throw new Error(e.message||(e.status?`「${f.name}」을 올리지 못했어요.`:cut));}
  }
  const id=[...crypto.getRandomValues(new Uint8Array(16))].map(b=>b.toString(16).padStart(2,'0')).join('');
  let at=0,tries=0;
  while(true){
    const piece=f.slice(at,Math.min(at+CX_PIECE,f.size));
    try{
      const j=await cxSend('/api/upload-file?'+new URLSearchParams({...q,upload:id,offset:at,total:f.size}),piece,n=>onp&&onp(at+n));
      tries=0;if(j.file)return j;at=j.next;
    }catch(e){
      if(e.status===409&&Number.isFinite(e.have)){at=e.have;continue;}   // 서버가 받은 자리부터 잇는다
      if(e.status&&e.status!==502&&e.status!==503&&e.status!==504&&e.status!==520&&e.status!==524)throw new Error(e.message||`「${f.name}」을 올리지 못했어요.`);
      if(++tries>3)throw new Error(cut);
      await new Promise(r=>setTimeout(r,1500*tries));
    }
  }
}
async function cxUploadAll(proj,files,mode){
  const total=files.reduce((a,f)=>a+f.size,0)||1,out=[];let done=0,last=0;
  for(const f of files){
    const j=await cxUpload(proj,f,mode,n=>{const t=Date.now();if(t-last>700){last=t;toast(`파일 올리는 중… ${Math.floor((done+n)/total*100)}% (${cxSize(done+n)} / ${cxSize(total)})`);}});
    done+=f.size;out.push(j);
  }
  return out;
}
const cxSendNoFiles=sendChat;
sendChat=async function(text){
  if(!CXFILES.length||!chatReady())return cxSendNoFiles(text);   // PC가 준비 안 됐으면 올리지 않고 안내만
  if(CHAT.busy)return;
  const q=$('#chatQ'),msg=String(text??q?.value??'').trim(),proj=chatProject()||CXFPROJ;
  if(!proj)return toast('첨부를 넣을 프로젝트를 먼저 골라 주세요.',true);
  const btn=$('#chatSend');if(btn)btn.disabled=true;toast(`파일 ${CXFILES.length}개를 올리는 중이에요…`);
  let saved;
  try{
    saved=await cxUploadAll(proj,CXFILES,'chat');toast(`파일 ${saved.length}개를 올렸어요.`);
  }catch(e){if(btn)btn.disabled=false;return toast(String(e.message||e),true);}
  CXFILES=[];cxDrawFiles();if(q){q.value='';cxGrow(q);}
  const line=`[첨부] 프로젝트 「${proj}」에 올린 파일: ${saved.map(x=>x.file).join(', ')}`;
  return cxSendNoFiles(`${msg||'첨부한 파일을 확인해 줘.'}\n\n${line}`);
};

// ---- 대화 이어 보기: 대화창마다 지금 대화를 기억한다 ----
// 브라우저 탭은 탭마다(sessionStorage), PC 대화창은 창 하나로(localStorage — 그 창만 쓰는 브라우저 프로필).
// 처음 화면·프로젝트마다 마지막 대화를 따로 기억해 새로고침·다시 열기·프로젝트 바꾸기에도 그 대화로 돌아온다.
const CXKEEP_KEY='gailab-chat-keep';
function cxStore(){try{return CX_SOLO?localStorage:sessionStorage;}catch(e){return null;}}
function cxKeepMap(){try{return JSON.parse(cxStore()?.getItem(CXKEEP_KEY)||'{}')||{};}catch(e){return {};}}
function cxScope(){try{return chatContext()||'home';}catch(e){return 'home';}}
function cxKeep(){
  if(!CHAT.cid)return;const m=cxKeepMap();m[cxScope()]=CHAT.cid;m.last=CHAT.cid;
  try{cxStore()?.setItem(CXKEEP_KEY,JSON.stringify(m));}catch(e){}
}
function cxForget(){const m=cxKeepMap();const c=m[cxScope()];delete m[cxScope()];if(m.last===c)delete m.last;try{cxStore()?.setItem(CXKEEP_KEY,JSON.stringify(m));}catch(e){}}
let CXRESTORING=false;
async function cxRestore(scopeOnly){
  if(CXRESTORING||CHAT.busy||CHAT.msgs.length)return;
  const m=cxKeepMap(),id=m[cxScope()]||(scopeOnly?'':m.last);if(!id)return;
  CXRESTORING=true;
  try{const r=await fetch('/api/chat-sessions/'+encodeURIComponent(id));if(r.status===404){const k=cxKeepMap();for(const x in k)if(k[x]===id)delete k[x];cxStore()?.setItem(CXKEEP_KEY,JSON.stringify(k));return;}}catch(e){return;}finally{CXRESTORING=false;}
  if(!CHAT.msgs.length&&!CHAT.busy)await cxOpen(id);
}
// 보낸 뒤·새 대화를 누를 때 기억을 고친다.
{const keepSend=sendChat;sendChat=async function(text){const r=keepSend(text);setTimeout(cxKeep,1200);const out=await r;cxKeep();return out;};}
{const keepNew=newChat;newChat=function(){if(CHAT.busy)return;cxForget();return keepNew();};}
// 처음 그려질 때(로그인 직후)와 왼쪽 위에서 프로젝트를 바꿀 때 그 자리의 마지막 대화로.
{const boot=setInterval(()=>{   // 로그인하고 처음 화면이나 프로젝트 화면이 뜨면 한 번(대화창이 닫혀 있어도 — 답을 기다리던 대화는 이어서 받는다)
  if(typeof AUTH==='undefined'||!AUTH?.user)return;
  const ready=$('#landing')?.classList.contains('show')||(typeof S!=='undefined'&&S?.project);if(!ready)return;
  clearInterval(boot);cxRestore(false);},300);
 setTimeout(()=>clearInterval(boot),60000);}
$('#proj')?.addEventListener('change',()=>setTimeout(()=>cxRestore(true),50));

// ---- 종 알림: 새 메일·검토 대기·맡긴 일·수정 요청·가입 승인 목록(server/notices.py, 동그라미와 「봤음」을 같이 씀) ----
let BELL={items:[],count:0};
async function bellLoad(){try{const r=await fetch('/api/notices');if(r.ok){const j=await r.json();BELL.items=j.items||[];BELL.count=j.count||0;}}catch(e){}bellDot();}
function bellDot(){const b=$('#bell');if(!b)return;b.classList.toggle('has',BELL.count>0);   // 알림 = 새로 생긴 일만. 처리할 일(검토 대기 등)은 「오늘 할 일」에서b.title=BELL.count?`알림 ${BELL.count}건`:'알림';
  const i=b.querySelector('i');if(i){i.textContent=BELL.count?(BELL.count>99?'99+':String(BELL.count)):'';i.classList.toggle('n',BELL.count>0);}}   // 새 알림은 숫자로, 검토 대기만 있으면 점
function bellClose(){$('#bellPop')?.remove();}
async function bellToggle(e){
  e?.stopPropagation();if($('#bellPop'))return bellClose();
  await bellLoad();const b=$('#bell'),r=b.getBoundingClientRect();
  const rows=[...BELL.items];   // 알림 = 새로 생긴 일만 (검토 대기처럼 계속 남는 일은 「오늘 할 일」·메뉴 숫자에서)
  const pop=document.createElement('div');pop.id='bellPop';pop.className='bellpop';pop.setAttribute('role','menu');
  pop.style.position='fixed';pop.style.top=(r.bottom+6)+'px';pop.style.right=Math.max(8,window.innerWidth-r.right)+'px';
  pop.innerHTML=`<div class="hd">알림<span class="muted" style="font-weight:400;font-size:12px">새로 생긴 일 · <a href="#" onclick="event.preventDefault();mailBoxOpen()">내 메일 연결</a></span></div>`+(rows.length?rows.map((x,i)=>x.kind==='order'?bellOrder(x,i):x.detail?bellMail(x,i):`<button class="it" role="menuitem" onclick="bellGo(${i})"><b>${esc(x.label)}</b> · ${esc(x.title)}<small>${esc(x.project||'')}</small></button>`).join(''):'<div class="empty">새 알림이 없어요.</div>');
  const hint=mbHintHtml(await mbState());if(hint)pop.querySelector('.hd').insertAdjacentHTML('afterend',hint);
  pop._rows=rows;document.body.appendChild(pop);pop.querySelector('.it')?.focus();
  if(BELL.count){fetch('/api/notices/seen',{method:'POST'}).catch(()=>{});BELL.count=0;bellDot();}
}
// 메일 알림 한 줄 = 펼치는 토글: 대표 에이전트가 정리한 보낸 사람·넣은 프로젝트(이유)·요약·할 일·업무 지시 (server/mail_triage.py)
// 같은 메일을 여러 명이 받아도 한 건: 분류는 모두 같이(누가 고치면 모두에게, 이력), 「나와는 상관없음」은 나만, 「내가 맡을게요」는 모두에게 보인다.
const MAIL_ACT={file:'넣음',move:'옮김',keep:'미분류로 둠',claim:'맡음',unclaim:'맡기 취소',dismiss:'나와는 상관없음',copy:'받음',suggest:'제안'};
function bellWhen(t){const d=new Date(t*1000);return `${d.getMonth()+1}/${d.getDate()} ${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`;}
function bellMail(x,i,from='bellPop'){
  const d=x.detail,un=d.status==='unassigned',ch=d.choices||[],cl=d.claims||[];
  const claimOf=n=>cl.find(c=>c.todo===n);
  const claimBtn=n=>{const c=claimOf(n);return c?(c.mine?` <span class="pill conf" style="font-size:11px">내가 맡음</span> <button class="btn sm" onclick="bellClaim(${i},'${from}',${n},1)" title="다른 사람이 맡을 수 있게 내려놓아요">내려놓기</button>`:` <span class="pill" style="font-size:11px">${esc(c.name)}님이 맡음</span>`):` <button class="btn sm" onclick="bellClaim(${i},'${from}',${n})" title="함께 받은 사람에게 내가 맡았다고 보여요">내가 맡을게요</button>`;};
  const by=d.decided_by?({'회사 AI':'회사 AI가 정함','규칙':'키워드 규칙으로 정함','앞 메일':'앞 메일을 따라 정함'}[d.decided_by]||`${d.decided_by}님이 정함`):'';
  return `<details class="bit${x.label==='업무 지시'?' ord':''}"><summary><b>${esc(x.label)}</b> · ${esc(x.title)}<small>${esc(d.from)} → ${esc(d.project)}${d.member?' · 내 프로젝트':''}${(d.with||[]).length?` · 함께 받음 ${d.with.length}`:''}${d.instruction&&d.assignee?` · 담당 ${esc(d.assignee)}`:''}${cl.length&&!cl.some(c=>c.mine)?` · ${esc(cl[0].name)}님이 맡음`:''}</small></summary>
    <div class="bd"><div><b>보낸 사람</b> ${esc(d.from)}${d.email&&d.email!==d.from?` <span class="muted">${esc(d.email)}</span>`:''}</div>
    ${(d.with||[]).length?`<div><b>함께 받은 사람</b> ${esc(d.with.join(', '))} <span class="muted">— 같은 메일은 한 건으로 묶여요</span></div>`:''}
    <div><b>프로젝트</b> ${esc(d.project)}${!un?` <span class="pill ${d.member?'conf':''}" style="font-size:11px">${d.member?'내가 참여':'참여 안 함'}</span>`:''}${by?` <span class="muted">· ${esc(by)}</span>`:''}${d.reason?` <span class="muted">— ${esc(d.reason)}</span>`:''}</div>
    <div><b>요약</b> ${esc(d.summary||'(요약 없음)')}</div>
    ${d.todos?.length?`<div><b>할 일</b><ul>${d.todos.map((t,n)=>`<li>${esc(t)}${claimBtn(n)}</li>`).join('')}</ul></div>`:`<div><b>맡은 사람</b>${claimBtn(-1)}</div>`}
    ${(d.history||[]).length?`<details style="font-size:12px"><summary class="muted" style="cursor:pointer">바뀐 기록 ${d.history.length}건</summary>${d.history.map(h=>`<div class="muted">${bellWhen(h.at)} ${esc(h.name||'')} · ${esc(MAIL_ACT[h.action]||h.action)}${h.detail?` — ${esc(h.detail)}`:''}</div>`).join('')}</details>`:''}
    <div class="acts">${!un&&(d.todos||[]).length?`<button class="btn sm pri" onclick="bellDelegate(${i},'${from}')" title="대표 에이전트에게 이 메일 처리를 부탁하는 글을 입력칸에 넣어요. 보내면 필요한 팀에 나눠 맡기고 끝나면 대화로 보고해요">처리 부탁</button>`:''}${d.source?`<button class="btn sm" onclick="bellGo(${i},'${from}')">받은 자료함에서 보기</button>`:''}</div>
    ${d.can_decide&&ch.length?`<div class="acts"><select class="sm" id="bpj${from}${i}" title="고치면 함께 받은 사람 모두에게 반영돼요"><option value="">${un?'프로젝트 고르기':'다른 프로젝트로'}</option>${ch.filter(n=>n!==d.project).map(n=>`<option ${n===d.suggest?'selected':''}>${esc(n)}</option>`).join('')}</select><button class="btn sm pri" onclick="bellAssign(${i},'${from}')">${un?'넣기':'옮기기'}</button></div>`:''}
    <div class="acts">${d.can_decide?`<button class="btn sm" onclick="bellKeep(${i},'${from}')" title="모두에게 미분류로 둬요(프로젝트에 들어가 있었다면 빼요). 정리·원문은 그대로 남아요">모두에게 미분류</button>`:''}<button class="btn sm" onclick="bellDismiss(${i},'${from}')" title="내 알림에서만 지워요. 분류와 다른 사람 알림은 그대로예요">나와는 상관없음</button></div></div></details>`;
}
// 「일봄 대화」 창(동그라미·Ctrl+Alt+B로 여는 창) 맨 위: 최근 알림 토글. 메일은 대표 에이전트 정리(보낸 사람·프로젝트·요약·할 일)를 펼쳐 본다.
let CXNOTES=[];
async function cxNotices(){
  if(!CX_SOLO)return;
  try{const r=await fetch('/api/notices?recent=1');if(!r.ok)return;CXNOTES=(await r.json()).items||[];}catch(e){return;}
  cxNoticesDraw();cxDigest();mbHint();
}
// 대표 에이전트의 알림 정리: 새로 온 일을 대화 안에 한 번 정리해 준다(화면에만, 서버 대화 기록에는 저장하지 않음).
// 업무 지시 → 메일(보낸 사람·프로젝트·요약·할 일) → 그 밖의 알림 순. 미분류 메일은 어디에 넣을지 묻는다.
function cxDigest(){
  let last=0;try{last=+localStorage.getItem('gailab-digest-at')||0;}catch(e){}
  const fresh=CXNOTES.filter(x=>x.at>last);if(!fresh.length)return;
  try{localStorage.setItem('gailab-digest-at',String(Math.max(...fresh.map(x=>x.at))));}catch(e){}
  const order=[...fresh].sort((a,b)=>(b.label==='업무 지시')-(a.label==='업무 지시')||(!!b.detail)-(!!a.detail)||b.at-a.at);
  const orders=order.filter(x=>x.kind==='order'),mails=order.filter(x=>x.detail&&x.kind!=='order'),others=order.filter(x=>!x.detail);
  const lines=[`새로 온 일 ${fresh.length}건을 정리했어요.`,''];
  orders.forEach(x=>{const d=x.detail;
    if(d.to_me&&x.label==='업무 지시'){lines.push(`**⚠ 업무 지시 · ${d.title}** — ${d.from}님이 보냄 (${d.project}${d.due?`, 기한 ${d.due}`:''})`);
      lines.push(...d.request.split(/\n/).map(t=>'> '+t));lines.push('- 위 「최근 알림」에서 **내가 할게요** · **내 에이전트에게 맡기기** · **못 해요**를 고르거나, 저에게 「그 지시 내 에이전트에게 맡겨」라고 말해 주세요.','');}
    else if(d.to_me){lines.push(`- 지시 취소 · ${d.title} (${d.from}님이 거뒀어요)`,'');}
    else{lines.push(`**지시 답 · ${d.to}님: ${d.status_label}** — ${d.title}`);if(d.reply)lines.push(`- 남긴 말: ${d.reply}`);
      if(d.task&&d.task.result)lines.push(`- ${d.to}님 에이전트 결과: ${d.task.result.replace(/\s+/g,' ').slice(0,300)}${d.task.result.length>300?'…':''}`);lines.push('');}
  });
  mails.forEach((x,n)=>{const d=x.detail;
    lines.push(`**${n+1}. ${x.label==='업무 지시'?'⚠ 업무 지시 · ':''}${x.title.replace(/\s+/g,' ')}**`);
    lines.push(`- 보낸 사람: ${d.from}${d.email&&d.email!==d.from?` (${d.email})`:''}`);
    lines.push(`- 프로젝트: ${d.project}${d.status!=='unassigned'?(d.member?' (내가 참여하는 프로젝트)':' (내가 참여하지 않는 프로젝트)'):''}${d.reason?` — ${d.reason}`:''}`);
    if(d.instruction&&d.assignee)lines.push(`- 담당: ${d.assignee}`);
    if((d.with||[]).length)lines.push(`- 함께 받은 사람: ${d.with.join(', ')} (같은 메일은 한 건으로 묶었어요)`);
    const others=(d.claims||[]).filter(c=>!c.mine);if(others.length)lines.push(`- 이미 맡은 사람: ${[...new Set(others.map(c=>c.name))].join(', ')} — 남은 일만 보면 돼요.`);
    lines.push(`- 요약: ${d.summary||'(요약 없음)'}`);
    if((d.todos||[]).length){lines.push('- 할 일:');d.todos.forEach((t,n)=>{const c=(d.claims||[]).find(c=>c.todo===n);lines.push(`  - ${t}${c?(c.mine?' (내가 맡음)':` (${c.name}님이 맡음)`):''}`);});}
    if((d.teams||[]).length)lines.push(`- 맡길 팀: ${d.teams.join(', ')} — 「맡겨 둬」라고 하면 이 팀에만 맡길게요.`);
    if(d.status==='unassigned')lines.push(d.suggest?`- 「${d.suggest}」 같지만 내가 참여하지 않는 프로젝트라 넣지 않았어요. 맞으면 위 「최근 알림」에서 **넣기**, 아니면 **모두에게 미분류**를 눌러 주세요.`:`- 어느 프로젝트인지 몰라요. 위 「최근 알림」에서 프로젝트를 골라 **넣기**를 누르거나, 넣을 곳이 없으면 **모두에게 미분류**를 눌러 주세요. 나와 상관없는 메일이면 **나와는 상관없음**.`);
    lines.push('');});
  const done=others.filter(x=>x.kind==='task'),rest=others.filter(x=>x.kind!=='task');
  done.forEach(x=>{lines.push(`**${x.label==='맡긴 일 끝남'?'✅ 끝났어요':'⚠ 못 끝냈어요'} · ${x.title}**${x.agent?` — ${x.agent}`:''}${x.project?` (${x.project})`:''}`);
    if(x.result)lines.push(...String(x.result).trim().split(/\n/).slice(0,8).map(t=>'> '+t),...(String(x.result).split(/\n/).length>8?['> …']:[]));
    lines.push('- 전체 결과는 [에이전트 오피스](ilbom:agents) 「맡긴 일」에서 봐요. 이어서 할 일이 있으면 그대로 말씀하세요.','');});
  if(rest.length){lines.push('그 밖의 알림');rest.forEach(x=>lines.push(`- ${x.label} · ${x.title}${x.project?` (${x.project})`:''}`));}
  CHAT.msgs.push({role:'a',local:true,tools:[],text:lines.join('\n').trim()});
  if(typeof drawChat==='function')drawChat();
}
function cxNoticesDraw(){
  if(!CX_SOLO)return;
  let box=$('#cxNotices');const host=$('#chatPanelBody');if(!host)return;
  if(!box){box=document.createElement('div');box.id='cxNotices';box.className='bellpop cxnotes';host.prepend(box);}
  if(!CXNOTES.length){box.hidden=true;return;}
  box.hidden=false;box._rows=CXNOTES;
  const need=CXNOTES.filter(x=>x.kind==='mail'&&x.detail?.status==='unassigned').length;
  box.innerHTML=`<details><summary class="hd" style="cursor:pointer">최근 알림 ${CXNOTES.length}건${need?` · <span style="color:#b3261e">프로젝트 정할 메일 ${need}건</span>`:''}<span class="muted" style="font-weight:400;font-size:12px">대표 에이전트가 아래 대화에 정리했어요 · 펼치기</span></summary>${CXNOTES.map((x,i)=>x.kind==='order'?bellOrder(x,i,'cxNotices'):x.detail?bellMail(x,i,'cxNotices'):`<div class="it"><b>${esc(x.label)}</b> · ${esc(x.title)}<small>${esc(x.project||'')}</small></div>`).join('')}</details>`;
}
// 메일 알림 → 처리 부탁: 요약·할 일·추천 팀을 부탁하는 글로 입력칸에 채운다(보내기는 사람이). 대표가 팀에 넘기고 끝나면 보고한다.
function bellDelegate(i,from='bellPop'){
  const x=$('#'+from)?._rows?.[i];if(!x||typeof agOpenChat!=='function')return;const d=x.detail;bellClose();
  const text=[`메일 「${x.title.split(' — ')[0]}」(${d.from}) 건을 처리해 줘.`,`요약: ${d.summary}`,'할 일:',...(d.todos||[]).map(t=>'- '+t),
    ...((d.teams||[]).length?[`필요한 팀: ${d.teams.join(', ')} (이 팀에만 넘기고 끝나면 보고해 줘)`]:[]),`근거 메일: [[${d.source}]]`].join(String.fromCharCode(10));
  agOpenChat(text,'','chat',d.project&&d.project!=='미분류'?d.project:'');
}
async function bellPost(url,body){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||j.detail||'바꾸지 못했어요');return j;}
async function bellAfter(from){if(from==='cxNotices'){await cxNotices();}else{bellClose();bellLoad();}}
async function bellKeep(i,from='bellPop'){
  const x=$('#'+from)?._rows?.[i];if(!x)return;
  if(x.detail.status==='filed'&&!await uiConfirm(`「${x.title}」을 ${x.detail.project}에서 빼고 모두에게 미분류로 둘까요? 함께 받은 사람에게도 반영돼요.`))return;
  try{const j=await bellPost('/api/mail-triage/'+x.detail.id+'/keep');toast(j.message);x.detail.status='kept';await bellAfter(from);}catch(e){toast(e.message,true);}
}
async function bellAssign(i,from='bellPop'){
  const x=$('#'+from)?._rows?.[i],p=$('#bpj'+from+i)?.value;if(!x||!p)return toast('넣을 프로젝트를 고르세요.',true);
  try{const j=await bellPost('/api/mail-triage/'+x.detail.id+'/assign',{project:p});toast(j.message);x.detail.status='filed';x.detail.project=p;x.detail.source=j.source;x.project=p;await bellAfter(from);}catch(e){toast(e.message,true);}
}
async function bellDismiss(i,from='bellPop'){
  const x=$('#'+from)?._rows?.[i];if(!x)return;
  try{const j=await bellPost('/api/mail-triage/'+x.detail.id+'/dismiss');toast(j.message);await bellAfter(from);}catch(e){toast(e.message,true);}
}
async function bellClaim(i,from='bellPop',todo=-1,off=0){
  const x=$('#'+from)?._rows?.[i];if(!x)return;
  try{const j=await bellPost('/api/mail-triage/'+x.detail.id+'/claim',{todo,off:!!off});toast(j.message);await bellAfter(from);}catch(e){toast(e.message,true);}
}
// 사람 사이 업무 지시 토글(server/person_orders.py): 받은 사람은 내가 할게요·내 에이전트에게 맡기기·끝났어요·못 해요, 보낸 사람은 취소.
function bellOrder(x,i,from='bellPop'){
  const d=x.detail,open=['sent','accepted','delegated'].includes(d.status);
  const who=d.to_me?`${esc(d.from)}님이 보냄`:`${esc(d.to)}님에게 보냄`;
  const b=(a,t,tip,pri)=>`<button class="btn sm${pri?' pri':''}" onclick="orderAct(${i},'${from}','${a}')" title="${tip}">${t}</button>`;
  const acts=!open?'':d.to_me?(d.status==='sent'?b('accept','내가 할게요','보낸 사람에게 맡았다고 알려요',1):'')+(d.status!=='delegated'?b('delegate','내 에이전트에게 맡기기',`내 PC의 대표 에이전트가 처리해요. 결과는 ${esc(d.from)}님에게도 가요`):'')+b('done','끝났어요','끝났다고 알려요(한 줄 남길 수 있어요)')+b('decline','못 해요','이유를 한 줄 남겨요')
    :b('cancel','지시 취소','받은 사람에게서 이 지시를 거둬요');
  return `<details class="bit${d.to_me&&d.status==='sent'?' ord':''}"><summary><b>${esc(x.label)}</b> · ${esc(d.title)}<small>${who} · ${esc(d.project)}${d.due?` · 기한 ${esc(d.due)}`:''} · ${esc(d.status_label)}</small></summary>
    <div class="bd"><div><b>${d.to_me?'보낸 사람':'받는 사람'}</b> ${esc(d.to_me?d.from:d.to)} <span class="muted">· ${bellWhen(d.created)}</span></div>
    <div><b>프로젝트</b> ${esc(d.project)}${d.due?` · <b>기한</b> ${esc(d.due)}`:''}</div>
    <div style="white-space:pre-wrap;margin:4px 0">${esc(d.request)}</div>
    <div><b>상태</b> ${esc(d.status_label)}${d.reply?` <span class="muted">— ${esc(d.reply)}</span>`:''}</div>
    ${d.task&&d.task.result?`<details style="font-size:12.5px"><summary class="muted" style="cursor:pointer">${esc(d.to)}님 에이전트 결과</summary><div style="white-space:pre-wrap">${esc(d.task.result)}</div></details>`:''}
    ${acts?`<div class="acts">${acts}</div>`:''}</div></details>`;
}
async function orderAct(i,from,act){
  const x=$('#'+from)?._rows?.[i];if(!x)return;const d=x.detail;let note='';
  if(act==='decline'){note=await uiPrompt(`「${d.title}」을 못 하는 이유를 ${d.from}님에게 한 줄 남겨 주세요.`,'');if(note==null||!String(note).trim())return;}
  if(act==='done'){note=await uiPrompt(`${d.from}님에게 남길 말(비워도 돼요)`,'');if(note==null)return;}
  if(act==='delegate'&&!await uiConfirm(`「${d.title}」을 내 대표 에이전트에게 맡길까요? 내 PC에서 처리되고, 결과는 ${d.from}님에게도 가요.`))return;
  if(act==='cancel'&&!await uiConfirm(`${d.to}님에게 보낸 「${d.title}」 지시를 취소할까요?`))return;
  try{const j=await bellPost('/api/orders/'+d.id+'/reply',{action:act,note:String(note||'')});toast(j.message);await bellAfter(from);}catch(e){toast(e.message,true);}
}
// 내 메일 연결: 내 하이웍스 메일을 서버가 10분마다 가져와 대표 에이전트가 정리한다(server/mail_boxes.py). 비밀번호는 서버에 암호화해 두고 다시 보여 주지 않는다.
// 직원은 회사 공용 메일함(관리자 메일)을 보지 않고 내 메일함 메일만 본다 → 연결하지 않았거나 멈췄으면 대화창·종 알림 맨 위에 안내 띠.
let MBST=null,MBAT=0;
async function mbState(force){
  if(!force&&MBST&&Date.now()-MBAT<60000)return MBST;
  try{const r=await fetch('/api/mail-box');if(r.ok){MBST=await r.json();MBAT=Date.now();}}catch(e){}
  return MBST;
}
function mbHintHtml(st){
  if(!st)return '';
  const msg=!st.connected?'내 하이웍스 메일을 아직 연결하지 않았어요. 연결해야 나에게 온 메일을 대표 에이전트가 정리하고 알려 줘요(회사 공용 메일함은 관리자만 봐요).'
    :st.paused||st.status==='error'?'내 메일을 가져오지 못하고 있어요'+(st.message?` — ${esc(st.message)}`:'')+'. 비밀번호를 다시 넣어 주세요.':'';
  return msg?`<div class="mbhint" style="margin:6px 8px;padding:8px 10px;border-radius:8px;background:#fff5e8;border:1px solid #f0c98a;font-size:12.5px;line-height:1.55">${msg} <button class="btn sm pri" style="margin-left:4px" onclick="mailBoxOpen()">내 메일 연결</button></div>`:'';
}
async function mbHint(){
  if(!CX_SOLO)return;const host=$('#chatPanelBody');if(!host)return;
  const html=mbHintHtml(await mbState());let box=$('#cxMb');
  if(!html){box?.remove();return;}
  if(!box){box=document.createElement('div');box.id='cxMb';host.prepend(box);}
  box.innerHTML=html;
}
async function mbPeople(){
  try{const r=await fetch('/api/mail-box/people');if(!r.ok)return '';const ps=(await r.json()).people||[];
    const on=ps.filter(p=>p.connected&&!p.paused&&!p.error).length;
    return `<details style="margin:10px 0;font-size:12.5px"><summary style="cursor:pointer"><b>직원 메일 연결 현황</b> · ${on}/${ps.length}명 연결됨 (관리자만 보여요)</summary><table class="fldt" style="width:100%;margin-top:6px;font-size:12px"><tr><th>이름</th><th>상태</th></tr>${ps.map(p=>`<tr><td>${esc(p.name)}${p.admin?' <span class="muted">(관리자)</span>':''}</td><td>${!p.connected?'<span style="color:#b3261e">안 함</span>':p.paused||p.error?'<span style="color:#b3261e">멈춤</span>':`연결됨 <span class="muted">${esc(p.address)}</span>`}</td></tr>`).join('')}</table><p class="muted" style="margin:6px 0 0">비밀번호는 본인만 넣을 수 있어요. 안 한 직원에게는 대화창·종 알림 맨 위에 안내가 떠요.</p></details>`;}
  catch(e){return '';}
}
async function mailBoxOpen(){
  bellClose();let d=$('#mbDlg');if(!d){d=document.createElement('dialog');d.id='mbDlg';d.className='pjdlg';document.body.appendChild(d);}
  let st={connected:false};try{const r=await fetch('/api/mail-box');if(r.ok)st=await r.json();}catch(e){}
  const when=st.last?bellWhen(st.last):'';
  const state=!st.connected?'<span class="muted">아직 연결하지 않았어요.</span>':st.paused?`<span style="color:#b3261e">멈춤 — ${esc(st.message)}</span>`:st.status==='error'?`<span style="color:#b3261e">${esc(st.message)}</span>`:`<span class="pill conf" style="font-size:11px">연결됨</span> ${esc(st.message||'')}${when?` <span class="muted">(${when} 확인 · 지금까지 ${st.fetched}통)</span>`:''}`;
  const team=await mbPeople();
  d.innerHTML=`<h3 style="margin:0 0 6px;font-size:16px">내 메일 연결</h3>
    <p class="muted" style="margin:0 0 10px;font-size:12.5px;line-height:1.6">내 하이웍스 메일을 회사 서버가 10분마다 가져와 대표 에이전트가 정리해요(보낸 사람·프로젝트·요약·할 일). 참조로 여러 명이 받은 같은 메일은 한 건으로 묶여요. 서버의 메일은 지우지 않아요.</p>
    <div style="margin-bottom:10px;font-size:13px">${state}</div>
    <label style="font-size:13px">메일 주소<input id="mbAddr" type="email" autocomplete="username" value="${esc(st.address||'')}" placeholder="name@gailab.co.kr"></label>
    <label style="font-size:13px">메일 비밀번호<input id="mbPw" type="password" autocomplete="current-password" placeholder="${st.connected?'저장돼 있어요 — 바꿀 때만 입력':''}"></label>
    <label style="font-size:13px">처음 가져올 기간 <select id="mbDays">${[1,3,7,14,30].map(n=>`<option value="${n}" ${n===(st.days||7)?'selected':''}>최근 ${n}일</option>`).join('')}</select></label>
    <p class="muted" style="font-size:12px;line-height:1.6;margin:10px 0">하이웍스 환경설정에서 POP3 사용이 켜져 있어야 해요. 비밀번호는 회사 서버에 암호화해 두고 화면·대화에 다시 보여 주지 않아요. 내 메일함의 메일은 내가 참여하는 프로젝트에만 저절로 들어가고, 나머지는 나에게만 「미분류 메일」로 보여요. 회사 공용 메일함 메일은 관리자만 봐요.</p>${team}
    <div style="display:flex;gap:6px;justify-content:flex-end;flex-wrap:wrap">${st.connected?'<button class="btn" onclick="mailBoxOff()">연결 끊기</button>':''}<button class="btn" onclick="$(\'#mbDlg\').close()">닫기</button><button class="btn pri" id="mbSave" onclick="mailBoxSave()">저장하고 연결 시험</button></div>`;
  d.showModal();$('#mbAddr').focus();
}
async function mailBoxSave(){
  const b=$('#mbSave');b.disabled=true;b.textContent='연결해 보는 중…';
  try{const r=await fetch('/api/mail-box',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({address:$('#mbAddr').value.trim(),password:$('#mbPw').value,days:+$('#mbDays').value})});
    const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||j.detail||'연결하지 못했어요');toast(j.message);$('#mbDlg').close();await mbState(true);mbHint();}
  catch(e){toast(e.message,true);b.disabled=false;b.textContent='저장하고 연결 시험';}
}
async function mailBoxOff(){
  if(!await uiConfirm('내 메일 연결을 끊고 저장된 비밀번호를 지울까요? 이미 정리한 메일 기록은 남아요.'))return;
  try{const r=await fetch('/api/mail-box',{method:'DELETE'});const j=await r.json();if(!r.ok)throw new Error(j.error||j.detail||'끊지 못했어요');toast(j.message);$('#mbDlg').close();await mbState(true);mbHint();}catch(e){toast(e.message,true);}
}
async function bellGo(i,from='bellPop'){
  const x=$('#'+from)?._rows?.[i];bellClose();if(!x)return;
  if(from==='cxNotices'&&x.detail?.source){window.open('/automation/?'+new URLSearchParams({p:x.project}),'_blank');return;}   // 대화 창에서는 일봄 화면을 새 창으로
  const inProj=async p=>{if(p&&(typeof S==='undefined'||S?.project!==p||$('#landing')?.classList.contains('show'))&&typeof enterProject==='function')await enterProject(p);};
  if(x.kind==='mail'){if(x.project==='미분류')return;await inProj(x.project);go('records');if(x.detail?.source&&typeof pickRec==='function')setTimeout(()=>pickRec(x.detail.source),400);}
  else if(x.kind==='review'||x.kind==='pending'){await inProj(x.project);go('review');}
  else if(x.kind==='task'){go('agents');if(x.task_id&&typeof agResult==='function')setTimeout(()=>agResult(x.task_id),300);}
  else if(x.kind==='assign'){if(typeof S!=='undefined'&&S?.project){WBSF='mine';go('tasks');}else toast('프로젝트를 열면 「일정과 업무 → 내가 담당」에서 볼 수 있어요.');}
  else if(x.kind==='weekly')go('weekly','nav-projects');
  else if(x.kind==='signup')go('weekly','nav-users');
  else if(x.kind==='update')go('weekly','nav-account');
}
document.addEventListener('click',e=>{if(!e.target.closest?.('#bellPop,#bell'))bellClose();});
document.addEventListener('keydown',e=>{if(e.key==='Escape')bellClose();});
setInterval(()=>{if(!document.hidden){bellLoad();cxNotices();}},60000);setTimeout(()=>{bellLoad();cxNotices();},3000);

// ---- 왼쪽 위 프로젝트 고르기: 긴 이름이 잘리지 않게 두 줄 단추 + 찾을 수 있는 선택 창 ----
function pjSync(){const sel=$('#proj'),b=$('#projPick');if(!sel||!b)return;const o=sel.options[sel.selectedIndex];const t=o?o.textContent.trim():'프로젝트 고르기';if(b.textContent!==t){b.textContent=t;b.title=t+' — 눌러서 다른 프로젝트로';}}
function pjOpen(){
  const sel=$('#proj');if(!sel)return;let d=$('#pjDlg');if(!d){d=document.createElement('dialog');d.id='pjDlg';d.className='pjdlg';document.body.appendChild(d);}
  const opts=[...sel.options].filter(o=>o.value);
  d.innerHTML=`<h3 style="margin:0 0 10px;font-size:16px">프로젝트 고르기</h3><input id="pjQ" placeholder="이름으로 찾기" autocomplete="off"><div class="lst" id="pjL"></div><div style="text-align:right;margin-top:8px"><button class="btn" onclick="$('#pjDlg').close()">닫기</button></div>`;
  const draw=q=>{$('#pjL').innerHTML=opts.filter(o=>!q||o.textContent.toLowerCase().includes(q.toLowerCase())).map(o=>`<button class="${o.value===sel.value?'on':''}" data-v="${esc(o.value)}">${esc(o.textContent)}</button>`).join('')||'<div class="muted" style="padding:10px">맞는 프로젝트가 없어요.</div>';};
  draw('');$('#pjQ').oninput=e=>draw(e.target.value);
  $('#pjQ').onkeydown=e=>{if(e.key==='Enter'){$('#pjL button')?.click();}};
  $('#pjL').onclick=e=>{const v=e.target.closest('button')?.dataset.v;if(v==null)return;d.close();if(v!==sel.value){sel.value=v;sel.dispatchEvent(new Event('change'));}pjSync();};
  d.showModal();$('#pjQ').focus();
}
(()=>{const sel=$('#proj');if(!sel||$('#projPick'))return;sel.classList.add('hidden-sel');const b=document.createElement('button');b.id='projPick';b.type='button';b.className='projpick';b.onclick=pjOpen;sel.after(b);
  sel.addEventListener('change',pjSync);new MutationObserver(pjSync).observe(sel,{childList:true,subtree:true});setInterval(pjSync,1500);pjSync();})();

// ---- 키보드: onclick이 달린 카드·목록(div 등)도 Tab으로 가고 Enter·Space로 누른다 ----
let KBQ=0;function kbFix(){KBQ=0;document.querySelectorAll('[onclick]:not(button):not(a):not(input):not(select):not(textarea):not(label):not(option):not([tabindex])').forEach(el=>{el.tabIndex=0;if(!el.getAttribute('role'))el.setAttribute('role','button');});}
new MutationObserver(()=>{if(!KBQ)KBQ=requestAnimationFrame(kbFix);}).observe(document.body,{childList:true,subtree:true});kbFix();
document.addEventListener('keydown',e=>{const t=e.target;if((e.key==='Enter'||e.key===' ')&&t?.getAttribute?.('role')==='button'&&t.hasAttribute('onclick')&&!/^(BUTTON|A|INPUT|SELECT|TEXTAREA)$/.test(t.tagName)){e.preventDefault();t.click();}});

// ---- 주간보고 화면(아래 고정 줄이 있음)에서는 대화 단추를 위로 ----
{const tabGo=go;go=function(...a){const r=tabGo.apply(this,a);document.body.classList.toggle('tab-weekly',a[0]==='weekly');return r;};}

// ---- 처음 화면: 오늘 할 일 카드·프로젝트 진행률·다음 마감·검토 대기(server/today.py, docs/ux-improvement.md 2순위 A) ----
let TODAY=null,TODAY_AT=0;
(()=>{const st=document.createElement('style');st.textContent=`
  .tdcard{background:var(--card);border:1px solid var(--ln);border-radius:14px;padding:16px 18px;margin:0 0 24px}
  .tdcard h3{margin:0 0 10px;font-size:15px;display:flex;justify-content:space-between;align-items:baseline}.tdcard h3 small{font-weight:400;color:var(--mu);font-size:12px}
  .tdgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px 22px}.tdgrp b{display:block;font-size:12.5px;color:var(--mu);margin:0 0 4px}
  .td-it{display:block;width:100%;text-align:left;border:0;background:none;padding:6px 8px;border-radius:8px;cursor:pointer;font:inherit;color:inherit;line-height:1.45}
  .td-it:hover,.td-it:focus{background:var(--row)}.td-it small{color:var(--mu)}.td-none{color:var(--mu);padding:4px 0}
  .badge.red{background:#fcebec;color:#ae525c}.pbar{display:inline-block;width:64px;height:6px;border-radius:4px;background:#ecebf2;vertical-align:middle;overflow:hidden}.pbar i{display:block;height:100%;background:var(--ac)}
  #landing .cpanel.mini{height:auto!important}#landing .cpanel.mini .cx-side,#landing .cpanel.mini #chatLog{display:none}
  #landing .cpanel.mini .cx{grid-template-columns:1fr}.cx-minirow{display:flex;flex-wrap:wrap;gap:6px;padding:4px 18px 0;max-width:820px;margin:0 auto;width:100%}
  .cx-minirow button{border:1px solid var(--ln);background:var(--card);border-radius:999px;padding:5px 12px;font:inherit;font-size:12.5px;cursor:pointer;color:var(--tx)}.cx-minirow button:hover{background:var(--row)}
  .cx-minirow .rc{border-style:dashed}`;document.head.appendChild(st);})();
async function todayLoad(force){if(!force&&TODAY&&Date.now()-TODAY_AT<30000)return TODAY;try{const r=await fetch('/api/today');if(r.ok){TODAY=await r.json();TODAY_AT=Date.now();}}catch(e){}return TODAY;}
function tdDay(x){const d=new Date(x+'T00:00:00');return `${d.getMonth()+1}/${d.getDate()}(${'일월화수목금토'[d.getDay()]})`;}
function pjProg(n){const p=TODAY?.projects?.[n];if(!p||p.progress==null)return '<span class="muted">—</span>';return `<span class="pbar" title="작업 진행률 ${p.progress}%"><i style="width:${p.progress}%"></i></span> <span class="small">${p.progress}%</span>`;}
function pjDue(n){const p=TODAY?.projects?.[n];if(!p)return '<span class="muted">—</span>';
  return `${p.overdue?`<span class="badge red" title="기한이 지난 작업">지남 ${p.overdue}</span> `:''}${p.next_due?esc(tdDay(p.next_due)):'<span class="muted">—</span>'}${p.pending?` <span class="badge orange" title="검토 대기 변경 후보">검토 ${p.pending}</span>`:''}`;}
function todayHtml(t){
  if(!t)return '<div class="tdcard"><h3>오늘 할 일</h3><div class="td-none">불러오는 중이에요.</div></div>';
  const it=(kind,p,a,b,c='')=>`<button class="td-it" data-k="${kind}" data-p="${esc(p||'')}" data-x="${esc(c)}" onclick="todayGo(this)">${a}<small> · ${esc(b)}</small></button>`;
  const late=t.mine.filter(x=>x.state==='overdue'),soon=t.mine.filter(x=>x.state==='soon');
  const g=[];
  if(late.length)g.push(`<div class="tdgrp"><b>기한 지남</b>${late.map(x=>it('task',x.project,`<span class="badge red">${esc(tdDay(x.due))}</span> ${esc(x.id)} ${esc(x.name)}`,x.project)).join('')}</div>`);
  if(soon.length)g.push(`<div class="tdgrp"><b>이번 주 마감</b>${soon.map(x=>it('task',x.project,`${esc(tdDay(x.due))} ${esc(x.id)} ${esc(x.name)}`,x.project)).join('')}</div>`);
  if(t.weekly.length)g.push(`<div class="tdgrp"><b>이번 주 주간보고</b>${t.weekly.map(x=>it('weekly',x.ilbom||x.project,`${esc(x.project)}`,x.state,x.project_id)).join('')}</div>`);
  if(t.admin){const a=[];
    Object.entries(t.projects||{}).filter(([,p])=>p.pending).forEach(([n,p])=>a.push(it('review',n,`검토 대기 ${p.pending}건`,n)));
    if(t.admin.signups)a.push(it('signup','',`가입 승인 대기 ${t.admin.signups}명`,'직원 관리'));
    t.admin.missing.forEach(m=>a.push(it('missing',m.project,`주간보고 미제출 ${m.missing}명`,`${m.project} (${m.members}명 중)`)));
    if(a.length)g.push(`<div class="tdgrp"><b>관리자 확인</b>${a.join('')}</div>`);}
  // 숫자 칸 4개(그룹웨어 홈의 「오늘의 일정·안 읽은 메일·대기 문서함」처럼): 누르면 그 목록으로 간다
  const pend=Object.entries(t.projects||{}).filter(([,p])=>p.pending),pendN=pend.reduce((n,[,p])=>n+p.pending,0);
  const tile=(k,label,n,warn)=>`<button class="td-tile${n&&warn?' warn':''}" data-t="${k}" onclick="todayTile(this)" ${n?'':'disabled'}><span>${label}</span><b>${n}<small>건</small></b></button>`;
  const tiles=`<div class="td-tiles">${tile('late','기한 지난 내 작업',late.length,1)}${tile('soon','이번 주 마감',soon.length)}${tile('review','확정 대기',pendN,1)}${tile('weekly','안 쓴 주간보고',t.weekly.length)}</div>`;
  return `<div class="tdcard" id="todayCard"><h3>오늘 할 일<small>${esc(MYNAME||'')} · 내 담당 작업과 이번 주 보고</small></h3>${tiles}${g.length?`<div class="tdgrid">${g.join('')}</div>`:'<div class="td-none">오늘 처리할 일이 없어요.</div>'}</div>`;
}
async function todayTile(b){
  const k=b.dataset.t,t=TODAY||{};
  const one=k==='review'?Object.entries(t.projects||{}).filter(([,p])=>p.pending):k==='weekly'?[]:[...new Set((t.mine||[]).filter(x=>x.state===(k==='late'?'overdue':'soon')).map(x=>x.project))];
  if(k==='weekly')return openWeekly('nav-projects');
  if(one.length===1){const p=k==='review'?one[0][0]:one[0];if(typeof enterProject==='function'&&await enterProject(p)===false)return;
    if(k==='review'){REVTAB='wait';go('review');}else{if(typeof wbsFilter==='function')WBSF=k==='late'?'late':'week';go('tasks');}return;}
  // 여러 프로젝트에 걸치면 아래 목록에서 고른다
  const label={late:'기한 지남',soon:'이번 주 마감',review:'관리자 확인'}[k];const grp=[...document.querySelectorAll('#todayCard .tdgrp')].find(x=>x.querySelector('b')?.textContent===label);
  if(grp){grp.scrollIntoView({behavior:'smooth',block:'center'});grp.classList.add('flash');setTimeout(()=>grp.classList.remove('flash'),1500);}
}
async function todayGo(b){
  const k=b.dataset.k,p=b.dataset.p;
  if(k==='task'||k==='review'){if(typeof enterProject==='function'&&await enterProject(p)===false)return;go(k==='task'?'tasks':'review');}
  else if(k==='weekly'&&b.dataset.x)wkOpenReport(+b.dataset.x,p);   // 그 프로젝트의 이번 주 내 보고로 바로
  else if(k==='weekly'||k==='missing')openWeekly('nav-projects');
  else if(k==='signup')openWeekly('nav-users');
}
function todayMount(){
  const panel=$('#chatPanel'),body=$('#landing .lbody');if(!body||!$('#landing')?.classList.contains('show'))return;
  let box=$('#todayBox');if(!box){box=document.createElement('div');box.id='todayBox';}
  if(panel&&panel.parentElement===body)panel.after(box);else body.prepend(box);
  box.innerHTML=todayHtml(TODAY);
  todayLoad().then(t=>{if(!t)return;const b=$('#todayBox');if(b)b.innerHTML=todayHtml(t);if(typeof drawList==='function')drawList();});
}
// 처음 화면의 대화창: 쓰기 전에는 한 줄 입력칸과 최근 대화·추천 질문만(누르면 펼침).
let CXEXP=false;
function cxMini(){
  const panel=$('#chatPanel');if(!panel)return;const on=!!panel.closest('#landing')&&!CHAT.msgs.length&&!CHAT.busy&&!CXEXP;
  panel.classList.toggle('mini',on);let row=$('#cxMiniRow');
  if(!on){row?.remove();return;}
  if(!row){row=document.createElement('div');row.id='cxMiniRow';row.className='cx-minirow';const foot=$('#chatPanel .cx-foot');foot?.parentElement?.insertBefore(row,foot);}
  const recent=(CXLIST||[]).slice(0,3).map(s=>`<button class="rc" onclick="CXEXP=true;cxOpen('${esc(s.id)}')" title="이어서 대화">${esc(s.title.slice(0,24))}</button>`).join('');
  const chips=cxExamples().flatMap(([,xs])=>xs).filter(([,g])=>g).slice(0,4).map(([x])=>`<button onclick="CXEXP=true;chatExample(this)">${esc(x.trim())}</button>`).join('');
  row.innerHTML=recent+chips;
}
document.addEventListener('focusin',e=>{if(e.target?.id==='chatQ'&&e.target.closest('#landing')&&!CXEXP){CXEXP=true;cxMini();}});
{const miniRender=chatPanelRender;chatPanelRender=function(){miniRender();cxMini();};}
{const miniDraw=drawChat;drawChat=function(){miniDraw();cxMini();};}
{const miniList=cxLoadList;cxLoadList=async function(...a){const r=await miniList.apply(this,a);cxMini();return r;};}
{const tdLanding=drawLanding;drawLanding=function(){tdLanding();todayMount();cxMini();};}


// ==== 대화 입구 정리 (docs/ux-improvement.md 2순위 D) ====
(()=>{const st=document.createElement('style');st.textContent=`
  .cx-side .top{height:auto;position:static;border-bottom:0;background:none;z-index:auto;align-items:stretch}.cx-pop[hidden],.cx-pop [hidden]{display:none!important}
  .cx-bar{position:relative}.cx-gear{border:0;background:#f3f1f6;border-radius:999px;width:28px;height:28px;cursor:pointer;color:#5b566a;font-size:14px;flex:none}.cx-gear:hover{background:#ebe8f1}
  .cx-ai{font-size:11.5px;color:#77728a;cursor:pointer;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:200px}
  .cx-pop{position:absolute;left:0;bottom:calc(100% + 8px);z-index:40;background:#fff;border:1px solid #e3e0ea;border-radius:12px;box-shadow:0 10px 30px #1b163522;padding:10px 12px;display:grid;gap:8px;min-width:260px}
  .cx-pop label{display:grid;gap:4px;font-size:12px;color:#6b6679}.cx-pop select{max-width:none!important;width:100%}
  .cx-mode{display:inline-flex;background:#f3f1f6;border-radius:999px;padding:2px;flex:none}.cx-mode button{border:0;background:none;border-radius:999px;padding:4px 10px;font:inherit;font-size:12px;color:#6b6679;cursor:pointer}
  .cx-mode button.on{background:#fff;color:var(--ac);font-weight:700;box-shadow:0 1px 3px #0001}
  .cx-who{border:0;border-radius:999px;padding:5px 10px;font:inherit;font-size:12px;background:#fff4e5;color:#7a4b00;max-width:170px}
  .cx-box.task{border-color:#f0c987;box-shadow:0 0 0 3px #fff4e5}
  .td-tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:4px 0 12px}.td-tile{border:1px solid var(--ln,#e3e0ea);background:#fff;border-radius:10px;padding:10px 12px;text-align:left;cursor:pointer;font:inherit;display:grid;gap:4px}
  .td-tile span{font-size:12px;color:#6b6679}.td-tile b{font-size:20px}.td-tile b small{font-size:12px;font-weight:500;margin-left:2px;color:#8a8597}.td-tile:hover:not(:disabled){border-color:var(--ac)}.td-tile:disabled{cursor:default;opacity:.6}.td-tile.warn b{color:#b3261e}
  @media(max-width:640px){.td-tiles{grid-template-columns:repeat(2,1fr)}}.tdgrp.flash{outline:2px solid var(--ac);border-radius:8px}
  .cx-acct{display:grid;gap:4px;font-size:12px;color:#4b4859;border-top:1px solid #ece9f2;padding-top:8px}.cx-acct .muted{color:#8a8597}
  .cx-u{display:grid;grid-template-columns:46px 1fr auto;gap:6px;align-items:center}.cx-u i{display:block;height:6px;background:#eeecf2;border-radius:3px;overflow:hidden}.cx-u i b{display:block;height:100%;background:var(--ac)}.cx-u i b.mid{background:#d99a1e}.cx-u i b.hi{background:#c0392b}.cx-u small{grid-column:2/4;color:#8a8597}
  .cx-mailbox{border:1px solid #e3e0ea;background:#fff;border-radius:8px;padding:5px 10px;font:inherit;font-size:12px;cursor:pointer;color:#4b4859;text-align:left}.cx-mailbox:hover{background:#f6f5f9}
  .cx-imgs{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}.cx-imgs img{max-width:180px;max-height:140px;border-radius:8px;border:1px solid #e3e0ea;display:block;background:#fff}.cx-thumb{width:28px;height:28px;object-fit:cover;border-radius:5px;flex:none}
  .cx-keep{margin-top:6px;font-size:12px}.cx-keep button{border:1px solid #d9d2ea;background:#f6f3fc;color:#4b3a7a;border-radius:999px;padding:2px 9px;font:inherit;font-size:11.5px;cursor:pointer;margin-left:4px}.cx-relogin{color:#b3261e}.cx-relogin button{border:0;background:#fde8e8;color:#b3261e;border-radius:999px;padding:2px 9px;font:inherit;font-size:11.5px;cursor:pointer;margin-left:4px}
  .cx-band{font-size:12px;color:#7a4b00;background:#fff4e5;border-radius:10px;padding:6px 10px;margin:0 0 6px;line-height:1.5}.cx-band[hidden]{display:none}.cx-band button{border:0;background:#fff;border-radius:999px;padding:2px 9px;margin-left:4px;font:inherit;font-size:11.5px;color:#7a4b00;cursor:pointer}
  .cx-ctx{display:flex;gap:6px;flex-wrap:wrap}.cx-ctx:empty{display:none}.cx-ctx .chip{display:inline-flex;align-items:center;gap:4px;font-size:11.5px;color:#5b566a;background:#f3f1f6;border-radius:999px;padding:2px 4px 2px 10px;margin-bottom:4px}
  .cx-ctx .chip button{border:0;background:none;cursor:pointer;color:#8a8597;font-size:12px;padding:0 4px}
  .cx-stabs{display:flex;background:#eeecf2;border-radius:8px;padding:2px}.cx-stabs button{flex:1;border:0;background:none;border-radius:6px;padding:5px 0;font:inherit;font-size:12.5px;color:#6b6679;cursor:pointer}.cx-stabs button.on{background:#fff;color:var(--tx);font-weight:700}
  .cx-task{padding:8px 12px;border-radius:8px;margin:2px 6px;cursor:default}.cx-task.click{cursor:pointer}.cx-task.click:hover{background:#eeecf2}.cx-task .t{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.cx-task .s{font-size:11.5px;color:#8a8597}
  .cx-pc{border:1px solid #f0c987;background:#fffaf0;border-radius:12px;padding:12px 14px;margin:10px 16px;font-size:13px}.cx-pc b{display:block;margin-bottom:4px}.cx-pc ul{margin:6px 0 8px 18px;padding:0}.cx-pc .acts{display:flex;gap:6px;flex-wrap:wrap}
  .cx-diff{width:100%;border-collapse:collapse;margin:8px 0 2px;font-size:12.5px}.cx-diff th,.cx-diff td{border-bottom:1px solid #ebe9f0;padding:4px 6px;text-align:left}.cx-diff th{color:#8a8597;font-weight:500}
  #gsPop{position:absolute;top:calc(100% + 6px);right:0;width:min(520px,80vw);max-height:70vh;overflow:auto;z-index:60;background:#fff;border:1px solid #e3e0ea;border-radius:12px;box-shadow:0 14px 40px #1b163526;padding:6px}
  #gsPop .gh{font-size:11.5px;color:#8a8597;padding:8px 10px 2px}#gsPop .gi{display:block;width:100%;text-align:left;border:0;background:none;color:var(--tx);border-radius:8px;padding:7px 10px;cursor:pointer;font:inherit}
  #gsPop .gi.on,#gsPop .gi:hover{background:#f1eefa}#gsPop .gi b{font-size:13px;font-weight:600}#gsPop .gi small{display:block;font-size:11.5px;color:#8a8597}#gsPop .ask b{color:var(--ac)}#gsPop .none{padding:8px 10px;font-size:12.5px;color:#8a8597}
  header .search{position:relative}
  tr.flash td{animation:gsflash 2s ease-out}@keyframes gsflash{0%{background:#fff3c4}100%{background:transparent}}`;document.head.appendChild(st);})();

// ---- 모델·노력은 ⚙ 안에, 고른 값만 작은 글씨로 ----
function cxGear(e){e?.stopPropagation();const p=$('#cxPop');if(!p)return;p.hidden=!p.hidden;$('#cxGear')?.setAttribute('aria-expanded',String(!p.hidden));if(!p.hidden)setTimeout(()=>$('#cxModel')?.focus(),0);}
document.addEventListener('click',e=>{const p=$('#cxPop');if(p&&!p.hidden&&!p.contains(e.target)&&e.target.id!=='cxGear'&&e.target.id!=='cxAi'){p.hidden=true;$('#cxGear')?.setAttribute('aria-expanded','false');}});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){const p=$('#cxPop');if(p&&!p.hidden){p.hidden=true;$('#cxGear')?.focus();}}});
{const base=cxDrawPicker;cxDrawPicker=function(){base();const a=$('#cxAi');if(a&&CXOPT)a.textContent=cxAiName(cxSel());const ef=$('#cxEffort'),l=$('#cxEffortL');if(l&&ef)l.hidden=ef.hidden;};}

// ---- 대화 하나로 (2.38): 「바로 답 / 맡겨 두기」 모드를 없앴다 ----
// 직원은 대표 에이전트와 대화만 한다. 오래 걸리는 일은 대표가 스스로 팀원에게 넘기고(team_delegate) 끝나면 대화 안에 보고한다(cxDigest).
// 아래 맡겨 두기 코드는 예전 호출(cxMode('task'))이 와도 대화로 돌아가게 남겨 둔 것.
let CXMODE='chat',CXWHO='',CXTASKPROJ='';try{localStorage.removeItem('gailab-chat-mode');}catch(e){}
function cxMode(m){CXMODE='chat';CXWHO='';CXTASKPROJ='';cxDrawMode();$('#chatQ')?.focus();}
// 맡길 프로젝트: 다시 맡기기로 정한 것 → 이 대화의 프로젝트 → 왼쪽 위에서 고른 프로젝트
const cxTaskProject=()=>CXTASKPROJ||(CHAT.proj===undefined?chatContext():CHAT.proj)||$('#proj')?.value||'';
const cxWhoName=()=>{if(!AG)return '대표 에이전트';const id=Number(CXWHO||AG.lead.id);if(id===AG.lead.id)return '대표 에이전트';const a=AG.teams.flatMap(t=>t.agents).find(x=>x.id===id);return a?a.name:'대표 에이전트';};
{const base=closeChat;closeChat=function(){if(CXMODE==='task'){CXMODE='chat';CXWHO='';CXTASKPROJ='';cxDrawMode();}return base.apply(this,arguments);};}
async function cxAgents(){if(typeof ag!=='function')return;if(!AG){try{AG=await ag('',undefined,undefined,true);LEADNAME=AG.lead?.name||LEADNAME;}catch(e){}}cxDrawMode();cxDrawTaskN();}
function cxDrawMode(){
  document.querySelectorAll('.cx-mode button').forEach(b=>{const on=b.dataset.m===CXMODE;b.classList.toggle('on',on);b.setAttribute('aria-pressed',String(on));});
  $('#cxBox')?.classList.toggle('task',CXMODE==='task');
  let band=$('#cxTaskBand');if(!band&&$('#cxBox')){band=document.createElement('div');band.id='cxTaskBand';band.className='cx-band';band.setAttribute('role','status');$('#cxBox').before(band);}
  if(band){band.hidden=CXMODE!=='task';if(CXMODE==='task'){const p=cxTaskProject();
    band.innerHTML=`<b>맡겨 두기</b> · 보내면 <b>${esc(cxWhoName())}</b>에게 맡겨요 · ${p?`프로젝트 「${esc(p)}」`:'<span style="color:#b3261e">아래 프로젝트 칸에서 프로젝트를 고르세요</span>'} · 끝나면 알림으로 알려 드려요 <button type="button" onclick="cxMode('chat')">바로 답으로</button>`;}}
  // 맡길 프로젝트 고르기(「일봄 대화」 창처럼 왼쪽 위 프로젝트 칸이 없는 곳에서도 고를 수 있게)
  const tp=$('#cxTaskProj');if(tp){tp.hidden=CXMODE!=='task';if(CXMODE==='task'){
    const names=((typeof LAND!=='undefined'&&LAND.list?.length?LAND.list.filter(x=>x.status!=='deleted').map(x=>x.name):null)||[...($('#proj')?.options||[])].map(o=>o.value).filter(Boolean));
    const cur=cxTaskProject();tp.innerHTML=`<option value="">프로젝트 고르기</option>`+[...new Set(names)].map(n=>`<option ${n===cur?'selected':''}>${esc(n)}</option>`).join('');
    tp.value=names.includes(cur)?cur:'';tp.classList.toggle('need',!tp.value);tp.onchange=()=>{CXTASKPROJ=tp.value;cxDrawMode();};}}
  const w=$('#cxWho');if(!w)return;w.hidden=CXMODE!=='task'||!AG;
  if(AG){const cur=CXWHO||String(AG.lead.id);w.innerHTML=`<option value="${AG.lead.id}">대표 에이전트에게 (알아서 나눔)</option>`+AG.teams.filter(t=>t.agents.length).map(t=>`<optgroup label="${esc(t.name)}">${t.agents.map(a=>`<option value="${a.id}">${esc(a.name)}에게</option>`).join('')}</optgroup>`).join('');w.value=cur;w.onchange=()=>{CXWHO=w.value;cxDrawMode();};}
  const q=$('#chatQ');if(q&&chatReady()&&!q.disabled)q.placeholder='무엇이든 말씀하세요. 오래 걸리는 일은 대표가 팀에 넘기고 끝나면 여기서 보고해요  (Enter 보내기)';
}
async function cxDelegate(text){
  const q=(text??$('#chatQ')?.value??'').trim();if(!q)return;
  const project=cxTaskProject();
  if(!project){$('#cxTaskProj')?.focus();return toast('맡길 프로젝트를 고르세요 (입력칸 아래 「프로젝트 고르기」).',true);}
  if(!AG)await cxAgents();if(!AG)return;
  const id=Number(CXWHO||AG.lead.id);
  try{const t=await ag('/tasks','POST',{agent_id:id,project,request:q});
    if(text===undefined){const box=$('#chatQ');box.value='';cxGrow(box);}
    const who=cxWhoName();cxMode('chat');
    // 맡긴 사실을 대화 안에 남긴다(화면에만 — 서버 대화 기록에는 저장하지 않음). 목록이 대화를 덮지 않게 탭은 그대로 둔다.
    CHAT.msgs.push({role:'u',text:q,local:true},{role:'a',local:true,tools:[],text:`#${t.id} **${who}**에게 맡겼어요 · 프로젝트 「${project}」

지금은 대기 중이에요. 내 PC가 차례로 처리하고, 끝나면 알림으로 알려 드려요. 결과는 [에이전트 오피스](ilbom:agents)의 「맡긴 일」에서 봐요.`});
    if(typeof drawChat==='function')drawChat();
    if(typeof agLoad==='function')await agLoad();}catch(e){}
}
// 입력칸에서 보낼 때만 맡긴다. 화면 곳곳의 「묻기」·예시 단추(글을 넘겨 부름)는 늘 바로 답.
{const base=sendChat;sendChat=async function(text){if(CXMODE==='task'&&text===undefined)return cxDelegate();return base(text);};}
const cxAsk=text=>sendChat(text);

// ---- 대화 목록 옆 「맡긴 일」 ----
let CXTAB='chat';
function cxTab(t){CXTAB=t==='tasks'?'tasks':'chat';if(!CXSIDE&&typeof cxSide==='function')cxSide(true);chatPanelRender();if(CXTAB==='tasks')(typeof agLoad==='function'?agLoad():cxAgents()).then(()=>{cxDrawList();cxDrawTaskN();});}   // 열 때마다 새로 읽는다
function cxDrawTaskN(){const n=$('#cxTaskN');if(!n||!AG)return;const k=AG.tasks.filter(x=>x.status==='waiting'||x.status==='running').length;n.textContent=k?k:'';}
{const base=cxDrawList;cxDrawList=function(){
  if(CXTAB!=='tasks')return base();
  const box=$('#cxList');if(!box)return;cxDrawTaskN();
  if(!AG){box.innerHTML='<div class="cx-none">불러오는 중이에요…</div>';return;}
  const tk=AG.tasks.slice(0,40);
  box.innerHTML=tk.length?tk.map(x=>`<div class="cx-task ${x.result?'click':''}" ${x.result?`onclick="agResult(${x.id})" title="결과 보기"`:''}><div class="t">#${x.id} ${esc(x.title)}</div><div class="s"><span class="ag-st ${x.status}">${esc(x.status_label)}</span> ${esc(x.agent)}${x.project?' · '+esc(x.project):''}</div></div>`).join('')
    :'<div class="cx-none">팀이 하는 일이 없어요.<br>「○○ 정리해 줘」처럼 말하면 대표가 필요할 때 팀에 넘겨요.</div>';
};}

// ---- 지금 보는 화면을 대화창에 알려 주기 (입력칸 위 칩) ----
let CXCTXOFF='';
function cxScreen(){
  if(CX_SOLO||$('#landing')?.classList.contains('show'))return '';
  const proj=S?.title||S?.project||'';
  if(TAB==='weekly'){const n=(typeof WKNAME!=='undefined'&&WKNAME[WKVIEW])||'주간보고';return WKVIEW==='nav-thisweek'?`${proj?'「'+proj+'」 ':''}${n}`:`주간보고 · ${n}`;}
  const name=(typeof TABNAME!=='undefined'&&TABNAME[TAB])||(TAB==='agents'?'에이전트 오피스':TAB);
  const edit=TAB==='tasks'&&typeof WBSEDIT!=='undefined'&&WBSEDIT?` · ${WBSEDIT.id} 고치는 중`:'';
  return `${proj?'「'+proj+'」 ':''}${name}${edit}`;
}
function cxCtxDraw(){const el=$('#cxCtx');if(!el)return;const s=cxScreen();el.innerHTML=s&&s!==CXCTXOFF?`<span class="chip" title="대화창이 이 화면을 알고 답해요. 「이거」「여기」라고 말해도 돼요">보는 중: ${esc(s)}<button type="button" onclick="CXCTXOFF=${esc(JSON.stringify(s))};cxCtxDraw()" aria-label="화면 알려 주지 않기">✕</button></span>`:'';}
{const base=chatExtra;chatExtra=function(){const x=base();const s=cxScreen();if(s&&s!==CXCTXOFF)x.screen=s;return x;};}
{const g=go;go=function(...a){const r=g.apply(this,a);CXCTXOFF='';setTimeout(cxCtxDraw,0);return r;};}
{const r0=render;render=function(...a){const r=r0.apply(this,a);cxCtxDraw();return r;};}

// ---- 「내 PC 연결이 켜지면 답해요」에서 멈출 때: 대화창 안에서 원인과 해결 단추 ----
let CXPC=null,CXPC_AT=0;
const CX_ENG={claude:'Claude Code',codex:'Codex',gemini:'Gemini',local:'회사 AI'};
async function cxPcLoad(force){
  if(!force&&CXPC&&Date.now()-CXPC_AT<15000)return;
  try{const r=await fetch('/api/me/pc');if(r.ok){CXPC=await r.json();CXPC_AT=Date.now();}}catch(e){}
  const el=$('#cpSetup');if(el)el.innerHTML=chatSetupHtml();
}
function cxAgo(v){const t=typeof v==='number'?v*1000:Date.parse(v||'');if(!t)return '';const m=Math.round((Date.now()-t)/60000);return m<1?'방금':m<60?`${m}분 전`:m<1440?`${Math.round(m/60)}시간 전`:`${Math.round(m/1440)}일 전`;}
chatSetupHtml=function(){
  if(chatReady())return '';
  if(!CXPC){cxPcLoad();return '<div class="cx-pc">내 PC 연결을 확인하는 중이에요…</div>';}
  const p=CXPC,eng=Object.entries(p.engines||{}),ok=eng.filter(([,v])=>v);
  const install=`<button class="btn sm pri" onclick="go('weekly','nav-account')">연결 프로그램 받기</button>`,again=`<button class="btn sm" onclick="cxPcRecheck(this)">다시 확인</button>`;
  let head,why=[],acts=install+again;
  if(p.online&&ok.length){head='내 PC가 연결됐어요.';why.push('「다시 확인」을 누르면 바로 물어볼 수 있어요.');acts=again;}
  else if(p.online){head='PC는 연결됐지만 AI 로그인이 필요해요.';
    // Claude 가 기본 AI 다. Codex·Gemini 는 고른 사람만 쓰니 Claude 상태를 먼저, 나머지는 있을 때만.
    why=eng.filter(([k])=>k==='claude'||p.notes?.[k]&&!/없음|찾지 못/.test(p.notes[k])).map(([k])=>`${CX_ENG[k]||k}: ${p.notes?.[k]||'준비 안 됨'}`);
    if(!why.length)why=['이 PC에서 Claude Code를 찾지 못했어요.'];
    why.push('「PC에 로그인 창 열기」를 누르면 그 PC에 Claude 로그인 창이 떠요. 브라우저에서 승인하면 끝나요. 설치가 안 돼 있으면 연결 프로그램을 다시 받아 실행하세요.');
    acts=`<button class="btn sm pri" onclick="cxRelogin('claude')">PC에 로그인 창 열기</button>`+again+`<button class="btn sm" onclick="cxGetSetup(this)">연결 프로그램 다시 받기</button>`;}
  else if(p.report&&!p.report.ok&&p.report.stage!=='ai'){head='연결 프로그램 설치가 끝나지 않았어요.';why.push(`${p.report.stage?p.report.stage+' 단계: ':''}${p.report.text||'설치 중 문제가 생겼어요.'}`.slice(0,300));why.push('연결 프로그램을 다시 받아 실행해 주세요.');}
  else if(p.version||p.last_seen){head='연결 프로그램이 꺼져 있어요.';why.push(`마지막 연결: ${cxAgo(p.last_seen)||'기록 없음'}${p.version?` (연결 프로그램 ${p.version})`:''}`);why.push('PC에서 시작 메뉴 → 「일봄」을 실행하거나, 알림 영역에 일봄 아이콘이 있는지 확인하세요.');}
  else return cxFirstSetup();
  return `<div class="cx-pc" role="status"><b>${head}</b><ul>${why.map(x=>`<li>${esc(x)}</li>`).join('')}</ul><div class="acts">${acts}</div></div>`;
};
// 처음 쓰는 사람: 세 단계로 안내하고, 설치 파일은 이 화면에서 바로 받는다. 받은 뒤에는 5초마다 연결됐는지 본다.
let CXSETUP_AT=0;
function cxFirstSetup(){
  const got=Date.now()-CXSETUP_AT<15*60000;
  const step=(n,on,done,title,body)=>`<li class="${done?'done':on?'on':''}"><span class="n">${done?'✓':n}</span><div><b>${title}</b>${body?`<div>${body}</div>`:''}</div></li>`;
  return `<div class="cx-pc cx-first" role="status"><b>내 PC를 연결하면 「봄」이 바로 일해요</b>
  <ol class="cx-steps">${step(1,!got,got,'설치 파일 받기',`<button class="btn sm pri" onclick="cxGetSetup(this)">${got?'다시 받기':'설치 파일 받기'}</button> <span class="muted">Windows PC · 내 계정 전용 파일</span>`)}
  ${step(2,got,false,'받은 파일 실행','「Windows의 PC 보호」 창이 뜨면 「추가 정보」 → 「실행」을 눌러요. Claude Code가 없으면 저절로 설치해요.')}
  ${step(3,got,false,'Claude 로그인','설치 창이 띄운 브라우저에서 Claude 계정으로 승인해요. 연결되면 이 안내는 저절로 사라져요.')}</ol>
  ${got?'<div class="muted wait">PC 연결을 기다리는 중이에요…</div>':''}</div>`;
}
async function cxGetSetup(b){
  if(b){b.disabled=true;b.textContent='준비 중…';}
  try{
    const r=await fetch('/api/connections/windows',{method:'POST'});
    if(!r.ok){let j={};try{j=await r.json();}catch(e){}throw new Error(j.detail||'설치 파일을 준비하지 못했어요.');}
    const url=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=url;a.download='Gailab-Claude-Setup.exe';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);
    CXSETUP_AT=Date.now();toast('설치 파일을 받았어요. 다운로드 폴더의 Gailab-Claude-Setup.exe를 실행하세요.');
    const el=$('#cpSetup');if(el)el.innerHTML=chatSetupHtml();
  }catch(e){toast(e.message,true);if(b){b.disabled=false;b.textContent='설치 파일 받기';}}
}
async function cxPcRecheck(b){
  if(b){b.disabled=true;b.textContent='확인 중…';}
  await cxPcLoad(true);
  try{if($('#landing')?.classList.contains('show'))await landingList();else if(typeof load==='function'&&$('#proj')?.value)await load();}catch(e){}
  chatPanelTop();cxDrawMode();
  if(chatReady())toast('내 PC가 연결됐어요. 이제 물어볼 수 있어요.');
}
setInterval(()=>{if(!chatReady()&&$('#cpSetup')?.offsetParent)cxPcLoad(true);},20000);
// 설치 파일을 받은 뒤 15분은 5초마다 확인해 연결되자마자 알려 준다.
setInterval(async()=>{if(!CXSETUP_AT||Date.now()-CXSETUP_AT>15*60000||chatReady())return;const was=CXPC&&CXPC.online;await cxPcLoad(true);if(!was&&CXPC&&CXPC.online)cxPcRecheck();},5000);

// ---- 실행 카드: 지금 → 바뀐 뒤 표, 실행한 뒤 「되돌리기」 ----
{const base=actionCard;actionCard=function(mi,ai,a){
  let h=base(mi,ai,a);
  const tbl=a.changes?.length?`<table class="cx-diff"><tr><th>항목</th><th>지금</th><th>바뀐 뒤</th></tr>${a.changes.map(c=>`<tr><td>${esc(c.item)}</td><td>${esc(c.before)}</td><td><b>${esc(c.after)}</b></td></tr>`).join('')}</table>`:'';
  if(tbl)h=h.replace(`<div>${esc(a.preview)}</div>`,`<div>${esc(a.preview)}</div>${tbl}`);
  if(a.state==='done'&&a.undo?.length){
    const u=a.undone==='done'?'<div class="muted" style="margin-top:6px">되돌렸어요</div>':a.undone==='running'?'<div class="muted" style="margin-top:6px">되돌리는 중…</div>'
      :`<div class="acts"><button class="btn sm" onclick="undoAction(${mi},${ai})" title="바꾸기 전 값으로 다시 바꿔요">되돌리기</button></div>${a.undone?`<div class="cerr">✖ ${esc(a.undone)}</div>`:''}`;
    h=h.replace(/<\/div>$/,u+'</div>');
  }
  return h;
};}
async function undoAction(mi,ai){
  const a=CHAT.msgs[mi]?.actions?.[ai];if(!a||a.state!=='done'||!a.undo?.length||a.undone==='running'||a.undone==='done')return;
  if(!await uiConfirm(`'${a.label}'을(를) 되돌릴까요?\n${(a.changes||[]).map(c=>`${c.item}: ${c.after} → ${c.before}`).join('\n')}`))return;
  let who=by()||MYNAME;if(!who){who=await uiPrompt('되돌리는 사람 이름 (이력에 남아요)','')||'';if(!who)return;store.set('gailab_by',who);}
  a.undone='running';drawChat();
  try{for(const step of a.undo)await api('/automation/api/chat/execute',{p:chatProject()||$('#proj').value,action:step.action,params:step.params,by:who});
    a.undone='done';noteAction(`'${a.label}' 카드를 사용자가 되돌림 (바꾸기 전 값으로)`);toast('되돌렸어요.');}
  catch(e){a.undone=e.message||'되돌리지 못했어요';}
  drawChat();try{await load();}catch(e){}
}

// ---- 위쪽 찾기 칸 (Ctrl+K): 프로젝트·작업·기록·표준양식, 맨 아래 「대표에게 묻기」 ----
let GS={items:[],on:0,q:'',t:null,seq:0};
(()=>{const inp=$('#gsearch');if(!inp)return;inp.placeholder='찾기 · 대표 에이전트에게 묻기 (Ctrl+K)';inp.setAttribute('autocomplete','off');inp.setAttribute('aria-label','프로젝트·작업·기록·양식 찾기, 또는 대표 에이전트에게 묻기');
  const pop=document.createElement('div');pop.id='gsPop';pop.hidden=true;pop.setAttribute('role','listbox');inp.parentElement.appendChild(pop);
  inp.addEventListener('input',()=>{GS.q=inp.value.trim();clearTimeout(GS.t);if(!GS.q){pop.hidden=true;return;}gsDraw(true);GS.t=setTimeout(gsFetch,180);});
  inp.addEventListener('focus',()=>{if(inp.value.trim())gsDraw();});
  inp.addEventListener('blur',()=>setTimeout(()=>{if(!pop.contains(document.activeElement))pop.hidden=true;},150));
})();
document.addEventListener('keydown',e=>{
  if((e.ctrlKey||e.metaKey)&&(e.key==='k'||e.key==='K')){e.preventDefault();const g=$('#gsearch');if(g&&g.offsetParent){g.focus();g.select();}else{openChat();}return;}
  if(e.target?.id!=='gsearch')return;
  const all=GS.items.length+1;
  if(e.key==='ArrowDown'){e.preventDefault();e.stopPropagation();GS.on=(GS.on+1)%all;gsDraw();}
  else if(e.key==='ArrowUp'){e.preventDefault();e.stopPropagation();GS.on=(GS.on-1+all)%all;gsDraw();}
  else if(e.key==='Escape'){$('#gsPop').hidden=true;}
  else if(e.key==='Enter'&&!e.isComposing){e.preventDefault();e.stopPropagation();gsPick(GS.on);}
},true);
async function gsFetch(){
  const q=GS.q,seq=++GS.seq;if(!q)return;
  try{const r=await fetch('/api/search?q='+encodeURIComponent(q));if(!r.ok)return;const j=await r.json();if(seq!==GS.seq)return;GS.items=j.items||[];GS.on=GS.items.length?0:GS.items.length;gsDraw();}catch(e){}
}
function gsDraw(loading){
  const pop=$('#gsPop');if(!pop)return;const q=GS.q;if(!q){pop.hidden=true;return;}
  if(loading&&!GS.items.length)GS.on=0;
  const H={project:'프로젝트',task:'작업',record:'기록',form:'표준양식'};let last='';
  const list=GS.items.map((x,i)=>{const h=x.kind!==last?`<div class="gh">${H[x.kind]}</div>`:'';last=x.kind;
    return `${h}<button type="button" class="gi ${GS.on===i?'on':''}" role="option" aria-selected="${GS.on===i}" onmousedown="event.preventDefault()" onclick="gsPick(${i})"><b>${esc(x.title)}</b><small>${esc(x.sub||'')}</small></button>`;}).join('');
  const n=GS.items.length;
  pop.innerHTML=(list||`<div class="none">${loading?'찾는 중…':'찾은 게 없어요.'}</div>`)+`<div class="gh">대표 에이전트</div><button type="button" class="gi ask ${GS.on===n?'on':''}" role="option" aria-selected="${GS.on===n}" onmousedown="event.preventDefault()" onclick="gsPick(${n})"><b>대표 에이전트에게 묻기: “${esc(q)}”</b><small>대화창에서 바로 물어봐요 (Enter)</small></button>`;
  pop.hidden=false;pop.querySelector('.gi.on')?.scrollIntoView({block:'nearest'});
}
async function gsPick(i){
  const inp=$('#gsearch'),pop=$('#gsPop'),x=GS.items[i],q=GS.q;
  pop.hidden=true;inp.value='';GS={items:[],on:0,q:'',t:null,seq:GS.seq+1};inp.blur();
  if(!x){openChat();if(chatReady())cxAsk(q);else{const b=$('#chatQ');if(b){b.value=q;cxGrow(b);}}return;}
  if(x.kind==='form')return openWeekly('nav-forms');
  if(x.project&&x.project!==$('#proj').value&&typeof enterProject==='function'&&await enterProject(x.project)===false)return;
  $('#landing')?.classList.remove('show');
  if(x.kind==='project')return go('home');
  if(x.kind==='record')return go('records');
  if(x.kind==='task'){if(typeof WBSF!=='undefined'&&WBSF!=='all'){WBSF='all';}if(typeof WBSFOLD!=='undefined')WBSFOLD.clear();go('tasks');
    setTimeout(()=>{const tr=[...document.querySelectorAll('.wbs tr')].find(r=>r.firstElementChild?.textContent.trim()===x.id);if(tr){tr.scrollIntoView({block:'center',behavior:'smooth'});tr.classList.add('flash');}},400);}
}


// ==== 전체 품질 (docs/ux-improvement.md 3순위) ====
(()=>{const st=document.createElement('style');st.textContent=`
  body:not([data-tab=home]):not([data-tab=tasks]) .top label:has(#today){display:none}
  #todayBand{display:flex;align-items:center;gap:10px;background:#fff4e5;color:#7a4b00;padding:8px 32px;font-size:13px;border-bottom:1px solid #f0d9b5}
  #verBar{position:fixed;top:0;left:0;right:0;z-index:200;display:flex;justify-content:center;align-items:center;gap:12px;background:#1b1f27;color:#fff;padding:10px 16px;font-size:13.5px}
  #verBar .btn{background:#fff;color:#1b1f27;border:0}
  .wbs td .saved{display:inline-block;margin-left:6px;font-size:11.5px;color:#23724f;animation:svfade 2.4s forwards}@keyframes svfade{0%,70%{opacity:1}100%{opacity:0}}
  .toast .tundo{margin-left:10px;background:#fff;color:var(--ac);border:0;border-radius:6px;padding:3px 10px;font:inherit;font-size:12.5px;font-weight:700;cursor:pointer}
  @media(max-width:860px){
    #todayBand{padding:8px 16px}
    #chatPanel.on:not(.mini){position:fixed!important;inset:0!important;width:auto!important;height:auto!important;max-height:none!important;border-radius:0!important;z-index:90}
    .cx-side{position:absolute;z-index:5;height:100%;box-shadow:10px 0 30px #0002;width:min(300px,86vw)}.cx.noside .cx-side{display:none}
    .cx{position:relative}.cx:not(.noside)::after{content:'';position:absolute;inset:0;background:#1b18262e;z-index:4}
    .cx-shead{display:flex!important;align-items:center;justify-content:space-between;font-size:13px;color:#4b4658;padding:0 2px}
    .cx-shead button{border:0;background:none;width:32px;height:32px;border-radius:8px;font-size:15px;color:#6b6578;cursor:pointer}.cx-shead button:hover{background:#ebe8f1}
    .cx-box{border-radius:16px;padding:8px 10px 6px 12px}.cx-bar{flex-wrap:wrap}.cx-ai{max-width:120px}.cx-who{max-width:140px}#cxTaskProj{max-width:170px}#cxTaskProj.need{background:#fde8e8;color:#b3261e}
    .tdcard{padding:12px 14px}.tdcard .td-it{flex-wrap:wrap}
    #bellPop{position:fixed!important;left:8px!important;right:8px!important;top:60px!important;width:auto!important;max-height:70vh}
    .wbsbar{flex-direction:column;align-items:stretch}.wbsf{overflow-x:auto;flex-wrap:nowrap}.wbsf .pill{flex:none;white-space:nowrap}.wbsbar,.wbsf{min-width:0;max-width:100%}
    .card.wbs{overflow:visible!important;padding:0;background:none;box-shadow:none;border:0}
    .wbs table,.wbs tbody,.wbs tr,.wbs td{display:block;width:auto}.wbs tr:first-child{display:none}
    .wbs tr{background:var(--card);border:1px solid var(--ln);border-radius:12px;margin:0 0 10px;padding:10px 12px;position:relative}
    .wbs tr.phase{background:var(--row);padding:8px 12px}.wbs td{border:0!important;padding:3px 0!important;white-space:normal}
    .wbs td:nth-child(1){font-size:12px}.wbs td:nth-child(2){font-weight:600;padding-right:40px!important}
    .wbs tr:not(.phase) td:nth-child(3)::before{content:'담당 ';color:var(--mu);font-size:12px}.wbs tr:not(.phase) td:nth-child(4)::before{content:'기간 ';color:var(--mu);font-size:12px}
    .wbs tr:not(.phase) td:nth-child(5)::before{content:'진행률 ';color:var(--mu);font-size:12px}.wbs tr:not(.phase) td:nth-child(6)::before{content:'상태 ';color:var(--mu);font-size:12px}
    .wbs td.ctl{position:absolute;top:8px;right:8px}
    .revbulk{flex-wrap:wrap}.cand .grid-f{grid-template-columns:1fr}
  }`;document.head.appendChild(st);})();
// 기준일은 쓰는 화면(현황·일정과 업무)에서만 보이고, 오늘이 아니면 어느 화면에서든 띠로 알린다.
// 휴대폰에서는 대화창을 열 때 대화 목록을 접어 둔다(☰로 펼침)
{const base=openChat;openChat=function(...x){const r=base.apply(this,x);cxSideNarrow();return r;};}
{const base=cxOpen;cxOpen=async function(...x){const r=await base.apply(this,x);cxSideNarrow();return r;};}
{const base=newChat;newChat=function(...x){const r=base.apply(this,x);cxSideNarrow();return r;};}
function cxLocalDay(){const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;}
function todayBand(){
  const inp=$('#today');if(!inp)return;let b=$('#todayBand');const now=cxLocalDay();
  if(!inp.value||inp.value===now||$('#landing')?.classList.contains('show')||TAB==='weekly'){b?.remove();return;}
  if(!b){b=document.createElement('div');b.id='todayBand';b.setAttribute('role','status');$('#main')?.before(b);}
  b.innerHTML=`<span><b>${esc(md(inp.value))}</b> 기준으로 보는 중이에요 (오늘 ${esc(md(now))}).</span><button class="btn sm" onclick="todayReset()">오늘로</button>`;
}
function todayReset(){const inp=$('#today');inp.value=cxLocalDay();inp.dispatchEvent(new Event('change'));todayBand();}
{const g=go;go=function(...a){const r=g.apply(this,a);document.body.dataset.tab=TAB;todayBand();return r;};}
$('#today')?.addEventListener('change',todayBand);
setTimeout(()=>{if(typeof TAB!=='undefined')document.body.dataset.tab=TAB;},0);
// 화면과 서버 버전이 다를 때: 위쪽 띠와 새로고침 단추
function verBar(){if($('#verBar'))return;const b=document.createElement('div');b.id='verBar';b.setAttribute('role','alert');
  b.innerHTML='화면과 서버 버전이 달라요. 새로고침하면 맞춰져요. <button class="btn sm" onclick="location.reload()">새로고침</button>';document.body.appendChild(b);}
// 일정과 업무 칸을 저장하면 그 칸 옆에 「저장됨 ✓」, 알림에 「되돌리기」
function toastUndo(msg,undo){
  const t=$('#toast');if(!t)return;t.textContent=msg;const b=document.createElement('button');b.className='tundo';b.textContent='되돌리기';
  b.onclick=async()=>{t.className='toast';b.disabled=true;try{await undo();toast('되돌렸어요.');}catch(e){toast(e.message||'되돌리지 못했어요',true);}};
  t.appendChild(b);t.className='toast on';clearTimeout(t._h);t._h=setTimeout(()=>t.className='toast',7000);
}
function wbsSavedMark(id,f){
  const col={owner:3,dates:4,progress:5,status:6}[f];const tr=[...document.querySelectorAll('.wbs tr')].find(r=>r.firstElementChild?.textContent.trim()===id);
  const td=tr?.children[col-1];if(td&&!td.querySelector('.saved'))td.insertAdjacentHTML('beforeend','<span class="saved">저장됨 ✓</span>');
}
if(typeof wbsSave==='function'){const base=wbsSave;wbsSave=async function(id,f,v){
  const t=S.tasks.find(x=>x.id===id),old=t&&{owner:t.owner||'',progress:t.progress,status:t.status,start:t.start||'',due:t.due||''};
  const kids=!!(S.wbs?.rows||[]).find(r=>r.id===id)?.has_kids;
  const r=await base.apply(this,arguments);
  const n=S.tasks.find(x=>x.id===id);if(!old||!n)return r;
  const changed=f==='dates'?(old.start!==(n.start||'')||old.due!==(n.due||'')):f==='owner'?old.owner!==(n.owner||''):f==='progress'?old.progress!==n.progress:old.status!==n.status;
  if(!changed)return r;
  wbsSavedMark(id,f);
  const name={owner:'담당',dates:'기간',progress:'진행률',status:'상태'}[f];
  toastUndo(`${id} ${name} 저장됨`,async()=>{
    const who=by()||MYNAME;
    if(f==='owner')return setOwner(id,old.owner);
    if(f==='dates'){await api('/automation/api/task-dates',{id,start:old.start,due:old.due,by:who});return load();}
    await api('/automation/api/task-status',{id,status:old.status,by:who});
    if(!kids)await api('/automation/api/task-progress',{id,progress:old.progress,by:who});
    return load();
  });
  return r;
};}

// ==== 지금 앉아 있는 PC의 AI가 답하게 (server/pc_device.py, 2.25.0) ====
// 다른 직원 PC에서 로그인해도 그 PC(연결 프로그램이 다른 계정으로 설치돼 있어도)가 답한다. 일은 로그인한 사람 권한으로.
// 이 브라우저가 어느 PC인지는 그 PC의 「일봄 대화」 창, 그 창의 6자리 코드, 또는 회사 안 같은 주소로만 알아본다.
(()=>{const st=document.createElement('style');st.textContent=`
  .cx-here{border-top:1px solid #ebe9f0;padding-top:8px;display:grid;gap:6px;font-size:12px;color:#5b566a}.cx-here b{font-size:12.5px;color:var(--tx)}
  .cx-here .row{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.cx-here input{width:96px;letter-spacing:3px;font:inherit;font-size:14px;padding:4px 8px;border:1px solid #d3d0db;border-radius:8px}
  .cx-here .code{font-size:20px;font-weight:700;letter-spacing:4px;color:var(--ac)}.cx-heretag{font-size:11.5px;color:#23724f;white-space:nowrap}
  .cx-steps{list-style:none;margin:8px 0 4px;padding:0;display:flex;flex-direction:column;gap:8px}.cx-steps li{display:flex;gap:10px;align-items:flex-start;opacity:.65}.cx-steps li.on,.cx-steps li.done{opacity:1}
  .cx-steps .n{flex:none;width:22px;height:22px;border-radius:50%;background:#ece9f3;color:#574a8c;font-weight:700;display:grid;place-items:center;font-size:12px}.cx-steps li.on .n{background:#574a8c;color:#fff}.cx-steps li.done .n{background:#23724f;color:#fff}
  .cx-steps b{display:inline;margin:0}.cx-steps li>div>div{margin-top:3px}.cx-first .wait{margin-top:6px}.cx-first{background:#faf9fd;border-color:#d9d3ea}
  .cx-pc .pair{margin-top:8px;padding-top:8px;border-top:1px dashed #f0c987}.cx-pc .pair input{width:96px;letter-spacing:3px;font:inherit;padding:3px 8px;border:1px solid #d3d0db;border-radius:8px}`;document.head.appendChild(st);})();
let CXHERE=null,CXHERE_AT=0;
async function cxHereLoad(force){
  if(!force&&Date.now()-CXHERE_AT<20000)return CXHERE;
  try{const r=await fetch('/api/me/pc');if(r.ok){const j=await r.json();CXHERE=j.here||null;CXPC=j;CXPC_AT=CXHERE_AT=Date.now();}}catch(e){}
  cxHereDraw();return CXHERE;
}
function cxHereName(h){return h?(h.pc?`${h.pc} PC`:'이 PC')+(h.mine?'':` · ${h.owner} 님 연결`):'';}
function cxHereDraw(){
  const tag=$('#cxHereTag'),ai=$('#cxAi');
  if(ai&&!tag)ai.insertAdjacentHTML('afterend','<span class="cx-heretag" id="cxHereTag"></span>');
  const t=$('#cxHereTag');if(t){const on=CXHERE&&CXHERE.ready&&!CXHERE.mine;t.textContent=on?'· 이 PC가 답해요':'';t.title=on?cxHereName(CXHERE):'';}
  const pop=$('#cxPop');if(!pop)return;let box=$('#cxHereBox');if(!box){box=document.createElement('div');box.id='cxHereBox';box.className='cx-here';pop.appendChild(box);}
  const h=CXHERE;
  box.innerHTML=h
    ?`<b>이 PC</b><div>${esc(cxHereName(h))} · ${h.ready?'AI 준비됨 — 이 PC가 먼저 답해요':h.online?'AI 준비 안 됨 — 내 계정 PC가 답해요':'꺼져 있음 — 내 계정 PC가 답해요'}</div>
      <div class="row"><button type="button" class="btn sm" onclick="cxHereCode(this)">다른 브라우저용 코드</button>${h.how==='cookie'?'<button type="button" class="btn sm" onclick="cxHereForget()">이 PC 쓰지 않기</button>':''}</div><div id="cxHereCode"></div>`
    :`<b>이 PC의 AI로 답하게 하기</b><div>이 PC 바탕 화면의 「봄」 동그라미(일봄 대화 창) → ⚙ → 「다른 브라우저용 코드」의 6자리를 넣으세요.</div>
      <div class="row"><input id="cxHereIn" inputmode="numeric" maxlength="6" placeholder="000000" onkeydown="if(event.key==='Enter'){event.preventDefault();cxHerePair(this.value)}"><button type="button" class="btn sm" onclick="cxHerePair($('#cxHereIn').value)">연결</button></div>`;
}
async function cxHerePair(code){
  code=String(code||'').replace(/\D/g,'');if(code.length!==6)return toast('6자리 숫자를 넣으세요.',true);
  try{const r=await fetch('/api/pc/pair',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'Weeknote'},body:JSON.stringify({code})});const j=await r.json().catch(()=>({}));
    if(!r.ok)return toast(j.detail||'연결하지 못했어요.',true);
    CXHERE=j.here;toast(`${cxHereName(j.here)}의 AI가 답해요.`);await cxHereLoad(true);if(typeof cxPcRecheck==='function')await cxPcRecheck();if(typeof cxLoadOptions==='function')cxLoadOptions(true);}catch(e){toast('연결하지 못했어요.',true);}
}
async function cxHereCode(b){
  try{const r=await fetch('/api/pc/code');const j=await r.json().catch(()=>({}));if(!r.ok)return toast(j.detail||'코드를 받지 못했어요.',true);
    const el=$('#cxHereCode');if(el)el.innerHTML=`<span class="code">${esc(j.code)}</span> <span>3분 안에 이 PC의 다른 브라우저(크롬·엣지) 일봄 대화창 ⚙에 넣으세요.</span>`;}catch(e){}
}
async function cxHereForget(){
  if(typeof uiConfirm==='function'&&!await uiConfirm('이 브라우저에서 이 PC의 AI를 쓰지 않을까요? 그러면 내 계정에 연결된 PC가 답해요.'))return;
  await fetch('/api/pc/forget',{method:'POST',headers:{'X-Requested-With':'Weeknote'}});await cxHereLoad(true);if(typeof cxPcRecheck==='function')await cxPcRecheck();if(typeof cxLoadOptions==='function')cxLoadOptions(true);
}
// 「내 PC 연결이 켜지면 답해요」 안내에도 코드 넣는 칸
{const base=chatSetupHtml;chatSetupHtml=function(){const h=base();if(!h||CXHERE||!(CXPC&&(CXPC.online||CXPC.version||CXPC.last_seen)))return h;   // 처음 쓰는 사람에게는 코드 칸을 보이지 않는다
  return h.replace(/<\/div>$/,`<div class="pair">이 자리 PC의 AI로 답하게 하려면: 이 PC 바탕 화면 「봄」 동그라미(일봄 대화 창) → ⚙ → 「다른 브라우저용 코드」의 6자리 <input id="cxPairIn" inputmode="numeric" maxlength="6" placeholder="000000"> <button class="btn sm" onclick="cxHerePair($('#cxPairIn').value)">연결</button></div></div>`);};}
{const base=chatPanelRender;chatPanelRender=function(...a){const r=base.apply(this,a);cxHereDraw();cxHereLoad();return r;};}
{const base=chatPanelRender;chatPanelRender=function(...a){const r=base.apply(this,a);if(CXNOTES.length)cxNoticesDraw();return r;};}   // 패널을 다시 그려도 최근 알림은 맨 위에

// ---- 서버가 새 버전이면 ----
// 「일봄 대화」 창은 며칠씩 켜 두므로 예전 화면을 계속 쓰게 된다(2.24.2의 좁은 창 고침이 안 보였던 까닭).
// 쉬고 있으면(답하는 중·쓰던 글·첨부 없음) 저절로 새로 불러오고, 아니면 위쪽 띠로 알린다. 다른 화면은 띠만.
let CXVER_AT=0;
async function cxVerCheck(){
  if(Date.now()-CXVER_AT<55000)return;CXVER_AT=Date.now();
  const mine=typeof wkVer==='function'?wkVer():'';if(!mine)return;
  let v='';try{const r=await fetch('/api/version',{cache:'no-store'});if(r.ok)v=(await r.json()).version||'';}catch(e){return;}
  if(!v||v===mine)return;
  const idle=!CHAT.busy&&!($('#chatQ')?.value||'').trim()&&!(typeof CXFILES!=='undefined'&&CXFILES.length);
  if(CX_SOLO&&idle)return location.reload();
  verBar();
}
setInterval(cxVerCheck,60000);window.addEventListener('focus',cxVerCheck);
