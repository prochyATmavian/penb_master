export const ConstructionParameters={
  props:['settings'],
  setup(props){
    const opaque=[['wall','Stěny'],['roof','Střecha / podkrovní strop'],['floor','Podlaha k zemině']];
    const openings=[['window_u','Okna · Uw','W/m²K',.4,6,.1],['shgc','Solární faktor oken · g','—',.05,.9,.05],['door_u','Dveře · Ud','W/m²K',.2,5,.1]];
    const mass=[['wall_thickness_m','Tloušťka základní stěny','m',.02,2,.01],['roof_thickness_m','Tloušťka základní střechy','m',.02,2,.01],['floor_thickness_m','Tloušťka základní podlahy','m',.02,2,.01],['wall_density','Společná hustota','kg/m³',100,3000,50],['wall_specific_heat','Společná tepelná kapacita','J/kgK',100,2500,50]];
    const effective=kind=>{const s=props.settings;return new Intl.NumberFormat('cs-CZ',{maximumFractionDigits:3}).format(1/(1/s[kind+'_u']+(s[kind+'_insulation_mm']||0)/1000/s.insulation_lambda));};
    return {opaque,openings,mass,effective,edited:()=>{props.settings.parameter_basis='mixed';}};
  },
  template:`<section class="construction-parameters">
    <h3>Konstrukce a výplně</h3>
    <p class="muted">Parametry se přebírají ze všech dodaných podkladů včetně řezů a obrázkových tabulek. Jednotlivě přiřazené konstrukční typy mají přednost před níže uvedenými společnými hodnotami. Společné hodnoty jsou záložní pro dosud nepřiřazené části; nelze jimi ověřit různé skladby celé budovy. Přesné použití a původ ukazuje přehled Podklady → vstupy modelu.</p>
    <p class="muted">Znáte-li U celé konstrukce včetně izolace, zadejte je a izolaci níže ponechte na 0 mm. Jinak zadejte U základní konstrukce a současnou izolaci zvlášť.</p>
    <article v-for="o in opaque" :key="o[0]" class="construction-input">
      <strong>{{o[1]}}</strong><div class="field-grid">
        <label class="field">U základní konstrukce<div class="input-unit"><input :aria-label="o[1]+' · U základní konstrukce'" type="number" min=".1" max="3" step=".05" v-model.number="settings[o[0]+'_u']" @change="edited"><span>W/m²K</span></div></label>
        <label class="field">Současná izolace<div class="input-unit"><input :aria-label="o[1]+' · Současná izolace'" type="number" min="0" max="600" step="10" v-model.number="settings[o[0]+'_insulation_mm']" @change="edited"><span>mm</span></div></label>
      </div><small>Výsledné ekvivalentní U: <b>{{effective(o[0])}} W/m²K</b></small>
    </article>
    <label class="field full">Vodivost současné izolace · λ<div class="input-unit"><input aria-label="Vodivost současné izolace" type="number" min=".02" max=".1" step=".001" v-model.number="settings.insulation_lambda" @change="edited"><span>W/mK</span></div></label>
    <div class="field-grid"><label v-for="f in openings" class="field">{{f[1]}}<div class="input-unit"><input :aria-label="f[1]" type="number" :min="f[3]" :max="f[4]" :step="f[5]" v-model.number="settings[f[0]]" @change="edited"><span>{{f[2]}}</span></div></label></div>
    <details><summary>Akumulace a ekvivalentní tloušťky</summary><p class="muted">Tepelná náhrada neznámé skladby; nemění rozměry 3D scanu. Hustota a kapacita jsou společné pro základní neprůhledné konstrukce.</p><div class="field-grid"><label v-for="f in mass" class="field">{{f[1]}}<div class="input-unit"><input :aria-label="f[1]" type="number" :min="f[3]" :max="f[4]" :step="f[5]" v-model.number="settings[f[0]]" @change="edited"><span>{{f[2]}}</span></div></label></div></details>
    <label class="field full">Původ tepelných parametrů<select aria-label="Původ tepelných parametrů" v-model="settings.parameter_basis"><option value="assumed">Pracovní odhad</option><option value="mixed">Část zadána, část odhad</option><option value="user">Zadáno uživatelem</option><option value="document">Doloženo dokumentací</option></select></label>
    <label class="field full">Poznámka k parametrům<input aria-label="Poznámka k parametrům" v-model="settings.parameter_note" maxlength="2000" placeholder="Např. okna podle štítku, stěny odhad"></label>
  </section>`
};
