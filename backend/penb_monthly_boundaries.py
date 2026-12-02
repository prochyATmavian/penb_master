"""Opt-in monthly interfaces; ISO 52016-1 6.4.5, 6.6 and Annexes D/E.

These are inputs to the existing monthly zone/service ledger, not another
building engine. Exterior unconditioned spaces have no assessed floor area,
thermostat or second heat-gain utilization calculation.
"""
import math
import hashlib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

NonnegativeMonths = Annotated[list[Annotated[float, Field(ge=0, le=1e9)]],
                            Field(min_length=12, max_length=12)]


class Coupling(Model):
    method: Literal['ISO-52016-1-annex-D-monthly-iteration']
    source_basis: Basis
    temperature_tolerance_k: float = Field(default=1e-10, gt=0, le=.3)
    maximum_iterations: int = Field(default=500, ge=2, le=2000)


class Interface(Model):
    source_basis: Basis
    adjacent: Literal['unheated_attic_uninsulated_roof', 'unheated_external'] = 'unheated_external'
    surface_ids: list[str] = Field(min_length=1, max_length=1000)
    junction_conductance_w_k: float = Field(ge=0, le=1e7)

    @model_validator(mode='after')
    def unique_surfaces(self):
        if len(self.surface_ids) != len(set(self.surface_ids)):
            raise ValueError('Rozhraní nevytápěného souseda nesmí opakovat plochu.')
        return self


class Neighbour(Model):
    method: Literal['ISO-52016-1-external-unconditioned-monthly-2-4-118-121-E10']
    source_basis: Basis
    geometry_zone_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    outside_assessed_geometry_basis: Basis
    external_conductance_basis: Basis
    external_conductance_w_k: NonnegativeMonths
    # A separate standardized characterization is needed for Uem, rather than
    # taking an arbitrary winter month from a ventilation-dependent series.
    design_external_conductance_w_k: float = Field(ge=0, le=1e9)
    design_external_conductance_basis: Basis
    internal_gains_kwh: NonnegativeMonths
    solar_gains_kwh: NonnegativeMonths
    gains_basis: Basis
    interfaces: dict[str, Interface] = Field(min_length=1, max_length=100)

    def conductances(self, zones):
        if not self.interfaces.keys() <= zones.keys():
            raise ValueError('Nevytápěný soused odkazuje na neexistující vytápěnou zónu.')
        result = {}
        for zid, interface in self.interfaces.items():
            planes = {p.id: p for p in zones[zid].surfaces}
            if not set(interface.surface_ids) <= planes.keys():
                raise ValueError('Chybí skutečná plocha rozhraní nevytápěného souseda.')
            selected = [planes[sid] for sid in interface.surface_ids]
            if any(p.solar_aperture_m2 or p.sky_loss_w for p in selected):
                raise ValueError('Rozhraní k nevytápěnému prostoru nesmí současně přijímat venkovní sluneční ani oblohové toky; jeho zisky patří sousedovi.')
            result[zid] = math.fsum(p.area_m2*p.u_w_m2k for p in selected) + interface.junction_conductance_w_k
        if math.fsum(result.values()) <= 0.:
            raise ValueError('Nevytápěný prostor vyžaduje alespoň jednu kladnou tepelnou vazbu k hodnocené zóně.')
        return result


def validate(building):
    seen = set()
    for neighbour in building.external_unconditioned.values():
        if neighbour.geometry_zone_id in building.zones:
            raise ValueError('Nevytápěný soused nesmí být současně hodnocenou vytápěnou zónou.')
        neighbour.conductances(building.zones)
        for zid, interface in neighbour.interfaces.items():
            for sid in interface.surface_ids:
                key = (zid, sid)
                if key in seen:
                    raise ValueError('Jedna plocha nesmí přiléhat ke dvěma nevytápěným sousedům.')
                seen.add(key)
    geometry_ids = [s.geometry_zone_id for s in building.external_unconditioned.values() if s.geometry_zone_id is not None]
    if len(geometry_ids) != len(set(geometry_ids)):
        raise ValueError('Jedna geometrická nevytápěná zóna nesmí být zadána dvakrát.')


