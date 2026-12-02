"""Actual exterior ψ*l + n*χ inventory; separate from prescribed reference ΔU.

ISO10211 §11 gives the residual terms; the transmission balance adds them to the
corresponding area transmission. Ground interfaces and different interior
environments retain their own methods and must not be relabelled outdoors.
"""
import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_bridge_results as results
from .penb_opening_transmittance import digest

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class DeclaredLinear(Model):
    method: Literal['documented-linear-psi']
    source_basis: Basis
    dimension_system: Literal['internal', 'external']
    psi_w_mk: results.Signed


class DeclaredPoint(Model):
    method: Literal['documented-point-chi']
    source_basis: Basis
    dimension_system: Literal['internal', 'external']
    chi_w_k: results.Signed


class MaterialApplication(Model):
    source_basis:Basis
    construction_id:str=Field(min_length=1,max_length=100)
    # This is an independently extracted source-model signature, not a
    # "validated" boolean or an output copied from the current compiler.
    construction_data:dict
    section_geometry_and_boundary_equivalence_basis:Basis


def material_snapshot(construction):
    assembly=construction.assembly
    product=construction.opening_product_application
    if assembly is None and product is None:
        raise ValueError('Samotné U nedokládá shodu materiálů a geometrie numerického detailu; doložte skladbu nebo skutečnou výrobkovou identitu.')
    if assembly is not None and any(row.thickness_m is None for row in assembly.layers):
        raise ValueError('Numerický detail potřebuje skutečné tloušťky všech vrstev; stejný odpor R je sám neurčuje.')
    return dict(kind=construction.kind,u_w_m2k=construction.u_w_m2k,
        assembly=assembly.model_dump(mode='json') if assembly is not None else None,
        opening_product_application=product.model_dump(mode='json') if product is not None else None,
        glazing_u_input=construction.glazing_u_input.model_dump(mode='json') if construction.glazing_u_input is not None else None)


class Detail(Model):
    id: str = Field(min_length=1, max_length=100)
    zone_id: str = Field(min_length=1, max_length=100)
    source_surface_ids: list[str] = Field(min_length=1, max_length=100)
    actual_geometry_applicability_basis: Basis
    boundary: Literal['outdoors']
    counted_in_element_U_or_other_detail: Literal[False]
    projected_skylight_external_junction_basis: Basis | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Original declaration that residual ψ or χ of the roof connection excludes the curb and every term already in the skylight U.')
    element_u_bindings: dict[str,str] = Field(default_factory=dict,max_length=1000,
        description='Numerical-model section/area operand ID -> actual source_surface ID; every subtracted U must match the actual assigned construction.')
    material_application_bindings:dict[str,MaterialApplication]=Field(default_factory=dict,max_length=1000,
        exclude_if=lambda value:not value,
        description='Optional complete section/area operand-ID -> independently sourced actual material/product signature; preserves legacy working inputs without claiming their material equivalence was checked.')

    @model_validator(mode='after')
    def distinct_surfaces(self):
        if any(not s for s in self.source_surface_ids) or len(set(self.source_surface_ids)) != len(self.source_surface_ids):
            raise ValueError('Každý detail vyžaduje neprázdné a neopakované odkazy na své skutečné venkovní plochy.')
        return self


class LinearDetail(Detail):
    kind: Literal['linear']
    length_m: Annotated[float, Field(gt=0, le=1e6)]
    source: Annotated[DeclaredLinear | results.Linear, Field(discriminator='method')]


class PointDetail(Detail):
    kind: Literal['point']
    count: int = Field(gt=0, le=1000000, strict=True)
    source: Annotated[DeclaredPoint | results.Point, Field(discriminator='method')]


