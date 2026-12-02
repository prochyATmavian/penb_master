"""Hourly shared H/DHW plant accounting with one device time budget.

EN 15316-1 service / generation allocation structure; equipment performance
and available outputs are explicit source-backed inputs, not a heat-pump or
boiler part-load model. No service may use the same operating hour twice.
"""
from typing import Annotated, Literal
import hashlib
import numpy as np
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_energy_carriers import InputCarrier,COMBUSTIBLE,DELIVERED_HEAT
from . import penb_boiler,penb_fuel_basis,penb_heat_pump,penb_heat_pump_seasonal

VERSION='shared-heating-dhw-time-budget-2'


class BoilerTemperatures(Model):
    source_basis: Basis
    mean_water_c: float | list[float]
    return_water_c: float | list[float]
    ambient_c: float | list[float]

    def array(self,key,n):
        raw=getattr(self,key)
        if isinstance(raw,list):
            if len(raw)!=n:raise ValueError('Teploty společného kotle nemají odpovídající délku.')
            return np.asarray(raw,dtype=float)
        return np.full(n,raw,dtype=float)

    @model_validator(mode='after')
    def temperatures(self):
        for key,lo,hi in [('mean_water_c',0,110),('return_water_c',0,110),('ambient_c',-50,80)]:
            raw=getattr(self,key);a=np.asarray(raw,dtype=float)
            if isinstance(raw,list) and len(raw)!=8760:raise ValueError('Teplotní kalendář společného kotle musí mít 8760 hodin.')
            if not np.isfinite(a).all() or np.any((a<lo)|(a>hi)):raise ValueError('Neplatná teplota společného kotle.')
        m,r,a=[np.asarray(getattr(self,k)) for k in ['mean_water_c','return_water_c','ambient_c']]
        if np.any(r>m) or np.any(m<a):raise ValueError('Neslučitelné teploty vody a okolí společného kotle.')
        return self


class SharedBoiler(Model):
    equipment: penb_boiler.Equipment
    heating: BoilerTemperatures
    dhw: BoilerTemperatures
    standby: BoilerTemperatures
    recoverable_zone_id: str | None = Field(default=None,min_length=1,max_length=100)

    @model_validator(mode='after')
    def recovery(self):
        e=self.equipment
        if e.ambient_unrecoverable_fraction<1 and (e.standby_envelope_fraction or e.auxiliary_to_water_fraction<1) and self.recoverable_zone_id is None:
            raise ValueError('Využitelné ztráty společného kotle vyžadují přijímající tepelnou zónu.')
        return self


class AlternatingServiceProfile(penb_heat_pump.Profile):
    scope: Literal['alternating_heating_dhw_service_no_cycling']


class AlternatingHeatPump(Model):
    method: Literal['EN15316-4-2-A-6.6.3-alternating-dhw-first']
    source_basis: Basis
    heating: AlternatingServiceProfile
    dhw: AlternatingServiceProfile
    minimum_heating_load: Literal['reject', 'use_following_sources']

    @model_validator(mode='after')
    def hourly_service_maps(self):
        for profile in (self.heating, self.dhw):
            if profile.performance_map is None or not isinstance(profile.operating_conditions, list):
                raise ValueError('Střídavé TČ vyžaduje výkonovou mapu a 8 760 podmínek samostatně pro vytápění a TV.')
        if any(abs(h.source_inlet_c - w.source_inlet_c) > 1e-8
                for h, w in zip(self.heating.points, self.dhw.points, strict=True)):
            raise ValueError('Střídavé TČ musí používat shodnou vstupní teplotu společného zdroje tepla v každé hodině.')
        return self


class JointTemperatures(Model):
    source_inlet_c: float = Field(ge=-80., le=100.)
    heating_outlet_c: float = Field(ge=0., le=100.)
    dhw_outlet_c: float = Field(ge=0., le=100.)
    powered: bool


class JointOperatingPoint(JointTemperatures):
    heating_output_kw: float = Field(gt=0., le=1e6)
    dhw_output_kw: float = Field(gt=0., le=1e6)
    total_cop: float = Field(gt=1., le=20.,
        description='Zkušební poměr součtu obou výstupů k jednomu příkonu včetně pomocné energie zahrnuté ve zkoušce.')


class JointHeatPump(AlternatingHeatPump):
    joint_test_basis: Basis
    joint_operating_conditions_basis: Basis

    @model_validator(mode='after')
    def matching_joint_operating_conditions(self):
        for h, w, joint in zip(self.heating.points, self.dhw.points, self.joint_points, strict=True):
            if (abs(joint.source_inlet_c - h.source_inlet_c) > 1e-8
                    or abs(joint.heating_outlet_c - h.condenser_outlet_c) > 1e-8
                    or abs(joint.dhw_outlet_c - w.condenser_outlet_c) > 1e-8):
                raise ValueError('Zkušební bod společného provozu musí odpovídat hodinovým vstupním a výstupním teplotám obou služeb.')
        if not any(point.powered for point in self.joint_points):
            raise ValueError('Společný režim musí mít alespoň jeden doložený dostupný hodinový bod.')
        return self

    def joint_evidence(self):
        return dict(joint_test_basis=self.joint_test_basis.model_dump(mode='json'),
            joint_operating_conditions_basis=self.joint_operating_conditions_basis.model_dump(mode='json'),
            joint_control=self.control)

    def additional_joint_bases(self):
        return ()


