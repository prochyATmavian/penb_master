"""Versioned interview. Field order, labels, branches, units and conflict rules are code."""

from datetime import date
import math
from .engine import penb
from . import branches

# A request for a PENB starts an assessment, not an enquiry about certificate duty.
EXEMPT = "purpose.exemptions"
NO_CLAIM = "Pro výpočet neuplatňujeme výjimku."
YES = {"yes": "Ano", "no": "Ne"}
PURPOSE = dict(
    sale="Prodej",
    rent="Pronájem",
    new_building="Novostavba",
    major_change="Větší změna dokončené budovy",
    other_change="Jiná stavební změna",
    extension="Přístavba",
    public_authority="Užívání orgánem veřejné moci",
    district_heating_change="Změna připojení k soustavě tepla",
    voluntary="Dobrovolné posouzení",
)
HEAT = dict(
    district="Dálkové teplo",
    gas="Plynový kotel",
    pump="Tepelné čerpadlo",
    electric="Elektrické vytápění",
    solid="Kotel na pevná paliva",
    multiple="Více zdrojů nebo jiné řešení",
    none="Bez vytápění",
)


def field(
    key,
    label,
    *,
    choices=None,
    unit=None,
    low=None,
    high=None,
    when=None,
    kind="text",
    multiple=False,
    hint="",
):
    return dict(
        key=key,
        group=key.split(".")[0],
        label=label,
        kind="choice" if choices else "number" if unit and kind == "text" else kind,
        choices=choices,
        unit=unit,
        min=low,
        max=high,
        when=when,
        multiple=multiple,
        hint=hint,
    )


