import {ref,computed,watch} from 'vue';
export function zoneColors(rooms){return Object.fromEntries(rooms.map((r,i)=>[r.id,`hsl(${(i*137.508)%360},52%,69%)`]));}
export const ZoneEditor={
 props:['doc','rooms','selection','busy','dirty','colors','labels'],emits:['derive','merge','unmerge','selection','select'],
 setup(props,{emit}){
  const preserveParts=ref(false);
  const name=ref('Společná tepelná zóna'),reason=ref('Ruční seskupení; ověřit společný topný okruh a stejný teplotní režim.');
  const groups=computed(()=>props.doc.zoning?.merge_groups||[]);
  function toggle(id){emit('selection',props.selection.includes(id)?props.selection.filter(x=>x!==id):[...props.selection,id]);emit('select',id);}
  const area=r=>{const ring=p=>Math.abs(p.reduce((s,a,i)=>s+a[0]*p[(i+1)%p.length][1]-p[(i+1)%p.length][0]*a[1],0))/2;return ring(r.polygon)-(r.holes||[]).reduce((s,h)=>s+ring(h),0);};
  const fmt=n=>new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:1}).format(n);
  return {preserveParts,name,reason,groups,toggle,area,fmt};
 },
 template:`<section class="zone-editor source-analysis"><div class="site-heading"><div><strong>Tepelné zóny · pracovní návrh</strong><p>Barvy označují jednotlivé odhadované zóny. Stavební příčky zůstávají viditelné i po sloučení.</p></div></div>
 <template v-if="!doc.thermal_zones"><p>Zatím se zobrazují celé zdrojové bloky. Jednotlivé místnosti lze odvodit z uložených příček.</p><button class="primary" v-if="doc.reconstruction?.document_recipe||doc.reconstruction?.roomplan_report" :disabled="busy||dirty" @click="$emit('derive',{})">Vytvořit návrh zón podle příček</button></template>
 <template v-else><p>Název a kód každé zóny jsou napsané přímo na její podlaze; přiblížením je zvětšíte. Můžete diktovat například „sluč Z01 a Z03“. Zóny vyberete kliknutím na podlahu místnosti nebo zaškrtnutím v seznamu. Vybráno: {{selection.length}}. Změna podlaží výběr vymaže.</p>
 <div class="zone-selection-list"><label v-for="r in rooms" :key="r.id" class="zone-choice"><input type="checkbox" :aria-label="'Vybrat zónu '+(labels[r.id]?.code||'')+' · '+r.name" :checked="selection.includes(r.id)" @change="toggle(r.id)"><span class="zone-swatch" :style="{background:colors[r.id]}"></span><span class="zone-choice-name"><b class="zone-code">{{labels[r.id]?.code}}</b> {{r.name}} <small>· {{fmt(area(r))}} m² · odhad / ověřit</small><small v-if="doc.zoning?.composite_zones?.some(g=>g.zone_id===r.id)"> · Složená zóna, původní podlahy a výšky zachované · energetický export zachovává jednotlivé části</small></span><button v-if="groups.some(g=>g.id===r.id)" class="quiet" :disabled="busy||dirty" @click.prevent="$emit('unmerge',r.id)">Rozdělit zpět</button></label></div>
 <div class="field-grid"><label class="field">Název společné zóny<input aria-label="Název společné tepelné zóny" v-model="name" maxlength="100"></label><label class="field">Důvod a předpoklad<input aria-label="Důvod sloučení tepelných zón" v-model="reason" maxlength="2000"></label></div>
 <label class="review-check"><input type="checkbox" v-model="preserveParts">Zachovat různé výšky a podlahy jako složenou zónu · export se skutečnými výškovými částmi</label><button class="primary" :disabled="busy||dirty||selection.length<2||!name.trim()||reason.trim().length<5" @click="$emit('merge',{zone_ids:selection,name:name.trim(),reason:reason.trim(),preserve_level_parts:preserveParts})">Sloučit vybrané zóny</button><button class="quiet" :disabled="!selection.length" @click="$emit('selection',[])">Zrušit výběr</button>
 <p class="muted">Spojujte sousední místnosti s obdobným teplotním režimem. Různé podlahy a výšky zachovejte jako složenou zónu. Jeden topný okruh sám nezaručuje stejnou teplotu. Sloučení předpokládá jeden společný teplotní stav; vnitřní příčky zůstávají v 3D a jejich zjednodušená tepelná kapacita ve výpočtu.</p></template><p v-if="dirty" class="source-warning">Nejprve uložte ostatní změny projektu.</p></section>`
};
