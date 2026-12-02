"""Independent arithmetic from supplied current ISO52000-1 and Czech Opr1.

Authored targets precede the new implementation. Source506178, printed53–56,
69–74 were directly viewed; correction516448 both pages directly viewed.
These tests do not choose national factors, validate production models or
promote legal/whole-PENB acceptance. No annual thermal solve is permitted.
"""
import copy
import importlib

import numpy as np
import pytest


@pytest.fixture
def engine():
    return importlib.import_module('backend.penb_iso52000')


@pytest.fixture(autouse=True)
def no_annual_thermal_solves(monkeypatch):
    from backend import epb_building,epb_research,penb_hourly
    def forbidden(*args,**kwargs):
        raise AssertionError('ISO52000 accounting acceptance must not invoke annual thermal solvers')
    for module in [epb_building,epb_research,penb_hourly]:
        monkeypatch.setattr(module,'calculate',forbidden)


def delivered():
    # Per-interval energies, not mean powers: electricity=[1,2], gas=[3,4].
    return dict(electricity=dict(heating=[1.,1.],lighting=[0.,1.]),
        gas=dict(heating=[3.,4.],dhw=[0.,0.]))


def factors():
    return dict(electricity=[2.,3.],gas=1.)


def _series(result,key):
    return np.asarray(result['series'][key],dtype=float)


def test_interval_factors_are_applied_before_annual_aggregation_and_preserve_input(engine):
    d=delivered();f=factors();original=(copy.deepcopy(d),copy.deepcopy(f))
    r=engine.weighted_ledger(d,f)
    np.testing.assert_allclose(_series(r,'weighted_delivered_kwh'),[5.,10.],rtol=0,atol=1e-12)
    np.testing.assert_allclose(_series(r,'weighted_exported_kwh'),[0.,0.],rtol=0,atol=1e-12)
    np.testing.assert_allclose(_series(r,'weighted_net_kwh'),[5.,10.],rtol=0,atol=1e-12)
    assert r['annual']['weighted_net_kwh']==pytest.approx(15.,rel=0,abs=1e-12)
    assert (d,f)==original


@pytest.mark.parametrize('k_exp,expected_export,expected_net,annual',[
    (0.,[8.,2.],[-3.,8.],5.),
    (.5,[14.,4.],[-9.,6.],-3.),
    (1.,[20.,6.],[-15.,4.],-11.),
])
def test_export_keeps_stepA_and_applies_k_only_to_B_minus_A(engine,k_exp,expected_export,expected_net,annual):
    r=engine.weighted_ledger(delivered(),factors(),exported={'electricity':[4.,2.]},
        export_step_a_factors={'electricity':[2.,1.]},
        export_step_b_factors={'electricity':[5.,3.]},k_exp=k_exp)
    np.testing.assert_allclose(_series(r,'weighted_exported_kwh'),expected_export,rtol=0,atol=1e-12)
    np.testing.assert_allclose(_series(r,'weighted_net_kwh'),expected_net,rtol=0,atol=1e-12)
    assert r['annual']['weighted_net_kwh']==pytest.approx(annual,rel=0,abs=1e-12)


def test_negative_weighted_net_is_not_clipped_to_zero(engine):
    r=engine.weighted_ledger({'electricity':{'lighting':[0.]}},{'electricity':2.1},
        exported={'electricity':[3.]},export_step_a_factors={'electricity':0.},
        export_step_b_factors={'electricity':2.1},k_exp=1.)
    assert _series(r,'weighted_net_kwh')[0]==pytest.approx(-6.3)
    assert r['annual']['weighted_net_kwh']==pytest.approx(-6.3)


def test_split_services_and_permutation_do_not_change_carrier_weighted_energy(engine):
    a=engine.weighted_ledger(delivered(),factors())
    b=engine.weighted_ledger({'gas':{'combined':[3.,4.]},'electricity':{'combined':[1.,2.]}},factors())
    np.testing.assert_allclose(_series(a,'weighted_net_kwh'),_series(b,'weighted_net_kwh'),rtol=0,atol=1e-12)


def test_constant_factor_is_equivalent_to_same_factor_per_interval(engine):
    a=engine.weighted_ledger(delivered(),{'electricity':2.,'gas':1.})
    b=engine.weighted_ledger(delivered(),{'electricity':[2.,2.],'gas':[1.,1.]})
    np.testing.assert_array_equal(_series(a,'weighted_net_kwh'),_series(b,'weighted_net_kwh'))


