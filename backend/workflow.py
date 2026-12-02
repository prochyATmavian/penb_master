"""Read-only reconstruction plan and user-declared intake metadata.

This orders existing tools; it is not a vision inference service. Missing
physical evidence remains a question, never a successful hidden default.
"""
from typing import Literal
from pydantic import Field,model_validator
from .models import Model,Settings
from . import store


class BuildingFacts(Model):
    floors_share_outline: bool | None = None
    stair_shape: Literal['straight','turning','mixed','unknown'] = 'unknown'
    roof_shape: Literal['symmetric-gable','gable','flat','mono-pitch','other','unknown'] = 'unknown'
    party_wall: bool | None = None
    party_side_from_front: Literal['left','right','both','unknown'] = 'unknown'
    latitude: float | None = Field(default=None,ge=-90,le=90)
    longitude: float | None = Field(default=None,ge=-180,le=180)
    address: str | None = Field(default=None,max_length=300)
    wall_description: str | None = Field(default=None,max_length=2000)
    roof_description: str | None = Field(default=None,max_length=2000)
    floor_description: str | None = Field(default=None,max_length=2000)
    window_description: str | None = Field(default=None,max_length=2000)
    door_description: str | None = Field(default=None,max_length=2000)
    heating_description: str | None = Field(default=None,max_length=2000)
    ventilation_description: str | None = Field(default=None,max_length=2000)
    heated_spaces_description: str | None = Field(default=None,max_length=2000)
    hot_water_description: str | None = Field(default=None,max_length=2000)
    pv_description: str | None = Field(default=None,max_length=2000)
    photo_roles: dict[str,list[Literal['front','back','side','roof','stairs','terrain','interior']]] = Field(default_factory=dict,max_length=100)
    notes: list[str] = Field(default_factory=list,max_length=30)

    @model_validator(mode='after')
    def location(self):
        if (self.latitude is None)!=(self.longitude is None):raise ValueError('Zadejte obě souřadnice místa, nebo žádnou.')
        if self.party_wall is False and self.party_side_from_front!='unknown':raise ValueError('Samostatný dům nemůže současně deklarovat společný bok.')
        return self


class IntakeRequest(Model):
    revision: int
    key: str = Field(pattern=r'^[a-f0-9]{64}$')
    facts: BuildingFacts = Field(default_factory=BuildingFacts)
    files: list[dict] = Field(default_factory=list,max_length=100)
    stage: Literal['reserved','uploaded'] = 'reserved'


class DescriptionRequest(Model):
    revision: int
    description: str = Field(min_length=1,max_length=12000)
    facts: dict = Field(default_factory=dict)
    parameters: dict = Field(default_factory=dict)
    assumed_parameters: dict = Field(default_factory=dict)
    unknown_fields: list[str] = Field(default_factory=list,max_length=50)


def describe(doc,body):
    if body.parameters.keys() & body.assumed_parameters.keys():raise ValueError('Tentýž parametr nemůže být současně zadaný i odhadnutý.')
    previous=doc.brief or {};facts={**(doc.intake or {}).get('facts',{}),**previous.get('facts',{}),**body.facts}
    facts=BuildingFacts.model_validate(facts).model_dump(mode='json')
    values={**doc.settings.model_dump(),**body.assumed_parameters,**body.parameters}
    if 'latitude' in body.facts or 'longitude' in body.facts:
        values.update(latitude=facts['latitude'],longitude=facts['longitude'],weather_mode='nearest')
    if body.facts.get('address'):values['location_label']=facts['address']
    if body.parameters or body.assumed_parameters:values['parameter_basis']='mixed'
    doc.settings=Settings.model_validate(values)
    sources=dict(previous.get('parameter_sources',{}))
    for basis,patch in [('assumed',body.assumed_parameters),('user',body.parameters)]:
        for key in patch:sources[key]=dict(basis=basis,description=body.description)
    unknown=set(previous.get('unknown_fields',[]));unknown.update(body.unknown_fields);unknown-=set(body.parameters)
    entry={**body.model_dump(mode='json'),'created':store.now()}
    doc.brief=dict(facts=facts,parameter_sources=sources,unknown_fields=sorted(unknown),entries=[*previous.get('entries',[]),entry],
                   interpretation='Codex interpreted user-provided words into these explicit facts/parameters; this endpoint does not run an NLP/vision model. Unknowns and estimates remain marked.')
    return doc


