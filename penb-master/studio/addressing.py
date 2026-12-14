"""Combine independently sourced, unambiguous Czech address fragments before geocoding."""
from dataclasses import dataclass
import re
import unicodedata

KEY = "identity.address"
POSTAL = re.compile(r"\b(\d{3})\s*(\d{2})\b")
LABEL = re.compile(
    r"(?<!\w)(?:č[ií]slo\s+(?:domu|popisn[ée]|domovn[íi])|č\.?\s*(?:p\.?|pop\.?|domu)|čp\.?|č\.)\s*[:.]?\s*(?=\d)",
    re.I,
)
NUMBER = re.compile(r"[1-9]\d{0,4}(?:/\d{1,4}[a-z]?)?", re.I)
OBJECT = re.compile(r"\b(?:SO|IO|objekt|parcel[ay]|parc\.?|p\.?\s*č\.?|blok|k\.\s*ú\.)\s*[-:.]?\s*\d", re.I)


def clean(text):
    text = unicodedata.normalize("NFC", " ".join(str(text).split())).strip(" .,")
    if OBJECT.search(text):
        return text
    return LABEL.sub("", re.sub(r"^(?:adresa|obec|město)\s*:\s*", "", text, flags=re.I)).strip()


def valid(text):
    # A postal code, plan reference, or lone house number is not an address.
    core = POSTAL.sub("", text)
    return bool(4 <= len(text) <= 100 and not OBJECT.search(text)
                and re.search(r"[^\W\d_]{2}", core)
                and re.search(r"\b[1-9]\d{0,4}(?:/\d{1,4}[a-z]?)?\b", core, re.I))


@dataclass
class Query:
    text: str = ""
    sources: tuple = ()
    message: str = "Doplňte obec a číslo domu. Potom můžete adresu ověřit v ČÚZK."


def resolve(rows, *, supplied="", title=""):
    """Only join a number with one unique locality, never take the first competing address."""
    supplied = clean(supplied)
    if supplied and valid(supplied):
        return Query(supplied)
    conflict = Query(message="Podklady uvádějí různé adresy. Potvrďte obec a číslo domu.")
    if any(row["quality"] == "conflict" for row in rows):
        return conflict
    places, numbers, addresses = {}, {}, {}
    for row in rows:
        value = clean(row["value"])
        if NUMBER.fullmatch(value):
            numbers.setdefault(value.casefold(), row)
        elif valid(value):
            addresses.setdefault(value.casefold(), row)
        elif (re.fullmatch(r"[^\W\d_]+(?:[ -][^\W\d_]+){0,5}", value)
              and value.casefold() not in ("nevím", "neznámé", "neuvedeno", "bytový dům", "rodinný dům")):
            places.setdefault(value.casefold(), row)
    if len(places) > 1 or len(numbers) > 1 or len(addresses) > 1:
        return conflict
    place = next(iter(places.values()), None)
    number = next(iter(numbers.values()), None)
    address = next(iter(addresses.values()), None)
    if supplied and not NUMBER.fullmatch(supplied):
        return Query()
    if supplied and number and clean(number["value"]) != supplied:
        return conflict
    digits = supplied or (clean(number["value"]) if number else "")
    if address:
        candidate = clean(address["value"])
        if digits and not re.search(r"(?<![\d/])" + re.escape(digits) + r"\b", POSTAL.sub("", candidate), re.I):
            return conflict
        if place and not re.search(r"\b"+re.escape(clean(place["value"]))+r"\b", candidate, re.I):
            # A complete address naming another locality must not be joined to this one.
            if not re.fullmatch(r"[^,;:.!?\d]{2,55}\s+" + NUMBER.pattern, candidate, re.I):
                return conflict
            candidate += ", " + clean(place["value"])
        return Query(candidate, tuple(r for r in (address, place, number) if r))
    if place:
        city = clean(place["value"])
        if digits:
            return Query(city + " " + digits, (number, place) if number and not supplied else ())
        # A project title can assist the map search, but cannot certify a house number.
        street = re.fullmatch(r"(?:(?:BD|RD|Bytový dům|Rodinný dům)\s*[-–:]?\s+)?"
                              r"([^,;:.!?\d]{2,55}\s+" + NUMBER.pattern + r")", clean(title), re.I)
        pages = {(r["asset_id"],r["page"]) for r in rows if clean(r["value"]).casefold() == city.casefold()}
        if street and len(pages) >= 2 and valid(street[1]):
            return Query(street[1] + ", " + city)
    return Query()
