"""Selected EN16798-15 product facts and conservative hourly state ports.

The original monthly cyclic calculator is separate. These operators consume
explicit net thermal exchanges, not a guessed generator/dispatch schedule.
CW derives sensible storage from Eq2. ICE uses Eq11–14 at a fixed linear solid
temperature gradient. PCM0 uses the magnitude of Eq15/21 at zero transition
with the explicitly disclosed physical direction of Eq10, not the conflicting
printed PCM direction labels.
The separately named general PCM enthalpy interpretation is NOT claimed to be
literal reproduction of the ambiguous printed Eq15–22.
"""
from __future__ import annotations

import hashlib
import math
import sys
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis

METHOD = 'EN16798-15:2022-selected-prescribed-hourly-state-ports-v1'
ORIGINAL_SOURCE_SHA256 = '1540746be29024d7edcef282cb6498590c6635cfef7439d4e7f447c3c2ca5688'
PAGE15_CORRECTION_HEIC_SHA256 = '8ec896b09d5ec16300c25d3132be68d9dde934acb3df19a81c5622bd10cfdd8c'
REPAIRED_SOURCE_SHA256 = '82e388c9bf0d98037f2b2a5deedd7d29023906035e4cbe7b855d18ff514f4b6b'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Number = Annotated[float, Field(strict=True, ge=-1e12, le=1e12)]
Nonnegative = Annotated[float, Field(strict=True, ge=0, le=1e12)]
Positive = Annotated[float, Field(strict=True, gt=0, le=1e12)]
Temperature = Annotated[float, Field(strict=True, ge=-60, le=100)]
Fraction = Annotated[float, Field(strict=True, ge=0, le=1)]
Identifier = Annotated[str, Field(min_length=1, max_length=100)]


class Product(Model):
    id: Identifier
    kind: Literal['STO_TYPE_CW', 'STO_TYPE_ICE', 'STO_TYPE_PCM']
    source_basis: Basis
    property_definition_basis: Basis
    location_basis: Basis
    location: Literal['CLG_STO_LOC_CND', 'CLG_STO_LOC_NC', 'CLG_STO_LOC_EXT']
    volume_l: Positive
    heat_loss_w_k: Nonnegative
    # Table5 contains separately named rho_sto_lqd and rho_lqd. Do not infer
    # that storage/transfer medium and phase material are the same substance.
    storage_liquid_density_kg_m3: Positive
    liquid_specific_heat_kwh_kgk: Positive
    phase_change_temperature_c: Annotated[float, Field(strict=True, ge=0, le=100)] | None = None
    latent_heat_kwh_kg: Annotated[float, Field(strict=True, gt=0, le=110)] | None = None
    solid_specific_heat_kwh_kgk: Positive | None = None
    phase_liquid_density_kg_m3: Positive | None = None
    solid_density_kg_m3: Positive | None = None
    crystallization_conductance_kw_k_m3: Nonnegative | None = None
    melting_conductance_kw_k_m3: Nonnegative | None = None
    maximum_ice_thickness_m: Annotated[float, Field(strict=True, gt=0, le=1)] | None = None


class ColdWaterState(Model):
    kind: Literal['cold_water_sensible']
    state_basis: Basis
    liquid_applicability_basis: Basis
    active_mass_kg: Positive
    temperature_c: Temperature
    minimum_temperature_c: Temperature
    maximum_temperature_c: Temperature

    @model_validator(mode='after')
    def temperatures(self):
        if not self.minimum_temperature_c < self.maximum_temperature_c:
            raise ValueError('Sensible storage needs an explicit positive temperature range.')
        if not self.minimum_temperature_c <= self.temperature_c <= self.maximum_temperature_c:
            raise ValueError('Initial sensible temperature is outside the explicit liquid domain.')
        return self


class IceState(Model):
    kind: Literal['ice_phase_constant_gradient']
    state_basis: Basis
    active_phase_mass_kg: Positive
    initial_solid_mass_kg: Nonnegative
    pipe_geometry_basis: Basis
    pipe_outer_diameter_m: Positive
    active_pipe_length_m: Positive
    # Same fixed gradient is used to value both initial and final ice stock.
    # Changing this temperature requires a separate sensible energy exchange.
    gradient_fluid_boundary_temperature_c: Temperature


