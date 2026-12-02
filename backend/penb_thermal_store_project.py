"""Source-valued bridge for a selected homogeneous PV DHW preheater.

The water-store equations live in penb_thermal_store15316. This adapter keeps
actual PV electricity, signed room exchange and residual DHW heat distinct;
it does not authenticate equipment or accept an upstream source by itself.
"""
from copy import deepcopy
import hashlib
import json
import math
from numbers import Real
import sys
from typing import Annotated,Literal

from pydantic import Field,model_validator

from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_thermal_store15316 as core

METHOD=core.METHOD
YEAR=8760
Nonnegative=Annotated[Number,Field(ge=0)]
Efficiency=Annotated[Number,Field(ge=1,le=1)]


class PreheaterSpec(Model):
    method:Literal['CSN-EN15316-5:2026-MethodB-homogeneous-DHW-partial-draw-v1']
    source_basis:Basis
    availability_basis:Basis
    boundary_basis:Basis
    placement_basis:Basis
    electricity_basis:Basis
    store:core.Store
    heater:core.Heater
    heater_ac_power_kw:Nonnegative
    electricity_to_heat_efficiency:Efficiency
    zone_id:str=Field(min_length=1,max_length=200)
    placement:Literal['inside_conditioned_zone_direct_room_boundary']
    ambient_temperature_source:Literal['current_thermal_zone_air_temperature']
    state_boundary:Literal['periodic_temperature']
    PV_availability_priority:Literal['after_actual_EPB_nonEPB_and_battery']

    @model_validator(mode='after')
    def selected_source_boundary(self):
        if self.store.recoverable_fraction!=1.:
            raise ValueError('Vymezený vnitřní zásobník vyžaduje doložené fr=1 do vlastní zóny, nikoli převzatou národní výchozí hodnotu.')
        if self.electricity_to_heat_efficiency!=1.:
            raise ValueError('Vymezená přímá odporová patrona vyžaduje eta=1; jiná účinnost potřebuje vlastní metodu konverzních tepelných toků.')
        expected=self.heater_ac_power_kw*self.electricity_to_heat_efficiency
        _close(self.heater.thermal_power_kw,expected,'Pthermal=PAC×eta')
        return self


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _close(actual,expected,label):
    if any(isinstance(v,bool) or not isinstance(v,Real) or not math.isfinite(v) for v in [actual,expected]):
        raise ValueError('Neplatná číselná hodnota zásobníku: '+label)
    budget=256*sys.float_info.epsilon*max(1.,abs(actual),abs(expected))
    if abs(actual-expected)>budget:
        raise ValueError('Neshodné zdrojové nebo bilanční údaje zásobníku: '+label)


def _series(values,label,*,signed=False):
    if not isinstance(values,(list,tuple)) or len(values)!=YEAR:
        raise ValueError(label+': vyžaduje se úplná8760hodinová osa.')
    if any(isinstance(v,bool) or not isinstance(v,Real) or not math.isfinite(v) or
            (not signed and v<0) for v in values):
        raise ValueError(label+': vyžadují se konečné zdrojové hodnoty správného znaménka.')
    return [float(v) for v in values]


def build(spec:PreheaterSpec,required_heat,ambient,surplus,cold,hot):
    """Build a fresh norm request; available heat is not actual heater input."""
    s=PreheaterSpec.model_validate(spec.model_dump(mode='python') if isinstance(spec,PreheaterSpec) else spec)
    required=_series(required_heat,'Užitečný odběr TV')
    temperature=_series(ambient,'Teplota aktuální zóny',signed=True)
    available=_series(surplus,'Skutečný přebytek AC za baterií')
    return core.Request(method=core.METHOD,source_basis=s.source_basis,
        availability_basis=s.availability_basis,boundary_basis=s.boundary_basis,
        store=s.store,heater=s.heater,time_step_hours=1.,cold_c=cold,required_outlet_c=hot,
        required_dhw_heat_kwh=required,ambient_c=temperature,
        available_heater_heat_kwh=[min(value,s.heater_ac_power_kw)*s.electricity_to_heat_efficiency for value in available],
        state_boundary=s.state_boundary)


