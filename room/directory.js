import styles from './directory.css'
const style=document.createElement('style');style.textContent=styles;document.head.append(style)
const normalize=s=>String(s||'').toLocaleLowerCase('ru').replace(/ё/g,'е').trim();
const fixed=new Set(['Координатор','Проверяющий','Сборщик']);
function node(tag,parent,cls,value){
 const e=document.createElement(tag);if(cls)e.className=cls;
 if(value!=null)e.textContent=value;parent?.append(e);return e
}
function button(parent,cls,value,action){
 const b=node('button',parent,cls,value);b.type='button';b.onclick=action;return b
}
export function createDirectory(root,cb){
 let forecast=null
 let tab='units',dept=-1,current='',query='',records=[],groups=[],run={},display=[],directory,selected=[],stamp='',place='',visibleKey='';
 const heading=node('div',root,'staffHeading');
 const back=button(heading,'staffBack','‹',()=>goBack());back.title='Назад';back.setAttribute('aria-label','Назад');
 const title=node('h3',heading,'','Офис'),count=node('span',heading,'staffCount');
 const create=button(heading,'staffAdd','+',()=>cb.add());create.title='Пригласить специалиста';create.setAttribute('aria-label',create.title)
 const searchBox=node('label',root,'staffSearch');
 searchBox.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="10.5" cy="10.5" r="6.8"/><path d="m16 16 5 5"/></svg>';
 const search=node('input',searchBox);
 search.type='search';search.placeholder='Имя, роль или навык';search.setAttribute('aria-label','Поиск сотрудников');
 search.oninput=()=>{query=normalize(search.value);current='';tab='people';dept=-1;cb.home();paint()};
 const switches=node('div',root,'staffTabs'),tabs={};
 for(const [k,v] of [['units','Отделы'],['people','Люди'],['work','Задача']]){
  tabs[k]=button(switches,'',v,()=>{tab=k;reset();cb.home();paint()})
 }
 const list=node('div',root,'staffRows');list.tabIndex=0;
 const engines=node('div',root,'staffEngines');
 function reset(){current='';dept=-1;query=search.value=''}
 function goBack(){
  if(current&&dept>=0){current='';cb.department(dept)}
  else{if(dept>=0)tab='units';current='';dept=-1;cb.home()}
  paint()
 }
 function department(i,move=true){
  reset();dept=i;tab='units';paint();if(move)cb.department(i)
 }
 function focus(role,move=true){
  const person=records.find(p=>p.role===role);if(!person)return;
  current=role;
  if(dept<0&&tab==='units')dept=person.department;
  paint();if(move)cb.focus(role)
 }
 function addAvatar(parent,p){
  const icon=window.LumioRoom.avatar(p.role,p.name);
  icon.classList.add('staffFace');parent.append(icon);
  return icon
 }
 function pin(p){
  if(selected.includes(p.role))selected=selected.filter(v=>v!==p.role);
  else if(selected.length<6)selected.push(p.role);
  cb.pin(selected);paint()
 }
 function employee(parent,p){
  const el=button(parent,'staffMember','',()=>focus(p.role));el.dataset.role=p.role;
  el.style.setProperty('--swatch',groups[p.department].color);addAvatar(el,p);
  const mid=node('span',el,'staffText');
  const name=node('b',mid,'',p.name);
  if(p.custom)node('small',name,'staffCustom','+');
  node('small',mid,'',p.role);
  const mark=node('i',el,'staffMark',p.question?'?':p.active?'':selected.includes(p.role)?'+':p.status==='Завершено'?'✓':'');
  mark.dataset.state=p.question?'ask':p.active?'on':selected.includes(p.role)?'pin':p.suggested?'preview':p.status==='Завершено'?'done':'off';
  el.title=p.role+' · '+p.status+(p.question?' · Ожидает ответа':'');
  if(p.suggested&&!p.active&&!p.question&&tab==='work'){const reason=forecast.people.find(x=>x.role===p.role)?.why;if(reason&&/похож|владельц/.test(reason))node('small',mid,'staffFit',reason)}
  if(p.active||p.question||p.waiting_model)node('small',mid,'staffActive',p.question?'Ожидает ответа':p.status)
  if(tab==='work'&&!forecast){
   if(p.active){
    el.classList.add('staffRunning')
    const snippet=node('span',mid,'staffStreaming')
    node('small',snippet,'staffModel',p.engine)
    const feed=node('span',snippet,'staffSnippet',p.text?.slice(-140))
    feed.dataset.employee=p.employee
   }else if(!p.question&&p.engine){
    node('small',mid,'staffMethod',p.status==='Свободен'?'Последний запуск · '+p.engine:p.engine+' · '+p.status)
   }
  }
 }
 function personal(p){
  const unit=groups[p.department];
  const info=node('div',list,'staffPerson');
  info.style.setProperty('--swatch',unit.color);
  const row=node('div',info,'staffBio');addAvatar(row,p);
  const text=node('div',row);node('strong',text,'',p.name);node('small',text,'',unit.name);
  node('h3',info,'',p.role);
  node('p',info,'staffStatus',p.status+(p.engine?' · '+p.engine:''));
  if(p.question)button(info,'staffInvite primary','Ответить на вопрос',()=>cb.ask(p.question.id,p.question.qid));
  if(!fixed.has(p.role)&&!['Работа','Пауза'].includes(run.state)){
   if(cb.assign&&!selected.length)button(info,'staffInvite primary','@ Позвать в задачу',()=>cb.assign(p));
   const active=selected.includes(p.role)
   const btn=button(info,'staffInvite',active?'Убрать из консультации':'Спросить в документе',()=>pin(p));
   btn.disabled=!active&&selected.length>=6;
   node('small',info,'staffHelp','Консультация в тексте · до 6 исполнителей');
  }
  if(cb.coach&&!fixed.has(p.role)){
   button(info,'staffCoach',p.coached?'Изменить пожелание':'Оставить пожелание',()=>cb.coach(p))
  }
  if(cb.customize&&!fixed.has(p.role)){
   button(info,'staffCoach openProfile',p.tuned?'Мой профиль · настроить':'Настроить профиль',()=>cb.customize(p))
  }
  if(p.suggested&&forecast){
   const item=forecast.people.find(v=>v.role===p.role)
   node('h4',info,'','В предварительной команде')
   if(item.focus)node('p',info,'staffFocus',item.focus)
   node('p',info,'staffFit',item.why||'Подходит для выбранного типа задачи')
  }
  if(p.taskRole){
   if(cb.rate&&run.reviewable?.includes(p.role)&&!['Работа','Пауза'].includes(run.state)){
    node('h4',info,'','Приглашать на похожие задачи?')
    const row=node('div',info,'staffVote')
    const note=node('small',info,'staffHelp','')
    const job=run.id
    let vote=run.ratings?.[p.role]||0
    const buttons=[]
    function mark(){
     for(const b of buttons)b.setAttribute('aria-pressed',String(+b.dataset.vote===vote))
     note.textContent=vote?'Учту при подборе. Ещё одно нажатие снимет оценку.':'Оценка относится к этой задаче.'
    }
    for(const [label,value] of [['Да',1],['Нет',-1]]){
     const b=button(row,'',label,async()=>{
      buttons.forEach(x=>x.disabled=true)
      try{
       const result=await cb.rate(job,p.role,vote===value?0:value)
       vote=result.ratings[p.role]||0
       if(run.id===job)run.ratings=result.ratings
       mark()
      }catch(e){note.textContent=e.message}
      finally{buttons.forEach(x=>x.disabled=false)}
     })
     b.dataset.vote=value;buttons.push(b)
    }
    mark()
   }
   node('h4',info,'',p.why||'Задание');
   if(p.brief)node('p',info,'',p.brief);
   node('pre',info,'staffFeed',p.text===p.brief?'':p.text);
  }
  if(p.duty!==p.brief){node('h4',info,'','Специализация');node('p',info,'',p.duty)}
  node('h4',info,'',p.available?'Навык':'Навык недоступен');node('p',info,'staffSkill',p.skill);
  node('h4',info,'',cb.archive?'В этой записи':'С момента подключения');
  node('p',info,'','Поручений '+p.jobs+'  ·  Выполнено '+p.completed);
 }
 function paint(){
  if(!directory)return;
  const person=records.find(p=>p.role===current)
  const key=JSON.stringify([tab,current,dept,query,selected,directory.version,run.state,run.id,run.ratings,run.done,run.total,forecast,
    records.map(p=>[p.role,p.status,p.taskRole,p.engine,p.active,p.question?.id,p.question?.qid])])
  if(key===stamp){
   if(tab==='work')for(const el of list.querySelectorAll('.staffSnippet')){
    const value=records.find(p=>p.employee===el.dataset.employee)?.text?.slice(-140)||''
    if(value!==el.textContent){el.textContent=value;el.scrollTop=el.scrollHeight}
   }
   const feed=list.querySelector('.staffFeed');
   if(feed&&person&&feed.textContent!==person.text&&person.text!==person.brief)feed.textContent=person.text||'';
   return;
  }
  stamp=key;
  const position=JSON.stringify([tab,current,dept,query]);
  const offset=place===position?list.scrollTop:0;place=position;
  tabs.work.textContent=forecast?'Подбор':'Задача'
  for(const [key,btn] of Object.entries(tabs))btn.setAttribute('aria-pressed',String(tab===key));
  list.replaceChildren();back.hidden=!current&&dept<0;
  count.hidden=!!person;title.textContent=person?'Сотрудник':dept>=0?groups[dept].name:'Сотрудники';
  if(person)personal(person);
  else if(tab==='work'&&forecast){
   title.textContent='Подбор команды'
   count.textContent=forecast.people.length
   const checks=forecast.checks
   if(checks){
    const sheet=node('section',list,'staffChecks')
    sheet.ariaLabel='До запуска'
    const warning=checks.missing.length||checks.question||checks.paused
    node('strong',sheet,warning?'warn':'',checks.label)
    if(checks.question)node('p',sheet,'staffNeed',checks.question)
    if(checks.files.length)node('p',sheet,'staffFiles',checks.files.join(' · '))
    if(checks.permission!==checks.label&&checks.files.length)node('p',sheet,'',checks.permission)
    if(checks.tools.length)node('p',sheet,'staffTools','Доступны на Mac · '+checks.tools.join(', '))
    for(const note of checks.notes)node('p',sheet,'',note)
    if(forecast.route==='interactive'&&cb.local&&checks.codex)
      button(sheet,'staffLocal','Написать код на Mac',()=>cb.local())
   }else node('p',list,'staffPlan',forecast.format+' · '+forecast.hint)
   for(const v of forecast.people){
    if(v.new){
     const row=node('div',list,'staffProposed')
     node('b',row,'','+ '+v.role)
     node('small',row,'','Новая роль при запуске')
     continue
    }
    const p=records.find(a=>a.role===v.role)
    if(p)employee(list,p)
    if(v.focus)node('p',list,'staffFocus',v.focus)
   }
   node('p',list,'staffEmpty','Предварительный состав. После запуска координатор уточнит назначения.')
  }
  else if(tab==='units'&&dept<0){
   count.textContent=records.length;
   groups.forEach((g,i)=>{
    const members=records.filter(a=>a.department===i);
    const section=button(list,'staffUnit','',()=>department(i));
    section.style.setProperty('--swatch',g.color);
    section.dataset.department=g.id;
    const sub=node('span',section,'staffText');
    node('b',sub,'',g.name);
    const faces=node('span',sub,'staffFaces');
    members.slice(0,5).forEach(p=>addAvatar(faces,p));
    if(members.length>5)node('i',faces,'','+'+(members.length-5));
    const active=members.filter(a=>a.active).length,ask=members.filter(a=>a.question).length;
    if(active||ask)node('small',section,active?'staffLive':'staffAsk',active?'● '+active:'? '+ask);
    node('i',section,'staffArrow','›')
   });
  }else{
   const members=records.filter(p=>dept>=0?p.department===dept:tab==='work'?p.taskRole:
     normalize([p.name,p.alias,p.role,p.skill,p.duty].join(' ')).includes(query));
   count.textContent=members.length;
   if(tab==='work'){
     if(run.id){
      title.textContent='Команда'
      if(run.total&&['Работа','Пауза','Вопрос','Подтверждение'].includes(run.state)){
       const meter=node('div',list,'staffProgress')
       const progress=node('progress',meter)
       progress.setAttribute('aria-label','Выполнено этапов');progress.max=run.total;progress.value=run.done||0
       node('span',meter,'',(run.done||0)+' / '+run.total)
      }else if(!run.total)node('p',list,'staffTask',run.task)
     }
     members.sort((a,b)=>Number(b.active)-Number(a.active)||Number(!!b.question)-Number(!!a.question)||a.taskIndex-b.taskIndex);
   }else members.sort((a,b)=>Number(b.active)-Number(a.active)||Number(!!b.question)-Number(!!a.question));
   members.forEach(p=>employee(list,p));
   if(!members.length){
     node('p',list,'staffEmpty',tab==='work'?'Запишите мысль, и координатор подберёт команду.':'Никого не нашли. Можно добавить специалиста в этот офис.');
     if(tab!=='work')button(list,'staffInvite','Пригласить',()=>cb.add(search.value));
   }
  }
  list.scrollTop=offset;
 }
 function prepare(dir,task,agents,at,waiting,hardware,planned=null){
  if(task.id!==run.id&&task.state==='Работа'&&tab==='units'&&dept<0&&!current)tab='work'
  directory=dir;run=task
  const started=planned&&!forecast
  if(started&&tab==='units'&&dept<0&&!current)tab='work'
  if(forecast&&!planned&&tab==='work'&&!task.id)tab='units'
  forecast=planned
  const live=at===Infinity, paused=live&&task.state==='Пауза';
  const open=new Map();
  if(live)for(const w of waiting||[])if(w.state==='Вопрос'){
   for(const q of w.team_questions?.length?w.team_questions:[{role:w.asked_by}]){
    for(const role of (q.role||'Координатор').split(' · ')){
     if(!open.has(role)||w.id===task.id)open.set(role,{id:w.id,qid:q.id,text:q.question||w.question})
    }
   }
  }
  const slots=new Map();
  if(task.id)agents.forEach((a,i)=>{if(!slots.has(a.role)||a.active)slots.set(a.role,i)});
  const showing=(!live||['Работа','Пауза','Вопрос','Подтверждение'].includes(task.state));
  records=dir.people.map(p=>{
   const index=slots.get(p.role),a=agents[index],question=open.get(p.role);
   const active=!!(a?.active&&!paused&&showing);
   const status=active?a.status:question?'Вопрос':a&&showing?paused&&a.status!=='Завершено'?'На паузе':a.status:'Свободен';
   return {...p,suggested:!!forecast?.people.some(v=>v.role===p.role),taskRole:!!a,taskIndex:index,engine:a?.engine,status,active,question,
     waiting_model:!!(a?.waiting_model&&showing&&!paused&&at===Infinity),
     text:a?.text||'',brief:a?.brief||a?.job,criterion:a?.criterion,why:a?.why}
  });
  const floor=[];
  groups=dir.departments.map((g,i)=>{
   const people=records.filter(a=>a.department===i);
   const required=people.filter(p=>p.role===current||p.taskRole||p.question||p.suggested).sort((a,b)=>Number(b.role===current)-Number(a.role===current)||Number(b.taskRole)-Number(a.taskRole));
   const seats=people.length>12?[...new Set([...required,...people])].slice(0,12):people;
   return {...g,indices:seats.map(a=>floor.push(a)-1)}
  });
  // Project only source links recorded for the action actually in progress.
  const links=[];
  if(showing&&!paused)for(const s of task.spans||[]){
    if(!s.sources||s.start>at||(s.end!=null&&s.end<=at))continue;
    const to=floor.findIndex(p=>p.role===agents[s.i]?.role);
    if(to<0||!floor[to].active)continue;
    for(const source of s.sources){
      const from=floor.findIndex(p=>p.role===agents[source]?.role);
      if(from>=0&&from!==to)links.push({from,to});
    }
  }

  visibleKey=JSON.stringify(floor.map(p=>p.employee));
  display=floor;
  if(hardware&&engines.dataset.key!==JSON.stringify(hardware)){
   engines.dataset.key=JSON.stringify(hardware);engines.replaceChildren();
   const status=hardware.online==null?'Поиск моделей':hardware.online?'LM Studio':'LM Studio недоступна';
   const head=node('div',engines,'engineCaption',status);
   if(hardware.online)node('small',head,'','На Mac');
   for(const model of hardware.models||[])if(hardware.online){
    const row=node('div',engines,'engineLine',model.name);
    if(model.job)row.title=model.name+' · '+model.job
    node('small',row,model.loaded?'loaded':'',model.loaded?'В памяти':model.available?'Готова':'Не найдена')
   }
  }
  paint();return {floor,groups,links,visibleKey};
 }
 return {prepare,department,focus,preview(){reset();tab='work';paint()},back(){reset();tab='units';paint()},select(i){if(display[i])focus(display[i].role,false)},
  clear(){selected=[];cb.pin(selected);paint()},remove(role){const p=records.find(a=>a.role===role);if(p&&selected.includes(role))pin(p)},
  assigned(){return [...selected]},index(role){return display.findIndex(a=>a.role===role)}}
}