class PCMZeroState(Model):
    kind: Literal['pcm_isothermal_zero_transition']
    state_basis: Basis
    active_phase_mass_kg: Positive
    initial_solid_mass_kg: Nonnegative


class EquilibratedTransferFluid(Model):
    """Separate Eq2 storage-medium term, not liquid PCM counted twice."""
    source_basis: Basis
    equilibrium_applicability_basis: Basis
    temperature_model: Literal['thermal_equilibrium_with_phase_material']
    volume_l: Positive
    specific_heat_kwh_kgk: Positive


class PCMEnthalpyState(Model):
    kind: Literal['uniform_pcm_enthalpy_interpretation']
    state_basis: Basis
    interpretation_basis: Basis
    active_phase_mass_kg: Positive
    temperature_c: Temperature
    liquid_fraction: Fraction
    minimum_temperature_c: Temperature
    maximum_temperature_c: Temperature
    equilibrated_transfer_fluid: EquilibratedTransferFluid | None = Field(default=None,
        exclude_if=lambda value:value is None)


State = Annotated[ColdWaterState | IceState | PCMZeroState | PCMEnthalpyState, Field(discriminator='kind')]


class Exchange(Model):
    hour: int = Field(strict=True, ge=1, le=8760)
    source_basis: Basis
    distribution_heat_removed_kwh: Nonnegative
    generator_heat_removed_kwh: Nonnegative
    tank_environment_heat_gain_kwh: Number
    generation_loop_environment_heat_gain_kwh: Number
    distribution_loop_environment_heat_gain_kwh: Number


class Trajectory(Model):
    method: Literal['EN16798-15:2022-selected-prescribed-hourly-state-ports-v1']
    source_basis: Basis
    thermal_port_boundary_basis: Basis
    zone_id: Identifier
    role: Literal['actual', 'classification', 'requirement']
    period_id: Identifier
    clock: Literal['sequential_one_hour_intervals_no_DST']
    initial_state: State
    product: Product
    exchanges: list[Exchange] = Field(min_length=1, max_length=8760)
    terminal_condition: Literal['report_prescribed_initial_state', 'require_same_state_as_initial']

    @model_validator(mode='after')
    def clock_order(self):
        first = self.exchanges[0].hour
        if [r.hour for r in self.exchanges] != list(range(first, first+len(self.exchanges))):
            raise ValueError('Storage thermal ports require one explicit continuous hourly clock.')
        return self


def product_parameters(product: Product | dict):
    p = Product.model_validate(product)
    required = (['phase_change_temperature_c', 'latent_heat_kwh_kg', 'solid_specific_heat_kwh_kgk',
                 'phase_liquid_density_kg_m3', 'solid_density_kg_m3'] if p.kind != 'STO_TYPE_CW' else [])
    if p.kind == 'STO_TYPE_ICE': required.append('maximum_ice_thickness_m')
    return dict(product=p.model_dump(mode='json'), input_sha256=_sha(p),
        volume_m3=p.volume_l/1000,
        table5_required_state_parameters_missing=[key for key in required if getattr(p, key) is None],
        source_review=_source(),
        remarks=['Table5 printed solid-specific-heat validity range-60..60 is dimensionally suspicious; negative specific heat is not accepted.',
                 'Table5 density symbols remain separate; active material mass/geometry must be independently supplied.',
                 'Crystallization/melting volumetric conductances are facts only; no unreviewed heat-transfer/controller equation consumes them.'],
        state_method_selected=False, whole_storage_method_accepted=False, can_issue=False)


def _sha(model):
    return hashlib.sha256(model.model_dump_json().encode()).hexdigest()