class SimultaneousHeatPump(JointHeatPump):
    method: Literal['EN15316-4-2-5.9-tested-simultaneous-full-load']
    control: Literal['joint_full_load_first_then_dhw_then_heating']
    joint_points: list[JointOperatingPoint] = Field(min_length=8760, max_length=8760)


class JointLoadSetting(Model):
    heating_output_kw: float = Field(gt=0., le=1e6)
    dhw_output_kw: float = Field(gt=0., le=1e6)
    electricity_kw: float = Field(gt=0., le=1e6,
        description='Jediný zkušební příkon včetně pomocné elektřiny uvnitř hranice výrobku.')

    @model_validator(mode='after')
    def combined_cop(self):
        if not 1. < (self.heating_output_kw + self.dhw_output_kw) / self.electricity_kw <= 20.:
            raise ValueError('Společný příkon musí odpovídat fyzikálně přípustnému COP obou výstupů.')
        return self


class ModulatingJointPoint(JointTemperatures):
    settings: list[JointLoadSetting] = Field(min_length=2, max_length=32)


JointPriority = Literal['dhw_first', 'heating_first']
JointInterpolationCell = tuple[int, int] | tuple[int, int, int]


class ModulatingSimultaneousHeatPump(JointHeatPump):
    method: Literal['EN15316-4-2-5.9-tested-simultaneous-load-map']
    control: Literal['joint_priority_within_tested_map_then_dhw_then_heating']
    joint_control_basis: Basis
    joint_priority: JointPriority | Annotated[list[JointPriority], Field(min_length=8760, max_length=8760)]
    joint_points: list[ModulatingJointPoint] = Field(min_length=8760, max_length=8760)
    interpolation_basis: Basis | None = None
    interpolation_cells: list[JointInterpolationCell] = Field(default_factory=list, max_length=128,
        description='Indexy v doložené přímce či trojúhelníku mapy, kde lze lineárně interpolovat oba výkony a jeden příkon.')

    @model_validator(mode='after')
    def interpolation_domain(self):
        count = len(self.joint_points[0].settings)
        if any(len(point.settings) != count for point in self.joint_points):
            raise ValueError('Nastavení společné výkonové mapy musí zachovat shodné indexy ve všech hodinách.')
        if bool(self.interpolation_cells) != (self.interpolation_basis is not None):
            raise ValueError('Interpolace společného TČ vyžaduje doložené buňky mapy a pravidlo výrobce.')
        cells = {tuple(sorted(cell)) for cell in self.interpolation_cells}
        if len(cells) != len(self.interpolation_cells) or any(
                min(cell) < 0 or max(cell) >= count or len(set(cell)) != len(cell) for cell in cells):
            raise ValueError('Buňky společné výkonové mapy musejí mít jedinečné a platné indexy.')
        return self

    def joint_evidence(self):
        return dict(super().joint_evidence(), joint_control_basis=self.joint_control_basis.model_dump(mode='json'),
            joint_priority=self.joint_priority if isinstance(self.joint_priority,str) else 'hourly_control_schedule',
            joint_interpolation_basis=self.interpolation_basis.model_dump(mode='json') if self.interpolation_basis else None)

    def additional_joint_bases(self):
        return (self.joint_control_basis, self.interpolation_basis) if self.interpolation_basis else (self.joint_control_basis,)


