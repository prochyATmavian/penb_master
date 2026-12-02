import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {compile} from '@vue/compiler-dom';
import {ref,computed,watch,nextTick,reactive} from 'vue';
const {photoRectangle,photoTarget,targetPhotos}=await import('data:text/javascript;base64,'+fs.readFileSync('web/photo-evidence-display.js').toString('base64'));
const helpers=await import('data:text/javascript;base64,'+fs.readFileSync('web/photo-evidence-display.js').toString('base64'));

function photoEditorFixture(){
 const region=[[.1,.1],[.4,.1],[.4,.6],[.1,.6]];
 const annotation=(id,asset_id,part_id,extra={})=>({id,asset_id,part_id,part_ids:[part_id],target_ids:[],label:'',target_label:id,region:structuredClone(region),note:'',depicted_state:'existing',origin:'manual',current:true,issues:[],model_point:null,...extra});
 let backend={revision:1,evidence_sha256:'initial',photos:[{id:'front'},{id:'side'},{id:'unassigned'}],targets:['wall','w1','w2'].map(id=>({id,label:id,part_ids:[id],context:'Synthetic room'})),annotations:[annotation('whole-front','front','wall',{region:[],target_ids:['wall','w1'],part_ids:['wall','w1']}),annotation('side-window-1','side','w1'),annotation('side-window-2','side','w2')]};
 const posts=[];const props=reactive({doc:{id:'synthetic',revision:1},busy:false,dirty:false});
 const fetch=async(url,options={})=>{
  if(options.method==='POST'){
   const body=JSON.parse(options.body);posts.push(body);assert.equal(body.revision,backend.revision);assert.equal(body.evidence_sha256,backend.evidence_sha256);
   const a=body.annotation,id=a.id||'new-saved';backend.annotations=backend.annotations.filter(x=>x.id!==id);
   backend.annotations.push(annotation(id,a.asset_id,a.part_id,{...a,id,part_ids:[a.part_id]}));backend.revision++;backend.evidence_sha256='saved-'+backend.revision;
   return {ok:true,json:async()=>({id:'synthetic',revision:backend.revision})};
  }
  return {ok:true,json:async()=>structuredClone(backend)};
 };
 const source=fs.readFileSync('web/photo-evidence.js','utf8').replace(/^import[^\n]+\n/gm,'').replace('export const PhotoEvidence=','const PhotoEvidence=');
 const dependencies={ref,computed,watch,nextTick,IntakeModel:{},...helpers,fetch};
 const component=new Function(...Object.keys(dependencies),source+';return PhotoEvidence;')(...Object.values(dependencies));
 const editor=()=>component.setup(props,{emit:(event,doc)=>{if(event==='saved')props.doc=doc;}});
 return {editor,posts,backend,region};
}

test('whole-photo links and saved polygons remain visible without inventing a source outline',()=>{
 const full={region:[]},polygon={region:[[.1,.2],[.8,.2],[.8,.9]]},before=JSON.stringify([full,polygon]);
 assert.deepEqual(helpers.photoRegion(full),[[0,0],[1,0],[1,1],[0,1]]);
 assert.deepEqual(helpers.photoRegion(polygon),polygon.region);
 const annotations=[{asset_id:'p',part_ids:['wall','w1']},{asset_id:'p',part_ids:['w1','w2']},{asset_id:'p',part_ids:['old'],archived:true},{asset_id:'p',part_ids:['stale'],current:false},{asset_id:'other',part_ids:['other']}];
 assert.deepEqual(helpers.photoAssignedParts(annotations,'p'),['wall','w1','w2']);
 assert.equal(JSON.stringify([full,polygon]),before);
});

test('reopening photographs restores all saved model highlights and keeps source polygons',async()=>{
 const f=photoEditorFixture(),vm=f.editor();await vm.load();
 assert.equal(vm.overview.value,true);assert.deepEqual(vm.highlightIds.value,['wall','w1']);assert.equal(vm.own.value[0].region.length,0);
 vm.selectPhoto('side');assert.deepEqual(vm.highlightIds.value,['w1','w2']);
 vm.openAnnotation(vm.own.value[0]);assert.deepEqual(vm.highlightIds.value,['w1']);assert.deepEqual(vm.activeRegion.value,f.region);
 vm.selectPhoto('front');assert.deepEqual(vm.highlightIds.value,['wall','w1']);
 vm.selectPhoto('side');assert.deepEqual(vm.highlightIds.value,['w1','w2']);assert.deepEqual(vm.own.value[0].region,f.region);
 vm.newMark();assert.deepEqual(vm.highlightIds.value,[]);assert.equal(vm.own.value.length,2);
 vm.selectPhoto('unassigned');assert.deepEqual(vm.highlightIds.value,[]);
 assert.equal(f.posts.length,0);
});

