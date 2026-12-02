import pytest
from backend import replay,document_openings,document_building as db,building_completion as bc
from test_document_building import fixture


def test_incomplete_structural_draft_records_analytical_blocker_and_actual_apertures(monkeypatch):
    d,r=fixture();d=db.save(d,r);d.building=bc.build(d);before=d.model_dump()
    def blocked(*args,**kwargs):raise ValueError('Reciprocal analytical faces are not available.')
    monkeypatch.setattr(document_openings,'audit',blocked)
    result=replay.verify_document_openings(d)
    assert result['available'] is False and result['analytical_status']=='blocked'
    assert result['analytical_error']=='Reciprocal analytical faces are not available.'
    assert result['physical_apertures_available'] and result['scope']=='structural_draft_replay'
    rows={row['record']['id']:row for row in result['physical_apertures']}
    assert rows['w1']['physical_part_present'] and rows['w1']['physical_kind']=='window'
    part=next(p for p in d.building['parts'] if p['id']=='w1')
    assert rows['w1']['physical_z_range_m']==[min(v[2] for v in part['vertices']),max(v[2] for v in part['vertices'])]
    assert d.model_dump()==before


def test_assigned_thermal_topology_failure_is_not_waived(monkeypatch):
    d,r=fixture();d=db.save(d,r);d.building=bc.build(d);d.thermal_zones=[]
    def blocked(*args,**kwargs):raise ValueError('Actual thermal topology failed.')
    monkeypatch.setattr(document_openings,'audit',blocked)
    with pytest.raises(ValueError,match='Actual thermal topology failed'):replay.verify_document_openings(d)
