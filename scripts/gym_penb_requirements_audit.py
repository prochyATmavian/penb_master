"""Repeatable audit of the retained Gymnázium sources; prepares MCP upsert only."""
import json,hashlib
from pathlib import Path
from backend import source_data as sd,penb_input_coverage as coverage
from backend.models import Document

OUT=Path('artifacts/gym-vitezna-plan-extraction-2026-11-12')
doc=Document.model_validate_json((OUT/'project-before-requirements.json').read_text())
facts={f['id']:sd.Fact.model_validate({k:v for k,v in f.items() if k in sd.Fact.model_fields}).model_dump(mode='json') for f in doc.source_data['facts']}
def link(id,requirement,role='value'):
    value=dict(requirement_id=requirement,role=role)
    if value not in facts[id]['requirement_links']:facts[id]['requirement_links'].append(value)
def new(req,part,action,note,refs=(),elements=(),status='missing',value=None):
    spec=coverage.INDEX[req];id='penb-'+req.replace('.','-')
    category={'identity':'building','purpose':'building','geometry':'geometry','reference_area':'geometry','zones':'operation','opaque':'constructions','openings':'openings','bridges':'constructions','boundaries':'geometry','shading':'openings','climate':'other','profiles':'operation','alternatives':'other'}.get(spec['group'],'systems')
    facts[id]=dict(id=id,label=spec['label'],category=category,subject=part,property=req.replace('.','_'),status=status,value=value,unit='popis',state='existing',source_refs=list(refs),element_ids=list(elements),targets=[],scope='unassigned',disposition='defer',note=note,next_action=action,requirement_links=[])
    link(id,req);return id
def refs(*ids):return list({json.dumps(r,sort_keys=True):r for id in ids for r in facts[id]['source_refs']}.values())
rooms=[r.id for r in doc.rooms];parts=(doc.building or {}).get('parts',[])
openings=[p['id'] for p in parts if p['kind'] in ('window','door')]
opaque=[p['id'] for p in parts if p['kind'] in ('facade','roof','slab')]
SCHOOL='Hlavní škola · 1.PP a 1.–4.NP'
SPORT='Sportovní křídlo · 1.PP a 1.–3.NP'
AREAL='Celý areál · hlavní škola a sportovní křídlo'
PLANT='Společná kotelna pod sportovním křídlem; zásobování školy i sportu'

for fact,req in [
 ('building-address','identity.address'),('scope-reconciliation','identity.scope'),
 ('sport-wing-plans','geometry.plans'),('missing-sections-roof','geometry.levels'),('opening-vertical-dimensions','geometry.openings'),
 ('heated-boundaries','zones.use'),('wall-u-current','opaque.walls'),('roof-assembly-current','opaque.roofs'),
 ('ground-floor-assembly','opaque.floors'),('underground-wall-assembly','opaque.belowground'),('internal-floor-assembly','opaque.internal'),
 ('windows-thermal','openings.windows'),('doors-thermal','openings.doors'),('current-heating','heating.sources'),
 ('cooling-presence','cooling.presence'),('ahu-details','ventilation.parameters'),('humidity-presence','humidity.presence'),
 ('dhw-details','dhw.storage'),('lighting-details','lighting.installed'),('solar-details','renewables.solar')]:link(fact,req)

# Context never masquerades as the missing numerical operand.
for id,reqs in {
 'reference-area':['area.external','identity.scope'],'heated-volume':['geometry.audit'],
 'storeys':['geometry.plans','geometry.levels'],'structure':['opaque.walls','opaque.mass'],
 'facade-history':['opaque.walls'],'facade-state-reconciliation':['opaque.walls'],
 'retrofit-2020':['opaque.walls','profiles.infiltration'],'wall-assembly-current':['opaque.walls'],
 'glazing':['openings.windows','openings.daylight'],'thermal-bridge-observation':['bridges.method'],
 'boiler-total':['heating.sources','heating.performance'],'boiler-design':['heating.sources','heating.performance'],
 'tank-count':['dhw.coverage','dhw.storage'],'collector-area':['renewables.presence','renewables.solar','dhw.coverage'],
 'kitchen-ahu':['ventilation.coverage','ventilation.parameters'],
 'caretaker-flat':['zones.use','zones.assignment','profiles.normative'],
 'sport-uses':['zones.use','zones.assignment','profiles.normative'],
 'occupancy-students':['profiles.normative','dhw.demand'],'occupancy-staff':['profiles.normative','dhw.demand'],
 'public-facade':['shading.obstacles','shading.devices','geometry.openings','openings.daylight'],
 'old-uem':['opaque.walls'],'old-envelope-area':['geometry.audit','area.external'],
 'cooling-presence':['cooling.parameters'],'humidity-presence':['humidity.parameters'],
 'pv-presence':['renewables.pv','renewables.presence'],'heated-boundaries':['boundaries.neighbours'],
}.items():
    for req in reqs:link(id,req,'context')