test('save retains the stored annotation selection, repeated save updates it, and reload restores it',async()=>{
 const f=photoEditorFixture(),vm=f.editor();await vm.load();
 vm.chooseTarget({part_id:'w1'});vm.draft.value.region=structuredClone(f.region);await vm.save();
 assert.equal(vm.error.value,'');assert.equal(vm.draft.value.id,'new-saved');assert.deepEqual(vm.highlightIds.value,['w1']);assert.deepEqual(vm.activeRegion.value,f.region);
 await vm.save();assert.equal(vm.error.value,'');assert.equal(f.posts[1].annotation.id,'new-saved');
 assert.equal(f.backend.annotations.filter(a=>a.id==='new-saved').length,1);
 const reopened=f.editor();await reopened.load();assert.deepEqual(reopened.highlightIds.value,['wall','w1']);
 const stored=reopened.own.value.find(a=>a.id==='new-saved');assert.deepEqual(stored.region,f.region);reopened.openAnnotation(stored);assert.deepEqual(reopened.activeRegion.value,f.region);
});

test('overview refreshes safely while an edited annotation keeps its stale guard and unsaved text',async()=>{
 const f=photoEditorFixture(),vm=f.editor();await vm.load();
 f.backend.revision=2;f.backend.evidence_sha256='external-2';await vm.load();assert.equal(vm.stale.value,false);
 vm.openAnnotation(vm.own.value[0]);vm.draft.value.note='unsaved manual text';
 f.backend.revision=3;f.backend.evidence_sha256='external-3';await vm.load();
 assert.equal(vm.stale.value,true);assert.equal(vm.draft.value.note,'unsaved manual text');assert.equal(f.posts.length,0);
});
test('clicking a photo-derived frame selects its real opening without inventing a mesh point',async()=>{
 const {photoModelHit}=await import('data:text/javascript;base64,'+fs.readFileSync('web/photo-evidence-display.js').toString('base64'));
 const parts=[{id:'window',kind:'window'},{id:'frame',kind:'frame',details:{visual_only:true,host_opening_id:'window'}}],point=[1,-.04,2];
 assert.deepEqual(photoModelHit(parts,'frame',point),{part_id:'window',point:null});
 assert.deepEqual(photoModelHit(parts,'window',point),{part_id:'window',point});
 assert.deepEqual(photoModelHit(parts,'other',point),{part_id:'other',point});
 parts[1].details.host_opening_id='missing';assert.deepEqual(photoModelHit(parts,'frame',point),{part_id:'frame',point});
});
test('photograph selection stays normalized, clamps bounds and supports reverse dragging',()=>{
 assert.deepEqual(photoRectangle([.8,.7],[.1,.2]),[[.1,.2],[.8,.2],[.8,.7],[.1,.7]]);
 assert.deepEqual(photoRectangle([-.3,.1],[1.2,.8]),[[0,.1],[1,.1],[1,.8],[0,.8]]);
 assert.deepEqual(photoRectangle([.2,.2],[.201,.8]),[]);
});
test('a mesh piece selects its complete logical opening, without rewriting geometry',()=>{
 const targets=[{id:'w1',part_ids:['w1','w2'],kind:'window'}],before=JSON.stringify(targets);
 assert.equal(photoTarget(targets,'w2').id,'w1');assert.equal(photoTarget(targets,'not-present'),null);assert.equal(JSON.stringify(targets),before);
});
test('reverse lookup includes all photographs of a target but excludes archived links',()=>{
 const a=[{asset_id:'p1',part_ids:['w1'],archived:false},{asset_id:'p2',part_ids:['w2'],archived:false},{asset_id:'p3',part_ids:['w1'],archived:true},{asset_id:'p4',part_ids:['door'],archived:false}];
 assert.deepEqual([...targetPhotos(a,['w1','w2'])],['p1','p2']);
});
test('photo upload, 3D picker and intake templates compile to executable JavaScript',()=>{
 for(const file of ['web/photo-evidence.js','web/intake-model.js','web/intake-flow.js']){
  const source=fs.readFileSync(file,'utf8');for(const match of source.matchAll(/template:\s*`((?:\\.|[^`])*)`/gs)){
   const template=new Function('return `'+match[1]+'`')();assert.doesNotThrow(()=>new Function('Vue',compile(template).code),file);
  }
 }
});

test('an entire concave building silhouette is a valid independent polygon',async()=>{
 const {photoPolygon}=await import('data:text/javascript;base64,'+fs.readFileSync('web/photo-evidence-display.js').toString('base64'));
 const outline=[[.1,.9],[.1,.3],[.3,.3],[.45,.1],[.65,.3],[.9,.3],[.9,.9]],before=JSON.stringify(outline);
 assert.deepEqual(photoPolygon(outline),outline);assert.equal(JSON.stringify(outline),before);
 assert.deepEqual(photoPolygon([...outline,outline[0]]),outline);
});
test('crossing or degenerate facade outlines must be corrected before saving',async()=>{
 const {photoPolygon}=await import('data:text/javascript;base64,'+fs.readFileSync('web/photo-evidence-display.js').toString('base64'));
 for(const points of [[[0,0],[1,1],[1,0],[0,1]],[[0,0],[1,0]],[[0,0],[0,0],[1,1]],[[0,0],[1,0],[1.1,1]],[[.1,.1],[.1,.2],[.1,.3]]])assert.throws(()=>photoPolygon(points));
});
