"""Isolated electric-steam humidity contract; independent actual/reference roles.

ISO52016 moisture effects, an electric humidifier's useful output/input
boundary, source-prescribed AHU air and source-prescribed room heat are
different ports. This module never allocates a whole AHU to humidity.
"""
import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis
from . import penb_humidity_path as moisture


Role = Literal['actual', 'classification_reference', 'requirement_reference']
REFERENCE_HUMIDIFICATION_GENERATION_EFFICIENCY = .70
REFERENCE_DEHUMIDIFICATION_GENERATION_EFFICIENCY = .65
REFERENCE_MOISTURE_RECOVERY_EFFICIENCY = .20
A82_ELECTRIC_STEAM_EFFICIENCY = .86


class ActualTypicalElectricSteam(Model):
    method: Literal['CSN730331-A82-electric-electrode-resistance']
    role: Literal['actual']
    technology: Literal['electric_electrode_or_resistance_steam']
    applicability_basis: Basis


class ActualDocumentedElectricSteam(Model):
    method: Literal['documented-electric-steam-generation-efficiency']
    role: Literal['actual']
    technology: Literal['electric_electrode_or_resistance_steam']
    generation_efficiency: float = Field(gt=0, le=1)
    source_basis: Basis


class ReferenceElectricSteam(Model):
    method: Literal['264-2020-Annex1-Table1-electric-steam-reference']
    role: Literal['classification_reference', 'requirement_reference']
    technology: Literal['electric_electrode_or_resistance_steam']
    # The first branch has its own explicitly selected electric carrier scope.
    carrier_selection_basis: Basis


Performance = Annotated[ActualTypicalElectricSteam | ActualDocumentedElectricSteam | ReferenceElectricSteam,
                        Field(discriminator='method')]


class ActualRecoveryBoundary(Model):
    method: Literal['source-prescribed-actual-moisture-recovery-boundary']
    role: Literal['actual']
    applied_moisture_recovery_efficiency: float = Field(ge=0, le=1)
    before_steam_humidity_ratio_kg_kg: moisture.Ratio
    source_basis: Basis


class ReferenceRecoveryBoundary(Model):
    method: Literal['source-prescribed-reference-moisture-recovery-boundary']
    role: Literal['classification_reference', 'requirement_reference']
    applied_moisture_recovery_efficiency: Literal[.20]
    before_steam_humidity_ratio_kg_kg: moisture.Ratio
    source_basis: Basis


Recovery = Annotated[ActualRecoveryBoundary | ReferenceRecoveryBoundary, Field(discriminator='method')]


class DirectEN16798SteamEnergy(Model):
    method: Literal['EN16798-Eq82-direct-delivered-steam-input']


class SourceDeclaredRatio(Model):
    method: Literal['source-declared-useful-output-to-electricity-input-ratio']
    useful_output_definition: Literal['ISO52016-produced-steam-latent-effect', 'EN16798-produced-steam-vapour-energy']
    input_definition: Literal['generator_electricity_including_declared_integrated_auxiliaries']
    # A82 alone contains a typical eta, not this useful-output/input definition.
    definition_basis: Basis


EnergyMethod = Annotated[DirectEN16798SteamEnergy | SourceDeclaredRatio, Field(discriminator='method')]


class Auxiliary(Model):
    component_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    power_w: float = Field(ge=0, le=1e7)
    hourly_operation_fraction: float = Field(ge=0, le=1)
    accounting: Literal['included_in_generation_input', 'separate_humidity_electricity', 'existing_external_energy_ledger']
    external_ledger_id: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode='after')
    def accounting_boundary(self):
        if (self.accounting == 'existing_external_energy_ledger') != (self.external_ledger_id is not None):
            raise ValueError('An externally accounted auxiliary needs exactly its existing energy ledger id.')
        return self


class PrescribedAirBoundary(Model):
    method: Literal['conventional-AHU-isothermal-steam-source-prescribed-supply-air']
    role: Role
    zone_id: str = Field(min_length=1, max_length=100)
    hour: int = Field(ge=1, le=8760)
    flow_scope: Literal['single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split',
        'central_shared_all_outdoor_balanced_no_duct_leakage_or_exchange']
    steam_stage_temperature_c: moisture.Temperature
    final_zone_supply_temperature_c: moisture.Temperature
    source_basis: Basis
    # Generator electrical losses are not an automatically inferred room gain.
    additional_room_sensible_gain_w: float | None = Field(default=None, ge=-1e7, le=1e7)
    room_sensible_gain_source: Basis | None = None

    @model_validator(mode='after')
    def room_port(self):
        if (self.additional_room_sensible_gain_w is None) != (self.room_sensible_gain_source is None):
            raise ValueError('A prescribed room sensible gain and its source must be supplied together.')
        return self


