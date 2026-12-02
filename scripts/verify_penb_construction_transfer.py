"""Prepared construction -> normal source intake -> actual annual M2/services.

This is a transport/integration control, not normative whole-building acceptance.
The independent laboratory checks are in test_penb_opening_transmittance.py.
No production database, vendor total, cached PASS or specialist signature is used.
"""
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
os.environ.update({k:'1' for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS','VECLIB_MAXIMUM_THREADS']})
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import penb,penb_workflow,penb_construction_preparation as prep
from backend import penb_project_adapter as adapter,penb_assessment_calc as assessment
from backend.penb_assessment_models import Assessment
from backend.models import demo_document
from test_penb_workflow import supplied
from test_penb_construction_preparation import request,with_window
from test_penb_construction_boundaries import BASIS,ventilation

OUT=ROOT/'artifacts/penb-modules-completion-2026-10-31/annual-construction-transfer'


def dump(name,value):
    (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')


def run():
    OUT.mkdir(parents=True,exist_ok=True)
    before={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'backend').glob('*.py')}
    doc=demo_document('SYNTHETIC prepared construction annual transport')
    for room in doc.rooms:
        for op in room.openings:op.width=.7;op.height=.8
    doc=supplied(doc,profile='Obyt1',residential=True)
    original=doc.model_dump_json()
    prepared=[]
    wall=request();wall['zone_ids']=[r.id for r in doc.rooms]
    window=with_window(request());window['opening_ids']=[o.id for r in doc.rooms for o in r.openings]
    window['source']['calculation']['infills'][0].update(solar_factor=.55,solar_factor_basis=BASIS)
    window['source']['calculation'].update(solar_factor_definition='normal_incidence',
        incidence_correction_factor=.9,incidence_correction_basis=BASIS)
    roof=request();roof.update(id='roof',kind='roof',zone_ids=[r.id for r in doc.rooms])
    ventilated=ventilation(1000)
    ventilated.update(heat_flow='upward',opening_reference='per_m2_surface_horizontal_layer',
        tapered_layer_position='inside_cavity',tapered_ventilation_distribution='uniform_over_assessed_surface')
    ventilated['sheltered_outside_surface']['heat_flow']='upward'
    ventilated['unventilated_assembly']['surface_resistance_inside_m2k_w']=.1
    ventilated['unventilated_assembly']['tapered_layer']=dict(method='iso6946_2017_annex_e',id='slope',
        name='Explicit synthetic sloping insulation',design_conductivity_w_mk=.04,source_basis=BASIS,
        geometry_basis=BASIS,parts=[dict(id='one',geometry=dict(shape='rectangle',length_along_fall_m=5,
            width_m=2,thickness_start_m=.02,thickness_end_m=.2))])
    roof['source']=dict(method='ISO6946-ventilated-assembly',calculation=ventilated)
    for raw in [wall,window,roof]:
        key='openings' if raw['kind']=='window' else 'opaque'
        raw['existing_input_entry']=penb.input_map(doc)[key]
        result=prep.prepare(raw);prepared.append(result)
        doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=[result['input_entry']]))
    cfg=penb_workflow.configuration(doc)
    consumed=adapter.compile_project(doc,cfg)
    dump('prepared.json',prepared)
    dump('source-document.json',doc.model_dump(mode='json'))
    dump('configuration.json',cfg.model_dump(mode='json'))
    dump('consumed-thermal.json',consumed['actual'].model_dump(mode='json'))

    # Exact same explicitly consumed U, capacity, g and schedules through the
    # old declared-operand path; strip preparation metadata, not any physics.
    direct=cfg.model_dump(mode='json')
    for construction in direct['constructions'].values():
        construction['assembly']=None
        construction['glazing_u_input']=None
        construction['capacity_input']=None
        construction['glazing_optics']=None
    direct=Assessment.model_validate(direct)
    consumed_direct=adapter.compile_project(doc,direct)
    a=assessment.coupled_systems(consumed['actual'],consumed['services'],cfg)
    b=assessment.coupled_systems(consumed_direct['actual'],consumed_direct['services'],direct)
    checks=[]
    def check(id_,ok,**details):
        checks.append(dict(id=id_,passed=bool(ok),**details))
        if not ok:raise AssertionError(id_+' '+str(details))
    check('source_intake_keeps_other_library_members',set(cfg.constructions)==set(direct.constructions))
    for row in prepared:
        cid=row['construction_id'];elements=[e for e in consumed['envelope'] if e['construction']==cid]
        check('exact_U_consumed_'+cid,bool(elements) and all(e['u_w_m2k']==row['construction']['u_w_m2k'] for e in elements))
    check('8760_actual_hours',len(a['thermal']['hourly'])==len(b['thermal']['hourly'])==8760)
    scalars=0;maximum=0.
    for ha,hb in zip(a['thermal']['hourly'],b['thermal']['hourly']):
        for zid,za in ha['zones'].items():
            for key in ['power_w','operative_temperature_c','air_temperature_c','radiant_temperature_c']:
                difference=abs(za[key]-hb['zones'][zid][key]);maximum=max(maximum,difference);scalars+=1
    check('every_actual_hour_same_physics',maximum<1e-10,compared_scalars=scalars,maximum_absolute_difference=maximum)
    for field in ['annual_heating_need_kwh','annual_cooling_need_kwh']:
        check(field,abs(a['thermal'][field]-b['thermal'][field])<1e-9,prepared=a['thermal'][field],declared=b['thermal'][field])
    check('delivered_energy',abs(a['systems']['annual_delivered_kwh']-b['systems']['annual_delivered_kwh'])<1e-9,
        prepared_kwh=a['systems']['annual_delivered_kwh'],declared_kwh=b['systems']['annual_delivered_kwh'])
    check('matrix_balance',a['thermal']['maximum_matrix_residual_w']<1e-6,
        maximum_w=a['thermal']['maximum_matrix_residual_w'])
    check('whole_system_balance',a['thermal']['maximum_whole_zone_balance_error_w']<1e-6,
        maximum_w=a['thermal']['maximum_whole_zone_balance_error_w'])
    check('no_global_acceptance_or_issuance',not a['thermal']['full_czech_penb_validated'] and not a['thermal']['can_issue'])
    check('source_modules_stable',before=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'backend').glob('*.py')})
    for name,result in [('prepared-result.json.gz',a),('declared-result.json.gz',b)]:
        saved={**result,'physical_input':result['physical_input'].model_dump(mode='json')}
        with gzip.open(OUT/name,'wt',encoding='utf-8') as f:json.dump(saved,f,ensure_ascii=False,allow_nan=False)
    report=dict(scope='Actual annual construction operand transfer only; not independent normative thermal validation.',
        checks=checks,passed=all(c['passed'] for c in checks),source_hashes=before,
        compared_zone_hours=3*8760,compared_physical_scalars=scalars,can_issue=False,
        complete_constructions_module=False,whole_PENB_accepted=False)
    dump('verification.json',report)
    print(json.dumps({k:v for k,v in report.items() if k!='source_hashes'},ensure_ascii=False))


if __name__=='__main__':run()
