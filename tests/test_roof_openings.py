import copy
import pytest
from backend import document_building as db,roof_openings as ro,thermal_zoning as tz,energy
from backend.models import Document
from backend.geometry import horizontal_faces
from backend.energy_surfaces import audit_apertures
from backend.thermal_mesh import enclosure_audit
from test_document_building import fixture


def model():
    d,r=fixture();r.blocks[0].trace.points=[(.1,.9),(.6,.9),(.6,.4),(.1,.4)]
    # 2x6 m window across the future internal partition at x=5.
    r.rooflights=[db.Rooflight(id='sky',block_id='ground',trace=dict(sheet_id='ground',points=[(.3,.8),(.4,.8),(.4,.5),(.3,.5)]),rise_m=.4,reference=r.blocks[0].reference)]
    r.partitions=[db.Partition(id='partition',block_id='ground',trace=dict(sheet_id='ground',points=[(.35,.9),(.35,.4)]),reference=r.blocks[0].reference)]
    draft=db.save(d,r);draft.building=db.build(draft)
    return Document.model_validate(tz.preview(draft,infer_doorways=False)['preview_document'])


def test_split_roof_windows_conserve_projected_area_and_have_actual_hosts(monkeypatch):
    from backend import source_data
    # Synthetic in-memory drawing: PDF ingestion is covered separately.
    monkeypatch.setattr(source_data,'inventory',lambda d:[])
    d=model();before=d.model_dump();r=ro.compile(d)
    assert len(r['openings'])==2
    assert r['projected_area_m2']==pytest.approx(12)
    assert r['gross_roof_area_m2']==pytest.approx(100)
    assert r['opaque_roof_area_m2']==pytest.approx(88)
    assert r['lights'][0]['cover_surface_area_m2'] is None
    assert d.model_dump()==before
    assert {o['parent_id'] for o in r['openings']}<={f['id'] for f in horizontal_faces(d)}
    ep,_=energy.epjson(d,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    ids={o['id'] for o in r['openings']}
    assert ids<=ep['FenestrationSurface:Detailed'].keys()
    assert all(ep['FenestrationSurface:Detailed'][id]['surface_type']=='Window' for id in ids)
    assert enclosure_audit(ep)['closed']
    assert audit_apertures(ep)['max_outside_parent_area_m2']<1e-6
    # Gross parent remains unchanged; no extra cut and no double subtraction.
    assert sum(o['area_m2'] for o in r['openings'])==pytest.approx(12)


def test_duplicate_outside_and_buried_rooflight_fail_closed():
    d=model();r=d.reconstruction['document_recipe']['parameters']
    copylight=copy.deepcopy(r['rooflights'][0]);copylight['id']='duplicate';r['rooflights'].append(copylight)
    with pytest.raises(ValueError,match='Překryv'):ro.compile(d)
    r['rooflights'].pop();r['rooflights'][0]['trace']['points'][0]=(.05,.8)
    with pytest.raises(ValueError,match='pokrytí'):ro.compile(d)
    d=model();faces=horizontal_faces(d)
    for f in faces:
        if f['kind']=='Roof':f['boundary']='Surface'
    with pytest.raises(ValueError,match='pokrytí'):ro.compile(d,faces)


@pytest.mark.parametrize('curtain_polygon', [False, True])
def test_gable_rooflight_uses_actual_slope_in_analytical_exports(monkeypatch, tmp_path, curtain_polygon):
    import math
    from backend import epb_building, penb_exchange, penb_reference_calculation, source_data
    from backend.penb_project_adapter import compile_project
    from backend.penb_solar_acceptance import SolarEvidence
    from backend.penb_solar_weather import DistantShading
    from penb_examples import candidate
    from test_epb_building import BASIS
    monkeypatch.setattr(source_data,'inventory',lambda _:[])

    doc,recipe=fixture()
    block=recipe.blocks[0]
    block.trace.points=[(.1,.9),(.6,.9),(.6,.4),(.1,.4)]
    block.elevation=7.5
    block.roof_kind='gable'
    block.roof_attic_present=False
    block.roof_rise_m=2.
    recipe.rooflights=[db.Rooflight(id='pitched-sky',block_id=block.id,
        trace=dict(sheet_id='ground',points=[(.2,.8),(.25,.8),(.25,.7),(.2,.7)]),
        rise_m=.1,reference=block.reference,installation='roof_plane')]
    saved=db.save(doc,recipe)
    assert saved.thermal_roof is not None
    saved.building=db.build(saved)
    saved=Document.model_validate(tz.preview(saved,infer_doorways=False)['preview_document'])
    rooflight,=ro.compile(saved)['openings']
    assert rooflight['area_m2']==pytest.approx(2.*math.hypot(1.,.4))
    assert sorted({round(vertex[2],6) for vertex in rooflight['vertices']})==[11.3,11.7]

    ep,_=energy.epjson(saved,resolved_weather=dict(latitude=49,longitude=16,elevation=200))
    assert enclosure_audit(ep)['closed']
    assert audit_apertures(ep)['max_outside_parent_area_m2']<1e-6
    assert rooflight['id'] in ep['FenestrationSurface:Detailed']
    pane=ep['FenestrationSurface:Detailed'][rooflight['id']]
    assert sorted({pane[f'vertex_{i}_z_coordinate'] for i in range(1,pane['number_of_vertices']+1)})==[3.8,4.2]
    report=penb_exchange.geometry_exchange(saved)
    exported=next(row for row in report['audit']['openings'] if row['source_opening']==rooflight['id'])
    assert exported['area_m2']==pytest.approx(rooflight['area_m2'])
    cfg=candidate(saved)
    cfg.reference_blind_control='legacy_uncontrolled'
    cfg.solar_evidence=SolarEvidence(method='iso52016_detailed',
        fixed_shading_factor=dict(value=cfg.fixed_shading_factor,source_basis=BASIS),
        opaque_absorptance_by_construction={})
    for name,pane in ep['FenestrationSurface:Detailed'].items():
        if pane['surface_type']!='Window':
            continue
        heights=[pane[f'vertex_{i}_z_coordinate'] for i in range(1,pane['number_of_vertices']+1)]
        cfg.element_shading[name]=DistantShading(method='iso52010_distant_method1',source_basis=BASIS,
            gbxml_to_skyline_datum_offset_m=0.,surface_base_height_m=min(heights),
            surface_vertical_height_m=max(heights)-min(heights),
            skyline=[dict(upper_azimuth_deg=360,obstacle_height_m=4.,horizontal_distance_m=5.)])
    if curtain_polygon:
        import hashlib
        import numpy as np
        from lxml import etree
        from backend import penb_climate, penb_detailed_shading_binding, penb_solar, store
        from backend.penb_assessment_models import GlazingOptics, ReferenceGlazingOptics
        from backend.penb_curtain_wall import CurtainWall
        from backend.penb_envelope import DesignConditions

        monkeypatch.setattr(store, 'DATA', tmp_path)
        raw = b'Synthetic sloped curtain wall: net glass and a parallel offset opaque plate.'
        sha = hashlib.sha256(raw).hexdigest()
        source = dict(BASIS, sha256=sha)
        original = tmp_path/'evidence'/saved.id/'sloped-panel'/'panel.txt'
        original.parent.mkdir(parents=True)
        original.write_bytes(raw)
        saved.evidence.append(dict(id='sloped-panel', filename='panel.txt', kind='document', pages=1, sha256=sha))
        pane_id, host_id = rooflight['id'], exported['parent_surface']
        host = next(row for row in report['audit']['surfaces'] if row['source_surface']==host_id)
        root = etree.fromstring(report['xml'].encode())
        ns = {'g': penb_exchange.NS}
        element = next(el for el in root.findall('g:Campus/g:Surface/g:Opening', ns)
                       if el.findtext('g:Name', namespaces=ns)==pane_id)
        points = np.asarray([[float(c.text) for c in p.findall('g:Coordinate', ns)]
            for p in element.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint', ns)])
        north = math.radians(report['audit']['model_north_deg'])
        points = points @ np.array([[math.cos(north), -math.sin(north), 0.],
                                    [math.sin(north), math.cos(north), 0.], [0.,0.,1.]])
        glass = points.mean(axis=0) + .8*(points-points.mean(axis=0))
        east = glass[1]-glass[0]; east /= np.linalg.norm(east)
        up = glass[-1]-glass[0]; up /= np.linalg.norm(up)
        normal = np.cross(east,up)
        if normal[2] < 0:
            normal = -normal
        plate = glass + .3*normal
        cfg.element_shading.pop(pane_id)
        cfg.reference_selection_policy = 'source_checked_geometry'
        cfg.envelope_design = DesignConditions(source_basis=source, outdoor_temperature_c=-12,
            zone_temperatures_c={z.id: 20. for z in saved.thermal_zones})
        cfg.reference_glazing_optics = ReferenceGlazingOptics(source_basis=source,
            solar_factor_basis='already_angle_corrected', incidence_correction_factor=1.)
        cfg.constructions['window'].glazing_optics = GlazingOptics(source_basis=source,
            glass_solar_transmittance=.62, glazing_fraction=.64)
        gross_area, glass_area = exported['area_m2'], .64*exported['area_m2']
        tilt = math.degrees(math.atan(.4))
        cfg.curtain_walls = {host_id: CurtainWall(whole_u_w_m2k=1.1,
            total_module_area_m2=host['gross_area_m2'], translucent_module_area_m2=gross_area,
            installed_tilt_deg=tilt, module_source_basis=source, assembly_interfaces_included=True,
            building_junctions_excluded=True,
            part_conductances_w_k={host_id: 1.1*host['opaque_area_m2'], pane_id: 1.1*gross_area},
            net_glass_areas_m2={pane_id: glass_area}, net_glass_shadow_geometry={pane_id: dict(
                source_basis=source, glass_vertices_m=glass.tolist(), opaque_obstacles_m=[plate.tolist()])})}
    compiled=compile_project(saved,cfg)
    compounded=cfg.model_copy(update={'solar_evidence':cfg.solar_evidence.model_copy(
        update={'method':'cz264_annex5_c5_simplified'})})
    with pytest.raises(ValueError,match=r'C\.5\(a\).*geometrickým|Polygonové stínění LOP'):
        compile_project(saved,compounded)
    references=penb_reference_calculation.build_references(compiled,cfg,requirement_regime='nzeb_2022',
        requirement_applicable=True,selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    entry=next(row for row in compiled['envelope'] if rooflight['id'] in row['source_ids'])
    cases = (compiled['actual'],references['classification']['case'],references['requirement']['case'])
    if curtain_polygon:
        penb_detailed_shading_binding.validate(cfg, compiled,
            list(zip(('actual','reference','reference_requirement'), cases, strict=True)))
        plane = next(s.solar_plane for z in compiled['actual'].zones for s in z.surfaces if s.id==entry['id'])
        weather = penb_solar.mpo_perez(penb_climate.hourly(), {'glass': compiled['plane_definitions'][plane]})
        alt = np.radians(weather['geometry']['altitude_deg'])
        az = np.radians(weather['geometry']['azimuth_north_clockwise_deg'])
        rays = np.column_stack((np.cos(alt)*np.sin(az), np.cos(alt)*np.cos(az), np.sin(alt)))
        facing = (alt>0)&(rays@normal>1e-8)
        scale = np.divide(.3,rays@normal,out=np.zeros(len(alt)),where=facing)
        width = np.linalg.norm(glass[1]-glass[0]); height = np.linalg.norm(glass[-1]-glass[0])
        covered = np.maximum(0.,1.-abs(scale*(rays@east))/width)*np.maximum(0.,1.-abs(scale*(rays@up))/height)
        source_plane = weather['plane_components']['glass']
        assert np.any(facing & (covered>.2) & (covered<.9))
        expected_irradiance = np.asarray(source_plane['direct_and_circumsolar_w_m2'])*(1.-covered*facing) + source_plane['diffuse_w_m2']
    for case in cases:
        zone,=case.zones
        surface=next(row for row in zone.surfaces if row.id==entry['id'])
        assert compiled['plane_definitions'][surface.solar_plane]['tilt_deg']==pytest.approx(
            math.degrees(math.atan(.4)))
        assert surface.area_m2==pytest.approx(rooflight['area_m2'])
        if curtain_polygon:
            assert [hour.irradiation_w_m2[surface.solar_plane] for hour in zone.hours[-8760:]] == pytest.approx(
                expected_irradiance, abs=1e-7)
            assert surface.area_m2*surface.window_solar_transmittance == pytest.approx(
                glass_area*(.62 if case is compiled['actual'] else .50))
        expected=math.fsum(hour.irradiation_w_m2[s.solar_plane]*s.window_solar_transmittance*s.area_m2
            for s in zone.surfaces if s.window_solar_transmittance>0 for hour in zone.hours[-8760:])/1000.
        assert expected>0
        result=epb_building.calculate(case)
        assert result['annual_balance']['transmitted_solar_kwh']==pytest.approx(expected,abs=1e-8)


def test_material_assignment_consumes_every_split_rooflight():
    from backend import construction_inputs as ci
    d=model();ref=dict(asset_id='plan',page=1,locator='Rooflight U table',method='visual')
    req=ci.Request(revision=d.revision,types={'sky-type':dict(name='Existing rooflight',kind='window',state='existing',u_w_m2k=2.4,source_refs=[ref],note='Documented existing rooflight U, optics unresolved.')},assignments={'sky':dict(construction_id='sky-type',basis='documented',note='Plan identifies the actual rooflight.')})
    p=ci.preview(d,req);d=ci.apply(d,ci.Apply(**req.model_dump(),preview_sha256=p['preview_sha256']))
    consumed=ci.consumption(d)
    assert len([v for v in consumed['openings'].values() if v=='sky-type'])==2


def test_energyplus_accepts_actual_split_roof_window_export(tmp_path,monkeypatch):
    import json,subprocess
    from backend import source_data,construction_inputs as ci
    if not energy.binary().exists():pytest.skip('EnergyPlus not installed')
    monkeypatch.setattr(source_data,'inventory',lambda d:[])
    monkeypatch.setattr(source_data,'inventory',lambda d:[dict(asset_id='plan',page=1,sha256='abc',visual_required=True,read_error=None,filename='plan.txt')])
    d=model();ref=dict(asset_id='plan',page=1,locator='Synthetic documented rooflight U',method='visual')
    req=ci.Request(revision=d.revision,types={'sky':dict(name='Rooflight',kind='window',u_w_m2k=2.4,source_refs=[ref],note='Synthetic input for native geometry/export validation only.')},assignments={'sky':dict(construction_id='sky',basis='documented',note='Exact synthetic rooflight identity.')})
    p=ci.preview(d,req);d=ci.apply(d,ci.Apply(**req.model_dump(),preview_sha256=p['preview_sha256']))
    # No PDF on disk in this synthetic geometry/export test.
    monkeypatch.setattr(source_data,'inventory',lambda d:[])
    ep,weather=energy.epjson(d)
    roof=ro.compile(d)
    assert all(ep['FenestrationSurface:Detailed'][o['id']]['construction_name']=='source-sky' for o in roof['openings'])
    ep['RunPeriod']['annual'].update(begin_month=10,begin_day_of_month=15,end_month=10,end_day_of_month=15)
    file=tmp_path/'input.epJSON';file.write_text(json.dumps(ep))
    run=subprocess.run([str(energy.binary()),'-w',weather['path'],'-d',str(tmp_path),str(file)],capture_output=True,text=True,timeout=60)
    assert run.returncode==0,(tmp_path/'eplusout.err').read_text()[-7000:]


def test_l_shaped_roof_never_splits_rectangular_light_at_arbitrary_diagonal(tmp_path,monkeypatch):
    import json,subprocess,math
    from backend import source_data
    d,r=fixture()
    def trace(xy):return dict(sheet_id='ground',points=[(.1+.05*x,.9-.05*y) for x,y in xy])
    r.blocks[0].trace=db.Trace.model_validate(trace([(0,0),(10,0),(10,8),(6,8),(6,8.2),(0,8.2)]))
    r.rooflights=[db.Rooflight(id='near-diagonal',block_id='ground',trace=trace([(4.4995,1),(5.4995,1),(5.4995,6),(4.4995,6)]),rise_m=.4,reference=r.blocks[0].reference)]
    draft=db.save(d,r);draft.building=db.build(draft)
    d=Document.model_validate(tz.preview(draft,infer_doorways=False)['preview_document'])
    report=ro.compile(d)
    assert len(report['openings'])==1 and report['projected_area_m2']==pytest.approx(5)
    assert report['gross_roof_area_m2']==pytest.approx(81.2)
    assert report['opaque_roof_area_m2']==pytest.approx(76.2)
    assert all(math.dist(a,b)>=.01 for o in report['openings'] for i,a in enumerate(o['vertices']) for b in o['vertices'][i+1:])
    monkeypatch.setattr(source_data,'inventory',lambda d:[])
    ep,weather=energy.epjson(d);assert enclosure_audit(ep)['closed']
    assert audit_apertures(ep)['max_outside_parent_area_m2']<1e-6
    if energy.binary().exists():
        ep['RunPeriod']['annual'].update(begin_month=10,begin_day_of_month=15,end_month=10,end_day_of_month=15)
        path=tmp_path/'lroof.epJSON';path.write_text(json.dumps(ep))
        run=subprocess.run([str(energy.binary()),'-w',weather['path'],'-d',str(tmp_path),str(path)],capture_output=True,text=True,timeout=60)
        err=(tmp_path/'eplusout.err').read_text()
        assert run.returncode==0 and '** Severe' not in err,err[-6000:]
