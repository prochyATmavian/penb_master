"""Source-bound legal purpose and boundary preselection for Czech PENB.

This module chooses workflow/requirement routes; it authenticates neither the
declared facts nor energy methods. Existing four requirement routes retain
their calculation semantics. A part, an exemption or a date outside the
reviewed version cannot silently waive requirements or make a PENB issuable.
"""
from __future__ import annotations

import calendar
from datetime import date
import hashlib
import json
import math
from numbers import Real
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, StrictBool, model_validator

from .models import Model
from .penb_normative import Basis
from .penb_requirements import ChangeScope, Route
from .penb_unit_bills import Request as UnitInvoiceBundle


METHOD = 'CZ-PENB-legal-scope-2026-10-28-v1'
LAW_URL = 'https://www.e-sbirka.cz/sb/2000/406'
DECREE_URL = 'https://www.e-sbirka.cz/sb/2020/264'
LAW_REVIEW_FROM = date(2026, 8, 1)
# Consolidation 37 is effective 20 November through 31 December 2026.
# Act 220/2026 §20 changes ecodesign provisions, not §7 or §7a.
# Decree 222/2024 remains the latest amendment of Decree 264/2020.
LAW_REVIEWED_ON = date(2026, 12, 16)
LAW_REVIEW_THROUGH = date(2026, 12, 31)
DECREE_FROM = date(2024, 9, 1)
Purpose = Literal['new_building', 'major_change', 'other_change', 'extension',
    'sale', 'rent', 'public_authority', 'district_heating_change', 'voluntary']
CHANGES = {'major_change', 'other_change', 'extension'}
ACTUAL_PURPOSES = {'sale', 'rent', 'public_authority'}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(float(value)):
        raise ValueError('Legal thresholds require finite numeric source operands, not strings or booleans.')
    return float(value)


Number = Annotated[float, BeforeValidator(_number)]
Positive = Annotated[Number, Field(gt=0, le=1e9)]
Nonnegative = Annotated[Number, Field(ge=0, le=1e12)]
Identifier = Annotated[str, Field(min_length=1, max_length=150)]
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]


class PartFacts(Model):
    """§7a(9) standalone eligibility; allocation meters alone are insufficient."""
    source_basis: Basis
    part_id: Identifier
    whole_building_id: Identifier
    intended_for_independent_use: StrictBool
    independent_heat_or_cold_source: StrictBool
    separately_metered_supply: StrictBool
    centrally_regulated_supply: StrictBool
    supply_independent_of_remaining_building: StrictBool


class ChangeFacts(Model):
    source_basis: Basis
    original_energy_reference_area_m2: Positive
    resulting_energy_reference_area_m2: Positive
    changed_envelope_area_m2: Nonnegative | None = None
    final_envelope_area_m2: Positive | None = None

    @model_validator(mode='after')
    def envelope_domain(self):
        if (self.changed_envelope_area_m2 is not None and self.final_envelope_area_m2 is not None
                and self.changed_envelope_area_m2 > self.final_envelope_area_m2):
            raise ValueError('Changed-envelope area cannot exceed the final complete envelope area.')
        return self


class Exemption(Model):
    """Source-backed claim operands; the application must authenticate the fact."""
    kind: Literal['under_50_m2', 'religious_use', 'seasonal_family_recreation',
        'industrial_workshop_agricultural', 'intelligence_service',
        'special_national_defence', 'classified_secret_or_top_secret',
        'designated_state_security', 'cultural_monument', 'heritage_reservation',
        'heritage_zone_adverse_effect', 'major_change_energy_audit_unfit',
        'sale_rent_pre1947_agreement']
    source_basis: Basis
    seasonal_use: StrictBool | None = None
    recreation_energy_fraction_of_full_year: Annotated[Number, Field(ge=0, le=1)] | None = None
    annual_energy_kwh: Nonnegative | None = None
    binding_heritage_opinion_basis: Basis | None = None
    significant_character_or_appearance_change: StrictBool | None = None
    energy_audit_basis: Basis | None = None
    audit_proves_technically_or_economically_unsuitable: StrictBool | None = None
    constructed_on: date | None = None
    last_major_change_on: date | None = None
    written_bilateral_agreement: StrictBool | None = None