@pytest.mark.parametrize('bad_value',[-1.,float('nan'),float('inf'),True])
def test_bad_delivered_energy_is_rejected(engine,bad_value):
    d=delivered();d['electricity']['heating']=[bad_value,1.]
    with pytest.raises((ValueError,TypeError)):
        engine.weighted_ledger(d,factors())


@pytest.mark.parametrize('bad_factor',[-1.,float('nan'),float('inf'),True])
def test_bad_weighting_factor_is_rejected(engine,bad_factor):
    with pytest.raises((ValueError,TypeError)):
        engine.weighted_ledger(delivered(),{'electricity':bad_factor,'gas':1.})


@pytest.mark.parametrize('bad',[
    {'electricity':[2.]},
    {'electricity':[[2.,3.]],'gas':1.},
    {'electricity':[2.,3.,4.],'gas':1.},
])
def test_missing_or_incompatible_factors_are_not_broadcast_or_truncated_silently(engine,bad):
    with pytest.raises((ValueError,TypeError)):
        engine.weighted_ledger(delivered(),bad)


def test_mismatched_carrier_service_clock_is_rejected(engine):
    d=delivered();d['gas']['heating']=[3.]
    with pytest.raises((ValueError,TypeError)):
        engine.weighted_ledger(d,factors())


@pytest.mark.parametrize('kwargs',[
    {},
    {'export_step_a_factors':{'electricity':.2},'k_exp':.5},
    {'export_step_b_factors':{'electricity':2.1},'k_exp':.5},
    {'export_step_a_factors':{'electricity':.2},'export_step_b_factors':{'electricity':2.1}},
])
def test_export_requires_explicit_stepA_stepB_and_k_selection(engine,kwargs):
    with pytest.raises((ValueError,TypeError)):
        engine.weighted_ledger(delivered(),factors(),exported={'electricity':[4.,2.]},**kwargs)


@pytest.mark.parametrize('bad_k',[-.01,1.01,float('nan'),float('inf'),True])
def test_invalid_export_choice_is_rejected(engine,bad_k):
    with pytest.raises((ValueError,TypeError)):
        engine.weighted_ledger(delivered(),factors(),exported={'electricity':[4.,2.]},
            export_step_a_factors={'electricity':.2},export_step_b_factors={'electricity':2.1},k_exp=bad_k)


@pytest.mark.parametrize('bad_export',[[-1.,2.],[float('nan'),2.],[4.],[True,2.]])
def test_invalid_export_energy_or_clock_is_rejected(engine,bad_export):
    with pytest.raises((ValueError,TypeError)):
        engine.weighted_ledger(delivered(),factors(),exported={'electricity':bad_export},
            export_step_a_factors={'electricity':.2},export_step_b_factors={'electricity':2.1},k_exp=.5)


def electricity_case(engine,**changes):
    raw=dict(method='ISO52000-1:2017-hourly-pv-wind-no-storage',
        source_basis=dict(title='Independently authored synthetic accounting factors',edition='2026-10-27',
            sha256='a'*64,locator='Authored explicit factors and Figure7 source quantities; not Czech default factors or measured production'),
        weighting='nonrenewable_primary',epb_load_kwh=[70.],non_epb_load_kwh=[30.],
        production_kwh=[198.],grid_delivered_factor=2.1,production_factor=.2,
        export_grid_factor=2.,export_non_epb_factor=1.5,k_exp=.5)
    raw.update(changes)
    return engine.ElectricityBalance.model_validate(raw)


def test_figure7_distinguishes_assessment_export_from_grid_export_and_nonEPB(engine):
    r=engine.calculate_electricity(electricity_case(engine))
    targets=dict(production_kwh=198.,epb_self_use_kwh=70.,assessment_export_kwh=128.,
        non_epb_self_use_kwh=30.,grid_export_kwh=98.,grid_delivered_kwh=0.,
        weighted_delivered_kwh=39.6,weighted_export_step_a_kwh=25.6,
        weighted_export_step_ab_kwh=215.4,weighted_exported_kwh=133.3,weighted_net_kwh=-93.7)
    for k,value in targets.items():
        assert _series(r,k)==pytest.approx([value],rel=0,abs=1e-11),k
        assert r['annual'][k]==pytest.approx(value,rel=0,abs=1e-11),k
    assert not r['can_issue']


