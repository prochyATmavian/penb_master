import { DetailedEditor } from "./detailed.js?v=6";
import {Pick,visibleField,fieldSpec,groupSpec,surfaceSpec,nativeSpec,answerSpec} from "./catalogue.js?v=3";
import { SurfaceEditor, ServiceRows, localized, numeric, kinds, directions, invalidElement, transmittance } from "./objects.js?v=6";
import { Inspection } from "./inspection.js?v=6";
const clone = obj => JSON.parse(JSON.stringify(obj));
const evidenceSections = {
  identity:["identity","purpose"],
  zone:["geometry","reference_area","zones","profiles"],
  envelope:["boundaries.contacts"],
  part_wall:["opaque.walls"],
  part_roof:["opaque.top"],
  part_ground:["opaque.base","boundaries.contacts"],
  part_window:["openings.inventory","openings.types"],
  part_door:["openings.inventory","openings.types"],
  bridges:["bridges"],
  windows:["openings.types","shading"],
  heating:["heating"],
  dhw:["dhw"],
  ventilation:["ventilation"],
  cooling:["cooling"],
  pv:["renewables"],
  lighting:["lighting"],
  measures:["alternatives"],
};
const titles = {
  rooms:"Místnosti", pipeline:"Parametry posouzení", calculation:"Výpočtové hodnoty", document_data:"Údaje do průkazu",
  height:"Výška", elevation:"Výšková úroveň", openings:"Otvory", polygon:"Půdorys", name:"Název", kind:"Druh",
  floor_boundary:"Spodní hranice", thermal_role:"Tepelná funkce", zone_id:"Zóna", width:"Šířka", area:"Plocha",
  heating:"Vytápění", generator:"Zdroj", carrier:"Energonositel", performance:"Výkonový faktor",
  residential_units:"Počet bytů", wall:"Stěna", constructions:"Konstrukce", legal_scope:"Rozsah posouzení",
  distribution_efficiency:"Účinnost distribuce", emission_efficiency:"Účinnost sdílení", installed:"Instalováno",
  residential:"Obytná", profile_id:"Profil", assignments:"Přiřazení", zone_ids:"Zóny", conditioned:"Upravované prostředí",
  u_w_m2k:"U [W/(m²·K)]", capacity_j_m2k:"Kapacita [J/(m²·K)]", method:"Metoda", types:"Typy", value:"Hodnota",
};
const fixed = new Set(["source_ids","source_basis","source_refs","sha256","building_id","building_identifier","origin","id",
  "address","north_deg","value_m2","energy_reference_area_m2","assessment_date","building_state","assessed_state",
  "public_authority_use","intended_for_public_use","boundary_kind","building_heritage_protected","territory_heritage_protected",
  "part_of_project_documentation","residential_units","installed","external_conditioned_volume_m3"]);
const OperandFields = {
  name:"OperandFields",
  inject:["askRemove"],
  props:["obj", "path","inputs"],
  components:{Pick},
  methods:{
    nativeSpec,list: Array.isArray, clone, localized,
    editable(key){return !fixed.has(key) && !key.endsWith("_basis") && !(key==="purpose" && this.path!=="inputs");},
    label(key){return Array.isArray(this.obj) ? "Položka " + (+key+1) : titles[key] || key.replaceAll("_"," ");},
    update(key, value){
      this.obj[key] = typeof this.obj[key] === "number" && value.trim() && Number.isFinite(numeric(value)) ? numeric(value) : value;
    },
  },
  template:`
    <div class="operands">
      <template v-for="(key,i) in Object.keys(obj)" :key="key">
        <template v-if="editable(key) && obj[key] != null">
          <details v-if="typeof obj[key]==='object'" :open="path==='inputs' && key==='calculation'">
            <summary>{{label(key)}} <small v-if="list(obj[key])">({{obj[key].length}})</small></summary>
            <operand-fields :inputs="inputs" :obj="obj[key]" :path="path+'.'+key"></operand-fields>
            <div class="operand-tools" v-if="list(obj[key]) && obj[key].length">
              <button class="link" @click="obj[key].push(clone(obj[key].at(-1)))">Přidat kopii poslední položky</button>
              <button class="link" @click="askRemove('poslední položku',()=>obj[key].pop())">Odebrat poslední</button>
            </div>
          </details>
          <label v-else class="m-field">
            <span>{{label(key)}}</span>
            <select v-if="typeof obj[key]==='boolean'" v-model="obj[key]"><option :value="true">Ano</option><option :value="false">Ne</option></select>
            <span v-else class="cat-input"><input :value="localized(obj[key])" @change="update(key, $event.target.value)"><pick :spec="nativeSpec(obj,key,inputs)"></pick></span>
          </label>
        </template>
      </template>
    </div>`,
};

