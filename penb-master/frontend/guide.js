import { DemoProgress, DemoProject, ProjectHome, loadDemo, customerForm } from "./demo.js?v=8";
import { IntakeForm } from "./intake.js?v=6";
import { ReportButton } from "./pilot.js?v=5";
import { newPractice } from "./upload.js?v=3";

const lessons = [
  ["sample", "Bytový dům A", "Otevřete *Bytový dům A*. Provedu vás tvorbou PENB."],
  ["invite", "Připravit odkaz pro zákazníka", "Majitel vám může poslat *výkresy a fotky před návštěvou*."],
  ["preview", "Kopírovat odkaz", "Majitel otevře dotazník *bez přihlášení*. V ukázce se rovnou podíváme do formuláře."],
  ["handoff", "Dotazník očima zákazníka", "Poslat odkaz je *dobrovolné*. Zákazník může dodat fotky i výkresy před návštěvou. Formulář můžete vyplnit i sami."],
  ["mode", "Zpracovat s AI", "AI předvyplní údaje z podkladů. Chcete vše vyplnit sami? Zvolte *Zadat ručně*."],
  ["upload", "Zákazník už dotazník vyplnil", "K odpovědím a přílohám můžete přidat vlastní podklady. Klikněte na *Nahrát soubory* a vyzkoušejte si to na vzorovém řezu.", 1],
  ["action", "Podklady jsou připravené", "Klikněte na *Zpracovat podklady*. AI projde dotazník i dokumentaci a zeptá se jen na chybějící údaje.", 1],
  ["answer", "Vyzkoušejte první otázku", "Odpověď *napište*, vyberte z *Katalogu* nebo zvolte *Diktovat*. Text můžete upravit. Ukázka dál použije vzorové odpovědi.", 2],
  ["systems", "Jak se údaje použijí", "Projděte si hodnoty a jejich význam v jednotlivých záložkách. Pak otevřete *Technické systémy*.", 3],
  ["action", "Zkontrolujte hodnoty", "V reálném projektu můžete vstupy upravit v ručním zadání. Tlačítkem *Vypracovat PENB* získáte třídu a návrh průkazu.", 3],
  ["pdf", "Průkaz je připravený", null, 4],
  ["feedback", "Závěrečný dotazník", "U každého hotového PENB můžete *ohodnotit průkaz i celý postup*. Hodnocení je dobrovolné.", 4],
  ["report", "Něco nefunguje nebo máte nápad?", "", 4],
];

// Long, interactive steps keep the tip in the document flow, above the controls.
const LessonIntro = {
  props: ["lesson", "support"],
  template: `<aside class="guide-tip lesson-intro" id="guide-tip" data-pose="down" aria-live="polite">
    <div v-if="lesson[0]!=='feedback'" class="guide-character"><img src="/assets/penbacek-down.png" alt="PENBáček" width="100" height="100"></div>
    <div class="guide-copy"><h2>{{lesson[1]}}</h2>
      <p><template v-for="(part,i) in support"><strong v-if="i%2">{{part}}</strong><template v-else>{{part}}</template></template></p>
      <slot></slot>
    </div>
  </aside>`,
};

