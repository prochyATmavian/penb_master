"""ISO/TR 52019-2 Annex E fixed-plane model for protected cold-store slabs."""
import hashlib
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from . import epb_ground
from .models import Model
from .penb_hourly import MONTH_HOURS
from .penb_normative import Basis

METHOD = 'ISO-TR-52019-2:2017-annex-E-fixed-frost-protection-plane'
SOURCE_URL = 'https://www.iso.org/standard/65704.html'
SOURCE_LOCATOR = 'ISO/TR 52019-2:2017 Annex E; ISO 13370:2017 §7.1, C.4 and H.3/H.5'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
UPWARD_DESIGN_SURFACE_RESISTANCE_M2K_W = .10


class PlaneJunction(Model):
    psi_w_mk: float = Field(ge=-10, le=10,
        description='Lineární prostup z topné roviny do exteriéru, oddělený od vlivu okrajové izolace v U.')
    source_basis: Basis


class LowerPath(epb_ground.SteadySlab):
    method: Literal['ISO-13370:2017-steady-slab-annex-D'] = 'ISO-13370:2017-steady-slab-annex-D'
    interior_surface_resistance_m2k_w: Literal[0] = Field(default=0, exclude=True)
    floor_resistance_m2k_w: float = Field(ge=0, le=100,
        description='Tepelný odpor vrstev výhradně pod ochrannou topnou rovinou.')
    junction: PlaneJunction | None = None


class SteadyTemperature(Model):
    method: Literal['steady']
    outdoor_temperature_c: float = Field(ge=-80, le=80)


class MonthlyClimate(Model):
    method: Literal['monthly_c4']
    outdoor_monthly_c: list[Annotated[float, Field(ge=-80, le=80)]] | None = Field(default=None,min_length=12,max_length=12,
        description='V samostatném výpočtu uveďte 12 průměrů. Projekt může průměry odvodit z vlastního hodinového klimatu.')
    soil_volumetric_capacity_j_m3k: float = Field(gt=0, le=1e8)


class ElectricHeater(Model):
    source_basis: Basis
    rated_thermal_power_w: float = Field(gt=0, le=1e9)
    electric_to_heat_efficiency: float = Field(gt=0, le=1)


class Request(Model):
    source_basis: Basis
    plane_temperature_c: float = Field(gt=0, le=60)
    room_temperature_c: float = Field(ge=-50, lt=0)
    room_surface_resistance_m2k_w: float = Field(gt=0, le=2)
    resistance_above_plane_m2k_w: float = Field(gt=0, le=100)
    lower_path: LowerPath
    outdoor_conditions: SteadyTemperature | MonthlyClimate = Field(discriminator='method')
    heater: ElectricHeater | None = None


class PassiveFabric(Model):
    source_basis: Basis
    heat_flow_direction: Literal['downward','upward'] = Field(description='Doložená konvence pasivního prostupu pro Rsi podle ISO 6946, oddělená od směru toku za provozu.')
    edge_insulation: list[epb_ground.EdgeInsulation] = Field(max_length=20,
        description='Okrajová izolace celé pasivní podlahy. Prázdný seznam je doložená podlaha bez této korekce.')


class HourlyPlane(Model):
    balance: Request
    capacity_j_m2k: float = Field(ge=0, le=1e7, description='Plošná tepelná kapacita vrstev nad topnou rovinou.')
    mass_class: Literal['I', 'M']
    floor_u_exterior_resistance_m2k_w: float = Field(ge=0, le=2)
    floor_u_interior_resistance_m2k_w: float | None = Field(default=None, gt=0, le=2,
        exclude_if=lambda value: value is None,
        description='Povrchový odpor doloženého U celé skladby, pokud se liší od odporu pro vzestupný návrhový tok.')
    passive_fabric: PassiveFabric | None = Field(default=None,exclude_if=lambda value:value is None)


class EnergyAccounting(Model):
    classification: Literal['cooling_auxiliary','outside_epb_technology']
    source_basis: Basis
    equipment_id: str = Field(min_length=1,max_length=100)
    electricity_excluded_from_existing_inputs: Literal[True]
    losses_outside_conditioned_space: Literal[True]
    shared_electric_bus: StrictBool | None = Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def outside_supply(self):
        if (self.classification=='outside_epb_technology') != (self.shared_electric_bus is not None):
            raise ValueError('Společná elektrická bilance se výslovně dokládá pro technologii mimo PENB.')
        return self


