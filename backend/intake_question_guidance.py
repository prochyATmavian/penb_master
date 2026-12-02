"""Display wording for the PENB questionnaire, separate from answer identity."""
import json
import re

from . import store


GATE_INSTRUCTIONS = {
    'mechanical': 'Podle projektu vzduchotechniky nebo u správce ověřte, zda má některá část budovy větrání pomocí ventilátorů, aby se v PENB zohlednila jejich spotřeba a teplo odvedené větráním.',
    'cooling': 'V projektu technických zařízení nebo u správce ověřte, zda některou část budovy chladí klimatizace či jiné chladicí zařízení, aby se v PENB započítala energie na chlazení.',
    'humidity': 'V projektu vzduchotechniky nebo u správce ověřte, zda některé zařízení zvlhčuje nebo odvlhčuje vzduch v budově, aby se do PENB započítala energie na úpravu vlhkosti.',
    'pv': 'Podle elektroprojektu nebo u správce ověřte, zda je k budově připojena fotovoltaika, aby šlo určit, kolik vyrobené elektřiny může budova využít.',
    'solar': 'V projektu ohřevu vody nebo u správce ověřte, zda vodu pro budovu ohřívají solární kolektory, aby se v PENB zohlednilo teplo dodané ze slunce.',
    'heating': 'Podle projektu vytápění nebo u správce ověřte, zda se vytápí alespoň jedna část budovy, aby se v PENB správně zahrnula energie na vytápění.',
    'dhw': 'Podle projektu rozvodů vody nebo u správce ověřte, zda se pro budovu připravuje teplá voda, aby se v PENB započítala energie na její ohřev.',
}

# The missing values and the part always come from the finding; these phrases
# supply a practical source and a purpose for audits saved before owner wording.
GUIDANCE = {
    'identity.address': ('v kolaudačních dokladech, stavebním povolení nebo v registru adres', 'se průkaz vztahoval ke správné budově'),
    'identity.scope': ('se zadavatelem podle aktuální verze výkresů', 'výpočet zahrnul správné části a stav budovy'),
    'purpose.assessment': ('se zadavatelem podle důvodu objednání průkazu', 'se budova posoudila podle odpovídajících požadavků'),
    'geometry.plans': ('v úplné sadě výkresů nebo u projektanta', 'šlo vytvořit model všech hodnocených prostor'),
    'geometry.levels': ('v řezech nebo zaměřením na místě', 'šlo v modelu správně určit výšky, plochy a objemy'),
    'geometry.openings': ('ve výpisu oken a dveří nebo zaměřením na místě', 'se správně určily plochy otvorů a tepelné ztráty'),
    'zones.use': ('podle označení místností v půdorysu a po ověření u správce', 'se prostory rozdělily podle využití a vytápění'),
    'opaque': ('ve výpisu skladeb, stavebním řezu nebo u projektanta', 'šlo spočítat, kolik tepla uniká konstrukcemi'),
    'openings': ('v technickém listu celé sestavy nebo u jejího dodavatele', 'šlo spočítat tepelné ztráty a teplo ze slunce'),
    'bridges': ('ve výkresech stavebních detailů nebo u projektanta', 'šlo započítat dodatečné tepelné ztráty v napojeních konstrukcí'),
    'boundaries': ('v půdorysu a řezu nebo obhlídkou na místě', 'šlo určit, kam z dané části budovy uniká teplo'),
    'shading.obstacles': ('v situaci stavby nebo obhlídkou a zaměřením na místě', 'šlo určit, kolik slunce dopadá na budovu'),
    'shading.devices': ('v projektu stínění, u správce nebo obhlídkou oken', 'se v PENB zohlednil vliv stínění na sluneční zisky'),
    'profiles': ('v projektu nebo obhlídkou oken, vrat a větracích otvorů', 'šlo odhadnout tepelné ztráty netěsnostmi'),
    'heating': ('v projektu vytápění, na štítku zařízení nebo u servisní firmy', 'se dala určit spotřeba energie na vytápění'),
    'cooling': ('v projektu chlazení, v technickém listu nebo u servisní firmy', 'se dala určit spotřeba energie na chlazení'),
    'ventilation': ('v projektu vzduchotechniky, v nastavení regulace nebo u servisní firmy', 'šlo určit spotřebu ventilátorů a tepelné ztráty větráním'),
    'humidity': ('v projektu vzduchotechniky nebo u servisní firmy', 'se dala určit spotřeba energie na úpravu vlhkosti'),
    'dhw': ('v projektu ohřevu vody, v technickém listu nebo u servisní firmy', 'šlo spočítat energii na přípravu teplé vody a ztráty soustavy'),
    'lighting': ('ve výpisu svítidel, v technických listech nebo u dodavatele', 'šlo spočítat spotřebu osvětlení'),
    'renewables': ('v projektu zapojení, v technických listech nebo u dodavatele', 'se do PENB započítala energie dodaná hodnocené budově'),
}
DEFAULT_SOURCES = {
    'documents': 'v technické dokumentaci nebo u projektanta',
    'site': 'při obhlídce budovy nebo u správce',
    'owner': 'u zadavatele nebo správce',
}


def prepared_guidance(project_id, signature):
    """Copy edited for a specific set of sources, without changing the audit."""
    if re.fullmatch(r'[a-zA-Z0-9_-]+', project_id) is None:
        return {}
    path = store.DATA / 'intake-question-guidance' / f'{project_id}.json'
    try:
        prepared = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(prepared, dict) or prepared.get('external_sha256') != signature:
        return {}
    return prepared


def question_references(prepared, question, evidence):
    links = []
    refs=prepared.get('references', {}).get(question['id']) or question.get('references', [])
    for index,ref in enumerate(refs):
        asset = evidence.get(ref['asset_id'])
        if asset and 1 <= ref['page'] <= (asset.get('pages') or 1):
            link={**ref,'filename':asset['filename']}
            if ref.get('kind')=='plan':
                link['selection_key']=f"{ref['asset_id']}:{ref['page']}:{index}"
            links.append(link)
    return links


def fallback_instruction(question, model_state):
    default = (DEFAULT_SOURCES.get(question['route'], DEFAULT_SOURCES['documents']),
               'měl zpracovatel potřebný podklad pro výpočet PENB')
    method, purpose = GUIDANCE.get(question['requirement_id'], GUIDANCE.get(question['group'], default))
    if model_state == 'proposed' and question['route'] == 'site':
        method = 'v aktuálním projektu nebo u jeho autora'
    part = ' '.join(question['part'].split()).rstrip('.?!')
    details = ', '.join(' '.join(item.split()).rstrip('.?!;') for item in question['missing'] if item.strip())
    return f'Pro část „{part}“ ověřte {method} tyto údaje – {details} – aby {purpose}.'
