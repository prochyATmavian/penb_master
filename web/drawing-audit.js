import {ref,watch} from 'vue';
export const DrawingAudit={
  props:['doc'],
  setup(props){
    const audit=ref(null),error=ref('');let token=0;
    watch(()=>[props.doc.id,props.doc.revision],async()=>{
      const id=++token;audit.value=null;error.value='';
      if(!props.doc.reconstruction?.document_recipe)return;
      try{const r=await fetch('/api/projects/'+props.doc.id+'/building/drawing-audit');const d=await r.json();if(!r.ok)throw Error(d.detail);if(id===token)audit.value=d;}
      catch(e){if(id===token)error.value=e.message;}
    },{immediate:true});return{audit,error};
  },
  template:`<section v-if="doc.reconstruction?.document_recipe">
    <p class="source-warning" role="alert" v-if="error">Fyzickou kontrolu se nepodařilo načíst. Model nelze považovat za ověřený: {{error}}</p>
    <div class="source-warning" v-if="audit?.quality_gate?.physical?.applicable" role="status">
      <strong>{{audit.quality_gate.physical.passed?'Fyzická kontrola sestaveného modelu prošla':'Fyzický model má chyby · schválení a výpočet blokované'}}</strong>
      <p v-if="!audit.quality_gate.can_claim_verified_reconstruction">Přepis podkladů zůstává neúplný nebo nejistý. Shoda 1:1 není potvrzená.</p>
      <p v-if="audit.quality_gate.physical.sealing">Prostorové řezy obálkou a pokrytí stěn v hloubce: {{audit.quality_gate.physical.sealing.passed?'prošly':'zbývá opravit'}}. Geometrická kontrola nenahrazuje měření skutečné vzduchotěsnosti.</p>
      <p v-for="i in audit.quality_gate.physical.issues">{{i.message}}</p>
    </div>
    <details class="source-analysis">
    <summary>Přepis výkresů · {{audit?(audit.complete?'posouzený rozsah':'zbývá ověřit'):'kontrola'}}</summary>
    <p v-if="error" role="alert">{{error}}</p><template v-if="audit">
    <p>{{audit.exterior_doors}} vnějších dveří a vrat · {{audit.stairs}} schodišť · {{audit.reviewed_stories.length}} samostatně posouzená podlaží. Uzavřený tepelný objem sám nepotvrzuje úplnost dispozice.</p>
    <p v-if="audit.roof_coverage">Nepokrytý horní povrch bloků: {{audit.uncovered_top_area_m2}} m². Tato kontrola nenahrazuje úplnou přejímku obálky a otvorů.</p>
    <p v-for="r in audit.floor_reviews"><strong>Úroveň {{r.story}}</strong> · {{r.note}}</p>
    <p v-for="s in audit.plan_comparisons"><a :href="s.svg_url" target="_blank">Původní půdorys + přepis ve stejném měřítku · list {{s.page}}</a></p>
    <p class="source-warning" v-for="i in audit.issues">{{i.story?'Úroveň '+i.story+': ':''}}{{i.note}}</p>
    <p class="source-warning" v-for="r in audit.own_feature_residuals">Okolí obsahuje {{r.name}}. Ověřte, zda jde o vynechané křídlo, nebo chybu zarovnání.</p>
    </template></details></section>`
};
