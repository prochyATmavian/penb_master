"""Ordered building intake, human review rounds and source-only PENB handoff.

No calculation choices, human confirmations, site visits or geometry are
invented here. A reference length is an input for recalibration, never a
silent global rescale of an already dimensioned drawing or model.
"""
import copy,math,json,hashlib
from datetime import date
from typing import Literal
from uuid import uuid4
from pydantic import Field
from .models import Model
from . import data_collection as collection,drawing_workspace as drawing,store
from . import intake_audit, actual_state

PHASES=('extraction','links','materials')
STEPS=[('sources','Podklady'),('complete','Doplnění údajů'),('building','Kontrola budovy'),('actual','Reálný stav'),('penb','Vygenerovat PENB')]

class Review(Model):
    id:str
    phase:Literal['extraction','links','materials']
    content_sha256:str
    created:str
    actor:Literal['human_ui']='human_ui'
    note:str=Field(default='',max_length=2000)

class ActualApproval(Model):
    id:str
    job_id:str
    content_sha256:str
    created:str
    actor:Literal['human_ui']='human_ui'

class Gap(Model):
    id:str
    action:str=Field(min_length=8,max_length=700)
    reason:str=Field(default='',max_length=2000)
    route:Literal['site','documents','specialist']
    target_kind:Literal['project','space','zone','element']='project'
    target_id:str
    feature_id:str|None=None
    status:Literal['open','resolved']='open'
    resolution:str=Field(default='',max_length=2000)

class Reference(Model):
    id:str
    feature_id:str
    length_m:float=Field(gt=0,le=100)
    author:str=Field(min_length=2,max_length=200)
    measured_on:date
    note:str=Field(min_length=10,max_length=2000)
    view_id:str
    source_sha256:str
    source_span:float
    derived_m_per_unit:float
    priority:Literal['explicit_dimension','printed_scale','reference_measurement']
    model_changed:Literal[False]=False

class Location(Model):
    address: str = Field(default='', max_length=300)
    latitude: float = Field(ge=48, le=52)
    longitude: float = Field(ge=12, le=19)
    asset_id: str | None = None
    created: str | None = None
    basis: Literal['user_map_selection'] = 'user_map_selection'


class LocationRequest(Location):
    revision: int


def record_location(doc, body):
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: obnovte polohu budovy.')
    out=doc.model_copy(deep=True)
    location=Location(address=body.address.strip(),latitude=body.latitude,longitude=body.longitude)
    from . import intake_questions as q,source_data
    form=q.state(doc);answers=q.ledger(doc);asset_id=uuid4().hex;created=store.now()
    raw=('Poloha hodnocené budovy potvrzená zadavatelem na mapě.\n'
         'Jde o výběr budovy, nikoli geodetické zaměření, ověřený výpis z katastru nebo odborné přijetí PENB.\n'
         'Adresu zadal uživatel; neznámé číslo domu, parcely a identifikátory dohledat podle tohoto bodu v registrech.\n'
         +json.dumps(dict(project_id=doc.id,address=location.address,latitude=location.latitude,longitude=location.longitude,
             basis='user_map_selection',created=created),ensure_ascii=False,indent=2)+'\n').encode()
    folder=store.DATA/'evidence'/doc.id/asset_id;folder.mkdir(parents=True)
    filename='poloha-budovy-'+asset_id[:8]+'.txt';(folder/filename).write_bytes(raw)
    intake_audit.preserve_review_scopes(doc,out)
    out.evidence.append(dict(id=asset_id,filename=filename,kind='document',pages=1,bytes=len(raw),created=created,sha256=hashlib.sha256(raw).hexdigest(),
        owner_questionnaire=True,owner_attachment=True,map_location=True,owner_requirement_ids=['identity.address','climate.dataset']))
    if form['available']:
        answers.update(external_sha256=form['external_sha256'],model_state=source_data.model_state(doc),
            questions=[{**q.question_data(item),'instruction':item['instruction'],'references':item['references']} for item in form['questions']],
            conditions=[g['condition'] for g in form['gates']])
    answers.setdefault('asset_ids',[]).append(asset_id)
    location=location.model_copy(update=dict(asset_id=asset_id,created=created))
    out.intake_flow={**(out.intake_flow or {}),'location':location.model_dump(),'questionnaire':answers}
    out.settings=out.settings.model_copy(update={
        'latitude': location.latitude, 'longitude': location.longitude, 'location_label': location.address or 'Budova vybraná na mapě',
    })
    previous=(doc.intake_flow or {}).get('location') or {}
    if out.site_context and (previous.get('latitude'),previous.get('longitude'))!=(location.latitude,location.longitude):
        out.site_context['needs_location_registration']=True
    return out


