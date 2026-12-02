"""Independent review of the explicit EN15316-2 monthly emission route.

This reads native M2 results and recomputes Eq1/2/8 using Decimal.  It never
calls the production period, emission, service or thermal calculation helper.
The hourly allocation is bookkeeping for a fixed linear gas kernel, not an
assertion that the singular hourly Eq20 has been evaluated or regularized.
"""
from __future__ import annotations

from decimal import Decimal, localcontext
import hashlib
import math
from pathlib import Path

from . import epb_building as m2
from . import penb_emission15316 as emission
from . import penb_emission_main as main
from . import penb_emission_main_acceptance as common

VERSION = 'independent-project-monthly-emission-review-v1'
SCOPE = 'EN15316_2_Eq1_15_monthly_linear_gas_transfer'
METHOD = 'CSN-EN15316-2:2018-project-monthly-heating-v1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
DELTA_FIELDS = ('stratification_k', 'control_accuracy_k', 'radiation_k',
    'hydraulic_imbalance_k', 'room_automation_k', 'embedded_k',
    'intermittent_emitter_k', 'intermittent_control_k')
SOURCE_EVIDENCE = dict(standard='ČSN EN15316-2:2018 catalogue505870',
    source_sha256=emission.SOURCE_SHA256,
    clauses='Printed15§6.2;17Table7/§6.4.1;18–21§6.4 Eq1–15',
    czech_time_step='264/2020 amended222/2024 §4(1),(3): monthly except mandatory-hourly cases',
    public_primary_explanation='https://mpo.gov.cz/cz/energetika/uspory-energie/aktuality/novela-vyhlasky-c--264-2020-sb---o-energeticke-narocnosti-budov--282890/',
    direct_primary_review_date='2026-10-29',external_facts_authenticated=False)


def _scope(c, origin, spec):
    """Independent finite route eligibility, not a call to production preflight."""
    check=common._check;g=c.heating;zone=common._clock(origin,spec.zone_id)
    check(spec.method==METHOD,'explicit_monthly_method_required')
    check(set(c.zones)=={spec.zone_id},'configuration_zone_inventory_mismatch')
    common._scalar(zone.heating_capacity_w,spec.nominal_useful_output_kw*1000.,'source_nominal_capacity_mismatch')
    common._scalar(zone.heating_convective_fraction,spec.convective_fraction,'source_convective_fraction_mismatch')
    common._scalar(g.emission_efficiency,1.,'duplicate_aggregate_eta_em')
    check(spec.reference_policy==main.REFERENCE_POLICY,'prescribed_reference_policy_required')
    check(not origin.partitions and not origin.internal_masses and not origin.air_links and
        not origin.thermal_links and not origin.external_unconditioned and origin.directed_airflow is None
        and zone.ground is None and not zone.unconditioned and
        all(s.boundary=='outdoors' for s in zone.surfaces) and zone.cooling_capacity_w==0 and
        not any(h.cooling_enabled for h in zone.hours),'selected_outdoor_heating_scope_required')
    for key in ('pressure_infiltration','ventilation_heat_recovery','reference_ventilation_recovery',
            'ventilation_supply_profile','passive_balanced_heat_recovery','active_ahu_supply'):
        check(getattr(zone,key,None) is None,'selected_scope_excludes:'+key)
    check(g.kind=='boiler' and g.carrier=='gas' and g.seasonal_heat_pump is None and
        g.seasonal_gas_heating is None and g.auxiliary_input is None and
        g.fuel_energy_basis=='net_calorific_value' and g.fuel_hhv_lhv_ratio is None,
        'simple_net_gas_kernel_required')
    common._scalar(g.auxiliary_active_w,0.,'monthly_linear_scope_excludes_heating_auxiliary')
    common._scalar(g.recoverable_distribution_fraction,0.,'monthly_linear_scope_excludes_thermal_recovery')
    check(not c.hot_water.enabled or (c.hot_water.recoverable_loss_fraction==0 and
        c.hot_water.generator.seasonal_heat_pump is None),
        'monthly_linear_scope_excludes_DHW_recovery_or_time_dependent_heat_pump')
    for key in ('heating_supply','shared_heating_dhw_supply','dedicated_dhw_supply','dhw_distribution'):
        check(getattr(c,key,None) is None,'monthly_linear_scope_excludes:'+key)
    for key in ('shared_constant_gas_evidence','active_systems','local_heating_generators','cooling_storage'):
        check(not getattr(c,key,None),'monthly_linear_scope_excludes:'+key)
    check(not c.heating_circuits,'monthly_linear_scope_excludes:heating_circuits')
    common._scalar(c.pv.capacity_kwp,0.,'monthly_method_excludes_electrical_generation')
    common._scalar(c.pv.battery_kwh,0.,'monthly_method_excludes_battery')
    common._scalar(c.pv.immersion_kw,0.,'monthly_method_excludes_immersion')
    for key in ('normative_production','accounting_evidence','grid_export_evidence',
            'battery_subsystem','thermal_preheater'):
        check(getattr(c.pv,key,None) is None,'monthly_method_excludes:'+key)
    for use in c.zones.values():
        check(not getattr(use,'cooling_enabled',False) and
            not getattr(use,'mechanical_ventilation',False), 'monthly_method_excludes_cooling_or_mechanical_ventilation')
        for key in ('humidity','humidity_control','humidification','dehumidification','active_ahu_supply'):
            check(not getattr(use,key,None),'monthly_method_excludes:'+key)
    for month in range(1,13):
        values={h.heating_setpoint_c for h in zone.hours[744:] if h.month==month}
        check(len(values)==1,'constant_initial_source_setpoint_within_month_required')
    return zone


