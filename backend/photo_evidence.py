"""Photograph regions linked to actual physical model elements, never geometry edits."""
import copy
import hashlib
import json
from typing import Literal
from uuid import uuid4
import numpy as np
from pydantic import Field, model_validator
from .models import Model
from . import store


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


class Annotation(Model):
    id:str=Field(default_factory=lambda:'photo-'+uuid4().hex,min_length=1,max_length=100,pattern=r'^[A-Za-z0-9_-]+$')
    asset_id:str
    part_id:str
    target_ids:list[str]=Field(default_factory=list,max_length=1000)
    label:str=Field(default='',max_length=200)
    region:list[tuple[float,float]]=Field(default_factory=list,max_length=100)
    model_point:tuple[float,float,float]|None=None
    note:str=Field(default='',max_length=2000)
    depicted_state:Literal['existing','proposed','unknown']='unknown'
    missing_kind:Literal['window','door','other']|None=Field(default=None,exclude_if=lambda value:value is None)
    absent_in_reality:bool=Field(default=False,exclude_if=lambda value:not value)
    use_for_actual_state:bool=Field(default=False,exclude_if=lambda value:not value)
    origin:Literal['manual','ai']='manual'

    @model_validator(mode='after')
    def polygon(self):
        if self.region:
            from shapely.geometry import Polygon
            if len(self.region)<3 or any(not(0<=x<=1 and 0<=y<=1) for x,y in self.region):raise ValueError('Oblast fotografie musí ležet uvnitř snímku v souřadnicích0–1.')
            p=Polygon(self.region)
            if not p.is_valid or p.area<.00001:raise ValueError('Označte platnou nenulovou oblast fotografie.')
        return self


class Saved(Annotation):
    source_sha256:str
    part_ids:list[str]
    target_geometry_sha256:str
    source_revision:int
    created:str
    updated:str
    archived:bool=False


class Stored(Model):
    version:Literal[1]=1
    annotations:dict[str,Saved]=Field(default_factory=dict,max_length=2000)
    events:list[dict]=Field(default_factory=list,max_length=10000)
    actual_review:dict|None=Field(default=None,exclude_if=lambda value:value is None)


class Change(Model):
    revision:int
    evidence_sha256:str
    operation:Literal['upsert','archive']='upsert'
    annotation:Annotation|None=None
    annotation_id:str|None=None
    actor:Literal['manual','ai']='manual'


def ledger(doc):return Stored.model_validate(doc.photo_evidence or {})


def targets(doc):
    parts=(doc.building or {}).get('parts',[]);groups={};rooms={r.id:r for r in doc.rooms}
    for p in parts:
        if p['kind'] in ('terrain','frame','panel'):continue
        opening=(p.get('details') or {}).get('source_opening_id') or (p.get('details') or {}).get('canonical_opening_id')
        key=(p['kind'],opening) if opening and p['kind'] in ('window','door') else (p['kind'],p['id'])
        groups.setdefault(key,[]).append(p)
    result=[]
    kinds=dict(facade='Stěna',partition='Příčka',window='Okno',door='Dveře',roof='Střecha',slab='Podlaha / strop',stair='Schodiště')
    for (kind,key),items in groups.items():
        items=sorted(items,key=lambda p:p['id'])
        ids=[p['id'] for p in items];hosts=list(dict.fromkeys(i for p in items for i in p.get('room_ids',[])))
        vertices=np.asarray([v for p in items for v in p['vertices']],dtype=float)
        result.append(dict(id=ids[0],part_ids=ids,kind=kind,label=(key if kind in ('window','door') else items[0]['name']),kind_label=kinds.get(kind,kind),
            context=' / '.join(rooms[i].name for i in hosts if i in rooms),room_ids=hosts,stories=sorted({rooms[i].story for i in hosts if i in rooms and rooms[i].story is not None}),
            geometry_sha256=digest([{k:p.get(k) for k in ('id','kind','vertices','faces')}for p in items]),
            bounds=[vertices.min(axis=0).tolist(),vertices.max(axis=0).tolist()]))
    return result


