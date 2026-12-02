"""Independent hourly fixtures, energy conservation and current law arithmetic."""
import ast
import copy
import gzip
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend import penb_hourly as hourly, penb_czech as cz, penb_compliance
from backend import penb_validation
from backend.app import app

ROOT = Path(__file__).resolve().parents[1]


def case(name='BEST600'):
    p = ROOT / f'validation/penb/epb-2026/{name}-hourly-input.json.gz'
    return json.loads(gzip.decompress(p.read_bytes()))


@pytest.mark.parametrize('name,heat,cool', [
    ('BEST600', 5384.667145430414, 8041.145969271346),
    ('BEST940', 1317.8992807435964, 3510.2856734431602)])
def test_source_arithmetic_reproduces_independent_hours_without_changing_conservative_solver(name, heat, cool):
    manifest = json.loads((ROOT / f'validation/penb/epb-2026/{name}-hourly.json').read_text())
    result = hourly.calculate(hourly.HourlyZone.model_validate(case(name)))
    expected = json.loads(gzip.decompress((ROOT / f'validation/penb/epb-2026/{name}-hourly-expected.json.gz').read_bytes()))
    assert expected['annual_heating_need_kwh'] == heat
    assert expected['annual_cooling_need_kwh'] == cool
    # Conservative default remains different from the source's Single gain
    # surplus; the explicit reproduction branch passes unchanged strict limits.
    assert abs(result['annual_heating_need_kwh'] - heat) < .0001
    assert abs(result['annual_cooling_need_kwh'] - cool) < .0001
    for key in expected['hourly'][0]:
        assert max(abs(a[key] - b[key]) for a, b in zip(result['hourly'], expected['hourly'])) < .0001
    report = penb_validation.epb_hourly_case(manifest)
    assert report['status'] == 'pass' and not report['full_case_validated']
    assert all(c['status']=='pass' for c in report['checks'])
    assert report['arithmetic_policy']=='epb_vba_single'
    assert result['arithmetic_policy']=='conservative_binary64'
    assert len(report['checks']) == 30
    assert result['maximum_matrix_residual_w'] < 1e-7
    assert result['maximum_whole_zone_balance_error_w'] < 1e-7
    b = result['annual_balance']
    assert b['heating_kwh'] - b['cooling_kwh'] + b['internal_gains_kwh'] + b['transmitted_solar_kwh'] + b['external_boundary_net_kwh'] == pytest.approx(b['storage_change_kwh'], abs=1e-7)
    assert result['negative_irradiance_values'] == 20
    assert not result['energyplus_used'] and not result['can_issue']


def test_source_gain_surplus_is_explicit_and_the_actual_conservation_equation_stays_closed():
    from backend.epb_arithmetic import fractions
    assert fractions(.4,'conservative_binary64')==(.4,.6)
    conv,rad=fractions(.4,'epb_vba_single',internal=True)
    assert conv+rad-1==2.9802322387695312e-8
    source=hourly.calculate(hourly.HourlyZone.model_validate(case()),arithmetic_policy='epb_vba_single')
    b=source['annual_balance']
    assert b['source_arithmetic_roundoff_kwh']==pytest.approx(200*8760*2.9802322387695312e-8/1000,abs=1e-10)
    assert b['heating_kwh']-b['cooling_kwh']+b['internal_gains_kwh']+b['transmitted_solar_kwh']+b['external_boundary_net_kwh']+b['source_arithmetic_roundoff_kwh']==pytest.approx(b['storage_change_kwh'],abs=1e-7)
    assert source['maximum_whole_zone_balance_error_w']<1e-7
    assert not source['full_czech_penb_validated']


