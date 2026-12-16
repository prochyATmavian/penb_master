import { Pick, answerSpec } from "./catalogue.js?v=3";
import { VoiceInput } from "./intake.js?v=8";
import { windowLink } from "./session.js?v=2";

// Presentation only. Field keys, permitted codes, branching and validation stay in studio.contract.
const wording = {
  "identity.address": ["Kde dům stojí?", "Uveďte obec, ulici, číslo domu a PSČ."],
  "identity.parcel": ["Na které parcele dům stojí?", "Z katastru opište název katastrálního území a číslo parcely včetně případného lomítka."],
  "identity.period": ["Kdy se dům postavil a kdy se upravoval?", "Připište, co se měnilo. Například výměna oken v roce 2015 nebo zateplení střechy v roce 2020."],
  "identity.heritage": ["Je chráněný samotný dům, nebo se nachází v památkově chráněném území?"],
  "purpose.reason": ["K čemu potřebujete průkaz?", "Vyberte hlavní důvod, například prodej, pronájem nebo stavbu nového domu."],
  "purpose.state": ["Který stav domu má průkaz hodnotit?", "Zvolte dnešní stav, plánovanou podobu podle projektu nebo skutečné provedení po dokončení stavby."],
  "purpose.public_authority": ["Sídlí v budově úřad nebo jiný orgán veřejné moci?", "Například obecní úřad nebo soud."],
  "purpose.public_access": ["Má do budovy běžně přístup veřejnost?", "Například zákazníci obchodu nebo návštěvníci úřadu."],
  "purpose.date": ["K jakému datu se má stav domu hodnotit?"],
  "purpose.scope": ["Má průkaz zahrnovat celý dům, nebo jen jeho část?"],
  "purpose.part": ["Kterou část domu chcete hodnotit?", "Popište, kde tato část začíná a končí, a doplňte také velikost celé budovy."],
  "purpose.change": ["Co se bude stavět nebo upravovat?", "Popište rozsah prací, například přístavbu patra, zateplení fasády nebo výměnu vytápění."],
  "purpose.decision_event": ["Podle které události se má určit datum posouzení stavby?", "Vyberte, v jaké fázi je povolení nebo zahájení stavby."],
  "purpose.decision_date": ["Kdy k vybrané události došlo?", "U povolení opište den nabytí právní moci."],
  "purpose.original_area": ["Jak velká byla vytápěná část před úpravami?", "Sečtěte plochy vytápěných podlaží včetně obvodových zdí."],
  "purpose.changed_envelope": ["Kolik čtverečních metrů stěn, oken, střech a podlah se upravuje?", "Sečtěte jen plochy, kterých se stavební změna týká. Okna a dveře započítejte jen jednou."],
  "purpose.final_envelope": ["Jak velká bude po úpravách celá plocha kolem vytápěných místností?", "Sečtěte stěny, okna, dveře, střechu a podlahy, které oddělují vytápěné místnosti od venku, země nebo nevytápěných prostor."],
  "purpose.exemptions": ["Platí pro dům výjimka z energetických požadavků?", "Pokud ano, uveďte důvod a doklad. Pokud žádná neplatí, napište „bez výjimky“."],
  "purpose.project": ["Bude průkaz součástí projektu stavby?"],
  "purpose.designers": ["Kdo stavbu připravuje?", "Z titulní strany projektu opište název stavby, stavebníka, projektanty, čísla autorizace a stupeň dokumentace."],
  "geometry.plans": ["Jak velká jsou jednotlivá podlaží a jaký mají tvar?", "U každého podlaží doplňte chybějící vnější rozměry a výšku. U nepravidelného tvaru pomůže označení konkrétní části výkresu."],
  "geometry.north": ["Kam míří horní okraj půdorysu?", "Zadejte úhel od severu po směru hodinových ručiček. Sever je 0°, východ 90°, jih 180° a západ 270°."],
  "geometry.volume": ["Jaký objem má vytápěná část domu včetně stěn?", "U jednoduchého kvádru vynásobte vnější délku, šířku a výšku. U členitého domu sečtěte objemy jednotlivých částí."],
  "reference_area.area": ["Jak velká jsou všechna vytápěná podlaží dohromady?", "Měřte po vnějším obvodu včetně stěn. Samotný součet ploch místností z výkresu je obvykle menší."],
  "zones.uses": ["Které místnosti se vytápějí a k čemu slouží?", "Uveďte i společné prostory. Například „Byt v patře se vytápí, schodiště a sklep jsou bez topení.“"],
  "zones.flats": ["Kolik samostatných bytů je v domě?", "V rodinném domě s jednou domácností a jedním bytem zadejte 1. Pokud v budově nejsou byty, zadejte 0."],
  "zones.areas": ["Kolik místa zabírá každá vytápěná část domu?", "Rozdělte plochu podle využití, například na byty a obchod. U každé části uveďte m² včetně obvodových zdí."],
  "opaque.walls": ["Z čeho jsou venkovní stěny a čím jsou zateplené?", "Pro každou stranu domu uveďte materiál, tloušťku zdi, druh a tloušťku izolace a plochu bez oken a dveří."],
  "opaque.top": ["Co odděluje vytápěné místnosti od střechy nebo půdy?", "Popište vrstvy střechy nebo stropu. Uveďte, kde je izolace, z čeho je a jak je silná."],
  "opaque.base": ["Jak jsou izolované podlahy a stěny u země nebo nevytápěných místností?", "Rozlište třeba podlahu na zemině a podlahu nad sklepem. Ke každé připište plochu, materiály a tloušťky."],
  "openings.inventory": ["Kolik oken a venkovních dveří je na každé straně domu a jak jsou velké?", "Stačí počet, šířka a výška každého typu, případně celková plocha oken a dveří zvlášť. Nezapomeňte na střešní okna."],
  "openings.types": ["Jaká okna a venkovní dveře jsou v domě?", "Uveďte materiál rámu, počet skel a stáří. Pokud máte technický list, připište také, kolik tepla okno nebo dveře propustí (Uw, Ud), propustnost slunce (g) a podíl rámu."],
  "bridges.details": ["Pokračuje zateplení i kolem oken a tam, kde se stěny spojují se střechou a podlahou?", "Popište, kde izolace navazuje a kde je přerušená. Pokud projekt uvádí přirážku za tepelné mosty, můžete ji opsat."],
  "boundaries.contacts": ["Co je za stěnami a pod podlahou vytápěných místností?", "Uveďte, kde je venku vzduch, zemina, sklep nebo sousední dům. Doplňte plochy a zda se sousední místnosti vytápějí."],
  "shading.details": ["Co brání slunci svítit do oken?", "Popište, která okna zakrývá přesah střechy, balkon nebo žaluzie. Připište rozměry a způsob ovládání. Pokud nic nestíní, napište to."],
  "profiles.operation": ["Kdy a kolik lidí budovu obvykle využívá?", "Například čtyři lidé bydlí v domě celý rok a kancelář v přízemí se používá jen ve všední dny."],
  "heating.kind": ["Čím se v domě topí?", "Pokud se běžně používá více zdrojů, vyberte společnou možnost pro více zdrojů."],
  "heating.equipment": ["Jaké zařízení vytápí které místnosti?", "Uveďte typ zařízení a výkon ze štítku. Doplňte, kde jsou radiátory nebo podlahové topení a jak se nastavuje teplota."],
  "heating.network": ["Kdo dodává teplo z teplárny?", "Opište dodavatele a dostupné údaje o výrobě tepla. Pokud dům není připojený, napište „bez připojení“."],
  "cooling.present": ["Je v domě napevno instalovaná klimatizace nebo jiné chlazení?", "Počítá se i zařízení jen v jedné místnosti."],
  "cooling.details": ["Které místnosti se chladí a jakým zařízením?", "Ze štítku opište typ a chladicí výkon. Připište, jak se chlazení ovládá a na kolik stupňů je nastavené."],
  "ventilation.kind": ["Jak se do místností dostává čerstvý vzduch?", "Vyberte větrání okny, odtah ventilátorem, větrací jednotku s přívodem i odtahem, nebo kombinaci."],
  "ventilation.details": ["Kde jsou ventilátory nebo větrací jednotky a kdy běží?", "U každého zařízení uveďte obsluhované místnosti, průtok vzduchu v m³/h a dobu provozu."],
  "humidity.present": ["Je v domě zařízení pro zvlhčování nebo odvlhčování vzduchu?"],
  "humidity.details": ["Kde a kdy se upravuje vlhkost vzduchu?", "Uveďte typ zařízení, výkon, místnosti a dobu provozu."],
  "dhw.kind": ["Kde se ohřívá voda pro sprchování a mytí?", "Jeden společný bojler nebo kotel pro celý dům znamená centrální ohřev. Vlastní ohřívače v bytech nebo u umyvadel znamenají místní ohřev."],
  "dhw.details": ["Čím se voda ohřívá a jak se dostává ke kohoutkům?", "Uveďte zdroj ohřevu a kudy vedou rozvody. Připište známé délky potrubí, teplotu studené vody a tepelné ztráty."],
  "lighting.details": ["Čím se v jednotlivých místnostech svítí?", "Popište typ světel, vypínače nebo čidla a přístup denního světla. Pokud máte výpočet osvětlení, připište hodnoty a místnosti, ke kterým patří."],
  "renewables.pv": ["Vyrábí dům elektřinu pomocí fotovoltaických panelů?", "Panely, které pouze ohřívají vodu, patří do otázky o dalších zdrojích."],
  "renewables.pv_kwp": ["Jaký je celkový výkon fotovoltaických panelů?", "Sečtěte výkony všech panelů ve wattech a vydělte tisícem."],
  "renewables.pv_details": ["Co se děje s přebytky elektřiny?", "Například ohřev vody, přetok do sítě nebo omezení výroby. Při více skupinách panelů doplňte jejich výkony, směry a sklony."],
  "renewables.other": ["Má dům ještě jiný vlastní zdroj energie?", "Například solární ohřev vody nebo zařízení, které současně vyrábí elektřinu a teplo."],
  "renewables.other_details": ["Co tento zdroj vyrábí a kde se energie využívá?", "Připište typ, výkon a parametry ze štítku zařízení."],
  "alternatives.options": ["Zvažoval se pro dům i jiný způsob vytápění nebo výroby energie?", "Uveďte, co se posuzovalo, jak to dopadlo a proč. Například zda je možné instalovat tepelné čerpadlo nebo dům připojit k teplárně."],
  "alternatives.measures": ["Jaké úpravy pro snížení spotřeby energie se zvažují?", "Rozlište návrhy a schválené úpravy. U každé připište, zda máte rozpočet, výměry nebo odhad úspory."],
};

