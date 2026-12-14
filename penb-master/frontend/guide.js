import { DemoProject } from "./demo.js?v=3";

const lessons = [
  ["create", "Ahoj, jsem PENBáček!", "Klikněte na Založit projekt. Ukážu vám celý postup na Bytovém domě A. Vlastní projekty ani měsíční limit tím neovlivníte."],
  ["invite", "Získejte podklady před prohlídkou", "Klikněte na Připravit odkaz pro zákazníka. Majitel může z domova dodat výkresy, fotky a údaje o vytápění. Na místě pak ověříte hlavně to, co chybí."],
  ["preview", "Pošlete odkaz majiteli", "Ve vlastním projektu zvolíte Kopírovat odkaz a pošlete ho majiteli e-mailem. Přihlášení nepotřebuje. Tady se po kliknutí jen otevře ukázka jeho formuláře."],
  ["handoff", "Teď jste v roli zákazníka", "Zákazník může nahrát dokumenty i štítky zařízení, zvolit Nevím a vrátit se k rozpracovanému formuláři. Klikněte na Odevzdat dotazník. Odpovědi a přílohy se přidají k projektu."],
  ["mode", "Podklady jsou u specialisty", "Zvolte Zpracovat s AI. Otevře se dokumentace, kterou můžete doplnit. Pokud chcete zadat hodnoty sami, zvolte Zadat ručně."],
  ["section", "Prohlédněte si dokumentaci", "Vyberte Řez budovou. Uvidíte výšku a vytápěný objem. Ve vlastním projektu sem můžete doplnit další výkresy nebo fotografie.", 1],
  ["action", "Spusťte rozbor", "Klikněte na Zpracovat podklady. AI vyhledá údaje ve výkresech a odpovědích. Připraví otázky pro specialistu k údajům, které chybí. V ukázce už je rozbor hotový.", 1],
  ["action", "Zkontrolujte odpovědi", "Tady doplníte, co se nepodařilo zjistit. Odpovědi můžete i diktovat. Klikněte na Pokračovat ve zpracování a uvidíte konkrétní hodnoty pro výpočet.", 2],
  ["systems", "Ověřte technické systémy", "Klikněte na Technické systémy. Uvidíte zdroj tepla, účinnosti i větrání. Ve vlastním projektu můžete před výpočtem přepnout do ručního zadání a hodnoty upravit.", 3],
  ["action", "Spusťte výpočet PENB", "Zkontrolujte nastavené hodnoty a klikněte na Vypracovat PENB. Výpočtové jádro určí energetickou třídu a sestaví návrh průkazu.", 3],
  ["pdf", "Průkaz je připravený", "Tlačítkem Stáhnout ukázku PENB získáte PDF s grafickým listem a protokolem. Máte námět? Po zavření průvodce ho pošlete přes Nahlásit chybu vpravo dole.", 4],
];

