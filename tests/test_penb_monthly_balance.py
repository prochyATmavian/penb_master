"""Mode subtotals cannot masquerade as monthly utilization factors."""
import pytest
from backend.epb_building import calculate
from test_epb_building import analytic_case


def test_monthly_zone_report_is_closed_and_matches_all_active_hour_subtotals():
    r=calculate(analytic_case(),include_hourly=False)
    balance=r['monthly_zone_balance'];assert not balance['utilized_gain_factors_computed']
    assert balance['maximum_hourly_balance_error_w']<1e-7
    for zid,rows in balance['zones'].items():
        for row in rows:
            assert row['hours']==sum(v['hours'] for v in row['modes'].values())
            assert row['mean_global_horizontal_w_m2'] is None
            assert row['mean_operative_c']==pytest.approx(20 if zid=='Z1' else 16)
            keys=['transmission_loss_kwh','ventilation_loss_kwh','thermal_bridges_loss_kwh','internal_gains_kwh','solar_gains_kwh','air_furniture_storage_kwh','heating_kwh','cooling_kwh']
            for key in keys:assert row[key]==pytest.approx(sum(v[key] for v in row['modes'].values()),abs=1e-7)
            assert row['air_furniture_storage_kwh']==pytest.approx(row['internal_gains_kwh']+row['solar_gains_kwh']+row['heating_kwh']-row['cooling_kwh']-row['transmission_loss_kwh']-row['ventilation_loss_kwh']-row['thermal_bridges_loss_kwh'],abs=1e-6)