def test_thermal_equilibrium_is_preserved_and_solver_never_reads_expected_results():
    data = case()
    for h in data['hours']:
        h.update(temperature_c=20, internal_gains_w=0,
            irradiation_w_m2={p: 0 for p in h['irradiation_w_m2']})
    data.update(sky_temperature_difference_k=0, solar_data_policy='nonnegative')
    result = hourly.calculate(hourly.HourlyZone.model_validate(data))
    assert result['annual_heating_need_kwh'] < 1e-6
    assert result['annual_cooling_need_kwh'] < 1e-6
    assert all(abs(r['operative_temperature_c'] - 20) < 1e-9 for r in result['hourly'])
    text = (ROOT / 'backend/penb_hourly.py').read_text()
    tree = ast.parse(text)
    imports = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
    assert not any(x in imports for x in ['penb_validation', 'energy', 'energy_export'])
    assert 'expected.json' not in text and 'read_bytes()' not in text.replace('Path(__file__).read_bytes()', '')


def test_optical_change_changes_real_physics_and_input_hash():
    data = case()
    original = hourly.calculate(hourly.HourlyZone.model_validate(data), include_hourly=False)
    for s in data['surfaces']:
        if s['kind'] == 'window': s['window_solar_transmittance'] /= 2
    changed = hourly.calculate(hourly.HourlyZone.model_validate(data), include_hourly=False)
    assert changed['annual_heating_need_kwh'] > original['annual_heating_need_kwh']
    assert changed['annual_cooling_need_kwh'] < original['annual_cooling_need_kwh']
    assert changed['input_sha256'] != original['input_sha256']


@pytest.mark.parametrize('invalid', ['ground', 'zone', 'dst', 'missing_plane', 'nan', 'negative_solar', 'missing_hour', 'latent', 'unknown_mass'])
def test_unsupported_physics_or_time_never_falls_back(invalid):
    data = case()
    if invalid == 'ground': data['surfaces'][0]['boundary'] = 'ground'
    elif invalid == 'zone': data['adjacent_zones'] = ['B']
    elif invalid == 'dst': data['hours'][2000]['hour_ending'] = 3
    elif invalid == 'missing_plane': data['hours'][0]['irradiation_w_m2'].pop('SV')
    elif invalid == 'nan': data['hours'][0]['temperature_c'] = float('nan')
    elif invalid == 'negative_solar': data['solar_data_policy'] = 'nonnegative'
    elif invalid == 'missing_hour': data['hours'].pop()
    elif invalid == 'latent': data['humidity_min'] = 30
    elif invalid == 'unknown_mass': data['surfaces'][0]['mass_class'] = 'heavy_guess'
    with pytest.raises(ValidationError): hourly.HourlyZone.model_validate(data)


def test_expected_file_tampering_is_detected(tmp_path, monkeypatch):
    m = json.loads((ROOT / 'validation/penb/epb-2026/BEST600-hourly.json').read_text())
    dest = tmp_path / 'epb-2026'; dest.mkdir()
    for key in ['input', 'expected']:
        (dest / m[key + '_file']).write_bytes((ROOT / 'validation/penb/epb-2026' / m[key + '_file']).read_bytes())
    (dest / m['expected_file']).write_bytes(b'changed')
    monkeypatch.setattr(penb_validation, 'DATA', tmp_path)
    with pytest.raises(ValueError, match='Otisk'):
        penb_validation.epb_hourly_case(m)


def ref_envelope():
    # Synthetic declared UN values, NOT a transcription of inaccessible norm
    # tables; tests only decree equations and their selection semantics.
    return dict(purpose='classification', requirement_regime='existing_or_changed',
        norm_basis=dict(title='Synthetic arithmetic test, not licensed norm content', edition='2025 arithmetic fixture',
            sha256='a' * 64, locator='synthetic values for decree equation tests'),
        norm_catalogue_number='520674', design_outdoor_c=-15,
        vertical_window_area_m2=20, vertical_facade_area_m2=100, window_un20_w_m2k=1.5,
        elements=[dict(id='wall', area_m2=80, un20_w_m2k=.30, boundary='outdoors', reduction_b=1, design_indoor_c=20),
            dict(id='window', area_m2=20, un20_w_m2k=1.5, boundary='outdoors', reduction_b=1, design_indoor_c=20)])


