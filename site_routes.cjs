// Compile a public page index in the same capability-free QuickJS engine as the
// viewer. No saved user state, DOM, URL, credentials or form values are supplied.
const fs=require('node:fs')
const assert=require('node:assert/strict')
const {source}=JSON.parse(fs.readFileSync(0,'utf8'))
assert.equal(typeof source,'string')
assert.ok(source.length<=164000)
let reply, serial=0
global.self={postMessage:msg=>{reply=msg}}
require('./engine/vm.txt') // Fixed, bundled worker. Author code only enters its message data.
async function view(state,action='init',value=''){
  reply=null
  await self.onmessage({data:{id:++serial,source,args:[state,action,value,{}]}})
  return reply?.id===serial&&!reply.error?reply:null
}
const identifier=/^[a-z][a-z0-9_]{0,30}$/
const number=/^(?:0|[1-9][0-9]{0,5})$/
function* controls(html){
  // Only short, quoted identifiers. Ignore form submissions, free text,
  // disabled buttons and arbitrary markup supplied by the program.
  for(const [tag] of html.matchAll(/<button\b[^<>]{1,512}>/gi)){
    if(/\sdisabled[\s=>]/i.test(tag))continue
    const action=/\sdata-action\s*=\s*["']([a-z][a-z0-9_]{0,30})["']/.exec(tag)?.[1]
    const value=/\sdata-value\s*=\s*["']([^"']*)["']/.exec(tag)?.[1]??''
    if(action&&(!value||number.test(value)))yield [action,value]
  }
}
function heading(html){
  return /<h1\b[^>]*>([\s\S]*?)<\/h1>/i.exec(html)?.[1]?.replace(/<[^>]*>/g,' ').replace(/\s+/g,' ').trim()
}
async function compile(){
  const first=await view({})
  if(!first||typeof first.state.page!=='string'||!identifier.test(first.state.page))return []
  const entries=[{page:first.state.page,slug:first.state.page}]
  const queue=[first],tried=new Set()
  for(const origin of queue){
    for(const [action,value] of controls(origin.html)){
      if(entries.length>=16||tried.size>=56)break
      const signature=action+':'+value
      if(tried.has(signature))continue
      tried.add(signature)
      const dest=await view(origin.state,action,value)
      if(!dest||dest.state.page!==action||dest.state.page===origin.state.page)continue
      const item={page:action,slug:action}
      if(value!==''){
        if(dest.state.id!==Number(value))continue
        item.id=Number(value)
        item.slug+='-'+value
      }
      if(item.slug==='index'||entries.some(p=>p.slug===item.slug||
         (p.page===action&&('id' in p)!==('id' in item))))continue
      const fresh=await view({page:action,...('id' in item?{id:item.id}:{})})
      if(!fresh||fresh.state.page!==action||('id' in item&&fresh.state.id!==item.id))continue
      if(!heading(fresh.html)||heading(fresh.html)!==heading(dest.html))continue
      entries.push(item)
      queue.push(fresh)
    }
  }
  return entries.length>1?entries:[]
}
compile().then(pages=>console.log(JSON.stringify(pages))).catch(()=>{process.exitCode=1})
