import { DemoProject, ProjectHome, loadDemo, customerForm, practiceEditor } from "./demo.js?v=18";
import { IntakeForm } from "./intake.js?v=7";
import { ReportButton, ReportFields, CaptureButton, Markup } from "./pilot.js?v=10";
import { newPractice } from "./upload.js?v=5";

const lessons = [
  ["create", "Založit projekt", "Klikněte na *Založit projekt*. Na vzorových datech si projdeme tvorbu PENB."],
  ["invite", "Připravit odkaz pro zákazníka", "Majitel vám může poslat *výkresy a fotky před návštěvou*."],
  ["preview", "Kopírovat odkaz", "Majitel otevře dotazník *bez přihlášení*. V ukázce se rovnou podíváme do formuláře."],
  ["handoff", "Dotazník očima zákazníka", "Poslat odkaz je *dobrovolné*. Zákazník může dodat fotky i výkresy před návštěvou. Formulář můžete vyplnit i sami."],
  ["mode", "Zpracovat s AI", "AI předvyplní údaje z podkladů. Chcete vše vyplnit sami? Zvolte *Zadat ručně*."],
  ["upload", "Zákazník už dotazník vyplnil", "K odpovědím a přílohám můžete přidat vlastní podklady. Klikněte na *Nahrát soubory* a vyzkoušejte si to na vzorovém řezu.", 1],
  ["action", "Podklady jsou připravené", "Klikněte na *Zpracovat podklady*. AI projde dotazník i dokumentaci a zeptá se jen na chybějící údaje.", 1],
  ["toggle", "Přepněte na Ručně", "AI už prošla podklady. Teď můžete *předvyplněné údaje* upravit a zbytek doplnit sami.", 2],
  ["answer", "Vyzkoušejte první otázku", "Odpověď *napište*, vyberte z *Katalogu* nebo zvolte *Diktovat*. Text můžete upravit. Ukázka dál použije vzorové odpovědi.", 2],
  ["systems", "Jak se údaje použijí", "Projděte si hodnoty a jejich význam v jednotlivých záložkách. Pak otevřete *Technické systémy*.", 3],
  ["action", "Zkontrolujte hodnoty", "V reálném projektu můžete vstupy upravit v ručním zadání. Tlačítkem *Vypracovat PENB* získáte třídu a návrh průkazu.", 3],
  ["pdf", "Průkaz je připravený", null, 4],
  ["feedback", "Závěrečný dotazník", "U každého hotového PENB můžete *ohodnotit průkaz i celý postup*. Hodnocení je dobrovolné.", 4],
  ["report", "Něco nefunguje nebo máte nápad?", "", 4],
  ["report-kind", "Chyba, nebo návrh na zlepšení?", "", 4],
  ["capture", "Snímek stránky", "", 4],
  ["complete", "Gratuluji!", "", 4],
];

// Long, interactive steps keep the tip in the document flow, above the controls.
const LessonIntro = {
  props: ["lesson", "support", "returnToAi"],
  computed: {pose() { return this.lesson[0]==="toggle" || this.returnToAi ? "up" : "down"; }},
  template: `<aside class="guide-tip lesson-intro" id="guide-tip" :data-pose="pose" aria-live="polite">
    <div v-if="lesson[0]!=='feedback'" class="guide-character" :class="{mirror:returnToAi}">
      <img :src="'/assets/penbacek-'+pose+'.png'" alt="PENBík" width="100" height="100">
    </div>
    <div class="guide-copy"><h2>{{returnToAi?'Teď zadáváte údaje ručně':lesson[1]}}</h2>
      <p><template v-for="(part,i) in support"><strong v-if="i%2">{{part}}</strong><template v-else>{{part}}</template></template></p>
      <slot></slot>
    </div>
  </aside>`,
};

