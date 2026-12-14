import { DemoProject } from "./demo.js?v=3";

const lessons = [
  ["create", "Založit projekt", "Jsem PENBáček. Projdeme si *ukázkový dům*. Váš limit se nezmění."],
  ["invite", "Připravit odkaz pro zákazníka", "Majitel pošle *výkresy a fotky předem*. Na místě ověříte jen to, co chybí."],
  ["preview", "Kopírovat odkaz", "Odkaz pošlete majiteli e-mailem. *Nepotřebuje účet.* V demu se rovnou otevře jeho formulář."],
  ["handoff", "Odevzdat dotazník", "Teď jste majitel. *Odpovědi a přílohy* dostane specialista. Když něco nevíte, zvolte Nevím."],
  ["mode", "Zpracovat s AI", "AI předvyplní údaje z podkladů. Chcete vše vyplnit sami? Zvolte *Zadat ručně*."],
  ["section", "Řez budovou", "Na řezu uvidíte *výšku domu* a vytápěný prostor.", 1],
  ["action", "Zpracovat podklady", "AI projde dokumentaci a zeptá se jen na *chybějící údaje*.", 1],
  ["action", "Pokračovat ve zpracování", "Po doplnění odpovědí uvidíte *hodnoty pro výpočet*. Odpovědi můžete i diktovat.", 2],
  ["systems", "Technické systémy", "Zkontrolujte *vytápění a větrání*. Hodnoty můžete upravit v ručním zadání.", 3],
  ["action", "Vypracovat PENB", "Výpočet určí *energetickou třídu* a připraví návrh průkazu.", 3],
  ["pdf", "Stáhnout ukázku PENB", null, 4],
];

export const WelcomeGuide = {
  components: { DemoProject },
  inject: ["portalApi"],
  props: { guest: Boolean, home: Boolean, steps: Array },
  emits: ["create","error"],
  data: () => ({index:0, pose:"up", lessons, sample:null, saving:false, error:"", active:false, history:[], manual:false}),
  computed: {
    lesson() { return this.lessons[this.index]; },
    target() { return this.lesson[0]; },
    page() { return this.lesson[3]; },
    support() {
      if (this.manual && this.target === "systems")
        return ["V ručním režimu zadáváte ", "vytápění a větrání", " sami."];
      if (this.target === "pdf")
        return ["Dům má ", "třídu " + this.sample.grade, ". V PDF najdete grafický list i protokol."];
      return this.lesson[2].split("*");
    },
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
        this.observer.observe(this.$refs.canvas || this.$refs.viewport);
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
      const roomLeft = x - gap - width >= margin;
      const roomRight = x + anchor.width + gap <= space;
      const lateral = ["invite","handoff","section","systems"].includes(this.target)
        && cy > height / 2 + margin && (roomLeft || roomRight);
      let left, top, flip, atEnd, pose;
      if (lateral) {
        flip = roomRight && (!roomLeft || cx < canvas.clientWidth / 2);
        atEnd = !flip;
        pose = "side";
        left = flip ? x + anchor.width + gap : x - gap - width;
        top = cy - height/2 + sprite*.06;
      } else {
        const above = y > height + gap + margin &&
          (this.target==="action" || this.target==="pdf" || this.target==="mode" ||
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
            <div class="guide-character" ref="character">
              <img v-for="direction in ['up','side','down']" :key="direction" v-show="direction===pose"
                :src="'/assets/penbacek-'+direction+'.png'" alt="PENBáček" width="100" height="100">
            </div>
            <div class="guide-copy">
              <h2><span>Klikněte na</span> {{lesson[1]}}</h2>
              <p>{{support[0]}}<strong>{{support[1]}}</strong>{{support[2]}}</p>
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
