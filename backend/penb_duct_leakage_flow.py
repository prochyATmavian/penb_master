"""Current M5 detailed duct flows, Eq4a–9; explicit physical leak recipients.

M5-5 requested extract is negative; device/duct extract magnitudes here are
positive. This source step closes air flow, not an inferred pressure field,
temperature, humidity or delivered-energy calculation.
"""
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_humidity_path import _density

METHOD='CSN-EN16798-5-1:2020-detailed-duct-leakage-airflow-v1'
Flow=Annotated[Number,Field(ge=0,le=1e7)]
Factor=Annotated[Number,Field(ge=1,le=1000)]


class OutdoorBypass(Model):
    physical_path_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    boundary:Literal['source_declared_outdoor_route_only_when_all_terminal_requests_zero_no_recirculation_or_recovery']


class ZeroRequestDistribution(Model):
    method:Literal['source_declared_fixed_branch_inlet_flow_shares_at_zero_total_terminal_request']
    source_basis:Basis
    shares_by_physical_terminal_id:dict[str,Annotated[Number,Field(ge=0,le=1)]]=Field(min_length=1,max_length=100)

    @model_validator(mode='after')
    def closed_distribution(self):
        if not math.isclose(math.fsum(self.shares_by_physical_terminal_id.values()),1.,rel_tol=1e-12,abs_tol=1e-12):
            raise ValueError('Doložené podíly vstupních průtoků větví musí rozdělit celý skutečný proud právě jednou.')
        return self


class Location(Model):
    leakage_path_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    destination:Literal['conditioned_thermal_zone','outside_thermal_model']
    thermal_zone_id:str | None=Field(default=None,min_length=1,max_length=100)
    leakage_factor_part:Factor

    @model_validator(mode='after')
    def actual_recipient(self):
        if (self.destination=='conditioned_thermal_zone')!=(self.thermal_zone_id is not None):
            raise ValueError('Netěsnost musí mít skutečnou tepelnou zónu nebo výslovný vnější okraj, nikoli fiktivní místnost.')
        return self


class Terminal(Model):
    physical_terminal_id:str=Field(min_length=1,max_length=100)
    ventilation_zone_id:str=Field(min_length=1,max_length=100)
    served_thermal_zone_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    requested_supply_flow_m3_h:Flow
    requested_extract_M5_signed_m3_h:Annotated[Number,Field(ge=-1e7,le=0)]
    supply_leakage_factor:Factor
    extract_leakage_factor:Factor
    supply_leak_locations:list[Location]=Field(default_factory=list,max_length=100)
    extract_leak_locations:list[Location]=Field(default_factory=list,max_length=100)

    @model_validator(mode='after')
    def partition_leaks(self):
        for whole,parts in [(self.supply_leakage_factor,self.supply_leak_locations),(self.extract_leakage_factor,self.extract_leak_locations)]:
            if not math.isclose(whole-1,math.fsum(p.leakage_factor_part-1 for p in parts),rel_tol=1e-12,abs_tol=1e-12):
                raise ValueError('Zdrojové díly netěsnosti musí přesně rozdělit celý činitel potrubí bez zdvojení nebo ztraceného vzduchu.')
        return self


