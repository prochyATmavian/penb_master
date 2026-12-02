import {ref,computed,watch,nextTick} from 'vue';
import {IntakeRegions} from './intake-regions.js?v=processing-blockers-1';
import {IntakeEquipment,equipmentReady,equipmentForSave,equipmentFields,equipmentUnknownNumber,equipmentIssues} from './intake-equipment.js?v=processing-blockers-1';
import {IntakeLocation} from './intake-location.js?v=processing-blockers-1';

const previewUrl=(projectId,reference)=>'/api/projects/'+projectId+'/assets/'+reference.asset_id+'/preview?page='+reference.page;
const planMarkId=(reference,index)=>reference.selection_key+':'+index;

const QuestionDrawing={
 props:['projectId','reference','lazy','selectedMarks'],emits:['toggle'],
 methods:{previewUrl,planMarkId,markStyle(mark){
  if(!mark.box)return {left:(mark.x*100)+'%',top:(mark.y*100)+'%'};
  const [left,top,right,bottom]=mark.box;
  return {left:(left*100)+'%',top:(top*100)+'%',width:((right-left)*100)+'%',height:((bottom-top)*100)+'%'};
 }},
 template:`<div class="iq-reference-sheet">
  <img :src="previewUrl(projectId,reference)" :alt="reference.label" :loading="lazy?'lazy':'eager'">
  <template v-for="(mark,i) in reference.marks" :key="i">
   <button v-if="selectedMarks" type="button" class="iq-reference-mark iq-mark-choice"
    :class="{'iq-reference-area':mark.box}" :style="markStyle(mark)"
    :aria-label="mark.code+' · vyznačený prvek '+(i+1)+' · '+reference.label"
    :aria-pressed="selectedMarks.includes(planMarkId(reference,i))"
    @click="$emit('toggle',planMarkId(reference,i))"><b>{{selectedMarks.includes(planMarkId(reference,i))?'✓ ':''}}{{mark.code}}</b></button>
   <span v-else class="iq-reference-mark" :class="{'iq-reference-area':mark.box}" :style="markStyle(mark)" aria-hidden="true"><b>{{mark.code}}</b></span>
  </template>
 </div>`
};

const QuestionReferences={
 components:{QuestionDrawing},
 props:['references','projectId','selectedMarks'],emits:['preview','toggle'],
 computed:{
  plans(){return (this.references||[]).filter(reference=>reference.kind==='plan'&&reference.marks?.length);},
  sources(){return (this.references||[]).filter(reference=>!this.plans.includes(reference));}
 },
 template:`<div v-if="references?.length">
  <figure v-for="plan in plans" :key="plan.selection_key||plan.asset_id+':'+plan.page" class="iq-inline-plan">
   <figcaption><div><strong>{{plan.label}}</strong><small>{{plan.filename}} · strana {{plan.page}}</small></div>
    <button type="button" @click="$emit('preview',plan)" :aria-label="'Zvětšit · '+plan.label">Zvětšit</button></figcaption>
   <QuestionDrawing :project-id="projectId" :reference="plan" :selected-marks="selectedMarks" lazy @toggle="$emit('toggle',$event)"/>
  </figure>
  <ul v-if="sources.length" class="iq-references">
  <li v-for="reference in sources" :key="reference.asset_id+':'+reference.page">
   <button type="button" @click="$emit('preview',reference)">{{reference.label}}</button>
   <small>{{reference.filename}} · strana {{reference.page}}</small>
  </li>
  </ul>
 </div>`
};

const sourceChoice='@source', estimateChoice='@estimate', manualChoice='@manual', unknownChoice='@unknown';
const missingSourceLabel='Výslovně požádat o odhad';
const heatingEquipmentKinds={gas:'gas_boiler',heat_pump:'heat_pump',electric:'electric',biomass:'biomass',district:'district'};
const shadingFieldLabels={
 present:'Má alespoň jedno okno, prosklené dveře nebo část prosklené fasády žaluzie, rolety či jiné clony?',
 location:'Výkres nebo popis, který ukazuje, u kterých otvorů jsou žaluzie, rolety či jiné clony'
};
const hasPlanPicker=question=>question.picker_fields?.some(field=>['plan_elements','plan_regions'].includes(field.dataset));

function numberValue(value){
 if(typeof value==='number')return value;
 if(typeof value!=='string'||!/^[+-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)$/.test(value.trim()))return NaN;
 return Number(value.trim().replace(',','.'));
}

function numberInRange(rule,value){
 const number=numberValue(value);
 return Number.isFinite(number)&&number>=rule.min&&number<=rule.max
  &&(!rule.integer||Number.isInteger(number))
  &&(!rule.allowed_values||rule.allowed_values.includes(number));
}

const numberFormat=new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:12});
function numberHint(rule){
 if(rule.allowed_values)return 'Doložené hodnoty '+rule.allowed_values.map(value=>numberFormat.format(value)).join(', ');
 return (rule.integer?'Celé číslo od ':'Rozsah ')+numberFormat.format(rule.min)+' až '+numberFormat.format(rule.max);
}

function visibleFields(fields,selections){
 const visible=[], chosen={}, numeric=new Set();
 for(const field of fields||[]){
  if(field.when){
   const [parent,expected]=field.when;
   const allowed=Array.isArray(expected)?expected:[expected];
   if(!allowed.some(option=>chosen[parent]===option||numeric.has(parent)&&numberValue(chosen[parent])===numberValue(option)))continue;
  }
  visible.push(field);
  chosen[field.id]=selections[field.id];
  if(field.numeric_input)numeric.add(field.id);
 }
 return visible;
}

