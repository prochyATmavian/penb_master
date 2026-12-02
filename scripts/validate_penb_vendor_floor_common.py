"""Independent no-ground floor-transfer diagnostic against a fresh native run.

The thermal and service calculation receive immutable authored physical
inputs only. Native outputs are opened after our result has been written.
This is not a normative occupancy or general reference-policy acceptance.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys


def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix=='.gz' else raw)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--source-root',type=Path,required=True)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--native-directory',type=Path)
    parser.add_argument('--native-run-id',type=int,default=1009287)
    parser.add_argument('--reuse-own-results',type=Path)
    args=parser.parse_args()
    sys.path.insert(0,str(args.source_root))
    from backend import epb_building as kernel,penb_assessment_calc as calc,penb_systems
    from backend.penb_assessment_models import Assessment
    import numpy as np
    import openpyxl
    original=args.workspace/'artifacts/penb-vendor-full-chain-2026-10-22/own'
    native=args.native_directory or args.workspace/'artifacts/penb-full-chain-2026-10-29/vendor-floor001'
    policy=read(native/'policy-before-run.json')
    assert policy['expected_actual']['emission_efficiency']==.83
    raw=read(original/'reference-I/configuration.json')
    raw['heating']['emission_efficiency']=.83
    cfg=Assessment.model_validate(raw)
    actual=kernel.Building.model_validate(read(original/'actual-building.json'))
    compiled=dict(actual=actual,services=read(original/'services.json.gz'),
        envelope=read(original/'envelope.json'))
    ref,limits=calc.reference(compiled,cfg)
    args.output.mkdir(parents=True,exist_ok=False)
    inputs=dict(configuration=cfg.model_dump(mode='json'),actual=actual.model_dump(mode='json'),
        reference=ref.model_dump(mode='json'),services=compiled['services'])
    (args.output/'own-inputs.json.gz').write_bytes(gzip.compress(json.dumps(inputs,ensure_ascii=False).encode(),mtime=0))
    calculated={}
    for name,case in [('actual',actual),('reference',ref)]:
        if args.reuse_own_results:
            # Reuse raw independently computed results only for byte-identical
            # inputs and the same frozen engine, never a stored approval flag.
            assert read(args.reuse_own_results/'own-inputs.json.gz')==inputs
            saved=read(args.reuse_own_results/(name+'-own.json.gz'))
            thermal,systems=saved['thermal'],saved['systems']
            assert thermal['implementation_sha256']==kernel.IMPLEMENTATION_SHA256
            assert thermal['input_sha256']==hashlib.sha256(case.model_dump_json().encode()).hexdigest()
        else:
            thermal=kernel.calculate(case,include_hourly=True)
            systems=penb_systems.calculate(thermal,compiled['services'],cfg,reference=name!='actual')
        calculated[name]=dict(thermal=thermal,systems=systems)
        (args.output/(name+'-own.json.gz')).write_bytes(gzip.compress(json.dumps(calculated[name],ensure_ascii=False).encode(),mtime=0))
    # Vendor outputs enter only the scoring side, after independent calculation.
    ident=args.native_run_id
    files={'actual':f'data_hodnocena_budova_{ident}.xlsx',
        'classification':f'data_referencni_budova_klasifikace_{ident}.xlsx',
        'requirement':f'data_referencni_budova_pozadavek_{ident}.xlsx'}
    result=dict(native_run_id=ident,policy_sha256=hashlib.sha256((native/'policy-before-run.json').read_bytes()).hexdigest(),
        own_source_root=str(args.source_root),own_thermal_implementation_sha256=kernel.IMPLEMENTATION_SHA256,
        vendor_outputs_used_as_calculation_operands=False,cases={},
        scope=policy['scope'],general_Czech_reference_convention_accepted=False,whole_PENB_parity_accepted=False,can_issue=False)
    for role,filename in files.items():
        book=openpyxl.load_workbook(native/filename,read_only=True,data_only=True)
        zone=list(book['Z1'].values);source=list(book['K1'].values)
        assert len(zone)==len(source)==8763
        assert [row[0] for row in zone[3:]]==list(range(1,8761))
        assert [row[0] for row in source[3:]]==list(range(1,8761))
        assert zone[2][6]==source[2][3]=='W'
        own=calculated['actual' if role=='actual' else 'reference']
        q=np.array([row['zones']['Z1']['power_w'] for row in own['thermal']['hourly']])
        nq=np.array([float(row[6]) for row in zone[3:]])
        for end_use,value in own['systems']['end_uses'].items():
            if end_use!='heating':assert value==0
        assert own['systems']['storage']['totals']['pv_kwh']==0
        ownfuel=np.array([(row['heating_kwh']-row['grid_regulated_kwh'])*1000 for row in own['systems']['hourly']])
        assert abs(ownfuel.sum()/1000-own['systems']['carriers']['gas'])<=1e-8
        assert abs(ownfuel.sum()/1000-own['systems']['carrier_end_uses_kwh']['gas']['heating'])<=1e-8
        nf=np.array([float(row[3]) for row in source[3:]])
        ne=np.array([float(row[19]) for row in zone[3:]])
        nd=np.array([float(row[20]) for row in zone[3:]])
        eta=.83 if role=='actual' else .88
        dis=.89 if role=='actual' else .9
        gen=.95 if role=='actual' else .92
        metrics=dict(heating_need_own_kwh=float(np.maximum(q,0).sum()/1000),
            heating_need_native_kwh=float(np.maximum(nq,0).sum()/1000),
            heating_max_abs_difference_W=float(np.abs(q-nq).max()),
            heating_annual_difference_kwh=float((np.maximum(q,0)-np.maximum(nq,0)).sum()/1000),
            gas_own_kwh=float(ownfuel.sum()/1000),gas_native_kwh=float(nf.sum()/1000),
            gas_max_abs_difference_W=float(np.abs(ownfuel-nf).max()),
            gas_annual_difference_kwh=float((ownfuel-nf).sum()/1000),
            native_emission_max_equation_residual_W=float(np.abs(ne-np.maximum(nq,0)/eta).max()),
            native_distribution_max_equation_residual_W=float(np.abs(nd-ne/dis).max()),
            native_generation_max_equation_residual_W=float(np.abs(nf-nd/gen).max()),
            native_sha256=hashlib.sha256((native/filename).read_bytes()).hexdigest())
        criteria=policy['criteria_before_new_native_calculation']
        metrics['engineering_thermal_target_met']=metrics['heating_max_abs_difference_W']<=criteria['thermal_max_abs_W']
        metrics['engineering_floor_gas_target_met']=(metrics['gas_max_abs_difference_W']<=criteria['service_arithmetic_max_abs_W'] and abs(metrics['gas_annual_difference_kwh'])<=criteria['annual_abs_kwh'])
        result['cases'][role]=metrics
    (args.output/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
