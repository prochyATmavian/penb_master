"""V2 building take-off. Pure projection of page observations and specialist edits.

All output still passes through the ordinary contract and kernel preflight. Unknown
scope is not zero, unheated boundaries do not become external windows.
"""
import math
import re
from collections import defaultdict
from . import contract, guidance, model_extract as mx
from .engine import penb

GROUPS = {"openings.inventory":"openings", "openings.types":"openings",
          "opaque.walls":"walls", "opaque.top":"roof", "opaque.base":"base"}
KIND = dict(window="Okno",door="Dveře",gate="Vrata",glazing="Prosklení",roof_window="Střešní okno",
            wall="Stěna",roof="Střecha nebo strop",ground="Podlaha")
DIR = dict(zip(mx.DIRECTIONS,("S","SV","V","JV","J","JZ","Z","SZ","vodorovně")))
BOUNDARY = dict(outside="ven",unheated="k nevytápěné části",inside="mimo obálku",unknown="neověřená hranice")
STATE = contract.INDEX["purpose.state"]["choices"]
NAMES = {"openings":"Okna a dveře","walls":"Stěny","roof":"Střecha a stropy","base":"Podlaha"}
LIMITS = {"count":100000,"width_mm":1000000,"height_mm":1000000,"area_m2":1000000,"u":10,
          "g":1,"frame":0.99999}
EDIT = "_element_edits"
SCOPE = "_confirmed_groups"


def included(state,target):
    return state==target or (state=="shared" and target in ("existing_actual","proposed"))


def source_refs(items):
    return [dict(asset_id=a,page=p) for a,p in sorted({(r["asset_id"],r["page"]) for r in items})]


def normalize_edit(update):
    result = {}
    for field,v in update.items():
        if field in LIMITS:
            if v is None or v=="":
                result[field]=None
                continue
            try:
                n=float(str(v).replace(",","."))
            except ValueError:
                raise ValueError("Zadejte číselnou hodnotu prvku.") from None
            if not math.isfinite(n) or not (0 <= n <= LIMITS[field]) or (
                field not in ("frame","g") and n==0) or (field=="count" and not n.is_integer()):
                raise ValueError("Zkontrolujte rozsah hodnoty u prvku.")
            result[field]=int(n) if field=="count" else n
        elif field=="direction" and v in (*DIR,"unknown"):
            result[field]=v
        elif field=="boundary" and v in BOUNDARY:
            result[field]=v
        elif field=="spec" and isinstance(v,str) and len(v)<=500:
            result[field]=v.strip()
        elif field=="include" and type(v) is bool:
            result[field]=v
        else:
            raise ValueError("Neplatná vlastnost prvku.")
    return result


def numeric_evidence(text):
    text=re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)","",text)
    return {float(n.replace(",",".")) for n in re.findall(r"\d+(?:[.,]\d+)?",text)}


def sheet_years(ex):
    """Only dated drawing title blocks, never legislation dates or a file timestamp."""
    dates={}
    for p in ex["pages"]:
        matches=re.findall(r"\bdatum\s*[:=]?\s*(?:\d{1,2}[./]\s*)?\d{1,2}[./]\s*((?:19|20)?\d\d)\b",
                           p.get("notes") or "",re.I)
        if len(set(matches))==1:
            year=int(matches[0])
            if year<100:
                year+=1900 if year>=50 else 2000
            dates[(p["asset_id"],p["page"])]=year
    return dates


def checked_element(row,observations):
    data=dict(row)
    nums=numeric_evidence(" ".join(str(r["value"]) for r in observations))
    rejected=[]
    for field in ("area_m2","width_mm","height_mm","u"):
        value=row[field]
        if value is None:
            continue
        factors=(1,10,1000) if field.endswith("_mm") else (1,)
        if not any(math.isclose(v*f,value,abs_tol=1e-6) for v in nums for f in factors):
            data[field]=None
            rejected.append(field)
    data["unverified"]=rejected
    return data


