"""Distinct real surface bindings survive plane grouping and reference conversion."""
import copy
import math
import pytest
from backend.models import demo_document
from backend.penb_project_adapter import compile_project,preflight
from backend.penb_assessment_calc import reference
from penb_examples import candidate
from backend.penb_solar_weather import DistantShading, RectangularWindowShading, rectangular_window_sunlit_fraction
from test_epb_building import BASIS


@pytest.mark.parametrize('side, azimuth', [('left', 135.), ('right', 225.)])
def test_fin_extending_above_glass_uses_its_physical_height(side, azimuth):
    raw = dict(source_basis=BASIS, width_m=2., height_m=2.)
    extension = {f'{side}_fin_extension_above_m': 1.1}
    with pytest.raises(ValueError, match='nenulovou hloubku'):
        RectangularWindowShading(**raw, **extension)
    raw.update({f'{side}_fin_depth_m': .75, f'{side}_fin_gap_m': .25})
    flush = RectangularWindowShading(**raw)
    raised = RectangularWindowShading(**raw, **extension)
    # At 45° altitude and incidence the side strip is 0.5 m wide.
    # The flush fin loses the top triangle/trapezoid of vertical projection.
    expected_flush = 1. - (1. - .25*math.sqrt(2.))/4.
    assert next(rectangular_window_sunlit_fraction(flush, 180., [45.], [azimuth])) == pytest.approx(expected_flush)
    assert next(rectangular_window_sunlit_fraction(raised, 180., [45.], [azimuth])) == pytest.approx(.75)


def test_sector_overhang_and_obstacles_match_epb_center_hourly_shadow():
    import hashlib
    from pathlib import Path
    import openpyxl
    from backend.penb_solar_weather import RectangularWindowShading, rectangular_window_sunlit_fraction

    source = (Path(__file__).resolve().parents[1] /
        'artifacts/penb-solar-2026-10-27/component001/c5-source-research001/'
        'Demo_ISO_52016-1 _ShadObstCalc_2022-03-01.xlsm')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    assert digest == 'fc44deb6e64b37757a6c2dd6b0581bf9eed4741625478c40d88d8e5cc36cb3af'
    workbook = openpyxl.load_workbook(source, read_only=True, data_only=True)
    try:
        calculation = workbook['Method_calculation']
        orientation, base, height, width = [calculation[f'B{row}'].value for row in range(20, 24)]
        input_rows = list(workbook['Method_input'].iter_rows(min_row=59, max_row=82,
            min_col=4, max_col=13, values_only=True))
        def sectors(distance_column):
            skyline = sorted([dict(upper_azimuth_deg=row[0] % 360 or 360,
                obstacle_height_m=row[distance_column+1], horizontal_distance_m=row[distance_column] or 1e-12)
                for row in input_rows], key=lambda row: row['upper_azimuth_deg'])
            return DistantShading(method='iso52010_distant_method1', source_basis=BASIS,
                surface_base_height_m=base, surface_vertical_height_m=height, skyline=skyline)
        spec = RectangularWindowShading(source_basis=BASIS, width_m=width, height_m=height,
            sector_overhang=sectors(8))
        rows = [(row[0], row[1] % 360, 1.-row[19]/height, row[24])
                for row in calculation.iter_rows(min_row=31, max_row=9534, min_col=12,
                                                 max_col=36, values_only=True)
                if row[0] is not None and row[0] > 0 and abs(row[1]-orientation) < 90.]
        altitude, azimuth, expected, expected_combined = zip(*rows)
        assert len(expected) > 1000 and any(0 < factor < 1 for factor in expected)
        actual = list(rectangular_window_sunlit_fraction(spec, orientation, altitude, azimuth))
        assert actual == pytest.approx(expected, abs=1e-10)
        combined = spec.model_copy(update={'additional_distant_obstacles': [sectors(i) for i in (2, 4, 6)]})
        actual_combined = list(rectangular_window_sunlit_fraction(combined, orientation, altitude, azimuth))
        assert actual_combined == pytest.approx(expected_combined, abs=1e-10)
        from backend.penb_solar_shading import ObstacleCoefficient, annex_f_weighted_factor, monthly_irradiance_ratios
        output_rows = list(workbook['Method_output'].iter_rows(min_row=21, max_row=9524,
            min_col=3, max_col=7, values_only=True))
        assert len(output_rows) == 9504
        direct_factors, total, diffuse, expected_flux, expected_ratio = zip(*output_rows)
        coefficient = ObstacleCoefficient(direct_factors, 'direct_component', 'EPB Center workbook',
                                          'beam_and_circumsolar')
        weighted = annex_f_weighted_factor([t-d for t, d in zip(total, diffuse)], diffuse, coefficient)
        assert weighted['incident'].total_w_m2 == pytest.approx(expected_flux, abs=1e-10)
        assert weighted['coefficient'].values == pytest.approx(expected_ratio, abs=1e-10)
        saved_months = list(workbook['Monthly_output'].iter_rows(min_row=15, max_row=27,
            min_col=3, max_col=9, values_only=True))
        monthly = monthly_irradiance_ratios(total, weighted['incident'].total_w_m2,
                                            [row[0] for row in saved_months])
        for calculated, (_, _, _, before, _, after, ratio) in zip(monthly, saved_months, strict=True):
            assert calculated == pytest.approx(dict(unshaded_kwh_m2=before, shaded_kwh_m2=after,
                                                     total_irradiation_ratio=ratio), abs=1e-10)
    finally:
        workbook.close()


