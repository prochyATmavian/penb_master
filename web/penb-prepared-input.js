import {reactive,computed,watch,onUnmounted} from 'vue';

export const PREPARED_INPUT_SCHEMA='rebuild.penb.prepared-inputs/v1';
export const PREPARED_INPUT_MAX_BYTES=40*1024*1024;
// Canonical evidence groups from backend.penb.INPUTS; these are not vendor fields.
export const PENB_INPUT_GROUPS={
 identity:'Identita a rozsah',purpose:'Účel a stav',geometry:'Geometrie',reference_area:'Vztažná plocha',
 zones:'Zóny',opaque:'Neprůsvitné konstrukce',openings:'Výplně',bridges:'Tepelné vazby',
 boundaries:'Zemina a sousední prostory',shading:'Stínění',climate:'Normové klima',profiles:'Profily užívání',
 heating:'Vytápění',cooling:'Chlazení',ventilation:'Větrání',humidity:'Úprava vlhkosti',
 dhw:'Teplá voda',lighting:'Osvětlení',renewables:'OZE',alternatives:'Alternativy a opatření'
};
const ACCEPTED=new Set(['documented','derived','normative']);
const STATUSES=new Set([...ACCEPTED,'unknown','conflict','not_applicable']);
const BASES=new Set(['document','survey','user','norm','calculation','unknown']);
const AVAILABILITY=new Set(['available','unknown','unavailable']);
const ROOT_KEYS=new Set(['schema_version','project_id','revision','inputs','pipeline_request']);
const INPUT_KEYS=new Set(['key','status','value','basis','source_refs','source_note','uncertainty','next_action','availability']);
const PIPELINE_KEYS=new Set(['legal_scope','measures_package','cooling_profiles','before_state']);
const isObject=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const clone=v=>JSON.parse(JSON.stringify(v));
function fail(message){throw Error(message);}
function keysOnly(value,allowed,path){if(!isObject(value))fail(`${path} musí být objekt.`);for(const key of Object.keys(value))if(!allowed.has(key))fail(`Neznámé pole ${path}.${key}.`);}
function text(value,path,min=1,max=6000){if(typeof value!=='string'||value.trim().length<min||value.length>max)fail(`${path} nemá požadovaný text.`);return value;}
function integer(value,path,min=0,max=Number.MAX_SAFE_INTEGER){if(!Number.isSafeInteger(value)||value<min||value>max)fail(`${path} musí být celé číslo v platném rozsahu.`);return value;}
function jsonData(value,seen=new Set(),depth=0){
 if(depth>128)fail('JSON je příliš hluboce vnořený.');
 if(value===null||typeof value==='string'||typeof value==='boolean')return;
 if(typeof value==='number'){if(!Number.isFinite(value))fail('Vstupy musí obsahovat pouze konečná čísla.');return;}
 if(typeof value!=='object'||(!Array.isArray(value)&&![Object.prototype,null].includes(Object.getPrototypeOf(value))))fail('Vstupy musí obsahovat pouze hodnoty JSON.');
 if(seen.has(value))fail('Vstupy JSON nesmějí být cyklické.');seen.add(value);for(const x of Object.values(value))jsonData(x,seen,depth+1);seen.delete(value);
}
function canonical(value){if(Array.isArray(value))return '['+value.map(canonical).join(',')+']';if(isObject(value))return '{'+Object.keys(value).sort().map(k=>JSON.stringify(k)+':'+canonical(value[k])).join(',')+'}';return JSON.stringify(value);}
function normalizedRecord(item){return {key:item.key,status:item.status,value:item.value??null,basis:item.basis??'unknown',source_refs:(item.source_refs??[]).map(r=>({asset_id:r.asset_id,page:r.page??1})),source_note:item.source_note??'',uncertainty:item.uncertainty,next_action:item.next_action,availability:item.availability??'unknown'};}
const hasActive=row=>isObject(row?.value?.pipeline_systems)&&Object.keys(row.value.pipeline_systems).length>0;
function activePreparationInputs(doc,inputs){
 const pending=new Map(inputs.map(row=>[row.key,row]));
 for(const row of doc.penb?.inputs||[])if(!pending.has(row.key)&&hasActive(row))pending.set(row.key,row);
 return [...pending.values()];
}
function withoutOriginBindings(row){
 const copy=clone(normalizedRecord(row));
 for(const family of ['ahu','chp'])for(const profile of Object.values(copy.value?.pipeline_systems?.[family]||{})){
  for(const key of ['physical_input_sha256','services_sha256']){
   if(typeof profile?.[key]!=='string'||!(/^[0-9a-f]{64}$/).test(profile[key]))fail('Příprava soustavy neobsahuje platné vazby na výpočetní vstupy.');
   delete profile[key];
  }
 }
 return copy;
}
function checkedActivePreparation(response,doc,expected){
 if(response?.project_id!==doc.id||response.expected_revision!==doc.revision||response.expected_stored_revision!==doc.revision+1||response.project_saved!==false||response.annual_calculation_performed!==false||response.numeric_equipment_schedules_and_source_operands_unchanged!==true||response.can_issue!==false)fail('Server nepotvrdil přípravu soustav pro jedinou následující revizi.');
 const cfg=response.configuration;
 if(cfg?.revision!==doc.revision||cfg.engine!=='custom'||cfg.goal_enabled!==true||!Array.isArray(cfg.inputs))fail('Příprava soustav nevrátila zdrojové zadání našeho výpočtu.');
 const wanted=new Map(expected.map(row=>[row.key,row])),received=new Map(cfg.inputs.map(row=>[row.key,row]));
 if(cfg.inputs.length!==received.size||wanted.size!==received.size)fail('Příprava soustav změnila seznam zdrojových skupin.');
 for(const [key,row] of wanted)if(!received.has(key)||canonical(withoutOriginBindings(row))!==canonical(withoutOriginBindings(received.get(key))))fail('Příprava soustav změnila doložené parametry nebo zdroje skupiny '+key+'.');
 return clone(cfg);
}