class HourlyFloor(Model):
    element_id: str = Field(min_length=1, max_length=100)
    by_role: dict[Literal['actual','classification','requirement'], HourlyPlane] = Field(min_length=2, max_length=3)
    energy_accounting: EnergyAccounting | None = Field(default=None,exclude_if=lambda value:value is None)


def surface_update(plane):
    balance = plane.balance
    r = balance.resistance_above_plane_m2k_w
    boundary_r = r / 12
    if 1 / boundary_r > 500:
        raise ValueError('Odpor nad ochrannou rovinou je mimo rozsah hodinového modelu předepsané hranice.')
    # I/M have zero capacity at the outside node. Splitting the first
    # R/6 link adds no storage and leaves every other resistance unchanged.
    links = [r/12, r/3, r/3, r/6]
    return dict(boundary='prescribed', ground_role=None, boundary_basis=balance.source_basis.model_dump(mode='json'),
        monthly_boundary_c=[balance.plane_temperature_c]*12, hce_w_m2k=1/boundary_r, hre_w_m2k=0.,
        hci_w_m2k=5., hri_w_m2k=5.13,
        resistance_m2k_w=math.fsum(links), mass_class=plane.mass_class, capacity_j_m2k=plane.capacity_j_m2k,
        nodal_conductance=dict(conductances_w_m2k=[1/link for link in links], source_basis=balance.source_basis.model_dump(mode='json')))


def passive_ground(plane):
    from .penb_ground_characterization import CONDUCTIVITY_W_MK

    fabric=plane.passive_fabric
    balance=plane.balance
    lower=balance.lower_path
    slab=epb_ground.SteadySlab(method='ISO-13370:2017-steady-slab-annex-D',source_basis=fabric.source_basis,
        area_m2=lower.area_m2,exposed_perimeter_m=lower.exposed_perimeter_m,wall_thickness_m=lower.wall_thickness_m,
        floor_resistance_m2k_w=balance.resistance_above_plane_m2k_w+lower.floor_resistance_m2k_w,
        ground_conductivity_w_mk=CONDUCTIVITY_W_MK,interior_surface_resistance_m2k_w={'downward':.17,'upward':.10}[fabric.heat_flow_direction],
        exterior_surface_resistance_m2k_w=.04,edge_insulation=fabric.edge_insulation)
    result=epb_ground.calculate_steady(slab)
    return dict(u_ground_w_m2k=result['u_ground_w_m2k'],area_m2=lower.area_m2,
        characterization_audit=dict(policy='ISO13789:2017-9.2-passive-fabric-without-plane-source',
            source_locator='ISO 13789:2017 §9.2; ISO 13370:2017 §7.1; ISO/TR 52019-2:2017 Annex D baseline and Annex E',
            source_basis=fabric.source_basis.model_dump(mode='json'),standardized_steady_slab=slab.model_dump(mode='json'),
            steady_coefficient_w_k=result['steady_coefficient_w_k'],steady_input_sha256=result['input_sha256'],
            interpretation='Whole passive floor resistance and standardized ground; the active heater balance is evaluated separately.',
            independent_czech_application_acceptance_complete=False))


