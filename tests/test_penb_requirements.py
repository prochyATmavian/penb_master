"""Requirement routes do not infer purpose or conflate class with compliance."""
import pytest
from backend import penb_requirements as r
from test_epb_building import BASIS


def route(purpose):return r.Route(method='CZ264:2024-explicit-requirement-route',source_basis=BASIS,purpose=purpose,exemptions_claimed=False)

def test_new_building_compares_three_actual_indicators_with_reference():
    values={k:dict(actual=1.,reference=1.) for k in ['nonrenewable_primary','delivered','mean_u']}
    assert r.calculate(route('new_building_from_2022'),values)['all_applicable_requirements_satisfied']
    values['mean_u']['actual']=1.01
    result=r.calculate(route('new_building_from_2022'),values)
    assert not result['all_applicable_requirements_satisfied'] and not result['can_issue']
    sale=r.calculate(route('existing_sale_or_rent'),values)
    assert not sale['applicable'] and sale['all_applicable_requirements_satisfied'] is None
    with pytest.raises(ValueError):route('major_change_unknown_option')
