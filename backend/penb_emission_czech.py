"""Source-bound Czech typical wet-floor emission factor, separate from Eq20.

ČSN730331-1:2020 A.1.4/TableA24 permits the explicitly selected typical
wet hydronic floor/reference-room row. The existing hourly aggregate kernel
uses its fixed0.83 once. No monthly disaggregation or singular regularization
is performed; photovoltaic and upstream thermal acceptance remain separate.
"""
from __future__ import annotations

from datetime import datetime,timedelta
import hashlib
import math
from pathlib import Path
from typing import Literal

from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from . import epb_building as m2
from . import penb_emission_main_acceptance as common

METHOD='CSN730331-1:2020-A24-wet-floor-reference-room-v1'
EFFICIENCY=.83
REFERENCE_EFFICIENCY=.88
VERSION='source-bound-Czech-wet-floor-hourly-factor-review-v1'
SCOPE='CSN730331_2020_A24_wet_floor_reference_room_hourly_factor'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE_EVIDENCE=dict(standard='ČSN73 0331-1:2020',catalogue=511032,
    official_catalogue='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511032',
    clauses='A.1.4 printed21; TableA24 printed22',
    current_primary_read_date='2026-10-29',
    primary_read_receipt='artifacts/penb-emission-warm-2026-10-29/czech-floor-primary001.json',
    primary_read_receipt_sha256='7b679a799afec6389bc6f71096206d6df995e920d548d77486ac192f172f002e',
    source_row_efficiency=EFFICIENCY,
    primary_reader='root: authorized current511032.pdf 88page viewer, AX and pixel check',
    full_norm_redistributed=False,building_facts_authenticated=False)


class FloorEmissionEvidence(Model):
    method:Literal['CSN730331-1:2020-A24-wet-floor-reference-room-v1']
    source_basis:Basis
    selection_basis:Basis
    served_zone_ids:list[str]=Field(min_length=1,max_length=500)
    emitter:Literal['wet_hydronic_floor']
    controller:Literal['reference_room']

    @model_validator(mode='after')
    def zone_inventory(self):
        if len(set(self.served_zone_ids))!=len(self.served_zone_ids) or any(
                not z.strip() or z!=z.strip() for z in self.served_zone_ids):
            raise ValueError('Wet-floor evidence requires unique nonblank exact zone identifiers.')
        return self


def validate_configuration(configuration):
    value=getattr(configuration,'heating_emission_factor',None)
    if value is None:return None
    if (getattr(configuration,'shared_heating_dhw_supply',None) is not None and
            getattr(configuration.pv,'thermal_preheater',None) is not None):
        from . import penb_shared_floor_store
        return penb_shared_floor_store.validate_configuration(configuration)['floor']
    spec=FloorEmissionEvidence.model_validate(common._plain(value))
    c=configuration;g=c.heating
    if getattr(c,'heating_emission',None) is not None:
        raise ValueError('The Czech typical emission factor cannot be combined with detailed EN15316-2 corrections.')
    if g.emission_efficiency!=EFFICIENCY:
        raise ValueError('The selected current A24 wet-floor/reference-room row requires exactly eta_em0.83.')
    if (g.kind!='boiler' or g.carrier!='gas' or g.seasonal_heat_pump is not None
            or g.seasonal_gas_heating is not None or g.fuel_energy_basis!='net_calorific_value'
            or g.fuel_hhv_lhv_ratio is not None):
        raise ValueError('The selected source-bound factor composition currently requires fixed net-gas generation.')
    heated={zid for zid,use in c.zones.items() if use.heating_enabled}
    if heated!=set(spec.served_zone_ids):
        raise ValueError('Wet-floor/reference-room facts must cover exactly all served heating zones.')
    for key in ('heating_supply','shared_heating_dhw_supply','dedicated_dhw_supply',
            'shared_constant_gas_evidence','active_systems','local_heating_generators','cooling_storage'):
        if getattr(c,key,None):raise ValueError('Selected typical-floor gas composition excludes '+key+'.')
    if c.heating_circuits:
        raise ValueError('Detailed heating circuits require a separately reviewed typical-floor composition.')
    if g.recoverable_distribution_fraction or (c.hot_water.enabled and c.hot_water.recoverable_loss_fraction):
        raise ValueError('Recovered room heat requires a separately reviewed source-factor composition.')
    if getattr(c.pv,'thermal_preheater',None) is not None:
        from .penb_floor_store_composition import validate_selection
        validate_selection(c)
    return spec


def _clock(case):
    ids=[z.id for z in case.zones]
    common._check(bool(ids) and len(set(ids))==len(ids),'unique_native_zone_inventory_required')
    dates=[datetime(2001,1,1)+timedelta(hours=i) for i in range(8760)]
    wanted=[(d.month,d.hour+1) for d in dates]
    for zone in case.zones:
        common._check(zone.warmup_hours==744 and len(zone.hours)==9504,'native9504_with744warmup_required')
        common._check([(h.month,h.hour_ending) for h in zone.hours[744:]]==wanted,'canonical8760_clock_required')
        common._check([h.model_dump(mode='json') for h in zone.hours[:744]]==
            [h.model_dump(mode='json') for h in zone.hours[-744:]],'same_year_warmup_required')
    return ids


