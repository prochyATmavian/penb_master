import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {compile} from '@vue/compiler-dom';
import {ref,computed,watch,reactive,nextTick} from 'vue';
const source=fs.readFileSync('web/penb-input-coverage.js','utf8').replace(/^import[^\n]+\n/gm,'').replace('export const PenbInputCoverage=','const PenbInputCoverage=');
const component=new Function('ref','computed','watch','nextTick',source+';return PenbInputCoverage;')(ref,computed,watch,nextTick);

test('confirmed assessment scope is visible without treating a conflict as confirmed',()=>{
 const scope={id:'identity.scope',status:'documented',values:[{display:'Pouze škola. Tělocvična mimo PENB.'}]};
 const props=reactive({coverage:{rows:[scope]}});
 const vm=component.setup(props,{emit:()=>{}});
 assert.equal(vm.assessmentScope.value,'Pouze škola. Tělocvična mimo PENB.');
 props.coverage.rows[0].status='conflict';assert.equal(vm.assessmentScope.value,'');
});

test('requirements separate building gaps, model work and specialist choices while preserving locations',async()=>{
 const row=(id,stage,status,part)=>({id,stage,status,parts:[part],group:'heating',label:id,next_action:'Doplnit podklad'});
 const props=reactive({coverage:{rows:[row('boiler','building','partial','Kotelna pod tělocvičnou'),row('area','model','missing','Celý areál'),row('climate','specialist','missing','Praha 4'),row('address','building','documented','Celý areál'),row('conditional','building','conditional','Kotelna')],stages:{building:'Budova',model:'Model',specialist:'Zpracovatel'},stage_counts:{building:2,model:1,specialist:1}}});
 const vm=component.setup(props,{emit:()=>{}});vm.stage.value='building';
 assert.deepEqual(vm.rows.value.map(r=>r.id),['boiler','conditional']);
 vm.query.value='tělocvičnou';assert.deepEqual(vm.rows.value.map(r=>r.id),['boiler']);
 vm.query.value='';vm.stage.value='model';assert.deepEqual(vm.rows.value.map(r=>r.id),['area']);
 vm.stage.value='known';assert.deepEqual(vm.rows.value.map(r=>r.id),['address']);
 vm.stage.value='all';vm.limit.value=16;vm.query.value='areál';await nextTick();assert.equal(vm.limit.value,8);
 assert.equal(vm.rows.value.length,2);
 const errors=[];compile(component.template,{onError:e=>errors.push(e)});assert.deepEqual(errors,[]);
});

test('one human task opens a concrete checklist and routes to existing collection screens',async()=>{
 const a={id:'dimensions',actor:'user',title:'Doplňte chybějící rozměry',summary:'Jeden výkres nebo zaměření.',output:'Označený náčrt.',parts:['Škola a sport'],complete:false,requirement_ids:['geometry.levels','geometry.openings'],steps:[{requirement_id:'geometry.levels',title:'Výšky budovy',instruction:'Výška podlaží.',parts:['Škola']},{requirement_id:'geometry.openings',title:'Okna a dveře',instruction:'Výška otvoru a parapet.',parts:['Sport']}]};
 const rows=a.steps.map(s=>({id:s.requirement_id,label:s.title,parts:s.parts,stage:'building',status:'missing',group:'geometry',next_action:s.instruction}));
 const props=reactive({coverage:{project_id:'synthetic',rows,action_plan:{actors:{user:'Vaše úkoly',model:'RE:BUILD',specialist:'Specialista'},counts:{user:1,model:0,specialist:0},actions:[a]}}});
 const events=[],vm=component.setup(props,{emit:(...args)=>events.push(args)});
 assert.equal(vm.actions.value.length,1);await vm.openAction(a);
 assert.equal(vm.selectedAction.value.steps.length,2);assert.equal(vm.selectedAction.value.steps[1].parts[0],'Sport');
 vm.navigate('photos');assert.equal(vm.selectedAction.value,undefined);assert.deepEqual(events.pop(),['navigate','photos']);
 await vm.openAction(a);vm.inspect('geometry.levels');assert.equal(vm.selectedAction.value,undefined);assert.equal(events.pop()[1].id,'geometry.levels');
 props.coverage.action_plan.actions[0].complete=true;assert.equal(vm.actions.value.length,0);
});