class ExistingCertificate(Model):
    source_basis: Basis
    validity_review_basis: Basis
    certificate_id: Identifier
    whole_building_id: Identifier
    issued_on: date
    declared_valid_until: date
    no_major_or_heating_cooling_DHW_change_since_issue: StrictBool


class Request(Model):
    method: Literal['CZ-PENB-legal-scope-2026-10-28-v1']
    source_basis: Basis
    purpose: Purpose
    assessment_date: date
    decision_date: date | None = None
    decision_date_basis: Basis | None = None
    decision_event: Literal['permit_became_final', 'works_started_without_permit',
        'permit_application_not_yet_decided', 'current_assessment'] | None = None
    building_id: Identifier
    variant_id: Identifier
    building_state: Literal['existing_actual', 'proposed', 'as_built']
    state_basis: Basis
    boundary_kind: Literal['whole_building', 'self_contained_part', 'multi_building_site']
    geometry_basis: Basis | None = None
    energy_reference_area_m2: Positive | None = None
    whole_building_geometry_basis: Basis | None = None
    whole_building_energy_reference_area_m2: Positive | None = None
    part: PartFacts | None = None
    site_building_ids: list[Identifier] = Field(default_factory=list, max_length=500)
    change: ChangeFacts | None = None
    public_authority_use: StrictBool | None = None
    intended_for_public_use: StrictBool | None = None
    use_basis: Basis | None = None
    exemption_review_basis: Basis
    exemptions: list[Exemption] = Field(default_factory=list, max_length=15)
    existing_whole_building_certificate: ExistingCertificate | None = None
    unit_invoice_substitution: UnitInvoiceBundle | None = Field(default=None,exclude_if=lambda value:value is None)
    district_heating_connection_basis: Basis | None = None
    district_heating_present: StrictBool | None = None
    existing_heating_cannot_continue: StrictBool | None = None
    heating_continuation_basis: Basis | None = None
    residential_unit_count: int | None = Field(default=None, strict=True, ge=0, le=100000)

    @model_validator(mode='after')
    def structural_scope(self):
        if self.boundary_kind == 'self_contained_part':
            if self.part is not None and self.part.whole_building_id != self.building_id:
                raise ValueError('The declared part belongs to another whole building.')
        elif self.part is not None or self.existing_whole_building_certificate is not None:
            raise ValueError('Part eligibility/certificate belongs only to a self-contained part request.')
        if self.boundary_kind != 'multi_building_site' and self.site_building_ids:
            raise ValueError('Site building IDs belong only to a multi-building site request.')
        if len(self.site_building_ids) != len(set(self.site_building_ids)):
            raise ValueError('Site buildings cannot be duplicated.')
        if self.purpose not in CHANGES and self.change is not None:
            raise ValueError('Change areas belong only to a change/extension purpose.')
        if len({e.kind for e in self.exemptions}) != len(self.exemptions):
            raise ValueError('The same exemption claim cannot be counted twice.')
        return self


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _validated(value):
    return Request.model_validate(value.model_dump(mode='python') if isinstance(value, Request) else value)


