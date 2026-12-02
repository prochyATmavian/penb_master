import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {compile} from '@vue/compiler-dom';
import {ref,computed,watch,nextTick,reactive,effectScope} from 'vue';
import * as photoDisplay from '../web/photo-evidence-display.js';
import {IntakeRegions,regionRectangle} from '../web/intake-regions.js';
import {IntakeEquipment,equipmentReady,equipmentForSave,equipmentFields,equipmentUnknownNumber,equipmentIssues} from '../web/intake-equipment.js';

function component(path,name,dependencies={}){
 const source=fs.readFileSync(path,'utf8').replace(/^import[^\n]+\n/gm,'').replace('export const '+name+'=','const '+name+'=');
 return new Function('ref','computed','watch','nextTick',...Object.keys(dependencies),source+';return '+name+';')(ref,computed,watch,nextTick,...Object.values(dependencies));
}
const Form=component('web/penb-intake-form.js','PenbIntakeForm');
const Location=component('web/intake-location.js','IntakeLocation');
const Questions=component('web/intake-questions.js','IntakeQuestions',{IntakeRegions,IntakeEquipment,equipmentReady,equipmentForSave,equipmentFields,equipmentUnknownNumber,equipmentIssues,IntakeLocation:Location});
const Technologies=component('web/intake-technologies.js','IntakeTechnologies');
const PhotoEvidence=component('web/photo-evidence.js','PhotoEvidence',{IntakeModel:{},...photoDisplay});
const flowComponents=Object.fromEntries(['DrawingWorkspace','DataCollection','AssignmentContext','IntakeModel','PhotoEvidence','ExtractionOverview','PenbIntakeForm','IntakeQuestions','IntakeLocation','IntakeTechnologies','SiteContext'].map(k=>[k,{}]));
const Flow=component('web/intake-flow.js','SourceIntakeFlow',{...flowComponents,isChatPanel:()=>false,chatPanelRequest:()=>{throw Error('Unexpected panel request');}});
const Workspace=component('web/source-workspace.js','SourceWorkspace',Object.fromEntries(['SourceIntakeFlow','ScanThermal','ScanAssembly','ReconstructionReview','RoomAlignment','ScanRepair','BuildingCompletion','DrawingLinks'].map(k=>[k,{}])));
function appComponent(){
 const source=fs.readFileSync('web/app.js','utf8');let app;
 const dependencies=Object.fromEntries([...source.matchAll(/^import\s*\{([^}]+)\}\s*from[^\n]+\n/gm)].flatMap(m=>m[1].split(',').map(name=>[name.trim(),{}])));
 Object.assign(dependencies,{ref,computed,watch,nextTick,onMounted:()=>{},onBeforeUnmount:()=>{},zoneColors:()=>({}),selectFloorView:(rooms,baseRooms)=>({rooms,baseRooms,labels:{}}),createApp:definition=>{app=definition;return{mount:()=>{}};}});
 new Function(...Object.keys(dependencies),source.replace(/^import[^\n]+\n/gm,''))(...Object.values(dependencies));return app;
}
const App=appComponent();

for(const rejectMessage of [false,true])test('MCP panel hands a click to the owning chat once: '+rejectMessage,async()=>{
 const calls=[],responses=[],handlers=[];const elements=Object.fromEntries(['workspace','status','error','test-chat'].map(id=>[id,{style:{},addEventListener:()=>{}}]));
 const frame=elements.workspace;frame.contentWindow={postMessage:message=>responses.push(message)};frame.getAttribute=name=>frame[name];
 const parent={postMessage:message=>{
  calls.push(message);if(message.id===undefined)return;
  let result={},error;
  if(message.method==='ui/initialize')result={hostCapabilities:{message:{text:{}}}};
  if(message.method==='tools/call')result={structuredContent:message.params.name==='prepare_intake_chat_run'?{job:{id:'queued-job',claim_token:'claim',status:'queued',execution:'chat'},prompt:'Explicit UI request'}:{job:{status:'failed'}}};
  if(message.method==='ui/message'&&rejectMessage)error={message:'Host refused the message'};
  queueMicrotask(()=>handlers[0]({source:parent,data:{jsonrpc:'2.0',id:message.id,result,error}}));
 }};
 const window={parent,addEventListener:(name,handler)=>handlers.push(handler)};
 vm.runInNewContext(fs.readFileSync('integrations/ui/intake-panel.js','utf8'),{window,document:{getElementById:id=>elements[id]},URL,REBUILD_ORIGIN:'http://127.0.0.1:8765',setTimeout,clearTimeout,Map,Promise,Error,Number});
 await new Promise(r=>setImmediate(r));
 await handlers[0]({source:parent,data:{method:'ui/notifications/tool-result',params:{structuredContent:{project_id:'synthetic'}}}});
 assert.equal(new URL(frame.src).searchParams.get('project'),'synthetic');
 const request={source:frame.contentWindow,origin:'http://127.0.0.1:8765',data:{type:'rebuild:chat-request',id:'one-click',action:'start',args:{project_id:'synthetic',expected_revision:1,stage:'analysis'}}};
 await handlers[0]({...request,origin:'https://untrusted.example'});assert.equal(calls.filter(c=>c.method==='tools/call').length,0);
 await Promise.all([handlers[0](request),handlers[0](request)]);
 assert.equal(calls.filter(c=>c.method==='tools/call'&&c.params.name==='prepare_intake_chat_run').length,1);
 const messages=calls.filter(c=>c.method==='ui/message');assert.equal(messages.length,1);assert.equal(messages[0].params._meta['openai/message'].target,'active');assert.equal(messages[0].params._meta['openai/message'].send,true);
 assert.equal(responses.length,2);
 if(rejectMessage){assert.match(responses[0].error,/Host refused/);assert.equal(calls.filter(c=>c.method==='tools/call'&&c.params.arguments.action==='delivery_failed').length,1);}
 else{assert.equal(responses[0].result.id,'queued-job');assert.equal(responses[0].result.status,'queued');}
});

test('complete intake form and reordered workflow compile as Vue templates',()=>{
 for(const c of [App,Workspace,Form,Flow,Questions,Location,PhotoEvidence,...Object.values(Questions.components)]){const errors=[];compile(c.template,{onError:e=>errors.push(e)});assert.deepEqual(errors,[]);}
});

test('photo selection saves automatically and stays open while the new project revision loads',async()=>{
 const old=global.fetch,scope=effectScope();
 const props=reactive({doc:{...project(),building:{parts:[{id:'window'}]}},jobs:[],initialStep:'actual',actual:true});
 const photos=[{id:'first',actual_state:true},{id:'second',actual_state:true}];
 const makeTarget=(id,kind)=>({id,part_ids:[id],label:id,context:'Synthetic facade',kind});
 const targets=[makeTarget('window','window'),makeTarget('wall','facade')];
 const evidence={project_id:'synthetic',revision:1,evidence_sha256:'hash-1',photos,targets,annotations:[]};
 let finishIntakeLoad,reads=0;
 const writes=[];
 global.fetch=async(url,options)=>{
  if(url.endsWith('/intake-flow')){
   if(props.doc.revision>1)await new Promise(resolve=>{finishIntakeLoad=resolve;});
   return {ok:true,json:async()=>({...sourceState(),revision:props.doc.revision,has_model:true})};
  }
  if(!options?.method){reads++;return {ok:true,json:async()=>structuredClone(evidence)};}
  assert.match(url,/with_state=true$/);
  const body=JSON.parse(options.body);
  writes.push(body);
  assert.equal(body.revision,evidence.revision);
  const annotation={...body.annotation,id:body.annotation.id||'mark-'+writes.length,current:true,issues:[],part_ids:[body.annotation.part_id],target_ids:[body.annotation.part_id]};
  evidence.annotations=[...evidence.annotations.filter(a=>a.id!==annotation.id),annotation];
  evidence.revision++;
  return {ok:true,json:async()=>({document:{...props.doc,revision:evidence.revision},state:structuredClone(evidence)})};
 };
 try{
  const flow=scope.run(()=>Flow.setup(props,{emit:()=>{}}));
  const view=scope.run(()=>PhotoEvidence.setup(props,{emit:(name,value)=>{if(name==='saved')props.doc=value;}}));
  await new Promise(r=>setImmediate(r));
  view.selectPhoto('second');
  await view.chooseTarget({part_id:'window',point:[1,2,3]});
  await nextTick();
  assert.equal(view.photoId.value,'second');
  assert.equal(view.draft.value.id,'mark-1');
  assert.equal(view.own.value[0].part_id,'window');
  assert.equal(flow.phase.value,3);
  assert.equal(flow.canOpenActual.value,true);
  await view.changeDiscrepancy('absent');
  assert.equal(writes[1].annotation.id,'mark-1');
  assert.equal(writes[1].annotation.absent_in_reality,true);
  assert.equal(view.photoId.value,'second');
  await view.chooseTarget({part_id:'wall'});
  assert.equal(view.own.value.length,2);
  assert.equal(view.photoId.value,'second');
  assert.equal(reads,1);
  finishIntakeLoad();
 }finally{scope.stop();global.fetch=old;}
});

test('all requirements stay visible, including unreviewed branches and exact missing values',async()=>{
 const old=global.fetch;global.fetch=async()=>({ok:true,json:async()=>({rows:[],inventory:[],phases:[]})});
 try{
  const props=reactive({doc:{id:'synthetic',revision:1,evidence:[]},section:undefined});const vm=Form.setup(props,{emit:()=>{}});await nextTick();await new Promise(r=>setImmediate(r));
  vm.data.value={phases:[{id:'zones',groups:['zones','profiles']}],rows:[
   {id:'window',label:'Okna',group:'openings',reviewed:true,scope_note:'Všechna okna',findings:[{status:'partial',part:'Přístavba',missing:['Solární propustnost g']} ]},
   {id:'zone',label:'Tepelné zóny',group:'zones',reviewed:false,findings:[]},
   {id:'boiler',label:'Kotel',group:'heating',reviewed:true,scope_note:'Kotelna',findings:[{status:'documented',part:'Suterén',missing:[]} ]}
  ]};
  assert.equal(vm.rows.value.length,3);vm.filter.value='unreviewed';assert.deepEqual(vm.rows.value.map(r=>r.id),['zone']);
  vm.filter.value='missing';assert.deepEqual(vm.rows.value.map(r=>r.id),['window']);vm.query.value='propustnost';assert.equal(vm.rows.value.length,1);
  vm.query.value='';vm.filter.value='all';props.section='zones';assert.deepEqual(vm.rows.value.map(r=>r.id),['zone']);
 }finally{global.fetch=old;}
});

