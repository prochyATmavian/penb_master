"""Typed daylight geometry and source-normalized hourly Radiance photometry.

EN15193-1+A1 F.9 permits detailed ray tracing at the artificial-light
control point. This engine computes that physical illuminance; it does not
replace geometry with a prescribed daylight-factor percentage. Radiance
commands/material text are generated only from typed numeric operands.
The lighting controller and actual/reference energy port remain separate.
"""
import hashlib,math,subprocess,tempfile
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Annotated,Literal
import numpy as np
from pydantic import Field,model_validator
from shapely.geometry import Polygon as PlanePolygon
from .models import Model
from .penb_normative import Basis

METHOD='EN15193-1+A1:2021-F9-typed-Radiance-1'
Number=Annotated[float,Field(strict=True,allow_inf_nan=False,ge=-1e7,le=1e7)]
Fraction=Annotated[float,Field(strict=True,allow_inf_nan=False,ge=0,le=1)]
Identifier=Annotated[str,Field(pattern=r'^[A-Za-z_][A-Za-z0-9_]{0,99}$')]
Vector=tuple[Number,Number,Number]
RGB=tuple[Fraction,Fraction,Fraction]


@dataclass(frozen=True)
class GeneratedSky:
    data:bytes
    illuminance_scale:float


class Material(Model):
    kind:Literal['diffuse_opaque','glass_internal_transmissivity']
    rgb:RGB
    source_basis:Basis
    optical_definition:Literal['visible_diffuse_reflectance_RGB','Radiance_glass_visible_internal_transmissivity_RGB']

    @model_validator(mode='after')
    def meaning(self):
        expected=('visible_diffuse_reflectance_RGB' if self.kind=='diffuse_opaque' else
            'Radiance_glass_visible_internal_transmissivity_RGB')
        if self.optical_definition!=expected:
            raise ValueError('Visible diffuse reflectance and glass internal transmissivity are separate optical inputs; neither Uw nor solar g is a daylight material.')
        return self


class Face(Model):
    id:Identifier
    material:Identifier
    back_material:Identifier | None=Field(default=None,exclude_if=lambda v:v is None)
    vertices:list[Vector]=Field(min_length=3,max_length=1000)
    source_basis:Basis
    source_geometry_ids:list[str]=Field(min_length=1,max_length=1000)

    @model_validator(mode='after')
    def planar_simple(self):
        p=np.asarray(self.vertices);normal=np.zeros(3)
        for a,b in zip(p,np.roll(p,-1,axis=0)):normal+=np.cross(a,b)/2
        area=float(np.linalg.norm(normal))
        if area<1e-9:raise ValueError('A daylight face must have positive nondegenerate area.')
        normal/=area
        if np.max(abs((p-p[0])@normal))>1e-7:
            raise ValueError('Radiance face vertices must be coplanar; a nonplanar roof needs its actual planar pieces.')
        u=p[1]-p[0];length=np.linalg.norm(u)
        if length<1e-9:raise ValueError('A daylight face repeats adjacent vertices.')
        u/=length;v=np.cross(normal,u);polygon=PlanePolygon(np.column_stack(((p-p[0])@u,(p-p[0])@v)))
        if not polygon.is_valid or not math.isclose(polygon.area,area,rel_tol=1e-9,abs_tol=1e-8):
            raise ValueError('A daylight face must be a simple planar polygon with no self-intersection or hidden hole.')
        return self


class Scene(Model):
    source_basis:Basis
    geometry_source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')
    coordinate_frame:Literal['project_model_xyz_m']
    model_north_deg:Number
    materials:dict[Identifier,Material]=Field(min_length=1,max_length=500)
    faces:list[Face]=Field(min_length=1,max_length=20000)
    opaque_faces_are_net_of_glazing_basis:Basis

    @model_validator(mode='after')
    def unique_and_bound(self):
        used={f.material for f in self.faces}|{f.back_material for f in self.faces if f.back_material is not None}
        if len({f.id for f in self.faces})!=len(self.faces) or used-set(self.materials):
            raise ValueError('Daylight geometry requires unique faces and defined optical materials.')
        for face in self.faces:
            if face.back_material is not None and any(self.materials[m].kind!='diffuse_opaque' for m in (face.material,face.back_material)):
                raise ValueError('Separate front/back reflectance belongs to an opaque surface; an asymmetric glazing system requires its own measured photometry, not two coincident glass sheets.')
        return self