export const WelcomeGuide = {
  components: { DemoProgress, DemoProject, ProjectHome, IntakeForm, LessonIntro, ReportButton },
  inject: ["portalApi"],
  props: { guest: Boolean, home: Boolean, steps: Array },
  emits: ["create","error","report","submitted"],
  data: () => ({index:0, pose:"up", lessons, sample:null, draft:null, saving:false, transitioning:false, error:"", active:false, history:[], manual:false}),
  computed: {
    lesson() { return this.lessons[this.index]; },
    target() { return this.lesson[0]; },
    page() { return this.lesson[3]; },
    inline() { return this.target === "handoff" || !!this.page; },
    customerView() {
      return customerForm(this.sample, this.draft);
    },
    support() {
      if (this.manual && this.target === "systems")
        return ["V ručním režimu vyplňujete hodnoty sami. Pro pokračování otevřete ", "Technické systémy", "."];
      if (this.target === "pdf")
        return this.draft.downloaded
          ? ["Stahování jste spustili. Pokračujte na ", "závěrečný dotazník", "."]
          : ["Dům má ", "třídu " + this.sample.grade, ". Klikněte na ", "Stáhnout PENB (PDF)", ". Pak můžete průkaz ohodnotit."];
      return this.lesson[2].split("*");
    },
  },
  beforeUnmount() { this.observer?.disconnect(); },
  methods: {
    async show(fromCreate=false) {
      if (this.active) return;
      this.draft = newPractice();
      this.active = true;
      this.error = "";
      this.index = fromCreate ? 1 : 0;
      this.history = fromCreate ? [0] : [];
      this.manual = false;
      this.$refs.dialog.showModal();
      try {
        this.sample ||= await loadDemo(this.portalApi, this.guest);
        await this.$nextTick();
        if (!this.active) return;
        this.observer = new ResizeObserver(() => this.place(false));
        this.observer.observe(this.$refs.dialog);
        this.observer.observe(this.$refs.canvas || this.$refs.viewport);
        await this.focusLesson();
      } catch (e) { this.error = e.message; }
    },
    go(index, stage=null, back=false) {
      if (index === this.index || this.saving || this.transitioning) return;
      this.$refs.progress.run(stage, () => {
        if (index === 3) this.draft.received = false;
        if (index <= 4) this.manual = false;
        if (back) this.history.pop();
        else this.history.push(this.index);
        this.index = index;
        this.focusLesson();
      });
    },
    previous() {
      if (this.history.length) this.go(this.history.at(-1), null, true);
    },
    async focusLesson() {
      await this.$nextTick();
      const canvas = this.$refs.canvas;
      if (!canvas || !this.active) return;
      if (this.target === "report") {
        this.$refs.spotlight.querySelector(".report-button").focus({preventScroll:true});
        return;
      }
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
      if (this.$refs.tip) this.observer.observe(this.$refs.tip);
      button.focus({preventScroll:true});
      if (this.inline) {
        const intro = canvas.querySelector(".lesson-intro");
        this.$refs.viewport.scrollTop = this.target === "answer"
          ? Math.max(0, intro.getBoundingClientRect().top - canvas.getBoundingClientRect().top - 18) : 0;
        return;
      }
      this.place(true);
      // Keep all three source images mounted so a new step never waits for a new download.
      this.$nextTick(() => {
        for (const animation of this.$refs.character?.getAnimations?.({subtree:true}) || []) {
          animation.currentTime = 0;
          animation.play();
        }
      });
    },
    place(scroll) {
      const {canvas, tip, viewport, character} = this.$refs;
      const button = canvas?.querySelector(".guide-target");
      if (!this.active || !button || !tip || !character) return;
      const anchor = button.getBoundingClientRect();
      const origin = canvas.getBoundingClientRect();
      const x = anchor.left - origin.left, y = anchor.top - origin.top;
      const cx = x + anchor.width / 2, cy = y + anchor.height / 2;
      const width = tip.offsetWidth, height = tip.offsetHeight;
      const margin = 12, gap = 22, sprite = character.offsetWidth;
      const space = canvas.clientWidth - width - margin;
      const roomRight = x + anchor.width + gap <= space;
      const lateral = this.target==="invite" && roomRight && cy > height / 2 + margin;
      let left, top, flip, atEnd, pose;
      if (lateral) {
        flip = true;
        atEnd = !flip;
        pose = "side";
        left = flip ? x + anchor.width + gap : x - gap - width;
        top = cy - height/2 + sprite*.06;
      } else {
        const above = y > height + gap + margin &&
          this.target!=="invite" && (this.target==="mode" ||
           y + anchor.height + height + gap + margin > viewport.clientHeight);
        pose = above ? "down" : "up";
        top = above ? y - height - gap : y + anchor.height + gap;
        // Put the extended finger on a diagonal through the highlighted control.
        // On narrow screens the character may face inward from either edge of the card.
        let best = Infinity;
        const inset = tip.clientLeft + parseFloat(getComputedStyle(tip).paddingLeft);
        const preferredEnd = anchor.width > canvas.clientWidth * .6 ? this.index % 2 === 0 : cx >= canvas.clientWidth / 2;
        for (const end of [preferredEnd, !preferredEnd]) {
          for (const mirror of [!end, end]) {
            const finger = (end ? width-inset-sprite : inset) + sprite * (mirror ? .05 : .95);
            const aim = cx + (mirror ? 1 : -1) * (gap+inset+6);
            const position = Math.max(margin, Math.min(aim-finger, space));
            const delta = Math.abs(position+finger-aim);
            if (delta < best - 1) {
              best = delta;
              left = position;
              flip = mirror;
              atEnd = end;
            }
          }
        }
      }
      tip.style.left = Math.round(left) + "px";
      tip.style.top = Math.round(top) + "px";
      tip.classList.toggle("character-end", atEnd);
      tip.dataset.pose = pose;
      character.classList.toggle("mirror", flip);
      if (this.pose !== pose) this.pose = pose;
      const start = Math.min(top,y);
      const end = Math.max(top+height,y+anchor.height);
      if (scroll || end > viewport.scrollTop + viewport.clientHeight || start < viewport.scrollTop)
        viewport.scrollTop = Math.max(0, (start+end-viewport.clientHeight)/2);
    },
    async finish(create=false) {
      if (this.saving) return;
      this.$refs.progress.cancel();
      this.saving = true;
      try {
        await this.portalApi("/auth/welcome", {});
      } catch (e) { this.$emit("error", e.message); }
      finally {
        this.observer?.disconnect();
        this.active = false;
        this.draft = null;
        this.$refs.dialog?.close();
        this.saving = false;
        if (create) this.$emit("create");
      }
    },
  },
  template: `
    <dialog ref="dialog" class="guide" aria-label="Průvodce s PENBáčkem" @cancel.self.prevent="finish()">
      <demo-progress ref="progress" @busy="transitioning=$event"></demo-progress>
      <header class="guide-top" :inert="transitioning || target==='report'">
        <span class="brand">PENB <b>master</b></span>
        <span>Průvodce · {{index+1}} z {{lessons.length}}</span>
        <button class="link" v-if="history.length" @click="previous">Zpět</button>
        <button v-if="target==='handoff'" class="primary guide-next" @click="go(4)">Další krok →</button>
        <button v-else-if="target==='feedback' || target==='report'" class="primary guide-next" @click="go(12)">Další krok →</button>
        <button v-else class="link" @click="finish()" :disabled="saving">Přeskočit</button>
      </header>
      <p v-if="error" class="notice" role="alert">{{error}}</p>
      <div class="guide-viewport" ref="viewport" :inert="transitioning || target==='report'">
        <div v-if="active && sample" class="guide-canvas" ref="canvas" :data-lesson="target">
          <project-home v-if="target==='sample'" title-id="guide-projects" @sample="go(1)" @create="go(1)"></project-home>
          <section v-else-if="target==='handoff'" class="public-survey tour-survey">
            <lesson-intro :lesson="lesson" :support="support">
              <button type="button" class="primary" data-guide="handoff" @click="go(4)">Další krok bez vyplnění →</button>
            </lesson-intro>
            <p class="practice-meta">Ukázka · Odpovědi ani soubory se neodesílají.</p>
            <div class="brand">PENB <b>master</b></div>
            <a class="privacy-link" href="/ochrana-udaju" target="_blank" rel="noopener">Jak se zpracují odpovědi a přílohy</a>
            <intake-form prefix="tour-" :preview="customerView" @saved="draft.customer=$event" @done="draft.received=true;go(4)"></intake-form>
          </section>
          <section v-else-if="!page" class="project-home" :class="{'focus-invite':target==='invite'}">
            <small>Ukázkový projekt</small><h1>Bytový dům A</h1>
            <section class="survey-panel"><h3>Vstupní dotazník</h3>
              <template v-if="target==='mode'"><p>Odpovědi a přílohy se po odevzdání přidají k podkladům projektu.</p></template>
              <template v-else>
                <p>Vyplňte sami, nebo pošlete odkaz zákazníkovi.</p>
                <div v-if="target==='invite'" class="survey-options">
                  <button class="secondary" disabled>Vyplnit zde</button>
                  <button class="link" data-guide="invite" @click="go(2)">Připravit odkaz pro zákazníka</button>
                </div>
                <div v-else class="survey-share">
                  <label>Odkaz ke společnému vyplnění · platí 14 dní<input readonly value="Ukázkový odkaz · bez odeslání zákazníkovi"></label>
                  <button class="secondary" data-guide="preview" @click="go(3)">Kopírovat odkaz</button>
                </div>
              </template>
            </section>
            <p class="pick-intro">Jak chcete zadat budovu?</p>
            <div class="pick-grid" :inert="target!=='mode'">
              <button class="panel choose-mode" data-guide="mode" @click="go(5)"><ui-icon name="layers"></ui-icon><strong>Zpracovat s AI</strong><span>Z dokumentace se předvyplní zadání a připraví dotazník.</span></button>
              <button class="panel choose-mode" @click="manual=true;go(8)"><ui-icon name="plan"></ui-icon><strong>Zadat ručně</strong><span>Vyplňte konstrukce, plochy a technické systémy přímo ve formuláři.</span></button>
            </div>
          </section>
          <demo-project v-else :lesson="target==='report'?'feedback':target" :practice-draft="draft" :key="page" :sample="sample" :steps="steps" :start="page" :guided="true"
            @step="go([0,5,7,8,10][$event], $event)" @sample-ready="go(6, draft.extra ? 'upload' : null)" @downloaded="focusLesson" @review="go(11)" @systems="go(9)" @home="finish()" @submitted="$emit('submitted')">
            <lesson-intro v-if="target!=='report'" :key="target" :lesson="lesson" :support="support"></lesson-intro>
            <template #after-review><div class="practice-next">
              <button type="button" class="primary" @click="go(12)">Další krok · Hlášení chyb <ui-icon name="arrow"></ui-icon></button>
            </div></template>
          </demo-project>
          <aside v-if="!inline" class="guide-tip" ref="tip" id="guide-tip" aria-live="polite">
            <div class="guide-character" ref="character">
              <img v-for="direction in ['up','side','down']" :key="direction" v-show="direction===pose"
                :src="'/assets/penbacek-'+direction+'.png'" alt="PENBáček" width="100" height="100">
            </div>
            <div class="guide-copy">
              <h2 v-if="target==='sample'">Jsem PENBáček</h2>
              <h2 v-else><span>Klikněte na</span> {{lesson[1]}}</h2>
              <p>{{support[0]}}<strong>{{support[1]}}</strong>{{support[2]}}</p>

            </div>
          </aside>
        </div>
        <p v-else-if="!error" role="status">Načítám ukázku…</p>
      </div>
      <aside v-if="target==='report'" class="guide-shade" :inert="transitioning" aria-labelledby="report-title">
        <div ref="spotlight" class="guide-report panel">
          <small>Průvodce · {{index+1}} z {{lessons.length}}</small>
          <h2 id="report-title">{{lesson[1]}}</h2>
          <p id="report-tip">Kdykoli v aplikaci můžete správci <strong>nahlásit chybu nebo navrhnout zlepšení</strong>.</p>
          <div class="guide-point">
            <div class="guide-character"><img src="/assets/penbacek-side.png" alt="PENBáček ukazuje na tlačítko hlášení" width="104" height="104"></div>
            <report-button class="guide-target" aria-describedby="report-tip report-screen" @report="$emit('report')"></report-button>
          </div>
          <p id="report-screen">Ve formuláři můžete <strong>pořídit snímek obrazovky</strong> nebo přiložit vlastní obrázek. <strong>Tužkou</strong> na něm vyznačte, kde je problém.</p>
          <footer>
            <button type="button" class="link" @click="previous">Zpět</button>
            <button v-if="home" class="secondary" :disabled="saving" @click="finish(true)">Založit vlastní projekt</button>
            <button type="button" class="primary" :disabled="saving" @click="finish()">Hotovo</button>
          </footer>
        </div>
      </aside>
    </dialog>`,
};
