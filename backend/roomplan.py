"""Import measured RoomPlan boundaries and parent-linked internal surfaces.

A scan can describe a whole storey. Interior doors must not be snapped to its
outer floor ring. Keep their measured geometry for review and future zoning.
"""
import math
import numpy as np
from shapely.geometry import Polygon,Point,LineString
from shapely.ops import triangulate
from .geometry import surface_vertices
from .models import Room,Opening


def zup(vertices):
    return [[float(p[0]),float(-p[2]),float(p[1])] for p in vertices]


def import_scan(raw):
    items=raw.get('rooms') or [raw]
    if not isinstance(items,list) or not 1<=len(items)<=20:
        raise ValueError('RoomPlan musí obsahovat 1–20 skenů.')
    rooms=[];report=dict(version=1,issues=[],interior_features=[],source_surfaces=[],scans=[],zoning='one zone per source floor polygon; internal partitions preserved as measured source geometry')
    labels={'livingRoom':'Obývací prostor','diningRoom':'Jídelna','kitchen':'Kuchyň','bedroom':'Ložnice','bathroom':'Koupelna','office':'Pracovna'}
    for i,item in enumerate(items):
        walls=item.get('walls',[])
        if not walls or len(item.get('floors',[]))!=1:
            raise ValueError('Každý scan vyžaduje stěny a jeden souvislý podlahový polygon.')
        floor=surface_vertices(item['floors'][0]);ys=[float(p[1]) for p in floor]
        if max(ys)-min(ys)>.03:
            raise ValueError('Podlaha není vodorovná nebo používá jinou souřadnicovou konvenci než Apple Y-up.')
        points=[(round(float(p[0]),5),round(float(-p[2]),5)) for p in floor];poly=Polygon(points)
        if not poly.is_valid or poly.area<.1:raise ValueError('RoomPlan obsahuje neplatný podlahový polygon.')
        if not poly.exterior.is_ccw:points.reverse()
        sections=list(dict.fromkeys(labels[s['label']] for s in item.get('sections',[]) if s.get('label') in labels))
        name=item.get('name') or (' / '.join(sections) if sections else f'Scan {i+1}')
        room=Room(id=f'room-{i+1}',name=name[:100],polygon=points,story=item.get('story'),origin='roomplan',
                  height=round(float(np.median([w['dimensions'][1] for w in walls])),4),elevation=round(min(ys),4),
                  notes=['Jedna pracovní tepelná zóna na podlahový polygon skenu; vnitřní příčky jsou zachované ve zdrojovém modelu. Výška je medián stěn, nikoli změřený rovný strop.'])
        if item.get('stairs') or any('stairs' in o.get('category',{}) for o in item.get('objects',[])):
            room.notes.append('Scan obsahuje schodiště; rovný strop a agregovaná zóna vyžadují kontrolu.')
        lines=[LineString([a,points[(k+1)%len(points)]]) for k,a in enumerate(points)]
        parents={w.get('identifier'):w for w in walls if w.get('identifier')}
        for kind,field in [('wall','walls'),('floor','floors')]:
            for index,surface in enumerate(item[field]):
                report['source_surfaces'].append(dict(room_id=room.id,kind=kind,source_identifier=surface.get('identifier'),vertices=zup(surface_vertices(surface))))
        heights=[float(w['dimensions'][1]) for w in walls]
        if max(heights)-min(heights)>.03:
            room.notes.append(f'Naměřené výšky stěn {min(heights):.2f}–{max(heights):.2f} m se liší; medián {room.height:.2f} m je zjednodušení.')
        bases=[float(min(p[1] for p in surface_vertices(w))) for w in walls]
        difference=abs(float(np.median(bases))-room.elevation)
        if difference>.03:room.notes.append(f'Podlaha a medián spodních hran stěn se liší o {difference:.3f} m; hodnoty jsou zachované.')
        for kind,field in [('window','windows'),('door','doors'),('passage','openings')]:
            for j,opening in enumerate(item.get(field,[])):
                oid=f'{room.id}-{kind}-{j+1}';vertices=surface_vertices(opening);center=np.mean(vertices,axis=0);q=Point(float(center[0]),float(-center[2]))
                distances=[line.distance(q) for line in lines];k=int(np.argmin(distances));distance=distances[k]
                width,height=map(float,opening['dimensions'][:2]);parent=parents.get(opening.get('parentIdentifier'))
                feature=dict(id=oid,room_id=room.id,kind=kind,source_identifier=opening.get('identifier'),parent_identifier=opening.get('parentIdentifier'),
                             vertices=zup(vertices),width_m=width,height_m=height,confidence=opening.get('confidence'),distance_to_perimeter_m=float(distance))
                parent_valid=False
                if parent:
                    pv=np.asarray(surface_vertices(parent));matrix=np.asarray(parent['transform'],float).reshape(4,4,order='F');normal=matrix[:3,2]
                    parent_distance=abs(float((center-pv.mean(0))@normal/np.linalg.norm(normal)))
                    local=np.linalg.solve(matrix,np.r_[center,1.])
                    parent_valid=parent_distance<=.05 and abs(local[0])+width/2<=float(parent['dimensions'][0])/2+.1 and abs(local[1])+height/2<=float(parent['dimensions'][1])/2+.1
                    feature['parent_plane_distance_m']=parent_distance
                # Only parent-linked apertures inside the floor can be internal.
                # A detached opening is retained as unresolved, never projected metres away.
                if distance>.25 and parent_valid and poly.buffer(.02).covers(q):
                    feature['status']='internal-source-feature'
                    if height<.2:
                        feature['review_flags']=['Velmi malá výška otvoru; může jít o artefakt skenu. Zdroj je zachovaný, fyzický průchod není potvrzen.']
                        room.notes.append(f'{oid}: naměřená výška {height*1000:.1f} mm; možný artefakt, ověřit před vnitřním zónováním.')
                    report['interior_features'].append(feature)
                    continue
                offset=lines[k].project(q)-width/2;sill=float(min(p[1] for p in vertices))-room.elevation
                reason=None
                if distance>.25:reason='Otvor je daleko od obvodu a nemá ověřenou vazbu na vnitřní stěnu.'
                elif kind=='passage':reason='Obecný průchod vyžaduje rozhodnutí o typu energetické hranice.'
                elif offset<-.02 or offset+width>lines[k].length+.02:reason='Otvor přesahuje hranu podlahového polygonu.'
                elif sill<-.02 or sill+height>room.height+.02:reason='Otvor se nevejde do zjednodušené výšky této zóny.'
                if reason:
                    report['issues'].append(dict(**feature,status='unresolved',message=reason,candidate_wall=k))
                    continue
                # Preserve small measured inconsistencies as validation errors,
                # never resize an opening to force energy readiness.
                room.openings.append(Opening(id=oid,kind=kind,wall=k,offset=max(0,offset),width=width,height=height,sill=max(0,sill)))
                if distance>.02 or offset<0 or sill<0:
                    room.notes.append(f'{oid}: projekce na obvod {distance:.3f} m; zkontrolovat umístění.')
                if opening.get('confidence') and 'low' in opening['confidence']:
                    room.notes.append(f'{oid}: RoomPlan označuje nízkou jistotu detekce; ověřit podle fotografií.')
        internal=sum(f['room_id']==room.id for f in report['interior_features'])
        if internal:room.notes.append(f'{internal} vnitřních otvorů zachováno u zdrojových příček; nejsou otvory ve vnějším obvodu agregované zóny.')
        report['scans'].append(dict(room_id=room.id,story=room.story,wall_count=len(walls),internal_features=internal,section_labels=sections,
                                    min_wall_height_m=min(heights),max_wall_height_m=max(heights)))
        rooms.append(room)
    report['unresolved_count']=len(report['issues'])
    return rooms,report


def write_reference(raw,path):
    """OBJ of measured wall/floor surfaces, not an inferred building exterior."""
    lines=['# RoomPlan measured surfaces; original XYZ converted from Y-up to Z-up.'];offset=0
    for ri,item in enumerate(raw.get('rooms') or [raw]):
        for kind in ('walls','floors'):
            for si,surface in enumerate(item.get(kind,[])):
                vertices=zup(surface_vertices(surface));lines.append(f'o scan_{ri+1}_{kind}_{si+1}')
                if kind=='floors':
                    poly=Polygon([p[:2] for p in vertices]);faces=[]
                    # Triangulate concave measured floor without bridging its notches.
                    for triangle in triangulate(poly):
                        if poly.covers(triangle):faces.append([[float(x),float(y),vertices[0][2]] for x,y in list(triangle.exterior.coords)[:3]])
                else:faces=[[vertices[0],vertices[j],vertices[j+1]] for j in range(1,len(vertices)-1)]
                for face in faces:
                    lines.extend('v '+' '.join(f'{v:.7f}' for v in p) for p in face);lines.append(f'f {offset+1} {offset+2} {offset+3}');offset+=3
    path.write_text('\n'.join(lines)+'\n')
