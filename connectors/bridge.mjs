import readline from 'node:readline';
const section={type:'array',minItems:5,maxItems:5,description:'done, progress, next, other, issues 순서로 5개 항목. none=true이면 items는 빈 배열.',items:{type:'object',properties:{key:{type:'string',enum:['done','progress','next','other','issues']},none:{type:'boolean'},items:{type:'array',items:{type:'object',properties:{title:{type:'string'},details:{type:'array',items:{type:'string'}},author:{type:'string'}},required:['title','details']}}},required:['key','none','items']}};
const common={project_id:{type:'integer',description:'list_projects에서 확인한 프로젝트 번호'},week:{type:'string',description:'보고 주차의 월요일 YYYY-MM-DD'}};
const definitions=[
 ['whoami','주간보고 연결과 본인의 보고 계정 및 현재 주차를 확인합니다.',{},[]],
 ['list_projects','접근 가능한 프로젝트 목록을 조회합니다.',{},[]],
 ['get_guidelines','선택 프로젝트의 최신 작성 가이드라인을 확인합니다.',{project_id:common.project_id},['project_id']],
 ['get_my_report','본인의 선택 주차 보고와 최신 버전을 조회합니다.',common,['project_id','week']],
 ['save_my_report','본인의 보고 초안을 임시 저장합니다. get_my_report의 최신 version과 get_guidelines의 guideline_version을 사용하세요. 초안 저장은 제출이 아닙니다.',{...common,version:{type:'integer'},guideline_version:{type:'integer'},sections:section},['project_id','week','version','guideline_version','sections']],
 ['submit_my_report','직원이 프로젝트, 주차와 최종 내용을 확인하고 제출을 명시적으로 지시한 경우에만 호출합니다. confirmed=true가 필요합니다. 재시도는 같은 request_key와 version을 사용하세요.',{...common,version:{type:'integer'},confirmed:{type:'boolean'},request_key:{type:'string',description:'이번 제출 요청의 고유 식별자. 재시도에는 같은 값을 사용.'}},['project_id','week','version','confirmed','request_key']],
 ['get_project_reports','관리자 전용. 프로젝트의 제출 원문과 제출 현황을 조회합니다. 미제출 초안 내용은 제공되지 않습니다.',common,['project_id','week']],
 ['create_summary','관리자 전용. 현재 제출본을 고정해 새 종합 초안을 만듭니다. 반환된 sources가 이번 종합본의 근거입니다.',common,['project_id','week']],
 ['save_summary','관리자 전용. create_summary가 반환한 근거 제출본만 사용하여 종합 내용을 저장합니다. 각 업무의 author에 작성자를 표시하고 없는 사실을 추가하지 마세요.',{summary_id:{type:'integer'},version:{type:'integer'},sections:section},['summary_id','version','sections']],
];
const tools=definitions.map(([name,description,properties,required])=>({name,description,inputSchema:{type:'object',properties,required,additionalProperties:false},annotations:{readOnlyHint:['whoami','list_projects','get_guidelines','get_my_report','get_project_reports'].includes(name),destructiveHint:false,openWorldHint:false}}));
const send=obj=>process.stdout.write(JSON.stringify(obj)+'\n');
async function run(req){
 if(req.id===undefined)return;
 const respond=result=>send({jsonrpc:'2.0',id:req.id,result});
 if(req.method==='initialize')return respond({protocolVersion:['2024-11-05','2025-03-26','2025-06-18'].includes(req.params?.protocolVersion)?req.params.protocolVersion:'2025-03-26',capabilities:{tools:{}},serverInfo:{name:'weeknote',version:'1.0.0'},instructions:'프로젝트별 주간보고 도구입니다. 먼저 whoami와 list_projects를 확인하고 프로젝트의 가이드라인을 읽으세요. 직원이 제공하거나 허용한 자료만 사용하며, 최종 제출은 직원의 명시적인 지시를 받은 후 수행합니다.'});
 if(req.method==='ping')return respond({});
 if(req.method==='tools/list')return respond({tools});
 if(req.method!=='tools/call')return send({jsonrpc:'2.0',id:req.id,error:{code:-32601,message:'Method not found'}});
 const tool=tools.find(t=>t.name===req.params?.name);
 if(!tool)return send({jsonrpc:'2.0',id:req.id,error:{code:-32602,message:'Unknown tool'}});
 try{
   const base=new URL(process.env.WEEKNOTE_URL||'');
   if(!['http:','https:'].includes(base.protocol)||base.username||base.password||base.search||base.hash)throw Error('보고 서버 주소를 확인해 주세요.');
   const token=process.env.WEEKNOTE_TOKEN;
   if(!token)throw Error('본인 페이지에서 개인 연결 키를 발급해 확장 설정에 등록해 주세요.');
   const res=await fetch(new URL('/api/mcp/'+tool.name,base),{method:'POST',redirect:'error',headers:{'Content-Type':'application/json','Authorization':'Bearer '+token},body:JSON.stringify(req.params.arguments||{}),signal:AbortSignal.timeout(30000)});
   const data=await res.json();
   if(!res.ok)throw Error(typeof data.detail==='string'?data.detail:'보고 서버 요청을 확인해 주세요.');
   respond({content:[{type:'text',text:JSON.stringify(data)}]});
 }catch(e){respond({isError:true,content:[{type:'text',text:e instanceof TypeError?'보고 서버 주소, 네트워크 연결 및 인증서 설정을 확인해 주세요.':e.message}]});}
}
const rl=readline.createInterface({input:process.stdin,crlfDelay:Infinity});
for await(const line of rl){if(!line.trim())continue;let req;try{req=JSON.parse(line)}catch{send({jsonrpc:'2.0',id:null,error:{code:-32700,message:'Parse error'}});continue}try{await run(req)}catch{send({jsonrpc:'2.0',id:req.id??null,error:{code:-32603,message:'Internal error'}})}}
