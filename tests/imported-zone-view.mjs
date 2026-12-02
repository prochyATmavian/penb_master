import assert from 'node:assert/strict';
import test from 'node:test';
import {importedZoneParts,importedZoneClipRange} from '../web/imported-zone-view.js';

const vertical=[[0,0,0],[1,0,0],[1,0,3],[0,0,3]],horizontal=[[0,0,3],[1,0,3],[1,1,3],[0,1,3]];
const part=(id,kind,vertices=vertical,extra={})=>({id,kind,vertices,faces:[[0,1,2],[0,2,3]],room_ids:['Z04'],...extra});
function fixture(){return {
  rooms:[{id:'Z04',story:0,elevation:0,height:3},{id:'Z06',story:0,elevation:0,height:3},
    {id:'Z13',story:1,elevation:3,height:3},{id:'P',story:2,elevation:6,height:2,thermal_role:'unconditioned'}],
  building:{parts:[part('obsolete-wall','partition')]},
  zoning:{gbxml_geometry:{openings:[{id:'D',kind:'door',space_ids:['Z04','Z06']}],
    display_parts:[part('Z04-Z06','partition',vertical,{room_ids:['Z04','Z06'],details:{user_partition:true}}),
      part('floor','floor',horizontal),part('ceiling','ceiling',horizontal),part('stairs','stair'),
      part('PS-door','door'),part('upper-door','door',vertical,{room_ids:['Z13']}),
      part('attic-floor','floor',horizontal,{room_ids:['P']})],
    exterior_parts:[part('roof','roof',horizontal),part('window','window'),
      part('D','door'),part('D-frame','frame',vertical,{details:{canonical_opening_id:'D',fusion_role:'exterior-detail'}}),
      part('D-detail-0','frame',vertical,{details:{canonical_opening_id:'D',fusion_role:'exterior-detail'}}),
      part('roof-liner','facade',horizontal,{details:{gbxml_reference_exterior:true}})]}}
};}
const ids=parts=>parts.map(({part})=>part.id).sort();

test('closed thermal overview and walkthrough share exact walls, floors, stairs and roofs',()=>{
  const doc=fixture(),before=JSON.stringify(doc),overview=importedZoneParts(doc,{roof:true}),walk=importedZoneParts(doc,{walk:true});
  assert(!ids(walk).includes('obsolete-wall'));
  assert.deepEqual(ids(walk),ids(overview).filter(id=>!['PS-door','upper-door','D','D-detail-0'].includes(id)));
  for(const id of ['Z04-Z06','stairs','attic-floor','ceiling','roof','window','D-frame']){
    assert.strictEqual(walk.find(x=>x.part.id===id).part,overview.find(x=>x.part.id===id).part);
  }
  assert.equal(JSON.stringify(doc),before,'viewing never changes source geometry/export');
});

test('roof switch removes only saved caps and attic cover, retains room connections',()=>{
  const doc=fixture(),open=ids(importedZoneParts(doc)),closed=ids(importedZoneParts(doc,{roof:true}));
  assert.deepEqual(closed.filter(id=>!open.includes(id)),['attic-floor','ceiling','roof','roof-liner']);
  assert(open.includes('Z04-Z06')&&open.includes('PS-door')&&open.includes('upper-door'));
});

test('canonical frame ownership follows selected room/storey instead of broad exterior owners',()=>{
  const doc=fixture();doc.rooms=doc.rooms.filter(r=>r.id==='Z13');
  assert.deepEqual(ids(importedZoneParts(doc,{roof:true})),['upper-door']);
  doc.rooms=[{id:'Z06',story:0,elevation:0,height:3}];
  assert.deepEqual(ids(importedZoneParts(doc,{walk:true})),['D-frame','Z04-Z06']);
});

function jointFixture(){
  const facade=(id,vertices,owners)=>part(id,'facade',vertices,{room_ids:owners,details:{gbxml_reference_exterior:true}});
  return {rooms:[{id:'hall',story:0,elevation:0,height:3},{id:'garage',story:0,elevation:0,height:5}],
    building_view:{reference_story:'0'},zoning:{gbxml_geometry:{openings:[],display_parts:[
      part('shared-wall','partition',[[0,0,3],[2,0,3],[2,0,5],[0,0,5]],{room_ids:['garage','upper']})],
      exterior_parts:[facade('central-front',[[0,-2,0],[0,.3,0],[0,.3,8],[0,-2,8]],['hall','upper']),
        facade('garage-front',[[0,.3,0],[0,3,0],[0,3,5],[0,.3,5]],['garage'])]}}};
}

test('storey cut retains the saved facade only inside the taller garage wall joint',()=>{
  const doc=jointFixture(),before=JSON.stringify(doc),entries=importedZoneParts(doc),context=entries.filter(e=>e.part.details?.cutaway_context);
  assert.equal(context.length,1);
  const patch=context[0];assert.equal(patch.part.id,'central-front');
  assert.deepEqual(patch.clipBounds,{low:3,high:5});
  assert.equal(patch.part.details.cutaway_contact_wall_id,'shared-wall');
  for(const [x,y,z] of patch.part.vertices){assert(Math.abs(x)<1e-8);assert(y>=-1e-8&&y<=.3+1e-8);assert(z>=3-1e-8&&z<=5+1e-8);}
  const original=entries.find(e=>e.part.id==='central-front'&&!e.part.details?.cutaway_context);
  assert.strictEqual(original.part,doc.zoning.gbxml_geometry.exterior_parts[0]);
  assert.deepEqual(importedZoneClipRange(original.owners,new Map(doc.rooms.map(r=>[r.id,r]))),{low:0,high:3},'the rest of the upper facade keeps its original cut');
  assert.equal(JSON.stringify(doc),before,'context never modifies physical meshes or export');
});

test('cutaway context requires an actual wall contact and adjoining physical facades',()=>{
  const doc=jointFixture();
  doc.zoning.gbxml_geometry.display_parts[0].vertices=doc.zoning.gbxml_geometry.display_parts[0].vertices.map(([x,y,z])=>[x+.01,y,z]);
  assert(!importedZoneParts(doc).some(e=>e.part.details?.cutaway_context),'a real 1cm gap is not disguised as a display fix');
  const disconnected=jointFixture();disconnected.zoning.gbxml_geometry.exterior_parts[1].vertices=disconnected.zoning.gbxml_geometry.exterior_parts[1].vertices.map(([x,y,z])=>[x,y+.01,z]);
  assert(!importedZoneParts(disconnected).some(e=>e.part.details?.cutaway_context));
  const unrelated=jointFixture();unrelated.zoning.gbxml_geometry.display_parts=[];
  assert(!importedZoneParts(unrelated).some(e=>e.part.details?.cutaway_context));
});

test('all-storey view and walking keep original meshes; repeated wall fragments do not duplicate a joint',()=>{
  const doc=jointFixture();doc.zoning.gbxml_geometry.display_parts.push({...doc.zoning.gbxml_geometry.display_parts[0],id:'second-fragment'});
  assert.equal(importedZoneParts(doc).filter(e=>e.part.details?.cutaway_context).length,1);
  assert(!importedZoneParts(doc,{walk:true}).some(e=>e.part.details?.cutaway_context));
  doc.building_view.reference_story='all';
  assert(!importedZoneParts(doc).some(e=>e.part.details?.cutaway_context));
});
