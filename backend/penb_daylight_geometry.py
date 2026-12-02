"""Physical daylight boundaries, retaining partitions inside a thermal zone.

Thermal aggregation removes inner partitions from the heat boundary. It must
not remove them from optical transport. Recompile the immutable source cells
as separate spaces, pair each physical panel once, and subtract apertures
before a constrained triangulation. No whole-wall/glass overlap is emitted.
"""
import hashlib
from lxml import etree as E
import numpy as np
from shapely import constrained_delaunay_triangles
from shapely.geometry import Polygon,Point
from shapely.ops import unary_union
from . import penb_exchange,energy_surfaces
from .penb_daylight_radiance import digest,Scene,Face


def context(doc):
    doc=type(doc).model_validate_json(doc.model_dump_json())
    cells,owners=energy_surfaces.spatial_cells(doc)
    physical=doc.model_copy(deep=True);physical.thermal_zones=cells
    from . import thermal_zoning
    physical.zoning={**(physical.zoning or {}),'merge_groups':[],'base_zones':[],
        'composite_zones':[],'optical_source_cells':True,'kind':'derived-optical-source-cells',
        'source_signature':thermal_zoning.source_signature(physical)}
    result=penb_exchange.geometry_exchange(physical)
    if result['xml'] is None:
        raise ValueError('Optical geometry needs actual closed physical cells: '+'; '.join(result['audit'].get('errors',[])))
    audit=result['audit'];root=E.fromstring(result['xml'].encode());ns={'g':penb_exchange.NS}
    def vertices(el):
        return [[float(c.text) for c in p.findall('g:Coordinate',ns)]
            for p in el.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint',ns)]
    metadata={f['source_surface']:f for f in audit['surfaces']}
    opening_metadata={f['source_opening']:f for f in audit['openings']}
    faces=[];skipped=[]
    for el in root.findall('g:Campus/g:Surface',ns):
        sid=el.find('g:Name',ns).text;meta=metadata[sid]
        if meta['construction']=='open-passage':skipped.append(sid);continue
        openings=[]
        for op in el.findall('g:Opening',ns):
            oid=op.find('g:Name',ns).text
            openings.append(dict(id=oid,vertices=vertices(op),**{k:v for k,v in opening_metadata[oid].items() if k!='source_opening'}))
        faces.append(dict(id=sid,vertices=vertices(el),openings=openings,
            source_cell_ids=meta['space_ids'],logical_zone_ids=sorted({owners[z] for z in meta['space_ids']}),
            boundary=meta['boundary'],construction_hint=meta['construction'],
            gross_area_m2=meta['gross_area_m2'],opaque_area_m2=meta['opaque_area_m2']))
    cell_shells={}
    for space in root.findall('g:Campus/g:Building/g:Space',ns):
        sid=space.get('id');owner=next(k for k,v in audit['space_map'].items() if v==sid)
        cell_shells[owner]=[[[float(c.text) for c in p.findall('g:Coordinate',ns)] for p in loop.findall('g:CartesianPoint',ns)]
            for loop in space.findall('g:ShellGeometry/g:ClosedShell/g:PolyLoop',ns)]
    payload=dict(physical_gbxml_sha256=audit['xml_sha256'],source_cell_owners=owners,source_cell_shells=cell_shells,
        model_north_deg=audit['model_north_deg'],surfaces=faces,air_boundaries_not_material=skipped)
    return dict(**payload,geometry_source_sha256=digest(payload),
        source_cells=[r.model_dump(mode='json') for r in cells],
        thermal_merge_does_not_remove_physical_partitions=True,
        internal_shared_panels_once=True,can_issue=False)


def _net_pieces(vertices,openings):
    p=np.asarray(vertices,float);n=np.zeros(3)
    for a,b in zip(p,np.roll(p,-1,axis=0)):n+=np.cross(a,b)/2
    n/=np.linalg.norm(n);u=p[1]-p[0];u/=np.linalg.norm(u);v=np.cross(n,u)
    def plane(points):
        q=np.asarray(points,float)-p[0]
        if np.max(abs(q@n))>1e-6:raise ValueError('Aperture and actual opaque panel must lie in one plane.')
        return Polygon(np.column_stack((q@u,q@v)))
    whole=plane(vertices);holes=[plane(o['vertices']) for o in openings]
    if any(not whole.buffer(1e-7).covers(h) for h in holes):raise ValueError('A daylight opening lies outside its actual source panel.')
    if holes and abs(sum(h.area for h in holes)-unary_union(holes).area)>1e-7:
        raise ValueError('Overlapping physical optical apertures must be resolved, not counted twice.')
    net=whole.difference(unary_union(holes)) if holes else whole
    if net.is_empty:return [],0.
    triangles=constrained_delaunay_triangles(net)
    if abs(sum(t.area for t in triangles.geoms)-net.area)>1e-7:
        raise ArithmeticError('Constrained optical triangulation did not preserve the actual opaque net area.')
    pieces=[[(p[0]+x*u+y*v).tolist() for x,y in list(t.exterior.coords)[:-1]] for t in triangles.geoms]
    # GEOS may reverse triangle orientation. Material front/back belongs to
    # the original physical panel, not to a triangulation implementation.
    for tri in pieces:
        q=np.asarray(tri)
        if np.dot(np.cross(q[1]-q[0],q[2]-q[0]),n)<0:tri.reverse()
    return pieces,float(net.area)


def scene(source_context,materials,bindings,extra_faces,source_basis,net_basis):
    expected={s['id'] for s in source_context['surfaces']}|{o['id'] for s in source_context['surfaces'] for o in s['openings']}
    if set(bindings)!=expected:
        raise ValueError('Source optical material bindings must exactly cover every current physical opaque panel and aperture; missing='+str(sorted(expected-set(bindings)))+' extra='+str(sorted(set(bindings)-expected)))
    faces=[];areas=[]
    def append(sid,points,extra=''):
        b=bindings[sid]
        faces.append(Face(id='geom_'+hashlib.sha256((sid+extra).encode()).hexdigest()[:28],
            material=b.material,back_material=b.back_material,vertices=points,
            source_basis=b.source_basis,source_geometry_ids=[sid]))
    for s in source_context['surfaces']:
        pieces,net=_net_pieces(s['vertices'],s['openings'])
        if abs(net-s['opaque_area_m2'])>2e-5:
            raise ValueError('Optical net area differs from current physical source geometry: '+s['id'])
        for i,piece in enumerate(pieces):append(s['id'],piece,'_'+str(i))
        for o in s['openings']:append(o['id'],o['vertices'])
        areas.append(dict(source_surface=s['id'],opaque_area_m2=net,opaque_triangles=len(pieces),physical_openings=len(s['openings'])))
    faces.extend(extra_faces)
    return Scene(source_basis=source_basis,geometry_source_sha256=source_context['geometry_source_sha256'],
        coordinate_frame='project_model_xyz_m',model_north_deg=float(source_context['model_north_deg']),materials=materials,
        faces=faces,opaque_faces_are_net_of_glazing_basis=net_basis),areas


def check_point(source_context,zid,point):
    p=point.point_xyz_m
    own=[c for c in source_context['source_cells'] if source_context['source_cell_owners'][c['id']]==zid]
    candidates=[c for c in own if Polygon(c['polygon'],c['holes']).contains(Point(p[:2])) and c['elevation']<p[2]<c['elevation']+c['height']]
    if not candidates:raise ValueError('The lighting control point must be strictly inside an actual physical source cell of its assigned logical zone: '+zid)
    # Check the actual closed source-cell shell, including sloping/capped
    # roof, using a deterministic non-axis-aligned ray. Every source surface
    # is a simple source polygon; no bounding-box interior assumption.
    direction=np.array([.731,.423,.535]);direction/=np.linalg.norm(direction)
    origin=np.asarray(p,float);hits=[]
    cellids={c['id'] for c in candidates}
    for points in [points for cell in cellids for points in source_context['source_cell_shells'][cell]]:
        q=np.asarray(points,float);n=sum((np.cross(a,b) for a,b in zip(q,np.roll(q,-1,axis=0))),np.zeros(3))/2;den=n@direction
        if abs(den)<1e-10:continue
        distance=float(n@(q[0]-origin)/den)
        if distance<=1e-7:continue
        hit=origin+distance*direction;axis=int(np.argmax(abs(n)));keep=[i for i in range(3) if i!=axis]
        if Polygon(q[:,keep]).buffer(1e-9).covers(Point(hit[keep])):hits.append(distance)
    unique=[]
    for d in sorted(hits):
        if not unique or abs(d-unique[-1])>1e-6:unique.append(d)
    if len(unique)%2!=1:raise ValueError('Lighting point is outside the actual closed roof/cell shell; a prism bounding box is insufficient: '+zid)
