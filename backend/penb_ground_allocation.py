"""ISO13370:2017 informative Annex E with one physical slab/perimeter.

Only a uniform slab, zero separate perimeter bridge and zero annual indoor
amplitude are supported. E.1–E.4 allocate steady flow; the external annual
periodic term goes only to perimeter rooms. No indoor-periodic allocation is
invented. Every room receives its own F.1/F.2 virtual boundary, while the
whole-floor characteristic dimension is retained and never recomputed per room.
"""
import hashlib,math
from pathlib import Path
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .epb_ground import ISOSlab,hourly_resistance_audit,selected_hourly_resistance

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()+(Path(__file__).parent/'epb_ground.py').read_bytes()).hexdigest()


class Room(Model):
    area_m2: float = Field(gt=0,le=1e6)
    region: Literal['perimeter','central']


class Allocation(Model):
    method: Literal['ISO-13370:2017-slab-annex-E']
    source_basis: Basis
    slab: ISOSlab
    rooms: dict[str,Room] = Field(min_length=1,max_length=20)

    @model_validator(mode='after')
    def physical_scope(self):
        if self.slab.edge_insulation:
            raise ValueError('Alokace přílohy E s lokální okrajovou izolací ještě nemá ověřené rozdělení; nelze rozdělit záporný okrajový tok i centrálním místnostem.')
        if abs(math.fsum(r.area_m2 for r in self.rooms.values())-self.slab.area_m2)>1e-7:
            raise ValueError('Součet ploch místností nesouhlasí s celou fyzickou deskou.')
        if not any(r.region=='perimeter' for r in self.rooms.values()):raise ValueError('Deska s exponovaným obvodem vyžaduje okrajovou oblast.')
        if self.slab.perimeter_bridge_w_mk:raise ValueError('Dílčí alokace E zatím vyžaduje nulový samostatný obvodový most.')
        if self.slab.internal_amplitude_k:raise ValueError('Alokace vnitřní roční periodické složky není ověřená; tato větev vyžaduje nulovou vnitřní amplitudu.')
        if self.slab.monthly_internal_temperatures_c is not None and any(abs(t-self.slab.internal_mean_c)>1e-10 for t in self.slab.monthly_internal_temperatures_c):
            raise ValueError('Alokace přílohy E zatím vyžaduje konstantní doloženou vnitřní teplotu i v měsíčních řadách.')
        return self


class AllocatedSlab(Model):
    method: Literal['ISO-13370:2017-slab-annex-E-room']
    allocation: Allocation
    assembly_id: str = Field(min_length=1,max_length=100)
    zone_id: str = Field(min_length=1,max_length=100)

    @model_validator(mode='after')
    def room_exists(self):
        if self.zone_id not in self.allocation.rooms:raise ValueError('Místnost není součástí vymezené desky.')
        return self

    @property
    def area_m2(self):return self.allocation.rooms[self.zone_id].area_m2
    @property
    def floor_resistance_m2k_w(self):return self.allocation.slab.floor_resistance_m2k_w
    @property
    def interior_surface_resistance_m2k_w(self):return self.allocation.slab.interior_surface_resistance_m2k_w
    @property
    def hourly_interior_surface_resistance_m2k_w(self):return self.allocation.slab.hourly_interior_surface_resistance_m2k_w


