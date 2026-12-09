// Only copy explicit numbers into the draft. Changing the catalogue never changes an existing project.
let groups = {},
  sources = {},
  accountPrefix = "";
export function loadPresets(data, account = "") {
  accountPrefix = account ? account + ":" : "";
  groups = data?.groups || {};
  sources = data?.sources || {};
}
const copy = (v) => JSON.parse(JSON.stringify(v));
const num = (v) =>
  Number(
    String(v ?? "")
      .replaceAll(" ", "")
      .replace(",", "."),
  );
const filled = (v) => v != null && String(v).trim() !== "";
const valid = (v) => filled(v) && Number.isFinite(num(v));
const fmt = (x) => (typeof x === "number" ? x.toLocaleString("cs-CZ", { maximumFractionDigits: 8 }) : x);
const title = {
  u: "U",
  glazing_g: "g",
  lambda: "λ",
  soil_lambda: "λ zeminy",
  soil_capacity: "Kapacita zeminy",
  storage_l: "Zásobník",
  pipe_length_m: "Potrubí",
  dhw_distribution_pct: "Účinnost distribuce",
  hot_water_c: "Teplá voda",
  cold_water_c: "Studená voda",
  storage_loss_wh_l_day: "Měrná ztráta zásobníku",
  loss_mode: "Metoda ztrát",
  pv_tilt_deg: "Sklon",
  pv_azimuth_deg: "Azimut",
  pv_performance_ratio: "Výkonnostní poměr",
  recovery: "Rekuperace",
  fan_sfp_each: "Příkon ventilátoru",
  lighting_w_m2_lx: "Měrný příkon",
  light_type_factor: "Činitel typu",
  fixed_shading: "Faktor pevného stínění",
  blind_factor: "Faktor zatažené clony",
  glazed_fraction: "Podíl skla",
  incidence_factor: "Optická korekce",
  bridge_delta_u: "Přirážka",
  heating_distribution_pct: "Účinnost distribuce",
  heating_generation_pct: "Účinnost výroby",
  heating_emission_pct: "Účinnost sdílení",
};
const units = {
  u: "W/(m²·K)",
  lambda: "W/(m·K)",
  soil_lambda: "W/(m·K)",
  soil_capacity: "J/(m³·K)",
  hot_water_c: "°C",
  cold_water_c: "°C",
  pv_azimuth_deg: "°",
  pv_tilt_deg: "°",
  fan_sfp_each: "W·s/m³",
  lighting_w_m2_lx: "W/(m²·lx)",
  storage_l: "l",
  pipe_length_m: "m",
  bridge_delta_u: "W/(m²·K)",
};
export function describe(values, fields = []) {
  return Object.entries(values)
    .filter(([k]) => k !== "name")
    .map(([key, x]) => {
      if (key === "layers")
        return x.map((l) => l.name + " " + fmt(l.mm) + " mm · λ " + fmt(l.lambda)).join(" / ");
      const field = fields.find((f) => f.key === key);
      const unit = field?.unit || units[key] || (key.endsWith("_pct") ? "%" : "");
      return (
        (field?.label || title[key] || key.replaceAll("_", " ")) +
        " " +
        (field?.choices?.[x] ??
          (x === "efficiency" ? "Souhrnná účinnost" : x === "physical" ? "Zásobník a potrubí" : fmt(x))) +
        (unit ? " " + unit : key === "storage_loss_wh_l_day" ? " Wh/(l·den)" : "")
      );
    })
    .join(" · ");
}
const norm = (v) =>
  String(v || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replaceAll(".", ",");
export function items(key, context = {}) {
  return (groups[key] || []).filter((r) =>
    Object.entries(r.when || {}).every(
      ([k, v]) => (k === "dhw_carrier" && context[k] === "same" ? context.carrier : context[k]) === v,
    ),
  );
}
const localKey = (id) => "penb-master:catalogue:v1:" + accountPrefix + id;
function saved(id) {
  try {
    const x = JSON.parse(localStorage.getItem(localKey(id)) || "[]");
    return Array.isArray(x) ? x : [];
  } catch {
    return [];
  }
}
function selectKeys(object, keys) {
  return Object.fromEntries(
    keys.filter((k) => Object.hasOwn(object, k) && filled(object[k])).map((k) => [k, object[k]]),
  );
}
function scalar(field, target, key, choices, read, write, id) {
  const k = field.key;
  const ok = (x) => valid(x) && num(x) >= (field.min ?? -Infinity) && num(x) <= (field.max ?? Infinity);
  const x = read ?? target[k];
  function row(r) {
    const value = r.values[key];
    return { ...r, values: { [k]: value }, detail: fmt(value) + (field.unit ? " " + field.unit : "") };
  }
  return {
    id: id || "field:" + k,
    title: field.label,
    fields: [field],
    entries: choices.filter((r) => ok(r.values[key])).map(row),
    current: ok(x) ? { [k]: num(x) } : null,
    accept: (v) => v && ok(v[k]),
    apply: (v) => (write ? write(v[k]) : (target[k] = v[k])),
  };
}
const aliases = {
  "geometry.north": "pv_azimuth_deg",
  "renewables.pv_kwp": "pv_kwp",
  soil_lambda: "physics",
  soil_capacity: "physics",
};
export function fieldSpec(f, target, context = target, read, write) {
  if (f.choices || ["date", "text"].includes(f.kind)) return null;
  const key = f.key,
    group = aliases[key] || key;
  if (!groups[group]) return null;
  return scalar(f, target, group === "physics" ? key : group, items(group, context), read, write);
}
const categories = { window: "okna", wall: "stěny", ground: "podlahy", roof: "střechy", door: "dveří" };
export function surfaceSpec(e, group, draft) {
  const scope = "part_" + e.kind;
  const props = group.properties,
    keys = ["u", "layers", ...props.map((f) => f.key)];
  const patterns = e.layers?.length ? "layers_" + e.kind : scope;
  const fields = [
    { key: "u", label: e.kind === "window" ? "Uw" : e.kind === "door" ? "Ud" : "U", unit: units.u },
    ...props,
  ];
  function snapshot(el) {
    const values = {};
    if (el.layers != null && !Array.isArray(el.layers)) return null;
    if (el.layers?.length) {
      if (el.layers.some((l) => !(num(l.mm) > 0 && num(l.lambda) > 0))) return null;
      values.layers = el.layers.map((l) => ({
        name: l.name || "Vrstva",
        mm: num(l.mm),
        lambda: num(l.lambda),
      }));
    } else if (num(el.u) > 0 && num(el.u) <= 10) values.u = num(el.u);
    else return null;
    for (const f of props) {
      const x = filled(el[f.key]) ? el[f.key] : (draft.values[f.default] ?? f.default);
      if (f.choices ? !Object.hasOwn(f.choices, x) : !(valid(x) && num(x) >= f.min && num(x) <= f.max))
        return null;
      values[f.key] = f.choices ? x : num(x);
    }
    return values;
  }
  const peers = draft.elements
    .filter((r) => r.kind === e.kind)
    .flatMap((r, i) => {
      const values = snapshot(r);
      const type = { wall: "Stěna", ground: "Podlaha", roof: "Střecha", door: "Dveře", window: "Okno" }[
        e.kind
      ];
      return r !== e && values ? [{ values, label: r.name || type + " " + (i + 1), source: "project" }] : [];
    });
  return {
    id: scope,
    title: "Vlastnosti " + categories[e.kind],
    fields,
    current: snapshot(e),
    hint:
      (e.layers?.length ? "Výběrem nahradíte aktuální vrstvy. " : "Změní se pouze uvedené vlastnosti. ") +
      "Plocha, orientace a označení zůstanou zachovány.",
    entries: [...items(patterns), ...peers],
    accept: (v) => v && Object.keys(v).every((k) => keys.includes(k)) && !!snapshot(v),
    apply: (v) => {
      if (v.layers?.length) delete e.u;
      if (v.u != null) delete e.layers;
      Object.assign(e, copy(selectKeys(v, keys)));
    },
  };
}
export function materialSpec(layer) {
  return {
    id: "material",
    title: "Materiál vrstvy",
    entries: items("material"),
    current:
      valid(layer.lambda) && num(layer.lambda) > 0
        ? { name: layer.name || "Materiál", lambda: num(layer.lambda) }
        : null,
    accept: (v) => v && num(v.lambda) > 0,
    apply: (v) => {
      layer.name = v.name;
      layer.lambda = v.lambda;
    },
  };
}
export function bridgeSpec(item) {
  const f = {
    key: "factor",
    label: item.kind === "linear" ? "Lineární vazba Ψ" : "Bodová vazba χ",
    unit: item.kind === "linear" ? "W/(m·K)" : "W/K",
    min: -100,
    max: 100,
  };
  return scalar(f, item, item.kind, items(item.kind), null, null, "bridge:" + item.kind);
}
export function visibleField(f, target) {
  const conditions = f.when || [];
  for (let i=0; i<conditions.length; i+=2) {
    const key=conditions[i], match=conditions[i+1];
    let x=target[key];
    if(key==="dhw_carrier"&&x==="same") x=target.carrier;
    if(match==="district_*" ? !x?.startsWith("district_") : match.startsWith("!") ? x===match.slice(1) : x!==match) return false;
  }
  return true;
}
const transferable = new Set([
  "ventilation","cooling","pv",
  "heating",
  "dhw",
  "lighting",
  "physics",
  "balance",
  "windows",
  "measures",
  "zone",
  "bridges",
]);
export function groupSpec(g, target) {
  if (!transferable.has(g.addition || g.key)) return null;
  if (g.key === "bridges" && target.bridge_mode === "items") return null;
  const skip = [
    "water_m3_year",
    "lit_area",
    "perimeter_m",
    "net_floor_area_m2",
    "air_volume_m3",
    "bridge_mode",
  ];
  const fields = g.fields.filter((f) => !f.key.includes(".") && !skip.includes(f.key) && f.kind !== "text");
  if (!fields.length) return null;
  const keys = fields.map((f) => f.key);
  const current = {};
  for (const f of fields) {
    if (!visibleField(f,target)) continue;
    const x = target[f.key];
    if (f.choices ? Object.hasOwn(f.choices, x) : valid(x) && num(x) >= f.min && num(x) <= f.max)
      current[f.key] = f.choices ? x : num(x);
  }
  const entries = items(g.addition || g.key, target)
    .map(r=>g.addition?{...r,values:selectKeys(r.values,keys)}:r)
    .filter(r=>Object.keys(r.values).length&&Object.keys(r.values).every(k=>keys.includes(k)));
  if (!entries.length) {
    for (const f of fields) {
      for (const row of items(f.key, target))
        if (row.source !== "description" && (row.label || g.key === "bridges")) entries.push(row);
    }
  }
  return {
    id: "group:" + g.key + ":" + keys.join(","),
    title: g.title,
    fields,
    current: Object.keys(current).length ? current : null,
    entries,
    accept: (v) => v && Object.keys(v).every((k) => keys.includes(k)),
    hint:
      g.key === "dhw"
        ? "Výběr zásobníku zapne výpočet ztrát podle rozměrů. Doplňte skutečnou délku a ztráty potrubí."
        : "Výběr doplní zobrazené parametry. Každý z nich můžete dále upravit.",
    apply: (v) => Object.assign(target, selectKeys(v, keys)),
  };
}
const questions = {
  "opaque.walls": ["part_wall"],
  "opaque.top": ["part_roof"],
  "opaque.base": ["part_ground"],
  "openings.types": ["part_window", "part_door", "glazed_fraction"],
  "shading.details": ["fixed_shading", "blind_factor"],
  "bridges.details": ["bridge_delta_u"],
  "heating.equipment": ["heating_generation_pct", "heating_distribution_pct", "heating_emission_pct"],
  "dhw.details": ["dhw"],
  "lighting.details": ["lighting"],
  "alternatives.measures": ["measures"],
};
export function answerSpec(q, values, current, write) {
  if (q.choices) return null;
  if (q.kind !== "text") return fieldSpec(q, {}, values, current, write);
  const keys = questions[q.key] || [];
  const available = keys.flatMap((k) =>
    items(k, { carrier: values["heating.kind"] }).map((r) => {
      const d = describe(
        r.values,
        k === "part_window" || k === "part_door"
          ? [{ key: "u", label: k === "part_window" ? "Uw" : "Ud", unit: units.u }]
          : [],
      );
      return {
        ...r,
        label: r.label || d,
        detail: r.label ? d : "",
        text: (r.label ? r.label + " · " : "") + d,
      };
    }),
  );
  const words = groups[q.key] || [];
  const entries = [...available, ...words.map((r) => ({ ...r, text: r.label }))];
  if (!entries.length) return null;
  return {
    id: "answer:" + q.key,
    title: q.label,
    entries,
    hint: "Výběr se doplní do odpovědi. Upřesněte, kterých částí budovy se týká.",
    apply: (_, row) =>
      write(
        [
          String(current ?? "").trim(),
          row.text + (row.source === "description" ? "" : " (typový předpoklad)"),
        ]
          .filter(Boolean)
          .join("\n"),
      ),
  };
}
const nativeMap = {
  glass_solar_transmittance: "glazing_g",
  glazing_fraction: "glazed_fraction",
  fixed_shading_factor: "fixed_shading",
  incidence_correction_factor: "incidence_factor",
  absorptance: "solar_absorptance",
  soil_conductivity_w_mk: "soil_lambda",
  soil_volumetric_capacity_j_m3k: "soil_capacity",
  hot_c: "hot_water_c",
  cold_c: "cold_water_c",
  tilt_deg: "pv_tilt_deg",
  azimuth_deg: "pv_azimuth_deg",
  auxiliary_active_w: "heating_auxiliary_w",
  fan_sfp_ws_m3: "fan_sfp_each",
  performance_ratio: "pv_performance_ratio",
  capacity_kwp: "pv_kwp",
  volume_l: "storage_l",
  inverter_kw: "power_kw",
  heat_recovery_efficiency: "recovery",
  thermal_bridge_delta_u: "bridge_delta_u",
  infiltration_air_changes: "infiltration_ach",
  available_power_kw: "power_kw",
  capacity_kw: "power_kw",
  battery_power_kw: "power_kw",
  immersion_kw: "power_kw",
  lighting_source_factor: "light_type_factor",
  lighting_daylight_factor: "light_daylight_factor",
  lighting_heat_fraction: "lighting_gain_fraction",
  design_illuminance_lx: "illuminance_lx",
  reference_maintenance_factor: "light_maintenance_factor",
  charge_efficiency: "efficiency",
  discharge_efficiency: "efficiency",
  retrofit_wall_insulation_mm: "mm",
  retrofit_lambda_w_mk: "material",
  lighting_convective_fraction: "internal_convective_fraction",
  cooling_convective_fraction: "heating_convective_fraction",
  emission_efficiency: "heating_emission_pct",
  distribution_efficiency: "heating_distribution_pct",
  conductivity_w_mk: "material",
};
export function nativeSpec(obj, key, inputs) {
  if (typeof obj[key] !== "number") return null;
  let k = nativeMap[key] || key;
  if (key === "performance") {
    if (obj.seasonal_heat_pump) return null;
    k =
      obj.kind === "heat_pump"
        ? "cop"
        : obj.kind === "boiler" && obj.carrier === "gas"
          ? "heating_generation_pct"
          : "efficiency";
  }
  const lists = [inputs?.opaque?.constructions, inputs?.openings?.types].filter(Array.isArray);
  const find = (id) =>
    inputs?.openings?.calculation?.constructions?.[id] || inputs?.opaque?.calculation?.constructions?.[id];
  const id = obj.id || lists.flatMap((a) => a || []).find((r) => find(r.id) === obj)?.id;
  const kind = obj.kind || find(id)?.kind || id;
  if (key === "u_w_m2k") k = "part_" + (kind === "floor" ? "ground" : kind);
  if (!groups[aliases[k] || k]) return null;
  if (k === "glazing_g" && obj.glass_g_basis !== "normal_incidence") return null;
  const prop = k.startsWith("part_") ? "u" : k === "material" ? "lambda" : k;
  const pct = k !== key && k.endsWith("_pct");
  const rows = items(aliases[k] || k, obj).map((r) => ({
    ...r,
    values: { [prop]: r.values[prop] / (pct ? 100 : 1) },
  }));
  return scalar(
    { key, label: title[prop] || key.replaceAll("_", " "), unit: units[prop] },
    obj,
    prop,
    rows,
    null,
    (x) => {
      obj[key] = x;
      if (key === "u_w_m2k" && id) {
        const match = find(id);
        if (match && match.u_w_m2k != null) match.u_w_m2k = x;
        for (const list of lists)
          for (const r of list || []) if (r.id === id && r.u_w_m2k != null) r.u_w_m2k = x;
      }
    },
    "native:" + k,
  );
}

export const Pick = {
  inject: ["openCatalogue"],
  props: ["spec", "label", "disabled"],
  template: `<button v-if="spec" type="button" class="cat-pick" :class="{named:label}" :disabled="disabled"
    :title="'Katalog · '+spec.title" :aria-label="'Katalog · '+spec.title" @click.prevent.stop="openCatalogue(spec)">
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linejoin="round" aria-hidden="true">
      <path d="M10 5C7 3 4 3 1.8 3.8v12C4 15 7 15 10 17c3-2 6-2 8.2-1.2v-12C16 3 13 3 10 5v12"/></svg>{{label||''}}</button>`,
};
export const Catalogue = {
  data: () => ({ spec: null, query: "", own: [], naming: false, name: "", error: "", remove: null }),
  computed: {
    rows() {
      const spec = this.spec;
      const all = [...this.own.map((r, i) => ({ ...r, idx: i, source: "own" })), ...spec.entries];
      return all
        .map((r) => {
          const [source, url] = sources[r.source] || [
            r.source === "own" ? "Vlastní katalog" : "Z tohoto projektu",
            "",
          ];
          return { ...r, sourceLabel: source, url, detail: r.detail ?? describe(r.values, spec.fields) };
        })
        .filter((r) => norm([r.label, r.sourceLabel, r.detail].join(" ")).includes(norm(this.query.trim())));
    },
  },
  methods: {
    show(spec) {
      this.spec = spec;
      this.naming = false;
      this.query = "";
      this.error = "";
      this.name = "";
      this.remove = null;
      this.own = spec.accept
        ? saved(spec.id).filter((r) => r && typeof r.label === "string" && spec.accept(r.values))
        : [];
      this.$refs.dialog.showModal();
      this.$nextTick(() => {
        this.$refs.search?.focus();
        this.$refs.list.scrollTop = 0;
      });
    },
    persist(rows) {
      try {
        localStorage.setItem(localKey(this.spec.id), JSON.stringify(rows));
        this.own = rows;
        this.error = "";
        return true;
      } catch {
        this.error = "Katalog nelze uložit do úložiště prohlížeče.";
        return false;
      }
    },
    save() {
      const label = this.name.trim();
      if (!label) return;
      if (this.own.some((v) => norm(v.label) === norm(label))) {
        this.error = "Tento název už používáte.";
        return;
      }
      if (this.persist([{ label, values: copy(this.spec.current) }, ...this.own])) {
        this.naming = false;
        this.name = "";
        this.query = "";
        this.$refs.list.scrollTop = 0;
      }
    },
    choose(row) {
      this.spec.apply(row.values, row);
      this.$refs.dialog.close();
    },
  },
  template: `
    <dialog ref="dialog" class="cat-dialog" aria-labelledby="catalogue-title" @close="spec=null">
      <template v-if="spec">
        <div class="dialog-head"><h2 id="catalogue-title">{{spec.title}}</h2><button class="link" aria-label="Zavřít katalog" @click="$refs.dialog.close()">×</button></div>
        <p class="section-hint">{{spec.hint||'Vyberte hodnotu nebo si uložte vlastní. Po výběru můžete číslo přepsat.'}}</p>
        <input ref="search" v-model="query" type="search" aria-label="Hledat v katalogu" placeholder="Hledat v katalogu…">
        <div class="cat-items" ref="list">
          <div class="cat-row" v-for="r in rows">
            <button type="button" @click="choose(r)"><strong>{{r.label||r.detail}}</strong><span v-if="r.label&&r.detail">{{r.detail}}</span>
              <small v-if="!r.url&&r.label">{{r.sourceLabel}}</small></button>
            <a v-if="r.url" :href="r.url" target="_blank" rel="noopener noreferrer" :title="r.sourceLabel">{{r.sourceLabel}} ↗</a>
            <button v-if="r.idx!=null" class="link remove" @click="remove===r.idx?(persist(own.filter((_,i)=>i!==r.idx)),remove=null):remove=r.idx">{{remove===r.idx?'Potvrdit odebrání':'Odebrat'}}</button>
          </div>
          <p v-if="!rows.length" class="section-hint">Výběru neodpovídá žádná položka.</p>
        </div>
        <div class="cat-footer">
          <form v-if="naming" @submit.prevent="save">
            <label>Název položky<input v-model="name" maxlength="90" placeholder="Např. Typ A" required></label>
            <button class="primary" :disabled="!name.trim()">Uložit</button>
          </form>
          <button v-else-if="spec.current" class="link" @click="naming=true;remove=null">+ Uložit současné nastavení do katalogu</button>
          <p v-if="error" role="alert" class="inline-error">{{error}}</p>
          <small>{{naming?'Vlastní položky jsou dostupné v tomto prohlížeči napříč projekty.':'Typové údaje jsou orientační. Přednost mají doložené vlastnosti konkrétního výrobku.'}}</small>
        </div>
      </template>
    </dialog>`,
};
