import { windowLink } from "./session.js?v=2";
import { AnalysisPanel, elapsedText, PracticeUpload, newPractice } from "./upload.js?v=5";
import { IntakeForm, VoiceInput } from "./intake.js?v=7";
import { Pick, answerSpec, loadPresets } from "./catalogue.js?v=3";
import { ResultFeedback } from "./pilot.js?v=10";
import { ResultOverview } from "./results.js?v=1";

const numbers = new Intl.NumberFormat("cs-CZ", {maximumFractionDigits: 3});
const directions = {N:"S", NE:"SV", E:"V", SE:"JV", S:"J", SW:"JZ", W:"Z", NW:"SZ", horizontal:"Vodorovně"};
const kinds = {wall:"Stěna", window:"Okno", door:"Dveře", roof:"Střecha", ground:"Podlaha na zemině"};
const stages = [
  ["Dokumentace budovy", "K odpovědím zákazníka můžete přidat další výkresy, fotky nebo vlastní popis.", "Zpracovat podklady"],
  ["Doplnění údajů", "Vyzkoušejte si odpověď. Výpočet v ukázce používá vzorová data.", "Pokračovat ve zpracování"],
  ["Vstupy do výpočtu", "Takhle se údaje z dokumentace a dotazníku promítly do výpočtu za celý rok.", "Zobrazit výsledek"],
  ["Návrh PENB", "Ukázkový průkaz obsahuje grafický list a protokol A až K. Slouží pouze k ukázce aplikace.", "Projít znovu"],
];
const sheets = [
  ["plan", "Půdorysy", "Výměry tří podlaží"],
  ["layers", "Řez budovou", "Výška a vytápěný prostor"],
  ["grid", "Výkaz fasád", "Stěny, okna a dveře"],
];
const fmt = value => typeof value === "number" ? numbers.format(value) : value;
const normalize = text => String(text).normalize("NFD").replace(/\p{M}/gu,"").toLowerCase();

// Projects and the walkthrough share the same control and keyboard behavior.
export const ProjectModeSwitch = {
  props: {manual:Boolean, lockAi:Boolean, lockManual:Boolean, teaching:Boolean},
  emits: ["change"],
  template: `<div class="mode-switch" role="group" aria-label="Způsob zpracování">
    <button type="button" :aria-pressed="!manual" :disabled="lockAi"
      :data-guide="teaching && manual ? 'toggle' : null" @click="manual && $emit('change',false)">S AI</button>
    <button type="button" :aria-pressed="manual" :disabled="lockManual"
      :data-guide="teaching && !manual ? 'toggle' : null" @click="!manual && $emit('change',true)">Ručně</button>
  </div>`,
};

// One project start page for the workspace, the guest and the guided walkthrough.
export const ProjectHome = {
  props: {titleId:{type:String, default:"project-title"}, quota:Object, draftFull:Boolean, empty:Boolean, guest:Boolean},
  emits: ["create"],
  template: `<section class="project-home" :aria-labelledby="titleId">
      <div class="home-top">
        <div class="project-headings"><h1 :id="titleId" tabindex="-1">Moje projekty</h1>
          <slot name="heading"></slot>
        </div>
        <button v-if="!empty" type="button" class="primary" :disabled="draftFull" @click="$emit('create')"><ui-icon name="plus"></ui-icon>Založit projekt</button>
      </div>
      <p v-if="quota?.open_limit != null" class="pick-hint quota-summary">Rozpracované projekty {{quota.open}} / {{quota.open_limit}} · Dokončené tento měsíc {{quota.completed}} / {{quota.limit}}. <span v-if="draftFull">Pro založení dalšího projektu jeden rozpracovaný dokončete nebo odstraňte.</span></p>
      <div v-if="empty" class="empty-project panel">
        <div>
          <h2>{{guest?'Vyzkoušejte si PENB master':'Pojďme vytvořit první PENB'}}</h2>
          <slot name="intro">
            <p v-if="guest">Provedu vás celým postupem na vzorových datech. Nic se neuloží.</p>
            <p v-else>Nejdřív projekt pojmenujte. Pak si vyberete, jestli chcete využít AI, nebo zadat údaje ručně.</p>
          </slot>
        </div>
        <div class="project-cta">
          <img src="/assets/penbacek-side.png" alt="PENBík" width="300" height="300">
          <button type="button" class="primary" data-guide="create" :disabled="draftFull" @click="$emit('create')">
            <ui-icon name="plus"></ui-icon>Založit projekt
          </button>
        </div>
      </div>
      <slot></slot>
    </section>`,
};

export async function loadDemo(api, guest) {
  const [project, practice] = await Promise.all([
    api("/studio/demo/project.json"), api("/studio/demo/practice.json"),
  ]);
  if (guest) loadPresets(practice.presets, "demo");
  return {...project, practice};
}

export function customerForm(sample, draft) {
  const form = sample.practice.intake;
  return {...form, draft:draft.customer || form.draft,
    documents:{...form.documents, max_files:Math.max(0, form.documents.max_files - draft.files.length)}};
}