class Source(Model):
    id: str = Field(min_length=1,max_length=100)
    kind: Literal['boiler','heat_pump','resistance','district']
    carrier: InputCarrier
    source_basis: Basis
    performance_basis: Literal['cop','seasonal_operating_factor','gross_calorific_value','net_calorific_value','delivered_heat_ratio']
    fuel_hhv_lhv_ratio: float | None = Field(default=None,ge=1,le=1.5)
    heating_performance: float = Field(gt=0,le=15)
    dhw_performance: float = Field(gt=0,le=15)
    heating_available_kw: float | list[float]
    dhw_available_kw: float | list[float]
    available_hours: float | list[float]
    auxiliary_active_w: float = Field(ge=0,le=1e5)
    auxiliary_standby_w: float = Field(ge=0,le=1e5)
    standby_heating_fraction: float | list[float]
    boiler: SharedBoiler | None = None
    seasonal_heat_pump: penb_heat_pump_seasonal.SeasonalHeatPump | None = None
    alternating_heat_pump: AlternatingHeatPump | None = Field(default=None, exclude_if=lambda value: value is None)
    simultaneous_heat_pump: Annotated[SimultaneousHeatPump | ModulatingSimultaneousHeatPump,
        Field(discriminator='method')] | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def curve_heat_pump(self):
        return self.simultaneous_heat_pump or self.alternating_heat_pump

    def array(self,key,nh=8760):
        value=getattr(self,key)
        if isinstance(value,list):
            if len(value)!=nh:raise ValueError('Hodinová řada sdíleného zdroje nemá odpovídající délku.')
            return np.asarray(value,dtype=float)
        return np.full(nh,value,dtype=float)

    def verify_curve_capacities(self):
        for use in ('heating', 'dhw'):
            profile = getattr(self.curve_heat_pump, use)
            expected = np.array([point.full_load_output_kw if point.powered else 0. for point in profile.points])
            if not np.any(expected) or not np.allclose(self.array(use+'_available_kw'), expected, rtol=1e-11, atol=1e-9):
                raise ValueError(f'Dostupný výkon samostatného režimu TČ pro {use} musí odpovídat hodinové výkonové křivce.')

    @model_validator(mode='after')
    def valid(self):
        from .penb_assessment_models import Generator
        if self.curve_heat_pump is not None:
            if (self.alternating_heat_pump is not None and self.simultaneous_heat_pump is not None
                    or self.kind != 'heat_pump' or self.carrier != 'electricity'
                    or self.seasonal_heat_pump is not None or self.boiler is not None
                    or self.heating_performance != 1. or self.dhw_performance != 1.
                    or self.auxiliary_active_w != 0.):
                raise ValueError('Společné TČ vyžaduje jednu metodu a nahrazuje konstantní COP a vnější aktivní příkon zdroje.')
            self.verify_curve_capacities()
        if self.seasonal_heat_pump is not None:
            if self.kind!='heat_pump' or self.carrier!='electricity' or self.boiler is not None or self.heating_performance!=1 or self.dhw_performance!=1:
                raise ValueError('Sezonní společné TČ nahrazuje souhrnné COP obou služeb; oba původní faktory musí být1.')
            for use in ['heating','dhw']:
                if np.any(self.array(use+'_available_kw')>0) and getattr(self.seasonal_heat_pump,use) is None:
                    raise ValueError('Sezonní zdroj potřebuje doložený faktor každé dostupné služby.')
        for value in [self.heating_performance,self.dhw_performance]:
            Generator(kind=self.kind,carrier=self.carrier,performance=value)
            if self.kind!='heat_pump' and self.performance_basis!='net_calorific_value' and value>1:raise ValueError('Účinnost sdíleného zdroje na spalné teplo nesmí převýšit 1.')
        expected=['seasonal_operating_factor'] if self.seasonal_heat_pump is not None else ['cop'] if self.kind=='heat_pump' else ['gross_calorific_value','net_calorific_value'] if self.kind=='boiler' else ['delivered_heat_ratio']
        if self.performance_basis not in expected:raise ValueError('Sdílený zdroj nemá správně doložený základ účinnosti: '+str(expected))
        if self.kind=='boiler' and self.carrier not in COMBUSTIBLE:raise ValueError('Kotel musí používat palivo.')
        if self.kind=='district' and self.carrier not in DELIVERED_HEAT:raise ValueError('Předání tepla vyžaduje odpovídající tepelný energonositel.')
        if self.boiler is not None:
            if self.kind!='boiler':raise ValueError('Podrobná kotlová metoda vyžaduje zdroj typu boiler.')
            if self.heating_performance!=1 or self.dhw_performance!=1 or self.auxiliary_active_w or self.auxiliary_standby_w:
                raise ValueError('Podrobný společný kotel nahrazuje souhrnné účinnosti i pomocné příkony; souběh by energii započetl dvakrát.')
            if any(np.any(self.array(k)>self.boiler.equipment.nominal_output_kw+1e-10) for k in ['heating_available_kw','dhw_available_kw']):
                raise ValueError('Dostupný výkon společného kotle přesahuje jeho jmenovitý výkon.')
        if self.kind=='boiler':
            ratio=self.boiler.equipment.fuel_hhv_lhv_ratio if self.boiler else self.fuel_hhv_lhv_ratio
            if self.boiler and (self.performance_basis!='gross_calorific_value' or self.fuel_hhv_lhv_ratio is not None and self.fuel_hhv_lhv_ratio!=ratio):
                raise ValueError('Podrobný kotel vyžaduje souhlasný základ a poměr spalného tepla.')
            penb_fuel_basis.to_net([0],self.performance_basis,ratio)
        elif self.fuel_hhv_lhv_ratio is not None:raise ValueError('Nespalovací zdroj nemá převod HHV/LHV.')
        for key in ['heating_available_kw','dhw_available_kw','available_hours','standby_heating_fraction']:
            values=self.array(key)
            if not np.isfinite(values).all() or np.any(values<0) or np.any(values>(1 if key in ['available_hours','standby_heating_fraction'] else 1e6)):
                raise ValueError('Neplatný dostupný výkon nebo doba provozu sdíleného zdroje.')
        return self