def complete_row(row,patch):
    item={**row, **patch, "edits":list(patch)}
    problems=[]
    n,w,h=item["count"],item["width_mm"],item["height_mm"]
    area=item["area_m2"]
    if item["rectangle"] and n and w and h:
        product=round(n*w*h/1e6,6)
        if area is not None and not math.isclose(product,area,abs_tol=.0051,rel_tol=.005):
            problems.append("nesouhlasí plocha a rozměry")
        elif area is None:
            area=product
            item["formula"]=f"{n} × {w:g} × {h:g} / 1 000 000"
    if area is not None and not (0 < area <= 1000000):
        raise ValueError("Vypočtená plocha je mimo rozsah. Zkontrolujte jednotky.")
    if item["boundary"]=="unknown":
        problems.append("kam prvek vede")
    if item["direction"]=="unknown" and item["group"] in ("openings","walls"):
        problems.append("světová strana")
    if area is None:
        if n and item["rectangle"] and (w or h):
            problems.append("výška" if w else "šířka")
        elif w and h and item["rectangle"]:
            problems.append("počet kusů")
        else:
            problems.append("celková plocha" if item["group"]=="openings" else "čistá plocha")
    thermal=[]
    if not item["u"]:
        thermal.append("U" if item["spec"] else "materiál a izolace nebo U")
    if item["kind"] in ("window","roof_window","glazing"):
        if item.get("g") is None:
            thermal.append("propustnost skla")
        if item.get("frame") is None:
            thermal.append("podíl rámu")
    return dict(item,area=area,geometry_missing=problems,thermal_missing=thermal)


def group_rows(ex,cache,target,changes):
    rows=mx.ledger(ex)
    dates=sheet_years(ex)
    distinct={}
    equipment=[]
    for original in cache["data"]["elements"]:
        evidence=[rows[i] for i in original["refs"]]
        group=mx.SHELL[original["kind"]]
        allowed=("openings.",) if group=="openings" else ("opaque.",)
        if not any(r["key"].startswith(allowed) for r in evidence):
            continue
        row=checked_element(original,evidence)
        ident=penb.digest({k:v for k,v in row.items() if k not in ("refs","unverified")})[:20]
        if ident in distinct:
            prev=distinct[ident]
            prev["refs"]=source_refs(prev["refs"]+evidence)
            continue
        row.update(id=ident,group=group,refs=source_refs(evidence),label=row["label"].strip() or KIND[row["kind"]])
        row["include"]=included(row["state"],target) and row["boundary"]!="inside"
        distinct[ident]=row
    # Compare like with like. A more recent plumbing diagram cannot supersede a facade.
    latest={}
    for r in distinct.values():
        ids=[(p["asset_id"],p["page"]) for p in r["refs"]]
        r["years"]=sorted({dates[k] for k in ids if k in dates})
        if r["state"] in ("proposed","shared") and r["years"]:
            g=r["group"]
            latest[g]=max(latest.get(g,0),max(r["years"]))
    for r in distinct.values():
        r["earlier"]=bool(target=="proposed" and r["state"]=="proposed" and r["years"] and
                          len(r["refs"])==sum((s["asset_id"],s["page"]) in dates for s in r["refs"]) and
                          max(r["years"])<latest[r["group"]])
        if r["earlier"]:
            r["include"]=False
    edits=changes.get(EDIT,{})
    items=[complete_row(r,edits.get(i,{})) for i,r in distinct.items()]
    tags=defaultdict(list)
    for r in items:
        r["active"]=r["include"] and r["boundary"]!="inside"
        if r["active"]:
            tags[r["tag"].strip().casefold()].append(r)
    for group in tags.values():
        if len(group)>1:
            for r in group:
                r["geometry_missing"].append("více variant téhož prvku")
    for item in cache["data"]["equipment"]:
        evidence=[rows[i] for i in item["refs"]]
        if any(o["key"].startswith(item["group"]+".") for o in evidence):
            equipment.append(dict(item,refs=source_refs(evidence),active=included(item["state"],target)))
    return items,equipment


def summary(r,thermal=False):
    data=[KIND[r["kind"]]+" – "+r["label"],DIR.get(r["direction"],"směr neověřen"),BOUNDARY[r["boundary"]]]
    if not thermal:
        if r["count"]:
            data.append(f'{r["count"]} ks')
        if r["width_mm"] and r["height_mm"]:
            data.append(f'{r["width_mm"]:g} × {r["height_mm"]:g} mm')
        if r["area"]:
            data.append(f'{r["area"]} m²')
    if thermal or r["group"]!="openings":
        if r["spec"]:
            data.append(r["spec"])
        for attr,label in (("u","U"),("g","g"),("frame","podíl rámu")):
            if r.get(attr) is not None:
                data.append(f'{label} = {r[attr]}')
    return " · ".join(data)


