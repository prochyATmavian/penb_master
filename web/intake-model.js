import {ref,computed,watch,onMounted,onUnmounted,nextTick} from 'vue';
import {createScene} from './scene.js?v=intake-map-review-2';
import {photoModelHit} from './photo-evidence-display.js?v=photo-refinement-1';
export const IntakeModel={
 props:['doc','mapCurrent','selectedId','highlightIds','pointMarker','selectionMode'],emits:['element','select'],
 setup(props,{emit}){
  const el=ref(null),floor=ref('all'),shell=ref(true),roof=ref(true),slabs=ref(true),error=ref('');let scene=null,initialized=false;
  const showMap=ref(true),hasMap=computed(()=>!!props.mapCurrent&&!!props.doc.site_context);
  const mapVisible=computed(()=>hasMap.value&&showMap.value);
  const floors=computed(()=>[...new Set(props.doc.rooms.map(r=>r.story).filter(s=>s!=null))].sort((a,b)=>a-b));
  const view=computed(()=>{const rooms=props.doc.rooms.filter(r=>floor.value==='all'||String(r.story)===floor.value),ids=new Set(rooms.map(r=>r.id));return {...props.doc,site_context:mapVisible.value?props.doc.site_context:null,exterior:null,rooms,zone_view:{labels:[],colors:{},selection:[],base_rooms:rooms,groups:[]},building:props.doc.building?{...props.doc.building,parts:props.doc.building.parts.filter(p=>floor.value==='all'||p.room_ids?.some(i=>ids.has(i)))}:null,building_view:{shell:shell.value,partitions:true,slabs:slabs.value,terrain:false,evidence_highlight_ids:props.highlightIds||[],evidence_point:props.pointMarker||null}};});
  function fit(){if(mapVisible.value)scene?.fitSite(225);else scene?.fit();}
  function top(){scene?.top(mapVisible.value?props.doc.site_context.registration.north_deg:0);}
  async function update(){await nextTick();try{scene?.update(view.value,props.selectedId||'',roof.value,mapVisible.value?'context':props.doc.building?'building':'model');if(scene&&!initialized){fit();initialized=true;}error.value='';}catch(e){error.value=e.message;}}
  watch(()=>props.doc.id,()=>{initialized=false;showMap.value=true;});
  watch(mapVisible,()=>{initialized=false;});
  watch(view,update,{deep:!props.selectionMode});watch(roof,update);watch(()=>props.selectedId,()=>{if(props.selectedId&&!view.value.building?.parts.some(p=>p.id===props.selectedId))floor.value='all';update();});
  watch(floor,()=>nextTick(fit));
  onMounted(()=>{try{scene=createScene(el.value,(id,hit)=>{emit('element',id);emit('select',photoModelHit(props.doc.building?.parts,id,hit?.point));});for(const name of ['scene-error','scene-warning'])el.value.addEventListener(name,e=>error.value=e.detail);update();}catch(e){error.value=e.message;}});
  onUnmounted(()=>scene?.destroy());return{el,floor,shell,roof,slabs,floors,error,showMap,hasMap,mapVisible,top,fit,focus:()=>scene?.focusSelection()};
 },
 template:`<section class="if-model">
  <div class="if-model-tools">
   <label v-if="hasMap"><input type="checkbox" v-model="showMap">Mapa ČÚZK</label>
   <label>Podlaží<select aria-label="Podlaží pracovního 3D" v-model="floor"><option value="all">Celá budova</option><option v-for="f in floors" :value="String(f)">{{f}}. NP</option></select></label>
   <label><input type="checkbox" v-model="shell">Obálka</label><label><input type="checkbox" v-model="roof">Střecha</label><label v-if="selectionMode"><input type="checkbox" v-model="slabs">Stropy</label>
   <button @click="top">{{mapVisible?'Sever nahoře':'Shora'}}</button><button @click="fit">Celý model</button><button v-if="selectionMode" :disabled="!selectedId" @click="focus">Přiblížit prvek</button>
  </div>
  <p v-if="error" role="alert">{{error}}</p><div ref="el" class="if-model-canvas"></div>
  <small v-if="mapVisible">Ortofoto a výškopis © ČÚZK</small>
  <small v-else>{{selectionMode?'Klikněte na stěnu, okno nebo dveře. Tažením otáčíte, kolečkem přibližujete.':'Pracovní model z dostupných podkladů. Kliknutím otevřete vlastnosti konstrukce.'}}</small>
 </section>`
};
