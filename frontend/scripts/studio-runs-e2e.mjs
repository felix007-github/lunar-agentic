import assert from 'node:assert/strict';
import {createServer as createNetServer} from 'node:net';
import {mkdirSync,writeFileSync,unlinkSync} from 'node:fs';
import {randomUUID} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {setTimeout as delay} from 'node:timers/promises';
import {createServer} from 'vite';
import puppeteer from 'puppeteer';
import {startCoreFixture} from './orchestrator-fixture.mjs';
import {startLunarApiFixture} from './lunar-api-fixture.mjs';

let documentId;
const html='<html><body>'+Array.from({length:80},(_,index)=>
  `<h2>Section ${index+1}</h2><p id="paragraph-${index}">`+`Section ${index+1} synthetic contract evidence. `.repeat(60)+'</p>').join('')+'</body></html>';
const directory=fileURLToPath(new URL(`../.cache/studio-runs-e2e/${randomUUID()}/`,import.meta.url));
mkdirSync(directory,{recursive:true});
async function freePort(){const server=createNetServer();await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const port=server.address().port;await new Promise(resolve=>server.close(resolve));return port;}
const apiPort=await freePort();
const apiUrl=`http://127.0.0.1:${apiPort}`;
let releaseMap;
const mapGate=new Promise(resolve=>{releaseMap=resolve;});
const requests=[],finishedChunks=[];
let activeMaps=0,maxMaps=0;
let firstMapRequestId,releaseLaterMap;
const laterMapFinished=new Promise(resolve=>{releaseLaterMap=resolve;});
const core=await startCoreFixture(async(request,response)=>{
  requests.push(request);
  let payload,releaseFirstMap=false;
  if(request.requestMode==='summary-chunk'){
    const firstMap=firstMapRequestId===undefined;
    if(firstMap)firstMapRequestId=request.requestId;
    activeMaps++;maxMaps=Math.max(maxMaps,activeMaps);
    await mapGate;
    if(firstMap)await new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>reject(Error('A later summary Map must complete while the first Map is held')),10000);
      laterMapFinished.then(()=>{clearTimeout(timer);resolve();});
    });
    activeMaps--;finishedChunks.push(request.requestId);
    releaseFirstMap=!firstMap;
    payload={kind:'summary-chunk',...request.summaryChunk,
      overview:`Part ${request.summaryChunk.chunkIndex}`,keyPoints:[`Evidence ${request.summaryChunk.chunkIndex}`]};
  }else{
    assert.equal(request.requestMode,'summary-reduce');
    const parts=request.context.documentSummaryParts;
    assert.deepEqual(parts.map(part=>part.chunkIndex),Array.from({length:parts.length},(_,index)=>index+1));
    assert.ok(parts.length>1,'The real editor must use Map/Reduce for the full large document');
    payload={kind:'proposal',proposal:{protocolVersion:request.protocolVersion,offsetUnit:request.offsetUnit,
      requestId:request.requestId,proposalId:'proposal-'+request.requestId,baseVersion:request.baseVersion,
      summary:'Insert the full document summary',operations:[{operationId:'summary-operation',type:'upsert_summary',
        templateId:'document-summary-v1',value:{title:'Content Summary',overview:'Summary across all sections.',
          keyPoints:parts.map(part=>part.overview)}}]}};
  }
  response.end(JSON.stringify({type:'result',payload})+'\n',()=>{if(releaseFirstMap)releaseLaterMap();});
});
const vite=await createServer({
  configFile:fileURLToPath(new URL('../vite.config.ts',import.meta.url)),
  cacheDir:fileURLToPath(new URL('../node_modules/.vite-e2e/studio-runs',import.meta.url)),
  logLevel:'error',server:{host:'127.0.0.1',port:0,strictPort:false,proxy:{'/api':{target:apiUrl,changeOrigin:true}}},
  define:{'import.meta.env.VITE_AI_EDITOR_ENDPOINT':JSON.stringify('/api/ai-editor/chat'),
    'import.meta.env.VITE_AI_RETRIEVAL_ENDPOINT':JSON.stringify('/unused-retrieval'),
    'import.meta.env.VITE_RSI_API_URL':JSON.stringify('/api/rsi'), 'import.meta.env.VITE_CORE_API_URL':JSON.stringify('/api'), 'import.meta.env.VITE_API_URL':JSON.stringify('/api')},
});
let browser,backend;
async function read(url){const response=await fetch(url,{signal:AbortSignal.timeout(3000)});if(!response.ok)throw Error(`HTTP ${response.status}: ${url}`);return response.json();}
async function eventually(work){let last;for(let index=0;index<160;index++){try{return await work();}catch(error){last=error;}await delay(100);}throw last;}
const localRun=id=>read(apiUrl+'/api/ai-editor/runs/'+encodeURIComponent(id));
async function collected(id,status){return eventually(async()=>{const run=await read(apiUrl+'/api/rsi/runs/'+encodeURIComponent(id)+'?application=studio');assert.equal(run.status,status);return run;});}
async function summary(page){
  await page.bringToFront();
  await page.waitForSelector('[data-testid="ai-editor-instruction"]:not(:disabled)');
  await page.click('[aria-label="Open assistant tools"]');
  await page.locator('[data-testid="ai-editor-generate-summary"]').click();
}
async function lastRun(page){return eventually(async()=>{
  const value=await page.$$eval('[data-studio-run-id]',links=>links.map(link=>({id:link.dataset.studioRunId,url:link.href})).at(-1));
  assert.ok(value?.id);return value;
});}
try{
  await vite.listen();const origin=new URL(vite.resolvedUrls.local[0]).origin;
  const backendOptions={mode:'studio',origin,port:apiPort,providerUrl:core.url,dataDir:directory+'api'};
  backend=await startLunarApiFixture(backendOptions);
  const files=new FormData();files.append('files',new Blob(['%PDF-1.4\n%%EOF'],{type:'application/pdf'}),'Synthetic.pdf');files.append('files',new Blob([html],{type:'text/html'}),'Large contract.html');
  const uploaded=await fetch(apiUrl+'/api/files',{method:'POST',headers:{Origin:origin},body:files}).then(response=>response.json());
  const saved=await fetch(apiUrl+'/api/review-cases',{method:'POST',headers:{Origin:origin,'Content-Type':'application/json'},body:JSON.stringify({pdf_file_id:uploaded.files.find(file=>file.content_type==='application/pdf').file_id,html_file_id:uploaded.files.find(file=>file.content_type==='text/html').file_id})}).then(response=>response.json());
  documentId=saved.review_case_id;assert.ok(documentId);
  browser=await puppeteer.launch({headless:'shell',timeout:120000});
  const studio=await browser.newPage(),errors=[],uiPosts=[];
  studio.setDefaultTimeout(60000);
  studio.on('pageerror',error=>errors.push(error.message));
  await studio.setViewport({width:1600,height:1100});
  studio.on('request',request=>{if(new URL(request.url()).pathname===`/api/review-cases/${documentId}/html`&&request.method()==='PUT')uiPosts.push(request.method());});
  await studio.goto(origin+'/human-loop/'+documentId,{waitUntil:'domcontentloaded'});
  await studio.waitForSelector('.ProseMirror');
  await summary(studio);
  await eventually(()=>{assert.ok(requests.some(request=>request.requestMode==='summary-chunk'));});
  const first=await lastRun(studio);
  assert.equal(new URL(first.url).searchParams.get('task'),first.id);
  const popup=browser.waitForTarget(target=>target.url()===first.url);
  await studio.click(`[data-studio-run-id="${first.id}"]`);
  const loop=await(await popup).page();loop.setDefaultTimeout(60000);
  loop.on('pageerror',error=>errors.push(error.message));
  await collected(first.id,'running');
  await loop.waitForSelector('[data-run-status="running"]');
  await loop.waitForSelector('[data-step-id]');
  assert.match(await loop.$eval('[data-run-executor]',element=>element.textContent),/studio-workflow/);
  assert.equal(await loop.$('#improve-request'),null);
  assert.equal(await studio.$('[data-testid="ai-editor-preview"]'),null,'observing the run must not fabricate a proposal');
  releaseMap();
  await studio.waitForSelector('[data-testid="ai-editor-preview"]');
  const waiting=await eventually(async()=>{const run=await localRun(first.id);assert.equal(run.status,'waiting_for_user');return run;});
  const mapSteps=waiting.steps.filter(step=>step.kind==='summary-chunk');
  assert.ok(mapSteps.length>1);
  assert.equal(mapSteps.length,requests.filter(request=>request.requestMode==='summary-chunk').length);
  assert.equal(waiting.steps.filter(step=>step.kind==='summary-reduce').length,1);
  assert.ok(maxMaps<=4);
  assert.notEqual(finishedChunks[0],requests.find(request=>request.requestMode==='summary-chunk').requestId,'Map completion may be unordered');
  const index=await read(apiUrl+'/api/ai-editor/runs?documentId='+documentId);
  assert.equal(index.items.length,1,'All Map and Reduce RPCs belong to one root run');
  await collected(first.id,'waiting_for_user');
  await loop.reload({waitUntil:'domcontentloaded'});await loop.waitForSelector('[data-run-status="waiting_for_user"]');
  const modelCount=requests.length;
  await loop.reload({waitUntil:'domcontentloaded'});await loop.waitForSelector('[data-run-status="waiting_for_user"]');
  assert.equal(requests.length,modelCount,'Loop reads must never invoke a model');
  await studio.click('[data-testid="ai-editor-accept"]');
  await collected(first.id,'completed');
  await loop.reload({waitUntil:'domcontentloaded'});await loop.waitForSelector('[data-artifact-status="accepted"]');
  assert.match(await loop.$eval('[data-artifact-status="accepted"]',element=>element.textContent),/已应用到编辑器.*文件保存未记录/);
  assert.deepEqual(uiPosts,[],'Accepting a proposal must not claim to save the document');
  await studio.reload({waitUntil:'domcontentloaded'});await studio.waitForSelector(`[data-studio-run-id="${first.id}"]`);
  assert.equal(await studio.$eval(`[data-studio-run-id="${first.id}"]`,link=>link.href),first.url);
  assert.equal(requests.length,modelCount,'Reloading display history must not replay the workflow');
  await loop.click('[data-run-document]');await loop.waitForSelector('.ProseMirror');
  assert.equal(new URL(loop.url()).pathname,'/human-loop/'+documentId);
  await loop.close();

  await summary(studio);await studio.waitForSelector('[data-testid="ai-editor-preview"]');
  const second=await lastRun(studio);assert.notEqual(second.id,first.id);
  await studio.click('[data-testid="ai-editor-reject"]');
  const rejected=await eventually(async()=>{const run=await localRun(second.id);assert.equal(run.artifacts[0].status,'rejected');return run;});
  assert.equal(rejected.status,'completed');
  const observer=await browser.newPage();observer.setDefaultTimeout(60000);await observer.setViewport({width:1600,height:1100});
  await collected(second.id,'completed');await observer.goto(second.url,{waitUntil:'domcontentloaded'});
  await observer.waitForSelector('[data-artifact-status="rejected"]');

  writeFileSync(directory+'api/sink-offline','offline');
  await summary(studio);await studio.waitForSelector('[data-testid="ai-editor-preview"]');
  const third=await lastRun(studio);assert.notEqual(third.id,second.id);
  await studio.$eval('.ProseMirror',element=>{const range=document.createRange();range.selectNodeContents(element);range.collapse(false);const selection=getSelection();selection.removeAllRanges();selection.addRange(range);element.focus();document.dispatchEvent(new Event('selectionchange',{bubbles:true}));});
  await studio.keyboard.type('!');
  await studio.waitForSelector('[data-testid="ai-editor-preview-stale"]');
  assert.equal(await studio.$eval('[data-testid="ai-editor-accept"]',button=>button.disabled),true);
  const obsolete=await eventually(async()=>{const run=await localRun(third.id);assert.equal(run.artifacts[0].status,'obsolete');return run;});
  assert.equal(obsolete.status,'completed');
  assert.equal(obsolete.steps.find(step=>step.kind==='human-review').status,'skipped');
  const callsBeforeDelivery=requests.length;
  unlinkSync(directory+'api/sink-offline');
  const delivered=await collected(third.id,'completed');assert.equal(delivered.artifacts[0].status,'obsolete');
  await observer.goto(third.url,{waitUntil:'domcontentloaded'});await observer.waitForSelector('[data-artifact-status="obsolete"]');
  await observer.screenshot({path:directory+'studio-loop-runs.png',fullPage:true,waitForFonts:false});
  await observer.setViewport({width:390,height:844});
  assert.equal(await observer.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,'Mobile runs view cannot overflow horizontally');
  await observer.screenshot({path:directory+'studio-loop-runs-mobile.png',fullPage:true,waitForFonts:false});
  assert.equal(requests.length,callsBeforeDelivery,'Offline outbox delivery and Loop reads cannot rerun a model');
  assert.equal((await read(apiUrl+'/api/ai-editor/runs?documentId='+documentId)).items.length,3);
  await backend.close();backend=await startLunarApiFixture(backendOptions);
  await observer.reload({waitUntil:'domcontentloaded'});await observer.waitForSelector('[data-artifact-status="obsolete"]');
  assert.equal(requests.length,callsBeforeDelivery,'Restarting the single API never replays Studio model work');
  assert.deepEqual(errors,[]);core.check();
  console.log('PASS: one real Lunar API, real documents/chat storage, Studio Map/Reduce root run, pending observation, accepted/rejected/obsolete decisions, persisted run links, return to document, read-only Loop and controlled projection failure/backfill and full API restart. No real AI calls.');
  console.log('Artifacts: '+directory);
}catch(error){console.error('Lunar API:',backend?.logs());
  console.error('Map order:',JSON.stringify({started:requests.filter(request=>request.requestMode==='summary-chunk').map(request=>({requestId:request.requestId,chunkIndex:request.summaryChunk.chunkIndex})),finished:finishedChunks}));
  if(browser)for(const page of await browser.pages()){console.error('PAGE',page.url(),await page.evaluate(()=>document.body.innerText.slice(0,2200)).catch(()=>''));}
  throw error;}
finally{releaseMap();releaseLaterMap();await browser?.close();await vite.close();await backend?.close();await core.close();core.check();}
