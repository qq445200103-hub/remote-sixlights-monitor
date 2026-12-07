'use strict';
const $=id=>document.getElementById(id);
const tokenInLink=new URLSearchParams(location.hash.slice(1)).get('token') || new URLSearchParams(location.search).get('token');
const pairingTicket=new URLSearchParams(location.hash.slice(1)).get('pair');
if(pairingTicket)history.replaceState(null,'',location.pathname);
if(tokenInLink){sessionStorage.setItem('sixlight-token',tokenInLink);history.replaceState(null,'',location.pathname);}
let token=sessionStorage.getItem('sixlight-token')||'';
let linkState='checking', busy=false, epoch=0, lastSync='';
let selected=0, state={connected:false,error:'未连接',slots:Array.from({length:6},(_,i)=>({title:`任务 ${i+1}`,status:'unassigned'})),approvals:[],events:[]};
const statusText={submitting:'正在提交',interrupted:'已中止',running:'工作中',complete:'已完成',approval:'等待批准',idle:'空闲',error:'出错',disconnected:'连接中断',unknown:'状态未知',unassigned:'未分配'};
const emoji={running:'↻',complete:'✓',approval:'!',idle:'−',error:'×',disconnected:'?',unknown:'?',unassigned:'+'};
function makeNode(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e;}
function render(){
  const slots=$('slots');slots.replaceChildren();
  state.slots.forEach((item,i)=>{
    const status=(state.connected?item.status:(item.threadId?'disconnected':'unknown'));
    const card=makeNode('button','slot'+(i===selected?' selected':''));card.type='button';
    const lamp=makeNode('div','light '+status,emoji[status]||'?');
    card.append(lamp,makeNode('strong','',item.title),makeNode('small','',statusText[status]||'未知'));
    card.onclick=()=>{selected=i;render();};slots.append(card);
  });
  const s=state.slots[selected];$('detail-name').textContent=s.title;
  $('detail-badge').textContent=(statusText[state.connected?s.status:(s.threadId?'disconnected':'unknown')]||'未知');
  $('threadid').textContent=s.threadId?'会话 ID：'+s.threadId:'未绑定 Codex 会话';
  $('output').textContent=(s.error||s.message|| (s.threadId?'暂无输出，发送测试任务开始。':'请创建独立测试会话。'));
  $('create').disabled=busy||!state.connected||!!s.threadId;
  $('create').hidden=!!s.threadId;
  $('send').disabled=busy||!state.connected||!s.threadId||!['idle','complete','error','interrupted'].includes(s.status);
  const approval=state.connected && state.approvals.find(p=>p.threadId===s.threadId);
  const wrap=$('approval');wrap.replaceChildren();wrap.hidden=!approval;
  if(approval){
    wrap.append(makeNode('strong','',`⚠ 需要人工确认：${approval.type}`));
    if(approval.reason)wrap.append(makeNode('div','small','原因：'+approval.reason));
    if(approval.cwd)wrap.append(makeNode('div','small','目录：'+approval.cwd));
    if(approval.command)wrap.append(makeNode('pre','',String(approval.command)));
    if(approval.details&&approval.details.length)wrap.append(makeNode('pre','',JSON.stringify(approval.details,null,2)));
    if(approval.network&&Object.keys(approval.network).length)wrap.append(makeNode('pre','','网络权限：'+JSON.stringify(approval.network,null,2)));
    if(approval.changes&&approval.changes.length)wrap.append(makeNode('pre','','文件变更：'+JSON.stringify(approval.changes,null,2)));
    if(approval.policyChange?.length)wrap.append(makeNode('pre','','规则变更：'+JSON.stringify(approval.policyChange,null,2)));
    if(Object.keys(approval.permissions||{}).length)wrap.append(makeNode('pre','','请求权限：'+JSON.stringify(approval.permissions,null,2)));
    if(approval.grantRoot)wrap.append(makeNode('div','small','申请访问路径：'+approval.grantRoot));
    if(!approval.command&&!approval.details?.length)wrap.append(makeNode('div','small','没有明确的命令预览，请谨慎处理。'));
    const buttons=makeNode('div','approval-buttons');
    const no=makeNode('button','reject','拒绝');const yes=makeNode('button','allow','仅批准本次');
    no.disabled=busy || (approval.availableDecisions?.length>0 && !approval.availableDecisions.includes('decline'));
    no.onclick=()=>decide(approval,'decline');
    const canApprove=approval.type==='命令执行'&&!!approval.command&&!Object.keys(approval.network||{}).length&&!approval.policyChange?.length;
    yes.disabled=busy||!canApprove||(approval.availableDecisions?.length>0 && !approval.availableDecisions.includes('accept'));
    if(!canApprove)wrap.append(makeNode('div','small','该请求仅可拒绝。'));
    yes.onclick=()=>{if(confirm('只批准当前显示的这一次操作？请先仔细检查命令、目录和原因。'))decide(approval,'accept');};
    buttons.append(no,yes);wrap.append(buttons);
  }
  $('events').textContent=state.events.length?state.events.slice().reverse().join('\n'):'暂无事件';
  const link=$('link');link.textContent=({checking:'正在连接',auth:'需要访问口令',offline:'六灯服务失联',online:state.connected?'Codex 已连接':'Codex 未就绪'})[linkState];link.className='connection '+(state.connected?'ok':'bad');
  $('sync').textContent=lastSync?'上次同步 '+lastSync:'等待首次同步';
  if(state.error&&!state.connected)$('events').textContent=state.error+'\n'+$('events').textContent;
}
async function api(path,body){
  const response=await fetch(path,{method:body?'POST':'GET',headers:{'Authorization':'Bearer '+token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,cache:'no-store',signal:AbortSignal.timeout(body?70000:4500)});
  const obj=await response.json();
  if(!response.ok)throw Object.assign(Error(obj.error||'HTTP '+response.status),{status:response.status});
  return obj;
}
function disconnect(kind, message){
 epoch++;
 linkState=kind;
 state={...state,connected:false,approvals:[],error:message};
 render();
}
async function refresh(){
 const issued=++epoch;
 if(!token){disconnect('auth','请使用六灯启动窗口的“用 Chrome 打开六灯”，手机请使用专用入口。');return;}
 try{
   const latest=await api('/api/state');
   if(issued!==epoch)return;
   state=latest;linkState='online';lastSync=new Date().toLocaleTimeString('zh-CN');render();
 }catch(e){
   if(issued===epoch)disconnect(e.status===401?'auth':'offline',e.status===401?'访问口令已失效，请重新打开专用入口。':'无法取得最新状态，审批已暂停。');
 }
}
async function poll(){
 try{await refresh();}finally{setTimeout(poll,1400);}
}
async function act(path,body,after){
 if(busy||!state.connected)return;
 busy=true;render();
 try{await api(path,body);if(after)after();}
 catch(e){alert(e.message);}
 finally{await refresh();busy=false;render();}
}
window.addEventListener('offline',()=>disconnect('offline','网络已断开，审批已暂停。'));
window.addEventListener('online',refresh);
window.addEventListener('pageshow',refresh);
document.addEventListener('visibilitychange',()=>{if(!document.hidden){disconnect('checking','正在重新核对状态');refresh();}});
$('create').onclick=()=>{if(confirm('创建一个独立的只读 Codex 会话？'))act('/api/create',{slot:selected});};
$('send').onclick=()=>{
 const text=$('draft').value.trim();
 if(!text)return alert('请先输入内容');
 if(confirm('发送到 '+state.slots[selected].title+'？'))act('/api/send',{slot:selected,text,revision:state.slots[selected].revision},()=>{if($('draft').value.trim()===text)$('draft').value='';});
};
function decide(p,decision){return act('/api/decide',{slot:selected,requestId:String(p.requestId),decision});}
// Mobile speech input is browser-dependent. SpeechRecognition generally requires HTTPS.
const Rec=window.SpeechRecognition||window.webkitSpeechRecognition;
$('voice').onclick=()=>{
 if(!window.isSecureContext||!Rec){$('voice-note').textContent='当前浏览器/连接不支持网页语音识别。远程访问建议先配置 HTTPS，或使用手机输入法的麦克风听写。';return;}
 const rec=new Rec();rec.lang='zh-CN';rec.interimResults=false;rec.maxAlternatives=1;
 rec.onresult=e=>{$('draft').value=($('draft').value.trim()+' '+e.results[0][0].transcript).trim();$('voice-note').textContent='已转成草稿，只有点击“确认发送”才会交给 Codex。';};
 rec.onerror=e=>$('voice-note').textContent='语音识别失败：'+e.error+'。你仍可使用系统输入法听写。';
 rec.onend=()=>{$('voice').textContent='🎙 按钮语音';};
 $('voice').textContent='正在听…';rec.start();
};
async function start(){
 if(pairingTicket){
   try{
     const paired=await api('/api/pair',{ticket:pairingTicket});
     token=paired.token;
     sessionStorage.setItem('sixlight-token',token);
   }catch(e){disconnect('auth','本机配对失败，请从六灯窗口重新打开。');return;}
 }
 await poll();
}
render();start();
