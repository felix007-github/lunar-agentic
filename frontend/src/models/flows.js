export const labels={understand_question:'理解用户问题',search_documents:'检索法律资料',open_documents:'读取资料原文',check_scope:'核对地区与年份',compose_summary:'生成引用总结',execution_error:'执行失败'};
const node=(id,title,description,x,y,data={},status='definition')=>({id,title,description,x,y,data,status});
const edge=(from,to,label='下一步',active=false)=>({from,to,label,active});
export function overview(skill){
 const steps=skill?.steps || [{tool:'search_documents'},{tool:'open_documents'},{tool:'compose_summary'}];
 const nodes=[node('input','用户提问','带上当前会话的上下文',40,70,{说明:'问题与历史对话进入业务 Agent。'}),node('understand','理解问题','模型提取意图和检索条件',340,70,{说明:'业务代码先理解问题，再决定检索或直接回复。'}),node('branch','需要检索资料？','根据问题理解结果分支',640,70,{说明:'无需检索时直接回复；需要资料时执行当前 skill。'})];
 const positions=[[940,70],[940,310],[640,310],[340,310]];
 steps.forEach((s,i)=>{const [x,y]=positions[i] || [40,550+i*150];nodes.push(node('tool-'+i,labels[s.tool]||s.tool,s.tool==='search_documents'?(s.bindConstraints?'绑定主题、地区和年份':'当前仅按主题检索'):'当前 skill 配置的执行步骤',x,y,s));});
 const edges=[edge('input','understand'),edge('understand','branch'),edge('branch','tool-0','需要检索')];
 steps.forEach((s,i)=>{if(i)edges.push(edge('tool-'+(i-1),'tool-'+i));});
 nodes.push(node('reply','返回回答','回答、资料引用及执行轨迹',40,550,{说明:'回复保存到会话，业务执行记录上报至 RSI 采集与审核。'}));
 edges.push(edge('tool-'+(steps.length-1),'reply','完成'),{...edge('branch','reply','无需检索 · 直接回复'),route:'bottom'});
 return {nodes,edges,width:1240,height:740,note:skill?`当前业务配置：${skill.name || skill.id} · ${skill.id}。此图说明流程定义，不代表某次执行结果。`:'业务配置尚未加载，展示现有代码的基础流程示意。'};
}
export function execution(result){
 if(!result?.trace?.length)return {nodes:[],edges:[],width:1240,height:700,note:'尚无执行轨迹，请选择一条真实业务请求或改进过程中的重放记录。'};
 const nodes=result.trace.map((step,i)=>{const row=Math.floor(i/4),column=row%2?3-i%4:i%4;return node('step-'+i,step.name||labels[step.kind]||step.kind||'执行步骤',step.durationMs==null?'未记录耗时':`${step.durationMs} ms`,40+column*300,70+row*230,{步骤:step,请求编号:result.id,流程版本:result.skillId},step.status||'unknown');});
 return {nodes,edges:nodes.slice(1).map((n,i)=>edge(nodes[i].id,n.id,'执行顺序',true)),width:1240,height:Math.max(700,Math.ceil(nodes.length/4)*230+80),note:`真实请求 ${result.id} · ${result.traceCoverage==='partial'?'部分轨迹：只显示已记录的步骤，不补全缺失步骤。':'按保存的执行顺序展示；未记录的步骤不推断。'}`};
}
export function improvement(run){
 const before=run?.pairs?.[0]?.before,candidate=run?.candidate,pairs=run?.pairs||[],gate=run?.gate;
 const status=run?.status;
 const recorded=Boolean(run),validated=pairs.length===4&&pairs.every(p=>p.after);
 const stage=run?.stage||'';
 const done=condition=>!run?'definition':condition?'success':'pending';
 const nodes=[
  node('source','选取问题请求','实际问题队列 / 固定合成场景',40,70,{来源:run?.source||'固定合成场景',任务:run?.tasks},done(recorded)),
  node('replay','重放原问题','用基础版本复现执行结果',340,70,{基础流程:run?.baseSkill,执行结果:before},before?'success':status==='running'&&!candidate&&!stage.includes('RSI')?'running':done(false)),
  node('check','是否复现检查失败？','固定程序检查，非法律准确性判断',640,70,{检查:before?.evaluation},done(!!before)),
  node('propose','RSI 提出候选流程','分析轨迹，调整受控工具步骤',940,70,{模型:run?.model,模型调用:run?.proposalTrace,候选:candidate},candidate?'success':status==='running'&&stage.includes('RSI')?'running':status==='failed'&&stage.includes('RSI')?'error':done(false)),
  node('validate','执行改前 / 改后回归','原问题 + 3 个未提供给 RSI 的场景',940,310,{场景:pairs,说明:'会先执行其他场景的基础版本，再执行各场景的候选版本。'},validated?'success':status==='running'&&candidate?'running':done(false)),
  node('gate','是否通过发布门槛？','检查通过、无退步、留出场景改善',640,310,{发布门槛:gate},done(!!gate)),
  node('publish','发布候选 skill','带版本检查提交至业务服务',340,310,{候选:candidate,结果:run?.reason},status==='published'?'success':status==='publishing'?'running':status==='publish_unknown'?'unknown':done(false)),
  node('use','后续请求使用新流程','需核对实际请求与当前业务版本',40,310,{候选版本:candidate?.id,说明:'这是发布后的使用环节。仅凭发布成功不推断已发生后续调用，也不推断此版本当前仍生效。'},done(false)),
  node('keep','保留原流程','未复现问题，或候选未通过门槛',640,550,{原因:run?.reason},done(['no_issue','rejected'].includes(status))),
 ];
 const edges=[edge('source','replay','重放',!!before),edge('replay','check','完成检查',!!before),edge('check','propose','复现失败',!!candidate),{...edge('check','keep','未复现失败',status==='no_issue'),route:'side'},edge('propose','validate','生成候选',!!candidate),edge('validate','gate','完成回归',!!gate),edge('gate','publish','通过',gate?.passed===true),edge('gate','keep','未通过',gate?.passed===false),edge('publish','use','发布成功',status==='published')];
 return {nodes,edges,width:1240,height:740,note:run?`改进记录 ${run.id} · ${stage || '阶段未记录'}${['failed','interrupted','publish_unknown'].includes(status)?' · '+(run.reason||status):''}`:'闭环逻辑示意。选择改进记录后，以保存的证据标注实际执行路径。'};
}

/** @type {Record<string, string>} */
export const flowNodeStatuses = { recorded: '已采集', success: '执行成功', running: '执行中', pending: '待执行 / 未记录', error: '执行失败', failed: '执行失败', skipped: '已跳过', unknown: '未确认', definition: '流程定义' };
/** @type {Record<string, string>} */
export const improvementStatuses = { published: '已发布', running: '执行中', queued: '等待开始', publishing: '发布中', rejected: '未通过验证', no_issue: '未复现失败', failed: '执行失败', interrupted: '已中断', publish_unknown: '发布待确认' };
