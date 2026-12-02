"""Retained, independently calculated native TT1D component regression."""
import json
from copy import deepcopy
import pytest

from scripts import validate_penb_six_standards as replay


def test_two_actual_native_protocols_match_current_physics_at_print_precision():
    result = replay.verify()
    assert result['passed']
    assert len(result['cases']) == 2
    assert sum(len(c['rows']) for c in result['cases']) == 20
    assert not result['full_six_standard_or_whole_PENB_validation']
    assert result['annual_PDE_calls'] == 0


@pytest.mark.parametrize('thickness', [.1, .20000000001])
def test_changed_layer_cannot_pass_as_same_vendor_case(thickness):
    request = json.loads((replay.VENDOR/'wall-request001.json').read_text())
    observed = json.loads((replay.VENDOR/'comparison001.json').read_text())
    changed = deepcopy(request)
    changed['layers'][0]['thickness_m'] = thickness
    with pytest.raises(ValueError, match='frozen native input'):
        replay.compare(changed, observed)


def test_literal_matrix_phase_cannot_replace_observed_physical_response():
    request = json.loads((replay.VENDOR/'wall-request001.json').read_text())
    observed = json.loads((replay.VENDOR/'comparison001.json').read_text())
    observed['rows'] = [dict(quantity='dt12_physical_Y12',
        vendor_printed=observed['literal_eq26_Z12_phase_is_a_different_quantity'], tolerance=.005, unit='h')]
    result = replay.compare(request, observed)
    assert not result['all_displayed_quantities_pass']
