"""Deterministic V2 rules. Calculated answers never replace the immutable extraction."""
from datetime import datetime
import re
from zoneinfo import ZoneInfo
from . import contract, estimates, plan_rooms

DATE = "purpose.date"
BRIDGE = "bridges.details"
EXEMPT = "purpose.exemptions"
MEASURES = "alternatives.measures"
OPTIONS = "alternatives.options"
NO_CLAIM = "Pro výpočet neuplatňujeme výjimku."
# Comparison values shared with the one-zone engine, not design specifications.
UN = dict(wall=0.30, roof=0.24, ground=0.45, door=1.70, window=1.50)


def today():
    return datetime.now(ZoneInfo("Europe/Prague")).date().isoformat()


def exceptions(v, evidence=()):
    """Request evidence of a claim only for a specific trigger, never grant it here."""
    out = []
    area = v.get("reference_area.area")
    if v.get("purpose.scope") == "whole_building" and area is not None and 0 < area < 50:
        out.append(f"Celá budova má energeticky vztažnou plochu {area:g} m², tedy méně než 50 m².")
    if v.get("identity.heritage") in ("building", "area", "both"):
        out.append("Ověřte kulturní památku nebo památkovou rezervaci. Samotná památková zóna k výjimce z průkazu nestačí.")
    period = str(v.get("identity.period", ""))
    years = [int(y) for y in re.findall(r"\b(?:1[0-9]{3}|20[0-9]{2})\b", period)]
    if v.get("purpose.reason") in ("sale", "rent") and any(y < 1947 for y in years) and not re.search(
            r"(?:větší změn|zásadní rekonstrukc).{0,30}(?:19(?:4[7-9]|[5-9][0-9])|20[0-9]{2})",period,re.I):
        out.append("Při prodeji nebo pronájmu musí být stavba i poslední větší změna před 1. 1. 1947 a obě strany se musí písemně dohodnout.")
    use = " ".join(str(v.get(k, "")) for k in ("zones.uses", "profiles.operation", "purpose.part")).casefold()
    if re.search(r"bohosluž|kostel|modlitebn|nábožensk", use):
        out.append("Ověřte využití k bohoslužbám a náboženským účelům.")
    if re.search(r"rodinn.{0,3} rekreac|chalup|\bchat[ayěu]\b", use):
        out.append("Ověřte sezónní rodinnou rekreaci a odhad spotřeby pod 25 % celoročního užívání.")
    if re.search(r"průmysl|výrobní hal|zeměděl|dílensk.{0,3} provoz", use):
        out.append("Ověřte druh provozu a doložte, zda spotřeba energie nepřesáhne 195 MWh ročně.")
    if re.search(r"obrana státu|ozbrojen|zpravodajsk|utajovan|bezpečnostní sbor", use):
        out.append("Ověřte zvláštní zákonný režim budovy. Nevkládejte utajované informace.")
    if not out and any(o["quality"] == "conflict" or (not ordinary_assessment(str(o["value"])) and re.search(
            r"výjimk|osvobozen|energetick.{0,3} audit", str(o["value"]), re.I)) for o in evidence):
        out.append("V podkladech je zmínka o možné výjimce. Ověřte, zda se týká průkazu, nebo pouze energetických požadavků.")
    return out


def options(v):
    candidates = []
    if v.get("renewables.pv") != "yes":
        candidates.append("fotovoltaiku podle oslunění a vlastní spotřeby")
    if v.get("heating.kind") != "pump":
        candidates.append("tepelné čerpadlo podle teploty topné vody a příkonu")
    if v.get("heating.kind") != "district":
        candidates.append("připojení k dostupné soustavě tepla")
    candidates.append("kombinovanou výrobu při souběžném odběru tepla a elektřiny")
    return "Prověřit " + ", ".join(candidates) + ". Technická, ekonomická a ekologická proveditelnost vyžaduje ověření."


