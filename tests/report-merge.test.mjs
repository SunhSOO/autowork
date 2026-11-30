import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mergeSections} from '../static/report-merge.mjs';

test('merging retains distinct task dates without inventing intermediate days',()=>{
 const section=dates=>[{key:'done',none:false,items:[{title:'업무',details:[],dates}]}];
 const local=section(['2026-10-14']), remote=section(['2026-10-12']);
 const before=JSON.stringify([local,remote]);
 const result=mergeSections(local,remote);
 assert.deepEqual(result[0].items[0].dates,['2026-10-12','2026-10-14']);
 assert.equal(JSON.stringify([local,remote]),before);
});

test('merging preserves both editors work without mutating inputs or dropping details',()=>{
 const local=[{key:'done',none:false,items:[{title:'검토',details:['웹에서 추가한 내용']},{title:'지원',details:['현장 지원']}]}];
 const remote=[{key:'done',none:false,items:[{title:'검토',details:['Claude가 찾은 내용']}]}];
 const before=JSON.stringify([local,remote]);
 const result=mergeSections(local,remote);
 assert.deepEqual(result[0].items,[{title:'검토',details:['Claude가 찾은 내용','웹에서 추가한 내용']},{title:'지원',details:['현장 지원']}]);
 assert.equal(JSON.stringify([local,remote]),before);
 assert.deepEqual(mergeSections(result,result),result);
});

test('empty merged sections automatically become none',()=>{
 assert.equal(mergeSections([{key:'issues',none:false,items:[]}],[{key:'issues',none:true,items:[]}])[0].none,true);
});

test('merging retains collaborators from both drafts',()=>{
 const section=people=>[{key:'done',none:false,items:[{title:'협업',details:[],collaborators:people}]}];
 const result=mergeSections(section([{id:2,name:'직원2'}]),section([{id:3,name:'직원3'}]));
 assert.deepEqual(result[0].items[0].collaborators,[{id:3,name:'직원3'},{id:2,name:'직원2'}]);
});
