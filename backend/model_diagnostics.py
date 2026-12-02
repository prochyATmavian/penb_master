"""Persistent, source-backed review of actual validator findings, never a waiver."""
import hashlib
from collections import Counter
from pathlib import Path
from typing import Literal
from pydantic import Field, model_validator
from .models import Model
from . import store,geometry,model_feedback,reconstruction_review


class Capture(Model):
    revision:int
    note:str=Field(min_length=10,max_length=3000)


class Decision(Model):
    id:str
    status:Literal['corrected','estimated','missing','conflict']
    note:str=Field(min_length=10,max_length=4000)
    value:str|None=Field(default=None,max_length=3000)
    next_action:str=Field(min_length=10,max_length=3000)
    source_refs:list[reconstruction_review.Source]=Field(default_factory=list,max_length=30)

    @model_validator(mode='after')
    def explicit_value(self):
        if self.status=='estimated' and not self.value:raise ValueError('Odhad vyžaduje výslovnou pracovní hodnotu.')
        if self.status=='missing' and self.value is not None:raise ValueError('Chybějící údaj musí mít value=null.')
        return self


class Review(Model):
    revision:int
    snapshot_id:str
    items:list[Decision]=Field(min_length=1,max_length=500)
    reviewed_by:str=Field(default='Codex',min_length=1,max_length=100)


def implementation():return hashlib.sha256(Path(geometry.__file__).read_bytes()).hexdigest()


def issues(doc):
    from .scan_assembly import stamp
    result=[]
    for error in geometry.validate(doc)['errors']:
        # The identity survives richer diagnostics and metadata-only revisions.
        key={k:error.get(k) for k in ['element_id','message']}
        result.append(dict(id='diag-'+stamp(key)[:20],**error))
    return result


def capture(doc,body):
    draft=doc.model_copy(deep=True);draft.reconstruction=draft.reconstruction or {}
    existing=draft.reconstruction.get('diagnostic_audit')
    if existing:raise ValueError('Výchozí audit již existuje; původní hlášení se nepřepisují. Použijte přezkum.')
    from .scan_assembly import stamp
    observed=issues(doc)
    draft.reconstruction['diagnostic_audit']=dict(snapshot_id=stamp(dict(project_id=doc.id,revision=doc.revision,issues=observed)),
        source_revision=doc.revision,geometry_sha256=model_feedback.geometry_hash(doc),source_hashes=reconstruction_review.source_hashes(doc),
        validator_sha256=implementation(),created=store.now(),note=body.note,issues=observed,reviews=[])
    return draft


def review(doc,body):
    audit=(doc.reconstruction or {}).get('diagnostic_audit')
    if not audit or body.snapshot_id!=audit['snapshot_id']:raise ValueError('Chybí odpovídající původní audit.')
    expected={i['id'] for i in audit['issues']}
    if len({i.id for i in body.items})!=len(body.items) or {i.id for i in body.items}!=expected:
        raise ValueError('Přezkum musí zahrnout právě všechna původní hlášení, bez duplicit.')
    assets={e['id']:e for e in doc.evidence if not e.get('generated')}
    current={i['id'] for i in issues(doc)};digest=model_feedback.geometry_hash(doc);code=implementation()
    records=[]
    for item in body.items:
        for ref in item.source_refs:
            if ref.asset_id not in assets or ref.page>max(1,assets[ref.asset_id].get('pages') or 1):
                raise ValueError('Neexistující zdroj nebo stránka přezkumu.')
        proof=None
        if item.status=='corrected':
            if item.id in current:raise ValueError('Hlášení stále existuje; přezkum nesmí obejít validaci.')
            if digest==audit['geometry_sha256'] and code==audit['validator_sha256']:
                raise ValueError('Chybí skutečná změna geometrie nebo validátoru.')
            proof=dict(kind='geometry' if digest!=audit['geometry_sha256'] else 'validator',revision=doc.revision,
                       geometry_sha256=digest,validator_sha256=code,absent_from_current_validation=True)
        records.append(dict(**item.model_dump(mode='json'),proof=proof))
    draft=doc.model_copy(deep=True)
    draft.reconstruction['diagnostic_audit']['reviews'].append(dict(created=store.now(),reviewed_by=body.reviewed_by,
        revision=doc.revision,geometry_sha256=digest,source_hashes=reconstruction_review.source_hashes(doc),validator_sha256=code,items=records))
    return draft


def state(doc):
    audit=(doc.reconstruction or {}).get('diagnostic_audit');current=issues(doc)
    latest=(audit.get('reviews') or [None])[-1] if audit else None
    fresh=bool(latest and latest['geometry_sha256']==model_feedback.geometry_hash(doc) and latest['validator_sha256']==implementation()
               and latest['source_hashes']==reconstruction_review.source_hashes(doc))
    decisions={i['id']:i for i in latest['items']} if latest else {}
    ids={i['id'] for i in current};original=(audit or {}).get('issues',[]);baseline={i['id'] for i in original}
    return dict(project_id=doc.id,revision=doc.revision,snapshot_id=(audit or {}).get('snapshot_id'),source_revision=(audit or {}).get('source_revision'),
        review_current=fresh,items=[dict(issue=i,review=decisions.get(i['id']),still_reported=i['id'] in ids) for i in original],
        current_errors=current,new_issues=[i for i in current if i['id'] not in baseline],
        counts=dict(Counter(i['status'] for i in decisions.values())),schema=Review.model_json_schema(),
        meaning='Odhad nebo chybějící údaj nikdy nemaže chybu validace. Opraveno vyžaduje skutečně zmizelé hlášení a změnu geometrie nebo validátoru; druh opravy se výslovně rozlišuje. Nová geometrie, zdroje nebo validátor zneplatní přezkum. Není to schválení modelu.')
