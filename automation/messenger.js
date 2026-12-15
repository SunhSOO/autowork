// 직원 메신저(3.3.0, docs/integration/messenger.md 6장): 프로젝트·1:1·그룹 대화방, 실시간(웹소켓 → 안 되면 폴링).
// - 방 참여자만 본다(서버가 검사). 「업무 대화」 방에서는 회사 AI가 업무 지시를 찾아 에이전트 카드로 알려 준다.
// - 이 모듈은 원래 함수를 바꿔 쓰지 않는다. 화면 목록(V·TABNAME·FREE_TABS·NAV_TAB_FEATURE·NAV_BADGE·NAV_SVG)에 항목을 더할 뿐이다.
// - 메시지는 늘 글자로 넣는다(esc). 링크는 https:// 와 같은 사이트 / 만.
const MS={rooms:[],me:null,auto:false,ai:false,cur:0,room:null,loaded:false,ws:null,mode:'off',fails:0,lastId:0,typing:{},
  pollT:null,retryT:null,readT:null,typeAt:0,draft:{},find:'',busy:false,older:false,pop:null};
NAV_BADGE.messenger='cntMsg';
NAV_SVG.messenger='<path d="M4 5h16v10H9l-5 4z"/><path d="M8 9h8M8 12h5"/>';

// ---------------- 서버 ----------------
async function msApi(path,opt={}){
  let r,j;
  try{r=await fetch(path,{...opt,headers:{'Content-Type':'application/json','X-Requested-With':'Weeknote',...(opt.headers||{})}});j=await r.json().catch(()=>({}));}
  catch(e){throw new Error('서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.');}
  if(!r.ok)throw new Error(j.detail||j.error||'메신저 요청이 실패했어요.');
  return j;
}
const msPost=(path,body,method='POST')=>msApi(path,{method,body:JSON.stringify(body||{})});
function msCan(){return typeof AUTH==='object'&&!!AUTH?.user&&!(typeof CX_SOLO!=='undefined'&&CX_SOLO);}
async function msLoadRooms(){
  const j=await msApi('/api/messenger/rooms');
  MS.rooms=j.rooms||[];MS.me=j.me;MS.auto=!!j.auto_delegate;MS.ai=!!j.ai;MS.loaded=true;
  MS.lastId=Math.max(MS.lastId,...MS.rooms.map(r=>r.last_id||0),0);
  msBadge();return j;
}
async function msLoadRoom(id,before){
  const params=before?'?'+new URLSearchParams({before}):'';
  const j=await msApi(`/api/messenger/rooms/${encodeURIComponent(id)}${params}`);
  if(before&&MS.room?.id===id){MS.room.messages=[...j.messages,...MS.room.messages];MS.older=j.messages.length>=60;return MS.room;}
  MS.room=j;MS.older=j.messages.length>=60;return j;
}

