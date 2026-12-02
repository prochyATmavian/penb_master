"""Authored clause locators and bounded findings, never a standards copy."""
from copy import deepcopy

REVIEWS=[
 dict(id='iso52010-2017-bs',international_designation='EN ISO 52010-1:2017',foreign_adoption='BS EN ISO 52010-1:2017',
    czech_adoption='ČSN EN ISO 52010-1:2022',catalogue_number='515061',
    original_document_url='https://www.scribd.com/document/1056255224/BS-EN-ISO-52010-1-2017-2026-06-28-10-55-53-AM',
    official_adoption_evidence='https://csnonlinefirmy.agentura-cas.cz/html_nahledy/73/515061/515061_nahled.htm',
    locators=['6.3.5, tables 8–9','6.4.1–6.4.4, equations 1–39','6.4.5 method1, equations 40–42','6.4.6 method1, equation43','7(a)–(c)','Annex A.2–A.9'],
    implemented=['solar geometry and Perez with K=1.014','horizontal/normal beam semantics and diffuse derivation','literal default global split using I_ext (24)/(27)','explicit skyline direct+circumsolar shading','unshaded illuminance conversion'],
    findings=['Koeficient 1,014 a úhel výšky slunce byly potvrzeny přímo v tabulce 9 a vztahu 30; dřívější neověřenost tohoto konkrétního údaje je odstraněna.',
      'Článek 7 připouští malé odchylky vodorovné bilance a nevýznamné záporné hodnoty při nízkém slunci; samotná taková hodnota není automatický důkaz chybné normové řady.',
      'Základní rozdělení z globálního záření používá výslovný jmenovatel I_ext podle tištěných vztahů 24/27 a nepřepisuje se potichu jinou konvencí Erbsova modelu.'],
    remaining=['Czech input/method selections for application','full-year ISO/TR reference acceptance','general detailed diffuse shading; per-element distant skyline is now connected to building compiler'],
    missing_text_blocks_selected_international_equations=False),
 dict(id='en15316-3-2017-din',international_designation='EN 15316-3:2017',foreign_adoption='DIN EN 15316-3:2017-09',
    czech_adoption='ČSN EN 15316-3:2018',catalogue_number='505871',
    original_document_url='https://de.scribd.com/document/565734771/DIN-EN-15316-3-2017-09',
    official_adoption_evidence='https://csnonlinefirmy.agentura-cas.cz/html_nahledy/06/505871/505871_nahled.htm',
    locators=['6.4.3, equations3–10 and16, printed p.18–20','6.4.4, equations17–19','6.4.5, actual pump data option, printed p.23','6.4.7, equations32–35','7–8'],
    implemented=['four pipe-geometry conductance equations','explicit equivalent lengths','actual pump input curves without extrapolation','DHW active/off circulation, known-interval cooldown and dead-leg tapping losses','continuous electric trace with source heat replaced once','service-specific auxiliary and room/water heat allocation'],
    findings=['Česká veřejná předmluva potvrzuje převzetí EN2017 překladem a jmenuje konkrétní národní poznámky; zahraniční rovnice lze kontrolovat odděleně od těchto poznámek.',
      'Nová větev TV nahrazuje souhrnné ztráty potrubí a vrací využitelné teplo do skutečných zón, zatímco zásobník má vlastní samostatnou ztrátu.',
      'Příkonová křivka používá skutečná data čerpadla a obchází potřebu odhadovat EEI nebo rozluštit sporné jednotky odhadové korelace.'],
    remaining=['Czech notes at 6.4.5, A.2.2, A.2.3, B.2.3.3, B.3.2.3 and B.5.2.4','EEI estimation and unknown/intermittent schedules','intermittent electric-trace control and complete cooling distribution','independent full system and Czech reference acceptance'],
    missing_text_blocks_selected_international_equations=False)]


def register():
    return dict(reviewed_on='2026-10-19',adoption_match_confirmed_by_official_czech_preview=True,
        full_czech_texts_read=False,complete_foreign_text_authenticated_by_publisher=False,
        selected_foreign_clauses_read=True,protected_full_text_retained=False,
        source_kind='original standard documents via public user-uploaded copies; edition identity crosschecked with official Czech previews',
        reviews=deepcopy(REVIEWS),full_czech_penb_validated=False,can_issue=False)
