import assert from "node:assert/strict";
import test from "node:test";
import {transcript} from "../frontend/voice.js";

globalThis.window = {addEventListener() {}};
const {Markup} = await import("../frontend/pilot.js");
const {DemoProgress, DemoProject} = await import("../frontend/demo.js");
const {WelcomeGuide} = await import("../frontend/guide.js");

test("Přechod v ukázce proběhne i při dvojkliku jen jednou a při zavření se zruší", async () => {
  const events = [];
  const progress = {...DemoProgress.data(), ...DemoProgress.methods, $emit:(_,busy)=>events.push(busy)};
  const done = new Promise(resolve => {
    progress.run(null, () => { events.push("krok"); resolve(); });
    progress.run(2, () => events.push("dvojklik"));
    assert.equal(progress.pending.message, "");
  });
  await done;
  assert.deepEqual(events,[true,false,"krok"]);
  for (const stage of ["upload",2,3,4]) {
    progress.run(stage, () => assert.fail("Přerušený krok nesmí pokračovat"));
    assert.ok(progress.pending.duration >= 1000 && progress.pending.duration <= 2000);
    assert.ok(progress.pending.message.length);
    progress.cancel();
    assert.equal(progress.pending,null);
  }
});

test("Ukázka a průvodce čekají se změnou kroku na konec přechodu", () => {
  const progress = {run(stage, advance) { this.stage = stage; this.finish = advance; }};
  const demo = {$refs:{progress},step:1};
  DemoProject.methods.go.call(demo,2);
  assert.equal(demo.step,1);
  assert.equal(progress.stage,2);
  DemoProject.methods.go.call(demo,4,true);
  assert.equal(progress.stage,null);
  const guide = {...WelcomeGuide.methods,$refs:{progress},index:6,history:[],focusLesson(){}};
  guide.go(7,2);
  assert.equal(guide.index,6);
  assert.equal(progress.stage,2);
  progress.finish();
  assert.equal(guide.index,7);
  guide.previous();
  assert.equal(progress.stage,null);
  assert.equal(guide.index,7);
  progress.finish();
  assert.equal(guide.index,6);
  assert.deepEqual(guide.history,[]);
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
