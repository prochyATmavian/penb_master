"""A source-derived, explicitly assumed thermal proxy for the calibrated benchmark.

Fits dominant planes to actual indoor/outdoor points. Never claims scan-to-BIM
room detection or measured metric dimensions. The proxy remains unapproved.
"""
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
import numpy as np
from . import store
from .models import Room, Opening, Variant, Exterior


def read_ply(path):
    with path.open() as f:
        for line in f:
            if line.strip()=='end_header':break
        a=np.array([[float(v) for v in line.split()[:6]] for line in f if line.strip()])
    if a.ndim!=2 or a.shape[1]!=6 or not np.isfinite(a).all():
        raise ValueError('Expected finite ASCII XYZ RGB point cloud')
    return a


def horizontal_plane(points, upper=False):
    """RANSAC of a near-horizontal plane, followed by an orthogonal SVD fit."""
    threshold=np.quantile(points[:,2],.90 if upper else .3)
    candidates=points[points[:,2]>=threshold] if upper else points[points[:,2]<=threshold]
    rng=np.random.default_rng(421 if upper else 420)
    sample=candidates[rng.choice(len(candidates),min(7000,len(candidates)),replace=False)]
    best=None;best_count=0
    for _ in range(350):
        a,b,c=sample[rng.choice(len(sample),3,replace=False)]
        n=np.cross(b-a,c-a);length=np.linalg.norm(n)
        if length<1e-8:continue
        n/=length
        if abs(n[2])<.96:continue
        d=float(n@a);mask=np.abs(sample@n-d)<.009
        if np.sum(mask)>best_count:best_count=int(np.sum(mask));best=(n,d)
    if best is None or best_count<100:raise ValueError('Nelze doložit vodorovnou rovinu interiéru.')
    n,d=best
    inliers=candidates[np.abs(candidates@n-d)<.012]
    center=inliers.mean(axis=0);_,_,v=np.linalg.svd(inliers-center,full_matrices=False);n=v[-1]
    if n[2]<0:n=-n
    return n,float(n@center),len(inliers)


def fit_axes(interior, exterior, lounge_height_m):
    low,high=np.quantile(interior,[.005,.995],axis=0)
    trimmed=interior[np.all((interior>=low-.1)&(interior<=high+.1),axis=1)]
    floor_n,_,floor_count=horizontal_plane(trimmed)
    x=np.array([1.,0.,0.]);x-=floor_n*np.dot(x,floor_n);x/=np.linalg.norm(x)
    upright=np.stack([x,np.cross(floor_n,x),floor_n])
    a=trimmed@upright.T
    # Dense wall lines concentrate projected histograms; furniture does not
    # consistently support the same pair of orthogonal building directions.
    sample=a[::5,:2]
    def score(angle):
        t=math.radians(angle);r=np.array([[math.cos(t),-math.sin(t)],[math.sin(t),math.cos(t)]])
        p=sample@r.T
        return sum(np.sum(np.histogram(p[:,i],bins=np.arange(-6,6,.025))[0]**2) for i in (0,1))
    angle=max(np.arange(0,90,.25),key=score)
    angle=max(np.arange(angle-.3,angle+.31,.02),key=score)
    t=math.radians(angle);yaw=np.array([[math.cos(t),-math.sin(t),0],[math.sin(t),math.cos(t),0],[0,0,1]])
    rotation=yaw@upright
    a=trimmed@rotation.T;b=exterior@rotation.T
    _,floor_d,floor_count=horizontal_plane(a)
    _,ceiling_d,ceiling_count=horizontal_plane(a,True)
    raw_height=ceiling_d-floor_d
    if not .1<raw_height<3:raise ValueError('Nejednoznačná výška mezi rovinami interiéru.')
    scale=lounge_height_m/raw_height
    bounds=[];support=[]
    for axis in (0,1):
        # Look for outer wall planes beyond the indoor extent. Enforce substantial
        # support instead of using the furthest vegetation/outlier point.
        p=b[(b[:,2]>floor_d+.06)&(b[:,2]<np.quantile(b[:,2],.98))]
        values=p[:,axis];lo,hi=np.quantile(values,[.01,.99])
        edges=np.arange(lo-.03,hi+.04,.015);hist,_=np.histogram(values,edges)
        centers=(edges[:-1]+edges[1:])/2
        smooth=np.convolve(hist,[1,2,3,2,1],mode='same')
        ilow,ihigh=np.quantile(a[:,axis],[.01,.99])
        left=np.where(centers<ilow+.08)[0];right=np.where(centers>ihigh-.08)[0]
        if not len(left) or not len(right):raise ValueError('Exteriér nedokládá obě strany půdorysu.')
        for choices in (left,right):
            k=choices[np.argmax(smooth[choices])];v=centers[k]
            band=values[np.abs(values-v)<.04]
            if len(band)<30:raise ValueError('Příliš málo bodů na vnější rovině.')
            bounds.append(float(np.median(band)));support.append(len(band))
    xmin,xmax,ymin,ymax=bounds
    roof=float(np.quantile(b[(b[:,0]>xmin-.1)&(b[:,0]<xmax+.1)&(b[:,1]>ymin-.1)&(b[:,1]<ymax+.1),2],.97))
    roof=max(roof,ceiling_d+.25)
    # Lower floor height comes from the indoor ceiling. The unscanned upper floor
    # and the flat roof complete the external bounding volume as assumptions.
    origin=np.array([xmin,ymin,floor_d])
    dimensions=np.array([xmax-xmin,ymax-ymin,roof-floor_d])*scale
    if min(dimensions[:2])<5 or max(dimensions)>100 or not 2<dimensions[2]-lounge_height_m<12:
        raise ValueError(f'Odvozená obálka vyžaduje ruční kontrolu: {dimensions.tolist()}.')
    return dict(rotation=rotation.tolist(),origin=origin.tolist(),scale=scale,dimensions_m=dimensions.tolist(),
                floor_inliers=floor_count,ceiling_inliers=ceiling_count,wall_support_points=support,
                indoor_height_raw=raw_height,yaw_deg=angle,roof_method='97th percentile exterior height; assumed flat roof',
                scale_basis=f'Assumed lounge clear height {lounge_height_m:g} m / fitted indoor floor-to-ceiling distance')


