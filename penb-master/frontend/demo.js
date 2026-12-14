import { ResultOverview } from "./results.js?v=1";

const numbers = new Intl.NumberFormat("cs-CZ", {maximumFractionDigits: 3});
const directions = {N:"S", NE:"SV", E:"V", SE:"JV", S:"J", SW:"JZ", W:"Z", NW:"SZ", horizontal:"Vodorovně"};
const kinds = {wall:"Stěna", window:"Okno", door:"Dveře", roof:"Střecha", ground:"Podlaha na zemině"};
const stages = [
  ["Dokumentace budovy", "Z původních 21 podkladů tu najdete tři anonymizované přehledy. Vyberte si, co chcete prohlédnout.", "Otevřít dotazník"],
  ["Vyplněný dotazník", "Zpracovatel zkontroloval údaje z podkladů a doplnil chybějící informace. Rozbalením oddílu zobrazíte odpovědi.", "Zobrazit vstupy"],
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

// A replay has no project id, editor, save operation or connection to a worker.
// All navigation after the initial GET is local, including questionnaire search.
export const DemoProject = {
  components: { ResultOverview },
  props: {sample:Object, steps:Array, start:Number, guided:Boolean},
  emits: ["home", "step", "section", "systems"],
  data() {
    return {step:this.start, sheet:0, section:0, query:"", kind:"all", sheets, kinds, directions,
      sections:["Budova", "Konstrukce", "Technické systémy", "Předpoklady"]};
  },
  computed: {
    stage() { return stages[this.step-1]; },
    actionLabel() {
      if (!this.guided) return this.stage[2];
      return ["Zpracovat podklady", "Pokračovat ve zpracování", "Vypracovat PENB", "Projít znovu"][this.step-1];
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
        ["Využití", "Bytový dům · jedna vytápěná zóna"], ["Počet bytů", d.flats],
        ["Energeticky vztažná plocha", quantity(d.area,"m²")],
        ["Čistá podlahová plocha", quantity(d.net,"m²")],
        ["Vnější objem budovy", quantity(d.volume,"m³")],
        ["Plocha obálky", quantity(s.envelope_area,"m²")],
        ["Světlá výška", quantity(d.height,"m")],
        ["Doba hodnocení", quantity(d.hours,"hodin")],
      ];
      if (this.section===2) return [
        ["Vytápění", "Dálkové teplo"], ["Účinnost výroby tepla", pct(s.heating_generation_pct)],
        ["Účinnost rozvodu", pct(s.heating_distribution_pct)], ["Účinnost sdílení", pct(s.heating_emission_pct)],
        ["Větrání", "Přirozené"], ["Chlazení", "Bez chlazení"], ["Teplá voda", "Centrální ohřev"],
        ["Roční potřeba teplé vody", quantity(s.water_m3_year,"m³")],
        ["Účinnost výroby teplé vody", pct(s.dhw_generation_pct)], ["Účinnost rozvodu teplé vody", pct(s.dhw_distribution_pct)],
        ["Osvětlená plocha", quantity(s.lit_area,"m²")], ["Průměrná osvětlenost", quantity(s.illuminance_lx,"lx")],
        ["Fotovoltaika", "Bez instalace ve stávajícím stavu"],
      ];
      return [
        ["Venkovní návrhová teplota", quantity(d.climate,"°C")], ["Přirážka na tepelné vazby", quantity(s.bridge_delta_u, "W/(m²·K)")],
        ["Podíl skla v otvoru", pct(a.glazed_fraction*100)], ["Solární faktor skla",fmt(a.glazing_g)],
        ["Korekce úhlu dopadu",fmt(a.incidence_factor)], ["Faktor pevného stínění", fmt(a.fixed_shading)],
        ["Infiltrace", quantity(a.infiltration_ach,"h⁻¹")], ["Teplota teplé vody",quantity(a.hot_water_c,"°C")],
        ["Teplota studené vody",quantity(a.cold_water_c,"°C")],
      ];
    },
  },
  methods: {
    fmt,
    restart() {
      this.sheet=0;
      this.query="";
      this.section=0;
      this.kind="all";
      this.go(1);
    },
    go(step) {
      this.$emit("step", step);
      if (this.guided) return;
      this.step=step;
      history.replaceState(null,"","?ukazka="+step);
      this.$nextTick(() => {
        this.$refs.title.focus({preventScroll:true});
        window.scrollTo(0,0);
      });
    },
  },
  template: `
    <div class="demo">
      <section class="project-panel panel" :aria-labelledby="guided?'guided-project':'project-title'">
        <div class="project-banner">
          <div class="project-identity">
            <h1 :id="guided?'guided-project':'project-title'">Bytový dům A</h1>
            <span class="project-status">Ukázkový projekt · pouze ke čtení</span>
          </div>
          <button type="button" class="link demo-exit" @click="$emit('home')"><ui-icon name="close"></ui-icon>Zavřít ukázku</button>
        </div>
        <ol class="step-list" aria-label="Kroky ukázky">
          <li v-for="(label,i) in steps" :key="label" :class="{done:i+1<step,current:i+1===step}">
            <button type="button" :aria-current="i+1===step?'step':null" @click="go(i+1)">
              <span class="step-marker" aria-hidden="true"><ui-icon v-if="i+1<step" name="check"></ui-icon><template v-else>{{i+1}}</template></span>
              <span class="step-label">{{label}}</span>
            </button>
          </li>
        </ol>
      </section>
      <section class="workspace work-card panel" :aria-labelledby="guided?'guided-stage':'demo-heading'">
        <div class="stage-bar">
          <div class="work-head" aria-live="polite">
            <h2 tabindex="-1" ref="title" :id="guided?'guided-stage':'demo-heading'">{{stage[0]}}</h2>
            <p>{{stage[1]}}</p>
          </div>
          <button v-if="step<4" class="primary" data-guide="action" @click="go(step+1)">{{actionLabel}}<ui-icon name="arrow"></ui-icon></button>
          <a v-else class="primary" data-guide="pdf" href="/studio/demo/penb.pdf" download><ui-icon name="download"></ui-icon>Stáhnout ukázku PENB</a>
        </div>
        <div v-if="step===1" class="demo-sheets">
          <div class="demo-menu" role="group" aria-label="Podklady">
            <button v-for="([icon,title,hint],i) in sheets" :key="title" :aria-pressed="sheet===i" :data-guide="i===1?'section':null" @click="sheet=i; if(i===1) $emit('section')">
              <ui-icon :name="icon"></ui-icon><span>{{title}}<small>{{hint}}</small></span>
            </button>
          </div>
          <div class="demo-paper" aria-live="polite">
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
          </div>
        </div>
        <div v-else-if="step===2" class="demo-answers">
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
        <div v-else-if="step===3" class="demo-inputs">
          <div class="demo-tabs" role="group" aria-label="Část výpočtu">
            <button type="button" v-for="(label,i) in sections" :key="i" :aria-pressed="i===section" :data-guide="i===2?'systems':null" @click="section=i; if(i===2) $emit('systems')">{{label}}</button>
          </div>
          <template v-if="section===1">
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
          <dl v-else class="demo-data"><div v-for="[key,value] in properties" :key="key"><dt>{{key}}</dt><dd>{{value}}</dd></div></dl>
          <a href="/studio/demo/vstupy.json" class="demo-file" download><ui-icon name="download"></ui-icon>Stáhnout vstupy (JSON)</a>
        </div>
        <div v-else>
          <result-overview :output="output"></result-overview>
          <a href="/studio/demo/vypocet.json" class="demo-file" download><ui-icon name="download"></ui-icon>Stáhnout výpočet (JSON)</a>
        </div>
        <div v-if="!guided" class="demo-controls">
          <button class="link" @click="step===1?$emit('home'):go(step-1)"><ui-icon name="back"></ui-icon>{{step===1?'Moje projekty':steps[step-2]}}</button>
          <button class="link" @click="step===4?restart():go(step+1)">{{stage[2]}}<ui-icon :name="step===4?'repeat':'arrow'"></ui-icon></button>
        </div>
      </section>
    </div>
  `,
};