class Supply(Model):
    method: Literal['declared_performance_shared_time_budget']
    source_basis: Basis
    service_priority: Literal['dhw_first','heating_first']
    sources: list[Source] = Field(min_length=1,max_length=20)
    @model_validator(mode='after')
    def unique(self):
        if len({s.id for s in self.sources})!=len(self.sources):raise ValueError('Sdílené zdroje musí mít jedinečná ID.')
        pumps = [source for source in self.sources if source.curve_heat_pump is not None]
        if pumps and (self.service_priority != 'dhw_first' or len(pumps) != 1 or pumps[0] is not self.sources[0]
                or any(source.kind == 'heat_pump' for source in self.sources[1:])):
            raise ValueError('Hodinová bivalence vyžaduje přednost TV v samostatném režimu, jedno hlavní TČ a oddělené dohřevy.')
        return self


def heat_pump_handoff(supply):
    if supply is None or (pump := supply.sources[0].curve_heat_pump) is None:
        return None
    return dict(method=pump.method, primary_source_id=supply.sources[0].id, priority=supply.service_priority,
        supply_sha256=hashlib.sha256(supply.model_dump_json().encode()).hexdigest(),
        performance_maps={use: getattr(pump, use).performance_map.source_basis.model_dump(mode='json')
            for use in ('heating', 'dhw')},
        **(pump.joint_evidence() if isinstance(pump, JointHeatPump) else {}))


def verify_heat_pump_handoff(supply, services):
    provided = {key: services[key] for key in ('alternating_heat_pump_handoff','simultaneous_heat_pump_handoff')
        if key in services}
    handoff = heat_pump_handoff(supply)
    expected = {}
    if handoff is not None:
        key = 'simultaneous_heat_pump_handoff' if 'joint_test_basis' in handoff else 'alternating_heat_pump_handoff'
        expected[key] = handoff
    if provided != expected:
        raise ValueError('Modul 5 vyžaduje shodný rozpočet času a doložené výkonové podklady společného TČ z modulu 3.')


def joint_heat_pump_dispatch(pump, needs, budget):
    """One joint operating interval, followed by the existing separate modes."""
    if isinstance(pump, ModulatingSimultaneousHeatPump):
        from .penb_joint_heat_pump_map import dispatch

        hours, outputs, electric = dispatch(pump, needs, budget)
        capacities = {use: np.divide(output,hours,out=np.zeros_like(hours),where=hours>0.) for use, output in outputs.items()}
    else:
        capacities = {use: np.array([getattr(point, use+'_output_kw') if point.powered else 0.
            for point in pump.joint_points]) for use in ('heating','dhw')}
        limits = [np.divide(needs[use], power, out=np.zeros_like(budget), where=power>0.)
            for use, power in capacities.items()]
        hours = np.minimum(np.minimum(limits[0],limits[1]),budget)
        outputs = {use: power * hours for use, power in capacities.items()}
        cop = np.array([point.total_cop for point in pump.joint_points])
        electric = (outputs['heating'] + outputs['dhw']) / cop
    total = outputs['heating'] + outputs['dhw']
    heating_fraction = np.divide(outputs['heating'],total,out=np.zeros_like(total),where=total>0.)
    heating_electric = electric * heating_fraction
    return dict(hours=hours, capacities=capacities, outputs=outputs, electricity=electric,
        electricity_by_service={'heating':heating_electric, 'dhw':electric-heating_electric})


