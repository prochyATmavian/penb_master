from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Opening(Model):
    id: str = Field(min_length=1, max_length=100)
    kind: Literal['window', 'door'] = 'window'
    wall: int = Field(ge=0)
    offset: float = Field(ge=0)
    width: float = Field(gt=0, le=20)
    height: float = Field(gt=0, le=10)
    sill: float = Field(default=.9, ge=0, le=10)


class Room(Model):
    id: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    name: str = Field(min_length=1, max_length=100)
    polygon: list[tuple[float, float]] = Field(min_length=3, max_length=256)
    holes: list[list[tuple[float,float]]] = Field(default_factory=list,max_length=20)
    source_room_id: str | None = None
    height: float = Field(default=2.7, ge=.5, le=20)
    elevation: float = Field(default=0.0, ge=-20, le=100)
    openings: list[Opening] = Field(default_factory=list, max_length=100)
    origin: Literal['demo', 'roomplan', 'ifc', 'documents', 'manual'] = 'manual'
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    story: int | None = None
    notes: list[str] = Field(default_factory=list, max_length=100)
    thermal_role: Literal['conditioned','unconditioned'] = 'conditioned'
    volume_override_m3: float | None = Field(default=None,gt=0,le=1000000)
    roof_uncapped: bool = False
    air_changes_override: float | None = Field(default=None,ge=0,le=10)
    floor_boundary: Literal['auto','outdoors','ground'] = Field(default='auto',
        description='Explicit exposed-floor boundary; auto preserves the existing lowest-floor inference. Shared interstorey surfaces take precedence.')


class Settings(Model):
    weather: str = 'Brno.Turany'
    # legacy preserves old projects without an entered location; new projects
    # explicitly use nearest and never silently select Brno without a location.
    weather_mode: Literal['nearest','manual','legacy'] = 'legacy'
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    location_label: str = Field(default='', max_length=300)
    north: float = Field(default=0, ge=0, lt=360)
    wall_u: float = Field(default=1.4, ge=.1, le=3)
    roof_u: float = Field(default=.8, ge=.1, le=3)
    floor_u: float = Field(default=.8, ge=.1, le=3)
    window_u: float = Field(default=2.8, ge=.4, le=6)
    door_u: float = Field(default=2, ge=.2, le=5)
    shgc: float = Field(default=.6, ge=.05, le=.9)
    setpoint: float = Field(default=21, ge=12, le=26)
    air_changes: float = Field(default=.5, ge=.05, le=3)
    gains_w_m2: float = Field(default=3, ge=0, le=30)
    ground_temperature: float = Field(default=10, ge=-5, le=25)
    ground_mode: Literal['constant','seasonal-foundation'] = 'constant'
    soil_conductivity: float = Field(default=1.1, ge=.1, le=5)
    soil_density: float = Field(default=1500, ge=500, le=3000)
    soil_specific_heat: float = Field(default=840, ge=100, le=3000)
    sensitivity_auto: bool = True
    context_canopy_mode: Literal['seasonal','opaque'] = 'seasonal'
    context_terrain_tolerance_m: float = Field(default=0,ge=0,le=.25)
    context_clipping_algorithm: Literal['ConvexWeilerAtherton','SutherlandHodgman','SlaterBarskyandSutherlandHodgman'] = 'SlaterBarskyandSutherlandHodgman'
    context_max_overlap_figures: int = Field(default=200000,ge=200,le=1000000)
    wall_density: float = Field(default=1400, ge=100, le=3000)
    wall_specific_heat: float = Field(default=900, ge=100, le=2500)
    wall_thickness_m: float = Field(default=.30, ge=.02, le=2)
    roof_thickness_m: float = Field(default=.20, ge=.02, le=2)
    floor_thickness_m: float = Field(default=.20, ge=.02, le=2)
    wall_insulation_mm: float = Field(default=0, ge=0, le=600)
    roof_insulation_mm: float = Field(default=0, ge=0, le=600)
    floor_insulation_mm: float = Field(default=0, ge=0, le=600)
    insulation_lambda: float = Field(default=.039, ge=.02, le=.1)
    parameter_basis: Literal['assumed','user','document','mixed'] = 'assumed'
    parameter_note: str = Field(default='', max_length=2000)

    @model_validator(mode='after')
    def location_pair(self):
        if (self.latitude is None)!=(self.longitude is None):raise ValueError('Poloha vyžaduje zeměpisnou šířku i délku.')
        return self


class Variant(Model):
    id: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    name: str = Field(min_length=1, max_length=100)
    wall_insulation_mm: float = Field(default=160, ge=0, le=400)
    roof_insulation_mm: float = Field(default=0, ge=0, le=400)
    floor_insulation_mm: float = Field(default=0, ge=0, le=400)
    insulation_lambda: float = Field(default=.039, ge=.02, le=.1)
    window_u: float | None = Field(default=None, ge=.4, le=6)
    door_u: float | None = Field(default=None, ge=.2, le=5)
    shgc: float | None = Field(default=None, ge=.05, le=.9)
    temperature_reduction: float = Field(default=0, ge=0, le=8)


