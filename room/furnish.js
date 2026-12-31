import * as T from 'three';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
import {mergeGeometries} from 'three/addons/utils/BufferGeometryUtils.js';

export function persona(role,realName){
  role=String(role||'');
  const people={'Координатор':['Мудрец','#8f87fd',0],'Проверяющий':['Ворчун','#c2e584',1],'Программист':['Умник','#5ae3c4',2],'Дизайнер':['Кисточка','#ffb776',3],'Редактор презентаций':['Слайдик','#69d9be',4],'Видеомонтажёр':['Склейка','#ff9965',5],'Методист':['Знайка','#f7a7c7',6],'Редактор':['Перо','#70beff',7],'Браузер':['Искатель','#7db3fa',5],'Тестировщик':['Ловкач','#ffa19e',3],'Сборщик':['Мастер','#6ed2b3',2],'Аналитик':['Считалкин','#ffd475',6],'Исполнитель 1':['Быстрик','#65cfbf',2],'Исполнитель 2':['Силач','#ffb275',3],'Исследователь':['Любознайка','#78baff',5],'Копирайтер':['Словечко','#ff9aa6',7],'Архитектор':['Зодчий','#96dbe4',4],'UX-дизайнер':['Удобник','#f7b981',3],'Автор':['Поэт','#90cfef',1]};
  const fallback=['Хитрец','Умелец','Звонок','Кнопка','Искра','Храбрец','Мечтатель','Облачко'];
  let h=0; for (const c of role) h=(h*31+c.charCodeAt(0))%32767;
  const [name,color,look]=people[role]||[fallback[h%8],['#bcadff','#ffbf7b','#86e6cf','#79baf3'][h%4],h%8];
  if(realName && realName!==name){
    for(const c of String(realName))h=(h*31+c.charCodeAt(0))%32767;
    return {name:String(realName),look:h%8,color:['#ccafff','#88ceff','#81e0c3','#ff997b','#e6ce81','#f6accc','#95dbdf','#bcdd89','#d5ad91','#abaaff'][h%10]};
  }
  return {name,color,look};
}

function surface(w,h,draw){
  const c=document.createElement('canvas');c.width=w;c.height=h;
  const p=c.getContext('2d');draw(p,w,h);
  const t=new T.CanvasTexture(c);t.colorSpace=T.SRGBColorSpace;t.anisotropy=4;return t;
}