def ambient_profile(spec:PreheaterSpec,thermal):
    """Read the current named zone, never a regional climate stand-in."""
    rows=thermal.get('hourly')
    if not isinstance(rows,list) or len(rows)!=YEAR:
        raise ValueError('Pro okolí zásobníku chybí současný8760hodinový tepelný výsledek.')
    try:values=[row['zones'][spec.zone_id]['air_temperature_c'] for row in rows]
    except KeyError as error:raise ValueError('Umístění zásobníku nemá současnou teplotu vlastní tepelné zóny.') from error
    return _series(values,'Teplota vlastní zóny zásobníku',signed=True)


def calculate(spec:PreheaterSpec,required_heat,ambient,surplus,cold,hot):
    """Retain norm ports, actual AC input and source boundary as separate books."""
    s=PreheaterSpec.model_validate(spec.model_dump(mode='python') if isinstance(spec,PreheaterSpec) else spec)
    request=build(s,required_heat,ambient,surplus,cold,hot)
    calculated=core.calculate(request)
    available=_series(surplus,'Skutečný přebytek AC za baterií')
    rows=[]
    for n,h in enumerate(calculated['hourly']):
        ac=h['heater_input_heat_kwh']/s.electricity_to_heat_efficiency
        if ac>min(available[n],s.heater_ac_power_kw)+128*sys.float_info.epsilon*max(1.,available[n],s.heater_ac_power_kw):
            raise ArithmeticError('Patrona spotřebovala více než zdrojově dostupný AC přebytek nebo příkon.')
        rows.append(dict(hour_of_year=n+1,heater_ac_kwh=ac,
            heater_input_heat_kwh=h['heater_input_heat_kwh'],
            conversion_loss_kwh=ac-h['heater_input_heat_kwh'],
            preheat_delivered_kwh=h['dhw_output_kwh'],
            remaining_dhw_useful_kwh=h['remaining_downstream_dhw_heat_kwh'],
            preheat_signed_loss_kwh=h['signed_loss_kwh'],
            recoverable_to_room_kwh=h['recoverable_to_room_kwh'],
            ambient_heat_gain_kwh=h['ambient_heat_gain_kwh'],
            preheat_temperature_start_c=h['temperature_start_c'],
            preheat_temperature_end_c=h['temperature_end_c'],
            preheat_energy_above_cold_kwh=calculated['capacity_kwh_per_k']*(h['temperature_end_c']-cold),
            export_after_preheater_kwh=available[n]-ac))
    totals={key:math.fsum(row[key] for row in rows) for key in rows[0] if key.endswith('_kwh')
        and key!='preheat_energy_above_cold_kwh'}
    from .penb_hourly import MONTH_HOURS
    monthly=[];start=0
    for month,length in enumerate(MONTH_HOURS,1):
        block=rows[start:start+length]
        monthly.append(dict(month=month,**{key:math.fsum(row[key] for row in block) for key in totals},
            initial_temperature_c=block[0]['preheat_temperature_start_c'],final_temperature_c=block[-1]['preheat_temperature_end_c']))
        start+=length
    return dict(method=METHOD,specification=s.model_dump(mode='json'),
        input=request.model_dump(mode='json'),calculation=calculated,hourly=rows,totals=totals,monthly=monthly,
        source_review=core.SOURCE,source_input_sha256=digest(request.model_dump(mode='json')),
        heater_AC_is_distinct_from_useful_DHW_heat=True,
        ambient_heat_is_internal_room_transfer_not_PV_generation=True,
        signed_recovery_preserved=True,upstream_service_method_accepted=False,
        conversion_loss_room_boundary_accepted=True,
        whole_PENB_accepted=False,can_issue=False)


