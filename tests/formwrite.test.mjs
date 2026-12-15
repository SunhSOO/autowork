// 내 양식으로 쓰기(automation/formwrite.js): AI에게 보내는 요청 글과 파일 이름 다듬기.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

function load(){
  const src=readFileSync(new URL('../automation/formwrite.js',import.meta.url),'utf8');
  const ctx={document:{createElement:()=>({}),head:{appendChild(){}}}};
  vm.createContext(ctx);vm.runInContext(src+';this.fwMessage=fwMessage;this.fwName=fwName;this.fwOk=fwOk;this.fwWhy=fwWhy;',ctx);
  return ctx;
}
test('파일 이름은 날짜 머리와 「양식」을 뗀다',()=>{
  const {fwName}=load();
  assert.equal(fwName('2026-12-15_착수보고서_양식.hwpx'),'착수보고서');
  assert.equal(fwName('(양식) 결과보고서.hwpx'),'결과보고서');
  assert.equal(fwName('양식.hwpx'),'문서');
});
test('한글 hwp 는 hwpx 로 바꿔 올리라고 안내한다',()=>{
  const {fwOk,fwWhy}=load();
  assert.ok(fwOk({name:'a.HWPX'}));assert.ok(!fwOk({name:'a.hwp'}));
  assert.match(fwWhy({name:'a.hwp'}),/HWPX/);assert.match(fwWhy({name:'a.docx'}),/\.hwpx/);
});
test('요청 글에 양식·이름·참고 자료·내용과 도구 순서가 들어간다',()=>{
  const {fwMessage}=load();
  const m=fwMessage({form:'01_수신원본/2026-12-15_착수.hwpx',refs:['01_수신원본/회의록.pdf'],text:'사업명: 정수장',textFile:'',name:'착수보고서',useRecords:false});
  assert.match(m,/양식: 01_수신원본\/2026-12-15_착수\.hwpx/);assert.match(m,/만들 파일 이름: 착수보고서/);
  assert.match(m,/참고 자료: 01_수신원본\/회의록\.pdf/);assert.match(m,/사업명: 정수장/);assert.match(m,/일봄 기록에서 더 찾아 넣지 마/);
  assert.ok(m.indexOf('work_form_outline')<m.indexOf('work_form_write'));assert.match(m,/지어내지 말고/);
  const long=fwMessage({form:'x.hwpx',refs:[],text:'',textFile:'01_수신원본/내용.txt',name:'a',useRecords:true});
  assert.match(long,/넣을 내용: 01_수신원본\/내용\.txt 파일/);assert.match(long,/찾아 채워도 돼/);
});
