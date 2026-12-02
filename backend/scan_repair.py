"""Bounded rigid registration proposals for scans of vertically stacked storeys.

This is geometric optimisation, guided by a declared building assumption and
photo observations from an agent. It is not monocular metric reconstruction.
"""
import math
import numpy as np
from shapely.geometry import Polygon
from .geometry import validate


def samples(polygon,n=160):
    p=np.asarray(polygon,float);v=np.roll(p,-1,axis=0)-p;length=np.linalg.norm(v,axis=1);total=np.sum(length)
    if total<1 or np.any(length<1e-8):raise ValueError('Obrys není vhodný pro zarovnání.')
    ends=np.cumsum(length);t=np.arange(n)*total/n;idx=np.searchsorted(ends,t,side='right');starts=np.r_[0,ends[:-1]]
    return p[idx]+v[idx]*((t-starts[idx])/length[idx])[:,None]


def nearest(points,polygon):
    p=np.asarray(polygon,float);v=np.roll(p,-1,axis=0)-p;den=np.sum(v*v,axis=1)
    t=np.clip(np.sum((points[:,None,:]-p[None,:,:])*v[None,:,:],axis=2)/den,0,1)
    projected=p[None,:,:]+t[:,:,None]*v[None,:,:]
    d=np.sum((points[:,None,:]-projected)**2,axis=2);idx=np.argmin(d,axis=1)
    return projected[np.arange(len(points)),idx],np.sqrt(d[np.arange(len(points)),idx])


def rigid(a,b):
    ac=a-a.mean(0);bc=b-b.mean(0);u,_,vt=np.linalg.svd(ac.T@bc);d=np.eye(2);d[-1,-1]=np.linalg.det(vt.T@u.T);r=vt.T@d@u.T
    return r,b.mean(0)-r@a.mean(0)


def boundary_error(source,target):
    a=samples(source);b=samples(target);_,da=nearest(a,target);_,db=nearest(b,source);d=np.r_[da,db]
    return dict(rmse_m=float(np.sqrt(np.mean(d*d))),p95_m=float(np.percentile(d,95)),max_m=float(np.max(d)))


def fit_outline(source,target,max_angle_deg=12):
    a=samples(source);b=samples(target);poly=np.asarray(source,float);fixed=np.asarray(target,float);fits=[]
    for angle in np.linspace(-max_angle_deg,max_angle_deg,13):
        theta=math.radians(float(angle));r=np.array([[math.cos(theta),-math.sin(theta)],[math.sin(theta),math.cos(theta)]]);t=b.mean(0)-r@a.mean(0)
        for _ in range(80):
            moved=a@r.T+t;outline=poly@r.T+t
            target_points,distances=nearest(moved,fixed);source_points,back_distances=nearest(b,outline)
            # Symmetric correspondences prevent one short wall attracting the
            # whole floor. Trim small notches/outliers, without resizing shapes.
            keep=distances<=np.quantile(distances,.85);back=back_distances<=np.quantile(back_distances,.85)
            dr,dt=rigid(np.vstack([moved[keep],source_points[back]]),np.vstack([target_points[keep],b[back]]))
            r=dr@r;t=dr@t+dt
            if np.linalg.norm(dt)<1e-7 and abs(dr[1,0])<1e-7:break
        angle=math.degrees(math.atan2(r[1,0],r[0,0]));moved=poly@r.T+t;metrics=boundary_error(moved,fixed)
        if abs(angle)<=max_angle_deg and np.linalg.norm(r@a.mean(0)+t-a.mean(0))<=3:
            fits.append((metrics['rmse_m'],r,t,metrics))
    if not fits:raise ValueError('Odhad přesahuje bezpečný rozsah ±12° / 3 m. Použijte společné body nebo jiné referenční patro.')
    _,r,t,metrics=min(fits,key=lambda fit:fit[0])
    return r,t,metrics


def analyse(doc):
    report=(doc.reconstruction or {}).get('roomplan_report')
    if not report:raise ValueError('Nejprve importujte RoomPlan se zdrojovými stěnami a vazbami otvorů.')
    ordered=sorted(doc.rooms,key=lambda room:room.elevation);levels=[]
    for low,high in zip(ordered,ordered[1:]):
        if low.story==high.story:continue
        levels.append(dict(lower=low.id,upper=high.id,floor_spacing_m=high.elevation-low.elevation,
                           unmodelled_vertical_gap_m=high.elevation-(low.elevation+low.height)))
    return dict(revision=doc.revision,source_scans=report['scans'],internal_features=report['interior_features'],issues=report['issues'],history=(doc.reconstruction or {}).get('scan_repair_history',[]),
                vertical_connections=levels,photo_observations=(doc.reconstruction or {}).get('photo_observations',[]),
                photo_ids=[e['id'] for e in doc.evidence if e['kind']=='photo' and not e.get('generated')],
                limitations=['Poloha pater se odhaduje za předpokladu společného obrysu. Neshoda obrysů zůstává viditelná.',
                             'Výšky, tloušťky stropů a vnitřní zónování se touto opravou nemění. Fotografie bez kalibrace nejsou měření v metrech.'])