def record(doc,body):
    current=doc.intake or {}
    if current and current['key']!=body.key:raise ValueError('Projekt již patří jinému vstupnímu balíčku. Pro novou budovu vytvořte nový projekt.')
    doc.intake=dict(key=body.key,facts=body.facts.model_dump(mode='json'),files=body.files,stage=body.stage,
                    provenance='User-declared facts supplied with selected input files; not measurements or human approval of the output.',created=current.get('created',store.now()))
    return doc


def plan(doc):
    result=_plan(doc)
    from . import building_presets,model_review
    presets=building_presets.state(doc)
    review=model_review.state(doc)
    from .data_collection import ledger
    collection=ledger(doc)
    result['steps'].append(dict(id='data_collection',status='needs_review' if not collection.types or any(t.status!='resolved' for t in collection.tasks.values()) else 'prepared',
        tools=['get_data_collection','preview_data_collection','apply_data_collection'],
        reason='Místní prohlídka, výměry a odborné odhady s konkrétní částí budovy; původ a odborné přijetí jsou oddělené. Neznámé skryté vrstvy nejsou automatická blokace.',
        ui_url='/?project='+doc.id+'&view=sources&step=survey'))
    result['steps'].append(dict(id='model_review',status='done' if review['current'] else 'needs_review',tools=['get_model_review'],
        reason='Uživatel nejprve porovná extrakci a3D s půdorysy a řezy; kontrola fyzické uzavřenosti nenahrazuje kontrolu podkladů.',ui_url=review['model_url']))
    result['steps'].append(dict(id='building_presets',status='waiting_for_model' if not review['current'] else 'done' if presets['ready'] else 'needs_review',
        tools=['get_building_presets','get_building_presets_schema','preview_building_presets','apply_building_presets','save_building_preset_type'],
        reason='Profily užívání, konstrukce a technologie vybírat z doložených předvoleb; zachovat ruční změny a neznámé údaje. Přiřazení prostoru není automatické zónování.',
        ui_url='/?project='+doc.id+'&view=penb&step=presets',depends_on=['model_review'],coverage=presets['coverage']))
    from . import penb
    result['steps'].extend(penb.steps(doc))
    from . import intake_flow
    flow=intake_flow.state(doc)
    states={'sources':'prepared' if flow['counts']['documents'] else 'needs_input',
        'extraction':flow['reviews']['extraction']['status'],'wall-links':flow['reviews']['links']['status'],
        'materials':flow['reviews']['materials']['status'],'draft-model':'prepared' if flow['has_model'] else 'needs_model',
        'survey':'needs_input' if any(t['status']!='resolved' for t in flow['tasks']) else 'prepared',
        'handoff':'prepared' if flow['ready_for_handoff'] else 'waiting_for_inputs'}
    result['intake_steps']=[dict(**step,status=states[step['id']],ui_url='/?project='+doc.id+'&view=sources&step='+step['id'],
        depends_on=[flow['steps'][i-1]['id']] if i else []) for i,step in enumerate(flow['steps'])]
    result['intake_order_is_primary']=True
    result['intake_tools']=['get_intake_flow','record_intake_gap','preview_intake_reference','record_intake_reference','get_intake_handoff','prepare_intake_handoff']
    result['intake_scope']='Source data and human checks; PENB masters own normative processing and actual calculation inputs.'
    result['penb_route']='/api/projects/'+doc.id+'/penb'
    result['penb_is_separate_from_operational_simulation']=True
    return result