def bind_project(configuration, compiled, document):
    from . import penb_refrigerated_envelope
    from .penb_measures_proposals import _original_sources

    declared = penb_refrigerated_envelope.zones(configuration)
    ground = {row['id']: row for row in compiled['envelope'] if row['boundary']=='Ground'}
    actual = {zone.id: zone for zone in compiled['actual'].zones}
    result = {}
    equipment_ids=set()
    for zone_id, zone_spec in declared.items():
        selected = zone_spec.protected_floor
        if selected is None:
            continue
        zone = actual[zone_id]
        entry = ground[selected.element_id]
        norm = compiled['refrigerated_envelope_audit'][selected.element_id]
        if (zone.ground is not None or any(zone_id in packages for packages in
                (configuration.ground_property_packages_by_role or {}).values())
                or configuration.detailed_thermal_bridges is not None):
            raise ValueError(f'{zone_id}: ochranná rovina vyžaduje vlastní zemní a obvodovou bilanci bez souběžného modelu téhož prvku.')
        if not {'actual','classification'} <= set(selected.by_role):
            raise ValueError(f'{zone_id}: ochranná rovina vyžaduje samostatné zadání pro skutečnou a klasifikační roli.')
        roles = {}
        sources = set()
        account=selected.energy_accounting
        if account is not None:
            if account.equipment_id in equipment_ids:
                raise ValueError('Jeden ohřev ochranné roviny nesmí být zaúčtován u více samostatných podlah.')
            equipment_ids.add(account.equipment_id)
            sources.add(account.source_basis.sha256)
            actual_balance=selected.by_role['actual'].balance
            for plane in selected.by_role.values():
                balance=plane.balance
                if balance.heater is None or not isinstance(balance.outdoor_conditions,MonthlyClimate):
                    raise ValueError('Zaúčtování ochrany vyžaduje elektrický zdroj a roční zemní výpočet v každé roli.')
                if (actual_balance.heater is None or balance.plane_temperature_c!=actual_balance.plane_temperature_c
                        or balance.heater.rated_thermal_power_w!=actual_balance.heater.rated_thermal_power_w
                        or balance.heater.electric_to_heat_efficiency!=actual_balance.heater.electric_to_heat_efficiency):
                    raise ValueError('Reference ochrany přebírá doloženou teplotu, jmenovitý výkon a účinnost skutečného zařízení.')
                if (balance.lower_path.exposed_perimeter_m!=actual_balance.lower_path.exposed_perimeter_m
                        or balance.lower_path.ground_conductivity_w_mk!=actual_balance.lower_path.ground_conductivity_w_mk
                        or balance.outdoor_conditions.soil_volumetric_capacity_j_m3k!=actual_balance.outdoor_conditions.soil_volumetric_capacity_j_m3k):
                    raise ValueError('Reference ochrany přebírá doložený vystavený obvod a tepelně-fyzikální vlastnosti zeminy.')
        for role, plane in selected.by_role.items():
            balance = plane.balance
            if balance.room_temperature_c != zone_spec.design_indoor_c:
                raise ValueError(f'{zone_id}: návrhová teplota mrazírny nesouhlasí se zadáním ochranné roviny.')
            if balance.room_surface_resistance_m2k_w != UPWARD_DESIGN_SURFACE_RESISTANCE_M2K_W:
                raise ValueError(f'{zone_id}/{role}: návrhový tok vzhůru z ochranné roviny vyžaduje Rsi = 0,10 m²K/W.')
            if not math.isclose(balance.lower_path.area_m2,entry['area_m2'],rel_tol=1e-9,abs_tol=1e-7):
                raise ValueError(f'{zone_id}: plocha ochranné roviny nesouhlasí s celou podlahou.')
            construction_rsi = plane.floor_u_interior_resistance_m2k_w
            if construction_rsi is None:
                construction_rsi = balance.room_surface_resistance_m2k_w
            full_r = balance.resistance_above_plane_m2k_w + balance.lower_path.floor_resistance_m2k_w
            full_u = 1 / (full_r + construction_rsi + plane.floor_u_exterior_resistance_m2k_w)
            expected_u = entry['u_w_m2k'] if role=='actual' else norm['required_normative_u_w_m2k']
            if role != 'actual' and norm['normative_lookup'] == 'table_1_ground_floor':
                if (not math.isclose(full_r, norm['construction_resistance_m2k_w'], rel_tol=1e-9, abs_tol=1e-9)
                        or construction_rsi != norm['floor_u_interior_resistance_m2k_w']
                        or plane.floor_u_exterior_resistance_m2k_w != norm['floor_u_exterior_resistance_m2k_w']):
                    raise ValueError(f'{zone_id}/{role}: odpor vrstev a povrchové odpory referenční podlahy musí odpovídat volbě ČSN 14 8102.')
            if not math.isclose(full_u,expected_u,rel_tol=1e-9,abs_tol=1e-9):
                raise ValueError(f'{zone_id}/{role}: součet odporů nad a pod ochrannou rovinou nesouhlasí s U konstrukce.')
            sources.update((balance.source_basis.sha256,balance.lower_path.source_basis.sha256))
            sources.update(edge.source_basis.sha256 for edge in balance.lower_path.edge_insulation)
            if balance.lower_path.junction:
                sources.add(balance.lower_path.junction.source_basis.sha256)
            if balance.heater:
                sources.add(balance.heater.source_basis.sha256)
            if plane.passive_fabric:
                sources.add(plane.passive_fabric.source_basis.sha256)
                sources.update(edge.source_basis.sha256 for edge in plane.passive_fabric.edge_insulation)
            selected_climate = _with_project_climate(balance,[hour.temperature_c for hour in zone.hours[744:]])
            roles[role] = dict(surface_update=surface_update(plane), design_balance=calculate(selected_climate),
                construction_u_w_m2k=full_u, construction_u_interior_resistance_m2k_w=construction_rsi,
                room_film_counted_in_hourly_surface_only=True,
                hourly_source_locator='ISO 52016-1:2017 §6.5.7.2 and ISO 13789:2017 §9.5 Table 8, upward indoor heat flow',
                exposed_perimeter_m=balance.lower_path.exposed_perimeter_m, exposed_perimeter_basis='declared_lower_path_source',
                fixed_plane_is_explicit_model_alternative=True)
            if plane.passive_fabric:
                passive=passive_ground(plane)
                passive['characterization_audit']['temperature_reduction_equivalence']=dict(
                    source_locator='ČSN 73 0540-4:2005 H.2.2 e), (H.9), poznámka 6',
                    b_with_effective_ground_u=1.,
                    b_with_construction_u_at_same_design_temperature_difference=passive['u_ground_w_m2k']/full_u,
                    czech_cold_store_reference_application_verified=False)
                roles[role]['passive_ground']=passive
        for sha in sorted(sources):
            try:
                _original_sources(document,sha)
            except ValueError as error:
                raise ValueError(f'{zone_id}: chybí ověřitelný podklad ochranné roviny {sha}.') from error
        result[selected.element_id] = dict(zone_id=zone_id, area_m2=entry['area_m2'], roles=roles,
            **(dict(energy_accounting=account.model_dump(mode='json')) if account is not None else {}),
            energy_service_allocation_verified=False, standardized_ground_uem_verified=False)
    return result