def _claim(claim, c, area):
    """Return conditional legal effect and exact missing source operands."""
    k=claim.kind;missing=[];certificate=False;requirements=False
    if k == 'under_50_m2':
        building_area=(c.whole_building_energy_reference_area_m2 if c.whole_building_geometry_basis is not None
            else None) if c.boundary_kind=='self_contained_part' else area
        if building_area is None:
            missing=(['whole_building_energy_reference_area_m2','whole_building_geometry_basis']
                if c.boundary_kind=='self_contained_part' else ['energy_reference_area_m2','geometry_basis'])
        else:certificate=requirements=building_area < 50
    elif k == 'seasonal_family_recreation':
        if claim.seasonal_use is None:missing.append('seasonal_use')
        if claim.recreation_energy_fraction_of_full_year is None:missing.append('recreation_energy_fraction_of_full_year')
        if not missing:certificate=requirements=claim.seasonal_use and claim.recreation_energy_fraction_of_full_year < .25
    elif k == 'industrial_workshop_agricultural':
        if claim.annual_energy_kwh is None:missing=['annual_energy_kwh']
        else:certificate=requirements=claim.annual_energy_kwh <= 195000
    elif k in {'religious_use','intelligence_service','special_national_defence',
            'classified_secret_or_top_secret','designated_state_security'}:
        certificate=requirements=True
    elif k in {'cultural_monument','heritage_reservation'}:
        certificate=True
        # Certificate exemption §7a5 is unconditional for these categories;
        # requirement relief §7(5)b still needs its different conditions.
        if (claim.binding_heritage_opinion_basis is not None
                and claim.significant_character_or_appearance_change is True):requirements=True
    elif k == 'heritage_zone_adverse_effect':
        if claim.binding_heritage_opinion_basis is None:missing.append('binding_heritage_opinion_basis')
        if claim.significant_character_or_appearance_change is None:missing.append('significant_character_or_appearance_change')
        requirements=not missing and claim.significant_character_or_appearance_change is True
    elif k == 'major_change_energy_audit_unfit':
        applicable=(c.purpose=='major_change' or (c.purpose=='extension' and c.change is not None
            and c.change.changed_envelope_area_m2 is not None and c.change.final_envelope_area_m2 is not None
            and c.change.changed_envelope_area_m2>.25*c.change.final_envelope_area_m2))
        if not applicable:missing.append('applicable_major_change_purpose')
        if claim.energy_audit_basis is None:missing.append('energy_audit_basis')
        if claim.audit_proves_technically_or_economically_unsuitable is None:missing.append('audit_proves_technically_or_economically_unsuitable')
        requirements=not missing and claim.audit_proves_technically_or_economically_unsuitable is True
    elif k == 'sale_rent_pre1947_agreement':
        if c.purpose not in {'sale','rent'}:missing.append('sale_or_rent_purpose')
        for name in ('constructed_on','last_major_change_on','written_bilateral_agreement'):
            if getattr(claim,name) is None:missing.append(name)
        if not missing:
            cutoff=date(1947,1,1)
            certificate=(claim.constructed_on < cutoff and claim.last_major_change_on < cutoff
                and claim.written_bilateral_agreement is True)
    return dict(kind=k,certificate_exemption=bool(certificate),requirement_exemption=bool(requirements),
        missing_fields=missing,source_basis=claim.source_basis.model_dump(mode='json'),
        source_facts_authenticated=False)