def test_kexp_zero_excludes_export_production_resources_but_retains_EPself_resources(engine):
    r=engine.calculate_electricity(electricity_case(engine,k_exp=0.))
    # Net contribution comes from EPB70kWh*self-source factor0.2=14kWh.
    assert r['annual']['weighted_net_kwh']==pytest.approx(14.)
    assert r['annual']['weighted_exported_kwh']==pytest.approx(25.6)


def test_nonEPB_grid_import_is_not_added_to_the_assessed_EPdelivery(engine):
    r=engine.calculate_electricity(electricity_case(engine,epb_load_kwh=[70.],
        non_epb_load_kwh=[100.],production_kwh=[20.]))
    assert r['annual']['epb_self_use_kwh']==20.
    assert r['annual']['non_epb_self_use_kwh']==0.
    assert r['annual']['grid_delivered_kwh']==50.
    assert r['annual']['assessment_export_kwh']==0.
    assert r['annual']['weighted_net_kwh']==pytest.approx(109.)


def test_hourly_matching_does_not_credit_summer_or_later_production_to_previous_load(engine):
    r=engine.calculate_electricity(electricity_case(engine,
        epb_load_kwh=[10.,0.],non_epb_load_kwh=[0.,0.],production_kwh=[0.,10.],
        production_factor=0.,k_exp=0.))
    np.testing.assert_array_equal(_series(r,'epb_self_use_kwh'),[0.,0.])
    np.testing.assert_array_equal(_series(r,'grid_delivered_kwh'),[10.,0.])
    np.testing.assert_array_equal(_series(r,'grid_export_kwh'),[0.,10.])
    assert r['annual']['weighted_net_kwh']==pytest.approx(21.)


def test_time_dependent_source_grid_and_destination_factors_preserve_both_equations(engine):
    r=engine.calculate_electricity(electricity_case(engine,epb_load_kwh=[8.,1.],
        non_epb_load_kwh=[0.,2.],production_kwh=[5.,5.],grid_delivered_factor=[2.,3.],
        production_factor=[.2,.3],export_grid_factor=[2.,4.],export_non_epb_factor=[1.,2.]))
    np.testing.assert_allclose(_series(r,'weighted_delivered_kwh'),[7.,1.5],rtol=0,atol=1e-12)
    np.testing.assert_allclose(_series(r,'weighted_exported_kwh'),[0.,6.6],rtol=0,atol=1e-12)
    np.testing.assert_allclose(_series(r,'weighted_net_kwh'),[7.,-5.1],rtol=0,atol=1e-12)
    assert r['annual']['weighted_net_kwh']==pytest.approx(1.9,rel=0,abs=1e-12)


def test_renewable_export_AB_difference_can_be_negative_and_total_adds_both_weightings(engine):
    nren=engine.calculate_electricity(electricity_case(engine))
    ren=engine.calculate_electricity(electricity_case(engine,weighting='renewable_primary',
        grid_delivered_factor=.1,production_factor=1.,export_grid_factor=.1,export_non_epb_factor=.2))
    total=engine.calculate_electricity(electricity_case(engine,weighting='total_primary',
        grid_delivered_factor=2.2,production_factor=1.2,export_grid_factor=2.1,export_non_epb_factor=1.7))
    assert ren['annual']['weighted_export_step_ab_kwh']==pytest.approx(-112.2)
    assert ren['annual']['weighted_net_kwh']==pytest.approx(126.1)
    assert total['annual']['weighted_net_kwh']==pytest.approx(32.4)
    assert total['annual']['weighted_net_kwh']==pytest.approx(
        nren['annual']['weighted_net_kwh']+ren['annual']['weighted_net_kwh'])


@pytest.mark.parametrize('changes',[
    dict(epb_load_kwh=[-1.]),dict(epb_load_kwh=[float('nan')]),
    dict(production_kwh=[float('inf')]),dict(non_epb_load_kwh=[True]),
    dict(production_kwh=[198.,20.]),dict(grid_delivered_factor=[2.1,2.]),
    dict(k_exp=True),dict(k_exp=-.1),dict(k_exp=1.1),dict(production_factor=-.2),
])
def test_electricity_model_rejects_invalid_or_unaligned_inputs(engine,changes):
    with pytest.raises((ValueError,TypeError)):
        engine.calculate_electricity(electricity_case(engine,**changes))