def _with_project_climate(case, hourly_outdoor_c):
    conditions=case.outdoor_conditions
    if not isinstance(conditions,MonthlyClimate):
        return case
    means=[]
    start=0
    for count in MONTH_HOURS:
        end=start+count
        means.append(math.fsum(hourly_outdoor_c[start:end])/count)
        start=end
    if conditions.outdoor_monthly_c is not None:
        for month,(supplied,derived) in enumerate(zip(conditions.outdoor_monthly_c,means),1):
            if not math.isclose(supplied,derived,rel_tol=0.,abs_tol=1e-6):
                raise ValueError(f'Měsíc {month}: teplota podkladu C.4 nesouhlasí s průměrem použitého hodinového klimatu.')
    return case.model_copy(update={'outdoor_conditions':conditions.model_copy(update={'outdoor_monthly_c':means})})


def apply_role(raw, floors, role, bridge_delta_u):
    zones = {zone['id']: zone for zone in raw['zones']}
    for element_id, floor in floors.items():
        selected = floor['roles'].get(role)
        if selected is None:
            raise ValueError(f'{floor["zone_id"]}: chybí samostatné zadání ochranné roviny pro roli {role}.')
        zone = zones[floor['zone_id']]
        surface = next(row for row in zone['surfaces'] if row['id']==element_id)
        surface.update(selected['surface_update'])
        # The lower junction is already part of the heater-plane balance.
        # The generic room-to-outdoor floor increment would add a second path.
        remaining_bridges = zone['thermal_bridges_w_k'] - floor['area_m2']*bridge_delta_u
        if remaining_bridges < -1e-8:
            raise ValueError('Plošná obvodová vazba ochranné podlahy nesouhlasí s původní obálkou.')
        zone['thermal_bridges_w_k'] = max(0.,remaining_bridges)


