"""Current A24 wet-floor factor composed with the selected PV water store.

No emission, M2 or storage equation is replaced.  This reviewer permits only
the store's existing signed room port to change the original physical input,
checks its converged ownership, then checks the ordinary floor service port
on that CURRENT native need.  The store, PV and upstream thermal methods keep
their separate acceptance responsibilities.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import math
from pathlib import Path

from . import penb_emission_main_acceptance as common
from . import penb_thermal_store_project as store_project

VERSION='source-bound-A24-floor-MethodB-water-store-composition-v1'
SCOPE='CSN730331_A24_wet_floor_current_MethodB_store_signed_room_composition'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
ROOM_CONVERGENCE_KWH=1e-6


def validate_selection(configuration):
    """Additional exact scope; the ordinary floor source checks stay active."""
    p=configuration.pv
    raw=p.thermal_preheater
    common._check(raw is not None,'selected_floor_store_requires_current_preheater')
    s=store_project.PreheaterSpec.model_validate(common._plain(raw))
    w=configuration.hot_water
    common._check(w.enabled and w.generator.kind=='boiler' and w.generator.carrier=='gas',
        'floor_store_requires_separate_aggregate_gas_DHW')
    common._check(w.generator.fuel_energy_basis=='net_calorific_value' and
        w.generator.fuel_hhv_lhv_ratio is None and w.generator.seasonal_heat_pump is None and
        w.generator.seasonal_gas_heating is None,'floor_store_requires_fixed_net_gas_DHW')
    common._check(configuration.dhw_distribution is None and
        w.pipe_loss_operation=='continuous' and w.recoverable_loss_fraction==0,
        'floor_store_requires_continuous_aggregate_DHW_without_other_room_recovery')
    common._check(p.normative_production is not None and p.accounting_evidence is not None and
        p.grid_export_evidence is None and not (p.battery_kwh or p.immersion_kw or p.export_credit),
        'floor_store_requires_current_PV_book_without_legacy_storage_or_export_benefit')
    common._check(s.zone_id in configuration.zones and
        configuration.zones[s.zone_id].heating_enabled,'floor_store_placement_requires_named_heated_zone')
    return s


def _without_gain_fields(physical):
    raw=physical.model_dump(mode='json')
    for z in raw['zones']:
        for h in z['hours']:
            h.pop('internal_gains_w',None)
            h.pop('internal_convective_fraction',None)
    return common._digest(raw)


def _fraction(base_w,base_fraction,recovery_w,zone_fraction):
    """Independent port arithmetic, not a new national split prescription."""
    if recovery_w>=0 and base_fraction is None:return None
    fraction=zone_fraction if base_fraction is None else base_fraction
    total=base_w+recovery_w
    convection=base_w*fraction+.4*recovery_w
    common._check(total>=0 and 0<=convection<=total,'signed_store_port_not_representable_without_sink')
    return convection/total if total else fraction


def native_boundary(configuration,compiled,actual):
    """Do not waive native equality: prove precisely its two allowed fields."""
    s=validate_selection(configuration)
    original=compiled['actual'];current=actual['physical_input']
    common._check(_without_gain_fields(original)==_without_gain_fields(current),
        'floor_store_changed_nonrecovery_physical_input')
    ids=[z.id for z in original.zones]
    applied=actual.get('applied_recoveries_kwh')
    common._check(isinstance(applied,dict) and set(applied)==set(ids),
        'floor_store_requires_current_applied_recovery_inventory')
    systems=actual['systems'];record=systems.get('photovoltaic_thermal_store')
    common._check(isinstance(record,dict),'floor_store_requires_native_current_store_record')
    rows=record.get('hourly')
    common._check(isinstance(rows,list) and len(rows)==8760,'floor_store_requires_complete_store_clock')
    current_gains=systems.get('recoverable_zone_kwh')
    common._check(isinstance(current_gains,dict) and set(current_gains)==set(ids),
        'floor_store_requires_current_recovery_inventory')
    maximum=0.;negative=0
    for zid in ids:
        source=common._series(current_gains[zid],
            [row['recoverable_to_room_kwh'] if zid==s.zone_id else 0. for row in rows],
            'exclusive_current_store_room_ownership:'+zid)
        common._check(len(applied[zid])==8760,'floor_store_incomplete_applied_recovery_clock')
        for n,value in enumerate(applied[zid]):
            value=common._number(value)
            delta=abs(value-current_gains[zid][n]);maximum=max(maximum,delta)
            common._check(delta<ROOM_CONVERGENCE_KWH,'floor_store_room_iteration_not_converged')
            negative+=int(current_gains[zid][n]<0)
    common._scalar(actual.get('maximum_recoverable_iteration_difference_kwh'),maximum,
        'floor_store_reported_iteration_error_mismatch')
    iterations=actual.get('recoverable_loss_iterations')
    common._check(type(iterations) is int and 1<=iterations<=14,'floor_store_invalid_iteration_count')
    changed=0
    for before,after in zip(original.zones,current.zones):
        common._check(before.id==after.id and len(before.hours)==len(after.hours)==9504,
            'floor_store_native_source_clock_changed')
        for n,(a,b) in enumerate(zip(before.hours,after.hours)):
            recovery=applied[before.id][(n-744)%8760]*1000.
            common._scalar(b.internal_gains_w,a.internal_gains_w+recovery,
                'floor_store_actual_gain_not_applied:'+before.id+':'+str(n))
            wanted=_fraction(a.internal_gains_w,a.internal_convective_fraction,recovery,
                before.internal_convective_fraction)
            if wanted is None:
                common._check(b.internal_convective_fraction is None,'floor_store_changed_implicit_gain_split')
            else:common._scalar(b.internal_convective_fraction,wanted,'floor_store_gain_split_mismatch')
            changed+=int(recovery!=0.)
    return dict(verified=True,original_input_sha256=common._native(original),
        current_input_sha256=common._native(current),zone_ids=ids,store_zone_id=s.zone_id,
        checked_native_hours_per_zone=9504,checked_annual_hours_per_zone=8760,
        changed_gain_hours=changed,negative_room_transfer_zone_hours=negative,
        maximum_iteration_difference_kwh=maximum,iteration_tolerance_kwh=ROOM_CONVERGENCE_KWH,
        only_store_signed_room_gain_and_its_existing_mixture_may_change=True,
        source_setpoints_geometry_and_boundaries_preserved=True,
        room_gain_split_is_existing_compatibility_port_not_new_normative_default=True)


def evaluate(configuration,compiled,system_cases=None):
    """A fresh floor proof plus fresh store proof, never a stored PASS waiver."""
    from . import penb_emission_czech as floor
    from . import penb_thermal_store_acceptance as store_acceptance
    base=configuration.model_copy(deep=True);base.pv.thermal_preheater=None
    result=dict(version=VERSION,scope=SCOPE,method=floor.METHOD,applicable=True,
        phase='input' if system_cases is None else 'result',
        source_bound_hourly_factor_verified=False,source_row_and_configuration_verified=False,
        actual_native_source_binding_verified=False,actual_hourly_gas_transfer_verified=False,
        reference_policy_verified=False,actual_original_target_attained=False,
        reference_targets_attained=False,native_hourly_need_preserved=True,
        monthly_disaggregation_used=False,literal_EN15316_2_hourly_Eq20_used=False,
        PV_method_accepted=False,upstream_M2_whole_method_accepted=False,
        whole_PENB_accepted=False,can_issue=False,reasons=[],source_evidence=floor.SOURCE_EVIDENCE,
        store_method_acceptance_is_separate_and_required=True)
    try:
        floor.validate_configuration(base);validate_selection(configuration)
        result['source_row_and_configuration_verified']=True
        common._check(hashlib.sha256(Path(__file__).read_bytes()).hexdigest()==IMPLEMENTATION_SHA256,
            'floor_store_loaded_implementation_changed')
        result['implementation_sha256']=IMPLEMENTATION_SHA256
        result['configuration_source_sha256']=common._digest(configuration.heating_emission_factor)
        if system_cases is None:
            preview=floor.evaluate(base,compiled)
            common._check(preview.get('input_binding_verified') is True,
                'floor_store_native_input_binding_missing:'+str(preview.get('reasons')))
            result['input_binding_verified']=True
            result['reasons']=['actual_and_reference_native_results_and_converged_store_required']
            return result
        boundary=native_boundary(configuration,compiled,system_cases['actual'])
        result['native_room_boundary']=boundary
        projected=dict(compiled,actual=system_cases['actual']['physical_input'])
        factor=floor.evaluate(base,projected,system_cases)
        result['floor_service_review']=factor
        common._check(factor.get('source_bound_hourly_factor_verified') is True,
            'floor_store_current_native_factor_not_verified:'+str(factor.get('reasons')))
        store=store_acceptance.evaluate(configuration,compiled,system_cases=system_cases)
        result['thermal_store_review']=store
        common._check(store.get('status')=='verified_component_for_declared_scope' and
            store.get('room_feedback_verified') is True and store.get('results_checked') is True,
            'floor_store_independent_store_or_room_acceptance_missing:'+str(store.get('reasons')))
        for key in ['actual_native_source_binding_verified','actual_hourly_gas_transfer_verified',
                'reference_policy_verified','actual_original_target_attained','reference_targets_attained',
                'actual_transfer','actual_target_attainment','references','reference_target_attainment']:
            result[key]=deepcopy(factor[key])
        result['origin_input_sha256']=boundary['original_input_sha256']
        result['current_input_sha256']=boundary['current_input_sha256']
        result['source_bound_hourly_factor_verified']=True
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,ArithmeticError) as error:
        result['reasons']=[str(error)]
    result['accepted_scope_sha256']=common._digest(result)
    return result
