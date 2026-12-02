"""Material absorption and optical incidence must remain separate operands."""
from copy import deepcopy
import gzip
import importlib.util
import json
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('iso_floor_author', ROOT/'scripts/author_penb_iso_current_floor.py')
author = importlib.util.module_from_spec(spec)
spec.loader.exec_module(author)


def raw():
    return json.loads(gzip.decompress((author.ORIGINAL/'940-input.json.gz').read_bytes()))


def contract(mode='covered_ground_contact'):
    return dict(prescribed_opaque_absorptance=.6,
        thermal_outdoor_surrogate_is_not_optical_exposure=True,
        optical_decision=dict(mode=mode, status='physical_inference', reviewer='test',
            basis='Synthetic guard control, not source evidence',
            direct_and_diffuse_optical_occlusion=True, tilt_deg=180,
            ground_reflectivity=.2, ground_reflectivity_basis='Synthetic fixed test operand'))


def test_covered_floor_has_prescribed_material_property_and_explicit_zero_incidence():
    source = raw()
    before = deepcopy(source)
    result = author.apply_floor_decision(source, contract())
    assert source == before
    floor = next(s for s in result['surfaces'] if s['id']=='floor')
    assert floor['solar_absorptance'] == .6
    assert floor['solar_plane'] == 'FLOOR_EXPLICIT'
    assert all(h['irradiation_w_m2']['FLOOR_EXPLICIT']==0 for h in result['hours'])
    assert all(s['solar_absorptance']==.6 for s in result['surfaces'] if s['kind']=='opaque')
    # Covered-floor physical forcing is unchanged; do not change the result by
    # accidentally borrowing upward roof irradiation when fixing alpha.
    old_floor = next(s for s in source['surfaces'] if s['id']=='floor')
    for a,b in zip(source['hours'],result['hours']):
        assert old_floor['solar_absorptance']*a['irradiation_w_m2'][old_floor['solar_plane']] == floor['solar_absorptance']*b['irradiation_w_m2'][floor['solar_plane']]


def test_downward_floor_uses_only_explicit_albedo_reflected_horizontal_series():
    source = raw()
    result = author.apply_floor_decision(source, contract('unobstructed_downward'))
    for a,b in zip(source['hours'],result['hours']):
        assert b['irradiation_w_m2']['FLOOR_EXPLICIT'] == .2*a['irradiation_w_m2']['HOR']
    assert result['hours'][816:840] != source['hours'][816:840]


@pytest.mark.parametrize('damage', ['alpha','implicit_optics','unreviewed','no_basis','upward','no_occlusion','rho','rho_basis','tilt'])
def test_missing_or_unphysical_source_decisions_are_rejected(damage):
    c=contract('unobstructed_downward' if damage in ('rho','rho_basis','tilt') else 'covered_ground_contact')
    d=c['optical_decision']
    if damage=='alpha': c['prescribed_opaque_absorptance']=0
    elif damage=='implicit_optics': c['thermal_outdoor_surrogate_is_not_optical_exposure']=False
    elif damage=='unreviewed': d['status']='unknown'
    elif damage=='no_basis': d['basis']=''
    elif damage=='upward': d['mode']='HOR'
    elif damage=='no_occlusion': d['direct_and_diffuse_optical_occlusion']=False
    elif damage=='rho': d['ground_reflectivity']=float('nan')
    elif damage=='rho_basis': d['ground_reflectivity_basis']=''
    elif damage=='tilt': d['tilt_deg']=0
    with pytest.raises(ValueError): author.apply_floor_decision(raw(), c)
