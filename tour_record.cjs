/* Capture a real local project. All commands are actions on the disposable Playwright page. */
process.env.PLAYWRIGHT_BROWSERS_PATH=require('node:path').join(__dirname,'pw-tools')
const {chromium}=require('playwright')
const fs=require('node:fs'),path=require('node:path')
const {pathToFileURL}=require('node:url')
const dir=process.argv[2]
const settings=JSON.parse(fs.readFileSync(0,'utf-8'))
const url=pathToFileURL(path.resolve(dir,'screen.html')).href
;(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true,chromiumSandbox:true})
 let c
 try{
  const portrait=!!settings.portrait
  const viewport=portrait?{width:512,height:704}:{width:1280,height:800}
  // Playwright records CSS pixels, even on Retina. A larger video size pads the rest gray.
  c=await b.newContext({viewport,deviceScaleFactor:1,recordVideo:{dir,size:viewport},serviceWorkers:'block',acceptDownloads:false,offline:true})
  const errors=[]
  await c.route('**/*',r=>{
   if(r.request().url()===url||r.request().url().startsWith('blob:'))return r.continue()
   errors.push('Внешний ресурс');return r.abort()
  })
  const zero=performance.now(),p=await c.newPage()
  const video=p.video()
  p.setDefaultTimeout(3300)
  p.on('pageerror',e=>errors.push(e.message))
  await p.goto(url,{waitUntil:'domcontentloaded'})
  if(settings.engine==='interactive')await p.waitForSelector('body[data-status=ready]')
  await p.evaluate(()=>{
   const mouse=document.createElement('div')
   mouse.setAttribute('aria-hidden','true')
   mouse.style.cssText='position:fixed;pointer-events:none;z-index:2147483647;left:0;top:0;width:38px;height:38px;transform:translate(-80px,-80px);filter:drop-shadow(0 1px 3px #0005)'
   mouse.innerHTML='<svg viewBox="0 0 42 46" width="32" height="36"><path d="M4 3L38 25L22 27L16 43Z" fill="#ca502f" stroke="#fff" stroke-width="3" stroke-linejoin="round"/></svg>'
   const ring=document.createElement('i')
   ring.style.cssText='position:absolute;width:60px;height:60px;left:-29px;top:-29px;border:3px solid #ca502f;border-radius:50%;opacity:0'
   mouse.append(ring)
   document.body.append(mouse)
   document.addEventListener('pointermove',ev=>{
    const dlg=document.querySelector('dialog[open]')
    if(mouse.parentNode!==(dlg||document.body))(dlg||document.body).append(mouse)
    mouse.style.transform='translate('+(ev.clientX-3)+'px,'+(ev.clientY-3)+'px)'
   },true)
   document.addEventListener('pointerdown',()=>ring.animate([{opacity:.95,transform:'scale(.25)'},{opacity:0,transform:'scale(1.45)'}],{duration:480}),true)
  })
  let x=viewport.width*.85,y=viewport.height*.85
  await p.mouse.move(x,y)
  const waitUntil=ts=>p.waitForTimeout(Math.max(0,ts-performance.now()))
  const sleep=ms=>p.waitForTimeout(ms)
  const point=async(ex,ey)=>{
   const start=performance.now()
   for(let j=1;j<=16;j++){
    const t=j/16,v=t*t*(3-2*t)
    await p.mouse.move(x+(ex-x)*v,y+(ey-y)*v-Math.sin(Math.PI*t)*35)
    await waitUntil(start+j*32)
   }
   x=ex;y=ey
  }
  const time=()=>Math.round((performance.now()-zero))/1000
  const frames=[]
  for(const scene of settings.scenes){
   const start=performance.now()
   const frame={start:time(),clicks:[]}
   for(const action of scene.steps){
    await waitUntil(start+action.at*1000)
    let target
    if(action.kind==='control'){
     const list=p.locator('#product button[data-action]')
     const i=await list.evaluateAll((els,act)=>els.findIndex(e=>e.getClientRects().length&&!e.disabled&&e.dataset.action===act.name&&(e.dataset.value||'')===act.value),action)
     if(i<0)throw Error('Кнопка недоступна · '+action.name)
     target=list.nth(i)
    }else if(settings.engine==='pages'&&action.kind==='page'){
     if(!/^[1-8]$/.test(action.value))throw Error('Неизвестный номер страницы')
     target=action.name==='section'?p.locator('a.entry[href="#page-'+action.value+'"]'):p.locator('#next')
     if(await target.getAttribute('href')!=='#page-'+action.value)throw Error('Ссылка не ведёт на нужную страницу')
    }else{
     const controls={lesson:'#pickLesson',practice:'#lesson .train',answer:'#lesson .stage input',check:'#lesson .check',next:'#lesson .next',play:'#lesson .play',
       search:'#search',result:'.lessonCard .open',prep:'#lesson .prep summary',note:'#lesson .prep textarea',close:'#lesson .close'}
     if(!Object.hasOwn(controls,action.name))throw Error('Нет сценария')
     target=p.locator(controls[action.name]).first()
     if(action.name==='result'){
       if(!/^[mrbw][1-4]$/.test(action.value))throw Error('Неизвестный урок')
       target=p.locator('.lessonCard[data-id="'+action.value+'"] .open')
     }
    }
    if(portrait)await target.evaluate(el=>el.scrollIntoView({block:'center',behavior:'smooth'}))
    if(portrait)await sleep(390)
    await target.scrollIntoViewIfNeeded()
    await sleep(110)
    const box=await target.boundingBox()
    if(!box)throw Error('Цель за пределами кадра')
    const cx=box.x+box.width*.52,cy=box.y+box.height*.52
    await point(cx,cy)
    const stamp=await p.locator('body').getAttribute('data-step')
    await p.mouse.down()
    await sleep(70)
    await p.mouse.up()
    if(action.kind==='lesson'&&['answer','search','note'].includes(action.name)){
      await p.keyboard.type(action.value,{delay:action.name==='answer'?94:38})
      if(await target.inputValue()!==action.value)throw Error('Не удалось ввести текст')
    }
    if(action.kind==='lesson'&&action.name==='check')await p.waitForSelector('#lesson [data-correct="true"]')
    if(action.kind==='lesson'&&action.name==='close'){
      const saved=p.locator('#myPlan .planEntry').first()
      await saved.waitFor();await saved.evaluate(el=>el.scrollIntoView({block:'center',behavior:'smooth'}))
    }
    if(settings.engine==='interactive')await p.waitForFunction(last=>document.body.dataset.step!==last&&document.body.dataset.status==='ready',stamp)
    if(settings.engine==='pages'&&action.kind==='page'){
     const page=p.locator('#page-'+action.value)
     await page.waitFor()
     if(!(await page.locator('p').innerText()).trim())throw Error('Пустой раздел при записи')
    }
    const event={at:time(),name:action.name,point:[Math.round(cx),Math.round(cy)]}
    frame.clicks.push(event)
    console.log(JSON.stringify({msg:scene.title+' · '+action.label,point:[cx/viewport.width,cy/viewport.height]}))
    if(action.caption) {
     const node=p.locator('#product .app').first()
     if(!(await node.innerText()).replace(/\s+/g,' ').toLocaleLowerCase().includes(action.caption))throw Error('На экране нет ожидаемого результата · '+action.caption)
    }
   }
   await waitUntil(start+scene.duration*1000-350)
   await p.screenshot({path:path.join(dir,'shot-'+frames.length+'.jpg'),quality:87,timeout:4500})
   await waitUntil(start+scene.duration*1000)
   frames.push(frame)
   if(errors.length)throw Error(errors[0])
  }
  const end=time()
  await sleep(450)
  await c.close();c=null
  await video.saveAs(path.join(dir,'capture.webm'))
  fs.writeFileSync(path.join(dir,'timing.json'),JSON.stringify({frames,end}))
 }finally{
  if(c)await c.close()
  await b.close()
 }
})().catch(err=>{console.error(err.message.slice(0,250));process.exitCode=1})