test('a building answer is saved as an original source instead of a fake accepted numeric input',async()=>{
 const old=global.fetch;const requests=[],events=[];
 global.fetch=async(url,options)=>{requests.push({url,options});return {ok:true,json:async()=>options?.method==='POST'?{id:'synthetic',revision:2,evidence:[{id:'answer'}]}:{rows:[],inventory:[],phases:[]}};};
 try{
  const vm=Form.setup({doc:{id:'synthetic',revision:1,evidence:[]}},{emit:(...args)=>events.push(args)});await new Promise(r=>setImmediate(r));
  vm.respond({id:'heating.sources',label:'Zdroje vytápění',default_part:'Kotelna'});vm.answer.value='Zdroj v kotelně zásobuje pouze hlavní budovu.';
  await vm.saveAnswer();const mutation=requests.find(r=>r.options?.method==='POST');
  assert.equal(mutation.url,'/api/projects/synthetic/assets');assert.equal(mutation.options.body.get('role'),'document');
  const file=mutation.options.body.get('files');const text=await file.text();assert.match(text,/heating.sources/);assert.match(text,/pouze hlavní budovu/);
  assert.deepEqual(events[0][0],'saved');assert.equal(vm.answerRow.value,null);assert.match(vm.notice.value,/dřívější zjištění zůstanou/);
 }finally{global.fetch=old;}
});

const sourceState=()=>({project_id:'synthetic',revision:1,agent_available:true,counts:{features:1,parts:2},reference_candidates:[],has_model:true,tasks:[],building_input_gaps:[],audit:{complete:true},reviews:Object.fromEntries(['extraction','links','materials'].map(k=>[k,{current:false,content_sha256:k+'-hash'}]))});
const project=()=>({id:'synthetic',revision:1,evidence:[],rooms:[]});

test('five steps retain links to the previous detailed screens',async()=>{
 const oldFetch=global.fetch;global.fetch=async()=>({ok:true,json:async()=>sourceState()});
 try{
  for(const [initialStep,index,tab] of [['sources',0],['extraction',2,'drawings'],['wall-links',2,'links'],['materials',2,'materials'],['zones',2,'systems'],['survey',1]]){
   const vm=Flow.setup({doc:project(),jobs:[],initialStep},{emit:()=>{}});
   assert.deepEqual(vm.navNames,['Podklady','Doplnění údajů','Kontrola budovy','Reálný stav','PENB']);assert.equal(vm.phase.value,index);
   if(tab){assert.equal(vm.technicalTab.value,tab);assert.equal(vm.technicalOpen.value,true);}
  }
  const part=Flow.setup({doc:project(),jobs:[],initialPart:'wall-1'},{emit:()=>{}});
  assert.equal(part.phase.value,2);assert.equal(part.technicalTab.value,'materials');
 }finally{global.fetch=oldFetch;}
});

test('grouped missing data show only user tasks and keep specialist work separate',async()=>{
 const old=global.fetch;global.fetch=async()=>({ok:true,json:async()=>({rows:[],inventory:[],phases:[]})});
 try{
  const vm=Form.setup({doc:project(),compact:true},{emit:()=>{}});await new Promise(r=>setImmediate(r));
  vm.data.value={phases:[{id:'geometry',groups:['geometry']},{id:'materials',groups:['opaque']}],rows:[
   {id:'height',label:'Výška',group:'geometry',reviewed:true,findings:[{status:'missing',route:'site',part:'Sál',missing:['Světlá výška']}]},
   {id:'u',label:'Tepelný parametr',group:'opaque',reviewed:true,findings:[{status:'to_decide',route:'specialist',part:'Stěny',missing:['Metoda']}]},
   {id:'roof',label:'Střecha',group:'geometry',reviewed:false,findings:[]}
  ]};
  assert.deepEqual(vm.questionGroups.value.map(g=>g.label),['Rozměry budovy']);
  assert.equal(vm.questionGroups.value[0].questions[0].part,'Sál');
  assert.equal(vm.specialistQuestions.value.length,1);assert.equal(vm.showRegistry.value,false);
 }finally{global.fetch=old;}
});

test('one explicit human confirmation records the three original review hashes',async()=>{
 const old={fetch:global.fetch,window:global.window,document:global.document};let state=sourceState();const posts=[];
 global.window={history:{replaceState:()=>{}}};global.document={getElementById:()=>null};
 global.fetch=async(url,options)=>{
  if(options?.method==='POST'){
   const body=JSON.parse(options.body);posts.push(body);assert.equal(body.revision,state.revision);assert.equal(body.content_sha256,state.reviews[body.phase].content_sha256);
   state.reviews[body.phase].current=true;state.revision++;return {ok:true,json:async()=>({...project(),revision:state.revision})};
  }
  return {ok:true,json:async()=>JSON.parse(JSON.stringify(state))};
 };
 try{
  const props=reactive({doc:project(),jobs:[],initialStep:'building'});
  const vm=Flow.setup(props,{emit:(name,d)=>{if(name==='saved')props.doc=d;}});await new Promise(r=>setImmediate(r));
  await vm.reviewBuilding();assert.equal(posts.length,0);
  vm.checkedBuilding.value=true;await vm.reviewBuilding();
  assert.deepEqual(posts.map(b=>b.phase),['extraction','links','materials']);assert.equal(vm.phase.value,3);
 }finally{Object.assign(global,old);}
});

test('the wizard keeps preparation before the final gate and launches the exact checked revision',async()=>{
 const old={fetch:global.fetch,window:global.window,document:global.document};const posts=[],locations=[],scope=effectScope();
 const unavailable={status:'needs_preparation',ready:false,groups:[],blockers:[]};
 const state={...sourceState(),ready_for_handoff:true,has_model:false,calculation:unavailable};
 for(const review of Object.values(state.reviews))review.current=true;
 global.window={history:{replaceState:(_data,_title,url)=>locations.push(url)}};global.document={getElementById:()=>null};
 global.fetch=async(url,options)=>{
  if(options?.method==='POST'){
   posts.push({url, body:JSON.parse(options.body)});
   if(url.endsWith('/approve-actual')){
    state.actual_state.approved=true;state.revision++;
    return {ok:true,json:async()=>({...project(),revision:state.revision})};
   }
   return {ok:true,json:async()=>({id:'penb',revision:state.revision,kind:url.endsWith('generate-penb')?'penb-pipeline':'intake-agent',status:'queued'})};
  }
  return {ok:true,json:async()=>structuredClone(state)};
 };
 try{
  const props=reactive({doc:project(),jobs:[],initialStep:'penb'});
  const vm=scope.run(()=>Flow.setup(props,{emit:(event,d)=>{if(event==='saved')props.doc=d;}}));await new Promise(r=>setImmediate(r));
  assert.equal(vm.phase.value,2);assert.match(locations.at(-1),/step=building$/);
  assert.match(vm.penbStepReason.value,/3D model budovy zatím není hotový/);
  await vm.go(4);await vm.generatePenb();assert.equal(posts.length,0);
  state.has_model=true;state.reviews.materials.current=false;await vm.load();
  assert.match(vm.penbStepReason.value,/schvalte 3D model/);
  state.reviews.materials.current=true;await vm.load();
  assert.match(vm.penbStepReason.value,/Výpočtové zadání má otevřené body/);
  await vm.go(4);await vm.generatePenb();assert.equal(vm.phase.value,2);assert.equal(posts.length,0);
  state.actual_state={ready:true,photo_count:1,completed:true,approved:false,approval_sha256:'actual-version',review:{job_id:'photo-run'}};
  await vm.load();await vm.go(3);await vm.approveActual();
  assert.deepEqual(posts.map(x=>x.body),[{revision:1,content_sha256:'actual-version',checked:true}]);
  assert.equal(vm.phase.value,3);
  state.can_prepare_penb=true;await vm.load();
  await vm.startAI('penb');
  assert.match(posts[1].url,/\/run$/);assert.deepEqual(posts[1].body,{revision:2,stage:'penb'});
  vm.localJob.value=null;
  const checked='a'.repeat(64);
  state.calculation={...unavailable,status:'ready',ready:true,preview_sha256:checked};await vm.load();
  await vm.go(4);assert.equal(vm.phase.value,4);
  state.revision=3;state.calculation=unavailable;props.doc={...props.doc,revision:3};
  await vm.generatePenb();await new Promise(r=>setImmediate(r));
  assert.equal(vm.phase.value,3);assert.equal(posts.length,2);
  state.calculation={...unavailable,status:'ready',ready:true,preview_sha256:checked};await vm.load();await vm.go(4);
  await vm.generatePenb();
  assert.match(posts[2].url,/\/generate-penb$/);assert.deepEqual(posts[2].body,{revision:3,preview_sha256:checked});
 }finally{scope.stop();Object.assign(global,old);}
});

test('combined confirmation stops if a source hash changes between reviews',async()=>{
 const old={fetch:global.fetch,window:global.window,document:global.document};let state=sourceState();const posts=[];
 global.window={history:{replaceState:()=>{}}};global.document={getElementById:()=>null};
 global.fetch=async(url,options)=>{
  if(options?.method==='POST'){const b=JSON.parse(options.body);posts.push(b);state.reviews[b.phase].current=true;state.reviews.links.content_sha256='changed-source';state.revision++;return {ok:true,json:async()=>({...project(),revision:state.revision})};}
  return {ok:true,json:async()=>JSON.parse(JSON.stringify(state))};
 };
 try{
  const vm=Flow.setup({doc:project(),jobs:[],initialStep:'building'},{emit:()=>{}});await new Promise(r=>setImmediate(r));vm.checkedBuilding.value=true;await vm.reviewBuilding();
  assert.equal(posts.length,1);assert.match(vm.error.value,/Podklady se během kontroly změnily/);assert.equal(vm.phase.value,2);
 }finally{Object.assign(global,old);}
});

test('preparing the building starts a single combined job',async()=>{
 const old=global.fetch;const posts=[];
 global.fetch=async(url,options)=>{
  if(options?.method==='POST'){posts.push({url,body:JSON.parse(options.body)});return {ok:true,json:async()=>({id:'combined',status:'queued',kind:'intake-agent',stage:'building'})};}
  return {ok:true,json:async()=>sourceState()};
 };
 try{
  const vm=Flow.setup({doc:project(),jobs:[],initialStep:'building'},{emit:()=>{}});await new Promise(r=>setImmediate(r));await vm.startAI('building');
  assert.equal(posts.length,1);assert.deepEqual(posts[0].body,{revision:1,stage:'building'});assert.equal(vm.localJob.value.id,'combined');
 }finally{global.fetch=old;}
});

