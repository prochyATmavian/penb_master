import {ref,computed,watch,onUnmounted} from 'vue';

const ACTIVE=new Set(['queued','running']);
const DOWNLOADS=[['penb.pdf','PENB PDF'],['calculation-annex.pdf','Výpočtová příloha'],
  ['pipeline-readiness.json','Přehled ověření'],['replay.zip','Balíček pro opakování']];

function unique(rows){
  const seen=new Set();
  return rows.filter(row=>{const key=[row.path||row.id||'',row.reason||row.question||''].join(':');if(seen.has(key))return false;seen.add(key);return true;});
}

export function pipelinePresentation(state,doc){
  const runs=Array.isArray(state?.runs)?state.runs:[],latest=runs[0]||null;
  const active=runs.find(row=>ACTIVE.has(row.status))||null;
  const result=latest?.result||null,review=result?.pipeline_readiness||null;
  const workflow=state?.evidence_workflow||{},inputs=workflow.building_inputs||{};
  const current=latest?.revision===doc.revision&&result?.project_id===doc.id&&result?.revision===doc.revision;
  const complete=latest?.status==='complete'&&current&&review?.can_generate_complete_unsigned_penb===true
    &&review?.status==='complete_unsigned_for_specialist_review'&&review?.rendered_current_template_verified===true;
  const blockers=Array.isArray(review?.blockers)?review.blockers:[];
  const freezerIssues=current?unique(blockers.filter(row=>row.id?.startsWith('refrigerated_uem_'))):[];
  const sourceIssues=unique([...(inputs.missing_parameters||[]),...(inputs.conflicts||[]),
    ...blockers.filter(row=>['building_input','legal_scope'].includes(row.scope))]);
  const methodIssues=unique([...(workflow.engine?.unsupported_inputs||[]),
    ...blockers.filter(row=>['engine','calculation'].includes(row.scope)&&!(current&&row.id?.startsWith('refrigerated_uem_')))]);
  const documentIssues=unique(blockers.filter(row=>row.scope==='document'));
  const files=result?.files||{},links=DOWNLOADS.filter(([key])=>typeof files[key]==='string'
    &&files[key].startsWith(`/api/projects/${doc.id}/penb/pipeline/files/`))
    .map(([key,label])=>({key,label:key==='penb.pdf'&&!complete?'Pracovní PDF':label,url:files[key]}));
  const statusFor=id=>{
    if(id==='intake')return workflow.calculation?.ready_for_working_preview?'Podklady připraveny':'Doplnit podklady';
    if(id==='legal_scope')return review?.legal_binding?.assessment_binding_verified?'Prověřeno pro tento běh':'Nastaví a ověří agent';
    if(id==='compile')return result?.geometry?'Geometrie převedena':'Čeká';
    if(id==='references')return result?.reference_calculations?'Reference vypočteny':'Čeká';
    if(id==='annual_balance')return active?'Probíhá výpočet':result?.cases?.actual?'Roční výpočet dokončen':'Čeká';
    if(id==='measures')return result?.document_context?.recommended_package?'Soubor přepočten společně':'Podle výsledku hodnocení';
    if(id==='method_acceptance')return complete?'Ověřeno pro toto zadání':result?'Viz otevřené položky':'Čeká';
    if(id==='document_content')return review?.document_contract?.fields_complete?'Obsah úplný':result?'Viz otevřené položky':'Čeká';
    if(id==='export')return links.length?(complete?'Nepodepsaný PENB připraven':'Pracovní dokument připraven'):'Čeká';
    return 'Čeká';
  };
  return {latest,active,result,current,complete,sourceIssues,methodIssues,documentIssues,freezerIssues,links,
    steps:(state?.steps||[]).map(row=>({id:row.id,title:row.title,status:statusFor(row.id)}))};
}

