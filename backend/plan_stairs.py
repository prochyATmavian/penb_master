"""Reviewed vector-plan stair treads, extruded with measured floor-to-floor rise."""
import numpy as np
from shapely.geometry import Polygon,Point,LineString,box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union,polygonize
from shapely import set_precision,constrained_delaunay_triangles


def extract(page,bounds,cut_x):
    rect=box(*bounds);x0,y0,x1,y1=bounds;lines=[]
    def clamp(q):
        x,y=q
        for a in [x0,x1]:
            if abs(x-a)<.03:x=a
        for a in [y0,y1]:
            if abs(y-a)<.03:y=a
        return x,y
    for drawing in page.get_drawings():
        if drawing.get('color')!=(0.,0.,0.) or drawing.get('width')!=.5:continue
        for item in drawing['items']:
            if item[0]!='l':continue
            line=LineString([tuple(item[1]),tuple(item[2])]).intersection(rect)
            if line.geom_type!='LineString' or line.length<15:continue
            if all(rect.boundary.distance(Point(q))<.03 for q in [line.coords[0],line.coords[-1]]) and line.interpolate(.5,normalized=True).distance(rect.boundary)>.1:
                lines.append(LineString([clamp(line.coords[0]),clamp(line.coords[-1])]))
    # The graphic break interrupts one riser. Its restored line is an explicit
    # reviewed annotation, never an unnoticed automatic stair measurement.
    lines.append(LineString([(cut_x,y0),(cut_x,y1)]))
    cells=list(polygonize(unary_union([set_precision(x,.0001) for x in [rect.boundary,*lines]])))
    if abs(sum(c.area for c in cells)-rect.area)>.1:raise ValueError('Rozdělení stupňů nepokrývá vybraný obrys schodiště.')
    if not 8<=len(cells)<=30:raise ValueError('Výkres neposkytl věrohodný počet stupňů; ověřte obrys a grafickou značku řezu.')
    return [list(orient(p,sign=1).exterior.coords)[:-1] for p in sorted(cells,key=lambda p:p.centroid.x)]


def mesh(treads,lower,upper,thickness=.16):
    cells=[orient(Polygon(p),sign=1) for p in treads];n=len(cells);rise=(upper-lower)/(n+1)
    footprint=unary_union(cells)
    if not 8<=n<=30 or upper<=lower or not .08<=thickness<=.3 or any(not c.is_valid or c.area<1e-5 for c in cells) or footprint.geom_type!='Polygon' or abs(footprint.area-sum(c.area for c in cells))>1e-6:
        raise ValueError('Anotace stupňů musí tvořit jeden nepřekrývající se průběh mezi vzestupnými podlažími.')
    if any(a.boundary.intersection(b.boundary).length<1e-6 for a,b in zip(cells,cells[1:])):raise ValueError('Pořadí stupňů nenavazuje.')
    corners=list(footprint.minimum_rotated_rectangle.exterior.coords);lengths=[np.linalg.norm(np.array(a)-c) for a,c in zip(corners,corners[1:])];width=float(min(lengths));run=float(max(lengths))
    # Continuous underside, conservatively below the lowest incident tread.
    all_points=sorted({(round(x,8),round(y,8)) for c in cells for x,y in list(c.exterior.coords)[:-1]})
    top={q:[lower+(i+1)*rise for i,c in enumerate(cells) if c.boundary.distance(Point(q))<1e-7] for q in all_points}
    bottom={q:min(z)-thickness for q,z in top.items()};vertices=[];faces=[];lookup={}
    def vertex(x,y,z):
        q=tuple(round(float(v),8) for v in [x,y,z])
        if q not in lookup:lookup[q]=len(vertices);vertices.append(list(q))
        return lookup[q]
    def emit(points):
        ids=[vertex(*q) for q in points]
        if len(set(ids))<3:return
        v=np.array([vertices[i] for i in ids])
        if np.linalg.norm(np.cross(v[1]-v[0],v[2]-v[0]))>1e-10:faces.append(ids)
    def key(q):return tuple(round(float(v),8) for v in q)
    for i,c in enumerate(cells):
        z=lower+(i+1)*rise
        for t in constrained_delaunay_triangles(c).geoms:
            xy=list(orient(t,sign=1).exterior.coords)[:-1]
            emit([[x,y,z] for x,y in xy]);emit([[x,y,bottom[key((x,y))]] for x,y in reversed(xy)])
        ring=list(c.exterior.coords)
        for a,b in zip(ring,ring[1:]):
            edge=LineString([a,b]);peer=next((j for j,p in enumerate(cells) if j!=i and p.boundary.intersection(edge).length>edge.length-.00001),None)
            if peer is not None and peer>i:continue
            za=bottom[key(a)] if peer is None else lower+(min(i,peer)+1)*rise
            zb=bottom[key(b)] if peer is None else za
            high=z if peer is None else lower+(max(i,peer)+1)*rise
            pa=[(0.,za),(edge.length,zb)]
            for zz in sorted({*top[key(b)],high}):
                if zb<zz<=high+1e-8:pa.append((edge.length,zz))
            for zz in sorted({*top[key(a)],high},reverse=True):
                if za<zz<=high+1e-8:pa.append((0.,zz))
            poly=Polygon(pa)
            if poly.area<1e-10:continue
            direction=(np.array(b)-a)/edge.length
            reverse=peer is not None and i<peer
            for t in constrained_delaunay_triangles(orient(poly,sign=1)).geoms:
                points=[[*((np.array(a)+direction*s).tolist()),h] for s,h in list(orient(t,sign=1).exterior.coords)[:-1]]
                emit(list(reversed(points)) if reverse else points)
    return vertices,faces,dict(steps=n+1,treads=n,riser_m=rise,tread_m=float(np.median([c.area/width for c in cells])),width_m=width,run_m=run,
        lower_z=lower,upper_z=upper,shape='straight-middle-with-winders-at-both-ends',
        assumption='Tread outlines from the user-confirmed 2020 vector plan; one graphic break restored explicitly. Heights distributed evenly across measured floor-to-floor rise; n treads plus upper landing, underside thickness assumed.')