test('the chat panel can hand off analysis even when the background CLI is unavailable',async()=>{
 const old=global.fetch,scope=effectScope(),handoffs=[],posts=[];
 const PanelFlow=component('web/intake-flow.js','SourceIntakeFlow',{
  ...flowComponents,isChatPanel:()=>true,
  chatPanelRequest:async(action,args)=>{
   handoffs.push({action,args});
   return {id:'panel-job',kind:'intake-agent',execution:'chat',status:'queued',stage:args.stage};
  }
 });
 global.fetch=async(url,options)=>{
  if(options?.method==='POST')posts.push(url);
  return {ok:true,json:async()=>({...sourceState(),agent_available:false})};
 };
 try{
  const props={doc:{...project(),evidence:[{filename:'plan.pdf'}]},jobs:[]};
  const panel=scope.run(()=>PanelFlow.setup(props,{emit:()=>{}}));
  const web=scope.run(()=>Flow.setup(props,{emit:()=>{}}));
  await new Promise(r=>setImmediate(r));
  assert.equal(panel.aiAvailable.value,true);
  assert.equal(web.aiAvailable.value,false);
  await panel.startAI('analysis');
  assert.deepEqual(handoffs,[{action:'start',args:{project_id:'synthetic',expected_revision:1,stage:'analysis'}}]);
  assert.deepEqual(posts,[]);
  assert.equal(panel.jobTitle.value,'Čeká na převzetí v tomto chatu');
 }finally{scope.stop();global.fetch=old;}
});

test('AI status survives reopening and distinguishes queue, running, cancelled and incomplete runs',async()=>{
 const old=global.fetch,scope=effectScope();
 global.fetch=async()=>({ok:true,json:async()=>({...sourceState(),audit:{complete:false,counts:{pages:67,reviewed_pages:12,requirements:52,reviewed_requirements:3}}})});
 try{
  const props=reactive({doc:project(),jobs:[{id:'real-job',project_id:'synthetic',kind:'intake-agent',stage:'analysis',status:'queued',created:'2026-11-25T12:00:00Z'}]});
  const vm=scope.run(()=>Flow.setup(props,{emit:()=>{}}));await new Promise(r=>setImmediate(r));
  assert.equal(vm.jobTitle.value,'Čeká na spuštění AI');assert.equal(vm.activeJob.value.id,'real-job');
  props.jobs[0].status='running';assert.equal(vm.jobTitle.value,'AI zpracovává podklady');
  assert.equal(vm.originalCounts.value.reviewed_pages,12);assert.equal(vm.originalCounts.value.pages,67);
  for(const [status,label] of [['cancelled','Zpracování bylo zastaveno'],['failed','Zpracování se nedokončilo'],['interrupted','Zpracování bylo přerušeno'],['complete','Rozbor podkladů a posouzení PENB dokončeny']]){
   props.jobs[0].status=status;assert.equal(vm.activeJob.value,null);assert.equal(vm.jobTitle.value,label);assert.equal(vm.latestJob.value.id,'real-job');
  }
  // A successful process is not a claim that the complete source audit passed.
  assert.equal(vm.data.value.audit.complete,false);
  props.doc.revision=2;assert.equal(vm.originalCounts.value,null);
  props.doc.id='other-project';assert.equal(vm.latestJob.value,null);assert.equal(vm.activeJob.value,null);
 }finally{scope.stop();global.fetch=old;}
});

test('reading all pages starts PENB assessment and only a completed audit opens the missing-data form',async()=>{
 const old={fetch:global.fetch,window:global.window,document:global.document},scope=effectScope(),routes=[];
 global.window={history:{replaceState:(...args)=>routes.push(args.at(-1))}};
 global.document={getElementById:()=>null};
 const initial={...sourceState(),project_id:'synthetic',audit:{complete:false,counts:{pages:179,reviewed_pages:179,requirements:52,reviewed_requirements:0}}};
 global.fetch=async()=>({ok:true,json:async()=>structuredClone(initial)});
 try{
  const props=reactive({doc:{...project(),evidence:Array.from({length:63},(_,i)=>({id:i,filename:'file-'+i+'.pdf'}))},
   jobs:[{id:'analysis-job',project_id:'synthetic',kind:'intake-agent',stage:'analysis',status:'running'}],initialStep:'sources'});
  const flow=scope.run(()=>Flow.setup(props,{emit:()=>{}}));
  await new Promise(r=>setImmediate(r));
  assert.equal(flow.phase.value,0);
  assert.equal(flow.jobTitle.value,'AI posuzuje požadavky PENB');
  assert.match(flow.analysisEstimate.value,/55–125 min \(63 souborů, 179 stran\)/);
  props.jobs[0].status='failed';
  await nextTick();assert.equal(flow.phase.value,0);
  props.jobs[0].status='running';
  flow.data.value={...initial,audit:{complete:true,audit_sha256:'signed-audit',counts:{...initial.audit.counts,reviewed_requirements:52}}};
  await nextTick();assert.equal(flow.phase.value,0);
  props.jobs[0].status='complete';
  await nextTick();assert.equal(flow.phase.value,1);assert.match(routes.at(-1),/step=complete/);
  await flow.go(0);
  flow.data.value={...flow.data.value};
  await nextTick();assert.equal(flow.phase.value,0);
 }finally{scope.stop();Object.assign(global,old);}
});

test('one mixed upload keeps documents, photos and RoomPlan in sequential supported imports',async()=>{
 const old=global.fetch;const posts=[];let state=sourceState();
 global.fetch=async(url,options)=>{
  if(options?.method==='POST'){posts.push({url,body:options.body});state.revision++;return {ok:true,json:async()=>({...project(),revision:state.revision})};}
  return {ok:true,json:async()=>state};
 };
 try{
  const vm=Flow.setup({doc:project(),jobs:[]},{emit:()=>{}});await new Promise(r=>setImmediate(r));
  const event={target:{files:[new File(['pdf'],'plan.pdf'),new File(['ifc'],'model.ifc'),new File(['photo'],'fasada.png'),new File(['{}'],'roomplan.json')],value:'selected'}};
  await vm.uploadFiles(event);
  assert.deepEqual(posts.map(p=>p.url),['/api/projects/synthetic/assets','/api/projects/synthetic/assets','/api/projects/synthetic/roomplan']);
  assert.equal(posts[0].body.get('role'),'document');assert.equal(posts[0].body.getAll('files').length,2);
  assert.equal(posts[1].body.get('role'),'photo');assert.equal(posts[2].body.get('file').name,'roomplan.json');assert.equal(event.target.value,'');
  posts.length=0;await vm.uploadFiles({target:{files:[new File(['{}'],'first.json'),new File(['{}'],'second.json')],value:'selected'}});
  assert.equal(posts.length,0);assert.match(vm.error.value,/jeden společný JSON/);
 }finally{global.fetch=old;}
});

for(const failure of [false,true])test('large upload reports confirmed batches and preserves partial success: '+failure,async()=>{
 const old=global.fetch,scope=effectScope();const posts=[],events=[];let release;
 const waiting=new Promise(resolve=>release=resolve);let reads=0;
 global.fetch=async(url,options)=>{
  if(options?.method==='POST'){
   const files=options.body.getAll('files');posts.push(files.map(f=>f.name));
   if(posts.length===1)await waiting;
   if(failure&&posts.length===2)return{ok:false,json:async()=>({detail:'Zkušební chyba druhé dávky'})};
   return {ok:true,json:async()=>({...project(),revision:1+posts.length,evidence:posts.flat().map(filename=>({filename}))})};
  }
  reads++;return {ok:true,json:async()=>sourceState()};
 };
 try{
  const props=reactive({doc:project(),jobs:[]});
  const vm=scope.run(()=>Flow.setup(props,{emit:(name,data)=>{if(name==='saved'){props.doc=data;events.push(data);}}}));
  await new Promise(r=>setImmediate(r));const initialReads=reads;
  const event={target:{files:Array.from({length:12},(_,i)=>new File(['pdf'],'plan-'+i+'.pdf')),value:'selected'}};
  const uploading=vm.uploadFiles(event);await nextTick();
  assert.equal(vm.uploadProgress.value.phase,'uploading');assert.equal(vm.uploadProgress.value.total,12);assert.equal(vm.uploadProgress.value.completed,0);
  assert.deepEqual(vm.uploadProgress.value.filenames,posts[0]);assert.equal(vm.uploadDisabled.value,true);assert.equal(vm.notice.value,'');
  release();await uploading;
  assert.deepEqual(posts.map(p=>p.length),failure?[5,5]:[5,5,2]);
  assert.equal(vm.uploadProgress.value.completed,failure?5:12);assert.equal(vm.uploadProgress.value.phase,failure?'failed':'complete');
  assert.equal(events.at(-1).evidence.length,failure?5:12);assert.equal(vm.uploadDisabled.value,false);assert.equal(event.target.value,'');
  assert.equal(reads-initialReads,failure?0:1); // Rebuild the full registry once, after the batch upload.
  if(failure)assert.match(vm.error.value,/druhé dávky/);else assert.match(vm.notice.value,/AI analýza zatím neběží/);
 }finally{scope.stop();global.fetch=old;}
});

