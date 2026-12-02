"""Explicit fictitious reference recovery for a separate annual heating case.

This is a thermal convention, not a mechanical installation or a change of
physical airflow. Infiltration is outside the eligible ventilation stream.
The annual heating convention must not be reused for an annual cooling case.
"""
import hashlib
import json
from typing import Annotated, Literal
from pydantic import Field, StrictBool, model_validator
from .models import Model
from .penb_normative import Basis

LAW_URL = 'https://e-sbirka.gov.cz/sb/2020/264?zalozka=text'
LAW_LOCATOR = 'Aktuální informativní znění od 1.9.2024; příloha 1 tabulka 1, oddíl Nucené větrání; celoroční účinnost ZZT pro výpočet měrného tepelného toku větráním: obytné 0 %, jiné než obytné 30 %; eta_H,hr,R'
VENDOR_SOURCE_SHA256 = '4e40c7eebf772550d17791af705fca564c41b2007f90c5c506f37d642f99da8e'
VENDOR_LOCATOR = 'DEKSOFT reference export 1007787, Z1: S(theta_sup_v_nat)=0.7*R(theta_sup_lea)+0.3*previous J(theta_int_a_ztc_t(3)); all8760; first row uses final annual J; no hourly heating-power gate'
CURRENT_METHOD = 'czech_annual_heating_current_coefficient_v1'
ISO_URL = 'https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210'
ISO_LOCATOR = 'ISO52016-1:2017, Czech adoption cat508210: printed77 §6.5.6.2 Eq38; printed86 §6.5.10.1 Eq61; printed87 §6.5.10.2. Root primary visual review2026-10-26.'


class ReferenceFanDesign(Model):
    nominal_flow_m3_h: float = Field(gt=0,le=1e6,strict=True,
        description='Source-declared nominal fan flow for the legal SFP denominator; never inferred from maximum hourly demand or reporting-only equipment metadata.')
    fan_count: int = Field(ge=1,le=10,strict=True)
    source_basis: Basis


class ReferenceVentilationZoneFacts(Model):
    purpose: Literal['classification', 'requirement', 'assessed_fitout']
    zone_id: str = Field(min_length=1, max_length=100)
    residential: StrictBool
    source_basis: Basis = Field(description='Source for this zone use/typology and reference-purpose binding; not a user approval of the method or a product efficiency.')
    fan_design: ReferenceFanDesign | None = Field(default=None,exclude_if=lambda value:value is None)
    combined_hourly_air_treatment_basis: Basis | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Source for the separately designed hourly reference AHU in a heated model with cooling or local humidity treatment. It does not prescribe a nominal exchanger efficiency.')
    detailed_hourly_air_treatment_basis: Basis | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Zdroj samostatné podrobné referenční jednotky a jejího hodinového ZZT pro tuto roli a mechanický průtok zóny.')


class CurrentHeatingReferenceConvention(Model):
    method: Literal['czech_annual_heating_current_coefficient_v1']
    references: dict[Literal['classification', 'requirement'],
        Annotated[dict[str, ReferenceVentilationZoneFacts], Field(min_length=1, max_length=20)]] = Field(min_length=1, max_length=2)


def contract():
    return dict(method=CURRENT_METHOD, configuration_field='reference_ventilation_convention',
        evidence_group='ventilation', legal_source=LAW_URL, legal_locator=LAW_LOCATOR,
        iso_source=ISO_URL, iso_locator=ISO_LOCATOR,
        annual_H_coefficient=dict(residential=0., nonresidential=.3,
            is_nominal_product_efficiency=False, temperature_basis='current_air'),
        reference_fan_nominal_field='references.<purpose>.<zone_id>.fan_design',
        combined_hourly_basis_field='references.<purpose>.<zone_id>.combined_hourly_air_treatment_basis',
        detailed_hourly_basis_field='references.<purpose>.<zone_id>.detailed_hourly_air_treatment_basis',
        nominal_source_required=True, profile_peak_is_not_nominal=True,
        equipment_G_is_reporting_only=True, fan_SFP_WS_m3_per_fan=1500.,
        actual_physical_flow_and_infiltration_preserved=True,
        result_proof_path='verification_scope.reference_ventilation_acceptance',
        schema=CurrentHeatingReferenceConvention.model_json_schema(),
        bounded_acceptance='mechanical_ventilation_and_annual_heating_only',
        legacy_without_explicit_selection='previous_hour_reference_and_profile_max_fan_normalization',
        whole_reference_accepted=False, can_issue=False)


