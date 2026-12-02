"""Independent bounded review of the EN15316-2 annual emission service port.

This reviewer reads the actual native M2 books.  It does not call the emission
completion/service helper, a thermal solver, tests, artifacts or a vendor.
The accepted scope ends at a selected aggregate-gas service-transfer witness;
upstream M2, input facts, other systems and whole-PENB acceptance stay separate.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal, localcontext
import hashlib
import json
import math
from pathlib import Path
import sys

from . import epb_building as m2
from . import penb_emission15316 as emission
from . import penb_emission_m2 as bridge
from . import penb_emission_main as main

VERSION = 'independent-project-hourly-emission-review-v1'
SCOPE = 'EN15316_2_Eq16_26_one_outdoor_heating_zone_aggregate_gas_transfer'
SOURCE_EVIDENCE = dict(
    standard='ČSN EN15316-2:2018, catalogue505870, EN15316-2:2017',
    source_sha256='6179155953d6a65a104129c36a333de0cf684ee7924fdb66c12698d141469fe3',
    clauses='Printed17 Table7;21–24 §6.5 equations16–26,27–29',
    direct_primary_review_date='2026-10-29',
    reference='264/2020 amended222/2024 Annex1(2),Table1: eta_H_em_R0.88,inside_distribution0.90,generation0.92',
    external_facts_authenticated=False)
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _plain(v):
    return v.model_dump(mode='json') if hasattr(v, 'model_dump') else v


def _digest(v):
    return hashlib.sha256(json.dumps(_plain(v),sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _native(v):
    return hashlib.sha256(v.model_dump_json().encode()).hexdigest()


def _number(v):
    if type(v) not in (int,float) or not math.isfinite(v):
        raise ValueError('finite_numeric_operand_required')
    return v


def _near(a,b):
    a,b=_number(a),_number(b)
    # Fixed forward-roundoff guard, not a vendor or normative energy tolerance.
    return abs(a-b)<=128*sys.float_info.epsilon*max(1.,abs(a),abs(b))


def _check(condition,label):
    if not condition:
        raise ValueError(label)


def _scalar(a,b,label):
    _check(_near(a,b),label)


def _series(observed,expected,label):
    _check(isinstance(observed,list) and len(observed)==len(expected),label+':complete_series_required')
    largest=0.
    for i,(a,b) in enumerate(zip(observed,expected),1):
        _scalar(a,b,label+':hour:'+str(i))
        largest=max(largest,abs(a-b))
    return dict(hours=len(expected),maximum_absolute_difference=largest,
        expected_sha256=_digest(expected),observed_sha256=_digest(observed))


def _dependencies():
    modules=[emission,bridge,main]
    folder=Path(__file__).parent
    research_files=['epb_research.py','epb_ground.py','penb_ground_allocation.py','penb_hourly.py','epb_arithmetic.py','models.py']
    m2_files=['epb_building.py','penb_zone_coupling.py','penb_capacity.py','penb_airflow.py',
        'penb_pressure_airflow.py','penb_surface_iteration.py','penb_surface_lag.py',
        'penb_ground_basement.py','penb_ground_hourly.py','penb_ground_property_package.py','penb_unconditioned.py',
        'penb_reference_ventilation.py','penb_supply_air.py','penb_passive_heat_recovery.py',
        'penb_active_ahu_models.py','penb_ventilation_fans.py','penb_czech.py']
    research_hash=hashlib.sha256(b''.join((folder/name).read_bytes() for name in research_files)+
        json.dumps(m2.epb_research.RUNTIME,sort_keys=True).encode()).hexdigest()
    m2_hash=hashlib.sha256(b''.join((folder/name).read_bytes() for name in m2_files)+research_hash.encode()).hexdigest()
    values={name:hashlib.sha256((folder/name).read_bytes()).hexdigest()
        for name in sorted(set(research_files+m2_files+[Path(module.__file__).name for module in modules]))}
    current=(m2_hash==m2.IMPLEMENTATION_SHA256 and research_hash==m2.epb_research.IMPLEMENTATION_SHA256 and
        all(values[Path(module.__file__).name]==module.IMPLEMENTATION_SHA256 for module in modules))
    return dict(files=values,loaded_sources_current=current,source_evidence=SOURCE_EVIDENCE,
        dependency_sha256=_digest(values))


def _clock(case,zid):
    _check(len(case.zones)==1 and case.zones[0].id==zid,'one_source_zone_required')
    zone=case.zones[0]
    _check(zone.warmup_hours==744 and len(zone.hours)==9504,'native9504_with744warmup_required')
    dates=[datetime(2001,1,1)+timedelta(hours=i) for i in range(8760)]
    _check([(h.month,h.hour_ending) for h in zone.hours[744:]]==[(d.month,d.hour+1) for d in dates],
        'canonical8760_clock_required')
    _check([h.model_dump(mode='json') for h in zone.hours[:744]]==
        [h.model_dump(mode='json') for h in zone.hours[-744:]],'same_year_warmup_required')
    return zone


def _without(case,fields):
    value=case.model_dump(mode='json')
    for z in value['zones']:
        for h in z['hours']:
            for f in fields:h.pop(f,None)
    return _digest(value)


def _native_book(physical,thermal,zid):
    _check(thermal.get('input_sha256')==_native(physical),'native_input_hash_mismatch')
    _check(thermal.get('implementation_sha256')==m2.IMPLEMENTATION_SHA256,'native_runtime_mismatch')
    _check(thermal.get('hours_calculated')==8760 and thermal.get('warmup_hours')==744,
        'complete_native_clock_required')
    rows=thermal.get('hourly')
    _check(isinstance(rows,list) and len(rows)==8760,'complete_native_rows_required')
    _check(all(set(row.get('zones',{}))=={zid} for row in rows),'native_zone_inventory_mismatch')
    output=[max(_number(row['zones'][zid]['power_w']),0.)/1000. for row in rows]
    _scalar(thermal['annual_heating_need_kwh'],math.fsum(output),'native_annual_need_mismatch')
    return output


def _attainment(physical,thermal):
    zone=physical.zones[0];hours=[];maximum=0.
    for n,(h,row) in enumerate(zip(zone.hours[744:],thermal['hourly']),1):
        t=_number(row['zones'][zone.id]['operative_temperature_c'])
        # Solver arithmetic roundoff is distinct from a physical comfort band.
        noise=512*sys.float_info.epsilon*max(1.,abs(t),abs(h.heating_setpoint_c))
        shortfall=h.heating_setpoint_c-t
        if h.heating_enabled and shortfall>noise:
            hours.append(n);maximum=max(maximum,shortfall)
    return dict(hours=len(hours),maximum_shortfall_k=maximum,
        first_hour=hours[0] if hours else None,attained=not hours)


def _kernel(configuration,services,case,heat,*,reference):
    """Independent simple aggregate-gas transfer, including owned pump energy."""
    c=configuration;g=c.heating;zid=c.heating_emission.zone_id
    for f in ('heating_supply','shared_heating_dhw_supply','dedicated_dhw_supply','dhw_distribution'):
        _check(getattr(c,f,None) is None,'aggregate_kernel_scope_excludes:'+f)
    _check(not c.heating_circuits,'aggregate_kernel_scope_excludes:heating_circuits')
    _check(g.kind=='boiler' and g.carrier=='gas' and g.seasonal_heat_pump is None and
        g.auxiliary_input is None and g.fuel_energy_basis=='net_calorific_value' and
        g.fuel_hhv_lhv_ratio is None,'simple_net_gas_kernel_required')
    _check(not (getattr(c,'reference_heating_evidence',None) if reference else None),
        'separate_reference_auxiliary_scope_required')
    dis,gen=(.9,.92) if reference else (g.distribution_efficiency,g.performance)
    em=.88 if reference else 1.
    pump=g.auxiliary_active_w*(.54 if reference else 1.)
    gas=[q/dis/em/gen for q in heat]
    auxiliary=[pump/1000. if q>1e-9 else 0. for q in heat]
    expected=[a+b for a,b in zip(gas,auxiliary)]
    s=case['systems'];rows=s.get('hourly')
    _check(isinstance(rows,list) and len(rows)==8760,'complete_service_CSV_rows_required')
    checked=_series([row['heating_kwh'] for row in rows],expected,
        'reference_heating_service' if reference else 'actual_heating_service')
    _scalar(s['end_uses']['heating'],math.fsum(expected),'annual_heating_service_mismatch')
    _scalar(s['carrier_end_uses_kwh']['gas']['heating'],math.fsum(gas),'gas_heating_input_mismatch')
    _scalar(s['auxiliary_by_end_use_kwh']['heating'],math.fsum(auxiliary),'heating_auxiliary_mismatch')
    _scalar(s['zones'][zid]['heating_generator_input_kwh'],math.fsum(gas),'generator_zone_input_mismatch')
    months=s.get('monthly');_check(isinstance(months,list) and len(months)==12,'complete_monthly_service_book_required')
    offset=0
    for month,hours in enumerate((744,672,744,720,744,720,744,744,720,744,720,744),1):
        row=months[month-1];_check(row['month']==month,'monthly_service_clock_mismatch')
        _scalar(row['end_uses']['heating'],math.fsum(expected[offset:offset+hours]),'monthly_heating_service_mismatch')
        _scalar(row['carrier_end_uses_kwh']['gas']['heating'],math.fsum(gas[offset:offset+hours]),'monthly_gas_input_mismatch')
        offset+=hours
    if not reference:
        # Explicitly disallow adding emission losses as recoverable room heat.
        recover=[(q/dis-q)*g.recoverable_distribution_fraction for q in heat]
        if c.hot_water.enabled:
            water=c.hot_water;draws=services['zones'][zid]['dhw_l']
            _check(len(draws)==8760,'complete_draw_clock_required')
            for i,draw in enumerate(draws):
                active=(draw>0) if water.pipe_loss_operation=='draw_hours' else True
                losses=(water.storage_l*water.storage_loss_wh_l_day+
                    (water.pipe_length_m*water.pipe_loss_wh_m_day if active else 0.))/24000.
                recover[i]+=losses*water.recoverable_loss_fraction
        _series(s['recoverable_zone_kwh'][zid],recover,'recoverable_heat_excludes_emission_loss')
    return dict(verified=True,scope='simple_net_gas_aggregate_distribution_and_owned_pump',
        hourly_comparison=checked,annual_gas_input_kwh=math.fsum(gas),
        annual_auxiliary_kwh=math.fsum(auxiliary))


def evaluate(configuration,compiled,system_cases=None):
    value=getattr(configuration,'heating_emission',None)
    if value is None:
        return dict(applicable=False,not_applicable=True,phase='not_applicable',reasons=[],can_issue=False)
    if getattr(value, 'method', None) == main.PERIOD_METHOD:
        from . import penb_emission_period_acceptance
        return penb_emission_period_acceptance.evaluate(configuration,compiled,system_cases=system_cases)
    reasons=[];math_reasons=[];kernel_reasons=[];reference_reasons=[]
    result=dict(version=VERSION,scope=SCOPE,applicable=True,phase='input' if system_cases is None else 'result',
        selected_hourly_emission_component_verified=False,actual_emission_arithmetic_verified=False,
        actual_source_and_native_binding_verified=False,actual_service_port_transfer_verified=False,
        actual_aggregate_kernel_transfer_verified=False,reference_policy_verified=False,
        actual_recoverable_fixed_point_verified=False,
        actual_original_and_adjusted_targets_attained=False,
        reference_targets_attained=False,
        upstream_M2_whole_method_accepted=False,whole_PENB_accepted=False,can_issue=False)
    dependencies=_dependencies();result['dependencies']=dependencies
    try:
        _check(dependencies['loaded_sources_current'],'reviewed_loaded_dependency_changed')
        spec=main.HeatingEmission.model_validate(_plain(value));zid=spec.zone_id
        origin=compiled['actual'];zone=_clock(origin,zid)
        _check(set(configuration.zones)=={zid},'configuration_zone_inventory_mismatch')
        _scalar(zone.heating_capacity_w,spec.nominal_useful_output_kw*1000.,'source_nominal_capacity_mismatch')
        _scalar(zone.heating_convective_fraction,spec.convective_fraction,'source_convective_fraction_mismatch')
        _scalar(configuration.heating.emission_efficiency,1.,'duplicate_aggregate_eta_em')
        _check(spec.reference_policy==main.REFERENCE_POLICY,'prescribed_reference_policy_required')
        _check(len(origin.zones)==1 and not origin.partitions and not origin.internal_masses and
            not origin.air_links and not origin.thermal_links and not origin.external_unconditioned and
            origin.directed_airflow is None and zone.ground is None and not zone.unconditioned and
            all(s.boundary=='outdoors' for s in zone.surfaces) and zone.cooling_capacity_w==0 and
            not any(h.cooling_enabled for h in zone.hours),'selected_outdoor_heating_scope_required')
        for key in ('pressure_infiltration','ventilation_heat_recovery','reference_ventilation_recovery',
                'ventilation_supply_profile','passive_balanced_heat_recovery','active_ahu_supply'):
            _check(getattr(zone,key,None) is None,'selected_scope_excludes:'+key)
        if spec.corrections.embedded_k:
            delta=math.fsum(getattr(spec.corrections,key) for key in ('stratification_k','control_accuracy_k',
                'radiation_k','hydraulic_imbalance_k','room_automation_k'))
            _check(all(not h.heating_enabled or h.heating_setpoint_c+delta>h.temperature_c
                for h in zone.hours[744:]),'selected_embedded_temperature_domain_unverified')
        result['configuration_emission_sha256']=_digest(spec)
        result['origin_before_service_recoveries_sha256']=_native(origin)
        if system_cases is None:
            result['input_binding_verified']=True
            result['reasons']=['annual_original_adjusted_and_reference_results_required']
            return result
        _check(isinstance(system_cases,dict) and 'actual' in system_cases,'actual_case_required')
        actual=system_cases['actual'];pair=actual['heating_emission_pair'];binding=pair['project_binding']
        _check(binding['origin_before_service_recoveries_sha256']==_native(origin),'compiled_origin_binding_mismatch')
        original=m2.Building.model_validate(pair['physical_inputs']['original'])
        adjusted=m2.Building.model_validate(pair['physical_inputs']['adjusted'])
        original_zone=_clock(original,zid);adjusted_zone=_clock(adjusted,zid)
        _check(_native(actual['physical_input'])==_native(original),'canonical_original_physical_input_required')
        _check(_without(original,('heating_setpoint_c',))==_without(adjusted,('heating_setpoint_c',)),
            'non_setpoint_pair_operands_changed')
        _check(_without(origin,('internal_gains_w','internal_convective_fraction'))==
            _without(original,('internal_gains_w','internal_convective_fraction')),'non_recovery_origin_operands_changed')
        applied=actual['applied_recoveries_kwh'][zid]
        _check(isinstance(applied,list) and len(applied)==8760,'complete_applied_recovery_book_required')
        for n,(base,current) in enumerate(zip(zone.hours,original_zone.hours)):
            _scalar(current.internal_gains_w,base.internal_gains_w+_number(applied[(n-744)%8760])*1000.,
                'source_recoverable_gain_mismatch:'+str(n))
        native=pair['thermal_results']
        base_heat=_native_book(original,native['original'],zid)
        inc_heat=_native_book(adjusted,native['adjusted'],zid)
        _check(_digest(actual['thermal'])==_digest(native['original']),'canonical_original_useful_need_required')
        _check(binding['configuration_emission_sha256']==_digest(spec) and
            binding['original_physical_input_sha256']==_native(original) and
            binding['orchestrator_implementation_sha256']==main.IMPLEMENTATION_SHA256,
            'project_emission_source_binding_mismatch')
        for key in ('original','adjusted'):
            _check(binding['native_results_sha256'][key]==_digest(native[key]),'native_result_book_changed:'+key)
        receipt=pair['source_receipt']
        _check(receipt['native_M2_calls']==2 and receipt['native_engine']==m2.VERSION and
            receipt['native_implementation_sha256']==m2.IMPLEMENTATION_SHA256 and
            receipt['emission_implementation_sha256']==emission.IMPLEMENTATION_SHA256 and
            receipt['orchestrator_implementation_sha256']==bridge.IMPLEMENTATION_SHA256 and
            receipt['original_physical_input_sha256']==_native(original) and
            receipt['adjusted_physical_input_sha256']==_native(adjusted),'native_pair_receipt_mismatch')
        request=emission.HourlySetpointRequest(method='CSN-EN15316-2:2018-hourly-heating-Eq16-29',
            source_basis=spec.source_basis,zone_id=zid,role='actual',period_id=spec.period_id,
            base_m2_input_sha256=_native(original),hours=list(range(1,8761)),
            original_heating_setpoint_c=[h.heating_setpoint_c for h in original_zone.hours[744:]],
            corrections=spec.corrections,nominal_useful_output_kw=spec.nominal_useful_output_kw,
            convective_fraction=spec.convective_fraction,convective_fraction_basis=spec.convective_fraction_basis)
        pair_request=bridge.Request(method=bridge.METHOD,source_basis=spec.source_basis,physical=original,
            emission=request,auxiliary_absence_basis=spec.auxiliary_absence_basis)
        _check(pair['method']==bridge.METHOD and binding['method']==main.METHOD and
            binding['component_request_sha256']==_digest(pair_request) and pair['input_sha256']==_digest(pair_request),
            'component_request_binding_mismatch')
        adjustment=pair['emission']['adjustment']
        _check(pair['emission']['method']==request.method and pair['emission']['input_sha256']==_digest(request) and
            adjustment['request_sha256']==_digest(request) and adjustment['zone_id']==zid and
            adjustment['role']=='actual' and adjustment['period_id']==spec.period_id,
            'emission_adjustment_request_binding_mismatch')
        _series(adjustment['heating_setpoint_c'],[h.heating_setpoint_c for h in adjusted_zone.hours[744:]],
            'reported_adjustment_targets')
        for key,physical,values,applied_adjustment in [('original',original,base_heat,None),
                ('adjusted',adjusted,inc_heat,_digest(request))]:
            port=emission.ThermalLoadPort(source_basis=spec.source_basis,zone_id=zid,role='actual',
                period_id=spec.period_id,hours=list(range(1,8761)),physical_input_sha256=_native(physical),
                applied_adjustment_sha256=applied_adjustment,heating_output_kwh=values)
            _check(pair['emission']['source_port_sha256'][key]==_digest(port),'emission_native_port_binding_mismatch:'+key)
        c=spec.corrections
        with localcontext() as context:
            context.prec=45
            delta=sum((Decimal(str(getattr(c,key))) for key in ('stratification_k','control_accuracy_k',
                'radiation_k','hydraulic_imbalance_k','room_automation_k')),Decimal(0))
        delta=float(delta)
        for a,b in zip(original_zone.hours,adjusted_zone.hours):
            _scalar(b.heating_setpoint_c,a.heating_setpoint_c+delta,'Eq16_17_target_mismatch')
        rows=pair['emission']['hourly'];_check(isinstance(rows,list) and len(rows)==8760,'complete_emission_rows_required')
        expected=[]
        for i,(q0,qi,h) in enumerate(zip(base_heat,inc_heat,original_zone.hours[744:]),1):
            useful=min(qi,spec.nominal_useful_output_kw)
            target=h.heating_setpoint_c+delta
            if useful and c.embedded_k:
                _check(target>h.temperature_c,'Eq20_positive_denominator_required')
                with localcontext() as context:
                    context.prec=45
                    embedded=float(Decimal(str(useful))*Decimal(str(c.embedded_k))/
                        (Decimal(str(target))-Decimal(str(h.temperature_c))))
            else:embedded=0.
            required=useful+embedded;_check(required>=0,'negative_emission_input')
            row=dict(hour_of_year=i,original_M2_output_kwh=q0,adjusted_M2_output_kwh=qi,
                useful_adjusted_output_kwh=useful,capacity_shortfall_kwh=qi-useful,
                embedded_loss_kwh=embedded,emission_loss_kwh=useful-q0+embedded,
                required_emission_input_kwh=required)
            for key,target_value in row.items():_scalar(rows[i-1][key],target_value,'Eq20_22_23:'+key+':hour:'+str(i))
            expected.append(row)
        totals={key:math.fsum(r[key] for r in expected) for key in expected[0] if key.endswith('_kwh')}
        for key,target in totals.items():_scalar(pair['emission']['totals'][key],target,'emission_total:'+key)
        _scalar(pair['emission']['adjustment']['increment_k'],delta,'reported_Eq17_increment_mismatch')
        _scalar(pair['emission']['auxiliary_electricity_kwh'],0.,'selected_no_emission_auxiliary_scope')
        result['actual_source_and_native_binding_verified']=True
        result['actual_emission_arithmetic_verified']=True
        try:
            returned=actual['systems']['recoverable_zone_kwh'][zid]
            _check(isinstance(returned,list) and len(returned)==8760,'complete_returned_recovery_book_required')
            residual=max(abs(_number(a)-_number(b)) for a,b in zip(returned,applied))
            _scalar(actual['maximum_recoverable_iteration_difference_kwh'],residual,'reported_recovery_residual_mismatch')
            iterations=actual['recoverable_loss_iterations']
            _check(type(iterations) is int and 1<=iterations<=14,'selected_recovery_iteration_inventory_invalid')
            _check(residual<1e-6,'existing_recovery_fixed_point_not_converged')
            result['actual_recoverable_fixed_point_verified']=True
            result['recoverable_fixed_point_residual_kwh']=residual
        except (ValueError,KeyError,TypeError,AttributeError) as error:
            reasons.append('recoverable_fixed_point:'+str(error))
        result['actual_original_target_attainment']=_attainment(original,native['original'])
        result['actual_adjusted_target_attainment']=_attainment(adjusted,native['adjusted'])
        result['actual_original_and_adjusted_targets_attained']=all(result[k]['attained'] for k in
            ('actual_original_target_attainment','actual_adjusted_target_attainment'))
        need=totals['original_M2_output_kwh'];required=totals['required_emission_input_kwh']
        eta=need/required if required else None
        audits=[actual['heating_emission_audit'],actual['systems']['heating_emission_audit']]
        _check(_digest(audits[0])==_digest(audits[1]),'case_service_emission_audit_mismatch')
        for audit in audits:
            _check(audit['physical_input_sha256']==_native(original) and
                audit['configuration_emission_sha256']==_digest(spec) and audit['zone_id']==zid and
                audit['role']=='actual' and audit['period_id']==spec.period_id and
                audit['source_norm_sha256']==SOURCE_EVIDENCE['source_sha256'], 'emission_audit_source_mismatch')
            for key,target in [('original_need_kwh',need),('required_emission_input_kwh',required),
                    ('emission_loss_kwh',totals['emission_loss_kwh']),('embedded_loss_kwh',totals['embedded_loss_kwh'])]:
                _scalar(audit[key],target,'emission_audit:'+key)
            if eta is None:_check(audit['equivalent_efficiency'] is None,'undefined_eta_must_remain_none')
            else:_scalar(audit['equivalent_efficiency'],eta,'Eq26_effective_eta_mismatch')
            _check(audit['legacy_eta_em_used'] is False and audit['emission_loss_added_as_room_gain'] is False,
                'duplicate_emission_loss_owner')
        service=actual['systems']['hourly'];_check(isinstance(service,list) and len(service)==8760,'complete_actual_service_rows_required')
        for i,(observed,expected_row) in enumerate(zip(service,expected),1):
            _check(observed['hour_of_year']==i,'actual_service_clock_mismatch')
            for field,port in [('heating_original_M2_output_kwh','original_M2_output_kwh'),
                    ('heating_adjusted_M2_output_kwh','adjusted_M2_output_kwh'),
                    ('heating_emission_input_kwh','required_emission_input_kwh'),
                    ('heating_emission_loss_kwh','emission_loss_kwh'),('heating_embedded_loss_kwh','embedded_loss_kwh')]:
                _scalar(observed[field],expected_row[port],'service_CSV:'+field+':hour:'+str(i))
        result['actual_service_port_transfer_verified']=True
        try:
            result['actual_aggregate_kernel_transfer']=_kernel(configuration,compiled['services'],actual,
                [r['required_emission_input_kwh'] for r in expected],reference=False)
            result['actual_aggregate_kernel_transfer_verified']=True
        except (ValueError,KeyError,TypeError,AttributeError) as error:
            kernel_reasons.append(str(error))
        references={};reference_attainment={}
        required_keys=['reference']
        from . import penb_requirements
        route=configuration.requirement_route
        applies=(penb_requirements.reference_contract(route,requested_regime=configuration.requirement_reference_regime)['requirement_applicable']
            if route is not None else configuration.requirement_reference_regime is not None)
        if applies or 'reference_requirement' in system_cases:required_keys.append('reference_requirement')
        for key in required_keys:
            role='classification' if key=='reference' else 'requirement'
            try:
                case=system_cases[key];physical=case['physical_input'];rz=_clock(physical,zid)
                _check('heating_emission_pair' not in case and 'heating_emission_audit' not in case['systems'],
                    'actual_emission_must_not_be_inherited_by_reference')
                _series([h.heating_setpoint_c for h in rz.hours],
                    [h.heating_setpoint_c for h in zone.hours],'reference_original_setpoints')
                policy=case['heating_emission_reference_policy']
                _check(policy==case['systems']['heating_emission_reference_policy'],'reference_policy_book_mismatch')
                _check(policy['method']==main.REFERENCE_POLICY and policy['purpose']==role and
                    policy['prescribed_emission_efficiency']==.88 and policy['actual_corrections_applied'] is False and
                    policy['actual_component_not_inherited'] is True and
                    _digest(policy['source_basis'])==_digest(spec.reference_policy_basis),'prescribed_reference_policy_mismatch')
                qref=_native_book(physical,case['thermal'],zid)
                reference_attainment[role]=_attainment(physical,case['thermal'])
                references[role]=_kernel(configuration,compiled['services'],case,qref,reference=True)
            except (ValueError,KeyError,TypeError,AttributeError) as error:
                reference_reasons.append(role+':'+str(error))
        result['references']=references
        result['reference_target_attainment']=reference_attainment
        result['reference_policy_verified']=not reference_reasons and len(references)==len(required_keys)
        result['reference_targets_attained']=bool(result['reference_policy_verified'] and
            all(row['attained'] for row in reference_attainment.values()))
        if result['reference_policy_verified'] and not result['reference_targets_attained']:
            reasons.append('reference_operative_target_not_attained')
        if not result['actual_original_and_adjusted_targets_attained']:
            reasons.append('original_or_adjusted_operative_target_not_attained')
    except (ValueError,KeyError,TypeError,AttributeError,IndexError) as error:
        math_reasons.append(str(error))
    reasons.extend('actual:'+v for v in math_reasons)
    reasons.extend('kernel:'+v for v in kernel_reasons)
    reasons.extend('reference:'+v for v in reference_reasons)
    result['reasons']=reasons
    result['selected_hourly_emission_component_verified']=bool(system_cases is not None and not reasons and
        result['actual_emission_arithmetic_verified'] and result['actual_source_and_native_binding_verified'] and
        result['actual_service_port_transfer_verified'] and result['actual_aggregate_kernel_transfer_verified'] and
        result['actual_recoverable_fixed_point_verified'] and
        result['reference_policy_verified'] and result['reference_targets_attained'] and
        result['actual_original_and_adjusted_targets_attained'])
    result['accepted_scope_sha256']=_digest(result)
    return result
