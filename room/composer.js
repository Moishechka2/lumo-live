import styles from './composer.css'
const style=document.createElement('style');style.textContent=styles;document.head.append(style)
const norm=s=>s.toLocaleLowerCase('ru').replace(/ё/g,'е').trim();
const make=(parent,tag,value,cls)=>{
 const n=document.createElement(tag);parent.append(n)
 if(value)n.textContent=value;if(cls)n.className=cls;return n
}
export function attachMention(input,roster){
 const box=make(input.parentElement,'div','','mentions')
 box.hidden=true;box.id='mentionList';box.setAttribute('role','listbox');box.setAttribute('aria-label','Выбор сотрудника')
 input.setAttribute('aria-autocomplete','list');input.setAttribute('aria-controls',box.id)
 let chosen=0,list=[],start,stop
 function hide(){box.hidden=true;input.removeAttribute('aria-activedescendant')}
 function select(n){
  chosen=(n+list.length)%list.length
  Array.from(box.querySelectorAll('button')).forEach((el,i)=>el.setAttribute('aria-selected',String(i===chosen)))
  input.setAttribute('aria-activedescendant','mention'+chosen)
 }
 function pick(n){
  const person=list[n],after=input.value.slice(stop)
  const text='@'+person.name+(/^[,;:—]/.test(after)?'':', ')
  if(input.value.length-(stop-start)+text.length>input.maxLength)return
  input.setRangeText(text,start,stop,'end');hide();input.focus()
  input.dispatchEvent(new Event('input',{bubbles:true}))
 }
 function refresh(){
  const data=roster()
  if(!data||input.selectionStart!==input.selectionEnd||document.activeElement!==input)return hide()
  stop=input.selectionStart
  const head=input.value.slice(0,stop)
  const m=head.match(/(?:^|[\s,;+])@([^@.,:;\n«»"]{0,45})$/)
  if(!m)return hide()
  start=stop-m[1].length-1
  const before=norm(head.slice(0,start)).replace(/^(?:люмо|люмио|lumo|lumio)[\s,:—-]+/,'').trim()
  if(before&&!/^(?:@[\p{L}\d-]+(?:\s*[,;+]|\s+и)?\s*)+$/u.test(before))return hide()
  if((before.match(/@/g)||[]).length>=6)return hide()
  const q=norm(m[1])
  list=data.people.filter(p=>!['Координатор','Проверяющий','Сборщик'].includes(p.role)&&!before.includes('@'+norm(p.name)))
    .map(p=>[p,Math.max(...[p.name,p.role,p.alias||''].map(s=>norm(s)===q?4:norm(s).startsWith(q)?3:norm(s).includes(q)?2:0))])
    .filter(x=>x[1]).sort((a,b)=>b[1]-a[1]).slice(0,5).map(x=>x[0])
  if(!list.length)return hide()
  box.replaceChildren()
  make(box,'small','Пригласить в команду','mentionTitle')
  list.forEach((p,i)=>{
   const row=make(box,'button');row.id='mention'+i;row.type='button';row.tabIndex=-1;row.setAttribute('role','option')
   row.append(window.LumioRoom.avatar(p.role,p.name));make(row,'strong',p.name);make(row,'span',p.role)
   row.onpointerdown=e=>e.preventDefault()
   row.onclick=()=>pick(i);row.onpointermove=()=>select(i)
  })
  make(box,'small','↑ ↓  Выбрать     ↵  Пригласить     Esc  Скрыть','mentionFoot')
  box.hidden=false;select(0)
 }
 input.addEventListener('keydown',e=>{
  if(box.hidden||e.isComposing)return
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();select(chosen+(e.key==='ArrowDown'?1:-1))}
  if(e.key==='Escape'){e.preventDefault();hide()}
  if(e.key==='Enter'||(e.key==='Tab'&&!e.shiftKey)){e.preventDefault();pick(chosen)}
 })
 input.addEventListener('blur',hide);input.addEventListener('input',refresh)
 input.addEventListener('click',refresh);input.addEventListener('focus',refresh)
 return hide
}

// Reuse the ordinary project revision channel and its local per-version draft.
export function filmEditor(x,video,changes){
 const section=changes.parentNode
 section.querySelector('.filmRows')?.remove()
 const spec=x.storyboard
 if(!spec?.scenes||!video)return
 const panel=make(section,'div','','filmRows')
 section.insertBefore(panel,changes)
 const options=make(panel,'div','','filmSettings')
 const select=(title,variants,value)=>{
  const field=make(options,'select');field.setAttribute('aria-label',title)
  for(const [key,name] of Object.entries(variants))field.add(new Option(name,key))
  field.value=value
  return field
 }
 const palettes={paper:'Бумага',forest:'Лес',ocean:'Океан',dusk:'Сумерки',studio:'Студия'}
 const palette=select('Стиль титров',palettes,spec.style)
 const layout=select('Пропорции ролика',{portrait:'9:16',landscape:'16:9'},spec.horizontal?'landscape':'portrait')
 const voice=select('Голос',{off:'Без голоса',on:'Milena'},spec.voice?'on':'off')
 const texts=[],buttons=[],starts=[]
 let elapsed=0
 spec.scenes.forEach((scene,i)=>{
  const t=elapsed;starts.push(t)
  const row=make(panel,'div','','filmLine')
  const go=make(row,'button',String(i+1).padStart(2,'0'))
  go.setAttribute('aria-label','Открыть сцену '+(i+1));go.title='Перейти к сцене · '+t.toFixed(1)+' с'
  go.type='button';buttons.push(go)
  go.onclick=()=>{video.pause();video.currentTime=t+0.35}
  const text=make(row,'textarea');text.maxLength=95;text.value=scene.text;text.rows=2;text.setAttribute('aria-label','Титр '+(i+1));texts.push(text)
  elapsed+=scene.duration
 })
 function mark(){
  const s=starts.reduce((k,v,i)=>video.currentTime>=v?i:k,0)
  buttons.forEach((b,i)=>b.setAttribute('aria-current',String(i===s)))
 }
 video.addEventListener('timeupdate',mark);mark()
 const generated=/^(?:Сцена \d+ — .*|Стиль — (?:Бумага|Лес|Океан|Сумерки|Студия)|Горизонтальный формат|Вертикальный формат|С озвучкой|Без голоса)$/i
 function sync(){
  const raw=changes.value.split('\n').filter(s=>!generated.test(s))
  if(palette.value!==spec.style)raw.push('Стиль — '+palettes[palette.value])
  if((layout.value==='landscape')!==spec.horizontal)raw.push(layout.value==='landscape'?'Горизонтальный формат':'Вертикальный формат')
  if((voice.value==='on')!==spec.voice)raw.push(voice.value==='on'?'С озвучкой':'Без голоса')
  texts.forEach((t,i)=>{if(t.value!==spec.scenes[i].text)raw.push('Сцена '+(i+1)+' — '+t.value.replace(/\s+/g,' '))})
  changes.value=raw.join('\n').trimStart();changes.oninput?.()
 }
 function read(){
  palette.value=spec.style;layout.value=spec.horizontal?'landscape':'portrait';voice.value=spec.voice?'on':'off'
  texts.forEach((t,i)=>t.value=spec.scenes[i].text)
  for(const line of changes.value.split('\n')){
   if(!generated.test(line))continue
   const frame=line.match(/^Сцена (\d+) — (.*)$/i)
   if(frame&&texts[+frame[1]-1])texts[+frame[1]-1].value=frame[2]
   if(line.startsWith('Стиль — '))palette.value=Object.keys(palettes).find(k=>palettes[k]===line.slice(8))||spec.style
   if(line==='Горизонтальный формат'||line==='Вертикальный формат')layout.value=line.startsWith('Гор')?'landscape':'portrait'
   if(line==='С озвучкой'||line==='Без голоса')voice.value=line==='С озвучкой'?'on':'off'
  }
 }
 read();changes.addEventListener('input',read)
 panel.release=()=>changes.removeEventListener('input',read)
 const help=make(panel,'small','Номер открывает сцену. После сборки появится новая версия.','filmHelp')
 for(const el of [palette,layout,voice,...texts])el.oninput=sync
}