def source_photos(doc):
    return [dict(id=e['id'],filename=e['filename'],sha256=e['sha256'],preview_url=f'/api/projects/{doc.id}/assets/{e["id"]}/preview',original_url=f'/api/projects/{doc.id}/assets/{e["id"]}',
        **({'actual_state':True} if e.get('actual_state_photo') else {})) for e in doc.evidence if e['kind']=='photo' and not e.get('generated')]


def signature(doc,catalog=None):
    return digest(dict(ledger=ledger(doc).model_dump(mode='json'),sources=source_photos(doc),targets={t['id']:t['geometry_sha256'] for t in (catalog if catalog is not None else targets(doc))}))


def selected_targets(annotation,catalog):
    by={pid:t for t in catalog for pid in t['part_ids']}
    selected={}
    for id_ in annotation.target_ids or [annotation.part_id]:
        if id_ not in by:raise ValueError('Vybraný prvek modelu neexistuje: '+id_)
        selected[by[id_]['id']]=by[id_]
    if annotation.part_id not in by or by[annotation.part_id]['id'] not in selected:raise ValueError('Bodový cíl musí být součástí vybrané plochy.')
    return sorted(selected.values(),key=lambda t:t['id'])


def target_signature(selected):
    # Preserve every existing single-element annotation without migration.
    return selected[0]['geometry_sha256'] if len(selected)==1 else digest([(t['id'],t['geometry_sha256'])for t in selected])


def state(doc):
    catalog=targets(doc);by={pid:t for t in catalog for pid in t['part_ids']};photos=source_photos(doc);sources={p['id']:p for p in photos};items=[]
    removals={r['annotation_id']:r for entry in (doc.reconstruction or {}).get('opening_repair_history',[]) for r in entry.get('photo_absences',[])}
    for a in ledger(doc).annotations.values():
        target=by.get(a.part_id);source=sources.get(a.asset_id)
        try:selected=selected_targets(a,catalog)
        except ValueError:selected=[]
        removal=removals.get(a.id)
        resolved=bool(a.absent_in_reality and removal and removal['source_sha256']==a.source_sha256 and
            removal['part_ids']==a.part_ids and not any(id_ in by for id_ in a.part_ids))
        issues=[]
        if not source or source['sha256']!=a.source_sha256:issues.append('Fotografie chybí nebo se změnila.')
        if not resolved and (not selected or target_signature(selected)!=a.target_geometry_sha256 or {pid for t in selected for pid in t['part_ids']}!=set(a.part_ids)):issues.append('Prvek modelu chybí nebo se změnil; přiřazení znovu ověřte.')
        label=a.label or (removal['target_label'] if resolved else selected[0]['label'] if len(selected)==1 else f"Plocha · {len(selected)} {'prvky' if len(selected)<5 else 'prvků'}" if selected else a.part_id)
        items.append(dict(**a.model_dump(mode='json'),current=not issues,issues=issues,target_label=label,target_labels=[t['label'] for t in selected],
            target_context=' / '.join(dict.fromkeys(t['context'] for t in selected)),**({'resolved_by_repair':True} if resolved and not issues else {})))
    return dict(project_id=doc.id,revision=doc.revision,evidence_sha256=signature(doc,catalog),photos=photos,targets=catalog,annotations=items,
        schemas=dict(change=Change.model_json_schema(),annotation=Annotation.model_json_schema()),
        coordinate_system='region: normalized0–1 of the EXIF-upright preview, origin top-left. model_point: original local model XYZ metres.',
        policy='Photograph correspondence only. No metric rectification, material/U acceptance, geometry edit, completed visit or human review is implied.')


def distance_to_mesh(point,part):
    """Exact point/triangle distance without optional spatial-index libraries."""
    p=np.asarray(point,float);best=float('inf');vertices=np.asarray(part['vertices'],float)
    for face in part['faces']:
        a,b,c=vertices[face];ab=b-a;ac=c-a;normal=np.cross(ab,ac);nn=float(normal@normal)
        if nn>1e-20:
            q=p-normal*((p-a)@normal)/nn;v=q-a
            d00=ab@ab;d01=ab@ac;d11=ac@ac;den=d00*d11-d01*d01
            u=(d11*(v@ab)-d01*(v@ac))/den;w=(d00*(v@ac)-d01*(v@ab))/den
            if u>=-1e-9 and w>=-1e-9 and u+w<=1+1e-9:best=min(best,float(np.linalg.norm(p-q)))
        for x,y in ((a,b),(b,c),(c,a)):
            edge=y-x;length=float(edge@edge);t=float(np.clip((p-x)@edge/length,0,1)) if length else 0
            best=min(best,float(np.linalg.norm(p-x-t*edge)))
    return best


