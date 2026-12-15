"""Group what each original page actually says, independently of the combined review."""
import re
import unicodedata

from . import contract

# A house number, a neighbouring plot or a number in an address is not a building parcel.
_BUILDING_PLOT = re.compile(
    r"\b(?:stavební\s+parcel(?:a|e|u|y)|parc\.\s*č\.\s*st\.|st\.\s*(?:p\.|parc\.))"
    r"\s*(?:č(?:íslo|\.)?\s*)?(?:st\.\s*)?(\d+(?:\s*/\s*\d+)?)(?![\d/])", re.I
)
_TERRITORY = re.compile(
    r"(?i:\bk\.\s*ú\.|\bkatastrální(?:m)?\s+území)\s*:?\s*"
    r"([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][^,.;()\n:0-9]{0,76})(?=[,.;(\n]|$)"
)


def parcel(text):
    """Collapse explicit building parcel references, keeping different cadastral areas separate."""
    if re.search(r"\b(?:sousední|vedlejší|okolní)\s+(?:stavební\s+parcel|parc\.|st\.)", text, re.I):
        return None
    numbers = {re.sub(r"\s+", "", n) for n in _BUILDING_PLOT.findall(text)}
    territories = {t.strip() for t in _TERRITORY.findall(text)}
    if len(numbers) != 1 or len(territories) != 1:
        return None
    area = territories.pop()
    if len(area.split()) > 6 or re.search(r"není|neznám|neuved|nebyl|nedolož|neurč", area, re.I):
        return None
    return f"{area}, stavební parcela č. {numbers.pop()}"


def signature(text):
    return " ".join(unicodedata.normalize("NFC", str(text)).casefold().split()).rstrip(".")


def options(q, extraction):
    key = q["key"]
    # A review may derive a value from a group of pages. None of those pages
    # necessarily states that value, so only use the original page observations.
    rows = extraction.get("raw_facts", extraction.get("facts", {})).get(key, [])
    groups = {}
    for entry in rows:
        try:
            value = contract.normalize(q, entry["value"])
        except (ValueError, KeyError):
            continue
        identified = parcel(value) if key == "identity.parcel" else None
        if identified:
            value = identified
        identifier = signature(value)
        item = groups.setdefault(identifier, dict(value=value, refs=[], quality="partial", plot=bool(identified)))
        if entry.get("quality") == "conflict":
            item["quality"] = "conflict"
        elif entry.get("quality") == "complete" and item["quality"] == "partial":
            item["quality"] = "complete"
        ref = {k: entry[k] for k in ("asset_id", "page", "locator", "value") if k in entry}
        if "asset_id" in ref and ref not in item["refs"]:
            item["refs"].append(ref)
    order = {"conflict":0, "complete":1, "partial":2}
    return sorted((g for g in groups.values() if g["refs"]),
                  key=lambda g: (order[g["quality"]], -len(g["refs"])))


def add_choices(q, extraction):
    items = options(q, extraction)
    # Separate records of individual walls or floors are usually complementary.
    conflict = any(r["quality"] == "conflict" for r in items)
    if not items:
        return
    if q["multiple"] and not conflict:
        q["disputed"] = False
        if sum(r["quality"] == "complete" for r in items) < 2:
            return
    if q["key"] == "identity.parcel" and any(item["plot"] for item in items):
        q["mentions"] = [i for i in items if not i["plot"] and i["quality"] == "partial"]
        items = [i for i in items if i["plot"] or i["quality"] != "partial"]
    q["variants"] = items
    q["disputed"] = len(items) > 1 and (conflict or (
        not q["multiple"] and sum(r["quality"] == "complete" for r in items) > 1
    ))


def selected_sources(extraction, answers):
    result = {}
    for key, value in answers.items():
        field = contract.INDEX[key]
        for item in options(field, extraction):
            if item["value"] == value:
                result[key] = [dict(asset_id=a, page=p) for a,p in sorted({
                    (r["asset_id"],r.get("page") or 1) for r in item["refs"]})]
                break
    return result
