"""Explicit combined measures; no invented boiler, COP or insulation scenario.

Changes address declared configuration operands, never legal purpose, climate,
source acceptance, reference conventions, document flags or floor geometry.
The same source geometry is recompiled and the full coupled year is rerun.
"""
from copy import deepcopy
import math
from typing import Any
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_document import RecommendedMeasure
from .penb_assessment_models import Assessment
from .penb_alternative_solar_thermal import SolarThermalAlternative
from .penb_chp_alternative import CHPAlternativeProposal, CHPInstallationDesign

ROOTS={'constructions','surface_constructions','opening_constructions','heating',
    'heating_supply','heating_circuits','hot_water','dedicated_dhw_supply',
    'shared_heating_dhw_supply','dhw_distribution','shared_constant_gas_evidence',
    'seasonal_heat_pump_evidence','pv','cooling_eer','cooling_distribution',
    'cooling_emission','thermal_bridge_delta_u','detailed_thermal_bridges','element_shading','fixed_shading_factor',
    'whole_window_transmittance','solar_evidence','ground_slabs','ground_basements','ground_assemblies'}
ZONE_FIELDS={'lighting_hourly','lighting_regions','lighting_w_m2_lx','lighting_source_factor',
    'lighting_daylight_factor','lighting_heat_fraction','mechanical_ventilation',
    'heat_recovery_efficiency','fan_sfp_ws_m3','fan_count','infiltration_air_changes',
    'passive_balanced_heat_recovery'}


class Change(Model):
    id: str = Field(min_length=1,max_length=100)
    title: str = Field(min_length=5,max_length=1000)
    source_basis: Basis
    path: str = Field(min_length=1,max_length=400)
    value: Any

    @model_validator(mode='after')
    def allowed(self):
        parts=self.path.split('.')
        if any(not p or p.startswith('_') for p in parts):raise ValueError('Neplatná cesta opatření.')
        if parts[0]=='zones':
            if len(parts)<3 or parts[2] not in ZONE_FIELDS:raise ValueError('Opatření nesmí měnit vymezení ani účel zóny.')
        elif parts[0] not in ROOTS:raise ValueError('Toto pole není fyzikálním opatřením; nelze měnit účel, referenci ani schválení.')
        return self


class Package(Model):
    id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    changes: list[Change] = Field(max_length=100)
    chp_designs: dict[str, CHPAlternativeProposal | CHPInstallationDesign] = Field(
        default_factory=dict, max_length=1, exclude_if=lambda value: not value)
    solar_designs: dict[str, SolarThermalAlternative] = Field(
        default_factory=dict, max_length=1, exclude_if=lambda value: not value)
    measures: list[RecommendedMeasure] = Field(min_length=1,max_length=100)
    included_alternative_ids: list[str] = Field(default_factory=list,max_length=4)
    alternative_measure_ids: dict[str,list[str]] = Field(default_factory=dict,max_length=4)
    alternatives_evaluation_basis: Basis | None = None
    indoor_environment_and_cost_effectiveness_basis: Basis
    investment_czk: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    energy_prices_czk_kwh: dict[str,float] = Field(default_factory=dict)

    @model_validator(mode='after')
    def coherent(self):
        paths=[c.path for c in self.changes]
        if len(paths)!=len(set(paths)) or any(a!=b and b.startswith(a+'.') for a in paths for b in paths):
            raise ValueError('Změny se překrývají; výsledek nesmí záviset na pořadí zápisu.')
        change_ids = {c.id for c in self.changes}
        if set(self.chp_designs) & set(self.solar_designs):
            raise ValueError('Kogenerace a solární termika musejí mít samostatná ID opatření.')
        active_ids = {design.assessment_id for design in (*self.chp_designs.values(), *self.solar_designs.values())}
        if (not change_ids and not active_ids) or change_ids & active_ids:
            raise ValueError('Každé opatření potřebuje samostatnou fyzikální změnu nebo doložený návrh soustavy.')
        if len({m.id for m in self.measures})!=len(self.measures) or change_ids | active_ids != {m.id for m in self.measures}:
            raise ValueError('Každá popsaná změna musí patřit právě doloženému opatření.')
        if len(self.included_alternative_ids)!=len(set(self.included_alternative_ids)):raise ValueError('Duplicitní alternativa.')
        if set(self.alternative_measure_ids)!=set(self.included_alternative_ids):
            raise ValueError('Každá zařazená alternativa musí výslovně uvádět ID svých fyzikálních opatření.')
        for ids in self.alternative_measure_ids.values():
            if not ids or len(ids)!=len(set(ids)) or set(ids)-{m.id for m in self.measures}:
                raise ValueError('Alternativa odkazuje na neznámé nebo duplicitní opatření.')
        for ident, design in self.chp_designs.items():
            if ident != design.assessment_id or self.alternative_measure_ids.get(ident) != [ident]:
                raise ValueError('Návrh kogenerace musí patřit právě své vybrané alternativě a opatření.')
        for ident, design in self.solar_designs.items():
            if ident != design.assessment_id or self.alternative_measure_ids.get(ident) != [ident]:
                raise ValueError('Návrh solární termiky musí patřit právě své vybrané alternativě a opatření.')
        if any(isinstance(v,bool) or not math.isfinite(v) or v<0 for v in self.energy_prices_czk_kwh.values()):raise ValueError('Neplatná cena energie.')
        return self


