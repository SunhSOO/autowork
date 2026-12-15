// ==== 기능 탐색 (3.0.0, docs/ux-navigation-spec-2026-12-14.md 1~3단계) ====
// 왼쪽 메뉴·찾기(Ctrl+K)·홈 바로가기·「＋ 새로 쓰기」가 server/features.py의 기능 목록(NAV_FEATURES) 한 벌을 쓴다.
// 이 파일은 다른 화면 함수를 덮어쓰지 않는다. 원래 코드(go·showLanding·applyUser·enterProject·upload·confirmC·wkFromApp)가
// 여기 함수(navAfterGo·navRender·navRemember·navAfterUpload·navAfterConfirm·navAfterSubmit…)를 부른다.
// 메뉴를 고르는 것은 이동만 한다(만들기·제출·AI 실행을 같이 하지 않는다). 권한은 서버가 따로 검사한다 — 여기서 숨기는 것은 안내일 뿐이다.

const NAV={part:'',item:null,wkRoute:'',restoring:false,booted:false,next:null};
const NAV_TAB_FEATURE={home:'status',tasks:'tasks',review:'review',code:'code',records:'records',folder:'folder',docs:'docs',contrib:'contrib',settings:'settings',mine:'mywork'};
const NAV_WK_FEATURE={'nav-todo':'weekly-write','nav-thisweek':'weekly-write','nav-projects':'weekly-write','nav-forms':'forms','nav-users':'users'};
const NAV_BADGE={tasks:'cntTasks',review:'cntReview',docs:'cntDocs',code:'cntCode','agent-tasks':'agNavBadge'};
const NAV_SVG={
  home:'<path d="M3 11 12 4l9 7"/><path d="M5 10v10h14V10"/>',mywork:'<path d="M9 6h11M9 12h11M9 18h11"/><path d="m3.5 6 1 1 2-2M3.5 12l1 1 2-2M3.5 18l1 1 2-2"/>',
  'weekly-write':'<path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>','weekly-history':'<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 17v-3M12 17v-6M15 17v-2"/>',
  'weekly-collect':'<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M12 11v6M9.5 14.5 12 17l2.5-2.5"/>',
  'weekly-summary':'<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13l2 2 4-4"/>',
  projects:'<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M8 13h8"/>',status:'<path d="M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z"/>',
  tasks:'<rect x="3" y="4" width="18" height="17" rx="2"/><path d="M3 9h18M8 2v4M16 2v4"/>',review:'<path d="M9 6h11M9 12h11M9 18h11"/><path d="m3.5 6 1 1 2-2M3.5 12l1 1 2-2M3.5 18l1 1 2-2"/>',
  'wbs-excel':'<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 4v16"/>',code:'<circle cx="6" cy="5" r="2.2"/><circle cx="6" cy="19" r="2.2"/><circle cx="18" cy="8" r="2.2"/><path d="M6 7.2v9.6M18 10.2c0 4-6 3-12 6.6"/>',
  records:'<path d="M3 13l3-8h12l3 8v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M3 13h5l1 3h6l1-3h5"/>',upload:'<path d="M12 16V4M6 10l6-6 6 6"/><path d="M4 20h16"/>',
  folder:'<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',docs:'<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
  'doc-new':'<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M12 11v6M9 14h6"/>',forms:'<path d="M4 4h16v16H4z"/><path d="M8 8h8M8 12h8M8 16h5"/>','form-write':'<path d="M4 4h12v16H4z"/><path d="M7 8h6M7 12h4"/><path d="m14 17 6-6 2 2-6 6h-2z"/>',
  chat:'<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>','agent-tasks':'<rect x="4" y="7" width="16" height="12" rx="2"/><path d="M12 3v4M9 12h.01M15 12h.01M9 16h6"/>',
  'agent-team':'<circle cx="9" cy="8" r="3.2"/><path d="M3 20a6 6 0 0 1 12 0M16 11.5a3 3 0 1 0 0-6M17.5 20a5 5 0 0 0-2-4"/>',account:'<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  'pc-ai':'<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>',users:'<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M18 14a6 6 0 0 1 3.5 6"/>',
  settings:'<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="6" r="2.5"/><circle cx="12" cy="18" r="2.5"/><path d="M7.5 8 11 16M16.5 8 13 16M8.5 6h7"/>',
  contrib:'<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>',manual:'<path d="M4 5a2 2 0 0 1 2-2h12v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5M8 7h6"/>'};
function navIcon(id){return `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${NAV_SVG[id]||NAV_SVG.docs}</svg>`;}

// ---- 기능 목록: 이 사람에게 보이는 것 ----
function navAdmin(){return typeof AUTH!=='object'||!AUTH?.enabled||AUTH?.user?.role==='admin';}
function navNeedsWeekly(f){return f.target.go==='weekly'||['weeklyWrite','weeklySummary','forms'].includes(f.target.do);}
function navLead(){return navAdmin()||AUTH?.user?.role==='ceo';}   // 관리자·대표: 회사 전체를 보는 기능(server/roles.py)
function navFeatures(){const a=navAdmin(),l=navLead(),wk=!!AUTH?.enabled;return NAV_FEATURES.features.filter(f=>(a||!f.admin)&&(l||!f.lead)&&!(l&&f.staff)&&(wk||!navNeedsWeekly(f)));}
function navFeat(id){return navFeatures().find(f=>f.id===id)||null;}
// 찾기 순위(서버 server/features.py score와 같음): 정확 4 → 이름 앞부분 3 → 동의어 2 → 부분 1
function navNorm(s){return String(s||'').toLowerCase().replace(/·/g,' ').split(/\s+/).filter(Boolean).join(' ');}
function navScore(f,q){q=navNorm(q);if(!q)return 0;const l=navNorm(f.label),ks=f.keywords.map(navNorm);
  if(q===l)return 4;if(l.startsWith(q))return 3;if(ks.some(k=>k===q||k.startsWith(q)))return 2;
  const hay=[l,...ks,navNorm(f.desc)].join(' ');return q.split(' ').every(w=>hay.includes(w))?1:0;}
function navFind(q,n=6){return navFeatures().map((f,i)=>[navScore(f,q),i,f]).filter(x=>x[0]).sort((a,b)=>b[0]-a[0]||a[1]-b[1]).slice(0,n).map(x=>x[2]);}

// ---- 최근·즐겨찾기: 이 브라우저에, 서버·사용자별로 따로 (공용 PC의 다른 사람에게 보이지 않게). 권한의 근거로 쓰지 않는다 ----
function navKey(){const u=AUTH?.user;return `ilbom-nav|${location.host}|${u?.id||u?.username||'guest'}`;}
function navStore(){try{const v=JSON.parse(localStorage.getItem(navKey())||'{}');return {projects:[],features:[],favs:[],open:{},...v};}catch(e){return {projects:[],features:[],favs:[],open:{}};}}
function navSave(v){try{localStorage.setItem(navKey(),JSON.stringify(v));}catch(e){}}
function navRemember(kind,val){if(!val)return;const v=navStore(),k=kind==='project'?'projects':'features',max=kind==='project'?5:5;
  v[k]=[val,...v[k].filter(x=>x!==val)].slice(0,max);navSave(v);}
function navToggleFav(id){const v=navStore();if(v.favs.includes(id))v.favs=v.favs.filter(x=>x!==id);else{if(v.favs.length>=6){toast('즐겨찾기는 6개까지예요. 하나를 빼고 넣어 주세요.',true);return false;}v.favs=[...v.favs,id];}
  navSave(v);if($('#landing')?.classList.contains('show'))navHomeDraw();return v.favs.includes(id);}

