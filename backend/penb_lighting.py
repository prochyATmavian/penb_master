"""Explicit hourly lighting controls; not an autonomous daylight/design model.

Read current ČSN EN15193-1+A1:2021 (513061), pp27–29,52–57 and
ČSN730331-1:2020 (511032), A.48–A.59, pp46–49, 2026-10-21.
The indoor-lux shortfall option is an explicit hourly boundary approximation
documented by current Energie help839/877, not a replacement for Annex F or
ISO10916 daylight/shading simulation. No vendor outputs are calculation inputs.
"""
import calendar
import hashlib
import math
from pathlib import Path
from typing import Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_daylight_receipt import Receipt

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
PREPARED_DAYLIGHT_METHOD='EN15193-1+A1:2021-source-prepared-hourly-FDS-FDC'


class Parameters(Model):
    source_basis: Basis
    specific_power_w_m2_lx: float = Field(ge=0,le=1)
    light_source_factor: float = Field(gt=0,le=20)
    maintenance_factor: float = Field(gt=0,le=1)
    constant_illuminance_factor: float = Field(gt=0,le=1)
    occupancy_control_factor: float = Field(ge=.8,le=1)
    occupancy_dependency: Literal['forced_one','standard_piecewise']
    daylight_method: Literal['declared_factors','explicit_indoor_lux_shortfall']
    controls_standby_power_w: float = Field(ge=0,le=1e6)
    emergency_charging_power_w: float = Field(ge=0,le=1e6)


class ReferenceOnlyParameters(Model):
    mode: Literal['assessed_as_reference']
    source_basis: Basis
    maintenance_factor: float = Field(gt=0,le=1)
    occupancy_dependency: Literal['forced_one','standard_piecewise']
    daylight_method: Literal['declared_factors','explicit_indoor_lux_shortfall']
    controls_standby_power_w: float = Field(ge=0,le=1e6)
    emergency_charging_power_w: float = Field(ge=0,le=1e6)


class Hour(Model):
    required_illuminance_lx: float = Field(ge=0,le=1e5)
    absence_factor: float = Field(ge=0,le=1)
    indoor_daylight_lx: float | None = Field(default=None,ge=0,le=1e6)
    daylight_dependency_factor: float | None = Field(default=None,ge=0,le=1)
    daylight_time_fraction: float | None = Field(default=None,ge=0,le=1)
    night_time_fraction: float | None = Field(default=None,ge=0,le=1,
        exclude_if=lambda value:value is None)
    controls_standby_fraction: float | None = Field(default=None,ge=0,le=1)
    emergency_charging_fraction: float | None = Field(default=None,ge=0,le=1)


class DaylightFactorHour(Model):
    """An external hourly daylight-method result, never a daylight-factor %.

    FDS describes the available natural light; FDC describes the installed
    control system's ability to use it.  Both belong to the same daylight
    part of this hour.  They are not an already multiplied FD.
    """
    month: int = Field(strict=True,ge=1,le=12)
    day: int = Field(strict=True,ge=1,le=31)
    hour_ending: int = Field(strict=True,ge=1,le=24)
    daylight_supply_factor: float = Field(strict=True,ge=0,le=1)
    daylight_control_factor: float = Field(strict=True,ge=0,le=1)
    daylight_time_fraction: float = Field(strict=True,ge=0,le=1)
    night_time_fraction: float = Field(strict=True,ge=0,le=1)
    required_illuminance_lx: float = Field(strict=True,ge=0,le=1e5)

    @model_validator(mode='after')
    def operating_time(self):
        if self.daylight_time_fraction+self.night_time_fraction>1:
            raise ValueError('Denní a noční doba provozu nesmí společně překročit jednu hodinu; zbytek je vypnutí.')
        return self


class DaylightControlPoint(Model):
    """The evaluated reference point of the lighting control, not a sensor claim."""
    source_basis: Basis
    source_point_id: str = Field(min_length=1,max_length=100)
    point_role: Literal['artificial_light_control_reference_point_on_workplane']
    coordinate_frame: Literal['project_model_xy_m']
    x_m: float = Field(strict=True,ge=-1e6,le=1e6)
    y_m: float = Field(strict=True,ge=-1e6,le=1e6)
    height_m: float = Field(strict=True,ge=0,le=20)


