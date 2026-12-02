import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {compile} from '@vue/compiler-dom';
import {ref,computed,watch,nextTick,reactive} from 'vue';
const helpers=await import('data:text/javascript;base64,'+fs.readFileSync('web/extraction-display.js').toString('base64'));

test('excluded sports wing remains in the archive and is not a missing input',()=>{
 const excluded={id:'gym',status:'missing',disposition:'exclude',category:'geometry'};
 const school={id:'school',status:'missing',disposition:'defer',category:'geometry'};
 assert.equal(helpers.extractionState(excluded),'excluded');
 assert.deepEqual(helpers.extractionCounts([excluded,school]),{known:0,todo:1,conflict:0});
 assert.deepEqual(helpers.extractionFacts([excluded,school],'todo').map(f=>f.id),['school']);
 assert.deepEqual(helpers.extractionFacts([excluded,school],'all').map(f=>f.id),['gym','school']);
});

test('known-but-unapplied facts remain known, unknown absence stays missing, stale evidence requires checking',()=>{
 const facts=[{status:'documented',transfer_status:'documented_unapplied',category:'constructions',value:3},{status:'documented',transfer_status:'stale'}, {status:'missing',value:null}, {status:'conflict'}, {status:'estimated',value:1.8}];
 assert.deepEqual(helpers.extractionCounts(facts),{known:1,todo:3,conflict:1});
 assert.equal(helpers.extractionFacts(facts,'known','constructions').length,1);
 assert.equal(helpers.extractionFacts(facts,'todo').length,3);
 assert.equal(helpers.extractionValue({value:false}),'Ne');
 assert.equal(helpers.extractionValue({value:null}),'V podkladech nedoloženo');
});

test('opening a row immediately shows its exact original page and cannot write model or approvals',async()=>{
 const facts=[{id:'wall',label:'Skladba stěny',category:'constructions',subject:'Fasáda školy',status:'missing',value:null,source_refs:[{asset_id:'original',page:2,locator:'Popis obvodového pláště'}],next_action:'Získat skladbu.'}];
 const calls=[],props=reactive({doc:{id:'synthetic',revision:1,evidence:[{id:'original',filename:'Original.pdf'}]}});
 const fetch=async(url,options)=>{calls.push({url,options});return {ok:true,json:async()=>({facts})};};
 const text=fs.readFileSync('web/extraction-overview.js','utf8').replace(/^import[^\n]+\n/gm,'').replace('export const ExtractionOverview=','const ExtractionOverview=');
 const dependencies={ref,computed,watch,nextTick,fetch,PenbInputCoverage:{},...helpers};
 const component=new Function(...Object.keys(dependencies),text+';return ExtractionOverview;')(...Object.values(dependencies));
 const vm=component.setup(props);await vm.load();
 assert.equal(vm.visibleRows.value[0].id,'wall');await vm.open(facts[0]);
 assert.equal(vm.selected.value.id,'wall');assert.equal(vm.source.value.page,2);
 assert.equal(vm.preview(vm.source.value),'/api/projects/synthetic/assets/original/preview?page=2');
 assert.equal(vm.original(vm.source.value),'/api/projects/synthetic/assets/original#page=2');
 assert.equal(vm.sourceName(vm.source.value),'Original.pdf');
 await vm.openRequirement({id:'opaque.walls',label:'U stěn',status:'partial',parts:['Obvodové stěny školy'],values:[],fact_ids:['wall'],context_fact_ids:[],source_refs:facts[0].source_refs,next_action:'Doložit U.'});
 assert.equal(vm.selected.value.subject,'Obvodové stěny školy');assert.equal(vm.selected.value.related_facts[0].id,'wall');assert.equal(vm.source.value.page,2);
 await vm.openRequirement({id:'heating.sources',label:'Kotelna',status:'partial',parts:['Kotelna pod sportem'],values:[],fact_ids:[],context_fact_ids:[],source_refs:[...facts[0].source_refs,{...facts[0].source_refs[0],locator:'Druhý odstavec na téže straně'}]});
 assert.equal(vm.selected.value.source_refs.length,1);assert.ok(vm.source.value.locator.includes('Druhý odstavec'));assert.equal(facts[0].source_refs[0].locator,'Popis obvodového pláště');
 assert.ok(calls.every(c=>c.options===undefined));
 const errors=[];compile(component.template,{onError:e=>errors.push(e)});assert.deepEqual(errors,[]);
});