class ElectricSteamHour(Model):
    role: Role
    interval_seconds: Literal[3600] = 3600
    generator_component_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    actual_moisture: moisture.ActualZoneHour
    performance: Performance
    energy_method: EnergyMethod | None = None
    moisture_recovery: Recovery
    air_boundary: PrescribedAirBoundary
    auxiliaries: list[Auxiliary] = Field(max_length=100)
    generator_accounting: Literal['standalone_humidity_generator_excludes_other_AHU_energy']

    @model_validator(mode='after')
    def routes(self):
        if self.actual_moisture.actual_recirculated_return is not None:
            raise ValueError('Recirculated steam needs its own source-bound total-flow and upstream recovery/mixing energy composition; the all-outdoor steam adapter cannot infer it.')
        if self.actual_moisture.treatment != 'central':
            raise ValueError('This branch supports conventional central AHU steam, not a local room device.')
        if any(p.role != self.role for p in (self.performance, self.moisture_recovery, self.air_boundary)):
            raise ValueError('Actual and reference roles must have their own performance, recovery and air boundaries.')
        h = self.actual_moisture.boundary
        if (h.zone_id, h.hour) != (self.air_boundary.zone_id, self.air_boundary.hour):
            raise ValueError('The prescribed air boundary belongs to another zone or hour.')
        ids = [a.component_id for a in self.auxiliaries]
        if len(set(ids)) != len(ids):
            raise ValueError('An auxiliary component can be accounted only once.')
        if self.generator_component_id in ids:
            raise ValueError('Generator and auxiliary subcomponents need distinct accounting identities.')
        before = self.moisture_recovery.before_steam_humidity_ratio_kg_kg
        after = self.actual_moisture.actual_mechanical_supply_humidity_ratio_kg_kg
        if after < before:
            raise ValueError('The electric steam stage cannot remove water.')
        for temp in (self.air_boundary.steam_stage_temperature_c, self.air_boundary.final_zone_supply_temperature_c):
            if after > moisture.humidity_ratio(temp, 100., 101325.) + 1e-12:
                raise ValueError('The prescribed steam/zone supply state is supersaturated; a phase model is required.')
        return self


def efficiency(performance: Performance):
    """Return only the explicit role-bound parameter, not an energy calculation."""
    if not isinstance(performance, (ActualTypicalElectricSteam, ActualDocumentedElectricSteam, ReferenceElectricSteam)):
        raise ValueError('A role-bound electric steam performance model is required.')
    p = type(performance).model_validate_json(performance.model_dump_json())
    if isinstance(p, ActualTypicalElectricSteam):
        return A82_ELECTRIC_STEAM_EFFICIENCY
    if isinstance(p, ActualDocumentedElectricSteam):
        return p.generation_efficiency
    if isinstance(p, ReferenceElectricSteam):
        return REFERENCE_HUMIDIFICATION_GENERATION_EFFICIENCY
    raise ValueError('Unsupported steam performance model.')


def auxiliary_ledger(auxiliaries: list[Auxiliary]):
    """Declared one-hour auxiliary electricity, grouped by accounting boundary."""
    checked = [Auxiliary.model_validate_json(a.model_dump_json()) for a in auxiliaries]
    if len({a.component_id for a in checked}) != len(checked):
        raise ValueError('An auxiliary component can be accounted only once.')
    rows = [dict(component_id=a.component_id, accounting=a.accounting, external_ledger_id=a.external_ledger_id,
                 electricity_kwh=a.power_w * a.hourly_operation_fraction / 1000) for a in checked]
    totals = {boundary: math.fsum(r['electricity_kwh'] for r in rows if r['accounting'] == boundary)
              for boundary in ('included_in_generation_input', 'separate_humidity_electricity', 'existing_external_energy_ledger')}
    return dict(rows=rows, totals_by_accounting_boundary_kwh=totals,
                additive_humidity_electricity_kwh=totals['separate_humidity_electricity'])


