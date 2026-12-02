"""Closed project geometry -> explicit working EPB input, never normative approval."""
from collections import defaultdict
import hashlib
import json
import math
import numpy as np
from lxml import etree
from . import penb_profiles,penb_solar,penb_climate,penb_exchange,epb_building,penb_surface_assignments,epb_ground,penb_ground_basement,penb_glazing_inclination

from .geometry import thermal_rooms,room_volume,area
from . import penb_lighting,penb_internal_gains,penb_air_properties,penb_supply_air,penb_passive_heat_recovery
from . import penb_reference_mass_inventory,penb_ground_property_package


def digest(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def basis(title,sha,locator):return dict(title=title,edition='working / 2026-10-18',sha256=sha,locator=locator)


def candidate(doc):
    """Compatibility name: only a complete evidence-bound configuration is usable."""
    from .penb_workflow import configuration
    return configuration(doc)


def preflight(doc,config):
    # Pydantic defaults and direct in-process edits may hold int-valued
    # coordinates while the same saved JSON reloads them as float. Compile
    # the validated storage representation on both paths: source IDs and
    # geometry hashes must not depend on whether SQLite was read first.
    doc=type(doc).model_validate_json(doc.model_dump_json())
    from .source_data import require_ready
    require_ready(doc)
    result=penb_exchange.geometry_exchange(doc)
    if not result['xml']:
        if any('agregované bloky' in e for e in result['audit'].get('errors',[])):
            raise ValueError('Výpočet této budovy nešlo spustit, protože agregované bloky nemají ověřené tepelné hranice a převod nepodporuje jejich částečné výškové napojení.')
        raise ValueError('Model nelze převést do uzavřené tepelné soustavy: '+'; '.join(result['audit'].get('errors',[])))
    result['audit']=penb_surface_assignments.resolve(result['audit'],config)
    if config.adiabatic_surface_boundaries:
        surfaces={f['source_surface']:f for f in result['audit']['surfaces']}
        if set(config.adiabatic_surface_boundaries)-surfaces.keys():
            raise ValueError('Adiabatická hranice odkazuje na neexistující zdrojovou plochu.')
        for ident,source in config.adiabatic_surface_boundaries.items():
            face=surfaces[ident]
            if (face['boundary']!='Outdoors' or len(face['space_ids'])!=1
                    or face['opening_area_m2']>1e-9 or face['construction']!='wall'):
                raise ValueError('Pracovní adiabatický řez vyžaduje původní venkovní neprůsvitnou stěnu bez otvorů.')
            face.update(boundary='Adiabatic',original_boundary='Outdoors',
                working_boundary_basis=source.model_dump(mode='json'))
        result['audit']['working_adiabatic_boundary_assumptions']={
            key:value.model_dump(mode='json') for key,value in config.adiabatic_surface_boundaries.items()}
    from . import penb_product_application
    product_application=penb_product_application.bind(doc,result['audit'],config)
    if product_application is not None:result['audit']['product_application']=product_application
    if result['audit'].get('source_cell_internal_mass',(doc.zoning or {}).get('internal_mass')) and 'internal' not in config.constructions:raise ValueError('Chybí typ vnitřní akumulační hmoty internal.')
    rooms={r.id:r for r in thermal_rooms(doc)}
    if set(config.zones)!=set(rooms):raise ValueError('Přiřazení typického užívání musí přesně pokrýt všechny zóny modelu.')
    from . import penb_daylight_project
    daylight=penb_daylight_project.validate_bindings(doc,config)
    if daylight is not None:result['audit']['native_daylight_preparation']=daylight
    from . import penb_lighting_regions
    regions=penb_lighting_regions.validate(doc,config)
    if regions is not None:result['audit']['lighting_control_regions']=regions
    return result,rooms


def reference_service_flows(services):
    replacements = {}
    for zone_id, zone in services['zones'].items():
        flow = zone.get('reference_outdoor_flow_m3_h')
        if flow is not None:
            replacements[zone_id] = dict(zone, outdoor_flow_m3_h=flow, mechanical_flow_m3_h=flow)
    actual_only = ('shared_ahu_residential_heating', 'alternating_heat_pump_handoff', 'simultaneous_heat_pump_handoff')
    if not replacements and all(key not in services for key in actual_only):
        return services
    projected = dict(services, zones={**services['zones'], **replacements})
    for key in actual_only:
        projected.pop(key, None)
    return projected


def compile_project(doc,config):
    doc=type(doc).model_validate_json(doc.model_dump_json())
    config=type(config).model_validate_json(config.model_dump_json())
    exchange,rooms=preflight(doc,config);audit=exchange['audit']
    from . import penb_curtain_wall, penb_projected_skylight
    projected_skylights=penb_projected_skylight.bind(doc,config.projected_skylights,audit)
    if config.curtain_walls and (config.reference_selection_policy!='source_checked_geometry' or config.envelope_design is None):
        raise ValueError('Lehký obvodový plášť vyžaduje ověřený výběr reference a doložené návrhové teploty.')
    curtain_parts,curtain_glass,curtain_sections=penb_curtain_wall.bind(doc,config.curtain_walls,audit,
        config.envelope_design.source_basis,config.constructions) if config.curtain_walls else ({},{},{})
    if curtain_glass and config.reference_glazing_optics is None:
        raise ValueError('Doložené čisté plochy skla LOP vyžadují výslovný referenční základ g a úhlové korekce.')
    if curtain_parts.keys() & projected_skylights.keys():
        raise ValueError('Tentýž otvor se nesmí započítat v LOP i jako samostatný projekční světlík.')
    if projected_skylights and config.reference_selection_policy!='source_checked_geometry':
        raise ValueError('Projekční světlík vyžaduje výběr referenční konstrukce podle ověřené geometrie.')
    if projected_skylights and config.detailed_thermal_bridges is not None:
        from .penb_measures_proposals import _original_sources
        from .penb_thermal_bridge_inventory import DeclaredLinear, DeclaredPoint

        parents = {row['source_opening']:row['parent_surface'] for row in audit['openings']
                   if row['source_opening'] in projected_skylights}
        for detail in config.detailed_thermal_bridges.details:
            surfaces = set(detail.source_surface_ids)
            aperture_ids = surfaces & parents.keys()
            if not aperture_ids:
                continue
            evidence = detail.projected_skylight_external_junction_basis
            if (evidence is None or not isinstance(detail.source, (DeclaredLinear, DeclaredPoint))
                    or len(aperture_ids) != 1 or not {parents[key] for key in aperture_ids} <= surfaces):
                raise ValueError('Tepelný most u projekčního světlíku potřebuje doložený zbytkový ψ/χ, '
                                 'konkrétní průmět a jeho střechu a doklad o vyloučení obruby zahrnuté v U sestavy.')
            _original_sources(doc, evidence.sha256)
    root=etree.fromstring(exchange['xml'].encode()); ns={'g':penb_exchange.NS}
    xml_faces={el.find('g:Name',ns).text:el for el in root.findall('g:Campus/g:Surface',ns)}
    # A physical shell polygon can contain several analytical subareas (slope contact,
    # split inter-storey interface). Each subarea inherits its own source-plane normal.
    xml_faces.update({f['source_surface']:xml_faces[f['orientation_source']] for f in audit['surfaces'] if 'orientation_source' in f})
    geometry_basis=basis('RE:BUILD actual closed analytical geometry',audit['xml_sha256'],'gbXML closed shell, net areas and reciprocal surface map; project revision '+str(doc.revision))
    # A newly optional absent altitude must preserve even existing source
    # hashes in compiled legacy cases, not merely the physical coefficients.
    config_basis=config.model_dump(mode='json',exclude={'air_properties'} if config.air_properties is None else None)
    working_basis=basis('Explicit project working construction assumptions',digest(config_basis),'configuration.constructions and source_notes; not a verified normative declaration')
    air_properties=penb_air_properties.calculate(config.air_properties)
    air_capacity=air_properties['air_capacity_wh_m3k']
    bin_deg=config.orientation_bin_deg;north=audit['model_north_deg']
    def unit_normal(points):
        p=np.array(points,dtype=float);v=np.zeros(3)
        for a,b in zip(p,np.roll(p,-1,axis=0)):v+=np.cross(a,b)/2
        if np.linalg.norm(v)<1e-12:raise ValueError('Nulová plocha při převodu modelu.')
        return v/np.linalg.norm(v)
    def orientation(points):
        v=unit_normal(points)
        az=(math.degrees(math.atan2(v[0],v[1]))+north)%360
        tilt=math.degrees(math.acos(np.clip(v[2],-1,1)))
        return (round(az/bin_deg)*bin_deg%360,round(tilt/bin_deg)*bin_deg,tilt,az)
    def points(el):
        return [[float(c.text) for c in p.findall('g:Coordinate',ns)] for p in el.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint',ns)]
    for section in curtain_sections.values():
        polygons=[np.asarray(points(xml_faces[source])) for source in section['host_surface_ids']]
        normal=unit_normal(polygons[0]);offset=polygons[0][0]@normal
        if any(np.linalg.norm(unit_normal(polygon)-normal)>1e-6 or np.max(abs(polygon@normal-offset))>1e-5
                for polygon in polygons):
            raise ValueError(f"{section['id']}: hostitelé jednoho výseku LOP musejí mít stejnou orientovanou rovinu.")
    from . import penb_facet_shadows, penb_solar_weather
    valid_sources={f['source_surface'] for f in audit['surfaces']}|{o['source_opening'] for o in audit['openings']}
    if set(config.element_shading)-valid_sources:raise ValueError('Stínění odkazuje na neznámou nebo zastaralou plochu či otvor.')
    near = config.element_near_shading
    if (config.solar_evidence is not None and config.solar_evidence.method=='cz264_annex5_c5_simplified'
            and (config.element_shading or near)):
        raise ValueError('Souhrnný součinitel C.5(a) nelze kombinovat s geometrickým stíněním.')
    detailed_obstacles = config.solar_evidence is not None and config.solar_evidence.method == 'iso52016_detailed'
    polygon_shading = {source: geometry for wall in (config.curtain_walls or {}).values()
                       for source, geometry in wall.net_glass_shadow_geometry.items()}
    if polygon_shading and not detailed_obstacles:
        raise ValueError('Polygonové stínění LOP vyžaduje podrobnou metodu C.5(b).')
    detailed_skylight_pieces = {piece for piece, (_, declaration, _) in projected_skylights.items()
        if declaration.optics is not None and declaration.optics.method == penb_projected_skylight.DETAILED_OBSTACLES}
    if detailed_skylight_pieces and not detailed_obstacles:
        raise ValueError('Podrobné stínění rovin světlíku vyžaduje pro budovu metodu C.5(b).')
    openings = {o['source_opening']: o for o in audit['openings']
        if o['kind'] == 'Window' or o['source_opening'] in curtain_glass}
    if near.keys()-openings.keys():
        raise ValueError('Blízké stínění odkazuje na neznámé okno.')
    if near and config.solar_evidence is not None and config.solar_evidence.method != 'iso52016_detailed':
        raise ValueError('Blízké geometrické stínění nelze kombinovat se souhrnnou volbou stínění.')
    net_glass_rectangles = {source: rectangle for wall in (config.curtain_walls or {}).values()
        for source, rectangle in wall.net_glass_rectangles.items()}
    xml_openings = {el.findtext('g:Name', namespaces=ns): el
                    for el in root.findall('g:Campus/g:Surface/g:Opening', ns)} if near or detailed_obstacles or net_glass_rectangles else {}
    glass_apertures = {}
    for source, rectangle in net_glass_rectangles.items():
        vertices = points(xml_openings[source])
        width, height = penb_solar_weather.rectangular_window_dimensions(vertices)
        glass_apertures[source] = rectangle.aperture(width, height, min(p[2] for p in vertices), curtain_glass[source])
    verified_glass_obstacle_sources = set()
    angle = math.radians(north)
    to_north = np.array([[math.cos(angle), -math.sin(angle), 0.],
                         [math.sin(angle), math.cos(angle), 0.], [0., 0., 1.]])
    shade_specs={};shade_bindings=[];near_planes=set()
    def outside_key(owner,boundary,material,az,tilt,source,parent=None):
        spec=config.element_shading.get(source,config.element_shading.get(parent))
        key=(owner,boundary,material,az,tilt)
        local = near.get(source)
        polygon = polygon_shading.get(source)
        if polygon is not None:
            if boundary != 'Outdoors' or spec is not None or local is not None:
                raise ValueError('Polygonové stínění LOP patří venkovní výplni a nahrazuje její ostatní pevné stínění.')
            penb_facet_shadows.check_glass_aperture(polygon, np.asarray(points(xml_openings[source])) @ to_north)
            signature = digest(dict(opening=source, polygon=polygon.model_dump(mode='json')))
            shade_specs[signature] = (None, None, polygon, curtain_glass[source])
            shade_bindings.append(dict(source_id=source, inherited_from=None, skyline_sha256=signature))
            return (*key, signature)
        aperture = glass_apertures.get(source)
        if ((local is not None or detailed_obstacles and spec is not None) and source in curtain_glass
                and config.constructions[material].glazing_optics.glazing_fraction != 1. and aperture is None):
            raise ValueError('Podrobné stínění částečně proskleného dílu LOP vyžaduje geometrii čistého skla v rámu.')
        if local is not None:
            if boundary != 'Outdoors' or abs(tilt-90.) > 1e-6:
                raise ValueError('Blízké stínění vyžaduje svislé venkovní okno.')
            if aperture is None:
                width, height = penb_solar_weather.rectangular_window_dimensions(points(xml_openings[source]))
            else:
                width, height = aperture['width_m'], aperture['height_m']
            if not all(math.isclose(a,b,rel_tol=1e-8,abs_tol=1e-8)
                       for a,b in ((width,local.width_m),(height,local.height_m))):
                raise ValueError('Rozměry clony neodpovídají rozměrům obdélníkového okna.')
        if spec is not None or local is not None:
            if boundary!='Outdoors':raise ValueError('Vzdálené stínění patří pouze venkovním plochám.')
            if detailed_obstacles or aperture is not None:
                geometry=xml_openings[source] if parent is not None else xml_faces[source]
                heights=[point[2] for point in points(geometry)]
                bottom,top=min(heights),max(heights)
                if aperture is not None:
                    bottom,top=aperture['bottom_m'],aperture['top_m']
                horizons=([spec] if spec is not None else [])
                if local is not None:
                    horizons.extend(local.additional_distant_obstacles)
                    if local.sector_overhang is not None:
                        horizons.append(local.sector_overhang)
                for horizon in horizons:
                    penb_solar_weather.validate_skyline_datum(horizon,bottom,top,source)
                if aperture is not None:
                    from .penb_measures_proposals import _original_sources
                    for obstacle in horizons + ([local] if local is not None else []):
                        sha = obstacle.source_basis.sha256
                        if sha not in verified_glass_obstacle_sources:
                            _original_sources(doc, sha)
                            verified_glass_obstacle_sources.add(sha)
            distant_payload = spec.model_dump(mode='json') if spec is not None else None
            shading_input = (dict(window=source, near=local.model_dump(mode='json'), distant=distant_payload)
                             if local is not None else distant_payload)
            if aperture is not None:
                shading_input = dict(opening=source, net_glass=aperture, obstacles=shading_input)
            signature=digest(shading_input)
            shade_specs[signature]=(spec,local,None,None)
            shade_bindings.append(dict(source_id=source,inherited_from=parent if spec is not None and source not in config.element_shading else None,skyline_sha256=signature,
                **(dict(net_glass_aperture=aperture) if aperture is not None else {})))
            return (*key,signature)
        return key
    def plane_for(key):
        az,tilt=key[3:5]
        skyline=key[5] if len(key)>5 else None
        angles=f'a{az:.17g}t{tilt:.17g}' if detailed_obstacles and skyline else f'a{az:g}t{tilt:g}'
        return angles+('__sky_'+skyline[:16] if skyline else '')
    def curtain_key(key,source_id):
        binding=curtain_parts.get(source_id)
        if binding is None:return key
        key=(*key,None) if len(key)==5 else key
        return (*key,binding.group_id,binding.kind)
    external=defaultdict(float);shared=defaultdict(float);air=defaultdict(float);sources=defaultdict(list);envelope=[];exact_tilts={}
    for f in audit['surfaces']:
        owner=f['space_ids'][0];peer=f['space_ids'][1] if len(f['space_ids'])==2 else None
        az,tilt,exact_tilt,exact_az=orientation(points(xml_faces[f['source_surface']]))
        exact_tilts[f['source_surface']]=exact_tilt
        material=f.get('assigned_construction',f['construction'])
        if f['construction']=='open-passage':
            if not peer:raise ValueError('Vzduchový průchod nemá protější zónu.')
            air[tuple(sorted([owner,peer]))]+=f['gross_area_m2'];continue
        if f['opaque_area_m2']>1e-9:
            if material not in config.constructions:raise ValueError('Neznámá konstrukce '+material)
            if peer:
                key=(*sorted([owner,peer]),material);shared[key]+=f['opaque_area_m2'];sources[key].append(f['source_surface'])
            else:
                exact_shading=detailed_obstacles and f['source_surface'] in config.element_shading
                key=outside_key(owner,f['boundary'],material,exact_az if exact_shading else az,
                    exact_tilt if exact_shading else tilt,f['source_surface'])
                key=curtain_key(key,f['source_surface'])
                external[key]+=f['opaque_area_m2'];sources[key].append(f['source_surface'])
        for o in audit['openings']:
            if o['parent_surface']!=f['source_surface']:continue
            opening_type=o['assigned_construction']
            exact_tilts[o['source_opening']]=exact_tilt
            oid = o['source_opening']
            if peer and (oid in near or oid in polygon_shading):
                raise ValueError('Blízké stínění nelze přiřadit mezizónovému oknu.')
            exact_shading=oid in near or oid in polygon_shading or (detailed_obstacles
                and (oid in config.element_shading or f['source_surface'] in config.element_shading))
            if oid in detailed_skylight_pieces:
                if oid in config.element_shading or oid in near:
                    raise ValueError('Pevné překážky světlíku zadejte jednou, po fyzických rovinách skla.')
                key = (owner, f['boundary'], opening_type, az, tilt)
            else:
                key=(*sorted([owner,peer]),opening_type) if peer else outside_key(owner,f['boundary'],opening_type,
                    exact_az if exact_shading else az, exact_tilt if exact_shading else tilt, oid, f['source_surface'])
            if oid in projected_skylights:
                if peer or f['boundary']!='Outdoors':
                    raise ValueError('Projekční světlík vyžaduje venkovní střešní otvor.')
                key=(*key, None, projected_skylights[oid][0]) if len(key)==5 else (*key, projected_skylights[oid][0])
            key=curtain_key(key,oid)
            (shared if peer else external)[key]+=o['area_m2'];sources[key].append(o['source_opening'])
    from . import penb_pv_arrays
    planes={'HOR':dict(azimuth_deg=0,tilt_deg=0), **penb_pv_arrays.solar_planes(config.pv)}
    for key in external:
        owner,boundary,mat,az,tilt=key[:5]
        if boundary=='Outdoors':planes[plane_for(key)]=dict(azimuth_deg=az,tilt_deg=tilt)
    for _, declaration, _ in projected_skylights.values():
        if declaration.optics is not None:
            for facet in declaration.optics.facets:
                planes[facet.plane()]=dict(azimuth_deg=facet.azimuth_deg,tilt_deg=facet.tilt_deg)
    climate=penb_climate.hourly()
    if config.solar_perez is None and config.solar_transposition=='noaa_isotropic_research':
        solar=penb_solar.irradiation(climate,planes)
    elif config.solar_perez is None:
        solar=penb_solar.mpo_perez(climate,planes)
    else:
        from . import penb_solar_iso
        explicit=config.solar_perez
        if explicit.day_of_year!=[i//24+1 for i in range(8760)] or explicit.hour_ending!=[i%24+1 for i in range(8760)]:
            raise ValueError('Perezův vstup musí mít stejnou souvislou časovou osu 8760 hodin jako klima MPO.')
        if (explicit.latitude_deg,explicit.longitude_deg,explicit.utc_offset_hours)!=(49.74,15.34,1):
            raise ValueError('Poloha a standardní čas sluneční geometrie musí souhlasit s použitou společnou sadou MPO, nikoli s polohou jiné klimatické stanice.')
        if explicit.diffuse_horizontal_w_m2!=[h['diffuse_horizontal_w_m2'] for h in climate]:
            raise ValueError('Difuzní složka Perezova vstupu nesouhlasí s doloženým klimatem MPO.')
        args=explicit.model_copy(update={'planes':{k:penb_solar_iso.Plane(**v) for k,v in planes.items()}})
        transposed=penb_solar_iso.calculate(args)
        altitude=np.radians(transposed['geometry']['altitude_deg'])
        beam=np.array([h['beam_horizontal_w_m2'] for h in climate])
        projected=np.array(explicit.direct_normal_w_m2)*np.sin(altitude)
        high_sun=altitude>=math.radians(5)
        maximum_error=float(np.max(abs(projected[high_sun]-beam[high_sun])))
        if maximum_error>1e-7:
            raise ValueError('Výslovné DNI neodpovídá přímé vodorovné složce MPO při použité geometrii nad 5 stupňů; změna klimatu se nesmí skrýt jako pouhá transpozice.')
        if any(p['negative_total_values'] for p in transposed['planes'].values()):
            raise ValueError('Perezova transpozice obsahuje záporné ozáření; tento vstup nelze skrytě oříznout pro hlavní výpočet.')
        solar={**transposed,'plane_components':transposed['planes'],'planes':{k:p['total_w_m2'] for k,p in transposed['planes'].items()},
            'climate_sha256':penb_climate.EXPECTED_SHA256,'albedo':explicit.ground_reflectivity,
            'maximum_high_sun_beam_projection_error_w_m2':maximum_error,
            'low_sun_hours_with_positive_horizontal_beam':int(np.sum((~high_sun)&(beam>0))),
            'verification_gap':'Plnou českou transpozici nelze potvrdit, protože zapojený Perezův výpočet s výslovným DNI dosud nemá ověřené všechny české volby a normový původ převodu hodinové přímé složky.'}
    from . import penb_solar_shading
    if config.element_shading or near or polygon_shading:
        if 'plane_components' not in solar:raise ValueError('Výslovné stínění ploch vyžaduje složkovou Perezovu transpozici, nikoli izotropní alternativu.')
        shade_audit=[]
        for key in external:
            if len(key)==5 or key[5] is None:continue
            plane=plane_for(key);component=solar['plane_components'][plane];spec,local,polygon,glass_area=shade_specs[key[5]]
            altitude=solar['geometry']['altitude_deg'];azimuth=solar['geometry']['azimuth_north_clockwise_deg']
            if polygon is not None:
                factor = penb_facet_shadows.aperture_sunlit_fraction(polygon,
                    **planes[plane], area_m2=glass_area, sun_altitude=altitude, sun_azimuth=azimuth)
            elif local is not None:
                near_planes.add(plane)
                factor=tuple(penb_solar_weather.rectangular_window_sunlit_fraction(
                    local,planes[plane]['azimuth_deg'],altitude,azimuth,distant=spec))
            else:
                factor=penb_solar_weather.direct_shading(spec,altitude,azimuth)
            if local is not None or detailed_obstacles:
                coefficient=penb_solar_shading.ObstacleCoefficient(
                    tuple(factor),'direct_component',
                    ('hourly_curtain_wall_polygon' if polygon is not None else
                     'hourly_window_geometry' if local is not None else 'hourly_distant_skyline'),
                    'beam_and_circumsolar')
                after=np.asarray(penb_solar_shading.annex_f_weighted_factor(
                    component['direct_and_circumsolar_w_m2'],component['diffuse_w_m2'],
                    coefficient)['incident'].total_w_m2)
            else:
                after=factor*np.array(component['direct_and_circumsolar_w_m2'])+component['diffuse_w_m2']
            before=np.array(component['total_w_m2'])
            if not np.isfinite(after).all() or np.any(after<0):raise ValueError('Stínění vede k nepodporovanému zápornému ozáření; hodnoty se neořezávají.')
            solar['planes'][plane]=after.tolist()
            shade_audit.append(dict(plane=plane,source_ids=sources[key],skyline_sha256=key[5],
                source_basis=(polygon or local or spec).source_basis.model_dump(mode='json'),unshaded_wh_m2=float(before.sum()),shaded_wh_m2=float(after.sum()),
                direct_shading_factor_minimum=float(min(factor)),applied_to='direct_and_circumsolar_once; diffuse unchanged',same_for_actual_and_reference=True))
            apertures = {source: glass_apertures[source] for source in sources[key] if source in glass_apertures}
            if apertures:
                shade_audit[-1]['net_glass_apertures'] = apertures
            if detailed_obstacles:
                shade_audit[-1].update(
                    hourly_irradiance_sha256=dict(
                        unshaded=digest(before.tolist()),shaded=digest(after.tolist()),
                        direct_and_circumsolar=digest(list(component['direct_and_circumsolar_w_m2'])),
                        diffuse=digest(list(component['diffuse_w_m2'])),
                        sunlit_fraction=digest([float(value) for value in factor])),
                    plane_geometry=planes[plane])
            if detailed_obstacles or local is not None:
                from .penb_hourly import MONTH_HOURS
                shade_audit[-1]['monthly_irradiation']=penb_solar_shading.monthly_irradiance_ratios(before,after,MONTH_HOURS)
                if spec is not None:
                    shade_audit[-1]['distant_shading_geometry']=spec.model_dump(mode='json')
            if local is not None:
                shade_audit[-1]['near_shading_geometry'] = local.model_dump(mode='json')
            if polygon is not None:
                shade_audit[-1]['net_glass_shadow_geometry_sha256'] = digest(polygon.model_dump(mode='json'))
                shade_audit[-1]['net_glass_area_m2'] = glass_area
        solar['element_shading_audit']=dict(method='ISO52010-1:2017 6.4.5 method1',bindings=shade_bindings,planes=shade_audit,assignment_complete=True)
        if near_planes:
            solar['element_shading_audit']['near_shaded_planes'] = sorted(near_planes)
            solar['element_shading_audit']['near_method'] = 'ISO52016 Annex F.1; rectangular shadow union'
        if polygon_shading:
            solar['element_shading_audit']['polygon_method'] = 'ISO 52016-1 Annex F.3, projected opaque shadow union'
    detailed_facet_obstacles = penb_projected_skylight.prepare_detailed_obstacles(projected_skylights, solar)
    solar.pop('plane_components',None)
    # This opt-in direct coefficient has a different definition from C5's
    # published aggregate-total convention. Absence retains legacy operands.
    c5_fixed=penb_solar_shading.selected(config)
    c5_aggregate=penb_solar_shading.aggregate_selected(config)
    c5_geometry=None;c5_planes={};c5_audit=[]

    def apply_eq69_fixed_obstacles(base_plane):
        nonlocal c5_geometry
        if config.element_shading:
            raise ValueError('Eq69 C5 fixed obstacles cannot be compounded with detailed shading of the same elements.')
        if config.solar_perez is None or config.solar_transposition!='perez_mpo_midpoint_research':
            raise ValueError('The explicit Eq69 C5 branch requires source-bound DNI and ISO52010 sun geometry.')
        if config.solar_evidence.fixed_shading_factor.value!=config.fixed_shading_factor:
            raise ValueError('C5 source factor differs from the fixed obstacle calculation operand.')
        if c5_geometry is None:
            from .penb_solar_iso import sun_path
            s=config.solar_perez
            c5_geometry=sun_path(s.day_of_year,s.hour_ending,s.latitude_deg,s.longitude_deg,s.utc_offset_hours)
        if base_plane not in c5_planes:
            beam=penb_solar_shading.pure_beam(config.solar_perez.direct_normal_w_m2,c5_geometry,planes[base_plane])
            prepared=penb_solar_shading.fixed_obstacle_irradiance(solar['planes'][base_plane],beam,config.fixed_shading_factor)
            c5_planes[base_plane]=base_plane+penb_solar_shading.SUFFIX
            solar['planes'][c5_planes[base_plane]]=prepared['total_w_m2']
            c5_audit.append(dict(base_plane=base_plane,window_plane=c5_planes[base_plane],
                source_basis=config.solar_evidence.fixed_shading_factor.source_basis.model_dump(mode='json'),
                **prepared['audit']))
        return c5_planes[base_plane]

    from .penb_declared_profiles import resolve_project as resolve_profile
    from . import penb_fitout_heat_water, penb_future_fitout, penb_reference_ventilation
    profiles={z:resolve_profile(doc,use,automatic_setback=config.automatic_setback) for z,use in config.zones.items()}
    fitouts={z:penb_future_fitout.bind(doc,z,use,profiles[z],conditioned=rooms[z].thermal_role=='conditioned')
             for z,use in config.zones.items() if use.future_fitout}
    future_heat = {}
    if fitouts:
        future_heat, _ = penb_fitout_heat_water.bind(config)
        for zid, row in future_heat.items():
            for source in row.local_supplemental_heating:
                if source.room_volume_m3 is None:
                    continue
                zone_volume = room_volume(doc, rooms[zid])
                if not .70 * zone_volume - 1e-8 <= source.room_volume_m3 <= zone_volume + 1e-8:
                    raise ValueError(f'{zid}/{source.id}: doložený objem místnosti musí tvořit nejméně 70 % a nejvýše 100 % objemu zóny.')
        if any(row.shared_ahu_heating_source_ids for row in future_heat.values()):
            from .penb_measures_proposals import _original_sources
            plant = config.heating_supply or config.shared_heating_dhw_supply
            for sha in {plant.source_basis.sha256, *(source.source_basis.sha256 for source in plant.sources)}:
                _original_sources(doc, sha)
        from . import penb_fitout_humidity
        penb_fitout_humidity.validate_configuration(config)
    residential=[z for z,use in config.zones.items() if use.residential]
    res_area=sum(area(rooms[z]) for z in residential)
    density=min((profiles[z]['design_occupancy_m2_unit'] for z in residential if isinstance(profiles[z]['design_occupancy_m2_unit'],(float,int)) and profiles[z]['design_occupancy_m2_unit']>0),default=40)
    occupants=min(5*config.residential_units,max(1,math.floor(res_area/density+.5))) if res_area else 0
    services=dict(zones={},other_electricity_kwh=[0.]*8760,occupants=occupants,**penb_pv_arrays.service_inputs(config.pv,solar['planes']))
    if (water_scope := config.hot_water.independent_scope) is not None:
        from .penb_measures_proposals import _original_sources
        from .penb_stratified_dhw import validate_configuration as validate_dhw_store

        if not fitouts:
            penb_fitout_heat_water.bind(config)
        _original_sources(doc,water_scope.source_basis.sha256)
        validate_dhw_store(config)
        if config.dhw_distribution is not None and config.dhw_distribution.hot_water_c != config.hot_water.hot_c:
            raise ValueError('Samostatný podrobný rozvod musí používat doloženou teplotu skutečné soustavy TV.')
        services['independent_dhw_scope'] = water_scope.model_dump(mode='json')
    if (scope := config.hot_water.shared_detailed_scope) is not None:
        from .penb_measures_proposals import _original_sources
        from .penb_stratified_dhw import validate_configuration as validate_dhw_store

        if not fitouts:
            penb_fitout_heat_water.bind(config)
        validate_dhw_store(config)
        bases = [scope.source_basis]
        if scope.aggregate_recovery is not None:
            bases.append(scope.aggregate_recovery.source_basis)
        if config.dhw_distribution is not None:
            network = config.dhw_distribution
            bases.append(network.source_basis)
            if network.pump is not None:
                bases.extend((network.pump.source_basis,scope.reference_circulation_auxiliary.source_basis))
        if (tank := config.stratified_dhw_store) is not None:
            bases.extend((tank.layout.source_basis,tank.interval_basis,tank.ambient_basis,tank.availability_basis))
        if scope.solar_store is not None:
            from . import penb_solar_thermal_main
            solar_system = penb_solar_thermal_main.registered_system(doc)
            if solar_system is None:
                raise ValueError('Vazba společné TV vyžaduje doložený instalovaný solární zásobník.')
            penb_solar_thermal_main.validate_project_connections(config,solar_system)
            if solar_system.method_a_store.separate_circulation_basis is not None:
                bases.append(solar_system.method_a_store.separate_circulation_basis)
        for sha in {basis.sha256 for basis in bases}:
            _original_sources(doc,sha)
        services['shared_detailed_dhw_scope'] = penb_fitout_heat_water.shared_dhw_handoff(config)
    shared_plant = config.shared_heating_dhw_supply
    if shared_plant is not None and (pump := shared_plant.sources[0].curve_heat_pump) is not None:
        from .penb_shared_supply import heat_pump_handoff
        from .penb_measures_proposals import _original_sources
        shared_plant.sources[0].verify_curve_capacities()
        bases = [shared_plant.source_basis, pump.source_basis, *(source.source_basis for source in shared_plant.sources)]
        for profile in (pump.heating, pump.dhw):
            bases.extend((profile.source_basis, profile.performance_map.source_basis, profile.performance_at_actual_conditions_basis))
        if shared_plant.sources[0].simultaneous_heat_pump is not None:
            bases.extend((pump.joint_test_basis, pump.joint_operating_conditions_basis, *pump.additional_joint_bases()))
        for sha in {basis.sha256 for basis in bases}:
            _original_sources(doc, sha)
        handoff_key = ('simultaneous_heat_pump_handoff' if shared_plant.sources[0].simultaneous_heat_pump is not None
            else 'alternating_heat_pump_handoff')
        services[handoff_key] = heat_pump_handoff(shared_plant)
    if (coverage := config.shared_ahu_residential_heating) is not None:
        from .penb_measures_proposals import _original_sources
        if not fitouts:
            penb_fitout_heat_water.bind(config)
        _original_sources(doc, coverage.source_basis.sha256)
        if coverage.tabular_bivalent is not None:
            _original_sources(doc, coverage.tabular_bivalent.source_basis.sha256)
        if coverage.bivalent_control_basis is not None:
            curve_profiles = penb_fitout_heat_water.bivalent_profiles(coverage, config)
            source_bases = [coverage.bivalent_control_basis]
            if config.heating_supply is not None:
                profile = curve_profiles['heating']
                source_bases.extend((profile.source_basis, profile.performance_map.source_basis,
                    profile.performance_at_actual_conditions_basis))
                if config.heating_supply.minimum_load_control_basis is not None:
                    source_bases.append(config.heating_supply.minimum_load_control_basis)
            for sha in {entry.sha256 for entry in source_bases}:
                _original_sources(doc, sha)
        if coverage.shared_dhw is not None:
            _original_sources(doc, coverage.shared_dhw.source_basis.sha256)
        services['shared_ahu_residential_heating'] = coverage.model_dump(mode='json')
    if (future_heat and config.heating.kind != 'none'
            and not penb_fitout_heat_water.has_ordinary_room_heating(config, future_heat)):
        services['fitout_ahu_heating_source_zones'] = [
            zid for zid, row in future_heat.items() if row.separate_ahu_terminal_basis is not None]
    mean=np.mean([r['temperature_c'] for r in climate]);monthly_air=np.array([np.mean([r['temperature_c'] for r in climate if r['month']==m]) for m in range(1,13)])
    amp=(monthly_air.max()-monthly_air.min())/2;minimum=int(monthly_air.argmin())+1
    diffusivity=config.soil_conductivity_w_mk/config.soil_volumetric_capacity_j_m3k
    penetration=math.sqrt(diffusivity*365*24*3600/math.pi);depth=config.ground_effective_depth_m
    ground=[float(mean-amp*math.exp(-depth/penetration)*math.cos(2*math.pi*(m-minimum)/12-depth/penetration)) for m in range(1,13)]
    ground_basis=basis('Working undisturbed harmonic soil boundary from MPO climate',penb_climate.EXPECTED_SHA256,'Explicit harmonic + one-dimensional soil resistance; not ISO13370 basement/slab contact validation')
    zone_data=[];quantities=[];lighting_audit={};internal_gain_audit={}
    for zid,r in rooms.items():
        from .zone_conditions import air_volume
        use=config.zones[zid];prof=profiles[zid];af=area(r);vol=air_volume(doc,r)
        if use.indirect_heating_basis and (r.thermal_role!='conditioned' or use.heating_enabled or
                not any(zid in pair and any(config.zones[z].heating_enabled for z in pair) for pair in air)):
            raise ValueError('Nepřímo vytápěná zóna vyžaduje doložený otevřený průchod do přímo vytápěné zóny a žádný vlastní zdroj.')
        if use.emitter_operation and (not use.heating_enabled or r.thermal_role!='conditioned' or
                config.heating_emission or config.heating_emissions_by_zone or config.heating.kind=='none'):
            raise ValueError('Ověřte přiřazení výkonu otopného tělesa k jedinému výpočtu vytápěné zóny.')
        future_ventilation=use.future_fitout.reference_for('ventilation') if use.future_fitout else None
        fan_design=future_ventilation.fan_design if future_ventilation else None
        area_source = penb_profiles.AREA_VENTILATION_SOURCE.get(use.profile_id)
        ventilation_area = use.ventilation_profile_area
        if (area_source is None) != (ventilation_area is None):
            raise ValueError(f'Zóna {zid}: doložená plocha větrání se zadává právě pro plošný profil MPO.')
        meal_profile = use.profile_id in {'Vzd8', 'Zdr7'} and prof['dhw_unit'] == 'jídlo'
        meals = use.dhw_profile_meals
        if meal_profile != (meals is not None):
            raise ValueError(f'Zóna {zid}: doložený počet jídel se zadává právě pro profil TV Vzd8 nebo Zdr7.')
        units=use.design_units
        bed_profile = use.profile_id == 'Zdr1' and prof['ventilation_unit'] == 'osoba/lůžko'
        if bed_profile and (units is None or units <= 0):
            raise ValueError(f'Zóna {zid}: profil MPO Zdr1 vyžaduje doložený kladný počet lůžek.')
        if units is None:
            d=prof['design_occupancy_m2_unit']
            units=(occupants*af/res_area) if use.residential and res_area else (af/d if isinstance(d,(int,float)) and d>0 else 0.)
        design_density=prof['design_occupancy_m2_unit'] if isinstance(prof['design_occupancy_m2_unit'],(int,float)) else None
        people_scale=units/(af/design_density) if design_density and design_density>0 else 1.
        draw_units = (meals.meals_per_operating_day if meals is not None
                      else af if prof['dhw_unit'] == 'm2' else units)
        flow=[];outdoor_flow=[];gains=[];lights=[];ref_lights=[];draws=[];hs=[]
        higher_airflow = use.higher_mechanical_airflow
        typical_outdoor_flow = []
        if higher_airflow is not None and not (use.residential and use.mechanical_ventilation):
            raise ValueError(f'Zóna {zid}: vyšší průtok vyžaduje obytnou zónu s mechanickým větráním.')
        gain_sources={key:[] for key in ['people','equipment','lighting','applied_system_recoveries']}
        detailed_lighting=None;reference_lighting=None
        lighting_source=use.reference_lighting_source()
        use_reference_lighting=lighting_source is not None
        if use_reference_lighting:
            from .penb_measures_proposals import _original_sources
            try:
                _original_sources(doc,lighting_source.sha256)
            except ValueError as error:
                document_label=('doklad o rozhodování uživatele' if use.lighting_user_decision_basis is not None
                    else 'doklad o absenci projektu a technické specifikace osvětlení')
                raise ValueError(f'{zid}: referenční osvětlení vyžaduje ověřitelný původní {document_label}.') from error
        heat_fraction=.8 if use_reference_lighting else use.lighting_heat_fraction
        convective_fraction=((use.reference_lighting_convective_fraction if use.reference_lighting_convective_fraction is not None else .4)
            if use_reference_lighting else use.lighting_convective_fraction)
        gain_basis=use.reference_lighting_gain_fraction_basis if use_reference_lighting else use.lighting_gain_fraction_basis
        if use.lighting_hourly is not None:
            reference_lighting=penb_lighting.project(use.lighting_hourly,prof,climate,af,.8,reference=True,residential=use.residential)
            detailed_lighting=(reference_lighting if use_reference_lighting else
                penb_lighting.project(use.lighting_hourly,prof,climate,af,heat_fraction))
        elif use.lighting_regions is not None:
            from . import penb_lighting_regions
            reference_lighting=penb_lighting_regions.project(use.lighting_regions,prof,climate,.8,reference=True,residential=use.residential)
            detailed_lighting=(reference_lighting if use_reference_lighting else
                penb_lighting_regions.project(use.lighting_regions,prof,climate,heat_fraction))
        if detailed_lighting is not None:
            lighting_audit[zid]=dict(actual={k:v for k,v in detailed_lighting.items()if k!='hourly'},
                reference={k:v for k,v in reference_lighting.items()if k!='hourly'},
                profile_usage_and_area_factor_counted_once=True,legacy_constant_daylight_branch_used=False)
            if use_reference_lighting:
                lighting_audit[zid].update(use.reference_lighting_audit(),reference_operands_used_for_actual=True)
        constant_heating=max((v['heating_c'] for v in prof['hours'] if v['heating_c'] is not None),default=None)
        room_lighting=use.constant_lighting_use
        # Same MF correction as the hourly method. Installed actual input already includes its ballast.
        ref_maintenance=.8/room_lighting.reference_maintenance_factor if room_lighting else 1.
        for n,(h,w) in enumerate(zip(prof['hours'],climate)):
            ventilation=penb_profiles.outdoor_flow(h,af,vol,people_scale,use.profile_id,
                ventilation_area_m2=ventilation_area.area_m2 if ventilation_area is not None else None)
            if higher_airflow is not None:
                typical_outdoor_flow.append(ventilation)
                regulated = higher_airflow.outdoor_flow_m3_h[n]
                if regulated < ventilation and not math.isclose(regulated, ventilation, abs_tol=1e-8):
                    raise ValueError(f'Zóna {zid}: regulovaný průtok v hodině {n+1} je nižší než typický hygienický průtok.')
                ventilation = max(ventilation, regulated)
            scalar_recovery=use.mechanical_ventilation and use.ventilation_supply_profile is None and use.passive_balanced_heat_recovery is None and fan_design is None
            effective=ventilation*(1-use.heat_recovery_efficiency if scalar_recovery else 1)+use.infiltration_air_changes*vol
            mechanical_flow=ventilation if use.mechanical_ventilation else 0.
            if use.local_extract:
                if not use.mechanical_ventilation or use.heat_recovery_efficiency or fan_design or use.passive_balanced_heat_recovery or use.ventilation_supply_profile:
                    raise ValueError('Samostatný přerušovaný odtah vyžaduje lokální ventilátor bez zpětného získávání tepla.')
                extract=use.local_extract
                mechanical_flow=extract.airflow_m3_h if h['hour_ending']==extract.hour_end and h['day_type']==extract.day_type else 0.
                effective+=mechanical_flow
            flow.append(mechanical_flow)
            outdoor_flow.append(ventilation)
            illuminance=h['illuminance_lx'] or 0
            lighting_usage=h['lighting_usage'] or 0
            if room_lighting is not None:
                illuminance=room_lighting.design_illuminance_lx
                if room_lighting.hourly_usage is not None:
                    lighting_usage=room_lighting.hourly_usage[n]
            light=af*use.lighting_w_m2_lx*illuminance*lighting_usage*use.lighting_source_factor*use.lighting_daylight_factor/1000
            ref_light=af*.032*illuminance*lighting_usage*(1.7 if use.residential else 1.1)*(.8 if use.residential else 1)/1000
            ref_light*=ref_maintenance
            if detailed_lighting is not None:
                light=detailed_lighting['hourly'][n]['total_wh']/1000
                ref_light=reference_lighting['hourly'][n]['total_wh']/1000
            if not meal_profile and prof['dhw_unit'] not in ['osoba','m2',None,'-'] and h['dhw_l_h_unit']:
                raise ValueError('Neověřená měrná jednotka TV profilu '+use.profile_id)
            draw=(h['dhw_l_h_unit'] or 0)*draw_units
            if use.local_tap_draw is not None:
                tap = use.local_tap_draw
                draw = tap.litres_per_operating_day if (h['hour_ending'],h['day_type']) == (tap.hour_end,tap.day_type) else 0.
            equipment=af*(h['equipment_w_m2'] or 0)
            people=af*(h['people_sensible_w_m2'] or 0)*people_scale
            lighting_heat=light*1000*heat_fraction
            internal=people+equipment+lighting_heat
            for key,value in [('people',people),('equipment',equipment),('lighting',lighting_heat),('applied_system_recoveries',0.)]:
                gain_sources[key].append(value)
            lights.append(light);ref_lights.append(ref_light);draws.append(draw);gains.append(internal)
            equipment_electricity=h.get('equipment_electricity_w_m2')
            services['other_electricity_kwh'][n]+=(equipment if equipment_electricity is None else af*equipment_electricity)/1000
            heating=h['heating_c']
            if not config.automatic_setback and heating is not None and not prof['source'].get('normative_use_verified'):
                heating=constant_heating
            if use.emitter_operation:
                op=use.emitter_operation
                heating=None if w['month'] in op.shutdown_months else max(op.minimum_setpoint_c,heating if heating is not None else op.minimum_setpoint_c)
            cooling=h['cooling_c']
            hs.append(dict(month=w['month'],hour_ending=w['hour_end'],temperature_c=w['temperature_c'],wind_speed_m_s=w['wind_m_s'] if use.pressure_infiltration is not None else None,
                irradiation_w_m2={'HOR':solar['planes']['HOR'][n]},heating_setpoint_c=heating if heating is not None else -50,
                cooling_setpoint_c=cooling if cooling is not None else 80,airflow_m3_h=effective,internal_gains_w=internal,
                heating_enabled=bool(use.heating_enabled and heating is not None and r.thermal_role=='conditioned'),
                cooling_enabled=bool(use.cooling_enabled and cooling is not None and r.thermal_role=='conditioned')))
            if fan_design is not None:
                hs[-1]['reference_ventilation_airflow_m3_h']=ventilation
            if convective_fraction!=.4:
                hs[-1]['internal_convective_fraction']=penb_internal_gains.lighting_fraction(
                    internal,lighting_heat,convective_fraction)
        services['zones'][zid]=dict(profile_id=use.profile_id,profile_label=prof['label'],source=prof['source'],profile_anomalies=prof['anomalies'],
            residential=use.residential,design_units=units,mechanical_flow_m3_h=flow,lighting_kwh=lights,reference_lighting_kwh=ref_lights,dhw_l=draws,
            fan_sfp_ws_m3=1500. if fan_design else use.fan_sfp_ws_m3,
            fan_count=fan_design.fan_count if fan_design else use.fan_count,area_m2=af,volume_m3=vol,
            base_internal_gains_w=gains,hourly_gain_sources_w=gain_sources,
            gain_sources_stage='base_before_actual_system_feedback',
            heat_recovery_efficiency=(0. if use.residential else .3) if fan_design else use.heat_recovery_efficiency,
            outdoor_flow_m3_h=outdoor_flow,infiltration_flow_m3_h=use.infiltration_air_changes*vol,
            mechanical_ventilation=use.mechanical_ventilation,lighting_heat_fraction=heat_fraction)
        if zid in fitouts:
            services['zones'][zid]['future_fitout']=fitouts[zid]
        if fan_design and max(flow)>fan_design.nominal_flow_m3_h:
            raise ValueError(f'{zid}: návrhový průtok budoucí VZT nepokrývá průtok typického užívání.')
        internal_gain_audit[zid]=penb_internal_gains.audit(gains,lights,lighting_heat_fraction=heat_fraction,
            lighting_convective_fraction=convective_fraction,source_basis=gain_basis)
        if ventilation_area is not None:
            services['zones'][zid]['ventilation_profile_area'] = dict(
                **ventilation_area.model_dump(mode='json'), profile_unit_locator=area_source)
        if higher_airflow is not None:
            services['zones'][zid].update(reference_outdoor_flow_m3_h=typical_outdoor_flow,
                higher_mechanical_airflow_basis=higher_airflow.source_basis.model_dump(mode='json'))
        if meals is not None:
            services['zones'][zid]['dhw_profile_meals'] = meals.model_dump(mode='json')
        if bed_profile:
            services['zones'][zid]['ventilation_profile_beds'] = dict(
                design_beds=units, profile_unit_locator=penb_profiles.BED_VENTILATION_SOURCE)
        raw=dict(id=zid,name=r.name,method='EPB-Center-3.00-research',scope='single_zone_sensible_with_slab_and_internal_mass',source_basis=geometry_basis,
            unconditioned=r.thermal_role=='unconditioned',indirectly_heated=bool(use.indirect_heating_basis),
            solar_data_policy='nonnegative',floor_area_m2=af,air_furniture_capacity_j_m2k=use.internal_capacity.capacity_j_m2k if use.internal_capacity else 10000,air_capacity_wh_m3k=air_capacity,
            internal_convective_fraction=.4,solar_convective_fraction=.1,
            heating_convective_fraction=use.heating_convective_fraction,cooling_convective_fraction=use.cooling_convective_fraction,
            heating_capacity_w=(use.emitter_operation.capacity_kw*1000 if use.emitter_operation else config.heating_emissions_by_zone[zid].nominal_useful_output_kw*1000.
                if config.heating_emissions_by_zone is not None and zid in config.heating_emissions_by_zone else config.heating_emission.nominal_useful_output_kw*1000.
                if config.heating_emission is not None and config.heating_emission.zone_id==zid
                else 1e7 if use.heating_enabled and r.thermal_role=='conditioned' and (
                    config.heating.kind!='none' or penb_future_fitout.reference_service(use,'heating')) else 0),
            cooling_capacity_w=1e7 if use.cooling_enabled and r.thermal_role=='conditioned' else 0,
            thermal_bridges_w_k=0,sky_temperature_difference_k=11,initial_temperature_c=20,warmup_hours=744,surfaces=[],hours=hs[-744:]+hs,ground=None)
        if use.temperature_control is not None:
            if use.temperature_control.kind=='air' and (config.heating_emission_factor is not None or
                    config.heating_emission is not None and config.heating_emission.equivalent_temperature_control is None):
                raise ValueError('Zvolená metoda sdílení používá operativní požadavek; samostatný vzduchový požadavek nelze bez doložené vazby zaměnit za operativní.')
            raw['temperature_control']=use.temperature_control.model_dump(mode='json')
            services['zones'][zid]['temperature_control']=use.temperature_control.model_dump(mode='json')
        if fan_design:
            facts=penb_reference_ventilation.ReferenceVentilationZoneFacts(purpose='assessed_fitout',
                zone_id=zid,residential=use.residential,source_basis=future_ventilation.source_basis,fan_design=fan_design)
            raw['reference_ventilation_recovery']=penb_reference_ventilation.current_heating_rule(facts).model_dump(mode='json')
        if use.ventilation_supply_profile is not None:
            penb_supply_air.validate_binding(use.ventilation_supply_profile,zone_id=zid,role='actual',
                eligible_flow=outdoor_flow,unrecovered_flow=use.infiltration_air_changes*vol,hours=hs)
            raw['ventilation_supply_profile']=use.ventilation_supply_profile.model_dump(mode='json')
            services['zones'][zid]['ventilation_supply_profile_audit']=dict(
                method=penb_supply_air.METHOD,conditional_boundary=True,predictive_M5_6=False,
                scalar_thermal_recovery_replaced=True,ignored_scalar_heat_recovery_efficiency=use.heat_recovery_efficiency,
                physical_airflow_changed=False,fan_energy_owner='existing_ventilation_service_once')
        if use.passive_balanced_heat_recovery is not None:
            raw['passive_balanced_heat_recovery']=penb_passive_heat_recovery.bind(
                use.passive_balanced_heat_recovery,zone_id=zid,role='actual',eligible_flow=outdoor_flow,
                unrecovered_flow=use.infiltration_air_changes*vol,hours=hs,
                service=services['zones'][zid]).model_dump(mode='json')
        if use.pressure_infiltration is not None:
            if abs(use.pressure_infiltration.envelope.air_volume_m3-vol)>1e-6:
                raise ValueError('Objem pro n50 musí odpovídat skutečnému vnitřnímu vzduchovému objemu zóny.')
            raw['pressure_infiltration']=use.pressure_infiltration.model_dump(mode='json')
        zone_data.append(raw);quantities.append(dict(zone_id=zid,name=r.name,area_m2=af,volume_m3=vol,conditioned=r.thermal_role=='conditioned',
            **(dict(profile_basis=prof['source']) if 'statutory_use' in prof['source'] else {})))
        if prof['source'].get('normative_use_verified'):
            quantities[-1]['annual_technical_sensible_gain_kwh']=math.fsum(gain_sources['equipment'])/1000
        if zid in fitouts:
            quantities[-1]['future_fitout']=fitouts[zid]
    by_id={z['id']:z for z in zone_data};normative_ground={}
    if config.ground_slabs:
        ground_keys=[k for k,v in external.items() if k[1]=='Ground' and v>1e-9]
        contact_zones={k[0] for k in ground_keys}
        if set(config.ground_slabs)!=contact_zones:
            raise ValueError('Výslovné desky musí přesně pokrýt zóny všech zemních kontaktů; nevymezený kontakt se nesmí nahradit harmonickým odhadem.')
        # This bounded integration accepts whole physical slabs, not arbitrary
        # room-sized B values. Shared-floor zoning needs Annex E and is kept
        # outside this path rather than inventing an exposed perimeter.
        if len(config.ground_slabs)>1:
            raise ValueError('Více zemních zón vyžaduje společné vymezení desky a rozdělení podle přílohy E; samostatné B jednotlivých místností se nepřipouští.')
        for zid,g in config.ground_slabs.items():
            keys=[k for k in ground_keys if k[0]==zid]
            if len(keys)!=1 or keys[0][4]!=180 or penb_surface_assignments.kind(keys[0][2],config.constructions[keys[0][2]])!='floor':
                raise ValueError('Dílčí deska ISO 13370 vyžaduje jednu vodorovnou rovnoměrnou podlahu; stěny suterénu ani více skladeb nesmí být zaměněny za desku.')
            if abs(external[keys[0]]-g.area_m2)>1e-7:
                raise ValueError('Doložená plocha celé desky nesouhlasí s analytickou geometrií.')
            floor_rse=g.floor_u_exterior_surface_resistance_m2k_w
            if floor_rse is None:floor_rse=g.exterior_surface_resistance_m2k_w
            u=1/(g.floor_resistance_m2k_w+g.interior_surface_resistance_m2k_w+floor_rse)
            if abs(u-config.constructions[keys[0][2]].u_w_m2k)>1e-9:
                raise ValueError('Odpor podlahy desky nesouhlasí s doloženou konstrukcí; ekvivalentní U zeminy není U samotné podlahy.')
            if g.perimeter_bridge_w_mk:
                raise ValueError('Hodinová vazba desky zatím vyžaduje nulový samostatný obvodový most; přidání k plošnému delta-U by jej započetlo dvakrát.')
            by_id[zid]['ground']=g.model_dump(mode='json')
            normative_ground[zid]=g
    if config.ground_assemblies:
        from .penb_ground_allocation import AllocatedSlab
        ground_keys=[k for k,v in external.items() if k[1]=='Ground' and v>1e-9]
        contact_zones={k[0] for k in ground_keys}
        for assembly_id,assembly in config.ground_assemblies.items():
            if set(assembly.rooms)!=contact_zones:
                raise ValueError('Společná deska musí přesně pokrýt všechny zóny zemních kontaktů; nevymezené kontakty se nehádají.')
            for zid,room in assembly.rooms.items():
                keys=[k for k in ground_keys if k[0]==zid]
                if len(keys)!=1 or keys[0][4]!=180 or penb_surface_assignments.kind(keys[0][2],config.constructions[keys[0][2]])!='floor':
                    raise ValueError('Alokace společné desky vyžaduje jednu vodorovnou podlahu každé místnosti, nikoli stěny suterénu nebo více skladeb.')
                if abs(external[keys[0]]-room.area_m2)>1e-7:raise ValueError('Plocha místnosti v alokaci zeminy nesouhlasí s analytickou podlahou.')
                at_edge=any(k[0]==zid and k[1]=='Outdoors' and v>1e-9 and 60<=k[4]<=120 and penb_surface_assignments.kind(k[2],config.constructions[k[2]]) in ['wall','window','door'] for k,v in external.items())
                if (room.region=='perimeter')!=at_edge:raise ValueError('Okrajová či centrální oblast místnosti nesouhlasí s jejími vnějšími stěnami.')
                s=assembly.slab;floor_rse=s.floor_u_exterior_surface_resistance_m2k_w
                if floor_rse is None:floor_rse=s.exterior_surface_resistance_m2k_w
                u=1/(s.floor_resistance_m2k_w+s.interior_surface_resistance_m2k_w+floor_rse)
                if abs(u-config.constructions[keys[0][2]].u_w_m2k)>1e-9:raise ValueError('Společný odpor desky nesouhlasí s konstrukcí některé místnosti; nehomogenní deska se neprůměruje.')
                g=AllocatedSlab(method='ISO-13370:2017-slab-annex-E-room',assembly_id=assembly_id,allocation=assembly,zone_id=zid)
                by_id[zid]['ground']=g.model_dump(mode='json');normative_ground[zid]=g
    if config.ground_basements:
        ground_keys=[k for k,v in external.items() if k[1]=='Ground' and v>1e-9]
        if set(config.ground_basements)!={k[0] for k in ground_keys}:raise ValueError('Suterén musí přesně pokrýt všechny zemní kontakty bez odhadované náhradní hranice.')
        for zid,g in config.ground_basements.items():
            if g.operation!='heated' or g.perimeter_bridge_w_mk:raise ValueError('Hodinové vymezení podporuje fyzický vytápěný suterén bez samostatného duplicitního obvodového mostu.')
            for key in [k for k in ground_keys if k[0]==zid]:
                kind=penb_surface_assignments.kind(key[2],config.constructions[key[2]])
                role='floor' if key[4]==180 and kind=='floor' else 'wall' if 60<key[4]<120 and kind=='wall' else None
                if role is None:raise ValueError('Suterén přijímá jen skutečnou rovnoměrnou podlahu a podzemní stěny.')
                resistance=g.floor_resistance_m2k_w if role=='floor' else g.wall_resistance_m2k_w
                ri=g.interior_surface_resistance_m2k_w if role=='floor' else g.wall_interior_surface_resistance_m2k_w
                re=penb_ground_basement.declared_exterior_resistance(g,role)
                if abs(1/(resistance+ri+re)-config.constructions[key[2]].u_w_m2k)>1e-8:raise ValueError('Skladba zemního prvku odporuje společnému vymezení suterénu.')
            by_id[zid]['ground']=g.model_dump(mode='json');normative_ground[zid]=g
            if zid in config.ground_hourly_interfaces:
                by_id[zid]['ground_hourly_interface']=config.ground_hourly_interfaces[zid].model_dump(mode='json')
    for key,size in external.items():
        if size<=1e-9:continue
        zid,boundary,mat,az,tilt=key[:5];model=config.constructions[mat]
        indoor=.7 if tilt>150 else 5. if tilt<30 else 2.5
        construction_kind=penb_surface_assignments.kind(mat,model)
        projected_values=None
        skylight_optics=None
        curtain_values=None
        if sources[key][0] in curtain_parts:
            if zid in (config.envelope_design.refrigerated_zones or {}):
                raise ValueError('Lehký obvodový plášť mrazírny vyžaduje samostatnou referenci ČSN 14 8102.')
            if model.thermal_shutter is not None or model.glazing_u_input is not None or model.opening_product_application is not None:
                raise ValueError('Díl LOP přebírá prostup celé sestavy a vyžaduje samostatnou přejímku při souběhu s úpravou U výplně.')
            if zid not in config.envelope_design.zone_temperatures_c:
                raise ValueError('LOP nevytápěného prostoru s bilanční teplotou vyžaduje samostatné ověření návrhového posouzení.')
            curtain_values=penb_curtain_wall.compiled_part(curtain_parts[sources[key][0]],sources[key],size,
                [exact_tilts[source] for source in sources[key]],config.envelope_design.zone_temperatures_c[zid])
            if sources[key][0] in curtain_glass:
                net_area=math.fsum(curtain_glass[source] for source in sources[key])
                curtain_values['optics']=dict(net_glass_area_m2=net_area,
                    glazing_fraction=net_area/size,**model.glazing_optics.model_dump(mode='json',exclude={'glazing_fraction'}))
                apertures={source:glass_apertures[source] for source in sources[key] if source in glass_apertures}
                if apertures:
                    curtain_values['optics']['net_glass_apertures']=apertures
        if sources[key][0] in projected_skylights:
            skylight_id, declaration, whole_area=projected_skylights[sources[key][0]]
            if (construction_kind!='window' or model.glazing_u_input is not None or model.thermal_shutter is not None
                    or model.opening_product_application is not None):
                raise ValueError('Projekční světlík potřebuje samostatnou deklaraci celé sestavy bez další korekce U nebo tepelné okenice.')
            if config.envelope_design is not None and zid in (config.envelope_design.refrigerated_zones or {}):
                raise ValueError('Projekční světlík mrazírny vyžaduje samostatně ověřenou referenci ČSN 14 8102.')
            if any(abs(exact_tilts[source]-declaration.installed_envelope_plane_tilt_deg)>1e-4 for source in sources[key]):
                raise ValueError(f'{skylight_id}: doložený sklon osazení neodpovídá původní střešní ploše.')
            projected_values=penb_projected_skylight.physical_values(declaration,size,whole_area)
            projected_values['skylight_id']=skylight_id
            skylight_optics=declaration.optics
            if skylight_optics is not None:
                detailed_facets = skylight_optics.method == penb_projected_skylight.DETAILED_OBSTACLES
                if config.reference_glazing_optics is None or (
                        not detailed_facets and (not (c5_fixed or c5_aggregate) or config.element_shading or near)):
                    raise ValueError('Optika ploch světlíku vyžaduje doloženou metodu pevných překážek a samostatnou referenční optiku.')
                if c5_aggregate and config.solar_evidence.fixed_shading_factor.value!=config.fixed_shading_factor:
                    raise ValueError('Souhrnný činitel stínění světlíku nesouhlasí s doloženým činitelem C.5.')
            if config.envelope_design is not None:
                if zid not in config.envelope_design.zone_temperatures_c:
                    raise ValueError('Světlík nevytápěného prostoru s bilanční teplotou vyžaduje samostatné ověření návrhového posouzení.')
                projected_values['technical_requirement']=penb_projected_skylight.technical_requirement(
                    projected_values,config.envelope_design.zone_temperatures_c[zid])
        if model.glazing_u_input is not None:
            if construction_kind!='window' or boundary!='Outdoors':
                raise ValueError('Doložené U okna pro daný sklon patří pouze venkovnímu prosklenému oknu.')
            if any(abs(exact_tilts[s]-model.glazing_u_input.tilt_deg)>1e-8 for s in sources[key]):
                raise ValueError('Sklon deklarovaného U okna neodpovídá každé původní ploše; různé sklony vyžadují samostatné konstrukce.')
        opening=construction_kind in ['window','door']
        # ISO 52016-1, 6.5.8.3 eq.53: use the declared vertical film
        # resistances for Uw/Ud, independently of hourly orientation films.
        films=.13+.04 if opening else 1/(indoor+5.13)+1/24.14
        model_u=projected_values['u_on_projection_w_m2k'] if projected_values is not None else (
            curtain_values['part_u_w_m2k'] if curtain_values is not None else model.u_w_m2k)
        resistance=1/model_u-films
        if resistance<=0:raise ValueError('U konstrukce neodpovídá kladnému odporu vrstev: '+mat)
        kind='window' if opening else 'opaque'
        boundary_kind=dict(Outdoors='outdoors',Ground='prescribed',Adiabatic='adiabatic').get(boundary)
        if boundary_kind is None:raise ValueError('Nepodporovaná vnější hranice: '+boundary)
        plane=plane_for(key) if boundary=='Outdoors' else 'HOR'
        base_plane=plane
        glazed=construction_kind=='window' or construction_kind=='door' and model.glazing_optics is not None
        if (detailed_obstacles and glazed and boundary=='Outdoors' and (len(key)==5 or key[5] is None)
                and (skylight_optics is None or not detailed_facets)):
            raise ValueError('Podrobná metoda C.5(b) vyžaduje doložený horizont nebo geometrii pro každou venkovní prosklenou výplň; volný horizont zadejte výslovně.')
        if skylight_optics is not None:
            facets=[]
            for number, facet in enumerate(skylight_optics.facets):
                incident=facet.plane()
                obstacle = detailed_facet_obstacles.get((skylight_id, number))
                if obstacle is not None:
                    incident = obstacle['incident_plane']
                elif c5_fixed:
                    incident=apply_eq69_fixed_obstacles(incident)
                else:
                    shaded=incident+'__c5_aggregate'
                    if shaded not in solar['planes']:
                        solar['planes'][shaded]=[v*config.fixed_shading_factor for v in solar['planes'][incident]]
                    incident=shaded
                facets.append(dict(**facet.model_dump(exclude={'net_glazing_area_m2', 'fixed_obstacles'}),
                    incident_plane=incident, net_glazing_area_m2=facet.net_glazing_area_m2*size/whole_area,
                    **(dict(fixed_obstacle_audit=obstacle) if obstacle is not None else {})))
            projected_values['optical_facets']=facets
            projected_values['optical_source_basis']=skylight_optics.source_basis.model_dump(mode='json')
            plane='projected_skylight_gain_'+digest(key)[:18]
            solar['planes'][plane],projected_values['actual_optical_balance']=penb_projected_skylight.optical_gain(
                projected_values,solar['planes'])
        elif c5_fixed and glazed and boundary=='Outdoors':
            plane=apply_eq69_fixed_obstacles(base_plane)
        declared_sky=model.sky_view_input
        sky_view=(declared_sky.factor if declared_sky is not None else
                  (1+math.cos(math.radians(tilt)))/2) if boundary=='Outdoors' else 0
        effective_g=model.effective_solar_transmittance if model.effective_solar_transmittance is not None else config.whole_window_transmittance
        if curtain_values is not None and 'optics' in curtain_values:
            optics=curtain_values['optics']
            effective_g=optics['glass_solar_transmittance']*optics['glazing_fraction']*(optics['incidence_correction_factor'] or 1.)
            optics['effective_g_before_shading']=effective_g
        surface=dict(id='e_'+digest(key)[:18],kind=kind,boundary=boundary_kind,area_m2=size,resistance_m2k_w=resistance,
            capacity_j_m2k=0 if kind=='window' else model.capacity_j_m2k,mass_class=model.mass_class,
            solar_absorptance=model.absorptance if boundary=='Outdoors' and kind=='opaque' else 0,
            window_solar_transmittance=effective_g*(1 if c5_fixed or detailed_obstacles or base_plane in near_planes else config.fixed_shading_factor) if glazed and boundary=='Outdoors' else 0,
            solar_plane=plane,hci_w_m2k=indoor,hri_w_m2k=5.13,
            hce_w_m2k=20 if boundary=='Outdoors' else config.soil_conductivity_w_mk/depth if boundary=='Ground' else 0,
            hre_w_m2k=4.14 if boundary=='Outdoors' else 0,sky_view=sky_view,
            monthly_boundary_c=ground if boundary=='Ground' else None,boundary_basis=ground_basis if boundary=='Ground' else None)
        if skylight_optics is not None:
            surface['window_solar_transmittance']=1.
        if boundary=='Ground' and zid in normative_ground:
            g=normative_ground[zid]
            surface.update(boundary='ground',resistance_m2k_w=(g.wall_resistance_m2k_w if isinstance(g,penb_ground_basement.Basement) and construction_kind=='wall' else g.floor_resistance_m2k_w),
                ground_role=('wall' if construction_kind=='wall' else 'floor') if isinstance(g,penb_ground_basement.Basement) else None,
                hce_w_m2k=0,hre_w_m2k=0,monthly_boundary_c=None,boundary_basis=None)
        by_id[zid]['surfaces'].append(surface)
        if boundary=='Outdoors':
            for n,h in enumerate(by_id[zid]['hours']):
                h['irradiation_w_m2'][plane]=solar['planes'][plane][(n-744)%8760]
                if plane!=base_plane:h['irradiation_w_m2'][base_plane]=solar['planes'][base_plane][(n-744)%8760]
        construction_u=projected_values['u_on_heat_transfer_area_w_m2k'] if projected_values is not None else model_u
        by_id[zid]['thermal_bridges_w_k']+=size*config.thermal_bridge_delta_u if boundary!='Adiabatic' else 0
        envelope.append(dict(id=surface['id'],zone_id=zid,boundary=boundary,construction=mat,construction_kind=construction_kind,area_m2=size,u_w_m2k=construction_u,
            azimuth_deg=az,tilt_deg=tilt,source_ids=sources[key],sky_view=sky_view,
            **(dict(projected_skylight=projected_values) if projected_values is not None else {}),
            **(dict(curtain_wall=curtain_values) if curtain_values is not None else {}),
            sky_view_source=('declared' if declared_sky is not None else 'unobstructed_geometry_default') if boundary=='Outdoors' else 'non_outdoor_boundary',
            sky_view_basis=declared_sky.source_basis.model_dump(mode='json') if declared_sky is not None and boundary=='Outdoors' else None))
    if c5_audit:
        solar['fixed_obstacle_audit']=dict(method=penb_solar_shading.METHOD,planes=c5_audit,
            PV_and_opaque_irradiance_unchanged=True,reference_receives_same_fixed_plane=True,
            reference_manual_control_input='after_fixed_obstacles_before_active_blind')
    external_neighbour_audit=None;external_neighbour_raw={}
    if config.external_unconditioned_neighbours is not None:
        from .penb_unconditioned_main import apply_actual as apply_unconditioned
        external_neighbour_raw=dict(zones=zone_data)
        external_neighbour_audit=apply_unconditioned(external_neighbour_raw,envelope,config.external_unconditioned_neighbours,config.thermal_bridge_delta_u)
    actual_bridge_inventory=None
    if config.detailed_thermal_bridges is not None:
        from .penb_thermal_bridge_inventory import bind as bind_bridges
        actual_bridge_inventory=bind_bridges(config.detailed_thermal_bridges,envelope,set(by_id),constructions=config.constructions)
        for zid,conductance in actual_bridge_inventory['conductance_by_zone_w_k'].items():
            by_id[zid]['thermal_bridges_w_k']=conductance
            by_id[zid]['thermal_bridges_basis']=config.detailed_thermal_bridges.model_dimension_convention_basis.model_dump(mode='json')
    partitions=[];partition_constructions={}
    for key,size in shared.items():
        if size<=1e-9:continue
        if config.constructions[key[2]].glazing_u_input is not None:
            raise ValueError('Doložené U venkovního okna pro daný sklon nelze použít pro vnitřní příčku.')
        a,b,mat=key;m=config.constructions[mat];opening=penb_surface_assignments.kind(mat,m) in ['window','door'];r=1/m.u_w_m2k-(.17 if opening else 2/7.63)
        if r<=0:raise ValueError('Nekladný odpor vnitřní konstrukce '+mat)
        partition_constructions['p_'+digest(key)[:18]]=mat
        partitions.append(dict(id='p_'+digest(key)[:18],zone_a=a,zone_b=b,kind='window' if opening else 'opaque',area_m2=size,resistance_m2k_w=r,
            capacity_j_m2k=0 if opening else m.capacity_j_m2k,mass_class=m.mass_class,hci_a_w_m2k=2.5,hri_a_w_m2k=5.13,hci_b_w_m2k=2.5,hri_b_w_m2k=5.13,source_basis=working_basis))
    air_links=[dict(id='air_'+digest(key)[:18],zone_a=key[0],zone_b=key[1],flow_m3_h=config.stair_mixing_air_changes*min(room_volume(doc,rooms[z]) for z in key),
        air_capacity_wh_m3k=air_capacity,source_basis=working_basis) for key in air]
    masses=[]
    for i,m in enumerate(audit.get('source_cell_internal_mass',(doc.zoning or {}).get('internal_mass',[]))):
        zid=m.get('zone_id')
        if zid not in rooms:continue
        cm=config.constructions['internal']
        partition_constructions['mass_'+str(i)]='internal'
        masses.append(dict(id='mass_'+str(i),zone_a=zid,zone_b=zid,area_m2=m['area_one_side_m2'],resistance_m2k_w=1/cm.u_w_m2k-2/7.63,
            capacity_j_m2k=cm.capacity_j_m2k,mass_class=cm.mass_class,hci_a_w_m2k=2.5,hri_a_w_m2k=5.13,hci_b_w_m2k=2.5,hri_b_w_m2k=5.13,source_basis=working_basis))
    actual_raw=dict(name=doc.name,method='EPB-Center-3.00-coupled-research',scope='coupled_zones_shared_partitions',
        source_basis=geometry_basis,zones=zone_data,partitions=partitions,air_links=air_links,internal_masses=masses,partition_coupling=config.zone_coupling,surface_boundary_iteration=config.surface_boundary_iteration,
        directed_airflow=config.directed_airflow)
    if external_neighbour_audit is not None:
        actual_raw['external_unconditioned']=external_neighbour_raw['external_unconditioned']
    from . import penb_window_shutters
    window_control_audit=penb_window_shutters.prepare_project(actual_raw['zones'],envelope,config.constructions)
    explicit_inventory_audit={}
    actual_inventories=(config.internal_mass_inventories_by_role or {}).get('actual',{})
    if actual_inventories:
        actual_raw,explicit_inventory_audit=penb_reference_mass_inventory.apply_to_case(actual_raw,actual_inventories)
        for zid,audit_row in explicit_inventory_audit.items():
            declared=config.zones[zid].internal_capacity
            if declared is not None and not math.isclose(declared.capacity_j_m2k,audit_row['environment_areal_capacity_j_m2k'],rel_tol=0,abs_tol=1e-8):
                raise ValueError('Declared internal aggregate contradicts its explicit physical mass inventory.')
    numerical_domains=(config.numerical_ground_domains_by_role or {}).get('actual',{})
    if numerical_domains:
        from . import penb_ground_numerical_domain
        ground_zones={e['zone_id'] for e in envelope if e['boundary']=='Ground'}
        if set(numerical_domains)!=ground_zones:raise ValueError('Numerické zemní domény musejí pokrýt všechny aktuální zemní zóny.')
        penb_ground_numerical_domain.apply_raw(actual_raw['zones'],envelope,numerical_domains,
            declared_u={e['id']:e['u_w_m2k'] for e in envelope})
    actual_packages=(config.ground_property_packages_by_role or {}).get('actual',{})
    for zone in actual_raw['zones']:
        if zone['id'] in actual_packages:
            zone['ground_source_packages']=[p.model_dump(mode='json') for p in actual_packages[zone['id']]]
    actual=epb_building.Building.model_validate(actual_raw)
    if fitouts:
        from . import penb_active_moisture_network, penb_fitout_moisture_network
        humidity_zones=penb_fitout_humidity.selected(config)
        active_humidity=penb_fitout_humidity.active_zones(config)
        independent={zid:row for zid,row in humidity_zones.items() if zid not in active_humidity}
        passive=penb_fitout_moisture_network.passive_designs(independent)
        possible_ahu = active_humidity.keys() | {zid for zid,use in config.zones.items()
            if use.mechanical_ventilation and zid not in independent and zid not in passive}
        connected = penb_active_moisture_network.connected_rooms(possible_ahu,
            penb_active_moisture_network.graph(actual)[3]) if independent else set()
        delegated = independent.keys() & connected
        if possible_ahu:
            delegated.update(zid for zid in independent if config.zones[zid].pressure_infiltration is not None)
        if delegated:
            services['fitout_humidity_active_graph_required_zone_ids']=sorted(delegated)
        humidity_network=penb_fitout_moisture_network.bind(config,actual,
            {zid:row for zid,row in independent.items() if zid not in delegated})
        if humidity_network is not None:
            services['fitout_humidity_network']=humidity_network
    if config.heating_emission is not None:
        from . import penb_emission_main
        penb_emission_main.prepare_request(actual,config)
    if config.heating_emissions_by_zone is not None:
        from . import penb_emission_network
        penb_emission_network.prepare(actual,config)
    area_used=config.energy_reference_area_m2 or sum(q['area_m2'] for q in quantities if q['conditioned'])
    if area_used<=0:raise ValueError('Chybí kladná plocha upravovaných zón.')
    reference_elements=[dict(id=e['id'],source_ids=e['source_ids'],element_kind=e['construction_kind'],boundary=('IndirectGround' if e.get('physical_boundary_category')=='ceiling_above_unheated_basement' else e['boundary']),zone_id=e['zone_id'],area_m2=e['area_m2'],
        tilt_deg=e['tilt_deg'],exact_source_tilts_deg=[exact_tilts[s] for s in e['source_ids']],
        **(dict(curtain_wall_id=e['curtain_wall']['id'],curtain_wall_part=e['curtain_wall']['part_kind']) if 'curtain_wall' in e else {}),
        **({key:e[key] for key in ('external_unconditioned_id','adjacent','interface_source_basis')} if e['boundary']=='ExternalUnconditioned' else
            {key:e[key] for key in ('adjacent','interface_source_basis')} if e.get('physical_boundary_category')=='ceiling_above_unheated_basement' else {})) for e in envelope]
    shared_sources={'p_'+digest(key)[:18]:sources[key] for key in shared}
    for p in partitions+masses:
        ids=shared_sources.get(p['id'],[])
        reference_elements.append(dict(id=p['id'],source_ids=ids,
            element_kind=penb_surface_assignments.kind(partition_constructions[p['id']],config.constructions[partition_constructions[p['id']]]),
            boundary='Internal',zone_a=p['zone_a'],zone_b=p['zone_b'],area_m2=p['area_m2'],exact_source_tilts_deg=[exact_tilts[s] for s in ids]))
    retained_partitions=set()
    if config.reference_selection_policy=='source_checked_geometry':
        from .penb_reference_calculation import unconditioned_partition_ids,unconditioned_zones
        _,unconditioned=unconditioned_zones(actual,quantities)
        retained_partitions=unconditioned_partition_ids(reference_elements,unconditioned)
        for element in reference_elements:
            if element['id'] in retained_partitions:
                element['reference_selection_required']=False
    if config.reference_selections and set(config.reference_selections)-retained_partitions!={e['id'] for e in reference_elements}-retained_partitions:
        raise ValueError('Výběry referenčních hodnot musí pokrýt všechna použitelná ID preview.reference_elements a žádné neznámé ID.')
    compiled=dict(actual=actual,services=services,partition_constructions=partition_constructions,reference_elements=reference_elements,geometry_audit=audit,geometry_xml=exchange['xml'],envelope=envelope,quantities=quantities,
        air_properties_audit=dict(**air_properties,applied_zone_ids=[z.id for z in actual.zones],
            generated_air_link_count=len(actual.air_links),
            directed_airflow=dict(present=config.directed_airflow is not None,
                declared_air_capacity_wh_m3k=config.directed_airflow.air_capacity_wh_m3k if config.directed_airflow is not None else None,
                consistency_checked=config.air_properties is not None and config.directed_airflow is not None,
                declared_coefficient_overwritten=False),
            pressure_infiltration_zone_ids=[z for z,u in config.zones.items() if u.pressure_infiltration is not None],
            separate_pressure_network_unchanged=True),
        hvac_gain_fraction_audit={z:dict(heating_convective_fraction=u.heating_convective_fraction,cooling_convective_fraction=u.cooling_convective_fraction,
            source_basis=u.hvac_gain_fraction_basis.model_dump(mode='json') if u.hvac_gain_fraction_basis else None,
            default_source='ISO52016-1 B.11; documented in Energie2026.11 help1019–1021;40% to air,60% to surfaces',
            full_national_reference_approval=False) for z,u in config.zones.items()},
        glazing_u_audit={key:penb_glazing_inclination.calculate(model.glazing_u_input) for key,model in config.constructions.items() if model.glazing_u_input is not None},
        energy_reference_area_m2=area_used,energy_reference_area_verified=False,energy_reference_area_provided=config.energy_reference_area_m2 is not None,
        solar={k:v for k,v in solar.items() if k!='planes'},plane_definitions=planes,
        ground_model=(dict(method='ISO-13370:2017-basement',scope='One physical heated basement, separate floor/wall periodic terms, no duplicated perimeter',basements={key:penb_ground_basement.calculate(g) for key,g in config.ground_basements.items()}) if config.ground_basements else dict(method='ISO-13370:2017-slab-annex-E',scope='One uniform whole slab allocated among its perimeter/central rooms; zero annual indoor amplitude and zero separate perimeter bridge',
            rooms={key:epb_ground.calculate(value) for key,value in normative_ground.items()}) if config.ground_assemblies else dict(method=next(iter({g.method for g in config.ground_slabs.values()})) if len({g.method for g in config.ground_slabs.values()})==1 else 'ISO-13370:2017-whole-slabs',scope='One complete uniform physical slab per thermal zone; each slab declares its own edge-insulation method; no Annex E multi-room allocation',
            slabs={key:epb_ground.calculate(value) for key,value in config.ground_slabs.items()}) if config.ground_slabs else
            dict(method='harmonic-undisturbed-plus-one-dimensional-resistance-research',monthly_temperature_c=ground,soil_depth_m=depth)),
        lighting_audit=lighting_audit,
        internal_gain_fraction_audit=internal_gain_audit,
        internal_capacity_audit={z:dict(**u.internal_capacity.model_dump(mode='json'),air_node_capacity_j_k=area(rooms[z])*u.internal_capacity.capacity_j_m2k,
            exterior_capacities_scaled=False) for z,u in config.zones.items() if u.internal_capacity is not None},
        source_basis=working_basis,node_count=len(zone_data)+sum(2 if p['kind']=='window' else 5 for p in partitions)+5*len(masses)+sum(2 if s.kind=='window' else 5 for z in actual.zones for s in z.surfaces))
    skylight_incidence = {key: values for key, values in solar['planes'].items() if key.startswith('projected_skylight_a')}
    if skylight_incidence:
        compiled['projected_skylight_incident_planes']=skylight_incidence
    if external_neighbour_audit is not None:
        compiled['external_unconditioned_input_audit']=external_neighbour_audit
    if numerical_domains:
        compiled['ground_model']=dict(method='ISO13370-source-numerical-ground-domain-1',
            scope='Source-owned physical nonuniform domains; no independent-room B or averaged layers',
            domains={z.id:penb_ground_numerical_domain.calculate(z) for z in actual.zones if z.id in numerical_domains})
    if explicit_inventory_audit:
        compiled['explicit_internal_mass_inventory_audit']=dict(actual=explicit_inventory_audit)
    if actual_bridge_inventory is not None:
        compiled['actual_thermal_bridge_inventory']=actual_bridge_inventory
    if window_control_audit:
        compiled['actual_window_shutter_audit']=window_control_audit
    if actual_packages:
        compiled['source_ground_property_package_audit']=dict(actual={z.id:penb_ground_property_package.build_for_zone(z,calculation_role='actual')['audit']
            for z in actual.zones if z.ground_source_packages is not None})

    from . import penb_useful_area_binding
    compiled['configuration_sha256']=digest(config.model_dump(mode='json'))
    from . import penb_refrigerated_envelope
    if penb_refrigerated_envelope.zones(config):
        compiled['refrigerated_envelope_audit']=penb_refrigerated_envelope.bind(config,compiled,doc)
        from . import penb_cold_store_floor
        floors=penb_cold_store_floor.bind_project(config,compiled,doc)
        if floors:
            physical=actual.model_dump(mode='json')
            penb_cold_store_floor.apply_role(physical,floors,'actual',config.thermal_bridge_delta_u)
            compiled['actual']=epb_building.Building.model_validate(physical)
            compiled['cold_store_floor_audit']=floors
    if config.coupled_thermal_bridges is not None:
        from .penb_bridge_coupling_project import bind_assessment
        bind_assessment(doc,config,compiled)
    from . import penb_ground_floor_requirement
    ground_floor_checks=penb_ground_floor_requirement.bind_project(config,compiled,doc)
    if ground_floor_checks:
        compiled['ground_floor_construction_checks']=ground_floor_checks
    if actual_bridge_inventory is not None and config.detailed_thermal_bridges.omitted_detail_ids:
        if config.envelope_design is None:
            raise ValueError('Vynechání tepelných vazeb vyžaduje návrhové okrajové podmínky pro úplný prostup obálky.')
        from .penb_assessment_calc import explicit_envelope_indicator
        from .penb_thermal_bridge_inventory import verify_omissions
        design_envelope=explicit_envelope_indicator(compiled,compiled['actual'],config)
        actual_bridge_inventory['omission_audit']=verify_omissions(actual_bridge_inventory,design_envelope)
    compiled['source_document_identity']=penb_useful_area_binding.document_identity(doc)
    compiled['useful_internal_area_binding']=penb_useful_area_binding.observe(doc,compiled)
    from . import penb_reference_area_binding
    compiled['energy_reference_area_binding']=penb_reference_area_binding.observe(doc,compiled,config)
    compiled['energy_reference_area_verified']=compiled['energy_reference_area_binding']['energy_reference_area_verified']
    if config.zone_coupling_basis is not None or config.surface_boundary_iteration is not None:
        from .penb_zone_method_report import prepare as zone_method_report
        compiled['zone_method_input_report']=zone_method_report(compiled['actual'],config.zone_coupling_basis)
    return compiled