def evaluate(heating,dhw,case:Supply,*,period_hours=None,source_available_hours=None,
             source_available_power_kw=None,source_monthly_efficiency=None,
             solar_backup_auxiliary_by_service=None,solar_backup_auxiliary_source_id=None,
             solar_backup_thermal_loss_by_service=None,solar_backup_thermal_loss_source_id=None,
             solar_backup_auxiliary_equation=46,solar_backup_thermal_loss_equation=48,
             include_operating_series=False,heating_output_limits=None):
    needs={'heating':np.asarray(heating,dtype=float),'dhw':np.asarray(dhw,dtype=float)}
    nh=len(needs['heating'])
    if not nh or len(needs['dhw'])!=nh or any(not np.isfinite(v).all() or np.any(v<0) for v in needs.values()):
        raise ValueError('Potřeby sdílených služeb musí mít stejnou nenulovou délku a nezáporné konečné hodnoty.')
    curve_pump = case.sources[0].curve_heat_pump
    if curve_pump is not None and (period_hours is not None or nh != 8760):
        raise ValueError('Společné TČ s výkonovými křivkami vyžaduje 8 760 hodinových kroků.')
    duration=np.ones(nh) if period_hours is None else np.asarray(period_hours,dtype=float)
    if duration.shape!=(nh,) or not np.isfinite(duration).all() or np.any(duration<=0):
        raise ValueError('Sdílené zdroje vyžadují kladnou délku každého kroku.')
    heating_limits = {}
    if heating_output_limits is not None:
        if period_hours is not None or heating_output_limits.keys() - {s.id for s in case.sources}:
            raise ValueError('Meze výroby vytápění patří známým zdrojům v hodinovém výpočtu.')
        for sid, values in heating_output_limits.items():
            limit = np.asarray(values,dtype=float)
            if limit.shape != (nh,) or not np.isfinite(limit).all() or np.any(limit<0.):
                raise ValueError('Mez společné výroby vyžaduje úplnou nezápornou hodinovou řadu.')
            heating_limits[sid] = limit
    if curve_pump is not None and case.sources[0].id in heating_limits:
        raise ValueError('Hodinové výkonové křivky společného TČ mají vlastní pravidlo bivalence.')
    source_available_hours = source_available_hours or {}
    source_available_power_kw = source_available_power_kw or {}
    scheduled_ids = source_available_hours.keys() | source_available_power_kw.keys()
    if scheduled_ids and (period_hours is None or scheduled_ids - {s.id for s in case.sources}):
        raise ValueError('Samostatná dostupnost musí patřit ke známému zdroji a doloženým obdobím.')
    source_monthly_efficiency = source_monthly_efficiency or {}
    if source_monthly_efficiency and (period_hours is None or nh != 12
            or source_monthly_efficiency.keys() - {s.id for s in case.sources if s.kind == 'boiler' and s.boiler is None}):
        raise ValueError('Účinnosti vyžadují 12 měsíčních období a známý společný kotel bez podrobné metody.')
    solar_auxiliary = {}
    if solar_backup_auxiliary_by_service is not None:
        source = next((source for source in case.sources if source.id == solar_backup_auxiliary_source_id), None)
        equation = solar_backup_auxiliary_equation
        expected_services = {'dhw'} if equation == 12 else needs.keys()
        if (equation not in (12, 46) or period_hours is None or nh != 12 or source is None or source.boiler is not None
                or source.kind not in ('boiler', 'resistance')
                or (equation == 46 and (source.auxiliary_active_w or source.auxiliary_standby_w))
                or solar_backup_auxiliary_by_service.keys() != expected_services):
            raise ValueError(f'Rovnice {equation} vyžaduje určený měsíční záložní zdroj s doloženým účtem pomocné elektřiny.')
        for use, values in solar_backup_auxiliary_by_service.items():
            series = np.asarray(values, dtype=float)
            if series.shape != duration.shape or not np.isfinite(series).all() or np.any(series < 0.):
                raise ValueError(f'Pomocná elektřina podle rovnice {equation} musí pokrýt 12 měsíců a být nezáporná.')
            solar_auxiliary[use] = series
    reserved_solar_losses = {}
    if solar_backup_thermal_loss_by_service is not None:
        equation = solar_backup_thermal_loss_equation
        source = next((source for source in case.sources if source.id == solar_backup_thermal_loss_source_id), None)
        if (equation not in (13, 48) or period_hours is None or nh != 12 or source is None or source.boiler is not None
                or solar_backup_thermal_loss_by_service.keys() != needs.keys()):
            raise ValueError(f'Rovnice {equation} vyžaduje určený měsíční záložní zdroj pro rezervaci tepelného výkonu.')
        for use, values in solar_backup_thermal_loss_by_service.items():
            series = np.asarray(values, dtype=float)
            if (series.shape != duration.shape or not np.isfinite(series).all()
                    or np.any((series < 0.) | (series > needs[use]+1e-8))):
                raise ValueError(f'Tepelná ztráta podle rovnice {equation} musí ležet v měsíční potřebě služby.')
            reserved_solar_losses[use] = series
    remaining = {use: np.maximum(0., demand-reserved_solar_losses[use]) if reserved_solar_losses else demand.copy()
                 for use, demand in needs.items()}
    results={};details=[];maximum=0.
    for use in needs:
        results[use]=dict(carriers={},ambient=np.zeros(nh),auxiliary=np.zeros(nh),recoverable={},
            generator_input=np.zeros(nh),delivered=np.zeros(nh),generation_loss=np.zeros(nh),maximum_balance_error_kwh=0.,maximum_unmet_kwh=0.,sources=[])
        if include_operating_series:
            results[use]['operating_series'] = {}
    priority=['dhw','heating'] if case.service_priority=='dhw_first' else ['heating','dhw']
    for s in case.sources:
        assigned_solar_auxiliary = solar_auxiliary if s.id == solar_backup_auxiliary_source_id else {}
        assigned_solar_losses = reserved_solar_losses if s.id == solar_backup_thermal_loss_source_id else {}
        efficiencies = {}
        for use, values in source_monthly_efficiency.get(s.id, {}).items():
            series = np.asarray(values, dtype=float)
            maximum_efficiency = 1.2 if s.performance_basis == 'net_calorific_value' else 1.
            if (use not in needs or series.shape != duration.shape or not np.isfinite(series).all()
                    or np.any((series <= 0.) | (series > maximum_efficiency))):
                raise ValueError('Měsíční účinnost služby musí pokrýt 12 měsíců a respektovat palivový základ kotle.')
            efficiencies[use] = series
        if s.id in source_available_hours:
            budget = np.asarray(source_available_hours[s.id], dtype=float)
            if (s.available_hours != 1. or budget.shape != duration.shape or not np.isfinite(budget).all()
                    or np.any((budget < 0) | (budget > duration))):
                raise ValueError('Dostupnost zdroje musí ležet v délce období a nesmí se kombinovat s podílem dostupnosti.')
        else:
            budget = s.array('available_hours',nh)*duration
        powers = {}
        for use in priority:
            power=s.array(use+'_available_kw',nh)
            supplied_power = source_available_power_kw.get(s.id, {}).get(use)
            if supplied_power is not None:
                scheduled_power = np.asarray(supplied_power, dtype=float)
                if (scheduled_power.shape != duration.shape or not np.isfinite(scheduled_power).all()
                        or np.any((scheduled_power < 0) | (scheduled_power > power))):
                    raise ValueError('Dostupný výkon služby musí být v mezích deklarovaného výkonu zdroje.')
                power = scheduled_power
            powers[use] = power
        left = budget.copy()
        reserved_hours = {}
        if assigned_solar_losses:
            for use, reserved_heat in assigned_solar_losses.items():
                power = powers[use]
                if np.any((reserved_heat > 0.) & (power == 0.)):
                    raise ValueError(f'Vlastník rovnice {solar_backup_thermal_loss_equation} {s.id} nemá dostupný výkon pro rezervaci služby {use}.')
                reserved_hours[use] = np.divide(reserved_heat, power, out=np.zeros(nh), where=power>0.)
            reservation = sum(reserved_hours.values())
            if np.any(reservation > budget+1e-10):
                month = int(np.flatnonzero(reservation > budget+1e-10)[0])+1
                raise ValueError(f'Vlastník rovnice {solar_backup_thermal_loss_equation} {s.id} nemá v měsíci {month} dostatek času pro rezervaci ztrát.')
            left = np.maximum(0., budget-reservation)
        outputs = {}
        times = {}
        joint = None
        if s.simultaneous_heat_pump is not None:
            joint = joint_heat_pump_dispatch(s.simultaneous_heat_pump, remaining, left)
            left -= joint['hours']
            for use in needs:
                remaining[use] = np.maximum(0.,remaining[use]-joint['outputs'][use])
        for use in priority:
            power = powers[use]
            useful = np.minimum(remaining[use], power*left)
            if use=='heating' and s.id in heating_limits:
                useful = np.minimum(useful,heating_limits[s.id])
            operating_hours = np.divide(useful, power, out=np.zeros(nh), where=power>0.)
            if s.curve_heat_pump is not None and use == 'heating':
                model = s.curve_heat_pump
                minimum = np.array([point.minimum_continuous_load_ratio for point in model.heating.points])
                below_minimum = (useful > 0.) & (useful < power * left * (minimum - 1e-12))
                if model.minimum_heating_load == 'use_following_sources':
                    useful[below_minimum] = 0.
                # The modulating compressor runs continuously in the time left by priority DHW.
                operating_hours = np.where(useful > 0., left, 0.)
            left -= operating_hours
            remaining[use] -= useful
            outputs[use] = useful+assigned_solar_losses[use] if assigned_solar_losses else useful
            times[use] = operating_hours+reserved_hours[use] if reserved_hours else operating_hours
        runtime=times['heating']+times['dhw']+(joint['hours'] if joint is not None else 0.)
        if np.any(runtime>budget+1e-10):raise ArithmeticError('Sdílený zdroj spotřeboval jednu provozní hodinu vícekrát.')
        active_aux=runtime*s.auxiliary_active_w/1000
        standby_aux=np.maximum(0,budget-runtime)*s.auxiliary_standby_w/1000
        # Standby allocation requires its own source-backed calendar/fraction;
        # it is not inferred from annual totals or assigned to an arbitrary use.
        share_h=s.array('standby_heating_fraction',nh)
        equipment_rows={}
        if s.boiler is not None:
            b=s.boiler
            # The physical device owns one standby interval, not one per use.
            for use in needs:
                profile=getattr(b,use)
                equipment_rows[use]=penb_boiler.evaluate(b.equipment,outputs[use],times[use],
                    *[profile.array(k,nh) for k in ['mean_water_c','return_water_c','ambient_c']])
            idle=penb_boiler.evaluate(b.equipment,np.zeros(nh),np.maximum(0,budget-runtime),
                *[b.standby.array(k,nh) for k in ['mean_water_c','return_water_c','ambient_c']])
            standby_aux=idle['auxiliary_electricity_kwh']
        source_row=dict(id=s.id,kind=s.kind,carrier=s.carrier,source_basis=s.source_basis.model_dump(mode='json'),
            available_hours=float(budget.sum()),active_hours=float(runtime.sum()),
            **{('maximum_hourly_runtime' if period_hours is None else 'maximum_period_runtime'):float(runtime.max())},
            standby_auxiliary_kwh=float(standby_aux.sum()),performance_basis=s.performance_basis,services={})
        if solar_auxiliary:
            source_row.update(auxiliary_active_w=s.auxiliary_active_w, auxiliary_standby_w=s.auxiliary_standby_w,
                              standby_heating_fraction=share_h.tolist())
        if period_hours is not None:
            source_row['period_available_hours'] = budget.tolist()
        if joint is not None:
            source_row['joint_operation']=dict(method=s.simultaneous_heat_pump.method,
                **s.simultaneous_heat_pump.joint_evidence(),
                hours=float(joint['hours'].sum()), electricity_kwh=float(joint['electricity'].sum()),
                hours_with_joint_output=int(np.count_nonzero(joint['hours']>1e-9)),
                heat_by_service_kwh={use:float(values.sum()) for use,values in joint['outputs'].items()},
                electricity_by_service_kwh={use:float(values.sum()) for use,values in joint['electricity_by_service'].items()},
                allocation='EN15316-1 Eq28 proportional to the two joint heat outputs')
        allocated_aux=np.zeros(nh)
        auxiliary_override_delta=np.zeros(nh)
        for use in needs:
            r=results[use];q=outputs[use]+joint['outputs'][use] if joint is not None else outputs[use]
            performance = efficiencies.get(use, getattr(s,use+'_performance'))
            fuel=q/performance
            ambient=q-fuel if s.kind=='heat_pump' else np.zeros(nh)
            loss=fuel+ambient-q
            auxiliary=times[use]*s.auxiliary_active_w/1000+standby_aux*(share_h if use=='heating' else 1-share_h)
            native_auxiliary = auxiliary
            if use in assigned_solar_auxiliary:
                auxiliary = assigned_solar_auxiliary[use]
                auxiliary_override_delta += auxiliary - native_auxiliary
                unsupported = np.flatnonzero((auxiliary > 0.) & (q == 0.))
                if unsupported.size:
                    month = int(unsupported[0])+1
                    raise ValueError(f'Pomocná elektřina podle rovnice {solar_backup_auxiliary_equation} vyžaduje současný tepelný výstup zálohy '
                                     f'{s.id} pro službu {use} v měsíci {month}.')
            equipment_detail=None
            if s.curve_heat_pump is not None:
                profile = getattr(s.curve_heat_pump, use)
                intervals = np.flatnonzero(times[use] > 0.)
                fuel = np.zeros(nh)
                ambient = np.zeros(nh)
                included_auxiliary = 0.
                for i in intervals:
                    energy, included, source_heat, _, _, _ = penb_heat_pump.evaluate_operating_interval(
                        profile.at(i), outputs[use][i], times[use][i], i)
                    fuel[i] = energy
                    ambient[i] = source_heat
                    included_auxiliary += included
                if joint is not None:
                    joint_electric = joint['electricity_by_service'][use]
                    fuel += joint_electric
                    ambient += joint['outputs'][use] - joint_electric
                loss = np.zeros(nh)
                performance = float(q.sum() / fuel.sum()) if np.any(fuel) else None
                equipment_detail = dict(method=s.curve_heat_pump.method,
                    performance_map_basis=profile.performance_map.source_basis.model_dump(mode='json'),
                    operating_conditions_basis=profile.performance_at_actual_conditions_basis.model_dump(mode='json'),
                    active_hours=float(times[use].sum()), included_auxiliary_electricity_kwh=included_auxiliary,
                    included_auxiliary_is_part_of_generator_input=True)
            if s.seasonal_heat_pump is not None and (np.any(q) or getattr(s.seasonal_heat_pump,use) is not None):
                seasonal=penb_heat_pump_seasonal.evaluate(s.seasonal_heat_pump,q,service=use)
                fuel=seasonal['electricity_input_kwh'];ambient=seasonal['source_heat_kwh'];loss=np.zeros(nh)
                equipment_detail={k:v for k,v in seasonal.items() if not isinstance(v,np.ndarray)}
            if s.boiler is not None:
                share=share_h if use=='heating' else 1-share_h
                flows={k:v+idle[k]*share for k,v in equipment_rows[use].items() if k.endswith('_kwh') and k!='balance_error_kwh'}
                fuel=flows['fuel_input_hhv_kwh'];auxiliary=flows['auxiliary_electricity_kwh']
                loss=fuel-q
                if s.boiler.recoverable_zone_id is not None:
                    r['recoverable'].setdefault(s.boiler.recoverable_zone_id,np.zeros(nh))
                    r['recoverable'][s.boiler.recoverable_zone_id]+=flows['recoverable_to_room_kwh']
                physical_error=np.max(abs(fuel+auxiliary-q-flows['recoverable_to_room_kwh']-flows['unrecoverable_kwh']))
                if physical_error>1e-8:raise ArithmeticError('Neuzavřená fyzikální bilance služby společného kotle.')
                equipment_detail=dict(method=s.boiler.equipment.method,
                    operating_hours=float(times[use].sum()),
                    maximum_load_fraction=float(equipment_rows[use]['load_fraction'].max()),
                    standby_without_heating_kwh=float((idle['fuel_input_hhv_kwh']*share).sum()),
                    recoverable_zone_id=s.boiler.recoverable_zone_id,
                    source_basis=s.source_basis.model_dump(mode='json'),
                    annual_flows_kwh={k:float(v.sum()) for k,v in flows.items()},
                    standby_allocation_kwh=float((idle['fuel_input_hhv_kwh']*share).sum()),
                    maximum_balance_error_kwh=float(physical_error),
                    equipment_source_basis=s.boiler.equipment.source_basis.model_dump(mode='json'),
                    temperature_source_basis=getattr(s.boiler,use).source_basis.model_dump(mode='json'),
                    standby_temperature_source_basis=s.boiler.standby.source_basis.model_dump(mode='json'),
                    implementation_sha256=penb_boiler.IMPLEMENTATION_SHA256)
            fuel_audit=None
            if s.kind=='boiler':
                ratio=s.boiler.equipment.fuel_hhv_lhv_ratio if s.boiler else s.fuel_hhv_lhv_ratio
                fuel,fuel_audit=penb_fuel_basis.to_net(fuel,s.performance_basis,ratio)
                loss=fuel-q
            allocated_aux+=auxiliary
            r['carriers'].setdefault(s.carrier,np.zeros(nh));r['carriers'][s.carrier]+=fuel
            r['generator_input']+=fuel;r['delivered']+=fuel+ambient;r['ambient']+=ambient;r['auxiliary']+=auxiliary;r['generation_loss']+=loss
            item=dict(id=s.id,kind=s.kind,carrier=s.carrier,performance=performance.tolist() if use in efficiencies else performance,
                performance_basis=s.performance_basis,useful_output_kwh=float(q.sum()),carrier_input_kwh=float(fuel.sum()),
                fuel_basis_audit=fuel_audit,
                ambient_input_kwh=float(ambient.sum()),generation_loss_kwh=float(loss.sum()),auxiliary_kwh=float(auxiliary.sum()),active_hours=float(times[use].sum()),
                equipment_calculation=equipment_detail,source_basis=s.source_basis.model_dump(mode='json'))
            if period_hours is not None:
                item['period_flows'] = dict(
                    generator_output_kwh=q.tolist(), carrier_input_kwh=fuel.tolist(),
                    ambient_input_kwh=ambient.tolist(), auxiliary_kwh=auxiliary.tolist(),
                    active_hours=times[use].tolist())
                if solar_backup_auxiliary_equation == 12 and use in assigned_solar_auxiliary:
                    item['period_flows']['native_auxiliary_before_solar_override_kwh'] = native_auxiliary.tolist()
                if assigned_solar_losses:
                    item['period_flows'].update(reserved_solar_backup_loss_kwh=assigned_solar_losses[use].tolist(),
                        reserved_solar_backup_loss_hours=reserved_hours[use].tolist(),
                        period_available_power_kw=powers[use].tolist())
            r['sources'].append(item);source_row['services'][use]=item
            if include_operating_series and np.any(powers[use] > 0.):
                r['operating_series'][s.id] = dict(output=q, carrier_input=fuel, operating_hours=times[use],
                    available_power_kw=powers[use],
                    **(dict(joint_operating_hours=joint['hours'], joint_output=joint['outputs'][use],
                        joint_available_power_kw=joint['capacities'][use],
                        joint_electricity_kwh=joint['electricity_by_service'][use]) if joint is not None else {}))
        total_aux=(sum(v['auxiliary_electricity_kwh'] for v in equipment_rows.values())+standby_aux
                   if s.boiler is not None else active_aux+standby_aux)
        total_aux += auxiliary_override_delta
        error=float(np.max(abs(total_aux-allocated_aux)))
        if error>1e-8:raise ArithmeticError('Pomocná energie společného zdroje není správně rozdělena mezi služby.')
        maximum=max(maximum,error);details.append(source_row)
    for use,v in remaining.items():
        if v.max()>1e-8:
            n=int(v.argmax());interval='hodině' if period_hours is None else 'měsíci'
            raise ValueError(f'Sdílené zdroje nepokryjí {use} v {interval} {n+1}: chybí {v[n]:.6g} kWh; vytápění a TV nemohou současně využít celý výkon téhož zařízení.')
        error=float(np.max(abs(results[use]['delivered']-results[use]['generation_loss']-needs[use])))
        if error>1e-8:raise ArithmeticError('Sdílená výroba neuzavírá energii služby, prostředí a výrobních ztrát.')
        results[use]['maximum_balance_error_kwh']=error
        maximum=max(maximum,float(v.max()),error)
    locator=('ČSN EN 15316-4-2:2020 čl. 5.9 a 6.6.3, ČSN EN 15316-1:2018 čl. 6.7.1 a rovnice (28)'
        if case.sources[0].simultaneous_heat_pump is not None else
        'ČSN EN 15316-1:2018 §6.7.1.3, §6.8.2 a §6.9, str. 30–32; střídavé služby, doložené účinnosti, dostupné výkony a alokace pohotovosti, nikoli validace zařízení podle EN 15316-4.')
    return dict(**results,audit=dict(engine=VERSION,method=case.method,service_priority=case.service_priority,
        maximum_allocation_error_kwh=maximum,sources=details,shared_device_time_counted_once=True,
        equipment_performance_is_declared=any(s.boiler is None and s.curve_heat_pump is None for s in case.sources),
        detailed_boiler_sources=[s.id for s in case.sources if s.boiler is not None],full_czech_penb_validated=False,can_issue=False,
        source_locator=locator))
