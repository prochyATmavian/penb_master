import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
const {sectionWallLinks,displayedSectionLink,wallSectionLinks,displayedWallLink,perimeterWallFeatures,preciseWallHighlight,sectionShapePath}=await import('data:text/javascript;base64,'+fs.readFileSync('web/drawing-link-display.js').toString('base64'));
const workspace={views:[{id:'p1',kind:'plan'},{id:'p3',kind:'plan'},{id:'s1',kind:'section'},{id:'s2',kind:'section'}],features:[{id:'wall1',view_id:'p1',kind:'wall'},{id:'wall3',view_id:'p3',kind:'wall'}],links:[{id:'a',plan_wall_id:'wall1',section_view_id:'s1',status:'inferred'},{id:'b',plan_wall_id:'wall3',section_view_id:'s1',status:'confirmed'},{id:'c',plan_wall_id:'wall3',section_view_id:'s2',status:'inferred'}]};
test('opening a section selects an actual saved wall without writing or confirming',()=>{
 const before=JSON.stringify(workspace),selected=displayedSectionLink(workspace,'s1','p1',null);
 assert.equal(selected.id,'a');assert.equal(selected.status,'inferred');assert.equal(JSON.stringify(workspace),before);
});
test('changing section synchronizes the actual plan when required',()=>{
 const selected=displayedSectionLink(workspace,'s2','p1',workspace.links[0]);
 assert.equal(selected.id,'c');assert.equal(workspace.features.find(f=>f.id===selected.plan_wall_id).view_id,'p3');
});
test('explicitly choosing an unlinked plan never leaves the previous wall highlighted',()=>{
 assert.equal(displayedSectionLink(workspace,'s2','p1',workspace.links[2],true),null);
 assert.deepEqual(sectionWallLinks(workspace,'s2','p1'),[]);
});
test('several associated floors remain available; highlight only the visible floor',()=>{
 assert.deepEqual(sectionWallLinks(workspace,'s1').map(l=>l.id),['a','b']);
 assert.deepEqual(sectionWallLinks(workspace,'s1','p3').map(l=>l.plan_wall_id),['wall3']);
 assert.equal(displayedSectionLink(workspace,'s1','p3',workspace.links[1]).id,'b');
});
test('rejected or invalid correspondences never become apparent links',()=>{
 const w=structuredClone(workspace);w.links[0].status='rejected';w.links.push({id:'bad',plan_wall_id:'missing',section_view_id:'s1'});
 assert.deepEqual(sectionWallLinks(w,'s1').map(l=>l.id),['b']);assert.deepEqual(sectionWallLinks(w,'p1'),[]);
});
test('Pozlovice: both sections open existing mappings and preserve the unconfirmed state',()=>{
 const d=JSON.parse(fs.readFileSync('artifacts/section-wall-display-2026-10-29/project-before.json','utf8')),w=d.reconstruction.drawing_workspace,before=JSON.stringify(w);
 for(const id of ['p8-L','p8-T']){
  const links=sectionWallLinks(w,id);assert.equal(links.length,id==='p8-L'?2:4);
  const selected=displayedSectionLink(w,id,w.features.find(f=>f.id===links[0].plan_wall_id).view_id,null);
  assert.equal(selected.id,links[0].id);assert.equal(selected.status,'inferred');
 }
 assert.equal(JSON.stringify(w),before);
});

test('clicking the wall finds its section regardless of the previously displayed section',()=>{
 assert.equal(displayedWallLink(workspace,'wall1','c').section_view_id,'s1');
 assert.equal(displayedWallLink(workspace,'wall3','c').section_view_id,'s2');
 assert.equal(wallSectionLinks(workspace,'wall3').length,2);
 assert.equal(displayedWallLink(workspace,'unmapped','a'),null);
});
test('perimeter view shows only exact exterior parts without rewriting original features',()=>{
 const before=JSON.stringify(workspace),parts={p1:[{feature_id:'wall1',parts:[[[1,2],[3,2]],[[5,2],[7,2]]]}]},features=perimeterWallFeatures(workspace,'p1',parts);
 assert.equal(features.length,1);assert.equal(features[0].id,'wall1');assert.equal(features[0].display_parts.length,2);
 assert.equal(perimeterWallFeatures(workspace,'p3',parts).length,0);assert.equal(JSON.stringify(workspace),before);
});
test('precise section highlighting never substitutes a bounding-box side or stale region',()=>{
 const ws=structuredClone(workspace);ws.views.find(v=>v.id==='s1').asset_id='pdf';ws.source_hashes={pdf:'a'.repeat(64)};
 const l={...ws.links[0],section_side:'right'};assert.equal(preciseWallHighlight(ws,l),null);
 l.section_highlight={plan_wall_id:'wall1',section_view_id:'s1',source_sha256:'a'.repeat(64),shapes:[{points:[[1,1],[4,1],[4,8],[1,8]],closed:true,holes:[]}]};
 assert.ok(preciseWallHighlight(ws,l));assert.equal(preciseWallHighlight(ws,l,'wall3','s1'),null);assert.equal(preciseWallHighlight(ws,l,'wall1','s2'),null);
 l.section_highlight.source_sha256='b'.repeat(64);assert.equal(preciseWallHighlight(ws,l),null);
});
test('a wall face preserves aperture rings for even-odd SVG filling',()=>{
 const shape={points:[[0,0],[10,0],[10,10],[0,10]],holes:[[[2,2],[3,2],[3,4],[2,4]]]};
 assert.equal((sectionShapePath(shape).match(/M/g)||[]).length,2);
 assert.equal((sectionShapePath(shape).match(/ Z/g)||[]).length,2);
});

test('a section through the old hall does not pretend to identify a different new-stage run',()=>{
 const w=structuredClone(workspace);w.features[0].points=[[0,0],[100,0]];w.links[0].plan_segments=[[[0,0],[60,0]]];
 assert.equal(displayedWallLink(w,'wall1',null,[20,0]).id,'a');
 assert.equal(displayedWallLink(w,'wall1',null,[90,0]),null);
 assert.equal(displayedWallLink(w,'wall1').id,'a');
});

test('wall-first components generate executable Vue render functions',async()=>{
 const {compile}=await import('@vue/compiler-dom');
 for(const file of ['web/drawing-workspace.js','web/intake-flow.js','web/source-workspace.js']){
  const source=fs.readFileSync(file,'utf8');
  for(const match of source.matchAll(/template:\s*`((?:\\.|[^`])*)`/gs)){
   const template=new Function('return `'+match[1]+'`')();
   const {code}=compile(template);
   assert.doesNotThrow(()=>new Function('Vue',code),file+' must compile to valid JavaScript, including HTML entity decoding');
  }
 }
});
