"""Source-explicit ISO 52010:2017 weather preparation and distant shading.

Authored from the BS adoption, clauses 6.4.2–6.4.6. No standard text is
redistributed. Czech choices and independent full-building acceptance remain
separate from implementing these equations.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_solar_iso as solar

SOURCE='https://www.scribd.com/document/1056255224/BS-EN-ISO-52010-1-2017-2026-06-28-10-55-53-AM'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()+solar.IMPLEMENTATION_SHA256.encode()).hexdigest()


class Segment(Model):
    upper_azimuth_deg:float=Field(gt=0,le=360)
    obstacle_height_m:float=Field(ge=0,le=10000)
    horizontal_distance_m:float=Field(gt=0,le=1e7)


class DistantShading(Model):
    method:Literal['iso52010_distant_method1']
    source_basis:Basis
    surface_base_height_m:float=Field(ge=0,le=10000)
    surface_vertical_height_m:float=Field(gt=0,le=10000)
    gbxml_to_skyline_datum_offset_m:float|None=Field(default=None,ge=-10000,le=10000,
        exclude_if=lambda value:value is None,
        description='Posun výšek gbXML do společné výškové soustavy otvoru a vrcholů překážek, doložený v source_basis.')
    skyline:list[Segment]=Field(min_length=1,max_length=720)

    @model_validator(mode='after')
    def ordered_complete(self):
        bounds=[s.upper_azimuth_deg for s in self.skyline]
        if any(b<=a for a,b in zip(bounds,bounds[1:])) or bounds[-1]!=360:
            raise ValueError('Obzor musí jednou pokrýt celý azimut 0–360° vzestupnými horními hranicemi; překážky se nesmějí násobit přes sebe.')
        return self


def validate_skyline_datum(horizon, bottom, top, source):
    offset=horizon.gbxml_to_skyline_datum_offset_m
    if offset is None:
        raise ValueError('Podrobné stínění vyžaduje doloženou společnou výškovou nulu gbXML a překážek: '+source)
    if not math.isclose(horizon.surface_base_height_m,bottom+offset,rel_tol=0,abs_tol=2e-6):
        raise ValueError('Spodní hrana stíněné plochy neodpovídá společné výškové nule: '+source)
    if top-bottom<=2e-6 or not math.isclose(
            horizon.surface_vertical_height_m,top-bottom,rel_tol=0,abs_tol=2e-6):
        raise ValueError('Svislá výška stíněné plochy neodpovídá geometrii gbXML: '+source)


class RectangularWindowShading(Model):
    source_basis: Basis
    width_m: float = Field(gt=0, le=100)
    height_m: float = Field(gt=0, le=100)
    overhang_depth_m: float = Field(default=0., ge=0, le=100)
    left_fin_depth_m: float = Field(default=0., ge=0, le=100)
    right_fin_depth_m: float = Field(default=0., ge=0, le=100)
    overhang_gap_above_m: float = Field(default=0., ge=0, le=100, exclude_if=lambda value: not value)
    overhang_extension_left_m: float = Field(default=0., ge=0, le=100, exclude_if=lambda value: not value)
    overhang_extension_right_m: float = Field(default=0., ge=0, le=100, exclude_if=lambda value: not value)
    left_fin_gap_m: float = Field(default=0., ge=0, le=100, exclude_if=lambda value: not value)
    right_fin_gap_m: float = Field(default=0., ge=0, le=100, exclude_if=lambda value: not value)
    left_fin_extension_above_m: float = Field(default=0., ge=0, le=100, exclude_if=lambda value: not value)
    right_fin_extension_above_m: float = Field(default=0., ge=0, le=100, exclude_if=lambda value: not value)
    sector_overhang: DistantShading | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Výška spodní hrany a vzdálenost horní překážky podle azimutu; stín vstupuje odshora.')
    additional_distant_obstacles: list[DistantShading] = Field(default_factory=list, max_length=20,
        exclude_if=lambda value: not value,
        description='Další překážky podle azimutu, jejichž stín vstupuje odspodu přes celou šířku okna.')

    @model_validator(mode='after')
    def offsets_require_obstacles(self):
        if self.sector_overhang is not None and self.overhang_depth_m:
            raise ValueError('Přesah musí být zadán buď deskou, nebo azimutálními sektory.')
        if ((not self.overhang_depth_m and any((self.overhang_gap_above_m, self.overhang_extension_left_m,
                                              self.overhang_extension_right_m)))
                or (not self.left_fin_depth_m and (self.left_fin_gap_m or self.left_fin_extension_above_m))
                or (not self.right_fin_depth_m and (self.right_fin_gap_m or self.right_fin_extension_above_m))):
            raise ValueError('Odsazení nebo prodloužení vyžaduje nenulovou hloubku stínicího prvku.')
        return self


def rectangular_window_dimensions(points):
    if len(points) == 4:
        widths, heights = [], []
        for a, b in zip(points, points[1:]+points[:1]):
            horizontal, vertical = math.dist(a[:2], b[:2]), abs(a[2]-b[2])
            if horizontal > 1e-8 and vertical <= 1e-8:
                widths.append(horizontal)
            if vertical > 1e-8 and horizontal <= 1e-8:
                heights.append(vertical)
        if (len(widths) == len(heights) == 2 and abs(widths[0]-widths[1]) <= 1e-8
                and abs(heights[0]-heights[1]) <= 1e-8):
            return widths[0], heights[0]
    raise ValueError('Blízké stínění vyžaduje v geometrii pravoúhlé svislé okno.')


def rectangular_window_sunlit_fraction(spec, orientation_deg, altitude_deg, azimuth_deg, *, distant=None):
    """Union of perpendicular plate shadows and an optional full-width skyline shadow."""
    from shapely.geometry import Polygon, box
    from shapely.ops import unary_union

    width, height = spec.width_m, spec.height_m
    upper = spec.sector_overhang
    obstacles = [*spec.additional_distant_obstacles]
    if distant is not None:
        obstacles.append(distant)
    skyline_fractions = np.ones(len(altitude_deg))
    for obstacle in obstacles:
        if not math.isclose(obstacle.surface_vertical_height_m, height, rel_tol=1e-8, abs_tol=1e-8):
            raise ValueError('Výška okna pro vzdálený obzor nesouhlasí s geometrií blízkého stínění.')
        skyline_fractions = np.minimum(skyline_fractions, direct_shading(obstacle, altitude_deg, azimuth_deg))
    if obstacles and any(not math.isclose(obstacle.surface_base_height_m, obstacles[0].surface_base_height_m,
                                         rel_tol=0., abs_tol=1e-8) for obstacle in (
                                             [*obstacles, upper] if upper is not None else obstacles)):
        raise ValueError('Překážky musí používat stejnou výšku spodní hrany okna.')
    upper_depths = [0.]*len(altitude_deg)
    if upper is not None:
        if not math.isclose(upper.surface_vertical_height_m, height, rel_tol=1e-8, abs_tol=1e-8):
            raise ValueError('Výška okna pro horní překážku nesouhlasí s geometrií okna.')
        edge, rise = skyline_height_and_rise(upper, altitude_deg, azimuth_deg)
        upper_depths = np.clip(height+upper.surface_base_height_m-edge+rise, 0., height)
    aperture = box(0., 0., width, height)
    top = height + spec.overhang_gap_above_m
    left = -spec.left_fin_gap_m
    right = width + spec.right_fin_gap_m
    edges = ((spec.overhang_depth_m, (-spec.overhang_extension_left_m, top),
              (width+spec.overhang_extension_right_m, top)),
             (spec.left_fin_depth_m, (left, 0.), (left, height+spec.left_fin_extension_above_m)),
             (spec.right_fin_depth_m, (right, 0.), (right, height+spec.right_fin_extension_above_m)))
    for altitude, azimuth, skyline, upper_depth in zip(
        altitude_deg, azimuth_deg, skyline_fractions, upper_depths, strict=True
    ):
        difference = math.radians(math.remainder(azimuth-orientation_deg, 360.))
        if altitude <= 0 or abs(difference) >= math.pi/2:
            yield 1.
            continue
        side = math.tan(difference)
        up = math.tan(math.radians(altitude))/math.cos(difference)
        shadows = [box(0., 0., width, (1.-skyline)*height)] if skyline < 1. else []
        if upper_depth:
            shadows.append(box(0., height-upper_depth, width, height))
        for depth, (x1, y1), (x2, y2) in edges:
            if depth:
                dx, dy = depth*side, depth*up
                polygon = Polygon(((x1, y1), (x2, y2), (x2-dx, y2-dy), (x1-dx, y1-dy)))
                if polygon.area:
                    shadows.append(aperture.intersection(polygon))
        yield max(0., 1.-unary_union(shadows).area/aperture.area)


class Weather(Model):
    method:Literal['ISO-52010:2017-weather-and-distant-shading']
    source_basis:Basis
    latitude_deg:float=Field(gt=-90,lt=90)
    longitude_deg:float=Field(ge=-180,le=180)
    utc_offset_hours:float=Field(ge=-14,le=14)
    day_of_year:list[int]=Field(min_length=1,max_length=8760)
    hour_ending:list[int]=Field(min_length=1,max_length=8760)
    global_horizontal_w_m2:list[float]=Field(min_length=1,max_length=8760)
    beam_input:Literal['normal','horizontal','derive_method1']
    beam_w_m2:list[float]|None=None
    diffuse_horizontal_w_m2:list[float]|None=None
    ground_reflectivity:float|list[float]
    planes:dict[str,solar.Plane]=Field(min_length=1,max_length=100)
    distant_shading:dict[str,DistantShading]=Field(default_factory=dict,max_length=100)
    illuminance_method:Literal['none','iso52010_method1']='none'

    @model_validator(mode='after')
    def inputs(self):
        n=len(self.day_of_year)
        for key in ['hour_ending','global_horizontal_w_m2','beam_w_m2','diffuse_horizontal_w_m2']:
            v=getattr(self,key)
            if v is not None and len(v)!=n:raise ValueError('Složky slunečního záření musí mít shodnou časovou osu.')
        if self.beam_input=='derive_method1':
            if self.beam_w_m2 is not None or self.diffuse_horizontal_w_m2 is not None:
                raise ValueError('Odvození metodou 1 nepřebírá současně naměřené složky; ty mají přednost a patří do výslovného režimu.')
        elif self.beam_w_m2 is None:raise ValueError('Chybí zadaná přímá složka a její výslovný význam.')
        if set(self.distant_shading)-set(self.planes):raise ValueError('Stínění odkazuje na neznámou rovinu.')
        return self


def radiation(values,n):
    a=np.asarray(values,dtype=float)
    if a.shape!=(n,) or not np.isfinite(a).all() or np.any((a<0)|(a>3000)):
        raise ValueError('Zdrojové ozáření vyžaduje konečné nezáporné hodnoty 0–3000 W/m² bez skrytého ořezu.')
    return a


def diffuse_fraction_method1(clearness):
    k=np.asarray(clearness,dtype=float)
    if not np.isfinite(k).all() or np.any(k<0):raise ValueError('Neplatný index jasnosti.')
    return np.where(k<=.22,1-.09*k,np.where(k<=.8,.9511-.1604*k+4.388*k**2-16.638*k**3+12.336*k**4,.165))


def skyline_height_and_rise(shading, altitude_deg, azimuth_deg):
    az=np.asarray(azimuth_deg);alt=np.radians(altitude_deg)
    if az.shape!=alt.shape or not np.isfinite(az).all() or not np.isfinite(alt).all():raise ValueError('Neplatná sluneční geometrie stínění.')
    index=np.searchsorted([s.upper_azimuth_deg for s in shading.skyline],az%360,side='right')
    height=np.array([s.obstacle_height_m for s in shading.skyline])[index]
    distance=np.array([s.horizontal_distance_m for s in shading.skyline])[index]
    return height, distance*np.tan(alt)


def direct_shading(shading,altitude_deg,azimuth_deg):
    height, rise = skyline_height_and_rise(shading, altitude_deg, azimuth_deg)
    shadow=np.maximum(0,height-shading.surface_base_height_m-rise)
    return np.maximum(0,1-shadow/shading.surface_vertical_height_m)


def calculate(c:Weather):
    g=solar.sun_path(c.day_of_year,c.hour_ending,c.latitude_deg,c.longitude_deg,c.utc_offset_hours)
    n=len(c.day_of_year);up=np.sin(np.radians(g['altitude_deg']))
    global_h=radiation(c.global_horizontal_w_m2,n)
    if c.beam_input=='derive_method1':
        # Literal (24)/(27): I_ext is the named extraterrestrial irradiation;
        # do not silently replace it with a different Erbs convention.
        extra=1370*(1+.033*np.cos(np.radians(360/365*np.asarray(c.day_of_year))))
        diffuse=global_h*diffuse_fraction_method1(global_h/extra);beam_h=global_h-diffuse
    else:
        beam=radiation(c.beam_w_m2,n)
        if np.any((up<=0)&(beam>0)):raise ValueError('Kladné přímé záření pod vypočteným horizontem vyžaduje opravu časové konvence, nelze je zahodit.')
        beam_h=beam*up if c.beam_input=='normal' else beam
        diffuse=global_h-beam_h if c.diffuse_horizontal_w_m2 is None else radiation(c.diffuse_horizontal_w_m2,n)
    if not np.isfinite(diffuse).all() or np.any(diffuse<0):raise ValueError('Přímé záření překračuje globální složku; zápornou difuzní složku nelze automaticky opravit.')
    if np.any((up<=0)&(beam_h>0)):raise ValueError('Převod přímého záření pod horizontem by dělil nulou.')
    dni=np.divide(beam_h,up,out=np.zeros(n),where=up>0)
    residual=float(np.max(abs(global_h-diffuse-dni*up)))
    if residual>1e-7:raise ValueError('Naměřené složky nesplňují GR = DR + DNI sin(výšky slunce).')
    radiation(dni,n)
    r=solar.transpose(c.day_of_year,c.hour_ending,diffuse,dni,
        {k:p.model_dump() for k,p in c.planes.items()},latitude_deg=c.latitude_deg,longitude_deg=c.longitude_deg,
        utc_offset_hours=c.utc_offset_hours,ground_reflectivity=c.ground_reflectivity,epsilon_coefficient=1.014)
    for key,p in r['planes'].items():
        p['unshaded_total_w_m2']=list(p['total_w_m2'])
        if c.illuminance_method=='iso52010_method1':p['unshaded_illuminance_lx']=(115*np.asarray(p['total_w_m2'])).tolist()
        shading=c.distant_shading.get(key)
        f=direct_shading(shading,r['geometry']['altitude_deg'],r['geometry']['azimuth_north_clockwise_deg']) if shading else np.ones(n)
        p['direct_shading_factor']=f.tolist()
        p['shaded_total_w_m2']=(f*np.asarray(p['direct_and_circumsolar_w_m2'])+p['diffuse_w_m2']).tolist()
    return dict(**r,weather_preparation=dict(beam_input=c.beam_input,direct_normal_w_m2=dni.tolist(),
        diffuse_horizontal_w_m2=diffuse.tolist(),global_horizontal_w_m2=global_h.tolist(),maximum_input_balance_error_w_m2=residual,
        clearness_denominator='I_ext from formula 27, literal formula 24' if c.beam_input=='derive_method1' else None,
        derived_components_are_measured=False if c.beam_input=='derive_method1' else None),
        illuminance_method=c.illuminance_method,distant_shading_method='6.4.5 method1; direct+circumsolar only, diffuse unchanged',
        input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),source_basis=c.source_basis.model_dump(mode='json'),
        weather_implementation_sha256=IMPLEMENTATION_SHA256,international_clauses_reviewed=True,
        reviewed_source=SOURCE,reviewed_locators='6.4.2 (22–25), 6.4.4 (26–39), 6.4.5 (40–42), 6.4.6 (43), tables 8–9',
        national_choices_verified=False,independent_complete_standard_acceptance=False)