function screenMap(w,h) {
  const map=surface(w,h,()=>{});return {map,ctx:map.image.getContext('2d')};
}
function clipped(p,str,width){
  let s=String(str||'').replace(/\s+/g,' ').trim().slice(0,120),orig=s;
  while(s.length&&p.measureText(s).width>width)s=s.slice(0,-1);
  return s+(orig===s?'':'…');
}
function clockword(agent){
  return agent.active?'В работе':agent.status==='Завершено'?'Готово':agent.status||'Ожидание';
}
export function updateMonitor(d,a,paused){
  const {map,ctx:p}=d.display,{name,color}=d.who;
  const front=paused&&a.active?'На паузе':a.status;
  const key=[name,a.role,front,!!a.active,(a.text||'').slice(-260)].join('#');
  if(key===d.last)return false;d.last=key;
  const live=a.active&&!paused;
  p.fillStyle=live?'#eff4ff':'#1b2435';p.fillRect(0,0,512,300);
  p.fillStyle='#121929';p.fillRect(0,0,512,64);
  p.fillStyle=color;p.beginPath();p.arc(34,32,12,0,Math.PI*2);p.fill();
  p.font='bold 27px system-ui';p.fillStyle='#e7eefa';p.fillText(clipped(p,name+' · '+a.role,417),61,43);
  p.fillStyle=live?'#253661':color;
  p.font='bold 27px system-ui';p.fillText(clipped(p,front,453),24,111);
  p.fillStyle=live?'#283442':'#d6dfec';p.font='21px system-ui';
  let text=String(a.text||'').replace(/\s+/g,' ').trim().slice(-188);
  for(let i=0;i<5&&text.length;i++){
    let piece=clipped(p,text,448).replace(/…$/,'');
    if(piece.length<text.length&&piece.lastIndexOf(' ')>14)piece=piece.slice(0,piece.lastIndexOf(' '));
    if(!piece)break;
    p.fillText(piece,24,151+i*29);text=text.slice(piece.length).trim();
  }
  map.needsUpdate=true;
  d.pilot.color.set(live?color:a.status==='Завершено'?'#86ddb3':'#778193');
  d.ring.visible=live;
  return true;
}
export function updateBoard(board,agents,paused,title){
  const {ctx:p,map}=board;
  const state=paused?'Пауза':agents.some(x=>x.active)?'В работе':agents.some(x=>x.status==='Завершено')?'Запись работы':'Офис команды';
  const key=[state,...agents.map(a=>a.role+clockword(a)),title].join('|');
  if(key===board.last)return false;board.last=key;
  p.fillStyle='#142333';p.fillRect(0,0,896,378);
  p.fillStyle='#f9eedb';p.font='bold 53px system-ui';p.fillText('Lumo',40,78);p.font='28px system-ui';p.fillStyle='#b8c5d6';p.fillText('Live',200,77);
  p.fillStyle='#b3e8d9';p.font='bold 29px system-ui';p.textAlign='right';p.fillText(state,850,75);p.textAlign='left';
  p.fillStyle='#e4edf7';p.font='29px system-ui';p.fillText(clipped(p,title||'Рабочие места команды',797),42,134);
  const count=Math.ceil(agents.length/2);
  agents.forEach((a,i)=>{
    const x=44+(i>=count?414:0),y=188+(i%count)*Math.min(69,174/count),who=persona(a.role,a.name);
    p.fillStyle=who.color;p.beginPath();p.arc(x+8,y-7,8,0,Math.PI*2);p.fill();
    p.font='bold 24px system-ui';p.fillStyle='#f6f7f9';p.fillText(clipped(p,who.name,128),x+32,y);
    p.font='23px system-ui';p.fillStyle=who.color;p.fillText(clipped(p,paused&&a.active?'Пауза':clockword(a),183),x+172,y);
  });
  map.needsUpdate=true;return true;
}

