import { startLunarApiFixture, stopFixtureProcess } from '../fixtures/lunar-api-fixture.mjs';
import puppeteer from 'puppeteer';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {mkdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {randomUUID} from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';
import {startTools} from '../fixtures/tools.fixture.mjs';
import {viteFixtureArgs} from '../fixtures/vite.fixture.mjs';

const business=fileURLToPath(new URL('../../../../services/lunar-api/',import.meta.url)),app=fileURLToPath(new URL('../../../',import.meta.url));
async function port(){const server=createServer();await new Promise(r=>server.listen(0,'127.0.0.1',r));const value=server.address().port;await new Promise(r=>server.close(r));return value;}
const apiPort=await port(),uiPort=await port(),toolsPort=await port(),directory=business+'.cache/browser/'+randomUUID();mkdirSync(directory,{recursive:true});
const api='http://127.0.0.1:'+apiPort,ui='http://127.0.0.1:'+uiPort;
const env={...process.env,LUNAR_API_PORT:String(apiPort),LUNAR_FRONTEND_PORT:String(uiPort)};
const children=[],navigation=[];let browser, backend;
function launch(command,args,cwd){const child=spawn(command,args,{cwd,env,windowsHide:true,stdio:['ignore','pipe','pipe']});children.push(child);let logs='';child.stdout.on('data',x=>logs+=x);child.stderr.on('data',x=>logs+=x);child.on('error',e=>child.launchError=e);child.logs=()=>logs;return child;}
async function ready(url,child){for(let i=0;i<100;i++){if(child.launchError)throw child.launchError;if(child.exitCode!==null)throw Error(child.logs());try{if((await fetch(url)).ok)return;}catch{}await delay(100);}throw Error(child.logs());}
async function stop(child){ await stopFixtureProcess(child); }
try{
 await startTools(launch,toolsPort);
 backend=await startLunarApiFixture({mode:'stream',origin:ui,port:apiPort,dataDir:directory,toolsUrl:'http://127.0.0.1:'+toolsPort+'/mcp'});
 const frontend=launch(process.execPath,viteFixtureArgs('search-chat'),app);await ready(ui,frontend);
 browser=await puppeteer.launch({headless:true,protocolTimeout:30000});const page=await browser.newPage(),errors=[];await backend.authenticatePage(page);page.on('pageerror',e=>{errors.push(e.message);console.error('BROWSER_ERROR',e.message);});page.setDefaultTimeout(30000);await page.setViewport({width:1440,height:1000});
 const apiWrites=[];
 page.on('request',request=>{
   const path=new URL(request.url()).pathname;
   if(path.startsWith('/api/')&&['POST','PUT','PATCH','DELETE'].includes(request.method())) apiWrites.push(`${request.method()} ${path}`);
 });
 page.on('requestfailed',request=>navigation.push({event:'requestfailed',url:request.url(),failure:request.failure()}));
 page.on('framenavigated',frame=>{if(frame===page.mainFrame())navigation.push({event:'framenavigated',url:frame.url()});});
 page.on('response',response=>{if(response.request().isNavigationRequest())navigation.push({event:'response',url:response.url(),status:response.status(),headers:response.headers()});});
 page.on('console',message=>{if(message.text().includes('[vite]'))navigation.push({event:'vite',text:message.text()});});
 await page.goto(ui+'/search',{waitUntil:'domcontentloaded'});await page.waitForFunction(()=>document.querySelector('#connection')?.textContent.includes('已连接'));
 assert.ok(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--wt-color-primary').trim()),'npm component theme is loaded');
 assert.equal(await page.$('.composer-wrap button:not(.composer-tools-menu__trigger)'),null,'Send uses a WT UI button');
 assert.equal(await page.$eval('#send',element=>element.tagName),'WT-BUTTON');
 assert.ok(await page.$('.composer-wrap button.composer-tools-menu__trigger[aria-haspopup="menu"]'),'The attachment menu retains its native button trigger');
 assert.equal(await page.$eval('.welcome h2',element=>element.textContent.trim()),'文档问答与引用标注');
 assert.equal(await page.$('.suggestions'),null,'The document landing page omits preset demonstration questions');
 const welcomeUpload='wt-button#assistant-welcome-upload[aria-disabled="false"]';
 await page.waitForSelector(welcomeUpload);
 assert.equal(await page.$eval(welcomeUpload,element=>element.textContent.trim()),'上传 HTML');
 const writesBeforePicker=apiWrites.length;
 await page.focus(welcomeUpload);
 const [chooser]=await Promise.all([page.waitForFileChooser(),page.keyboard.press('Space')]);
 await chooser.cancel();
 assert.equal(await page.$eval('.citation-file-input',input=>input.files.length),0);
 assert.equal(apiWrites.length,writesBeforePicker,'Opening and canceling the file chooser must not create a conversation or upload a file');
 await page.type('#message','纽约州2024年以后合同交付资料。');await page.focus('#send');await page.keyboard.press('Enter');
 await page.waitForFunction(()=>document.querySelector('.assistant.streaming .message-content')?.textContent.includes('根据'));
 const partial=await page.$eval('.assistant.streaming .message-content',n=>n.textContent);
 assert.equal(await page.$$('[data-request-id]').then(n=>n.length),0,'preview arrives before validated result');
 assert.match(await page.$eval('.stream-status',n=>n.textContent),/待校验/);
 await page.waitForFunction(text=>document.querySelector('.assistant.streaming .message-content')?.textContent.length>text.length+5,{},partial);
 assert.equal(await page.$eval('#send',n=>n.disabled),true);
 await page.waitForSelector('[data-request-id]');await page.waitForFunction(()=>document.querySelector('#message')?.disabled === false);
 assert.equal(await page.$eval('.message.assistant', node => node.getAttribute('aria-label')), '助手回复');
 assert.equal(await page.$('.message-meta strong'), null, 'Chat messages omit redundant role names');
 assert.ok(await page.$$('.citations a').then(n=>n.length)>0);assert.equal(await page.$$('.stream-status').then(n=>n.length),0);
 const final=await page.$eval('.assistant .message-content',n=>n.textContent);assert.doesNotMatch(final,/citationIds|"conclusion"/);
 await page.reload({waitUntil:'domcontentloaded'});await page.waitForSelector('[data-request-id]');assert.equal(await page.$eval('.assistant .message-content',n=>n.textContent),final);
 await page.type('#message','流式错误');await page.click('#send');await page.waitForFunction(()=>document.querySelector('#status')?.textContent.includes('测试连接中断'));
 await page.waitForSelector('.assistant.failed');assert.doesNotMatch(await page.$eval('.assistant.failed .message-content',n=>n.textContent),/尚未校验/);
 await page.waitForFunction(()=>document.querySelector('#message')?.disabled === false);await page.type('#message','你好');await page.click('#send');
 await page.waitForFunction(()=>document.querySelectorAll('.assistant.complete').length===2);
 const cache=new URL('../../../.cache/search/',import.meta.url);mkdirSync(cache,{recursive:true});await page.screenshot({path:fileURLToPath(new URL('search-desktop.png',cache)),fullPage:true,waitForFonts:false});
 const requestId=await page.$eval('[data-request-id]',node=>node.textContent);
 const historyResponse=await backend.fetch(api+'/api/legal/chat/requests/'+encodeURIComponent(requestId));
 assert.equal(historyResponse.status,200);
 const history=await historyResponse.json();
 assert.equal(history.messages.find(message=>message.role==='assistant'&&message.requestId===requestId)?.status,'complete');
 assert.equal(await page.$('a[href^="/flows"]'),null);
 await page.setViewport({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 assert.deepEqual(errors,[]);
 console.log('PASS: incremental preview before completion, disabled duplicate send, validated citations, persisted reload, failed stream cleanup and next turn recovery. No real AI calls.');
}catch(error){console.error('NAVIGATION',JSON.stringify(navigation));for(const child of children)console.error('PROCESS',child.pid,child.exitCode,child.signalCode,child.logs());try{const response=await fetch(ui+'/search');console.error('HTTP_SEARCH',response.status,JSON.stringify([...response.headers]),(await response.text()).slice(0,180));}catch(diagnostic){console.error('HTTP_SEARCH_UNAVAILABLE',diagnostic.message);}if(browser){for(const page of await browser.pages()){console.error('PAGE',page.url(),await Promise.race([page.evaluate(()=>document.body.innerText.slice(0,2000)).catch(()=>''),delay(2000).then(()=>'diagnostic timed out')]));}}throw error;}finally{if(browser){await Promise.race([browser.close().catch(()=>{}),delay(5000)]);browser.process()?.kill();}await backend?.cleanup();await Promise.all(children.map(stop));}
