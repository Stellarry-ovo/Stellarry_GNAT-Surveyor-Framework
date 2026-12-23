const {readFileSync} = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = readFileSync('web/_tauri_bridge.js', 'utf8');
async function run(nativeAny) {
  const listeners = new Set();
  const calls = [];
  const doc = {hidden:false, documentElement:{classList:{toggle(){}}}, addEventListener(){}};
  const window = {__TAURI__:{core:{invoke:async()=>{}}},addEventListener(){},dispatchEvent(){},
    fetch:async (input, options)=>{
      calls.push(options.signal);
      if(options.signal.aborted) throw options.signal.reason;
      return new Response(new ReadableStream({start(c){
        c.enqueue(new TextEncoder().encode('{"ok":true}'));
        const done=()=>c.error(options.signal.reason);
        options.signal.addEventListener('abort',done,{once:true});
        setTimeout(()=>{options.signal.removeEventListener('abort',done);try{c.close()}catch{}},5);
      }}));
    }};
  vm.runInNewContext(source,{window,document:doc,navigator:{clipboard:{}},location:{href:'http://localhost'},
    AbortSignal: nativeAny ? AbortSignal : {},AbortController,Request,Response,ReadableStream,DOMException,URL,Event,setTimeout});
  const caller=new AbortController();
  const add=caller.signal.addEventListener.bind(caller.signal),remove=caller.signal.removeEventListener.bind(caller.signal);
  caller.signal.addEventListener=(name,fn,...rest)=>{listeners.add(fn);return add(name,fn,...rest)};
  caller.signal.removeEventListener=(name,fn,...rest)=>{listeners.delete(fn);return remove(name,fn,...rest)};
  assert.deepEqual(await(await window.fetch('/api/agreement',{signal:caller.signal})).json(),{ok:true});
  assert.equal(listeners.size,0,'completed bodies release caller listeners');
  const aborted=new AbortController();aborted.abort(new DOMException('cancel','AbortError'));
  await assert.rejects(window.fetch('/api/meta',{signal:aborted.signal}),{name:'AbortError'});
  const pending=new AbortController();
  const body=await window.fetch('/api/results',{signal:pending.signal});
  pending.abort(new DOMException('cancel','AbortError'));
  await assert.rejects(body.text(),{name:'AbortError'});
  const fromRequest=new AbortController();
  const response=await window.fetch(new Request('http://localhost/api/meta',{signal:fromRequest.signal}));
  await window.prepareDesktopShutdown();
  assert(calls.at(-1).aborted);
  await assert.rejects(response.text(),{name:'AbortError'});
  await assert.rejects(window.fetch('/api/meta'),{name:'AbortError'});
}
(async()=>{await run(false);await run(true);console.log('Legacy and native cancellation checks passed')})().catch(e=>{console.error(e);process.exitCode=1});
