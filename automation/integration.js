// 회사 사이트의 로그인·다운로드·PC 연결에 원본 업무 화면을 연결한다.
const companyFetch=window.fetch.bind(window);
window.fetch=(input,options={})=>{
  if(typeof input==='string'){
    if(input.startsWith('/automation/wk/'))input=input.slice('/automation/wk'.length);
    const url=new URL(input,location.href);
    if(url.origin===location.origin){options={...options,headers:new Headers(options.headers||{})};options.headers.set('X-Requested-With','Weeknote');}
  }
  return companyFetch(input,options);
};
// 주간보고는 일봄 왼쪽 메뉴의 하위 메뉴로, 회사 주간보고 화면을 이 안에 띄운다(자체 메뉴는 숨김).
const WK_ROUTE={'nav-projects':'projects','nav-reporting':'reporting','nav-forms':'forms','nav-users':'users','nav-account':'account'};
const WK_VIEW={projects:'nav-projects',project:'nav-projects',summary:'nav-projects',reporting:'nav-reporting',forms:'nav-forms',users:'nav-users',account:'nav-account'};
WKNAME['nav-forms']='양식 찾기';WKNAME['nav-todo']='주간보고 작성·제출';   // 메뉴는 automation/navigation.js가 기능 목록으로 그린다
let WKDEEP=false,WKPROJ=null,WKSYNC=false;
// 주간보고 프로젝트 가운데 이 일봄 프로젝트와 이어진 것(내가 참여 중이고 진행 중)을 찾는다. 없으면 한 번 새로 받아 다시 찾는다.
// 못 찾은 이유를 나눠 알려 준다(docs/ux-navigation-spec-2026-12-14.md 5.2): fail 조회 실패 · none 이어진 보고 프로젝트 없음 · member 참여하지 않음.
// 조회 실패를 참여 권한 부족으로 단정하지 않는다.
let WKWHY='';
async function wkProjectFor(name){
  WKWHY='';if(!name){WKWHY='none';return null;}
  const all=()=>(Array.isArray(WKPROJ)?WKPROJ:[]).filter(x=>(x.ilbom_project||x.name)===name&&x.status==='active');
  const find=()=>all().find(x=>x.is_member);
  try{if(!WKPROJ||!find()){const r=await fetch('/api/projects');if(!r.ok)throw new Error(String(r.status));const j=await r.json();if(!Array.isArray(j))throw new Error('형식');WKPROJ=j;}}
  catch(e){WKWHY='fail';return null}
  const p=find();if(p)return p.id;
  WKWHY=all().length?'member':'none';return null;
}
// 프로젝트 안 「이번 주 보고」에 이어진 주간보고가 없을 때 안내
function wkNone(show,name){
  const box=$('#wkNone');box.hidden=!show;$('#wkHost').hidden=show;if(!show)return;
  if(!name){box.innerHTML=wkTodoHtml();return;}
  const why={fail:['주간보고 목록을 불러오지 못했어요.','잠시 뒤 다시 시도해 주세요. 계속되면 관리자에게 알려 주세요.',`<button class="btn pri" onclick="wkNav('nav-thisweek')">다시 시도</button>`],
    member:[`「${esc(name)}」 주간보고에 내가 참여자로 들어 있지 않아요.`,'관리자에게 이 프로젝트의 주간보고 참여자로 넣어 달라고 하세요.',''],
    none:[`「${esc(name)}」와 이어진 주간보고 프로젝트가 아직 없어요.`,'관리자가 주간보고 프로젝트를 만들면(같은 이름) 여기서 바로 써요.','']}[WKWHY||'none'];
  box.innerHTML=`<h2>이번 주 보고</h2><p>${why[0]}</p><p class="muted">${why[1]}</p><p>${why[2]} <button class="btn${why[2]?'':' pri'}" onclick="navOpen('weekly-write')">이번 주 내 보고 목록</button></p>`;
}
// 프로젝트를 고르지 않고 「이번 주 보고」를 눌렀을 때: 이번 주 아직 안 낸 내 보고를 바로 열 수 있게 보여 준다.
function wkTodoHtml(){   // .wk-todo 단추들은 한 줄씩. 불러오는 중·실패·모두 제출을 나눠 보여 준다
  const t=(typeof TODAY==='object'&&TODAY)||null,ws=t?.weekly||[];
  const hist=`<button class="btn" onclick="navOpen(navAdmin()?'weekly-collect':'weekly-history')">${navAdmin()?'취합·다운로드':'제출 이력'}</button>`;
  if(!t)return typeof TODAY_ERR!=='undefined'&&TODAY_ERR
    ?`<h2>주간보고 작성·제출</h2><p>이번 주 보고 목록을 불러오지 못했어요.</p><p><button class="btn pri" onclick="todayLoad(true).then(()=>wkNone(true,''))">다시 시도</button> <button class="btn" onclick="go('weekly','nav-projects')">주간보고 프로젝트 목록</button></p>`
    :`<h2>주간보고 작성·제출</h2><p class="muted">이번 주 보고를 불러오는 중이에요.</p>`;
  return `<h2>주간보고 작성·제출</h2>${ws.length?`<p>이번 주 아직 제출하지 않은 내 보고예요. 누르면 바로 써요.</p><div class="wk-todo">${ws.map(x=>`<button class="btn" onclick="wkOpenReport(${+x.project_id},${JSON.stringify(x.ilbom||x.project).replace(/"/g,'&quot;')})">${esc(x.project)} <small class="muted">· ${esc(x.state)}</small></button>`).join('')}</div>`
    :`<p><b>이번 주 보고를 모두 제출했어요.</b> 참여한 주간보고 프로젝트가 없어도 여기에 아무것도 없어요.</p>`}<p>${hist} <button class="btn" onclick="go('weekly','nav-projects')">주간보고 프로젝트 목록</button></p>`;
}
// 주간보고 바로 쓰기: 주간보고 프로젝트 번호로 이번 주 내 보고를 연다. 이어진 일봄 프로젝트가 있으면 그 프로젝트의 「이번 주 보고」로(왼쪽 메뉴도 그 프로젝트로).
async function wkOpenReport(id,ilbom){
  const known=[...$('#proj').options].map(o=>o.value).concat(((typeof LAND==='object'&&LAND.list)||[]).map(p=>p.name));   // 첫 화면에서는 왼쪽 선택이 비어 있어 처음 화면 목록도 본다
  if(ilbom&&known.includes(ilbom)&&await enterProject(ilbom)!==false){go('weekly','nav-thisweek');return;}
  $('#landing').classList.remove('show');WKDEEP=true;go('weekly','nav-projects');wkNone(false);wkGo('#/project/'+id+'/report');
}
// 「주간보고 작성·제출」: 이번 주 쓸 보고가 하나면 그 보고로 바로, 여럿이면 상태·프로젝트별 목록, 모두 냈으면 「제출 완료」와 이력. 새 보고를 저절로 만들지 않는다.
async function wkHome(){
  const t=await todayLoad(true),ws=t?.weekly||[];
  if(ws.length===1)return wkOpenReport(+ws[0].project_id,ws[0].ilbom||ws[0].project);
  openWeekly('nav-todo');
}
const WK_HASH={'nav-projects':'#/projects','nav-reporting':'#/reporting','nav-forms':'#/forms','nav-users':'#/users','nav-account':'#/account'};
wkNav=function(action){
  if(WKDEEP){WKDEEP=false;return;}
  if(action==='nav-todo'){wkNone(true,'');if(!TODAY)todayLoad(true).then(()=>{if(TAB==='weekly'&&WKVIEW==='nav-todo')wkNone(true,'');});return;}
  if(action==='nav-thisweek'){
    const name=$('#proj').value;
    wkProjectFor(name).then(id=>{
      if(TAB!=='weekly'||WKVIEW!=='nav-thisweek'||$('#proj').value!==name)return;
      if(!id)return wkNone(true,name);
      wkNone(false);wkGo('#/project/'+id+'/report');
    });return;
  }
  wkNone(false);wkAction(action,WK_HASH[action]||'#/projects');
};
// 주간보고 화면 안에서 이동하면(예: 내 정보 입력 단추) 바깥 메뉴 강조와 제목을 맞추고, 보고를 쓰는 프로젝트를 왼쪽 프로젝트 선택에도 보여 준다.
function wkOnView(d){
  let action=WK_VIEW[d.weeknoteView];if(!action||TAB!=='weekly')return;
  const want=d.ilbom;
  if(want&&$('#proj').value!==want&&[...$('#proj').options].some(o=>o.value===want)){WKSYNC=true;$('#proj').value=want;$('#proj').dispatchEvent(new Event('change'));WKSYNC=false;}
  if(action==='nav-projects'&&d.weeknoteView==='project'&&WKVIEW==='nav-thisweek'&&want&&want===$('#proj').value)action='nav-thisweek';
  WKVIEW=action;setTop();if(typeof navAfterWeekly==='function')navAfterWeekly(d.route||'');   // 메뉴 강조·주소(뒤로 가기)를 주간보고 안 화면에 맞춘다
}
// 보고 화면의 「일봄 대화창에서 쓰기」: 그 프로젝트로 새 대화를 열고 요청을 넣어 둔다(보내기는 사람이).
function wkOnChat(w){
  const has=[...$('#proj').options].some(o=>o.value===w.project);
  if(typeof newChat==='function')newChat();CHAT.proj=has?w.project:'';openChat();
  const q=`「${w.name}」 ${w.week} 시작 주 내 주간보고 초안을 써 줘. 지난주 내 보고의 다음 주 계획, 이번 주 일봄 작업 변경과 들어온 기록을 근거로 쓰고, 근거 없는 일은 넣지 마. 제출은 하지 말고 임시 저장만 해 줘.`;
  setTimeout(()=>{const box=$('#chatQ');if(box){box.value=q;box.dispatchEvent(new Event('input',{bubbles:true}));box.focus();}},60);
}
wkFromApp=function(d){
  if(!d||typeof d!=='object')return;
  if(d.weeknoteView)return wkOnView(d);
  if(d.weeknoteChat)return wkOnChat(d.weeknoteChat);
  if(d.weeknoteFormWrite)return pfWrite(String(d.weeknoteFormWrite.code||''),String(d.weeknoteFormWrite.title||''));
  if(d.weeknoteSubmitted&&typeof navAfterSubmit==='function')return navAfterSubmit(d.weeknoteSubmitted);   // 제출 성공 뒤에만 온다
};
// 「이번 주 보고」를 보는 중에 왼쪽 프로젝트를 바꾸면 그 프로젝트의 보고로 옮긴다
$('#proj').addEventListener('change',()=>{if(!WKSYNC&&TAB==='weekly'&&WKVIEW==='nav-thisweek')wkNav('nav-thisweek');});
// 주간보고 주소(#/project/7/report 등)로 들어오면 그 화면을 주간보고 메뉴 안에 바로 연다.
// ?s=가 있으면 3.0.0의 화면 주소다 → navigation.js navStart가 화면·주간보고 위치를 함께 되살린다(여기서는 옛 ?wk= 링크만)
const WK_START=new URLSearchParams(location.search).has('s')?null:new URLSearchParams(location.search).get('wk');
const companyStartApp=startApp;
startApp=async function(){
  if(WK_START&&/^#\/[A-Za-z0-9\/?=&%._-]*$/.test(WK_START)){
    history.replaceState(null,'','/automation/');
    const view=(WK_START.match(/^#\/([a-z]+)/)||[])[1]||'projects';
    $('#landing').classList.remove('show');WKDEEP=true;go('weekly',WK_VIEW[view]||'nav-projects');wkMount(WK_START);return;
  }
  return companyStartApp();
};
const companyApplyUser=applyUser;
applyUser=function(){companyApplyUser();ADM.token=AUTH.user?.role==='admin'?'company-admin-session':'';};
admLock=function(){ADM.data=null;ADM.token=AUTH.user?.role==='admin'?'company-admin-session':'';render();};
const companyAiView=V.ai;
if(companyAiView)V.ai=function(){return '<p><a href="/automation/download-eval-helper" download>평가 로그 작성 도우미 다운로드</a></p>'+companyAiView();};
const companySettings=V.settings;
V.settings=function(){
  if(AUTH.user?.role!=='admin')return '<div class="card"><h2>연결 설정</h2><p>회사 공유 연결은 관리자가 설정해요.</p><p><a href="#" onclick="go(\'weekly\',\'nav-account\');return false">내 정보 · AI 연결</a></p></div>';
  const box=document.createElement('div');box.innerHTML=companySettings();
  const weekly=box.querySelector('#wkUrl')?.closest('.card');weekly?.remove();
  const adminCard=box.querySelector('#adIds')?.closest('.card');
  if(adminCard){
    adminCard.innerHTML=`<h3>팀 기여도 · GitHub 계정 연결</h3><p>회사 사이트의 관리자 계정으로 관리해요. 이름과 GitHub 아이디를 한 줄에 한 명씩 입력하세요.</p><textarea id="adIds" rows="5" style="width:100%">${esc(SET.admin.ids||'')}</textarea><button class="btn pri" onclick="saveAdmin()">저장</button>`;
  }
  const provider=box.querySelector('#aProv');
  if(provider){
    [...provider.options].filter(o=>['auto','claude-code'].includes(o.value)).forEach(o=>o.remove());
    const card=provider.closest('.card');
    card.querySelectorAll('p.help').forEach(p=>{if(p.textContent.includes('Claude Code'))p.textContent='자동 분류·요약에는 회사 API 연결 또는 규칙을 사용해요. 개인 AI와 대화하려면 오른쪽 아래 대화창을 이용하세요.';});
    const grid=provider.closest('.grid-f');[...grid.children].slice(2).forEach(n=>n.remove());
  }
  box.querySelectorAll('button[onclick*="kInstall"]').forEach(n=>n.remove());
  const sub=box.querySelector('.sub');if(sub)sub.textContent='회사 공유 연결이에요. 저장한 비밀번호와 API 키는 서버에 보관하며 화면에 원문을 표시하지 않아요.';
  return box.innerHTML;
};
saveAdmin=function(){setAct('admin','/automation/api/settings/admin',{ids:$('#adIds').value});};
driveLogin=async function(){
  try{
    const f=$('#dCred')?.files?.[0];
    await api('/automation/api/settings/drive',{folder:$('#dFolder').value,shared:$('#dShared').checked,credentials:f?b64(await f.arrayBuffer()):null});
    const response=await fetch('/api/automation/drive-connector',{method:'POST'});
    if(!response.ok)throw new Error((await response.json()).detail||'연결 프로그램을 만들지 못했어요.');
    const url=URL.createObjectURL(await response.blob()),a=document.createElement('a');a.href=url;a.download='Gailab-Google-Connect.exe';a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
    toast('다운로드한 구글 연결 프로그램을 실행하고 Google 로그인에 동의하세요. 완료 후 화면을 새로고침하세요.');
  }catch(e){toast(e.message,true);}
};
chatSetupHtml=function(){
  if(chatReady())return '';
  return '<div class="card"><b>내 PC의 AI 연결이 필요해요.</b><p>내 정보에서 최신 연결 프로그램을 설치하고 대표 에이전트가 쓰는 AI(기본 Claude Code)에 로그인하세요. 대화는 본인 PC의 AI가 처리해요.</p><a href="#" onclick="openWeekly(\'nav-account\');return false">내 정보 · AI 연결</a></div>';
};
async function companyPickFiles(mode){
  const input=document.createElement('input');input.type='file';
  input.accept=mode==='model'?'.pt,.pth,.onnx,.pkl,.joblib,.h5,.keras,.safetensors,.bin,.gguf,.pb,.tflite,.ckpt,.model':'.jsonl,.ndjson,.json,.csv';
  if(mode==='logdir'){input.webkitdirectory=true;input.multiple=true;}
  const selected=await new Promise(resolve=>{input.onchange=()=>resolve([...input.files]);input.oncancel=()=>resolve([]);input.click();});
  if(!selected.length)return {path:'',name:''};
  if(selected.reduce((n,f)=>n+f.size,0)>100*1024*1024)throw new Error('한 번에 100MB 이하의 파일을 선택하세요.');
  const files=[];
  for(const f of selected){
    const bytes=new Uint8Array(await f.arrayBuffer());let binary='';
    for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
    files.push({name:f.webkitRelativePath||f.name,content:btoa(binary)});
  }
  return companyApi('/automation/api/ai/upload',{files});
}
const companyApi=api;
api=async function(path,body){
  if(path.endsWith('/api/ai/pick'))return companyPickFiles(body?.mode||'model');
  const result=await companyApi(path,body);
  if(path.endsWith('/api/open')&&result.files){
    openModal('파일 다운로드','');
    const list=document.createElement('div');
    for(const f of result.files){const row=document.createElement('p'),a=document.createElement('a');a.href=f.url;a.textContent=f.name;a.download='';row.append(a);list.append(row);}
    if(!result.files.length)list.textContent='다운로드할 파일이 없어요.';
    document.querySelector('#mBody').append(list);
  }
  return result;
};

// 일정과 업무의 작업 ⋯ 메뉴 「GitHub 이슈로 만들기」(index.html wbsMenu): 프로젝트에 연결한 GitHub 저장소에 이슈를 만든다 (server/agent_office.py).
// 왼쪽 아래: 로그아웃 단추가 메뉴 단추 모양(너비 100%)을 물려받아 이름이 한 글자씩 꺾이던 것을 막고, AI 표시를 알아보기 쉽게 쓴다.
(()=>{
  const st=document.createElement('style');
  st.textContent='nav .profile .iconbtn{width:auto;flex:none;padding:6px;margin:0}nav .profile .pt b{display:flex;align-items:center;gap:6px;flex-wrap:wrap;white-space:nowrap}'+
    'body.tab-weekly label:has(#today){display:none}'+
    'nav .foot #modeHint{display:flex;align-items:center;gap:6px}nav .foot #modeHint i{width:7px;height:7px;border-radius:50%;background:#b7b3c2;flex:none}nav .foot #modeHint i.on{background:#23724f}';
  document.head.appendChild(st);
  const hint=document.querySelector('#modeHint');
  if(hint)new MutationObserver(()=>{
    const t=hint.textContent;if(!t.startsWith('AI ')||hint.dataset.done===t)return;
    const rule=t==='AI 규칙 기반',name=t.slice(3);
    hint.innerHTML=rule?'<i></i>자료 분석: 규칙으로 (AI 연결 안 됨)':`<i class="on"></i>자료 분석: ${esc(name)}`;
    hint.title=rule?'메일·회의록에서 일정 변경 후보를 고를 때 정해진 규칙만 써요. 관리자가 연결 설정 → AI에서 Claude를 연결하면 더 정확해져요.':'메일·회의록에서 일정 변경 후보를 고를 때 이 AI를 써요.';
    hint.dataset.done=hint.textContent;
  }).observe(hint,{childList:true,characterData:true,subtree:true});
})();
async function sendIssue(id){
  if(!await uiConfirm(`${id} 작업을 GitHub 이슈로 만들까요?\n프로젝트에 연결한 GitHub 저장소에 이슈가 생겨요.`))return;
  try{const r=await api("/automation/api/agent-office/issue",{id});toast(r.message);await load();}catch(e){}   // 실패 안내는 api()가 띄운다
}


// ==== 문서 작성 · 표준양식 (docs/ux-improvement.md 2순위 H) ====
(()=>{const st=document.createElement('style');st.textContent=`
  .dsteps{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin:6px 0 2px;font-size:12px}.dsteps i{color:#b7b3c2;font-style:normal}
  .dstep{padding:2px 8px;border-radius:999px;background:#f1f0f4;color:#8a8597}.dstep.done{background:#e6f4ec;color:#23724f}.dstep.next{background:#efeaff;color:var(--ac);font-weight:700}
  details.pf{padding:12px 18px}details.pf>summary{cursor:pointer;font-weight:700;list-style:none}details.pf>summary::-webkit-details-marker{display:none}
  details.pf>summary small{font-weight:400;color:var(--mu);margin-left:8px}.pf .pfbar{display:flex;gap:8px;align-items:center;margin:10px 0 4px;flex-wrap:wrap}
  .pf details.pfs{border-top:1px solid var(--ln);padding:6px 0}.pf details.pfs>summary{cursor:pointer;font-size:13.5px;padding:4px 0}
  .pf .pfr{display:flex;align-items:center;gap:8px;padding:5px 0 5px 14px;font-size:13.5px}.pf .pfr .t{flex:1;min-width:0}
  .pfst{font-size:11.5px;border-radius:999px;padding:1px 8px;background:#f1f0f4;color:#6b6679}.pfst.doing{background:#fff4e5;color:#a86b12}.pfst.done{background:#e6f4ec;color:#23724f}`;document.head.appendChild(st);})();
// 문서마다 단계 막대: 초안 → 한글 양식 → 받기 → 제출본 확정. 다음에 할 단추 하나만 강조한다. 「받기」는 이 PC에서 한글로 연 적이 있으면 끝난 것으로 본다.
function docGot(name){try{return !!localStorage.getItem('gailab-docgot|'+(S?.project||'')+'|'+name);}catch(e){return false;}}
{const od=openDoc;openDoc=function(name,folder){if(!folder){try{localStorage.setItem('gailab-docgot|'+(S?.project||'')+'|'+name,'1');}catch(e){}}const r=od.apply(this,arguments);setTimeout(()=>{if(TAB==='docs')render();},300);return r;};}
docRow=function(d){
  const n=esc(d.name),done=d.hwpx_preset||(d.hwpx?d.preset:'');
  const step=d.submitted?4:(d.hwpx&&docGot(d.name))?3:d.hwpx?2:1;
  const bar=`<div class="dsteps" aria-label="문서 단계">${['초안','한글 양식','받기','제출본 확정'].map((t,i)=>`<span class="dstep ${i<step?'done':''} ${i===step?'next':''}">${i<step?'✓ ':''}${t}</span>`).join('<i>›</i>')}</div>`;
  const pri=k=>({1:'conv',2:'open',3:'submit'})[step]===k?'pri':'';
  return `<div class="doc"><div><a href="#" onclick="viewNote('documents',${jsArg(d.name)});return false"><b>${n}</b></a>
    <span class="st ${d.status}">${DOCST[d.status]||esc(d.status)}</span>${d.stale?' <span class="stale">⚠ 재작성 필요</span>':''}
    <div class="muted" style="font-size:13px">${d.origin==='word'?`Word에서 가져옴: ${esc(d.original||'')}`:d.origin==='ai'?`개인 AI 작성 · ${esc(d.by||'')}`:`기준: ${Object.entries(d.based_on).map(([k,v])=>`${esc(k)} ${md(v)}`).join(', ')||'-'}`}${done?` · 한글 양식 <b>${esc(done)}</b>`:''}${verLink(d.versions)}</div>${bar}${subBadge(d.submitted)}</div>
    <div class="row">${d.hwpx?`<button class="btn sm ${pri('open')}" onclick="openDoc(${jsArg(d.name)})">한글로 열기 (받기)</button><button class="btn sm" onclick="openDoc(${jsArg(d.name)},true)">폴더 열기</button><button class="btn sm ${pri('submit')}" onclick="submitDoc({doc:${jsArg(d.name)}})" title="지금 작업본을 03_제출본에 복사하고 제출 기록을 남겨요">제출본 확정</button>`:''}
    <button class="btn sm ${pri('conv')}" onclick="openPreview('doc',${jsArg(d.name)},${jsArg(d.preset)},${jsArg(d.name)})" title="글 내용은 그대로 두고 한글 양식의 모양(서식)만 입혀요. 표준양식의 칸을 채우려면 「이 양식으로 쓰기」">${d.hwpx?'다시 변환':'한글 서식으로 바꾸기'}</button></div></div>`;
};
// 「이 프로젝트에 필요한 양식」: 우리 역할에 맞는 표준양식과 미작성·작성 중·확정 (server/project_forms.py)
let PF={project:'',data:null,at:0,busy:false,todo:false,all:false};
async function pfLoad(force){
  const p=S?.project;if(!p||PF.busy)return;if(!force&&PF.project===p&&Date.now()-PF.at<30000)return;
  PF.busy=true;try{const r=await fetch('/api/project-forms?project='+encodeURIComponent(p));if(r.ok){PF.data=await r.json();PF.project=p;PF.at=Date.now();}}catch(e){}PF.busy=false;
  if(TAB==='docs')render();
}
function pfHtml(){
  if(!S?.project)return '';
  if(PF.project!==S.project||!PF.data){pfLoad();return '<div class="card pf muted">이 프로젝트에 필요한 양식을 불러오는 중이에요…</div>';}
  const d=PF.data,c=d.count,ST={todo:'미작성',doing:'작성 중',done:'확정'},role=d.role?`우리가 ${d.role==='수주'?'수주처':'발주처'}`:'우리 역할 미정 · 모든 양식';
  const open=(()=>{try{return localStorage.getItem('gailab-pf-open')==='1';}catch(e){return false;}})();
  const list=d.forms.filter(f=>!PF.todo||f.state!=='done');
  // 기본은 지금 단계와 다음 단계만: 지금 단계 = 작성 중·확정 양식이 있는 가장 늦은 단계(없으면 첫 단계). 90·99(수시·공통)는 「모든 단계」에서.
  const order=Object.keys(d.stages).filter(k=>+k<90).sort(), touched=order.filter(k=>d.forms.some(f=>f.stage===k&&f.state!=='todo'));
  const cur=touched.length?touched[touched.length-1]:order[0], nxt=order[order.indexOf(cur)+1];
  const shown=PF.all?null:new Set([cur,nxt].filter(Boolean));
  const groups=Object.entries(d.stages).sort((a,b)=>a[0].localeCompare(b[0])).filter(([k])=>!shown||shown.has(k)).map(([k,name])=>[k,name,list.filter(f=>f.stage===k)]).filter(g=>g[2].length);
  const stageNote=PF.all?`모든 단계 ${d.forms.length}종`:`지금 단계 <b>${esc(cur)} ${esc(d.stages[cur]||'')}</b>${nxt?` · 다음 <b>${esc(nxt)} ${esc(d.stages[nxt]||'')}</b>`:''}`;
  const row=f=>`<div class="pfr"><span class="t"><b>${esc(f.code)}</b> ${esc(f.title)}</span><span class="pfst ${f.state}">${ST[f.state]}</span>${f.file?`<button class="btn sm" onclick="openFile(${jsArg(f.file)})" title="${esc(f.file)}">열기</button>`:''}<button class="btn sm" onclick="pfWrite(${jsArg(f.code)},${jsArg(f.title)})" title="대화창이 이 양식으로 쓰는 요청을 넣어 둬요">이 양식으로 쓰기</button></div>`;
  return `<details class="card pf" ${open?'open':''} ontoggle="try{localStorage.setItem('gailab-pf-open',this.open?'1':'')}catch(e){}"><summary>이 프로젝트에 필요한 양식<small>${esc(role)} · ${d.forms.length}종 · 미작성 ${c.todo} · 작성 중 ${c.doing} · 확정 ${c.done}</small></summary>
    <div class="pfbar"><span style="font-size:13px">${stageNote}</span><label class="tk"><input type="checkbox" ${PF.all?'checked':''} onchange="PF.all=this.checked;render()"> 모든 단계 보기</label><label class="tk"><input type="checkbox" ${PF.todo?'checked':''} onchange="PF.todo=this.checked;render()"> 아직 확정 안 된 것만</label><span class="muted" style="font-size:12.5px">${d.role?'':'처음 화면 ⋯ → 우리 역할을 정하면 그 역할의 양식만 보여요. '}02_작업본에 있으면 작성 중, 03_제출본에 있으면 확정이에요(파일 이름에 양식 번호나 이름이 있을 때).</span></div>
    ${groups.map(([k,name,fs])=>`<details class="pfs" ${fs.some(f=>f.state==='doing')||(!PF.all&&k===cur)?'open':''}><summary><b>${esc(k)} · ${esc(name)}</b> <span class="muted">${fs.length}종 · 확정 ${fs.filter(f=>f.state==='done').length}</span></summary>${fs.map(row).join('')}</details>`).join('')||'<p class="muted">남은 양식이 없어요.</p>'}</details>`;
}
function pfWrite(code,title){
  const project=$('#proj')?.value||'';
  if(typeof newChat==='function')newChat();CHAT.proj=project;openChat();if(typeof cxMode==='function')cxMode('chat');
  const q=`표준양식 ${code} 「${title}」에 맞춰${project?` 「${project}」`:''} 내용으로 써 줘. 일봄 기록·확정된 결정·WBS를 근거로 채우고, 근거 없는 칸은 비워 둔 채 알려 줘. 파일 이름은 「${code}_${title}」로 해 줘.`;
  setTimeout(()=>{const box=$('#chatQ');if(box){box.value=q;box.dispatchEvent(new Event('input',{bubbles:true}));box.focus();}},60);
}
{const base=V.docs;V.docs=function(){
  let h=base();
  h=h.replace(/프로젝트 폴더\(<code>[^<]*<\/code>\)의/,'프로젝트 폴더의');
  const i=h.indexOf('</div></div>');return i<0?pfHtml()+h:h.slice(0,i+12)+pfHtml()+h.slice(i+12);
};}
// 표준양식 메뉴를 열 때: 지금 프로젝트의 우리 역할을 기본 거르기로 (같은 사이트라 주간보고 화면과 같은 저장소를 쓴다)
function pfRoleDefault(){
  const name=$('#proj')?.value;if(!name)return;
  const role=(PF.project===name&&PF.data?.role)||(typeof LAND!=='undefined'?(LAND.list||[]).find(p=>p.name===name)?.role:'')||'';
  if(role){try{localStorage.setItem('gailab-form-role',role);}catch(e){}}
}


// ==== 직원 관리 · 연결 설정 (docs/ux-improvement.md 2순위 I) ====
(()=>{const st=document.createElement('style');st.textContent=`
  #wkUsers .nb{margin-left:auto;background:var(--wa,#c0392b);color:#fff;border-radius:999px;font-size:11px;padding:1px 7px;font-weight:700}
  .setsums{display:flex;flex-wrap:wrap;gap:6px;padding:12px 16px}.setsum{font-size:12.5px;border-radius:999px;padding:3px 10px;background:#f1f0f4;color:#6b6679}.setsum.on{background:#e6f4ec;color:#23724f}
  details.setfold>summary{cursor:pointer;list-style:none;display:flex;align-items:center;justify-content:space-between;gap:10px}details.setfold>summary::-webkit-details-marker{display:none}
  details.setfold>summary h3{margin:0}details.setfold>summary::after{content:'펼치기';font-size:12px;color:var(--mu)}details.setfold[open]>summary::after{content:'접기'}details.setfold[open]>summary{margin-bottom:10px}
  details.sethelp{margin:6px 0}details.sethelp>summary{cursor:pointer;font-size:12.5px;color:var(--ac)}
  .mailoff{border-left:3px solid var(--wa,#c0392b);padding:10px 14px;font-size:13.5px}`;document.head.appendChild(st);})();
// 왼쪽 메뉴 「직원 관리」에 가입 승인 대기 숫자
async function usersBadge(){
  const b=document.querySelector('#nav #wkUsers');if(!b||AUTH?.user?.role!=='admin')return;
  let n=0;try{const r=await fetch('/api/users/pending-count');if(r.ok)n=(await r.json()).count||0;}catch(e){return;}
  let i=b.querySelector('.nb');if(!n){i?.remove();return;}if(!i){i=document.createElement('span');i.className='nb';b.appendChild(i);}i.textContent=n;i.title=`가입 승인 대기 ${n}명`;
}
setInterval(usersBadge,120000);setTimeout(usersBadge,3000);
{const g=go;go=function(...a){const r=g.apply(this,a);if(a[0]==='weekly'&&a[1]==='nav-users')setTimeout(usersBadge,4000);return r;};}
// 연결 설정: 맨 위에 상태 한 줄, 이미 설정한 카드는 접고(펼친 것은 기억), 긴 설명은 「도움말」 안에
const SETOPEN={};
document.addEventListener('toggle',e=>{if(e.target.matches?.('details.setfold'))SETOPEN[e.target.dataset.k]=e.target.open;},true);
{const base=V.settings;V.settings=function(){
  const html=base();if(AUTH.user?.role!=='admin'||!SET||SET.error)return html;
  const box=document.createElement('div');box.innerHTML=html;const sums=[];
  box.querySelectorAll('.card.set').forEach(card=>{
    const hd=card.querySelector('.hd2'),h=hd?.querySelector('h3'),b=hd?.querySelector('.badge2');if(!hd||!h)return;
    const key=h.textContent.replace(/\s*\(.*\)\s*$/,'').trim(),on=!!b?.classList.contains('on');
    sums.push(`<span class="setsum ${on?'on':''}">${esc(key)}: ${esc(b?.textContent||'')}</span>`);
    const det=document.createElement('details');det.className=card.className+' setfold';det.dataset.k=key;det.open=key in SETOPEN?SETOPEN[key]:!on;
    const s=document.createElement('summary');s.innerHTML=hd.innerHTML;hd.remove();det.appendChild(s);
    card.querySelectorAll('p.help').forEach(p=>{if(p.textContent.length>90&&!p.querySelector('input,select,button')){const d=document.createElement('details');d.className='sethelp';d.innerHTML='<summary>도움말</summary>';p.replaceWith(d);d.appendChild(p);}});
    while(card.firstChild)det.appendChild(card.firstChild);card.replaceWith(det);
  });
  const sub=box.querySelector('.sub');if(sub&&sums.length)sub.insertAdjacentHTML('afterend',`<div class="card setsums" aria-label="연결 상태">${sums.join('')}</div>`);
  return box.innerHTML;
};}
// 관리자 현황: 메일 연결이 꺼져 있으면 알려 준다
{const base=V.home;V.home=function(){
  const h=base();if(AUTH?.user?.role!=='admin'||!SET||SET.error||SET.mail?.on)return h;
  return `<div class="card mailoff">메일 연결이 꺼져 있어 새 메일이 들어오지 않고 메일 알림도 오지 않아요. <a href="#" onclick="go('settings');SETOPEN['하이웍스 메일']=true;return false">연결 설정 → 하이웍스 메일</a></div>`+h;
};}
// 연결 설정 맨 위: 회사 정보. AI가 양식의 회사 칸(수혜기업·신청기업 등)을 채울 때 이 값만 쓴다(server/company_info.py, 도구 work_company_info).
let COMPANY=null,COMPANYBUSY=false;
async function companyLoad(){
  if(COMPANYBUSY)return;COMPANYBUSY=true;
  try{const r=await fetch('/api/company-info');if(r.ok){COMPANY=await r.json();if(TAB==='settings')render();}}catch(e){}finally{COMPANYBUSY=false;}
}
function companyCard(){
  const f=COMPANY.fields,n=f.filter(x=>x.value).length,key='회사 정보';
  const open=key in SETOPEN?SETOPEN[key]:n<4;
  const when=COMPANY.updated?`마지막 저장 ${new Date(COMPANY.updated*1000).toLocaleDateString('ko-KR')}${COMPANY.updated_by?' · '+esc(COMPANY.updated_by):''}`:'아직 저장한 적 없어요';
  const wide=new Set(['products','address']);
  const cells=f.map(x=>`<label class="cpf${wide.has(x.key)?' wide':''}"><span>${esc(x.label)}</span>${x.key==='type'
    ?`<select data-cp="${x.key}"><option value=""></option>${['법인','개인'].map(o=>`<option${x.value===o?' selected':''}>${o}</option>`).join('')}</select>`
    :`<input type="text" data-cp="${x.key}" value="${esc(x.value)}" maxlength="300">`}</label>`).join('');
  const extra=(COMPANY.extra||[]).map(x=>`${x.label}: ${x.value}`).join('\n');
  return `<details class="card set setfold cpcard" data-k="${key}"${open?' open':''}><summary><h3>${key}</h3><span class="badge2${n?' on':''}">${n}/${f.length}칸</span></summary>
  <p class="help">양식의 회사 칸(기업명·대표자·사업자등록번호·설립일 등)을 AI가 채울 때 여기 값만 써요. 비워 둔 칸은 AI도 비워 두고 알려 줘요. 대화로 「회사 정보에 대표자 ○○○ 넣어 줘」라고 해도 돼요.</p>
  <div class="cpgrid">${cells}</div>
  <label class="cpf wide"><span>추가 칸 (한 줄에 「칸 이름: 값」)</span><textarea data-cpx rows="3" placeholder="예) 주거래 은행: ○○은행">${esc(extra)}</textarea></label>
  <div class="row" style="gap:10px;align-items:center;margin-top:8px"><button class="btn pri" onclick="companySave()">저장</button><span class="muted" style="font-size:12.5px">${when}</span></div></details>`;
}
async function companySave(){
  const values={};document.querySelectorAll('[data-cp]').forEach(i=>values[i.dataset.cp]=i.value.trim());
  const extra=($('[data-cpx]')?.value||'').split('\n').map(l=>l.trim()).filter(Boolean).map(l=>{const i=l.search(/[:：]/);return i>0?{label:l.slice(0,i).trim(),value:l.slice(i+1).trim()}:{label:l,value:''};});
  const bad=extra.find(x=>!x.value);if(bad){toast(`추가 칸 「${bad.label}」에 값을 「이름: 값」으로 적어 주세요.`,true);return;}
  try{
    const r=await fetch('/api/company-info',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({values,extra})});
    const d=await r.json();if(!r.ok)throw new Error(d.detail||'저장하지 못했어요.');
    COMPANY=d;SETOPEN['회사 정보']=true;toast(d.message||'저장했어요.');render();
  }catch(e){toast(e.message,true);}
}
(()=>{const st=document.createElement('style');st.textContent=`
  .cpgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px 14px;margin:8px 0}
  .cpf{display:flex;flex-direction:column;gap:4px;font-size:12.5px;color:var(--mu)}.cpf.wide{grid-column:1/-1}
  .cpf input,.cpf select,.cpf textarea{font:inherit;font-size:14px;color:var(--tx,#222);padding:7px 9px;border:1px solid var(--ln,#ddd);border-radius:8px;background:#fff;width:100%;box-sizing:border-box}`;document.head.appendChild(st);})();
{const base=V.settings;V.settings=function(){
  const html=base();if(AUTH?.user?.role!=='admin')return html;
  if(!COMPANY){companyLoad();return html;}
  const box=document.createElement('div');box.innerHTML=html;
  const at=box.querySelector('.setsums')||box.querySelector('.sub');
  if(at)at.insertAdjacentHTML('afterend',companyCard());else box.insertAdjacentHTML('afterbegin',companyCard());
  return box.innerHTML;
};}
