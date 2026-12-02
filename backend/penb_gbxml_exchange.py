"""Bind a declared thermal subdivision to its immutable, closed imported gbXML shells."""
import hashlib
import json
import math
from collections import defaultdict
from typing import Annotated, Literal
from pydantic import Field, StrictBool
from .models import Model

from lxml import etree as ET
import numpy as np
from shapely.geometry import Polygon

from . import store, thermal_mesh
from .penb_exchange import NS, SCHEMA, identifier

G = '{'+NS+'}'
THERMAL_NS = 'urn:rebuild:gbxml:thermal-transfers:1'
BOUNDARIES = {'outdoors':'Outdoors','soil_floor':'Ground','soil_wall':'Ground',
              'air':'Surface','shared':'Surface','adiabatic':'Adiabatic'}


Name = Annotated[str, Field(min_length=1, max_length=256)]

class TransferRow(Model):
    zones: list[Name] = Field(min_length=1, max_length=2)
    material: Name
    sources: list[Name] = Field(min_length=1, max_length=2)
    area: float = Field(gt=0, allow_inf_nan=False)
    az: float = Field(ge=0, le=360)
    tilt: float = Field(ge=0, le=180)
    boundary: Literal['outdoors','soil_floor','soil_wall','air','shared','adiabatic']
    estimated: StrictBool

class ImportedTransfer(Model):
    source_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    transfers: list[TransferRow] = Field(min_length=1, max_length=100000)
    estimated_boundary_note: str = Field(min_length=1, max_length=4000)
    solid_returns: dict[Name, dict[Name, Annotated[float, Field(gt=0, allow_inf_nan=False)]]] = Field(default_factory=dict, max_length=10000)


def _solid_returns(surfaces, imported, declared, codes):
    """Resolve one-sided strips at solid junctions without adding a second room shell."""
    allocation = declared.get('solid_returns') or {}
    if not allocation:
        return surfaces
    solid = imported.get('solid_interstorey') or {}
    if solid.get('analytical_source_sha256') != imported['export_sha256'] or solid.get('included_in_room_air_volume') is not False:
        raise ValueError('Rozdělení vazeb vyžaduje souvislou konstrukci vymezenou ve stejné zdrojové geometrii.')
    found = set()
    resolved = []
    for row in surfaces:
        key = row['source_surface']
        if key not in allocation:
            resolved.append(row)
            continue
        peers = allocation[key]
        area = row['opaque_area_m2']
        if (row['boundary'] != 'Adiabatic' or len(row['space_ids']) != 1 or row['opening_area_m2']
                or not peers or not math.isclose(sum(peers.values()), area, rel_tol=1e-8, abs_tol=1e-7)):
            raise ValueError('Rozdělení nesouhlasí s plochou jednostranného neprůsvitného dílu '+key)
        owner = row['space_ids'][0]
        for peer, share in sorted(peers.items()):
            if peer not in codes or codes[peer] == owner or not math.isfinite(share) or share <= 0:
                raise ValueError('Neplatná sousední místnost nebo dílčí plocha '+key)
            resolved.append(dict(row, source_surface=identifier('junction', key+'|'+peer), source_junction=key,
                                 space_ids=[owner, codes[peer]], boundary='Surface', estimated=True,
                                 gross_area_m2=share, opaque_area_m2=share))
        found.add(key)
    if found != allocation.keys():
        raise ValueError('Rozdělení obsahuje plochu mimo aktuální převod gbXML.')
    return resolved


