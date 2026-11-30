import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readEventStream,streamChat} from '../../src/services/search-stream.mjs';

test('UTF-8 byte splits, CRLF, comments and multiline event data',async()=>{
 const bytes=new TextEncoder().encode(': keepalive\r\nevent: delta\r\ndata: {\r\ndata: "text":"中文🧠"}\r\n\r\nevent: done\ndata: {}\n\n');
 const events=[];
 const body=new ReadableStream({start(controller){for(const byte of bytes)controller.enqueue(new Uint8Array([byte]));controller.close();}});
 await readEventStream(body,(kind,value)=>events.push([kind,value]));
 assert.deepEqual(events,[['delta',{text:'中文🧠'}],['done',{}]]);
});

test('streamChat rejects missing completion, server errors and HTTP errors',async()=>{
 const original=globalThis.fetch;
 try{
  for(const [body,status,pattern] of [
   ['event: delta\ndata: {"text":"预览"}\n\n',200,/提前结束/],
   ['event: error\ndata: {"error":"校验失败"}\n\n',200,/校验失败/],
   ['{"error":"请求无效"}',400,/请求无效/]
  ]){
   globalThis.fetch=async()=>new Response(body,{status,headers:{'Content-Type':status===200?'text/event-stream':'application/json'}});
   await assert.rejects(()=>streamChat('http://test',{},()=>{}),pattern);
  }
  globalThis.fetch=async()=>new Response('event: done\ndata: {"cached":true}\n\n',{headers:{'Content-Type':'text/event-stream'}});
  assert.deepEqual(await streamChat('http://test',{},()=>{}),{cached:true});
 }finally{globalThis.fetch=original;}
});

test('route cancellation aborts the in-flight chat request',async()=>{
 const original=globalThis.fetch,controller=new AbortController();
 try{
  globalThis.fetch=async(_url,options)=>new Promise((_resolve,reject)=>{
   options.signal.addEventListener('abort',()=>reject(new DOMException('Request aborted','AbortError')),{once:true});
  });
  const pending=streamChat('http://test',{},()=>{},controller.signal);
  controller.abort();
  await assert.rejects(pending,error=>error.name==='AbortError');
 }finally{globalThis.fetch=original;}
});
