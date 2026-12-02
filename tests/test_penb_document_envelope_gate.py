"""A complete energy ledger cannot hide missing mandatory envelope data."""
from types import SimpleNamespace

from backend import penb_document, penb_protocol_acceptance
from backend.penb_assessment_models import ZoneUse
from test_penb_protocol_acceptance import result


def fixture(monkeypatch, temperature=None):
    source = result()
    source['cases']['actual']['thermal']['annual_cooling_need_kwh'] = 0.
    source['envelope_actual'] = dict(area_m2=12., mean_u_w_m2k=.4, elements=[
        dict(id='wall', zone_id='z', construction='wall', boundary='Outdoors',
             area_m2=12., u_assessed_w_m2k=.4)])
    source['envelope_reference'] = dict(elements=[dict(id='wall', u_assessed_w_m2k=.21)])
    source['configuration'] = dict(constructions=dict(wall=dict(u_w_m2k=.4)),
        reference_un20=dict(wall=.3), thermal_bridge_delta_u=.02)
    if temperature is not None:
        source['configuration']['envelope_design'] = dict(zone_temperatures_c={'z': temperature})
    # Isolate F orchestration. No thermal solve or whole-document PASS is
    # implied by these prescribed, hand-balanced presentation operands.
    monkeypatch.setattr(penb_protocol_acceptance, 'systems_table',
        lambda *args: dict(complete_row_data=True))
    monkeypatch.setattr(penb_document, 'protocol_enex_snapshot', lambda *args: {})
    cfg = SimpleNamespace(document_data=None, requirement_route=None, zones={'z':ZoneUse(profile_id='Obyt2')})
    return source, cfg


def test_protocol_F_rejects_missing_design_temperature_despite_complete_energy_ledger(monkeypatch):
    source, cfg = fixture(monkeypatch)
    protocol = penb_document.prepare(source, cfg)
    row = next(row for row in protocol['sections'] if row['id'] == 'F')
    assert not row['data_available']
    assert 'design_indoor_temperature_c' in row['reason']
    assert not protocol['all_required_data_available']
    assert not protocol['can_generate_complete_unsigned_penb']


def test_protocol_keeps_near_window_shading_as_calculation_evidence(monkeypatch):
    source, cfg = fixture(monkeypatch)
    row = dict(source_ids=['window'], near_shading_geometry={'overhang_depth_m': .8},
               monthly_irradiation=[dict(shaded_kwh_m2=12.)]*12)
    source['solar_audit'] = {'element_shading_audit': dict(
        near_method='ISO52016 Annex F.1; rectangular shadow union', planes=[row, {'source_ids': ['wall']}])}
    proof = penb_document.prepare(source, cfg)['near_window_shading']
    assert proof['planes'] == [row] and proof['planes'][0] is not row


def test_explicit_design_temperature_completes_only_F_without_approving_methods(monkeypatch):
    source, cfg = fixture(monkeypatch, temperature=20.)
    protocol = penb_document.prepare(source, cfg)
    row = next(row for row in protocol['sections'] if row['id'] == 'F')
    assert row['data_available']
    assert not row['calculation_validated']
    assert protocol['envelope_table']['rows'][0]['design_indoor_temperature_c'] == 20.
    assert not protocol['can_generate_complete_unsigned_penb']
    assert not protocol['can_issue']


def test_current_missing_reference_row_cannot_use_a_cached_protocol_F_PASS(monkeypatch):
    source, cfg = fixture(monkeypatch, temperature=20.)
    source['protocol']['sections'] = [dict(id='F', data_available=True)]
    source['envelope_reference']['elements'] = []
    protocol = penb_document.prepare(source, cfg)
    row = next(row for row in protocol['sections'] if row['id'] == 'F')
    assert not row['data_available']
    assert 'reference_construction_u_w_m2k' in row['reason']
