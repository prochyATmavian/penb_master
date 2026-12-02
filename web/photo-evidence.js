import {ref,computed,watch} from 'vue';
import {IntakeModel} from './intake-model.js?v=photo-autosave-1';
import {photoRectangle,photoTarget,targetPhotos,photoPolygon,photoRegion,photoAssignedParts} from './photo-evidence-display.js?v=photo-marks-2';
const empty=()=>({id:'',asset_id:'',part_id:'',target_ids:[],label:'',region:[],model_point:null,note:'',depicted_state:'unknown',missing_kind:null,absent_in_reality:false,origin:'manual'});
const markLabel=a=>a.absent_in_reality?'Chybí ve skutečnosti · ':a.missing_kind?'Chybí v modelu · ':'';
async function api(id,body){
 const url='/api/projects/'+id+'/photo-evidence';
 const response=await fetch(body===undefined?url:url+'?with_state=true',body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const result=await response.json();
 if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:JSON.stringify(result.detail));
 return result;
}
export const PhotoEvidence={
 components:{IntakeModel},props:['doc','busy','dirty','actual'],emits:['saved','pending'],
 setup(props,{emit}){
  const data=ref(null),photoId=ref(''),draft=ref(empty()),guard=ref(null),working=ref(false),error=ref(''),notice=ref(''),marking=ref(''),multiple=ref(false),overview=ref(true),polygonPoints=ref([]),svg=ref(null),drag=ref(null),kind=ref(''),search=ref('');let generation=0;
  const photos=computed(()=>(data.value?.photos||[]).filter(p=>props.actual||!p.actual_state)),photo=computed(()=>photos.value.find(p=>p.id===photoId.value)),target=computed(()=>photoTarget(data.value?.targets,draft.value.part_id));
  const selectedTargetIds=computed(()=>[...new Set((draft.value.target_ids.length?draft.value.target_ids:[draft.value.part_id].filter(Boolean)).map(id=>photoTarget(data.value?.targets,id)?.id||id))]);
  const selectedTargets=computed(()=>selectedTargetIds.value.map(id=>photoTarget(data.value?.targets,id)||{id,label:id,part_ids:[id],context:'Prvek chybí',missing:true}));
  const selectionContext=computed(()=>[...new Set(selectedTargets.value.map(t=>t.context).filter(Boolean))].join(' / '));
  const selectedIds=computed(()=>[...new Set(selectedTargets.value.flatMap(t=>t.part_ids))]),annotations=computed(()=>(data.value?.annotations||[]).filter(a=>!a.archived));
  const own=computed(()=>annotations.value.filter(a=>a.asset_id===photoId.value)),related=computed(()=>targetPhotos(annotations.value,selectedIds.value));
  const assignedIds=computed(()=>photoAssignedParts(annotations.value,photoId.value)),highlightIds=computed(()=>overview.value?assignedIds.value:selectedIds.value);
  const isHost=t=>!['window','door'].includes(draft.value.missing_kind)||['facade','partition'].includes(t.kind);
  const discrepancy=computed(()=>draft.value.absent_in_reality?'absent':draft.value.missing_kind||'');
  async function changeDiscrepancy(value){
   const singleTarget=selectedTargetIds.value.length===1;
   draft.value.missing_kind=value&&value!=='absent'?value:null;
   draft.value.absent_in_reality=value==='absent';
   if(value){
    draft.value.depicted_state='existing';
    multiple.value=false;
    draft.value.target_ids=[];
    if(!singleTarget||!target.value||!isHost(target.value)){
     draft.value.id='';draft.value.part_id='';draft.value.model_point=null;
    }
   }
   overview.value=false;
   await save();
  }
  const targetOptions=computed(()=>{const q=search.value.toLocaleLowerCase('cs');let out=(data.value?.targets||[]).filter(t=>isHost(t)&&(draft.value.missing_kind||!kind.value||t.kind===kind.value)&&(!q||(t.label+' '+t.context+' '+t.part_ids.join(' ')).toLocaleLowerCase('cs').includes(q))).slice(0,120);if(target.value&&!out.includes(target.value))out=[target.value,...out];return out;});
  const disabled=computed(()=>working.value||props.busy||props.dirty),stale=computed(()=>!!guard.value&&!!data.value&&(guard.value.revision!==data.value.revision||guard.value.evidence_sha256!==data.value.evidence_sha256));
  const activeRegion=computed(()=>marking.value==='polygon'?[]:drag.value?photoRectangle(drag.value.a,drag.value.b):draft.value.region);
  function freshGuard(){guard.value=data.value?{revision:data.value.revision,evidence_sha256:data.value.evidence_sha256}:null;}
  function selectPhoto(id){photoId.value=id;draft.value={...empty(),asset_id:id,depicted_state:props.actual?'existing':'unknown'};overview.value=true;marking.value='';polygonPoints.value=[];multiple.value=false;drag.value=null;freshGuard();notice.value='';}
  function newMark(){
   const {missing_kind,absent_in_reality,depicted_state}=draft.value;
   draft.value={...empty(),asset_id:photoId.value,missing_kind,absent_in_reality,depicted_state};
   overview.value=false;marking.value='';polygonPoints.value=[];drag.value=null;notice.value='';freshGuard();
  }
  async function removeTarget(id){
   const ids=selectedTargetIds.value.filter(i=>i!==id);
   const current=own.value.find(a=>a.id===draft.value.id);
   if(!ids.length&&current){await archive(current);return;}
   draft.value.target_ids=ids;
   if(!ids.includes(target.value?.id)){draft.value.part_id=ids[0]||'';draft.value.model_point=null;}
   await save();
  }
  function changeMultiple(){if(multiple.value)draft.value.target_ids=[...selectedTargetIds.value];else{draft.value.target_ids=[];if(!draft.value.part_id)draft.value.model_point=null;}}
  async function chooseTarget(hit){
   if(disabled.value||!hit.part_id)return;
   const t=photoTarget(data.value?.targets,hit.part_id);
   if(!t){error.value='Vyberte konkrétní konstrukci fyzického modelu.';return;}
   if(!isHost(t)){error.value='Vyberte stěnu, ve které prvek chybí.';return;}
   if(multiple.value){
    if(selectedTargetIds.value.includes(t.id)){
     if(!hit.addOnly)await removeTarget(t.id);
     return;
    }
    draft.value.target_ids=[...selectedTargetIds.value,t.id];
   }else if(draft.value.id&&target.value?.id!==t.id){
    const matching=own.value.find(a=>a.current&&photoTarget(data.value.targets,a.part_id)?.id===t.id&&
     (a.missing_kind||null)===draft.value.missing_kind&&!!a.absent_in_reality===draft.value.absent_in_reality&&a.target_ids.length===1);
    if(matching){openAnnotation(matching);return;}
    newMark();
   }
   overview.value=false;draft.value.part_id=hit.part_id;draft.value.model_point=hit.point||null;freshGuard();error.value='';
   await save();
  }
  function openAnnotation(a){
   photoId.value=a.asset_id;
   draft.value={id:a.id,asset_id:a.asset_id,part_id:a.part_id,target_ids:[...(a.target_ids||[])],label:a.label||'',region:JSON.parse(JSON.stringify(a.region)),
    model_point:a.current?a.model_point:null,note:a.note,depicted_state:props.actual?'existing':a.depicted_state,missing_kind:a.missing_kind||null,
    absent_in_reality:!!a.absent_in_reality,use_for_actual_state:!!a.use_for_actual_state,origin:'manual'};
   overview.value=false;multiple.value=(a.target_ids||[]).length>1;marking.value='';polygonPoints.value=[];freshGuard();error.value=a.current?'':a.issues.join(' ');
  }
  async function load(){
   const n=++generation;
   try{
    const d=await api(props.doc.id);if(n!==generation)return;
    data.value=d;if(!guard.value||overview.value)freshGuard();
    if(!photos.value.some(p=>p.id===photoId.value))selectPhoto(photos.value[0]?.id||'');
   }catch(e){if(n===generation)error.value=e.message;}
  }
  watch(()=>props.doc.id,()=>{data.value=null;photoId.value='';draft.value=empty();guard.value=null;});
  watch(()=>props.doc.id+':'+props.doc.revision,()=>{
   if(data.value?.project_id!==props.doc.id||data.value.revision!==props.doc.revision)void load();
  },{immediate:true});
  watch(working,value=>emit('pending',value));
  async function upload(event){
   const files=[...event.target.files||[]];if(!files.length)return;
   working.value=true;error.value='';
   try{
    const id=props.doc.id,before=new Set(photos.value.map(p=>p.id)),form=new FormData();
    files.forEach(f=>form.append('files',f));form.append('role',props.actual?'actual-photo':'photo');
    const r=await fetch('/api/projects/'+id+'/assets',{method:'POST',body:form});const d=await r.json();
    if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:JSON.stringify(d.detail));
    if(id!==props.doc.id)return;
    await load();if(id!==props.doc.id)return;
    emit('saved',d);
    const added=photos.value.find(p=>!before.has(p.id));if(added)selectPhoto(added.id);
    notice.value='Fotografie nahrané.';
   }catch(e){error.value=e.message;}finally{working.value=false;event.target.value='';}
  }
  function acceptWrite(result){
   if(result.document.id!==props.doc.id)return false;
   generation++;data.value=result.state;freshGuard();emit('saved',result.document);
   return true;
  }
  async function save(){
   if(disabled.value||!target.value||!photo.value||marking.value==='polygon')return;
   working.value=true;error.value='';notice.value='';
   try{
    if(stale.value)throw Error('Model nebo fotografie se změnily. Znovu vyberte cílový prvek.');
    const previous=new Set(data.value.annotations.map(a=>a.id));
    const annotation={...draft.value,use_for_actual_state:draft.value.depicted_state==='existing'&&!!(props.actual||draft.value.use_for_actual_state)};
    if(!annotation.id)delete annotation.id;
    const result=await api(props.doc.id,{...guard.value,operation:'upsert',actor:'manual',annotation});
    if(!acceptWrite(result))return;
    const stored=own.value.find(a=>a.id===annotation.id)||own.value.find(a=>!previous.has(a.id));
    if(stored)draft.value.id=stored.id;
    notice.value='Přiřazení uloženo.';
   }catch(e){error.value=e.message;}finally{working.value=false;}
  }
  async function archive(a){
   if(disabled.value)return;
   working.value=true;error.value='';notice.value='';
   try{
    const result=await api(props.doc.id,{revision:data.value.revision,evidence_sha256:data.value.evidence_sha256,operation:'archive',annotation_id:a.id,actor:'manual'});
    if(!acceptWrite(result))return;
    newMark();overview.value=true;notice.value='Přiřazení odebráno.';
   }catch(e){error.value=e.message;}finally{working.value=false;}
  }
  async function restore(a){openAnnotation(a);await save();}
  function point(e){const r=svg.value.getBoundingClientRect();return[Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))];}
  function down(e){if(marking.value!=='rectangle'||disabled.value)return;e.preventDefault();svg.value.setPointerCapture(e.pointerId);const a=point(e);drag.value={a,b:a};}
  function move(e){if(drag.value)drag.value.b=point(e);}
  function up(e){if(!drag.value)return;const region=photoRectangle(drag.value.a,point(e));drag.value=null;if(region.length){draft.value.region=region;marking.value='';void save();}}
  function setDrawing(mode){overview.value=false;marking.value=marking.value===mode?'':mode;polygonPoints.value=[];drag.value=null;error.value='';}
  function polygonClick(e){if(marking.value!=='polygon'||disabled.value)return;if(polygonPoints.value.length>=100){error.value='Obrys má nejvýše 100 bodů.';return;}polygonPoints.value=[...polygonPoints.value,point(e)];}
  function finishPolygon(){try{draft.value.region=photoPolygon(polygonPoints.value);marking.value='';polygonPoints.value=[];error.value='';void save();}catch(e){error.value=e.message;}}
  function wholeImage(){draft.value.region=[];marking.value='';polygonPoints.value=[];drag.value=null;void save();}
  const poly=points=>points.map(p=>p.join(',')).join(' ');
  return{discrepancy,changeDiscrepancy,markLabel,photoRegion,assignedIds,highlightIds,overview,selectionContext,multiple,polygonPoints,selectedTargetIds,selectedTargets,removeTarget,changeMultiple,setDrawing,polygonClick,finishPolygon,wholeImage,data,photoId,photo,photos,draft,working,error,notice,marking,svg,drag,kind,search,target,targetOptions,selectedIds,annotations,own,related,disabled,stale,activeRegion,selectPhoto,newMark,chooseTarget,openAnnotation,load,upload,save,archive,restore,point,down,move,up,poly};
 },
 template:`<section class="photo-evidence" aria-label="Fotografie a jejich místa v modelu"><div class="pm-heading"><h3>Fotografie a 3D model</h3><label class="pm-upload">＋ Nahrát fotografie<input aria-label="Nahrát fotografie budovy" type="file" multiple accept=".jpg,.jpeg,.png,.webp,.heic,.heif" :disabled="disabled" @change="upload"></label></div><p v-if="error" role="alert" class="source-warning">{{error}}</p><p v-if="working||notice" role="status">{{working?'Ukládám…':notice}}</p><p v-if="stale" class="source-warning">Podklady se změnily. Před uložením znovu vyberte cílový prvek.</p>
 <div class="pm-gallery" aria-label="Nahrané fotografie"><button v-for="p in photos" :key="p.id" :aria-pressed="p.id===photoId" :aria-label="'Otevřít fotografii '+p.filename" :disabled="working" @click="selectPhoto(p.id)"><img :src="p.preview_url" alt=""><span>{{p.filename}}</span><small>{{annotations.filter(a=>a.asset_id===p.id).length}} přiřazení{{related.has(p.id)?' · vybraný prvek':''}}</small></button><p v-if="!photos.length">Nahrajte fotografie z obhlídky. Model je připravený k výběru konstrukcí.</p></div>
 <div v-if="photo" class="pm-pair"><section class="pm-photo"><h4>1. Fotografie <span v-if="photo">· {{photo.filename}}</span></h4><template v-if="photo"><div class="pm-mark-tools"><button :aria-pressed="marking==='polygon'" :disabled="disabled" @click="setDrawing('polygon')">Obkreslit plochu</button><button :aria-pressed="marking==='rectangle'" :disabled="disabled" @click="setDrawing('rectangle')">Obdélník</button><button :disabled="!draft.region.length && !marking" @click="wholeImage">Celý snímek</button><template v-if="marking==='polygon'"><button :disabled="polygonPoints.length<3" @click="finishPolygon">Uzavřít obrys</button><button :disabled="!polygonPoints.length" @click="polygonPoints=polygonPoints.slice(0,-1)">Zpět bod</button></template><button :disabled="disabled" @click="newMark()">Nové přiřazení</button></div><div class="pm-image-stage"><div class="pm-image-box"><img :src="photo.preview_url" :alt="photo.filename"><svg ref="svg" viewBox="0 0 1 1" preserveAspectRatio="none" :class="{'pm-marking':marking}" aria-label="Označení části fotografie" @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="drag=null" @click="polygonClick"><polygon v-for="a in own" :key="a.id" :points="poly(photoRegion(a))" :class="{'pm-region-active':a.id===draft.id,'pm-region-whole':!a.region.length}" vector-effect="non-scaling-stroke" :style="{pointerEvents:marking?'none':a.region.length?'auto':'stroke'}" role="button" :tabindex="marking?-1:0" :aria-label="markLabel(a)+a.target_label+(a.region.length?'':' · Celý snímek')" @click.stop="!working&&openAnnotation(a)" @keydown.enter.stop.prevent="!working&&openAnnotation(a)" @keydown.space.stop.prevent="!working&&openAnnotation(a)"><title>{{a.target_label}}{{a.region.length?'':' · Celý snímek'}}</title></polygon><polygon v-if="activeRegion.length" :points="poly(activeRegion)" class="pm-region-draft" vector-effect="non-scaling-stroke" pointer-events="none"/><polyline v-if="polygonPoints.length" :points="poly(polygonPoints)" class="pm-polygon-preview" vector-effect="non-scaling-stroke" fill="none" pointer-events="none"/><circle v-for="(p,i) in polygonPoints" :key="i" :cx="p[0]" :cy="p[1]" r=".007" fill="#df7928" :style="{pointerEvents:i===0 && polygonPoints.length>2?'auto':'none'}" @click.stop="finishPolygon"/></svg></div></div><p class="pm-hint">{{marking==='polygon'?'Klikáním obkreslete zachycenou část budovy a uzavřete obrys.':marking==='rectangle'?'Tažením vyznačte obdélníkovou oblast.':overview&&own.length?'Uložené prvky jsou zvýrazněné ve3D. Kliknutím otevřete přiřazení.':'Obrys může zahrnovat celou fasádu i několik prvků modelu.'}}</p><p v-if="own.some(a=>!a.region.length)" class="pm-hint pm-whole-scope">Celý snímek · přiřazení bez vyznačeného obrysu.</p><div class="pm-marks" aria-label="Přiřazení této fotografie"><button v-for="a in own" :key="a.id" :aria-pressed="a.id===draft.id" :disabled="working" @click="openAnnotation(a)">{{markLabel(a)}}{{a.target_label}}<small>{{a.current?'':'Znovu ověřit · '}}{{a.resolved_by_repair?'Upraveno ve 3D':a.origin==='ai'?'AI':'Ruční'}}{{a.region.length?'':' · Celý snímek'}}{{a.depicted_state==='unknown'?' · stav neurčen':a.depicted_state==='existing'?' · stávající stav':' · návrh'}}</small></button></div><details v-if="data.annotations.some(a=>a.asset_id===photoId && a.archived)" class="pm-archived"><summary>Odebraná přiřazení</summary><button v-for="a in data.annotations.filter(a=>a.asset_id===photoId && a.archived)" :key="a.id" :disabled="disabled" @click="restore(a)">Obnovit: {{a.target_label}}</button></details></template><div v-else class="pm-empty">Nejdříve nahrajte fotografii.</div></section>
 <section class="pm-model"><h4>2. Co snímek zachycuje<small v-if="overview&&assignedIds.length" class="pm-assigned-count">Přiřazené prvky: {{assignedIds.length}}</small></h4><IntakeModel v-if="doc.building?.parts?.length" :doc="doc" :selection-mode="true" :selected-id="draft.part_id" :highlight-ids="highlightIds" :point-marker="draft.model_point" @select="chooseTarget"/><div v-else class="pm-empty">Nejdříve vytvořte pracovní 3D model v předchozím kroku.</div><form @submit.prevent="save" class="pm-target-form">
 <label>Co chcete označit?<select aria-label="Zachycený nebo chybějící prvek" :value="discrepancy" :disabled="disabled" @change="changeDiscrepancy($event.target.value)"><option value="">Prvek je vidět na fotografii</option><option value="absent">Prvek je v modelu, ve skutečnosti chybí</option><option value="door">Dveře nebo vrata v modelu chybí</option><option value="window">Okno v modelu chybí</option><option value="other">Jiný prvek v modelu chybí</option></select></label>
 <p v-if="draft.missing_kind" class="pm-hint">Označte prvek na fotce a ve 3D vyberte stěnu nebo část budovy, ke které patří.</p>
 <p v-if="draft.absent_in_reality" class="pm-hint">Označte na fotce místo, kde prvek chybí, a vyberte příslušný prvek ve 3D.</p>
 <label v-if="!discrepancy" class="pm-multi"><input type="checkbox" :disabled="disabled" v-model="multiple" @change="changeMultiple">Více prvků / celá fasáda</label><p v-if="multiple" class="pm-hint">Klikáním ve3D přidáváte nebo odebíráte zachycené prvky.</p><div class="pm-filter"><label>Prvky<select aria-label="Druh prvku pro fotografii" v-model="kind"><option value="">Všechny</option><option value="facade">Stěny</option><option value="partition">Příčky</option><option value="window">Okna</option><option value="door">Dveře</option><option value="roof">Střechy</option><option value="slab">Podlahy a stropy</option><option value="stair">Schodiště</option></select></label><label>Najít prvek<input aria-label="Najít prvek fotografie" v-model="search" placeholder="Označení nebo část budovy"></label></div><label>Vybraný prvek<select aria-label="Prvek 3D zachycený fotografií" :value="target?.id||''" :disabled="disabled" @change="chooseTarget({part_id:$event.target.value,addOnly:true})"><option value="">Klikněte na prvek ve3D</option><option v-for="t in targetOptions" :key="t.id" :value="t.id">{{t.kind_label}} · {{t.label}} · {{t.context}}</option></select></label><div v-if="multiple && selectedTargets.length" class="pm-selected-targets"><button v-for="t in selectedTargets" :key="t.id" type="button" :aria-label="'Odebrat z výběru '+t.label" :disabled="disabled" @click="removeTarget(t.id)">{{t.label}} ×</button></div><label v-if="multiple||draft.label">Název plochy<input aria-label="Název zachycené plochy" v-model="draft.label" :disabled="disabled" @change="save" placeholder="Např. čelní fasáda"></label><p v-if="target" class="pm-context"><strong>{{multiple?'Vybrané prvky: '+selectedTargets.length:target.kind_label+' · '+target.label}}</strong><br>{{multiple?selectionContext:target.context}}</p><label v-if="!actual&&!discrepancy">Zachycený stav<select aria-label="Stav budovy na fotografii" v-model="draft.depicted_state" :disabled="disabled" @change="save"><option value="unknown">Neurčeno</option><option value="existing">Stávající stav</option><option value="proposed">Návrh / vizualizace</option></select></label><label>Poznámka<input aria-label="Poznámka k fotografickému přiřazení" v-model="draft.note" :disabled="disabled" @change="save" placeholder="Např. detail rámu okna"></label><div class="pm-save"><button v-if="draft.id && own.some(a=>a.id===draft.id)" type="button" :disabled="disabled" @click="archive(own.find(a=>a.id===draft.id))">Odebrat přiřazení</button></div></form><div v-if="target && related.size" class="pm-related"><small>Fotografie vybraného prvku</small><button v-for="p in photos.filter(p=>related.has(p.id))" :key="p.id" @click="openAnnotation(annotations.find(a=>a.asset_id===p.id&&a.part_ids.some(id=>selectedIds.includes(id))))" :disabled="working">{{p.filename}}</button></div></section></div><small v-if="!actual" class="pm-footnote">Přiřazení nemění rozměry ani materiál. Fotografie stávajícího objektu nepotvrzuje nové konstrukce návrhu.</small></section>`
};
