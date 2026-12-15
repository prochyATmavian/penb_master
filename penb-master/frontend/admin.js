import { AdminProject } from "./admin-project.js?v=3";
import { FeedbackBoard } from "./pilot.js?v=11";

const date = new Intl.DateTimeFormat("cs-CZ",{dateStyle:"medium",timeStyle:"short",timeZone:"Europe/Prague"});
const timestamp = new Intl.DateTimeFormat("cs-CZ",{dateStyle:"medium",timeStyle:"medium",timeZone:"Europe/Prague"});
const normalize = text => text.normalize("NFD").replace(/\p{M}/gu,"").toLowerCase().trim();

const phases = {
  created:"Založený projekt", intake_link:"Připravený odkaz na dotazník", intake_draft:"Rozpracovaný vstupní dotazník",
  intake_submitted:"Odevzdaný vstupní dotazník", upload:"Nahrané podklady", analyzing:"Probíhá rozbor podkladů",
  analysis_failed:"Rozbor se nezdařil", questions:"Doplnění údajů", preparing:"Příprava výpočtu",
  prepare_failed:"Kontrola dotazníku", ready:"Připraveno k výpočtu", working_ready:"Připraveno ke srovnání",
  calculating:"Probíhá výpočet", calculate_failed:"Výpočet se nezdařil", working_calculate_failed:"Srovnání se nezdařilo",
  result:"Výsledek výpočtu", manual_draft:"Rozpracované ruční zadání", manual_queued:"Ruční zadání · čeká na výpočet",
  manual_calculating:"Ruční zadání · probíhá výpočet", manual_result:"Výsledek ručního výpočtu",
  manual_failed:"Ruční výpočet se nezdařil", manual_cancelled:"Ruční výpočet zastaven",
};

export function projectPhase(p) {
  if (p.cancelled && p.phase.endsWith("_failed")) {
    if (p.phase==="analysis_failed") return "Rozbor zastaven";
    if (p.phase==="prepare_failed") return "Příprava zastavena";
    return "Výpočet zastaven";
  }
  return phases[p.phase] || "Rozpracováno";
}

export function loginState(row) {
  if (row.logins || row.prior==="confirmed") return "yes";
  return row.prior==="unknown" ? "unknown" : "no";
}

const approvalStates = {
  sent: {label:"Odesláno", group:"sent"},
  queued: {label:"Ve frontě", group:"pending"},
  sending: {label:"Odesílá se", group:"pending"},
  retry: {label:"Čeká na další pokus", group:"pending"},
  failed: {label:"Odeslání selhalo", group:"problem"},
  unconfigured: {label:"Chybí nastavení", group:"problem"},
  missing: {label:"Bez záznamu", group:"missing"},
  admin: {label:"Nevztahuje se", group:"admin"},
};

export function approvalState(user) {
  if(user.admin) return approvalStates.admin;
  if(user.mail_state==="queued" && user.mail_attempts>0) return approvalStates.retry;
  return approvalStates[user.mail_state] || approvalStates.missing;
}

const activityLabels={
  login:"Přihlášení", logout:"Odhlášení", guide:"Zavření uvítacího okna",
  profile:"Úprava profilu", privacy:"Uložení nastavení soukromí",
  document:"Uložení osobního dokumentu", remove_document:"Odstranění osobního dokumentu",
  create:"Založení projektu", open:"Otevření projektu", archive:"Archivace projektu",
  restore:"Obnovení projektu z archivu", discard:"Odstranění projektu",
  invite:"Vytvoření odkazu na dotazník", revoke:"Zrušení odkazu na dotazník",
  intake_save:"Uložení rozpracovaného dotazníku", intake_submit:"Odeslání vstupního dotazníku",
  upload:"Nahrání podkladů", replace_file:"Nahrazení podkladu", remove_file:"Odstranění podkladu",
  description:"Uložení popisu budovy", analyze:"Spuštění rozboru podkladů", recheck:"Nová kontrola podkladů",
  answer:"Uložení odpovědí", undo:"Vrácení poslední odpovědi", address:"Spuštění kontroly adresy",
  prepare:"Spuštění přípravy výpočtu", comparison:"Spuštění přípravy srovnání",
  calculate:"Spuštění výpočtu PENB", stop:"Žádost o zastavení zpracování",
  manual_save:"Uložení ručního zadání", manual_calculate:"Spuštění ručního výpočtu",
  penb:"Stažení PENB v PDF", export:"Stažení výstupu výpočtu",
  bug:"Nahlášení chyby", idea:"Odeslání podnětu", review:"Odeslání hodnocení PENB",
};

