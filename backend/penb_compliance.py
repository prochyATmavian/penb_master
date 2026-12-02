"""Versioned source/access register and honest release gates, not certification.

Catalogue status is metadata only. A title/preview/reference spreadsheet is not
the complete licensed Czech standard or proof of implementing national choices.
No user/API flag can mark an unimplemented module professionally approved.
"""
import copy
from datetime import date
from . import penb_standards_review,penb_constructions,penb_methodology

VERIFIED_ON = '2026-10-17'
SPONSORED_ACCESS = 'https://sponzorpristup.agentura-cas.cz/'


def _standard(code, edition, number, effective, purpose, corrections=(),checked_on=VERIFIED_ON):
    reviewed = penb_standards_review.review(number)
    paid = penb_standards_review.paid_document_observation(number)
    user_source = penb_standards_review.user_document_observation(number)
    sponsored_read = bool(reviewed and reviewed['access']=='authenticated_browser_read_only')
    return dict(code=code, edition=edition, catalogue_number=number,
        effective_from=effective, catalogue_url=f'https://csnonline.agentura-cas.cz/Detailnormy.aspx?k={number}',
        catalogue_checked_on=checked_on, catalogue_status='no_withdrawal_listed',
        full_text_reviewed=False, national_choices_verified=False,
        corrections=list(corrections), purpose=purpose, review=reviewed,
        review_schedule=penb_standards_review.review_schedule(number),
        access=dict(public_metadata=True, public_preview=True,
            sponsored_portal=SPONSORED_ACCESS,
            sponsored_availability_for_this_edition='authenticated_read_only_opened' if sponsored_read else 'not_checked',
            last_observed_on=reviewed['reviewed_on'] if reviewed else None,
            full_text_available_online=bool((reviewed and reviewed['full_text_available_online']) or (paid and paid['full_text_delivery_confirmed'])),
            paid_document_observation=paid,user_provided_document_observation=user_source,
            registration_required=True,
            selected_user_source_locally_available=bool(user_source and user_source['source_supplied']),
            full_text_locally_available=bool((paid and paid['licensed_local_pdf_present']) or
                (user_source and user_source['source_supplied'] and user_source.get('complete_document_supplied',True)))))