export function questionText(q) {
  if(q.takeoff){
    const labels={
      "openings.inventory":"Co ještě chybí u vyznačených oken a dveří?",
      "openings.types":"Které vlastnosti zbývá u oken a dveří doplnit?",
      "opaque.walls":"Co zbývá ověřit u uvedených stěn?",
      "opaque.top":"Co ještě chybí u střechy a stropů?",
      "opaque.base":"Co zbývá doplnit u podlah a konstrukcí u země?",
    };
    return {label:labels[q.key]||q.label,hint:"Vyberte položku v soupisu nebo dopište jen chybějící údaje. Vyplněné hodnoty už máme."};
  }
  const [label, hint=""]=wording[q.key] || [q.label,q.hint];
  return {label,hint};
}

const groupTitles = {
  identity:"Údaje o budově", purpose:"Účel a rozsah průkazu", geometry:"Rozměry a orientace domu",
  reference_area:"Plocha vytápěných podlaží", zones:"Místnosti a jejich využití",
  opaque:"Stěny, střechy, stropy a podlahy", openings:"Okna a dveře",
  bridges:"Zateplení spojů a rohů", boundaries:"Okolí stěn a podlah", shading:"Stínění oken",
  profiles:"Běžný provoz domu", heating:"Vytápění", cooling:"Chlazení", ventilation:"Větrání",
  humidity:"Úprava vlhkosti", dhw:"Příprava teplé vody", lighting:"Osvětlení",
  renewables:"Vlastní výroba energie", alternatives:"Možné úspory energie",
};
export const questionGroup = q => groupTitles[q.group] || q.group_label;

