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
} from "../frontend/catalogue.js?v=3";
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

const {visibleField} = await import("../frontend/catalogue.js?v=3");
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

// The same controls must work in the live interview and the administrator's isolated preview.
const {QuestionRow, citedPages, questionText, questionGroup, gapText}=await import("../frontend/questions.js");
const form={questions:Object.values(questions),known:[]};
const doc={evidence:[{id:"pdf",filename:"Půdorysy.pdf",pages:3},{id:"doc",filename:"Zadání.docx",pages:0}]};
const preview = (q, base="") => {
  const events=[];
  const row={...QuestionRow.data(),...QuestionRow.methods,q,form,doc,base,value:"",events,
    $emit:(...args)=>events.push(args)};
  for(const [key, fn] of Object.entries(QuestionRow.computed))
    Object.defineProperty(row,key,{get:()=>fn.call(row)});
  return row;
};
for (const q of form.questions.filter(q=>q.kind==="choice")){
  const admin=preview(q,"/auth/admin/users/1/projects/test");
  const owner=preview(q);
  assert(admin.choiceCount>=2 && admin.choiceCount===owner.choiceCount);
  for(const code of Object.keys(q.choices)){
    admin.select(code);
    assert.equal(admin.shown,code);
    assert.deepEqual(admin.events,[]);
    owner.select(code);
    assert.deepEqual(owner.events.splice(0),[["update",code],["save"]]);
  }
}
assert.match(questionText(questions["dhw.kind"]).label,/sprchování/);
assert.equal(questionGroup(questions["dhw.kind"]),"Příprava teplé vody");
assert.equal(gapText("2. NP, SZ straně, typy výplní"),"2. nadzemní podlaží, severozápadní straně, typy oken a dveří");
assert(form.questions.every(q=>questionGroup(q) && questionText(q).label));
for(const key of ["dhw.details","opaque.walls","openings.types","lighting.details","heating.equipment"]){
  const admin=preview(questions[key],"admin");
  const owner=preview(questions[key]);
  assert(admin.preset.entries.length>0 && !admin.preset.accept && !admin.preset.current);
  first(admin.preset);
  assert(admin.shown.length>0 && admin.events.length===0);
  first(owner.preset);
  assert.deepEqual(owner.events,[["update",admin.shown]]);
}
const entry={asset_id:"pdf",filename:"jiný.pdf",page:2,value:"65 m²",locator:"Místnost 101",quality:"partial"};
const plans={key:"geometry.plans",observations:[entry,entry,{...entry,locator:"Kóta"},{...entry,page:7},
  {...entry,asset_id:"doc",page:1},{...entry,asset_id:"cizí"}]};
const refs=citedPages(plans,form,doc);
assert.deepEqual(refs.map(s=>s.label),["Půdorysy.pdf · str. 2","Zadání.docx"]);
assert.equal(refs[0].entries.length,2);
assert(!refs[0].related);
assert(citedPages({key:"geometry.volume"},{questions:[plans],known:[]},doc)[0].related);
assert.deepEqual(citedPages({key:"dhw.kind"},{questions:[plans],known:[]},doc),[]);

// No generated prose can replace the stable primary question, including new branches.
for(const q of form.questions){
  const copy=questionText({...q,gap:"Odborný rozbor nesmí nahradit otázku."});
  assert(copy.label.endsWith("?") && !copy.label.includes("rozbor nesmí"),q.key);
  if(q.when)assert(copy.hint,q.key);
}
const previewPv=preview(questions["renewables.pv"],"admin");
previewPv.form={branches:form.questions.filter(q=>q.when),questions:[questions["renewables.pv"]],known:[]};
previewPv.select("yes");
assert(previewPv.previewChildren.some(q=>q.key==="renewables.battery"));
assert(!previewPv.previewChildren.some(q=>q.key==="renewables.battery_kwh"));
previewPv.toggleEstimate({target:{checked:true}});
assert.equal(previewPv.previewChildren.length,0);
assert.deepEqual(previewPv.events,[]);
const {answerVariants}=await import("../frontend/questions.js");
const aq={...questions["heating.kind"],variants:[
  {value:"gas",refs:[{asset_id:"pdf",page:1,value:"gas"},{asset_id:"doc",page:1,value:"gas"}]},
  {value:"solid",refs:[{asset_id:"pdf",page:2,value:"solid"}]},
]};
const av=answerVariants(aq,doc);
assert.equal(av[0].label,"Plynový kotel");
assert.deepEqual(av[0].pages.map(p=>p.page),[1,1]);
assert.equal(av[1].pages[0].page,2);
assert.equal(av[1].pages[0].entries[0].raw,"solid");
const arow=preview(aq,"admin");
arow.takeVariant(av[0]);
assert.equal(arow.shown,"gas");
assert.deepEqual(arow.events,[]);
arow.known=true;
assert.equal(arow.variants.length,0);
arow.editing=true;
assert.equal(arow.variants.length,2);