class SuppliedDaylightFactors(Model):
    """Source-bound input to energy accounting, not a geometric generator.

    A syntactically valid source label does not certify the external
    calculation.  The caller must retain the actual daylight calculation
    and its applicability; the energy accounting audit checks faithful
    use of these operands separately from the external-method review.
    """
    method: Literal['EN15193-1+A1:2021-supplied-hourly-FDS-FDC']
    purpose: Literal['actual','reference']
    input_definition: Literal['daylight_portion_supply_factor_FDS_before_FDC_and_tD']
    source_basis: Basis
    external_daylight_method: Literal['EN15193-1+A1:2021-F9-radiosity','EN15193-1+A1:2021-F9-ray-tracing','ISO10916',
        'EN15193-1+A1:2021-source-prepared-hourly-FDS-FDC'] = Field(
        description='Source-declared preparation of the hourly factors. The source-prepared route imports specialist/external calculation operands without claiming radiosity, ray tracing or certification of the external method. All source, actual/reference, control-point and clock requirements still apply.')
    external_method_source_basis: Basis = Field(
        description='Retained source of the external preparation or calculation method; a source label is not a validation or approval flag.')
    control_point: DaylightControlPoint
    control_source_basis: Basis
    time_basis: Literal['EN15193-Eq10-operating-times-before-FD-FO-FC']
    operating_time_source_basis: Basis
    source_zone_id: str = Field(min_length=1,max_length=100)
    evaluated_area_m2: float = Field(strict=True,gt=0,le=1e7)
    working_plane_height_m: float = Field(strict=True,ge=0,le=20)
    spatial_basis: Literal['single_uniform_control_zone']
    shading_source_basis: Basis
    climate_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    profile_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    calendar_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    clock: Literal['MPO-2001-hour-ending-UTC+1-no-DST']
    hours: list[DaylightFactorHour] = Field(min_length=8760,max_length=8760)

    @model_validator(mode='after')
    def time_axis(self):
        if self.control_point.height_m!=self.working_plane_height_m:
            raise ValueError('Výška referenčního bodu regulace neodpovídá doložené pracovní rovině.')
        expected=[(m,d,h) for m in range(1,13)
            for d in range(1,calendar.monthrange(2001,m)[1]+1) for h in range(1,25)]
        if [(r.month,r.day,r.hour_ending) for r in self.hours]!=expected:
            raise ValueError('Řada denního světla vyžaduje úplný chronologický kalendář8760 hodin bez letního času.')
        # Availability may remain positive during an OFF daylight hour.
        # Only the project weather check can identify a true dark hour;
        # tD=0 by itself says nothing about the external daylight supply.
        return self


class Request(Model):
    parameters: Parameters
    floor_area_m2: float = Field(gt=0,le=1e7)
    lighting_heat_fraction: float = Field(ge=0,le=1)
    required_lux_includes_usage_and_area_factor_confirmed: Literal[True]
    hours: list[Hour] = Field(min_length=1,max_length=8760)

    @model_validator(mode='after')
    def boundaries(self):
        for h in self.hours:
            if self.parameters.daylight_method=='declared_factors':
                if h.daylight_dependency_factor is None or h.daylight_time_fraction is None or h.indoor_daylight_lx is not None:
                    raise ValueError('Deklarovaná metoda vyžaduje F_D a denní časový podíl, bez souběžného vstupu lx.')
                if h.night_time_fraction is not None and h.daylight_time_fraction+h.night_time_fraction>1:
                    raise ValueError('Denní a noční doba provozu nesmí společně překročit jednu hodinu.')
            elif h.indoor_daylight_lx is None or h.daylight_dependency_factor is not None or h.daylight_time_fraction is not None or h.night_time_fraction is not None:
                raise ValueError('Hodinový deficit osvětlenosti vyžaduje výslovné vnitřní denní lx; nepřičítá se další F_D.')
            for power,key in [(self.parameters.controls_standby_power_w,'controls_standby_fraction'),
                              (self.parameters.emergency_charging_power_w,'emergency_charging_fraction')]:
                if power and getattr(h,key) is None:raise ValueError('Nenulový pohotovostní příkon potřebuje explicitní hodinový provoz: '+key)
        return self


class AuxiliaryCalendar(Model):
    source_basis:Basis
    controls_standby_fractions:list[float]=Field(min_length=8760,max_length=8760)
    emergency_charging_fractions:list[float]=Field(min_length=8760,max_length=8760)

    @model_validator(mode='after')
    def fractions(self):
        if any(not 0<=v<=1 for v in self.controls_standby_fractions+self.emergency_charging_fractions):
            raise ValueError('Standby/emergency charging calendars require physical fractions0..1 for every hour.')
        return self


