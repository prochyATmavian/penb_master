"""Independent downstream recalculation at declared vendor thermal boundaries.

Vendor heating NEED is a test boundary input here. Lighting now uses its own
controls/power calculation at declared lux/absence input boundaries. This isolates
conversion, DHW operation, auxiliaries and accounting before full-building
acceptance, and preserves every vendor target byte for later comparison.
"""
import csv
import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path
import numpy as np
from . import penb_systems,epb_ground
from .penb_assessment_models import Assessment,Generator,HotWater,Construction,ZoneUse
from .penb_auxiliary import Auxiliary
from . import penb_energie_lighting_replay

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'validation/penb/energie-lt-current-2026-10-21'
CONTROLS=ROOT/'validation/penb/energie-lt-input-controls-2026-10-21'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def number(value):return float(value.replace(',','.'))


def blocks():
    records=list(csv.reader((BASE/'run-001/Demo LT 2026_HodinovaData_Zona01.csv').read_text(encoding='cp1250').splitlines(),delimiter=';'))
    starts=[i for i,r in enumerate(records) if r and r[0]=='Hour']
    if len(starts)!=3:raise ValueError('Srovnání vyžaduje zvlášť vstup a oba úplné hodinové výstupy.')
    result=[]
    for start,end in zip(starts,starts[1:]+[len(records)]):
        rows=[r for r in records[start+1:end] if r and r[0].isdigit()]
        if [r[0] for r in rows]!=[str(i) for i in range(1,8761)]:raise ValueError('Neúplná hodinová řada Energie.')
        header=records[start]
        if any(len(r)<len(header) for r in rows):raise ValueError('Neúplný řádek Energie.')
        result.append((header,rows))
    if result[0][0][1]!='Temperature: heating [°C]':raise ValueError('První tabulka není původní vstup.')
    return result


def inputs():
    manifest=json.loads((CONTROLS/'manifest.json').read_text())
    for name,expected in manifest['files'].items():
        if Path(name).name!=name or sha(CONTROLS/name)!=expected:raise ValueError('Změnily se původní ovládací hodnoty testovacího vzoru.')
    controls=json.loads((CONTROLS/'zone-controls.json').read_text());by_id={r['Id']:r for r in controls}
    if len(by_id)!=len(controls):raise ValueError('Duplicitní identifikátor zdrojového ovládání.')
    if by_id[113]['Text']!='je zohledněn příkonem čerpadel, která mají proměnnou regulaci':
        raise ValueError('Neověřená změna typu regulace čerpadla vytápění.')
    if by_id[366]['Text']!='není zohledněn příkonem čerpadel, která mají skokovou regulaci':
        raise ValueError('Neověřená změna typu regulace čerpadla TV.')
    val=lambda key:number(by_id[key]['Text'])
    basis=dict(title='Original current Energie LT demo: source UI inputs',edition='2026.0LT, observed2026-10-21',
        sha256=manifest['files']['zone-controls.json'],locator='Heating controls113,118–122; DHW controls366,369–374; no fitted output constants')
    heating=Generator(performance=.95,distribution_efficiency=val(118)/100,emission_efficiency=val(119)/100,auxiliary_active_w=0,
        auxiliary_input=Auxiliary(source_basis=basis,pump_rated_power_w=val(120),
            pump_power_basis='control_adjusted_average',pump_control_factor=.54,
            regulation_power_w=val(121),other_power_w=val(122),operating_fraction=1,operation='when_service_demand'))
    water=HotWater(hot_c=val(254),cold_c=val(255),storage_l=0,
        pipe_length_m=val(369),pipe_loss_wh_m_day=val(370),pipe_loss_operation='draw_hours',pipe_loss_basis=basis,
        generator=Generator(performance=.95,distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=0,
            auxiliary_input=Auxiliary(source_basis=basis,pump_rated_power_w=val(372),pump_control_factor=.83,
                regulation_power_w=val(374),other_power_w=0,operating_fraction=val(373)/100,operation='when_service_demand')))
    return Assessment(zones={'z':ZoneUse(profile_id='Obyt2',residential=True)},
        constructions={'wall':Construction(kind='wall',u_w_m2k=.3,capacity_j_m2k=110000)},
        reference_un20={'wall':.3},reference_values_basis='Current declared thermal boundary component test, no geometry compiler or complete PENB acceptance',
        heating=heating,hot_water=water,include_sensitivity=False),basis