def evaluate(value: Request | dict):
    """Determine a route conditional on declared, source-bound building facts."""
    c=_validated(value);missing=[];blockers=[];notices=[]
    def need(field,reason):
        if not any(r['field']==field for r in missing):missing.append(dict(field=field,reason=reason))
    def block(code,reason):blockers.append(dict(code=code,reason=reason))
    date_ok=LAW_REVIEW_FROM <= c.assessment_date <= LAW_REVIEW_THROUGH
    if not date_ok:block('legal_version_review_required','Datum posouzení je mimo ověřené znění zákona; pravidla nelze automaticky přenést na jiné datum.')
    if c.unit_invoice_substitution is not None:
        from . import penb_unit_bills
        bundle=penb_unit_bills.prepare(c.unit_invoice_substitution)
        if c.purpose not in {'sale','rent'} or c.boundary_kind!='self_contained_part':
            block('unit_invoice_transaction_scope_required','Vyúčtování podle §7a(7) jsou dokladovou cestou vlastníka jednotky při jejím prodeji či pronájmu; nenahrazují PENB celé budovy.')
        if c.building_state!='existing_actual':
            block('unit_invoice_actual_state_required','Dokladový postup se vztahuje ke skutečné jednotce, nikoli k návrhu nebo kolaudaci novostavby.')
        if c.part is not None and c.part.part_id!=c.unit_invoice_substitution.unit_id:
            block('unit_invoice_target_mismatch','Vyúčtování nepatří zadané jednotce.')
        if c.existing_whole_building_certificate is not None:
            block('unit_invoice_existing_certificate_conflict','Předaný průkaz celé budovy odporuje tvrzení, že průkaz nebyl vlastníkovi jednotky předán.')
        if c.unit_invoice_substitution.certificate_not_delivered_as_of!=c.assessment_date:
            block('unit_invoice_current_non_delivery_required','Nepředání průkazu musí být doložené k datu nynějšího právního posouzení.')
        for row in bundle['missing_inputs']:need('unit_invoice_substitution.'+row['field'],row['reason'])
        complete=not missing and not blockers and bundle['documentary_bundle_complete']
        return dict(method=METHOD,legal_scope_sha256=digest(c.model_dump(mode='json')),
            ready_for_assessment=False,ready_for_documentary_bundle=complete,
            needs_penb=False,statutory_new_penb_duty=None,certificate_required_by_purpose=True,
            workflow_disposition='prepare_unit_invoice_bundle' if complete else 'resolve_unit_invoice_bundle',
            voluntary_assessment_requested=False,display_required=None,
            standalone_part_eligible=None,existing_whole_building_certificate_can_cover_part=False,
            requirement_route=None,statutory_requirement_exemption=False,
            district_before_after_required=False,changed_envelope_fraction=None,derived_change_kind=None,expansion_ratio=None,
            missing_inputs=missing,blockers=blockers,notices=[
                'Dokladový soubor není PENB a neurčuje energetickou třídu; nenahrazuje samostatné povinnosti vlastníka celé budovy ani zprostředkovatele.'],
            exemption_claims=[],required_outputs=['source_bound_unit_invoice_bundle','written_request_and_non_delivery_evidence'],
            classification_reference=None,unit_invoice_bundle=bundle,
            legal_version=dict(law_review_from=str(LAW_REVIEW_FROM),law_review_through=str(LAW_REVIEW_THROUGH),source_urls=[LAW_URL]),
            whole_building_obligations_not_decided=True,source_facts_authenticated=False,
            energy_methods_validated=False,whole_PENB_accepted=False,can_issue=False)
    if c.purpose in {'new_building',*CHANGES}:
        if c.decision_date is None or c.decision_date_basis is None:
            need('decision_date','Doložte datum rozhodné pro požadavky a jeho podklad.')
        elif c.decision_date < DECREE_FROM or c.decision_date > c.assessment_date:
            block('requirement_version_review_required','Rozhodné datum je mimo vybraný režim vyhlášky účinný od září2024 nebo leží v budoucnosti.')
        if c.decision_event not in {'permit_became_final','works_started_without_permit','permit_application_not_yet_decided'}:
            need('decision_event','Určete právní moc povolení nebo zahájení změny nepodléhající povolení.')
        if c.decision_event == 'permit_application_not_yet_decided':
            if c.decision_date!=c.assessment_date:
                block('permit_application_current_date_required','Před rozhodnutím o povolení použijte výslovně současné datum posouzení, nikoli vymyšlené datum právní moci.')
            notices.append('Projekt před povolením je posouzen podle uvedeného současného data; po právní moci povolení se musí znovu ověřit rozhodné požadavky.')
        if c.purpose == 'new_building' and c.decision_event == 'works_started_without_permit':
            block('new_building_decision_event','Novostavba v této větvi vyžaduje datum právní moci povolení.')
    if c.purpose in ACTUAL_PURPOSES and c.building_state != 'existing_actual':
        block('actual_state_required','Pro prodej, pronájem či veřejné užívání je nutné současné provedení; návrh nelze vydávat za současnou budovu.')
    if c.purpose in {'new_building',*CHANGES} and c.building_state == 'existing_actual':
        block('resulting_state_required','Požadavky změny či novostavby je nutné hodnotit pro navržené nebo skutečně dokončené provedení.')
    if c.purpose=='district_heating_change' and c.building_state=='existing_actual':
        block('district_after_state_required','Dopad změny vytápění je nutné navázat na navržené nebo dokončené provedení po změně.')
    area=c.energy_reference_area_m2 if c.geometry_basis is not None else None
    if area is None:need('energy_reference_area_m2','Doložte vnější energeticky vztažnou plochu a geometry_basis.')
    duty_area=(c.whole_building_energy_reference_area_m2 if c.whole_building_geometry_basis is not None
        else None) if c.boundary_kind=='self_contained_part' else area
    if c.boundary_kind == 'multi_building_site':
        if len(c.site_building_ids)<2:need('site_building_ids','Uveďte jednotlivé budovy areálu.')
        block('separate_building_assessments_required','Areál potřebuje jednotlivé průkazy a samostatnou společnou energetickou bilanci; nevytváří se jeden souhrnný průkaz z jediné plochy.')
    part_eligible=None;reuse=False
    if c.boundary_kind == 'self_contained_part':
        if c.part is None:need('part','Doložte samostatné užívání části a nezávislost její dodávky tepla nebo chladu.')
        else:
            p=c.part
            part_eligible=p.intended_for_independent_use and (p.independent_heat_or_cold_source or (
                p.separately_metered_supply and p.centrally_regulated_supply and p.supply_independent_of_remaining_building))
            cert=c.existing_whole_building_certificate
            if cert:
                year=cert.issued_on.year+10
                anniversary=date(year,cert.issued_on.month,min(cert.issued_on.day,calendar.monthrange(year,cert.issued_on.month)[1]))
                reuse=(cert.whole_building_id==c.building_id and cert.issued_on<=c.assessment_date<=cert.declared_valid_until
                    and cert.declared_valid_until<=anniversary and cert.no_major_or_heating_cooling_DHW_change_since_issue)
                if not reuse:block('whole_building_certificate_not_current','Předaný průkaz celé budovy nemá doloženou aktuální platnost pro tento objekt.')
            if not part_eligible and not reuse:
                block('standalone_part_not_eligible','Samostatné hodnocení části nesplňuje podmínky; opatřete průkaz celé budovy nebo doložte nezávislou dodávku podle §7a(9).')
        if c.purpose in {'new_building',*CHANGES}:
            block('whole_building_requirement_scope_required','Tato větev požadavků novostavby nebo změny vyhodnocuje celý objekt; samostatný dílčí model její plnění nedokládá.')
    change_kind=None;fraction=None;expansion=None
    if c.purpose in CHANGES:
        if c.change is None:need('change','Doložte původní/výslednou energeticky vztažnou plochu a plochy změny obálky.')
        else:
            x=c.change;expansion=x.resulting_energy_reference_area_m2/x.original_energy_reference_area_m2
            if area is not None and area!=x.resulting_energy_reference_area_m2:
                block('resulting_area_mismatch','Plocha hodnoceného stavu neodpovídá doložené výsledné ploše změny.')
            if x.changed_envelope_area_m2 is None or x.final_envelope_area_m2 is None:
                need('change.envelope_areas','Doložte měněnou plochu a celou plochu obálky po změně.')
            else:
                fraction=x.changed_envelope_area_m2/x.final_envelope_area_m2
                change_kind='major_change' if x.changed_envelope_area_m2 > .25*x.final_envelope_area_m2 else 'other_change'
                if c.purpose in {'major_change','other_change'} and c.purpose!=change_kind:
                    block('change_purpose_mismatch','Zvolený druh změny neodpovídá hranici více než25% konečné obálky.')
    claims=[_claim(e,c,area) for e in c.exemptions]
    for e in claims:
        for field in e['missing_fields']:need('exemptions.'+e['kind']+'.'+field,'Doplňte rozhodující údaj nebo podklad uplatněné výjimky.')
    cert_exempt=any(e['certificate_exemption'] for e in claims)
    general_cert_exempt=any(e['certificate_exemption'] and e['kind']!='sale_rent_pre1947_agreement' for e in claims)
    req_exempt=any(e['requirement_exemption'] for e in claims)
    needs_penb=None
    if c.purpose in {'new_building','major_change','sale','rent','district_heating_change'}:needs_penb=True
    elif c.purpose=='other_change':needs_penb=False
    elif c.purpose=='extension' and change_kind:needs_penb=change_kind=='major_change'
    elif c.purpose=='public_authority':
        if c.public_authority_use is None or c.use_basis is None:need('public_authority_use','Doložte, zda budovu užívá orgán veřejné moci.')
        elif duty_area is not None:needs_penb=c.public_authority_use and duty_area>250
        elif c.public_authority_use:need('whole_building_energy_reference_area_m2','Doložte plochu celé budovy pro veřejnoprávní povinnost.')
    elif c.purpose=='voluntary':needs_penb=False
    if cert_exempt and c.purpose!='district_heating_change':needs_penb=False
    # §7a(1)b is an independent duty ground, even if the selected task is a
    # voluntary assessment, sale or a minor change. The pre1947 transaction
    # agreement cannot waive this separate public-authority ground.
    authority_duty=bool(c.public_authority_use is True and c.use_basis is not None
        and duty_area is not None and duty_area>250 and not general_cert_exempt)
    if authority_duty:needs_penb=True
    if duty_area is None and c.public_authority_use is True and not general_cert_exempt:
        need('whole_building_energy_reference_area_m2','Doložte plochu celé budovy pro samostatnou povinnost orgánu veřejné moci.')
    if (c.purpose in {'voluntary','other_change','extension'} and duty_area is not None and duty_area>250
            and not general_cert_exempt and (c.public_authority_use is None or c.use_basis is None)):
        need('public_authority_use','Doložte nezávislou případnou povinnost orgánu veřejné moci i při jiném zvoleném účelu.')
    certificate_obligation=needs_penb
    if reuse:needs_penb=False
    display=False
    if not general_cert_exempt:
        could_be_public=c.intended_for_public_use is not False or c.use_basis is None
        if (duty_area is not None and duty_area>250 and could_be_public
                and (c.public_authority_use is None or c.use_basis is None)):
            need('public_authority_use','Doložte případné užívání orgánem veřejné moci, které může měnit povinnost vystavení.');display=None
        other_duty=certificate_obligation is True and c.purpose in {'new_building','major_change','sale','rent','extension'}
        if cert_exempt:other_duty=False
        if duty_area is None and could_be_public and (other_duty or c.public_authority_use is True):
            need('whole_building_energy_reference_area_m2','Doložte plochu celé budovy pro rozhodnutí o vystavení grafické části.');display=None
        may_display=duty_area is not None and ((authority_duty and duty_area>=250) or (other_duty and duty_area>=500))
        if may_display:
            if c.intended_for_public_use is None or c.use_basis is None:
                need('intended_for_public_use','Doložte veřejné užívání pro rozhodnutí o vystavení grafické části.');display=None
            else:display=c.intended_for_public_use
    district_check=False
    if c.purpose=='district_heating_change':
        if c.district_heating_present is not True or c.district_heating_connection_basis is None:
            need('district_heating_present','Doložte existující připojení na soustavu zásobování tepelnou energií.')
        if c.residential_unit_count is None:need('residential_unit_count','Uveďte počet bytových jednotek kvůli rozsahu změny vytápění.')
        elif c.residential_unit_count>1 and c.boundary_kind!='whole_building':
            block('district_change_entire_multiunit_building','Změna způsobu vytápění vícebytové budovy připojené na SZTE musí pokrýt celou budovu.')
        if c.existing_heating_cannot_continue is None or c.heating_continuation_basis is None:
            need('existing_heating_cannot_continue','Doložte možnost dalšího využívání dosavadního vytápění.')
        else:district_check=not c.existing_heating_cannot_continue
        if c.existing_heating_cannot_continue is True and c.heating_continuation_basis is not None:
            needs_penb=authority_duty;certificate_obligation=authority_duty
    route=None
    # Keep the original purpose even for a statutory requirement exemption.
    # The separately bound exemption context controls section I, never a fake
    # sale route or a successful ordinary requirement comparison.
    if c.purpose=='new_building':route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=c.source_basis,
        purpose='new_building_from_2022',exemptions_claimed=False)
    elif c.purpose in CHANGES and c.change is not None and change_kind is not None:
        route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=c.source_basis,purpose=change_kind,
            exemptions_claimed=False,change=ChangeScope(source_basis=c.change.source_basis,
                original_energy_reference_area_m2=c.change.original_energy_reference_area_m2,
                resulting_energy_reference_area_m2=c.change.resulting_energy_reference_area_m2))
    elif c.purpose in {'sale','rent','public_authority','voluntary','district_heating_change'}:
        route=Route(method='CZ264:2024-explicit-requirement-route',source_basis=c.source_basis,
            purpose='existing_sale_or_rent',exemptions_claimed=False)
    if req_exempt and c.purpose in {'new_building',*CHANGES}:
        notices.append('Samostatně doložená výjimka z požadavků se vykáže v části I; klasifikace a výpočet energie zůstávají povinnou součástí požadovaného dobrovolného či zákonem vyžadovaného průkazu.')
    if cert_exempt:
        notices.append('Výjimka z povinnosti opatřit průkaz není zákaz dobrovolného výpočtu ani potvrzení výpočetních metod.')
    outputs=['protocol_and_common_graphic','source_inputs_and_replay','recommendations_and_alternatives',
        'blank_specialist_signature_block']
    if c.purpose in {'sale','rent'}:outputs.append('advertising_classification')
    if display:outputs.append('public_display_graphic')
    if change_kind=='other_change':outputs.append('changed_element_and_system_records')
    if c.purpose=='district_heating_change':outputs.append('district_heating_before_after_comparison')
    if c.boundary_kind=='multi_building_site':outputs.append('per_building_assessments_and_site_energy_annex')
    return dict(method=METHOD,legal_scope_sha256=digest(c.model_dump(mode='json')),
        ready_for_assessment=not missing and not blockers and route is not None and not reuse,
        needs_penb=needs_penb,statutory_new_penb_duty=needs_penb,
        certificate_required_by_purpose=certificate_obligation,
        workflow_disposition=('resolve_legal_scope' if missing or blockers else
            'reuse_existing_whole_building_certificate' if reuse else 'calculate_requested_assessment'),
        voluntary_assessment_requested=c.purpose=='voluntary',
        display_required=display,standalone_part_eligible=part_eligible,
        existing_whole_building_certificate_can_cover_part=reuse,
        requirement_route=route.model_dump(mode='json') if route else None,
        statutory_requirement_exemption=bool(req_exempt and c.purpose in {'new_building',*CHANGES}),
        district_before_after_required=district_check,
        changed_envelope_fraction=fraction,derived_change_kind=change_kind,expansion_ratio=expansion,
        missing_inputs=missing,blockers=blockers,notices=notices,exemption_claims=claims,
        required_outputs=outputs,classification_reference='nzeb_2022_common_scale',
        legal_version=dict(law_review_from=str(LAW_REVIEW_FROM),law_review_through=str(LAW_REVIEW_THROUGH),
            decree_effective_from=str(DECREE_FROM),source_urls=[LAW_URL,DECREE_URL],
            fresh_version_check=dict(reviewed_on=str(LAW_REVIEWED_ON),
                consolidation_url='https://www.zakonyprolidi.cz/cs/2000-406/historie',
                ecodesign_amendment_url='https://www.zakonyprolidi.cz/cs/2026-220#p20',
                decree_url='https://www.zakonyprolidi.cz/cs/2020-264',
                law_amendments_url='https://e-sbirka.gov.cz/sb/2000/406?zalozka=souvislosti',
                decree_history_url='https://e-sbirka.gov.cz/sb/2020/264?zalozka=historie',
                current_decree_amendment='222/2024 Sb.',
                selected_penb_routes_unchanged=True),
            amendment_review=dict(identifier='197/2026 Sb.',effective_from='2026-11-01',
                locator='Čl. XLVI, PDF str.22',effect='Deletes the last sentence of §13b(4); no change to §7 or §7a.',
                source_url='https://e-sbirka.gov.cz/sb/2026/197')),
        source_facts_authenticated=False,energy_methods_validated=False,whole_PENB_accepted=False,can_issue=False)