class ProjectLighting(Model):
    parameters: Parameters | ReferenceOnlyParameters
    daylight_basis: Basis
    unshaded_daylight_factor_percent: float | None = Field(default=None,ge=0,le=100,
        exclude_if=lambda value:value is None)
    shading_multiplier: float | list[float] | None = Field(default=None,
        exclude_if=lambda value:value is None)
    daylight_factors: SuppliedDaylightFactors | None = Field(default=None,
        exclude_if=lambda value:value is None)
    reference_daylight_factors: SuppliedDaylightFactors | None = Field(default=None,
        exclude_if=lambda value:value is None)
    absence_method: Literal['constant','profile_occupancy']
    constant_absence_factor: float | None = Field(default=None,ge=0,le=1)
    auxiliary_calendar: AuxiliaryCalendar | None = Field(default=None,exclude_if=lambda value:value is None)
    native_daylight_preparation: Receipt | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Optional source/context integrity receipt of native F9 geometry preparation; not a certification or independent acceptance.')

    @model_validator(mode='after')
    def scope(self):
        if self.native_daylight_preparation is not None:
            from .penb_daylight_radiance import digest
            receipt=self.native_daylight_preparation
            if self.parameters.daylight_method!='declared_factors' or self.daylight_factors is None or self.reference_daylight_factors is None:
                raise ValueError('Native daylight geometry needs its own actual/reference hourly FDS/FDC operands.')
            if digest(self.daylight_factors)!=receipt.actual_factors_sha256 or digest(self.reference_daylight_factors)!=receipt.reference_factors_sha256:
                raise ValueError('Native daylight operands were modified after geometric calculation.')
        if self.parameters.daylight_method=='declared_factors':
            actual=self.daylight_factors
            reference=self.reference_daylight_factors
            if reference is None or (actual is None and not isinstance(self.parameters,ReferenceOnlyParameters)):
                raise ValueError('Deklarované projektové činitele vyžadují vlastní zdrojovou řadu FDS/FDC hodnocené i referenční budovy.')
            if (actual is not None and actual.purpose!='actual') or reference.purpose!='reference':
                raise ValueError('Hodnocená a referenční řada denního světla mají samostatně přiřazený účel.')
            actual=actual or reference
            for key in ('x_m','y_m','height_m','coordinate_frame'):
                if getattr(actual.control_point,key)!=getattr(reference.control_point,key):
                    raise ValueError('Vymezená společná referenční větev zachovává fyzický bod regulace hodnocené budovy.')
            if any(a.daylight_control_factor!=r.daylight_control_factor for a,r in
                    zip(actual.hours,reference.hours)):
                raise ValueError('Hodinová referenční regulace denního světla dědí nevyjmenovaný fyzický činitel FDC hodnocené budovy, nikoli měsíční FD,R.')
            if any((a.daylight_time_fraction,a.night_time_fraction)!=(r.daylight_time_fraction,r.night_time_fraction)
                    for a,r in zip(actual.hours,reference.hours)):
                raise ValueError('Společný referenční profil zachovává zdrojové provozní časy tD/tN před regulací FD,FO,FC.')
            if self.unshaded_daylight_factor_percent is not None or self.shading_multiplier is not None:
                raise ValueError('FDS/FDC se nesčítají s D, násobitelem clon nebo deficitem vnitřních lx.')
        elif (self.daylight_factors is not None or self.reference_daylight_factors is not None or self.unshaded_daylight_factor_percent is None
                or self.shading_multiplier is None):
            raise ValueError('Deficit lx vyžaduje D a násobitel clon bez souběžné řady FDS/FDC.')
        if (self.parameters.controls_standby_power_w or self.parameters.emergency_charging_power_w) and self.auxiliary_calendar is None:
            raise ValueError('Nenulové pohotovostní/nouzové příkony vyžadují zdrojové hodinové kalendáře v auxiliary_calendar.')
        if (self.absence_method=='constant')!=(self.constant_absence_factor is not None):
            raise ValueError('Konstantní absence vyžaduje hodnotu; profilová absence ji současně nepoužívá.')
        values=self.shading_multiplier if isinstance(self.shading_multiplier,list) else ([] if self.shading_multiplier is None else [self.shading_multiplier])
        if isinstance(self.shading_multiplier,list) and len(values)!=8760:raise ValueError('Stavy clon musí pokrýt přesně 8760 hodin.')
        if any(type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=1 for x in values):raise ValueError('Optický násobitel denního světla musí být konečný od0 do1.')
        return self