export const WelcomeGuide = {
  components: { DemoProject },
  inject: ["portalApi"],
  props: { guest: Boolean, home: Boolean, steps: Array },
  emits: ["create","error"],
  data: () => ({index:0, lessons, sample:null, saving:false, error:"", active:false, history:[], manual:false}),
  computed: {
    lesson() { return this.lessons[this.index]; },
    target() { return this.lesson[0]; },
    page() { return this.lesson[3]; },
  },
  beforeUnmount() { this.observer?.disconnect(); },
  methods: {
    async show() {
      if (this.active) return;
      this.active = true;
      this.error = "";
      this.index = 0;
      this.history = [];
      this.manual = false;
      this.$refs.dialog.showModal();
      try {
        this.sample ||= await this.portalApi("/studio/demo/project.json");
        if (!this.active) return;
        this.observer = new ResizeObserver(() => this.place(false));
        this.observer.observe(this.$refs.dialog);
        await this.focusLesson();
      } catch (e) { this.error = e.message; }
    },
    go(index) {
      if (index === this.index) return;
      this.history.push(this.index);
      this.index = index;
      this.focusLesson();
    },
    previous() {
      this.index = this.history.pop();
      if (this.index <= 4) this.manual = false;
      this.focusLesson();
    },
    async focusLesson() {
      await this.$nextTick();
      const canvas = this.$refs.canvas;
      if (!canvas || !this.active) return;
      const button = canvas.querySelector('[data-guide="' + this.target + '"]');
      if (!button) return;
      canvas.querySelectorAll(".guide-target").forEach(el => {
        el.classList.remove("guide-target");
        el.removeAttribute("aria-describedby");
        this.observer.unobserve(el);
      });
      button.classList.add("guide-target");
      button.setAttribute("aria-describedby", "guide-tip");
      this.observer.observe(button);
      this.observer.observe(this.$refs.tip);
      button.focus({preventScroll:true});
      this.place(true);
    },
    place(scroll) {
      const {canvas, tip, viewport} = this.$refs;
      const button = canvas?.querySelector(".guide-target");
      if (!this.active || !button || !tip) return;
      const anchor = button.getBoundingClientRect();
      const origin = canvas.getBoundingClientRect();
      const center = anchor.left - origin.left + anchor.width / 2;
      const left = Math.max(12, Math.min(center-tip.offsetWidth/2, canvas.clientWidth-tip.offsetWidth-12));
      const above = anchor.top - origin.top > tip.offsetHeight + 40 &&
        (this.page || anchor.bottom - origin.top + tip.offsetHeight + 36 > viewport.clientHeight);
      const top = above ? anchor.top - origin.top - tip.offsetHeight - 22 : anchor.bottom - origin.top + 22;
      tip.style.left = left + "px";
      tip.style.top = top + "px";
      tip.style.setProperty("--pointer", Math.max(20,Math.min(center-left,tip.offsetWidth-20))+"px");
      tip.classList.toggle("above", above);
      const start = Math.min(top,anchor.top-origin.top);
      const end = Math.max(top+tip.offsetHeight,anchor.bottom-origin.top);
      if (scroll || end > viewport.scrollTop + viewport.clientHeight || start < viewport.scrollTop)
        viewport.scrollTop = Math.max(0, (start+end-viewport.clientHeight)/2);
    },
    async finish(create=false) {
      if (this.saving) return;
      this.saving = true;
      try {
        await this.portalApi("/auth/welcome", {});
      } catch (e) { this.$emit("error", e.message); }
      finally {
        this.observer?.disconnect();
        this.active = false;
        this.$refs.dialog?.close();
        this.saving = false;
        if (create) this.$emit("create");
      }
    },
  },
  template: `
    <dialog ref="dialog" class="guide" aria-label="Průvodce s PENBáčkem" @cancel.prevent="finish()">
      <header class="guide-top">
        <span class="brand">PENB <b>master</b></span>
        <span>Průvodce · {{index+1}} z {{lessons.length}}</span>
        <button class="link" v-if="history.length" @click="previous">Zpět</button>
        <button class="link" @click="finish()" :disabled="saving">{{target==='pdf' ? 'Zavřít' : 'Přeskočit'}}</button>
      </header>
      <p v-if="error" class="notice" role="alert">{{error}}</p>
      <div class="guide-viewport" ref="viewport">
        <div v-if="active && sample" class="guide-canvas" ref="canvas">
          <section v-if="target==='create'" class="project-home">
            <div class="home-top"><h1>Moje projekty</h1>
              <button class="primary" data-guide="create" @click="go(1)"><ui-icon name="plus"></ui-icon>Založit projekt</button>
            </div>
            <div class="demo-link panel"><span class="demo-art"></span><span class="demo-link-copy"><small>Ukázkový projekt</small><strong>Bytový dům A</strong><span>Od prvních podkladů k návrhu průkazu.</span></span></div>
          </section>
          <section v-else-if="target==='handoff'" class="survey-form tour-survey panel">
            <small>Ukázka · Pohled zákazníka</small><h1>Vstupní dotazník k budově</h1>
            <h3>Dokumentace k budově</h3>
            <p>Půdorysy, řez budovou a fotografie</p>
            <h3>Jak se topí a připravuje teplá voda?</h3>
            <div class="survey-pickers">
              <label>Vytápění<select><option>Dálkové vytápění</option><option>Nevím</option></select></label>
              <label>Ohřev vody<select><option>Centrální dodávka teplé vody</option><option>Nevím</option></select></label>
            </div>
            <p>V ukázce si odevzdání jen vyzkoušíte. Odpovědi se neukládají.</p>
            <button class="primary" data-guide="handoff" @click="go(4)">Odevzdat dotazník</button>
          </section>
          <section v-else-if="!page" class="project-home">
            <small>Ukázkový projekt</small><h1>Bytový dům A</h1>
            <section class="survey-panel"><h3>Vstupní dotazník</h3>
              <template v-if="target==='mode'"><p>Odevzdané odpovědi i dokumentaci najdete mezi podklady projektu.</p></template>
              <template v-else>
                <p>Pošlete zákazníkovi odkaz pro předání dokumentace a odpovědí před prohlídkou. Dotazník můžete vyplnit také zde.</p>
                <div v-if="target==='invite'" class="survey-options">
                  <button class="secondary" @click="go(3)">Vyplnit zde</button>
                  <button class="link" data-guide="invite" @click="go(2)">Připravit odkaz pro zákazníka</button>
                </div>
                <div v-else class="survey-share">
                  <label>Odkaz ke společnému vyplnění · platí 14 dní<input readonly value="Ukázkový odkaz · bez odeslání zákazníkovi"></label>
                  <button class="secondary" data-guide="preview" @click="go(3)">Kopírovat odkaz</button>
                </div>
              </template>
            </section>
            <p class="pick-intro">Jak chcete zadat budovu?</p>
            <div class="pick-grid">
              <button class="panel choose-mode" data-guide="mode" @click="go(5)"><ui-icon name="layers"></ui-icon><strong>Zpracovat s AI</strong><span>Z dokumentace se předvyplní zadání a připraví dotazník.</span></button>
              <button class="panel choose-mode" @click="manual=true;go(8)"><ui-icon name="plan"></ui-icon><strong>Zadat ručně</strong><span>Vyplňte konstrukce, plochy a technické systémy přímo ve formuláři.</span></button>
            </div>
          </section>
          <demo-project v-else :key="page" :sample="sample" :steps="steps" :start="page" :guided="true"
            @step="go([0,5,7,8,10][$event])" @section="go(6)" @systems="go(9)" @home="finish()"></demo-project>
          <aside class="guide-tip" ref="tip" id="guide-tip" aria-live="polite">
            <img src="/assets/penbacek.png" alt="PENBáček" width="86" height="86">
            <div><h2>{{lesson[1]}}</h2>
              <p v-if="manual && target==='systems'">V ručním režimu zadáváte hodnoty sami. Zvolte Technické systémy a podívejte se, jaké údaje o vytápění a větrání vstupují do výpočtu.</p>
              <p v-else>{{lesson[2]}}</p>
              <div v-if="target==='pdf'" class="report-actions">
                <button class="secondary" @click="finish()">{{guest ? 'Objevit demo' : 'Hotovo'}}</button>
                <button v-if="home" class="primary" @click="finish(true)">Založit vlastní projekt</button>
              </div>
            </div>
          </aside>
        </div>
        <p v-else-if="!error" role="status">Načítám ukázku…</p>
      </div>
    </dialog>`,
};