def _need(physical,thermal,served):
    ids=_clock(physical)
    common._check(thermal.get('input_sha256')==common._native(physical),'native_input_hash_mismatch')
    common._check(thermal.get('implementation_sha256')==m2.IMPLEMENTATION_SHA256,'native_runtime_mismatch')
    common._check(thermal.get('hours_calculated')==8760 and thermal.get('warmup_hours')==744,
        'complete_native_clock_required')
    rows=thermal.get('hourly');common._check(isinstance(rows,list) and len(rows)==8760,'complete_native_rows_required')
    heat={z:[] for z in ids}
    for row in rows:
        common._check(set(row.get('zones',{}))==set(ids),'native_zone_inventory_mismatch')
        for zid in ids:
            q=max(common._number(row['zones'][zid]['power_w']),0.)/1000.
            common._check(zid in served or q==0.,'source_factor_does_not_cover_positive_heat_zone')
            heat[zid].append(q)
    common._scalar(thermal['annual_heating_need_kwh'],math.fsum(q for values in heat.values() for q in values),
        'native_annual_need_mismatch')
    return heat


def _transfer(c,case,heat,*,reference):
    """Own fixed-gas transfer; the PV component never receives or offsets gas."""
    g=c.heating
    common._check(g.auxiliary_input is None,'explicit_auxiliary_model_requires_separate_factor_review')
    dis,gen=(.9,.92) if reference else (g.distribution_efficiency,g.performance)
    eta=REFERENCE_EFFICIENCY if reference else EFFICIENCY
    gas=[math.fsum(values[i] for values in heat.values())/eta/dis/gen for i in range(8760)]
    pump=g.auxiliary_active_w*(.54 if reference else 1.)/1000.
    auxiliary=[pump if any(values[i]>1e-9 for values in heat.values()) else 0. for i in range(8760)]
    expected=[a+b for a,b in zip(gas,auxiliary)]
    s=case['systems'];rows=s.get('hourly')
    common._check(isinstance(rows,list) and len(rows)==8760,'complete_service_book_required')
    for i,row in enumerate(rows,1):common._check(row['hour_of_year']==i,'service_hour_clock_mismatch')
    checked=common._series([row['heating_kwh'] for row in rows],expected,'hourly_source_factor_heating')
    total=math.fsum(expected)
    common._scalar(s['end_uses']['heating'],total,'annual_heating_factor_transfer_mismatch')
    common._scalar(s['carrier_end_uses_kwh']['gas']['heating'],math.fsum(gas),'gas_heating_factor_transfer_mismatch')
    common._scalar(s['auxiliary_by_end_use_kwh']['heating'],math.fsum(auxiliary),'scalar_heating_auxiliary_transfer_mismatch')
    for zid,values in heat.items():
        common._scalar(s['zones'][zid]['heating_generator_input_kwh'],
            math.fsum(values)/eta/dis/gen,'zone_gas_factor_transfer_mismatch:'+zid)
    months=s.get('monthly');common._check(isinstance(months,list) and len(months)==12,'complete_monthly_service_book_required')
    offset=0
    for month,n in enumerate((744,672,744,720,744,720,744,744,720,744,720,744),1):
        row=months[month-1];common._check(row['month']==month,'monthly_service_clock_mismatch')
        wanted=math.fsum(expected[offset:offset+n])
        common._scalar(row['end_uses']['heating'],wanted,'monthly_heating_factor_transfer_mismatch')
        common._scalar(row['carrier_end_uses_kwh']['gas']['heating'],math.fsum(gas[offset:offset+n]),'monthly_gas_factor_transfer_mismatch')
        offset+=n
    return dict(verified=True,efficiency=eta,hours=8760,annual_gas_input_kwh=math.fsum(gas),
        annual_auxiliary_electricity_kwh=math.fsum(auxiliary),
        auxiliary_source_or_reference_normative_acceptance=False,
        hourly_comparison=checked,PV_or_electricity_attribution_accepted=False)


def _attainment(physical,thermal,served):
    failures=[];maximum=0.
    for zid in served:
        zone=next(z for z in physical.zones if z.id==zid)
        for i,(hour,row) in enumerate(zip(zone.hours[744:],thermal['hourly']),1):
            t=common._number(row['zones'][zid]['operative_temperature_c'])
            if hour.heating_enabled and hour.heating_setpoint_c-t>1e-8:
                failures.append(dict(zone_id=zid,hour_of_year=i))
                maximum=max(maximum,hour.heating_setpoint_c-t)
    return dict(attained=not failures,hours=len(failures),maximum_shortfall_k=maximum,
        first=failures[0] if failures else None)