def occupancy_factor(absence,control,mode):
    if mode=='forced_one':return 1.
    if absence<.2:return 1-(1-control)*absence/.2
    if absence<.9:return control+.2-absence
    return (7-10*control)*(absence-1)


def calculate(c:Request):
    p=c.parameters;rows=[]
    maintenance_correction=.8/p.maintenance_factor
    for h in c.hours:
        fo=occupancy_factor(h.absence_factor,p.occupancy_control_factor,p.occupancy_dependency)
        if p.daylight_method=='declared_factors':
            # Legacy standalone inputs omitted tN and explicitly treated the
            # entire hour as active. New source-bound project inputs always
            # provide tD AND tN: any remainder is OFF, never extra night use.
            fd=(1-h.daylight_time_fraction*(1-h.daylight_dependency_factor)
                if h.night_time_fraction is None else
                h.daylight_time_fraction*h.daylight_dependency_factor+h.night_time_fraction)
        else:
            fd=max(0.,1-h.indoor_daylight_lx/h.required_illuminance_lx) if h.required_illuminance_lx else 0.
        power=c.floor_area_m2*p.specific_power_w_m2_lx*h.required_illuminance_lx*p.light_source_factor*maintenance_correction
        illumination=power*p.constant_illuminance_factor*fo*fd
        standby=p.controls_standby_power_w*(h.controls_standby_fraction or 0)+p.emergency_charging_power_w*(h.emergency_charging_fraction or 0)
        total=illumination+standby
        rows.append(dict(equivalent_installed_power_w=power,occupancy_factor=fo,whole_hour_daylight_factor=fd,
            illumination_wh=illumination,standby_wh=standby,total_wh=total,
            internal_heat_wh=total*c.lighting_heat_fraction))
    return dict(method='EN15193-1:2017+A1:2021-explicit-hourly-controls',
        implementation_sha256=IMPLEMENTATION_SHA256,source_basis=p.source_basis.model_dump(mode='json'),
        hours=len(rows),hourly=rows,total_kwh=sum(r['total_wh'] for r in rows)/1000,
        maintenance_power_correction=maintenance_correction,lighting_heat_fraction=c.lighting_heat_fraction,
        reviewed_locator='EN15193-1+A1 §6.4.3 eq4–11; AnnexC C.1/C.2/C.4; ČSN730331-1:2020 A.48–A.59',
        daylight_method=p.daylight_method,full_daylight_model_executed=False,
        limitation=('Source-supplied hourly daylight/control input; this component does not generate or authenticate the external AnnexF/ISO10916 geometry, photometry or shading calculation.'
            if p.daylight_method=='declared_factors' else
            'Explicit hourly input/control component; indoor-lux shortfall does not verify AnnexF/ISO10916 daylight geometry, blind optics or full Czech/reference building.'),
        can_issue=False,full_czech_penb_validated=False)


def reference_parameters(parameters, residential):
    prescribed=dict(specific_power_w_m2_lx=.032,
        light_source_factor=1.7 if residential else 1.1,
        constant_illuminance_factor=1.,occupancy_control_factor=1.)
    if isinstance(parameters,ReferenceOnlyParameters):
        return Parameters(**parameters.model_dump(exclude={'mode'}),**prescribed)
    return parameters.model_copy(update=prescribed)