export function furnish(scene,roles,names=[]){
  const count=roles.length,columns=count<=2?Math.max(1,count):Math.ceil(count/2),rows=Math.ceil(count/columns);
  const width=Math.max(9.8,columns*3.05+3.45),depth=rows>1?9.1:7.3,back=-depth/2,left=-width/2,right=width/2;
  const points=[],dynamics=[],staticParts=[],materials=new Set(),textures=new Set(),geometries=new Set();
  const temp=new T.Object3D();
  let seed=97531;
  const rnd=()=>((seed=seed*16807%2147483647)/2147483647);
  const vector=(x,y,z)=>new T.Vector3(x,y,z);
  const track=m=>{materials.add(m);if(m.map)textures.add(m.map);return m};
  function insert(g,m,x=0,y=0,z=0,rx=0,ry=0,rz=0){
    geometries.add(g);let obj=new T.Mesh(g,track(m));obj.position.set(x,y,z);obj.rotation.set(rx,ry,rz);scene.add(obj);dynamics.push(obj);return obj;
  }
  function part(g,c,x,y,z,rx=0,ry=0,rz=0,scale=[1,1,1],q){
    const geometry=g.index?g.toNonIndexed():g;
    geometry.deleteAttribute('uv');
    temp.position.set(x,y,z);temp.rotation.set(rx,ry,rz);if(q)temp.quaternion.copy(q);
    temp.scale.set(...scale);temp.updateMatrix();
    geometry.applyMatrix4(temp.matrix);
    const color=new T.Color(c),n=geometry.attributes.position.count,cs=new Float32Array(n*3);
    for(let i=0;i<n;i++)color.toArray(cs,i*3);
    geometry.setAttribute('color',new T.BufferAttribute(cs,3));staticParts.push(geometry);
    if(g!==geometry)g.dispose();
  }
  const block=(x,y,z,w,h,d,c,round=0,yaw=0)=>part(round?new RoundedBoxGeometry(w,h,d,1,round):new T.BoxGeometry(w,h,d),c,x,y,z,0,yaw);
  const oval=(x,y,z,a,b,c,color,rx=0,ry=0,rz=0)=>part(new T.SphereGeometry(1,12,9),color,x,y,z,rx,ry,rz,[a,b,c]);
  const cyl=(x,y,z,top,bottom,h,c,n=18)=>part(new T.CylinderGeometry(top,bottom,h,n),c,x,y,z);
  function bar(a,b,r,c,rt=r){
    const u=vector(...a),v=vector(...b),dir=v.clone().sub(u);
    const center=v.clone().add(u).multiplyScalar(.5);
    const q=new T.Quaternion().setFromUnitVectors(vector(0,1,0),dir.clone().normalize());
    part(new T.CylinderGeometry(rt,r,dir.length(),10),c,...center.toArray(),0,0,0,[1,1,1],q);
  }
  const unlit=(color,extra={})=>new T.MeshBasicMaterial({color,...extra});
  function lightbar(x,y,z,w,h,d,c){insert(new T.BoxGeometry(w,h,d),unlit(c),x,y,z)}
  const shadow=surface(128,128,p=>{
    let g=p.createRadialGradient(64,64,0,64,64,64);g.addColorStop(0,'rgba(49,25,18,.64)');g.addColorStop(.45,'rgba(49,25,18,.37)');g.addColorStop(1,'rgba(49,25,18,0)');p.fillStyle=g;p.fillRect(0,0,128,128);
  });
  const soft=track(unlit(0xffffff,{map:shadow,transparent:true,opacity:.73,depthWrite:false}));
  function contact(x,y,z,w,h){
    const m=insert(new T.PlaneGeometry(w,h),soft,x,y+.007,z,-Math.PI/2);m.renderOrder=1;
  }
  const wood='#ac754b',lightWood='#e2b783',darkWood='#754828',ink='#242733',cream='#f2e6d3',brass='#c38a46',rail='#33424d';
  block(0,-.31,0,width+.1,.44,depth+.12,'#42383c',.09);
  block(0,-.116,0,width+.15,.18,depth+.17,wood,.04);
  const floor=surface(1536,1024,(p,w,h)=>{
    p.fillStyle='#9e7251';p.fillRect(0,0,w,h);
    for(let i=0;i<34;i++){
      const y=i*h/34;
      for(let x=-Math.floor(rnd()*310);x<w;x+=312){
        const hue=30+rnd()*3;p.fillStyle='hsl('+hue+',42%,'+(66+rnd()*7)+'%)';p.fillRect(x+.6,y+.6,311,h/34-.9);
        for(let j=0;j<20;j++){p.fillStyle=rnd()>.5?'#5c2c1a0b':'#ffffff13';p.fillRect(x+rnd()*80,y+2+rnd()*26,rnd()*223,1.3)}
      }
    }
  });
  const fp=insert(new T.PlaneGeometry(width,depth),new T.MeshStandardMaterial({map:floor,roughness:.88}),0,0,0,-Math.PI/2);fp.receiveShadow=true;
  // Evening light, distant silhouettes and a timber window reveal.
  const skyline=surface(2048,512,(p,w,h)=>{
    const g=p.createLinearGradient(0,0,0,h);g.addColorStop(0,'#556992');g.addColorStop(.45,'#adbdde');g.addColorStop(.73,'#ffd3ab');g.addColorStop(1,'#ffeabf');p.fillStyle=g;p.fillRect(0,0,w,h);
    p.fillStyle='#ffffe4';p.beginPath();p.arc(w*.84,h*.39,40,0,Math.PI*2);p.fill();
    for(let k=0;k<3;k++){
      for(let x=-5;x<w;){
        const bw=42+rnd()*108,y=h*(.26+.145*k+.39*rnd());
        p.fillStyle=['#9199b2','#667697','#3b4e6a'][k];p.fillRect(x,y,bw,h);
        if(rnd()>.58)p.fillRect(x+bw*.48,y-28,3,33);
        for(let j=y+10;j<h;j+=16)for(let i=x+6;i<x+bw-9;i+=12){
          p.fillStyle=rnd()>.74?'#ffe9ae':'#ced9ff25';p.fillRect(i,j,6,8);
        }
        x+=bw+3;
      }
    }
  });
  insert(new T.PlaneGeometry(width,3.55),unlit(0xffffff,{map:skyline}),0,2.01,back-.08);
  block(0,.22,back,width,.45,.26,darkWood);
  block(0,3.82,back,width,.25,.34,wood);
  block(0,.49,back+.05,width,.085,.58,lightWood,.016);
  for(let x=left;x<right+.02;x+=width/Math.ceil(width/1.53)){
    block(x,2.1,back+.06,.086,3.42,.14,rail);
    block(x,2.1,back+.14,.023,3.42,.025,lightWood);
  }
  block(0,3.15,back+.065,width,.058,.14,rail);
  block(0,1.02,back+.05,width,.065,.12,rail);
  // Wall with real, event-driven status board.
  block(0,2,back+.22,4.72,4,.34,'#40352f');
  for(let i=0;i<34;i++)block(-2.31+i*.14,2,back+.43,.085,3.97,.115,i%3?wood:darkWood);
  block(0,2.31,back+.6,4.33,1.91,.145,ink,.055);
  const board=screenMap(896,378);
  insert(new T.PlaneGeometry(4.16,1.75),unlit(0xffffff,{map:board.map}),0,2.31,back+.684);
  lightbar(0,3.78,back+.49,4.75,.038,.06,0xffdb94);
  block(0,.5,back+.72,4.71,.89,.73,darkWood,.035);
  block(0,.98,back+.72,4.8,.08,.8,lightWood,.017);
  for(let i=0;i<6;i++)block(-1.95+i*.78,.52,back+1.09,.755,.77,.04,i%2?wood:'#b98455',.018);
  // Shelving, art books and a changing selection of potted plants.
  function plant(x,z,size,y=0,type=0){
    contact(x,y,z,size*.88,size*.62);
    cyl(x,y+.16*size,z,size*.183,size*.14,size*.32,type?ink:'#e9d8bd');
    cyl(x,y+.32*size,z,size*.167,size*.167,.02,'#5a3724');
    for(let j=0;j<11;j++){
      const yaw=j*2.39,k=size*(.28+rnd()*.29),h=size*(.48+rnd()*.41),tx=x+Math.sin(yaw)*k*.4,tz=z+Math.cos(yaw)*k*.4;
      bar([x,y+.31*size,z],[tx,y+h,tz],size*.009,'#427449');
      oval(tx,y+h,tz,size*.089,size*.218,size*.038,['#35684f','#477856','#739d55','#265848'][j%4],.5+rnd()*.65,yaw,0);
    }
  }
  plant(left+.84,back+1.32,2.46);plant(right-.94,back+1.16,2.25);plant(1.85,back+.76,.8,1.02);plant(-1.85,back+.76,.64,1.02,1);
  const shelfZ=back+3.83;
  block(left,1.79,back+2.99,.18,3.62,6.1,'#c7af94');
  block(left+.11,1.55,shelfZ,.12,2.86,3.84,'#584838');
  for(let j=0;j<5;j++)block(left+.36,.34+j*.685,shelfZ,.68,.069,3.95,wood);
  for(let j=0;j<4;j++)block(left+.39,1.7,shelfZ-1.935+j*1.29,.62,2.78,.086,lightWood);
  for(let j=0;j<4;j++)for(let k=0;k<3;k++){
    const z=shelfZ-1.83+k*1.29,y=.375+j*.685;
    if((j+k)%4===2){plant(left+.45,z+.53,.54,y);continue}
    const n=3+Math.floor(rnd()*6);
    for(let i=0;i<n;i++){let h=.32+rnd()*.22;block(left+.38,y+h/2,z+.112*i+.1,.43,h,.096,['#a84930',cream,'#385975','#d19e55','#405644'][Math.floor(rnd()*5)])}
    lightbar(left+.683,y+.59,z+.53,.025,.02,1.14,0xffcb7c);
  }
  plant(left+.83,back+6.85,2);
  // Lounge next to the window.
  const SX=right-1.21,SZ=-.18;
  block(SX,.019,SZ,2.25,.032,4.73,'#c2af9c',.014);
  contact(SX,.04,SZ,2.05,4.91);
  block(SX+.39,.26,SZ,1.08,.38,3.66,'#244449',.1);
  block(SX+.84,.72,SZ,.25,1.03,3.57,'#365b58',.105);
  for(let k=-1;k<=1;k++){
    block(SX+.25,.52,SZ+k*1.08,.94,.27,1.059,'#668478',.105);
    block(SX+.677,.88,SZ+k*1.07,.26,.68,1.033,'#55736a',.111);
    if(k)block(SX+.415,.85,SZ+k*1.17,.23,.55,.57,k===1?'#cc773c':'#f6d69d',.114,k*.12);
  }
  for(const k of [-1,1])block(SX+.39,.62,SZ+k*1.73,1.1,.64,.218,'#4c746d',.09);
  cyl(SX-.53,.32,SZ,.056,.075,.53,rail);
  cyl(SX-.53,.58,SZ,.51,.51,.071,lightWood,36);
  plant(SX-.525,SZ,.39,.62);
  plant(right-.81,depth/2-1.08,1.36);
  const lampZ=SZ+2.05;
  cyl(SX,.1,lampZ,.31,.33,.13,ink);
  cyl(SX,1.18,lampZ,.023,.023,2.25,brass);
  insert(new T.CylinderGeometry(.276,.409,.46,24),unlit('#ffdfa4'),SX,2.12,lampZ);
  function human(x,z,who){
    const i=who.look,shirt=who.color,skin=['#e3ac87','#daa180','#ad6f51','#f4bd99','#e6af8a','#c28462','#e7b08e','#d4a080'][i],hair=['#493129','#37282c','#231d20','#a7472e','#5b3826','#332928','#a66f42','#2e2222'][i];
    for(const k of [-1,1]){
      const knee=[x+k*.206,.57,z-.462];
      bar([x+k*.131,.588,z-.014],knee,.111,'#32445b',.097);
      bar(knee,[x+k*.207,.17,z-.48],.098,'#354355',.069);
      oval(x+k*.207,.123,z-.55,.097,.083,.194,cream);
    }
    oval(x,.944,z-.035,.289,.399,.179,shirt,-.11);
    for(const k of [-1,1]){
      const joint=[x+k*.3,.94,z-.211];
      bar([x+k*.217,1.13,z-.05],joint,.094,shirt,.083);
      oval(x+k*.3,.94,z-.211,.087,.088,.085,shirt);
      bar(joint,[x+k*.173,.914,z-.528],.081,shirt,.06);
      oval(x+k*.16,.922,z-.56,.077,.047,.107,skin);
    }
    cyl(x,1.264,z-.09,.093,.092,.183,skin);
    oval(x,1.479,z-.124,.203,.24,.207,skin);
    oval(x,1.572,z-.084,.222,.193,.231,hair);
    for(const k of [-1,1]){
      oval(x+k*.199,1.456,z-.115,.039,.062,.047,skin);
      oval(x+k*.075,1.477,z-.315,.018,.021,.01,'#211d26');
    }
    if(i===0||i===3||i===4||i===6||i===7){
      oval(x,1.437,z+.025,.222,.252,.132,hair);
      if(i===0)oval(x,1.728,z+.057,.136,.128,.133,hair);
      else oval(x,1.305,z+.085,.165,.29,.108,hair);
    }else{
      oval(x-.042,1.68,z-.18,.207,.087,.145,hair,0,0,-.11);
    }
    if(i%3===2){
      for(const k of [-1,1])oval(x+k*.217,1.497,z-.098,.052,.098,.091,ink);
      part(new T.TorusGeometry(.23,.021,7,18,Math.PI),ink,x,1.51,z-.095);
    }
  }
  roles.forEach((role,index)=>{
    const who=persona(role,names[index]),col=index%columns,row=Math.floor(index/columns),x=(col-(columns-1)/2)*3.02-.27,z=(row-(rows-1)/2)*3.06-.22;
    const chairZ=z+.94,table=.865;
    contact(x,.001,z+.39,3.23,2.58);
    block(x,table-.051,z,2.39,.102,1.079,lightWood,.042);
    block(x,table-.127,z,2.26,.084,.87,darkWood);
    block(x-.864,.407,z,.507,.785,.94,'#e6d8bd',.029);
    for(let i=0;i<3;i++){block(x-.864,.177+i*.239,z+.483,.468,.206,.042,cream,.014);block(x-.864,.226+i*.239,z+.518,.167,.019,.027,rail)}
    for(let k of [-1,1])block(x+1.04,.397,z+k*.408,.083,.789,.084,ink);
    block(x,.875,z+.163,1.47,.016,.613,'#504843',.006);
    block(x,.916,z-.23,.546,.05,.345,ink,.023);
    block(x,1.155,z-.26,.108,.489,.108,rail,.018);
    block(x,1.487,z-.202,1.584,.976,.1,'#161c27',.039);
    const display=screenMap(512,300);
    insert(new T.PlaneGeometry(1.494,.868),unlit(0xffffff,{map:display.map}),x,1.504,z-.146);
    const pilot=track(unlit(who.color));
    insert(new T.BoxGeometry(.172,.017,.024),pilot,x,1.026,z-.139);
    block(x-.048,.918,z+.349,.793,.048,.247,'#e7e7e4',.019);
    for(let i=0;i<4;i++)block(x-.04,.944,z+.275+i*.047,.693,.008,.031,'#a5a9ae');
    oval(x+.54,.92,z+.314,.069,.037,.106,'#eae9e6');
    // Task light, notebook and cup.
    const side=index%2?1:-1;
    cyl(x+side*.985,.896,z-.256,.127,.148,.055,ink);
    bar([x+side*.985,.914,z-.256],[x+side*1.09,1.519,z-.337],.022,brass);
    bar([x+side*1.09,1.519,z-.337],[x+side*.91,1.638,z-.073],.023,brass);
    cyl(x+side*.91,1.578,z-.073,.074,.149,.158,rail);
    insert(new T.CylinderGeometry(.126,.126,.024,12),unlit('#ffdd96'),x+side*.91,1.498,z-.073);
    cyl(x-side*.911,.994,z+.211,.087,.079,.208,who.color);
    cyl(x-side*.911,1.098,z+.211,.069,.069,.006,'#4c3428');
    if(index%2)plant(x-side*.958,z-.244,.483,table);
    else block(x-side*.927,.889,z-.211,.282,.043,.388,'#e1a66b',.016,.14);
    contact(x,.003,chairZ,1.59,1.39);
    cyl(x,.289,chairZ,.066,.082,.423,ink);
    for(let k=0;k<5;k++){
      const a=k*Math.PI*2/5,ex=x+.361*Math.sin(a),ez=chairZ+.361*Math.cos(a);
      bar([x,.189,chairZ],[ex,.117,ez],.033,ink);
      oval(ex,.077,ez,.053,.064,.053,ink);
    }
    block(x,.49,chairZ,.667,.165,.619,'#2c3643',.065);
    block(x,.809,chairZ+.262,.633,.536,.129,'#324250',.062);
    block(x,.842,chairZ+.329,.086,.454,.058,ink,.023);
    human(x,chairZ,who);
    const ring=insert(new T.RingGeometry(.565,.605,44),unlit(who.color,{transparent:true,opacity:.95}),x,.017,chairZ,-Math.PI/2);
    points.push({x,z,who,display,pilot,ring,last:'',anchor:row===0&&rows>1?vector(x,2.16,z-.2):vector(x,.15,chairZ+.41)});
  });
  const merged=mergeGeometries(staticParts,false);
  const body=insert(merged,new T.MeshStandardMaterial({vertexColors:true,roughness:.78,metalness:.035}));
  body.castShadow=true;body.receiveShadow=true;
  staticParts.forEach(g=>g.dispose());staticParts.length=0;
  return {width,depth,points,board,dispose(){
    for(const o of dynamics)scene.remove(o);
    for(const set of [geometries,materials,textures])for(const x of set)x.dispose();
  }};
}
