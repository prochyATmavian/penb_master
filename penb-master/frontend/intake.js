import { windowFetch } from "./session.js";
const Engine = window.SpeechRecognition || window.webkitSpeechRecognition;
let listening;

export const VoiceInput = {
  props: ["disabled"],
  emits: ["words"],
  data: () => ({ active: false, message: "", rec: null }),
  beforeUnmount() { this.stop(); },
  methods: {
    stop() {
      if (this.rec) {
        this.rec.onresult = null;
        this.rec.abort();
        this.rec = null;
      }
      if (listening === this) listening = null;
      this.active = false;
    },
    toggle() {
      this.message = "";
      if (this.active) { this.rec.stop(); return; }
      if (!Engine) {
        this.message = "Použijte mikrofon na systémové klávesnici nebo diktování v nastavení počítače.";
        return;
      }
      listening?.stop();
      const rec = new Engine();
      rec.lang = "cs-CZ";
      rec.continuous = true;
      rec.interimResults = false;
      rec.onresult = e => {
        for (let i=e.resultIndex; i<e.results.length; i++) {
          if (e.results[i].isFinal) this.$emit("words", e.results[i][0].transcript.trim());
        }
      };
      rec.onerror = e => { if (e.error !== "aborted") this.message = e.error === "not-allowed"
        ? "Pro diktování povolte mikrofon v nastavení prohlížeče." : "Diktování bylo přerušeno. Zkuste to znovu."; };
      rec.onend = () => { if (this.rec === rec) { this.rec = null; this.active = false; if (listening === this) listening = null; } };
      this.rec = rec;
      try { rec.start(); this.active = true; listening = this; }
      catch { this.stop(); this.message = "Mikrofon se nepodařilo spustit."; }
    },
  },
  template: `<span class="voice-control"><button type="button" class="link" :aria-pressed="active" :disabled="disabled" @click="toggle">{{active?'Ukončit diktování':'Diktovat'}}</button><small v-if="message" role="status">{{message}}</small></span>`,
};

async function request(path, options = {}) {
  const response = await windowFetch(path, {cache:"no-store", ...options});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const err = Error(typeof data.detail === "string" ? data.detail : response.status === 413
      ? "Balíček je příliš velký." : "Požadavek se nezdařil. Zkontrolujte připojení a zkuste to znovu.");
    err.status = response.status;
    throw err;
  }
  return data;
}

const Attachments = {
  props: ["slotKey", "files", "label"],
  emits: ["add", "remove", "download"],
  computed: { entries() { return this.files.filter(f => f.slot === this.slotKey); } },
  methods: {
    add(event) {
      this.$emit("add", this.slotKey, Array.from(event.target.files));
      event.target.value = "";
    },
  },
  template: `<div class="survey-attachments">
    <label class="survey-upload"><span>Přiložit štítek zařízení</span>
      <input type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.webp,.heic,.heif,.docx,.txt"
        :aria-label="'Přidat přílohu – '+label" @change="add"></label>
    <ul v-if="entries.length"><li v-for="file in entries" :key="file.key||file.id">
      <button type="button" class="link filename" :aria-label="'Stáhnout '+file.name" @click="$emit('download',file)">{{file.name}}</button>
      <button type="button" class="link" :aria-label="'Odebrat '+file.name" @click="$emit('remove',file)">Odebrat</button>
    </li></ul></div>`,
};

