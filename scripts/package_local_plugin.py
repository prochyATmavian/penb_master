"""Assemble the private local plugin without house files, accounts or installation."""
import hashlib,importlib.metadata,json,shutil,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
PLUGIN=ROOT/'integrations/plugins/rebuild-assistant'
VERSION='0.8.218'


def package():
    PLUGIN.mkdir(parents=True,exist_ok=True)
    def write(path,body):
        p=PLUGIN/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(body,ensure_ascii=False,indent=2)+'\n')
    previous=json.loads((PLUGIN/'plugin.json').read_text())
    interface=previous['extensions']['com.openai']['interface']
    # Retain existing identity, presentation and the type/order/value of prompts.
    interface['longDescription']=('Lokální modelace budovy z dokumentace, IFC, RoomPlan, fotografií a veřejných dat. '
        'Společný proces vede od cíle a pokrytí podkladů přes model, rozpory a připravenost výpočtu k ověřenému předání. '
        'Technické návody se čtou podle aktuální větve; zdroje, odhady a chybějící údaje zůstávají dohledatelné. '
        'Přepis výkresů řídí LLM pomocí funkcí a tří nezávislých subagentů; rozpory porovnává až do doloženého konsenzu. '
        'EnergyPlus slouží provozním simulacím; samostatná pracovní normová větev odděluje doložené vstupy od nezávislé přejímky. '
        'Pracovní export ENEX vychází z pozorované struktury Energie; ověření formátu zůstává aktivním úkolem a skutečné odeslání do ENEX je odložené TODO. '
        'Nepodepsaný PENB je připravený k odbornému převzetí pouze při přejímce skutečně použitých metod a částí A–J tohoto zadání; jinak zůstává pracovním návrhem. '
        'Univerzální pokrytí všech budov ani elektronický import ENEX nejsou deklarované.')
    manifest={k:v for k,v in previous.items() if k not in ('$schema','extensions')}
    manifest.update(version=VERSION,description='Lokální rekonstrukce budovy z dokumentace, fotografií nebo scanu s evidencí odhadů a nejasností.')
    write('plugin.json',{'$schema':'https://agent-plugins.org/schemas/1.0.0/plugin.schema.json',**manifest,'extensions':{'com.openai':{'interface':interface}}})
    write('.codex-plugin/plugin.json',{**manifest,'interface':interface,'skills':'./skills/','mcpServers':'./.mcp.json'})
    write('mcp.json',{'$schema':'https://agent-plugins.org/schemas/1.0.0/mcp.schema.json','mcpServers':{'rebuild-assistant':dict(type='stdio',command='python3',args=['${PLUGIN_ROOT}/scripts/launch_mcp.py'],cwd='${PLUGIN_ROOT}')}})
    write('.mcp.json',{'mcpServers':{'rebuild-assistant':dict(command='python3',args=['./scripts/launch_mcp.py'],cwd='.',env_vars=['REBUILD_WORKSPACE','REBUILD_PYTHON','REBUILD_API'],tool_timeout_sec=120)}})
    cfg=json.loads((PLUGIN/'runtime.json').read_text()) if (PLUGIN/'runtime.json').exists() else {}
    for key,value in dict(workspace=str(ROOT),api='http://127.0.0.1:8765',auto_start_api=True).items():cfg.setdefault(key,value)
    write('runtime.json',cfg)
    write('skills/reconstruct-building/references/building-facts.json',dict(floors_share_outline=None,stair_shape='unknown',roof_shape='unknown',party_wall=None,party_side_from_front='unknown',latitude=None,longitude=None,address=None,photo_roles={},notes=[]))
    server=PLUGIN/'server/mcp_server.py';server.parent.mkdir(exist_ok=True);shutil.copy2(ROOT/'integrations/mcp_server.py',server)
    shutil.copy2(ROOT/'integrations/intake_panel.py',PLUGIN/'server/intake_panel.py')
    shutil.copytree(ROOT/'integrations/ui',PLUGIN/'server/ui',dirs_exist_ok=True)
    operations=PLUGIN/'skills/rebuild-local';operations.mkdir(parents=True,exist_ok=True)
    # Skills are routers with conditional references, not single-file payloads.
    # Copy the whole canonical skill so later agent contributions survive builds.
    shutil.copytree(ROOT/'integrations/skills/rebuild-local',operations,
        dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    (PLUGIN/'requirements.txt').write_text(''.join(f'{n}=={importlib.metadata.version(n)}\n' for n in ['mcp','httpx']))
    (PLUGIN/'README.txt').write_text('RE:BUILD Asistent – soukromý lokální plugin '+VERSION+'''

Balíček obsahuje dvě dovednosti a skutečný MCP bridge; originály domu, fotografie,
databáze ani přístupové klíče nejsou součástí. Nejde o veřejné publikování ani
cloudovou službu. Web/aplikace zůstává v existujícím lokálním workspace.

runtime.json je přednastavený pro tento počítač. Při přesunu nastavte workspace
nebo REBUILD_WORKSPACE; používá se jeho .venv/bin/python. REBUILD_API povoluje
jen místní API. Launcher zkontroluje identitu API a může spustit pouze známý
lokální backend na loopback rozhraní; logy jsou v workspace/data/logs.

Kontrola bez instalace:
  python3 scripts/launch_mcp.py --check

Nainstalování v Codexu se provádí přes přiložený zdrojový marketplace ve workspace,
ne samotným nahrazením osobního skillu. Příkazy jsou v integrations/README.md.
Příprava tohoto balíčku sama nic neregistruje do vašeho účtu ani do Codexu.
Po instalaci zkontrolujte objevení nástrojů; nové nástroje mohou vyžadovat nové
připojení/chat. Nekopírujte plugin do cache a nevytvářejte opakovaně duplicity.

Proces: oba SKILL.md jsou rozcestníky do společného šestikrokového postupu
skills/rebuild-local/references/process-core.md a tematických referencí.
Příspěvky dalších agentů: references/contributing-process.md ve stejném skillu.
LLM přepis půdorysů, řezů a pohledů povinně používá tři nezávislé první
přepisy stejného rozsahu a potom porovnání se zdrojem až do konsenzu:
skills/reconstruct-building/references/llm-drawing-consensus.md.
Geometrická diagnostika: scripts/compare_drawing_proposals.py; sama
nepotvrzuje správnost zdroje ani nedělá automatické schválení modelu.
Celý půdorys vyžaduje celý obvod. --require-perimeter --source-inventory
kontroluje všechny zdrojové hrany a kandidáty, aby shodné opomenutí třemi
agenty nebylo vydané za úplnost.
Měření kvality zůstává ve workspace evaluations/plugin-process/; hodnoticí
klíče, záznamy experimentů a podklady budov nejsou součástí pluginu.

Zadání příště: Přiložte dostupné půdorysy/PENB/řezy a fotografie, nebo IFC či
společný RoomPlan JSON, a napište: „Z těchto podkladů vytvoř v RE:BUILD model
budovy, označ odhady a chybějící informace a připrav IFC i reprodukční balíček.“
Scan není podmínkou. prepare_building_intake má nepovinný model_path. Codex
prohlédne skutečné stránky, zkalibruje výkresy a použije dokumentový recept.
Bez metrické kotvy uloží podklady a přehled, ale nevymyslí měřítko budovy.

Přehled rozlišuje doložené/odhad/chybí/rozpor/netýká se a odkazuje na soubor,
stranu a část modelu. Změna geometrie nebo zdrojů posouzení zneplatní. UI a JSON
export ukazují totéž; aktuální replay ZIP obsahuje reconstruction-report.json.
Plugin neobsahuje autonomní vision službu. Přesné skryté části a fyzikální
vlastnosti z neúplných podkladů nevymýšlí. IFC cesta zatím přebírá zvolené podlaží.
Neschvaluje ani nesimuluje model bez příslušného výslovného zadání.

Veřejné podklady: get_public_building_schema, inspect_public_building_data,
fit_public_roof, preview_public_building, apply_public_building poskytují
obecnou cestu z metrického polygonu a uložených rastrů ČÚZK. Agent nadále
vyhledává, ověřuje identitu a skutečně prohlíží snímky; nástroje neobsahují
skrytý crawler ani autonomní vision model. Nestabilní nebo nedostatečný fit
je odmítnutý, výška podlahy a symetrizace střechy zůstávají předpoklady.

get_source_coverage a record_source_coverage evidují původ/URL/licenci každého
originálu, datum pořízení oddělené od stažení a úplnost pohledů na všechny
fasády. Skryté/zakryté strany mají neznámá okna; nula vložených výplní není
důkaz jejich absence. Uživatelem hlášené další otvory patří do known_gaps.
Postup: skills/reconstruct-building/references/public-sources-workflow.md.
Barevnost a vizuální detaily mají vlastní zdroje; nevytvářejí tepelné hranice.

Povinně při každé modelaci, včetně IFC a RoomPlan: agent zkontroluje skutečné
fotografické pokrytí všech fasád. Pokud fotografie nejsou dodané nebo některou
stranu nepokrývají, sám je zkusí dohledat na internetu. Každý použitý snímek
ověří podle polohy a viditelných znaků správné budovy. Uloží dotazy, datum,
výsledek, zdroj a vazbu na části modelu. Nedohledané pohledy zůstávají neznámé;
povinný pokus není záruka veřejné dostupnosti všech snímků. Úplné fotografie
další hledání nevyžadují; výslovný zákaz internetu zůstává uvedeným omezením.
''')
    with (PLUGIN/'README.txt').open('a') as f:
        f.write('\nPENB - trvalé dotazy a přijetí vstupů: get_penb_questions → record_penb_question_events; unknown se zachová a neopakuje bez nového kontextu, ale nevyplní chybějící výpočetní hodnotu. Po doloženém přenosu přes record_penb_inputs použij preview_penb_input_review → accept_penb_input_review s přesným seznamem operandů. Přijetí vstupů nezpřístupňuje normově neověřené metody ani vydání PENB. Samostatná reference pro klasifikaci a zákonné požadavky má vlastní hodinový přepočet; účel změny a hranice rozšíření se zadávají doloženými plochami.\n')
        f.write('\nÚplný standardní výpočet: preview_energy_export → prepare_energy_export → export_energy_model → run_energy_export_check(scope=full, period=annual) → get_job. Průběh a nativní profiler poskytuje get_energy_job_diagnostics, zrušení cancel_energy_job. Pomalý aktivní solver není ukončen po 300 s. Fyzikálně totožný dokončený roční výsledek lze ověřeně znovu použít přes reuse_energy_export_result; originální revize a vstupní otisky zůstávají zachované.\n')
        f.write('\nPENB: nejprve načti aktuální get_penb_working_schema, get_penb_workflow a get_penb_questions. Pracovní roční průchod propojuje geometrii, hodinovou bilanci, soustavy, samostatnou klasifikační i požadavkovou referenci, nepodepsaný PDF návrh a reprodukční archiv; nepoužívá EnergyPlus. calculate_penb_heat_pump_seasonal ověřuje doložené samostatné faktory H/TV, které stejná komponenta používá v celém projektu. Podíly konvekce osvětlení mají samostatné doložené vstupy skutečné a referenční budovy. get_penb_normative_capabilities/get_penb_compliance_register a run_penb_reference_tests oddělují implementaci od přejímky. Celý český PENB dosud není normově validovaný; úspěšný pracovní průchod ani dílčí shoda s výrobcem toto omezení nemění. ENEX má lokální návrh XML; ověření XSD a číselníků zůstává aktivním úkolem a pouze skutečné odeslání do ENEX je odložené TODO. preview_penb_package/prepare_penb_package mohou předat podklady specialistovi a upload_penb_artifact → record_penb_calculation evidují skutečný externí výpočet. Aktuální výpočetní postup: skills/rebuild-local/references/manuals/penb.md; příjem podkladů: skills/reconstruct-building/references/penb-workflow.md. Odborné převzetí a vydání zajišťuje oprávněný specialista.\n')
    market=ROOT/'integrations/.agents/plugins/marketplace.json';market.parent.mkdir(parents=True,exist_ok=True)
    catalog=json.loads(market.read_text()) if market.exists() else dict(name='rebuild-local-dev',interface={'displayName':'RE:BUILD local'},plugins=[])
    if not any(p['name']=='rebuild-assistant' for p in catalog['plugins']):
        catalog['plugins'].append(dict(name='rebuild-assistant',source={'source':'local','path':'./plugins/rebuild-assistant'},policy={'installation':'AVAILABLE','authentication':'ON_INSTALL'},category='Engineering'))
    market.write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+'\n')
    files={}
    for p in sorted(PLUGIN.rglob('*')):
        if p.is_symlink():raise ValueError('Plugin nesmí obsahovat symlink: '+str(p))
        if not p.is_file() or '__pycache__' in p.parts or p.suffix=='.pyc' or p.name=='package-manifest.json':continue
        files[p.relative_to(PLUGIN).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    write('package-manifest.json',dict(name=manifest['name'],version=manifest['version'],files=files,source_mcp_sha256=files['server/mcp_server.py'],house_data_included=False))
    archive=ROOT/f'artifacts/rebuild-assistant-{VERSION}.zip';archive.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for name in [*files,'package-manifest.json']:z.write(PLUGIN/name,name)
    return dict(archive=str(archive),source=str(PLUGIN),files=len(files)+1,bytes=archive.stat().st_size)


if __name__=='__main__':print(json.dumps(package(),ensure_ascii=False,indent=2))
