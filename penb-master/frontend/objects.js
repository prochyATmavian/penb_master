import {Pick,items,fieldSpec,surfaceSpec,materialSpec,bridgeSpec,groupSpec} from "./catalogue.js?v=3";
export const directions = {N:"S", NE:"SV", E:"V", SE:"JV", S:"J", SW:"JZ", W:"Z", NW:"SZ"};
export const kinds = {wall:"Stěna", window:"Okno", door:"Dveře", roof:"Střecha", ground:"Podlaha na zemině"};
export const localized = n => typeof n === "number" ? String(n).replace(".", ",") : n;
export const numeric = s => Number(String(s ?? "").replaceAll(" ", "").replace(",", "."));
const blank = x=>x==null || String(x).trim()==="";
const azimuth = e=> blank(e.azimuth_deg)?Math.max(0,Object.keys(directions).indexOf(e.orientation))*45:numeric(e.azimuth_deg)%360;
const direction = e=>Object.keys(directions)[Math.floor((azimuth(e)+22.5)/45)%8];
const norm = v=>Number.isFinite(v)?v.toLocaleString("cs-CZ",{maximumFractionDigits:4}):"—";
const clone = obj=>JSON.parse(JSON.stringify(obj));
const opaque = kind=>["wall","roof","ground"].includes(kind);
export function effective(e,f,v){
  if (!blank(e[f.key])) return f.choices?e[f.key]:numeric(e[f.key]);
  return v[f.default]??f.default;
}
export function transmittance(e,v){
  if (!e.layers?.length) return numeric(e.u);
  const hi=+numeric(e.hci_w_m2k||({roof:5,ground:.7}[e.kind]??2.5)) + numeric(v.hri_w_m2k);
  const rse=e.kind==="ground"?0:1/(numeric(e.hce_w_m2k||20)+numeric(e.hre_w_m2k||4.14));
  return 1/(1/hi+rse+e.layers.reduce((r,l)=>r+numeric(l.mm)/1000/numeric(l.lambda),0));
}
export function invalidElement(e,g,v){
  const u=transmittance(e,v);
  return !(numeric(e.area)>0 && numeric(e.area)<=100000 && u>0 && u<=10) ||
    (!blank(e.azimuth_deg) && !(numeric(e.azimuth_deg)>=0&&numeric(e.azimuth_deg)<=360)) ||
    e.layers?.some(l=>!(numeric(l.mm)>0 && numeric(l.lambda)>0)) ||
    g.properties.some(f=>!f.choices && !(effective(e,f,v)>=f.min && effective(e,f,v)<=f.max));
}
export const SurfaceEditor = {
  components:{Pick},
  inject:["askRemove"],
  props:["draft","group","focusRow","attempted"],
  data:()=>({selected:0, directions,kinds}),
  computed:{
    v(){return this.draft.values;},
    rows(){return this.draft.elements.filter(r=>r.kind===this.group.part);},
    e(){return this.rows[this.selected];},
    preset(){return this.e&&surfaceSpec(this.e,this.group,this.draft);},
    types(){return items(this.group.key);},
    selectedType(){
      const i=this.types.findIndex(row=>Object.entries(row.values).every(([k,x])=>!blank(this.e[k])&&numeric(this.e[k])===x));
      return i<0?"":String(i);
    },
    hasAzimuth(){return !["ground","roof"].includes(this.group.part);},
    optics(){return ["glazing_g","glazed_fraction","incidence_factor","fixed_shading"].reduce((p,k)=>p*this.val(k),1);},
    basic(){return this.group.properties.filter(f=>!f.key.startsWith("hci_")&&!f.key.startsWith("hce_")&&!f.key.startsWith("hre_"));},
    advanced(){return this.group.properties.filter(f=>!this.basic.includes(f));},
    canAdd(){return this.draft.elements.length<65 && (this.group.part!=="ground" || !this.rows.length);},
  },
  mounted(){
    const requested=this.rows.indexOf(this.draft.elements[this.focusRow]);
    const problem=this.rows.findIndex(e=>this.invalid(e));
    this.selected=requested>=0?requested:this.attempted&&problem>=0?problem:0;
  },
  methods:{
    fieldSpec,materialSpec,items,
    chooseType(index){
      if(index!=="")this.preset.apply(this.types[index].values);
    },
    localized, azimuth, direction, norm, opaque, transmittance,blank,numeric,
    title(e,i){return e.name||kinds[e.kind]+" "+(i+1);},
    val(key){return effective(this.e,this.group.properties.find(f=>f.key===key),this.v);},
    invalid(e){return invalidElement(e,this.group,this.v);},
    reset(k){delete this.e[k];},
    changeAngle(value){
      this.e.azimuth_deg=value;
      if(direction(this.e)) this.e.orientation=direction(this.e);
    },
    add(copy=false){
      const kind=this.group.part;
      const row=copy?clone(this.e):{kind,orientation:this.hasAzimuth?"N":"horizontal",area:"",u:""};
      if(copy) row.name=this.title(this.e,this.selected)+" – kopie";
      this.draft.elements.push(row);
      this.selected=this.rows.length-1;
    },
    remove(){
      this.draft.elements.splice(this.draft.elements.indexOf(this.e),1);
      this.selected=Math.max(0,this.selected-1);
    },
    addLayer(){(this.e.layers??=[]).push({name:"",mm:"",lambda:""});},
    setLayers(on){
      if(on) this.addLayer();
      else {
        const u=transmittance(this.e,this.v);
        if(Number.isFinite(u)&&u>0)this.e.u=u;
        this.e.layers=[];
      }
    },
  },
  template:`
    <div class="surface-edit">
      <div class="component-bar">
        <select v-if="e" v-model="selected" aria-label="Vybrat prvek">
          <option v-for="(row,i) in rows" :value="i">{{title(row,i)}} · {{directions[direction(row)]&&hasAzimuth?directions[direction(row)]+' · ':''}}{{norm(numeric(row.area))}} m²{{attempted&&invalid(row)?' · zkontrolujte':''}}</option>
        </select>
        <pick v-if="e" :spec="preset" label="Katalog"></pick>
        <button class="secondary" :disabled="!canAdd" @click="add()">+ Přidat</button>
        <button class="link" v-if="e&&group.part!=='ground'" :disabled="!canAdd" @click="add(true)">Duplikovat</button>
        <button class="link remove" v-if="e" @click="askRemove(e.name||'vybraný prvek',remove)">Odebrat</button>
      </div>
      <p class="section-hint" v-if="!e">V této skupině zatím není žádná konstrukce.</p>
      <template v-else>
        <div class="m-fields base-fields" :key="selected">
          <label class="m-field"><span>Označení</span><input v-model="e.name" :placeholder="kinds[e.kind]+' '+(selected+1)" maxlength="100"></label>
          <label class="m-field"><span>Čistá plocha · m²</span><input inputmode="decimal" :value="localized(e.area)" @input="e.area=$event.target.value" :aria-invalid="attempted&&!(numeric(e.area)>0)"></label>
          <label class="m-field" v-if="hasAzimuth"><span>Orientace</span>
            <select :value="direction(e)" @change="e.orientation=$event.target.value;reset('azimuth_deg')">
              <option v-for="(d,key) in directions" :value="key">{{d}}</option>
            </select>
          </label>
          <label v-if="hasAzimuth" class="m-field"><span>Azimut od severu · °</span>
            <input inputmode="decimal" :value="localized(e.azimuth_deg??azimuth(e))" @input="changeAngle($event.target.value)" :aria-invalid="attempted&&!(numeric(e.azimuth_deg??0)>=0&&numeric(e.azimuth_deg??0)<=360)">
          </label>
          <label class="m-field" v-if="!opaque(e.kind)"><span>{{e.kind==='window'?'Typ okna':'Typ dveří'}} · předvolba</span>
            <select :value="selectedType" @change="chooseType($event.target.value)">
              <option value="" disabled>Vlastní hodnoty</option>
              <option v-for="(row,i) in types" :value="String(i)">{{row.label}} · U {{localized(row.values.u)}}{{row.values.glazing_g!=null?' · g '+localized(row.values.glazing_g):''}}</option>
            </select>
          </label>
          <label class="m-field" v-if="opaque(e.kind)"><span>Součinitel prostupu tepla</span>
            <select :value="e.layers?.length?'layers':'value'" @change="setLayers($event.target.value==='layers')">
              <option value="value">Zadané U nebo katalog</option><option value="layers">Výpočet ze skladby</option>
            </select>
          </label>
          <label class="m-field"><span>{{e.kind==='window'?'U celého okna':e.kind==='door'?'U celých dveří':'U'}} · W/(m²·K)</span>
            <span class="cat-input"><input inputmode="decimal" :readonly="!!e.layers?.length" :value="e.layers?.length?norm(transmittance(e,v)):localized(e.u)" @input="e.u=$event.target.value" :aria-invalid="attempted&&!(transmittance(e,v)>0)">
              <pick v-if="!e.layers?.length" :spec="preset"></pick></span>
          </label>
        </div>
        <p v-if="e.kind==='window'" class="section-hint">Typ okna doplní orientační Uw celého okna a solární faktor skla g. Obě hodnoty můžete upravit.</p>
        <div v-if="e.layers?.length" class="stack">
          <h4>Vrstvy od interiéru</h4>
          <div class="layer-row" v-for="(layer,i) in e.layers">
            <label class="m-field">Materiál<span class="cat-input"><input v-model="layer.name" :placeholder="'Vrstva '+(i+1)" maxlength="100"><pick :spec="materialSpec(layer)"></pick></span></label>
            <label class="m-field">Tloušťka · mm<span class="cat-input"><input v-model="layer.mm" inputmode="decimal"><pick :spec="fieldSpec({key:'mm',label:'Tloušťka vrstvy',unit:'mm'},layer)"></pick></span></label>
            <label class="m-field">λ · W/(m·K)<span class="cat-input"><input v-model="layer.lambda" inputmode="decimal"><pick :spec="materialSpec(layer)"></pick></span></label>
            <button class="link" @click="askRemove('vrstva '+(i+1),()=>e.layers.splice(i,1))" :aria-label="'Odebrat vrstvu '+(i+1)">×</button>
          </div>
          <button class="link" @click="addLayer" :disabled="e.layers.length>=40">+ Další vrstva</button>
          <p class="section-hint">U zahrnuje odpory vrstev a přestupy na površích. Tepelnou kapacitu zadávejte zvlášť.</p>
        </div>
        <div class="object-props" v-for="(props,i) in [basic,advanced]">
          <component :is="i?'details':'div'">
            <summary v-if="i">Přestup tepla na povrchu</summary>
            <h4 v-else>{{e.kind==='window'?'Zasklení a stínění':'Vlastnosti konstrukce'}}</h4>
            <div class="m-fields">
              <label class="m-field" v-for="f in props" :key="f.key">
                <span>{{f.label}}<small v-if="f.unit"> · {{f.unit}}</small></span>
                <select v-if="f.choices" :value="val(f.key)" @change="e[f.key]=$event.target.value">
                  <option v-for="(title,key) in f.choices" :value="key">{{title}}</option>
                </select>
                <span v-else class="cat-input"><input inputmode="decimal" :value="localized(e[f.key]??val(f.key))" @input="e[f.key]=$event.target.value" @blur="blank(e[f.key])&&reset(f.key)"
                  :aria-invalid="!(val(f.key)>=f.min&&val(f.key)<=f.max)">
                  <pick :spec="fieldSpec(f,e,v,val(f.key))"></pick></span>
                <button v-if="!blank(e[f.key])" class="link restore-val" @click.prevent="reset(f.key)">Použít výchozí</button>
                <small v-else>Výchozí hodnota</small>
              </label>
            </div>
          </component>
        </div>
        <div v-if="e.kind==='window'" class="optics-note">
          <strong>Propustnost celého otvoru {{norm(optics)}}</strong>
          <p>Slunce dopadá na svislé okno podle azimutu a hodiny. Optická korekce upravuje propustnost skla. U již korigovaného g zadejte 1.</p>
          <p>Faktor 1 znamená bez stínění. Při nižší propustnosti clony ji model zatáhne nad 300 W/m² a otevře pod 200 W/m².</p>
        </div>
      </template>
    </div>`,
};

