"""Several actual lighting-control regions within one unchanged thermal zone.

Every physical floor part is allocated once. Separate electric-light systems
and control points have their own source FDS/FDC; electric and heat books are
summed, never averaged before the nonlinear controller/occupancy calculation.
"""
import math
from pydantic import Field,model_validator
from shapely.geometry import Polygon,Point
from shapely.ops import unary_union
from .models import Model
from .penb_normative import Basis
from .penb_lighting import ProjectLighting


class Layout(Model):
    source_basis:Basis
    floor_elevation_m:float=Field(strict=True,ge=-100,le=1000)
    polygon_xy_m:list[tuple[float,float]]=Field(min_length=3,max_length=1000)
    holes_xy_m:list[list[tuple[float,float]]]=Field(default_factory=list,max_length=100)

    @model_validator(mode='after')
    def real_polygon(self):
        shape=Polygon(self.polygon_xy_m,self.holes_xy_m)
        if not shape.is_valid or shape.area<=1e-7:raise ValueError('A lighting-control region needs its actual positive simple floor polygon.')
        return self


class Region(Layout):
    id:str=Field(pattern=r'^[A-Za-z_][A-Za-z0-9_]{0,99}$')
    lighting:ProjectLighting


def check_layout(source_context,zid,layouts,expected_floor_area_m2):
    layouts={ident:Layout.model_validate(raw)for ident,raw in layouts.items()}
    sources={}
    for c in source_context['source_cells']:
        if source_context['source_cell_owners'][c['id']]!=zid:continue
        sources.setdefault(c['elevation'],[]).append(Polygon(c['polygon'],c['holes']))
    sources={z:unary_union(parts)for z,parts in sources.items()}
    actual={z:[]for z in sources}
    for ident,raw in layouts.items():
        layout=Layout.model_validate(raw);poly=Polygon(layout.polygon_xy_m,layout.holes_xy_m)
        if layout.floor_elevation_m not in sources or poly.difference(sources[layout.floor_elevation_m]).area>1e-7:
            raise ValueError('Lighting region lies outside its own actual source floor: '+ident)
        actual[layout.floor_elevation_m].append(poly)
    for z,physical in sources.items():
        pieces=actual[z];covered=unary_union(pieces)
        if abs(sum(p.area for p in pieces)-covered.area)>1e-7:
            raise ValueError('Lighting-control floor regions overlap; one floor area cannot have two lighting inventories.')
        if physical.symmetric_difference(covered).area>1e-7:
            raise ValueError('Lighting regions must completely cover the actual physical floor, including source holes/parts; no hidden legacy remainder.')
    total=sum(p.area for p in sources.values())
    if not math.isclose(total,expected_floor_area_m2,rel_tol=1e-9,abs_tol=1e-7):
        raise ValueError('Physical lighting floors and main zone floor area disagree; correct the source zone geometry instead of normalizing area weights.')
    return {ident:float(Polygon(raw.polygon_xy_m,raw.holes_xy_m).area)for ident,raw in layouts.items()}


def validate(doc,configuration,*,source_context=None):
    selected={zid:u.lighting_regions for zid,u in configuration.zones.items()if u.lighting_regions is not None}
    if not selected:return None
    from . import penb_daylight_geometry as geometry
    from .geometry import area,thermal_rooms
    ctx=source_context or geometry.context(doc);rooms={room.id:room for room in thermal_rooms(doc)};rows=[]
    for zid,regions in selected.items():
        areas=check_layout(ctx,zid,{r.id:Layout.model_validate(r.model_dump(exclude={'id','lighting'}))for r in regions},area(rooms[zid]))
        for region in regions:
            factors=region.lighting.daylight_factors or region.lighting.reference_daylight_factors
            point=factors.control_point if factors is not None else None
            if point is not None:
                if not Polygon(region.polygon_xy_m,region.holes_xy_m).contains(Point(point.x_m,point.y_m)):
                    raise ValueError('The actual lighting-control point is outside its assigned lighting floor region: '+region.id)
                from .penb_daylight_radiance import Sensor
                geometry.check_point(ctx,zid,Sensor(id='control',source_basis=point.source_basis,
                    point_xyz_m=[point.x_m,point.y_m,region.floor_elevation_m+point.height_m],normal='horizontal_workplane_up'))
                if any(f.source_zone_id!=zid for f in (region.lighting.daylight_factors,region.lighting.reference_daylight_factors)if f is not None):
                    raise ValueError('Lighting-control region factors belong to a different actual thermal zone.')
            rows.append(dict(zone_id=zid,region_id=region.id,area_m2=areas[region.id],floor_elevation_m=region.floor_elevation_m))
    return dict(regions=rows,actual_floor_areas_allocated_once=True,thermal_zoning_changed=False)


