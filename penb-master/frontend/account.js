import { windowLink } from "./session.js?v=2";

const sections = {profile:"Profil", documents:"Moje dokumenty", projects:"Podklady projektů", privacy:"Soukromí"};
const kinds = {license:"Oprávnění specialisty", signature:"Podpis", stamp:"Razítko"};

export function editableProject(project, phase) {
  return !!project && !project.archived_at && !project.completed && !project.in_progress &&
    ["upload","analysis_failed"].includes(phase);
}

export function sourceLocked(file) {
  return !!(file.studio_intake || file.studio_from_intake || file.studio_intake_topics?.length);
}

export const AccountMenu = {
  props:{user:Object, disabled:Boolean, currentId:String, version:String, blockEditing:Boolean},
  emits:["logout","rename","documents-changed","projects"],
  data:()=>({open:false}),
  mounted() {
    document.addEventListener("pointerdown",this.outside);
    document.addEventListener("focusin",this.outside);
  },
  beforeUnmount() {
    document.removeEventListener("pointerdown",this.outside);
    document.removeEventListener("focusin",this.outside);
  },
  methods:{
    outside(event) { if (this.open && !this.$refs.menu.contains(event.target)) this.open=false; },
    dismiss() {
      this.open=false;
      this.$refs.trigger.focus({preventScroll:true});
    },
    async move(last) {
      this.open=true;
      await this.$nextTick();
      this.$refs[last?"logout":"settings"]?.focus();
    },
    settings() {
      this.dismiss();
      this.$refs.dialog.show();
    },
    logout() {
      this.dismiss();
      this.$emit("logout");
    },
  },
  template:`
    <div class="user-menu" ref="menu" @keydown.esc.stop="dismiss">
      <button type="button" class="user-toggle" ref="trigger" :disabled="disabled"
        aria-controls="user-options" :aria-expanded="open" :aria-label="user.name" :title="user.name"
        @click="open=!open" @keydown.down.prevent="move(false)" @keydown.up.prevent="move(true)">
        <span class="user-initial" aria-hidden="true">{{user.name.slice(0,1).toUpperCase()}}</span>
        <span class="user-name">{{user.name}}</span><ui-icon name="chevron"></ui-icon>
      </button>
      <div id="user-options" class="user-options" v-show="open" role="group" aria-label="Uživatelský účet"
        @keydown.up.prevent="move($event.target===$refs.settings)" @keydown.down.prevent="move($event.target===$refs.settings)">
        <strong>{{user.name}}</strong><small v-if="!user.admin">{{user.login}}</small>
        <button type="button" ref="settings" @click="settings" aria-haspopup="dialog">
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7h3m5 0h10M3 17h10m5 0h3"/><circle cx="8.5" cy="7" r="2.5"/><circle cx="15.5" cy="17" r="2.5"/></svg>
          Nastavení
        </button>
        <button type="button" ref="logout" @click="logout">
          <svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M10 4H4v16h6M9 12h12m-5-5 5 5-5 5"/></svg>
          Odhlásit se
        </button>
      </div>
    </div>
    <teleport to="body">
      <account-settings ref="dialog" :user="user" :current-id="currentId" :version="version" :block-editing="blockEditing"
        @rename="$emit('rename',$event)" @documents-changed="$emit('documents-changed',$event)" @projects="$emit('projects',$event)"></account-settings>
    </teleport>`,
};

