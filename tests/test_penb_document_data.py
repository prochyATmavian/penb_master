import pytest
from backend import penb_document,penb_assessment_calc as calc
from backend.models import demo_document
from backend.penb_project_adapter import compile_project
from backend.penb_assessment_models import Assessment
from penb_examples import candidate
from test_epb_building import BASIS


def metadata(ids):
    return dict(source_basis=BASIS,municipality='SYNTHETIC',municipality_part='',street='',house_number='1',
        cadastral_territory='Synthetic territory',parcel_numbers=['1/1'],predominant_use='Synthetic use',construction_period='2000',
        building_heritage_protected=False,territory_heritage_protected=False,building_description='Synthetic documented test building.',
        external_conditioned_volume_m3=300,zone_reference_areas_m2={z:90/len(ids) for z in ids},
        part_of_project_documentation=False)


def test_reference_physical_capacities_are_never_fitted_to_effective_zone_target():
    doc=demo_document('no-capacity-fitting');cfg=candidate(doc);compiled=compile_project(doc,cfg)
    actual={s.id:s.capacity_j_m2k for z in compiled['actual'].zones for s in z.surfaces}
    reference,_=calc.reference(compiled,cfg)
    assert {s.id:s.capacity_j_m2k for z in reference.zones for s in z.surfaces}==actual
    assert not compiled['reference_capacity_audit']['automatic_scaling']
    assert not compiled['reference_capacity_audit']['reference_effective_capacity_verified']


def test_document_reference_areas_require_exact_correspondence_and_sum():
    doc=demo_document('document-fields');cfg=candidate(doc)
    cfg.energy_reference_area_m2=90
    raw=cfg.model_dump(mode='json');raw['document_data']=metadata(list(cfg.zones))
    accepted=Assessment.model_validate(raw)
    assert sum(accepted.document_data.zone_reference_areas_m2.values())==90
    raw['document_data']['zone_reference_areas_m2'][list(cfg.zones)[0]]+=1
    with pytest.raises(ValueError,match='Součet'):Assessment.model_validate(raw)


def test_enex_discovery_does_not_manufacture_an_import_format():
    status=penb_document.enex_status()
    assert status['portal']=='https://enex.mpo.gov.cz/'
    assert not status['can_submit'] and not status['public_current_xsd_found']
    assert status['evidence'] and status['proposed_resolution']



def test_replay_uses_recorded_enex_observations_without_vendor_fixture_dependency(tmp_path,monkeypatch):
    from backend import penb_energie_live
    original=penb_document.enex_status();assert original['current_vendor_example']['available']
    monkeypatch.setattr(penb_energie_live,'BASE',tmp_path/'no-vendor-files-in-runtime')
    standalone=penb_document.enex_status()
    assert not standalone['current_vendor_example']['available']
    assert standalone['current_vendor_example']['sha256'] is None
    result={'protocol':{'enex':original}}
    restored=penb_document.protocol_enex_snapshot(result)
    assert restored==original and restored is not original and not restored['can_submit']
    import copy
    invalid=copy.deepcopy(result);invalid['protocol']['enex']['can_submit']=True
    with pytest.raises(ValueError):penb_document.protocol_enex_snapshot(invalid)