def _expected(zone,heat,spec):
    """Own Decimal arithmetic with complete calendar months and original load."""
    periods=[];rows=[];offset=0
    with localcontext() as context:
        context.prec=45
        D=lambda value:Decimal(str(common._number(value)))
        delta=sum((D(getattr(spec.corrections,f)) for f in DELTA_FIELDS),Decimal(0))
        for month,n in enumerate((744,672,744,720,744,720,744,744,720,744,720,744),1):
            hours=zone.hours[744+offset:744+offset+n]
            original=heat[offset:offset+n]
            outdoor=sum((D(h.temperature_c) for h in hours),Decimal(0))/Decimal(n)
            base=sum((D(q) for q in original),Decimal(0))
            initial=D(hours[0].heating_setpoint_c);equivalent=initial+delta
            denominator=equivalent-outdoor
            if base:
                common._check(denominator>0,'monthly_positive_output_denominator_outside_supported_domain')
                loss=base*delta/denominator
                embedded=base*D(spec.corrections.embedded_k)/denominator
                factor=(base+loss)/base
            else:
                loss=embedded=Decimal(0);factor=Decimal(1)
            required=base+loss
            common._check(required>=0,'monthly_negative_required_input')
            periods.append(dict(month=month,hours=n,original_M2_output_kwh=float(base),
                initial_indoor_temperature_c=float(initial),mean_outdoor_temperature_c=float(outdoor),
                equivalent_indoor_temperature_c=float(equivalent),increment_k=float(delta),
                temperature_difference_k=float(denominator),emission_loss_kwh=float(loss),
                required_emission_input_kwh=float(required),demand_factor=float(factor)))
            for index,q in enumerate(original,offset+1):
                allocated_loss=D(q)*(factor-1)
                allocated_embedded=(D(q)*D(spec.corrections.embedded_k)/denominator if base else Decimal(0))
                rows.append(dict(hour_of_year=index,month=month,original_M2_output_kwh=q,
                    emission_loss_kwh=float(allocated_loss),embedded_loss_kwh=float(allocated_embedded),
                    required_emission_input_kwh=float(D(q)*factor)))
            offset+=n
    return periods,rows


