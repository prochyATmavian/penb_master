"""PV-only battery subsystem input book, separate from physical generation.

ISO52000 subsystem ports/shared-input principles are used with an explicitly
source-declared engineering convention: annual AC outputs determine common
loss shares. This is not a claim of a prescribed CSN battery SOC equation.
An allocated service-input row includes deferred stock and loss: it is NOT
the actual PV production or battery charge of that same hour.
"""
from copy import deepcopy
import hashlib
import math
from pathlib import Path
import sys
from typing import Literal

from pydantic import model_validator

from .models import Model
from .penb_normative import Basis, CZ_NREN
from . import penb_pv_storage as storage

METHOD='PV-only-battery-source-declared-annual-AC-output-shared-input-v1'
ORDER='direct_EPB_then_nonEPB_battery_remaining_EPB_then_nonEPB_PV_surplus_battery_then_DHW'
SOURCE_REVIEW=dict(source='ČSN EN ISO52000-1:2018 + Opr.1:2023',
    source_sha256='6728771b1c1debdd781ab1f9283f3a2e50a6114db68b394de154d1acd31d9f2e',
    locators=['§7.3.3/Table6 subsystem input/output ports','AnnexE shared subsystem allocation principles'],
    selected_policy_review_sha256='cd2811452554d28e57e6429b84483f4451182e1bafc2b79f313101faba36d9b3',
    formula_status='Explicit sourced engineering adaptation; not a literal prescribed CSN battery equation.',
    selected_formula='w_i=annual_AC_output_i/annual_AC_output_all; common_loss_h_i=common_loss_h*w_i; annual_input_i=annual_charge_AC*w_i.',
    hourly_allocated_input_is_not_current_PV_generation_or_charge=True,
    constraints='PV-only origin, periodic8760, nonEPB slot, no preheater, no export credit, no conditioned heat recovery.',
    whole_building_or_national_scheme_accepted=False)


class BatterySubsystemSpec(Model):
    method:Literal['PV-only-battery-source-declared-annual-AC-output-shared-input-v1']
    source_basis:Basis
    battery:storage.Battery
    dispatch_control_basis:Basis
    dispatch_order:Literal['direct_EPB_then_nonEPB_battery_remaining_EPB_then_nonEPB_PV_surplus_battery_then_DHW']
    loss_allocation_basis:Basis
    allocation_method:Literal['source_declared_annual_AC_output_proportional_shared_input']
    loss_destination:Literal['outside_conditioned_system_no_recoverable_room_heat']
    export_benefit:Literal['not_claimed']

    @model_validator(mode='after')
    def active_subsystem_only(self):
        if self.battery.usable_capacity_kwh<=0:
            raise ValueError('Nulová kapacita používá původní cestu bez bateriového subsystému; nejde o aktivní bateriové zadání.')
        return self


class Request(Model):
    method:Literal['PV-only-battery-source-declared-annual-AC-output-shared-input-v1']
    spec:BatterySubsystemSpec
    physical:storage.Request

    @model_validator(mode='after')
    def exact_physical_scope(self):
        p=self.physical
        if len(p.pv_net_production_kwh)!=8760 or p.state_boundary!='periodic_lowest_fixed_point':
            raise ValueError('Bateriová účetní metoda vyžaduje úplný periodický8760hodinový rok.')
        if p.preheater is not None:
            raise ValueError('Předehřev TV je samostatný tepelný subsystém, který tato bateriová kniha nepřijímá.')
        if p.battery is None or p.battery.model_dump(mode='json')!=self.spec.battery.model_dump(mode='json'):
            raise ValueError('Fyzický bateriový model nemá totožné zdrojové parametry.')
        if p.source_basis!=self.spec.source_basis or p.dispatch_control_basis!=self.spec.dispatch_control_basis or p.dispatch_order!=self.spec.dispatch_order:
            raise ValueError('Fyzická řada nemá totožný zdrojový a řídicí kontrakt bateriové knihy.')
        return self


def physical_request(spec:BatterySubsystemSpec,*,epb_electricity_kwh,
        non_epb_electricity_kwh,pv_net_production_kwh,other_carriers_kwh=None):
    s=BatterySubsystemSpec.model_validate(spec.model_dump(mode='python') if isinstance(spec,BatterySubsystemSpec) else spec)
    return storage.Request(method=storage.METHOD,source_basis=s.source_basis,
        dispatch_control_basis=s.dispatch_control_basis,dispatch_order=s.dispatch_order,
        interval_definition='one_hour_interval_energy_kwh',
        epb_electricity_kwh=epb_electricity_kwh,
        non_epb_electricity_kwh=non_epb_electricity_kwh,
        pv_net_production_kwh=pv_net_production_kwh,
        dhw_useful_demand_kwh=[0.]*len(pv_net_production_kwh),
        other_carriers_kwh=other_carriers_kwh or {},battery=s.battery,preheater=None,
        state_boundary='periodic_lowest_fixed_point')