def test_source_opening_shading_enters_actual_and_reference_without_shading_sibling_surfaces():
    doc=demo_document('element-shading');cfg=candidate(doc)
    audit,_=preflight(doc,cfg);o=next(o for o in audit['audit']['openings'] if o['assigned_construction']=='window')
    unshaded=compile_project(doc,cfg)
    spec=DistantShading.model_validate(dict(method='iso52010_distant_method1',source_basis=BASIS,
        surface_base_height_m=0,surface_vertical_height_m=2,
        skyline=[dict(upper_azimuth_deg=360,obstacle_height_m=100,horizontal_distance_m=1)]))
    cfg.element_shading={o['source_opening']:spec}
    compiled=compile_project(doc,cfg);actual=compiled['actual'];ref,_=reference(compiled,cfg)
    e=next(e for e in compiled['envelope'] if o['source_opening'] in e['source_ids'])
    z=next(z for z in actual.zones if z.id==e['zone_id']);s=next(s for s in z.surfaces if s.id==e['id'])
    assert '__sky_' in s.solar_plane
    zero=next(e for e in unshaded['envelope'] if o['source_opening'] in e['source_ids'])
    uz=next(z for z in unshaded['actual'].zones if z.id==zero['zone_id']);us=next(s for s in uz.surfaces if s.id==zero['id'])
    before=[h.irradiation_w_m2[us.solar_plane] for h in uz.hours]
    after=[h.irradiation_w_m2[s.solar_plane] for h in z.hours]
    assert sum(after)<sum(before)
    rz=next(v for v in ref.zones if v.id==z.id)
    assert [h.irradiation_w_m2[s.solar_plane] for h in rz.hours]==after
    assert compiled['solar']['element_shading_audit']['assignment_complete']
    for zid in cfg.zones:
        a=next(v for v in actual.zones if v.id==zid);b=next(v for v in unshaded['actual'].zones if v.id==zid)
        for wall in [v for v in a.surfaces if v.kind=='opaque' and v.boundary=='outdoors']:
            old=next(v for v in b.surfaces if v.id==wall.id)
            assert [h.irradiation_w_m2[wall.solar_plane] for h in a.hours]==[h.irradiation_w_m2[old.solar_plane] for h in b.hours]
    cfg.element_shading={'unknown':spec}
    with pytest.raises(ValueError,match='neznámou'):compile_project(doc,cfg)
    cfg.element_shading={o['source_opening']:spec};cfg.solar_transposition='noaa_isotropic_research'
    with pytest.raises(ValueError,match='složkovou'):compile_project(doc,cfg)


