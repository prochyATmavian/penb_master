"""Source specimen adoption: geometry/value checks, no annual calculation."""
from copy import deepcopy
import pytest
from backend import penb_product_application as p,penb_construction_preparation as prepare
from backend.models import demo_document
from backend.penb_assessment_models import Construction
from backend.penb_project_adapter import compile_project
from test_penb_legal_scope import basis
from test_penb_roof_contacts import document as roof_document
from test_penb_construction_preparation import request,with_window
from penb_examples import candidate


def exact(width=1.6,height=3,u=.8):
    return dict(method='source-exact-product-geometry',source_basis=basis('product-protocol'),
        product_identifier='SYNTHETIC product specimen',actual_product_identity_basis=basis('actual-identity'),
        declared_u_w_m2k=u,value_scope='whole_product_U_including_surface_resistances',
        area_convention='overall_projected_opening_area',application_conditions_basis=basis('application-conditions'),
        width_m=width,height_m=height,dimensions_basis=basis('specimen-dimensions'))


def configuration(doc,application):
    c=candidate(doc)
    c.constructions['source-glass']=Construction(kind='window',u_w_m2k=.8,capacity_j_m2k=0,
        effective_solar_transmittance=.4,opening_product_application=application)
    c.reference_un20['source-glass']=1.5;c.opening_constructions={'original-pane':'source-glass'}
    return c


def test_source_dimensions_bind_original_pane_not_numerical_fragment_boxes():
    d=roof_document();c=configuration(d,exact());before=d.model_dump_json()
    compiled=compile_project(d,c);r=compiled['geometry_audit']['product_application']
    assert len(r['rows'])==1 and r['actual_dimensions_checked']
    assert r['rows'][0]['actual_width_m']==1.6 and r['rows'][0]['actual_height_m']==3
    assert r['fragment_bounding_boxes_not_used'] and not r['can_issue']
    assert not r['rows'][0]['source_content_authenticated'] and d.model_dump_json()==before


def test_equal_area_but_different_aspect_ratio_cannot_reuse_specimen_U():
    d=roof_document();c=configuration(d,exact(width=2.4,height=2))
    with pytest.raises(ValueError,match='Skutečné rozměry'):compile_project(d,c)


def test_explicit_declared_range_is_inclusive_and_never_extrapolated():
    a=exact();a.pop('width_m');a.pop('height_m');a.pop('dimensions_basis')
    a.update(method='source-declared-product-size-range',minimum_width_m=1.6,maximum_width_m=2,
        minimum_height_m=2,maximum_height_m=3,fixed_U_across_declared_range_basis=basis('factory-fixed-U-range'))
    d=roof_document();compile_project(d,configuration(d,a))
    a['maximum_height_m']=2.99
    with pytest.raises(ValueError,match='Skutečné rozměry'):compile_project(d,configuration(d,a))


def test_actual_whole_U_cannot_be_replaced_by_glass_U_or_another_report():
    a=exact();a['declared_u_w_m2k']=.7
    with pytest.raises(ValueError,match='jiné celé výrobkové U'):configuration(roof_document(),a)


@pytest.mark.parametrize('value',[True,'1.6',float('inf'),float('nan'),0,-1])
def test_invalid_source_dimensions_rejected(value):
    a=exact();a['width_m']=value
    with pytest.raises(ValueError):p.Exact.model_validate(a)


def test_exact_outline_checks_actual_axes_shape_not_area_alone():
    d=roof_document();a=exact();a.pop('width_m');a.pop('height_m');a.pop('dimensions_basis')
    a.update(method='source-exact-product-outline',outline_m=[(0,0),(1.6,0),(1.6,3),(0,3)],
        width_axis_world=(0,1,0),height_axis_world=(0,0,1),installed_axes_and_outline_basis=basis('actual-pane-axes'))
    compile_project(d,configuration(d,a))
    a['outline_m']=[(0,0),(2.4,0),(2.4,2),(0,2)]
    with pytest.raises(ValueError,match='Skutečné rozměry'):compile_project(d,configuration(d,a))
    a['width_axis_world']=(1,0,0)
    with pytest.raises(ValueError,match='rovině'):compile_project(d,configuration(d,a))


def test_one_component_calculation_cannot_claim_an_unsourced_size_range():
    raw=with_window(request());calc=raw['source']['calculation']
    calc['infills'][0].update(solar_factor=.5,solar_factor_basis=basis())
    calc['solar_factor_definition']='already_angle_corrected'
    from backend.penb_opening_transmittance import calculate
    u=calculate(calc)['u_w_m2k']
    a=exact(width=raw['source']['calculation']['overall_projected_area_m2'],height=1,u=u)
    raw['opening_product_application']=a
    result=prepare.prepare(raw)
    assert result['construction']['opening_product_application']['width_m']==a['width_m']
    raw['opening_product_application']['height_m']=2
    with pytest.raises(ValueError,match='Celá plocha'):prepare.prepare(raw)
    source_range=exact(u=u)
    for key in ['width_m','height_m','dimensions_basis']:source_range.pop(key)
    source_range.update(method='source-declared-product-size-range',minimum_width_m=.5,maximum_width_m=3,
        minimum_height_m=.5,maximum_height_m=3,fixed_U_across_declared_range_basis=basis('not-a-range-derived-by-one-calculation'))
    raw['opening_product_application']=source_range
    with pytest.raises(ValueError,match='jedné velikosti'):prepare.prepare(raw)


def test_absent_application_preserves_old_serialization_and_compilation():
    d=demo_document('SYNTHETIC legacy product path');c=candidate(d)
    assert all('opening_product_application' not in x.model_dump(mode='json') for x in c.constructions.values())
    assert 'product_application' not in compile_project(d,c)['geometry_audit']