for i in range(6):
    link('plan-'+str(i),'geometry.plans','context');link('plan-'+str(i),'geometry.openings','context')
for i in range(1,5):link('floor-level-'+str(i),'geometry.levels','context')

facts['sport-wing-plans']['subject']=SPORT+' · nadzemní části za ořezem školních listů'
facts['opening-vertical-dimensions']['subject']='Okna a dveře · '+AREAL
facts['opening-vertical-dimensions']['element_ids']=openings
facts['wall-u-current']['subject']='Fasády školy i sportovního křídla · současné provedení po rekonstrukcích'
facts['roof-assembly-current']['subject']='Střecha hlavní školy a střecha sportovního křídla'
facts['ground-floor-assembly']['subject']='Podlahy u zeminy · škola 1.PP a kotelna / sport 1.PP'
facts['underground-wall-assembly']['subject']='Zemní stěny · škola 1.PP a sportovní křídlo 1.PP'
facts['internal-floor-assembly']['subject']='Stropy a stěny mezi rozdílně vytápěnými částmi školy, sportu a suterénů'
facts['windows-thermal']['subject']='Typy oken · škola 1.PP–4.NP a sportovní křídlo'
facts['doors-thermal']['subject']='Vstupy školy, sportovního křídla a venkovní dveře suterénů'
facts['current-heating']['subject']=PLANT
facts['dhw-details']['subject']='Dva popsané zásobníky TV v kotelně a rozvody do školy, sportu a kuchyně'
facts['ahu-details']['subject']='VZT kuchyně; další jednotky a jejich působnost dosud nepotvrzené'
facts['lighting-details']['subject']='Učebny, kabinety, chodby, kuchyň, tělocvičny, byt a suterény'
facts['cooling-presence']['subject']=AREAL+' · případné jednotlivé klimatizované místnosti'
facts['humidity-presence']['subject']=AREAL+' · případná zařízení úpravy vlhkosti'
facts['solar-details']['subject']='Solární termické kolektory a napojení na TV společné kotelny'

