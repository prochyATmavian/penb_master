"""Source-owned post-AHU tight distribution; live native ambient and heat ports.

The upstream AHU controller targets its explicitly sourced unit outlet.
Actual duct outlets feed the native rooms. Heat lost into another room is
the same signed opposite port, never a second generator or negative people.
"""
from copy import deepcopy
import math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from .penb_active_ahu_models import digest,Temperature,Digest,Role,total_supply_flow
from . import penb_ahu_duct16798 as duct,penb_signed_room_heat as signed

Vector=Annotated[list[Temperature],Field(min_length=8760,max_length=8760)]


class Section(Model):
    id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    conductance_w_k:Annotated[Number,Field(ge=0,le=1e7)]
    ambient_source:Literal['source_hourly_unconditioned_temperature','current_native_room_air']
    ambient_basis:Basis
    ambient_temperature_c:Vector | None=None
    destination_zone_id:str | None=Field(default=None,min_length=1,max_length=100)
    room_convective_fraction:Annotated[Number,Field(ge=0,le=1)] | None=None
    room_heat_split_basis:Basis | None=None

    @model_validator(mode='after')
    def source_boundary(self):
        inside=self.ambient_source=='current_native_room_air'
        if inside:
            if self.ambient_temperature_c is not None or any(v is None for v in
                    (self.destination_zone_id,self.room_convective_fraction,self.room_heat_split_basis)):
                raise ValueError('Vnitřní potrubí používá živou teplotu skutečné zóny a vlastní tepelný podíl; žádnou náhradní vnitřní řadu.')
        elif self.ambient_temperature_c is None or any(v is not None for v in
                (self.destination_zone_id,self.room_convective_fraction,self.room_heat_split_basis)):
            raise ValueError('Vnější potrubí vyžaduje vlastní úplnou teplotní řadu a nevytváří vratné teplo do neexistující místnosti.')
        return self


class Path(Model):
    physical_path_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    supply_zone_id:str=Field(min_length=1,max_length=100)
    sections_in_flow_order:list[Section]=Field(min_length=0,max_length=100)
    shared_trunk_id:str | None=Field(default=None,min_length=1,max_length=100,exclude_if=lambda v:v is None)


