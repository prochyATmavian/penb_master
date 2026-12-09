import {localized,kinds} from "./objects.js?v=5";
const labels={
  configuration:"Konfigurace výpočtu", services:"Technické služby", schedule:"Výkaz", assumptions:"Výchozí hodnoty",
  assessment:"Údaje pro posouzení",references:"Referenční budovy",classification:"Pro klasifikaci",requirement:"Pro požadavek",
  parameters:"Referenční parametry",u_w_m2k:"Součinitele U [W/(m²·K)]", "purpose.date":"Datum posouzení",
  "purpose.reason":"Účel průkazu","purpose.scope":"Rozsah posouzení","purpose.state":"Stav budovy","geometry.volume":"Vnější objem [m³]",
  surface_links:"Vazby konstrukcí na výkaz", original:"Původní zadání", request:"Parametry posouzení",
  values:"Parametry",rows:"Indexy řádků výkazu (od nuly)",id:"Identifikátor", boundary:"Okrajová podmínka",
  hci_w_m2k:"Vnitřní konvekční přestup [W/(m²·K)]",hri_w_m2k:"Vnitřní sálavý přestup [W/(m²·K)]",
  hce_w_m2k:"Vnější konvekční přestup [W/(m²·K)]",hre_w_m2k:"Vnější sálavý přestup [W/(m²·K)]",
  azimuth_deg:"Azimut [°]", tilt_deg:"Sklon [°]", blind_factor:"Propustnost zatažené clony",
  layers:"Vrstvy", mm:"Tloušťka [mm]", conductivity:"Vodivost [W/(m·K)]", resistance:"Tepelný odpor [m²·K/W]",
  nodal_conductance:"Vodivost mezi uzly",energy_reference_area_m2:"Energeticky vztažná plocha [m²]",
  options:"Použité parametry", zone:"Tepelná zóna", zones:"Zóny", compiled:"Zadání jádra", surfaces:"Povrchy",
  surface_inputs:"Zadané vlastnosti prvků", elements:"Konstrukce", ground:"Podlaha a zemina", hours:"Hodiny včetně rozběhu",
  heating:"Vytápění", hot_water:"Teplá voda", generator:"Zdroj", carrier:"Energonositel", kind:"Typ", performance:"Účinnost zdroje",
  emission_efficiency:"Účinnost sdílení",distribution_efficiency:"Účinnost distribuce",auxiliary_active_w:"Pomocný příkon [W]",
  sky_view:"Viditelná obloha", solar_plane:"Rovina oslunění", area_m2:"Plocha [m²]", resistance_m2k_w:"Tepelný odpor [m²·K/W]",
  window_solar_transmittance:"Propustnost celého okna", capacity_j_m2k:"Kapacita [J/(m²·K)]",mass_class:"Poloha hmoty",
  solar_absorptance:"Pohltivost", air_volume_m3:"Objem vzduchu [m³]", floor_area_m2:"Podlahová plocha [m²]",
  thermal_bridges_w_k:"Tepelné vazby [W/K]", method:"Metoda", warmup_hours:"Hodiny rozběhu", name:"Název", scope:"Rozsah",
  heating_capacity_w:"Výpočtový limit vytápění [W]", cooling_capacity_w:"Výpočtový limit chlazení [W]",
  air_capacity_wh_m3k:"Objemová kapacita vzduchu [Wh/(m³·K)]", lighting_kwh:"Osvětlení [kWh]", dhw_l:"Odběr teplé vody [l]",
  lighting_parts:"Další osvětlované části", area:"Plocha [m²]", u:"U [W/(m²·K)]", orientation:"Orientace", bridges:"Tepelné vazby",
  hot_c:"Teplá voda [°C]",cold_c:"Studená voda [°C]",pipe_length_m:"Délka potrubí [m]",storage_l:"Objem zásobníku [l]",
  ground_conductivity_w_mk:"Vodivost zeminy [W/(m·K)]",floor_resistance_m2k_w:"Odpor podlahy [m²·K/W]",
  glazing_g:"Solární faktor skla", glazed_fraction:"Podíl skla", incidence_factor:"Optická korekce", fixed_shading:"Pevné stínění",
  temperature_c:"Venkovní teplota [°C]",heating_setpoint_c:"Požadovaná teplota [°C]",airflow_m3_h:"Průtok vzduchu [m³/h]",
  internal_gains_w:"Vnitřní zisky [W]",irradiation_w_m2:"Ozáření rovin [W/m²]",sun:"Poloha slunce pro kontrolu",signature:"Otisk zadání",
};
const label = key => labels[key]||key.replaceAll("_"," ");
const fmt = n => typeof n==="number"?n.toLocaleString("cs-CZ",{maximumFractionDigits:5}):n;
const rounded = n => n.toLocaleString("cs-CZ",{maximumFractionDigits:2});
const carrier = code=>({heat_pump:"Tepelné čerpadlo",wood:"Dřevo",pellets:"Pelety",coal:"Uhlí",lpg:"LPG",fuel_oil:"Topný olej",district_other:"Dálkové teplo · ostatní soustavy",district_efficient_other:"Dálkové teplo · účinná soustava",
  district_renewable_over_80:"Dálkové teplo · více než 80 % OZE",gas:"Zemní plyn",electricity:"Elektřina"})[code]||code;
