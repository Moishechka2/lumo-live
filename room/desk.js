import css from './desk.css'
const style=document.createElement('style');style.textContent=css;document.head.append(style)
const write=(node,value='')=>{if(node.textContent!==value)node.textContent=value}
function node(parent,tag,cls,label){
 const el=document.createElement(tag);el.className=cls;parent.append(el)
 if(tag==='button')el.type='button'
 if(label)el.textContent=label
 return el
}
const shown=(el,on)=>{if(el.hidden===!!on)el.hidden=!on}
const duration=d=>d<1?(Math.round(d*1000)+' мс'):d<60?d.toFixed(1)+' с':Math.floor(d/60)+' мин '+Math.floor(d%60)+' с'
const dotTime=t=>new Date(t*1000).toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit',second:'2-digit'})
export function recordedText(span,time){
 if(!span)return ''
 if(span.end!=null&&time>=span.end)return span.output||''
 const tick=span.typing?.findLast?.(v=>v[0]<=time)
 return tick?Array.from(span.output||'').slice(0,tick[1]).join(''):''
}

export function workstation(host,actions){
 const box=node(host,'section','workLens');box.hidden=true
 box.setAttribute('aria-label','Рабочее место сотрудника')
 const header=node(box,'div','lensHeader')
 const portrait=node(header,'div','lensPortrait')
 const label=node(header,'div','lensLabel'),person=node(label,'strong',''),role=node(label,'span','')
 const detach=node(header,'button','lensDetach')
 detach.setAttribute('aria-label','Открыть в отдельном окне');detach.title='Открыть в отдельном окне'
 detach.innerHTML='<svg width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 4H4a1 1 0 0 0-1 1v11a1 1 0 0 0 1 1h11a1 1 0 0 0 1-1v-4M9 11l8-8m-6 0h6v6"/></svg>'
 const bridge=window.webkit?.messageHandlers?.lumoDesk
 const close=node(header,'button','lensExit','×')
 close.setAttribute('aria-label','Вернуться к обзору');close.onclick=actions.back
 const stream=node(box,'div','lensBody')
 const meta=node(stream,'div','lensStatus'),lamp=node(meta,'i',''),phase=node(meta,'b',''),clock=node(meta,'time','')
 const task=node(stream,'p','lensBrief')
 const criterion=node(stream,'p','lensGoal')
 const incoming=node(stream,'div','lensPaths')
 const page=node(stream,'div','lensPage'),pageTop=node(page,'div','lensSheet'),caption=node(pageTop,'small','')
 const activity=node(pageTop,'small','')
 const paper=node(page,'div','lensOutput'),words=node(paper,'span','')
 const caret=node(paper,'i','lensCaret')
 const shot=node(stream,'section','lensBrowser')
 const shotBar=node(shot,'div','lensShots')
 const viewport=node(shot,'button','lensView')
 const frame=node(viewport,'span','lensFrame')
 const screen=node(frame,'img','')
 const marker=node(frame,'span','lensMarker')
 marker.innerHTML='<svg viewBox="0 0 25 28" aria-hidden="true"><path d="M2 2l18 13-9 1-4 8z" fill="currentColor" stroke="#101720" stroke-width="1.5"/></svg>'
 const shotText=node(shot,'p','lensEvidence')
 const outgoing=node(stream,'div','lensPaths')
 const footer=node(box,'div','lensActions')
 const ask=node(footer,'button','lensMain','Ответить')
 const invite=node(footer,'button','lensMain','Позвать в задачу')
 const showOutcome=node(footer,'button','lensMain','Открыть результат ↗')
 const full=node(footer,'button','lensAlt','Развернуть')
 let selected='',lastImage='',fixed='',allFrames=[],key='',info,pictures
 const zoom=()=>{box.classList.toggle('lensMax');write(full,box.classList.contains('lensMax')?'Свернуть':'Развернуть')}
 full.onclick=zoom
 viewport.onclick=zoom;viewport.setAttribute('aria-label','Развернуть снимок Chrome')
 screen.onload=()=>{screen.style.opacity='1'}
 screen.onerror=()=>{screen.style.opacity='0';write(shotText,'Снимок недоступен. Действие сохранено в журнале.')}
 function showFrame(){
  const item=allFrames.find(e=>e.image===fixed)||allFrames.at(-1)
  if(!item||item.image===lastImage)return
  lastImage=item.image
  for(const [i,button] of Array.from(shotBar.children).entries())
    button.setAttribute('aria-pressed',String(allFrames[i]===item))
  frame.classList.toggle('lensMobile',item.mobile)
  screen.style.opacity='0';screen.alt=item.label;screen.src=pictures?.[item.image]||'/result/'+item.image
  write(shotText,item.label)
  shown(marker,!!item.click)
  if(item.click){
    marker.style.left=item.click[0]*100+'%'
    marker.style.top=item.click[1]*100+'%'
    marker.title='Последнее нажатие в Chrome'
  }
 }
 function updateFrames(frames){
  shown(shot,frames.length>0)
  const next=frames.map(v=>v.image).join()
  if(key===next)return
  key=next;allFrames=frames;lastImage=''
  if(!frames.some(v=>v.image===fixed))fixed=''
  shotBar.replaceChildren()
  frames.forEach((v,i)=>{
    const text=v.mobile?'Телефон':v.click?'Нажатие':i===0?'Открытие':'Действие'
    const btn=node(shotBar,'button','',text)
    btn.title=v.label
    btn.onclick=()=>{fixed=v.image;showFrame()}
  });showFrame()
 }
 function path(view,title,data,people){
  const token=data.map(i=>i+':'+people[i].role).join('/')
  if(view.dataset.last===token)return
  view.dataset.last=token;view.replaceChildren();shown(view,data.length>0)
  if(!data.length)return
  node(view,'small','',title)
  data.forEach(i=>{
   const other=people[i]
   const b=node(view,'button','',other.name||other.role);b.title=other.role
   b.setAttribute('aria-label',title+' · '+other.role)
   b.onclick=()=>actions.select(i)
  })
 }
 function hide(){box.hidden=true;box.classList.remove('lensMax');selected='';fixed='';lastImage='';key=''}
 function update(list,i,state){
  pictures=state.pictures
  const a=list[i],run=state.run
  if(!a||!state.groups||!run)return hide()
  const at=state.at??Infinity
  const tag=(run.id||'')+':'+a.role
  const change=selected!==tag
  info=a
  if(change){
   selected=tag;fixed='';lastImage='';key=''
   stream.scrollTop=0;paper.scrollTop=0
   portrait.replaceChildren(window.LumioRoom.avatar(a.role,a.name))
   write(person,a.name);write(role,a.role)
   box.style.setProperty('--worker',window.LumioRoom.persona(a.role,a.name).color)
   box.classList.remove('lensMax')
   write(full,'Развернуть')
  }
  shown(box,true)
  const pinned=!!bridge&&a.taskRole&&run.id&&at===Infinity&&Number.isInteger(a.taskIndex)
  shown(detach,pinned)
  detach.onclick=pinned?()=>bridge.postMessage({id:run.id,slot:a.taskIndex,role:a.role}):null
  const seen=(run.spans||[]).filter(s=>s.start<=at)
  const spans=seen.filter(s=>s.i===a.taskIndex)
  const last=spans.at(-1)
  const complete=last?.end!=null&&last.end<=at
  const receipt=new Set(),handoffs=new Set()
  const index=j=>list.findIndex(x=>x.taskIndex===j)
  if(a.taskRole)for(const s of seen){
   if(s.i===a.taskIndex)for(const j of s.sources||[]){
     const k=index(j)
     if(k>=0&&k!==i)receipt.add(k)
   }
   if(s.sources?.includes(a.taskIndex)){
     const k=index(s.i)
     if(k>=0&&k!==i)handoffs.add(k)
   }
  }
  path(incoming,'Получено от',[...receipt],list)
  path(outgoing,'Передано',[...handoffs],list)
  const title=a.question?'Ждёт ответа':state.paused&&a.taskRole&&!complete?'Пауза':a.active||a.waiting_model?a.status:
    complete?(last.ok?'Завершено':'Прервано'):a.status
  write(phase,title)
  meta.classList.toggle('alert',!!a.question)
  meta.classList.toggle('live',!!a.active&&!state.paused)
  write(clock,last&&!a.waiting_model?(complete?duration(last.end-last.start):dotTime(last.start)):'')
  clock.title=complete?'Длительность последнего действия':'Время начала'
  const reading=a.question?.text||a.brief||(!a.active&&last?.title)||(a.suggested?'В предварительном составе':a.duty)
  write(task,reading||'');shown(task,!!reading)
  const goal=a.taskRole&&(a.waiting_model?a.criterion:last?.criterion)
  write(criterion,goal?'Проверить · '+goal:'')
  shown(criterion,!!goal&&!a.question)
  const content=a.waiting_model?'':a.text||(complete?last.output:'')||''
  const hasText=!!content||a.active
  shown(page,hasText)
  write(caption,a.active?'В работе':a.question?'Последний ответ':complete?'Результат действия':'Поручение')
  write(activity,a.engine||last?.engine||'')
  const near=paper.scrollHeight-paper.scrollTop-paper.clientHeight<30
  if(words.textContent!==content){
   write(words,content)
   if(a.active&&(near||change))paper.scrollTop=paper.scrollHeight
  }
  shown(caret,!!a.active&&!!content&&!state.paused)
  const frames=a.taskRole&&a.role==='Браузер'?(run.frames||[]).filter(f=>
    f.stamp<=at&&f.image.startsWith(run.id+'-view-')&&/^[a-f0-9]{32}-view-\d{1,24}\.jpg$/.test(f.image)):[]
  if(frames.length){shown(page,false);shown(task,false)}
  updateFrames(frames)
  shown(ask,!!a.question&&!!actions.ask)
  shown(invite,!!actions.invite&&!a.question&&!['Координатор','Проверяющий','Сборщик'].includes(a.role)&&at===Infinity&&!a.taskRole&&!state.paused)
  shown(showOutcome,!!actions.result&&!!run.artifact&&!!a.taskRole&&at===Infinity&&!a.active)
  shown(full,hasText||frames.length>0)
  shown(footer,[ask,invite,showOutcome,full].some(x=>!x.hidden))
 }
 ask.onclick=()=>actions.ask?.(info.question)
 invite.onclick=()=>actions.invite?.(info)
 showOutcome.onclick=()=>actions.result?.()
 return {update,hide}
}
