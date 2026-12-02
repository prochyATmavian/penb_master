"""Source provenance and explicit facade coverage; absence of data is not absence of windows.

URLs are attribution only, never fetched. Visual observations remain agent-declared.
"""
from collections import defaultdict
import math
from typing import Literal
from urllib.parse import urlsplit

import numpy as np
from pydantic import Field, model_validator
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from .models import Model
from . import store, building_completion as mesh


class Source(Model):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$',max_length=100)
    kind: Literal['footprint','ortho','dmp','dmr','photo','plan','scan','report']
    asset_ids: list[str] = Field(default_factory=list,max_length=100)
    bundle_id: str | None = None
    urls: list[str] = Field(min_length=1,max_length=20)
    publisher: str = Field(min_length=2,max_length=300)
    captured: str | None = Field(default=None,max_length=200)
    retrieved: str = Field(min_length=4,max_length=100)
    license: str = Field(min_length=3,max_length=500)
    identity_basis: str = Field(min_length=10,max_length=3000)
    use: Literal['geometry','appearance','context','reference_only','rejected']
    note: str = Field(min_length=5,max_length=3000)

    @model_validator(mode='after')
    def valid(self):
        for u in self.urls:
            p=urlsplit(u)
            if p.scheme not in ('https','http') or not p.hostname or p.username or p.password:
                raise ValueError('Zdroj vyžaduje veřejnou HTTP(S) adresu bez přístupových údajů.')
        if self.use!='rejected' and not self.asset_ids and not self.bundle_id:
            raise ValueError('Použitý zdroj musí mít zachovaný originál nebo ověřený mapový výřez.')
        return self


class Facade(Model):
    face_id: str
    visibility: Literal['full','partial','occluded','unseen']
    openings: Literal['complete','partial','unknown']
    source_ids: list[str] = Field(default_factory=list,max_length=30)
    observation: str = Field(min_length=5,max_length=3000)
    uncertainty: str = Field(min_length=5,max_length=3000)
    next_action: str = Field(min_length=5,max_length=3000)

    @model_validator(mode='after')
    def consistent(self):
        if self.visibility!='full' and self.openings=='complete':
            raise ValueError('Neúplný nebo zakrytý pohled nemůže potvrdit úplný seznam otvorů.')
        if self.visibility in ('unseen','occluded') and self.openings!='unknown':
            raise ValueError('Neviděná nebo zcela zakrytá fasáda má neznámé otvory.')
        if self.visibility in ('full','partial') and not self.source_ids:
            raise ValueError('Prohlédnutá fasáda vyžaduje konkrétní obrazový podklad.')
        return self


class Request(Model):
    revision: int
    sources: list[Source] = Field(min_length=1,max_length=200)
    facades: list[Facade] = Field(default_factory=list,max_length=200)
    known_gaps: list[str] = Field(default_factory=list,max_length=100)
    reviewed_by: str = Field(default='Codex',min_length=1,max_length=100)


def signature(doc):
    from .reconstruction_review import signature as geometry_signature, source_hashes
    return mesh.stamp(dict(geometry=geometry_signature(doc),sources=source_hashes(doc),
                           registration=(doc.site_context or {}).get('registration')))


