"""Source-bound actual/reference F9 preparation through native light transport.

Produces ordinary FDS/FDC operands already consumed by lighting/electrical
and zone-heat accounting. The detailed-method FDS interpretation is explicit,
not represented as a new prescribed Czech scalar daylight factor. Under
264/2020 Annex1(2) the unlisted visible photometry/control is inherited by the
reference; prescribed solar g, Uw and lamp coefficients are separate inputs.
"""
import calendar,hashlib,math
from pathlib import Path
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_daylight_radiance as r,penb_daylight_geometry as geometry
from .penb_daylight_receipt import Receipt
from shapely.geometry import Polygon,Point
from .penb_lighting_regions import Layout,Region as LightingRegion

METHOD='EN15193-1+A1:2021-native-Radiance-project-preparation-v1'


class Binding(Model):
    material:r.Identifier
    back_material:r.Identifier | None=Field(default=None,exclude_if=lambda v:v is None)
    source_basis:Basis
    photometric_scope:Literal['actual_opaque_face','actual_visible_transmitting_system_including_frame_and_dirt']


class State(Model):
    source_basis:Basis
    material_bindings:dict[str,Binding]
    extra_environment_or_shading_faces:list[r.Face]=Field(default_factory=list,max_length=20000)


class Control(Model):
    source_basis:Basis
    daylight_control_factors:list[r.Fraction]=Field(min_length=8760,max_length=8760)
    operating_time_fractions:list[r.Fraction]=Field(min_length=8760,max_length=8760)
    operating_time_basis:Basis
    relative_exposure_interpretation:Literal['min_actual_control_point_lux_divided_by_profile_maintained_illuminance_capped_at_one']
    relative_exposure_interpretation_basis:Basis


class Zone(Model):
    point:r.Sensor
    working_plane_height_m:float=Field(strict=True,ge=0,le=20)
    control:Control
    parameters:dict
    absence_method:Literal['constant','profile_occupancy']
    constant_absence_factor:r.Fraction | None=None
    auxiliary_calendar:dict | None=Field(default=None,exclude_if=lambda v:v is None)


class Region(Zone):
    logical_zone_id:str
    layout:Layout


class Request(Model):
    revision:int=Field(strict=True,ge=0)
    base_configuration:dict
    source_basis:Basis
    source_geometry_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    physical_interior_geometry_completeness_basis:Basis
    visible_materials:dict[r.Identifier,r.Material]=Field(min_length=1,max_length=500)
    facade_states:dict[r.Identifier,State]=Field(min_length=1,max_length=8760)
    facade_state_by_hour:list[r.Identifier]=Field(min_length=8760,max_length=8760)
    facade_control_source_basis:Basis
    ground_visible_reflectivity:r.Fraction | list[r.Fraction]
    ground_visible_reflectivity_basis:Basis
    net_opaque_geometry_basis:Basis
    zones:dict[str,Zone]=Field(default_factory=dict,max_length=100)
    regions:dict[r.Identifier,Region]=Field(default_factory=dict,max_length=100)
    accuracy:r.Accuracy
    reference_policy:Literal['264-2020-Annex1-2-inherit-unlisted-visible-photometry-and-control']

    @model_validator(mode='after')
    def checked(self):
        if not self.zones and not self.regions:raise ValueError('At least one actual uniform zone or complete lighting-control region inventory is required.')
        if set(self.zones)&{reg.logical_zone_id for reg in self.regions.values()}:
            raise ValueError('A thermal zone cannot use both an entire uniform lighting area and source subregions.')
        if set(self.facade_state_by_hour)!=set(self.facade_states):raise ValueError('The source facade calendar must use exactly its declared geometric states.')
        if isinstance(self.ground_visible_reflectivity,list) and len(self.ground_visible_reflectivity)!=8760:
            raise ValueError('Ground reflectivity needs one actual complete8760 calendar.')
        for zid,z in list(self.zones.items())+list(self.regions.items()):
            from .penb_lighting import Parameters
            p=Parameters.model_validate(z.parameters)
            if p.daylight_method!='declared_factors':raise ValueError('Native geometric F9 preparation feeds FDS/FDC, not a simultaneous scalar D/lux-deficit route.')
            from .penb_lighting import AuxiliaryCalendar
            if z.auxiliary_calendar is not None:AuxiliaryCalendar.model_validate(z.auxiliary_calendar)
            if (p.controls_standby_power_w or p.emergency_charging_power_w) and z.auxiliary_calendar is None:
                raise ValueError('This project lighting port needs an explicit standby/emergency calendar before using nonzero auxiliary power.')
        return self


