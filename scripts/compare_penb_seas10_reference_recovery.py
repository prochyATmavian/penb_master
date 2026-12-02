"""SEAS10 vs source-mapped annual-H reference recovery: full-case and prescribed-Q ledgers."""
import argparse,copy,csv,gzip,hashlib,io,json,math,sys,zipfile
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.compare_penb_seas26_components import run as component_run,compare,blocks,values,dump,sha,csvwrite
from backend import penb_systems,penb_assessment,penb_auxiliary
from backend.penb_assessment_models import Assessment
from backend.penb_hourly import MONTH_HOURS
BASE=ROOT/'artifacts/penb-seasonal-completion-2026-10-25'

def run(native,own,output):
    component=component_run(native,own,output)
    native_csv=next(native.glob('*_HodinovaData_Zona01.csv'));inp,nat,ref=blocks(native_csv)
    r=json.loads((own/'result.json').read_text());cfg=Assessment.model_validate(json.loads((own/'configuration.json').read_text()))
    with zipfile.ZipFile(own/'replay.zip')as archive:
        services=json.loads(gzip.decompress(archive.read('services.json.gz')))
        own_rows={case:list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(case+'-zones.csv.gz')).decode())))for case in ['actual','reference']}
        own_sys={case:list(csv.DictReader(io.StringIO(gzip.decompress(archive.read(case+'-systems.csv.gz')).decode())))for case in ['actual','reference']}
    labels=dict(QH='Energy need for heating [Wh]',H='Energy use for heating [Wh]',W='Energy use for hot water preparation [Wh]',
        L='Energy use for lighting (+ appliances) [Wh]',aux='Energy use for auxiliary devices including warm/cold air transport [Wh]',
        delivered='Total energy use [Wh]',NPE='Non-renewable primary energy use [Wh]')
    fields={case:{key:values(block,label)for key,label in labels.items()}for case,block in [('actual',nat),('reference',ref)]}
    checks=[]
    def check(name,condition):
        checks.append(dict(id=name,passed=bool(condition)))
        if not condition:raise AssertionError(name)
    check('implementation_matches_saved_own_current',r['implementation_sha256']==penb_assessment.IMPLEMENTATION_SHA256)
    native_volume=np.array([float(row[9].replace(',','.'))*1000 for row in inp[1]])
    native_useful_water=float(native_volume.sum()*4.18*45/3600)
    outcomes={}
    for case in ['actual','reference']:
        n=fields[case];t=r['cases'][case]['thermal'];s=r['cases'][case]['systems'];isref=case=='reference'
        q=np.array([max(0.,float(h['power_w']))for h in own_rows[case]])
        own_aux,audit=penb_auxiliary.evaluate(cfg.heating.auxiliary_input,q/1000,reference=isref)
        own_light=np.array([float(h['lighting_kwh'])for h in own_sys[case]])
        native_q=n['QH'].sum()/1000;own_q=q.sum()/1000
        eta=.9*.88 if isref else .89*.88;genfactor=.92 if isref else cfg.heating.seasonal_heat_pump.heating.factor()
        wfactor=.88 if isref else cfg.hot_water.generator.seasonal_heat_pump.dhw.factor()
        own_H=s['zones']['Z1']['heating_generator_input_kwh'];own_W=s['zones']['Z1']['dhw_generator_input_kwh']
        native_H=n['H'].sum()/1000 if isref else n['H'].sum()/1000/genfactor
        native_W=n['W'].sum()/1000 if isref else n['W'].sum()/1000/wfactor
        native_aux=n['aux'].sum()/1000;native_light=n['L'].sum()/1000
        h_q=(own_q-native_q)/(eta*genfactor)
        h_mapping=native_q/(eta*genfactor)-native_H
        h_delta=own_H-native_H;w_delta=own_W-native_W
        w_input=own_W-native_useful_water/wfactor
        w_mapping=native_useful_water/wfactor-native_W
        light_delta=float(own_light.sum())-native_light;aux_delta=float(own_aux.sum())-native_aux
        primary_heat_factor=s['carrier_factors']['gas'] if isref else s['carrier_factors']['electricity']
        electric_factor=s['carrier_factors']['electricity']
        native_reconstructed=native_H*primary_heat_factor+native_W*primary_heat_factor+(native_light+native_aux)*electric_factor
        native_export_residual=native_reconstructed-n['NPE'].sum()/1000
        reconstructed_gap=(h_q+h_mapping+w_delta)*primary_heat_factor+(light_delta+aux_delta)*electric_factor+native_export_residual
        observed_gap=s['annual_nonrenewable_primary_kwh']-n['NPE'].sum()/1000
        check(case+'.H_unit_equals_explicit_terminal_conversion',math.isclose(own_H,own_q/(eta*genfactor),abs_tol=1e-9))
        check(case+'.DHW_gap_decomposition_closed',math.isclose(w_delta,w_input+w_mapping,abs_tol=1e-9))
        check(case+'.H_gap_decomposition_closed',math.isclose(h_delta,h_q+h_mapping,abs_tol=1e-9))
        check(case+'.NPE_gap_decomposition_closed',math.isclose(reconstructed_gap,observed_gap,abs_tol=1e-8))
        check(case+'.auxiliary_matches_own_annual',math.isclose(float(own_aux.sum()),s['auxiliary_by_end_use_kwh']['heating'],abs_tol=1e-10))
        comparison=[compare(case+'.QH',q,n['QH'],envelope=.0005)]
        for key,field in [('delivered','delivered_kwh'),('NPE','nonrenewable_primary_kwh'),('L','lighting_kwh')]:
            comparison.append(compare(case+'.'+key,[float(h[field])*1000 for h in own_sys[case]],n[key],envelope=.0005))
        comparison.append(compare(case+'.external_auxiliary_nonadditive',own_aux*1000,n['aux'],envelope=.0005))
        monthly=[];start=0
        for m,size in enumerate(MONTH_HOURS,1):
            end=start+size;d=q[start:end]-n['QH'][start:end]
            monthly.append(dict(month=m,own_QH_kwh=float(q[start:end].sum()/1000),native_QH_kwh=float(n['QH'][start:end].sum()/1000),
                delta_kwh=float(d.sum()/1000),maximum_absolute_hourly_delta_wh=float(abs(d).max())))
            start=end
        native_active=n['aux']>0;own_active=own_aux>0
        gained=np.flatnonzero(own_active&~native_active)+1;lost=np.flatnonzero(~own_active&native_active)+1
        outcomes[case]=dict(own_QH_kwh=own_q,native_QH_kwh=float(native_q),QH_delta_kwh=float(own_q-native_q),QH_delta_percent=float(100*(own_q/native_q-1)),
            own_delivered_kwh=s['annual_delivered_kwh'],native_delivered_kwh=float(n['delivered'].sum()/1000),delivered_delta_kwh=float(s['annual_delivered_kwh']-n['delivered'].sum()/1000),
            own_NPE_kwh=s['annual_nonrenewable_primary_kwh'],native_NPE_kwh=float(n['NPE'].sum()/1000),NPE_delta_kwh=float(observed_gap),
            NPE_gap_decomposition_kwh=dict(H_thermal_need_difference=h_q*primary_heat_factor,H_native_terminal_to_gross_export_difference=h_mapping*primary_heat_factor,
                DHW_volume_difference=w_input*primary_heat_factor,DHW_native_volume_to_export_difference=w_mapping*primary_heat_factor,lighting_difference=light_delta*electric_factor,
                external_auxiliary_difference=aux_delta*electric_factor,native_primary_export_reconstruction_residual=float(native_export_residual),
                reconstructed_sum=float(reconstructed_gap),observed_gap=float(observed_gap)),
            source_input_gap_kwh=dict(H=h_delta,DHW=w_delta,lighting=light_delta,external_auxiliary=aux_delta),
            prescribed_source_factors=dict(heating_distribution_times_emission=eta,heating_generation=genfactor,DHW_generation=wfactor,
                source='Frozen production penb_systems reference branch for gas .92/.88; actual explicit seasonal3.82/3.15. No factor inferred from native outputs.'),
            auxiliary=dict(own_kwh=float(own_aux.sum()),native_kwh=float(native_aux),delta_kwh=aux_delta,explicit_average_power_w=13.6,
                own_active_hours=int(own_active.sum()),native_active_hours=int(native_active.sum()),net_active_hours=int(own_active.sum()-native_active.sum()),
                gained_hours=gained.tolist(),lost_hours=lost.tolist(),input_control_factor_not_applied_twice=True),
            monthly_heating_residual=monthly,hourly_comparisons=comparison,
            remaining_thermal_gap_accepted=False,whole_building_match=False)
        csvwrite(output/(case+'-own_current-native-hourly.csv'),[dict(hour=i+1,own_QH_wh=float(q[i]),native_QH_wh=float(n['QH'][i]),QH_delta_wh=float(q[i]-n['QH'][i]),
            own_external_auxiliary_wh=float(own_aux[i]*1000),native_external_auxiliary_wh=float(n['aux'][i]))for i in range(8760)])
    # Exact source-input decomposition, sequentially changing ONLY persons,
    # then the native99%profile. This is a conditional systems boundary replay.
    own_volume=np.array(services['zones']['Z1']['dhw_l']);persons=services['zones']['Z1']['design_units']
    native_volume=np.array([float(row[9].replace(',','.'))*1000 for row in inp[1]])
    stages=[('own_80_over17_100percent',own_volume),('declared_4point7_people_100percent',own_volume*(4.7/persons)),
            ('declared_4point7_people_99percent',own_volume*(4.7/persons)*.99)]
    check('scaled_native_DHW_entry_matches_export',np.max(abs(stages[-1][1]-native_volume))<1e-6)
    water={}
    for case,block in [('actual',nat),('reference',ref)]:
        thermal=dict(hourly=[dict(zones={'Z1':dict(power_w=float(q),air_temperature_c=float(block[1][i][4].replace(',','.')))})for i,q in enumerate(fields[case]['QH'])])
        stage_rows=[]
        for label,draw in stages:
            ss=copy.deepcopy(services);ss['zones']['Z1']['dhw_l']=draw.tolist()
            calculated=penb_systems.calculate(thermal,ss,cfg,reference=case=='reference')
            stage_rows.append(dict(stage=label,annual_volume_l=float(draw.sum()),annual_useful_DHW_kwh=float(draw.sum()*4.18*45/3600),
                DHW_source_input_kwh=calculated['zones']['Z1']['dhw_generator_input_kwh'],annual_delivered_kwh=calculated['annual_delivered_kwh'],
                annual_NPE_kwh=calculated['annual_nonrenewable_primary_kwh']))
        effects=[]
        for before,after in zip(stage_rows,stage_rows[1:]):effects.append(dict(change='persons_80_over17_to4point7' if not effects else 'normalization100_to99percent',
            volume_l=after['annual_volume_l']-before['annual_volume_l'],useful_DHW_kwh=after['annual_useful_DHW_kwh']-before['annual_useful_DHW_kwh'],
            source_input_kwh=after['DHW_source_input_kwh']-before['DHW_source_input_kwh'],delivered_kwh=after['annual_delivered_kwh']-before['annual_delivered_kwh'],NPE_kwh=after['annual_NPE_kwh']-before['annual_NPE_kwh']))
        water[case]=dict(boundary='Native terminal heatingQ; unchanged own detailed lighting and other systems. DHW volume is the only changed input.',
            stages=stage_rows,toward_native_input_effects=effects,
            total_toward_native_NPE_kwh=stage_rows[-1]['annual_NPE_kwh']-stage_rows[0]['annual_NPE_kwh'],
            total_toward_native_DHW_source_kwh=stage_rows[-1]['DHW_source_input_kwh']-stage_rows[0]['DHW_source_input_kwh'])
    report=dict(schema='seas10-own_current-fullcase-and-component-gap-ledger-1',reviewed_at='2026-10-25',
        implementation_sha256=penb_assessment.IMPLEMENTATION_SHA256,component_report_sha256=sha(output/'comparison.json'),
        source_code_sha256=sha(Path(__file__)),native_csv_sha256=sha(native_csv),own_result_sha256=sha(own/'result.json'),
        checks=checks,passed=sum(c['passed']for c in checks),total_checks=len(checks),cases=outcomes,DHW_input_effects=water,
        input_interpretation='Actual heating schedule and declared zone10kJ/m2K now align; rounded person/ventilation/absence and99%nativeDHW profiles retain explicit differences.',
        limitations=['Close annual heating is not proof of full native agreement; every hourly residual and input-rounding difference is retained.',
            'Prescribed nativeQ component replay is distinct from the independent own annual solver.',
            'Reference capacity was preserved. Annual-H recovery follows primary annual0/30% table plus explicit vendor reference convention; no output-fitted coefficient or hourly QH gate.',
            'ENEX local draft, XSD/importTODO; ISO13789complete reviewTODO.'],backend_modified=False,vendor_full_match=False,can_issue=False)
    previous=BASE/'e2e/run-006-source-correct-lighting'
    old=json.loads((previous/'result.json').read_text())
    with zipfile.ZipFile(previous/'replay.zip')as zold,zipfile.ZipFile(own/'replay.zip')as znew:
        preserved={name:gzip.decompress(zold.read(name))==gzip.decompress(znew.read(name))for name in ['services.json.gz','actual-zones.csv.gz','actual-systems.csv.gz']}
        oldref=json.loads(gzip.decompress(zold.read('reference-physical-input.json.gz')))
        newref=json.loads(gzip.decompress(znew.read('reference-physical-input.json.gz')))
    oldcfg=json.loads((previous/'configuration.json').read_text())
    newcfg=json.loads((own/'configuration.json').read_text())
    oldlocator=oldcfg['zones']['Z1']['lighting_hourly']['parameters']['source_basis']['locator']
    newlocator=newcfg['zones']['Z1']['lighting_hourly']['parameters']['source_basis']['locator']
    metadata_changes=[] if oldlocator==newlocator else [dict(path='zones.Z1.lighting_hourly.parameters.source_basis.locator',before=oldlocator,after=newlocator,numeric_operand_or_method_choice=False)]
    # Expose the source-pointer wording change; every other source field,
    # coefficient and active method choice must compare exactly.
    oldcfg['zones']['Z1']['lighting_hourly']['parameters']['source_basis']['locator']=newlocator
    preserved['configuration_numeric_and_choice_fields']=oldcfg==newcfg
    preserved['reference_physical_outdoor_flow']=all(a['airflow_m3_h']==b['airflow_m3_h'] for za,zb in zip(oldref['zones'],newref['zones'])for a,b in zip(za['hours'],zb['hours']))
    if not all(preserved.values()):raise AssertionError(preserved)
    report['source_mapped_reference_change']=dict(baseline=str(previous.relative_to(ROOT)),current=str(own.relative_to(ROOT)),
        preserved=preserved,configuration_metadata_changes=metadata_changes,old_reference_QH_kwh=old['cases']['reference']['thermal']['annual_heating_need_kwh'],
        current_reference_QH_kwh=r['cases']['reference']['thermal']['annual_heating_need_kwh'],
        correction_QH_kwh=r['cases']['reference']['thermal']['annual_heating_need_kwh']-old['cases']['reference']['thermal']['annual_heating_need_kwh'],
        audit=r['cases']['reference']['thermal']['reference_ventilation_recovery_audit'],
        basis_selection='previous_hour_air selected from independent DEKSOFT reference supply-temperature arithmetic, not from closest annual output',
        cooling_scope='Nonzero reference convention requires a separate annual-H case; active-C case currently rejected explicitly.',
        primary_legal_review='artifacts/penb-seasonal-completion-2026-10-25/systems/esbirka-primary-reference-recovery.json',
        native_hourly_previous_air_source='artifacts/penb-seasonal-completion-2026-10-25/deksoft/data_referencni_budova_pozadavek_1007787.xlsx')
    dump(output/'reference-recovery-energy-decomposition.json',report);assert json.loads((output/'reference-recovery-energy-decomposition.json').read_text())==report
    print(json.dumps(dict(artifact=str(output.relative_to(ROOT)),checks=report['passed'],actual=outcomes['actual'],reference=outcomes['reference'],DHW=water),ensure_ascii=False,indent=2))
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--native',type=Path,default=BASE/'windows/native-seas10');p.add_argument('--own',type=Path,default=BASE/'e2e/run-008-reference-final');p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();run(a.native.resolve(),a.own.resolve(),a.output.resolve())