def bind(value: Request | dict, requirement_route: Route | dict | None, *, compiled_energy_reference_area_m2=None,
        requirement_exemption_scope: Request | dict | None=None):
    """Bind a legal preselection to the existing actual Assessment route."""
    c=_validated(value);result=evaluate(c);reasons=[]
    supplied=None
    if requirement_route is not None:
        supplied=Route.model_validate(requirement_route.model_dump(mode='python') if isinstance(requirement_route,Route) else requirement_route)
    expected=result['requirement_route']
    if expected is None or supplied is None:
        reasons.append('explicit_compatible_requirement_route_required')
    elif supplied.model_dump(mode='json',exclude={'changed_requirements'})!={k:v for k,v in expected.items() if k!='changed_requirements'}:
        reasons.append('requirement_route_differs_from_current_legal_scope')
    if compiled_energy_reference_area_m2 is not None:
        actual=_number(compiled_energy_reference_area_m2)
        if actual!=c.energy_reference_area_m2:reasons.append('compiled_energy_reference_area_differs_from_legal_scope')
    if result['statutory_requirement_exemption']:
        if requirement_exemption_scope is None:
            reasons.append('source_bound_requirement_exemption_scope_required')
        elif _validated(requirement_exemption_scope).model_dump(mode='json')!=c.model_dump(mode='json'):
            reasons.append('requirement_exemption_scope_differs_from_current_legal_scope')
    elif requirement_exemption_scope is not None:
        reasons.append('requirement_exemption_scope_without_applicable_statutory_exemption')
    return dict(**result,assessment_binding_verified=bool(result['ready_for_assessment'] and not reasons),
        binding_reasons=reasons,changed_requirement_criteria_evaluated_here=False)