def ranking(rows):
    """Order by the transmission loss difference at unchanged area."""
    scores = {}
    for r in rows:
        kind, u, a = r["kind"], r.get("u"), r.get("area")
        if kind in UN and u and a and u > UN[kind]:
            scores[kind] = scores.get(kind, 0) + a * (u - UN[kind])
    return {k:scores[k] for k in sorted(scores, key=lambda k:(-scores[k], k))[:3]}


def measures(v, rows, classes=None):
    names = dict(wall="zateplení stěn", roof="izolaci střechy nebo stropu", ground="izolaci podlahy",
                 window="výměnu oken", door="výměnu dveří")
    scores = ranking(rows)
    ideas = [f"{names[k]} (rozdíl A × ΔU přibližně {scores[k]:.1f} W/K při U {UN[k]:g} W/(m²·K))"
             for k in scores]
    heat = v.get("heating.kind")
    if heat in ("gas", "electric", "solid"):
        ideas.append("po úpravě obálky prověřit tepelné čerpadlo podle nové tepelné ztráty")
    elif heat in ("district", "pump"):
        ideas.append("optimalizovat topnou křivku a vyvážit otopnou soustavu")
    if v.get("dhw.kind") == "central":
        ideas.append("omezit ztráty izolací rozvodů teplé vody a regulací cirkulace")
    if v.get("ventilation.kind") in ("natural", "extract"):
        ideas.append("prověřit řízené větrání se zpětným získáváním tepla")
    if v.get("renewables.pv") == "no":
        ideas.append("ověřit fotovoltaiku pro vlastní spotřebu podle střechy a profilu odběru")
    if v.get("cooling.present") == "yes" and not re.search(r"žaluzi|rolet",str(v.get("shading.details","")),re.I):
        ideas.append("omezit letní přehřívání venkovním stíněním")
    if not ideas:
        ideas.append("ověřit regulaci spotřeby podle provozní doby a skutečných odběrů")
    intro = "Pracovní návrh"
    if classes:
        primary = classes["nonrenewable_primary"]["energy_class"]
        if primary == classes["delivered"]["energy_class"] == "A":
            return "Oba hlavní ukazatele jsou ve třídě A. Doporučená opatření nejsou povinná."
        target = "A" if v.get("purpose.reason") == "new_building" else {"C":"B","B":"A","A":"A"}.get(primary,"C")
        intro += f" pro primární energii z neobnovitelných zdrojů (výchozí třída {primary}, cíl k prověření {target})"
    return intro + " – " + ", dále ".join(ideas) + ". Ověřit společný účinek a náklady. Úspora ani dosažení cíle nejsou tímto návrhem prokázány."


def bridge_value(ex, target):
    state = {"existing_actual":"existing", "proposed":"proposed"}.get(target)
    rows = [(p, float(r["value"])) for p in ex["pages"] for r in p.get("calculation_values", [])
            if r["key"] == "bridge_delta_u" and state and r["state"] == state]
    values = {v for _, v in rows}
    return values, [dict(asset_id=p["asset_id"], page=p["page"]) for p,_ in rows]


