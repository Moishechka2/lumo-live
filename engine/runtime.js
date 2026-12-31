// This fixed host is the only script allowed in the output document.
import DOMPurify from 'dompurify'
import workerText from './vm.txt'

const tags = 'main header aside article section footer div nav p span strong small b i em s u h1 h2 h3 h4 h5 h6 time ol ul li mark code pre kbd dl dt dd blockquote button input textarea label option select optgroup fieldset legend output form details summary progress meter hr br figure figcaption table thead tbody tr th td tfoot caption sup sub svg g rect path circle ellipse line polyline polygon title desc text tspan'.split(' ')
const attrs = 'role id class style type title data-action data-value data-live data-field data-autofocus name for value placeholder maxlength minlength rows required checked selected min max step disabled readonly tabindex hidden open inputmode colspan rowspan scope viewBox viewbox width height fill fill-rule stroke stroke-width stroke-linecap stroke-linejoin stroke-dasharray stroke-dashoffset cx cy rx ry r d x y x1 y1 x2 y2 points transform opacity text-anchor font-size font-weight'.split(' ')
const types = new Set(['text','radio','checkbox','email','tel','search','range','number','date','time','color','month'])
// Preserve common form names such as "title" and "type" without shadowing DOM properties.
const namePrefix='lumo_field_'
DOMPurify.addHook('uponSanitizeAttribute', (node, attr)=>{
  if(attr.attrName!=='name')return
  if(!['INPUT','TEXTAREA','SELECT'].includes(node.nodeName)||!/^[\w.:-]{1,90}$/.test(attr.attrValue)){
    attr.keepAttr=false
  }else attr.attrValue=namePrefix+attr.attrValue
})
const root = document.getElementById('product')
const alert = document.getElementById('notice')
const {css,code,key,pages=[],entry=''} = JSON.parse(document.getElementById('design').textContent)
const panel = root.attachShadow({mode:'open'})
const style = document.createElement('style')
const view = document.createElement('div')
view.className='app'
style.textContent=':host{display:block;color:#172131;font:16px/1.5 system-ui}*,*:before,*:after{box-sizing:border-box}button,input,textarea,select{font:inherit}button{cursor:pointer}svg{max-width:100%} [hidden]{display:none!important}\n'+css
panel.append(style,view)
let state = {}
try { const stored = JSON.parse(localStorage.getItem('lumo.project.'+key)); if(stored && typeof stored==='object' && !Array.isArray(stored))state=stored } catch {}
// Public addresses are compiled on empty data. Neither arbitrary actions nor
// serialized state ever cross the URL boundary. A sandboxed preview never
// touches the office's own back/forward history.
const navigable=pages.length>1&&window.top===window
const named=slug=>pages.find(p=>p.slug===slug)
const currentPage=()=>pages.find(p=>p.page===state.page&&(!('id'in p)||p.id===state.id))
const requested=()=>named(location.hash.startsWith('#/')?location.hash.slice(2):location.hash?'':entry)
let route='', historyMove=false
function locate(page){
  state.page=page.page
  if('id'in page)state.id=page.id
}
if(navigable&&requested())locate(requested())
function recordLocation(persisted){
  if(!navigable)return
  const page=currentPage()
  const next=page?.slug||'_'
  if(next===route)return
  const prior=route
  route=next
  // The exported directory can also be opened locally without a web server.
  // File URLs have independent storage areas, so use fragments in that case.
  if(entry&&page&&page.slug!==entry&&persisted&&/^https?:$/.test(location.protocol)&&!historyMove&&prior){
    location.assign((page===pages[0]?'index':page.slug)+'.html')
    return
  }
  const address=entry===next?'#':'#/'+next
  if(location.hash!==address&&!(address==='#'&&!location.hash)){
    try {history[!prior||historyMove||!page?'replaceState':'pushState'](null,'',address)}
    catch {if(page)location.hash=address}
  }
  if(prior&&!historyMove)window.scrollTo(0,0)
  historyMove=false
}
const url = URL.createObjectURL(new Blob([workerText],{type:'text/javascript'}))
let worker, timer, serial=0, focus, pending=false, first=true
function fail(message) {
  clearTimeout(timer)
  worker?.terminate()
  worker=null;pending=false
  alert.textContent='Не удалось показать этот шаг. '+message
  alert.hidden=false
  document.body.dataset.status='error'
}
function fields(){
  const result = Object.create(null)
  for(const item of view.querySelectorAll('input[name], textarea[name], select[name]')){
    if(item.disabled || (item.type==='radio'&&!item.checked)) continue
    if(item.name.startsWith(namePrefix))
      result[item.name.slice(namePrefix.length)] = item.type==='checkbox' ? item.checked : item.value.slice(0,16000)
  }
  return result
}
function send(action,value='',input=null) {
  if(!worker || pending && !input) return
  const values = fields()
  if(JSON.stringify(values).length>60000)return fail('Слишком много текста в полях.')
  pending=true
  focus=input?.name ? [input.name,input.selectionStart,input.selectionEnd] : null
  document.body.dataset.status='working'
  clearTimeout(timer)
  timer=setTimeout(()=>fail('Время обработки истекло.'),first?4200:1200)
  worker.postMessage({id:++serial,source:first?code:undefined,args:[state, action, value, values]})
  first=false
}
function render({data}) {
  if(data.id!==serial)return
  clearTimeout(timer)
  pending=false
  if(data.error)return fail(data.error)
  const fragment=DOMPurify.sanitize(data.html,{ALLOWED_TAGS:tags, ALLOWED_ATTR:attrs, ALLOW_DATA_ATTR:false, ALLOW_ARIA_ATTR:true, RETURN_DOM_FRAGMENT:true})
  if(!fragment.childElementCount || fragment.querySelectorAll('*').length>4600)return fail('Неверная разметка экрана.')
  for(const el of fragment.querySelectorAll('input')){
    if(!types.has(el.type))el.type='text'
    el.autocomplete='off'
  }
  for(const el of fragment.querySelectorAll('button')){
    if(el.dataset.action || !el.closest('form'))el.type='button'
  }
  for(const el of fragment.querySelectorAll('form'))el.autocomplete='off'
  view.replaceChildren(fragment)
  state=data.state
  let persisted=false
  try {
    const raw=JSON.stringify(state)
    if(raw.length<=300000){localStorage.setItem('lumo.project.'+key,raw);persisted=true}
  }catch{}
  recordLocation(persisted)
  const target=focus?Array.from(view.querySelectorAll('[name]')).find(el=>el.name===focus[0]):view.querySelector('[data-autofocus]')
  if(target){
    target.focus({preventScroll:true})
    if(focus && focus[1]!=null)try{target.setSelectionRange(focus[1],focus[2])}catch{}
  }
  document.body.dataset.step=String(serial)
  document.body.dataset.status='ready'
  alert.hidden=true
}
if(navigable){
  window.addEventListener('hashchange',()=>{
    const page=requested()
    if(!page||page.slug===route||pending||!worker)return
    historyMove=true
    locate(page)
    send('init')
  })
  // A page restored from the browser's page cache may predate a cart edit.
  if(entry)window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()})
}
view.addEventListener('submit',event=>{
  event.preventDefault()
  const form=event.target
  if(form.dataset.action) send(form.dataset.action,form.dataset.value)
})
view.addEventListener('click',event=>{
  const button = event.target.closest('button[data-action]')
  if(button&&!button.disabled)send(button.dataset.action,button.dataset.value)
})
view.addEventListener('input',event=>{
  const el=event.target
  if(el.dataset.live)send(el.dataset.live,el.value,el)
})
view.addEventListener('change',event=>{
  const el=event.target
  if(el.dataset.action && !el.dataset.live)send(el.dataset.action,el.value,el)
})
try {
  worker=new Worker(url)
  worker.onerror=()=>fail('Не загрузился локальный движок.')
  worker.onmessage=render
  send('init')
} catch {fail('Этот браузер не смог запустить локальное приложение.')}
URL.revokeObjectURL(url)
