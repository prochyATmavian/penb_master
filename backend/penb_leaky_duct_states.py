"""Actual adiabatic duct streams: leaking air is not a wall heat gain.

One common M5 reference density is used for all dry-air streams. This exact
no-wall-exchange domain avoids the nonzero-conductance sign ambiguity in
printed Eq19. A supplied interpretation explicitly distinguishes normalized
mass mixing from literal Eq20; an unclosed literal value cannot feed an AHU.
Current sensible donor temperatures and preceding-step return moisture have
different source clocks, as in the existing joint moisture path.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator,field_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_humidity_path import AirState,humidity_ratio
from . import penb_duct_leakage_flow as ducts

METHOD='EN16798-M5-adiabatic-leaky-duct-streams-v1'
CP=.000279


class Room(Model):
    zone_id:str=Field(min_length=1,max_length=100)
    current_native_air_temperature_c:Annotated[Number,Field(ge=-80,le=80)]
    preceding_return_humidity_ratio_kg_kg:Annotated[Number,Field(ge=0,le=.5)]
    current_temperature_basis:Basis
    preceding_water_state_basis:Basis


class Request(Model):
    method:Literal['EN16798-M5-adiabatic-leaky-duct-streams-v1']
    source_basis:Basis
    flow:ducts.Request
    actual_supply_duct_inlet:AirState
    supply_state_basis:Basis
    actual_outside_air:AirState
    outside_state_basis:Basis
    no_conductive_heat_or_water_exchange_through_duct_wall_confirmed:Literal[True]
    wall_boundary_basis:Basis
    extract_water_interpretation:Literal['printed_Eq20','source_declared_normalized_mass_mixing']
    interpretation_basis:Basis
    rooms:list[Room]=Field(min_length=1,max_length=100)

    @field_validator('actual_supply_duct_inlet','actual_outside_air',mode='before')
    @classmethod
    def actual_numbers(cls,value):
        raw=value.model_dump()if isinstance(value,AirState)else value
        if isinstance(raw,dict)and any(isinstance(v,bool)for v in raw.values()):
            raise ValueError('Skutečný stav vzduchu potřebuje čísla, nikoli booleovský příznak.')
        return value

    @model_validator(mode='after')
    def inventory(self):
        ids=[z.zone_id for z in self.rooms]
        if len(set(ids))!=len(ids)or set(ids)!=set(self.flow.physical_thermal_zone_ids):
            raise ValueError('Skutečné teploty a předchozí vodní stavy musí pokrýt právě skutečné místnosti potrubí.')
        return self


def _budget(values):
    return 256*math.ulp(max(1.,*(abs(v)for v in values)))


def calculate(value):
    r=Request.model_validate_json(value.model_dump_json())if isinstance(value,Request)else Request.model_validate(value)
    flow=ducts.calculate(r.flow);rho=flow['reference_density_kg_m3'];rooms={z.zone_id:z for z in r.rooms}
    supply=r.actual_supply_duct_inlet;outside=r.actual_outside_air;outputs=[];extracts=[]
    terminal_meta={t.physical_terminal_id:t for t in r.flow.terminals}
    for row in flow['terminals']:
        source=rooms[row['served_thermal_zone_id']]
        outputs.append(dict(stream_id=row['physical_terminal_id'],stream_type='supply_terminal',
            destination_zone_id=source.zone_id,flow_m3_h=row['actual_supply_m3_h'],
            temperature_c=supply.temperature_c,humidity_ratio_kg_kg=supply.humidity_ratio_kg_kg))
        extracts.append(dict(stream_id=row['physical_terminal_id'],stream_type='extract_terminal',
            physical_terminal_id=row['physical_terminal_id'],source_zone_id=source.zone_id,
            flow_m3_h=row['actual_extract_m3_h'],temperature_c=source.current_native_air_temperature_c,
            humidity_ratio_kg_kg=source.preceding_return_humidity_ratio_kg_kg))
    for path in flow['leakage_paths']:
        if path['side']=='supply':
            outputs.append(dict(stream_id=path['leakage_path_id'],stream_type='supply_leak',
                destination_zone_id=path['thermal_zone_id'],flow_m3_h=path['actual_flow_m3_h'],
                temperature_c=supply.temperature_c,humidity_ratio_kg_kg=supply.humidity_ratio_kg_kg))
        else:
            donor=rooms.get(path['thermal_zone_id'])
            extracts.append(dict(stream_id=path['leakage_path_id'],stream_type='extract_leak',
                physical_terminal_id=path['physical_terminal_id'],source_zone_id=path['thermal_zone_id'],
                flow_m3_h=path['actual_flow_m3_h'],
                temperature_c=donor.current_native_air_temperature_c if donor else outside.temperature_c,
                humidity_ratio_kg_kg=donor.preceding_return_humidity_ratio_kg_kg if donor else outside.humidity_ratio_kg_kg))
    if r.flow.zero_request_supply_outdoor_bypass is not None:
        outputs.append(dict(stream_id=r.flow.zero_request_supply_outdoor_bypass.physical_path_id,stream_type='source_declared_zero_request_outdoor_bypass',
            destination_zone_id=None,flow_m3_h=flow['outside_supply_bypass_m3_h'],temperature_c=supply.temperature_c,humidity_ratio_kg_kg=supply.humidity_ratio_kg_kg))
    if r.flow.zero_request_extract_outdoor_bypass is not None:
        extracts.append(dict(stream_id=r.flow.zero_request_extract_outdoor_bypass.physical_path_id,stream_type='source_declared_zero_request_outdoor_bypass',
            physical_terminal_id=None,source_zone_id=None,flow_m3_h=flow['outside_extract_bypass_m3_h'],temperature_c=outside.temperature_c,humidity_ratio_kg_kg=outside.humidity_ratio_kg_kg))
    requirements=[]
    for stream in [*outputs,*extracts]:
        if stream['flow_m3_h']and stream['humidity_ratio_kg_kg']>humidity_ratio(stream['temperature_c'],100.,101325.)+1e-12:
            requirements.append('actual_duct_stream_needs_explicit_phase_treatment:'+stream['stream_id'])
    qsup=r.flow.actual_supply_duct_inlet_m3_h;qeta=r.flow.actual_extract_duct_outlet_m3_h
    incoming_sensible=math.fsum(rho*CP*s['flow_m3_h']*s['temperature_c']for s in extracts)
    incoming_water=math.fsum(rho*s['flow_m3_h']*s['humidity_ratio_kg_kg']for s in extracts)
    teta=incoming_sensible/(rho*CP*qeta)if qeta else None
    xeta=incoming_water/(rho*qeta)if qeta else None
    if qeta and xeta>humidity_ratio(teta,100.,101325.)+1e-12:
        requirements.append('actual_extract_mixture_needs_explicit_phase_treatment')
    diagnostics=[];literal_numerator=[]
    for row in flow['terminals']:
        ident=row['physical_terminal_id'];t=terminal_meta[ident];q=row['actual_extract_m3_h'];donor=rooms[row['served_thermal_zone_id']]
        parts=[s for s in extracts if s['physical_terminal_id']==ident]
        branch_flow=math.fsum(s['flow_m3_h']for s in parts)
        physical=math.fsum(s['flow_m3_h']*s['humidity_ratio_kg_kg']for s in parts)/branch_flow if branch_flow else None
        # Exact Eq20 diagnostic in its printed uniform-unconditioned-donor
        # domain. Multiple other-room donors cannot be collapsed to one x_sur.
        eligible=all(p.destination=='outside_thermal_model'for p in t.extract_leak_locations)
        literal=donor.preceding_return_humidity_ratio_kg_kg+(t.extract_leakage_factor-1)*outside.humidity_ratio_kg_kg if eligible and branch_flow else None
        diagnostics.append(dict(physical_terminal_id=ident,actual_extract_branch_flow_m3_h=branch_flow,
            normalized_humidity_ratio_kg_kg=physical,printed_Eq20_humidity_ratio_kg_kg=literal,
            printed_domain_applicable=eligible,
            printed_water_balance_residual_kg_h=rho*branch_flow*(literal-physical)if literal is not None else None))
        if branch_flow and literal is not None:literal_numerator.append(branch_flow*literal)
        elif branch_flow and r.extract_water_interpretation=='printed_Eq20':
            requirements.append('printed_Eq20_single_surrounding_donor_does_not_cover_actual_leak_paths:'+ident)
    selected_x=xeta
    if r.extract_water_interpretation=='printed_Eq20'and qeta and not flow.get('outside_extract_bypass_m3_h',0.):
        if any(d['actual_extract_branch_flow_m3_h']and not d['printed_domain_applicable']for d in diagnostics):selected_x=None
        else:selected_x=math.fsum(literal_numerator)/qeta
    residual=None if selected_x is None else math.fsum([incoming_water,-rho*qeta*selected_x])
    water_budget=_budget([incoming_water,0. if selected_x is None else rho*qeta*selected_x])
    if residual is None or abs(residual)>water_budget:requirements.append('selected_extract_water_equation_does_not_close_actual_dry_air_water_balance')
    sup_heat_residual=math.fsum([rho*CP*qsup*supply.temperature_c,-math.fsum(rho*CP*s['flow_m3_h']*s['temperature_c']for s in outputs)])
    sup_water_residual=math.fsum([rho*qsup*supply.humidity_ratio_kg_kg,-math.fsum(rho*s['flow_m3_h']*s['humidity_ratio_kg_kg']for s in outputs)])
    extract_heat_residual=math.fsum([incoming_sensible,-rho*CP*qeta*teta])if qeta else 0.
    for error,values in [(sup_heat_residual,[rho*CP*qsup*supply.temperature_c]),
            (sup_water_residual,[rho*qsup*supply.humidity_ratio_kg_kg]),(extract_heat_residual,[incoming_sensible])]:
        if abs(error)>_budget(values):raise ArithmeticError('Neuzavřený skutečný adiabaticý tok potrubím.')
    # Zero flow has no imposed outlet temperature/humidity. In particular it
    # must not divide by zero or become an actual source port.
    if not qeta:residual=0.;requirements=[v for v in requirements if v!='selected_extract_water_equation_does_not_close_actual_dry_air_water_balance']
    return dict(method=METHOD,input=r.model_dump(mode='json'),duct_flow=flow,supply_streams=outputs,extract_streams=extracts,
        actual_extract_outlet_temperature_c=teta,actual_normalized_extract_outlet_humidity_ratio_kg_kg=xeta,
        selected_extract_outlet_humidity_ratio_kg_kg=selected_x,printed_Eq20_diagnostics=diagnostics,
        supply_sensible_balance_error_kwh=sup_heat_residual,supply_water_balance_error_kg_h=sup_water_residual,
        extract_sensible_balance_error_kwh=extract_heat_residual,selected_extract_water_balance_error_kg_h=residual,
        extract_water_roundoff_budget_kg_h=water_budget,requirements=requirements,
        physical_state_usable=not requirements,current_sensible_and_preceding_water_clocks_distinct=True,
        leaking_air_counted_as_wall_heat_gain=False,conductive_heat_or_fan_electricity_added=False,
        printed_interpretation_is_not_official_corrigendum=True,main_integration_complete=False,
        full_normative_network_accepted=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),
        source='CSN EN16798-5-1:2020 (511613) Eq4a–9,18–20, actual dry-air/mixing conservation; explicitly no conductive wall exchange',
        unresolved='Nonzero-conductance printed Eq19 and unnormalised printed Eq20 are not silently corrected. Explicit mass-mixing interpretation is a bounded physical implementation, not independent Czech method acceptance.',
        main_integration_complete=False,full_normative_network_accepted=False,can_issue=False)