class Stored(Model):
    location: Location | None = None
    version:Literal[1]=1
    reviews:list[Review]=Field(default_factory=list,max_length=2000)
    actual_approvals:list[ActualApproval]=Field(default_factory=list,max_length=1000)
    gaps:dict[str,Gap]=Field(default_factory=dict)
    references:list[Reference]=Field(default_factory=list,max_length=1000)
    handoffs:list[dict]=Field(default_factory=list,max_length=1000)
    audit:intake_audit.Stored=Field(default_factory=intake_audit.Stored)
    questionnaire:dict=Field(default_factory=dict)
    prepared_regions:dict=Field(default_factory=dict)
    technology_inventory:dict=Field(default_factory=dict)

class ReviewRequest(Model):
    revision:int
    phase:Literal['extraction','links','materials']
    content_sha256:str
    checked:Literal[True]
    note:str=Field(default='',max_length=2000)

class ActualApprovalRequest(Model):
    revision:int
    content_sha256:str
    checked:Literal[True]

class GapRequest(Model):
    revision:int
    gap:Gap

class ReferenceRequest(Model):
    revision:int
    feature_id:str
    length_m:float=Field(gt=0,le=100)
    author:str=Field(min_length=2,max_length=200)
    measured_on:date
    note:str=Field(min_length=10,max_length=2000)

class HandoffRequest(Model):
    revision:int
    snapshot_sha256:str

def ledger(doc):return Stored.model_validate(doc.intake_flow or {})
def workspace(doc):return drawing.Workspace.model_validate((doc.reconstruction or {}).get('drawing_workspace') or drawing.seed(doc).model_dump(mode='json'))

def signatures(doc,ws=None):
    ws=ws or workspace(doc);raw=ws.model_dump(mode='json')
    sources=doc.source_data
    if sources and any(f.get('actual_state') for f in sources.get('facts',[])):
        sources={**sources,'facts':[f for f in sources['facts'] if not f.get('actual_state')]}
    base=dict(project=doc.id,sources={e['id']:e.get('sha256') for e in doc.evidence if not e.get('generated') and not e.get('actual_state_photo')},
              geometry=collection.geometry_signature(doc),views=raw['views'],features=[{k:v for k,v in f.items() if k!='properties'} for f in raw['features']],
              source_data=sources)
    return dict(extraction=collection.digest(base),links=collection.digest(dict(base,links=raw['links'])),
        materials=collection.digest(dict(base,links=raw['links'],properties={f['id']:f['properties'] for f in raw['features']},
            types=(doc.data_collection or {}).get('types',{}),source_facts=(sources or {}).get('facts',[]))))

def review_state(doc,ws=None):
    l=ledger(doc);sigs=signatures(doc,ws);out={}
    for phase in PHASES:
        last=next((r for r in reversed(l.reviews) if r.phase==phase),None)
        current=bool(last and last.content_sha256==sigs[phase])
        out[phase]=dict(status='checked' if current else 'stale' if last else 'pending',current=current,content_sha256=sigs[phase],receipt=last.model_dump(mode='json') if last else None)
    return out

def record_review(doc,body):
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: obnovte aktuální podklady.')
    ws=workspace(doc);s=review_state(doc,ws)
    if body.content_sha256!=s[body.phase]['content_sha256']:raise ValueError('Podklady pro tuto kontrolu se změnily.')
    if not ws.features:raise ValueError('Nejprve musí být uložený přepis výkresů.')
    if body.phase=='links' and not s['extraction']['current']:raise ValueError('Nejprve dokončete kontrolu přepisu.')
    if body.phase=='materials' and not s['links']['current']:raise ValueError('Nejprve dokončete kontrolu propojení řezů.')
    l=ledger(doc);l.reviews.append(Review(id=uuid4().hex,phase=body.phase,content_sha256=body.content_sha256,created=store.now(),note=body.note))
    out=doc.model_copy(deep=True);out.intake_flow=l.model_dump(mode='json');return out