def _source():
    return dict(original_pdf_sha256=ORIGINAL_SOURCE_SHA256,
        corrected_printed_page=15, correction_original_photo_sha256=PAGE15_CORRECTION_HEIC_SHA256,
        repaired_pdf_sha256=REPAIRED_SOURCE_SHA256, corrected_pdf_page_1based=18,
        correction_locator='IMG_0318.HEIC printed15/Table5/Table6; supplied2026-10-29',
        reviewed_edition='ČSN EN16798-15:2022, catalogue514567, identical EN16798-15:2017',
        reviewed_pdf_pages_1based={str(printed):33-printed for printed in range(18,25)},
        reviewed_2026_11_11=dict(Eq5='min(available energy; control factor times requested delivery)',
            Eq7='Positive H times (ambient minus generator supply) times interval; no leading minus.',
            Eq8='Cold-side temperature is the supply FROM storage TO distribution, not the return.',
            PCM='Eq10 direction and Eq15–22 directions/absolute-temperature terms remain inconsistent.'),
        surrounding_equations='Readable repairedPDF printed18–24; source conflicts disclosed, no full-standard acceptance')


def _required(p, keys):
    absent = [k for k in keys if getattr(p, k) is None]
    if absent: raise ValueError('Missing applicable manufacturer/product properties: '+', '.join(absent))


def _phase_mass(p, mass, extra_volume_l=0.):
    _required(p, ['phase_liquid_density_kg_m3', 'solid_density_kg_m3'])
    liquid_volume = mass / p.phase_liquid_density_kg_m3
    solid_volume = mass / p.solid_density_kg_m3
    if max(liquid_volume, solid_volume)+extra_volume_l/1000 > p.volume_l/1000*(1+32*sys.float_info.epsilon):
        raise ValueError('Declared active phase material does not fit both phases in the sourced nominal volume.')


