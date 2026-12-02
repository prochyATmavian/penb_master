"""Opt-in prescribed passive supply-air boundary, not an M5-6 predictor.

ISO52016-1:2017 Eq61 and unnumbered §6.5.10.2 accept stream flow and
supply temperature. This module consumes explicitly supplied upstream
results. It never invents a cooling recovery efficiency, bypass schedule,
zone-temperature feedback or active-coil energy calculation.
"""
import hashlib
import json
import math
from datetime import datetime, timedelta
from typing import Annotated, Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis

METHOD = 'externally_prescribed_passive_balanced_supply'
Role = Literal['actual', 'classification_reference', 'requirement_reference']
Temperature = Annotated[float, Field(strict=True, ge=-80, le=80)]
Flow = Annotated[float, Field(strict=True, ge=0, le=1e6)]
YEAR = 8760
WARMUP = 744


class PrescribedPassiveSupplyProfile(Model):
    method: Literal['externally_prescribed_passive_balanced_supply']
    source_basis: Basis
    applicability_basis: Basis
    role: Role
    zone_id: str = Field(min_length=1, max_length=100)
    climate_sha256: str = Field(pattern=r'^[0-9a-f]{64}$',
        description='SHA256 of canonical [month,hour_ending,outdoor_temperature_c] for all8760 rows; not the original climate-file hash.')
    calendar: Literal['hourly_nonleap_2001_no_DST']
    warmup: Literal['repeat_final_744_hours']
    supply_temperature_c: list[Temperature] = Field(min_length=YEAR, max_length=YEAR)
    eligible_flow_m3_h: list[Flow] = Field(min_length=YEAR, max_length=YEAR)
    unrecovered_flow_m3_h: Flow
    passive_sensible_only: Literal[True]
    balanced_supply_extract: Literal[True]
    active_coils: Literal[False]
    humidity_treatment: Literal[False]
    adiabatic_cooling: Literal[False]
    recirculation: Literal[False]
    fan_heat_treatment: Literal['included_in_supplied_temperature_existing_fan_ledger',
                                'excluded_by_documented_boundary']
    duct_heat_transfer: Literal['none_documented']
    upstream_zone_temperature_coupling: Literal['external_prescribed_not_evaluated']
    applicability_scope: Literal['fixed_boundary_for_all_thermal_variants']
    reference_heating_recovery_efficiency: float | None = Field(default=None, ge=0, le=1, strict=True,
        description='Explicit upstream reference H parameter, not an hourly multiplier inferred from this series. Required for reference roles; forbidden for actual.')

    @model_validator(mode='after')
    def role_parameter(self):
        if (self.role == 'actual') != (self.reference_heating_recovery_efficiency is None):
            raise ValueError('Skutečný přívod nepřebírá referenční ηH; referenční profil potřebuje vlastní výslovný parametr ηH a podklad.')
        return self


def _get(row, name):
    return row[name] if isinstance(row, dict) else getattr(row, name)


