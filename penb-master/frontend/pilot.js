import { windowLink } from "./session.js?v=2";
const release = "2026.12.14";
const recent = [];
export function recordIssue(code) {
  recent.push(code);
  if (recent.length > 5) recent.shift();
}

// Only fixed error categories and script positions. Free-form errors can contain customer data.
window.addEventListener("error", event => {
  const script = event.filename?.split("?")[0].split("/").pop();
  const file = /^[a-z-]+[.]js$/.test(script) ? script : "app";
  const type = /^(Type|Range|Syntax|Reference)Error$/.test(event.error?.name) ? event.error.name : "Error";
  recordIssue(type + " " + file + ":" + (event.lineno || 0));
});
window.addEventListener("unhandledrejection", () => recordIssue("Unhandled promise rejection"));

function readImage(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error("Obrázek se nepodařilo načíst."));
    reader.readAsDataURL(file);
  });
}

async function captureTab() {
  const stream = await navigator.mediaDevices.getDisplayMedia({
    video: { displaySurface: "browser" }, audio: false, preferCurrentTab: true, monitorTypeSurfaces: "exclude",
  });
  const video = document.createElement("video");
  try {
    if (stream.getVideoTracks()[0].getSettings().displaySurface !== "browser") {
      throw new Error("Pro snímek vyberte kartu s aplikací PENB master.");
    }
    video.muted = true;
    video.srcObject = stream;
    await video.play();
    const canvas = document.createElement("canvas");
    const scale = Math.min(1, 2400 / Math.max(video.videoWidth, video.videoHeight));
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    return await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", .91));
  } finally {
    stream.getTracks().forEach(track => track.stop());
    video.srcObject = null;
  }
}