def _configuration(c):
    p, s = c.product, c.initial_state
    if isinstance(s, ColdWaterState):
        if p.kind != 'STO_TYPE_CW': raise ValueError('The sensible cold-water state requires a CW product.')
        if s.active_mass_kg/p.storage_liquid_density_kg_m3 > p.volume_l/1000*(1+32*sys.float_info.epsilon):
            raise ValueError('Active liquid mass exceeds the nominal product volume.')
        if p.phase_change_temperature_c is not None and s.minimum_temperature_c < p.phase_change_temperature_c:
            raise ValueError('CW sensible route cannot cross a declared freezing transition.')
        capacity = s.active_mass_kg*p.liquid_specific_heat_kwh_kgk
        lo, hi = 0., capacity*(s.maximum_temperature_c-s.minimum_temperature_c)
        energy = capacity*(s.temperature_c-s.minimum_temperature_c)
        def decode(e): return dict(temperature_c=s.minimum_temperature_c+e/capacity,
            solid_mass_kg=0., liquid_fraction=1., available_cooling_to_upper_temperature_kwh=hi-e)
        return energy, lo, hi, decode, dict(classification='Eq2_sensible_energy_plus_conservation',
            active_heat_capacity_kwh_k=capacity, phase_equations_used=False)
    _required(p, ['phase_change_temperature_c', 'latent_heat_kwh_kg', 'solid_specific_heat_kwh_kgk'])
    fluid=getattr(s,'equilibrated_transfer_fluid',None)
    _phase_mass(p, s.active_phase_mass_kg,fluid.volume_l if fluid is not None else 0.)
    if isinstance(s, IceState):
        if p.kind != 'STO_TYPE_ICE' or p.phase_change_temperature_c != 0:
            raise ValueError('Selected ICE equations require an ice product at0C transition.')
        _required(p, ['maximum_ice_thickness_m'])
        if s.gradient_fluid_boundary_temperature_c > 0:
            raise ValueError('The fixed ice gradient boundary must be at or below transition.')
        radius, thickness = s.pipe_outer_diameter_m/2, p.maximum_ice_thickness_m
        geometric_mass = p.solid_density_kg_m3*math.pi*s.active_pipe_length_m*((radius+thickness)**2-radius**2)
        max_mass = min(geometric_mass, s.active_phase_mass_kg)
        if s.initial_solid_mass_kg > max_mass:
            raise ValueError('Initial ice mass exceeds water availability or geometric ice thickness.')
        unit = p.latent_heat_kwh_kg+p.solid_specific_heat_kwh_kgk*(0-s.gradient_fluid_boundary_temperature_c)/2
        lo, hi = -max_mass*unit, 0.
        energy = -s.initial_solid_mass_kg*unit
        def decode(e):
            mass = -e/unit
            d = math.sqrt(radius**2+mass/(p.solid_density_kg_m3*math.pi*s.active_pipe_length_m))-radius
            return dict(temperature_c=0., solid_mass_kg=mass, liquid_fraction=1-mass/s.active_phase_mass_kg,
                ice_thickness_m=d, ice_mean_temperature_c=s.gradient_fluid_boundary_temperature_c/2,
                phase_cooling_energy_relative_liquid_at_transition_kwh=-e)
        return energy, lo, hi, decode, dict(classification='selected_Eq11_12_13_14_fixed_gradient_phase_only',
            effective_heat_to_melt_one_kg_kwh=unit, maximum_phase_mass_kg=max_mass,
            geometric_maximum_ice_mass_kg=geometric_mass,
            gradient_assumption='Same linear solid temperature gradient for initial/final stock; phase remains0C; no all-liquid/all-solid sensible continuation.')
    if isinstance(s, PCMZeroState):
        if p.kind != 'STO_TYPE_PCM' or p.phase_change_temperature_c != 0:
            raise ValueError('Reduced PCM phase route is restricted to transition0C; use explicitly named interpretation for other temperatures.')
        if s.initial_solid_mass_kg > s.active_phase_mass_kg:
            raise ValueError('Initial PCM solid mass exceeds the declared active material.')
        unit = p.latent_heat_kwh_kg
        lo, hi = -s.active_phase_mass_kg*unit, 0.
        energy = -s.initial_solid_mass_kg*unit
        def decode(e): return dict(temperature_c=0., solid_mass_kg=-e/unit,
            liquid_fraction=1+e/(s.active_phase_mass_kg*unit),
            phase_cooling_energy_relative_liquid_at_transition_kwh=-e)
        return energy, lo, hi, decode, dict(classification='explicit_zero_transition_isothermal_latent_balance',
            effective_heat_to_melt_one_kg_kwh=unit, maximum_phase_mass_kg=s.active_phase_mass_kg,
            sensible_crossing_supported=False, literal_printed_PCM_direction_verified=False,
            sign_interpretation='Positive net heat melts the phase, following Eq10 text and first-law thermal ports; printed PCM Eq15/21 use inconsistent direction labels even when transition is 0C.',
            source_limitation='At 0C the absolute-temperature denominator term vanishes, but this does not resolve the printed PCM sign conflict or establish the whole normative PCM method.')
    if p.kind != 'STO_TYPE_PCM': raise ValueError('The uniform PCM interpretation needs a PCM product.')
    tr, mass = p.phase_change_temperature_c, s.active_phase_mass_kg
    if not s.minimum_temperature_c <= tr <= s.maximum_temperature_c or not s.minimum_temperature_c < s.maximum_temperature_c:
        raise ValueError('PCM interpretation bounds must enclose transition and have positive temperature range.')
    if not s.minimum_temperature_c <= s.temperature_c <= s.maximum_temperature_c:
        raise ValueError('Initial PCM temperature is outside its source-declared range.')
    if s.temperature_c < tr and s.liquid_fraction != 0 or s.temperature_c > tr and s.liquid_fraction != 1:
        raise ValueError('PCM temperature and phase fraction are inconsistent.')
    cp_s, cp_l, latent = p.solid_specific_heat_kwh_kgk, p.liquid_specific_heat_kwh_kgk, p.latent_heat_kwh_kg
    if fluid is not None:
        # Eq2 distinguishes the phase material from rho_sto_med*V_sto_med*
        # Cp_sto_med. Under the explicit equilibrium model the separate
        # fluid contributes sensible capacity on BOTH sides of transition;
        # it contributes no additional PCM latent energy.
        carrier_capacity=fluid.volume_l/1000*p.storage_liquid_density_kg_m3*fluid.specific_heat_kwh_kgk
        solid_capacity=mass*cp_s+carrier_capacity
        liquid_capacity=mass*cp_l+carrier_capacity
        latent_total=mass*latent
        lo=solid_capacity*(s.minimum_temperature_c-tr)
        hi=latent_total+liquid_capacity*(s.maximum_temperature_c-tr)
        energy=(solid_capacity*(s.temperature_c-tr) if s.temperature_c<tr else
            latent_total+liquid_capacity*(s.temperature_c-tr) if s.temperature_c>tr else latent_total*s.liquid_fraction)
        def decode(e):
            if e<0:t,fraction=tr+e/solid_capacity,0.
            elif e>latent_total:t,fraction=tr+(e-latent_total)/liquid_capacity,1.
            else:t,fraction=tr,e/latent_total
            return dict(temperature_c=t,liquid_fraction=fraction,solid_mass_kg=mass*(1-fraction),
                available_cooling_to_upper_temperature_kwh=hi-e,
                transfer_fluid_temperature_c=t,transfer_fluid_sensible_enthalpy_kwh=carrier_capacity*(t-tr))
        return energy,lo,hi,decode,dict(classification='explicit_uniform_PCM_and_separate_equilibrated_transfer_fluid',
            source_equation='ČSN EN16798-15:2022 §6.5.3.3 Eq2 separate storage-medium sensible term',
            transfer_fluid_heat_capacity_kwh_k=carrier_capacity,solid_plus_fluid_heat_capacity_kwh_k=solid_capacity,
            liquid_plus_fluid_heat_capacity_kwh_k=liquid_capacity,PCM_latent_heat_capacity_kwh=latent_total,
            transfer_fluid=fluid.model_dump(mode='json'),interpretation_basis=s.interpretation_basis.model_dump(mode='json'),
            reference_enthalpy='Solid PCM and carrier fluid at transition have0; liquid PCM at transition haslatent; every sensible term usesTminusTtr.',
            literal_printed_general_PCM_equations_verified=False,
            reason='Separate sourced thermal-equilibrium interpretation; does not resolve contradictory printed PCM directions/absolute-Celsius terms or claim non-equilibrium heat transfer.')
    lo = mass*cp_s*(s.minimum_temperature_c-tr)
    hi = mass*(latent+cp_l*(s.maximum_temperature_c-tr))
    def enthalpy(t, liquid):
        return mass*(cp_s*(t-tr) if t < tr else latent+cp_l*(t-tr) if t > tr else latent*liquid)
    energy = enthalpy(s.temperature_c, s.liquid_fraction)
    def decode(e):
        h = e/mass
        if h < 0: t, fraction = tr+h/cp_s, 0.
        elif h > latent: t, fraction = tr+(h-latent)/cp_l, 1.
        else: t, fraction = tr, h/latent
        return dict(temperature_c=t, liquid_fraction=fraction, solid_mass_kg=mass*(1-fraction),
            available_cooling_to_upper_temperature_kwh=hi-e)
    return energy, lo, hi, decode, dict(classification='explicit_uniform_enthalpy_interpretation_not_literal_Eq15_22',
        interpretation_basis=s.interpretation_basis.model_dump(mode='json'),
        reference_enthalpy='Fully solid PCM attransition has0; liquid attransition haslatent; sensible terms useTminusTtr.',
        literal_printed_general_PCM_equations_verified=False,
        reason='PrintedEq15/18/21/22 contain inconsistent absolute-Celsius terms and direction labels; this separately named physical interpretation is not promoted to normative acceptance.')


