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

export const ReportButton = {
  emits:["report"],
  template: `<button class="report-button" aria-haspopup="dialog" aria-label="Nahlásit chybu nebo podnět" title="Nahlásit chybu nebo podnět" @click="$emit('report')">
      <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="6" width="10" height="14" rx="5"/><path d="M7 11h10M10 6 8 3m6 3 2-3M4 6l3 3m10 0 3-3M3 13h4m10 0h4M4 20l3-3m10 0 3 3m-8-9v9"/></svg><span>Nahlásit chybu nebo podnět</span>
    </button>`,
};

export const ReportIssue = {
  components: {ReportButton},
  inject: ["portalApi"],
  props: { page: String },
  emits: ["submitted"],
  data: () => ({
    kind: "bug", description: "", error: "", saved: null, preview: "", attachment: null, busy: false,
    canCapture: !!navigator.mediaDevices?.getDisplayMedia, capturing: false, context: "", diagnostics: [],
  }),
  methods: {
    open(page) {
      this.error = "";
      this.saved = null;
      this.context = page || this.page;
      this.diagnostics = [...recent];
      this.$refs.dialog.showModal();
      this.$nextTick(() => this.$refs.field?.focus());
    },
    clearImage() {
      this.attachment = null;
      this.preview = "";
    },
    async attach(file) {
      if (!file) return;
      this.error = "";
      this.busy = true;
      try {
        if (file.size > 5 * 1024 ** 2 || !["image/jpeg","image/png","image/webp"].includes(file.type))
          throw new Error("Vyberte PNG, JPG nebo WebP do 5 MB.");
        const preview = await readImage(file);
        const image = new Image();
        image.src = preview;
        await image.decode();
        this.preview = preview;
        this.attachment = file;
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
      if (this.busy || !this.description.trim()) return;
      this.busy = true;
      this.error = "";
      try {
        const form = new FormData();
        form.set("kind", this.kind);
        form.set("description", this.description.trim());
        form.set("page", this.context);
        form.set("version", release);
        form.set("diagnostics", JSON.stringify(this.diagnostics));
        if (this.attachment) form.set("image", this.attachment, "snimek");
        const result = await this.portalApi("/auth/feedback", form);
        this.saved = result.id;
        this.description = "";
        this.kind = "bug";
        this.clearImage();
        this.$emit("submitted");
        this.$nextTick(() => this.$refs.done?.focus());
      } catch (e) { this.error = e.message; }
      finally { this.busy = false; }
    },
  },
  template: `
    <report-button v-show="!capturing" @report="open()"></report-button>
    <dialog ref="dialog" class="report-dialog" aria-labelledby="report-heading" @paste="paste" @cancel="busy && $event.preventDefault()">
      <div class="dialog-head"><h2 id="report-heading">{{saved ? 'Děkujeme za zpětnou vazbu' : 'Nahlásit chybu nebo podnět'}}</h2>
        <button class="close" :disabled="busy" aria-label="Zavřít" @click="$refs.dialog.close()"><ui-icon name="close"></ui-icon></button>
      </div>
      <div v-if="saved" class="report-form" role="status"><p>Hlášení č. {{saved}} jsme předali správci PENB master.</p>
        <button class="primary" ref="done" @click="$refs.dialog.close()">Hotovo</button>
      </div>
      <form class="report-form" v-else @submit.prevent="send">
        <fieldset><legend>Typ hlášení</legend>
          <label><input type="radio" name="kind" value="bug" v-model="kind"> Chyba</label>
          <label><input type="radio" name="kind" value="idea" v-model="kind"> Podnět</label>
        </fieldset>
        <div><label for="report-body">{{kind==='bug' ? 'Co se stalo?' : 'Co bychom mohli zlepšit?'}}</label>
          <textarea ref="field" id="report-body" v-model="description" rows="4" maxlength="4000" required :placeholder="kind==='bug' ? 'Co jste dělali, co jste čekali a co se stalo místo toho?' : 'Co by vám při práci pomohlo?'"></textarea>
          <small>S hlášením odešleme účet, místo v aplikaci ({{context}}), verzi aplikace a kódy posledních chyb.</small>
        </div>
        <div v-if="preview" class="report-preview"><img :src="preview" alt="Přiložený snímek"><button class="link" type="button" @click="clearImage" :disabled="busy">Odebrat snímek</button></div>
        <div v-else>
          <div class="report-actions"><button type="button" v-if="canCapture" class="secondary" :disabled="busy" @click="capture">Vyfotit tuto kartu</button>
            <button type="button" class="secondary" :disabled="busy" @click="$refs.upload.click()">Nahrát obrázek</button>
            <input hidden ref="upload" type="file" accept="image/png,image/jpeg,image/webp" @change="attach($event.target.files[0]); $event.target.value=''">
          </div>
          <small>Volitelně vložte snímek ze schránky nebo nahrajte obrázek do 5 MB. Před odesláním zakryjte osobní údaje.</small>
        </div>
        <p v-if="error" class="entry-error" role="alert">{{error}}</p>
        <footer><button type="button" class="secondary" :disabled="busy" @click="$refs.dialog.close()">Zrušit</button>
          <button class="primary" :disabled="busy || !description.trim()">Odeslat hlášení</button></footer>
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
  emits: ["home", "changed"],
  data: () => ({items: [], ratings, states, kind:"", status:"", pending:false, error:"", expanded:null}),
  computed: {
    visible() {
      return this.items.filter(row => (!this.kind || row.kind === this.kind) &&
        (!this.status || row.status === this.status));
    },
  },
  mounted() { this.refresh(); },
  methods: {
    windowLink,
    when(value) { return date.format(new Date(value)); },
    count(key) { return this.items.filter(row => !key || row.status === key).length; },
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
    <section class="project-home feedback-board" aria-labelledby="project-title">
      <button class="link return-projects" @click="$emit('home')"><ui-icon name="back"></ui-icon>Moje projekty</button>
      <div class="home-top"><h1 id="project-title">Zpětná vazba</h1>
        <button class="secondary" :disabled="pending" @click="refresh"><ui-icon name="repeat"></ui-icon>Obnovit</button>
      </div>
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
          <button class="report-summary" @click="expanded=expanded===row.id ? null : row.id" :aria-expanded="expanded===row.id">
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
            <small>{{row.login || 'DEMO'}} · Verze {{row.version}}</small>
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