def hourly_power(case, plane_to_upper_w, hourly_outdoor_c, *, include_hourly=False):
    """Combine the exact upper-boundary trace with the C.4 lower path."""
    hours = sum(MONTH_HOURS)
    if (len(plane_to_upper_w)!=hours or len(hourly_outdoor_c)!=hours
            or any(not math.isfinite(v) for v in plane_to_upper_w)
            or any(not math.isfinite(t) or not -80<=t<=80 for t in hourly_outdoor_c)):
        raise ValueError('Hodinová bilance ochranné roviny vyžaduje 8 760 konečných toků a venkovních teplot v kalendářním pořadí.')
    if not isinstance(case.outdoor_conditions,MonthlyClimate):
        return dict(available=False,reason='Roční příkon vyžaduje měsíční větev C.4 s tepelnou kapacitou zeminy.',
            hours=hours,annual_heat_to_upper_kwh=math.fsum(plane_to_upper_w)/1000,
            annual_electricity_kwh=None,hourly=None)

    lower = calculate(_with_project_climate(case,hourly_outdoor_c))
    h_junction = lower['separate_junction_conductance_w_k']
    heater = case.heater
    rows = []
    ground_series=[]
    junction_series=[]
    required_series=[]
    electric_series=[]
    negative = insufficient = start = 0
    for month, count, below in zip(range(1,13),MONTH_HOURS,lower['rows']):
        end = start + count
        outdoor = hourly_outdoor_c[start:end]
        ground_w = below['heat_to_ground_w']
        for upper_w, temperature in zip(plane_to_upper_w[start:end],outdoor):
            junction_w = h_junction*(case.plane_temperature_c-temperature)
            required_w = math.fsum((upper_w,ground_w,junction_w))
            needs_cooling = required_w < -1e-7
            exceeds_rating = heater is not None and required_w > heater.rated_thermal_power_w + 1e-7
            negative += needs_cooling
            insufficient += exceeds_rating
            electric_w = None
            if heater is not None and not (needs_cooling or exceeds_rating):
                electric_w = max(0.,required_w)/heater.electric_to_heat_efficiency
                if not math.isfinite(electric_w):
                    raise ValueError('Hodinový elektrický příkon ochranné roviny musí být konečný.')
                electric_series.append(electric_w)
            ground_series.append(ground_w)
            junction_series.append(junction_w)
            required_series.append(required_w)
            if include_hourly:
                rows.append(dict(month=month,heat_to_upper_w=upper_w,heat_to_ground_w=ground_w,
                    heat_through_junction_w=junction_w,required_plane_heat_w=required_w,electrical_input_w=electric_w))
        start = end
    return dict(available=True,method=METHOD,source_url=SOURCE_URL,source_locator=SOURCE_LOCATOR,
        input_sha256=lower['input_sha256'],hours=hours,negative_required_hours=negative,
        insufficient_power_hours=insufficient,heater_capacity_checked=heater is not None,
        lower_path_time_resolution='ISO 13370 C.4 monthly; separate inertia-free junction uses hourly outdoor temperature',
        annual_heat_to_upper_kwh=math.fsum(plane_to_upper_w)/1000,
        annual_heat_to_ground_kwh=math.fsum(ground_series)/1000,
        annual_heat_through_junction_kwh=math.fsum(junction_series)/1000,
        annual_required_plane_heat_kwh=math.fsum(required_series)/1000,
        annual_electricity_kwh=math.fsum(electric_series)/1000 if len(electric_series)==hours else None,
        hourly=rows if include_hourly else None,penb_service_and_carrier_allocation_computed=False)


def electrical_book(configuration,case,thermal,role):
    """Fresh same-role hourly auxiliary and non-EPB power from a thermal solve."""
    from .penb_refrigerated_envelope import zones

    traces=thermal['boundary_conduction_hourly_w']
    zones_by_id={zone.id:zone for zone in case.zones}
    cooling={}
    outside=[0.]*sum(MONTH_HOURS)
    floors={}
    for zid,spec in zones(configuration).items():
        floor=spec.protected_floor
        if floor is None:
            continue
        account=floor.energy_accounting
        if account is None:
            raise ValueError(f'{zid}: chybí doložené zařazení elektřiny ochranné roviny.')
        power=hourly_power(floor.by_role[role].balance,traces[floor.element_id],
            [h.temperature_c for h in zones_by_id[zid].hours[744:]],include_hourly=True)
        if power['annual_electricity_kwh'] is None:
            raise ValueError(f'{zid}/{role}: nelze zaúčtovat neuzavřenou hodinovou bilanci ochranného topení.')
        loads=[row['electrical_input_w']/1000 for row in power['hourly']]
        if account.classification=='cooling_auxiliary':
            cooling[zid]=loads
        elif account.shared_electric_bus:
            outside=[x+y for x,y in zip(outside,loads)]
        floors[floor.element_id]=dict(zone_id=zid,energy_accounting=account.model_dump(mode='json'),
            **{key:value for key,value in power.items() if key!='hourly'},
            reference_recalculated_on_its_own_thermal_trace=role!='actual')
    return dict(role=role,thermal_input_sha256=thermal['input_sha256'],
        cooling_auxiliary_by_zone_kwh=cooling,shared_non_epb_kwh=outside,floors=floors)