export const Specialist = {
  props:["model", "busy", "dirty", "error","inspection","inspecting","sourceLink","practice","readonly"],
  emits:["detail","persist","variant","result","clear-error","inspect","back"],
  components:{DetailedEditor,Pick,OperandFields, SurfaceEditor, ServiceRows, Inspection},
  provide(){return {askRemove:this.askRemove};},
  data:()=>({removal:null, index:0, focusRow:-1, attempted:false, kinds, directions, feedback:""}),
  computed:{
    prefix(){return this.practice ? this.practice+"-" : "";},
    showStatus(){return this.readonly || !!this.practice || this.attempted;},
    d(){return this.model.draft;},
    v(){return this.d.values;},
    groups(){
      if(!this.model.native || this.model.detailed) return this.model.groups;
      const groups = this.model.groups.map(g=>({...g, tree:g.addition?null:this.d.tree.inputs[g.key]}));
      groups.push({key:"rooms", title:"Místnosti", fields:[], tree:this.d.tree.rooms},
                  {key:"pipeline", title:"Posouzení", fields:[], tree:this.d.tree.pipeline});
      for (const [k,v] of Object.entries(this.d.tree.inputs)) {
        if (!groups.some(g=>g.key===k) && Object.keys(v).length) groups.push({key:k,title:titles[k]||k,fields:[],tree:v});
      }
      return groups;
    },
    group(){return this.groups[this.index] || this.groups[0];},
    inputVariant(){return this.model.own?"own":this.model.from_extraction?"extraction":"ai";},
    inputVariants(){
      const m = this.model;
      return [
        ["ai", "Připravené po dotazníku", m.has_ai],
        ["extraction", "Ruční doplnění z podkladů", m.from_extraction || m.has_extraction_draft],
        ["own", "Samostatné ruční zadání", m.own || m.has_own],
      ].filter(([, , available]) => available);
    },
    requiresDetailed(){return this.model.requires_detailed && !this.model.detailed;},
    sourceHighlights(){
      const imported = this.model.groups.find(g=>g.key==="zone")?.fields || [];
      const keys = ["zones.flats","clear_height_m","reference_area.area","geometry.volume"];
      return imported.filter(f=>f.from_source&&keys.includes(f.key)).map(f=>({
        ...f, value:this.model.initial.values[f.key],
      }));
    },
    sectionSources(){
      const keys = evidenceSections[this.group?.key] || [this.group?.key];
      return (this.model.source_facts || []).filter(f=>keys.includes(f.group)||keys.includes(f.key));
    },
    total(){return this.d.elements?.reduce((sum,e)=>sum+(numeric(e.area)||0),0) ?? 0;},
    mismatch(){return this.v.envelope_area && Math.abs(numeric(this.v.envelope_area)-this.total) > .05*(this.d.elements.length+1)+1e-7;},
    problems(){
      return this.groups.map(g=>{
        const missing = this.fields(g).filter(f=>this.invalid(f)).map(f=>f.key);
        if (g.part){
          const rows=this.d.elements.filter(e=>e.kind===g.part);
          if(!rows.length&&["wall","ground","roof"].includes(g.part)) missing.push("elements");
          for (const e of rows) if(invalidElement(e,g,this.v)) missing.push("elements");
        }
        if(g.key==="bridges"&&this.v.bridge_mode==="items"&&!this.d.bridges.length)missing.push("bridges");
        if (g.key==="envelope") {
          if(this.mismatch) missing.push("envelope_area");

        }
        return missing;
      });
    },
    running(){return ["queued","running"].includes(this.model.job?.status);},
    outdated(){
      const base = this.model.initial.values;
      const different = k => typeof base[k]==="number" ?
        String(this.v[k]??"").trim()==="" || numeric(this.v[k])!==base[k] :
        String(this.v[k]??"")!==String(base[k]??"");
      return Object.entries(this.model.descriptions).filter(([key, depends])=>
        base[key] && this.v[key]?.trim()===base[key].trim() && depends.some(different)
      ).map(([key])=>key);
    },
  },
  methods:{
    localized,transmittance,fieldSpec,groupSpec,
    askRemove(title, action) {
      this.removal={title,action};
      this.$refs.confirmRemoval.showModal();
    },
    removeConfirmed() {
      const action=this.removal.action;
      this.$refs.confirmRemoval.close();
      action();
      this.$emit("clear-error");
    },
    errorFor(f) {
      if(!String(this.v[f.key]??"").trim())return f.choices?"Vyberte možnost.":"Doplňte hodnotu.";
      const n=numeric(this.v[f.key]);
      if(f.min!=null && n<f.min)return "Minimum je "+localized(f.min)+".";
      if(f.max!=null && n>f.max)return "Maximum je "+localized(f.max)+".";
      return f.kind==="integer"?"Zadejte celé číslo.":"Zkontrolujte formát hodnoty.";
    },
    elementPreset(e){return surfaceSpec(e,this.groups.find(g=>g.part===e.kind),this.d);},
    noteSpec(f){
      if(!this.model.native&&f.key==="zones.uses")return {id:"use",title:f.label,
        entries:["Bytový dům","Rodinný dům"].map(label=>({label,values:{},source:"description"})),
        apply:(_,row)=>this.v[f.key]=row.label};
      return this.model.native?answerSpec(f,this.v,this.v[f.key],value=>this.v[f.key]=value):null;
    },
    count(g){return this.d.elements?.filter(e=>e.kind===g.part).length??0;},
    editGroup(key,row=-1){
      this.$emit("back");
      this.go(Math.max(0,this.groups.findIndex(g=>g.key===key)),row);
    },
    fields(g){
      return g.fields.filter(f=>visibleField(f,this.v));
    },
    required(f){
      if(this.v.loss_mode==="physical"){
        if(["pipe_length_m","storage_l"].includes(f.key)) return true;
        if(f.key==="storage_loss_wh_l_day")return numeric(this.v.storage_l)>0;
        if(f.key==="pipe_loss_wh_m_day")return numeric(this.v.pipe_length_m)>0;
      }
      return !f.optional;
    },
    invalid(f){
      const value = this.v[f.key];
      if (!String(value??"").trim()) return this.required(f);
      if(f.choices)return !Object.hasOwn(f.choices, value);
      if (!["number","integer"].includes(f.kind)) return false;
      const n = numeric(value);
      return !Number.isFinite(n)||(f.kind==="integer"&&!Number.isInteger(n))||(f.min!=null&&n<f.min)||(f.max!=null&&n>f.max);
    },
    changed(f){return this.model.imported && String(this.model.initial.values[f.key]??"")!==String(this.v[f.key]??"");},
    resetField(f){
      if (Object.hasOwn(this.model.initial.values,f.key)) this.v[f.key]=this.model.initial.values[f.key];
      else delete this.v[f.key];
    },
    go(i,row=-1){
      this.focusRow=row;
      this.index=i;
      this.$nextTick(()=>{
        const panel = this.$refs.panel;
        const section=panel.querySelector(".edit-section");
        section?.querySelector("h3")?.focus({preventScroll:true});
        if(section?.getBoundingClientRect().top<60)section.scrollIntoView({block:"start"});
        panel.querySelector(".section-list [aria-current=page]")?.scrollIntoView({block:"nearest"});
      });
    },
    calculate(preview=false){
      this.attempted=true;
      const section=this.problems.findIndex(items=>items.length);
      if(section===-1){
        this.feedback="";
        if(preview===true)this.$emit("inspect");else this.$emit("persist",true);
        return;
      }
      this.go(section);
      this.feedback="Doplňte nebo opravte označené hodnoty.";
      this.$nextTick(()=>this.$refs.panel.querySelector('[aria-invalid="true"]')?.focus());
    },
    setKind(e,kind){
      for(const key of Object.keys(e)) if(!["kind","orientation","area","u","name"].includes(key))delete e[key];
      e.kind=kind;
      if(["ground","roof"].includes(kind)) e.orientation="horizontal";
      else if(e.orientation==="horizontal") e.orientation="N";
    },
    add(row){
      this.d.elements.push(row ? clone(row) : {kind:"wall",orientation:"N",area:"",u:""});
    },
  },
  template:`
    <section class="specialist panel" ref="panel" :aria-labelledby="prefix+'editor-heading'">
      <h2 class="sr" :id="prefix+'editor-heading'">Ruční zadání</h2>
      <div class="edit-bar" v-if="!running&&!inspection&&!inspecting">
        <div class="manual-depth" role="group" aria-label="Rozsah ručního zadání">
          <button :disabled="busy" :aria-pressed="!model.detailed" @click="model.detailed && $emit('detail',false)">{{(model.detailed?model.from_native:model.native)?'Převzaté':'Souhrnné'}}<span class="depth-long"> zadání</span></button>
          <button :disabled="busy" :aria-pressed="model.detailed" @click="!model.detailed && $emit('detail',true)">Podrobné<span class="depth-long"> zadání</span></button>
        </div>
        <div class="edit-buttons sample-tools" v-if="practice"><slot name="practice-tools"></slot></div>
        <div class="edit-buttons" v-else>
          <button v-if="model.output&&!dirty" class="link" @click="$emit('result')">Výsledek</button>
          <button class="secondary save-draft" :disabled="readonly||busy || (model.saved&&!dirty)" @click="$emit('persist',false)">
            <ui-icon name="save"></ui-icon>Uložit</button>
          <button class="secondary" :disabled="readonly||busy||requiresDetailed" @click="calculate(true)" aria-label="Vstupy do výpočtu">
            <ui-icon name="eye"></ui-icon><span>Vstupy<span class="action-long"> do výpočtu</span></span></button>
          <button class="primary" :disabled="readonly||busy||requiresDetailed" @click="calculate">{{model.output?'Přepočítat PENB':'Vypracovat PENB'}}</button>
        </div>
      </div>
      <dialog ref="confirmRemoval" role="alertdialog" :aria-labelledby="prefix+'remove-title'" :aria-describedby="prefix+'remove-info'" @close="removal=null">
        <h2 :id="prefix+'remove-title'">Odebrat položku?</h2>
        <p :id="prefix+'remove-info'">Ze zadání se odebere {{removal?.title}}. Tuto změnu nelze vrátit.</p>
        <div class="remove-actions">
          <button type="button" class="secondary" autofocus @click="$refs.confirmRemoval.close()">Zrušit</button>
          <button type="button" class="primary" @click="removeConfirmed">Odebrat</button>
        </div>
      </dialog>
      <div class="job manual-job" role="status" v-if="running"><p>{{model.job.progress}}</p><progress aria-label="Probíhá výpočet"></progress></div>
      <div class="job manual-job" role="status" v-else-if="inspecting"><p>Připravuji vstupy a hodinová data…</p><progress aria-label="Příprava náhledu"></progress></div>
      <inspection v-else-if="inspection" :data="inspection" :groups="model.groups" :has-edits="model.saved" @back="$emit('back')" @edit="editGroup"></inspection>
      <template v-else>
        <div v-if="error||(!dirty&&model.job?.error)" class="notice" role="alert">{{error||model.job.error}}</div>
        <p v-if="requiresDetailed" class="notice">Doložený rozsah vyžaduje podrobné ruční zadání.</p>
        <p v-if="!practice&&sourceHighlights.length" class="section-hint">
          <strong>Převzaté výpočtové údaje</strong>
          <template v-for="field in sourceHighlights" :key="field.key">
            · <template v-if="field.key==='zones.flats'">{{localized(field.value)}} bytů</template>
            <template v-else>{{field.label}} {{localized(field.value)}} {{field.unit}}</template>
          </template>
        </p>
        <div class="variant" v-if="inputVariants.length>1">
          <label>Zadání <select :value="inputVariant" @change="$emit('variant',$event.target.value)" :disabled="busy">
            <option v-for="([id,label]) in inputVariants" :key="id" :value="id">{{label}}</option>
          </select></label>
        </div>
        <details v-if="model.sources?.length" class="known">
          <summary>Údaje z podkladů</summary>
          <article v-for="page in model.sources" :key="page.asset_id+':'+page.page">
            <a :href="sourceLink(page)" target="_blank" rel="noopener">{{page.filename}}, str. {{page.page}}</a>
            <p>{{page.notes}}</p>
          </article>
        </details>
        <detailed-editor v-if="model.detailed" :readonly="readonly" :prefix="prefix" :model="model" :busy="busy" @input="$emit('clear-error')"></detailed-editor>
        <fieldset v-else class="edit-grid" :disabled="busy" @input="$emit('clear-error')">
          <nav class="section-list" aria-label="Oddíly ručního zadání">
            <div class="nav-caption">{{model.native?'Převzaté údaje':'Budova a obálka'}}</div>
            <template v-for="(g,i) in groups" :key="g.key">
            <small class="section-break nav-caption" v-if="!model.native&&['heating','physics'].includes(g.key)">{{g.key==='heating'?'Technické systémy (TZB)':'Další parametry'}}</small>
            <button @click="go(i)" :aria-current="i===index?'page':null">
              <span>{{g.title}}</span><span v-if="g.part&&(!showStatus||!problems[i].length)" class="section-count" :title="'Počet prvků '+count(g)" :aria-label="'Počet prvků '+count(g)">{{count(g)}}</span><span v-else-if="showStatus&&problems[i].length" class="section-count warn" :aria-label="'Zbývá doplnit '+problems[i].length" :title="'Zbývá doplnit '+problems[i].length">{{problems[i].length}}</span>
              <span v-else-if="showStatus" class="section-check" aria-label="Vyplněno">✓</span>
            </button>
            </template>
          </nav>
          <select class="section-select" :value="index" @change="go(+$event.target.value)" aria-label="Oddíl ručního zadání">
            <option v-for="(g,i) in groups" :key="g.key" :value="i">{{g.title}}{{showStatus?(problems[i].length?' · zbývá '+problems[i].length:' ✓'):''}}</option>
          </select>
          <div class="edit-section" :key="group.key">
            <fieldset class="view-fields" :disabled="readonly">
            <div class="cat-heading"><h3 tabindex="-1">{{group.title}}</h3>
              <pick v-if="(!model.native||group.addition)&&!group.part" :spec="groupSpec(group,v)" label="Katalog"></pick>
            </div>
            <p class="section-hint" v-if="group.hint">{{group.hint}}</p>
            <p class="section-hint" v-if="group.key==='ventilation' && v.vent_mode==='mechanical'">Zadaná rekuperace snižuje tepelné ztráty větráním. Příkon se počítá pro oba ventilátory.</p>
            <p class="section-hint" v-if="!model.native && group.key==='heating' && v.source_mode!=='single'">Zadejte dostupné výkony pro vytápění po odečtení výkonu vyhrazeného pro teplou vodu. {{v.source_mode==='parallel'?'Potřeba se každou hodinu rozdělí v poměru výkonů.':'Druhý zdroj se zapne, až když první nestačí.'}}</p>
            <details v-if="group.key==='zone' && model.floor_totals?.length" class="known">
              <summary>Výměry z tabulek místností</summary>
              <article v-for="floor in model.floor_totals" :key="floor.storey">
                <strong>{{Math.abs(floor.storey)}}. {{floor.storey<0?'PP':'NP'}} · {{localized(floor.net_m2)}} m²</strong>
                <p v-for="source in floor.sources" :key="source.asset_id+':'+source.page">
                  <a :href="sourceLink(source)" target="_blank" rel="noopener">{{source.filename}}, str. {{source.page}}</a>
                </p>
              </article>
              <p class="section-hint">Součty bez výtahových šachet. Čistou vytápěnou plochu určete podle rozsahu vytápění.</p>
            </details>
            <details v-if="sectionSources.length" class="known">
              <summary>Doložené údaje k tomuto oddílu</summary>
              <details v-for="field in sectionSources" :key="field.key">
                <summary>{{field.label}}</summary>
                <article v-for="(row,i) in field.observations" :key="i">
                  <strong v-if="row.quality==='conflict'">Rozpor v podkladech</strong>
                  <p>{{row.value}}</p>
                  <a :href="sourceLink(row)" target="_blank" rel="noopener">{{row.filename}}, str. {{row.page}} · {{row.locator}}</a>
                </article>
              </details>
            </details>
            <p role="alert" class="inline-error" v-if="attempted && problems[index].length">{{feedback}}</p>
            <surface-editor v-if="group.part" :draft="d" :group="group" :focus-row="focusRow" :attempted="showStatus"></surface-editor>
            <div v-if="fields(group).length" class="m-fields">
              <div v-for="f in fields(group)" :key="f.key" class="m-field" :class="{span:f.kind==='text' && (group.key!=='identity'||f.key==='identity.address'),changed:changed(f),missing:practice&&invalid(f)}">
                <label :for="prefix+'value-'+f.key">{{f.label}}<small v-if="f.unit"> · {{f.unit}}</small><small v-if="!required(f)"> (volitelné)</small><small v-if="practice&&invalid(f)" class="missing-label"> · {{String(v[f.key]??'').trim()?'Opravit':'Doplnit'}}</small><small v-else-if="String(v[f.key]??'').trim() && String(v[f.key])===String(model.initial.values[f.key]) && (f.from_source||f.assumed)"> · {{f.from_partial_source?'doplnit a ověřit':f.from_source?'převzato':'předpoklad'}}</small></label>
                <select v-if="f.choices" :value="v[f.key]??''" @change="v[f.key]=$event.target.value" :id="prefix+'value-'+f.key" :required="required(f)" :aria-describedby="attempted&&invalid(f)?prefix+'error-'+f.key:null" :aria-invalid="attempted&&invalid(f)">
                  <option value="" :disabled="required(f)">Vyberte…</option><option v-for="(title,key) in f.choices" :value="key">{{title}}</option>
                </select>
                <textarea v-else-if="f.kind==='text' && (group.key==='notes'||f.optional||model.native||String(model.initial.values[f.key]??'').length>90)" v-model="v[f.key]" rows="3" maxlength="12000" :id="prefix+'value-'+f.key" :required="required(f)" :aria-describedby="attempted&&invalid(f)?prefix+'error-'+f.key:null" :aria-invalid="attempted&&invalid(f)"></textarea>
                <span v-else class="cat-input"><input :value="localized(v[f.key])" :type="f.kind==='date'?'date':'text'" @input="v[f.key]=$event.target.value"
                  :inputmode="f.kind==='integer'?'numeric':f.kind==='number'?'decimal':null" :id="prefix+'value-'+f.key" :required="required(f)" :aria-describedby="attempted&&invalid(f)?prefix+'error-'+f.key:null" :aria-invalid="attempted&&invalid(f)" :placeholder="f.key==='envelope_area'?'Součet řádků':null">
                  <pick :spec="fieldSpec(f,v)"></pick></span>
                <pick v-if="f.kind==='text'" :spec="noteSpec(f)" label="Katalog"></pick>
                <small class="restore" v-if="changed(f)"><button type="button" class="link" @click.prevent="resetField(f)">Vrátit původní hodnotu</button></small>
                <small class="outdated" v-if="outdated.includes(f.key)">Parametry se změnily. Původní popis se do PDF nepřevezme, dokud ho neupravíte.</small>
                <small class="field-error" :id="prefix+'error-'+f.key" v-if="attempted&&invalid(f)">{{errorFor(f)}}</small>
              </div>
            </div>
            <service-rows v-if="!model.native" :draft="d" :group="group" :light-fields="model.light_fields"></service-rows>
            <div v-if="group.key==='envelope'" class="envelope">
              <div class="envelope-sum">
                <strong>Celkem {{total.toLocaleString('cs-CZ',{maximumFractionDigits:3})}} m²</strong>
                <button class="link" v-if="v.envelope_area" @click="v.envelope_area=''">Použít součet řádků</button>
              </div>
              <p v-if="mismatch" class="inline-error">Součet konstrukcí nesouhlasí s doloženou plochou obálky.</p>
              <div class="element-row element-hdr"><span>Konstrukce</span><span>Orientace</span><span>m²</span><span>U · W/(m²·K)</span></div>
              <div v-for="(e,i) in d.elements" :key="i" class="element-row">
                <select :aria-label="'Konstrukce '+(i+1)" :value="e.kind" @change="setKind(e,$event.target.value)">
                  <option v-for="(name,key) in kinds" :value="key">{{name}}</option>
                </select>
                <select :aria-label="'Orientace '+(i+1)" v-model="e.orientation" @change="delete e.azimuth_deg" :disabled="e.orientation==='horizontal'">
                  <option v-if="e.orientation==='horizontal'" value="horizontal">Vodorovná</option>
                  <option v-else v-for="(name,key) in directions" :value="key">{{name}}</option>
                </select>
                <label v-for="key in ['area','u']" class="element-value">
                  <small>{{key==='area'?'Plocha · m²':'U · W/(m²·K)'}}</small>
                  <span class="cat-input"><input :aria-label="(key==='area'?'Plocha m² ':'U ')+(i+1)" :placeholder="key==='area'?'m²':'U'" :readonly="key==='u'&&!!e.layers?.length" :value="key==='u'&&e.layers?.length?localized(+transmittance(e,v).toFixed(5)):localized(e[key])" @input="e[key]=$event.target.value" inputmode="decimal" :aria-invalid="showStatus&&!(key==='u'?transmittance(e,v)>0:Number(String(e[key]).replace(',','.'))>0)">
                  <pick v-if="key==='u'&&!e.layers?.length" :spec="elementPreset(e)"></pick></span>
                </label>
                <div class="row-tools">
                  <button @click="editGroup('part_'+e.kind,i)" :aria-label="'Upravit detail '+(i+1)" title="Podrobnosti prvku">✎</button>
                  <button @click="add(e)" :disabled="d.elements.length>=65" :aria-label="'Duplikovat řádek '+(i+1)" title="Duplikovat řádek">⧉</button>
                  <button @click="askRemove('řádek '+(i+1),()=>d.elements.splice(i,1))" :aria-label="'Odebrat řádek '+(i+1)" title="Odebrat řádek">×</button>
                </div>
              </div>
              <button class="link add-element" @click="add()" :disabled="d.elements.length>=65">+ Přidat konstrukci</button>
            </div>
            <div v-if="group.tree&&Object.keys(group.tree).length" class="native-inputs">
              <h3>Podrobné vstupy jádra</h3>
              <operand-fields :inputs="d.tree.inputs" :obj="group.tree" path="inputs"></operand-fields>
            </div>
            </fieldset>
            <footer class="edit-next">
              <button v-if="index>0" class="link" @click="go(index-1)">← Zpět</button>
              <button v-if="index+1<groups.length" class="secondary" @click="go(index+1)">{{groups[index+1].title}} →</button>
              <button v-else-if="!practice" class="primary" :disabled="readonly||requiresDetailed" @click="calculate">Vypracovat PENB</button>
            </footer>
          </div>
        </fieldset>
      </template>
    </section>`,
};
