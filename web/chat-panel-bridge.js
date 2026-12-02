export const isChatPanel=()=>window.parent!==window&&window.name==='rebuild-chat-panel';
export function chatPanelRequest(action,args){
 if(!isChatPanel())return Promise.reject(Error('Průvodce není otevřený v panelu chatu.'));
 return new Promise((resolve,reject)=>{
  const id=crypto.randomUUID(),timer=setTimeout(()=>{window.removeEventListener('message',receive);reject(Error('Předání do chatu nebylo potvrzeno.'));},100000);
  function receive(event){const m=event.data;if(event.source!==window.parent||m?.type!=='rebuild:chat-result'||m.id!==id)return;clearTimeout(timer);window.removeEventListener('message',receive);m.error?reject(Error(m.error)):resolve(m.result);}
  window.addEventListener('message',receive);window.parent.postMessage({type:'rebuild:chat-request',id,action,args},'*');
 });
}