// ---- 지금 어느 기능을 보고 있나 ----
function navCurrent(){
  if($('#landing')?.classList.contains('show'))return 'home';
  if(typeof TAB==='undefined')return '';
  if(TAB==='weekly'){if(WKVIEW==='nav-reporting')return navAdmin()?'weekly-collect':'weekly-history';if(WKVIEW==='nav-account')return NAV.part==='ai'?'pc-ai':'account';return NAV_WK_FEATURE[WKVIEW]||'weekly-write';}
  if(TAB==='agents')return NAV.part==='teams'?'agent-team':'agent-tasks';
  return NAV_TAB_FEATURE[TAB]||'';
}
function navCurFeature(){const id=navCurrent();return NAV_FEATURES.features.find(f=>f.id===id)||null;}
// 위쪽 프로젝트 단추: 프로젝트 화면이면 그 이름, 회사 공통·전체 화면이면 「프로젝트 고르기」(마지막 프로젝트가 회사 설정의 주인처럼 보이지 않게)
function navProjectLabel(){const f=navCurFeature(),p=$('#proj')?.value;
  const inProj=!$('#landing')?.classList.contains('show')&&p&&(f?.scope==='project'||(typeof TAB!=='undefined'&&TAB==='weekly'&&WKVIEW==='nav-thisweek'));
  return inProj?p:'프로젝트 고르기';}
// 위쪽 제목: 프로젝트 화면은 화면 이름만(프로젝트는 왼쪽 단추에), 나머지는 범위 › 이름
function navCrumb(){
  const id=navCurrent(),f=navCurFeature();
  if(id==='home')return '<strong>홈</strong>';
  if(!f)return `<strong>${esc((typeof TABNAME==='object'&&TABNAME[TAB])||'')}</strong>`;
  if(f.scope==='project')return `<strong>${esc(f.label)}</strong>`;
  const g=NAV_FEATURES.groups.find(x=>x.id===f.group)?.label||'';
  const scope={all:'내 업무 · 전체 프로젝트',company:'회사 공통'}[f.scope]||g;
  return `<span>${esc(scope)}</span><span>›</span><strong>${esc(f.label)}</strong>`;
}