export const ServiceRows = {
  components:{Pick},
  inject:["askRemove"],
  props:["draft","group","lightFields"],
  computed:{
    v(){return this.draft.values;},
    total(){return this.draft.bridges.reduce((sum,b)=>sum+numeric(b.quantity)*numeric(b.factor),0);},
  },
  methods:{
    norm, localized, clone,fieldSpec,bridgeSpec,groupSpec,
    lightGroup(){return {key:'lighting',title:'Osvětlení',fields:this.lightFields.map(([key,label,min,max])=>({key,label,min,max}))};},
    addLight(){
      const item=Object.fromEntries(this.lightFields.map(([key])=>[key,this.v[key]]));
      item.lit_area="";
      this.draft.lights.push(item);
    },
  },
  template:`
  <div v-if="group.key==='bridges'&&v.bridge_mode==='items'" class="stack">
    <strong>Celkem {{norm(total)}} W/K</strong>
    <div class="repeat-item" v-for="(b,i) in draft.bridges">
      <div class="m-fields">
        <label class="m-field">Označení<input v-model="b.name" maxlength="100" :placeholder="'Vazba '+(i+1)"></label>
        <label class="m-field">Druh<select v-model="b.kind"><option value="linear">Lineární</option><option value="point">Bodová</option></select></label>
        <label class="m-field">{{b.kind==='linear'?'Délka · m':'Počet'}}<input inputmode="decimal" v-model="b.quantity"></label>
        <label class="m-field">{{b.kind==='linear'?'Ψ · W/(m·K)':'χ · W/K'}}<span class="cat-input"><input inputmode="decimal" v-model="b.factor"><pick :spec="bridgeSpec(b)"></pick></span></label>
      </div>
      <button class="link remove" @click="askRemove('tepelná vazba '+(i+1),()=>draft.bridges.splice(i,1))">Odebrat vazbu</button>
    </div>
    <button class="secondary" @click="draft.bridges.push({kind:'linear',quantity:'',factor:''})">+ Přidat vazbu</button>
  </div>
  <div v-if="group.key==='lighting'" class="stack">
    <h4>Další osvětlované části</h4>
    <p class="section-hint">Každá část má vlastní plochu, osvětlenost a činitele soustavy. Profil a způsob zohlednění denního světla jsou společné. Plochy se sčítají.</p>
    <div class="repeat-item" v-for="(l,i) in draft.lights">
      <pick :spec="groupSpec(lightGroup(),l)" label="Katalog osvětlení"></pick>
      <div class="m-fields">
        <label class="m-field">Označení<input v-model="l.name" maxlength="100" :placeholder="'Osvětlení '+(i+2)"></label>
        <label class="m-field" v-for="[key,title,min,max] in lightFields">{{title}}<span class="cat-input"><input inputmode="decimal" :value="localized(l[key])" @input="l[key]=$event.target.value"><pick :spec="fieldSpec({key,label:title,min,max},l)"></pick></span></label>
      </div>
      <button class="link remove" @click="askRemove('část osvětlení '+(i+1),()=>draft.lights.splice(i,1))">Odebrat část</button>
    </div>
    <button class="secondary" @click="addLight" :disabled="draft.lights.length>=50">+ Přidat část</button>
  </div>`,
};