def zoning(length,width,lower_height,total_height,source_ids,glazing_ratio):
    d=min(4.,width/4,length/4)
    L,W=length,width
    polygons=[('south','Obvod A',[(0,0),(L,0),(L-d,d),(d,d)]),
              ('east','Obvod B',[(L,0),(L,W),(L-d,W-d),(L-d,d)]),
              ('north','Obvod C',[(L,W),(0,W),(d,W-d),(L-d,W-d)]),
              ('west','Obvod D',[(0,W),(0,0),(d,d),(d,W-d)]),
              ('core','Jádro',[(d,d),(L-d,d),(L-d,W-d),(d,W-d)])]
    rooms=[]
    for story,(z,h) in enumerate([(0,lower_height),(lower_height,total_height-lower_height)]):
        for key,name,polygon in polygons:
            room=Room(id=f'l{story}_{key}',name=f'{story+1}. NP · {name}',polygon=polygon,height=h,elevation=z,story=story,origin='documents',source_ids=source_ids,
                      notes=['Tepelný blok obvodu/jádra, nikoli detekovaná místnost. Hranice vnitřních zón jsou předpoklad.'])
            if key!='core':
                length=math.dist(polygon[0],polygon[1]);n=max(1,math.ceil(length/3));span=length*.8;gap=.25
                panel=(span-gap*(n-1))/n;height=glazing_ratio*length*h/(n*panel)
                for i in range(n):
                    room.openings.append(Opening(id=f'{room.id}_glass_{i}',wall=0,offset=length*.1+i*(panel+gap),width=panel,height=height,sill=(h-height)/2))
                room.notes.append(f'Agregované prosklení {glazing_ratio*100:g} % plochy vnější stěny; poloha jednotlivých oken není změřená.')
            rooms.append(room)
    return rooms


