"""Explicit, source-bound hourly use profiles, separate from MPO profiles.

Controlled vendor comparisons must use the same inputs through the ordinary
geometry adapter. A declared profile never acquires normative status merely
because its shape validates or a vendor accepts it.
"""
import calendar
import hashlib
import json
from typing import Literal
from pydantic import Field, StrictBool, model_validator
from .models import Model
from .penb_normative import Basis

INDIVIDUAL_METHOD = 'CZ264-annex-5-D2-individual-typical-use'
UNOPERATED_METHOD = 'CZ264-annex-5-D2-unoperated-existing-without-design'


class Hour(Model):
    month: int = Field(ge=1, le=12)
    day: int = Field(ge=1, le=31)
    hour_ending: int = Field(ge=1, le=24)
    heating_c: float | None = Field(default=None, ge=-50, le=60)
    cooling_c: float | None = Field(default=None, ge=-50, le=80)
    air_changes_h: float = Field(default=0, ge=0, le=20)
    flow_m3_h_unit: float = Field(default=0, ge=0, le=1e6)
    occupancy_m2_person: float | None = Field(default=None, gt=0, le=1e8)
    people_sensible_w_m2: float = Field(default=0, ge=0, le=1e4)
    equipment_w_m2: float = Field(default=0, ge=0, le=1e4)
    equipment_electricity_w_m2: float | None = Field(default=None, ge=0, le=1e4,
        exclude_if=lambda value: value is None)
    lighting_usage: float = Field(default=0, ge=0, le=1)
    illuminance_lx: float = Field(default=0, ge=0, le=1e5)
    dhw_l_h_unit: float = Field(default=0, ge=0, le=1e6)
    rh_min_percent: float | None = Field(default=None, ge=0, le=100)
    rh_max_percent: float | None = Field(default=None, ge=0, le=100)
    moisture_g_h_m2: float = Field(default=0, ge=0, le=1e5)

    @model_validator(mode='after')
    def compatible(self):
        if self.heating_c is not None and self.cooling_c is not None and self.heating_c > self.cooling_c:
            raise ValueError('Profil vyžaduje teplotu vytápění nejvýše rovnou teplotě chlazení.')
        if self.air_changes_h and self.flow_m3_h_unit:
            raise ValueError('Profil nesmí současně předepisovat výměnu a průtok na osobu.')
        if self.rh_min_percent is not None and self.rh_max_percent is not None and self.rh_min_percent > self.rh_max_percent:
            raise ValueError('Minimální relativní vlhkost překračuje maximální.')
        return self


class IndividualUse(Model):
    method: Literal[INDIVIDUAL_METHOD]
    operating_hours: list[StrictBool] = Field(min_length=8760, max_length=8760)
    operating_schedule_basis: Basis
    occupancy_basis: Basis
    technical_systems_basis: Basis
    indoor_environment_basis: Basis
    ventilation_method: str = Field(min_length=15, max_length=1500)
    technical_gains_method: Literal['csn_730331_profile', 'detailed_technology_and_schedule', 'project_assumption_with_runtime']
    technical_gains_basis: Basis
    design_heating_temperature_c: float | None = Field(ge=-50, le=60)
    automatic_setback_basis: Basis | None = None

    @model_validator(mode='after')
    def has_typical_operation(self):
        if not any(self.operating_hours) or not self.ventilation_method.strip():
            raise ValueError('Individuální profil vyžaduje provozní dobu typického užívání a způsob stanovení venkovního vzduchu.')
        return self


class UnoperatedExistingUse(Model):
    method: Literal[UNOPERATED_METHOD]
    nonoperation_basis: Basis
    unavailable_design_basis: Basis
    use_assignment_basis: Basis


class Profile(Model):
    id: str = Field(pattern=r'^DECLARED:[A-Za-z0-9_.-]{1,80}$')
    label: str = Field(min_length=1, max_length=200)
    purpose: Literal['controlled_validation', 'building_specific_use']
    source_basis: Basis
    design_occupancy_m2_unit: float | None = Field(default=None, gt=0, le=1e8)
    dhw_unit: Literal['osoba', 'm2'] = 'osoba'
    hours: list[Hour] = Field(min_length=8760, max_length=8760)
    individual_use: IndividualUse | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def continuous_year(self):
        expected=[(m,d,h) for m in range(1,13)
                  for d in range(1,calendar.monthrange(2001,m)[1]+1) for h in range(1,25)]
        if any((row.month,row.day,row.hour_ending)!=slot for row,slot in zip(self.hours,expected)):
            raise ValueError('Doložený profil musí obsahovat souvislých 8760 hodin běžného roku bez změny času.')
        if self.individual_use is not None:
            if self.purpose != 'building_specific_use':
                raise ValueError('Právní volbu individuálního užívání nelze použít pro kontrolní profil.')
            required = Hour.model_fields.keys()
            for n, (hour, operating) in enumerate(zip(self.hours, self.individual_use.operating_hours), 1):
                missing = required - hour.model_fields_set
                if missing or hour.equipment_electricity_w_m2 is None:
                    raise ValueError(f'Individuální profil vyžaduje výslovné operandy v hodině {n}: '
                        + ', '.join(sorted(missing or {'equipment_electricity_w_m2'})))
                if hour.occupancy_m2_person is not None and self.design_occupancy_m2_unit is None:
                    raise ValueError(f'Individuální profil s obsazeností v hodině {n} vyžaduje návrhovou hustotu obsazenosti.')
                if hour.occupancy_m2_person is not None and not operating:
                    raise ValueError(f'Hodina {n}: obsazená zóna musí patřit do provozní doby individuálního profilu.')
        return self


