"""Source checklist for every PENB input family, without running geometry/energy.

This is an evidence audit, not method acceptance. Optional calculation fields
are not made mandatory by listing the contract. Exact operands are checked by
the existing PENB workflow after the method and the real model are prepared.
"""
from collections import Counter

VERSION='penb-source-coverage-1'
STAGES={'building':'Údaje o budově','model':'Kontrola modelu','specialist':'Zpracovatel PENB'}
ROUTES={'documents':'Dokumentace','site':'Obhlídka','specialist':'Odborné posouzení','model':'Kontrola modelu','owner':'Správce / zadavatel'}

def item(id,group,label,part,action,stage='building',route='documents',condition=None):
    return dict(id=id,group=group,label=label,default_part=part,action=action,stage=stage,route=route,condition=condition)

CATALOG=[
 item('identity.address','identity','Identifikace a adresa','Hodnocená budova','Ověřit adresu a identifikátor proti původním podkladům.'),
 item('identity.scope','identity','Rozsah hodnocení a aktuální stav','Všechny hodnocené objekty','Sjednotit rozsah dokumentace, modelu a energetických souhrnů; určit datum hodnoceného stavu.',route='owner'),
 item('purpose.assessment','purpose','Účel PENB a hodnocený stav','Celé hodnocení','Zadavatel určí účel průkazu a zda jde o skutečný nebo navržený stav.',route='owner'),
 item('purpose.document','purpose','Režim posouzení a údaje protokolu','Celé hodnocení','Zpracovatel doplní příslušný režim požadavků a údaje protokolu podle účelu.',stage='specialist',route='specialist'),
 item('geometry.plans','geometry','Úplné půdorysy všech hodnocených částí','Všechna podlaží','Porovnat pokrytí všech podlaží a křídel; doplnit jen nedodané části.'),
 item('geometry.levels','geometry','Výšky, stropy, střecha a terén','Podlaží a obálka','Doplnit řez nebo zaměřit chybějící úrovně, světlé výšky, tloušťky stropů a tvar střechy.'),
 item('geometry.openings','geometry','Rozměry a úplnost otvorů','Fasády a výplně','Ověřit celý otvor: polohu, šířku, výšku, parapet a počet na každé fasádě.',route='site'),
 item('geometry.orientation','geometry','Orientace budovy a fasád','Celá obálka','Doložit sever a přiřadit orientaci skutečným fasádám z georeference nebo zaměření.',stage='model',route='model'),
 item('geometry.audit','geometry','Ověření přepisu a tepelných ploch','Celý model','Porovnat model s originály, návaznosti podlaží, objemy a uzavření obálky.',stage='model',route='model'),
 item('area.external','reference_area','Aktuální energeticky vztažná plocha','Stejný rozsah jako model','Stanovit plochu z vnějších rozměrů stejného rozsahu a stavu; historický souhrn ponechat odděleně.',stage='model',route='model'),
 item('zones.use','zones','Využití a vytápění jednotlivých prostorů','Všechny provozy a podlaží','Správce označí funkce a vytápěné či nevytápěné části; přiřadit je k půdorysu.',route='owner'),
 item('zones.assignment','zones','Přiřazení prostorů do energetických zón','Celý model','Zpracovatel navrhne zóny podle užívání, vnitřních podmínek a obsluhujících soustav.',stage='specialist',route='specialist'),
 item('opaque.walls','opaque','U typů obvodových stěn','Obvodové stěny','Určit U jednotlivých typů z dokladů nebo zdůvodněného odborného odhadu.',route='specialist'),
 item('opaque.roofs','opaque','U střech a stropů k venkovnímu prostředí','Střechy a horní hranice','Určit tepelný parametr skutečného provedení střech a stropů; doložit metodu.',route='specialist'),
 item('opaque.floors','opaque','Tepelné vlastnosti podlah','Podlahy k zemině či venkovnímu prostředí','Zjistit skladbu nebo přijatý tepelný odpor; rozlišit konstrukci od vlivu zeminy.',route='specialist'),
 item('opaque.belowground','opaque','Tepelné vlastnosti stěn v zemině','Obvod suterénů','Určit provedení a odpor stěn pod terénem podle použité zemní metody.',route='specialist'),
 item('opaque.internal','opaque','Konstrukce mezi různými teplotními prostředími','Vnitřní tepelné hranice','Doplnit potřebné vlastnosti konstrukcí mezi zónami a nevytápěnými částmi.',route='specialist'),
 item('opaque.mass','opaque','Akumulace a povrchové vlastnosti','Typy konstrukcí','Zpracovatel přiřadí zdrojové kapacity nebo přípustné třídy a potřebné povrchové vlastnosti; skryté vrstvy se nevymýšlejí.',stage='specialist',route='specialist'),
 item('opaque.assignment','opaque','Přiřazení typů ke skutečným plochám','Stěny, střechy a podlahy modelu','Přiřadit typ každé dotčené ploše a zkontrolovat výměry bez duplicit.',stage='model',route='model'),
 item('openings.windows','openings','Uw a solární vlastnosti oken','Jednotlivé typy oken','Doložit Uw celého okna, g a potřebný podíl rámu; při chybějících dokladech zaznamenat odborný odhad.',route='specialist'),
 item('openings.doors','openings','Ud a provedení dveří a vrat','Vnější dveře a vrata','Rozdělit venkovní výplně podle typu a doložit nebo odborně odhadnout jejich parametry.',route='site'),
 item('openings.assignment','openings','Typy výplní přiřazené otvorům','Všechny otvory modelu','Přiřadit typ každému otvoru, včetně prosklených dveří a případných světlíků.',stage='model',route='model'),
 item('openings.daylight','openings','Optické podklady pro denní osvětlení','Prostory se započtením denního světla','Podle zvolené metody doplnit viditelnou propustnost, geometrii otvorů a stínění.',stage='specialist',route='specialist',condition='daylight'),
 item('bridges.method','bridges','Tepelné vazby a opakované mosty','Napojení obálky','Specialista zvolí přípustnou souhrnnou nebo detailní metodu a doloží parametry pro skutečné detaily.',route='specialist'),
 item('boundaries.contacts','boundaries','Sousední prostředí jednotlivých ploch','Obálka a vnitřní tepelné hranice','Označit styk s venkem, zeminou, jinou vytápěnou budovou a nevytápěnými prostory.',route='site'),
 item('boundaries.ground','boundaries','Rozměry a zapuštění zemních kontaktů','Podlahy a stěny suterénů','Zjistit plochy, exponovaný obvod, hloubku a rozsah zapuštění podle skutečného terénu.',route='site',condition='ground'),
 item('boundaries.neighbours','boundaries','Podmínky sousedních nevytápěných prostorů','Nevytápěné části a sousedé','Zjistit využití, konstrukce a větrání sousedního prostoru potřebné zvolenou metodou.',route='owner',condition='unheated'),
 item('boundaries.method','boundaries','Metoda zeminy a okrajové podmínky','Zemní a sousední kontakty','Zpracovatel doplní přípustnou metodu a její půdní a teplotní parametry; nejde o měření teploty zeminy jako povinný podklad.',stage='specialist',route='specialist'),
 item('shading.obstacles','shading','Okolní a vlastní stínění','Všechny osluněné fasády a střechy','Zachytit sousedy, přesahy, ostění, terén a další překážky včetně jejich polohy a potřebných rozměrů.',route='site'),
 item('shading.devices','shading','Clony, žaluzie a jejich řízení','Okna a prosklené výplně','Potvrdit přítomnost či absenci stínicích prvků; u přítomných zjistit typ, umístění a řízení.',route='site'),
 item('shading.method','shading','Výpočtové zahrnutí stínění','Skutečné výplně a kolektory','Zpracovatel naváže geometrické nebo přípustné zjednodušené stínění na konkrétní plochy.',stage='specialist',route='specialist'),
 item('climate.dataset','climate','Normové klima a vydání','Lokalita budovy','Zpracovatel zvolí a doloží normový klimatický soubor; provozní EPW jej automaticky nenahrazuje.',stage='specialist',route='specialist'),
 item('profiles.normative','profiles','Normové profily provozů','Jednotlivé energetické zóny','Zpracovatel přiřadí zdrojové profily, teploty, obsazenost, vnitřní zisky a kalendáře podle skutečného užívání.',stage='specialist',route='specialist'),
 item('profiles.infiltration','profiles','Infiltrace a vzduchotěsnost','Vytápěné zóny a jejich obálka','Zaznamenat stav těsnění a větrací spáry; specialista určí přípustnou hodnotu nebo metodu. Zkouška vzduchotěsnosti není automatická podmínka.',route='specialist'),
 item('heating.sources','heating','Současné zdroje a jejich pokrytí','Zdroje vytápění a obsluhované části','Vyfotit současné štítky, zjistit počty, výkony, energonositele a propojení se zónami.',route='site'),
 item('heating.performance','heating','Účinnosti a provozní charakteristiky zdrojů','Skutečné zdroje vytápění','Doložit parametry pro vybranou přípustnou metodu ze štítků, dokumentace nebo odborného podkladu.',route='specialist',condition='heating'),
 item('heating.distribution','heating','Rozvody, sdílení, regulace a pomocné energie','Otopné okruhy a zóny','Zjistit otopná tělesa, řízení, rozvody, jejich izolaci a čerpadla; podrobnosti podle zvolené metody.',route='site',condition='heating'),
 item('cooling.presence','cooling','Existence chlazení a jeho působnost','Všechny provozy','Správce potvrdí, kde je nebo není chlazení; přítomné jednotky označit v půdorysu.',route='owner'),
 item('cooling.parameters','cooling','Parametry chladicí soustavy','Chlazené prostory a soustava','Pokud je chlazení přítomné, doplnit zdroje, účinnost, distribuci, regulaci a pomocné příkony.',route='specialist',condition='cooling'),
 item('ventilation.coverage','ventilation','Způsob větrání a obsluhované prostory','Všechny provozy','Rozlišit přirozené a nucené větrání a přiřadit každou jednotku k místnostem.',route='site'),
 item('ventilation.parameters','ventilation','Průtoky, rekuperace, ventilátory a řízení','Vzduchotechnické soustavy','Zjistit průtoky, tepelné získávání, příkony a řízení; při úpravě vzduchu také zapojení ohřívačů a chladičů.',route='site',condition='mechanical'),
 item('humidity.presence','humidity','Existence aktivní úpravy vlhkosti','Všechny provozy','Potvrdit přítomnost nebo absenci zvlhčování či odvlhčování; čidlo vlhkosti není takové zařízení.',route='owner'),
 item('humidity.parameters','humidity','Parametry úpravy vlhkosti','Obsluhované prostory a soustava','Je-li zařízení přítomné, doložit výkon, energonositel, řízení a vazbu na větrání.',route='specialist',condition='humidity'),
 item('dhw.coverage','dhw','Příprava TV a zásobované provozy','Zdroje TV a odběrná místa','Zjistit zdroje, zapojení, společné zásobování a oddělení školních, sportovních a kuchyňských odběrů.',route='site'),
 item('dhw.storage','dhw','Zásobníky, rozvody a cirkulace TV','Soustava teplé vody','Doplnit objemy, izolaci a ztráty zásobníků, rozvody, cirkulaci, čerpadla a řízení.',route='site',condition='dhw'),
 item('dhw.demand','dhw','Normová potřeba a metoda teplé vody','Provozy s odběrem TV','Zpracovatel určí typickou potřebu podle příslušných provozů a podklady pro výpočet zdroje a ztrát.',stage='specialist',route='specialist',condition='dhw'),
 item('lighting.installed','lighting','Instalované osvětlení a řízení','Učebny, komunikace a ostatní provozy','Sepsat typy, počty a příkony svítidel, řízení a funkce místností.',route='site'),
 item('lighting.method','lighting','Metoda osvětlení a denní světlo','Jednotlivé provozy','Zpracovatel zvolí přípustnou metodu a její úplné vstupy včetně případného denního světla.',stage='specialist',route='specialist'),
 item('renewables.presence','renewables','OZE a přidělení výroby','Celý areál a soustavy','Potvrdit solární ohřev, FVE a další výrobu; zjistit, které budově a službě patří.',route='site'),
 item('renewables.solar','renewables','Solární termika a její zapojení','Kolektory, zásobníky a odběry TV','Doplnit typ a parametry kolektorů, plochu, sklon, orientaci, stínění a hydraulické zapojení.',route='site',condition='solar'),
 item('renewables.pv','renewables','FVE, akumulace a energetické hranice','Fotovoltaika a její odběry','Je-li FVE přítomná, zjistit výkon, orientaci, zapojení, akumulaci, sdílení a přetoky.',route='specialist',condition='pv'),
 item('alternatives.feasibility','alternatives','Podklady pro alternativy a doporučení','Hodnocená budova a technické soustavy','Zpracovatel zjistí použitelnost alternativ a opatření a doplní potřebné technické a ekonomické podklady podle účelu.',stage='specialist',route='specialist'),
]
INDEX={r['id']:r for r in CATALOG}