// ---- 왼쪽 메뉴: 홈 + 다섯 묶음 + 맨 아래 설명서. 지금 화면의 묶음은 늘 펼쳐 둔다 ----
function navRevSubHtml(){return '<div class="navsub" id="navRevSub" hidden><button type="button" onclick="revTab(\'wait\')" data-rt="wait">대기<span class="n" id="cntRevWait"></span></button><button type="button" onclick="revTab(\'done\')" data-rt="done">확정됨<span class="n" id="cntRevDone"></span></button></div>';}
function navRender(){
  const box=$('#navMenu');if(!box)return;
  const keep={};['cntTasks','cntReview','cntDocs','cntCode','agNavBadge','cntRevWait','cntRevDone','cntMsg'].forEach(id=>{const el=$('#'+id);if(el)keep[id]=[el.textContent,el.hidden,el.title];});
  const conn=$('#conn')?.innerHTML||'',nb=$('#wkUsers .nb')?.outerHTML||'';
  const list=navFeatures().filter(f=>f.menu!==false),store=navStore();
  const item=f=>`<button type="button" class="nv-it${f.sub?' sub':''}" data-f="${f.id}"${f.id==='users'?' id="wkUsers"':''} title="${esc(f.desc)}">${navIcon(f.id)}<span class="lb">${esc(f.label)}</span>`
    +(NAV_BADGE[f.id]?`<span class="cnt" id="${NAV_BADGE[f.id]}"${f.id==='agent-tasks'?' hidden style="background:var(--ac)"':''}></span>`:'')
    +(f.id==='settings'?`<span class="dotrow" id="conn">${conn}</span>`:'')+(f.id==='users'?nb:'')+'</button>'+(f.id==='review'?navRevSubHtml():'');
  let h='';
  for(const g of NAV_FEATURES.groups){
    const fs=list.filter(f=>f.group===g.id);if(!fs.length)continue;
    if(g.id==='home'){h+=fs.map(item).join('');continue;}
    const open=!!store.open[g.id];
    h+=`<div class="nv-g${open?' open':''}" data-g="${g.id}"><button type="button" class="nv-gh" data-g="${g.id}" aria-expanded="${open}"><span class="lb">${esc(g.label)}</span><i aria-hidden="true">›</i></button><div class="nv-gb"${open?'':' hidden'}>${fs.map(item).join('')}</div></div>`;
  }
  const help=list.filter(f=>f.group==='help');if(help.length)h+='<div class="nv-sep"></div>'+help.map(item).join('');
  box.innerHTML=h;
  Object.entries(keep).forEach(([id,[t,hid,ti]])=>{const el=$('#'+id);if(el){el.textContent=t;el.hidden=hid;if(ti)el.title=ti;}});
  const u=AUTH?.user,me=$('#meBtn');if(me){me.textContent=u?(u.name||'?').slice(0,1):'';me.hidden=!u;me.title=u?`${u.name} · 내 정보`:'';}
  navMark();
}
function navGroupSet(g,open){g.classList.toggle('open',open);g.querySelector('.nv-gh')?.setAttribute('aria-expanded',String(open));const b=g.querySelector('.nv-gb');if(b)b.hidden=!open;}
// 지금 화면 강조(색만이 아니라 굵기·왼쪽 선·aria-current)와 그 묶음 펼치기. 다른 묶음은 사람이 펼쳐 둔 그대로.
function navMark(){
  const cur=navCurrent(),f=navCurFeature(),store=navStore();
  document.querySelectorAll('#navMenu .nv-it').forEach(b=>{const on=b.dataset.f===cur;b.classList.toggle('on',on);if(on)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
  document.querySelectorAll('#navMenu .nv-g').forEach(g=>{const active=f?.group===g.dataset.g,h=g.querySelector('.nv-gh');
    g.classList.toggle('cur',active);navGroupSet(g,active||!!store.open[g.dataset.g]);
    if(active){h.setAttribute('aria-disabled','true');h.title='지금 보고 있는 묶음이라 펼쳐 둬요';}else{h.removeAttribute('aria-disabled');h.title='';}});
  if(typeof appSwLabel==='function')appSwLabel();
}
document.addEventListener('click',e=>{
  const gh=e.target.closest?.('#navMenu .nv-gh');
  if(gh){if(gh.getAttribute('aria-disabled')==='true')return;const g=gh.closest('.nv-g'),open=!g.classList.contains('open');navGroupSet(g,open);const v=navStore();v.open[g.dataset.g]=open;navSave(v);return;}
  const it=e.target.closest?.('#navMenu .nv-it');if(it&&!e.target.closest('.navsub'))navOpen(it.dataset.f);
});

// ---- 기능 열기: 메뉴·찾기·홈 바로가기·새로 쓰기가 모두 여기로 ----
function navInProject(){return !!$('#proj')?.value&&!$('#landing')?.classList.contains('show');}
const NAV_PURPOSE={upload:'자료를 올릴 프로젝트를 고르세요','doc-new':'문서를 만들 프로젝트를 고르세요','form-write':'양식에 맞춰 쓸 프로젝트를 고르세요',tasks:'일정과 업무를 볼 프로젝트를 고르세요',
  status:'현황을 볼 프로젝트를 고르세요',review:'변경 검토를 볼 프로젝트를 고르세요',records:'메일·회의 기록을 볼 프로젝트를 고르세요',folder:'파일 보관함을 볼 프로젝트를 고르세요',docs:'문서를 볼 프로젝트를 고르세요'};
function navPurpose(f){return NAV_PURPOSE[f.id]||`「${f.label}」을 열 프로젝트를 고르세요`;}
async function navOpen(id,o={}){
  const f=navFeat(id);if(!f){toast('이 기능은 지금 쓸 수 없어요(권한이 없거나 주간보고가 연결되지 않았어요).',true);return false;}
  navRemember('feature',id);NAV.item=null;
  const t=f.target;NAV.part=t.part||'';
  if(f.scope==='project'&&!navInProject()){
    const p=await navPickProject(navPurpose(f));if(!p)return false;   // 취소하면 지금 화면 그대로
    if(await enterProject(p,false)===false)return false;
  }
  // 회사 연결 설정은 회사 공통이지만 화면 자료를 프로젝트와 함께 읽는다 → 고른 게 없으면 최근(없으면 첫) 프로젝트로 조용히
  if(f.scope==='company'&&t.go&&!FREE_TABS.has(t.go)&&!$('#proj').value){const ps=await navProjects(),r=navStore().projects.find(n=>ps.some(p=>p.name===n))||ps[0]?.name;
    if(!r){toast('프로젝트를 먼저 하나 만들어 주세요.',true);return false;}if(await enterProject(r,false)===false)return false;}
  if(t.do)return NAV_DO[t.do](f,o);
  if(t.go==='weekly'){openWeekly(t.wk);if(t.part==='ai')navWeeklyPart('내 AI 연결');return true;}
  go(t.go);if(t.go==='agents')navAgentsPart(t.part);return true;
}
// go()가 프로젝트가 필요한 화면인데 고른 게 없을 때(현황 숫자 칸·다른 화면의 링크 등)
async function navNeedProject(t,wk){
  const fid=NAV_TAB_FEATURE[t],f=fid&&NAV_FEATURES.features.find(x=>x.id===fid);
  const p=await navPickProject(f?navPurpose(f):'프로젝트를 고르세요');if(!p)return;
  if(await enterProject(p,false)!==false)go(t,wk);
}
const NAV_DO={
  home:()=>showLanding(),
  weeklyWrite:()=>wkHome(),
  weeklySummary:async()=>{const name=$('#proj').value,id=await wkProjectFor(name);
    if(!id){toast(WKWHY==='fail'?'주간보고 목록을 불러오지 못했어요. 잠시 뒤 다시 해 주세요.':`「${name}」와 이어진 주간보고 프로젝트가 없어요.`,true);return false;}
    $('#landing').classList.remove('show');WKDEEP=true;go('weekly','nav-projects');wkNone(false);wkGo('#/project/'+id+'/review');return true;},
  projectPick:()=>navSwitchProject(),
  upload:()=>{go('upload');setTimeout(()=>{const d=$('#drop');if(d){d.scrollIntoView({block:'center'});d.tabIndex=0;d.focus();}},0);return true;},
  docNew:()=>{try{localStorage.setItem('gailab-pf-open','1');}catch(e){}go('docs');navWaitFor(()=>document.querySelector('#main details.pf'),el=>{el.open=true;el.scrollIntoView({block:'start'});el.querySelector('summary')?.focus();});return true;},
  formWrite:()=>{go('docs');if(typeof fwOpen==='function')setTimeout(()=>fwOpen(),0);return true;},
  wbsExcel:()=>{go('tasks');if(typeof openWbs==='function')openWbs();return true;},
  forms:()=>{if(typeof pfRoleDefault==='function')pfRoleDefault();openWeekly('nav-forms');return true;},
  chat:()=>navChat(),
  manual:()=>openManual(),
};
function navChat(text){
  if($('#landing')?.classList.contains('show')){HOMECHAT=true;homeDock();if(typeof CXEXP!=='undefined'){CXEXP=true;cxMini?.();}}
  else openChat();
  setTimeout(()=>{const b=$('#chatQ');if(!b)return;if(text){b.value=text;b.dispatchEvent(new Event('input',{bubbles:true}));}b.focus();},60);return true;
}
// 어떤 요소가 그려질 때까지 기다렸다가(최대 3초) 한 번 한다. 고정된 시간 뒤 DOM을 찾지 않으려고 쓴다.
function navWaitFor(find,then,ms=3000){const t0=Date.now();const tick=()=>{const el=find();if(el)return then(el);if(Date.now()-t0<ms)requestAnimationFrame(tick);};tick();}
function navAgentsPart(part){navWaitFor(()=>part==='teams'?document.querySelector('#agMain .ag-teams, #agMain .ag-sec'):document.querySelector('#agTasks'),el=>el.scrollIntoView({block:'start'}));}
function navWeeklyPart(title){navWaitFor(()=>[...(WKM?.root?.querySelectorAll('h2')||[])].find(h=>h.textContent.trim()===title),h=>{h.scrollIntoView({block:'start'});h.tabIndex=-1;h.focus({preventScroll:true});},5000);}

// ---- 프로젝트 고르기 창: 목적을 적고, 최근 프로젝트를 먼저. 취소하면 null(지금 화면·입력 그대로) ----
async function navProjects(){
  if(typeof LAND==='object'&&LAND.loaded&&LAND.list.length)return LAND.list;
  try{const r=await fetch('/automation/api/projects');const j=await r.json();if(Array.isArray(j.projects))return j.projects;}catch(e){}
  return (typeof S==='object'&&S?.projects)||[];
}
function navPickProject(purpose,opt={}){
  return new Promise(async resolve=>{
    const opener=document.activeElement,list=(await navProjects()).filter(p=>p.status!=='deleted');
    if(!opt.create&&list.length===1)return resolve(list[0].name);   // 하나뿐이면 묻지 않는다
    let d=$('#navPj');if(!d){d=document.createElement('dialog');d.id='navPj';d.className='navdlg';d.setAttribute('aria-labelledby','navPjT');document.body.appendChild(d);}
    const rec=navStore().projects.filter(n=>list.some(p=>p.name===n)),cur=$('#proj')?.value;
    const ordered=[...rec.map(n=>list.find(p=>p.name===n)),...list.filter(p=>!rec.includes(p.name))];
    d.innerHTML=`<h3 id="navPjT">${esc(purpose||'프로젝트 고르기')}</h3><input id="navPjQ" type="search" placeholder="프로젝트 이름으로 찾기" autocomplete="off" aria-label="프로젝트 이름으로 찾기">
      <div class="lst" id="navPjL"></div><div class="acts">${opt.create&&!(typeof LAND==='object'&&LAND.readonly)?'<button type="button" class="btn" data-act="new">＋ 새 프로젝트</button>':''}<span class="sp"></span><button type="button" class="btn" data-act="cancel">취소</button></div>`;
    const draw=q=>{q=(q||'').trim().toLowerCase();const shown=ordered.filter(p=>!q||(p.name+' '+(p.title||'')).toLowerCase().includes(q));
      $('#navPjL').innerHTML=shown.map(p=>`<button type="button" data-v="${esc(p.name)}" class="${p.name===cur?'on':''}"><b>${esc(p.name)}</b><small>${p.name===cur?'지금 프로젝트':rec.includes(p.name)?'최근':''}${p.status&&p.status!=='active'&&typeof PST==='object'&&PST[p.status]?' · '+PST[p.status]:''}</small></button>`).join('')
        ||`<div class="muted" style="padding:12px">${list.length?'맞는 프로젝트가 없어요.':'아직 프로젝트가 없어요. 「＋ 새 프로젝트」로 만들어 주세요.'}</div>`;};
    let done=false;const finish=v=>{if(done)return;done=true;if(d.open)d.close();if(v===null&&opener?.focus)opener.focus();resolve(v);};
    d.onclose=()=>finish(null);
    d.onclick=e=>{const b=e.target.closest('button');if(!b)return;if(b.dataset.v!=null)return finish(b.dataset.v);
      if(b.dataset.act==='new'){finish(null);showLanding();if(typeof landingCreate==='function')landingCreate();}else if(b.dataset.act==='cancel')finish(null);};
    draw('');$('#navPjQ').oninput=e=>draw(e.target.value);
    $('#navPjQ').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();$('#navPjL button')?.click();}else if(e.key==='ArrowDown'){e.preventDefault();$('#navPjL button')?.focus();}};
    $('#navPjL').onkeydown=e=>{const bs=[...$('#navPjL').querySelectorAll('button')],i=bs.indexOf(document.activeElement);
      if(e.key==='ArrowDown'&&i>=0){e.preventDefault();bs[Math.min(i+1,bs.length-1)].focus();}else if(e.key==='ArrowUp'&&i>=0){e.preventDefault();(i?bs[i-1]:$('#navPjQ')).focus();}};
    d.showModal();$('#navPjQ').focus();
  });
}
// 위쪽 「프로젝트 ▾」: 프로젝트 화면이면 같은 화면을 새 프로젝트로, 회사 공통·내 업무 화면이면 화면은 그대로 두고 프로젝트만 바꾼다(5.2-5)
async function navSwitchProject(){
  const p=await navPickProject('들어갈 프로젝트를 고르세요',{create:true});if(!p)return;
  if($('#landing')?.classList.contains('show'))return enterProject(p);
  if(TAB==='weekly'&&WKVIEW==='nav-thisweek'){if(await enterProject(p,false)!==false)wkNav('nav-thisweek');navAfterGo();return;}
  const f=navCurFeature();
  if(f?.scope==='project'&&!FREE_TABS.has(TAB))return enterProject(p,TAB);
  if(await enterProject(p,false)!==false){navAfterGo();toast(`프로젝트를 「${p}」로 바꿨어요. 프로젝트 화면은 왼쪽 메뉴 「프로젝트」에서 열어요.`);}
}