class EnergyIndicators(Model):
    source_basis: Basis
    building_id: Identifier
    variant_id: Identifier
    state: Literal['before', 'after']
    physical_input_sha256: Digest
    services_configuration_sha256: Digest
    energy_reference_area_m2: Positive
    annual_delivered_kwh: Nonnegative
    annual_nonrenewable_primary_kwh: Number


def compare_district_change(value: Request | dict, before: EnergyIndicators | dict, after: EnergyIndicators | dict):
    """§7(9) indicator OR, not a substitution for §6 or method acceptance."""
    c=_validated(value);review=evaluate(c)
    if c.purpose!='district_heating_change':raise ValueError('District comparison belongs only to the explicit SZTE-change purpose.')
    if not review['ready_for_assessment']:raise ValueError('Resolve missing legal-scope inputs and blockers before the district comparison.')
    a=EnergyIndicators.model_validate(before.model_dump(mode='python') if isinstance(before,EnergyIndicators) else before)
    b=EnergyIndicators.model_validate(after.model_dump(mode='python') if isinstance(after,EnergyIndicators) else after)
    if a.building_id!=c.building_id or b.building_id!=c.building_id or a.state!='before' or b.state!='after':
        raise ValueError('Both indicator sets must describe the same building with distinct before/after roles.')
    if a.variant_id==b.variant_id or (
            a.physical_input_sha256==b.physical_input_sha256
            and a.services_configuration_sha256==b.services_configuration_sha256):
        raise ValueError('Before and after need distinct variant IDs and distinct physical/service input pairs.')
    if b.variant_id!=c.variant_id or b.energy_reference_area_m2!=c.energy_reference_area_m2:
        raise ValueError('The after indicator is not the exact variant/area of this legal request.')
    rows=[]
    for key in ('annual_delivered_kwh','annual_nonrenewable_primary_kwh'):
        old=getattr(a,key)/a.energy_reference_area_m2;new=getattr(b,key)/b.energy_reference_area_m2
        if not math.isfinite(old) or not math.isfinite(new):raise ValueError('Normalized comparison indicators must remain finite.')
        rows.append(dict(indicator=key.replace('annual_','').replace('_kwh',''),before_kwh_m2_year=old,
            after_kwh_m2_year=new,not_increased=new<=old))
    exempt=not review['district_before_after_required']
    return dict(method=METHOD,legal_scope_sha256=review['legal_scope_sha256'],checks=rows,
        continued_heating_impossible_exception=exempt,
        condition_satisfied=True if exempt else any(r['not_increased'] for r in rows),
        source_locator='406/2000 §7(9)',source_url=LAW_URL,
        before=a.model_dump(mode='json'),after=b.model_dump(mode='json'),
        energy_methods_validated=False,whole_PENB_accepted=False,can_issue=False)