def facades(doc):
    """Exact outline segments, grouped by direction only for presentation, never simplified geometry."""
    if not doc.rooms:return []
    footprint=unary_union([Polygon(r.polygon,r.holes) for r in doc.rooms])
    polys=list(footprint.geoms) if hasattr(footprint,'geoms') else [footprint]
    north=(doc.site_context or {}).get('registration',{}).get('north_deg',doc.settings.north)
    result=[]
    for p in polys:
        rings=[list(orient(p,sign=1).exterior.coords)] + [list(r.coords) for r in orient(p,sign=1).interiors]
        for ring in rings:
            for a,b in zip(ring,ring[1:]):
                length=math.dist(a,b)
                if length<.05:continue
                normal=np.array([b[1]-a[1],a[0]-b[0]])/length
                azimuth=(math.degrees(math.atan2(normal[0],normal[1]))+north)%360
                cardinal=['sever','severovýchod','východ','jihovýchod','jih','jihozápad','západ','severozápad'][int((azimuth+22.5)//45)%8]
                key=sorted([list(map(lambda v:round(v,5),a)),list(map(lambda v:round(v,5),b))])
                result.append(dict(id='face-'+mesh.stamp(key)[:12],a=list(a),b=list(b),length_m=length,
                    azimuth_deg=azimuth,direction=cardinal,
                    scope='Vnější půdorysný úsek přes všechny výškové úrovně; nejde o potvrzené dělení pater.'))
    return sorted(result,key=lambda x:x['id'])


def save(doc,body):
    from . import site_context
    if len({s.id for s in body.sources})!=len(body.sources) or len({f.face_id for f in body.facades})!=len(body.facades):
        raise ValueError('Duplicitní zdroj nebo úsek fasády.')
    assets={a['id']:a for a in doc.evidence if not a.get('generated')}
    for s in body.sources:
        if not set(s.asset_ids)<=assets.keys():raise ValueError('Zdroj odkazuje na neexistující originál.')
        if s.bundle_id:site_context.bundle(s.bundle_id,verify=True)
    faces={f['id'] for f in facades(doc)};sources={s.id:s for s in body.sources}
    for f in body.facades:
        if f.face_id not in faces or not set(f.source_ids)<=sources.keys():raise ValueError('Neexistující fasáda nebo zdroj.')
        for sid in f.source_ids:
            s=sources[sid]
            if s.use=='rejected':raise ValueError('Odmítnutý zdroj nelze použít k potvrzení fasády.')
        if f.visibility in ('full','partial'):
            visual=[sources[s] for s in f.source_ids if sources[s].kind in ('photo','plan','scan') and sources[s].use not in ('rejected','reference_only')]
            if not visual:raise ValueError('Ortofoto, výškový rastr ani textový report nedokládají úplné otvory fasády.')
            if not any(assets[a].get('pages',0)>0 for s in visual for a in s.asset_ids):
                raise ValueError('Prohlídka fasády vyžaduje obrazový originál, nikoli pouze odkaz nebo mapový výřez.')
    draft=doc.model_copy(deep=True);draft.reconstruction=draft.reconstruction or {}
    draft.reconstruction['public_source_review']=dict(**body.model_dump(exclude={'revision'}),source_revision=doc.revision,
        input_signature=signature(doc),created=store.now(),
        meaning='Agent-declared source matching and image inspection, not independent certification of visual or metric accuracy.')
    return draft


def state(doc):
    saved=(doc.reconstruction or {}).get('public_source_review') or {}
    current=bool(saved and saved.get('input_signature')==signature(doc))
    reviewed={f['face_id']:f for f in saved.get('facades',[])};rows=[]
    for f in facades(doc):
        entry=reviewed.get(f['id']) if current else None
        rows.append({**f,**(entry or dict(visibility='unseen',openings='unknown',source_ids=[],
            observation='Pro tento úsek není aktuální prohlídka všech výškových úrovní.',
            uncertainty='Chybějící nebo zastaralý pohled nedokládá absenci oken.',next_action='Dohledat pohled na tuto stranu; nevkládat smyšlené otvory.'))})
    length=sum(f['length_m'] for f in rows)
    gaps=[*saved.get('known_gaps',[])]
    missing=[f['id'] for f in rows if f['openings']!='complete']
    if missing:gaps.append(f'Neúplný seznam otvorů na {len(missing)} úsecích obálky; nula vložených oken není potvrzení jejich absence.')
    if not current:gaps.append('Původ zdrojů a pokrytí fasád nejsou aktuálně posouzené.')
    return dict(current=current,reviewed=bool(saved),sources=saved.get('sources',[]),facades=rows,
        complete_opening_inventory=bool(current and rows and not missing and not saved.get('known_gaps')),
        perimeter_m=length,fully_reviewed_perimeter_fraction=(sum(f['length_m'] for f in rows if f['openings']=='complete')/length if length else 0),
        incomplete_facades=len(missing),known_gaps=saved.get('known_gaps',[]),gaps=gaps,
        meaning='Pokrytí fasád není metrická přesnost. Ortofoto ani úspěšný kompilátor nepotvrzují skryté výplně; chybějící pohled není bezokenná stěna.')