def _plan(doc):
    from . import building_completion as b,thermal_zoning as zoning,roof_geometry as roof,site_context,scan_stairs
    from .geometry import validate
    facts=BuildingFacts.model_validate({**(doc.intake or {}).get('facts',{}),**(doc.brief or {}).get('facts',{})});source=(doc.reconstruction or {}).get('roomplan_report')
    evidence=[e for e in doc.evidence if not e.get('generated')];photos=[e for e in evidence if e['kind']=='photo'];steps=[];questions=[];limitations=[]
    if (doc.reconstruction or {}).get('method')=='document-building' or (not source and evidence and not any(e['kind'] in ('ifc','roomplan') for e in evidence)):
        from .reconstruction_review import document_plan
        return document_plan(doc,facts)
    def step(id,status,tools,reason):steps.append(dict(id=id,status=status,tools=tools,reason=reason))
    from .source_data import assess as source_data_assess
    transfer=source_data_assess(doc)
    step('source_data_transfer','done' if transfer['ready'] else 'needs_review',
         ['get_source_data','read_evidence','record_source_data','preview_source_data_application','apply_source_data'],
         'Zpracovat všechny dodané stránky a obrázkové tabulky. Každý doložený údaj přiřadit skutečnému vstupu nebo výslovně ponechat jako nepřenesený; nepřeskočit jej kvůli dostupnému scanu.')
    steps[-1]['required']=True
    step('sources','done' if doc.rooms and photos else 'needs_input',['prepare_building_intake','import_roomplan','upload_evidence'],f'{len(doc.rooms)} zdrojových prostorů, {len(photos)} fotografií. IFC je nutné převést z importního reportu; samotný mesh není tepelný model.')
    if not source:
        step('source_geometry','needs_conversion' if evidence else 'needs_input',['analyze_ifc_model','get_job','apply_ifc_storey','apply_evidence_draft'],'Dělení příčkami a střechu ze scanu nyní poskytuje RoomPlan. IFC větev přebírá podporované prostory jednoho zvoleného podlaží; automatický import celé budovy zatím chybí.')
        limitations.append('Fotografie samotné neposkytují metrický model interiéru. IFC bez IfcSpace a samostatné GLB vyžadují další odvození prostorů.')
    has_levels=len({r.story for r in doc.rooms})>1
    registered=bool((doc.reconstruction or {}).get('scan_repair_history'))
    if source and has_levels:
        step('registration','done' if registered else 'ready' if facts.floors_share_outline else 'needs_evidence',['analyze_scan_repair','record_scan_photo_review','preview_scan_repair','apply_scan_repair'],'Pevné měřítko a Z, rigidní XY zarovnání. Společný obrys musí být doložený; jinak použijte fyzické kontrolní body.')
        if not registered and facts.floors_share_outline is None:questions.append(dict(id='floor_outline',question='Mají podlaží přibližně stejný vnější obrys, nebo máte společné kontrolní body?',blocks=['registration']))
    candidate=None
    if source and doc.rooms:
        try:
            f=roof.fit(doc);candidate={k:f[k] for k in ['pitch_deg','fit_rmse_m','source_room_id','conflicting_top_vertices']}
            step('scan_roof','done' if roof.current(doc) else 'ready',['preview_scan_roof','apply_scan_roof'],'Měřené šikmé hrany předcházejí odhadu metrického sklonu z fotografií. Symetrii ověřte proti snímkům; hřeben je extrapolovaný a rovná úroveň je proxy z horních hran.')
        except ValueError as e:
            step('scan_roof','needs_evidence',['read_evidence','save_building_recipe'],str(e)+' Použijte doložený fotografický návrh nebo zaměření; nevynucujte sedlový tvar.')
        step('partition_zones','done' if zoning.current(doc) else 'ready',['preview_thermal_zoning','apply_thermal_zoning'],'Uzavřené měřené smyčky s auditem spojení. Neověřené hranice se ukládají jako návrh, nikoli potvrzené stěny.')
    reviewed=bool((doc.reconstruction or {}).get('completion_recipe'))
    stair_audit=scan_stairs.analyse(doc) if source else None
    if stair_audit:
        step('scan_stairs','needs_review' if stair_audit['detected_count'] else 'optional_input',['analyze_scan_stairs','read_evidence'],f"{stair_audit['detected_count']} detekcí schodiště. Nejprve ověřte skutečný obsah scanu; obalový kvádr neprokazuje přímé rameno a jednotlivé stupně. Půdorys nebo podrobný mesh je doplňující důkaz.")
    step('photo_interpretation','done' if reviewed else 'codex_review' if photos else 'needs_input',['read_evidence','get_building_completion','assign_building_photos','save_building_recipe'],'Codex musí skutečně prohlédnout pixely, přiřadit fasády, otvory, svah a společný bok; uložit vazby na scan, anotace a nejistoty. Web nemá autonomní vision službu.')
    from . import public_sources
    coverage=public_sources.state(doc)
    step('facade_coverage','done' if coverage['current'] else 'needs_review',['get_source_coverage','record_source_coverage'],
         'Posoudit původ zdrojů a všechny vnější fasády. Skryté nebo zakryté úseky mají neznámá okna, nikoli potvrzenou nulu. Zapsat i uživatelem hlášené neúplné výplně.')
    steps[-1]['required']=True
    if facts.stair_shape in ('turning','mixed') and not doc.plan_repair:limitations.append('Doložené stupně lze sestavit z anotovaného půdorysu přes preview_plan_repair. Obecný automatický výklad točitého/lomeného schodiště zatím chybí; přímé doplnění jej nenahrazuje.')
    if facts.stair_shape=='unknown' and not reviewed and not (stair_audit and stair_audit['detected_count']):questions.append(dict(id='stairs',question='Pokud průběh schodiště není ze scanu, půdorysu nebo snímků zřejmý, jaký má tvar?',blocks=['unsupported_stair_completion']))
    if facts.party_wall is None and not reviewed:questions.append(dict(id='party_wall',question='Je budova samostatná, nebo má společnou stěnu se sousedem?',blocks=['ambiguous_facade_boundary']))
    built=bool(doc.rooms and reviewed and b.status(doc)['building_current'])
    step('building','done' if built else 'ready' if reviewed else 'waiting',['preview_building_completion','apply_building_completion'],'Parametrické sestavení z doloženého receptu; kontrola uzavřenosti, střechy, otvorů a terénu. Podlahové úrovně se nemění.')
    step('context','done' if doc.site_context and site_context.state(doc)['current'] else 'ready' if built and facts.latitude is not None else 'needs_location' if facts.latitude is None else 'waiting',['search_building_location','load_map_context','get_job','preview_map_alignment','apply_map_alignment'],'Povinné pro každý model: ověřit správný polygon, terén, sousedy, sever a výšku. Neznámé místo je chybějící údaj, nikoli volitelný krok. GPS bod sám nedokládá registraci.')
    steps[-1]['required']=True
    from . import environment
    external=environment.state(doc)
    steps.extend(environment.steps(doc,external))
    from . import weather_selection
    climate=weather_selection.preview(doc)
    if climate['needs_location']:questions.append(dict(id='location',question='Ve které obci a okrese dům stojí? Pro přesné okolí přidejte adresu nebo mapový odkaz; pro počasí stačí jednoznačná obec.',blocks=['automatic_weather','context_only']))
    step('weather','done' if climate['method']=='nearest' else 'manual' if climate['method']=='manual' else 'needs_input',['search_building_location','record_building_description','get_project_weather','select_project_weather'],'Nejbližší dostupný EPW se vybírá automaticky podle souřadnic lokality; polohu z již uložených map není třeba zadávat znovu.')
    steps[-1]['required']=True
    known=(doc.brief or {}).get('parameter_sources',{});unknown=set((doc.brief or {}).get('unknown_fields',[]))
    if not any([facts.wall_description,facts.roof_description,known.get('wall_u'),known.get('wall_insulation_mm')]) and 'construction' not in unknown:
        questions.append(dict(id='construction',question='Co víte o zateplení stěn a střechy: materiál a přibližná tloušťka? Stačí vlastními slovy; neznámé údaje mohou zůstat odhadem.',blocks=['thermal_inputs'],optional=True))
    if not facts.window_description and 'window_u' not in known and 'windows' not in unknown:
        questions.append(dict(id='windows',question='Mají okna dvojsklo nebo trojsklo a přibližně z jakého roku jsou? Přesné Uw znát nemusíte.',blocks=['thermal_inputs'],optional=True))
    if not facts.ventilation_description and 'air_changes' not in known and 'operation' not in unknown:
        questions.append(dict(id='operation',question='Na kolik stupňů vytápíte, které části jsou nevytápěné a větráte okny, nebo rekuperací?',blocks=['operating_assumptions'],optional=True))
    validation=validate(doc)
    unapplied=bool(doc.building and any(not c['energy_applied'] and (c['boundary_type']=='party' or c['ground_contact_area_m2']>0) for c in doc.building.get('facade_contacts',[])))
    if unapplied:limitations.append('Stavební klasifikace soused/zemina se zatím nepřebírá do energetických okrajových podmínek. Geometricky uzavřený návrh není připravený fyzikální model.')
    if facts.heating_description or facts.hot_water_description or facts.pv_description:limitations.append('Popis zdroje vytápění, TUV a FVE je uložený. Současný Ideal Loads model nepočítá spotřebu plynu, účinnost kotle, TUV ani bilanci FVE/baterie.')
    if doc.plan_repair:
        from . import plan_repair
        step('plan_repair','done' if plan_repair.current(doc) else 'needs_review',['get_plan_repair','preview_plan_repair','apply_plan_repair'],'Potvrzený půdorys, anotované stupně, návazné střední roviny a zachované vzduchové objemy; fotovýplně a okrajové podmínky zemina/vytápěný soused.')
    step('thermal_parameters','ready',['record_building_description','update_settings','set_variant'],'Codex získá údaje ze slovního popisu a položí nejvýše několik souvisejících otázek. Přesné U ani práce ve formuláři nejsou nutné. Výslovné hodnoty převede do parametrů, neurčité vlastnosti uchová jako popis; navržené odhady označí a dohodne s uživatelem. Řez a skladby jsou bonus.')
    step('review_export','ready' if built else 'waiting',['review_project','export_completed_building','export_map_context'],'Ukažte 3D, půdorysy a podstatné nejistoty. Uchovejte reprodukční balíček; neschvalujte za uživatele.')
    from . import sensitivity
    uncertainty=sensitivity.state(doc)
    unavailable={p['key'] for p in uncertainty['parameters'] if p['availability']=='unavailable'}
    # These broad optional prompts must not re-request a topic whose evidence
    # the user already marked unavailable. Its uncertainty remains a range.
    suppressed=set()
    if unavailable & {'wall_u','roof_insulation_mm'}:suppressed.add('construction')
    if unavailable & {'window_u','shgc'}:suppressed.add('windows')
    if unavailable & {'air_changes','setpoint','garage_heating'}:suppressed.add('operation')
    questions=[q for q in questions if q['id'] not in suppressed]
    analysis_status='done' if uncertainty['current'] else 'running' if uncertainty['job'] and uncertainty['job']['status'] in ('queued','running') else 'stale' if uncertainty['stale'] else 'needs_reference'
    step('sensitivity',analysis_status,['get_sensitivity_analysis','configure_sensitivity_analysis','run_sensitivity_analysis','export_sensitivity_analysis'],'Součást každé modelace. Po autorizované referenční simulaci automaticky otestovat rozmezí neznámých vstupů a řadit podle vlivu na teplo i chlad. Nedostupné podklady ponechat v rozpětí; nejsou podmínkou pokračování. Po změně modelu nebo rozsahu analýzu aktualizovat.')
    priorities=(uncertainty.get('result') or {}).get('next_steps',[])[:3] if uncertainty['current'] else []
    from . import investigation
    try:measured=investigation.read_state(doc.id)
    except KeyError:measured={'datasets':[]}
    step('consumption_investigation','ready' if measured['datasets'] else 'needs_measurements',
         ['get_energy_investigation','upload_measured_data','import_measured_series','confirm_energy_invoice','discover_local_energy_systems','get_local_measurement_points','read_local_measurements','record_energy_investigation_check'],
         'Postupné odhalování: faktura/export/lokální API → rozsah a počasí → provozní hypotézy → cílené měření. Nevydávat rozdíl TMY a paliva za potvrzené plýtvání; nedostupné údaje uchovat jako nejistotu.')
    return dict(project_id=doc.id,revision=doc.revision,facts=facts.model_dump(mode='json'),steps=steps,questions=questions,limitations=limitations,
                candidate_roof=candidate,validation=validation,source_data=transfer,energy_ready=validation['valid'] and transfer['ready'] and not unapplied and climate['station'] is not None and external['ready_for_energy_interpretation'],approved=doc.approved_revision==doc.revision,
                environment=external,environment_complete=external['ready_for_energy_interpretation'],
                visual_draft_ready=built,automation='Existing deterministic tools plus Codex visual review; no autonomous vision inference or guarantee of unseen geometry.',
                optional_documents=['floorplans','building_sections','construction_assemblies'],thermal_parameter_basis=doc.settings.parameter_basis,
                weather=climate,conversation_first=True,question_policy='Nejprve využijte popis, podklady a již zodpovězené údaje; seskupte nejvýše 2–3 související otázky. Na neznámé údaje se opakovaně neptejte a nevynucujte UI ani přesné U.',
                source_manifest=[{k:e.get(k) for k in ['id','filename','kind','sha256','bytes']} for e in evidence],
                source_coverage=coverage,
                uncertainty_status=analysis_status,sensitivity_auto=doc.settings.sensitivity_auto,recommended_next_actions=priorities,
                unavailable_policy='Nedostupný údaj neopakovat jako požadavek. Uchovat pracovní interval, jeho původ a vliv; rozhodnutí ověřit v dostupných scénářích.')