def calculate(case: Request):
    lower = case.lower_path
    steady = epb_ground.calculate_steady(lower)
    h_ground = steady['steady_coefficient_w_k']
    h_junction = lower.exposed_perimeter_m * lower.junction.psi_w_mk if lower.junction else 0.
    if h_ground + h_junction <= 0:
        raise ValueError('Součet zemního prostupu a samostatné tepelné vazby musí být kladný.')
    heat_to_room = (lower.area_m2 * (case.plane_temperature_c - case.room_temperature_c)
        / (case.room_surface_resistance_m2k_w + case.resistance_above_plane_m2k_w))
    outdoor = case.outdoor_conditions
    periodic = None
    if isinstance(outdoor, MonthlyClimate):
        if outdoor.outdoor_monthly_c is None:
            raise ValueError('Samostatný výpočet C.4 vyžaduje 12 doložených měsíčních teplot venkovního vzduchu.')
        outside_mean = math.fsum(t*h for t,h in zip(outdoor.outdoor_monthly_c, MONTH_HOURS)) / sum(MONTH_HOURS)
        conductivity = lower.ground_conductivity_w_mk
        depth = math.sqrt(3.15e7 * conductivity / (math.pi * outdoor.soil_volumetric_capacity_j_m3k))
        thickness = steady['equivalent_thickness_m']
        periodic = .37 * lower.exposed_perimeter_m * conductivity * math.log1p(depth / thickness)
        if lower.edge_insulation:
            operands = SimpleNamespace(edge_insulation=lower.edge_insulation, ground_conductivity_w_mk=conductivity,
                periodic_penetration_depth_m=depth, exposed_perimeter_m=lower.exposed_perimeter_m)
            alternatives = epb_ground.edge_periodic_coefficients(operands, thickness)
            periodic = min(row['coefficient_w_k'] for row in alternatives)
        ground_mean = h_ground * (case.plane_temperature_c - outside_mean)
        conditions = [(month, hours, t, ground_mean + periodic * (outside_mean - t),
                       h_junction * (case.plane_temperature_c - t))
                      for month, (hours,t) in enumerate(zip(MONTH_HOURS,outdoor.outdoor_monthly_c), 1)]
    else:
        outside_mean = None
        delta = case.plane_temperature_c - outdoor.outdoor_temperature_c
        conditions = [(None,None,outdoor.outdoor_temperature_c,h_ground * delta,h_junction * delta)]

    rows = []
    for month, hours, outside, heat_to_ground, heat_through_junction in conditions:
        required = math.fsum((heat_to_room, heat_to_ground, heat_through_junction))
        feasible = required >= 0 and (case.heater is None or required <= case.heater.rated_thermal_power_w)
        electricity_w = required / case.heater.electric_to_heat_efficiency if case.heater is not None and feasible else None
        if electricity_w is not None and not math.isfinite(electricity_w):
            raise ValueError('Vypočtený příkon protimrazové ochrany musí být konečný.')
        rows.append(dict(month=month, hours=hours, outdoor_temperature_c=outside,
            heat_to_room_w=heat_to_room, heat_to_ground_w=heat_to_ground,
            heat_through_junction_w=heat_through_junction, required_plane_heat_w=required,
            setpoint_feasible=feasible, electrical_input_w=electricity_w,
            electrical_input_kwh=electricity_w*hours/1000 if electricity_w is not None and hours is not None else None,
            balance_residual_w=math.fsum((required,-heat_to_room,-heat_to_ground,-heat_through_junction))))
    annual_balance = annual_electricity = None
    if isinstance(outdoor, MonthlyClimate):
        annual_balance = {flow.removesuffix('_w')+'_kwh': math.fsum(row[flow]*row['hours']/1000 for row in rows)
                          for flow in ('heat_to_room_w', 'heat_to_ground_w', 'heat_through_junction_w', 'required_plane_heat_w')}
        if all(row['electrical_input_kwh'] is not None for row in rows):
            annual_electricity = math.fsum(row['electrical_input_kwh'] for row in rows)
    return dict(method=METHOD, source_url=SOURCE_URL, source_locator=SOURCE_LOCATOR,
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        implementation_sha256=IMPLEMENTATION_SHA256, source_basis=case.source_basis.model_dump(mode='json'),
        heater_source_basis=case.heater.source_basis.model_dump(mode='json') if case.heater else None,
        below_plane_ground=steady, outdoor_year_mean_c=outside_mean, external_periodic_coefficient_w_k=periodic,
        separately_declared_junction=lower.junction.model_dump(mode='json') if lower.junction else None,
        separate_junction_conductance_w_k=h_junction,
        rows=rows, annual_fixed_plane_balance_kwh=annual_balance, annual_electricity_kwh=annual_electricity,
        heater_capacity_checked=case.heater is not None,
        physically_feasible_at_selected_time_resolution=all(row['setpoint_feasible'] for row in rows),
        hourly_room_coupling_computed=False, penb_service_and_carrier_allocation_computed=False, can_issue=False)
