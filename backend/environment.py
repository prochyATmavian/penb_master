"""Mandatory, evidence-based external conditions for every reconstruction route.

An assessment is distinct from an applied physical boundary. In particular a
constant soil default or an EPW undisturbed profile is not a seasonal foundation
calculation. No simulation or user approval is created by these read/write tools.
"""
from typing import Literal
from pydantic import Field, model_validator
from .models import Model
from . import store, building_completion as completion, weather_selection

TOPICS = {
    'site': 'Poloha, sever, výškové osazení a terén',
    'solar': 'Sousedé, vegetace, oslunění a vzdálený horizont',
    'weather': 'Místní klima a reprezentativnost počasí',
    'boundaries': 'Zemina, sousední budovy a nevytápěné prostory',
    'ground': 'Základy, vlastnosti a sezónní teploty půdy',
    'exposure': 'Vítr, závětří a infiltrace',
    'surfaces': 'Povrchy okolí, odrazivost a místní mikroklima',
}


class Assessment(Model):
    topic: Literal['site','solar','weather','boundaries','ground','exposure','surfaces']
    status: Literal['documented','estimated','missing','conflict','not_applicable']
    value: str | None = Field(default=None,max_length=4000)
    sources: list[str] = Field(default_factory=list,max_length=30)
    uncertainty: str = Field(min_length=5,max_length=4000)
    next_action: str = Field(min_length=5,max_length=4000)
    working_range: str | None = Field(default=None,max_length=2000)

    @model_validator(mode='after')
    def supported(self):
        if self.status=='missing' and self.value is not None:raise ValueError('Chybějící údaj nemá náhradní pracovní hodnotu.')
        if self.status in ('documented','estimated','not_applicable') and not self.value:raise ValueError('Uveďte hodnotu, pracovní předpoklad nebo důvod, proč se údaj netýká stavby.')
        if self.status=='documented' and not any(s.strip() for s in self.sources):raise ValueError('Doložený údaj vyžaduje konkrétní zdroj.')
        if self.status=='estimated' and not self.working_range:raise ValueError('Odhad vyžaduje pracovní rozsah nebo popis omezení scénáře, nikoli skrytou výchozí hodnotu.')
        return self


class Request(Model):
    revision: int
    items: list[Assessment] = Field(min_length=1,max_length=7)
    reviewed_by: str = Field(default='Codex',min_length=1,max_length=200)

    @model_validator(mode='after')
    def unique(self):
        if len({i.topic for i in self.items})!=len(self.items):raise ValueError('Každé téma vnějších podmínek uveďte jednou.')
        return self


def signature(doc):
    climate=weather_selection.preview(doc)
    epw_sha=None
    if climate['station']:
        from . import ground
        try:epw_sha=ground.file_hash(weather_selection.resolve(doc)['path'])
        except OSError:epw_sha='unavailable'
    return completion.stamp(dict(rooms=[r.model_dump(mode='json') for r in doc.rooms],
        zones=[r.model_dump(mode='json') for r in doc.thermal_zones or []],settings=doc.settings.model_dump(mode='json'),
        building=doc.building,site_context=doc.site_context,ground_model=doc.ground_model,
        thermal_roof=doc.thermal_roof,plan_repair=doc.plan_repair,
        variants=[v.model_dump(mode='json') for v in doc.variants],brief=doc.brief,intake_facts=(doc.intake or {}).get('facts'),
        sources=[(e['id'],e.get('sha256')) for e in doc.evidence if not e.get('generated')],
        weather=climate,epw_sha256=epw_sha))


def record(doc,body):
    draft=doc.model_copy(deep=True)
    weather_selection.sync(draft)
    # Partial submissions merge the stored findings but never renew stale items.
    current=bool(doc.environment_review and doc.environment_review.get('input_signature')==signature(doc))
    previous={i['topic']:i for i in (doc.environment_review or {}).get('items',[])} if current else {}
    previous.update({i.topic:i.model_dump(mode='json') for i in body.items})
    draft.environment_review=dict(items=list(previous.values()),input_signature=signature(draft),
        reviewed_by=body.reviewed_by,created=store.now(),source_revision=doc.revision)
    return draft


