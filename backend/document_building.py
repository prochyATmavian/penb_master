"""Deterministic, evidence-linked massing and partitions from calibrated drawings.

No vision inference: an agent first reads the original pages and records traces,
dimension anchors, heights and uncertainties. This path does not fabricate scans
or turn a visual reconstruction into an approved thermal model.
"""
import math
import time
from typing import Literal
import numpy as np
from pydantic import Field, model_validator
from shapely.geometry import Polygon, LineString, Point, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from .models import Model, Room, Opening
from . import building_completion as mesh, store

ID = dict(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')


class Reference(Model):
    asset_id: str
    page: int = Field(ge=1)
    observation: str = Field(min_length=5, max_length=3000)
    uncertainty: str = Field(min_length=5, max_length=3000)
    basis: Literal['dimension', 'traced', 'inferred', 'assumed']


class Sheet(Reference):
    story: int | None = None
    id: str = Field(**ID)
    image_size: tuple[int, int]
    anchor: tuple[tuple[float, float], tuple[float, float]]
    length_m: float = Field(gt=0, le=1000)
    origin: tuple[float, float]
    # Input points are normalized full-page raster coordinates, never crops.
    rotation_deg: float = Field(default=0, ge=-360, le=360)

    @model_validator(mode='after')
    def calibrated(self):
        if min(self.image_size) < 10 or max(self.image_size) > 50000:
            raise ValueError('Neplatná velikost kalibračního obrazu.')
        for p in [*self.anchor, self.origin]:
            if any(not 0 <= v <= 1 for v in p):
                raise ValueError('Obrazové souřadnice musí být normalizované 0–1.')
        if np.linalg.norm((np.array(self.anchor[1])-self.anchor[0])*self.image_size) < 5:
            raise ValueError('Kalibrační body jsou příliš blízko.')
        return self


class Trace(Model):
    sheet_id: str
    points: list[tuple[float, float]] = Field(min_length=2, max_length=100)

    @model_validator(mode='after')
    def normalized(self):
        if any(not 0 <= v <= 1 for p in self.points for v in p):
            raise ValueError('Body výkresu musí být v rozsahu 0–1.')
        return self


class Aperture(Opening):
    label: str | None = Field(default=None,max_length=150)
    reference: Reference
    source_opening_id: str | None = Field(default=None,max_length=100)
    color: str | None = Field(default=None, pattern=r'^#[0-9a-fA-F]{6}$')
    representation: Literal['aperture','frame_envelope'] = 'aperture'
    shape: Literal['rectangular','circular'] = 'rectangular'
    display_anchor: Literal['centered','inside'] = 'centered'

    @model_validator(mode='after')
    def circular_dimensions(self):
        if self.shape=='circular' and abs(self.width-self.height)>1e-5:
            raise ValueError('Kruhový otvor vyžaduje stejný průměr v šířce a výšce.')
        return self


def aperture_profile(opening, base=0):
    """Actual physical cut in wall station/Z; never a bounding-box substitute."""
    if opening.shape=='circular':
        return Point(opening.offset+opening.width/2,base+opening.sill+opening.height/2).buffer(opening.width/2,quad_segs=32)
    return box(opening.offset,base+opening.sill,opening.offset+opening.width,base+opening.sill+opening.height)


class Block(Model):
    id: str = Field(**ID)
    name: str = Field(min_length=1, max_length=100)
    trace: Trace
    elevation: float = Field(ge=-20, le=100)
    height: float = Field(ge=.5, le=20)
    story: int
    floor_present: bool = True
    floor_thickness_m: float = Field(default=.12,ge=.01,le=2)
    vertical_access: Literal['ordinary','maintenance_only'] = Field(default='ordinary',exclude_if=lambda v:v=='ordinary')
    access_reference: Reference | None = Field(default=None,exclude_if=lambda v:v is None)
    reference: Reference
    openings: list[Aperture] = Field(default_factory=list, max_length=100)
    # Explicit roof, no default sedlová/12° as in the scan workflow.
    roof_kind: Literal['flat', 'gable', 'none']
    roof_reference: Reference
    roof_rise_m: float = Field(default=0, ge=0, le=15)
    roof_thickness_m: float = Field(default=.15, ge=.01, le=2)
    roof_attic_present: bool = True
    ridge_axis: Literal['x', 'y'] = 'y'
    wall_thickness_m: float = Field(default=.3, ge=.05, le=1.5)
    color: str = Field(default='#d4c7ac', pattern=r'^#[0-9a-fA-F]{6}$')
    color_reference: Reference | None = None
    roof_color: str | None = Field(default=None, pattern=r'^#[0-9a-fA-F]{6}$')
    roof_color_reference: Reference | None = None

    @model_validator(mode='after')
    def roof(self):
        if self.vertical_access=='maintenance_only' and self.access_reference is None:
            raise ValueError('Pouze údržbový přístup vyžaduje konkrétní podklad; neodstraňuje ani nedoplňuje skutečný prostup.')
        if (self.roof_kind == 'gable') != (self.roof_rise_m > 0):
            raise ValueError('Sedlová střecha vyžaduje kladné převýšení; jiný typ nulové.')
        return self


class Partition(Model):
    id: str = Field(**ID)
    block_id: str
    trace: Trace
    reference: Reference
    # Source plans include thin WC panels and short stepped jamb returns.
    # Keep their measured dimensions instead of inflating them to 50 mm.
    thickness_m: float = Field(default=.15, ge=.01, le=1)
    # Both values are relative to this partition's own block. An omitted
    # height extends from bottom_m to the block top, preserving old recipes.
    bottom_m: float = Field(default=0, ge=0)
    height_m: float | None = Field(default=None, gt=0)
    # A source door closure can span an open corridor without any opaque wall.
    # Measured leaf/clear height must not fabricate a lintel above such a host.
    material_present: bool = True
    openings: list[Aperture] = Field(default_factory=list, max_length=20)


def partition_height(part, block):
    height = block.height-part.bottom_m if part.height_m is None else part.height_m
    if (not math.isfinite(part.bottom_m) or part.bottom_m < 0
            or not math.isfinite(height) or height <= 0 or part.bottom_m+height > block.height):
        raise ValueError('Svislý rozsah příčky přesahuje vlastní blok: '+part.id)
    return height


class Rooflight(Model):
    id: str = Field(**ID)
    block_id: str
    trace: Trace
    reference: Reference
    rise_m: float | None = Field(default=None, gt=.05, le=3, exclude_if=lambda value: value is None)
    installation: Literal['flat_projected', 'roof_plane'] = Field(
        default='flat_projected', exclude_if=lambda value: value == 'flat_projected')

    @model_validator(mode='after')
    def rooflight_rise(self):
        if self.installation == 'flat_projected' and self.rise_m is None:
            raise ValueError('Plochý promítnutý světlík vyžaduje výšku krytu.')
        return self


class VisualDetail(Model):
    """Evidence-linked visual cuboid; never creates a room or thermal boundary."""
    id: str = Field(**ID)
    name: str = Field(min_length=1, max_length=200)
    block_id: str
    kind: Literal['frame', 'panel', 'slab'] = 'frame'
    host_opening_id: str | None = None
    center: tuple[float, float, float]
    size: tuple[float, float, float]
    rotation_deg: tuple[float, float, float] = (0, 0, 0)
    color: str = Field(pattern=r'^#[0-9a-fA-F]{6}$')
    reference: Reference

    @model_validator(mode='after')
    def bounded(self):
        if any(not 0 < v <= 100 for v in self.size) or any(abs(v) > 1000 for v in self.center):
            raise ValueError('Neplatné rozměry nebo poloha vizuálního detailu.')
        if any(abs(v) > 360 for v in self.rotation_deg):
            raise ValueError('Neplatné natočení vizuálního detailu.')
        return self


class DrawingFlight(Model):
    trace: Trace  # directed centreline on the reviewed source sheet
    width_m: float = Field(gt=.3,le=5)
    risers: int = Field(ge=3,le=40)
    start_fraction: float = Field(ge=0,lt=1)
    end_fraction: float = Field(gt=0,le=1)


class DrawingLanding(Model):
    trace: Trace
    fraction: float = Field(ge=0,le=1)


class StairThermalConnection(Model):
    lower_cell_id:str
    upper_cell_id:str
    mixing_ach:float=Field(ge=0,le=10)
    mixing_basis:Literal['estimated']='estimated'
    exchange_group_id:str|None=Field(default=None,**{k:v for k,v in ID.items() if k!='min_length'},exclude_if=lambda v:v is None)
    note:str=Field(min_length=30,max_length=3000)
    air_opening:Trace|None=None
    air_openings:list[Trace]=Field(default_factory=list,max_length=20)
    air_reference:Reference|None=None
    sealed_lower_cell_ids:list[str]=Field(default_factory=list,max_length=30)

    @model_validator(mode='after')
    def reviewed_air_region(self):
        if self.air_opening and self.air_openings:raise ValueError('Použijte jediný průřez nebo seznam oddělených částí, nikoli obojí.')
        if bool(self.air_opening or self.air_openings)!=bool(self.air_reference):raise ValueError('Samostatný vzduchový průřez vyžaduje trasování i konkrétní zdroj a nejistotu.')
        if self.sealed_lower_cell_ids and not (self.air_opening or self.air_openings):raise ValueError('Uzavřené sousední buňky vyžadují výslovný vzduchový průřez.')
        if len(set(self.sealed_lower_cell_ids))!=len(self.sealed_lower_cell_ids):raise ValueError('Duplicitní uzavřená buňka schodiště.')
        return self

class DrawingStair(Model):
    id: str = Field(**ID)
    name: str = Field(min_length=3,max_length=150)
    lower_block_id: str
    upper_block_id: str
    lower_start_m: float = Field(default=0,ge=0,le=20)
    external: bool = False
    destination: Literal['floor','roof'] = 'floor'
    flights: list[DrawingFlight] = Field(min_length=1,max_length=8)
    landings: list[DrawingLanding] = Field(default_factory=list,max_length=7)
    upper_opening: Trace
    reference: Reference
    level_reference: Reference
    dimension_note: str = Field(min_length=15,max_length=3000)
    thermal_connection:StairThermalConnection|None=None


class DrawingLabel(Model):
    block_id: str
    sheet_id: str
    point: tuple[float,float]
    name: str = Field(min_length=1,max_length=100)
    outline: Trace | None = None
    holes: list[Trace] = Field(default_factory=list,max_length=50)
    reference: Reference | None = None


class FloorReview(Model):
    story: int
    sheet_id: str
    note: str = Field(min_length=15,max_length=3000)
    coverage: Literal['partial','complete']
    missing: list[str] = Field(default_factory=list,max_length=50)


class OpenInterface(Model):
    id: str = Field(**ID)
    block_ids: tuple[str,str]
    trace: Trace
    elevation: float = Field(ge=-1000,le=1000)
    height: float = Field(gt=0,le=100)
    reference: Reference


class Recipe(Model):
    address: str = Field(min_length=5, max_length=500)
    state_date: str = Field(min_length=4, max_length=100)
    scope: str = Field(min_length=10, max_length=3000)
    sheets: list[Sheet] = Field(min_length=1, max_length=30)
    blocks: list[Block] = Field(min_length=1, max_length=20)
    # Detailed multi-storey source polygons include stepped jambs and thin
    # panels. Keep them rather than deleting geometry to fit a small recipe.
    partitions: list[Partition] = Field(default_factory=list, max_length=1200)
    rooflights: list[Rooflight] = Field(default_factory=list, max_length=100)
    visual_details: list[VisualDetail] = Field(default_factory=list, max_length=1000)
    stairs: list[DrawingStair] = Field(default_factory=list,max_length=30)
    room_labels: list[DrawingLabel] = Field(default_factory=list,max_length=300)
    floor_reviews: list[FloorReview] = Field(default_factory=list,max_length=30)
    opening_inventory: dict[str,float] = Field(default_factory=dict)
    open_interfaces: list[OpenInterface] = Field(default_factory=list,max_length=100)
    warnings: list[str] = Field(min_length=1, max_length=100)
    reviewed_by: str = 'Codex'


class Request(Model):
    revision: int
    recipe: Recipe


def points(trace, sheets):
    s = sheets[trace.sheet_id]
    scale = s.length_m / np.linalg.norm((np.array(s.anchor[1])-s.anchor[0])*s.image_size)
    xy = (np.asarray(trace.points)-s.origin)*s.image_size*[scale, -scale]
    theta = math.radians(s.rotation_deg)
    xy = xy @ np.array([[math.cos(theta), math.sin(theta)], [-math.sin(theta), math.cos(theta)]])
    return np.round(xy, 6).tolist()


def exposed_block_tops(recipe, polys):
    """Top regions not covered by a block starting at this level.

    An upper air volume covers the lower block too: floor_present=False
    must not create a false roof across a double-height hall.
    """
    return {b.id: polys[b.id].difference(unary_union([
        polys[o.id] for o in recipe.blocks
        if o.id != b.id and abs(o.elevation-b.elevation-b.height) < .3
    ])) for b in recipe.blocks}


def roof_plane_profile(block, polygon):
    """Use the same drawing dimensions for the visual and analytical gable."""
    axis = 0 if block.ridge_axis == 'y' else 1
    bounds = polygon.bounds
    lo, hi = bounds[axis], bounds[axis+2]
    span = hi-lo
    eave = block.elevation+block.height
    slope = 2*block.roof_rise_m/span
    ridge = eave+block.roof_rise_m
    return dict(version=1, kind='symmetric-gable', source_room_id=block.id,
        axis=[1,0] if axis == 0 else [0,1], center=(lo+hi)/2, span_m=span,
        eave_z=eave, ridge_z=ridge, ceiling_z=ridge, slope=slope, pitch_deg=math.degrees(math.atan(slope)),
        attic_boundary='equivalent_roof', ridge_method='Calibrated footprint and declared gable rise.',
        source_reference=block.roof_reference.model_dump(), uncertainty=block.roof_reference.uncertainty)


def references(recipe):
    yield from recipe.sheets
    for interface in recipe.open_interfaces:yield interface.reference
    for b in recipe.blocks:
        yield b.reference
        yield b.roof_reference
        if b.color_reference: yield b.color_reference
        if b.roof_color_reference: yield b.roof_color_reference
        if b.access_reference: yield b.access_reference
        for o in b.openings: yield o.reference
    for p in recipe.partitions:
        yield p.reference
        for o in p.openings: yield o.reference
    for label in recipe.room_labels:
        if label.reference:yield label.reference
    for p in recipe.rooflights: yield p.reference
    for p in recipe.visual_details: yield p.reference
    for p in recipe.stairs:
        yield p.reference
        yield p.level_reference
        if p.thermal_connection and p.thermal_connection.air_reference:yield p.thermal_connection.air_reference


def gable_end_profile(block, polygon, a, b):
    """Vertical gable above the eave, in wall station and absolute Z."""
    axis=0 if block.ridge_axis=='y' else 1
    if abs(a[1-axis]-b[1-axis])>1e-6 or abs(a[axis]-b[axis])<1e-6:
        return Polygon()
    lo,hi=polygon.bounds[axis],polygon.bounds[axis+2]
    mid=(lo+hi)/2
    top=block.elevation+block.height
    length=math.dist(a,b)
    def height(p):
        return top+block.roof_rise_m*(1-abs((p[axis]-mid)/((hi-lo)/2)))
    upper=[(0,height(a)),(length,height(b))]
    if min(a[axis],b[axis])<mid<max(a[axis],b[axis]):
        upper.insert(1,(length*(mid-a[axis])/(b[axis]-a[axis]),top+block.roof_rise_m))
    return Polygon([(0,top),(length,top),*reversed(upper)])


def prepare(doc, recipe):
    """Validate every source/page, trace, overlap and opening before mutation."""
    sheets = {s.id: s for s in recipe.sheets}
    if len(sheets) != len(recipe.sheets): raise ValueError('Duplicitní ID výkresu.')
    evidence = {e['id']: e for e in doc.evidence if not e.get('generated')}
    for ref in references(recipe):
        e = evidence.get(ref.asset_id)
        if not e or not 1 <= ref.page <= (e.get('pages') or 1):
            raise ValueError('Zdroj nebo strana dokumentace neexistuje.')
    ids = [b.id for b in recipe.blocks]+[p.id for p in recipe.partitions]+[p.id for p in recipe.rooflights]+[p.id for p in recipe.visual_details]+[p.id for p in recipe.stairs]+[p.id for p in recipe.open_interfaces]
    if len(set(ids)) != len(ids): raise ValueError('Duplicitní ID části modelu.')
    opening_ids = [o.id for b in [*recipe.blocks, *recipe.partitions] for o in b.openings]
    if len(set(opening_ids)) != len(opening_ids): raise ValueError('Duplicitní ID otvoru.')
    if set(opening_ids) & set(ids): raise ValueError('ID otvoru koliduje s částí modelu.')
    areas={}
    for host in [*recipe.blocks,*recipe.partitions]:
        for o in host.openings:
            key=o.source_opening_id or o.id;areas[key]=areas.get(key,0.)+aperture_profile(o).area
    for key,expected in recipe.opening_inventory.items():
        if not math.isfinite(expected) or expected<=0 or abs(areas.get(key,0.)-expected)>.001:
            raise ValueError('Inventář otvorů nesouhlasí s úplnou plochou zdrojového otvoru: '+key)
    for detail in recipe.visual_details:
        if detail.block_id not in {b.id for b in recipe.blocks}: raise ValueError('Neznámý blok detailu.')
        if detail.host_opening_id:
            hosts={o.id:(b.id if isinstance(b,Block) else b.block_id) for b in [*recipe.blocks,*recipe.partitions] for o in b.openings}
            if detail.kind!='frame' or hosts.get(detail.host_opening_id)!=detail.block_id:
                raise ValueError('Rám musí odkazovat na skutečný otvor vlastního bloku.')
    polys = {}
    for b in recipe.blocks:
        if b.trace.sheet_id not in sheets: raise ValueError('Neznámý výkres.')
        check_trace_reference(b.trace,b.reference,sheets,b.story)
        raw = Polygon(points(b.trace, sheets))
        if not raw.is_valid or raw.area < .1: raise ValueError('Neplatný obrys části '+b.id)
        # Canonical CCW direction and start; openings refer to this metric ring.
        p = orient(raw, sign=1)
        if not raw.exterior.is_ccw: raise ValueError('Obrys musí být v metrickém XY proti směru hodin.')
        polys[b.id] = p
        xy=list(p.exterior.coords)[:-1]
        for o in b.openings:
            if o.representation!='aperture':raise ValueError('Obálka rámu vyžaduje prázdného hostitele, nesmí vyříznout neověřený otvor ve zdi.')
            above_eave=o.sill+o.height>b.height+1e-5
            if not above_eave or b.roof_kind!='gable' or b.roof_attic_present:
                check_opening(o,xy,b.height)
                continue
            check_opening(o,xy,b.height+b.roof_rise_m)
            a,c=xy[o.wall],xy[(o.wall+1)%len(xy)]
            gable=gable_end_profile(b,p,a,c)
            profile=box(0,b.elevation,math.dist(a,c),b.elevation+b.height).union(gable)
            if not profile.buffer(1e-5).covers(aperture_profile(o,b.elevation)):
                raise ValueError('Otvor přesahuje šikmou hranu štítu: '+o.id)
    for i, b in enumerate(recipe.blocks):
        for c in recipe.blocks[i+1:]:
            overlap_z = min(b.elevation+b.height, c.elevation+c.height)-max(b.elevation, c.elevation)
            if overlap_z > 1e-5 and polys[b.id].intersection(polys[c.id]).area > 1e-4:
                raise ValueError('Objemové bloky se překrývají: '+b.id+', '+c.id)
    for interface in recipe.open_interfaces:
        if len(set(interface.block_ids))!=2 or any(id not in polys for id in interface.block_ids):raise ValueError('Otevřený styk vyžaduje dva různé známé bloky.')
        if interface.trace.sheet_id not in sheets:raise ValueError('Neznámý výkres otevřeného styku.')
        blocks=[next(b for b in recipe.blocks if b.id==id) for id in interface.block_ids]
        check_trace_reference(interface.trace,interface.reference,sheets,blocks[0].story)
        xy=points(interface.trace,sheets)
        if len(xy)!=2:raise ValueError('Otevřený styk vyžaduje úsečku.')
        line=LineString(xy);shared=polys[blocks[0].id].boundary.intersection(polys[blocks[1].id].boundary)
        if line.length<.1 or not shared.buffer(.002).covers(line):raise ValueError('Otevřený styk neleží na společné hranici bloků.')
        low=max(b.elevation for b in blocks);high=min(b.elevation+b.height for b in blocks)
        if interface.elevation<low-.002 or interface.elevation+interface.height>high+.002:raise ValueError('Výška otevřeného styku přesahuje společný kontakt bloků.')
    for part in recipe.partitions:
        if part.block_id not in polys or part.trace.sheet_id not in sheets: raise ValueError('Neznámý blok/výkres příčky.')
        xy = points(part.trace, sheets)
        if len(xy) != 2 or LineString(xy).length < .01: raise ValueError('Příčka vyžaduje dva různé body vzdálené alespoň 10 mm.')
        if not polys[part.block_id].buffer(.05).covers(LineString(xy)): raise ValueError('Příčka leží mimo svůj blok: '+part.id)
        block = next(b for b in recipe.blocks if b.id == part.block_id)
        check_trace_reference(part.trace,part.reference,sheets,block.story)
        height = partition_height(part, block)
        for o in part.openings:
            if o.wall != 0: raise ValueError('Otvor příčky musí mít wall=0.')
            if o.representation=='frame_envelope' and part.material_present:raise ValueError('Obálka rámu nesmí vyříznout neověřený otvor ve zdi.')
            # Aperture sill is relative to the segment base, not the block floor.
            check_opening(o, xy, height)
    sloping_hosts={light.block_id for light in recipe.rooflights if light.installation=='roof_plane'}
    if sloping_hosts:
        highest=max(b.elevation for b in recipe.blocks)
        top={b.id for b in recipe.blocks if b.elevation==highest}
        if len(sloping_hosts)!=1 or sloping_hosts!=top:
            raise ValueError('Šikmý světlík vyžaduje jediný analytický střešní blok v nejvyšší úrovni.')
        exposed=exposed_block_tops(recipe,polys)
    for light in recipe.rooflights:
        if light.block_id not in polys or light.trace.sheet_id not in sheets: raise ValueError('Neznámý blok/výkres světlíku.')
        b = next(b for b in recipe.blocks if b.id == light.block_id)
        p = Polygon(points(light.trace, sheets))
        if light.installation=='flat_projected':
            if b.roof_kind != 'flat' or not p.is_valid or not polys[b.id].covers(p):
                raise ValueError('Světlík vyžaduje platný obrys na ploché střeše.')
        else:
            check_trace_reference(light.trace,light.reference,sheets,b.story)
            if (b.roof_kind!='gable' or b.roof_attic_present or not p.is_valid or p.area<=0
                    or not exposed[b.id].covers(p)):
                raise ValueError('Šikmý světlík vyžaduje platný obrys na odkryté sedlové střeše bez půdy.')
            profile=roof_plane_profile(b,polys[b.id])
            axis=profile['axis'].index(1)
            if p.bounds[axis]<profile['center']<p.bounds[axis+2]:
                raise ValueError('Šikmý světlík musí ležet v jedné rovině střechy a nesmí překračovat hřeben.')
    from .drawing_stairs import validate as validate_stairs
    validate_stairs(recipe,sheets,polys)
    for label in recipe.room_labels:
        if label.block_id not in polys or label.sheet_id not in sheets or any(not 0<=v<=1 for v in label.point):raise ValueError('Neplatná popiska místnosti.')
        from shapely.geometry import Point
        if not polys[label.block_id].buffer(.05).covers(Point(points(Trace(sheet_id=label.sheet_id,points=[label.point,label.point]),sheets)[0])):raise ValueError('Popiska leží mimo svůj blok: '+label.name)
        if label.outline:
            if label.reference is None:raise ValueError('Obrys místnosti vyžaduje zdroj a původ odvození.')
            if any(t.sheet_id not in sheets for t in [label.outline,*label.holes]):raise ValueError('Obrys místnosti používá neznámý výkres.')
            block=next(b for b in recipe.blocks if b.id==label.block_id)
            check_trace_reference(label.outline,label.reference,sheets,block.story)
            for hole in label.holes:check_trace_reference(hole,label.reference,sheets,block.story)
            region=Polygon(points(label.outline,sheets),[points(h,sheets) for h in label.holes])
            seed=Point(points(Trace(sheet_id=label.sheet_id,points=[label.point,label.point]),sheets)[0])
            if not region.is_valid or region.area<.1 or not polys[label.block_id].buffer(.00001).covers(region) or not region.covers(seed):raise ValueError('Neplatný odvozený obrys místnosti: '+label.name)
    for review in recipe.floor_reviews:
        if review.sheet_id not in sheets or sheets[review.sheet_id].story!=review.story:raise ValueError('Přezkum patra neodpovídá podlaží listu.')
    return sheets, polys


def check_trace_reference(trace,reference,sheets,story):
    sheet=sheets[trace.sheet_id]
    if sheet.story is not None and sheet.story!=story:raise ValueError('Trasování používá výkres jiného podlaží.')
    if (reference.asset_id,reference.page)!=(sheet.asset_id,sheet.page) and reference.basis not in ('assumed','inferred'):
        raise ValueError('Zdroj trasování a reference se liší; převzatou geometrii označte jako odhad.')


def check_opening(o, xy, height):
    if o.wall >= len(xy): raise ValueError('Otvor odkazuje na neexistující hranu.')
    length = math.dist(xy[o.wall], xy[(o.wall+1) % len(xy)])
    if o.offset+o.width > length+1e-5 or o.sill+o.height > height+1e-5:
        raise ValueError('Otvor přesahuje stěnu: '+o.id)


def save(doc, recipe):
    sheets, polys = prepare(doc, recipe)
    draft = doc.model_copy(deep=True)
    sloping_hosts={light.block_id for light in recipe.rooflights if light.installation=='roof_plane'}
    draft.rooms = [Room(id=b.id, name=b.name, polygon=list(polys[b.id].exterior.coords)[:-1],
                        height=b.height, elevation=b.elevation, story=b.story, origin='documents',
                        roof_uncapped=b.id in sloping_hosts,
                        openings=[Opening.model_validate(o.model_dump(exclude={'reference','color','source_opening_id','label','representation','shape','display_anchor'}))
                                  for o in b.openings if o.sill+o.height<=b.height+1e-5],
                        source_ids=list(dict.fromkeys([b.reference.asset_id, sheets[b.trace.sheet_id].asset_id])),
                        notes=[b.reference.observation, 'Nejistota: '+b.reference.uncertainty,
                               'Agregovaný geometrický blok, nikoli samostatně ověřená tepelná zóna.']) for b in recipe.blocks]
    sources = {r.asset_id: next(e['sha256'] for e in doc.evidence if e['id'] == r.asset_id) for r in references(recipe)}
    draft.reconstruction = dict(method='document-building', source_ids=list(sources), warnings=recipe.warnings,
                                document_recipe=dict(parameters=recipe.model_dump(), sources=sources,
                                                     geometry_hash=mesh.geometry_hash(draft), created=store.now()))
    # Retain immutable source work and diagnostic history. Their own signatures
    # still determine freshness after a rebuild; copying does not approve them.
    for key in ('evidence_review','public_source_review','public_geodata',
                'drawing_links','drawing_workspace','diagnostic_audit'):
        if (doc.reconstruction or {}).get(key):draft.reconstruction[key]=doc.reconstruction[key]
    draft.building = None
    draft.site_context = None
    draft.thermal_zones = None
    draft.zoning = None
    draft.thermal_roof = None
    if sloping_hosts:
        from . import roof_geometry
        block=next(b for b in recipe.blocks if b.id in sloping_hosts)
        draft.thermal_roof=dict(roof_plane_profile(block,polys[block.id]),source_signature=roof_geometry.signature(draft))
    draft.plan_repair = None
    draft.approved_revision = None
    return draft


def status(doc):
    recipe = (doc.reconstruction or {}).get('document_recipe')
    hashes = {e['id']: e['sha256'] for e in doc.evidence}
    ready = bool(recipe and recipe['geometry_hash'] == mesh.geometry_hash(doc)
                 and all(hashes.get(k) == v for k, v in recipe['sources'].items()))
    current = bool(ready and doc.building and doc.building['status'] == 'draft'
                   and doc.building['recipe_signature'] == mesh.stamp(recipe))
    return dict(revision=doc.revision, recipe=recipe, recipe_current=ready, building_current=current,
                parts=[{k:p[k] for k in ('id', 'kind', 'name')} for p in (doc.building or {}).get('parts', [])],
                bindings=[], building=doc.building, ai_provider='Codex · posouzené výkresy',
                message='Rekonstrukce z kalibrovaných výkresů; označené nejistoty, bez schválení pro výpočet.')


def build(doc):
    started = time.perf_counter()
    if not status(doc)['recipe_current']: raise ValueError('Recept z výkresů je zastaralý; znovu posuďte geometrii a zdroje.')
    saved = doc.reconstruction['document_recipe']
    recipe = Recipe.model_validate(saved['parameters'])
    sheets, polys = prepare(doc, recipe)
    from .drawing_stairs import compile as compile_stairs, audit as stair_audit
    stair_parts,stair_holes,connections=compile_stairs(recipe,sheets,polys)
    exposed_tops=exposed_block_tops(recipe,polys)
    parts, apertures, envelopes = [], [], []

    def add(pid, name, kind, poly, low, high, block, ref, color, mapper=None, details=None):
        if poly.is_empty or poly.area < 1e-7: return
        vv, ff = mesh.mesh_from_polygon(poly, low, high, mapper)
        audit = mesh.closure(np.asarray(vv), ff)
        if audit['boundary_edges'] or audit['nonmanifold_edges']: raise ValueError('Neuzavřená konstrukce '+pid)
        style_ref = block.color_reference if kind == 'facade' else block.roof_color_reference if kind == 'roof' else None
        metadata = dict(reference=ref.model_dump(), **(details or {}))
        source_ids = [ref.asset_id]
        if style_ref:
            metadata['appearance_reference'] = style_ref.model_dump()
            source_ids = list(dict.fromkeys([*source_ids, style_ref.asset_id]))
        parts.append(dict(id=pid, name=name, kind=kind, vertices=vv, faces=ff,
                          source_ids=source_ids, provenance=ref.basis, room_ids=[block.id],
                          color=color, details=metadata, closure=audit))

    def wall(pid, name, kind, a, b, block, ref, thickness, openings, color, covered=None, material_present=True,
             bottom_m=0, height_m=None):
        a, b = np.array(a), np.array(b)
        length = float(np.linalg.norm(b-a)); axis = (b-a)/length; normal = np.array([-axis[1], axis[0]])
        height = block.height if height_m is None else height_m
        base = block.elevation+bottom_m
        partial = bottom_m != 0 or height != block.height
        span_details = (dict(partition_bottom_m=bottom_m, partition_height_m=height,
                             block_elevation_m=block.elevation, partition_base_elevation_m=base,
                             partition_top_elevation_m=base+height, vertical_span_relative_to='block_elevation',
                             aperture_sill_reference='partition_base', partial_height=True,
                             thermal_span_supported=False, energy_applied=False)
                        if partial else {})
        profile = box(0, base, length, base+height)
        if covered is not None: profile = profile.difference(covered)
        for o in openings:
            cut = aperture_profile(o,base)
            above_eave=kind=='facade' and o.sill+o.height>block.height+1e-5
            display_depth=min(.036,thickness) if o.display_anchor=='inside' else .036
            # Contact with a neighbouring block is never silently replaced by exterior glazing.
            if covered is not None and covered.intersection(cut).area > .001:
                raise ValueError('Otvor zasahuje do sousedního bloku: '+o.id)
            if o.representation=='aperture':profile = profile.difference(cut)
            mapper = lambda x,z,d: [*(a+axis*x+normal*d), z]
            opening_details = dict(width_m=o.width, height_m=o.height,source_opening_id=o.source_opening_id or o.id,
                                   shape=o.shape,physical_area_m2=cut.area,
                                   analytical_shape_supported=o.shape=='rectangular' and not above_eave,
                                   representation=o.representation,source_kind=o.kind,
                                   display_depth_m=display_depth,display_depth_is_measured=False,
                                   display_anchor=o.display_anchor,
                                   **(dict(visual_only=True,energy_applied=False,
                                           meaning='Measured outer frame envelope; no masonry aperture, clear passage or measured depth.')
                                      if o.representation=='frame_envelope' else {}))
            opening_details.update(span_details)
            if above_eave:
                opening_details.update(requires_thermal_zone=True,energy_applied=False,
                    meaning='Fyzický otvor ve štítu. Energetické přiřazení vyžaduje prostor pod šikmou střechou.')
            add(o.id, o.label or ('Okno ' if o.kind=='window' else 'Dveře ')+o.id, o.kind if o.representation=='aperture' else 'frame', cut, 0 if o.display_anchor=='inside' else -.018, display_depth if o.display_anchor=='inside' else .018,
                block, o.reference, o.color or ('#78a7b6' if o.kind=='window' else '#987653'), mapper,
                opening_details)
            if o.representation=='aperture' and not above_eave:
                apertures.append(dict(id=o.id, kind=o.kind, room_id=block.id, source_ids=[o.reference.asset_id],source_opening_id=o.source_opening_id or o.id))
        mapper = lambda x,z,d: [*(a+axis*x+normal*d), z]
        if material_present:
            add(pid, name, kind, profile, 0, thickness, block, ref, color, mapper, span_details or None)

    for b in recipe.blocks:
        p = polys[b.id]; xy = list(p.exterior.coords)[:-1]; top = b.elevation+b.height
        vv, ff = mesh.mesh_from_polygon(p, b.elevation, top)
        envelopes.append(mesh.closure(np.asarray(vv), ff))
        floor=p.difference(stair_holes.get(b.id,Polygon())) if b.floor_present else Polygon()
        add(b.id+'-floor', b.name+' · podlaha', 'slab', floor, b.elevation-b.floor_thickness_m, b.elevation, b, b.reference, '#adafa5',details=dict(stair_opening_area_m2=p.area-floor.area,thickness_m=b.floor_thickness_m))
        for i, (a,c) in enumerate(zip(xy, xy[1:]+xy[:1])):
            line = LineString([a,c]); cuts=[]
            # Remove only vertical shared contacts. Different top heights stay visible.
            for other in recipe.blocks:
                if other.id == b.id: continue
                common = line.intersection(polys[other.id].boundary)
                geoms = list(common.geoms) if hasattr(common,'geoms') else [common]
                for g in geoms:
                    if g.geom_type != 'LineString' or g.length < 1e-5: continue
                    lo,hi=sorted([line.project(g.boundary.geoms[j]) for j in (0,1)])
                    z0=max(b.elevation, other.elevation);z1=min(top,other.elevation+other.height)
                    if z1>z0:cuts.append(box(lo,z0,hi,z1))
            wall(f'{b.id}-wall-{i}', b.name+f' · obvod {i+1}', 'facade', a,c,b,b.reference,b.wall_thickness_m,
                 [o for o in b.openings if o.wall==i],b.color,unary_union(cuts) if cuts else None)
        roof = exposed_tops[b.id]
        roof = roof.difference(stair_holes.get('roof:'+b.id,Polygon()))
        lights=[l for l in recipe.rooflights if l.block_id==b.id]
        for light in lights: roof=roof.difference(Polygon(points(light.trace,sheets)))
        if b.roof_kind=='flat':
            add(b.id+'-roof', b.name+' · ploché zastřešení', 'roof', roof, top, top+b.roof_thickness_m,b,b.roof_reference,b.roof_color or '#717a73')
        elif b.roof_kind=='gable':
            # Explicit ridge; split the surface so triangulation cannot flatten it.
            from shapely.ops import split
            axis=0 if b.ridge_axis=='y' else 1
            bounds=p.bounds;lo,hi=(bounds[axis],bounds[axis+2]);mid=(lo+hi)/2
            cutter=LineString([(mid,-10000),(mid,10000)]) if axis==0 else LineString([(-10000,mid),(10000,mid)])
            z=lambda x,y:top+b.roof_rise_m*(1-abs(([x,y][axis]-mid)/((hi-lo)/2)))
            for j,region in enumerate(split(roof,cutter).geoms):
                add(b.id+f'-roof-{j}',b.name+' · sedlové zastřešení','roof',region,z,lambda x,y:z(x,y)+b.roof_thickness_m,b,b.roof_reference,b.roof_color or '#866e5c')
            # Gable ends are an explicit attic mass, excluded from the block volume.
            for j,region in enumerate(split(p,cutter).geoms):
                if b.roof_attic_present:
                    add(b.id+f'-attic-{j}',b.name+' · půdní prostor (odhad)','facade',region,top,lambda x,y:z(x,y)+.001,b,b.roof_reference,b.color)
            if not b.roof_attic_present:
                # Occupied sloping ceiling: retain the air below the roof and
                # close only the vertical gable ends with thin wall material.
                for i,(aa,cc) in enumerate(zip(xy,xy[1:]+xy[:1])):
                    profile=gable_end_profile(b,p,aa,cc)
                    if profile.area<1e-8:continue
                    a,c=np.asarray(aa),np.asarray(cc);direction=(c-a)/np.linalg.norm(c-a);normal=np.array([-direction[1],direction[0]])
                    profile=profile.difference(unary_union([aperture_profile(o,b.elevation) for o in b.openings if o.wall==i]))
                    mapper=lambda x,zz,d,aa=a,dd=direction,nn=normal:[*(aa+dd*x+nn*d),zz]
                    add(b.id+f'-gable-end-{i}',b.name+' · štít pod šikmým stropem','facade',profile,0,b.wall_thickness_m,b,b.roof_reference,b.color,mapper,
                        dict(occupied_sloping_ceiling=True,energy_applied=False))
        for light in lights:
            lp=Polygon(points(light.trace,sheets))
            if light.installation=='roof_plane':
                from . import roof_geometry
                profile=roof_plane_profile(b,p)
                pane_height=lambda x,y:roof_geometry.height(profile,[x,y],False)
                display_rise=light.rise_m or b.roof_thickness_m
                add(light.id,'Světlík v rovině střechy','window',lp,pane_height,
                    lambda x,y:pane_height(x,y)+display_rise,b,light.reference,'#8ab5bd',
                    details=dict(shape='coplanar roof opening', tilt_deg=profile['pitch_deg'],
                        projected_area_m2=lp.area, physical_area_m2=lp.area*math.hypot(1,profile['slope']),
                        display_rise_m=display_rise,display_rise_affects_analytical_opening=False))
            else:
                add(light.id,'Světlík · aproximace obdélníkovým objemem','window',lp,top,top+light.rise_m,b,light.reference,'#8ab5bd',details=dict(shape='box approximation; actual curved cover not measured'))
    lookup={b.id:b for b in recipe.blocks}
    for part in recipe.partitions:
        a,b=points(part.trace,sheets)
        block=lookup[part.block_id]
        wall(part.id,'Příčka · '+part.id,'partition',a,b,block,part.reference,part.thickness_m,part.openings,'#dcd5c5',material_present=part.material_present,
             bottom_m=part.bottom_m,height_m=partition_height(part,block))
    for detail in recipe.visual_details:
        sx, sy, sz = detail.size
        vv, ff = mesh.mesh_from_polygon(box(-sx/2, -sy/2, sx/2, sy/2), -sz/2, sz/2)
        rx, ry, rz = map(math.radians, detail.rotation_deg)
        cx, cy, cz = math.cos(rx), math.cos(ry), math.cos(rz)
        ax, ay, az = math.sin(rx), math.sin(ry), math.sin(rz)
        rotation = np.array([[cz,-az,0],[az,cz,0],[0,0,1]]) @ np.array([[cy,0,ay],[0,1,0],[-ay,0,cy]]) @ np.array([[1,0,0],[0,cx,-ax],[0,ax,cx]])
        vv = (np.asarray(vv) @ rotation.T + detail.center).tolist()
        audit = mesh.closure(np.asarray(vv), ff)
        if audit['boundary_edges'] or audit['nonmanifold_edges']: raise ValueError('Neuzavřený vizuální detail.')
        parts.append(dict(id=detail.id,name=detail.name,kind=detail.kind,vertices=vv,faces=ff,
            source_ids=[detail.reference.asset_id],provenance=detail.reference.basis,room_ids=[detail.block_id],
            color=detail.color,details=dict(reference=detail.reference.model_dump(),visual_only=True,
                **({'host_opening_id':detail.host_opening_id} if detail.host_opening_id else {}),
                energy_applied=False,meaning='Evidence-linked visual detail; not a thermal boundary or a verified construction.'),closure=audit))
    parts.extend(stair_parts)
    room_spaces=[]
    for i,label in enumerate(recipe.room_labels):
        if not label.outline:continue
        block=lookup[label.block_id];region=Polygon(points(label.outline,sheets),[points(h,sheets) for h in label.holes])
        room_spaces.append(dict(id='drawing-space-'+str(i+1),name=label.name,block_id=block.id,story=block.story,
            polygon=list(region.exterior.coords)[:-1],holes=[list(h.coords)[:-1] for h in region.interiors],
            point=points(Trace(sheet_id=label.sheet_id,points=[label.point,label.point]),sheets)[0],
            elevation=block.elevation,area_m2=region.area,reference=label.reference.model_dump(),
            thermal_zone=False,meaning='Source-linked working spatial subdivision; no thermal-regime or use acceptance.'))
    return dict(version=2, compiler='calibrated-drawings-v2',status='draft',source_revision=doc.revision,
                geometry_hash=mesh.geometry_hash(doc),input_rooms=mesh.room_snapshot(doc),recipe_signature=mesh.stamp(saved),
                parts=parts, apertures=apertures, room_spaces=room_spaces, envelope_closure=dict(volume_m3=sum(e['volume_m3'] for e in envelopes),
                    boundary_edges=sum(e['boundary_edges'] for e in envelopes),nonmanifold_edges=sum(e['nonmanifold_edges'] for e in envelopes),
                    meaning='Sum of non-overlapping closed massing blocks; excludes attic, slabs and rooflight volumes. Not a tested airtight shell.'),
                footprint_area_m2=unary_union(list(polys.values())).area,
                block_floor_area_m2=sum(p.area for p in polys.values()),
                terrain=dict(enabled=False),level_connections=connections,photo_decisions=[],
                drawing_audit=stair_audit(recipe),
                warnings=[*recipe.warnings,*(['Kruhové otvory mají skutečný fyzický kruhový průřez; analytické obdélníkové výplně zatím nepřebírají tento tvar. Energetický převod vyžaduje samostatné ověření.']
                    if any(o.shape=='circular' for h in [*recipe.blocks,*recipe.partitions] for o in h.openings) else [])],assumptions=[recipe.scope],energy_ready=False,
                compiler_seconds=time.perf_counter()-started)