def calculate_state_trajectory(request: Trajectory | dict):
    c = Trajectory.model_validate(request)
    energy, minimum, maximum, decode, method = _configuration(c)
    initial_energy = energy
    initial_state = decode(energy)
    rows = []
    for port in c.exchanges:
        gains = math.fsum([port.tank_environment_heat_gain_kwh, port.generation_loop_environment_heat_gain_kwh,
                           port.distribution_loop_environment_heat_gain_kwh])
        requested = math.fsum([port.distribution_heat_removed_kwh, gains, -port.generator_heat_removed_kwh])
        before = energy
        target = math.fsum([before, requested])
        after = min(max(target, minimum), maximum)
        limited = after != target
        applied = after-before
        # State subtraction can differ from the supplied exchange by one ulp.
        # Only actual clipping leaves an unmet thermal request. Keep numeric
        # roundoff separate rather than calling it a capacity shortfall.
        unapplied = requested-applied if limited else 0.
        residual = math.fsum([requested, -applied, -unapplied])
        budget = 64*sys.float_info.epsilon*max(1.,abs(before),abs(after),abs(requested))
        if abs(residual) > budget: raise ValueError('Cold-store thermal energy book exceeds its floating-point balance budget.')
        rows.append(dict(hour=port.hour, net_heat_requested_kwh=requested,
            net_heat_applied_to_state_kwh=applied, unapplied_net_heat_kwh=unapplied,
            state_energy_before_kwh=before, state_energy_after_kwh=after,
            stored_cooling_energy_change_kwh=-applied, energy_balance_error_kwh=residual,
            energy_balance_roundoff_budget_kwh=budget, capacity_limit_applied=limited,
            requested_exchange_is_fully_attained=not limited, state=decode(after)))
        energy = after
    cycle_budget = 64*len(rows)*sys.float_info.epsilon*max(1.,abs(initial_energy),abs(energy))
    closed = abs(energy-initial_energy) <= cycle_budget
    if c.terminal_condition == 'require_same_state_as_initial' and not closed:
        raise ValueError('Supplied hourly ports do not close the requested periodic storage state; no free initial stock or correction is introduced.')
    return dict(method=METHOD, implementation_sha256=IMPLEMENTATION_SHA256, input_sha256=_sha(c),
        product_input_sha256=_sha(c.product), source_review=_source(), zone_id=c.zone_id, role=c.role,
        period_id=c.period_id, clock=c.clock, hours=len(rows), state_method=method,
        initial_state=initial_state, terminal_state=decode(energy), hourly=rows,
        state_energy_change_kwh=energy-initial_energy,
        net_heat_applied_kwh=math.fsum(r['net_heat_applied_to_state_kwh'] for r in rows),
        net_heat_unapplied_kwh=math.fsum(r['unapplied_net_heat_kwh'] for r in rows),
        absolute_unapplied_heat_kwh=math.fsum(abs(r['unapplied_net_heat_kwh']) for r in rows),
        maximum_balance_error_kwh=max(abs(r['energy_balance_error_kwh']) for r in rows),
        maximum_balance_roundoff_budget_kwh=max(r['energy_balance_roundoff_budget_kwh'] for r in rows),
        energy_balance_within_roundoff_budget=True,
        terminal_condition=c.terminal_condition, terminal_state_is_periodic=closed,
        requested_ports_all_attained=all(r['requested_exchange_is_fully_attained'] for r in rows),
        capacity_limit_disclosure='Unapplied positive heat needs another cooling path; unapplied negative heat is rejected charging. Net limits cannot allocate curtailment among individual ports: an outer source controller must revise requested ports.',
        generator_dispatch_or_capacity_verified=False, electricity_or_room_coupling_calculated=False,
        cyclic_monthly_method_reused=False, whole_storage_method_accepted=False,
        native_vendor_parity=False, whole_PENB_accepted=False, can_issue=False)


