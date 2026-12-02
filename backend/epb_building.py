"""Simultaneous sensible RC balance with ONE physical wall per zone contact.

Original extension of the EPB/52016 nodal research kernel, not a reproduction
of EPB's annual partition-temperature iteration workaround. No EnergyPlus.
Partitions have two real surface nodes; their capacity is never duplicated.
The explicit previous-surface D.2 branch delegates to zone-local full element
copies with separate algorithm-state accounting in penb_surface_lag.
"""
import hashlib
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field, model_validator
from scipy.sparse import csc_matrix
from scipy.sparse.linalg import splu

from . import epb_ground, epb_research,penb_ground_allocation,penb_airflow,penb_ground_basement,penb_surface_iteration,penb_ground_hourly
from .penb_temperature_control import operator as control_operator, audit as control_audit
from .models import Model
from .penb_hourly import _nodes, Hour
from .penb_normative import Basis
from . import penb_pressure_airflow,penb_unconditioned
from . import penb_reference_ventilation
from . import penb_supply_air
from . import penb_passive_heat_recovery
from . import penb_active_ahu_models
from . import penb_duct_native
from . import penb_signed_room_heat
from . import penb_ground_property_package
from .penb_limits import MAX_THERMAL_ZONES
from . import penb_window_shutters
from . import penb_ground_numerical_domain
from . import penb_operative_bridge
from .penb_surface_relaxation import Control as SurfaceBoundaryIteration

VERSION = 'epb-shared-partitions-research-4'
IMPLEMENTATION_SHA256 = hashlib.sha256(b''.join((Path(__file__).parent/name).read_bytes() for name in
    ['epb_building.py','penb_zone_coupling.py','penb_capacity.py','penb_airflow.py','penb_pressure_airflow.py','penb_surface_iteration.py','penb_surface_lag.py','penb_surface_relaxation.py','penb_ground_basement.py','penb_ground_hourly.py','penb_ground_property_package.py','penb_ground_numerical_domain.py','penb_unconditioned.py','penb_reference_ventilation.py','penb_supply_air.py','penb_passive_heat_recovery.py','penb_active_ahu_models.py','penb_duct_native.py','penb_active_moisture_network.py','penb_active_central_ahu.py','penb_signed_room_heat.py','penb_ventilation_fans.py','penb_czech.py','penb_window_shutters.py','penb_operative_bridge.py','penb_boundary_intervention.py'])+epb_research.IMPLEMENTATION_SHA256.encode()).hexdigest()


def result_implementation(case):
    """Expected native result identity; no geometry/method acceptance claim."""
    if case.partition_coupling=='annex_d_previous_surface':
        from . import penb_surface_lag
        return penb_surface_lag.VERSION,hashlib.sha256(IMPLEMENTATION_SHA256.encode()+Path(penb_surface_lag.__file__).read_bytes()).hexdigest()
    return VERSION,IMPLEMENTATION_SHA256


class BuildingHour(Hour):
    heating_enabled: bool = True
    cooling_enabled: bool = True
    wind_speed_m_s: float | None = Field(default=None,ge=0,le=100)
    # A weighted sum of separately documented gain sources may change each
    # hour (e.g. people/equipment 40% convective, lighting 50%). None retains
    # the explicitly declared zone-wide fraction and all existing cases.
    internal_convective_fraction: float | None = Field(default=None,ge=0,le=1)
    # Balanced mechanical supply/extract, separate from unrecovered outdoor
    # airflow_m3_h. A nonzero flow requires an explicit recovery model.
    mechanical_airflow_m3_h: float = Field(default=0,ge=0,le=1e6)
    # Eligible physical ventilation subset of airflow_m3_h. This is neither
    # mechanical equipment nor infiltration, and never replaces physical q.
    reference_ventilation_airflow_m3_h: float = Field(default=0,ge=0,le=1e6)


class HeatRecovery(Model):
    source_basis: Basis
    sensible_efficiency: float = Field(ge=0,le=1)
    extract_temperature_basis: Literal['current_air','previous_hour_air']


class Surface(epb_research.Surface):
    boundary: Literal['outdoors','ground','adiabatic','prescribed','external_unconditioned']
    buffer_id: str | None = None
    ground_role: Literal['floor','wall'] | None = None
    monthly_boundary_c: list[float] | None = Field(default=None,min_length=12,max_length=12)
    boundary_basis: Basis | None = None

    @model_validator(mode='after')
    def boundary_values(self):
        if self.boundary!='outdoors' and (self.sky_view or self.solar_absorptance or self.window_solar_transmittance):
            raise ValueError('Nevnější hranice nesmí mít venkovní solární zisky ani oblohové vyzařování.')
        if self.boundary=='ground' and self.kind!='opaque':
            raise ValueError('Zemní pětiuzlový model vyžaduje neprůsvitnou konstrukci.')
        if self.boundary=='adiabatic' and self.hce_w_m2k+self.hre_w_m2k!=0:
            raise ValueError('Adiabatická hranice musí mít nulový vnější přestup.')
        if (self.boundary=='external_unconditioned') != (self.buffer_id is not None):
            raise ValueError('Hranice neupravovaného prostoru vyžaduje výslovný odkaz na samostatný model ztue.')
        if self.boundary in ['outdoors','prescribed','external_unconditioned'] and self.hce_w_m2k+self.hre_w_m2k<=0:
            raise ValueError('Chybí vnější přestup.')
        if self.boundary=='prescribed':
            if self.monthly_boundary_c is None or self.boundary_basis is None or any(not np.isfinite(t) or not -80<=t<=80 for t in self.monthly_boundary_c):
                raise ValueError('Předepsaná hranice vyžaduje 12 konečných teplot a jejich původ.')
        elif self.monthly_boundary_c is not None or self.boundary_basis is not None:
            raise ValueError('Měsíční teploty jsou vyhrazené pro předepsanou hranici.')
        return self


