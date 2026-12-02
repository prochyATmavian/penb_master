"""Concrete next actions for each open verification gap, not an approval flag.

Authored resolution plan; no standard text, credentials or building data.
"""
from copy import deepcopy

ISSUES = {'norms': {'proposed_resolution': 'Pro každý použitý postup sestavit vazbu mezi konkrétním vydáním normy, '
                                  'článkem, českou volbou, implementací a nezávislým testem a doplnit '
                                  'kontrolu chybějících pravidel z úplných textů.',
           'acceptance_criteria': 'Každé použité pravidlo má doložený zdroj a přijatý kontrolní výpočet a '
                                  'neověřená povinná volba zabrání vydání výsledku jako ověřeného PENB.',
           'dependency': 'Vybrané mezinárodní rovnice jsou dostupné v zahraničních převzetích a samostatně zbývá ověření dosud nepřečtených českých poznámek a příslušných národních voleb.'},
 'reference_u': {'proposed_resolution': 'Dokončit zbývající zvláštní typy a nezávislé ověření přiřazení celé '
                                        'budovy pomocí nového výběru referenčních hodnot podle skutečných '
                                        'hranic.',
                 'acceptance_criteria': 'Každá větev výběru souhlasí s doloženou tabulkou a samostatně '
                                        'ověřeným příkladem a neznámý typ hranice se nenahradí univerzální '
                                        'hodnotou.',
                 'dependency': 'Základem jsou ověřené české tabulky a pravidla jejich použití.'},
 'thermal': {'proposed_resolution': 'Nezávisle ověřit novou iteraci sousedních povrchů, potvrdit českou volbu postupu a uzavřít zdrojové rozpory šesti zkoušek bez úprav původních cílů.',
             'acceptance_criteria': 'Vícezónové případy uzavírají bilanci a souhlasí s nezávislou referencí, '
                                    'přičemž rozporné původní cíle zůstávají viditelné až do doloženého '
                                    'vyřešení jejich platnosti.',
             'dependency': 'Rozpory zveřejněných vzorů vyžadují ověření opravy nebo odborné vyjasnění, '
                           'nikoli přeladění tolerancí.'},
 'lighting': {'proposed_resolution': 'Ověřit profilovou absenci, geometrický výpočet denního světla a stavy clon podle aktuálních EN15193-1+A1 a ISO10916 a uzavřít české referenční parametry bez přizpůsobení poslední nativní hodině.',
              'acceptance_criteria': 'Samostatné kontrolní případy a úplná roční řada souhlasí s doloženým příkonem, denním světlem, obsazeností i pohotovostí a světelná účinnost nemění spotřebovanou elektřinu.',
              'dependency': 'Vybrané rovnice současné EN15193-1+A1 a českého A.5 byly přečtené, úplná světelná geometrie a nezávislé české přijetí ještě nejsou uzavřené.'},
 'capacity': {'proposed_resolution': 'Po odstranění automatického škálování a doplnění tříd B.13/B.14 ověřit český převod účinné referenční kapacity C_R na hodinové uzly, přičemž fyzická kapacita stěn není účinnou kapacitou zóny.',
              'acceptance_criteria': 'Účinná referenční kapacita i rozdělení do uzlů souhlasí s nezávislým ručním výpočtem a '
                                     'dynamické zkoušky lehkých a těžkých konstrukcí projdou bez '
                                     'přizpůsobování publikovaným chybám.',
              'dependency': 'Nejprve je nutné potvrdit české zadání kapacity a příslušnou metodu uzlového '
                            'rozdělení.'},
 'systems': {'proposed_resolution': 'Vedle nové geometrie potrubí a rozvodu TV podle finálních mezinárodních rovnic ověřit konkrétní české poznámky, dokončit ostatní podporované technologie a nezávisle ověřit celé soustavy i jejich českou referenci.',
             'acceptance_criteria': 'Nezávislé případy ověří částečný výkon, vypnutí, pohotovost a souběh '
                                    'služeb bez dvojího započtení energie a nepodporovaná sestava se '
                                    'odmítne.',
             'dependency': 'Mezinárodní články rozvodů již byly přečteny a samostatně zbývají konkrétní české poznámky a nezávislé referenční případy každé podporované technologie.'},
 'document': {'proposed_resolution': 'Přiřadit každé povinné položce aktuálního závazného vzoru konkrétní '
                                     'ověřený výsledek nebo doložený údaj a doplnit režimové bilance, '
                                     'požadavky a doporučení do protokolu i grafické části.',
              'acceptance_criteria': 'Kontrola povinných polí, součtů a všech stran odpovídá ověřenému '
                                     'aktuálnímu vzoru a údaje specialisty i podpis zůstávají připravené k '
                                     'jeho doplnění.',
              'dependency': 'Dokončení výstupu závisí na ověřených výpočtech a následné odborné kontrole '
                            'specialistou.'},
 'enex': {'proposed_resolution': 'Dokončit a ověřit místní XML, soustavy, jmenovité údaje, oficiální XSD a číselníky; TODO ponechat pouze pro skutečné odeslání do portálu ENEX bez dostupného přístupu.',
          'acceptance_criteria': 'Po získání oficiálního aktuálního XSD a číselníků ověřit strukturu i význam zkušebních dat a autorizovaným importem zkontrolovat zachování hodnot protokolu. Do provedení těchto kontrol netvrdit validaci, import ani možnost podání; přijetí importu samo nepotvrzuje správnost výpočtu.',
          'dependency': 'Oficiální rozhraní, XSD/číselníky a oprávněná validační nebo importní cesta ENEX; jde o integrační přístup a ověření, nikoli další stavební podklady této budovy.'},
 'alternatives': {'proposed_resolution': 'Doplnit obecné posouzení relevantních alternativ s doložením '
                                         'technické proveditelnosti, investic, provozních nákladů a '
                                         'životnosti a společná opatření přepočítávat jako celek.',
                  'acceptance_criteria': 'Kontrolní případy ověří ekonomickou aritmetiku i vzájemné vlivy '
                                         'opatření a každá vyloučená alternativa má doložený důvod.',
                  'dependency': 'Konkrétní ceny a provozní omezení se získají z podkladů budovy nebo cíleným '
                                'dotazem.'},
 'ground': {'proposed_resolution': 'Doplnit příslušné větve ISO 13370 pro vnitřní roční amplitudu, '
                                   'nehomogenní desky, suterény a okrajovou izolaci a zapojit je do skutečné '
                                   'i referenční budovy se společným fyzickým obvodem.',
            'acceptance_criteria': 'Nezávislé měsíční a roční případy ověří jednotlivé větve i součet toků '
                                   'místností bez násobení obvodu domu a každá větev má potvrzené české '
                                   'volby.',
            'dependency': 'Rozsah pro budovu určuje její doložená geometrie a konstrukce styku se zeminou.'},
 'uem': {'proposed_resolution': 'Sjednotit vymezení obálky, nevytápěných prostorů, styku se zeminou a '
                                'tepelných mostů ve skutečné i referenční budově a ověřit české redukční '
                                'faktory a způsob průměrování.',
         'acceptance_criteria': 'Ruční kontrolní příklady s půdou, garáží, vytápěným sousedem a zeminou '
                                'dávají shodné Uem a žádná vnitřní konstrukce se nezapočítá dvakrát.',
         'dependency': 'Výpočet navazuje na ověřené referenční hodnoty, zeminu a pravidla hranic zón.'},
 'reference_shading': {'proposed_resolution': 'Nezávisle ověřit přiřazení orientací a celkovou solární '
                                              'optiku nově zapojeného ručního řízení a potvrdit příslušné '
                                              'české volby.',
                       'acceptance_criteria': 'Nezávislé případy se stíněním i bez něj souhlasí s ověřenými '
                                              'pravidly a změna skutečných žaluzií skrytě nezmění předpis '
                                              'referenčního řízení.',
                       'dependency': 'Je nutné ověřit české referenční nastavení a jeho vazby na použité '
                                     'výpočetní metody.'},
 'solar': {'proposed_resolution': 'Po ověření mezinárodních rovnic včetně BR/DNI a nízkého slunce potvrdit české volby, propojit zdrojově doložené obzory s jednotlivými plochami budovy a nezávisle ověřit celý roční klimatický řetězec.',
           'acceptance_criteria': 'Projdou nezávislé hodinové příklady pro více orientací a sklonů včetně '
                                  'noci a nízkého slunce, kontrola vodorovné bilance a porovnání dopadu na '
                                  'roční výsledek.',
           'dependency': 'Samostatná shoda komponentu EPB nestačí bez ověření převodu českých dat a '
                         'propojení s hlavním výpočtem.'},
 'humidity': {'proposed_resolution': 'Pro doloženou instalaci vlhčení a odvlhčování doplnit a nezávisle '
                                     'ověřit příslušné latentní a systémové metody a navázat je na bilanci '
                                     'budovy.',
              'acceptance_criteria': 'Soustava projde referenčními i mezními případy a všechny toky energie '
                                     'se započítají právě jednou.',
              'dependency': 'Příslušné úplné metody a referenční příklady; jejich implementace je úkol '
                            'vývoje.'},
 'pv': {'proposed_resolution': 'Pro doloženou instalaci FVE doplnit a nezávisle ověřit normovou výrobu, '
                               'alokaci a souběh podle příslušných metod OZE a navázat je na bilanci budovy.',
        'acceptance_criteria': 'Soustava projde referenčními i mezními případy a všechny toky energie se '
                               'započítají právě jednou.',
        'dependency': 'Příslušné úplné metody a referenční příklady; jejich implementace je úkol vývoje.'},
 'storage': {'proposed_resolution': 'Pro doloženou instalaci akumulace doplnit a nezávisle ověřit řízení, '
                                    'ztráty a alokaci energie zásobníků a baterií a navázat je na bilanci '
                                    'budovy.',
             'acceptance_criteria': 'Soustava projde referenčními i mezními případy a všechny toky energie '
                                    'se započítají právě jednou.',
             'dependency': 'Příslušné úplné metody a referenční příklady; jejich implementace je úkol '
                           'vývoje.'}}