def _sum(values):
    try:value=math.fsum(values)
    except OverflowError as error:raise ValueError('Bateriová kniha překročila konečný číselný rozsah.') from error
    if not math.isfinite(value):raise ValueError('Bateriová kniha není konečná.')
    return value


def _close(value,wanted,label,*,operands=()):
    budget=512*sys.float_info.epsilon*max(1.,abs(value),abs(wanted),_sum(abs(v) for v in operands))
    if not math.isfinite(value) or not math.isfinite(wanted) or abs(value-wanted)>budget:
        raise ArithmeticError('Neuzavřená alokace společného vstupu baterie: '+label)


def _totals(matrix,start=0,end=8760):
    carrier_end_uses={carrier:{use:_sum(values[start:end]) for use,values in services.items()}
        for carrier,services in matrix.items()}
    uses=sorted({use for services in matrix.values() for use in services})
    by_use={use:_sum(services.get(use,0.) for services in carrier_end_uses.values()) for use in uses}
    by_carrier={carrier:_sum(services.values()) for carrier,services in carrier_end_uses.items()}
    return dict(carrier_end_uses_kwh=carrier_end_uses,end_uses_kwh=by_use,carriers_kwh=by_carrier,
        delivered_kwh=_sum(by_use.values()),
        nonrenewable_primary_kwh=_sum(value*CZ_NREN[carrier] for carrier,value in by_carrier.items()))