const validDocument=doc=>!!doc?.asset_id&&Number.isInteger(doc?.page)&&doc.page>0;
function validDecisionDate(value,max){
 if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value)||value<'0001-01-01'||value>max)return false;
 const date=new Date(value+'T00:00:00Z');
 return Number.isFinite(date.getTime())&&date.toISOString().slice(0,10)===value;
}

function answerReady(q,answer,partial=false){
 if(q.type==='presence')return typeof answer==='boolean'||answer===null||!!answer?.use_estimate;
 if(answer?.use_estimate)return q.estimate_allowed&&(!answer.known_answer||answerReady(q,answer.known_answer,true));
 if(!answer?.selections)return validDocument(answer?.document);
 const fields=visibleFields(q.picker_fields,answer.selections);
 return fields.length>0&&fields.every(field=>{
  const selected=answer.selections[field.id];
  if(partial&&(selected==null||selected===''))return true;
  if(field.dataset==='decision_date')return validDecisionDate(selected,field.date_max);
  if(selected===sourceChoice)return validDocument(answer.documents?.[field.id]);
  if(selected===manualChoice)return !!field.manual_available;
  if(selected===unknownChoice)return !!field.unknown_allowed;
  if(selected===estimateChoice)return q.estimate_allowed&&!field.option_ids&&!field.manual_input;
  if(field.dataset==='plan_elements')return Array.isArray(selected)&&selected.length>0;
  if(field.dataset==='plan_regions')return Array.isArray(selected?.regions);
  if(field.dataset==='equipment')return equipmentReady(selected,partial?field.equipment_fields.map(f=>({...f,required:false})):field.equipment_fields,partial);
  if(field.numeric_input)return partial&&equipmentUnknownNumber(selected)||numberInRange(field.numeric_input,selected);
  return typeof selected==='string'&&selected.length>0;
 });
}

function answerForSave(question,answer,partial=false){
 if(answer?.use_estimate&&answer.known_answer)return {...answer,known_answer:answerForSave(question,answer.known_answer,true)};
 if(!answer?.selections)return answer;
 const selections={...answer.selections};
 for(const field of visibleFields(question.picker_fields,selections)){
  const value=selections[field.id];
  if(value==null||value==='')continue;
  if(field.numeric_input&&value!==sourceChoice&&value!==estimateChoice&&!(partial&&equipmentUnknownNumber(value)))selections[field.id]=numberValue(value);
  if(field.dataset==='equipment'&&value?.equipment)selections[field.id]=equipmentForSave(value,field.equipment_fields,partial);
 }
 return {...answer,selections};
}

function answerStarted(answer){
 if(answer===null||typeof answer==='boolean'||answer?.use_estimate||answer?.document?.asset_id)return true;
 return Object.values(answer?.selections||{}).some(value=>{
  if(value?.equipment)return value.equipment.some(device=>Object.values(device.values||{}).some(v=>v!=null&&String(v).trim()!==''));
  return value!=null&&value!==''&&value!==manualChoice;
 });
}

function answerProblems(question,answer){
 const known=answer?.use_estimate?answer.known_answer:answer;
 const messages=[];
 for(const field of visibleFields(question.picker_fields,known?.selections||{})){
  const selected=known?.selections?.[field.id];
  if(field.dataset==='equipment')messages.push(...equipmentIssues(selected,field.equipment_fields,!!answer?.use_estimate));
  else if(selected===sourceChoice&&!validDocument(known.documents?.[field.id]))messages.push(field.label+': vyberte soubor i stranu.');
  else if(field.numeric_input&&!numberInRange(field.numeric_input,selected)&&!(answer?.use_estimate&&equipmentUnknownNumber(selected)))messages.push(field.label+': '+numberHint(field.numeric_input)+'.');
 }
 return messages.length?messages:['Vyplňte zbývající pole nebo výslovně zvolte Odhadni, pokud je k dispozici.'];
}