def neighbour_month(spec, zones, index, temperatures):
    """Equations 2–4, C.1 (zero gains), 118/121 and E.10, with units kWh."""
    hi = spec.conductances(zones)
    total_hi = math.fsum(hi.values())
    he = spec.external_conductance_w_k[index]
    b = he/(he+total_hi)
    climate = next(iter(zones.values())).climate[index]
    te, hours = climate.temperature_c, climate.hours
    weighted = math.fsum(hi[zid]*temperatures[zid] for zid in hi)/total_hi
    tu = (total_hi*weighted+he*te)/(total_hi+he)
    raw_gains = spec.internal_gains_kwh[index]+spec.solar_gains_kwh[index]
    ceiling = max(0., b*math.fsum(hi[zid]*(temperatures[zid]-te) for zid in hi)*hours/1000)
    limit = min(1., ceiling/raw_gains) if raw_gains else 1.
    shares = {zid: h/total_hi for zid, h in hi.items()}
    distributed = {zid: dict(
        internal_kwh=spec.internal_gains_kwh[index]*(1-b)*share*limit,
        solar_kwh=spec.solar_gains_kwh[index]*(1-b)*share*limit)
        for zid, share in shares.items()}
    # With gains excluded from Tu, heat received from conditioned zones must
    # equal heat rejected to outdoors. Gains use their own, once-only ledger.
    incoming_w = math.fsum(hi[zid]*(temperatures[zid]-tu) for zid in hi)
    return dict(month=index+1, reduction_b=b, distribution_factors=shares,
        temperature_without_gains_c=tu, weighted_conditioned_temperature_c=weighted,
        external_conductance_w_k=he, internal_conductance_by_zone_w_k=hi,
        gain_limit_factor=limit, gain_ceiling_kwh=ceiling, raw_gains_kwh=raw_gains,
        distributed_gains=distributed,
        transmission_balance_residual_w=incoming_w-he*(tu-te))


def source_hashes(building):
    result = set()
    if building.monthly_coupling is not None:
        result.add(building.monthly_coupling.source_basis.sha256)
    for spec in building.external_unconditioned.values():
        result.update(getattr(spec, key).sha256 for key in (
            'source_basis', 'outside_assessed_geometry_basis', 'external_conductance_basis',
            'design_external_conductance_basis', 'gains_basis'))
        result.update(item.source_basis.sha256 for item in spec.interfaces.values())
    return result


def design_reductions(building):
    values = {}
    for spec in building.external_unconditioned.values():
        hi = spec.conductances(building.zones)
        b = spec.design_external_conductance_w_k/(spec.design_external_conductance_w_k+math.fsum(hi.values()))
        for zid, interface in spec.interfaces.items():
            for sid in interface.surface_ids:
                values[sid] = b
    return values


def match_reference(actual, reference):
    if actual.monthly_coupling != reference.monthly_coupling:
        raise ValueError('Reference musí zachovat metodu měsíčního propojení zón.')
    if actual.external_unconditioned.keys() != reference.external_unconditioned.keys():
        raise ValueError('Reference musí zachovat stejné nevytápěné sousedy.')
    for key, spec in actual.external_unconditioned.items():
        other = reference.external_unconditioned[key]
        # Own-side U and junctions are rebuilt for each role. Neighbour-side
        # fabric, ventilation and gains are not retrofitted by that operation.
        if (spec.model_dump(exclude={'interfaces'}) != other.model_dump(exclude={'interfaces'})
                or spec.interfaces.keys() != other.interfaces.keys()
                or any((item.surface_ids, item.adjacent) != (other.interfaces[zid].surface_ids, other.interfaces[zid].adjacent)
                       for zid, item in spec.interfaces.items())):
            raise ValueError('Reference nesmí změnit geometrii, venkovní vazbu nebo zisky nevytápěného souseda.')