def runtime(doc):
    from . import site_context, ground
    from .geometry import validate
    climate=weather_selection.preview(doc);context=site_context.state(doc);validation=validate(doc)
    if climate['station']:
        try:climate['sha256']=ground.file_hash(weather_selection.resolve(doc)['path'])
        except OSError:climate['sha256']=None
    result=dict(site_current=context['current'],weather=climate,ground=dict(mode=doc.settings.ground_mode,
        constant_temperature_c=doc.settings.ground_temperature,soil=ground.soil(doc),seasonal_current=False,
        applicable=None,supported=None,reason='Nejprve je potřeba platná tepelná geometrie a lokalita; zemina není vyhodnocená.'),
        boundaries_applied=not any(not c.get('energy_applied') and (c.get('boundary_type')=='party' or c.get('ground_contact_area_m2',0)>0)
                                  for c in (doc.building or {}).get('facade_contacts',[])),
        physics_limits=['Okolní střechy a vegetace jsou zjednodušené; vzdálený horizont není automaticky kompletní.',
            'Místní vítr, závětří, odrazivost a mikroklima nejsou automaticky odvozené z ortofota. Posoudit použité předpoklady a vliv na výsledek.',
            'EPW je typický rok; jeho teploty nenarušené půdy nejsou měření ani teplota pod vytápěnou podlahou.'])
    if not validation['valid'] or not climate['station']:return result
    try:
        from . import energy
        model,weather=energy.epjson(doc,apply_ground=False)
        contact=any(s['outside_boundary_condition']=='Ground' for s in model['BuildingSurface:Detailed'].values())
        result['ground']['applicable']=contact
        if not contact:result['ground']['reason']='Tepelný model neobsahuje kontakt Ground; ověřit správnost této klasifikace.'
        elif doc.settings.ground_mode=='constant':
            result['ground']['reason']='Konstantní teplota je pouze referenční předpoklad; sezónní působení zeminy dosud není vypočtené.'
            try:
                result['ground']['geometry']=ground.foundation_geometry(model);result['ground']['supported']=True
            except ValueError as exc:
                result['ground']['supported']=False;result['ground']['reason']+=' '+str(exc)
        else:
            # Use the solver's exact hash/weather/soil checks, never just profile existence.
            ground.apply_boundary(doc,model,weather)
            baseline_only=bool((doc.ground_model or {}).get('baseline_only'))
            for variant in ([] if baseline_only else doc.variants):
                vm,vw=energy.epjson(doc,variant,apply_ground=False);ground.apply_boundary(doc,vm,vw,variant)
            result['ground'].update(seasonal_current=True,supported=True,baseline_only=baseline_only,
                unprepared_variant_ids=[v.id for v in doc.variants] if baseline_only else [],
                reason='Sezónní profil odpovídá aktuálnímu výchozímu modelu a počasí; varianty nejsou připravené.' if baseline_only else 'Sezónní profily odpovídají aktuálním vstupům, počasí a všem variantám.')
    except (ValueError,KeyError,OSError) as exc:result['ground']['reason']=str(exc)
    return result


def state(doc):
    saved=doc.environment_review or {};current=bool(saved and saved.get('input_signature')==signature(doc))
    reviewed={i['topic']:i for i in saved.get('items',[])};conditions=runtime(doc);items=[];gaps=[]
    for topic,label in TOPICS.items():
        item=reviewed.get(topic)
        if not current or not item:
            gaps.append(topic)
            item=dict(topic=topic,status='missing',value=None,sources=[],uncertainty='Posouzení chybí nebo je zastaralé.',
                next_action='Prověřit podklady a zapsat zdroj, odhad s rozsahem nebo konkrétní chybějící informaci.',unreviewed=True,
                previous=item if item else None)
        elif item['status'] in ('missing','conflict'):gaps.append(topic)
        items.append({**item,'label':label,'stale':bool(saved and not current)})
    blockers=[]
    if gaps:blockers.append('Neposouzené, chybějící nebo rozporné vnější podmínky: '+', '.join(gaps))
    if not conditions['site_current']:blockers.append('Chybí aktuální zasazení do terénu a okolní zástavby.')
    if not conditions['weather']['station'] or conditions['weather']['needs_location']:blockers.append('Chybí lokalita nebo odpovídající počasí.')
    if not conditions['boundaries_applied']:blockers.append('Kontakt zemina/soused je označený jen vizuálně, nikoli v tepelných hranicích.')
    soil=conditions['ground'];ground_na=current and reviewed.get('ground',{}).get('status')=='not_applicable' and soil['applicable'] is False
    if not soil['seasonal_current'] and not ground_na:blockers.append(soil['reason'])
    return dict(project_id=doc.id,revision=doc.revision,required=True,current=current,
        assessment_complete=current and all(t in reviewed for t in TOPICS),
        ready_for_energy_interpretation=not blockers,ground_not_applicable=ground_na,items=items,unresolved_topics=gaps,blockers=blockers,runtime=conditions,
        meaning='Povinné posouzení pro každý model. Zapsaný předpoklad není měření ani důkaz, že je vliv fyzikálně zapojený. Neuděluje souhlas k simulaci.',
        sequence=['site','solar','weather','boundaries','ground_reference','ground_seasonal','exposure','surfaces','sensitivity'])


def steps(doc,assessment=None):
    s=assessment or state(doc);r=s['runtime'];soil=r['ground']
    return [dict(id='environment_assessment',required=True,status='done' if s['assessment_complete'] else 'needs_review',
        tools=['get_environment_assessment','record_environment_assessment'],reason='Povinně posoudit všech sedm oblastí vnějších podmínek. Neznámé údaje mají označené dopady; nesmějí zmizet z předání.'),
        dict(id='solar_context',required=True,status='done' if r['site_current'] and 'solar' not in s['unresolved_topics'] else 'needs_review',
        tools=['get_context_shading','get_map_context','export_map_context'],reason='Ověřit vliv sousedů, vegetace a horizontu v létě i zimě a citlivost na neověřené výšky/propustnost. Mapový výřez není úplný horizont; geometrický náhled není roční bilance.'),
        dict(id='ground_model',required=True,status='done' if soil['seasonal_current'] else 'not_applicable' if s['ground_not_applicable'] else 'needs_method' if soil['supported'] is False else 'needs_reference' if soil['applicable'] else 'needs_geometry',
        tools=['get_ground_model','prepare_ground_model','get_job','run_model_test'],reason=soil['reason']+' Referenční běh s konstantní zeminou je mezikrok, nikoli dokončené sezónní posouzení. Simulovat jen v autorizovaném rozsahu.')]
