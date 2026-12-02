"""Bounded None-source preservation and fail-closed mutants, no annual run."""
from copy import deepcopy
import hashlib
from pathlib import Path

import pytest

from backend import penb_solar_core_preservation as preserve
from backend import penb_solar_acceptance as solar
from backend import penb_reference_calculation as references
from backend import penb_active_core_preservation as active
from backend import penb_ground_core_preservation as ground
from backend import epb_building
from test_penb_solar_acceptance import _context


@pytest.fixture(scope='module')
def context():
    _, configuration, compiled, reference_cases = _context()
    return configuration, compiled, reference_cases


def observed():
    return {name: hashlib.sha256(preserve._read_source(name)).hexdigest()
        for name in preserve.OLD_SOURCES}


def test_current_C5a_scope_requires_live_revision_and_all_three_roles(context, monkeypatch):
    config, compiled, _ = context
    report = preserve.review_current(config, compiled, observed())
    assert report['verified'], report['reasons']
    assert report['reviewed_roles'] == ['actual', 'classification', 'requirement']
    assert report['independent_hourly_optical_checks_still_required']

    real_read = preserve._read_source
    changed = 'penb_project_adapter.py'
    monkeypatch.setattr(preserve, '_read_source',
        lambda name: real_read(name) + (b'\n# later revision\n' if name == changed else b''))
    report = preserve.review_current(config, compiled, observed())
    assert not report['verified']
    assert report['mismatched_source_names'] == [changed]
    assert report['reasons'] == ['unreviewed_current_solar_port_source_revision']


def test_exact_current_None_preservation_uses_fresh_AST_not_artifact_PASS(context, monkeypatch):
    config, compiled, _ = context
    before = deepcopy(solar.REVIEWED_SOURCES)
    original_read = Path.read_bytes
    reads = []
    def read(path):
        reads.append(path)
        assert 'artifacts' not in path.parts
        return original_read(path)
    monkeypatch.setattr(Path, 'read_bytes', read)
    def forbidden(*args, **kwargs):
        raise AssertionError('No annual thermal solver permitted')
    monkeypatch.setattr(epb_building, 'calculate', forbidden)
    report = preserve.review(config, compiled, observed())
    assert report['verified'], report['reasons']
    assert report['typed_None_ports_verified'] is True
    assert report['reviewed_roles'] == ['actual', 'classification', 'requirement']
    assert report['literal_reviewed_sources_match'] is False
    assert report['observed_solar_sources'] == observed()
    assert report['observed_solar_sources'] != before
    assert report['original_expected_sources'] == before == solar.REVIEWED_SOURCES
    assert report['source_files_read_at_runtime'] is True
    assert report['ground_core_preservation']['verified'] is True
    assert report['active_core_preservation']['verified'] is True
    assert all(r['verified'] and r['original_equations_and_operator_order_preserved']
        for r in report['compiler_projections'].values())
    assert reads and report['whole_PENB_accepted'] is False
    assert report['new_inventory_or_ground_methods_accepted'] is False
    assert report['review_evidence']['artifact_status_consumed_at_runtime'] is False


@pytest.mark.parametrize('name', list(preserve.OLD_SOURCES) + list(preserve.SUPPORT_SOURCES))
def test_any_changed_retained_source_or_support_source_is_rejected(context, monkeypatch, name):
    config, compiled, _ = context
    real_read = preserve._read_source
    raw_observed = observed()
    monkeypatch.setattr(preserve, '_read_source',
        lambda target: real_read(target) + (b'\n# unrelated mutation\n' if target == name else b''))
    if name in raw_observed:
        # The caller's observation is truthful about the mutant bytes. The
        # committed revision policy, not just a caller/hash disagreement, must
        # reject the otherwise faithfully observed unreviewed change.
        raw_observed[name] = hashlib.sha256(preserve._read_source(name)).hexdigest()
    result = preserve.review(config, compiled, raw_observed)
    assert result['verified'] is False
    assert result['typed_None_ports_verified'] is False
    assert result['reasons'] == ['unreviewed_solar_or_support_source_revision']


def test_forged_observation_or_repin_cannot_supply_approval(context, monkeypatch):
    config, compiled, _ = context
    forged = observed()
    forged['penb_solar.py'] = '0' * 64
    assert preserve.review(config, compiled, forged)['verified'] is False
    monkeypatch.setattr(solar, 'REVIEWED_SOURCES', observed())
    report = preserve.review(config, compiled, observed())
    assert report['verified'] is False
    assert report['reasons'] == ['original_solar_source_pins_changed']


@pytest.mark.parametrize('port', preserve.CONFIG_PORTS)
@pytest.mark.parametrize('value', [{}, [], False, 0, {'actual': {}}, {'classification': {'Z1': []}}])
def test_new_ports_must_be_identity_None_even_when_model_copy_skips_validation(context, port, value):
    config, compiled, _ = context
    mutant = config.model_copy(update={port: value})
    report = preserve.review(mutant, compiled, observed())
    assert report['verified'] is False
    assert report['reasons'] == ['new_configuration_port_is_not_None']


