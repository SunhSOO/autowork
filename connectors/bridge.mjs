import readline from 'node:readline';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
const section={type:'array',minItems:5,maxItems:5,description:'done, progress, next, other, issues 순서로 5개 항목. none=true이면 items는 빈 배열.',items:{type:'object',properties:{key:{type:'string',enum:['done','progress','next','other','issues']},none:{type:'boolean'},items:{type:'array',items:{type:'object',properties:{title:{type:'string'},details:{type:'array',items:{type:'string'}},author:{type:'string'},dates:{type:'array',maxItems:366,description:'근거로 확인한 실제 수행일(계획은 예정일). YYYY-MM-DD 날짜 목록. 모든 업무의 날짜를 먼저 검토. 모르면 빈 배열로 두고 직원에게 안내. 직원이 수정한 기존 날짜는 우선 보존. 개인 엑셀 간트차트에 표시됨.',items:{type:'string',format:'date'}}},required:['title','details']}}},required:['key','none','items']}};
const common={project_id:{type:'integer',description:'list_projects에서 확인한 프로젝트 번호'},week:{type:'string',description:'보고 주차의 월요일 YYYY-MM-DD'}};
const definitions=[
 ['get_writing_request','웹의 Claude 작성 요청을 불러옵니다. 요청한 본인 계정만 조회할 수 있습니다. 반환된 최신 가이드라인과 보고, 기록 조회 절차를 따라 관련 세션의 업무를 정리하고 초안 저장합니다.',{request_id:{type:'string',description:'웹 요청문에 표시된 작성 요청 번호'}},['request_id']],
 ['whoami','주간보고 연결과 본인의 보고 계정 및 현재 주차를 확인합니다.',{},[]],
 ['list_projects','전체 프로젝트 목록과 본인 참여 여부(is_member)를 조회합니다. 미참여 프로젝트는 웹에서 참여를 선택한 뒤 보고를 작성하세요.',{},[]],
 ['get_guidelines','선택 프로젝트의 최신 작성 가이드라인을 확인합니다.',{project_id:common.project_id},['project_id']],
 ['get_my_report','본인의 선택 주차 보고와 최신 버전을 조회합니다.',common,['project_id','week']],
 ['save_my_report','업무 기록을 검토해 각 업무의 dates를 먼저 기입하고 본인의 보고 초안을 임시 저장합니다. 직원은 웹에서 날짜를 수정할 수 있습니다. get_my_report의 최신 version과 get_guidelines의 guideline_version을 사용하세요. 초안 저장은 제출이 아닙니다.',{...common,version:{type:'integer'},guideline_version:{type:'integer'},sections:section},['project_id','week','version','guideline_version','sections']],
 ['submit_my_report','직원이 프로젝트, 주차와 최종 내용을 확인하고 제출을 명시적으로 지시한 경우에만 호출합니다. confirmed=true가 필요합니다. 재시도는 같은 request_key와 version을 사용하세요.',{...common,version:{type:'integer'},confirmed:{type:'boolean'},request_key:{type:'string',description:'이번 제출 요청의 고유 식별자. 재시도에는 같은 값을 사용.'}},['project_id','week','version','confirmed','request_key']],
 ['get_project_reports','관리자 전용. 프로젝트의 제출 원문과 제출 현황을 조회합니다. 미제출 초안 내용은 제공되지 않습니다.',common,['project_id','week']],
 ['create_summary','관리자 전용. 현재 제출본을 고정해 새 종합 초안을 만듭니다. 반환된 sources가 이번 종합본의 근거입니다.',common,['project_id','week']],
 ['save_summary','관리자 전용. create_summary가 반환한 근거 제출본만 사용하여 종합 내용을 저장합니다. 각 업무의 author에 작성자를 표시하고 없는 사실을 추가하지 마세요.',{summary_id:{type:'integer'},version:{type:'integer'},sections:section},['summary_id','version','sections']],
];
const tools=definitions.map(([name,description,properties,required])=>({name,description,inputSchema:{type:'object',properties,required,additionalProperties:false},annotations:{readOnlyHint:['get_writing_request','whoami','list_projects','get_guidelines','get_my_report','get_project_reports'].includes(name),destructiveHint:false,openWorldHint:false}}));
// 서버가 예전 연결 프로그램을 알아보고 다시 설치하라고 안내할 수 있게 요청마다 이 버전을 보낸다 (server/setup_packages.py CONNECTOR_VERSION).
const VERSION='2.6.0';
const send=obj=>process.stdout.write(JSON.stringify(obj)+'\n');
// 본인 연결 키로 보고 서버에 요청한다. 주소와 키는 설치할 때 정해진 값만 쓴다.
async function post(path,body,ms){
 const base=new URL(process.env.WEEKNOTE_URL||'');
 if(!['http:','https:'].includes(base.protocol)||base.username||base.password||base.search||base.hash)throw Error('보고 서버 주소를 확인해 주세요.');
 const token=process.env.WEEKNOTE_TOKEN;
 if(!token)throw Error('본인 페이지에서 개인 연결 키를 발급해 확장 설정에 등록해 주세요.');
 const res=await fetch(new URL(path,base),{method:'POST',redirect:'error',headers:{'Content-Type':'application/json','Authorization':'Bearer '+token,'X-Gailab-Connector':VERSION},body:JSON.stringify(body),signal:AbortSignal.timeout(ms)});
 const data=await res.json().catch(()=>null);
 if(!res.ok)throw Error(typeof data?.detail==='string'?data.detail:`보고 서버가 요청을 처리하지 못했습니다. (HTTP ${res.status})`);
 return data;
}
// 업무자동화 도구(work_*)는 서버가 알려 준다. 서버에 기능이 늘어도 연결을 다시 설치하지 않아도 된다.
// 주간보고 도구와 이름이 겹치지 않도록 work_ 로 시작하는 것만 받고, 서버에 닿지 못하면 다음 목록 요청 때 다시 묻는다.
const WORK=/^work_[a-z0-9_]{1,60}$/;
let work=null;
async function allTools(){
 if(!work)try{const data=await post('/api/connector/tools',{},8000);work=(Array.isArray(data?.tools)?data.tools:[]).filter(t=>WORK.test(t?.name)&&typeof t.description==='string'&&t.inputSchema?.type==='object')}catch{}
 return [...tools,...(work||[]).map(({localFiles,localSave,...tool})=>tool)];
}
// 대화창에 그릴 화면(MCP Apps, ui://)도 서버가 내려준다. 화면을 고쳐도 연결을 다시 설치하지 않아도 된다.
let screens=null;
async function uiResources(){
 if(!screens)try{const data=await post('/api/connector/ui',{},8000);screens=(Array.isArray(data?.resources)?data.resources:[]).filter(r=>typeof r?.uri==='string'&&r.uri.startsWith('ui://')&&typeof r.text==='string')}catch{}
 return screens||[];
}
// 서버가 localSave로 표시한 도구는 서버로 보내지 않고, 받기 링크의 파일을 이 PC의 다운로드 폴더에 저장한다.
// 다른 사이트의 파일을 받게 만들 수 없도록 보고 서버의 /dl/ 링크만 받는다.
async function saveToPc(link){
 const base=new URL(process.env.WEEKNOTE_URL||'');let url;
 try{url=new URL(String(link||''))}catch{throw Error('도구가 돌려준 받기 링크를 그대로 넣어 주세요.')}
 if(url.origin!==base.origin||!url.pathname.startsWith('/dl/'))throw Error('회사 보고 서버의 받기 링크만 PC에 저장할 수 있습니다.');
 const res=await fetch(url,{redirect:'error',signal:AbortSignal.timeout(120000)});
 if(!res.ok){const text=await res.text().catch(()=>'');throw Error((text.match(/<p>([^<]+)<\/p>/)||[])[1]||`파일을 받지 못했습니다. (HTTP ${res.status})`)}
 const cd=res.headers.get('content-disposition')||'';const star=cd.match(/filename\*=UTF-8''([^;]+)/i),plain=cd.match(/filename="?([^";]+)"?/i);
 let name=star?decodeURIComponent(star[1]):plain?plain[1]:'받은 파일';
 name=name.replace(/[\\/:*?"<>|\x00-\x1f]/g,' ').trim().replace(/^\.+/,'')||'받은 파일';
 const folder=process.env.GAILAB_DOWNLOAD_DIR||path.join(os.homedir(),'Downloads');   // 시험용 변수. 평소에는 본인 다운로드 폴더await fs.mkdir(folder,{recursive:true});
 const dot=name.lastIndexOf('.'),stem=dot>0?name.slice(0,dot):name,ext=dot>0?name.slice(dot):'';
 const data=Buffer.from(await res.arrayBuffer());
 for(let i=0;i<100;i++){
   const target=path.join(folder,i?`${stem} (${i})${ext}`:name);
   try{await fs.writeFile(target,data,{flag:'wx'});return {saved:target,size:data.length,message:`다운로드 폴더에 저장했습니다: ${target}`}}
   catch(e){if(e.code!=='EEXIST')throw Error('다운로드 폴더에 저장하지 못했습니다: '+e.message)}
 }
 throw Error('같은 이름의 파일이 너무 많습니다. 다운로드 폴더를 정리해 주세요.');
}
// 서버가 localFiles로 표시한 인자는 이 PC의 파일 경로 목록이다. 파일을 읽어 {name,data}로 바꿔 보내고, 읽지 못한 파일은 {name,error}로 알린다.
// 대화가 엉뚱한 파일(키·설정 파일 등)을 보내게 만들 수 없도록 문서 형식만 읽고 개수와 크기를 제한한다.
const DOCS=new Set(['.eml','.txt','.md','.csv','.docx','.pdf','.xlsx','.xls','.hwp','.hwpx']);
const MB=1024*1024;
async function readFiles(list){
 if(!Array.isArray(list)||!list.length||list.length>20)throw Error('파일은 한 번에 1~20개까지 넣을 수 있습니다.');
 const out=[];let total=0;
 for(const file of list){
   const name=typeof file==='string'?path.basename(file):'';
   const stat=name&&path.isAbsolute(file)?await fs.stat(file).catch(()=>null):null;
   const error=!name||!path.isAbsolute(file)?'파일의 전체 경로가 필요합니다.'
     :!DOCS.has(path.extname(name).toLowerCase())?'문서 파일만 넣을 수 있습니다. (메일 .eml, 텍스트, CSV, Word, PDF, 엑셀, 한글)'
     :!stat?.isFile()?'이 PC에서 파일을 찾을 수 없습니다.'
     :stat.size>20*MB?'20MB가 넘는 파일은 웹의 자료 넣기에서 올려 주세요.'
     :total+stat.size>40*MB?'한 번에 보내는 파일 합계가 40MB를 넘습니다. 나눠서 요청해 주세요.':'';
   if(error){out.push({name:name||String(file).slice(0,200),error});continue}
   try{out.push({name,data:(await fs.readFile(file)).toString('base64')});total+=stat.size}
   catch{out.push({name,error:'파일을 읽지 못했습니다. 다른 프로그램에서 열려 있으면 닫고 다시 시도해 주세요.'})}
 }
 return out;
}
async function run(req){
 if(req.id===undefined)return;
 const respond=result=>send({jsonrpc:'2.0',id:req.id,result});
 if(req.method==='initialize')return respond({protocolVersion:['2024-11-05','2025-03-26','2025-06-18'].includes(req.params?.protocolVersion)?req.params.protocolVersion:'2025-03-26',capabilities:{tools:{},resources:{}},serverInfo:{name:'weeknote',version:VERSION},instructions:'지아이랩 주간보고와 업무자동화 도구입니다. 주간보고: 웹 요청 번호가 있으면 get_writing_request로 본인 요청을 확인하고 반환된 workflow를 따르세요. 이전 대화 검색은 호스트 Claude의 기능을 사용하며 도구가 없으면 관련 기록을 사용자에게 요청하세요. 먼저 whoami와 list_projects를 확인하고 프로젝트의 가이드라인을 읽으세요. 직원이 제공하거나 허용한 자료만 사용하며, 최종 제출은 직원의 명시적인 지시를 받은 후 수행합니다. 업무자동화(프로젝트 현황·WBS 작업·결정·회의록·문서): work_list_projects로 시작하고 반환된 guide를 따르세요.'});
 if(req.method==='ping')return respond({});
 if(req.method==='tools/list')return respond({tools:await allTools()});
 if(req.method==='resources/list')return respond({resources:(await uiResources()).map(({text,...r})=>r)});
 if(req.method==='resources/templates/list')return respond({resourceTemplates:[]});
 if(req.method==='resources/read'){
   const found=(await uiResources()).find(r=>r.uri===req.params?.uri);
   if(!found)return send({jsonrpc:'2.0',id:req.id,error:{code:-32002,message:'Resource not found'}});
   return respond({contents:[{uri:found.uri,mimeType:found.mimeType,text:found.text,...(found._meta?{_meta:found._meta}:{})}]});
 }
 if(req.method!=='tools/call')return send({jsonrpc:'2.0',id:req.id,error:{code:-32601,message:'Method not found'}});
 const name=req.params?.name;
 if(typeof name!=='string'||!(tools.some(t=>t.name===name)||WORK.test(name)))return send({jsonrpc:'2.0',id:req.id,error:{code:-32602,message:'Unknown tool'}});
 try{
   let args=req.params.arguments||{};
   if(WORK.test(name)){
     if(!work)await allTools();
     const spec=work?.find(t=>t.name===name),field=spec?.localFiles;
     if(typeof spec?.localSave==='string'){const saved=await saveToPc(args[spec.localSave]);return respond({content:[{type:'text',text:JSON.stringify(saved)}]})}
     if(typeof field==='string')args={...args,[field]:await readFiles(args[field])};
     // 대화창에 화면을 그리는 도구는 화면이 바로 쓰도록 같은 결과를 structuredContent로도 준다.
     if(spec?._meta?.ui?.resourceUri){const data=await post('/api/mcp/'+name,args,180000);return respond({content:[{type:'text',text:JSON.stringify(data)}],...(data&&typeof data==='object'&&!Array.isArray(data)?{structuredContent:data}:{})})}
   }
   // 문서 변환·GitHub 조회는 오래 걸릴 수 있어 업무자동화 도구는 더 기다린다.
   respond({content:[{type:'text',text:JSON.stringify(await post('/api/mcp/'+name,args,WORK.test(name)?120000:30000))}]});
 }catch(e){respond({isError:true,content:[{type:'text',text:e instanceof TypeError?'보고 서버 주소, 네트워크 연결 및 인증서 설정을 확인해 주세요.':e.name==='TimeoutError'?'보고 서버 응답이 늦어 기다리기를 멈췄습니다. 잠시 후 다시 시도해 주세요.':e.message}]});}
}
const rl=readline.createInterface({input:process.stdin,crlfDelay:Infinity});
// 오래 걸리는 요청이 다른 요청을 막지 않도록 기다리지 않고 받는다 (응답은 id로 짝을 맞춘다).
for await(const line of rl){if(!line.trim())continue;let req;try{req=JSON.parse(line)}catch{send({jsonrpc:'2.0',id:null,error:{code:-32700,message:'Parse error'}});continue}run(req).catch(()=>send({jsonrpc:'2.0',id:req.id??null,error:{code:-32603,message:'Internal error'}}))}