def enrich(gap):
    result = dict(gap)
    if gap['id'].startswith('reference_internal_aggregate_') and gap.get('scope') == 'building_input':
        result.update(proposed_resolution='Svázat aktuální vnitřní půdorys a jeho otvory s doloženými metrickými podklady; energeticky vztažná plocha je jiná veličina.',
            acceptance_criteria='Aktuální zdrojová fakta pro polygon i otvory odpovídají totožnému projektu, revizi a plochám použitým v kompilaci.',
            dependency='Konkrétní půdorys a jeho aktuální zdrojová vazba, nikoli další implementace již ověřeného mapování Eq63.',
            responsibility='source_geometry_binding')
        return result
    if gap['id'].startswith('declared_profile.'):
        result.update(proposed_resolution='Pro vydání PENB nahradit kontrolní profil příslušným doloženým normovým užíváním nebo samostatně ověřit přípustnost vlastního profilu.',
            acceptance_criteria='Syntetický kontrolní profil se nikdy nepovažuje za ověřený normový profil jen proto, že prošel výpočtem.',
            dependency='Výpočtový rozsah a normové přiřazení profilu, nikoli další dokumentace testovací budovy.',
            responsibility='profile_scope_and_normative_validation')
        return result
    if gap['id'] == 'enex' and gap.get('scope') == 'integration':
        result.update(deepcopy(ISSUES['enex']))
        result['responsibility'] = 'integration_contract_and_validation'
        return result
    if gap.get('scope') == 'engine':
        result.update(deepcopy(ISSUES.get(gap['id'], dict(
            proposed_resolution='Doplnit konkrétní chybějící metodu a ověřit ji nezávislým zdrojem pro uvedený rozsah.',
            acceptance_criteria='Příslušná metoda má doložený postup a přijatou nezávislou referenci.',
            dependency='Implementace a odborné ověření výpočtového modulu.'))))
        result['responsibility'] = 'module_implementation_and_validation'
    else:
        result.update(proposed_resolution='Vytěžit uvedený údaj z dostupných podkladů a při jeho nedostupnosti položit konkrétní otázku nebo doložit přípustnou náhradní metodu.',
            acceptance_criteria='Konkrétní údaj má zaznamenaný původ a je použitelný pro aktuální revizi budovy.',
            dependency='Podklad nebo upřesnění této budovy; nejde o chybějící implementaci enginu.',
            responsibility='building_input_review')
    return result
