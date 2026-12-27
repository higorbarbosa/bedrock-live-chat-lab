const $=id=>document.getElementById(id), set=(id,text)=>$(id).textContent=text;
const config=fetch('/config.json').then(r=>r.json());
let token, socket, id, start, output, last='', seq=0, log=[], runs=[], watchdog;
let session=sessionStorage.trip||crypto.randomUUID();
function eventLine(label){
  log.push((id?Math.round(performance.now()-start)+' ms':'—').padStart(9)+'  '+label);
  set('events',log.slice(-5).join('\n'));
}
function bubble(role,content){
  $('empty').hidden=true;
  const item=document.createElement('article');
  item.className=role;
  item.textContent=content;
  $('thread').append(item);
  $('thread').scrollTop=$('thread').scrollHeight;
  return item;
}
function resetThread(){
  document.querySelectorAll('article').forEach(x=>x.remove());
  $('empty').hidden=false;
  last='';
  $('again').disabled=true;
  sessionStorage.trip=session;
  set('sid',session.slice(0,12)+'…');
}
function lock(busy){
  for(const k of ['mode','new','connect','prompt'])$(k).disabled=busy;
  $('again').disabled=busy||!last;
  $('send').disabled=socket?.readyState!==1;
  $('send').className=busy?'stop':'primary';
  set('send',busy?'Stop generating':'Send ↑');
}
function finish(status){
  clearTimeout(watchdog);
  const duration=Math.round(performance.now()-start);
  set('status',status);
  set('time',duration+' ms');
  eventLine(status);
  if(status!=='complete')set('note',status==='blocked'?'Guardrail intervened.':'Partial response · start a new request.');
  runs.unshift($('mode').value+' · '+status+' · '+$('first').textContent.replace(' ms','')+' / '+duration);
  set('summary','First text / total time · ms\n'+runs.slice(0,4).join('\n'));
  id=null;
  lock(false);
}
async function openChat(){
  $('connect').disabled=true;
  set('network','Connecting');
  const c=await config;
  const res=await fetch('https://'+c.Tickets+'.execute-api.us-east-1.amazonaws.com/lab/ticket',{method:'POST',headers:{Authorization:'Bearer '+token}});
  if(!res.ok)throw Error('Ticket denied. Sign in again.');
  const {ticket}=await res.json();
  if(socket)socket.close();
  const ws=socket=new WebSocket('wss://'+c.Socket+'.execute-api.us-east-1.amazonaws.com/lab?ticket='+ticket);
  ws.onopen=()=>{
    set('network','Connected');
    $('login').hidden=true;
    document.querySelector('main').hidden=false;
    $('logout').hidden=$('connect').hidden=false;
    ws.send(JSON.stringify({action:'history',session}));
  };
  ws.onclose=()=>{
    if(socket!==ws)return;
    if(id)finish('disconnected');
    set('network','Offline');
    $('connect').disabled=false;
    $('send').disabled=$('again').disabled=true;
    set('err','Connection closed. Check the stack or sign in again.');
  };
  ws.onmessage=msg=>{
    if(socket!==ws)return;
    const r=JSON.parse(msg.data);
    if(r.event==='history'){
      resetThread();
      for(const m of r.messages)bubble(m.role,m.content[0].text);
      set('cid',r.connection);
      set('status','Ready');
      set('note','');
      log=[];eventLine('history · '+r.messages.length+' messages');lock(false);
      return;
    }
    if(!id||id!==r.id)return;
    if(r.event==='start'){set('turns',r.turns+(r.turns===1?' turn':' turns'));eventLine('worker started')}
    if(r.event==='delta'){
      if(r.seq!==seq+1){finish('sequence gap');return}
      if(!seq)set('first',Math.round(performance.now()-start)+' ms');
      seq=r.seq;
      output.textContent+=r.text;
      $('thread').scrollTop=$('thread').scrollHeight;
      set('chunks',seq);eventLine('text · '+seq);set('status','Receiving');
    }
    if(r.event==='end'){
      set('tokens',r.tokens?r.tokens.join(' / '):'—');
      if(r.reason)eventLine(r.reason);
      finish(r.status);
    }
  };
}
document.querySelector('form').onsubmit=async e=>{
  e.preventDefault();
  set('err','');
  try{
    const c=await config;
    const res=await fetch('https://cognito-idp.us-east-1.amazonaws.com/',{method:'POST',headers:{'Content-Type':'application/x-amz-json-1.1','X-Amz-Target':'AWSCognitoIdentityProviderService.InitiateAuth'},body:JSON.stringify({AuthFlow:'USER_PASSWORD_AUTH',ClientId:c.Client,AuthParameters:{USERNAME:$('user').value,PASSWORD:$('pass').value}})});
    $('pass').value='';
    if(!res.ok)throw Error('Check your lab credentials.');
    token=(await res.json()).AuthenticationResult.AccessToken;
    await openChat();
  }catch(err){set('err',err.message)}
};
$('connect').onclick=()=>openChat().catch(()=>location.reload());
$('logout').onclick=()=>{sessionStorage.removeItem('trip');location.reload()};
$('new').onclick=()=>{
  session=crypto.randomUUID();resetThread();
  for(const k of ['first','tokens','time','turns'])set(k,'—');
  set('status','Ready');set('chunks','0');set('note','');log=[];eventLine('new conversation');
};
function ask(prompt){
  if(!prompt||id||socket.readyState!==1)return;
  last=prompt;id=crypto.randomUUID();seq=0;log=[];
  bubble('user',prompt);output=bubble('assistant','');
  $('prompt').value='';set('note','');set('status','Waiting');
  for(const k of ['first','time','tokens'])set(k,'—');
  set('chunks',0);lock(true);start=performance.now();
  eventLine('sendMessage');
  socket.send(JSON.stringify({action:'sendMessage',id,session,mode:$('mode').value,prompt}));
  watchdog=setTimeout(()=>finish('timeout'),100000);
}
$('send').onclick=()=>{
  if(!id)return ask($('prompt').value.trim());
  socket.send(JSON.stringify({action:'cancel',id,session}));
  eventLine('cancel requested');$('send').disabled=true;
};
$('again').onclick=()=>ask(last);
$('prompt').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();ask($('prompt').value.trim())}};
$('italy').onclick=()=>ask('Plan seven days in Italy. Include Rome, Florence and Venice. Give one activity and one transport tip per day. Under 200 words.');
$('family').onclick=()=>ask('Plan three days in Italy for a family with two children. Under 100 words.');
$('compare').onclick=()=>ask('Suggest three train day trips from Rome. For each give travel time and a short activity. Keep the answer under 100 words.');
