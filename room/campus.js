import {paintDesk} from './screens.js'
import {deskPlan} from './layout.js'
import {decorate} from './interiors.js'
import {sightlines} from './sightlines.js'
import * as T from 'three';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';

// Все детали этажа разделяют геометрии, а рабочие мониторы — один атлас.
export function campus(scene,agents,groups,persona){
  const width=36,depth=21,points=[],zones=[],root=new T.Group();
  scene.add(root);
  let seed=8123;
  const rand=()=>((seed=seed*16807%2147483647)/2147483647);
  const V=(...a)=>new T.Vector3(...a),std=new T.MeshStandardMaterial({roughness:.78});
  const lit=new T.MeshBasicMaterial(),glass=new T.MeshPhongMaterial({color:0xacddee,opacity:.19,transparent:true,depthWrite:false,side:T.DoubleSide});
  const box=new T.BoxGeometry(),round=new RoundedBoxGeometry(1,1,1,1,.14);
  const ball=new T.SphereGeometry(1,10,7),tube=new T.CylinderGeometry(1,1,1,12);
  const plane=new T.PlaneGeometry(),batches=new Map(),tmp=new T.Object3D();
  const cut=sightlines()
  let pose=null;
  const placed=(x,y,z)=>pose?V(x,y,z).applyMatrix4(pose):V(x,y,z)
  function add(g,m,c,x,y,z,w,h,d,rx=0,ry=0,rz=0,order='XYZ'){
    const key=g.id+'-'+m.id;
    if(!batches.has(key))batches.set(key,{g,m,items:[]});
    tmp.position.set(x,y,z);tmp.scale.set(w,h,d);tmp.rotation.set(rx,ry,rz,order);tmp.updateMatrix();
    if(pose)tmp.matrix.premultiply(pose)
    const batch=batches.get(key),i=batch.items.push([tmp.matrix.clone(),new T.Color(c)])-1
    cut.add(batch,i)
    return i
  }
  const b=(...a)=>add(box,std,...a),r=(...a)=>add(round,std,...a),o=(...a)=>add(ball,std,...a);
  const cyl=(c,x,y,z,a,h)=>add(tube,std,c,x,y,z,a,h,a);
  const lamp=(...a)=>add(box,lit,...a);
  const ink=0x232e39,metal=0x52616e,oat=0xe6d6c3,brass=0xc69257,wood=0xb47c55,dark=0x604238;
  function paint(w,h,draw){
    const el=document.createElement('canvas');el.width=w;el.height=h;draw(el.getContext('2d'));
    const map=new T.CanvasTexture(el);map.colorSpace=T.SRGBColorSpace;map.anisotropy=4;return map;
  }
  const shade=new T.MeshBasicMaterial({transparent:true,depthWrite:false,map:paint(64,64,p=>{
    const f=p.createRadialGradient(32,32,1,32,32,32);f.addColorStop(0,'#1c102397');f.addColorStop(.55,'#1c102348');f.addColorStop(1,'#1c102300');p.fillStyle=f;p.fillRect(0,0,64,64);
  })});
  const shadow=(x,z,w,d,y=.023)=>add(plane,shade,0xffffff,x,y,z,w,d,1,-Math.PI/2);
  const view=new T.MeshBasicMaterial({map:paint(3072,320,p=>{
    const sky=p.createLinearGradient(0,0,0,270);sky.addColorStop(0,'#748bac');sky.addColorStop(.52,'#ffcfa9');sky.addColorStop(1,'#fae2cf');p.fillStyle=sky;p.fillRect(0,0,3072,320);
    p.fillStyle='#fffae3';p.beginPath();p.arc(2375,111,42,0,7);p.fill();
    for(let k=0;k<3;k++)for(let x=0;x<3072;){
      const w=30+rand()*65,y=45+55*k+rand()*128;
      p.fillStyle=['#a1a1b4','#697f9f','#374f70'][k];p.fillRect(x,y,w,320);
      p.fillRect(x+6,y-9,w*.41,10);
      for(let u=x+6;u<x+w-5;u+=10)for(let v=y+6;v<320;v+=13){
        p.fillStyle=rand()<.25?'#ffe9b9':'#b8cced36';p.fillRect(u,v,5,7);
      }
      x+=w+2;
    }
  })});
  cut.begin(0,-10.51,'windows')
  add(plane,view,0xffffff,0,1.8,-10.51,36,3.4,1);
  cut.end()
  b(ink,0,-.31,0,36.15,.42,21.15);b(brass,0,-.128,0,36.19,.04,21.19);
  b(dark,0,-.067,0,36.2,.1,21.2);
  const parquet=new T.MeshStandardMaterial({map:paint(1024,512,p=>{
    p.fillStyle='#90674b';p.fillRect(0,0,1024,512);
    for(let y=0;y<512;y+=16)for(let x=-rand()*152;x<1024;x+=152){
      p.fillStyle='hsl(32,39%,'+(66+rand()*9)+'%)';p.fillRect(x,y,151.6,15.55);
      p.fillStyle='#77493414';for(let j=0;j<10;j++)p.fillRect(x+rand()*74,y+rand()*16,rand()*78,1);
    }
  })});
  parquet.map.wrapS=parquet.map.wrapT=T.RepeatWrapping;parquet.map.repeat.set(3,3.5);
  add(plane,parquet,0xffffff,0,0,0,36,21,1,-Math.PI/2);
  cut.begin(0,-10.4,'windows')
  b(ink,0,3.48,-10.4,36,.19,.3);b(metal,0,.24,-10.37,36,.48,.29);
  b(wood,0,.49,-10.29,36,.065,.51);b(ink,0,2.88,-10.4,36,.062,.1);
  for(let x=-18;x<=18;x+=1.5)b(ink,x,1.86,-10.4,.077,3.21,.13);
  cut.end()
  // Локальные пятна света вместо десятков динамических источников.
  const pools=new T.MeshBasicMaterial({transparent:true,opacity:.11,depthWrite:false,blending:T.AdditiveBlending,map:paint(64,64,p=>{
    const f=p.createRadialGradient(32,32,1,32,32,32);
    f.addColorStop(0,'#ffdea6');f.addColorStop(1,'#ffb25d00');
    p.fillStyle=f;p.fillRect(0,0,64,64);
  })});
  const lightPool=(x,y,z,w,d)=>add(plane,pools,0xffffff,x,y,z,w,d,1,-Math.PI/2);
  const brim=new T.TorusGeometry(1,.14,5,14);
  function plant(x,z,s,y=0){
    shadow(x,z,s*.95,s*.88,y+.026);cyl(oat,x,y+.16*s,z,.17*s,.32*s);
    cyl(dark,x,y+.32*s,z,.16*s,.02);
    cyl(s>1?brass:metal,x,y+.095*s,z,.174*s,.024*s);
    cyl(oat,x,y+.31*s,z,.179*s,.033*s);
    for(let j=0;j<12;j++){
      const a=j*2.4,t=.21+j*.088,l=s*(.24+rand()*.16)
      const lift=s>1?.12*s*(1-j/13):0,radius=s>1?s*.08:0
      const dx=Math.sin(a),dz=Math.cos(a),tip=radius+l*Math.sin(t)
      if(lift)cyl(0x275941,x+dx*radius,y+.32*s+lift,z+dz*radius,.007*s,lift*2)
      // Incline around the leaf's own axis before rotating the stalk around the pot.
      o([0x286657,0x459164,0x326b47,0x72974a][j%4],
        x+dx*tip,y+.32*s+lift*2+l*Math.cos(t),z+dz*tip,
        s*(s>1?.085:.073),l*1.06,s*.023,t,a,.09*Math.sin(j),'YXZ')
    }
  }
  function shelf(x,z,w,h,col){
    b(dark,x,h/2,z,w,h,.49);
    for(let j=0;j<Math.round(h/.47);j++){
      const y=.1+j*.47;
      b(wood,x,y,z+.04,w,.065,.55);
      for(let m=x-w/2+.11;m<x+w/2-.09;m+=.124){
        const a=.23+rand()*.17;
        b([oat,col,brass,metal,ink][Math.floor(rand()*5)],m,y+a/2+.035,z+.24,.104,a,.23);
      }
    }
    b(wood,x,h,z,w+.07,.07,.63);
  }
  for(const x of [-18,-6,6,18])for(const z of [-5.8,5.8]){
    cut.begin(x,z,'side')
    const h=Math.abs(x)===18?2.45:1.75;
    add(box,glass,0xffffff,x,h/2,z,.05,h,9.24);
    for(let j=-2;j<=2;j++)b(metal,x,h/2,z+j*2.31,.068,h,.068);
    for(const y of [.08,h])b(metal,x,y,z,.082,.068,9.29);
    for(let j=0;j<13;j++)b(wood,x,1.46,z-4.57+j*.117,.17,2.92,.072);
    b(ink,x,2.93,z-3.85,.19,.09,1.61);
    cut.end()
  }
  for(const z of [-1.04,1.04])b(brass,0,.006,z,36,.012,.05);
  const cols=8,rows=Math.max(1,Math.ceil(agents.length/cols)),atlas=paint(256*cols,128*rows,()=>{});
  const ctx=atlas.image.getContext('2d'),faces=[],uv=[];
  function seat(i,x,z,k,top,yaw){
    const empty=i===null
    const who=empty?{color:'#677883',look:1}:persona(agents[i].role,agents[i].name),n=who.look,shirt=who.color;
    const skin=[0xe3ac87,0xdaa180,0xad6f51,0xf4bd99,0xe6af8a,0xc28462,0xe7b08e,0xd4a080][n];
    const hair=[0x493129,0x37282c,0x231d20,0xa7472e,0x5b3826,0x332928,0xa66f42,0x2e2222][n];
    shadow(x,z+.34,3.1,2.2);shadow(x,z+.78,1.51,1.33);
    r(top,x,.76,z,2.13,.098,1);
    b(dark,x,.723,z+.491,1.94,.014,.009);
    if((i+k)%3===0){
      b(metal,x-.71,.397,z,.37,.62,.75);
      for(const h of [.22,.52]){
        r(oat,x-.71,h,z+.39,.34,.27,.034);
        b(ink,x-.71,h+.07,z+.415,.12,.026,.02);
      }
    }
    for(const a of [-.9,.9])b(ink,x+a,.36,z,.069,.72,.83);
    b(metal,x,.59,z-.27,1.85,.15,.06);
    r(ink,x,.817,z+.09,1.54,.015,.66);
    const keys=k===1||k===3||n===4;
    r(keys?metal:oat,x,.839,z+.26,.692,.031,.226);
    for(let row=0;row<4;row++)for(let j=0;j<13;j++){
      if(row===3&&j>3&&j<9)continue;
      const space=row===3&&j===3;
      b(!row&&!j?shirt:keys?ink:0xfff8ed,x+(space?0:j-6)*.051,.861,z+.183+row*.051,space?.349:.044,.015,.042);
    }
    o(oat,x+.52,.86,z+.29,.054,.03,.085);
    b(metal,x+.52,.89,z+.263,.009,.006,.029);
    b(ink,x,.99,z-.23,.076,.35,.08);r(metal,x,.836,z-.23,.43,.04,.22);
    b(ink,x,1.34,z-.23,1.365,.734,.088);
    b(metal,x,1.004,z-.186,1.35,.052,.006);
    o(ink,x,1.686,z-.185,.011,.011,.004);
    if(empty){
      b(0x263646,x,1.35,z-.182,1.30,.65,.012)
      lamp(0x9fe5d6,x,1.35,z-.172,.24,.028,.005)
      lamp(0x9fe5d6,x,1.35,z-.171,.028,.24,.005)
      zones[k].vacancy={anchor:placed(x,2.025,z-.18),hit:placed(x,1.12,z+.37)}
    }else{
      const u=i%cols/cols,v=1-Math.floor(i/cols)/rows;
      cut.screen(faces.length)
      for(const [a,d] of [[0,0],[1,0],[1,1],[0,0],[1,1],[0,1]]){
        const p=placed(x+(a-.5)*1.3,1.35+(d-.5)*.65,z-.184)
        faces.push(p.x,p.y,p.z)
        uv.push(u+(.01+.98*a)/cols,v-(.99-.98*d)/rows);
      }
      const led=lamp(0x69787c,x+.54,.999,z-.18,.16,.029,.022);
      points[i]={x,z,yaw,section:cut.current(),anchor:placed(x,1.88,z+.71),pin:placed(x,2.04,z-.16),
        hit:placed(x,1.12,z+.37),feet:placed(x,.033,z+.72),
        screen:placed(x,1.35,z-.181),who,led};
    }
    if(empty){
      b(oat,x-.85,.825,z+.1,.298,.02,.39)
      b(brass,x-.93,.845,z+.1,.021,.02,.365,0,-.12)
    }else if(k===3){
      // Настольный микрофон с амортизирующей подвеской.
      cyl(ink,x-.861,.83,z+.025,.124,.03);
      cyl(metal,x-.861,.997,z+.025,.017,.32);
      cyl(ink,x-.861,1.211,z+.025,.073,.22);
      cyl(metal,x-.861,1.29,z+.025,.077,.102);
      o(metal,x-.861,1.337,z+.025,.076,.064,.076);
      add(brim,std,ink,x-.861,1.137,z+.025,.11,.11,.11,Math.PI/2);
    }else if(k===2||i%3===0)plant(x-.86,z-.14,.54,.81);
    else{
      cyl(brass,x-.88,.824,z-.13,.109,.032);
      cyl(metal,x-.88,1.07,z-.13,.017,.5);
      b(metal,x-.88,1.32,z-.03,.033,.036,.235);
      cyl(ink,x-.88,1.301,z+.08,.126,.112);
      cyl(brass,x-.88,1.258,z+.08,.129,.019);
      lamp(0xffedb7,x-.88,1.244,z+.08,.163,.012,.163);
      lightPool(x-.84,.831,z+.12,.93,.9);
    }
    if(!empty&&k===2){
      b(oat,x-.859,.825,z+.236,.216,.021,.362);
      for(let j=0;j<5;j++)b([0x3e4567,0x50898e,0x9ca99e,0xdea98c,0xcc6c59][j],x-.86,.839,z+.108+j*.064,.174,.008,.057);
      b(ink,x-.683,.838,z+.257,.018,.016,.255,0,.07);
    }else if(!empty&&(k===0||k===4)){
      b(k===0?dark:metal,x+.82,.828,z+.228,.293,.03,.388);
      b(oat,x+.827,.846,z+.228,.262,.011,.363);
      for(let j=0;j<5;j++)b(0xbab5af,x+.828,.852,z+.14+j*.042,.205,.003,.006);
      b(brass,x+.857,.865,z+.23,.019,.016,.294,0,-.28);
    }else if(!empty&&k===5){
      r(ink,x+.863,.9,z-.08,.21,.176,.19);
      for(let j=0;j<4;j++)b([brass,metal,shirt,oat][j],x+.809+j*.036,1.016,z-.084,.019,.26+j*.018,.021,0,0,.2-j*.11);
    }
    if(!empty){
      const mugZ=z+(k===0||k===4?-.16:.18);
      cyl(shirt,x+.89,.9,mugZ,.082,.17);cyl(dark,x+.89,.986,mugZ,.071,.008);
      add(brim,std,shirt,x+.974,.914,mugZ,.044,.055,.05);
    }
    const q=z+(empty?.57:.8);
    cyl(metal,x,.27,q,.046,.45);
    for(let j=0;j<5;j++){
      const a=1.257*j;
      b(ink,x+Math.sin(a)*.16,.11,q+Math.cos(a)*.16,.046,.06,.36,0,a);
      o(ink,x+Math.sin(a)*.32,.069,q+Math.cos(a)*.32,.045,.055,.055);
    }
    r(ink,x,.47,q,.65,.13,.61);r(metal,x,.83,q+.3,.63,.66,.114,-.12);
    r(ink,x,.78,q+.375,.119,.57,.047,-.12);
    if(empty)return
    const rib=new T.Color(shirt).multiplyScalar(.62);
    const tee=n%3===1,mouse=i%2===1;
    for(const s of [-1,1]){
      r(ink,x+.14*s,.6,q-.23,.23,.17,.61);r(ink,x+.14*s,.36,q-.47,.17,.48,.18);
      o(oat,x+.14*s,.128,q-.55,.1,.079,.186);
      // Локти опираются на подлокотники, кисти лежат на клавишах и мыши.
      b(metal,x+s*.331,.656,q-.058,.032,.289,.056);
      r(ink,x+s*.331,.802,q-.081,.087,.045,.268);
      const useMouse=mouse&&s===1,dx=useMouse?.505:.174*s,off=dx-.307*s;
      o(shirt,x+.272*s,1.052,q-.074,.1,.187,.109,-.344,0,s*.175);
      o(tee?skin:shirt,x+.305*s,.924,q-.146,.081,.109,.088,-.44);
      o(tee?skin:shirt,x+.307*s+off*.45,.915,q-.291,.077,.069,.214,.022,-Math.atan2(off,.34));
      if(!tee)o(rib,x+.307*s+off*.845,.909,q-.42,.074,.069,.043,0,-Math.atan2(off,.34));
      o(skin,x+dx,.908,q-.495,.072,.041,.092);
      o(skin,x+dx-s*.054,.898,q-.488,.028,.022,.051,0,.54*s);
      for(let f=0;f<4;f++){
        const finger=(f-1.5)*.026;
        o(skin,x+dx+finger,.899,q-.568+.008*Math.abs(f-1),.012,.013,.043,-.19,0,0)
      }
    }
    o(shirt,x,.916,q,.266,.357,.182,.145);
    o(shirt,x,1.132,q-.051,.326,.134,.167,.11);
    cyl(skin,x,1.25,q-.066,.093,.19);
    cyl(tee?oat:rib,x,1.247,q-.063,.133,.045);
    if(n===2||n===7)o(rib,x,1.161,q+.107,.199,.119,.099);
    o(skin,x,1.465,q-.08,.208,.246,.21);
    o(hair,x,1.552,q-.04,.227,.211,.222);
    const lip=new T.Color(skin).lerp(new T.Color(0x61262a),.55);
    o(skin,x,1.416,q-.283,.024,.029,.026);
    o(lip,x,1.376,q-.277,.041,.008,.008);
    for(const s of [-1,1]){
      o(lip,x+.037*s,1.38,q-.272,.016,.006,.007,0,0,.37*s);
      o(hair,x+s*.074,1.498,q-.272,.038,.007,.008,0,-s*.2,-s*.13);
      o(skin,x+s*.204,1.445,q-.095,.035,.057,.044);
      o(ink,x+s*.073,1.46,q-.28,.016,.02,.012);
      o(oat,x+s*.073-.004,1.465,q-.291,.005,.005,.004);
    }
    if([0,3,4,6].includes(n))o(hair,x,1.37,q+.094,.201,.242,.112);
    if(n===0||n===4)o(hair,x,1.717,q+.058,.13,.136,.128);
    if(n===3||n===6)o(hair,x+.052,1.18,q+.16,.116,.216,.088,-.21);
    if(n===7||n===2||n===3||n===0){
      o(hair,x+.051,1.614,q-.188,.153,.064,.089,0,.25,-.31);
      o(hair,x-.105,1.591,q-.184,.089,.057,.082,0,-.32,.48);
    }
    if(n===1||n===5){
      for(let j=0;j<4;j++)o(hair,x-.117+.077*j,1.684,q-.048,.092,.086,.157,0,.23,-.27);
    }
    if(n===2||n===5||k===4){
      for(const s of [-1,1]){
        b(ink,x+s*.189,1.49,q-.185,.017,.024,.193,0,-s*.174);
        add(brim,std,ink,x+s*.083,1.46,q-.28,.069,.055,.05);
      }
      b(ink,x,1.48,q-.291,.05,.011,.013);
    }
    if(k===3||k===1||k===5&&i%2){
      for(const s of [-1,1])o(brass,x+s*.265,1.466,q-.06,.013,.046,.047);
      for(const s of [-1,1])o(ink,x+s*.217,1.466,q-.06,.055,.093,.089);
      o(ink,x,1.6,q-.053,.233,.185,.054);
    }
  }
  groups.forEach(({indices,color},k)=>{
    const x=(k%3-1)*12,z=k<3?-5.8:5.8,back=z-4.54;
    const col=[0x39675d,0x455b79,0xb4644b,0x714450,0x386577,0x89724e][k];
    const top=[0xb38261,0xe3d9cd,0xe5bd8a,0x95644c,0xc3ac95,0xe5bd8a][k];
    zones.push({x,z,width:12,depth:9.4,anchor:V(x,k<3?3.5:2.4,back+.38)});
    const plan=deskPlan(k,indices.length)
    function install(i,slot){
      const px=x+slot.x,pz=z+slot.z
      cut.begin(px,pz)
      pose=new T.Matrix4().makeTranslation(px,0,pz)
        .multiply(new T.Matrix4().makeRotationY(slot.yaw))
        .multiply(new T.Matrix4().makeTranslation(-px,0,-pz))
      seat(i,px,pz,k,top,slot.yaw)
      pose=null
      cut.end()
    }
    plan.desks.forEach((slot,j)=>install(indices[j],slot))
    if(plan.vacancy)install(null,plan.vacancy)
    decorate({x,z,k,back,col,top,color,dense:plan.dense},
      {b,r,o,cyl,shadow,plant,lamp,lightPool,add,brim,std,glass,box,tube,cut})
    cut.begin(x+5.06,back+.85)
    plant(x+5.06,back+.85,2.29)
    cut.end()
    cut.begin(x-5.15,z+3.86)
    plant(x-5.15,z+3.86,1.45)
    cut.end()
    cut.begin(x,back,'back')
    const h=k<3?3.5:2.08;
    b(col,x,h/2,back,4.87,h,.25);
    for(const a of [-1,1]){
      for(let j=0;j<5;j++)b(wood,x+a*(1.9+j*.115),h/2,back+.162,.072,h,.132);
      b(ink,x+a*1.47,h-.1,back+.19,.043,.19,.39);
      b(ink,x+a*1.47,h-.26,back+.34,.04,.29,.04);
    }
    b(ink,x,h-.39,back+.34,3.54,.095,.15);lamp(0xffe6aa,x,h-.444,back+.34,3.46,.029,.12);
    lightPool(x,.026,back+1.6,6,3.8);
    if(k===0||k===4){
      shelf(x,back+.34,4.5,.55,col);
      const y=k===0?1.9:1;
      cyl(brass,x,.66,back+.45,.19,.13);o(0x508994,x,y,back+.45,y*.3,y*.3,y*.3);
      b(brass,x,(.6+y)/2,back+.45,.036,y-.6,.037);
      for(let j=0;j<4;j++)add(tube,std,brass,x,y,back+.45,y*.305,.024,y*.305,j*.64,0,j*.57);
      if(!k)for(const a of [-1,1])plant(x+a*1.42,back+.5,1.1,.59);
    }else if(k===1){
      for(const a of [-1,0,1]){
        b(ink,x+a*1.1,1.36,back+.4,.98,2.72,.51);
        for(let j=0;j<13;j++)b(metal,x+a*1.1,.16+j*.193,back+.675,.86,.148,.055);
      }
    }else if(k===2){
      b(oat,x,1.63,back+.164,3.39,2.37,.07);
      for(let j=0;j<15;j++)r([color,brass,ink,col,0xd4a08b][j%5],x+(j%5-2)*.61,1.64+(Math.floor(j/5)-1)*.71,back+.224,.52,.57,.047);
    }else if(k===3){
      for(const a of [-1,1]){
        b(ink,x+a*1.19,.79,back+.37,.78,1.57,.51);
        for(const y of [.47,1.14]){
          o(metal,x+a*1.19,y,back+.61,.266,.266,.068);
          o(ink,x+a*1.19,y,back+.666,.104,.104,.046);
          add(brim,std,dark,x+a*1.19,y,back+.626,.256,.256,.11);
        }
      }
      for(let j=0;j<12;j++)b(dark,x-.61+j*.112,.81,back+.2,.074,1.6,.18);
    }else{
      shelf(x,back+.42,3.54,1.51,col);
    }
    if(k!==1)shelf(x-3.83,back+.3,2.32,1.04,col);
    else plant(x-4.58,back+.68,2.6);
    cut.end()
  });
  const panels=new T.BufferGeometry();
  panels.setAttribute('position',new T.Float32BufferAttribute(faces,3));panels.setAttribute('uv',new T.Float32BufferAttribute(uv,2));
  root.add(new T.Mesh(panels,new T.MeshBasicMaterial({map:atlas})));
  let leds;
  for(const batch of batches.values()){
    const {g,m,items}=batch
    const mesh=new T.InstancedMesh(g,m,items.length);
    items.forEach(([matrix,color],i)=>{mesh.setMatrixAt(i,matrix);mesh.setColorAt(i,color)});
    cut.bind(batch,mesh)
    if(m===lit)leds=mesh;
    mesh.castShadow=m===std;mesh.receiveShadow=m===std||m===parquet;
    root.add(mesh);
  }
  batches.clear();
  const halo=new T.InstancedMesh(plane,new T.MeshBasicMaterial({
    transparent:true,depthWrite:false,map:paint(128,128,p=>{
      const g=p.createRadialGradient(64,64,0,64,64,64);
      for(const [a,c] of [[0,'#ffffff08'],[.62,'#ffffff39'],[.72,'#ffffff76'],[.735,'#ffffff'],[.814,'#ffffff'],[.84,'#ffffff51'],[1,'#ffffff00']])g.addColorStop(a,c);
      p.fillStyle=g;p.fillRect(0,0,128,128);
    })
  }),agents.length);
  root.add(halo);halo.frustumCulled=false;halo.count=0;halo.renderOrder=3;
  const detail=paint(768,384,()=>{})
  const detailPanel=new T.Mesh(new T.PlaneGeometry(1.3,.65),new T.MeshBasicMaterial({map:detail}))
  const closeup=detail.image.getContext('2d')
  closeup.scale(3,3)
  detailPanel.visible=false
  root.add(detailPanel)
  function see(index,yaw){
    const target=points[index]
    cut.update(target,yaw,panels.attributes.position,faces)
    halo.visible=!target
    detailPanel.visible=!!target
    if(!target)return
    detailPanel.position.copy(target.screen)
    detailPanel.rotation.y=target.yaw
    if(detailPanel.frame===target.last)return
    detailPanel.frame=target.last
    closeup.save()
    paintDesk(closeup,...target.content)
    closeup.restore()
    detail.needsUpdate=true
  }
  let night=false;
  function update(list,opts={}){
    let dirty=false,marks=false,displays=false;
    points.forEach((pt,i)=>{
      const a=list[i],mark=a?.active&&!opts.paused?2:a?.suggested?1:0;
      if(pt.mark!==mark){pt.mark=mark;marks=true}
    });
    if(marks){
      dirty=true;halo.count=0;
      points.forEach(pt=>{
        if(!pt.mark)return;
        tmp.position.copy(pt.feet);tmp.rotation.set(-Math.PI/2,0,pt.yaw);tmp.scale.set(1.93,1.73,1);tmp.updateMatrix();
        halo.setMatrixAt(halo.count,tmp.matrix);
        halo.setColorAt(halo.count++,new T.Color(pt.mark===2?0x52ffbc:0xc2a2ff));
      });
      halo.instanceMatrix.needsUpdate=true;
      if(halo.instanceColor)halo.instanceColor.needsUpdate=true;
    }
    if(night!==!!opts.night){night=!!opts.night;pools.opacity=night?.48:.11;view.color.set(night?0x6883be:0xffffff);dirty=true}
    points.forEach((pt,i)=>{
      const a=list[i]||{},status=a.active&&opts.paused?'На паузе':a.status;
      const key=JSON.stringify([a.role,a.active,status,a.text?.slice(-120),a.question?.text,!!opts.paused,night]);
      if(pt.last===key)return;
      displays=dirty=true;pt.last=key;
      const active=a.active&&!opts.paused,tint=active?'#64f8b6':status==='Завершено'?'#86ceff':'#a7acbb';
      leds.setColorAt(pt.led,new T.Color(tint));leds.instanceColor.needsUpdate=true;
      ctx.save();ctx.translate(i%cols*256,Math.floor(i/cols)*128);
      pt.content=[a,pt.who,status,active,tint,night]
      paintDesk(ctx,...pt.content);
      ctx.restore();
    });
    if(displays)atlas.needsUpdate=true;
    return dirty;
  }
  function dispose(){
    root.removeFromParent();
    const resources=new Set();
    for(const m of root.children){
      if(m.isInstancedMesh)m.dispose();
      resources.add(m.geometry);resources.add(m.material);
      if(m.material.map)resources.add(m.material.map);
    }
    for(const item of resources)item.dispose();
    root.clear();
  }
  return {width,depth,points,zones,update,see,dispose};
}
