import {ref,watch} from 'vue';
export const ProjectWeather={
  props:['doc','catalog'],emits:['agent'],
  setup(props){
    const state=ref(props.doc.weather_selection),error=ref('');let token=0;
    watch(()=>[props.doc.id,props.doc.revision],async()=>{const t=++token;try{const r=await fetch('/api/projects/'+props.doc.id+'/weather-selection');const d=await r.json();if(!r.ok)throw Error(d.detail);if(t===token){state.value=d;error.value='';}}catch(e){if(t===token)error.value=e.message;}},{immediate:true});
    return {state,error,fmt:n=>new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:1}).format(n)};
  },
  template:`<section class="project-weather"><h3>Lokalita a počasí</h3>
    <p class="muted">Lokalitu stačí říct Codexu. Podle ní vybereme nejbližší dostupnou stanici s daty EPW pro simulaci.</p>
    <p v-if="error" class="source-warning">{{error}}</p>
    <template v-if="state"><strong v-if="state.location">{{state.location.label||'Uložená poloha domu'}}</strong>
      <p v-if="state.method==='nearest'&&state.station" class="weather-chosen">Automaticky: <b>{{state.station.name}}</b> · {{fmt(state.station.distance_km)}} km</p>
      <p v-else-if="state.method==='manual'&&state.station">Ruční výběr: <b>{{state.station.name}}</b><span v-if="state.station.distance_km!==undefined"> · {{fmt(state.station.distance_km)}} km</span></p>
      <p v-else class="source-warning">Doplňte obec nebo adresu v rozhovoru s Codexem. Původní stanice bez známé lokality není automaticky ověřená.</p>
      <small>{{state.available_stations}} dostupných souborů · typický meteorologický rok, nikoli aktuální předpověď.</small>
      <p v-for="w in state.warnings" class="source-warning">{{w}}</p>
      <button class="quiet" @click="$emit('agent')">Upřesnit lokalitu v Codexu ↗</button>
      <details><summary>Podrobnosti a ruční výjimka</summary><p v-if="state.location" class="muted">{{state.location.latitude.toFixed(5)}}, {{state.location.longitude.toFixed(5)}} · {{state.location.source==='map-context'?'poloha převzatá z mapového zarovnání':'zadaná lokalita'}}</p>
        <label class="field full">Výběr meteorologických dat<select aria-label="Výběr meteorologických dat" :value="doc.settings.weather_mode==='manual'?'manual':'nearest'" @change="doc.settings.weather_mode=$event.target.value"><option value="nearest">Automaticky podle lokality</option><option value="manual">Ruční výjimka</option></select></label>
        <label v-if="doc.settings.weather_mode==='manual'" class="field full">Meteorologická stanice<select aria-label="Meteorologická stanice" v-model="doc.settings.weather"><option v-if="!catalog.some(w=>w.id===doc.settings.weather)" :value="doc.settings.weather">{{doc.settings.weather}}</option><option v-for="w in catalog" :value="w.id">{{w.name}}</option></select></label>
        <p class="muted">{{state.selection_rule}}</p>
      </details>
    </template>
  </section>`
};

export const BuildingBrief={
  props:['doc'],emits:['agent'],
  setup(){return {fields:[['wall_description','Stěny'],['roof_description','Střecha'],['floor_description','Podlaha'],['window_description','Okna'],['door_description','Dveře a vrata'],['heating_description','Vytápění'],['ventilation_description','Větrání'],['heated_spaces_description','Vytápěné části'],['hot_water_description','Ohřev vody'],['pv_description','FVE a baterie']]};},
  template:`<details class="building-brief"><summary>Popis domu z rozhovoru</summary>
    <p class="muted">Informace doplníte vlastními slovy v Codexu. Zadané skutečnosti a odhady ukládáme odděleně; přesné U znát nemusíte.</p>
    <template v-if="doc.brief"><div v-for="f in fields"><p v-if="doc.brief.facts[f[0]]"><strong>{{f[1]}}</strong><br>{{doc.brief.facts[f[0]]}}</p></div><p v-if="doc.brief.facts.heating_description||doc.brief.facts.hot_water_description||doc.brief.facts.pv_description" class="muted">Údaje o kotli, TUV a FVE jsou uložené. Současný výpočet potřeby tepla ještě nepočítá jejich spotřebu ani výrobu.</p><details><summary>Původní popisy</summary><p v-for="e in doc.brief.entries" style="white-space:pre-wrap">{{e.description}}</p></details></template>
    <button class="quiet" @click="$emit('agent')">Doplnit popis v Codexu ↗</button>
  </details>`
};
