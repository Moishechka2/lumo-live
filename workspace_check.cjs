'use strict';
// Three fast checks with one network-isolated, disposable browser profile.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const observe=require('./observe.cjs');
const fs=require('node:fs');
const {pathToFileURL}=require('node:url');
const path=require('node:path');
(async()=>{
 const file=path.resolve(process.argv[2]),url=pathToFileURL(file).href,options=JSON.parse(fs.readFileSync(0,'utf-8'));
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try {
   const context=await browser.newContext({viewport:{width:1280,height:760},acceptDownloads:true});
   const issues=[];
   context.on('page',p=>p.on('pageerror',err=>issues.push(err.message)));
   await context.route('**/*',route=>{
     const u=route.request().url();
     if(u===url||u.startsWith('blob:')||u.startsWith('data:'))return route.continue();
     issues.push('Неожиданный внешний ресурс');return route.abort();
   });
   const p=await context.newPage();p.setDefaultTimeout(4000);
   const report=async (label,selector)=>{
     const {width,height}=p.viewportSize(),mobile=width===390;
     const image=file.replace(/\.html$/,(mobile?'-mobile':'')+'.jpg');
     const box=selector?await p.locator(selector).first().boundingBox():null;
     const point=box?[(box.x+box.width/2)/width,(box.y+box.height/2)/height]:null;
     await p.screenshot({path:image+'.tmp.jpg',type:'jpeg',quality:81,animations:'disabled'});fs.renameSync(image+'.tmp.jpg',image);
     console.log(JSON.stringify({msg:width+' × '+height+' · '+label,mobile,point,...await observe.remember(p,image)}));
   };
   await observe.attach(p);
   await p.goto(url);
   const reader=options.layout==='reader';
   assert.equal(await p.locator(reader?'.lessonCard':'.card').count(),options.grade==='все'?16:4);
   assert.equal((await p.innerText('h1')).replace(/\s+/g,' '),options.headline.replace(/\s+/g,' '));
   assert.equal((await p.innerText(reader?'.brand':'.logo')).trim(),options.brand);
   await report('Главная и настройки проекта');
   await p.click('#pickLesson');
   const expected=await p.evaluate(()=>LESSONS.find(x=>x.title===document.querySelector('#lessonTitle').textContent).practice[0].answer);
   await p.click('#lesson .train');
   const stage=reader?'#lesson .stage':'.practice';
   await p.fill(stage+' input',expected);await p.click(stage+' .check');
   await p.waitForSelector(stage+' .feedback[data-correct="true"]');
   await report('Урок и практика',stage+' .check');
   await p.click('#lesson .close');
   await p.setViewportSize({width:390,height:844});await p.click('#reset');
   await p.fill('#search','парт в классе');
   assert.equal(await p.locator('[data-id="m2"]').count(),1);
   assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   assert.deepEqual(issues,[]);
   await p.locator('[data-id="m2"]').scrollIntoViewIfNeeded();
   await report('Поиск и мобильная вёрстка');
 }finally{await browser.close()}
})().catch(err=>{console.error(err.message.slice(0,320));process.exitCode=1});
