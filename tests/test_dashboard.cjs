const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');
const script = fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8');
class Element {
  constructor(){this.children=[];}
  append(...nodes){this.children.push(...nodes);}
  replaceChildren(){this.children=[];}
}
function createPage(store, fetch){
  const nodes = new Map(), events = {};
  const context = vm.createContext({
    document:{getElementById(id){if(!nodes.has(id)) nodes.set(id,new Element());return nodes.get(id);},
      createElement(){return new Element();},addEventListener(){}},
    window:{addEventListener(name,fn){events[name]=fn;}},
    location:{hash:'',search:'',pathname:'/'}, history:{replaceState(){}},
    sessionStorage:{getItem:key=>store.get(key),setItem:(key,v)=>store.set(key,v)},
    URLSearchParams,AbortSignal,Date,setTimeout(){},fetch,alert(){},confirm:()=>true
  });
  vm.runInContext(script,context);
  return {nodes,events};
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function snapshot(status){
  return {connected:true,error:'',slots:Array.from({length:6},(_,i)=>({title:'任务 '+(i+1),threadId:i===0?'t':null,status:i===0?status:'unassigned',revision:1})),
    approvals:status==='approval'?[{threadId:'t',requestId:10,type:'命令执行',command:'echo hello',cwd:'test',network:{}}]:[],events:[]};
}
test('刷新、断网和恢复均以取得的快照为准',async()=>{
  let current=snapshot('approval');
  const store=new Map([['sixlight-token','fixture']]);
  const fetch=async()=>({ok:true,json:async()=>current});
  const page=createPage(store,fetch);await tick();
  assert.equal(page.nodes.get('slots').children.length,6);
  assert.equal(page.nodes.get('approval').hidden,false);
  page.events.offline();assert.equal(page.nodes.get('approval').hidden,true);
  assert.equal(page.nodes.get('send').disabled,true);
  assert.equal(page.nodes.get('detail-badge').textContent,'连接中断');
  current=snapshot('complete');await page.events.online();
  assert.equal(page.nodes.get('detail-badge').textContent,'已完成');
  const refreshed=createPage(store,fetch);await tick();
  assert.equal(refreshed.nodes.get('detail-badge').textContent,'已完成');
});
test('没有口令时显示配对提示，禁用审批',async()=>{
  const page=createPage(new Map(),()=>{throw Error('unexpected');});await tick();
  assert.equal(page.nodes.get('link').textContent,'需要访问口令');
  assert.equal(page.nodes.get('approval').hidden,true);
});
test('较早的响应不能恢复已离线的审批',async()=>{
  let resolve;
  const page=createPage(new Map([['sixlight-token','fixture']]),()=>new Promise(r=>{resolve=r;}));
  page.events.offline();resolve({ok:true,json:async()=>snapshot('approval')});await tick();
  assert.equal(page.nodes.get('link').textContent,'六灯服务失联');
  assert.equal(page.nodes.get('approval').hidden,true);
});