for(const failure of [null,'save','upload','switch'])test('rename then upload preserves project edits: '+(failure||'success'),async()=>{
 const old={fetch:global.fetch,location:global.location};const scope=effectScope();const writes=[];
 global.location={search:''};let server={...project(),name:'Nová budova',settings:{weather:'original'}},releaseSave;
 const saveGate=new Promise(resolve=>releaseSave=resolve);
 global.fetch=async(url,options)=>{
  if(options?.method==='PUT'){
   writes.push({method:'PUT',url,body:JSON.parse(options.body)});await saveGate;
   if(failure==='save')return {ok:false,json:async()=>({detail:'Konflikt revize'})};
   server={...JSON.parse(options.body),revision:2};return {ok:true,json:async()=>structuredClone(server)};
  }
  if(options?.method==='POST'){
   writes.push({method:'POST',url});
   if(failure==='upload')return {ok:false,json:async()=>({detail:'Soubor nelze uložit'})};
   server={...server,revision:3,evidence:[{id:'plan',filename:'plan.pdf',kind:'document'}]};return {ok:true,json:async()=>structuredClone(server)};
  }
  return {ok:true,json:async()=>url.endsWith('/intake-flow')?sourceState():[]};
 };
 try{
  const root=scope.run(()=>App.setup());root.doc.value=structuredClone(server);root.saved.value=structuredClone(server);
  root.doc.value.name='Moje přejmenovaná budova';root.doc.value.settings.weather='changed';
  const props=reactive({get doc(){return root.doc.value;},get dirty(){return root.dirty.value;},get busy(){return root.busy.value;},jobs:[],withSavedProject:root.withSavedProject});
  const flow=scope.run(()=>Flow.setup(props,{emit:(name,data)=>{if(name==='saved')root.feedbackChanged(data);}}));
  await nextTick();assert.equal(flow.disabled.value,true);assert.equal(flow.uploadDisabled.value,false);
  const event={target:{files:[new File(['pdf'],'plan.pdf')],value:'selected'}};
  const uploading=flow.uploadFiles(event);await nextTick();
  assert.deepEqual(writes.map(w=>w.method),['PUT']);assert.equal(root.busy.value,true);assert.equal(flow.uploadDisabled.value,true);
  await assert.rejects(root.withSavedProject(()=>assert.fail('Concurrent upload started')),/Počkejte/);
  if(failure==='switch')root.doc.value={...project(),id:'other',name:'Jiná budova'};
  releaseSave();await uploading;await nextTick();
  assert.equal(root.busy.value,false);assert.equal(flow.working.value,false);assert.equal(event.target.value,'');
  assert.equal(writes[0].body.name,'Moje přejmenovaná budova');assert.equal(writes[0].body.settings.weather,'changed');
  if(failure==='switch'){
   assert.equal(root.doc.value.id,'other');assert.equal(writes.length,1);assert.match(flow.error.value,/Projekt se během ukládání změnil/);
  }else{
   assert.equal(root.doc.value.name,'Moje přejmenovaná budova');assert.equal(root.doc.value.settings.weather,'changed');
   assert.deepEqual(writes.map(w=>w.method),failure==='save'?['PUT']:['PUT','POST']);
   assert.equal(root.dirty.value,failure==='save');
   if(failure)assert.match(flow.error.value,failure==='save'?/Konflikt revize/:/Soubor nelze uložit/);
   else{assert.equal(root.doc.value.evidence[0].filename,'plan.pdf');assert.equal(flow.error.value,'');assert.match(flow.notice.value,/Podklady jsou nahrané/);}
  }
 }finally{scope.stop();Object.assign(global,old);}
});

test('unknown equipment asks presence first, no hides follow-ups, yes restores them',async()=>{
 const old=global.fetch;
 const questionnaire={revision:1,available:true,answers:{},questions:[{id:'flow',type:'text',condition:'mechanical',group:'ventilation',label:'Průtoky'},{id:'natural',type:'text',condition:null,group:'ventilation',label:'Přirozené větrání'}],gates:[{id:'gate-mechanical',type:'presence',condition:'mechanical',group:'ventilation',known:{documented:false,value:null}}]};
 global.fetch=async()=>({ok:true,json:async()=>structuredClone(questionnaire)});
 try{
  const events=[];const vm=Questions.setup({doc:project()},{emit:(...e)=>events.push(e)});await new Promise(r=>setImmediate(r));
  const gate=vm.data.value.gates[0];const ids=()=>vm.groups.value.flatMap(g=>g.questions.map(q=>q.id));
  assert.deepEqual(ids(),['gate-mechanical','natural']);vm.set(gate,true);assert.deepEqual(ids(),['gate-mechanical','flow','natural']);
  vm.set(gate,false);assert.deepEqual(ids(),['gate-mechanical','natural']);vm.set(gate,null);assert.deepEqual(ids(),['gate-mechanical','natural']);
  vm.data.value.answers={'gate-mechanical':{value:false}};vm.draft.value={};assert.deepEqual(ids(),['natural']);assert.equal(vm.savedQuestions.value[0].id,'gate-mechanical');
  vm.set(gate,true);assert.deepEqual(ids(),['flow','natural']);
  vm.data.value.gates[0].known={documented:true,value:true};vm.set(gate,false);assert.deepEqual(ids(),['flow','natural']);assert.equal(vm.pending.value.length,0);
 }finally{global.fetch=old;}
});

test('autosave sends only active answers and keeps newly answered questions editable',async()=>{
 const old=global.fetch;const posts=[];let rev=1;
 const q={available:true,revision:1,questionnaire_sha256:'hash',answers:{},questions:[{id:'flow',type:'text',condition:'mechanical',group:'ventilation'}],gates:[{id:'gate-mechanical',type:'presence',condition:'mechanical',group:'ventilation',known:{documented:false,value:null}}]};
 global.fetch=async(url,options)=>{if(options?.method==='POST'){assert.match(url,/answers\/autosave$/);const body=JSON.parse(options.body);posts.push(body);rev++;for(const a of body.answers)q.answers[a.question_id]={value:a.value};return {ok:true,json:async()=>({project:{...project(),revision:rev},form:structuredClone({...q,revision:rev})})};}return {ok:true,json:async()=>structuredClone({...q,revision:rev})};};
 try{
  const vm=Questions.setup({doc:project()},{emit:()=>{}});await new Promise(r=>setImmediate(r));
  vm.set(vm.data.value.gates[0],true);vm.set(vm.data.value.questions[0],'500 m3/h');vm.set(vm.data.value.gates[0],false);await vm.save();
  assert.equal(posts.length,1);assert.deepEqual(posts[0].answers,[{question_id:'gate-mechanical',value:false}]);assert.equal(vm.groups.value[0].questions[0].id,'gate-mechanical');
  vm.set(vm.data.value.gates[0],null);await vm.save();assert.equal(posts[1].answers[0].value,null);
 }finally{global.fetch=old;}
});

test('numeric answers validate bounds and submit a Czech decimal as a number',async()=>{
 const old=global.fetch;
 const question={id:'cooling',type:'text',group:'cooling',picker_fields:[
  {id:'eer',dataset:'efficiency_ratio',numeric_input:{min:1,max:8,unit:'',integer:false}},
 ]};
 const state={available:true,revision:1,questionnaire_sha256:'hash',questions:[question],gates:[],answers:{}};
 let submitted;
 global.fetch=async(url,options)=>{
  if(options?.method==='POST')submitted=JSON.parse(options.body);
  return {ok:true,json:async()=>options?.method==='POST'?{project:project(),form:state}:state};
 };
 try{
  const vm=Questions.setup({doc:project()},{emit:()=>{}});await new Promise(resolve=>setImmediate(resolve));
  vm.set(question,{selections:{eer:'8,01'}});
  assert.equal(vm.ready.value,false);
  vm.set(question,{selections:{eer:'3,27'}});
  assert.equal(vm.ready.value,true);
  await vm.save();
  assert.deepEqual(submitted.answers,[{question_id:'cooling',value:{selections:{eer:3.27}}}]);
 }finally{global.fetch=old;}
});

test('a complete answer is saved automatically while another question remains incomplete',{timeout:3000},async()=>{
 const old=global.fetch;
 const numeric={id:'eer',dataset:'efficiency_ratio',numeric_input:{min:1,max:8,unit:'',integer:false}};
 const questions=[{id:'a',group:'cooling',picker_fields:[numeric]},{id:'b',group:'cooling',picker_fields:[numeric]}];
 const state={available:true,revision:1,questionnaire_sha256:'hash',questions,gates:[],answers:{}};
 let resolvePost;
 const posted=new Promise(resolve=>{resolvePost=resolve;});
 global.fetch=async(url,options)=>{
  if(options?.method!=='POST')return {ok:true,json:async()=>state};
  const body=JSON.parse(options.body);
  resolvePost({url,body});
  return {ok:true,json:async()=>({project:{...project(),revision:2},form:{...state,revision:2,answers:{a:{value:body.answers[0].value}}}})};
 };
 try{
  const vm=Questions.setup({doc:project()},{emit:()=>{}});await new Promise(resolve=>setImmediate(resolve));
  vm.set(questions[0],{selections:{eer:'3,27'}});
  vm.set(questions[1],{selections:{eer:'9'}});
  const {url,body}=await posted;
  assert.match(url,/answers\/autosave$/);
  assert.deepEqual(body.answers,[{question_id:'a',value:{selections:{eer:3.27}}}]);
  await nextTick();
  assert.equal(vm.draft.value.b.selections.eer,'9');
 }finally{global.fetch=old;}
});

test('supplement processing shows its own estimate and elapsed time over the original audit',async()=>{
 const old=global.fetch,scope=effectScope();
 const counts={pages:180,reviewed_pages:179,requirements:52,reviewed_requirements:36};
 const original_counts={pages:179,reviewed_pages:179,requirements:52,reviewed_requirements:52};
 const answer_counts={pages:1,reviewed_pages:0,requirements:16,reviewed_requirements:0};
 global.fetch=async()=>({ok:true,json:async()=>({...sourceState(),audit:{complete:false,counts,original_counts,answer_counts}})});
 try{
  const job={id:'supplement-job',project_id:'synthetic',kind:'intake-agent',stage:'analysis',status:'running',
   analysis_scope:'supplement',answer_count:17,answer_requirements:16,started_at:new Date(Date.now()-65000).toISOString()};
  const vm=scope.run(()=>Flow.setup(reactive({doc:project(),jobs:[job],initialStep:'complete'}),{emit:()=>{}}));
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(vm.jobTitle.value,'AI zpracovává doplněné informace');
  assert.match(vm.supplementEstimate.value,/7–15 min .*17 odpovědí.*16 dotčených oblastí/);
  assert.match(vm.elapsedTime.value,/1 min 0[5-7] s/);
  assert.deepEqual(vm.originalCounts.value,original_counts);
  assert.deepEqual(vm.answerCounts.value,answer_counts);
 }finally{scope.stop();global.fetch=old;}
});

test('3D preparation estimates drawing work and retains the range while the timer runs',async()=>{
 const old=global.fetch,scope=effectScope();
 global.fetch=async()=>({ok:true,json:async()=>({...sourceState(),has_model:false})});
 try{
  const drawings=[{filename:'Půdorys_1NP.pdf',pages:4},{filename:'Řez A-A.pdf',pages:3}];
  const other={filename:'Technická zpráva.pdf',pages:30};
  const props=reactive({doc:{...project(),evidence:[...drawings,other]},jobs:[],initialStep:'building'});
  const vm=scope.run(()=>Flow.setup(props,{emit:()=>{}}));
  await new Promise(resolve=>setImmediate(resolve));
  const before=vm.buildingEstimate.value;
  assert.match(before,/15–35 min/);
  props.jobs.push({id:'building-job',project_id:'synthetic',kind:'intake-agent',stage:'building',status:'running',
   started_at:new Date(Date.now()-65000).toISOString()});
  props.doc.evidence.push({filename:'Pracovní 3D model',generated:true,pages:60});
  await nextTick();
  assert.equal(vm.buildingEstimate.value,before);
  assert.equal(vm.jobTitle.value,'AI připravuje 3D model budovy');
  assert.match(vm.elapsedTime.value,/1 min 0[5-7] s/);
 }finally{scope.stop();global.fetch=old;}
});

