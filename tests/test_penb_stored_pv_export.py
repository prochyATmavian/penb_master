from copy import deepcopy
import csv
import gzip
import math
import pytest
from backend import penb_systems,penb_stored_pv_export as export
from test_penb_thermal_store_project import main_context
from test_penb_pv_export_project import evidence


@pytest.mark.parametrize('battery,thermal',[(False,False),(True,False),(False,True),(True,True)])
def test_final_export_is_after_every_selected_stock_and_credit_never_changes_delivered(battery,thermal):
    cfg,services,t,_=main_context(battery)
    if not thermal:cfg.pv.thermal_preheater=None
    uncredited=penb_systems.calculate(t,services,cfg)
    cfg.pv.stored_export_evidence=evidence()
    cfg=type(cfg).model_validate(cfg.model_dump(mode='json'))
    result=penb_systems.calculate(t,services,cfg)
    assert result['annual_delivered_kwh']==pytest.approx(uncredited['annual_delivered_kwh'])
    assert result['carrier_end_uses_kwh']==uncredited['carrier_end_uses_kwh']
    final_export=math.fsum(h['export_kwh']for h in uncredited['hourly'])
    assert result['export_credit_kwh']==pytest.approx(2.1*final_export)
    assert result['annual_nonrenewable_primary_kwh']==pytest.approx(uncredited['annual_nonrenewable_primary_kwh']-2.1*final_export)
    for a,b in zip(result['hourly'],uncredited['hourly']):
        assert a['nonrenewable_primary_kwh']==pytest.approx(b['nonrenewable_primary_kwh']-2.1*b['export_kwh'])
    assert sum(m['nonrenewable_primary_kwh']for m in result['monthly'])==pytest.approx(result['annual_nonrenewable_primary_kwh'])
    with pytest.raises(ValueError,match='právě jednou'):export.apply(result,cfg)
    before=deepcopy(result)
    assert export.apply(result,cfg,reference=True)==before


def test_compact_report_checks_actual_hourly_archive(tmp_path):
    from backend.penb_protocol_acceptance import energy_tables

    cfg,services,thermal,_=main_context(True)
    cfg.pv.stored_export_evidence=evidence()
    systems=penb_systems.calculate(thermal,services,cfg)
    result={'energy_reference_area_m2':100.,'cases':{'actual':{'systems':systems}}}
    expected=energy_tables(result)['C']
    rows=systems.pop('hourly')
    path=tmp_path/'actual-systems.csv.gz'

    def write_rows():
        with gzip.open(path,'wt',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    write_rows()
    assert energy_tables(result,hourly_archive=path)['C']==expected
    rows[0]['stored_PV_grid_export_credit_kwh']+=1
    write_rows()
    with pytest.raises(ValueError,match='hodinovému výsledku'):
        energy_tables(result,hourly_archive=path)
