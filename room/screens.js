// A single atlas for the office. Empty desks show wallpaper, never simulated tasks.
export function paintDesk(ctx,agent,who,state,active,tint,night){
 const color=who.color
 const g=ctx.createLinearGradient(0,0,255,124)
 g.addColorStop(0,night?'#0c182b':'#1b2b48')
 g.addColorStop(1,color)
 ctx.fillStyle=g;ctx.fillRect(0,0,256,128)
 ctx.save()
 ctx.beginPath();ctx.rect(0,0,256,128);ctx.clip()
 for(let n=0;n<5;n++){
   ctx.beginPath();ctx.moveTo(-2,120-n*9)
   ctx.bezierCurveTo(102,90+n*14,139,-20+n*23,265,14+n*14)
   ctx.lineTo(265,131);ctx.lineTo(-2,131)
   ctx.fillStyle=['#ffffff18','#0e354549','#0c244e58','#09263694','#0c172eae'][n];ctx.fill()
 }
 ctx.fillStyle='#06142552';ctx.fillRect(0,0,256,128)
 ctx.fillStyle='#e7effc';ctx.font='600 14px -apple-system,system-ui'
 ctx.fillText(who.name,13,22,121)
 ctx.font='600 13px -apple-system,system-ui'
 ctx.fillStyle=active?'#a4ffdf':state==='Вопрос'?'#ffdf95':'#edf5ff'
 ctx.textAlign='right';ctx.fillText(active?'В работе':state,243,22,114);ctx.textAlign='left'
 if(active||state==='Вопрос'||state==='Завершено'||state==='На паузе'){
   ctx.beginPath();ctx.roundRect(10,32,236,86,8)
   ctx.fillStyle=active?'#effaf8':'#0e2031e5';ctx.fill()
   ctx.fillStyle=active?'#125b5f':tint
   ctx.font='bold 14px -apple-system,system-ui';ctx.fillText(active?state:agent.role,20,53,215)
   ctx.fillStyle=active?'#142d37':'#eaf3f3';ctx.font='13px -apple-system,system-ui'
   const text=String((agent.question?.text||agent.text||agent.brief||'')).replace(/\s+/g,' ').slice(-95)
   const lines=[]
   let part=''
   for(const word of text.split(' ')){
     if(part&&ctx.measureText(part+' '+word).width>215){lines.push(part);part=''}
     part+=(part?' ':'')+word
   }
   if(part)lines.push(part)
   const visible=lines.slice(-3)
   visible.forEach((v,i)=>ctx.fillText(v,20,72+i*17,214))
   if(active&&visible.length){
     const x=22+Math.min(ctx.measureText(visible.at(-1)).width,213)
     ctx.fillStyle='#257c78';ctx.fillRect(x,62+(visible.length-1)*17,1.9,12)
   }
 }else{
   ctx.fillStyle='#f9fbff';ctx.font='650 20px -apple-system,system-ui'
   ctx.fillText(agent.role,13,69,228)
   ctx.fillStyle='#d2e4f2';ctx.font='14px -apple-system,system-ui'
   ctx.fillText(agent.skill||'',13,92,218)
   ctx.fillStyle=color;ctx.fillRect(14,109,27,3)
 }
 ctx.restore()
}