def test_corrigendum_irradiance_and_irradiation_use_explicit_time_not_a_unit_alias(engine):
    r=engine.irradiation_from_mean_irradiance([500.,800.],.25)
    assert r['irradiation_wh_m2']==pytest.approx([125.,200.])
    assert r['input_quantity']=='interval_mean_solar_irradiance_W_m2'
    assert r['output_quantity']=='solar_irradiation_Wh_m2'
    assert r['corrigendum_catalogue_number']=='516448'
    assert not r['equations_changed_by_corrigendum']


@pytest.mark.parametrize('interval',[0.,-.25,float('nan'),float('inf'),True])
def test_irradiation_rejects_missing_physical_time_interval(engine,interval):
    with pytest.raises((ValueError,TypeError)):
        engine.irradiation_from_mean_irradiance(500.,interval)


@pytest.mark.parametrize('irradiance',[-1.,float('nan'),float('inf'),True,[500.,True]])
def test_irradiance_input_rejects_nonphysical_or_boolean_values(engine,irradiance):
    with pytest.raises((ValueError,TypeError)):
        engine.irradiation_from_mean_irradiance(irradiance,.25)


def test_overflow_does_not_escape_as_valid_weighted_energy(engine):
    with pytest.raises((ValueError,ArithmeticError)):
        engine.weighted_ledger({'electricity':{'lighting':[1e308]}},{'electricity':1e308})


def test_interval_sum_overflow_is_rejected_even_when_each_interval_is_finite(engine):
    with pytest.raises((ValueError,ArithmeticError)):
        engine.weighted_ledger({'electricity':{'lighting':[1e308,1e308]}},{'electricity':1.})


def test_main_no_export_PENB_system_ledger_really_calls_new_weighted_engine(engine,monkeypatch):
    from backend import penb_systems
    from backend.penb_assessment_models import Generator
    from test_penb_assessment import service_fixture
    cfg,services,thermal=service_fixture()
    cfg.heating=Generator(kind='boiler',carrier='gas',performance=.8,
        distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=100.)
    services['zones']['z']['lighting_kwh']=[.2]*8760
    observed=[];production=engine.weighted_ledger
    def spy(*args,**kwargs):
        observed.append((args,kwargs))
        return production(*args,**kwargs)
    monkeypatch.setattr(engine,'weighted_ledger',spy)
    result=penb_systems.calculate(thermal,services,cfg)
    # One prescribed hour: gas1/.8=1.25; electric(.1+.2)*2.1=.63.
    assert len(observed)==1
    assert result['annual_nonrenewable_primary_kwh']==pytest.approx(16468.8)
    assert result['annual_delivered_kwh']==pytest.approx(13578.)
    audit=result['iso52000_accounting_audit']
    assert audit['weighted_result_used_in_primary_indicator']
    assert audit['status']=='selected_no_export_carrier_weighting'
    assert not audit['whole_PENB_or_system_method_accepted']
    assert audit['factors']['electricity']==2.1
    assert audit['factors']['gas']==1.
    assert sum(sum(row.values()) for row in result['primary_carrier_end_uses_kwh'].values())==pytest.approx(16468.8)


def test_legacy_PV_and_export_dispatch_is_not_relabelled_as_the_new_ISO_method(engine,monkeypatch):
    from backend import penb_systems
    from backend.penb_assessment_models import Generator,Photovoltaic
    from test_penb_assessment import service_fixture
    cfg,services,thermal=service_fixture()
    cfg.heating=Generator(kind='resistance',carrier='electricity',performance=1.,
        distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=0.)
    cfg.pv=Photovoltaic(capacity_kwp=2.,performance_ratio=1.,export_credit=True)
    services['pv_irradiation_w_m2']=[1000.]*8760
    def not_accepted(*args,**kwargs):
        raise AssertionError('Legacy dispatch must not claim the new source-derived weighting branch')
    monkeypatch.setattr(engine,'weighted_ledger',not_accepted)
    result=penb_systems.calculate(thermal,services,cfg)
    audit=result['iso52000_accounting_audit']
    assert not audit['weighted_result_used_in_primary_indicator']
    assert audit['status']=='working_PV_storage_or_export_proxy_not_ISO_verified'
    assert not audit['whole_PENB_or_system_method_accepted']
