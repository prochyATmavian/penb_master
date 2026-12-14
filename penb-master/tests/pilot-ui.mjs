import assert from "node:assert/strict";
import test from "node:test";
import {transcript} from "../frontend/voice.js";

globalThis.window = {addEventListener() {}};
const {Markup, ReportIssue} = await import("../frontend/pilot.js");
const {elapsedText} = await import("../frontend/upload.js");
const {DemoWork, DemoProject, demoProgress, practiceEditor} = await import("../frontend/demo.js");
const {WelcomeGuide, PracticeReport} = await import("../frontend/guide.js");

function walkthrough(extra={}) {
  const guide={...WelcomeGuide.data(),...WelcomeGuide.methods,draft:{},focusLesson(){},...extra};
  Object.defineProperty(guide,"target",{get(){return this.lessons[this.index][0];}});
  Object.defineProperty(guide,"page",{get(){return this.lessons[this.index][3];}});
  return guide;
}

const building = {practice:{manual:{
  initial:{values:{"zones.flats":15,clear_height_m:2.6,"reference_area.area":1180,"geometry.volume":3600,
    cooling_mode:"no","heating.equipment":"Radiátory","profiles.operation":"Celoroční provoz"},
    elements:[{kind:"window",area:12}],bridges:[],lights:[]},
  groups:[{key:"zone"},{key:"part_window"},{key:"cooling"}],
}}};

test("Přepínač S AI a Ručně po rozboru zachová obě zadání a historii průvodce", () => {
  const guide=walkthrough();
  guide.openStep(2);
  assert.equal(guide.target,"toggle");
  const sample=building;
  const demo={...DemoProject.methods,draft:guide.draft,sample,guided:true,step:2,
    get reviewing(){return DemoProject.computed.reviewing.call(this);},
    $emit(name,value){if(name==="mode-change") guide.modeChanged(value);}};
  assert.equal(demo.reviewing,false);
  demo.switchMode(true);
  assert.equal(demo.reviewing,true);
  const model=guide.draft.summary;
  assert.equal(model.draft.values["zones.flats"],15);
  assert.equal(model.draft.values.cooling_mode,"");
  model.draft.values["zones.flats"]="16";
  model.draft.elements[0].area=18;
  demo.switchMode(false);
  assert.equal(guide.target,"answer");
  assert.equal(demo.reviewing,false);
  demo.draft.answer="Podlahové topení";
  const history=guide.history.slice();
  demo.switchMode(true);
  assert.equal(guide.target,"toggle");
  assert.equal(model.draft.values["zones.flats"],"16");
  assert.equal(model.draft.values["heating.equipment"],"Podlahové topení");
  assert.equal(model.draft.elements[0].area,18);
  assert.equal(model.initial.elements[0].area,12);
  demo.switchMode(false);
  assert.deepEqual(guide.history,history);
  assert.equal(guide.draft.answer,"Podlahové topení");
  guide.previous();
  assert.equal(guide.target,"toggle");
  assert.equal(demo.reviewing,false);
  const other=practiceEditor(building,{},3);
  assert.equal(other.draft.values["zones.flats"],15);
  assert.equal(other.draft.values.cooling_mode,"no");
  assert.equal(other.draft.elements[0].area,12);
  guide.openStep(3);
  assert.equal(guide.target,"systems");
  guide.openStep(4);
  assert.equal(guide.target,"pdf");
});

test("Přímá ruční cesta používá stejné oddíly a vrací se k výpočtu", () => {
  const guide=walkthrough({sample:building});
  guide.go("mode");
  guide.startManual();
  assert.equal(guide.draft.manualMode,true);
  assert.equal(guide.target,"toggle");
  assert.equal(guide.draft.summary.groups,building.practice.manual.groups);
  guide.go("systems");
  assert.equal(guide.draft.manualMode,false);
  const history=guide.history.slice();
  guide.modeChanged(true);
  guide.modeChanged(false);
  assert.equal(guide.target,"systems");
  assert.deepEqual(guide.history,history);
  guide.previous();
  assert.equal(guide.draft.manualMode,true);
  guide.previous();
  assert.equal(guide.target,"mode");
  assert.equal(guide.draft.manualMode,false);
});