FIELDS = [
    field(
        "identity.address", "Na které adrese budova stojí?", hint="Obec, část obce, ulice, číslo domu a PSČ."
    ),
    field("identity.parcel", "Jak se jmenuje katastrální území a která parcelní čísla k budově patří?"),
    field("identity.period", "Kdy byla budova postavena a kdy proběhly významné rekonstrukce?"),
    field(
        "identity.heritage",
        "Je budova nebo území památkově chráněné?",
        choices={
            "none": "Bez ochrany",
            "building": "Chráněná budova",
            "area": "Chráněné území",
            "both": "Budova i území",
        },
    ),
    field("purpose.reason", "Proč průkaz potřebujete?", choices=PURPOSE),
    field(
        "purpose.state",
        "Který stav má průkaz posoudit?",
        choices={
            "existing_actual": "Dnešní skutečný stav",
            "proposed": "Stav podle návrhu",
            "as_built": "Stav skutečně provedené stavby",
        },
    ),
    field("purpose.public_authority", "Užívá budovu orgán veřejné moci, například obecní úřad?", choices=YES),
    field("purpose.public_access", "Je budova určená pro návštěvy veřejnosti?", choices=YES),
    field("purpose.date", "Ke kterému dni chcete budovu posoudit?", kind="date"),
    field(
        "purpose.scope",
        "Co má hodnocení zahrnout?",
        choices={"whole_building": "Celou budovu", "part": "Vymezenou část"},
    ),
    field(
        "purpose.part",
        "Jak je hodnocená část oddělená a jak velká je celá budova?",
        when=("purpose.scope", ["part"]),
    ),
    field(
        "purpose.change",
        "Co konkrétně se má na budově změnit?",
        when=(
            "purpose.reason",
            ["new_building", "major_change", "other_change", "extension", "district_heating_change"],
        ),
    ),
    field(
        "purpose.decision_event",
        "Podle kterého kroku se určuje datum posouzení stavební změny?",
        choices={
            "permit_became_final": "Povolení nabylo právní moci",
            "works_started_without_permit": "Zahájení stavby bez povolení",
            "permit_application_not_yet_decided": "Podání žádosti, o které dosud nebylo rozhodnuto",
            "current_assessment": "Aktuální posouzení",
        },
        when=("purpose.reason", ["new_building", "major_change", "other_change", "extension"]),
    ),
    field(
        "purpose.decision_date",
        "Který den nastal vybraný krok?",
        kind="date",
        when=("purpose.reason", ["new_building", "major_change", "other_change", "extension"]),
    ),
    field(
        "purpose.original_area",
        "Jak velká byla vytápěná podlaží před změnou, měřeno po vnějším obvodu?",
        unit="m²",
        low=0.01,
        when=("purpose.reason", ["major_change", "other_change", "extension"]),
    ),
    field(
        "purpose.changed_envelope",
        "Jak velká plocha obvodových stěn, oken, střech a podlah se stavební změnou upravuje?",
        unit="m²",
        low=0,
        when=("purpose.reason", ["major_change", "other_change", "extension"]),
    ),
    field(
        "purpose.final_envelope",
        "Jak velká bude po úpravách celá plocha, kterou vytápěnou část oddělují stěny, střecha a podlaha od okolí?",
        unit="m²",
        low=0.01,
        when=("purpose.reason", ["major_change", "other_change", "extension"]),
    ),
    field(
        "purpose.exemptions",
        "Vztahuje se na budovu výjimka z hodnocení nebo požadavků?",
        hint="Uveďte důvod a podklad. Pokud žádná výjimka není, napište „bez výjimky“.",
    ),
    field("purpose.project", "Bude průkaz součástí projektové dokumentace?", choices=YES),
    field(
        "purpose.designers",
        "Jak se jmenuje stavba, stavebník a projektanti? Jaký je stupeň dokumentace a číslo autorizace?",
        when=("purpose.project", ["yes"]),
    ),
    field(
        "geometry.plans",
        "Jaký je tvar a rozměry jednotlivých podlaží?",
        multiple=True,
        hint="Rozměry po obvodu, výšky podlaží a poloha společných stěn. U nepravidelného tvaru pomůže označení konkrétního výkresu a měřítka.",
    ),
    field(
        "geometry.north",
        "Jak je natočen plán budovy vůči severu?",
        unit="°",
        low=0,
        high=359.999,
        hint="O kolik stupňů je osa nahoru v plánu otočena ve směru hodinových ručiček od severu. Pokud míří na sever, zadejte 0.",
    ),
    field(
        "geometry.volume",
        "Jaký je vnější objem vytápěné části budovy?",
        unit="m³",
        low=0.01,
        hint="Objem lze převzít ze součinu doložených vnějších rozměrů a výšek.",
    ),
    field(
        "reference_area.area",
        "Jaká je celková plocha vytápěných podlaží měřená po vnějším obvodu?",
        unit="m²",
        low=0.01,
        hint="Započítejte i tloušťku obvodových stěn.",
    ),
    field(
        "zones.uses",
        "K čemu slouží jednotlivé části domu a které se vytápějí?",
        multiple=True,
        hint="Například byty, prodejna, chodby, sklep. Uveďte podlaží, vymezení a plochu každé části.",
    ),
    field(
        "zones.flats", "Kolik samostatných bytů je v budově?", unit="bytů", low=0, high=1000, kind="integer"
    ),
    field(
        "zones.areas",
        "Jaká vytápěná plocha připadá na každou část s jiným způsobem využití?",
        multiple=True,
        hint="Uveďte plochu každé části po vnějším obvodu. Pokud znáte také čistou podlahovou plochu uvnitř stěn nebo objem vzduchu uvnitř vytápěných místností, připište je zvlášť v m² a m³.",
    ),
    field(
        "opaque.walls",
        "Z čeho jsou obvodové stěny a jak jsou zateplené?",
        multiple=True,
        hint="U každé strany domu uveďte čistou plochu stěny po odečtení oken a dveří. Různé skladby oddělte. Připojte materiály a tloušťky nebo doloženou hodnotu U.",
    ),
    field(
        "opaque.top",
        "Jaká je skladba střechy nebo stropu pod půdou?",
        multiple=True,
        hint="Uveďte materiály, tloušťku izolace a kterou část zakrývá.",
    ),
    field(
        "opaque.base",
        "Jak jsou provedené podlahy, stropy nad sklepem a stěny k nevytápěným prostorům?",
        multiple=True,
    ),
    field(
        "openings.inventory",
        "Kolik metrů čtverečních oken a venkovních dveří je na každé straně domu?",
        multiple=True,
        hint="Uveďte součet po světových stranách zvlášť pro každý typ okna a dveří. Například jižní fasáda: okna 30 m², dveře 3 m². Máte-li místo součtu rozměry jednotlivých oken, můžete je uvést.",
    ),
    field(
        "openings.types",
        "Jaké mají jednotlivé typy oken a dveří rámy, zasklení a tepelnou izolaci?",
        multiple=True,
        hint="Z technického listu opište hodnotu Uw či Ud. U skla také propustnost sluneční energie (g) a podíl rámu. Pokud list chybí, popište stáří, materiál rámu a počet skel.",
    ),
    field(
        "bridges.details",
        "Jak jsou izolovaná napojení základů, stropů, balkonů a oken?",
        multiple=True,
        hint="Použijte popis detailu nebo doloženou souhrnnou přirážku k tepelným ztrátám.",
    ),
    field(
        "boundaries.contacts",
        "Co sousedí s jednotlivými stěnami a podlahami?",
        multiple=True,
        hint="Například venkovní vzduch, zemina, sklep či sousední budova. U zeminy uveďte také hloubku a délku obvodu.",
    ),
    field(
        "shading.details",
        "Co stíní jednotlivá okna nebo fasády?",
        multiple=True,
        hint="Například venkovní žaluzie, přesahy nebo sousední stavba. Připište orientaci a rozměry, případně výslovně uveďte, že nic nestíní.",
    ),
    field(
        "profiles.operation",
        "Jaký je obvyklý způsob užívání, obsazenost a režim jednotlivých částí?",
        multiple=True,
        hint="Například celoročně užívané byty nebo kanceláře ve všední dny. Pokud projekt udává běžnou výměnu vzduchu netěsnostmi za hodinu, připište ji. Hodnota n50 z tlakové zkoušky má jiný význam.",
    ),
    field("heating.kind", "Čím se budova vytápí?", choices=HEAT),
    field(
        "heating.equipment",
        "Jaká zařízení dodávají teplo a které prostory obsluhují?",
        when=("heating.kind", [v for v in HEAT if v != "none"]),
        multiple=True,
        hint="Označení zdroje, výkon, účinnost či topný faktor, regulace, rozvody, radiátory nebo podlahové topení a pomocná čerpadla.",
    ),
    field(
        "heating.network",
        "Kdo dodává dálkové teplo a jaké údaje uvádí o jeho výrobě?",
        when=("heating.kind", ["district", "multiple"]),
        hint="Pro více zdrojů bez dálkového tepla uveďte „bez připojení“. Jinak doložte dodavatele a vlastnosti dané soustavy.",
    ),
    field(
        "cooling.present",
        "Je v některé části budovy klimatizace nebo jiné pevně instalované chlazení?",
        choices=YES,
    ),
    field(
        "cooling.details",
        "Kde a čím se chladí?",
        when=("cooling.present", ["yes"]),
        multiple=True,
        hint="Typ či štítek zařízení, výkon, účinnost, rozvody a regulace.",
    ),
    field(
        "ventilation.kind",
        "Jakým způsobem se v budově větrá?",
        choices={
            "natural": "Okny nebo přirozenými průduchy",
            "extract": "Odtahové ventilátory",
            "mechanical": "Nucený přívod a odvod vzduchu",
            "mixed": "Různé způsoby v různých částech",
        },
    ),
    field(
        "ventilation.details",
        "Které místnosti obsluhuje každý ventilátor nebo větrací jednotka a jak pracuje?",
        when=("ventilation.kind", ["extract", "mechanical", "mixed"]),
        multiple=True,
        hint="Průtok, příkon, doba provozu a zpětné získávání tepla podle projektu nebo štítku.",
    ),
    field("humidity.present", "Upravuje některé zařízení cíleně vlhkost vzduchu?", choices=YES),
    field(
        "humidity.details",
        "Kde je zvlhčovač či odvlhčovač a jaké má parametry a režim?",
        when=("humidity.present", ["yes"]),
        multiple=True,
    ),
    field(
        "dhw.kind",
        "Jak se připravuje teplá voda?",
        choices={
            "central": "Centrálně pro budovu",
            "local": "V jednotlivých bytech nebo místnostech",
            "mixed": "Kombinace způsobů",
            "none": "Teplá voda se nepřipravuje",
        },
    ),
    field(
        "dhw.details",
        "Jak se voda ohřívá, skladuje a rozvádí?",
        when=("dhw.kind", ["central", "local", "mixed"]),
        multiple=True,
        hint="Uveďte zdroj, teplotu studené a teplé vody a způsob rozvodu. Pokud jsou v dokumentaci délka potrubí, objem zásobníku nebo jejich tepelné ztráty, opište hodnoty včetně jednotek. Připište, jestli voda v potrubí obíhá i mezi odběry.",
    ),
    field(
        "lighting.details",
        "Jaká svítidla a ovládání jsou v jednotlivých prostorách?",
        multiple=True,
        hint="Popište svítidla, ovládání a přístup denního světla. U hodnoty v luxech opište, zda jde o osvětlené místo, nebo průměr za celou zónu. Pokud světelný posudek uvádí podíl denního světla pronikajícího dovnitř (D v %), připište jej.",
    ),
    field("renewables.pv", "Vyrábí budova elektřinu ze slunce?", choices=YES),
    field(
        "renewables.pv_kwp",
        "Jaký je součet výkonů všech fotovoltaických panelů?",
        unit="kWp",
        low=0.001,
        high=100000,
        when=("renewables.pv", ["yes"]),
        hint="Na projektu nebo štítcích hledejte výkon panelů při standardních podmínkách. Výkon všech panelů ve wattech vydělte tisícem.",
    ),
    field(
        "renewables.pv_details",
        "Jak jsou zapojené solární panely na výrobu elektřiny?",
        when=("renewables.layout", ["complex"]),
        multiple=True,
        hint="Výkon, orientace, sklon, baterie, využití v budově, dodávka přebytků do sítě a její limit.",
    ),
    field(
        "renewables.other",
        "Je zde solární ohřev vody, kombinovaná výroba tepla a elektřiny nebo jiný vlastní zdroj?",
        choices=YES,
    ),
    field(
        "renewables.other_details",
        "Jaké jsou parametry tohoto zdroje a kam energie směřuje?",
        when=("renewables.other", ["yes"]),
        multiple=True,
    ),
    field(
        "alternatives.options",
        "Jaké možnosti změny zásobování energií byly pro budovu posouzeny a s jakým závěrem?",
        multiple=True,
        hint="Místní výroba z obnovitelných zdrojů, kombinovaná výroba tepla a elektřiny, dálkové teplo a tepelné čerpadlo. Uveďte důvody a dostupný podklad.",
    ),
    field(
        "alternatives.measures",
        "Jaká úsporná opatření připadají v úvahu a jaké jsou podklady k jejich provedení a nákladům?",
        multiple=True,
    ),
]
# Keep questions topologically sorted, immediately before the description of their system.
extra = branches.followups(field)
FOLLOWUPS = {f["key"] for f in extra}
for child in extra:
    pos = next((i for i,f in enumerate(FIELDS) if f["group"] == child["group"]
                and f["key"].endswith((".equipment", ".details", ".pv_details"))), len(FIELDS))
    FIELDS.insert(pos, child)