def resolve(use):
    from . import penb_profiles
    profile=use.declared_profile
    if profile is None:
        return penb_profiles.expand(use.profile_id)
    if profile.id!=use.profile_id:
        raise ValueError('ID doloženého profilu nesouhlasí s přiřazením zóny.')
    return dict(id=profile.id,label=profile.label,hours=[dict(day_type=1,**h.model_dump()) for h in profile.hours],
        design_occupancy_m2_unit=profile.design_occupancy_m2_unit,dhw_unit=profile.dhw_unit,
        ventilation_unit='osoba',anomalies=['Doložený vlastní profil nemá ověřené české normové přiřazení.'],
        source=dict(kind='declared_hourly_profile',purpose=profile.purpose,payload_sha256=profile_sha256(profile),
                    basis=profile.source_basis.model_dump(mode='json'),normative_use_verified=False))


def profile_sha256(profile):
    raw=profile.model_dump(mode='json')
    return hashlib.sha256(json.dumps(raw,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def verified_individual_use(use, source):
    profile=use.declared_profile
    statutory=source.get('statutory_use') or {}
    return bool(profile is not None and profile.individual_use is not None
        and source.get('normative_use_verified') is True and statutory.get('method') == INDIVIDUAL_METHOD
        and statutory.get('original_assets') and source.get('payload_sha256') == profile_sha256(profile))


def source_matches(use, source, resolved_source):
    if source == resolved_source:
        return True
    baseline = {key: value for key, value in source.items() if key != 'statutory_use'}
    if verified_individual_use(use, source):
        baseline['normative_use_verified'] = False
    return baseline == resolved_source


def resolve_project(document, use, *, automatic_setback):
    """Bind the legal profile selection to the same project that owns the geometry."""
    from .penb_measures_proposals import _original_sources

    profile = resolve(use)
    individual = use.declared_profile.individual_use if use.declared_profile is not None else None
    fallback = use.unoperated_existing_use
    if individual is None and fallback is None:
        return profile
    if use.residential:
        raise ValueError('Volba podle přílohy 5 D.2 je určena pro jiné než obytné zóny.')
    if fallback is not None:
        from . import penb
        record = penb.input_map(document).get('purpose', {})
        purpose = record.get('value') or {}
        if (use.declared_profile is not None or record.get('status') not in penb.ACCEPTED
                or purpose.get('assessed_state') != 'existing' or purpose.get('purpose') not in {'sale_rent','renovation','other'}):
            raise ValueError('Výjimka bez projektové dokumentace vyžaduje doložený stávající stav a pojmenovaný profil ČSN.')
        bases = (fallback.nonoperation_basis, fallback.unavailable_design_basis, fallback.use_assignment_basis)
        evidence = fallback.model_dump(mode='json')
    else:
        if use.design_units is not None:
            raise ValueError('Návrhová obsazenost individuálního profilu se zadává v profilu jako plocha na osobu.')
        setpoint = individual.design_heating_temperature_c
        if use.heating_enabled != (setpoint is not None):
            raise ValueError('Individuální profil vytápěné zóny vyžaduje vlastní návrhovou teplotu vytápění.')
        if setpoint is not None:
            setback_allowed = automatic_setback and individual.automatic_setback_basis is not None
            for n, (hour, operating) in enumerate(zip(use.declared_profile.hours, individual.operating_hours), 1):
                heating = hour.heating_c
                if heating is None or (heating < setpoint and (operating or not setback_allowed)):
                    raise ValueError(f'Hodina {n}: vytápění musí držet návrhovou teplotu; útlum vyžaduje doloženou automatickou regulaci mimo provoz.')
        bases = (use.declared_profile.source_basis, individual.operating_schedule_basis, individual.occupancy_basis,
                 individual.technical_systems_basis, individual.indoor_environment_basis, individual.technical_gains_basis,
                 individual.automatic_setback_basis)
        evidence = individual.model_dump(mode='json', exclude={'operating_hours'})
        evidence['typical_operating_hours'] = sum(individual.operating_hours)
    assets = []
    for digest in sorted({basis.sha256 for basis in bases if basis is not None}):
        try:
            assets.extend(_original_sources(document, digest))
        except ValueError as error:
            raise ValueError('Typický profil zóny vyžaduje aktuální původní podklady: '+str(error)) from error
    profile['source'] = dict(profile['source'], statutory_use=dict(evidence, original_assets=assets))
    if individual is not None:
        profile['source']['normative_use_verified'] = True
        profile['anomalies'] = []
    return profile