// Older reviews use drawing abbreviations. Expand only in the question, never in the evidence.
const abbreviations = {
  NP:"nadzemní podlaží", PP:"podzemní podlaží", SZ:"severozápadní", SV:"severovýchodní",
  JZ:"jihozápadní", JV:"jihovýchodní", Uw:"Uw (prostup tepla oknem)", Ud:"Ud (prostup tepla dveřmi)",
};
export const gapText = text => (text || "")
  .replace(/\b(NP|PP|Uw|Ud)\b|\b(SZ|SV|JZ|JV)(?=\s+(?:stran|fasád|stěn))/gu, key=>abbreviations[key])
  .replace(/\btypy výplní(?!\p{L})/gu,"typy oken a dveří")
  .replace(/\bhodnota g\b/gu,"propustnost sluneční energie (g)");

// These can help the user work out a missing number. They are never presented as its source.
const relatedFields = {
  "geometry.volume": ["geometry.plans"],
  "reference_area.area": ["geometry.plans","zones.areas"],
  "zones.areas": ["geometry.plans","zones.uses"],
  "openings.types": ["openings.inventory"],
  "openings.inventory": ["openings.types"],
};
const observations = q => q?.observations || q?.sources || [];
const readable = (q,value) => q.choices?.[value] ?? String(value ?? "");
const conflict = entries => entries.some(o=>o.quality==="conflict") ||
  new Set(entries.filter(o=>o.quality==="complete").map(o=>o.value)).size>1;

