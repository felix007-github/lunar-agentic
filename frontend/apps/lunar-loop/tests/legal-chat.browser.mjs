import puppeteer from 'puppeteer';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {mkdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {randomUUID} from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';

const business=fileURLToPath(new URL('../../../../services/legal-search/',import.meta.url)),app=fileURLToPath(new URL('../',import.meta.url));
async function port(){const server=createServer();await new Promise(r=>server.listen(0,'127.0.0.1',r));const value=server.address().port;await new Promise(r=>server.close(r));return value;}
const apiPort=await port(),uiPort=await port(),directory=business+'.cache/browser/'+randomUUID();mkdirSync(directory,{recursive:true});
const api='http://127.0.0.1:'+apiPort,ui='http://127.0.0.1:'+uiPort;
const env={...process.env,RSI_API_URL:api,LEGAL_SEARCH_PORT:String(apiPort),LEGAL_FRONTEND_PORT:String(uiPort),AGENT_TEST_DIRECTORY:directory};
const children=[];let browser;
function launch(command,args,cwd){const child=spawn(command,args,{cwd,env,windowsHide:true,stdio:['ignore','pipe','pipe']});children.push(child);let logs='';child.stderr.on('data',x=>logs+=x);child.on('error',e=>child.launchError=e);child.logs=()=>logs;return child;}
async function ready(url,child){for(let i=0;i<100;i++){if(child.launchError)throw child.launchError;if(child.exitCode!==null)throw Error(child.logs());try{if((await fetch(url)).ok)return;}catch{}await delay(100);}throw Error(child.logs());}
async function stop(child){if(child.exitCode!==null||child.signalCode!==null||child.killed||!child.pid)return;await new Promise(r=>{child.once('exit',r);child.kill();});}
try{
 const backend=launch(business+(process.platform==='win32'?'.venv/Scripts/python.exe':'.venv/bin/python'),['-m','tests.stream_server'],business);await ready(api+'/api/state',backend);
 const frontend=launch(process.execPath,['node_modules/vite/bin/vite.js','--host','127.0.0.1'],app);await ready(ui,frontend);
 browser=await puppeteer.launch({headless:true,protocolTimeout:30000});const page=await browser.newPage(),errors=[];page.on('pageerror',e=>{errors.push(e.message);console.error('BROWSER_ERROR',e.message);});page.setDefaultTimeout(30000);await page.setViewport({width:1440,height:1000});
 await page.goto(ui,{waitUntil:'domcontentloaded'});await page.waitForFunction(()=>document.querySelector('#connection').textContent.includes('已连接'));
 assert.equal((await fetch(ui+'/flows')).status,200);

 assert.ok(await page.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--wt-color-primary').trim()),'npm component theme is loaded');
 await page.type('#message','纽约州2024年以后合同交付资料。');await page.click('#send');
 await page.waitForFunction(()=>document.querySelector('.assistant.streaming .message-content')?.textContent.includes('根据'));
 const partial=await page.$eval('.assistant.streaming .message-content',n=>n.textContent);
 assert.equal(await page.$$('[data-request-id]').then(n=>n.length),0,'preview arrives before validated result');
 assert.match(await page.$eval('.stream-status',n=>n.textContent),/待校验/);
 await page.waitForFunction(text=>document.querySelector('.assistant.streaming .message-content')?.textContent.length>text.length+5,{},partial);
 assert.equal(await page.$eval('#send',n=>n.disabled),true);
 await page.waitForSelector('[data-request-id]');await page.waitForFunction(()=>!document.querySelector('#message').disabled);
 assert.ok(await page.$$('.citations a').then(n=>n.length)>0);assert.equal(await page.$$('.stream-status').then(n=>n.length),0);
 const final=await page.$eval('.assistant .message-content',n=>n.textContent);assert.doesNotMatch(final,/citationIds|"conclusion"/);
 await page.reload({waitUntil:'domcontentloaded'});await page.waitForSelector('[data-request-id]');assert.equal(await page.$eval('.assistant .message-content',n=>n.textContent),final);
 await page.type('#message','流式错误');await page.click('#send');await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('测试连接中断'));
 await page.waitForSelector('.assistant.failed');assert.doesNotMatch(await page.$eval('.assistant.failed .message-content',n=>n.textContent),/尚未校验/);
 await page.waitForFunction(()=>!document.querySelector('#message').disabled);await page.type('#message','你好');await page.click('#send');
 await page.waitForFunction(()=>document.querySelectorAll('.assistant.complete').length===2);
 const cache=new URL('../.cache/',import.meta.url);mkdirSync(cache,{recursive:true});await page.screenshot({path:fileURLToPath(new URL('search-desktop.png',cache)),fullPage:true,waitForFonts:false});
 await page.setViewport({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
 assert.deepEqual(errors,[]);
 console.log('PASS: incremental preview before completion, disabled duplicate send, validated citations, persisted reload, failed stream cleanup and next turn recovery. No real AI calls.');
}catch(error){if(browser){for(const page of await browser.pages()){console.error('PAGE',page.url(),await Promise.race([page.evaluate(()=>document.body.innerText.slice(0,2000)).catch(()=>''),delay(2000).then(()=>'diagnostic timed out')]));}}throw error;}finally{if(browser){await Promise.race([browser.close().catch(()=>{}),delay(5000)]);browser.process()?.kill();}await Promise.all(children.map(stop));}
