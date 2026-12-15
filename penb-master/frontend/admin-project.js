import { windowLink } from "./session.js?v=2";

const dates = new Intl.DateTimeFormat("cs-CZ", {dateStyle:"medium",timeStyle:"medium",timeZone:"Europe/Prague"});
const numbers = new Intl.NumberFormat("cs-CZ", {maximumFractionDigits:4});
const steps = {
  "studio-analysis":"Rozbor podkladů", "studio-prepare":"Příprava výpočtu",
  "studio-working-map":"Příprava srovnání", "studio-working-calc":"Srovnávací výpočet",
  "studio-facades-calc":"Výpočet PENB", "penb-pipeline":"Výpočet PENB", "studio-manual":"Ruční výpočet",
};
const statuses = {queued:"Čeká",running:"Probíhá",complete:"Dokončeno",cancelled:"Zastaveno",failed:"Nezdařilo se"};
const reasons = {
  monthly_limit:"Tento pokus přerušil tehdejší společný limit pro zpracování podkladů. Vlastník může zpracování zopakovat se stejnými soubory. Přerušený pokus se do limitu dokončených PENB nepočítá.",
  timeout:"Zpracování překročilo časový limit.",
  failed:"Zpracování se nepodařilo dokončit. Podrobnosti ověřte v záznamech serveru podle času běhu.",
};

export function adminProjectPath(user,project) {
  return "/auth/admin/users/"+user.id+"/projects/"+encodeURIComponent(project.id);
}

