"""Human source/geometry review, independent of energy input acceptance.

Changing an HVAC default does not change geometry approval. Changing a plan,
opening or actual mesh makes the review stale. No agent mutation tool signs
this receipt, and the real building is never auto-reviewed during deployment.
"""
import copy,hashlib,json
from uuid import uuid4
from typing import Literal
from pydantic import Field
from shapely.geometry import Polygon
from .models import Model

class Receipt(Model):
    id:str
    geometry_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    reviewed_revision:int
    created:str
    actor:Literal['human_ui']='human_ui'
    extraction_checked:Literal[True]
    model_checked:Literal[True]
    scope_note:str=Field(min_length=10,max_length=3000)

class Ledger(Model):
    version:Literal[1]=1
    receipts:list[Receipt]=Field(default_factory=list,max_length=1000)

class Request(Model):
    revision:int
    geometry_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    extraction_checked:Literal[True]
    model_checked:Literal[True]
    scope_note:str=Field(min_length=10,max_length=3000)

def signature(doc):
    workspace=(doc.reconstruction or {}).get('drawing_workspace') or {}
    features=[{k:v for k,v in f.items() if k not in ('properties',)} for f in workspace.get('features',[])]
    geometric_rooms=[r.model_dump(mode='json',include={'id','name','polygon','holes','height','elevation','story','source_room_id','source_ids','origin','notes','volume_override_m3','roof_uncapped'}) for r in doc.rooms]
    geometric_building={k:doc.building.get(k) for k in ('parts','room_spaces','apertures','terrain','level_connections','input_rooms')} if doc.building else None
    payload=dict(project_id=doc.id,rooms=geometric_rooms,building=geometric_building,
        recipe=(doc.reconstruction or {}).get('document_recipe'),
        drawings=dict(views=workspace.get('views',[]),features=features,links=workspace.get('links',[])),
        sources=[{k:e.get(k) for k in ('id','sha256','pages')} for e in doc.evidence if not e.get('generated') and not e.get('actual_state_photo')],
        north=doc.settings.north,registration=(doc.site_context or {}).get('registration'))
    # Model defaults may be integer0 before persistence and float0.0 after
    # Pydantic reload; equal geometry must keep the same review fingerprint.
    def normalized(v):
        if type(v) in (int,float):return float(v)
        if isinstance(v,dict):return {k:normalized(x) for k,x in v.items()}
        if isinstance(v,(tuple,list)):return [normalized(x) for x in v]
        return v
    return hashlib.sha256(json.dumps(normalized(payload),sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def state(doc):
    ledger=Ledger.model_validate(doc.model_review or {});sha=signature(doc)
    latest=ledger.receipts[-1] if ledger.receipts else None
    current=bool(latest and latest.geometry_sha256==sha)
    return dict(project_id=doc.id,revision=doc.revision,geometry_sha256=sha,
        has_model=bool(doc.rooms or (doc.building or {}).get('parts')),current=current,
        status='reviewed' if current else 'stale' if latest else 'not_reviewed',
        receipt=latest.model_dump(mode='json') if latest else None,
        model_url='/?project='+doc.id+'&view=model&review=geometry',
        extraction_url='/?project='+doc.id+'&view=sources&step=extraction',
        next_url='/?project='+doc.id+'&view=penb&step=presets',
        policy='Uživatel porovná přepis a3D se zvolenými podklady v uvedeném rozsahu. Kontrola není vydáním PENB ani nezávislým zaměřením reality.')

def require_current(doc):
    if not state(doc)['current']:
        raise ValueError('Nejprve dokončete a uživatelsky zkontrolujte extrakci a3D model. Předvolby a provoz se přiřazují až poté v části PENB.')

def record(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: načtěte model.')
    s=state(doc)
    if body.geometry_sha256!=s['geometry_sha256']:raise ValueError('Geometrie nebo podklady se změnily; model znovu prohlédněte.')
    if not s['has_model']:raise ValueError('Nejprve vytvořte3D model.')
    if (doc.reconstruction or {}).get('drawing_workspace'):
        from .drawing_workspace import state as drawing_state
        if not drawing_state(doc)['current']:raise ValueError('Nejprve obnovte a zkontrolujte aktuální překryv extrakce; podklady nebo geometrie se změnily.')
    from .physical_integrity import assess
    physical=assess(doc)
    if physical['applicable'] and not physical['passed']:raise ValueError('Nejprve opravte fyzické chyby modelu: '+str(physical['issues'][:3]))
    if any(not Polygon(r.polygon,r.holes).is_valid for r in doc.rooms):raise ValueError('Půdorysná geometrie není platná.')
    from .store import now
    ledger=Ledger.model_validate(doc.model_review or {})
    ledger.receipts.append(Receipt(id=uuid4().hex,geometry_sha256=s['geometry_sha256'],reviewed_revision=doc.revision,
        created=now(),extraction_checked=True,model_checked=True,scope_note=body.scope_note))
    out=doc.model_copy(deep=True);out.model_review=ledger.model_dump(mode='json');return out