def evaluate(configuration,compiled,system_cases=None):
    value=getattr(configuration,'heating_emission',None)
    if value is None:
        return dict(applicable=False,not_applicable=True,phase='not_applicable',reasons=[],can_issue=False)
    result=dict(version=VERSION,scope=SCOPE,applicable=True,
        phase='input' if system_cases is None else 'result',
        selected_emission_component_verified=False,selected_monthly_emission_component_verified=False,
        selected_hourly_emission_component_verified=False,actual_emission_arithmetic_verified=False,
        actual_source_and_native_binding_verified=False,actual_service_port_transfer_verified=False,
        actual_aggregate_kernel_transfer_verified=False,reference_policy_verified=False,
        actual_recoverable_fixed_point_verified=False,actual_original_target_attained=False,
        actual_original_and_adjusted_targets_attained=False,reference_targets_attained=False,
        hourly_allocation_is_accounting_only=True,literal_hourly_Eq20_verified=False,
        upstream_M2_whole_method_accepted=False,whole_PENB_accepted=False,can_issue=False)
    reasons=[]
    try:
        from . import penb_emission_period_main as period
        dependencies=common._dependencies()
        period_sha=hashlib.sha256(Path(period.__file__).read_bytes()).hexdigest()
        common._check(period_sha==period.IMPLEMENTATION_SHA256 and dependencies['loaded_sources_current'],
            'reviewed_loaded_dependency_changed')
        dependencies['period_implementation_sha256']=period_sha
        dependencies['period_source_evidence']=SOURCE_EVIDENCE
        result['dependencies']=dependencies
        spec=main.HeatingEmission.model_validate(common._plain(value));zid=spec.zone_id
        origin=compiled['actual'];zone=_scope(configuration,origin,spec)
        result['configuration_emission_sha256']=common._digest(spec)
        result['origin_before_service_recoveries_sha256']=common._native(origin)
        if system_cases is None:
            result['input_binding_verified']=True
            result['reasons']=['annual_original_and_reference_results_required']
            return result
        actual=system_cases['actual'];book=actual['heating_emission_pair'];binding=book['project_binding']
        common._check(book['method']==METHOD,'monthly_method_source_binding_mismatch')
        common._check(set(book['physical_inputs'])=={'original'} and
            set(book['thermal_results'])=={'original'},'monthly_method_requires_only_original_native_M2')
        physical=m2.Building.model_validate(book['physical_inputs']['original'])
        common._clock(physical,zid)
        common._check(common._native(physical)==common._native(origin)==common._native(actual['physical_input']),
            'monthly_original_physical_input_changed')
        native=book['thermal_results']['original']
        heat=common._native_book(physical,native,zid)
        common._check(common._digest(native)==common._digest(actual['thermal']),
            'canonical_original_useful_need_required')
        common._check(binding['method']==METHOD and
            binding['configuration_emission_sha256']==common._digest(spec) and
            binding['original_physical_input_sha256']==common._native(physical) and
            binding['origin_before_service_recoveries_sha256']==common._native(origin) and
            binding['native_results_sha256']['original']==common._digest(native),
            'monthly_project_native_binding_mismatch')
        receipt=book['source_receipt']
        common._check(receipt['native_M2_calls']==1 and receipt['native_engine']==m2.VERSION and
            receipt['native_implementation_sha256']==m2.IMPLEMENTATION_SHA256 and
            receipt['emission_implementation_sha256']==emission.IMPLEMENTATION_SHA256 and
            receipt['orchestrator_implementation_sha256']==period.IMPLEMENTATION_SHA256 and
            receipt['original_physical_input_sha256']==common._native(physical) and
            binding['orchestrator_implementation_sha256']==period.IMPLEMENTATION_SHA256 and
            binding['main_implementation_sha256']==main.IMPLEMENTATION_SHA256,
            'monthly_native_receipt_mismatch')
        expected_periods,expected=_expected(zone,heat,spec)
        request_periods=[];offset=0
        for meta in expected_periods:
            n=meta['hours'];hours=zone.hours[744+offset:744+offset+n]
            request_periods.append(dict(month=meta['month'],hours=n,
                initial_indoor_temperature_c=hours[0].heating_setpoint_c,
                mean_outdoor_temperature_c=math.fsum(h.temperature_c for h in hours)/n))
            offset+=n
        request=dict(method=METHOD,configuration_emission_sha256=common._digest(spec),
            original_physical_input_sha256=common._native(physical),periods=request_periods,
            main_implementation_sha256=main.IMPLEMENTATION_SHA256)
        common._check(book['input_sha256']==common._digest(request),'monthly_request_binding_mismatch')
        payload=book['emission']
        allocation='proportional_to_original_hourly_need_for_linear_monthly_accounting_only'
        common._check(payload['method']==METHOD and payload['calculation_interval']=='calendar_month' and
            payload['allocation']==allocation and payload['hourly_embedded_loss_prediction'] is False,
            'monthly_allocation_must_not_be_relabelled_hourly_physics')
        observed_periods=payload['periods'];observed=payload['hourly']
        common._check(len(observed_periods)==12 and len(observed)==8760,'complete_period_and_allocation_books_required')
        for i,(target,row) in enumerate(zip(expected_periods,observed_periods),1):
            for key,value in target.items():common._scalar(row[key],value,'monthly_Eq1_2_8:'+key+':month:'+str(i))
        for i,(target,row) in enumerate(zip(expected,observed),1):
            for key,value in target.items():common._scalar(row[key],value,'monthly_allocation:'+key+':hour:'+str(i))
        totals={key:math.fsum(row[key] for row in expected) for key in expected[0] if key.endswith('_kwh')}
        for key,value in totals.items():common._scalar(payload['totals'][key],value,'monthly_total:'+key)
        result['actual_emission_arithmetic_verified']=True
        result['actual_source_and_native_binding_verified']=True
        result['monthly_intervals_verified']=12
        result['original_M2_calls_verified']=1
        result['actual_original_target_attainment']=common._attainment(physical,native)
        result['actual_original_target_attained']=result['actual_original_target_attainment']['attained']
        if not result['actual_original_target_attained']:reasons.append('original_operative_target_not_attained')
        applied=actual['applied_recoveries_kwh'][zid]
        returned=actual['systems']['recoverable_zone_kwh'][zid]
        common._series(applied,[0.]*8760,'monthly_applied_recoveries_must_be_zero')
        common._series(returned,[0.]*8760,'monthly_returned_recoveries_must_be_zero')
        common._scalar(actual['maximum_recoverable_iteration_difference_kwh'],0.,'monthly_recovery_residual_must_be_zero')
        common._check(actual['recoverable_loss_iterations']==1,'monthly_no_feedback_single_iteration_required')
        result['actual_recoverable_fixed_point_verified']=True
        need=totals['original_M2_output_kwh'];required=totals['required_emission_input_kwh']
        audits=[actual['heating_emission_audit'],actual['systems']['heating_emission_audit']]
        common._check(common._digest(audits[0])==common._digest(audits[1]),'case_service_emission_audit_mismatch')
        for audit in audits:
            common._check(audit['method']==METHOD and audit['physical_input_sha256']==common._native(physical) and
                audit['configuration_emission_sha256']==common._digest(spec) and audit['zone_id']==zid and
                audit['role']=='actual' and audit['period_id']==spec.period_id and
                audit['source_norm_sha256']==emission.SOURCE_SHA256 and
                audit['implementation_sha256']==period.IMPLEMENTATION_SHA256 and
                audit['native_M2_calls']==1 and audit['calculation_interval']=='calendar_month' and
                audit['allocation']==allocation and audit['hourly_embedded_loss_prediction'] is False,
                'monthly_emission_audit_source_mismatch')
            for key,target in [('original_need_kwh',need),('required_emission_input_kwh',required),
                    ('emission_loss_kwh',totals['emission_loss_kwh']),('embedded_loss_kwh',totals['embedded_loss_kwh'])]:
                common._scalar(audit[key],target,'monthly_emission_audit:'+key)
            if required:common._scalar(audit['equivalent_efficiency'],need/required,'monthly_effective_eta_mismatch')
            else:common._check(audit['equivalent_efficiency'] is None,'undefined_eta_must_remain_none')
            common._check(audit['legacy_eta_em_used'] is False and audit['emission_loss_added_as_room_gain'] is False,
                'duplicate_monthly_emission_owner')
        services=actual['systems']['hourly']
        common._check(len(services)==8760,'complete_actual_service_rows_required')
        for i,(row,wanted) in enumerate(zip(services,expected),1):
            common._check(row['hour_of_year']==i,'actual_service_clock_mismatch')
            for field,port in [('heating_original_M2_output_kwh','original_M2_output_kwh'),
                    ('heating_emission_input_kwh','required_emission_input_kwh'),
                    ('heating_emission_loss_kwh','emission_loss_kwh'),('heating_embedded_loss_kwh','embedded_loss_kwh')]:
                common._scalar(row[field],wanted[port],'service_allocation:'+field+':hour:'+str(i))
        result['actual_service_port_transfer_verified']=True
        result['actual_aggregate_kernel_transfer']=common._kernel(configuration,compiled['services'],actual,
            [row['required_emission_input_kwh'] for row in expected],reference=False)
        result['actual_aggregate_kernel_transfer_verified']=True
        from . import penb_requirements
        route=configuration.requirement_route
        applies=(penb_requirements.reference_contract(route,
            requested_regime=configuration.requirement_reference_regime)['requirement_applicable']
            if route is not None else configuration.requirement_reference_regime is not None)
        reference_keys=['reference']+(['reference_requirement'] if applies or 'reference_requirement' in system_cases else [])
        references={};attainment={}
        for key in reference_keys:
            role='classification' if key=='reference' else 'requirement'
            case=system_cases[key];rz=common._clock(case['physical_input'],zid)
            common._check('heating_emission_pair' not in case and 'heating_emission_audit' not in case['systems'],
                'actual_monthly_component_must_not_be_inherited_by_reference')
            common._series([h.heating_setpoint_c for h in rz.hours],
                [h.heating_setpoint_c for h in zone.hours],'reference_original_setpoints')
            policy=case['heating_emission_reference_policy']
            common._check(policy==case['systems']['heating_emission_reference_policy'] and
                policy['method']==main.REFERENCE_POLICY and policy['purpose']==role and
                policy['prescribed_emission_efficiency']==.88 and policy['actual_corrections_applied'] is False and
                policy['actual_component_not_inherited'] is True and
                common._digest(policy['source_basis'])==common._digest(spec.reference_policy_basis),
                'prescribed_reference_policy_mismatch')
            refheat=common._native_book(case['physical_input'],case['thermal'],zid)
            attainment[role]=common._attainment(case['physical_input'],case['thermal'])
            references[role]=common._kernel(configuration,compiled['services'],case,refheat,reference=True)
        result['references']=references;result['reference_target_attainment']=attainment
        result['reference_policy_verified']=len(references)==len(reference_keys)
        result['reference_targets_attained']=all(row['attained'] for row in attainment.values())
        if not result['reference_targets_attained']:reasons.append('reference_operative_target_not_attained')
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,ZeroDivisionError) as error:
        reasons.append(str(error))
    result['reasons']=reasons
    accepted=bool(system_cases is not None and not reasons and
        all(result[key] for key in ('actual_emission_arithmetic_verified',
            'actual_source_and_native_binding_verified','actual_service_port_transfer_verified',
            'actual_aggregate_kernel_transfer_verified','actual_recoverable_fixed_point_verified',
            'actual_original_target_attained','reference_policy_verified','reference_targets_attained')))
    result['selected_emission_component_verified']=accepted
    result['selected_monthly_emission_component_verified']=accepted
    result['accepted_scope_sha256']=common._digest(result)
    return result