export const AdminProject = {
  inject:["portalApi"],
  props:{user:Object,project:Object,phaseLabel:Function,initialFile:Object},
  emits:["close","updated","view"],
  data:()=>({detail:null,busy:false,error:"",tab:"Průběh",file:null,page:1,text:"",loading:false,
    fileError:"",request:0}),
  computed:{
    base(){return adminProjectPath(this.user,this.project);},
    tabs(){return ["Průběh","Podklady","Zadání",...(this.detail?.result?["Výsledek"]:[])];},
    fileUrl(){return this.base+"/files/"+encodeURIComponent(this.file.id)+"?page="+this.page;},
  },
  async mounted(){
    this.$refs.modal.showModal();
    await this.reload();
    if(this.initialFile && this.detail){
      this.select("Podklady");
      const file=this.detail.files.find(f=>f.id===this.initialFile.id);
      if(file?.mode)await this.show(file,this.initialFile.page);
    }
  },
  beforeUnmount(){this.request++;},
  methods:{
    windowLink,
    when(iso){return dates.format(new Date(iso));},
    pages(n){return n===1?"strana":n>=2 && n<=4?"strany":"stran";},
    step(job){return steps[job.kind] || "Zpracování";},
    status(job){return statuses[job.status] || "Neznámý stav";},
    reason(job){return reasons[job.reason];},
    value(v){
      if(v==null)return "Nevyplněno";
      if(typeof v==="boolean")return v?"Ano":"Ne";
      if(typeof v==="number")return numbers.format(v);
      if(Array.isArray(v) && v.every(entry=>typeof entry!=="object"))return v.join(", ");
      return typeof v==="object"?JSON.stringify(v,null,2):v;
    },
    select(tab){
      this.tab=tab;
      this.file=null;
      this.request++;
      if(this.$refs.body)this.$refs.body.scrollTop=0;
    },
    async reload(){
      if(this.busy)return;
      this.select(this.tab);
      const request=this.request;
      this.busy=true;
      this.error="";
      this.detail=null;
      try{
        const data=await this.portalApi(this.base);
        if(this.request!==request)return;
        this.detail=data;
        if(!this.tabs.includes(this.tab))this.tab="Průběh";
        const {phase,cancelled,archived,name}=data;
        this.$emit("updated",{phase,cancelled,archived,name});
      }catch(e){this.error=e.message;}
      finally{this.busy=false;}
    },
    async show(file,page=1){
      if(!Number.isInteger(page) || page<1 || page>(file.pages||1))return;
      const request=++this.request;
      this.file=file;
      this.page=page;
      this.text="";
      this.fileError="";
      this.loading=true;
      this.$refs.body.scrollTop=0;
      if(file.mode==="text"){
        try{
          const data=await this.portalApi(this.fileUrl);
          if(this.request===request)this.text=data.text;
        }catch(e){if(this.request===request)this.fileError=e.message;}
        finally{if(this.request===request)this.loading=false;}
      }
    },
  },
  template:`
    <dialog ref="modal" class="admin-inspect" aria-labelledby="inspected-title" @close="$emit('close')">
      <header class="dialog-head">
        <div>
          <small>{{user.name}} · Pouze pro čtení</small>
          <h2 id="inspected-title">{{project.name}}</h2>
          <p>{{phaseLabel(project)}}<span v-if="project.archived"> · Archiv</span></p>
        </div>
        <button v-if="!initialFile" class="secondary" @click="$emit('view')"><ui-icon name="eye"></ui-icon>Pohled uživatele</button>
        <button class="link" :disabled="busy" @click="reload">Obnovit</button>
        <button class="secondary" autofocus @click="$refs.modal.close()">Zavřít</button>
      </header>
      <nav class="library-tabs" aria-label="Náhled projektu" v-if="detail">
        <button v-for="name in tabs" :key="name" :aria-pressed="name===tab" @click="select(name)">
          {{name}}<span v-if="name==='Podklady'"> ({{detail.files.length}})</span>
        </button>
      </nav>
      <div class="inspect-body" ref="body">
        <p v-if="busy" role="status">Načítám projekt…</p>
        <p v-else-if="error" role="alert">{{error}}</p>
        <template v-else-if="detail">
          <template v-if="tab==='Průběh'">
            <p v-if="!detail.jobs.length">Zpracování zatím nebylo spuštěno.</p>
            <article v-for="(job,index) in detail.jobs" :key="index" class="inspect-job">
              <div><h3>{{step(job)}}</h3><strong :class="{failed:job.reason}">{{status(job)}}</strong></div>
              <small>{{when(job.started || job.created)}}<template v-if="job.finished"> – {{when(job.finished)}}</template></small>
              <div class="inspect-progress" v-if="job.total">
                <progress :value="job.done" :max="job.total"></progress>{{job.done}} z {{job.total}} {{pages(job.total)}}
              </div>
              <p v-if="job.reason" class="inspect-warning">{{reason(job)}}</p>
            </article>
            <p v-for="warning in detail.warnings" :key="warning" class="inspect-warning">{{warning}}</p>
          </template>
          <template v-else-if="tab==='Podklady'">
            <template v-if="file">
              <div class="inspect-pages">
                <button class="link" @click="select('Podklady')">← Všechny podklady</button>
                <template v-if="file.pages>1">
                  <button class="link" :disabled="page===1" @click="show(file,page-1)">Předchozí</button>
                  <label><input type="number" aria-label="Strana" :min="1" :max="file.pages" :value="page"
                    @change="show(file,$event.target.valueAsNumber);$event.target.value=page"> z {{file.pages}}</label>
                  <button class="link" :disabled="page===file.pages" @click="show(file,page+1)">Další</button>
                </template>
              </div>
              <h3>{{file.name}}</h3>
              <p v-if="loading" role="status">Načítám náhled…</p>
              <p v-if="fileError" role="alert">{{fileError}}</p>
              <img v-else-if="file.mode==='image'" :src="windowLink(fileUrl)" :key="fileUrl" :alt="file.name+' · strana '+page"
                @load="loading=false" @error="loading=false;fileError='Náhled strany není dostupný.'">
              <p v-else-if="!loading" class="inspect-text">{{text || 'Soubor neobsahuje čitelný text.'}}</p>
            </template>
            <template v-else>
              <p v-if="!detail.files.length">Zatím nebyly vloženy žádné podklady.</p>
              <div v-for="f in detail.files" :key="f.id" class="inspect-file">
                <span>{{f.name}} <small v-if="f.pages>1"> · {{f.pages}} {{pages(f.pages)}}</small></span>
                <button class="link" v-if="f.mode" @click="show(f)">{{f.questionnaire?'Otevřít dotazník':'Zobrazit'}}</button>
                <small v-else>Bez náhledu</small>
              </div>
            </template>
          </template>
          <template v-else-if="tab==='Zadání'">
            <p v-if="detail.files.some(f=>f.questionnaire)">Odevzdaný vstupní dotazník najdete v části <button class="link" @click="select('Podklady')">Podklady</button>.</p>
            <p v-if="!detail.groups.length && !detail.warnings.length">Pro výpočet zatím nejsou uložené žádné hodnoty.</p>
            <p v-for="warning in detail.warnings" :key="warning" class="inspect-warning">{{warning}}</p>
            <details v-for="(group,i) in detail.groups" :key="i" :open="i===0">
              <summary>{{group.title}} <small>({{group.rows.length}})</small></summary>
              <dl><div v-for="(r,j) in group.rows" :key="j">
                <dt>{{r.label}}</dt><dd>{{value(r.value)}} {{r.unit || ''}}</dd>
              </div></dl>
            </details>
          </template>
          <template v-else-if="detail.result">
            <h3 v-if="detail.result.grade">Energetická třída {{detail.result.grade}}</h3>
            <dl><div v-for="r in detail.result.rows" :key="r.label">
              <dt>{{r.label}}</dt><dd>{{value(r.value)}} {{r.unit}} {{r.grade || ''}}</dd>
            </div></dl>
            <a v-if="detail.result.pdf" :href="windowLink(base+'/penb.pdf')" download>Stáhnout náhled PENB v PDF</a>
          </template>
        </template>
      </div>
    </dialog>`,
};
