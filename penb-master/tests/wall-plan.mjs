import assert from "node:assert/strict";
import test from "node:test";
import { wallPlan, formatArea } from "../frontend/wall-plan.js";

const rectangle = {
  polygon: [[0,0],[6,0],[6,7],[0,7]], height: 2.7,
  openings: [{id:"O1",kind:"window",wall:0,offset:1,width:1.2,height:1.5,sill:0.9}],
};

test("Změna stěny přesune otvor v půdorysu i odečet v tabulce", () => {
  const room = structuredClone(rectangle);
  const a = wallPlan(room);
  assert.equal(formatArea(a.walls[0].net),"14,40");
  assert.equal(formatArea(a.walls[1].net),"18,90");
  assert.equal(a.slots[0].y1,a.slots[0].y2);
  room.openings[0].wall = 1;
  const b = wallPlan(room);
  assert.equal(formatArea(b.walls[0].net),"16,20");
  assert.equal(formatArea(b.walls[1].net),"17,10");
  assert.equal(b.slots[0].x1,b.slots[0].x2);
  assert.equal(b.labels.length,4);
});

test("Pořadí vrcholů, posun souřadnic a vnitřní otvor zachovají měřítko", () => {
  const plan = wallPlan({...rectangle, polygon:[[20,10],[20,17],[26,17],[26,10]],
    holes:[[[21,11],[22,11],[22,12],[21,12]]]});
  assert.equal(plan.outline.split("M").length,3);
  assert.equal(formatArea(plan.walls[0].net),"17,10");
  assert.ok(plan.labels[0].x < plan.slots[0].x1);
});

test("Při neúplném zadání se nezobrazí zavádějící rozměry", () => {
  assert.equal(wallPlan({...rectangle,polygon:[[0,0],[1,1],[2,2]]}),null);
  assert.equal(wallPlan({...rectangle,polygon:[[0,0],[6,null],[6,7]]}),null);
  const room = structuredClone(rectangle);
  room.openings[0].offset=5.1;
  const plan = wallPlan(room);
  assert.equal(plan.walls[0].invalid,true);
  assert.deepEqual(plan.slots,[]);
});