/** Strict JSON: duplicate keys and nonfinite numbers are not source operands. */
export function parsePreparedInput(input){
 if(typeof input!=='string')fail('Připravené zadání musí být text JSON.');
 if(new TextEncoder().encode(input).byteLength>PREPARED_INPUT_MAX_BYTES)fail('Připravené zadání přesahuje 40 MiB.');
 const source=input.charCodeAt(0)===0xfeff?input.slice(1):input;let at=0;
 const whitespace=()=>{while(at<source.length&&/[\t\n\r ]/.test(source[at]))at++;};
 function string(){const start=at++;while(at<source.length){const c=source[at++];if(c==='"'){try{return JSON.parse(source.slice(start,at));}catch{fail('Neplatný textový řetězec JSON.');}}if(c==='\\')at++;}fail('Neukončený textový řetězec JSON.');}
 function value(depth){
  if(depth>128)fail('JSON je příliš hluboce vnořený.');whitespace();const c=source[at];
  if(c==='"')return string();
  if(c==='{'){
   at++;const out=Object.create(null),seen=new Set();whitespace();if(source[at]==='}'){at++;return out;}
   while(at<source.length){whitespace();if(source[at]!=='"')fail('Objekt JSON musí mít textové klíče.');const key=string();if(seen.has(key))fail(`Duplicitní klíč JSON: ${key}.`);seen.add(key);whitespace();if(source[at++]!==':')fail('V objektu JSON chybí dvojtečka.');out[key]=value(depth+1);whitespace();const next=source[at++];if(next==='}')return out;if(next!==',')fail('Neplatné oddělení položek objektu JSON.');}fail('Neukončený objekt JSON.');
  }
  if(c==='['){at++;const out=[];whitespace();if(source[at]===']'){at++;return out;}while(at<source.length){out.push(value(depth+1));whitespace();const next=source[at++];if(next===']')return out;if(next!==',')fail('Neplatné oddělení položek pole JSON.');}fail('Neukončené pole JSON.');}
  for(const [token,result] of [['true',true],['false',false],['null',null]])if(source.startsWith(token,at)){at+=token.length;return result;}
  const match=source.slice(at).match(/^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/);if(!match)fail('Neplatná hodnota JSON.');at+=match[0].length;const n=Number(match[0]);if(!Number.isFinite(n))fail('JSON obsahuje nečíselnou nebo nekonečnou hodnotu.');return n;
 }
 const result=value(0);whitespace();if(at!==source.length)fail('Za koncem JSON jsou další znaky.');return result;
}

