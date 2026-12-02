"""Human tasks merge evidence collection; the underlying PENB checks stay intact."""
ACTORS={'user':'Vaše úkoly','model':'Zpracuje RE:BUILD','specialist':'Pro specialistu'}

def task(id,actor,title,summary,output,requirements,destination='sources',example=''):
    return dict(id=id,actor=actor,title=title,summary=summary,output=output,requirement_ids=requirements.split(),destination=destination,example=example)

TASKS=[
 task('scope','user','Potvrďte, co máme hodnotit','Upřesněte rozsah budovy a účel průkazu.','Krátká odpověď, které objekty zahrnout a pro jaký účel PENB potřebujete.','identity.address identity.scope purpose.assessment',example='Hodnotíme: celý areál / jen hlavní budovu. Stav: dnešní / návrhový. Účel PENB: …'),
 task('dimensions','user','Doplňte chybějící rozměry','Výkres nebo zaměření budovy, oken a dveří v jednom úkolu.','Řez a chybějící půdorys; případně označený náčrt s měřením v metrech.','geometry.plans geometry.levels geometry.openings boundaries.ground',example='Okno A, podlaží …: výška celého otvoru … m, parapet … m. Výška od podlahy … k podlaze …: … m.'),
 task('rooms','user','Označte využití a vytápění místností','Do půdorysu napište, co se kde nachází a které prostory se vytápějí.','Označený půdorys nebo krátký seznam místností a jejich skutečného využití.','zones.use boundaries.contacts boundaries.neighbours',example='1. PP, sklad: nevytápěný. Místnost 41: byt, používaný / nepoužívaný. Kuchyň: vytápěná.'),
 task('exterior','user','Vyfoťte budovu zvenku','Všechny strany, okna a dveře, okolní překážky a žaluzie.','Fotky každé fasády a odlišných typů výplní; u fotky označte, kterou část zachycuje.','shading.obstacles shading.devices','photos'),
 task('plant','user','Zdokumentujte vytápění a teplou vodu','Kotelna, zásobníky, čerpadla a ovládání patří do jednoho souboru podkladů.','Celkový pohled, čitelné štítky zařízení a poznámka, které části budovy zásobují.','heating.sources heating.distribution dhw.coverage','photos'),
 task('ventilation','user','Zjistěte, jak se místnosti větrají','Rozlište větrání okny a prostory napojené na vzduchotechniku.','Seznam obsluhovaných místností a fotky jednotek včetně štítků.','ventilation.coverage','photos'),
 task('devices','user','Potvrďte další instalovaná zařízení','Klimatizace, úprava vlhkosti a výroba energie: ano, ne, nebo nevím.','U každého zařízení potvrzení přítomnosti a umístění; pokud existuje, přidejte fotku štítku.','cooling.presence humidity.presence renewables.presence','photos',example='Klimatizace: ano/ne/nevím, místnosti … Fotovoltaika: ano/ne/nevím. Aktivní zvlhčování nebo odvlhčování: ano/ne/nevím.'),
 task('lighting','user','Sepište a vyfoťte osvětlení','Typy světel, jejich počet a způsob zapínání.','Pro každý odlišný typ místnosti fotka svítidla, počet, příkon ze štítku a způsob ovládání.','lighting.installed','photos'),
 task('model','model','Doplnit a ověřit model','Přepis výkresů, výměry a přiřazení konstrukcí zpracuje RE:BUILD.','Model porovnaný s podklady a připravený pro lidskou kontrolu.','geometry.orientation geometry.audit area.external opaque.assignment openings.assignment'),
 task('thermal','specialist','Stanovit tepelné vlastnosti','Materiály, U, tepelné vazby a infiltrace.','Doložené nebo zdůvodněně odhadnuté vlastnosti přiřazené správným konstrukcím.','opaque.walls opaque.roofs opaque.floors opaque.belowground opaque.internal opaque.mass openings.windows openings.doors bridges.method profiles.infiltration'),
 task('normative','specialist','Sestavit normové zadání','Zóny, klima, profily a výpočtové metody.','Normové zadání pro potvrzený rozsah a účel.','purpose.document zones.assignment boundaries.method shading.method climate.dataset profiles.normative openings.daylight dhw.demand lighting.method'),
 task('system-parameters','specialist','Doplnit parametry soustav','Účinnosti, ztráty a případné podrobnosti instalovaných technologií.','Úplné parametry pro skutečně přítomné soustavy a zvolené metody.','heating.performance cooling.parameters ventilation.parameters humidity.parameters dhw.storage renewables.solar renewables.pv'),
 task('recommendations','specialist','Posoudit doporučení a alternativy','Technické možnosti a vhodná opatření.','Příslušné posouzení a doporučení pro hodnocenou budovu.','alternatives.feasibility'),
]