def test_classification_uses_same_nzeb_reference_for_old_house_and_ground_minimum():
    data = ref_envelope(); a = cz.reference_envelope(cz.ReferenceEnvelope.model_validate(data))
    assert a['mean_u_reference_w_m2k'] == pytest.approx(.392)
    data['purpose'] = 'requirement'
    b = cz.reference_envelope(cz.ReferenceEnvelope.model_validate(data))
    assert b['mean_u_reference_w_m2k'] == pytest.approx(.56)
    data['elements'].append(dict(id='slab', area_m2=100, un20_w_m2k=.45,
        boundary='ground_floor', reduction_b=.1, design_indoor_c=20))
    r = cz.reference_envelope(cz.ReferenceEnvelope.model_validate(data))
    assert r['elements'][-1]['htr_reference_w_k'] == pytest.approx(100 * .45 * 15 / 35)
    assert not r['can_issue']
    data['norm_basis']['edition'] = '2011'
    with pytest.raises(ValidationError): cz.ReferenceEnvelope.model_validate(data)


@pytest.mark.parametrize('temp,expected', [(18,1), (22,1), (20,1), (4,1.75), (10,1.75), (30,.75)])
def test_public_zone_factor_edges(temp, expected):
    assert cz.zone_temperature_factor(temp) == expected


def test_primary_reduction_uses_building_area_threshold_interpolation_and_area_weights():
    data = dict(purpose='classification', requirement_regime='existing_or_changed',
        zones=[dict(id='a', residential=True, reference_area_m2=100, reference_heating_need_kwh=3500),
            dict(id='b', residential=False, reference_area_m2=50, reference_heating_need_kwh=4500)],
        reference_delivered_by_end_use_kwh=dict(heating=1000, lighting=100))
    r = cz.reference_primary(cz.ReferencePrimary.model_validate(data))
    # Building area 150: residential at 35 ->25%, nonresidential 40%; AREA
    # weights give 30%, not energy weights or each zone's own area threshold.
    assert r['reduction_percent'] == 30
    assert r['unreduced_nonrenewable_primary_kwh'] == 1210
    assert r['nonrenewable_primary_reference_kwh'] == 847
    data['purpose'] = 'requirement'
    r = cz.reference_primary(cz.ReferencePrimary.model_validate(data))
    assert r['reduction_percent'] == 3
    assert r['nonrenewable_primary_reference_kwh'] == 1173.7


def test_fan_power_uses_one_fan_units_and_clamp():
    assert cz.fan_reference_sfp(0, 3600)['electrical_power_w'] == 0
    assert cz.fan_reference_sfp(3600, 3600)['electrical_power_w'] == pytest.approx(1500)
    # (1.0547 - 2.5576/2 + 3.6314/4 - 1.1285/8) * 1500 * .5
    assert cz.fan_reference_sfp(1800, 3600)['electrical_power_w'] == pytest.approx(407.015625)
    with pytest.raises(ValueError): cz.fan_reference_sfp(1, 0)


def test_sources_and_api_do_not_claim_complete_standard_access_or_issuance():
    register = penb_compliance.register()
    assert not register['can_generate_unsigned_penb'] and not register['can_issue']
    assert register['output_target']['kind'] == 'complete_unsigned_penb_for_specialist_review'
    assert not register['output_target']['requires_specialist_for_software_completion']
    assert not register['output_target']['available']
    assert all(register['output_target']['signature_block'][key] == '' for key in ['specialist_name', 'authorization_number', 'preparation_date', 'signature'])
    assert register['legal_issuance']['blocks_unsigned_software_output'] is False
    assert all(g['id'] != 'registration' for g in register['release_gates'])
    assert next(s for s in register['standards'] if s['code'] == 'ČSN 73 0540-2')['edition'] == '2025'
    assert all(not s['full_text_reviewed'] for s in register['standards'])
    c = TestClient(app, base_url='http://127.0.0.1:8765')
    assert c.get('/api/penb/compliance').json()['can_issue'] is False
    r = c.post('/api/penb/hourly-zone', json=case())
    assert r.status_code == 200, r.text
    assert not r.json()['can_issue'] and 'hourly' not in r.json()
    assert c.post('/api/penb/reference-envelope', json=ref_envelope()).status_code == 200