def shell_obj(length,width,height,path):
    vertices=[(0,0,0),(length,0,0),(length,width,0),(0,width,0),(0,0,height),(length,0,height),(length,width,height),(0,width,height)]
    quads=[(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
    triangles=[t for a,b,c,d in quads for t in [(a,b,c),(a,c,d)]]
    edges=Counter(tuple(sorted((a,b))) for tri in triangles for a,b in zip(tri,tri[1:]+tri[:1]))
    volume=sum(np.dot(vertices[a],np.cross(vertices[b],vertices[c]))/6 for a,b,c in triangles)
    if any(n!=2 for n in edges.values()) or volume<=0:raise ValueError('Obálka není uzavřený orientovaný manifold.')
    path.write_text('# Source-fitted thermal envelope; metric scale and missing surfaces assumed.\n'+'\n'.join('v '+' '.join(map(str,v)) for v in vertices)+'\n'+'\n'.join('f '+' '.join(str(i+1) for i in t) for t in triangles)+'\n')
    return dict(vertices=8,triangles=12,boundary_edges=0,nonmanifold_edges=0,signed_volume_m3=float(volume))


def build(doc,lounge_height_m=5.,glazing_ratio=.25):
    from .benchmark import add_file
    from .geometry import validate
    meta=doc.reconstruction or {}
    if meta.get('method')!='graham-hall-benchmark' or not meta.get('exterior_asset_id'):
        raise ValueError('Nejprve dokončete rekonstrukci exteriéru tohoto benchmarku.')
    if len(doc.evidence)+5>200:raise ValueError('Projekt dosáhl limitu podkladů.')
    assets={e['id']:e for e in doc.evidence}
    def load(eid):
        e=assets[eid];p=store.DATA/'evidence'/doc.id/eid/e['filename']
        if hashlib.sha256(p.read_bytes()).hexdigest()!=e['sha256']:raise ValueError('Změněný zdrojový soubor.')
        return read_ply(p)
    indoor=load(meta['interior_asset_id']);outdoor=load(meta['exterior_asset_id'])
    fit=fit_axes(indoor[:,:3],outdoor[:,:3],lounge_height_m)
    L,W,H=fit['dimensions_m'];rotation=np.array(fit['rotation']);origin=np.array(fit['origin']);scale=fit['scale']
    source_ids=[meta['interior_asset_id'],meta['exterior_asset_id'],*meta['photo_ids']]
    doc.rooms=zoning(L,W,lounge_height_m,H,source_ids,glazing_ratio)
    doc.variants=[Variant(id='insulation',name='Fasáda + střecha · 160 / 240 mm',wall_insulation_mm=160,roof_insulation_mm=240),
                  Variant(id='windows',name='Okna · Uw 1,1',wall_insulation_mm=0,window_u=1.1)]
    doc.settings.weather='CZE_BK_Brno.Turany.117230_TMYx.2011-2025.epw'
    directory=store.DATA/'thermal-models'/doc.id/f'r{doc.revision+1}';directory.mkdir(parents=True,exist_ok=True)
    mapping={}
    for source,points,role in [(meta['interior_asset_id'],indoor,'interior'),(meta['exterior_asset_id'],outdoor,'reconstructed-exterior'),(meta['combined_asset_id'],np.vstack([indoor,outdoor]),'combined')]:
        xyz=(points[:,:3]@rotation.T-origin)*scale
        path=directory/f'aligned-{role}.ply'
        with path.open('w') as f:
            f.write(f'ply\nformat ascii 1.0\ncomment Assumed metric scale; source geometry preserved\nelement vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n')
            for v,color in zip(xyz,points[:,3:6]):f.write(' '.join(map(str,[*v,*map(int,color)]))+'\n')
        a=add_file(doc,path,'mesh',role,True);a.update(source='RE:BUILD · source-derived with assumed scale',source_asset_id=source)
        mapping[source]=a['id']
    path=directory/'closed-envelope.obj';mesh=shell_obj(L,W,H,path);asset=add_file(doc,path,'mesh','thermal-envelope',True);asset['source']='RE:BUILD · fitted thermal proxy'
    doc.exterior=Exterior(asset_id=mapping[meta['combined_asset_id']])
    meta.update(units='assumed_m',status='thermal-draft',energy_model=dict(test_only=True,fit=fit,aligned_assets=mapping,shell_asset_id=asset['id'],closure=mesh,
                lounge_height_m=lounge_height_m,glazing_ratio=glazing_ratio,zones=len(doc.rooms),storeys=2,source_ids=source_ids))
    meta['warnings']=[
        f'TECHNICKÝ TEST: měřítko vychází z předpokládané výšky sálu {lounge_height_m:g} m. Rozměry nejsou geodeticky zaměřené.',
        'Hlavní směry a rozteče fasád jsou fitované na skutečné body. Chybějící části jsou uzavřeny pravidelnými rovinami; portikus a terasy nejsou vytápěnou obálkou.',
        'Dvě podlaží, horní půdorys a obvod/jádro jsou zjednodušené tepelné bloky. Rozdělení nesleduje všechny skutečné místnosti ani schodiště.',
        f'Prosklení {glazing_ratio*100:g} %, U, provoz, sever 0° a počasí Brno-Tuřany jsou testovací předpoklady; nejde o ověřenou spotřebu Graham Hall.',
        'Kalibraci kamer a původní zarovnání interiéru/exteriéru dodal dataset; automatické spojení neznámých skenů není tímto testem ověřené.']
    doc.reconstruction=meta
    report=validate(doc)
    if not report['valid']:raise ValueError('; '.join(e['message'] for e in report['errors']))
    report_path=directory/'thermal-reconstruction.json';report_path.write_text(json.dumps(meta['energy_model'],ensure_ascii=False,indent=2))
    report_asset=add_file(doc,report_path,'document','thermal-report',True);report_asset['source']='RE:BUILD · reconstruction audit'
    return doc
