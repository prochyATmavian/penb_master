"""Explicit decree264 requirements, separate from classification and physics.

Section6(2) is (primary AND Uem) OR (delivered AND Uem) OR
(all changed envelope elements AND all changed technical systems).
Section6(3) switches an extension to the whole-building new-building route
when the final energy-reference area is at least2.5 times the original area.
Changed-item limits are explicit sourced inputs, never invented defaults.
"""
import math
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_changed_equipment_rating import EquipmentRating
from .penb_normative import Basis,DECREE_URL
from .penb_reference_values import ChangedWallMass, round_changed_element_u

PRIMARY_SOURCE_URL='https://www.e-sbirka.cz/sb/2020/264'
CHANGED_PURPOSES=('major_change','other_change')
INDICATORS=('nonrenewable_primary','delivered','mean_u')


class ChangeScope(Model):
    source_basis:Basis
    original_energy_reference_area_m2:float=Field(gt=0)
    resulting_energy_reference_area_m2:float=Field(gt=0)


class ChangedElementRequirement(Model):
    id:str=Field(min_length=1,max_length=100)
    actual_u_w_m2k:float=Field(gt=0)
    reference_u_w_m2k:float=Field(gt=0)
    actual_basis:Basis
    reference_basis:Basis
    wall_mass:ChangedWallMass|None=Field(default=None,exclude_if=lambda value:value is None)


class ChangedSystemCriterion(Model):
    id:str=Field(min_length=1,max_length=100)
    indicator:str=Field(min_length=1,max_length=200)
    unit:str=Field(min_length=1,max_length=100)
    actual:float=Field(ge=0)
    reference_minimum:float=Field(gt=0)
    actual_basis:Basis
    reference_basis:Basis
    equipment_rating:EquipmentRating|None=Field(default=None,exclude_if=lambda value:value is None)


class ChangedSystemRequirement(Model):
    id:str=Field(min_length=1,max_length=100)
    all_applicable_criteria_included:Literal[True]
    criteria:list[ChangedSystemCriterion]=Field(min_length=1,max_length=1000)

    @model_validator(mode='after')
    def unique_criteria(self):
        if len(self.criteria)!=len({row.id for row in self.criteria}):
            raise ValueError('Kritéria jedné měněné soustavy mají duplicitní identifikátory.')
        return self


class ChangedRequirements(Model):
    """Complete explicit inventory, including an explicit empty category."""
    source_basis:Basis
    all_changed_items_included:Literal[True]
    changed_element_ids:list[str]=Field(max_length=10000)
    changed_system_ids:list[str]=Field(max_length=10000)
    elements:list[ChangedElementRequirement]=Field(max_length=10000)
    systems:list[ChangedSystemRequirement]=Field(max_length=10000)

    @model_validator(mode='after')
    def exact_inventory(self):
        for ids,rows,label in [(self.changed_element_ids,self.elements,'prvků'),
                               (self.changed_system_ids,self.systems,'soustav')]:
            if any(not isinstance(i,str) or not i.strip() or len(i)>100 for i in ids):
                raise ValueError('Inventář měněných '+label+' má neplatný identifikátor.')
            if len(ids)!=len(set(ids)) or len(rows)!=len({r.id for r in rows}):
                raise ValueError('Inventář nebo posudky měněných '+label+' mají duplicitní identifikátory.')
            if set(ids)!={r.id for r in rows}:
                raise ValueError('Posudky musí přesně pokrýt všechny nové a měněné položky inventáře '+label+'.')
        if not self.changed_element_ids and not self.changed_system_ids:
            raise ValueError('Prázdný inventář nemůže splnit větev měněných prvků a soustav.')
        return self