const manualOpeningQuestion=()=>({id:'opening',type:'text',group:'openings',requirement_id:'openings.windows',estimate_allowed:true,picker_fields:[
 {id:'source',label:'Podklad oken',dataset:'source',manual_available:true},
 {id:'frame',label:'Materiál rámu',dataset:'frame_material',when:['source','@manual'],manual_input:true,unknown_allowed:true},
 {id:'glass',label:'Druh zasklení',dataset:'glazing_type',when:['source','@manual'],manual_input:true,unknown_allowed:true},
]});

test('manual opening choices require their visible properties and save visible choices without a document',async()=>{
 const old=global.fetch,scope=effectScope(),question=manualOpeningQuestion();
 const state={available:true,revision:1,questionnaire_sha256:'hash',questions:[question],gates:[],answers:{}};
 let submitted;
 global.fetch=async(url,options)=>{
  if(options?.method==='POST')submitted=JSON.parse(options.body);
  return {ok:true,json:async()=>options?.method==='POST'?{project:project(),form:state}:state};
 };
 try{
  const vm=scope.run(()=>Questions.setup({doc:project()},{emit:()=>{}}));await new Promise(resolve=>setImmediate(resolve));
  vm.set(question,{selections:{source:'@manual'}});assert.equal(vm.ready.value,false);
  vm.set(question,{selections:{source:'@manual',frame:'pvc',glass:'@unknown'}});assert.equal(vm.ready.value,true);
  await vm.save();
  assert.deepEqual(submitted.answers,[{question_id:'opening',value:{selections:{source:'@manual',frame:'pvc',glass:'@unknown'}}}]);
  vm.set(question,{selections:{source:'@manual',frame:'pvc',glass:'@estimate'}});assert.equal(vm.ready.value,false);
 }finally{scope.stop();global.fetch=old;}
});

test('switching between a source and manual opening properties prunes inactive values',()=>{
 const Closed=Questions.components.ClosedAnswer;
 const props=reactive({question:manualOpeningQuestion(),catalogue:{},documents:[],answer:{selections:{source:'@source'},documents:{source:{asset_id:'pdf',page:2}}}});
 const vm=Closed.setup(props,{emit:(name,value)=>{props.answer=value;}});
 vm.changeChoice('source','@manual');assert.deepEqual(props.answer,{selections:{source:'@manual'}});
 assert.deepEqual(vm.fields.value.map(field=>field.id),['source','frame','glass']);
 vm.changeChoice('frame','wood');vm.changeChoice('glass','double');
 assert.deepEqual(props.answer.selections,{source:'@manual',frame:'wood',glass:'double'});
 vm.changeChoice('source','@source',{asset_id:'other',page:1});
 assert.deepEqual(props.answer,{selections:{source:'@source'},documents:{source:{asset_id:'other',page:1}}});
 assert.deepEqual(vm.fields.value.map(field=>field.id),['source']);
 const errors=[];
 for(const child of Object.values(Closed.components))compile(child.template,{onError:e=>errors.push(e)});
 assert.deepEqual(errors,[]);
});

test('a visible form action opens a source-only shading answer and retains document mode',()=>{
 const Closed=Questions.components.ClosedAnswer;
 const Document=Closed.components.DocumentAnswer;
 const question={id:'blinds',requirement_id:'shading.devices',estimate_allowed:true,picker_fields:[
  {id:'source',dataset:'source',manual_available:true},
  {id:'scope',dataset:'shading_scope',when:['source','@manual'],manual_input:true,unknown_allowed:true},
  {id:'control',dataset:'shade_control',when:['scope',['all','some','@unknown']],manual_input:true,unknown_allowed:true}
 ]};
 const props=reactive({question,catalogue:{},documents:[],answer:{selections:{source:'@source'},documents:{source:{asset_id:'pdf',page:2}}}});
 const closed=Closed.setup(props,{emit:(name,value)=>{props.answer=value;}});
 const docProps=reactive({documents:[{asset_id:'pdf',filename:'Original.pdf',pages:2}],selection:props.answer.documents.source,manualAllowed:true});
 const handler=(name,value)=>name==='manual'?closed.changeChoice('source','@manual'):closed.changeChoice('source','@source',value);
 const doc=Document.setup(docProps,{emit:handler});
 // This action is always visible before opening a file picker.
 assert.match(Document.template,/<button[^>]+@click="\$emit\('manual'\)"[^>]*>Vyplnit formulář<\/button>/);
 assert.match(Document.template,/Vybrat podklad/);
 handler('manual');
 assert.deepEqual(props.answer,{selections:{source:'@manual'}});
 assert.deepEqual(closed.fields.value.map(field=>field.id),['source','scope']);
 closed.changeChoice('scope','some');
 assert.deepEqual(closed.fields.value.map(field=>field.id),['source','scope','control']);
 closed.changeChoice('control','manual');
 assert.deepEqual(props.answer.selections,{source:'@manual',scope:'some',control:'manual'});
 closed.changeChoice('scope','none');
 assert.deepEqual(props.answer.selections,{source:'@manual',scope:'none'});
 doc.changeFile('pdf');doc.changePage(2);
 assert.deepEqual(props.answer,{selections:{source:'@source'},documents:{source:{asset_id:'pdf',page:2}}});
 const errors=[];compile(Document.template,{onError:error=>errors.push(error)});assert.deepEqual(errors,[]);
});

test('drawing marks stay on their original page and can be retagged or removed',()=>{
 const source=reactive({projectId:'synthetic',references:[
  {asset_id:'plans',page:1,sha256:'a'.repeat(64),kind:'drawing',label:'1. NP',filename:'plans.pdf'},
  {asset_id:'plans',page:2,sha256:'a'.repeat(64),kind:'drawing',label:'2. NP',filename:'plans.pdf'}
 ],options:[{id:'heated',label:'Vytápěný'},{id:'unheated',label:'Nevytápěný'}],selection:undefined});
 const scope=effectScope();
 try{
  const editor=scope.run(()=>IntakeRegions.setup(source,{emit:(name,value)=>{source.selection=value;}}));
  editor.changeMode('rectangle');
  assert.equal(editor.page.value.page,1);assert.match(editor.preview.value,/page=1&max_dimension=3000/);
  editor.choosePage('plans:2');editor.category.value='unheated';
  const target={getBoundingClientRect:()=>({left:100,top:50,width:400,height:200}),setPointerCapture:()=>{}};
  const event=(x,y)=>({button:0,clientX:x,clientY:y,currentTarget:target,pointerId:1,preventDefault:()=>{}});
  editor.down(event(140,90));editor.move(event(300,170));editor.up(event(300,170));
  assert.equal(source.selection.regions.length,1);
  const mark=source.selection.regions[0];
  assert.equal(mark.page,2);assert.equal(mark.category,'unheated');assert.equal(mark.source_sha256,'a'.repeat(64));
  assert.deepEqual(mark.polygon,[[.1,.2],[.5,.2],[.5,.6],[.1,.6]]);
  editor.choosePage('plans:1');assert.equal(editor.current.value.length,0);
  editor.choosePage('plans:2');assert.equal(editor.current.value.length,1);
  editor.retag(mark.id,'heated');assert.equal(source.selection.regions[0].category,'heated');
  editor.remove(mark.id);assert.deepEqual(source.selection,{regions:[]});
  const errors=[];compile(IntakeRegions.template,{onError:error=>errors.push(error)});assert.deepEqual(errors,[]);
 }finally{scope.stop();}
});

test('prepared spaces start unselected and a click chooses only their heating state',()=>{
 const outline={id:'p2-room-201',label:'201 · Pokoj',room_code:'201',asset_id:'plans',page:2,source_sha256:'a'.repeat(64),polygon:[[.1,.2],[.4,.2],[.4,.5],[.1,.5]],basis:'inferred',note:'Reviewed source selection area.'};
 const props=reactive({projectId:'synthetic',references:[{asset_id:'plans',page:2,kind:'drawing',sha256:'a'.repeat(64)}],candidates:[outline],options:[{id:'heated',label:'Vytápěný'},{id:'unheated',label:'Nevytápěný'}],selection:undefined});
 const scope=effectScope();let writes=0;
 try{
  const editor=scope.run(()=>IntakeRegions.setup(props,{emit:(name,value)=>{props.selection=value;writes++;}}));
  assert.equal(editor.mode.value,'select');assert.equal(writes,0);assert.equal(editor.candidates.value.length,1);
  editor.category.value='unheated';editor.choose(outline);
  assert.equal(writes,1);assert.equal(props.selection.regions[0].candidate_id,outline.id);
  assert.deepEqual(props.selection.regions[0].polygon,outline.polygon);assert.equal(props.selection.regions[0].category,'unheated');
  editor.category.value='heated';editor.choose(outline);assert.equal(props.selection.regions.length,1);assert.equal(props.selection.regions[0].category,'heated');
  editor.choose(outline);assert.deepEqual(props.selection,{regions:[]});
 }finally{scope.stop();}
});

