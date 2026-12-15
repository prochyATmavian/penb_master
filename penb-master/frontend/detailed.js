import { useId } from "vue";
import { WallPlan, formatArea } from "./wall-plan.js";
import { Pick, nativeSpec } from "./catalogue.js?v=3";

const names = {
  identity: "Údaje o budově",
  geometry: "Geometrie a otvory",
  purpose: "Účel a požadavky",
  reference_area: "Vztažná plocha",
  opaque: "Neprůsvitné konstrukce",
  openings: "Okna a dveře",
  boundaries: "Zemina a okolí",
  bridges: "Tepelné vazby",
  shading: "Stínění",
  profiles: "Profily užívání",
  zones: "Zóny a provoz",
  climate: "Klima a záření",
  ventilation: "Větrání a VZT",
  humidity: "Úprava vlhkosti",
  dhw: "Teplá voda",
  heating: "Vytápění",
  cooling: "Chlazení",
  lighting: "Osvětlení",
  renewables: "FVE a další zdroje",
  alternatives: "Opatření a náklady",
  pipeline: "Posouzení a další soustavy",
  address: "Adresa",
  document_data: "Údaje pro průkaz",
  municipality: "Obec",
  municipality_part: "Část obce",
  postal_code: "PSČ",
  street: "Ulice",
  house_number: "Číslo domu",
  cadastral_territory: "Katastrální území",
  parcel_numbers: "Parcelní čísla",
  predominant_use: "Převažující využití",
  construction_period: "Období výstavby",
  building_heritage_protected: "Památkově chráněná budova",
  territory_heritage_protected: "Chráněné území",
  building_description: "Popis budovy",
  external_conditioned_volume_m3: "Vnější objem upravovaných prostor [m³]",
  zone_reference_areas_m2: "Vztažné plochy zón [m²]",
  part_of_project_documentation: "Součást projektové dokumentace",
  energy_reference_area_m2: "Celková energeticky vztažná plocha [m²]",
  legal_scope: "Právní rozsah posouzení",
  assessment_date: "Datum posouzení",
  building_state: "Stav budovy",
  variant_id: "Označení varianty",
  boundary_kind: "Rozsah hodnocení",
  public_authority_use: "Užívání orgánem veřejné moci",
  intended_for_public_use: "Určeno pro veřejnost",
  exemptions: "Výjimky",
  id: "Identifikátor",
  name: "Název",
  polygon: "Rohy půdorysu [x, y v m]",
  holes: "Otvory v půdorysu",
  width: "Šířka [m]",
  height: "Výška [m]",
  sill: "Parapet [m]",
  offset: "Od začátku stěny [m]",
  elevation: "Výška podlahy [m]",
  story: "Podlaží",
  thermal_role: "Tepelná funkce",
  floor_boundary: "Spodní hranice",
  roof_uncapped: "Bez uzavření střechou",
  volume_override_m3: "Vlastní objem [m³]",
  air_changes_override: "Výměna vzduchu [1/h]",
  notes: "Poznámky",
  north_deg: "Sever [°]",
  dimension_basis: "Způsob zaměření",
  verification: "Jak byly rozměry ověřeny",
  opening_inventory_verified: "Ověřil/a jsem všechny otvory",
  opening_inventory_method: "Způsob kontroly otvorů (alespoň 10 znaků)",
  residential_units: "Počet bytů",
  residential: "Obytná zóna",
  profile_id: "Profil užívání MPO",
  zone_coupling: "Vazby zón",
  orientation_bin_deg: "Krok orientace [°]",
  stair_mixing_air_changes: "Výměna vzduchu schodiště [1/h]",
  heating_enabled: "Vytápění",
  cooling_enabled: "Chlazení",
  mechanical_ventilation: "Nucené větrání",
  infiltration_air_changes: "Infiltrace [1/h]",
  heat_recovery_efficiency: "Účinnost rekuperace [0–1]",
  lighting_w_m2_lx: "Příkon osvětlení [W/(m²·lx)]",
  lighting_source_factor: "Faktor světelného zdroje",
  lighting_daylight_factor: "Činitel denního osvětlení",
  lighting_heat_fraction: "Tepelný podíl osvětlení",
  lighting_convective_fraction: "Konvekční podíl osvětlení",
  fan_count: "Počet ventilátorů",
  fan_sfp_ws_m3: "Měrný příkon ventilátoru [W·s/m³]",
  heating_convective_fraction: "Konvekční podíl vytápění",
  cooling_convective_fraction: "Konvekční podíl chlazení",
  wall: "Stěna",
  floor: "Podlaha",
  roof: "Střecha",
  internal: "Vnitřní konstrukce",
  "attic-ceiling": "Strop k půdě",
  window: "Okno",
  door: "Dveře",
  kind: "Druh",
  constructions: "Typy konstrukcí",
  reference_un20: "Referenční U [W/(m²·K)]",
  reference_values_basis: "Podklad referenčních hodnot",
  reference_selection_policy: "Výběr referenčních hodnot",
  surface_constructions: "Přiřazení konstrukcí k plochám",
  opening_constructions: "Přiřazení typu k otvoru",
  u_w_m2k: "Součinitel U [W/(m²·K)]",
  capacity_j_m2k: "Tepelná kapacita [J/(m²·K)]",
  absorptance: "Pohltivost",
  mass_class: "Třída hmotnosti",
  assembly: "Skladba vrstev",
  glazing_optics: "Optické vlastnosti skla",
  whole_window_transmittance: "Solární propustnost celého okna",
  effective_solar_transmittance: "Účinná solární propustnost",
  thermal_bridge_delta_u: "Přirážka ΔU [W/(m²·K)]",
  detailed_thermal_bridges: "Jednotlivé tepelné vazby",
  coupled_thermal_bridges: "Sdružené tepelné vazby",
  fixed_shading_factor: "Pevné stínění [0–1]",
  reference_blind_control: "Řízení referenční clony",
  element_shading: "Stínění jednotlivých otvorů",
  element_near_shading: "Blízké překážky",
  solar_evidence: "Podklady solárních zisků",
  soil_conductivity_w_mk: "Vodivost zeminy [W/(m·K)]",
  soil_volumetric_capacity_j_m3k: "Objemová kapacita zeminy [J/(m³·K)]",
  ground_effective_depth_m: "Účinná hloubka [m]",
  ground_slabs: "Desky na zemině",
  ground_basements: "Suterény",
  ground_assemblies: "Skladby v zemině",
  external_unconditioned_neighbours: "Nevytápěné sousední prostory",
  contacts: "Kontakty s okolím",
  bridge_basis: "Zdůvodnění tepelných vazeb",
  boundary_basis: "Předpoklady okrajových podmínek",
  shading_basis: "Podklady ke stínění",
  lighting_basis: "Způsob určení osvětlení",
  automatic_setback: "Automatický útlum",
  solar_transposition: "Přepočet slunečního záření",
  local_loss_zone_id: "Zóna pro ztráty teplé vody",
  enabled: "V provozu",
  generator: "Zdroj",
  hot_c: "Teplota teplé vody [°C]",
  cold_c: "Teplota studené vody [°C]",
  storage_l: "Objem zásobníku [l]",
  storage_loss_wh_l_day: "Měrná ztráta zásobníku [Wh/(l·den)]",
  pipe_length_m: "Délka potrubí [m]",
  pipe_loss_wh_m_day: "Měrná ztráta potrubí [Wh/(m·den)]",
  pipe_loss_operation: "Provoz rozvodu",
  recoverable_loss_fraction: "Využitelný podíl ztrát",
  carrier: "Energonositel",
  performance: "Účinnost / COP",
  distribution_efficiency: "Účinnost rozvodů",
  emission_efficiency: "Účinnost sdílení",
  auxiliary_active_w: "Pomocný příkon [W]",
  fuel_energy_basis: "Energetická báze paliva",
  recoverable_distribution_fraction: "Využitelné ztráty rozvodů",
  heating_supply: "Zdroje vytápění",
  heating_circuits: "Otopné okruhy",
  heating_emissions_by_zone: "Sdílení tepla podle zón",
  shared_heating_dhw_supply: "Společný zdroj vytápění a TV",
  seasonal_heat_pump_evidence: "Sezónní údaje tepelného čerpadla",
  cooling_eer: "Chladicí faktor EER",
  cooling_distribution: "Účinnost rozvodu chladu",
  cooling_emission: "Účinnost sdílení chladu",
  hot_water: "Zdroj teplé vody",
  dhw_distribution: "Rozvody teplé vody",
  dedicated_dhw_supply: "Samostatná příprava TV",
  stratified_dhw_store: "Vrstvený zásobník TV",
  combined_stratified_store: "Kombinovaný zásobník",
  pv: "Fotovoltaika a baterie",
  renewable_hub: "Více obnovitelných zdrojů",
  capacity_kwp: "Výkon [kWp]",
  inverter_kw: "Střídač [kW]",
  tilt_deg: "Sklon [°]",
  azimuth_deg: "Azimut [°]",
  performance_ratio: "Výkonnostní poměr",
  battery_kwh: "Kapacita baterie [kWh]",
  battery_power_kw: "Výkon baterie [kW]",
  charge_efficiency: "Účinnost nabíjení",
  discharge_efficiency: "Účinnost vybíjení",
  include_sensitivity: "Citlivostní analýza",
  include_gain_attribution: "Rozklad tepelných zisků",
  retrofit_wall_insulation_mm: "Navržené zateplení [mm]",
  retrofit_lambda_w_mk: "Vodivost izolace [W/(m·K)]",
  retrofit_heating_performance: "Účinnost nového zdroje",
  energy_prices_czk_kwh: "Ceny energií [Kč/kWh]",
  investment_czk: "Investice [Kč]",
  alternative_assessments: "Posouzení alternativ",
  measures_package: "Balíček opatření",
  cooling_profiles: "Profily chlazení",
  active_systems: "VZT, kogenerace a akumulace",
  solar_thermal: "Solární termické kolektory",
  before_state: "Stav před změnou",
  alternative_study_id: "ID alternativní studie",
  ahu: "Vzduchotechnické jednotky",
  chp: "Kogenerace",
  cold_storage: "Akumulace chladu",
  supply_ducts: "Přívodní vzduchovody",
  coil_supplies: "Zásobování výměníků",
  source_basis: "Podklad údajů",
  title: "Název podkladu",
  edition: "Vydání",
  locator: "Místo v podkladu",
  sha256: "Otisk SHA-256",
  method: "Metoda",
  sale: "Prodej",
  rent: "Pronájem",
  new_building: "Nová budova",
  major_change: "Větší změna",
  other_change: "Jiná změna",
  extension: "Přístavba",
  voluntary: "Dobrovolné posouzení",
  existing_actual: "Stávající stav",
  proposed: "Návrhový stav",
  whole_building: "Celá budova",
  self_contained_part: "Ucelená část",
  conditioned: "Upravované prostředí",
  unconditioned: "Nevytápěný prostor",
  auto: "Automaticky",
  external: "Vnější rozměry",
  surveyed_external: "Zaměřené vnější rozměry",
  derived_external: "Odvozené vnější rozměry",
  ground: "Zemina",
  outdoors: "Exteriér",
  gas: "Zemní plyn",
  boiler: "Kotel",
  heat_pump: "Tepelné čerpadlo",
  electricity: "Elektřina",
};
const label = (key) => (Object.hasOwn(names, key) ? names[key] : String(key).replaceAll("_", " "));
const clone = (v) => JSON.parse(JSON.stringify(v));
const safe = (key) => key && !["__proto__", "constructor", "prototype"].includes(key);
export function resolve(s, defs) {
  if (!s) return {};
  if (s.$ref) return defs[s.$ref.split("/").pop()] || {};
  return s;
}
const alternatives = (s, defs) =>
  (s.anyOf || s.oneOf || []).map((t) => resolve(t, defs)).filter((t) => t.type !== "null");