class Route(Model):
    method:Literal['CZ264:2024-explicit-requirement-route']
    source_basis:Basis
    purpose:Literal['existing_sale_or_rent','new_building_from_2022','major_change','other_change']
    exemptions_claimed:Literal[False]
    change:ChangeScope|None=None
    changed_requirements:ChangedRequirements|None=None

    @model_validator(mode='after')
    def applicable_change(self):
        if self.purpose in CHANGED_PURPOSES:
            if self.change is None:
                raise ValueError('Změna dokončené budovy vyžaduje doloženou původní a výslednou energeticky vztažnou plochu.')
        elif self.change is not None or self.changed_requirements is not None:
            raise ValueError('Podklady změny patří pouze k výslovnému režimu změny dokončené budovy.')
        return self


def reference_contract(route,*,requested_regime=None):
    """Deterministic requirement reference; classification always stays NZEB.

    The optional caller regime is checked, never used to override section6.
    The surrounding assessment must compare its separately computed
    requirement inputs/results to this contract, not classification outputs.
    """
    route=Route.model_validate(route.model_dump() if isinstance(route,Route) else route)
    applicable=route.purpose!='existing_sale_or_rent'
    ratio=None
    if route.purpose in CHANGED_PURPOSES:
        before=route.change.original_energy_reference_area_m2
        after=route.change.resulting_energy_reference_area_m2
        ratio=after/before
        # Compare the physical areas directly; no arbitrary boundary tolerance.
        extension_as_new=after>=2.5*before
        regime='nzeb_2022' if extension_as_new else 'existing_or_changed'
        evaluation='new_building' if extension_as_new else 'changed_building_alternatives'
        locator='§6(3) and §6(1)' if extension_as_new else '§6(2)(a) OR (b) OR ((c) AND (d)); §6(3)'
    elif applicable:
        extension_as_new=False;regime='nzeb_2022';evaluation='new_building';locator='§6(1)'
    else:
        extension_as_new=False;regime=None;evaluation='not_applicable';locator='§6; existing sale/rent only'
    if requested_regime is not None and requested_regime!=regime:
        raise ValueError('Zvolený referenční režim odporuje účelu a rozšíření podle §6; nelze zaměnit fR=0,7 a fR=1.')
    return dict(purpose=route.purpose,requirement_applicable=applicable,
        requirement_regime=regime,envelope_reduction_factor=(.7 if regime=='nzeb_2022' else 1.) if applicable else None,
        thermal_bridge_delta_u_w_m2k=(.014 if regime=='nzeb_2022' else .02) if applicable else None,
        classification_regime='nzeb_2022',classification_envelope_reduction_factor=.7,
        evaluation=evaluation,expansion_ratio=ratio,extension_requires_new_building=extension_as_new,
        source_locator=locator,source_url=PRIMARY_SOURCE_URL,
        source_basis=route.source_basis.model_dump(mode='json'),
        independently_verified_energy_methods=False,can_issue=False)


def _whole_building_checks(indicators):
    if not isinstance(indicators,dict):raise ValueError('Požadavek vyžaduje vlastní ukazatele referenčního výpočtu.')
    rows={}
    missing=[]
    for key in INDICATORS:
        if key not in indicators:
            missing.append(key);continue
        value=indicators[key]
        if not isinstance(value,dict) or 'actual' not in value or 'reference' not in value:
            raise ValueError('Neúplný skutečný nebo referenční ukazatel '+key+'.')
        actual,maximum=value['actual'],value['reference']
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in [actual,maximum]):
            raise ValueError('Ukazatele požadavku musí být konečná čísla: '+key+'.')
        if maximum<0 or key!='nonrenewable_primary' and actual<0:
            raise ValueError('Ukazatel požadavku má nepřípustnou zápornou hodnotu: '+key+'.')
        rows[key]=dict(indicator=key,actual=actual,maximum=maximum,satisfied=actual<=maximum)
    return rows,missing


def _branch(id_,keys,rows):
    absent=[key for key in keys if key not in rows]
    checks=[rows[key] for key in keys if key in rows]
    # A known failure is decisive for an AND branch even if other inputs
    # remain missing; a pass always needs every member of this branch.
    satisfied=False if any(not r['satisfied'] for r in checks) else None if absent else True
    return dict(id=id_,complete=not absent,satisfied=satisfied,checks=checks,missing_indicators=absent)


