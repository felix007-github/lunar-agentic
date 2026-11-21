import test from 'node:test';
import assert from 'node:assert/strict';
import {overview,execution,improvement} from '../../src/modules/loop/models/flow-model.js';
test('overview follows configured tools rather than inventing extra steps',()=>{
 const graph=overview({id:'v1',steps:[{tool:'search_documents',bindConstraints:true},{tool:'open_documents'},{tool:'compose_summary'}]});
 assert.equal(graph.nodes.filter(n=>n.id.startsWith('tool-')).length,3);
 assert.equal(graph.nodes.find(n=>n.title==='核对地区与年份'),undefined);
 assert.ok(graph.nodes.every(n=>n.status==='definition'));
 for(const e of graph.edges)assert.ok(graph.nodes.some(n=>n.id===e.from)&&graph.nodes.some(n=>n.id===e.to));
});
test('execution preserves trace ordering, failures and missing durations',()=>{
 const trace=[{kind:'understand_question',status:'success',input:{text:'a'}},{kind:'execution_error',status:'error',output:{error:'bad'}}];
 const graph=execution({id:'request',trace,traceCoverage:'partial'});
 assert.deepEqual(graph.nodes.map(n=>n.data.步骤),trace);
 assert.equal(graph.nodes[1].status,'error');assert.match(graph.note,/部分轨迹/);
 assert.equal(execution().nodes.length,0);
});
test('improvement distinguishes definition, no-issue, rejected and published paths',()=>{
 assert.ok(improvement().nodes.every(n=>n.status==='definition'));
 const no=improvement({id:'a',status:'no_issue',pairs:[{before:{evaluation:{passed:true}}}]});
 assert.equal(no.nodes.find(n=>n.id==='keep').status,'success');assert.equal(no.nodes.find(n=>n.id==='propose').status,'pending');
 const rejected=improvement({id:'b',status:'rejected',gate:{passed:false},candidate:{id:'v2'}});
 assert.equal(rejected.edges.find(e=>e.from==='gate'&&e.to==='keep').active,true);
 assert.equal(rejected.nodes.find(n=>n.id==='publish').status,'pending');
 const published=improvement({id:'c',status:'published',gate:{passed:true},candidate:{id:'v2'}});
 assert.equal(published.nodes.find(n=>n.id==='publish').status,'success');
 const unknown=improvement({id:'d',status:'publish_unknown',candidate:{id:'v2'}});
 assert.equal(unknown.nodes.find(n=>n.id==='publish').status,'unknown');
});