def validate_configuration(configuration):
    convention = getattr(configuration, 'reference_ventilation_convention', None)
    if convention is None:
        return
    convention = CurrentHeatingReferenceConvention.model_validate(convention.model_dump(mode='python'))
    has_hourly_service = any(zone.cooling_enabled or (zone.future_fitout is not None and
        zone.future_fitout.reference_for('humidity') is not None) for zone in configuration.zones.values())
    for purpose, facts in convention.references.items():
        if set(facts) != set(configuration.zones):
            raise ValueError('Referenční H koeficient musí přesně pokrýt všechny zóny zadaného účelu.')
        for zid, fact in facts.items():
            if fact.purpose != purpose or fact.zone_id != zid or fact.residential != configuration.zones[zid].residential:
                raise ValueError('Referenční H koeficient vyžaduje shodný účel, ID a doložený obytný charakter zóny.')
            if zid in (configuration.reference_ventilation_supply_profiles or {}).get(purpose, {}) or zid in (configuration.reference_passive_balanced_heat_recovery or {}).get(purpose, {}):
                raise ValueError('Referenční H koeficient nelze zdvojit s předepsaným přívodem nebo pasivním komponentem stejného účelu a zóny.')
            use=configuration.zones[zid]
            if fact.detailed_hourly_air_treatment_basis is not None and (not use.mechanical_ventilation
                    or fact.combined_hourly_air_treatment_basis is not None):
                raise ValueError('Podrobné referenční ZZT vyžaduje vlastní mechanické větrání a právě jednu zvolenou metodu přívodu.')
            fitout=getattr(use,'future_fitout',None)
            if fact.combined_hourly_air_treatment_basis is not None and (
                    purpose=='assessed_fitout' or not use.mechanical_ventilation
                    or not has_hourly_service):
                raise ValueError('Hodinový přívod kombinované reference vyžaduje mechanickou VZT a chlazení nebo doloženou místní úpravu vlhkosti v budově.')
            future=fitout.reference_for('ventilation') if fitout else None
            count=future.fan_design.fan_count if future else use.fan_count
            if fact.fan_design is not None and (not use.mechanical_ventilation or fact.fan_design.fan_count!=count):
                raise ValueError('Jmenovitý referenční průtok patří skutečně použité mechanické větvi se shodným počtem ventilátorů; nesmí vytvořit fiktivní instalaci.')


def zone_facts(configuration, *, purpose, zone_id):
    convention = getattr(configuration, 'reference_ventilation_convention', None)
    return convention.references.get(purpose, {}).get(zone_id) if convention else None


def fan_design_for(configuration,*,purpose,zone_id):
    convention=getattr(configuration,'reference_ventilation_convention',None)
    fitout=getattr(getattr(configuration,'zones',{}).get(zone_id),'future_fitout',None)
    future=fitout.reference_for('ventilation') if fitout else None
    if convention is None:return future.fan_design if future else None
    if purpose is None:raise ValueError('Zdrojový referenční jmenovitý průtok vyžaduje výslovný účel reference.')
    validate_configuration(configuration)
    own=convention.references[purpose][zone_id].fan_design if purpose in convention.references else None
    return own if own is not None else future.fan_design if future else None


