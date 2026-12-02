import {computed} from 'vue';
const fmt=(n,d=1)=>Number.isFinite(n)?new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:d}).format(n):'—';
export const GroundModel={
 props:['doc','jobs','busy','dirty'],emits:['prepare'],
 setup(props){
  const model=computed(()=>props.doc.ground_model);
  const profile=computed(()=>model.value?.profiles?.baseline);
  const running=computed(()=>props.jobs.some(j=>j.kind==='ground-model'&&['running','queued'].includes(j.status)));
  const failed=computed(()=>props.jobs.find(j=>j.kind==='ground-model'&&j.status==='failed'&&j.revision===props.doc.revision));
  return {model,profile,running,failed,fmt,range:a=>a?.length?fmt(Math.min(...a))+'–'+fmt(Math.max(...a)):'neuplatňuje se'};
 },
 template:`<section class="project-weather"><h3>Zemina a základy</h3>
  <p v-if="doc.settings.ground_mode==='seasonal-foundation'&&profile"><b>Sezónní výpočet podle lokality</b><br>{{model.weather.station.name}} · {{fmt(model.weather.station.selection?.station?.distance_km)}} km<br>Pod deskou {{range(profile.floor_monthly_c)}} °C<br>U zapuštěných stěn {{range(profile.wall_monthly_c)}} °C</p>
  <p v-else class="muted">Stálá teplota {{doc.settings.ground_temperature}} °C je pracovní odhad. Aplikace automaticky vytvoří potřebnou referenci a odvodí sezónní teploty z počasí, základů a provozu. Teploty nemusíte dodat jako podklad.</p>
  <p class="muted">Vlastnosti místní zeminy nejsou změřené. Svah nahrazujeme průměrnou hloubkou zapuštění.</p>
  <button class="quiet full" :disabled="busy||dirty||running||jobs.some(j=>j.kind==='simulation'&&['queued','running'].includes(j.status))" @click="$emit('prepare')">{{running?'Počítají se teploty základů…':'Automaticky odvodit zeminu všech variant'}}</button>
  <p v-if="failed" class="source-warning">{{failed.error}}</p>
  <details><summary>Měsíční teploty a předpoklady</summary><template v-if="profile"><p>Plocha {{fmt(profile.geometry.floor_area_m2)}} m² · vnější obvod {{fmt(profile.geometry.exposed_perimeter_m)}} m · průměrné zapuštění {{fmt(profile.geometry.equivalent_burial_depth_m,2)}} m.</p><table class="ground-table"><thead><tr><th>Měsíc</th><th>Deska °C</th><th>Stěny °C</th></tr></thead><tbody><tr v-for="(t,i) in profile.floor_monthly_c"><td>{{i+1}}</td><td>{{fmt(t)}}</td><td>{{fmt(profile.wall_monthly_c?.[i])}}</td></tr></tbody></table><p class="muted" v-for="n in model.notes">{{n}}</p></template>
  <label class="field full">Režim zeminy<select v-model="doc.settings.ground_mode"><option value="constant">Stálá teplota · ruční odhad</option><option v-if="model" value="seasonal-foundation">Sezónní profily základů</option></select></label>
  <label v-if="doc.settings.ground_mode==='constant'" class="field full">Stálá teplota zeminy °C<input type="number" min="-5" max="25" step=".5" v-model.number="doc.settings.ground_temperature"></label>
  <p class="muted">Půdní předpoklady: λ {{doc.settings.soil_conductivity}} W/mK · hustota {{doc.settings.soil_density}} kg/m³ · kapacita {{doc.settings.soil_specific_heat}} J/kgK. Změny proberte s Codexem; vyžadují nový výpočet.</p></details>
 </section>`
};

export const GroundResults={
 props:['result'],setup(props){return {fmt,profile:computed(()=>props.result.ground_model?.profiles?.baseline)};},
 template:`<section v-if="profile" class="chart-card ground-results"><div class="card-title">Vliv sezónní zeminy</div><p>Výchozí stav · {{result.ground_model.weather.station.name}} · základová deska {{fmt(Math.min(...profile.floor_monthly_c))}}–{{fmt(Math.max(...profile.floor_monthly_c))}} °C · zapuštěné stěny {{fmt(Math.min(...(profile.wall_monthly_c||[])))}}–{{fmt(Math.max(...(profile.wall_monthly_c||[])))}} °C</p>
 <table class="ground-table" v-if="result.ground_comparison"><thead><tr><th>Varianta</th><th>Původně {{result.ground_comparison.reference_ground_temperature_c}} °C</th><th>Sezónní zemina</th><th>Změna tepla</th></tr></thead><tbody><tr v-for="v in result.ground_comparison.variants"><td>{{v.name}}</td><td>{{fmt(v.reference_heating_kwh,0)}} kWh/rok</td><td>{{fmt(result.variants.find(r=>r.id===v.id).heating_kwh,0)}} kWh/rok</td><td>{{v.heating_change_kwh>0?'+':''}}{{fmt(v.heating_change_kwh,0)}} kWh · {{fmt(v.heating_change_percent)}} %</td></tr></tbody></table>
 <p class="muted">Srovnání s revizí {{result.ground_comparison?.reference_revision}}. Geometrie, materiály, provoz a soubor počasí jsou stejné. Jde o vypočtené teploty na styku se základy, nikoli půdní měření. Půdní vlastnosti a průměrné zapuštění zůstávají předpokladem.</p>
 <details><summary>Všech 12 měsíců a zdroj dat</summary><table class="ground-table"><thead><tr><th>Měsíc</th><th>Deska °C</th><th>Stěny °C</th></tr></thead><tbody><tr v-for="(t,i) in profile.floor_monthly_c"><td>{{i+1}}</td><td>{{fmt(t)}}</td><td>{{fmt(profile.wall_monthly_c?.[i])}}</td></tr></tbody></table><p v-for="v in result.variants" class="muted">{{v.name}}: největší měsíční změna vnitřní teploty kontaktních zón proti referenci {{fmt(v.ground_coupling?.max_indoor_difference_c)}} °C. Zpětná iterace půdního modelu nebyla provedena.</p><p class="muted" v-for="n in result.ground_model.notes">{{n}}</p><a :href="result.ground_model.documentation_url" target="_blank">Metoda EnergyPlus {{result.ground_model.method?.includes('slab')?'Slab':'Basement'}} ↗</a></details>
 </section>`
};