class Request(Model):
    method:Literal['CSN-EN16798-5-1:2020-detailed-duct-leakage-airflow-v1']
    source_basis:Basis
    physical_network_id:str=Field(min_length=1,max_length=100)
    role:Literal['actual','classification','requirement']
    hour_of_year:Annotated[int,Field(strict=True,ge=1,le=8760)]
    source_flow_boundary:Literal['M5_Table27_common_reference_volume_and_density']
    flow_basis:Basis
    site_altitude_m:Annotated[Number,Field(ge=-500,le=9000)]
    actual_supply_duct_inlet_m3_h:Flow
    actual_extract_duct_outlet_m3_h:Flow
    actual_AHU_operating_flow_basis:Basis
    physical_thermal_zone_ids:list[str]=Field(min_length=1,max_length=100)
    terminals:list[Terminal]=Field(min_length=1,max_length=100)
    zero_request_supply_outdoor_bypass:OutdoorBypass | None=Field(default=None,exclude_if=lambda v:v is None)
    zero_request_extract_outdoor_bypass:OutdoorBypass | None=Field(default=None,exclude_if=lambda v:v is None)
    zero_request_supply_branch_distribution:ZeroRequestDistribution | None=Field(default=None,exclude_if=lambda v:v is None)
    zero_request_extract_branch_distribution:ZeroRequestDistribution | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def physical_inventory(self):
        ids=self.physical_thermal_zone_ids
        if len(set(ids))!=len(ids)or any(not v or len(v)>100 for v in ids):
            raise ValueError('Tepelné zóny potrubní sítě musí mít jediné skutečné identity.')
        terminal_ids=[t.physical_terminal_id for t in self.terminals]
        leak_ids=[p.leakage_path_id for t in self.terminals for p in [*t.supply_leak_locations,*t.extract_leak_locations]]
        if len(set(terminal_ids))!=len(terminal_ids)or len(set(leak_ids))!=len(leak_ids):
            raise ValueError('Jeden fyzický terminál nebo netěsnost nesmějí být zaúčtovány dvakrát.')
        bypass=[p.physical_path_id for p in [self.zero_request_supply_outdoor_bypass,self.zero_request_extract_outdoor_bypass]if p is not None]
        if len(set(bypass))!=len(bypass)or set(bypass)&set(terminal_ids+leak_ids):
            raise ValueError('Skutečná venkovní obtoková cesta nesmí být totožná s jiným obtokem, terminálem nebo netěsností.')
        for distribution,route in [(self.zero_request_supply_branch_distribution,self.zero_request_supply_outdoor_bypass),
                (self.zero_request_extract_branch_distribution,self.zero_request_extract_outdoor_bypass)]:
            if distribution is not None and (set(distribution.shares_by_physical_terminal_id)!=set(terminal_ids)or route is not None):
                raise ValueError('Doložené nulové rozdělení musí pokrýt přesně skutečné větve a nesmí stejný celý proud současně poslat do venkovního obtoku.')
        if any(t.served_thermal_zone_id not in ids for t in self.terminals)or any(
                p.thermal_zone_id is not None and p.thermal_zone_id not in ids for t in self.terminals for p in [*t.supply_leak_locations,*t.extract_leak_locations]):
            raise ValueError('Potrubí odkazuje na neexistující skutečnou tepelnou zónu.')
        return self