def _vertices(loop):
    pts=np.asarray([[float(c.text) for c in p.findall(G+'Coordinate')]
                    for p in loop.findall(G+'CartesianPoint')], dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 3 or len(pts)<3 or not np.isfinite(pts).all():
        raise ValueError('Neplatný polygon gbXML.')
    return pts


def _polygon(element):
    return _vertices(element.find(G+'PlanarGeometry/'+G+'PolyLoop'))


def _normal(pts):
    v=thermal_mesh.vector_area(pts)
    a=float(np.linalg.norm(v))
    if a<1e-9:
        raise ValueError('Degenerovaný polygon přenosu gbXML.')
    return a,np.asarray(v)/a


def _source(doc, imported, declared):
    sha=imported['export_sha256']
    if declared.get('source_sha256')!=sha:
        raise ValueError('Předpis tepelných přenosů neodpovídá aktuálnímu gbXML.')
    name='thermal-zones-'+sha[:16]+'.gbxml'
    if imported['export_file']!=name or (doc.building or {}).get('geometry_hash')!=imported['reference_building_sha256']:
        raise ValueError('Vnější model nebo odkaz na zdrojové gbXML se změnil.')
    if not math.isclose(imported['rotation_back_deg'],doc.site_context['registration']['rotation_deg'],abs_tol=1e-8):
        raise ValueError('Registrace zdrojového modelu se změnila.')
    if imported['source_frame']!='east-north-up':
        raise ValueError('Tento přenos vyžaduje ověřený souřadnicový systém východ–sever–nahoru.')
    raw=(store.DATA/'projects'/doc.id/'assets'/name).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=sha:
        raise ValueError('Neplatný otisk souboru geometrie.')
    root=ET.fromstring(raw,ET.XMLParser(resolve_entities=False,no_network=True))
    if not ET.XMLSchema(ET.parse(str(SCHEMA))).validate(root):
        raise ValueError('Zdrojová geometrie nevyhovuje schématu gbXML 7.03.')
    return root


def exchange(doc, imported, declared, audit):
    root=_source(doc,imported,declared)
    inputs={item['key']:item['value'] for item in doc.penb['inputs']}
    kinds={c['id']:c['kind'] for c in inputs['opaque']['constructions']}
    kinds.update({k:v['kind'] for k,v in inputs['opaque']['calculation']['constructions'].items()})
    rooms={r.id:r for r in doc.thermal_zones}
    codes={code:native for native,code in imported['space_codes'].items()}
    if set(codes.values())!=rooms.keys():
        raise ValueError('Změnila se množina místností zdrojového modelu.')
    xml_zones={};space_map={};quantities=[];shells={}
    for space in root.findall('.//'+G+'Space'):
        zone=codes[space.findtext(G+'Name').split(' · ')[0]]
        xml_zones[space.get('id')]=zone;space_map[zone]=space.get('id')
        space.set('conditionType','Heated' if rooms[zone].thermal_role=='conditioned' else 'Unconditioned')
        floor=float(space.findtext(G+'Area'));vol=float(space.findtext(G+'Volume'))
        quantities.append(dict(zone_id=zone,internal_floor_area_m2=floor,air_volume_m3=vol,
                               analytical_shell_volume_m3=vol,external_floor_area_m2=None,external_volume_m3=None))
        for n,loop in enumerate(space.findall(G+'ShellGeometry/'+G+'ClosedShell/'+G+'PolyLoop')):
            shell=dict(zone_name=zone,surface_type='Wall',outside_boundary_condition='Outdoors')
            thermal_mesh.write_vertices(shell,_vertices(loop));shells[f'{zone}:{n}']=shell
    closure=thermal_mesh.enclosure_audit({'BuildingSurface:Detailed':shells})
    if not closure['closed'] or set(space_map)!=rooms.keys():
        raise ValueError('Importované skořepiny nejsou uzavřeny nebo nepokrývají všechny místnosti.')
    elements={};owners={};parent={};geometry={};balance=defaultdict(float)
    for face in root.findall(G+'Campus/'+G+'Surface'):
        fid=face.get('id');elements[fid]=face
        face.find(G+'Name').text=fid
        owners[fid]=tuple(xml_zones[a.get('spaceIdRef')] for a in face.findall(G+'AdjacentSpaceId'))
        geometry[fid]=_polygon(face)
        for op in face.findall(G+'Opening'):
            oid=op.get('id');elements[oid]=op;parent[oid]=fid;geometry[oid]=_polygon(op)
    areas={k:_normal(v)[0] for k,v in geometry.items()}
    expected={fid:areas[fid] for fid in owners}
    rows=declared['transfers']
    if not rows or len(rows)>200000:
        raise ValueError('Chybí vymezené tepelné přenosy nebo překročen limit.')
    surfaces=[];openings=[];seen=set();source_balances=defaultdict(float)
    for n,tr in enumerate(rows):
        area=tr['area'];boundary=tr['boundary'];refs=tr['sources'];zones=[codes[z] for z in tr['zones']]
        if not math.isfinite(area) or area<=0 or boundary not in BOUNDARIES or not 1<=len(refs)<=2 or len(set(refs))!=len(refs) or not set(refs)<=elements.keys():
            raise ValueError('Neplatné zdroje či rozměry přenosu gbXML.')
        if len(set(zones))!=len(zones) or len(zones)!=(2 if boundary in ('air','shared') else 1):
            raise ValueError('Počet sousedů neodpovídá tepelné hranici.')
        oid=next((r for r in refs if r in parent),None)
        material=tr['material']
        if oid:
            if oid in seen or not math.isclose(area,areas[oid],abs_tol=1e-5):
                raise ValueError('Výplň byla zdvojena nebo má odlišnou plochu.')
            seen.add(oid)
            fid=next((r for r in refs if r in owners),parent[oid])
            original=parent[oid]
            if fid!=original:
                # Project onto the selected real host and verify containment before moving the aperture.
                target=geometry[fid];_,normal=_normal(target);op=elements[oid]
                pts=geometry[oid];offsets=(pts-target[0])@normal
                projected=pts-offsets[:,None]*normal
                axis=int(np.argmax(np.abs(normal)))
                if (not tr.get('estimated') or np.max(abs(offsets))>.5 or abs(_normal(pts)[1]@normal)<math.cos(math.radians(1))
                    or not Polygon(np.delete(target,axis,axis=1)).buffer(.001).covers(Polygon(np.delete(projected,axis,axis=1)))):
                    raise ValueError('Nová poloha otvoru neodpovídá jeho hostitelské ploše.')
                elements[fid].append(op)
                for point,p in zip(op.find(G+'PlanarGeometry/'+G+'PolyLoop'),projected,strict=True):
                    for c,v in zip(point,p,strict=True):c.text=f'{v:.9f}'
            ids=[fid]
            if material!=elements[oid].get('constructionIdRef','').removeprefix('construction_'):
                raise ValueError('Výplň má odlišnou zdrojovou konstrukci.')
        else:
            ids=refs;fid=ids[0]
            if len(ids)==2:
                p,q=(geometry[s] for s in ids);_,normal=_normal(p);_,opposite=_normal(q)
                axis=int(np.argmax(abs(normal)))
                available=Polygon(np.delete(p,axis,axis=1)).buffer(0).intersection(Polygon(np.delete(q,axis,axis=1)).buffer(0)).area
                if not tr.get('estimated') or normal@opposite>-.97 or area>available/abs(normal[axis])+.002:
                    raise ValueError('Mezizónové díly nemají odpovídající společný průmět.')
        if set(zones)!={z for s in ids for z in owners[s]}:
            raise ValueError('Přenos má odlišné zdrojové místnosti.')
        for s in ids:source_balances[s]+=area
        for z in zones:balance[z]+=area
        pid=identifier('thermal',str(n)+'|'+'|'.join(refs))
        role='open-passage' if boundary=='air' else kinds.get(material)
        if not role and not oid:raise ValueError('Chybí fyzikální typ konstrukce '+material)
        row=dict(source_surface=pid,orientation_source=fid,source_ids=refs,peer_surface=None,
                 gbxml_id=fid,space_ids=zones,boundary=BOUNDARIES[boundary],
                 construction=role or 'wall',source_construction_id=material,
                 gross_area_m2=area,opaque_area_m2=0. if oid else area,
                 opening_area_m2=area if oid else 0.,estimated=bool(tr.get('estimated')))
        surfaces.append(row)
        if oid:
            op=elements[oid];kind='Window' if 'Window' in op.get('openingType','') else 'Door'
            openings.append(dict(source_opening=oid,original_opening_ids=[op.findtext(G+'CADObjectId') or oid],peer_opening=None,
                                 source_construction_id=material,gbxml_id=oid,parent_surface=pid,kind=kind,area_m2=area))
    residual={s:source_balances[s]-v for s,v in expected.items()}
    if seen!=parent.keys() or max(map(abs,residual.values()),default=0)>.002:
        raise ValueError('Přenos nepokrývá každou jednotlivou plochu a výplň zdrojové skořepiny.')
    surfaces = _solid_returns(surfaces, imported, declared, codes)
    extension=root.find(G+'aecXML')
    if extension is None:extension=ET.SubElement(root,G+'aecXML')
    extension_node=ET.SubElement(extension,'{'+THERMAL_NS+'}Transfers',sourceSHA256=imported['export_sha256'])
    extension_node.text=json.dumps(dict(surfaces=surfaces,openings=openings),ensure_ascii=False,separators=(',',':'),allow_nan=False)
    pv=(inputs.get('renewables') or {}).get('calculation',{}).get('pv') or {}
    if pv.get('array_planes'):
        from .penb_assessment_models import Photovoltaic
        system=Photovoltaic.model_validate(pv)
        arrays=ET.SubElement(extension,'{'+THERMAL_NS+'}PVArrays',sharedInverterKW=str(system.inverter_kw))
        audit['omitted'].remove('PV')
        audit['pv_array_planes']=[p.model_dump(mode='json') for p in system.array_planes]
        for plane in system.array_planes:
            ET.SubElement(arrays,'{'+THERMAL_NS+'}Plane',id=plane.id,capacityKWp=str(plane.capacity_kwp),
                          azimuthDeg=str(plane.azimuth_deg),tiltDeg=str(plane.tilt_deg),basis=plane.basis)
    ET.XMLSchema(ET.parse(str(SCHEMA))).assertValid(root)
    raw=ET.tostring(root,encoding='utf-8',xml_declaration=True)
    audit.update(schema_valid=True,enclosure=closure,xml_sha256=hashlib.sha256(raw).hexdigest(),
                 source_gbxml_sha256=imported['export_sha256'],space_count=len(rooms),source_surface_count=len(owners),
                 surface_count=len(surfaces),opening_count=len(openings),paired_source_surfaces=sum(len(f['space_ids'])==2 for f in surfaces),
                 internal_floor_area_m2=sum(q['internal_floor_area_m2'] for q in quantities),model_north_deg=0.,
                 space_map=space_map,zone_quantities=quantities,surfaces=surfaces,openings=openings,
                 transfer_source_residual_max_m2=max(map(abs,residual.values())),declared_energy_reference_area=inputs['reference_area'])
    return dict(xml=raw.decode(),audit=audit)
