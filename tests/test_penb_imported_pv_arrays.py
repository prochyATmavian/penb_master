import csv
from types import SimpleNamespace

import pytest

from backend import penb_pv_arrays as arrays
from backend.penb_assessment_models import Photovoltaic
from backend.penb_gbxml_exchange import ImportedTransfer


def test_two_planes_share_only_one_inverter(tmp_path):
    plane = dict(capacity_kwp=2, tilt_deg=15, basis='Výkres střechy')
    fields = [dict(plane, id='E', azimuth_deg=90),dict(plane, id='W', azimuth_deg=270)]
    model = Photovoltaic(capacity_kwp=4, inverter_kw=2.5, performance_ratio=1, array_planes=fields)
    sun = {'PV_E':[1000., 0.]+[0.]*8758,'PV_W':[1000., 500.]+[0.]*8758}
    values = arrays.service_inputs(model, sun)
    assert set(arrays.solar_planes(model))==sun.keys()
    assert values['pv_irradiation_w_m2'][:2]==[1000.,250.]
    arrays.write_export(tmp_path,values)
    with (tmp_path/'pv-arrays-hourly.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows)==8760
    assert [float(rows[n]['shared_inverter_output_kWh']) for n in (0,1)]==[2.5,1]
    with pytest.raises(ValueError):
        Photovoltaic(capacity_kwp=4,inverter_kw=3,array_planes=[fields[0]]*2)
    with pytest.raises(ValueError):
        Photovoltaic(capacity_kwp=5,inverter_kw=3,array_planes=fields)


def test_original_single_plane_and_bounded_transfer():
    pv=Photovoltaic(capacity_kwp=2,inverter_kw=2)
    assert arrays.service_inputs(pv,{'PV':[0.]})=={'pv_irradiation_w_m2':[0.]}
    row=dict(zones=['A'],sources=['wall'],material='brick',area=1,boundary='outdoors',az=90,tilt=90,estimated=False)
    declared=dict(source_sha256='a'*64,transfers=[row],estimated_boundary_note='Ověřeno')
    ImportedTransfer.model_validate(declared)
    for field,value in [('area',-1),('sources',[]),('boundary','unknown'),('estimated','yes')]:
        with pytest.raises(ValueError):
            ImportedTransfer.model_validate(dict(declared,transfers=[dict(row,**{field:value})]))


def test_method6_uses_shaded_irradiance_for_each_plane_before_one_dispatch(tmp_path):
    from backend import penb_systems

    basis = dict(title='Doklad k montáži a orientacím střech', edition='2026',
                 locator='Zkušební pole ve dvou rovinách', sha256='8'*64)
    plane = dict(capacity_kwp=2., tilt_deg=15., basis='Zaměření zkušební roviny')
    model = Photovoltaic(capacity_kwp=4., inverter_kw=2., array_planes=[
        dict(plane,id='E',azimuth_deg=90.,irradiance_retained_fraction=.8),
        dict(plane,id='W',azimuth_deg=270.,irradiance_retained_fraction=.9)],
        normative_production=dict(method='EN15316-4-3:2019-method6',source_basis=basis,
            peak_power=dict(peak_power_kw=4.,source_basis=basis),
            performance=dict(method='annex_c4',mounting='moderately_ventilated',source_basis=basis),
            shading='already_included'))
    values = arrays.service_inputs(model, {'PV_E':[1000.]+[0.]*8759, 'PV_W':[500.]+[0.]*8759})
    zeros = [0.]*8760
    result = penb_systems.photovoltaic_dispatch(zeros,zeros,zeros,values['pv_irradiation_w_m2'],
        model,array_inputs=values['pv_array_planes'])
    assert result['totals']['pv_kwh'] == pytest.approx(1.875)
    assert [r['annual_net_kwh'] for r in result['photovoltaic_production_audit']['array_production']] == pytest.approx([1.2,.675])
    arrays.write_export(tmp_path,values)
    with (tmp_path/'pv-arrays-hourly.csv').open() as stream:
        record = next(csv.DictReader(stream))
    assert float(record['total_method6_net_kWh']) == pytest.approx(1.875)
    with pytest.raises(ValueError,match='všechna zadaná pole'):
        penb_systems.photovoltaic_dispatch(zeros,zeros,zeros,values['pv_irradiation_w_m2'],model)
    with pytest.raises(ValueError):
        Photovoltaic(capacity_kwp=4.,normative_production=model.normative_production)