def comparison(metric,calculated,target,limit,*,source,conditional_inputs):
    actual=np.asarray(calculated);expected=np.asarray(target);limits=np.broadcast_to(np.asarray(limit),actual.shape)
    if actual.shape!=expected.shape or actual.shape!=(8760,) or not np.isfinite(actual).all():raise ValueError('Neplatné hodiny dílčího porovnání.')
    errors=abs(actual-expected);diff=np.flatnonzero(errors>limits+1e-12)
    return dict(metric=metric,hours=8760,matching_hours=8760-len(diff),differing_hours=len(diff),
        maximum_absolute_difference_wh=float(errors.max()),our_annual_kwh=float(actual.sum()/1000),
        vendor_annual_kwh=float(expected.sum()/1000),annual_difference_kwh=float((actual-expected).sum()/1000),
        comparison_limit_wh=float(limits.max()),first_differing_hours=(diff[:12]+1).tolist(),
        limit_origin=source,conditional_inputs=conditional_inputs,status='match_source_precision' if not len(diff) else 'difference',
        full_building_acceptance=False)


@lru_cache(maxsize=1)
def _calculate_cached(implementation_key,source_key):
    config,basis=inputs();source=blocks();input_header,input_rows=source[0]
    draws=[number(r[9])*1000 for r in input_rows]
    cases={}
    for label,(header,rows) in zip(['actual','reference'],source[1:]):
        def values(title):
            if header.count(title)!=1:raise ValueError('Nejednoznačný hodinový sloupec: '+title)
            return np.array([number(r[header.index(title)]) for r in rows])
        heat=values('Energy need for heating [Wh]')
        lighting=penb_energie_lighting_replay.calculate(source[0],label)
        light=np.array([h['total_wh'] for h in lighting['result']['hourly']])
        thermal=dict(hourly=[dict(zones={'z':dict(power_w=float(q),air_temperature_c=number(r[4]))}) for q,r in zip(heat,rows)])
        services=dict(zones={'z':dict(mechanical_flow_m3_h=[0]*8760,lighting_kwh=(light/1000).tolist(),
            reference_lighting_kwh=(light/1000).tolist(),dhw_l=draws,fan_sfp_ws_m3=1500,fan_count=2,residential=True)},
            other_electricity_kwh=[0]*8760,pv_irradiation_w_m2=[0]*8760)
        result=penb_systems.calculate(thermal,services,config,reference=label=='reference')
        hourly=result['hourly'];aux=result['auxiliary_input_audit']
        eta=.92*.9*.88 if label=='reference' else .95*.89*.88
        h_aux=(heat>1e-9)*aux['heating']['pump_rated_power_w']*aux['heating']['pump_control_factor']
        w_aux=(np.asarray(draws)>0)*aux['dhw']['pump_rated_power_w']*aux['dhw']['pump_control_factor']*.5
        # The kernel reports auxiliary in its served use (§4); native CSV has
        # separate fuel and auxiliary columns. Remove it only for this mapping.
        h=np.array([r['heating_kwh']*1000 for r in hourly])-h_aux
        w=np.array([r['dhw_kwh']*1000 for r in hourly])-w_aux
        limits=.0005+.0005/eta
        checks=[comparison('lighting_electricity',light,values('Energy use for lighting (+ appliances) [Wh]'),lighting['output_precision_limits_wh'],
            source='Printed0.001Wh output plus propagation of seven-decimal exported FA input; no normative tolerance',conditional_inputs=['source_exported_required_lux_and_absence','MPO_outdoor_illuminance','declared_lux_shortfall']),
            comparison('heating_fuel',h,values('Energy use for heating [Wh]'),limits,
            source='Propagation of independent0.001Wh input-need and output-fuel rounding intervals through declared efficiencies; not normative tolerance',conditional_inputs=['vendor_heating_need']),
            comparison('dhw_fuel',w,values('Energy use for hot water preparation [Wh]'),.00055,
            source='0.001Wh output precision plus propagated scientific-notation volume precision below0.00005Wh; not normative tolerance',conditional_inputs=['source_exported_DHW_volume']),
            comparison('auxiliary_electricity',h_aux+w_aux,values('Energy use for auxiliary devices including warm/cold air transport [Wh]'),.0005,
            source='Half of printed0.001Wh output unit; declared native control and operation inputs',conditional_inputs=['vendor_heating_need_activity','source_exported_DHW_volume_activity']),
            comparison('conditional_total_delivered',np.array([r['delivered_kwh']*1000 for r in hourly]),values('Total energy use [Wh]'),limits+.00055+lighting['output_precision_limits_wh'],
            source='Sum of propagated fuel, lighting-input and total-column rounding intervals; not normative tolerance',conditional_inputs=['vendor_heating_need','source_exported_required_lux_and_absence']),
            comparison('conditional_unreduced_primary',np.array([r['nonrenewable_primary_kwh']*1000 for r in hourly]),values('Non-renewable primary energy use [Wh]'),limits+(.0006+lighting['output_precision_limits_wh'])*2.1+.0005,
            source='Propagated component rounding through current carrier factors; reference reduction assessed separately',conditional_inputs=['vendor_heating_need','source_exported_required_lux_and_absence'])]
        cases[label]=dict(checks=checks,matched_checks=sum(r['status']=='match_source_precision' for r in checks),
            auxiliary_input_audit=aux,dhw_aggregate_loss_audit=result['dhw_aggregate_loss_audit'],
            totals=dict(delivered_kwh=result['annual_delivered_kwh'],unreduced_primary_kwh=result['annual_nonrenewable_primary_kwh']),
            thermal_solver_executed=False,lighting_solver_executed=True,
            lighting_input_audit={k:v for k,v in lighting['result'].items() if k!='hourly'},lighting_source_input_sha256=lighting['source_input_sha256'],
            native_export_consistency=dict(last_hour_heating_need_wh=float(heat[-1]),
                first_hour_heating_need_wh=float(heat[0]),last_hour_fuel_wh=float(values('Energy use for heating [Wh]')[-1]),
                first_hour_fuel_wh=float(values('Energy use for heating [Wh]')[0]),
                last_hour_lighting_wh=float(values('Energy use for lighting (+ appliances) [Wh]')[-1]),
                first_hour_lighting_wh=float(values('Energy use for lighting (+ appliances) [Wh]')[0]),
                last_hour_lighting_from_declared_inputs_wh=float(light[-1]),
                last_hour_fuel_from_declared_efficiencies_wh=float(heat[-1]/eta),
                finding='Last-hour fuel repeats first-hour fuel despite a different heating need; no correction to our engine or source targets applied.',
                explanation_verified=False))
    return dict(engine='energie-lt-conditional-system-replay-1',implementation_key=implementation_key,source_key=source_key,
        cases=cases,source_basis=basis,complete_vendor_buildings_accepted=0,can_issue=False,
        scope='Independent lighting, downstream systems and accounting at declared vendor heating-need/lux/absence inputs; NOT a complete annual building comparison',
        resolved=['draw_only_pipe_losses','pump_control_applied_once','separate_actual_reference_DHW_pump_control','lighting_power_maintenance_occupancy_daylight_separated'],
        unresolved=[dict(id='thermal_need',reason='Potřeba tepla v tomto dílčím srovnání pochází z Energie, proto shoda soustav ještě neověřuje naši tepelnou simulaci.',solution='Samostatně přepočítat a ověřit obálku, vazbu nevytápěné půdy, tlakové proudění a solární zisky na stejných vstupních řadách.'),
            dict(id='lighting',reason='Osvětlení už se počítá samostatně, ale s exportovanými vstupy požadovaných lx a absence; roční hranice a úplná geometrie denního světla a clon nejsou přijaté.',solution='Ověřit odvození profilové absence, úplný řetězec denního světla a stavů clon a prověřit poslední nativní hodinu bez úpravy původních cílů.')])


def calculate():
    # A new module/process or physical implementation change invalidates the
    # cache; preserved source hashes are checked on EVERY request, not once.
    manifest=json.loads((BASE/'manifest.json').read_text())
    for name,expected in manifest['files'].items():
        if not (BASE/name).resolve().is_relative_to(BASE.resolve()) or sha(BASE/name)!=expected:raise ValueError('Změnil se originální běh Energie.')
    inputs()
    penb_energie_lighting_replay.verified_controls()
    files=['penb_energie_system_replay.py','penb_energie_lighting_replay.py','penb_lighting.py','penb_systems.py','penb_auxiliary.py','penb_fuel_basis.py','penb_assessment_models.py','penb_shared_supply.py']
    implementation=hashlib.sha256(b''.join((Path(__file__).parent/f).read_bytes() for f in files)).hexdigest()
    source=hashlib.sha256((BASE/'manifest.json').read_bytes()+(CONTROLS/'manifest.json').read_bytes()+(penb_energie_lighting_replay.CONTROLS/'manifest.json').read_bytes()).hexdigest()
    return json.loads(json.dumps(_calculate_cached(implementation,source)))