class Exterior(Model):
    asset_id: str
    up_axis: Literal['Y', 'Z'] = 'Z'
    translation: tuple[float, float, float] = (0, 0, 0)
    rotation_deg: float = Field(default=0, ge=-360, le=360)
    scale: float = Field(default=1, ge=.001, le=1000)
    alignment_rmse: float | None = None
    alignment_points: int = 0
    source: Literal['exterior', 'ifc'] = 'exterior'
    source_asset_id: str | None = None


class Document(Model):
    id: str
    name: str = Field(min_length=1, max_length=150)
    revision: int = 1
    approved_revision: int | None = None
    rooms: list[Room] = Field(default_factory=list, max_length=20)
    settings: Settings = Field(default_factory=Settings)
    variants: list[Variant] = Field(default_factory=list, max_length=8)
    evidence: list[dict] = Field(default_factory=list, max_length=200)
    exterior: Exterior | None = None
    reconstruction: dict | None = None
    building: dict | None = None
    site_context: dict | None = None
    thermal_zones: list[Room] | None = Field(default=None,min_length=1,max_length=200)
    zoning: dict | None = None
    thermal_roof: dict | None = None
    intake: dict | None = None
    brief: dict | None = None
    weather_selection: dict | None = None
    plan_repair: dict | None = None
    ground_model: dict | None = None
    environment_review: dict | None = None
    sensitivity: dict | None = None
    penb: dict | None = None
    scan_assembly: dict | None = None
    model_feedback: list[dict] = Field(default_factory=list,max_length=200)
    source_data: dict | None = None
    construction_inputs: dict | None = None
    building_presets: dict | None = None
    model_review: dict | None = None
    data_collection: dict | None = None
    intake_flow: dict | None = None
    photo_evidence: dict | None = None

    @model_validator(mode='after')
    def ids(self):
        if self.photo_evidence is not None:
            from .photo_evidence import Stored
            Stored.model_validate(self.photo_evidence)
        if self.intake_flow is not None:
            from .intake_flow import Stored
            Stored.model_validate(self.intake_flow)
        if self.data_collection is not None:
            from .data_collection import Stored
            Stored.model_validate(self.data_collection)
        if self.model_review is not None:
            from .model_review import Ledger
            Ledger.model_validate(self.model_review)
        if self.building_presets is not None:
            from .building_presets import Stored
            Stored.model_validate(self.building_presets)
        if self.construction_inputs is not None:
            from .construction_inputs import Stored
            Stored.model_validate(self.construction_inputs)
        if self.source_data is not None:
            from .source_data import Ledger
            Ledger.model_validate(self.source_data)
        if self.sensitivity is not None:
            from .sensitivity import Configuration
            Configuration.model_validate(self.sensitivity)
        if len({r.id for r in self.rooms}) != len(self.rooms):
            raise ValueError('Místnosti mají duplicitní ID.')
        if len({v.id for v in self.variants}) != len(self.variants):
            raise ValueError('Varianty mají duplicitní ID.')
        if any(v.id=='baseline' for v in self.variants):
            raise ValueError('ID baseline je vyhrazeno výchozímu stavu.')
        ids = [o.id for r in self.rooms for o in r.openings]
        if len(ids) != len(set(ids)):
            raise ValueError('Otvory mají duplicitní ID.')
        if self.thermal_zones is not None:
            if len({r.id for r in self.thermal_zones})!=len(self.thermal_zones):raise ValueError('Tepelné zóny mají duplicitní ID.')
            ids=[o.id for r in self.thermal_zones for o in r.openings]
            if len(ids)!=len(set(ids)):raise ValueError('Otvory tepelných zón mají duplicitní ID.')
        return self


def demo_document(project_id: str) -> Document:
    return Document(id=project_id, name='Dům Brno · koncept', rooms=[
        Room(id='living', name='Obývací pokoj', polygon=[(0, 0), (6, 0), (6, 7), (0, 7)], origin='demo',
             openings=[Opening(id='w1', wall=0, offset=1, width=2.4, height=1.5), Opening(id='w2', wall=3, offset=2, width=1.8, height=1.5)]),
        Room(id='bedroom', name='Ložnice', polygon=[(6, 0), (10, 0), (10, 4), (6, 4)], origin='demo',
             openings=[Opening(id='w3', wall=0, offset=1, width=1.8, height=1.5)]),
        Room(id='study', name='Pracovna', polygon=[(6, 4), (10, 4), (10, 7), (6, 7)], origin='demo',
             openings=[Opening(id='w4', wall=1, offset=.5, width=1.6, height=1.5)])
    ], variants=[Variant(id='insulation', name='Fasáda · 160 mm izolace')])