def actual_approval_sha(doc, review, *, legacy=False):
    ids=set(review['fact_ids'])
    payload=dict(review=review,photo_facts=[f for f in (doc.source_data or {}).get('facts',[]) if f['id'] in ids],
        types=(doc.data_collection or {}).get('types',{}),registration=(doc.site_context or {}).get('registration'))
    if legacy:
        payload['construction_inputs']=doc.construction_inputs
    return collection.digest(payload)


def legacy_actual_approval_matches(doc, review, receipt, current_sha):
    if actual_approval_sha(doc,review,legacy=True)==receipt.content_sha256:
        return True
    # The old receipt covered calculations as well as the reviewed photo model.
    # Recover its photo scope from the original human-signed project revision.
    revisions=[item['revision'] for item in store.history(doc.id)
               if item['actor']=='human-ui' and item['created']>=receipt.created
               and item['description']=='Schválení 3D modelu po zapracování fotografií']
    if not revisions:
        return False
    original=store.old_revision(doc.id,min(revisions))
    original_review=(original.photo_evidence or {}).get('actual_review')
    return bool(original_review and actual_approval_sha(original,original_review,legacy=True)==receipt.content_sha256
                and actual_approval_sha(original,original_review)==current_sha)


def actual_model_review(doc,l):
    result=actual_state.state(doc)
    job_id=(result['review'] or {}).get('job_id')
    completed=False
    if job_id:
        try:
            job=store.get_job(job_id)
            completed=job['project_id']==doc.id and job.get('stage')=='actual' and job['status']=='complete'
        except KeyError:
            pass
    sha=actual_approval_sha(doc,result['review']) if completed else None
    receipt=l.actual_approvals[-1] if l.actual_approvals else None
    approved=bool(sha and receipt and receipt.job_id==job_id and
        (receipt.content_sha256==sha or legacy_actual_approval_matches(doc,result['review'],receipt,sha)))
    return dict(**result,completed=completed,approved=approved,approval_sha256=sha,
        approval=receipt.model_dump(mode='json') if approved else None)

def approve_actual_model(doc,body):
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: zobrazte aktuální 3D model.')
    l=ledger(doc)
    result=actual_model_review(doc,l)
    if not result['completed']:raise ValueError('Nejprve dokončete zapracování fotografií do 3D modelu.')
    if result['approval_sha256']!=body.content_sha256:raise ValueError('Fotografie nebo model se změnily. Zkontrolujte aktuální výsledek.')
    if not result['approved']:
        l.actual_approvals.append(ActualApproval(id=uuid4().hex,job_id=result['review']['job_id'],
            content_sha256=body.content_sha256,created=store.now()))
    ws=workspace(doc)
    if ws.features and intake_audit.state(doc)['complete']:
        # One explicit confirmation covers the displayed outcome and its checked model inputs.
        for phase,check in review_state(doc,ws).items():
            if not check['current']:
                l.reviews.append(Review(id=uuid4().hex,phase=phase,content_sha256=check['content_sha256'],
                    created=store.now(),note='Uživatel schválil model po zapracování fotografií a zkontroloval rozměry, návaznosti a materiály.'))
    out=doc.model_copy(deep=True);out.intake_flow=l.model_dump(mode='json');return out