test('plan zoom keeps the cursor anchor, supports the wheel and resets on another floor',async()=>{
 const props=reactive({projectId:'synthetic',references:[{asset_id:'plans',page:1,kind:'drawing',sha256:'a'.repeat(64)},{asset_id:'plans',page:2,kind:'drawing',sha256:'a'.repeat(64)}]});
 const scope=effectScope();const writes=[];
 try{
  const editor=scope.run(()=>IntakeRegions.setup(props,{emit:(name,value)=>writes.push(value)}));
  const viewport={scrollLeft:40,scrollTop:25,clientWidth:400,clientHeight:240,getBoundingClientRect:()=>({left:20,top:10})};
  editor.viewport.value=viewport;
  await editor.zoomAt(2,{clientX:120,clientY:90});
  assert.equal(editor.zoom.value,2);assert.equal(editor.viewportHeight.value,240);
  assert.equal(viewport.scrollLeft,180);assert.equal(viewport.scrollTop,130);
  // The source point under the cursor remains exactly at its original screen position.
  assert.equal((viewport.scrollLeft+100)/editor.zoom.value,140);assert.equal((viewport.scrollTop+80)/editor.zoom.value,105);
  editor.wheel({deltaY:-100,deltaMode:0,clientX:120,clientY:90});await nextTick();
  assert.ok(editor.zoom.value>3&&editor.zoom.value<4);assert.ok(Math.abs((viewport.scrollLeft+100)/editor.zoom.value-140)<1e-9);
  await editor.zoomAt(100);assert.equal(editor.zoom.value,6);
  await editor.zoomAt(-10);assert.equal(editor.zoom.value,1);
  await editor.zoomAt(3);editor.choosePage('plans:2');await nextTick();
  assert.equal(editor.zoom.value,1);assert.equal(viewport.scrollLeft,0);assert.equal(viewport.scrollTop,0);assert.equal(editor.viewportHeight.value,0);
  assert.deepEqual(writes,[]);
 }finally{scope.stop();}
});

test('zoom stays anchored to a source point when the image is vertically centered',async()=>{
 const scope=effectScope();let writes=0;
 try{
  const editor=scope.run(()=>IntakeRegions.setup({references:[]},{emit:()=>writes++}));
  const viewport={scrollLeft:0,scrollTop:0,clientWidth:400,clientHeight:300,getBoundingClientRect:()=>({left:0,top:0})};
  editor.viewport.value=viewport;
  editor.sheet.value={getBoundingClientRect:()=>({left:-viewport.scrollLeft,top:Math.max(0,(300-180*editor.zoom.value)/2)-viewport.scrollTop,width:400*editor.zoom.value,height:180*editor.zoom.value})};
  await editor.zoomAt(2,{clientX:200,clientY:160});
  assert.equal(viewport.scrollLeft,200);assert.equal(viewport.scrollTop,40);
  assert.equal(writes,0);
 }finally{scope.stop();}
});

test('dragging over a room pans without selecting it and the next short click still works',()=>{
 const candidate={id:'room-101',asset_id:'plans',page:1,label:'101 · Pokoj',source_sha256:'a'.repeat(64),polygon:[[.1,.1],[.3,.1],[.3,.3],[.1,.3]]};
 const props=reactive({projectId:'synthetic',references:[{asset_id:'plans',page:1,kind:'drawing',sha256:'a'.repeat(64)}],candidates:[candidate],options:[{id:'heated',label:'Vytápěný'}]});
 const scope=effectScope(),writes=[];let captured=false;
 try{
  const editor=scope.run(()=>IntakeRegions.setup(props,{emit:(name,value)=>writes.push(value)}));
  const viewport={scrollLeft:200,scrollTop:150,setPointerCapture:()=>{captured=true;},hasPointerCapture:()=>captured,releasePointerCapture:()=>{captured=false;}};
  const event=(x,y,button=0,id=1)=>({currentTarget:viewport,target:{},button,pointerId:id,clientX:x,clientY:y,preventDefault:()=>{}});
  editor.panDown(event(100,100));editor.panMove(event(103,101));assert.equal(editor.pan.value.moved,false);assert.equal(captured,false);
  editor.panMove(event(40,50));assert.equal(captured,true);assert.equal(viewport.scrollLeft,260);assert.equal(viewport.scrollTop,200);
  editor.panUp(event(40,50));assert.equal(captured,false);assert.equal(editor.pan.value,null);
  let blocked=false;editor.guardClick({detail:1,preventDefault:()=>{},stopPropagation:()=>{blocked=true;}});
  if(!blocked)editor.choose(candidate);assert.equal(blocked,true);assert.equal(writes.length,0);
  editor.panDown(event(100,100));editor.panUp(event(102,101));blocked=false;
  editor.guardClick({detail:1,preventDefault:()=>{},stopPropagation:()=>{blocked=true;}});
  if(!blocked)editor.choose(candidate);assert.equal(writes.length,1);assert.equal(writes[0].regions[0].candidate_id,'room-101');
  editor.changeMode('pan');editor.choose(candidate);assert.equal(writes.length,1);
  editor.changeMode('rectangle');editor.panDown(event(100,100));assert.equal(editor.pan.value,null);
  editor.panDown(event(100,100,1));editor.panMove(event(80,70,1));assert.equal(editor.pan.value.moved,true);
  editor.cancelPan();assert.equal(editor.pan.value,null);assert.equal(writes.length,1);
 }finally{scope.stop();}
});

test('polygon drawing waits for a closed outline and retains the generic marking category',()=>{
 const props=reactive({projectId:'another-project',references:[{asset_id:'plan',page:7,kind:'drawing',sha256:'b'.repeat(64)}],options:[{id:'marked',label:'Oblast'}]});
 const scope=effectScope();const writes=[];
 try{
  const editor=scope.run(()=>IntakeRegions.setup(props,{emit:(name,value)=>writes.push(value)}));
  const event=(x,y)=>({clientX:x,clientY:y,currentTarget:{getBoundingClientRect:()=>({left:0,top:0,width:100,height:100})}});
  editor.changeMode('polygon');editor.click(event(10,10));editor.click(event(60,10));
  editor.finish();assert.equal(writes.length,0);
  editor.click(event(40,70));editor.finish();assert.equal(writes.length,1);
  assert.deepEqual(writes[0].regions[0].polygon,[[.1,.1],[.6,.1],[.4,.7]]);
  assert.equal(writes[0].regions[0].page,7);assert.equal(writes[0].regions[0].category,'marked');
  assert.deepEqual(regionRectangle([.1,.1],[.1,.1]),[]);
 }finally{scope.stop();}
});

test('an empty saved space answer remains available for selecting newly prepared rooms',async()=>{
 const old=global.fetch;const scope=effectScope();
 const question={id:'heating-areas',group:'zones',picker_fields:[{id:'areas',dataset:'plan_regions'}]};
 global.fetch=async()=>({ok:true,json:async()=>({available:true,revision:1,questionnaire_sha256:'guard',project_id:'synthetic',questions:[question],gates:[],answers:{'heating-areas':{value:{selections:{areas:{regions:[]}}}}}})});
 try{
  const view=scope.run(()=>Questions.setup({doc:project()},{emit:()=>{}}));await new Promise(resolve=>setImmediate(resolve));
  assert.equal(view.groups.value[0].questions[0].id,'heating-areas');assert.equal(view.savedQuestions.value.length,0);assert.equal(view.ready.value,false);
 }finally{scope.stop();global.fetch=old;}
});

test('saved room selections stay inline after autosave and a fresh questionnaire load',async()=>{
 const old=global.fetch;const scopes=[];let writes=0;
 const question={id:'heating-areas',group:'zones',picker_fields:[{id:'areas',dataset:'plan_regions'}]};
 const first={id:'selected-room-101',candidate_id:'room-101',category:'heated'};
 const second={id:'selected-room-102',candidate_id:'room-102',category:'unheated'};
 const state={available:true,revision:1,project_id:'synthetic',questionnaire_sha256:'guard',gates:[],questions:[question,
  {id:'ordinary',group:'zones',picker_fields:[{id:'doc',dataset:'source'}]},
  {...question,id:'archived-areas',saved_only:true}],answers:{
  'heating-areas':{value:{selections:{areas:{regions:[first]}}}},
  ordinary:{value:{use_estimate:true}},'archived-areas':{value:{selections:{areas:{regions:[first]}}}}
 }};
 global.fetch=async(url,options)=>{
  if(options?.method==='POST'){
   const body=JSON.parse(options.body);assert.equal(body.answers.length,1);writes++;
   state.answers['heating-areas']={value:body.answers[0].value};state.revision++;
   return {ok:true,json:async()=>({project:{...project(),revision:state.revision},form:structuredClone(state)})};
  }
  return {ok:true,json:async()=>structuredClone(state)};
 };
 function assertVisible(view,expected){
  assert.deepEqual(view.groups.value.flatMap(group=>group.questions.map(q=>q.id)),['heating-areas']);
  assert.deepEqual(view.savedQuestions.value.map(q=>q.id),['ordinary','archived-areas']);
  assert.deepEqual(view.value(question).selections.areas.regions,expected);
 }
 try{
  const scope=effectScope();scopes.push(scope);
  const view=scope.run(()=>Questions.setup({doc:project()},{emit:()=>{}}));await new Promise(resolve=>setImmediate(resolve));
  assertVisible(view,[first]);view.set(question,{selections:{areas:{regions:[first,second]}}});await view.save();
  assert.equal(writes,1);assertVisible(view,[first,second]);scope.stop();
  const reloadedScope=effectScope();scopes.push(reloadedScope);
  const reloaded=reloadedScope.run(()=>Questions.setup({doc:project()},{emit:()=>{}}));await new Promise(resolve=>setImmediate(resolve));
  assertVisible(reloaded,[first,second]);assert.equal(writes,1);
 }finally{for(const scope of scopes)scope.stop();global.fetch=old;}
});

test('manual devices retain multiple identities, decimal units and unknown parameters',()=>{
 const fields=[{id:'label',type:'text',label:'Zařízení',required:true,max_length:200},
  {id:'power_kw',type:'number',label:'Výkon',min:0,max:1000,integer:false,unit:'kW'},
  {id:'cop',type:'number',label:'COP',min:0,max:20,integer:false,unit:''}];
 const props=reactive({fields,selection:undefined});const writes=[];
 const editor=IntakeEquipment.setup(props,{emit:(name,value)=>{props.selection=value;writes.push(value);}});
 editor.change(0,'label','  Kotel v kotelně  ');editor.change(0,'power_kw','24,7');editor.add();
 assert.equal(equipmentReady(props.selection,fields),false);
 editor.change(1,'label','Záložní zdroj');assert.equal(equipmentReady(props.selection,fields),true);
 const saved=equipmentForSave(props.selection,fields);
 assert.equal(saved.equipment.length,2);assert.notEqual(saved.equipment[0].id,saved.equipment[1].id);
 assert.equal(saved.equipment[0].values.power_kw,24.7);assert.equal(saved.equipment[0].values.label,'Kotel v kotelně');
 assert.equal(Object.hasOwn(saved.equipment[0].values,'cop'),false);
 editor.change(0,'power_kw','-2');assert.equal(equipmentReady(props.selection,fields),false);
 const errors=[];compile(IntakeEquipment.template,{onError:e=>errors.push(e)});assert.deepEqual(errors,[]);
});

