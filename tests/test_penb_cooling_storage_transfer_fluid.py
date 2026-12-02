"""Independent current Eq2 separate-fluid energy witnesses, not PCM acceptance."""
from copy import deepcopy
from fractions import Fraction as F
import pytest
from backend import penb_cooling_storage_state as state,penb_cooling_storage_dispatch as dispatch
from test_penb_cooling_storage_state import request,BASIS
from test_penb_cooling_storage_dispatch import case


def fluid():
    # Ten litres*1000kg/m³*.001kWh/(kgK)=.01kWh/K, distinct
    # from 20kg PCM withcp_s.002 andcp_l.003.
    return dict(source_basis=BASIS,equilibrium_applicability_basis=BASIS,
        temperature_model='thermal_equilibrium_with_phase_material',volume_l=10.,specific_heat_kwh_kgk=.001)


def selected(net=(.1,1.,1.35)):
    r=request('PCMg',net=net);r['initial_state']['equilibrated_transfer_fluid']=fluid()
    return r


def test_independent_two_material_capacity_crosses_solid_latent_liquid_once():
    r=selected();before=deepcopy(r);out=state.calculate_state_trajectory(r)
    # Solid + liquid carrier .04+.01=.05;3→5°C requires.1kWh.
    # Latent energy20*.1=2kWh; half melting1kWh; remaining1+5*.07=1.35.
    assert [h['state']['temperature_c'] for h in out['hourly']]==pytest.approx([5.,5.,10.])
    assert [h['state']['liquid_fraction'] for h in out['hourly']]==pytest.approx([0.,.5,1.])
    assert out['net_heat_applied_kwh']==pytest.approx(float(F(1,10)+F(1)+F(135,100)))
    m=out['state_method']
    assert m['solid_plus_fluid_heat_capacity_kwh_k']==pytest.approx(.05)
    assert m['liquid_plus_fluid_heat_capacity_kwh_k']==pytest.approx(.07)
    assert m['PCM_latent_heat_capacity_kwh']==2.
    assert out['terminal_state']['transfer_fluid_sensible_enthalpy_kwh']==pytest.approx(.05)
    assert out['maximum_balance_error_kwh']<1e-14 and r==before
    assert not m['literal_printed_general_PCM_equations_verified'] and not out['can_issue']


def test_reverse_cycle_restores_both_materials_without_free_initial_heat():
    r=selected(net=(.1,1.,1.35,-1.35,-1.,-.1));r['terminal_condition']='require_same_state_as_initial'
    out=state.calculate_state_trajectory(r)
    assert out['terminal_state']['temperature_c']==pytest.approx(3.)
    assert out['terminal_state']['liquid_fraction']==0.
    assert out['state_energy_change_kwh']==pytest.approx(0.,abs=1e-14)
    assert out['energy_balance_within_roundoff_budget']


def test_combined_phase_expansion_and_fluid_must_fit_the_one_physical_vessel():
    r=selected();r['product']['volume_l']=30.
    # Solid20/900m³ +fluid.010m³ >.030m³; each alone would fit.
    with pytest.raises(ValueError,match='fit'):state.calculate_state_trajectory(r)


def test_separate_fluid_uses_its_own_cp_and_the_transport_density():
    r=selected(net=(.12,));r['product']['storage_liquid_density_kg_m3']=2000.
    out=state.calculate_state_trajectory(r)
    assert out['state_method']['transfer_fluid_heat_capacity_kwh_k']==pytest.approx(.02)
    assert out['terminal_state']['temperature_c']==pytest.approx(5.)
    assert out['terminal_state']['liquid_fraction']==pytest.approx(0.,abs=1e-14)


@pytest.mark.parametrize('missing',['source_basis','equilibrium_applicability_basis','temperature_model','specific_heat_kwh_kgk','volume_l'])
def test_no_guessed_equilibrium_or_fluid_properties(missing):
    r=selected();r['initial_state']['equilibrated_transfer_fluid'].pop(missing)
    with pytest.raises(ValueError):state.Trajectory.model_validate(r)


def test_absent_fluid_preserves_old_input_and_physical_results():
    raw=request('PCMg');parsed=state.Trajectory.model_validate(raw)
    assert 'equilibrated_transfer_fluid' not in parsed.model_dump(mode='json')['initial_state']
    out=state.calculate_state_trajectory(parsed)
    assert out['state_method']['classification']=='explicit_uniform_enthalpy_interpretation_not_literal_Eq15_22'
    assert 'transfer_fluid_temperature_c' not in out['terminal_state']