export const AccountSettings = {
  inject:["portalApi"],
  props:{user:Object,currentId:String,version:String,blockEditing:Boolean},
  emits:["rename","documents-changed","projects"],
  data:()=>({
    sections,kinds,section:"profile", loading:false,saving:false,error:"",notice:"",
    profile:null, privacy:null, saved:"", files:null, projects:[], pid:"", doc:null, phase:"",
    requestId:0, selected:null,
  }),
  computed:{
    project() { return this.projects.find(p=>p.id===this.pid); },
    originals(){ return (this.doc?.evidence||[]).filter(f=>!f.sketch_original_id && !f.studio_answers); },
    editable(){ return editableProject(this.project,this.phase) && !(this.pid===this.currentId && this.blockEditing); },
    draft(){ return this.section==="profile"?this.profile:this.section==="privacy"?this.privacy:null; },
    dirty(){ return !!this.draft && JSON.stringify(this.draft)!==this.saved; },
  },
  methods:{
    windowLink,sourceLocked,
    size(n){ return n>=1048576?(n/1048576).toLocaleString("cs-CZ",{maximumFractionDigits:1})+" MB":Math.ceil(n/1024)+" kB"; },
    show(){
      this.$refs.panel.showModal();
      this.load("profile");
    },
    leave(){
      return !this.saving && (!this.dirty || confirm("Zavřít bez uložení změn?"));
    },
    close(){
      if (!this.leave()) return;
      this.requestId++;
      this.$refs.panel.close();
      this.files=this.doc=this.profile=this.privacy=this.selected=null;
      this.projects=[];
    },
    switchSection(key){
      if (key!==this.section && this.leave()) this.load(key);
    },
    async load(key, pid){
      const id=++this.requestId;
      this.section=key;
      this.loading=true;
      this.error=this.notice=this.saved="";
      this.files=this.profile=this.privacy=this.doc=this.selected=null;
      this.$refs.panel.scrollTop=0;
      try {
        if (key==="projects") {
          const projects=await this.portalApi("/studio/projects");
          if (id!==this.requestId) return;
          this.projects=projects;
          this.$emit("projects",projects);
          this.pid=projects.find(p=>p.id===(pid||this.currentId))?.id || projects[0]?.id || "";
          if (this.pid) {
            const state=await this.portalApi("/studio/projects/"+this.pid);
            if (id!==this.requestId) return;
            this.doc=state.doc;
            this.phase=state.phase;
          }
        } else {
          const result=await this.portalApi("/auth/"+key);
          if (id!==this.requestId) return;
          if (key==="profile") this.profile=result;
          if (key==="documents") this.files=result;
          if (key==="privacy") {
            this.privacy={version:this.version,acknowledged:result.version===this.version,
              development:!!result.development,thesis:!!result.thesis};
            if (this.version==="2026-12-14.2" && !this.user.admin) this.privacy.sunio_mailing=!!result.sunio_mailing;
          }
          this.saved=JSON.stringify(this.draft);
        }
      } catch(e) { if (id===this.requestId) this.error=e.message; }
      finally { if (id===this.requestId) this.loading=false; }
    },
    async write(action, success){
      if (this.saving || this.loading) return;
      this.error=this.notice="";
      this.saving=true;
      try { await action(); this.notice=success; }
      catch(e) { this.error=e.message; }
      finally { this.saving=false; }
    },
    save(){
      if (!this.dirty) return;
      return this.write(async()=>{
        const result=await this.portalApi("/auth/"+this.section,this.draft);
        if (this.section==="profile") {
          this.profile=result;
          this.$emit("rename",result.name);
        }
        this.saved=JSON.stringify(this.draft);
      },"Změny jsou uložené.");
    },
    pick(kind, file=null){
      this.selected={kind,file};
      this.$nextTick(()=>this.$refs[kind==="project"?"projectInput":"ownInput"]?.click());
    },
    async upload(event){
      const input=event.target;
      const files=[...input.files];
      input.value="";
      if (!files.length || !this.selected) return;
      const {kind,file}=this.selected;
      if (kind==="project") return this.changeProject(file,files);
      const old=this.files[kind];
      if (old && !confirm("Nahradit soubor „"+old.name+"“ novým dokumentem?")) return;
      const body=new FormData();
      body.append("kind",kind);
      body.append("version",old?.version || "");
      body.append("file",files[0]);
      return this.write(async()=>{this.files=await this.portalApi("/auth/documents",body);},"Dokument je uložený.");
    },
    removeOwn(kind){
      const file=this.files[kind];
      if (!confirm("Trvale odstranit soubor „"+file.name+"“ z účtu?")) return;
      return this.write(async()=>{
        this.files=await this.portalApi("/auth/documents/remove",{kind,version:file.version});
      },"Dokument byl odstraněn.");
    },
    async changeProject(file,files=[]){
      if (!this.editable || !this.doc || (file && sourceLocked(file))) return;
      const form=new FormData();
      form.append("revision",this.doc.revision);
      let url="/studio/projects/"+this.pid+"/files";
      if (file) {
        if (!confirm((files.length?"Nahradit":"Trvale odstranit")+" podklad „"+file.filename+"“ v projektu „"+this.project.name+"“?")) return;
        url+="/change";
        form.append("asset",file.id);
        form.append("action",files.length?"replace":"remove");
        if (files.length) form.append("file",files[0]);
      } else {
        for (const upload of files) form.append("files",upload);
      }
      return this.write(async()=>{
        this.doc=await this.portalApi(url,form);
        this.$emit("documents-changed",this.doc);
      },"Podklady projektu jsou aktualizované.");
    },
  },
  template:`
  <dialog ref="panel" class="user-settings" @cancel.prevent="close" aria-labelledby="account-title">
    <header class="dialog-head">
      <h2 id="account-title">Nastavení</h2>
      <button type="button" class="close" aria-label="Zavřít" :disabled="saving" @click="close"><ui-icon name="close"></ui-icon></button>
    </header>
    <nav aria-label="Nastavení účtu" class="settings-sections">
      <button type="button" v-for="(label,key) in sections" :key="key" :disabled="saving"
        :aria-current="section===key?'page':null" @click="switchSection(key)">{{label}}</button>
    </nav>
    <div v-if="loading" role="status">Načítám…</div>
    <div v-else-if="error" role="alert" class="settings-alert">
      {{error}}
      <button type="button" class="link" v-if="!dirty" @click="load(section,pid)">Načíst znovu</button>
    </div>
    <div v-if="notice" role="status" class="settings-success">{{notice}}</div>
    <form v-if="draft" @submit.prevent="save">
      <fieldset :disabled="saving">
        <div v-if="profile" class="profile-fields">
          <label>Jméno a příjmení<input v-model.trim="profile.name" autocomplete="name" maxlength="90" minlength="2" required></label>
          <label>{{user.admin?'Přihlašovací jméno':'Přihlašovací e-mail'}}<input :value="user.login" readonly></label>
          <label>Organizace<input v-model.trim="profile.organization" autocomplete="organization" maxlength="160"></label>
          <label>Telefon<input v-model.trim="profile.phone" type="tel" autocomplete="tel" maxlength="40"></label>
        </div>
        <div v-else class="privacy-choices">
          <label><input type="checkbox" v-model="privacy.acknowledged" required> Souhlasím s podmínkami pilotu a beru na vědomí <a href="/ochrana-udaju" target="_blank" rel="noopener">informace o zpracování osobních údajů</a>.</label>
          <h3>Dobrovolné souhlasy</h3>
          <label><input type="checkbox" v-model="privacy.development"> Povoluji použít anonymizované technické údaje a výřezy z mých podkladů pro další vývoj aplikace.</label>
          <label><input type="checkbox" v-model="privacy.thesis"> Povoluji použít anonymizované technické údaje a výřezy z mých podkladů v diplomové práci a její obhajobě.</label>
          <label v-if="privacy.sunio_mailing!==undefined"><input type="checkbox" v-model="privacy.sunio_mailing"> Chci dostávat novinky a nabídky SUNIO. Souhlasím s předáním mého e-mailu společnosti MAVIAN, s.r.o., pro tento účel. Odběr mohu <a href="/ochrana-udaju#sunio" target="_blank" rel="noopener">kdykoli zrušit</a>.</label>
        </div>
        <footer><button type="submit" class="primary" :disabled="!dirty">{{saving?'Ukládám…':'Uložit změny'}}</button></footer>
      </fieldset>
    </form>
    <template v-else-if="files">
      <p>Dokumenty zůstanou u vašeho účtu. Do projektů ani do průkazů se automaticky nepřidají.</p>
      <small>PDF, PNG nebo JPEG do 5 MB. Nenahrávejte soukromé klíče ani hesla.</small>
      <input hidden ref="ownInput" type="file" accept=".pdf,.png,.jpg,.jpeg" @change="upload">
      <div class="setting-file" v-for="(label,key) in kinds" :key="key" role="group" :aria-label="label">
        <div><strong>{{label}}</strong>
          <template v-if="files[key]">
            <a :href="windowLink('/auth/documents/'+key+'?version='+files[key].version)" download>{{files[key].name}}</a>
            <small>{{size(files[key].bytes)}}</small>
          </template>
        </div>
        <div class="setting-actions">
          <button type="button" class="secondary" :disabled="saving" @click="pick(key)">{{files[key]?'Nahradit':'Nahrát'}}</button>
          <button type="button" class="link remove" v-if="files[key]" :disabled="saving" @click="removeOwn(key)">Odstranit</button>
        </div>
      </div>
    </template>
    <template v-else-if="section==='projects' && !loading">
      <p v-if="!projects.length && !error">Po založení projektu zde najdete jeho podklady.</p>
      <template v-if="projects.length">
        <label class="project-field">Projekt
          <select :value="pid" :disabled="saving" @change="load('projects',$event.target.value)">
            <option v-for="p in projects" :key="p.id" :value="p.id">{{p.name}}{{p.archived_at?' · archiv':''}}</option>
          </select>
        </label>
        <template v-if="doc">
          <input type="file" hidden ref="projectInput" :multiple="!selected?.file" @change="upload">
          <div class="document-summary">
            <span>Počet podkladů · {{originals.length}}</span>
            <button type="button" class="primary" v-if="editable" :disabled="saving" @click="pick('project')">Přidat soubory</button>
          </div>
          <small v-if="!editable">{{pid===currentId && blockEditing?'Před úpravou podkladů uložte rozpracované zadání.':'Podklady jsou po zahájení zpracování a v archivu jen ke čtení.'}}</small>
          <div v-for="f in originals" :key="f.id" class="setting-file" role="group" :aria-label="f.filename">
            <div><a :href="windowLink('/api/projects/'+doc.id+'/assets/'+f.id)" download>{{f.filename}}</a>
              <small>{{size(f.bytes)}}{{sourceLocked(f)?' · Odevzdaný dotazník · jen ke čtení':''}}</small>
            </div>
            <div v-if="editable && !sourceLocked(f)" class="setting-actions">
              <button class="secondary" type="button" :disabled="saving" @click="pick('project',f)">Nahradit</button>
              <button class="link remove" type="button" :disabled="saving" @click="changeProject(f)">Odstranit</button>
            </div>
          </div>
        </template>
      </template>
    </template>
    <small v-if="saving && !draft" role="status">Ukládám změny…</small>
  </dialog>`,
};
AccountMenu.components={AccountSettings};
