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
WKNAME['nav-forms']='표준양식';
(()=>{
  const report=document.querySelector('#nav button[data-wk="nav-reporting"]');
  if(!report||document.querySelector('#nav button[data-wk="nav-forms"]'))return;
  const forms=report.cloneNode(true);forms.dataset.wk='nav-forms';forms.querySelector('.lb').removeAttribute('id');forms.querySelector('.lb').textContent='표준양식';
  forms.querySelector('svg').innerHTML='<path d="M4 4h16v16H4z"/><path d="M8 8h8M8 12h8M8 16h5"/>';
  forms.onclick=()=>go('weekly','nav-forms');(document.querySelector('#nav #navCompany')||report).after(forms);
})();
let WKDEEP=false,WKFROM='',WKPROJ=null;
{const g0=go;go=function(t,wk){WKFROM=TAB;return g0.apply(this,arguments);};}
// 왼쪽에서 일봄 프로젝트를 고른 채 다른 화면에서 「주간보고 작성」을 누르면 그 프로젝트의 내 보고로 바로 간다(주간보고 화면에서 한 번 더 누르면 목록).
async function wkProjectFor(name){
  if(!name)return null;
  try{if(!WKPROJ)WKPROJ=await (await fetch('/api/projects')).json();}catch(e){return null}
  const p=(Array.isArray(WKPROJ)?WKPROJ:[]).find(x=>(x.ilbom_project||x.name)===name&&x.is_member&&x.status==='active');return p?p.id:null;
}
wkNav=function(action){
  if(WKDEEP){WKDEEP=false;return;}
  const fr=$('#wkFrame'),direct=action==='nav-projects'&&WKFROM!=='weekly'&&$('#proj').value;
  if(direct){wkProjectFor($('#proj').value).then(id=>{
    if(!id)return wkOpen(action);
    const hash='#/project/'+id+'/report';
    if(!WKLOADED){WKLOADED=true;fr.onload=null;fr.src='/?embed=1'+hash;return;}
    fr.contentWindow?.postMessage({weeknoteGo:hash},location.origin);
  });return;}
  wkOpen(action);
};
function wkOpen(action){
  const fr=$('#wkFrame');
  if(!WKLOADED){WKLOADED=true;fr.onload=null;fr.src='/?embed=1#/'+(WK_ROUTE[action]||'projects');return;}
  wkClick(action);
}
// 주간보고 화면 안에서 이동하면(예: 내 정보 입력 단추) 바깥 메뉴 강조와 제목을 맞춘다.
window.addEventListener('message',e=>{
  if(e.origin!==location.origin||e.source!==$('#wkFrame').contentWindow||!e.data?.weeknoteView)return;
  const action=WK_VIEW[e.data.weeknoteView];if(!action||TAB!=='weekly')return;
  // 보고를 쓰는 프로젝트를 왼쪽 프로젝트 선택에도 보여 준다(일봄에 같은 프로젝트가 있을 때)
  const want=e.data.ilbom;if(want&&$('#proj').value!==want&&[...$('#proj').options].some(o=>o.value===want)){$('#proj').value=want;$('#proj').dispatchEvent(new Event('change'));}
  WKVIEW=action;document.querySelectorAll('#nav button[data-tab]').forEach(b=>b.classList.toggle('on',b.dataset.tab==='weekly'&&b.dataset.wk===action));setTop();
});
// 보고 화면의 「일봄 대화창에서 쓰기」: 그 프로젝트로 새 대화를 열고 요청을 넣어 둔다(보내기는 사람이).
window.addEventListener('message',e=>{
  if(e.origin!==location.origin||e.source!==$('#wkFrame').contentWindow||!e.data?.weeknoteChat)return;
  const w=e.data.weeknoteChat,has=[...$('#proj').options].some(o=>o.value===w.project);
  if(typeof newChat==='function')newChat();CHAT.proj=has?w.project:'';openChat();
  const q=`「${w.name}」 ${w.week} 시작 주 내 주간보고 초안을 써 줘. 지난주 내 보고의 다음 주 계획, 이번 주 일봄 작업 변경과 들어온 기록을 근거로 쓰고, 근거 없는 일은 넣지 마. 제출은 하지 말고 임시 저장만 해 줘.`;
  setTimeout(()=>{const box=$('#chatQ');if(box){box.value=q;box.dispatchEvent(new Event('input',{bubbles:true}));box.focus();}},60);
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
