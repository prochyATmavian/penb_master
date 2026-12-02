"""Deterministic public-map massing and robust roof fitting after agent inspection.

The agent selects the correct building, roof regions/type and evidence. These
functions preserve metric geometry and report fit limits; they are not vision.
"""
import json
import math
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import Field, model_validator
from shapely import contains_xy
from shapely.geometry import Point, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from .models import Model
from . import document_building as drawing, site_context as site, building_completion as mesh


class Selection(Model):
    bundle_id: str
    target_id: str
    frame_angle_deg: float | None = Field(default=None,ge=-360,le=360)


class RoofRequest(Selection):
    roof_kind: Literal['flat','gable']
    polygon_local: list[tuple[float,float]] | None = Field(default=None,min_length=3,max_length=100)
    ridge_axis: Literal['x','y'] = 'x'
    edge_margin_m: float = Field(default=.5,ge=0,le=2)


class Region(Model):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$',max_length=100)
    name: str = Field(min_length=2,max_length=100)
    polygon_local: list[tuple[float,float]] | None = Field(default=None,min_length=3,max_length=100)
    roof_kind: Literal['flat','gable','none']
    ridge_axis: Literal['x','y'] = 'x'
    eave_bpv_m: float | None = Field(default=None,gt=-500,lt=5000)
    reference: drawing.Reference

    @model_validator(mode='after')
    def explicit_height(self):
        if self.roof_kind=='none' and self.eave_bpv_m is None:
            raise ValueError('Neznámá střecha vyžaduje výslovnou pracovní horní výšku; nevkládá se plochá střecha.')
        return self


class BuildingRequest(Selection):
    revision: int
    address: str = Field(min_length=5,max_length=500)
    state_date: str = Field(min_length=4,max_length=100)
    outline_reference: drawing.Reference
    ground_sample_local: tuple[float,float]
    floor_above_ground_m: float = Field(default=0,ge=-5,le=5)
    ground_note: str = Field(min_length=15,max_length=3000)
    regions: list[Region] = Field(min_length=1,max_length=20)
    reviewed_by: str = Field(default='Codex',max_length=100)


def selection(body):
    out,meta,buildings=site.bundle(body.bundle_id,verify=True)
    target=next((b for b in buildings if b['id']==body.target_id),None)
    if not target:raise ValueError('Cílový polygon ve vybraném výřezu neexistuje.')
    poly=orient(Polygon(target['polygon'],target.get('holes',[])),sign=1)
    if not poly.is_valid or poly.area<2:raise ValueError('Neplatný obrys budovy.')
    angle=body.frame_angle_deg
    if angle is None:
        xy=list(poly.exterior.coords);a,b=max(zip(xy,xy[1:]),key=lambda pair:math.dist(*pair))
        angle=(math.degrees(math.atan2(b[1]-a[1],b[0]-a[0]))+90)%180-90
    t=math.radians(angle);rotation=np.array([[math.cos(t),-math.sin(t)],[math.sin(t),math.cos(t)]])
    origin=np.array(poly.centroid.coords[0])
    def local(points):return (np.asarray(points)-origin)@rotation
    def world(points):return np.asarray(points)@rotation.T+origin
    local_poly=orient(Polygon(local(poly.exterior.coords),[local(r.coords) for r in poly.interiors]),sign=1)
    return out,meta,target,local_poly,origin,rotation,world


def inspect(body):
    out,m,target,poly,origin,rotation,world=selection(body)
    with Image.open(out/'ortho.png') as im:size=list(im.size)
    return dict(bundle_id=body.bundle_id,target=target,frame=dict(origin_sjtsk=origin.tolist(),
        local_to_sjtsk_rotation=rotation.tolist(),frame_angle_deg=math.degrees(math.atan2(rotation[1,0],rotation[0,0])),
        convention='Column vectors: S-JTSK = rotation @ local + origin; coordinates in metres, Z up, heights Bpv.'),
        polygon_local=list(poly.exterior.coords)[:-1],holes_local=[list(r.coords)[:-1] for r in poly.interiors],
        area_m2=poly.area,ortho_image_size=size,source_hashes=m['files_sha256'],
        acquired=m.get('acquisition_date'),fetched=m.get('fetched_at'),
        limitations=['Polygon is metric public data, not an interior plan or independent survey.',
            'Roof type, openings, storeys and ground datum require actual image inspection.',
            'Multipart omissions: '+str(target.get('multipart_omitted',0))])