function matches(s, v) {
  if (s.const !== undefined) return s.const === v;
  if (s.enum) return s.enum.includes(v);
  if (s.type === "array") return Array.isArray(v);
  if (s.type === "object")
    return (
      !!v &&
      typeof v === "object" &&
      !Array.isArray(v) &&
      Object.entries(s.properties || {}).every(
        ([k, f]) => f.const === undefined || v[k] === undefined || f.const === v[k],
      )
    );
  return s.type === typeof v || (s.type === "integer" && typeof v === "number");
}
function actual(s, defs, v) {
  const base = resolve(s, defs),
    choices = alternatives(base, defs);
  return choices.find((t) => matches(t, v)) || choices[0] || base;
}
export function seed(spec, defs, depth = 0) {
  const s = actual(spec, defs);
  if (depth > 14) return null;
  if (s.const !== undefined) return s.const;
  if (spec.default != null) return clone(spec.default);
  if (s.default != null) return clone(s.default);
  if (s.enum) return s.enum[0];
  if (s.type === "object") {
    const out = {};
    for (const [k, f] of Object.entries(s.properties || {})) {
      if (s.required?.includes(k) || f.const !== undefined || f.default != null)
        out[k] = seed(f, defs, depth + 1);
    }
    return out;
  }
  if (s.type === "array") return s.prefixItems?.map((f) => seed(f, defs, depth + 1)) || [];
  if (s.type === "boolean") return false;
  return s.type === "string" ? "" : null;
}
const scalarSchema = (v) => ({ type: Array.isArray(v) ? "array" : v === null ? "string" : typeof v });
const numberTypes = ["number", "integer"];
const FieldTree = {
  name: "FieldTree",
  setup: () => ({ fieldPrefix: useId() }),
  components: { Pick },
  inject: ["catalog", "treeData", "askRemove"],
  props: ["obj", "spec", "path", "room", "omit"],
  data: () => ({ next: "", mapKey: "", opened: {}, limit: 40, warning: "", bulk: "" }),
  created() {
    if(this.path==="pipeline" && this.omit?.includes("active_systems") && !this.omit?.includes("legal_scope"))this.opened.legal_scope=true;
  },
  computed: {
    defs() {
      return this.catalog.definitions;
    },
    schema() {
      return actual(this.spec, this.defs, this.obj);
    },
    array() {
      return Array.isArray(this.obj);
    },
    fields() {
      return this.schema.properties || {};
    },
    keys() {
      return Object.keys(this.obj).filter(
        (k) =>
          safe(k) &&
          !(
            this.path === "pipeline.legal_scope" && ["building_id", "energy_reference_area_m2"].includes(k)
          ) &&
          !this.omit?.includes(k) &&
          (!this.schema.properties || this.fields[k] || this.schema.additionalProperties),
      );
    },
    options() {
      return Object.keys(this.fields).filter(
        (k) =>
          !(
            this.path === "pipeline.legal_scope" && ["building_id", "energy_reference_area_m2"].includes(k)
          ) &&
          !this.omit?.includes(k) &&
          (!Object.hasOwn(this.obj, k) ||
            (this.obj[k] === null && ["array", "object"].includes(this.type(k).type))) &&
          this.fields[k].const === undefined,
      );
    },
    dictionary() {
      return this.schema.type === "object" && !this.schema.properties && !!this.schema.additionalProperties;
    },
    series() {
      return this.array && numberTypes.includes(actual(this.schema.items, this.defs).type);
    },
  },
  methods: {
    label,
    seed,
    clone,
    raw(k) {
      return (
        this.fields[k] ||
        this.schema.prefixItems?.[k] ||
        this.schema.items ||
        (typeof this.schema.additionalProperties === "object" ? this.schema.additionalProperties : null) ||
        scalarSchema(this.obj[k])
      );
    },
    type(k) {
      return actual(this.raw(k), this.defs, this.obj[k]);
    },
    choices(k) {
      return alternatives(resolve(this.raw(k), this.defs), this.defs);
    },
    select(k, index) {
      this.obj[k] = seed(this.choices(k)[+index], this.defs);
      this.opened[k] = true;
    },
    complex(k) {
      return this.obj[k] !== null && typeof this.obj[k] === "object";
    },
    title(k) {
      if (k === "purpose" && this.path === "pipeline.legal_scope") return "Účel průkazu";
      return this.array
        ? this.obj[k]?.name || this.obj[k]?.id || "Položka " + (+k + 1)
        : this.dictionary
          ? k
          : label(k);
    },
    removable(k) {
      if (
        k === "local_loss_zone_id" ||
        (this.path === "identity" && ["address", "document_data"].includes(k)) ||
        (this.path === "reference_area" && k === "energy_reference_area_m2") ||
        (["opaque", "openings"].includes(this.path) && ["constructions", "reference_un20"].includes(k)) ||
        (this.path === "zone" &&
          [
            "profile_id",
            "heating_enabled",
            "cooling_enabled",
            "residential",
            "mechanical_ventilation",
          ].includes(k)) ||
        (this.path === "pipeline" && k === "legal_scope") ||
        (this.path === "room" &&
          ["name", "polygon", "height", "elevation", "thermal_role", "floor_boundary"].includes(k)) ||
        this.path === "opening"
      )
        return false;
      return this.array
        ? !this.schema.prefixItems
        : !this.schema.required?.includes(k) && this.type(k).const === undefined;
    },
    fieldId(k) { return "input-"+this.fieldPrefix+"-"+encodeURIComponent(k); },
    remove(k) {
      if (this.array && this.obj.length <= (this.schema.minItems || 0)) {
        this.warning = "Nejmenší povolený počet položek je " + this.schema.minItems + ".";
        return;
      }
      this.askRemove(this.title(k),()=>{
        if (this.array) this.obj.splice(+k, 1);
        else delete this.obj[k];
        this.opened = {};
      });
    },
    add() {
      this.warning = "";
      let k = this.array ? String(this.obj.length) : this.dictionary ? this.mapKey.trim() : this.next;
      if (!safe(k) || this.obj[k] != null) {
        this.warning = "Vyberte volné pole nebo zadejte jedinečný klíč.";
        return;
      }
      this.obj[k] = seed(this.raw(k), this.defs);
      if (this.path.endsWith(".constructions") && this.obj[k] && typeof this.obj[k] === "object") {
        const window = this.path.startsWith("openings");
        this.obj[k] = {
          ...this.obj[k],
          kind: window ? "window" : "wall",
          u_w_m2k: null,
          capacity_j_m2k: window ? 0 : null,
        };
      }
      if (this.path === "dhw" && k === "hot_water") {
        const rooms = this.treeData().rooms;
        this.obj[k] = {
          ...clone(this.catalog.hot_water),
          local_loss_zone_id: rooms.length === 1 ? rooms[0].id : "",
        };
      }
      this.opened[k] = true;
      this.next = this.mapKey = "";
      this.limit = Math.max(this.limit, this.keys.length);
    },
    optionsFor(k) {
      if (k === "profile_id") return this.catalog.profiles;
      if (k === "local_loss_zone_id" || k === "zone_id")
        return Object.fromEntries([
          ["", "Vyberte zónu…"],
          ...this.treeData().rooms.map((r) => [r.id, r.id + " · " + r.name]),
        ]);
      if (k === "wall" && this.room)
        return Object.fromEntries(
          this.room.polygon.map(([x, y], i) => {
            const [u, v] = this.room.polygon[(i + 1) % this.room.polygon.length];
            return [i, "Stěna " + (i + 1) + " · " + formatArea(Math.hypot(u - x, v - y)) + " m"];
          }),
        );
      return null;
    },
    preset(k) {
      const ctx = {};
      for (const field of ["opaque", "openings"]) {
        const calculation = this.treeData().inputs[field];
        ctx[field] = {
          calculation,
          [field === "openings" ? "types" : "constructions"]: Object.keys(
            calculation.constructions || {},
          ).map((id) => ({ id })),
        };
      }
      return nativeSpec(this.obj, k, ctx);
    },
    update(k, v) {
      this.obj[k] = numberTypes.includes(this.type(k).type) ? (v === "" ? null : Number(v)) : v;
    },
    fill() {
      const values = this.bulk
        .trim()
        .split(/[;\s]+/)
        .map((x) => Number(x.replace(",", ".")));
      if (!this.bulk.trim() || values.some((x) => !Number.isFinite(x))) {
        this.warning = "Použijte čísla oddělená mezerou nebo středníkem.";
        return;
      }
      if (this.schema.maxItems && values.length > this.schema.maxItems) {
        this.warning = "Nejvýše " + this.schema.maxItems + " hodnot.";
        return;
      }
      const replace=()=>{
        this.obj.length = 0;
        for (let i = 0; i < values.length; i += 8192) this.obj.push(...values.slice(i, i + 8192));
        this.bulk = this.warning = "";
      };
      if(this.obj.length)this.askRemove("stávající řada hodnot a nahradí ji nová řada",replace);
      else replace();
    },
  },
  template: `
    <div class="detail-tree">
      <template v-for="k in keys.slice(0,limit)" :key="k">
        <div v-if="obj[k]!=null || !['object','array'].includes(type(k).type)" :class="['detail-row',{wide:complex(k)}]">
          <div class="detail-key">
            <button type="button" class="detail-fold" v-if="complex(k)" @click="opened[k]=!opened[k]" :aria-expanded="!!opened[k]" :aria-controls="fieldId(k)">
              <ui-icon :name="opened[k]?'chevron':'right'"></ui-icon>{{title(k)}} <small>{{Object.keys(obj[k]).length}}</small>
            </button>
            <label v-else :for="fieldId(k)" :title="k">{{title(k)}}</label>
            <button v-if="removable(k)" type="button" class="mini-remove" @click="remove(k)" :aria-label="'Odebrat '+title(k)" title="Odebrat položku"><ui-icon name="trash"></ui-icon></button>
          </div>
          <select v-if="choices(k).length>1" :value="choices(k).indexOf(type(k))" @change="select(k,$event.target.value)" :aria-label="'Varianta '+title(k)">
            <option v-for="(item,i) in choices(k)" :key="i" :value="i">{{item.title||item.type||i+1}}</option>
          </select>
          <div v-if="complex(k)" :id="fieldId(k)" :hidden="!opened[k]">
            <field-tree v-if="opened[k]" :obj="obj[k]" :spec="type(k)" :room="room" :path="path+'.'+k"></field-tree>
          </div>
          <template v-else-if="!complex(k)">
            <select v-if="optionsFor(k)" :value="obj[k]" :id="fieldId(k)" :required="!!schema.required?.includes(k)" @change="update(k,$event.target.value)">
              <option v-for="(text,value) in optionsFor(k)" :key="value" :value="value">{{text}}</option>
            </select>
            <select v-else-if="type(k).type==='boolean'" v-model="obj[k]" :id="fieldId(k)" :required="!!schema.required?.includes(k)"><option :value="true">Ano</option><option :value="false">Ne</option></select>
            <select v-else-if="type(k).enum" v-model="obj[k]" :id="fieldId(k)" :required="!!schema.required?.includes(k)"><option v-for="v in type(k).enum" :key="v" :value="v">{{label(v)}}</option></select>
            <span v-else class="cat-input"><input :id="fieldId(k)" :required="!!schema.required?.includes(k)" :readonly="type(k).const!==undefined" :type="['number','integer'].includes(type(k).type)?'number':type(k).format==='date'?'date':'text'"
              :value="obj[k]??''" :step="type(k).type==='integer'?1:'any'" :min="type(k).minimum" :max="type(k).maximum" @input="update(k,$event.target.value)">
            <pick v-if="typeof obj[k]==='number'" :spec="preset(k)"></pick></span>
          </template>
        </div>
      </template>
      <button class="link wide" v-if="keys.length>limit" @click="limit+=40">Zobrazit další položky ({{keys.length-limit}})</button>
      <div v-if="options.length||dictionary||(array&&!schema.prefixItems)" class="detail-tools wide">
        <select v-if="options.length" v-model="next" aria-label="Přidat parametr">
          <option value="">Vybrat další parametr…</option><option v-for="k in options" :key="k" :value="k">{{label(k)}}</option>
        </select>
        <template v-if="dictionary"><select v-if="schema.propertyNames?.enum" v-model="mapKey" aria-label="Klíč položky">
          <option value="">Vybrat klíč…</option><option v-for="k in schema.propertyNames.enum" :value="k" :key="k">{{label(k)}}</option></select>
          <input v-else v-model="mapKey" placeholder="Označení / ID" aria-label="Klíč položky"></template>
        <button class="link" @click="add" :disabled="dictionary?!mapKey.trim():!array&&!next">+ {{array||dictionary?'Přidat položku':'Přidat parametr'}}</button>
      </div>
      <div v-if="series" class="detail-tools wide"><textarea rows="2" aria-label="Číselná řada" v-model="bulk" placeholder="Vložit řadu čísel oddělených mezerou"></textarea><button class="link" @click="fill">Nahradit hodnoty</button></div>
      <small role="alert" v-if="warning" class="inline-error wide">{{warning}}</small>
    </div>`,
};

