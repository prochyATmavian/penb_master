import {ref,watch} from 'vue';
export const ScanStairs={
  props:['doc'],
  setup(props){
    const audit=ref(null),error=ref('');let token=0;
    watch(()=>[props.doc.id,props.doc.revision],async()=>{const id=++token;audit.value=null;error.value='';try{const r=await fetch('/api/projects/'+props.doc.id+'/scan-stairs');const d=await r.json();if(!r.ok)throw Error(d.detail);if(id===token)audit.value=d;}catch(e){if(id===token)error.value=e.message;}},{immediate:true});
    return {audit,error,fmt:(n,d=2)=>new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:d}).format(n)};
  },
  template:`<details class="scan-stairs source-analysis" v-if="audit?.detected_count||audit?.levels?.length>1||error" open>
    <summary>Schodiště a propojení podlaží <span v-if="audit">· {{audit.detected_count}} {{audit.source_kind==='calibrated-drawings'?'z výkresů':'kandidátů'}}</span></summary>
    <p v-if="error" role="alert">{{error}}</p><template v-if="audit"><p>{{audit.message}}</p>
      <article v-for="c in audit.connections"><strong>Úroveň {{c.lower_story}} → {{c.upper_story}}</strong><p>Výška mezi podlahami {{fmt(c.rise_m)}} m. {{c.main_detection_id?'Hlavní detekce pokrývá výškovým rozsahem '+fmt(c.box_height_coverage*100,0)+' % této výšky.':'Chybí použitelné rameno.'}} {{c.note}}</p><p v-if="c.modeled_shape">Současný model obsahuje přímé schodiště jako odvozený návrh; celý tvar nebyl změřený z jednotlivých stupňů.</p></article>
      <div v-for="d in audit.detections"><small>Úroveň {{doc.rooms.find(r=>r.id===d.room_id)?.story}} · obal {{d.dimensions.map(n=>fmt(n)).join(' × ')}} m</small><p v-for="f in d.flags" class="source-warning">{{f}}</p></div>
      <p v-for="c in audit.missing_connections" class="source-warning">Úroveň {{c.lower_story}} → {{c.upper_story}}: chybí doložené svislé propojení. Více pater samo neurčuje polohu ani tvar schodiště.</p>
      <article v-for="c in audit.vertical_circulation?.connections"><strong>Úroveň {{c.lower_story}} → {{c.upper_story}} · {{c.status==='estimated'?'odhadnuté rameno':'mesh · ověřit'}}</strong><p>{{c.shape_note}}</p><p>{{c.placement_note}}</p><p class="source-warning">{{c.individual_steps_measured?'Stupně převzaté z meshe; úplnost návaznosti ověřit.':'Počet a rozměry stupňů jsou pracovní odhady.'}} {{c.thermal_status==='operational_estimate'?'Analytický otvor a návaznost zón prošly geometrickou kontrolou. Proudění a nezaměřené detaily jsou odhad.':'Stropní otvor a tepelná vazba nejsou potvrzené.'}}</p></article>
      <details v-if="audit.glb?.sources.length"><summary>Analýza původních GLB · {{audit.glb.sources.length}} scanů</summary><p v-for="s in audit.glb.sources">{{s.filename}} · {{s.readable_stair_meshes}} meshů s opakovanými stupni · {{s.registered?'sesazený':'lokální souřadnice'}}</p><p v-for="c in audit.glb.candidates">{{c.id}}: {{c.kind==='high-wall-space'?'Vysoký prostor; není to měření stupňů':c.kind==='tread-mesh'?'Kandidát podle stupňů meshe':'Pojmenovaný obal; stupně chybí'}}.</p></details>
    </template>
  </details>`
};
