import {ref,computed,watch} from 'vue';

const clone=value=>JSON.parse(JSON.stringify(value));
export const IntakeTechnologies={
 props:['doc','disabled'],emits:['saved','pending'],
 setup(props,{emit}){
  const data=ref(null),draft=ref(null),error=ref(''),notice=ref(''),working=ref(false);let generation=0;
  const changed=computed(()=>!!draft.value&&JSON.stringify(draft.value)!==JSON.stringify(data.value?.value));
  const completed=computed(()=>Object.values(draft.value?.responses||{}).filter(r=>r.presence!==null).length);
  const maxDate=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Prague'}).format(new Date());
  watch(()=>changed.value||working.value,value=>emit('pending',value));
  async function load(){
   const token=++generation;
   try{
    const response=await fetch('/api/projects/'+props.doc.id+'/intake-flow/technologies');const value=await response.json();
    if(!response.ok)throw Error(value.detail||'Přehled technologií nelze načíst.');
    if(token!==generation)return;
    if(changed.value){error.value='Projekt se mezitím změnil. Rozepsané údaje zůstávají zachované; před uložením zkontrolujte aktuální projekt.';return;}
    data.value=value;draft.value=clone(value.value);error.value='';
   }catch(e){if(token===generation)error.value=e.message;}
  }
  watch(()=>props.doc.id,()=>{data.value=null;draft.value=null;error.value='';notice.value='';});
  watch(()=>props.doc.id+':'+props.doc.revision,()=>{if(data.value?.project_id!==props.doc.id||data.value?.revision!==props.doc.revision)void load();},{immediate:true});
  function presence(id,value){draft.value.responses[id]={...draft.value.responses[id],presence:value||null,...(value==='yes'?{}:{kinds:[],scope:''})};}
  function kind(id,key,selected){const current=draft.value.responses[id];current.kinds=selected?[...new Set([...current.kinds,key])]:current.kinds.filter(k=>k!==key);}
  async function save(){
   if(!changed.value||working.value||props.disabled)return;
   const project=props.doc.id;working.value=true;error.value='';notice.value='';
   try{
    const response=await fetch('/api/projects/'+project+'/intake-flow/technologies',{method:'POST',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({...draft.value,revision:data.value.revision,schema_sha256:data.value.schema_sha256})});
    const result=await response.json();if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'Přehled se nepodařilo uložit.');
    if(project!==props.doc.id)return;
    generation++;data.value=result.state;draft.value=clone(result.state.value);emit('saved',result.project);notice.value='Přehled technologií je uložený a připravený pro rozbor podkladů.';
   }catch(e){if(project===props.doc.id)error.value=e.message;}
   finally{working.value=false;}
  }
  async function importFile(event){
   const file=event.target.files?.[0];if(!file)return;
   try{
    const value=JSON.parse(await file.text());
    if(value.format!=='rebuild-technology-inventory-v1'||value.project_id!==props.doc.id||value.schema_sha256!==data.value.schema_sha256)throw Error('Dotazník nepatří k tomuto projektu nebo verzi formuláře.');
    const report=value.value,categories=data.value.categories;
    if(!report?.responses||Object.keys(report.responses).length!==categories.length||categories.some(category=>{
     const item=report.responses[category.id];return !item||![null,'yes','no','unknown'].includes(item.presence)||
      !Array.isArray(item.kinds)||item.kinds.some(key=>!category.kinds.some(option=>option[0]===key))||
      typeof item.scope!=='string'||typeof item.notes!=='string';
    }))throw Error('Dotazník je neúplný nebo obsahuje neplatné kategorie či odpovědi.');
    if(['respondent_name','respondent_role','assessment_state','building_use','operation'].some(key=>typeof report[key]!=='string')||
     !['','specialist','manager','owner','other'].includes(report.respondent_role)||!['unknown','existing','proposed'].includes(report.assessment_state)||
     !(report.observed_on===null||typeof report.observed_on==='string'))throw Error('Neplatné údaje autora nebo stavu budovy v dotazníku.');
    draft.value=clone(value.value);error.value='';notice.value='Odpovědi správce jsou načtené. Zkontrolujte je a uložte přehled.';
   }catch(e){error.value=e.message;}
   finally{event.target.value='';}
  }
  return {data,draft,error,notice,working,changed,completed,maxDate,presence,kind,save,load,importFile};
 },
 template:`<section class="if-technologies" aria-label="Vstupní přehled technologií">
  <header><div><h3>Technologie v budově</h3><p>Vyplní specialista nebo správce podle skutečného vybavení. Dokumentace často tyto informace neobsahuje. Co nevíte, označte „Nevím“.</p></div><span v-if="draft">{{completed}} / {{data.total}}</span></header>
  <p v-if="error" role="alert" class="source-warning">{{error}}</p><p v-if="notice" role="status" class="if-notice">{{notice}}</p>
  <p v-if="!draft&&!error">Načítám přehled technologií…</p>
  <template v-if="draft"><fieldset :disabled="disabled||working">
   <div class="if-tech-metadata">
    <label>Vyplnil(a)<input type="text" v-model="draft.respondent_name" maxlength="200" placeholder="Jméno nebo organizace"></label>
    <label>Role<select v-model="draft.respondent_role"><option value="">Neurčeno</option><option value="specialist">Energetický specialista</option><option value="manager">Správce budovy</option><option value="owner">Vlastník</option><option value="other">Jiná osoba</option></select></label>
    <label>Datum zjištění<input type="date" :max="maxDate" :value="draft.observed_on||''" @input="draft.observed_on=$event.target.value||null"></label>
    <label>Ke kterému stavu se údaje vztahují?<select v-model="draft.assessment_state"><option value="unknown">Zatím neurčeno</option><option value="existing">Skutečné vybavení budovy</option><option value="proposed">Navržené vybavení podle projektu</option></select></label>
    <label>Využití budovy<input type="text" v-model="draft.building_use" maxlength="500" placeholder="Např. byty, kanceláře a provozovna v přízemí"></label>
    <label>Skutečný provoz<input type="text" v-model="draft.operation" maxlength="1000" placeholder="Provozní doby, sezonní užívání, změny proti projektu"></label>
   </div>
   <div class="if-tech-grid"><article v-for="category in data.categories" :key="category.id">
    <header><h4>{{category.label}}</h4><small v-if="data.origins[category.id]">{{data.origins[category.id]}}</small></header>
    <label class="if-tech-presence">Je tato technologie v hodnocené budově?<select :aria-label="category.label+' · přítomnost'" :value="draft.responses[category.id].presence||''" @change="presence(category.id,$event.target.value)"><option disabled value="">Vyberte odpověď</option><option value="yes">Ano, alespoň v části budovy</option><option value="no">Ne, nikde v hodnocené budově</option><option value="unknown">Nevím</option></select></label>
    <template v-if="draft.responses[category.id].presence==='yes'">
     <div class="if-tech-kinds" :aria-label="category.label+' · druhy'"><label v-for="option in category.kinds" :key="option[0]"><input type="checkbox" :checked="draft.responses[category.id].kinds.includes(option[0])" @change="kind(category.id,option[0],$event.target.checked)">{{option[1]}}</label></div>
     <label>Které části budovy obsluhuje?<input type="text" v-model="draft.responses[category.id].scope" maxlength="500" placeholder="Např. celý dům, byty, chodby nebo jen kanceláře"></label>
    </template>
    <label>Poznámka / co chybí zjistit<textarea v-model="draft.responses[category.id].notes" rows="2" maxlength="2000" placeholder="Známé zařízení, provoz, dostupné štítky nebo kontakt na servis"></textarea></label>
   </article></div>
   <div class="if-tech-actions"><button type="button" class="primary" :disabled="!changed||working" @click="save">{{working?'Ukládám…':'Uložit přehled technologií'}}</button>
    <a v-if="!changed" :href="'/api/projects/'+doc.id+'/intake-flow/technologies/questionnaire'" download>Stáhnout vyplnitelný dotazník pro správce</a>
    <span v-else class="if-tech-save-note">Před stažením dotazníku uložte rozepsané údaje.</span>
    <label class="iq-upload-answer">Načíst odpovědi správce<input type="file" accept=".json,application/json" aria-label="Načíst vyplněný dotazník technologií" @change="importFile"></label>
   </div>
  </fieldset></template>
 </section>`
};