function actualZones(doc){return Array.isArray(doc?.thermal_zones)&&doc.thermal_zones.length?doc.thermal_zones:Array.isArray(doc?.rooms)?doc.rooms:[];}
function stamp(doc){return JSON.stringify({id:doc?.id,revision:doc?.revision,zones:actualZones(doc),sources:(doc?.evidence||[]).map(e=>({id:e.id,sha256:e.sha256,generated:e.generated,pages:e.pages}))});}
function currentDocument(doc,dirty){
 if(dirty)fail('Nejprve uložte změny modelu; připravený soubor pak musí odpovídat nové revizi.');
 text(doc?.id,'Projekt');integer(doc?.revision,'Revize projektu');
}

/** Client preflight; backend remains authoritative for typed and normative checks. */
export function validatePreparedInput(data,doc,{dirty=false}={}){
 currentDocument(doc,dirty);jsonData(data);keysOnly(data,ROOT_KEYS,'zadání');
 if(data.schema_version!==PREPARED_INPUT_SCHEMA)fail(`Použijte vlastní formát ${PREPARED_INPUT_SCHEMA}; zadání pro externí program sem nepatří.`);
 if(data.project_id!==doc.id)fail('Připravené zadání patří jinému projektu.');
 integer(data.revision,'Revize zadání');if(data.revision!==doc.revision)fail('Připravené zadání patří jiné revizi modelu.');
 if(!Array.isArray(data.inputs)||!data.inputs.length||data.inputs.length>30)fail('Zadání musí obsahovat 1 až 30 zdrojových skupin PENB.');
 const assets=new Map((doc.evidence||[]).filter(e=>!e.generated).map(e=>[e.id,e]));
 const zones=new Set(actualZones(doc).map(z=>z.id));
 const openingIds=new Set(actualZones(doc).flatMap(z=>(z.openings||[]).map(o=>o.id)));
 const seen=new Set(),groups=[];
 for(const item of data.inputs){
  keysOnly(item,INPUT_KEYS,'vstup');if(!Object.hasOwn(PENB_INPUT_GROUPS,item.key))fail('Neznámá skupina vstupu PENB.');
  if(seen.has(item.key))fail(`Duplicitní skupina PENB: ${item.key}.`);seen.add(item.key);
  if(!STATUSES.has(item.status))fail(`Neplatný stav skupiny ${item.key}.`);
  const basis=item.basis??'unknown',refs=item.source_refs??[],note=item.source_note??'';
  if(!BASES.has(basis))fail(`Neplatný původ skupiny ${item.key}.`);
  if(!AVAILABILITY.has(item.availability??'unknown'))fail(`Neplatná dostupnost skupiny ${item.key}.`);
  text(item.uncertainty,`${item.key}.uncertainty`,5,4000);text(item.next_action,`${item.key}.next_action`,5,4000);
  if(typeof note!=='string'||note.length>6000)fail(`Neplatná zdrojová poznámka ${item.key}.`);
  if(!Array.isArray(refs)||refs.length>100)fail(`Neplatné odkazy na zdroje ${item.key}.`);
  for(const ref of refs){
   keysOnly(ref,new Set(['asset_id','page']),`${item.key}.source_refs`);text(ref.asset_id,'ID zdroje',1,100);
   const asset=assets.get(ref.asset_id);if(!asset)fail(`Zdroj ${ref.asset_id} není původním podkladem této budovy.`);
   integer(ref.page??1,'Strana zdroje',1,10000);if((ref.page??1)>(asset.pages||1))fail(`Odkaz na neexistující stranu zdroje ${ref.asset_id}.`);
  }
  if(ACCEPTED.has(item.status)){
   if(!isObject(item.value)||basis==='unknown')fail(`Použitelná skupina ${item.key} vyžaduje objekt hodnot a původ.`);
   if(!refs.length&&note.trim().length<10)fail(`Použitelná skupina ${item.key} nemá zdroj ani konkrétní zdůvodnění.`);
   if(item.status==='normative'&&basis!=='norm')fail('Normová hodnota musí mít normový podklad.');
   if(Object.hasOwn(item.value,'calculation')&&!isObject(item.value.calculation))fail(`${item.key}.calculation musí být objekt.`);
   if(item.value.calculation?.zones!==undefined){
    if(!isObject(item.value.calculation.zones)||Object.keys(item.value.calculation.zones).some(id=>!zones.has(id)))fail('Výpočtové zadání odkazuje na neexistující zónu modelu.');
   }
   if(item.key==='zones'){
    if(!Array.isArray(item.value.assignments))fail('Zóny vyžadují seznam assignments.');
    for(const entry of item.value.assignments)if(!isObject(entry)||!zones.has(entry.zone_id))fail('Zadání odkazuje na neexistující zónu modelu.');
   }
   if(item.key==='opaque'){
    if(!Array.isArray(item.value.constructions))fail('Konstrukce vyžadují seznam constructions.');
    for(const entry of item.value.constructions)if(!isObject(entry)||!Array.isArray(entry.zone_ids)||entry.zone_ids.some(id=>!zones.has(id)))fail('Konstrukce odkazuje na neexistující zónu.');
   }
   if(item.key==='openings'){
    if(!Array.isArray(item.value.types))fail('Výplně vyžadují seznam types.');
    for(const entry of item.value.types)if(!isObject(entry)||!Array.isArray(entry.opening_ids)||entry.opening_ids.some(id=>!openingIds.has(id)))fail('Výplň odkazuje na neexistující otvor modelu.');
   }
  }
  if(item.status==='unknown'&&item.value!=null)fail('Neznámá hodnota musí zůstat null.');
  if(item.status==='not_applicable'&&note.trim().length<10)fail('Nepoužitá oblast vyžaduje konkrétní zdůvodnění.');
  groups.push({key:item.key,label:PENB_INPUT_GROUPS[item.key],status:item.status,sourceCount:refs.length});
 }
 if(data.pipeline_request!==undefined){
  keysOnly(data.pipeline_request,PIPELINE_KEYS,'pipeline_request');
  if(!isObject(data.pipeline_request.legal_scope))fail('pipeline_request musí obsahovat právní zadání legal_scope.');
  if(data.pipeline_request.legal_scope.building_id!==doc.id)fail('Právní zadání patří jiné budově.');
 }
 return {prepared:clone(data),summary:{project_id:doc.id,revision:doc.revision,groups,groupCount:groups.length,totalGroups:Object.keys(PENB_INPUT_GROUPS).length,
   sourceCount:new Set(data.inputs.flatMap(x=>(x.source_refs||[]).map(r=>r.asset_id))).size,zoneCount:zones.size,pipelineSupplied:data.pipeline_request!==undefined},stamp:stamp(doc)};
}