def report(doc,facts,pages):
    from .penb import INPUTS
    from .penb_workflow import GROUP_FIELDS
    linked={id:[] for id in INDEX};enabled=False
    mode=((doc.source_data or {}).get('model_context') or {}).get('state','existing')
    for f in facts:
        for link in f.get('requirement_links',[]):
            enabled=True
            if link['requirement_id'] in linked:linked[link['requirement_id']].append((f,link))
    rows=[]
    for spec in CATALOG:
        links=linked[spec['id']];primary=[f for f,l in links if l['role']=='value' and f.get('disposition')!='exclude'];context=[f for f,l in links if l['role']=='context']
        # Only explicit current, source-backed false can establish absence.
        absence=[f for f,l in links if l['role']=='not_applicable' and f['status']=='documented' and f['value'] is False and f['state']==mode and f.get('source_refs') and f.get('transfer_status')!='stale' and f.get('disposition')!='exclude']
        states={f['status'] for f in primary};stale=any(f.get('transfer_status')=='stale' for f in primary)
        if stale:status='stale'
        elif 'conflict' in states:status='conflict'
        elif primary and all(f['status']=='documented' and f['state']==mode for f in primary):status='documented'
        elif 'estimated' in states:status='estimated'
        else:status='missing'
        applicability='required'
        if spec['condition']:
            applicability='conditional'
            if absence and any(f['status'] in ('documented','estimated','conflict') and f.get('value') is not None for f in primary):status='conflict';applicability='required'
            elif absence:status='not_applicable';applicability='not_applicable'
            elif primary:applicability='required'
            elif links:status='conditional'
            else:status='conditional'
        # Context is useful evidence, not satisfaction of a missing parameter.
        if status=='missing' and context:status='partial'
        spatial=list(dict.fromkeys(f['subject'] for f in (absence if status=='not_applicable' else primary or absence or context))) or [spec['default_part']+' · rozsah upřesnit']
        actions=[] if status=='not_applicable' else list(dict.fromkeys(f['next_action'] for f in primary if f.get('next_action')))
        notes=list(dict.fromkeys(f['note'] for f in (absence if status=='not_applicable' else primary+absence)))
        refs=[]
        for f in primary+context+absence:
            for ref in f.get('source_refs',[]):
                if ref not in refs:refs.append(ref)
        rows.append(dict(**spec,status=status,applicability=applicability,parts=spatial,
            followup_steps=[s for f in primary for s in f.get('followup_steps',[])],
            next_action='Požadavek se při doložené nepřítomnosti neuplatní; při změně systému ověřit znovu.' if status=='not_applicable' else ' '.join(actions) or spec['action'],note=' '.join(notes),
            fact_ids=[f['id'] for f in primary],context_fact_ids=[f['id'] for f in context],
            source_refs=refs,values=[dict(label=f.get('label') or f['property'],display=f.get('display_value'),value=f['value'],unit=f['unit']) for f in primary if f['value'] is not None],
            element_ids=list(dict.fromkeys(i for f in primary for i in f.get('element_ids',[]))),
            transfer_checked=bool(primary) and all(f.get('transfer_status') in ('documented_used','documented_registered') for f in primary)))
    counts=dict(Counter(r['status'] for r in rows))
    groups=[dict(id=key,label=label,section=section,calculation_fields=GROUP_FIELDS[key],
        total=sum(r['group']==key for r in rows),
        unresolved=sum(r['group']==key and r['status'] not in ('documented','not_applicable') for r in rows))
        for key,label,section,*_ in INPUTS]
    gaps=[r for r in rows if r['status'] not in ('documented','not_applicable')]
    referenced={r['asset_id'] for f in facts for r in f.get('source_refs',[])}
    excluded={e['id'] for e in doc.evidence if e['id'] not in referenced and all(p['status']=='excluded' for p in pages if p['asset_id']==e['id']) and any(p['asset_id']==e['id'] for p in pages)}
    from .penb_intake_actions import build as build_actions
    action_plan=build_actions(rows)
    return dict(version=VERSION,enabled=enabled,project_id=doc.id,revision=doc.revision,groups=groups,rows=rows,counts=counts,
        action_plan=action_plan,
        stage_counts={stage:sum(r['stage']==stage for r in gaps) for stage in STAGES},stages=STAGES,routes=ROUTES,
        documents=[dict(asset_id=e['id'],filename=e['filename'],pages=e.get('pages') or 1,
            role='derived_report' if e.get('generated') else 'excluded' if e['id'] in excluded else 'source',
            reviewed_pages=sum(p['asset_id']==e['id'] and p['status'] not in ('unreviewed','deferred') for p in pages)) for e in doc.evidence if e.get('kind') in ('document','floorplan','photo')],
        all_checklist_rows_documented=not gaps,data_completeness_verified=False,can_generate_valid_penb=False,
        method_contract='Všech 20 oblastí zadání. Konkrétní požadované operandy závisejí na potvrzených systémech a vybraných metodách; volitelná pole smlouvy nejsou automaticky povinná.',
        completion_policy='Doložení v tomto přehledu není přenosem, lidskou přejímkou ani ověřením metody. Úplnost přesného výpočtového zadání potvrzuje navazující PENB workflow; technické chyby modelu nejsou chybějící dokumenty.')