// ---------------- 실시간 ----------------
function msConnect(){
  if(!msCan()||MS.ws)return;
  if(!('WebSocket' in window)){msPollMode();return;}
  let opened=false,ws;
  try{ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/api/messenger/ws');}catch(e){msPollMode();return;}
  MS.ws=ws;
  ws.onopen=()=>{opened=true;MS.fails=0;MS.mode='ws';clearTimeout(MS.pollT);MS.pollT=null;msConnDraw();msCatchUp().catch(()=>{});};
  ws.onmessage=ev=>{let m;try{m=JSON.parse(ev.data);}catch(e){return;}msEvent(m);};
  ws.onclose=ev=>{
    MS.ws=null;if(!msCan())return;
    if(ev.code===4401){MS.mode='off';msConnDraw();msRetry(60000);return;}   // 로그인이 풀림: 1분 뒤 다시(다시 로그인했을 수 있음)
    if(!opened)MS.fails++;
    if(MS.fails>=2){msPollMode();msRetry(30000);return;}   // 앞단에서 막힘 → 폴링, 30초마다 다시 시도
    msRetry(opened?2000:5000);
  };
}
function msRetry(ms){clearTimeout(MS.retryT);MS.retryT=setTimeout(()=>{MS.retryT=null;msConnect();},ms);}
function msPollMode(){
  MS.mode='poll';msConnDraw();
  if(!MS.pollT)msPollSoon(500);
}
// 폴링 한 번: 메신저를 보고 있으면 3초, 아니면 15초 뒤 다음 번. 메신저를 열면 msPollSoon으로 바로 당긴다.
async function msPollTick(){
  MS.pollT=null;if(!msCan()||MS.mode!=='poll')return;
  try{await msCatchUp();}catch(e){}
  if(MS.mode==='poll'&&!MS.pollT)MS.pollT=setTimeout(msPollTick,(typeof TAB!=='undefined'&&TAB==='messenger'&&!document.hidden)?3000:15000);
}
function msPollSoon(ms){if(MS.mode!=='poll')return;clearTimeout(MS.pollT);MS.pollT=setTimeout(msPollTick,ms||300);}
async function msCatchUp(){
  if(!msCan())return;
  if(!MS.loaded){await msLoadRooms().catch(()=>{});}
  const j=await msApi('/api/messenger/updates?'+new URLSearchParams({after:MS.lastId}));
  MS.rooms=j.rooms||MS.rooms;
  for(const m of j.messages||[])msAdd(m,true);
  MS.lastId=Math.max(MS.lastId,j.last_id||0);
  msBadge();msDrawList();if(MS.room)msDrawMsgs(true);
}
function msEvent(m){
  if(m.t==='msg')msAdd(m.message,false);
  else if(m.t==='msg_update'){if(MS.room?.id===m.room){const i=MS.room.messages.findIndex(x=>x.id===m.message.id);if(i>=0){MS.room.messages[i]=m.message;msDrawMsgs(true);}}}
  else if(m.t==='read'){if(MS.room?.id===m.room){MS.room.reads=MS.room.reads||{};MS.room.reads[String(m.user)]=m.last_read;msDrawMsgs(true);}}
  else if(m.t==='room'){msLoadRooms().then(()=>{msDrawList();if(MS.room?.id===m.room.id)msLoadRoom(m.room.id).then(()=>msDrawRoom()).catch(()=>{msCloseRoom();});}).catch(()=>{});}
  else if(m.t==='typing'){if(m.user===MS.me?.id)return;MS.typing[m.room]={name:m.name,until:Date.now()+4000};msDrawTyping();setTimeout(msDrawTyping,4100);}
  else if(m.t==='resync')msCatchUp().catch(()=>{});
}
// 새 메시지 하나: 방 목록·안 읽은 수·지금 보는 방·작은 알림
function msAdd(m,quiet){
  MS.lastId=Math.max(MS.lastId,m.id);
  const r=MS.rooms.find(x=>x.id===m.room);
  const viewing=MS.room?.id===m.room&&typeof TAB!=='undefined'&&TAB==='messenger'&&!document.hidden;
  if(MS.room?.id===m.room&&!MS.room.messages.some(x=>x.id===m.id)){MS.room.messages.push(m);msDrawMsgs(false);if(viewing)msMarkRead();}
  if(!r){msLoadRooms().then(msDrawList).catch(()=>{});return;}
  if(m.kind==='text'||m.kind==='agent'){
    // 방 목록을 막 새로 받았으면 그 안에 이미 셌다(last_id가 이미 이 메시지까지): 두 번 세지 않는다
    const fresh=m.id>(r.last_id||0);
    if(fresh){r.last_id=m.id;r.last_at=m.created;r.last={name:m.name,text:m.deleted?'삭제된 메시지예요':m.body.slice(0,80),mine:m.mine};}
    if(fresh&&!m.mine&&!viewing&&m.id>(r.last_read||0)&&!quiet)r.unread=(r.unread||0)+1;
    if(!m.mine&&!viewing&&!quiet)msPopup(r,m);
  }
  MS.rooms.sort((a,b)=>(b.last_at||0)-(a.last_at||0));
  msBadge();msDrawList();
}
function msBadge(){
  const n=MS.rooms.reduce((s,r)=>s+(r.unread||0),0),el=$('#cntMsg');
  if(el){el.textContent=n>99?'99+':String(n);el.hidden=!n;el.title=n?`안 읽은 메시지 ${n}개`:'';}
}
function msConnDraw(){const el=$('#msConn');if(!el)return;el.textContent=MS.mode==='ws'?'● 실시간 연결됨':MS.mode==='poll'?'● 자동 새로 고침 중(실시간 연결이 막혀 몇 초마다 확인해요)':'● 연결 안 됨';el.className='ms-conn '+MS.mode;}
function msPopup(r,m){
  let p=$('#msPop');if(!p){p=document.createElement('div');p.id='msPop';p.className='ms-pop';p.setAttribute('role','status');document.body.appendChild(p);}
  p.innerHTML=`<button type="button" class="ms-popb" data-ms-room="${r.id}"><b>${esc(r.kind==='dm'?m.name:r.name)}</b><span>${esc(r.kind==='dm'?'':m.name+' · ')}${esc((m.body||'').slice(0,60))}</span></button><button type="button" class="ms-popx" aria-label="알림 닫기" data-ms="popclose">×</button>`;
  p.classList.add('on');clearTimeout(MS.pop);MS.pop=setTimeout(()=>p.classList.remove('on'),6000);
}
function msTypingSend(){
  if(!MS.ws||MS.ws.readyState!==1||!MS.room)return;
  if(Date.now()-MS.typeAt<2500)return;MS.typeAt=Date.now();
  try{MS.ws.send(JSON.stringify({t:'typing',room:MS.room.id}));}catch(e){}
}
function msMarkRead(){
  clearTimeout(MS.readT);
  MS.readT=setTimeout(()=>{
    const room=MS.room;if(!room||document.hidden)return;
    const last=Math.max(0,...room.messages.map(m=>m.id));const r=MS.rooms.find(x=>x.id===room.id);
    if(r){r.unread=0;r.last_read=Math.max(r.last_read||0,last);}msBadge();msDrawList();
    msPost(`/api/messenger/rooms/${encodeURIComponent(room.id)}/read`,{last_read:last}).catch(()=>{});
  },600);
}

// ---------------- 그리기 ----------------
function msTime(t){const d=new Date(t*1000);return `${d.getHours()<12?'오전':'오후'} ${(d.getHours()%12)||12}:${String(d.getMinutes()).padStart(2,'0')}`;}
function msDay(t){const d=new Date(t*1000);return `${d.getFullYear()}년 ${d.getMonth()+1}월 ${d.getDate()}일 ${'일월화수목금토'[d.getDay()]}요일`;}
function msWhen(t){if(!t)return '';const d=new Date(t*1000),n=new Date();return d.toDateString()===n.toDateString()?msTime(t):d.getFullYear()===n.getFullYear()?`${d.getMonth()+1}/${d.getDate()}`:`${d.getFullYear()}.${d.getMonth()+1}.${d.getDate()}`;}
function msText(s){
  // 글자로 넣고 링크만 살린다(https:// 와 같은 사이트 /…).
  return esc(s).replace(/(https:\/\/[^\s<]+|(?<![\w/])\/automation\/[^\s<]*)/g,u=>`<a href="${u}" target="_blank" rel="noopener">${u}</a>`).replace(/\n/g,'<br>');
}
function msRoomItem(r){
  const icon=r.kind==='project'?'#':r.kind==='group'?'👥':esc((r.name||'?').slice(0,1));
  return `<button type="button" class="ms-ri${MS.cur===r.id?' on':''}" data-ms-room="${r.id}" aria-current="${MS.cur===r.id}">
    <span class="ms-av ${r.kind}" aria-hidden="true">${icon}</span>
    <span class="ms-rt"><span class="ms-rn"><b>${esc(r.name)}</b>${r.kind==='group'?`<small>${r.member_count}</small>`:''}${r.work?'<i class="ms-wk" title="업무 대화: 에이전트가 업무 지시를 찾아요">업무</i>':''}</span>
    <span class="ms-rl">${r.last?esc((r.last.mine?'나: ':r.kind==='dm'?'':r.last.name+': ')+r.last.text):'<span class="muted">아직 메시지가 없어요</span>'}</span></span>
    <span class="ms-rm"><small>${msWhen(r.last_at)}</small>${r.unread?`<b class="ms-un">${r.unread>99?'99+':r.unread}</b>`:''}</span></button>`;
}
function msListHtml(){
  const q=MS.find.trim().toLowerCase();
  const rs=MS.rooms.filter(r=>!q||r.name.toLowerCase().includes(q));
  const proj=rs.filter(r=>r.kind==='project'),talk=rs.filter(r=>r.kind!=='project');
  if(!MS.loaded)return '<div class="ms-empty muted">불러오는 중…</div>';
  return (talk.length?`<div class="ms-sec">대화</div>${talk.map(msRoomItem).join('')}`:'')
    +(proj.length?`<div class="ms-sec">프로젝트 대화방</div>${proj.map(msRoomItem).join('')}`:'')
    +(!rs.length?`<div class="ms-empty muted">${q?'찾는 대화방이 없어요.':'아직 대화방이 없어요. 「＋ 새 대화」로 시작해 보세요. 참여하는 프로젝트가 있으면 프로젝트 대화방이 저절로 생겨요.'}</div>`:'');
}
function msDrawList(){const el=$('#msList');if(el)el.innerHTML=msListHtml();}
function msOrderBtns(m){
  const o=m.order;if(!o)return '';
  const chip=`<span class="ms-chip ${o.status}">${esc(o.status_label)}</span>`;
  let b='';
  if(o.to_me&&o.status==='sent')b=`<button type="button" class="btn sm pri" data-ms-order="delegate" data-id="${o.id}" data-project="${esc(o.project)}">내 에이전트에게 맡기기</button>
    <button type="button" class="btn sm" data-ms-order="accept" data-id="${o.id}">내가 할게요</button><button type="button" class="btn sm" data-ms-order="dismiss" data-id="${o.id}">지시 아니에요</button>`;
  else if(o.from_me&&['sent','accepted'].includes(o.status))b=`<button type="button" class="btn sm" data-ms-order="cancel" data-id="${o.id}">지시 취소</button>`;
  if(o.task_id&&o.to_me)b+=`<button type="button" class="btn sm" data-ms-task="${o.task_id}">맡긴 일 보기</button>`;
  return `<div class="ms-oacts">${chip}${b}</div>`;
}
function msUnread(m){
  if(!m.mine||m.kind!=='text'||!MS.room?.reads)return 0;
  return Object.entries(MS.room.reads).filter(([u,lr])=>+u!==MS.me?.id&&lr<m.id).length;
}
function msMsgsHtml(){
  const ms=MS.room?.messages||[];let h='',day='',prev=null;
  if(MS.older)h+=`<div class="ms-more"><button type="button" class="btn sm" data-ms="older">이전 메시지 더 보기</button></div>`;
  if(!ms.length)h+=`<div class="ms-empty muted">첫 메시지를 보내 보세요.${MS.room?.work?' 이 방은 「업무 대화」라 에이전트가 업무 지시를 찾아 받은 사람에게 알려요.':''}</div>`;
  for(const m of ms){
    const d=msDay(m.created);if(d!==day){h+=`<div class="ms-day"><span>${d}</span></div>`;day=d;prev=null;}
    if(m.kind==='system'){h+=`<div class="ms-sys">${msText(m.body)}</div>`;prev=null;continue;}
    if(m.kind==='agent'){h+=`<div class="ms-agent" data-mid="${m.id}"><div class="ms-ah"><span class="ms-bot" aria-hidden="true">AI</span><b>일봄 에이전트</b><small>${msTime(m.created)}</small></div><div class="ms-ab">${msText(m.body)}</div>${msOrderBtns(m)}</div>`;prev=null;continue;}
    const cont=prev&&prev.user_id===m.user_id&&m.created-prev.created<300;
    const un=msUnread(m);
    h+=`<div class="ms-m${m.mine?' me':''}${cont?' cont':''}" data-mid="${m.id}">
      ${!m.mine&&!cont?`<div class="ms-who">${esc(m.name)}</div>`:''}
      <div class="ms-line"><div class="ms-bub${m.deleted?' del':''}">${m.deleted?'삭제된 메시지예요':msText(m.body)}</div>
      <div class="ms-meta">${un?`<b class="ms-ur" title="아직 안 읽은 사람 ${un}명">${un}</b>`:''}<small>${msTime(m.created)}</small>
      ${m.mine&&!m.deleted?`<span class="ms-mact"><button type="button" class="ms-mb" data-ms-msg="order" data-id="${m.id}" title="이 메시지를 업무 지시로 보내요">업무 지시로</button><button type="button" class="ms-mb" data-ms-msg="delete" data-id="${m.id}">지우기</button></span>`:''}</div></div></div>`;
    prev=m;
  }
  return h;
}
function msDrawMsgs(keep){
  const box=$('#msMsgs');if(!box)return;
  const atBottom=box.scrollHeight-box.scrollTop-box.clientHeight<80;
  const top=box.scrollTop,height=box.scrollHeight;
  box.innerHTML=msMsgsHtml();
  if(keep==='older')box.scrollTop=box.scrollHeight-height+top;
  else if(!keep||atBottom)box.scrollTop=box.scrollHeight;
  else box.scrollTop=top;
}
function msDrawTyping(){
  const el=$('#msTyping');if(!el)return;
  const t=MS.room&&MS.typing[MS.room.id];
  el.textContent=t&&t.until>Date.now()?`${t.name}님이 입력 중…`:'';
}
function msRoomHtml(){
  const r=MS.room;
  if(!r)return `<div class="ms-none"><div><b>대화방을 골라 주세요</b><p class="muted">왼쪽에서 대화방을 고르거나 「＋ 새 대화」로 1:1·그룹 대화를 시작해요.<br>대화는 그 방 참여자만 볼 수 있어요. 관리자·대표도 참여자가 아니면 못 봐요.</p></div></div>`;
  const sub=r.kind==='project'?`프로젝트 대화방 · ${r.member_count}명`:r.kind==='group'?`그룹 · ${r.member_count}명`:'1:1 대화';
  const aiOff=r.work&&!MS.ai;
  return `<header class="ms-rh"><button type="button" class="ms-back btn sm" data-ms="back">← 목록</button>
      <div class="ms-rtitle"><h3>${esc(r.name)}</h3><small>${sub}</small></div>
      <label class="ms-sw" title="켜면 에이전트(회사 AI)가 이 방에서 업무 지시를 찾아 받은 사람에게 알려요"><input type="checkbox" data-ms="work"${r.work?' checked':''}${r.readonly?' disabled':''}><span>업무 대화</span></label>
      <button type="button" class="btn sm" data-ms="people">사람 ${r.member_count}</button></header>
    ${aiOff?'<div class="ms-warn">회사 AI가 꺼져 있어 지금은 업무 지시를 찾지 못해요. 내 메시지의 「업무 지시로」로 직접 보낼 수 있어요.</div>':''}
    ${r.readonly?'<div class="ms-warn">지운 프로젝트의 대화방이라 읽기만 할 수 있어요.</div>':''}
    <div class="ms-msgs" id="msMsgs" tabindex="0" aria-label="메시지" aria-live="polite"></div>
    <div class="ms-typing" id="msTyping" aria-live="polite"></div>
    <form class="ms-in" id="msForm"><textarea id="msText" rows="1" maxlength="4000" placeholder="메시지 보내기 · Enter 보내기 · Shift+Enter 줄바꿈"${r.readonly?' disabled':''} aria-label="메시지 입력">${esc(MS.draft[r.id]||'')}</textarea>
      <button type="submit" class="btn pri"${r.readonly?' disabled':''}>보내기</button></form>
    <div class="ms-hint">${r.work?'업무 대화: 에이전트가 이 방에서 업무 지시를 찾아 받은 사람에게 「맡길까요?」로 알려요.':'이 방은 에이전트가 읽지 않아요. 업무 지시를 찾게 하려면 위 「업무 대화」를 켜세요.'}</div>`;
}
function msDrawRoom(){
  const main=$('#msMain');if(!main)return;
  main.innerHTML=msRoomHtml();$('#msBox')?.classList.toggle('has-room',!!MS.room);
  msDrawMsgs(false);msDrawTyping();msGrow();
}
function msHtml(){
  return `<section class="ms${MS.room?' has-room':''}" id="msBox">
    <aside class="ms-side"><div class="ms-sh"><h2>메신저</h2><button type="button" class="btn sm pri" data-ms="new">＋ 새 대화</button></div>
      <input id="msFind" class="ms-find" placeholder="대화방 찾기" value="${esc(MS.find)}" aria-label="대화방 찾기">
      <div class="ms-list" id="msList">${msListHtml()}</div>
      <div class="ms-pref"><label class="ms-sw"><input type="checkbox" data-ms="auto"${MS.auto?' checked':''}><span>나에게 온 업무 지시는 내 에이전트가 바로 처리</span></label>
        <small class="muted">끄면 지시마다 「내 에이전트에게 맡기기」를 눌러야 시작해요. 처리는 내 PC가 켜져 있을 때 해요.</small>
        <div class="ms-conn" id="msConn"></div></div></aside>
    <div class="ms-main" id="msMain">${msRoomHtml()}</div></section>`;
}
V.messenger=function(){
  if(!msCan())return '<div class="card"><h2>메신저</h2><p>로그인하면 쓸 수 있어요.</p></div>';
  if(!MS.loaded)msLoadRooms().then(()=>{if(TAB==='messenger')msDrawList();}).catch(e=>toast(e.message,true));
  requestAnimationFrame(()=>{msConnDraw();msDrawMsgs(false);msDrawTyping();msGrow();});
  msPollSoon();
  return msHtml();
};
TABNAME.messenger='메신저';FREE_TABS.add('messenger');
if(typeof NAV_TAB_FEATURE==='object')NAV_TAB_FEATURE.messenger='messenger';

// ---------------- 동작 ----------------
async function msOpenRoom(id){
  id=+id;if(!id)return;
  if(typeof TAB==='undefined'||TAB!=='messenger')go('messenger');
  MS.cur=id;
  try{await msLoadRoom(id);}catch(e){toast(e.message,true);MS.cur=0;MS.room=null;msDrawList();msDrawRoom();return;}
  NAV.item={tab:'messenger',id};if(typeof navUrlSync==='function')navUrlSync();
  msDrawList();msDrawRoom();msMarkRead();
  if(!matchMedia('(max-width:640px)').matches)$('#msText')?.focus({preventScroll:true});
}
function msCloseRoom(){MS.cur=0;MS.room=null;NAV.item=null;if(typeof navUrlSync==='function')navUrlSync();msDrawList();msDrawRoom();}
function msGrow(){const t=$('#msText');if(!t)return;t.style.height='auto';t.style.height=Math.min(t.scrollHeight,160)+'px';}
async function msSend(){
  const t=$('#msText'),r=MS.room;if(!t||!r||MS.busy)return;
  const body=t.value.trim();if(!body)return;
  MS.busy=true;const cid=(crypto.randomUUID?.()||String(Date.now())+Math.random()).slice(0,40);
  try{
    const m=await msPost(`/api/messenger/rooms/${encodeURIComponent(r.id)}/messages`,{body,client_id:cid});
    t.value='';MS.draft[r.id]='';msGrow();msAdd(m,true);
  }catch(e){toast(e.message,true);}
  finally{MS.busy=false;t.focus();}
}
async function msSetWork(on){
  const r=MS.room;if(!r)return;
  const ok=await uiConfirm(on?'업무 대화를 켤까요?\n이제부터 이 방의 메시지를 에이전트(회사 서버의 회사 AI)가 읽고, 업무 지시를 찾으면 받은 사람에게 알려요. 켜기 전 메시지는 읽지 않아요. 방 참여자 모두에게 켰다고 보여요.'
    :'업무 대화를 끌까요?\n에이전트가 이 방의 메시지를 더 읽지 않아요.',{ok:on?'업무 대화 켜기':'업무 대화 끄기'});
  if(!ok){msDrawRoom();return;}
  try{MS.room={...MS.room,...await msPost(`/api/messenger/rooms/${encodeURIComponent(r.id)}`,{work:on},'PATCH')};await msLoadRoom(r.id);await msLoadRooms();msDrawList();msDrawRoom();}
  catch(e){toast(e.message,true);msDrawRoom();}
}
async function msSetAuto(on){
  if(on&&!await uiConfirm('나에게 온 업무 지시를 내 대표 에이전트가 바로 처리할까요?\n메신저에서 찾은 지시와 대화로 받은 지시 모두, 받는 즉시 내 PC의 에이전트가 시작해요(내 PC가 켜져 있을 때). 확정·제출·삭제 같은 일은 에이전트가 하지 않고 결과에 남겨요.',{ok:'바로 처리 켜기'})){msRedraw();return;}
  try{const j=await msPost('/api/orders/prefs',{auto_delegate:on},'PUT');MS.auto=j.auto_delegate;toast(on?'바로 처리를 켰어요.':'바로 처리를 껐어요. 지시마다 직접 맡겨요.');}
  catch(e){toast(e.message,true);}
  msRedraw();
}
function msRedraw(){if(typeof TAB!=='undefined'&&TAB==='messenger'&&$('#msBox'))$('#msBox').outerHTML=msHtml(),msConnDraw(),msDrawMsgs(false),msDrawTyping();}
async function msOrderReply(action,id,project){
  if(action==='cancel'&&!await uiConfirm('보낸 업무 지시를 취소할까요?',{ok:'지시 취소'}))return;
  if(action==='dismiss'&&!await uiConfirm('업무 지시가 아니라고 닫을까요? 보낸 사람에게 「지시 아님」으로 알려요.',{ok:'지시 아님으로 닫기'}))return;
  let body={action};
  if(action==='delegate'&&!project){
    const pick=await msPick('어느 프로젝트 일인가요?','맡긴 일은 프로젝트가 있어야 해요. 내가 참여하는 프로젝트에서 골라 주세요.',MS.rooms.filter(r=>r.kind==='project').map(r=>r.project),'이 프로젝트로 맡기기');
    if(!pick)return;body.project=pick;
  }
  try{const j=await msPost(`/api/orders/${encodeURIComponent(id)}/reply`,body);toast(j.message);if(MS.room)await msLoadRoom(MS.room.id),msDrawMsgs(true);}
  catch(e){toast(e.message,true);}
}
// 작은 고르기 창(브라우저 prompt 대신)
function msPick(title,help,options,okLabel){
  return new Promise(res=>{
    if(!options.length){toast('내가 참여하는 프로젝트가 없어요. 관리자에게 프로젝트 참여를 부탁하세요.',true);res(null);return;}
    const d=msDialog(`<h3>${esc(title)}</h3><p class="muted">${esc(help)}</p><select id="msPickSel">${options.map(o=>`<option>${esc(o)}</option>`).join('')}</select>
      <div class="acts"><button value="ok" class="btn pri">${esc(okLabel)}</button><button value="cancel" class="btn" formnovalidate>취소</button></div>`);
    d.onclose=()=>res(d.returnValue==='ok'?d.querySelector('#msPickSel').value:null);
  });
}
function msDialog(inner){
  let d=$('#msDlg');if(!d){d=document.createElement('dialog');d.id='msDlg';d.className='uiask ms-dlg';document.body.appendChild(d);}
  d.innerHTML=`<form method="dialog">${inner}</form>`;d.returnValue='';d.showModal();(d.querySelector('input,select,textarea')||d.querySelector('[value=ok]'))?.focus();return d;
}
async function msNewRoom(){
  let people=[];try{people=(await msApi('/api/messenger/people')).people;}catch(e){toast(e.message,true);return;}
  const row=p=>`<label class="ms-pp"><input type="checkbox" value="${p.id}"><b>${esc(p.name)}</b><small>${esc([p.team,p.rank].filter(Boolean).join(' · '))}</small></label>`;
  const d=msDialog(`<h3>새 대화</h3><p class="muted">한 사람을 고르면 1:1, 여러 사람을 고르면 그룹 대화예요. 대화는 고른 사람과 나만 볼 수 있어요.</p>
    <input id="msNewFind" placeholder="이름 찾기" aria-label="이름 찾기"><div class="ms-ppl" id="msNewList">${people.map(row).join('')||'<p class="muted">대화할 수 있는 직원이 없어요.</p>'}</div>
    <input id="msNewName" placeholder="그룹 대화방 이름(여러 사람일 때)" maxlength="40" hidden aria-label="그룹 대화방 이름">
    <div class="acts"><button value="ok" class="btn pri">대화 시작</button><button value="cancel" class="btn" formnovalidate>취소</button></div>`);
  const sync=()=>{const n=d.querySelectorAll('#msNewList input:checked').length;d.querySelector('#msNewName').hidden=n<2;};
  d.querySelector('#msNewList').addEventListener('change',sync);
  d.querySelector('#msNewFind').addEventListener('input',e=>{const q=e.target.value.trim();d.querySelectorAll('.ms-pp').forEach(l=>l.hidden=q&&!l.textContent.includes(q));});
  d.onclose=async()=>{
    if(d.returnValue!=='ok')return;
    const ids=[...d.querySelectorAll('#msNewList input:checked')].map(x=>+x.value);
    if(!ids.length){toast('대화할 사람을 골라 주세요.',true);return;}
    const name=d.querySelector('#msNewName').value.trim();
    try{const r=await msPost('/api/messenger/rooms',ids.length===1?{kind:'dm',user_id:ids[0]}:{kind:'group',name:name||'새 그룹 대화',user_ids:ids});await msLoadRooms();msOpenRoom(r.id);}
    catch(e){toast(e.message,true);}
  };
}
async function msPeople(){
  const r=MS.room;if(!r)return;
  const d=msDialog(`<h3>${esc(r.name)} · ${r.member_count}명</h3><ul class="ms-mem">${(r.members||[]).map(m=>`<li>${esc(m.name)}${m.me?' <small class="muted">(나)</small>':''}</li>`).join('')}</ul>
    <p class="muted">${r.kind==='project'?'프로젝트 대화방 참여자는 그 프로젝트 참여자(주간보고 구성원·작업 담당)로 저절로 맞춰져요.':r.kind==='dm'?'1:1 대화는 두 사람만 봐요.':'그룹 대화는 참여자만 봐요. 나가면 그 뒤 메시지를 볼 수 없어요.'}</p>
    <div class="acts">${r.kind==='group'?'<button value="add" class="btn">사람 더하기</button><button value="leave" class="btn warn">이 방 나가기</button>':''}<button value="cancel" class="btn">닫기</button></div>`);
  d.onclose=async()=>{
    if(d.returnValue==='leave'){if(!await uiConfirm(`「${r.name}」에서 나갈까요? 나가면 이 방 메시지를 더 볼 수 없어요.`,{ok:'방 나가기',danger:true}))return;
      try{await msPost(`/api/messenger/rooms/${encodeURIComponent(r.id)}/leave`);await msLoadRooms();msCloseRoom();toast('방에서 나갔어요.');}catch(e){toast(e.message,true);}}
    if(d.returnValue==='add'){
      let people=[];try{people=(await msApi('/api/messenger/people')).people;}catch(e){toast(e.message,true);return;}
      const have=new Set((r.members||[]).map(m=>m.id));const can=people.filter(p=>!have.has(p.id));
      if(!can.length){toast('더할 수 있는 직원이 없어요.');return;}
      const d2=msDialog(`<h3>사람 더하기</h3><div class="ms-ppl">${can.map(p=>`<label class="ms-pp"><input type="checkbox" value="${p.id}"><b>${esc(p.name)}</b></label>`).join('')}</div>
        <div class="acts"><button value="ok" class="btn pri">초대하기</button><button value="cancel" class="btn" formnovalidate>취소</button></div>`);
      d2.onclose=async()=>{if(d2.returnValue!=='ok')return;const ids=[...d2.querySelectorAll('input:checked')].map(x=>+x.value);if(!ids.length)return;
        try{await msPost(`/api/messenger/rooms/${encodeURIComponent(r.id)}/members`,{user_ids:ids});await msLoadRoom(r.id);msDrawRoom();}catch(e){toast(e.message,true);}};
    }
  };
}
async function msToOrder(mid){
  const r=MS.room,m=r?.messages.find(x=>x.id===mid);if(!m)return;
  const others=(r.members||[]).filter(x=>!x.me);
  if(!others.length){toast('이 방에 받을 사람이 없어요.',true);return;}
  const projects=MS.rooms.filter(x=>x.kind==='project').map(x=>x.project);
  const d=msDialog(`<h3>업무 지시로 보내기</h3><p class="muted">이 메시지를 받는 사람의 업무 지시로 보내요. 받은 사람이 직접 하거나 자기 에이전트에게 맡겨요.</p>
    <blockquote class="ms-q">${msText(m.body.slice(0,300))}</blockquote>
    <label>받는 사람<select id="msOTo">${others.map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('')}</select></label>
    <label>제목<input id="msOTitle" maxlength="80" value="${esc(m.body.split('\n')[0].slice(0,80))}"></label>
    <label>기한(있으면)<input id="msODue" type="date"></label>
    ${r.kind==='project'?`<p class="muted">프로젝트: ${esc(r.project)}</p>`:`<label>프로젝트<select id="msOProj"><option value="">나중에 받은 사람이 고름</option>${projects.map(p=>`<option>${esc(p)}</option>`).join('')}</select></label>`}
    <div class="acts"><button value="ok" class="btn pri">업무 지시 보내기</button><button value="cancel" class="btn" formnovalidate>취소</button></div>`);
  d.onclose=async()=>{
    if(d.returnValue!=='ok')return;
    try{const j=await msPost(`/api/messenger/messages/${encodeURIComponent(mid)}/order`,{to:+d.querySelector('#msOTo').value,title:d.querySelector('#msOTitle').value,
      due:d.querySelector('#msODue').value,project:d.querySelector('#msOProj')?.value||''});toast(j.message);}
    catch(e){toast(e.message,true);}
  };
}
async function msDelete(mid){
  if(!await uiConfirm('이 메시지를 지울까요? 방 참여자에게 「삭제된 메시지예요」로 보여요.',{ok:'메시지 지우기',danger:true}))return;
  try{await msApi(`/api/messenger/messages/${encodeURIComponent(mid)}`,{method:'DELETE'});if(MS.room)await msLoadRoom(MS.room.id),msDrawMsgs(true);}catch(e){toast(e.message,true);}
}
document.addEventListener('click',e=>{
  const t=e.target.closest?.('[data-ms],[data-ms-room],[data-ms-order],[data-ms-msg],[data-ms-task]');if(!t)return;
  if(t.dataset.msRoom){e.preventDefault();$('#msPop')?.classList.remove('on');return msOpenRoom(t.dataset.msRoom);}
  if(t.dataset.msOrder){if(t.disabled)return;t.disabled=true;return msOrderReply(t.dataset.msOrder,+t.dataset.id,t.dataset.project).finally(()=>{t.disabled=false;});}   // 두 번 눌러도 한 번만
  if(t.dataset.msMsg==='order')return msToOrder(+t.dataset.id);
  if(t.dataset.msMsg==='delete')return msDelete(+t.dataset.id);
  if(t.dataset.msTask){go('agents');if(typeof agResult==='function')setTimeout(()=>agResult(+t.dataset.msTask),300);return;}
  const a=t.dataset.ms;
  if(a==='new')return msNewRoom();
  if(a==='back')return msCloseRoom();
  if(a==='people')return msPeople();
  if(a==='popclose')return $('#msPop')?.classList.remove('on');
  if(a==='older'&&MS.room){const first=MS.room.messages[0]?.id;msLoadRoom(MS.room.id,first).then(()=>msDrawMsgs('older')).catch(er=>toast(er.message,true));}
});
document.addEventListener('change',e=>{
  const t=e.target;if(!t.closest?.('#msBox'))return;
  if(t.dataset.ms==='work')return msSetWork(t.checked);
  if(t.dataset.ms==='auto')return msSetAuto(t.checked);
});
document.addEventListener('submit',e=>{if(e.target.id==='msForm'){e.preventDefault();msSend();}});
document.addEventListener('keydown',e=>{
  if(e.target.id!=='msText')return;
  if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();msSend();}
});
document.addEventListener('input',e=>{
  if(e.target.id==='msText'){if(MS.room)MS.draft[MS.room.id]=e.target.value;msGrow();msTypingSend();}
  if(e.target.id==='msFind'){MS.find=e.target.value;msDrawList();}
});
document.addEventListener('visibilitychange',()=>{if(document.hidden||typeof TAB==='undefined'||TAB!=='messenger')return;msPollSoon();if(MS.room)msMarkRead();});
// 로그인하면 연결(화면 어디에 있든 안 읽은 수·작은 알림이 오게). 대화 전용 창(?chat=solo)에서는 열지 않는다.
setInterval(()=>{if(msCan()&&!MS.ws&&MS.mode!=='poll'&&!MS.retryT){msLoadRooms().catch(()=>{});msConnect();}},2000);

