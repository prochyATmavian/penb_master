"""Independent dimensional identities at the fixed-obstacle boundary.

These are arithmetic/interface tests, not approval of a Czech legal choice or
an obstacle geometry. Fraction oracles are independent of implementation math.
"""
from dataclasses import FrozenInstanceError
from fractions import Fraction as F

import pytest

from backend.penb_solar_shading import (
    IrradiancePort, ObstacleCoefficient, annex_f_weighted_factor,
    apply_aggregate_coefficient, c5_aggregate_coefficient,
    fixed_obstacle_irradiance,
)


def direct(value=.75, *, basis='beam_and_circumsolar'):
    return ObstacleCoefficient((value,),'direct_component','explicit_test_component',basis)


@pytest.mark.parametrize('beam,circumsolar,sky,factor',[
    (300,0,100,F(3,4)), (300,40,60,F(3,4)),
    (0,0,100,F(3,4)), (0,100,0,F(3,4)),
    (300,40,60,F(0)), (300,40,60,F(1)),
])
def test_F1_returns_total_ratio_and_flux_with_independent_rational_oracle(beam,circumsolar,sky,factor):
    result=annex_f_weighted_factor([beam+circumsolar],[sky],direct(float(factor)))
    expected=factor*(beam+circumsolar)+sky
    total=F(beam+circumsolar+sky)
    assert result['incident'].total_w_m2[0]==pytest.approx(float(expected),abs=1e-12)
    assert result['coefficient'].values[0]==pytest.approx(float(expected/total),abs=1e-15)
    assert result['coefficient'].kind=='aggregate_total'
    assert result['coefficient'].direct_basis is None
    assert result['incident'].stage=='after_fixed_obstacles'
    assert result['legal_operator_choice_fully_verified'] is False
    assert result['detailed_obstacle_geometry_verified'] is False


def test_F1_aggregate_and_direct_only_Eq69_are_distinct_with_circumsolar():
    # Beam300, circumsolar40, otherdiffuse60. AnnexF attenuates340;
    # the literal Eq69 boundary attenuates only300. No fitted vendor number.
    result=annex_f_weighted_factor([340],[60],direct())
    eq69=fixed_obstacle_irradiance([400],[300],.75)
    assert result['incident'].total_w_m2==(315.,)
    assert eq69['total_w_m2']==[325.]
    assert eq69['total_w_m2'][0]-result['incident'].total_w_m2[0]==float(F(1,4)*40)


def test_F1_weighted_ratio_applied_to_total_reproduces_flux_without_reinterpreting_it():
    result=annex_f_weighted_factor([300],[100],direct())
    before=IrradiancePort((400.,),'before_fixed_obstacles','independent_component_sum')
    after=apply_aggregate_coefficient(before,result['coefficient'])
    assert result['coefficient'].values==(float(F(13,16)),)
    assert after.total_w_m2==(325.,)
    # The erroneous second attenuation of only beam would give343.75.
    with pytest.raises(ValueError):
        fixed_obstacle_irradiance([400.],[300.],result['coefficient'])


@pytest.mark.parametrize('coefficient',[
    direct(), direct(basis='pure_beam_excluding_circumsolar'),
])
def test_direct_coefficient_cannot_be_cast_to_a_total_multiplier(coefficient):
    port=IrradiancePort((400.,),'before_fixed_obstacles','test')
    with pytest.raises(ValueError,match='direct-component'):
        apply_aggregate_coefficient(port,coefficient)


@pytest.mark.parametrize('coefficient',[
    c5_aggregate_coefficient(.75),
    ObstacleCoefficient((.8,),'aggregate_total','test_total'),
    direct(basis='pure_beam_excluding_circumsolar'),
])
def test_F1_rejects_wrong_coefficient_kind_or_circumsolar_convention(coefficient):
    with pytest.raises(ValueError,match='direct-and-circumsolar'):
        annex_f_weighted_factor([300],[100],coefficient)