# A task says what evidence a person supplies. Numerical/method acceptance is
# retained in the technical check rather than being implied by a photograph.
ASKS={
 'identity.scope':('Které objekty zahrnout','Potvrďte, zda hodnotíme všechny objekty, nebo jen vymezenou část. Podklady a model pak sjednotíme na stejný rozsah.'),
 'purpose.assessment':('K čemu průkaz potřebujete','Napište účel PENB a zda posuzujeme dnešní stav, nebo navrženou úpravu.'),
 'geometry.plans':('Chybějící půdorysy','Přiložte jen chybějící části uvedené níže. Už dodané půdorysy znovu nenahrávejte. Pokud další výkres nemáte, tyto části bude potřeba zaměřit.'),
 'geometry.levels':('Výšky budovy','Doplňte chybějící výšky mezi podlahami, světlé výšky místností a výšku střechy. Nejlépe řezem; pokud není dostupný, zaměřením. Již doložené kóty se znovu neměří.'),
 'geometry.openings':('Rozměry oken a dveří','U odlišných typů doplňte chybějící šířku a celkovou výšku otvoru; u okna také výšku parapetu nad podlahou. Zapište, ke kterému otvoru v půdorysu měření patří.'),
 'boundaries.ground':('Suterén vůči terénu','Zapište, kolik z venkovních stěn suterénu je pod zemí. Chybějící rozměry označte v náčrtu a přidejte fotku místa.'),
 'zones.use':('Jak se místnosti používají','Označte skutečné využití a vytápěné či nevytápěné prostory. Zaměřte se na nejasné suterény, byt, kuchyň a sportovní provozy.'),
 'boundaries.contacts':('Co je za stěnou, podlahou nebo stropem','V půdorysu označte nejasné styky s nevytápěnou místností, sousední budovou nebo zeminou.'),
 'boundaries.neighbours':('Nevytápěné sousední prostory','Pokud takové prostory jsou, doplňte jejich využití, způsob větrání a dostupné fotografie. Pokud si nejste jistí, označte „nevím“.'),
 'shading.obstacles':('Fasády a okolí','Vyfoťte každou stranu budovy včetně okolních staveb, přesahů střechy a terénu. Jedna fotka může doložit více věcí a stačí ji nahrát jednou.'),
 'shading.devices':('Okna, dveře a clony','Vyfoťte odlišné typy oken a dveří zblízka. Uveďte, kde jsou žaluzie či rolety a zda se ovládají ručně nebo automaticky.'),
 'heating.sources':('Zdroje tepla','Vyfoťte čitelné štítky kotlů nebo jiných zdrojů a celkový pohled na jejich zapojení. Potvrďte, které objekty zásobují.'),
 'heating.distribution':('Rozvody a ovládání','Vyfoťte čerpadla, hlavní rozvody, regulaci a příklady otopných těles. Uveďte, které prostory nebo okruhy mají samostatné ovládání.'),
 'dhw.coverage':('Teplá voda','Vyfoťte zásobníky včetně štítků a připojeného potrubí. Napište, do kterých provozů se z nich teplá voda dodává.'),
 'ventilation.coverage':('Větrání','Označte místnosti větrané okny a místnosti napojené na vzduchotechniku. U jednotek vyfoťte štítky. Průtoky a účinnosti určíme z dokumentace se specialistou.'),
 'cooling.presence':('Klimatizace','Je někde instalovaná klimatizace? Stačí ano/ne/nevím a seznam místností. U přítomných jednotek vyfoťte štítek.'),
 'humidity.presence':('Zvlhčování nebo odvlhčování','Je instalované zařízení, které vzduch aktivně zvlhčuje nebo odvlhčuje? Uveďte ano/ne/nevím a kde. Samotný snímač vlhkosti se nepočítá.'),
 'renewables.presence':('Výroba energie','Potvrďte současný solární ohřev vody, případné fotovoltaické panely nebo jinou výrobu energie. Uveďte, které budově patří, a přidejte fotku nebo technický list.'),
 'lighting.installed':('Světla','U odlišných typů místností zaznamenejte počet a typ svítidel, příkon uvedený na štítku a způsob zapínání: vypínač, čidlo nebo jiné řízení.'),
}