INDEX = {f["key"]: f for f in FIELDS}
LABELS = {r[0]: r[1] for r in penb.INPUTS}
VERSION = penb.digest(FIELDS)
# Old extractions keep their evidence. Additional follow-ups are evaluated when the interview opens.
COMPATIBLE = {
    VERSION,
    "873dda7b4a4d46693d7c4a4a6e0d030dd097a1da20b8ba8183fdc82040bbcbab",
    "68e8de639d3a9fa280ad8f1e48547f362ca24f6f8f6bb1c705cb278af401833b",
    "5e99756317d7806a780f6c34cb329c2502604b28b0eaffcb84c0b83175a93bb0",
}


def normalize(f, raw):
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        raise ValueError(f["label"])
    value = str(raw).strip()
    if not value or len(value) > 12000:
        raise ValueError(f["label"])
    if f["choices"] and value not in f["choices"]:
        raise ValueError("Vyberte položku z nabídky. " + f["label"])
    if f["kind"] == "date":
        value = date.fromisoformat(value).isoformat()
    if f["kind"] in ("number", "integer"):
        n = float(value.replace(" ", "").replace(",", "."))
        if (
            not math.isfinite(n)
            or (f["min"] is not None and n < f["min"])
            or (f["max"] is not None and n > f["max"])
            or (f["kind"] == "integer" and not n.is_integer())
        ):
            raise ValueError("Hodnota je mimo povolený rozsah. " + f["label"])
        return int(n) if f["kind"] == "integer" else n
    if f["kind"] == "text" and value.casefold().strip(" .?!") in {
        "nevím",
        "nevim",
        "neznámé",
        "neznám",
        "n/a",
        "?",
        "-",
    }:
        raise ValueError("Tento údaj potřebuje konkrétní hodnotu nebo popis. " + f["label"])
    return value


