import {ref,watch} from 'vue';

export const ModelDiagnostics={
 props:['doc'],setup(props){
  const data=ref(null),error=ref('');
  async function load(){const id=props.doc.id;try{const r=await fetch(`/api/projects/${id}/model-diagnostics`);if(!r.ok)throw Error('Audit hlášení se nepodařilo načíst.');const value=await r.json();if(props.doc.id===id)data.value=value;}catch(e){error.value=e.message;}}
  watch(()=>[props.doc.id,props.doc.revision],load,{immediate:true});
  const labels={corrected:'Opravené hlášení',estimated:'Pracovní odhad',missing:'Chybějící informace',conflict:'Rozpor podkladů'};
  return {data,error,labels};
 },
 template:`<details v-if="doc.reconstruction?.diagnostic_audit" class="source-analysis reconstruction-review" aria-label="Přezkum hlášení modelu"><summary>Přezkum hlášení modelu · {{data?.items.length||0}} bodů · opraveno {{data?.counts.corrected||0}} · zbývá {{data?.current_errors.length??'…'}}</summary>
 <p v-if="error" role="alert">{{error}}</p><template v-if="data"><p v-if="!data.review_current">Přezkum není aktuální nebo ještě není dokončený. Změna zdrojů či geometrie vyžaduje novou kontrolu.</p><p>Označení odhadu nebo chybějící informace neodstraňuje překážku výpočtu.</p>
 <p>Pracovní odhady: {{data.counts.estimated||0}} · Chybějící informace: {{data.counts.missing||0}} · Rozpory: {{data.counts.conflict||0}}</p>
 <details v-for="(row,index) in data.items" :key="row.issue.id" class="review-item"><summary><span class="pill" :class="'evidence-'+(row.review?.status==='corrected'?'documented':row.review?.status||'missing')">{{labels[row.review?.status]||'K posouzení'}}</span>{{index+1}}. {{row.issue.message}}</summary><template v-if="row.review"><p>{{row.review.note}}</p><p v-if="row.review.value">Pracovní hodnota: {{row.review.value}}</p><p>Další krok: {{row.review.next_action}}</p><p v-if="row.review.source_refs.length">Podklady: <a v-for="ref in row.review.source_refs" :key="ref.asset_id" :href="'/api/projects/'+doc.id+'/assets/'+ref.asset_id" style="margin-right:8px">{{doc.evidence.find(e=>e.id===ref.asset_id)?.filename||ref.asset_id}}</a></p><small v-if="row.review.proof?.kind==='validator'">Opravena kontrola modelu; nejde o stavební úpravu ani potvrzení rozměrů.</small><small v-else-if="row.still_reported">Překážka výpočtu zůstává.</small></template></details>
 <p v-if="data.new_issues.length">Nová hlášení mimo původní přezkum: {{data.new_issues.length}}.</p><a :href="'/api/projects/'+doc.id+'/model-diagnostics'" target="_blank">Úplný audit JSON ↗</a></template></details>`
};