def region_polygon(poly,mask):
    if mask is None:return poly
    p=Polygon(mask)
    if not p.is_valid or p.area<1:raise ValueError('Neplatná maska střešní oblasti.')
    result=poly.intersection(p)
    if result.geom_type!='Polygon' or result.area<2:raise ValueError('Oblast musí protínat jednu souvislou část cílového obrysu.')
    return orient(result,sign=1)


def samples(out,meta,poly,origin,rotation,margin):
    a,e,dx,dy,_=site.grid(out,meta,'surface')
    rows,cols=np.indices(a.shape)
    x=e['xmin']+(cols.ravel()+.5)*dx;y=e['ymax']-(rows.ravel()+.5)*dy
    xy=(np.column_stack((x,y))-origin)@rotation
    inner=poly.buffer(-margin)
    if inner.is_empty:raise ValueError('Oblast je po odečtení okraje příliš úzká pro výškové vzorky.')
    use=contains_xy(inner,xy[:,0],xy[:,1]);xy=xy[use];z=a.ravel()[use]
    if len(z)<8:raise ValueError('Nedostatek nezávislých buněk DMP pro fit; nevkládat výšku naslepo.')
    return xy,z,dict(cell_size_m=[dx,dy],samples=len(z),edge_margin_m=margin)


def robust(a,z):
    keep=np.ones(len(z),dtype=bool)
    for _ in range(7):
        if keep.sum()<max(8,a.shape[1]+2) or np.linalg.matrix_rank(a[keep])<a.shape[1]:return None
        fit=np.linalg.lstsq(a[keep],z[keep],rcond=None)[0];res=z-a@fit
        median=np.median(res);mad=np.median(abs(res-median));new=abs(res-median)<=max(.15,3*1.4826*mad)
        if np.array_equal(new,keep):break
        keep=new
    fit=np.linalg.lstsq(a[keep],z[keep],rcond=None)[0];res=z-a@fit
    return fit,keep,res