// Each stroke has its own path in image pixels, so undo and export work
// after resizing the preview. Only paint the new segment while drawing.
export const Markup = {
  props: {image:Object, disabled:Boolean, practice:Boolean},
  data: () => ({strokes:[], drag:null, cursor:null, pencil:true}),
  computed: {
    scale() { return this.practice ? 1 : Math.min(1,2400/Math.max(this.image.naturalWidth,this.image.naturalHeight)); },
    width() { return this.practice ? 1000 : Math.max(1,Math.round(this.image.naturalWidth*this.scale)); },
    height() { return this.practice ? 360 : Math.max(1,Math.round(this.image.naturalHeight*this.scale)); },
  },
  watch: {
    image() { this.strokes=[]; this.drag=null; this.cursor=null; this.pencil=true; this.$nextTick(this.paint); },
  },
  mounted() { this.paint(); },
  methods: {
    point(e) {
      const area = this.$refs.canvas.getBoundingClientRect();
      return {x:Math.min(this.width,Math.max(0,(e.clientX-area.left)*this.width/area.width)),
        y:Math.min(this.height,Math.max(0,(e.clientY-area.top)*this.height/area.height))};
    },
    begin(e) {
      if (!this.pencil || this.disabled || this.drag || e.button !== 0 || !e.isPrimary) return;
      this.cursor = null;
      this.$refs.canvas.setPointerCapture(e.pointerId);
      this.startStroke(e.pointerId,this.point(e));
    },
    startStroke(id,point) {
      const path = new Path2D();
      path.moveTo(point.x,point.y);
      path.lineTo(point.x+.01,point.y);
      this.drag = {id,path,last:point,weight:Math.max(2,3*this.width/this.$refs.canvas.clientWidth)};
      this.ink(path,this.drag.weight);
    },
    extend(point) {
      const {path,last,weight} = this.drag;
      if (point.x===last.x && point.y===last.y) return;
      path.lineTo(point.x,point.y);
      const segment = new Path2D();
      segment.moveTo(last.x,last.y);
      segment.lineTo(point.x,point.y);
      this.ink(segment,weight);
      this.drag.last = point;
    },
    move(e) {
      if (this.drag?.id !== e.pointerId) return;
      const samples = e.getCoalescedEvents?.();
      for (const sample of samples?.length ? samples : [e]) this.extend(this.point(sample));
    },
    end(e, save) {
      if (this.drag?.id !== e.pointerId) return;
      if (save) this.extend(this.point(e));
      this.finish(save && !this.disabled);
    },
    finish(save) {
      if (!this.drag) return;
      if (save) this.strokes.push({path:this.drag.path,weight:this.drag.weight});
      this.drag=null;
      this.paint();
    },
    undo() {
      if (this.drag) return this.finish(false);
      this.strokes.pop();
      this.paint();
    },
    blur() {
      if (this.drag?.id==="keyboard") this.finish(true);
      this.cursor=null;
    },
    key(e) {
      if (this.disabled || (this.drag && this.drag.id!=="keyboard")) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase()==="z") { e.preventDefault(); this.undo(); return; }
      if (!this.pencil || !["ArrowLeft","ArrowRight","ArrowUp","ArrowDown","Enter"," "].includes(e.key)) return;
      e.preventDefault();
      if (!this.cursor) this.cursor={x:this.width/2,y:this.height/2};
      if (e.key==="Enter" || e.key===" ") {
        if (!e.repeat) this.drag ? this.finish(true) : this.startStroke("keyboard",this.cursor);
        return;
      }
      const {x,y}=this.cursor;
      const delta=(e.shiftKey ? 20 : 5)*this.width/this.$refs.canvas.clientWidth;
      this.cursor={
        x:Math.min(this.width,Math.max(0,x+(e.key==="ArrowLeft"?-delta:e.key==="ArrowRight"?delta:0))),
        y:Math.min(this.height,Math.max(0,y+(e.key==="ArrowUp"?-delta:e.key==="ArrowDown"?delta:0))),
      };
      if (this.drag) this.extend(this.cursor);
    },
    ink(path,weight) {
      const ctx=this.$refs.canvas.getContext("2d");
      ctx.lineWidth=weight;
      ctx.strokeStyle="#df1634";
      ctx.lineCap=ctx.lineJoin="round";
      ctx.stroke(path);
    },
    paint() {
      const ctx=this.$refs.canvas.getContext("2d");
      if (this.practice) ctx.clearRect(0,0,this.width,this.height);
      else {
        ctx.fillStyle="#fff";
        ctx.fillRect(0,0,this.width,this.height);
        ctx.drawImage(this.image,0,0,this.width,this.height);
      }
      for (const {path,weight} of this.strokes) this.ink(path,weight);
    },
    async file(original) {
      this.finish(true);
      if (!this.strokes.length) return original;
      this.paint();
      for (const quality of [.94,.82,.7]) {
        const blob=await new Promise(resolve=>this.$refs.canvas.toBlob(resolve,"image/jpeg",quality));
        if (blob && blob.size <= 5*1024**2) return blob;
      }
      throw Error("Snímek s kresbou je příliš velký. Zkuste menší obrázek.");
    },
  },
  emits:["remove"],
  template: `<div class="report-preview">
    <div class="mark-tools">
      <button type="button" class="secondary pencil" :disabled="disabled||!!drag" :aria-pressed="pencil" @click="pencil=!pencil">
        <svg viewBox="0 0 24 24" class="icon" aria-hidden="true"><path d="m4 16 12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1zM14 6l4 4"/></svg>Tužka
      </button>
      <button class="link" type="button" :disabled="disabled||!strokes.length" @click="undo">Vrátit tah</button>
      <button class="link" type="button" :disabled="disabled" @click="$emit('remove')">Odebrat snímek</button>
    </div>
    <p :id="practice?'practice-mark-help':'mark-help'">{{pencil?'Kreslete přímo do snímku myší nebo prstem.':'Pro kreslení zapněte tužku.'}}</p>
    <div class="mark-sheet" :style="{'--aspect':width/height}">
      <slot v-if="practice"></slot>
      <canvas ref="canvas" :width="width" :height="height" tabindex="0" :class="{drawing:pencil}"
        aria-label="Kreslit do snímku. Šipkami posunete kurzor, mezerníkem začnete a ukončíte tah." :aria-describedby="practice?'practice-mark-help':'mark-help'"
        @pointerdown="begin" @pointermove="move" @pointerup="end($event,true)"
        @pointercancel="end($event,false)" @lostpointercapture="end($event,false)" @keydown="key" @blur="blur"></canvas>
      <i v-if="cursor" :style="{left:100*cursor.x/width+'%',top:100*cursor.y/height+'%'}"></i>
    </div>
    <small v-if="practice || strokes.length" role="status">{{practice?'Zkušební kresba se nikam neodešle.':'Snímek se odešle včetně kresby.'}}</small>
  </div>`,
};