const DemoSheet = {
  props: {sample:Object, sheet:Number, scanning:Boolean},
  data: () => ({sheets, directions}),
  methods: {fmt},
  template: `<div class="demo-paper" :aria-live="scanning ? 'off' : 'polite'">
            <div class="demo-paper-head"><strong>{{sheets[sheet][1]}}</strong><span>List 0{{sheet+1}} / 03</span></div>
            <template v-if="sheet===0">
              <div class="demo-plates">
                <svg viewBox="0 0 280 195" aria-hidden="true" fill="none" stroke="currentColor">
                  <g v-for="n in 3" :key="n" :transform="'translate(0 '+((3-n)*37)+')'">
                    <path d="M22 51 115 7 250 61 208 81 126 48 73 73Z" fill="#fff" stroke-width="1.6"/>
                    <path d="M22 51v5l51 22 53-25 82 33 42-20v-5l-42 20-82-33-53 25Z" fill="#dbe9fe"/>
                    <path d="M35 45 74 61 124 37 220 75M59 34l25 10 54-27M91 19l23 10m-15 33L60 46M158 25l-26 13m58-1-26 13m58 0-27 13m-89-17 13 6m25-6-10 5m45 9-10 6m44 8-8 5"/>
                  </g>
                </svg>
                <div><small>Čistá podlahová plocha</small><strong>{{fmt(sample.net)}} m²</strong><span>{{sample.flats}} bytů · {{sample.floors.length}} podlaží</span></div>
              </div>
              <table><thead><tr><th>Podlaží</th><th>Místnosti</th><th>Čistá plocha</th></tr></thead>
                <tbody><tr v-for="f in sample.floors" :key="f.storey"><th>{{f.storey}}. NP</th><td>{{f.rooms}}</td><td>{{fmt(f.net_m2)}} m²</td></tr></tbody>
              </table>
              <p>Plochy jsou sečtené z výkazů místností po odečtení výtahové šachty. Kresba je schematická.</p>
            </template>
            <template v-else-if="sheet===1">
              <div class="demo-section">
                <svg viewBox="0 0 470 210" role="img" aria-label="Schéma řezu třemi vytápěnými podlažími" fill="none" stroke="currentColor">
                  <path d="M28 181h405M60 181V25h314v156M54 21h326v7H54z" stroke-width="2"/>
                  <g v-for="i in 3" :key="i" :transform="'translate(0 '+(i-1)*51+')'">
                    <path d="M60 29h314v46H60z" fill="#eaf3ff"/><path d="M60 76h314M138 28v48m164-48v48M65 36v31m304-31v31" stroke-width="2"/>
                    <path d="M190 75l44-44h18m-62 38h12v-8h8v-8h8v-8h8v-8h8M252 31l-44 44" opacity=".8"/>
                    <text x="86" y="56" fill="currentColor" stroke="none" font-size="12">{{4-i}}. NP</text>
                  </g>
                  <path d="M390 28h20m-20 48h20m-10-52v57m-5-48 10-10m-10 58 10-10"/>
                  <text x="409" y="56" fill="currentColor" stroke="none" font-size="12">{{fmt(sample.height)}} m</text>
                  <path d="M43 187h348M60 193h310" opacity=".45"/>
                </svg>
              </div>
              <dl class="demo-data"><div><dt>Vnější objem</dt><dd>{{fmt(sample.volume)}} m³</dd></div><div><dt>Světlá výška</dt><dd>{{fmt(sample.height)}} m</dd></div></dl>
              <p>Všechna podlaží patří do jedné vytápěné zóny. Řez je schematický.</p>
            </template>
            <template v-else>
              <table><thead><tr><th>Směr</th><th>Stěny</th><th>Okna</th><th>Dveře</th></tr></thead>
                <tbody><tr v-for="r in sample.facades" :key="r.direction"><th>{{directions[r.direction]}}</th>
                  <td>{{fmt(r.wall)}}</td><td>{{fmt(r.window)}}</td><td>{{fmt(r.door)}}</td></tr></tbody>
              </table>
              <p>Plochy jsou v m². U stěn jsou už odečtené otvory pro okna a dveře.</p>
            </template>
          </div>`,
};

// The sample has a plan per floor, one section, one facade schedule and one
// questionnaire. Locally selected files never contribute to these counts.
export function demoProgress(step, sample, ms) {
  const plans = sample.floors.length;
  const total = step===1 ? plans+3 : step===2 ? sample.questions.length : 2;
  const duration = step===1 ? total*500 : step===2 ? 2000 : 800;
  const elapsed = Math.min(duration, Math.max(0,ms));
  const done = Math.floor(total*elapsed/duration);
  const current = step===1 ? Math.max(0,done-plans+1) : Math.floor(2*elapsed/duration);
  return {
    done, total, current, elapsed:elapsedText(elapsed),
    eta:elapsed===duration ? "Dokončování…" : "≈ "+Math.ceil((duration-elapsed)/1000)+" s",
    finished:ms>=duration+275,
  };
}

