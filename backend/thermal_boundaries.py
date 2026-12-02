"""Explicit exterior/ground/party boundaries from the reviewed building context."""
import numpy as np
from shapely.geometry import Polygon,Point,LineString,box
from shapely.geometry.polygon import orient
from . import building_completion as b


def classifier(doc):
    if not doc.plan_repair:return lambda face,vertices:[dict(id=face['id'],vertices=vertices,boundary='Surface' if face['adjacent'] else 'Outdoors',construction='open-passage' if face.get('air_boundary') else 'internal' if face['adjacent'] else 'wall',adjacent=face['adjacent'],openings=face['openings'])]
    p=doc.reconstruction['completion_recipe']['parameters'];footprint,edges=b.frame(doc,p.get('facade_thickness_m') or p['wall_thickness_m'])
    terrain=p.get('terrain');grade=None;grade_axis=None;grade_report=None
    if terrain and terrain['enabled']:grade_axis,gmin,gmax,grade,grade_report=b.terrain_profile(terrain,doc.building['apertures'],edges,np.array(footprint.exterior.coords[:-1]))
    def classify(face,vertices):
        if face['adjacent']:return [dict(id=face['id'],vertices=vertices,boundary='Surface',construction='open-passage' if face.get('air_boundary') else 'internal',adjacent=face['adjacent'],openings=face['openings'])]
        a=np.array(face['a']);u=np.array(face['b'])-a;length=np.linalg.norm(u);u/=length;normal=np.array([u[1],-u[0]])
        center=Point((a+np.array(face['b']))/2)
        edge=min(edges,key=lambda e:LineString([e['a'],e['b']]).distance(center)+(0 if np.dot(normal,e['normal'])>.8 else 100))
        if p.get('facade_boundaries',{}).get(edge['id'])=='party':
            if face['openings']:raise ValueError('Společná stěna obsahuje venkovní otvor; nejprve opravte přiřazení výplně.')
            return [dict(id=face['id'],vertices=vertices,boundary='Adiabatic',construction='wall',adjacent=None,openings=[],facade=edge['id'])]
        xy=[(float((np.array(v[:2])-a)@u),v[2]) for v in vertices];poly=Polygon(xy)
        if not poly.is_valid:poly=poly.buffer(0)
        cuts=[]
        if grade:
            eu=np.array(edge['b'])-edge['a'];eu/=np.linalg.norm(eu)
            project=lambda q:np.array(edge['a'])+eu*np.dot(np.array(q)-edge['a'],eu)
            pa,pb=project(a),project(a+u*length)
            points=[(0,grade(*pa)),(length,grade(*pb))];fa=(gmax-pa@grade_axis)/(gmax-gmin);fb=(gmax-pb@grade_axis)/(gmax-gmin)
            if abs(fb-fa)>1e-10:
                for knot in grade_report['knots']:
                    t=(knot['fraction']-fa)/(fb-fa)
                    if 0<t<1:points.append((t*length,grade(*project(a+u*t*length))))
            ground=Polygon([(0,-100),(length,-100),*sorted(points,reverse=True)])
            cuts=[('Ground',poly.intersection(ground)),('Outdoors',poly.difference(ground))]
        else:cuts=[('Outdoors',poly)]
        result=[]
        for boundary,part in cuts:
            for i,item in enumerate(part.geoms if hasattr(part,'geoms') else [part]):
                if item.geom_type!='Polygon' or item.area<1e-7:continue
                if item.interiors:raise ValueError('Výpočetní stěna má nepodporované vnitřní otvory v kontaktu s terénem.')
                vv=[[*((a+u*s).tolist()),z] for s,z in list(orient(item,sign=1).exterior.coords)[:-1]]
                result.append(dict(id=face['id']+'_'+boundary.lower()+str(i),vertices=vv,boundary=boundary,construction='wall',adjacent=None,openings=[],facade=edge['id'],_polygon=item))
        for opening in face['openings']:
            from .geometry import opening_vertices
            rectangle=Polygon([(float((np.array(v[:2])-a)@u),v[2]) for v in opening_vertices(face,opening)])
            matches=[r for r in result if r['boundary']=='Outdoors' and r['_polygon'].buffer(.00002).covers(rectangle)]
            if len(matches)!=1:raise ValueError('Otvor '+opening.id+' protíná terén nebo nepatří jedné venkovní ploše; nelze jej skrýt ani automaticky zmenšit.')
            matches[0]['openings'].append(opening)
        from .geometry import convex_patches
        compiled=[]
        for part in result:
            polygon=part.pop('_polygon');protected=[]
            groups=[]
            for opening in part['openings']:
                left=opening.offset-face['start'];bottom=face['elevation']+opening.sill
                if face.get('opening_vertices_by_id'):
                    pane=Polygon([(float((np.array(v[:2])-a)@u),v[2]) for v in opening_vertices(face,opening)])
                    rectangle=pane.buffer(.02,join_style=2).intersection(polygon)
                else:rectangle=box(left-.02,bottom-.02,left+opening.width+.02,bottom+opening.height+.02).intersection(polygon)
                touching=[i for i,(shape,items) in enumerate(groups) if shape.intersection(rectangle).area>1e-7]
                items=[opening]
                for i in reversed(touching):
                    shape,old=groups.pop(i);rectangle=rectangle.union(shape).convex_hull;items.extend(old)
                groups.append((rectangle,items))
            for rectangle,items in groups:
                if rectangle.convex_hull.area-rectangle.area>1e-7 or not polygon.buffer(.000002).covers(rectangle):raise ValueError('Výplň vyžaduje další rozdělení konkávní stěny: '+items[0].id)
                protected.append(rectangle)
                vv=[[*((a+u*s).tolist()),z] for s,z in list(orient(rectangle,sign=1).exterior.coords)[:-1]]
                compiled.append({**part,'id':part['id']+'_opening_'+str(len(protected)),'vertices':vv,'openings':items})
            from shapely.ops import unary_union
            rest=polygon.difference(unary_union(protected)) if protected else polygon
            for j,patch in enumerate(convex_patches(rest)):
                vv=[[*((a+u*s).tolist()),z] for s,z in list(orient(patch,sign=1).exterior.coords)[:-1]]
                compiled.append({**part,'id':part['id']+'_convex_'+str(j),'vertices':vv,'openings':[]})
        return compiled
    return classify
