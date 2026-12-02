"""Split the saved draft sector at source-declared storey levels.

Preserves the exterior shell and canonical exterior apertures. The unheated
attic lower boundary is an explicit wall-top-derived working assumption.
This is a geometric export, not a validated multi-zone energy model.
"""
import copy
import hashlib
import json
import math
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np
from lxml import etree as E
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

from backend.penb_exchange import NS, SCHEMA, identifier, node, polygon
from backend.thermal_mesh import enclosure_audit, node_rings, vertices, vector_area, write_vertices

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'output/gbxml/hasicska-zbrojnice-vranov'
EVIDENCE=ROOT/'artifacts/vranov-gbxml-materials-2026-11-17'
N={'g':NS}


def coords(element):
    return np.array([[float(v.text) for v in p] for p in element.find('g:PlanarGeometry/g:PolyLoop',namespaces=N)])


def face_area(points):return float(np.linalg.norm(vector_area(np.asarray(points))))


def clip_z(points,low,high):
    out=[np.array(p,dtype=float) for p in points]
    for level,above in [(low,True),(high,False)]:
        if not math.isfinite(level):continue
        ring=[]
        for a,b in zip(out,out[1:]+out[:1]):
            ina=a[2]>=level-1e-9 if above else a[2]<=level+1e-9
            inb=b[2]>=level-1e-9 if above else b[2]<=level+1e-9
            if ina:ring.append(a)
            if ina!=inb:
                q=a+(b-a)*(level-a[2])/(b[2]-a[2]);q[2]=level;ring.append(q)
        out=[]
        for p in ring:
            if not out or np.linalg.norm(p-out[-1])>1e-8:out.append(p)
        if len(out)>1 and np.linalg.norm(out[0]-out[-1])<1e-8:out.pop()
        if len(out)<3:return []
    return np.array(out).tolist() if face_area(out)>1e-8 else []


def replace_polygon(element,points):
    for old in element.findall('g:PlanarGeometry',namespaces=N):element.remove(old)
    polygon(element,points)


def opening_inventory(tree):
    rows=defaultdict(float)
    for opening in tree.xpath('//g:Opening',namespaces=N):
        ident=opening.findtext('g:CADObjectId',namespaces=N) or opening.findtext('g:Name',namespaces=N)
        rows[ident]+=face_area(coords(opening))
    return dict(rows)


