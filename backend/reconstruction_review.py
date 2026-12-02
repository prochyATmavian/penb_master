"""Evidence/assumption register, independent of solver readiness and AI claims.

An agent records what it actually inspected. Source/page checks and freshness
are deterministic; this module does not verify that its visual interpretation
is correct or that an uncalibrated photograph has metric accuracy.
"""
from collections import Counter
from typing import Literal
from pydantic import Field, model_validator
from .models import Model
from . import building_completion as completion, store

TOPICS = {
    'identity': 'Identita a adresa budovy',
    'state': 'Období a stav budovy v podkladech',
    'scale': 'Měřítko a registrace půdorysů',
    'levels': 'Počet podlaží, úrovně a výšky',
    'roof': 'Tvar a rozměry střechy',
    'openings': 'Okna a dveře',
    'interior': 'Dispozice a schodiště',
    'materials': 'Materiály a tepelné vlastnosti',
    'operation': 'Provoz a technické systémy',
}


class Source(Model):
    asset_id: str
    page: int = Field(default=1, ge=1)


class Item(Model):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]+$', min_length=1, max_length=100)
    topic: Literal['identity','state','scale','levels','roof','openings','interior','materials','operation']
    status: Literal['documented','estimated','missing','conflict','not_applicable']
    description: str = Field(min_length=5, max_length=3000)
    value: str | None = Field(default=None, max_length=3000)
    basis: Literal['document','user','trace','inference','assumption','unknown']
    uncertainty: str = Field(min_length=5, max_length=3000)
    next_action: str = Field(min_length=5, max_length=3000)
    priority: Literal['high','medium','low'] = 'medium'
    affects: Literal['geometry','energy','both'] = 'both'
    source_refs: list[Source] = Field(default_factory=list, max_length=30)
    element_ids: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode='after')
    def supported(self):
        if self.status=='documented' and (self.basis not in ('document','user','trace') or (self.basis!='user' and not self.source_refs)):
            raise ValueError('Doložený údaj vyžaduje konkrétní podklad nebo citovanou výpověď uživatele.')
        if self.status=='estimated' and (self.basis not in ('inference','assumption') or not self.value):
            raise ValueError('Odhad vyžaduje výslovnou pracovní hodnotu a původ inference/assumption.')
        if self.status=='missing' and (self.value is not None or self.basis!='unknown'):
            raise ValueError('Chybějící údaj má value=null a basis=unknown; neukládejte jej jako měření.')
        return self


class Request(Model):
    revision: int
    items: list[Item] = Field(min_length=1, max_length=200)
    inspected_pages: list[Source] = Field(default_factory=list, max_length=300)
    scope: str = Field(min_length=10, max_length=4000)
    reviewed_by: str = Field(default='Codex', min_length=1, max_length=100)


def source_hashes(doc):
    return {e['id']:e['sha256'] for e in doc.evidence if not e.get('generated')}


def signature(doc):
    # Changing a recipe or thermal zones must invalidate interpretations even
    # when the coarse room outline stays identical. Settings alone do not.
    r=doc.reconstruction or {}
    return completion.stamp(dict(rooms=[room.model_dump(mode='json') for room in doc.rooms],
        zones=[room.model_dump(mode='json') for room in doc.thermal_zones] if doc.thermal_zones is not None else None,
        recipe=r.get('document_recipe') or r.get('completion_recipe'),
        thermal_roof=doc.thermal_roof,plan_repair=doc.plan_repair))