class LossRequest(Model):
    source_basis: Basis
    product: Product
    interval_hours: Positive
    ambient_temperature_c: Temperature
    tank_temperature_c: Temperature
    generation_supply_temperature_c: Temperature
    distribution_supply_temperature_c: Temperature
    generation_loop_heat_loss_w_k: Nonnegative
    distribution_loop_heat_loss_w_k: Nonnegative


def calculate_interval_losses(request: LossRequest | dict):
    r = LossRequest.model_validate(request)
    # First-law positive convention of heat gain INTO the cold-side path.
    tank = r.product.heat_loss_w_k*(r.ambient_temperature_c-r.tank_temperature_c)*r.interval_hours/1000
    gen = r.generation_loop_heat_loss_w_k*(r.ambient_temperature_c-r.generation_supply_temperature_c)*r.interval_hours/1000
    # Printed p19 Eq8 defines this as temperature FROM storage TO the
    # cooling distribution system. A warmer return is a different port.
    dist = r.distribution_loop_heat_loss_w_k*(r.ambient_temperature_c-r.distribution_supply_temperature_c)*r.interval_hours/1000
    return dict(method='EN16798-15-selected-source-loss-ports-Eq7-9', input_sha256=_sha(r),
        heat_gain_to_tank_kwh=tank, heat_gain_to_generation_loop_kwh=gen,
        heat_gain_to_distribution_loop_kwh=dist, total_heat_gain_kwh=math.fsum([tank,gen,dist]),
        source_signed_Eq7_generation_loop_kwh=gen, source_Eq8_distribution_loop_kwh=dist,
        source_Eq9_tank_kwh=tank, source_review=_source(),
        distribution_supply_temperature_c=r.distribution_supply_temperature_c,
        sign_disclosure='Readable Czech p19 Eq7 and Eq8, and p20 Eq9, all use positive H*(ambient-cold side)*interval. Negative environmental exchange is preserved. Eq8 uses storage-to-distribution supply temperature.',
        room_heat_recovery_calculated=False, state_updated=False,
        whole_storage_method_accepted=False, can_issue=False)


