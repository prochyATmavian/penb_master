import {ref,computed,watch} from 'vue';
export const SourceData={
  props:['doc','elementId'],
  setup(props){
    const data=ref(null),error=ref('');let token=0;
    watch(()=>[props.doc.id,props.doc.revision],async()=>{
      const id=++token;data.value=null;error.value='';
      try{const r=await fetch('/api/projects/'+props.doc.id+'/source-data');const d=await r.json();if(!r.ok)throw Error(d.detail);if(id===token)data.value=d;}
      catch(e){if(id===token)error.value=e.message;}
    },{immediate:true});
    const facts=computed(()=>data.value?.facts.filter(f=>!props.elementId||f.element_ids.includes(props.elementId))||[]);
    const constructions=computed(()=>Object.entries(props.doc.construction_inputs?.types||{}).map(([id,t])=>({id,...t})).filter(t=>!props.elementId||facts.value.some(f=>f.targets.some(p=>p.startsWith('/construction_inputs/types/'+t.id+'/')))));
    const assignment=computed(()=>props.doc.construction_inputs?.assignments?.[props.elementId]);
    const constructionState=id=>data.value?.facts.find(f=>f.targets.includes('/construction_inputs/types/'+id+'/u_w_m2k'))?.transfer_label||'Typ bez doloženého přiřazení v tomto modelu';
    const value=v=>v===null?'Neuvedeno':typeof v==='object'?JSON.stringify(v):String(v);
    const sourceUrl=s=>'/api/projects/'+props.doc.id+'/assets/'+s.asset_id+'/preview?page='+s.page;
    return{data,error,facts,value,sourceUrl,constructions,assignment,constructionState};
  },
  template:`<section class="source-analysis source-data" v-if="error||data?.applicable||facts.length">
    <p v-if="error" class="source-warning" role="alert">Přenos údajů nelze ověřit: {{error}}</p>
    <template v-if="data">
    <strong>Podklady → vstupy modelu</strong>
    <p v-if="data.model_context"><b>Modelovaný stav: {{data.model_state==='proposed'?'Návrh':'Stávající stav'}}</b> · {{data.model_context.note}}</p>
    <p v-if="!elementId">Posouzeno {{data.page_counts.reviewed}} / {{data.page_counts.total}} stran. Doloženo a přiřazeno analytickým plochám / parametrům: {{data.counts.documented_used}} · převzato do zadání: {{data.counts.documented_registered||0}} · doloženo, nepřevzato: {{data.counts.documented_unapplied}}.</p>
    <p v-if="!data.ready" class="source-warning">Podklady obsahují neuzavřené údaje nebo rozpory. Schválení a výpočet jsou blokované; podrobnosti jsou uvedené u jednotlivých údajů.</p>
    <p v-if="assignment"><b>Přiřazení skladby: {{assignment.basis==='inferred'?'odvozené · ověřit':'doložené'}}</b> · {{assignment.note}}</p>
    <details v-if="constructions.length" :open="!!elementId">
      <summary>Konstrukční typy z podkladů ({{constructions.length}})</summary>
      <p>Jednotlivě přiřazené typy mají přednost před společnými parametry. Vrstvy jsou zachované od interiéru; operativní výpočet používá ekvivalent U a celkové plošné kapacity. Geometrická tloušťka se tím nemění.</p>
      <article v-for="c in constructions" :key="c.id" style="border-top:1px solid #bbb;padding:10px 0">
        <strong>{{c.name}}</strong><p>U = {{c.u_w_m2k}} W/m²K · {{constructionState(c.id)}}</p>
        <div v-if="c.thickness_resolution" class="source-warning"><b>Rozpor tloušťky je zachován · pracovní řešení</b><p>Nominální označení: {{c.nominal_thickness_m*1000}} mm. Součet úplných vrstev: {{(c.layers.reduce((s,l)=>s+l.thickness_m,0)*1000).toLocaleString('cs-CZ')}} mm. Výpočtový ekvivalent používá všechny vrstvy a samostatně doložené U. Geometrie se tím nemění.</p><p>{{c.thickness_resolution.note}}</p></div>
        <div v-if="c.u_conversion==='energyplus-exterior-door-nominal'" class="source-warning">
          <b>Provozní převod U · neprůsvitná vrata Door</b>
          <p>U z podkladů zůstává {{c.u_w_m2k}} W/m²K.</p><p v-if="data.construction_conversions?.[c.id]?.native_reference">Nominální reference EnergyPlus {{data.construction_conversions[c.id].native_reference.energyplus_version}}: Rsi = {{data.construction_conversions[c.id].native_reference.inside_film_resistance_m2k}}; Rse = {{data.construction_conversions[c.id].native_reference.outside_film_resistance_m2k}} m²K/W.</p>
          <p v-if="data.construction_conversions?.[c.id]">Odpor výplně bez přestupů: {{data.construction_conversions[c.id].layer_resistance_m2k===null?'neuveden':data.construction_conversions[c.id].layer_resistance_m2k.toPrecision(8)}} m²K/W. Zpětně vypočtené nominální U: {{data.construction_conversions[c.id].roundtrip_reference_u_w_m2k}} W/m²K.</p>
          <p>Jde o výslovnou provozní referenci, ne změřené přestupy ani potvrzenou normovou konvenci posudku. Hodinové přestupy počítá solver podle podmínek. {{!c.layers?'Akumulace vrat není doložená; provozní ekvivalent je bez tepelné hmoty.':''}}</p>
        </div>
        <p v-if="!c.layers">Úplná skladba vrstev není uvedena.</p>
        <ol v-else><li v-for="(l,i) in c.layers" :key="i">{{l.name}} · {{(l.thickness_m*1000).toLocaleString('cs-CZ')}} mm · λ {{l.lambda_w_mk}} W/mK · ρ {{l.rho_kg_m3}} kg/m³ · c {{l.c_j_kgk}} J/kgK</li></ol>
        <p>{{c.note}}</p>
      </article>
    </details>
    <details :open="!!elementId">
      <summary>Jednotlivé údaje a jejich skutečné použití ({{facts.length}})</summary>
      <p v-if="!facts.length">Pro tuto část zatím nejsou evidované jednotlivé údaje. To neznamená, že je podklady neobsahují.</p>
      <article v-for="f in facts" :key="f.id" style="border-top:1px solid #bbb;padding:12px 0">
        <strong>{{f.subject}} · {{f.property}}</strong>
        <p><b>{{f.transfer_label}}</b> · {{f.state==='existing'?'Stávající stav':f.state==='proposed'?'Navržený stav':'Stav neurčen'}}</p>
        <p>Hodnota z podkladů: <b>{{value(f.value)}} {{f.value===null?'':f.unit}}</b></p>
        <p v-for="t in f.actual_targets">Vstup backendu {{t.path}}: <b>{{value(t.current_value)}}</b> · {{t.matches?'shoduje se':'neshoduje se / cíl chybí'}}</p>
        <p v-for="t in f.actual_targets.filter(t=>typeof t.effective_value==='number'&&typeof t.current_value==='number'&&t.effective_value!==t.current_value)">Skutečné ekvivalentní U po započtení současné izolace: {{value(t.effective_value)}} W/m²K. Hodnota celé skladby nesmí dostat stejnou izolaci podruhé.</p>
        <p v-if="f.status==='documented'&&!f.targets.length&&f.disposition!=='exclude'">Hodnota je uložená v evidenci, ale není přiřazená výpočetnímu vstupu. Není považovaná za použitou.</p>
        <p>{{f.note}}</p>
        <p v-for="s in f.source_refs"><a :href="sourceUrl(s)" target="_blank">Zdroj · PDF strana {{s.page}} · {{s.locator}}</a></p>
      </article>
    </details>
    <details v-if="!elementId"><summary>Pokrytí všech dodaných dokumentů</summary>
      <p v-for="p in data.pages">{{p.filename}} · {{p.page}} · {{p.status==='unreviewed'?'Zatím neposouzeno':p.status==='deferred'?'Odloženo · neuzavřeno':p.status==='extracted'?'Údaje extrahované':p.status==='excluded'?'Mimo rozsah · zdůvodněno':'Posouzeno bez vstupů modelu'}}<span v-if="p.visual_required"> · vyžaduje vizuální kontrolu</span><span v-if="p.review"> · {{p.review.note}}</span></p>
    </details>
    <p class="muted">Shoda hodnot v backendu neprokazuje správnost přečtení originálu. Tepelné U samo neurčuje skladbu vrstev ani akumulaci.</p>
    </template></section>`
};
