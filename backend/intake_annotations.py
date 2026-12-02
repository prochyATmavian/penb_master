"""User markings on source drawings, separate from traced building geometry."""
import copy
from typing import Literal
from pydantic import Field, model_validator
from .models import Model


class Region(Model):
    id: str = Field(min_length=1,max_length=100)
    asset_id: str
    page: int = Field(ge=1,strict=True)
    source_sha256: str = Field(min_length=64,max_length=64)
    category: str = Field(min_length=1,max_length=80)
    label: str = Field(default='',max_length=120)
    polygon: list[tuple[float,float]] = Field(min_length=3,max_length=100)
    candidate_id: str | None = Field(default=None,max_length=80,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def valid_region(self):
        from shapely.geometry import Polygon
        if any(not (0<=x<=1 and 0<=y<=1) for x,y in self.polygon):
            raise ValueError('Vyznačení musí ležet uvnitř zdrojové strany.')
        shape=Polygon(self.polygon)
        if not shape.is_valid or shape.area<.00001:
            raise ValueError('Vyznačte platnou nenulovou plochu bez křížení hran.')
        return self


class Selection(Model):
    # Removing the final mark is an explicit edit, not a declaration that the
    # building has no heated spaces. The immutable answer retains this action.
    regions: list[Region] = Field(max_length=500)


class Outline(Model):
    id: str = Field(min_length=1,max_length=80)
    label: str = Field(min_length=1,max_length=120)
    room_code: str = Field(default='',max_length=60)
    polygon: list[tuple[float,float]] = Field(min_length=3,max_length=100)
    basis: Literal['source_geometry','inferred'] = 'inferred'
    note: str = Field(min_length=10,max_length=1200)

    @model_validator(mode='after')
    def valid_outline(self):
        Region(id=self.id,asset_id='validation',page=1,source_sha256='0'*64,category='unknown',polygon=self.polygon)
        return self


class PreparedPage(Model):
    asset_id: str
    page: int = Field(ge=1,strict=True)
    source_sha256: str = Field(min_length=64,max_length=64)
    regions: list[Outline] = Field(max_length=1000)
    status: Literal['complete','partial']
    gaps: list[str] = Field(default_factory=list,max_length=200)
    note: str = Field(min_length=10,max_length=2000)


class Prepare(Model):
    revision: int
    questionnaire_sha256: str
    question_id: str
    pages: list[PreparedPage] = Field(min_length=1,max_length=50)


def prepared(doc,question_id,refs):
    assets={asset['id']:asset.get('sha256') for asset in doc.evidence}
    allowed={(ref['asset_id'],ref['page']) for ref in refs}
    result=[]
    for page in ((doc.intake_flow or {}).get('prepared_regions',{}).get(question_id) or {}).get('pages',[]):
        if (page['asset_id'],page['page']) not in allowed or assets.get(page['asset_id'])!=page['source_sha256']:continue
        for region in page['regions']:
            result.append({**region,**{k:page[k] for k in ('asset_id','page','source_sha256')}})
    return result


def prepare(doc,body):
    from . import intake_questions,store
    form=intake_questions.state(doc)
    if body.revision!=doc.revision or body.questionnaire_sha256!=form['questionnaire_sha256']:
        raise ValueError('Podklady nebo otázky se změnily. Načtěte aktuální přípravu ploch.')
    question=next((q for q in form['questions'] if q['id']==body.question_id and any(f['dataset']=='plan_regions' for f in q['picker_fields'])),None)
    if not question:raise ValueError('Otázka nemá výběr ploch v podkladu.')
    assets={asset['asset_id']:asset['sha256'] for asset in form['answer_documents']}
    allowed={(ref['asset_id'],ref['page']) for ref in question['references'] if ref.get('kind') in ('drawing','plan')}
    old=(doc.intake_flow or {}).get('prepared_regions',{}).get(body.question_id) or {}
    pages={(p['asset_id'],p['page']):copy.deepcopy(p) for p in old.get('pages',[])}
    selected={region['candidate_id'] for entry in form['answers'].values()
        for value in (entry.get('value',{}).get('selections',{}) if isinstance(entry.get('value'),dict) else {}).values()
        if isinstance(value,dict) for region in value.get('regions',[]) if region.get('candidate_id')}
    seen_pages=set()
    for page in body.pages:
        key=(page.asset_id,page.page)
        if key in seen_pages or key not in allowed or assets.get(page.asset_id)!=page.source_sha256:
            raise ValueError('Příprava ploch má duplicitní stranu nebo neplatný zdroj.')
        seen_pages.add(key)
        previous=pages.get(key,{})
        raw=page.model_dump(mode='json')
        if previous.get('source_sha256')==page.source_sha256:
            protected={r['id']:r for r in previous.get('regions',[]) if r['id'] in selected}
            raw['regions']=[r for r in raw['regions'] if r['id'] not in protected]+list(protected.values())
        ids=[r['id'] for r in raw['regions']]
        if len(set(ids))!=len(ids):raise ValueError('Předvyznačené plochy mají duplicitní ID.')
        if raw['status']=='complete' and (not raw['regions'] or raw['gaps']):
            raise ValueError('Úplná příprava vyžaduje plochy a žádné neuzavřené mezery.')
        pages[key]=raw
    ids=[r['id'] for p in pages.values() if assets.get(p['asset_id'])==p['source_sha256'] for r in p['regions']]
    if len(ids)!=len(set(ids)):raise ValueError('ID ploch musí být jedinečná napříč podlažími.')
    out=doc.model_copy(deep=True);ledger=copy.deepcopy((doc.intake_flow or {}).get('prepared_regions',{}))
    ledger[body.question_id]=dict(pages=list(pages.values()),updated=store.now(),
        history=[*old.get('history',[]),*([dict(pages=old['pages'],updated=old['updated'])] if old.get('pages') else [])])
    out.intake_flow={**(out.intake_flow or {}),'prepared_regions':ledger}
    return out


def fields(question,original):
    if question['requirement_id']!='zones.use' or any(f['dataset']=='plan_regions' for f in original):return original
    result=list(original)
    source=next((i for i,f in enumerate(result) if f['dataset']=='source'),None)
    if source is None and result:return result
    field=dict(id=result[source]['id'] if source is not None else 'heating_regions',
        label='Vyberte připravené prostory a určete jejich vytápění',dataset='plan_regions',
        option_ids=['heated','indirect','unheated','unknown'])
    if source is None:result.append(field)
    else:result[source]={**result[source],**field}
    return result


def references(doc,question,original):
    """Prefer actual registered plan sheets; do not infer room positions or heat."""
    assets={asset['id']:asset for asset in doc.evidence if not asset.get('generated') and not asset.get('owner_questionnaire')}
    refs=[];seen=set()
    def add(asset_id,page,label):
        asset=assets.get(asset_id)
        if not asset or not 1<=page<=(asset.get('pages') or 1) or (asset_id,page) in seen:return
        seen.add((asset_id,page))
        refs.append(dict(asset_id=asset_id,page=page,label=label,filename=asset['filename'],
                         sha256=asset['sha256'],kind='drawing'))
    for ref in original:
        if ref.get('kind') in ('plan','drawing'):add(ref['asset_id'],ref['page'],ref['label'])
    if not refs and question['requirement_id']=='zones.use':
        for fact in (doc.source_data or {}).get('facts',[]):
            if fact.get('status')!='documented' or fact.get('disposition')=='exclude':continue
            if fact.get('property') not in ('plan_sheet_availability','floor_plan','floorplan'):continue
            if any(assets.get(key,{}).get('sha256')!=sha for key,sha in fact.get('source_hashes',{}).items()):continue
            title=(fact.get('value') or {}).get('title') if isinstance(fact.get('value'),dict) else None
            for ref in fact.get('source_refs',[]):add(ref['asset_id'],ref['page'],title or fact['subject'])
    if not refs:
        # No verified sheet identity: offer original drawing/document pages for
        # the user to choose, without pretending to have identified a floorplan.
        for asset in assets.values():
            if asset.get('actual_state_photo'):continue
            if asset.get('kind')=='floorplan' or asset['filename'].lower().endswith('.pdf'):
                for page in range(1,(asset.get('pages') or 1)+1):add(asset['id'],page,f'{asset["filename"]} · strana {page}')
    return [*refs,*[ref for ref in original if (ref['asset_id'],ref['page']) not in seen]]


def chosen(selection,field,refs,documents,candidates=()):
    from .intake_choices import DATASETS
    categories=field.get('option_ids') or [option['id'] for option in DATASETS['plan_regions']]
    allowed={(ref['asset_id'],ref['page']) for ref in refs if ref.get('kind') in ('plan','drawing')}
    seen=set();regions=[]
    choices={candidate['id']:candidate for candidate in candidates}
    for region in selection.regions:
        if region.id in seen:raise ValueError('Vyznačené oblasti mají duplicitní ID.')
        seen.add(region.id)
        asset=documents.get(region.asset_id)
        if (region.asset_id,region.page) not in allowed or not asset:
            raise ValueError('Vyznačení neodkazuje na podklad této otázky.')
        if region.source_sha256!=asset['sha256']:
            raise ValueError('Podklad vyznačení se změnil. Obnovte formulář.')
        if region.category not in categories:
            raise ValueError('Vyberte platný význam vyznačené oblasti.')
        origin={}
        if region.candidate_id:
            candidate=choices.get(region.candidate_id)
            if not candidate or any(getattr(region,key)!=candidate[key] for key in ('asset_id','page','source_sha256')) or region.polygon!=[tuple(point) for point in candidate['polygon']]:
                raise ValueError('Vybraná plocha se změnila. Načtěte aktuální připravené prostory.')
            origin=dict(geometry_basis=candidate['basis'],room_code=candidate.get('room_code',''),outline_note=candidate['note'],
                        scope='identified_space',selection_geometry_only=True)
        regions.append(dict(**region.model_dump(mode='json'),filename=asset['filename'],**origin))
    return dict(field_id=field['id'],label=field['label'],dataset='plan_regions',
                mode='regions',basis='user_selection',regions=regions,
                coverage='selected_spaces' if regions and all(r.get('candidate_id') for r in regions) else 'marked_regions_only',unmarked='unknown')