def fit_roof(body):
    out,meta,target,outline,origin,rotation,_=selection(body)
    poly=region_polygon(outline,body.polygon_local)
    xy,z,info=samples(out,meta,poly,origin,rotation,body.edge_margin_m)
    common=dict(**info,bundle_id=body.bundle_id,target_id=body.target_id,roof_kind=body.roof_kind,
        input_hashes={k:v for k,v in meta['files_sha256'].items() if k in ('dmp.npz','buildings.json')},
        accuracy_verified=False,meaning='Fit residual measures consistency with the raster, not physical survey accuracy or roof-type recognition.')
    if body.roof_kind=='flat':
        median=float(np.median(z));spread=np.percentile(z,[10,90]);res=float(np.sqrt(np.mean((z-median)**2)))
        return dict(**common,level_bpv_m=median,p10_p90_bpv_m=spread.tolist(),rmse_m=res,
            warnings=['Flat roof is an explicit analyst-selected approximation, not an automatically established shape.']+
                     (['Height spread exceeds 0.75 m; inspect slopes, vegetation, equipment or wrong region.'] if spread[1]-spread[0]>.75 else []))
    if len(z)<24:raise ValueError('Sedlový fit vyžaduje alespoň 24 buněk a obě viditelné šikminy.')
    axis=0 if body.ridge_axis=='x' else 1;u=xy[:,axis];v=xy[:,1-axis];u0=float(np.median(u))
    vmin,vmax=float(v.min()),float(v.max());span=vmax-vmin
    if span<2:raise ValueError('Příčný rozsah DMP je příliš malý pro dvě šikminy.')
    best=None
    candidates=np.unique(np.r_[np.linspace(vmin+span*.2,vmax-span*.2,min(121,max(13,int(span/.08)))),v[(v>vmin+span*.2)&(v<vmax-span*.2)]])
    for ridge in candidates:
        a=np.column_stack((np.ones(len(z)),-np.maximum(0,ridge-v),-np.maximum(0,v-ridge),u-u0))
        result=robust(a,z)
        if result is None:continue
        f,keep,res=result
        if not (.03<f[1]<2.5 and .03<f[2]<2.5):continue
        if min(np.count_nonzero(keep&(v<ridge)),np.count_nonzero(keep&(v>ridge)))<6:continue
        # Score most of the entire region, not just the selected inliers. A
        # wrong ridge can fit a small coplanar subset perfectly after rejection.
        score=float(np.sqrt(np.mean(np.sort(res**2)[:max(1,math.ceil(.9*len(res)))])))
        if best is None or score<best[0]:best=(score,ridge,f,keep,res)
    if best is None:raise ValueError('DMP nedokládá stabilní dvě šikminy v zadané oblasti; změnit typ nebo rozsah, nevymýšlet sedlo.')
    _,ridge,f,keep,res=best;rmse=float(np.sqrt(np.mean(res[keep]**2)));ratio=float(keep.mean())
    if ratio<.6 or rmse>.75:raise ValueError('Sedlový fit má příliš velký rozptyl nebo příliš málo shodných vzorků; vyžaduje jiné podklady.')
    bounds=poly.bounds;mid=(bounds[1-axis]+bounds[3-axis])/2;width=bounds[3-axis]-bounds[1-axis]
    rise=float((f[1]+f[2])/2*width/2)
    return dict(**common,ridge_axis=body.ridge_axis,ridge_transverse_local_m=float(ridge),ridge_along_local_m=u0,
        ridge_bpv_m=float(f[0]),slopes=[float(f[1]),float(f[2])],along_ridge_slope=float(f[3]),
        inlier_samples=int(keep.sum()),inlier_fraction=ratio,rmse_m=rmse,median_abs_residual_m=float(np.median(abs(res[keep]))),
        compiler_symmetric_rise_m=rise,compiler_eave_bpv_m=float(f[0]-rise),
        warnings=['Roof type and region are analyst-selected. The compiler uses a symmetric profile and horizontal ridge.',
                  f'Symmetrized ridge offset from fitted break: {abs(ridge-mid):.2f} m; slope asymmetry {abs(f[1]-f[2]):.3f}.'])


