import {workstation,recordedText} from './desk.js';
import {createDirectory} from './directory.js';
import * as T from 'three';
import {furnish,persona,updateMonitor,updateBoard} from './furnish.js';
import {campus} from './campus.js';
import {localOffset} from './layout.js';
import css from './room.css';
import glass from './glass.css';
const style=document.createElement('style');style.textContent=css+'\n'+glass;document.head.append(style);
const clamp=(x,a,b)=>Math.max(a,Math.min(x,b));
function node(tag,cls,root,label){
  const n=document.createElement(tag);n.className=cls;if(label)n.textContent=label;
  root.appendChild(n);return n;
}
function mount(host,callbacks={}){
  const canvas=node('canvas','roomCanvas',host);
  const scene=new T.Scene();
  const camera=new T.OrthographicCamera(-1,1,1,-1,.1,120);
  const renderer=new T.WebGLRenderer({canvas,antialias:true,alpha:true,powerPreference:'low-power'});
  renderer.setClearColor(0,0);
  renderer.shadowMap.enabled=true;
  renderer.shadowMap.type=T.PCFSoftShadowMap;
  renderer.shadowMap.autoUpdate=false;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,1.8));
  const top=new T.HemisphereLight('#fff8eb','#d8beae',1.62);scene.add(top);
  const sun=new T.DirectionalLight('#ffdfb4',2.05);sun.position.set(6,10,5);sun.castShadow=true;
  const shadow=sun.shadow;
  shadow.mapSize.set(1536,1536);shadow.normalBias=.018;shadow.bias=-.0002;
  Object.assign(shadow.camera,{left:-10,right:10,bottom:-10,top:10,near:.1,far:32});shadow.camera.updateProjectionMatrix();scene.add(sun);
  const sky=new T.DirectionalLight('#bfdfff',1.12);sky.position.set(1,5,-4);scene.add(sky);
  const ambient=new T.PointLight('#ffbd72',12,7);ambient.position.set(-3.9,2.7,.3);scene.add(ambient);
  const controls=node('div','roomControls',host),layer=node('div','roomLabels',host);
  const svg=(tag,parent)=>{
    const el=document.createElementNS('http://www.w3.org/2000/svg',tag);
    parent.append(el);return el;
  };
  const flow=svg('svg',host);
  flow.setAttribute('class','roomFlow');flow.setAttribute('aria-hidden','true');
  let groups=null,departments=[],vacancies=[],zone=-1,fromZone=-1,routes=[],routeKey='';
  let keyboardTarget=null
  canvas.setAttribute('aria-hidden','true')
  controls.setAttribute('role','group');controls.setAttribute('aria-label','Вид офиса')
  layer.setAttribute('role','group');layer.setAttribute('aria-label','Отделы и рабочие места')
  let frame=0,base=null,key='',agents=[],state={},labels=[],current=-1,drag=null,mode=false;
  let height=0,width=0,lastMove,aim=null,pinch=null;
  const studio={yaw:.31,pitch:.49,zoom:1,tx:0,ty:1.77,tz:0,offset:0};
  const overview={yaw:.155,pitch:.65,zoom:1,tx:0,ty:1.55,tz:0,offset:0};
  let normal=studio;
  const pos={...normal};
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  function button(label,title,callback){
    const b=node('button','roomTool',controls,label);b.title=title;b.setAttribute('aria-label',title);b.type='button';b.onclick=callback;return b;
  }
  function invalidate(){
    if(!frame&&!document.hidden)frame=requestAnimationFrame(render);
  }
  function move(target){
    aim={...pos,...target};
    if(reduced.matches)Object.assign(pos,aim);invalidate();
  }
  const desk=workstation(host,{back,select,ask:callbacks.ask,invite:callbacks.invite,result:callbacks.result})
  let portrait=false,tracking=false,tracked='',trackedJob=''
  function setTracking(on){
    tracking=on
    follow.setAttribute('aria-pressed',String(on))
    follow.title=on?'Остановить камеру':'Следить за работой команды'
    follow.setAttribute('aria-label',follow.title)
    if(!on)tracked=''
  }
  function watch(){
    follow.hidden=!groups;orbit.hidden=!groups||current<0
    if(!tracking||follow.hidden||state.paused||!state.run?.id)return
    if(trackedJob!==state.run.id){trackedJob=state.run.id;tracked=''}
    const live=agents.filter(a=>a.active&&a.taskRole)
    const person=live.find(a=>a.role===tracked)||live.sort((a,b)=>a.taskIndex-b.taskIndex)[0]
    if(person){
      const i=agents.indexOf(person)
      if(current!==i||tracked!==person.role){tracked=person.role;focus(i,true)}
    }else if(current<0&&state.run?.spans?.length){
      const recent=state.run.spans.filter(s=>s.start<=(state.at??Infinity)).at(-1)
      const i=agents.findIndex(a=>a.taskRole&&a.taskIndex===recent?.i)
      if(i>=0)focus(i,true)
    }
  }
  function back(){
    const former=current,previous=zone
    const restore=host.contains(document.activeElement)
    if(current>=0&&fromZone>=0&&groups?.[fromZone]?.indices.includes(current)){
      const owner=fromZone
      openDepartment(owner)
      if(restore)keyboardTarget=labels[former]
      return
    }
    setTracking(false);home();callbacks.back?.()
    if(restore)keyboardTarget=departments[previous]||overviewButton
  }
  const overviewButton=button('Обзор','Показать весь офис',back);
  const follow=button('','Следить за работой команды',()=>{
    setTracking(!tracking)
    if(tracking)watch()
  })
  follow.classList.add('roomObserve')
  follow.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3.1"/></svg><span>Следить</span>'
  follow.hidden=true;setTracking(false)
  const orbit=button('⟳','Посмотреть с другой стороны',()=>{
    portrait=!portrait
    orbit.setAttribute('aria-pressed',String(portrait))
    orbit.title=portrait?'К монитору':'Посмотреть с другой стороны'
    orbit.setAttribute('aria-label',orbit.title)
    focus(current,tracking)
  })
  orbit.classList.add('roomOrbit')
  orbit.hidden=true
  const maxZoom=()=>groups?13:3.8;
  function magnify(zoom){
    setTracking(false);
    move({...aim,zoom:clamp(zoom,.78,maxZoom())});
  }
  button('−','Отдалить',()=>magnify((aim||pos).zoom-.3));
  button('+','Приблизить',()=>magnify((aim||pos).zoom+.3));
  const night=button('☾','Вечерний свет',()=>{
    mode=!mode;night.textContent=mode?'☀':'☾';night.setAttribute('aria-pressed',mode);
    night.title=mode?'Дневной свет':'Вечерний свет';night.setAttribute('aria-label',night.title);
    top.intensity=mode?.76:1.62;sun.intensity=mode?.42:2.05;sky.intensity=mode?.6:1.12;ambient.intensity=mode?23:12;
    if(groups)base?.update(agents,{paused:state.paused,night:mode});
    host.classList.toggle('evening',mode);invalidate();
  });
  const wide=button('⛶','Развернуть офис',()=>{
    const root=host.closest('#floor')||host;root.classList.toggle('roomWide');
    wide.setAttribute('aria-pressed',root.classList.contains('roomWide'));
    wide.title=root.classList.contains('roomWide')?'Свернуть офис':'Развернуть офис';
    wide.setAttribute('aria-label',wide.title);callbacks.wide?.(root.classList.contains('roomWide'));invalidate();
  });
  function home(keep=false){
    if(!keep)setTracking(false);desk.hide();orbit.hidden=true;current=zone=fromZone=-1;move(normal);callbacks.focus?.(-1);
  }
  function extent(w,d,yaw,pitch){
    const c=Math.abs(Math.cos(yaw)),s=Math.abs(Math.sin(yaw));
    const aspect=(host.clientWidth||1)/(host.clientHeight||1);
    return Math.max((w*c+d*s)*1.038/aspect,(4.34*Math.cos(pitch)+(d*c+w*s)*Math.sin(pitch))*1.055);
  }
  function department(index){
    const z=base?.zones?.[index];if(!z)return;
    const yaw=z.x>0?-.19:.19,pitch=.62;
    setTracking(false);desk.hide();orbit.hidden=true;current=fromZone=-1;zone=index;
    move({tx:z.x,ty:1.47,tz:z.z,yaw,pitch,offset:0,zoom:extent(base.width,base.depth,yaw,pitch)/extent(z.width,z.depth,yaw,pitch)});
  }
  function focus(index,auto=false){
    if(!auto)setTracking(false);
    const d=base?.points[index];if(!d)return home();
    if(zone>=0)fromZone=zone
    current=index;zone=-1;
    orbit.hidden=!groups
    const front=groups&&portrait
    const direction=d.yaw||0
    const yaw=direction+(d.x>1?-1:1)*(front?2.16:.53),pitch=groups?(front?.37:.43):.36;
    const zoom=groups?extent(base.width,base.depth,yaw,pitch)/Math.max(front?2.54:3.42,(front?3.5:4.2)*(host.clientHeight||1)/(host.clientWidth||1)):clamp(base.width/4,2.1,3.45);
    // Keep the seat as the pivot. Reserve space for its panel in screen coordinates.
    const offset=groups&&state.run&&host.clientWidth>735?.18:0
    const target=localOffset(d.x,d.z,direction,0,front?.52:.19)
    move({tx:target.x,ty:front?1.12:1.03,tz:target.z,offset,zoom:Math.min(zoom,maxZoom()),yaw,pitch});
    desk.update(agents,current,state);
    callbacks.focus?.(current);
  }
  function select(index){focus(index);callbacks.select?.(index)}
  function openDepartment(index){department(index);callbacks.zone?.(index)}
  function populate(){
    base?.dispose();
    normal=groups?overview:studio;
    const radius=groups?22:10;
    if(groups)sun.position.set(-16,26,-21)
    else sun.position.set(6,10,5)
    Object.assign(shadow.camera,{left:-radius,right:radius,bottom:-radius,top:radius,far:groups?75:32});
    shadow.camera.updateProjectionMatrix();renderer.shadowMap.needsUpdate=true;
    host.classList.toggle('roomCampus',!!groups);
    base=groups?campus(scene,agents,groups,persona):furnish(scene,agents.map(a=>a.role),agents.map(a=>a.name));
    current=zone=fromZone=-1;aim=keyboardTarget=drag=pinch=null;Object.assign(pos,normal);layer.replaceChildren();
    labels=base.points.map((d,i)=>{
      const b=node('button','roomBadge',layer);
      b.type='button';b.style.setProperty('--swatch',d.who.color);
      node('i','lamp',b);node('b','person',b,d.who.name);
      node('span','job',b,agents[i].role);
      b.onclick=e=>{select(i);if(e.detail===0)keyboardTarget=overviewButton};
      return b;
    });
    departments=(groups||[]).map((g,i)=>{
      const el=node('button','roomZone',layer);el.type='button';
      el.style.setProperty('--zone',g.color);
      node('i','',el);node('b','',el,g.name);node('span','',el,String(g.indices.length));
      el.title=g.name+' · сотрудников '+g.indices.length;
      el.setAttribute('aria-label',el.title);el.onclick=e=>{
        openDepartment(i)
        if(e.detail===0)keyboardTarget=labels[g.indices[0]]||overviewButton
      };
      return el;
    });
    vacancies=(groups||[]).map((g,i)=>{
      if(!base.zones[i].vacancy||!callbacks.recruit)return null
      const el=node('button','roomVacancy',layer)
      el.type='button';el.hidden=true;el.title='Пригласить специалиста в отдел «'+g.name+'»'
      el.setAttribute('aria-label',el.title)
      node('b','',el,'+');node('span','',el,'Место')
      el.onclick=()=>callbacks.recruit(g.id)
      return el
    })
  }
  function updateLinks(){
    const links=(state.paused||!Array.isArray(state.links))?[]:state.links.filter(({from,to})=>from!==to&&base.points[from]&&base.points[to]&&(agents[from].active||agents[to].active));
    const stamp=JSON.stringify(links.map(l=>[l.from,l.to]));
    if(stamp===routeKey)return false;
    routeKey=stamp;flow.replaceChildren();
    routes=links.map(({from,to})=>{
      const glow=svg('path',flow),path=svg('path',flow),arrow=svg('polygon',flow),dot=svg('circle',flow),end=svg('circle',flow);
      glow.setAttribute('class','roomGlow');arrow.setAttribute('points','-6,-4 5,0 -6,4 -3,0');
      dot.setAttribute('r','3.2');end.setAttribute('r','2.1');
      return {from,to,path,glow,arrow,dot,end};
    });
    return true;
  }
  function update(list,opts={}){
    if(!Array.isArray(list))return;
    state=opts;agents=list;
    groups=Array.isArray(opts.groups)&&opts.groups.length===6?opts.groups:null;
    const stamp=JSON.stringify([list.map(a=>[a.role,a.name]),groups?.map(g=>[g.id,g.name,g.color,g.indices])]);
    const rebuild=key!==stamp;
    if(rebuild){key=stamp;populate()}
    const monitors=groups?base.update(list,{paused:opts.paused,night:mode}):updateBoard(base.board,agents,state.paused,state.title);
    let dirty=updateLinks()||monitors||rebuild;
    base.points.forEach((d,i)=>{
      const a=list[i],el=labels[i];
      if(!groups&&updateMonitor(d,a,state.paused))dirty=true;
      const line=[d.who.name,a.role,state.paused&&a.active?'На паузе':a.status].join(' · ');
      const live=!!a.active&&!state.paused;
      const suggested=!!a.suggested&&!live;
      if(el.title===line&&el.classList.contains('isLive')===live&&el.classList.contains('isSuggested')===suggested)return;
      dirty=true;
      el.setAttribute('aria-label',suggested?line+' · Предложен в команду':line);el.title=line;
      el.classList.toggle('isSuggested',suggested);
      el.classList.toggle('isLive',live);
      el.classList.toggle('isQuestion',/вопрос|уточнени|жд[её]т ответа/i.test(a.status||''));
      el.classList.toggle('isDone',a.status==='Завершено');
    });
    watch();desk.update(agents,current,state);
    if(dirty)invalidate();
  }
  function render(now){
    frame=0;if(!base||!host.clientWidth||!host.clientHeight||document.hidden)return;
    if(aim){
      const blend=lastMove?1-Math.exp(-clamp(now-lastMove,4,50)/79):.23;
      let gap=0;
      for(const field in aim){let diff=aim[field]-pos[field];gap+=Math.abs(diff);pos[field]+=diff*blend}
      lastMove=now;
      if(gap<.012){Object.assign(pos,aim);aim=null;lastMove=null}else invalidate();
    }
    const w=host.clientWidth,h=host.clientHeight;
    if(width!==w||height!==h){width=w;height=h;renderer.setSize(w,h,false)}
    const {yaw,pitch,tx,ty,tz,zoom}=pos;
    const c=Math.cos(yaw),ratio=w/h;
    let half=extent(base.width,base.depth,yaw,pitch)*.5/zoom;
    const distance=groups?54:24;
    base.see?.(zoom>2?current:-1,yaw)
    camera.position.set(tx+distance*Math.sin(yaw)*Math.cos(pitch),ty+distance*Math.sin(pitch),tz+distance*c*Math.cos(pitch));
    camera.lookAt(tx,ty,tz);
    camera.updateMatrixWorld();
    // Reserve room only for signs underneath the floating controls. Adjust
    // the camera so the labels, pointer hit tests and desks stay registered.
    let lift=0;
    if(groups && zoom<1.85 && h>145){
      const tools=controls.getBoundingClientRect(),box=host.getBoundingClientRect();
      const floor=tools.bottom-box.top+(w<760?16:21);
      const edge=tools.left-box.left-Math.min(w*.15,97);
      const point=new T.Vector3(),unit=h/(2*half*Math.max(1,zoom));
      for(const row of base.zones){
        const {x,y}=point.copy(row.anchor).applyMatrix4(camera.matrixWorldInverse);
        const weight=clamp((w*.5+x*unit-edge+24)/24,0,1);
        const shortage=(floor-h*.5+y*unit)*weight;
        if(shortage>0)lift=Math.max(lift,half*shortage/(h-floor));
      }
      lift*=clamp((1.85-zoom)/.85,0,1);
      half+=lift;
    }
    const shift=2*half*ratio*pos.offset;
    Object.assign(camera,{top:half+lift,bottom:lift-half,left:-half*ratio-shift,right:half*ratio-shift});
    camera.updateProjectionMatrix();
    renderer.render(scene,camera);
    const density=w*3/(2*half*ratio);
    host.classList.toggle('roomMini',density<118);
    host.classList.toggle('roomCompact',density<209);
    const floorView=!!groups&&current<0&&zone<0;
    host.classList.toggle('roomOverview',floorView);
    host.classList.toggle('roomDepartment',zone>=0);
    overviewButton.textContent=groups&&(zone>=0||current>=0)?'Назад':'Обзор';
    overviewButton.setAttribute('aria-label',fromZone>=0&&current>=0?'Вернуться в отдел':'Показать весь офис')
    overviewButton.title=overviewButton.getAttribute('aria-label')
    function project(anchor){
      const p=anchor.clone().project(camera);
      return {x:(.5+p.x*.5)*w,y:(.5-p.y*.5)*h};
    }
    function place(el,{x,y},show,margin){
      el.hidden=!show||x<0||x>w||y<0||y>h;
      if(!el.hidden){el.style.left=clamp(x,margin,w-margin)+'px';el.style.top=clamp(y,14,h-16)+'px'}
    }
    const coords=base.points.map(d=>project(d.anchor));
    // Текст умещается в проекции стола. На узком экране остаётся только знак.
    const deskWidth=Math.floor(2.28*density/3*Math.abs(c));
    host.style.setProperty('--deskWidth',clamp(deskWidth,32,115)+'px');
    host.classList.toggle('roomPins',floorView&&deskWidth<40);
    const signs=departments.map((el,i)=>{
      const p=project(base.zones[i].anchor);
      place(el,p,floorView,Math.min(w*.14,80));return p;
    });
    vacancies.forEach((el,i)=>{
      if(el)place(el,project(base.zones[i].vacancy.anchor),zone===i,39)
    })
    const tags=[];
    labels.forEach((el,i)=>{
      const show=!groups?current<0:zone>=0?groups[zone].indices.includes(i):floorView&&(el.classList.contains('isLive')||el.classList.contains('isQuestion')||el.classList.contains('isSuggested'));
      const d=base.points[i],p=show&&groups?project(d.pin):coords[i];
      place(el,p,show,floorView?8:31);
      if(floorView&&!el.hidden)tags.push({...p,el});
    });
    // Разрешаем длинное имя, когда соседние места не подписаны.
    tags.forEach(p=>{
      let max=106;
      for(const q of tags)if(q!==p&&Math.abs(q.y-p.y)<22)max=Math.min(max,Math.abs(q.x-p.x)-3);
      p.el.style.setProperty('--pinWidth',Math.max(31,Math.floor(max))+'px');
    });
    flow.style.display=current>=0?'none':'';
    for(const {from,to,path,glow,arrow,dot,end} of routes){
      const a=coords[from],b=coords[to],lift=clamp(Math.hypot(a.x-b.x,a.y-b.y)*.27,26,135);
      const bend=(b.y-a.y)*.18;
      const cx=(a.x+b.x)*.5+bend,midY=(a.y+b.y)*.5;
      let cy=midY-lift;
      if(floorView){
        // Из нескольких дуг выбираем ту, что обходит таблички отделов.
        let best=Infinity;
        for(const offset of [-lift,-lift*.46,lift*.47,lift]){
          let score=0;
          for(let j=1;j<20;j++){
            const t=j/20,u=1-t,x=a.x*u*u+cx*2*t*u+b.x*t*t,y=a.y*u*u+(midY+offset)*2*t*u+b.y*t*t;
            if(y<8||y>h-8)score+=5;
            for(const sign of signs)if(Math.abs(x-sign.x)<74&&Math.abs(y-sign.y)<19)score++;
          }
          if(score<best){best=score;cy=midY+offset}
          if(!score)break;
        }
      }
      const line='M'+a.x+' '+a.y+' Q'+cx+' '+cy+' '+b.x+' '+b.y;
      path.setAttribute('d',line);glow.setAttribute('d',line);
      const t=.69,u=1-t,x=a.x*u*u+cx*2*t*u+b.x*t*t,y=a.y*u*u+cy*2*t*u+b.y*t*t;
      const angle=Math.atan2(u*(cy-a.y)+t*(b.y-cy),u*(cx-a.x)+t*(b.x-cx))*180/Math.PI;
      arrow.setAttribute('transform','translate('+x+' '+y+') rotate('+angle+')');
      dot.setAttribute('cx',b.x);dot.setAttribute('cy',b.y);end.setAttribute('cx',a.x);end.setAttribute('cy',a.y);
    }
    if(keyboardTarget&&(!keyboardTarget.hidden||!aim)){
      const target=keyboardTarget.hidden?overviewButton:keyboardTarget
      keyboardTarget=null
      target.focus({preventScroll:true})
    }
    host.dataset.ready='true';
  }
  function hit(x,y){
    if(!base)return -1;
    let best=Infinity,index=-1;
    for(const [i,d] of base.points.entries()){
      if(!d||d.section?.hidden)continue;
      const pt=(d.hit?.clone()||new T.Vector3(d.x,1.12,d.z+.37)).project(camera);
      const dist=Math.hypot((pt.x*.5+.5)*width-x,(.5-pt.y*.5)*height-y);
      const unit=width/(camera.right-camera.left);
      if(dist<unit*1.32&&dist<best){best=dist;index=i}
    }
    return index;
  }
  function hitZone(x,y){
    if(!groups||!base||!width||!height)return -1;
    const ray=new T.Raycaster(),p=new T.Vector3();
    ray.setFromCamera({x:x/width*2-1,y:1-y/height*2},camera);
    if(!ray.ray.intersectPlane(new T.Plane(new T.Vector3(0,1,0),0),p))return -1;
    return base.zones.findIndex(z=>Math.abs(p.x-z.x)<=z.width/2&&Math.abs(p.z-z.z)<=z.depth/2);
  }
  function vacant(x,y){
    if(!groups||!callbacks.recruit||current>=0||!base)return -1
    return base.zones.findIndex((z,i)=>{
      if(!z.vacancy||zone>=0&&i!==zone)return false
      const pt=z.vacancy.hit.clone().project(camera)
      return Math.hypot((pt.x*.5+.5)*width-x,(.5-pt.y*.5)*height-y)<width/(camera.right-camera.left)
    })
  }
  canvas.onpointerdown=e=>{
    if(e.button!==0||drag||pinch||!e.isPrimary)return;
    canvas.setPointerCapture(e.pointerId);
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,moved:false};
  };
  canvas.onpointermove=e=>{
    if(!drag){canvas.style.cursor=hit(e.offsetX,e.offsetY)>=0||hitZone(e.offsetX,e.offsetY)>=0?'pointer':'grab';return}
    if(drag.id!==e.pointerId)return;
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y;
    if(!drag.moved){
      if(Math.hypot(dx,dy)<4)return;
      drag.moved=true;setTracking(false);canvas.style.cursor='grabbing';
    }
    aim=lastMove=null;
    // The front of the room follows the drag. Up raises the viewpoint.
    // Integrate deltas so reversing at a stop responds immediately.
    const deskView=current>=0&&groups;
    const center=deskView?(base.points[current].yaw||0):0;
    const yaw=deskView?clamp(pos.yaw-dx*.006,center-2.62,center+2.62):clamp(pos.yaw-dx*.004,-.86,.98);
    const pitch=clamp(pos.pitch-dy*.004,.22,1.04);
    if(current>=0||zone>=0){
      const span=(y,p)=>extent(base.width,base.depth,y,p);
      pos.zoom=clamp(pos.zoom*span(yaw,pitch)/span(pos.yaw,pos.pitch),.78,maxZoom());
    }
    Object.assign(pos,{yaw,pitch});
    drag.x=e.clientX;drag.y=e.clientY;invalidate();
  };
  function endDrag(e){
    if(drag&&(!e||drag.id===e.pointerId)){drag=null;canvas.style.cursor='grab'}
  }
  canvas.onpointerup=e=>{
    if(!drag||drag.id!==e.pointerId)return;
    const click=!drag.moved&&Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<4;
    endDrag(e);
    if(click){
      const i=hit(e.offsetX,e.offsetY),k=hitZone(e.offsetX,e.offsetY),vacancy=vacant(e.offsetX,e.offsetY);
      if(vacancy>=0)callbacks.recruit(groups[vacancy].id)
      else if(i>=0)select(i);
      else if(k>=0&&current<0&&k!==zone)openDepartment(k);
      else back();
    }
  };
  canvas.onpointercancel=canvas.onlostpointercapture=endDrag;
  canvas.onwheel=e=>{
    if(!e.ctrlKey&&!e.metaKey)return;e.preventDefault();
    if(pinch||!e.deltaY)return;
    const unit=e.deltaMode===1?16:e.deltaMode===2?height:1;
    magnify((aim||pos).zoom*Math.exp(clamp(-e.deltaY*unit*.012,-.32,.32)));
  };
  // WKWebView reports trackpad pinch as a cumulative scale, unlike Ctrl-wheel.
  canvas.addEventListener('gesturestart',e=>{
    e.preventDefault();endDrag();pinch=(aim||pos).zoom;
  },{passive:false});
  canvas.addEventListener('gesturechange',e=>{
    if(!pinch)return;
    e.preventDefault();
    if(Number.isFinite(e.scale)&&e.scale>0)magnify(pinch*e.scale);
  },{passive:false});
  canvas.addEventListener('gestureend',e=>{e.preventDefault();pinch=null},{passive:false});
  const observer=new ResizeObserver(invalidate);observer.observe(host);
  const keydown=e=>{
    if(e.key!=='Escape'||document.querySelector('dialog[open]')||!host.clientWidth)return;
    if(current>=0||zone>=0)back();
    else if(host.closest('.roomWide'))wide.click();
  };
  document.addEventListener('keydown',keydown);
  document.addEventListener('visibilitychange',invalidate);
  canvas.addEventListener('webglcontextlost',()=>callbacks.failed?.(),{once:true});
  host.classList.add('mounted');
  return {update,focus,department,home,redraw:invalidate,dispose(){
    document.removeEventListener('keydown',keydown);document.removeEventListener('visibilitychange',invalidate);
    observer.disconnect();cancelAnimationFrame(frame);base?.dispose();sun.shadow.dispose();renderer.dispose();
    host.replaceChildren();host.classList.remove('mounted','roomCampus','roomOverview','roomPins','roomDepartment','roomCompact','roomMini','evening');
  }};
}
window.LumioRoom={mount,persona,createDirectory,recordedText};
window.LumioRoom.avatar=(role,name)=>{
  const {color,look}=persona(role,name);
  const skin=['#e3ac87','#daa180','#ad6f51','#f4bd99','#e6af8a','#c28462','#e7b08e','#d4a080'][look];
  const hair=['#493129','#37282c','#231d20','#a7472e','#5b3826','#332928','#a66f42','#2e2222'][look];
  const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
  svg.setAttribute('viewBox','0 0 42 42');svg.setAttribute('aria-hidden','true');
  const extra=look===0?'<circle cx="23" cy="8" r="6"/>':[3,4,6,7].includes(look)?'<rect x="10" y="12" width="22" height="19" rx="8"/>':'';
  svg.innerHTML='<circle cx="21" cy="21" r="20" fill="'+color+'" opacity=".22"/><g fill="'+hair+'">'+extra+'<ellipse cx="21" cy="17" rx="11" ry="12"/></g><path fill="'+color+'" d="M7 35q2-9 14-9t14 9q-13 12-28 0"/><rect x="12" y="10" width="18" height="18" rx="9" fill="'+skin+'"/><path fill="'+hair+'" d="M11 17Q9 5 21 5q11 0 10 14l-6-8q-8 6-14 6"/><path stroke="#30222d" stroke-width="1.8" stroke-linecap="round" d="M17 19v1m8-1v1"/><path stroke="#81483c" stroke-width="1.4" d="M18 23q3 2 6 0" fill="none"/>';
  return svg;
};

import {attachMention,filmEditor} from './composer.js'
window.LumioRoom.attachMention=attachMention
window.LumioRoom.filmEditor=filmEditor