// A separate dialog keeps this exercise offline, including the sample image.
export const PracticeReport = {
  components: {ReportButton, ReportFields, CaptureButton, Markup},
  props: {grade:String, title:String, progress:String, step:String},
  emits: ["back", "next"],
  data: () => ({draft:{kind:"bug",description:""}, switched:false, drawing:false}),
  computed: { capture() { return this.step==="capture"; } },
  watch: {
    "draft.kind"() { this.switched=true; },
  },
  methods: {
    focusStep() {
      const dialog=this.$refs.dialog;
      if (this.step==="report") {
        if (dialog.open) dialog.close();
        this.$refs.launch.$el.focus({preventScroll:true});
        return;
      }
      if (!dialog.open) dialog.showModal();
      const target = this.capture ? (this.drawing ? "canvas" : ".report-actions button")
        : (this.switched ? "footer .primary" : ".mode-switch button[aria-pressed=false]");
      dialog.querySelector(target)?.focus({preventScroll:true});
      dialog.scrollTop=(this.capture ? this.drawing : this.switched) ? dialog.scrollHeight : 0;
    },
    back(close=false) {
      // Closing the screenshot dialog also leaves the practice form.
      this.$emit("back", close && this.capture ? 2 : 1);
    },
    async showSample(draw) {
      this.drawing=draw;
      await this.$nextTick();
      if (this.$refs.dialog?.open) this.focusStep();
    },
    next() {
      if (this.step==="report-kind" && !this.switched) return;
      if (this.capture) this.$refs.dialog.close();
      this.$emit("next");
    },
  },
  template: `
    <div class="guide-launch">
      <aside class="guide-tip character-end" data-pose="down">
        <div class="guide-character"><img src="/assets/penbacek-down.png" alt="PENBík ukazuje na tlačítko hlášení" width="100" height="100"></div>
        <div class="guide-copy">
          <small>{{progress}}</small>
          <h2 id="report-tip-title">{{title}}</h2>
          <p id="report-tip">Klikněte na tlačítko <strong>Chyba nebo podnět</strong> vpravo dole.</p>
          <button type="button" class="link" @click="$emit('back')">Zpět</button>
        </div>
      </aside>
      <report-button ref="launch" class="guide-target" aria-describedby="report-tip" @report="next"></report-button>
      <dialog ref="dialog" class="report-dialog guide-practice" aria-labelledby="practice-report-title"
        aria-describedby="practice-report-help" @cancel.prevent="back()" @drop.prevent @dragover.prevent>
        <div class="dialog-head">
          <div><small class="report-context">{{progress}}</small>
            <h2 id="practice-report-title" tabindex="-1" autofocus>{{title}}</h2>
          </div>
          <button class="close" type="button" aria-label="Zavřít" @click="back(true)"><ui-icon name="close"></ui-icon></button>
        </div>
        <div class="report-form" :class="{'practice-drawing':capture&&drawing,'practice-switch':!capture&&!switched}">
          <div class="guide-draw" aria-live="polite">
            <div v-if="capture || !switched" class="guide-character"><img src="/assets/penbacek-down.png" alt="PENBík" width="80" height="80"></div>
            <p v-if="!capture && !switched" id="practice-report-help">Když něco nefunguje, zvolte <strong>Nahlásit chybu</strong>. Teď si zkuste přepnout na <strong>Navrhnout zlepšení</strong>.</p>
            <p v-else-if="!capture" id="practice-report-help">{{draft.kind==='idea'?'Můžete popsat svůj nápad.':'Můžete popsat, co nefunguje.'}} Klikněte na <strong>Další krok</strong> a ukážu vám, jak přidat snímek stránky.</p>
            <p v-else-if="!drawing" id="practice-report-help">Klikněte na <strong>Vyfotit stránku</strong>. Do snímku pak můžete tužkou zakreslit, co je špatně.</p>
            <p v-else id="practice-report-help">Zkuste <strong>tužkou</strong> označit energetickou třídu domu.</p>
          </div>
          <template v-if="!capture">
            <report-fields practice :draft="draft"></report-fields>
            <small>Cvičné hlášení se nikam neodešle.</small>
          </template>
          <div v-else-if="!drawing" class="report-actions practice-shot">
            <capture-button class="guide-target" aria-describedby="practice-report-help practice-note" @click="showSample(true)"></capture-button>
            <small id="practice-note">Vyzkoušíte si to na vzorovém snímku. Vaši obrazovku nesnímáme.</small>
          </div>
          <markup v-if="drawing" v-show="capture" practice @remove="showSample(false)">
            <div class="practice-grade" aria-hidden="true">
              <strong>Bytový dům A</strong>
              <div class="grade-scale"><span v-for="letter in 'ABCDEFG'" :key="letter" :class="['grade-'+letter,{selected:letter===grade}]">{{letter}}</span></div>
            </div>
          </markup>
          <footer>
            <button type="button" class="link" @click="back()">Zpět</button>
            <div v-if="!capture && switched" class="guide-character"><img src="/assets/penbacek-side.png" alt="PENBík" width="56" height="56"></div>
            <button v-if="!capture" type="button" class="primary" :class="{'guide-target':switched}" :disabled="!switched" @click="next">Další krok <ui-icon name="arrow"></ui-icon></button>
            <button v-else type="button" :class="drawing?'primary':'link'" @click="next">{{drawing?'Dokončit průvodce':'Dokončit bez snímku'}}</button>
          </footer>
        </div>
      </dialog>
    </div>`,
};