class Context:
    def __init__(self, building):
        self.building = building
        self.states = {}
        for index in range(12):
            vacancies = {zid: next((m for m in z.unoccupied_months if m.month == index+1), None)
                         for zid, z in building.zones.items()}
            joint = next((m for m in building.occupancy_calendar if m.month == index+1), None)
            if joint is not None:
                states = [(s.fraction, frozenset(s.unoccupied_zones)) for s in joint.states]
            else:
                fractions = {m.fraction for m in vacancies.values() if m is not None}
                if len(fractions) > 1:
                    raise ValueError('Měsíční teplotní iterace při rozdílné neobsazenosti vyžaduje společný kalendář.')
                fraction = next(iter(fractions), 0.)
                states = ([(1.-fraction, frozenset())] if fraction < 1 else [])
                if fraction:
                    states.append((fraction, frozenset(zid for zid,m in vacancies.items() if m is not None)))
            for fraction, vacant in states:
                temperatures = {zid: vacancies[zid].heating_setpoint_c if zid in vacant else z.heating_setpoint_c
                                for zid,z in building.zones.items()}
                self.states[index, vacant] = dict(fraction=fraction, temperatures=temperatures,
                    calculation_temperatures=dict(temperatures))
        self.neighbours = {}
        self.refresh()

    def refresh(self):
        self.neighbours = {(index, vacant): {
            key: neighbour_month(spec, self.building.zones, index, state['calculation_temperatures'])
            for key,spec in self.building.external_unconditioned.items()}
            for (index,vacant),state in self.states.items()}

    def state_key(self, zid, index, vacant, empty):
        if vacant is not None:
            return index, frozenset(vacant)
        candidates = [key for key in self.states if key[0] == index and (zid in key[1]) == empty]
        # With no vacancy in this zone, use the same state as the supplied
        # explicit joint calendar. Independent opposite calendars are rejected.
        if len(candidates) != 1:
            raise ValueError('Chybí jednoznačný společný měsíční stav teplot.')
        return candidates[0]

    def for_zone(self, zid, index, vacant, empty):
        key = self.state_key(zid, index, vacant, empty)
        state = self.states[key]
        peers = state['temperatures']
        conditioned = []
        for partition in self.building.partitions:
            if zid in (partition.zone_a, partition.zone_b):
                other = partition.zone_b if zid == partition.zone_a else partition.zone_a
                conditioned.append((partition.conductance_w_k, peers[other]))
        replaced, internal, solar = 0., 0., 0.
        external = []
        exterior_buffer_h = 0.
        for ident,spec in self.building.external_unconditioned.items():
            if zid not in spec.interfaces:
                continue
            audit = self.neighbours[key][ident]
            hi = audit['internal_conductance_by_zone_w_k'][zid]
            b = audit['reduction_b']
            planes = {p.id: p for p in self.building.zones[zid].surfaces}
            replaced += math.fsum(planes[sid].area_m2*planes[sid].u_w_m2k for sid in spec.interfaces[zid].surface_ids)
            # Eliminate the massless buffer node. The exterior diagonal is bHi;
            # any other connected zone contributes a symmetric cross coupling.
            external.append((b*hi, self.building.zones[zid].climate[index].temperature_c, 1.))
            exterior_buffer_h += b*hi
            for other,share in audit['distribution_factors'].items():
                if other != zid:
                    external.append(((1-b)*hi*share, peers[other], 1.))
            internal += audit['distributed_gains'][zid]['internal_kwh']
            solar += audit['distributed_gains'][zid]['solar_kwh']
        return dict(replaced_outdoor_w_k=replaced, internal_gain_kwh=internal, solar_gain_kwh=solar,
            annex_d_heating=self.building.monthly_coupling is not None,
            exterior_buffer_conductance_w_k=exterior_buffer_h,
            conditioned_contacts=conditioned, external_terms=external,
            contacts=conditioned+[(h,t) for h,t,_ in external])

    def residual(self, result):
        maximum = 0.
        updates = []
        for (index,vacant), state in self.states.items():
            for zid,zone in result['zones'].items():
                row = zone['monthly'][index]
                if 'occupancy_states' in row:
                    row = next(s['balance'] for s in row['occupancy_states']
                        if s['unoccupied'] == (zid in vacant) and
                        # The complete vector is essential, not just this zone's state.
                        s.get('unoccupied_zone_ids') == sorted(vacant))
                elif 'occupancy_modes' in row:
                    row = row['occupancy_modes']['unoccupied' if zid in vacant else 'occupied']
                temp = row['actual_mean_temperature_c']
                calc = row['heating_calculation_temperature_c']
                maximum = max(maximum, abs(temp-state['temperatures'][zid]),
                              abs(calc-state['calculation_temperatures'][zid]))
                updates.append((state,zid,temp,calc))
        for state,zid,temp,calc in updates:
            # D.3 updates all means simultaneously. Preserve the earlier
            # relaxation of the separately closed unconditioned-only path.
            weight = 1. if self.building.monthly_coupling is not None else .5
            state['temperatures'][zid] += weight*(temp-state['temperatures'][zid])
            state['calculation_temperatures'][zid] += weight*(calc-state['calculation_temperatures'][zid])
        return maximum


