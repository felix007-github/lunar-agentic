import { startLunarApiFixture, stopFixtureProcess } from '../../scripts/lunar-api-fixture.mjs';
import puppeteer from 'puppeteer';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {mkdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {randomUUID} from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';
import {startTools} from './tools.fixture.mjs';
import {viteFixtureArgs} from './vite.fixture.mjs';
const rsi=fileURLToPath(new URL('../../../services/lunar-api/',import.meta.url)),business=fileURLToPath(new URL('../../../services/lunar-api/',import.meta.url)),consoleApp=fileURLToPath(new URL('../../',import.meta.url)),searchApp=consoleApp;
async function port(){const s=createServer();await new Promise(r=>s.listen(0,'127.0.0.1',r));const n=s.address().port;await new Promise(r=>s.close(r));return n;}
const searchPort=await port(),rsiPort=await port(),businessPort=await port(),toolsPort=await port(),id=randomUUID();
const rsiDir=rsi+'.cache/agent-browser/'+id,businessDir=business+'.cache/browser/'+id;mkdirSync(rsiDir,{recursive:true});mkdirSync(businessDir,{recursive:true});
const consoleUI='http://127.0.0.1:'+searchPort,searchUI=consoleUI;
const env={...process.env,LUNAR_API_PORT:String(businessPort),LUNAR_FRONTEND_PORT:String(searchPort),RSI_API_URL:'http://127.0.0.1:'+businessPort};
const children=[];let browser, backend;
function launch(command,args,cwd){const child=spawn(command,args,{cwd,env,windowsHide:true,stdio:['ignore','pipe','pipe']});children.push(child);let log='';child.stdout.on('data',x=>log+=x);child.stderr.on('data',x=>log+=x);child.on('error',e=>child.launchError=e);child.logs=()=>log;return child;}
async function ready(url,child){for(let i=0;i<200;i++){if(child.launchError)throw child.launchError;if(child.exitCode!==null)throw Error(child.logs());try{if((await fetch(url)).ok)return;}catch{}await delay(100);}throw Error(child.logs());}
async function stop(child){ await stopFixtureProcess(child); }
try{
 await startTools(launch,toolsPort);
 backend=await startLunarApiFixture({mode:'agent',origin:consoleUI,port:businessPort,dataDir:businessDir,toolsUrl:'http://127.0.0.1:'+toolsPort+'/mcp'});
 const searchFront=launch(process.execPath,viteFixtureArgs('loop-agent'),searchApp);await ready(searchUI,searchFront);

 browser=await puppeteer.launch({headless:true,protocolTimeout:30000});
 const user=await browser.newPage(),admin=await browser.newPage(),errors=[],userAPIs=[],adminAPIs=[];
 for(const page of [user,admin]){page.on('pageerror',e=>{errors.push(e.message);console.error('BROWSER_ERROR',e.message);});page.setDefaultTimeout(30000);await page.setViewport({width:1600,height:1100});}
 user.on('request',r=>{if(new URL(r.url()).pathname.startsWith('/api/'))userAPIs.push(r.url());});admin.on('request',r=>{if(new URL(r.url()).pathname.startsWith('/api/'))adminAPIs.push(r.url());});
 await user.bringToFront();await user.goto(searchUI+'/search',{waitUntil:'domcontentloaded'});await user.waitForFunction(()=>document.querySelector('#connection')?.textContent.includes('已连接'));
 await user.type('#message','请只检索纽约州2024年及以后的合同交付资料，概括内容并给出引用。');await user.click('#send');await user.waitForSelector('[data-request-id]');
 const originalRequest=await user.$eval('[data-request-id]',n=>n.textContent),inspectURL=await user.$eval('[data-inspect-request]',n=>n.href);
 assert.equal(new URL(inspectURL).pathname,'/flows');
 await user.evaluate(()=>{window.__loopNavigationMarker='same-document';});
 await user.$eval('details.turn-info',node=>{node.open=true;});await user.click('[data-inspect-request]');await user.waitForFunction(()=>location.pathname==='/flows');await user.waitForSelector('[data-node=\"turn-0:question\"]');
 assert.equal(await user.evaluate(()=>window.__loopNavigationMarker),'same-document','search-to-flow uses React navigation');
 await user.click('#business-link');await user.waitForFunction(()=>location.pathname==='/search');await user.waitForSelector('[data-request-id]');
 assert.equal(await user.evaluate(()=>window.__loopNavigationMarker),'same-document','returning to chat does not reload the document');
 await admin.bringToFront();await admin.goto(inspectURL,{waitUntil:'domcontentloaded'});await admin.waitForFunction(()=>document.querySelectorAll('.flow-node').length>=6,{timeout:25000});
 assert.equal(new URL(admin.url()).pathname,'/flows');assert.equal(await admin.$$('main').then(n=>n.length),1);
 assert.match(await admin.$eval('#detail',n=>n.textContent),/纽约州/);
 assert.equal(await admin.$eval('[data-search-executor]',n=>n.textContent),'搜索执行器：LangGraph','saved graph execution metadata reaches RSI and the conversation inspector');
 await admin.click('[data-node="turn-0:step-1"]');await admin.waitForFunction(()=>document.querySelector('#detail')?.textContent.includes('filters'));
 assert.match(await admin.$eval('#detail',n=>n.textContent),/输入/);assert.match(await admin.$eval('#detail',n=>n.textContent),/输出/);
 const originalConversation=new URL(admin.url()).searchParams.get('conversation');
 await user.bringToFront();await user.type('#message','把刚才的内容再简短一点。');await user.click('#send');await user.waitForFunction(()=>document.querySelectorAll('[data-request-id]').length===2);
 await admin.bringToFront();await admin.click('#refresh');await admin.waitForFunction(()=>document.querySelectorAll('.round-label').length===2);
 assert.equal(await admin.$$('.conversation').then(n=>n.length),1,'two rounds belong to one conversation');
 await admin.screenshot({path:rsiDir+'/conversation-flow-desktop.png',fullPage:true,waitForFonts:false});
 await admin.click('[data-node="turn-0:question"]');await admin.waitForFunction(()=>document.querySelector('#improve-request')?.disabled===false);
 const beforeStartPath=new URL(admin.url()).pathname;
 await admin.click('#improve-request');await admin.waitForFunction(()=>document.querySelector('#graph-mode')?.value.startsWith('run:'));
 assert.equal(new URL(admin.url()).pathname,beforeStartPath,'improvement stays in the same page');
 const runId=new URL(admin.url()).searchParams.get('run');
 for(let i=0;i<150;i++){const value=await fetch(env.RSI_API_URL+'/api/rsi/legal/runs/'+runId).then(r=>r.json());if(!['queued','running','publishing'].includes(value.status)){assert.equal(value.status,'published',value.reason);break;}await delay(100);}
 await admin.click('#refresh');await admin.waitForSelector('[data-node="publish"].success');
 await admin.click('[data-node="validate"]');assert.match(await admin.$eval('#detail',n=>n.textContent),/场景/);
 const actualRun=await fetch(env.RSI_API_URL+'/api/rsi/legal/runs/'+runId).then(r=>r.json());assert.equal(actualRun.source.requestId,originalRequest);
 // Return to the collected conversation without navigating to another HTML page.
 await admin.select('#graph-mode','conversation');await admin.waitForSelector('[data-node="turn-0:question"]');
 assert.equal(new URL(admin.url()).searchParams.get('conversation'),originalConversation);
 await user.bringToFront();await user.click('#new-chat');await user.type('#message','请检索新泽西州2023年及以后的合同付款资料。');await user.click('#send');await user.waitForSelector('[data-request-id]');
 const nextRequest=await user.$eval('[data-request-id]',n=>n.textContent);assert.equal(await user.$eval('[data-used-skill]',n=>n.textContent),actualRun.candidate.id);
 await admin.bringToFront();await admin.click('#refresh');await admin.waitForFunction(()=>document.querySelectorAll('.conversation').length===2);
 await admin.click('.conversation:first-child');await admin.waitForFunction(()=>document.querySelector('#conversation-title')?.textContent.includes('新泽西州'));
 await admin.waitForFunction(()=>document.querySelector('#detail')?.textContent.includes('新泽西州'));assert.equal(await admin.$$('.round-label').then(n=>n.length),1);
 await admin.reload({waitUntil:'domcontentloaded'});await admin.waitForFunction(()=>document.querySelector('#conversation-title')?.textContent.includes('新泽西州'));
 for(const path of ['/agent','/review','/flow','/chat','/memory','/evolution']){
  await admin.goto(consoleUI+path+'?request='+nextRequest,{waitUntil:'domcontentloaded'});
  await admin.waitForFunction(()=>location.pathname==='/flows');
  await admin.waitForSelector('[data-node=\"turn-0:question\"]');
 }
 assert.ok(adminAPIs.every(url=>new URL(url).origin===consoleUI&&new URL(url).pathname.startsWith('/api/rsi/')));
 assert.ok(userAPIs.every(url=>new URL(url).origin===searchUI&&/^\/api\/(legal|rsi)\//.test(new URL(url).pathname)));
 await admin.setViewport({width:390,height:844});assert.equal(await admin.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 await admin.click('[data-node="turn-0:step-0"]');await admin.screenshot({path:rsiDir+'/conversation-flow-mobile.png',fullPage:true,waitForFonts:false});
 assert.deepEqual(errors,[]);
 console.log('PASS: one React SPA for search and RSI, saved LangGraph executor metadata, conversation grouping, multiple rounds in one graph, node IO, conversation switching/reload, inline RSI improvement/publish, new chat uses new skill, client-side old-link redirects, isolated API prefixes and mobile. No real AI calls.');
 console.log('Artifacts: '+rsiDir);
}catch(error){if(browser){for(const page of await browser.pages()){console.error('PAGE',page.url(),await Promise.race([page.evaluate(()=>document.body.innerText.slice(0,2000)).catch(()=>''),delay(2000).then(()=>'diagnostic timed out')]));}}throw error;}finally{if(browser){await Promise.race([browser.close().catch(()=>{}),delay(5000)]);browser.process()?.kill();}await backend?.close();await Promise.all(children.map(stop));}
