"""Sum complete floor schedules once, preserving the locations of the original evidence."""

import math
import unicodedata
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


class Room(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    label: str = Field(min_length=1, max_length=100)
    area_m2: float = Field(gt=0, le=1e5)
    use: Literal["windowed", "other", "shaft"]


class Floor(BaseModel):
    model_config = ConfigDict(extra="forbid")
    storey: int = Field(ge=-20, le=200)
    rooms: list[Room] = Field(min_length=1, max_length=1000)


class DrawingPage(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    filename: str = Field(min_length=1, max_length=240)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    page: int = Field(ge=1)
    room_schedules: list[Floor] = Field(max_length=100)
    uniform_clear_height_m: float | None = Field(default=None, gt=0, le=20)


class ReviewedDrawings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    heated_storeys: list[int] = Field(min_length=1, max_length=220)
    pages: list[DrawingPage] = Field(min_length=1, max_length=200)

    def checked(self, evidence):
        originals = {(e["filename"], e["sha256"]): e.get("pages", 1) for e in evidence
                     if not e.get("sketch_original_id") and not e.get("studio_answers")}
        for p in self.pages:
            if p.page > originals.get((p.filename, p.sha256), 0):
                raise ValueError(f"Snímku nebo straně neodpovídá původní dokument: {p.filename}")
        data = self.model_dump()
        if not from_drawings(data["pages"], self.heated_storeys):
            raise ValueError("Soupis vyžaduje úplné a navzájem shodné tabulky pro všechna vytápěná podlaží.")
        return data


def from_drawings(pages, heated_storeys):
    """Use only full schedules covering exactly the confirmed heated storeys."""
    wanted = set(heated_storeys or [])
    if not wanted:
        return None
    floors = {}
    heights = {}
    for page in pages:
        source = f"{page['filename']} · str. {page['page']}"
        if page.get("uniform_clear_height_m") is not None:
            heights[source] = page["uniform_clear_height_m"]
        for raw in page.get("room_schedules", []):
            floor = Floor.model_validate(raw)
            if floor.storey not in wanted:
                continue
            # Different copies of the same table can vary in case, spaces and
            # Unicode composition. Keep room numbers, accents and punctuation.
            rooms = {unicodedata.normalize("NFC", " ".join(r.label.split()).casefold()): r
                     for r in floor.rooms}
            if "" in rooms or len(rooms) != len(floor.rooms):
                return None
            sizes = {k: (r.area_m2, r.use == "shaft") for k, r in rooms.items()}
            windowed = {k for k, r in rooms.items() if r.use == "windowed"}
            existing = floors.get(floor.storey)
            if existing is None:
                floors[floor.storey] = (sizes, windowed, [source])
            else:
                if existing[0] != sizes:
                    return None
                existing[1].intersection_update(windowed)
                existing[2].append(source)
    if floors.keys() != wanted:
        return None
    totals = []
    for level, (sizes, windowed, sources) in sorted(floors.items()):
        totals.append(dict(storey=level, sources=sorted(set(sources)), rooms=len(sizes),
                           net_m2=round(math.fsum(a for a, shaft in sizes.values() if not shaft), 4),
                           windowed_m2=round(math.fsum(sizes[k][0] for k in windowed), 4)))
    net = math.fsum(f["net_m2"] for f in totals)
    if not net:
        return None
    result = dict(floors=totals, net_floor_area_m2=net,
                  windowed_floor_fraction=math.fsum(f["windowed_m2"] for f in totals) / net)
    if heights and len(set(heights.values())) == 1:
        result.update(clear_height_m=next(iter(heights.values())), height_sources=sorted(heights))
    return result
