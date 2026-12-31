// All furnishings share the floor's instanced geometry and materials. The few
// glazed pieces are translucent, so the view from a desk stays unobstructed.
import {Color} from 'three'
const ink=0x1d2c3c,black=0x17232d,steel=0x65727a,birch=0xdbb88e
const paper=0xf5ebd7,leather=0x854f3b,brass=0xc39853,mint=0x74b7a5

export function decorate(room,tools){
  const {x,z,k,back,col,top,color,dense}=room
  const {b,r,o,cyl,shadow,plant,lamp,lightPool,add,brim,std,glass,box,tube,cut}=tools
  const pale=new Color(col).lerp(new Color(paper),.22)
  const edge=new Color(col).lerp(new Color(ink),.38)
  function rug(cx,cz,w,d,tone){
    b(tone,cx,.009,cz,w,.018,d)
    for(const side of [-1,1]){
      for(const inset of [.084,.153]){
        b(pale,cx+side*(w*.5-inset),.019,cz,.022,.002,d-inset*2)
        b(pale,cx,.019,cz+side*(d*.5-inset),w-inset*2,.002,.023)
      }
    }
  }
  function notebook(px,y,pz){
    r(leather,px,y+.022,pz,.34,.044,.46,0,.12)
    b(paper,px,y+.049,pz,.32,.012,.43,0,.12)
    b(ink,px+.06,y+.066,pz,.021,.022,.29,0,-.17)
  }
  function uplight(px,pz,h){
    cyl(black,px,.071,pz,.24,.085)
    cyl(brass,px,h/2,pz,.021,h)
    cyl(paper,px,h,pz,.275,.356)
    cyl(brass,px,h+.18,pz,.282,.024)
    lamp(0xffedb5,px,h-.19,pz,.36,.025,.36)
    shadow(px,pz,.81,.76)
    lightPool(px,.028,pz,2.1,2.1)
  }
  function plantBox(px,pz,w){
    shadow(px,pz,w+.51,1.22)
    r(edge,px,.308,pz,w,.56,.58)
    b(brass,px,.18,pz+.29,w-.09,.019,.016)
    b(ink,px,.578,pz,w-.119,.043,.48)
    for(let i=0;i<5;i++){
      const t=px+(i-2)*w*.17
      plant(t,pz,.56+i%3*.09,.5)
    }
  }
  if(dense){
    rug(x,z+.49,10.36,7.88,edge)
    return
  }
  if(k===0){
    // Oak conference table with radial chairs and a recessed cable well.
    const center=z+.31
    cyl(edge,x,.01,center,2.51,.017)
    cyl(pale,x,.021,center,2.30,.004)
    cyl(edge,x,.026,center,2.255,.003)
    cut.begin(x,center)
    shadow(x,center,3.8,3.85)
    cyl(ink,x,.355,center,.49,.695)
    cyl(brass,x,.106,center,.57,.057)
    cyl(leather,x,.715,center,1.12,.1)
    cyl(top,x,.774,center,1.145,.075)
    cyl(ink,x,.817,center,.165,.014)
    plant(x+.048,center-.034,.65,.812)
    for(let i=0;i<4;i++){
      const a=i*Math.PI*.5+Math.PI*.25,dx=Math.sin(a),dz=Math.cos(a)
      const cx=x+dx*1.52,cz=center+dz*1.52
      shadow(cx,cz,1.21,1.07)
      cyl(black,cx,.225,cz,.057,.42)
      cyl(brass,cx,.06,cz,.28,.044)
      r(0x405e56,cx,.477,cz,.676,.166,.67,0,a)
      r(0x41695d,cx+dx*.297,.785,cz+dz*.297,.7,.616,.144,0,a)
      b(brass,cx+dx*.365,.795,cz+dz*.365,.58,.035,.015,0,a)
    }
    notebook(x-.5,.814,center+.49)
    b(paper,x+.512,.821,center-.47,.43,.014,.238,0,.63)
    cut.end()
    cut.begin(x-5.31,z+.1)
    uplight(x-5.31,z+.1,1.96)
    cut.end()
    cut.begin(x+4.74,z+3.46)
    plantBox(x+4.74,z+3.46,1.32)
    cut.end()
  }else if(k===1){
    // Two workbenches, linked by a clear path to the server racks.
    for(const side of [-1,1]){
      const cx=x+side*2.78
      rug(cx,z-.62,5.02,5.8,0x535f70)
      for(const dz of [-2.22,.39]){
        cut.begin(cx,z+dz)
        b(steel,cx,.657,z+dz-.382,4.14,.093,.106)
        b(ink,cx,.488,z+dz-.367,.094,.36,.065)
        r(edge,cx,.889,z+dz-.18,.18,.176,.47)
        for(let l=-1;l<=1;l++)lamp(l===0?0x98eee1:0x729bad,cx+l*.04,.914,z+dz+.06,.02,.012,.01)
        cut.end()
      }
      cut.begin(cx,z+3.33)
      plantBox(cx,z+3.33,2.47)
      cut.end()
    }
    cut.begin(x,back,'back')
    for(let col=-1;col<=1;col++)for(let row=0;row<12;row++){
      const px=x+col*1.1,py=.18+row*.193
      b(ink,px-.084,py,back+.705,.537,.069,.012)
      for(let bit=0;bit<4;bit++)lamp((row+bit)%4?0x78ddb8:0xffae61,px+.235+bit*.042,py,back+.71,.022,.019,.018)
    }
    cut.end()
  }else if(k===2){
    // Drafting island, rolls of paper, colour chips and a standing display.
    rug(x+.74,z+.48,8.2,7.9,0xac765e)
    const px=x-4.59
    cut.begin(px,z,'side')
    shadow(px,z+1,2.12,3.7)
    for(const dx of [-.54,.54])for(const dz of [-.96,.96])b(ink,px+dx,.456,z+.8+dz,.061,.9,.061)
    b(oak(),px,.91,z+.8,1.42,.112,2.58)
    b(paper,px,.98,z+1.17,1.015,.026,1.112,0,-.087)
    for(let i=0;i<6;i++)b([0x996c49,0x2a6670,mint,0xe8c988,0xd97553,0x59446e][i],
      px-.35+(i%3)*.33,.998,z+.93+Math.floor(i/3)*.437,.292,.012,.377,0,-.087)
    for(let i=0;i<4;i++){
      const pz=z-.262+i*.15
      add(tube,std,i%2?paper:birch,px,1.038,pz,.072,1.24,.072,0,0,Math.PI/2)
    }
    for(const s of [-1,1])b(leather,px+.55*s,1.06,z-1.94,.067,2.09,.069,.15,0,s*.175)
    b(birch,px,1.42,z-1.87,1.57,1.78,.09,-.09)
    b(paper,px,1.43,z-1.81,1.44,1.66,.047,-.09)
    o(0xe8875f,px+.113,1.62,z-1.759,.443,.443,.026,-.09)
    b(0x26576a,px-.195,1.299,z-1.716,.36,1.02,.03,-.09,0,-.342)
    b(brass,px,2.298,z-1.87,.36,.105,.15)
    uplight(px-.44,z+2.55,1.85)
    cut.end()
  }else if(k===3){
    // Acoustic wall, a vocal booth, microphone and an angled studio softbox.
    rug(x+.68,z+.49,8.29,7.76,0x704955)
    const px=x-4.6
    cut.begin(px,z,'side')
    b(edge,px,1.28,z-2.27,2.18,2.56,.178)
    for(let j=0;j<13;j++)b(j%3?ink:leather,px-1+j*.168,1.24,z-2.147,.119,2.37,.136)
    b(ink,px,.087,z-1.32,2.18,.16,2.071)
    for(const s of [-1,1]){
      b(black,px+1.05*s,1.26,z-.31,.065,2.51,.066)
      add(box,glass,0xeac5de,px+1.049*s,1.26,z-1.31,.04,2.48,1.95)
    }
    b(ink,px,2.54,z-.31,2.16,.086,.091)
    lamp(0xffe6cd,px,2.466,z-.31,1.68,.041,.054)
    cyl(black,px,.211,z-1.16,.316,.078)
    cyl(steel,px,.873,z-1.16,.028,1.31)
    cyl(ink,px,1.538,z-1.16,.126,.42)
    cyl(brass,px,1.614,z-1.16,.133,.206)
    o(black,px,1.59,z-.87,.173,.173,.036)
    shadow(px,z+1.58,1.49,1.26)
    for(let j=0;j<3;j++){
      const a=j*2.094
      b(steel,px+.276*Math.sin(a),.592,z+1.58+.276*Math.cos(a),.042,1.26,.042,-.438,a)
    }
    cyl(ink,px,1.382,z+1.58,.04,.57)
    r(black,px,1.999,z+1.58,1.272,.932,.32,-.02,.62)
    lamp(0xffeedb,px+.101,2,z+1.713,1.14,.82,.02,-.02,.62)
    lightPool(px+.51,.026,z+2.53,2.33,1.84)
    cut.end()
  }else if(k===4){
    // Frosted presentation board with an abstract geometric map.
    rug(x,z+.47,9.78,7.88,0x53777f)
    const px=x+5.23
    cut.begin(px,z,'side')
    for(const s of [-1,1]){
      b(steel,px,1.127,z+1.74*s,.072,2.239,.077)
      r(ink,px,.078,z+1.74*s,.692,.091,.156)
    }
    b(0xdcded4,px,1.52,z,.093,1.61,3.52)
    b(brass,px-.026,.715,z,.15,.046,3.67)
    for(let i=0;i<10;i++){
      const dz=z-1.39+i*.304,dy=1.48+Math.sin(i*.84)*.291
      o(i===4?leather:0x39778c,px-.059,dy,dz,.026,.067,.067)
      if(i){
        const h=dy-1.48-Math.sin((i-1)*.84)*.291
        b(steel,px-.062,dy-h*.5,dz-.152,.025,.019,Math.hypot(.304,h),-Math.atan2(h,.304))
      }
    }
    cut.end()
    cut.begin(x-4.89,z+1.38)
    uplight(x-4.89,z+1.38,1.97)
    cut.end()
  }else{
    rug(x-.99,z+.47,8.17,7.93,0x9c835c)
    // A window-side reading nook, the sole sofa on this floor.
    const px=x+4.89
    cut.begin(px,z,'side')
    shadow(px-.43,z+.25,2.11,4.65)
    r(edge,px,.37,z+.43,1.087,.331,3.568)
    for(let j=-1;j<=1;j++){
      r(col,px-.17,.536,z+.43+j*1.16,1.02,.243,1.14)
      r(col,px+.36,.938,z+.43+j*1.16,.31,.89,1.14)
    }
    for(const s of [-1,1]){
      r(edge,px,.65,z+.43+1.812*s,1.15,.85,.146)
      r(s>0?mint:birch,px+.044,.921,z+.43+1.29*s,.345,.599,.587,0,.231*s,-.31)
    }
    cyl(ink,px-1.36,.255,z+.47,.227,.427)
    cyl(top,px-1.36,.49,z+.47,.49,.08)
    notebook(px-1.33,.532,z+.44)
    uplight(px-.31,z-2.1,2.05)
    plantBox(px-.47,z+3.73,1.98)
    cut.end()
  }
  function oak(){return new Color(birch).lerp(new Color(leather),.13)}
}