const DocumentAnswer={
 props:['documents','selection','label','estimateAllowed','useEstimate','manualAllowed','useManual','manualHint','uploadAllowed','equipmentSource'],emits:['changed','estimate','manual','upload'],
 setup(props,{emit}){
  const selectedAsset=computed(()=>props.documents.find(doc=>doc.asset_id===props.selection?.asset_id));
  function changeFile(assetId){
   if(assetId===manualChoice){emit('manual');return;}
   if(assetId===estimateChoice){emit('estimate');return;}
   const asset=props.documents.find(doc=>doc.asset_id===assetId);
   emit('changed',{asset_id:assetId,...(asset?.pages===1?{page:1}:{})});
  }
  function changePage(page){emit('changed',{asset_id:props.selection?.asset_id,page:Number(page)});}
  return {selectedAsset,changeFile,changePage,estimateChoice,manualChoice,missingSourceLabel};
 },
 template:`<div class="iq-choices">
   <div v-if="manualAllowed||uploadAllowed" class="iq-answer-methods" role="group" :aria-label="'Způsob doplnění: '+(label||'Podklad')">
    <label v-if="uploadAllowed" class="iq-upload-answer">{{equipmentSource?'Nahrát fotku štítku / podklad':'Nahrát podklad'}}<input type="file" multiple :aria-label="equipmentSource?'Nahrát fotku štítku nebo technický list':'Nahrát podklad k otázce'" accept=".jpg,.jpeg,.png,.webp,.heic,.heif,.pdf,.docx,.txt,.md" @change="$emit('upload',Array.from($event.target.files));$event.target.value=''"/></label>
    <button v-if="manualAllowed" type="button" :aria-pressed="!!useManual" @click="$emit('manual')">Vyplnit formulář</button>
    <button v-if="manualAllowed" type="button" :aria-pressed="!useManual&&!useEstimate&&!!selection?.asset_id" @click="changeFile('')">Vybrat podklad</button>
   </div>
   <label v-if="!useManual" class="iq-choice-row">{{label||'Podklad'}}
    <select :value="useManual?manualChoice:useEstimate?estimateChoice:selection?.asset_id??''" @change="changeFile($event.target.value)">
     <option disabled value="">{{manualAllowed?'Vyberte způsob doplnění':'Vyberte soubor'}}</option>
     <option v-if="manualAllowed" :value="manualChoice">Vyplnit z nabídky (bez dokumentu)</option>
     <option v-for="item in documents" :key="item.asset_id" :value="item.asset_id">{{item.filename}}</option>
     <option v-if="estimateAllowed" :value="estimateChoice">{{missingSourceLabel}}</option>
    </select>
   </label>
   <label v-if="selectedAsset&&!useEstimate&&!useManual" class="iq-choice-row">Strana
    <select :value="selection?.page??''" @change="changePage($event.target.value)">
     <option disabled value="">Vyberte stranu</option>
     <option v-for="page in selectedAsset.pages" :key="page" :value="page">{{page}}</option>
    </select>
   </label>
   <p v-if="useManual" class="iq-manual-hint">{{manualHint||'Vyplňte známé vlastnosti z nabídky. Neznámý údaj můžete označit „Nevím“.'}}</p>
   <figure v-if="selectedAsset?.preview_url&&!useManual&&!useEstimate" class="iq-attachment-preview"><img :src="selectedAsset.preview_url.replace('page=1','page='+(selection.page||1))" :alt="selectedAsset.filename"><figcaption>{{selectedAsset.filename}}</figcaption></figure>
   <p v-else-if="!documents.length&&!useEstimate&&!uploadAllowed">Podklad lze přidat v kroku Podklady.</p>
  </div>`
};

function choiceAnswer(question,answer,key,value,document){
 const entries={...answer?.selections,[key]:value};
 if(question.requirement_id==='heating.sources'&&question.picker_fields.some(field=>field.id===key&&field.dataset==='heating_source')){
  const kind=heatingEquipmentKinds[value],previous=heatingEquipmentKinds[answer?.selections?.[key]];
  if(kind)for(const field of question.picker_fields.filter(field=>field.dataset==='equipment')){
   const selected=entries[field.id];if(!selected?.equipment?.length)continue;
   entries[field.id]={equipment:selected.equipment.map((device,index)=>{
    if(index!==0||device.values.kind&&device.values.kind!==previous)return device;
    const values={...device.values,kind},allowed=new Set(equipmentFields(field.equipment_fields,values).map(rule=>rule.id));
    return {...device,values:Object.fromEntries(Object.entries(values).filter(([id])=>allowed.has(id)))};
   })};
  }
 }
 const active=visibleFields(question.picker_fields,entries);
 const selections=Object.fromEntries(active.filter(f=>entries[f.id]!==undefined).map(f=>[f.id,entries[f.id]]));
 const sources={...answer?.documents,...(document?{[key]:document}:{})};
 const documents=Object.fromEntries(Object.entries(sources).filter(([id])=>selections[id]===sourceChoice));
 return {selections,...(Object.keys(documents).length?{documents}:{})};
}

const PlanElementAnswer={
 components:{QuestionReferences,QuestionDrawing},
 props:['projectId','references','label','selection','estimateAllowed'],emits:['changed'],
 setup(props,{emit}){
  const selected=computed(()=>Array.isArray(props.selection)?props.selection:[]);
  const preview=ref(null),dialog=ref(null);
  function toggle(key){
   const values=selected.value;
   emit('changed',values.includes(key)?values.filter(value=>value!==key):[...values,key]);
  }
  async function zoom(reference){preview.value=reference;await nextTick();dialog.value?.showModal();}
  return {selected,preview,dialog,toggle,zoom,estimateChoice,missingSourceLabel};
 },
 template:`<div class="iq-plan-answer">
  <strong>{{label}}</strong>
  <p>Klikněte na každý prvek, kterého se odpověď týká. Dalším kliknutím výběr zrušíte.</p>
  <p role="status">Vybráno prvků {{selected.length}}</p>
  <label v-if="estimateAllowed" class="iq-estimate">
   <input type="checkbox" :checked="selection===estimateChoice"
    @change="$emit('changed',$event.target.checked?estimateChoice:[])"> {{missingSourceLabel}}
  </label>
  <QuestionReferences :project-id="projectId" :references="references" :selected-marks="selected" @toggle="toggle" @preview="zoom"/>
  <dialog ref="dialog" class="iq-reference-dialog" aria-label="Výběr prvků ve zvětšeném půdorysu" @close="preview=null">
   <template v-if="preview">
    <button type="button" class="if-dialog-close" autofocus @click="dialog.close()">Zavřít</button>
    <h3>{{preview.label}}</h3>
    <p>{{preview.filename}} · strana {{preview.page}} · Vybráno prvků {{selected.length}}</p>
    <QuestionDrawing :project-id="projectId" :reference="preview" :selected-marks="selected" @toggle="toggle"/>
   </template>
  </dialog>
 </div>`
};

