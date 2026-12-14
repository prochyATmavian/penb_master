import assert from "node:assert/strict";
import test from "node:test";
import {transcript} from "../frontend/voice.js";

globalThis.window = {addEventListener() {}};
const {Markup} = await import("../frontend/pilot.js");
const {DemoWork, DemoProject} = await import("../frontend/demo.js");
const {WelcomeGuide} = await import("../frontend/guide.js");

test("Navigace a přiložení řezu jsou okamžité, rozbor spustí jen zpracování", () => {
  const events=[];
  const guide={...WelcomeGuide.methods,index:5,history:[],focusLesson(){}};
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

test("Rozbor ukazuje údaje z výkresů postupně a při odchodu ukázku zastaví", t => {
  const sample={floors:[{},{}],net:112,height:2.6,facades:[{window:3},{window:8}]};
  const queue=new Set();
  t.mock.method(globalThis,"setTimeout",fn=>{queue.add(fn);return fn;});
  t.mock.method(globalThis,"clearTimeout",fn=>queue.delete(fn));
  const events=[];
  const work={...DemoWork.data(),...DemoWork.methods,step:1,sample,$emit:name=>events.push(name)};
  work.tasks=DemoWork.computed.tasks.call(work);
  assert.equal(work.tasks[0][3],"2 podlaží · 112 m²");
  assert.equal(work.tasks[1][3],"Světlá výška 2,6 m");
  assert.equal(work.tasks[2][3],"Okna celkem 11 m²");
  work.nextTask();
  DemoWork.beforeUnmount.call(work);
  assert.equal(queue.size,0);
  work.nextTask();
  for(let i=0;i<=work.tasks.length;i++) {
    assert.equal(work.current,i);
    assert.deepEqual(events,[]);
    const [fn]=queue;
    queue.delete(fn);
    fn();
  }
  assert.deepEqual(events,["done"]);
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
