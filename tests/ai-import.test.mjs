import {test} from 'node:test';
import assert from 'node:assert/strict';
import {buildPrompt, parseAnswer} from '../static/ai-import.mjs';

const sections = [{key:'done',none:false,items:[{title:'기존 업무',details:['완료'],dates:['2026-10-12'],collaborators:[{id:2,name:'직원2'}]}]},
  ...['progress','next','other','issues'].map(key=>({key,none:true,items:[]}))];

test('prompt carries project, period, guidelines and the current report without collaborator ids',()=>{
 const prompt=buildPrompt({project:'프로젝트 A',guidelines:'개조식으로 작성',week:'2026-10-12',sections});
 assert.match(prompt,/프로젝트 A/);
 assert.match(prompt,/2026-10-12 ~ 2026-10-18/);
 assert.match(prompt,/개조식으로 작성/);
 assert.match(prompt,/"title":"기존 업무"/);
 assert.doesNotMatch(prompt,/collaborators|직원2/);
});

test('fenced ChatGPT answers become five editor sections',()=>{
 const answer='정리했습니다.\n```json\n{"sections":[{"key":"done","items":[{"title":"API 개발","details":["- 로그인 완료","• 테스트"],"dates":["2026-10-13","2026-02-30","2026-10-13"]}]},{"key":"issues","items":[]}]}\n```\n확인해 주세요.';
 const result=parseAnswer(answer);
 assert.deepEqual(result.map(s=>s.key),['done','progress','next','other','issues']);
 assert.deepEqual(result[0].items,[{title:'API 개발',details:['로그인 완료','테스트'],dates:['2026-10-13']}]);
 assert.equal(result[0].none,false);
 assert.ok(result.slice(1).every(s=>s.none&&s.items.length===0));
});

test('bare arrays, Korean labels and string details are accepted',()=>{
 const result=parseAnswer('[{"key":"다음 주 계획","items":[{"title":"배포","details":"1. 서버 반영\\n2. 점검"}]}]');
 assert.deepEqual(result[2].items,[{title:'배포',details:['서버 반영','점검']}]);
});

test('unusable answers explain what to fix',()=>{
 assert.throws(()=>parseAnswer('JSON이 없습니다'),/JSON을 찾지 못했습니다/);
 assert.throws(()=>parseAnswer('{"sections": [}'),/형식이 올바르지 않습니다/);
 assert.throws(()=>parseAnswer('{"result":[]}'),/sections/);
 assert.throws(()=>parseAnswer('{"sections":[{"key":"unknown","items":[]}]}'),/항목을 찾지 못했습니다/);
 assert.throws(()=>parseAnswer('{"sections":[{"key":"done","items":[{"title":"","details":["내용"]}]}]}'),/제목이 없는 업무/);
});