export const PenbPipeline={
  props:['doc'],
  setup(props){
    const state=ref(null),busy=ref(false),error=ref(''),unavailable=ref(false);
    const view=computed(()=>pipelinePresentation(state.value,props.doc));
    let timer=null,controller=null,generation=0,disposed=false;
    function stop(){clearTimeout(timer);timer=null;controller?.abort();controller=null;}
    async function load(){
      clearTimeout(timer);timer=null;
      if(disposed||!props.doc?.id)return;
      controller?.abort();controller=new AbortController();
      const currentController=controller,id=props.doc.id,revision=props.doc.revision,token=++generation;
      busy.value=true;error.value='';
      const current=()=>!disposed&&token===generation&&props.doc.id===id&&props.doc.revision===revision;
      try{
        const response=await fetch(`/api/projects/${encodeURIComponent(id)}/penb/pipeline`,{signal:currentController.signal});
        if(!current())return;
        if(response.status===404){unavailable.value=true;state.value=null;return;}
        if(!response.ok)throw Error(`Stav postupu PENB se nepodařilo načíst (${response.status}).`);
        const data=await response.json();
        if(!current())return;
        if(data.project_id!==id||data.revision!==revision)throw Error('Stav postupu patří jiné revizi; obnovte jej po uložení projektu.');
        unavailable.value=false;state.value=data;
      }catch(e){if(current()&&e.name!=='AbortError')error.value=e.message;}
      finally{
        if(current()){
          busy.value=false;
          if(!unavailable.value&&view.value.active)timer=setTimeout(load,2500);
        }
      }
    }
    watch(()=>[props.doc?.id,props.doc?.revision],()=>{
      stop();generation++;state.value=null;error.value='';unavailable.value=false;load();
    },{immediate:true});
    onUnmounted(()=>{disposed=true;generation++;stop();});
    return {state,busy,error,unavailable,view,load};
  },
  template:`<section class="penb-note" aria-label="Celý postup od podkladů po PENB">
    <div class="penb-actions"><h3>Od podkladů po PENB</h3><button class="quiet" :disabled="busy" @click="load">{{busy?'Načítám stav…':'Obnovit stav'}}</button></div>
    <p>Codex připraví zadání a spustí výpočet; zde sledujete jeho průběh a zkontrolujete výstup.</p>
    <p v-if="unavailable" class="muted">Přehled nového postupu není v této verzi serveru dostupný; ostatní části PENB můžete dále používat.</p>
    <p v-else-if="!state&&!error" role="status">Načítám zdrojové kroky a poslední běh…</p>
    <p v-if="error" class="penb-alert" role="alert">{{error}}</p>
    <template v-if="state">
      <p v-if="view.active" role="status" aria-live="polite"><strong>{{view.active.status==='queued'?'Výpočet čeká na spuštění':'Výpočet probíhá'}}:</strong> {{view.active.progress||'Příprava aktuálního zadání'}} · revize {{view.active.revision}}</p>
      <p v-if="view.latest?.status==='failed'" class="penb-alert"><strong>Poslední běh se zastavil:</strong> {{view.latest.error||'Podrobnosti prověří agent ve výpočtovém zadání.'}}</p>
      <p v-if="view.complete"><strong>Úplný nepodepsaný PENB k odbornému převzetí.</strong> Kontroly platí pro uvedené zadání; podpis a vydání zajišťuje energetický specialista.</p>
      <p v-else-if="view.result"><strong>Pracovní návrh PENB.</strong> Otevřené podklady nebo výpočtové metody jsou uvedené níže; dokončený běh sám nepotvrzuje úplnost PENB.</p>
      <p v-else-if="!view.active&&!view.latest" class="muted">Tímto postupem ještě nebyl spuštěn výpočet; další krok připraví agent z podkladů budovy.</p>
      <p v-for="issue in view.freezerIssues" :key="issue.reason" class="penb-alert">{{issue.reason}}</p>
      <p v-if="view.result&&!view.current" class="penb-alert">Stažený výsledek patří starší revizi projektu; aktuální budova potřebuje nový výpočet.</p>
      <p v-if="view.result?.implementation_current===false" class="muted">Uložený běh vznikl v jiné verzi aplikace; jeho vlastní podklady, ověření a otisky jsou zachované v balíčku pro opakování.</p>
      <ol class="penb-questions"><li v-for="step in view.steps" :key="step.id"><strong>{{step.title}}</strong> · {{step.status}}</li></ol>
      <div v-if="view.links.length" class="penb-actions"><a v-for="link in view.links" :key="link.key" class="quiet" :href="link.url" :target="link.key.endsWith('.zip')?undefined:'_blank'" rel="noreferrer">{{link.label}} ↗</a></div>
      <details v-if="view.sourceIssues.length" class="penb-method" open><summary>Podklady budovy k doplnění nebo vyjasnění · {{view.sourceIssues.length}}</summary><p v-for="(row,i) in view.sourceIssues.slice(0,15)" :key="i">{{row.reason||row.question}}<small v-if="row.path"> · {{row.path}}</small></p><p v-if="view.sourceIssues.length>15" class="muted">Dalších {{view.sourceIssues.length-15}} konkrétních položek má agent v úplném zdrojovém zadání.</p></details>
      <details v-if="view.methodIssues.length" class="penb-method" open><summary>Výpočtové metody k dokončení nebo ověření · {{view.methodIssues.length}}</summary><p>Tyto položky řeší vývoj a ověření výpočtu; nejde o chybějící dokumentaci vašeho domu.</p><p v-for="(row,i) in view.methodIssues.slice(0,15)" :key="i">{{row.reason}}</p><p v-if="view.methodIssues.length>15" class="muted">Další položky jsou v přehledu ověření tohoto běhu.</p></details>
      <details v-if="view.documentIssues.length" class="penb-method"><summary>Obsah výstupního dokumentu k doplnění · {{view.documentIssues.length}}</summary><p v-for="(row,i) in view.documentIssues.slice(0,15)" :key="i">{{row.reason}}</p></details>
    </template>
  </section>`
};