def apply(ex, model, facts, manual, answers):
    auto = model["automatic"] = {}
    plan = model["plan"] = plan_rooms.drawings(ex)
    alerts = {}
    def put(key, value, reason, kind="rule", **data):
        manual[key] = contract.normalize(contract.INDEX[key], value)
        auto[key] = dict(kind=kind, value=manual[key], reason=reason, **data)

    put(DATE, today(), "Při vypracování se použije aktuální den v Česku. Datum žádosti o povolení se nemění.")
    # Older V2 drafts could explicitly delegate these. Do not send deterministic choices to the model.
    if contract.ESTIMATES in manual:
        manual[contract.ESTIMATES] = sorted(set(manual[contract.ESTIMATES]) - {DATE, BRIDGE, EXEMPT, OPTIONS, MEASURES})
    if answers.get(plan_rooms.KEY):
        plan["pins"] = answers[plan_rooms.KEY]
        text, refs = plan_rooms.selection(plan, plan["pins"])
        plan["refs"] = refs
        manual[plan_rooms.USE] = contract.normalize(contract.INDEX[plan_rooms.USE], text)
        plan["takeoff"] = plan_rooms.takeoff(dict(building=model, pages=ex["pages"]))
    requested = set(manual.get(contract.ESTIMATES, ()))
    v = contract.form(facts, manual)["resolved"]
    def missing(k):
        return k not in v and k not in requested

    for k, item in ex.get("intake_choices", {}).items():
        if k in manual or not missing(k) or k not in contract.INDEX or item["value"] not in (contract.INDEX[k]["choices"] or {}):
            continue
        if item.get("state") and item["state"] != model["state"]:
            continue
        if any(o["quality"] == "conflict" or o["value"] != item["value"] for o in facts.get(k,())):
            continue
        put(k, item["value"], "Převzato z odeslaného vstupního dotazníku.", "intake", refs=item["refs"])
    v = contract.form(facts, manual)["resolved"]
    # Prefer typed readings. Never derive the reference area from an internal room schedule.
    state = {"existing_actual":"existing", "proposed":"proposed"}.get(model["state"])
    typed = {"heating_generation_pct":"heating.efficiency","hot_water_c":"dhw.hot_c","storage_l":"dhw.storage_l"}
    for field in contract.form(facts, manual)["questions"]:
        key = field["key"]
        if field.get("estimate") or facts.get(key):
            continue
        readings = [(r["value"],dict(asset_id=p["asset_id"],page=p["page"])) for p in ex["pages"]
                    for r in p.get("calculation_values",[]) if state and r["state"]==state and typed.get(r["key"])==key]
        if readings:
            if len({r[0] for r in readings})==1:
                try:
                    value=contract.normalize(field,readings[0][0])
                except ValueError:
                    continue
                put(key,value,"Hodnota přímo z technických údajů pro vybraný stav.","evidence",refs=[r[1] for r in readings])
        elif key in estimates.TYPICAL:
            put(key,*estimates.TYPICAL[key],"estimate")
    v = contract.form(facts, manual)["resolved"]
    if missing(BRIDGE):
        values, refs = bridge_value(ex, model["state"])
        if len(values) > 1 or any(o["quality"] == "conflict" for o in facts.get(BRIDGE,())):
            alerts[BRIDGE] = "Podklady uvádějí rozdílné hodnoty. Vyberte platnou přirážku ΔU nebo použijte vlastní hodnotu."
        elif len(values)==1 and 0 <= next(iter(values)) <= 1:
            val = next(iter(values))
            put(BRIDGE, f"ΔU = {val:g} W/(m²·K)", "Přirážka uvedená pro vybraný stav.", "evidence", delta=val, refs=refs)
        else:
            put(BRIDGE, "ΔU = 0,05 W/(m²·K)", "Pracovní výchozí přirážka jádra bez podrobného výpočtu tepelných vazeb. Skutečné provedení spojů není doloženo.", "estimate", delta=0.05)
    if missing(EXEMPT):
        triggers = exceptions(v, facts.get(EXEMPT, ()))
        if triggers:
            alerts[EXEMPT] = " ".join(triggers) + " Pokud výjimku neuplatňujete, zvolte běžné posouzení."
        else:
            put(EXEMPT, NO_CLAIM, "Není doložen důvod pro výjimku. Pokud ji chcete uplatnit, doplňte důvod a podklad.")
    if missing(OPTIONS):
        put(OPTIONS, options(v), "Návrh systémů k posouzení podle vybavení domu. Dostupnost ani ceny se nepředpokládají.", "proposal")
    if missing(MEASURES):
        rows = [r for r in model["elements"] if r["active"] and r["boundary"] == "outside"
                and r["id"] not in model["conflicts"] and not r["geometry_missing"]]
        put(MEASURES, measures(v, rows), "Přednost mají konstrukce s největším rozdílem tepelných ztrát. Návrh se aktualizuje podle zadaných technologií.", "proposal")
    active=contract.form(facts,manual)["resolved"]
    model["automatic"]={k:row for k,row in auto.items() if k in active}
    return alerts