def _component_branch(requirements, refrigerated_ids):
    if requirements is None:
        return dict(id='changed_elements_and_systems',complete=False,satisfied=None,checks=[],
            missing_inputs=['changed_requirements.complete_inventory_and_sourced_criteria'],
            source_locator='§6(2)(c) AND (d)')
    rows=[]
    for item in requirements.elements:
        wall_evidence = {'wall_mass': item.wall_mass.model_dump(mode='json')} if item.wall_mass else {}
        assessed_u = item.actual_u_w_m2k if item.id in refrigerated_ids else round_changed_element_u(item.actual_u_w_m2k)
        raw_u = {'unrounded_actual': item.actual_u_w_m2k} if assessed_u != item.actual_u_w_m2k else {}
        rows.append(dict(kind='envelope_element',id=item.id,indicator='thermal_transmittance',
            unit='W/(m²K)',actual=assessed_u,maximum=item.reference_u_w_m2k,
            satisfied=assessed_u<=item.reference_u_w_m2k,
            actual_basis=item.actual_basis.model_dump(mode='json'),reference_basis=item.reference_basis.model_dump(mode='json'),**wall_evidence,**raw_u))
    for item in requirements.systems:
        for criterion in item.criteria:
            rows.append(dict(kind='technical_system',id=item.id,criterion_id=criterion.id,
                indicator=criterion.indicator,unit=criterion.unit,
                actual=criterion.actual,minimum=criterion.reference_minimum,
                satisfied=criterion.actual>=criterion.reference_minimum,
                actual_basis=criterion.actual_basis.model_dump(mode='json'),
                reference_basis=criterion.reference_basis.model_dump(mode='json')))
    if not rows:raise ValueError('Prázdná komponentní větev se nesmí vyhodnotit jako splněná.')
    return dict(id='changed_elements_and_systems',complete=True,
        satisfied=all(row['satisfied'] for row in rows),checks=rows,
        changed_element_ids=requirements.changed_element_ids,changed_system_ids=requirements.changed_system_ids,
        complete_inventory_basis=requirements.source_basis.model_dump(mode='json'),
        source_locator='§6(2)(c) AND (d); annex1 tables2–3; explicit sourced criteria only')


def calculate(route,indicators,*,refrigerated_ids=()):
    route=Route.model_validate(route.model_dump() if isinstance(route,Route) else route)
    contract=reference_contract(route)
    if not contract['requirement_applicable']:
        return dict(purpose=route.purpose,applicable=False,checks=[],all_applicable_requirements_satisfied=None,
            reason='Prodej nebo pronájem existující budovy sám není novostavbou ani změnou budovy podle §6; klasifikace se vykáže samostatně.',
            source_basis=route.source_basis.model_dump(mode='json'),source_url=DECREE_URL,
            reference_contract=contract,can_issue=False)
    rows,missing=_whole_building_checks(indicators)
    if contract['evaluation']=='new_building':
        branches=[_branch('new_building_all_three',INDICATORS,rows)]
        satisfied=branches[0]['satisfied']
    else:
        branches=[_branch('primary_and_mean_u',('nonrenewable_primary','mean_u'),rows),
            _branch('delivered_and_mean_u',('delivered','mean_u'),rows),
            _component_branch(route.changed_requirements,refrigerated_ids)]
        satisfied=True if any(b['satisfied'] is True for b in branches) else (
            False if all(b['satisfied'] is False for b in branches) else None)
    return dict(purpose=route.purpose,applicable=True,checks=list(rows.values()),
        branches=branches,missing_indicators=missing,
        all_applicable_requirements_satisfied=satisfied,
        successful_alternatives=[b['id'] for b in branches if b['satisfied'] is True],
        reference_contract=contract,
        source_locator=contract['source_locator'],source_basis=route.source_basis.model_dump(mode='json'),
        source_url=DECREE_URL,primary_source_url=PRIMARY_SOURCE_URL,
        underlying_energy_methods_validated=False,can_issue=False)
