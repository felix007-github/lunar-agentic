import { authenticatedFetch } from './authenticated-fetch.mjs';

export function committedAssistantMessage(receipt,requestId){
 const message=receipt.assistantMessage;
 return message?.id==='assistant:'+requestId&&message.requestId===requestId&&
  message.role==='assistant'&&message.status==='complete'&&typeof message.content==='string'
  ? message : undefined;
}

/** Consume UTF-8 SSE across arbitrary network chunk boundaries. */
export async function readEventStream(body,onEvent){
 if(!body)throw Error('响应没有可读取的数据流。');
 const reader=body.getReader(),decoder=new TextDecoder();let buffer='',kind='message',data=[],size=0,stopped=false;
 async function dispatch(){
  if(!data.length){kind='message';return;}
  const type=kind,text=data.join('\n');kind='message';data=[];size=0;
  if(await onEvent(type,JSON.parse(text))===false)stopped=true;
 }
 async function line(value){
  if(value.endsWith('\r'))value=value.slice(0,-1);
  if(!value){await dispatch();return;}
  if(value.startsWith(':'))return;
  const colon=value.indexOf(':'),field=colon<0?value:value.slice(0,colon);
  let content=colon<0?'':value.slice(colon+1);if(content.startsWith(' '))content=content.slice(1);
  if(field==='event')kind=content;
  if(field==='data'){size+=content.length;if(size>2_000_000)throw Error('流式事件过大。');data.push(content);}
 }
 try{
  while(!stopped){
   const {done,value}=await reader.read();buffer+=decoder.decode(value,{stream:!done});
   let index;
   while(!stopped&&(index=buffer.indexOf('\n'))>=0){const value=buffer.slice(0,index);buffer=buffer.slice(index+1);await line(value);}
   if(buffer.length>2_000_000)throw Error('流式事件过大。');
   if(done){if(!stopped&&buffer)await line(buffer);if(!stopped)await dispatch();break;}
  }
 }finally{try{await reader.cancel();}catch{}reader.releaseLock();}
}

export async function streamChat(url,payload,onEvent,signal,onDone){
 const response=await authenticatedFetch(url,{signal,method:'POST',headers:{'Content-Type':'application/json','Accept':'text/event-stream'},body:JSON.stringify(payload)});
 if(!response.ok){let value;try{value=await response.json();}catch{}throw Error(value?.error||`请求失败（HTTP ${response.status}）`);}
 // Older servers may still return one validated JSON response.
 if(!response.headers.get('content-type')?.includes('text/event-stream'))return response.json();
 let result;
 await readEventStream(response.body,async(kind,value)=>{
  if(kind==='error')throw Error(value.error||'流式回复失败。');
  if(kind==='done'){result=value;onDone?.();return false;}
  await onEvent(kind,value);
 });
 if(!result)throw Error('连接提前结束，本轮回复未确认完成。请刷新会话查看实际状态。');
 return result;
}
