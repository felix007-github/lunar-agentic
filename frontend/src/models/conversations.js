// The business conversation index is authoritative; snapshots only supply flows.
export function conversations(state,cases){
 const index=state?.business?.conversations||[];
 const businessCases=cases.filter(c=>c.source.kind==='agent_run'&&c.collection?.category!=='validation');
 const byRequest=new Map(businessCases.map(c=>[c.source.recordId,c]));
 return index.map(chat=>{
  const selected=Array.isArray(chat.requestIds)?chat.requestIds.map(id=>byRequest.get(id)).filter(Boolean):businessCases.filter(c=>c.collection?.conversationId===chat.id);
  return {id:chat.id,title:chat.title,updatedAt:chat.updatedAt,cases:selected,kind:'conversation',
          requestIds:chat.requestIds||selected.map(c=>c.source.recordId),
          issueCount:selected.filter(c=>['problem','correction'].includes(c.collection?.category)).length};
 });
}
export function conversationGraph(records){
 const nodes=[],edges=[],groups=[];let y=55,previousAnswer;
 for(const record of records){
  const messages=record.messages,byId=new Map(messages.map(m=>[m.id,m]));
  for(let i=0;i<messages.length;i++){
   const answer=messages[i];if(answer.role!=='assistant')continue;
   const turn=record.turns.find(t=>t.assistantMessageId===answer.id);
   const question=turn?byId.get(turn.userMessageId):messages.slice(0,i).findLast(m=>m.role==='user');
   const requestId=turn?.requestId||record.source.recordId,prefix='turn-'+groups.length,context={caseId:record.id,requestId,question,answer,collection:record.collection,importedAt:record.importedAt,...(turn?.execution?{execution:turn.execution}:{})};
   const steps=[{id:prefix+':question',title:'用户提问',description:question?.content||'原问题未记录',status:question?'recorded':'unknown',data:{...context,message:question}}];
   for(const [j,step] of (turn?.steps||[]).entries())steps.push({id:prefix+':step-'+j,title:step.name,description:step.durationMs==null?'未记录耗时':step.durationMs+' ms',status:step.status||'unknown',data:{...context,step}});
   if(!turn||turn.coverage!=='complete')steps.push({id:prefix+':missing',title:'部分执行记录缺失',description:'只展示已采集步骤，缺失部分不推断。',status:'unknown',data:{...context,note:'这轮记录没有覆盖完整执行过程。'}});
   const reply={id:prefix+':answer',title:'助手回答',description:answer.content,status:'recorded',data:{...context,message:answer}};steps.push(reply);
   groups.push({id:prefix,title:'第 '+(groups.length+1)+' 轮',description:question?.content||'原问题未记录',y:y-30});
   steps.forEach((n,j)=>{const row=Math.floor(j/3),column=row%2?2-j%3:j%3;n.x=40+column*300;n.y=y+row*210;nodes.push(n);if(j)edges.push({from:steps[j-1].id,to:n.id,label:'',active:true});});
   if(previousAnswer)edges.push({from:previousAnswer,to:steps[0].id,label:'下一轮提问',active:true,route:'round'});
   previousAnswer=reply.id;y+=Math.ceil(steps.length/3)*210+55;
  }
 }
 return {nodes,edges,groups,width:900,height:Math.max(440,y-15),note:groups.length?groups.length+' 轮已采集对话 · 仅展示保存的实际步骤':'这段对话尚无已采集的回答。'};
}