const metaFields = {
  geometry: {
    north_deg: { type: "number", minimum: 0, exclusiveMaximum: 360 },
    dimension_basis: { type: "string", enum: ["external", "surveyed_external", "derived_external"] },
    verification: { type: "string" },
    opening_inventory_verified: { type: "boolean" },
    opening_inventory_method: { type: "string" },
  },
  humidity: { humidity: { type: "boolean" } },
  bridges: { bridge_basis: { type: "string" } },
  lighting: { lighting_basis: { type: "string" } },
  shading: { shading_basis: { type: "string" } },
  boundaries: { contacts: { type: "array", items: { type: "string" } }, boundary_basis: { type: "string" } },
};
const paths = {
  heating: ["active_systems"],
  cooling: ["cooling_profiles", "active_systems"],
  ventilation: ["active_systems"],
  humidity: ["active_systems"],
  renewables: ["solar_thermal"],
  alternatives: ["measures_package", "before_state", "alternative_study_id"],
  purpose: ["legal_scope"],
};
const order = [
  "identity",
  "purpose",
  "reference_area",
  "geometry",
  "zones",
  "profiles",
  "opaque",
  "openings",
  "bridges",
  "boundaries",
  "shading",
  "climate",
  "heating",
  "cooling",
  "ventilation",
  "humidity",
  "dhw",
  "lighting",
  "renewables",
  "alternatives",
  "pipeline",
];
const sections = [
  { title:"Budova", items:order.slice(0,6) },
  { title:"Obálka a okolí", items:order.slice(6,12) },
  { title:"Technické systémy", items:order.slice(12,19) },
  { title:"Hodnocení", items:order.slice(19) },
];
const addressFields = [
  ["street","Ulice"], ["house_number","Číslo domu"], ["municipality","Obec"], ["postal_code","PSČ"],
  ["municipality_part","Část obce"], ["cadastral_territory","Katastrální území"]
];
const buildingFields = ["predominant_use","construction_period","external_conditioned_volume_m3","building_description"];
const flags = ["building_heritage_protected","territory_heritage_protected","part_of_project_documentation"];
const identityKeys = [...addressFields.map(([key])=>key),...buildingFields,...flags,"parcel_numbers"];
const unique = (prefix, keys) => {
  let i = 1;
  while (keys.includes(prefix + i)) i++;
  return prefix + i;
};
const area = (room) =>
  Math.abs(
    room.polygon.reduce((s, [x, y], i) => {
      const [u, v] = room.polygon[(i + 1) % room.polygon.length];
      return s + x * v - y * u;
    }, 0),
  ) / 2;