// ---- 이동 뒤: 메뉴 강조·위쪽 제목·브라우저 주소(뒤로 가기·새로고침·링크) ----
function navAfterGo(){
  navNextClear();navMark();
  if($('#tcrumb'))$('#tcrumb').innerHTML=navCrumb();
  const f=navCurFeature();document.title=(f&&f.id!=='home'?f.label+' · ':'')+'일봄 · 지아이랩';
  navUrlSync();
}
function navAfterWeekly(route){NAV.wkRoute=route||'';navMark();navUrlSync(true);}   // 주간보고 안에서 옮기면 주소만 바꿔 둔다(새로고침·링크로 같은 주차가 열리게)
function navState(){
  if($('#landing')?.classList.contains('show')||typeof TAB==='undefined')return {};
  const st={s:TAB==='home'?'status':TAB},p=$('#proj')?.value;
  if(p&&(!FREE_TABS.has(TAB)||(TAB==='weekly'&&WKVIEW==='nav-thisweek')))st.p=p;
  if(TAB==='weekly'){st.v=WKVIEW;if(NAV.wkRoute&&!['nav-todo','nav-thisweek'].includes(WKVIEW))st.wk=NAV.wkRoute;}
  if((TAB==='agents'||TAB==='weekly')&&NAV.part)st.part=NAV.part;
  if(NAV.item&&NAV.item.tab===TAB)st.id=NAV.item.id;
  return st;
}
function navUrl(st){const q=new URLSearchParams(st).toString();return '/automation/'+(q?'?'+q:'');}
function navUrlSync(replace){
  if(NAV.restoring||(typeof CX_SOLO!=='undefined'&&CX_SOLO))return;
  const url=navUrl(navState());if(url===location.pathname+location.search){NAV.booted=true;return;}
  history[(replace||!NAV.booted)?'replaceState':'pushState']({ilbom:1},'',url);NAV.booted=true;
}
// 주소에 적힌 화면 열기. 검색어·보고 본문·연결 키는 주소에 넣지 않는다(화면·프로젝트·항목 이름·주차만).
async function navApply(st){
  if(!st.s){showLanding();return true;}
  if(st.p&&(st.p!==$('#proj').value||$('#landing')?.classList.contains('show'))){if(await enterProject(st.p,false)===false){toast(`「${st.p}」 프로젝트를 열 수 없어요(지워졌거나 권한이 없어요).`,true);showLanding();return true;}}
  NAV.part=st.part||'';NAV.item=null;
  if(st.s==='weekly'){
    $('#landing').classList.remove('show');
    if(st.v==='nav-thisweek'||st.v==='nav-todo'||!st.wk||!/^#\/[A-Za-z0-9\/?=&%._-]*$/.test(st.wk)){go('weekly',st.v||'nav-projects');if(NAV.part==='ai')navWeeklyPart('내 AI 연결');return true;}
    WKDEEP=true;go('weekly',st.v||'nav-projects');wkNone(false);NAV.wkRoute=st.wk;
    const ok=await wkGo(st.wk);if(ok===false)history.pushState({ilbom:1},'',navUrl(navState()));   // 안 저장한 보고가 있어 머물렀으면 주소를 되돌린다
    return true;
  }
  if(st.s==='agents'){go('agents');navAgentsPart(NAV.part);return true;}
  const tab=st.s==='status'?'home':st.s;
  if(typeof V!=='object'||!V[tab]){showLanding();return true;}
  go(tab);
  if(st.id&&tab==='tasks')navRevealTask(st.id,{quiet:true});
  if(st.id&&tab==='records')navRevealRecord(st.id,{quiet:true});
  if(st.id&&tab==='messenger'&&typeof msOpenRoom==='function')msOpenRoom(+st.id);
  return true;
}
async function navStart(){
  if(typeof CX_SOLO!=='undefined'&&CX_SOLO)return false;
  const st=Object.fromEntries(new URLSearchParams(location.search));if(!st.s)return false;
  NAV.restoring=true;try{return await navApply(st);}catch(e){return false;}finally{NAV.restoring=false;navUrlSync(true);}
}
addEventListener('popstate',async()=>{
  if(typeof CX_SOLO!=='undefined'&&CX_SOLO)return;if(typeof AUTH!=='object'||(AUTH.enabled&&!AUTH.user))return;
  const st=Object.fromEntries(new URLSearchParams(location.search));
  NAV.restoring=true;try{await navApply(st);}finally{NAV.restoring=false;navMark();}
});

// ---- 찾은 항목을 정확히 열기 ----
function navMiss(text){navNext({kind:'warn',text,primary:['다시 찾기',()=>navSearchOpen()]});}
// 작업: 거르기·완료 숨김·접힌 상위 때문에 안 보이면 풀고, 그 줄로 스크롤·초점. 바꾼 거르기는 「원래대로」로 되돌린다.
function navRevealTask(id,o={}){
  const t=(S?.tasks||[]).find(x=>x.id===id);
  if(!t){if(!o.quiet)navMiss(`작업 ${id}을 찾을 수 없어요. 지워졌거나 번호가 바뀌었을 수 있어요.`);if(TAB!=='tasks')go('tasks');return false;}
  const before={f:WBSF,done:WBSDONE,fold:[...WBSFOLD]};let changed=false;
  if(WBSF!=='all'&&!wbsMatch(t,WBSF)){WBSF='all';changed=true;}
  if(!WBSDONE&&t.status==='done'&&WBSF!=='done'){WBSDONE=true;changed=true;}
  const rows=S.wbs?.rows||[],i=rows.findIndex(r=>r.id===id);let lvl=rows[i]?.level||1;
  for(let j=i-1;j>=0;j--){const r=rows[j];
    if(r.kind==='phase'){if(WBSFOLD.delete(wbsKey(r)))changed=true;break;}
    if((r.level||1)<lvl){if(WBSFOLD.delete(wbsKey(r)))changed=true;lvl=r.level||1;}}
  go('tasks');NAV.item={tab:'tasks',id};navUrlSync(true);
  const tr=document.querySelector(`#main tr[data-id="${CSS.escape(id)}"]`);
  if(tr){tr.scrollIntoView({block:'center'});tr.classList.add('flash','found');tr.tabIndex=-1;tr.focus({preventScroll:true});setTimeout(()=>tr.classList.remove('flash'),1600);}
  if(changed)navNext({kind:'info',text:`작업 ${id}을 보여 주려고 거르기·접기를 바꿨어요.`,more:[['원래 거르기로',()=>{WBSF=before.f;WBSDONE=before.done;WBSFOLD.clear();before.fold.forEach(k=>WBSFOLD.add(k));render();}]]});
  return true;
}
// 기록: 프로젝트·기록 이름으로 그 원문을 고른다. 거르기 때문에 목록에 없으면 거르기를 풀고 알린다.
function navRevealRecord(id,o={}){
  const r=(S?.records||[]).find(x=>x.name===id);
  if(!r){if(!o.quiet)navMiss('그 기록을 찾을 수 없어요. 지워졌거나 볼 수 있는 권한이 바뀌었을 수 있어요.');if(TAB!=='records')go('records');return false;}
  const before={k:RECKIND,q:RECQ,p:RECPER,n:RECPEND},changed=RECKIND!=='all'||!!RECQ.trim()||RECPER!=='all'||RECPEND;
  if(changed){RECKIND='all';RECQ='';RECPER='all';RECPEND=false;}
  REC=id;go('records');NAV.item={tab:'records',id};navUrlSync(true);
  const it=document.querySelector('#main .ritem.on');if(it)it.scrollIntoView({block:'nearest'});
  const det=document.querySelector('#main .rdet');if(det){det.tabIndex=-1;det.focus({preventScroll:true});det.scrollIntoView({block:'nearest'});}
  if(changed)navNext({kind:'info',text:'찾은 기록을 보여 주려고 종류·기간·찾기 거르기를 풀었어요.',more:[['원래 거르기로',()=>{RECKIND=before.k;RECQ=before.q;RECPER=before.p;RECPEND=before.n;render();}]]});
  return true;
}
// 양식: 양식 찾기 화면에서 그 양식 줄을 보여 준다(역할 거르기에 가리면 주간보고 화면이 풀고 알린다 — static/app.js formShow)
function navOpenForm(code){
  $('#landing').classList.remove('show');NAV.part='';const hash='#/forms?code='+encodeURIComponent(code);
  if(TAB==='weekly'&&WKVIEW==='nav-forms'&&WKM)return wkGo(hash);
  WKDEEP=true;go('weekly','nav-forms');wkNone(false);return wkGo(hash);
}

// ---- 찾기 창 (Ctrl+K · 위쪽 「찾기」 · 휴대폰 돋보기): 기능 → 프로젝트·작업·기록·양식, 맨 아래 따로 「AI에게 묻기」 ----
const NS={q:'',feats:[],items:[],rows:[],on:-1,seq:0,state:'idle',t:null,opener:null,picked:false};
const NS_HEAD={feature:'기능',recent:'최근에 쓴 기능',suggest:'자주 쓰는 기능',rproject:'최근 프로젝트',project:'프로젝트',task:'작업',record:'기록',form:'양식'};
const NS_SUGGEST=['weekly-write','upload','tasks','forms','pc-ai','records'];
function navSearchOpen(){
  let d=$('#gsDlg');
  if(!d){d=document.createElement('dialog');d.id='gsDlg';d.className='gsdlg';d.setAttribute('aria-label','찾기');
    d.innerHTML=`<div class="gs-in"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
      <input id="gsQ" type="search" autocomplete="off" placeholder="하려는 일·기능·프로젝트·작업·기록·양식 (예: 엑셀, 회의록, 착수계)" aria-label="찾기" role="combobox" aria-expanded="true" aria-controls="gsList" aria-autocomplete="list">
      <button type="button" class="gs-close" aria-label="닫기">Esc</button></div>
      <div class="gs-list" id="gsList" role="listbox" aria-label="찾은 결과"></div><div class="gs-st" id="gsSt" role="status" aria-live="polite"></div>
      <div class="gs-foot"><span>↑↓ 고르기</span><span>Enter 열기</span><span>Esc 닫기</span><span>☆ 즐겨찾기</span></div>`;
    document.body.appendChild(d);
    const q=$('#gsQ');
    q.addEventListener('input',()=>navSearchInput(q.value));
    q.addEventListener('keydown',navSearchKey);
    d.querySelector('.gs-close').onclick=()=>d.close();
    d.addEventListener('close',()=>{clearTimeout(NS.t);NS.seq++;if(!NS.picked&&NS.opener?.focus)NS.opener.focus();});
    d.addEventListener('click',e=>{if(e.target===d){d.close();return;}
      const s=e.target.closest('.gs-star');if(s){const on=navToggleFav(s.dataset.star);if(on!==false){s.setAttribute('aria-pressed',String(on));s.textContent=on?'★':'☆';s.title=on?'즐겨찾기에서 빼기':'즐겨찾기에 넣기';}return;}
      const r=e.target.closest('.gs-main');if(r)navSearchPick(+r.dataset.i);});
  }
  NS.opener=document.activeElement;NS.picked=false;$('#gsQ').value='';navSearchInput('');
  if(!d.open)d.showModal();$('#gsQ').focus();
}
function navSearchInput(v){
  NS.q=v.trim();NS.seq++;clearTimeout(NS.t);NS.items=[];
  if(!NS.q){NS.state='idle';navSearchRows();return;}
  NS.feats=navFind(NS.q);NS.state='loading';navSearchRows();
  const seq=NS.seq;NS.t=setTimeout(()=>navSearchFetch(seq),180);
}
async function navSearchFetch(seq){
  const q=NS.q;
  try{const r=await fetch('/api/search?'+new URLSearchParams({q,p:navInProject()?$('#proj').value:''}));
    if(seq!==NS.seq)return;   // 검색어가 바뀌었으면 늦게 온 답은 버린다
    if(!r.ok)throw new Error(String(r.status));const j=await r.json();if(seq!==NS.seq)return;
    NS.items=j.items||[];NS.state='done';}
  catch(e){if(seq!==NS.seq)return;NS.state='error';}
  navSearchRows();
}
function navSearchRows(){
  const rows=[];
  if(!NS.q){const st=navStore(),seen=new Set();
    st.features.map(navFeat).filter(Boolean).forEach(f=>{seen.add(f.id);rows.push({kind:'feature',head:'recent',f});});
    NS_SUGGEST.map(navFeat).filter(f=>f&&!seen.has(f.id)).slice(0,6-Math.min(seen.size,3)).forEach(f=>rows.push({kind:'feature',head:'suggest',f}));
    st.projects.slice(0,3).forEach(n=>rows.push({kind:'project',head:'rproject',title:n,sub:'프로젝트',project:n}));}
  else{NS.feats.forEach(f=>rows.push({kind:'feature',head:'feature',f}));NS.items.forEach(x=>rows.push({...x,head:x.kind}));rows.push({kind:'ask',q:NS.q});}
  NS.rows=rows;const n=rows.filter(r=>r.kind!=='ask').length;
  NS.on=n?0:-1;   // 결과가 없으면 아무것도 고르지 않는다 → Enter가 곧바로 AI에게 보내지 않는다
  navSearchDraw();
}
function navSearchDraw(){
  const list=$('#gsList'),st=$('#gsSt');if(!list)return;
  const fav=new Set(navStore().favs);let last='',h='';
  NS.rows.forEach((r,i)=>{
    if(r.kind==='ask'){h+=`<div class="gs-sep" role="presentation"></div>`;}
    else if(r.head!==last){h+=`<div class="gs-h" role="presentation">${NS_HEAD[r.head]||''}</div>`;last=r.head;}
    const on=i===NS.on,id=`gsr${i}`;
    if(r.kind==='feature'){const f=r.f,fv=fav.has(f.id);
      h+=`<div class="gs-row${on?' on':''}" id="${id}" role="option" aria-selected="${on}"><button type="button" class="gs-main" data-i="${i}" tabindex="-1">${navIcon(f.id)}<span><b>${esc(f.label)}</b><small>${esc(f.path)}${f.scope==='project'?' · 프로젝트를 고르면 열려요':''}</small></span></button><button type="button" class="gs-star" data-star="${f.id}" aria-pressed="${fv}" title="${fv?'즐겨찾기에서 빼기':'즐겨찾기에 넣기'}" aria-label="${esc(f.label)} 즐겨찾기">${fv?'★':'☆'}</button></div>`;}
    else if(r.kind==='ask')h+=`<div class="gs-row ask${on?' on':''}" id="${id}" role="option" aria-selected="${on}"><button type="button" class="gs-main" data-i="${i}" tabindex="-1">${navIcon('chat')}<span><b>AI에게 묻기: “${esc(r.q)}”</b><small>대표 에이전트(봄)와의 대화창에서 물어봐요</small></span></button></div>`;
    else h+=`<div class="gs-row${on?' on':''}" id="${id}" role="option" aria-selected="${on}"><button type="button" class="gs-main" data-i="${i}" tabindex="-1">${navIcon({project:'projects',task:'tasks',record:'records',form:'forms'}[r.kind]||'docs')}<span><b>${esc(r.title)}</b><small>${esc(r.sub||'')}</small></span></button></div>`;
  });
  list.innerHTML=h;
  const n=NS.rows.filter(r=>r.kind!=='ask').length;
  st.innerHTML=!NS.q?'':NS.state==='loading'?'프로젝트·작업·기록·양식을 찾는 중이에요…'
    :NS.state==='error'?'프로젝트·작업·기록을 찾지 못했어요(서버에 닿지 않았어요). <button type="button" class="btn sm" id="gsRetry">다시 시도</button>'
    :n?`${n}건 찾았어요.`:'찾은 게 없어요. 다른 말로 찾거나, 아래 「AI에게 묻기」를 골라 물어보세요.';
  $('#gsRetry')?.addEventListener('click',()=>{NS.state='loading';navSearchDraw();navSearchFetch(NS.seq);});
  $('#gsQ')?.setAttribute('aria-activedescendant',NS.on>=0?`gsr${NS.on}`:'');
  document.getElementById(`gsr${NS.on}`)?.scrollIntoView({block:'nearest'});
}
function navSearchKey(e){
  const n=NS.rows.length;
  if(e.key==='Escape'){e.preventDefault();$('#gsDlg').close();return;}   // 검색칸 기본 동작(글자만 지움) 대신 창을 닫는다 — 명세 5.4
  if(e.key==='ArrowDown'&&n){e.preventDefault();NS.on=(NS.on+1)%n;navSearchDraw();}
  else if(e.key==='ArrowUp'&&n){e.preventDefault();NS.on=NS.on<=0?n-1:NS.on-1;navSearchDraw();}
  else if(e.key==='Enter'&&!e.isComposing){e.preventDefault();if(NS.on>=0)navSearchPick(NS.on);else if(NS.q)$('#gsSt').textContent='고른 결과가 없어요. ↓로 「AI에게 묻기」를 고르거나 다른 말로 찾아 주세요.';}
}
function navSearchPick(i){
  const r=NS.rows[i];if(!r)return;NS.picked=true;$('#gsDlg')?.close();
  if(r.kind==='feature')return navOpen(r.f.id);
  if(r.kind==='ask')return navAsk(r.q);
  return navOpenItem(r);
}
async function navOpenItem(x){
  if(x.kind==='form')return navOpenForm(x.code||String(x.title||'').split(' ')[0]);
  if(x.project&&(x.project!==$('#proj').value||!navInProject())){if(await enterProject(x.project,false)===false)return navMiss(`「${x.project}」 프로젝트를 열 수 없어요.`);}
  if(x.kind==='project'){go('home');return;}
  if(x.kind==='task')return navRevealTask(x.id);
  if(x.kind==='record')return navRevealRecord(x.id);
}
function navAsk(q){navChat();setTimeout(()=>{if(typeof chatReady==='function'&&chatReady()&&typeof cxAsk==='function')cxAsk(q);else{const b=$('#chatQ');if(b){b.value=q;b.dispatchEvent(new Event('input',{bubbles:true}));b.focus();}}},80);}
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&!e.altKey&&(e.key==='k'||e.key==='K')){if(typeof CX_SOLO!=='undefined'&&CX_SOLO)return;if($('#auth')?.classList.contains('show'))return;e.preventDefault();navSearchOpen();}},true);