test('an inline label upload binds the new source and preserves another incomplete answer',async()=>{
 const old=global.fetch;const scope=effectScope();const posts=[];
 const question={id:'boiler',group:'heating',picker_fields:[{id:'source',dataset:'source',manual_available:true},
  {id:'devices',dataset:'equipment',when:['source','@manual'],equipment_fields:[{id:'label',type:'text',required:true,max_length:200}]}]};
 const form={available:true,project_id:'synthetic',revision:1,questionnaire_sha256:'guard',questions:[question,{id:'other',group:'dhw',picker_fields:[{id:'value',dataset:'power_kw',numeric_input:{min:1,max:99}}]}],gates:[],answers:{}};
 global.fetch=async(url,options)=>{
  if(!options?.method)return {ok:true,json:async()=>structuredClone(form)};
  posts.push({url,body:options.body});return {ok:true,json:async()=>({project:{...project(),revision:2},form:{...structuredClone(form),revision:2,questionnaire_sha256:'new-guard',audit_complete:false},attachments:[{asset_id:'new-label',pages:1,filename:'SYNTHETIC.png'}]})};
 };
 try{
  const view=scope.run(()=>Questions.setup({doc:project()},{emit:()=>{}}));await new Promise(r=>setImmediate(r));
  view.set(question,{selections:{source:'@manual',devices:{equipment:[{id:'one',values:{}}]}}});
  view.set(form.questions[1],{selections:{value:'incomplete'}});
  await view.uploadAttachment(question,{field_id:'source',files:[new File(['synthetic'],'SYNTHETIC.png',{type:'image/png'})]});
  assert.equal(posts.length,1);assert.match(posts[0].url,/questions\/boiler\/attachments$/);
  assert.equal(posts[0].body.get('revision'),'1');assert.equal(posts[0].body.get('field_id'),'source');
  assert.deepEqual(view.value(question),{selections:{source:'@source'},documents:{source:{asset_id:'new-label',page:1}}});
  assert.equal(view.value(form.questions[1]).selections.value,'incomplete');assert.equal(view.data.value.revision,2);assert.equal(view.error.value,'');
 }finally{scope.stop();global.fetch=old;}
});

test('switching a heat pump to a boiler removes COP and reveals only explicit auxiliaries',()=>{
 const fields=[{id:'kind',type:'choice',options:[{id:'heat_pump'},{id:'gas_boiler'}],required:true},
  {id:'cop',type:'number',min:0,max:20,when_any:[{kind:['heat_pump']}]},
  {id:'has_auxiliary',type:'choice',options:[{id:'yes'},{id:'no'}],when_any:[{kind:['gas_boiler']}]},
  {id:'auxiliary_power_w',type:'number',min:0,max:10000,when_any:[{kind:['gas_boiler'],has_auxiliary:['yes']}]}];
 const props=reactive({fields,selection:{equipment:[{id:'one',values:{kind:'heat_pump',cop:4}}]}});
 const view=IntakeEquipment.setup(props,{emit:(name,value)=>props.selection=value});
 view.change(0,'kind','gas_boiler');assert.equal(props.selection.equipment[0].values.cop,undefined);
 assert.deepEqual(equipmentFields(fields,props.selection.equipment[0].values).map(f=>f.id),['kind','has_auxiliary']);
 view.change(0,'has_auxiliary','yes');assert.equal(equipmentFields(fields,props.selection.equipment[0].values).at(-1).id,'auxiliary_power_w');
});

test('the first device inherits the selected source without a repeated picker; additional devices keep their types',()=>{
 const fields=[{id:'label',type:'text',required:true,max_length:200},{id:'kind',type:'choice',required:true,options:[{id:'district',label:'Dálkové teplo / předávací místo'},{id:'gas_boiler',label:'Kotel'}]}];
 const props=reactive({fields,defaultKind:'district',selection:undefined});
 const editor=IntakeEquipment.setup(props,{emit:(name,value)=>props.selection=value});
 assert.equal(editor.devices.value[0].values.kind,'district');assert.deepEqual(editor.editableFields(editor.devices.value[0],0).map(f=>f.id),['label']);
 assert.equal(editor.inheritedKindLabel.value,'Dálkové teplo / předávací místo');
 editor.change(0,'label','Předání tepla pro dům');assert.equal(equipmentReady(props.selection,fields),true);
 assert.equal(equipmentForSave(props.selection,fields).equipment[0].values.kind,'district');
 editor.add();assert.deepEqual(editor.editableFields(editor.devices.value[1],1).map(f=>f.id),['label','kind']);
 editor.change(1,'kind','gas_boiler');assert.equal(editor.devices.value[1].values.kind,'gas_boiler');
 props.selection={equipment:[{id:'saved-boiler',values:{kind:'gas_boiler',label:'Dříve zadaný kotel'}}]};
 assert.equal(editor.inheritsKind(editor.devices.value[0],0),false);assert.equal(editor.editableFields(editor.devices.value[0],0).some(f=>f.id==='kind'),true);
});

test('changing the parent heat source updates only its first matching device and prunes irrelevant performance data',()=>{
 const Closed=Questions.components.ClosedAnswer;
 const fields=[{id:'label',type:'text',max_length:200},{id:'kind',type:'choice',options:[{id:'heat_pump'},{id:'district'},{id:'gas_boiler'}]},
  {id:'cop',type:'number',when_any:[{kind:['heat_pump']}]},{id:'power_kw',type:'number',when_any:[{kind:['heat_pump','district','gas_boiler']}]}];
 const question={id:'heating',requirement_id:'heating.sources',picker_fields:[{id:'source_kind',dataset:'heating_source'},{id:'source',dataset:'source',manual_available:true},
  {id:'devices',dataset:'equipment',when:['source','@manual'],equipment_fields:fields}]};
 const original={equipment:[{id:'main',values:{label:'Hlavní zdroj',kind:'heat_pump',cop:4,power_kw:24}},{id:'backup',values:{kind:'gas_boiler',label:'Záloha',power_kw:10}}]};
 const props=reactive({question,catalogue:{},documents:[],answer:{selections:{source_kind:'heat_pump',source:'@manual',devices:original}}});
 const closed=Closed.setup(props,{emit:(name,value)=>props.answer=value});closed.changeChoice('source_kind','district');
 assert.equal(props.answer.selections.devices.equipment[0].values.kind,'district');assert.equal(props.answer.selections.devices.equipment[0].values.cop,undefined);
 assert.equal(props.answer.selections.devices.equipment[0].values.power_kw,24);assert.equal(props.answer.selections.devices.equipment[1].values.kind,'gas_boiler');
 assert.equal(original.equipment[0].values.kind,'heat_pump');assert.equal(original.equipment[0].values.cop,4);
 // A conflicting, explicitly different first device is retained for review rather than silently converted.
 props.answer={selections:{source_kind:'heat_pump',source:'@manual',devices:{equipment:[original.equipment[1]]}}};
 closed.changeChoice('source_kind','district');assert.equal(props.answer.selections.devices.equipment[0].values.kind,'gas_boiler');
});

test('the first-step technology inventory saves explicit unknowns and guards imported project identity',async()=>{
 const old=global.fetch,scope=effectScope(),posts=[],events=[];
 const initial={project_id:'synthetic',project_name:'SYNTHETIC',revision:1,schema_sha256:'tech-schema',categories:[{id:'heating',label:'Vytápění',kinds:[['gas_boiler','Plyn']]}],origins:{},total:1,
  value:{respondent_name:'',respondent_role:'',observed_on:null,assessment_state:'unknown',building_use:'',operation:'',responses:{heating:{presence:null,kinds:[],scope:'',notes:''}}}};
 global.fetch=async(url,options)=>{
  if(!options?.method)return {ok:true,json:async()=>structuredClone(initial)};
  const body=JSON.parse(options.body);posts.push(body);const value={...body};delete value.revision;delete value.schema_sha256;
  return {ok:true,json:async()=>({project:{...project(),revision:2},state:{...initial,revision:2,value}})};
 };
 try{
  const view=scope.run(()=>Technologies.setup({doc:project()},{emit:(...event)=>events.push(event)}));await new Promise(r=>setImmediate(r));
  assert.equal(view.changed.value,false);view.presence('heating','yes');view.kind('heating','gas_boiler',true);
  view.presence('heating','unknown');assert.deepEqual(view.draft.value.responses.heating.kinds,[]);
  view.draft.value.respondent_role='manager';await view.save();
  assert.equal(posts[0].responses.heating.presence,'unknown');assert.equal(posts[0].respondent_role,'manager');assert.equal(view.changed.value,false);
  const snapshot=JSON.stringify(view.draft.value);
  await view.importFile({target:{files:[{text:async()=>JSON.stringify({format:'rebuild-technology-inventory-v1',project_id:'wrong',schema_sha256:'tech-schema',value:initial.value})}],value:'file'}});
  assert.match(view.error.value,/nepatří/);assert.equal(JSON.stringify(view.draft.value),snapshot);
  const imported={format:'rebuild-technology-inventory-v1',project_id:'synthetic',schema_sha256:'tech-schema',value:structuredClone(initial.value)};
  imported.value.responses={};
  await view.importFile({target:{files:[{text:async()=>JSON.stringify(imported)}],value:'file'}});
  assert.match(view.error.value,/neúplný/);assert.equal(JSON.stringify(view.draft.value),snapshot);
  imported.value=structuredClone(initial.value);imported.value.respondent_name='Správce po obhlídce';imported.value.responses.heating.presence='yes';
  imported.value.responses.heating.kinds=['gas_boiler'];
  await view.importFile({target:{files:[{text:async()=>JSON.stringify(imported)}],value:'file'}});
  assert.equal(view.error.value,'');assert.equal(view.changed.value,true);assert.equal(posts.length,1);
  await view.save();assert.equal(posts.length,2);assert.equal(posts[1].responses.heating.presence,'yes');
  const errors=[];compile(Technologies.template,{onError:error=>errors.push(error)});assert.deepEqual(errors,[]);
 }finally{scope.stop();global.fetch=old;}
});