def finalize(snapshot):
    """After optional estimates, refresh suggestions and distinguish them from human answers."""
    model = snapshot.get("building", {})
    auto = model.get("automatic", {})
    values = snapshot["resolved"]
    for key, row in auto.items():
        if key == MEASURES:
            rows = [r for r in model["elements"] if r["active"] and r["boundary"]=="outside"
                    and r["id"] not in model["conflicts"] and not r["geometry_missing"]]
            row["value"] = values[key] = snapshot["answers"][key] = measures(values, rows)
        elif key == OPTIONS:
            row["value"] = values[key] = snapshot["answers"][key] = options(values)
        if row["kind"] == "estimate":
            snapshot["answers"].pop(key, None)
            f = contract.INDEX[key]
            snapshot.setdefault("estimates", {})[key] = dict(value=row["value"], display=row["value"],
                label=f["label"], reason=row["reason"], unit=f["unit"])



def ordinary_assessment(value):
    return value.casefold().strip(" .") in {NO_CLAIM.casefold().strip("."), "bez výjimky", "ne", "žádná", "bez výjimek"}


def choices(asset):
    """Only trusted, submitted catalogue selections. No interpretation of free text here."""
    picks = asset["studio_intake_picks"]
    state = {"Současný stav":"existing_actual","Navrhovaný stav":"proposed","Skutečné provedení":"as_built"}.get(picks.get("state"))
    yes = {"Ano":"yes","Ne":"no"}
    rules = {
        "extent":("purpose.scope", {"Celá budova":"whole_building","Část budovy":"part"}),
        "reason":("purpose.reason", {"Prodej":"sale","Pronájem":"rent","Novostavba":"new_building"}),
        "access":("purpose.public_access",yes), "authority":("purpose.public_authority",yes),
        "project":("purpose.project",yes), "humidity":("humidity.present",yes),
        "heating":("heating.kind", {"Plynový kotel":"gas","Tepelné čerpadlo":"pump","Dálkové vytápění":"district",
            "Elektrický kotel":"electric","Elektrické přímotopy":"electric","Kotel na tuhá paliva":"solid","Více zdrojů":"multiple"}),
        "dhw":("dhw.kind",{"Centrální dodávka teplé vody":"central","Bez ohřevu vody":"none"}),
        "cooling":("cooling.present",{"Bez chlazení":"no","Klimatizace v části budovy":"yes","Chlazení celé budovy":"yes"}),
        "pv":("renewables.pv",{"Je instalovaná":"yes","Není instalovaná":"no"}),
        "other_source":("renewables.other",yes),
        "ventilation":("ventilation.kind",{"Otevíráním oken":"natural","Odtahové ventilátory":"extract",
            "Nucené větrání s rekuperací":"mechanical","Nucené větrání bez rekuperace":"mechanical"}),
    }
    out={}
    if state and picks.get("ventilation") in ("Nucené větrání s rekuperací","Nucené větrání bez rekuperace"):
        out["ventilation.recovery"]=dict(value="yes" if picks["ventilation"]=="Nucené větrání s rekuperací" else "no",
                                         state=state, refs=[dict(asset_id=asset["id"],page=1)])
    for field,(key,allowed) in rules.items():
        if picks.get(field) not in allowed or (field=="other_source" and picks.get("solar")=="Je instalovaný" and picks[field]=="Ne"):
            continue
        general=key.startswith("purpose.")
        if general or state:
            out[key]=dict(value=allowed[picks[field]], state=None if general else state, refs=[dict(asset_id=asset["id"],page=1)])
    return out
