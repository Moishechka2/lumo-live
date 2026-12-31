const {chromium}=require('playwright')
const {pathToFileURL}=require('node:url')
const fs=require('node:fs')
const [file,base,kind,feature]=process.argv.slice(2)
const observe=require("./observe.cjs")
const full=process.argv.includes('--full')
;(async()=>{
 const b=await chromium.launch({headless:true,channel:'chrome',chromiumSandbox:true})
 const log=(msg,point=null,meta={})=>console.log(JSON.stringify({msg,point,...meta}))
 try{
  const expectedContent=['lessons','site'].includes(kind)?JSON.parse(fs.readFileSync(0,'utf8')):null
  const sourceRows=kind==='site'?expectedContent.sections:expectedContent
  const errors=[]
  for(const [width,height] of [[1280,760],[390,844]]){
   const page=await b.newPage({viewport:{width,height},reducedMotion:full?'no-preference':'reduce',offline:true})
   page.setDefaultTimeout(full?5000:2500)
   page.on('pageerror',e=>errors.push(e.message))
   const url=pathToFileURL(file).href
   await page.route('**/*',r=>r.request().url()===url?r.continue():r.abort())
   if(!full)await observe.attach(page)
   await page.goto(url)
   if(!await page.locator('h1').isVisible()||await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)) throw Error('Вёрстка выходит за границы окна')
   const actions=[]
   let lastPoint=null
   async function capture(msg,point){
     const path=base+(width===390?'-mobile':'')+'.jpg'
     await page.screenshot({path:path+'.tmp.jpg',quality:76,type:'jpeg',animations:'disabled'})
     fs.renameSync(path+'.tmp.jpg',path)
     log(width+' × '+height+' · '+msg,point,full?{}:await observe.remember(page,path))
   }
   async function shot(msg,point){
     if(full)return capture(msg,point)
     actions.push(msg)
     if(point)lastPoint=point
   }
   if(!full&&width===390){
     await capture('Вёрстка на телефоне')
     await page.close()
     continue
   }
   await capture('Страница открыта')
   if(kind==='lessons'){
    page.setDefaultTimeout(2500)
    const assert=require('node:assert/strict')
    const cards=page.locator('article')
    const first=sourceRows[0]
    await page.selectOption('#grade',String(first[0]))
    await page.selectOption('#subject',{value:first[1]})
    assert.equal(await cards.count(),sourceRows.filter(x=>x[0]===first[0]&&x[1]===first[1]).length)
    await page.fill('#query',first[2])
    assert.equal(await cards.count(),sourceRows.filter(x=>x[0]===first[0]&&x[1]===first[1]&&x[2].toLowerCase().includes(first[2].toLowerCase())).length)
    await page.fill('#query','пусто'+Date.now())
    assert.equal(await cards.count(),0)
    await page.click('#reset')
    assert.equal(await cards.count(),sourceRows.length)
    if(!full){
     // Keep the content comparison in Chrome, with one round trip for all synchronous slides.
     await page.evaluate(rows=>{
      const el=sel=>document.querySelector(sel)
      const cards=document.querySelectorAll('article')
      for(const [i,row] of rows.entries()){
       if(cards[i].querySelector('h2').textContent!==row[2]||cards[i].querySelector('small').textContent!==row[0]+' класс / '+row[1])throw Error('Карточка не совпадает с уроком')
       cards[i].querySelector('button').click()
       for(const key of [4,5,6,7,9]){
        if(!el('dialog').open||el('#content').textContent!==row[key])throw Error('Содержание урока изменилось')
        if(key===7){
         el('form input').value=row[8]
         el('form').requestSubmit()
         if(el('output').textContent!=='Верно!')throw Error('Ответ не принят')
        }
        el('#next').click()
       }
       if(el('dialog').open)throw Error('Показ не завершён')
      }
     },sourceRows)
    }else for(const [i,row] of sourceRows.entries()){
     const card=cards.nth(i)
     assert.equal(await card.locator('h2').textContent(),row[2])
     assert.equal(await card.locator('small').first().textContent(),row[0]+' класс / '+row[1])
     await card.locator('button').click()
     for(let j=1;j<=5;j++){
      assert.equal(await page.innerText('#step'),j+' / 5')
      assert.equal(await page.textContent('#content'),row[[4,5,6,7,9][j-1]])
      assert.ok(await page.evaluate(()=>document.querySelector('dialog').scrollWidth<=document.querySelector('dialog').clientWidth))
      if(j===4){
       for(const value of [row[8]+'?',row[8]]){
        await page.fill('form input',value)
        await page.click('form button')
        assert.equal(await page.innerText('output'),value===row[8]?'Верно!':'Попробуй ещё раз.')
       }
      }
      await page.click('#next')
     }
     assert.ok(!await page.isVisible('dialog'))
    }
    await shot('Уроков проверено · '+sourceRows.length)
   }
   if(kind==='ledger'){
    const [download]=await Promise.all([page.waitForEvent('download',{timeout:4500}),page.locator('#csv').click()])
    const bytes=fs.readFileSync(await download.path())
    const expected=Buffer.from((await page.locator('#csv').getAttribute('href')).split(',')[1],'base64')
    if(!bytes.equals(expected)||bytes.toString('utf8').trimEnd().split('\r\n').length!==2+await page.locator('tbody tr').count())throw Error('Неверная выгрузка CSV')
    await shot('CSV скачан и сверен')
   }
   if(kind==='pairs'){
    page.setDefaultTimeout(5000)
    const tiles=page.locator('.tile')
    const n=await tiles.count()
    if(![8,12,16].includes(n))throw Error('Размер поля не поддерживается')
    const seen=new Map()
    if(!full)await page.clock.install()
    async function flip(i){
     const tile=tiles.nth(i)
     await tile.click()
     const name=await tile.getAttribute('aria-label')
     if(!name||name.startsWith('Карточка')||!await tile.locator('svg').isVisible())throw Error('Символ не открыт')
     return name
    }
    for(let i=0;i<n;i+=2){
     const a=await flip(i)
     if(!i){
      await tiles.nth(i).click()
      if(await page.locator('.open').count()!==1)throw Error('Повторное нажатие')
     }
     const b=await flip(i+1)
     if(a!==b){
      if(!full)await page.clock.fastForward(800)
      await page.locator('.open:not(.matched)').first().waitFor({state:'hidden',timeout:4000})
      for(const [name,index] of [[a,i],[b,i+1]]){
       if(seen.has(name)){
        await flip(seen.get(name));await flip(index)
        seen.delete(name)
       }else seen.set(name,index)
      }
     }
    }
    if(seen.size||await page.locator('.matched:disabled').count()!==n)throw Error('Не найдены все пары')
    await page.getByText('Победа!',{exact:false}).waitFor({timeout:1500})
    await shot('Победа · пар '+n/2)
    await page.locator('#reset').click()
    if(await page.locator('.open').count()||!(await page.locator('#status').innerText()).includes('Ходы 0'))throw Error('Сброс не сработал')
    if(full)log('Сброс поля проверен')
    else actions.push('Сброс поля проверен')
   }
   if(kind==='site'&&expectedContent.series?.length>1){
     const states=expectedContent.series
     const plot=page.locator('figure.yearSeries')
     await plot.waitFor({state:'visible',timeout:3000})
     for(const [year,value] of [states.at(-1),states[0]]){
       const option=plot.locator('#year'+year)
       await plot.locator('#year'+year+' + .year').click()
       if(!await option.isChecked())throw Error('Год не переключился')
       const label=plot.locator('.reading:visible')
       if((await label.locator('strong').textContent()).replace(/\D/g,'')!==String(value)||
           !(await label.locator('small').textContent()).includes(String(year)))throw Error('График не совпадает с данными источника')
     }
   }
   if(kind==='site'&&expectedContent.pages){
    page.setDefaultTimeout(3000)
    const assert=require('node:assert/strict')
    const links=page.locator('.entry'),total=sourceRows.length
    assert.equal(await links.count(),total)
    assert.equal(await page.textContent('header h1'),expectedContent.title)
    assert.equal(await page.textContent('header p'),expectedContent.lead.replace(/\r\n?/g,'\n'))
    async function verifyArticle(i){
     const item=page.locator('article:visible')
     await item.waitFor()
     assert.equal(await item.getAttribute('id'),'page-'+(i+1))
     assert.equal(await item.locator('h2').textContent(),sourceRows[i][0])
     assert.equal(await item.locator('p').textContent(),sourceRows[i][1].replace(/\r\n?/g,'\n'))
     assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    }
    for(let i=0;i<total;i++){
     assert.equal(await links.nth(i).locator('span').textContent(),sourceRows[i][0])
     await links.nth(i).click()
     await verifyArticle(i)
     if(i===0&&total>1){
      await page.click('#next')
      await page.locator('#page-2').waitFor()
      await verifyArticle(1)
      await page.click('#prev')
      await page.locator('#page-1').waitFor()
     }
     await page.click('#back')
     await links.first().waitFor()
    }
    await shot('Разделов проверено · '+total)
    await shot('Переходы по страницам проверены')
    const query=page.locator('#sectionQuery')
    if(feature==='search'){
     const visible=page.locator('.entry:visible')
     const norm=t=>t.toLocaleLowerCase('ru').replaceAll('ё','е').normalize('NFC')
     for(const value of [sourceRows[0][0].toUpperCase(),sourceRows[total-1][1].replace(/\s+/g,' ')]){
      const words=norm(value).trim().split(/\s+/)
      const expected=sourceRows.filter(pair=>words.every(w=>norm(pair.join(' ')).includes(w)))
      await query.fill(value)
      assert.deepEqual(await visible.locator('span').allTextContents(),expected.map(x=>x[0]))
     }
     await query.fill('нетсовпадений739265')
     assert.equal(await visible.count(),0)
     await page.click('#clearQuery')
     assert.equal(await visible.count(),total)
     await shot('Поиск по разделам проверен')
    }else assert.equal(await query.count(),0)
    await shot('Навигация работает')
   }else if(kind==='site'){
    const sections=page.locator('details')
    for(const [selector,key] of [['header h1','title'],['header p','lead']]){
     if(await page.textContent(selector)!==expectedContent[key].replace(/\r\n?/g,'\n'))throw Error('Название или вступление не совпадает с проектом')
    }
    const total=sourceRows.length
    if(total<1||total>8||await sections.count()!==total) throw Error('Число разделов не совпадает с заданием')
    await page.locator('#more').click()
    await page.waitForURL(/#sections$/,{timeout:2000})
    for(let i=0;i<total;i++){
     const item=sections.nth(i),content=item.locator('p')
     if(await item.locator('summary span').textContent()!==sourceRows[i][0]||await content.textContent()!==sourceRows[i][1].replace(/\r\n?/g,'\n'))throw Error('Содержание раздела не совпадает с проектом')
     if(await content.isVisible())await item.locator('summary').click()
     await item.locator('summary').click()
     if(!await content.isVisible()||!(await content.textContent()).trim())throw Error('Раздел не раскрывается')
    }
    await shot('Разделов проверено · '+total)
    const query=page.locator('#sectionQuery')
    if(feature==='search'){
     const assert=require('node:assert/strict')
     assert.ok(await query.isVisible(),'Нет поля поиска')
     const visible=page.locator('#sections details:visible')
     const names=await sections.locator('summary span').allTextContents()
     const bodies=await sections.locator('p').allTextContents()
     const norm=t=>t.toLocaleLowerCase('ru').replaceAll('ё','е').normalize('NFC')
     for(const value of [names[0].toUpperCase(),bodies[total-1].replace(/\s+/g," ")]){
      const words=norm(value).trim().split(/\s+/)
      const expected=names.filter((name,i)=>words.every(w=>norm(name+' '+bodies[i]).includes(w)))
      await query.fill(value)
      assert.deepEqual(await visible.locator('summary span').allTextContents(),expected)
      assert.equal(await visible.locator('p:visible').count(),expected.length)
     }
     await query.fill('нетсовпадений739265')
     assert.equal(await visible.count(),0)
     assert.match(await page.innerText('#matches'),/Совпадений нет/)
     await page.click('#clearQuery')
     assert.equal(await visible.count(),total)
     assert.equal(await query.inputValue(),'')
     await shot('Поиск по разделам проверен')
    }else if(feature==='static'&&await query.count())throw Error('Неожиданный поиск')
    await page.locator('footer a[href="#top"]').click()
    await page.waitForURL(/#top$/,{timeout:2000})
    await shot('Навигация работает')
   }
   if(kind==='birds'){
    await page.getByText(/Выбери корм/).waitFor({timeout:5000})
    await page.getByText(/Семечки/).last().click()
    await page.getByText(/Снегирь/).waitFor({timeout:5000})
    await shot('Накормлена синица, прилетел снегирь')
   }
   if(kind==='paper'){
    await page.getByText('Купить').click()
    await page.getByText(/Доступно 99900/).waitFor({timeout:2000})
    await page.getByText('Продать').click()
    await shot('Учебная покупка и продажа')
   }
   if(kind==='reef'){
    const canvas=page.locator('canvas')
    // Reduced motion starts the aquarium paused. Check that state before asking for animation.
    if(!full) await page.getByRole('button',{name:'Продолжить',exact:true}).click()
    await page.getByRole('button',{name:'Пауза',exact:true}).waitFor()
    const before=await canvas.screenshot()
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))
    if(before.equals(await canvas.screenshot())) throw Error("Нет движения в аквариуме")
    const pos=[.53,.39]
    await page.mouse.click(width*pos[0],height*pos[1])
    await page.getByText('Кормлений · 1',{exact:true}).waitFor({timeout:2000})
    await shot('Рыбки получили корм',pos)
    if(before.equals(await canvas.screenshot())) throw Error('Кадр не изменился')
    const pause=page.locator('#pause')
    await pause.click()
    await page.getByText('Продолжить',{exact:true}).waitFor({timeout:2000})
    await pause.click()
    const label=await page.locator('#light').innerText()
    await page.locator('#light').click()
    if(label===await page.locator('#light').innerText()) throw Error('Свет не переключился')
    await page.locator('#light').click()
    if(full)log('Пауза и смена освещения работают')
    else actions.push('Пауза и смена освещения работают')
   }
   if(!full){
    if(!actions.length)throw Error('Нет сценария для выбранного результата')
    await capture(actions.join(' • '),lastPoint)
   }
   await page.close()
  }
  if(errors.length)throw Error(errors.join(', '))
  if(full)log('Проверено в Chromium · 2 размера окна')
 } finally {await b.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1})