def calculate(request:Request):
    c=Request.model_validate(request.model_dump(mode='python') if isinstance(request,Request) else request)
    p=c.physical
    result=storage.calculate(p)
    if result['method']!=storage.METHOD or not result['periodic_state']:
        raise ValueError('Chybí aktivní periodický fyzický bateriový subsystém.')
    rows=result['hourly'];uses=list(p.epb_electricity_kwh)
    charge=[r['battery_charge_ac_kwh'] for r in rows]
    loss=[_sum(r[key] for key in ['battery_charge_loss_kwh','battery_discharge_loss_kwh',
        'battery_self_discharge_loss_kwh']) for r in rows]
    output={use:result['service_battery_delivered_kwh'][use] for use in uses}
    output['non_epb']=[r['battery_non_epb_delivered_kwh'] for r in rows]
    C,D,L=_sum(charge),_sum(_sum(v) for v in output.values()),_sum(loss)
    _close(C-D,L,'annual AC input minus output equals actual converter/standing losses',operands=[C,D,L])
    if D==0. and (C>0. or L>0.):
        raise ValueError('Při nulovém výstupu baterie a kladném vstupu/ztrátách chybí externě doložená náhradní alokace; podíly nelze vymyslet.')
    weights={use:_sum(v)/D if D else 0. for use,v in output.items()}
    if D:_close(_sum(weights.values()),1.,'annual output shares including nonEPB')
    loss_by_slot={use:[value*weights[use] for value in loss] for use in output}
    charge_by_slot={use:[value*weights[use] for value in charge] for use in output}
    annual_input={use:C*weights[use] for use in output}
    annual_output={use:_sum(values) for use,values in output.items()}
    annual_loss={use:_sum(values) for use,values in loss_by_slot.items()}
    for use in output:
        _close(annual_input[use],annual_output[use]+annual_loss[use],use+' shared annual input')
    terminal={'electricity':deepcopy(result['service_grid_kwh']),
        'onsite_solar':{use:[d+b for d,b in zip(result['service_pv_direct_kwh'][use],output[use])] for use in uses},
        **deepcopy(p.other_carriers_kwh)}
    allocated=deepcopy(terminal)
    for use in uses:
        allocated['onsite_solar'][use]=[solar+extra for solar,extra in zip(terminal['onsite_solar'][use],loss_by_slot[use])]
        for n in range(8760):
            _close(terminal['electricity'][use][n]+terminal['onsite_solar'][use][n],
                p.epb_electricity_kwh[use][n],use+' terminal electricity demand')
    # NonEPB common-input share is explicit but is not an EPB delivered input.
    non_epb=dict(grid_kwh=[r['grid_non_epb_kwh'] for r in rows],
        direct_PV_kwh=[r['pv_non_epb_direct_kwh'] for r in rows],
        battery_output_kwh=output['non_epb'],battery_loss_kwh=loss_by_slot['non_epb'],
        allocated_solar_input_kwh=[r['pv_non_epb_direct_kwh']+d+l for r,d,l in zip(rows,output['non_epb'],loss_by_slot['non_epb'])])
    annual=_totals(allocated);terminal_annual=_totals(terminal)
    _close(annual['nonrenewable_primary_kwh'],terminal_annual['nonrenewable_primary_kwh'],
        'PV0 factor does not change grid/other carrier primary energy')
    _close(annual['delivered_kwh']-terminal_annual['delivered_kwh'],
        _sum(annual_loss[use] for use in uses),'EPB input adds its actual shared battery-loss input once',
        operands=[annual['delivered_kwh'],terminal_annual['delivered_kwh']])
    # Whole source inventory: allocation does not create fresh PV generation.
    allocated_solar_all=_sum(_sum(values) for values in allocated['onsite_solar'].values())+_sum(non_epb['allocated_solar_input_kwh'])
    _close(allocated_solar_all+_sum(r['grid_export_kwh'] for r in rows),
        _sum(p.pv_net_production_kwh),'annual PV resource, all uses and actual export')
    from .penb_hourly import MONTH_HOURS
    monthly=[];start=0
    for month,length in enumerate(MONTH_HOURS,1):
        end=start+length
        monthly.append(dict(month=month,**_totals(allocated,start,end),
            battery_loss_by_slot_kwh={use:_sum(values[start:end]) for use,values in loss_by_slot.items()}))
        start=end
    delivered=[];primary=[]
    for n in range(8760):
        delivered.append(_sum(value[n] for services in allocated.values() for value in services.values()))
        primary.append(_sum(value[n]*CZ_NREN[carrier] for carrier,services in allocated.items() for value in services.values()))
    return dict(method=METHOD,source_review=SOURCE_REVIEW,intervals=8760,
        input=c.model_dump(mode='json'),physical=result,
        terminal_carrier_end_uses_kwh=terminal,allocated_carrier_end_uses_kwh=allocated,
        terminal_annual=terminal_annual,annual=annual,monthly=monthly,
        hourly_delivered_kwh=delivered,hourly_nonrenewable_primary_kwh=primary,
        allocation_weights=weights,battery_loss_by_slot_kwh=loss_by_slot,
        actual_charge_input_allocated_by_annual_share_kwh=charge_by_slot,
        annual_battery_input_by_slot_kwh=annual_input,annual_battery_output_by_slot_kwh=annual_output,
        annual_battery_loss_by_slot_kwh=annual_loss,non_epb_input_book=non_epb,
        annual_charge_input_kwh=C,annual_terminal_battery_output_kwh=D,annual_battery_loss_kwh=L,
        annual_charge_minus_output_minus_loss_residual_kwh=C-D-L,
        no_output_allocation='all_zero_no_battery_input_or_loss' if D==0 else 'annual_AC_output_shares',
        assigned_input_is_not_same_hour_PV_generation_or_actual_charge=True,
        loss_allocation_is_source_declared_engineering_convention=True,
        CSN_battery_SOC_equation_claimed=False,
        non_EPB_battery_input_excluded_from_EPBindices=True,
        conversion_or_auxiliary_energy_counted_twice=False,
        conditioned_loss_heat_recovery_performed=False,preheater_method_accepted=False,
        optional_export_benefit_applied=False,export_credit_kwh=0.,
        production_unchanged=True,documentary_authenticity_or_full_PENB_accepted=False,can_issue=False,
        input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),
        implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())


def contract():
    return dict(method=METHOD,spec=BatterySubsystemSpec.model_json_schema(),request=Request.model_json_schema(),
        source_review=SOURCE_REVIEW,
        physical_helper='physical_request(spec,epb_electricity_kwh=...,non_epb_electricity_kwh=...,pv_net_production_kwh=...,other_carriers_kwh=...)',
        battery_zero_capacity='Omit the opt-in spec and retain the original no-storage method.',
        source_defined_port_model_is_not_prescribed_CSN_SOC_equation=True,
        production_must_not_be_derived_from_allocated_book=True,
        annual_D_zero_with_positive_C_or_loss_requires_unimplemented_sourced_fallback=True,
        independent_source_and_current_main_result_binding_required=True,can_issue=False)