def compile_model(ex,cache,target,changes):
    if target not in mx.STATES:
        raise ValueError("Zvolte stav budovy.")
    items,equipment=group_rows(ex,cache,target,changes)
    rows=mx.ledger(ex)
    coverage={}
    for group in NAMES:
        reports=[v for v in cache["data"]["coverage"] if v["state"]==target and v["group"]==group]
        part=[r for r in items if r["group"]==group]
        chosen=[r for r in part if r["active"]]
        if not part and not reports:
            continue
        manual=group in changes.get(SCOPE,[])
        verified=bool(reports) and all(t["exhaustive"] for t in reports) and all(
            any(rows[i]["key"] in GROUPS and GROUPS[rows[i]["key"]]==group for i in t["refs"]) for t in reports)
        if any(r["state"]=="unspecified" or r["earlier"] or "include" in r["edits"] or "boundary" in r["edits"] for r in part):
            verified=False
        coverage[group]=dict(confirmed=manual,documented=verified,complete=bool(chosen) and (manual or verified),
            note=" ".join(dict.fromkeys(r["note"] for r in reports if r["note"])),
            total=len(chosen),measured=sum(bool(r["area"]) and not r["geometry_missing"] for r in chosen))
    rooms=[]
    seen=set()
    for p in ex["pages"]:
        for floor in p.get("room_schedules",[]):
            key=penb.digest(floor)
            if key not in seen:
                rooms.append(dict(floor,refs=source_refs([p])))
                seen.add(key)
    conflicts=[r["id"] for r in items if r["active"] and any(
        "variant" in m or "nesouhlasí" in m for m in r["geometry_missing"])]
    return dict(state=target,elements=items,equipment=equipment,coverage=coverage,rooms=rooms,conflicts=conflicts,
                version=cache["version"],fingerprint=cache["fingerprint"])


def group_info(model,key):
    group=GROUPS[key]
    status=model["coverage"].get(group,{})
    selected=[r for r in model["elements"] if r["active"] and r["group"]==group]
    gaps=[]
    for r in selected:
        missing=[]
        if key!="openings.types":
            missing.extend(r["geometry_missing"])
        if key!="openings.inventory":
            missing.extend(r["thermal_missing"])
        if missing:
            gaps.append(dict(id=r["id"],label=r["label"],missing=missing))
    covered=status.get("complete",False)
    basis="\n".join(summary(r,key=="openings.types") for r in selected)
    return selected,basis,gaps,covered


def apply(ex,cache,target,answers):
    """Build fresh facts for V2 only. Never write these derived rows into extraction.json."""
    model=compile_model(ex,cache,target,answers)
    facts=dict(ex["facts"])
    raw=dict(ex.get("raw_facts",facts))
    supplemental=dict(ex.get("supplements",{}))
    reasons=dict(ex.get("gaps",{}))
    # A historical source is still visible in the model. Never resolve a
    # disputed technology by voting, require a decision when the state differs.
    ledger=mx.ledger(ex)
    states=defaultdict(set)
    for device in cache["data"]["equipment"]:
        for i in device["refs"]:
            r=ledger[i]
            if r["key"].startswith(device["group"]+"."):
                states[r["key"],r["asset_id"],r["page"]].add(device["state"])
    for key,entries in raw.items():
        if key.split(".")[0] not in mx.SYSTEMS:
            continue
        applicable=[]
        for entry in entries:
            tagged=states.get((key,entry["asset_id"],entry["page"]),set())
            if not tagged or "unspecified" in tagged or any(included(s,target) for s in tagged):
                applicable.append(entry)
        if len(applicable)!=len(entries):
            raw[key]=applicable
            facts[key]=[dict(r,quality="partial" if r["quality"]=="complete" else r["quality"]) for r in applicable]
            reasons.pop(key,None)
            supplemental.pop(key,None)
    manual={k:v for k,v in answers.items() if k in contract.INDEX or k==contract.ESTIMATES}
    manual["purpose.state"]=target
    edited,derived,questions={},[],{}
    for key,group in GROUPS.items():
        selected,basis,gaps,covered=group_info(model,key)
        if not selected:
            if any(r["group"]==group for r in model["elements"]):
                facts.pop(key,None)
                raw.pop(key,None)
                supplemental.pop(key,None)
                reasons.pop(key,None)
            continue
        refs=source_refs([s for r in selected for s in r["refs"]])
        disputed=any(v["quality"]=="conflict" for v in facts.get(key,()))
        original=contract.documented_value(facts.get(key,[]))
        # A partial reconstruction must not replace an already complete, sourced schedule.
        if original is not None and not covered and not any(r["edits"] for r in selected):
            if not any(r["group"]==group and not r["active"] for r in model["elements"]):
                continue
        complete=covered and not gaps and not disputed and len(basis)<=12000 and not any(
            r["id"] in model["conflicts"] for r in selected)
        observations=[dict(r,value=basis,locator="Soupis prvků V2",quality="complete" if complete else "partial")
                      for r in refs]
        if not disputed:
            facts[key]=observations
        if key in manual:
            edited[key]=manual[key]
            if not disputed:
                manual[key]=contract.normalize(contract.INDEX[key],basis+"\nDoplnění specialisty: "+manual[key])
        elif complete and (model["coverage"][group]["confirmed"] or any(r["edits"] for r in selected)):
            manual[key]=basis
        if complete:
            derived.append(key)
        supplemental[key]=basis
        questions[key]=dict(group=group,rows=len(selected),gaps=gaps,covered=covered,conflict=disputed)
    alerts=guidance.apply(ex,model,facts,manual,answers)
    form=contract.form(facts,manual)
    for q in form["questions"]+form["known"]:
        k=q["key"]
        if k in alerts:
            q["guidance"]=alerts[k]
        if k in model["automatic"]:
            q["automatic"]=model["automatic"][k]
            row=q["automatic"]
            if row.get("refs"):
                q["sources"]=[dict(ref,value=q["value"],quality="complete",locator=row["reason"]) for ref in row["refs"]]
            elif k==guidance.DATE:
                q["sources"]=[]
        if k in questions:
            if not questions[k]["conflict"]:
                q["takeoff"]=questions[k]
                q["answer"]=edited.get(k,"")
    model["completed"]=derived
    model["focus"]=questions
    form["building"]=model
    return dict(ex,raw_facts=raw,facts=facts,gaps=reasons,supplements=supplemental,building=model),manual,form


