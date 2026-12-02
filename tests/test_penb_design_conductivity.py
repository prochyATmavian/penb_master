"""Literal public-decree conversion; declared product lambda is not design lambda."""
import pytest
from backend.penb_constructions import Material, DeclaredInsulation
BASIS=dict(title='SYNTHETIC product declaration',edition='test 2026',sha256='a'*64,locator='product page 1')

@pytest.mark.parametrize('category,declared,uplift,expected',[
 ('absorbent',.035,.07,.03745),('less_absorbent',.031,.03,.03193),('non_absorbent',.036,0,.036),('absorbent',.035,.15,.04025)])
def test_public_annex5_minima_and_explicit_larger_uplift(category,declared,uplift,expected):
 conversion=DeclaredInsulation(method='cz264_annex5_simplified',declared_lambda_w_mk=declared,moisture_category=category,uplift_fraction=uplift,basis=BASIS)
 material=Material(name='SYNTHETIC insulation',kind='solid_nonmetal',basis=BASIS,declared_insulation=conversion)
 assert material.conductivity_w_mk==pytest.approx(expected,abs=1e-14)
 assert Material.model_validate(material.model_dump()).conductivity_w_mk==material.conductivity_w_mk

@pytest.mark.parametrize('category,uplift',[('absorbent',.06999),('less_absorbent',0)])
def test_below_minimum_rejected_without_clamping(category,uplift):
 with pytest.raises(ValueError,match='minima'):
  DeclaredInsulation(method='cz264_annex5_simplified',declared_lambda_w_mk=.035,moisture_category=category,uplift_fraction=uplift,basis=BASIS)

def test_supplied_design_value_must_match_and_no_double_uplift_on_revalidation():
 spec=dict(method='cz264_annex5_simplified',declared_lambda_w_mk=.035,moisture_category='absorbent',uplift_fraction=.07,basis=BASIS)
 with pytest.raises(ValueError,match='neodpovídá'):
  Material(name='wool',kind='solid_nonmetal',conductivity_w_mk=.035,declared_insulation=spec,basis=BASIS)
 m=Material(name='wool',kind='solid_nonmetal',declared_insulation=spec,basis=BASIS)
 for _ in range(3):m=Material.model_validate(m.model_dump())
 assert m.conductivity_w_mk==pytest.approx(.03745)
 for kind in ['solid_metal','air_layer','declared_resistance']:
  with pytest.raises(ValueError):Material(name='invalid',kind=kind,declared_insulation=spec,basis=BASIS)