def _profile_context(use):
    from . import penb_declared_profiles
    p=penb_declared_profiles.resolve(use);source=p['source']
    clock=r.digest([(h['month'],h['day'],h['hour_ending']) for h in p['hours']])
    return p,source.get('profile_sha256',source.get('payload_sha256')),source.get('calendar_sha256',clock)


def prepare(doc,request,*,progress=None):
    from .penb_assessment_models import Assessment
    from . import penb_project_adapter,penb_lighting,penb_climate
    q=Request.model_validate(request);cfg=Assessment.model_validate(q.base_configuration)
    if doc.revision!=q.revision:raise ValueError('Daylight source revision is stale; prepare current physical geometry first.')
    # Regeneration must be possible after a geometry/profile edit. Validate
    # the physical base without consuming stale outputs being replaced.
    physical_cfg=cfg.model_copy(deep=True)
    for use in physical_cfg.zones.values():use.lighting_hourly=None;use.lighting_regions=None
    _,rooms=penb_project_adapter.preflight(doc,physical_cfg)
    ctx=geometry.context(doc)
    if q.source_geometry_sha256!=ctx['geometry_source_sha256']:
        raise ValueError('Daylight geometry source hash is stale; no previous optical geometry or shadow is substituted.')
    entries={zid:(zid,z,None)for zid,z in q.zones.items()}
    entries.update({'region:'+ident:(z.logical_zone_id,z,ident)for ident,z in q.regions.items()})
    if {zid for zid,_,_ in entries.values()}-set(rooms):raise ValueError('Daylight points must belong to current project zones.')
    if len({z.point.id for _,z,_ in entries.values()})!=len(entries):raise ValueError('Every uniform lighting-control region needs its own uniquely identified physical control point.')
    from . import penb_lighting_regions
    from .geometry import area
    for zid in {reg.logical_zone_id for reg in q.regions.values()}:
        penb_lighting_regions.check_layout(ctx,zid,{ident:reg.layout for ident,reg in q.regions.items()if reg.logical_zone_id==zid},area(rooms[zid]))
    profiles={};source_data={}
    for key,(zid,z,region_id) in entries.items():
        geometry.check_point(ctx,zid,z.point)
        _,_,zcoord=z.point.point_xyz_m
        floors={c['elevation'] for c in ctx['source_cells'] if ctx['source_cell_owners'][c['id']]==zid and
            Polygon(c['polygon'],c['holes']).contains(Point(z.point.point_xyz_m[:2])) and c['elevation']<zcoord<c['elevation']+c['height']}
        if len(floors)!=1 or not math.isclose(zcoord-next(iter(floors)),z.working_plane_height_m,abs_tol=1e-8,rel_tol=0):
            raise ValueError('Actual3D control-point elevation must equal its source floor plus the declared working-plane height: '+zid)
        region_area=float(area(rooms[zid]))
        if region_id is not None:
            poly=Polygon(z.layout.polygon_xy_m,z.layout.holes_xy_m)
            if not poly.contains(Point(z.point.point_xyz_m[:2])) or z.layout.floor_elevation_m!=next(iter(floors)):
                raise ValueError('The actual source control point must be within its own lighting region at its correct floor elevation.')
            region_area=float(poly.area)
        profiles[key]=_profile_context(cfg.zones[zid]);source_data[key]=dict(area=region_area)
    scenes={};netareas=None
    for key,state in q.facade_states.items():
        for sid,b in state.material_bindings.items():
            if b.material not in q.visible_materials:raise ValueError('Undefined visible material: '+b.material)
            mat=q.visible_materials[b.material]
            if (b.photometric_scope=='actual_opaque_face')!=(mat.kind=='diffuse_opaque'):
                raise ValueError('Visible whole-system transmissivity and opaque reflectance cannot exchange meanings: '+sid)
        scenes[key],areas=geometry.scene(ctx,q.visible_materials,state.material_bindings,state.extra_environment_or_shading_faces,q.source_basis,q.net_opaque_geometry_basis)
        netareas=areas
    hours,sky_context=r.mpo_sky_hours(q.ground_visible_reflectivity)
    native=r.calculate_series(scenes,[z.point for _,z,_ in entries.values()],hours,q.facade_state_by_hour,q.accuracy,progress=progress)
    request_payload=q.model_dump(mode='json',exclude={'base_configuration'})
    request_payload['resolved_profile_contexts']={key:dict(profile_id=cfg.zones[zid].profile_id,
        resolved_profile_sha256=r.digest(profiles[key][0]))for key,(zid,_,_)in entries.items()}
    request_sha=r.digest(request_payload)
    result_sha=r.digest(native);output=cfg.model_dump(mode='json');prepared={}
    for zid in {reg.logical_zone_id for reg in q.regions.values()}:
        output['zones'][zid]['lighting_hourly']=None;output['zones'][zid]['lighting_regions']=[]
    for key,(zid,z,region_id) in entries.items():
        profile,profile_sha,calendar_sha=profiles[key];factor_rows=[]
        for n,(h,sky,observed) in enumerate(zip(profile['hours'],hours,native['hourly'])):
            required=(h['illuminance_lx'] or 0)*(h['lighting_usage'] or 0)
            indoor=observed['control_point_illuminance_lx'][z.point.id]
            # FCA/lighting_usage scales installed/used lighting in the
            # national energy equation, not the physical maintained lux at
            # an active control point. A50%-used floor does not make a150lx
            # lighting target become75lx. Keep these two operands separate.
            maintained=h['illuminance_lx'] or 0
            fds=min(1.,indoor/maintained) if maintained else 0.
            op=z.control.operating_time_fractions[n]
            factor_rows.append(dict(month=h['month'],day=h['day'],hour_ending=h['hour_ending'],
                daylight_supply_factor=float(fds),daylight_control_factor=z.control.daylight_control_factors[n],
                daylight_time_fraction=op if sky.horizontal_illuminance_lx>0 else 0.,
                night_time_fraction=op if sky.horizontal_illuminance_lx<=0 else 0.,required_illuminance_lx=float(required)))
        source=dict(title='Native source-bound F9 Radiance control-point calculation',edition=METHOD,sha256=result_sha,
            locator='Actual physical project geometry, hourly source climate, typed visible photometry and facade/control calendar; not method certification.')
        common=dict(method='EN15193-1+A1:2021-supplied-hourly-FDS-FDC',
            input_definition='daylight_portion_supply_factor_FDS_before_FDC_and_tD',source_basis=source,
            external_daylight_method='EN15193-1+A1:2021-F9-ray-tracing',external_method_source_basis=q.source_basis,
            control_point=dict(source_basis=z.point.source_basis,source_point_id=z.point.id,
                point_role='artificial_light_control_reference_point_on_workplane',coordinate_frame='project_model_xy_m',
                x_m=float(z.point.point_xyz_m[0]),y_m=float(z.point.point_xyz_m[1]),height_m=z.working_plane_height_m),
            control_source_basis=z.control.source_basis,time_basis='EN15193-Eq10-operating-times-before-FD-FO-FC',
            operating_time_source_basis=z.control.operating_time_basis,source_zone_id=zid,
            evaluated_area_m2=source_data[key]['area'],working_plane_height_m=z.working_plane_height_m,
            spatial_basis='single_uniform_control_zone',shading_source_basis=q.facade_control_source_basis,
            climate_sha256=penb_climate.EXPECTED_SHA256,profile_sha256=profile_sha,calendar_sha256=calendar_sha,
            clock='MPO-2001-hour-ending-UTC+1-no-DST',hours=factor_rows)
        actual=penb_lighting.SuppliedDaylightFactors(purpose='actual',**common)
        reference=penb_lighting.SuppliedDaylightFactors(purpose='reference',**common)
        # Keep each receipt linear in its OWN controller source series.
        # Copying every other region's8760 controls into every receipt would
        # make a100-region model quadratic without adding optical evidence.
        own_source={k:v for k,v in request_payload.items()if k not in {'zones','regions','resolved_profile_contexts'}}
        own_source.update(source_control_area=z.model_dump(mode='json'),logical_zone_id=zid,control_region_id=region_id,
            resolved_profile_context=request_payload['resolved_profile_contexts'][key],
            traced_control_points=[control.point.model_dump(mode='json')for _,control,_ in entries.values()],
            complete_preparation_request_sha256=request_sha)
        receipt=Receipt(method=METHOD,geometry_source_sha256=ctx['geometry_source_sha256'],source_zone_id=zid,
            source_control_region_id=region_id,source_region_layout_sha256=r.digest(z.layout)if region_id is not None else None,
            profile_id=cfg.zones[zid].profile_id,resolved_profile_sha256=r.digest(profile),
            source_request_sha256=r.digest(own_source),actual_factors_sha256=r.digest(actual),reference_factors_sha256=r.digest(reference),
            native_result_sha256=result_sha,preparation_implementation_sha256=IMPLEMENTATION_SHA256,
            raytracer_implementation_sha256=r.IMPLEMENTATION_SHA256,source_input=own_source,runtime=native['runtime'],
            interpretation='hourly_bounded_relative_luminous_exposure_at_actual_control_point',
            source_checksum_is_not_authentication=True,independent_normative_validation_complete=False,can_issue=False)
        lighting=penb_lighting.ProjectLighting(parameters=z.parameters,daylight_basis=q.source_basis,
            daylight_factors=actual,reference_daylight_factors=reference,
            absence_method=z.absence_method,constant_absence_factor=z.constant_absence_factor,native_daylight_preparation=receipt,
            auxiliary_calendar=z.auxiliary_calendar)
        if region_id is None:
            output['zones'][zid]['lighting_hourly']=lighting.model_dump(mode='json');output['zones'][zid].pop('lighting_regions',None)
        else:
            region=LightingRegion(id=region_id,**z.layout.model_dump(),lighting=lighting)
            output['zones'][zid]['lighting_regions'].append(region.model_dump(mode='json'))
        prepared[key]=dict(logical_zone_id=zid,receipt=receipt.model_dump(mode='json'),
            actual_factors_sha256=r.digest(actual),reference_factors_sha256=r.digest(reference))
    typed=Assessment.model_validate(output);validate_bindings(doc,typed);penb_lighting_regions.validate(doc,typed,source_context=ctx)
    return dict(method=METHOD,configuration=output,prepared_control_areas=prepared,
        prepared_zones={zid:dict(control_areas=[key for key,(own,_,_)in entries.items()if own==zid])for zid,_,_ in entries.values()},
        geometry_context_sha256=ctx['geometry_source_sha256'],
        net_geometry_areas=netareas,source_climate=sky_context,native_calculation=native,
        actual_reference_visible_photometry_policy=q.reference_policy,
        reference_Uw_and_solar_g_not_used_as_visible_transmissivity=True,
        request_sha256=request_sha,source_revision=doc.revision,read_only=True,project_mutated=False,
        annual_thermal_or_system_solver_executed=False,independent_normative_validation_complete=False,whole_PENB_accepted=False,can_issue=False)


