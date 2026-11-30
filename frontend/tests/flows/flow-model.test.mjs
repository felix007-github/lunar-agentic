import test from 'node:test';
import assert from 'node:assert/strict';
import {overview,execution} from '../../src/models/flows.js';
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