export const ReportButton = {
  emits:["report"],
  template: `<button class="secondary report-button" type="button" aria-haspopup="dialog" aria-label="Nahlásit chybu nebo podnět" title="Nahlásit chybu nebo podnět" @click="$emit('report')">
    <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-9l-5 3v-3a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z"/><path d="M12 8v3m0 3h.01"/></svg>
    <span>Chyba nebo podnět</span>
  </button>`,
};

export const CaptureButton = {
  template: `<button type="button" class="primary">
    <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h3l2-3h6l2 3h3a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2Z"/><circle cx="12" cy="13" r="4"/></svg>
    Vyfotit stránku
  </button>`,
};

// Share the controls, but keep the guide's text separate from a real report.
export const ReportFields = {
  props: { draft:Object, busy:Boolean, practice:Boolean },
  computed: { fieldId() { return this.practice ? "practice-report-body" : "report-body"; } },
  methods: { focus() { this.$refs.field.focus(); } },
  template: `
    <div class="mode-switch" role="group" aria-label="Typ zpětné vazby">
      <button type="button" :aria-pressed="draft.kind==='bug'" :disabled="busy" @click="draft.kind='bug'">Nahlásit chybu</button>
      <button type="button" :aria-pressed="draft.kind==='idea'" :disabled="busy" @click="draft.kind='idea'">Navrhnout zlepšení</button>
    </div>
    <div><label :for="fieldId">{{draft.kind==='bug' ? 'Co se nepovedlo?' : 'Co by vám usnadnilo práci?'}}</label>
      <textarea ref="field" :id="fieldId" v-model="draft.description" :rows="practice?2:3" maxlength="4000" :required="!practice" :disabled="busy"
        :placeholder="draft.kind==='bug' ? 'Popište, na co jste klikli a co se stalo.' : 'Popište, co byste změnili a proč.'"></textarea>
    </div>`,
};