// A short replay of work on the sample only. Navigation never starts a replay.
export const DemoWork = {
  components: {DemoSheet, AnalysisPanel},
  props: {step:Number, sample:Object, answers:Array},
  emits: ["done","stop"],
  data: () => ({ms:0}),
  computed: {
    progress() { return demoProgress(this.step,this.sample,this.ms); },
    current() { return this.progress.current; },
    activity() {
      if (this.step===1 && this.current===0) return "Sčítáme plochy v "+(this.progress.done+1)+". NP…";
      return this.tasks[this.current]?.[2] || "Hotovo";
    },
    title() { return ["", "Rozbor dokumentace", "Příprava vstupů do výpočtu", "Výpočet PENB"][this.step]; },
    tasks() {
      const d = this.sample;
      if (this.step===1) return [
        ["plan", "Půdorysy", "Sčítáme plochy místností…", d.floors.length+" podlaží · "+fmt(d.net)+" m²"],
        ["layers", "Řez budovou", "Zjišťujeme světlou výšku…", "Světlá výška "+fmt(d.height)+" m"],
        ["grid", "Výkaz fasád", "Sčítáme plochy oken…", "Okna celkem "+fmt(d.facades.reduce((sum,f)=>sum+f.window,0))+" m²"],
        ["note", "Vstupní dotazník", "Hledáme chybějící údaje…", "Otázky jsou připravené"],
      ];
      if (this.step===2) return [
        ["plan", "Geometrie domu", "Kontrolujeme výměry…", "Energeticky vztažná plocha "+fmt(d.area)+" m²"],
        ["note", "Technické systémy", "Doplňujeme údaje z odpovědí…", "Vytápění, větrání a ohřev vody"],
      ];
      return [
        ["grid", "Roční spotřeba energie", "Vyhodnocujeme provoz domu…", fmt(d.hours)+" hodin provozu"],
        ["note", "Průkaz budovy", "Sestavujeme grafický list a protokol…", "Energetická třída "+d.grade],
      ];
    },
  },
  mounted() {
    this.$refs.heading.focus({preventScroll:true});
    this.started = performance.now();
    this.tick();
  },
  beforeUnmount() { clearTimeout(this.timer); },
  methods: {
    tick() {
      this.ms = performance.now()-this.started;
      if (this.progress.finished) this.$emit("done");
      else this.timer = setTimeout(this.tick,100);
    },
    stop() {
      clearTimeout(this.timer);
      this.$emit("stop");
    },
  },
  template: `<div class="demo-work">
    <div class="work-summary">
      <h2 tabindex="-1" ref="heading">{{title}}</h2>
      <small v-if="step===3">Hotovo {{current}} / {{tasks.length}}</small>
      <small v-else>Zrychlená ukázka</small>
    </div>
    <analysis-panel v-if="step<3" running :elapsed="progress.elapsed" :eta="progress.eta" :analysis="progress"
      :unit="step===1?'Zpracované strany':'Zpracované odpovědi'" :stop-label="step===1?'Zastavit rozbor':'Zastavit přípravu'"
      @stop="stop"></analysis-panel>
    <div :class="{'demo-sheets':step===1}">
      <ol class="work-tasks" aria-label="Průběh zpracování">
        <li v-for="([icon,label,action,result],i) in tasks" :key="label"
          :class="{completed:i<current}" :aria-current="i===current?'step':null">
          <ui-icon :name="i<current?'check':icon"></ui-icon>
          <div><strong>{{label}}</strong><small v-if="i<=current">{{i===current?activity:result}}</small></div>
        </li>
      </ol>
      <demo-sheet v-if="step===1 && current<3" :key="progress.done" :sample="sample" :sheet="current"
        scanning class="scanning"></demo-sheet>
      <div v-else-if="step===1" class="demo-paper" :class="{scanning:current===3}">
        <div class="demo-paper-head"><strong>Vstupní dotazník</strong><span>Odpovědi</span></div>
        <dl class="demo-data">
          <div v-for="[key,value] in answers" :key="key"><dt>{{key}}</dt><dd>{{value}}</dd></div>
        </dl>
      </div>
    </div>
    <span class="sr" role="status" aria-atomic="true">{{activity}}</span>
  </div>`,
};

// Keep a private copy of the same model the specialist edits. The sample
// questions may supply new values, but must not overwrite a manual correction.
const copy = data => JSON.parse(JSON.stringify(data));
export function practiceEditor(sample, draft, step) {
  const source = sample.practice.manual;
  const model = draft.summary ||= {
    ...source, imported:true, from_extraction:true, initial:copy(source.initial), draft:copy(source.initial),
  };
  const complete = step===3;
  const answers = {
    "heating.equipment": draft.answer?.trim(),
    "cooling_mode": {Ano:"yes",Ne:"no"}[draft.cooling],
    "profiles.operation": {Ano:"Celoroční provoz",Ne:"Sezónní provoz"}[draft.yearRound],
  };
  for (const [key,answer] of Object.entries(answers)) {
    const value = answer || (complete ? source.initial.values[key] : "");
    if (model.draft.values[key]===model.initial.values[key]) model.draft.values[key]=value;
    model.initial.values[key]=value;
  }
  return model;
}