def build(rows):
    by={r['id']:r for r in rows};seen=set();actions=[]
    definitions=[*TASKS]
    assigned={id for t in TASKS for id in t['requirement_ids']}
    # A future contract extension must remain visible even without a custom task.
    for stage,actor in [('building','user'),('model','model'),('specialist','specialist')]:
        other=[r['id'] for r in rows if r['id'] not in assigned and ('model' if r['stage']=='model' else 'specialist' if r['stage']=='specialist' or r.get('route')=='specialist' else 'user')==actor]
        if other:definitions.append(task('other-'+actor,actor,'Doplnit další podklady','Další zjištěné požadavky.','Podklady podle jednotlivých bodů.',' '.join(other)))
    for definition in definitions:
        members=[by[id] for id in definition['requirement_ids'] if id in by]
        if not members:continue
        if seen.intersection(r['id'] for r in members):raise ValueError('Jeden požadavek patří více uživatelským úkolům.')
        seen.update(r['id'] for r in members)
        pending=[r for r in members if r['status'] not in ('documented','not_applicable')]
        if definition['id']=='scope' and {r['id'] for r in pending}=={'purpose.assessment'}:
            definition={**definition,'title':'Upřesněte účel PENB','summary':'Rozsah je potvrzený. Zbývá účel průkazu a hodnocený stav.',
                'output':'Krátká odpověď, k čemu průkaz potřebujete a zda hodnotíme dnešní nebo navržený stav.',
                'example':'Účel PENB: … Hodnocený stav: dnešní / návrhový.'}
        steps=[]
        for row in pending:
            concrete=row.get('followup_steps') or []
            if concrete:
                for i,s in enumerate(concrete):steps.append(dict(key=row['id']+':'+str(i),requirement_id=row['id'],title=s['title'],instruction=s['instruction'],parts=[s['part']],status=row['status'],conditional=row['status']=='conditional'))
            else:
                title,instruction=ASKS.get(row['id'],(row['label'],row['next_action']))
                steps.append(dict(key=row['id'],requirement_id=row['id'],title=title,instruction=instruction,parts=row['parts'],status=row['status'],conditional=row['status']=='conditional'))
        actions.append({**definition,'requirement_ids':[r['id'] for r in members],'pending_ids':[r['id'] for r in pending],'steps':steps,
            'parts':list(dict.fromkeys(p for r in pending for p in r['parts'])),'complete':not pending})
    return dict(actions=actions,actors=ACTORS,counts={actor:sum(a['actor']==actor and not a['complete'] for a in actions) for actor in ACTORS},
        policy='Uživatelský úkol sdružuje související podklady. Každý požadavek zůstává právě v jednom úkolu; úkol není vyřešený pouhým otevřením ani nahráním jedné fotografie.')
