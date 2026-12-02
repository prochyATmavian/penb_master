"""Nonzero source-bound DHW control through the ordinary geometry adapter.

The independent native spreadsheets are opened only after both complete own
calculations finish. This is a controlled diagnostic, not a statutory profile.
"""
import argparse,gzip,hashlib,json,sys,time
from pathlib import Path


def main():
    p=argparse.ArgumentParser();p.add_argument('--engine',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--contract',type=Path,required=True)
    p.add_argument('--source',type=Path,help='Preserved common geometry/configuration fixture, separately from executable engine')
    a=p.parse_args();engine=a.engine.resolve();out=a.output.resolve();out.mkdir(exist_ok=False,parents=True)
    sys.path.insert(0,str(engine))
    from backend.models import Document
    from backend.penb_assessment_models import Assessment
    from backend import penb_project_adapter as adapter,penb_assessment_calc as calc,penb_assessment as assessment
    src=a.source.resolve() if a.source else engine/'artifacts/identical-http';doc=Document.model_validate_json((src/'project.json').read_text())
    contract=a.contract.resolve();declared=json.loads(contract.read_text())
    required=dict(hours=8760,litres_per_hour=1,annual_m3=8.76,cold_c=10,hot_c=60,
        generation_efficiency_requested=.95,distribution_losses_requested_kwh=0,
        storage_losses_requested_kwh=0,aux_requested_w=0)
    if any(declared.get(k)!=v for k,v in required.items()):
        raise ValueError('The explicit control contract differs from this fixed diagnostic case.')
    if 'zone_residential' in declared and not isinstance(declared['zone_residential'],bool):
        raise ValueError('The controlled zone policy must be an explicit boolean.')
    water_basis=dict(title='Explicit synthetic DHW control input contract',edition='2026-10-22',
        sha256=hashlib.sha256(contract.read_bytes()).hexdigest(),
        locator=str(contract)+'; 8760 hourly draws of1L,60/10C; no native output operands')
    def dump(name,value):
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    checks=[];summaries={};start=time.monotonic()
    def check(name,ok,**details):
        checks.append(dict(id=name,passed=bool(ok),**details));dump('checks.json',checks)
        if not ok:raise AssertionError(name)
    # Energy anchors are first-principles arithmetic, not read from a vendor.
    volume=8760/1000;useful=8760*1*4.18*(60-10)/3600
    for mass in ['D','I']:
        raw=json.loads((src/('reference-'+mass)/'input-configuration.json').read_text())
        use=raw['zones']['Z1'];use['design_units']=1
        if 'zone_residential' in declared:use['residential']=declared['zone_residential']
        use['declared_profile']['id']=use['profile_id']='DECLARED:vendor80-dhw1litre'
        use['declared_profile']['label']='SYNTHETIC constant 1 litre/h 60/10 C; zero gains/flows'
        use['declared_profile']['source_basis']=water_basis
        raw['source_notes'].append('DHW input contract SHA256: '+water_basis['sha256'])
        for h in use['declared_profile']['hours']:h['dhw_l_h_unit']=1
        raw['hot_water'].update(enabled=True,hot_c=60,cold_c=10,storage_l=0,storage_loss_wh_l_day=0,pipe_length_m=0,pipe_loss_wh_m_day=0,recoverable_loss_fraction=0)
        raw['hot_water']['generator'].update(kind='boiler',carrier='gas',performance=.95,distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=0)
        cfg=Assessment.model_validate(raw);compiled=adapter.compile_project(doc,cfg)
        check(mass+'.8760_nonzero_imported_draws',len(compiled['services']['zones']['Z1']['dhw_l'])==8760 and all(x==1 for x in compiled['services']['zones']['Z1']['dhw_l']))
        dump('configuration-'+mass+'.json',cfg.model_dump(mode='json'))
        result=calc.calculate(compiled,cfg)
        dump('result-'+mass+'.json',assessment.compact(result))
        summaries[mass]={}
        for key,case in result['cases'].items():
            s=case['systems'];rows=s['hourly'];reference=key=='reference';eta=.88 if reference else .95
            # Nonzero TV remains a gas source also in heating replacement cases.
            water=sum(r['dhw_kwh'] for r in rows)
            check(mass+'.'+key+'.dhw_first_principles',abs(water-useful/eta)<1e-7,own_kwh=water,independent_kwh=useful/eta)
            check(mass+'.'+key+'.hourly_dhw_nonzero',len(rows)==8760 and min(r['dhw_kwh'] for r in rows)>0)
            (out/(mass+'-'+key+'-systems.json.gz')).write_bytes(gzip.compress(json.dumps(rows,allow_nan=False).encode()))
            summaries[mass][key]=dict(heating_need_kwh=case['thermal']['annual_heating_need_kwh'],dhw_delivered_kwh=water,
                gas_kwh=s['carriers'].get('gas',0),electricity_kwh=s['carriers'].get('electricity',0),delivered_kwh=s['annual_delivered_kwh'])
    dump('own-summary.json',dict(cases=summaries,volume_m3=volume,useful_water_kwh=useful,input_basis=water_basis,
        implementation_sha256=assessment.IMPLEMENTATION_SHA256,
        geometry_source_sha256=hashlib.sha256((src/'project.json').read_bytes()).hexdigest(),
        original_configuration_sha256={mass:hashlib.sha256((src/('reference-'+mass)/'input-configuration.json').read_bytes()).hexdigest() for mass in ['D','I']},
        checks=len(checks),passed=sum(x['passed'] for x in checks),elapsed_s=time.monotonic()-start,complete_penb_accepted=False,profile_normative=False,native_comparison_pending=True))
    print(json.dumps(dict(output=str(out),checks=len(checks),passed=sum(x['passed'] for x in checks))))

if __name__=='__main__':main()
