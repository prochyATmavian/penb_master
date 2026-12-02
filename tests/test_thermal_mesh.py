import copy
import numpy as np
import pytest
from backend import energy
from backend.thermal_mesh import enclosure_audit,vertices,vector_area,clip_shading_below_model,write_vertices
from test_plan_repair import repaired


def test_export_rejects_a_missing_face_even_with_tiny_area_residual():
    doc=repaired();model,_=energy.epjson(doc,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    surfaces=model['BuildingSurface:Detailed']
    name=next(n for n,s in surfaces.items() if s['surface_type']=='Floor' and s['outside_boundary_condition']=='Ground' and len(s['vertices'])==3)
    raw=surfaces[name];a,b,c=vertices(raw);q=a+.01*(b-a);r=a+.01*(c-a)
    tiny=copy.deepcopy(raw);write_vertices(tiny,[a,q,r]);write_vertices(raw,[q,b,c,r]);surfaces['tiny-floor-patch']=tiny
    assert np.linalg.norm(vector_area(vertices(tiny)))<.05
    assert enclosure_audit(model)['closed']
    del surfaces['tiny-floor-patch']
    with pytest.raises(ValueError,match='Neuzavřená|protější'):energy.geometry_audit(doc,model)


def test_reciprocal_faces_must_have_reversed_normals_and_matching_vertices():
    doc=repaired();model,_=energy.epjson(doc,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    name=next(n for n,s in model['BuildingSurface:Detailed'].items() if s['outside_boundary_condition']=='Surface')
    model['BuildingSurface:Detailed'][name]['vertices'].reverse()
    with pytest.raises(ValueError,match='protější'):enclosure_audit(model)


def test_physical_air_capacity_and_ventilation_exclude_midplane_slab_volume():
    doc=repaired();before=doc.model_dump();model,_=energy.epjson(doc,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    audit=energy.geometry_audit(doc,model)
    assert doc.model_dump()==before
    assert audit['enclosure']['closed'] and audit['enclosure']['boundary_edges']==0
    assert audit['omitted_short_wall_area_m2']==audit['horizontal_residual_m2']==0
    for q in audit['mesh_repair']['zone_quantities']:
        zone=q['zone_id'];geom=q['geometric_volume_m3'];air=q['air_volume_m3']
        assert model['Zone'][zone]['volume']=='Autocalculate'
        assert model['ZoneCapacitanceMultiplier:ResearchSpecial'][zone]['temperature_capacity_multiplier']*geom==pytest.approx(air)
        flow=model['ZoneInfiltration:DesignFlowRate'][zone]['design_flow_rate']
        assert flow==pytest.approx(air*(.1 if zone=='attic' else doc.settings.air_changes)/3600)
        assert q['net_floor_area_m2']>=0


def test_below_building_shading_clips_the_crossing_face_instead_of_moving_map_heights():
    def point(x,y,z):return dict(vertex_x_coordinate=x,vertex_y_coordinate=y,vertex_z_coordinate=z)
    model={'BuildingSurface:Detailed':{'floor':{'vertices':[point(0,0,0),point(1,0,0),point(1,1,0)]}},
      'Shading:Building:Detailed':{'crossing':{'vertices':[point(5,0,-2),point(5,2,2),point(5,4,2)],'number_of_vertices':3},
       'below':{'vertices':[point(7,0,-2),point(7,2,-2),point(7,4,-1)],'number_of_vertices':3}}}
    report=clip_shading_below_model(model)
    assert report['clipped_faces']==2 and 'below' not in model['Shading:Building:Detailed']
    v=vertices(model['Shading:Building:Detailed']['crossing'])
    assert len(v)==4 and min(v[:,2])==0 and max(v[:,2])==2


def test_small_nearly_coincident_floor_overlay_is_contracted_without_a_hole():
    doc=repaired()
    # Add a measured 4 mm skew to a corner of the top floor. The lower/upper
    # footprints now produce a narrow exposed-floor patch at their interface.
    for room in doc.thermal_zones:
        if room.source_room_id=='room-2' and not room.roof_uncapped:
            room.polygon=[(x+.004 if x==6 else x,y) for x,y in room.polygon]
    from backend import thermal_zoning
    doc.plan_repair['zone_signature']=thermal_zoning.stamp([r.model_dump(mode='json') for r in doc.thermal_zones])
    model,_=energy.epjson(doc,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    report=energy.geometry_audit(doc,model)
    assert report['enclosure']['closed'] and report['enclosure']['boundary_edges']==0
    assert report['mesh_repair']['max_node_displacement_m']<=.02