def test_C5_constant_is_total_and_is_not_the_F1_weighted_output_for_the_same_number():
    c5=c5_aggregate_coefficient(.75)
    before=IrradiancePort((400.,),'before_fixed_obstacles','test')
    assert apply_aggregate_coefficient(before,c5).total_w_m2==(300.,)
    f1=annex_f_weighted_factor([300],[100],direct())
    assert f1['incident'].total_w_m2==(325.,)
    assert c5.source_kind!=f1['coefficient'].source_kind


@pytest.mark.parametrize('source',['C5','F1'])
def test_already_shaded_total_cannot_receive_a_second_fixed_factor(source):
    if source=='C5':
        after=apply_aggregate_coefficient(
            IrradiancePort((400.,),'before_fixed_obstacles','test'),
            c5_aggregate_coefficient(.75))
    else:
        after=annex_f_weighted_factor([300],[100],direct())['incident']
    with pytest.raises(ValueError,match='already'):
        apply_aggregate_coefficient(after,c5_aggregate_coefficient(.75))


def test_F1_zero_radiation_does_not_create_energy_and_uses_declared_EPBCenter_night_convention():
    result=annex_f_weighted_factor([0.,0.],[0.,100.],direct())
    assert result['coefficient'].values==(0.,1.)
    assert result['incident'].total_w_m2==(0.,100.)
    assert result['direct_after_fixed_w_m2']==(0.,0.)


def test_F1_supports_explicit_hourly_coefficients_in_order():
    coefficient=ObstacleCoefficient((.5,1.,0.),'direct_component','hourly_test','beam_and_circumsolar')
    result=annex_f_weighted_factor([100.,50.,0.],[20.,30.,40.],coefficient)
    assert result['incident'].total_w_m2==(70.,80.,40.)
    assert result['coefficient'].values==pytest.approx([F(7,12),F(1),F(1)])


@pytest.mark.parametrize('direct_values,diffuse_values,coefficient',[
    ([100.,50.],[20.],direct()),
    ([100.,50.],[20.,20.],ObstacleCoefficient((.2,.3,.4),'direct_component','test','beam_and_circumsolar')),
])
def test_mismatched_component_or_coefficient_clocks_are_rejected(direct_values,diffuse_values,coefficient):
    with pytest.raises(ValueError,match='clocks differ'):
        annex_f_weighted_factor(direct_values,diffuse_values,coefficient)


@pytest.mark.parametrize('values',[[],[-1.],[float('nan')],[float('inf')],[True],['1.']])
def test_invalid_irradiance_is_rejected_without_clipping(values):
    with pytest.raises(ValueError):
        IrradiancePort(values,'before_fixed_obstacles','test')
    with pytest.raises(ValueError):
        annex_f_weighted_factor(values,[0.],direct())


@pytest.mark.parametrize('factor',[-.01,.751,1.,True,float('nan'),float('inf')])
def test_C5_constructor_preserves_its_separate_simplified_bound(factor):
    with pytest.raises(ValueError):
        c5_aggregate_coefficient(factor)


@pytest.mark.parametrize('kind,basis',[
    ('aggregate_total','pure_beam_excluding_circumsolar'),
    ('direct_component',None),('direct_component','unidentified'),('unidentified',None),
])
def test_typing_requires_the_coefficient_definition(kind,basis):
    with pytest.raises(ValueError):
        ObstacleCoefficient((.75,),kind,'test',basis)


def test_types_are_immutable_and_do_not_silently_mutate_caller_arrays():
    values=[400.]
    port=IrradiancePort(values,'before_fixed_obstacles','test')
    values[0]=0.
    assert port.total_w_m2==(400.,)
    with pytest.raises(FrozenInstanceError):
        port.stage='after_fixed_obstacles'


def test_component_sum_overflow_is_rejected():
    with pytest.raises(ValueError):
        annex_f_weighted_factor([1e308],[1e308],direct())