STANDARDS = [
    _standard('ČSN 73 0540-2', '2025', '520674', '2025-09-01',
        'Aktuální požadované U pro referenční budovu; nepřebírat tabulky vydání 2011.', []),
    _standard('ČSN 73 0540-4', '2005', '72542', '2005-07-01',
        'Aktuálně platná česká norma výpočtových metod pro průměrné Uem, na kterou odkazuje současná právní úprava; starší datum vydání neznamená použití historické roční metody PENB.',checked_on='2026-10-26'),
    _standard('ČSN 73 0331-1', '2020', '511032', '2020-11-01',
        'České typické užívání, systémy, geometrie a měsíční okrajové podmínky.'),
    _standard('ČSN EN ISO 52016-1', '2019 / ISO 2017', '508210', '2019-10-01',
        'Potřeby tepla/chladu a teploty, kontrola národních voleb a příkladů.',
        [dict(edition='Oprava 1 / 2023', catalogue_number='516447',
            url='https://seznamcsn.agentura-cas.cz/soubory/opravy/73/508210/Zmeny/516447.pdf',
            access='public_full_corrigendum', scope='Terminologická oprava; nenahrazuje celou normu.')]),
    _standard('ČSN EN ISO 52000-1', '2018 / ISO 2017', '506178', '2018-12-01',
        'Hranice energetického hodnocení, bilance a alokace; vybrané články českého textu přímo přečteny z dodaných fotografií spolu s celou terminologickou Opravou1:2023, bez tvrzení přijetí všech metod.',
        [dict(edition='Oprava 1 / 2023', catalogue_number='516448',
            url='https://seznamcsn.agentura-cas.cz/soubory/opravy/73/506178/Zmeny/516448.pdf',
            catalogue_url='https://csnonline.agentura-cas.cz/DetailZmeny.aspx?k=516448',
            issued_on='2023-01-01',effective_from='2023-02-01',catalogue_checked_on='2026-10-27',
            access='public_full_corrigendum',scope='Pět opravených terminologických hesel a náhrada spojení automatizace a regulace budovy; žádná změna rovnic.',
            supplied_source_observation=penb_standards_review.user_document_observation('516448'),
            full_corrigendum_read=True,changes_equations=False)],checked_on='2026-10-27'),
    _standard('ČSN EN ISO 13370', '2019 / ISO 2017', '508211', '2019-10-01',
        'Zemina, podlahy a suterény, periodická složka a vazba na hodinový výpočet.'),
    _standard('ČSN EN ISO 13789','2019 / ISO 2017','507363','2019-07-01',
        'Vazba zeminy a vstupních vlastností na ISO13370/52016, průměrné U a standardizovaná charakterizace; vybrané články přímo přečteny z uživatelských fotografií. Oddělit hodinový roční model od standardizovaného Hg a měsíční redukce; nejde o přijetí celé implementace ani zpětné přečtení chráněného PDF.',checked_on='2026-10-26'),
    _standard('ČSN EN ISO 6946', '2020 / ISO 2017', '510854', '2020-10-01',
        'Tepelný odpor vrstev, nehomogenity a korekce; samotná 1/suma(R) není celý rozsah.'),
    _standard('ČSN EN 15316-1', '2018 / EN 2017', '505869', '2018-11-01',
        'Obecná bilance soustav; příslušné další části se určují podle instalovaných systémů.'),
    _standard('ČSN EN 15316-4-1','2020 / EN 2017','509870','2020-06-01',
        'Kotle a spalovací zdroje; zapojena dílčí metoda zkušebních bodů s explicitními provozními údaji.',checked_on='2026-10-19'),
    _standard('ČSN EN 15316-4-2','2020 / EN 2017','509871','2020-06-01',
        'Dílčí elektrické TČ s nepřetržitou modulací a samostatná pracovní sezonní větev s doloženými faktory H/TV; podrobné cyklování není obecnou podmínkou všech PENB a celá česká aplikace není přijata.',checked_on='2026-10-22'),
    _standard('ČSN EN 15316-4-3','2019 / EN 2017','508725','2019-12-01',
        'Čistá výroba FVE, metody4/5/6 s ročním, měsíčním a hodinovým krokem; vybrané české články přímo přečteny z dodaných fotografií. Výroba je oddělená od alokace ISO52000, českého zápočtu exportu, elektrické akumulace, hybridů a tří metod solárních tepelných soustav.',checked_on='2026-10-27'),
    _standard('ČSN EN 15316-3','2018 / EN 2017','505871','2018-11-01',
        'Rozvody vytápění, chlazení a TV; vybrané články českého vydání přímo přečteny z dodaných fotografií, včetně provozní oblasti EEI a výkazu §7. Úplné české volby a přijetí všech podrobných soustav zůstávají samostatné.',checked_on='2026-10-27'),
    _standard('ČSN EN ISO 52010-1','2022 / ISO 2017','515061','2022-07-01',
        'Převod klimatu; platná metadata nenahrazují úplné autorizované přílohy a české volby.',checked_on='2026-10-19'),
    _standard('ČSN EN 16798-5-1','2020 / EN 2017','511613','2021-01-01',
        'Přívodní teplota, zpětné získávání tepla a ventilátory; vybrané články přímo přečteny v dodaném českém fotoPDF. Návrhová vyvážená suchá komponenta, zkušební hranice jednotky a teplo ventilátorů jsou odlišené; celé klimatizační systémy a česká referenční vazba tím nejsou přijaty.',checked_on='2026-10-27'),
    _standard('ČSN EN 16798-7','2021 / EN 2017','513771','2022-01-01',
        'Tlakové proudění a infiltrace, hustota a hmotnostní bilance; dílčí metoda nezastupuje všechny větrací systémy.',checked_on='2026-10-21'),
    _standard('ČSN EN 15193-1+A1','2021 / EN 2017+A1:2021','513061','2021-12-01',
        'Hodinové osvětlení, příkon, údržba, obsazenost a pohotovost; úplná geometrie denního světla a česká reference zůstávají samostatné.',checked_on='2026-10-21'),
]