def change(doc,body):
    if doc.revision!=body.revision or signature(doc)!=body.evidence_sha256:raise ValueError('Změnila se revize, fotografie nebo model. Obnovte aktuální přiřazení.')
    l=ledger(doc);now=store.now()
    if body.operation=='archive':
        item=l.annotations.get(body.annotation_id)
        if not item:raise ValueError('Přiřazení neexistuje.')
        if body.actor=='ai' and item.origin=='manual':raise ValueError('AI nesmí odstranit ruční přiřazení.')
        item.archived=True;item.updated=now;id_=item.id
    else:
        if not body.annotation:raise ValueError('Chybí přiřazení fotografie.')
        a=body.annotation;source=next((e for e in source_photos(doc) if e['id']==a.asset_id),None)
        if not source:raise ValueError('Vyberte původní fotografii nahranou do tohoto projektu.')
        selected=selected_targets(a,targets(doc))
        if a.missing_kind and (a.depicted_state!='existing' or len(selected)!=1):
            raise ValueError('Chybějící prvek označte na fotografii reálného stavu a přiřaďte ho k jedné konstrukci.')
        if a.missing_kind in ('door','window') and selected[0]['kind'] not in ('facade','partition'):
            raise ValueError('Chybějící okno nebo dveře přiřaďte k jejich stěně.')
        if a.absent_in_reality and (a.missing_kind or a.depicted_state!='existing' or len(selected)!=1):
            raise ValueError('Pro prvek chybějící ve skutečnosti vyberte jednu konkrétní konstrukci a fotografii reálného stavu.')
        if a.use_for_actual_state and a.depicted_state!='existing':
            raise ValueError('Pro kontrolu reálného stavu použijte fotografii stávající budovy.')
        old=l.annotations.get(a.id)
        if old and old.origin=='manual' and (body.actor=='ai' or a.origin=='ai'):raise ValueError('AI nesmí přepsat ruční přiřazení.')
        if body.actor!=a.origin:raise ValueError('Původ přiřazení neodpovídá zapisujícímu.')
        if a.model_point is not None:
            part=next(p for p in doc.building['parts'] if p['id']==a.part_id)
            if distance_to_mesh(a.model_point,part)>.05:raise ValueError('Zvolený bod neleží na povrchu vybraného prvku modelu.')
        raw=a.model_dump(mode='json');raw['target_ids']=[t['id'] for t in selected]
        l.annotations[a.id]=Saved(**raw,source_sha256=source['sha256'],part_ids=sorted({pid for t in selected for pid in t['part_ids']}),target_geometry_sha256=target_signature(selected),source_revision=doc.revision,created=old.created if old else now,updated=now)
        id_=a.id
    l.events.append(dict(id=uuid4().hex,operation=body.operation,annotation_id=id_,revision=doc.revision,actor=body.actor,created=now,before=copy.deepcopy((doc.photo_evidence or {}).get('annotations',{}).get(id_))))
    out=doc.model_copy(deep=True);out.photo_evidence=l.model_dump(mode='json');return out


def preserve(current,doc,actor):
    if doc.photo_evidence is None:doc.photo_evidence=copy.deepcopy(current.photo_evidence);return
    if current.photo_evidence==doc.photo_evidence:return
    if actor!='photo-evidence':raise ValueError('Fotografická přiřazení ukládejte jejich vyhrazenou funkcí.')
    before=ledger(current);after=ledger(doc)
    if any(id_ not in after.annotations for id_ in before.annotations):raise ValueError('Přiřazení se archivují, jejich historie se nemaže.')
    if after.events[:len(before.events)]!=before.events:raise ValueError('Historii fotografických přiřazení nelze přepsat.')
