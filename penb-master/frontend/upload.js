import { VoiceInput } from "./intake.js?v=7";

const formats = ".pdf,.docx,.txt,.md,.jpg,.jpeg,.png,.webp,.heic,.heif,.ifc,.skp,.skb";

export function elapsedText(ms) {
  if (!Number.isFinite(ms)) return "—";
  const seconds = Math.max(0, Math.floor(ms / 1000));
  const minutes = Math.floor(seconds / 60);
  const parts = [String(minutes % 60).padStart(2, "0"), String(seconds % 60).padStart(2, "0")];
  if (minutes >= 60) parts.unshift(String(Math.floor(minutes / 60)));
  return parts.join(":");
}

// Real projects supply job metrics. Only the demo generates its own timeline.
export const AnalysisPanel = {
  props: {
    elapsed:String, eta:String, analysis:Object, message:String, running:Boolean, busy:Boolean,
    unit:{type:String, default:"Zpracované strany"},
    stopLabel:{type:String, default:"Zastavit rozbor"},
  },
  emits:["stop"],
  template: `<section class="analysis-panel" aria-label="Průběh rozboru">
    <div class="analysis-metrics">
      <div><small>Uplynulý čas</small><strong>{{elapsed}}</strong></div>
      <div v-if="running"><small>Odhad zbývajícího času</small><strong>{{eta}}</strong></div>
      <div v-if="analysis"><small>{{unit}}</small><strong>{{analysis.done}} <span>/ {{analysis.total}}</span></strong></div>
    </div>
    <progress v-if="analysis?.total" :value="analysis.done" :max="analysis.total" :aria-label="unit"></progress>
    <p v-else-if="running" role="status">{{message}}</p>
    <button v-if="running" type="button" class="link stop" @click="$emit('stop')" :disabled="busy">{{stopLabel}}</button>
  </section>`,
};

export const DocumentPicker = {
  props: ["busy", "hasFiles", "description", "noteOpen", "noteId"],
  emits: ["files", "toggle"],
  data: () => ({over:false, accept:formats}),
  methods: {
    selectFiles(e) {
      this.$emit("files", [...e.target.files]);
      e.target.value = "";
    },
    drop(e) {
      this.over = false;
      if (!this.busy) this.$emit("files", [...e.dataTransfer.files]);
    },
  },
  template: `<div class="intake" :class="{'has-files':hasFiles}">
  <label class="picker" data-guide="upload" tabindex="-1" :class="{over}" @dragover.prevent="over=true" @dragleave.prevent="over=false" @drop.prevent="drop">
    <span class="upload-copy">
      <strong v-if="over">Pusťte soubory zde</strong>
      <strong v-else>Přetáhněte sem podklady k budově</strong>
      <small>PDF, DOCX, fotografie, IFC, SketchUp a text · až 100 MB na soubor</small>
      <span class="primary upload-action" aria-hidden="true"><ui-icon name="upload"></ui-icon>Nahrát soubory</span>
    </span>
    <input type="file" multiple :accept="accept" :disabled="busy" @change="selectFiles" aria-label="Nahrát soubory" />
  </label>
  <button class="note-toggle" @click="$emit('toggle')" :aria-expanded="noteOpen" :aria-controls="noteId">
    <ui-icon name="note"></ui-icon>{{description.trim()?'Upravit popis':'Přidat popis'}}<ui-icon class="expand-icon" name="chevron"></ui-icon>
  </button>
  <slot></slot>
</div>`,
};

export function newPractice() {
  return {files:[], description:"", answer:"", saved:"", cooling:"", yearRound:"", customer:null, received:false, extra:false, downloaded:false};
}

// Keep just the names after selection. No upload, project or analysis in a replay.
export const PracticeUpload = {
  components: { DocumentPicker, VoiceInput },
  props: ["draft", "noteId"],
  data: () => ({noteOpen:false, dictating:false, error:""}),
  methods: {
    select(files) {
      this.error = "";
      const list = this.draft.files;
      if (list.length + files.length + (this.draft.customer?.files.length || 0) > 60) this.error = "Vyberte nejvýše 60 souborů.";
      else if (files.some(f => !f.size || f.size > 100*1024**2 || !formats.split(",").includes(f.name.slice(f.name.lastIndexOf(".")).toLowerCase())))
        this.error = "Zkontrolujte formát a velikost souborů.";
      else list.push(...files.map(f => f.name));
    },
  },
  template: `<div class="practice-upload">
    <document-picker :has-files="draft.files.length" :description="draft.description" :note-open="noteOpen"
      :note-id="noteId" @toggle="noteOpen=!noteOpen" @files="select"><slot></slot></document-picker>
    <div v-if="noteOpen" :id="noteId" class="note-body">
      <label>Popis budovy<textarea rows="4" v-model="draft.description" placeholder="Popište budovu, její využití a způsob vytápění…"></textarea></label>
      <div class="row"><voice-input :text="draft.description" @words="draft.description=$event" @busy="dictating=$event"></voice-input>
        <button class="secondary" @click="noteOpen=false" :disabled="dictating || !draft.description.trim()">Uložit popis</button></div>
    </div>
    <p v-if="error" class="notice" role="alert">{{error}}</p>
    <p class="practice-meta" role="status">Ukázka · Soubory a popis zůstanou jen v tomto okně.</p>
    <ul class="practice-files" v-if="draft.received && draft.customer?.files.length">
      <li v-for="f in draft.customer.files" :key="f.key"><span>{{f.name}}</span><small>Z dotazníku</small></li>
    </ul>
    <ul class="practice-files" v-if="draft.files.length"><li v-for="(name,i) in draft.files" :key="i">
      <span>{{name}}</span><button class="link" :aria-label="'Odebrat '+name" @click="draft.files.splice(i,1)">Odebrat</button>
    </li></ul>
  </div>`,
};