export const UserHistory = {
  inject:["portalApi"],
  props:{uid:Number, revision:Number},
  data:()=>({events:[], since:"", before:null, logins:false, pending:false, error:"", request:0}),
  mounted(){ this.load(); },
  watch:{revision(){ this.load(); }},
  methods:{
    label(action){return activityLabels[action] || "Aktivita v aplikaci";},
    when(iso){return timestamp.format(new Date(iso));},
    filter(logins){
      if(this.logins===logins)return;
      this.logins=logins;
      return this.load();
    },
    async load(append=false){
      const request=++this.request;
      this.pending=true;
      this.error="";
      if(!append){this.before=null;this.events=[];}
      const params=new URLSearchParams();
      if(this.logins)params.set("logins","true");
      if(this.before)params.set("before",this.before);
      try{
        const path="/auth/admin/users/"+this.uid+"/activity";
        const page=await this.portalApi(path+(params.toString()?"?"+params:""));
        if(request!==this.request)return;
        this.events.push(...page.events);
        this.since=page.since;
        this.before=page.before;
      }catch(e){if(request===this.request)this.error=e.message;}
      finally{if(request===this.request)this.pending=false;}
    },
  },
  template:`
    <section class="event-history" aria-label="Historie aktivit">
      <div class="activity-subhead">
        <h2>Historie aktivit</h2>
        <div class="event-filter" role="group" aria-label="Typ aktivity">
          <button type="button" :aria-pressed="!logins" @click="filter(false)">Vše</button>
          <button type="button" :aria-pressed="logins" @click="filter(true)">Jen přihlášení</button>
        </div>
      </div>
      <p v-if="since" class="event-hint">Pražský čas · Historie od {{when(since)}}. Starší záznamy jsou neúplné.</p>
      <ol v-if="events.length" :aria-busy="pending">
        <li v-for="e in events" :key="e.id" :class="{'event-login':e.action==='login'}">
          <time :datetime="e.happened">{{when(e.happened)}}</time>
          <strong>{{label(e.action)}}</strong>
          <span v-if="e.has_project">{{e.project || 'Odstraněný projekt'}}</span>
        </li>
      </ol>
      <p v-if="error" role="alert">{{error}} <button class="link" @click="load(!!before)">Zkusit znovu</button></p>
      <p v-else-if="pending" role="status">Načítám historii…</p>
      <p v-else-if="!events.length" role="status">{{logins?'Žádná zaznamenaná přihlášení.':'Zatím žádná zaznamenaná aktivita.'}}</p>
      <button v-else-if="before" class="link event-more" @click="load(true)">Zobrazit starší záznamy</button>
    </section>`,
};