test('the visible estimate action keeps manual lighting inputs and can be toggled off without losing them',()=>{
 const Closed=Questions.components.ClosedAnswer;
 const question={id:'lights',requirement_id:'lighting.installed',estimate_allowed:true,picker_fields:[{id:'source',dataset:'source',manual_available:true},
  {id:'devices',dataset:'equipment',when:['source','@manual'],equipment_fields:[{id:'label',type:'text',required:true,max_length:200},{id:'kind',type:'choice',required:true,options:[{id:'led_strip'}]},
   {id:'led_power_w_m',type:'number',min:0,max:1000,when_any:[{kind:['led_strip']}]}]}]};
 const initial={selections:{source:'@manual',devices:{equipment:[{id:'strip',values:{kind:'led_strip',led_power_w_m:'8,5'}}]}}};
 const props=reactive({question,catalogue:{},documents:[],answer:structuredClone(initial)});
 const closed=Closed.setup(props,{emit:(name,value)=>props.answer=value});
 assert.match(Closed.template,/<button[^>]+@click="toggleEstimate">Odhadni<\/button>/);
 closed.toggleEstimate();assert.equal(props.answer.use_estimate,true);assert.deepEqual(JSON.parse(JSON.stringify(props.answer.known_answer)),initial);
 assert.equal(closed.fields.value.some(field=>field.dataset==='equipment'),true);
 closed.changeChoice('devices',{equipment:[{id:'strip',values:{kind:'led_strip',led_power_w_m:'9,5'}}]});
 assert.equal(props.answer.use_estimate,true);assert.equal(props.answer.known_answer.selections.devices.equipment[0].values.led_power_w_m,'9,5');
 closed.toggleEstimate();assert.equal(props.answer.use_estimate,undefined);assert.equal(props.answer.selections.devices.equipment[0].values.led_power_w_m,'9,5');
 const errors=[];compile(Closed.template,{onError:error=>errors.push(error)});assert.deepEqual(errors,[]);
});

test('an explicit lighting estimate saves known decimal parameters while leaving required unknowns unresolved',async()=>{
 const old=global.fetch,scope=effectScope(),posts=[];
 const question={id:'lights',group:'lighting',estimate_allowed:true,picker_fields:[{id:'source',dataset:'source',manual_available:true},{id:'devices',dataset:'equipment',when:['source','@manual'],
  equipment_fields:[{id:'label',type:'text',required:true,max_length:200},{id:'kind',type:'choice',required:true,options:[{id:'led_strip'}]},
   {id:'power',type:'number',min:0,max:100,when_any:[{kind:['led_strip']}]}]}]};
 const form={available:true,project_id:'synthetic',revision:1,questionnaire_sha256:'guard',questions:[question],gates:[],answers:{}};
 global.fetch=async(url,options)=>{
  if(!options?.method)return {ok:true,json:async()=>structuredClone(form)};
  const body=JSON.parse(options.body);posts.push(body);return {ok:true,json:async()=>({project:{...project(),revision:2},form:{...form,revision:2,answers:{lights:{value:body.answers[0].value}}}})};
 };
 try{
  const view=scope.run(()=>Questions.setup({doc:project()},{emit:()=>{}}));await new Promise(r=>setImmediate(r));
  const known={selections:{source:'@manual',devices:{equipment:[{id:'strip',values:{kind:'led_strip',power:'8,5'}}]}}};
  view.set(question,known);assert.equal(view.ready.value,false);
  view.set(question,{use_estimate:true,known_answer:known});assert.equal(view.ready.value,true);await view.save();
  assert.equal(posts[0].answers[0].value.known_answer.selections.devices.equipment[0].values.power,8.5);
  view.set(question,{use_estimate:true,known_answer:{selections:{source:'@manual',devices:{equipment:[{id:'strip',values:{kind:'led_strip',power:'není určeno'}}]}}}});
  assert.equal(view.ready.value,true);await view.save();assert.equal(posts[1].answers[0].value.known_answer.selections.devices.equipment[0].values.power,'není určeno');
  view.set(question,{use_estimate:true,known_answer:{selections:{source:'@manual',devices:{equipment:[{id:'strip',values:{kind:'led_strip',power:'invalid'}}]}}}});
  assert.equal(view.ready.value,false);
 }finally{scope.stop();global.fetch=old;}
});

test('a building map click saves immediately, records pending work and persists its exact point',async()=>{
 const old=global.fetch,scope=effectScope(),posts=[],events=[];
 const props=reactive({doc:{...project(),settings:{latitude:49.8,longitude:15.3}},disabled:false});
 global.fetch=async(url,options)=>{const body=JSON.parse(options.body);posts.push(body);return {ok:true,json:async()=>({...props.doc,revision:2,intake_flow:{location:{address:body.address,latitude:body.latitude,longitude:body.longitude,asset_id:'map-source'}}})};};
 try{
  const view=scope.run(()=>Location.setup(props,{emit:(name,value)=>{events.push([name,value]);if(name==='saved')props.doc=value;}}));
  view.address.value='SYNTHETIC building';view.imageReady.value=true;
  await view.selectPoint({detail:0,currentTarget:{getBoundingClientRect:()=>({left:0,top:0,width:600,height:600})}});await nextTick();
  assert.equal(posts.length,1);assert.equal(posts[0].latitude,49.8);assert.equal(posts[0].longitude,15.3);
  assert.equal(view.changed.value,false);assert.equal(props.doc.intake_flow.location.asset_id,'map-source');
  assert.ok(events.some(([name,value])=>name==='pending'&&value===true));assert.ok(events.some(([name,value])=>name==='pending'&&value===false));
 }finally{scope.stop();global.fetch=old;}
});

test('failed map saves retain the exact draft point and prevent workflow navigation',async()=>{
 const old=global.fetch,scope=effectScope(),flowScope=effectScope();
 global.fetch=async()=>({ok:false,json:async()=>({detail:'SYNTHETIC save failed'})});
 try{
  const view=scope.run(()=>Location.setup({doc:{...project(),settings:{latitude:49.8,longitude:15.3}}},{emit:()=>{}}));view.imageReady.value=true;
  await view.selectPoint({detail:0,currentTarget:{getBoundingClientRect:()=>({left:0,top:0,width:600,height:600})}});
  assert.equal(view.point.value.latitude,49.8);assert.equal(view.changed.value,true);assert.match(view.error.value,/save failed/);
  global.fetch=async()=>({ok:true,json:async()=>sourceState()});
  const flow=flowScope.run(()=>Flow.setup({doc:project(),jobs:[],initialStep:'sources'},{emit:()=>{}}));await new Promise(r=>setImmediate(r));
  flow.locationPending.value=true;await flow.go(1);assert.equal(flow.phase.value,0);assert.match(flow.error.value,/polohy/);assert.equal(flow.uploadDisabled.value,true);
 }finally{scope.stop();flowScope.stop();global.fetch=old;}
});

test('opening an empty manual form does not block processing and an incomplete saved edit stays protected',async()=>{
 const old=global.fetch,scope=effectScope(),events=[];
 const question={id:'lights',part:'Osvětlení společných prostor',group:'lighting',picker_fields:[{id:'source',dataset:'source',manual_available:true},
  {id:'devices',dataset:'equipment',when:['source','@manual'],equipment_fields:[{id:'label',label:'Označení',type:'text',required:true,max_length:200}]}]};
 const form={available:true,project_id:'synthetic',revision:1,questionnaire_sha256:'guard',questions:[question],gates:[],answers:{}};
 global.fetch=async()=>({ok:true,json:async()=>structuredClone(form)});
 try{
  const view=scope.run(()=>Questions.setup({doc:project()},{emit:(name,value)=>events.push([name,value])}));await new Promise(r=>setImmediate(r));
  view.set(question,{selections:{source:'@manual'}});await nextTick();
  assert.deepEqual(view.pending.value,[]);assert.equal(view.ready.value,false);assert.deepEqual(view.blockedAnswers.value,[]);
  view.set(question,{selections:{source:'@manual',devices:{equipment:[{id:'one',values:{}}]}}});await nextTick();
  assert.deepEqual(view.pending.value,[]);assert.ok(!events.some(([name,value])=>name==='pending'&&value));
  view.data.value={...view.data.value,answers:{lights:{value:{document:{asset_id:'saved-source',page:1}}}}};await nextTick();
  assert.deepEqual(view.pending.value,['lights']);assert.equal(view.blockedAnswers.value[0].label,'Osvětlení společných prostor');
  assert.match(view.blockedAnswers.value[0].messages[0],/Označení.*povinný/);
  assert.equal(view.data.value.answers.lights.value.document.asset_id,'saved-source');
 }finally{scope.stop();global.fetch=old;}
});

test('unknown device numbers preserve their input without requesting estimates and invalid numbers name the blocked field',async()=>{
 const old=global.fetch,scope=effectScope(),posts=[];
 const fields=[{id:'label',label:'Označení',type:'text',required:true,max_length:200},{id:'kind',label:'Druh',type:'choice',required:true,options:[{id:'radiator'}]},
  {id:'count',label:'Počet',type:'number',min:1,max:10000,integer:true},{id:'power',label:'Tepelný výkon',type:'number',min:0,max:1000,unit:'kW'}];
 const question={id:'radiators',part:'Radiátory v bytech',group:'heating',picker_fields:[{id:'source',dataset:'source',manual_available:true},
  {id:'devices',dataset:'equipment',when:['source','@manual'],equipment_fields:fields}]};
 const form={available:true,project_id:'synthetic',revision:1,questionnaire_sha256:'guard',questions:[question],gates:[],answers:{}};
 global.fetch=async(url,options)=>{if(!options?.method)return {ok:true,json:async()=>structuredClone(form)};
  const body=JSON.parse(options.body);posts.push(body);return {ok:true,json:async()=>({project:{...project(),revision:2},form:{...form,revision:2,answers:{radiators:{value:body.answers[0].value}}}})};};
 try{
  const view=scope.run(()=>Questions.setup({doc:project()},{emit:()=>{}}));await new Promise(r=>setImmediate(r));
  const value={selections:{source:'@manual',devices:{equipment:[{id:'one',values:{label:'Radiátor',kind:'radiator',count:'-',power:'není určeno'}}]}}};
  view.set(question,value);assert.equal(view.ready.value,true);await view.save();
  assert.equal(posts[0].answers[0].value.selections.devices.equipment[0].values.count,'-');
  assert.equal(posts[0].answers[0].value.selections.devices.equipment[0].values.power,'není určeno');
  assert.equal(posts[0].answers[0].value.use_estimate,undefined);
  view.set(question,{selections:{source:'@manual',devices:{equipment:[{id:'one',values:{label:'Radiátor',kind:'radiator',count:'1,5'}}]}}});
  assert.equal(view.ready.value,false);assert.match(view.blockedAnswers.value[0].messages[0],/Počet.*celé číslo/);
  assert.equal(view.blockedAnswers.value[0].label,'Radiátory v bytech');await view.save();assert.equal(posts.length,1);
 }finally{scope.stop();global.fetch=old;}
});
