"""Actual roof subsurfaces from source-linked document rooflight footprints.

Gross host polygons stay closed. EnergyPlus subtracts subsurface area itself;
we do not cut the host and subtract it again. This projected flat equivalent
never certifies the curved cover area, shape, frame or optical properties.
"""
import math
import numpy as np
from shapely import constrained_delaunay_triangles
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from . import document_building as db


def protected_roof_patches(doc,room,region,z):
    """Partition a gross roof around its apertures, never through them.

    A generic convex tessellation can cut a rectangular rooflight into a
    sub-centimetre triangle rejected by native GetVertices. Repartition the
    SAME host area instead of discarding that positive aperture area.
    """
    from .geometry import convex_patches
    saved=(doc.reconstruction or {}).get('document_recipe')
    if not saved:return convex_patches(region)
    recipe=db.Recipe.model_validate(saved['parameters']);sheets={s.id:s for s in recipe.sheets};blocks={b.id:b for b in recipe.blocks}
    protected=[]
    for light in recipe.rooflights:
        b=blocks[light.block_id]
        if (room.source_room_id or room.id)!=b.id:continue
        if z is None:
            if getattr(light,'installation','flat_projected')!='roof_plane':continue
        elif b.roof_kind!='flat' or abs(z-b.elevation-b.height)>1e-6:
            continue
        pane=Polygon(db.points(light.trace,sheets)).intersection(region)
        if pane.area<1e-8:continue
        guard=pane.buffer(.02,join_style=2).intersection(region).convex_hull
        if guard.difference(region).area>1e-6:raise ValueError('Světlík vyžaduje explicitní členění nekonvexního hostitele: '+light.id)
        # Closely spaced lights may share one convex gross parent. Keep their
        # separate original footprints and material IDs in compile().
        while True:
            indices=[i for i,p in enumerate(protected) if p.intersection(guard).area>1e-8]
            if not indices:break
            guard=unary_union([guard,*[protected[i] for i in indices]]).convex_hull
            if guard.difference(region).area>1e-6:raise ValueError('Společný hostitel světlíků překračuje střechu.')
            protected=[p for i,p in enumerate(protected) if i not in indices]
        protected.append(guard)
    if not protected:return convex_patches(region)
    rest=region.difference(unary_union(protected));patches=[*protected,*convex_patches(rest)]
    covered=unary_union(patches)
    if covered.symmetric_difference(region).area>1e-5 or abs(sum(p.area for p in patches)-region.area)>1e-5:raise ValueError('Členění střechy změnilo její plochu nebo zdvojilo plochy.')
    return patches