export const AdminBoard = {
  components:{FeedbackBoard,UserHistory,AdminProject},
  inject:["portalApi"],
  props:{section:String, unread:Number},
  emits:["home","changed","section","view"],
  data:()=>({users:[], since:"", search:"", filter:"", mailFilter:"", selected:null, preview:null, projects:[], author:null,
    loading:false, loadingDetail:false, error:"", detailError:"", request:0, reportBusy:false}),
  computed:{
    mailCounts(){
      const counts={sent:0, pending:0, problem:0, missing:0};
      for (const user of this.users) if(!user.admin) counts[approvalState(user).group]++;
      return counts;
    },
    visible(){
      const q=normalize(this.search);
      return this.users.filter(u=>(!this.filter || loginState(u)===this.filter) &&
        (!this.mailFilter || approvalState(u).group===this.mailFilter) &&
        (!q || normalize(u.name+" "+u.login).includes(q)));
    },
  },
  mounted(){ if (this.section==="uzivatele") this.refresh(); },
  methods:{
    projectPhase,
    approvalState,
    syncMail(notices){
      const byId=new Map(notices.filter(n=>n.status==="active").map(n=>[n.id,n]));
      for (const u of this.users) {
        const n=byId.get(u.id);
        if(n) Object.assign(u,{mail_state:n.mail_state,mail_sent_at:n.mail_sent_at,mail_attempts:n.mail_attempts});
      }
    },
    showProblems(){
      this.filter="";
      this.search="";
      this.mailFilter="problem";
    },
    showView(user,project){
      this.preview=null;
      this.$emit("view",{user,project});
    },
    when(iso){return date.format(new Date(iso));},
    lastLogin(user){
      if (user.last_login) return this.when(user.last_login);
      if (user.prior==="confirmed") return "Přihlášen dříve";
      if (user.prior==="unknown") return "Historie neznámá";
      return "Zatím nikdy";
    },
    async refresh(){
      if (this.section==="hlaseni") return this.$refs.feedback?.refresh();
      if (this.loading) return;
      this.loading=true;
      this.error="";
      try {
        const {users,since}=await this.portalApi("/auth/admin/users");
        this.users=users;
        this.since=since;
        if (this.selected) await this.details(users.find(u=>u.id===this.selected));
      } catch(e){this.error=e.message;}
      finally{this.loading=false;}
    },
    async details(user){
      const request=++this.request;
      this.selected=user?.id ?? null;
      this.projects=[];
      this.detailError="";
      this.loadingDetail=!!user;
      if(!user)return;
      try {
        const projects=await this.portalApi("/auth/admin/users/"+user.id+"/projects");
        if(this.request!==request)return;
        this.projects=projects;
        user.projects=projects.length;
        user.archived=projects.filter(p=>p.archived).length;
      } catch(e){if(this.request===request)this.detailError=e.message;}
      finally{if(this.request===request)this.loadingDetail=false;}
    },
    reports(user=null){
      this.author=user;
      this.$emit("section","hlaseni");
    },
    async accounts(login=""){
      this.author=null;
      if(login){
        this.filter="";
        this.mailFilter="";
        this.search=login;
        this.details(null);
      }
      this.$emit("section","uzivatele");
      await this.$nextTick();
      await this.refresh();
      if(login)await this.details(this.users.find(u=>u.login===login));
    },
  },
  template:`
    <section class="project-home admin-board" aria-labelledby="admin-title">
      <button class="link return-projects" @click="$emit('home')"><ui-icon name="back"></ui-icon>Moje projekty</button>
      <div class="home-top">
        <h1 id="admin-title" tabindex="-1">Administrace</h1>
        <div class="admin-actions">
          <slot></slot>
          <button class="secondary" :disabled="loading || reportBusy" @click="refresh" aria-label="Obnovit" title="Obnovit">
            <ui-icon name="repeat"></ui-icon><span>Obnovit</span>
          </button>
        </div>
      </div>
      <nav class="library-tabs admin-tabs" aria-label="Administrace">
        <button :aria-pressed="section==='uzivatele'" @click="accounts()">Uživatelé</button>
        <button :aria-pressed="section==='hlaseni'" @click="reports()">Zpětná vazba <span v-if="unread" title="Nová hlášení">{{unread}}</span></button>
      </nav>
      <admin-project v-if="preview" v-bind="preview" :phase-label="projectPhase"
        @view="showView(preview.user,preview.project)" @close="preview=null" @updated="Object.assign(preview.project,$event)"></admin-project>
      <template v-if="section==='uzivatele'">
        <p v-if="since" class="activity-caption">Úspěšná přihlášení počítáme od {{when(since)}}. Projekty zahrnují i archiv.</p>
        <div class="account-filters">
          <input type="search" v-model="search" placeholder="Hledat jméno nebo e-mail" aria-label="Hledat jméno nebo e-mail">
          <select v-model="filter" aria-label="Podle přihlášení">
            <option value="">Všechny účty</option>
            <option value="yes">Přihlásili se</option>
            <option value="no">Zatím se nepřihlásili</option>
            <option value="unknown">Neznámá historie</option>
          </select>
          <select v-model="mailFilter" aria-label="E-mail po schválení registrace">
            <option value="">E-mail po schválení</option>
            <option value="sent">Odesláno ({{mailCounts.sent}})</option>
            <option value="pending">Probíhá odesílání ({{mailCounts.pending}})</option>
            <option value="problem">Problém s odesláním ({{mailCounts.problem}})</option>
            <option value="missing">Bez záznamu ({{mailCounts.missing}})</option>
          </select>
          <small role="status" v-if="since">Zobrazeno {{visible.length}} z {{users.length}}</small>
        </div>
        <p v-if="mailCounts.problem" class="approval-warning" role="status">
          <button class="link" @click="showProblems">Problém s odesláním ({{mailCounts.problem}})</button>
          V notifikačním centru můžete ve vyřízených žádostech odeslání zopakovat.
        </p>
        <p v-if="error" class="entry-error" role="alert">{{error}}</p>
        <p v-if="!visible.length && !error" class="demo-first" role="status">{{loading?'Načítám účty…':'Žádný účet neodpovídá výběru.'}}</p>
        <div v-if="visible.length" class="panel activity-list" :aria-busy="loading">
          <div class="activity-grid activity-head" aria-hidden="true">
            <span>Uživatel</span><span>E-mail po schválení</span><span>Přihlášení</span><span>Naposledy</span><span>Projekty</span>
          </div>
          <article v-for="u in visible" :key="u.id" :class="{expanded:selected===u.id}">
            <button type="button" class="activity-grid activity-toggle" :aria-expanded="selected===u.id"
              @click="details(selected===u.id?null:u)">
              <span class="activity-name"><strong>{{u.name}}</strong> <small v-if="u.admin">Správce</small><span>{{u.login}}</span></span>
              <span class="approval-mail" :data-state="approvalState(u).group">
                <span>E-mail po schválení</span>
                <strong>{{approvalState(u).label}}</strong>
                <time v-if="u.mail_state==='sent' && u.mail_sent_at" :datetime="u.mail_sent_at">{{when(u.mail_sent_at)}}</time>
              </span>
              <span class="activity-number"><span>Přihlášení</span> {{u.logins}}</span>
              <span class="activity-date" :class="{muted:!u.last_login}"><span>Naposledy</span> {{lastLogin(u)}}</span>
              <span class="activity-number"><span>Projekty</span> {{u.projects}}</span>
              <ui-icon name="chevron"></ui-icon>
            </button>
            <div class="activity-detail" v-if="selected===u.id">
              <p v-if="!u.admin" class="approval-note">
                <template v-if="u.mail_state==='sent'">Poštovní server zprávu přijal. Doručení do schránky nelze ověřit.</template>
                <template v-else-if="approvalState(u).group==='missing'">U tohoto účtu nelze zpětně ověřit, zda e-mail po schválení odešel.</template>
                <template v-else>E-mail po schválení · {{approvalState(u).label}}</template>
                <span v-if="u.mail_attempts">Počet pokusů {{u.mail_attempts}}</span>
              </p>
              <div class="activity-subhead">
                <h2>Projekty <span>{{u.projects}}<template v-if="u.archived"> · v archivu {{u.archived}}</template></span></h2>
                <button class="link" v-if="u.feedback" @click="reports(u)">Zpětná vazba ({{u.feedback}}) →</button>
              </div>
              <p v-if="detailError" role="alert">{{detailError}} <button class="link" @click="details(u)">Zkusit znovu</button></p>
              <p v-else-if="loadingDetail" role="status">Načítám projekty…</p>
              <p v-else-if="!projects.length">Uživatel zatím nemá žádné projekty.</p>
              <ul v-else>
                <li class="admin-project-row" v-for="project in projects" :key="project.id">
                  <strong>{{project.name}} <small v-if="project.archived">Archiv</small></strong>
                  <span>{{projectPhase(project)}}</span>
                  <div class="admin-project-tools">
                    <button class="link" aria-haspopup="dialog" :aria-label="'Otevřít projekt ' + project.name"
                      @click="preview={user:u,project}">Detail</button>
                    <button class="secondary" :data-view-id="project.id" :aria-label="'Pohled uživatele · '+project.name"
                      @click="showView(u,project)"><ui-icon name="eye"></ui-icon>Pohled uživatele</button>
                  </div>
                </li>
              </ul>
              <user-history :key="u.id" :uid="u.id" :revision="request"></user-history>
            </div>
          </article>
        </div>
      </template>
      <template v-else>
        <div v-if="author" class="activity-author">
          <button class="link" @click="accounts(author.login)">{{author.name}} · {{author.login}}</button>
          <button class="link" @click="author=null">Zobrazit všechny</button>
        </div>
        <feedback-board ref="feedback" :author="author?.login" @changed="$emit('changed')" @busy="reportBusy=$event" @account="accounts"></feedback-board>
      </template>
    </section>`,
};
