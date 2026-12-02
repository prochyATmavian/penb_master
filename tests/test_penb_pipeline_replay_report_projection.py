"""Separate raw diagnostics from current document gaps without waiving either."""
import pytest
from scripts.replay_penb_pipeline import compare_calculated_compact


def test_replay_compares_original_diagnostics_after_report_projection():
    raw=[{'id':'diagnostic','reason':'source review'}]
    saved={'verification':[],'original_calculation_verification':raw,'energy':17.}
    compare_calculated_compact(saved,{'verification':raw,'energy':17.})


@pytest.mark.parametrize('change',[
    {'verification':[],'energy':17.},
    {'verification':[{'id':'diagnostic','reason':'changed'}],'energy':17.},
    {'verification':[{'id':'diagnostic','reason':'source review'}],'energy':18.},
])
def test_projection_never_hides_changed_raw_diagnostics_or_energy(change):
    saved={'verification':[],'original_calculation_verification':[{'id':'diagnostic','reason':'source review'}],'energy':17.}
    with pytest.raises(ValueError):compare_calculated_compact(saved,change)


def test_legacy_raw_inventory_still_requires_exact_comparison():
    compare_calculated_compact({'verification':[1]},{'verification':[1]})
    with pytest.raises(ValueError):compare_calculated_compact({'verification':[1]},{'verification':[]})