def test_explicit_detailed_skyline_applies_no_additional_aggregate_factor():
    from math import fsum
    from lxml import etree
    from backend import epb_building, penb_exchange, penb_reference_calculation
    from backend.penb_hourly import MONTH_HOURS
    from backend.penb_solar_acceptance import SolarEvidence

    doc=demo_document('explicit-detailed-skyline')
    cfg=candidate(doc)
    cfg.reference_blind_control='legacy_uncontrolled'
    cfg.fixed_shading_factor=.75
    audit,_=preflight(doc,cfg)
    openings=[row['source_opening'] for row in audit['audit']['openings']
        if row['assigned_construction']=='window']
    assert openings
    cfg.solar_evidence=SolarEvidence(method='iso52016_detailed',
        fixed_shading_factor=dict(value=.75,source_basis=BASIS),opaque_absorptance_by_construction={})
    with pytest.raises(ValueError,match='každou venkovní prosklenou výplň'):
        compile_project(doc,cfg)
    ns={'g':penb_exchange.NS}
    xml=etree.fromstring(audit['xml'].encode())
    elevations={}
    for opening in xml.findall('g:Campus/g:Surface/g:Opening',ns):
        values=[float(point.findall('g:Coordinate',ns)[2].text)
            for point in opening.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint',ns)]
        elevations[opening.findtext('g:Name',namespaces=ns)]=(min(values),max(values)-min(values))
    cfg.element_shading={ident:DistantShading(method='iso52010_distant_method1',source_basis=BASIS,
        gbxml_to_skyline_datum_offset_m=10.,
        surface_base_height_m=elevations[ident][0]+10.,surface_vertical_height_m=elevations[ident][1],
        skyline=[dict(upper_azimuth_deg=360,obstacle_height_m=height,horizontal_distance_m=1)])
        for ident,height in zip(openings,[110]+[10]*(len(openings)-1))}
    first=openings[0]
    good=cfg.element_shading[first]
    for field,value,reason in (
        ('gbxml_to_skyline_datum_offset_m',None,'společnou výškovou nulu'),
        ('surface_base_height_m',good.surface_base_height_m+.1,'Spodní hrana'),
        ('surface_vertical_height_m',good.surface_vertical_height_m+.1,'Svislá výška'),
    ):
        cfg.element_shading[first]=good.model_copy(update={field:value})
        with pytest.raises(ValueError,match=reason):
            compile_project(doc,cfg)
    cfg.element_shading[first]=good
    detailed=compile_project(doc,cfg)
    shifted=cfg.model_copy(update={'element_shading':{
        ident:spec.model_copy(update={
            'gbxml_to_skyline_datum_offset_m':30.,
            'surface_base_height_m':spec.surface_base_height_m+20.,
            'skyline':[sector.model_copy(update={'obstacle_height_m':sector.obstacle_height_m+20.})
                for sector in spec.skyline],
        }) for ident,spec in cfg.element_shading.items()}})
    shifted_case=compile_project(doc,shifted)
    detailed_planes=detailed['solar']['element_shading_audit']['planes']
    shifted_planes=shifted_case['solar']['element_shading_audit']['planes']
    from backend.penb_project_adapter import digest
    checked=0
    for before,after in zip(detailed_planes,shifted_planes,strict=True):
        assert before['source_ids']==after['source_ids']
        assert before['plane_geometry']==detailed['plane_definitions'][before['plane']]
        assert len(before['monthly_irradiation'])==12
        for zone,shifted_zone in zip(detailed['actual'].zones,shifted_case['actual'].zones,strict=True):
            if before['plane'] not in zone.hours[0].irradiation_w_m2:
                continue
            checked+=1
            hourly=[hour.irradiation_w_m2[before['plane']] for hour in zone.hours[-8760:]]
            assert digest(hourly)==before['hourly_irradiance_sha256']['shaded']
            corrupted=hourly.copy()
            high=max(range(len(hourly)),key=hourly.__getitem__)
            low=min(range(len(hourly)),key=hourly.__getitem__)
            assert hourly[high]>1. and high!=low
            corrupted[high]-=1.
            corrupted[low]+=1.
            assert fsum(corrupted)==pytest.approx(fsum(hourly),abs=1e-8)
            assert digest(corrupted)!=before['hourly_irradiance_sha256']['shaded']
            assert [hour.irradiation_w_m2[before['plane']] for hour in zone.hours]==pytest.approx(
                [hour.irradiation_w_m2[after['plane']] for hour in shifted_zone.hours],abs=1e-10)
    assert checked
    detailed_ref,_=reference(detailed,cfg)
    legacy_cfg=cfg.model_copy(update={'solar_evidence':None})
    legacy=compile_project(doc,legacy_cfg)
    legacy_ref,_=reference(legacy,legacy_cfg)

    for current,old in ((detailed['actual'],legacy['actual']),(detailed_ref,legacy_ref)):
        for zone,old_zone in zip(current.zones,old.zones,strict=True):
            for opening,old_opening in zip(zone.surfaces,old_zone.surfaces,strict=True):
                if opening.window_solar_transmittance==0:
                    continue
                assert opening.id==old_opening.id
                assert '__sky_' in opening.solar_plane
                assert opening.window_solar_transmittance*.75==pytest.approx(old_opening.window_solar_transmittance)
                assert [hour.irradiation_w_m2[opening.solar_plane] for hour in zone.hours]==[
                    hour.irradiation_w_m2[old_opening.solar_plane] for hour in old_zone.hours]

    doc.settings.north=13.
    cfg.orientation_bin_deg=15
    rotated=compile_project(doc,cfg)
    rotated_ref,_=reference(rotated,cfg)
    for current in (rotated['actual'],rotated_ref):
        for zone in current.zones:
            for opening in zone.surfaces:
                if opening.window_solar_transmittance==0:
                    continue
                plane=rotated['plane_definitions'][opening.solar_plane]
                assert plane['azimuth_deg']%90==pytest.approx(13.)
                assert plane['tilt_deg']==pytest.approx(90.)

    cfg.reference_blind_control='iso52016_manual'
    cfg.requirement_reference_regime='nzeb_2022'
    cfg.constructions['wall'].absorptance=.6
    annual=compile_project(doc,cfg)
    references=penb_reference_calculation.build_references(annual,cfg,requirement_regime='nzeb_2022',
        requirement_applicable=True,selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    cases=[annual['actual'],references['classification']['case'],references['requirement']['case']]
    from backend.penb_detailed_shading_binding import validate,validate_results
    roles=('actual','reference','reference_requirement')
    validate(cfg,annual,list(zip(roles,cases,strict=True)))
    altered=copy.deepcopy(cases[1])
    shaded_plane=annual['solar']['element_shading_audit']['planes'][0]['plane']
    zone=next(zone for zone in altered.zones if shaded_plane in zone.hours[744].irradiation_w_m2)
    hours=zone.hours[744:]
    high=max(hours,key=lambda hour:hour.irradiation_w_m2[shaded_plane])
    low=min(hours,key=lambda hour:hour.irradiation_w_m2[shaded_plane])
    high.irradiation_w_m2[shaded_plane]-=1.
    low.irradiation_w_m2[shaded_plane]+=1.
    with pytest.raises(ValueError,match='Hodinové ozáření neodpovídá auditu'):
        validate(cfg,annual,[('reference',altered)])
    calculated={}
    for case_index,case in enumerate(cases):
        result=epb_building.calculate(case,include_hourly=True)
        calculated[roles[case_index]]=dict(physical_input=case,thermal=result)
        assert result['hours_calculated']==8760
        annual_gain=0.
        controlled_windows=0
        for zone in case.zones:
            windows=[surface for surface in zone.surfaces if surface.window_solar_transmittance>0]
            for window in windows:
                base,suffix=window.solar_plane.removesuffix('__reference_manual_blind'), '__reference_manual_blind'
                if not window.solar_plane.endswith(suffix):
                    continue
                controlled_windows+=1
                factor=1.
                for hour in zone.hours:
                    incident=hour.irradiation_w_m2[base]
                    if incident>300.:
                        factor=.2
                    elif incident<200.:
                        factor=1.
                    assert hour.irradiation_w_m2[window.solar_plane]==pytest.approx(incident*factor,abs=1e-10)
            hourly=[fsum(surface.area_m2*surface.window_solar_transmittance*
                hour.irradiation_w_m2[surface.solar_plane] for surface in windows)/1000.
                for hour in zone.hours[-8760:]]
            annual_gain+=fsum(hourly)
            start=0
            for count,month in zip(MONTH_HOURS,result['monthly_zone_balance']['zones'][zone.id],strict=True):
                end=start+count
                assert month['solar_gains_kwh']==pytest.approx(fsum(hourly[start:end]),abs=1e-8)
                for mode in ('heating','cooling','free'):
                    gains=[]
                    for i in range(start,end):
                        power=result['hourly'][i]['zones'][zone.id]['power_w']
                        current='heating' if power>1e-7 else 'cooling' if power< -1e-7 else 'free'
                        if current==mode:
                            gains.append(hourly[i])
                    assert month['modes'][mode]['solar_gains_kwh']==pytest.approx(fsum(gains),abs=1e-8)
                start=end
        assert annual_gain>0
        assert (controlled_windows>0)==(case_index>0)
        assert result['annual_balance']['transmitted_solar_kwh']==pytest.approx(annual_gain,abs=1e-8)
    planned=list(zip(roles,cases,strict=True))
    validate_results(cfg,annual,calculated,planned)
    receipt=annual['solar']['detailed_shading_result_binding']
    assert set(receipt['observations_by_role'])==set(roles)
    assert not receipt['normative_acceptance']
    assert receipt['observations_by_role']['actual']['exterior_absorbed_solar_kwh']>0.
    physical=copy.deepcopy(cases[1])
    opening=next(surface for zone in physical.zones for surface in zone.surfaces
        if surface.window_solar_transmittance>0.)
    opening.window_solar_transmittance*=.9
    altered_result=dict(calculated['reference'],physical_input=physical)
    with pytest.raises(ValueError,match='změnil solární parametry plochy'):
        validate_results(cfg,annual,dict(calculated,reference=altered_result),planned)
    surface_rows=calculated['actual']['thermal']['boundary_flow_audit']['surfaces']
    positive=[row for row in surface_rows if row['absorbed_solar_kwh']>1.]
    assert len(positive)>=2
    positive[0]['absorbed_solar_kwh']+=1.
    positive[1]['absorbed_solar_kwh']-=1.
    with pytest.raises(ValueError,match='Vnější absorpce plochy'):
        validate_results(cfg,annual,calculated,planned)
    positive[0]['absorbed_solar_kwh']-=1.
    positive[1]['absorbed_solar_kwh']+=1.
    monthly=next(iter(calculated['reference']['thermal']['monthly_zone_balance']['zones'].values()))
    monthly[0]['solar_gains_kwh']+=1.
    monthly[1]['solar_gains_kwh']-=1.
    with pytest.raises(ValueError,match='Měsíční solární zisky'):
        validate_results(cfg,annual,calculated,planned)


def test_detailed_oblique_aperture_preserves_angle_through_reference_compilation(monkeypatch):
    import hashlib
    import math
    import numpy as np
    from lxml import etree
    from backend import penb_exchange, penb_project_adapter, penb_reference_calculation
    from backend.penb_solar_acceptance import SolarEvidence

    doc=demo_document('oblique-source-aperture')
    cfg=candidate(doc)
    cfg.orientation_bin_deg=15
    cfg.reference_blind_control='legacy_uncontrolled'
    exchange,rooms=preflight(doc,cfg)
    ns={'g':penb_exchange.NS}
    xml=etree.fromstring(exchange['xml'].encode())
    openings=xml.findall('g:Campus/g:Surface/g:Opening',ns)
    selected=openings[0]
    coordinates=selected.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint',ns)
    points=np.asarray([[float(c.text) for c in point.findall('g:Coordinate',ns)] for point in coordinates])
    host_points=np.asarray([[float(c.text) for c in point.findall('g:Coordinate',ns)] for point in
        selected.getparent().findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint',ns)])
    normal=np.cross(host_points[1]-host_points[0],host_points[2]-host_points[0])
    normal/=np.linalg.norm(normal)
    axis=np.cross(normal,[0.,0.,1.])
    axis/=np.linalg.norm(axis)
    angle=math.radians(57.)
    # Rotate the complete source shell rigidly so that the aperture remains
    # coplanar with its actual host and retains its true three-dimensional area.
    for point in xml.findall('.//g:CartesianPoint',ns):
        fields=point.findall('g:Coordinate',ns)
        v=np.asarray([float(c.text) for c in fields])
        rotated=v*math.cos(angle)+np.cross(axis,v)*math.sin(angle)+axis*np.dot(axis,v)*(1-math.cos(angle))
        for field,value in zip(fields,rotated,strict=True):
            field.text=str(float(value))
    serialized=etree.tostring(xml,encoding='utf-8')
    exchange=dict(exchange,xml=serialized.decode(),audit=dict(exchange['audit'],
        xml_sha256=hashlib.sha256(serialized).hexdigest()))
    monkeypatch.setattr(penb_project_adapter,'preflight',lambda *_:(exchange,rooms))
    cfg.solar_evidence=SolarEvidence(method='iso52016_detailed',
        fixed_shading_factor=dict(value=.75,source_basis=BASIS),opaque_absorptance_by_construction={})
    for opening in openings:
        heights=[float(point.findall('g:Coordinate',ns)[2].text)
            for point in opening.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint',ns)]
        ident=opening.findtext('g:Name',namespaces=ns)
        cfg.element_shading[ident]=DistantShading(method='iso52010_distant_method1',source_basis=BASIS,
            gbxml_to_skyline_datum_offset_m=100.,surface_base_height_m=min(heights)+100.,
            surface_vertical_height_m=max(heights)-min(heights),
            skyline=[dict(upper_azimuth_deg=360,obstacle_height_m=100.,horizontal_distance_m=5.)])
    compiled=compile_project(doc,cfg)
    references=penb_reference_calculation.build_references(compiled,cfg,requirement_regime='nzeb_2022',
        requirement_applicable=True,selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    ident=selected.findtext('g:Name',namespaces=ns)
    entry=next(e for e in compiled['envelope'] if ident in e['source_ids'])
    for case in (compiled['actual'],references['classification']['case'],references['requirement']['case']):
        zone=next(z for z in case.zones if z.id==entry['zone_id'])
        surface=next(s for s in zone.surfaces if s.id==entry['id'])
        tilt=compiled['plane_definitions'][surface.solar_plane]['tilt_deg']
        assert tilt==pytest.approx(33.)
        assert surface.area_m2==pytest.approx(np.linalg.norm(np.cross(
            points[1]-points[0],points[-1]-points[0])))
        assert sum(hour.irradiation_w_m2[surface.solar_plane] for hour in zone.hours[-8760:])>0


def test_hourly_near_shading_is_window_local_and_replaces_legacy_obstacle_factor():
    from backend import penb_climate, penb_exchange, penb_solar
    from backend.penb_monthly_project import rectangular_window_dimensions
    from backend.penb_solar_weather import RectangularWindowShading, rectangular_window_sunlit_fraction

    doc = demo_document('hourly-near-shade')
    cfg = candidate(doc)
    cfg.reference_blind_control = 'legacy_uncontrolled'
    exchange, _ = preflight(doc, cfg)
    opening = next(row for row in exchange['audit']['openings'] if row['kind'] == 'Window')
    window_id = opening['source_opening']
    width, height = rectangular_window_dimensions(penb_exchange.geometry_exchange(doc), window_id)
    unshaded = compile_project(doc, cfg)
    cfg.element_near_shading = {window_id: RectangularWindowShading(
        source_basis=BASIS, width_m=width, height_m=height, overhang_depth_m=.8)}
    compiled = compile_project(doc, cfg)
    def find_window(case):
        element = next(row for row in case['envelope'] if window_id in row['source_ids'])
        zone = next(row for row in case['actual'].zones if row.id == element['zone_id'])
        surface = next(row for row in zone.surfaces if row.id == element['id'])
        return zone, surface

    old_zone, old_window = find_window(unshaded)
    zone, window = find_window(compiled)
    assert window.window_solar_transmittance*cfg.fixed_shading_factor == pytest.approx(old_window.window_solar_transmittance)
    before = sum(row.irradiation_w_m2[old_window.solar_plane] for row in old_zone.hours)
    after = sum(row.irradiation_w_m2[window.solar_plane] for row in zone.hours)
    assert after < before
    shading = compiled['solar']['element_shading_audit']
    assert shading['near_method'].startswith('ISO52016 Annex F.1')
    monthly = next(row for row in shading['planes'] if row['plane'] == window.solar_plane)['monthly_irradiation']
    assert len(monthly) == 12
    assert sum(row['shaded_kwh_m2'] for row in monthly) == pytest.approx(
        sum(row.irradiation_w_m2[window.solar_plane] for row in zone.hours[744:])/1000.)
    orientation = compiled['plane_definitions'][window.solar_plane]
    solar = penb_solar.mpo_perez(penb_climate.hourly(), {'opening': orientation})
    components = solar['plane_components']['opening']
    factors = rectangular_window_sunlit_fraction(cfg.element_near_shading[window_id],
        orientation['azimuth_deg'], solar['geometry']['altitude_deg'], solar['geometry']['azimuth_north_clockwise_deg'])
    expected = [factor*beam+diffuse for factor, beam, diffuse in zip(
        factors, components['direct_and_circumsolar_w_m2'], components['diffuse_w_m2'], strict=True)]
    assert [row.irradiation_w_m2[window.solar_plane] for row in zone.hours[744:]] == pytest.approx(expected, abs=1e-10)
    ref, _ = reference(compiled, cfg)
    reference_zone = next(row for row in ref.zones if row.id == zone.id)
    assert sum(row.irradiation_w_m2[window.solar_plane] for row in reference_zone.hours) == after
    assert next(row for row in compiled['reference_glazing_optics_audit']
                if row['surface_id'] == window.id)['fixed_shading_factor'] == 1.


def test_reference_manual_blind_uses_irradiance_after_geometric_shading():
    from backend import penb_exchange
    from backend.penb_monthly_project import rectangular_window_dimensions
    from backend.penb_solar_weather import RectangularWindowShading

    doc = demo_document('reference-near-shade')
    cfg = candidate(doc)
    cfg.reference_blind_control = 'iso52016_manual'
    original = compile_project(doc, cfg)
    reference(original, cfg)
    blind = original['reference_shading_audit'][0]
    element = next(row for row in original['envelope'] if row['id'] == blind['surface_id'])
    window_id = element['source_ids'][0]
    width, height = rectangular_window_dimensions(penb_exchange.geometry_exchange(doc), window_id)
    cfg.element_near_shading = {window_id: RectangularWindowShading(
        source_basis=BASIS, width_m=width, height_m=height, overhang_depth_m=.4)}
    compiled = compile_project(doc, cfg)
    element = next(row for row in compiled['envelope'] if window_id in row['source_ids'])
    actual_zone = next(zone for zone in compiled['actual'].zones if zone.id == element['zone_id'])
    actual_window = next(surface for surface in actual_zone.surfaces if surface.id == element['id'])
    ref, _ = reference(compiled, cfg)
    ref_zone = next(zone for zone in ref.zones if zone.id == actual_zone.id)
    ref_window = next(surface for surface in ref_zone.surfaces if surface.id == actual_window.id)
    assert ref_window.solar_plane != actual_window.solar_plane
    closed = False
    closed_hours = 0
    for index, (actual_hour, ref_hour) in enumerate(zip(actual_zone.hours, ref_zone.hours, strict=True)):
        irradiance = actual_hour.irradiation_w_m2[actual_window.solar_plane]
        if irradiance > 300.:
            closed = True
        elif irradiance < 200.:
            closed = False
        closed_hours += index >= 744 and closed
        assert ref_hour.irradiation_w_m2[ref_window.solar_plane] == pytest.approx(
            irradiance * (.2 if closed else 1.))
    assert 0 < closed_hours < 8760
    audit = next(row for row in compiled['reference_shading_audit'] if row['surface_id'] == ref_window.id)
    assert audit['closed_hours'] == closed_hours
    assert audit['control_irradiance'] == 'after_fixed_obstacles_before_active_blind'
    assert not audit['glass_transmittance_contains_fixed_factor']