// ---- 다음에 할 일 띠: 서버가 성공을 알려 준 뒤에만. 주요 행동 하나는 채운 단추, 나머지는 보통 단추 ----
function navNext(o){
  let b=$('#navNext');if(!b){b=document.createElement('div');b.id='navNext';b.setAttribute('role','status');document.querySelector('.mainwrap > header.top')?.after(b);}
  if(!b)return;b.className='navnext '+(o.kind||'ok');b.hidden=false;
  b.innerHTML=`<span class="t">${esc(o.text)}</span>${o.primary?`<button type="button" class="btn pri sm" data-i="p">${esc(o.primary[0])}</button>`:''}${(o.more||[]).map((m,i)=>`<button type="button" class="btn sm" data-i="${i}">${esc(m[0])}</button>`).join('')}<button type="button" class="nx-x" data-i="x" aria-label="이 안내 닫기">×</button>`;
  b.onclick=e=>{const i=e.target.closest('button')?.dataset.i;if(i==null)return;navNextClear();if(i==='p')o.primary[1]();else if(i!=='x')o.more[+i][1]();};
}
function navNextClear(){const b=$('#navNext');if(b){b.hidden=true;b.innerHTML='';}}
function navAfterUpload(items){
  const ok=(items||[]).filter(u=>u.ok),bad=(items||[]).filter(u=>u.ok===false);if(!ok.length)return;   // 실패는 목록에 이유와 함께 남는다
  const cands=ok.reduce((n,u)=>n+(u.cands||0),0),one=ok.length===1&&ok[0].src?ok[0].src:'';
  const see=one?['원문 보기',()=>navRevealRecord(one)]:null;
  navNext({text:`자료 ${ok.length}건을 넣었어요 · ${cands?`변경 후보 ${cands}건이 생겼어요`:'새 변경 후보는 없어요'}${bad.length?` · 넣지 못한 자료 ${bad.length}건(아래 목록에 이유)`:''}.`,
    primary:cands?['변경 후보 검토',()=>{REVTAB='wait';go('review');}]:see,more:cands&&see?[see]:[]});
}
function navAfterConfirm(res){
  const tasks=[...new Set(res.flatMap(r=>r.tasks||[]))],docs=[...new Set(res.flatMap(r=>r.stale_docs||[]).map(d=>typeof d==='string'?d:(d.name||JSON.stringify(d))))];
  navNext({text:`변경 ${res.length}건을 확정했어요${tasks.length?` · 작업 ${tasks.length}건의 기한이 바뀌었어요`:''}${docs.length?` · 다시 써야 할 문서 ${docs.length}건`:''}.`,
    primary:tasks.length?['바뀐 업무 보기',()=>navRevealTask(tasks[0])]:(docs.length?['문서 확인',()=>go('docs')]:null),more:tasks.length&&docs.length?[['문서 확인',()=>go('docs')]]:[]});
}
async function navAfterSubmit(d){
  const t=await todayLoad(true),hist=[navAdmin()?'취합·다운로드':'제출 이력',()=>navOpen(navAdmin()?'weekly-collect':'weekly-history')];
  const rest=(t?.weekly||[]).filter(x=>(x.ilbom||x.project)!==d.project&&x.project!==d.name);
  if(!t)return navNext({text:`「${d.name}」 ${d.week} 주 보고를 제출했어요.`,more:[hist]});
  if(rest.length)return navNext({text:`「${d.name}」 보고를 제출했어요. 이번 주 아직 안 낸 보고가 ${rest.length}건 남았어요.`,primary:[`「${rest[0].project}」 보고 쓰기`,()=>wkOpenReport(+rest[0].project_id,rest[0].ilbom||rest[0].project)],more:[hist]});
  navNext({text:`「${d.name}」 보고를 제출했어요. 이번 주 보고를 모두 냈어요.`,primary:hist});
}

