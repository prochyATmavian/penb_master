"""Room registration with explicit correspondences and immutable source scans.

Diagnostics never infer a topology from proximity alone. Registration keeps
metric scale, room shape, window dimensions and heights exactly unchanged.
"""
import math
import numpy as np
from shapely.geometry import Polygon
from .geometry import validate


def same_level(a,b):
    if a.story is not None and b.story is not None:
        return a.story==b.story
    return abs(a.elevation-b.elevation)<=.25


def diagnose(doc,max_gap_m=.5):
    gaps=[];overlaps=[];levels=[]
    for i,a in enumerate(doc.rooms):
        pa=Polygon(a.polygon)
        if not pa.is_valid:continue
        for b in doc.rooms[i+1:]:
            if not same_level(a,b):continue
            pb=Polygon(b.polygon)
            if not pb.is_valid:continue
            intersection=pa.intersection(pb).area
            if intersection>.002:
                overlaps.append(dict(rooms=[a.id,b.id],names=[a.name,b.name],area_m2=round(intersection,4),interpretation='Překryv vyžaduje kontrolu; příčina není určena.'))
            if pa.distance(pb)>max_gap_m:continue
            matches=[]
            for wa,p0 in enumerate(a.polygon):
                p0=np.array(p0);p1=np.array(a.polygon[(wa+1)%len(a.polygon)]);v=p1-p0;length=np.linalg.norm(v)
                if length<.5:continue
                v/=length;outward=np.array([v[1],-v[0]])
                for wb,q0 in enumerate(b.polygon):
                    q0=np.array(q0);q1=np.array(b.polygon[(wb+1)%len(b.polygon)]);w=q1-q0;other_length=np.linalg.norm(w)
                    if other_length<.5:continue
                    w/=other_length;dot=float(v@w)
                    if dot>-math.cos(math.radians(3)):continue
                    offsets=np.array([(q0-p0)@outward,(q1-p0)@outward])
                    gap=float(np.mean(offsets))
                    if not .001<gap<=max_gap_m:continue
                    projection=sorted([(q0-p0)@v,(q1-p0)@v]);overlap=min(length,projection[1])-max(0,projection[0])
                    if overlap<.5:continue
                    matches.append(dict(walls=[wa,wb],gap_m=round(gap,4),angle_deg=round(math.degrees(math.acos(np.clip(-dot,-1,1))),3),shared_length_m=round(float(overlap),3)))
            if matches:
                best=max(matches,key=lambda m:m['shared_length_m'])
                gaps.append(dict(rooms=[a.id,b.id],names=[a.name,b.name],**best,
                    interpretation='Možná tloušťka příčky nebo odskok skenu. Bez společných bodů nelze určit správný posun.',automatic_fix=False))
    stories={r.story for r in doc.rooms if r.story is not None}
    for story in sorted(stories):
        rs=[r for r in doc.rooms if r.story==story];z=[r.elevation for r in rs]
        if max(z)-min(z)>.01:
            levels.append(dict(story=story,min_elevation_m=min(z),max_elevation_m=max(z),spread_m=round(max(z)-min(z),4),
                interpretation='Různé úrovně mohou být schod, schodiště nebo drift. Výšky se automaticky nesjednocují.'))
    return dict(revision=doc.revision,gaps=gaps,overlaps=overlaps,level_differences=levels,
                message='Kontrola navrhuje místa k ověření, nikoli automatické slepení. Zachovejte skutečnou tloušťku stěn a rozdíly podlah.')


def preview(doc,moving_room_ids,reference_room_ids,source_points,target_points,allow_vertical_shift=False,max_rmse_m=.05):
    rooms={r.id:r for r in doc.rooms}
    moving=set(moving_room_ids);reference=set(reference_room_ids)
    if not moving or not reference or moving&reference or not (moving|reference)<=rooms.keys():
        raise ValueError('Vyberte oddělené existující místnosti pro posun a pevnou referenci.')
    if (doc.reconstruction or {}).get('energy_model'):
        raise ValueError('Zóny odvozeného benchmarku nejsou samostatné skeny k registraci.')
    a,b=np.asarray(source_points,dtype=float),np.asarray(target_points,dtype=float)
    if a.shape!=b.shape or a.ndim!=2 or a.shape[1]!=3 or not 2<=len(a)<=30 or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError('Zadejte 2–30 odpovídajících bodů XYZ v metrech a společné konvenci Z-up.')
    if not .001<=max_rmse_m<=.2:raise ValueError('Tolerance musí být 1–200 mm.')
    ac,bc=a[:,:2]-a[:,:2].mean(0),b[:,:2]-b[:,:2].mean(0)
    if np.max(np.linalg.norm(ac,axis=1))<.1 or np.max(np.linalg.norm(bc,axis=1))<.1:
        raise ValueError('Kontrolní body musí mít dostatečný vodorovný rozestup.')
    u,_,vt=np.linalg.svd(ac.T@bc);d=np.eye(2);d[-1,-1]=np.linalg.det(vt.T@u.T);rotation=vt.T@d@u.T
    translation=b[:,:2].mean(0)-rotation@a[:,:2].mean(0)
    dz=float(np.mean(b[:,2]-a[:,2])) if allow_vertical_shift else 0.
    predicted=np.column_stack([a[:,:2]@rotation.T+translation,a[:,2]+dz])
    residuals=np.linalg.norm(predicted-b,axis=1);rmse=float(np.sqrt(np.mean(residuals**2)))
    if rmse>max_rmse_m or max(residuals)>max_rmse_m*2:
        raise ValueError(f'Body se neshodují při zachování měřítka: RMSE {rmse*1000:.1f} mm. Ověřte korespondence, jednotky nebo deformaci skenu.')
    draft=doc.model_copy(deep=True);changes=[]
    for room in draft.rooms:
        if room.id not in moving:continue
        old=room.model_dump();room.polygon=[tuple(map(float,p)) for p in np.asarray(room.polygon)@rotation.T+translation]
        room.elevation+=dz
        note=f'Pracovní zarovnání podle {len(a)} společných bodů; RMSE {rmse*1000:.1f} mm. Rozměry a originální scan jsou zachované.'
        if len(room.notes)<100:room.notes.append(note)
        changes.append(dict(room_id=room.id,name=room.name,before_polygon=old['polygon'],after_polygon=room.polygon,before_elevation=old['elevation'],after_elevation=room.elevation))
    fit=dict(scale=1.,rotation_deg=float(math.degrees(math.atan2(rotation[1,0],rotation[0,0]))),translation=[*map(float,translation),dz],
             rmse_m=rmse,point_residuals_m=residuals.tolist(),moving_room_ids=sorted(moving),reference_room_ids=sorted(reference),
             source_points=a.tolist(),target_points=b.tolist(),allow_vertical_shift=allow_vertical_shift,
             method='Rigid Z-up registration from explicitly identified common points; scale fixed at 1',
             source_ids=sorted({sid for rid in moving|reference for sid in rooms[rid].source_ids}))
    draft.approved_revision=None
    draft.reconstruction=draft.reconstruction or {'method':'room-registration'}
    draft.reconstruction.setdefault('room_alignment_history',[]).append(fit)
    return dict(revision=doc.revision,fit=fit,changes=changes,before=diagnose(doc),after=diagnose(draft),validation=validate(draft),preview_document=draft.model_dump(),
                warnings=['Body musí označovat stejná fyzická místa. Protilehlé vnitřní líce příčky nejsou stejným bodem.',
                          'Výsledek není schválenou budovou. Zkontrolujte překryvy, skutečné tloušťky stěn a návaznosti podlaží.'])