ESTIMATES = "_system_estimates"


def documented_value(observations):
    candidates = list(dict.fromkeys(o["value"] for o in observations))
    if (len(candidates) == 1 and any(o["quality"] == "complete" for o in observations)
            and not any(o["quality"] == "conflict" for o in observations)):
        return candidates[0]
    return None


def form(extraction, answers, *, legacy_editor=False):
    resolved, questions, known, estimate_keys = {}, [], [], []
    requested = set(answers.get(ESTIMATES, ()))
    for f in FIELDS:
        if legacy_editor and f["key"] in FOLLOWUPS and f["key"] not in answers:
            continue
        key = f["key"]
        if key == EXEMPT and not legacy_editor and key not in answers:
            # Preserve the legal input without soliciting a claim or inferring one from a document.
            resolved[key] = NO_CLAIM
            continue
        cond = f["when"]
        if legacy_editor and key == "renewables.pv_details" and "renewables.layout" not in answers:
            cond = branches.PV
        if cond and resolved.get(cond[0]) not in cond[1]:
            continue
        observations = extraction.get(key, [])
        original = documented_value(observations)
        documented = original is not None
        answered = key in answers
        if key in requested and not documented and not answered:
            estimate_keys.append(key)
            questions.append(dict(**f, group_label=LABELS[f["group"]], observations=observations,
                                  answer=None, estimate=True))
        elif documented or answered:
            value = normalize(f, answers[key]) if answered else original
            resolved[key] = value
            known.append(
                dict(
                    **f,
                    value=value,
                    original=original,
                    corrected=documented and answered,
                    answer=value,
                    sources=observations,
                )
            )
        else:
            questions.append(
                dict(**f, group_label=LABELS[f["group"]], observations=observations, answer=None)
            )
    return dict(
        resolved=resolved,
        questions=questions,
        known=known,
        remaining=len(questions)-len(estimate_keys),
        estimate_keys=estimate_keys,
        version=VERSION,
    )