const ClosedAnswer={
 components:{DocumentAnswer,PlanElementAnswer,IntakeRegions,IntakeEquipment},
 props:['question','answer','catalogue','documents','projectId'],emits:['changed','upload'],
 setup(props,{emit}){
  const knownAnswer=computed(()=>props.answer?.use_estimate?props.answer.known_answer:props.answer);
  const selections=computed(()=>knownAnswer.value?.selections||{});
  const shading=computed(()=>props.question.requirement_id==='shading.devices');
  const fields=computed(()=>visibleFields(props.question.picker_fields,selections.value)
   .map(field=>({...field,
    label:(shading.value&&field.dataset!=='plan_elements'&&shadingFieldLabels[field.id])||field.label,
    options:(props.catalogue?.[field.dataset]||[]).filter(option=>(!option.legacy||selections.value[field.id]===option.id||field.option_ids?.includes(option.id))&&(!field.option_ids||field.option_ids.includes(option.id)))
   })));
  const hasFields=computed(()=>!!props.question.picker_fields?.length);
  const projectDocuments=computed(()=>{
   const relevant=new Set([...(props.question.references||[]).map(r=>r.asset_id),...(props.documents||[]).filter(d=>d.question_id===props.question.id).map(d=>d.asset_id)]);
   return [...(props.documents||[])].sort((a,b)=>Number(relevant.has(b.asset_id))-Number(relevant.has(a.asset_id)));
  });
  function changeChoice(key,value,document){
   const next=choiceAnswer(props.question,knownAnswer.value,key,value,document);
   emit('changed',props.answer?.use_estimate?{use_estimate:true,known_answer:next}:next);
  }
  function toggleEstimate(){
   if(props.answer?.use_estimate){emit('changed',props.answer.known_answer||{});return;}
   const known=knownAnswer.value;
   emit('changed',{use_estimate:true,...(known?.selections&&Object.keys(known.selections).length||known?.document?{known_answer:JSON.parse(JSON.stringify(known))}:{})});
  }
  function changeDocument(document){
   emit('changed',props.answer?.use_estimate?{use_estimate:true,known_answer:{document}}:{document});
  }
  function defaultEquipmentKind(){
   if(props.question.requirement_id!=='heating.sources')return undefined;
   const field=props.question.picker_fields.find(f=>f.dataset==='heating_source');
   return heatingEquipmentKinds[selections.value[field?.id]];
  }
  return {sourceChoice,estimateChoice,manualChoice,unknownChoice,missingSourceLabel,shading,fields,hasFields,selections,projectDocuments,knownAnswer,
   changeChoice,changeDocument,toggleEstimate,defaultEquipmentKind,numberInRange,numberHint,validDecisionDate};
 },
 template:`<div class="iq-closed">
  <p v-if="typeof answer==='string'" class="if-notice"><strong>Dříve uložená odpověď</strong><br>{{answer}}</p>
  <div v-if="question.estimate_allowed" class="iq-answer-methods"><button type="button" :aria-pressed="!!answer?.use_estimate" @click="toggleEstimate">Odhadni</button></div>
  <p v-if="answer?.use_estimate" role="status" class="if-notice">Chybějící údaje mají být doplněny odhadem. Vyplněné hodnoty zachováme; odhad bude označený.</p>
  <div v-if="hasFields" class="iq-choices">
   <div v-for="field in fields" :key="field.id" :class="{'iq-plan-field':field.dataset==='plan_elements','iq-source-field':field.manual_available,'iq-wide-field':field.dataset==='equipment'||field.manual_available}">
   <template v-if="field.dataset==='plan_regions'">
    <IntakeRegions v-if="selections[field.id]!==sourceChoice" :project-id="projectId" :references="question.references" :selection="selections[field.id]" :options="field.options" :label="field.label" :candidates="question.prepared_regions" @changed="changeChoice(field.id,$event)"/>
    <button v-if="selections[field.id]!==sourceChoice" type="button" @click="changeChoice(field.id,sourceChoice)">Vybrat již vyznačený podklad</button>
    <button v-else type="button" @click="changeChoice(field.id,undefined)">Vyznačit přímo zde</button>
   </template>
   <PlanElementAnswer v-else-if="field.dataset==='plan_elements'" :project-id="projectId" :references="question.references" :label="field.label"
    :estimate-allowed="question.estimate_allowed" :selection="selections[field.id]" @changed="changeChoice(field.id,$event)"/>
   <IntakeEquipment v-else-if="field.dataset==='equipment'" :selection="selections[field.id]" :fields="field.equipment_fields" :label="field.label" :default-kind="defaultEquipmentKind()" :estimating="!!answer?.use_estimate" @changed="changeChoice(field.id,$event)"/>
   <DocumentAnswer v-else-if="field.dataset==='source'" :label="field.label"
    :documents="projectDocuments" :selection="knownAnswer?.documents?.[field.id]"
    :estimate-allowed="question.estimate_allowed" :use-estimate="selections[field.id]===estimateChoice"
    :manual-allowed="field.manual_available" :use-manual="selections[field.id]===manualChoice" :manual-hint="field.manual_hint"
    :upload-allowed="true" :equipment-source="field.equipment_source" @upload="$emit('upload',{field_id:field.id,files:$event})"
    @changed="changeChoice(field.id,sourceChoice,$event)" @estimate="changeChoice(field.id,estimateChoice)"
    @manual="changeChoice(field.id,manualChoice)"/>
   <label v-else-if="field.dataset==='decision_date'" class="iq-choice-row">
    {{selections.decision_event==='permit_became_final'?'Datum právní moci povolení':selections.decision_event==='works_started_without_permit'?'Datum zahájení změny, která nevyžaduje povolení':field.label}}
    <input type="date" class="iq-date-input" min="0001-01-01" :max="field.date_max"
     :aria-invalid="!!selections[field.id]&&!validDecisionDate(selections[field.id],field.date_max)"
     :value="selections[field.id]===sourceChoice?'':selections[field.id]??''"
     @input="changeChoice(field.id,$event.target.value)">
   </label>
   <div v-else-if="field.numeric_input">
    <label class="iq-choice-row">{{field.label}}<template v-if="field.numeric_input.unit"> ({{field.numeric_input.unit}})</template>
     <input type="text" class="iq-numeric-input" :inputmode="field.numeric_input.integer?'numeric':'decimal'"
      :aria-describedby="'iq-range-'+question.id+'-'+field.id"
      :aria-invalid="selections[field.id]!=null&&selections[field.id]!==''&&selections[field.id]!==estimateChoice&&selections[field.id]!==sourceChoice&&!numberInRange(field.numeric_input,selections[field.id])"
      :value="[estimateChoice,sourceChoice].includes(selections[field.id])?'':selections[field.id]??''"
      :disabled="selections[field.id]===estimateChoice"
      @input="changeChoice(field.id,$event.target.value)">
    </label>
    <small class="iq-number-range" :id="'iq-range-'+question.id+'-'+field.id">{{numberHint(field.numeric_input)}}</small>
    <label v-if="question.estimate_allowed&&!field.option_ids" class="iq-estimate">
     <input type="checkbox" :checked="selections[field.id]===estimateChoice"
      @change="changeChoice(field.id,$event.target.checked?estimateChoice:'')"> Použít odhad
    </label>
   </div>
   <label v-else class="iq-choice-row">
    <span>{{field.label}}<template v-if="field.options[0]?.unit"> ({{field.options[0].unit}})</template></span>
    <select :value="selections[field.id]??''" @change="changeChoice(field.id,$event.target.value)">
     <option disabled value="">Vyberte odpověď</option>
     <option v-for="option in field.options" :key="option.id" :value="option.id">{{option.label}}</option>
     <option v-if="field.unknown_allowed" :value="unknownChoice">Nevím / údaj není znám</option>
     <option v-if="selections[field.id]===sourceChoice" :value="sourceChoice">Dříve vybraný podklad</option>
     <option v-if="question.estimate_allowed&&!field.option_ids&&!field.manual_input" :value="estimateChoice">{{shading&&field.id==='present'?missingSourceLabel:'Použít odhad'}}</option>
    </select>
   </label>
   <small v-if="field.dataset==='decision_event'&&selections[field.id]==='permit_application_not_yet_decided'" class="iq-number-range">
    Pro přípravu PENB se použije datum posouzení.
   </small>
   <DocumentAnswer v-if="field.dataset!=='source'&&selections[field.id]===sourceChoice"
    :upload-allowed="true" @upload="$emit('upload',{field_id:field.id,files:$event})"
    :documents="projectDocuments" :selection="knownAnswer?.documents?.[field.id]" @changed="changeChoice(field.id,sourceChoice,$event)"/>
   </div>
  </div>
  <DocumentAnswer v-if="!hasFields||knownAnswer?.document"
   :upload-allowed="true" @upload="$emit('upload',{field_id:'',files:$event})"
   :documents="projectDocuments" :selection="knownAnswer?.document"
   :estimate-allowed="!hasFields&&question.estimate_allowed" :use-estimate="!hasFields&&!!answer?.use_estimate"
   @changed="changeDocument" @estimate="!answer?.use_estimate&&toggleEstimate()"/>
 </div>`
};

