"""Replay must retain the supply actually consumed as well as its new prediction."""
from copy import deepcopy
import gzip,json,struct
from typing import Any
import pytest
from pydantic import BaseModel
from backend import penb_active_exports as export
from backend.epb_building import Building
from backend.epb_workbench import canonical
from backend.penb_active_ahu_models import BoundActiveSupply
from test_epb_building import analytic_case


def case():
    return dict(applied_recoveries_kwh={'room':[0.,.3]},
        active_supply_iteration_difference={'temperature_k':1e-9},
        applied_ahu_result={'hourly':[{'steam_electricity_kwh':.15}]},
        current_ahu_result={'hourly':[{'steam_electricity_kwh':.1500000001}]},
        active_origin_physical_input_sha256='a'*64,active_normalized_base=analytic_case())


def test_replay_keeps_native_input_and_distinct_consumed_predicted_supply(tmp_path):
    row=case();export.write(tmp_path,'actual',row)
    files={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    assert export.verify(files,'actual',row)
    data=json.loads(gzip.decompress(files['actual-active-fixed-point.json.gz']))
    assert data['applied_ahu_result']!=data['current_ahu_result']
    assert Building.model_validate_json(data['active_normalized_base_native_json']).model_dump_json()==row['active_normalized_base'].model_dump_json()
    for name in ('applied_ahu_result','current_ahu_result'):
        altered=deepcopy(row);altered[name]['hourly'][0]['steam_electricity_kwh']+=.01
        with pytest.raises(ValueError,match='changed'):export.verify(files,'actual',altered)
    with pytest.raises(ValueError,match='Missing'):export.verify({},'actual',row)


def test_closed_case_does_not_gain_an_active_witness(tmp_path):
    export.write(tmp_path,'reference',{})
    assert not list(tmp_path.iterdir())
    assert not export.verify({},'reference',{})
    with pytest.raises(ValueError,match='Unexpected'):
        export.verify({'reference-active-fixed-point.json.gz':b'not needed'},'reference',{})


@pytest.fixture(scope='module')
def typed_supply():
    basis=dict(title='Authored transport-only active supply',edition='2026-10-28',
        locator='Synthetic JSON boundary fixture; no solver or vendor comparison',sha256='b'*64)
    return BoundActiveSupply(method='freshly-calculated-active-AHU-signed-supply-v1',
        source_basis=basis,thermal_iteration_basis=basis,role='actual',zone_id='Z1',
        climate_sha256='c'*64,source_profile_sha256='d'*64,upstream_result_sha256='e'*64,
        calendar='hourly_nonleap_local_standard_time_no_DST',
        warmup='repeat_final_744_hours_of_same_year',
        supply_temperature_c=[20.+(i%7)/100 for i in range(8760)],
        eligible_flow_m3_h=[100.+i%5 for i in range(8760)],
        unrecovered_flow_m3_h=[10.]*8760,additional_room_convective_gain_w=[-0.]*8760,
        fan_energy_accounting='existing_ventilation_ledger_once',active_treatment=True)


def typed_case(typed_supply):
    row=case()
    for key in ('applied_ahu_result','current_ahu_result'):
        row[key]['bound_supply_by_zone']={'Z1':typed_supply}
        # Lists inside a model-containing tree must retain their complete shape.
        row[key]['nested']=[{'ports':[typed_supply],
            'numeric':[None,True,False,2**70,-0.,1.2345678901234567]}]
    return row


def assert_lossless_tree(expected,actual):
    """Compare every leaf and collection shape, including signed zero/types."""
    assert type(actual) is type(expected)
    if isinstance(expected,dict):
        assert actual.keys()==expected.keys()
        for key in expected:assert_lossless_tree(expected[key],actual[key])
    elif isinstance(expected,list):
        assert len(actual)==len(expected)
        for before,after in zip(expected,actual):assert_lossless_tree(before,after)
    elif isinstance(expected,float):
        assert struct.pack('!d',actual)==struct.pack('!d',expected)
    else:assert actual==expected


def test_nested_typed_supply_roundtrip_preserves_every_leaf_and_replay_binding(tmp_path,typed_supply,monkeypatch):
    from backend import epb_building
    monkeypatch.setattr(epb_building,'calculate',lambda *a,**kw:pytest.fail('Transport test must not run a solver.'))
    row=typed_case(typed_supply);before=typed_supply.model_dump(mode='json')
    native=row['active_normalized_base'].model_dump_json()
    export.write(tmp_path,'actual',row)
    files={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    assert export.verify(files,'actual',row)
    decoded=json.loads(gzip.decompress(files['actual-active-fixed-point.json.gz']))
    for name in ('applied_ahu_result','current_ahu_result'):
        expected=deepcopy(row[name])
        expected['bound_supply_by_zone']['Z1']=before
        expected['nested'][0]['ports'][0]=before
        assert_lossless_tree(expected,decoded[name])
        altered=deepcopy(row)
        altered[name]['bound_supply_by_zone']['Z1'].supply_temperature_c[42]+=.01
        with pytest.raises(ValueError,match='changed'):export.verify(files,'actual',altered)
    assert decoded['active_normalized_base_native_json']==native
    assert row['active_normalized_base'].model_dump_json()==native
    assert_lossless_tree(before,typed_supply.model_dump(mode='json'))


def test_plain_historical_witness_keeps_exact_canonical_and_gzip_bytes(tmp_path):
    row=case();historical={key:row[key] for key in export.FIELDS}
    historical['active_normalized_base_native_json']=row['active_normalized_base'].model_dump_json()
    assert canonical(export.witness(row))==canonical(historical)
    export.write(tmp_path,'actual',row)
    assert (tmp_path/'actual-active-fixed-point.json.gz').read_bytes()==gzip.compress(canonical(historical),mtime=0)


@pytest.mark.parametrize('bad',[float('nan'),float('inf'),float('-inf')])
def test_nonfinite_plain_or_nested_typed_supply_rejected_by_write_and_verify(tmp_path,typed_supply,bad):
    original=typed_case(typed_supply);export.write(tmp_path,'actual',original)
    files={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    for typed in (False,True):
        row=deepcopy(original)
        if typed:
            raw={name:getattr(typed_supply,name) for name in type(typed_supply).model_fields}
            raw['supply_temperature_c']=list(raw['supply_temperature_c']);raw['supply_temperature_c'][0]=bad
            row['current_ahu_result']['bound_supply_by_zone']['Z1']=BoundActiveSupply.model_construct(**raw)
        else:row['current_ahu_result']['hourly'][0]['steam_electricity_kwh']=bad
        with pytest.raises(ValueError):export.write(tmp_path,'invalid',row)
        assert not (tmp_path/'invalid-active-fixed-point.json.gz').exists()
        with pytest.raises(ValueError):export.verify(files,'actual',row)


def test_unknown_plain_or_nested_any_model_rejected_without_string_fallback(tmp_path):
    class UnknownPort(BaseModel):
        operand: Any
    row=case();export.write(tmp_path,'actual',row)
    files={p.name:p.read_bytes() for p in tmp_path.iterdir()}
    for unknown in (object(),UnknownPort(operand=object())):
        invalid=deepcopy(row);invalid['current_ahu_result']['nested']=[{'port':unknown}]
        with pytest.raises((TypeError,ValueError)):export.write(tmp_path,'invalid',invalid)
        assert not (tmp_path/'invalid-active-fixed-point.json.gz').exists()
        with pytest.raises((TypeError,ValueError)):export.verify(files,'actual',invalid)
