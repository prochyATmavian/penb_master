import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  Catalogue,
  loadPresets,
  items,
  surfaceSpec,
  materialSpec,
  fieldSpec,
  groupSpec,
  answerSpec,
  nativeSpec,
  bridgeSpec,
} from "../frontend/catalogue.js";
const { presets, groups, values, questions } = JSON.parse(readFileSync(0, "utf8"));
loadPresets(presets);
const get = (k) => groups.find((g) => g.key === k);
const first = (s) => s.apply(s.entries[0].values, s.entries[0]);
const win = { kind: "window", orientation: "SE", area: 12, azimuth_deg: 138, u: 1.6, fixed_shading: 0.68 };
const win2 = { kind: "window", orientation: "W", area: 8, u: 2.1 };
const draft = { elements: [win, win2], values };
first(surfaceSpec(win, get("part_window"), draft));
assert.deepEqual([win.u, win.glazing_g, win.fixed_shading, win.azimuth_deg], [0.93, 0.5, 0.68, 138]);
assert.equal(win2.u, 2.1);
win.u = "0,81";
const second = surfaceSpec(win2, get("part_window"), draft);
second.apply(second.entries.find((r) => r.source === "project").values);
assert.deepEqual(
  [win2.u, win2.glazing_g, win2.fixed_shading, win2.orientation, win2.area],
  [0.81, 0.5, 0.68, "W", 8],
);
assert.equal(win2.azimuth_deg, undefined);
const wall = { kind: "wall", layers: [{}], area: 11, orientation: "N" };
first(surfaceSpec(wall, get("part_wall"), { ...draft, elements: [wall] }));
const old = wall.layers[0].mm;
first(materialSpec(wall.layers[0]));
assert.equal(wall.layers[0].mm, old);
assert.ok(wall.layers[0].lambda > 0);
const tech = { ...values, carrier: "district_other" };
first(groupSpec(get("physics"), tech));
assert.deepEqual([tech.soil_lambda, tech.soil_capacity], [1.5, 3000000]);
first(groupSpec(get("dhw"), tech));
assert.equal(tech.loss_mode, "physical");
assert.equal(tech.storage_l, 87);
assert.ok(Math.abs(tech.storage_loss_wh_l_day * 87 - 42 * 24) < 0.001);
const field = get("heating").fields.find((f) => f.key === "heating_generation_pct");
assert.equal(
  fieldSpec(field, tech).entries.some((r) => r.label.includes("plynový")),
  false,
);
tech.carrier = "gas";
first(fieldSpec(field, tech));
assert.equal(tech.heating_generation_pct, 84);
const typed = { kind: "boiler", carrier: "gas", performance: 0.9 };
first(nativeSpec(typed, "performance", {}));
assert.equal(typed.performance, 0.84);
const original = { kind: "window", u_w_m2k: 1.2 };
const native = {
  openings: { types: [{ id: "W1", u_w_m2k: 1.2 }], calculation: { constructions: { W1: original } } },
};
first(nativeSpec(original, "u_w_m2k", native));
assert.equal(original.u_w_m2k, 0.93);
assert.equal(native.openings.types[0].u_w_m2k, 0.93);
const point = { kind: "point", quantity: 2 };
first(bridgeSpec(point));
assert.equal(point.factor, 0);
let answer;
first(answerSpec(questions["openings.types"], {}, "Jižní okna", (v) => (answer = v)));
assert.ok(answer.startsWith("Jižní okna\nTrojsklo") && answer.includes("0,93"));
first(answerSpec(questions["renewables.pv_kwp"], {}, null, (v) => (answer = v)));
assert.ok(answer > 0);
assert.equal(
  answerSpec(questions["identity.address"], {}, "", () => {}),
  null,
);
for (const g of groups)
  for (const f of [...g.fields, ...(g.properties || [])]) {
    const spec = fieldSpec(f, tech);
    if (spec) assert.ok(spec.entries.length, f.key);
  }
assert.ok(items("part_window").length > 2);

const {visibleField} = await import("../frontend/catalogue.js");
const show = (key,target) => get(key).fields.filter(f=>visibleField(f,target)).map(f=>f.key);
const systemsDraft = {vent_mode:"natural",pv_mode:"no",cooling_mode:"no",source_mode:"single",carrier:"heat_pump",dhw_carrier:"same"};
assert.deepEqual(show("ventilation",systemsDraft),["vent_mode"]);
assert.deepEqual(show("pv",systemsDraft),["pv_mode"]);
assert(show("dhw",systemsDraft).includes("dhw_cop"));
assert(!show("heating",systemsDraft).includes("heating_generation_pct"));
for (const key of ["ventilation","cooling","pv"]) first(groupSpec(get(key),systemsDraft));
assert.equal(systemsDraft.vent_mode,"extract");
assert.equal(systemsDraft.cooling_mode,"yes");
assert.equal(systemsDraft.pv_mode,"yes");
assert(!show("ventilation",systemsDraft).includes("vent_recovery"));
systemsDraft.vent_mode="mechanical";
systemsDraft.battery_mode="yes";
assert(show("ventilation",systemsDraft).includes("vent_recovery"));
assert(show("pv",systemsDraft).includes("battery_kwh"));
systemsDraft.pv_mode="no";
assert(!show("pv",systemsDraft).includes("battery_kwh"));

// Two logins in the same browser must not offer each other's custom presets.
const storedRows = new Map();
globalThis.localStorage = {getItem: key => storedRows.get(key) ?? null, setItem: (key, value) => storedRows.set(key, value)};
const spec = {id: "part_window", accept: () => true};
const panel = {spec, $refs: {dialog: {showModal() {}}}, $nextTick() {}};
loadPresets(presets, "account-a");
const sample = [{label: "Moje okno", values: {u: 0.75}}];
assert.ok(Catalogue.methods.persist.call(panel, sample));
for (const [account, expected] of [["account-b", []], ["", []], ["account-a", sample]]) {
  loadPresets(presets, account);
  Catalogue.methods.show.call(panel, spec);
  assert.deepEqual(panel.own, expected);
}