def evaluate(configuration,compiled,system_cases=None):
    value=getattr(configuration,'heating_emission_factor',None)
    if value is None:
        return dict(applicable=False,not_applicable=True,phase='not_applicable',reasons=[],can_issue=False)
    if (getattr(configuration,'shared_heating_dhw_supply',None) is not None and
            getattr(configuration.pv,'thermal_preheater',None) is not None):
        from .penb_shared_floor_store_acceptance import evaluate as evaluate_shared_store
        return evaluate_shared_store(configuration,compiled,system_cases)
    if getattr(configuration.pv,'thermal_preheater',None) is not None:
        from .penb_floor_store_composition import evaluate as evaluate_store_composition
        return evaluate_store_composition(configuration,compiled,system_cases)
    result=dict(version=VERSION,scope=SCOPE,method=METHOD,applicable=True,
        phase='input' if system_cases is None else 'result',source_bound_hourly_factor_verified=False,
        source_row_and_configuration_verified=False,actual_native_source_binding_verified=False,
        actual_hourly_gas_transfer_verified=False,reference_policy_verified=False,
        actual_original_target_attained=False,reference_targets_attained=False,
        native_hourly_need_preserved=True,monthly_disaggregation_used=False,
        literal_EN15316_2_hourly_Eq20_used=False,PV_method_accepted=False,
        upstream_M2_whole_method_accepted=False,whole_PENB_accepted=False,can_issue=False,
        source_evidence=SOURCE_EVIDENCE)
    reasons=[]
    try:
        spec=validate_configuration(configuration);origin=compiled['actual'];ids=_clock(origin)
        common._check(set(spec.served_zone_ids)<=set(ids),'source_factor_native_zone_inventory_mismatch')
        for zid in spec.served_zone_ids:
            z=next(z for z in origin.zones if z.id==zid)
            common._check(any(h.heating_enabled for h in z.hours),'source_factor_requires_enabled_native_heating')
        result['source_row_and_configuration_verified']=True
        result['configuration_source_sha256']=common._digest(spec)
        result['origin_input_sha256']=common._native(origin)
        result['implementation_sha256']=IMPLEMENTATION_SHA256
        common._check(hashlib.sha256(Path(__file__).read_bytes()).hexdigest()==IMPLEMENTATION_SHA256,
            'source_factor_loaded_implementation_changed')
        if system_cases is None:
            result['input_binding_verified']=True
            result['reasons']=['actual_and_reference_native_results_required']
            return result
        actual=system_cases['actual'];physical=actual['physical_input']
        common._check(common._native(physical)==common._native(origin),'native_original_inputs_or_setpoints_changed')
        common._check('heating_emission_pair' not in actual and
            'heating_emission_audit' not in actual['systems'],'detailed_corrections_would_duplicate_typical_factor')
        heat=_need(physical,actual['thermal'],set(spec.served_zone_ids))
        result['actual_native_source_binding_verified']=True
        result['actual_transfer']=_transfer(configuration,actual,heat,reference=False)
        result['actual_hourly_gas_transfer_verified']=True
        result['actual_target_attainment']=_attainment(physical,actual['thermal'],spec.served_zone_ids)
        result['actual_original_target_attained']=result['actual_target_attainment']['attained']
        if not result['actual_original_target_attained']:reasons.append('original_operative_target_not_attained')
        from . import penb_requirements
        route=configuration.requirement_route
        applies=(penb_requirements.reference_contract(route,
            requested_regime=configuration.requirement_reference_regime)['requirement_applicable']
            if route is not None else configuration.requirement_reference_regime is not None)
        keys=['reference']+(['reference_requirement'] if applies or 'reference_requirement' in system_cases else [])
        references={};attainment={}
        for key in keys:
            role='classification' if key=='reference' else 'requirement';case=system_cases[key]
            reference=case['physical_input'];common._check(set(_clock(reference))==set(ids),'reference_native_zone_inventory_mismatch')
            common._check('heating_emission_pair' not in case,'actual_detailed_correction_in_reference')
            for rz,oz in zip(reference.zones,origin.zones):
                common._check(rz.id==oz.id,'reference_zone_order_mismatch')
                common._series([h.heating_setpoint_c for h in rz.hours],
                    [h.heating_setpoint_c for h in oz.hours],'reference_original_source_setpoints')
            qref=_need(reference,case['thermal'],set(spec.served_zone_ids))
            references[role]=_transfer(configuration,case,qref,reference=True)
            attainment[role]=_attainment(reference,case['thermal'],spec.served_zone_ids)
        result['references']=references;result['reference_target_attainment']=attainment
        result['reference_policy_verified']=len(references)==len(keys)
        result['reference_targets_attained']=all(row['attained'] for row in attainment.values())
        if not result['reference_targets_attained']:reasons.append('reference_operative_target_not_attained')
    except (ValueError,KeyError,TypeError,AttributeError,IndexError) as error:
        reasons.append(str(error))
    result['reasons']=reasons
    result['source_bound_hourly_factor_verified']=bool(system_cases is not None and not reasons and all(
        result[key] for key in ('source_row_and_configuration_verified','actual_native_source_binding_verified',
            'actual_hourly_gas_transfer_verified','reference_policy_verified',
            'actual_original_target_attained','reference_targets_attained')))
    result['accepted_scope_sha256']=common._digest(result)
    return result