def climate_signature(hours):
    """Exact ordered thermal climate/clock manifest, normalized JSON types."""
    rows = [[int(_get(h, 'month')), int(_get(h, 'hour_ending')), float(_get(h, 'temperature_c'))] for h in hours]
    return hashlib.sha256(json.dumps(rows, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def validate_binding(profile, *, zone_id, role, eligible_flow, unrecovered_flow, hours, residential=None):
    if profile.zone_id != zone_id or profile.role != role:
        raise ValueError('Profil přiváděného vzduchu patří jiné zóně nebo jinému účelu výpočtu.')
    if len(hours) != YEAR or len(eligible_flow) != YEAR:
        raise ValueError('Předepsaný přívod potřebuje přesný úplný rok8760 hodin.')
    if profile.climate_sha256 != climate_signature(hours):
        raise ValueError('Předepsaný přívod má jiný hodinový klimatický nebo časový podklad.')
    # Numerical identity of declared flows, not a physical acceptance tolerance.
    if any(not math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12) for a, b in zip(profile.eligible_flow_m3_h, eligible_flow)) or not math.isclose(profile.unrecovered_flow_m3_h, unrecovered_flow, rel_tol=1e-12, abs_tol=1e-12):
        raise ValueError('Průtok předepsaného přívodu nesouhlasí s fyzickým větráním a samostatnou infiltrací.')
    if role != 'actual' and residential is not None and profile.reference_heating_recovery_efficiency != (0. if residential else .3):
        raise ValueError('Referenční profil nemá doložený příslušný právní parametr ηH,hr,R0/30%; teploty se z něj neodvozují.')


def validate_configuration(configuration):
    """Identity/scope checks; compiled geometry supplies the final flow check."""
    refs = configuration.reference_ventilation_supply_profiles or {}
    actual_profiles = any(u.ventilation_supply_profile is not None for u in configuration.zones.values())
    if (actual_profiles or refs) and any(u.pressure_infiltration is not None for u in configuration.zones.values()):
        raise ValueError('Předepsaný pasivní přívod zatím nelze spojit s tlakovou infiltrací v žádné zóně společného případu.')
    if actual_profiles and configuration.include_gain_attribution:
        raise ValueError('Předepsaný skutečný přívod zatím nepodporuje include_gain_attribution: pro bez-ziskový přepočet chybí samostatně přepočtený upstreamHR profil; nejedná se o chybějící podklad budovy.')
    if actual_profiles and configuration.include_sensitivity:
        raise ValueError('Předepsaný skutečný přívod zatím nepodporuje include_sensitivity: změna fyzického průtoku potřebuje nový odpovídající zdrojový profil. Nastavte include_sensitivity=False pro podporovaný pevný okraj.')
    bindings = {}
    for zid, use in configuration.zones.items():
        profile = use.ventilation_supply_profile
        if profile is not None:
            if profile.zone_id != zid or profile.role != 'actual':
                raise ValueError('Skutečný profil přívodu musí přesně navazovat na ID a účel své zóny.')
            bindings.setdefault(zid, []).append(profile)
    for purpose, zones in refs.items():
        if not zones or set(zones) - set(configuration.zones):
            raise ValueError('Referenční přívod odkazuje na neznámou zónu nebo prázdný nepoužitý účel.')
        for zid, profile in zones.items():
            if profile.zone_id != zid or profile.role != purpose + '_reference':
                raise ValueError('Referenční profil přívodu musí mít samostatný správný účel a ID zóny.')
            expected = 0. if configuration.zones[zid].residential else .3
            if profile.reference_heating_recovery_efficiency != expected:
                raise ValueError('Referenční přívod vyžaduje příslušný doložený parametr ηH,hr,R0/30%.')
            bindings.setdefault(zid, []).append(profile)
    for zid, profiles in bindings.items():
        use = configuration.zones[zid]
        if not use.mechanical_ventilation:
            raise ValueError('Opt-in předepsaný pasivní přívod zatím vyžaduje skutečné nucené větrání; fiktivní přirozená reference není touto větví přijata.')
        if use.pressure_infiltration is not None or configuration.directed_airflow is not None:
            raise ValueError('Předepsaný pasivní přívod nepřebírá tlakovou ani jednosměrnou vzduchovou síť.')
        sources = [(p.source_basis.sha256, p.source_basis.locator) for p in profiles]
        if len(sources) != len(set(sources)):
            raise ValueError('Skutečný a oba referenční přívody vyžadují samostatné zdrojové vazby; vypočtené skutečné θsup se automaticky nepřebírá.')


def validate_zone(zone):
    profile = zone.ventilation_supply_profile
    if profile is None:
        return
    if len(zone.hours) != YEAR + WARMUP:
        raise ValueError('Předepsaný přívod vyžaduje8760 hodin roku a výslovných744 hodin inicializace.')
    # Calculation entry also protects callers that changed a mutable model
    # after its initial schema validation.
    profile = PrescribedPassiveSupplyProfile.model_validate(profile.model_dump(mode='python'))
    if profile.zone_id != zone.id:
        raise ValueError('Předepsaný přívod patří jiné tepelné zóně.')
    if zone.pressure_infiltration is not None or zone.ventilation_heat_recovery is not None or zone.reference_ventilation_recovery is not None or any(h.mechanical_airflow_m3_h or h.reference_ventilation_airflow_m3_h for h in zone.hours):
        raise ValueError('Předepsaný přívod nelze zdvojit s tlakovým, mechanickým ani referenčním modelem rekuperace.')
    annual = zone.hours[WARMUP:]
    if profile.climate_sha256 != climate_signature(annual):
        raise ValueError('Předepsaný přívod má jiný hodinový klimatický nebo časový podklad.')
    for n, h in enumerate(annual):
        date = datetime(2001, 1, 1) + timedelta(hours=n)
        if (h.month, h.hour_ending) != (date.month, date.hour + 1):
            raise ValueError('Přívod musí používat úplný nepřestupný hodinový kalendář bez letního času.')
    for n, h in enumerate(zone.hours):
        k = (n - WARMUP) % YEAR
        expected = profile.eligible_flow_m3_h[k] + profile.unrecovered_flow_m3_h
        if not math.isclose(h.airflow_m3_h, expected, rel_tol=1e-12, abs_tol=1e-12):
            raise ValueError('Předepsaný přívod nesouhlasí s fyzickým hodinovým průtokem zóny.')
        a = annual[k]
        if (h.month, h.hour_ending, h.temperature_c) != (a.month, a.hour_ending, a.temperature_c):
            raise ValueError('Inicializace přívodu musí přesně opakovat posledních744 hodin téhož roku.')


def validate_case(case):
    present=any(z.ventilation_supply_profile is not None for z in case.zones)
    if present and (case.directed_airflow is not None or any(z.pressure_infiltration is not None for z in case.zones)):
        raise ValueError('Předepsaný přívod a tlaková/jednosměrná síť nemají společně ověřené rozdělení proudů.')
    for zone in case.zones:
        validate_zone(zone)


def forcing(zone, hour, n):
    profile = zone.ventilation_supply_profile
    if profile is None:
        return 0.
    k = (n - WARMUP) % YEAR
    return profile.eligible_flow_m3_h[k] * zone.air_capacity_wh_m3k * (profile.supply_temperature_c[k] - hour.temperature_c)


def audit_rows(zones):
    return {z.id: dict(method=METHOD, role=z.ventilation_supply_profile.role,
        source_basis=z.ventilation_supply_profile.source_basis.model_dump(mode='json'),
        applicability_basis=z.ventilation_supply_profile.applicability_basis.model_dump(mode='json'),
        climate_sha256=z.ventilation_supply_profile.climate_sha256,
        reference_heating_recovery_efficiency=z.ventilation_supply_profile.reference_heating_recovery_efficiency,
        reference_parameter_declared_not_series_verified=z.ventilation_supply_profile.role!='actual',
        conditional_boundary=True, predictive_M5_6=False, upstream_zone_coupling_performed=False,
        fixed_boundary_for_all_thermal_variants=True, automatic_measures_are_conditional=True,
        physical_airflow_changed=False, physical_Hve_changed=False, infiltration_recovered=False,
        forcing_is_internal_gain=False, hourly_heat_power_gate=False, active_coil_energy_added=False,
        fan_electricity_owner='existing_ventilation_service_once',
        fan_heat_treatment=z.ventilation_supply_profile.fan_heat_treatment,
        warmup='repeat_final_744_hours', hours=0, eligible_annual_volume_m3=0.,
        signed_supply_forcing_kwh=0., eligible_ventilation_net_heat_kwh=0.,
        unrecovered_ventilation_net_heat_kwh=0.,
        limitation='Externally prescribed passive sensible boundary only; upstream controls, bypass and zone-temperature feedback are not predicted or independently accepted.',
        full_normative_validation=False) for z in zones if z.ventilation_supply_profile is not None}


def accumulate(audit, zone, hour, n, current_air_c):
    profile = zone.ventilation_supply_profile
    k = (n - WARMUP) % YEAR
    flow = profile.eligible_flow_m3_h[k]
    audit['hours'] += 1
    audit['eligible_annual_volume_m3'] += flow
    audit['signed_supply_forcing_kwh'] += forcing(zone, hour, n) / 1000
    audit['eligible_ventilation_net_heat_kwh'] += flow * zone.air_capacity_wh_m3k * (profile.supply_temperature_c[k] - current_air_c) / 1000
    audit['unrecovered_ventilation_net_heat_kwh'] += profile.unrecovered_flow_m3_h * zone.air_capacity_wh_m3k * (hour.temperature_c - current_air_c) / 1000


def contract():
    return dict(method=METHOD, configuration_paths=dict(
        actual='zones.<zone_id>.ventilation_supply_profile',
        reference='reference_ventilation_supply_profiles.<classification|requirement>.<zone_id>'),
        roles=['actual','classification_reference','requirement_reference'],
        required_inputs=['source_basis','applicability_basis','role','zone_id','climate_sha256',
            'calendar','warmup','supply_temperature_c[8760]','eligible_flow_m3_h[8760]',
            'unrecovered_flow_m3_h','explicit_passive_scope','fan_heat_treatment',
            'applicability_scope=fixed_boundary_for_all_thermal_variants'],
        calendar='hourly_nonleap_2001_no_DST',warmup='repeat_final_744_hours',
        climate_signature='SHA256 of canonical ordered [integer month,integer hour_ending,float outdoor_temperature_c]; not a full weather-file/EPW/solar dependency lock.',
        flow_convention='Exact existing compiled physical m3/h, with separate unrecovered infiltration; no second supply-temperature or altitude volume correction.',
        reference_profiles_per_zone_maximum=2,reference_temperatures_inherited_from_actual=False,
        actual_scalar_recovery='Explicit profile branch replaces the former scalar thermal correction; it is never multiplied again.',
        reference_heating_parameter='Explicit source-declared eta_H,hr,R0 residential /0.3 nonresidential; neither a cooling eta nor a derived profile multiplier.',
        thermal_equation='Hve_eligible*(theta_supply-theta_outdoor) is a separate signed ventilation RHS forcing; physical q and Hve are preserved.',
        infiltration_recovered=False,fan_energy_owner='existing ventilation service, once; no new fan energy inferred from temperature',
        unsupported=['active coils','humidity/adiabatic treatment','recirculation','pressure/directed networks',
            'natural reference recovery','actual profile with include_gain_attribution or include_sensitivity'],
        automatic_measures='Explicitly conditional fixed boundary for all thermal variants; upstream recovery/return temperatures are not recomputed.',
        conditional_boundary=True,predictive_M5_6=False,upstream_zone_coupling_performed=False,
        legacy_none_inputs_preserved=True,full_czech_penb_validated=False,can_issue=False)