def record_gap(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: obnovte stránku.')
    from .building_presets import targets as model_targets
    targets={(t['kind'],t['id']) for t in model_targets(doc)}
    if (body.gap.target_kind,body.gap.target_id) not in targets:raise ValueError('Úkol musí mít konkrétní existující část budovy.')
    if body.gap.feature_id and not any(f.id==body.gap.feature_id for f in workspace(doc).features):raise ValueError('Úkol odkazuje na neexistující prvek přepisu.')
    if body.gap.status=='resolved' and body.gap.id=='photos' and not any(v.status=='completed' and v.photo_ids for v in collection.ledger(doc).visits.values()):raise ValueError('Nejprve zapište skutečnou prohlídku a její fotografie.')
    if body.gap.status=='resolved' and len(body.gap.resolution.strip())<10:raise ValueError('Uveďte, jak byl chybějící údaj doplněn nebo ověřen.')
    l=ledger(doc);l.gaps[body.gap.id]=body.gap
    out=doc.model_copy(deep=True);out.intake_flow=l.model_dump(mode='json');return out

def reference_preview(doc,body):
    if body.revision!=doc.revision:raise ValueError('Konflikt revizí: obnovte stránku.')
    if body.measured_on>date.today():raise ValueError('Datum měření nesmí být v budoucnosti.')
    ws=workspace(doc);f=next((f for f in ws.features if f.id==body.feature_id),None)
    if not f or f.kind not in ('window','door','wall') or len(f.points)!=2:raise ValueError('Vyberte celý přímý úsek okna, dveří nebo stěny v přepisu.')
    view=next(v for v in ws.views if v.id==f.view_id);span=math.dist(*f.points)
    if span<=1e-6:raise ValueError('Referenční úsek musí mít dva odlišné konce.')
    explicit=next((d.value_m for d in f.edge_dimensions.values() if d.method=='explicit_dimension' and d.value_m is not None),None)
    priority='explicit_dimension' if explicit is not None else 'printed_scale' if view.scale_denominator else 'reference_measurement'
    existing=explicit if explicit is not None else span*view.m_per_unit if view.m_per_unit else None
    return dict(feature_id=f.id,label=f.code or f.name,view_id=view.id,length_m=body.length_m,
        source_span=span,derived_m_per_unit=body.length_m/span,priority=priority,existing_length_m=existing,
        difference_m=body.length_m-existing if existing is not None else None,requires_model_rebuild=priority=='reference_measurement',
        source_sha256=next((e['sha256'] for e in doc.evidence if e['id']==view.asset_id),''),
        changes_geometry=False,changes_existing_dimensions=False,
        next_action='Porovnat rozdíl s kótou / měřítkem; původní údaj zůstává.' if priority!='reference_measurement' else 'AI použije tuto referenci při kalibraci listu a následném novém náhledu modelu. Ověřte i druhý směr.')

def record_reference(doc,body):
    p=reference_preview(doc,body);l=ledger(doc)
    l.references.append(Reference(id=uuid4().hex,feature_id=body.feature_id,length_m=body.length_m,author=body.author,measured_on=body.measured_on,note=body.note,
        **{k:p[k] for k in ('view_id','source_sha256','source_span','derived_m_per_unit','priority')}))
    out=doc.model_copy(deep=True);out.intake_flow=l.model_dump(mode='json');return out

def derived_tasks(doc,ws,c):
    """Short action list. U is a desk decision, never an onsite measurement."""
    tasks=[];targets={(t['kind'],t['id']):t for t in c['targets']};by_part={t['id']:t for t in c['targets'] if t['kind']=='element'}
    def add(id_,action,reason,route,items=None,target=None):
        target=target or targets['project',doc.id];items=items or []
        context=copy.deepcopy(target['context']);contexts=[i['context'] for i in items if i.get('context')]
        if contexts:
            context.update(host_labels=list(dict.fromkeys(x for cx in contexts for x in cx.get('host_labels',[]))),footprints=[cx['footprint'] for cx in contexts if cx.get('footprint')],target_count=len(items))
        tasks.append(dict(id=id_,action=action,reason=reason,route=route,status='open',resolution='',target_kind=target['kind'],target_id=target['id'],
                          context=context,items=items))
    if c['model_state']=='proposed' and not any(t['existing_retained'] for t in c['types']):
        add('retained-scope','Označit v modelu zachované části a novou přístavbu.','Prohlídka ověřuje skutečný stav. Nové konstrukce návrhu doloží projekt.','site')
    retained_ids={i for t in c['types'] if t['state']=='existing' or t['existing_retained'] for i in t['target_ids']}
    groups={}
    for f in ws.features:
        if f.kind not in ('window','door') or f.model_use!='applied':continue
        unknown=[name for name,d in [('výška',f.height),('parapet',f.sill)] if d.value_m is None or d.method in ('estimated','unknown')]
        if not unknown:continue
        t=next((by_part[i] for i in f.native_part_ids if i in by_part),None)
        if not t:continue
        story=t['context']['story_label'];route='site' if c['model_state']!='proposed' or f.properties.state=='existing' or set(f.native_part_ids)&retained_ids else 'documents';key=(f.kind,story,route);groups.setdefault(key,[]).append(dict(feature_id=f.id,label=f.code or f.name,missing=unknown,context=t['context'],target_id=t['id']))
    for (kind,story,route),items in groups.items():
        target=by_part[items[0]['target_id']]
        add('dimensions-'+collection.digest([kind,story,route])[:12],f'{story}: '+('změřit ' if route=='site' else 'ověřit v projektu ')+('výšku a parapet označených oken.' if kind=='window' else 'výšku označených dveří.'),
            'Tyto rozměry jsou odhadnuté nebo chybějí. '+('Stejný typ lze ověřit referenčním prvkem po posouzení jeho shodnosti.' if route=='site' else 'Model představuje návrh; nejprve odlište zachované prvky, které lze změřit na místě, od navržených prvků.'),route,items,target)
    unscaled=[v for v in ws.views if not v.scale_denominator and not v.m_per_unit]
    for v in unscaled:
        candidates=[f for f in ws.features if f.view_id==v.id and f.kind=='window' and len(f.points)==2]
        if candidates:add('scale-'+v.id,'Změřit šířku referenčního okna pro '+v.name+'.','List nemá doložené měřítko. Zaznamenejte celé ostění vyznačeného okna.','site',[dict(feature_id=candidates[0].id,label=candidates[0].code or candidates[0].name)])
    for kind,title in collection.KINDS.items():
        own=[t for t in c['types'] if t['kind']==kind and (not t['material']['value'] or t['u']['value'] is None and t['rows'])]
        if not own:continue
        retained=[t for t in own if t['state']=='existing' or t['existing_retained']]
        if retained:
            actions=dict(wall='Změřit tloušťku v dostupném ostění; vyfotit odkryté zdivo a zjistit rok přestaveb.',roof='Vyfotit dostupnou skladbu střechy a izolaci; zaznamenat dostupnou tloušťku.',floor='Zjistit skladbu podlah a stropů z dostupných míst nebo od vlastníka.',window='Vyfotit rámy, zasklení a štítky odlišných typů oken.',door='Vyfotit materiál, zasklení a štítky odlišných typů dveří.',partition='Ověřit materiál a tloušťku odlišných příček v dostupném ostění.',stair='Vyfotit schodiště a jeho napojení na podesty.')
            t=retained[0];target=next((by_part[i] for i in t['target_ids'] if i in by_part),targets['project',doc.id])
            add('materials-site-'+kind,title+': '+actions[kind],'Přesná skladba není doložená; zaznamenejte pozorování a dostupné rozměry, skryté vrstvy zůstanou odhadem.','site',[dict(label=t['name'],type_id=t['id'],context=t['context']) for t in retained],target)
        proposed=[t for t in own if t not in retained]
        if proposed:add('materials-doc-'+kind,'Doplnit projektové skladby: '+title.lower()+'.','Navrhované vrstvy a výrobky vyhledejte v projektu nebo vyžádejte od projektanta.','documents',[dict(label=t['name'],type_id=t['id'],context=t['context']) for t in proposed])
        missing_u=[t for t in own if t['rows'] and t['u']['value'] is None]
        if missing_u:add('u-'+kind,'Specialista stanoví U: '+title.lower()+'.','Zadá hodnotu a zdůvodnění z podkladů, katalogu nebo odborného odhadu. U se na obhlídce běžně přímo neodečítá.','specialist',[dict(label=t['name'],type_id=t['id'],context=t['context']) for t in missing_u])
    for g in ledger(doc).gaps.values():
        if g.id not in {t['id'] for t in tasks}:
            t=targets.get((g.target_kind,g.target_id),targets['project',doc.id]);context=copy.deepcopy(t['context']);items=[]
            feature=next((x for x in ws.features if x.id==g.feature_id),None)
            if feature:
                view=next(v for v in ws.views if v.id==feature.view_id)
                context.update(host_labels=[(feature.code or feature.name)+' · '+view.name],source_url='/?project='+doc.id+'&view=sources&step=extraction&drawing='+view.id+'&feature='+feature.id)
                items=[dict(feature_id=feature.id,label=feature.code or feature.name,context=context)]
            tasks.append(dict(**g.model_dump(mode='json'),context=context,items=items))
    overrides=ledger(doc).gaps
    for task in tasks:
        if task['id'] in overrides:
            g=overrides[task['id']];task.update(g.model_dump(mode='json'))
    return tasks

def state(doc):
    from . import intake_penb,penb_working_zones
    ws=workspace(doc);c=collection.state(doc);l=ledger(doc);checks=review_state(doc,ws);tasks=derived_tasks(doc,ws,c)
    model=bool((doc.building or {}).get('parts') or doc.rooms)
    references=[]
    evidence={e['id']:e.get('sha256') for e in doc.evidence};views={v.id:v for v in ws.views}
    for r in l.references:
        v=views.get(r.view_id);references.append(dict(**r.model_dump(mode='json'),current=bool(v and evidence.get(v.asset_id)==r.source_sha256)))
    audit=intake_audit.state(doc)
    from . import intake_questions,site_context
    answer_work=intake_questions.answer_work(doc,audit)
    open_findings=[item for item in audit['remaining'] if item['status'] in ('missing','partial','conflict')]
    map_state=site_context.state(doc)
    actual=actual_model_review(doc,l)
    needs_map=not map_state['current'] and (model or any(item['requirement_id']=='shading.obstacles' for item in open_findings))
    building_gaps=[item for item in open_findings if item['requirement_id']!='shading.obstacles']
    blockers=[]
    if answer_work['pending']:blockers.append('Zpracovat automaticky uložené odpovědi zadavatele.')
    if not audit['complete']:blockers.append('Dokončit úplný první průchod všemi podklady a požadavky PENB.')
    owner_gaps=[item for item in building_gaps if item['route'] not in ('model','specialist')]
    technical_count=len(building_gaps)-len(owner_gaps)
    if owner_gaps:blockers.append('Doplnit otevřené položky v kroku Doplnění údajů.')
    if technical_count:blockers.append(f'V rozboru je {technical_count} technických zjištění k přípravě výpočtu a odborné kontrole.')
    if needs_map:blockers.append('Při kontrole budovy usaďte 3D model do mapy ČÚZK a ověřte jeho orientaci.')
    if actual['photo_count'] and not actual['completed']:blockers.append('Zapracovat fotografie v kroku Reálný stav.')
    elif actual['photo_count'] and not actual['approved']:blockers.append('Schválit 3D model po zapracování fotografií.')
    if c.get('quantity_issue'):blockers.append('Výpočet výměr modelu není připravený: '+c['quantity_issue'])
    if not model:blockers.append('Chybí pracovní 3D model.')
    gable_openings=[p['name'] for p in penb_working_zones.unresolved_openings(doc)]
    working_zones=penb_working_zones.status(doc)
    if gable_openings:
        blockers.append('Ověřit výpočtové hranice zón pod střechou.' if working_zones and working_zones['status']=='prepared'
                        else 'Připravit výpočtové prostory pro otvory ve štítu: '+', '.join(gable_openings)+'.')
    for phase,label in [('extraction','přepisu'),('links','propojení řezů'),('materials','materiálů a vlastností')]:
        if not checks[phase]['current']:blockers.append('Dokončit aktuální kontrolu '+label+'.')
    if not c['collection_ready_for_transfer']:blockers.append('Doplnit a odborně přijmout potřebné parametry konstrukcí.')
    blockers.extend(t['action'] for t in tasks if t['status']!='resolved' and t['route']=='site')
    penb_start_blockers=[]
    if not audit['complete']:penb_start_blockers.append('Dokončete první průchod podklady PENB.')
    if answer_work['pending']:penb_start_blockers.append('Zpracujte uložené odpovědi z kroku Doplnění údajů.')
    if not model:penb_start_blockers.append('Nejprve vytvořte 3D model budovy.')
    calculation=intake_penb.inspect(doc,audit,blockers)
    technical_followups=[task for task in tasks if task['id'] in l.gaps
                         and task['route'] in ('specialist','documents') and task['status']!='resolved']
    snapshot=collection.digest(dict(project=doc.id,revision=doc.revision,checks=checks,collection=c['collection_sha256'],references=references,tasks=tasks,model_geometry=collection.geometry_signature(doc)))
    from .model_feedback import codex_binary
    return dict(project_id=doc.id,revision=doc.revision,agent_available=bool(codex_binary()),steps=[dict(id=i,label=n) for i,n in STEPS],reviews=checks,
        counts=dict(documents=len([e for e in doc.evidence if not e.get('generated') and not e.get('actual_state_photo')]),plans=sum(v.kind=='plan' for v in ws.views),sections=sum(v.kind=='section' for v in ws.views),features=len(ws.features),links=len(ws.links),parts=len((doc.building or {}).get('parts',[]))),
        tasks=tasks,references=references,has_model=model,actual_state=actual,ready_for_handoff=not blockers,blockers=blockers,snapshot_sha256=snapshot,
        can_prepare_penb=not penb_start_blockers,penb_start_blockers=penb_start_blockers,
        working_zones=working_zones,technical_followups=technical_followups,calculation=calculation,
        audit=intake_audit.summary(audit),answer_work=answer_work,
        building_input_gaps=building_gaps,estimate_requests=intake_questions.estimate_requests(doc,audit),
        location=l.location.model_dump(mode='json') if l.location else None,
        needs_map_context=needs_map,map_context=map_state,
        handoffs=l.handoffs,reference_candidates=[dict(id=f.id,label=(f.code or f.name)+' · '+views[f.view_id].name,view_id=f.view_id) for f in ws.features if f.kind in ('window','door') and len(f.points)==2 and views[f.view_id].kind=='plan'],
        schemas=dict(gap=Gap.model_json_schema(),reference=ReferenceRequest.model_json_schema(),review=ReviewRequest.model_json_schema()),
        analysis_prompt=f'Použij RE:BUILD Asistent pro projekt {doc.id}. Nejprve načti get_intake_audit a celý inventář. Prohlédni všechny originální podklady, urči jejich stav a rozsah a průběžně ulož všechny použitelné hodnoty přes record_source_data se zdrojem, stranou, jednotkou, částí budovy a requirement_links. Při skutečném novém geometrickém přepisu použij tři nezávislé subagenty a zdrojový konsenzus; běžné čtení textu tak neoznačuj. Každý bod PENB potom posuď v record_intake_audit a všechny zbývající hodnoty zapiš do findings.missing s konkrétním dalším krokem. Nevytvářej duplicitní obecné missing fakty nebo úkoly místo auditu. Doložený údaj použij přímo pro jeho stav, prvek a rozsah. Do dotazníku ponech jen skutečně chybějící nebo rozporné hodnoty. Když doložená volba řídí odvození či další otázku, uveď documented_choice a fakta a nechtěj po zadavateli potvrzení. Výměry a odhady z doloženého typu zpracuj v příslušné fázi. Dokončení potvrzuje až finish_intake_audit a aktuální complete=true. Nepotvrzuj lidské kontroly a nespouštěj PENB.',
        model_prompt=f'Použij RE:BUILD Asistent pro projekt {doc.id}. Z uloženého přepisu, vazeb řezů a dostupných vlastností vytvoř pracovní 3D model před obhlídkou. Přečti get_intake_flow včetně referenčních měření. Kóty a tištěné měřítko mají přednost. Použij existující preview/apply kompilátory; zachovej ruční opravy. Neznámé vlastnosti zůstanou označené a nejasnosti ulož přes record_intake_gap. Nečekej na úplné materiály, nepotvrzuj člověka a nespouštěj výpočet.',
        masters_prompt=f'PENB masters: převezměte zdrojový balíček projektu {doc.id} přes get_intake_handoff. Použijte přesnou revizi a původ údajů, odlište přijaté odhady a mezery. Až ve výpočtové větvi sestavte naše record_penb_inputs a pipeline podle živých schémat. Sběr dat neurčuje normové profily ani výpočtové metody.')

def handoff(doc):
    s=state(doc);c=collection.state(doc)
    from . import photo_evidence
    photos=photo_evidence.state(doc)
    payload=dict(schema_version='rebuild.penb.building-handoff/v1',project_id=doc.id,revision=doc.revision,ready=s['ready_for_handoff'],
        receiver='PENB masters',snapshot_sha256=s['snapshot_sha256'],reviews=s['reviews'],
        building_state=collection.model_state(doc),working_zones=s['working_zones'],sources=[dict(id=e['id'],filename=e['filename'],sha256=e.get('sha256'),pages=e.get('pages')) for e in doc.evidence if not e.get('generated')],
        geometry=dict(rooms=[r.model_dump(mode='json') for r in doc.rooms],building=doc.building,zones=[r.model_dump(mode='json') for r in doc.thermal_zones or []]),
        drawing_workspace=workspace(doc).model_dump(mode='json'),constructions=c['types'],quantities=c['rows'],
        location=s['location'],map_context=s['map_context'],estimate_requests=s['estimate_requests'],
        source_registry=copy.deepcopy(doc.source_data),first_pass_audit=intake_audit.state(doc,page_limit=60000),
        observations=c['observations'],visits=c['visits'],reference_measurements=s['references'],unresolved=[t for t in s['tasks'] if t['status']!='resolved'],blockers=s['blockers'],
        photo_evidence=dict(photos=photos['photos'],annotations=photos['annotations'],evidence_sha256=photos['evidence_sha256']),
        actual_state=s['actual_state'],
        processing=dict(normative_profiles_selected=False,calculation_performed=False,energy_inputs_applied=False,responsibility='PENB masters sestaví a přezkoumají skutečné normové vstupy.'))
    return payload

def prepare_handoff(doc,body):
    if doc.revision!=body.revision:raise ValueError('Konflikt revizí: obnovte aktuální podklady.')
    data=handoff(doc)
    if body.snapshot_sha256!=data['snapshot_sha256']:raise ValueError('Podklady pro předání se změnily.')
    if not data['ready']:raise ValueError('Před předáním doplňte: '+' '.join(data['blockers'][:5]))
    id_=uuid4().hex;folder=store.DATA/'intake-handoffs'/doc.id;folder.mkdir(parents=True,exist_ok=True)
    path=folder/(id_+'.json');encoded=__import__('json').dumps(data,ensure_ascii=False,sort_keys=True).encode();path.write_bytes(encoded)
    l=ledger(doc);l.handoffs.append(dict(id=id_,revision=doc.revision,created=store.now(),sha256=__import__('hashlib').sha256(encoded).hexdigest(),snapshot_sha256=data['snapshot_sha256']))
    out=doc.model_copy(deep=True);out.intake_flow=l.model_dump(mode='json');return out

def read_handoff(doc,handoff_id=None):
    if not handoff_id:return handoff(doc)
    receipt=next((r for r in ledger(doc).handoffs if r['id']==handoff_id),None)
    if not receipt:raise ValueError('Předání není uložené u tohoto projektu.')
    path=store.DATA/'intake-handoffs'/doc.id/(receipt['id']+'.json')
    encoded=path.read_bytes()
    if __import__('hashlib').sha256(encoded).hexdigest()!=receipt['sha256']:raise ValueError('Uložený balíček neodpovídá hashi předání.')
    return __import__('json').loads(encoded)

def preserve(current,doc,actor):
    old=current.intake_flow
    if doc.intake_flow is None:doc.intake_flow=copy.deepcopy(old);return
    if old==doc.intake_flow:return
    if actor not in ('intake-flow','human-ui'):raise ValueError('Kroky příjmu ukládejte přes jejich vyhrazené funkce.')
    before=Stored.model_validate(old or {});after=Stored.model_validate(doc.intake_flow)
    old_history=before.technology_inventory.get('history',[])
    if after.technology_inventory.get('history',[])[:len(old_history)]!=old_history:
        raise ValueError('Historii přehledu technologií nelze přepsat.')
    if after.actual_approvals[:len(before.actual_approvals)]!=before.actual_approvals:
        raise ValueError('Historii schválení modelu po zapracování fotografií nelze přepsat.')
    for kind in ('reviews','references','handoffs'):
        a={r['id']:r for r in before.model_dump(mode='json')[kind]};b={r['id']:r for r in after.model_dump(mode='json')[kind]}
        if any(b.get(i)!=r for i,r in a.items()):raise ValueError('Historii kontrol, měření ani předání nelze přepsat.')
    if (len(after.reviews)>len(before.reviews) or len(after.actual_approvals)>len(before.actual_approvals)) and actor!='human-ui':
        raise ValueError('Lidskou kontrolu zapisuje pouze člověk v UI.')
    old_receipts={r.id:r for r in before.audit.receipts};new_receipts={r.id:r for r in after.audit.receipts}
    if any(new_receipts.get(id)!=r for id,r in old_receipts.items()):raise ValueError('Historii úplných průchodů podklady nelze přepsat.')