def preview(doc,body):
    out,meta,target,poly,origin,rotation,world=selection(body)
    if poly.interiors or target.get('multipart_omitted',0):
        raise ValueError('Tato hmotová cesta nepodporuje dvory nebo vynechané části; nevyplňovat je obdélníkem, použijte úplné dokumentové bloky.')
    ground=np.array(body.ground_sample_local);ground_world=world([ground])[0]
    _,e,_,_,terrain=site.grid(out,meta,'terrain');_,se,_,_,surface=site.grid(out,meta,'surface')
    if not (e['xmin']<=ground_world[0]<e['xmax'] and e['ymin']<ground_world[1]<=e['ymax']):
        raise ValueError('Výšková kotva leží mimo rastr, nesmí být přichycena k jeho okraji.')
    _,_,buildings=site.bundle(body.bundle_id)
    if any(Polygon(b['polygon'],b.get('holes',[])).buffer(.2).contains(Point(ground_world)) for b in buildings):
        raise ValueError('Kotva musí být na prohlédnutém otevřeném terénu mimo půdorysy budov.')
    ground_z=terrain(*ground_world);datum=ground_z+body.floor_above_ground_m
    polygons=[region_polygon(poly,r.polygon_local) for r in body.regions]
    if abs(sum(p.area for p in polygons)-unary_union(polygons).area)>.001:
        raise ValueError('Hmotové oblasti se překrývají.')
    if poly.symmetric_difference(unary_union(polygons)).area>.01:
        raise ValueError('Hmotové oblasti nepokrývají celý vybraný obrys; chybějící křídla nesmějí zmizet.')
    with Image.open(out/'ortho.png') as im:size=list(im.size)
    xmin=meta['origin']['x']-meta['radius_m'];ymax=meta['origin']['y']+meta['radius_m'];width=2*meta['radius_m']
    def image(points):
        xy=world(points);return np.column_stack(((xy[:,0]-xmin)/width,(ymax-xy[:,1])/width)).tolist()
    sheet=dict(**body.outline_reference.model_dump(),id='public-ortho',image_size=size,anchor=[[0,1],[1,1]],length_m=width,
        origin=[(origin[0]-xmin)/width,(ymax-origin[1])/width],rotation_deg=-math.degrees(math.atan2(rotation[1,0],rotation[0,0])))
    blocks=[];fits=[]
    for region,p in zip(body.regions,polygons):
        fit=fit_roof(RoofRequest(**body.model_dump(include={'bundle_id','target_id','frame_angle_deg'}),roof_kind=region.roof_kind,
            polygon_local=region.polygon_local,ridge_axis=region.ridge_axis)) if region.roof_kind!='none' else None
        fits.append(dict(region_id=region.id,fit=fit))
        cap=region.eave_bpv_m if region.eave_bpv_m is not None else (fit['level_bpv_m'] if region.roof_kind=='flat' else fit['compiler_eave_bpv_m'])
        ref=region.reference.model_copy(deep=True)
        ref.observation+=f' ČÚZK bundle {body.bundle_id}, oblast {region.id}; původní rastr a diagnostika jsou uložené v public_geodata.'
        blocks.append(dict(id=region.id,name=region.name,trace=dict(sheet_id='public-ortho',points=image(list(p.exterior.coords)[:-1])),
            elevation=0,height=cap-datum-(.15 if region.roof_kind!='none' else 0),story=0,reference=ref.model_dump(),openings=[],
            roof_kind=region.roof_kind,roof_reference=ref.model_dump(),ridge_axis=region.ridge_axis,
            roof_rise_m=fit['compiler_symmetric_rise_m'] if region.roof_kind=='gable' else 0))
    warnings=['Public-map massing only; storeys, openings, interior and thermal properties are unknown. Zero openings does not prove windowless walls.',
        'Ground/floor relationship and raster acquisition dates are unverified. Fit residuals are not survey accuracy.',
        'No approval or simulation. Trace the actual facades and record coverage before calling the exterior complete.']
    if abs(surface(*ground_world)-ground_z)>.7:warnings.append('DMP differs from DMR at the ground anchor by more than 0.7 m; inspect canopy, cover, acquisition dates and floor datum.')
    recipe=drawing.Recipe.model_validate(dict(address=body.address,state_date=body.state_date,
        scope='Pracovní vnější hmota z metrického polygonu ČÚZK a posouzených střešních oblastí DMP; neznámé otvory, vnitřní podlaží a materiály.',
        sheets=[sheet],blocks=blocks,warnings=warnings,reviewed_by=body.reviewed_by))
    draft=drawing.save(doc,recipe);draft.building=drawing.build(draft)
    basis=dict(request=body.model_dump(),selection=inspect(body),fits=fits,ground=dict(sample_sjtsk=ground_world.tolist(),
        dmr_bpv_m=ground_z,dmp_bpv_m=surface(*ground_world),floor_datum_bpv_m=datum,verified=False),source_hashes=meta['files_sha256'])
    draft.reconstruction['public_geodata']=basis
    source=list(poly.exterior.coords)[:-1];target_points=world(source).tolist()
    anchor=dict(point=[*body.ground_sample_local,-body.floor_above_ground_m],sample_point=list(body.ground_sample_local),note=body.ground_note)
    proposal=site.preview(draft,body.bundle_id,body.target_id,source_points=source,target_points=target_points,ground_anchor=anchor)
    draft=site.apply(draft,proposal)
    return draft,dict(recipe=recipe.model_dump(),building=draft.building,public_geodata=basis,
                      registration=proposal['registration'],energy_ready=False,approval_granted=False)