test("Souhrnné a podrobné zadání si drží oddělené změny a nepřepisují vzor ani ruční opravu", async () => {
  const calls=[];
  const data={initial:{values:{},tree:{rooms:[]}},schema:{},zone_template:{}};
  const demo={...DemoProject.methods,draft:{cooling:"Ano"},step:3,sample:building,
    portalApi:async (...args)=>{calls.push(args);return data;},
    get reviewing(){return DemoProject.computed.reviewing.call(this);}};
  demo.switchMode(true);
  const d=demo.draft.summary.draft;
  assert.equal(d.values.cooling_mode,"yes");
  d.values.cooling_mode="no";
  await demo.changeDepth(true);
  demo.draft.detail.draft.tree.rooms.push({id:"R1"});
  await demo.changeDepth(false);
  demo.switchMode(false);
  demo.switchMode(true);
  assert.equal(d.values.cooling_mode,"no");
  await demo.changeDepth(true);
  assert.equal(demo.draft.detail.draft.tree.rooms.length,1);
  assert.equal(data.initial.tree.rooms.length,0);
  assert.deepEqual(calls,[["/studio/demo/practice.json?detailed=true"]]);
});

test("Samostatné demo uzamkne přepnutí při diktování a zpracování", () => {
  const demo={...DemoProject.methods,step:2,draft:{},guided:false,dictating:true,
    sample:building,
    get reviewing(){return DemoProject.computed.reviewing.call(this);}};
  demo.switchMode(true);
  assert.equal(demo.reviewing,false);
  demo.dictating=false;
  demo.working=true;
  demo.switchMode(true);
  assert.equal(demo.reviewing,false);
  demo.working=false;
  demo.switchMode(true);
  assert.equal(demo.reviewing,true);
  demo.switchMode(false);
  assert.equal(demo.reviewing,false);
});

test("Po hlášení následuje gratulace i bez snímku, návrat neztratí dotazník", () => {
  const guide=walkthrough({draft:{answer:"Radiátory"}});
  guide.go("feedback");
  guide.go(guide.index+1);
  assert.equal(guide.target,"report");
  guide.go("complete");
  assert.equal(guide.index,guide.lessons.length-1);
  guide.previous();
  assert.equal(guide.target,"report");
  guide.previous();
  assert.equal(guide.target,"feedback");
  assert.equal(guide.draft.answer,"Radiátory");
});

test("Hlášení v průvodci nejdřív nabídne tlačítko a teprve na vyžádání otevře okno se vzorovým snímkem", async () => {
  const events=[];
  const dialog={
    scrollHeight:780,showModal(){events.push("open");},close(){events.push("close");},
    querySelector(selector){return {focus(){events.push(selector);}};},
  };
  const guide=walkthrough({active:true,$refs:{spotlight:dialog,canvas:{}},$nextTick:async()=>{}});
  guide.go("report");
  await WelcomeGuide.methods.focusLesson.call({...guide,target:guide.target,overlay:true});
  assert.deepEqual(events,[".report-button"]);
  const practice={...PracticeReport.data(),...PracticeReport.methods,$refs:{dialog},
    $emit:event=>events.push(event),$nextTick:async()=>{}};
  practice.open();
  assert.equal(practice.drawing,false);
  practice.draft.kind="idea";
  practice.draft.description="Ukázková poznámka";
  await practice.showSample(true);
  assert.equal(practice.drawing,true);
  assert.equal(dialog.scrollTop,dialog.scrollHeight);
  await practice.showSample(false);
  assert.equal(dialog.scrollTop,0);
  assert.equal(practice.draft.description,"Ukázková poznámka");
  assert.deepEqual(PracticeReport.data().draft,{kind:"bug",description:""});
  practice.next();
  assert.deepEqual(events,[".report-button","open","canvas",".report-actions button","close","next"]);
});

