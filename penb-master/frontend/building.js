import {questionText, questionGroup, SourceDialog} from "./questions.js?v=4";

const direction={N:"S",NE:"SV",E:"V",SE:"JV",S:"J",SW:"JZ",W:"Z",NW:"SZ",horizontal:"Vodorovně",unknown:"Neurčeno"};
const boundary={outside:"Ven",unheated:"K nevytápěné části",inside:"Mimo tepelnou obálku",unknown:"Ověřit hranici"};
const groups={openings:"Okna a dveře",walls:"Stěny",roof:"Střecha a stropy",base:"Podlahy",equipment:"Místnosti a TZB"};
const states={existing_actual:"Stávající stav",proposed:"Návrh",as_built:"Skutečné provedení",shared:"Zachováno",historical:"Starší doklad",unspecified:"Neurčený stav"};
const fmt=new Intl.NumberFormat("cs-CZ",{maximumFractionDigits:5});
const numeric={count:"Počet kusů",width_mm:"Šířka jednoho kusu (mm)",height_mm:"Výška jednoho kusu (mm)",area_m2:"Doložená plocha celkem (m²)",u:"U (W/m²·K)",g:"Propustnost skla (0–1)",frame:"Podíl rámu (0–1)"};

export const VariantSelect={
  props:{value:String,disabled:Boolean,existing:Boolean,available:Boolean,viewer:Boolean},
  emits:["select"],
  data:()=>({states}),
  template:`
    <div class="v2-select">
      <label>Průchod
        <select :value="value" :disabled="disabled" @change="$emit('select',$event.target.value);$event.target.value=value">
          <option value="v1">V1 · Původní dotazník</option>
          <optgroup label="V2 · Model budovy" :disabled="viewer&&!available">
            <option v-for="k in ['existing_actual','proposed','as_built']" :key="k" :value="k">V2 · {{states[k]}}</option>
          </optgroup>
        </select>
      </label>
      <small v-if="viewer">{{available?'Přepínání mění pouze váš náhled.':'Model V2 zatím nebyl vytvořen.'}}</small>
      <small v-else-if="existing">{{available?'Každá varianta má vlastní odpovědi.':'První volba V2 vytvoří model z uloženého rozboru. Odpovědi V1 zůstanou uložené.'}}</small>
      <small v-else>{{value==='v1'?'V2 navíc sestaví soupis prvků před dotazníkem.':'Před dotazníkem zpracujeme soupis prvků pro zvolený stav.'}}</small>
    </div>`,
};

