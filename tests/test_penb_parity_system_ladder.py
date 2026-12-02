"""Control topology, exact factor provenance and safe parity-run boundaries."""
import json
from pathlib import Path
import pytest
from scripts import run_penb_parity_systems as runner


def test_independent_dhw_does_not_relabel_heating_only_boiler_as_shared():
    c,_=runner.build_configuration('S02')
    assert c.hot_water.enabled and c.heating.seasonal_gas_heating.boiler.services=='heating_only'
    assert c.shared_heating_dhw_supply is None
    assert {(r.branch,r.source_id) for r in c.document_data.equipment_metadata.generators}=={('heating',None),('hot_water.generator',None)}
    rows=c.zones['Z1'].declared_profile.hours
    assert len(rows)==8760 and sum(h.dhw_l_h_unit for h in rows)==14600
    assert sum(h.dhw_l_h_unit for h in rows[:24])==40


def test_shared_case_has_one_source_and_no_duplicate_aggregate_generation():
    c,_=runner.build_configuration('S03')
    assert len(c.shared_heating_dhw_supply.sources)==1
    assert c.heating.performance==c.hot_water.generator.performance==1
    assert c.heating.auxiliary_active_w==c.hot_water.generator.auxiliary_active_w==0
    assert c.heating.seasonal_gas_heating is None
    assert c.heating.auxiliary_input is None and c.reference_heating_evidence is None
    rows=c.document_data.equipment_metadata.generators
    assert len(rows)==1 and rows[0].branch=='shared_heating_dhw_supply'
    assert rows[0].source_id==c.shared_heating_dhw_supply.sources[0].id


def test_seasonal_case_keeps_both_exact_archived_service_factors():
    c,contract=runner.build_configuration('S04')
    s=c.shared_heating_dhw_supply.sources[0]
    original=json.loads(runner.HP_SOURCE.read_text())['heating']['seasonal_heat_pump']
    assert s.seasonal_heat_pump.model_dump(mode='json')==original
    assert s.seasonal_heat_pump.heating.factor()==3.82
    assert s.seasonal_heat_pump.dhw.factor()==3.15
    assert s.heating_performance==s.dhw_performance==1
    assert s.performance_basis=='seasonal_operating_factor'
    assert contract['HP_factor_source']['sha256']==runner.digest(runner.HP_SOURCE)


def test_common_source_cannot_use_one_hour_for_two_full_service_hours():
    from backend.penb_shared_supply import evaluate
    c,_=runner.build_configuration('S03')
    with pytest.raises(ValueError,match='nepokryjí'):
        evaluate([15.0],[15.0],c.shared_heating_dhw_supply)


def test_runner_refuses_to_overwrite_existing_experiment(tmp_path):
    p=tmp_path/'recorded-run';p.mkdir();sentinel=p/'result.json';sentinel.write_text('original')
    with pytest.raises(FileExistsError):runner.new_output(p)
    assert sentinel.read_text()=='original'


def test_runner_rejects_backend_hash_mismatch_before_any_solver(tmp_path):
    p=tmp_path/'invalid-freeze.json'
    p.write_text(json.dumps({'backend/penb_assessment_models.py':'0'*64}))
    with pytest.raises(ValueError,match='Frozen backend changed'):runner.guard(p)