# Selected methods from the six newly supplied photographic sources. Delivery,
# page completeness and source interpretation remain distinct from acceptance.
STANDARDS.extend([
    _standard('ČSN EN 15316-2', '2018 / EN 2017', '505870', '2018-11-01',
        'Sdílení tepla a regulace: oddělená periodická metoda a skutečný párový M2 přepočet ekvivalentní teploty pro vybranou jednu venkovní zónu; bez změny přijatých souhrnných účinností.', checked_on='2026-10-29'),
    _standard('ČSN 73 0540-3', '2005', '72612', '2005-12-01',
        'Vybrané návrhové materiálové vlastnosti, vlhkostní přepočty a zimní návrhová teplota; konkrétní použitelnost řádku vyžaduje zdrojové podmínky a není automatickým klimatickým rokem.', checked_on='2026-10-29'),
    _standard('ČSN EN 15316-4-8', '2019 / EN 2017', '507306', '2019-06-01',
        'Vybrané lokální zdroje, odvození ztrát a ON/OFF; dodané strany23/31 jsou zapracované, modulační rovnice61/69 vyžadují výslovnou interpretaci a nenahrazují přejímku celé soustavy.', checked_on='2026-10-29'),
    _standard('ČSN P CEN/TR 15316-6-9', '2018 / CEN/TR 2017', '505310', '2018-11-01',
        'Doprovodná informativní technická zpráva; dodaná přílohaB str31–35 vysvětluje bilanci paliva, využité pomocné elektřiny a oddělených ztrát při modulaci. Neobsahuje normativní ustanovení a nenahrazuje přijetí celé EN15316-4-8 ani české reference.', checked_on='2026-10-29'),
    _standard('ČSN EN 15459-1', '2018 / EN 2017', '504684', '2018-05-01',
        'Diskontované roční globální náklady a vymezené ekonomické porovnání; zbytková hodnota je doložený vstup nebo výslovná textová interpretace a nenahrazuje prostou návratnost vyhlášky§7.', checked_on='2026-10-29'),
    _standard('ČSN EN ISO 13786', '2018 / ISO 2017 corrected2018-03', '503688', '2018-04-01',
        'Periodické dynamické vlastnosti rovinné vrstevnaté konstrukce a vybraná účinná tloušťka; fyzická kapacita, periodická kapacita a vzduch/vybavení ISO52016 zůstávají odlišené.', checked_on='2026-10-29'),
    _standard('ČSN EN 16798-15', '2022 / EN 2017', '514567', '2022-05-01',
        'Cyklická a vybraná hodinová stavová akumulace chladu, výrobkové údaje, podepsané porty a pomocná elektřina; strana15 doplněna, předepsané řízení a výkonové meze mají samostatnou implementaci. Sporné PCM rovnice dosud nejsou normově přijaty.', checked_on='2026-10-29'),
])


GATES = [
    dict(id='norms', status='partial', label='Plná znění a české národní volby',
        action='Podle registru již přečtených článků ověřit zbývající konkrétní národní volby a použité metody; nedostupné nové hledání nevyžaduje opakovanou registraci a samotný počet otevřených norem nepotvrzuje úplnou shodu.'),
    dict(id='thermal', status='partial', label='Tepelná bilance',
        action='Pro pevné zpožděné hranice D.2 je samostatný režim annex_d_previous_surface; annex_d_iterated nadále řeší současnou soustavu. Dokončit české volby, nezávislou přejímku šesti hodinových zkoušek a zbývající případy zeminy a hranic; zónové výpočetní kopie nepokládat za jedinou fyzickou celkovou akumulaci.'),
    dict(id='national', status='partial', label='Česká referenční budova a typické profily',
        action='Základní vnější U byla porovnána s tabulkou 1a vydání 2025; zbývá ověřit přiřazení všech ploch, vnitřních konstrukcí a nevytápěné půdy, české profily a systémy.'),
    dict(id='systems', status='partial', label='Technické systémy, FVE a pomocné energie',
        action='Rozvody, skutečná příkonová křivka nebo explicitní EEI, vychladnutí a nepřetržitý doprovodný ohřev TV již vstupují do roční bilance; zbývají české referenční parametry, ostatní potřebné technologie, výroba, akumulace a jejich nezávislé ověření.'),
    dict(id='references', status='incomplete', label='Nezávislé validační zkoušky',
        action='Oddělit přepis vstupů, nezávislé ověření rovnic, výkazy šesti aktuálních zkoušek a srovnání výrobců; původní tabulkové odchylky zachovat a vyšetřit, protože nemají předepsanou číselnou toleranci a úspěšná regrese je sama neřeší.'),
    dict(id='document', status='partial', label='Úplný protokol a grafické znázornění',
        action='Pracovní A–K a PDF již existují; pro konkrétní zadání doplnit chybějící data sekcí a nezávisle přijmout použitý výpočet, protože úplnost dokumentu a ověření metod jsou dvě odlišné podmínky a podpis K zůstává prázdný.'),
    dict(id='registration', status='external', label='Odborné převzetí a vydání',
        blocks_unsigned_software_output=False,
        action='Oprávněný specialista ověří vstupy, výpočet a opatření, zajistí příslušnou evidenci a podpis. Aktuální elektronické rozhraní ENEX se musí ověřit, nevymýšlí se.'),
]


def output_target():
    """User-selected delivery scope; empty fields are never a forged signature."""
    return dict(kind='complete_unsigned_penb_for_specialist_review',
        available=False, requires_specialist_for_software_completion=False,
        signature_block=dict(specialist_name='', authorization_number='',
            preparation_date='', signature='', autofill=False),
        meaning='Cílem nástroje je úplný nepodepsaný PENB s prázdnými údaji a místem pro podpis specialisty; dostupnost specialisty neblokuje dokončení softwaru, odborné převzetí a právní vydání následují samostatně.')