export const BuildingPanel={
  components:{SourceDialog},
  props:{model:Object,comparison:Object,doc:Object,base:String,busy:Boolean,notice:String},
  emits:["persist"],
  data:()=>({group:"openings",all:false,edit:null,editId:"",source:null,states,groups,direction,boundary,numeric}),
  computed:{
    categories(){return Object.keys(groups).filter(g=>g==="equipment"||this.model.coverage[g]);},
    current(){return this.categories.includes(this.group)?this.group:this.categories[0];},
    section(){return this.model.coverage[this.current];},
    rows(){return this.model.elements.filter(e=>e.group===this.current).sort((a,b)=>Number(b.active)-Number(a.active));},
    hidden(){return this.rows.filter(r=>!r.active).length;},
    devices(){return this.model.equipment.filter(e=>e.active||this.all);},
    selected(){return this.rows.find(e=>e.id===this.editId);},
    glass(){return ["window","roof_window","glazing"].includes(this.selected?.kind);},
  },
  watch:{
    model(newModel,old){
      if(newModel!==old){this.edit=null;this.editId="";this.$refs.modal?.close();}
    }
  },
  methods:{
    fmt(n){return n==null?"—":fmt.format(n);},
    title(key){return questionText({key,label:this.comparison.labels[key]}).label;},
    deviceLabel(e){return questionGroup({group:e.group});},
    show(group,id){
      this.group=group;this.all=false;this.$refs.body.open=true;
      this.$nextTick(()=>{
        const item=id&&document.getElementById("part-"+id);
        (item||this.$refs.body).scrollIntoView({block:item?"center":"start"});
        if(item)item.querySelector('td:last-child button')?.focus({preventScroll:true});
      });
    },
    open(r){
      this.editId=r.id;
      this.edit=Object.fromEntries([...Object.keys(numeric),"direction","boundary","include","spec"].map(k=>[k,r[k]??""]));
      this.$nextTick(()=>this.$refs.modal.showModal());
    },
    store(reset=false){
      const diff={};
      if(!reset)for(const [k,v] of Object.entries(this.edit)){
        if(String(v??"")!==String(this.selected[k]??""))diff[k]=v;
      }
      if(!reset&&!Object.keys(diff).length){this.$refs.modal.close();return;}
      this.$emit("persist",{elements:{[this.editId]:diff}});
    },
    file(ref){return this.doc.evidence.find(f=>f.id===ref.asset_id);},
    preview(ref,r){
      const file=this.file(ref);
      if(!file)return;
      this.source={file,page:ref.page,label:file.filename+" · str. "+ref.page,
        entries:[{locator:r.label,value:r.spec||"Poloha prvku v podkladu"}]};
    },
  },
  template:`
  <section class="building-panel">
    <details class="v2-compare" v-if="comparison">
      <summary>Srovnání před vyplněním · V1 {{comparison.v1}} / V2 {{comparison.v2}} otázek</summary>
      <p>Pro obě verze jsme předem zvolili stejný stav budovy. Vycházíme ze stejného rozboru bez odpovědí z druhého kroku. Pravidla, odhady a návrhy V2 uvádíme zvlášť. Po výběru zařízení mohou přibýt další otázky.</p>
      <p>{{comparison.pages}} stran · {{comparison.elements}} aktivních položek obálky · {{comparison.derived}} dopočtených ploch · sestavení V2 navíc {{fmt(comparison.seconds)}} s</p>
      <p v-if="comparison.opening_rows">Okna a dveře mají {{comparison.opening_rows}} řádků. Plochu známe u {{comparison.opening_areas}}, z toho u {{comparison.opening_geometry}} známe i orientaci a hranici vytápěného prostoru.</p>
      <p v-if="!comparison.resolved.length">Žádná další otázka se zatím z podkladů nevyřešila celá.</p>
      <div v-for="(label,k) in {resolved:'Vyřešeno z podkladů',automatic:'Automatická pravidla, odhady a návrhy',focused:'Upřesněno podle prvků',deferred:'Čeká na předchozí volbu',added:'Nově k ověření'}" :key="k">
        <details v-if="comparison[k]?.length"><summary>{{label}} ({{comparison[k].length}})</summary>
          <ul><li v-for="f in comparison[k]" :key="f">{{title(f)}}</li></ul></details>
      </div>
    </details>
    <details ref="body" open class="v2-body">
      <summary>Model budovy · {{states[model.state]}}</summary>
      <p v-if="!model.elements.some(e=>e.active)">Pro zvolený stav zatím není zařazený žádný prvek obálky. Zkontrolujte výběr stavu a nezařazené položky.</p>
      <p v-if="model.conflicts.length" role="alert">Před výpočtem vyberte jednu variantu prvku nebo opravte nesoulad plochy s rozměry.
        <button type="button" class="link" v-for="r in model.elements.filter(e=>model.conflicts.includes(e.id))"
          @click="show(r.group,r.id)">{{r.label}}</button>
      </p>
      <div class="v2-tabs">
        <button type="button" v-for="g in categories" :key="g" :aria-pressed="g===current" @click="group=g;all=false">{{groups[g]}}</button>
      </div>
      <template v-if="section">
        <p><b>{{section.measured}} z {{section.total}}</b> položek má plochu a určenou polohu. {{section.complete?'Rozsah je potvrzen.':section.note||'Úplnost soupisu zatím není ověřená.'}}</p>
        <label v-if="hidden" class="v2-toggle"><input type="checkbox" v-model="all">Ukázat i nezařazené položky a jiné stavy ({{hidden}})</label>
        <div class="v2-list" tabindex="0" role="region" :aria-label="groups[current]">
          <table><thead><tr><th>Prvek a podklad</th><th>Směr</th><th>Kusů</th><th>Rozměr (mm)</th><th>Celkem (m²)</th><th>Ke kontrole</th><th></th></tr></thead>
          <tbody><tr v-for="r in rows.filter(r=>all||r.active)" :key="r.id" :id="'part-'+r.id" :class="{excluded:!r.active}">
            <td><strong>{{r.label}}</strong>
              <small>{{r.earlier?'Starší návrh':states[r.state]}} · {{boundary[r.boundary]}} {{r.years.join(', ')}}</small>
              <small v-if="r.edits.length">Upraveno specialistou</small>
              <details><summary>Podklady ({{r.refs.length}})</summary>
                <p v-if="r.spec">{{r.spec}}</p>
                <button type="button" class="link" v-for="ref in r.refs" @click="preview(ref,r)">{{file(ref)?.filename}} · str. {{ref.page}}</button>
              </details>
            </td>
            <td>{{direction[r.direction]}}</td><td>{{fmt(r.count)}}</td>
            <td>{{r.width_mm||r.height_mm?fmt(r.width_mm)+' × '+fmt(r.height_mm):'—'}}</td>
            <td>{{fmt(r.area)}}<small v-if="r.formula" :title="r.formula">Dopočteno</small></td>
            <td>{{r.active?[...r.geometry_missing,...r.thermal_missing].join(', ')||'Vyplněno':'Nezapočteno'}}</td>
            <td><button class="link" type="button" :disabled="busy" @click="open(r)">{{base?'Detail':'Upravit'}}</button></td>
          </tr></tbody></table>
        </div>
        <label v-if="!base && (!section.documented || section.confirmed)" class="v2-toggle">
          <input type="checkbox" :checked="section.confirmed" :disabled="busy||!section.total"
            @change="$emit('persist',{confirmed:{[current]:$event.target.checked}});$event.target.checked=section.confirmed">
          Potvrzuji, že jsou v této části všechny prvky pro zvolený stav.
        </label>
      </template>
      <template v-else>
        <label class="v2-toggle"><input type="checkbox" v-model="all">Zobrazit i ostatní stavy a neurčené údaje</label>
        <div class="v2-list">
          <p v-if="!devices.length && !model.rooms.length">Pro zvolený stav není doložený soupis místností nebo zařízení.</p>
          <article v-for="r in devices"><b>{{deviceLabel(r)}} · {{r.label}}</b><small>{{states[r.state]}}</small>
            <p>{{r.spec}}</p><button class="link" type="button" v-for="ref in r.refs" @click="preview(ref,r)">Str. {{ref.page}}</button>
          </article>
          <details v-for="floor in model.rooms"><summary>Podlaží {{floor.storey}} · soupis ze strany {{floor.refs[0].page}} bez určení stavu</summary>
            <p v-for="r in floor.rooms">{{r.label}} · {{fmt(r.area_m2)}} m²</p>
          </details>
        </div>
      </template>
    </details>
    <dialog class="v2-dialog" ref="modal" aria-labelledby="part-title" @close="edit=null;editId=''">
      <form v-if="edit&&selected" @submit.prevent="store()">
        <h3 id="part-title">{{selected.label}}</h3>
        <p v-if="selected.spec">{{selected.spec}}</p>
        <p v-if="selected.formula">Plocha vychází z výpočtu {{selected.formula}} = {{fmt(selected.area)}} m².</p>
        <p v-if="selected.unverified.length">Některá čísla nešla potvrdit ve zdroji. Zkontrolujte rozměry.</p>
        <fieldset :disabled="busy||!!base">
          <label class="v2-toggle"><input type="checkbox" v-model="edit.include">Zařadit do zvoleného stavu</label>
          <div class="v2-fields">
            <label>Kam prvek vede<select v-model="edit.boundary"><option v-for="(name,k) in boundary" :value="k">{{name}}</option></select></label>
            <label>Orientace<select v-model="edit.direction"><option v-for="(name,k) in direction" :value="k">{{name}}</option></select></label>
            <template v-for="(name,k) in numeric"><label v-if="glass||!['g','frame'].includes(k)">{{name}}
              <input v-model="edit[k]" type="number" :step="k==='count'?1:'any'" :min="k==='count'?1:['g','frame'].includes(k)?0:0.00001"
                :max="k==='frame'?0.99999:k==='g'?1:k==='u'?10:k==='count'?100000:1000000">
            </label></template>
          </div>
          <small v-if="selected.rectangle">Při vyplněném počtu a rozměrech se plocha spočítá po uložení.</small>
          <small v-else>U nepravidelného tvaru doplňte celkovou plochu.</small>
          <label>Popis a vlastnosti<textarea maxlength="500" v-model="edit.spec"></textarea></label>
        </fieldset>
        <p role="alert" v-if="notice">{{notice}}</p>
        <div class="v2-actions">
          <button v-if="selected.edits.length&&!base" type="button" :disabled="busy" class="link" @click="store(true)">Obnovit z podkladů</button>
          <button type="button" class="secondary" @click="$refs.modal.close()">{{base?'Zavřít':'Zrušit'}}</button>
          <button v-if="!base" type="submit" class="primary" :disabled="busy">Uložit prvek</button>
        </div>
      </form>
    </dialog>
    <source-dialog v-if="source" :source="source" :doc="doc" :base="base" :can-use="false" :question="{}" @close="source=null"></source-dialog>
  </section>`,
};