def project(c:ProjectLighting,profile,weather,area,heat_fraction,reference=False,residential=False):
    if isinstance(c.parameters,ReferenceOnlyParameters) and not reference:
        raise ValueError('Hodinové osvětlení bez parametrů svítidel vyžaduje referenční výpočet.')
    p=reference_parameters(c.parameters,residential) if reference else c.parameters
    design=profile['design_occupancy_m2_unit']
    if c.absence_method=='profile_occupancy' and (not isinstance(design,(int,float)) or design<=0):
        raise ValueError('Profilová absence vyžaduje doloženou návrhovou hustotu obsazenosti.')
    if len(profile['hours'])!=8760 or len(weather)!=8760:raise ValueError('Osvětlení vyžaduje společný úplný hodinový kalendář.')
    factor_source=c.reference_daylight_factors if reference else c.daylight_factors
    if factor_source is not None and abs(factor_source.evaluated_area_m2-area)>64*math.ulp(max(1.,area)):
        raise ValueError('Plocha zdrojového výpočtu denního světla neodpovídá osvětlené ploše zóny.')
    hours=[]
    for n,(h,w) in enumerate(zip(profile['hours'],weather)):
        density=h['occupancy_m2_person']
        absence=c.constant_absence_factor if c.absence_method=='constant' else (max(0.,min(1.,1-design/density)) if density and density>0 else 1.)
        operands=dict(required_illuminance_lx=(h['illuminance_lx'] or 0)*(h['lighting_usage'] or 0),absence_factor=absence)
        if c.auxiliary_calendar is not None:
            operands.update(controls_standby_fraction=c.auxiliary_calendar.controls_standby_fractions[n],
                emergency_charging_fraction=c.auxiliary_calendar.emergency_charging_fractions[n])
        if p.daylight_method=='declared_factors':
            supplied=factor_source.hours[n]
            stamp=(supplied.month,supplied.day,supplied.hour_ending)
            if (stamp!=(h['month'],h['day'],h['hour_ending']) or
                    stamp!=(w['month'],w['day'],w['hour_end'])):
                raise ValueError('Řada FDS/FDC neodpovídá právě použitému profilu a klimatickému kalendáři.')
            if w['illuminance_lx']<=0 and (supplied.daylight_time_fraction or supplied.daylight_supply_factor):
                raise ValueError('Řada FDS/FDC obsahuje denní světlo v noční hodině použitého klimatu.')
            required=operands['required_illuminance_lx']
            if abs(supplied.required_illuminance_lx-required)>64*math.ulp(max(1.,required)):
                raise ValueError('Řada FDS/FDC byla připravena pro jinou požadovanou osvětlenost nebo provozní profil.')
            # The national FD,R=.8/1 is explicitly a MONTHLY parameter.
            # Unlisted hourly physical daylight/control inputs are inherited
            # under Annex1(2); do not overwrite FDC with that monthly FD.
            operands.update(daylight_dependency_factor=1-supplied.daylight_supply_factor*supplied.daylight_control_factor,
                daylight_time_fraction=supplied.daylight_time_fraction,night_time_fraction=supplied.night_time_fraction)
        else:
            shade=c.shading_multiplier[n] if isinstance(c.shading_multiplier,list) else c.shading_multiplier
            operands['indoor_daylight_lx']=w['illuminance_lx']*c.unshaded_daylight_factor_percent/100*shade
        hours.append(Hour(**operands))
    r=calculate(Request(parameters=p,floor_area_m2=area,lighting_heat_fraction=heat_fraction,
        required_lux_includes_usage_and_area_factor_confirmed=True,hours=hours))
    r['daylight_basis']=c.daylight_basis.model_dump(mode='json');r['reference_parameters_applied']=reference
    if c.auxiliary_calendar is not None:
        r['auxiliary_calendar_source_basis']=c.auxiliary_calendar.source_basis.model_dump(mode='json')
        r['auxiliary_reference_policy']='inherit_unlisted_physical_auxiliary_power_and_source_calendar_under_264_Annex1_2'
    if factor_source is not None:
        r['supplied_daylight_factors']=dict(method=factor_source.method,
            purpose=factor_source.purpose,input_definition=factor_source.input_definition,
            source_basis=factor_source.source_basis.model_dump(mode='json'),
            control_source_basis=factor_source.control_source_basis.model_dump(mode='json'),
            shading_source_basis=factor_source.shading_source_basis.model_dump(mode='json'),
            source_zone_id=factor_source.source_zone_id,
            generated_daylight_geometry=False,
            external_daylight_method=factor_source.external_daylight_method,
            external_method_source_basis=factor_source.external_method_source_basis.model_dump(mode='json'),
            control_point=factor_source.control_point.model_dump(mode='json'),
            external_daylight_algorithm_executed_by_this_engine=False,
            external_daylight_result_physical_accuracy_verified=False,
            reference_daylight_control_policy='inherit_actual_hourly_under_CZ264_Annex1_2')
        if factor_source.external_daylight_method==PREPARED_DAYLIGHT_METHOD:
            r['supplied_daylight_factors'].update(
                input_adapter='source_prepared_hourly_FDS_FDC_operands',
                external_preparation_method_certified_by_this_engine=False,
                ray_tracing_or_radiosity_claimed_by_adapter=False)
        if c.native_daylight_preparation is not None:
            r['native_daylight_preparation']=dict(method=c.native_daylight_preparation.method,
                receipt_sha256=__import__('backend.penb_daylight_radiance',fromlist=['digest']).digest(c.native_daylight_preparation),
                upstream_native_ray_tracing_executed=True,ray_tracing_reexecuted_by_energy_accounting=False,
                source_checksum_is_not_authentication=True,external_daylight_result_physical_accuracy_verified=False)
    r['reference_building_accepted']=False
    return r
