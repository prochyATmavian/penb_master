import assert from "node:assert/strict";
import test from "node:test";
import {transcript} from "../frontend/voice.js";

globalThis.window = {addEventListener() {}};
const {makeRing} = await import("../frontend/pilot.js");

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

test("Kroužky fungují v obou směrech a při kliknutí do zmenšeného náhledu", () => {
  const p = {x:23,y:47}, q = {x:103,y:167};
  assert.deepEqual(makeRing(p,q,2),{x:63,y:107,rx:40,ry:60});
  assert.deepEqual(makeRing(q,p,2),makeRing(p,q,2));
  assert.deepEqual(makeRing(p,p,2),{x:23,y:47,rx:40,ry:40});
});