def compile(doc,horizontal=None):
    saved=(doc.reconstruction or {}).get('document_recipe')
    if not saved:return dict(openings=[],lights=[],projected_area_m2=0.,opaque_roof_area_m2=None)
    recipe=db.Recipe.model_validate(saved['parameters'])
    if not recipe.rooflights:return dict(openings=[],lights=[],projected_area_m2=0.,opaque_roof_area_m2=None)
    from .geometry import horizontal_faces
    from .thermal_mesh import suffix
    faces=horizontal if horizontal is not None else horizontal_faces(doc)
    sheets={s.id:s for s in recipe.sheets};blocks={b.id:b for b in recipe.blocks}
    base={r['id']:r for r in (doc.zoning or {}).get('base_zones',[])}
    base.update({r.id:r.model_dump(mode='json') for r in (doc.thermal_zones or doc.rooms) if r.id not in base})
    gable_blocks={light.block_id for light in recipe.rooflights if blocks[light.block_id].roof_kind=='gable'}
    hosts=[]
    for f in faces:
        if f['kind']!='Roof' or f['boundary']!='Outdoors':continue
        vv=np.asarray(f['vertices']);poly=Polygon(vv[:,:2]);cell=base.get(f.get('source_cell',f['room']),{})
        owner=cell.get('source_room_id') or cell.get('id')
        if np.ptp(vv[:,2])<=1e-6:
            plane=(0.,0.,float(vv[0,2]))
        elif owner in gable_blocks:
            origin=vv[0]
            slopes,_,rank,_=np.linalg.lstsq(vv[:, :2]-origin[:2],vv[:,2]-origin[2],rcond=None)
            if rank!=2 or np.max(np.abs((vv[:, :2]-origin[:2])@slopes+origin[2]-vv[:,2]))>1e-6:
                raise ValueError('Střešní okno vyžaduje rovinnou analytickou plochu: '+f['id'])
            plane=(*map(float,slopes),float(origin[2]-origin[:2]@slopes))
        else:
            continue
        hosts.append((f,poly,owner,plane))
    result=[];audit=[];previous=[]
    for light in recipe.rooflights:
        block=blocks[light.block_id];poly=Polygon(db.points(light.trace,sheets));top=block.elevation+block.height
        if (block.roof_kind not in ('flat','gable')
                or (block.roof_kind=='gable')!=(getattr(light,'installation','flat_projected')=='roof_plane')
                or not poly.is_valid or poly.area<=0):
            raise ValueError('Neplatný analytický světlík: '+light.id)
        for other,other_z,other_owner,other_id in previous:
            if (light.block_id==other_owner or abs(top-other_z)<1e-6) and poly.intersection(other).area>1e-6:
                raise ValueError('Překryv světlíků: '+light.id+' / '+other_id)
        previous.append((poly,top,light.block_id,light.id));pieces=[];cover=[]
        flat=block.roof_kind=='flat'
        if flat:
            expected=(0.,0.,top)
        else:
            axis=0 if block.ridge_axis=='y' else 1
            bounds=Polygon(db.points(block.trace,sheets)).bounds
            low,high=bounds[axis],bounds[axis+2]
            ridge=(low+high)/2
            if poly.bounds[axis]<ridge-1e-6 and poly.bounds[axis+2]>ridge+1e-6:
                raise ValueError('Střešní okno nesmí překračovat hřeben: '+light.id)
            slope=block.roof_rise_m/((high-low)/2)
            side=1 if poly.centroid.coords[0][axis]<ridge else -1
            gradient=slope*side
            expected=(gradient if axis==0 else 0.,gradient if axis==1 else 0.,
                      top+block.roof_rise_m-gradient*ridge)
        representation='horizontal_projected_rooflight_equivalent' if flat else 'coplanar_gable_rooflight'
        for f,host,owner,plane in hosts:
            if owner!=light.block_id:continue
            a,b,c=plane
            aa,bb,cc=expected
            if any(abs((a-aa)*x+(b-bb)*y+c-cc)>1e-6 for x,y in host.exterior.coords):continue
            intersection=poly.intersection(host)
            if intersection.area<1e-8:continue
            geometries=list(intersection.geoms) if hasattr(intersection,'geoms') else [intersection]
            for shape in geometries:
                if shape.area<1e-8:continue
                if shape.geom_type!='Polygon' or shape.interiors:raise ValueError('Neplatný průnik světlíku se střechou.')
                patches=[shape] if len(shape.exterior.coords)<=5 and abs(shape.convex_hull.area-shape.area)<1e-8 else list(constrained_delaunay_triangles(shape).geoms)
                for patch in patches:
                    vv=[[float(x),float(y),top if flat else float(a*x+b*y+c)]
                        for x,y in orient(patch,sign=1).exterior.coords[:-1]]
                    if min(math.dist(a,b) for i,a in enumerate(vv) for b in vv[i+1:])<.01:
                        raise ValueError('Světlík má fragment s vrcholy bližšími než nativní limit10mm; přerozdělte hostitelské plochy, nesmí se vynechat kladná plocha otvoru: '+light.id)
                    item=dict(id=light.id+'__roof_'+suffix(vv),source_opening_id=light.id,parent_id=f['id'],zone_id=f['room'],source_cell=f.get('source_cell',f['room']),vertices=vv,area_m2=patch.area*math.hypot(1,a,b),reference=light.reference.model_dump(mode='json'),representation=representation)
                    result.append(item);pieces.append(item['id']);cover.append(patch)
        covered=unary_union(cover);residual=poly.symmetric_difference(covered).area;total=sum(o['area_m2'] for o in result if o['source_opening_id']==light.id)
        if residual>1e-5 or abs(sum(p.area for p in cover)-poly.area)>1e-5:
            raise ValueError('Světlík nemá úplné jednoznačné pokrytí skutečnou venkovní střechou: '+light.id)
        audit.append(dict(source_opening_id=light.id,block_id=light.block_id,projected_area_m2=poly.area,compiled_area_m2=total,residual_m2=residual,opening_ids=pieces,cover_surface_area_m2=None,uncertainty=light.reference.uncertainty))
    gross=sum(p.area*math.hypot(1,a,b) for _,p,_,(a,b,_) in hosts);area=sum(o['area_m2'] for o in result)
    return dict(openings=result,lights=audit,projected_area_m2=sum(l['projected_area_m2'] for l in audit) if gable_blocks else area,
        **(dict(compiled_area_m2=area) if gable_blocks else {}),
        gross_roof_area_m2=gross,opaque_roof_area_m2=gross-area,
        convention=('Closed gross roof host + coplanar window subsurfaces. Solver subtracts area exactly once. '
            + ('Gable aperture area is measured on the host plane; the drawing trace is its XY projection.'
               if gable_blocks else 'Curved cover area and profile remain unresolved; rise is a visual estimate only.')))


def add_to_model(doc,model):
    report=compile(doc)
    for o in report['openings']:
        if o['parent_id'] not in model['BuildingSurface:Detailed']:raise ValueError('Chybí exportovaný hostitel světlíku: '+o['id'])
        v=o['vertices'];model['FenestrationSurface:Detailed'][o['id']]=dict(surface_type='Window',construction_name='window',building_surface_name=o['parent_id'],number_of_vertices=len(v),**{f'vertex_{i}_{axis}_coordinate':round(float(value),6) for i,point in enumerate(v,1) for axis,value in zip('xyz',point)})
    return report
