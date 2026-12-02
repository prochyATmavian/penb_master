import pytest

from backend import penb_other_control_curve as curve
B=dict(title='Authored independent product grid',edition='test-fixture-not-standard',sha256='0'*64,locator='independent bilinear operands; not field data')

def source():
    d=dict(method='manufacturer_bilinear_OTHER45b_velocity_and_actual_recovery_air_path',source_basis=B,
      argument_boundary='same_actual39_selected_air_path_and_velocity43_no_thermal_to_moisture_efficiency_guess',
      applicability='documented_nonrotating_bypass_product_on_declared_state_domain_no_frost',state_domain=dict(source_basis=B),slices=[])
    for name,a,b in [('before_supply_temperature_c',-30.,50.),('actual_extract_inlet_temperature_c',-20.,50.),('before_supply_humidity_ratio_kg_kg',0.,.04),('actual_extract_inlet_humidity_ratio_kg_kg',0.,.04)]:
        d['state_domain']['minimum_'+name]=a;d['state_domain']['maximum_'+name]=b
    for f,values in [(0.,[0.,0.]),(.5,[.25,.2]),(1.,[1.,.8])]:
        d['slices'].append(dict(recovery_air_path_fraction=f,points=[dict(velocity43_m_s=v,moisture_factor45b=x)for v,x in zip([0.,2.],values)]))
    return d


def args():return dict(velocity=1.,air_path=.25,before_supply_temperature_c=10.,actual_extract_inlet_temperature_c=20.,before_supply_humidity_ratio_kg_kg=.002,actual_extract_inlet_humidity_ratio_kg_kg=.006)


def test_bilinear_is_not_an_unowned_thermal_fraction_times_full_curve():
    s=curve.Source.model_validate(source());r=curve.factor(s,**args())
    assert r==pytest.approx(.1125,abs=1e-15)
    assert r!=pytest.approx(.25*.9)
    assert curve.factor(s,**dict(args(),air_path=0.))==0.
    assert curve.factor(s,**dict(args(),air_path=1.))==pytest.approx(.9,abs=1e-15)


@pytest.mark.parametrize('fault',['missing_zero','missing_one','unordered','axes','positive_bypass','temperature','missing_basis'])
def test_incomplete_grid_or_domain_rejects(fault):
    d=source()
    if fault=='missing_zero':d['slices'][0]['recovery_air_path_fraction']=.1
    elif fault=='missing_one':d['slices'][-1]['recovery_air_path_fraction']=.9
    elif fault=='unordered':d['slices'].reverse()
    elif fault=='axes':d['slices'][1]['points'][1]['velocity43_m_s']=3.
    elif fault=='positive_bypass':d['slices'][0]['points'][0]['moisture_factor45b']=.1
    elif fault=='temperature':d['state_domain']['minimum_before_supply_temperature_c']=60.
    else:d.pop('source_basis')
    with pytest.raises(ValueError):curve.Source.model_validate(d)


@pytest.mark.parametrize('key,value',[('velocity',3.),('air_path',-.1),('before_supply_temperature_c',-40.),('actual_extract_inlet_temperature_c',60.),('before_supply_humidity_ratio_kg_kg',.05),('actual_extract_inlet_humidity_ratio_kg_kg',.05),('air_path',True)])
def test_no_extrapolated_or_boolean_operands(key,value):
    with pytest.raises(ValueError):curve.factor(curve.Source.model_validate(source()),**dict(args(),**{key:value}))
