import {fileURLToPath} from 'node:url';
import {setTimeout as delay} from 'node:timers/promises';

const tools=fileURLToPath(new URL('../../../../services/tools/',import.meta.url));
const catalogFixture=fileURLToPath(new URL('../../../../services/tools/tests/fixtures.py',import.meta.url));

export async function startTools(launch,port){
 const python=tools+(process.platform==='win32'?'.venv/Scripts/python.exe':'.venv/bin/python');
 const child=launch(python,['-I','-B',catalogFixture,'--port',String(port)],tools);
 for(let i=0;i<150;i++){
  if(child.launchError)throw child.launchError;
  if(child.exitCode!==null)throw Error(child.logs());
  try{
   const response=await fetch('http://127.0.0.1:'+port+'/mcp',{method:'POST',headers:{'Content-Type':'application/json',Accept:'application/json, text/event-stream'},body:JSON.stringify({jsonrpc:'2.0',id:1,method:'tools/list',params:{}})});
   if(response.ok&&Array.isArray((await response.json()).result?.tools))return child;
  }catch{}
  await delay(100);
 }
 throw Error('Tools MCP fixture did not listen: '+child.logs());
}