class Inventory(Model):
    method: Literal['source-bound-exterior-psi-chi-inventory']
    source_basis: Basis
    dimension_system: Literal['internal', 'external']
    model_dimension_convention_basis: Basis
    complete_exterior_detail_survey_basis: Basis
    no_duplicate_ground_or_element_corrections_basis: Basis
    details: list[Annotated[LinearDetail | PointDetail, Field(discriminator='kind')]] = Field(min_length=1,max_length=10000)
    omitted_detail_ids: list[str] = Field(default_factory=list, max_length=10000, exclude_if=lambda ids:not ids,
        description='Doložené kandidáty na vynechání podle přílohy 5 C.4 písm. b); rozhodne celkový projektový prostup obálky.')

    @model_validator(mode='after')
    def single_physical_owners(self):
        ids=[x.id for x in self.details]
        if len(ids) != len(set(ids)):
            raise ValueError('Jeden fyzický detail nesmí být započítán vícekrát; skutečné oddělené úseky vyžadují vlastní ID a délky.')
        omitted = set(self.omitted_detail_ids)
        if len(omitted) != len(self.omitted_detail_ids) or omitted - set(ids):
            raise ValueError('Vynechané tepelné vazby potřebují jedinečná ID z úplného doloženého soupisu.')
        if any(x.source.dimension_system != self.dimension_system for x in self.details):
            raise ValueError('Soupis detailů a jeho podklady nesmějí míchat vnitřní a vnější rozměrovou konvenci.')
        for item in self.details:
            operands=(item.source.sections if isinstance(item.source,results.Linear)
                else item.source.areas if isinstance(item.source,results.Point) else [])
            if set(item.element_u_bindings)!={s.id for s in operands}:
                raise ValueError('Odečítané U numerického detailu vyžaduje přesnou vazbu každého průřezu/plošného operandu na skutečnou plochu; doložené hotové ψ/χ tuto mapu nepřebírá.')
            if set(item.element_u_bindings.values())-set(item.source_surface_ids):
                raise ValueError('Odečítané U odkazuje mimo skutečné plochy detailu.')
            if item.material_application_bindings and set(item.material_application_bindings)!={s.id for s in operands}:
                raise ValueError('Materiálové doklady musí přesně pokrýt všechny numerické průřezy/plochy; nelze ověřit pouze pohodlný podvýběr.')
        return self


def calculate(raw):
    r=Inventory.model_validate(raw)
    rows=[]; by_zone={}
    for item in r.details:
        if isinstance(item,LinearDetail):
            computation=results.linear(item.source) if isinstance(item.source,results.Linear) else None
            psi=computation['psi_w_mk'] if computation is not None else item.source.psi_w_mk
            h=psi*item.length_m
            operands=dict(psi_w_mk=psi,length_m=item.length_m)
        else:
            computation=results.point(item.source) if isinstance(item.source,results.Point) else None
            chi=computation['chi_w_k'] if computation is not None else item.source.chi_w_k
            h=chi*item.count
            operands=dict(chi_w_k=chi,count=item.count)
        row=dict(id=item.id,zone_id=item.zone_id,kind=item.kind,conductance_w_k=h,
            **operands,source=item.source.model_dump(mode='json'),
            source_surface_ids=item.source_surface_ids,calculation=computation)
        rows.append(row);by_zone.setdefault(item.zone_id,[]).append(h)
    raw=r.model_dump(mode='json')
    return dict(method=r.method,input=raw,input_sha256=digest(raw),
        implementation_sha256=IMPLEMENTATION_SHA256,terms=rows,
        conductance_by_zone_w_k={k:math.fsum(v) for k,v in by_zone.items()},
        thermal_bridges_w_k=math.fsum(x['conductance_w_k'] for x in rows),
        replaces_actual_area_delta_U=True,negative_terms_clamped=False,
        ground_interface_terms_inferred=False,reference_uses_its_own_prescribed_delta_U=True,
        source=results.SOURCE,
        direct_envelope_equation_source=dict(standard='ČSN EN ISO13789:2019',
            supplied_pdf_sha256='960492d2eef8d0f41b90fb063651ba57ba0dfea08bcf83cce7353115ac2d99bd',
            clause='7.3/(3)',printed_page=19,pdf_page=14,
            signed_residual_is_not_a_separately_certified_Htb=True),
        whole_PENB_accepted=False,can_issue=False)


