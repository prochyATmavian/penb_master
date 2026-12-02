"""Execute one source-frozen, synthetic Assessment systems ladder experiment.

This is direct Assessment compilation, not document-intake E2E or a vendor run.
Exactly actual/classification/requirement are solved; no retrofit/sensitivity/PDF.
Output directories must not exist. Normative applicability is reported separately.
"""
from __future__ import annotations
import argparse, copy, gzip, hashlib, json, math, os
from pathlib import Path
import sys, time, traceback
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
BASE=ROOT/'artifacts/penb-parity-2026-10-26/systems'
RELEASE=ROOT/'artifacts/penb-seasonal-completion-2026-10-25'
FIXTURE=BASE/'S02-gas-H-independent-DHW.configuration.json'
PROJECT=RELEASE/'e2e/run018-intake-reference/current-H-pair/project.json'
HP_SOURCE=RELEASE/'pipeline/section-E-implementation/annual-002-final011/configuration.json'
CASES=('S02','S03','S04')

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def canonical(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def dump(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def gzip_dump(path,value):
    with gzip.GzipFile(filename=str(path),mode='wb',mtime=0) as stream:stream.write(canonical(value))
def new_output(path):
    path=Path(path).resolve()
    if path.exists():raise FileExistsError('Refusing existing output: '+str(path))
    path.mkdir(parents=True,exist_ok=False)
    return path

def guard(manifest):
    raw=json.loads(Path(manifest).read_text())
    sources={k:v for k,v in raw.items() if k.startswith('backend/') and k.endswith('.py')}
    if not sources:raise ValueError('Source manifest contains no backend .py sources.')
    errors=[k for k,v in sources.items() if not (ROOT/k).is_file() or digest(ROOT/k)!=v]
    if errors:raise ValueError('Frozen backend changed: '+str(errors))
    return {'manifest_path':str(Path(manifest).resolve()),'manifest_sha256':digest(Path(manifest)),
            'backend_files':len(sources),'backend_hashes':sources}

def assumptions(case_id):
    return dict(schema='synthetic-parity-systems-experiment-v1',case=case_id,
        base_fixture_sha256=digest(FIXTURE),base_project_sha256=digest(PROJECT),
        source='Inherited authored S02 profile and physical shell; no real building or new national default.',
        shared_input=(dict(one_physical_device=True,service_priority='dhw_first',heating_available_kw=15.,dhw_available_kw=15.,available_hours=1.,
            auxiliary_active_w=10.,auxiliary_standby_w=2.,standby_heating_fraction=.5,
            actual_H_distribution=.92,actual_H_emission=.88,
            boiler_eta_H_hi=.95,boiler_eta_DHW_hi=.9) if case_id!='S02' else None),
        HP_factor_source=(dict(path=str(HP_SOURCE.relative_to(ROOT)),sha256=digest(HP_SOURCE),
            locator='heating.seasonal_heat_pump; exact archived quantized test-copy factors3.82/3.15; not genericSCOP or native3.818') if case_id=='S04' else None),
        reference_warning='S03/S04 do not reuse H-only seasonal reference mean-pump proof; aggregate reference pump omission remains an explicit unaccepted method scope.',
        legal_route_warning='requirement_route remains absent as in source diagnostic fixture; no sale/newbuild purpose invented to complete protocolI.',
        acceptance='Component arithmetic/transport and own annual experiment only; no independent native agreement, no full Czech acceptance.',
        can_issue=False)

def build_configuration(case_id):
    from backend.penb_assessment_models import Assessment
    if case_id not in CASES:raise ValueError('Unknown ladder case.')
    raw=json.loads(FIXTURE.read_text());contract=assumptions(case_id)
    basis=dict(title='Authored synthetic shared systems parity contract',edition='2026-10-26',
        sha256=hashlib.sha256(canonical(contract)).hexdigest(),locator='experiment-contract.json; explicit controlled assumptions, not authenticated equipment or national defaults')
    raw.update(include_sensitivity=False,include_gain_attribution=False)
    if case_id!='S02':
        raw['reference_heating_evidence']=None
        raw['heating'].update(performance=1.,seasonal_gas_heating=None,auxiliary_active_w=0.,auxiliary_input=None)
        raw['hot_water']['generator'].update(performance=1.,auxiliary_active_w=0.,auxiliary_input=None)
        source=dict(id='SHARED-TEST-01',kind='boiler',carrier='gas',source_basis=basis,
            performance_basis='net_calorific_value',fuel_hhv_lhv_ratio=None,
            heating_performance=.95,dhw_performance=.9,heating_available_kw=15.,dhw_available_kw=15.,available_hours=1.,
            auxiliary_active_w=10.,auxiliary_standby_w=2.,standby_heating_fraction=.5,boiler=None,seasonal_heat_pump=None)
        if case_id=='S04':
            hp=json.loads(HP_SOURCE.read_text())['heating']['seasonal_heat_pump']
            source.update(kind='heat_pump',carrier='electricity',performance_basis='seasonal_operating_factor',heating_performance=1.,dhw_performance=1.,seasonal_heat_pump=hp)
            raw['heating'].update(kind='heat_pump',carrier='electricity')
            raw['hot_water']['generator'].update(kind='heat_pump',carrier='electricity')
        raw['shared_heating_dhw_supply']=dict(method='declared_performance_shared_time_budget',source_basis=basis,service_priority='dhw_first',sources=[source])
        raw['document_data']['equipment_metadata']['generators']=[dict(branch='shared_heating_dhw_supply',source_id=source['id'],kind=source['kind'],carrier=source['carrier'],nominal_output_kw=15.,source_basis=basis)]
    raw['address']='SYNTHETIC PARITY '+case_id
    raw['source_notes'].append('DirectAssessment '+case_id+' synthetic systems ladder; protocolH/I not completed or accepted by this experiment.')
    config=Assessment.model_validate(raw)
    return config,contract

def verify_systems(case_id,purpose,config,thermal,services,systems):
    """Independent scalar/step accounting from owned thermal and service inputs."""
    actual=purpose=='actual';use=config.zones['Z1'];checks=[]
    def check(id,ok,**details):
        checks.append(dict(id=id,passed=bool(ok),**details))
        if not ok:raise AssertionError(id+' '+str(details))
    def close(id,a,b,limit=1e-8):check(id,math.isfinite(a) and math.isfinite(b) and abs(a-b)<=limit,actual=a,expected=b,absolute_error=abs(a-b),roundoff_limit=limit,normative_tolerance=False)
    check('8760_thermal_and_system_rows',len(thermal['hourly'])==len(systems['hourly'])==8760)
    draws=services['zones']['Z1']['dhw_l'];hot=config.hot_water
    useful=[v*4.18*(hot.hot_c-hot.cold_c)/3600 for v in draws]
    tank=hot.storage_l*(hot.storage_loss_wh_l_day if actual else 7.)/24000
    pipe=hot.pipe_length_m*(hot.pipe_loss_wh_m_day if actual else 150.)/24000
    qW=[v+tank+pipe for v in useful]
    eta_d=config.heating.distribution_efficiency if actual else .9
    eta_e=config.heating.emission_efficiency if actual else .88
    qH=[max(0.,row['zones']['Z1']['power_w'])/1000/(eta_d*eta_e) for row in thermal['hourly']]
    close('volume_14600L',math.fsum(draws),14600.)
    close('useful_DHW_analytic',math.fsum(useful),14600*4.18*50/3600)
    close('tank_loss',systems['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'],tank*8760)
    close('pipe_loss',systems['dhw_aggregate_loss_audit']['annual_pipe_loss_kwh'],pipe*8760)
    if not actual or case_id=='S02':
        perfW=hot.generator.performance if actual else .88
        perfH=config.heating.performance if actual else .92
        carrier='gas'
        auxW=[hot.generator.auxiliary_active_w/1000 if v>1e-9 else 0. for v in qW]
        expectedW=[v/perfW for v in qW];expectedH=[v/perfH for v in qH]
        close('DHW_external_auxiliary_once',systems['auxiliary_by_end_use_kwh']['dhw'],math.fsum(auxW))
        close('DHW_generator_carrier',systems['carrier_end_uses_kwh'][carrier]['dhw'],math.fsum(expectedW))
        close('H_generator_carrier',systems['carrier_end_uses_kwh'][carrier]['heating'],math.fsum(expectedH))
        errors=[abs(row['dhw_kwh']-e-a) for row,e,a in zip(systems['hourly'],expectedW,auxW)]
        close('max_hourly_DHW_identity',max(errors),0.)
        if actual:
            close('S02_exact_analytic_gas_DHW',systems['carrier_end_uses_kwh']['gas']['dhw'],1124.2901234567898)
            close('S02_exact_analytic_aux_DHW',systems['auxiliary_by_end_use_kwh']['dhw'],26.28)
    else:
        s=config.shared_heating_dhw_supply.sources[0]
        tH=[q/s.heating_available_kw for q in qH];tW=[q/s.dhw_available_kw for q in qW]
        runtime=[a+b for a,b in zip(tH,tW)];idle=[1-r for r in runtime]
        check('one_physical_time_budget',min(idle)>=-1e-10,maximum_runtime=max(runtime))
        auxH=[t*.010+i*.002*.5 for t,i in zip(tH,idle)]
        auxW=[t*.010+i*.002*.5 for t,i in zip(tW,idle)]
        close('H_aux_once',systems['auxiliary_by_end_use_kwh']['heating'],math.fsum(auxH))
        close('DHW_aux_once',systems['auxiliary_by_end_use_kwh']['dhw'],math.fsum(auxW))
        close('single_shared_standby',systems['shared_heating_dhw_dispatch']['sources'][0]['standby_auxiliary_kwh'],math.fsum(idle)*.002)
        check('shared_device_time_counted_once_flag',systems['shared_heating_dhw_dispatch']['shared_device_time_counted_once'])
        if case_id=='S03':
            expectedH=[q/.95 for q in qH];expectedW=[q/.9 for q in qW]
            close('gas_H',systems['carrier_end_uses_kwh']['gas']['heating'],math.fsum(expectedH))
            close('gas_DHW',systems['carrier_end_uses_kwh']['gas']['dhw'],math.fsum(expectedW))
            expectedTotalH=[e+a for e,a in zip(expectedH,auxH)];expectedTotalW=[e+a for e,a in zip(expectedW,auxW)]
        else:
            fH=s.seasonal_heat_pump.heating.factor();fW=s.seasonal_heat_pump.dhw.factor()
            expectedH=[q/fH for q in qH];expectedW=[q/fW for q in qW]
            close('HP_electric_H_and_external_aux_once',systems['carrier_end_uses_kwh']['electricity']['heating'],math.fsum(expectedH)+math.fsum(auxH))
            close('HP_electric_DHW_and_external_aux_once',systems['carrier_end_uses_kwh']['electricity']['dhw'],math.fsum(expectedW)+math.fsum(auxW))
            close('ambient_H',systems['carrier_end_uses_kwh']['ambient']['heating'],math.fsum(qH)-math.fsum(expectedH))
            close('ambient_DHW',systems['carrier_end_uses_kwh']['ambient']['dhw'],math.fsum(qW)-math.fsum(expectedW))
            expectedTotalH=[q+a for q,a in zip(qH,auxH)];expectedTotalW=[q+a for q,a in zip(qW,auxW)]
            check('exact_source_factors_preserved',fH==3.82 and fW==3.15,factors={'heating':fH,'dhw':fW})
        close('max_hourly_H_service_identity',max(abs(row['heating_kwh']-e) for row,e in zip(systems['hourly'],expectedTotalH)),0.)
        close('max_hourly_DHW_service_identity',max(abs(row['dhw_kwh']-e) for row,e in zip(systems['hourly'],expectedTotalW)),0.)
    close('annual_delivered_is_sum_hourly',systems['annual_delivered_kwh'],math.fsum(r['delivered_kwh'] for r in systems['hourly']))
    close('annual_primary_is_sum_hourly',systems['annual_nonrenewable_primary_kwh'],math.fsum(r['nonrenewable_primary_kwh'] for r in systems['hourly']))
    close('annual_delivered_is_month_sum',systems['annual_delivered_kwh'],math.fsum(r['delivered_kwh'] for r in systems['monthly']))
    return dict(status='own_annual_arithmetic_verified_not_vendor_acceptance',checks=checks,passed=len(checks),DHW_useful_kwh=math.fsum(useful),DHW_required_generator_kwh=math.fsum(qW),H_required_generator_kwh=math.fsum(qH),carrier_end_uses_kwh=systems['carrier_end_uses_kwh'],auxiliary_by_end_use_kwh=systems['auxiliary_by_end_use_kwh'],thermal_Hneed_kwh=thermal['annual_heating_need_kwh'],thermal_Cneed_kwh=thermal['annual_cooling_need_kwh'],full_normative_acceptance=False)

def execute(case_id,output,source_guard):
    from backend.models import Document
    from backend import penb_project_adapter as adapter,penb_assessment_calc as calc,penb_reference_calculation as refs,penb_assessment,epb_building
    cfg,contract=build_configuration(case_id);doc=Document.model_validate_json(PROJECT.read_text())
    dump(output/'experiment-contract.json',contract);dump(output/'configuration.json',cfg.model_dump(mode='json'));dump(output/'project.json',doc.model_dump(mode='json'))
    compiled=adapter.compile_project(doc,cfg);plan=calc.reference_plan(compiled,cfg)
    built=refs.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'] or 'nzeb_2022',requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    if set(built)!={'classification','requirement'} or not all(built.values()):raise AssertionError('Both reference purposes required in this diagnostic source case.')
    dump(output/'reference-plan.json',plan);gzip_dump(output/'compiled-services.json.gz',compiled['services'])
    calls=[];original=epb_building.calculate;summary={};start=time.monotonic()
    def observed(case,**kwargs):
        if len(calls)>=3:raise AssertionError('More than three annual calls; unexpected recovery iteration.')
        calls.append(dict(input_sha256=hashlib.sha256(canonical(case.model_dump(mode='json'))).hexdigest(),hours=8760,completed=False))
        dump(output/'annual-calls.json',calls)
        result=original(case,**kwargs);calls[-1]['completed']=True;dump(output/'annual-calls.json',calls)
        return result
    epb_building.calculate=observed
    try:
        for purpose in ['actual','classification','requirement']:
            entry=compiled['actual'] if purpose=='actual' else built[purpose]['case']
            run=calc.coupled_systems(entry,compiled['services'],cfg,is_reference=purpose!='actual',reference_purpose=None if purpose=='actual' else purpose)
            payload={k:v for k,v in run.items() if k!='physical_input'};payload['physical_input']=run['physical_input'].model_dump(mode='json')
            gzip_dump(output/(purpose+'-result.json.gz'),payload)
            proof=verify_systems(case_id,purpose,cfg,run['thermal'],compiled['services'],run['systems'])
            dump(output/(purpose+'-checks.json'),proof);summary[purpose]=proof
            if purpose!='actual':dump(output/(purpose+'-reference-audit.json'),built[purpose]['audit'])
            print(json.dumps(dict(case=case_id,purpose=purpose,status='annual_complete',checks=proof['passed'],Hneed_kwh=proof['thermal_Hneed_kwh'])),flush=True)
    finally:epb_building.calculate=original
    if len(calls)!=3 or not all(x['completed'] for x in calls):raise AssertionError('Expected exactly three completed annual calls.')
    status=dict(schema='penb-parity-systems-annual-executed-v1',case=case_id,implementation_sha256=penb_assessment.IMPLEMENTATION_SHA256,thermal_implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        direct_Assessment_experiment=True,source_intake_E2E=False,software_source_manifest_sha256=source_guard['manifest_sha256'],runner_sha256=digest(Path(__file__)),
        cases=summary,checks=sum(x['passed'] for x in summary.values()),annual_calls=calls,elapsed_seconds=time.monotonic()-start,new_vendor_runs=0,full_czech_penb_validated=False,can_issue=False,
        protocol_H_I=dict(checked=True,H='No complete alternative assessment supplied; remains missing.',I='requirement_route absent; diagnostic reference computation cannot complete requirement assessment.',signature='Must remain blank; not generated in this component experiment.'),
        limitations=['Authored test facts are not authenticated building inputs.','No DEK or Energie result was executed or accepted.','S03/S04 aggregate reference auxiliary scope remains unaccepted; source-specific actual plant auxiliaries do not create reference facts.','No protocol PDF/intake/replay was exercised by this runner.'])
    dump(output/'summary.json',status)
    return status

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--case',required=True,choices=CASES);parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--source-manifest',type=Path,default=RELEASE/'source-manifest-release018.json')
    args=parser.parse_args();source_guard=guard(args.source_manifest);output=new_output(args.output)
    dump(output/'source-guard.json',source_guard)
    try:
        status=execute(args.case,output,source_guard)
        if guard(args.source_manifest)!=source_guard:raise AssertionError('Source guard changed during experiment.')
        dump(output/'receipt.json',dict(status='completed_own_annual_not_vendor_acceptance',case=args.case,checks=status['checks'],annual_calls=3,new_vendor_runs=0,source_guard_unchanged=True,summary_sha256=digest(output/'summary.json'),files={p.name:digest(p) for p in output.iterdir() if p.is_file()},can_issue=False))
    except Exception:
        dump(output/'failure.json',dict(status='failed_preserved_no_rerun',traceback=traceback.format_exc(),can_issue=False));raise
if __name__=='__main__':main()
