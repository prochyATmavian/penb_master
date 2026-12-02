"""Our prepared-input UI/controller, independent of vendor UI and annual math.

The JS controller is executed in Node with fake HTTP responses. These tests
verify source/identity/revision transport, never a PENB numerical acceptance.
"""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'web/penb-prepared-input.js'
NODE = shutil.which('node')


@pytest.fixture
def js():
    if not NODE:
        pytest.skip('Node is unavailable')
    prefix = r'''
import fs from 'node:fs';
import assert from 'node:assert/strict';
const source=fs.readFileSync(MODULE,'utf8').replace(/^import \{reactive,computed,watch,onUnmounted\} from 'vue';\n/,`const reactive=v=>v;const computed=f=>({get value(){return f();}});const watch=()=>{};const onUnmounted=()=>{};`);
const api=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const {PREPARED_INPUT_SCHEMA,parsePreparedInput,validatePreparedInput,createPreparedInputSession}=api;
const clone=v=>JSON.parse(JSON.stringify(v));
const sampleDoc=()=>({id:'synthetic-A',name:'SYNTHETIC frontend transport only',revision:3,
 rooms:[{id:'Z1',polygon:[[0,0],[2,0],[2,2],[0,2]],openings:[{id:'O1',kind:'window'}]}],thermal_zones:null,
 evidence:[{id:'src1',pages:2,sha256:'a'.repeat(64)},{id:'generated1',generated:true,pages:1}]});
const sample=()=>({schema_version:PREPARED_INPUT_SCHEMA,project_id:'synthetic-A',revision:3,
 inputs:[{key:'identity',status:'documented',basis:'document',source_refs:[{asset_id:'src1',page:1}],
 source_note:'Synthetic transfer fixture; no real property or normative correctness asserted.',
 uncertainty:'Not assessed by this UI test.',next_action:'Validate inputs in our own backend.',availability:'available',
 value:{address:'SYNTHETIC',building_identifier:'synthetic-A',scope:'whole_building',calculation:{address:'SYNTHETIC'}}}],
 pipeline_request:{legal_scope:{building_id:'synthetic-A',purpose:'voluntary'},measures_package:null}});
const response=data=>({ok:true,json:async()=>data});
function harness(change={}){
 let doc=sampleDoc(),dirty=false;const state={},calls=[],emits=[],jobs=[];
 const h={get doc(){return doc;},set doc(v){doc=v;},get dirty(){return dirty;},set dirty(v){dirty=v;},state,calls,emits,jobs};
 const controller=createPreparedInputSession({getDoc:()=>doc,isDirty:()=>dirty,state,
 emitChanged:d=>{emits.push(d);doc=d;controller.sync();},emitStarted:j=>jobs.push(j),fetcher:async(url,options)=>{
  const payload=JSON.parse(options.body);calls.push({url,options,payload});
  if(change.fetch)return await change.fetch(url,payload,h);
  if(url.endsWith('/penb/inputs'))return response({...clone(doc),revision:doc.revision+1,penb:{engine:'custom',goal_enabled:true,inputs:payload.inputs}});
  if(url.endsWith('/pipeline/preview'))return response({project_id:doc.id,revision:doc.revision,preview_sha256:'b'.repeat(64),ready_to_calculate:true,operand_source_binding_verified:true,legal_binding:{assessment_binding_verified:true},blockers:[],questions:[]});
  if(url.endsWith('/pipeline/run'))return response({id:'job1',project_id:doc.id,revision:doc.revision,kind:'penb-pipeline',status:'queued'});
  throw Error('Unexpected route '+url);
 }});h.controller=controller;return h;
}
'''.replace('MODULE', json.dumps(str(MODULE)))
    def run(script):
        result = subprocess.run([NODE, '--input-type=module', '-e', prefix + '\n' + script], text=True,
                                capture_output=True, cwd=ROOT, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout
    return run


def test_canonical_group_keys_match_existing_backend():
    from backend.penb import INDEX
    source = MODULE.read_text()
    assert set(INDEX) == {'identity','purpose','geometry','reference_area','zones','opaque','openings','bridges',
        'boundaries','shading','climate','profiles','heating','cooling','ventilation','humidity','dhw','lighting','renewables','alternatives'}
    for key in INDEX:
        assert key + ':' in source


def test_selection_is_read_only_then_save_preview_and_run_only_our_backend(js):
    js(r'''
const h=harness();const s=h.controller.loadText(JSON.stringify(sample()),'test.json');
assert.equal(h.calls.length,0);assert.equal(s.groupCount,1);assert.equal(h.state.phase,'review');
await h.controller.save();assert.equal(h.calls.length,1);assert.equal(h.doc.revision,4);
assert.equal(h.state.phase,'saved');assert.equal(h.state.savedRevision,4);assert.equal(h.emits.length,1);
assert.deepEqual(h.calls[0].payload,{revision:3,engine:'custom',goal_enabled:true,inputs:sample().inputs});
await h.controller.preview();assert.equal(h.calls[1].payload.configuration,null);assert.equal(h.calls[1].payload.revision,4);
await h.controller.run();assert.equal(h.calls[2].url,'/api/projects/synthetic-A/penb/pipeline/run');
assert.deepEqual(h.calls[2].payload,{...h.calls[1].payload,preview_sha256:'b'.repeat(64)});
assert.equal(h.jobs.length,1);assert.equal(h.state.phase,'started');
assert(h.calls.every(c=>c.options.method==='POST'&&c.url.startsWith('/api/projects/synthetic-A/penb/')));
assert.equal(h.controller.snapshot().revision,3); // original incoming source remains unchanged
''')


def test_progressive_identity_intake_works_before_geometry_exists(js):
    js(r'''
const h=harness();h.doc={...h.doc,rooms:[],thermal_zones:[]};const p=sample();delete p.pipeline_request;
h.controller.loadText(JSON.stringify(p));assert.equal(h.state.summary.zoneCount,0);await h.controller.save();
assert.equal(h.doc.revision,4);await assert.rejects(()=>h.controller.preview(),/legal_scope/);
assert.equal(h.calls.length,1);
''')


def test_empty_derived_array_uses_existing_source_rooms(js):
    js(r'''
const d=sampleDoc();d.thermal_zones=[];assert.equal(validatePreparedInput(sample(),d).summary.zoneCount,1);
''')


@pytest.mark.parametrize('raw', ['{"x":1,"x":2}', '{"a":1,"\\u0061":2}', '{"x":1e999}',
    '{"x":NaN}', '{"x":Infinity}', '{"x":01}', '[1,]', '{"a":1,}', 'true false'])
def test_ambiguous_or_nonfinite_json_is_rejected(js, raw):
    js('assert.throws(()=>parsePreparedInput('+json.dumps(raw)+'));')


def test_parser_accepts_real_json_strings_and_rejects_oversize_and_depth(js):
    js(r'''
const raw=String.raw`{"s":"line\nquote\"slash\\","n":-1.25e-3,"a":[true,false,null]}`;
assert.deepEqual(clone(parsePreparedInput(raw)),JSON.parse(raw));
assert.throws(()=>parsePreparedInput('['.repeat(130)+'0'+']'.repeat(130)),/vnořen/);
assert.throws(()=>parsePreparedInput(' '.repeat(api.PREPARED_INPUT_MAX_BYTES+1)),/40 MiB/);
''')


@pytest.mark.parametrize('mutation', [
    "p.schema_version='deksoft-prepared/v1'", "p.project_id='other'", "p.revision=2", "p.revision=true",
    "p.configuration={}", "p.expected_vendor_total=123", "p.inputs.push(clone(p.inputs[0]))",
    "p.inputs[0].key='made_up'", "p.inputs[0].approved=true", "p.inputs[0].source_refs[0].asset_id='absent'",
    "p.inputs[0].source_refs[0].asset_id='generated1'", "p.inputs[0].source_refs[0].page=3",
    "p.inputs[0].status='assumed'", "p.inputs[0].uncertainty=' '", "p.inputs[0].value.calculation.address=NaN",
    "p.pipeline_request.configuration={}", "p.pipeline_request.preview_sha256='b'.repeat(64)",
    "p.pipeline_request.legal_scope.building_id='other'", "p.pipeline_request.active_systems={}",
])
def test_invalid_prepared_case_cannot_reach_a_post(js, mutation):
    js('const h=harness(),p=sample();'+mutation+';assert.throws(()=>validatePreparedInput(p,h.doc));assert.equal(h.calls.length,0);')


def test_unknown_null_and_explicit_absence_remain_distinct(js):
    js(r'''
const d=sampleDoc(),p=sample();p.inputs=[{key:'cooling',status:'unknown',value:null,basis:'unknown',uncertainty:'Unknown data.',next_action:'Ask specialist.'}];
assert.equal(validatePreparedInput(p,d).prepared.inputs[0].value,null);
p.inputs[0].value=0;assert.throws(()=>validatePreparedInput(p,d),/null/);
p.inputs[0]={key:'cooling',status:'not_applicable',value:null,source_note:'Specialist explicitly confirmed no cooling system.',uncertainty:'Explicit absence.',next_action:'Keep evidence.'};
assert.equal(validatePreparedInput(p,d).prepared.inputs[0].status,'not_applicable');
p.inputs[0].source_note=' ';assert.throws(()=>validatePreparedInput(p,d),/zdůvodnění/);
''')


@pytest.mark.parametrize('entry', [
    "{key:'zones',value:{assignments:[{zone_id:'missing'}]}}",
    "{key:'zones',value:{assignments:[{zone_id:'Z1'}],calculation:{zones:{missing:{}}}}}",
    "{key:'opaque',value:{constructions:[{zone_ids:['missing']}]}}",
    "{key:'openings',value:{types:[{opening_ids:['missing']}]}}",
])
def test_missing_zone_or_opening_references_are_blocked(js, entry):
    js('const p=sample();p.inputs[0]={...p.inputs[0],...'+entry+'};assert.throws(()=>validatePreparedInput(p,sampleDoc()));')


def test_dirty_or_stale_data_never_posts_and_bad_new_file_discards_old_candidate(js):
    js(r'''
const h=harness();h.controller.loadText(JSON.stringify(sample()));h.dirty=true;
await assert.rejects(()=>h.controller.save(),/uložte/);assert.equal(h.calls.length,0);
h.dirty=false;h.doc={...h.doc,revision:4};h.controller.sync();await assert.rejects(()=>h.controller.save());
assert.equal(h.calls.length,0);assert.equal(h.state.phase,'stale');
h.doc=sampleDoc();h.controller.loadText(JSON.stringify(sample()));
assert.throws(()=>h.controller.loadText('{"bad":true}'));assert.equal(h.controller.snapshot(),null);
await assert.rejects(()=>h.controller.save());assert.equal(h.calls.length,0);
''')


def test_asset_content_or_geometry_change_without_revision_also_blocks(js):
    js(r'''
for(const change of [d=>d.evidence[0].sha256='changed',d=>d.rooms[0].polygon[0][0]=99]){
 const h=harness();h.controller.loadText(JSON.stringify(sample()));change(h.doc);
 await assert.rejects(()=>h.controller.save(),/změnily/);assert.equal(h.calls.length,0);
}
''')


def test_project_switch_during_save_does_not_apply_returned_doc(js):
    js(r'''
let resolve;const h=harness({fetch:async(url,payload)=>await new Promise(r=>{resolve=()=>r(response({...sampleDoc(),revision:4,penb:{engine:'custom',goal_enabled:true,inputs:payload.inputs}}));})});
h.controller.loadText(JSON.stringify(sample()));const waiting=h.controller.save();
h.doc={...sampleDoc(),id:'different'};h.controller.sync();resolve();await assert.rejects(()=>waiting,/Během/);
assert.equal(h.emits.length,0);assert.equal(h.doc.id,'different');assert.equal(h.state.phase,'stale');
''')


@pytest.mark.parametrize('mutation', ["saved.id='different'", "saved.revision=3", "saved.penb.engine='deksoft'",
    "saved.penb.inputs=[]", "saved.penb.inputs[0].value.calculation.address='altered'"])
def test_wrong_or_altered_save_readback_is_not_accepted(js, mutation):
    js(r'''
const h=harness({fetch:async(url,payload)=>{const saved={...clone(sampleDoc()),revision:4,penb:{engine:'custom',goal_enabled:true,inputs:clone(payload.inputs)}};MUTATION;return response(saved);}});
h.controller.loadText(JSON.stringify(sample()));await assert.rejects(()=>h.controller.save());assert.equal(h.emits.length,0);
'''.replace('MUTATION', mutation))


def test_save_readback_accepts_backend_default_fields_and_key_reordering(js):
    js(r'''
const h=harness({fetch:async(url,payload)=>{const normalized=payload.inputs.map(i=>({...i,source_refs:i.source_refs.map(r=>({page:r.page??1,asset_id:r.asset_id}))}));
 return response({...sampleDoc(),revision:4,penb:{engine:'custom',goal_enabled:true,inputs:normalized}});}});
h.controller.loadText(JSON.stringify(sample()));await h.controller.save();assert.equal(h.emits.length,1);
''')


@pytest.mark.parametrize('mutation', ["preview.project_id='different'", "preview.revision=3", "preview.preview_sha256='wrong'",
    "preview.operand_source_binding_verified=false", "preview.legal_binding.assessment_binding_verified=false"])
def test_wrong_preview_is_not_reused_for_run(js, mutation):
    js(r'''
const h=harness();h.controller.loadText(JSON.stringify(sample()));await h.controller.save();
const defaultFetch=h.controller;const h2=h; // fetch callback below is installed in a new saved harness
const bad=harness({fetch:async(url,payload)=>{
 if(url.endsWith('/inputs'))return response({...sampleDoc(),revision:4,penb:{engine:'custom',goal_enabled:true,inputs:payload.inputs}});
 const preview={project_id:'synthetic-A',revision:4,preview_sha256:'b'.repeat(64),ready_to_calculate:true,operand_source_binding_verified:true,legal_binding:{assessment_binding_verified:true}};
 MUTATION;return response(preview);
}});bad.controller.loadText(JSON.stringify(sample()));await bad.controller.save();
await assert.rejects(()=>bad.controller.preview());await assert.rejects(()=>bad.controller.run());assert.equal(bad.calls.length,2);
'''.replace('MUTATION', mutation))


def test_blocked_preview_cannot_be_promoted_by_mutating_visible_state(js):
    js(r'''
const h=harness({fetch:async(url,payload)=>url.endsWith('/inputs')?response({...sampleDoc(),revision:4,penb:{engine:'custom',goal_enabled:true,inputs:payload.inputs}}):response({project_id:'synthetic-A',revision:4,preview_sha256:'b'.repeat(64),ready_to_calculate:false,blockers:[{scope:'engine',reason:'Unsupported method'}]})});
h.controller.loadText(JSON.stringify(sample()));await h.controller.save();await h.controller.preview();
h.state.preview.ready_to_calculate=true;await assert.rejects(()=>h.controller.run());assert.equal(h.calls.length,2);
''')


def test_run_uses_the_pinned_request_and_hash_then_requires_a_new_preview(js):
    js(r'''
const h=harness();h.controller.loadText(JSON.stringify(sample()));await h.controller.save();await h.controller.preview();
h.state.preview.preview_sha256='f'.repeat(64);await h.controller.run();
assert.equal(h.calls[2].payload.preview_sha256,'b'.repeat(64));
await assert.rejects(()=>h.controller.run());assert.equal(h.calls.length,3);
''')


def test_revision_change_after_preview_and_wrong_run_response_are_rejected(js):
    js(r'''
const h=harness();h.controller.loadText(JSON.stringify(sample()));await h.controller.save();await h.controller.preview();h.doc={...h.doc,revision:5};h.controller.sync();
await assert.rejects(()=>h.controller.run());assert.equal(h.calls.length,2);
const wrong=harness({fetch:async(url,payload)=>{
 if(url.endsWith('/inputs'))return response({...sampleDoc(),revision:4,penb:{engine:'custom',goal_enabled:true,inputs:payload.inputs}});
 if(url.endsWith('/preview'))return response({project_id:'synthetic-A',revision:4,preview_sha256:'b'.repeat(64),ready_to_calculate:true,operand_source_binding_verified:true,legal_binding:{assessment_binding_verified:true}});
 return response({id:'badjob',project_id:'other',revision:4,kind:'penb-pipeline'});
}});wrong.controller.loadText(JSON.stringify(sample()));await wrong.controller.save();await wrong.controller.preview();
await assert.rejects(()=>wrong.controller.run());assert.equal(wrong.jobs.length,0);
''')


def test_component_file_read_races_do_not_replace_the_latest_candidate(js):
    js(r'''
const props={doc:sampleDoc(),dirty:false},ui=api.PenbPreparedInput.setup(props,{emit(){}});
let firstResolve;const first={target:{files:[{name:'older.json',size:50,text:()=>new Promise(r=>{firstResolve=r;})}],value:'file'}};
const older=ui.upload(first);assert.equal(ui.state.loadingFile,true);assert.equal(ui.canSave.value,false);
await ui.upload({target:{files:[{name:'latest.json',size:50,text:async()=>JSON.stringify(sample())}],value:'file'}});
assert.equal(ui.state.filename,'latest.json');firstResolve(JSON.stringify(sample()));await older;
assert.equal(ui.state.filename,'latest.json');assert.equal(ui.state.phase,'review');
''')


def test_component_project_switch_during_file_read_does_not_accept_it(js):
    js(r'''
const props={doc:sampleDoc(),dirty:false},ui=api.PenbPreparedInput.setup(props,{emit(){}});
let resolve;const loading=ui.upload({target:{files:[{name:'old-project.json',size:50,text:()=>new Promise(r=>{resolve=r;})}],value:'file'}});
props.doc={...sampleDoc(),id:'different'};resolve(JSON.stringify(sample()));await loading;
assert.equal(ui.state.summary,null);assert.equal(ui.state.phase,'empty');assert.equal(ui.canSave.value,false);assert.match(ui.state.error,/změnil/);
''')


def test_component_bad_file_clears_previous_valid_candidate_before_loading(js):
    js(r'''
const props={doc:sampleDoc(),dirty:false},ui=api.PenbPreparedInput.setup(props,{emit(){}});
await ui.upload({target:{files:[{name:'valid.json',size:50,text:async()=>JSON.stringify(sample())}],value:'file'}});assert.equal(ui.canSave.value,true);
await ui.upload({target:{files:[{name:'invalid.json',size:50,text:async()=>'{bad json'}],value:'file'}});
assert.equal(ui.state.summary,null);assert.equal(ui.canSave.value,false);assert(ui.state.error);
''')


ACTIVE_TRANSPORT_FIXTURE = r'''
// These are UI transport witnesses; the real typed API has separate tests.
function activeSample(){const p=sample();p.inputs[0].key='heating';p.inputs[0].value={pipeline_systems:{chp:{actual:{physical_input_sha256:'a'.repeat(64),services_sha256:'b'.repeat(64),profile:{thermal_output_kw:60,source_basis:{title:'Explicit synthetic source'},points:[1,2,3]}}}}};return p;}
function preparedResponse(doc,inputs){
 const rows=clone(inputs);for(const family of ['ahu','chp'])for(const row of rows)for(const profile of Object.values(row.value?.pipeline_systems?.[family]||{})){profile.physical_input_sha256='c'.repeat(64);profile.services_sha256='d'.repeat(64);}
 return {project_id:doc.id,expected_revision:doc.revision,expected_stored_revision:doc.revision+1,configuration:{revision:doc.revision,engine:'custom',goal_enabled:true,inputs:rows},project_saved:false,annual_calculation_performed:false,numeric_equipment_schedules_and_source_operands_unchanged:true,can_issue:false};
}
'''


def test_active_input_prepares_origin_only_then_saves_once(js):
    js(ACTIVE_TRANSPORT_FIXTURE + r'''
const p=activeSample(),h=harness({fetch:async(url,payload,h)=>{
 if(url.endsWith('/prepare-active-inputs'))return response(preparedResponse(h.doc,payload.inputs));
 if(url.endsWith('/inputs'))return response({...clone(h.doc),revision:4,penb:{engine:'custom',goal_enabled:true,inputs:payload.inputs}});
 throw Error('Unexpected request');
}});h.controller.loadText(JSON.stringify(p));assert.equal(h.calls.length,0);await h.controller.save();
assert.equal(h.calls.length,2);assert(h.calls[0].url.endsWith('/prepare-active-inputs'));assert(h.calls[1].url.endsWith('/inputs'));
assert.deepEqual(h.calls[0].payload.legal_scope,p.pipeline_request.legal_scope);assert.equal(h.doc.revision,4);
assert.equal(h.calls[1].payload.inputs[0].value.pipeline_systems.chp.actual.physical_input_sha256,'c'.repeat(64));
assert.deepEqual(h.calls[1].payload.inputs[0].value.pipeline_systems.chp.actual.profile,p.inputs[0].value.pipeline_systems.chp.actual.profile);
assert.deepEqual(h.controller.snapshot(),p);assert.equal(h.emits.length,1);assert.equal(h.jobs.length,0);
''')


def test_partial_update_rebinds_existing_active_source_without_losing_it(js):
    js(ACTIVE_TRANSPORT_FIXTURE + r'''
const old=activeSample().inputs[0],h=harness({fetch:async(url,payload,h)=>{
 if(url.endsWith('/prepare-active-inputs'))return response(preparedResponse(h.doc,[...payload.inputs,old]));
 return response({...clone(h.doc),revision:4,penb:{engine:'custom',goal_enabled:true,inputs:payload.inputs}});
}});h.doc.penb={inputs:[clone(old)]};h.controller.loadText(JSON.stringify(sample()));await h.controller.save();
assert.equal(h.calls.length,2);assert.deepEqual(h.calls[1].payload.inputs.map(r=>r.key),['identity','heating']);
assert.equal(h.calls[1].payload.inputs[1].value.pipeline_systems.chp.actual.physical_input_sha256,'c'.repeat(64));
''')


@pytest.mark.parametrize('mutation', [
    "v.project_id='other'", "v.expected_revision=2", "v.expected_stored_revision=5",
    "v.project_saved=true", "v.annual_calculation_performed=true", "v.can_issue=true",
    "v.numeric_equipment_schedules_and_source_operands_unchanged=false",
    "v.configuration.engine='energyplus'", "v.configuration.goal_enabled=false",
    "v.configuration.inputs[0].source_refs[0].asset_id='generated1'",
    "v.configuration.inputs[0].value.pipeline_systems.chp.actual.profile.thermal_output_kw=61",
    "v.configuration.inputs[0].value.pipeline_systems.chp.actual.profile.points[1]=99",
    "v.configuration.inputs[0].value.pipeline_systems.chp.actual.profile.source_basis.title='Changed source'",
    "v.configuration.inputs[0].value.pipeline_systems.chp.actual.physical_input_sha256='bad'",
    "v.configuration.inputs[0].value.pipeline_systems.chp.actual.undeclared_choice='new'",
    "v.configuration.inputs.push(clone(v.configuration.inputs[0]))",
    "v.configuration.inputs=[]",
])
def test_active_preparation_cannot_change_equipment_sources_or_context(js, mutation):
    js(ACTIVE_TRANSPORT_FIXTURE + r'''
const h=harness({fetch:async(url,payload,h)=>{assert(url.endsWith('/prepare-active-inputs'));const v=preparedResponse(h.doc,payload.inputs);MUTATION;return response(v);}});
h.controller.loadText(JSON.stringify(activeSample()));await assert.rejects(()=>h.controller.save());
assert.equal(h.calls.length,1);assert.equal(h.emits.length,0);assert.equal(h.doc.revision,3);
'''.replace('MUTATION', mutation))


def test_active_save_requires_supplied_legal_scope_without_guessing(js):
    js(ACTIVE_TRANSPORT_FIXTURE + r'''
const p=activeSample();delete p.pipeline_request;const h=harness();h.controller.loadText(JSON.stringify(p));
await assert.rejects(()=>h.controller.save(),/legal_scope/);assert.equal(h.calls.length,0);
''')


def test_switch_during_active_preparation_never_submits_a_save(js):
    js(ACTIVE_TRANSPORT_FIXTURE + r'''
let finish;const h=harness({fetch:async(url,payload,h)=>{assert(url.endsWith('/prepare-active-inputs'));const v=preparedResponse(h.doc,payload.inputs);return new Promise(resolve=>{finish=()=>resolve(response(v));});}});
h.controller.loadText(JSON.stringify(activeSample()));const pending=h.controller.save();h.doc={...h.doc,id:'other'};h.controller.sync();finish();
await assert.rejects(()=>pending,/změnil/);assert.equal(h.calls.length,1);assert.equal(h.emits.length,0);
''')


def test_active_save_checks_the_single_prepared_revision(js):
    js(ACTIVE_TRANSPORT_FIXTURE + r'''
const h=harness({fetch:async(url,payload,h)=>url.endsWith('/prepare-active-inputs')?response(preparedResponse(h.doc,payload.inputs)):response({...clone(h.doc),revision:5,penb:{engine:'custom',goal_enabled:true,inputs:payload.inputs}})});
h.controller.loadText(JSON.stringify(activeSample()));await assert.rejects(()=>h.controller.save(),/připravené revize/);assert.equal(h.emits.length,0);
''')