export const ReportIssue = {
  components: {ReportButton, ReportFields, CaptureButton, Markup},
  inject: ["portalApi"],
  props: { page: String },
  emits: ["submitted"],
  data: () => ({
    draft: {kind: "bug", description: ""}, error: "", saved: null, preview: null, attachment: null, busy: false,
    canCapture: !!navigator.mediaDevices?.getDisplayMedia, capturing: false, context: "", diagnostics: [],
  }),
  methods: {
    open() {
      this.error = "";
      this.saved = null;
      this.context = this.page;
      this.diagnostics = [...recent];
      this.$refs.dialog.showModal();
      this.$nextTick(() => this.$refs.field?.focus());
    },
    clearImage() {
      this.attachment = null;
      this.preview = null;
    },
    async attach(file) {
      if (!file || this.busy) return;
      this.error = "";
      this.busy = true;
      try {
        if (file.size > 5 * 1024 ** 2 || !["image/jpeg","image/png","image/webp"].includes(file.type))
          throw new Error("Vyberte PNG, JPG nebo WebP do 5 MB.");
        const preview = await readImage(file);
        const image = new Image();
        image.src = preview;
        await image.decode();
        if (image.naturalWidth*image.naturalHeight > 16000000 || Math.max(image.naturalWidth,image.naturalHeight)>8192)
          throw Error("Snímek je příliš velký. Zmenšete jej na 16 megapixelů.");
        this.preview = image;
        this.attachment = file;
        await this.$nextTick();
        this.$refs.markup?.$el.scrollIntoView({block:"nearest"});
      } catch (e) {
        this.error = e.name === "EncodingError" ? "Obrázek se nepodařilo otevřít." : e.message;
      } finally { this.busy = false; }
    },
    paste(event) {
      const file = Array.from(event.clipboardData?.files || []).find(f => f.type.startsWith("image/"));
      if (!file || this.busy) return;
      event.preventDefault();
      this.attach(file);
    },
    async capture() {
      this.capturing = true;
      this.error = "";
      this.$refs.dialog.close();
      try {
        const file = await captureTab();
        if (!file) throw new Error("Pořízení snímku se nezdařilo.");
        await this.attach(file);
      } catch (e) {
        this.error = e.name === "NotAllowedError" ? "Snímek nebyl pořízen. Můžete jej nahrát ze souboru." : e.message;
      } finally {
        this.capturing = false;
        this.$refs.dialog.showModal();
      }
    },
    async send() {
      if (this.busy || !this.draft.description.trim()) return;
      this.busy = true;
      this.error = "";
      try {
        const form = new FormData();
        form.set("kind", this.draft.kind);
        form.set("description", this.draft.description.trim());
        form.set("page", this.context);
        form.set("version", release);
        form.set("diagnostics", JSON.stringify(this.diagnostics));
        if (this.attachment) form.set("image", await this.$refs.markup.file(this.attachment), "snimek");
        const result = await this.portalApi("/auth/feedback", form);
        this.saved = result.id;
        this.draft = {kind:"bug",description:""};
        this.clearImage();
        this.$emit("submitted");
        this.$nextTick(() => this.$refs.done?.focus());
      } catch (e) { this.error = e.message; }
      finally { this.busy = false; }
    },
  },
  template: `
    <report-button v-show="!capturing" @report="open()"></report-button>
    <dialog ref="dialog" class="report-dialog" :class="{'has-preview':!!preview}" aria-labelledby="report-heading" @paste="paste" @cancel="busy && $event.preventDefault()">
      <div class="dialog-head">
        <div><small class="report-context">{{context}}</small>
          <h2 id="report-heading">{{saved ? 'Děkujeme za zpětnou vazbu' : 'Zpětná vazba'}}</h2>
        </div>
        <button class="close" :disabled="busy" aria-label="Zavřít" @click="$refs.dialog.close()"><ui-icon name="close"></ui-icon></button>
      </div>
      <div v-if="saved" class="report-form" role="status"><p>Hlášení č. {{saved}} jsme předali správci PENB masteru.</p>
        <button class="primary" ref="done" @click="$refs.dialog.close()">Hotovo</button>
      </div>
      <form class="report-form" v-else @submit.prevent="send" @dragover.prevent @drop.prevent="attach($event.dataTransfer.files[0])">
        <report-fields ref="field" :draft="draft" :busy="busy"></report-fields>
        <markup v-if="preview" ref="markup" :image="preview" :disabled="busy" @remove="clearImage"></markup>
        <div v-else class="report-source">
          <div class="report-actions">
            <capture-button v-if="canCapture" :disabled="busy" @click="capture"></capture-button>
            <button type="button" :class="canCapture?'link':'primary'" :disabled="busy" @click="$refs.upload.click()"><ui-icon v-if="!canCapture" name="upload"></ui-icon>Přiložit snímek</button>
            <input hidden ref="upload" type="file" accept="image/png,image/jpeg,image/webp" @change="attach($event.target.files[0]); $event.target.value=''">
          </div>
          <small>Snímek můžete také vložit ze schránky nebo přetáhnout. Do obrázku můžete kreslit tužkou. PNG, JPG nebo WebP do 5 MB.</small>
        </div>
        <p class="report-privacy">Správce uvidí váš účet, část aplikace, verzi a kódy posledních chyb. Vynechte osobní údaje i na snímku.</p>
        <p v-if="error" class="entry-error" role="alert">{{error}}</p>
        <footer><button type="button" class="secondary" :disabled="busy" @click="$refs.dialog.close()">Zrušit</button>
          <button class="primary" :disabled="busy || !draft.description.trim()">{{draft.kind==='bug'?'Odeslat hlášení':'Odeslat podnět'}}</button></footer>
      </form>
    </dialog>`,
};

const ratings = {yes:"Ano", partly:"Částečně", no:"Ne", unsure:"Nedokážu posoudit"};

