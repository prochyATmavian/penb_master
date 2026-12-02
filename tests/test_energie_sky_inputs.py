"""Preserve independently observed native source inputs, especially zero."""
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from verify_energie_lt_thermal import build,source_sky_views


def test_all_original_native_exposures_are_declared_zero_in_both_buildings():
    rows,digest=source_sky_views()
    assert len(rows['opaque'])==len(rows['window'])==8
    assert all(row['factor']==0 for group in rows.values() for row in group)
    assert len(digest)==64
    for label in ['actual','reference']:
        case,_,audit=build(label,attic_method='capacitive_coupled')
        surfaces=case.zones[0].surfaces
        outdoor=[s for s in surfaces if s.boundary=='outdoors']
        assert len(outdoor)==16
        assert all(s.sky_view==0 for s in outdoor)
        assert case.zones[0].sky_temperature_difference_k==11
        # Main-zone source zero does not silently disable other boundaries.
        assert all(s.sky_view==.5 for s in case.zones[1].surfaces)
        assert audit['sky_view_source_sha256']==digest
        assert not audit['vendor_output_used_as_input']


def test_live_report_keeps_near_annual_agreement_separate_from_acceptance():
    from backend import penb_energie_live as live
    report=live.sky_input_fix_evidence()
    assert report['status']=='input_mapping_corrected'
    assert report['observed_source_factors']==16
    assert report['original_value']==0 and report['incorrect_default']==.5
    assert report['generic_default_unchanged'] and not report['coefficients_fitted']
    assert len(report['cases'])==5
    assert any(r['maximum_hourly_power_difference_w']>100 for r in report['cases'])
    assert not report['whole_building_accepted'] and not report['can_issue']
    original=live.thermal_recalculation_evidence()
    assert original['status']=='diagnostic_not_accepted'
    assert len(original['cases'])==2
    assert all(r['source_pressure_defaults_enabled'] for r in original['cases'])
    assert not original['native_heating_need_used_as_input']
