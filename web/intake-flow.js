import {ref,computed,watch,nextTick} from 'vue';
import {isChatPanel,chatPanelRequest} from './chat-panel-bridge.js?v=1';
import {ExtractionOverview} from './extraction-overview.js?v=intake-scope-2';
import {DrawingWorkspace} from './drawing-workspace.js?v=wall-first-3';
import {DataCollection} from './data-collection.js?v=intake-scope-2';
import {AssignmentContext} from './assignment-context.js?v=collection-1';
import {IntakeModel} from './intake-model.js?v=photo-autosave-1';
import {PenbIntakeForm} from './penb-intake-form.js?v=simple-wizard-1';
import {IntakeQuestions} from './intake-questions.js?v=processing-blockers-1';
import {IntakeLocation} from './intake-location.js?v=processing-blockers-1';
import {IntakeTechnologies} from './intake-technologies.js?v=processing-blockers-1';
import {SiteContext} from './site-context.js?v=intake-location-1';
import {PhotoEvidence} from './photo-evidence.js?v=photo-autosave-1';
const names=['Nahrajte podklady','Doplňte chybějící údaje','Zkontrolujte budovu','Reálný stav','Vygenerovat PENB'];
const navNames=['Podklady','Doplnění údajů','Kontrola budovy','Reálný stav','PENB'];
const route=['sources','complete','building','actual','penb'];
const actualStep=3,penbStep=4;
const hints=['Nahrajte dokumentaci, model a fotografie na jednom místě. Potom spusťte analýzu.','','Codex připraví model, materiály, zóny a soustavy. Vy zkontrolujete výsledek.','',''];
const aiLabels={analysis:'Analýza podkladů',building:'Příprava budovy',model:'Pracovní 3D model',materials:'Přiřazení materiálů',zones:'Rozdělení tepelných zón',systems:'Kontrola soustav a provozu',actual:'Kontrola reálného stavu',penb:'Příprava výpočtového zadání'};
const legacyStep={extraction:2,'wall-links':2,'drawing-links':2,'draft-model':2,materials:2,zones:2,systems:2,survey:1,handoff:penbStep};
const buildingReviews=['extraction','links','materials'];
const clone=x=>JSON.parse(JSON.stringify(x));
function isBuildingDrawing(asset){
 const name=(asset.filename||'').normalize('NFD').replace(/\p{M}/gu,'').toLowerCase();
 return asset.kind==='floorplan'||/(?:^|[^a-z])(?:pudorysy?|floor[-_ ]?plans?|rezy?|sections?|pohledy?|elevations?)(?![a-z])/.test(name);
}
async function api(id,path='',body){const r=await fetch('/api/projects/'+id+'/intake-flow'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:JSON.stringify(d.detail));return d;}
export const SourceIntakeFlow={
 components:{DrawingWorkspace,DataCollection,AssignmentContext,IntakeModel,PhotoEvidence,ExtractionOverview,PenbIntakeForm,IntakeQuestions,IntakeLocation,IntakeTechnologies,SiteContext},props:['doc','busy','dirty','initialStep','initialDrawing','initialPart','jobs','withSavedProject'],emits:['saved','upload','view','agent','phase-changed'],
 setup(props,{emit}){
  const chatPanel=isChatPanel();
  const analysisActionLabel=chatPanel?'Analyzovat podklady v tomto chatu':'Analyzovat podklady na pozadí';
  const uploadProgress=ref(null),loading=ref(false);
  const questionPending=ref(false),technologyPending=ref(false),locationPending=ref(false),photoBusy=ref(false),editActualPhotos=ref(false),surveyView=ref('tasks'),extractionView=ref(props.initialDrawing?'drawing':'facts');
  const initial=props.initialStep;
  const technicalTab=ref(props.initialPart||initial==='materials'?'materials':['wall-links','drawing-links'].includes(initial)?'links':['zones','systems'].includes(initial)?'systems':'drawings'),technicalOpen=ref(!!props.initialDrawing||!!props.initialPart||['extraction','wall-links','drawing-links','materials','zones','systems'].includes(initial)),sourceDetails=ref(false),surveyExtras=ref(false),mapSettingsOpen=ref(false),checkedBuilding=ref(false);
  const phase=ref(legacyStep[initial]??Math.max(0,route.indexOf(initial))),data=ref(null),error=ref(''),notice=ref(''),working=ref(false),dialog=ref(''),taskRoute=ref('site'),task=ref(null),gapAction=ref(''),gapRoute=ref('site'),resolution=ref(''),selectedElement=ref(null),focusPart=ref(props.initialPart||''),focusType=ref(''),aiPrompt=ref(''),copied=ref(false),referencePreview=ref(null),aiStage=ref('analysis'),materialView=ref(props.initialPart?'types':'drawing'),localJob=ref(null);
  const refMeasure=ref({feature_id:'',length_mm:'',author:'',measured_on:new Date().toISOString().slice(0,10),note:''});let generation=0,referenceSnapshot='';
  if(props.initialPart||props.initialDrawing)phase.value=2;
  watch(phase,value=>emit('phase-changed',value),{immediate:true});
  const currentStep=computed(()=>route[phase.value]);
  const reviewKey=computed(()=>phase.value===2?({drawings:'extraction',links:'links',materials:'materials'}[technicalTab.value]||null):null);
  const originals=computed(()=>props.doc.evidence.filter(e=>!e.generated&&!e.owner_questionnaire&&!e.actual_state_photo));
  const sourceReady=computed(()=>!!(data.value?.audit?.complete||data.value?.answer_work?.supplement));
  const currentState=computed(()=>data.value?.project_id===props.doc.id&&data.value.revision===props.doc.revision?data.value:null);
  const workingZones=computed(()=>currentState.value?.working_zones);
  const canConfirmBuilding=computed(()=>!!currentState.value?.audit?.complete&&!!currentState.value.has_model&&!!currentState.value.counts.features);
  const buildingReviewed=computed(()=>canConfirmBuilding.value&&buildingReviews.every(key=>currentState.value.reviews[key].current));
  const mapCurrent=computed(()=>!!currentState.value?.map_context?.current);
  const actualReview=computed(()=>currentState.value?.actual_state);
  const canOpenActual=computed(()=>currentState.value?.has_model??!!((props.doc.building?.parts||[]).length||props.doc.rooms.length));
  const calculation=computed(()=>currentState.value?.calculation);
  const canGeneratePenb=computed(()=>calculation.value?.ready===true&&!!calculation.value.preview_sha256);
  const canOpenPenb=computed(()=>canGeneratePenb.value||activeJob.value?.kind==='penb-pipeline'||!!penbResultUrl.value);
  const canPreparePenb=computed(()=>currentState.value?.can_prepare_penb===true&&!canGeneratePenb.value);
  const modelCounts=computed(()=>({parts:data.value?.counts.parts||0,types:Object.keys(props.doc.data_collection?.types||{}).length,zones:(props.doc.thermal_zones||props.doc.rooms).length}));
  const round=computed(()=>reviewKey.value?data.value?.reviews[reviewKey.value]:null);
  const tasks=computed(()=>data.value?.tasks.filter(t=>t.route===taskRoute.value&&t.status!=='resolved')||[]);
  const shapes=computed(()=>props.doc.rooms.map(r=>({id:r.id,story:r.story,polygon:r.polygon})));
  const intakeJobs=computed(()=>(props.jobs||[]).filter(j=>(j.kind==='intake-agent'||j.kind==='penb-pipeline'&&j.intake_wizard)&&(!j.project_id||j.project_id===props.doc.id)));
  const latestJob=computed(()=>{
   const server=intakeJobs.value[0],local=localJob.value;
   if(local&&(!local.project_id||local.project_id===props.doc.id)&&(!server||local.created>server.created||local.id===server.id&&['complete','failed','cancelled','interrupted'].includes(local.status)&&['queued','running'].includes(server.status)))return local;
   return server||null;
  });
  const activeJob=computed(()=>intakeJobs.value.find(j=>['queued','running'].includes(j.status))||(['queued','running'].includes(latestJob.value?.status)?latestJob.value:null));
  const penbNeedsTechnicalWork=computed(()=>latestJob.value?.stage==='penb'&&['complete','failed'].includes(latestJob.value.status)&&calculation.value?.status==='needs_preparation');
  const showActualModel=computed(()=>actualReview.value?.completed&&!editActualPhotos.value&&activeJob.value?.stage!=='actual');
  const penbResultUrl=computed(()=>{
   const job=intakeJobs.value.find(j=>j.kind==='penb-pipeline'&&j.status==='complete'&&j.revision===props.doc.revision);
   const verified=job?.result?.pipeline_readiness;
   const url=job?.verified_penb_pdf||(verified?.can_generate_complete_unsigned_penb&&verified.rendered_current_template_verified&&job.result?.files?.['penb.pdf']);
   return typeof url==='string'&&url.startsWith('/api/projects/'+props.doc.id+'/penb/pipeline/files/')?url:null;
  });
  const runningSince=computed(()=>{
   const job=activeJob.value;
   if(job?.status!=='running')return null;
   const timestamp=Date.parse(job.started_at??job.claimed_at??job.created);
   return Number.isFinite(timestamp)?timestamp:null;
  });
  const clock=ref(Date.now());
  watch(runningSince,(start,_,onCleanup)=>{
   if(start===null)return;
   const tick=()=>{clock.value=Date.now();};
   tick();
   const timer=setInterval(tick,1000);
   onCleanup(()=>clearInterval(timer));
  },{immediate:true});
  const elapsedTime=computed(()=>{
   if(runningSince.value===null)return '';
   const seconds=Math.max(0,Math.floor((clock.value-runningSince.value)/1000));
   const hours=Math.floor(seconds/3600);
   const minutes=Math.floor(seconds/60)%60;
   return `${hours?hours+' h ':''}${minutes} min ${String(seconds%60).padStart(2,'0')} s`;
  });
  const analysisCounts=computed(()=>data.value?.revision===props.doc.revision?data.value?.audit?.counts:null);
  const originalCounts=computed(()=>analysisCounts.value&&(data.value.audit.original_counts||analysisCounts.value));
  const answerCounts=computed(()=>analysisCounts.value?data.value.audit.answer_counts:null);
  const activeSupplement=computed(()=>activeJob.value?.analysis_scope==='supplement');
  const activeBuildingPreparation=computed(()=>['building','model'].includes(activeJob.value?.stage));
  const penbStepReason=computed(()=>{
   if(canOpenPenb.value)return '';
   const state=currentState.value;
   if(!state)return 'Ověřuji stav budovy a výpočtového zadání.';
   if(!state.audit?.complete)return 'Nejdřív dokončete kontrolu všech podkladů a odpovědí.';
   if(!state.has_model)return '3D model budovy zatím není hotový. Pokračujte v kroku Kontrola budovy.';
   if(actualReview.value?.photo_count&&!actualReview.value.completed)return 'Nejdřív zapracujte fotografie v kroku Reálný stav.';
   if(actualReview.value?.photo_count&&!actualReview.value.approved)return 'Nejdřív schvalte model po zapracování fotografií.';
   if(!actualReview.value?.photo_count&&!buildingReviewed.value)return 'Nejdřív schvalte 3D model v kroku Kontrola budovy.';
   return 'Výpočtové zadání má otevřené body. Najdete je v přehledu Připravenost výpočtu PENB.';
  });
  const actualEstimate=computed(()=>{
   const count=activeJob.value?.stage==='actual'?activeJob.value.actual_photo_count:actualReview.value?.photo_count;
   if(!count)return '';
   return `Odhad zapracování ${count} ${count===1?'fotografie':'fotografií'} je ${4+count}–${10+2*count} min podle rozsahu oprav.`;
  });
  const buildingEstimate=computed(()=>{
   const files=originals.value;
   if(!files.length)return '';
   let pages=0,drawingPages=0;
   for(const file of files){
    const count=Math.max(1,file.pages||1);
    pages+=count;
    if(isBuildingDrawing(file))drawingPages+=count;
   }
   // The model uses the drawings directly and only selected parts of the supporting documents.
   const roundUp=n=>Math.ceil(n/5)*5;
   const low=roundUp(6+drawingPages*.7+Math.sqrt(pages)*.6);
   const high=roundUp(14+drawingPages*1.35+Math.sqrt(pages)*1.25);
   return `Odhad celkové doby přípravy 3D modelu je ${low}–${high} min.`;
  });
  const supplementEstimate=computed(()=>{
   const job=activeSupplement.value?activeJob.value:null,work=data.value?.answer_work;
   if(!job&&!work?.supplement)return '';
   const answers=job?.answer_count??work.count,areas=job?.answer_requirements??work.requirements;
   const low=Math.max(2,Math.ceil(1+answers*.14+areas*.18));
   const high=Math.max(low+2,Math.ceil(3+answers*.30+areas*.38));
   return `Odhad zpracování doplnění je ${low}–${high} min (${answers} odpovědí, ${areas} dotčených oblastí).`;
  });
  const analysisEstimate=computed(()=>{
   const counts=analysisCounts.value,files=originals.value.length;
   if(!counts?.pages||sourceReady.value)return '';
   const {pages,requirements}=counts;
   // Large drawing sets need visual checks as well as reading, then a separate review of PENB inputs.
   const roundDown=n=>Math.max(1,Math.floor(n/5)*5);
   const roundUp=n=>Math.ceil(n/5)*5;
   const low=roundDown(3+files*.10+pages*.19+requirements*.25);
   const high=roundUp(6+files*.23+pages*.39+requirements*.60);
   return `Odhad celého rozboru včetně posouzení PENB je ${low}–${high} min (${files} souborů, ${pages} stran).`;
  });
  const jobTitle=computed(()=>{
   const job=latestJob.value;
   if(job?.kind==='penb-pipeline'){
    if(job.status==='queued'||job.status==='running')return 'Probíhá výpočet PENB';
    if(job.status==='complete')return penbResultUrl.value?'Nepodepsaný PENB je připravený':'Výpočet je dokončený. Výstup čeká na ověření.';
   }
   if(job?.status==='queued')return job.execution==='chat'?'Čeká na převzetí v tomto chatu':'Čeká na spuštění AI';
   if(job?.status==='running'){
    if(job.analysis_scope==='supplement')return 'AI zpracovává doplněné informace';
    if(activeBuildingPreparation.value)return 'AI připravuje 3D model budovy';
    if(job.stage==='penb')return 'AI připravuje výpočtové vstupy pro PENB';
    const counts=analysisCounts.value;
    if(job.stage==='analysis'&&counts?.pages>0&&counts.reviewed_pages===counts.pages)return 'AI posuzuje požadavky PENB';
    return 'AI zpracovává podklady';
   }
   if(penbNeedsTechnicalWork.value)return 'Výpočtové zadání je rozpracované';
   if(job?.status==='complete')return job.analysis_scope==='supplement'?'Doplněné informace jsou zpracované':job.stage==='analysis'?'Rozbor podkladů a posouzení PENB dokončeny':'Poslední běh AI je dokončený';
   if(job?.status==='cancelled')return 'Zpracování bylo zastaveno';
   if(job?.status==='interrupted')return 'Zpracování bylo přerušeno';
   return 'Zpracování se nedokončilo';
  });
  watch(()=>props.jobs,items=>{const j=items?.find(j=>j.id===localJob.value?.id);if(j){const previous=localJob.value?.status;localJob.value=j;if(previous!==j.status&&['complete','failed','cancelled'].includes(j.status)){refreshProject();}}},{deep:true});
  watch(()=>latestJob.value?.stage==='actual'&&latestJob.value.status==='complete'?latestJob.value.id:null,id=>{
   if(id){editActualPhotos.value=false;void load();}
  });
  const uploadDisabled=computed(()=>props.busy||working.value||!!activeJob.value||questionPending.value||technologyPending.value||locationPending.value);
  const disabled=computed(()=>props.dirty||uploadDisabled.value);
  const aiAvailable=computed(()=>!!data.value&&(chatPanel||data.value.agent_available));
  watch(()=>props.doc.id+':'+props.doc.revision,()=>checkedBuilding.value=false);
  async function refreshProject(){try{const r=await fetch('/api/projects/'+props.doc.id);if(!r.ok)throw Error('Projekt nelze obnovit.');emit('saved',await r.json());await load();}catch(e){error.value=e.message;}}
  async function load(){const n=++generation;loading.value=true;try{const s=await api(props.doc.id);if(n===generation){data.value=s;error.value='';if(!refMeasure.value.feature_id)refMeasure.value.feature_id=s.reference_candidates[0]?.id||'';}}catch(e){if(n===generation)error.value=e.message;}finally{if(n===generation)loading.value=false;}}
  watch(()=>props.doc.id+':'+props.doc.revision,()=>{if(!uploadProgress.value||['complete','failed'].includes(uploadProgress.value.phase))load();},{immediate:true});
  async function go(index){
   if((index===penbStep&&!canOpenPenb.value)||(index===actualStep&&!canOpenActual.value)||photoBusy.value)return;
   if(questionPending.value&&index!==phase.value){error.value='Dokončete rozepsané odpovědi a počkejte na automatické uložení.';return;}
   if(technologyPending.value&&index!==phase.value){error.value='Nejprve uložte rozepsaný přehled technologií.';return;}
   if(locationPending.value&&index!==phase.value){error.value='Počkejte na uložení zvolené polohy budovy; při chybě zkuste uložení znovu.';return;}
   phase.value=index;
   if(index!==2)technicalOpen.value=false;
   dialog.value='';notice.value='';
   if(uploadProgress.value&&['complete','failed'].includes(uploadProgress.value.phase))uploadProgress.value=null;
   const view=new URLSearchParams(window.location?.search).get('view');
   if(view&&view!=='sources')return;
   window.history.replaceState(null,'','?project='+encodeURIComponent(props.doc.id)+'&view=sources&step='+route[index]);
   await nextTick();
   document.getElementById('source-intake-flow')?.scrollIntoView({block:'start',behavior:'smooth'});
  }
  watch([currentState,phase,canOpenPenb],([state,step,penbOpen])=>{
   if(!state)return;
   if(step===penbStep&&!penbOpen){
    void go(canOpenActual.value&&(actualReview.value?.photo_count||buildingReviewed.value)?actualStep:2);
   }
   if(step===actualStep&&!canOpenActual.value)void go(2);
  });
  let openedAudit='';
  watch(()=>{
   const audit=data.value?.audit;
   if(activeJob.value||props.dirty||data.value?.project_id!==props.doc.id||data.value.revision!==props.doc.revision)return null;
   return audit?.complete?audit.audit_sha256:null;
  },hash=>{
   const key=props.doc.id+':'+hash;
   if(!hash||phase.value!==0||openedAudit===key)return;
   openedAudit=key;
   void go(1);
  });
  let openedSupplement='';
  watch(()=>latestJob.value?.analysis_scope==='supplement'&&latestJob.value.status==='complete'&&!activeJob.value&&
      data.value?.revision===props.doc.revision&&data.value?.audit?.complete?latestJob.value.id:null,id=>{
   if(!id||id===openedSupplement||phase.value!==1||questionPending.value)return;
   openedSupplement=id;
   void go(2);
  });
  async function safe(fn){working.value=true;error.value='';try{await fn();}catch(e){error.value=e.message;}finally{working.value=false;}}
  function onUpload(event,role){emit('upload',event,role);}
  async function saved(d,refresh=true){emit('saved',d);await nextTick();if(refresh)await load();}
  async function updateContext({route,body}){
   await safe(async()=>{
    const response=await fetch('/api/projects/'+props.doc.id+'/context/'+route,{
     method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision:props.doc.revision,...body})
    });
    const result=await response.json();
    if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'Mapové okolí se nepodařilo uložit.');
    if(route==='apply')await saved(result);
    else notice.value='Načítám okolí budovy z ČÚZK.';
   });
  }
  async function review(){await safe(async()=>{await saved(await api(props.doc.id,'/reviews',{revision:props.doc.revision,phase:reviewKey.value,content_sha256:round.value.content_sha256,checked:true}));notice.value='Kontrola uložená.';notice.value='Kontrola uložená.';});}
  function openGap(){task.value=null;gapAction.value=selectedElement.value?.label?selectedElement.value.label+': ':'';gapRoute.value='site';resolution.value='';dialog.value='gap';}
  function openTask(t){task.value=clone(t);resolution.value=t.resolution||'';dialog.value='task';}
  async function saveGap(resolved=false){await safe(async()=>{const target=task.value||{target_kind:selectedElement.value?.part_id?'element':'project',target_id:selectedElement.value?.part_id||props.doc.id};const gap={id:task.value?.id||'gap-'+crypto.randomUUID(),action:task.value?.action||gapAction.value,reason:task.value?.reason||'Zaznamenáno při kontrole podkladů.',route:task.value?.route||gapRoute.value,target_kind:target.target_kind,target_id:target.target_id,feature_id:task.value?task.value.feature_id||null:selectedElement.value?.feature_id||null,status:resolved?'resolved':'open',resolution:resolved?resolution.value:''};await saved(await api(props.doc.id,'/gaps',{revision:props.doc.revision,gap}));dialog.value='';notice.value=resolved?'Údaj označen jako doplněný.':'Úkol přidaný do seznamu.';});}
  function ai(which){if(which==='penb'&&!canPreparePenb.value)return;aiStage.value=which;aiPrompt.value=which==='analysis'?data.value.analysis_prompt+'\nNačti get_intake_audit a dokonči úplný první průchod přes record_intake_audit a finish_intake_audit.':which==='model'?data.value.model_prompt:'Pokračuj v projektu '+props.doc.id+' krokem '+aiLabels[which]+'. Nejprve načti get_intake_flow a get_intake_audit. Zachovej všechna uložená fakta a zdroje; podle živých schémat proveď příslušný krok a ověř jeho skutečný výsledek.';copied.value=false;dialog.value='ai';}
  async function copyPrompt(value){await navigator.clipboard.writeText(value);copied.value=true;}
  async function runAI(){if(aiStage.value==='penb'&&!canPreparePenb.value||aiStage.value==='actual'&&(!canOpenActual.value||!actualReview.value?.photo_count||photoBusy.value))return;await safe(async()=>{localJob.value=chatPanel?await chatPanelRequest('start',{project_id:props.doc.id,expected_revision:props.doc.revision,stage:aiStage.value}):await api(props.doc.id,'/run',{revision:props.doc.revision,stage:aiStage.value});dialog.value='';notice.value=chatPanel?'Úkol byl předán do tohoto chatu. Čeká na převzetí AI.':'AI zpracování spuštěné.';});}
  async function cancelAI(){const job=activeJob.value;await safe(async()=>{localJob.value=await api(props.doc.id,'/jobs/'+job.id+'/cancel',{});if(job.execution==='chat'&&chatPanel)await chatPanelRequest('stop',{project_id:props.doc.id,job_id:job.id});});}
  watch(refMeasure,()=>referencePreview.value=null,{deep:true});
  function openType(id){technicalOpen.value=true;technicalTab.value='materials';materialView.value='types';focusType.value=id;focusPart.value='';go(2);}
  function measurement(){referencePreview.value=null;dialog.value='reference';}
  function measurementBody(){return {revision:props.doc.revision,feature_id:refMeasure.value.feature_id,length_m:Number(refMeasure.value.length_mm)/1000,author:refMeasure.value.author,measured_on:refMeasure.value.measured_on,note:refMeasure.value.note};}
  async function previewReference(){await safe(async()=>{const body=measurementBody(),key=JSON.stringify(body),p=await api(props.doc.id,'/reference-preview',body);if(key===JSON.stringify(measurementBody())){referencePreview.value=p;referenceSnapshot=key;}});}
  async function saveReference(){await safe(async()=>{if(!referencePreview.value||referenceSnapshot!==JSON.stringify(measurementBody()))throw Error('Po změně údajů znovu porovnejte měření s výkresem.');await saved(await api(props.doc.id,'/references',measurementBody()));dialog.value='';notice.value='Referenční rozměr uložený pro zpracování AI.';});}
  async function handoff(){await safe(async()=>{await saved(await api(props.doc.id,'/handoff',{revision:props.doc.revision,snapshot_sha256:data.value.snapshot_sha256}));notice.value='Zdrojový balíček je připravený pro PENB masters.';});}
  function openElement(id){technicalOpen.value=true;technicalTab.value='materials';materialView.value='types';focusPart.value=id;focusType.value='';go(2);}
  const canReview=computed(()=>!!data.value?.counts.features&&(reviewKey.value==='extraction'||reviewKey.value==='links'&&data.value.reviews.extraction.current||reviewKey.value==='materials'&&data.value.reviews.links.current));
  function navigateEvidence(destination){if(destination==='photos'){surveyExtras.value=true;surveyView.value='photos';go(1);}else go(0);}
  async function uploadFiles(event){
   const files=Array.from(event.target.files||[]);if(!files.length||uploadDisabled.value)return;
   notice.value='';uploadProgress.value={phase:'saving',total:files.length,completed:0,filenames:[]};
   await safe(async()=>{
    const json=files.filter(f=>f.name.toLowerCase().endsWith('.json'));
    if(json.length>1)throw Error('RoomPlan vyberte jako jeden společný JSON soubor. Ostatní podklady lze nahrát společně.');
    const images=files.filter(f=>/\.(jpe?g|png|webp|heic|heif)$/i.test(f.name));
    const documents=files.filter(f=>!json.includes(f)&&!images.includes(f));
    const upload=async projectId=>{
     for(const [items,role,path] of [[documents,'document','assets'],[images,'photo','assets'],[json,'model','roomplan']]){
      for(let offset=0;offset<items.length;offset+=5){
       if(props.doc.id!==projectId)throw Error('Projekt se změnil. Vyberte soubory znovu v požadované budově.');
       const batch=items.slice(offset,offset+5);
       uploadProgress.value.phase='uploading';uploadProgress.value.filenames=batch.map(f=>f.name);
       const body=new FormData();for(const file of batch)body.append(path==='roomplan'?'file':'files',file);if(path==='assets')body.append('role',role);
       const r=await fetch('/api/projects/'+projectId+'/'+path,{method:'POST',body});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Podklady nelze nahrát.');
       if(props.doc.id!==projectId)throw Error('Projekt se změnil. Podklady byly nahrány do původní budovy.');
       uploadProgress.value.completed+=batch.length;await saved(d,false);
      }
     }
    };
    if(props.withSavedProject)await props.withSavedProject(upload);
    else{if(props.dirty)throw Error('Změny projektu se nepodařilo uložit. Před nahráním je uložte znovu.');await upload(props.doc.id);}
    uploadProgress.value.phase='refreshing';uploadProgress.value.filenames=[];await load();
    uploadProgress.value.phase='complete';notice.value='Podklady jsou nahrané. AI analýza zatím neběží.';
   });
   if(uploadProgress.value.phase!=='complete')uploadProgress.value.phase='failed';
   event.target.value='';
  }
  async function startAI(stage){uploadProgress.value=null;aiStage.value=stage;await runAI();}
  async function generatePenb(){
   if(phase.value!==penbStep||!canGeneratePenb.value||disabled.value)return;
   const {id,revision}=props.doc;
   const preview_sha256=calculation.value.preview_sha256;
   await safe(async()=>{
    const job=await api(id,'/generate-penb',{revision,preview_sha256});
    if(props.doc.id===id&&props.doc.revision===revision)localJob.value=job;
   });
  }
  async function prepareWorkingZones(){
   const {id,revision}=props.doc;
   await safe(async()=>{
    const result=await api(id,'/working-zones',{revision});
    if(props.doc.id===id&&props.doc.revision===revision&&data.value?.revision===revision)data.value.working_zones=result;
   });
  }
  async function approveActual(){
   if(!showActualModel.value||actualReview.value.approved||disabled.value||photoBusy.value)return;
   const shown=currentState.value;
   await safe(async()=>{
    const result=await api(shown.project_id,'/approve-actual',{revision:shown.revision,
       content_sha256:shown.actual_state.approval_sha256,checked:true});
    if(props.doc.id!==shown.project_id)return;
    await saved(result);
    if(canOpenPenb.value)await go(penbStep);
   });
  }
  function drawingNavigate(step){if(step===1){go(0);return;}technicalOpen.value=true;technicalTab.value={2:'drawings',3:'links',4:'materials'}[step]||'drawings';go(2);}
  async function reviewBuilding(){
   if(!checkedBuilding.value||!canConfirmBuilding.value||disabled.value)return;
   const shown=currentState.value;
   await safe(async()=>{
    let state=await api(shown.project_id),lastDoc=null;
    const assertReviewedVersion=()=>{
     if(shown.project_id!==props.doc.id||!state.has_model||buildingReviews.some(key=>state.reviews[key].content_sha256!==shown.reviews[key].content_sha256)){
      throw Error('Podklady se během kontroly změnily. Prohlédněte si aktuální model a znovu ho schvalte.');
     }
    };
    try{
     assertReviewedVersion();
     for(const key of buildingReviews){
      if(state.reviews[key].current)continue;
      lastDoc=await api(shown.project_id,'/reviews',{revision:state.revision,phase:key,content_sha256:shown.reviews[key].content_sha256,checked:true,note:'Uživatel schválil 3D model po kontrole rozměrů, návazností a přiřazených materiálů.'});
      state=await api(shown.project_id);
      assertReviewedVersion();
     }
    }finally{
     checkedBuilding.value=false;
     if(shown.project_id===props.doc.id){
      if(lastDoc)await saved(lastDoc);else data.value=state;
     }
    }
    await go(actualStep);
   });
  }
  return{actualStep,penbStep,actualReview,editActualPhotos,showActualModel,approveActual,penbResultUrl,actualEstimate,canOpenActual,canOpenPenb,canPreparePenb,calculation,generatePenb,workingZones,prepareWorkingZones,penbNeedsTechnicalWork,photoBusy,updateContext,chatPanel,analysisActionLabel,aiAvailable,latestJob,originalCounts,answerCounts,activeBuildingPreparation,buildingEstimate,activeSupplement,supplementEstimate,analysisEstimate,sourceReady,elapsedTime,jobTitle,uploadProgress,loading,questionPending,technologyPending,locationPending,originals,technicalTab,technicalOpen,sourceDetails,surveyExtras,checkedBuilding,buildingReviewed,canGeneratePenb,mapCurrent,mapSettingsOpen,penbStepReason,modelCounts,canConfirmBuilding,uploadFiles,startAI,drawingNavigate,reviewBuilding,currentStep,aiLabels,navigateEvidence,extractionView,surveyView,phase,data,error,notice,working,dialog,taskRoute,tasks,task,gapAction,gapRoute,resolution,selectedElement,focusPart,focusType,openType,aiPrompt,copied,refMeasure,referencePreview,reviewKey,round,shapes,disabled,uploadDisabled,canReview,names,navNames,route,hints,activeJob,localJob,aiStage,materialView,runAI,cancelAI,go,load,saved,onUpload,review,openGap,openTask,saveGap,ai,copyPrompt,measurement,previewReference,saveReference,handoff,openElement};
 },
 template:`<section id="source-intake-flow" class="intake-flow if-simple" aria-label="Příprava budovy pro PENB">
 <nav class="if-steps" aria-label="Postup přípravy PENB">
  <button v-for="(label,i) in navNames.slice(0,3)" :key="label" :aria-current="phase===i?'step':undefined" @click="go(i)"><span>{{i+1}}</span>{{label}}</button>
  <button type="button" :disabled="!canOpenActual" :aria-current="phase===actualStep?'step':undefined" @click="go(actualStep)"><span>4</span>{{navNames[actualStep]}}</button>
  <div class="if-penb-control">
   <button type="button" :aria-disabled="!canOpenPenb||undefined" :aria-describedby="penbStepReason?'if-penb-step-reason':undefined" :aria-current="phase===penbStep&&canOpenPenb?'step':undefined" @click="go(penbStep)"><span>5</span>{{navNames[penbStep]}}</button>
   <div v-if="penbStepReason" id="if-penb-step-reason" class="if-penb-tip" role="tooltip">{{penbStepReason}}</div>
  </div>
 </nav>
 <header v-if="phase!==penbStep||canOpenPenb" class="if-heading"><div><small>KROK {{phase+1}} Z {{navNames.length}}</small><h2>{{names[phase]}}</h2><p v-if="hints[phase]">{{hints[phase]}}</p></div></header>
 <p v-if="loading&&phase>0&&data?.revision!==doc.revision" role="status">Kontroluji podklady a připravenost výpočtu PENB.</p>
 <p v-if="error" class="source-warning" role="alert">{{error}}</p><p v-if="notice&&!uploadProgress" class="if-notice" role="status">{{notice}}</p>
 <div v-if="uploadProgress" class="if-upload-progress" :class="{'is-failed':uploadProgress.phase==='failed'}" role="status" aria-live="polite">
  <strong v-if="uploadProgress.phase==='saving'">Připravuji nahrání {{uploadProgress.total}} souborů…</strong>
  <strong v-else-if="uploadProgress.phase==='uploading'">Nahrávám a načítám podklady…</strong>
  <strong v-else-if="uploadProgress.phase==='refreshing'">Všechny soubory jsou uložené. Připravuji jejich přehled…</strong>
  <strong v-else-if="uploadProgress.phase==='failed'">Nahrávání se nedokončilo.</strong>
  <strong v-else>Všech {{uploadProgress.total}} souborů je uložených.</strong>
  <p>Potvrzeně uloženo {{uploadProgress.completed}} z {{uploadProgress.total}} souborů.</p>
  <progress v-if="!['complete','failed'].includes(uploadProgress.phase)" aria-label="Průběh nahrávání podkladů"></progress>
  <small v-if="uploadProgress.filenames.length">Právě načítám: {{uploadProgress.filenames.join(', ')}}</small>
  <p v-if="!['complete','failed'].includes(uploadProgress.phase)">Stránku ponechte otevřenou. U větších výkresů může načtení chvíli trvat.</p>
  <p v-else-if="uploadProgress.phase==='complete'">AI analýza zatím neběží. Pokračujte tlačítkem „{{analysisActionLabel}}“.</p>
  <p v-else>Již uložené soubory zůstávají v seznamu. Znovu vyberte pouze zbývající soubory.</p>
 </div>
 <div v-if="latestJob" class="if-ai-status" :class="{'is-running':!!activeJob,'is-failed':['failed','interrupted'].includes(latestJob.status)}" role="status" aria-live="polite">
  <div class="if-ai-status-heading"><div><small>{{latestJob.kind==='penb-pipeline'?'Výpočet PENB':aiLabels[latestJob.stage]||'Zpracování podkladů'}}</small><strong>{{jobTitle}}</strong></div><button v-if="activeJob?.kind==='intake-agent'" @click="cancelAI" :disabled="working">Zastavit</button></div>
  <template v-if="penbNeedsTechnicalWork">
   <p>Otevřené body najdete v přehledu Připravenost výpočtu PENB.</p>
   <details><summary>Zpráva z posledního běhu</summary><p>{{latestJob.error||latestJob.progress}}</p></details>
  </template>
  <p v-else>{{latestJob.error||latestJob.progress}}</p>
  <p v-if="elapsedTime" role="timer" aria-live="off">Běží už <strong>{{elapsedTime}}</strong></p>
  <p v-if="latestJob.stage==='penb'&&doc.penb?.inputs?.length">Uložené skupiny výpočtového zadání <strong>{{doc.penb.inputs.length}}</strong></p>
  <p v-if="activeBuildingPreparation&&buildingEstimate">{{buildingEstimate}}</p>
  <p v-else-if="activeJob?.stage==='actual'&&actualEstimate">{{actualEstimate}}</p>
  <p v-else-if="activeSupplement&&supplementEstimate">{{supplementEstimate}}</p>
  <p v-else-if="activeJob?.stage==='analysis'&&analysisEstimate">{{analysisEstimate}}</p>
  <progress v-if="activeJob" :aria-label="latestJob.status==='running'?jobTitle:'Čeká na spuštění AI'"></progress>
  <div v-if="originalCounts&&latestJob.stage==='analysis'" class="if-ai-counts"><span>Prověřené strany podkladů: <strong>{{originalCounts.reviewed_pages}} / {{originalCounts.pages}}</strong></span><span>Posouzené oblasti PENB z podkladů: <strong>{{originalCounts.reviewed_requirements}} / {{originalCounts.requirements}}</strong></span></div>
  <div v-if="activeSupplement&&answerCounts?.pages" class="if-ai-counts"><span>Prověřené listy odpovědí: <strong>{{answerCounts.reviewed_pages}} / {{answerCounts.pages}}</strong></span><span>Přezkoumané oblasti doplnění: <strong>{{answerCounts.reviewed_requirements}} / {{answerCounts.requirements}}</strong></span></div>
  <p v-else-if="activeJob&&loading">Načítám průběžně uložené výsledky…</p>
  <small v-if="activeJob&&latestJob.execution==='chat'">{{latestJob.status==='running'?'Úkol zpracovává AI v tomto chatu.':'Zadání čeká na převzetí AI v tomto chatu.'}} Průběh se zde obnovuje z uložených výsledků.</small><small v-else-if="activeJob?.kind==='intake-agent'">Tento běh Codexu probíhá samostatně na pozadí. V tomto chatu se jeho zprávy nezobrazují. Průběh se zde obnovuje automaticky.</small>
  <small v-else-if="!penbNeedsTechnicalWork&&['cancelled','failed','interrupted'].includes(latestJob.status)">AI nyní nepracuje. Již uložené údaje zůstaly zachované; pokračovat můžete novým spuštěním.</small>
 </div>
 <section v-if="phase===0" class="if-main-card">
  <IntakeLocation :doc="doc" :disabled="busy||dirty||working||!!activeJob||questionPending||technologyPending" @pending="locationPending=$event" @saved="saved"/>
  <IntakeTechnologies :doc="doc" :disabled="busy||dirty||working||!!activeJob||questionPending" @pending="technologyPending=$event" @saved="saved"/>
  <label class="if-upload"><span class="if-upload-icon" aria-hidden="true">↥</span><strong>Vyberte podklady budovy</strong><span>Půdorysy, řezy, technické zprávy, fotografie nebo model. Soubory můžete vybrat společně.</span><span class="if-upload-action">Vybrat soubory</span><input type="file" multiple aria-label="Nahrát podklady pro PENB" accept=".pdf,.docx,.txt,.md,.jpg,.jpeg,.png,.webp,.heic,.heif,.ifc,.json,.glb,.obj,.ply" :disabled="uploadDisabled" @change="uploadFiles"></label>
  <div v-if="originals.length" class="if-files"><strong>Nahráno: {{originals.length}} souborů</strong><ul><li v-for="e in originals.slice(0,5)" :key="e.id"><a :href="'/api/projects/'+doc.id+'/assets/'+e.id" target="_blank" rel="noopener">{{e.filename}}</a></li></ul><details v-if="originals.length>5"><summary>Další soubory ({{originals.length-5}})</summary><ul><li v-for="e in originals.slice(5)" :key="e.id">{{e.filename}}</li></ul></details></div>
  <p v-if="originals.length&&!uploadProgress&&!activeJob&&!sourceReady" class="if-upload-summary" role="status"><template v-if="loading">{{originals.length}} souborů je uložených. Připravuji přehled podkladů…</template><template v-else>{{originals.length}} souborů je uložených. AI analýza nyní neběží.</template></p>
  <p class="if-success" v-if="sourceReady">Rozbor podkladů je hotový. Nalezené údaje i vše, co zbývá doplnit, jsou uložené.</p>
  <p v-else-if="!activeJob" class="if-explanation">Codex prověří podklady a všechny požadavky PENB. Chybějící údaje se zobrazí ve formuláři.</p>
  <p v-if="!activeJob&&analysisEstimate" class="if-explanation">{{analysisEstimate}}</p>
  <small class="if-service-note">{{chatPanel?'Panel RE:BUILD je připojený k tomuto chatu.':'Pro zpracování přímo v chatu otevřete RE:BUILD z nabídky panelů v daném chatu Codexu.'}} Podklady zpracuje služba OpenAI.</small>
  <details v-if="data?.audit?.counts.reviewed_requirements" class="if-secondary" @toggle="sourceDetails=$event.target.open"><summary>Podívat se na zjištěné údaje a zdroje</summary><PenbIntakeForm v-if="sourceDetails" :doc="doc" :busy="busy" :dirty="dirty" :running="!!activeJob" @saved="saved"/></details>
 </section>
 <section v-if="phase===2&&(data?.audit?.complete||technicalOpen||data?.has_model)" class="if-main-card">
  <IntakeModel v-if="data?.has_model" :doc="doc" :map-current="mapCurrent" @element="openElement"/>
  <template v-if="data?.audit?.complete">
   <div v-if="!data.has_model&&!activeBuildingPreparation" class="if-empty"><strong>Nechte připravit budovu z podkladů</strong><p>Codex vytvoří pracovní 3D, přiřadí materiály, navrhne zóny a doplní soustavy v jednom běhu.</p></div>
   <p v-if="!activeJob&&buildingEstimate&&(!data.has_model||!canConfirmBuilding)" class="if-explanation">{{buildingEstimate}}</p>
   <div v-if="data.has_model" class="if-model-summary"><span>{{modelCounts.parts}} částí modelu</span><span>{{modelCounts.types}} konstrukčních typů</span><span>{{modelCounts.zones}} prostorů / zón</span></div>
   <label v-if="data.has_model&&!buildingReviewed" class="if-confirm"><input type="checkbox" v-model="checkedBuilding" :disabled="disabled||!canConfirmBuilding"><span>Zkontroloval(a) jsem rozměry a podlaží, jejich návaznost a přiřazené materiály.</span></label>
   <p v-if="data.has_model&&!canConfirmBuilding&&!buildingReviewed" class="if-explanation">Před potvrzením je potřeba připravit přepis podkladů. Použijte přípravu budovy níže.</p>
   <p v-if="buildingReviewed" class="if-success">3D model je schválený.</p>
  </template>
  <section v-if="data?.has_model&&!data.location&&!data.map_context?.context" class="if-map-shading">
   <h3>Mapa ČÚZK</h3><button @click="go(0)">Vybrat polohu budovy na mapě</button>
  </section>
  <details v-else-if="data?.has_model" class="if-secondary" :open="!mapCurrent||undefined" @toggle="mapSettingsOpen=$event.target.open">
   <summary>{{mapCurrent?'Nastavení mapy a stínění':'Usadit 3D model do mapy ČÚZK'}}</summary>
   <SiteContext v-if="!mapCurrent||mapSettingsOpen" :doc="doc" :jobs="jobs" :busy="disabled" embedded @mutate="updateContext" @view="$emit('view',$event)"/>
  </details>
  <section v-if="technicalOpen" aria-label="Kontrola výkresů a modelu">
   <nav class="if-detail-tabs" aria-label="Podrobnosti budovy"><button v-for="(label,key) in {drawings:'Výkresy',links:'Návaznosti',materials:'Materiály',systems:'Zóny a soustavy'}" :aria-pressed="technicalTab===key" @click="technicalTab=key">{{label}}</button></nav>
   <DrawingWorkspace v-if="['drawings','links'].includes(technicalTab)" :key="technicalTab" :embedded="true" :active-step="technicalTab==='links'?3:2" :initial-step="technicalTab==='links'?'wall-links':'extraction'" :initial-drawing="initialDrawing" :doc="doc" :busy="busy" :dirty="dirty" @saved="saved" @navigate="drawingNavigate" @selection="selectedElement=$event" @agent="startAI('analysis')" @view="$emit('view',$event)"/>
   <DataCollection v-if="technicalTab==='materials'&&data?.has_model" mode="types" :compact="true" :key="focusType||focusPart||'materials'" :initial-type="focusType" :initial-part="focusPart" :doc="doc" :dirty="dirty" :busy="busy" @saved="saved" @upload="onUpload"/>
   <DrawingWorkspace v-if="technicalTab==='materials'&&!data?.has_model" :embedded="true" :active-step="4" :doc="doc" :busy="busy" :dirty="dirty" @saved="saved" @selection="selectedElement=$event"/>
   <PenbIntakeForm v-if="technicalTab==='systems'" :doc="doc" :busy="busy" :dirty="dirty" :running="!!activeJob" @saved="saved"/>
   <p v-if="!activeJob&&buildingEstimate&&data?.audit?.complete&&data.has_model&&canConfirmBuilding" class="if-explanation">{{buildingEstimate}}</p>
   <div class="if-detail-actions"><button v-if="round&&!round.current" :disabled="disabled||!canReview" @click="review">Potvrdit tuto část kontroly</button><button @click="openGap" :disabled="disabled">Zapsat nejasnost</button><button :disabled="disabled||!data?.audit?.complete" @click="startAI('building')">Znovu připravit budovu</button><button @click="technicalOpen=false">Zavřít podrobnosti</button></div>
  </section>
 </section>
 <section v-if="phase===1" class="if-main-card"><IntakeQuestions :doc="doc" :busy="busy" :dirty="dirty" :running="!!activeJob" @pending="questionPending=$event" @saved="saved"/>
  <label class="if-upload-action"><input class="if-inline-upload-input" type="file" multiple aria-label="Přidat doplňující podklad" accept=".pdf,.docx,.txt,.md,.jpg,.jpeg,.png,.webp,.heic,.heif" :disabled="uploadDisabled" @change="uploadFiles">Přidat doplňující podklad</label>
  <details class="if-secondary"><summary>Nalezené údaje a úplný registr</summary><PenbIntakeForm :doc="doc" :busy="busy" :dirty="dirty" :running="!!activeJob" @saved="saved"/></details>
  <p v-if="!activeJob&&supplementEstimate" class="if-explanation">{{supplementEstimate}}</p>
  <details class="if-secondary" @toggle="surveyExtras=$event.target.open"><summary>Obhlídka, fotografie a měření</summary><template v-if="surveyExtras"><nav class="if-detail-tabs" aria-label="Podklady z obhlídky"><button @click="surveyView='tasks'">Úkoly na místě</button><button @click="surveyView='photos'">Fotografie</button></nav><PhotoEvidence v-if="surveyView==='photos'" :doc="doc" :busy="busy" :dirty="dirty" @saved="saved"/><template v-else><div class="if-site-tools"><button @click="measurement">Zapsat referenční rozměr</button><button @click="dialog='visit'">Zapsat prohlídku</button></div><div class="if-task-list"><button v-for="t in data?.tasks.filter(t=>t.route==='site'&&t.status!=='resolved')" :key="t.id" @click="openTask(t)"><strong>{{t.action}}</strong><small>{{t.context?.host_labels.join(' / ')||'Celá budova'}}</small><span>Otevřít →</span></button></div></template></template></details>
 </section>
 <section v-if="phase===actualStep&&canOpenActual" class="if-main-card">
  <template v-if="!showActualModel">
   <p>Nahrajte fotografie budovy. Konkrétní rozdíl můžete označit na fotce a přiřadit k prvku v modelu.</p>
   <PhotoEvidence :doc="doc" :busy="busy||!!activeJob" :dirty="dirty" actual @pending="photoBusy=$event" @saved="saved($event,false)"/>
   <p v-if="actualEstimate&&!activeJob&&!actualReview?.completed" class="if-explanation">{{actualEstimate}}</p>
  </template>
  <template v-else>
   <h3>3D model po zapracování fotografií</h3>
   <IntakeModel :key="actualReview.review.job_id" :doc="doc" :map-current="mapCurrent"/>
   <p v-if="actualReview.approved" class="if-success">Model po zapracování fotografií je schválený.</p>
   <p v-else>Schválením potvrdíte zobrazený model, jeho rozměry, návaznosti a materiály.</p>
   <details class="if-secondary"><summary>Výsledky kontroly fotografií</summary>
    <ul><li v-for="item in actualReview.review.photos" :key="item.asset_id"><strong>{{actualReview.photos.find(p=>p.id===item.asset_id)?.filename}}</strong><p>{{item.observation}}</p></li></ul>
   </details>
   <details v-if="actualReview.estimates.length" class="if-secondary"><summary>Pracovní odhady AI ({{actualReview.estimates.length}})</summary>
    <ul><li v-for="estimate in actualReview.estimates" :key="estimate.id"><strong>{{estimate.label}} · {{estimate.part}}</strong><p>{{estimate.display_value||estimate.value}} {{estimate.display_value||estimate.unit==='1'?'':estimate.unit}}</p><small>{{estimate.note}}</small></li></ul>
   </details>
   <button type="button" class="quiet" :disabled="disabled" @click="editActualPhotos=true">Zpět k fotografiím</button>
  </template>
 </section>
 <section v-if="phase>=1&&phase<penbStep&&calculation&&calculation.status!=='audit_pending'" class="if-main-card" aria-labelledby="if-calculation-readiness">
  <h3 id="if-calculation-readiness">Připravenost výpočtu PENB</h3>
  <p v-if="calculation.ready">Výpočtové zadání prošlo kontrolou pro aktuální projekt.</p>
  <template v-else>
   <p v-if="calculation.missing_count">Výpočtové zadání má {{calculation.missing_count}} otevřených položek. Tady jsou vidět i práce na modelu, přiřazení soustav a omezení aplikace.</p>
   <details v-if="calculation.blockers.length">
    <summary>Co brání spuštění výpočtu</summary>
    <ul><li v-for="item in calculation.blockers" :key="item.id+item.reason">{{item.reason}}</li></ul>
   </details>
   <details v-if="calculation.groups.length">
    <summary>Otevřené vstupy podle oblasti</summary>
    <details v-for="group in calculation.groups" :key="group.id">
     <summary>{{group.label}} · {{group.items.length}}</summary>
     <ul><li v-for="item in group.items" :key="item.path">{{item.reason}}</li></ul>
    </details>
   </details>
   <div v-if="phase>=2&&canPreparePenb" class="if-detail-actions">
    <button type="button" :disabled="disabled||!aiAvailable" @click="startAI('penb')">Připravit výpočtové zadání</button>
   </div>
  </template>
  <section v-if="workingZones" class="if-secondary" aria-labelledby="if-working-zones">
   <h3 id="if-working-zones">Výpočtové zóny pod střechou</h3>
   <template v-if="workingZones.status==='prepared'">
    <p>Pracovní návrh obsahuje {{workingZones.zone_count}} uzavřených prostorů s přiřazenými otvory. AI může mezitím pokračovat v přípravě ostatních výpočtových vstupů.</p>
    <ul><li v-for="opening in workingZones.openings" :key="opening.id">{{opening.id}} → {{opening.zone}}</li></ul>
    <details><summary>Zobrazit vyznačené otvory v půdorysech</summary>
     <figure v-for="floor in workingZones.floors" :key="floor.asset_id" class="iq-inline-plan">
      <figcaption><strong>{{floor.story}}. NP · {{floor.filename}} · strana {{floor.page}}</strong></figcaption>
      <div class="iq-reference-sheet">
       <img :src="'/api/projects/'+doc.id+'/assets/'+floor.asset_id+'/preview?page='+floor.page" :alt="'Půdorys '+floor.story+'. NP'" loading="lazy">
       <span v-for="mark in floor.marks" :key="mark.code" class="iq-reference-mark" :style="{left:(mark.x*100)+'%',top:(mark.y*100)+'%'}"><b>{{mark.code}}</b></span>
      </div>
     </figure>
    </details>
    <details><summary>Co ověřit před výpočtem</summary><ul><li v-for="item in workingZones.uncertainties" :key="item">{{item}}</li></ul></details>
    <div class="if-detail-actions"><a :href="workingZones.download_url">Stáhnout pracovní zóny a kontrolu otvorů</a></div>
   </template>
   <template v-else>
    <p>RE:BUILD použije uložené půdorysy a zkontroluje přiřazení otvorů ve štítu.</p>
    <div class="if-detail-actions"><button type="button" :disabled="disabled" @click="prepareWorkingZones">Připravit pracovní tepelné zóny</button></div>
   </template>
  </section>
  <details v-if="data?.technical_followups?.length" class="if-secondary">
   <summary>Konkrétní kroky k dokončení výpočtu</summary>
   <ul>
    <li v-for="item in data.technical_followups" :key="item.id">
     <button type="button" class="quiet" @click="openTask(item)">{{item.action}}</button>
    </li>
   </ul>
  </details>
 </section>
 <section v-if="phase===penbStep&&canOpenPenb" class="if-main-card">
  <h3>Výpočet PENB</h3>
  <p v-if="canGeneratePenb&&!activeJob&&!penbResultUrl">Vstupy, model a výpočtová konfigurace prošly kontrolou pro tuto revizi.</p>
  <a v-if="penbResultUrl" class="if-result-link" :href="penbResultUrl" target="_blank">Otevřít nepodepsaný PENB ↗</a>
  <details class="if-secondary"><summary>Předávací balíček a výpočet</summary><div class="if-detail-actions"><button :disabled="disabled||!data?.ready_for_handoff" @click="handoff">Uložit předávací balíček</button><a :href="'/api/projects/'+doc.id+'/intake-flow/handoff'">Stáhnout všechny podklady</a><a :href="'/?project='+doc.id+'&view=penb'">Otevřít výpočty a výsledky</a></div></details>
 </section>
 <details v-if="data&&!aiAvailable&&phase<penbStep&&phase!==actualStep" class="if-secondary"><summary>Použít připojeného asistenta</summary><p>Lokální Codex není dostupný. Zadání lze předat připojenému asistentovi.</p><button @click="ai(phase===0||phase===1?'analysis':'building')">Zobrazit zadání</button></details>
 <footer class="if-footer if-main-footer">
  <button v-if="phase>0" @click="go(phase-1)">← Zpět</button>
  <template v-if="phase===0">
   <button v-if="sourceReady" class="primary" @click="go(1)">Doplnit chybějící údaje →</button>
   <button v-else class="primary" :disabled="disabled||!originals.length||!aiAvailable" @click="startAI('analysis')">{{analysisActionLabel}}</button>
  </template>
  <template v-else-if="phase===1&&originals.length&&data?.audit?.status!=='not_started'">
   <button v-if="data?.answer_work?.ready||!data?.audit?.complete||activeSupplement" class="primary" :disabled="disabled||!aiAvailable" @click="startAI('analysis')">Zpracovat doplněné informace</button>
   <button v-else class="primary" @click="go(2)">Pokračovat ke kontrole budovy →</button>
  </template>
  <template v-else-if="phase===2">
   <template v-if="data?.audit?.complete">
    <button v-if="!data.has_model||!data.counts.features" class="primary" :disabled="disabled||!aiAvailable" @click="startAI('building')">Připravit budovu z podkladů</button>
    <button v-else-if="!buildingReviewed" class="primary" :disabled="disabled||!canConfirmBuilding||!checkedBuilding" @click="reviewBuilding">Schválit 3D model</button>
   </template>
   <button class="primary" :disabled="!canOpenActual" @click="go(actualStep)">Pokračovat k reálnému stavu →</button>
  </template>
  <template v-else-if="phase===actualStep&&canOpenActual">
   <button v-if="actualReview?.photo_count&&!actualReview.completed" class="primary" :disabled="disabled||photoBusy||!aiAvailable" @click="startAI('actual')">Zapracovat fotografie do 3D modelu</button>
   <button v-else-if="actualReview?.completed&&editActualPhotos" class="primary" :disabled="photoBusy" @click="editActualPhotos=false">Zobrazit zpracovaný 3D model</button>
   <button v-else-if="showActualModel&&!actualReview.approved" class="primary" :disabled="disabled" @click="approveActual">Schválit upravený 3D model</button>
   <button v-else-if="!actualReview?.photo_count&&!buildingReviewed" class="primary" @click="go(2)">Zkontrolovat a schválit 3D model</button>
   <div v-else class="if-penb-control">
    <button type="button" class="primary" :aria-disabled="!canOpenPenb||undefined" :aria-describedby="penbStepReason?'if-penb-action-reason':undefined" @click="go(penbStep)">{{actualReview?.photo_count?'Přejít na PENB':'Pokračovat bez fotografií'}}</button>
    <div v-if="penbStepReason" id="if-penb-action-reason" class="if-penb-tip" role="tooltip">{{penbStepReason}}</div>
   </div>
  </template>
  <button v-else-if="phase===penbStep&&canOpenPenb&&!penbResultUrl" class="primary" :disabled="disabled||!canGeneratePenb" @click="generatePenb">Vygenerovat PENB</button>
 </footer>
 <div v-if="dialog" class="if-dialog-backdrop" @click.self="dialog=''"><section class="if-dialog" role="dialog" aria-modal="true" :aria-label="dialog==='task'?'Úkol k doplnění':dialog==='reference'?'Referenční měření':dialog==='visit'?'Záznam prohlídky':dialog==='ai'?'Zadání pro AI':'Nová nejasnost'"><button class="if-dialog-close" @click="dialog=''">Zavřít ×</button>
 <template v-if="dialog==='task'&&task"><h3>{{task.action}}</h3><AssignmentContext :context="task.context" :title="task.context?.host_labels.join(' / ')" :shapes="shapes"/><p>{{task.reason}}</p><details v-if="task.items.length"><summary>Konkrétní místa · {{task.items.length}}</summary><div v-for="(item,i) in task.items" :key="i" class="if-task-place"><span>{{item.label}}</span><a v-if="item.context?.source_url" :href="item.context.source_url">Ukázat ve výkresu ↗</a><a v-if="item.type_id" href="#" @click.prevent="openType(item.type_id)">Vlastnosti</a></div></details><label>Co bylo zjištěno<textarea aria-label="Výsledek konkrétního úkolu" v-model="resolution" rows="3"></textarea></label><button class="primary" :disabled="disabled||resolution.trim().length<10" @click="saveGap(true)">Označit jako doplněné</button></template>
 <form v-else-if="dialog==='gap'" @submit.prevent="saveGap(false)"><h3>Co zbývá zjistit?</h3><label>Konkrétní úkol<textarea aria-label="Konkrétní chybějící informace" v-model="gapAction" rows="3" placeholder="Např. změřit světlou výšku sálu u vybraného okna" required minlength="8"></textarea></label><label>Kde doplnit<select aria-label="Kde zjistit údaj" v-model="gapRoute"><option value="site">Na obhlídce</option><option value="documents">V dokumentaci</option><option value="specialist">Posouzení specialisty</option></select></label><button class="primary" :disabled="disabled">Přidat do seznamu</button></form>
 <template v-else-if="dialog==='reference'"><h3>Referenční rozměr</h3><form @submit.prevent="previewReference"><label>Prvek ve výkresu<select aria-label="Referenční okno" v-model="refMeasure.feature_id"><option v-for="f in data.reference_candidates" :value="f.id">{{f.label}}</option></select></label><div class="dw-form-grid"><label>Změřená šířka · mm<input aria-label="Referenční šířka mm" type="number" min="1" required v-model="refMeasure.length_mm"></label><label>Datum<input aria-label="Datum referenčního měření" type="date" required v-model="refMeasure.measured_on"></label></div><label>Kdo změřil<input aria-label="Autor referenčního měření" v-model="refMeasure.author" required></label><label>Které hrany byly změřené<textarea aria-label="Popis referenčního měření" v-model="refMeasure.note" rows="2" placeholder="Např. vzdálenost mezi levým a pravým ostěním" required minlength="10"></textarea></label><button :disabled="disabled">Porovnat s výkresem</button></form><div v-if="referencePreview" class="if-notice"><p v-if="referencePreview.priority!=='reference_measurement'">Přednost má {{referencePreview.priority==='printed_scale'?'měřítko výkresu':'převzatá kóta'}}. Změřený rozměr slouží ke kontrole.</p><p v-else>Referenční měřítko: {{referencePreview.derived_m_per_unit.toFixed(6)}} m / jednotku výkresu.</p><p v-if="referencePreview.existing_length_m!=null">Ve výkresu {{Math.round(referencePreview.existing_length_m*1000)}} mm · rozdíl {{Math.round(referencePreview.difference_m*1000)}} mm.</p><p>{{referencePreview.next_action}}</p><button class="primary" :disabled="disabled" @click="saveReference">Uložit naměřený rozměr</button></div></template>
 <DataCollection v-else-if="dialog==='visit'" mode="visit" :compact="true" :doc="doc" :dirty="dirty" :busy="busy" @saved="saved" @upload="onUpload"/>
 <template v-else-if="dialog==='ai'"><h3>{{aiLabels[aiStage]}}</h3><p>{{aiStage==='analysis'?'Codex projde všechny listy a všechny body PENB. Průchod skončí až po uložení úplného přehledu zjištění a mezer.':'Codex naváže na trvalý registr údajů, jejich zdroje a aktuální stav modelu.'}}</p><button class="primary" :disabled="disabled||!!activeJob||!aiAvailable" @click="runAI">{{chatPanel?'Spustit v tomto chatu':'Spustit na pozadí'}}</button><small> Potřebné podklady tohoto projektu se předají službě OpenAI. Lidské kontroly zůstanou na vás.</small><details><summary>Použít připojeného asistenta</summary><textarea aria-label="Zadání analýzy pro AI" :value="aiPrompt" rows="5" readonly></textarea><button @click="copyPrompt(aiPrompt)">{{copied?'Zkopírováno':'Zkopírovat zadání'}}</button></details></template>
 </section></div></section>`
};