@pytest.mark.parametrize('value', [{}, [], False, 0, [{'calculation_role': 'actual'}]])
def test_actual_zone_source_ground_port_rejects_empty_and_unvalidated_containers(context, value):
    config, compiled, _ = context
    actual = compiled['actual'].model_copy(deep=True)
    actual.zones[0] = actual.zones[0].model_copy(update={'ground_source_packages': value})
    report = preserve.review(config, {**compiled, 'actual': actual}, observed())
    assert report['verified'] is False
    assert report['reasons'] == ['actual: ground_source_packages_is_not_None']


@pytest.mark.parametrize('purpose', ['classification', 'requirement'])
@pytest.mark.parametrize('value', [{}, [], False, {'not': 'a source package'}])
def test_every_applicable_reference_zone_ground_port_is_freshly_checked(context, monkeypatch, purpose, value):
    config, compiled, ref_cases = context
    refs = deepcopy(ref_cases)
    case = refs[purpose]['case']
    case.zones[0] = case.zones[0].model_copy(update={'ground_source_packages': value})
    monkeypatch.setattr(references, 'build_references', lambda *args, **kwargs: refs)
    report = preserve.review(config, compiled, observed())
    assert report['verified'] is False
    assert report['reasons'] == [purpose + ': ground_source_packages_is_not_None']


@pytest.mark.parametrize('name', ['ground', 'active'])
def test_source_hashes_alone_do_not_replace_live_whole_AST_reviews(context, monkeypatch, name):
    config, compiled, _ = context
    module = ground if name == 'ground' else active
    monkeypatch.setattr(module, 'review', lambda: {'verified': False, 'reasons': ['mutant failed']})
    report = preserve.review(config, compiled, observed())
    assert report['verified'] is False
    assert report['reasons'] == ['current_ground_or_active_whole_AST_preservation_failed']


@pytest.mark.parametrize('name', preserve.OLD_AST_SHA256)
def test_projection_detects_any_retained_equation_even_if_source_pin_were_bypassed(name):
    source = preserve._read_source(name)
    exact = preserve.project_compiler_source(name, source)
    assert exact['verified'] is True
    changed = source + b'\nADDITIONAL_UNREVIEWED_EQUATION = 1 + 1\n'
    # The additive temperature-selector inverse is stricter: an unknown
    # source is rejected before the retained-AST comparison can run.
    if name == 'penb_project_adapter.py':
        with pytest.raises(ValueError, match='unreviewed_temperature_extension'):
            preserve.project_compiler_source(name, changed)
    else:
        assert preserve.project_compiler_source(name, changed)['verified'] is False


@pytest.mark.parametrize('name,old,new', [
    ('penb_project_adapter.py', b'if actual_inventories:', b'if actual_inventories is not None:'),
    ('penb_reference_calculation.py', b'if role_packages:', b'if role_packages is not None:'),
])
def test_projection_rejects_weakened_None_guard_inventory(name, old, new):
    source = preserve._read_source(name)
    assert old in source
    with pytest.raises(ValueError, match='unreviewed_exact_addition|unreviewed_temperature_extension'):
        preserve.project_compiler_source(name, source.replace(old, new, 1))


def test_revalidation_detects_model_construct_invalid_configuration_and_missing_actual(context):
    config, compiled, _ = context
    broken = config.model_copy(update={'zones': None})
    assert preserve.review(broken, compiled, observed())['verified'] is False
    no_actual = {k: v for k, v in compiled.items() if k != 'actual'}
    assert preserve.review(config, no_actual, observed())['verified'] is False


def test_read_failure_does_not_report_fresh_source_reads(context, monkeypatch):
    config, compiled, _ = context
    raw_observed = observed()
    def fail(name):
        raise OSError('source unavailable')
    monkeypatch.setattr(preserve, '_read_source', fail)
    report = preserve.review(config, compiled, raw_observed)
    assert report['verified'] is False
    assert report['source_files_read_at_runtime'] is False


def test_truthfully_read_hashes_are_required_even_when_all_committed_sources_match(context):
    config, compiled, _ = context
    for malformed in ({}, {'unexpected': '0' * 64}, None, True):
        report = preserve.review(config, compiled, malformed)
        assert report['verified'] is False
        assert report['reasons'] == ['supplied_observed_hashes_differ_from_fresh_source_bytes']


def test_multizone_cannot_be_promoted_by_this_single_zone_preservation(context):
    config, compiled, _ = context
    actual = compiled['actual'].model_copy(deep=True)
    other = actual.zones[0].model_copy(update={'id': 'other-zone'})
    actual.zones.append(other)
    report = preserve.review(config, {**compiled, 'actual': actual}, observed())
    assert report['verified'] is False