const BuildingDocuments = {
  props: ["files", "settings"],
  emits: ["add", "remove", "download", "classify"],
  data: () => ({over:false}),
  computed: {
    documents() { return this.files.filter(f => f.slot === "general"); },
    usedBytes() { return this.files.reduce((sum, f) => sum + f.size, 0); },
  },
  methods: {
    picked(event) {
      this.$emit("add", "general", Array.from(event.target.files));
      event.target.value = "";
    },
    dropped(event) {
      this.over = false;
      this.$emit("add", "general", Array.from(event.dataTransfer.files));
    },
    mb(bytes) { return Number((bytes / 1024**2).toFixed(1)).toLocaleString("cs-CZ"); },
  },
  template: `<fieldset class="building-docs">
    <legend>Dokumentace k budově</legend>
    <p>Přiložte půdorysy, řezy, skladby konstrukcí, technické zprávy, fotografie nebo 3D model. Po odevzdání je specialista najde společně s vašimi odpověďmi.</p>
    <label class="building-upload" :class="{over}" @dragover.prevent="over=true" @dragleave.prevent="over=false" @drop.prevent="dropped">
      <strong>Vybrat dokumenty</strong><span>nebo sem přetáhnout soubory</span>
      <input type="file" multiple :accept="settings.formats.join(',')" aria-label="Nahrát dokumentaci k budově" @change="picked">
    </label>
    <small>PDF, Word (DOCX), fotografie, IFC, SketchUp a text. Jeden soubor do {{mb(settings.max_file)}} MB.</small>
    <ul v-if="documents.length" class="building-files">
      <li v-for="f in documents" :key="f.id || f.key">
        <button type="button" class="link filename" :aria-label="'Stáhnout '+f.name" @click="$emit('download',f)">{{f.name}}</button>
        <select :aria-label="'Druh podkladu – '+f.name" :value="f.role || 'auto'"
          @change="$emit('classify',f,$event.target.value)">
          <option v-for="(label,id) in settings.types" :key="id" :value="id">{{label}}</option>
        </select>
        <button type="button" class="link" :aria-label="'Odebrat '+f.name" @click="$emit('remove',f)">Odebrat</button>
      </li>
    </ul>
    <small aria-live="polite">Celý dotazník včetně štítků · {{files.length}} / {{settings.max_files}} souborů · {{mb(usedBytes)}} / {{mb(settings.max_bytes)}} MB</small>
  </fieldset>`,
};

