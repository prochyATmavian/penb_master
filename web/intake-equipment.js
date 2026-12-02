import {computed} from 'vue';

const number=value=>typeof value==='number'?value:typeof value==='string'&&/^[+-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)$/.test(value.trim())?Number(value.trim().replace(',','.')):NaN;
export const equipmentUnknownNumber=value=>typeof value==='string'&&['-','–','—','?','n/a','neuvedeno','nezjištěno','nevím','není určeno','není zjištěno'].includes(value.trim().toLowerCase());
export function equipmentFields(fields,values={}){
 const result=[],active={};
 for(const field of fields){
  if(field.when_any&&!field.when_any.some(condition=>Object.entries(condition).every(([key,allowed])=>allowed.includes(active[key]))))continue;
  result.push(field);active[field.id]=values[field.id];
 }
 return result;
}
export function equipmentIssues(selection,fields,partial=false){
 const devices=selection?.equipment;
 if(!Array.isArray(devices)||!devices.length)return ['Přidejte alespoň jedno zařízení.'];
 if(devices.length>50)return ['Lze zadat nejvýše 50 zařízení.'];
 return devices.flatMap((device,index)=>equipmentFields(fields,device.values).flatMap(field=>{
  const value=device.values?.[field.id];
  const label='Zařízení '+(index+1)+' · '+field.label;
  if(value==null||value==='')return field.required&&!partial?[label+': vyplňte povinný údaj.']:[];
  if(field.type==='number'){
   if(equipmentUnknownNumber(value))return [];
   const n=number(value);
   return Number.isFinite(n)&&n>=field.min&&n<=field.max&&(!field.integer||Number.isInteger(n))?[]:
    [label+': zadejte '+(field.integer?'celé číslo':'číslo')+' od '+field.min+' do '+field.max+(field.unit?' '+field.unit:'')+', nebo ponechte nezjištěné.'];
  }
  if(field.type==='choice')return field.options.some(option=>option.id===value)?[]:[label+': vyberte možnost z nabídky.'];
  return typeof value==='string'&&!!value.trim()&&value.length<=field.max_length?[]:[label+': zkontrolujte text (nejvýše '+field.max_length+' znaků).'];
 }));
}
export function equipmentReady(selection,fields,partial=false){return !equipmentIssues(selection,fields,partial).length;}
export function equipmentForSave(selection,fields){
 return {equipment:selection.equipment.map(device=>({id:device.id,values:Object.fromEntries(equipmentFields(fields,device.values)
  .filter(field=>device.values[field.id]!=null&&device.values[field.id]!=='')
  .map(field=>[field.id,field.type==='number'&&!equipmentUnknownNumber(device.values[field.id])?number(device.values[field.id]):String(device.values[field.id]).trim()]))}))};
}

export const IntakeEquipment={
 props:['selection','fields','label','defaultKind','estimating'],emits:['changed'],
 setup(props,{emit}){
  const id=()=> 'device-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,9),firstId=id();
  const devices=computed(()=>(props.selection?.equipment??[{id:firstId,values:{}}]).map((device,index)=>
   index===0&&props.defaultKind&&!device.values.kind?{...device,values:{...device.values,kind:props.defaultKind}}:device));
  const inheritedKindLabel=computed(()=>props.fields.find(field=>field.id==='kind')?.options.find(option=>option.id===props.defaultKind)?.label);
  const inheritsKind=(device,index)=>index===0&&!!props.defaultKind&&device.values.kind===props.defaultKind;
  const editableFields=(device,index)=>equipmentFields(props.fields,device.values).filter(field=>field.id!=='kind'||!inheritsKind(device,index));
  function change(index,key,value){const next=devices.value.map((d,i)=>{
   if(i!==index)return d;
   const values={...d.values,[key]:value},allowed=new Set(equipmentFields(props.fields,values).map(f=>f.id));
   return {...d,values:Object.fromEntries(Object.entries(values).filter(([id])=>allowed.has(id)))};
  });emit('changed',{equipment:next});}
  function add(){if(devices.value.length<50)emit('changed',{equipment:[...devices.value,{id:id(),values:{}}]});}
  function remove(index){emit('changed',{equipment:devices.value.filter((d,i)=>i!==index)});}
  const issues=computed(()=>equipmentIssues({equipment:devices.value},props.fields,!!props.estimating));
  return {devices,change,add,remove,equipmentFields,inheritedKindLabel,inheritsKind,editableFields,issues};
 },
 template:`<section class="iq-equipment" :aria-label="label||'Parametry zařízení'">
  <article v-for="(device,index) in devices" :key="device.id" class="iq-equipment-card">
   <header><strong>Zařízení {{index+1}}<template v-if="inheritsKind(device,index)"> · {{inheritedKindLabel}}</template></strong><button type="button" :aria-label="'Odebrat zařízení '+(index+1)" @click="remove(index)">Odebrat</button></header>
   <p v-if="index===0&&defaultKind&&!inheritsKind(device,index)" class="source-warning">Druh tohoto zařízení se liší od zdroje zvoleného výše. Zkontrolujte obě volby; další zdroj lze přidat zvlášť.</p>
   <div class="iq-equipment-fields"><label v-for="field in editableFields(device,index)" :key="field.id" :class="{'iq-equipment-notes':field.id==='notes'}"><span>{{field.label}}<template v-if="field.unit"> ({{field.unit}})</template><template v-if="field.required&&!estimating"> *</template></span>
    <select v-if="field.type==='choice'" :aria-label="field.label+' · zařízení '+(index+1)" :value="device.values[field.id]||''" @change="change(index,field.id,$event.target.value)"><option value="">Nezjištěno</option><option v-for="option in field.options" :key="option.id" :value="option.id">{{option.label}}</option></select>
    <textarea v-else-if="field.id==='notes'" :aria-label="field.label+' · zařízení '+(index+1)" :maxlength="field.max_length" :value="device.values[field.id]||''" rows="3" @input="change(index,field.id,$event.target.value)"></textarea>
    <input v-else type="text" :aria-label="field.label+' · zařízení '+(index+1)" :inputmode="field.type==='number'?(field.integer?'numeric':'decimal'):undefined" :maxlength="field.max_length" :value="device.values[field.id]??''" :placeholder="field.required?'Např. kotel v technické místnosti':'Nezjištěno'" @input="change(index,field.id,$event.target.value)">
   </label></div>
  </article>
  <button type="button" :disabled="devices.length>=50" @click="add">+ Přidat další zařízení</button>
  <ul v-if="issues.length" class="source-warning" aria-label="Co doplnit u zařízení"><li v-for="issue in issues" :key="issue">{{issue}}</li></ul>
  <p class="iq-manual-hint">{{defaultKind?'Druh prvního zařízení přebíráme ze zdroje zvoleného výše. Jiný nebo záložní zdroj přidejte jako další zařízení.':'Nejprve vyberte druh zařízení.'}} Zobrazí se jen související údaje pro PENB; prázdná pole zůstanou nezjištěná. Pomocná elektřina čerpadla či ventilátoru se uvádí zvlášť a není tepelným výkonem zdroje.</p>
 </section>`
};