def calculate_building(case, **kwargs):
    from . import penb_monthly_balance as monthly

    if case.partitions and any(z.heating_intermittency for z in case.zones.values()) and case.monthly_coupling is None:
        raise monthly.CoupledSetbackRequiresHourly()
    control = case.monthly_coupling
    context = Context(case)
    requested_tolerance = control.temperature_tolerance_k if control is not None else 1e-10
    # A coarse user convergence threshold may satisfy D.3 but still leave
    # visible nonreciprocal D.1 ledger residuals. Close the energy books too.
    tolerance = min(requested_tolerance, 1e-10)
    maximum = control.maximum_iterations if control is not None else 500
    history = []
    for iteration in range(1, maximum+1):
        result = monthly.calculate_building(case, _monthly_boundary_context=context, **kwargs)
        residual = context.residual(result)
        history.append(residual)
        if residual <= tolerance:
            break
        context.refresh()
    else:
        raise ValueError('Měsíční teplotní iterace nesplnila kritérium přílohy D; výsledek není přijat.')
    result['monthly_boundary_audit'] = dict(
        method='ISO-52016-1-monthly-D3-external-unconditioned', iterations=iteration,
        implementation_sha256=IMPLEMENTATION_SHA256,
        maximum_temperature_residual_k=residual, temperature_tolerance_k=tolerance,
        **(dict(requested_temperature_tolerance_k=requested_tolerance) if control is not None else {}),
        convergence_history_k=history, closed=True,
        closure_meaning='numerical_temperature_iteration_only',
        intermittency_boundary=('method_A_outdoor_air_Eq140_150_with_D1_heat_flows'
            if control is not None else 'method_A_linear_network_with_fixed_adjacent_monthly_mean_temperatures'),
        normative_acceptance=control is not None,
        **(dict(normative_acceptance_scope='explicit_Annex_D3_monthly_heating_method_A',
            normative_clauses=['6.6.5 Eq106_111', '6.6.10.4 Eq139',
                '6.6.11.3 Eq140_150', '6.6.11.6 heating mode', 'D.3 EqD1'],
            selection_boundary='Explicit documented coupled method; not an automatic replacement of the uncoupled default in table B.7.',
            whole_PENB_accepted=False) if control is not None else {}),
        unconditioned_inputs={key:s.model_dump(mode='json') for key,s in case.external_unconditioned.items()},
        states=[dict(month=index+1, unoccupied_zone_ids=sorted(vacant), fraction=state['fraction'],
            actual_mean_temperature_c=state['temperatures'], calculation_temperature_c=state['calculation_temperatures'],
            neighbours=context.neighbours[index,vacant]) for (index,vacant),state in context.states.items()],
        source_hashes=sorted(source_hashes(case)), independent_full_monthly_acceptance=False)
    return result