export function citedPages(question, form, doc) {
  const sources=new Map();
  const files=new Map(doc.evidence.map(f=>[f.id,f]));
  const append=(q,related)=>{
    for(const entry of observations(q)){
      const file=files.get(entry.asset_id);
      const page=entry.page ?? 1;
      if(!file || !Number.isInteger(page) || page<1 || page>(file.pages||1))continue;
      const key=file.id+"/"+page;
      if(!sources.has(key))sources.set(key,{key,file,page,related,entries:[],
        label:file.filename+(/\.pdf$/i.test(file.filename)||file.pages>1?" · str. "+page:"")});
      const group=sources.get(key);
      const locator=String(entry.locator||"").trim();
      const value=readable(q,entry.value);
      if(group.entries.some(e=>e.locator===locator && e.value===value))continue;
      group.entries.push({value,raw:entry.value,locator,quality:entry.quality,field:q.key});
    }
  };
  append(question,false);
  if(!sources.size)for(const key of relatedFields[question.key]||[]){
    append([...form.questions,...form.known].find(q=>q.key===key),true);
  }
  return [...sources.values()];
}

// Group by asserted value, keeping page-specific quotations in the preview.
export function answerVariants(q,doc){
  return (q.variants||[]).map(item=>({
    ...item, label:readable(q,item.value),
    pages:citedPages({...q,observations:item.refs},{known:[],questions:[]},doc),
  })).filter(item=>item.pages.length);
}