def calculate(case: ElectricSteamHour):
    """One-hour source-bound electric humidity ledger, never whole-AHU energy.

    Direct EN Eq82 is already carrier input. A ratio is a separate, explicitly
    source-declared boundary; A82/law eta alone does not define its numerator.
    ISO and EN water-flow/enthalpy conventions remain individually visible.
    """
    c = ElectricSteamHour.model_validate_json(case.model_dump_json())
    h = c.actual_moisture.boundary
    actual = moisture.zone_actual(c.actual_moisture)
    xe = actual['outdoor_humidity_ratio_kg_kg']
    before = c.moisture_recovery.before_steam_humidity_ratio_kg_kg
    after = c.actual_moisture.actual_mechanical_supply_humidity_ratio_kg_kg
    rho_iso = actual['density_kg_m3']
    rho_en = 1.204 * (1 - .00651 * h.site_altitude_m / 293.) ** 4.255
    iso_steam = rho_iso * h.mechanical_flow_m3_h * (after - before)
    en_steam = rho_en * h.mechanical_flow_m3_h * (after - before)
    upstream_water = rho_iso * h.mechanical_flow_m3_h * (before - xe)
    total_iso_water = rho_iso * h.mechanical_flow_m3_h * (after - xe)
    iso_useful = iso_steam * moisture.ISO_EVAPORATION_J_KG / 3.6e6
    en_useful = en_steam * moisture.AHU_EVAPORATION_KWH_KG
    eta = efficiency(c.performance)
    aux = auxiliary_ledger(c.auxiliaries)
    requirements = []
    generator = None
    ratio_useful = None
    conversion_loss = None
    applied_eta = None
    if c.energy_method is None:
        requirements.append(dict(code='humidity.generator_useful_output_input_boundary', scope='building_input',
            required='Select direct EN16798 Eq82 carrier input, or supply a documented useful-output/input ratio definition. A82/law eta alone is insufficient.',
            acceptance='The source names the useful numerator, electricity input boundary and auxiliary inclusion; no division of already-delivered Eq82 input.'))
    elif isinstance(c.energy_method, DirectEN16798SteamEnergy):
        if c.role == 'actual':
            generator = en_useful
        else:
            requirements.append(dict(code='humidity.reference_generation_efficiency_boundary', scope='building_input',
                required='Provide the role-specific source-declared ratio boundary for reference eta0.70.',
                acceptance='The standalone direct Eq82 input is not divided again by reference eta; a source-defined alternative must apply the law parameter to its own useful numerator.'))
    else:
        ratio_useful = iso_useful if c.energy_method.useful_output_definition == 'ISO52016-produced-steam-latent-effect' else en_useful
        generator = ratio_useful / eta
        conversion_loss = generator - ratio_useful
        applied_eta = eta
    integrated_aux = aux['totals_by_accounting_boundary_kwh']['included_in_generation_input']
    if generator is not None and integrated_aux > generator + 1e-12:
        raise ValueError('Declared integrated auxiliary energy exceeds the complete generator electricity input.')
    room_gain = c.air_boundary.additional_room_sensible_gain_w
    if room_gain is None:
        requirements.append(dict(code='humidity.room_sensible_boundary', scope='building_input',
            required='Provide the additional room sensible gain/loss with source, or a source documenting zero transfer for this conventional AHU boundary.',
            acceptance='No generation conversion loss or electricity is silently assigned to the room or silently assumed absent.'))
    total_electricity = generator + aux['additive_humidity_electricity_kwh'] if generator is not None else None
    return dict(role=c.role, zone_id=h.zone_id, hour=h.hour, interval_seconds=3600,
        accounting_identity=dict(service='humidity', role=c.role, zone_id=h.zone_id, hour=h.hour,
            generator_component_id=c.generator_component_id),
        scope='electric electrode/resistance steam; conventional central AHU isothermal vapour stage',
        energy_method=c.energy_method.method if c.energy_method else None,
        energy_definition_basis=(c.energy_method.definition_basis.model_dump(mode='json')
            if isinstance(c.energy_method, SourceDeclaredRatio) else None),
        performance_parameter=dict(method=c.performance.method, generation_efficiency=eta, applied_efficiency=applied_eta),
        moisture_recovery=dict(method=c.moisture_recovery.method,
            applied_parameter=c.moisture_recovery.applied_moisture_recovery_efficiency,
            upstream_state_calculation='source_prescribed_not_predicted_from_parameter_here',
            source_basis=c.moisture_recovery.source_basis.model_dump(mode='json')),
        water_ledger=dict(iso_total_central_signed_kg=total_iso_water,
            iso_upstream_moisture_transfer_kg=upstream_water, iso_generated_steam_kg=iso_steam,
            iso_split_residual_kg=total_iso_water - upstream_water - iso_steam,
            en16798_generated_steam_kg=en_steam,
            density_iso_kg_m3=rho_iso, density_en16798_kg_m3=rho_en,
            cross_standard_dry_mass_identity='not_asserted; same volumetric flow, separate prescribed densities'),
        latent_ledger=dict(iso_generated_steam_effect_kwh=iso_useful,
            iso_total_system_latent_effect_kwh=actual['actual_system_latent_effect_kwh'],
            en16798_generated_steam_vapour_energy_kwh=en_useful,
            ratio_useful_output_kwh=ratio_useful),
        generator_electricity_kwh=generator, generation_conversion_loss_kwh=conversion_loss,
        auxiliary_ledger=aux, humidity_delivered_energy_by_carrier_kwh={'electricity': total_electricity} if total_electricity is not None else None,
        separately_known_humidity_auxiliary_electricity_kwh=aux['additive_humidity_electricity_kwh'],
        room_boundary=dict(steam_stage_temperature_change_k=0.,
            final_supply_air_temperature_c=c.air_boundary.final_zone_supply_temperature_c,
            additional_room_sensible_gain_w=room_gain,
            sensible_source=c.air_boundary.room_sensible_gain_source.model_dump(mode='json') if c.air_boundary.room_sensible_gain_source else None,
            generator_loss_to_room_assignment='not_inferred'),
        actual_zone=actual, requirements=requirements,
        alternative_path_accounting='This generator/stage is counted once; do not also post the air_treatment Eq82 steam ledger for the same stage.',
        excluded_energy='Other AHU heating, cooling, fan and existing external auxiliary ledgers are not posted to humidity here.')