def save(doc, body):
    assets={e['id']:e for e in doc.evidence if not e.get('generated')}
    refs=[*body.inspected_pages,*[ref for item in body.items for ref in item.source_refs]]
    for ref in refs:
        if ref.asset_id not in assets or ref.page>max(1,assets[ref.asset_id].get('pages') or 1):
            raise ValueError('Hodnocení odkazuje na neexistující podklad nebo stranu.')
    if len({i.id for i in body.items})!=len(body.items):raise ValueError('Duplicitní ID zjištění.')
    elements={r.id for r in doc.rooms+list(doc.thermal_zones or [])}|{r['id'] for r in (doc.zoning or {}).get('base_zones',[])}|{p['id'] for p in (doc.building or {}).get('parts',[])}
    if any(not set(i.element_ids)<=elements for i in body.items):raise ValueError('Hodnocení odkazuje na neexistující část modelu.')
    draft=doc.model_copy(deep=True)
    draft.reconstruction=draft.reconstruction or {}
    draft.reconstruction['evidence_review']=dict(**body.model_dump(exclude={'revision'}),
        source_revision=doc.revision,geometry_signature=signature(doc),source_hashes=source_hashes(doc),created=store.now(),
        interpretation='Agent-declared inspection and interpretation; source/page integrity is checked, visual correctness is not independently certified.')
    return draft


def report(doc):
    from . import material_audit
    from . import site_context, environment, public_sources
    context=site_context.state(doc)
    saved=(doc.reconstruction or {}).get('evidence_review')
    current=bool(saved and saved['geometry_signature']==signature(doc) and saved['source_hashes']==source_hashes(doc))
    items=list((saved or {}).get('items',[]));covered={i['topic'] for i in items}
    for topic,label in TOPICS.items():
        if topic not in covered:
            items.append({**Item(id='unreviewed-'+topic,topic=topic,status='missing',description=label+' nebyly posouzeny.',
                basis='unknown',uncertainty='Neexistuje aktuální strukturované posouzení tohoto tématu.',
                next_action='Nejprve prověřit dostupné podklady; zbytek označit jako neznámý nebo výslovný odhad.',
                priority='high' if topic in ('scale','levels','identity') else 'medium').model_dump(),'unreviewed':True})
    if saved and not current:
        items=[{**i,'stale':True} for i in items]
    # Surface every stored inferred/assumed recipe reference, not just topics
    # the agent chose to mention in its manual summary.
    derived={}
    recipe=((doc.reconstruction or {}).get('document_recipe') or {}).get('parameters')
    def walk(value, path='recipe'):
        if isinstance(value,dict):
            if {'asset_id','page','basis','observation','uncertainty'}<=value.keys() and value['basis'] in ('inferred','assumed'):
                key=completion.stamp(value)
                if key not in derived:derived[key]=dict(reference=value,paths=[])
                derived[key]['paths'].append(path)
            else:
                for k,v in value.items():walk(v,path+'.'+k)
        elif isinstance(value,list):
            for n,v in enumerate(value):walk(v,f'{path}[{n}]')
    if recipe:walk(recipe)
    counts=Counter(i['status'] for i in items)
    inspected=(saved or {}).get('inspected_pages',[])
    return dict(project_id=doc.id,revision=doc.revision,report_current=current,reviewed=bool(saved),
        scope=(saved or {}).get('scope') or (recipe or {}).get('scope') or 'Rozsah rekonstrukce dosud není posouzený.',
        source_revision=(saved or {}).get('source_revision'),reviewed_by=(saved or {}).get('reviewed_by'),
        items=items,counts={k:counts[k] for k in ['documented','estimated','missing','conflict','not_applicable']},unreviewed_topics=len(TOPICS.keys()-covered),
        recipe_estimates=list(derived.values()),inspected_pages=inspected,
        environment=environment.state(doc),
        materials=material_audit.assess(doc),
        source_coverage=public_sources.state(doc),
        site_context=dict(current=context['current'],status='draft' if context['current'] else 'stale' if doc.site_context else 'missing',
                          registration=(doc.site_context or {}).get('registration'),
                          limitation='Výškové osazení a přiřazení mapových rohů nejsou kontrolně zaměřené.' if doc.site_context else 'Terén a okolní zástavba dosud nejsou načtené; model není zasazený do mapy.'),
        source_manifest=[{k:e.get(k) for k in ['id','filename','kind','sha256','pages']} for e in doc.evidence if not e.get('generated')],
        warnings=(doc.reconstruction or {}).get('warnings',[]),energy_approval_granted=False,
        meaning='Doložené znamená doložené vybraným zdrojem, nikoli nezávislé zaměření ani potvrzení aktuálního stavu. Tepelnou připravenost určuje samostatná validace.')