// ---- 홈: 바로가기 4개, 최근 프로젝트·즐겨찾기 (오늘 할 일은 automation/chat.js todayMount, 전체 프로젝트 표는 index.html drawList) ----
function navHomeDraw(){
  if(typeof cbHomeDraw==='function')cbHomeDraw();   // 대표 홈 맨 위: 회사 전체 현황(automation/companyboard.js)
  const q=$('#homeQuick');
  if(q){const wn=(typeof TODAY==='object'&&TODAY?.weekly?.length)||0;
    const items=[['weekly-write','주간보고 작성',wn?`이번 주 안 낸 보고 ${wn}건`:'이번 주 내 보고 열기'],['upload','자료 올리기','메일·회의록·통화 기록 넣기'],['doc-new','문서 만들기','양식을 고르고 초안 쓰기'],['chat','AI에게 요청','봄에게 말로 묻고 시키기']].filter(([id])=>navFeat(id));
    q.innerHTML=items.map(([id,t,s])=>`<button type="button" class="hq" data-f="${id}">${navIcon(id)}<b>${esc(t)}</b><small>${esc(s)}</small></button>`).join('');
    q.onclick=e=>{const b=e.target.closest('[data-f]');if(b)navOpen(b.dataset.f);};}
  const r=$('#homeRecent');if(!r)return;
  const st=navStore(),known=(typeof LAND==='object'&&LAND.loaded)?LAND.list.map(p=>p.name):null;
  const projs=st.projects.filter(n=>!known||known.includes(n)).slice(0,5);   // 지운·볼 수 없는 프로젝트는 빼고(열 때 다시 확인한다)
  const favs=st.favs.map(navFeat).filter(Boolean);
  const pj=projs.length?projs.map(n=>`<button type="button" class="hm-p" data-p="${esc(n)}"><b>${esc(n)}</b><span>${typeof pjProg==='function'?pjProg(n):''}</span></button>`).join('')
    :'<p class="muted">프로젝트에 들어가면 여기에 최근 프로젝트가 생겨요.</p>';
  const fv=favs.length?favs.map(f=>`<button type="button" class="hm-f" data-f="${f.id}">${navIcon(f.id)}${esc(f.label)}</button>`).join('')
    :'<p class="muted">찾기(Ctrl+K) 결과의 ☆를 누르거나 아래 「즐겨찾기 고르기」로 자주 쓰는 기능을 모아 두세요(6개까지).</p>';
  const all=navFeatures().filter(f=>f.id!=='home'&&f.group!=='help');
  r.innerHTML=`<div class="hm-recent"><section class="hm-box"><h3>최근 프로젝트</h3><div class="hm-ps">${pj}</div></section>
    <section class="hm-box"><h3>즐겨찾기</h3><div class="hm-fs">${fv}</div><details class="hm-edit"><summary>즐겨찾기 고르기</summary><div class="hm-all">${all.map(f=>`<label class="tk"><input type="checkbox" data-fav="${f.id}" ${st.favs.includes(f.id)?'checked':''}> ${esc(f.label)}</label>`).join('')}</div></details></section></div>`;
  r.onclick=e=>{const p=e.target.closest('[data-p]');if(p)return enterProject(p.dataset.p);const f=e.target.closest('.hm-f');if(f)navOpen(f.dataset.f);};
  r.onchange=e=>{const c=e.target.closest('[data-fav]');if(!c)return;const on=navToggleFav(c.dataset.fav);if(on===false)c.checked=false;};
}

