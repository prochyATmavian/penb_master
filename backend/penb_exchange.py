"""Schema-validated geometry exchange. This is not a Czech calculation engine.

Reuse the tested surface compiler, never its operational materials, HVAC,
weather or schedules. Keep adjacent faces once, including doors and air links.
"""
import hashlib
import json
import math
from pathlib import Path

from lxml import etree as E

NS='http://www.gbxml.org/schema'
SCHEMA=Path(__file__).parent/'schemas/gbxml-7.03.xsd'


def node(parent,name,text=None,**attrs):
    el=E.SubElement(parent,'{'+NS+'}'+name,**{k:str(v) for k,v in attrs.items()})
    if text is not None:el.text=str(text)
    return el


def polygon(parent,points):
    loop=node(node(parent,'PlanarGeometry'),'PolyLoop')
    for point in points:
        p=node(loop,'CartesianPoint')
        for c in point:node(p,'Coordinate',f'{c:.6f}')


def identifier(prefix,raw):
    # XML ID lexical constraints and a disjoint namespace for every object type.
    return prefix+'_'+hashlib.sha256(raw.encode()).hexdigest()[:24]


def geometry_exchange(doc):
    from .geometry import validate,thermal_rooms,area,room_volume
    from .thermal_mesh import vertices,vector_area,enclosure_audit
    from .penb import value
    audit=dict(format='gbXML',version='7.03',scope='geometry_only',schema_valid=False,
        schema_source=json.loads(SCHEMA.with_suffix('.source.json').read_text()),
        external_dimensions_verified=False,vendor_import_verified=False,issued_penb=False,
        omitted=['operational_weather','operational_schedules','assumed_U_values','HVAC','DHW','PV','Czech_reference_building','ENEX'],
        warnings=['XML obsahuje analytické hranice modelu. Vnější rozměry, energeticky vztažnou plochu a převod ploch musí ověřit zpracovatel.',
                  'Konstrukce jsou pojmenované, bez automaticky převzatých pracovních U. Parametry PENB jsou zvlášť v input.json.',
                  'Schéma gbXML je ověřené; skutečný import v konkrétní verzi DEKSOFT/Energie dosud ověřený není.'])
    from . import gbxml_zones
    if gbxml_zones.active(doc):
        transfer=(value(doc,'boundaries') or {}).get('imported_gbxml_transfer')
        if transfer:
            from . import penb_gbxml_exchange
            try:
                return penb_gbxml_exchange.exchange(doc,doc.zoning['gbxml_geometry'],transfer,audit)
            except (ValueError, OSError, KeyError, TypeError, E.DocumentInvalid) as exc:
                audit['errors']=['Převod zdrojové geometrie: '+str(exc)]
                return dict(xml=None,audit=audit)
    check=validate(doc)
    if not check['valid']:
        audit['errors']=[e['message'] for e in check['errors']]
        return dict(xml=None,audit=audit)
    # Compile only to obtain the exact closed geometry. These neutral metadata
    # do not represent a climate dataset and are never written into the export.
    from .energy import epjson
    clone=doc.model_copy(deep=True);clone.site_context=None
    try:
        p,_=epjson(clone,resolved_weather=dict(latitude=0,longitude=0,elevation=0),apply_ground=False)
        closure=enclosure_audit(p)
    except ValueError as exc:
        audit['errors']=[str(exc)]
        return dict(xml=None,audit=audit)
    audit['enclosure']=closure
    if not closure['closed']:
        audit['errors']=['Analytická geometrie není uzavřená.']
        return dict(xml=None,audit=audit)
    root=E.Element('{'+NS+'}gbXML',nsmap={None:NS},temperatureUnit='C',lengthUnit='Meters',
        areaUnit='SquareMeters',volumeUnit='CubicMeters',useSIUnitsForResults='true',version='7.03')
    campus=node(root,'Campus',id='campus')
    loc=node(campus,'Location');node(loc,'Name',doc.name);node(loc,'ZipcodeOrPostalCode','')
    from .weather_selection import location
    known_location=location(doc)
    if known_location:
        node(loc,'Longitude',known_location['longitude']);node(loc,'Latitude',known_location['latitude'])
    geom=value(doc,'geometry') or {}
    north=geom.get('north_deg',(doc.site_context or {}).get('registration',{}).get('north_deg',doc.settings.north))
    node(loc,'CADModelAzimuth',north)
    building=node(campus,'Building',id='building',buildingType='Unknown')
    node(building,'Name',doc.name)
    node(building,'Description','Geometry exchange for professional review; not a PENB or a reference building.')
    rooms=thermal_rooms(doc)
    net=sum(area(r) for r in rooms)
    node(building,'Area',f'{net:.6f}')
    surfaces=p['BuildingSurface:Detailed'];openings=p['FenestrationSurface:Detailed']
    from . import energy_surfaces
    physical_opening_sources={}
    cell_geometry=None
    if energy_surfaces.enabled(doc):
        cell_geometry=energy_surfaces.compile_surfaces(doc)
        for face in cell_geometry['walls']:
            physical_opening_sources.update(face['opening_sources'])
    zone_map={r.id:identifier('space',r.id) for r in rooms}
    shell_volumes={z['zone_id']:z['geometric_volume_m3'] for z in closure['zones']}
    quantities=[]
    for r in rooms:
        from .zone_conditions import air_volume
        volume=air_volume(doc,r)
        space=node(building,'Space',id=zone_map[r.id],conditionType='Heated' if r.thermal_role=='conditioned' else 'Unconditioned')
        node(space,'Name',r.name);node(space,'Description','Area is internal floor area, not Czech energy reference area; Volume is analytical shell volume, not verified external volume. Source zone: '+r.id)
        node(space,'Area',f'{area(r):.6f}');node(space,'Volume',f'{shell_volumes[r.id]:.6f}')
        for kind,unit,v in [('FloorArea','SquareMeters',area(r)),('AirVolume','CubicMeters',volume)]:
            node(node(space,'AnalysisParameter',parameterType=kind,unit=unit),'ParameterValue',f'{v:.6f}')
        quantities.append(dict(zone_id=r.id,internal_floor_area_m2=area(r),air_volume_m3=volume,analytical_shell_volume_m3=shell_volumes[r.id],external_floor_area_m2=None,external_volume_m3=None))
        # ClosedShell uses actual roof/floor/stair boundaries from the compiler.
        shell=node(space,'ShellGeometry',id=identifier('shell',r.id),unit='Meters')
        closed=node(shell,'ClosedShell')
        for face in surfaces.values():
            if face['zone_name']!=r.id:continue
            loop=node(closed,'PolyLoop')
            for point in vertices(face):
                c=node(loop,'CartesianPoint')
                for v in point:node(c,'Coordinate',f'{v:.6f}')
    used=set();mapping=[];opening_count=0;opening_map=[]
    construction_ids={f['construction_name']:identifier('construction',f['construction_name']) for f in surfaces.values()}
    for sid,f in surfaces.items():
        if sid in used:continue
        used.add(sid);boundary=f['outside_boundary_condition'];peer=f.get('outside_boundary_condition_object') if boundary=='Surface' else None
        if peer:
            if peer not in surfaces:raise ValueError('Chybí protější tepelná plocha '+peer)
            used.add(peer)
        kind=f['surface_type'];construction=f['construction_name']
        is_air=construction in p.get('Construction:AirBoundary',{})
        if is_air:stype='Air'
        elif peer:stype='InteriorWall' if kind=='Wall' else 'InteriorFloor'
        elif boundary=='Ground':stype='UndergroundWall' if kind=='Wall' else 'SlabOnGrade'
        elif boundary=='Adiabatic':stype='InteriorWall' if kind=='Wall' else 'InteriorFloor'
        else:stype={'Wall':'ExteriorWall','Roof':'Roof','Ceiling':'Ceiling','Floor':'ExposedFloor'}[kind]
        s=node(campus,'Surface',id=identifier('surface',sid),surfaceType=stype,constructionIdRef=construction_ids[construction],exposedToSun=str(boundary=='Outdoors').lower())
        node(s,'Name',sid);node(s,'Description','Source boundary: '+boundary+'; construction assignment requires review.')
        node(s,'AdjacentSpaceId',spaceIdRef=zone_map[f['zone_name']])
        if peer:node(s,'AdjacentSpaceId',spaceIdRef=zone_map[surfaces[peer]['zone_name']])
        polygon(s,vertices(f))
        opening_area=0
        for oid,o in openings.items():
            if o['building_surface_name']!=sid:continue
            op=node(s,'Opening',id=identifier('opening',oid),openingType='FixedWindow' if o['surface_type']=='Window' else 'NonSlidingDoor',coordinatesAbsolute='true')
            node(op,'Name',oid)
            pts=[[o[f'vertex_{i}_{c}_coordinate'] for c in 'xyz'] for i in range(1,o['number_of_vertices']+1)]
            polygon(op,pts);opening_count+=1
            import numpy as np
            oa=float(np.linalg.norm(vector_area(np.array(pts))));opening_area+=oa
            row=dict(source_opening=oid,gbxml_id=op.get('id'),parent_surface=sid,peer_opening=o.get('outside_boundary_condition_object'),kind=o['surface_type'],area_m2=oa)
            opening_construction=o['construction_name']
            if opening_construction.startswith('source-'):
                source_id=opening_construction[7:]
                if source_id not in (doc.construction_inputs or {}).get('types',{}):
                    raise ValueError('Výplň odkazuje na neexistující zdrojovou konstrukci: '+opening_construction)
                row.update(source_construction_id=source_id,source_construction_name=opening_construction)
            if oid in physical_opening_sources:
                row['original_opening_ids']=sorted({physical_opening_sources[k] for k in
                    (oid,o.get('outside_boundary_condition_object')) if k in physical_opening_sources})
            opening_map.append(row)
        gross=math.sqrt(sum(v*v for v in vector_area(vertices(f))))
        # The geometry compiler names typed materials source-<catalogue-id>.
        # Keep that identity separately from the physical role used by the
        # assessment solver. Native AirBoundary is a port, never an opaque U.
        source_id=construction[7:] if construction.startswith('source-') else None
        source_type=(doc.construction_inputs or {}).get('types',{}).get(source_id) if source_id else None
        role='open-passage' if is_air else source_type['kind'] if source_type else construction
        row=dict(source_surface=sid,peer_surface=peer,space_ids=[f['zone_name']]+([surfaces[peer]['zone_name']] if peer else []),gbxml_id=s.get('id'),boundary=boundary,construction=role,gross_area_m2=gross,opening_area_m2=opening_area,opaque_area_m2=gross-opening_area)
        if source_id:
            if source_type is None:raise ValueError('Geometrie odkazuje na neexistující zdrojovou konstrukci: '+construction)
            row.update(source_construction_id=source_id,source_construction_name=construction)
        if is_air:
            row.update(source_construction_name=construction,air_exchange_ach=p['Construction:AirBoundary'][construction].get('simple_mixing_air_changes_per_hour'))
        mapping.append(row)
    for name,cid in construction_ids.items():
        c=node(root,'Construction',id=cid,constructionIsSchematic='true')
        node(c,'Name','UNASSIGNED: '+name)
        node(c,'Description','No operational default U exported. Use reviewed PENB construction specification from input.json.')
    parser=E.XMLParser(resolve_entities=False,no_network=True)
    schema=E.XMLSchema(E.parse(str(SCHEMA),parser))
    xml=E.tostring(root,encoding='utf-8',xml_declaration=True,pretty_print=True)
    schema.assertValid(E.fromstring(xml,parser))
    ids={x.get('id') for x in root.iter() if x.get('id')}
    for el in root.iter():
        for key,ref in el.attrib.items():
            if key.endswith('IdRef') and ref not in ids:raise ValueError('Neplatný odkaz gbXML: '+ref)
    audit.update(schema_valid=True,space_count=len(rooms),surface_count=len(mapping),opening_count=opening_count,
        paired_source_surfaces=sum(bool(x['peer_surface']) for x in mapping),source_surface_count=len(surfaces),
        internal_floor_area_m2=net,declared_energy_reference_area=value(doc,'reference_area'),
        model_north_deg=north,space_map=zone_map,zone_quantities=quantities,surfaces=mapping,openings=opening_map,xml_sha256=hashlib.sha256(xml).hexdigest())
    if cell_geometry is not None and doc.thermal_roof:
        audit['source_cell_internal_mass']=cell_geometry['internal_mass']
        audit['cell_boundary_compiler']=cell_geometry['version']
    return dict(xml=xml.decode(),audit=audit)
