import {computed,ref,watch} from 'vue';

const earthRadius=6378137;
const radians=Math.PI/180;
const initialMap={latitude:49.8,longitude:15.3,radius:310000};
const project=({latitude,longitude})=>[
  earthRadius*longitude*radians,
  earthRadius*Math.asinh(Math.tan(latitude*radians))
];
const fromMap=(x,y)=>({
  latitude:Math.max(48,Math.min(52,Math.atan(Math.sinh(y/earthRadius))/radians)),
  longitude:Math.max(12,Math.min(19,x/earthRadius/radians))
});

export const IntakeLocation={
  props:['doc','disabled'],emits:['saved','pending'],
  setup(props,{emit}){
    const address=ref(''),point=ref(null),map=ref(initialMap),shown=ref(false);
    const matches=ref([]),searching=ref(false),saving=ref(false),imageReady=ref(false);
    const error=ref(''),mapError=ref(false),retry=ref(0);
    let request=0;
    const stored=computed(()=>props.doc.intake_flow?.location);
    const imageUrl=computed(()=>'/api/locations/ortho?'+new URLSearchParams({
      latitude:map.value.latitude.toFixed(6),longitude:map.value.longitude.toFixed(6),radius:map.value.radius,
      ...(retry.value?{retry:retry.value}:{})
    }));
    const marker=computed(()=>{
      if(!point.value)return null;
      const [x,y]=project(point.value),[mapX,mapY]=project(map.value),radius=map.value.radius;
      const left=50+50*(x-mapX)/radius,top=50-50*(y-mapY)/radius;
      return left>=0&&left<=100&&top>=0&&top<=100?{left:left+'%',top:top+'%'}:null;
    });
    const changed=computed(()=>point.value&&(!stored.value||address.value.trim()!==stored.value.address||
      point.value.latitude!==stored.value.latitude||point.value.longitude!==stored.value.longitude));
    watch(()=>!!changed.value||saving.value,value=>emit('pending',value));
    watch(()=>props.doc.id,()=>{
      request++;
      const location=stored.value;
      address.value=location?.address||props.doc.settings?.location_label||'';
      point.value=location||null;
      const center=location||props.doc.settings;
      map.value=center?.latitude!=null?{latitude:center.latitude,longitude:center.longitude,radius:1200}:initialMap;
      matches.value=[];error.value='';searching.value=false;saving.value=false;shown.value=!!location;
    },{immediate:true});
    watch(imageUrl,()=>{imageReady.value=false;mapError.value=false;});
    async function find(){
      const query=address.value.trim();
      if(query.length<2)return;
      const sequence=++request;
      searching.value=true;error.value='';matches.value=[];
      try{
        const response=await fetch('/api/locations/search?'+new URLSearchParams({query}));
        const data=await response.json();
        if(sequence!==request)return;
        if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Adresu se nepodařilo vyhledat.');
        matches.value=data.candidates;
        if(matches.value.length===1)place(matches.value[0]);
        else if(!matches.value.length){shown.value=true;error.value='Adresu jsme nenašli, polohu můžete vybrat přímo na mapě.';}
      }catch(e){if(sequence===request){shown.value=true;error.value=e.message;}}
      finally{if(sequence===request)searching.value=false;}
    }
    function place(candidate){
      address.value=candidate.address;
      matches.value=[];
      const [x,y]=project(candidate);
      map.value={...fromMap(x,y),radius:450};
      shown.value=true;
    }
    function zoom(factor){
      map.value={...map.value,radius:Math.max(80,Math.min(400000,Math.round(map.value.radius*factor)))};
    }
    function pan(horizontal,vertical){
      const [x,y]=project(map.value),distance=map.value.radius*.55;
      map.value={...fromMap(x+horizontal*distance,y+vertical*distance),radius:map.value.radius};
    }
    async function selectPoint(event){
      if(!imageReady.value||props.disabled||saving.value)return;
      const [x,y]=project(map.value),radius=map.value.radius;
      const bounds=event.currentTarget.getBoundingClientRect();
      const dx=event.detail?(2*(event.clientX-bounds.left)/bounds.width-1)*radius:0;
      const dy=event.detail?(1-2*(event.clientY-bounds.top)/bounds.height)*radius:0;
      if(map.value.radius>8000){
        map.value={...fromMap(x+dx,y+dy),radius:Math.max(450,Math.round(radius/5))};
        return;
      }
      const selected=fromMap(x+dx,y+dy);
      point.value={latitude:Number(selected.latitude.toFixed(6)),longitude:Number(selected.longitude.toFixed(6))};
      await save();
    }
    async function save(){
      if(!point.value||!changed.value||props.disabled||saving.value)return;
      const {id,revision}=props.doc;
      error.value='';saving.value=true;
      try{
        const response=await fetch('/api/projects/'+id+'/intake-flow/location',{
          method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({revision,address:address.value.trim(),
            latitude:point.value.latitude,longitude:point.value.longitude})
        });
        const data=await response.json();
        if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Polohu se nepodařilo uložit.');
        if(props.doc.id===id)emit('saved',data);
      }catch(e){if(props.doc.id===id)error.value=e.message;}
      finally{if(props.doc.id===id){saving.value=false;emit('pending',!!changed.value);}}
    }
    return {address,point,map,shown,matches,searching,saving,imageReady,imageUrl,marker,changed,
      error,mapError,retry,stored,find,place,zoom,pan,selectPoint,save};
  },
  template:`<section class="if-location" aria-label="Adresa a poloha budovy">
    <h3>Adresa a poloha budovy</h3>
    <form class="if-location-search" @submit.prevent="find">
      <label>Adresa nebo obec <input v-model="address" maxlength="100" autocomplete="off" placeholder="Například Dolní Jirčany" @change="point&&save()"></label>
      <button :disabled="searching||address.trim().length<2">{{searching?'Hledám…':'Vyhledat na mapě'}}</button>
      <button type="button" v-if="!shown" @click="shown=true">Otevřít mapu</button>
    </form>
    <p v-if="error" class="source-warning" role="alert">{{error}}</p>
    <ul v-if="matches.length" class="if-location-results">
      <li v-for="candidate in matches" :key="candidate.latitude+':'+candidate.longitude"><button type="button" @click="place(candidate)">{{candidate.address}}</button></li>
    </ul>
    <div v-if="shown" class="if-map">
      <p>{{map.radius>8000?'Kliknutím přibližte oblast budovy.':'Klikněte přesně na budovu, případně na její místo u novostavby.'}}</p>
      <div class="if-map-controls" aria-label="Ovládání mapy">
        <button aria-label="Přiblížit mapu" @click="zoom(.5)">+</button><button aria-label="Oddálit mapu" @click="zoom(2)">−</button>
        <button aria-label="Posunout mapu na západ" @click="pan(-1,0)">←</button><button aria-label="Posunout mapu na sever" @click="pan(0,1)">↑</button>
        <button aria-label="Posunout mapu na jih" @click="pan(0,-1)">↓</button><button aria-label="Posunout mapu na východ" @click="pan(1,0)">→</button>
      </div>
      <button type="button" class="if-map-image" :disabled="disabled||saving" aria-label="Vybrat polohu budovy na ortofotu ČÚZK" @click="selectPoint"
        @keydown.left.prevent="pan(-1,0)" @keydown.right.prevent="pan(1,0)" @keydown.up.prevent="pan(0,1)" @keydown.down.prevent="pan(0,-1)">
        <img :key="imageUrl" :src="imageUrl" alt="" @load="imageReady=true;mapError=false" @error="imageReady=false;mapError=true">
        <span v-if="imageReady&&marker" class="if-map-marker" :style="marker" aria-hidden="true"></span>
        <span v-if="imageReady" class="if-map-center" aria-hidden="true">+</span>
        <span v-else-if="!mapError" class="if-map-status">Načítám ortofoto…</span>
      </button>
      <small>Ortofoto © ČÚZK</small>
      <p v-if="mapError" role="alert">Ortofoto se nepodařilo načíst. <button @click="retry++">Načíst znovu</button></p>
    </div>
    <p v-if="point" role="status">{{changed?'Vybraný bod':'Uložená poloha'}} · {{point.latitude.toFixed(6)}}, {{point.longitude.toFixed(6)}}</p>
    <p v-if="stored&&!changed" class="iq-manual-hint">Výběr budovy je uložený a používá se také pro identifikaci PENB. Adresní a katastrální údaje doplníme podle polohy.</p>
    <button v-if="changed" class="primary" :disabled="disabled||saving" @click="save">{{saving?'Ukládám…':'Uložit polohu budovy'}}</button>
  </section>`
};
