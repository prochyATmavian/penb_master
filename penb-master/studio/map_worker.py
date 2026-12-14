"""Fetch public ČÚZK data for one verified address, isolated from project storage."""

import base64
import io
import json
import math
import re
import sys
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image, ImageDraw
from shapely.geometry import Point, Polygon
from shapely.geometry.polygon import orient

from .addressing import POSTAL, clean, valid
from backend import location_search, penb_climate, penb_solar, site_context, store


def words(s):
    s = POSTAL.sub(r"\1\2", s)
    return set(
        re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKD", s.lower()).encode("ascii", "ignore").decode())
    )


def address_candidate(query):
    if not isinstance(query, str) or not 4 <= len(query) <= 100 or not re.search(r"\d", query):
        return None
    query = clean(query)
    if not valid(query):
        return None
    hits = [
        c
        for c in location_search.search(POSTAL.sub("", query).strip(" ,"))["candidates"]
        if c["attributes"].get("Type") == "AdresniMisto"
        and c["score"] == 100
        and words(query) <= words(c["address"])
        # A match only on the orientation number after "/" is not a house-number match.
        and all(re.search(r"(?<![\d/])" + re.escape(n) + r"\b", POSTAL.sub("", c["address"]), re.I)
                for n in re.findall(r"\b\d+(?:/\d+[a-z]?)?\b", POSTAL.sub("", query), re.I))
    ]
    return hits[0] if len(hits) == 1 else None


def direct_sun(rows, vectors, azimuth, profile):
    """Annual direct beam on a vertical facade. Diffuse and reflected radiation are separate."""
    offsets = np.arange(-90, 91, 15)
    if len(profile) != len(offsets):
        return None
    az = math.radians(azimuth)
    east, north, up = vectors[:, :, 0], vectors[:, :, 1], vectors[:, :, 2]
    incidence = np.maximum(0, east * math.sin(az) + north * math.cos(az)) * (up > 0)
    horizontal = np.maximum(up, 0).mean(axis=1)
    beam = np.array([r["beam_horizontal_w_m2"] for r in rows])
    normal = np.divide(beam, horizontal, out=np.zeros_like(horizontal), where=horizontal > 0)
    energy = normal[:, None] * incidence / 6000
    direction = (np.degrees(np.arctan2(east, north)) - azimuth + 180) % 360 - 180
    altitude = np.degrees(np.arcsin(np.clip(up, -1, 1)))
    clear = float(energy.sum())
    values = []
    for h in range(3):
        horizon = np.interp(direction, offsets, [ray["horizon_deg"][h] for ray in profile])
        values.append(round(float(energy[altitude > horizon].sum()), 1))
    return dict(
        unshaded_kwh_m2_year=round(clear, 1),
        shaded_kwh_m2_year=values,
        climate_sha256=penb_climate.EXPECTED_SHA256,
    )


