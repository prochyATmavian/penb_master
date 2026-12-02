"""Source-blind nonzero interior-gain control through the ordinary adapter.

Only after the calculation are preserved zero-gain native results opened;
they serve as comparisons of the additional run, never as solver operands.
"""
import argparse,hashlib,json,sys
from pathlib import Path


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['engine','source','zero-gain-case','output']:
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--reference-mass',choices=['D','I'],default='D')
    p.add_argument('--pump-basis',choices=['controlled_average','direct_unregulated'],default='controlled_average')
    a=p.parse_args();out=a.output.resolve();out.mkdir(exist_ok=False,parents=True)
    sys.path.insert(0,str(a.engine.resolve()))
    from backend.models import Document
    from backend.penb_assessment_models import Assessment
    from backend import penb_project_adapter as adapter,penb_assessment_calc as calc,penb_assessment as assessment
    source=a.source.resolve();zero=a.zero_gain_case.resolve()
    contract=dict(scope='Synthetic diagnostic, not a statutory occupancy profile',
        area_m2=80,interior_gains_w=200,annual_hours=8760,warmup_hours=744,
        changed='People sensible gains 2.5W/m2; gain attribution enabled',
        pump_basis=a.pump_basis,
        pump_description=('13.6 W direct unregulated rated input; actual factor 1; Czech reference factor .54'
            if a.pump_basis=='direct_unregulated' else 'Preserved source control-adjusted average and its declared normalisation'),
        system_feedback='Frozen at actual physical input in the additional run')
    def dump(name,value):(out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    dump('contract.json',contract)
    basis=dict(title='Explicit synthetic 200W interior-gain diagnostic',edition='2026-10-22',
        sha256=hashlib.sha256((out/'contract.json').read_bytes()).hexdigest(),
        locator='contract.json; declared inputs only, no native output operands')
    doc=Document.model_validate_json((source/'project.json').read_text())
    raw=json.loads((zero/('configuration-'+a.reference_mass+'.json')).read_text())
    raw['include_gain_attribution']=True;raw['include_sensitivity']=False
    if a.pump_basis=='direct_unregulated':
        auxiliary=raw['heating']['auxiliary_input']
        auxiliary.update(source_basis=basis,pump_rated_power_w=13.6,
            pump_power_basis='unregulated_rated',pump_control_factor=1.)
    use=raw['zones']['Z1'];use['profile_id']=use['declared_profile']['id']='DECLARED:vendor80-interior200W'
    use['declared_profile']['source_basis']=basis
    use['declared_profile']['label']='Synthetic 200W interior gains +1L/h DHW; zero airflows'
    for h in use['declared_profile']['hours']:h['people_sensible_w_m2']=2.5
    raw['source_notes'].append('Interior-gain input contract SHA256: '+basis['sha256'])
    cfg=Assessment.model_validate(raw);compiled=adapter.compile_project(doc,cfg)
    if len(compiled['actual'].zones)!=1 or any(abs(h.internal_gains_w-200)>1e-9 for h in compiled['actual'].zones[0].hours):
        raise ValueError('The adapter did not create exactly 200W in all9504hours.')
    dump('configuration.json',cfg.model_dump(mode='json'))
    calculated=calc.calculate(compiled,cfg);compact=assessment.compact(calculated)
    dump('expected-result.json',compact)
    assessment.write_hourly(out,calculated)
    gains=calculated['interior_gain_attribution']
    # Baseline operands are opened only after the additional annual calculation.
    baseline=json.loads((zero/('result-'+a.reference_mass+'.json')).read_text())
    without=baseline['cases']['actual']['thermal']['annual_heating_need_kwh']
    delta=gains['heating_without_interior_gains_kwh']-without
    check=abs(delta)<1e-7
    if not check:raise ArithmeticError('No-gain run did not reproduce the preserved zero-gain control.')
    dump('summary.json',dict(implementation_sha256=assessment.IMPLEMENTATION_SHA256,
        reference_mass_variant=a.reference_mass,reference_convention_normatively_accepted=False,
        original_project_sha256=hashlib.sha256((source/'project.json').read_bytes()).hexdigest(),
        gain_input_all_9504_hours_verified=True,four_cases_recomputed=True,
        extra_annual_hours=8760,zero_gain_control_difference_kwh=delta,
        no_gain_heating_kwh=gains['heating_without_interior_gains_kwh'],
        actual_heating_kwh=gains['actual_heating_kwh'],effective_gains_kwh=gains['effective_interior_gains_kwh'],
        passed=check,complete_penb_accepted=False,
        native_nonzero_gain_comparison_executed=False,can_issue=False))
    print(json.dumps(dict(output=str(out),passed=check,zero_gain_control_difference_kwh=delta)))

if __name__=='__main__':main()