async function post(fetcher,url,payload){
 const response=await fetcher(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
 let data;try{data=await response.json();}catch{fail('Server nevrátil čitelnou odpověď.');}
 if(!response.ok)fail(typeof data?.detail==='string'?data.detail:'Požadavek PENB byl odmítnut serverem.');return data;
}

/** Controller shared by Vue and tests: file selection never sends a request. */
export function createPreparedInputSession({getDoc,isDirty=()=>false,fetcher=(...args)=>fetch(...args),emitChanged=()=>{},emitStarted=()=>{},state={}}){
 let prepared=null,boundStamp=null,request=null,previewRequest=null,acceptedPreview=null,token=0,disposed=false;
 Object.assign(state,{filename:'',summary:null,phase:'empty',busy:false,error:'',notice:'',savedRevision:null,preview:null,job:null});
 function check(){if(disposed)fail('Příjem byl ukončen.');const doc=getDoc();currentDocument(doc,isDirty());if(!prepared||stamp(doc)!==boundStamp)fail('Projekt nebo jeho podklady se změnily; načtěte aktuální připravené zadání znovu.');return doc;}
 function invalidate(message='Projekt nebo revize se změnily; načtěte odpovídající připravené zadání.'){
  token++;prepared=null;boundStamp=null;request=null;previewRequest=null;acceptedPreview=null;Object.assign(state,{phase:'stale',busy:false,error:message,preview:null,job:null,savedRevision:null});
 }
 function sync(){if(prepared&&(isDirty()||stamp(getDoc())!==boundStamp))invalidate();}
 function clear(){token++;prepared=null;boundStamp=null;request=null;previewRequest=null;acceptedPreview=null;Object.assign(state,{filename:'',summary:null,phase:'empty',busy:false,error:'',notice:'',savedRevision:null,preview:null,job:null});}
 function loadText(input,filename='připravené-zadání.json'){
  if(state.busy)fail('Nejprve vyčkejte na dokončení aktuálního požadavku.');
  clear();let validated;try{validated=validatePreparedInput(parsePreparedInput(input),getDoc(),{dirty:isDirty()});}catch(e){state.error=e.message;throw e;}token++;
  prepared=validated.prepared;boundStamp=validated.stamp;request=prepared.pipeline_request?clone(prepared.pipeline_request):null;previewRequest=null;
  Object.assign(state,{filename,summary:validated.summary,phase:'review',busy:false,error:'',notice:'Soubor je pouze načtený; údaje se uloží až tlačítkem níže.',savedRevision:null,preview:null,job:null});
  return clone(validated.summary);
 }
 async function perform(fn){if(state.busy)fail('Probíhá jiný požadavek.');state.busy=true;state.error='';const t=token;try{return await fn(t);}catch(e){if(t===token)state.error=e.message;throw e;}finally{if(t===token)state.busy=false;}}
 function assertCurrent(t,initialStamp){if(disposed||t!==token||stamp(getDoc())!==initialStamp||isDirty())fail('Během požadavku se změnil projekt nebo revize; odpověď se nepřevezme.');}
 async function save(){return perform(async t=>{
  const doc=check();if(state.phase!=='review')fail('Před uložením načtěte a prohlédněte připravený soubor.');const before=boundStamp;
  let payload={revision:doc.revision,engine:'custom',goal_enabled:true,inputs:clone(prepared.inputs)},expectedStoredRevision=null;
  const purpose=payload.inputs.find(item=>item.key==='purpose'&&ACCEPTED.has(item.status));
  if(request&&purpose?.value)purpose.value.pipeline_request=clone(request);
  const activeInputs=activePreparationInputs(doc,payload.inputs);
  if(activeInputs.some(hasActive)){
   if(!request?.legal_scope)fail('Pro uložení aktivních soustav doplňte doložené pipeline_request.legal_scope; agent je připraví podle účelu PENB.');
   const bound=await post(fetcher,`/api/projects/${encodeURIComponent(doc.id)}/penb/pipeline/prepare-active-inputs`,{revision:doc.revision,inputs:payload.inputs,legal_scope:clone(request.legal_scope)});assertCurrent(t,before);
   payload=checkedActivePreparation(bound,doc,activeInputs);expectedStoredRevision=bound.expected_stored_revision;
  }
  const saved=await post(fetcher,`/api/projects/${encodeURIComponent(doc.id)}/penb/inputs`,payload);assertCurrent(t,before);
  if(saved?.id!==doc.id||!Number.isSafeInteger(saved.revision)||saved.revision<=doc.revision)fail('Uložená odpověď nepatří nové revizi této budovy.');
  if(expectedStoredRevision!==null&&saved.revision!==expectedStoredRevision)fail('Soustavy nebyly uloženy do připravené revize; načtěte aktuální podklady znovu.');
  const stored=new Map((saved.penb?.inputs||[]).map(x=>[x.key,x]));
  if(saved.penb?.engine!=='custom'||saved.penb?.goal_enabled!==true)fail('Server nepotvrdil vlastní normovou výpočtovou cestu.');
  for(const item of payload.inputs){if(!stored.has(item.key)||canonical(normalizedRecord(stored.get(item.key)))!==canonical(normalizedRecord(item)))fail('Server nepotvrdil přesný obsah uložené skupiny '+item.key+'.');}
  boundStamp=stamp(saved);state.savedRevision=saved.revision;state.phase='saved';state.preview=null;state.notice='Podklady jsou uložené v našem nástroji; výpočet ještě nebyl spuštěn.';
  emitChanged(saved);return saved;
 });}
 async function preview(){return perform(async t=>{
  const doc=check();if(state.savedRevision!==doc.revision)fail('Nejprve uložte připravené podklady.');if(!request)fail('Pro náhled doplňte zdrojově doložené pipeline_request.legal_scope.');
  acceptedPreview=null;previewRequest=null;state.preview=null;
  const before=boundStamp,payload={revision:doc.revision,configuration:null,...clone(request)};
  const inspected=await post(fetcher,`/api/projects/${encodeURIComponent(doc.id)}/penb/pipeline/preview`,payload);assertCurrent(t,before);
  if(inspected?.project_id!==doc.id||inspected.revision!==doc.revision||typeof inspected.preview_sha256!=='string'||!(/^[0-9a-f]{64}$/).test(inspected.preview_sha256))fail('Náhled nepatří aktuálnímu zadání této budovy.');
  if(inspected.ready_to_calculate===true&&(inspected.operand_source_binding_verified!==true||inspected.legal_binding?.assessment_binding_verified!==true))fail('Náhled nepotvrdil vazbu podkladů a právního zadání na výpočet.');
  previewRequest=clone(payload);acceptedPreview={sha256:inspected.preview_sha256,ready:inspected.ready_to_calculate===true};state.preview=inspected;state.phase='previewed';state.notice=inspected.ready_to_calculate===true?'Náhled je připravený ke spuštění našeho výpočtu.':'Náhled uvádí konkrétní chybějící údaje nebo omezení; výpočet nebyl spuštěn.';return inspected;
 });}
 async function run(){return perform(async t=>{
  const doc=check();if(state.savedRevision!==doc.revision||acceptedPreview?.ready!==true||!previewRequest)fail('Nejprve vytvořte připravený aktuální náhled.');
  const before=boundStamp,payload={...clone(previewRequest),preview_sha256:acceptedPreview.sha256};
  acceptedPreview=null;previewRequest=null;state.preview=null;
  const job=await post(fetcher,`/api/projects/${encodeURIComponent(doc.id)}/penb/pipeline/run`,payload);assertCurrent(t,before);
  if(job?.project_id!==doc.id||job.revision!==doc.revision||job.kind!=='penb-pipeline'||typeof job.id!=='string')fail('Výpočetní úloha nepatří aktuálnímu zadání.');
  state.job=job;state.phase='started';state.preview=null;previewRequest=null;acceptedPreview=null;state.notice='Vlastní normový výpočet byl spuštěn; jeho stav a skutečné výstupy jsou v přehledu níže.';emitStarted(job);return job;
 });}
 return {state,loadText,save,preview,run,clear,sync,dispose(){disposed=true;token++;},snapshot(){return prepared?clone(prepared):null;}};
}

export const PenbPreparedInput={
 props:['doc','dirty'],emits:['changed','started'],
 setup(props,{emit}){
  const state=reactive({loadingFile:false});let uploadGeneration=0;const session=createPreparedInputSession({getDoc:()=>props.doc,isDirty:()=>props.dirty,
   emitChanged:d=>emit('changed',d),emitStarted:j=>emit('started',j),state});
  watch(()=>[props.doc?.id,props.doc?.revision,props.dirty],()=>{uploadGeneration++;state.loadingFile=false;session.sync();});onUnmounted(()=>{uploadGeneration++;session.dispose();});
  const canSave=computed(()=>!state.busy&&!state.loadingFile&&!props.dirty&&state.phase==='review');
  const canPreview=computed(()=>!state.busy&&!state.loadingFile&&!props.dirty&&state.savedRevision===props.doc?.revision&&state.summary?.pipelineSupplied);
  const canRun=computed(()=>canPreview.value&&state.preview?.ready_to_calculate===true);
  const blockers=computed(()=>[...(state.preview?.blockers||[]),...(state.preview?.questions||[]),...(state.preview?.document_questions||[])]);
  const statusLabels={documented:'Doloženo',derived:'Odvozeno',normative:'Normový podklad',unknown:'Chybí',conflict:'Rozpor',not_applicable:'Nepoužito'};
  async function upload(event){
   const file=event.target.files?.[0];if(!file)return;
   if(state.busy){state.error='Nejprve vyčkejte na dokončení aktuálního požadavku.';event.target.value='';return;}
   const generation=++uploadGeneration,before=stamp(props.doc);session.clear();state.loadingFile=true;
   try{
    if(file.size>PREPARED_INPUT_MAX_BYTES)fail('Připravené zadání přesahuje 40 MiB.');
    const raw=await file.text();if(generation!==uploadGeneration)return;
    if(before!==stamp(props.doc)||props.dirty)fail('Během načítání souboru se změnil projekt nebo jeho revize.');
    session.loadText(raw,file.name);
   }catch(e){if(generation===uploadGeneration)state.error=e.message;}
   finally{if(generation===uploadGeneration)state.loadingFile=false;event.target.value='';}
  }
  async function act(method){try{await session[method]();}catch(e){state.error=e.message;}}
  function clear(){uploadGeneration++;state.loadingFile=false;session.clear();}
  return {state,canSave,canPreview,canRun,blockers,statusLabels,upload,act,clear};
 },
 template:`<section class="penb-note" aria-label="Připravené zadání do našeho nástroje">
  <h3>Načíst připravené zadání PENB</h3>
  <p>Extraktor a specialista dodají strukturované údaje se zdroji. Zde je uložíte do této budovy a spustíte náš normový výpočet.</p>
  <div class="penb-actions"><label class="penb-upload">Vybrat připravené zadání JSON<input type="file" accept=".json,application/json" :disabled="state.busy||state.loadingFile||dirty" @change="upload"></label><button v-if="state.filename" class="quiet" :disabled="state.busy" @click="clear">Zrušit načtení</button></div>
  <p v-if="state.loadingFile" role="status">Načítám připravené zadání…</p>
  <p v-if="state.error" class="penb-alert" role="alert">{{state.error}}</p><p v-if="state.notice" role="status">{{state.notice}}</p>
  <template v-if="state.summary"><p><b>{{state.filename}}</b> · projekt {{state.summary.project_id}} · zdrojová revize {{state.summary.revision}} · {{state.summary.zoneCount}} zón · {{state.summary.groupCount}} / {{state.summary.totalGroups}} skupin · {{state.summary.sourceCount}} původních zdrojů</p>
   <details><summary>Zkontrolovat načtené skupiny</summary><ul><li v-for="row in state.summary.groups" :key="row.key">{{row.label}} · {{statusLabels[row.status]}} · {{row.sourceCount}} zdrojů</li></ul></details>
   <p class="muted">Import doplňuje výpočtové podklady existujícího modelu; úplnost a použitelnost použitých metod ověří náhled a výpočet.</p>
   <div class="penb-actions"><button class="primary" :disabled="!canSave" @click="act('save')">Uložit podklady do našeho nástroje</button><button class="quiet" :disabled="!canPreview" @click="act('preview')">Zkontrolovat výpočtové zadání</button><button class="primary" :disabled="!canRun" @click="act('run')">Spočítat PENB v našem nástroji</button></div>
   <p v-if="state.savedRevision">Uloženo v revizi {{state.savedRevision}}.</p><p v-if="!state.summary.pipelineSupplied" class="muted">Soubor neobsahuje právní zadání pipeline_request; agent je doplní před spuštěním výpočtu.</p>
  </template>
  <ol v-if="blockers.length" class="penb-questions"><li v-for="(row,i) in blockers" :key="i">{{row.reason||row.question}}<small v-if="row.path"> · {{row.path}}</small></li></ol>
 </section>`
};
