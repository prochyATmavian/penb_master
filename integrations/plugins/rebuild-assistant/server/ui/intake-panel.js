(()=>{
 const frame=document.getElementById('workspace'),status=document.getElementById('status'),error=document.getElementById('error');
 const pending=new Map(),requests=new Map();let sequence=0,connected=false,config=null;
 function rpc(method,params){return new Promise((resolve,reject)=>{
  const id='rebuild-'+(++sequence),timer=setTimeout(()=>{pending.delete(id);reject(Error('Chat neodpověděl. Zpracování není potvrzené.'));},90000);
  pending.set(id,{resolve,reject,timer});window.parent.postMessage({jsonrpc:'2.0',id,method,params},'*');
 });}
 function payload(result){if(result.isError)throw Error(result.content?.find(c=>c.type==='text')?.text||'Operaci nelze provést.');return result.structuredContent||JSON.parse(result.content.find(c=>c.type==='text').text);}
 const tool=async(name,args)=>payload(await rpc('tools/call',{name,arguments:args}));
 function showError(e){error.textContent=e.message;error.style.display='block';status.textContent='Předání do chatu se nezdařilo.';}
 function mount(){if(!connected||!config||frame.getAttribute('src'))return;const url=new URL('/',REBUILD_ORIGIN);if(config.project_id)url.searchParams.set('project',config.project_id);url.searchParams.set('view','sources');url.searchParams.set('step','sources');frame.src=url.href;status.textContent='Připojeno k tomuto chatu. Zpracování spustíte v průvodci.';}
 async function send(text){if(!connected)throw Error('Panel není připojen k chatu.');await rpc('ui/message',{role:'user',content:[{type:'text',text}],_meta:{'openai/message':{target:'active',send:true}}});}
 async function process(message){
  const args=message.args;
  if(!args||!['analysis','building','model','materials','zones','systems','penb'].includes(args.stage)||!Number.isInteger(args.expected_revision)||typeof args.project_id!=='string')throw Error('Neplatné zadání z průvodce.');
  status.textContent='Předávám úkol do tohoto chatu…';error.style.display='none';
  const prepared=await tool('prepare_intake_chat_run',{...args,request_id:message.id});
  try{await send(prepared.prompt);}catch(e){
   await tool('update_intake_chat_run',{project_id:args.project_id,job_id:prepared.job.id,request_id:prepared.job.claim_token,action:'delivery_failed',message:e.message}).catch(()=>{});throw e;
  }
  status.textContent='Úkol je předaný do tohoto chatu. Čeká na převzetí AI.';return prepared.job;
 }
 window.addEventListener('message',async event=>{
  const m=event.data;if(!m||typeof m!=='object')return;
  if(event.source===window.parent){
   if(m.jsonrpc==='2.0'&&pending.has(m.id)){const p=pending.get(m.id);pending.delete(m.id);clearTimeout(p.timer);m.error?p.reject(Error(m.error.message||'Chat požadavek odmítl.')):p.resolve(m.result);return;}
   if(m.method==='ui/notifications/tool-result'){try{config=payload(m.params);mount();}catch(e){showError(e);}}
   if(m.method==='ui/resource-teardown'&&m.id!==undefined)window.parent.postMessage({jsonrpc:'2.0',id:m.id,result:{}},'*');
   return;
  }
  if(event.source!==frame.contentWindow||event.origin!==REBUILD_ORIGIN||m.type!=='rebuild:chat-request'||typeof m.id!=='string')return;
  try{
   if(!requests.has(m.id))requests.set(m.id,m.action==='start'?process(m):m.action==='stop'?send('Zastav pouze zpracování RE:BUILD úlohy '+m.args?.job_id+' pro budovu '+m.args?.project_id+'. Již uložená fakta zachovej.'):Promise.reject(Error('Neznámá akce panelu.')));
   const result=await requests.get(m.id);frame.contentWindow.postMessage({type:'rebuild:chat-result',id:m.id,result},REBUILD_ORIGIN);
  }catch(e){showError(e);frame.contentWindow.postMessage({type:'rebuild:chat-result',id:m.id,error:e.message},REBUILD_ORIGIN);}
 });
 document.getElementById('test-chat').addEventListener('click',async()=>{try{await send('Ověření panelu RE:BUILD: potvrď stručně v tomto chatu, že zpráva z panelu dorazila. Jde pouze o test spojení; nezahajuj rozbor dokumentů ani výpočet.');status.textContent='Testovací zpráva byla odeslána do tohoto chatu.';}catch(e){showError(e);}});
 rpc('ui/initialize',{protocolVersion:'2026-01-26',appInfo:{name:'rebuild-panel',version:'0.8.197'},appCapabilities:{}}).then(host=>{
  if(!host.hostCapabilities?.message?.text)throw Error('Tato verze aplikace nepodporuje předání zprávy z panelu. Aktualizujte aplikaci.');
  connected=true;window.parent.postMessage({jsonrpc:'2.0',method:'ui/notifications/initialized',params:{}},'*');mount();
 }).catch(showError);
})();