def _current_basis(facts):
    contract = dict(method=CURRENT_METHOD, legal_url=LAW_URL, legal_locator=LAW_LOCATOR,
        iso_url=ISO_URL, iso_locator=ISO_LOCATOR, facts=facts.model_dump(mode='json'),
        coefficient=1. if facts.residential else .7, regime='annual_heating_only')
    digest = hashlib.sha256(json.dumps(contract, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return Basis(title='Source-reviewed legal annual-H current conductance interpretation',
        edition='264/2020 effective2024-09-01; ISO52016-1:2017 Eq38/61', sha256=digest,
        locator='Contract digest, not a legal/standard PDF hash; '+LAW_URL+'; '+LAW_LOCATOR+'; '+ISO_URL+'; '+ISO_LOCATOR)


class AnnualHeatingReferenceRecovery(Model):
    source_basis: Basis
    calculation_regime: Literal['annual_heating_only']
    sensible_efficiency: float = Field(ge=0, le=1)
    extract_temperature_basis: Literal['current_air', 'previous_hour_air']
    coefficient_evidence: ReferenceVentilationZoneFacts | None = Field(default=None,
        exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def current_contract(self):
        facts = self.coefficient_evidence
        if facts is not None and (self.sensible_efficiency != (0. if facts.residential else .3) or
                self.extract_temperature_basis != 'current_air' or self.source_basis != _current_basis(facts)):
            raise ValueError('Zdrojově vymezený roční H koeficient nesmí změnit právní hodnotu, aktuální teplotní základ ani kontrakt zdroje.')
        return self


def current_heating_rule(facts):
    facts = ReferenceVentilationZoneFacts.model_validate(facts.model_dump(mode='python'))
    return AnnualHeatingReferenceRecovery(source_basis=_current_basis(facts),
        calculation_regime='annual_heating_only', sensible_efficiency=0. if facts.residential else .3,
        extract_temperature_basis='current_air', coefficient_evidence=facts)


def selected_rule(configuration, *, purpose, zone_id, residential):
    validate_configuration(configuration)
    convention = getattr(configuration, 'reference_ventilation_convention', None)
    if convention is not None and purpose in convention.references:
        facts = convention.references[purpose][zone_id]
        if facts.residential != residential:
            raise ValueError('Zkompilovaný charakter zóny odporuje zdroji referenčního H koeficientu.')
        return current_heating_rule(facts)
    fitout=getattr(getattr(configuration,'zones',{}).get(zone_id),'future_fitout',None)
    future=fitout.reference_for('ventilation') if fitout else None
    if future:
        return current_heating_rule(ReferenceVentilationZoneFacts(purpose=purpose,zone_id=zone_id,
            residential=residential,source_basis=future.source_basis,fan_design=future.fan_design))
    return prescribed_rule(residential=residential)


def method_attribution(model):
    if model.coefficient_evidence is None:
        return dict(legal_source_url=LAW_URL, legal_source_locator=LAW_LOCATOR,
            natural_ventilation_applicability='Explicit vendor reference convention; not established by the legal section heading alone.',
            vendor_method_source_sha256=VENDOR_SOURCE_SHA256, vendor_method_locator=VENDOR_LOCATOR)
    return dict(legal_source_url=LAW_URL, legal_source_locator=LAW_LOCATOR,
        method=CURRENT_METHOD, iso_source_url=ISO_URL, iso_source_locator=ISO_LOCATOR,
        coefficient_contract_sha256=model.source_basis.sha256,
        current_H_coefficient_source_reviewed=True, nominal_product_efficiency_assumed=False,
        effective_conductance_interpretation='H_unrecovered+(1-eta_H_hr_R)*H_eligible; current-hour Eq38 balance, not a product M5-6 model',
        natural_ventilation_applicability='Not established by this bounded equation/law review; no normative promotion.',
        natural_ventilation_applicability_verified=False, cooling_applicability_verified=False,
        document_authenticity_verified=False, whole_M5_6_accepted=False)


def coefficient_source_review(configuration, compiled):
    """Review selected operands/equation mapping; never trust a compiled flag.

    This is deliberately not acceptance of natural-reference applicability,
    a physical M5-6 installation or the complete reference calculation.
    """
    convention = getattr(configuration, 'reference_ventilation_convention', None)
    if convention is None:
        return None
    try:
        validate_configuration(configuration)
        zones = {z.id for z in compiled['actual'].zones}
        services = compiled['services']['zones']
        if zones != set(configuration.zones) or zones != set(services):
            raise ValueError('Neshodný fyzický a službový kontext referenčního H koeficientu.')
        bindings = {purpose: {zid: current_heating_rule(facts).source_basis.sha256
            for zid, facts in rows.items()} for purpose, rows in convention.references.items()}
        for rows in convention.references.values():
            if any(type(services[zid].get('residential')) is not bool or
                    services[zid]['residential'] != facts.residential for zid, facts in rows.items()):
                raise ValueError('Neshodná zkompilovaná typologie zóny.')
        return dict(method=CURRENT_METHOD, status='verified_component_for_declared_scope',
            scope='selected_annual_H_current_coefficient_equation_and_zone_facts',
            current_H_coefficient_source_reviewed=True, bindings=bindings,
            natural_ventilation_applicability_verified=False, cooling_applicability_verified=False,
            document_authenticity_verified=False, whole_M5_6_accepted=False,
            whole_reference_accepted=False, can_issue=False)
    except (ValueError, KeyError, TypeError, AttributeError):
        return dict(method=CURRENT_METHOD, status='input_context_missing',
            scope='selected_annual_H_current_coefficient_equation_and_zone_facts',
            current_H_coefficient_source_reviewed=False, bindings={},
            natural_ventilation_applicability_verified=False, cooling_applicability_verified=False,
            document_authenticity_verified=False, whole_M5_6_accepted=False,
            whole_reference_accepted=False, can_issue=False)


def prescribed_rule(*, residential):
    contract = dict(legal_url=LAW_URL, legal_locator=LAW_LOCATOR,
        vendor_sha256=VENDOR_SOURCE_SHA256, vendor_locator=VENDOR_LOCATOR,
        efficiency=0. if residential else .3,
        calculation_regime='annual_heating_only', extract_temperature_basis='previous_hour_air')
    digest = hashlib.sha256(json.dumps(contract, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return AnnualHeatingReferenceRecovery(
        source_basis=Basis(title='Authored source-mapped Czech annual-H reference ventilation contract',
            edition='264/2020 effective 2024-09-01; DEKSOFT reference export 1007787',
            sha256=digest, locator='Contract digest (not the legal PDF hash); '+LAW_URL+'; '+LAW_LOCATOR+'; '+VENDOR_LOCATOR),
        calculation_regime='annual_heating_only', sensible_efficiency=contract['efficiency'],
        extract_temperature_basis=contract['extract_temperature_basis'])


def validate_zone(zone):
    model = zone.reference_ventilation_recovery
    if model is not None and model.coefficient_evidence is not None:
        model = AnnualHeatingReferenceRecovery.model_validate(model.model_dump(mode='python'))
        if model.coefficient_evidence.zone_id != zone.id:
            raise ValueError('Zdroj referenčního H koeficientu nepatří této zóně.')
    if model is None and any(h.reference_ventilation_airflow_m3_h for h in zone.hours):
        raise ValueError('Referenční tepelná úprava větrání vyžaduje výslovnou annual-H metodu.')
    if any(h.reference_ventilation_airflow_m3_h > h.airflow_m3_h + 1e-9 for h in zone.hours):
        raise ValueError('Referenční větrání je pouze doložená část fyzického venkovního toku, bez infiltrace.')
    if model is not None and model.sensible_efficiency > 0:
        if zone.ventilation_heat_recovery is not None or any(h.mechanical_airflow_m3_h for h in zone.hours):
            raise ValueError('Fiktivní referenční ZZT nelze zdvojit s fyzickým modelem mechanické rekuperace.')


def validate_case(case):
    for zone in case.zones:
        validate_zone(zone)
    positive = any(z.reference_ventilation_recovery is not None and
        z.reference_ventilation_recovery.sensible_efficiency > 0 for z in case.zones)
    if positive and any(z.cooling_capacity_w > 0 and any(h.cooling_enabled for h in z.hours) for z in case.zones):
        raise ValueError('Referenční ZZT annual_heating_only vyžaduje samostatný roční H výpočet bez chlazení. Pro společné H/C zadejte samostatně doložený referenční přívod.')
    if positive and case.directed_airflow is not None:
        raise ValueError('Referenční ZZT a jednosměrný venkovní přívod vyžadují samostatně doložené rozdělení toků.')


def adjustment(zone, hour, previous_air_c):
    """Return (conductance to subtract, source watts), leaving physical q intact."""
    model = zone.reference_ventilation_recovery
    if model is None:
        return 0., 0.
    recovered_conductance = hour.reference_ventilation_airflow_m3_h * zone.air_capacity_wh_m3k * model.sensible_efficiency
    if model.extract_temperature_basis == 'current_air':
        return recovered_conductance, 0.
    return 0., recovered_conductance * (previous_air_c - hour.temperature_c)


def audit_rows(zones):
    return {z.id: dict(model=z.reference_ventilation_recovery.model_dump(mode='json'),
        **method_attribution(z.reference_ventilation_recovery),
        physical_airflow_changed=False, mechanical_equipment_implied=False,
        hourly_heating_power_gate=False, infiltration_recovered=False,
        eligible_annual_volume_m3=0., physical_outdoor_annual_volume_m3=0.,
        recovered_heat_kwh=0., eligible_ventilation_net_heat_kwh=0., operating_hours=0,
        full_normative_validation=False) for z in zones if z.reference_ventilation_recovery is not None}


def accumulate(audit, zone, hour, previous_air_c, current_air_c):
    model = zone.reference_ventilation_recovery
    extract = current_air_c if model.extract_temperature_basis == 'current_air' else previous_air_c
    conductance = hour.reference_ventilation_airflow_m3_h * zone.air_capacity_wh_m3k
    recovered = conductance * model.sensible_efficiency * (extract - hour.temperature_c)
    audit['eligible_annual_volume_m3'] += hour.reference_ventilation_airflow_m3_h
    audit['physical_outdoor_annual_volume_m3'] += hour.airflow_m3_h
    audit['recovered_heat_kwh'] += float(recovered) / 1000
    audit['eligible_ventilation_net_heat_kwh'] += float(conductance * (hour.temperature_c-current_air_c) + recovered) / 1000
    audit['operating_hours'] += int(hour.reference_ventilation_airflow_m3_h > 0)
