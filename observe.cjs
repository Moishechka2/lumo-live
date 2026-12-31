'use strict';
// Observe only our disposable Playwright page. No global pointer, keyboard, or screen access.
const fs=require('node:fs')
const path=require('node:path')
async function attach(page) {
 await page.addInitScript(()=>{
   let last=null
   Object.defineProperty(globalThis,'__lumoReadClick',{value:()=>{
     const hit=last
     last=null
     return hit && hit.w===innerWidth && hit.h===innerHeight ? hit:null
   }})
   addEventListener('pointerdown',e=>{
     if(e.isTrusted&&e.isPrimary&&e.button===0)
       last={x:e.clientX,y:e.clientY,w:innerWidth,h:innerHeight,t:Date.now()}
   },{capture:true,passive:true})
 })
}
async function remember(page,image) {
 const base=image.replace(/(?:-mobile)?\.jpg$/,'')
 // link the complete frame before the next atomic replacement of the viewport
 const target=base+'-view-'+process.hrtime.bigint().toString()+'.jpg'
 try {
   if(!/^[a-f0-9]{32}$/.test(path.basename(base)))return {}
   try{fs.linkSync(image,target)}catch{fs.copyFileSync(image,target,fs.constants.COPYFILE_EXCL)}
 }catch{return {}}
 // The isolated app uses a single viewport-sized iframe. Ignore nested frames.
 const size=page.viewportSize()
 const events=await Promise.all(page.frames().slice(0,2).map(f=>
   f.evaluate(()=>globalThis.__lumoReadClick?.()).catch(()=>null)))
 const event=events.filter(e=>e&&e.w===size.width&&e.h===size.height&&
   Number.isFinite(e.x)&&Number.isFinite(e.y)&&e.x>=0&&e.y>=0&&e.x<size.width&&e.y<size.height)
  .sort((a,b)=>b.t-a.t)[0]
 return {image:path.basename(target),click:event?[event.x/size.width,event.y/size.height]:null}
}
module.exports={attach,remember}