class SharedTrunk(Model):
    physical_path_id:str=Field(min_length=1,max_length=100)
    physical_central_device_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    served_supply_zone_ids:list[str]=Field(min_length=2,max_length=20)
    sections_in_flow_order:list[Section]=Field(min_length=1,max_length=100)
    upstream_shared_trunk_id:str | None=Field(default=None,min_length=1,max_length=100,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def unique_branches(self):
        if len(set(self.served_supply_zone_ids))!=len(self.served_supply_zone_ids):
            raise ValueError('Společný kmen má každou skutečnou větev právě jednou.')
        return self


class Network(Model):
    method:Literal['source-owned-post-AHU-tight-supply-distribution-v1']
    system_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    role:Role
    physical_input_sha256:Digest
    services_sha256:Digest
    period_id:str=Field(min_length=1,max_length=100)
    calendar:Literal['hourly_nonleap_local_standard_time_no_DST']
    control_boundary:Literal['source_AHU_unit_outlet_before_downstream_distribution']
    control_boundary_basis:Basis
    paths:list[Path]=Field(min_length=1,max_length=20)
    shared_trunks:list[SharedTrunk] | None=Field(default=None,min_length=1,max_length=20,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def physical_inventory(self):
        trunks=self.shared_trunks or []
        for ids in ([p.physical_path_id for p in self.paths]+[t.physical_path_id for t in trunks],
                [p.supply_zone_id for p in self.paths],
                [s.id for p in [*self.paths,*trunks] for s in p.sections_in_flow_order]):
            if len(ids)!=len(set(ids)):
                raise ValueError('Jedna fyzická cesta/úsek a příjemce přívodu nesmějí být zdvojené; společný kmen vyžaduje vlastní společný průtok.')
        known={t.physical_path_id:t for t in trunks}
        for p in self.paths:
            if p.shared_trunk_id is None and not p.sections_in_flow_order:
                raise ValueError('Potrubní cesta potřebuje skutečné vlastní úseky nebo společný fyzický kmen.')
            if p.shared_trunk_id is not None and p.shared_trunk_id not in known:
                raise ValueError('Větev odkazuje na neexistující společný kmen.')
        for t in ordered_trunks(trunks):
            children=[k for k in trunks if k.upstream_shared_trunk_id==t.physical_path_id]
            direct=[p.supply_zone_id for p in self.paths if p.shared_trunk_id==t.physical_path_id]
            downstream=[*direct,*[z for child in children for z in child.served_supply_zone_ids]]
            if len(downstream)!=len(set(downstream)) or set(t.served_supply_zone_ids)!=set(downstream):
                raise ValueError('Inventář společného kmene přesně odpovídá navazujícím skutečným větvím bez zdvojení.')
            if t.upstream_shared_trunk_id is not None and known[t.upstream_shared_trunk_id].physical_central_device_id!=t.physical_central_device_id:
                raise ValueError('Navazující společné kmeny nesmějí zaměnit fyzickou centrální jednotku.')
        return self


def ordered_trunks(trunks):
    """Source physical DAG, independent of the order in which it was entered."""
    known={t.physical_path_id for t in trunks};done=set();pending=list(trunks);out=[]
    if any(t.upstream_shared_trunk_id is not None and t.upstream_shared_trunk_id not in known for t in trunks):
        raise ValueError('Společný kmen odkazuje na neexistující předřazený kmen.')
    while pending:
        ready=[t for t in pending if t.upstream_shared_trunk_id is None or t.upstream_shared_trunk_id in done]
        if not ready:raise ValueError('Společné potrubí obsahuje kruhovou fyzickou vazbu; nelze je počítat jako strom přívodu.')
        out.extend(ready);done.update(t.physical_path_id for t in ready)
        pending=[t for t in pending if t.physical_path_id not in done]
    return out


def apply(ahu_result,network,*,physical,thermal,services,source_origin_sha256,altitude_by_zone,central_groups=None):
    s=Network.model_validate(network)
    from .penb_active_composition import physical_sha
    if s.physical_input_sha256!=physical_sha(physical) or s.services_sha256!=digest(services):
        raise ValueError('Potrubí nenáleží aktuálnímu fyzickému a provoznímu vstupu.')
    if s.role!=ahu_result['role']:raise ValueError('Potrubní síť patří jiné posuzované roli.')
    rooms={z.id:z for z in physical.zones}
    result=deepcopy(ahu_result);room_heat={};paths=[];common_rows=[]
    if len(thermal['hourly'])!=8760:raise ValueError('Potrubí vyžaduje celý skutečný tepelný kalendář.')

    def run(path,k,flow,inlet,x,altitude):
        sections=[]
        for item in path.sections_in_flow_order:
            inside=item.ambient_source=='current_native_room_air'
            if inside and item.destination_zone_id not in rooms:
                raise ValueError('Přijímající tepelná zóna potrubí ve fyzickém modelu neexistuje.')
            ambient=(thermal['hourly'][k]['zones'][item.destination_zone_id]['air_temperature_c'] if inside else item.ambient_temperature_c[k])
            sections.append(dict(id=item.id,source_basis=item.source_basis,conductance_w_k=item.conductance_w_k,
                surroundings='conditioned_room_air' if inside else 'unconditioned_source_temperature',
                ambient_temperature_c=ambient,ambient_basis=item.ambient_basis,destination_zone_id=item.destination_zone_id,
                room_convective_fraction=item.room_convective_fraction,room_heat_split_basis=item.room_heat_split_basis))
        if not sections:
            return dict(outlet_temperature_c=inlet,flow_heat_capacity_kw_k=duct._density(altitude,293.)*flow*duct.CP,
                signed_heat_to_surroundings_kwh=0.,signed_heat_to_external_kwh=0.,room_heat_kwh={},sections=[],first_law_residual_kwh=0.)
        return duct.calculate(dict(method=duct.METHOD,source_basis=path.source_basis,
            physical_path_id=path.physical_path_id,role=s.role,hour_of_year=k+1,interval_hours=1,
            flow_basis=path.source_basis,supply_flow_m3_h=flow,site_altitude_m=altitude,
            inlet_temperature_c=inlet,inlet_humidity_ratio_kg_kg=x,sections_in_flow_order=sections))

    def retain(output,k):
        for zid,heat in output['room_heat_kwh'].items():
            q=room_heat.setdefault(zid,dict(convective_w=[0.]*8760,radiant_w=[0.]*8760))
            q['convective_w'][k]+=1000*heat['convective_kwh'];q['radiant_w'][k]+=1000*heat['radiant_kwh']
        return {key:output[key] for key in ('outlet_temperature_c','signed_heat_to_surroundings_kwh',
            'signed_heat_to_external_kwh','room_heat_kwh','sections','first_law_residual_kwh')}

    groups={g.physical_device_id:g for g in central_groups or []}
    common_by_id={}
    for trunk in ordered_trunks(s.shared_trunks or []):
        g=groups.get(trunk.physical_central_device_id)
        if g is None or not set(trunk.served_supply_zone_ids)<=set(g.room_ids):
            raise ValueError('Společný kmen musí náležet jedinému doloženému centrálnímu zařízení a jeho skutečným větvím.')
        if trunk.physical_central_device_id not in result.get('central_device_audit',{}).get('groups',{}):
            raise ValueError('Společný kmen nemá použitou fyzickou centrální jednotku ve zdrojovém výsledku.')
        ids=trunk.served_supply_zone_ids
        if set(ids)-set(result['bound_supply_by_zone']) or len({altitude_by_zone[z] for z in ids})!=1:
            raise ValueError('Společný přívod musí mít skutečné větve a jedinou hustotu vzduchu.')
        annual=[]
        for k in range(8760):
            active=[z for z in ids if total_supply_flow(result['bound_supply_by_zone'][z],k)>0]
            donor=active[0] if active else ids[0]
            inlet=(common_by_id[trunk.upstream_shared_trunk_id]['hourly'][k]['outlet_temperature_c'] if trunk.upstream_shared_trunk_id
                else result['bound_supply_by_zone'][donor].supply_temperature_c[k])
            unit_outlet=result['bound_supply_by_zone'][donor].supply_temperature_c[k]
            x=result['zones'][donor]['hourly'][k]['supply_humidity_ratio_kg_kg']
            if any(not math.isclose(result['bound_supply_by_zone'][z].supply_temperature_c[k],unit_outlet,abs_tol=1e-10,rel_tol=0.)
                    or not math.isclose(result['zones'][z]['hourly'][k]['supply_humidity_ratio_kg_kg'],x,abs_tol=1e-12,rel_tol=0.) for z in active):
                raise ValueError('Společný kmen nesmí smísit rozdílné výstupy samostatných jednotek do fiktivního přívodu.')
            total=math.fsum(total_supply_flow(result['bound_supply_by_zone'][z],k) for z in ids)
            output=run(trunk,k,total,inlet,x,altitude_by_zone[donor]);row=retain(output,k)
            native_capacity=math.fsum(rooms[z].air_capacity_wh_m3k*total_supply_flow(result['bound_supply_by_zone'][z],k)/1000 for z in ids)
            row.update(supply_flow_m3_h=total,inlet_temperature_c=inlet,
                native_air_heat_capacity_kw_k=native_capacity,AHU_air_heat_capacity_kw_k=output['flow_heat_capacity_kw_k'],
                native_minus_AHU_duct_heat_convention_kwh=native_capacity*(inlet-output['outlet_temperature_c'])-output['signed_heat_to_surroundings_kwh'])
            annual.append(row)
        receipt=dict(physical_path_id=trunk.physical_path_id,physical_central_device_id=g.physical_device_id,
            served_supply_zone_ids=list(ids),hourly=annual,physical_exchange_counted_once=True)
        if trunk.upstream_shared_trunk_id:receipt['upstream_shared_trunk_id']=trunk.upstream_shared_trunk_id
        common_rows.append(receipt);common_by_id[trunk.physical_path_id]=receipt
    for p in s.paths:
        if p.supply_zone_id not in result['bound_supply_by_zone']:
            raise ValueError('Potrubí nemá svůj skutečný předřazený přívod VZT.')
        supply=result['bound_supply_by_zone'][p.supply_zone_id]
        # The duct uses the same explicit AHU density, not the room-water
        # convention288K. Its owner supplies altitude as a computed receipt.
        altitude=altitude_by_zone[p.supply_zone_id]
        hourly=[]
        for k,h in enumerate(result['zones'][p.supply_zone_id]['hourly']):
            inlet=(common_by_id[p.shared_trunk_id]['hourly'][k]['outlet_temperature_c'] if p.shared_trunk_id else supply.supply_temperature_c[k])
            output=run(p,k,total_supply_flow(supply,k),inlet,h['supply_humidity_ratio_kg_kg'],altitude)
            h['AHU_outlet_before_distribution_c']=h['supply_temperature_c']
            if p.shared_trunk_id:h['branch_inlet_after_shared_trunk_c']=inlet
            h['supply_temperature_c']=output['outlet_temperature_c']
            supply.supply_temperature_c[k]=output['outlet_temperature_c']
            hourly.append(retain(output,k))
            native_capacity=rooms[p.supply_zone_id].air_capacity_wh_m3k*total_supply_flow(supply,k)/1000
            hourly[-1].update(native_air_heat_capacity_kw_k=native_capacity,
                AHU_air_heat_capacity_kw_k=output['flow_heat_capacity_kw_k'],
                native_minus_AHU_duct_heat_convention_kwh=native_capacity*(inlet-h['supply_temperature_c'])-output['signed_heat_to_surroundings_kwh'])
        result['zones'][p.supply_zone_id]['post_AHU_distribution_path_id']=p.physical_path_id
        supply.upstream_result_sha256=digest(result['zones'][p.supply_zone_id])
        path_record=dict(physical_path_id=p.physical_path_id,supply_zone_id=p.supply_zone_id,hourly=hourly)
        if p.shared_trunk_id:path_record['shared_trunk_id']=p.shared_trunk_id
        paths.append(path_record)
    result['post_AHU_distribution']=dict(method=s.method,source_basis=s.source_basis.model_dump(mode='json'),
        source_profile_sha256=source_origin_sha256,effective_profile_sha256=digest(s.model_dump(mode='json')),
        role=s.role,physical_input_sha256=s.physical_input_sha256,services_sha256=s.services_sha256,
        paths=paths,room_heat_w=room_heat,current_native_ambient_used=True,
        dry_air_and_water_flow_unchanged=True,extra_generator_heat_or_fan_electricity_added=False,
        air_property_conventions='M5 Table27 and the native M2 thermal coefficient remain separately prescribed; their disclosed heat-interface difference is not silently fitted or added as physical room heat.',
        full_normative_network_accepted=False,can_issue=False)
    if common_rows:result['post_AHU_distribution']['shared_trunks']=common_rows
    return result


def bind_room_port(zone,network_result):
    values=network_result['room_heat_w'].get(zone['id'])
    if values is None:return
    recipe=network_result['source_profile_sha256']
    # Do not hash the enclosing current physical-input SHA back into a
    # port inside that physical input. Bind the opposite energy/state book;
    # its enclosing source/current-case context remains separately audited.
    result_hash=digest({k:network_result[k] for k in ('paths','room_heat_w','shared_trunks') if k in network_result})
    signed.bind(zone,signed.Port(method='source-owned-signed-room-system-heat-v1',
        source_basis=network_result['source_basis'],physical_recipient_zone_id=zone['id'],role=network_result['role'],
        source_recipe_sha256=recipe,source_result_sha256=result_hash,
        calendar='hourly_nonleap_local_standard_time_no_DST',warmup='repeat_final_744_hours_of_same_year',**values))


def strip_own_room_ports(raw,network):
    """Remove only this producer's old iterate before a fresh reconstruction."""
    if network is None:return
    recipe=digest(network.model_dump(mode='json'))
    for z in raw['zones']:
        signed.strip(z,recipe)


def reporting_summary(network_result,source,*,physical_input_sha256,services_sha256):
    """Read only the consumed actual path book; signed heat is not saved fuel."""
    s=Network.model_validate(source)
    b=network_result
    effective=s.model_copy(update={'physical_input_sha256':physical_input_sha256})
    if (b.get('role')!='actual' or s.role!='actual'
            or b.get('physical_input_sha256')!=physical_input_sha256
            or b.get('services_sha256')!=services_sha256
            or b.get('source_profile_sha256')!=digest(s.model_dump(mode='json'))
            or b.get('effective_profile_sha256')!=digest(effective.model_dump(mode='json'))):
        raise ValueError('Potrubní protokol nemá skutečnou použitou zdrojovou a fyzickou vazbu.')
    paths=b.get('paths',[])
    if [(p.get('physical_path_id'),p.get('supply_zone_id')) for p in paths]!=[
            (p.physical_path_id,p.supply_zone_id) for p in s.paths]:
        raise ValueError('Vykazovaný inventář cest neodpovídá skutečné potrubní síti.')
    common=b.get('shared_trunks',[])
    if [(p.get('physical_path_id'),p.get('physical_central_device_id'),set(p.get('served_supply_zone_ids',[]))) for p in common]!=[
            (p.physical_path_id,p.physical_central_device_id,set(p.served_supply_zone_ids)) for p in ordered_trunks(s.shared_trunks or [])]:
        raise ValueError('Vykazovaný společný kmen neodpovídá skutečnému centrálnímu zařízení a větvím.')
    if [p.get('upstream_shared_trunk_id') for p in common]!=[p.upstream_shared_trunk_id for p in ordered_trunks(s.shared_trunks or [])]:
        raise ValueError('Vykazované pořadí společných kmenů neodpovídá skutečné fyzické návaznosti.')
    if [p.get('shared_trunk_id') for p in paths]!=[p.shared_trunk_id for p in s.paths]:
        raise ValueError('Vykazované větve patří jinému společnému kmeni.')
    totals=[];opposite={}
    for path in [*common,*paths]:
        rows=path.get('hourly',[])
        if len(rows)!=8760:raise ValueError('Vykazovaná potrubní cesta nemá celý skutečný rok.')
        q=[];external=[];convention=[]
        for k,r in enumerate(rows):
            fields=('signed_heat_to_surroundings_kwh','signed_heat_to_external_kwh',
                'native_minus_AHU_duct_heat_convention_kwh','first_law_residual_kwh')
            if any(not isinstance(r.get(f),(int,float)) or isinstance(r[f],bool)
                    or not math.isfinite(r[f]) for f in fields):
                raise ValueError('Potrubní protokol obsahuje neplatný tepelný operand.')
            q.append(r[fields[0]]);external.append(r[fields[1]]);convention.append(r[fields[2]])
            room_total=0.
            for zid,heat in r['room_heat_kwh'].items():
                values=[heat[f] for f in ('total_kwh','convective_kwh','radiant_kwh')]
                if any(not isinstance(v,(int,float)) or isinstance(v,bool) or not math.isfinite(v) for v in values):
                    raise ValueError('Potrubní protokol obsahuje neplatný vratný tepelný tok.')
                total,conv,rad=values
                if not math.isclose(total,conv+rad,rel_tol=1e-12,abs_tol=1e-12):
                    raise ValueError('Rozdělení tepla potrubí nezachovává skutečný znaménkový tok.')
                target=opposite.setdefault(zid,dict(convective_w=[0.]*8760,radiant_w=[0.]*8760))
                target['convective_w'][k]+=1000*conv;target['radiant_w'][k]+=1000*rad
                room_total+=total
            if not math.isclose(q[-1],external[-1]+room_total,rel_tol=1e-12,abs_tol=1e-12):
                raise ValueError('Potrubní protokol nemá uzavřený tok do skutečného okolí.')
        row=dict(physical_path_id=path['physical_path_id'],
            signed_heat_to_surroundings_kwh=math.fsum(q),signed_heat_to_external_kwh=math.fsum(external),
            native_minus_AHU_duct_heat_convention_kwh=math.fsum(convention))
        if 'supply_zone_id' in path:row['supply_zone_id']=path['supply_zone_id']
        else:row.update(physical_central_device_id=path['physical_central_device_id'],
            served_supply_zone_ids=list(path['served_supply_zone_ids']),physical_exchange_counted_once=True)
        totals.append(row)
    actual=b.get('room_heat_w',{})
    if (set(opposite)!=set(actual) or any(set(actual[z])!=set(opposite[z]) or any(
            len(actual[z][f])!=8760 or any(not math.isclose(a,v,rel_tol=1e-12,abs_tol=1e-10)
                for a,v in zip(actual[z][f],opposite[z][f])) for f in opposite[z]) for z in opposite)):
        raise ValueError('Vykazovaný vratný tok potrubí neodpovídá hodinovým portům místností.')
    out=dict(method=s.method,source_profile_sha256=b['source_profile_sha256'],
        effective_profile_sha256=b['effective_profile_sha256'],source_basis=s.source_basis.model_dump(mode='json'),
        control_boundary=s.control_boundary,paths=totals[len(common):],
        recipient_rooms=[dict(zone_id=z,convective_kwh=math.fsum(v['convective_w'])/1000,
            radiant_kwh=math.fsum(v['radiant_w'])/1000) for z,v in opposite.items()],
        heat_is_signed_not_automatically_useful_or_saved_fuel=True,
        air_property_conventions=b['air_property_conventions'],
        full_normative_network_accepted=False,can_issue=False)
    if common:out['shared_trunks']=totals[:len(common)]
    return out