def calculate(value):
    r=Request.model_validate(value.model_dump(mode='json')if isinstance(value,Request)else value)
    requested_supply=math.fsum(t.supply_leakage_factor*t.requested_supply_flow_m3_h for t in r.terminals)
    requested_extract=-math.fsum(t.extract_leakage_factor*t.requested_extract_M5_signed_m3_h for t in r.terminals)
    if not requested_supply and r.actual_supply_duct_inlet_m3_h and r.zero_request_supply_outdoor_bypass is None and r.zero_request_supply_branch_distribution is None:
        raise ValueError('Nenulový přívod při nulovém požadavku potřebuje vlastní doložené rozdělení nebo bypass; rovnice6 nesmí dělit nulou ani vytvořit příjemce.')
    if not requested_extract and r.actual_extract_duct_outlet_m3_h and r.zero_request_extract_outdoor_bypass is None and r.zero_request_extract_branch_distribution is None:
        raise ValueError('Nenulový odvod při nulovém požadavku potřebuje vlastní doložené rozdělení nebo bypass; rovnice7 nesmí dělit nulou.')
    rooms={z:dict(terminal_supply_m3_h=0.,terminal_extract_m3_h=0.,supply_leak_into_room_m3_h=0.,extract_leak_from_room_m3_h=0.)for z in r.physical_thermal_zone_ids}
    bypass_sup=r.actual_supply_duct_inlet_m3_h if not requested_supply and r.zero_request_supply_outdoor_bypass is not None else 0.
    bypass_eta=r.actual_extract_duct_outlet_m3_h if not requested_extract and r.zero_request_extract_outdoor_bypass is not None else 0.
    rows=[];leaks=[];outside_supply=0.;outside_extract=0.;requirements=[]
    for t in r.terminals:
        sup=r.actual_supply_duct_inlet_m3_h*t.requested_supply_flow_m3_h/requested_supply if requested_supply else 0.
        eta=-r.actual_extract_duct_outlet_m3_h*t.requested_extract_M5_signed_m3_h/requested_extract if requested_extract else 0.
        if not requested_supply and r.zero_request_supply_branch_distribution is not None:
            sup=r.actual_supply_duct_inlet_m3_h*r.zero_request_supply_branch_distribution.shares_by_physical_terminal_id[t.physical_terminal_id]/t.supply_leakage_factor
        if not requested_extract and r.zero_request_extract_branch_distribution is not None:
            eta=r.actual_extract_duct_outlet_m3_h*r.zero_request_extract_branch_distribution.shares_by_physical_terminal_id[t.physical_terminal_id]/t.extract_leakage_factor
        rooms[t.served_thermal_zone_id]['terminal_supply_m3_h']+=sup;rooms[t.served_thermal_zone_id]['terminal_extract_m3_h']+=eta
        unmet_sup=max(t.requested_supply_flow_m3_h-sup,0.);unmet_eta=max(-t.requested_extract_M5_signed_m3_h-eta,0.)
        rows.append(dict(physical_terminal_id=t.physical_terminal_id,ventilation_zone_id=t.ventilation_zone_id,
            served_thermal_zone_id=t.served_thermal_zone_id,actual_supply_m3_h=sup,actual_extract_m3_h=eta,
            actual_extract_M5_signed_m3_h=-eta,unmet_requested_supply_m3_h=unmet_sup,unmet_requested_extract_m3_h=unmet_eta))
        if unmet_sup>1e-10 or unmet_eta>1e-10:requirements.append('terminal_requested_airflow_not_met:'+t.physical_terminal_id)
        for side,flow,locations in [('supply',sup,t.supply_leak_locations),('extract',eta,t.extract_leak_locations)]:
            for p in locations:
                leak=(p.leakage_factor_part-1)*flow
                if p.thermal_zone_id is not None:
                    key='supply_leak_into_room_m3_h' if side=='supply'else 'extract_leak_from_room_m3_h'
                    rooms[p.thermal_zone_id][key]+=leak
                elif side=='supply':outside_supply+=leak
                else:outside_extract+=leak
                leaks.append(dict(leakage_path_id=p.leakage_path_id,physical_terminal_id=t.physical_terminal_id,
                    side=side,thermal_zone_id=p.thermal_zone_id,destination=p.destination,
                    actual_flow_m3_h=leak,direction='duct_into_surroundings' if side=='supply'else 'surroundings_into_duct'))
    for row in rooms.values():
        row['net_mechanical_air_into_room_m3_h']=math.fsum([row['terminal_supply_m3_h'],row['supply_leak_into_room_m3_h'],
            -row['terminal_extract_m3_h'],-row['extract_leak_from_room_m3_h']])
    supply_error=math.fsum([r.actual_supply_duct_inlet_m3_h,-math.fsum(x['actual_supply_m3_h']for x in rows),
        -math.fsum(x['actual_flow_m3_h']for x in leaks if x['side']=='supply'),-bypass_sup])
    extract_error=math.fsum([r.actual_extract_duct_outlet_m3_h,-math.fsum(x['actual_extract_m3_h']for x in rows),
        -math.fsum(x['actual_flow_m3_h']for x in leaks if x['side']=='extract'),-bypass_eta])
    network_error=math.fsum([math.fsum(x['net_mechanical_air_into_room_m3_h']for x in rooms.values()),
        outside_supply,bypass_sup,-outside_extract,-bypass_eta,-r.actual_supply_duct_inlet_m3_h,r.actual_extract_duct_outlet_m3_h])
    budget=256*math.ulp(max(1.,r.actual_supply_duct_inlet_m3_h,r.actual_extract_duct_outlet_m3_h))
    if max(abs(supply_error),abs(extract_error),abs(network_error))>budget:
        raise ArithmeticError('Neuzavřený skutečný objemový tok potrubí/místností/vnějšího prostředí.')
    rho=_density(r.site_altitude_m,293.)
    return dict(method=METHOD,input=r.model_dump(mode='json'),requested_supply_duct_inlet_m3_h=requested_supply,
        requested_extract_duct_outlet_m3_h=requested_extract,terminals=rows,leakage_paths=leaks,rooms=rooms,
        outside_supply_duct_leak_m3_h=outside_supply,outside_extract_duct_intake_m3_h=outside_extract,
        supply_volume_balance_error_m3_h=supply_error,extract_volume_balance_error_m3_h=extract_error,
        network_volume_balance_error_m3_h=network_error,reference_density_kg_m3=rho,
        network_mass_balance_error_kg_h=rho*network_error,roundoff_budget_m3_h=budget,
        **(dict(outside_supply_bypass_m3_h=bypass_sup,outside_extract_bypass_m3_h=bypass_eta,
            outside_supply_total_discharge_m3_h=outside_supply+bypass_sup,outside_extract_total_intake_m3_h=outside_extract+bypass_eta,
            zero_request_bypass_not_an_Eq6_7_or_duct_leak_substitution=True)if r.zero_request_supply_outdoor_bypass is not None or r.zero_request_extract_outdoor_bypass is not None else {}),
        **(dict(zero_request_source_branch_distribution_used=dict(supply=not requested_supply and r.zero_request_supply_branch_distribution is not None,
            extract=not requested_extract and r.zero_request_extract_branch_distribution is not None),zero_request_distribution_is_source_input_not_an_Eq6_7_default=True)
            if r.zero_request_supply_branch_distribution is not None or r.zero_request_extract_branch_distribution is not None else {}),
        requirements=requirements,pressure_balance_or_infiltration_inferred=False,
        thermal_or_water_or_fan_energy_inferred=False,full_normative_network_accepted=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),source='CSN EN16798-5-1:2020 (511613) 6.4.2.1.1 Eq4a–9',
        main_integration_complete=False,full_normative_network_accepted=False,can_issue=False)