(()=>{const st=document.createElement('style');st.textContent=`
  .ms{display:grid;grid-template-columns:300px minmax(0,1fr);height:calc(100vh - 150px);min-height:440px;background:#fff;border:1px solid var(--ln);border-radius:14px;overflow:hidden}
  .ms-side{display:flex;flex-direction:column;border-right:1px solid var(--ln);min-height:0;min-width:0;background:#fbfafd}
  .ms-sh{display:flex;align-items:center;justify-content:space-between;padding:14px 14px 8px}.ms-sh h2{margin:0;font-size:18px}
  .ms-find{margin:0 12px 8px;padding:8px 10px;border:1px solid var(--ln);border-radius:8px;font:inherit;font-size:13.5px}
  .ms-list{flex:1;overflow-y:auto;padding:0 6px 8px}
  .ms-sec{font-size:11.5px;color:var(--mu);font-weight:700;margin:10px 8px 4px}
  .ms-ri{display:flex;gap:10px;align-items:center;width:100%;border:0;background:none;text-align:left;padding:8px;border-radius:10px;cursor:pointer;font:inherit;color:var(--tx);min-height:52px}
  .ms-ri:hover{background:#f1eef8}.ms-ri.on{background:#ebe6f7}
  .ms-av{flex:none;width:34px;height:34px;border-radius:50%;display:grid;place-items:center;font-weight:700;font-size:14px;background:#e9e4f5;color:#57458a}
  .ms-av.project{border-radius:9px;background:#efe9fb}.ms-av.group{background:#e6f1ec;color:#1f6b45;font-size:13px}
  .ms-rt{flex:1;min-width:0;display:flex;flex-direction:column;gap:1px}.ms-rn{display:flex;align-items:center;gap:5px;min-width:0}
  .ms-rn b{font-size:13.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ms-rn small{color:var(--mu);font-size:11.5px}
  .ms-wk{font-style:normal;font-size:10.5px;font-weight:700;color:#57458a;background:#efe9fb;border-radius:4px;padding:0 4px;flex:none}
  .ms-rl{font-size:12.5px;color:var(--mu);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .ms-rm{flex:none;display:flex;flex-direction:column;align-items:flex-end;gap:3px}.ms-rm small{font-size:11px;color:var(--mu)}
  .ms-un{background:#e5484d;color:#fff;border-radius:999px;font-size:11px;min-width:18px;height:18px;line-height:18px;text-align:center;padding:0 5px}
  .ms-empty{padding:18px 10px;font-size:13px;line-height:1.6}
  .ms-pref{border-top:1px solid var(--ln);padding:10px 14px 12px;display:flex;flex-direction:column;gap:4px}.ms-pref small{font-size:11.5px;line-height:1.5}
  .ms-sw{display:inline-flex;align-items:center;gap:6px;font-size:13px;cursor:pointer}.ms-sw input{width:16px;height:16px;accent-color:var(--ac)}
  .ms-conn{font-size:11.5px;color:var(--mu)}.ms-conn.ws{color:#1f6b45}.ms-conn.poll{color:#8a5a00}
  .ms-main{display:flex;flex-direction:column;min-width:0;min-height:0}
  .ms-none{flex:1;display:grid;place-items:center;text-align:center;padding:30px;line-height:1.7}
  .ms-rh{display:flex;align-items:center;gap:10px;padding:10px 16px;border-bottom:1px solid var(--ln)}
  .ms-rtitle{flex:1;min-width:0}.ms-rtitle h3{margin:0;font-size:16px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.ms-rtitle small{color:var(--mu);font-size:12px}
  .ms-back{display:none}
  .ms-warn{background:#fff5e8;color:#8a5a00;font-size:12.5px;padding:7px 16px;border-bottom:1px solid #f3e2c4}
  .ms-msgs{flex:1;overflow-y:auto;padding:14px 18px 6px;display:flex;flex-direction:column;gap:2px;background:#fff}
  .ms-more{text-align:center;margin:0 0 8px}
  .ms-day{text-align:center;margin:14px 0 8px}.ms-day span{font-size:11.5px;color:var(--mu);background:#f4f2f8;border-radius:999px;padding:3px 12px}
  .ms-sys{text-align:center;font-size:12px;color:var(--mu);margin:6px 0}
  .ms-m{display:flex;flex-direction:column;align-items:flex-start;margin-top:8px;max-width:100%}.ms-m.cont{margin-top:2px}.ms-m.me{align-items:flex-end}
  .ms-who{font-size:12px;color:#5b566a;font-weight:600;margin:0 0 3px 2px}
  .ms-line{display:flex;align-items:flex-end;gap:6px;max-width:min(640px,86%)}.ms-m.me .ms-line{flex-direction:row-reverse}
  .ms-bub{background:#f2f0f6;border-radius:14px;padding:8px 12px;font-size:14.5px;line-height:1.6;white-space:normal;overflow-wrap:anywhere;color:var(--tx)}
  .ms-m.me .ms-bub{background:#6a55a8;color:#fff}.ms-m.me .ms-bub a{color:#fff}
  .ms-bub.del{background:none;border:1px dashed var(--ln);color:var(--mu);font-size:13px}
  .ms-meta{display:flex;flex-direction:column;align-items:flex-end;gap:1px;flex:none}.ms-m:not(.me) .ms-meta{align-items:flex-start}
  .ms-meta small{font-size:10.5px;color:var(--mu);white-space:nowrap}.ms-ur{font-size:10.5px;color:#c7a100}
  .ms-mact{display:none;gap:4px}.ms-m:hover .ms-mact,.ms-m:focus-within .ms-mact{display:flex}
  .ms-mb{border:1px solid var(--ln);background:#fff;border-radius:6px;font:inherit;font-size:11px;padding:2px 6px;cursor:pointer;color:#5b566a;white-space:nowrap}
  .ms-agent{align-self:center;width:min(560px,94%);border:1px solid #ddd5f0;background:#faf8fe;border-radius:12px;padding:10px 14px;margin:10px 0}
  .ms-ah{display:flex;align-items:center;gap:6px;font-size:12.5px}.ms-ah small{color:var(--mu);margin-left:auto}
  .ms-bot{font-size:10px;font-weight:800;background:#6a55a8;color:#fff;border-radius:5px;padding:1px 5px}
  .ms-ab{font-size:14px;line-height:1.6;margin:6px 0 0;overflow-wrap:anywhere}
  .ms-oacts{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:8px}
  .ms-chip{font-size:11.5px;font-weight:700;border-radius:999px;padding:2px 9px;background:#eeecf2;color:#5b566a}
  .ms-chip.sent{background:#fff4e0;color:#8a5a00}.ms-chip.delegated,.ms-chip.accepted{background:#e9f0fd;color:#2457a6}.ms-chip.done{background:#e8f5ee;color:#1f6b45}
  .ms-typing{min-height:18px;font-size:12px;color:var(--mu);padding:0 18px}
  .ms-in{display:flex;gap:8px;align-items:flex-end;padding:6px 14px 4px}
  .ms-in textarea{flex:1;resize:none;border:1px solid var(--ln);border-radius:12px;padding:10px 12px;font:inherit;font-size:14.5px;line-height:1.5;max-height:160px;min-height:44px}
  .ms-in textarea:focus{outline:2px solid #cfc4ef;border-color:#a594d8}
  .ms-in .btn{min-height:44px}
  .ms-hint{font-size:11.5px;color:var(--mu);padding:0 16px 10px}
  .ms-pop{position:fixed;right:24px;bottom:96px;z-index:60;display:none;align-items:stretch;background:#fff;border:1px solid var(--ln);border-radius:12px;box-shadow:0 8px 24px #0002;max-width:340px}
  .ms-pop.on{display:flex}.ms-popb{border:0;background:none;text-align:left;padding:10px 12px;cursor:pointer;font:inherit;display:flex;flex-direction:column;gap:2px;min-width:0}
  .ms-popb b{font-size:13px}.ms-popb span{font-size:12.5px;color:#5b566a;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:280px}
  .ms-popx{border:0;background:none;font-size:18px;color:var(--mu);cursor:pointer;padding:0 10px}
  .ms-dlg form{display:flex;flex-direction:column;gap:10px;min-width:min(420px,86vw)}.ms-dlg h3{margin:0}.ms-dlg label{display:flex;flex-direction:column;gap:4px;font-size:13px}
  .ms-dlg input,.ms-dlg select{font:inherit;padding:7px 9px;border:1px solid var(--ln);border-radius:8px}
  .ms-ppl{max-height:280px;overflow-y:auto;border:1px solid var(--ln);border-radius:10px;padding:4px}
  .ms-pp{display:flex!important;flex-direction:row!important;align-items:center;gap:8px!important;padding:7px 8px;border-radius:8px;cursor:pointer}.ms-pp input{width:16px!important;height:16px;min-width:16px;padding:0!important;margin:0;flex:none;accent-color:var(--ac)}.ms-pp b{font-weight:600}.ms-pp:hover{background:#f6f4fb}.ms-pp small{color:var(--mu)}
  .ms-mem{margin:0;padding-left:18px;line-height:1.8}.ms-q{margin:0;border-left:3px solid #d6cdee;padding:4px 10px;color:#5b566a;font-size:13px;max-height:120px;overflow:auto}
  @media(max-width:900px){.ms{grid-template-columns:240px minmax(0,1fr)}}
  @media(max-width:640px){.ms{grid-template-columns:1fr;height:calc(100vh - 120px)}.ms.has-room .ms-side{display:none}.ms:not(.has-room) .ms-main{display:none}
    .ms-back{display:inline-flex}.ms-rh{padding:8px 10px;flex-wrap:wrap}.ms-in,.ms-hint{padding-right:76px}.ms-msgs{padding:10px}.ms-line{max-width:92%}.ms-pop{right:12px;left:12px;max-width:none}}
`;document.head.appendChild(st);})();
