"""Source-bound product calculation record, ISO10077-1:2017 chapter 7.

This is an original structured calculation record, not a claim that attached
drawings or supplier numerical models have independently been inspected.
Existing declared-product U remains a valid, separate input route.
"""
from datetime import date
import hashlib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_opening_transmittance as component
from . import penb_opening_variants as variants

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE = {**variants.SOURCE, 'clauses': ['7.1', '7.2', '7.2.1', '7.2.2', '7.2.3'], 'pages': [27]}
Calculation = Annotated[component.Opening | variants.DoubleOpening | variants.CoupledOpening,
    Field(discriminator='method')]
Topic = Literal['thermal_break_geometry', 'air_chambers', 'metal_reinforcement',
    'frame_thickness', 'developed_frame_area', 'point_join_spacing',
    'gas_gaps_and_fill', 'glass_properties_and_emissivity',
    'panel_thickness_and_description', 'spacer_and_edge_position', 'shutter_description']


class Detail(Model):
    topic: Topic
    applicability: Literal['documented', 'not_applicable']
    source_basis: Basis
    description: str = Field(min_length=5, max_length=4000)


class FrameSection(Model):
    component_path: str = Field(min_length=1, max_length=220)
    material: Literal['wood', 'PVC', 'metal', 'PUR', 'other']
    cross_section_drawing: Basis
    projected_inner_outer_areas: Basis
    details: list[Detail] = Field(max_length=10)

    @model_validator(mode='after')
    def required_material_details(self):
        topics = {x.topic for x in self.details}
        if len(topics) != len(self.details):
            raise ValueError('Popis průřezu rámu nesmí opakovat stejný technický údaj.')
        required = dict(wood={'frame_thickness'}, PUR={'frame_thickness'},
            PVC={'frame_thickness', 'air_chambers', 'metal_reinforcement'},
            metal={'thermal_break_geometry', 'air_chambers', 'developed_frame_area',
                'point_join_spacing'}, other=set())[self.material]
        if required - topics:
            raise ValueError('Průřez rámu postrádá údaje podle materiálu: ' + ', '.join(sorted(required - topics)))
        mandatory=({'frame_thickness'} if self.material in ['wood','PVC','PUR']
            else {'developed_frame_area'} if self.material=='metal' else set())
        if any(x.applicability!='documented' for x in self.details if x.topic in mandatory):
            raise ValueError('Tloušťka přítomného rámu a příslušná rozvinutá plocha nemohou být označené jako nepoužitelné.')
        # A detail may be genuinely absent (e.g. an unreinforced PVC frame),
        # but its absence must still have a source and explicit explanation.
        return self


class InfillSection(Model):
    component_path: str = Field(min_length=1, max_length=220)
    cross_section_drawing: Basis
    details: list[Detail] = Field(min_length=1, max_length=10)

    @model_validator(mode='after')
    def unique_details(self):
        if len({x.topic for x in self.details}) != len(self.details):
            raise ValueError('Popis výplně nesmí opakovat stejný technický údaj.')
        return self


class Metadata(Model):
    organization: str = Field(min_length=2, max_length=500)
    calculated_on: date
    product_identifier: str = Field(min_length=1, max_length=500)
    overall_view_from_inside: Basis
    area_and_edge_definitions: Literal['ISO10077-projected-frame-visible-infill-and-edge-perimeters']
    frame_sections: list[FrameSection] = Field(min_length=1, max_length=200)
    infill_sections: list[InfillSection] = Field(min_length=1, max_length=200)
    shutter: Detail

    @model_validator(mode='after')
    def only_shutter(self):
        if self.shutter.topic != 'shutter_description':
            raise ValueError('Položka shutter musí doložit okenici/clonu nebo její nepřítomnost.')
        return self


def _components(calculation):
    if isinstance(calculation, variants.DoubleOpening):
        return [('outer/', calculation.outer_window), ('inner/', calculation.inner_window)]
    return [('', calculation)]


class Request(Model):
    calculation: Calculation
    metadata: Metadata

    @model_validator(mode='after')
    def exactly_the_calculated_components(self):
        frames = {prefix + row.id for prefix, c in _components(self.calculation) for row in c.frames}
        infills = {prefix + row.id: row for prefix, c in _components(self.calculation) for row in c.infills}
        for rows, expected, label in [(self.metadata.frame_sections, frames, 'rámů'),
                (self.metadata.infill_sections, set(infills), 'výplní')]:
            paths = [r.component_path for r in rows]
            if len(set(paths)) != len(paths) or set(paths) != expected:
                raise ValueError('Záznam musí popisovat právě všechny vypočtené části ' + label + '; ID se nesmějí opakovat.')
        for row in self.metadata.infill_sections:
            infill = infills[row.component_path]
            required = ({'glass_properties_and_emissivity', 'gas_gaps_and_fill', 'spacer_and_edge_position'}
                if infill.kind == 'glazing' else {'panel_thickness_and_description', 'spacer_and_edge_position'})
            if required - {x.topic for x in row.details}:
                raise ValueError('Průřez výplně postrádá vlastnosti skla/panelu, mezer nebo polohu okraje.')
            # Actual panes/panels always exist in their corresponding input;
            # their required properties cannot be waived as not applicable.
            mandatory = 'glass_properties_and_emissivity' if infill.kind == 'glazing' else 'panel_thickness_and_description'
            if next(x for x in row.details if x.topic == mandatory).applicability != 'documented':
                raise ValueError('Vlastnosti skutečně přítomné výplně musejí být doložené.')
        return self


def calculate(raw):
    r = Request.model_validate(raw)
    c = r.calculation
    result = (variants.double_window(c) if isinstance(c, variants.DoubleOpening)
        else variants.coupled_window(c) if isinstance(c, variants.CoupledOpening)
        else component.calculate(c))
    # Read operands from the typed source, never accept a caller's result or
    # an asserted PASS flag in place of re-evaluating the product calculation.
    operands = []
    for prefix, item in _components(c):
        for frame in item.frames:
            operands.append(dict(component_path=prefix+frame.id, operand='frame_Uf',
                area_m2=frame.projected_area_m2, u_w_m2k=frame.u_w_m2k,
                source_basis=frame.source_basis.model_dump(mode='json')))
        for infill in item.infills:
            operands.append(dict(component_path=prefix+infill.id, operand='glazing_Ug' if infill.kind == 'glazing' else 'panel_Up',
                area_m2=infill.projected_area_m2, u_w_m2k=infill.u_w_m2k,
                source_basis=infill.source_basis.model_dump(mode='json')))
        for edge in item.junctions:
            operands.append(dict(component_path=prefix+edge.id, operand='edge_psi',
                length_m=edge.length_m, psi_w_mk=edge.psi_w_mk,
                source_basis=edge.source_basis.model_dump(mode='json')))
    request = r.model_dump(mode='json')
    return dict(method='ISO10077-1-chapter7-calculation-record', source=SOURCE,
        input=request, input_sha256=component.digest(request),
        implementation_sha256=IMPLEMENTATION_SHA256,
        metadata=r.metadata.model_dump(mode='json'), calculation=result,
        sourced_operands=operands, product_report_u=component.product_report_u(result['u_w_m2k']),
        unrounded_u_w_m2k=result['u_w_m2k'],
        implementation_fields=result['implementation_fields'],
        drawings_content_independently_reviewed=False,
        supplier_numerical_model_validated_here=False,
        record_structure_complete=True, whole_PENB_accepted=False, can_issue=False)


OPERATORS = {'opening_calculation_record_iso10077': (Request, calculate)}
