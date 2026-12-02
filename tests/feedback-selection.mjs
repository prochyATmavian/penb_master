import assert from 'node:assert/strict';
import test from 'node:test';
import {feedbackParts,toggleFeedbackPart,removeFeedbackPart} from '../web/feedback-selection.js';

const wall={part_id:'wall',part_name:'Příčka Z10/Z11',center:[1,2,4],room_id:'Z10',view:{position:[4,2,0]}};
const door={part_id:'door',part_name:'Dveře Z10/Z11',center:[5,4,3],room_id:'Z11',view:{position:[5,6,3]}};

test('one shared selection retains each exact part and its clicked point',()=>{
  const before=JSON.stringify([wall,door]);
  const first=toggleFeedbackPart(null,wall),both=toggleFeedbackPart(first,door);
  assert.deepEqual(feedbackParts(both).map(p=>p.part_id),['wall','door']);
  assert.deepEqual(both.center,[3,3,3.5]);assert.deepEqual(both.view,door.view);
  assert.deepEqual(feedbackParts(both).map(p=>p.center),[[1,2,4],[5,4,3]]);
  assert.deepEqual(feedbackParts(first).map(p=>p.part_id),['wall']);
  assert.equal(JSON.stringify([wall,door]),before);
});

test('clicking an existing item toggles it off, removing the final item clears all',()=>{
  const both=toggleFeedbackPart(toggleFeedbackPart(null,wall),door);
  const single=toggleFeedbackPart(both,wall);
  assert.deepEqual(feedbackParts(single).map(p=>p.part_id),['door']);
  assert.deepEqual(single.center,door.center);
  assert.equal(removeFeedbackPart(single,'door'),null);
  assert.equal(toggleFeedbackPart(single,door),null);
});

test('previous single-part annotations remain selectable and can be extended',()=>{
  assert.deepEqual(feedbackParts(null),[]);
  const combined=toggleFeedbackPart(wall,door);
  assert.deepEqual(feedbackParts(combined).map(p=>p.part_id),['wall','door']);
  assert.deepEqual(feedbackParts(removeFeedbackPart(combined,'door'))[0].center,wall.center);
});
