"""Verify the clean native BG27 run and isolate its downstream systems.

Native thermal needs are explicit boundary inputs to the conditional systems
check; they never enter our whole-building thermal solver or norm targets.
The earlier partial run and inherited, stale PDF remain negative evidence.
"""
import hashlib,json,math,re,sys
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from compare_energie_lt_controlled_run import blocks,values
from backend import penb_systems,penb_auxiliary
from backend.penb_assessment_models import Assessment,Generator,HotWater,Construction,ZoneUse
from backend.penb_auxiliary import Auxiliary
from validate_energie_basement_control import check
from backend.penb_ground_basement import Basement

OUT=ROOT/'artifacts/penb-delivery-2026-10-25/windows'
NATIVE=OUT/'native-bg27-clean-retry'

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def run():
    manifests=list((OUT/'collect-clean-retry').glob('*.stdout.txt'))
    assert len(manifests)==1
    manifest=json.loads(manifests[0].read_text(encoding='utf-8-sig'))
    assert manifest['NativeSolverExited']
    for row in manifest['Files']:
        assert Path(row['Name']).name==row['Name']
        assert sha(NATIVE/row['Name']).upper()==row['SHA256']
    source=NATIVE/'BG27_HodinovaData_Zona01.csv'
    native=blocks(source)
    atext=(NATIVE/'actual.txt').read_text();rtext=(NATIVE/'reference.txt').read_text()
    assert 'Energie 2026.0 LT' in atext and 'ČSN 730540-2 (2025)' in atext
    assert '89,0 % (distribuce tepla) + 88,0 % (sdílení tepla)' in atext
    assert '13,6 W (čerpadla)' in atext
    assert '95,0 %' in atext and '10,0 C / 60,0 °C' in atext
    assert '90,0 % (distribuce tepla) + 88,0 % (sdílení tepla)' in rtext
    input_audit=dict(scope='Conditional systems inputs; no native heating target changed',
        source_files={name:sha(NATIVE/name) for name in ['BG27.OUT','BG27_REFERENCE.out','BG27_TZB.out','BG27_HodinovaData_Zona01.csv']},
        actual_generator_efficiency=.95,actual_distribution_efficiency=.89,actual_emission_efficiency=.88,
        pump_input=dict(control_adjusted_average_w=13.6,source='Actual native protocol',
            declared_control_factor=.54,control_factor_source='Declared Czech reference-control interpretation; not a numeric cell of this native protocol',
            original_family_control_evidence='validation/penb/energie-lt-input-controls-2026-10-21/zone-controls.json Id113 variable control',
            ratio_cancels_in_this_case=True,unregulated_equivalent_power_independently_verified=False,
            reference_control_transformation_verified_by_this_run=False),
        hot_water=dict(hot_c=60,cold_c=10,draw_l_each_hour=1,pipe_length_m=0,storage_l=0),
        reference_protocol_conflicts=['Reference protocol prints0W pump but CSV has13.6Wh each active hour.',
            'Actual protocol prints508.67kWh useful DHW; declared1L/h60/10C and native fuel imply approximately508.566kWh.'])
    audit_path=OUT/'conditional-system-inputs.json'
    audit_path.write_text(json.dumps(input_audit,ensure_ascii=False,indent=2)+'\n')
    basis=dict(title='Native BG27 input documents and declared controlled-average interpretation',
        edition='Energie2026.0LT,2026-10-25',sha256=sha(audit_path),
        locator='windows/conditional-system-inputs.json; actual protocol95%,89/88%,13.6W; TV60/10C and1L/h; factor.54 is disclosed and cancels in this conditional case')
    cfg=Assessment(zones={'z':ZoneUse(profile_id='Obyt2',residential=False)},
        constructions={'wall':Construction(kind='wall',u_w_m2k=.18,capacity_j_m2k=100000)},
        reference_un20={'wall':.45},reference_values_basis='Conditional downstream comparison only; no thermal geometry derived here',
        heating=Generator(performance=.95,distribution_efficiency=.89,emission_efficiency=.88,
            auxiliary_active_w=0,auxiliary_input=Auxiliary(source_basis=basis,pump_rated_power_w=13.6,
                pump_power_basis='control_adjusted_average',pump_control_factor=.54,
                regulation_power_w=0,other_power_w=0,operating_fraction=1,operation='when_service_demand')),
        hot_water=HotWater(hot_c=60,cold_c=10,storage_l=0,pipe_length_m=0,
            generator=Generator(performance=.95,distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=0)),
        include_sensitivity=False,include_gain_attribution=False)
    draws=[float(r[9].replace(',','.'))*1000 for r in native[0][1]]
    assert max(abs(d-1) for d in draws)<1e-10
    fields={'heating_need_kwh':'Energy need for heating [Wh]',
        'heating_fuel_kwh':'Energy use for heating [Wh]',
        'dhw_fuel_kwh':'Energy use for hot water preparation [Wh]',
        'auxiliary_electricity_kwh':'Energy use for auxiliary devices including warm/cold air transport [Wh]',
        'delivered_kwh':'Total energy use [Wh]',
        'unreduced_primary_kwh':'Non-renewable primary energy use [Wh]'}
    cases={}
    for label,block,text in [('actual',native[1],atext),('reference',native[2],rtext)]:
        need=values(block,fields['heating_need_kwh'])
        thermal=dict(hourly=[dict(zones={'z':dict(power_w=float(q),air_temperature_c=20.)}) for q in need])
        services=dict(zones={'z':dict(mechanical_flow_m3_h=[0]*8760,lighting_kwh=[0]*8760,
            reference_lighting_kwh=[0]*8760,dhw_l=draws,fan_sfp_ws_m3=0,fan_count=0,residential=False)},
            other_electricity_kwh=[0]*8760,pv_irradiation_w_m2=[0]*8760)
        result=penb_systems.calculate(thermal,services,cfg,reference=label=='reference')
        # The public end-use auxiliary column is deliberately zero: pumps
        # already belong to heating. Evaluate the declared pump independently
        # and reconcile its total with the production kernel's own breakdown.
        aux,_=penb_auxiliary.evaluate(cfg.heating.auxiliary_input,need/1000,reference=label=='reference')
        assert abs(float(aux.sum())-result['auxiliary_by_end_use_kwh']['heating'])<1e-9
        assert result['auxiliary_by_end_use_kwh']['dhw']==0
        own={'heating_fuel_kwh':np.array([r['heating_kwh'] for r in result['hourly']])-aux,
            'dhw_fuel_kwh':np.array([r['dhw_kwh'] for r in result['hourly']]),
            'auxiliary_electricity_kwh':aux,
            'delivered_kwh':np.array([r['delivered_kwh'] for r in result['hourly']]),
            'unreduced_primary_kwh':np.array([r['nonrenewable_primary_kwh'] for r in result['hourly']])}
        eta=.92*.9*.88 if label=='reference' else .95*.89*.88
        checks=[]
        for metric,ours in own.items():
            target=values(block,fields[metric])/1000
            # Printed 0.001Wh cells: input-need plus output rounding, never a
            # normative acceptance tolerance and never fitted to the errors.
            limit_wh={'heating_fuel_kwh':.0005+.0005/eta,'dhw_fuel_kwh':.00055,
                'auxiliary_electricity_kwh':.0005,'delivered_kwh':.0016+.0005/eta,
                'unreduced_primary_kwh':.0025+.0005/eta}[metric]
            error=np.abs(ours-target);bad=np.flatnonzero(error>limit_wh/1000+1e-12)
            checks.append(dict(metric=metric,own_kwh=float(ours.sum()),native_kwh=float(target.sum()),
                difference_kwh=float((ours-target).sum()),maximum_hourly_difference_wh=float(error.max()*1000),
                differing_hours=len(bad),first_differing_hours=(bad[:12]+1).tolist(),
                output_rounding_limit_wh=limit_wh,normative_tolerance=False))
        targets=[('heating_need_kwh',r'Potřeba tepla na vytápění budovy za rok Q,H,nd:\s+([\d,]+) MWh'),
            ('delivered_kwh',r'Celková roční dodaná energie:\s+([\d,]+) MWh')]
        if label=='actual':targets.append(('unreduced_primary_kwh',r'Primární energie z neobnovitelných zdrojů za rok:\s+([\d,]+) MWh'))
        reconciliations=[]
        for metric,pattern in targets:
            printed=set(re.findall(pattern,text));assert len(printed)==1,(label,metric,printed)
            value=float(printed.pop().replace(',','.'))*1000
            total=float(values(block,fields[metric]).sum()/1000)
            assert abs(value-total)<=.5+1e-9
            reconciliations.append(dict(metric=metric,hourly_kwh=total,printed_kwh=value,within_printed_001mwh=True))
        cases[label]=dict(hours=8760,totals_kwh={m:float(values(block,t).sum()/1000) for m,t in fields.items()},
            export_reconciliation=reconciliations,conditional_production_system_checks=checks,
            conditional_checks_all_match_source_precision=all(c['differing_hours']==0 for c in checks),
            auxiliary_input_audit=result['auxiliary_input_audit'],thermal_solver_executed=False,
            first_and_last_heating=dict(need_wh=[float(need[0]),float(need[-1])],
                native_fuel_wh=[float(values(block,fields['heating_fuel_kwh'])[i]) for i in [0,-1]],
                declared_efficiency_fuel_wh=[float(need[i]/eta) for i in [0,-1]]))
    import gzip
    ground_input=json.loads(gzip.decompress((ROOT/'artifacts/penb-basement-three-way-2026-10-23/two-surface-control/input.json.gz').read_bytes()))
    component=check((NATIVE/'BG27.OUT').read_bytes().decode('cp1250'),Basement.model_validate(ground_input['zones'][0]['ground']))
    assert all(r['passed'] for r in component)
    output=dict(schema='penb-native-clean-retry-verification-1',native_program='Energie2026.0LT',
        completed=True,observed_runtime_seconds=342,tables=dict(inputs=8760,actual=8760,reference=8760),
        collected_after_native_solver_exited=True,source_files_verified=len(manifest['Files']),source_csv_sha256=sha(source),
        cases=cases,steady_ground_checks=component,steady_ground_checks_passed=len(component),
        whole_building_inputs_identical_to_deksoft=False,
        whole_building_difference='BG27 includes an80m²/216m³ box with65.496W/K outdoor conductance and200W people gains; the DEK isolated ground case has209.8m² and no gains, so their annual heating totals are not comparable.',
        conditional_scope='Native heating need is a boundary input to our downstream systems only; this does not validate our thermal solver, reference conventions or complete PENB.',
        first_failure=dict(reproduced_in_clean_retry=False,sharing_collision_cause_proven=False),
        conditional_input_audit=dict(path=str(audit_path.relative_to(ROOT)),sha256=sha(audit_path)),
        native_document_conflicts=input_audit['reference_protocol_conflicts'],
        inherited_pdf_used=False,complete_unsigned_penb=False,can_issue=False)
    target=OUT/'clean-retry-verification.json';target.write_text(json.dumps(output,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:output[k] for k in ['completed','tables','steady_ground_checks_passed','can_issue']},ensure_ascii=False))

if __name__=='__main__':run()