def residual_draw_services(services,original_useful_by_zone,preheat_output_kwh,configuration):
    """Virtual source-proof operands, never the actual water consumption.

    The actual main calculation must retain its original tapping clock and
    shares. This shadow is restricted to aggregate continuous-pipe/no-room-
    recovery source proofs, where scaled litres encode only residual heat.
    """
    water=configuration.hot_water
    if water.pipe_loss_operation!='continuous' or water.recoverable_loss_fraction!=0 or configuration.dhw_distribution is not None:
        raise ValueError('Reziduální zdrojový přepis zatím přijímá jen souhrnný trvalý rozvod bez vlastní vratné TV ztráty; skutečné odběry a časování se nesmějí smazat.')
    if set(original_useful_by_zone)!=set(services['zones']):
        raise ValueError('Zóny užitečné TV neodpovídají současnému službovému kontextu.')
    useful={z:_series(values,'Užitečná TV '+z) for z,values in original_useful_by_zone.items()}
    delivered=_series(preheat_output_kwh,'Výstup předehřívače',signed=True)
    original_litres={z:_series(row['dhw_l'],'Skutečný odběr vody '+z) for z,row in services['zones'].items()}
    factor=4.18*(water.hot_c-water.cold_c)/3600
    if factor<=0:raise ValueError('Rozdíl teplot TV musí být kladný.')
    for z in useful:
        for n,value in enumerate(useful[z]):_close(value,original_litres[z][n]*factor,'DHW heat/litres '+z)
    shadow=deepcopy(services);ratios=[]
    for n,q in enumerate(delivered):
        total=math.fsum(values[n] for values in useful.values())
        if not total:
            _close(q,0.,'Output without actualDHW draw')
            ratio=1.
        else:
            if q>total+128*sys.float_info.epsilon*max(1.,total):
                raise ValueError('Výstup předehřívače převyšuje skutečnou užitečnou potřebu TV.')
            ratio=(total-q)/total
            if ratio<0:ratio=0.  # Only the explicitly checked binary64 residue.
        ratios.append(ratio)
        for z in useful:shadow['zones'][z]['dhw_l'][n]=original_litres[z][n]*ratio
    return shadow,dict(method='ResidualDHWheat_encoded_as_virtual_litres_for_aggregate_source_proof',
        actual_water_consumption_changed=False,actual_main_tapping_clock_must_remain_original=True,
        actual_annual_loss_zone_ownership_must_remain_original=True,
        original_tapping_sha256=digest(original_litres),residual_virtual_tapping_sha256=digest(
            {z:row['dhw_l'] for z,row in shadow['zones'].items()}),
        required_downstream_heat_kwh=math.fsum(math.fsum(v) for v in useful.values())-math.fsum(delivered),
        ratios_sha256=digest(ratios),source_method_accepted=False)


def unchanged_upstream_electricity(before,after):
    """Source-derived guard for the selected acyclic battery composition."""
    if not isinstance(before,dict) or not isinstance(after,dict) or not before or set(before)!=set(after):
        raise ValueError('Chybí totožný inventář elektrických služeb před přidáním patrony.')
    a={key:_series(value,'Původní elektřina '+key) for key,value in before.items()}
    b={key:_series(value,'Reziduální zdrojová elektřina '+key) for key,value in after.items()}
    maximum=0.
    for use,values in a.items():
        for n,value in enumerate(values):
            _close(b[use][n],value,'Source electricity changed '+use+' hour'+str(n+1))
            maximum=max(maximum,abs(b[use][n]-value))
    return dict(original_electricity_sha256=digest(a),residual_electricity_sha256=digest(b),
        hours_checked=YEAR,maximum_absolute_difference_kwh=maximum,
        guard_is_not_an_upstream_source_acceptance=True)


def _pre_PV_source_operands(systems):
    """Fresh original service inputs, not annual imports fitted into a profile."""
    if systems.get('photovoltaic_battery_subsystem') is not None:
        return systems['photovoltaic_battery_subsystem']['input']['physical']
    if systems.get('photovoltaic_accounting') is not None:
        return systems['photovoltaic_accounting']['input']
    raise ValueError('Předehřívač vyžaduje vlastní zdrojové před-FVE elektrické a palivové řady; pracovní PR bilance nestačí.')