const display = x=>x===true?"Ano":x===false?"Ne":x===null?"Nezadáno":localized(x);
const object = x=>x!==null&&typeof x==="object";
const Entries = {
  name:"Entries", props:["node","title"],
  data:()=>({page:1,open:false}),
  computed:{
    array(){return Array.isArray(this.node);},
    keys(){return this.array ? Array.from({length:Math.min(25,this.node.length-(this.page-1)*25)},(_,i)=>String((this.page-1)*25+i)) : Object.keys(this.node);},
  },
  methods:{object,label,display},
  template:`
    <div class="raw-level">
      <label class="raw-pages" v-if="array&&node.length>25">Strana z {{Math.ceil(node.length/25)}} <input type="number" min="1" :max="Math.ceil(node.length/25)" :value="page" @change="page=Math.min(Math.ceil(node.length/25),Math.max(1,Math.floor(+$event.target.value)||1))"></label>
      <template v-for="k in keys" :key="k">
        <details v-if="object(node[k])" @toggle="$event.target.open && (open=true)">
          <summary>{{array?(+k+1)+'. '+(node[k].name||node[k].id||'Položka'):label(k)}} <small v-if="Array.isArray(node[k])">{{node[k].length}}</small></summary>
          <entries v-if="open" :node="node[k]"></entries>
        </details>
        <div v-else class="value-line"><span :title="k">{{array?(+k+1):label(k)}}</span><b>{{display(node[k])}}</b></div>
      </template>
    </div>`,
};
export const Inspection = {
  components:{Entries},props:["data","hasEdits","groups"], emits:["edit","back"],
  data:()=>({view:"building",day:80,hour:12,objectIndex:0}),
  computed:{
    z(){return this.data.zone;},
    separate(){return this.data.original&&this.hasEdits;},
    index(){return (Math.max(1,Math.min(365,Math.floor(+this.day)||1))-1)*24+Math.max(1,Math.min(24,Math.floor(+this.hour)||1))-1;},
    timestamp(){return new Date(Date.UTC(2025,0,Math.floor(this.index/24)+1)).toLocaleDateString("cs-CZ",{day:"numeric",month:"long",timeZone:"UTC"});},
    h(){return this.z.hours[this.index+this.z.warmup_hours];},
    building(){
      const d=this.data,z=this.z,a=d.options,c=d.configuration,water=c.hot_water;
      return [
        ["Energeticky vztažná plocha",c.energy_reference_area_m2,"m²","zone"],
        ["Čistá podlahová plocha",z.floor_area_m2,"m²","zone"],
        ["Objem vzduchu",a.air_volume_m3,"m³","zone",a.air_volume_basis==="area_times_height"?"Plocha × světlá výška":"Zadaný objem"],
        ["Tepelné vazby",z.thermal_bridges_w_k,"W/K","bridges"],
        ["Plocha obálky",d.schedule.envelope_area,"m²","envelope"],
        ["Obvod podlahy",z.ground.exposed_perimeter_m,"m","zone"],
        ["Zdroj vytápění",carrier(a.heating_source||c.heating.carrier),"","heating"],
        [c.heating.kind==="heat_pump"?"COP / účinnost rozvodu / sdílení":"Účinnost zdroje / rozvodu / sdílení",[c.heating.performance,c.heating.distribution_efficiency,c.heating.emission_efficiency].map(display).join(" / "),"","heating"],
        ["Zdroj teplé vody",carrier(a.dhw_source||water.generator.carrier),"","dhw"],
        [water.generator.kind==="heat_pump"?"COP ohřevu":"Výsledný faktor ohřevu",water.generator.performance,"","dhw",a.actual_dhw_losses||water.generator.kind==="heat_pump"?"Ztráty samostatně":"Výroba × distribuce"],
        ["Odběr vody za rok",d.schedule.water_m3_year,"m³","dhw"],
        ...(a.backup_carrier?[["Druhý zdroj",carrier(a.backup_carrier),"","heating"]]:[]),
        ["Větrání",({natural:"Přirozené",extract:"Nucený odtah",mechanical:"Rovnotlaké"})[a.vent_mode||"natural"],"","ventilation"],
        ...(c.zones.Z1.mechanical_ventilation?[["Rekuperace",c.zones.Z1.heat_recovery_efficiency*100,"%","ventilation"],["Počet ventilátorů",d.services.zones.Z1.fan_count,"","ventilation"]]:[]),
        ["Chladicí výkon",z.cooling_capacity_w/1000,"kW","cooling"],
        ["Fotovoltaika",c.pv.capacity_kwp,"kWp","pv"],
        ["Baterie",c.pv.battery_kwh,"kWh","pv"],
        ["Osvětlení za rok",d.services.zones.Z1.lighting_kwh.reduce((s,n)=>s+n,0),"kWh","lighting"],
        ["Rozběh + hodnocené období",z.warmup_hours+" + "+(z.hours.length-z.warmup_hours),"h"],
      ];
    },
    selected(){
      const {id,kind,boundary,solar_plane,mass_class,...surface}=this.z.surfaces[this.objectIndex];
      return {kind:kinds[this.data.schedule.elements[this.objectIndex].kind],
        boundary:boundary==="ground"?"Zemina":"Venkovní prostředí",...surface,
        ...(kind==="opaque"?{mass_class}:{}),solar_plane};
    },
    details(){return this.data.surface_links[this.objectIndex].values;},
    parameters(){
      const d=this.data,z=this.z,c=d.configuration,water=c.hot_water,o=d.options;
      const inputs={...d.assessment,...d.assumptions,...d.schedule,...o,...z,
        "reference_area.area":c.energy_reference_area_m2,"zones.flats":c.residential_units,
        net_floor_area_m2:z.floor_area_m2,perimeter_m:z.ground.exposed_perimeter_m,
        carrier:o.heating_source||c.heating.carrier,heating_auxiliary_w:c.heating.auxiliary_active_w,
        dhw_carrier:o.dhw_source||water.generator.carrier,dhw_auxiliary_w:water.generator.auxiliary_active_w,
        hot_water_c:water.hot_c,cold_water_c:water.cold_c,
        loss_mode:o.actual_dhw_losses?"physical":"efficiency",
        ...(o.actual_dhw_losses?water:{}),
      };
      return this.groups.filter(g=>g.key!=="notes").map(g=>{
        const rows=g.fields.flatMap(f=>{
          const x=inputs[f.key];
          if(x==null || object(x) || f.kind==="text" || (f.key==="pipe_loss_operation"&&!o.actual_dhw_losses))return [];
          return [[f.label,f.choices?.[x]??fmt(x),f.unit]];
        });
        return {key:g.key,title:g.title,rows};
      }).filter(g=>g.rows.length);
    },
    samples(){
      const d=this.data, h=this.h,solar=d.sun,t=this.index, service=d.services.zones.Z1;
      return [["Venkovní teplota",h.temperature_c,"°C"],["Teplota vytápění",h.heating_setpoint_c,"°C"],
        ["Průtok pro tepelnou bilanci včetně infiltrace",h.airflow_m3_h,"m³/h"],
        ["Průtok ventilátory",service.mechanical_flow_m3_h[t],"m³/h"],
        ...(this.z.cooling_capacity_w?[["Teplota chlazení",h.cooling_setpoint_c,"°C"]]:[]),
        ...(d.configuration.pv.capacity_kwp?[["Ozáření panelů",d.services.pv_irradiation_w_m2[t],"W/m²"]]:[]),["Vnitřní zisky",h.internal_gains_w,"W"],
        ["Osvětlení",service.lighting_kwh[t],"kWh"],["Odběr teplé vody",(service.useful_dhw_l||service.dhw_l)[t],"l"],
        ["Výška slunce",solar.altitude[t],"°"],["Azimut slunce",solar.azimuth[t],"°"]];
    },
    windows(){
      const t=this.index, sun=this.data.sun, rad=Math.PI/180;
      return this.z.surfaces.flatMap((s,i)=>{
        if(this.data.schedule.elements[i].kind!=="window")return [];
        const p=this.data.surface_links[i].values, w=this.h.irradiation_w_m2[s.solar_plane];
        const alt=sun.altitude[t]*rad,beta=p.tilt_deg*rad;
        const cos=Math.cos(beta)*Math.sin(alt)+Math.sin(beta)*Math.cos(alt)*Math.cos((sun.azimuth[t]-p.azimuth_deg)*rad);
        const angle=alt>0&&cos>0?Math.acos(Math.min(1,cos))/rad:null;
        return [{name:p.name,az:p.azimuth_deg,angle,w,solar:w*s.area_m2*s.window_solar_transmittance,i}];
      });
    },
  },
  methods:{
    fmt,display,label,rounded,
    editSurface(i){
      this.$emit("edit","part_"+this.data.schedule.elements[i].kind,this.data.surface_links[i].rows[0]);
    },
    download(){
      const url=URL.createObjectURL(new Blob([JSON.stringify(this.data)],{type:"application/json"}));
      const a=document.createElement("a");a.href=url;a.download="PENB-vstupy-jadra.json";a.click();
      setTimeout(()=>URL.revokeObjectURL(url),2000);
    },
  },
  template:`
    <div class="inspection">
      <div class="inspect-toolbar">
        <button class="link" @click="$emit('back')">← Zpět k zadání</button>
        <button class="secondary" @click="download">Stáhnout vstupy JSON</button>
      </div>
      <h3>{{data.original?'Původní vstupy do výpočtu':'Vstupy do výpočtu'}}</h3>
      <p class="section-hint" v-if="separate">Zde vidíte původní hodnoty. Uložené změny najdete po návratu k ručnímu zadání.</p>
      <p class="section-hint" v-if="z">Tabulky ukazují zaokrouhlené hodnoty. V části Úplná data najdete přesná čísla předaná jádru.</p>
      <div v-if="z" class="inspect-tabs">
        <button v-for="(title,key) in {building:'Přehled',parameters:'Parametry',surfaces:'Konstrukce',hourly:'Hodinová data',all:'Úplná data'}" :aria-pressed="view===key" @click="view=key">{{title}}</button>
      </div>
      <template v-if="!z||view==='all'"><entries :node="data"></entries></template>
      <div v-else-if="view==='building'">
        <div class="value-line" v-for="[title,value,unit,group,note] in building">
          <span>{{title}}<small v-if="note">{{note}}</small></span><b>{{fmt(value)}} {{unit}}</b>
          <button v-if="group&&!separate" class="link" @click="$emit('edit',group)">Upravit</button><span v-else></span>
        </div>
      </div>
      <div v-else-if="view==='parameters'">
        <details v-for="g in parameters" :key="g.key" :open="g.key==='zone'">
          <summary>{{g.title}}</summary>
          <div class="value-line" v-for="[title,value,unit] in g.rows"><span>{{title}}</span><b>{{value}} {{unit}}</b></div>
          <button v-if="!separate" class="link" @click="$emit('edit',g.key)">Upravit oddíl</button>
        </details>
        <details v-if="data.options.lighting_parts?.length"><summary>Další osvětlované části</summary><entries :node="data.options.lighting_parts"></entries></details>
        <details v-if="data.options.bridges?.length"><summary>Seznam tepelných vazeb</summary><entries :node="data.options.bridges"></entries></details>
      </div>
      <div v-else-if="view==='surfaces'">
        <div class="component-bar">
          <select v-model="objectIndex" aria-label="Konstrukce ve výpočtu">
            <option v-for="(link,i) in data.surface_links" :value="i">{{link.values.name}} · {{fmt(z.surfaces[i].area_m2)}} m²</option>
          </select>
          <button v-if="!separate" class="link" @click="editSurface(objectIndex)">Upravit prvek</button>
        </div>
        <p v-if="data.surface_links[objectIndex].rows.length>1" class="section-hint">Součet {{data.surface_links[objectIndex].rows.length}} položek se stejnou orientací a U. V editoru se otevře první z nich.</p>
        <div class="value-line"><span>U · W/(m²·K)</span><b>{{display(data.schedule.elements[objectIndex].u)}}</b></div>
        <div class="value-line" v-for="(ref,key) in data.references"><span>Referenční U · {{label(key).toLowerCase()}} · W/(m²·K)</span><b>{{display(ref.u_w_m2k[objectIndex])}}</b></div>
        <entries :key="objectIndex" :node="selected"></entries>
        <h4>Parametry prvku</h4><entries :key="'props'+objectIndex" :node="details"></entries>
      </div>
      <div v-else>
        <div class="hour-controls">
          <label>Den roku<input type="number" min="1" max="365" v-model="day"></label>
          <label>Konec hodiny<input type="number" min="1" max="24" v-model="hour"></label>
          <strong>{{timestamp}} · {{index%24}}–{{index%24+1}} h</strong>
        </div>
        <input aria-label="Hodina dne" type="range" min="1" max="24" v-model="hour">
        <h4>Okna a sluneční zisky</h4>
        <div class="solar-table">
          <div class="sun-row"><span>Okno</span><span>Azimut</span><span>Dopad</span><span>W/m²</span><span>Zisk W</span></div>
          <div class="sun-row" v-for="r in windows"><span v-if="separate">{{r.name}}</span><button v-else class="link" @click="editSurface(r.i)">{{r.name}}</button>
            <span>{{fmt(r.az)}}°</span><span>{{r.angle==null?'—':rounded(r.angle)+'°'}}</span><span>{{rounded(r.w)}}</span><b>{{rounded(r.solar)}}</b>
          </div>
        </div>
        <p class="section-hint">Úhel je měřen od kolmice ke sklu uprostřed hodiny. Pomlčka znamená slunce pod obzorem nebo za oknem. Difuzní záření se započítává i bez přímého slunce.</p>
        <h4>Vstupy zóny</h4>
        <div v-for="[k,v,u] in samples" class="value-line"><span>{{k}}</span><b>{{fmt(v)}} {{u}}</b></div>
      </div>
    </div>`,
};
