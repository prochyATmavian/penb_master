"""Published source example, selected table facts and bounded property inputs."""
import pytest
from backend import penb_czech_design_properties as cz

BASIS=dict(title='Source-bound test operands independently specified',edition='2026-10-29',
    sha256='0064f75c49fd7d2a9d2d4825bdd48dc958c4dac2b8b1c2aba20fbb25e90a58d0',
    locator='Supplied CSN730540-3:2005; individually visually read source clauses')


def winter(region,altitude):
    return cz.WinterDesignTemperature.model_validate(dict(method='CSN730540-3:2005-region-altitude-Eq30_31',
        source_basis=BASIS,temperature_region=region,region_identification_basis=BASIS,
        altitude_m=altitude,altitude_basis=BASIS))


def test_published_Varnsdorf_source_example_not_generated_target():
    # Printed25 note4/PDF72 explicitly publishes332m, region1, -13.16 -> -14C.
    r=cz.winter_design_temperature(winter(1,332))
    assert r['unrounded_temperature_c']==pytest.approx(-13.16,abs=1e-13)
    assert r['winter_design_outdoor_temperature_c']==-14


@pytest.mark.parametrize('region,altitude,expected',[(1,100,-12),(2,100,-14),(2,300,-15),(3,100,-16),(4,100,-18),(1,300,-13)])
def test_exact_table_bases_and_colder_integer_boundaries(region,altitude,expected):
    r=cz.winter_design_temperature(winter(region,altitude))
    assert r['winter_design_outdoor_temperature_c']==expected
    assert r['not_an_hourly_weather_or_ground_boundary']


def test_concrete_table_characteristic_is_not_external_design_value():
    base=dict(row='concrete_2300',actual_material_identification_basis=BASIS,
        interior_vapour_partial_pressure_pa=1491,no_condensation_in_internal_component=True)
    inside=cz.concrete_material(cz.ConcreteSelection.model_validate(dict(**base,use='internal_noncondensing_characteristic')))
    outside=cz.concrete_material(cz.ConcreteSelection.model_validate(dict(**base,use='direct_A1_design')))
    assert inside['conductivity_w_mk']==1.16 and outside['conductivity_w_mk']==1.36
    assert inside['density_kg_m3']==2300 and inside['specific_heat_j_kgk']==1020
    assert inside['volumetric_capacity_j_m3k']==2346000
    with pytest.raises(ValueError):cz.ConcreteSelection.model_validate(dict(**base,use='direct_A1_design',unknown='x'))


def test_catalogue_facts_are_available_without_claiming_applied_design_value():
    base=dict(row='concrete_2300',actual_material_identification_basis=BASIS)
    r=cz.concrete_material(dict(**base,use='catalogue_row_only'))
    assert r['conductivity_w_mk'] is None and not r['applied_conductivity_selected']
    assert r['characteristic_conductivity_w_mk']==1.16 and r['A1_design_conductivity_w_mk']==1.36
    for mode in ['direct_A1_design','internal_noncondensing_characteristic']:
        with pytest.raises(ValueError):cz.ConcreteSelection.model_validate(dict(**base,use=mode))
        with pytest.raises(ValueError):cz.ConcreteSelection.model_validate(dict(**base,use=mode,interior_vapour_partial_pressure_pa=1492))
    direct=cz.concrete_material(dict(**base,use='direct_A1_design',interior_vapour_partial_pressure_pa=1491))
    assert direct['conductivity_w_mk']==1.36 and direct['applied_conductivity_selected']
    for condition in [None,False]:
        with pytest.raises(ValueError):cz.ConcreteSelection.model_validate(dict(**base,
            use='internal_noncondensing_characteristic',interior_vapour_partial_pressure_pa=1491,
            no_condensation_in_internal_component=condition))


def test_explicit_moisture_inputs_with_predeclared_rational_reference():
    # 1.16*(1+1*.08*(3-1.5))=1.2992 ->1.299W/(mK).
    req=cz.ConductivityConversion.model_validate(dict(source_basis=BASIS,method='known_moisture_Eq3_4',
        characteristic_lambda_w_mk=1.16,interior_vapour_partial_pressure_pa=2000,
        no_condensation_in_internal_component=False,z1=1,moisture_coefficient_Zu=.08,
        characteristic_moisture_mass_percent=1.5,design_moisture_mass_percent=3,
        coefficients_or_moisture_basis=BASIS))
    r=cz.design_conductivity(req)
    assert r['unrounded_design_lambda_w_mk']==pytest.approx(1.2992)
    assert r['design_lambda_w_mk']==1.299
    bad=req.model_copy(update={'z2':1.})
    with pytest.raises(ValueError):cz.design_conductivity(bad)


def test_dry_vs_defined_hygroscopic_storage_are_explicit_methods():
    dry=cz.MaterialHeatStorage(source_basis=BASIS,dry_density_kg_m3=1000,dry_specific_heat_j_kgk=1000,
        method='dry_approximation_Eq5_9',hygroscopic_material_confirmed=False)
    r=cz.material_heat_storage(dry)
    assert r['density_kg_m3']==1000 and r['specific_heat_j_kgk']==1000
    wet=dry.model_copy(update={'method':'hygroscopic_known_moisture_Eq6_10',
        'hygroscopic_material_confirmed':True,'design_moisture_mass_percent':10.})
    w=cz.material_heat_storage(wet)
    assert w['density_kg_m3']==1100
    assert w['unrounded_specific_heat_j_kgk']==pytest.approx(295650/242,rel=1e-14)
    assert w['specific_heat_j_kgk']==1222
    with pytest.raises(ValueError):cz.material_heat_storage(wet.model_copy(update={'hygroscopic_material_confirmed':False}))


def test_unknown_pressure_or_wrong_correction_route_not_silently_accepted():
    req=dict(source_basis=BASIS,method='internal_noncondensing_Eq1',characteristic_lambda_w_mk=1.16,
        interior_vapour_partial_pressure_pa=1492,no_condensation_in_internal_component=True)
    with pytest.raises(ValueError):cz.design_conductivity(cz.ConductivityConversion.model_validate(req))