def _actual_dhw_source_ownership(result,actual_draws,useful,residual_services,source,configuration,*,generator_inputs=None):
    """Allocate existing generator inputs without treating virtual litres as water.

    The source was already calculated on the residual useful energy. Only
    ownership by zones is restored here: retained central losses belong to
    actual annual tapping shares, not the virtual residual source profile.
    This changes no source/carrier/service/hour/month/year energy amount.
    """
    water=configuration.hot_water;ids=list(actual_draws)
    carrier=getattr(getattr(water,'generator',None),'carrier','gas')
    legacy_gas=carrier=='gas'
    annual_draw={z:math.fsum(values) for z,values in actual_draws.items()}
    total_draw=math.fsum(annual_draw.values())
    tank_loss=water.storage_l*water.storage_loss_wh_l_day/24000
    pipe_loss=water.pipe_length_m*water.pipe_loss_wh_m_day/24000
    loss=tank_loss+pipe_loss
    shares={z:(annual_draw[z]/total_draw if total_draw else 1/len(ids) if loss else 0.) for z in ids}
    virtual_draw={z:math.fsum(residual_services['zones'][z]['dhw_l']) for z in ids}
    source_gas=_series(source['other_carriers_kwh'][carrier]['dhw'] if generator_inputs is None else generator_inputs,
                      'Současný vstup zdroje TV')
    needs={z:[] for z in ids};allocated={z:[] for z in ids}
    for n,gas in enumerate(source_gas):
        for z in ids:
            original=actual_draws[z][n]
            ratio=residual_services['zones'][z]['dhw_l'][n]/original if original else 0.
            needs[z].append(useful[z][n]*ratio+shares[z]*loss)
        total_need=math.fsum(values[n] for values in needs.values())
        if not total_need:
            _close(gas,0.,'Gas input without residualDHW purpose')
        for z in ids:allocated[z].append(gas*needs[z][n]/total_need if total_need else 0.)
        _close(math.fsum(values[n] for values in allocated.values()),gas,'DHW source ownership sum')
    annual_allocated={z:math.fsum(values) for z,values in allocated.items()}
    for z in ids:result['zones'][z]['dhw_generator_input_kwh']=annual_allocated[z]
    return dict(method='Actual_tapping_ownership_of_residual_DHW_and_retained_central_losses',
        actual_annual_tapping_l_by_zone=annual_draw,
        virtual_residual_annual_l_by_zone=virtual_draw,
        retained_central_loss_weights=shares,
        retained_annual_central_tank_loss_kwh=tank_loss*YEAR,
        retained_annual_continuous_pipe_loss_kwh=pipe_loss*YEAR,
        **({'allocated_annual_gas_input_by_zone_kwh':annual_allocated} if legacy_gas else
           {'allocated_annual_generator_input_by_zone_kwh':annual_allocated,'source_carrier':carrier}),
        original_water_tapping_sha256=digest(actual_draws),
        hourly_residual_need_by_zone_sha256=digest(needs),
        hourly_allocated_gas_input_by_zone_sha256=digest(allocated),
        **({'current_hourly_gas_source_input_sha256':digest(source_gas)} if legacy_gas else
           {'current_hourly_generator_input_sha256':digest(source_gas)}),
        virtual_litres_used_only_to_encode_source_heat=True,
        actual_water_profile_and_loss_ownership_retained=True,
        aggregate_source_and_energy_books_changed=False,
        generator_or_fuel_conversion_recalculated=False,source_method_accepted=False)


