"""Read-only candidate seasonal DHW ratios from one current internal chain.

The statutory table requests an efficiency but does not itself prescribe
these formulas. Both clearly named conventions are exposed for review; no
default choice, normative approval, carrier-fuel denominator or new solve.
"""
import hashlib
import json
import math
import sys

CONVENTION='generator_thermal_outlet_net_exchange'
NAMESPACE='penb.document.G.internal_DHW_distribution_storage_reporting'


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def require(condition,label):
    if not condition:raise ValueError(label)


def numeric(value):
    require(type(value) in (int,float) and math.isfinite(value),'finite_heat_port_required')
    return value


def close(a,b,label):
    a,b=numeric(a),numeric(b)
    require(abs(a-b)<=512*sys.float_info.epsilon*max(1.,abs(a),abs(b)),label)


def balance(terms,label):
    values=[numeric(value) for value in terms]
    # Cancellation is bounded by the magnitude of the original heat ports,
    # not by the near-zero residual; no energy/parity tolerance is introduced.
    require(abs(math.fsum(values))<=512*sys.float_info.epsilon*max(1.,math.fsum(abs(v) for v in values)),label)


def year(values,label,*,signed=False):
    require(type(values) is list and len(values)==8760,label+':8760_required')
    require(all(type(v) in (int,float) and math.isfinite(v) and (signed or v>=0) for v in values),label+':invalid_value')
    return values