export const IntakeForm = {
  components: {VoiceInput, Attachments, BuildingDocuments},
  props: ["token", "pid", "preview", "prefix"],
  emits: ["done", "close", "saved"],
  data: () => ({ fields: {}, pickers: {}, documentSettings: null, attachmentError: "", answers: {}, files: [], version: 0, savedAt: null,
    pending: false, sent: false, error: "", notice: "", conflict: false, dirty: false, sequence: 0, baseline: {}, savedRoles: {}, disagreements: {} }),
  mounted() {
    if (this.preview) {
      this.fields = this.preview.fields;
      this.pickers = this.preview.pickers;
      this.documentSettings = this.preview.documents;
      const draft = this.preview.draft;
      this.restore({...draft, answers:JSON.parse(JSON.stringify(draft.answers)), files:draft.files.map(f => ({...f}))});
      this.sequence = this.files.reduce((n, file) => Math.max(n, file.key), 0);
      return;
    }
    this.open();
    window.addEventListener("beforeunload", this.warnUnload);
  },
  beforeUnmount() { window.removeEventListener("beforeunload", this.warnUnload); },
  methods: {
    elementId(id) { return (this.prefix || "") + id; },
    path(publicPath, suffix = "") {
      return this.token ? "/intake/"+publicPath : "/studio/projects/"+this.pid+"/intake"+suffix;
    },
    options() {
      return this.token ? {credentials:"omit", headers:{"X-Penb-Intake":this.token}} : {};
    },
    jsonOptions(body) {
      const o = this.options();
      return {...o, method:"POST", headers:{...o.headers, "Content-Type":"application/json"}, body:JSON.stringify(body)};
    },
    restore(draft) {
      this.version = draft.version;
      this.savedAt = draft.saved_at;
      this.answers = Object.fromEntries(Object.keys(this.fields).map(k =>
        [k, draft.answers[k] || {text:"", picks:{}, unknown:false}]));
      this.baseline = JSON.parse(JSON.stringify(this.answers));
      this.disagreements = {};
      this.savedRoles = Object.fromEntries(draft.files.map(f => [f.id, f.role || "auto"]));
      this.files = draft.files;
      this.dirty = this.conflict = false;
    },
    async open() {
      this.pending = true;
      this.error = this.notice = "";
      try {
        const result = await request(this.path("open"), this.token ? this.jsonOptions({}) : {});
        this.fields = result.fields;
        this.pickers = result.pickers;
        this.documentSettings = result.documents;
        this.restore(result.draft);
      } catch (e) { this.error = e.message; }
      finally { this.pending = false; }
    },
    describe(value) {
      if (value.unknown) return "Nevím";
      return [...Object.values(value.picks).filter(Boolean), value.text].filter(Boolean).join(" · ") || "Bez odpovědi";
    },
    async reconcile() {
      this.pending = true;
      try {
        const {draft} = await request(this.path("open"), this.token ? this.jsonOptions({}) : {});
        const local = this.answers;
        const previous = this.baseline;
        const kept = this.files.filter(f => f.id).map(f => f.id);
        const pending = this.files.filter(f => f.file);
        const newestIds = new Set(draft.files.map(f => f.id));
        const oldRoles = this.savedRoles;
        const localRoles = Object.fromEntries(this.files.filter(f => f.id).map(f => [f.id, f.role || "auto"]));
        this.restore(draft);
        // Keep both contributors' additions. A removal by either contributor wins.
        this.files = this.files.filter(f => !(f.id in oldRoles) || kept.includes(f.id)).concat(pending);
        const contested = [];
        for (const f of this.files) {
          if (f.slot !== "general" || !(f.id in oldRoles) || oldRoles[f.id] === localRoles[f.id]) continue;
          if ((f.role || "auto") === oldRoles[f.id]) f.role = localRoles[f.id];
          else if (f.role !== localRoles[f.id]) contested.push(f.name);
        }
        for (const k of Object.keys(this.fields)) {
          const clean = v => JSON.stringify([v.unknown, v.text.trim(),
            ...(this.pickers[k] || []).map(g => v.picks[g.key] || "")]);
          if (clean(local[k]) === clean(previous[k]) || clean(local[k]) === clean(this.answers[k])) continue;
          if (clean(this.answers[k]) !== clean(previous[k])) this.disagreements[k] = this.answers[k];
          this.answers[k] = local[k];
        }
        this.error = "";
        this.dirty = true;
        this.notice = Object.keys(this.disagreements).length ? "Vyberte odpověď u označených otázek." :
          "Změny jsou sloučené. Zkontrolujte je a dotazník uložte.";
        if (contested.length) this.notice += " Zkontrolujte poslední uložené zařazení: " + contested.join(", ") + ".";
        if (kept.some(id => !newestIds.has(id))) this.notice += " Druhý účastník mezitím odebral přílohu.";
      } catch(e) { this.error = e.message; }
      finally { this.pending = false; }
    },
    resolve(k, useShared) {
      if (useShared) this.answers[k] = this.disagreements[k];
      delete this.disagreements[k];
      this.changed();
    },
    changed() { this.dirty = true; this.notice = ""; },
    warnUnload(e) { if (this.dirty) { e.preventDefault(); e.returnValue = ""; } },
    canDiscard() { return !this.dirty || window.confirm("Zahodit vaše neuložené úpravy?"); },
    add(slot, list) {
      if (this.pending) return;
      this.attachmentError = "";
      const limits = this.documentSettings;
      const formats = slot === "general" ? limits.formats : [".pdf",".jpg",".jpeg",".png",".webp",".heic",".heif",".docx",".txt"];
      const invalid = list.find(f => !f.size || f.size > limits.max_file || !formats.includes(f.name.slice(f.name.lastIndexOf(".")).toLowerCase()));
      if (invalid) {
        this.attachmentError = "Soubor „" + invalid.name + "“ nelze přidat. Zkontrolujte formát a velikost.";
      } else if (this.files.length + list.length > limits.max_files ||
          [...this.files,...list].reduce((n,f)=>n+f.size,0) > limits.max_bytes) {
        this.attachmentError = `Celý balíček může mít nejvýše ${limits.max_files} souborů a ${limits.max_bytes/1024**2} MB.`;
      }
      if (this.attachmentError) {
        this.$nextTick(() => this.$refs.fileIssue?.focus());
        return;
      }
      for (const file of list) this.files.push({key:++this.sequence, slot, name:file.name, size:file.size, file});
      if (list.length) this.changed();
    },
    classify(file, role) { file.role = role; this.changed(); },
    remove(file) { this.attachmentError = ""; this.files = this.files.filter(f => f !== file); this.changed(); },
    async download(file) {
      try {
        let blob = file.file;
        if (!blob) {
          const resp = await windowFetch(this.path("file","/file"), this.jsonOptions({id:file.id}));
          if (!resp.ok) throw Error("Přílohu nelze načíst. Ověřte aktuální verzi dotazníku.");
          blob = await resp.blob();
        }
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = file.name; a.click();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
      } catch(e) { this.error = e.message; }
    },
    stamp() { return new Date(this.savedAt).toLocaleString("cs-CZ", {dateStyle:"short", timeStyle:"short"}); },
    async persist(action) {
      if (this.pending || this.conflict || Object.keys(this.disagreements).length) return;
      this.error = this.notice = "";
      if (this.preview) {
        this.dirty = false;
        this.savedAt = new Date().toISOString();
        this.notice = "Uloženo jen pro tuto ukázku.";
        this.$emit("saved", {answers:JSON.parse(JSON.stringify(this.answers)), files:this.files.map(f => ({...f})),
          saved_at:this.savedAt, version:0});
        if (action === "submit") this.$emit("done");
        return;
      }
      const values = {};
      for (const [k,v] of Object.entries(this.answers)) {
        const picks = Object.fromEntries(Object.entries(v.picks).filter(([,x]) => x));
        values[k] = {...v, picks};
        if (action === "submit" && !v.unknown && !v.text.trim() && !Object.keys(picks).length &&
            !(this.pickers[k] || []).some(g => this.files.some(f => f.slot === g.key))) {
          this.error = "Doplňte odpověď nebo zvolte „Nevím“. " + this.fields[k];
          this.$refs.form.querySelector("#"+this.elementId("survey-"+k))?.focus();
          return;
        }
      }
      this.pending = true;
      try {
        const body = new FormData();
        body.set("action",action); body.set("version",String(this.version));
        body.set("answers", JSON.stringify(values));
        body.set("keep",JSON.stringify(this.files.filter(f=>f.id).map(f=>
          f.slot==="general" ? {id:f.id, role:f.role || "auto"} : f.id)));
        for (const f of this.files) if (f.file) body.append(f.slot==="general" ? "building."+(f.role || "auto") : "file."+f.slot,f.file);
        const result = await request(this.path("submit"), {...this.options(), method:"POST", body});
        if (action === "save") {
          this.restore(result.draft);
          this.notice = "Rozpracovaný dotazník byl uložen.";
          this.$emit("saved");
        } else {
          this.dirty = false;
          this.sent = true;
          this.$emit("done");
        }
      } catch(e) {
        this.error = e.message;
        this.conflict = e.status === 409 && e.message.includes("novější verzi");
      } finally { this.pending = false; }
    },
  },
  template: `<section class="survey-form">
    <h1 v-if="token || preview" data-guide="handoff" tabindex="-1">Vstupní dotazník k budově</h1>
    <p v-if="sent" role="status"><strong>Dotazník byl odevzdán.</strong> Specialista má odpovědi a přílohy v podkladech projektu.</p>
    <p v-if="!Object.keys(fields).length && error" class="notice" role="alert">{{error}}</p>
    <form v-if="!sent && Object.keys(fields).length" ref="form" @submit.prevent="persist('submit')">
      <p>Vyberte odpověď nebo ji napište vlastními slovy. Co nevíte, můžete nechat na později.</p>
      <p class="survey-meta" v-if="savedAt">Poslední uložení {{stamp()}}</p>
      <fieldset :disabled="pending">
        <building-documents :files="files" :settings="documentSettings" @add="add" @classify="classify"
          @remove="remove" @download="download"></building-documents>
        <p v-if="attachmentError" ref="fileIssue" class="notice" role="alert" tabindex="-1">{{attachmentError}}</p>
        <fieldset v-for="(label,k) in fields" :key="k" class="survey-question">
          <legend>{{label}}</legend>
          <div class="survey-merge" v-if="disagreements[k]" role="group" aria-label="Vyřešit souběžnou úpravu">
            <strong>Oba jste upravili tuto odpověď.</strong>
            <p>Vaše úprava · {{describe(answers[k])}}</p>
            <p>Poslední uložená · {{describe(disagreements[k])}}</p>
            <div class="survey-options"><button type="button" class="secondary" @click="resolve(k,false)">Použít moji</button>
              <button type="button" class="secondary" @click="resolve(k,true)">Použít uloženou</button></div>
          </div>
          <div v-if="pickers[k]" class="survey-pickers">
            <div v-for="g in pickers[k]" :key="g.key">
              <label :for="elementId('picker-'+g.key)">{{g.label}}</label>
              <select :id="elementId('picker-'+g.key)" :value="answers[k].picks[g.key]||''" :disabled="answers[k].unknown"
                @change="answers[k].picks[g.key]=$event.target.value;changed()">
                <option value="">Vyberte možnost</option><option v-for="v in g.choices" :key="v">{{v}}</option>
              </select>
              <attachments v-if="g.equipment" :slot-key="g.key" :label="g.label" :files="files"
                @add="add" @remove="remove" @download="download"></attachments>
            </div>
          </div>
          <label class="survey-detail" :for="elementId('survey-'+k)">{{k==='address'?'Adresa budovy':'Vlastní odpověď nebo doplnění'}}</label>
          <textarea :id="elementId('survey-'+k)" v-model="answers[k].text" :disabled="answers[k].unknown" :rows="k==='address'?1:2"
            maxlength="3000" @input="changed"></textarea>
          <div class="survey-options"><label><input type="checkbox" v-model="answers[k].unknown" @change="changed"> Nevím</label>
            <voice-input v-if="!answers[k].unknown" @words="answers[k].text=[answers[k].text,$event].filter(Boolean).join(' ').slice(0,3000);changed()"></voice-input></div>
        </fieldset>
        <p v-if="error" class="notice" role="alert">{{error}}</p>
        <button v-if="conflict" type="button" class="secondary" @click="reconcile()">Sloučit s uloženou verzí</button>
        <div class="survey-actions">
          <p>Uložené odpovědi může doplnit zákazník i specialista. Odevzdáním se uzavřou a přidají k podkladům.</p>
          <div class="survey-options">
            <button type="button" class="secondary" :disabled="conflict || Object.keys(disagreements).length>0" @click="persist('save')">Uložit rozpracované</button>
            <button type="submit" class="primary" :disabled="conflict || Object.keys(disagreements).length>0">Odevzdat dotazník</button>
            <button v-if="!token && !preview" type="button" class="link" @click="canDiscard() && $emit('close')">Zavřít</button>
          </div>
          <span role="status">{{pending?'Ukládám…':notice || (dirty?'Máte neuložené změny.':'')}}</span>
        </div>
      </fieldset>
    </form></section>`,
};