class Sensor(Model):
    id:Identifier
    source_basis:Basis
    point_xyz_m:Vector
    normal:Literal['horizontal_workplane_up']


class Accuracy(Model):
    source_basis:Basis
    ambient_bounces:int=Field(strict=True,ge=1,le=12)
    ambient_divisions:int=Field(strict=True,ge=256,le=131072)
    ambient_supersamples:int=Field(strict=True,ge=0,le=32768)
    per_process_timeout_seconds:int=Field(strict=True,ge=1,le=300)


class SourceSkyHour(Model):
    hour_of_year:int=Field(strict=True,ge=1,le=8760)
    altitude_deg:Annotated[Number,Field(ge=0,le=90)]
    azimuth_north_clockwise_deg:Annotated[Number,Field(ge=0,lt=360)]
    beam_horizontal_w_m2:Annotated[Number,Field(ge=0,le=3000)]
    diffuse_horizontal_w_m2:Annotated[Number,Field(ge=0,le=3000)]
    horizontal_illuminance_lx:Annotated[Number,Field(ge=0,le=1e6)]
    ground_reflectivity:Fraction

    @model_validator(mode='after')
    def no_imaginary_sun(self):
        if self.altitude_deg==0 and self.beam_horizontal_w_m2>0:
            raise ValueError('A source direct beam below the computed horizon needs source/time review; the engine cannot invent a solar altitude.')
        if self.horizontal_illuminance_lx>0 and self.beam_horizontal_w_m2+self.diffuse_horizontal_w_m2==0:
            raise ValueError('Positive source illuminance without either radiometric sky component needs its own source interpretation.')
        return self


