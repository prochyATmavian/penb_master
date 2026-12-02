import {ref,computed,watch,nextTick} from 'vue';
import {photoPolygon} from './photo-evidence-display.js';

export const regionColors={marked:'#356c94',heated:'#d65835',indirect:'#b88618',unheated:'#3479b0',unknown:'#777777'};
export function regionRectangle(a,b){
 const left=Math.min(a[0],b[0]),right=Math.max(a[0],b[0]),top=Math.min(a[1],b[1]),bottom=Math.max(a[1],b[1]);
 return (right-left)*(bottom-top)>=.00001?[[left,top],[right,top],[right,bottom],[left,bottom]]:[];
}

const editorIcons={
 select:['M4 3v17l5-5 4 7 3-2-4-7 7-2Z'],
 hand:['M8 13V6a2 2 0 0 1 4 0v6','M12 6V4a2 2 0 0 1 4 0v8','M16 7a2 2 0 0 1 4 0v8c0 4-2 7-6 7h-2c-2 0-3-1-4-3l-4-6a2 2 0 0 1 3-2l1 2'],
 pencil:['m15 5 4 4','m4 20 4-1L20 7a3 3 0 0 0-4-4L4 15Z'],
 rectangle:['M4 5h16v14H4Z'],polygon:['m6 3 15 6-4 12L3 17Z','M6 3v.01M21 9v.01M17 21v.01M3 17v.01'],
 finish:['m5 12 4 4L19 6'],undo:['m9 4-5 5 5 5','M4 9h10a6 6 0 0 1 0 12h-3'],
 minus:['M5 12h14'],plus:['M12 5v14M5 12h14'],fit:['M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5'],
 layers:['m12 3 9 5-9 5-9-5Z','m3 12 9 5 9-5m-18 5 9 5 9-5'],
 list:['M9 5h11M9 12h11M9 19h11M4 5h.01M4 12h.01M4 19h.01'],
 external:['M14 3h7v7m0-7L11 13','M10 3H4v17h17v-6'],close:['m6 6 12 12M6 18 18 6'],
 trash:['M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7']
};
const RegionEditorIcon={props:['name'],setup:()=>({icons:editorIcons}),template:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path v-for="(d,i) in icons[name]" :key="i" :d="d"/></svg>'};

export const IntakeRegions={
 components:{RegionEditorIcon},
 props:['projectId','references','selection','options','label','candidates'],emits:['changed'],
 setup(props,{emit}){
  const pages=computed(()=>(props.references||[]).filter(r=>['plan','drawing'].includes(r.kind)));
  const pageKey=ref(''),mode=ref('select'),category=ref(props.options?.[0]?.id||'marked'),points=ref([]),drag=ref(null),zoom=ref(1),error=ref('');
  const viewport=ref(null),sheet=ref(null),viewportHeight=ref(0),pan=ref(null),manualTools=ref(false),showSelection=ref(false);let suppressClick=false,viewGeneration=0;
  const key=r=>r.asset_id+':'+r.page;
  const page=computed(()=>pages.value.find(r=>key(r)===pageKey.value)||pages.value[0]);
  const regions=computed(()=>props.selection?.regions||[]);
  const current=computed(()=>regions.value.filter(r=>page.value&&r.asset_id===page.value.asset_id&&r.page===page.value.page));
  const candidates=computed(()=>(props.candidates||[]).filter(r=>page.value&&r.asset_id===page.value.asset_id&&r.page===page.value.page&&r.source_sha256===page.value.sha256));
  const selected=c=>regions.value.find(r=>r.candidate_id===c.id);
  function choose(candidate){
   if(mode.value!=='select')return;
   const old=selected(candidate),others=regions.value.filter(r=>r.candidate_id!==candidate.id);
   const mark={id:'selected-'+candidate.id,candidate_id:candidate.id,label:candidate.label,
    asset_id:candidate.asset_id,page:candidate.page,source_sha256:candidate.source_sha256,
    category:category.value,polygon:candidate.polygon};
   emit('changed',{regions:old?.category===category.value?others:[...others,mark]});
  }
  const preview=computed(()=>page.value?'/api/projects/'+props.projectId+'/assets/'+page.value.asset_id+'/preview?page='+page.value.page+'&max_dimension=3000&source_sha256='+page.value.sha256:'');
  const title=c=>(props.options||[]).find(o=>o.id===c)?.label||c;
  const poly=p=>p.map(v=>v.join(',')).join(' ');
  function cancelPan(){pan.value=null;}
  function reset(){points.value=[];drag.value=null;cancelPan();suppressClick=false;error.value='';}
  async function resetView(){
   const generation=++viewGeneration;zoom.value=1;viewportHeight.value=0;
   await nextTick();if(generation!==viewGeneration)return;
   if(viewport.value){viewport.value.scrollLeft=0;viewport.value.scrollTop=0;}
  }
  function choosePage(value){pageKey.value=value;reset();void resetView();}
  watch(()=>props.projectId,()=>{pageKey.value='';manualTools.value=false;showSelection.value=false;reset();void resetView();});
  async function zoomAt(value,event){
   value=Math.max(1,Math.min(6,value));if(value===zoom.value)return;
   const box=viewport.value,generation=++viewGeneration;
   if(!box){zoom.value=value;return;}
   const bounds=box.getBoundingClientRect(),ratio=value/zoom.value;
   const x=event?Math.max(0,Math.min(box.clientWidth,event.clientX-bounds.left-(box.clientLeft||0))):box.clientWidth/2;
   const y=event?Math.max(0,Math.min(box.clientHeight,event.clientY-bounds.top-(box.clientTop||0))):box.clientHeight/2;
   const left=(box.scrollLeft+x)*ratio-x,top=(box.scrollTop+y)*ratio-y;
   const original=sheet.value?.getBoundingClientRect();
   const screenX=bounds.left+(box.clientLeft||0)+x,screenY=bounds.top+(box.clientTop||0)+y;
   const source=original?.width&&original?.height?[(screenX-original.left)/original.width,(screenY-original.top)/original.height]:null;
   if(!viewportHeight.value)viewportHeight.value=box.clientHeight;
   zoom.value=value;await nextTick();
   if(generation!==viewGeneration||box!==viewport.value)return;
   if(source){
    const updated=sheet.value.getBoundingClientRect();
    box.scrollLeft+=updated.left+source[0]*updated.width-screenX;
    box.scrollTop+=updated.top+source[1]*updated.height-screenY;
   }else{box.scrollLeft=left;box.scrollTop=top;}
  }
  function wheel(event){
   const delta=event.deltaY*(event.deltaMode===1?16:event.deltaMode===2?viewport.value?.clientHeight||600:1);
   void zoomAt(zoom.value*Math.exp(-Math.max(-240,Math.min(240,delta))*.005),event);
  }
  function panDown(event){
   if(event.button!==0&&event.button!==1||event.target===event.currentTarget)return;
   suppressClick=false;
   if(event.button!==1&&!['select','pan'].includes(mode.value))return;
   if(event.button===1)event.preventDefault();
   pan.value={id:event.pointerId,x:event.clientX,y:event.clientY,left:event.currentTarget.scrollLeft,top:event.currentTarget.scrollTop,moved:false};
  }
  function panMove(event){
   const start=pan.value;if(!start||start.id!==event.pointerId)return;
   const dx=event.clientX-start.x,dy=event.clientY-start.y;
   if(!start.moved&&Math.hypot(dx,dy)<5)return;
   if(!start.moved){start.moved=true;suppressClick=true;event.currentTarget.setPointerCapture?.(event.pointerId);}
   event.preventDefault();event.currentTarget.scrollLeft=start.left-dx;event.currentTarget.scrollTop=start.top-dy;
  }
  function panUp(event){
   if(!pan.value||pan.value.id!==event.pointerId)return;
   panMove(event);cancelPan();
   if(event.currentTarget.hasPointerCapture?.(event.pointerId))event.currentTarget.releasePointerCapture(event.pointerId);
  }
  function guardClick(event){
   if(!suppressClick)return;
   suppressClick=false;if(event.detail===0)return;
   event.preventDefault();event.stopPropagation();
  }
  function point(event){const box=event.currentTarget.getBoundingClientRect();return [Math.max(0,Math.min(1,(event.clientX-box.left)/box.width)),Math.max(0,Math.min(1,(event.clientY-box.top)/box.height))];}
  function add(polygon){
   if(!page.value||polygon.length<3)return;
   try{polygon=photoPolygon(polygon);}catch(e){error.value=e.message;return;}
   const mark={id:'region-'+Date.now()+'-'+Math.random().toString(36).slice(2,9),asset_id:page.value.asset_id,page:page.value.page,
    source_sha256:page.value.sha256,category:category.value,label:'Oblast '+(regions.value.length+1),polygon};
   emit('changed',{regions:[...regions.value,mark]});reset();
  }
  function down(event){if(mode.value!=='rectangle'||event.button!==0)return;event.preventDefault();event.currentTarget.setPointerCapture?.(event.pointerId);drag.value={start:point(event),end:point(event)};}
  function move(event){if(drag.value)drag.value={...drag.value,end:point(event)};}
  function up(event){if(!drag.value)return;const polygon=regionRectangle(drag.value.start,point(event));drag.value=null;if(polygon.length)add(polygon);}
  function click(event){if(mode.value==='polygon'&&points.value.length<100)points.value=[...points.value,point(event)];}
  function finish(){if(points.value.length>=3)add(points.value);}
  function changeMode(value){mode.value=value;reset();}
  function toggleManual(){manualTools.value=!manualTools.value;if(!manualTools.value&&['rectangle','polygon'].includes(mode.value))changeMode('select');}
  function remove(id){emit('changed',{regions:regions.value.filter(r=>r.id!==id)});}
  function retag(id,value){emit('changed',{regions:regions.value.map(r=>r.id===id?{...r,category:value}:r)});}
  const draft=computed(()=>drag.value?regionRectangle(drag.value.start,drag.value.end):points.value);
  return {pages,page,pageKey,key,choosePage,mode,category,points,zoom,error,regions,current,candidates,selected,choose,preview,title,poly,regionColors,
   viewport,sheet,viewportHeight,pan,manualTools,showSelection,toggleManual,zoomAt,resetView,wheel,panDown,panMove,panUp,cancelPan,guardClick,
   down,move,up,click,finish,changeMode,remove,retag,draft};
 },
 template:`<section class="iq-regions" aria-label="Vyznačení v podkladu">
  <strong>{{label}}</strong>
  <p v-if="error" class="source-warning" role="alert">{{error}}</p>
  <p v-if="!pages.length" class="if-notice">Pro vyznačení není dostupný půdorys. Přidejte jej do podkladů nebo vyberte již vyznačený dokument.</p>
  <template v-else>
   <p v-if="mode==='select'&&!candidates.length" class="if-notice">Plochy tohoto listu zatím nejsou připravené. RE:BUILD je připravuje při zpracování podkladů.</p>
   <div class="iq-region-editor" role="region" aria-label="Editor půdorysu">
   <div class="iq-editor-header">
    <label class="iq-editor-page" title="Půdorys / strana podkladu"><RegionEditorIcon name="layers"/>
     <select aria-label="Půdorys / strana podkladu" :value="key(page)" @change="choosePage($event.target.value)"><option v-for="p in pages" :key="key(p)" :value="key(p)">{{p.label}} · strana {{p.page}}</option></select>
    </label>
    <label class="iq-editor-category" title="Význam vyznačené plochy"><span class="iq-editor-color" :style="{background:regionColors[category]||regionColors.marked}"></span><select aria-label="Význam vyznačené plochy" v-model="category"><option v-for="o in options" :key="o.id" :value="o.id">{{o.label}}</option></select></label>
    <button class="iq-editor-icon iq-editor-inspector-toggle" type="button" aria-label="Zobrazit vybrané plochy" title="Vybrané plochy" :aria-expanded="showSelection" @click="showSelection=!showSelection"><RegionEditorIcon name="list"/><span v-if="regions.length" class="iq-editor-count">{{regions.length}}</span></button>
    <a class="iq-editor-icon" :href="'/api/projects/'+projectId+'/assets/'+page.asset_id+'?page='+page.page" target="_blank" rel="noopener" aria-label="Otevřít původní podklad" title="Otevřít původní podklad"><RegionEditorIcon name="external"/></a>
   </div>
   <div class="iq-editor-dock" role="toolbar" aria-label="Nástroje podkladu" aria-orientation="vertical">
    <button class="iq-editor-icon" type="button" aria-label="Vybrat plochy" title="Vybrat plochy" :aria-pressed="mode==='select'" @click="changeMode('select')"><RegionEditorIcon name="select"/></button>
    <button class="iq-editor-icon" type="button" aria-label="Posunout podklad" title="Posunout podklad" :aria-pressed="mode==='pan'" @click="changeMode('pan')"><RegionEditorIcon name="hand"/></button>
    <span class="iq-editor-divider"></span>
    <button class="iq-editor-icon" type="button" aria-label="Ruční kreslení" title="Ruční kreslení" :aria-expanded="manualTools" @click="toggleManual"><RegionEditorIcon name="pencil"/></button>
    <div v-if="manualTools" class="iq-editor-draw-tools" role="group" aria-label="Ruční kreslení ploch">
     <button class="iq-editor-icon" type="button" aria-label="Obdélník" title="Obdélník" :aria-pressed="mode==='rectangle'" @click="changeMode('rectangle')"><RegionEditorIcon name="rectangle"/></button>
     <button class="iq-editor-icon" type="button" aria-label="Obkreslit plochu" title="Obkreslit plochu" :aria-pressed="mode==='polygon'" @click="changeMode('polygon')"><RegionEditorIcon name="polygon"/></button>
    </div>
    <template v-if="mode==='polygon'"><span class="iq-editor-divider"></span><button class="iq-editor-icon" type="button" aria-label="Uzavřít obrys" title="Uzavřít obrys" :disabled="points.length<3" @click="finish"><RegionEditorIcon name="finish"/></button></template>
    <button v-if="points.length" class="iq-editor-icon" type="button" aria-label="Zpět bod" title="Zpět bod" @click="points=points.slice(0,-1)"><RegionEditorIcon name="undo"/></button>
   </div>
   <div class="iq-editor-zoom" role="toolbar" aria-label="Přiblížení podkladu">
    <button class="iq-editor-icon" type="button" aria-label="Zmenšit" title="Zmenšit" :disabled="zoom<=1" @click="zoomAt(zoom/1.5)"><RegionEditorIcon name="minus"/></button>
    <output class="iq-region-zoom" aria-live="polite" aria-label="Aktuální přiblížení">{{Math.round(zoom*100)}} %</output>
    <button class="iq-editor-icon" type="button" aria-label="Zvětšit podklad" title="Zvětšit podklad" :disabled="zoom>=6" @click="zoomAt(zoom*1.5)"><RegionEditorIcon name="plus"/></button>
    <span class="iq-editor-divider"></span><button class="iq-editor-icon" type="button" aria-label="Obnovit zobrazení" title="Obnovit zobrazení" @click="resetView"><RegionEditorIcon name="fit"/></button>
   </div>
   <div class="iq-editor-status" role="status"><span>{{mode==='select'?'Výběr místností':mode==='pan'?'Posun podkladu':mode==='rectangle'?'Obdélník':'Obkreslení'}}</span><span>{{current.length}}<template v-if="candidates.length"> / {{candidates.length}}</template> vybráno</span></div>
   <aside v-if="showSelection" class="iq-editor-inspector" aria-label="Vybrané plochy">
    <header><strong>Vybrané plochy <span>{{regions.length}}</span></strong><button class="iq-editor-icon" type="button" aria-label="Zavřít vybrané plochy" title="Zavřít" @click="showSelection=false"><RegionEditorIcon name="close"/></button></header>
    <ul v-if="regions.length" class="iq-region-list" aria-label="Vyznačené plochy">
     <li v-for="r in regions" :key="r.id"><span>{{r.label}}<small>Strana {{r.page}}</small></span><select :aria-label="'Režim · '+r.label" :value="r.category" @change="retag(r.id,$event.target.value)"><option v-for="o in options" :key="o.id" :value="o.id">{{o.label}}</option></select><button class="iq-editor-icon" type="button" :aria-label="'Odebrat · '+r.label" title="Odebrat plochu" @click="remove(r.id)"><RegionEditorIcon name="trash"/></button></li>
    </ul><p v-else class="iq-editor-empty">Zatím není vybraná žádná plocha.</p>
   </aside>
   <div ref="viewport" class="iq-region-scroll" :class="{'iq-region-panning':pan?.moved}" :style="{height:viewportHeight?viewportHeight+'px':undefined}" tabindex="0" role="region" aria-label="Podklad: přiblížení a posouvání"
    @wheel.prevent="wheel" @pointerdown="panDown" @pointermove="panMove" @pointerup="panUp" @pointercancel="cancelPan" @lostpointercapture="cancelPan" @click.capture="guardClick"><div class="iq-region-canvas" :style="{width:(zoom*100)+'%'}"><div ref="sheet" class="iq-region-sheet">
    <img :src="preview" :alt="page.label+' · '+page.filename+' · strana '+page.page" draggable="false">
    <svg viewBox="0 0 1 1" preserveAspectRatio="none" role="group" :class="{'iq-region-select':mode==='select','iq-region-pan':mode==='pan'}" :aria-label="'Výběr ploch · '+page.label"
     @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="drag=null" @click="click">
     <polygon v-for="c in candidates" :key="c.id" :points="poly(c.polygon)" :fill="selected(c)?regionColors[selected(c).category]:'#758d9e'" :fill-opacity="selected(c)?'.35':'.12'" :stroke="selected(c)?regionColors[selected(c).category]:'#4c697d'" stroke-width="1.5" vector-effect="non-scaling-stroke"
      :pointer-events="mode==='select'?'auto':'none'" role="button" :tabindex="mode==='select'?0:-1" :aria-label="c.label+' · '+(selected(c)?title(selected(c).category):'režim nezvolen')" :aria-pressed="!!selected(c)"
      @click.stop="choose(c)" @keydown.enter.stop.prevent="choose(c)" @keydown.space.stop.prevent="choose(c)"><title>{{c.label}} · {{selected(c)?title(selected(c).category):'Kliknutím zvolit režim'}}</title></polygon>
     <polygon v-for="r in current.filter(r=>!r.candidate_id)" :key="r.id" :points="poly(r.polygon)" :fill="regionColors[r.category]||regionColors.marked" fill-opacity=".25" :stroke="regionColors[r.category]||regionColors.marked" stroke-width="2" vector-effect="non-scaling-stroke" pointer-events="none"><title>{{title(r.category)}} · {{r.label}}</title></polygon>
     <polyline v-if="draft.length" :points="poly(draft)" :fill="mode==='rectangle'?'#356c9433':'none'" stroke="#264f3b" stroke-width="2" vector-effect="non-scaling-stroke" pointer-events="none"/>
    </svg>
   </div></div></div>
   </div>
   <p class="iq-region-source">{{page.filename}} · strana {{page.page}}<span>Kolečko: zoom · Tažení: posun · Kliknutí: výběr</span></p>
  </template>
 </section>`
};
