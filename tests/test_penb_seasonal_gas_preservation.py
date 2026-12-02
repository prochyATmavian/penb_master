"""Fresh prescribed-Q/source checks; no annual room solver or old pin edits."""
from copy import deepcopy
from pathlib import Path

import pytest

from backend import epb_building as m2
from backend import penb_seasonal_gas as legacy
from backend import penb_seasonal_gas_preservation as preserved
from test_penb_seasonal_gas_acceptance import bound_case
from test_penb_reference_heating_acceptance import evidence, reference_case


@pytest.fixture(scope='module')
def source_case():
    cfg,compiled,thermal,actual=bound_case()
    cfg.reference_heating_evidence={p:evidence(p) for p in ('classification','requirement')}
    cases=dict(actual=dict(thermal=thermal,systems=actual))
    cases['reference']=reference_case(cfg,compiled,thermal,'classification')
    cases['reference_requirement']=reference_case(cfg,compiled,thermal,'requirement')
    return cfg,compiled,cases


def test_current_sources_are_distinct_from_the_historical_projection():
    from backend import penb_seasonal_gas_current_proof as current

    value=preserved.source_observation()
    assert not value['verified']
    assert not value['literal_old_dependency_map_matches']
    assert value['observed_dependencies'] == current.REVIEWED_DEPENDENCIES
    assert not value['old_leaf_globals_or_pins_modified']


def test_old_functions_and_all3_fresh_source_role_books_pass_without_old_global_changes(source_case,monkeypatch):
    cfg,compiled,cases=source_case
    original_proof=legacy._proof
    def forbidden(*a,**kw):pytest.fail('No PDE or production recalculation in read-only proof.')
    monkeypatch.setattr(m2,'splu',forbidden)
    result=preserved.review(cfg,compiled,cases)
    assert result['actual']['status']=='verified_component_for_declared_scope'
    assert all(r['status']=='verified_component_for_declared_scope' for r in result['references'].values())
    assert result['combined']['status']=='verified_component_for_declared_scope'
    assert result['actual']['receipt']['fuel_LHV_kwh']==pytest.approx(3.)
    assert result['references']['classification']['receipt']['fuel_LHV_kwh']==pytest.approx(3.)
    assert result['references']['requirement']['receipt']['fuel_LHV_kwh']==pytest.approx(1.)
    proof=result['actual']['receipt']['source_proof']
    assert not result['source_preservation']['verified']
    from backend import penb_seasonal_gas_current_proof as current
    assert proof['dependency_sha256'] == current.REVIEWED_DEPENDENCIES
    assert proof['preservation_receipt_sha256'] == current.PRESERVATION_RECEIPT_SHA256
    assert legacy._proof is original_proof
    assert not result['can_issue'] and not result['complete_building_methods_accepted']


@pytest.mark.parametrize('key',['internal_mass_inventories_by_role','ground_property_packages_by_role',
    'heating_emission','heating_emission_factor'])
def test_empty_config_activation_is_not_None(source_case,key):
    cfg,compiled,cases=deepcopy(source_case)
    setattr(cfg,key,{})
    result=preserved.review(cfg,compiled,cases)
    assert not result['source_preservation']['verified']
    assert key in result['source_preservation']['reasons'][0]
    assert result['combined']['status']!='verified_component_for_declared_scope'


@pytest.mark.parametrize('key',['ground_source_packages','active_ahu_supply'])
@pytest.mark.parametrize('role',['compiled','reference_result'])
def test_empty_physical_activation_is_not_None(source_case,key,role):
    cfg,compiled,cases=deepcopy(source_case)
    building=compiled['actual'].model_copy(deep=True)
    setattr(building.zones[0],key,[])
    if role=='compiled':compiled['actual']=building
    else:cases['reference']['physical_input']=building
    result=preserved.review(cfg,compiled,cases)
    assert not result['source_preservation']['verified']
    assert key in result['source_preservation']['reasons'][0]


@pytest.mark.parametrize('mutation',['compiled_active_empty','result_cold_empty','raw_physical_dict'])
def test_source_owned_active_and_local_ports_cannot_use_absent_branch_proof(source_case,mutation):
    cfg,compiled,cases=deepcopy(source_case)
    if mutation=='compiled_active_empty':compiled['pipeline_active_systems']={}
    elif mutation=='result_cold_empty':cases['reference']['systems']['local_cold_source_ports']={}
    else:cases['reference']['physical_input']=compiled['actual'].model_dump(mode='json')
    result=preserved.review(cfg,compiled,cases)
    assert not result['source_preservation']['verified']