new('purpose.assessment',AREAL,'Zadavatel upřesní účel PENB a datum skutečného nebo navrženého stavu.','Účel není určen dodanými půdorysy a historickým popisem. Nesmí se odvodit z účelu starého PENB.')
new('purpose.document',AREAL,'Zpracovatel doplní režim posouzení a identifikační údaje protokolu podle potvrzeného účelu.','Úkol pro zpracovatele, nikoli požadavek na nový výkres nebo návštěvu. Volba metod navazuje na kontrolu modelu.')
new('geometry.orientation','Fasády hlavní školy a sportovního křídla','Provázat sever z georeference s půdorysy a skutečnými fasádami modelu.','Popis uvádí podélné fasády orientované sever–jih. Přesné přiřazení všech fasád modelu je samostatná kontrola; obecný text nepředstírá ověřený azimut každé plochy.',refs('structure'),rooms)
new('geometry.audit','Školní model 1.PP–4.NP a dosud chybějící nadzemní sportovní křídlo','Porovnat půdorysné překryvy, otvory a všechny hodnocené části; opravit návaznost podlaží a zkontrolovat celou obálku.','Pracovní model existuje. Není potvrzený člověkem a jeho analytická návaznost podlaží má technickou blokaci. Nejde o požadavek znovu dodat již přijaté školní půdorysy.',refs('plan-0','plan-2','plan-3','plan-4','plan-5'),rooms)
new('area.external',AREAL,'Po sjednocení rozsahu spočítat aktuální energeticky vztažnou plochu z vnějších rozměrů jednotlivých podlaží.','Doložených 6 229 m² je historický souhrn celého areálu. Není ověřenou aktuální výměrou samotného školního modelu.',refs('reference-area'),rooms)
new('zones.assignment','Učebny a kabinety školy; kuchyň/jídelna; byt č.41; sport; oba suterény','Po potvrzení skutečného využití přiřadí zpracovatel prostory do zón a propojí je s obsluhujícími soustavami.','Model zatím používá podlažní bloky školy. Historický počet 650 žáků a 102 pracovníků není normový profil všech místností.',refs('caretaker-flat','sport-uses'),rooms)
new('opaque.mass','Typy stěn, stropů a střech školy a sportovního křídla','Zpracovatel doloží akumulační třídu nebo potřebné kapacity a povrchové vlastnosti pro zvolenou metodu.','Obecný ŽB skelet nepotvrzuje tepelnou kapacitu všech výplní, příček a střech. Přesná skrytá skladba není univerzální podmínkou, pokud existuje přípustná doložená alternativa.',refs('structure','facade-history'))
new('opaque.assignment','Obvodové plochy všech školních podlaží; sportovní křídlo po jeho doplnění','Rozdělit konstrukční typy a přiřadit je jednotlivým stěnám, střechám a podlahám; ověřit čisté výměry.','Známé či odhadnuté U se musí skutečně přiřadit odpovídajícím plochám. Jeden společný parametr nebo katalog bez přiřazení tuto kontrolu nenahrazuje.',refs('structure','retrofit-2020'),opaque)
new('openings.assignment','Každé okno a venkovní dveře školy; výplně sportovního křídla po doplnění','Každému celému otvoru přiřadit typ Uw/Ud, zasklení a odpovídající fasádu; porovnat počty s podklady.','Ve školním modelu existuje pracovní inventář otvorů; není potvrzeno jeho úplné pokrytí ani tepelné přiřazení. Sportovní nadzemní části zatím v modelu nejsou.',refs('glazing','plan-2'),openings)
new('bridges.method','Průvlaky u fasád tělocvičny; styky skeletu, výplní, oken, střech a suterénů','Specialista zvolí přípustnou souhrnnou nebo detailní metodu a určí potřebné parametry vazeb.','Popsaná kondenzace potvrzuje problémové místo, nikoli číselnou hodnotu tepelné vazby. Ani historické Uem není parametr tepelného mostu.',refs('thermal-bridge-observation','structure'))
new('boundaries.contacts','Školní a sportovní suterény, byt školníka a případné nevytápěné nebo sousední části','Správce a specialista vyznačí, co je vytápěné, co nevytápěné a které plochy sousedí se zeminou, venkem či jinou částí.','Podlažnost je známá; úplné tepelné hranice a provozní rozdělení všech suterénních prostor dokumenty neurčují.',refs('plan-0','plan-1','caretaker-flat'))
new('boundaries.ground','Vnější obvod 1.PP hlavní školy a 1.PP sportovního křídla / kotelny','Ověřit terén, průměrné zapuštění, plochy podlah, exponované obvody a délky či výšky stěn v zemině.','Půdorys suterénu je dodaný, ale sám neurčuje zapuštění a úplné podmínky zemního výpočtu. Nepožaduje se měření univerzální konstantní teploty zeminy.',refs('plan-0','plan-1'))
new('boundaries.method','Zemní kontakty obou objektů a styky s nevytápěnými prostory','Zpracovatel zvolí přípustnou metodu a doloží její půdní a okrajové parametry.','Normové a metodické vstupy doplní zpracovatel. Podrobné alternativní metody se nezadávají všechny současně.')
new('shading.obstacles','Všechna průčelí školy a sportu, střechy a solární kolektory','Doplnit fotografie všech stran a ověřit okolní stavby, vlastní přesahy a terén; převzít využitelné rozměry z map a půdorysů.','Veřejná fotografie pokrývá hlavní průčelí a část štítu. Nepotvrzuje zastínění ostatních fasád a kolektorů; nejsou doložené kompletní stínové překážky.',refs('public-facade'))
new('shading.devices','Okna učeben, kabinetů, sportu, kuchyně a bytu školníka','Potvrdit, kde jsou žaluzie, rolety nebo jiné clony, jejich typ, umístění a řízení; výslovně zaznamenat i absenci.','Dvojsklo a umístění čidel nedokládají typ ani řízení clon. Z jediného veřejného pohledu nelze potvrdit všechny výplně.',refs('glazing','public-facade'))
new('shading.method','Konkrétní osluněné výplně a solární kolektory','Zpracovatel přiřadí doložené stínění ke konkrétním otvorům a kolektorům pro zvolenou metodu.','Úkol pro navazující výpočet; nejde o požadavek, aby uživatel sám určoval normové činitele.')
new('climate.dataset','Lokalita gymnázia v Praze 4','Zpracovatel z nabídky doložených podkladů vybere správné normové klima a jeho vydání.','Adresa je známá. Chybí volba normového zadání, nikoli poloha budovy; provozní počasí se nepřevezme automaticky.',refs('building-address'))
new('profiles.normative','Školní učebny a kabinety; sport; kuchyň/jídelna; byt školníka; suterény','Po kontrole modelu přiřadit příslušné normové profily a jejich vydání jednotlivým zónám.','Historická obsazenost a názvy místností pomáhají určit využití, ale samy nejsou normovým profilem. Nyní se nepožaduje, aby uživatel vybíral číselné tabulky.',refs('occupancy-students','caretaker-flat','sport-uses'))
new('profiles.infiltration','Obálka vytápěných školních a sportovních prostorů po rekonstrukcích','Při prohlídce zaznamenat stav těsnění a větrací spáry; specialista zvolí doloženou nebo přípustně odhadnutou infiltraci.','Dodaný popis neuvádí průvzdušnost. Samotné dvojsklo neurčuje infiltraci a nová zkouška n50 není automaticky požadovaným podkladem.',refs('glazing','retrofit-2020'))
new('heating.performance',PLANT,'Po ověření skutečných kotlů doložit účinnosti, použitelné provozní podmínky, pohotovostní ztráty a pomocné příkony podle vybrané metody.','2 × 215 kW je zdrojový návrh, nikoli doložená účinnost dnešní soustavy. Podrobná data jiné metody se nevyžadují, pokud se použije přípustné jednodušší zadání.',refs('boiler-design','boiler-total'))
new('heating.distribution','Otopné okruhy školy, sportu, kuchyně a bytu školníka','Vyfotit otopná tělesa, regulátory a čerpadla; zjistit vedení a izolace rozvodů a přiřazení okruhů k provozům.','V dodaných půdorysech měřidel není úplné schéma otopných okruhů. Požadovaná podrobnost rozvodů se určí zvolenou přípustnou metodou.',refs('boiler-total','caretaker-flat'))
new('ventilation.coverage','Kuchyň se známou VZT; učebny, kabinety, sport, byt a suterény','Správce označí prostory větrané okny a všechny prostory obsluhované mechanickými jednotkami.','Mechanické větrání kuchyně je doložené. Rozmístění CO₂ čidel nepotvrzuje mechanické větrání ostatních místností.',refs('kitchen-ahu','legend'))
new('dhw.coverage','Společná kotelna, zásobníky a odběry školy, kuchyně, bytu a sportu','Doplnit skutečné schéma přípravy TV a označit zásobované provozy a odběrná místa.','Historický popis uvádí dva zásobníky a solární předehřev; úplné aktuální rozdělení odběrů a propojení soustav není doložené.',refs('tank-count','collector-area'))
new('dhw.demand','Kuchyň/jídelna, sportovní zázemí, školní hygienické zázemí a byt školníka','Zpracovatel podle potvrzeného využití stanoví normovou potřebu TV a použité časové a výpočtové podklady.','Historická celková spotřeba studené vody není normová potřeba TV. Podmínky vycházejí z konkrétních provozů.',refs('water-history','caretaker-flat','sport-uses'))
new('lighting.method','Učebny, kabinety, chodby, kuchyň, sport, byt a suterény','Zpracovatel vybere přípustnou metodu osvětlení a denního světla; podle ní doplní potřebné normové a optické údaje.','Odběr elektřiny z roku 2014/2015 ani historická energie osvětlení nenahrazují současné příkony a řízení.',refs('electricity-2014','old-services'))
new('renewables.presence','Solární ohřev TV, případná FVE a další výroba v celém areálu','Potvrdit současný solární ohřev, přítomnost či absenci FVE a případné další výroby a komu je energie přidělena.','Solární termika o ploše 8 m² je v historickém popisu; tento údaj nepotvrzuje absenci či existenci dnešní FVE ani jiné výroby.',refs('collector-area'))
new('alternatives.feasibility',AREAL+' · obálka, zdroje a technické možnosti','Zpracovatel pro potvrzený účel posoudí použitelnost alternativ a opatření a doplní potřebné technické a ekonomické podklady.','Oprava fasády plánovaná ve starém popisu už podle dalšího podkladu proběhla v roce 2020. Starý návrh není bez dalšího současným doporučeným opatřením.',refs('facade-history','retrofit-2020'))

# Every row has real spatial context, including conditional questions. No
# performance parameters are demanded until the corresponding presence is known.
for req,id in [('openings.daylight','glazing'),('cooling.parameters','cooling-presence'),('humidity.parameters','humidity-presence'),('renewables.pv','pv-presence'),('boundaries.neighbours','heated-boundaries')]:
    assert any(l['requirement_id']==req for l in facts[id]['requirement_links'])
assert {l['requirement_id'] for f in facts.values() for l in f['requirement_links']}==set(coverage.INDEX)

request=sd.Record(revision=doc.revision,facts=list(facts.values()))
validated=sd.record(doc,request)
assert validated.rooms==doc.rooms and validated.penb==doc.penb and validated.building==doc.building
(OUT/'requirements-upsert.json').write_text(json.dumps(request.model_dump(mode='json'),ensure_ascii=False,indent=2))
report=coverage.report(validated,validated.source_data['facts'],validated.source_data['pages'])
(OUT/'requirements-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print(json.dumps(dict(facts=len(facts),requirements=len(report['rows']),groups=len(report['groups']),counts=report['counts'],stage_counts=report['stage_counts']),ensure_ascii=False))