export const SourceDialog = {
  inject:["portalApi"],
  props:{source:Object,question:Object,base:String,doc:Object,canUse:Boolean},
  emits:["close","use"],
  data:()=>({loading:true,error:"",text:"",zoom:false}),
  computed:{
    url(){
      const id=encodeURIComponent(this.source.file.id);
      const path=this.base ? this.base+"/files/"+id :
        "/api/projects/"+encodeURIComponent(this.doc.id)+"/assets/"+id+"/page";
      return path+"?page="+this.source.page;
    },
  },
  async mounted(){
    this.$refs.dialog.showModal();
    if(this.source.file.preview)return;
    try{
      const data=await this.portalApi(this.url);
      this.text=data.text||"Tento soubor neobsahuje čitelný text.";
    }catch{this.error="Text se nepodařilo zobrazit.";}
    finally{this.loading=false;}
  },
  methods:{
    windowLink,
    use(entry){
      if(this.base || !this.canUse || this.source.related)return;
      this.$emit("use",entry.raw);
      this.$refs.dialog.close();
    },
    usable(entry){
      const q=this.question;
      if(!this.canUse || this.source.related || this.base || !entry.value.trim())return false;
      if(q.choices)return Object.hasOwn(q.choices,entry.raw);
      if(q.kind==="date")return /^\d{4}-\d{2}-\d{2}$/.test(entry.raw);
      if(q.kind==="text")return entry.raw!==q.basis;
      return typeof entry.raw==="number";
    },
  },
  template:`
    <dialog class="source-dialog" ref="dialog" :aria-label="source.label" @close="$emit('close')">
      <div class="dialog-head">
        <h2>{{source.label}}</h2>
        <button type="button" class="secondary" autofocus @click="$refs.dialog.close()">Zavřít</button>
      </div>
      <div class="source-columns">
        <section class="source-reading">
          <h3>{{source.related ? 'Související údaje' : 'Co rozbor v podkladech našel'}}</h3>
          <article v-for="(item,index) in source.entries" :key="index">
            <small v-if="item.locator">{{item.locator}}</small>
            <p>{{item.value}}</p>
            <button type="button" v-if="usable(item)" class="link" @click="use(item)">Vložit do odpovědi</button>
          </article>
        </section>
        <section class="source-sheet" aria-label="Náhled podkladu">
          <p v-if="loading" role="status">Načítám podklad…</p>
          <p v-if="error" role="alert">{{error}}</p>
          <button type="button" v-else-if="source.file.preview" class="source-zoom" :class="{zoom}"
            :aria-label="zoom?'Zmenšit výkres':'Zvětšit výkres'" @click="zoom=!zoom">
            <img :src="windowLink(url)" :alt="source.label" @load="loading=false"
              @error="loading=false;error='Náhled se nepodařilo načíst.'">
          </button>
          <p v-else-if="!loading" class="source-text">{{text}}</p>
        </section>
      </div>
    </dialog>`,
};

