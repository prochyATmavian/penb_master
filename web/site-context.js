import {ref,computed,watch,onBeforeUnmount} from 'vue';

async function api(path,method='GET',body){const r=await fetch('/api'+path,{method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});const d=await r.json();if(!r.ok)throw Error(d.detail||'ČÚZK · požadavek selhal');return d;}

function containsPoint(polygon,x,y){
  let inside=false;
  for(let i=0,j=polygon.length-1;i<polygon.length;j=i++){
    const [ax,ay]=polygon[i],[bx,by]=polygon[j];
    if((ay>y)!==(by>y)&&x<(bx-ax)*(y-ay)/(by-ay)+ax)inside=!inside;
  }
  return inside;
}

export const SiteContext={
  props:['doc','jobs','busy','embedded'],emits:['mutate','view','lighting'],
  setup(props,{emit}){
    const state=ref(null),metadata=ref(null),preview=ref(null),scene=ref(null),issue=ref(''),waiting=ref(false);
    const manual=ref('');
    const bundleId=ref(''),targetId=ref(''),front=ref(0),latitude=ref(null),longitude=ref(null),radius=ref(150);
    const date=ref('2026-10-15'),hour=ref(14),options=ref({terrain:true,neighbors:true,canopy:true,ortho:true}),shade=ref(null),lightingBusy=ref(false);
    let timer,token=0,loadToken=0;
    const job=computed(()=>props.jobs?.find(j=>j.kind==='map-context'&&(!j.project_id||j.project_id===props.doc.id)));
    const registration=computed(()=>preview.value?.registration||state.value?.context?.registration);
    const footprint=computed(()=>preview.value?.scene.own_footprint_sjtsk||scene.value?.own_footprint_sjtsk||[]);
    const extent=computed(()=>metadata.value?.manifest.datasets.terrain.extent);
    const points=poly=>poly.map(([x,y])=>[(x-extent.value.xmin)/(extent.value.xmax-extent.value.xmin)*1200,(extent.value.ymax-y)/(extent.value.ymax-extent.value.ymin)*1200].join(',')).join(' ');
    const planBox=computed(()=>{const p=metadata.value?.buildings.find(b=>b.id===targetId.value)?.polygon;if(!p||!extent.value)return '0 0 1200 1200';const xs=p.map(p=>p[0]),ys=p.map(p=>p[1]),cx=(Math.min(...xs)+Math.max(...xs))/2,cy=(Math.min(...ys)+Math.max(...ys))/2,e=extent.value,scale=1200/(e.xmax-e.xmin),size=Math.max(46,(Math.max(...xs)-Math.min(...xs))*1.3,(Math.max(...ys)-Math.min(...ys))*1.3);return `${(cx-e.xmin)*scale-size/2*scale} ${(e.ymax-cy)*scale-size/2*scale} ${size*scale} ${size*scale}`;});
    const body=()=>({bundle_id:bundleId.value,target_id:targetId.value,front_edge:Number(front.value),...(manual.value.trim()?JSON.parse(manual.value):{})});
    async function openBundle(id){
      if(!id)return;
      metadata.value=await api('/context/bundles/'+id);bundleId.value=id;
      if(!metadata.value.buildings.some(b=>b.id===targetId.value)){
        const {x,y}=metadata.value.manifest.origin;
        const matches=metadata.value.buildings.filter(b=>containsPoint(b.polygon,x,y)&&!b.holes?.some(h=>containsPoint(h,x,y)));
        targetId.value=matches.length===1?matches[0].id:props.embedded?'':metadata.value.buildings[0]?.id||'';
      }
    }
    async function refresh(){const n=++loadToken;try{const s=await api(`/projects/${props.doc.id}/context`);if(n!==loadToken)return;state.value=s;if(s.context){targetId.value=s.context.target_id;front.value=s.context.registration.front_edge;const reg=s.context.registration;manual.value=reg.ground_anchor?JSON.stringify({source_points:reg.source_points,target_points:reg.target_points_sjtsk,ground_anchor:reg.ground_anchor,vertical_offset:reg.vertical_offset_bpv_m},null,2):'';await openBundle(s.context.bundle_id);if(s.current){scene.value=await api(`/projects/${props.doc.id}/context/scene`);latitude.value=scene.value.latitude;longitude.value=scene.value.longitude;queueLight();}}}catch(e){issue.value=e.message;}}
    async function calculate(){waiting.value=true;issue.value='';try{preview.value=await api(`/projects/${props.doc.id}/context/preview`,'POST',{revision:props.doc.revision,...body()});}catch(e){issue.value=e.message;}finally{waiting.value=false;}}
    function apply(){emit('mutate',{route:'apply',body:body()});}
    function load(){issue.value='';emit('mutate',{route:'load',body:{latitude:Number(latitude.value),longitude:Number(longitude.value),radius_m:Number(radius.value)}});}
    function queueLight(){clearTimeout(timer);const seq=++token;lightingBusy.value=true;timer=setTimeout(async()=>{if(!state.value?.current){lightingBusy.value=false;return;}try{const d=await api(`/projects/${props.doc.id}/context/shade?date=${date.value}&hour=${hour.value}&canopy=${options.value.canopy}&neighbors=${options.value.neighbors}&terrain=${options.value.terrain}`);if(seq!==token)return;shade.value=d;emit('lighting',{options:options.value,sun:d.sun});}catch(e){if(seq===token)issue.value=e.message;}finally{if(seq===token)lightingBusy.value=false;}},180);}
    function changeTarget(id){targetId.value=id;preview.value=null;manual.value='';}
    watch(()=>props.doc.id,()=>{state.value=null;scene.value=null;preview.value=null;metadata.value=null;bundleId.value='';targetId.value='';refresh();},{immediate:true});
    watch(()=>[props.doc.id,props.doc.settings?.latitude,props.doc.settings?.longitude].join(':'),()=>{
      const location=props.doc.intake_flow?.location||props.doc.settings||{};
      latitude.value=location.latitude??(props.embedded?null:49.30946);
      longitude.value=location.longitude??(props.embedded?null:16.61595);
    },{immediate:true});
    watch(()=>props.doc.revision,()=>{preview.value=null;refresh();});
    watch(()=>job.value?.status,async()=>{if(job.value?.status==='complete'){try{await openBundle(job.value.result.bundle_id);preview.value=null;}catch(e){issue.value=e.message;}}},{immediate:true});
    watch([front,targetId,manual],()=>preview.value=null);
    watch([date,hour,options],queueLight,{deep:true});
    onBeforeUnmount(()=>{clearTimeout(timer);token++;loadToken++;});
    const fmt=(v,n=1)=>new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:n}).format(v??0);
    return {manual,state,metadata,preview,scene,issue,waiting,bundleId,targetId,front,latitude,longitude,radius,date,hour,options,shade,lightingBusy,job,registration,footprint,points,planBox,calculate,apply,load,changeTarget,fmt};
  },
  template:`<section class="site-context">
    <div class="site-heading"><div><strong>Okolí stavby · ČÚZK</strong><p v-if="scene">{{scene.neighbors}} sousedních budov · {{scene.canopy_patches}} kandidátů vegetace · výřez {{scene.scope_radius_m*2}} × {{scene.scope_radius_m*2}} m</p><p v-else>Ortofoto, terén a výšky okolních objektů ze skutečných veřejných dat.</p></div><button v-if="state?.current" class="primary" @click="$emit('view','context')">Dům v okolí ↗</button></div>
    <p v-if="state?.context&&!state.current" class="source-warning">Dům se změnil. Okolí znovu zarovnejte; staré stínění se nepoužije.</p>
    <div class="site-light" v-if="state?.current">
      <label>Datum<input type="date" aria-label="Datum stínění" v-model="date"></label><label class="site-time">Čas · {{fmt(hour)}} h<input aria-label="Čas stínění" type="range" min="6" max="20" step=".5" v-model.number="hour"></label>
      <span v-if="lightingBusy">Přepočítávám stíny…</span><span v-else-if="shade">Slunce {{fmt(shade.sun.altitude_deg)}}° nad obzorem · azimut {{fmt(shade.sun.azimuth_deg)}}°</span>
      <div class="site-layers"><label><input type="checkbox" v-model="options.neighbors">Sousedé</label><label><input type="checkbox" v-model="options.terrain">Terén okolí</label><label><input type="checkbox" v-model="options.canopy">Vegetace</label><label><input type="checkbox" v-model="options.ortho">Ortofoto</label></div>
      <small>Čas Europe/Prague včetně letního času. Geometrický náhled přímého slunce; vegetace je zde neprůhledná. Ortofoto obsahuje původní fotografické stíny — pro kontrolu živých stínů jej vypněte. Roční výpočet používá samostatný tepelný model; jeho připravenost ukazuje kontrola geometrie.</small>
      <details v-if="shade"><summary>Oslunění prosklení · {{shade.windows.filter(w=>w.sunlit_fraction>0).length}} / {{shade.windows.length}} výplní částečně osluněno</summary><div class="site-window-results"><span v-for="w in shade.windows">{{w.name}}: {{fmt(w.sunlit_fraction*100,0)}} %</span></div><small>9 bodů na tabuli; podíl přímého geometrického oslunění, nikoli solární zisk nebo energetická úspora.</small></details>
    </div>
    <details class="site-registration" :open="embedded||undefined"><summary>{{state?.current?'Zarovnání a zdroje · odchylka '+fmt(registration?.rmse_m,2)+' m':'Načíst a zarovnat mapové okolí'}}</summary>
      <div class="field-grid"><label class="field">Zeměpisná šířka<input type="number" step=".00001" v-model.number="latitude" :readonly="embedded"></label><label class="field">Zeměpisná délka<input type="number" step=".00001" v-model.number="longitude" :readonly="embedded"></label><label class="field">Poloměr · m<input type="number" min="30" max="250" v-model.number="radius"></label></div><button class="quiet" :disabled="busy||latitude==null||longitude==null||job?.status==='running'||job?.status==='queued'" @click="load">Načíst nový výřez ČÚZK</button><p v-if="job">{{job.progress}} <span v-if="job.error">{{job.error}}</span></p>
      <template v-if="metadata"><div class="field-grid"><label class="field">Váš dům<select aria-label="Cílová budova v mapě" :value="targetId" @change="changeTarget($event.target.value)"><option value="" disabled>Vyberte půdorys budovy</option><option v-for="b in metadata.buildings" :value="b.id">{{b.name}} · {{b.id}}</option></select></label><label class="field">Přiřazení uliční hrany<select aria-label="Uliční hrana mapového polygonu" v-model.number="front"><option v-for="i in 4" :value="i-1">Varianta {{i}} / 4</option></select></label></div>
      <svg class="site-plan" :viewBox="planBox" aria-label="Kontrola modelu na ortofotu"><image :href="'/api/context/bundles/'+bundleId+'/ortho.png'" width="1200" height="1200"/><polygon v-for="b in metadata.buildings" :points="points(b.polygon)" :class="{target:b.id===targetId}" @click="changeTarget(b.id)"/><polygon v-if="footprint.length" class="scan-outline" :points="points(footprint)"/></svg>
      <p class="muted">Oranžová: vybraný půdorys ČÚZK. Zelená: model po zarovnání. Kliknutím vyberete budovu. Varianta hrany mění orientaci při zachování měřítka.</p>
      <details><summary>Kontrolní body a výšková kotva · model z výkresů</summary><label class="field">Parametry zarovnání JSON<textarea aria-label="Kontrolní body a výšková kotva" v-model="manual" rows="8" placeholder="source_points, target_points (S-JTSK), ground_anchor (point XYZ, sample_point XY, note)"></textarea></label><small>Vyžaduje skutečně přiřazené rohy v mapě. U výkresů je výška podlahy vůči DMR pracovní předpoklad; uložené body mají přednost před variantou uliční hrany.</small></details><div class="completion-actions"><button class="quiet" :disabled="waiting||busy||!targetId" @click="calculate">Vytvořit náhled zarovnání</button><button class="primary" :disabled="!preview||busy" @click="apply">Uložit pracovní zarovnání</button></div>
      <p v-if="registration">Odchylka {{fmt(registration.rmse_m,2)}} m · sever {{fmt(registration.north_deg)}}° · měřítko 1:1 · výškový posun {{fmt(registration.vertical_offset_bpv_m,2)}} m Bpv. {{registration.height_source}}. Výška ani rohy nejsou kontrolně zaměřené.</p>
      <p v-for="w in preview?.scene.warnings||scene?.warnings" class="muted">{{w}}</p><p>{{metadata.manifest.acquisition_date}}</p><a href="https://www.cuzk.gov.cz/Uvod/Produkty-a-sluzby/Otevrena-data/Otevrena-data-zakladni-informace.aspx" target="_blank" rel="noreferrer">© ČÚZK · CC BY 4.0</a><span v-if="state?.current"> · <a :href="'/api/projects/'+doc.id+'/context/package'">↓ Podklady, zarovnání a stínicí plochy</a></span></template>
    </details><small class="site-attribution">Mapové podklady © ČÚZK · CC BY 4.0 · okolní objemy odvozené v RE:BUILD</small><p class="source-warning" v-if="issue">{{issue}}</p>
  </section>`
};