def bind(raw, envelope, zone_ids,*,constructions=None):
    """Verify actual source faces and owner; never assign by a room name."""
    r=Inventory.model_validate(raw); report=calculate(r)
    faces={}
    for e in envelope:
        for source_id in e['source_ids']:
            faces.setdefault(source_id,[]).append(e)
    if any(x.zone_id not in zone_ids for x in r.details):
        raise ValueError('Detail tepelné vazby odkazuje na neznámou zónu.')
    material_checks=[]
    for item in r.details:
        for sid in item.source_surface_ids:
            if sid not in faces or any(e['boundary']!='Outdoors' or e['zone_id']!=item.zone_id for e in faces[sid]):
                raise ValueError('Detail tepelné vazby musí odkazovat na skutečné venkovní plochy své zóny; zemní či vnitřní rozhraní se nepřeznačuje.')
        operands=(item.source.sections if isinstance(item.source,results.Linear)
            else item.source.areas if isinstance(item.source,results.Point) else [])
        for operand in operands:
            sid=item.element_u_bindings[operand.id]
            if any(not math.isclose(operand.u_w_m2k,e['u_w_m2k'],rel_tol=1e-10,abs_tol=1e-10) for e in faces[sid]):
                raise ValueError('Numerický detail odečítá jiné U než skutečně přiřazená konstrukce; po změně skladby je nutný odpovídající nový detail, nikoli převzetí starého zbytku.')
            application=item.material_application_bindings.get(operand.id)
            if application is not None:
                if constructions is None or application.construction_id not in constructions:
                    raise ValueError('Numerický materiálový doklad odkazuje na neznámou skutečnou konstrukci.')
                if any(e['construction']!=application.construction_id for e in faces[sid]):
                    raise ValueError('Materiálový doklad patří jiné přiřazené konstrukci detailu.')
                actual=material_snapshot(constructions[application.construction_id])
                if actual!=application.construction_data:
                    raise ValueError('Numerický detail nemá shodné skutečné vrstvy/výrobek: stejné U nestačí k převzetí starého L/ψ/χ po změně tloušťky nebo materiálu.')
                material_checks.append(dict(detail_id=item.id,operand_id=operand.id,source_surface_id=sid,
                    construction_id=application.construction_id,material_and_product_snapshot_sha256=digest(actual),
                    section_source_basis=application.source_basis.model_dump(mode='json'),source_content_authenticated=False))
    report['conductance_by_zone_w_k']={z:report['conductance_by_zone_w_k'].get(z,0.) for z in sorted(zone_ids)}
    report.update(actual_source_faces_checked=True,dimension_basis=r.model_dimension_convention_basis.model_dump(mode='json'))
    if material_checks:report['numerical_material_application_checks']=material_checks
    if r.omitted_detail_ids:
        omitted = set(r.omitted_detail_ids)
        retained = {zone:[] for zone in report['conductance_by_zone_w_k']}
        for term in report['terms']:
            term['included_in_model'] = term['id'] not in omitted
            if term['included_in_model']:
                retained[term['zone_id']].append(term['conductance_w_k'])
        report['full_inventory_w_k'] = report['thermal_bridges_w_k']
        report['conductance_by_zone_w_k'] = {zone:math.fsum(values) for zone,values in retained.items()}
        report['thermal_bridges_w_k'] = math.fsum(report['conductance_by_zone_w_k'].values())
    return report


def verify_omissions(report, envelope):
    """Check the complete assessed design envelope, including omitted terms."""
    modelled_exterior = {(row['zone_id'],source) for row in envelope['elements']
        if row['boundary']=='Outdoors' and row['included_in_area'] for source in row['source_ids']}
    omitted = [term for term in report['terms'] if not term['included_in_model']]
    if any((term['zone_id'],source) not in modelled_exterior
           for term in omitted for source in term['source_surface_ids']):
        raise ValueError('Vynechávaný detail musí patřit k započtené systémové hranici hodnocené obálky.')
    retained_h = envelope['htr_w_k']
    signed = math.fsum(term['conductance_w_k'] for term in omitted)
    absolute = math.fsum(abs(term['conductance_w_k']) for term in omitted)
    full_h = math.fsum((retained_h,signed))
    if not math.isfinite(full_h) or full_h <= 0:
        raise ValueError('Kontrola vynechaných vazeb vyžaduje kladný úplný prostup obálkou.')
    ratio = absolute/full_h
    if ratio >= .02 or math.isclose(ratio,.02,rel_tol=1e-12):
        raise ValueError(f'Souhrnný vliv vynechávaných vazeb {ratio:.6%} není bezpečně pod 2 % prostupu obálky; zahrňte je do výpočtu.')
    return dict(source='Vyhláška 264/2020 Sb., příloha 5, C.4 písm. b)',
        source_url='https://e-sbirka.gov.cz/sb/2020/264',
        omitted_detail_ids=[term['id'] for term in omitted],
        assessed_htr_before_omission_w_k=full_h,assessed_htr_after_omission_w_k=retained_h,
        signed_omitted_w_k=signed,absolute_omitted_w_k=absolute,absolute_impact_fraction=ratio,
        strict_limit_fraction=.02,opposite_signs_netted_for_eligibility=False)


def prepare_input(raw):
    """Return an ordinary, source-bearing input; do not modify a project."""
    r=Inventory.model_validate(raw);report=calculate(r)
    from .penb import Input
    entry=Input.model_validate(dict(key='bridges',status='derived',basis='calculation',
        value=dict(method=r.method,parameters=dict(inventory=r.model_dump(mode='json')),
            justification='Complete sourced exterior detail survey; area delta_U replaced, ground and element corrections not duplicated.',
            calculation=dict(thermal_bridge_delta_u=0.,detailed_thermal_bridges=r.model_dump(mode='json'))),
        source_note='Source-bound actual detail inventory: '+report['input_sha256'],
        uncertainty='Applicability, dimensions and completeness remain tied to the provided source survey; no specialist signoff inferred.',
        next_action='Ověřit původ, rozměrovou konvenci a vazbu na skutečné venkovní plochy; zapsat běžným revizně kontrolovaným příjmem.',
        availability='available'))
    return dict(calculation=report,input_entry=entry.model_dump(mode='json'),
        no_project_mutation=True,can_issue=False)


OPERATORS={'thermal_bridge_inventory':(Inventory,calculate),
    'thermal_bridge_prepare_input':(Inventory,prepare_input)}
