"""Final ISO 6946:2017 F.5 geometry, not a pre-publication workbook."""
import math
import pytest
from backend import penb_constructions as c

BASIS=dict(title='Authored explicit F.5 geometry',edition='2026',sha256='a'*64,locator='Hand input: d0=.2, lambda=.04, Rtotal=5.15')


def assembly(method='fasteners_full_f3_2',**extra):
    calculation=dict(method=method,penetration='full_perpendicular',insulation_layer_id='insulation',homogeneous_reference_section_id='solid',
        conductivity_w_mk=50,cross_section_m2=.00002,density_per_m2=4,counted_in_base_model=False,
        both_ends_touch_metal_cladding=False,only_crosses_unfilled_cavity=False,**extra)
    if method=='fasteners_recessed_f3_2':calculation['penetration']='recessed_perpendicular'
    if method=='fasteners_oblique_f3_2':calculation['penetration']='full_oblique'
    return dict(name='Synthetic explicit anchor geometry',scope='opaque_plane_air_to_air',source_basis=BASIS,input_status='documented',
        layout_note='One homogeneous bridge-free insulation layer; explicit absence of voids and rain.',surface_resistance_inside_m2k_w=.11,
        surface_resistance_outside_m2k_w=.04,surface_resistance_basis=BASIS,layers=[dict(id='insulation',name='Insulation',thickness_m=.2)],
        sections=[dict(id='solid',area_fraction=1,materials=dict(insulation=dict(name='Insulation',kind='solid_nonmetal',conductivity_w_mk=.04,basis=BASIS)))],
        corrections=[dict(kind='air_voids',status='not_applicable',note='Explicit synthetic absence.'),dict(kind='mechanical_fasteners',status='calculated',basis=BASIS,note='Explicit anchor geometry.',calculation=calculation),dict(kind='inverted_roof',status='not_applicable',note='Not an inverted roof.')],correction_policy='apply_all')


def correction(raw):return c.calculate(c.Assembly.model_validate(raw))['correction_calculations'][1]


def test_recessed_length_changes_alpha_denominator_and_penetrated_resistance():
    full=correction(assembly())
    # For d1=d0/2, alpha and denominator cancel while R1² is one quarter;
    # using the full insulation resistance would miss this exact distinction.
    half=correction(assembly('fasteners_recessed_f3_2',penetrated_length_m=.1))
    assert half['delta_u_w_m2k']==pytest.approx(full['delta_u_w_m2k']/4,abs=1e-14)
    assert half['coefficient']==pytest.approx(.4) and half['affected_resistance_m2k_w']==2.5
    assert half['reference_resistance_m2k_w']==pytest.approx(5.15)
    limit=correction(assembly('fasteners_recessed_f3_2',penetrated_length_m=.2))
    assert limit['delta_u_w_m2k']==pytest.approx(full['delta_u_w_m2k'])


@pytest.mark.parametrize('angle',[15,30,60,80])
def test_full_oblique_length_is_geometrical_not_normal_thickness(angle):
    normal=correction(assembly())
    length=.2/math.cos(math.radians(angle))
    tilted=correction(assembly('fasteners_oblique_f3_2',penetrated_length_m=length,angle_from_normal_deg=angle))
    assert tilted['delta_u_w_m2k']==pytest.approx(normal['delta_u_w_m2k']*math.cos(math.radians(angle)),abs=1e-14)
    assert tilted['affected_resistance_m2k_w']==5 and tilted['coefficient']==.8


@pytest.mark.parametrize('method,extra',[
    ('fasteners_recessed_f3_2',dict(penetrated_length_m=.21)),
    ('fasteners_oblique_f3_2',dict(penetrated_length_m=.2,angle_from_normal_deg=60)),
])
def test_inconsistent_anchor_geometry_is_rejected(method,extra):
    with pytest.raises(ValueError):correction(assembly(method,**extra))


def test_detailed_metal_cladding_exclusion_survives_new_geometry():
    raw=assembly('fasteners_recessed_f3_2',penetrated_length_m=.1)
    raw['corrections'][1]['calculation']['both_ends_touch_metal_cladding']=True
    with pytest.raises(ValueError,match='ISO 10211'):correction(raw)