// ---- 내 일정·업무: 홈의 오늘 할 일 집계를 전체 프로젝트 범위로 다시 쓴다(새 편집 화면을 만들지 않고 각 프로젝트의 작업을 연다) ----
V.mine=function(){
  const t=typeof TODAY==='object'?TODAY:null;if(!t)todayLoad(true).then(()=>{if(TAB==='mine')render();});
  const rows=Object.keys(t?.projects||{});
  return `<h2>내 일정·업무</h2><p class="sub">모든 프로젝트에서 내가 맡은 기한 지난 일·이번 주 마감과 이번 주 보고예요. 줄을 누르면 그 프로젝트의 작업으로 가요.</p>
    ${todayHtml(t).replace('id="todayCard"','id="mineCard"')}
    ${rows.length?`<div class="card"><h3 style="margin-top:0">프로젝트별 내 작업</h3><table class="ptable"><thead><tr><th>프로젝트</th><th>진행률</th><th>다음 마감 · 검토 대기</th><th></th></tr></thead><tbody>${rows.map(n=>`<tr><td>${esc(n)}</td><td class="nw">${pjProg(n)}</td><td class="nw">${pjDue(n)}</td><td class="ctl"><button type="button" class="btn sm" data-n="${esc(n)}" onclick="navMineOpen(this.dataset.n)">내 작업 보기</button></td></tr>`).join('')}</tbody></table></div>`:''}`;
};
async function navMineOpen(n){if(await enterProject(n,false)===false)return;WBSF='mine';go('tasks');}