def readout(configuration,case,document_operands,*,convention,namespace=NAMESPACE):
    """Bounded actual one-chain MethodB+aggregate-DHW reporting audit.

Generation conversion remains per source. This function never accepts the
original simulation, norm method, a manual scalar, or a complete document.
"""
    require(type(convention) is str and convention==CONVENTION,'explicit_supported_reporting_convention_required')
    require(type(namespace) is str and namespace==NAMESPACE,'reporting_namespace_only_no_method_acceptance')
    c=configuration;w=c['hot_water'];s=case['systems'];ids=sorted(c['zones'])
    require(w['enabled'] and w['pipe_loss_operation']=='continuous' and c.get('dhw_distribution') is None,
        'selected_single_aggregate_continuous_DHW_chain_required')
    require(document_operands['version']=='current-service-document-operands-v1','current_document_operand_namespace_required')
    require(document_operands['hot_water']=={key:w[key] for key in ('enabled','hot_c','cold_c')},'current_DHW_temperature_binding_required')
    require(document_operands['configuration_sha256']==digest(c) and
        document_operands['payload_sha256']==digest(document_operands['zones']), 'current_document_operand_binding_required')
    require(set(document_operands['zones'])==set(ids),'DHW_zone_inventory_mismatch')
    supply=c.get('shared_heating_dhw_supply');dispatch=s.get('shared_heating_dhw_dispatch')
    require(supply is not None and dispatch is not None and len(supply['sources'])==len(dispatch['sources'])==1,
        'direct_current_shared_source_heat_outlet_required_no_fuel_fallback')
    source=supply['sources'][0];device=dispatch['sources'][0]
    require(device['id']==source['id'],'current_shared_source_identity_required')
    require(all(row.get('kind')=='boiler' and row.get('carrier')=='gas' and
        row.get('performance_basis')=='net_calorific_value' for row in (source,device)) and
        source.get('boiler') is None and source.get('seasonal_heat_pump') is None,
        'selected_declared_gas_boiler_LHV_without_detailed_or_heatpump_source_required')
    close(device['services']['dhw']['performance'],source['dhw_performance'],'physical_source_TV_generation_factor_mismatch')
    record=s.get('photovoltaic_thermal_store')
    require(record is not None and c['pv'].get('thermal_preheater') is not None,
        'selected_periodic_MethodB_preheater_required')
    spec=c['pv']['thermal_preheater'];native=record['calculation']
    require(spec['state_boundary']=='periodic_temperature' and record['specification']==spec,
        'current_declared_periodic_store_boundary_required')
    require(record['source_input_sha256']==digest(record['input']) and native['input']==record['input'],
        'current_native_preheater_input_binding_required')
    require(len(record['hourly'])==len(native['hourly'])==8760,'complete_store_clock_required')
    draws={z:year(document_operands['zones'][z]['dhw_l'],'actual_litres:'+z) for z in ids}
    require(record['actual_dhw_l']==draws,'actual_tapping_not_virtual_water_required')
    heat_factor=4.18*(w['hot_c']-w['cold_c'])/3600
    require(heat_factor>0,'positive_DHW_temperature_difference_required')
    useful=math.fsum(math.fsum(values) for values in draws.values())*heat_factor
    for n,(mapped,row) in enumerate(zip(record['hourly'],native['hourly'])):
        required=math.fsum(draws[z][n] for z in ids)*heat_factor
        close(row['required_dhw_heat_kwh'],required,'native_original_hourly_water_heat_binding')
        close(record['input']['required_dhw_heat_kwh'][n],required,'request_original_hourly_water_heat_binding')
        for left,right in [('heater_input_heat_kwh','heater_input_heat_kwh'),
                ('preheat_delivered_kwh','dhw_output_kwh'),('preheat_signed_loss_kwh','signed_loss_kwh'),
                ('ambient_heat_gain_kwh','ambient_heat_gain_kwh')]:
            close(mapped[left],row[right],'native_mapped_store_port_binding:'+left)
    gas_heat=numeric(device['services']['dhw']['useful_output_kwh'])
    heater_heat=math.fsum(year([h['heater_input_heat_kwh'] for h in record['hourly']],'heater_heat'))
    preheat=math.fsum(year([h['preheat_delivered_kwh'] for h in record['hourly']],'preheat_output',signed=True))
    signed_loss=math.fsum(year([h['preheat_signed_loss_kwh'] for h in record['hourly']],'signed_store_exchange',signed=True))
    ambient=math.fsum(year([h['ambient_heat_gain_kwh'] for h in record['hourly']],'ambient_heat_into_store'))
    outward=math.fsum(max(0.,h['preheat_signed_loss_kwh']) for h in record['hourly'])
    main_tank=numeric(s['dhw_aggregate_loss_audit']['annual_tank_loss_kwh'])
    main_pipe=numeric(s['dhw_aggregate_loss_audit']['annual_pipe_loss_kwh'])
    delta=numeric(native['capacity_kwh_per_k'])*(native['final_temperature_c']-native['initial_temperature_c'])
    close(gas_heat+preheat,useful+main_tank+main_pipe,'downstream_heat_outlet_and_original_taps_balance')
    balance([heater_heat,-preheat,-signed_loss,-delta],'preheater_thermal_enthalpy_balance')
    close(outward-ambient,signed_loss,'signed_room_exchange_preserved')
    close(delta,0.,'periodic_enthalpy_boundary_not_closed')
    generated_heat=gas_heat+heater_heat
    require(useful>=0 and generated_heat>=0,'nonnegative_annual_useful_and_thermal_input_required')
    require(generated_heat>0 or useful==0,'useful_heat_without_generated_heat')
    require(dispatch.get('shared_device_time_counted_once') is True,'one_current_shared_time_budget_required')
    available_hour=numeric(source['available_hours'])
    require(0<available_hour<=1 and numeric(device['maximum_hourly_runtime'])<=available_hour+1e-12,
        'selected_constant_available_hour_budget_exceeded')
    net_ratio=useful/generated_heat if generated_heat else None
    positive_ratio=useful/(generated_heat+ambient) if generated_heat+ambient else None
    equipment=(c.get('document_data') or {}).get('equipment_metadata') or {}
    nameplates=[row for row in equipment.get('generators',[]) if
        row.get('branch')=='shared_heating_dhw_supply' and row.get('source_id')==source['id']]
    require(len(nameplates)==1,'one_documentary_shared_generator_nameplate_required')
    boiler_nominal=numeric(nameplates[0]['nominal_output_kw'])
    heater_ac=math.fsum(year([row['heater_ac_kwh'] for row in record['hourly']],'actual_immersion_AC'))
    close(heater_heat,heater_ac*spec['electricity_to_heat_efficiency'],'actual_immersion_heat_conversion')
    system_id='internal_DHW_chain:'+source['id']+':preheater_zone:'+spec['zone_id']
    ports=dict(useful_actual_tap_heat_kwh=useful,shared_generator_TV_heat_outlet_kwh=gas_heat,
        immersion_heat_to_preheater_kwh=heater_heat,main_tank_loss_kwh=main_tank,
        main_continuous_pipe_loss_kwh=main_pipe,preheater_useful_output_kwh=preheat,
        preheater_signed_room_loss_kwh=signed_loss,preheater_outward_loss_kwh=outward,
        room_heat_absorbed_by_water_kwh=ambient,periodic_enthalpy_change_kwh=delta)
    common=dict(system_id=system_id,zone_ids=ids,period_hours=8760,
        actual_DHW_volume_m3=math.fsum(math.fsum(values) for values in draws.values())/1000,
        useful_need_heat_kwh=useful,distribution_storage_efficiency=net_ratio,
        distribution_storage_percent=100*net_ratio if net_ratio is not None else None,
        need_coverage_percent=100. if useful>0 else None,
        need_coverage_scope='complete_common_DHW_system_only' if useful>0 else 'not_applicable_no_useful_DHW_demand',
        need_coverage_basis='Complete common annual tap need reconciled against current thermal input/output/loss ports; no source-level attribution.',
        hourly_unmet_assessed_by_this_reporting_helper=False,
        shared_source_time_budget_within_declared_available_hour=True,
        convention=convention,reporting_only=True,whole_method_accepted=False)
    generation_sources=[dict(source_id=source['id'],kind='gas_boiler_shared_H_DHW',system_id=system_id,
        nominal_thermal_output_kw=boiler_nominal,carrier='gas',annual_carrier_input_kwh=device['services']['dhw']['carrier_input_kwh'],
        thermal_outlet_kwh=gas_heat,generation_efficiency=source['dhw_performance'],
        generator_need_coverage_percent=None,coverage_note='No independent need attribution; common100%belongs only to system summary.',
        source_basis=device['services']['dhw']['source_basis'],reporting_only=True,whole_method_accepted=False),
        dict(source_id='declared_electric_immersion_preheater',kind='electrical_immersion_preheater',system_id=system_id,
        nominal_electrical_input_kw=spec['heater_ac_power_kw'],nominal_thermal_output_kw=spec['heater']['thermal_power_kw'],
        carrier='electricity_AC',annual_carrier_input_kwh=heater_ac,thermal_outlet_kwh=heater_heat,
        generation_efficiency=spec['electricity_to_heat_efficiency'],generator_need_coverage_percent=None,
        coverage_note='Not a measured PV-to-DHW share; PV production/allocation remains separately reported.',
        source_basis=spec['electricity_basis'],reporting_only=True,whole_method_accepted=False)]
    return dict(status='reporting_only_derived_for_explicit_convention' if generated_heat else 'reporting_only_zero_heat_boundary',
        namespace=namespace,record_kind='derived_document_reporting_value_not_method_evidence',
        convention=convention,norm_article7_verified=False,reporting_only=True,
        can_approve_calculation_method=False,whole_method_accepted=False,
        period_hours=8760,scope='one_internal_DHW_chain_all_original_taps',
        zone_ids=ids,main_storage_l=w['storage_l'],preheater_storage_l=spec['store']['volume_l'],pipe_length_m=w['pipe_length_m'],
        heat_ports=ports,net_generated_heat_port_ratio=net_ratio,
        positive_all_thermal_inputs_ratio=positive_ratio,selected_value=net_ratio,
        selected_convention=convention,statutory_table_itself_defines_no_unique_formula=True,
        diagnostic_B_is_not_selected=True,common_need_summary=common,generation_sources=generation_sources,
        generation_efficiency_kept_separate_by_device=[dict(source_id=source['id'],service='dhw',efficiency=source['dhw_performance']),
            dict(source_id='declared_electric_immersion_preheater',service='dhw',efficiency=spec['electricity_to_heat_efficiency'])],
        carrier_fuel_and_external_pump_electricity_excluded_from_distribution_denominator=True,
        configuration_sha256=digest(c),document_operands_sha256=digest(document_operands),heat_ports_sha256=digest(ports),
        actual_physical_input_sha256=case['thermal']['input_sha256'],
        original_water_tapping_sha256=digest(draws),preheater_source_input_sha256=record['source_input_sha256'],
        shared_TV_source_record_sha256=digest(device['services']['dhw']),
        normative_formula_or_scope_acceptance=False,whole_PENB_accepted=False,can_issue=False)
