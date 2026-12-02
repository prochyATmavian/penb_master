"""Photo review after model preparation, separate from the owner questionnaire."""
from pydantic import Field
from . import data_collection, photo_evidence, source_data, store
from .models import Model


class PhotoResult(Model):
    asset_id: str
    observation: str = Field(min_length=10, max_length=3000)
    part_ids: list[str] = Field(default_factory=list, max_length=100)


class Record(Model):
    revision: int
    job_id: str
    input_sha256: str
    photos: list[PhotoResult] = Field(min_length=1, max_length=200)
    facts: list[source_data.Fact] = Field(default_factory=list, max_length=500)


def input_versions(doc):
    sources=photo_evidence.source_photos(doc)
    active=[a for a in photo_evidence.ledger(doc).annotations.values() if a.origin=='manual' and not a.archived]
    existing={a.asset_id for a in active if a.depicted_state=='existing'}
    proposed_only={a.asset_id for a in active if a.depicted_state=='proposed'}-existing
    photos=[p for p in sources if p.get('actual_state') or p['id'] not in proposed_only]
    ids={p['id'] for p in photos}
    marks=[a.model_dump(mode='json') for a in active if a.asset_id in ids]
    # Moving the same image to the photo step changes its routing, not its evidence.
    evidence=[{k:v for k,v in p.items() if k!='actual_state'} for p in photos]
    return photos,source_data.digest(dict(photos=evidence,marks=marks)),source_data.digest(dict(photos=photos,marks=marks))


def inputs(doc):
    photos,fingerprint,_=input_versions(doc)
    return photos,fingerprint


def state(doc):
    photos,fingerprint,previous=input_versions(doc)
    result=(doc.photo_evidence or {}).get('actual_review')
    current=False
    if photos and result and result['input_sha256'] in (fingerprint,previous):
        geometry=result['geometry_sha256']
        current=(geometry==data_collection.geometry_signature(doc) or
                 # Earlier approvals could include these same images as ordinary sources.
                 geometry==data_collection.geometry_signature(doc,include_actual_photos=True))
    ids=set(result['fact_ids']) if result else set()
    estimates=[dict(id=f['id'],label=f['label'] or f['property'],part=f['subject'],
                    value=f['value'],display_value=f['display_value'],unit=f['unit'],note=f['note'])
               for f in (doc.source_data or {}).get('facts',[]) if f['id'] in ids and f['status']=='estimated']
    return dict(photo_count=len(photos),photos=photos,input_sha256=fingerprint,current=current,
                ready=not photos or current,review=result if current else None,estimates=estimates if current else [])


def record(doc,body,job):
    if job['id']!=body.job_id or job['project_id']!=doc.id or job.get('stage')!='actual' or job['status']!='running':
        raise ValueError('Záznam vyžaduje běžící úlohu zpracování fotografií pro tento projekt.')
    photos,fingerprint,previous=input_versions(doc)
    if doc.revision!=body.revision or body.input_sha256 not in (fingerprint,previous) or job.get('actual_input_sha256') not in (fingerprint,previous):
        raise ValueError('Fotografie, přiřazení nebo revize se změnily. Načtěte jejich aktuální stav.')
    photo_ids={p['id'] for p in photos}
    if len(body.photos)!=len(photo_ids) or {p.asset_id for p in body.photos}!=photo_ids:
        raise ValueError('Zapište výsledek ke každé fotografii reálného stavu právě jednou.')
    known_parts={p['id'] for p in (doc.building or {}).get('parts',[])}
    existing={f['id']:f for f in (doc.source_data or {}).get('facts',[])}
    facts=[]
    for entry in body.photos:
        if set(entry.part_ids)-known_parts:raise ValueError('Výsledek odkazuje na neuložený prvek 3D modelu.')
    for fact in body.facts:
        if fact.id in existing and not existing[fact.id].get('actual_state'):
            raise ValueError('Fotografický odhad nesmí přepsat údaj z původních podkladů.')
        if fact.status not in ('documented','estimated') or not any(r.asset_id in photo_ids for r in fact.source_refs):
            raise ValueError('Nový údaj musí mít hodnotu, původ ve fotografii a stav doložený nebo odhadnutý.')
        facts.append(fact.model_copy(update={'actual_state':True,'followup_steps':[],'next_action':''}))
    draft=doc.model_copy(deep=True)
    active_ids={f.id for f in facts}
    for item in (draft.source_data or {}).get('facts',[]):
        if item.get('actual_state') and item['id'] not in active_ids:
            item.update(disposition='defer',targets=[])
    if facts:
        draft=source_data.record(draft,source_data.Record(revision=doc.revision,facts=facts),include_actual=True)
    receipt=photo_evidence.ledger(draft)
    receipt.actual_review=dict(job_id=job['id'],input_sha256=fingerprint,geometry_sha256=data_collection.geometry_signature(draft),
        photos=[p.model_dump(mode='json') for p in body.photos],fact_ids=[f.id for f in facts],created=store.now())
    draft.photo_evidence=receipt.model_dump(mode='json')
    return draft