// ---- 모양 (9장): 현재 위치는 색 + 굵기·왼쪽 선, 초점 테두리, 주요 단추 36px(터치 44px), 대화 단추가 마지막 단추를 덮지 않게 ----
(()=>{const st=document.createElement('style');st.textContent=`
  :focus-visible{outline:2px solid var(--ac);outline-offset:2px}
  .btn:not(.sm){min-height:36px}
  #tmode:empty{display:none}
  @media (pointer:coarse){.btn:not(.sm),#navMenu .nv-it,#navMenu .nv-gh,.hq,.gs-main{min-height:44px}.btn.sm{min-height:36px}}
  #main{padding-bottom:120px}
  #nav .hidden-sel,#nav .nav-lbl{display:none}
  .nv{display:flex;flex-direction:column;margin:4px 0 0}
  #navMenu .nv-it.on{background:var(--ac-bg);color:var(--ac);font-weight:700;box-shadow:inset 3px 0 0 var(--ac)}
  #navMenu .nv-gh{justify-content:space-between;font-size:12px;font-weight:700;color:var(--mu);padding:9px 9px 5px;margin-top:4px;letter-spacing:.2px}
  #navMenu .nv-gh i{font-style:normal;transition:transform .15s;color:#a29eb0}#navMenu .nv-g.open>.nv-gh i{transform:rotate(90deg)}
  #navMenu .nv-g.cur>.nv-gh{color:var(--tx)}#navMenu .nv-gh[aria-disabled=true]{cursor:default}#navMenu .nv-gh[aria-disabled=true] i{opacity:.35}
  #navMenu .nv-gb[hidden]{display:none}#navMenu .nv-it.sub{font-size:13px;font-weight:500;padding-left:39px}#navMenu .nv-it.sub .ic{display:none}
  #navMenu .nv-sep{border-top:1px solid var(--ln);margin:10px 4px 6px}
  .top .search{cursor:pointer;font:inherit;font-size:12.5px;color:var(--mu);gap:8px;min-width:150px;justify-content:flex-start}
  .top .search:hover{border-color:var(--ac);color:var(--tx)}.top .search kbd{margin-left:auto;font:inherit;font-size:11px;border:1px solid var(--ln);border-radius:4px;padding:0 5px;color:#8c889a}
  .me-btn{width:32px;height:32px;border-radius:50%;border:0;background:var(--ac);color:#fff;font-weight:700;cursor:pointer;flex:none}.me-btn[hidden]{display:none}
  .appsw{max-width:min(320px,30vw)}.appsw span{overflow:hidden;text-overflow:ellipsis}.appsw.off{color:var(--mu);font-weight:600}
  .tcrumb{max-width:min(320px,26vw)}.tcrumb strong{overflow:hidden;text-overflow:ellipsis}
  @media(max-width:1280px){.top .search{min-width:0}.top .search .gs-t{display:none}}
  @media(max-width:860px){.top .search{display:flex!important;width:40px;height:40px;padding:0;justify-content:center;min-width:0}.top .search kbd,.top .search .gs-t{display:none}
    .me-btn{display:none}.top{gap:6px}.appsw{max-width:calc(100vw - 150px)}}
  .navnext{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:10px 32px;background:#eaf5ef;color:#1f5a40;border-bottom:1px solid #cfe7da;font-size:13.5px}
  .navnext.info{background:#efecf6;color:#3d3264;border-color:#ddd6ee}.navnext.warn{background:#fff4e5;color:#7a4b00;border-color:#f0d9b5}
  .navnext .t{flex:1;min-width:220px}.navnext .nx-x{border:0;background:none;font-size:20px;width:36px;height:36px;cursor:pointer;color:inherit;border-radius:6px}.navnext[hidden]{display:none}
  @media(max-width:860px){.navnext{padding:10px 16px}}
  tr.found td{background:#f4f1fb}
  .gsdlg,.navdlg{padding:0;border:1px solid var(--ln);border-radius:14px;box-shadow:0 24px 70px #1b163540;color:var(--tx)}
  .gsdlg::backdrop,.navdlg::backdrop{background:#1b163533}
  .gsdlg{width:min(660px,94vw);max-height:min(660px,86vh);margin-top:9vh;display:none;flex-direction:column}.gsdlg[open]{display:flex}
  .gs-in{display:flex;align-items:center;gap:10px;padding:12px 14px 12px 18px;border-bottom:1px solid var(--ln)}.gs-in .ic{width:18px;height:18px;color:var(--mu)}
  .gs-in input{flex:1;border:0;outline:0;font-size:16px;background:none;padding:6px 0;min-width:0}
  .gs-close{border:1px solid var(--ln);background:#fff;border-radius:6px;font-size:11.5px;color:var(--mu);padding:4px 8px;cursor:pointer}
  .gs-list{overflow:auto;flex:1;padding:6px 8px 8px}
  .gs-h{font-size:11.5px;color:var(--mu);font-weight:700;padding:10px 10px 4px}
  .gs-sep{border-top:1px solid var(--ln);margin:8px 4px}
  .gs-row{display:flex;align-items:center;border-radius:8px}.gs-row.on{background:var(--ac-bg)}.gs-row.ask .gs-main b{color:var(--ac)}
  .gs-main{flex:1;display:flex;align-items:center;gap:10px;text-align:left;border:0;background:none;padding:8px 10px;cursor:pointer;font:inherit;color:var(--tx);min-width:0}
  .gs-main span{display:flex;flex-direction:column;min-width:0}.gs-main b{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .gs-main small{color:var(--mu);font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.gs-main .ic{color:var(--ac);flex:none}
  .gs-star{border:0;background:none;width:36px;height:36px;cursor:pointer;color:#a29eb0;font-size:17px;border-radius:6px;flex:none}.gs-star[aria-pressed=true]{color:#c28a00}
  .gs-st{padding:6px 16px 8px;color:var(--mu);font-size:13px;min-height:18px}
  .gs-foot{font-size:11.5px;color:var(--mu);padding:8px 16px;border-top:1px solid var(--ln);display:flex;gap:14px;flex-wrap:wrap}
  .navdlg{width:min(520px,94vw);padding:20px 22px}.navdlg h3{margin:0 0 12px;font-size:16px}
  .navdlg input{width:100%;margin:0 0 10px;padding:9px 12px;border:1px solid var(--ln);border-radius:8px}
  .navdlg .lst{max-height:min(380px,55vh);overflow:auto;display:flex;flex-direction:column;gap:2px}
  .navdlg .lst button{display:flex;justify-content:space-between;gap:10px;align-items:center;text-align:left;border:0;background:none;padding:10px 12px;border-radius:8px;cursor:pointer;font:inherit;color:var(--tx);min-height:40px}
  .navdlg .lst button:hover,.navdlg .lst button:focus{background:var(--row)}.navdlg .lst button.on{background:var(--ac-bg)}.navdlg .lst small{color:var(--mu);font-size:12px;flex:none}
  .navdlg .acts{display:flex;gap:8px;margin-top:14px;align-items:center}.navdlg .acts .sp{flex:1}
  @media(max-width:860px){.gsdlg{margin:0;width:100vw;max-width:100vw;height:100dvh;max-height:100dvh;border-radius:0}.gs-foot{display:none}}
  .home-head h1{font-size:22px}
  .hm-quick{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:0 0 22px}
  .hq{display:flex;flex-direction:column;align-items:flex-start;gap:4px;background:#fff;border:1px solid var(--ln);border-radius:12px;padding:16px 16px 14px;cursor:pointer;text-align:left;font:inherit;color:var(--tx);min-height:100px}
  .hq:hover{border-color:var(--ac);background:#faf9fd}.hq .ic{width:22px;height:22px;color:var(--ac);margin-bottom:6px}.hq b{font-size:15px}.hq small{color:var(--mu);font-size:12.5px;line-height:1.4}
  #homeChatSlot:empty{display:none}
  .hm-recent{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:0 0 26px}
  .hm-box{background:#fff;border:1px solid var(--ln);border-radius:12px;padding:14px 16px}.hm-box h3{margin:0 0 8px;font-size:15px}.hm-box .muted{font-size:12.5px;margin:4px 0}
  .hm-ps{display:flex;flex-direction:column;gap:2px}.hm-p{display:flex;justify-content:space-between;align-items:center;gap:10px;border:0;background:none;text-align:left;padding:8px;border-radius:8px;cursor:pointer;font:inherit;color:var(--tx);min-height:36px}
  .hm-p b{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.hm-p:hover{background:var(--row)}
  .hm-fs{display:flex;flex-wrap:wrap;gap:6px}.hm-f{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--ln);background:#fff;border-radius:999px;padding:6px 12px;cursor:pointer;font:inherit;font-size:13px;color:var(--tx);min-height:34px}
  .hm-f .ic{width:15px;height:15px;color:var(--ac)}.hm-f:hover{border-color:var(--ac)}
  .hm-edit{margin-top:10px}.hm-edit summary{cursor:pointer;font-size:12.5px;color:var(--ac)}.hm-all{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:4px 10px;margin-top:8px;font-size:13px}
  #homeAll{margin-top:8px}#homeAll h2{margin:0;font-size:18px}#landList{overflow-x:auto;max-width:100%}   /* 좁은 화면: 표만 옆으로 밀고 화면 전체는 흔들리지 않게 */
  @media(max-width:860px){.hm-quick{grid-template-columns:repeat(2,minmax(0,1fr))}.hm-recent{grid-template-columns:1fr}.hq{min-height:88px;padding:14px}}
  `;document.head.appendChild(st);})();
navRender();
