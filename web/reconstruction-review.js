import { ref,watch } from 'vue';

export const ReconstructionReview={
  props:['doc'],
  setup(props){
    const report=ref(null),error=ref('');let token=0;
    const labels={documented:'Doloženo podkladem',estimated:'Pracovní odhad',missing:'Chybí informace',conflict:'Rozpor podkladů',not_applicable:'Netýká se modelu'};
    watch(()=>props.doc.id+':'+props.doc.revision,async()=>{
      const n=++token;report.value=null;error.value='';
      try{const r=await fetch(`/api/projects/${props.doc.id}/reconstruction-report`),data=await r.json();if(!r.ok)throw Error(data.detail);if(n===token)report.value=data;}
      catch(e){if(n===token)error.value=e.message;}
    },{immediate:true});
    function source(ref){return props.doc.evidence.find(e=>e.id===ref.asset_id)?.filename||ref.asset_id;}
    return {report,error,labels,source};
  },
  template:`<section v-if="report?.materials?.applicable" class="source-analysis"><strong>Materiály modelovaných konstrukcí</strong><p>{{report.materials.complete?'Materiály jsou přiřazené ke všem modelovaným dílům.':'Materiálový model ještě není úplný.'}} Doloženo nebo ručně zadáno {{report.materials.identified}} / {{report.materials.total}} dílů.</p><a :href="'?project='+doc.id+'&view=sources&step=materials'">Ověřit stěny, dveře, okna, podlahy a stropy →</a><p class="muted">Obecný popis, podrobná skladba a skutečné přiřazení mají samostatné ověření.</p></section><section v-if="report?.environment" class="source-analysis environment-assessment">
    <strong>Vnější podmínky · povinná součást modelu</strong>
    <p>{{report.environment.ready_for_energy_interpretation?'Posouzeno a zapojeno do energetických podmínek.':'Posouzení vnějších vlivů není dokončené.'}} Samotný 3D náhled neznamená dokončené energetické posouzení.</p>
    <details><summary>Okolí, klima a půda · {{report.environment.unresolved_topics.length}} oblastí k doplnění</summary>
      <p v-for="item in report.environment.items"><strong>{{item.label}}</strong> · {{item.unreviewed?'Čeká na posouzení':labels[item.status]}}<br>{{item.value||item.uncertainty}}<br><span v-if="item.working_range">Pracovní rozsah: {{item.working_range}}<br></span>Další krok: {{item.next_action}}</p>
      <p><strong>Teploty půdy:</strong> {{report.environment.runtime.ground.reason}}</p>
      <p v-for="blocker in report.environment.blockers" class="source-warning">{{blocker}}</p>
      <a :href="'/api/projects/'+doc.id+'/environment/export'">↓ Přehled vnějších podmínek a nejasností</a>
    </details>
  </section><section v-if="report?.source_coverage?.facades.length" class="source-analysis facade-coverage">
    <strong>Pokrytí fasád a úplnost otvorů</strong>
    <p>{{report.source_coverage.complete_opening_inventory?'Otvory všech úseků posouzené podle zdrojů.':'Seznam oken a dveří není úplný.'}} Chybějící pohled neznamená stěnu bez oken.</p>
    <details><summary>Zdroje a fasády · {{report.source_coverage.incomplete_facades}} úseků s neúplnými otvory</summary>
      <p v-if="!report.source_coverage.current" class="source-warning">Posouzení původu a pokrytí chybí nebo je zastaralé.</p>
      <p v-for="gap in report.source_coverage.known_gaps" class="source-warning">{{gap}}</p>
      <p v-for="face in report.source_coverage.facades"><strong>{{face.direction}} · {{face.length_m.toFixed(1)}} m</strong><br>{{face.observation}}<br>{{face.uncertainty}}<br>Další krok: {{face.next_action}}</p>
      <p v-for="source in report.source_coverage.sources"><strong>{{source.publisher}} · {{source.kind}}</strong><br>Pořízení: {{source.captured||'neověřeno'}} · získáno {{source.retrieved}}<br>{{source.note}}<br><a v-for="url in source.urls" :href="url" target="_blank" rel="noopener noreferrer">Původní zdroj ↗ </a></p>
      <p>{{report.source_coverage.meaning}}</p>
    </details>
  </section><details class="source-analysis reconstruction-review">
    <summary>Podklady, odhady a chybějící informace <span v-if="report">· {{report.counts.estimated}} zapsaných odhadů · {{report.counts.missing-report.unreviewed_topics}} chybějících údajů · {{report.unreviewed_topics}} témat k posouzení</span></summary>
    <p v-if="error" role="alert">{{error}}</p>
    <template v-if="report">
      <p>{{report.scope}}</p>
      <p v-if="report.site_context"><strong>Terén a okolí ČÚZK: {{report.site_context.current?'aktuální pracovní zasazení':report.site_context.status==='stale'?'zastaralé zasazení':'dosud chybí'}}</strong><br>{{report.site_context.limitation}}<span v-if="report.site_context.registration?.ground_anchor"><br>Výškový předpoklad: {{report.site_context.registration.ground_anchor.note}}</span></p>
      <p class="source-warning" v-if="!report.reviewed">Podklady ještě nemají strukturované posouzení Codexem. Níže jsou témata k prověření.</p>
      <p class="source-warning" v-else-if="!report.report_current">Posouzení je zastaralé: model nebo podklady se změnily. Závěry je třeba znovu prověřit.</p>
      <p v-else>Posouzení odpovídá aktuálnímu modelu a podkladům. {{report.inspected_pages.length}} zaznamenaných prohlédnutých stran; správnost interpretace vyžaduje kontrolu.</p>
      <details v-for="item in report.items" :key="item.id" class="review-item">
        <summary><span class="pill" :class="'evidence-'+(item.unreviewed?'not_applicable':item.status)">{{item.unreviewed?'Čeká na posouzení':labels[item.status]}}</span> {{item.description}}</summary>
        <p v-if="item.value"><strong>{{item.value}}</strong></p>
        <p>Nejistota: {{item.uncertainty}}</p><p>Další krok: {{item.next_action}}</p>
        <p v-if="item.element_ids.length">Prvky: {{item.element_ids.join(', ')}}</p>
        <a v-for="ref in item.source_refs" :href="'/api/projects/'+doc.id+'/assets/'+ref.asset_id+'/preview?page='+ref.page" target="_blank">{{source(ref)}} · strana {{ref.page}} ↗ </a>
      </details>
      <details v-if="report.recipe_estimates.length"><summary>Odhady přímo v modelovacím receptu · {{report.recipe_estimates.length}} skupin</summary><p v-for="item in report.recipe_estimates">{{item.reference.observation}}<br>Nejistota: {{item.reference.uncertainty}}</p></details>
      <p>{{report.meaning}}</p><a :href="'/api/projects/'+doc.id+'/reconstruction-report/export'">↓ Stáhnout přehled s odkazy na zdroje</a>
    </template>
  </details>`
};
