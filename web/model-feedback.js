import {feedbackParts} from './feedback-selection.js?v=2';
import {ref,computed,watch} from 'vue';

export const ModelFeedback={
 props:['doc','target','jobs','dirty'],emits:['pick','clear','target','changed','refresh','view'],
 setup(props,{emit}){
  const state=ref(null),error=ref(''),working=ref(false),description=ref(''),scope=ref('area'),radius=ref(1.5),handoff=ref(''),expanded=ref(false);
  const jobFor=id=>(props.jobs||[]).find(j=>j.kind==='model-feedback'&&j.feedback_id===id);
  const active=computed(()=>(props.jobs||[]).some(j=>['queued','running'].includes(j.status)));
  const items=computed(()=>state.value?.items||[]);
  const selectedParts=computed(()=>feedbackParts(props.target)),multiple=computed(()=>selectedParts.value.length>1);
  const statuses={open:'K opravě',resolved:'Opraveno · zkontrolujte', 'needs-information':'Potřebuje doplnit'};
  async function call(path,method='GET',body){const r=await fetch('/api'+path,{method,headers:body?{'Content-Type':'application/json'}:undefined,body:body?JSON.stringify(body):undefined});const data=await r.json();if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail));return data;}
  async function load(){const id=props.doc.id;try{const data=await call(`/projects/${id}/model-feedback`);if(props.doc.id===id)state.value=data;}catch(e){error.value=e.message;}}
  async function safe(fn){working.value=true;error.value='';try{await fn();}catch(e){error.value=e.message;emit('refresh');}finally{working.value=false;}}
  const view=()=>{const v=props.target.view;return {position:v.position,yaw_deg:v.yaw_deg,pitch_deg:v.pitch_deg,eyeHeight:v.eyeHeight};};
  async function run(item){await safe(async()=>{if(props.dirty)throw Error('Nejprve uložte ostatní změny.');await call(`/projects/${props.doc.id}/model-feedback/${item.id}/run`,'POST',{revision:props.doc.revision});emit('refresh');await load();});}
  async function save(runAfter=false){await safe(async()=>{
    if(props.dirty)throw Error('Nejprve uložte ostatní změny.');
    const data=await call(`/projects/${props.doc.id}/model-feedback`,'POST',{revision:props.doc.revision,center:props.target.center,radius_m:radius.value,scope:scope.value,room_id:props.target.room_id,part_id:props.target.part_id,targets:['part','parts'].includes(scope.value)?selectedParts.value.map(p=>({part_id:p.part_id,center:p.center,room_id:p.room_id||null,part_name:p.part_name||null})):[],description:description.value,view:view()});
    const item=data.model_feedback.at(-1);emit('changed',data);description.value='';emit('clear');
    if(runAfter)await call(`/projects/${data.id}/model-feedback/${item.id}/run`,'POST',{revision:data.revision});
    emit('refresh');await load();
  });}
  async function cancel(job){await safe(async()=>{await call(`/jobs/${job.id}/model-feedback/cancel`,'POST');emit('refresh');await load();});}
  async function copyPrompt(item){handoff.value=`Použij RE:BUILD Asistent. V projektu ${props.doc.id} oprav připomínku ${item.id}. Nejprve get_model_feedback a get_project. Prohlédni označenou oblast a podklady, použij skutečné preview/apply funkce s revizí a hashem. Nejasnosti zaznamenej přes review_model_feedback(status=needs-information). Po ověření skutečně změněné geometrie zapiš resolved s applied_revision. Neschvaluj model ani nespouštěj energetický výpočet.`;try{await navigator.clipboard.writeText(handoff.value);}catch{} }
  watch(()=>props.doc.id,()=>{state.value=null;description.value='';handoff.value='';load();},{immediate:true});
  watch(()=>props.doc.revision,load);
  watch(()=>props.target,(t,previous)=>{if(t){expanded.value=true;radius.value=t.radius_m||1.5;const count=feedbackParts(t).length,old=feedbackParts(previous).length;if(count>1)scope.value='parts';else if(!previous||old!==count||previous.part_id!==t.part_id)scope.value=t.part_id?'part':'area';}},{immediate:true});
  watch(radius,value=>{if(props.target&&Number.isFinite(+value))emit('target',{...props.target,radius_m:+value});});
  return {expanded,state,error,working,description,scope,radius,handoff,items,selectedParts,multiple,statuses,jobFor,active,save,run,cancel,copyPrompt};
 },
 template:`<details class="model-feedback" :open="expanded" @toggle="expanded=$event.target.open" aria-label="Připomínky k modelu"><summary>Připomínky k modelu · {{items.filter(i=>i.status!=='resolved').length}} k řešení</summary>
 <p v-if="error" role="alert">{{error}}</p>
 <button class="quiet" @click="$emit('pick')">Označit oblast v modelu</button>
 <div v-if="target" class="feedback-form"><strong v-if="target.part_name">{{target.part_name}}</strong><ul v-if="multiple" class="feedback-target-list"><li v-for="p in selectedParts" :key="p.part_id">{{p.part_name||p.part_id}}<small>{{p.part_id}} · {{p.center.map(v=>Number(v).toFixed(2)).join(' / ')}} m</small></li></ul><strong>{{multiple?'Střed výběru':'Vybrané místo'}} · {{target.center.map(v=>Number(v).toFixed(2)).join(' / ')}} m</strong>
 <div class="walk-options"><label>Rozsah<select aria-label="Rozsah připomínky" v-model="scope"><option value="area" :disabled="multiple">Oblast kolem bodu</option><option value="part" :disabled="!target.part_id||multiple">Celý vybraný prvek</option><option value="parts" :disabled="!multiple">Všechny vybrané prvky ({{selectedParts.length}})</option><option value="room" :disabled="!target.room_id||multiple">Celá místnost</option></select></label><label v-if="scope==='area'">Poloměr (m)<input aria-label="Poloměr oblasti" type="number" min="0.25" max="20" step="0.25" v-model.number="radius"></label></div>
 <label>Co je tu špatně a jak to má být?<textarea aria-label="Popis chyby modelu" v-model="description" rows="3" placeholder="Např. schodiště je na opačné straně; zde má být vstup do garáže. Lze použít diktování klávesnice."></textarea></label>
 <p>Rozměry a skryté části, které z popisu ani podkladů nevyplývají, AI ponechá k doplnění.</p>
 <div class="walk-options"><button class="quiet" :disabled="working||description.trim().length<3" @click="save(false)">Uložit připomínku</button><button class="primary" :disabled="working||active||!state?.agent_available||description.trim().length<3" @click="save(true)">Uložit a spustit AI opravu</button><button class="quiet" @click="$emit('clear')">Zrušit označení</button></div>
 <small>AI oprava spustí přihlášený Codex. Popis, poloha a potřebné podklady budovy se předají modelové službě OpenAI. AI může změnit pracovní model; původní podklady a historie zůstanou zachované.</small></div>
 <article v-for="item in items" :key="item.id" class="feedback-item"><strong>{{statuses[item.status]||item.status}} · {{item.scope==='parts'?(item.targets||[]).length+' prvků':item.scope==='room'?'místnost':item.scope==='part'?'prvek':'oblast'}}</strong><ul v-if="item.targets?.length>1" class="feedback-target-list"><li v-for="p in item.targets" :key="p.part_id">{{p.part_name||p.part_id}}<small>{{p.part_id}}</small></li></ul><p>{{item.description}}</p><small v-if="item.geometry_changed&&item.status!=='resolved'">Geometrie se od označení změnila; AI musí znovu ověřit umístění.</small><p v-for="r in item.reviews">{{r.note}}</p>
 <div class="walk-options"><button class="quiet" @click="$emit('view',item)">Zobrazit místo</button><button class="primary" v-if="item.status!=='resolved'" :disabled="working||active||!state?.agent_available" @click="run(item)">Spustit AI opravu</button><button class="quiet" @click="copyPrompt(item)">Předat do Codexu</button></div>
 <div v-if="jobFor(item.id)"><p role="status">{{jobFor(item.id).progress}}</p><p v-if="jobFor(item.id).error" role="alert">{{jobFor(item.id).error}}</p><p v-if="jobFor(item.id).result?.summary">{{jobFor(item.id).result.summary}}</p><button class="quiet" v-if="['queued','running'].includes(jobFor(item.id).status)" @click="cancel(jobFor(item.id))">Zastavit AI opravu</button></div></article>
 <label v-if="handoff">Zadání pro Codex<textarea aria-label="Zadání opravy pro Codex" readonly :value="handoff" rows="4"></textarea></label>
 <p v-if="!items.length&&!target">Označte místo nebo místnost a popište problém. Připomínka se uloží spolu s polohou a směrem pohledu.</p></details>`
};
