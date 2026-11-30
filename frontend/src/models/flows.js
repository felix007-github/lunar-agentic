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
 nodes.push(node('reply','返回回答','回答、资料引用及执行轨迹',40,550,{说明:'回复保存到会话，业务执行记录保存在本地，可查看实际执行过程。'}));
 edges.push(edge('tool-'+(steps.length-1),'reply','完成'),{...edge('branch','reply','无需检索 · 直接回复'),route:'bottom'});
 return {nodes,edges,width:1240,height:740,note:skill?`当前业务配置：${skill.name || skill.id} · ${skill.id}。此图说明流程定义，不代表某次执行结果。`:'业务配置尚未加载，展示现有代码的基础流程示意。'};
}
export function execution(result){
 if(!result?.trace?.length)return {nodes:[],edges:[],width:1240,height:700,note:'尚无执行轨迹，请选择一条真实业务请求。'};
 const nodes=result.trace.map((step,i)=>{const row=Math.floor(i/4),column=row%2?3-i%4:i%4;return node('step-'+i,step.name||labels[step.kind]||step.kind||'执行步骤',step.durationMs==null?'未记录耗时':`${step.durationMs} ms`,40+column*300,70+row*230,{步骤:step,请求编号:result.id,流程版本:result.skillId},step.status||'unknown');});
 return {nodes,edges:nodes.slice(1).map((n,i)=>edge(nodes[i].id,n.id,'执行顺序',true)),width:1240,height:Math.max(700,Math.ceil(nodes.length/4)*230+80),note:`真实请求 ${result.id} · ${result.traceCoverage==='partial'?'部分轨迹：只显示已记录的步骤，不补全缺失步骤。':'按保存的执行顺序展示；未记录的步骤不推断。'}`};
}
/** @type {Record<string, string>} */
export const flowNodeStatuses = { recorded: '已采集', success: '执行成功', running: '执行中', pending: '待执行 / 未记录', error: '执行失败', failed: '执行失败', skipped: '已跳过', unknown: '未确认', definition: '流程定义' };
/** @type {Record<string, string>} */