def contract():
    return dict(method=METHOD,request=Request.model_json_schema(),district_indicators=EnergyIndicators.model_json_schema(),
        purpose_routes=['new_building','major_change','other_change','extension','sale','rent','public_authority',
            'district_heating_change','voluntary'],
        integration='penb_pipeline.Request(configuration:Assessment, legal_scope:Request); evaluate then bind to configuration.requirement_route and actual compiled area; legacy Assessment serialization stays unchanged.',
        district_variant_identity='Distinct before/after variant IDs and distinct (physical_input_sha256, services_configuration_sha256) pairs; source replacement may preserve the exact ideal-load thermal input.',
        no_implicit_defaults='Unknown facts create missing_inputs; source-bound claims still require source-ledger authentication.',
        unit_invoice_substitution='Optional legal_scope.unit_invoice_substitution prepares the source-bound §7a(7) unit-owner transaction bundle, without requiring geometry or independent heat supply. It creates no energy class, calculation job or PENB and does not waive whole-building/intermediary obligations.',
        requirement_exemptions='Complete current legal scope is separately bound to Assessment.requirement_exemption_scope and section I; ordinary routes, class limits and energy equations are preserved. Facts remain source-reviewable, not authenticated by a flag.',
        unsupported=['legal dates outside the reviewed version','one aggregate PENB for a multi-building site',
            'professional legal determination or final issuance'],can_issue=False)