export const IntakePanel = {
  components: {IntakeForm}, props:["doc"], emits:["saved"],
  data:()=>({edit:false, url:"", error:"", copied:false, pending:false}),
  computed:{received(){return this.doc.evidence?.some(a=>a.studio_intake);}},
  mounted(){ this.timer=setInterval(()=>{if(this.doc.intake_invited && !this.edit && !this.received && !document.hidden) this.$emit("saved");},15000); },
  beforeUnmount(){ clearInterval(this.timer); },
  methods:{
    async link(revoke=false) {
      this.pending=true; this.error=""; this.copied=false;
      try {
        const result=await request("/studio/projects/"+this.doc.id+"/intake/"+(revoke?"revoke":"link"),{
          method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});
        this.url=result.token ? location.origin+"/#dotaznik="+result.token : ""; this.$emit("saved");
      } catch(e){this.error=e.message;}
      finally {this.pending=false;}
    },
    async copy(){try {await navigator.clipboard.writeText(this.url); this.copied=true;}
      catch {this.$refs.url.select();}},
  },
  template:`<section class="survey-panel"><h3>Vstupní dotazník</h3>
    <p v-if="received">Odevzdané odpovědi i dokumentaci najdete mezi podklady projektu. Rozbor podkladů připraví otázky ke zbývajícím údajům.</p>
    <template v-else><p v-if="doc.intake_saved_at">Dotazník je rozpracovaný. Před spuštěním rozboru ho můžete společně dokončit a odevzdat.</p><p v-else>Dotazník vyplňte sami, nebo pošlete odkaz zákazníkovi. Může vám předem dodat dokumentaci a fotky.</p>
      <div v-if="!edit" class="survey-options"><button class="secondary" @click="edit=true">{{doc.intake_saved_at?'Pokračovat ve vyplňování':'Vyplnit zde'}}</button>
        <button class="link" :disabled="pending" @click="link()">{{doc.intake_invited?'Nahradit odkaz':'Připravit odkaz pro zákazníka'}}</button></div>
      <div v-if="doc.intake_invited && !url" class="survey-options"><small>Zákaznický odkaz je aktivní.</small><button class="link" :disabled="pending" @click="link(true)">Zrušit odkaz</button></div>
      <div v-if="url" class="survey-share"><label>Odkaz ke společnému vyplnění · platí 14 dní<input readonly ref="url" :value="url" @focus="$event.target.select()"></label>
        <div class="survey-options"><button class="secondary" @click="copy">{{copied?'Zkopírováno':'Kopírovat odkaz'}}</button>
        <button class="link" :disabled="pending" @click="link(true)">Zrušit odkaz</button></div></div>
      <intake-form v-if="edit" :pid="doc.id" @saved="$emit('saved')" @close="edit=false" @done="edit=false; $emit('saved')"></intake-form>
      <p v-if="error" class="notice" role="alert">{{error}}</p></template></section>`,
};