@pytest.mark.parametrize('file',['penb_auxiliary.py','penb_systems.py'])
def test_unreviewed_other_or_additive_source_bytes_fail_fresh(source_case,monkeypatch,file):
    cfg,compiled,cases=source_case
    original=Path.read_bytes
    target=Path(preserved.__file__).with_name(file)
    monkeypatch.setattr(Path,'read_bytes',lambda p:original(p)+b'\n# mutation\n' if p==target else original(p))
    value=preserved.source_observation()
    assert not value['verified']
    result=preserved.review(cfg,compiled,cases)
    assert not result['source_preservation']['verified']


def test_entire_AST_guard_rejects_changed_old_equation_even_if_raw_hash_mock_is_unmodified(monkeypatch):
    original=Path.read_text
    target=Path(preserved.__file__).with_name('penb_systems.py')
    def changed(p,*a,**kw):
        value=original(p,*a,**kw)
        return value.replace('recover+=losses_zone*water.recoverable_loss_fraction',
            'recover+=2*losses_zone*water.recoverable_loss_fraction') if p==target else value
    monkeypatch.setattr(Path,'read_text',changed)
    value=preserved.source_observation()
    assert not value['verified']
    assert not value['projections']['penb_systems.py']['entire_previous_module_AST_identical']


@pytest.mark.parametrize('role',['actual','reference','reference_requirement'])
def test_numeric_corruption_reaches_the_original_independent_arithmetic_check(source_case,role):
    cfg,compiled,cases=deepcopy(source_case)
    cases[role]['systems']['hourly'][1]['heating_kwh']+=.1
    result=preserved.review(cfg,compiled,cases)
    row=result['actual'] if role=='actual' else result['references'][
        'classification' if role=='reference' else 'requirement']
    assert row['status']=='method_evidence_missing'
    assert 'aritmetikou' in row['reason']
    assert not result['can_issue']


def test_local_adapter_keeps_the_original_dependency_functions(source_case):
    cfg,compiled,cases=source_case
    original = legacy._proof, legacy.verify_actual, legacy.verify_reference, legacy.review
    assert preserved.bound_adapter(compiled).review(cfg,cases)==preserved.review(cfg,compiled,cases)
    assert (legacy._proof, legacy.verify_actual, legacy.verify_reference, legacy.review) == original


@pytest.mark.parametrize('file', ['penb_verification_scope.py', 'penb_normative.py', 'penb_auxiliary.py'])
def test_reviewed_revision_is_pinned_and_unknown_source_bytes_are_rejected(file, monkeypatch):
    import hashlib
    from backend import penb_seasonal_gas_current_proof as current

    target = Path(legacy.__file__).with_name(file)
    assert hashlib.sha256(target.read_bytes()).hexdigest() == current.REVIEWED_DEPENDENCIES[file]
    for method in (legacy.METHOD, legacy.REFERENCE_METHOD):
        assert legacy._proof(method)['dependency_sha256'] == current.REVIEWED_DEPENDENCIES
    original_read = Path.read_bytes
    monkeypatch.setattr(Path, 'read_bytes', lambda path:
        original_read(path) + b'\n# unreviewed dependency change\n' if path == target else original_read(path))
    for method in (legacy.METHOD, legacy.REFERENCE_METHOD):
        with pytest.raises(ValueError, match='internímu přejímacímu kontraktu'):
            legacy._proof(method)


def test_six_archived_gas_service_books_remain_byte_identical():
    import gzip
    import hashlib
    import json
    from backend import penb_systems
    from backend.penb_assessment_models import Assessment

    archive = Path(__file__).resolve().parents[1] / (
        'artifacts/penb-systems-step4-2026-10-28/preservation/attempt001/same-authored-inputs.json.gz')
    if not archive.is_file():
        pytest.skip('The historical replay input is outside the packaged engine.')
    frozen_input = archive.read_bytes()
    assert hashlib.sha256(frozen_input).hexdigest() == '35bac7a6d9aa8772183a1886896a2f26796611160c095b3134d35de9a698a72f'
    results = []
    for case in json.loads(gzip.decompress(frozen_input)):
        configuration = Assessment.model_validate(case['configuration'])
        role = case['role']
        assert configuration.seasonal_heat_pump_evidence is None
        result = penb_systems.calculate(case['thermal'], case['services'], configuration,
            reference=role != 'actual', reference_purpose=None if role == 'actual' else role)
        results.append(dict(id=case['id'], role=role, result=result))
    assert len(results) == 6 and all(len(row['result']['hourly']) == 8760 for row in results)
    encoded = (json.dumps(results, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode()
    assert hashlib.sha256(encoded).hexdigest() == '682469703ce30a9eacbe153f05580b34e9d8ed67bfad67ee48995e0067caeee9'