export const WelcomeGuide = {
  components: { DemoProject, ProjectHome, IntakeForm, LessonIntro, PracticeReport },
  inject: ["portalApi"],
  props: { guest:Boolean, canCreate:Boolean, firstProject:Boolean, draftFull:Boolean, steps:Array },
  emits: ["create","exit-demo","submitted"],
  data: () => ({index:0, pose:"up", lessons, sample:null, draft:null, saving:false, error:"", active:false, history:[], manual:false}),
  computed: {
    lesson() { return this.lessons[this.index]; },
    target() { return this.lesson[0]; },
    page() { return this.lesson[3]; },
    overlay() { return ["report","report-kind","capture","complete"].includes(this.target); },
    inline() { return ["create","handoff"].includes(this.target) || !!this.page; },
    customerView() {
      return customerForm(this.sample, this.draft);
    },
    support() {
      if (this.draft.manualMode) {
        const hint = this.draft.detailed ? "Podrobné zadání má vlastní pole pro místnosti a technologie." :
          "Vyberte oddíl. Oranžové číslo ukazuje, kolik údajů chybí.";
        if (this.manual && this.target==="toggle") return [hint+" Potom klikněte na ", "Další krok", "."];
        return [hint+" Zpět se přepnete přes ", "S AI", "."];
      }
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
    welcome() {
      if (this.active || this.$refs.welcome.open) return;
      this.error = "";
      this.$refs.welcome.showModal();
    },
    async chooseWelcome(start) {
      if (this.saving || !this.$refs.welcome.open) return;
      this.saving = true;
      this.error = "";
      try {
        await this.portalApi("/auth/welcome", {});
      } catch (e) {
        this.error = e.message;
        return;
      } finally {
        this.saving = false;
      }
      this.$refs.welcome.close();
      if (start) return this.show();
    },
    async show(fromCreate=false) {
      if (this.active || this.$refs.welcome.open) return;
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
    openStep(page) {
      if (!page) return this.go(0);
      this.go(this.lessons.findIndex(lesson => lesson[3]===page));
    },
    startManual() {
      this.manual=true;
      this.go("toggle");
    },
    modeChanged(manual) {
      if (this.page===3) return this.focusLesson();
      if (!manual) {
        this.manual=false;
        return this.go("answer");
      }
      // Reopening the switch from the questions should not add another history entry.
      if (this.target==="answer") return this.previous();
      this.focusLesson();
    },
    go(index, back=0) {
      if (typeof index==="string") index=this.lessons.findIndex(lesson=>lesson[0]===index);
      if (index<0 || index>=lessons.length) return;
      if (index === this.index) return;
      if (this.target==="toggle" || this.page===3) this.draft.manualMode=false;
      if (index === 3) this.draft.received = false;
      if (index <= 4) this.manual = false;
      if (back) this.history.splice(-back);
      else this.history.push(this.index);
      this.index = index;
      if (this.manual && this.target==="toggle") {
        practiceEditor(this.sample, this.draft, 2);
        this.draft.manualMode=true;
      }
      this.focusLesson();
    },
    previous(count=1) {
      if (this.history.length>=count) this.go(this.history.at(-count), count);
    },
    async focusLesson() {
      await this.$nextTick();
      const canvas = this.$refs.canvas;
      if (!canvas || !this.active) return;
      if (this.overlay) {
        this.$refs.spotlight.scrollTop=0;
        if (this.target==="complete") this.$refs.spotlight.querySelector("#guide-end-title").focus({preventScroll:true});
        else this.$refs.report.focusStep();
        return;
      }
      const focus = this.draft.manualMode ? "toggle" : this.target;
      const button = canvas.querySelector('[data-guide="' + focus + '"]');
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
        this.$refs.viewport.scrollTop = this.target==="answer" ?
          Math.max(0,canvas.querySelector(".lesson-intro").getBoundingClientRect().top-canvas.getBoundingClientRect().top-14) : 0;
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
    finish(action) {
      if (action==="exit-demo" && !this.guest) return;
      if (action==="create" && (this.guest || !this.canCreate || this.draftFull)) return;
      this.observer?.disconnect();
      this.active = false;
      this.draft = null;
      this.$refs.dialog?.close();
      if (action==="create" || action==="exit-demo") this.$emit(action);
    },
  },
  template: `
    <dialog ref="welcome" class="guide-welcome" aria-labelledby="welcome-title" aria-describedby="welcome-description" closedby="none" @cancel.prevent>
      <div class="guide-character"><img src="/assets/penbacek.png" alt="" width="140" height="140"></div>
      <h2 id="welcome-title">Vítejte v PENB masteru!</h2>
      <p id="welcome-description">Jsem <strong>PENBík</strong> a provedu vás aplikací. Na vzorovém projektu si spolu vyzkoušíme celý postup od nahrání podkladů až po stažení hotového PENB.</p>
      <p v-if="error" class="notice" role="alert">{{error}}</p>
      <button type="button" class="primary" autofocus @click="chooseWelcome(true)" :disabled="saving">Spustit průvodce <ui-icon name="arrow"></ui-icon></button>
      <button type="button" class="link" @click="chooseWelcome(false)" :disabled="saving">Přeskočit průvodce</button>
    </dialog>
    <dialog ref="dialog" class="guide" aria-label="Průvodce s PENBíkem" closedby="none" @cancel.self.prevent>
      <header class="guide-top" :inert="overlay">
        <span class="brand">PENB <b>master</b></span>
        <span>Průvodce · {{index+1}} z {{lessons.length}}</span>
        <button class="link" v-if="history.length" @click="previous()">Zpět</button>
        <button v-if="target==='handoff'" class="primary guide-next" @click="go(4)">Další krok →</button>
        <button v-else-if="target==='feedback'" class="primary guide-next" @click="go(index+1)">Další krok →</button>
        <button v-else-if="target==='toggle'&&manual" class="primary guide-next" @click="go('systems')">Další krok →</button>
        <button v-else-if="target==='toggle'" class="link" @click="go('answer')">Přejít k otázkám</button>
        <button v-else class="link" @click="finish()">Přeskočit</button>
      </header>
      <p v-if="error" class="notice" role="alert">{{error}}</p>
      <div class="guide-viewport" ref="viewport" :inert="overlay">
        <div v-if="active && sample" class="guide-canvas" ref="canvas" :data-lesson="target">
          <project-home v-if="target==='create'" title-id="guide-projects" empty :guest="guest" @create="go(1)">
            <template #intro><p id="guide-tip">{{support[0]}}<strong>{{support[1]}}</strong>{{support[2]}}</p></template>
          </project-home>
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
              <button class="panel choose-mode" @click="startManual"><ui-icon name="plan"></ui-icon><strong>Zadat ručně</strong><span>Vyplňte konstrukce, plochy a technické systémy přímo ve formuláři.</span></button>
            </div>
          </section>
          <demo-project v-else :lesson="overlay?'feedback':target" :practice-draft="draft" :key="page" :sample="sample" :steps="steps" :start="page" :guided="true"
            @step="openStep" @processing="$refs.viewport.scrollTop=0" @stopped="focusLesson" @sample-ready="go(6)"
            @mode-change="modeChanged" @systems="target==='systems' && go(index+1)"
            @downloaded="focusLesson" @review="go('feedback')" @home="finish()" @submitted="$emit('submitted')">
            <lesson-intro v-if="!overlay" :key="target+!!draft.manualMode" :lesson="lesson" :support="support"
              :return-to-ai="!!draft.manualMode"></lesson-intro>
            <template #after-review><div class="practice-next">
              <button type="button" class="primary" @click="go('report')">Další krok · Hlášení chyb <ui-icon name="arrow"></ui-icon></button>
            </div></template>
          </demo-project>
          <aside v-if="!inline" class="guide-tip" ref="tip" id="guide-tip" aria-live="polite">
            <div class="guide-character" ref="character">
              <img v-for="direction in ['up','side','down']" :key="direction" v-show="direction===pose"
                :src="'/assets/penbacek-'+direction+'.png'" alt="PENBík" width="100" height="100">
            </div>
            <div class="guide-copy">
              <h2><span>Klikněte na</span> {{lesson[1]}}</h2>
              <p>{{support[0]}}<strong>{{support[1]}}</strong>{{support[2]}}</p>

            </div>
          </aside>
        </div>
        <p v-else-if="!error" role="status">Načítám ukázku…</p>
      </div>
      <aside v-if="active && overlay" ref="spotlight" class="guide-shade" :aria-labelledby="target==='complete'?'guide-end-title':'report-tip-title'">
        <practice-report ref="report" v-show="target!=='complete'" :step="target" :grade="sample.grade" :title="lesson[1]"
          :progress="'Průvodce · '+(index+1)+' z '+lessons.length" @back="previous" @next="go(index+1)"></practice-report>
        <div v-if="target==='complete'" class="guide-report guide-complete panel">
          <small>Průvodce · {{index+1}} z {{lessons.length}}</small>
          <div class="guide-character"><img src="/assets/penbacek.png" alt="PENBík mává na rozloučenou" width="124" height="124"></div>
          <h2 id="guide-end-title" tabindex="-1">{{lesson[1]}}</h2>
          <p>Prošli jste celý <strong>PENB master</strong> od prvních podkladů až po hotový průkaz.</p>
          <p v-if="guest">Děkuji za vyzkoušení. Po ukončení dema se vrátíte na přihlášení.</p>
          <p v-else-if="draftFull">Před založením dalšího projektu dokončete nebo odstraňte jeden rozpracovaný projekt.</p>
          <footer>
            <button type="button" class="link" @click="previous()">Zpět</button>
            <button v-if="guest" type="button" class="primary" @click="finish('exit-demo')">Ukončit demo</button>
            <template v-else-if="canCreate && !draftFull">
              <button type="button" class="secondary" @click="finish()">Teď ne</button>
              <button type="button" class="primary" @click="finish('create')"><ui-icon name="plus"></ui-icon>{{firstProject?'Založit první projekt':'Založit nový projekt'}}</button>
            </template>
            <button v-else type="button" class="primary" @click="finish()">Zavřít průvodce</button>
          </footer>
        </div>
      </aside>
    </dialog>`,
};