export const ResultFeedback = {
  inject: ["portalApi"],
  props: { preview:Boolean, guided:Boolean, manual:Boolean },
  emits: ["submitted"],
  data: () => ({ratings, rating:"", description:"", workflow:"", busy:false, error:"", saved:false}),
  methods: {
    async submit() {
      if (!this.rating || this.busy) return;
      this.busy = true;
      this.error = "";
      try {
        const form = new FormData();
        form.set("kind","review");
        form.set("page",this.preview ? "Ukázkový PENB" : this.manual ? "PENB · Ruční zadání" : "PENB · S AI");
        form.set("version",release);
        form.set("rating",this.rating);
        form.set("description",this.description.trim());
        form.set("workflow",this.workflow.trim());
        await this.portalApi("/auth/feedback",form);
        this.saved = true;
        this.rating = this.description = this.workflow = "";
        this.$emit("submitted");
      } catch (e) { this.error = e.message; }
      finally { this.busy = false; }
    },
  },
  template: `<details class="result-feedback" :open="guided" data-guide="feedback" tabindex="-1">
    <summary>{{saved ? 'Hodnocení odesláno' : 'Ohodnotit PENB a průběh zpracování'}}</summary>
    <div v-if="saved" role="status">
      <p>Děkujeme za zpětnou vazbu. Pomůže nám zlepšit průkaz i celý postup.</p>
      <button type="button" class="link" @click="saved=false">Přidat další hodnocení</button>
    </div>
    <form v-else @submit.prevent="submit">
      <fieldset :disabled="busy"><legend>Je podle vás průkaz v pořádku?</legend>
        <div class="rating-options">
          <label v-for="(label,id) in ratings" :key="id"><input type="radio" name="rating" v-model="rating" :value="id" required> {{label}}</label>
        </div>
      </fieldset>
      <div class="review-notes">
        <label>Co byste na průkazu zlepšili?
          <textarea v-model="description" rows="3" maxlength="4000" :disabled="busy" placeholder="Nepovinné · např. která hodnota nesedí"></textarea>
        </label>
        <label>Co by vám usnadnilo práci v aplikaci?
          <textarea v-model="workflow" rows="3" maxlength="2000" :disabled="busy" placeholder="Nepovinné · např. kde jste váhali"></textarea>
        </label>
      </div>
      <small>{{preview ? 'Toto hodnocení ukázky se skutečně odešle správci pod vaším účtem.' : 'Správce u hodnocení uvidí váš účet. Dokumenty projektu se nepřikládají.'}} Vynechte osobní údaje.</small>
      <p class="notice" role="alert" v-if="error">{{error}}</p>
      <button type="submit" class="primary" :disabled="busy||!rating">{{busy?'Odesílám…':'Odeslat hodnocení'}}</button>
    </form>
  </details>`,
};

const states = {new:"Nové", working:"V řešení", done:"Vyřešeno"};
const date = new Intl.DateTimeFormat("cs-CZ", {dateStyle:"medium", timeStyle:"short"});