test("Samostatné hlášení odešle jen vybraný typ a vlastní popis, prázdný popis neodešle", async () => {
  const sent=[];
  const report={...ReportIssue.methods,draft:{kind:"idea",description:"  "},context:"Projekt",diagnostics:[],
    $refs:{},$nextTick:fn=>fn(),$emit:()=>{},portalApi:async (path,form)=>{
      sent.push([path,form.get("kind"),form.get("description")]);
      return {id:123};
    }};
  await report.send();
  assert.equal(sent.length,0);
  for (const kind of ["idea","bug"]) {
    report.draft={kind,description:" Zkouška "};
    await report.send();
    assert.deepEqual(report.draft,{kind:"bug",description:""});
  }
  assert.deepEqual(sent,[["/auth/feedback","idea","Zkouška"],["/auth/feedback","bug","Zkouška"]]);
});

test("Závěr odděluje odhlášení dema, otevření formuláře a přeskočení průvodce", async () => {
  for (const [options,action,expected] of [
    [{guest:true},"exit-demo",["close","exit-demo"]],
    [{guest:true,canCreate:true},"create",[]],
    [{canCreate:true},"create",["/auth/welcome","close","create"]],
    [{canCreate:true,draftFull:true},"create",[]],
    [{canCreate:true},"exit-demo",[]],
    [{guest:true},undefined,["/auth/welcome","close"]],
    [{canCreate:true},undefined,["/auth/welcome","close"]],
  ]) {
    const calls=[];
    const guide=walkthrough({...options,portalApi:async path=>calls.push(path),
      $refs:{dialog:{close:()=>calls.push("close")}},$emit:event=>calls.push(event)});
    await guide.finish(action);
    assert.deepEqual(calls,expected);
  }
});

test("Navigace a přiložení řezu jsou okamžité, rozbor spustí jen zpracování", () => {
  const events=[];
  const guide=walkthrough({index:5});
  const demo={...DemoProject.methods,guided:true,step:1,draft:{},working:false,
    $emit(name) {
      events.push(name);
      if (name==="sample-ready") guide.go(6);
    }};
  demo.addSample(true);
  assert.equal(guide.index,6);
  assert.equal(demo.working,false);
  demo.process();
  demo.process();
  assert.equal(demo.working,true);
  assert.deepEqual(events,["sample-ready","processing"]);
  guide.previous();
  DemoProject.watch.lesson.call(demo,"upload");
  assert.equal(guide.index,5);
  assert.equal(demo.working,false);
  assert.deepEqual(guide.history,[]);
  demo.go(3);
  assert.deepEqual(events,["sample-ready","processing","step"]);
});

const sample={floors:[{},{},{}],net:112,height:2.6,facades:[{window:3},{window:8}],questions:Array(41)};

test("Rozbor počítá strany výkresů a dotazníku a příprava vstupů počítá odpovědi", () => {
  const tasks=DemoWork.computed.tasks.call({step:1,sample});
  assert.equal(tasks[0][3],"3 podlaží · 112 m²");
  assert.equal(tasks[1][3],"Světlá výška 2,6 m");
  assert.equal(tasks[2][3],"Okna celkem 11 m²");
  assert.deepEqual([0,1,2,3,4,5,6].map(s=>demoProgress(1,sample,s*1000).current),[0,0,0,1,2,3,4]);
  for (const [step,total,seconds] of [[1,6,6],[2,41,4]]) {
    const start=demoProgress(step,sample,0);
    assert.equal(start.done,0);
    assert.equal(start.total,total);
    assert.equal(start.eta,"≈ "+seconds+" s");
    const half=demoProgress(step,sample,seconds*500);
    assert.equal(half.done,Math.floor(total/2));
    assert.equal(half.eta,"≈ "+seconds/2+" s");
    assert.equal(half.elapsed,"00:0"+seconds/2);
    const end=demoProgress(step,sample,seconds*1000);
    assert.equal(end.done,total);
    assert.equal(end.finished,false);
    assert.equal(end.eta,"Dokončování…");
    const later=demoProgress(step,sample,90000);
    assert.equal(later.done,total);
    assert.equal(later.finished,true);
  }
  assert.equal(elapsedText(3661000),"1:01:01");
  assert.equal(elapsedText(-100),"00:00");
  assert.equal(elapsedText(NaN),"—");
});