def summarize(out, meta):
    """Report the outdoor horizon from facade midpoints in local true east/north metres."""
    buildings = site_context.parse_buildings((out / "buildings.gml").read_bytes())
    forward, inverse, lat, lon = site_context.frame(meta)
    rows = penb_climate.hourly()
    vectors = penb_solar.sun_vectors(rows, lat, lon)
    ox, oy = meta["origin"]["x"], meta["origin"]["y"]
    polygons = [
        (
            b,
            Polygon(
                [forward.transform(*v) for v in b["polygon"]],
                [[forward.transform(*v) for v in h] for h in b["holes"]],
            ),
        )
        for b in buildings
    ]
    target = [(b, p) for b, p in polygons if p.covers(Point(*forward.transform(ox, oy)))]
    if len(target) != 1 or target[0][0]["multipart_omitted"]:
        raise ValueError("Adresní bod nelze přiřadit k jedinému úplnému obrysu budovy.")
    building, poly = target[0]
    outline = orient(poly.simplify(0.18, preserve_topology=True), sign=1)
    ring = list(outline.exterior.coords)[:-1]
    terrain = site_context.grid(out, meta, "terrain")[-1]
    _, extent, _, _, surface = site_context.grid(out, meta, "surface")
    exclude = poly.buffer(2)
    facades = []
    for a, b in zip(ring, ring[1:] + ring[:1]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 2:
            continue
        azimuth = math.degrees(math.atan2(dy, -dx)) % 360
        x, y = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        origin_z = terrain(*inverse.transform(x, y))
        profile = []
        for offset in range(-90, 91, 15):
            angle = math.radians(azimuth + offset)
            elevations = []
            for distance in range(3, 81, 2):
                xx, yy = x + distance * math.sin(angle), y + distance * math.cos(angle)
                gx, gy = inverse.transform(xx, yy)
                if not (extent["xmin"] < gx < extent["xmax"] and extent["ymin"] < gy < extent["ymax"]):
                    break
                if not exclude.covers(Point(xx, yy)):
                    elevations.append((distance, surface(gx, gy) - origin_z))
            if elevations:
                profile.append(
                    dict(
                        azimuth_deg=round((azimuth + offset) % 360, 1),
                        range_m=elevations[-1][0],
                        horizon_deg=[
                            round(max(0, max(math.degrees(math.atan2(z - h, d)) for d, z in elevations)), 1)
                            for h in (1.5, 4.5, 7.5)
                        ],
                    )
                )
        facades.append(
            dict(
                edge=len(facades) + 1,
                azimuth_deg=round(azimuth, 1),
                length_m=round(length, 1),
                profile=profile,
                direct_sun=direct_sun(rows, vectors, azimuth, profile),
            )
        )
    points = lambda coords: [[round(x, 2), round(y, 2)] for x, y in coords]
    # Draw north-up in the same local metric frame used for azimuths.
    img = Image.new("RGB", (640, 640), "#f3f5f6")
    draw = ImageDraw.Draw(img)
    project = lambda coords: [(320 + x * 3, 320 - y * 3) for x, y in coords]
    for b, p in polygons:
        color = "#3472aa" if b["id"] == building["id"] else "#bdcbd3"
        draw.polygon(project(p.exterior.coords), fill=color, outline="#516677")
        for hole in p.interiors:
            draw.polygon(project(hole.coords), fill="#f3f5f6")
    draw.text((13, 10), "N ↑", fill="#183f5a")
    draw.line((16, 617, 76, 617), fill="#183f5a", width=3)
    draw.text((17, 598), "20 m", fill="#183f5a")
    raw = io.BytesIO()
    img.save(raw, format="PNG")
    return dict(
        building=building["id"],
        outline_en_m=points(ring),
        facades=facades,
        observer_heights_m=[1.5, 4.5, 7.5],
        map_png=base64.b64encode(raw.getvalue()).decode(),
        sources=[
            location_search.URL,
            site_context.WFS,
            meta["datasets"]["surface"]["service"],
            meta["datasets"]["terrain"]["service"],
        ],
        attribution="© ČÚZK, CC BY 4.0",
        fetched_at=meta["fetched_at"],
        sha256=meta["files_sha256"],
        limitations="Horizont překážek a vegetace v dosahu nejvýše 80 m od středu fasády. Vlastní dům je z výškového modelu vyloučen. Výšky pozorování jsou nad terénem. Vlastní přesahy, žaluzie, optické vlastnosti skla a sezónnost zeleně vyžadují další doklad.",
    )


def fetch(query):
    try:
        hit = address_candidate(query)
    except Exception as exc:
        print("address", type(exc).__name__, file=sys.stderr)
        return {"message": "Registr adres ČÚZK teď neodpověděl. Zkuste ověření znovu.", "status": "unavailable"}
    if not hit:
        return {"message": "ČÚZK nenašel jedinou přesnou shodu. Zkontrolujte obec, ulici a číslo domu.",
                "status": "unmatched"}
    result = dict(address=hit["address"], status="address_only")
    # Keep an exact RÚIAN match even if terrain, imagery, or the outline is unavailable.
    previous = store.DATA
    try:
        with TemporaryDirectory() as temp:
            store.DATA = Path(temp)
            meta = site_context.download(hit["latitude"], hit["longitude"], 100)
            out = site_context.folder(meta["bundle_id"])
            return dict(address=hit["address"], status="verified", **summarize(out, meta))
    except Exception as exc:
        print("geometry", type(exc).__name__, file=sys.stderr)
        return dict(result, message="Adresu jsme ověřili. Obrys domu nebo výšky okolí se nepodařilo načíst. Zkuste ověření znovu.")
    finally:
        store.DATA = previous


def main():
    try:
        # The worker may query only the fixed official services for a short address.
        query = json.loads(sys.stdin.buffer.readline(1024))
        result = fetch(query)
    except Exception as exc:
        print(type(exc).__name__, file=sys.stderr)
        result = {"message": "Mapový výřez ČÚZK se nepodařilo ověřit. Lze opakovat po kontrole adresy."}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