def validate_bindings(doc,cfg):
    """Reject stale geometric preparation before any main thermal execution."""
    selected=[]
    for zid,use in cfg.zones.items():
        if use.lighting_hourly is not None and use.lighting_hourly.native_daylight_preparation is not None:
            selected.append((zid,use.lighting_hourly,None))
        for region in use.lighting_regions or []:
            if region.lighting.native_daylight_preparation is not None:selected.append((zid,region.lighting,region))
    if not selected:return None
    ctx=geometry.context(doc);rows=[]
    for zid,spec,region in selected:
        receipt=spec.native_daylight_preparation
        if receipt.source_zone_id!=zid or receipt.geometry_source_sha256!=ctx['geometry_source_sha256']:
            raise ValueError('Native daylight receipt belongs to a different current physical geometry or zone: '+zid)
        expected_id=region.id if region is not None else None
        expected_layout=r.digest(Layout.model_validate(region.model_dump(exclude={'id','lighting'})))if region is not None else None
        if receipt.source_control_region_id!=expected_id or receipt.source_region_layout_sha256!=expected_layout:
            raise ValueError('Native daylight preparation belongs to a different lighting-control floor region.')
        if receipt.preparation_implementation_sha256!=IMPLEMENTATION_SHA256 or receipt.raytracer_implementation_sha256!=r.IMPLEMENTATION_SHA256:
            raise ValueError('Native daylight preparation implementation changed; recompute its actual source-bound series before use.')
        if receipt.source_request_sha256!=r.digest(receipt.source_input):raise ValueError('Native daylight source request checksum mismatch.')
        prof,ps,cs=_profile_context(cfg.zones[zid])
        # MPO's profile_sha256 identifies the catalogue file, not the
        # selected use row. Bind both the row identity and resolved operands.
        if receipt.profile_id!=cfg.zones[zid].profile_id or receipt.resolved_profile_sha256!=r.digest(prof):
            raise ValueError('Native daylight preparation is stale for the selected operating profile, even when catalogue-file hashes coincide.')
        for factors,key in ((spec.daylight_factors,'actual_factors_sha256'),(spec.reference_daylight_factors,'reference_factors_sha256')):
            if factors is None or r.digest(factors)!=getattr(receipt,key):raise ValueError('Native daylight operands were modified after geometric calculation.')
            if factors.profile_sha256!=ps or factors.calendar_sha256!=cs:
                raise ValueError('Native daylight preparation is stale for the current declared/normative operating profile.')
        rows.append(dict(zone_id=zid,control_region_id=expected_id,receipt_sha256=r.digest(receipt),current_geometry_source_sha256=ctx['geometry_source_sha256'],
            source_operands_unchanged=True,checksum_is_not_authentication=True,physical_accuracy_accepted=False))
    return dict(method=METHOD,rows=rows,source_checksum_is_not_normative_acceptance=True)


IMPLEMENTATION_SHA256=r.digest({name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest()
    for name in ('penb_daylight_project.py','penb_daylight_geometry.py','penb_daylight_receipt.py','penb_lighting_regions.py')})