class PumpRequest(Model):
    source_basis: Basis
    fluid_property_basis: Basis
    physical_owner: Literal['storage_distribution', 'storage_generation']
    electricity_boundary: Literal['separate_pump_not_already_counted_upstream']
    interval_hours: Positive
    heat_exchange_magnitude_kwh: Nonnegative
    fluid_density_kg_m3: Positive
    fluid_specific_heat_kwh_kgk: Positive
    volume_flow_m3_h: Nonnegative
    positive_temperature_difference_k: Nonnegative
    electric_power_kw: Nonnegative


def calculate_pump(request: PumpRequest | dict):
    r = PumpRequest.model_validate(request)
    thermal_power = r.fluid_density_kg_m3*r.fluid_specific_heat_kwh_kgk*r.volume_flow_m3_h*r.positive_temperature_difference_k
    if r.heat_exchange_magnitude_kwh and thermal_power == 0:
        raise ValueError('Positive pump-served heat requires a positive fluid flow and temperature difference.')
    duration = r.heat_exchange_magnitude_kwh/thermal_power if thermal_power else 0.
    if duration > r.interval_hours*(1+32*sys.float_info.epsilon):
        raise ValueError('Required pump runtime exceeds the actual interval; flow/capacity shortfall is not clamped.')
    return dict(method='EN16798-15-selected-pump-Eq23-27-magnitude-coordinates', input_sha256=_sha(r),
        physical_owner=r.physical_owner, pump_runtime_hours=duration,
        fluid_thermal_capacity_kw=thermal_power, separate_electricity_kwh=duration*r.electric_power_kw,
        source_review=_source(), source_equations=[23,24,25,26,27],
        sign_disclosure='Thermal exchange magnitude and positive fluid temperature difference are explicit; source signed-flow directions and physical pump owner are not inferred from ambiguous in/out labels.',
        generator_electricity_calculated=False, heat_recovery_to_room_calculated=False,
        whole_storage_method_accepted=False, can_issue=False)


def state_contract():
    return dict(method=METHOD, source_review=_source(), product_schema=Product.model_json_schema(),
        state_request_schema=Trajectory.model_json_schema(), loss_request_schema=LossRequest.model_json_schema(),
        pump_request_schema=PumpRequest.model_json_schema(),
        original_cyclic_method_unchanged=True,
        actual_state_boundaries=['CW explicit liquid temperature range', 'ICE fixed-gradient phase only, geometric/mass limit',
            'PCM transition0C isothermal latent balance with explicit physical sign interpretation, not literal PCM direction acceptance',
            'General uniform PCM physical enthalpy interpretation explicitly not literal/source-accepted'],
        unsupported=['Automatic charging/discharging/load-prediction control', 'Generation heat-transfer/capacity predictor from Kv coefficients',
            'Room heat recovery interpretation', 'Full normative general ice/PCM whole-storage method',
            'Automatic Czech actual/reference selection and native vendor parity'],
        printed_source_issues=['Table5 solid-specific-heat validity-60..60 is not used as permission for negative heat capacity.',
            'Eq10 has two expressions; CzechNP2 says the second is probably redundant.',
            'Eq10 positive heat decreases solid mass while PCM Eq15 labels positive heat as increasing solid mass; the direction conflict persists at transition0C.',
            'General Eq15/18/21/22 absolute-Celsius and direction inconsistencies remain disclosed; no silent source correction.'],
        whole_storage_method_accepted=False, whole_PENB_accepted=False, native_vendor_parity=False, can_issue=False)
