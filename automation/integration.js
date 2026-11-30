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
const originalGo=go;
go=function(tab,action){
  if(tab==='weekly'){
    const route={'nav-projects':'projects','nav-reporting':'reporting','nav-users':'users','nav-account':'account'};
    location.href='/#/'+(route[action]||'projects');return;
  }
  return originalGo(tab,action);
};
const companyApplyUser=applyUser;
applyUser=function(){companyApplyUser();ADM.token=AUTH.user?.role==='admin'?'company-admin-session':'';};
admLock=function(){ADM.data=null;ADM.token=AUTH.user?.role==='admin'?'company-admin-session':'';render();};
const companyAiView=V.ai;
if(companyAiView)V.ai=function(){return '<p><a href="/automation/download-eval-helper" download>평가 로그 작성 도우미 다운로드</a></p>'+companyAiView();};
const companySettings=V.settings;
V.settings=function(){
  if(AUTH.user?.role!=='admin')return '<div class="card"><h2>연결 설정</h2><p>회사 공유 연결은 관리자가 설정합니다.</p><p><a href="/#/account">내 정보 · 개인 Claude 연결</a></p></div>';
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
  return '<div class="card"><b>내 PC의 Claude 연결이 필요합니다.</b><p>내 정보에서 최신 통합 연결 프로그램을 설치하고 Claude Code에 로그인하세요. 질문은 본인 PC의 Claude에서 처리됩니다.</p><a href="/#/account">내 정보 · Claude 연결</a></div>';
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