class Zone(epb_research.Zone):
    id: str = Field(min_length=1, max_length=100)
    surfaces: list[Surface] = Field(min_length=0, max_length=500)
    hours: list[BuildingHour] = Field(min_length=9504,max_length=9504)
    # An unconditioned buffer may have an explicitly neglected internal
    # air/furniture mass (e.g. an unoccupied attic), without inventing an area.
    indirectly_heated: bool = Field(default=False,exclude_if=lambda v:not v)
    unconditioned: bool = False
    floor_area_m2: float = Field(ge=0, le=1e6)
    air_furniture_capacity_j_m2k: float = Field(ge=0, le=1e7)
    pressure_infiltration: penb_pressure_airflow.ThermalEnvelope | None = None
    ventilation_heat_recovery: HeatRecovery | None = None
    reference_ventilation_recovery: penb_reference_ventilation.AnnualHeatingReferenceRecovery | None = None
    ventilation_supply_profile: penb_supply_air.PrescribedPassiveSupplyProfile | None = Field(default=None,
        exclude_if=lambda value:value is None)
    passive_balanced_heat_recovery: penb_passive_heat_recovery.BoundPassiveBalancedHeatRecovery | None = Field(default=None,
        exclude_if=lambda value:value is None)
    active_ground_airflow_seed: penb_active_ahu_models.GroundAirflowSeed | None = Field(default=None,
        exclude_if=lambda value:value is None)
    active_ahu_supply: penb_active_ahu_models.BoundActiveSupply | None = Field(default=None,
        exclude_if=lambda value:value is None)
    signed_room_system_heat: penb_signed_room_heat.Ports | None = Field(default=None,
        exclude_if=lambda value:value is None)

    ground: penb_ground_numerical_domain.Domain | penb_ground_basement.Basement | penb_ground_allocation.AllocatedSlab | epb_ground.ISOSlab | epb_ground.Slab | None = None
    ground_hourly_interface: penb_ground_hourly.Selection | None = Field(default=None,exclude_if=lambda value:value is None)
    ground_source_packages: list[penb_ground_property_package.Package] | None = Field(default=None,
        exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def ground_boundary(self):
        if isinstance(self.ground,penb_ground_numerical_domain.Domain):
            penb_ground_numerical_domain.validate_zone(self)
            return self
        if self.ground_hourly_interface is not None and not isinstance(self.ground,penb_ground_basement.Basement):
            raise ValueError('Explicit ground hourly interface requires a physical heated basement.')
        if not isinstance(self.ground,penb_ground_basement.Basement):return super().ground_boundary()
        c=self.ground;surfaces=[s for s in self.surfaces if s.boundary=='ground']
        if c.operation!='heated' or c.perimeter_bridge_w_mk:raise ValueError('Hodinový suterén nepřebírá souhrnnou nevytápěnou větev nebo samostatný obvodový most.')
        for role,target in [('floor',c.area_m2),('wall',c.exposed_perimeter_m*c.basement_depth_m)]:
            rows=[s for s in surfaces if s.ground_role==role]
            if abs(sum(s.area_m2 for s in rows)-target)>1e-7:raise ValueError('Plochy podlahy nebo stěn suterénu neodpovídají společnému fyzickému vymezení.')
            for surface in rows:
                r=c.floor_resistance_m2k_w if role=='floor' else c.wall_resistance_m2k_w
                rsi=penb_ground_basement.interior_resistance(c,role,hourly=True)
                if abs(surface.resistance_m2k_w-r)>1e-8 or abs(1/(surface.hci_w_m2k+surface.hri_w_m2k)-rsi)>1e-8:
                    raise ValueError('Odpor nebo vnitřní přestup suterénu nesouhlasí s konkrétní fyzickou konstrukcí.')
        if any(s.ground_role is None for s in surfaces):raise ValueError('Suterén musí rozlišit skutečnou podlahu a stěny.')
        if self.ground_hourly_interface is not None:
            penb_ground_hourly.build(c,self.surfaces,self.ground_hourly_interface,zone_id=self.id)
        return self

    @model_validator(mode='after')
    def shared_mass_only(self):
        penb_reference_ventilation.validate_zone(self)
        penb_supply_air.validate_zone(self)
        penb_passive_heat_recovery.validate_zone(self)
        penb_active_ahu_models.validate_zone(self)
        penb_signed_room_heat.validate_zone(self)
        if self.ventilation_heat_recovery is None and any(h.mechanical_airflow_m3_h for h in self.hours):
            raise ValueError('Mechanické větrání vyžaduje výslovný model teploty přiváděného vzduchu.')
        if self.ventilation_heat_recovery is not None and self.pressure_infiltration is not None:
            raise ValueError('Rekuperace a tlaková obálka vyžadují samostatně ověřenou společnou vazbu.')
        if self.pressure_infiltration is not None and any(h.wind_speed_m_s is None for h in self.hours):
            raise ValueError('Tlaková infiltrace vyžaduje každou hodinovou rychlost větru a doložený převod na lokalitu.')
        if self.unconditioned:
            if self.heating_capacity_w or self.cooling_capacity_w or any(h.heating_enabled or h.cooling_enabled for h in self.hours):
                raise ValueError('Nevytápěný a nechlazený prostor nemůže mít aktivní regulaci teploty.')
        elif not self.floor_area_m2 or not self.air_furniture_capacity_j_m2k:
            raise ValueError('Nulová podlahová plocha nebo kapacita je přípustná pouze pro výslovně neupravovaný prostor.')
        if any(s.boundary == 'internal_mass' for s in self.surfaces):
            raise ValueError('Společný řešič nepřebírá aproximaci PART stejné zóny; hmotu zadejte jako explicitní sdílenou příčku.')
        return self

    @model_validator(mode='after')
    def explicit_ground_source_package(self):
        if self.ground_source_packages is not None:
            if not self.ground_source_packages:
                raise ValueError('The explicit ground source route requires a nonempty package inventory.')
            roles={p.calculation_role for p in self.ground_source_packages}
            if len(roles)!=1:
                raise ValueError('One physical zone cannot consume different actual/reference ground roles simultaneously.')
            if any(port.role not in roles for port in penb_signed_room_heat.sources(self.signed_room_system_heat)):
                raise ValueError('Tepelný tok zóny musí mít stejnou roli jako podklady zeminy.')
            penb_ground_property_package.build_for_zone(self,calculation_role=next(iter(roles)))
        return self


class Partition(Model):
    id: str = Field(min_length=1, max_length=100)
    zone_a: str
    zone_b: str
    # "window" is the two-node, zero-capacity computational class, also for doors.
    kind: Literal['opaque','window'] = 'opaque'
    area_m2: float = Field(gt=0, le=1e6)
    resistance_m2k_w: float = Field(gt=0, le=200)
    capacity_j_m2k: float = Field(ge=0, le=1e7)
    # Node order a -> b. I places mass at b; E at a.
    mass_class: Literal['I','E','IE','D','M']
    hci_a_w_m2k: float = Field(gt=0, le=100)
    hri_a_w_m2k: float = Field(gt=0, le=100)
    hci_b_w_m2k: float = Field(gt=0, le=100)
    hri_b_w_m2k: float = Field(gt=0, le=100)
    source_basis: Basis

    @model_validator(mode='after')
    def opening_capacity(self):
        if self.kind=='window' and self.capacity_j_m2k!=0:
            raise ValueError('Dvouuzlová výplň příčky nemá tepelnou kapacitu podle ISO 52016-1, 6.5.7.4.')
        return self


class AirLink(Model):
    id: str = Field(min_length=1,max_length=100)
    zone_a: str
    zone_b: str
    flow_m3_h: float = Field(ge=0,le=1e6)
    air_capacity_wh_m3k: float = Field(gt=0,le=1)
    source_basis: Basis


class ThermalLink(Model):
    """One massless junction between zones, with no associated air transfer."""
    id: str = Field(min_length=1,max_length=100)
    zone_a: str
    zone_b: str
    conductance_w_k: float = Field(gt=0, le=1e7)
    source_basis: Basis


class Building(Model):
    name: str = Field(min_length=1, max_length=200)
    method: Literal['EPB-Center-3.00-coupled-research']
    scope: Literal['coupled_zones_shared_partitions']
    source_basis: Basis
    zones: list[Zone] = Field(min_length=1, max_length=MAX_THERMAL_ZONES)
    partitions: list[Partition] = Field(default_factory=list,max_length=300)
    internal_masses: list[Partition] = Field(default_factory=list,max_length=100)
    air_links: list[AirLink] = Field(default_factory=list,max_length=100)
    thermal_links: list[ThermalLink] = Field(default_factory=list,max_length=100)
    operative_bridge_links: list[penb_operative_bridge.Link] | None = Field(default=None,min_length=1,max_length=100,exclude_if=lambda value:value is None)
    external_unconditioned: list[penb_unconditioned.Buffer] = Field(default_factory=list,max_length=100)
    directed_airflow: penb_airflow.DirectedNetwork | None = None
    partition_coupling: Literal['simultaneous_research','uncoupled_iso52016','annex_d_iterated','annex_d_previous_surface'] = 'simultaneous_research'
    surface_boundary_iteration: SurfaceBoundaryIteration | None = Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def topology(self):
        penb_ground_numerical_domain.validate_building(self)
        if self.surface_boundary_iteration is not None and self.partition_coupling!='annex_d_previous_surface':
            raise ValueError('Řízení iterace sousedních povrchů patří pouze k lokální větvi D.2; jiná metoda je nesmí tiše ignorovat.')
        penb_reference_ventilation.validate_case(self)
        penb_supply_air.validate_case(self)
        penb_passive_heat_recovery.validate_case(self)
        penb_active_ahu_models.validate_case(self)
        if self.partition_coupling=='annex_d_previous_surface':
            from . import penb_surface_lag
            penb_surface_lag.validate_supported(self)
        ids = {z.id for z in self.zones}
        if self.operative_bridge_links is not None:
            penb_operative_bridge.validate_links(self.operative_bridge_links,ids,self.partition_coupling)
        if any(z.pressure_infiltration for z in self.zones) and (self.air_links or self.directed_airflow is not None):
            raise ValueError('Samostatná tlaková obálka nepřebírá tlakové přenosy mezi zónami; ty vyžadují společnou tlakovou síť.')
        if len(ids) != len(self.zones) or len({p.id for p in self.partitions}) != len(self.partitions):
            raise ValueError('ID zón a příček musí být jedinečná.')
        assemblies={}
        for z in self.zones:
            g=z.ground
            if isinstance(g,penb_ground_allocation.AllocatedSlab):
                if g.zone_id!=z.id:raise ValueError('Alokace zeminy patří jiné tepelné zóně.')
                assemblies.setdefault(g.assembly_id,[]).append(g)
        for group in assemblies.values():
            if {g.zone_id for g in group}!=set(group[0].allocation.rooms):raise ValueError('V propojené budově chybí některá místnost společné desky.')
            if any(g.allocation!=group[0].allocation for g in group[1:]):raise ValueError('Místnosti jedné desky mají rozporné společné vlastnosti; podlahové odpory se nesmějí průměrovat.')
        neighbours = {key:set() for key in ids}
        buffers={b.id:b for b in self.external_unconditioned}
        if len(buffers)!=len(self.external_unconditioned) or set(buffers)&ids:
            raise ValueError('Neupravované prostory mají jedinečná ID a nesmějí být současně kapacitními zónami.')
        for b in buffers.values():
            adjacent=set(b.zone_conductance_w_k)
            if adjacent-ids:raise ValueError('Neupravovaný prostor odkazuje na neznámou zónu.')
            for key in adjacent:neighbours[key].update(adjacent-{key})
        for z in self.zones:
            for s in z.surfaces:
                if s.buffer_id is not None and (s.buffer_id not in buffers or z.id not in buffers[s.buffer_id].zone_conductance_w_k):
                    raise ValueError('Povrch nepatří k deklarované vazbě neupravovaného prostoru.')
        for b in buffers.values():
            for key in b.zone_conductance_w_k:
                if not any(s.buffer_id==b.id for z in self.zones if z.id==key for s in z.surfaces) and key not in b.junction_conductance_w_k:
                    raise ValueError('Deklarovaná vazba na neupravovaný prostor nemá fyzický povrch ani tepelný most.')
        if self.directed_airflow is not None:
            if any(z.ventilation_heat_recovery is not None for z in self.zones):
                raise ValueError('Jednosměrná síť již obsahuje vnější přívod; samostatná rekuperace by jej mohla započítat podruhé.')
            self.directed_airflow.audit(ids)
            if self.partition_coupling=='uncoupled_iso52016':raise ValueError('Nepropojená metoda nepřipouští jednosměrné přenosy vzduchu.')
            if self.air_links:raise ValueError('Jednosměrná normová síť nepřebírá současně obousměrné promíchávání; nejdříve vyřešte zónování.')
            for link in self.directed_airflow.transfers:
                neighbours[link.source_zone].add(link.target_zone);neighbours[link.target_zone].add(link.source_zone)
        if len({p.id for p in [*self.partitions,*self.internal_masses,*self.air_links,*self.thermal_links]})!=len(self.partitions)+len(self.internal_masses)+len(self.air_links)+len(self.thermal_links):
            raise ValueError('ID fyzických vazeb musí být jedinečná.')
        for p in [*self.partitions,*self.air_links,*self.thermal_links]:
            if p.zone_a == p.zone_b or {p.zone_a,p.zone_b} - ids:
                raise ValueError('Příčka musí spojovat dvě různé existující zóny.')
            neighbours[p.zone_a].add(p.zone_b); neighbours[p.zone_b].add(p.zone_a)
        for link in self.operative_bridge_links or ():
            if link.zone_b is not None and link.incremental_conductance_w_k>0:
                neighbours[link.zone_a].add(link.zone_b); neighbours[link.zone_b].add(link.zone_a)
        if any(p.zone_a!=p.zone_b or p.zone_a not in ids for p in self.internal_masses):
            raise ValueError('Vnitřní hmota musí mít oba líce uvnitř jedné existující zóny.')
        seen = set(); pending = [self.zones[0].id]
        while pending:
            key = pending.pop()
            if key not in seen: seen.add(key); pending.extend(neighbours[key]-seen)
        if seen != ids and self.partition_coupling not in ['uncoupled_iso52016','annex_d_previous_surface']: raise ValueError('Síť zón není souvislá.')
        if self.partition_coupling=='uncoupled_iso52016' and self.air_links:
            raise ValueError('Nepropojená normová větev vyžaduje nejdříve sloučit prostory s obousměrným prouděním do jedné zóny podle D.2; jednosměrné proudění vyžaduje jinou metodu.')
        count = len(self.zones)+sum(2 if p.kind=='window' else 5 for p in [*self.partitions,*self.internal_masses])+sum(2 if s.kind=='window' else 5 for z in self.zones for s in z.surfaces)
        if count > 2500: raise ValueError('Výzkumný společný řešič podporuje nejvýše 2500 uzlů.')
        first = self.zones[0]
        climate = [(h.month,h.hour_ending,h.temperature_c) for h in first.hours]
        planes = {}
        for z in self.zones:
            if [(h.month,h.hour_ending,h.temperature_c) for h in z.hours] != climate:
                raise ValueError('Zóny musí mít shodné počasí a časovou osu.')
            for name in {s.solar_plane for s in z.surfaces if s.boundary=='outdoors'}:
                series = [h.irradiation_w_m2[name] for h in z.hours]
                if name in planes and planes[name] != series:
                    raise ValueError('Shodná solární rovina musí mít shodné ozáření ve všech zónách.')
                planes[name] = series
            hr = {s.hri_w_m2k for s in z.surfaces}
            for p in [*self.partitions,*self.internal_masses]:
                if p.zone_a==z.id: hr.add(p.hri_a_w_m2k)
                if p.zone_b==z.id: hr.add(p.hri_b_w_m2k)
            if len(hr)!=1: raise ValueError('Každá zóna vyžaduje společné hri všech svých povrchů.')
        return self

    @model_validator(mode='after')
    def explicit_ground_matrix_route(self):
        if any(z.ground_source_packages is not None for z in self.zones):
            source_zones=[z for z in self.zones if z.ground_source_packages is not None]
            old_package=any(not isinstance(z.ground,penb_ground_numerical_domain.Domain) for z in source_zones)
            if self.partition_coupling=='uncoupled_iso52016' and self.partitions and old_package:
                raise ValueError('Source ground packages currently require the direct physical matrix without a delegated previous-surface or partition-cut transform.')
        return self


def thermostat(free, response_h, response_c, lower, upper, heat_capacity, cool_capacity):
    """Active-set solution of coupled, bounded independent thermostats.

    No zone is overheated to satisfy another zone's unavailable capacity.
    Modes: free, heating/cooling setpoint, heating/cooling capacity. A failure
    to solve the complementarity conditions aborts; there is no guessed result.
    """
    count=len(free); modes=np.zeros(count,dtype=int); visited=set()
    for _ in range(100*count):
        signature=tuple(modes)
        if signature in visited: raise ArithmeticError('Regulace zón nekonvergovala; opakovaný aktivní stav.')
        visited.add(signature)
        response=np.column_stack([response_h[:,i] if modes[i]>0 else response_c[:,i] for i in range(count)])
        power=np.zeros(count)
        power[modes==2]=heat_capacity[modes==2]; power[modes==-2]=-cool_capacity[modes==-2]
        active=np.flatnonzero(abs(modes)==1)
        if len(active):
            target=np.where(modes[active]>0,lower[active],upper[active])
            power[active]=np.linalg.solve(response[np.ix_(active,active)],target-free[active]-(response@power)[active])
        temperature=free+response@power
        changed=False
        for i,mode in enumerate(modes):
            new=mode
            if mode==1 and power[i]<-1e-7: new=0
            elif mode==1 and power[i]>heat_capacity[i]+1e-7: new=2
            elif mode==-1 and power[i]>1e-7: new=0
            elif mode==-1 and power[i]<-cool_capacity[i]-1e-7: new=-2
            elif mode==0 and temperature[i]<lower[i]-1e-8 and heat_capacity[i]>0: new=1
            elif mode==0 and temperature[i]>upper[i]+1e-8 and cool_capacity[i]>0: new=-1
            elif mode==2 and temperature[i]>lower[i]+1e-8: new=0
            elif mode==-2 and temperature[i]<upper[i]-1e-8: new=0
            if new!=mode:
                modes[i]=new; changed=True; break
        if not changed:
            return power,temperature,len(visited)
    raise ArithmeticError('Regulace zón překročila limit aktivních stavů.')


def calculate(case:Building, *, include_hourly=False, boundary_conduction_surface_ids=(),
              exterior_conduction_cuts=None, exterior_bridge_cuts=None,
              buffer_connection_cuts=None, trace_boundary_temperatures=False, pressure_infiltration_heat_cuts=None,
              active_outdoor_air_heat_cuts=None):
    if case.operative_bridge_links is not None:
        penb_operative_bridge.validate_links(case.operative_bridge_links,{z.id for z in case.zones},case.partition_coupling)
    penb_reference_ventilation.validate_case(case)
    penb_supply_air.validate_case(case)
    penb_passive_heat_recovery.validate_case(case)
    penb_active_ahu_models.validate_case(case)
    trace = {surface_id: [] for surface_id in boundary_conduction_surface_ids}
    temperature_trace = {surface_id: [] for surface_id in trace} if trace_boundary_temperatures else {}
    if trace:
        actual_ids = [surface.id for zone in case.zones for surface in zone.surfaces]
        if len(trace)!=len(boundary_conduction_surface_ids) or any(actual_ids.count(surface_id)!=1 for surface_id in trace):
            raise ValueError('Hodinový odečet vyžaduje jedinečná ID skutečných povrchů.')
    from . import penb_boundary_intervention
    if case.partition_coupling=='annex_d_previous_surface':
        from . import penb_surface_lag
        return penb_surface_lag.calculate(case,include_hourly=include_hourly,boundary_conduction_trace=trace,
            exterior_conduction_cuts=exterior_conduction_cuts, exterior_bridge_cuts=exterior_bridge_cuts,
            buffer_connection_cuts=buffer_connection_cuts,boundary_temperature_trace=temperature_trace,
            pressure_infiltration_heat_cuts=pressure_infiltration_heat_cuts,
            active_outdoor_air_heat_cuts=active_outdoor_air_heat_cuts)
    cuts, zone_bridge_masks, operative_bridge_masks, buffer_masks, pressure_masks, cut_sha = penb_boundary_intervention.validate(
        case, exterior_conduction_cuts, exterior_bridge_cuts, buffer_connection_cuts, pressure_infiltration_heat_cuts,
        active_outdoor_air_heat_cuts)
    active_air_by_zone=penb_boundary_intervention.active_air_by_zone(
        penb_boundary_intervention.active_air_cuts(case,active_outdoor_air_heat_cuts))
    from . import penb_zone_coupling,penb_capacity
    original_sha=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    capacity_audit=penb_capacity.inventory(case)
    case,coupling_audit=penb_zone_coupling.prepare(case)
    zones=case.zones; nz=len(zones); zone_index={z.id:i for i,z in enumerate(zones)}
    # Faces are (zone, node, area, hci, hri). Shared nodes belong to one wall.
    faces=[[] for z in zones]; elements=[]; outside=[]; partitions=[]; count=nz; grounds={}
    for zi,z in enumerate(zones):
        source_package=(penb_ground_property_package.build_for_zone(z,
            calculation_role=z.ground_source_packages[0].calculation_role)
            if z.ground_source_packages is not None else None)
        ground=(penb_ground_numerical_domain.calculate(z) if isinstance(z.ground,penb_ground_numerical_domain.Domain) else
            penb_ground_basement.calculate(z.ground) if isinstance(z.ground,penb_ground_basement.Basement) else epb_ground.calculate(z.ground) if z.ground else None)
        alternative=(penb_ground_hourly.build(z.ground,z.surfaces,z.ground_hourly_interface,zone_id=z.id)
            if z.ground_hourly_interface is not None else None)
        if ground:
            grounds[z.id]=ground
            if source_package is not None:
                grounds[z.id]['source_property_package_audit']=source_package['audit']
            if isinstance(z.ground,penb_ground_basement.Basement):
                # Report exactly the physical networks consumed below. This
                # audit never selects an alternative resistance interpretation.
                grounds[z.id]['hourly_elements']=({face_id:value for face_id,value in source_package['elements'].items()} if source_package is not None else {role:(alternative['elements'][role] if alternative is not None else penb_ground_basement.element(z.ground,role))
                    for role in sorted({s.ground_role for s in z.surfaces if s.boundary=='ground'})}
                )
                if alternative is not None:grounds[z.id]['hourly_interface_audit']=alternative['audit']
        for s in z.surfaces:
            element_ground=(source_package['elements'][s.id] if source_package is not None and s.boundary=='ground' else ((alternative['elements'][s.ground_role] if alternative is not None else penb_ground_basement.element(z.ground,s.ground_role)) if s.boundary=='ground' and isinstance(z.ground,penb_ground_basement.Basement) else ground))
            if s.boundary=='ground':
                r=element_ground['nodal_floor_resistance_m2k_w']; rg=element_ground['half_metre_ground_resistance_m2k_w']
                weights=dict(I=[0,0,1],E=[1,0,0],IE=[.5,0,.5],D=[.25,.5,.25],M=[0,1,0])[s.mass_class]
                kappa=np.r_[0.,element_ground['half_metre_ground_capacity_j_m2k'],np.array(weights)*s.capacity_j_m2k]
                conduct=np.array([2/rg,1/(r/4+rg/2),2/r,4/r]); coefficient=1/element_ground['virtual_layer_resistance_m2k_w']
            else:
                kappa,conduct=_nodes(s); coefficient=s.hce_w_m2k+s.hre_w_m2k
            start=count; count+=len(kappa); end=count-1
            elements.append((start,end,s.area_m2,kappa,conduct))
            faces[zi].append((end,s.area_m2,s.hci_w_m2k,s.hri_w_m2k))
            outside.append((zi,s,start,coefficient,element_ground if s.boundary=='ground' else None))
    for p in [*case.partitions,*case.internal_masses]:
        # _nodes uses only kind, mass_class, R and capacity; no film resistance.
        class Wall:
            kind=p.kind; mass_class=p.mass_class
            resistance_m2k_w=p.resistance_m2k_w; capacity_j_m2k=p.capacity_j_m2k
        kappa,conduct=_nodes(Wall)
        start=count; count+=len(kappa); end=count-1
        elements.append((start,end,p.area_m2,kappa,conduct))
        a,b=zone_index[p.zone_a],zone_index[p.zone_b]
        faces[a].append((start,p.area_m2,p.hci_a_w_m2k,p.hri_a_w_m2k))
        faces[b].append((end,p.area_m2,p.hci_b_w_m2k,p.hri_b_w_m2k))
        partitions.append((p,a,b,start,end))
    owners=np.full(count,-1,dtype=int);owners[:nz]=np.arange(nz);partition_interiors=[]
    for zi,s,start,h,ground in outside:owners[start:start+(2 if s.kind=='window' else 5)]=zi
    for p,a,b,start,end in partitions:
        owners[start]=a;owners[end]=b
        if a==b:owners[start:end+1]=a
        else:partition_interiors.extend(range(start+1,end))
    capacity=np.zeros(count); base=np.zeros((count,count))
    for i,z in enumerate(zones): capacity[i]=z.floor_area_m2*z.air_furniture_capacity_j_m2k
    for start,end,area,kappa,conduct in elements:
        capacity[start:end+1]=area*kappa
        for j,g in enumerate(area*conduct):
            a,b=start+j,start+j+1
            base[a,a]+=g; base[b,b]+=g; base[a,b]-=g; base[b,a]-=g
    operative=np.zeros((nz,count)); radiant=np.zeros((nz,count))
    for i,fs in enumerate(faces):
        area=sum(f[1] for f in fs)
        if area<=0: raise ValueError('Zóna nemá žádný vnitřní povrch.')
        for node,a,hc,hr in fs:
            base[i,i]+=a*hc; base[i,node]-=a*hc
            base[node,i]-=a*hc; base[node,node]+=a*(hc+hr)
            for other,b,_,_ in fs: base[node,other]-=a*hr*b/area
            radiant[i,node]=a/area
        operative[i]=.5*radiant[i]; operative[i,i]=.5
        base[i,i]+=zones[i].thermal_bridges_w_k
    control=np.array([control_operator(operative[i],z.temperature_control,i) for i,z in enumerate(zones)])
    for zi,s,start,h,ground in outside: base[start,start]+=s.area_m2*h
    for link in case.air_links:
        a,b=zone_index[link.zone_a],zone_index[link.zone_b]; g=link.flow_m3_h*link.air_capacity_wh_m3k
        base[a,a]+=g; base[b,b]+=g; base[a,b]-=g; base[b,a]-=g
    for link in case.thermal_links:
        a,b=zone_index[link.zone_a],zone_index[link.zone_b];g=link.conductance_w_k
        base[a,a]+=g;base[b,b]+=g;base[a,b]-=g;base[b,a]-=g
    shutter_bindings=[(s,start,start+1) for zi,s,start,h,g in outside if s.thermal_shutter is not None]
    bridge_operator=None
    if case.operative_bridge_links:
        closed_window_changes=[(start,end,-s.area_m2/s.resistance_m2k_w
            +s.area_m2/(s.resistance_m2k_w+s.thermal_shutter.additional_resistance_m2k_w))
            for s,start,end in shutter_bindings if any(s.thermal_shutter.closed_hours)]
        bridge_operator=penb_operative_bridge.assemble(base,operative,zone_index,
            case.operative_bridge_links,closed_window_changes)
        bridge_kwh=np.zeros(len(case.operative_bridge_links))
    signed_conduction = any(z.thermal_bridges_w_k < 0 for z in zones) or any(
        link.incremental_conductance_w_k < 0 for link in case.operative_bridge_links or ())
    passive_base = base.copy() if cut_sha is not None and signed_conduction else None
    verified_cut_matrices = set()
    directed=case.directed_airflow
    airflow_audit=directed.audit(zone_index) if directed is not None else None
    if directed is not None:
        for link in directed.transfers:
            a,b=zone_index[link.source_zone],zone_index[link.target_zone]
            g=link.flow_m3_h*directed.air_capacity_wh_m3k
            base[a,a]+=g; base[b,a]-=g
        for z,flow in directed.outdoor_exhaust_m3_h.items():
            base[zone_index[z],zone_index[z]]+=flow*directed.air_capacity_wh_m3k
    for b in case.external_unconditioned:
        for key,g in b.junction_conductance_w_k.items():
            index=zone_index[key];base[index,index]+=g
            if passive_base is not None:passive_base[index,index]+=g
    dt=capacity/3600; base[np.diag_indices(count)]+=dt
    def gains(field,overrides=None):
        result=np.zeros((count,nz))
        for i,z in enumerate(zones):
            fraction=getattr(z,field) if overrides is None or overrides[i] is None else overrides[i]
            result[i,i]=fraction
            result[:,i]+=(1-fraction)*radiant[i]
        return result
    gint=gains('internal_convective_fraction'); gsol=gains('solar_convective_fraction')
    gh=gains('heating_convective_fraction'); gc=gains('cooling_convective_fraction')
    heat=np.array([z.heating_capacity_w for z in zones]); cool=np.array([z.cooling_capacity_w for z in zones])
    # Explicit initial air temperatures. A shared wall starts at the arithmetic
    # mean of its two explicit zone initial temperatures; December is warm-up.
    old=np.zeros(count)
    for i,z in enumerate(zones): old[i]=z.initial_temperature_c
    for zi,s,start,h,ground in outside:
        size=2 if s.kind=='window' else 5; old[start:start+size]=zones[zi].initial_temperature_c
    for p,a,b,start,end in partitions: old[start:end+1]=(old[a]+old[b])/2
    previous=None; hourly=[]; partition_rows=[]
    previous_shutter=None
    monthly=[dict(month=m,heating_need_kwh=0.,cooling_need_kwh=0.) for m in range(1,13)]
    per_zone=[dict(id=z.id,name=z.name,annual_heating_need_kwh=0.,annual_cooling_need_kwh=0.,
        unmet_heating_hours=0,unmet_cooling_hours=0,maximum_heating_shortfall_k=0.,maximum_cooling_excess_k=0.,
        monthly=[dict(month=m,heating_need_kwh=0.,cooling_need_kwh=0.) for m in range(1,13)]) for z in zones]
    balance={k:0. for k in ['heating_kwh','cooling_kwh','internal_gains_kwh','transmitted_solar_kwh','external_boundary_net_kwh','storage_change_kwh']}
    # Signed physical contributions are retained separately; a net annual flux
    # is not a normative "utilized heating gain" or a cooling-season balance.
    flow_keys=['ventilation_net_kwh','thermal_bridges_net_kwh','surface_conduction_net_kwh','absorbed_solar_kwh','longwave_sky_net_kwh']
    if any(z.signed_room_system_heat is not None for z in zones):flow_keys.append('signed_room_system_heat_net_kwh')
    flow_months=[dict(month=m,**{k:0. for k in flow_keys}) for m in range(1,13)]
    surface_flows={(zi,s.id):dict(zone_id=zones[zi].id,surface_id=s.id,boundary=s.boundary,
        conduction_net_kwh=0.,absorbed_solar_kwh=0.,longwave_sky_net_kwh=0.,net_kwh=0.) for zi,s,_,_,_ in outside}
    report_keys=['transmission_loss_kwh','ventilation_loss_kwh','thermal_bridges_loss_kwh','internal_gains_kwh','solar_gains_kwh',
        'air_furniture_storage_kwh','heating_kwh','cooling_kwh']
    zone_reports={z.id:[dict(month=m,hours=0,air_sum_c=0.,operative_sum_c=0.,outdoor_sum_c=0.,global_horizontal_sum_w_m2=0.,global_horizontal_available=True,
        **{k:0. for k in report_keys},modes={mode:dict(hours=0,**{k:0. for k in report_keys}) for mode in ['heating','cooling','free']}) for m in range(1,13)] for z in zones}
    max_zone_report_balance=0.
    max_matrix=0.; max_balance=0.; max_partition=0.; max_iterations=0
    pressure_solvers={i:penb_pressure_airflow.solver(z.pressure_infiltration.envelope) for i,z in enumerate(zones) if z.pressure_infiltration is not None}
    pressure_audit=dict(thermal_feedback_integrated=bool(pressure_solvers),maximum_temperature_iteration_error_k=0.,
        maximum_flow_heat_iteration_error_w=0.,maximum_mass_balance_error_kg_h=0.,maximum_iterations=0,
        source_basis={zones[i].id:zones[i].pressure_infiltration.model_dump(mode='json') for i in pressure_solvers},
        full_normative_validation=False)
    if any(penb_duct_native.selected(z) for z in zones):
        pressure_audit['known_duct_airflow']=penb_duct_native.audit(zones)
    if pressure_masks:
        pressure_audit['thermal_intervention']=penb_boundary_intervention.pressure_cut_audit(pressure_masks)
    buffer_audit={b.id:dict(model=b.model_dump(mode='json'),maximum_algebraic_balance_error_w=0.,limited_hours=0,annual_limiting_reduction_kwh=0.) for b in case.external_unconditioned}
    original_ventilation=[z for z in zones if z.active_ground_airflow_seed is None]
    recovery_audit={z.id:dict(model=z.ventilation_heat_recovery.model_dump(mode='json'),
        recovered_heat_kwh=0.,mechanical_net_heat_kwh=0.,operating_hours=0,
        full_normative_validation=False) for z in original_ventilation if z.ventilation_heat_recovery is not None}
    reference_recovery_audit=penb_reference_ventilation.audit_rows(original_ventilation)
    supply_audit=penb_supply_air.audit_rows(original_ventilation)
    passive_audit=penb_passive_heat_recovery.audit_rows(original_ventilation)
    active_ahu_audit=penb_active_ahu_models.audit_rows(zones)
    signed_room_heat_audit=penb_signed_room_heat.audit(zones)
    cut_nodes=[(start,s.area_m2*h,cuts[s.id]) for zi,s,start,h,ground in outside if s.id in cuts]
    cut_nodes.extend((zone_index[key],g,buffer_masks[b.id][key])
        for b in case.external_unconditioned for key,g in b.junction_conductance_w_k.items()
        if key in buffer_masks.get(b.id,{}))
    zone_bridge_nodes=[(i,z.thermal_bridges_w_k,zone_bridge_masks[z.id])
        for i,z in enumerate(zones) if z.id in zone_bridge_masks]
    operative_bridge_rows=[(index,operative_bridge_masks[link.id])
        for index,link in enumerate(case.operative_bridge_links or ()) if link.id in operative_bridge_masks]
    previous_cuts=()
    previous_bridge_cuts=()
    for n in range(9504):
        hs=[z.hours[n] for z in zones]
        cut_hour=(n-744)%8760
        pressure_cuts={zone_index[zid]:zid for zid,mask in pressure_masks.items() if mask[cut_hour]}
        current_cuts=tuple((node,conductance) for node,conductance,mask in cut_nodes if mask[cut_hour])
        current_zone_cuts=tuple((node,g) for node,g,mask in zone_bridge_nodes if mask[cut_hour])
        current_cuts+=current_zone_cuts
        current_bridge_cuts=tuple(index for index,mask in operative_bridge_rows if mask[cut_hour])
        if current_bridge_cuts:
            indices=list(current_bridge_cuts)
            cut_weights=bridge_operator.weights[indices]
            cut_conductance=bridge_operator.conductance[indices]
        zone_bridge_conductance=[z.thermal_bridges_w_k for z in zones]
        for node,_ in current_zone_cuts:zone_bridge_conductance[node]=0.
        background=np.array([penb_active_ahu_models.background_airflow(z,h,n)*z.air_capacity_wh_m3k for h,z in zip(hs,zones)])
        if any(z.active_ahu_supply is not None and z.active_ahu_supply.recirculated_flow_m3_h is not None for z in zones):
            background+=np.array([penb_active_ahu_models.recirculation_conductance(z,n) if z.active_ahu_supply is not None and z.active_ahu_supply.recirculated_flow_m3_h is not None else 0. for z in zones])
        unit_heat_feedback=np.array([penb_active_ahu_models.convective_feedback_conductance(z,n)for z in zones])
        recovery_forcing=np.zeros(nz)
        supply_forcing=np.array([penb_supply_air.forcing(z,h,n) if z.active_ground_airflow_seed is None else 0. for z,h in zip(zones,hs)])
        if active_ahu_audit:
            supply_forcing+=np.array([penb_active_ahu_models.forcing(z,h,n) for z,h in zip(zones,hs)])
        for zid,air_cuts in active_air_by_zone.items():
            i=zone_index[zid]
            removed,forcing=penb_boundary_intervention.active_air_removed(zones[i],hs[i],cut_hour,air_cuts)
            background[i]-=removed
            supply_forcing[i]-=forcing
        mechanical_conductance=np.zeros(nz)
        for i,(z,h) in enumerate(zip(zones,hs)):
            if z.active_ground_airflow_seed is not None:
                continue
            reduction,forcing=penb_reference_ventilation.adjustment(z,h,old[i])
            background[i]-=reduction
            recovery_forcing[i]+=forcing
            if z.passive_balanced_heat_recovery is not None:
                reduction,forcing=penb_passive_heat_recovery.coefficients(z,h,n)
                background[i]-=reduction
                recovery_forcing[i]+=forcing
            model=z.ventilation_heat_recovery
            if model is None:continue
            conductance=h.mechanical_airflow_m3_h*z.air_capacity_wh_m3k
            mechanical_conductance[i]=conductance
            if model.extract_temperature_basis=='current_air':
                background[i]+=conductance*(1-model.sensible_efficiency)
            else:
                background[i]+=conductance
                recovery_forcing[i]+=conductance*model.sensible_efficiency*(old[i]-h.temperature_c)
        internal=np.array([h.internal_gains_w for h in hs])
        hourly_internal_fractions=[h.internal_convective_fraction for h in hs]
        hour_gint=gains('internal_convective_fraction',hourly_internal_fractions) if any(f is not None for f in hourly_internal_fractions) else gint
        solar=np.array([sum(s.area_m2*s.window_solar_transmittance*h.irradiation_w_m2[s.solar_plane]
            for s in z.surfaces if s.boundary=='outdoors') for z,h in zip(zones,hs)])
        rhs_base=dt*old+hour_gint@internal+gsol@solar
        if bridge_operator is not None:
            rhs_base+=bridge_operator.outdoor_forcing_per_k*hs[0].temperature_c
        if current_bridge_cuts:
            rhs_base-=(cut_conductance @ cut_weights)*hs[0].temperature_c
        system_heat_rhs=None
        if signed_room_heat_audit:
            cv,rv=np.array([penb_signed_room_heat.hour(z,n) for z in zones]).T
            system_heat_rhs=gains('internal_convective_fraction',[0.]*nz)@rv
            system_heat_rhs[:nz]+=cv
            rhs_base+=system_heat_rhs
        rhs_base[:nz]+=recovery_forcing+supply_forcing
        for i,g in enumerate(zone_bridge_conductance): rhs_base[i]+=g*hs[i].temperature_c
        if directed is not None:
            for z,flow in directed.outdoor_supply_m3_h.items():
                i=zone_index[z];rhs_base[i]+=flow*directed.air_capacity_wh_m3k*hs[i].temperature_c
        previous_operative=operative@old
        buffer_rows={b.id:penb_boundary_intervention.buffer_step(b,hs[0].month,n,hs[0].temperature_c,
            {key:float(previous_operative[zone_index[key]]) for key in b.zone_conductance_w_k},buffer_masks.get(b.id,{}))
            for b in case.external_unconditioned}
        for b in case.external_unconditioned:
            row=buffer_rows[b.id];audit=buffer_audit[b.id]
            audit['maximum_algebraic_balance_error_w']=max(audit['maximum_algebraic_balance_error_w'],row['unlimited_algebraic_balance_error_w'])
            if n>=744:
                audit['limited_hours']+=int(row['limiting_reduction_w']>1e-9)
                audit['annual_limiting_reduction_kwh']+=row['limiting_reduction_w']/1000
            for key,g in b.junction_conductance_w_k.items():
                if key not in row.get('disconnected_zones',()):rhs_base[zone_index[key]]+=g*row['temperature_c']
        boundaries=[]
        for zi,s,start,h,ground in outside:
            if ground is not None:
                temperature=penb_ground_property_package.virtual_boundary_temperature(ground,
                    month=hs[zi].month,hour_of_year=cut_hour)
            else:
                temperature=(s.monthly_boundary_c[hs[zi].month-1] if s.boundary=='prescribed'
                    else buffer_rows[s.buffer_id]['temperature_c'] if s.buffer_id is not None else hs[zi].temperature_c)
            extra=0. if s.boundary!='outdoors' else -s.sky_view*s.hre_w_m2k*zones[zi].sky_temperature_difference_k+s.solar_absorptance*hs[zi].irradiation_w_m2[s.solar_plane]
            coefficient=0. if s.id in cuts and cuts[s.id][cut_hour] else h
            rhs_base[start]+=s.area_m2*(coefficient*temperature+extra); boundaries.append((temperature,extra,coefficient))
        lower=np.array([h.heating_setpoint_c for h in hs]); upper=np.array([h.cooling_setpoint_c for h in hs])
        available_h=heat*np.array([h.heating_enabled for h in hs]); available_c=cool*np.array([h.cooling_enabled for h in hs])
        def pressure_rows(air):
            if any(penb_duct_native.selected(zones[i]) for i in pressure_solvers):
                return {i:penb_duct_native.solve_hour(zones[i],hs[i],n,air[i],solve) for i,solve in pressure_solvers.items()}
            return {i:solve(penb_pressure_airflow.Hour(outdoor_c=hs[i].temperature_c,indoor_c=float(air[i]),
                site_wind_m_s=hs[i].wind_speed_m_s*zones[i].pressure_infiltration.wind_speed_multiplier,
                other_supply_reference_m3_h=0,other_extract_reference_m3_h=0)) for i,solve in pressure_solvers.items()}
        guess=old[:nz].copy();previous_pressure_residual=None
        for pressure_iteration in range(100 if pressure_solvers else 1):
            pressure=pressure_rows(guess)
            hve=background.copy()
            for i,row in pressure.items():
                if i not in pressure_cuts:hve[i]+=row['infiltration_heat_transfer_w_k']
            shutter_changes=penb_window_shutters.matrix_deltas(shutter_bindings,n)
            effective_hve=hve+unit_heat_feedback
            if previous is None or not np.array_equal(previous,effective_hve) or shutter_changes!=previous_shutter or current_cuts!=previous_cuts or current_bridge_cuts!=previous_bridge_cuts:
                matrix=base.copy(); matrix[np.arange(nz),np.arange(nz)]+=effective_hve
                penb_window_shutters.apply(matrix,shutter_changes)
                for node,conductance in current_cuts:matrix[node,node]-=conductance
                bridge_delta=cut_weights.T @ (cut_conductance[:,None]*cut_weights) if current_bridge_cuts else None
                if bridge_delta is not None:matrix-=bridge_delta
                if passive_base is not None and (current_cuts or current_bridge_cuts):
                    key=(current_cuts,current_bridge_cuts,tuple(shutter_changes))
                    if key not in verified_cut_matrices:
                        passive=passive_base.copy()
                        penb_window_shutters.apply(passive,shutter_changes)
                        for node,conductance in current_cuts:passive[node,node]-=conductance
                        if bridge_delta is not None:passive-=bridge_delta
                        penb_boundary_intervention.require_passive(passive)
                        verified_cut_matrices.add(key)
                matrix=csc_matrix(matrix);factor=splu(matrix)
                response_h=factor.solve(gh); response_c=factor.solve(gc)
                oh=control@response_h; oc=control@response_c
                previous=effective_hve
                previous_shutter=shutter_changes
                previous_cuts=current_cuts
                previous_bridge_cuts=current_bridge_cuts
                if case.partition_coupling=='annex_d_iterated':surface_operator=penb_surface_iteration.prepare(matrix,owners,partition_interiors,control,gh,gc)
            rhs=rhs_base.copy()
            for i,h in enumerate(hs):rhs[i]+=hve[i]*h.temperature_c
            free=factor.solve(rhs)
            if case.partition_coupling=='annex_d_iterated':
                actual,power,iterations,_=penb_surface_iteration.solve(surface_operator,rhs,old,lower,upper,available_h,available_c)
                controlled_temperature=control@actual
            else:
                power,controlled_temperature,iterations=thermostat(control@free,oh,oc,lower,upper,available_h,available_c)
                actual=free+response_h@np.maximum(power,0)+response_c@np.minimum(power,0)
            if not pressure_solvers:break
            updated=pressure_rows(actual[:nz])
            temp_error=max(abs(float(actual[i])-float(guess[i])) for i in pressure_solvers)
            flow_error=max(abs(updated[i]['infiltration_heat_transfer_w_k']-pressure[i]['infiltration_heat_transfer_w_k'])*abs(hs[i].temperature_c-actual[i]) for i in pressure_solvers)
            if temp_error<1e-7 and flow_error<1e-6:
                pressure_audit['maximum_temperature_iteration_error_k']=max(pressure_audit['maximum_temperature_iteration_error_k'],temp_error)
                pressure_audit['maximum_flow_heat_iteration_error_w']=max(pressure_audit['maximum_flow_heat_iteration_error_w'],float(flow_error))
                pressure_audit['maximum_mass_balance_error_kg_h']=max(pressure_audit['maximum_mass_balance_error_kg_h'],max(r['mass_balance_error_kg_h'] for r in updated.values()))
                pressure_audit['maximum_iterations']=max(pressure_audit['maximum_iterations'],pressure_iteration+1)
                if n>=744:
                    for i,zid in pressure_cuts.items():
                        penb_boundary_intervention.record_pressure_cut(pressure_audit['thermal_intervention'][zid],updated[i])
                break
            # Full Picard steps converge rapidly for the usual weak coupling;
            # damp only a slowly decaying alternating residual. The acceptance
            # residual is unchanged and no physical flow/temperature is clipped.
            delta=actual[:nz]-guess
            relaxation=.5 if previous_pressure_residual is not None and float(delta@previous_pressure_residual)<0 and float(np.max(abs(delta)))>.5*float(np.max(abs(previous_pressure_residual))) else 1.
            guess=guess+relaxation*delta
            previous_pressure_residual=delta
        else:raise ArithmeticError(f'Tlaková a tepelná bilance nekonvergovala v hodině {n+1}; výsledek se nesmí přijmout.')
        max_iterations=max(max_iterations,iterations)
        passive_steps={z.id:penb_passive_heat_recovery.step(z,hs[i],n,float(actual[i]))
            for i,z in enumerate(zones) if z.id in passive_audit}
        gains_hvac=gh@np.maximum(power,0)+gc@np.minimum(power,0)
        residual=float(np.max(np.abs(matrix@actual-rhs-gains_hvac)))
        external=sum((hve[i]+g)*(hs[i].temperature_c-actual[i])+recovery_forcing[i]+supply_forcing[i]-unit_heat_feedback[i]*actual[i] for i,g in enumerate(zone_bridge_conductance))
        directed_external=0.
        if directed is not None:
            directed_external=sum(directed.air_capacity_wh_m3k*(directed.outdoor_supply_m3_h[z.id]*hs[i].temperature_c-directed.outdoor_exhaust_m3_h[z.id]*actual[i]) for i,z in enumerate(zones))
            external+=directed_external
        for (zi,s,start,_,ground),(t,extra,h) in zip(outside,boundaries): external+=s.area_m2*(h*(t-actual[start])+extra)
        buffer_junction_flux=sum(g*(buffer_rows[b.id]['temperature_c']-actual[zone_index[key]])
            for b in case.external_unconditioned for key,g in b.junction_conductance_w_k.items()
            if key not in buffer_rows[b.id].get('disconnected_zones',()))
        external+=buffer_junction_flux
        bridge_exterior_loss=0.
        if bridge_operator is not None:
            bridge_flow=bridge_operator.flows(actual,hs[0].temperature_c)
            if current_bridge_cuts:bridge_flow[indices]=0.
            bridge_internal,bridge_exterior=bridge_operator.zone_losses(bridge_flow,nz)
            bridge_exterior_loss=float(bridge_exterior.sum())
            external-=bridge_exterior_loss
        if system_heat_rhs is not None:external+=float(cv.sum()+rv.sum())
        storage=float(capacity@(actual-old))/3600
        error=abs(storage-external-internal.sum()-solar.sum()-power.sum())
        max_matrix=max(max_matrix,residual); max_balance=max(max_balance,error)
        temperature=(operative@actual if any(z.temperature_control is not None and z.temperature_control.kind=='air' for z in zones) else controlled_temperature)
        radiation=radiant@actual
        face_gains=hour_gint@internal+gsol@solar+gains_hvac
        if system_heat_rhs is not None:face_gains+=system_heat_rhs
        if bridge_operator is not None:
            # Surface shares enter their element balances. The zone ledger
            # below then charges the whole link once, including its air share.
            face_gains-=bridge_flow@bridge_operator.weights
        contacts=[]
        for p,a,b,start,end in partitions:
            flux_a=p.area_m2*(p.hci_a_w_m2k*(actual[start]-actual[a])+p.hri_a_w_m2k*(actual[start]-radiation[a]))
            flux_b=p.area_m2*(p.hci_b_w_m2k*(actual[end]-actual[b])+p.hri_b_w_m2k*(actual[end]-radiation[b]))
            stored=float(capacity[start:end+1]@(actual[start:end+1]-old[start:end+1]))/3600
            input_gain=float(face_gains[start]+face_gains[end])
            pe=abs(stored+flux_a+flux_b-input_gain); max_partition=max(max_partition,pe)
            contacts.append(dict(id=p.id,zone_a=p.zone_a,zone_b=p.zone_b,into_a_w=float(flux_a),into_b_w=float(flux_b),
                storage_change_w=stored,distributed_gains_w=input_gain,balance_error_w=pe))
        if not np.isfinite(actual).all() or max(residual,error,max((c['balance_error_w'] for c in contacts),default=0))>1e-4:
            raise ArithmeticError(f'Neuzavřená společná bilance v hodině {n+1}: matice {residual}, energie {error} W.')
        previous_state=old;old=actual
        if n<744: continue
        month=hs[0].month-1
        flows=flow_months[month]
        if bridge_operator is not None:
            bridge_kwh+=bridge_flow/1000
            flows['thermal_bridges_net_kwh']-=bridge_exterior_loss/1000
        if system_heat_rhs is not None:
            flows['signed_room_system_heat_net_kwh']=flows.get('signed_room_system_heat_net_kwh',0.)+float(cv.sum()+rv.sum())/1000
        flows['ventilation_net_kwh']+=(sum(hve[i]*(hs[i].temperature_c-actual[i])+recovery_forcing[i]+supply_forcing[i]-unit_heat_feedback[i]*actual[i] for i in range(nz))+directed_external)/1000
        flows['thermal_bridges_net_kwh']+=buffer_junction_flux/1000+sum(g*(hs[i].temperature_c-actual[i]) for i,g in enumerate(zone_bridge_conductance))/1000
        for (zi,s,start,_,_),(t,extra,h) in zip(outside,boundaries):
            conduction_w=s.area_m2*h*(t-actual[start])
            if s.id in trace:trace[s.id].append(float(conduction_w))
            if s.id in temperature_trace:temperature_trace[s.id].append(float(t))
            conduction=conduction_w/1000
            absorbed=s.area_m2*s.solar_absorptance*hs[zi].irradiation_w_m2[s.solar_plane]/1000 if s.boundary=='outdoors' else 0.
            sky=-s.area_m2*s.sky_view*s.hre_w_m2k*zones[zi].sky_temperature_difference_k/1000 if s.boundary=='outdoors' else 0.
            flows['surface_conduction_net_kwh']+=conduction;flows['absorbed_solar_kwh']+=absorbed;flows['longwave_sky_net_kwh']+=sky
            row=surface_flows[zi,s.id];row['conduction_net_kwh']+=conduction;row['absorbed_solar_kwh']+=absorbed;row['longwave_sky_net_kwh']+=sky
            row['net_kwh']+=s.area_m2*(h*(t-actual[start])+extra)/1000
        for i,z in enumerate(zones):
            # Interior-surface accounting includes the radiant gains assigned
            # at each face; summing only convection would omit those inputs.
            tr=sum(float(face_gains[node])-a*(hc*(actual[node]-actual[i])+hr*(actual[node]-radiation[i])) for node,a,hc,hr in faces[i])
            for link in case.thermal_links:
                if z.id==link.zone_a:tr+=link.conductance_w_k*(actual[i]-actual[zone_index[link.zone_b]])
                elif z.id==link.zone_b:tr+=link.conductance_w_k*(actual[i]-actual[zone_index[link.zone_a]])
            if bridge_operator is not None:tr+=bridge_internal[i]
            ve=hve[i]*(hs[i].temperature_c-actual[i])+recovery_forcing[i]+supply_forcing[i]-unit_heat_feedback[i]*actual[i]
            if z.id in reference_recovery_audit:
                penb_reference_ventilation.accumulate(reference_recovery_audit[z.id],z,hs[i],previous_state[i],actual[i])
            if z.id in supply_audit:
                penb_supply_air.accumulate(supply_audit[z.id],z,hs[i],n,float(actual[i]))
            if z.id in active_ahu_audit:
                penb_active_ahu_models.accumulate(active_ahu_audit[z.id],z,hs[i],n,float(actual[i]))
            if z.id in passive_audit:
                penb_passive_heat_recovery.accumulate(passive_audit[z.id],z,hs[i],n,float(actual[i]),row=passive_steps[z.id])
            if z.id in recovery_audit:
                model=z.ventilation_heat_recovery
                extract=actual[i] if model.extract_temperature_basis=='current_air' else previous_state[i]
                recovered=mechanical_conductance[i]*model.sensible_efficiency*(extract-hs[i].temperature_c)
                audit=recovery_audit[z.id]
                audit['recovered_heat_kwh']+=float(recovered)/1000
                audit['mechanical_net_heat_kwh']+=float(mechanical_conductance[i]*(hs[i].temperature_c-actual[i])+recovered)/1000
                audit['operating_hours']+=int(hs[i].mechanical_airflow_m3_h>0)
            for link in case.air_links:
                if z.id==link.zone_a:ve+=link.flow_m3_h*link.air_capacity_wh_m3k*(actual[zone_index[link.zone_b]]-actual[i])
                elif z.id==link.zone_b:ve+=link.flow_m3_h*link.air_capacity_wh_m3k*(actual[zone_index[link.zone_a]]-actual[i])
            if directed is not None:
                ve+=directed.air_capacity_wh_m3k*(directed.outdoor_supply_m3_h[z.id]*hs[i].temperature_c-directed.outdoor_exhaust_m3_h[z.id]*actual[i])
                for link in directed.transfers:
                    if link.target_zone==z.id:ve+=directed.air_capacity_wh_m3k*link.flow_m3_h*actual[zone_index[link.source_zone]]
                    if link.source_zone==z.id:ve-=directed.air_capacity_wh_m3k*link.flow_m3_h*actual[i]
            tb=zone_bridge_conductance[i]*(actual[i]-hs[i].temperature_c)
            tb+=sum(b.junction_conductance_w_k.get(z.id,0)*(actual[i]-buffer_rows[b.id]['temperature_c'])
                for b in case.external_unconditioned if z.id not in buffer_rows[b.id].get('disconnected_zones',()))
            if bridge_operator is not None:tb+=bridge_exterior[i]
            storage_air=capacity[i]*(actual[i]-previous_state[i])/3600
            discrepancy=storage_air-(-tr+ve-tb+internal[i]+solar[i]+power[i])
            if system_heat_rhs is not None:discrepancy-=cv[i]+rv[i]
            max_zone_report_balance=max(max_zone_report_balance,abs(float(discrepancy)))
            if abs(discrepancy)>1e-4:raise ArithmeticError('Neuzavřená měsíční vykazovací bilance tepelné zóny.')
            values=dict(transmission_loss_kwh=tr/1000,ventilation_loss_kwh=-ve/1000,thermal_bridges_loss_kwh=tb/1000,
                internal_gains_kwh=internal[i]/1000,solar_gains_kwh=solar[i]/1000,air_furniture_storage_kwh=storage_air/1000,
                heating_kwh=max(0.,power[i])/1000,cooling_kwh=max(0.,-power[i])/1000)
            if system_heat_rhs is not None:
                values['signed_room_system_heat_kwh']=(cv[i]+rv[i])/1000
                zone_reports[z.id][month].setdefault('signed_room_system_heat_kwh',0.)
                for mode_values in zone_reports[z.id][month]['modes'].values():mode_values.setdefault('signed_room_system_heat_kwh',0.)
            report=zone_reports[z.id][month];report['hours']+=1
            report['air_sum_c']+=actual[i];report['operative_sum_c']+=temperature[i];report['outdoor_sum_c']+=hs[i].temperature_c
            report['global_horizontal_sum_w_m2']+=hs[i].irradiation_w_m2.get('HOR',0.)
            report['global_horizontal_available'] &= 'HOR' in hs[i].irradiation_w_m2
            mode='heating' if power[i]>1e-7 else 'cooling' if power[i]<-1e-7 else 'free'
            report['modes'][mode]['hours']+=1
            for k,v in values.items():report[k]+=float(v);report['modes'][mode][k]+=float(v)
            h=max(0.,float(power[i]))/1000; c=max(0.,float(-power[i]))/1000
            row=per_zone[i]; row['annual_heating_need_kwh']+=h; row['annual_cooling_need_kwh']+=c
            row['monthly'][month]['heating_need_kwh']+=h; row['monthly'][month]['cooling_need_kwh']+=c
            shortfall=max(0.,lower[i]-controlled_temperature[i]) if available_h[i]>0 else 0.
            excess=max(0.,controlled_temperature[i]-upper[i]) if available_c[i]>0 else 0.
            row['unmet_heating_hours']+=int(shortfall>1e-6); row['unmet_cooling_hours']+=int(excess>1e-6)
            row['maximum_heating_shortfall_k']=max(row['maximum_heating_shortfall_k'],float(shortfall))
            row['maximum_cooling_excess_k']=max(row['maximum_cooling_excess_k'],float(excess))
        monthly[month]['heating_need_kwh']+=float(np.maximum(power,0).sum())/1000
        monthly[month]['cooling_need_kwh']+=float(-np.minimum(power,0).sum())/1000
        for key,value in dict(heating_kwh=np.maximum(power,0).sum(),cooling_kwh=-np.minimum(power,0).sum(),
            internal_gains_kwh=internal.sum(),transmitted_solar_kwh=solar.sum(),external_boundary_net_kwh=external,storage_change_kwh=storage).items(): balance[key]+=float(value)/1000
        if include_hourly:
            hourly.append(dict(zones={z.id:dict(power_w=float(power[i]),operative_temperature_c=float(temperature[i]),
                air_temperature_c=float(actual[i]),radiant_temperature_c=float(radiation[i]),
                **(dict(controlled_temperature_c=float(controlled_temperature[i])) if z.temperature_control is not None else {}),
                **(dict(passive_supply_temperature_c=passive_steps[z.id]['supply_c'],
                    passive_return_hr_temperature_c=passive_steps[z.id]['return_hr_c']) if z.id in passive_steps else {})) for i,z in enumerate(zones)},
                external_unconditioned=buffer_rows,
                **(dict(operative_bridge_w={link.id:float(flow) for link,flow in zip(case.operative_bridge_links,bridge_flow,strict=True)})
                    if bridge_operator is not None else {})))
            partition_rows.append(contacts)
    for rows in zone_reports.values():
        for row in rows:
            for name,source in [('mean_air_c','air_sum_c'),('mean_operative_c','operative_sum_c'),('mean_outdoor_c','outdoor_sum_c'),('mean_global_horizontal_w_m2','global_horizontal_sum_w_m2')]:
                row[name]=row.pop(source)/row['hours']
            if not row['global_horizontal_available']:row['mean_global_horizontal_w_m2']=None
    return dict(monthly_zone_balance=dict(zones=zone_reports,maximum_hourly_balance_error_w=max_zone_report_balance,
        source_locator='ISO52016-1:2017 7.1.2.2.1; balances assembled at interior physical faces',
        mode_definition='Actual hourly power sign; free hours separate; not monthly-method utilization factors85/86',
        utilized_gain_factors_computed=False,full_czech_section_E_validated=False),
        engine=VERSION,implementation_sha256=IMPLEMENTATION_SHA256,runtime=epb_research.RUNTIME,
        input_sha256=penb_boundary_intervention.input_identity(original_sha,cut_sha),source_basis=case.source_basis.model_dump(),scope=case.scope,
        capacity_audit=capacity_audit,coupling_audit=coupling_audit,pressure_airflow_audit=pressure_audit,
        **(dict(temperature_control_audit={z.id:control_audit(z.temperature_control) for z in zones})
           if any(z.temperature_control is not None for z in zones) else {}),
        annual_heating_need_kwh=sum(m['heating_need_kwh'] for m in monthly),annual_cooling_need_kwh=sum(m['cooling_need_kwh'] for m in monthly),
        monthly=monthly,zones=per_zone,partitions=[p.model_dump() for p in case.partitions],internal_masses=[p.model_dump() for p in case.internal_masses],
        air_links=[p.model_dump() for p in case.air_links],
        thermal_links=[p.model_dump() for p in case.thermal_links],
        **(dict(operative_bridge_audit=dict(method='simultaneous_operative_temperature_correction',
            sign_convention='Positive from zone_a towards zone_b or outdoors',
            links=[dict(link.model_dump(mode='json'),annual_heat_from_zone_a_kwh=float(value))
                for link,value in zip(case.operative_bridge_links,bridge_kwh,strict=True)],
            czech_normative_annual_method_verified=False)) if bridge_operator is not None else {}),
        directed_airflow=directed.model_dump(mode='json') if directed is not None else None,
        directed_airflow_audit=airflow_audit,
        heat_recovery_audit=recovery_audit,
        reference_ventilation_recovery_audit=reference_recovery_audit,
        **(dict(ventilation_supply_audit=supply_audit) if supply_audit else {}),
        **(dict(active_ahu_supply_audit=active_ahu_audit) if active_ahu_audit else {}),
        **(dict(signed_room_system_heat_audit=signed_room_heat_audit) if signed_room_heat_audit else {}),
        **(dict(passive_heat_recovery_audit=passive_audit) if passive_audit else {}),
        external_unconditioned_audit=buffer_audit,
        grounds=grounds,
        maximum_matrix_residual_w=max_matrix,maximum_whole_zone_balance_error_w=max_balance,maximum_partition_balance_error_w=max_partition,
        maximum_control_iterations=max_iterations,annual_balance=balance,hours_calculated=8760,warmup_hours=744,
        boundary_flow_audit=dict(sign_convention='Positive into the thermal system; negative outwards, including heat stored in all envelope nodes.',
            annual={k:sum(row[k] for row in flow_months) for k in flow_keys},monthly=flow_months,surfaces=list(surface_flows.values()),
            scope='Signed annual/monthly physical audit; not ISO utilized-gains or separated heating/cooling-mode tables.'),
        hourly=hourly if include_hourly else None,partition_hourly=partition_rows if include_hourly else None,
        **(dict(boundary_conduction_hourly_w=trace) if trace else {}),
        **(dict(boundary_temperature_hourly_c=temperature_trace) if temperature_trace else {}),
        **(dict(exterior_conduction_cut_sha256=cut_sha) if cut_sha is not None else {}),
        energyplus_used=False,excel_or_vba_executed=False,can_issue=False,full_czech_penb_validated=False,
        warnings=[('Nepropojená větev ISO52016 používá adiabatické řezy příček; jejich fyzická kapacita se neduplikuje.' if case.partition_coupling=='uncoupled_iso52016' else 'Společný výzkumný řešič: jedna fyzická příčka a její kapacita se počítají pouze jednou.'),
            'Výběr dílčího postupu ani uzavřená bilance nenahrazují úplnou validaci vícezónového výpočtu a českých voleb.',
            'Příčky jsou vyjmuty z vnější obálky; oba jejich líce musí být uvedeny pouze zde, ne také v surfaces zóny.',
            'Proudění mezi zónami je výslovný vyvážený tok; předepsané hranice nejsou automaticky validovaným modelem zeminy nebo souseda.',
            'Vlhkost a úplná normová validace nejsou součástí tohoto citelného řešiče.',
            'Jde o potřebu tepla/chladu, nikoli vyhotovený PENB; nulová kapacita znamená vypnuté vytápění nebo chlazení.',
            'Počáteční teplota sdílené příčky je průměr počátečních teplot jejích zón; prosinec slouží jako inicializace.']
            +([coupling_audit['warning']] if case.partition_coupling=='annex_d_iterated' else [])
            +[f'{key}: {warning}' for key,ground in grounds.items() for warning in ground['warnings']])
