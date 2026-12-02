"""Source report/material identity, not a pretend numerical field solver."""
from copy import deepcopy
import pytest
from backend import penb_thermal_bridge_inventory as bridges
from backend.penb_assessment_models import Construction,Assessment
from backend.penb_project_adapter import compile_project
from backend.models import demo_document
from test_penb_thermal_bridge_inventory import inventory
from test_penb_construction_boundaries import assembly,BASIS
from penb_examples import candidate


def configured():
    doc=demo_document('SYNTHETIC numerical material source binding');cfg=candidate(doc)
    layers=assembly()
    for row,t in zip(layers['layers'],(.1,.05,.08)):row['thickness_m']=t
    cfg.constructions['wall']=Construction(kind='wall',assembly=layers,capacity_j_m2k=130000)
    base=compile_project(doc,cfg)
    face=next(e for e in base['envelope'] if e['zone_id']=='living' and e['construction']=='wall' and e['boundary']=='Outdoors')
    raw=inventory(face['source_ids'][0]);u=cfg.constructions['wall'].u_w_m2k
    snapshot=bridges.material_snapshot(cfg.constructions['wall'])
    for detail in raw['details']:
        detail['material_application_bindings']={'wall':dict(source_basis=BASIS,construction_id='wall',
            construction_data=deepcopy(snapshot),section_geometry_and_boundary_equivalence_basis=BASIS)}
        if detail['kind']=='linear':
            detail['source']['sections'][0]['u_w_m2k']=u;detail['source']['l2d_w_mk']=2*u+.2
        else:
            detail['source']['areas'][0]['u_w_m2k']=u;detail['source']['l3d_w_k']=u+.3+.01
    cfg.thermal_bridge_delta_u=0;cfg.detailed_thermal_bridges=bridges.Inventory.model_validate(raw)
    return doc,Assessment.model_validate(cfg.model_dump(mode='json'))


def test_report_signature_binds_actual_layers_and_each_numerical_operand_in_main_compiler():
    d,c=configured();r=compile_project(d,c)['actual_thermal_bridge_inventory']
    checks=r['numerical_material_application_checks']
    assert len(checks)==2 and all(x['construction_id']=='wall' for x in checks)
    assert len({x['material_and_product_snapshot_sha256'] for x in checks})==1
    assert all(not x['source_content_authenticated'] for x in checks)
    assert not r['can_issue']


def test_equal_U_does_not_allow_changed_thickness_to_reuse_old_numeric_detail():
    d,c=configured();old_u=c.constructions['wall'].u_w_m2k
    raw=c.model_dump(mode='json');raw['constructions']['wall']['assembly']['layers'][0]['thickness_m']*=2
    changed=Assessment.model_validate(raw)
    # The source layer here declares R directly, so its U stays identical.
    # Its different 2-D geometry still cannot inherit the original L/psi.
    assert changed.constructions['wall'].u_w_m2k==old_u
    with pytest.raises(ValueError,match='stejné U nestačí'):compile_project(d,changed)


def test_foreign_material_owner_and_partial_inventory_are_rejected():
    d,c=configured();raw=c.model_dump(mode='json')
    raw['detailed_thermal_bridges']['details'][0]['material_application_bindings']['wall']['construction_id']='roof'
    with pytest.raises(ValueError,match='jiné přiřazené'):compile_project(d,Assessment.model_validate(raw))
    raw=c.model_dump(mode='json');entry=raw['detailed_thermal_bridges']['details'][0]
    entry['material_application_bindings']['wrong']=entry['material_application_bindings'].pop('wall')
    with pytest.raises(ValueError,match='přesně pokrýt'):Assessment.model_validate(raw)


def test_scalar_U_and_unknown_layer_thickness_never_claim_material_equivalence():
    with pytest.raises(ValueError,match='Samotné U'):
        bridges.material_snapshot(Construction(kind='wall',u_w_m2k=.3,capacity_j_m2k=100000))
    with pytest.raises(ValueError,match='tloušťky'):
        bridges.material_snapshot(Construction(kind='wall',assembly=assembly(),capacity_j_m2k=100000))
