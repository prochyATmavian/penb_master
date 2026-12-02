"""Thermal port temperatures survive the real hourly CSV and replay boundary."""
import csv,gzip,io
import pytest
from backend.penb_assessment import write_hourly
from scripts.replay_penb_assessment import compare_zone_csv_state

BASE=dict(power_w=300.,air_temperature_c=20.,radiant_temperature_c=20.,operative_temperature_c=20.)

def _export(tmp_path,values):
    calculated={'cases':{'actual':dict(systems=dict(hourly=[dict(hour_of_year=1,ventilation_kwh=.02)]),
        thermal=dict(hourly=[dict(zones=values)],partition_hourly=[[]]))}}
    write_hourly(tmp_path,calculated)
    return list(csv.DictReader(io.StringIO(gzip.decompress((tmp_path/'actual-zones.csv.gz').read_bytes()).decode())))

def test_actual_supply_and_return_are_exported_and_replayed(tmp_path):
    value={**BASE,'passive_supply_temperature_c':16.25,'passive_return_hr_temperature_c':20.}
    rows=_export(tmp_path,{'Z1':value})
    assert float(rows[0]['passive_supply_temperature_c'])==16.25
    assert compare_zone_csv_state(rows[0],value)==2
    rows[0]['passive_supply_temperature_c']='17'
    with pytest.raises(ValueError):compare_zone_csv_state(rows[0],value)

def test_absent_boundary_keeps_the_original_six_column_export(tmp_path):
    rows=_export(tmp_path,{'Z1':BASE})
    assert list(rows[0])==['hour_of_year','zone_id',*BASE]
    assert compare_zone_csv_state(rows[0],BASE)==0

def test_mixed_zones_cannot_invent_a_supply_temperature_for_the_other_zone(tmp_path):
    native={**BASE,'passive_supply_temperature_c':16.25,'passive_return_hr_temperature_c':20.}
    rows=_export(tmp_path,{'Z1':native,'Z2':BASE})
    assert rows[1]['passive_supply_temperature_c']==''
    assert compare_zone_csv_state(rows[1],BASE)==0
    rows[1]['passive_return_hr_temperature_c']='20'
    with pytest.raises(ValueError):compare_zone_csv_state(rows[1],BASE)