def apply(configuration:Assessment,package:Package):
    raw=configuration.model_dump(mode='json')
    for change in package.changes:
        keys=change.path.split('.');node=raw
        for key in keys[:-1]:
            if not isinstance(node,dict) or key not in node:raise ValueError('Opatření odkazuje na neexistující operand '+change.path)
            node=node[key]
        if not isinstance(node,dict) or keys[-1] not in node and change.path!='detailed_thermal_bridges':raise ValueError('Neexistující operand opatření '+change.path)
        node[keys[-1]]=deepcopy(change.value)
    # A replacement source cannot inherit the installed heater's nameplate.
    # Keep unrelated evidence, including the domestic hot water generator.
    installed = configuration.heating
    proposed = raw['heating']
    equipment = (raw.get('document_data') or {}).get('equipment_metadata')
    if equipment and (proposed['kind'], proposed['carrier']) != (installed.kind, installed.carrier):
        equipment['generators'] = [row for row in equipment['generators'] if row['branch'] != 'heating']
    if equipment:
        for change in package.changes:
            path = change.path.split('.')
            if len(path) >= 3 and path[0] == 'zones' and path[2] in ('lighting_w_m2_lx', 'lighting_source_factor', 'lighting_regions', 'lighting_hourly'):
                before = configuration.zones[path[1]].model_dump(mode='json', include={path[2]})
                if raw['zones'][path[1]][path[2]] != before.get(path[2]):
                    equipment['lighting'].pop(path[1], None)
    return Assessment.model_validate(raw)


def reporting(package:Package,physical_sha256):
    from .penb_document import RecommendedPackage
    return RecommendedPackage(source_basis=package.source_basis,measures=package.measures,
        combined_case_key='recommended_package',combined_case_input_sha256=physical_sha256,
        included_alternative_ids=package.included_alternative_ids,
        indoor_environment_and_cost_effectiveness_basis=package.indoor_environment_and_cost_effectiveness_basis).model_dump(mode='json')


def alternatives_context(package:Package,physical_sha256,*,baseline_physical_sha256=None):
    if package.alternatives_evaluation_basis is None:return None
    return dict(scope='after_recommended_steps_1_3',source_basis=package.alternatives_evaluation_basis.model_dump(mode='json'),
        combined_case_input_sha256=physical_sha256,package_id=package.id,
        baseline_case_key='before_alternatives' if package.included_alternative_ids else 'recommended_package',
        baseline_case_input_sha256=baseline_physical_sha256 or physical_sha256,
        alternative_measure_ids=deepcopy(package.alternative_measure_ids))


def savings(actual,combined,package:Package):
    a,b=actual['systems'],combined['systems']
    carriers={k:a['carriers'].get(k,0)-b['carriers'].get(k,0) for k in set(a['carriers'])|set(b['carriers'])}
    priced=all(k in package.energy_prices_czk_kwh for k,v in carriers.items() if abs(v)>1e-8 and k not in {'ambient','onsite_solar'})
    money=math.fsum(v*package.energy_prices_czk_kwh.get(k,0) for k,v in carriers.items()) if priced else None
    return dict(heating_need_kwh=actual['thermal']['annual_heating_need_kwh']-combined['thermal']['annual_heating_need_kwh'],
        delivered_kwh=a['annual_delivered_kwh']-b['annual_delivered_kwh'],
        nonrenewable_primary_kwh=a['annual_nonrenewable_primary_kwh']-b['annual_nonrenewable_primary_kwh'],
        carrier_savings_kwh=carriers,annual_czk=money,
        simple_payback_years=package.investment_czk/money if package.investment_czk is not None and money is not None and money>0 else None,
        combination_calculated_once=True,independent_savings_added=False,technical_feasibility='source_declared_requires_review')
