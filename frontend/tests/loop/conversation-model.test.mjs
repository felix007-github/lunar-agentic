import test from 'node:test';
import assert from 'node:assert/strict';
import {conversations,conversationGraph} from '../../src/modules/loop/models/conversation-model.js';

const snapshot=(id,conversationId,category='unsampled')=>({id,source:{kind:'agent_run',recordId:'request-'+id},title:'相同标题',importedAt:'2026-11-11T10:00:00Z',revision:0,collection:{conversationId,category}});
const record=(id,steps,coverage='complete')=>({...snapshot(id,'chat'),messages:[{id:'u',role:'user',content:'问题 '+id},{id:'a',role:'assistant',content:'回答 '+id}],turns:[{requestId:'request-'+id,userMessageId:'u',assistantMessageId:'a',coverage,steps}]});

test('groups by actual conversation and preserves request order without merging equal titles',()=>{
 const cases=[snapshot('2','chat-a'),snapshot('1','chat-a','problem'),snapshot('3','chat-b'),snapshot('eval',null,'validation')];
 const state={business:{online:true,conversations:[{id:'chat-a',title:'相同标题',updatedAt:'2026-11-11T11:00:00Z',requestIds:['request-1','request-2']},{id:'chat-b',title:'相同标题',updatedAt:'2026-11-11T10:00:00Z',requestIds:['request-3']}]}};
 const grouped=conversations(state,cases);
 assert.equal(grouped.length,2);assert.deepEqual(grouped[0].cases.map(c=>c.id),['1','2']);assert.equal(grouped[0].issueCount,1);
 assert.equal(grouped.some(c=>c.cases.some(x=>x.id==='eval')),false);
});

test('only the business index defines the list; pending chats stay visible and historical snapshots cannot add rows',()=>{
 const cases=[snapshot('1','chat'),{...snapshot('old','chat'),source:{kind:'local_chat',recordId:'old'}},{...snapshot('import','chat'),source:{kind:'imported',recordId:'import'}},snapshot('orphan','deleted-chat'),snapshot('eval','chat','validation')];
 const index=[{id:'pending',title:'新的会话',updatedAt:'2026-11-12T11:00:00Z',requestIds:['pending-request']},{id:'chat',title:'业务标题',updatedAt:'2026-11-12T10:00:00Z',requestIds:['request-1']}];
 const groups=conversations({business:{online:true,conversations:index}},cases);
 assert.deepEqual(groups.map(c=>c.id),index.map(c=>c.id));assert.equal(groups[0].cases.length,0);assert.deepEqual(groups[0].requestIds,['pending-request']);
 assert.equal(groups[1].title,'业务标题');assert.deepEqual(groups[1].cases.map(c=>c.id),['1']);
});

test('offline uses a last-known business index and never reconstructs the list from unrelated snapshots',()=>{
 const cases=[snapshot('1','chat'),snapshot('2','chat'),snapshot('old',undefined)];
 assert.deepEqual(conversations({business:{online:false}},cases),[]);
 const groups=conversations({business:{online:false,conversations:[{id:'chat',title:'业务会话',updatedAt:'2026-11-11T10:00:00Z',requestIds:['request-1','request-2']}]}},cases);
 assert.equal(groups.length,1);assert.equal(groups[0].cases.length,2);
});

test('one conversation graph contains all recorded rounds and exact tool inputs and outputs',()=>{
 const steps=[{id:'understand',name:'理解问题',status:'success',input:{message:'问题'},output:{mode:'search'}},{id:'search',name:'检索资料',status:'error',durationMs:5,input:{filters:{}},output:{error:'timeout'}}];
 const graph=conversationGraph([record('1',steps),record('2',[],'missing')]);
 assert.equal(graph.groups.length,2);
 assert.equal(graph.nodes.filter(n=>n.title==='用户提问').length,2);
 assert.equal(graph.nodes.filter(n=>n.title==='助手回答').length,2);
 const search=graph.nodes.find(n=>n.title==='检索资料');assert.equal(search.status,'error');assert.deepEqual(search.data.step,steps[1]);
 assert.equal(graph.edges.filter(e=>e.label==='下一轮提问').length,1);
 for(const edge of graph.edges)assert.ok(graph.nodes.some(n=>n.id===edge.from)&&graph.nodes.some(n=>n.id===edge.to));
});

test('missing traces are marked unknown instead of inventing tool calls or success',()=>{
 const item=record('missing',[],'missing');item.turns=[];
 const graph=conversationGraph([item]);
 assert.deepEqual(graph.nodes.map(n=>n.title),['用户提问','部分执行记录缺失','助手回答']);
 assert.equal(graph.nodes[1].status,'unknown');assert.equal(graph.nodes[0].status,'recorded');
 assert.equal(conversationGraph([]).nodes.length,0);
});

test('executor metadata comes from each saved turn without changing real steps or labeling old turns',()=>{
 const steps=[{id:'search',name:'检索资料',status:'success',input:{filters:{}},output:{ids:['demo']}}];
 const current=record('new',steps),legacy=record('old',steps);
 const execution={engine:'langgraph',graph:'legal-search/v1',version:'1.2.22'};
 current.turns[0].execution=execution;
 const graph=conversationGraph([current,legacy]);
 assert.deepEqual(graph.nodes.find(n=>n.id==='turn-0:step-0').data.step,steps[0]);
 for(const node of graph.nodes.filter(n=>n.id.startsWith('turn-0:')))assert.deepEqual(node.data.execution,execution);
 for(const node of graph.nodes.filter(n=>n.id.startsWith('turn-1:')))assert.equal(Object.hasOwn(node.data,'execution'),false);
 assert.deepEqual(graph.nodes.map(n=>n.title),['用户提问','检索资料','助手回答','用户提问','检索资料','助手回答']);
 assert.deepEqual(current.turns[0].steps,steps);
});