def project(regions,profile,weather,heat_fraction,*,reference=False,residential=False):
    from . import penb_lighting
    rows=[];parts=[]
    for region in regions:
        area=float(Polygon(region.polygon_xy_m,region.holes_xy_m).area)
        result=penb_lighting.project(region.lighting,profile,weather,area,heat_fraction,reference=reference,residential=residential)
        parts.append(dict(id=region.id,area_m2=area,result={k:v for k,v in result.items()if k!='hourly'}))
        if not rows:rows=[dict(total_wh=0.,internal_heat_wh=0.,illumination_wh=0.,standby_wh=0.)for _ in range(8760)]
        for target,hour in zip(rows,result['hourly']):
            for key in target:target[key]+=hour[key]
    return dict(method='EN15193-source-disjoint-control-regions',hourly=rows,regions=parts,hours=len(rows),
        total_kwh=sum(h['total_wh']for h in rows)/1000.,thermal_zoning_changed=False,
        nonlinear_controls_evaluated_per_region_before_sum=True,can_issue=False)


def reporting_factors(use,source_service):
    """Correlated report aggregation, freshly bound to the original service.

    Not a method acceptance: preserve all per-region physical parameters and
    use a transparent ordered weighting rather than a mean daylight factor.
    """
    from . import penb_declared_profiles,penb_climate,penb_lighting
    profile=penb_declared_profiles.resolve(use);weather=penb_climate.hourly()
    use_reference_lighting=use.reference_lighting_source() is not None
    sums=[0.]*5;hourly=[0.]*8760;details=[]
    for reg in use.lighting_regions:
        spec=reg.lighting;area=Polygon(reg.polygon_xy_m,reg.holes_xy_m).area
        p=penb_lighting.reference_parameters(spec.parameters,use.residential) if use_reference_lighting else spec.parameters
        daylight=spec.reference_daylight_factors if use_reference_lighting else spec.daylight_factors
        parts=[0.]*5;auxiliary=0.
        for n,(h,w)in enumerate(zip(profile['hours'],weather)):
            required=(h['illuminance_lx']or 0)*(h['lighting_usage']or 0)
            density=h['occupancy_m2_person'];design=profile['design_occupancy_m2_unit']
            if spec.absence_method=='profile_occupancy'and (design is None or design<=0):raise ValueError('Source design occupancy is missing for regional lighting reporting.')
            absence=spec.constant_absence_factor if spec.absence_method=='constant'else max(0.,min(1.,1-design/density))if density else 1.
            fo=penb_lighting.occupancy_factor(absence,p.occupancy_control_factor,p.occupancy_dependency)
            if daylight is not None:
                q=daylight.hours[n]
                if (q.month,q.day,q.hour_ending)!=(h['month'],h['day'],h['hour_ending'])or abs(q.required_illuminance_lx-required)>1e-9:
                    raise ValueError('Lighting-region reporting source clock/required illuminance mismatch.')
                fd=q.daylight_time_fraction*(1-q.daylight_supply_factor*q.daylight_control_factor)+q.night_time_fraction
            else:
                shade=spec.shading_multiplier[n]if isinstance(spec.shading_multiplier,list)else spec.shading_multiplier
                indoor=w['illuminance_lx']*spec.unshaded_daylight_factor_percent/100.*shade
                fd=max(0.,1-indoor/required)if required else 0.
            base=area*p.specific_power_w_m2_lx*required*.8/p.maintenance_factor
            cascade=[base,base*p.light_source_factor,base*p.light_source_factor*p.constant_illuminance_factor,
                base*p.light_source_factor*p.constant_illuminance_factor*fo,
                base*p.light_source_factor*p.constant_illuminance_factor*fo*fd]
            for i,v in enumerate(cascade):parts[i]+=v
            aux=0.
            if spec.auxiliary_calendar is not None:
                aux=p.controls_standby_power_w*spec.auxiliary_calendar.controls_standby_fractions[n]+p.emergency_charging_power_w*spec.auxiliary_calendar.emergency_charging_fractions[n]
            hourly[n]+=(cascade[-1]+aux)/1000.;auxiliary+=aux/1000.
        for i,v in enumerate(parts):sums[i]+=v
        details.append(dict(id=reg.id,area_m2=area,source_basis=reg.source_basis.model_dump(mode='json'),
            parameters=p.model_dump(mode='json'),source_weighting_sums_wh=parts,auxiliary_kwh=auxiliary))
    original=source_service.get('lighting_kwh',[])
    if len(original)!=8760 or any(abs(a-b)>max(1e-10,64*math.ulp(max(1.,abs(a),abs(b))))for a,b in zip(hourly,original)):
        raise ValueError('Lighting-region reporting does not reproduce the original current service electricity at each hour.')
    if any(v<=0 for v in sums[:4]):raise ValueError('Regional lighting has no nonzero luminous weighting basis; report auxiliary-only operation separately.')
    return dict(Fsource=sums[1]/sums[0],FC=sums[2]/sums[1],FO=sums[3]/sums[2],FD=sums[4]/sums[3],
        regions=details,aggregation='Zdrojově oddělené oblasti; postupné vážení základního příkonu → zdroj → FC → FO → FD zachovává jejich korelace. Pomocná energie je vykázána zvlášť a nezkresluje činitele.',
        original_hourly_service_reproduced=True,calculation_methods_accepted=False)