def document_plan(doc, facts):
    state=report(doc);assets=[e for e in doc.evidence if not e.get('generated')]
    built=bool(doc.rooms and (doc.reconstruction or {}).get('document_recipe') and completion.status(doc)['building_current'])
    from .physical_integrity import gate
    quality=gate(doc)
    def step(id,status,tools,reason):return dict(id=id,status=status,tools=tools,reason=reason)
    steps=[
        step('sources','done' if assets else 'needs_input',['prepare_building_intake','upload_evidence'],'IFC ani RoomPlan nejsou povinné; přijměte i samotné výkresy, PENB a fotografie.'),
        step('inspect','done' if quality['source_data']['page_counts']['unreviewed']==0 else 'codex_review',['get_source_data','read_evidence','record_source_data'],'Inventarizujte všechny dodané stránky, prohlédněte i obrázkové tabulky a řezy; několik inspected_pages není dokončený přezkum. Oddělte stávající stav a návrh opatření.'),
        step('source_data_transfer','done' if quality['source_data']['ready'] else 'needs_review',['get_source_data','record_source_data','preview_source_data_application','apply_source_data'],'Povinně propojit každý doložený údaj se skutečným vstupem backendu nebo uvést konkrétní nezpracované přiřazení/vyloučení. Extrakce není použití. Neuzavřené stránky a nepřenesené hodnoty blokují schválení a výpočet.'),
        step('public_sources','done' if state['source_coverage']['current'] else 'needs_review',
             ['get_public_building_schema','inspect_public_building_data','fit_public_roof','preview_public_building','apply_public_building','get_source_coverage','record_source_coverage'],
             'U veřejných podkladů ověřit identitu, data snímkování, metrický obrys a výškové rastry. Evidovat všechny fasády včetně zakrytých; nula oken v modelu neprokazuje jejich absenci. Vyhledávání a interpretace fotografií patří agentovi.'),
        step('drawing_recipe','done' if built else 'needs_review',['get_document_building_schema','preview_document_building','apply_document_building'],'Kalibrace doloženou délkou, registrace podlaží, explicitní výšky a zdroj/nejistota každého prvku. Bez metrické kotvy nevytvářet metricky tvrzenou budovu.'),
        step('material_validation','done' if quality['materials']['complete'] else 'needs_review' if built else 'waiting',['get_building_material_audit','get_drawing_workspace','edit_drawing_workspace','get_construction_inputs'],'Povinně ověřit materiál a původ přiřazení každé skutečné stěny, příčky, podlahy/stropu, střechy, okna, dveří a schodiště. Prázdné názvy, samotné U, barva, odhady a nepřiřazené skladby nepotvrzují úplný materiálový model.'),
        step('site_context','done' if state['site_context']['current'] else 'needs_review' if built else 'waiting',['search_building_location','load_map_context','get_job','preview_map_alignment','apply_map_alignment','export_map_context'],'Pro známou adresu standardně doplnit ortofoto, DMR a sousedy. Prohlédnout skutečnou mapu; nejméně tři odpovídající body a explicitní ground_anchor. Bez jednoznačné polohy uvést chybějící kontext, nevymýšlet osazení.'),
        step('evidence_review','done' if state['report_current'] else 'needs_review',['record_reconstruction_review','get_reconstruction_report'],'Zapsat doložené údaje, pracovní odhady, chybějící informace a rozpory; nepřevzít závěry předchozí budovy.'),
        step('physical_integrity','done' if quality['physical']['passed'] else 'needs_review' if built else 'waiting',['get_project','get_document_quality_gate'],'Povinná kontrola skutečných uložených 3D trojúhelníků. Chybějící fyzická stěna nebo kryt blokují validaci, schválení a výpočet; uzavřený analytický objem nestačí.'),
        step('source_acceptance','done' if quality['can_claim_verified_reconstruction'] else 'needs_review' if built else 'waiting',['get_document_model_audit','get_document_plan_comparison','read_evidence','record_reconstruction_review'],'Povinná přejímka všech použitých půdorysů včetně stěn, otvorů a ploch. Testy ani replay nedokazují věrný přepis zdroje. Nejasnosti zůstávají konkrétně uvedené.'),
        step('review_export','ready' if quality['can_claim_verified_reconstruction'] else 'needs_review' if built else 'waiting',['get_document_quality_gate','review_project','export_completed_building','export_reconstruction_report'],'Pracovní export s nejistotami lze uchovat; hotovou ověřenou rekonstrukci nelze předat při neúspěšné fyzické kontrole nebo neúplném zdrojovém přezkumu.'),
    ]
    from . import environment
    next(s for s in steps if s['id']=='public_sources')['required']=True
    for s in steps:
        if s['id'] in ('source_data_transfer','physical_integrity','source_acceptance','review_export','material_validation'):s['required']=True
    site_step=next(s for s in steps if s['id']=='site_context');site_step['required']=True
    site_step['reason']='Povinné u každé budovy. '+site_step['reason']
    steps[steps.index(site_step)+1:steps.index(site_step)+1]=environment.steps(doc,state['environment'])
    from . import thermal_zoning
    steps.insert(4,step('thermal_zones','done' if thermal_zoning.current(doc) else 'needs_review' if built else 'waiting',['preview_thermal_zoning','apply_thermal_zoning','preview_thermal_zone_merge','merge_thermal_zones','unmerge_thermal_zone'],'Odvodit pracovní zóny z uložených příček. Prohlédnout barvy a příčky bez stropu po podlažích; původní stavební model zachovat. Slučovat jen na základě výslovného zadání a zaznamenaného teplotního předpokladu.'))
    climate=state['environment']['runtime']['weather']
    weather_step=step('weather','done' if climate['station'] and not climate['needs_location'] else 'needs_input',['get_project_weather','search_building_location','select_project_weather'],'Povinně ověřit lokalitu, reprezentativnost EPW, teploty, sluneční záření, vítr a vlhkost. Typický rok není počasí pro kalibraci skutečného měřeného období.')
    weather_step['required']=True;steps.insert(6,weather_step)
    from .geometry import validate
    from . import energy_export
    validation=validate(doc)
    steps.append(step('energy_export','ready' if energy_export.current(doc) else 'needs_review' if validation['valid'] else 'waiting',
        ['get_rebuild_operations','get_energy_export_plan','configure_energy_solver','preview_energy_export','prepare_energy_export','export_energy_model','run_energy_export_check','get_job','get_energy_job_diagnostics','cancel_energy_job'],
        'Implementovaný postup: náhled → ověřený otisk → příprava nové revize → export → vyžádaný úplný roční výpočet EnergyPlus se stíněním okolí (scope=full, period=annual). Složené zóny zachovávají původní výškové části; neúplné podklady a vlivy okolí zůstávají označené.'))
    return dict(project_id=doc.id,revision=doc.revision,route='documents',facts=facts.model_dump(mode='json'),steps=steps,
        questions=[],limitations=['Z neúplných nebo nekalibrovaných podkladů nelze garantovat úplný přesný model. Chybějící měřítko je konkrétní blokace metrické geometrie, ostatní nedoložené části mohou zůstat označené.'],
        visual_draft_ready=bool(built and quality['physical']['passed']),draft_available=built,quality_gate=quality,energy_export_ready=validation["valid"] and quality['source_data']['ready'],energy_ready=validation["valid"] and quality['source_data']['ready'] and state["environment"]["ready_for_energy_interpretation"],approved=doc.approved_revision==doc.revision,
        reconstruction_report=state,validation=validate(doc),source_manifest=state['source_manifest'],
        environment=state['environment'],environment_complete=state['environment']['ready_for_energy_interpretation'],weather=climate,
        automation='Codex interpretuje skutečné podklady, deterministické nástroje sestavují uložená rozhodnutí. Bez autonomní vision služby.',
        question_policy='Nejprve vyčerpat podklady. Jen konkrétní chybějící údaje; bez opakování již neznámých odpovědí.',
        optional_documents=['building_sections','construction_assemblies'],provided_documents_must_be_exhausted=True,thermal_parameter_basis=doc.settings.parameter_basis)
