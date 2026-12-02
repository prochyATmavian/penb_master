import {ref,computed,watch} from 'vue';

export const RoomAlignment={
  props:['doc','busy'],emits:['apply','agent'],
  setup(props,{emit}){
    const audit=ref(null),error=ref(''),loading=ref(false),moving=ref(''),reference=ref(''),source=ref(''),target=ref(''),vertical=ref(false),opened=ref(false),result=ref(null),requestBody=ref(null);
    let generation=0,inputVersion=0;
    const number=(n,d=1)=>new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:d}).format(n);
    async function read(path,body){const r=await fetch(`/api/projects/${props.doc.id}/room-alignment${path}`,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});const data=await r.json();if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Zkontrolujte místnosti a seznamy bodů.');return data;}
    async function inspect(){const token=++generation;result.value=null;requestBody.value=null;audit.value=null;error.value='';loading.value=true;try{const data=await read('');if(token===generation)audit.value=data;}catch(e){if(token===generation)error.value=e.message;}finally{if(token===generation)loading.value=false;}}
    function select(pair){moving.value=pair.rooms[1];reference.value=pair.rooms[0];opened.value=true;source.value='';target.value='';}
    async function preview(){const token=generation,version=inputVersion;error.value='';result.value=null;requestBody.value=null;loading.value=true;try{const body={revision:props.doc.revision,moving_room_ids:[moving.value],reference_room_ids:[reference.value],source_points:JSON.parse(source.value),target_points:JSON.parse(target.value),allow_vertical_shift:vertical.value};const data=await read('/preview',body);if(token===generation&&version===inputVersion){result.value=data;requestBody.value=body;}}catch(e){if(token===generation&&version===inputVersion)error.value=e instanceof SyntaxError?'Body zadejte jako seznamy [[x,y,z],…] v metrech.':e.message;}finally{if(token===generation)loading.value=false;}}
    const plan=computed(()=>{
      if(!result.value)return null;
      const ids=new Set([...result.value.fit.moving_room_ids,...result.value.fit.reference_room_ids]);
      const old=props.doc.rooms.filter(r=>ids.has(r.id)),next=result.value.preview_document.rooms.filter(r=>ids.has(r.id));
      const points=[...old,...next].flatMap(r=>r.polygon),xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
      const x=Math.min(...xs),y=Math.min(...ys),w=Math.max(...xs)-x,h=Math.max(...ys)-y,scale=Math.min(540/Math.max(w,.1),260/Math.max(h,.1));
      const polygon=r=>r.polygon.map(p=>`${30+(p[0]-x)*scale},${290-(p[1]-y)*scale}`).join(' ');
      return {old:old.filter(r=>result.value.fit.moving_room_ids.includes(r.id)).map(r=>({id:r.id,points:polygon(r)})),next:next.map(r=>({id:r.id,points:polygon(r),moving:result.value.fit.moving_room_ids.includes(r.id)}))};
    });
    watch(()=>[props.doc.id,props.doc.revision],()=>{moving.value='';reference.value='';source.value='';target.value='';vertical.value=false;inspect();},{immediate:true});
    watch([moving,reference,source,target,vertical],()=>{result.value=null;requestBody.value=null;inputVersion++;});
    return {audit,error,loading,moving,reference,source,target,vertical,opened,result,requestBody,plan,number,inspect,select,preview,apply:()=>emit('apply',requestBody.value)};
  },
  template:`<section class="source-analysis room-alignment">
    <div class="panel-heading"><div><div class="eyebrow">NÁVAZNOSTI SKENŮ</div><h3>Sedí místnosti k sobě?</h3></div><button class="quiet" @click="$emit('agent')">Vyřešit s Codexem ↗</button></div>
    <p>Posun a natočení místnosti lze opravit podle společných bodů. Mezery mohou odpovídat tloušťce příček; před opravou ověřte skutečné napojení. Oprava mění analytické místnosti, originální 3D podklad zůstává zachovaný.</p>
    <p v-if="error" class="invalid-text" role="alert">{{error}}</p><p v-if="loading">Kontroluji geometrii…</p>
    <template v-if="audit"><div class="alignment-stats"><span><b>{{audit.gaps.length}}</b> dvojic stěn k ověření</span><span><b>{{audit.overlaps.length}}</b> překryvů</span><span><b>{{audit.level_differences.length}}</b> úrovní s rozdíly výšek podlah</span></div>
    <details v-if="audit.gaps.length||audit.overlaps.length"><summary>Nalezená napojení</summary><div class="alignment-list"><button v-for="g in audit.gaps" @click="select(g)"><span>{{g.names.join(' ↔ ')}}</span><small>Mezera {{number(g.gap_m*100)}} cm · délka {{number(g.shared_length_m,2)}} m · ověřit příčku / posun ↗</small></button><button v-for="g in audit.overlaps" @click="select(g)"><span>{{g.names.join(' ↔ ')}}</span><small>Překryv {{number(g.area_m2,3)}} m² · ověřit ↗</small></button></div></details>
    <p v-for="l in audit.level_differences" class="source-warning">Úroveň {{l.story}}: podlahy se liší o {{number(l.spread_m*100)}} cm. Může jít o schodiště, skutečný schod nebo drift; výšky zůstávají zachované.</p></template>
    <details :open="opened" @toggle="opened=$event.target.open"><summary>Zarovnat podle společných bodů</summary><p>Označte nejméně dva stejné fyzické body v obou skenech, ideálně třetí pro kontrolu. Například totožné rohy průchodu. Souřadnice v metrech XYZ, svislá osa Z. Body může připravit Codex z podkladů; protilehlé líce příčky nejsou stejným bodem.</p>
      <div class="field-grid"><label class="field">Posouvaná místnost<select aria-label="Posouvaná místnost" v-model="moving"><option value="">Vybrat místnost</option><option v-for="r in doc.rooms" :value="r.id">{{r.name}} · {{r.id}}</option></select></label><label class="field">Pevná reference<select aria-label="Pevná reference" v-model="reference"><option value="">Vybrat místnost</option><option v-for="r in doc.rooms" :value="r.id">{{r.name}} · {{r.id}}</option></select></label></div>
      <div class="field-grid"><label class="field">Body v posouvaném skenu<textarea aria-label="Body v posouvaném skenu" v-model="source" rows="4" placeholder="[[x,y,z], …]" spellcheck="false"></textarea></label><label class="field">Stejné body v referenci<textarea aria-label="Stejné body v referenci" v-model="target" rows="4" placeholder="[[x,y,z], …]" spellcheck="false"></textarea></label></div>
      <label class="alignment-check"><input type="checkbox" v-model="vertical">Povolit i svislý posun podle těchto bodů</label><button class="quiet" :disabled="busy||loading||!moving||!reference||moving===reference||!source||!target" @click="preview">Spočítat náhled opravy</button>
    </details>
    <div class="alignment-preview" v-if="result"><strong>Náhled · zatím neuloženo</strong><p>Natočení {{number(result.fit.rotation_deg,2)}}° · posun [{{result.fit.translation.map(n=>number(n,3)).join('; ')}}] m · chyba shody {{number(result.fit.rmse_m*1000,1)}} mm. Měřítko 1:1; rozměry a výšky místností zachovány.</p>
      <svg v-if="plan" viewBox="0 0 600 320" role="img" aria-label="Půdorys před a po zarovnání"><polygon v-for="r in plan.old" :points="r.points" class="alignment-before"/><polygon v-for="r in plan.next" :points="r.points" :class="r.moving?'alignment-after':'alignment-reference'"/></svg><div class="alignment-legend"><span>┄ Původní poloha</span><span>● Zarovnaná místnost</span><span>● Pevná reference</span></div>
      <p>Kontrola návrhu: {{result.validation.errors.length}} chyb · {{result.after.overlaps.length}} překryvů. Uložení vytvoří neschválenou revizi; připravenost pro EnergyPlus se kontroluje samostatně.</p><p v-for="e in result.validation.errors.slice(0,3)" class="source-warning">{{e.message}}</p>
      <div class="benchmark-actions"><button class="primary" :disabled="busy||result.revision!==doc.revision" @click="apply">Uložit zarovnání do nové revize</button><button class="quiet" @click="result=null;requestBody=null">Zahodit náhled</button></div>
    </div>
  </section>`
};
