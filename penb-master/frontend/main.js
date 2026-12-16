import { AccountMenu } from "./account.js?v=1";
import { requestMessage } from "./request-error.js?v=1";
import { AnalysisPanel, DocumentPicker, elapsedText } from "./upload.js?v=5";
import { windowFetch, windowLink, newWindowSession } from "./session.js?v=2";
import { WelcomeGuide } from "./guide.js?v=22";
import { ReportIssue, ResultFeedback, recordIssue } from "./pilot.js?v=11";
import { AdminBoard, projectPhase } from "./admin.js?v=7";
import { AdminProject, adminProjectPath } from "./admin-project.js?v=3";
import { createApp, markRaw } from "vue";
import { IntakeForm, IntakePanel, VoiceInput } from "./intake.js?v=8";
import { DemoProject, ProjectHome, ProjectModeSwitch, loadDemo } from "./demo.js?v=20";
import { ResultOverview } from "./results.js?v=1";
import { Specialist } from "./specialist.js?v=16";
import { QuestionRow, questionGroup, questionText } from "./questions.js?v=5";
import { VariantSelect, BuildingPanel } from "./building.js?v=4";
import { HeatedRooms } from "./heated.js?v=1";
import { Catalogue, loadPresets } from "./catalogue.js?v=3";

const privacyVersion = "2026-12-14.3";
const steps = ["Podklady", "Doplnění údajů", "Výpočet", "Výsledek"];
const manualQuery = (own, detailed, fromExtraction) =>
  "own=" + own + "&detailed=" + detailed + "&from_extraction=" + fromExtraction;