export const FeedbackBoard = {
  inject: ["portalApi"],
  props: {author:String},
  emits: ["changed","account","busy"],
  data: () => ({items: [], ratings, states, kind:"", status:"", pending:false, error:"", expanded:null}),
  computed: {
    reports() { return this.author ? this.items.filter(row=>row.login===this.author) : this.items; },
    visible() {
      return this.reports.filter(row => (!this.kind || row.kind === this.kind) &&
        (!this.status || row.status === this.status));
    },
  },
  watch: {
    pending(value){ this.$emit("busy",value); },
    author(){ this.expanded=null; this.kind=""; this.status=""; },
  },
  mounted() { this.refresh(); },
  beforeUnmount() { this.$emit("busy",false); },
  methods: {
    windowLink,
    when(value) { return date.format(new Date(value)); },
    count(key) { return this.reports.filter(row => !key || row.status === key).length; },
    async refresh() {
      this.error = "";
      this.pending = true;
      try {
        const items = [];
        let batch;
        do {
          const cursor = items.length ? "?before=" + items[items.length-1].id : "";
          batch = await this.portalApi("/auth/feedback" + cursor);
          items.push(...batch);
        } while (batch.length === 100);
        this.items = items;
        this.$emit("changed");
        const target = location.hash.match(/^#hlaseni-([1-9][0-9]{0,18})$/);
        if (target && !this.author && this.$el.isConnected) {
          history.replaceState(null, "", location.pathname + location.search);
          const report = items.find(row => String(row.id) === target[1]);
          if (!report) {
            this.error = "Hlášení z odkazu už není dostupné.";
            return;
          }
          this.kind = this.status = "";
          this.expanded = report.id;
          await this.$nextTick();
          const button = document.getElementById("hlaseni-" + report.id);
          button?.focus({preventScroll:true});
          button?.scrollIntoView({block:"start"});
        }
      } catch (e) { this.error = e.message; }
      finally { this.pending = false; }
    },
    async update(row, status) {
      this.pending = true;
      this.error = "";
      try {
        await this.portalApi("/auth/feedback/" + row.id, {status});
        row.status = status;
        this.$emit("changed");
      } catch (e) { this.error = e.message; }
      finally { this.pending = false; }
    },
  },
  template: `
    <section class="feedback-board" aria-label="Zpětná vazba">
      <nav class="report-filter" aria-label="Stav hlášení">
        <button v-for="(label,key) in {'':'Vše', ...states}" :key="key" @click="status=key" :aria-pressed="status===key">{{label}} <b>{{count(key)}}</b></button>
        <select v-model="kind" aria-label="Typ hlášení">
          <option value="">Všechny typy</option><option value="bug">Chyby</option><option value="idea">Podněty</option><option value="review">Hodnocení PENB</option>
        </select>
      </nav>
      <p v-if="error" class="entry-error" role="alert">{{error}}</p>
      <p class="demo-first" v-else-if="!visible.length" role="status">{{pending ? 'Načítám hlášení…' : items.length ? 'Tomuto filtru neodpovídá žádné hlášení.' : 'Zatím tu nejsou žádné chyby ani náměty.'}}</p>
      <div v-if="visible.length" class="panel report-list">
        <article v-for="row in visible" :key="row.id">
          <button class="report-summary" :id="'hlaseni-'+row.id" @click="expanded=expanded===row.id ? null : row.id" :aria-expanded="expanded===row.id">
            <span class="report-kind" :class="row.kind">{{row.kind==='review' ? 'Hodnocení' : row.kind==='idea' ? 'Podnět' : 'Chyba'}} #{{row.id}}</span>
            <span class="report-title"><strong>{{row.rating ? 'Je průkaz v pořádku? ' + ratings[row.rating] : row.description}}</strong><small>{{row.page}} · {{row.name || 'DEMO'}} · {{when(row.created)}}</small></span>
            <span class="report-state" :class="row.status">{{states[row.status]}}</span><ui-icon name="chevron"></ui-icon>
          </button>
          <div class="report-info" v-if="expanded===row.id">
            <template v-if="row.rating">
              <strong>Co zlepšit na průkazu</strong><p>{{row.description || 'Bez poznámky'}}</p>
              <strong>Co zlepšit v aplikaci</strong><p>{{row.workflow || 'Bez poznámky'}}</p>
            </template>
            <p v-else>{{row.description}}</p>
            <small><button v-if="row.login" type="button" class="link" @click="$emit('account',row.login)">{{row.login}}</button><span v-else>DEMO</span> · Verze {{row.version}}</small>
            <code v-if="row.diagnostics.length">{{row.diagnostics.join(' · ')}}</code>
            <a v-if="row.has_image" :href="windowLink('/auth/feedback/'+row.id+'/image')" target="_blank" rel="noopener">
              <img :src="windowLink('/auth/feedback/'+row.id+'/image')" alt="Snímek obrazovky z hlášení">Otevřít snímek
            </a>
            <div class="report-actions" role="group" aria-label="Změnit stav hlášení">
              <button v-for="(label,key) in states" :key="key" :class="row.status===key ? 'primary' : 'secondary'"
                :disabled="pending" :aria-pressed="row.status===key" @click="update(row,key)">{{label}}</button>
            </div>
          </div>
        </article>
      </div>
    </section>`,
};
