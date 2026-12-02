"""Analytical polygon/volume targets; compiler checks, no annual simulation."""
import math
import numpy as np
import pytest
from backend.models import demo_document,Room,Opening
from backend import energy_surfaces,roof_geometry,geometry,penb_exchange,zone_editing,thermal_zoning
from backend.penb_project_adapter import compile_project
from backend.penb_assessment_models import Construction
from penb_examples import candidate


def document():
    doc=demo_document('SYNTHETIC gable and step contact')
    doc.rooms=[Room(id='a',name='Flat A',polygon=[(0,0),(4,0),(4,4),(0,4)],height=4,elevation=0,
        openings=[Opening(id='original-pane',wall=1,offset=.2,width=1.6,height=3,sill=.8)]),
        Room(id='b',name='Gable B',polygon=[(4,0),(8,0),(8,4),(4,4)],height=3.5,elevation=.5)]
    doc.thermal_roof=dict(source_room_id='b',source_signature=roof_geometry.signature(doc),
        kind='symmetric-gable',axis=[0,1],center=2,span_m=4,eave_z=2.5,ridge_z=4.5,
        slope=1,pitch_deg=45,ceiling_z=4,attic_boundary='equivalent_roof')
    return doc


def test_actual_roof_contact_has_analytic_area_and_closed_distinct_volumes():
    doc=document();before=doc.model_dump_json()
    assert energy_surfaces.enabled(doc)
    out=energy_surfaces.compile_surfaces(doc)
    from backend.thermal_mesh import vector_area
    paired=[x for x in out['walls'] if x['adjacent']]
    # Integral along y of min(flat ceiling4, gable2.5+y)-floor0.5:
    # 2 * (1.5*(2.5+4)/2) + 1*4 - 4*0.5 = 11.75m².
    assert sum(np.linalg.norm(vector_area(np.array(x['vertices']))) for x in paired)/2==pytest.approx(11.75)
    closed=energy_surfaces.enclosure(doc,out)
    assert closed['closed']
    volumes={x['zone_id']:x['geometric_volume_m3'] for x in closed['zones']}
    assert volumes==pytest.approx({'a':64.,'b':47.})
    assert geometry.validate(doc)['valid'],geometry.validate(doc)['errors']
    assert doc.model_dump_json()==before


def test_nonrectangular_glass_fragments_keep_exact_source_area_and_material():
    doc=document();out=energy_surfaces.compile_surfaces(doc)
    row=out['opening_audit']['original-pane']
    assert row['source_area_m2']==pytest.approx(4.8)
    assert row['interzone_area_m2']==pytest.approx(4.195)
    assert row['exterior_area_m2']==pytest.approx(.605)
    assert row['residual_m2']==pytest.approx(0,abs=1e-8)
    cfg=candidate(doc)
    cfg.constructions['source-glass']=Construction(kind='window',u_w_m2k=.8,capacity_j_m2k=0,effective_solar_transmittance=.4)
    cfg.reference_un20['source-glass']=1.5;cfg.opening_constructions={'original-pane':'source-glass'}
    compiled=compile_project(doc,cfg)
    audit=compiled['geometry_audit']
    assert audit['schema_valid'] and audit['enclosure']['closed']
    panes=[x for x in audit['openings'] if 'original-pane' in x.get('original_opening_ids',[])]
    assert sum(x['area_m2'] for x in panes)==pytest.approx(4.8)
    assert all(x['assigned_construction']=='source-glass' for x in panes)
    assert sum(p.area_m2 for p in compiled['actual'].partitions)==pytest.approx(11.75)
    from backend import energy
    model,_=energy.epjson(doc,resolved_weather=dict(latitude=49,longitude=16,elevation=200),apply_ground=False)
    assert all(3<=p['number_of_vertices']<=4 for p in model['FenestrationSurface:Detailed'].values())
    assert energy_surfaces.audit_apertures(model)['max_outside_parent_area_m2']<1e-8


def test_merge_preserves_step_roof_volume_and_exact_opaque_internal_mass():
    doc=document();doc.thermal_zones=[x.model_copy(deep=True) for x in doc.rooms]
    doc.zoning=dict(source_signature=thermal_zoning.source_signature(doc),virtual_boundaries=[])
    before=doc.model_dump_json()
    group=dict(id='merged-ab',name='Same controlled temperature',reason='Synthetic explicit grouping',
        member_ids=['a','b'],preserve_level_parts=True,surface_export_version='piecewise-roof-cells-1')
    result=zone_editing.compose(doc,doc.thermal_zones,[group])
    assert doc.model_dump_json()==before
    assert result.zoning['composite_zones'][0]['energy_export_supported']
    assert result.thermal_zones[0].volume_override_m3==pytest.approx(111.)
    closed=energy_surfaces.enclosure(result)
    assert closed['closed'] and closed['zones'][0]['geometric_volume_m3']==pytest.approx(111.)
    assert sum(x['area_one_side_m2'] for x in result.zoning['internal_mass'])==pytest.approx(7.555)
    assert result.thermal_roof['zone_meshes']['merged-ab']['preserved_source_cells']
    from backend.building_completion import closure
    mesh=result.thermal_roof['zone_meshes']['merged-ab']
    mesh_check=closure(np.array(mesh['vertices']),mesh['faces'])
    assert mesh_check['boundary_edges']==mesh_check['nonmanifold_edges']==0
    compiled=compile_project(result,candidate(result))
    assert not compiled['actual'].partitions
    assert compiled['geometry_audit']['source_cell_internal_mass']==result.zoning['internal_mass']


def test_uniform_ordinary_roof_branch_does_not_silently_switch_compiler():
    doc=document();doc.rooms[0].height=3.5;doc.rooms[0].elevation=.5
    doc.thermal_roof['source_signature']=roof_geometry.signature(doc)
    assert not energy_surfaces.enabled(doc)