export const DemoProject = {
  inject: ["portalApi","openCatalogue"],
  // A sample must neither expose nor update saved catalogue entries.
  provide() {
    return {openCatalogue: spec=>this.openCatalogue({...spec, accept:null, current:null,
      hint:spec.hint || "Vyberte položku. Hodnoty můžete v ukázce dál upravit."})};
  },
  components: { ProjectModeSwitch, DemoWork, DemoSheet, ResultFeedback, ResultOverview, PracticeUpload, IntakeForm, VoiceInput, Pick },
  props: {hosted:Boolean, sample:Object, steps:Array, start:Number, guided:Boolean, lesson:String, practiceDraft:Object},
  emits: ["submitted", "home", "step", "processing", "stopped", "sample-ready", "systems", "review", "downloaded", "mode-change"],
  data() {
    return {step:this.start, loadingDetail:false, detailError:"", working:false, dictating:false, localDraft:newPractice(), survey:"", sheet:0, section:this.start===3 && this.lesson==="action" ? 2 : 0, query:"", kind:"all", sheets, kinds, directions,
      sections:["Budova", "Konstrukce", "Technické systémy", "Předpoklady"]};
  },
  watch: {
    lesson(value) {
      this.working = false;
      if (this.step===3 && value==="systems") this.section = 0;
    },
  },
  computed: {
    stage() { return stages[this.step-1]; },
    draft() { return this.practiceDraft || this.localDraft; },
    reviewing() { return (this.step===2 || this.step===3) && !!this.draft.manualMode; },
    editor() { return this.draft.detailed ? this.draft.detail : this.draft.summary; },
    question() { return this.sample.practice.question; },
    customerView() { return customerForm(this.sample, this.draft); },
    customerAnswers() {
      const submitted = this.draft.received && this.draft.customer;
      if (!submitted) return [
        ["Posuzovaná budova","Bytový dům A · celý dům"],
        ["Využití", this.sample.flats+" bytů, celoroční bydlení"],
        ["Vytápění a teplá voda","Dálkové vytápění, centrální ohřev vody"],
        ["Větrání a chlazení","Otevíráním oken, bez klimatizace"],
        ["Přílohy","Půdorysy a výkaz fasád"],
      ];
      return Object.entries(this.customerView.fields).map(([key,title]) => {
        const a = submitted.answers[key];
        const text = a && !a.unknown ? [...Object.values(a.picks),a.text].filter(Boolean).join(" · ") : "";
        return [title,text || "Neuvedeno"];
      });
    },
    answerChoices() {
      const spec = answerSpec(this.question, {"heating.kind":"district"}, this.draft.answer,
        value => { this.draft.answer = value.slice(0,12000); });
      if (!spec) return null;
      // Only offer the same short equipment descriptions to guests and signed-in specialists.
      return {...spec, entries:spec.entries.filter(row => row.source==="description"),
        hint:"Vyberte zařízení. Do odpovědi pak dopište, kde se používá."};
    },
    actionLabel() {
      return this.guided && this.step===3 ? "Vypracovat PENB" : this.stage[2];
    },
    output() { return {energy_class:this.sample.grade, rows:this.sample.rows}; },
    groups() {
      const match = normalize(this.query.trim());
      const map = new Map();
      for (const q of this.sample.questions) {
        if (match && !normalize([q.group,q.label,fmt(q.value),q.unit].join(" ")).includes(match)) continue;
        if (!map.has(q.group)) map.set(q.group, []);
        map.get(q.group).push(q);
      }
      return Array.from(map);
    },
    surfaces() {
      return this.sample.schedule.elements.filter(e => this.kind==="all" || this.kind===e.kind);
    },
    properties() {
      const d = this.sample, s = d.schedule, a = d.assumptions;
      const quantity = (n,unit) => fmt(n)+" "+unit;
      const pct = n => quantity(n,"%");
      if (this.section===0) return [
        ["Využití", "Bytový dům · jedna vytápěná zóna", "Podle typu budovy se volí běžný režim provozu. Byty zde sdílejí jeden teplotní režim."], ["Počet bytů", d.flats, "Počet domácností pomáhá určit, kolik lidí dům obvykle využívá."],
        ["Energeticky vztažná plocha", quantity(d.area,"m²"), "Součet ploch podlaží hodnocené části domu podle vnějších rozměrů. Na tuto plochu se přepočítá roční spotřeba na m²."],
        ["Čistá podlahová plocha", quantity(d.net,"m²"), "Součet ploch místností uvnitř domu bez stěn. V ukázce je také odečtena výtahová šachta."],
        ["Vnější objem budovy", quantity(d.volume,"m³"), "Prostor uvnitř vnějších hranic vytápěné části budovy, včetně konstrukcí."],
        ["Plocha obálky", quantity(s.envelope_area,"m²"), "Součet stěn, oken, dveří, střechy a podlah oddělujících hodnocený prostor od okolí."],
        ["Světlá výška", quantity(d.height,"m"), "Vzdálenost od hotové podlahy ke stropu. Pomáhá určit objem vzduchu v místnostech."],
        ["Doba hodnocení", quantity(d.hours,"hodin"), "Počet hodin, za které výpočet sčítá potřebu energie v roce."],
      ];
      if (this.section===2) return [
        ["Vytápění", "Dálkové teplo", "Odkud dům získává teplo. Tady ho přivádí soustava dálkového vytápění."], ["Účinnost výroby tepla", pct(s.heating_generation_pct), "Kolik procent vstupní energie zdroj promění v užitečné teplo pro vytápění."],
        ["Účinnost rozvodu", pct(s.heating_distribution_pct), "Jaká část tepla dorazí potrubím od zdroje k topným tělesům."], ["Účinnost sdílení", pct(s.heating_emission_pct), "Jak dobře otopná tělesa a regulace využijí teplo k udržení požadované teploty v místnostech."],
        ["Větrání", "Přirozené", "Jak se do domu dostává čerstvý vzduch. Zde se větrá okny bez ventilátorů."], ["Chlazení", "Bez chlazení", "Zda se v létě používá klimatizace nebo jiné aktivní chlazení."], ["Teplá voda", "Centrální ohřev", "Kde se voda ohřívá. Centrální ohřev je společný pro celý dům."],
        ["Roční potřeba teplé vody", quantity(s.water_m3_year,"m³"), "Odhad množství teplé vody pro všechny obyvatele za rok."],
        ["Účinnost výroby teplé vody", pct(s.dhw_generation_pct), "Jaká část dodané energie se využije k ohřátí vody."], ["Účinnost rozvodu teplé vody", pct(s.dhw_distribution_pct), "Kolik tepla zůstane ve vodě po cestě z ohřívače ke kohoutkům."],
        ["Osvětlená plocha", quantity(s.lit_area,"m²"), "Plocha, pro kterou se počítá spotřeba elektřiny na svícení."], ["Průměrná osvětlenost", quantity(s.illuminance_lx,"lx"), "Kolik světla má dopadat na osvětlené plochy. Vyšší hodnota obvykle vyžaduje více světla."],
        ["Fotovoltaika", "Bez instalace ve stávajícím stavu", "Zda lze část spotřeby elektřiny pokrýt výrobou ze solárních panelů."],
      ];
      return [
        ["Venkovní návrhová teplota", quantity(d.climate,"°C"), "Zimní teplota pro posouzení tepelných ztrát při mrazu v dané lokalitě."], ["Přirážka na tepelné vazby", quantity(s.bridge_delta_u, "W/(m²·K)"), "Dodatečný únik tepla v místech spojů, například u balkonů a rohů."],
        ["Podíl skla v otvoru", pct(a.glazed_fraction*100), "Kolik z celého okna tvoří sklo po odečtení rámu."], ["Solární faktor skla", fmt(a.glazing_g), "Jaká část sluneční energie se přes sklo dostane dovnitř. Hodnota 0,5 znamená polovinu."],
        ["Korekce úhlu dopadu", fmt(a.incidence_factor), "Zohledňuje, že při šikmém dopadu propustí sklo méně sluneční energie."], ["Faktor pevného stínění", fmt(a.fixed_shading), "Jaká část slunečního záření zbude po zastínění okolními domy nebo přesahy. Hodnota 1 znamená bez zastínění."],
        ["Infiltrace", quantity(a.infiltration_ach,"h⁻¹"), "Kolikrát za hodinu se vzduch vymění netěsnostmi oken, dveří a dalších konstrukcí."], ["Teplota teplé vody", quantity(a.hot_water_c,"°C"), "Na kolik stupňů je potřeba vodu ohřát."],
        ["Teplota studené vody", quantity(a.cold_water_c,"°C"), "S jakou teplotou voda vstupuje do ohřívače. Větší rozdíl teplot znamená více energie na ohřev."],
      ];
    },
  },
  methods: {
    fmt, windowLink,
    switchMode(manual) {
      if (this.working || this.dictating || this.reviewing===manual) return;
      if (manual) practiceEditor(this.sample, this.draft, this.step);
      this.draft.manualMode=manual;
      if (this.guided) this.$emit("mode-change",manual);
    },
    async changeDepth(detailed) {
      if (this.loadingDetail) return;
      this.detailError="";
      const draft=this.draft;
      if (detailed && !draft.detail) {
        this.loadingDetail=true;
        try {
          const data=await this.portalApi("/studio/demo/practice.json?detailed=true");
          draft.detail={...data, detailed:true, native:true, imported:true, groups:[], descriptions:{},
            draft:copy(data.initial)};
        } catch {
          this.detailError="Podrobné zadání se nepodařilo načíst. Zkuste ho otevřít znovu.";
          return;
        } finally { this.loadingDetail=false; }
      }
      draft.detailed=detailed;
    },
    addSample(add) {
      this.draft.extra = add;
      this.$emit("sample-ready");
    },
    restart() {
      this.localDraft = newPractice();
      this.survey = "";
      this.sheet=0;
      this.query="";
      this.section=0;
      this.kind="all";
      this.go(1);
    },
    process() {
      if (this.working || this.dictating) return;
      this.working = true;
      if (this.guided) this.$emit("processing");
      else window.scrollTo(0,0);
    },
    stop() {
      this.working=false;
      if (this.guided) this.$emit("stopped");
      else this.$nextTick(() => this.$refs.title?.focus({preventScroll:true}));
    },
    go(step) {
      this.working=false;
      if (step === this.step) return;
      this.$emit("step", step);
      if (this.guided) return;
      this.step=step;
      history.replaceState(null,"","?ukazka="+step);
      this.$nextTick(() => {
        this.$refs.title?.focus({preventScroll:true});
        window.scrollTo(0,0);
      });
    },
  },
  template: `
    <div class="demo" @dragover="guided && $event.preventDefault()" @drop="guided && $event.preventDefault()">
      <section v-if="lesson!=='feedback'" class="project-panel panel" :aria-labelledby="guided?'guided-project':'project-title'">
        <div class="project-banner">
          <div class="project-identity">
            <h1 :id="guided?'guided-project':'project-title'">Bytový dům A</h1>
            <span class="project-status">Ukázkový projekt · vzorová data</span>
          </div>
          <button v-if="!guided" type="button" class="link demo-exit" @click="$emit('home')"><ui-icon name="close"></ui-icon>Zavřít ukázku</button>
          <project-mode-switch v-if="step===2||step===3" :manual="reviewing" :lock-ai="working||loadingDetail" :lock-manual="working||dictating"
            :teaching="lesson==='toggle'||(guided&&reviewing)" @change="switchMode"></project-mode-switch>
        </div>
        <slot v-if="lesson==='toggle'||reviewing"></slot>
        <ol v-if="!reviewing" class="step-list" aria-label="Kroky ukázky">
          <li v-for="(label,i) in steps" :key="label" :class="{done:i+1<step,current:i+1===step}">
            <button type="button" :disabled="guided" :aria-current="i+1===step?'step':null" @click="go(i+1)">
              <span class="step-marker" aria-hidden="true"><ui-icon v-if="i+1<step" name="check"></ui-icon><template v-else>{{i+1}}</template></span>
              <span class="step-label">{{label}}</span>
            </button>
          </li>
        </ol>
      </section>
      <section v-if="working" class="workspace work-card panel" aria-label="Zpracování ukázkového projektu">
        <demo-work :sample="sample" :step="step" :answers="customerAnswers" @stop="stop" @done="go(step+1)"></demo-work>
      </section>
      <div v-else-if="reviewing" class="workspace">
        <specialist :key="!!editor.detailed" :model="editor" :busy="loadingDetail" :error="detailError"
          :practice="guided?'tour':'sample'" @detail="changeDepth" @clear-error="detailError=''">
          <template #practice-tools>
            <small role="status">{{loadingDetail?'Načítám podrobné zadání…':'Změny v ukázce neovlivní vzorové PDF.'}}</small>
          </template>
        </specialist>
      </div>
      <section v-else class="workspace work-card panel" :inert="lesson==='toggle'"
        :aria-labelledby="lesson==='feedback'?'guide-tip':guided?'guided-stage':'demo-heading'">
        <slot v-if="guided && step!==2 && lesson!=='feedback'"></slot>
        <div class="stage-bar" v-if="lesson!=='feedback'">
          <div class="work-head" aria-live="polite">
            <h2 tabindex="-1" ref="title" :id="guided?'guided-stage':'demo-heading'">{{stage[0]}}</h2>
            <p v-if="lesson!=='upload'">{{stage[1]}}</p>
          </div>
          <button v-if="step===3 && lesson!=='systems'" class="primary" data-guide="action" @click="process">{{actionLabel}}<ui-icon name="arrow"></ui-icon></button>
          <div class="sample-download" v-else-if="step===4">
            <a :class="guided && draft.downloaded?'secondary':'primary'" :data-guide="draft.downloaded?null:'pdf'" :href="windowLink('/studio/demo/penb.pdf')" download="ukazka-penb.pdf"
              @click="draft.downloaded=true; $emit('downloaded')"><ui-icon name="download"></ui-icon>Stáhnout PENB (PDF)</a>
            <button type="button" v-if="guided && draft.downloaded" data-guide="pdf" class="primary" @click="$emit('review')">Další krok · Hodnocení<ui-icon name="arrow"></ui-icon></button>
          </div>
        </div>
        <template v-if="step===1">
          <details class="received-summary">
            <summary>
              <ui-icon name="check"></ui-icon>
              <span>Vstupní dotazník odevzdán<small>{{draft.received?'Odpovědi z vašeho cvičného dotazníku':'Vzorové odpovědi zákazníka a přílohy'}}</small></span>
              <span>Odpovědi</span><ui-icon name="chevron" class="expand-icon"></ui-icon>
            </summary>
            <dl class="demo-data"><div v-for="[label,text] in customerAnswers" :key="label"><dt>{{label}}</dt><dd>{{text}}</dd></div></dl>
            <ul class="practice-files" v-if="guided && draft.received && draft.customer?.files.length">
              <li v-for="f in draft.customer.files" :key="f.key"><span>{{f.name}}</span><small>Z dotazníku</small></li>
            </ul>
            <div class="survey-panel" v-if="!guided">
              <p>Vyzkoušejte si také vyplnění dotazníku nebo přípravu odkazu pro zákazníka.</p>
              <div class="survey-options" v-if="!survey">
                <button class="secondary" @click="survey='form'">{{draft.customer?'Pokračovat ve vyplňování':'Vyplnit zde'}}</button>
                <button class="link" @click="survey='link'">Připravit odkaz pro zákazníka</button>
              </div>
              <div v-else-if="survey==='link'" class="survey-share">
                <label>Odkaz ke společnému vyplnění<input readonly value="Ukázkový odkaz · bez odeslání zákazníkovi"></label>
                <button class="secondary" @click="survey='form'">Ukázat pohled zákazníka</button>
              </div>
              <template v-else>
                <p class="practice-meta">Ukázka · Odpovědi ani soubory se neodesílají.</p>
                <intake-form prefix="demo-" :preview="customerView" @saved="draft.customer=$event" @done="draft.received=true;survey=''"></intake-form>
              </template>
              <button v-if="survey" type="button" class="link" @click="survey=''">Zavřít ukázku dotazníku</button>
            </div>
          </details>
          <div v-if="lesson==='upload'" class="sample-add">
            <button class="picker" type="button" aria-label="Nahrát soubory" data-guide="upload" @click="addSample(true)">
              <span class="upload-copy">
                <strong>Přidat další podklady</strong>
                <small>V ukázce přiložíme vzorový řez budovou.</small>
                <span class="primary upload-action"><ui-icon name="upload"></ui-icon>Nahrát soubory</span>
              </span>
            </button>
            <button type="button" class="link" @click="addSample(false)">Pokračovat bez dalších souborů →</button>
          </div>
          <practice-upload v-else-if="!guided" :draft="draft" note-id="demo-note"></practice-upload>
          <div v-if="lesson!=='upload'" class="process-sample">
            <p v-if="guided && draft.extra" role="status"><ui-icon name="check"></ui-icon>Řez budovou.pdf · přidáno k podkladům</p>
            <p v-else class="practice-meta">Ukázka pracuje s připravenými údaji o domě.</p>
            <button type="button" class="primary" data-guide="action" @click="process">{{actionLabel}}<ui-icon name="arrow"></ui-icon></button>
          </div>
          <details v-if="lesson!=='upload'" class="practice-sheets" open>
            <summary>Vzorové podklady · půdorysy, řez a fasády</summary>
            <div class="demo-sheets">
          <div class="demo-menu" role="group" aria-label="Podklady">
            <button v-for="([icon,title,hint],i) in sheets" :key="title" :aria-pressed="sheet===i" @click="sheet=i">
              <ui-icon :name="icon"></ui-icon><span>{{title}}<small>{{hint}}</small></span>
            </button>
          </div>
          <demo-sheet :sample="sample" :sheet="sheet"></demo-sheet>
        </div>
          </details>
        </template>
        <template v-else-if="step===2">
          <slot v-if="lesson!=='toggle'"></slot>
          <div class="questionnaire practice-question">
            <details open class="qgroup">
              <summary><span>Provoz domu</span><small>3 otázky</small><ui-icon name="chevron" class="expand-icon"></ui-icon></summary>
              <form class="qrow" data-guide="answer" tabindex="-1" @submit.prevent="draft.saved=draft.answer">
                <label :for="guided?'tour-heat':'demo-heat'">1. Máte doma radiátory, nebo podlahové topení?</label>
                <div class="qinput">
                  <textarea rows="2" maxlength="12000" :id="guided?'tour-heat':'demo-heat'" v-model="draft.answer" required
                    placeholder="Např. Ve všech bytech jsou radiátory."></textarea>
                  <voice-input :text="draft.answer" :limit="12000" @words="draft.answer=$event" @busy="dictating=$event"></voice-input>
                  <pick :spec="answerChoices" label="Katalog"></pick>
                  <button class="secondary" :disabled="dictating || !draft.answer.trim() || draft.answer===draft.saved">Uložit</button>
                </div>
                <p class="practice-meta" role="status" v-if="draft.saved && draft.answer===draft.saved">Uloženo v ukázce. Odpověď můžete znovu upravit.</p>
              </form>
              <div class="qrow quick-question" v-for="([field,title]) in [['cooling','2. Máte v domě klimatizaci?'],['yearRound','3. Bydlíte v domě celý rok?']]" :key="field">
                <label :for="(guided?'tour-':'demo-')+field">{{title}}</label>
                <select :id="(guided?'tour-':'demo-')+field" v-model="draft[field]">
                  <option value="">Vyberte odpověď</option><option>Ano</option><option>Ne</option><option>Nevím</option>
                </select>
              </div>
            </details>
          </div>
          <div class="practice-next">
            <button type="button" class="primary" :disabled="dictating" @click="process">{{actionLabel}}<ui-icon name="arrow"></ui-icon></button>
          </div>
          <details class="practice-sheets" :open="!guided">
            <summary>Vzorové odpovědi k bytovému domu</summary>
            <div class="demo-answers">
              <div class="demo-filter"><strong>{{sample.questions.length}} vyplněných odpovědí</strong>
                <label class="file-search"><ui-icon name="search"></ui-icon><input v-model="query" type="search" aria-label="Hledat v dotazníku" placeholder="Hledat v dotazníku" /></label>
              </div>
              <div class="questionnaire" :key="query">
                <details class="qgroup" v-for="([group,rows],i) in groups" :key="group" :open="i===0||!!query.trim()">
                  <summary><span>{{group}}</span><small class="answered">{{rows.length}} / {{rows.length}}</small><ui-icon name="chevron" class="expand-icon"></ui-icon></summary>
                  <div class="qrow" v-for="q in rows" :key="q.label"><strong>{{q.label}}</strong><p>{{fmt(q.value)}} {{q.unit||''}}</p></div>
                </details>
                <p v-if="!groups.length" class="empty-search">Žádná odpověď neodpovídá hledání. <button class="link" @click="query=''">Vymazat hledání</button></p>
              </div>
            </div>
          </details>
        </template>
        <div v-else-if="step===3" class="demo-inputs">
          <div class="demo-tabs" role="group" aria-label="Část výpočtu">
            <button type="button" v-for="(label,i) in sections" :key="i" :aria-pressed="i===section" :data-guide="i===2?'systems':null" @click="section=i; if(i===2) $emit('systems')">{{label}}</button>
          </div>
          <template v-if="section===1">
            <dl class="input-legend">
              <div><dt>Konstrukce</dt><dd>Část domu, kterou může unikat teplo, například stěna nebo okno.</dd></div>
              <div><dt>Orientace</dt><dd>Na kterou světovou stranu plocha míří. U oken ovlivňuje, kolik slunce projde dovnitř.</dd></div>
              <div><dt>Plocha</dt><dd>Výměra v m². U stěn už jsou odečtená okna a dveře, která mají vlastní řádky.</dd></div>
              <div><dt>Prostup tepla U</dt><dd>Kolik tepla projde jedním m² při rozdílu teplot 1 °C. Nižší hodnota znamená lepší izolaci.</dd></div>
            </dl>
            <div class="demo-filter">
              <strong>Počet konstrukcí · {{surfaces.length}}</strong>
              <select aria-label="Druh konstrukce" v-model="kind"><option value="all">Všechny konstrukce</option><option v-for="(label,id) in kinds" :value="id">{{label}}</option></select>
            </div>
            <div class="table-wrap">
              <table><thead><tr><th>Konstrukce</th><th>Orientace</th><th>Plocha (m²)</th><th>U (W/m²·K)</th></tr></thead>
                <tbody><tr v-for="(e,i) in surfaces" :key="i"><th>{{kinds[e.kind]}}</th>
                  <td data-title="Orientace">{{directions[e.orientation]}}</td><td data-title="Plocha (m²)">{{fmt(e.area)}}</td><td data-title="U (W/m²·K)">{{fmt(e.u)}}</td>
                </tr></tbody>
              </table>
            </div>
          </template>
          <dl v-else class="demo-data explained"><div v-for="[key,value,meaning] in properties" :key="key">
            <dt>{{key}}</dt><dd>{{value}}</dd><dd class="input-meaning">{{meaning}}</dd>
          </div></dl>
          <a :href="windowLink('/studio/demo/vstupy.json')" class="demo-file" download><ui-icon name="download"></ui-icon>Stáhnout vstupy (JSON)</a>
        </div>
        <div v-else-if="lesson==='feedback'">
          <slot></slot>
          <result-feedback preview guided @submitted="$emit('submitted')"></result-feedback>
          <slot name="after-review"></slot>
        </div>
        <div v-else>
          <result-overview :output="output"></result-overview>
          <result-feedback v-if="!guided && hosted" preview @submitted="$emit('submitted')"></result-feedback>
          <a :href="windowLink('/studio/demo/vypocet.json')" class="demo-file" download><ui-icon name="download"></ui-icon>Stáhnout výpočet (JSON)</a>
        </div>
        <div v-if="!guided" class="demo-controls">
          <button class="link" @click="step===1?$emit('home'):go(step-1)"><ui-icon name="back"></ui-icon>{{step===1?'Moje projekty':steps[step-2]}}</button>
          <button v-if="step>2" class="link" @click="step===4?restart():process()">{{stage[2]}}<ui-icon :name="step===4?'repeat':'arrow'"></ui-icon></button>
        </div>
      </section>
    </div>
  `,
};
