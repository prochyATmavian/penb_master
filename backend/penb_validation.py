"""Reproducible reference checks with independent, versioned expected values."""
import hashlib
import gzip
import html
import json
import math
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from . import penb_normative as calc
from . import penb_hourly
from . import epb_research, epb_ground
from . import penb_constructions,penb_solar_iso,penb_hydronics

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'validation/penb'


def sha(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def compare(name, value, expected, *, precision=None, relative=0., absolute=0.):
    error=value-expected
    if precision is not None:
        # MPO publishes zero relative tolerance. Compare at the precision of
        # its printed result; do not invent 1% because the prose mentions it.
        q=Decimal(10)**(-precision)
        equal=Decimal(str(value)).quantize(q,rounding=ROUND_HALF_UP)==Decimal(str(expected)).quantize(q,rounding=ROUND_HALF_UP)
    else:equal=abs(error)<=max(absolute,relative*abs(expected))
    return dict(metric=name,calculated=value,expected=expected,absolute_deviation=error,
        relative_deviation_percent=100*error/expected if expected else None,
        status='pass' if equal else 'fail',published_decimals=precision,
        tolerance_percent=0 if precision is not None else relative*100,
        absolute_tolerance=0 if precision is not None else absolute)


def mpo_case(fixture):
    i=fixture['input'];actual=calc.envelope(i['elements'],i['delta_u'])
    reference=calc.envelope([dict(x,u_w_m2k=x['reference_u_w_m2k']*i['reference_reduction']) for x in i['elements']],i['reference_delta_u']*i['reference_reduction'])
    heat=calc.system_delivery(i['heating_need_kwh'],i['generation'],i['distribution'],i['emission'])
    cool=calc.system_delivery(i['cooling_need_kwh'],i['cooling_generation'],i['cooling_distribution'],i['cooling_emission'])
    water=calc.dhw(**i['dhw'])['delivered_kwh']
    light=i['floor_area_m2']*i['lighting_kwh_m2a']
    fan=i['flow_m3_h']*i['fan_sfp_ws_m3']*i['fan_hours']/3.6e6
    total=heat+cool+water+light+fan
    result=dict(htr_w_k=actual['htr_w_k'],mean_u_w_m2k=actual['mean_u_w_m2k'],
        reference_htr_w_k=reference['htr_w_k'],reference_mean_u_w_m2k=reference['mean_u_w_m2k'],
        hve_w_k=calc.ventilation(i['flow_m3_h'],i['recovery'],i['air_capacity_wh_m3k']),
        hve_cooling_w_k=calc.ventilation(i['flow_m3_h'],0,i['air_capacity_wh_m3k']),
        heating_delivered_kwh=heat,cooling_delivered_kwh=cool,dhw_delivered_kwh=water,
        lighting_delivered_kwh=light,fan_delivered_kwh=fan,total_delivered_kwh=total,
        nonrenewable_primary_kwh=calc.primary_energy(dict(gas=heat+water,electricity=cool+light+fan),i['primary_factors_historical']))
    checks=[compare(k,result[k],v,precision=fixture['precision'][k]) for k,v in fixture['expected'].items()]
    # Quantized published demand is not the original unrounded calculation.
    # Preserve a strict failed check and attach an interval diagnostic, never
    # turn it green by changing the published zero tolerance.
    heat_unc=.5/(i['generation']*i['distribution']*i['emission'])
    cool_unc=.5/(i['cooling_generation']*i['cooling_distribution']*i['cooling_emission']) if i['cooling_need_kwh'] else 0
    for check in checks:
        uncertainty={'total_delivered_kwh':heat_unc+cool_unc,
            'nonrenewable_primary_kwh':heat_unc*i['primary_factors_historical']['gas']+cool_unc*i['primary_factors_historical']['electricity']}.get(check['metric'])
        if uncertainty is not None:
            lo=check['calculated']-uncertainty;hi=check['calculated']+uncertainty
            check['input_rounding_diagnostic']=dict(minimum=lo,maximum=hi,
                published_result_interval_overlaps=(lo<=check['expected']+.5 and hi>=check['expected']-.5),
                does_not_change_strict_status=True)
    failed=[c for c in checks if c['status']=='fail']
    if failed and all(c['metric'] in ['total_delivered_kwh','nonrenewable_primary_kwh'] for c in failed):
        # Joint feasibility, not two unrelated uncertainty intervals. The
        # witness is a diagnostic and never becomes a solver input.
        from scipy.optimize import linprog
        names=['heating_delivered_kwh','dhw_delivered_kwh','cooling_delivered_kwh','lighting_delivered_kwh','fan_delivered_kwh']
        factors=i['primary_factors_historical'];weights=[factors['gas'],factors['gas'],factors['electricity'],factors['electricity'],factors['electricity']]
        bounds=[(fixture['expected'][k]-.5,fixture['expected'][k]+.5-1e-8) for k in names];bounds[3]=(light,light)
        a=[];b=[]
        for row,key in zip([[1.]*5,weights],['total_delivered_kwh','nonrenewable_primary_kwh']):
            target=fixture['expected'][key];a.extend([row,[-v for v in row]]);b.extend([target+.5-1e-8,-target+.5])
        feasible=linprog([0.]*5,A_ub=a,b_ub=b,bounds=bounds,method='highs')
        for check in failed:
            check['resolution']=dict(status='explained_source_quantization',strict_status_preserved=True,
                joint_published_rounding_constraints_feasible=bool(feasible.success),
                witness_end_uses_kwh=dict(zip(names,feasible.x.tolist())) if feasible.success else None,
                witness_is_original_unrounded_data=False,
                reason='Přesný součet nelze z publikovaných zaokrouhlených údajů reprodukovat, protože původní nezaokrouhlené mezivýsledky nejsou zveřejněné a dílčí test navíc obsahuje výslovně doplněné konstanty TV.')
    return dict(id=fixture['id'],scope=fixture['scope'],status='fail' if any(x['status']=='fail' for x in checks) else 'pass',
        full_case_validated=False,source_pages=fixture['input_pages']+fixture['expected_pages'],
        tolerance_pages=fixture['tolerance_pages'],supplied_boundary_inputs=fixture['supplied_boundary_inputs'],
        unvalidated=fixture['unvalidated'],checks=checks,
        additional_assumptions=fixture.get('additional_assumptions'),
        note='Potřeby tepla/chladu jsou zveřejněné zaokrouhlené vstupy dílčího testu. Jejich výpočet nebyl tímto ověřen. Neshody součtů zůstávají viditelné.')


def epb_case(f):
    result=calc.monthly_heating(calc.MonthlyZone.model_validate(f['input']))
    tolerances={k:f['tolerance'][k] for k in ['relative','absolute']}
    checks=[compare(k,result[k],v,**tolerances) for k,v in f['expected'].items() if k!='monthly']
    for expected,row in zip(f['expected']['monthly'],result['monthly']):
        checks.extend(compare(f'month{expected["month"]:02d}.{k}',row[k],v,**tolerances) for k,v in expected.items() if k!='month')
    return dict(id=f['id'],scope=f['scope'],status='fail' if any(x['status']=='fail' for x in checks) else 'pass',
        full_case_validated=False,monthly_heating_scope_validated=all(x['status']=='pass' for x in checks),
        extraction=f['extraction'],tolerance=f['tolerance'],checks=checks,
        unvalidated=['Hourly dynamics, cooling, full Czech PENB'])


def epb_hourly_case(manifest):
    """Expected outputs are read here only; the solver never opens fixtures."""
    base = DATA / 'epb-2026'
    for key in ['input', 'expected']:
        path = base / manifest[key + '_file']
        if path.parent != base or sha(path) != manifest[key + '_sha256']:
            raise ValueError('Otisk hodinové reference EPB neodpovídá.')
    case = penb_hourly.HourlyZone.model_validate(json.loads(gzip.decompress((base / manifest['input_file']).read_bytes())))
    expected = json.loads(gzip.decompress((base / manifest['expected_file']).read_bytes()))
    result = penb_hourly.calculate(case,arithmetic_policy='epb_vba_single')
    checks = []
    tolerance = manifest['tolerance']
    for key in ['annual_heating_need_kwh', 'annual_cooling_need_kwh']:
        checks.append(compare(key, result[key], expected[key], absolute=tolerance['absolute_kwh']))
    for actual, target in zip(result['monthly'], expected['monthly']):
        for key in ['heating_need_kwh', 'cooling_need_kwh']:
            checks.append(compare(f'month{target["month"]:02d}.{key}', actual[key], target[key], absolute=tolerance['absolute_kwh']))
    # Max error across ALL 8760 hours, not a selected favourable subset.
    for key in ['power_w', 'operative_temperature_c', 'air_temperature_c', 'radiant_temperature_c']:
        maximum = max(abs(a[key] - b[key]) for a, b in zip(result['hourly'], expected['hourly']))
        tol = tolerance['absolute_w'] if key == 'power_w' else tolerance['absolute_k']
        checks.append(compare(f'8760h.max_abs_error.{key}', maximum, 0., absolute=tol))
    return dict(id=manifest['id'], scope=manifest['scope'],
        status='pass' if all(c['status'] == 'pass' for c in checks) else 'fail',
        full_case_validated=False, checks=checks, tolerance=tolerance,
        extraction=manifest['extraction'], source_anomalies=manifest['source_anomalies'],
        maximum_matrix_residual_w=result['maximum_matrix_residual_w'],
        initialization=manifest['initial_temperature_basis'],
        arithmetic_policy=result['arithmetic_policy'],maximum_source_arithmetic_roundoff_w=result['maximum_source_arithmetic_roundoff_w'],
        note='Přímá reprodukce EPB včetně doloženého Single doplňku vnitřních zisků; jeho nepatrný přebytek je samostatně vykázaný a nepoužívá se ve výchozí konzervativní bilanci budovy. Původní přísné tolerance a očekávané výsledky jsou nezměněné; tolerance není předepsána normou.',
        unvalidated=['České národní volby', 'ISO vlastní úplné zkoušky', 'Zemina a více zón', 'Úplný PENB'])


def epb_research_cases():
    """Source-backed slab and annual house; expected values never feed physics."""
    base=DATA/'epb-2026'
    manifest=json.loads((base/'SFHn-research.json').read_text())
    if sha(base/'demo.zip')!=manifest['source_archive_sha256']:
        raise ValueError('Otisk originálu EPB neodpovídá.')
    for key in ['input','expected']:
        path=base/manifest[key+'_file']
        if path.parent!=base or sha(path)!=manifest[key+'_sha256']:
            raise ValueError('Otisk reference rodinného domu EPB neodpovídá.')
    case=epb_research.Zone.model_validate(json.loads(gzip.decompress((base/manifest['input_file']).read_bytes())))
    expected=json.loads(gzip.decompress((base/manifest['expected_file']).read_bytes()))
    ground=epb_ground.calculate(case.ground)
    ground_checks=[compare(k,ground[k],v,relative=1e-12,absolute=1e-10) for k,v in expected['ground'].items() if k!='monthly']
    for actual,target in zip(ground['monthly'],expected['ground']['monthly']):
        ground_checks.extend(compare(f'month{target["month"]:02d}.{k}',actual[k],v,relative=1e-12,absolute=1e-10) for k,v in target.items() if k!='month')
    thermal=epb_research.calculate(case,include_hourly=True,arithmetic_policy='epb_vba_single')
    target=expected['thermal'];tolerance=manifest['tolerance']
    thermal_checks=[compare(k,thermal[k],target[k],absolute=tolerance['absolute_kwh']) for k in ['annual_heating_need_kwh','annual_cooling_need_kwh']]
    for actual,target_month in zip(thermal['monthly'],target['monthly']):
        thermal_checks.extend(compare(f'month{target_month["month"]:02d}.{k}',actual[k],target_month[k],absolute=tolerance['absolute_kwh']) for k in ['heating_need_kwh','cooling_need_kwh'])
    for k in target['hourly'][0]:
        error=max(abs(a[k]-b[k]) for a,b in zip(thermal['hourly'],target['hourly']))
        thermal_checks.append(compare('8760h.max_abs_error.'+k,error,0.,absolute=tolerance['absolute_w'] if k=='power_w' else tolerance['absolute_k']))
    common=dict(full_case_validated=False,source_url=manifest['source_url'],extraction=manifest['extraction'],
        source_anomalies='; '.join(manifest['source_anomalies']),
        unvalidated=['České národní volby, suterény, propojené místnosti, úplné systémy/OZE a PENB'])
    return [dict(**common,id='EPB-2026-SFHn-slab',scope='Calc_GrFl: deska na zemině, 10 veličin a 12 × 8 měsíčních hodnot',
        status='pass' if all(c['status']=='pass' for c in ground_checks) else 'fail',checks=ground_checks,
        note='Původní tabulka včetně výslovného nulového operandu Input_GrFl!D28; správnost odkazu proti normě nebyla potvrzena.'),
        dict(**common,id='EPB-2026-SFHn-hourly',scope='Roční citelná bilance příkladu domu se zeminou a vnitřní hmotou PART',
        status='pass' if all(c['status']=='pass' for c in thermal_checks) else 'fail',checks=thermal_checks,
        maximum_matrix_residual_w=thermal['maximum_matrix_residual_w'],tolerance=tolerance,
        arithmetic_policy=thermal['arithmetic_policy'],maximum_source_arithmetic_roundoff_w=thermal['maximum_source_arithmetic_roundoff_w'],
        note='Přísná reprodukce celého roku včetně Single doplňku vnitřních zisků; shoda všech hodnot nepotvrzuje celý český PENB.')]


def construction_case(fixture):
    result=penb_constructions.calculate(penb_constructions.Assembly.model_validate(fixture['input']))
    checks=[compare(k,result[k],v,precision=fixture['precision'][k]) for k,v in fixture['expected'].items()]
    for c in checks:
        if c['status']=='fail' and c['metric']=='corrected_u_w_m2k' and fixture['id']=='ISO6946-TGD2022-A1-calculated-stainless':
            base=result['uncorrected_u_w_m2k'];correction=result['applied_correction_w_m2k']
            early_base=Decimal(str(base)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
            early_correction=Decimal(str(correction)).quantize(Decimal('.001'),rounding=ROUND_HALF_UP)
            early_result=(early_base+early_correction).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
            if early_result==Decimal(str(c['expected'])):
                c['resolution']=dict(status='explained_premature_source_rounding',strict_status_preserved=True,
                    rounded_base=str(early_base),rounded_correction=str(early_correction),published_procedure_result=str(early_result),
                    unrounded_correct_result=base+correction,
                    reason='Publikované U 0,19 vychází z předčasného zaokrouhlení základního U a přirážky, zatímco výpočet bez tohoto zaokrouhlení dává správně 0,18 a normový engine nesmí převzít chybu příkladu.')
    return dict(id=fixture['id'],scope=fixture['scope'],status='pass' if all(c['status']=='pass' for c in checks) else 'fail',
        full_case_validated=False,checks=checks,source_url=fixture['source_url'],source_sha256=fixture['source_sha256'],
        supplied_boundary_inputs=fixture['supplied_boundary_inputs'],unvalidated=fixture['unvalidated'],
        reason=fixture.get('source_anomaly',''),
        note='Nezávislé veřejné vládní příklady ověřují jen uvedené dílčí veličiny v publikované přesnosti; nejsou českým normovým zadáním ani úplnou zkouškou příloh ISO 6946.')


def solar_cases():
    import numpy as np
    base=DATA/'solar-2019';manifest=json.loads((base/'source.json').read_text())
    if sha(base/'demo.zip')!=manifest['sha256']:raise ValueError('Otisk původního solárního příkladu neodpovídá.')
    results=[]
    for f in manifest['cases']:
        values={}
        for key in ['input','expected']:
            path=base/f[key+'_file']
            if path.parent!=base or sha(path)!=f[key+'_sha256']:raise ValueError('Otisk solárního vstupu nebo reference neodpovídá.')
            values[key]=json.loads(gzip.decompress(path.read_bytes()))
        result=penb_solar_iso.transpose(**values['input']);checks=[]
        error=float(np.max(np.abs(np.array(values['expected']['altitude_deg'])-result['geometry']['altitude_deg'])))
        checks.append(compare('8760h.max_abs_error.altitude_deg',error,0,absolute=f['tolerance_degrees']))
        for plane,components in values['expected']['planes'].items():
            for key,targets in components.items():
                error=float(np.max(np.abs(np.array(targets)-result['planes'][plane][key])))
                checks.append(compare('8760h.'+plane+'.max_abs_error.'+key,error,0,absolute=f['tolerance_w_m2']))
        results.append(dict(id='EPB-2019-solar-'+f['id'],scope='8760 hodin × osm celkových a osm difuzních ozáření',
            status='pass' if all(c['status']=='pass' for c in checks) else 'fail',checks=checks,full_case_validated=False,
            source_url=manifest['landing_url'],source_sha256=manifest['sha256'],
            epsilon_coefficient=result['epsilon_coefficient'],
            note='Přímá reprodukce původní tabulky EPB včetně její konstanty epsilon 1,104; odlišná varianta 1,014 není tímto porovnáním normově potvrzena.',
            unvalidated=['Kontrola konstanty proti licencované normě a české volby','Stínění a klimatický převod BR na DNI','Úplný PENB']))
    return results,dict(id='EPB-2019-solar',url=manifest['landing_url'],sha256=manifest['sha256'])


def heating_circuit_suite():
    """Keep physical differences; separately reproduce saved source iteration."""
    from .penb_reference_iteration import cached_emitter_inputs
    base=DATA/'systems-2021';manifest=json.loads((base/'source.json').read_text())
    if sha(base/'original.xlsm')!=manifest['sha256']:raise ValueError('Otisk zdrojového příkladu soustav neodpovídá.')
    values={}
    for name in ['input','expected']:
        path=base/manifest[name+'_file']
        if path.parent!=base or sha(path)!=manifest[name+'_sha256']:raise ValueError('Otisk vstupů nebo výsledků okruhu neodpovídá.')
        values[name]=json.loads(gzip.decompress(path.read_bytes()))
    if len(values['input']['rows'])!=manifest['intervals'] or len(values['expected'])!=manifest['intervals']:
        raise ValueError('Neshodný počet referenčních intervalů okruhu.')
    convergence=manifest['reference_convergence_explanation']
    predictions=cached_emitter_inputs(values['input']['rows'],
        iteration_enabled=manifest['workbook_calculation_settings']['iterate'],maximum_change=convergence['maximum_change'])
    differences=[];maximum=0.;matches=0;replay_matches=0;replay_maximum=0.;predicted=[]
    for row,target,prediction in zip(values['input']['rows'],values['expected'],predictions):
        fields={k:v for k,v in row.items() if k not in ['interval','original_heating_demand_empty']}
        result=penb_hydronics.circuit(penb_hydronics.Circuit.model_validate({**values['input']['configuration'],**fields}))
        error=max(abs(result[k]-target[k]) for k in target);maximum=max(maximum,error)
        replay=penb_hydronics.circuit(penb_hydronics.Circuit.model_validate({**values['input']['configuration'],**fields,
            'energy_input_kwh':prediction['energy_input_kwh']}))
        replay_error=max(abs(replay[k]-target[k]) for k in target);replay_maximum=max(replay_maximum,replay_error)
        replay_matches+=replay_error<=1e-9
        if prediction['previous_interval_input_used']:predicted.append(row['interval'])
        if error<=1e-9:matches+=1
        else:differences.append(dict(interval=row['interval'],maximum_temperature_error_k=error,
            supplied_input=fields,published=target,calculated={k:result[k] for k in target},
            resolution=(dict(kind='source_iterative_convergence',previous_input_kwh=prediction['energy_input_kwh'],
                input_change_kwh=prediction['input_change_kwh'],reproduced_temperature_error_k=replay_error,
                reason='Uložené teploty odpovídají vstupu předchozí hodiny při změně pod výchozí iterační mezí Excelu 0,001; fyzikální výpočet dál používá aktuální vstup.')
                if prediction['previous_interval_input_used'] and replay_error<=1e-9 else None)))
    unexplained=sum(not d['resolution'] for d in differences)
    return dict(status='saved_source_iteration_reproduced' if replay_matches==manifest['intervals'] and not unexplained else 'diagnostic_source_comparison',scope=manifest['scope'],
        compared_intervals=manifest['intervals'],matching_intervals=matches,mismatching_intervals=len(differences),
        explained_source_iteration_differences=len(differences)-unexplained,unexplained_differences=unexplained,
        positive_demand_intervals=manifest['positive_demand_intervals'],maximum_temperature_error_k=maximum,
        source_iteration_replay=dict(matching_intervals=replay_matches,maximum_temperature_error_k=replay_maximum,
            inputs_only_predicted_intervals=predicted,**convergence),
        differences=differences,numerical_comparison_threshold_k=1e-9,threshold_is_normative_acceptance=False,
        full_case_validated=False,full_czech_penb_validated=False,can_issue=False,
        source_url=manifest['landing_url'],source_sha256=manifest['sha256'],
        reason=(f'Všech {manifest["intervals"]} uložených teplot okruhu reprodukuje samostatné vysvětlení iteračního chování zdroje; {len(differences)-unexplained} odchylek fyzikálního výpočtu zůstává viditelných a {unexplained} nevysvětlených.' if not unexplained else f'{unexplained} odchylek okruhu zůstává nevysvětlených.'))


def basement_wall_suite():
    """Published BBA component bounds, not a full-case normative receipt."""
    from decimal import Decimal,ROUND_HALF_UP
    from .penb_ground_basement import Basement,calculate
    base=DATA/'ground-basement-bba-2025';source=json.loads((base/'source.json').read_text())
    if sha(base/'original.pdf')!=source['sha256'] or sha(base/source['cases_file'])!=source['cases_sha256']:
        raise ValueError('Otisk původní reference suterénní stěny neodpovídá.')
    cases=json.loads((base/source['cases_file']).read_text());checks=[]
    for row in cases['rows']:
        c=Basement.model_validate(dict(method='ISO-13370:2017-basement',operation='heated',
            source_basis=dict(title='Public BBA basement wall targets',edition='22/6048 PS3 Issue2 / 2025-04-29',sha256=source['sha256'],locator=cases['source_locator']),
            area_m2=100,exposed_perimeter_m=50,**cases['source_inputs'],
            floor_resistance_m2k_w=row['floor_resistance_lower_bound_m2k_w'],wall_resistance_m2k_w=row['wall_resistance_m2k_w'],
            ground_volumetric_capacity_j_m3k=2e6,interior_surface_resistance_m2k_w=.17,exterior_surface_resistance_m2k_w=.04,
            perimeter_bridge_w_mk=0,internal_mean_c=20,internal_amplitude_k=0,external_mean_c=10,external_amplitude_k=10,minimum_temperature_month=1))
        result=calculate(c)
        if not result['equivalent_wall_thickness_m']<result['equivalent_floor_thickness_m']:
            raise ValueError('Nedoložené podlahové vrstvy by mohly ovlivnit porovnávanou stěnu.')
        u=result['basement_wall_u_w_m2k'];rounded=float(Decimal(str(u)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP))
        target=row['maximum_target_u_w_m2k']
        checks.append(dict(id=row['id'],calculated_u_w_m2k=u,published_maximum_target_u_w_m2k=target,
            calculated_rounded_to_publication=rounded,published_precision_maximum_satisfied=rounded<=target,
            unrounded_maximum_satisfied=u<=target,unrounded_target_exceedance_w_m2k=max(0.,u-target)))
    return dict(status='bounded_published_targets_compared',checks=checks,compared_targets=len(checks),
        published_precision_matches=sum(r['published_precision_maximum_satisfied'] for r in checks),
        raw_target_exceedances=sum(not r['unrounded_maximum_satisfied'] for r in checks),
        source=cases,full_case_validated=False,full_czech_penb_validated=False,can_issue=False,
        reason='Sedm zaokrouhlených maximálních U stěny odpovídá veřejným cílům BBA; jeden nezaokrouhlený výsledek cíl mírně převyšuje a zůstává číselně zveřejněný, celé suterény tím nejsou nezávisle ověřené.')


def boiler_component_suite():
    from .penb_boiler import Interval,calculate
    base=DATA/'boiler-2013';f=json.loads((base/'components.json').read_text());source=json.loads((base/'source.json').read_text())
    if sha(base/'original.xls')!=f['source_sha256'] or sha(base/'components.json')!=source['components_sha256']:
        raise ValueError('Otisk původního kotlového příkladu nebo dílčích vstupů neodpovídá.')
    r=calculate(Interval.model_validate(f['input']))
    checks=[dict(compare(key,r[key],row['value'],absolute=f['absolute_tolerance']),source_cell=row['cell']) for key,row in f['expected'].items()]
    return dict(status='bounded_component_caches_compared',compared_quantities=len(checks),
        matching_quantities=sum(c['status']=='pass' for c in checks),checks=checks,
        full_example_rejected=True,source=f,full_case_validated=False,can_issue=False,
        reason=f['reason'],scope=f['scope'])


def distribution_component_suite():
    from .penb_distribution import Hour,calculate
    base=DATA/'distribution-2014';f=json.loads((base/'components.json').read_text());source=json.loads((base/'source.json').read_text())
    if sha(base/'original.xlsm')!=f['source_sha256'] or sha(base/'components.json')!=source['components_sha256']:
        raise ValueError('Otisk původního příkladu rozvodu nebo jeho dílčích vstupů neodpovídá.')
    r=calculate(Hour.model_validate(f['input']))
    checks=[dict(compare(key,r[key],row['value'],absolute=f['absolute_tolerance']),source_cell=row['cell']) for key,row in f['expected'].items()]
    row=f['pipe_recovery'];checks.append(dict(compare('recoverable_pipe_kwh',r['recovery_by_zone_kwh']['room']-r['recoverable_auxiliary_kwh'],row['value'],absolute=f['absolute_tolerance']),source_cell=row['cell']))
    return dict(status='bounded_component_caches_compared',compared_quantities=len(checks),
        matching_quantities=sum(c['status']=='pass' for c in checks),checks=checks,
        full_example_rejected=True,source=f,full_case_validated=False,can_issue=False,
        reason=f['reason'],scope=f['scope'])


def iso_source_issue_audit():
    """Author's dated observations are evidence, never replacement targets."""
    base=DATA/'iso52016-source-issues-2022';s=json.loads((base/'source.json').read_text())
    for source in s['sources']:
        p=base/source['file']
        if p.parent!=base or sha(p)!=source['sha256']:raise ValueError('Otisk autorského vysvětlení rozporů ISO neodpovídá.')
    return dict(status='informal_author_evidence_checked',sources=s['sources'],locators=s['locators'],findings=s['findings'],
        official_corrigendum=False,expected_values_or_tolerances_changed=False,production_solver_fitted=False,
        full_normative_suite_validated=False,reason=s['remaining_reason'])


def iso_climate_suite():
    """Six source-bound runs, no invented acceptance tolerance or green badge.

    These are input-comparison diagnostics until the test-cell transcription
    is complete; neither their execution nor a small difference validates ISO.
    """
    base=DATA/'iso52016-2017'
    manifest=json.loads((base/'source.json').read_text())
    if sha(base/manifest['climate_file'])!=manifest['climate_sha256']:
        raise ValueError('Otisk původního klimatického souboru ISO neodpovídá.')
    # A few independently read annual facts, not a reproduction of tables.
    # The conflicting Czech case-900 energy entries are deliberately omitted.
    facts={'600':(5133.,7503.),'640':(3112.,7057.),'940':(1303.,3261.)}
    results=[]
    for item in manifest['cases']:
        p=base/item['input_file']
        if p.parent!=base or sha(p)!=item['input_sha256']:
            raise ValueError('Otisk vstupu testovacího případu ISO neodpovídá.')
        case=penb_hourly.HourlyZone.model_validate(json.loads(gzip.decompress(p.read_bytes())))
        result=penb_hourly.calculate(case)
        ts=[h['operative_temperature_c'] for h in result['hourly']]
        powers=[h['power_w'] for h in result['hourly']]
        annual=dict(heating_need_kwh=result['annual_heating_need_kwh'],cooling_need_kwh=result['annual_cooling_need_kwh'])
        deviations=[]
        if item['id'] in facts:
            for (key,value),target in zip(annual.items(),facts[item['id']]):
                deviations.append(dict(metric=key,calculated=value,published_annual=target,
                    absolute_deviation=value-target,relative_deviation_percent=100*(value-target)/target,
                    source_locator='ČSN EN ISO 52016-1:2019 §7.2.4, tab.28/29; integer kWh',status='reported_not_accepted'))
        by_month=[]
        offset=0
        for row,n in zip(result['monthly'],penb_hourly.MONTH_HOURS):
            by_month.append(dict(**row,mean_operative_c=sum(ts[offset:offset+n])/n));offset+=n
        days={}
        for label,start in [('January_04',3*24),('July_27',(sum(penb_hourly.MONTH_HOURS[:6])+26*24))]:
            days[label]=result['hourly'][start:start+24]
        results.append(dict(id=item['id'],input_sha256=item['input_sha256'],status='diagnostic_only',
            annual=annual,monthly=by_month,selected_days=days,mean_operative_c=sum(ts)/8760,
            minimum_operative_c=min(ts),maximum_operative_c=max(ts),peak_heating_w=max(0,max(powers)),
            peak_cooling_w=max(0,-min(powers)),maximum_matrix_residual_w=result['maximum_matrix_residual_w'],
            published_deviations=deviations))
    return dict(executed_cases=len(results),status='input_comparison_in_progress',full_normative_suite_validated=False,
        acceptance_tolerance=None,source=manifest,cases=results,source_issue_audit=iso_source_issue_audit(),
        reason='Normové případy nejsou přijaty, protože doložené historické změny akumulačních uzlů, zisků a chybné tabulky vyžadují uzavřít přepis příslušné verze vstupů i formální stav opravy.')


def run_archived_diagnostics():
    cases=[];sources=[]
    try:
        fixtures_path=DATA/'mpo-2014/cases.json';fixtures=json.loads(fixtures_path.read_text())
        original=DATA/'mpo-2014/reference.pdf'
        if any(sha(original)!=f['source_sha256'] for f in fixtures):raise ValueError('Otisk originálu MPO neodpovídá.')
        sources.append(dict(id='MPO-2014',url=json.loads((DATA/'mpo-2014/source.json').read_text())['url'],sha256=sha(original),fixture_sha256=sha(fixtures_path)))
        cases.extend(mpo_case(f) for f in fixtures)
    except (OSError,ValueError,KeyError) as e:
        cases.append(dict(id='MPO-2014',status='blocked',scope='Historical references',reason=str(e),checks=[]))
    for name in ['BEST600','BEST940']:
        try:
            p=DATA/f'epb-2026/{name}.json';f=json.loads(p.read_text());z=DATA/'epb-2026/demo.zip'
            if sha(z)!=f['source_archive_sha256']:raise ValueError('Otisk originálu EPB neodpovídá.')
            sources.append(dict(id='EPB-2026-'+name,url=calc.EPB_URL,sha256=sha(z),fixture_sha256=sha(p),license='CC BY-NC-ND 4.0; local research, unmodified original'))
            cases.append(epb_case(f))
        except (OSError,ValueError,KeyError) as e:
            cases.append(dict(id='EPB-2026-'+name,status='blocked',scope='ISO 52016 monthly example',reason=str(e),checks=[]))
        try:
            p=DATA/f'epb-2026/{name}-hourly.json';f=json.loads(p.read_text());z=DATA/'epb-2026/demo.zip'
            if sha(z)!=f['source_archive_sha256']:raise ValueError('Otisk originálu EPB neodpovídá.')
            sources.append(dict(id=f['id'],url=calc.EPB_URL,sha256=sha(z),fixture_sha256=sha(p),license='CC BY-NC-ND 4.0; local research, unmodified original'))
            cases.append(epb_hourly_case(f))
        except (OSError,ValueError,KeyError) as e:
            cases.append(dict(id='EPB-2026-'+name+'-hourly',status='blocked',scope='ISO 52016 hourly example',reason=str(e),checks=[]))
    try:
        cases.extend(epb_research_cases())
    except (OSError,ValueError,KeyError) as e:
        cases.append(dict(id='EPB-2026-SFHn',status='blocked',scope='Slab and annual house research examples',reason=str(e),checks=[]))
    try:
        p=DATA/'constructions/cases.json';fixtures=json.loads(p.read_text());original=DATA/'constructions/tgd-l-2022.pdf'
        if any(sha(original)!=f['source_sha256'] for f in fixtures):raise ValueError('Otisk originálu referencí skladeb neodpovídá.')
        sources.append(dict(id='ISO6946-TGD2022',url=fixtures[0]['source_url'],sha256=sha(original),fixture_sha256=sha(p)))
        cases.extend(construction_case(f) for f in fixtures)
        p=DATA/'constructions/corrections-cases.json';correction_fixtures=json.loads(p.read_text())
        if any(sha(original)!=f['source_sha256'] for f in correction_fixtures):raise ValueError('Otisk originálu referencí korekcí neodpovídá.')
        sources.append(dict(id='ISO6946-TGD2022-corrections',url=correction_fixtures[0]['source_url'],sha256=sha(original),fixture_sha256=sha(p)))
        cases.extend(construction_case(f) for f in correction_fixtures)
    except (OSError,ValueError,KeyError) as e:
        cases.append(dict(id='ISO6946-TGD2022',status='blocked',scope='Opaque component independent examples',reason=str(e),checks=[]))
    # Current Czech public legislation checks, independent of the old MPO factors.
    checks=[compare('gas_factor',calc.CZ_NREN['gas'],1.),compare('electricity_factor',calc.CZ_NREN['electricity'],2.1),
        compare('wood_factor',calc.CZ_NREN['wood'],.1),
        compare('primary_1000gas_100electricity',calc.primary_energy({'gas':1000,'electricity':100},calc.CZ_NREN),1210.)]
    checks.append(compare('reference_primary_by_end_use',calc.reference_primary_energy({'heating':1000,'dhw':200,'lighting':100,'auxiliary':10}),1431.))
    for indicator,actual,reference,expected in [('nonrenewable_primary',80,100,'A'),('nonrenewable_primary',120,100,'B'),
        ('nonrenewable_primary',160,100,'C'),('delivered',120,100,'C'),('heating_cooling',110,100,'C'),('mean_u',.48,.4,'C')]:
        got=calc.classify(indicator,actual,reference)['energy_class']
        checks.append(dict(metric=f'class.{indicator}.{actual}/{reference}',calculated=got,expected=expected,status='pass' if got==expected else 'fail'))
    cases.append(dict(id='CZ-264-222-2024',scope='Public annex 2 class limits and annex 3 nonrenewable factors only',
        status='pass' if all(x['status']=='pass' for x in checks) else 'fail',full_case_validated=False,checks=checks,source_url=calc.DECREE_URL))
    try:iso_suite=iso_climate_suite()
    except (OSError,ValueError,KeyError) as e:iso_suite=dict(status='blocked',executed_cases=0,full_normative_suite_validated=False,reason=str(e))
    try:systems_suite=heating_circuit_suite()
    except (OSError,ValueError,KeyError) as e:systems_suite=dict(status='blocked',full_case_validated=False,reason=str(e))
    try:basement_suite=basement_wall_suite()
    except (OSError,ValueError,KeyError) as e:basement_suite=dict(status='blocked',full_case_validated=False,reason=str(e))
    try:boiler_suite=boiler_component_suite()
    except (OSError,ValueError,KeyError) as e:boiler_suite=dict(status='blocked',full_case_validated=False,reason=str(e))
    try:distribution_suite=distribution_component_suite()
    except (OSError,ValueError,KeyError) as e:distribution_suite=dict(status='blocked',full_case_validated=False,reason=str(e))
    original_checks=[c for x in cases for c in x['checks']]
    try:
        extra,source=solar_cases();cases.extend(extra);sources.append(source)
    except (OSError,ValueError,KeyError) as e:
        cases.append(dict(id='EPB-2019-solar',status='blocked',scope='Perez solar transposition',reason=str(e),checks=[]))
    all_checks=[c for x in cases for c in x['checks']]
    return dict(version='penb-reference-report-2',engine=calc.VERSION,hourly_engine=penb_hourly.VERSION,
        hourly_implementation_sha256=penb_hourly.IMPLEMENTATION_SHA256,implementation_sha256=calc.IMPLEMENTATION_SHA256,
        energyplus_used=False,can_issue=False,full_czech_penb_validated=False,
        status='fail' if any(c['status']=='fail' for c in cases) else 'incomplete',
        summary=dict(cases=len(cases),passed_cases=sum(c['status']=='pass' for c in cases),failed_cases=sum(c['status']=='fail' for c in cases),
            checks=len(all_checks),passed_checks=sum(c['status']=='pass' for c in all_checks),failed_checks=sum(c['status']=='fail' for c in all_checks),
            explained_source_conflicts=sum(c['status']=='fail' and bool(c.get('resolution')) for c in all_checks),
            unexplained_failed_checks=sum(c['status']=='fail' and not c.get('resolution') for c in all_checks)),
        original_410_checks=dict(checks=len(original_checks),passed=sum(c['status']=='pass' for c in original_checks),
            strict_failed=sum(c['status']=='fail' for c in original_checks),
            explained_source_conflicts=sum(c['status']=='fail' and bool(c.get('resolution')) for c in original_checks),
            unexplained_failed=sum(c['status']=='fail' and not c.get('resolution') for c in original_checks),
            expected_values_and_tolerances_changed=False),
        cases=cases,sources=sources,iso52016_climate_suite=iso_suite,heating_circuit_comparison=systems_suite,basement_wall_comparison=basement_suite,boiler_component_comparison=boiler_suite,distribution_component_comparison=distribution_suite,not_run=[
            'MPO: úplné výpočty potřeb z původních klimadat TNI 73 0331 a zbývající příklady 04–24.',
            'Přijetí šesti hodinových případů ISO 52016: běhy s původním klimatem již existují, převod buňky a publikované rozpory zůstávají otevřené; mezní stavy a více zón nejsou úplně ověřené.',
            'Úplná současná česká referenční budova, TZB, suterény a další rozsah zeminy mimo desku EPB, OZE a ENEX.'],
        policy='Neshody se neskrývají. 0 % MPO se porovnává v publikované přesnosti. Historická validace není validace současné legislativy. Dílčí test není celý PENB.')


def run():
    from .penb_current_validation import run as current
    return current()


def report_html(report):
    if report.get('validation_policy')=='current_editions_only':
        from .penb_current_validation import report_html as current_html
        return current_html(report)
    e=lambda x:html.escape(str(x),quote=True)
    sections=[]
    for case in report['cases']:
        rows=''.join('<tr><td>'+e(x['metric'])+'</td><td>'+e(x['expected'])+'</td><td>'+e(x['calculated'])+'</td><td>'+e(x.get('absolute_deviation',''))+'</td><td class="'+x['status']+'">'+e(x['status'])+'</td><td>'+e(x.get('resolution',{}).get('reason',''))+'</td></tr>' for x in case['checks'])
        sections.append('<section><h2>'+e(case['id'])+' · '+e(case['status'])+'</h2><p>'+e(case['scope'])+'</p><p>'+e(case.get('note',''))+'</p><p>'+e(case.get('source_anomalies',''))+'</p><p>'+e(case.get('tolerance',''))+'</p><table><tr><th>Ukazatel</th><th>Reference</th><th>Výpočet</th><th>Odchylka</th><th>Kontrola</th><th>Vysvětlení neshody</th></tr>'+rows+'</table></section>')
    diagnostic=report.get('heating_circuit_comparison')
    if diagnostic:
        sections.append('<section><h2>Otopný okruh – fyzikální výpočet a reprodukce uložených iterací</h2><p>'+e(diagnostic.get('reason',''))+'</p><p>'+e({k:v for k,v in diagnostic.items() if k not in ['differences','reason']})+'</p><table><tr><th>Interval</th><th>Největší odchylka K</th><th>Vysvětlení</th></tr>'+''.join('<tr><td>'+e(r['interval'])+'</td><td>'+e(r['maximum_temperature_error_k'])+'</td><td>'+e((r.get('resolution') or {}).get('reason',''))+'</td></tr>' for r in diagnostic.get('differences',[]))+'</table></section>')
    basement=report.get('basement_wall_comparison')
    if basement:
        sections.append('<section><h2>Suterénní stěna – dílčí veřejné cíle BBA</h2><p>'+e(basement.get('reason',''))+'</p><table><tr><th>Případ</th><th>Výpočet U</th><th>Cíl U</th><th>Shoda v publikované přesnosti</th><th>Překročení nezaokrouhleného cíle</th></tr>'+''.join('<tr><td>'+e(r['id'])+'</td><td>'+e(r['calculated_u_w_m2k'])+'</td><td>'+e(r['published_maximum_target_u_w_m2k'])+'</td><td>'+e(r['published_precision_maximum_satisfied'])+'</td><td>'+e(r['unrounded_target_exceedance_w_m2k'])+'</td></tr>' for r in basement.get('checks',[]))+'</table></section>')
    boiler=report.get('boiler_component_comparison')
    if boiler:
        sections.append('<section><h2>Kotel – oddělené dílčí výsledky původního sešitu</h2><p>'+e(boiler.get('reason',''))+'</p><p>'+e(boiler.get('scope',''))+'</p><table><tr><th>Veličina / buňka</th><th>Reference</th><th>Výpočet</th><th>Stav</th></tr>'+''.join('<tr><td>'+e(r['metric']+' / '+r['source_cell'])+'</td><td>'+e(r['expected'])+'</td><td>'+e(r['calculated'])+'</td><td>'+e(r['status'])+'</td></tr>' for r in boiler.get('checks',[]))+'</table></section>')
    distribution=report.get('distribution_component_comparison')
    if distribution:
        sections.append('<section><h2>Rozvody – oddělené dílčí výsledky původního sešitu</h2><p>'+e(distribution.get('reason',''))+'</p><p>'+e(distribution.get('scope',''))+'</p><table><tr><th>Veličina / buňka</th><th>Reference</th><th>Výpočet</th><th>Stav</th></tr>'+''.join('<tr><td>'+e(r['metric']+' / '+r['source_cell'])+'</td><td>'+e(r['expected'])+'</td><td>'+e(r['calculated'])+'</td><td>'+e(r['status'])+'</td></tr>' for r in distribution.get('checks',[]))+'</table></section>')
    audit=report.get('iso52016_climate_suite',{}).get('source_issue_audit')
    if audit:
        sections.append('<section><h2>Autorské vysvětlení původních zkoušek ISO</h2><p>'+e(audit['reason'])+'</p><ul>'+''.join('<li>'+e(f)+'</li>' for f in audit['findings'])+'</ul><p>Nejde o oficiální korigendum; původní očekávané výsledky a tolerance se nemění.</p>'+''.join('<p><a href="'+e(s['url'])+'">'+e(s['file'])+'</a> · SHA256 '+e(s['sha256'])+'</p>' for s in audit['sources'])+'</section>')
    return '<!doctype html><html lang="cs"><meta charset="utf-8"><title>Normové výpočty – referenční kontroly</title><style>body{font:15px/1.5 system-ui;max-width:1100px;margin:40px auto;color:#17353a}table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:6px;border:1px solid #ccd9d9;text-align:left}.pass{color:#157450}.fail{color:#b02828}section{margin:35px 0}</style><h1>Normové výpočty: reference a skutečné výsledky</h1><p>Vývojové jádro '+e(report['engine'])+'. EnergyPlus nebyl použit. Úplný český PENB dosud není validovaný.</p><p>'+e(report['summary'])+'</p>'+''.join(sections)+'<h2>Dosud neověřeno</h2><ul>'+''.join('<li>'+e(x)+'</li>' for x in report['not_run'])+'</ul><h2>Zdroje</h2>'+''.join('<p><a href="'+e(x['url'])+'">'+e(x['id'])+'</a> · SHA256 '+e(x['sha256'])+'</p>' for x in report['sources'])+'<p>'+e(report['policy'])+'</p></html>'