test("Zastavení a odchod zruší časovač a zachovají rozepsané odpovědi", t => {
  const queue=new Set();
  t.mock.method(globalThis,"setTimeout",fn=>{queue.add(fn);return fn;});
  t.mock.method(globalThis,"clearTimeout",fn=>queue.delete(fn));
  const events=[];
  const work={...DemoWork.methods,step:2,sample,started:performance.now(),
    get progress(){return demoProgress(this.step,this.sample,this.ms);},
    $emit:name=>events.push(name)};
  work.tick();
  assert.equal(queue.size,1);
  DemoWork.beforeUnmount.call(work);
  assert.equal(queue.size,0);
  work.tick();
  work.stop();
  assert.equal(queue.size,0);
  assert.deepEqual(events,["stop"]);
  const demo={...DemoProject.methods,guided:true,working:true,step:2,draft:{answer:"Radiátory"},
    $emit:name=>events.push(name)};
  demo.stop();
  assert.equal(demo.working,false);
  assert.equal(demo.step,2);
  assert.equal(demo.draft.answer,"Radiátory");
  assert.deepEqual(events,["stop","stopped"]);
  work.started-=5000;
  work.tick();
  assert.deepEqual(events,["stop","stopped","done"]);
  assert.equal(queue.size,0);
});

test("Živý přepis opravuje rozpoznávanou větu a zachová ruční text i předchozí věty", () => {
  const update = transcript("Původní údaj.");
  assert.equal(update("partialresult",{partial:"jsou"}),"Původní údaj. jsou");
  assert.equal(update("partialresult",{partial:"jsou tři"}),"Původní údaj. jsou tři");
  assert.equal(update("result",{text:"jsou tři byty"}),"Původní údaj. jsou tři byty");
  assert.equal(update("partialresult",{partial:" [unk] máme  okna "}),"Původní údaj. jsou tři byty máme okna");
  assert.equal(update("closed",{text:"máme okna"}),"Původní údaj. jsou tři byty máme okna");
});

test("Diktování respektuje limit pole a prázdné ukončení", () => {
  const update = transcript("", 5);
  assert.equal(update("partialresult",{partial:"dům je"}),"dům j");
  assert.equal(update("result",{text:"dům"}),"dům");
  assert.equal(update("closed",{text:""}),"dům");
});

test("Tužka kreslí volnou čáru podle měřítka, vrací jednotlivé tahy a neukládá přerušené", async t => {
  const prior = globalThis.Path2D;
  globalThis.Path2D = class {
    points = [];
    moveTo(x,y) { this.points.push([x,y]); }
    lineTo(x,y) { this.points.push([x,y]); }
  };
  t.after(() => { if (prior) globalThis.Path2D=prior; else delete globalThis.Path2D; });
  const ink=[];
  const ctx={stroke(path){ink.push(path);},fillRect(){},drawImage(){ink.length=0;}};
  const canvas = {
    clientWidth:200, getContext:()=>ctx, setPointerCapture(){},
    getBoundingClientRect:()=>({left:10,top:15,width:200,height:100}),
    toBlob:done=>done(new Blob(["snímek"])),
  };
  const editor = {...Markup.data(), ...Markup.methods,width:400,height:200,$refs:{canvas}};
  const point = (clientX,clientY) => ({pointerId:1,button:0,isPrimary:true,clientX,clientY});
  editor.begin(point(12,21));
  editor.move(point(80,60));
  editor.move(point(34,90));
  editor.end(point(26,45),true);
  assert.deepEqual(ink[0].points.slice(2),[[140,90],[48,150],[32,60]]);
  editor.begin(point(99,99));
  editor.end(point(88,95),false);
  assert.equal(ink.length,1);
  editor.begin(point(111,50));
  editor.end(point(222,60),true);
  assert.equal(ink.length,2);
  editor.undo();
  assert.equal(ink.length,1);
  const original = new Blob(["původní"]);
  assert.notEqual(await editor.file(original),original);
  editor.undo();
  assert.equal(await editor.file(original),original);
  editor.pencil=false;
  editor.begin(point(20,35));
  assert.equal(editor.drag,null);
});