def test_controller_temperature_bound_and_initial_stock_use_combined_enthalpy():
    r=case('PCMg',needs=(.14,),available=(0.,));r['initial_state']['equilibrated_transfer_fluid']=fluid()
    r['initial_state'].update(temperature_c=8.,liquid_fraction=1.)
    r['hourly'][0]['required_supply_temperature_c']=9.
    domain=dispatch.state_domain(r)
    # maximum20*.1+(.06+.01)*(10-5)=2.35;
    # initial20*.1+.07*(8-5)=2.21; warm ceiling9°C=2.28.
    assert domain['initial_state_energy_kwh']==pytest.approx(2.21)
    assert domain['initial_cooling_stock_kwh']==pytest.approx(.14)
    out=dispatch.calculate(r);h=out['hourly'][0]
    assert h['delivered_cooling_kwh']==pytest.approx(.07)
    assert h['unmet_cooling_kwh']==pytest.approx(.07)
    assert h['state']['temperature_c']==pytest.approx(9.)
    reselected=dispatch.with_initial_cooling_stock(r,.14)
    assert reselected['initial_state']['temperature_c']==pytest.approx(8.)
    assert reselected['initial_state']['equilibrated_transfer_fluid']==fluid()


def test_equilibrium_interpretation_uses_temperature_difference_not_Celsius_origin():
    a=selected();b=deepcopy(a);b['product']['phase_change_temperature_c']+=10.
    for k in ('temperature_c','minimum_temperature_c','maximum_temperature_c'):b['initial_state'][k]+=10.
    ra,rb=state.calculate_state_trajectory(a),state.calculate_state_trajectory(b)
    assert ra['state_energy_change_kwh']==pytest.approx(rb['state_energy_change_kwh'])
    assert ra['terminal_state']['liquid_fraction']==rb['terminal_state']['liquid_fraction']
    assert rb['terminal_state']['temperature_c']-ra['terminal_state']['temperature_c']==pytest.approx(10.)


def test_controller_closed_two_material_cycle_keeps_source_and_pump_books_separate():
    r=case('PCMg',needs=(.07,0.),available=(0.,.07),terminal_condition='require_same_state_as_initial')
    r['initial_state'].update(temperature_c=8.,liquid_fraction=1.,equilibrated_transfer_fluid=fluid())
    for h in r['hourly']:h.update(required_supply_temperature_c=9.,charge_target_cooling_kwh=.14)
    out=dispatch.calculate(r)
    assert out['cyclic_state_closed']
    assert out['terminal_state']['temperature_c']==pytest.approx(8.)
    assert out['totals']['generator_electricity_kwh']==pytest.approx(.07/4)
    # Hydraulic medium properties belong to the sourced pump circuit;
    # the new storage-medium capacity does not replace its rho,cp or flow.
    assert out['totals']['distribution_pump_electricity_kwh']==pytest.approx(.07/50*.1)
    assert out['totals']['generation_pump_electricity_kwh']==pytest.approx(.07/50*.2)


def test_same_new_state_is_available_through_existing_extended_operation():
    from backend import penb_extended_methods as extended
    c=selected();direct=state.calculate_state_trajectory(c)
    via=extended.calculate(dict(operation='cooling_storage_state_trajectory',payload=c))
    assert via==direct
    assert 'equilibrated_transfer_fluid' in str(extended.contract())


def test_new_material_state_reaches_existing_annual_source_and_electric_book(monkeypatch):
    """Complete authored service ports; the annual building PDE is forbidden."""
    from backend import epb_building,penb_systems
    from backend import penb_local_cold_main as main
    from test_penb_local_cold_main import context,cold_design,active
    building,services,thermal,cfg=context(cooling=True)
    raw=cold_design(building,services,'PCMg')
    raw['initial_state']['equilibrated_transfer_fluid']=fluid()
    selected=active(cold_storage={'actual':raw})
    def forbidden(*a,**k):pytest.fail('Source composition must not start whole-building verification')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    result=penb_systems.calculate(thermal,services,cfg,
        local_cold_context=main.RuntimeContext(selected,building,building,'actual'))
    book=result['local_cold_source_ports']['cold_storage'];physical=book['calculation']
    assert physical['cyclic_state_closed'] and physical['storage_state_domain_satisfied']
    assert physical['state_method']['transfer_fluid_heat_capacity_kwh_k']==pytest.approx(.01)
    assert physical['totals']['required_generator_extraction_kwh']==pytest.approx(876.)
    expected=8760*(.1/4+.1/50*(.2+.1))
    assert result['carrier_end_uses_kwh']['electricity']['cooling']==pytest.approx(expected)
    assert not book['can_issue']