def register():
    today = date.today().isoformat()
    return dict(version='cz-penb-compliance-2026-10-29-six-user-sources', source_review_date='2026-10-29',
        assessed_on=today, complete_standards_register=False,
        validation_policy=dict(default='current_editions_only',catalogue_reviewed_on='2026-10-19',
            historical_drafts_counted=False,public_project_not_automatic_etalon=True,
            normative_acceptance_separate_from_component_reproduction=True),
        complete_czech_penb=False, can_generate_unsigned_penb=False, can_issue=False,
        output_target=output_target(),
        legislation=dict(decree='264/2020 Sb. ve znění 222/2024 Sb.',
            effective_version_from='2024-09-01', official_url='https://e-sbirka.gov.cz/sb/2020/264',
            readable_consolidation='https://www.zakonyprolidi.cz/cs/2020-264',
            source_review_date='2026-10-19',future_changes_require_review=True,
            act=dict(number='406/2000 Sb.',official_url='https://e-sbirka.gov.cz/sb/2000/406?zalozka=text',
                current_version_from='2026-08-01',amendment='223/2025 Sb.',reviewed_locator='§7a(4),(6),(9)')),
        standards=copy.deepcopy(STANDARDS), standards_access_review=penb_standards_review.summary(),
        completion_cooperation=[
            dict(id='missing_method_access',scope='method_verification',
                status='active_method_review_required',development_blocking=False,method_approval=False,
                requested='Aktivně ověřit zbývající potřebné články a české národní volby z již dodaných norem; součinnost žádat až u konkrétní prokázané mezery v dostupném znění.',
                reason='Vývoj ani metodická kontrola nejsou odložené; přítomnost souboru neznamená ověření jeho celého rozsahu a každá použitá metoda potřebuje vlastní doložení.'),
            dict(id='enex_contract',scope='electronic_export_verification',
                status='active_export_implementation',development_blocking=False,
                requested='Aktuální oficiální specifikace importu ENEX a povolená validační cesta, případně spolupráce specialisty, který může poskytnout anonymizovaný vzorek a provést zkušební import.',
                reason='Místní export a mapování jmenovitých údajů jsou implementované v pozorovaném formátu; úplnost, XSD a oficiální číselníky zůstávají aktivní kontrolou, nikoli schválenou kompatibilitou.'),
            dict(id='enex_submission',scope='electronic_submission',status='TODO_deferred_by_user',
                development_blocking=False,requested='Skutečné odeslání do portálu až po zpřístupnění oprávněného účtu.',
                reason='Přístup k ENEX nemáme; pouze tato finální integrační akce je podle zadání odložena.'),
            dict(id='independent_complete_buildings',scope='independent_acceptance',
                requested='Srovnatelné úplné zadání a výsledky několika budov ze současného nezávislého programu, ideálně nativní vstup, protokol a související export bez osobních údajů.',
                reason='Veřejné dílčí příklady a opakování vlastního enginu dosud nenahrazují přejímku současného celého českého výpočtu.')],
        methodology=penb_methodology.register(),
        component_implementations=dict(opaque_assembly=dict(**penb_constructions.schema(),
            independent_validation='TGD L Dwellings 2022 A1/A3: osm původních kontrol a čtyři kontroly průchozích kotev; publikované korigované U nerezové varianty má viditelnou neshodu zaokrouhlení, úplná česká shoda tím není ověřená.')),
        release_gates=copy.deepcopy(GATES[:-1]),
        legal_issuance=copy.deepcopy(GATES[-1]),
        other_applicable_families_requiring_selection=[
            'Nepřečtené či neimplementované části ČSN 73 0540-3, EN ISO 13786, 10211 / 14683 a již zařazených ČSN 73 0540-4 a EN ISO 13789 podle konkrétního použití; vybrané nové články 730540-3/13786 mají samostatný zdrojový kontrakt',
            'EN ISO 10077, 12631 / EN 410 podle druhu výplní',
            'EN ISO 52010-1, EN 16798-1/-7 a příslušné systémové části',
            'Příslušné EN 15316 pro sdílení, distribuci, zásobníky, zdroje a OZE',
            'EN 15193-1, EN ISO 52022 podle rozsahu osvětlení a stínění'],
        access_guidance=dict(portal=SPONSORED_ACCESS,
            official_explanation='https://mpo.gov.cz/cz/rozcestnik/pro-media/tiskove-zpravy/i-podnikatele-maji-zdarma-pristup-k-technickym-normam--260761/',
            constraints='Osobní registrace a přístup z ČR; konkrétní otevřená vydání a data čtení uvádí standards_access_review. Podmínky III/3–5 dovolují čtení a zakazují odstraňování ochran i rozmnožování a šíření bez souhlasu. Chráněné texty se neukládají do pluginu ani reprodukčních balíčků.'),
        meaning='Evidence skutečného stavu implementace a zdrojů; nejde o osvědčení softwaru ani právně vydaný PENB.')