export const DetailedEditor = {
  inject:["askRemove"],
  components: { FieldTree, WallPlan },
  props: ["model", "busy", "prefix", "readonly"],
  data: () => ({
    order, sections, flags, addressFields, identityKeys,
    current: "identity",
    roomIndex: 0,
    rect: { x: 0, y: 0, w: null, d: null, h: 2.7, z: 0 },
    message: "",
    filter: "",
  }),
  provide() {
    return { catalog: this.model.schema, treeData: () => this.tree };
  },
  computed: {
    tree() {
      return this.model.draft.tree;
    },
    inputs() {
      return this.tree.inputs;
    },
    schema() {
      return this.model.schema;
    },
    room() {
      return this.tree.rooms[this.roomIndex];
    },
    areas() {
      return this.inputs.identity.document_data?.zone_reference_areas_m2;
    },
    zone() {
      return this.inputs.zones.zones?.[this.room?.id];
    },
    section() {
      return this.current === "pipeline" ? this.schema.pipeline : this.schema.groups[this.current];
    },
    documentInfo(){return this.inputs.identity.document_data;},
    formattedAddress(){
      const d = this.documentInfo;
      if (!d) return "";
      const street = [d.street,d.house_number].filter(Boolean).join(" ");
      const town = [d.postal_code,d.municipality].filter(Boolean).join(" ");
      return [street,town].filter(Boolean).join(", ");
    },
    visibleSections(){
      return sections.map(s=>({...s,items:s.items.filter(k=>this.nav.includes(k))})).filter(s=>s.items.length);
    },
    nav() {
      const plain = (s) =>
        s
          .toLowerCase()
          .normalize("NFD")
          .replace(/[\u0300-\u036f]/g, "");
      return order.filter((k) =>
        plain(
          [
            label(k),
            this.schema.labels[k],
            ...(k==="identity"?identityKeys.map(label):[]),
            ...(k==="geometry"?["stěna plocha výška zóna rozměry otvor okno dveře"]:[]),
            ...(k==="ventilation"?["rekuperace ventilátor infiltrace vzduchotechnika"]:[]),
            ...(k==="renewables"?["fotovoltaika baterie střídač"]:[]),
            ...Object.keys(this.schema.groups[k]?.properties || {}).flatMap((f) => [f, label(f)]),
            ...(paths[k] || []).map(label),
            ...(k === "pipeline" ? ["kogenerace akumulace VZT solární kolektory"] : []),
          ].join(" "),
        ).includes(plain(this.filter)),
      );
    },
    zoneKeys() {
      const props = this.schema.definitions.ZoneUse.properties;
      if (["profiles", "lighting", "ventilation", "cooling", "heating", "dhw"].includes(this.current)) {
        const re = {
          profiles:
            /profile_id|residential|design_units|declared_profile|future_fitout|unoperated_existing_use/,
          lighting: /lighting/,
          ventilation: /ventilation|fan_|heat_recovery|infiltration|mechanical_airflow|local_extract/,
          cooling: /cooling/,
          heating: /heating|emitter|temperature_control/,
          dhw: /dhw|local_tap/,
        }[this.current];
        return Object.keys(props).filter((k) => !re.test(k));
      }
      return null;
    },
    meta() {
      return metaFields[this.current];
    },
    extra() {
      return paths[this.current];
    },
  },
  methods: {
    label,
    area, formatArea,
    addParcel(){
      (this.documentInfo.parcel_numbers??=[]).push("");
      this.$nextTick(()=>this.$refs.section?.querySelector(".parcel-line .m-field:last-of-type input")?.focus());
    },
    updateLocation(key, value){
      const identity = this.inputs.identity;
      const followsFields=!identity.address || identity.address===this.formattedAddress;
      this.documentInfo[key]=value;
      if(followsFields)identity.address=this.formattedAddress;
    },
    goto(key) {
      this.current = key;
      this.message = "";
      this.$nextTick(() => {
        const el = this.$refs.section;
        el?.querySelector("h3")?.focus({preventScroll:true});
        if (el?.getBoundingClientRect().top < 60) el.scrollIntoView({ block: "start" });
        this.$refs.nav?.querySelector('[aria-current="page"]')?.scrollIntoView({block:"nearest"});
      });
    },
    addRoom() {
      const { x, y, w, d, h, z } = this.rect;
      if (!(w > 0 && d > 0 && h > 0 && [x, y, z].every(Number.isFinite))) {
        this.message = "Doplňte šířku, délku, výšku a polohu zóny.";
        return;
      }
      this.message = "";
      const id = unique(
        "Z",
        this.tree.rooms.map((r) => r.id),
      );
      const rooms = this.tree.rooms;
      rooms.push({
        id,
        name: "Zóna " + (rooms.length + 1),
        height: h,
        polygon: [
          [x, y],
          [x + w, y],
          [x + w, y + d],
          [x, y + d],
        ],
        openings: [],
        elevation: z,
        thermal_role: "conditioned",
        floor_boundary: "auto",
      });
      (this.inputs.zones.zones ??= {})[id] = clone(this.model.zone_template || this.schema.zone);
      if (this.areas) this.areas[id] = Math.round(w * d * 1000) / 1000;
      if (rooms.length === 1 && this.inputs.dhw.hot_water && !this.inputs.dhw.hot_water.local_loss_zone_id)
        this.inputs.dhw.hot_water.local_loss_zone_id = id;
      this.roomIndex = rooms.length - 1;
      this.rect.x = x + w;
    },
    addOpening() {
      const id = unique(
        "O",
        this.tree.rooms.flatMap((r) => r.openings.map((o) => o.id)),
      );
      this.room.openings.push({ id, kind: "window", wall: 0, offset: 0, width: 1.2, height: 1.5, sill: 0.9 });
    },
    removeRoom() {
      const r = this.room;
      this.tree.rooms.splice(this.roomIndex, 1);
      delete this.inputs.zones.zones?.[r.id];
      if (this.areas) delete this.areas[r.id];
      for (const o of r.openings) delete this.inputs.openings.opening_constructions?.[o.id];
      if (this.inputs.dhw.hot_water?.local_loss_zone_id === r.id)
        this.inputs.dhw.hot_water.local_loss_zone_id = "";
      this.roomIndex = 0;
    },
    selectType(o, v) {
      const map = (this.inputs.openings.opening_constructions ??= {});
      if (v) map[o.id] = v;
      else delete map[o.id];
    },
    sum() {
      this.inputs.reference_area.energy_reference_area_m2 = Object.values(this.areas).reduce(
        (sum, n) => sum + (+n || 0),
        0,
      );
    },
    hidden(obj, keys) {
      return Object.keys(obj).filter((k) => !keys.includes(k));
    },
  },
  template: `
    <fieldset class="edit-grid detailed" :disabled="busy">
      <nav class="section-list" ref="nav" aria-label="Podrobné zadání">
        <label class="section-search">
          <ui-icon name="search"></ui-icon><input type="search" v-model="filter" placeholder="Hledat v zadání" aria-label="Hledat oddíl nebo parametr">
        </label>
        <div v-for="group in visibleSections" :key="group.title" class="nav-group">
          <div class="nav-caption">{{group.title}}</div>
          <button v-for="k in group.items" :key="k" :aria-current="k===current?'page':null" @click="goto(k)">{{label(k)}}</button>
        </div>
        <p v-if="!nav.length" class="section-hint" role="status">Žádný odpovídající oddíl.</p>
      </nav>
      <select class="section-select" :value="current" @change="goto($event.target.value)" aria-label="Oddíl podrobného zadání">
        <optgroup v-for="group in sections" :label="group.title" :key="group.title"><option v-for="k in group.items" :value="k">{{label(k)}}</option></optgroup>
      </select>
      <section ref="section" class="edit-section" :key="current">
        <fieldset class="view-fields" :disabled="readonly">
        <div class="section-header">
          <h3 tabindex="-1">{{label(current)}}</h3>
          <span class="section-position" :aria-label="'Oddíl '+(order.indexOf(current)+1)+' z '+order.length">{{order.indexOf(current)+1}} / {{order.length}}</span>
        </div>
        <template v-if="current==='identity' && documentInfo">
          <p class="section-hint">Tyto údaje se zobrazí na průkazu energetické náročnosti.</p>
          <div class="identity-fields">
            <label class="m-field" v-for="[key,title] in addressFields" :key="key" :class="'addr-'+key">{{title}}
              <input :value="documentInfo[key]??''" @input="updateLocation(key,$event.target.value)" :inputmode="key==='postal_code'?'numeric':'text'" :required="schema.definitions.DocumentData.required.includes(key)" autocomplete="off">
            </label>
            <div class="m-field full">
              <div class="address-label"><label :for="prefix+'certificate-address'">Adresa na průkazu</label>
                <button type="button" class="link" v-if="formattedAddress&&inputs.identity.address!==formattedAddress" @click="inputs.identity.address=formattedAddress">Sestavit z polí</button>
              </div>
              <input :id="prefix+'certificate-address'" required v-model="inputs.identity.address" placeholder="Doplní se z ulice, čísla domu, PSČ a obce" autocomplete="off">
            </div>
          </div>
          <div class="parcel-line">
            <div v-for="(value,i) in documentInfo.parcel_numbers" :key="i" class="m-field">
              <label :for="prefix+'parcel-'+i">{{documentInfo.parcel_numbers.length>1?'Parcelní číslo '+(i+1):'Parcelní číslo'}}</label>
              <span class="cat-input"><input :id="prefix+'parcel-'+i" v-model="documentInfo.parcel_numbers[i]" required>
              <button type="button" class="mini-remove" v-if="documentInfo.parcel_numbers.length>1" :aria-label="'Odebrat parcelu '+(i+1)" @click.prevent="askRemove('parcela '+(value||i+1),()=>documentInfo.parcel_numbers.splice(i,1))"><ui-icon name="trash"></ui-icon></button></span>
            </div>
            <button type="button" class="link add-parcel" @click="addParcel"><ui-icon name="plus"></ui-icon>Přidat parcelu</button>
          </div>
          <h4 class="form-part">Charakteristika budovy</h4>
          <div class="identity-fields">
            <label class="m-field">Převažující využití<input v-model="documentInfo.predominant_use" required></label>
            <label class="m-field">Období výstavby<input v-model="documentInfo.construction_period" required></label>
            <label class="m-field full">Vnější objem upravovaných prostor [m³]<input type="number" step="any" min="0" :value="documentInfo.external_conditioned_volume_m3" @input="documentInfo.external_conditioned_volume_m3=$event.target.value===''?null:$event.target.valueAsNumber" required></label>
            <label class="m-field full">Popis budovy<textarea v-model="documentInfo.building_description" rows="3" required></textarea></label>
          </div>
          <div class="identity-flags"><label v-for="k in flags" :key="k"><input type="checkbox" v-model="documentInfo[k]">{{label(k)}}</label></div>
          <details class="advanced-fields">
            <summary>Další údaje pro průkaz</summary>
            <field-tree :obj="documentInfo" :spec="schema.definitions.DocumentData" :omit="identityKeys" path="identity.document_data"></field-tree>
          </details>
          <details class="advanced-fields">
            <summary>Jak se ukládá podrobné zadání</summary>
            <p>Podrobná varianta se ukládá samostatně. {{model.from_native?'Při prvním otevření se přenesl prostorový model budovy.':'Ze souhrnných ploch nelze určit tvar budovy. V geometrii doplňte zóny a otvory. Zkontrolujte výchozí hodnoty konstrukcí, stínění a zdrojů.'}}</p>
          </details>
        </template>
        <p class="section-hint" v-if="current==='purpose'||current==='pipeline'">Jádro má ověřená pravidla pro data {{schema.review.from_}} až {{schema.review.through}}. Mimo toto období posouzení zastaví.</p>
        <p class="section-hint" v-if="current==='profiles'">Profil určuje hodinový provoz vybrané zóny. U nebytových prostor upravte také volbu Obytná zóna.</p>
        <p class="section-hint" v-if="current==='openings'">U každého otvoru zvolte stěnu a typ. V seznamu Typy konstrukcí můžete přidat další okna s vlastním U a zasklením.</p>
        <p class="section-hint" v-if="current==='shading'">Pro jednotlivá okna zvolte Stínění jednotlivých otvorů a přiřaďte parametry podle ID otvoru.</p>
        <p class="section-hint" v-if="current==='climate'">Výpočet používá ověřenou hodinovou řadu MPO ENB2023.</p>
        <p class="section-hint" v-if="current==='geometry'">Zadejte vnější rozměry zóny. Po přidání můžete upravit jednotlivé rohy půdorysu.</p>
        <template v-if="current==='geometry'">
          <div class="detail-tree">
            <label class="m-field" v-for="(title,key) in {w:'Šířka [m]',d:'Délka [m]',x:'Počátek X [m]',y:'Počátek Y [m]',h:'Výška [m]',z:'Výška podlahy [m]'}" :key="key">{{title}}<input type="number" step="any" v-model.number="rect[key]" :aria-describedby="message?prefix+'geometry-error':null" :aria-invalid="!!message&&(['w','d','h'].includes(key)?!(rect[key]>0):!Number.isFinite(rect[key]))"></label>
          </div>
          <div class="detail-tools"><button class="secondary" @click="addRoom">+ Přidat zónu</button><small role="alert" :id="prefix+'geometry-error'" class="inline-error" v-if="message">{{message}}</small></div>
        </template>
        <template v-if="zoneKeys||['geometry','zones','openings'].includes(current)">
          <div class="detail-tools" v-if="room">
            <select v-model.number="roomIndex" aria-label="Upravovaná zóna"><option v-for="(r,i) in tree.rooms" :key="r.id" :value="i">{{r.id}} · {{r.name}}</option></select>
            <button class="link" v-if="current==='geometry'" @click="askRemove('zóna '+room.name+' včetně otvorů a přiřazených hodnot',removeRoom)">Odebrat zónu</button>
          </div>
          <button v-else-if="current!=='geometry'" class="link" @click="goto('geometry')">Nejdřív přidat zónu v geometrii →</button>
          <template v-if="room&&current==='geometry'">
            <field-tree :key="room.id" :obj="room" :spec="schema.room" :omit="['id','origin','source_ids','openings']" :room="room" path="room"></field-tree>
            <div class="detail-tools"><label v-if="areas" class="m-field">Vztažná plocha zóny [m²]<input type="number" step="any" v-model.number="areas[room.id]"></label>
              <span class="section-hint">Vnější půdorys bez odečtů {{formatArea(area(room))}} m²</span></div>
          </template>
          <template v-if="room&&['geometry','openings'].includes(current)">
            <div class="detail-tools"><b>Okna a dveře</b><button class="link" @click="addOpening">+ Přidat otvor</button></div>
            <details class="opening-detail" v-for="(o,i) in room.openings" :key="o.id">
              <summary>{{o.id}} · {{label(o.kind)}} · stěna {{+o.wall+1}} · {{formatArea(o.width*o.height)}} m²</summary>
              <field-tree :obj="o" :room="room" :spec="schema.definitions.Opening" :omit="['id']" path="opening"></field-tree>
              <div class="detail-tools">
                <label class="m-field">Přiřazený typ<select :value="inputs.openings.opening_constructions?.[o.id]||''" @change="selectType(o,$event.target.value)"><option value="">Výchozí · {{label(o.kind)}}</option><option v-for="(_,id) in inputs.openings.constructions" :value="id">{{id}}</option></select></label>
                <button class="link" @click="askRemove('otvor '+o.id,()=>{selectType(o,'');room.openings.splice(i,1)})">Odebrat otvor</button>
              </div>
            </details>
            <wall-plan :room="room"></wall-plan>
          </template>
          <field-tree v-if="zone&&(zoneKeys||current==='zones')" :obj="zone" :spec="schema.definitions.ZoneUse" :key="'zone-'+room.id" :omit="zoneKeys" path="zone"></field-tree>
        </template>
        <template v-if="current==='reference_area'&&areas">
          <field-tree :obj="areas" :spec="{type:'object',additionalProperties:{type:'number'}}" path="areas"></field-tree>
          <button class="link" v-if="Object.keys(areas).length" @click="sum">Sečíst plochy zón</button>
        </template>
        <field-tree v-if="meta" :obj="tree.metadata" :spec="{type:'object',properties:meta,required:Object.keys(meta)}" path="metadata"></field-tree>
        <field-tree v-if="current==='pipeline'" :obj="tree.pipeline" :spec="section" path="pipeline"></field-tree>
        <field-tree v-else-if="current!=='identity'||!documentInfo" :obj="inputs[current]" :spec="section" :path="current" :omit="current==='zones'?['zones']:[]"></field-tree>
        <field-tree v-if="extra" :obj="tree.pipeline" :spec="schema.pipeline" :omit="hidden(schema.pipeline.properties,extra)" path="pipeline"></field-tree>
        </fieldset>
        <div class="edit-next"><button class="link" v-if="current!==order[0]" @click="goto(order[order.indexOf(current)-1])">← Předchozí</button><button class="secondary" v-if="current!==order.at(-1)" @click="goto(order[order.indexOf(current)+1])">{{label(order[order.indexOf(current)+1])}} →</button></div>
      </section>
    </fieldset>`,
};
