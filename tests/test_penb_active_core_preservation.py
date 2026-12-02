"""Exact reviewed AST projection plus frozen009 full native regression."""
import ast
import csv
from copy import deepcopy
import gzip
import hashlib
import inspect
import io
import json
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest

from backend import epb_building
from backend import penb_active_ahu_models as port
from backend import penb_active_core_preservation as preservation
from backend import penb_actual_ventilation_acceptance as old_ventilation

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT/'artifacts/penb-pipeline-2026-10-28/runtime009/engine.zip'
REPLAY = ROOT/'artifacts/penb-pipeline-2026-10-28/e2e009/replay.zip'
REPLAY_SHA = 'b7046a4abb22d86398e177ac9965378164e15d4c71ee19770adfff9c272cd258'
CASES = ['actual','reference','reference_requirement','recommended_package',
         'recommended_package_reference','recommended_package_reference_requirement']
TWO_ZONE_INPUTS = {
    'actual': '65f48703acb9fc5ef3e2a4773d1940e1b947891050f3132968d5c970428b2943',
    'reference': '38c69dd8a33bda2fd3839e56cde4b600c5e3f201513fadabebf8a5b121f6f5bb',
    'reference_requirement': '72520efc9e048e4f58b2a25d23284a606970a43c38502d2afcae575a3b742f08',
}


def test_source_baseline_and_ten_exact_optional_additions_match_frozen_AST():
    assert hashlib.sha256(ENGINE.read_bytes()).hexdigest() == preservation.ORIGINAL_ENGINE_ZIP_SHA256
    original = zipfile.ZipFile(ENGINE).read('backend/epb_building.py')
    assert hashlib.sha256(original).hexdigest() == preservation.ORIGINAL_SOURCE_SHA256
    representation = ast.dump(ast.parse(original.decode()), include_attributes=False)
    assert hashlib.sha256(representation.encode()).hexdigest() == preservation.ORIGINAL_AST_SHA256
    proof = preservation.review()
    assert proof['verified'], proof
    assert proof['projection']['exact_removed_additions'] == preservation.EXPECTED_REMOVALS
    assert not proof['old_globals_or_expected_pins_modified']
    assert not proof['active_forcing_physics_accepted_by_this_proof']


@pytest.mark.parametrize('change', ['capacity','forcing','unknown_import','extra_hook','active_multiplier'])
def test_an_extra_old_equation_or_active_hook_cannot_enter_the_projection(change):
    source = (ROOT/'backend/epb_building.py').read_text()
    if change == 'capacity': source = source.replace('capacity[i]*(actual[i]-previous_state[i])', '2*capacity[i]*(actual[i]-previous_state[i])', 1)
    elif change == 'forcing': source = source.replace('recovery_forcing=np.zeros(nz)', 'recovery_forcing=np.ones(nz)', 1)
    elif change == 'unknown_import': source += '\nfrom . import penb_chp_annual\n'
    elif change == 'extra_hook': source += '\npenb_active_ahu_models.validate_case(case)\n'
    else: source = source.replace('penb_active_ahu_models.forcing(z,h,n)', '2*penb_active_ahu_models.forcing(z,h,n)', 1)
    projected = preservation.project_source(source)
    assert (projected['normalized_ast_sha256'] != preservation.ORIGINAL_AST_SHA256
            or not projected['exact_addition_inventory_matches'])


def test_none_port_validation_is_an_exact_noop_without_consuming_other_operands():
    zone = SimpleNamespace(active_ahu_supply=None)
    case = SimpleNamespace(zones=[zone])
    port.validate_zone(zone)
    port.validate_case(case)
    assert port.audit_rows([zone]) == {}
    assert port.forcing(zone, object(), 0) == 0.
    assert vars(zone) == {'active_ahu_supply':None}


def test_reissued_passive_equations_body_and_old_expected_pins_remain_intact():
    original_pins = deepcopy(old_ventilation.REVIEWED_SOURCES)
    old_body = ast.parse(inspect.getsource(old_ventilation.evaluate)).body[0].body
    new_body = ast.parse(inspect.getsource(preservation._original_passive_equations)).body[0].body
    assert ast.dump(ast.Module(body=old_body,type_ignores=[]),include_attributes=False) == ast.dump(
        ast.Module(body=new_body,type_ignores=[]),include_attributes=False)
    assert old_ventilation.REVIEWED_SOURCES == original_pins
    assert old_ventilation.REVIEWED_SOURCES['epb_building.py'] == preservation.ORIGINAL_SOURCE_SHA256
    assert preservation.REVIEWED_SOURCES['epb_building.py'] == preservation.REVIEWED_EXTENDED_CORE_SHA256


@pytest.mark.parametrize('name', CASES)
def test_all_six_frozen_closed_cases_have_exact_same_every_hour_and_summary(name):
    assert hashlib.sha256(REPLAY.read_bytes()).hexdigest() == REPLAY_SHA
    with zipfile.ZipFile(REPLAY) as z:
        physical = epb_building.Building.model_validate_json(gzip.decompress(z.read(name+'-physical-input.json.gz')))
        assert all(zone.active_ahu_supply is None for zone in physical.zones)
        expected = json.loads(z.read('result.json'))['cases'][name]['thermal']
        rows = list(csv.DictReader(io.StringIO(gzip.decompress(z.read(name+'-zones.csv.gz')).decode())))
    actual = epb_building.calculate(physical, include_hourly=True)
    assert len(rows) == len(actual['hourly'])*len(physical.zones) == 8760
    scalar_count = 0
    for row in rows:
        hour = actual['hourly'][int(row['hour_of_year'])-1]['zones'][row['zone_id']]
        for key, value in row.items():
            if key in ('hour_of_year','zone_id') or not value:
                continue
            assert float(value) == hour[key], (name,row['hour_of_year'],key)
            scalar_count += 1
    assert scalar_count >= 8760*4
    summary = {k:v for k,v in actual.items() if k not in ('hourly','partition_hourly','implementation_sha256')}
    old_summary = {k:v for k,v in expected.items() if k != 'implementation_sha256'}
    assert summary == old_summary
    assert 'active_ahu_supply_audit' not in actual


@pytest.mark.parametrize('role', TWO_ZONE_INPUTS)
def test_current_two_zone_kernel_agrees_with_independent_recurrence(role):
    from backend import penb_multizone_thermal_equations as independent

    fixture = ROOT/'artifacts/penb-independent-acceptance-2026-10-29/multizone-solar-live004'
    original = (fixture/(role+'-fresh.json.gz')).read_bytes()
    assert hashlib.sha256(original).hexdigest() == TWO_ZONE_INPUTS[role]
    case = epb_building.Building.model_validate(json.loads(gzip.decompress(original))['physical_input'])
    current = epb_building.calculate(case, include_hourly=True)
    prediction = independent.predict(case.model_dump(mode='json'))
    assert prediction['prediction_steps'] == 9504
    assert prediction['reporting_steps'] == 8760
    comparison = independent.compare_thermal(prediction, current)
    assert comparison['thermal_results_verified'], comparison['precise_violations']
    assert comparison['comparisons'] >= 8760*2*4

    # Independent recurrence must catch a changed output on the same input.
    if role == 'actual':
        current['hourly'][120]['zones'][case.zones[0].id]['power_w'] += 1.
        comparison = independent.compare_thermal(prediction, current)
        assert comparison['violation_counts']['hourly_power_w'] == 1
