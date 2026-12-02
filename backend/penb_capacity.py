"""Explicit ISO 52016 capacity classes and an auditable physical-layer option.

The Czech reference C_R is an effective zone quantity: it is NOT the sum of
the five-node physical wall capacities. No normalisation between them occurs.
Source: ČSN EN ISO 52016-1:2019, 6.5.7.2–3, B.13–14, B.17, read in ČAS.
"""
import math
from typing import Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis

VERSION = 'iso52016-explicit-capacity-1'
CLASSES = {'very_light':50000., 'light':75000., 'medium':110000.,
           'heavy':175000., 'very_heavy':250000.}
WEIGHTS = dict(I=[0,0,0,0,1], E=[1,0,0,0,0], IE=[.5,0,0,0,.5],
               D=[.125,.25,.25,.25,.125], M=[0,0,1,0,0])


class Layer(Model):
    id: str = Field(min_length=1,max_length=100)
    thickness_m: float = Field(gt=0,le=5)
    density_kg_m3: float = Field(gt=0,le=30000)
    specific_heat_j_kgk: float = Field(gt=0,le=10000)
    basis: Basis


class Capacity(Model):
    method: Literal['iso52016_b14','physical_layers_alternative']
    source_basis: Basis
    mass_class: Literal['I','E','IE','D','M']
    capacity_class: Literal['very_light','light','medium','heavy','very_heavy'] | None = None
    layers: list[Layer] = Field(default_factory=list,max_length=100)

    @model_validator(mode='after')
    def one_method(self):
        if self.method=='iso52016_b14':
            if self.capacity_class is None or self.layers:
                raise ValueError('Třída B.14 vyžaduje doloženou kapacitní třídu a nepřebírá současně součet vrstev.')
            if self.mass_class=='M':
                raise ValueError('Třída M nemá specifikaci v B.13; vyžaduje doloženou alternativní metodu.')
        elif not self.layers or self.capacity_class is not None:
            raise ValueError('Fyzický součet vyžaduje všechny vrstvy a není výběrem třídy B.14.')
        if len({x.id for x in self.layers})!=len(self.layers):
            raise ValueError('Vrstvy tepelné kapacity mají duplicitní ID.')
        return self


class InternalCapacity(Model):
    """Declared air/furniture/internal construction aggregate, not envelope mass.

    The current Energie help13 explicitly supports this ISO52016-1 §6.5.11
    input alternative. It does not justify rescaling exterior constructions.
    A caller must identify any separately modelled mass to avoid duplication.
    """
    source_basis: Basis
    method: Literal['air_furniture_only','declared_aggregate_internal']
    capacity_j_m2k: float = Field(gt=0, le=1e7)
    separately_modelled_internal_mass_excluded: Literal[True]

    @model_validator(mode='after')
    def explicit_scope(self):
        if self.method=='air_furniture_only' and self.capacity_j_m2k!=10000:
            raise ValueError('Výchozí kapacita pouze vzduchu a nábytku podle B.17 je 10000 J/(m²K).')
        return self


def calculate(case: Capacity):
    layers=[dict(id=x.id,capacity_j_m2k=x.thickness_m*x.density_kg_m3*x.specific_heat_j_kgk,
                 source_basis=x.basis.model_dump(mode='json')) for x in case.layers]
    value=CLASSES[case.capacity_class] if case.method=='iso52016_b14' else math.fsum(x['capacity_j_m2k'] for x in layers)
    if value>1e7:raise ValueError('Plošná kapacita překračuje podporovaný rozsah hodinového řešiče.')
    return dict(engine=VERSION,method=case.method,capacity_j_m2k=value,mass_class=case.mass_class,
        nodal_capacity_j_m2k=[w*value for w in WEIGHTS[case.mass_class]],layers=layers,
        capacity_class=case.capacity_class,source_basis=case.source_basis.model_dump(mode='json'),
        source_locator='ČSN EN ISO 52016-1:2019 §6.5.7.2, vztahy 44–47b, tabulky B.13–14, str. 80–81 a 156',
        alternative_requires_validation=case.method=='physical_layers_alternative',
        effective_internal_zone_capacity_j_k=None,
        full_czech_penb_validated=False,can_issue=False)


def inventory(case):
    """Count each physical construction once, independently of its two faces."""
    zones=[dict(zone_id=z.id,area_m2=z.floor_area_m2,
        air_furniture_j_k=z.floor_area_m2*z.air_furniture_capacity_j_m2k,
        exterior_construction_j_k=math.fsum(s.area_m2*s.capacity_j_m2k for s in z.surfaces)) for z in case.zones]
    shared=[dict(id=p.id,zone_a=p.zone_a,zone_b=p.zone_b,capacity_j_k=p.area_m2*p.capacity_j_m2k)
            for p in [*case.partitions,*case.internal_masses]]
    total=math.fsum(z['air_furniture_j_k']+z['exterior_construction_j_k'] for z in zones)+math.fsum(p['capacity_j_k'] for p in shared)
    return dict(zones=zones,shared_constructions=shared,total_physical_j_k=total,
        ground_soil_excluded=True,shared_capacity_counted_once=True,
        czech_reference_effective_j_m2k=165000.,
        effective_capacity_verified=False,
        meaning='Fyzické kapacity uzlů nejsou vnitřní účinnou kapacitou C_R; samotný součet ani jeho přeškálování neověřuje českou referenci.')