def calculate_main(thermal,services,configuration,calculator,*,with_context=False):
    """Compose an actual aggregate DHW preheater without editing operators.

    calculator is the original system function without this new dispatch hook.
    It is called for original and virtual residual service demand; all actual
    water profiles remain in the record. Only the selected independent input
    book is rebuilt, while current residual-source HVAC audits are preserved.
    """
    if configuration.shared_heating_dhw_supply is not None:
        from . import penb_shared_floor_store
        return penb_shared_floor_store.calculate_main(thermal,services,configuration,calculator,with_context=with_context)
    import numpy as np
    from . import penb_pv_accounting,penb_battery_book,penb_iso52000
    from .penb_normative import CZ_NREN
    from .penb_hourly import MONTH_HOURS
    spec=PreheaterSpec.model_validate(configuration.pv.thermal_preheater.model_dump(mode='python'))
    water=configuration.hot_water
    if not water.enabled or water.generator.kind=='none':
        raise ValueError('Předehřev vyžaduje aktivní samostatný souhrnný zdroj TV.')
    if any(getattr(configuration,key) is not None for key in ['dhw_distribution','shared_heating_dhw_supply','dedicated_dhw_supply']):
        raise ValueError('Výslovný rozvod, sdílená nebo vyhrazená zdrojová soustava TV vyžaduje vlastní navazující přejímku předehřevu.')
    if water.pipe_loss_operation!='continuous' or water.recoverable_loss_fraction!=0:
        raise ValueError('Reziduální přepočet TV vyžaduje trvalé souhrnné potrubní ztráty bez původní vratné ztráty TV; skutečné časy odběru se nesmějí nahradit virtuálními.')
    pv=configuration.pv
    if pv.normative_production is None or pv.accounting_evidence is None or pv.grid_export_evidence is not None or pv.immersion_kw or pv.battery_kwh or pv.export_credit:
        raise ValueError('Zásobník vyžaduje doloženou normovou výrobu FVE s vlastní hranicí a bez současného exportního benefitu či starých akumulačních přepínačů.')
    if spec.zone_id not in services['zones']:
        raise ValueError('Zásobník nemá současnou vlastní tepelnou zónu.')
    without=configuration.model_copy(deep=True);without.pv.thermal_preheater=None
    baseline=calculator(thermal,services,without)
    original_source=_pre_PV_source_operands(baseline)
    actual_draws={z:_series(row['dhw_l'],'Skutečný odběr vody '+z) for z,row in services['zones'].items()}
    factor=4.18*(water.hot_c-water.cold_c)/3600
    useful={z:[volume*factor for volume in values] for z,values in actual_draws.items()}
    required=[math.fsum(values[n] for values in useful.values()) for n in range(YEAR)]
    from . import penb_electric_preheater
    record,electric_ports=penb_electric_preheater.calculate(sys.modules[__name__],spec,
        configuration,thermal,required,original_source)
    residual_services,shadow_audit=residual_draw_services(services,useful,
        [row['preheat_delivered_kwh'] for row in record['hourly']],configuration)
    inner=calculator(thermal,residual_services,without)
    source=_pre_PV_source_operands(inner)
    electricity_guard=penb_electric_preheater.verify_source(sys.modules[__name__],original_source,source,electric_ports)
    dispatch_baseline=inner
    for name in ['non_epb_electricity_kwh','pv_net_production_kwh']:
        if digest(source[name])!=digest(original_source[name]):
            raise ValueError('Reziduální zdrojový přepočet změnil nepříslušný vstup '+name)
    electric=deepcopy(source['epb_electricity_kwh'])
    heater_ac=[row['heater_ac_kwh'] for row in record['hourly']]
    electric['dhw']=[v+h for v,h in zip(electric['dhw'],heater_ac)]
    other_carriers=source['other_carriers_kwh']
    result=deepcopy(inner)
    actual_zone_ownership=_actual_dhw_source_ownership(result,actual_draws,useful,residual_services,source,configuration,
        generator_inputs=electric_ports['generator'])
    if pv.battery_subsystem is not None:
        request=penb_battery_book.Request(method=penb_battery_book.METHOD,spec=pv.battery_subsystem,
            physical=penb_battery_book.physical_request(pv.battery_subsystem,
                epb_electricity_kwh=electric,non_epb_electricity_kwh=source['non_epb_electricity_kwh'],
                pv_net_production_kwh=source['pv_net_production_kwh'],other_carriers_kwh=other_carriers))
        final_book=penb_battery_book.calculate(request)
        original_physical=dispatch_baseline['photovoltaic_battery_subsystem']['calculation']['physical']
        current_physical=final_book['physical']
        for a,b in zip(original_physical['hourly'],current_physical['hourly']):
            for key in ['battery_soc_start_kwh','battery_soc_kwh','battery_charge_ac_kwh','battery_discharge_ac_kwh',
                'battery_charge_loss_kwh','battery_discharge_loss_kwh','battery_self_discharge_loss_kwh',
                'battery_non_epb_delivered_kwh','battery_epb_delivered_kwh','pv_non_epb_direct_kwh']:
                _close(b[key],a[key],'Unchanged battery/nonEPB port '+key)
        for slot,value in dispatch_baseline['photovoltaic_battery_subsystem']['calculation']['allocation_weights'].items():
            _close(final_book['allocation_weights'][slot],value,'Unchanged battery loss weight '+slot)
        matrix=final_book['allocated_carrier_end_uses_kwh']
        result['photovoltaic_battery_subsystem']=dict(input=request.model_dump(mode='json'),calculation=final_book,
            upstream_service_methods_accepted_by_this_record=False)
        result.pop('photovoltaic_accounting',None)
        physical=current_physical['hourly']
    else:
        evidence=pv.accounting_evidence
        request=penb_pv_accounting.Request(method=evidence.method,source_basis=evidence.source_basis,
            epb_electricity_kwh=electric,non_epb_electricity_kwh=source['non_epb_electricity_kwh'],
            pv_net_production_kwh=source['pv_net_production_kwh'],other_carriers_kwh=other_carriers)
        final_book=penb_pv_accounting.calculate(request)
        matrix=dict(electricity=final_book['service_grid_kwh'],onsite_solar=final_book['service_pv_kwh'],**deepcopy(other_carriers))
        result['photovoltaic_accounting']=dict(input=request.model_dump(mode='json'),calculation=final_book,
            input_stage='Current residual source inputs plus actual norm-preheater AC input; actual water profile remains separate',
            upstream_service_methods_accepted_by_this_record=False,source_evidence=evidence.model_dump(mode='json'),
            current_ISO52000_primary_series_checked=True)
        physical=None
    ledger={carrier:{use:np.asarray(values,dtype=float) for use,values in row.items()} for carrier,row in matrix.items()}
    weighting=penb_iso52000.weighted_ledger(ledger,{k:CZ_NREN[k] for k in ledger})
    carriers={key:sum(row.values()) for key,row in ledger.items()}
    uses={use:sum(row[use] for row in ledger.values()) for use in electric}
    delivered=sum(carriers.values());primary=weighting['series']['weighted_net_kwh']
    source_electric_total=[math.fsum(values[n] for values in source['epb_electricity_kwh'].values()) for n in range(YEAR)]
    maximum=0.
    for n,row in enumerate(result['hourly']):
        pre=record['hourly'][n]
        if physical is not None:
            p=physical[n]
            grid_epb=p['grid_epb_kwh'];grid_non=p['grid_non_epb_kwh'];export=p['grid_export_kwh']
            onsite=p['pv_epb_direct_kwh']+p['battery_epb_delivered_kwh']
        else:
            p=None
            grid_epb=final_book['series']['grid_epb_kwh'][n];grid_non=final_book['series']['grid_non_epb_kwh'][n]
            export=final_book['series']['grid_export_kwh'][n];onsite=final_book['series']['pv_epb_kwh'][n]
        _close(export,pre['export_after_preheater_kwh'],'Actual export minus heater AC')
        _close(grid_epb,dispatch_baseline['hourly'][n]['grid_regulated_kwh'],'Unchanged grid EPB port')
        row.update(delivered_kwh=float(delivered[n]),nonrenewable_primary_kwh=float(primary[n]),
            **{use+'_kwh':float(values[n]) for use,values in uses.items()},
            grid_all_kwh=grid_epb+grid_non,grid_regulated_kwh=grid_epb,onsite_regulated_kwh=onsite,
            immersion_kwh=pre['heater_ac_kwh'],preheat_delivered_kwh=pre['preheat_delivered_kwh'],
            preheat_loss_kwh=pre['preheat_signed_loss_kwh'],preheat_soc_kwh=pre['preheat_energy_above_cold_kwh'],
            preheat_charging_permitted=True,export_kwh=export)
        opening=(p['battery_soc_start_kwh'] if p is not None else 0.)
        closing=(p['battery_soc_kwh'] if p is not None else 0.)
        terms=[row['pv_kwh'],row['grid_all_kwh'],-source_electric_total[n],
            -source['non_epb_electricity_kwh'][n],-heater_ac[n],-export,-row['battery_loss_kwh'],opening,-closing]
        error=abs(math.fsum(terms))
        budget=256*sys.float_info.epsilon*max(1.,math.fsum(abs(value) for value in terms))
        if error>budget:raise ArithmeticError('Neuzavřená současná elektrická bilance předehřívače.')
        row['balance_error_kwh']=error;maximum=max(maximum,error)
    monthly=[];start=0
    for month,length in enumerate(MONTH_HOURS,1):
        end=start+length
        monthly.append(dict(month=month,delivered_kwh=float(delivered[start:end].sum()),
            nonrenewable_primary_kwh=float(primary[start:end].sum()),
            end_uses={key:float(values[start:end].sum()) for key,values in uses.items()},
            carriers={key:float(values[start:end].sum()) for key,values in carriers.items()},
            carrier_end_uses_kwh={key:{use:float(values[start:end].sum()) for use,values in row.items()} for key,row in ledger.items()}))
        start=end
    result.update(annual_delivered_kwh=float(delivered.sum()),annual_nonrenewable_primary_kwh=float(primary.sum()),
        annual_primary_before_export_kwh=float(primary.sum()),export_credit_kwh=0.,
        end_uses={key:float(values.sum()) for key,values in uses.items()},
        carriers={key:float(values.sum()) for key,values in carriers.items()},monthly=monthly,
        carrier_end_uses_kwh={key:{use:float(values.sum()) for use,values in row.items()} for key,row in ledger.items()},
        primary_carrier_end_uses_kwh={key:{use:float(values.sum()) for use,values in row.items()} for key,row in weighting['weighted_matrix'].items()})
    result['iso52000_accounting_audit'].update(status='selected_method6_PV_EN15316_5_thermal_preheater',
        annual=weighting['annual'],interval_audit=weighting['audit'],factors={k:CZ_NREN[k] for k in ledger},
        thermal_preheater_source_review=core.SOURCE,preheater_AC_counted_once=True,
        signed_room_transfer_is_not_new_delivered_ambient_energy=True,export_benefit_applied=False)
    aux=result['auxiliary_by_end_use_kwh']
    result['reference_primary_accounting_kwh']=dict(result['end_uses'],
        heating=result['end_uses']['heating']-aux['heating'],dhw=result['end_uses']['dhw']-aux['dhw'],
        auxiliary=aux['heating']+aux['dhw'])
    storage=result['storage'];C=record['calculation']['capacity_kwh_per_k']
    storage.update(preheat_operation='current_EN15316_5_MethodB_partial_draw',
        initial_preheat_kwh=C*(record['calculation']['initial_temperature_c']-water.cold_c),
        final_preheat_kwh=C*(record['calculation']['final_temperature_c']-water.cold_c),
        maximum_balance_error_kwh=max(maximum,record['calculation']['maximum_balance_residual_kwh']),
        thermal_preheater_state_solver=record['calculation']['state_solver'],
        preheat_state_meaning='Water enthalpy above incoming cold temperature, not a PV-only origin stock',
        preheat_loss_meaning='Signed water-to-own-room exchange; negative means room heat absorbed by water')
    storage['totals']={key:math.fsum(row[key] for row in result['hourly']) for key in baseline['storage']['totals']}
    storage['photovoltaic_production_audit']['allocation']='Source-bound PV/battery plus current homogeneous thermal preheater; physical sources remain separate'
    recovery=result['recoverable_zone_kwh'][spec.zone_id]
    result['recoverable_zone_kwh'][spec.zone_id]=[old+row['recoverable_to_room_kwh'] for old,row in zip(recovery,record['hourly'])]
    record.update(actual_dhw_l=actual_draws,residual_virtual_dhw_l={z:row['dhw_l'] for z,row in residual_services['zones'].items()},
        original_useful_dhw_by_zone_kwh=useful,upstream_electricity_guard=electricity_guard,
        actual_dhw_zone_source_allocation=actual_zone_ownership,
        residual_source_bridge=shadow_audit,actual_water_profiles_unchanged=True,
        upstream_service_methods_accepted_by_this_record=False,
        coupled_room_feedback_still_requires_convergence=True)
    result['photovoltaic_thermal_store']=record
    context=dict(configuration_without_preheater=without,baseline_systems=baseline,
        residual_services=residual_services,residual_parent_systems=inner,record=record)
    return (result,context) if with_context else result


def contract():
    return dict(method=METHOD,spec=PreheaterSpec.model_json_schema(),norm_component=core.contract(),
        configuration_path='pv.thermal_preheater',workflow_group='renewables',
        source_facts_are_not_approval=True,ambient_from_current_named_zone=True,
        room_heat_exchange_is_signed=True,complete_result_requires_fresh_upstream_source_proof=True,
        residual_virtual_litres_are_not_actual_water_consumption=True,
        downstream_source_modes=['declared_combustible_generator','delivered_heat_source',
            'electric_resistance','electric_declared_DHW_factor'],
        electric_control_sequence=['preceding_water_state_draw','residual_DHW_electricity',
            'PV_and_battery','surplus_water_charge'],
        joint_periodic_physical_boundary=True,can_issue=False)