export const IntakeQuestions={
 components:{QuestionReferences,QuestionDrawing,ClosedAnswer,IntakeLocation},
 props:['doc','busy','dirty','running'],emits:['saved','pending'],
 setup(props,{emit}){
  const data=ref(null),draft=ref({}),edited=ref({}),error=ref(''),working=ref(false),uploading=ref(false),locationPending=ref(false);let generation=0;
  const referenceSheet=ref(null), referenceDialog=ref(null);
  const titles={geometry:'Rozměry budovy',materials:'Konstrukce a okna',zones:'Užívání prostor',systems:'Vytápění a další zařízení',assessment:'Ostatní zadání'};
  const phases=[['geometry',['geometry','reference_area']],['materials',['opaque','openings','bridges','boundaries','shading']],['zones',['zones','profiles']],['systems',['heating','dhw','ventilation','cooling','humidity','lighting','renewables']],['assessment',['identity','purpose','climate','alternatives']]];
  const all=computed(()=>[...(data.value?.gates||[]),...(data.value?.questions||[]).filter(q=>!q.hidden)]);
  const has=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);
  function value(q){if(q.type==='presence'&&q.known.documented)return q.known.value;if(has(draft.value,q.id))return draft.value[q.id];return data.value?.answers[q.id]?.value;}
  function planPickerVisible(q){return visibleFields(q.picker_fields,value(q)?.selections||{}).some(field=>['plan_elements','plan_regions'].includes(field.dataset));}
  function active(q,read=value){
   if(q.presence_conflict)return true;
   const resolver=data.value?.condition_resolutions?.[q.condition];
   if(resolver&&q.id!==resolver.question_id){
    const deciding=all.value.find(item=>item.id===resolver.question_id);
    return !!deciding&&resolver.present_options.includes(read(deciding)?.selections?.[resolver.field_id]);
   }
   return q.type==='presence'||!q.condition||!all.value.some(g=>g.type==='presence'&&g.condition===q.condition)||read(all.value.find(g=>g.type==='presence'&&g.condition===q.condition))===true;
  }
  function keepRegionsVisible(q){
   return !q.saved_only&&visibleFields(q.picker_fields,value(q)?.selections||{}).some(field=>field.dataset==='plan_regions');
  }
  const visible=computed(()=>all.value.filter(q=>!q.saved_only&&!(q.type==='presence'&&q.known.documented)&&active(q)&&(!has(data.value?.answers||{},q.id)||edited.value[q.id]||keepRegionsVisible(q))));
  const groups=computed(()=>phases.map(([id,groups])=>({id,label:titles[id],questions:visible.value.filter(q=>groups.includes(q.group))})).filter(g=>g.questions.length));
  const savedQuestions=computed(()=>all.value.filter(q=>has(data.value?.answers||{},q.id)&&!keepRegionsVisible(q)&&(q.saved_only||!edited.value[q.id])&&!(q.type==='presence'&&q.known.documented)&&active(q)));
  const pending=computed(()=>Object.keys(draft.value).filter(id=>{const q=all.value.find(q=>q.id===id);return q&&active(q)&&!(q.type==='presence'&&q.known.documented)&&(has(data.value?.answers||{},id)||answerStarted(draft.value[id]));}));
  const blockedAnswers=computed(()=>pending.value.filter(id=>!answerReady(all.value.find(q=>q.id===id),draft.value[id])).map(id=>{
   const question=all.value.find(q=>q.id===id);
   return {id,label:question.part||question.label,messages:answerProblems(question,draft.value[id])};
  }));
  function focusQuestion(id){
   const target=document.getElementById('iq-question-'+id);
   for(let parent=target?.parentElement;parent;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true;
   target?.scrollIntoView({behavior:'smooth',block:'center'});
  }
  function savableValue(q){
   const candidate=value(q);
   return has(draft.value,q.id)&&!answerReady(q,candidate)?data.value?.answers[q.id]?.value:candidate;
  }
  const readyIds=computed(()=>pending.value.filter(id=>{
   const q=all.value.find(item=>item.id===id);
   return answerReady(q,draft.value[id])&&active(q,savableValue);
  }));
  const ready=computed(()=>readyIds.value.length>0);
  const paused=computed(()=>props.busy||props.dirty||props.running||working.value||uploading.value||locationPending.value);
  watch(()=>pending.value.length>0||working.value||uploading.value||locationPending.value,v=>emit('pending',v));
  watch([readyIds,paused,error],([ids,blocked,failed],_,onCleanup)=>{
   if(!ids.length||blocked||failed)return;
   const timer=setTimeout(()=>void save(),650);
   onCleanup(()=>clearTimeout(timer));
  });
  function set(q,v){draft.value={...draft.value,[q.id]:v};}
  async function uploadAttachment(question,{field_id,files}){
   if(!files?.length||paused.value)return;
   if(ready.value){await save();if(error.value)return;}
   const projectId=props.doc.id;uploading.value=true;error.value='';
   try{
    const body=new FormData();files.forEach(file=>body.append('files',file));
    body.append('revision',data.value.revision);body.append('questionnaire_sha256',data.value.questionnaire_sha256);body.append('field_id',field_id);
    const response=await fetch('/api/projects/'+projectId+'/intake-flow/questions/'+question.id+'/attachments',{method:'POST',body});
    const result=await response.json();if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'Podklad se nepodařilo nahrát.');
    if(projectId!==props.doc.id)return;
    generation++;data.value=result.form;
    const asset=result.attachments[0];if(!asset)throw Error('Nahraný podklad není v odpovědi serveru.');
    const document={asset_id:asset.asset_id,...(asset.pages===1?{page:1}:{})};
    const currentQuestion=data.value.questions.find(q=>q.id===question.id)||question;
    set(currentQuestion,field_id?choiceAnswer(currentQuestion,value(currentQuestion),field_id,sourceChoice,document):{document});
    emit('saved',result.project);
   }catch(e){if(projectId===props.doc.id)error.value=e.message;}
   finally{uploading.value=false;}
  }
  function undo(q){const next={...draft.value};delete next[q.id];draft.value=next;}
  const estimate={use_estimate:true};
  function presenceInput(q,event){
   const selected=event.target.value;
   set(q,selected==='estimate'?estimate:selected==='unknown'?null:selected==='yes');
  }
  function originalUrl(reference){return '/api/projects/'+props.doc.id+'/assets/'+reference.asset_id;}
  function imagePreview(reference){return /\.(pdf|png|jpe?g|webp|heic)$/i.test(reference.filename);}
  async function previewReference(reference){
   referenceSheet.value=reference;
   await nextTick();
   referenceDialog.value?.showModal();
  }
  function presenceValue(q){const v=value(q);return v===true?'yes':v===false?'no':v?.use_estimate?'estimate':v===null?'unknown':'';}
  async function load(){const n=++generation;try{const r=await fetch('/api/projects/'+props.doc.id+'/intake-flow/questions');const d=await r.json();if(!r.ok)throw Error(d.detail||'Formulář nelze načíst.');if(n===generation){if(data.value?.external_sha256&&data.value.external_sha256!==d.external_sha256&&Object.keys(draft.value).length){data.value=d;error.value='Podklady se změnily. Před uložením zkontrolujte aktuální otázky.';return;}data.value=d;error.value='';}}catch(e){if(n===generation)error.value=e.message;}}
  watch(()=>props.doc.id+':'+props.doc.revision,()=>{if(data.value?.project_id!==props.doc.id||data.value?.revision!==props.doc.revision)load();},{immediate:true});
  watch(()=>props.doc.id,()=>{draft.value={};edited.value={};});
  watch(()=>!!props.running,(v,previous)=>{if(previous&&!v)load();});
  async function save(){
   if(!ready.value||paused.value)return;
   const projectId=props.doc.id;
   const snapshot=Object.fromEntries(readyIds.value.map(id=>[id,draft.value[id]]));
   const answers=Object.entries(snapshot).map(([question_id,value])=>({question_id,value:answerForSave(all.value.find(q=>q.id===question_id),value)}));
   working.value=true;error.value='';
   try{
    const r=await fetch('/api/projects/'+projectId+'/intake-flow/answers/autosave',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision:data.value.revision,questionnaire_sha256:data.value.questionnaire_sha256,answers})});
    const d=await r.json();
    if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Odpovědi nelze uložit.');
    if(projectId!==props.doc.id)return;
    const remaining={...draft.value},keepVisible={...edited.value};
    for(const [id,value] of Object.entries(snapshot)){
     if(!has(data.value.answers,id))keepVisible[id]=true;
     if(remaining[id]===value)delete remaining[id];
    }
    draft.value=remaining;edited.value=keepVisible;
    generation++;data.value=d.form;emit('saved',d.project);
   }catch(e){if(projectId===props.doc.id)error.value=e.message;}
   finally{working.value=false;}
  }
  return{data,draft,error,working,uploading,locationPending,uploadAttachment,groups,savedQuestions,pending,blockedAnswers,focusQuestion,ready,value,set,undo,has,presenceInput,presenceValue,
   originalUrl,imagePreview,previewReference,referenceDialog,referenceSheet,hasPlanPicker,planPickerVisible,save,load};
 },
 template:`<section class="intake-questions" aria-label="Jen chybějící údaje pro PENB">
 <p v-if="error" role="alert" class="source-warning">{{error}} <button @click="load">Obnovit a zkusit uložení znovu</button></p>
 <p v-if="!data&&!error" role="status">Načítám formulář s chybějícími údaji…</p><template v-else-if="data?.available">
 <p class="if-explanation">Údaje vyberte z nabídky nebo zadejte v uvedené jednotce. U technických údajů můžete zvolit odhad.</p>
 <p v-if="data.source_state==='proposed'" class="if-notice">
  <template v-if="doc.source_data?.model_context?.state==='proposed'">Hodnocení vychází z navrženého stavu podle dodané dokumentace.</template>
  <template v-else>Doložené údaje se vztahují k navrženému stavu budovy. Hodnocený stav vyberte v zadání PENB.</template>
 </p>
 <p v-if="data.pending_analysis&&!running" class="if-notice">Uložené odpovědi čekají na zpracování.</p>
 <p v-if="data.gates.some(g=>g.known.conflict)" class="source-warning">Zdroje si u některého zařízení odporují. Podrobnosti zůstávají otevřené pro upřesnění rozporu.</p>
 <p v-if="uploading" role="status" class="if-explanation">Nahrávám podklad k otázce…</p>
 <fieldset :disabled="busy||dirty||running||uploading" class="iq-fields">
 <section v-for="g in groups" :key="g.id" class="iq-group">
  <h3>{{g.label}}</h3>
  <div v-for="q in g.questions" :key="q.id" :id="'iq-question-'+q.id" class="iq-question">
   <component :is="q.type==='presence'?'label':'p'" class="iq-instruction" :for="q.type==='presence'?'iq-'+q.id:undefined">{{q.instruction || q.label}}</component>
   <QuestionReferences v-if="!hasPlanPicker(q)" :project-id="doc.id" :references="q.references" @preview="previewReference"/>
   <select v-if="q.type==='presence'" :id="'iq-'+q.id" :value="presenceValue(q)" @change="presenceInput(q,$event)">
    <option disabled value="">Vyberte odpověď</option>
    <option value="yes">Ano, alespoň v části budovy</option>
    <option value="no">Ne, nikde v budově</option>
    <option value="estimate">Použít odhad</option>
    <option v-if="value(q)===null" value="unknown" disabled>Zatím nezjištěno</option>
   </select>
   <template v-else-if="q.requirement_id==='identity.address'">
    <IntakeLocation :doc="doc" :disabled="busy||dirty||running||working||uploading" @pending="locationPending=$event" @saved="$emit('saved',$event)"/>
    <details v-if="q.map_identity" class="if-secondary"><summary>Připojit další doklad k identifikaci budovy</summary>
     <ClosedAnswer :project-id="doc.id" :question="q" :answer="value(q)" :catalogue="data.picker_catalogue" :documents="data.answer_documents" @changed="set(q,$event)" @upload="uploadAttachment(q,$event)"/>
    </details>
    <ClosedAnswer v-else :project-id="doc.id" :question="q" :answer="value(q)" :catalogue="data.picker_catalogue" :documents="data.answer_documents" @changed="set(q,$event)" @upload="uploadAttachment(q,$event)"/>
   </template>
   <ClosedAnswer v-else :project-id="doc.id" :question="q" :answer="value(q)" :catalogue="data.picker_catalogue" :documents="data.answer_documents" @changed="set(q,$event)" @upload="uploadAttachment(q,$event)"/>
   <details v-if="hasPlanPicker(q)&&!planPickerVisible(q)" class="if-secondary">
    <summary>Zobrazit vyznačené prvky v půdorysech</summary>
    <QuestionReferences :project-id="doc.id" :references="q.references" @preview="previewReference"/>
   </details>
   <button v-if="has(draft,q.id)" type="button" @click="undo(q)">Zrušit rozpracovanou změnu</button>
  </div>
 </section>
 <p v-if="!groups.length" class="if-success">Žádné nové otázky k vyplnění.</p>
 <details v-if="savedQuestions.length" class="if-secondary">
  <summary>Upravit uložené odpovědi ({{savedQuestions.length}})</summary>
  <details v-for="q in savedQuestions" :key="q.id" class="if-secondary">
   <summary>{{q.type==='presence'||q.part==='Celá hodnocená budova'?q.label:q.part}}</summary>
   <div :id="'iq-question-'+q.id" class="iq-question">
   <component :is="q.type==='presence'?'label':'p'" class="iq-instruction" :for="q.type==='presence'?'iq-saved-'+q.id:undefined">{{q.instruction || q.label}}</component>
   <QuestionReferences v-if="!hasPlanPicker(q)" :project-id="doc.id" :references="q.references" @preview="previewReference"/>
   <select v-if="q.type==='presence'" :id="'iq-saved-'+q.id" :value="presenceValue(q)" @change="presenceInput(q,$event)">
    <option value="yes">Ano, alespoň v části budovy</option>
    <option value="no">Ne, nikde v budově</option>
    <option value="estimate">Použít odhad</option>
    <option v-if="value(q)===null" value="unknown" disabled>Zatím nezjištěno</option>
   </select>
   <template v-else-if="q.requirement_id==='identity.address'">
    <IntakeLocation :doc="doc" :disabled="busy||dirty||running||working||uploading" @pending="locationPending=$event" @saved="$emit('saved',$event)"/>
    <details v-if="q.map_identity" class="if-secondary"><summary>Připojit další doklad k identifikaci budovy</summary>
     <ClosedAnswer :project-id="doc.id" :question="q" :answer="value(q)" :catalogue="data.picker_catalogue" :documents="data.answer_documents" @changed="set(q,$event)" @upload="uploadAttachment(q,$event)"/>
    </details>
    <ClosedAnswer v-else :project-id="doc.id" :question="q" :answer="value(q)" :catalogue="data.picker_catalogue" :documents="data.answer_documents" @changed="set(q,$event)" @upload="uploadAttachment(q,$event)"/>
   </template>
   <ClosedAnswer v-else :project-id="doc.id" :question="q" :answer="value(q)" :catalogue="data.picker_catalogue" :documents="data.answer_documents" @changed="set(q,$event)" @upload="uploadAttachment(q,$event)"/>
   <details v-if="hasPlanPicker(q)&&!planPickerVisible(q)" class="if-secondary">
    <summary>Zobrazit vyznačené prvky v půdorysech</summary>
    <QuestionReferences :project-id="doc.id" :references="q.references" @preview="previewReference"/>
   </details>
   <button v-if="has(draft,q.id)" type="button" @click="undo(q)">Zrušit rozpracovanou změnu</button>
   </div>
  </details>
 </details>
 <p v-if="working||ready" class="if-explanation" role="status">Ukládám odpovědi…</p>
 <div v-if="blockedAnswers.length" class="source-warning" role="status" aria-label="Co brání zpracování doplnění">
  <strong>Před zpracováním opravte rozepsané odpovědi:</strong>
  <div v-for="answer in blockedAnswers" :key="answer.id"><button type="button" @click="focusQuestion(answer.id)">{{answer.label}}</button><ul><li v-for="message in answer.messages" :key="message">{{message}}</li></ul></div>
 </div>
 </fieldset>
 </template><p v-else-if="data" class="if-explanation">{{data.message}}</p>
 <dialog ref="referenceDialog" class="iq-reference-dialog" aria-labelledby="iq-reference-heading" @close="referenceSheet=null">
  <template v-if="referenceSheet">
   <form method="dialog"><button class="if-dialog-close" autofocus>Zavřít</button></form>
   <h3 id="iq-reference-heading">{{referenceSheet.label}}</h3>
   <p>{{referenceSheet.filename}} · strana {{referenceSheet.page}} · <a :href="originalUrl(referenceSheet)" target="_blank" rel="noopener">Původní dokument ↗</a></p>
   <QuestionDrawing v-if="imagePreview(referenceSheet)" :project-id="doc.id" :reference="referenceSheet"/>
  </template>
 </dialog>
 </section>`
};
