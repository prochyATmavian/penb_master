import {windowLink} from "./session.js?v=2";

export const HeatedRooms = {
  props:{plan:Object, doc:Object, base:String, busy:Boolean, notice:String, persist:Function, answered:Boolean},
  data:()=>({page:0,zoom:1,ready:false,failed:false,heated:true,pins:[],focus:-1,confirmed:false,open:false}),
  computed:{
    pages(){
      return this.plan.pages.map(p=>({...p,file:this.doc.evidence.find(f=>f.id===p.asset_id)}))
        .filter(p=>p.file?.preview).sort((a,b)=>this.rank(b)-this.rank(a));
    },
    current(){return this.pages[this.page];},
    options(){
      return this.plan.rooms.map((r,i)=>({...r,i})).sort((a,b)=>Number(this.here(b))-Number(this.here(a)));
    },
    count(){return this.pins.filter(p=>p.heated).length;},
    valid(){return this.pins.length ? this.confirmed && this.count : this.plan.pins.length;},
    title(){return this.plan.pins.length?'Upravit místnosti v půdorysu':'Označit vytápěné místnosti';},
  },
  methods:{
    rank(p){return p.priority+(p.file.studio_role==='floorplan'?3:0);},
    url(p,small=false){
      const id=encodeURIComponent(p.asset_id);
      const path=this.base ? this.base+"/files/"+id :
        "/api/projects/"+encodeURIComponent(this.doc.id)+"/assets/"+id+"/page";
      return windowLink(path+"?page="+p.page+(small&&!this.base?"&thumbnail=true":""));
    },
    here(p){return this.current?.asset_id===p.asset_id && this.current?.page===p.page;},
    show(){
      if(this.busy||!this.pages.length)return;
      this.pins=this.plan.pins.map(p=>({...p}));
      this.focus=-1;this.page=Math.max(0,this.pages.findIndex(p=>this.pins.some(r=>r.page===p.page&&r.asset_id===p.asset_id)));
      this.zoom=1;this.confirmed=false;this.failed=false;this.ready=false;this.open=true;
      this.$nextTick(()=>this.$refs.modal.showModal());
    },
    goto(i){
      if(this.page===i)return;
      this.ready=false;this.failed=false;this.page=i;this.zoom=1;
      this.$refs.canvas.scrollTo(0,0);
    },
    select(i){
      this.focus=i;
      const pin=this.pins[i];
      if(!this.here(pin))this.goto(this.pages.findIndex(p=>p.page===pin.page&&p.asset_id===pin.asset_id));
      this.$nextTick(()=>this.$refs['line'+i]?.[0]?.scrollIntoView({block:'nearest'}));
    },
    add(e){
      if(this.base||!this.ready||this.pins.length>=250)return;
      const rect=e.currentTarget.getBoundingClientRect();
      const xy=(v,d)=>Math.min(10000,Math.max(0,Math.round(10000*v/d)));
      const {asset_id,page}=this.current;
      this.pins.push({asset_id,page,heated:this.heated,label:"",room:null,
        x:xy(e.clientX-rect.left,rect.width),y:xy(e.clientY-rect.top,rect.height)});
      this.confirmed=false;
      this.select(this.pins.length-1);
    },
    remove(i){this.pins.splice(i,1);this.focus=-1;this.confirmed=false;},
    async save(){
      if(this.busy||this.base||!this.valid)return;
      if(await this.persist({rooms:this.pins}))this.$refs.modal.close();
    },
  },
  template:`
  <section v-if="pages.length" class="heat-entry">
    <img v-if="!base" :src="url(pages[0],true)" alt="" loading="lazy" @error="$event.target.hidden=true">
    <div><strong>Vytápěné místnosti</strong>
      <p v-if="plan.pins.length">Vytápěné {{plan.pins.filter(p=>p.heated).length}} · Nevytápěné {{plan.pins.filter(p=>!p.heated).length}}
      <span v-if="plan.takeoff"> · čistá plocha {{plan.takeoff.net_floor_area_m2.toLocaleString('cs')}} m²</span></p>
      <p v-else>{{answered?'Vymezení už je vyplněné. Můžete ho nahradit výběrem v půdorysu.':'Místo vypisování místností můžete kliknout přímo do výkresu.'}}</p>
    </div>
    <button type="button" class="secondary" :disabled="busy" @click="show">{{base?'Prohlédnout půdorysy':title}}</button>
    <dialog v-if="open" ref="modal" class="heat-modal" aria-label="Vytápěné místnosti" @close="open=false" @cancel="busy && $event.preventDefault()">
      <header><strong>Vytápěné místnosti</strong>
        <button type="button" class="link" :disabled="busy" @click="$refs.modal.close()">Zavřít</button>
      </header>
      <div class="heat-toolbar">
        <select aria-label="Výkres a stránka" :value="page" @change="goto(Number($event.target.value))">
          <option v-for="(p,i) in pages" :value="i">{{rank(p)?'Možný půdorys · ':''}}{{p.file.filename}} · str. {{p.page}}</option>
        </select>
        <button type="button" :disabled="page===0" @click="goto(page-1)" aria-label="Předchozí výkres">←</button>
        <button type="button" :disabled="page===pages.length-1" @click="goto(page+1)" aria-label="Další výkres">→</button>
        <select aria-label="Přiblížení" v-model="zoom"><option v-for="n in [1,1.5,2,3,4]" :value="n">{{n*100}} %</option></select>
      </div>
      <div class="heat-grid">
        <div class="heat-canvas" ref="canvas">
          <p v-if="failed" role="alert">Výkres nelze zobrazit. Zvolte jinou stránku nebo použijte slovní odpověď.</p>
          <p v-else-if="!ready" role="status">Načítám výkres…</p>
          <div class="heat-sheet" :style="{width:(zoom*100)+'%'}" v-show="!failed">
            <img :key="page" :src="url(current)" :alt="current.file.filename+' · strana '+current.page" @load="ready=true" @error="failed=true"
                 @click="add" draggable="false" :class="{editable:!base}">
            <template v-for="(p,i) in pins">
              <button type="button" class="heat-dot" v-if="ready&&here(p)" :class="{cold:!p.heated,selected:focus===i}"
                :style="{left:p.x/100+'%',top:p.y/100+'%'}" :aria-label="'Bod '+(i+1)+(p.heated?' vytápěná':' nevytápěná')" @click="select(i)">{{i+1}}</button>
            </template>
          </div>
        </div>
        <aside>
          <template v-if="!base">
            <p>Vyberte režim a klikněte do každé místnosti. Název můžete doplnit nebo vybrat z tabulky.</p>
            <div class="heat-brush">
              <button type="button" :aria-pressed="heated" @click="heated=true">Vytápěná</button>
              <button type="button" class="cold" :aria-pressed="!heated" @click="heated=false">Nevytápěná</button>
            </div>
          </template>
          <div class="heat-list">
            <p v-if="!pins.length">Zatím není označena žádná místnost.</p>
            <article v-for="(p,i) in pins" :ref="'line'+i" :class="{active:i===focus}">
              <div><button type="button" class="link" @click="select(i)">Bod {{i+1}} · str. {{p.page}}</button>
                <button v-if="!base" type="button" class="link" @click="remove(i)">Odebrat</button></div>
              <select v-if="options.length" :aria-label="'Řádek tabulky pro bod '+(i+1)" v-model="p.room" :disabled="!!base" @change="confirmed=false">
                <option :value="null">Vlastní název</option>
                <option v-for="r in options" :value="r.i" :disabled="pins.some(other=>other!==p && other.room===r.i)">
                  {{r.storey}}. podl. · {{r.label}} · {{r.area_m2}} m² · str. {{r.page}}
                </option>
              </select>
              <input v-if="p.room==null" :ref="'name'+i" type="text" v-model="p.label" :readonly="!!base" :aria-label="'Místnost '+(i+1)"
                :placeholder="'Místnost '+(i+1)+' · název nepovinný'" maxlength="100" @input="confirmed=false">
              <select :aria-label="'Vytápění bodu '+(i+1)" v-model="p.heated" :disabled="!!base" @change="confirmed=false">
                <option :value="true">Vytápěná</option><option :value="false">Nevytápěná</option>
              </select>
            </article>
          </div>
          <small>Pro součet čisté plochy propojte všechny místnosti podlaží s tabulkou. Z bodů samotných nelze určit výměry.</small>
        </aside>
      </div>
      <footer>
        <p v-if="notice" role="alert">{{notice}}</p>
        <span>Vytápěné {{count}} · Nevytápěné {{pins.length-count}}</span>
        <label v-if="!base && pins.length"><input type="checkbox" v-model="confirmed"> Výběr je úplný pro všechna hodnocená podlaží.</label>
        <button type="button" class="primary" v-if="!base" :disabled="!valid||busy" @click="save">{{pins.length||!plan.pins.length?'Uložit místnosti':'Zrušit výběr'}}</button>
      </footer>
    </dialog>
  </section>`
};
