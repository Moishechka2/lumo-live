// Three user scenarios, one browser. No selectors, URLs or JavaScript supplied by a model.
const {chromium}=require('playwright')
const observe=require('./observe.cjs');
const fs=require('node:fs')
const assert=require('node:assert/strict')
const file=process.argv[2]
const probe=JSON.parse(fs.readFileSync(0,'utf8'))
const url='http://127.0.0.1:8766/test-project'
const host=url+'/office'
let phase='Первый экран'
;(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true,chromiumSandbox:true})
 try{
  const c=await b.newContext({viewport:{width:1280,height:760},serviceWorkers:'block',acceptDownloads:false})
  const issues=[]
  await c.route('**/*',r=>{
   if(r.request().url()===host)return r.fulfill({contentType:'text/html',body:'<style>body{margin:0}iframe{display:block;width:100%;height:100%;border:0}</style><iframe sandbox="allow-scripts" src="'+url+'"></iframe>'})
   if(r.request().url()===url)return r.fulfill({contentType:'text/html; charset=utf-8',path:file,headers:{'Content-Security-Policy':probe.policy}})
   issues.push('Лишний сетевой запрос')
   return r.abort()
  })
  const p=await c.newPage()
  p.setDefaultTimeout(2800)
  p.on('pageerror',err=>issues.push(err.message.slice(0,150)))
  p.on('console',msg=>{if(msg.type()==='error')issues.push(msg.text().slice(0,120))})
  await observe.attach(p)
  await p.goto(host,{waitUntil:'domcontentloaded'})
  const f=p.frameLocator('iframe'),body=f.locator('body'),root=f.locator('#product .app').first()
  const ready=async()=>{
    await f.locator('body[data-status="ready"],body[data-status="error"]').waitFor({state:'attached',timeout:4700})
    if(await body.getAttribute('data-status')==='error')throw Error(await f.locator('#notice').innerText())
    assert.equal(issues.length,0,issues[0])
    assert.equal(await body.evaluate(el=>el.scrollWidth>el.clientWidth+1),false,'Содержимое шире экрана')
    const text=(await root.innerText()).trim()
    assert.ok(text.length>=10,'Экран не наполнен')
    if(probe.multi){
      const length=await root.evaluate(el=>{
        const content=el.querySelector('main')||el
        const walker=document.createTreeWalker(content,NodeFilter.SHOW_TEXT)
        let n=0
        while(walker.nextNode()){
          const node=walker.currentNode, parent=node.parentElement
          if(parent.closest('nav,footer,h1,button,[hidden],script,style,[role=navigation]'))continue
          if(!parent.getClientRects().length||getComputedStyle(parent).visibility!=='visible')continue
          n+=node.textContent.trim().length
        }
        return n
      })
      assert.ok(length>=12,'На странице нет основного текста. Добавь описание в main, без img, url и внешних адресов.')
    }
    if(probe.local){
      assert.ok(!/(^|\W)(?:undefined|NaN)(?:$|\W)|\[object Object\]/.test(text),'Пустое значение в интерфейсе. Проверь initial, типы и имена полей state.')
      const empty=await root.locator('button').evaluateAll(nodes=>nodes.filter(b=>b.getClientRects().length&&!b.textContent.trim()&&!b.getAttribute('aria-label')).map(b=>b.dataset.action).slice(0,4))
      assert.ok(!empty.length,'Кнопки без названия. Добавь текст для '+empty.join(', '))
    }
  }
  async function report(msg,mobile=false,point=null){
    const path=file.replace(/\.html$/,(mobile?'-mobile':'')+'.jpg')
    await p.screenshot({path:path+'.tmp.jpg',type:'jpeg',quality:80,animations:'disabled'})
    fs.renameSync(path+'.tmp.jpg',path)
    console.log(JSON.stringify({msg,mobile,point,...await observe.remember(p,path)}))
  }
  await ready()
  const before=await root.innerText()
  const index=await root.locator('button[data-action]').evaluateAll((buttons,probe)=>buttons.findIndex(b=>b.dataset.action===probe.action&&(b.dataset.value||'')===probe.value&&!b.disabled&&b.getClientRects().length),{action:probe.action,value:probe.value})
  assert.ok(index>=0,'Основная кнопка не найдена')
  const button=root.locator('button[data-action]').nth(index)
  const name=(await button.innerText()).replace(/\s+/g,' ').slice(0,95)
  await report('1280 × 760 · Первый экран')
  phase='Основное действие'
  await button.scrollIntoViewIfNeeded()
  const rect=await button.boundingBox()
  const step=await body.getAttribute('data-step')
  await button.click()
  await f.locator('body[data-status="error"],body[data-status="ready"]:not([data-step="'+step+'"])').waitFor({state:'attached'})
  await ready()
  const after=await root.innerText()
  const normalized=s=>s.toLowerCase().replace(/\s+/g,' ').trim()
  const expected=normalized(probe.after)
  const found=text=>{
    const s=normalized(text)
    if(!probe.local)return s.includes(expected)
    let start=s.indexOf(expected)
    while(start>=0&&expected){
      // The number 1 is not 11. Never run a regular expression supplied by the author.
      if(!(start>0&&/^\d/.test(expected)&&/\d/.test(s[start-1]))&&
       !(/\d$/.test(expected)&&/\d/.test(s[start+expected.length]||'')))return true
      start=s.indexOf(expected,start+1)
    }
    return false
  }
  const reason=probe.local ? 'Проверяющий ожидал «'+expected.slice(0,55)+'». Исправь действие или разметку. До: '+normalized(before).slice(0,78)+'. После: '+normalized(after).slice(0,78) : 'Не видно ожидаемого изменения после действия'
  assert.ok(before!==after && found(after) && !found(before),reason)
  await report('Действие · '+name, false, [(rect.x+rect.width/2)/1280,(rect.y+rect.height/2)/760])
  phase='Телефон'
  await p.setViewportSize({width:390,height:844})
  await p.reload({waitUntil:'domcontentloaded'})
  await ready()
  await report('390 × 844 · Телефон',true)
 }finally{await b.close()}
})().catch(err=>{console.error(phase+' · '+err.message.slice(0,300));process.exitCode=1})