export const QuestionRow = {
  name:"QuestionRow",
  components:{Pick,VoiceInput,SourceDialog},
  props:{q:Object,form:Object,doc:Object,base:String,known:Boolean,busy:Boolean,dictating:Boolean,
    value:[String,Number],heat:[String,Number]},
  emits:["update","save","dictate","estimate","inspect","rooms"],
  data:()=>({source:null,trial:null,expanded:false,editing:false,trialEstimate:null}),
  computed:{
    copy(){
      if(this.q.automatic){
        const label={"purpose.date":"Datum posouzení","purpose.exemptions":"Výjimky","alternatives.measures":"Doporučená opatření",
          "alternatives.options":"Alternativní zdroje energie","bridges.details":"Přirážka na tepelné vazby"}[this.q.key];
        if(label)return {label,hint:this.q.key==="bridges.details"?"Uveďte ΔU ve W/(m²·K), případně popište podrobný výpočet.":""};
      }
      if(this.q.guidance)return {label:this.q.key==="purpose.exemptions"?"Chcete uplatnit výjimku?":this.q.label,hint:this.q.guidance};return questionText(this.known?{...this.q,takeoff:null}:this.q);},
    fixedState(){return this.form?.building && ["purpose.state","purpose.date"].includes(this.q.key);},
    automatic(){return this.base ? this.trialEstimate ?? !!this.q.estimate : !!this.q.estimate;},
    previewChildren(){
      if(!this.base || this.trial==null || this.automatic)return [];
      return (this.form.branches||[]).filter(f=>f.when[0]===this.q.key && f.when[1].includes(this.trial)
        && ![...this.form.questions,...this.form.known].some(q=>q.key===f.key));
    },
    parent(){
      const control=this.q.when?.[0];
      if(!control)return "";
      const parent=this.form.known.find(f=>f.key===control);
      return parent && parent.choices ? parent.choices[parent.value] : "";
    },
    gap(){return gapText(this.q.gap);},
    pages(){return citedPages(this.q,this.form,this.doc);},
    visiblePages(){return this.expanded?this.pages:this.pages.slice(0,5);},
    variants(){return this.known && !this.editing ? [] : answerVariants(this.q,this.doc);},
    mentions(){return answerVariants({...this.q,variants:this.q.mentions},this.doc);},
    visibleVariants(){return this.expanded ? this.variants : this.variants.slice(0,3);},
    disputed(){return this.q.disputed ?? conflict(observations(this.q));},
    shown(){return this.base ? this.trial ?? this.value : this.value;},
    entered(){return readable(this.q,this.q.value);},
    changed(){return String(this.shown)!==String(this.q.answer??"");},
    preset(){
      const spec=answerSpec({...this.q,label:this.copy.label},{"heating.kind":this.heat},
                            this.shown,v=>this.edit(String(v)));
      if(!spec?.entries.length)return null;
      // Do not load or edit the administrator's personal catalogue in someone else's project.
      if(this.base)return {...spec,accept:null,current:null,hint:"Výběr si můžete vyzkoušet. Odpověď v projektu se nezmění."};
      return spec;
    },
    choiceCount(){return Object.keys(this.q.choices||{}).length;},
    choicePrompt(){
      const n=this.choiceCount;
      return "Vyberte odpověď · "+n+(n===1?" možnost":n<5?" možnosti":" možností");
    },
  },
  methods:{
    takeVariant(option){
      if(this.automatic||this.busy||this.dictating)return;
      this.edit(option.value);
      if(!this.base)this.$nextTick(()=>this.$refs.input?.focus({preventScroll:true}));
    },
    ownAnswer(){
      if(this.variants.some(o=>String(o.value)===String(this.shown)))this.edit("");
      this.$nextTick(()=>this.$refs.input?.focus());
    },
    toggleEstimate(event){
      const on=event.target.checked;
      if(this.base){this.trialEstimate=on;this.trial=null;return;}
      event.target.checked=!!this.q.estimate;
      if(!this.busy && !this.dictating)this.$emit("estimate",on);
    },
    edit(value){
      if(this.base)this.trial=value;
      else this.$emit("update",value);
    },
    select(value){
      this.edit(value);
      if(!this.base)this.save();
    },
    save(){
      if(!this.base && !this.busy && !this.dictating)this.$emit("save");
    },
    use(value){
      if(this.base)return;
      if(this.variants.length){this.takeVariant({value});return;}
      const current=this.shown;
      this.edit(this.q.kind==="text" && this.q.key!=="identity.address" && current && current!==value
        ? current+"\n"+value : value);
      this.$nextTick(()=>this.$refs.input?.focus());
    },
  },
  template:`
    <section class="qrow interview-row" :class="{'known-row':known}">
      <small v-if="!known && parent && !['Ano','Ne'].includes(parent)" class="branch-parent">{{parent}}</small>
      <label v-if="!known" :for="automatic?null:q.key">{{copy.label}} <small v-if="q.unit">({{q.unit}})</small></label>
      <template v-else>
        <strong>{{copy.label}}</strong>
        <p class="known-value">{{entered}} {{q.unit||''}}</p>
        <small v-if="q.automatic" class="auto-note"><b>{{({estimate:"Pracovní odhad",intake:"Vstupní dotazník",proposal:"Návrh systému",rule:"Automaticky",evidence:"Z podkladů"})[q.automatic.kind]}}</b> · {{q.automatic.reason}}</small>
        <small v-else-if="fixedState">Stav se mění v nabídce Průchod.</small>
      </template>
      <p v-if="copy.hint && !known && !automatic" class="qh" :id="q.key+'-hint'">{{copy.hint}}</p>
      <button v-if="!known && q.key==='zones.uses' && form.building?.plan?.pages.some(p=>doc.evidence.some(f=>f.preview&&f.id===p.asset_id))"
        type="button" class="secondary" :disabled="busy||dictating" @click="$emit('rooms')">Otevřít půdorysy</button>
      <button v-if="!base && q.guidance && q.key==='purpose.exemptions' && !automatic && !known"
        type="button" class="secondary" :disabled="busy||dictating" @click="select('Pro výpočet neuplatňujeme výjimku.')">Pokračovat bez výjimky</button>
      <div v-if="q.takeoff && !known" class="v2-focus">
        <p v-if="!q.takeoff.covered">Zkontrolujte, jestli v soupisu něco nechybí, a potvrďte jeho rozsah.</p>
        <button type="button" class="link" @click="$emit('inspect',q.takeoff.group)">Otevřít soupis ({{q.takeoff.rows}})</button>
        <div v-if="!automatic">
          <button v-for="r in q.takeoff.gaps.slice(0,3)" type="button" class="v2-gap" @click="$emit('inspect',q.takeoff.group,r.id)">
            <b>{{r.label}}</b> · {{r.missing.join(', ')}}
          </button>
          <details v-if="q.takeoff.gaps.length>3"><summary>Další položky ({{q.takeoff.gaps.length-3}})</summary>
            <button type="button" class="v2-gap" v-for="r in q.takeoff.gaps.slice(3)" @click="$emit('inspect',q.takeoff.group,r.id)">
              <b>{{r.label}}</b> · {{r.missing.join(', ')}}
            </button>
          </details>
        </div>
      </div>
      <div v-else-if="variants.length || pages.length || q.gap || q.basis" class="question-evidence">
        <template v-if="variants.length">
          <p v-if="disputed" class="evidence-warning">Podklady se liší. Který údaj platí pro tento dům?</p>
          <p v-else class="evidence-title">Co uvádějí podklady</p>
          <div class="variant-list">
            <article v-for="option in visibleVariants" :key="String(option.value)" class="answer-variant"
              :class="{chosen:!automatic && String(shown)===String(option.value)}">
              <small v-if="option.quality==='partial'">Dílčí údaj</small>
              <p>{{option.label}} {{q.unit||''}}</p>
              <div class="source-links">
                <button v-for="s in option.pages.slice(0,2)" :key="s.key" type="button" class="source-link"
                  :title="'Otevřít '+s.label" aria-haspopup="dialog" @click="source=s">
                  <ui-icon name="file"></ui-icon>{{s.label}}
                </button>
              </div>
              <details v-if="option.pages.length>2" class="variant-extra">
                <summary>Další výskyty ({{option.pages.length-2}})</summary>
                <div class="source-links"><button v-for="s in option.pages.slice(2)" :key="s.key" type="button"
                  class="source-link" aria-haspopup="dialog" @click="source=s">{{s.label}}</button></div>
              </details>
              <button v-if="!automatic" type="button" class="secondary use-variant"
                :aria-pressed="String(shown)===String(option.value)" :disabled="busy||dictating"
                @click="takeVariant(option)">{{String(shown)===String(option.value)?'Vybráno':'Převzít údaj'}}</button>
            </article>
          </div>
          <button v-if="variants.length>3" type="button" class="link" @click="expanded=!expanded">
            {{expanded?'Skrýt další údaje':'Další údaje z podkladů ('+(variants.length-3)+')'}}
          </button>
          <details v-if="mentions.length" class="variant-extra">
            <summary>Další zmínky o pozemcích ({{mentions.length}})</summary>
            <p>Mohou se týkat okolních pozemků nebo v nich chybí název katastrálního území.</p>
            <article v-for="item in mentions" :key="item.value" class="plot-mention">
              <p>{{item.label}}</p>
              <div class="source-links">
                <button v-for="s in item.pages" :key="s.key" type="button" class="source-link"
                  aria-haspopup="dialog" @click="source=s">{{s.label}}</button>
              </div>
            </article>
          </details>
        </template>
        <p v-else-if="disputed && !known" class="evidence-warning">Údaj se nepodařilo jednoznačně ověřit.</p>
        <p v-if="gap && gap!==copy.label" class="question-gap"><strong>Co u tohoto domu ještě chybí</strong> {{gap}}</p>
        <div v-if="!variants.length && pages.length" class="source-links">
          <span>{{pages[0].related?'Související podklady':'Z podkladů'}}</span>
          <button type="button" v-for="s in visiblePages" :key="s.key" class="source-link" aria-haspopup="dialog"
            :title="'Otevřít '+s.label" @click="source=s">
            <ui-icon name="file"></ui-icon>{{s.label}}<template v-if="q.choices && s.entries.length===1 && !s.related"> · {{s.entries[0].value}}</template>
          </button>
          <button v-if="pages.length>5" type="button" class="link" @click="expanded=!expanded">{{expanded?'Méně':'+ další ('+(pages.length-5)+')'}}</button>
        </div>
        <details v-if="q.basis" class="question-basis">
          <summary>{{q.kind==='text'&&!variants.length?'Co už víme a připojíme k odpovědi':'Co už víme z podkladů'}}</summary><p>{{q.basis}}</p>
        </details>
      </div>
      <p v-else-if="!known && q.group!=='purpose' && choiceCount" class="missing-source">V podkladech jsme odpověď nenašli.</p>
      <button v-if="known && !fixedState && (!base || choiceCount || preset || q.variants?.length)" type="button" class="link known-edit" :aria-expanded="editing"
        @click="editing=!editing">{{editing?'Skrýt možnosti':base?'Prohlédnout možnosti':'Upravit údaj'}}</button>
      <p v-if="known && editing && copy.hint" class="qh" :id="q.key+'-hint'">{{copy.hint}}</p>
      <div v-if="variants.length && !automatic" class="own-variant">
        <button type="button" class="link" :disabled="busy||dictating" @click="ownAnswer">{{choiceCount?'Vybrat jinou odpověď':'Zadat vlastní odpověď'}}</button>
        <small v-if="!base">Převzatý údaj můžete před uložením upravit.</small>
      </div>
      <form v-if="(!known || editing) && !automatic" class="qinput" @submit.prevent="save">
        <select v-if="choiceCount" ref="input" :id="q.key" :aria-label="copy.label" :value="shown"
          :aria-describedby="copy.hint?q.key+'-hint':null" :disabled="busy" @change="select($event.target.value)" required>
          <option value="" disabled>{{choicePrompt}}</option>
          <option v-for="(label,code) in q.choices" :key="code" :value="code">{{label}}</option>
        </select>
        <textarea v-else-if="q.kind==='text'" :id="q.key" :aria-label="copy.label" ref="input"
          :aria-describedby="copy.hint?q.key+'-hint':null" :value="shown" rows="2" maxlength="12000"
          :readonly="!!base && !variants.length" @input="edit($event.target.value)" required></textarea>
        <input v-else :type="q.kind==='date'?'date':'number'" :id="q.key" ref="input" :aria-label="copy.label"
          :aria-describedby="copy.hint?q.key+'-hint':null" :value="shown" @input="edit($event.target.value)"
          :readonly="!!base && !variants.length" :step="q.kind==='integer'?'1':'any'" :min="q.min" :max="q.max" required>
        <voice-input v-if="!base && q.kind==='text'" :disabled="busy" :text="shown" :limit="12000"
          @words="edit($event)" @busy="$emit('dictate',$event)"></voice-input>
        <pick v-if="preset" :spec="preset" :disabled="busy" label="Katalog"></pick>
        <button v-if="!base" type="submit" class="secondary" :disabled="busy||dictating||!changed">{{known?'Uložit změnu':'Uložit'}}</button>
        <button v-else-if="trial!=null" type="button" class="link" @click="trial=null">Zrušit ukázku</button>
      </form>
      <div v-if="(!known || (editing && q.original===null)) && !q.automatic && !(form?.building && ['purpose.exemptions','bridges.details','alternatives.measures','alternatives.options'].includes(q.key))" class="estimate-choice" :class="{automatic}">
        <label><input type="checkbox" :checked="automatic" :disabled="busy||dictating"
          :aria-label="'Odhadnout systémem · '+copy.label" @change="toggleEstimate">Odhadnout systémem</label>
        <span v-if="automatic">{{base && trialEstimate!=null?'Ukázka se neukládá.':'Po pokračování systém doplní i navazující údaje. Výsledek uvidíte ve výpočtu.'}}</span>
        <span v-else-if="known && !base">Nahradí uloženou odpověď. Změnu můžete vrátit.</span>
      </div>
      <div v-if="previewChildren.length" class="branch-trial">
        <strong>Navazující otázky · ukázka</strong>
        <question-row v-for="child in previewChildren" :key="child.key" :q="child" :form="form" :doc="doc"
          :base="base" :heat="heat" value=""></question-row>
      </div>
      <source-dialog v-if="source" :source="source" :doc="doc" :base="base" :question="q"
        :can-use="!known && !base && !automatic" @close="source=null" @use="use"></source-dialog>
    </section>`,
};