def preview(doc,reference_room_id,same_outline=False):
    analyse(doc)
    if not same_outline:raise ValueError('Nejprve potvrďte, že podlaží mají přibližně společný vnější obrys.')
    reference=next((r for r in doc.rooms if r.id==reference_room_id),None)
    if not reference:raise ValueError('Referenční patro neexistuje.')
    stories=[r.story for r in doc.rooms]
    if any(s is None for s in stories) or len(set(stories))!=len(stories) or len(stories)<2:
        raise ValueError('Automatický návrh nyní vyžaduje právě jeden souvislý scan na každé označené patro. Pro samostatné místnosti použijte společné body.')
    draft=doc.model_copy(deep=True);changes=[]
    for room in draft.rooms:
        if room.id==reference.id:continue
        difference=abs(Polygon(room.polygon).area/Polygon(reference.polygon).area-1)
        if difference>.15:raise ValueError(f'{room.name}: plochy se liší o {difference*100:.1f} %. Společný obrys nelze bezpečně předpokládat.')
        r,t,metrics=fit_outline(room.polygon,reference.polygon);before=boundary_error(room.polygon,reference.polygon)
        if metrics['rmse_m']>.25 or metrics['p95_m']>.5:raise ValueError(f'{room.name}: po zarovnání zůstává příliš velká odchylka; potřeba společných bodů nebo rozlišení skutečně odlišného obrysu.')
        old=room.polygon;room.polygon=[tuple(map(float,p)) for p in np.asarray(old)@r.T+t]
        fit=dict(room_id=room.id,reference_room_id=reference.id,rotation_deg=math.degrees(math.atan2(r[1,0],r[0,0])),translation=[float(t[0]),float(t[1]),0.],scale=1.,
                 before=before,after=metrics,area_difference_pct=difference*100,before_polygon=old,after_polygon=room.polygon,confidence='proposal-requires-visual-review')
        changes.append(fit);room.notes.append(f'Návrh zarovnání pater podle společného obrysu; zbývající RMSE {metrics["rmse_m"]:.3f} m. Výšky a rozměry zachované, vizuálně ověřit.')
        for field in ('source_surfaces','interior_features','issues'):
            for feature in draft.reconstruction['roomplan_report'][field]:
                if feature['room_id']!=room.id:continue
                points=np.asarray(feature.get('working_vertices',feature['vertices']))
                feature['working_vertices']=np.column_stack([points[:,:2]@r.T+t,points[:,2]]).tolist()
    draft.approved_revision=None
    draft.reconstruction.setdefault('scan_repair_history',[]).append(dict(method='bounded symmetric trimmed 2D ICP; rigid, scale fixed',assumption='Storeys share approximately the same external outline, confirmed by user',reference_room_id=reference.id,changes=changes,
                                                                        photo_observations=draft.reconstruction.get('photo_observations',[])))
    return dict(revision=doc.revision,changes=changes,preview_document=draft.model_dump(),validation=validate(draft),audit=analyse(draft),
                method='Geometrický návrh + doložená pozorování fotografií od Codexu; žádné domyšlené metrické rozměry z fotografie.')


def write_working_reference(doc,path):
    lines=['# Registered RoomPlan measured source surfaces, Z-up; source vertices preserved in report.'];offset=0
    from shapely.ops import triangulate
    for feature in doc.reconstruction['roomplan_report']['source_surfaces']:
        vertices=feature.get('working_vertices',feature['vertices']);lines.append('o '+feature['room_id']+'_'+feature['kind'])
        if feature['kind']=='floor':
            poly=Polygon([p[:2] for p in vertices]);faces=[[[x,y,vertices[0][2]] for x,y in list(tri.exterior.coords)[:3]] for tri in triangulate(poly) if poly.covers(tri)]
        else:faces=[[vertices[0],vertices[j],vertices[j+1]] for j in range(1,len(vertices)-1)]
        for face in faces:
            lines.extend('v '+' '.join(f'{v:.7f}' for v in p) for p in face);lines.append(f'f {offset+1} {offset+2} {offset+3}');offset+=3
    path.write_text('\n'.join(lines)+'\n')