def main():
    snapshot=json.loads((EVIDENCE/'model-snapshot-r57.json').read_text())
    upper=[r for r in snapshot['thermal_zones'] if r['story']==1]
    levels={round(r['elevation'],6) for r in upper};ceilings={round(r['elevation']+r['height'],6) for r in upper}
    assert len(levels)==len(ceilings)==1
    floor_z=levels.pop();attic_z=ceilings.pop()
    assert floor_z==3.35 and attic_z==6.585
    tree=E.parse(str(OUT/'hasicska-zbrojnice-vranov-se-skladbami.gbxml'))
    root=tree.getroot();campus=tree.find('g:Campus',namespaces=N);building=campus.find('g:Building',namespaces=N)
    before_openings=opening_inventory(tree)
    external_types={'ExteriorWall','Roof','SlabOnGrade','ExposedFloor','UndergroundWall'}
    before_external_area=math.fsum(face_area(coords(s)) for s in campus.findall('g:Surface',namespaces=N) if s.get('surfaceType') in external_types)
    central_id=identifier('space','hz-central')
    central=next(s for s in building.findall('g:Space',namespaces=N) if s.get('id')==central_id)
    central_area=float(central.findtext('g:Area',namespaces=N))
    central_source=next(r for r in snapshot['rooms'] if r['id']=='hz-central')
    footprint=list(orient(Polygon(central_source['polygon']),sign=1).exterior.coords)[:-1]
    bands=[('central_1NP',0.,floor_z,'1. NP · prostřední část','storey_1NP'),
           ('central_2NP',floor_z,attic_z,'2. NP · prostřední část','storey_2NP'),
           ('central_attic',attic_z,float('inf'),'Nevytápěná nepřístupná půda','storey_attic')]
    for sid,lo,hi,label,storey in bands:
        space=node(building,'Space',id=sid,buildingStoreyIdRef=storey,**({'conditionType':'Unconditioned'} if sid=='central_attic' else {}))
        node(space,'Name',label)
        note=('Geometrický sektor, nikoli ověřená dispozice. Horní podlaha3,35 m podle uložené registrace scanu. '
              'Spodní hranice půdy6,585 m je pracovní odhad ze součtu horní podlahy3,35 m a převládající výšky stěn3,235 m; není zaměřený strop. '
              'Celý centrální půdorys je pracovně rozdělený; půdorysy jednotlivých místností se tím nepotvrzují.')
        node(space,'Description',note);node(space,'Area',f'{central_area:.6f}');node(space,'Volume','0')
    building.remove(central)
    for space in building.findall('g:Space',namespaces=N):
        if space.get('id') not in {x[0] for x in bands}:space.set('buildingStoreyIdRef','storey_1NP')
    for ident,label,height in [('storey_1NP','1. NP · přízemí',0),('storey_2NP','2. NP · horní podlaží prostřední části',floor_z),('storey_attic','Půda · nevytápěná, pracovní spodní hranice',attic_z)]:
        level=node(building,'BuildingStorey',id=ident);node(level,'Name',label);node(level,'Level',f'{height:.6f}',unit='Meters')
    # Split both sides of existing interfaces once, never duplicate the wall.
    for surface in list(campus.findall('g:Surface',namespaces=N)):
        adjacent=surface.findall('g:AdjacentSpaceId',namespaces=N)
        if not any(a.get('spaceIdRef')==central_id for a in adjacent):continue
        original=coords(surface);total=0.
        for sid,lo,hi,label,storey in bands:
            clipped=clip_z(original,lo,hi)
            if not clipped:continue
            total+=face_area(clipped)
            new=copy.deepcopy(surface);new.set('id',surface.get('id')+'_'+sid)
            name=new.find('g:Name',namespaces=N);name.text+='_'+sid
            for adj in new.findall('g:AdjacentSpaceId',namespaces=N):
                if adj.get('spaceIdRef')==central_id:adj.set('spaceIdRef',sid)
            replace_polygon(new,clipped)
            for op in list(new.findall('g:Opening',namespaces=N)):
                part=clip_z(coords(op),lo,hi)
                if not part:new.remove(op);continue
                op.set('id',op.get('id')+'_'+sid);replace_polygon(op,part)
            campus.append(new)
        assert abs(total-face_area(original))<1e-6
        campus.remove(surface)
    for number,(height,lower,upper_id) in enumerate([(floor_z,'central_1NP','central_2NP'),(attic_z,'central_2NP','central_attic')],1):
        conid='construction_level_interface_'+str(number)
        con=node(root,'Construction',id=conid,constructionIsSchematic='true')
        node(con,'Name','Mezipodlažní strop – skladba neznámá' if number==1 else 'Pracovní hranice půdy – skladba stropu neznámá')
        node(con,'Description','Geometrické rozhraní; materiál, U a tloušťka nejsou doložené. Panel SPIROLL z posudku plochých střech sem není automaticky přenesen.')
        face=node(campus,'Surface',id='surface_level_interface_'+str(number),surfaceType='InteriorFloor',constructionIdRef=conid,exposedToSun='false')
        node(face,'Name','Mezipodlažní rozhraní '+str(number));node(face,'Description',
            'Podlaha3,35 m z uložené registrace scanu; neměřená tloušťka stropu.' if number==1 else 'Půda: spodní hranice6,585 m je odhad z horních hran stěn; vyžaduje ověření.')
        node(face,'AdjacentSpaceId',spaceIdRef=lower);node(face,'AdjacentSpaceId',spaceIdRef=upper_id)
        polygon(face,[[x,y,height] for x,y in footprint])
    # Conform all adjacent surfaces at inserted level nodes.
    all_surfaces=campus.findall('g:Surface',namespaces=N);rings={}
    for surface in all_surfaces:
        rings[surface.get('id')]={};write_vertices(rings[surface.get('id')],coords(surface))
    node_rings(rings)
    for surface in all_surfaces:replace_polygon(surface,vertices(rings[surface.get('id')]))
    # Rebuild each actual shell from the shared surface book and verify it.
    shells=defaultdict(list);audit_faces={}
    for surface in all_surfaces:
        adjacent=[a.get('spaceIdRef') for a in surface.findall('g:AdjacentSpaceId',namespaces=N)]
        for i,spaceid in enumerate(adjacent):
            pts=coords(surface).tolist()
            if i==1:pts=pts[::-1]
            shells[spaceid].append(pts)
            f=dict(zone_name=spaceid,outside_boundary_condition='Surface' if len(adjacent)==2 else 'Outdoors',surface_type='Wall')
            if len(adjacent)==2:f['outside_boundary_condition_object']=surface.get('id')+'_'+adjacent[1-i]
            write_vertices(f,pts);audit_faces[surface.get('id')+'_'+spaceid]=f
    closure=enclosure_audit({'BuildingSurface:Detailed':audit_faces})
    if not closure['closed']:raise ValueError(json.dumps(closure))
    volumes={z['zone_id']:z['geometric_volume_m3'] for z in closure['zones']}
    for space in building.findall('g:Space',namespaces=N):
        ident=space.get('id')
        for old in space.findall('g:ShellGeometry',namespaces=N):space.remove(old)
        shell=node(node(space,'ShellGeometry',id='shell_'+ident,unit='Meters'),'ClosedShell')
        for pts in shells[ident]:
            loop=node(shell,'PolyLoop')
            for p in pts:
                cart=node(loop,'CartesianPoint')
                for v in p:node(cart,'Coordinate',f'{v:.6f}')
        space.find('g:Volume',namespaces=N).text=f'{volumes[ident]:.8f}'
    # Gross geometric floor area of the occupied sectors, not Czech reference area.
    original_floor=float(building.findtext('g:Area',namespaces=N));building.find('g:Area',namespaces=N).text=f'{original_floor+central_area:.6f}'
    description=building.find('g:Description',namespaces=N)
    description.text=('PRACOVNÍ GEOMETRICKÝ MODEL S PODLAŽÍMI, nikoli ověřený tepelný model. '
        'Dva jednopodlažní krajní bloky, prostřední1.NP a2.NP od3,35 m, samostatná nevytápěná půda s ODHADNUTOU spodní hranicí6,585 m. '
        'Vnější obálka zachovaná; všech9 vnějších oken a4 dveře podle aktuálního sjednoceného modelu. '
        'Tloušťka mezipodlažního stropu, přesná poloha stropu pod půdou a materiálové parametry zůstávají neurčené. '
        'Skladby střech a výplní jsou částečné; Building.Area je geometrická hrubá plocha bez půdy, nikoli ověřená energeticky vztažná plocha.')
    dest=OUT/'hasicska-zbrojnice-vranov-podlazi-a-skladby-v3.gbxml'
    dest.write_bytes(E.tostring(root,encoding='utf-8',xml_declaration=True,pretty_print=True))
    read=E.parse(str(dest));E.XMLSchema(E.parse(str(SCHEMA))).assertValid(read)
    after_openings=opening_inventory(read)
    assert set(before_openings)==set(after_openings) and len(after_openings)==13
    for k in before_openings:assert abs(before_openings[k]-after_openings[k])<2e-6,(k,before_openings[k],after_openings[k])
    after_external_area=math.fsum(face_area(coords(s)) for s in read.xpath('//g:Surface',namespaces=N) if s.get('surfaceType') in external_types)
    assert abs(after_external_area-before_external_area)<1e-6
    original_volume=sum(float(s.findtext('g:Volume',namespaces=N)) for s in E.parse(str(OUT/'hasicska-zbrojnice-vranov-se-skladbami.gbxml')).xpath('//g:Space',namespaces=N))
    assert abs(math.fsum(volumes.values())-original_volume)<1e-5
    ids=read.xpath('//@id');assert len(ids)==len(set(ids))
    for el in read.iter():
        for key,value in el.attrib.items():
            if key.endswith('IdRef'):assert value in ids,(key,value)
    # Read saved ClosedShell loops independently of the source surface compiler.
    actual={}
    for space in read.xpath('//g:Space',namespaces=N):
        for i,loop in enumerate(space.xpath('g:ShellGeometry/g:ClosedShell/g:PolyLoop',namespaces=N)):
            f=dict(zone_name=space.get('id'),outside_boundary_condition='Outdoors')
            write_vertices(f,[[float(v.text) for v in p] for p in loop]);actual[space.get('id')+'_'+str(i)]=f
    saved_closure=enclosure_audit({'BuildingSurface:Detailed':actual});assert saved_closure['closed']
    receipt=dict(version=3,source_project_revision=57,format='gbXML7.03',schema_valid=True,
        occupied_storeys=2,storey_records=3,geometric_spaces=5,unheated_attic=True,
        first_floor_level_m=floor_z,first_floor_basis='saved registered upper-floor scan; registration remains working',
        attic_floor_level_m=attic_z,attic_floor_basis='ESTIMATE from dominant upper scan wall tops, not a surveyed ceiling',
        exterior_windows=9,exterior_doors=4,source_opening_count=13,
        window_xml_pieces=len(read.xpath('//g:Opening[@windowTypeIdRef]',namespaces=N)),
        exterior_area_unchanged=True,total_volume_preserved=True,source_aperture_areas_preserved=True,
        original_volume_m3=original_volume,total_volume_m3=math.fsum(volumes.values()),
        enclosure=saved_closure,geometry_modified_in_live_project=False,
        interior_partition_layout_exported=False,valid_for_energy_simulation=False,
        sha256=hashlib.sha256(dest.read_bytes()).hexdigest())
    (OUT/'podlazi-kontrola-v3.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    (OUT/'PODLAZI-CTETE-ME-v3.txt').write_text(
        'Hasičská zbrojnice Vranov – pracovní gbXML v3\n\n'
        '1.NP: dvě krajní části a přízemí prostřední části.\n'
        '2.NP: prostřední část, podlaha3,35 m podle uloženého scanu.\n'
        'Nevytápěná půda: spodní hranice6,585 m je označený ODHAD podle horních stěn scanu, nikoli ověřený strop.\n'
        'Půdorysné rozdělení je po geometrických sektorech; úplné vnitřní příčky12 scanových zón nejsou přeneseny.\n'
        'Materiál ani tloušťka mezipodlažního stropu a stropu pod půdou nejsou známé.\n'
        '9 vnějších oken a4 dveře odpovídají uloženému sjednocenému modelu. Jedno okno je rozdělené mezi dva téměř přímé původní úseky fasády; CADObjectId zachovává jeho totožnost.\n'
        'Trojskla a plastové rámy mají přidělený popis, Uw/Ug/g zůstávají neznámé.\n'
        'Barevnost, balkónové zábradlí a fotorealistický vzhled nejsou standardním výstupem tohoto gbXML.\n'
        'Zkontrolováno schéma XML, uzavření5 objemů, zachování celkového objemu, vnější plochy a ploch všech13 zdrojových výplní.\n'
        'Jde o pracovní geometrii pro kontrolu importu, nikoli připravený energetický výpočet či PENB.\n')
    with zipfile.ZipFile(OUT/'hasicska-zbrojnice-vranov-podlazi-a-skladby-v3.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in [dest,OUT/'podlazi-kontrola-v3.json',OUT/'PODLAZI-CTETE-ME-v3.txt',OUT/'skladby-a-zdroje.json']:z.write(p,p.name)
    print(json.dumps({k:receipt[k] for k in ['schema_valid','occupied_storeys','geometric_spaces','exterior_windows','exterior_doors','total_volume_preserved']},ensure_ascii=False));print(dest)


if __name__=='__main__':main()
