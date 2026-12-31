// The model's source is data to a second JS engine. No host capabilities are exported.
import variant from '@jitl/quickjs-singlefile-browser-release-sync'
import {newQuickJSWASMModuleFromVariant} from 'quickjs-emscripten-core'
const moduleReady = newQuickJSWASMModuleFromVariant(variant)
let source
self.onmessage = async ({data}) => {
  const {id, args} = data
  let vm
  try {
    if (data.source && !source) source = data.source
    const engine = await moduleReady
    vm = engine.newContext()
    const deadline = performance.now() + 200
    vm.runtime.setMemoryLimit(12 * 1024 * 1024)
    vm.runtime.setMaxStackSize(320 * 1024)
    vm.runtime.setInterruptHandler(() => performance.now() > deadline)
    const program = '"use strict";(function(args){const state=args[0];\n' +
      source + '\nconst html=view(...args);return JSON.stringify([html,state])})(JSON.parse(' +
      JSON.stringify(JSON.stringify(args)) + '))'
    const result = vm.evalCode(program, 'project.js')
    if (result.error) {
      let detail = 'Ошибка в программе'
      try {
        const name = vm.getProp(result.error,'name')
        const message = vm.getProp(result.error,'message')
        if(vm.typeof(name)==='string' && vm.typeof(message)==='string'){
          detail = (vm.getString(name)+' '+vm.getString(message)).slice(0,170)
        }
        name.dispose()
        message.dispose()
      } finally { result.error.dispose() }
      throw new Error(detail)
    }
    let raw
    try { if (vm.typeof(result.value) === 'string') raw = vm.getString(result.value) }
    finally { result.value.dispose() }
    if (!raw || raw.length > 700000) throw new Error('Велик объём данных')
    const [html,state] = JSON.parse(raw)
    if(typeof html !== 'string'||!state||Array.isArray(state)||typeof state!=='object') throw new Error('Проверьте формат результата')
    self.postMessage({id,html,state})
  } catch(e) { self.postMessage({id,error:String(e.message||'Ошибка').slice(0,190)}) }
  finally { vm?.dispose() }
}