def compare(ex,cache,target):
    """Same frozen evidence, same target state, no responses, no delegated estimates."""
    base=contract.form(ex["facts"],{"purpose.state":target})
    _,_,new=apply(ex,cache,target,{})
    model=new["building"]
    fields=lambda form: {q["key"] for q in form["questions"]}
    old,current=fields(base),fields(new)
    closed=(old-current)&new["resolved"].keys()
    openings=[r for r in model["elements"] if r["active"] and r["group"]=="openings"]
    auto={k for k,r in model["automatic"].items() if r["kind"] not in ("evidence","intake")} & closed
    return dict(v1=len(old),v2=len(current),resolved=sorted(closed-auto),automatic=sorted(auto),deferred=sorted(old-current-closed),
        added=sorted(current-old),focused=sorted(q["key"] for q in new["questions"] if q.get("takeoff")),pages=len(ex["pages"]),
        calls=cache["calls"],seconds=cache["seconds"],hash=cache["fingerprint"][:12],
        target=target,version=cache["version"],observations=len(mx.ledger(ex)),conflicts=len(model["conflicts"]),
        opening_rows=len(openings),opening_areas=sum(bool(r["area"]) and r["id"] not in model["conflicts"] for r in openings),
        opening_geometry=sum(not r["geometry_missing"] for r in openings),
        elements=sum(r["active"] for r in model["elements"]),
        derived=sum(bool(r.get("formula")) and r["active"] and r["id"] not in model["conflicts"] for r in model["elements"]))


def manual_rows(model):
    """Only hand representable rows to the simplified manual editor."""
    rows=defaultdict(list)
    for r in model["elements"]:
        if not r["active"] or r["boundary"]!="outside" or r["kind"] not in ("window","door","wall","roof","ground"):
            continue
        if r["direction"] not in DIR or (r["direction"]=="horizontal")!=(r["kind"] in ("roof","ground")):
            continue
        if r["id"] in model.get("conflicts",[]):
            continue
        rows[r["kind"]].append(dict(name=r["label"][:100],kind=r["kind"],orientation=r["direction"],
                                     area=r["area"],u=r["u"]))
    return dict(rows)


def check_schedule(model,schedule):
    """Don't accept a simplified schedule that lost an item or changed an orientation."""
    for group,status in model["coverage"].items():
        if not status["complete"]:
            continue
        rows=[r for r in model["elements"] if r["active"] and r["group"]==group]
        if any(r["geometry_missing"] for r in rows):
            continue
        if any(r["boundary"]!="outside" or r["kind"] not in ("window","door","wall","roof","ground") for r in rows):
            raise ValueError("Členění konstrukcí V2 vyžaduje podrobné zadání.")
        expected=defaultdict(float)
        actual=defaultdict(float)
        for r in rows:
            expected[r["kind"],r["direction"]]+=r["area"]
        for e in schedule.elements:
            if mx.SHELL[e.kind]==group:
                actual[e.kind,e.orientation]+=e.area
        if expected.keys()!=actual.keys() or any(abs(actual[k]-v)>.005 for k,v in expected.items()):
            raise ValueError("Plochy ve výpočtu nesouhlasí s potvrzeným modelem V2.")
