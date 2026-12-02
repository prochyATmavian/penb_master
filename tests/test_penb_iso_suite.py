"""Original ISO climate diagnostics cannot unlock unverified normative output."""
import json
from backend import penb_validation as validation


def test_all_six_runs_keep_source_conflicts_and_input_gaps_visible():
    result=validation.iso_climate_suite()
    assert {r['id'] for r in result['cases']}=={'600','640','900','940','600FF','900FF'}
    assert result['executed_cases']==6 and not result['full_normative_suite_validated']
    assert result['acceptance_tolerance'] is None
    assert not result['source']['input_transcription_complete']
    for row in result['cases']:
        assert len(row['monthly'])==12
        assert len(row['selected_days']['January_04'])==len(row['selected_days']['July_27'])==24
        assert row['maximum_matrix_residual_w']<1e-7
        if row['id'].endswith('FF'):
            assert row['annual']==dict(heating_need_kwh=0,cooling_need_kwh=0)
        if row['id']=='900':assert not row['published_deviations']
        assert all(d['status']=='reported_not_accepted' for d in row['published_deviations'])


def test_changed_source_is_not_silently_replaced_by_epb_climate(tmp_path,monkeypatch):
    import pytest
    dest=tmp_path/'iso52016-2017';dest.mkdir()
    manifest=json.loads((validation.DATA/'iso52016-2017/source.json').read_text())
    (dest/'source.json').write_text(json.dumps(manifest))
    (dest/manifest['climate_file']).write_bytes(b'changed source')
    monkeypatch.setattr(validation,'DATA',tmp_path)
    with pytest.raises(ValueError,match='klimatického'):
        validation.iso_climate_suite()
