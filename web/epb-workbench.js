import {ref,computed,watch,onUnmounted} from 'vue';

async function api(path,body){
  const response=await fetch('/api'+path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
  const value=await response.json();
  if(!response.ok){const detail=value.detail;throw Error(typeof detail==='string'?detail:Array.isArray(detail)?detail.map(x=>x.msg).join('; '):'Výpočet EPB se nezdařil.');}
  return value;
}

export const EpbWorkbench={
  props:['doc','dirty'],
  setup(props){
    const state=ref(null),error=ref(''),busy=ref(false),caseId=ref('SFHn'),offset=ref(-2),custom=ref(null),customName=ref('');
    let timer,disposed=false;
    const running=computed(()=>state.value?.runs.some(x=>['running','queued'].includes(x.status))||false);
    const latest=computed(()=>state.value?.runs[0]||null);
    const result=computed(()=>latest.value?.status==='complete'?latest.value.result:null);
    const number=x=>Number(x).toLocaleString('cs-CZ',{maximumFractionDigits:2});
    async function load(){
      clearTimeout(timer);const id=props.doc.id,revision=props.doc.revision;
      try{
        const value=await api(`/projects/${id}/penb/epb`);
        if(disposed||props.doc.id!==id||props.doc.revision!==revision)return;
        state.value=value;
        if(running.value)timer=setTimeout(load,1500);
      }catch(e){if(!disposed&&props.doc.id===id)error.value=e.message;}
    }
    watch(()=>[props.doc.id,props.doc.revision],()=>{clearTimeout(timer);state.value=null;error.value='';custom.value=null;customName.value='';load();},{immediate:true});
    onUnmounted(()=>{disposed=true;clearTimeout(timer);});
    async function run(){
      busy.value=true;error.value='';
      try{
        if(props.dirty)throw Error('Nejprve uložte změny projektu.');
        if(caseId.value==='custom'&&!custom.value)throw Error('Vyberte JSON s úplným vlastním zadáním, nebo požádejte Codex o jeho sestavení.');
        await api(`/projects/${props.doc.id}/penb/epb/run`,{revision:props.doc.revision,case_id:caseId.value,
          case:caseId.value==='custom'?custom.value:null,heating_offset_k:Number(offset.value),acknowledgement:'research_not_penb'});
        await load();
      }catch(e){error.value=e.message;}finally{busy.value=false;}
    }
    async function upload(event){
      const file=event.target.files?.[0];if(!file)return;error.value='';
      try{
        if(file.size>10*1024*1024)throw Error('Vstupní JSON může mít nejvýše 10 MB.');
        const data=JSON.parse(await file.text());custom.value=data.case||data;customName.value=file.name;caseId.value='custom';
      }catch(e){error.value='Vstup nelze načíst: '+e.message;}finally{event.target.value='';}
    }
    return{state,error,busy,caseId,offset,customName,running,latest,result,number,run,upload};
  },
  template:`<section class="epb-workbench" aria-label="Výzkumný výpočet EPB Center">
    <div class="eyebrow">EPB CENTER · VÝPOČET PODLE TABULEK</div>
    <h3>Výzkumný výpočet a teplotní útlum</h3>
    <p>Roční přepočet 8760 hodin bez čekání na normové zadání. Příklady EPB mají vlastní geometrii a klima; nejsou modelem této budovy. Pro vlastní budovu může Codex sestavit a nahrát strukturované zadání.</p>
    <p v-if="error" role="alert" class="penb-alert">{{error}}</p>
    <template v-if="state">
      <div class="epb-controls">
        <label>Zadání<select v-model="caseId" :disabled="busy||running"><option v-for="c in state.cases" :key="c.id" :value="c.id" :disabled="!c.available">{{c.label}}</option><option value="custom">Vlastní strukturované zadání</option></select></label>
        <label>Změna nastavení vytápění (K)<input type="number" min="-10" max="5" step="0.5" v-model="offset" :disabled="busy||running"></label>
        <button class="primary" :disabled="busy||dirty||running" @click="run">{{running?'Počítám…':'Spočítat výchozí stav a variantu'}}</button>
      </div>
      <p class="muted">Výstupem je potřeba tepla a chladu. Jednozónové příklady doplňuje výzkumný společný výpočet místností přes příčky; ty se počítají pouze jednou včetně akumulace. Úplný PENB a spotřeba paliva zatím nejsou výstupem.</p>
      <div class="epb-import"><label class="penb-upload">+ Nahrát vlastní vstup JSON<input type="file" accept=".json,application/json" :disabled="busy||running" @change="upload"></label><span>{{customName}}</span><a v-if="caseId!=='custom'" :href="'/api/penb/epb/cases/'+caseId" target="_blank">Otevřít přesné vstupy příkladu ↗</a></div>
      <p v-if="latest&&running" role="status">{{latest.progress}}</p>
      <p v-if="latest?.status==='failed'" role="alert" class="penb-alert">Výpočet se nezdařil: {{latest.error}}</p>
      <template v-if="result">
        <p><b>{{result.input_label}}</b> · {{result.input_origin==='published_epb_example'?'Publikovaný příklad EPB; není to aktuální dům':'Vlastní výzkumné zadání'}} · {{number(result.elapsed_seconds)}} s</p>
        <p v-if="!latest.current_model" class="penb-alert">Projekt se od tohoto běhu změnil; výsledek uchovává původní revizi {{result.revision}}.</p>
        <p v-if="!latest.current_implementation" class="penb-alert">Výpočtová implementace se od tohoto běhu změnila; pro současnou verzi spusťte nový výpočet.</p>
        <p v-if="result.reference_comparison.status==='fail'" class="penb-alert">Přísné porovnání výchozího příkladu s tabulkou: {{result.reference_comparison.failed_checks}} numerických neshod; přesné hodnoty a tolerance jsou v exportovaném výsledku. Dokončený výpočet neznamená splněnou normovou validaci.</p>
        <p v-if="result.reference_comparison.status==='not_available'" class="muted">{{result.reference_comparison.meaning}}</p>
        <p v-if="result.reference_comparison.status==='diagnostic'" class="penb-alert">EPB MuZo používá jiný postup propojení zón. Zde řešíme jednu společnou příčku pro oba prostory; porovnání s roční iterací tabulky je diagnostika, nikoli splněná normová validace.</p>
        <details v-if="result.reference_comparison.differences" class="penb-method"><summary>Číselné rozdíly proti původní roční iteraci EPB</summary><div class="epb-table"><table><thead><tr><th>Zóna</th><th>Teplo EPB (kWh)</th><th>Společný řešič (kWh)</th><th>Rozdíl tepla (kWh)</th><th>Rozdíl chladu (kWh)</th><th>Max. rozdíl teploty (K)</th></tr></thead><tbody><tr v-for="d in result.reference_comparison.differences" :key="d.zone_id"><td>{{d.zone_id}}</td><td>{{number(d.annual_heating_need_kwh.source)}}</td><td>{{number(d.annual_heating_need_kwh.calculated)}}</td><td>{{number(d.annual_heating_need_kwh.difference)}}</td><td>{{number(d.annual_cooling_need_kwh.difference)}}</td><td>{{number(d.maximum_operative_difference_k)}}</td></tr></tbody></table></div></details>
        <div class="epb-totals"><article><small>VÝCHOZÍ POTŘEBA TEPLA</small><strong>{{number(result.baseline.annual_heating_need_kwh)}} kWh/rok</strong></article><article><small>VARIANTA · {{result.heating_offset_k}} K</small><strong>{{number(result.scenario.annual_heating_need_kwh)}} kWh/rok</strong></article><article><small>ZMĚNA POTŘEBY TEPLA</small><strong>{{number(result.heating_change_kwh)}} kWh/rok</strong></article></div>
        <template v-if="result.scenario.zones">
          <h4>Místnosti a předávání tepla</h4>
          <p>{{result.scenario.zones.length}} zóny · {{result.scenario.partitions.length}} sdílené příčky · největší odchylka bilance příčky {{Number(result.scenario.maximum_partition_balance_error_w).toExponential(2)}} W.</p>
          <div class="epb-table"><table><thead><tr><th>Místnost</th><th>Výchozí teplo (kWh/rok)</th><th>Varianta teplo (kWh/rok)</th><th>Varianta chlad (kWh/rok)</th><th>Hodiny nedotápění</th></tr></thead><tbody><tr v-for="(z,i) in result.scenario.zones" :key="z.id"><td>{{z.name}}</td><td>{{number(result.baseline.zones[i].annual_heating_need_kwh)}}</td><td>{{number(z.annual_heating_need_kwh)}}</td><td>{{number(z.annual_cooling_need_kwh)}}</td><td>{{z.unmet_heating_hours}}</td></tr></tbody></table></div>
          <p class="muted">Zóna s vypnutým topením má nulovou dodávku, ale její teplota se počítá z počasí, zisků a sousedních místností. Hodinové toky, akumulace a bilance obou líců příček jsou v partitions.csv v exportu.</p>
        </template>
        <div class="epb-table"><table><thead><tr><th>Měsíc</th><th>Výchozí teplo (kWh)</th><th>Varianta teplo (kWh)</th><th>Varianta chlad (kWh)</th><th v-if="result.scenario.ground">Virtuální teplota podloží (°C)</th></tr></thead><tbody><tr v-for="(m,i) in result.scenario.monthly" :key="m.month"><td>{{m.month}}</td><td>{{number(result.baseline.monthly[i].heating_need_kwh)}}</td><td>{{number(m.heating_need_kwh)}}</td><td>{{number(m.cooling_need_kwh)}}</td><td v-if="result.scenario.ground">{{number(result.scenario.ground.monthly[i].virtual_temperature_c)}}</td></tr></tbody></table></div>
        <p><a class="primary" :href="result.files['replay.zip']">↓ Vstupy, hodinové CSV a výsledky</a> <a class="quiet" :href="result.files['report.html']" target="_blank">Otevřít report ↗</a></p>
        <details class="penb-method"><summary>Původ, předpoklady a omezení tohoto běhu</summary><p v-for="(w,i) in [...result.warnings,...(result.scenario.warnings||[])]" :key="i">{{w}}</p><p>{{state.execution}}</p><p>{{state.license}}</p><p><a :href="state.source_url" target="_blank" rel="noreferrer">Originální postupy a tabulky EPB Center ↗</a></p></details>
      </template>
    </template>
  </section>`
};