def digest(value):
    import json
    return hashlib.sha256(json.dumps(value.model_dump(mode='json') if hasattr(value,'model_dump') else value,
        ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def runtime():
    import pyradiance as pr
    binaries={name:hashlib.sha256((pr.BINPATH/name).read_bytes()).hexdigest() for name in ['oconv','rtrace','gendaylit']}
    library={str(p.relative_to(pr.BINPATH.parent/'lib')):hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (pr.BINPATH.parent/'lib').rglob('*') if p.is_file()}
    return dict(wrapper='pyradiance',wrapper_version=version('pyradiance'),binaries_sha256=binaries,library_files_sha256=library,
        radiance_version=subprocess.run([str(pr.BINPATH/'rtrace'),'-version'],capture_output=True,check=True,timeout=10).stdout.decode().strip())


def scene_bytes(scene):
    s=scene if isinstance(scene,Scene) else Scene.model_validate(scene)
    def numbers(values):return ' '.join(format(float(x),'.17g') for x in values)
    lines=[]
    for ident,mat in sorted(s.materials.items()):
        if mat.kind=='diffuse_opaque':lines.append(f'void plastic m_{ident}\n0\n0\n5 {numbers(mat.rgb)} 0 0\n')
        else:lines.append(f'void glass m_{ident}\n0\n0\n3 {numbers(mat.rgb)}\n')
    for face in s.faces:
        modifier=f'm_{face.material}'
        if face.back_material is not None:
            # Fixed reviewed expression, never a user-supplied .cal program.
            modifier=f'side_{face.id}'
            lines.append(f'void mixfunc {modifier}\n4 m_{face.material} m_{face.back_material} if(Rdot,1,0) .\n0\n0\n')
        lines.append(f'{modifier} polygon f_{face.id}\n0\n0\n{3*len(face.vertices)} '+numbers([x for p in face.vertices for x in p])+'\n')
    return ''.join(lines).encode('ascii')


def _run(name,args,*,data=None,timeout=60):
    import pyradiance as pr
    import os
    env=dict(os.environ);env['RAYPATH']=str(pr.BINPATH.parent/'lib')
    try:
        return subprocess.run([str(pr.BINPATH/name),*args],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            check=True,timeout=timeout,env=env).stdout
    except subprocess.CalledProcessError as e:
        raise ArithmeticError('Radiance '+name+' failed: '+e.stderr.decode(errors='replace')[:1500]) from e
    except subprocess.TimeoutExpired as e:
        raise ArithmeticError('Radiance '+name+' exceeded the explicit process-time budget; no substitute daylight factor was used.') from e


class Tracer:
    """One immutable scene/octree; a temporary source octree per actual sky."""
    def __init__(self,scene,sensors,accuracy):
        self.scene=Scene.model_validate(scene);self.sensors=[Sensor.model_validate(s) for s in sensors]
        self.accuracy=Accuracy.model_validate(accuracy)
        if not self.sensors or len(self.sensors)>100 or len({s.id for s in self.sensors})!=len(self.sensors):
            raise ValueError('Ray tracing requires1–100 uniquely identified actual control points.')
        self.workspace=tempfile.TemporaryDirectory(prefix='penb-daylight-')
        self.root=Path(self.workspace.name);self.base=self.root/'scene.oct'
        try:self.base.write_bytes(_run('oconv',['-f','-'],data=scene_bytes(self.scene),timeout=self.accuracy.per_process_timeout_seconds))
        except BaseException:self.close();raise
        self.rays=('\n'.join(' '.join(format(v,'.17g') for v in s.point_xyz_m)+' 0 0 1' for s in self.sensors)+'\n').encode('ascii')
        self.params=['-h','-I+','-ab',str(self.accuracy.ambient_bounces),'-ad',str(self.accuracy.ambient_divisions),
            '-as',str(self.accuracy.ambient_supersamples),'-aa','0','-u-','-av','0','0','0']

    def close(self):self.workspace.cleanup()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()

    def raw(self,sky):
        # Sky bytes are produced by the reviewed generator below, never an
        # HTTP/user field. Raw Radiance text permits shell escapes and is not
        # part of the public input contract.
        if not isinstance(sky,GeneratedSky) or not math.isfinite(sky.illuminance_scale) or sky.illuminance_scale<0:
            raise ValueError('Only an internally generated finite photometric sky is accepted, not raw scene/command text.')
        octree=self.root/'hour.oct'
        octree.write_bytes(_run('oconv',['-f','-i',str(self.base),'-'],data=sky.data,timeout=self.accuracy.per_process_timeout_seconds))
        data=_run('rtrace',[*self.params,str(octree)],data=self.rays,timeout=self.accuracy.per_process_timeout_seconds)
        values=np.fromstring(data.decode('ascii'),sep=' ')
        if values.shape!=(3*len(self.sensors),) or not np.isfinite(values).all() or np.any(values<0):
            raise ArithmeticError('Radiance returned incomplete/nonphysical RGB irradiance at the actual control points.')
        # Radiance's documented photopic RGB conversion, not solar g/Uw.
        return (values.reshape(-1,3)@np.array([.263,.655,.082])*179.*sky.illuminance_scale).tolist()


def uniform_diffuse_sky(horizontal_illuminance_lx,ground_reflectivity=0.):
    value=float(horizontal_illuminance_lx)
    if not math.isfinite(value) or value<0:raise ValueError('Horizontal illuminance must be finite and nonnegative.')
    # Keep the traced radiance near1: the engine's float RGB accumulator
    # otherwise loses scale invariance when thousands of large identical
    # terms are summed. Linear optical transport permits the exact physical
    # source magnitude to be restored once in binary64, without changing sky
    # shape, materials, a reference target or an accuracy budget.
    rho=float(ground_reflectivity)
    if not math.isfinite(rho) or not 0<=rho<=1:raise ValueError('Ground visible reflectivity must be finite within0..1.')
    return GeneratedSky(('void glow skyglow\n0\n0\n4 1 1 1 0\n'
        'skyglow source sky\n0\n0\n4 0 0 1 180\n'+
        f'void glow groundglow\n0\n0\n4 {rho:.17g} {rho:.17g} {rho:.17g} 0\n'
        'groundglow source ground\n0\n0\n4 0 0 -1 180\n').encode('ascii'),value/(math.pi*179.))


def perez_sky(*,altitude_deg,azimuth_north_clockwise_deg,model_north_deg,beam_horizontal_w_m2,diffuse_horizontal_w_m2,ground_reflectivity):
    import pyradiance as pr
    values=[altitude_deg,azimuth_north_clockwise_deg,model_north_deg,beam_horizontal_w_m2,diffuse_horizontal_w_m2,ground_reflectivity]
    if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in values):
        raise ValueError('A finite source sky requires actual solar angles and horizontal radiation components.')
    if not 0<altitude_deg<=90 or beam_horizontal_w_m2<0 or diffuse_horizontal_w_m2<0 or not 0<=ground_reflectivity<=1:
        raise ValueError('Perez sky needs a sun above the horizon and physical horizontal components/albedo; source twilight is a separately declared diffuse method.')
    # ISO/model: clockwise from north. Radiance: west of south. The physical
    # project vertices stay unchanged; rotate only the actual sky direction.
    azimuth=(azimuth_north_clockwise_deg-model_north_deg+360)%360-180
    sky=pr.gendaylit(altitude=float(altitude_deg),azimuth=float(azimuth),dirhor=float(beam_horizontal_w_m2),
        diffhor=float(diffuse_horizontal_w_m2),grefl=float(ground_reflectivity),silent=False)
    return GeneratedSky(sky+b'\nskyfunc glow skyglow\n0\n0\n4 1 1 1 0\nskyglow source sky\n0\n0\n4 0 0 1 180\nskyglow source ground\n0\n0\n4 0 0 -1 180\n',1.)


def source_normalized_sky(hour,model_north_deg,accuracy):
    """Preserve source horizontal photometry and the declared sky shape.

    A Perez angular distribution is scaled to the independently supplied
    horizontal photopic illuminance. This is a physical source boundary,
    not normalization to a calculated lighting energy or a vendor result.
    Diffuse twilight is retained without an invented direct sun.
    """
    h=SourceSkyHour.model_validate(hour);a=Accuracy.model_validate(accuracy)
    if h.horizontal_illuminance_lx==0:
        return uniform_diffuse_sky(0.,h.ground_reflectivity),dict(method='source_zero_horizontal_illuminance',normalization_factor=0.)
    if h.altitude_deg==0:
        sky=uniform_diffuse_sky(h.horizontal_illuminance_lx,h.ground_reflectivity)
        method='declared_uniform_diffuse_twilight_normalized_to_source_illuminance'
    else:
        sky=perez_sky(altitude_deg=h.altitude_deg,azimuth_north_clockwise_deg=h.azimuth_north_clockwise_deg,
            model_north_deg=model_north_deg,beam_horizontal_w_m2=h.beam_horizontal_w_m2,
            diffuse_horizontal_w_m2=h.diffuse_horizontal_w_m2,ground_reflectivity=h.ground_reflectivity)
        method='Perez_distribution_normalized_to_source_horizontal_illuminance'
    with tempfile.TemporaryDirectory(prefix='penb-daylight-sky-') as td:
        path=Path(td)/'sky.oct';path.write_bytes(_run('oconv',['-f','-'],data=sky.data,timeout=a.per_process_timeout_seconds))
        values=np.fromstring(_run('rtrace',['-h','-I+','-ab','1','-ad',str(a.ambient_divisions),'-as',str(a.ambient_supersamples),
            '-aa','0','-u-','-av','0','0','0',str(path)],data=b'0 0 0 0 0 1\n',timeout=a.per_process_timeout_seconds).decode('ascii'),sep=' ')
    if values.shape!=(3,) or not np.isfinite(values).all() or np.any(values<0):
        raise ArithmeticError('The source-sky normalizer did not return a complete physical exterior horizontal photometry.')
    calculated=float(values@np.array([.263,.655,.082])*179.*sky.illuminance_scale)
    if calculated<=0:raise ArithmeticError('Positive source illuminance cannot be normalized from a zero sky; no constant daylight factor is substituted.')
    factor=h.horizontal_illuminance_lx/calculated
    return GeneratedSky(sky.data,sky.illuminance_scale*factor),dict(method=method,
        source_horizontal_illuminance_lx=h.horizontal_illuminance_lx,
        unnormalized_horizontal_illuminance_lx=calculated,normalization_factor=factor,
        normalized_horizontal_illuminance_lx=calculated*factor,source_radiation_clipped=False,
        sky_shape_is_not_a_prescribed_Czech_normative_model=True)


def calculate_series(scenes,sensors,hours,state_by_hour,accuracy,*,progress=None):
    """Transport source sky through the actual hourly geometric façade state.

    A caller preparing PENB must bind the complete8760 calendar, actual and
    reference profiles, geometry and façade controls. This lower component
    also accepts source-selected hours for independent physical checks.
    """
    from collections import OrderedDict
    cases={key:Scene.model_validate(value) for key,value in scenes.items()}
    points=[Sensor.model_validate(p) for p in sensors];weather=[SourceSkyHour.model_validate(h) for h in hours]
    a=Accuracy.model_validate(accuracy)
    if not points or len(points)>100 or len({p.id for p in points})!=len(points):
        raise ValueError('The complete daylight inventory requires1–100 unique real control points, including an all-dark year.')
    if not cases or len(cases)>8760 or not weather or len(weather)>8760 or len(state_by_hour)!=len(weather):
        raise ValueError('Daylight states and source climate need a matching nonempty hourly inventory.')
    if len({s.geometry_source_sha256 for s in cases.values()})!=1 or len({s.model_north_deg for s in cases.values()})!=1:
        raise ValueError('Façade-control states must share one source physical geometry and north convention.')
    clock=[h.hour_of_year for h in weather]
    if clock!=sorted(set(clock)) or set(state_by_hour)-set(cases):
        raise ValueError('Daylight source hours must be ordered/unique and every actual façade state must be defined.')
    if set(cases)-set(state_by_hour):raise ValueError('Unused geometric states are not part of the actual source-controlled series.')
    tracers=OrderedDict();rows=[];native_hours=0;methods={}
    try:
        for n,(h,key) in enumerate(zip(weather,state_by_hour)):
            if progress:progress(n,len(weather))
            if h.horizontal_illuminance_lx==0:
                values=[0.]*len(points);audit=dict(method='source_zero_horizontal_illuminance',normalization_factor=0.)
            else:
                sky,audit=source_normalized_sky(h,cases[key].model_north_deg,a)
                if key not in tracers:
                    tracers[key]=Tracer(cases[key],points,a)
                    if len(tracers)>4:tracers.popitem(last=False)[1].close()
                tracers.move_to_end(key);values=tracers[key].raw(sky);native_hours+=1
            methods[audit['method']]=methods.get(audit['method'],0)+1
            rows.append(dict(hour_of_year=h.hour_of_year,facade_state=key,control_point_illuminance_lx=dict(zip([p.id for p in points],values)),sky_audit=audit))
    finally:
        for tracer in tracers.values():tracer.close()
    return dict(method=METHOD,hours=len(rows),hourly=rows,source_hours_sha256=digest([h.model_dump(mode='json') for h in weather]),
        source_scene_sha256={key:digest(s) for key,s in cases.items()},source_sensors_sha256=digest([p.model_dump(mode='json') for p in points]),
        source_state_calendar_sha256=digest(state_by_hour),accuracy=a.model_dump(mode='json'),runtime=runtime(),
        traced_daylight_hours=native_hours,sky_method_counts=methods,actual_hourly_facade_state_applied=True,
        no_guessed_daylight_factor=True,photometric_source_is_not_solar_g=True,
        lighting_control_or_PENB_energy_not_calculated_by_this_component=True,
        independent_normative_validation_complete=False,whole_PENB_accepted=False,can_issue=False)


def mpo_sky_hours(ground_reflectivity):
    """The same immutable Czech regulatory climate, never a local EPW swap."""
    from . import penb_climate,penb_solar_iso
    values=([float(ground_reflectivity)]*8760 if type(ground_reflectivity) in (int,float) else ground_reflectivity)
    if not isinstance(values,list) or len(values)!=8760 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in values):
        raise ValueError('Visible ground reflectivity requires an explicit scalar or a complete8760 source calendar.')
    weather=penb_climate.hourly();catalog=penb_climate.catalogue()
    geometry=penb_solar_iso.sun_path([i//24+1 for i in range(8760)],[i%24+1 for i in range(8760)],
        catalog['latitude'],catalog['longitude'],catalog['utc_offset_hours'])
    hours=[SourceSkyHour(hour_of_year=i+1,altitude_deg=float(geometry['altitude_deg'][i]),
        azimuth_north_clockwise_deg=float(geometry['azimuth_north_clockwise_deg'][i]),
        beam_horizontal_w_m2=w['beam_horizontal_w_m2'],diffuse_horizontal_w_m2=w['diffuse_horizontal_w_m2'],
        horizontal_illuminance_lx=w['illuminance_lx'],ground_reflectivity=float(values[i])) for i,w in enumerate(weather)]
    return hours,dict(climate_sha256=penb_climate.EXPECTED_SHA256,climate_source_url=penb_climate.SOURCE,
        latitude_deg=catalog['latitude'],longitude_deg=catalog['longitude'],utc_offset_hours=catalog['utc_offset_hours'],
        clock='MPO-2001-hour-ending-UTC+1-no-DST',solar_geometry='ISO52010 common hourly midpoint, existing current implementation',
        photometry='Original MPO horizontal illuminance columnE retained; Perez distribution normalized to that independent photometric boundary.',
        diffuse_twilight_hours=sum(h.altitude_deg==0 and h.horizontal_illuminance_lx>0 for h in hours),
        twilight='Explicit uniform diffuse sky and declared visible-ground reflectivity; no direct sun invented or source hour discarded.',
        climate_or_normative_profile_changed=False)


IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
