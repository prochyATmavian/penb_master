"""Regression for the failed local-source annex branch; no thermal solver."""
import json
from pathlib import Path

from pypdf import PdfReader

from backend import penb_assessment_pdf


def test_local_interval_detail_is_not_rendered_as_an_HHV_test_point_boiler(tmp_path):
    # Existing result provides the unrelated document/graph scaffold only.
    # The injected source row is an explicitly authored presentation witness.
    source=Path(__file__).resolve().parents[1]/'artifacts/penb-emission-main-2026-10-29/annual-final002/result.json'
    result=json.loads(source.read_text())
    annual=dict(useful_heat_delivered_kwh=80.,fuel_input_kwh=100.,auxiliary_electricity_kwh=2.,
        useful_auxiliary_heat_kwh=1.,additional_zone_gain_kwh=.1,thermal_loss_kwh=21.)
    result['cases']['actual']['systems']['heating_source_dispatch']=dict(mode='source_derived_local_generation',
        sources=[dict(id='CONTROLLED-local-renderer-witness',kind='air_heater',carrier='gas',
            performance=None,useful_output_kwh=80.,carrier_input_kwh=100.,auxiliary_kwh=2.,
            equipment_calculation=dict(method='source-derived-interval',source_derived=True,annual=annual))])
    path=tmp_path/'local-source-annex.pdf'
    penb_assessment_pdf.create_development_annex(path,result)
    text='\n'.join(p.extract_text() or '' for p in PdfReader(path).pages)
    assert 'Lokální zdroj - odvozená hodinová energetická bilance' in text
    assert 'Palivo - výhřevnost' in text
    assert 'Kotel - zkušební body a roční bilance' not in text
