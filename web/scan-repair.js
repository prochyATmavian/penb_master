import {ref,computed,watch} from 'vue';

export const ScanRepair={
  props:['doc','busy'],emits:['apply','agent','view-asset','view-photo'],
  setup(props,{emit}){
    const audit=ref(null),result=ref(null),error=ref(''),loading=ref(false),reference=ref(''),sameOutline=ref(false),body=ref(null);let token=0;
    const number=(n,d=1)=>new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:d}).format(n);
    async function read(path='',payload){const r=await fetch(`/api/projects/${props.doc.id}/scan-repair${path}`,payload?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{});const data=await r.json();if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Návrh nelze vytvořit.');return data;}
    watch(()=>[props.doc.id,props.doc.revision],async()=>{const version=++token;result.value=null;body.value=null;error.value='';audit.value=null;loading.value=true;const rooms=[...props.doc.rooms].sort((a,b)=>a.elevation-b.elevation);reference.value=rooms[Math.floor(rooms.length/2)]?.id||'';sameOutline.value=!!props.doc.reconstruction?.scan_repair_history?.length;try{const value=await read();if(version===token)audit.value=value;}catch(e){if(version===token)error.value=e.message;}finally{if(version===token)loading.value=false;}},{immediate:true});
    watch([reference,sameOutline],()=>{result.value=null;body.value=null;});
    async function preview(){loading.value=true;error.value='';result.value=null;const version=token;const request={revision:props.doc.revision,reference_room_id:reference.value,same_outline:sameOutline.value};try{const value=await read('/preview',request);if(version===token&&reference.value===request.reference_room_id&&sameOutline.value===request.same_outline){result.value=value;body.value=request;}}catch(e){if(version===token)error.value=e.message;}finally{if(version===token)loading.value=false;}}
    const latest=computed(()=>result.value||((audit.value?.history.length)?{changes:audit.value.history.at(-1).changes}:null));
    const plan=computed(()=>{
      if(!latest.value)return null;
      const original=new Map(latest.value.changes.map(c=>[c.room_id,c.before_polygon])),after=new Map(latest.value.changes.map(c=>[c.room_id,c.after_polygon]));
      const before=props.doc.rooms.map(r=>({...r,polygon:original.get(r.id)||r.polygon})),next=props.doc.rooms.map(r=>({...r,polygon:after.get(r.id)||r.polygon}));
      const points=[...before,...next].flatMap(r=>r.polygon),xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);const minX=Math.min(...xs),minY=Math.min(...ys),scale=Math.min(260/Math.max(.1,Math.max(...xs)-minX),240/Math.max(.1,Math.max(...ys)-minY));
      const polygon=r=>r.polygon.map(p=>`${20+(p[0]-minX)*scale},${270-(p[1]-minY)*scale}`).join(' ');
      return {before:before.map(r=>({...r,points:polygon(r)})),after:next.map(r=>({...r,points:polygon(r)}))};
    });
    return {audit,result,error,loading,reference,sameOutline,number,preview,latest,plan,body,apply:()=>emit('apply',body.value)};
  },
  template:`<section class="source-analysis scan-repair">
    <div class="panel-heading"><div><div class="eyebrow">OPRAVA SKENU · FOTOGRAFIE + GEOMETRIE</div><h3>Spojit scany jednotlivých pater</h3></div><button class="quiet" @click="$emit('agent')">Posoudit fotografie s Codexem ↗</button></div>
    <p>Codex posoudí skutečné fotografie a zapíše pozorování s odkazem na snímek. Geometrický nástroj navrhne posun a natočení pater podle společného obrysu, zachová rozměry a ukáže zbylé odchylky.</p>
    <p v-if="error" class="invalid-text" role="alert">{{error}}</p><p v-if="loading">Počítám návrh…</p>
    <template v-if="audit"><div class="alignment-stats"><span><b>{{audit.source_scans.length}}</b> skenů</span><span><b>{{audit.internal_features.length}}</b> vnitřních otvorů zachováno</span><span><b>{{audit.issues.filter(i=>i.status==='unresolved').length}}</b> nepřiřazených prvků</span><span><b>{{audit.photo_observations.length}}</b> pozorování fotografií</span></div>
      <p class="source-warning">Jeden podlahový polygon nyní tvoří jednu pracovní zónu. Vnitřní stěny a otvory zůstávají ve zdrojovém modelu; nejsou automaticky převedené na samostatné tepelné místnosti.</p>
      <details v-if="audit.photo_observations.length"><summary>Pozorování skutečných fotografií</summary><p v-for="o in audit.photo_observations">{{o.observation}} <button class="quiet" @click="$emit('view-photo',o.asset_id)">Prohlédnout zdrojovou fotografii ↗</button></p></details>
      <details v-if="audit.internal_features.length"><summary>Vnitřní otvory a vazby na příčky ({{audit.internal_features.length}})</summary><p v-for="f in audit.internal_features">{{f.id}} · {{number(f.width_m,2)}} × {{number(f.height_m,2)}} m · vazba parentIdentifier · odchylka od roviny zdrojové stěny {{number(f.parent_plane_distance_m*1000)}} mm. Geometrie zachována.</p></details>
      <p class="source-warning" v-for="i in audit.issues.filter(i=>i.status==='unresolved')">{{i.id}}: {{i.message}}</p>
      <div class="benchmark-actions"><button class="quiet" v-if="doc.reconstruction.measured_asset_id" @click="$emit('view-asset',doc.reconstruction.measured_asset_id)">Původní naměřené stěny a příčky ↗</button><button class="quiet" v-if="doc.reconstruction.registered_asset_id" @click="$emit('view-asset',doc.reconstruction.registered_asset_id)">Zarovnané stěny a příčky ↗</button></div>
      <details :open="!audit.history.length"><summary>Parametry návrhu zarovnání</summary><div class="field-grid"><label class="field">Pevné referenční patro<select aria-label="Referenční patro opravy" v-model="reference"><option v-for="r in doc.rooms" :value="r.id">Úroveň {{r.story}} · {{r.name}}</option></select></label></div>
      <label class="alignment-check"><input type="checkbox" v-model="sameOutline">Patra mají přibližně stejný vnější obrys</label><button class="quiet" :disabled="busy||loading||!sameOutline||doc.rooms.length<2" @click="preview">Navrhnout zarovnání pater</button></details>
    </template>
    <div class="alignment-preview" v-if="latest"><strong>{{result?'Návrh · zatím neuloženo':'Uložený pracovní návrh · ověřit'}}</strong>
      <div class="alignment-legend"><span v-for="(r,i) in doc.rooms" :style="{color:['#5a8650','#a7794c','#6f879c'][i%3]}">● Úroveň {{r.story}}</span></div><div class="scan-plans" v-if="plan"><div><span>Před zarovnáním</span><svg viewBox="0 0 300 290" role="img" aria-label="Obrysy pater před zarovnáním"><polygon v-for="(r,i) in plan.before" :points="r.points" :stroke="['#5a8650','#a7794c','#6f879c'][i%3]" fill="none" stroke-width="1.5"/></svg></div><div><span>Po zarovnání</span><svg viewBox="0 0 300 290" role="img" aria-label="Obrysy pater po zarovnání"><polygon v-for="(r,i) in plan.after" :points="r.points" :stroke="['#5a8650','#a7794c','#6f879c'][i%3]" fill="none" stroke-width="1.5"/></svg></div></div>
      <p v-for="c in latest.changes">{{doc.rooms.find(r=>r.id===c.room_id)?.name}}: natočení {{number(c.rotation_deg,2)}}° · průměrná neshoda obrysů {{number(c.before.rmse_m*100)}} → {{number(c.after.rmse_m*100)}} cm · největší zbylá odchylka {{number(c.after.max_m*100)}} cm.</p>
      <p>Chyba shody obrysů není přesnost zaměření domu. Měřítko 1:1; výšky a místní odchylky zůstávají zachované. Výsledek vyžaduje vizuální kontrolu.</p>
      <template v-if="result"><p class="source-warning" v-for="e in result.validation.errors">{{e.message}}</p><div class="benchmark-actions"><button class="primary" :disabled="busy||result.revision!==doc.revision" @click="apply">Uložit pracovní opravu do nové revize</button><button class="quiet" @click="result=null;body=null">Zahodit náhled</button></div></template>
    </div>
    <details v-if="audit?.vertical_connections.length"><summary>Návaznosti pro EnergyPlus</summary><p v-for="v in audit.vertical_connections">{{v.lower}} → {{v.upper}}: rozteč podlah {{number(v.floor_spacing_m,3)}} m; mezi mediánem stropu a další podlahou {{number(v.unmodelled_vertical_gap_m*100)}} cm. Vyžaduje ověření stropů a konstrukčních tlouštěk.</p></details>
  </section>`
};
