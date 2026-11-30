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
// 주간보고는 업무자동화 왼쪽 메뉴의 하위 메뉴로, 회사 주간보고 화면을 이 안에 띄운다(자체 메뉴는 숨김).
const WK_ROUTE={'nav-projects':'projects','nav-reporting':'reporting','nav-forms':'forms','nav-users':'users','nav-account':'account'};
const WK_VIEW={projects:'nav-projects',project:'nav-projects',summary:'nav-projects',reporting:'nav-reporting',forms:'nav-forms',users:'nav-users',account:'nav-account'};
WKNAME['nav-forms']='표준양식';
(()=>{
  const report=document.querySelector('#nav button[data-wk="nav-reporting"]');
  if(!report||document.querySelector('#nav button[data-wk="nav-forms"]'))return;
  const forms=report.cloneNode(true);forms.dataset.wk='nav-forms';forms.querySelector('.lb').removeAttribute('id');forms.querySelector('.lb').textContent='표준양식';
  forms.querySelector('svg').innerHTML='<path d="M4 4h16v16H4z"/><path d="M8 8h8M8 12h8M8 16h5"/>';
  forms.onclick=()=>go('weekly','nav-forms');report.after(forms);
})();
let WKDEEP=false;
wkNav=function(action){
  if(WKDEEP){WKDEEP=false;return;}
  const fr=$('#wkFrame');
  if(!WKLOADED){WKLOADED=true;fr.onload=null;fr.src='/?embed=1#/'+(WK_ROUTE[action]||'projects');return;}
  wkClick(action);
};
// 주간보고 화면 안에서 이동하면(예: 내 정보 입력 단추) 바깥 메뉴 강조와 제목을 맞춘다.
window.addEventListener('message',e=>{
  if(e.origin!==location.origin||e.source!==$('#wkFrame').contentWindow||!e.data?.weeknoteView)return;
  const action=WK_VIEW[e.data.weeknoteView];if(!action||TAB!=='weekly')return;
  WKVIEW=action;document.querySelectorAll('#nav button[data-tab]').forEach(b=>b.classList.toggle('on',b.dataset.tab==='weekly'&&b.dataset.wk===action));setTop();
});
// 주간보고 주소(#/project/7/report 등)로 들어오면 그 화면을 주간보고 메뉴 안에 바로 연다.
const WK_START=new URLSearchParams(location.search).get('wk');
const companyStartApp=startApp;
startApp=async function(){
  if(WK_START&&/^#\/[A-Za-z0-9\/?=&%._-]*$/.test(WK_START)){
    history.replaceState(null,'','/automation/');
    const view=(WK_START.match(/^#\/([a-z]+)/)||[])[1]||'projects';
    $('#landing').classList.remove('show');WKLOADED=true;$('#wkFrame').src='/?embed=1'+WK_START;WKDEEP=true;go('weekly',WK_VIEW[view]||'nav-projects');return;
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
  if(AUTH.user?.role!=='admin')return '<div class="card"><h2>연결 설정</h2><p>회사 공유 연결은 관리자가 설정합니다.</p><p><a href="#" onclick="go(\'weekly\',\'nav-account\');return false">내 정보 · 개인 Claude 연결</a></p></div>';
  const box=document.createElement('div');box.innerHTML=companySettings();
  const weekly=box.querySelector('#wkUrl')?.closest('.card');weekly?.remove();
  const adminCard=box.querySelector('#adIds')?.closest('.card');
  if(adminCard){
    adminCard.innerHTML=`<h3>팀 기여도 · GitHub 계정 연결</h3><p>회사 사이트의 관리자 계정으로 관리합니다. 이름과 GitHub 아이디를 한 줄에 한 명씩 입력하세요.</p><textarea id="adIds" rows="5" style="width:100%">${esc(SET.admin.ids||'')}</textarea><button class="btn pri" onclick="saveAdmin()">저장</button>`;
  }
  const provider=box.querySelector('#aProv');
  if(provider){
    [...provider.options].filter(o=>['auto','claude-code'].includes(o.value)).forEach(o=>o.remove());
    const card=provider.closest('.card');
    card.querySelectorAll('p.help').forEach(p=>{if(p.textContent.includes('Claude Code'))p.textContent='자동 분류·요약에는 회사 API 연결 또는 규칙을 사용합니다. 개인 Claude와 대화하려면 질문하기를 이용하세요.';});
    const grid=provider.closest('.grid-f');[...grid.children].slice(2).forEach(n=>n.remove());
  }
  box.querySelectorAll('button[onclick*="kInstall"]').forEach(n=>n.remove());
  const sub=box.querySelector('.sub');if(sub)sub.textContent='회사 공유 연결입니다. 저장한 비밀번호와 API 키는 서버에 보관하며 화면에 원문을 표시하지 않습니다.';
  return box.innerHTML;
};
saveAdmin=function(){setAct('admin','/automation/api/settings/admin',{ids:$('#adIds').value});};
driveLogin=async function(){
  try{
    const f=$('#dCred')?.files?.[0];
    await api('/automation/api/settings/drive',{folder:$('#dFolder').value,shared:$('#dShared').checked,credentials:f?b64(await f.arrayBuffer()):null});
    const response=await fetch('/api/automation/drive-connector',{method:'POST'});
    if(!response.ok)throw new Error((await response.json()).detail||'연결 프로그램을 만들지 못했습니다.');
    const url=URL.createObjectURL(await response.blob()),a=document.createElement('a');a.href=url;a.download='Gailab-Google-Connect.exe';a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);
    toast('다운로드한 구글 연결 프로그램을 실행하고 Google 로그인에 동의하세요. 완료 후 화면을 새로고침하세요.');
  }catch(e){toast(e.message,true);}
};
chatSetupHtml=function(){
  if(chatReady())return '';
  return '<div class="card"><b>내 PC의 Claude 연결이 필요합니다.</b><p>내 정보에서 최신 통합 연결 프로그램을 설치하고 Claude Code에 로그인하세요. 질문은 본인 PC의 Claude에서 처리됩니다.</p><a href="#" onclick="go(\'weekly\',\'nav-account\');return false">내 정보 · Claude 연결</a></div>';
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
    if(!result.files.length)list.textContent='다운로드할 파일이 없습니다.';
    document.querySelector('#mBody').append(list);
  }
  return result;
};

// ---- 에이전트 오피스 (별도 프로그램, GitHub 저장소로 연결) ----
// 서버에 주소(WEEKNOTE_AGENT_OFFICE_URL)가 있으면 왼쪽 메뉴에 「에이전트 오피스」를 보여 주고, 주간보고처럼 이 화면 안에 띄운다.
// 오피스 앞단(deploy/agent-office/gateway.mjs)이 업무자동화 안에서만 띄울 수 있게 하고 디자인을 맞춘다.
// 처음 열 때 /api/agent-office/enter 를 거쳐 서버가 이 직원으로 오피스에 대신 로그인한다(오피스 로그인 화면을 거치지 않는다).
// 일정과 업무의 작업마다 「이슈로」 단추: 프로젝트 저장소에 GitHub 이슈를 만들어 오피스 이슈 게시판에 걸리게 한다.
let OFFICE_URL='',AOLOADED=false;
(()=>{
  const wrap=document.createElement('div');wrap.className='wkwrap';wrap.id='aoWrap';wrap.hidden=true;
  wrap.innerHTML='<iframe id="aoFrame" title="에이전트 오피스" allow="microphone; camera; display-capture; clipboard-read; clipboard-write; fullscreen"></iframe>';
  document.querySelector('#wkWrap')?.after(wrap);
})();
const companyGo=go;
go=function(t,wk){
  const office=t==='office';
  $('#aoWrap').hidden=!office;
  if(!office)return companyGo(t,wk);
  $('#landing').classList.remove('show');
  TAB='office';
  document.querySelectorAll('#nav button[data-tab],#nav button[data-office]').forEach(b=>b.classList.toggle('on',!!b.dataset.office));
  $('#main').hidden=true;$('#wkWrap').hidden=true;$('#nav').classList.remove('open');
  if(!AOLOADED){AOLOADED=true;$('#aoFrame').src='/api/agent-office/enter';}
  setTop();
};
const companySetTop=setTop;
setTop=function(mode){
  const day=$('#today')?.closest('label');if(day)day.style.display=TAB==='office'?'none':'';
  if(TAB!=='office'){document.querySelector('#aoNew')?.remove();return companySetTop(mode);}
  $('#tcrumb').innerHTML='<span>에이전트</span><span>›</span><strong>에이전트 오피스</strong>';
  $('#tmode').textContent='코딩 에이전트가 GitHub 이슈를 받아 작업하는 사무실';$('#tmode').hidden=false;
  if(!document.querySelector('#aoNew')){
    const b=document.createElement('button');b.id='aoNew';b.className='btn sm';b.textContent='새 창으로';b.title='오피스를 브라우저 새 창에서 크게 열어요';
    b.onclick=()=>window.open(OFFICE_URL+'/','_blank','noopener');$('#tmode').after(b);
  }
};
(async()=>{
  try{const r=await fetch('/automation/api/agent-office');if(r.ok)OFFICE_URL=(await r.json()).url||'';}catch(e){}
  if(!OFFICE_URL||document.querySelector('#nav button[data-office]'))return;
  const sep=document.querySelector('#nav .nav-sep');
  const label=document.createElement('div');label.className='nav-lbl nav-sec';label.textContent='🤖 에이전트';
  const b=document.createElement('button');b.dataset.office='1';b.title='코딩 에이전트가 GitHub 이슈를 받아 작업하는 3D 사무실';
  b.innerHTML='<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="7" width="16" height="12" rx="2"/><path d="M12 3v4M9 12h.01M15 12h.01M9 16h6"/></svg><span class="lb">에이전트 오피스</span>';
  b.onclick=()=>go('office');
  sep?.before(label,b);
})();
// 왼쪽 아래: 로그아웃 단추가 메뉴 단추 모양(너비 100%)을 물려받아 이름이 한 글자씩 꺾이던 것을 막고, AI 표시를 알아보기 쉽게 쓴다.
(()=>{
  const st=document.createElement('style');
  st.textContent='nav .profile .iconbtn{width:auto;flex:none;padding:6px;margin:0}nav .profile .pt b{display:flex;align-items:center;gap:6px;flex-wrap:wrap;white-space:nowrap}'+
    'nav .foot #modeHint{display:flex;align-items:center;gap:6px}nav .foot #modeHint i{width:7px;height:7px;border-radius:50%;background:#b7b3c2;flex:none}nav .foot #modeHint i.on{background:#23724f}'+
    '.wkwrap#aoWrap iframe{background:#f7f7f9}';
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
const companyTasksView=V.tasks;
if(companyTasksView)V.tasks=function(){
  const html=companyTasksView();
  const byId=Object.fromEntries((S?.tasks||[]).map(t=>[t.id,t]));
  return html.replace(/<button class="btn sm" title="이 작업을 지워요 \(되돌릴 수 없어요\)" onclick="deleteTask\(([^)]*)\)">삭제<\/button>/g,(all,arg)=>{
    let id='';try{id=JSON.parse(arg.replace(/&quot;/g,'"').replace(/^'|'$/g,'"'));}catch(e){return all;}
    const t=byId[id];
    const issue=t?.github_url?`<a class="btn sm" href="${esc(t.github_url)}" target="_blank" rel="noopener" title="연결된 GitHub 이슈·PR 열기">GitHub ↗</a>`
      :t?.github?'':`<button class="btn sm" title="이 작업을 프로젝트 저장소의 GitHub 이슈로 만들어 에이전트 오피스 이슈 게시판에 걸어요" onclick="sendIssue(${arg})">이슈로</button>`;
    return issue+all;
  });
};
async function sendIssue(id){
  if(!confirm(`${id} 작업을 GitHub 이슈로 만들까요?\n프로젝트에 연결한 저장소에 이슈가 생기고, 에이전트 오피스의 이슈 게시판에 걸립니다.`))return;
  try{const r=await api("/automation/api/agent-office/issue",{id});toast(r.message);await load();}catch(e){}   // 실패 안내는 api()가 띄운다
}