def calculate(c:Allocation):
    from .epb_ground import calculate as slab_calculate
    s=c.slab;whole=slab_calculate(s)
    ae=math.fsum(r.area_m2 for r in c.rooms.values() if r.region=='perimeter')
    am=math.fsum(r.area_m2 for r in c.rooms.values() if r.region=='central')
    b=ae/s.exposed_perimeter_m;characteristic=whole['characteristic_dimension_m'];df=whole['equivalent_thickness_m']
    perimeter_share=ae/(am*(b+df)/(.5*characteristic+df)+ae)
    rooms={}
    for zid,room in c.rooms.items():
        edge=room.region=='perimeter'
        steady_share=(perimeter_share*room.area_m2/ae if edge else (1-perimeter_share)*room.area_m2/am)
        periodic_share=room.area_m2/ae if edge else 0.
        h=whole['steady_coefficient_w_k']*steady_share;u=h/room.area_m2
        rsi=s.interior_surface_resistance_m2k_w
        hourly_rsi=s.hourly_interior_surface_resistance_m2k_w
        if hourly_rsi is None:hourly_rsi=rsi
        effective=1/u-rsi
        nodal=selected_hourly_resistance(s,physical_r=s.floor_resistance_m2k_w,effective_r=effective)
        virtual=effective-s.floor_resistance_m2k_w-whole['half_metre_ground_resistance_m2k_w']
        if virtual<=0:raise ValueError('Alokace E vede k nekladnému virtuálnímu odporu; tento případ vyžaduje jiný ověřený model zeminy.')
        months=[]
        for m in whole['monthly']:
            steady=m['steady_flow_w']*steady_share;periodic=m['external_periodic_flow_w']*periodic_share;flow=steady+periodic
            months.append(dict(month=m['month'],internal_temperature_c=m['internal_temperature_c'],external_sinusoid_c=m['external_sinusoid_c'],
                steady_flow_w=steady,internal_periodic_flow_w=0.,external_periodic_flow_w=periodic,heat_flow_w=flow,
                virtual_temperature_c=s.internal_mean_c-flow/h,annual_delta_coefficient_w_k=flow/(s.internal_mean_c-s.external_mean_c) if s.internal_mean_c!=s.external_mean_c else None))
        rooms[zid]=dict(engine='iso13370-annex-E-bounded-1',method='ISO-13370:2017-slab-annex-E-room',zone_id=zid,
            region=room.region,area_m2=room.area_m2,source_basis=c.source_basis.model_dump(),
            input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),implementation_sha256=IMPLEMENTATION_SHA256,
            characteristic_dimension_m=characteristic,equivalent_thickness_m=df,u_ground_w_m2k=u,
            effective_floor_resistance_m2k_w=effective,nodal_floor_resistance_m2k_w=nodal,
            steady_coefficient_w_k=h,steady_allocation_fraction=steady_share,external_periodic_allocation_fraction=periodic_share,
            internal_periodic_coefficient_w_k=None,external_periodic_coefficient_w_k=whole['external_periodic_coefficient_w_k']*periodic_share,
            half_metre_ground_resistance_m2k_w=whole['half_metre_ground_resistance_m2k_w'],
            half_metre_ground_capacity_j_m2k=whole['half_metre_ground_capacity_j_m2k'],virtual_layer_resistance_m2k_w=virtual,monthly=months,
            hourly_resistance_audit=hourly_resistance_audit(u=u,interior_r=rsi,
                physical_r=s.floor_resistance_m2k_w,
                ground_r=whole['half_metre_ground_resistance_m2k_w'],
                virtual_r=virtual,nodal_r=nodal,
                area=room.area_m2,u_scope='annex_E_allocated_room_of_one_uniform_slab',
                mapping=s.hourly_resistance_mapping,mapping_basis=s.hourly_interface_basis,
                hourly_interior_r=hourly_rsi),
            reviewed_clause_scope=['ISO13370:2017 Annex E E.1–E.4 and last paragraph; Annex F F.1/F.2'],
            warnings=['Informativní alokace celé rovnoměrné desky při nulové vnitřní roční amplitudě; nezávislý roční referenční případ a úplné české volby nejsou ověřené.'],
            energyplus_used=False,can_issue=False,full_czech_penb_validated=False)
    error=max(abs(math.fsum(r['monthly'][n]['heat_flow_w'] for r in rooms.values())-whole['monthly'][n]['heat_flow_w']) for n in range(12))
    if error>1e-7:raise ArithmeticError('Rozdělení zeminy neuzavírá celkový měsíční tepelný tok.')
    return dict(method=c.method,whole_slab=whole,rooms=rooms,perimeter_rooms_area_m2=ae,central_rooms_area_m2=am,
        mean_perimeter_width_m=b,perimeter_steady_fraction=perimeter_share,maximum_monthly_flow_balance_error_w=error,
        whole_slab_characteristic_dimension_preserved=True,energyplus_used=False,can_issue=False,full_czech_penb_validated=False)


def calculate_room(c:AllocatedSlab):return calculate(c.allocation)['rooms'][c.zone_id]
