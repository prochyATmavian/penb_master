"""ISO10077 ch.7 operand/drawing coverage; no whole-building comparison."""
from copy import deepcopy
import pytest

from backend import penb_opening_record as r
from backend import penb_opening_transmittance as u
from backend import penb_construction_preparation as p
from test_penb_opening_transmittance import opening, BASIS
from test_penb_construction_preparation import request as construction_request, with_window
from test_penb_opening_variants import double_input, coupled_input


def detail(topic, status='documented'):
    return dict(topic=topic, applicability=status, source_basis=BASIS,
        description='Synthetic documented section detail; not an actual product declaration.')


def metadata(calculation):
    frames=[]; infills=[]
    parts=[('outer/',calculation['outer_window']),('inner/',calculation['inner_window'])] if 'outer_window' in calculation else [('',calculation)]
    for prefix,c in parts:
        for x in c['frames']:
            frames.append(dict(component_path=prefix+x['id'], material='wood',cross_section_drawing=BASIS,
                projected_inner_outer_areas=BASIS,details=[detail('frame_thickness')]))
        for x in c['infills']:
            topics=(['glass_properties_and_emissivity','gas_gaps_and_fill','spacer_and_edge_position']
                if x['kind']=='glazing' else ['panel_thickness_and_description','spacer_and_edge_position'])
            infills.append(dict(component_path=prefix+x['id'],cross_section_drawing=BASIS,
                details=[detail(t) for t in topics]))
    return dict(organization='Synthetic component test laboratory',calculated_on='2026-11-01',
        product_identifier='SYNTHETIC exact calculation operands', overall_view_from_inside=BASIS,
        area_and_edge_definitions='ISO10077-projected-frame-visible-infill-and-edge-perimeters',
        frame_sections=frames,infill_sections=infills,shutter=detail('shutter_description','not_applicable'))


@pytest.mark.parametrize('factory',[opening,double_input,coupled_input])
def test_record_recomputes_the_actual_variant_and_preserves_sources(factory):
    c=factory(); payload=dict(calculation=c,metadata=metadata(c)); before=deepcopy(payload)
    result=r.calculate(payload)
    assert result['input']==r.Request.model_validate(payload).model_dump(mode='json') and payload==before
    assert result['unrounded_u_w_m2k']==result['calculation']['u_w_m2k']
    assert result['implementation_fields']['u_w_m2k']==result['unrounded_u_w_m2k']
    assert result['product_report_u']['significant_digits']==2
    assert result['sourced_operands'] and all(x['source_basis']==BASIS for x in result['sourced_operands'])
    assert result['record_structure_complete'] and not result['drawings_content_independently_reviewed']
    assert not result['supplier_numerical_model_validated_here'] and not result['can_issue']


@pytest.mark.parametrize('raw,text',[(1.049,'1.0'),(1.05,'1.1'),(.999,'1.0'),(.00994,'0.0099'),
    (.00995,'0.010'),(19.99,'20'),(100.0,'100')])
def test_report_two_significant_digits_never_round_the_physical_operand(raw,text):
    report=u.product_report_u(raw)
    assert report['text_w_m2k']==text
    assert report['unrounded_u_w_m2k']==raw
    assert report['calculation_uses_unrounded_value']


@pytest.mark.parametrize('mutation',[
    lambda m:m['frame_sections'].clear(),
    lambda m:m['infill_sections'].clear(),
    lambda m:m['frame_sections'][0].update(component_path='unknown'),
    lambda m:m['infill_sections'].append(deepcopy(m['infill_sections'][0])),
    lambda m:m['frame_sections'][0].update(details=[]),
    lambda m:m['frame_sections'][0].update(material='PVC'),
    lambda m:m['infill_sections'][0]['details'].pop(),
    lambda m:m['infill_sections'][0]['details'][0].update(applicability='not_applicable'),
    lambda m:m['shutter'].update(topic='frame_thickness'),
])
def test_uncovered_or_duplicate_product_parts_cannot_claim_a_complete_record(mutation):
    c=opening();m=metadata(c);mutation(m)
    with pytest.raises(ValueError):r.calculate(dict(calculation=c,metadata=m))


def test_metal_and_PVC_details_are_conditional_not_invented_defaults():
    c=opening();m=metadata(c);frame=m['frame_sections'][0]
    frame.update(material='metal',details=[detail(x) for x in
        ['thermal_break_geometry','air_chambers','developed_frame_area','point_join_spacing']])
    assert r.calculate(dict(calculation=c,metadata=m))['record_structure_complete']
    frame.update(material='PVC',details=[detail('frame_thickness'),detail('air_chambers'),
        detail('metal_reinforcement','not_applicable')])
    assert r.calculate(dict(calculation=c,metadata=m))['record_structure_complete']


def test_record_enters_ordinary_source_group_and_merge_is_idempotent():
    request=with_window(construction_request());c=request['source']['calculation']
    c['infills'][0].update(solar_factor=.55,solar_factor_basis=BASIS)
    c['solar_factor_definition']='already_angle_corrected'
    request['opening_record_metadata']=metadata(c)
    prepared=p.prepare(request)
    stored=prepared['input_entry']['value']['opening_calculation_records']['window']
    assert stored==prepared['technical_record']
    assert prepared['construction']['u_w_m2k']==stored['unrounded_u_w_m2k']
    assert prepared['construction']['u_w_m2k']!=stored['product_report_u']['value_w_m2k']
    request['existing_input_entry']=prepared['input_entry']
    again=p.prepare(request)
    assert again['technical_record']==stored
    request['existing_input_entry']=again['input_entry']
    assert p.prepare(request)['input_entry']==again['input_entry']


def test_original_declared_product_does_not_require_reinventing_a_product_calculation():
    request=construction_request()
    request['opening_record_metadata']=metadata(opening())
    with pytest.raises(ValueError,match='výpočtový záznam|Výpočtový záznam'):p.prepare(request)