const collections = {
  plans: ["Výkresy a skeny", "plan"],
  photos: ["Fotografie", "photo"],
  documents: ["Dokumenty", "file"],
  models: ["3D modely", "cube"],
  images: ["Obrázky", "photo"],
  notes: ["Popisy", "note"],
};
function category(file) {
  if (["sketchup", "ifc"].includes(file.kind)) return "models";
  if (file.kind === "floorplan" || ["floorplan","section"].includes(file.studio_role)) return "plans";
  if (file.kind === "photo" || file.studio_role === "photo") return "photos";
  if (file.studio_role === "description") return "notes";
  return /\.(jpe?g|png|heic|heif|webp)$/i.test(file.filename) ? "images" : "documents";
}
const projectDate = new Intl.DateTimeFormat("cs-CZ", { dateStyle: "medium", timeStyle: "short" });
// When preparation fails, the server reopens the questionnaire for corrections.
const stages = {
  upload: [1, "Dokumentace budovy"],
  analyzing: [1, "Rozbor dokumentace", "Přebíráme doložené údaje pro zadání výpočtu a dotazník."],
  analysis_failed: [1, "Dokumentace budovy"],
  questions: [2, "Doplnění údajů", "Vyplňte zbývající otázky nebo otevřete ruční zadání."],
  preparing: [3, "Příprava zadání výpočtu", "Odpovědi a doložené údaje se převádějí do zadání pro výpočet."],
  prepare_failed: [2, "Kontrola dotazníku", "Projděte hlášení z kontroly a upravte potřebné údaje."],
  ready: [3, "Připraveno k výpočtu", "Zadání bylo ověřeno. Můžete spustit výpočet PENB."],
  working_ready: [3, "Připraveno k hodinovému srovnání", "Zadání pracovní varianty je připravené k výpočtu."],
  calculating: [3, "Probíhá výpočet", "Výpočtové jádro zpracovává zadání a sestavuje výstupy."],
  calculate_failed: [3, "Výpočet přerušen", "Zkontrolujte hlášení výpočtu před dalším pokusem."],
  working_calculate_failed: [3, "Srovnávací výpočet přerušen", "Zkontrolujte hlášení pracovní varianty před dalším pokusem."],
  result: [4, "Výsledek výpočtu"],
};
let detailedSchema;
async function catalogueScope(login) {
  // Avoid putting an e-mail in a storage key on a shared browser.
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(login));
  return Array.from(new Uint8Array(hash), x => x.toString(16).padStart(2, "0")).join("");
}
const formatter = new Intl.NumberFormat("cs-CZ", { maximumFractionDigits: 2 });
async function api(path, body) {
  const options = { cache: "no-store" };
  if (body !== undefined) {
    options.method = "POST";
    if (body instanceof FormData) {
      options.body = body;
    } else {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
  }
  const entering = ["/auth/login", "/auth/demo", "/auth/register"].includes(path);
  const r = await windowFetch(path, options).catch(() => {
    if (entering) throw Error("Server není dostupný. Zkontrolujte připojení a zkuste to znovu.");
    throw Error(requestMessage(0,null,body!==undefined));
  });
  if (!r.ok) {
    if (!path.startsWith("/auth/")) recordIssue("HTTP " + r.status + " " + (options.method || "GET"));
    if (r.status===401 && path!=="/auth/login") {
      location.replace("/");
      throw Error("Přihlášení vypršelo.");
    }
    const d = await r.json().catch(() => null) || {};
    if (r.status>=500) throw Error(requestMessage(r.status,null,!entering && body!==undefined));
    if (r.status === 403 && entering && (!d.detail || d.detail === "Požadavek není povolen.")) {
      throw Error("Server nemohl ověřit, že formulář pochází z PENB masteru. Obnovte stránku a zkuste to znovu. Pokud problém trvá, otevřete penb.sunio.cz v novém panelu.");
    }
    if (entering && typeof d.detail !== "string") {
      throw Error(r.status === 429 ? "Příliš mnoho pokusů. Zkuste to za pět minut."
        : r.status === 422 ? "Zkontrolujte vyplněné údaje a zkuste to znovu."
        : "Formulář se nepodařilo odeslat. Zkuste to prosím za chvíli.");
    }
    throw Error(requestMessage(r.status,d.detail,body!==undefined));
  }
  return r.json();
}
createApp({
  provide(){return {portalApi:api, openCatalogue:spec=>this.$refs.catalogue.show(spec)};},
  components: {AccountMenu, AnalysisPanel, DocumentPicker, WelcomeGuide, ReportIssue, ResultFeedback, AdminBoard, AdminProject, IntakeForm, IntakePanel, VoiceInput,
    VariantSelect, BuildingPanel, HeatedRooms, QuestionRow, Catalogue, ProjectHome, ProjectModeSwitch, DemoProject, ResultOverview,
  },
  data: () => ({
    steps, privacyVersion,
    collections,
    layout: "grid",
    collection: "",
    fileSearch: "",
    failedPreviews: {},
    noteOpen: false,
    analyzedPages: {},
    now: Date.now(),
    clock: null,
    guest:false, dashboard:false, viewer:null, viewerFile:null, reportCount:0,
    doc: null, demo: null, demoStart: 1, demoStep: 1,
    phase: "upload",
    remaining: null, estimates: {}, analysisVariant:"v1",
    workingAvailable: false,
    job: null,
    aiOutput: null,
    editor: null,
    inspection: null,
    inspecting: false,
    manualSnapshot: "",
    manualResult: false,
    manualSaved: false,
    manualError: "",
    manualTimer: null,
    inviteToken: location.hash.startsWith("#dotaznik=") ? location.hash.slice("#dotaznik=".length) : "",
    hosted:false, sessionReady:false, user:null, accessPage:"login", person:"", organization:"", phone:"", privacyAck:false, development:false, thesis:false, accountQuota:null, loginName:"", pass:"",
    authError:"", reveal:false, notices:[], inboxTimer:null, panelError:"", picking:false,
    aiQuota:null, serverProcessing:false, codexPlugin:false, connected:false, pairCode:"", desktopTimer:null, copied:false,
    catalog: null,
    modal: "",
    error: "",
    busy: false,
    loading: true,
    description: "",
    newName: "",
    projectList: [],
    archiveOpen: false, projectNotice: "", selectedDraft: null,
    form: null,
    mapContext: null, checkingMap: false,
    drafts: {},
    dictating: false,
    timer: null,
    sequence: 0,
    fileLabels: {
      "vypocet.json": "Hodinová bilance, reference a energetické třídy",
      "vstupy.json": "Uzavřené vstupy výpočtu",
      "calculation-annex.pdf": "Výpočtová příloha",
      "pipeline-readiness.json": "Kontrola výpočtu",
      "hodinovy-vypocet.json": "Hodinový výpočet a použité předpoklady",
      "replay.zip": "Balíček pro opakování",
      "enex-draft.xml": "Návrh ENEX · XML",
      "enex-export-audit.json": "Kontrola exportu ENEX",
      "enex-local-package.zip": "Místní balíček ENEX",
    },
  }),
  computed: {
    viewLastStep(){
      return this.viewer?.data ? stages[this.viewer.data.phase][0] : 0;
    },
    activeProjects() { return this.projectList.filter(p => !p.archived_at); },
    archivedProjects() { return this.projectList.filter(p => p.archived_at)
      .sort((a,b) => b.archived_at.localeCompare(a.archived_at)); },
    registering(){return this.accessPage==="register";},
    waiting(){return this.notices.filter(n=>n.status==="pending");},
    decided(){return this.notices.filter(n=>n.status!=="pending");},
    aiReady(){return this.hosted?(this.serverProcessing||this.codexPlugin||this.connected):!!this.catalog?.codex;},
    output() {
      return this.editor ? (this.manualResult ? this.editor.output : null) : this.aiOutput;
    },
    manualDirty() {
      return !this.viewer && !!this.editor && JSON.stringify(this.editor.draft) !== this.manualSnapshot;
    },
    manualRunning() {
      return ["running","queued"].includes(this.editor?.job?.status);
    },
    stage() {
      const [number, title, description] = stages[this.phase];
      return { number, title, description };
    },
    heading() {
      if (this.output?.classified_draft) return "Návrh PENB";
      if (this.output) return this.output.complete ? "Nepodepsaný PENB" : "Pracovní výsledek";
      return this.stage.title;
    },
    completedSteps() {
      return this.output ? steps.length : this.stage.number - 1;
    },
    statusLabel() {
      if (this.editor) {
        if (this.manualRunning) return "Probíhá výpočet";
        if (this.manualResult) return "Výsledek ručního výpočtu";
        if (this.inspection?.original) return "Původní zadání z AI a dotazníku";
        if (this.manualDirty) return "Neuložené změny";
        if (this.editor.saved) return "Uloženo v projektu";
        if (this.editor.from_extraction) return "Převzato z podkladů projektu";
        return this.editor.imported ? "Převzato z AI a dotazníku" : "Samostatné zadání";
      }
      if (this.cancelled) return this.phase === "analysis_failed" ? "Rozbor zastaven" : "Zpracování zastaveno";
      if (this.failed) return "Vyžaduje pozornost";
      if (!this.doc) return "Průkaz energetické náročnosti budovy";
      if (this.running) return "Probíhá zpracování";
      if (this.output?.classified_draft) return "K odborné kontrole";
      if (this.output) return this.output.complete ? "Připraveno ke kontrole" : "Pracovní výsledek";
      if (this.phase === "ready" || this.phase === "working_ready") return "Připraveno k výpočtu";
      return "Rozpracováno";
    },
    cancelled() {
      return this.failed && this.job?.status === "cancelled";
    },
    returnLocked() {
      return this.loading || this.busy || this.dictating;
    },
    projectLocked() {
      return this.busy || this.pending || this.dictating || !!this.description.trim() || this.manualRunning;
    },
    showAnalysis() {
      if(this.job?.model_step)return false;
      return this.phase === "analyzing" || (this.phase === "analysis_failed" && !!this.job?.analysis?.total);
    },
    analysis() {
      return this.showAnalysis ? this.job?.analysis : null;
    },
    elapsed() {
      const start = Date.parse(this.job?.started || this.job?.created);
      const end = this.phase === "analyzing" ? this.now : Date.parse(this.job?.finished);
      return elapsedText(end-start);
    },
    eta() {
      if (!this.analysis?.eta_at) return "Zjišťuji rozsah…";
      if (this.analysis.done === this.analysis.total) return "Dokončování…";
      const seconds = Math.ceil(this.analysis.eta_at - this.now / 1000);
      if (seconds <= 0) return "Upřesňuje se…";
      return seconds < 60 ? "≈ " + Math.ceil(seconds / 5) * 5 + " s" : "≈ " + Math.ceil(seconds / 60) + " min";
    },
    documentRows() {
      const previews = new Map((this.doc?.evidence || []).filter(f => f.sketch_original_id)
        .map(f => [f.sketch_original_id, f]));
      return this.originals.map(file => {
        const counts = this.analysis?.files[file.id];
        const done = counts?.done ?? this.analyzedPages[file.id] ?? 0;
        const total = counts?.total ?? done;
        const preview = file.kind === "sketchup";
        const pages = total ? (preview ? "Náhled · " : "") + "strany " + done + "/" + total : "";
        let state = "", label = "";
        if (total && done === total) {
          state = "complete";
          label = preview ? "Náhled zpracován" : "Zpracováno";
        } else if (counts?.failed && this.job?.status !== "cancelled") {
          state = "failed";
          label = "Chyba rozboru";
        } else if (this.analysis && !counts) {
          state = "archive";
          label = preview ? "Pouze archiv" : "Mimo rozbor";
        } else if (counts && this.failed) {
          state = "waiting";
          label = done ? "Částečně zpracováno" : "Nedokončeno";
        } else if (counts?.active) {
          state = "active";
          label = "Zpracovává se";
        } else if (this.phase === "analyzing") {
          state = "waiting";
          label = done ? "Čeká na další stranu" : "Ve frontě";
        }
        const image = file.preview ? file : previews.get(file.id);
        const thumbnail = image && !this.failedPreviews[file.id] ? this.asset(image, "/thumbnail") : null;
        return {file, state, label, pages, thumbnail, category: category(file)};
      });
    },
    fileCollections() {
      const result = [];
      for (const [id, [label, icon]] of Object.entries(collections)) {
        const rows = this.documentRows.filter(row => row.category === id);
        if (!rows.length) continue;
        const cover = id === "plans" ? rows.findLast(row => row.thumbnail) : rows.find(row => row.thumbnail);
        result.push({id, label, icon, count: rows.length, cover});
      }
      return result;
    },
    totalBytes() {
      return this.originals.reduce((sum, file) => sum + file.bytes, 0);
    },
    visibleFiles() {
      const query = this.fileSearch.trim().toLocaleLowerCase("cs");
      return this.documentRows.filter(({file, category}) =>
        (!this.collection || this.collection === category) && file.filename.toLocaleLowerCase("cs").includes(query));
    },
    folderView() {
      return this.layout === "grid" && !this.collection && !this.fileSearch.trim() && this.fileCollections.length > 1;
    },
    uploadEnabled() {
      return !this.viewer && !(this.aiQuota && this.aiQuota.remaining===0 && !this.aiQuota.included) && this.aiReady && !this.busy && !this.dictating && (!!this.originals.length || !!this.description.trim());
    },
    draftFull() { return this.accountQuota?.open_limit != null && this.accountQuota.open >= this.accountQuota.open_limit; },
    reportPage() {
      if (this.dashboard) return this.dashboard==="uzivatele" ? "Administrace účtů" : "Zpětná vazba";
      if (this.demo) return "Ukázka · " + (this.steps[(this.demoStep || this.demoStart) - 1] || "Podklady");
      if (!this.doc) return "Moje projekty";
      if (this.picking) return "Volba zadání";
      if (this.editor) return "Ruční zadání";
      return this.stage.title || this.steps[this.stage.number - 1];
    },
    heatingAnswer() {
      if(!this.form)return "";
      const heat=[...this.form.known,...this.form.questions].find(q=>q.key==="heating.kind");
      return heat?this.value(heat):"";
    },
    estimateRows() {
      if(!this.doc || this.editor || ![3,4].includes(this.stage.number) || this.running)return [];
      return Object.entries(this.estimates||{}).map(([key,row])=>({...row, key,label:questionText({key,label:row.label}).label}));
    },
    emptyQuestions() {
      return this.form?.questions.filter((q) => !q.estimate && String(this.value(q)).trim() === "").length ?? 0;
    },
    pending() {
      return (this.form && [...this.form.questions, ...this.form.known].some((q) => this.dirty(q))) || false;
    },
    systemRows(){return (this.form?.known||[]).filter(f=>f.automatic);},
    savedRows(){return (this.form?.known||[]).filter(f=>!f.automatic);},
    groups() {
      const groups = new Map();
      for (const q of this.form?.questions || []) {
        const title=questionGroup(q);
        if (!groups.has(title)) groups.set(title, []);
        groups.get(title).push(q);
      }
      return Array.from(groups);
    },
    originals() {
      return (this.doc?.evidence || []).filter((f) => !f.sketch_original_id && !f.studio_answers);
    },
    running() {
      return ["analyzing", "preparing", "calculating"].includes(this.phase);
    },
    failed() {
      return this.phase.endsWith("_failed") || (this.phase==="questions" && this.job?.model_step && this.job.status==="failed");
    },
    editable() {
      return this.phase === "upload" || this.phase === "analysis_failed";
    },
  },
  watch: {
    phase(phase) {
      clearInterval(this.clock);
      this.now = Date.now();
      if (phase === "analyzing") {
        this.layout = "list";
        this.showCollection("");
        this.clock = setInterval(() => { this.now = Date.now(); }, 1000);
      }
    },
  },
  async mounted() {
    if (this.inviteToken) return;
    window.addEventListener("beforeunload", this.protectDraft);
    await this.startSession();
  },
  beforeUnmount() {
    clearInterval(this.inboxTimer); clearInterval(this.desktopTimer);
    clearInterval(this.clock);
    clearTimeout(this.timer);
    clearTimeout(this.manualTimer);
    window.removeEventListener("beforeunload", this.protectDraft);
  },
  methods: {
    windowLink,
    async startSession() {
      this.error = "";
      try {
        const session = await api("/auth/session");
        this.hosted = session.hosted;
        this.serverProcessing = !!(session.server_processing || session.owner_codex);
        this.codexPlugin = !!session.codex_plugin;
        this.user = session.user;
        this.guest = !!session.demo;
        this.sessionReady = true;
        if (this.user) {
          // Old links to the standalone example now open the guided walkthrough.
          const legacyDemo = this.hosted && new URL(location.href).searchParams.has("ukazka");
          if (legacyDemo) history.replaceState(null, "", "/");
          await this.enter();
          if (session.welcome || legacyDemo) {
            await this.$nextTick();
            if (session.welcome) this.$refs.guide?.welcome();
            else this.$refs.guide?.show();
          }
        } else this.loading = false;
      } catch (e) { this.error = e.message; }
    },
    async loginDemo() {
      this.busy = true;
      this.authError = "";
      try {
        newWindowSession();
        await api("/auth/demo", {});
        this.pass = "";
        this.loginName = "";
        await this.startSession();
      } catch (e) { this.authError = e.message; }
      finally { this.busy = false; }
    },
    async enter() {
      await this.loadWorkspace();
      await this.checkInbox();
      clearInterval(this.inboxTimer);
      if (this.user.admin) this.inboxTimer = setInterval(this.checkInbox,30000);
    },
    authPage(page) {
      this.authError=""; this.accessPage=page; this.reveal=false; this.pass="";
      if(page==="register") {
        this.loginName=""; this.organization=""; this.phone=""; this.privacyAck=false; this.development=false; this.thesis=false;
      }
      this.$nextTick(()=>document.getElementById(page==="register"?"full-name":"account")?.focus());
    },
    async authenticate() {
      if(this.busy) return;
      this.busy=true; this.authError="";
      try {
        const body={login:this.loginName,password:this.pass};
        if(this.registering) Object.assign(body, {name:this.person, organization:this.organization, phone:this.phone,
          privacy:{version:privacyVersion, acknowledged:this.privacyAck, development:this.development, thesis:this.thesis}});
        if (!this.registering) newWindowSession();
        await api(this.registering?"/auth/register":"/auth/login",body);
        this.pass=""; this.reveal=false;
        if(this.registering){this.authPage("sent");return;}
        await this.startSession();
      } catch(e) { this.authError=e.message; }
      finally { this.busy=false; }
    },
    async filesChanged(updated) {
      if (updated.id===this.doc?.id) {
        this.doc=updated;
        this.showCollection("");
      }
      try {
        const editor=this.editor;
        if (updated.id===this.doc?.id && editor && !this.manualDirty) {
          const model=await api(this.path("manual?" + manualQuery(editor.own,editor.detailed,editor.from_extraction)));
          if (editor===this.editor && !this.manualDirty && this.doc?.revision===updated.revision) this.setEditor(model);
        }
        this.projectList=await api("/studio/projects");
      } catch(e) { this.error=e.message; }
    },
    async signOut() {
      if (this.pending || this.description.trim() || this.manualDirty) {
        if(!confirm("Opravdu se odhlásit? Neuložené změny se ztratí."))return;
      }
      try {
        await api("/auth/logout",{});
        newWindowSession();
        this.setEditor(null);
        location.replace("/");
      } catch(e) { this.error=e.message; }
    },
    async checkInbox() {
      if (!this.user?.admin) return;
      try {
        const [notices,count] = await Promise.all([api("/auth/notifications"),api("/auth/feedback/count")]);
        this.notices = notices;
        this.$refs.board?.syncMail(notices);
        this.reportCount = count.new;
      }
      catch(e) { this.panelError=e.message; }
    },
    mailLabel(state) {
      return {sent:"E-mail odeslán", queued:"E-mail ve frontě", sending:"Odesílám e-mail…",
        unconfigured:"E-mail čeká na nastavení odesílatele", failed:"Odeslání e-mailu se nezdařilo"}[state];
    },
    showDashboard(section="uzivatele", anchor="") {
      if (!this.user?.admin || !["uzivatele","hlaseni"].includes(section)) return;
      this.dashboard = section;
      const report = section==="hlaseni" && /^#hlaseni-[1-9][0-9]{0,18}$/.test(anchor) ? anchor : "";
      history.replaceState(null, "", "?prehled="+section+report);
      window.scrollTo(0,0);
    },
    async reportSubmitted() {
      if (this.dashboard) await this.$refs.board?.refresh();
      if (this.dashboard!=="hlaseni") await this.checkInbox();
    },
    async openInbox() {
      this.panelError="";
      await this.checkInbox();
      this.showDialog("inbox");
    },
    async decideAccount(n,action) {
      this.busy=true; this.panelError="";
      try {
        await api("/auth/notifications/"+n.id+"/"+action,{});
        if(action==="approve" && this.dashboard==="uzivatele") await this.$refs.board?.refresh();
      }
      catch(e){ this.panelError=e.message; }
      finally { await this.checkInbox(); this.busy=false; }
    },
    formatDate(v) { return projectDate.format(new Date(v)); },
    projectPhase,
    async openView({user,project}){
      if(!this.user?.admin || this.viewer || !this.dashboard)return;
      this.viewer={user,project,scroll:window.scrollY,base:adminProjectPath(user,project),data:null};
      this.layout="grid";
      this.showCollection("");
      this.failedPreviews={};
      this.drafts={};
      this.description="";
      this.noteOpen=false;
      this.aiQuota=null;
      window.scrollTo(0,0);
      await this.readView();
    },
    async readView(poll=false){
      const viewer=this.viewer;
      if(!viewer || this.busy || this.loading)return;
      const seq=++this.sequence;
      clearTimeout(this.timer);
      this.error="";
      if(!poll){
        this.loading=true;
        this.setEditor(null);
        this.doc=null;
      }
      try{
        const data=await api(viewer.base+"/view");
        if(seq!==this.sequence || this.viewer!==viewer)return;
        viewer.data=data;
        this.doc=data.doc;
        this.analyzedPages=data.analyzed_pages || {};
        this.manualSaved=!!data.manual_saved;
        this.setEditor(null);
        this.viewStep(this.viewLastStep);
        this.picking=data.phase==="upload" && !data.manual && !this.originals.length;
        if(data.manual?.current && !this.running){
          const m=data.manual;
          await this.loadEditor(m.own,true,m.detailed,m.from_extraction);
        }
        if(!poll)this.$nextTick(()=>document.getElementById("project-title")?.focus({preventScroll:true}));
      }catch(e){
        if(seq===this.sequence){
          this.error=e.message;
          if(poll && this.running)this.timer=setTimeout(()=>this.readView(true),6000);
        }
      }finally{if(seq===this.sequence)this.loading=false;}
    },
    reached(n){
      return n<=this.viewLastStep && (n!==2 || !!this.viewer?.data?.form);
    },
    viewStep(n){
      if(!this.reached(n))return;
      clearTimeout(this.timer);
      const data=this.viewer.data;
      const current=n===this.viewLastStep;
      this.phase=current?data.phase:n===1?"upload":n===2?"questions":
        data.output?.working_comparison?"working_ready":"ready";
      this.job=current?data.job:null;
      this.form=n===2?data.form:null;
      this.remaining=this.form?data.remaining:null;
      this.estimates=data.estimates||{};
      this.mapContext=this.form?data.map:null;
      this.workingAvailable=!!this.form && data.working_available;
      this.aiOutput=n===4?data.output:null;
      if(this.running)this.timer=setTimeout(()=>this.readView(true),3200);
    },
    async leaveView(){
      if(this.busy)return;
      const {scroll,project}=this.viewer;
      this.sequence++;
      clearTimeout(this.timer);
      this.setEditor(null);
      this.viewerFile=this.viewer=this.doc=this.form=this.job=this.aiOutput=this.mapContext=null;
      this.drafts={}; this.analyzedPages={}; this.phase="upload";
      this.picking=this.loading=this.manualSaved=this.workingAvailable=false;
      this.error="";
      await this.$nextTick();
      window.scrollTo(0,scroll);
      document.querySelector('[data-view-id="'+CSS.escape(project.id)+'"]')?.focus({preventScroll:true});
    },
    openViewFile(event,file,page=1){
      if(!this.viewer)return;
      event.preventDefault();
      this.viewerFile={id:file.id||file.asset_id,page:page||1};
    },
    goHome() { return this.viewer ? this.leaveView() : this.openOverview("projects"); },
    async openOverview(destination) {
      const admin = destination==="admin";
      if (admin && !this.user?.admin) return;
      if (this.returnLocked || this.$refs.intake?.canLeave()===false) return;
      const question=admin ? "Přejít do administrace?" : "Vrátit se na přehled projektů?";
      if ((this.pending || this.description.trim()) &&
          !window.confirm(question + " Neuložené odpovědi a rozepsaný popis se ztratí.")) return;
      if (this.manualDirty) {
        await this.work(()=>this.saveEditor());
        if (this.manualDirty || this.error) return;
      }
      this.archiveOpen=false;
      this.projectNotice="";
      this.description="";
      this.noteOpen=false;
      this.error="";
      this.sequence++; clearTimeout(this.timer); clearInterval(this.desktopTimer);
      this.demo=null; this.setEditor(null); this.doc=null; this.form=null; this.drafts={};
      this.aiOutput=null; this.phase="upload"; this.picking=false; this.pairCode="";
      if (admin) this.showDashboard(this.dashboard || "uzivatele");
      else {
        this.dashboard=false;
        history.replaceState(null,"","/");
        await this.loadWorkspace();
      }
      await this.$nextTick();
      window.scrollTo(0,0);
      document.getElementById(admin?"admin-title":"project-title")?.focus({preventScroll:true});
    },
    async pickMode(mode) {
      if(mode==="manual"){
        await this.work(()=>this.loadEditor(true,true,false));
        if(!this.editor)return;
      }
      this.picking=false;
      this.remember();
      await this.checkDesktop();
    },
    async desktopAction(action) {
      this.panelError=""; this.busy=true;
      try {
        const result=await api(this.path("desktop/"+action),{});
        this.pairCode=result.code||""; this.copied=false;
        await this.checkDesktop();
      } catch(e) { if(this.modal)this.panelError=e.message;else this.error=e.message; }
      finally { this.busy=false; }
    },
    async copyCode(){
      try {await navigator.clipboard.writeText(this.pairCode);this.copied=true;}
      catch {this.panelError="Označte a zkopírujte kód ručně.";}
    },
    async checkDesktop() {
      if(this.viewer)return;
      if(!this.hosted||this.serverProcessing||this.codexPlugin||!this.doc||this.editor||this.picking)return;
      const id=this.doc.id;
      try {
        const result=await api(this.path("desktop"));
        if(this.doc?.id!==id)return;
        this.connected=result.connected;
        if(this.connected) {
          this.pairCode="";
          if(this.modal==="desktop") this.$refs.dialog.close();
        }
      } catch { if(this.doc?.id===id)this.connected=false; }
    },
    protectDraft(event) {
      if (this.manualDirty) { event.preventDefault(); event.returnValue = ""; }
    },
    setEditor(model, showResult = false) {
      this.inspection = null;
      clearTimeout(this.manualTimer);
      if(model?.detailed) model.schema=detailedSchema;
      this.editor = model;
      this.manualError = "";
      this.manualResult = showResult && !!model?.output;
      this.manualSnapshot = model ? JSON.stringify(model.draft) : "";
      if (this.manualRunning) {
        const id = this.doc.id;
        this.manualTimer = setTimeout(async () => {
          if (id !== this.doc?.id || !this.manualRunning) return;
          try {
            const next = await api(this.path("manual?" + manualQuery(model.own, model.detailed, model.from_extraction)));
            if (id === this.doc?.id && this.manualRunning) this.setEditor(next, true);
          } catch (e) {
            this.error = e.message;
          }
        }, 1600);
      }
    },
    async loadEditor(own = false, result = false, detailed = false, fromExtraction = false, preferDetailed = false) {
      const viewer=this.viewer;
      const read = () => api(this.path("manual?" + manualQuery(own, detailed, fromExtraction)));
      let model = await read();
      if(viewer!==this.viewer)return;
      if (preferDetailed && !detailed && model.requires_detailed) {
        detailed = true;
        model = await read();
      }
      if(detailed && !detailedSchema) detailedSchema=markRaw(await api("/studio/manual-schema"));
      if(viewer!==this.viewer)return;
      this.setEditor(model, result);
      this.remember();
    },
    async saveEditor(calculate = false) {
      if(this.viewer)return;
      const m = this.editor;
      if (!m || this.manualRunning) return;
      const query = manualQuery(m.own, m.detailed, m.from_extraction);
      const next = await api(this.path("manual?calculate="+calculate+"&"+query), {
        ...m.draft, revision:m.revision, token:m.token, own:m.own,
      });
      this.setEditor(next, calculate);
      this.manualSaved = true;
    },
    closeInspection(){
      this.inspection=null;
      this.remember();
    },
    async inspectInputs(original=false){
      if(this.viewer && !original)return;
      await this.manualWork(async()=>{
        const m=this.editor;
        this.inspecting=true;
        try {
          this.inspection=markRaw(original?await api(this.path("manual/prepared")):
            await api(this.path("manual?preview=true&"+manualQuery(m.own, m.detailed, m.from_extraction)),{
              ...m.draft, revision:m.revision,token:m.token,own:m.own,
            }));
          this.remember();
          this.$nextTick(()=>document.querySelector(".specialist")?.scrollIntoView({block:"start"}));
        } finally {
          this.inspecting=false;
        }
      });
    },
    async openInputs(){
      await this.switchMode(true);
      if(!this.editor || this.manualRunning)return;
      await this.inspectInputs(true);
    },
    async manualWork(fn) {
      if (this.busy) return;
      this.busy = true;
      this.manualError = "";
      try { await fn(); }
      catch(e) {
        this.manualError = e.message;
        this.$nextTick(() => document.querySelector(".specialist .notice")?.scrollIntoView({block:"center"}));
      } finally { this.busy = false; }
    },
    async switchVariant(variant, detailed=this.editor.detailed) {
      await this.manualWork(async () => {
        if (this.manualDirty) await this.saveEditor();
        await this.loadEditor(variant==="own", false, detailed, variant==="extraction");
      });
    },
    getManualVariant() {
      return this.editor.own ? "own" : this.editor.from_extraction ? "extraction" : "ai";
    },
    async switchMode(manual) {
      if (manual === !!this.editor || this.running || this.manualRunning) return;
      if(this.viewer){
        if(!manual){this.setEditor(null);return;}
        const saved=this.viewer.data.manual;
        return this.work(()=>this.loadEditor(!!saved?.own,false,!!saved?.detailed,
          saved ? saved.from_extraction : this.viewLastStep===2,!saved));
      }
      if (!this.doc) {
        this.showDialog("new");
        this.picking=true;
        return;
      }
      await this.work(async () => {
        if (manual) {
          if (this.pending) await this.persistAnswers();
          const previous=localStorage.getItem("penb-manual-layout-"+this.doc.id);
          await this.loadEditor(false, false, previous==="detailed", !!this.form, true);
        } else {
          if (this.manualDirty) await this.saveEditor();
          this.setEditor(null);
          this.remember();
          await this.refresh();
        }
      });
    },
    showCollection(id) {
      this.fileSearch = "";
      this.collection = id;
    },
    projectInfo(project) {
      if (!project.manual_status && !project.processed_at && project.phase==="upload") return "Rozpracováno";
      if (project.manual_status && this.projectMode(project.id)!=="ai") {
        const status = {draft:"Rozpracováno", complete:"Výsledek výpočtu", queued:"Čeká na výpočet", running:"Probíhá výpočet"};
        return ["Ručně",status[project.manual_status] || "Výpočet přerušen",projectDate.format(new Date(project.manual_saved_at))].join(" · ");
      }
      const label = project.cancelled ? "Zastaveno" :
        project.phase === "analysis_failed" ? "Rozbor přerušen" : stages[project.phase]?.[1];
      return [label, project.processed_at && projectDate.format(new Date(project.processed_at))].filter(Boolean).join(" · ");
    },
    fileCount(n) {
      return n + (n === 1 ? " soubor" : n >= 2 && n <= 4 ? " soubory" : " souborů");
    },
    nextQuestion() {
      const missing = this.form.questions.find(q => !q.estimate && !String(this.value(q)).trim());
      const field = missing && document.getElementById(missing.key);
      if (!field) return;
      field.closest(".qgroup").open = true;
      field.focus({preventScroll: true});
      field.scrollIntoView({block: "center"});
    },
    async openDemo(step) {
      this.loading = true;
      this.error = "";
      try {
        this.demoStart = step;
        this.demoStep = step;
        this.demo = markRaw(await loadDemo(api, this.guest));
        history.replaceState(null, "", "?ukazka=" + step);
        window.scrollTo(0, 0);
      } catch (e) {
        this.error = e.message;
      } finally {
        this.loading = false;
      }
    },
    async loadWorkspace() {
      this.loading = true;
      try {
        const params = new URL(location.href).searchParams;
        if (!this.guest) {
          if (this.hosted) this.accountQuota = await api("/auth/quota");
          this.catalog = await api("/studio/catalog");
          loadPresets(this.catalog.presets, this.hosted ? await catalogueScope(this.user.login) : "");
          this.projectList = await api("/studio/projects");
          if (this.user.admin && ["uzivatele","hlaseni"].includes(params.get("prehled")))
            return this.showDashboard(params.get("prehled"), location.hash);
        }
        if (params.has("ukazka")) {
          const step = Number(params.get("ukazka"));
          return await this.openDemo([1, 2, 3, 4].includes(step) ? step : 1);
        }
        if (this.guest) return;
        const wanted = params.get("projekt");
        if (this.archivedProjects.some(p => p.id === wanted)) {
          this.archiveOpen = true;
          this.projectNotice = "Projekt je v archivu. Pro další práci ho vraťte mezi aktivní.";
          history.replaceState(null, "", "/");
        } else if (this.activeProjects.some(p => p.id === wanted)) {
          await this.choose(wanted, new URL(location.href).searchParams.get("rezim"));
        }
      } catch (e) {
        this.error = e.message;
      } finally {
        this.loading = false;
      }
    },
    async retryLoad() {
      if(this.viewer)return this.readView();
      this.error = "";
      if (this.guest) return this.loadWorkspace();
      if (this.manualRunning) return this.loadEditor(this.editor.own, true, this.editor.detailed, this.editor.from_extraction);
      if (this.doc && this.catalog) await this.refresh();
      else await this.loadWorkspace();
    },
    fmt(v) {
      return v == null ? "—" : formatter.format(v);
    },
    size(n) {
      return n > 1048576 ? this.fmt(n / 1048576) + " MB" : Math.ceil(n / 1024) + " kB";
    },
    path(action = "") {
      if(this.viewer)return this.viewer.base+"/view"+(action?"/"+action:"");
      return "/studio/projects/" + this.doc.id + (action ? "/" + action : "");
    },
    asset(f, suffix = "") {
      if(this.viewer)return windowLink(this.viewer.base+"/files/"+encodeURIComponent(f.id)+(suffix?"?thumbnail=true":""));
      return windowLink("/api/projects/" + this.doc.id + "/assets/" + f.id + suffix);
    },
    download(name) {
      if(this.viewer)return windowLink(this.viewer.base+"/penb.pdf");
      if (this.editor) {
        const m = this.editor;
        return windowLink(this.path("manual/download/"+name+"?"+manualQuery(m.own, m.detailed, m.from_extraction)+"&run="+m.job.id));
      }
      return windowLink(this.path("download/" + name));
    },
    async refresh(opened = false) {
      if(this.viewer)return;
      if (!this.doc) return;
      clearTimeout(this.timer);
      const id = this.doc.id;
      const seq = ++this.sequence;
      try {
        const d = await api("/studio/projects/" + id + (opened === true ? "?opened=1" : ""));
        if (seq !== this.sequence || id !== this.doc?.id) return;
        const changed = this.phase !== d.phase;
        if (d.doc.revision < this.doc.revision) return;
        this.doc = d.doc;
        this.aiQuota = d.ai_quota || null;
        if (this.aiQuota) this.accountQuota = this.aiQuota;
        this.phase = d.phase;

        this.job = d.job;
        this.analyzedPages = d.analyzed_pages || {};
        this.aiOutput = d.output;
        this.manualSaved = !!d.manual_saved;
        this.remaining = d.remaining;
        this.estimates = d.estimates || {};
        this.form = d.form || null;
        this.mapContext = d.map || null;
        this.workingAvailable = !!d.working_available;
        if (changed) {
          this.drafts = {};
        }
        if (this.running) this.timer = setTimeout(() => this.refresh(), 3200);
      } catch (e) {
        if (seq === this.sequence) {
          this.error = e.message;
          if (this.running) this.timer = setTimeout(() => this.refresh(), 6000);
        }
      }
    },
    async work(fn) {
      if (this.busy) return;
      this.error = "";
      this.busy = true;
      try {
        await fn();
      } catch (e) {
        this.error = e.message;
        await this.refresh();
      } finally {
        this.busy = false;
      }
    },
    async ensure(name = "Nová budova") {
      if (!this.doc) {
        this.doc = await api("/studio/projects", { name });
        this.remember();
      }
    },
    remember() {
      if(this.viewer)return;
      const m = this.editor;
      const mode = m ? (m.detailed?"detail-":"")+(m.own ? "vlastni" : m.from_extraction ? "podklady" : "rucni") : "ai";
      if(this.editor)localStorage.setItem("penb-manual-layout-"+this.doc.id, this.editor.detailed?"detailed":"summary");
      localStorage.setItem("penb-mode-"+this.doc.id, mode);
      history.replaceState(null, "", "?projekt=" + this.doc.id + (this.editor ? "&rezim="+(this.inspection?.original?"vstupy":mode) : ""));
    },
    projectMode(id) {
      const p = this.projectList.find(p=>p.id===id);
      return localStorage.getItem("penb-mode-"+id) || (p?.manual_status ? (p.manual_detailed?"detail-":"")+(p.manual_own ? "vlastni" : p.manual_from_extraction ? "podklady" : "rucni") : "ai");
    },
    async choose(id, mode = null, opened = false) {
      this.analysisVariant="v1";
      this.projectNotice = "";
      this.archiveOpen = false;
      this.demo = null;
      const wanted = mode || this.projectMode(id);
      this.picking=wanted==="pick";
      this.aiQuota=null; this.connected=false; this.pairCode=""; this.panelError="";
      clearInterval(this.desktopTimer);
      this.loading = true;
      clearTimeout(this.timer);
      this.sequence++;
      this.drafts = {};
      this.form = null;
      this.error = "";
      this.description = "";
      this.noteOpen = false;
      this.layout = "grid";
      this.failedPreviews = {};
      this.showCollection("");
      this.analyzedPages = {};
      this.aiOutput = null;
      this.setEditor(null);
      this.job = null;
      this.workingAvailable = false;
      this.doc = { id };
      this.phase = "upload";

      this.$refs.dialog?.close();
      await this.refresh(opened);
      this.loading = false;
      if(this.hosted&&!this.serverProcessing&&!this.codexPlugin)this.desktopTimer=setInterval(this.checkDesktop,4000);
      if (this.error)return;
      if(this.picking||(!mode&&!localStorage.getItem("penb-mode-"+id)&&!this.originals.length&&this.phase==="upload"&&!this.projectList.find(p=>p.id===id)?.manual_status)){
        this.picking=true;
        history.replaceState(null,"","?projekt="+id+"&rezim=pick");
        return;
      }
      this.remember();
      await this.checkDesktop();
      if (!this.running && !this.error && wanted==="vstupy" && (this.stage.number===3||this.aiOutput)) {
        await this.openInputs();
        return;
      }
      if (!this.running && !this.error && /^(detail-)?(rucni|vlastni|podklady)$/.test(wanted)) {
        await this.loadEditor(wanted.endsWith("vlastni"), true, wanted.startsWith("detail-"), wanted.endsWith("podklady"));
      }
    },
    async showDialog(name) {
      if (name === "new") {
        this.newName = "";
        if (this.manualDirty) {
          await this.work(() => this.saveEditor());
          if (this.manualDirty) return;
        }
      }
      this.panelError="";
      this.modal = name;
      if (!this.$refs.dialog.open) this.$refs.dialog.showModal();
      if (name === "new") this.$nextTick(() => this.$refs.newNameInput?.focus());
    },
    onBackdrop(e) {
      if (e.target === this.$refs.dialog) {
        const r = e.target.getBoundingClientRect();
        if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
          this.$refs.dialog.close();
      }
    },
    askDiscard(project) {
      this.selectedDraft = project;
      this.showDialog("discard");
    },
    async changeProject(project, action) {
      if (this.busy) return;
      this.projectNotice = "";
      this.error = "";
      this.busy = true;
      try {
        await api("/studio/projects/" + project.id + "/manage", {action, version:project.version});
        if (action === "discard") {
          this.$refs.dialog.close();
          this.selectedDraft = null;
          localStorage.removeItem("penb-mode-"+project.id);
          localStorage.removeItem("penb-manual-layout-"+project.id);
        }
        const text = {archive:"je v archivu.", restore:"je zpět mezi aktivními projekty.", discard:"byl odstraněn."};
        this.projectNotice = "Projekt „" + project.name + "“ " + text[action];
        if (action === "restore") this.archiveOpen = false;
      } catch (e) {
        this.$refs.dialog?.close();
        this.error = e.message;
      } finally {
        try {
          this.projectList = await api("/studio/projects");
          if (this.hosted) this.accountQuota = await api("/auth/quota");
        } catch (e) { this.error = e.message; }
        this.busy = false;
      }
    },
    async createNamed() {
      if (!this.newName.trim()) return;
      await this.work(async () => {
        const p = await api("/studio/projects", { name: this.newName.trim() });
        this.newName = "";
        await this.choose(p.id, "pick");
      });
    },
    async useSample() {
      await this.work(async () => {
        await this.ensure();
        await api(this.path("sample"), { revision: this.doc.revision });
        await this.refresh();
      });
    },
    async upload(files) {
      if(this.viewer)return;
      if (!files.length || !this.editable) return;
      await this.work(async () => {
        await this.ensure();
        const f = new FormData();
        for (const file of files) f.append("files", file);
        f.append("role", "document");
        f.append("revision", this.doc.revision);
        this.doc = await api(this.path("files"), f);
        this.showCollection("");
        await this.refresh();
      });
    },
    async persistNote() {
      await this.ensure();
      this.doc = await api(this.path("note"), { revision: this.doc.revision, text: this.description });
      this.description = "";
      this.noteOpen = false;
    },
    async saveNote() {
      await this.work(async () => {
        await this.persistNote();
        await this.refresh();
      });
    },
    async verifyAddress() {
      if(this.viewer)return;
      await this.work(async () => {
        this.checkingMap = true;
        try {
          const address = [...this.form.questions, ...this.form.known].find(q => q.key === "identity.address");
          if (address && this.dirty(address)) await this.persistAnswers(address);
          const result = await api(this.path("verify-address"), {revision:this.doc.revision, token:this.form.token});
          this.form = result.form;
          this.mapContext = result.map;
          this.remaining = result.remaining;
          this.workingAvailable = !!result.working_available;
        } finally { this.checkingMap = false; }
      });
    },
    async act(action) {
      if(this.viewer)return;
      if (action === "analyze" && this.doc.intake_saved_at && !window.confirm(
        "Dotazník je rozpracovaný. Spuštěním rozboru se vyplňování uzavře a neodevzdané odpovědi se nepoužijí. Spustit rozbor?"
      )) return;
      await this.work(async () => {
        if (action === "analyze" && this.description.trim()) await this.persistNote();
        if (["review", "prepare", "working-prepare"].includes(action) && this.pending) {
          await this.persistAnswers();
          if ((action!=="review" && this.remaining) || this.pending) return;
        }
        const result = await api(this.path(action), { revision: this.doc.revision, token: this.form?.token,
          ...(action==="analyze"?{variant:this.analysisVariant}:{}) });
        if (result.codex_url?.startsWith("codex://new?prompt=")) location.assign(result.codex_url);
        await this.refresh();
      });
    },
    value(q) {
      return this.drafts[q.key] ?? q.answer ?? "";
    },
    dirty(q) {
      return !q.estimate && String(this.value(q)) !== String(q.answer ?? "");
    },
    sourceLink(o) {
      if(this.viewer)return windowLink(this.viewer.base+"/files/"+encodeURIComponent(o.asset_id)+"?page="+(o.page||1));
      return this.asset({ id: o.asset_id }) + "#page=" + o.page;
    },
    async selectInterview(variant) {
      if(!this.form||this.busy||this.dictating||this.form.variant===variant)return;
      if(this.viewer){
        const viewer=this.viewer;
        this.busy=true;
        try{
          const data=await api(viewer.base+"/view?variant="+encodeURIComponent(variant));
          if(!data.form)throw Error("Pro tuto variantu zatím chybí model.");
          if(this.viewer===viewer){viewer.data=data;this.viewStep(2);}
        }catch(e){this.error=e.message;}finally{this.busy=false;}
        return;
      }
      await this.work(async()=>{
        if(this.pending)await this.persistAnswers();
        if(this.pending)return;
        const s=await api(this.path("answers"),{revision:this.doc.revision,token:this.form.token,values:{},variant});
        this.drafts={};
        if(s.form)this.applyAnswers(s);
        else {
          if(s.codex_url?.startsWith("codex://new?prompt="))location.assign(s.codex_url);
          await this.refresh();
        }
      });
    },
    async saveElements(change) {
      if(this.viewer||this.busy||this.dictating)return;
      this.busy=true;this.error="";
      try{
        const s=await api(this.path("answers"),{revision:this.doc.revision,token:this.form.token,values:{},...change});
        this.applyAnswers(s);
        if(change.rooms)delete this.drafts["zones.uses"];
        return true;
      }catch(e){this.error=e.message;return false;}finally{this.busy=false;}
    },
    async setEstimate(q, enabled) {
      if(this.viewer||this.busy)return;
      await this.work(async()=>{
        const s=await api(this.path("answers"),{revision:this.doc.revision,token:this.form.token,
          values:{},estimates:{[q.key]:enabled}});
        this.applyAnswers(s);
      });
    },
    applyAnswers(state,submitted={}) {
      this.form = state.form;
      this.mapContext = state.map;
      this.remaining = state.remaining;
      this.workingAvailable = !!state.working_available;
      const active = new Set([...state.form.questions,...state.form.known].map(q=>q.key));
      for(const key of Object.keys(this.drafts)){
        if(!active.has(key) || this.drafts[key]===submitted[key])delete this.drafts[key];
      }
    },
    async persistAnswers(only) {
      if(this.viewer)return;
      const submitted = {};
      for (const row of [...this.form.questions, ...this.form.known]) {
        if ((!only || row.key === only.key) && this.dirty(row)) submitted[row.key] = this.value(row);
      }
      if (!Object.keys(submitted).length) return;
      const state = await api(this.path("answers"), {
        revision: this.doc.revision,
        token: this.form.token,
        values: Object.fromEntries(Object.entries(submitted).map(([k,v])=>{
          const row=this.form.questions.find(q=>q.key===k);
          return [k,row?.kind==="text" && !row.takeoff && !row.variants?.length && k!=="identity.address" && row.basis && v && !String(v).includes(row.basis) ? row.basis+"\nDoplnění specialisty: "+v : v];
        })),
      });
      this.applyAnswers(state,submitted);
    },
    async undoAnswer() {
      if(this.viewer)return;
      await this.work(async () => {
        const s = await api(this.path("undo-answer"), {revision:this.doc.revision, token:this.form.token});
        this.applyAnswers(s);
      });
    },
    async saveAnswer(q) {
      if(this.viewer)return;
      await this.work(() => this.persistAnswers(q));
    },
  },
}).component("Specialist", Specialist).component("UiIcon", {
  props: ["name"],
  template: '<svg class="icon" aria-hidden="true" focusable="false"><use :href="\'/assets/icons.svg?v=4#\' + name"></use></svg>',
}).mount("#app");
