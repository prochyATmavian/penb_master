"""Source-bound active AHU and9504-step moisture composition.

Selected current EN16798-5-1 clauses53-70/80-84 are combined with the
existing ISO52016 moisture and humidifier components. No carrier input for
heating or cooling is guessed here: useful coil ports feed their selected
generator. Cooling/dehumidification purposes follow Eq81 rather than a
latent-only shortcut. Independent actual/reference contexts are required.
"""
from __future__ import annotations
import calendar,hashlib,math
from pathlib import Path
from typing import Annotated,Literal
import re
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_humidity_path as moisture,penb_steam_humidity as steam
from . import penb_m5_coil_boundary as m5_coil
from .penb_active_ahu_models import BoundActiveSupply,Role,Digest,Temperature,digest,climate_signature,YEAR,WARMUP,background_airflow
from .penb_active_moisture_network import Network as MoistureNetwork
from .penb_active_central_ahu import Group as CentralGroup

METHOD='CSN-EN16798-5-1-source-bound-active-annual-v1'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Nonnegative=Annotated[float,Field(strict=True,ge=0,le=1e8)]
Fraction=Annotated[float,Field(strict=True,ge=0,le=1)]
Vector=Annotated[list[Nonnegative],Field(min_length=YEAR,max_length=YEAR)]
Temperatures=Annotated[list[Temperature],Field(min_length=YEAR,max_length=YEAR)]
PercentVector=Annotated[list[Annotated[float,Field(strict=True,ge=0,le=100)]],Field(min_length=YEAR,max_length=YEAR)]


class CoolingCoil(Model):
    source_basis: Basis
    fluid_boundary_basis: Basis
    constants_basis: Basis
    bypass_factor: float=Field(ge=0,lt=1)
    temperature_efficiency: float=Field(gt=0,le=1)
    saturation_c1: float=Field(gt=0,le=100)
    saturation_c2: float=Field(gt=0,le=1e5)
    saturation_c3: float=Field(gt=80,le=1000)
    minimum_fluid_inlet_c: Temperatures
    available_useful_capacity_kw: Vector
    controller: Literal['modulate_fluid_temperature_to_required_exchange_with_documented_cold_limit',
        'NO_CTRL53a_M4_total_exchange80_modulation_in_nonfreezing_surface_domain']
    noctrl_m4_controller_basis:Basis | None=Field(default=None,exclude_if=lambda v:v is None)
    m5_intermediate_boundary:m5_coil.Boundary | None=Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def effectiveness_boundary(self):
        if (self.controller==m5_coil.NOCTRL)!=(self.noctrl_m4_controller_basis is not None):
            raise ValueError('Vlastní skutečný M4 regulátor NO_CTRL potřebuje samostatný podklad; není výchozím řízeným53b.')
        if self.m5_intermediate_boundary is not None and (self.saturation_c1,self.saturation_c2,self.saturation_c3)!=(11.9083,4110.34,235.):
            raise ValueError('Výslovná mezivrstva B8 potřebuje tytéž ověřené konstanty, nikoli skrytou jinou korelaci.')
        if self.temperature_efficiency>1-self.bypass_factor+1e-12:
            raise ValueError('Overall cooling temperature effectiveness cannot exceed the non-bypassed air fraction for this single mixing-coil model.')
        return self


class HeatingCoil(Model):
    source_basis: Basis
    fluid_boundary_basis: Basis
    temperature_efficiency: float=Field(gt=0,le=1)
    maximum_fluid_inlet_c: Temperatures
    available_useful_capacity_kw: Vector
    controller: Literal['modulate_useful_heat_to_supply_target_with_documented_hot_limit']


from .penb_steam_room_loss import Source as SteamRoomLoss


class SteamGeneration(Model):
    source_basis: Basis
    performance: steam.Performance
    energy_method: steam.EnergyMethod
    room_loss: SteamRoomLoss | None=Field(default=None,exclude_if=lambda v:v is None)


class ZoneAHU(Model):
    zone_id: str=Field(min_length=1,max_length=100)
    source_basis: Basis
    control_basis: Basis
    flow_scope: Literal['single_zone_all_outdoor_balanced_no_duct_leakage_or_shared_split',
        'central_shared_all_outdoor_balanced_no_duct_leakage_or_exchange','central_shared_balanced_post_recovery_recirculation_tight_ducts']
    air_volume_m3: float=Field(gt=0,le=1e7)
    site_altitude_m: float=Field(ge=-500,le=9000)
    initial_humidity_ratio_kg_kg: moisture.Ratio
    initialization_basis: Basis
    minimum_zone_rh_percent: PercentVector
    maximum_zone_rh_percent: PercentVector
    internal_water_kg_h: Vector
    internal_water_basis: Basis
    unrecovered_flow_m3_h: Vector
    unrecovered_flow_basis: Basis
    supply_target_temperature_c: Temperatures
    sensible_recovery_efficiency: Fraction
    moisture_recovery_efficiency: Fraction
    reference_annual_heating_recovery_efficiency: Fraction | None
    reference_annual_moisture_recovery_efficiency: Fraction | None
    reference_recovery_parameter_basis: Basis | None
    reference_hourly_recovery_method_basis: Basis | None
    recovery_operation_fraction: Annotated[list[Fraction],Field(min_length=YEAR,max_length=YEAR)]
    recovery_basis: Basis
    cooling_coil: CoolingCoil | None
    heating_coil: HeatingCoil | None
    heating_coil_position: Literal['before_humidifier','after_humidifier'] | None
    heating_coil_position_basis: Basis | None
    humidifier: moisture.Humidifier | None
    steam_generation: SteamGeneration | None
    # Adiabatic reheat ownership cannot be silently selected by this adapter.
    adiabatic_reheat_service: Literal['heating','humidity'] | None
    adiabatic_reheat_allocation_basis: Basis | None
    dehumidification_reheat_service: Literal['heating','humidity'] | None
    dehumidification_reheat_allocation_basis: Basis | None
    supply_fan_temperature_rise_k: Annotated[list[Annotated[float,Field(ge=0,le=30)]],Field(min_length=YEAR,max_length=YEAR)]
    fan_heat_basis: Basis
    fan_heat_method: Literal['source_documented_zero_outside_air','existing_fan_book_sensible_fraction']
    fan_heat_fraction_to_supply: Fraction | None
    fan_heat_fraction_basis: Basis | None
    fan_energy_accounting: Literal['existing_ventilation_ledger_once']
    auxiliary_electricity_kwh: Vector
    auxiliary_accounting: Literal['existing_ventilation_ledger','additional_ventilation_electricity']
    auxiliary_basis: Basis
    additional_room_convective_gain_w: Annotated[list[Annotated[float,Field(ge=-1e7,le=1e7)]],Field(min_length=YEAR,max_length=YEAR)]
    room_heat_basis: Basis

    @model_validator(mode='after')
    def routes(self):
        if self.steam_generation is not None and self.steam_generation.room_loss is not None:
            raise ValueError('Ztráta parního zdroje do skutečné místnosti potřebuje podrobnou VZT s vlastním příjemcem.')
        if self.cooling_coil is not None and (self.cooling_coil.m5_intermediate_boundary is not None or self.cooling_coil.controller==m5_coil.NOCTRL):
            raise ValueError('Nová mezivrstva B8/NO_CTRL patří vlastní podrobné centrální jednotce; tento původní zónový producer ji nepřebírá.')
        if any(a>b for a,b in zip(self.minimum_zone_rh_percent,self.maximum_zone_rh_percent)):
            raise ValueError('Active humidity minimum exceeds its maximum.')
        issteam=isinstance(self.humidifier,moisture.SteamHumidifier)
        if issteam != (self.steam_generation is not None):
            raise ValueError('An electric steam generator requires exactly its explicit energy boundary and performance.')
        if issteam and self.humidifier.energy_carrier!='electricity':
            raise ValueError('Selected annual steam branch is electric; no external-steam conversion is inferred.')
        if ((self.heating_coil is not None and (self.heating_coil_position is None or self.heating_coil_position_basis is None))
                or (self.heating_coil is None and (self.heating_coil_position is not None or self.heating_coil_position_basis is not None))):
            raise ValueError('An installed heater needs its source-documented position relative to the humidifier; no national placement default is invented.')
        adiabatic=isinstance(self.humidifier,moisture.AdiabaticHumidifier)
        if ((adiabatic and (self.adiabatic_reheat_service is None or self.adiabatic_reheat_allocation_basis is None))
                or (not adiabatic and (self.adiabatic_reheat_service is not None or self.adiabatic_reheat_allocation_basis is not None))):
            raise ValueError('Adiabatic reheat requires its explicit purpose and source; unused allocation stays absent.')
        if (self.dehumidification_reheat_service is None)!=(self.dehumidification_reheat_allocation_basis is None):
            raise ValueError('Dehumidification reheat needs both its explicit end-use definition and its source.')
        if self.fan_heat_method=='source_documented_zero_outside_air':
            if any(self.supply_fan_temperature_rise_k) or self.fan_heat_fraction_to_supply is not None or self.fan_heat_fraction_basis is not None:
                raise ValueError('Documented fan-heat exclusion requires exactly zero temperature rise and no inferred fraction.')
        elif self.fan_heat_fraction_to_supply is None or self.fan_heat_fraction_basis is None:
            raise ValueError('Fan heat requires the exact existing fan-energy book and its source-declared supply fraction.')
        return self


class AnnualAHU(Model):
    method: Literal['CSN-EN16798-5-1-source-bound-active-annual-v1']
    system_id: str=Field(min_length=1,max_length=100)
    source_basis: Basis
    role: Role
    physical_input_sha256: Digest
    services_sha256: Digest
    period_id: str=Field(min_length=1,max_length=100)
    calendar: Literal['hourly_nonleap_local_standard_time_no_DST']
    clock_basis: Basis
    warmup: Literal['repeat_final_744_hours_of_same_year']
    outdoor_relative_humidity_percent: PercentVector
    humidity_climate_basis: Basis
    zones: list[ZoneAHU]=Field(min_length=1,max_length=20)
    moisture_network:MoistureNetwork | None=Field(default=None,exclude_if=lambda value:value is None)
    central_groups:list[CentralGroup] | None=Field(default=None,min_length=1,max_length=20,exclude_if=lambda value:value is None)

    @model_validator(mode='before')
    @classmethod
    def numeric_not_boolean(cls,value):
        # Reject booleans before legacy nested float coercion.
        def visit(item, path=()):
            if (path==('central_groups','*','recirculation','upstream_frost_return','core_product','pump_enabled')):
                # The liquid product schema validates this switch or schedule
                # as StrictBool. Keep the ban on booleans in numeric inputs.
                return
            if isinstance(item,bool):raise ValueError('Active AHU numeric/profile data cannot use booleans.')
            if isinstance(item,dict):
                for k,v in item.items():visit(v,(*path,k))
            elif isinstance(item,(list,tuple)):
                for v in item:visit(v,(*path,'*'))
        if isinstance(value,dict):visit(value)
        return value

    @model_validator(mode='after')
    def identities(self):
        if self.role=='actual' and any(g.reference_fan_design is not None for g in self.central_groups or []):
            raise ValueError('Referenční ventilátor patří samostatné referenční roli.')
        if len({z.zone_id for z in self.zones})!=len(self.zones):
            raise ValueError('Each zone has exactly one independently balanced active AHU in this selected composition.')
        for z in self.zones:
            ref=(z.reference_annual_heating_recovery_efficiency,z.reference_annual_moisture_recovery_efficiency,
                z.reference_recovery_parameter_basis,z.reference_hourly_recovery_method_basis)
            if self.role=='actual' and any(v is not None for v in ref):
                raise ValueError('Actual operating effectiveness is not a reference annual replacement parameter.')
            if self.role!='actual' and (any(v is None for v in ref) or z.reference_annual_moisture_recovery_efficiency!=.20):
                raise ValueError('Reference annual recovery parameters and their independent hourly application method are required; nominal effectiveness alone is not acceptance.')
            if z.steam_generation is not None:
                role='actual' if self.role=='actual' else self.role+'_reference'
                if z.steam_generation.performance.role!=role:
                    raise ValueError('Steam performance belongs to another actual/reference role.')
                if self.role!='actual' and isinstance(z.steam_generation.energy_method,steam.DirectEN16798SteamEnergy):
                    raise ValueError('Direct Eq82 carrier input cannot be divided again by a reference efficiency; declare the useful/input boundary.')
        return self


def _finite(value,label):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
        raise ValueError(label+' needs a finite current numeric operand.')
    return float(value)


def cooling_purpose_requirements(*,flow_m3_h,density_kg_m3,before_c,ahu_target_c,request_c,
        before_x,uncontrolled_dx,request_x):
    """Direct Eq80/81 request allocation; no latent-only or arbitrary clamp."""
    m=flow_m3_h*density_kg_m3;ca=moisture.AHU_AIR_CAPACITY_KWH_KG_K;rw=moisture.AHU_EVAPORATION_KWH_KG
    total=m*(ca*(before_c-request_c)+rw*(before_x-request_x))
    dehum=m*(ca*(min(before_c,ahu_target_c)-request_c)+rw*(before_x-uncontrolled_dx-request_x))
    budget=1e-10*max(1.,abs(total))
    if total < -budget or dehum < -budget or dehum > total+budget:
        raise ValueError('Eq80/81 request lies outside a nonnegative physical purpose split; the inputs/controller need correction.')
    # Remove arithmetic zero only, not a physical target or energy deficit.
    total=0. if abs(total)<1e-14 else total;dehum=0. if abs(dehum)<1e-14 else dehum
    return dict(total_coil_kwh=total,dehumidification_kwh=dehum,cooling_kwh=total-dehum)


def _coil_state(coil,before_c,before_x,fluid_c):
    surface=coil.temperature_efficiency*(fluid_c-before_c)/(1-coil.bypass_factor)+before_c
    if surface<0 or surface>80:
        raise ValueError('The selected vapour/wet-coil predictor requires a nonfreezing surface domain; use a documented frost/ice method otherwise.')
    sat=math.exp(coil.saturation_c1-coil.saturation_c2/(surface+coil.saturation_c3))
    x=min(coil.bypass_factor*before_x+(1-coil.bypass_factor)*sat,before_x)
    t=before_c+coil.temperature_efficiency*(fluid_c-before_c)
    return t,x,surface


def cooling_hour(coil:CoolingCoil | None,*,index,flow_m3_h,density_kg_m3,before_c,before_x,
        ahu_target_c,maximum_supply_x):
    """Predict the attained wet-coil state from Eq53-64 and actual M4-1 limits.

    A source-documented modulating fluid controller is used. Its physical
    cold limit and useful capacity are constraints, not arbitrary clipping
    of a previously calculated room load.
    """
    zero=dict(temperature_c=before_c,humidity_ratio_kg_kg=before_x,total_coil_kwh=0.,
        cooling_kwh=0.,dehumidification_kwh=0.,requested_total_kwh=0.,unmet_cooling_kwh=0.,
        uncontrolled_dx=0.,request_c=before_c,request_x=before_x,purpose_allocation_accepted=True,
        actual_fluid_inlet_c=None,surface_temperature_c=None)
    if coil is None:return zero
    noctrl=coil.controller==m5_coil.NOCTRL
    if noctrl:ahu_target_c=before_c
    receipt=lambda value,fluid:m5_coil.cooling_receipt(coil,value,required_fluid61_c=fluid)
    bp=coil.bypass_factor;ca=moisture.AHU_AIR_CAPACITY_KWH_KG_K;rw=moisture.AHU_EVAPORATION_KWH_KG
    # Eq57 and56 at the sensible-only target establish uncontrolled drying55.
    sensible_req=min(ahu_target_c,before_c)
    surface_req=(sensible_req-bp*before_c)/(1-bp)
    sat_sensible=math.exp(coil.saturation_c1-coil.saturation_c2/(surface_req+coil.saturation_c3))
    dx=max(0.,(before_x-sat_sensible)*(1-bp))
    if maximum_supply_x<before_x:
        surface_x=(maximum_supply_x-bp*before_x)/(1-bp)
        if surface_x<=0:raise ValueError('Dehumidification target requires negative/zero saturated coil humidity; increase airflow or add a selected local method.')
        surface_dehum=coil.saturation_c2/(coil.saturation_c1-math.log(surface_x))-coil.saturation_c3
        dehum_target=bp*before_c+(1-bp)*surface_dehum
    else:dehum_target=before_c
    request_t=before_c if noctrl else min(dehum_target,ahu_target_c,before_c)
    request_x=min(maximum_supply_x,before_x-dx)
    if request_x<0:raise ValueError('Requested supply humidity is negative; no implicit psychrometric clamp is allowed.')
    requests=cooling_purpose_requirements(flow_m3_h=flow_m3_h,density_kg_m3=density_kg_m3,
        before_c=before_c,ahu_target_c=ahu_target_c,request_c=request_t,before_x=before_x,uncontrolled_dx=dx,request_x=request_x)
    requested=requests['total_coil_kwh'];m=flow_m3_h*density_kg_m3
    if requested<=1e-14:return receipt({**zero,'uncontrolled_dx':dx,'request_c':request_t,'request_x':request_x},None)
    if (noctrl or coil.m5_intermediate_boundary is not None)and before_x>math.exp(coil.saturation_c1-coil.saturation_c2/(before_c+coil.saturation_c3))+1e-12:
        raise ValueError('Vstup je mimo vlastní výparnou korelaci chladiče; nesmí vzniknout kondenzace bez dosažitelného výměníku.')
    fluid_req=(request_t-before_c*(1-coil.temperature_efficiency))/coil.temperature_efficiency
    if noctrl and (coil.available_useful_capacity_kw[index]==0. or coil.minimum_fluid_inlet_c[index]>=before_c):
        return receipt({**zero,'requested_total_kwh':requested,'unmet_cooling_kwh':requested,
            'uncontrolled_dx':dx,'request_c':request_t,'request_x':request_x,
            'capacity_shortfall_allocation':'no_active_M4_cold_input_no_attained_fluid_state'},fluid_req)
    lower=min(before_c,max(fluid_req,coil.minimum_fluid_inlet_c[index]));upper=before_c
    if noctrl:
        # This is a separately SOURCE-DECLARED actual M4 energy controller,
        # not53b renamed. Required61 and attained fluid remain distinct.
        nonfreezing_floor=before_c-before_c*(1-coil.bypass_factor)/coil.temperature_efficiency
        lower=min(before_c,max(coil.minimum_fluid_inlet_c[index],nonfreezing_floor))
    def state(fluid):
        t,x,surface=_coil_state(coil,before_c,before_x,fluid)
        q=m*(ca*(before_c-t)+rw*(before_x-x));return t,x,surface,q
    target=min(requested,coil.available_useful_capacity_kw[index])
    # Monotone wet-coil heat extraction, solved without altering equation62.
    if state(lower)[3]>target:
        for _ in range(64):
            mid=(lower+upper)/2
            if state(mid)[3]>target:lower=mid
            else:upper=mid
        actual_fluid=upper
    else:actual_fluid=lower
    t,x,surface,q=state(actual_fluid)
    phase_limit=(m5_coil.saturation(coil.m5_intermediate_boundary,t)if coil.m5_intermediate_boundary is not None else moisture.humidity_ratio(t,100.,101325.))
    if x>phase_limit+1e-10:
        raise ValueError('Predicted wet-coil outlet is supersaturated under the supplied coefficients; a phase-valid method is required.')
    unmet=max(0.,requested-q);ratio=q/requested
    return receipt(dict(temperature_c=t,humidity_ratio_kg_kg=x,total_coil_kwh=q,
        cooling_kwh=requests['cooling_kwh']*ratio,dehumidification_kwh=requests['dehumidification_kwh']*ratio,
        requested_total_kwh=requested,unmet_cooling_kwh=unmet,uncontrolled_dx=dx,
        request_c=request_t,request_x=request_x,actual_fluid_inlet_c=actual_fluid,
        surface_temperature_c=surface,purpose_allocation_accepted=unmet<=1e-8,
        capacity_shortfall_allocation='proportional_request_diagnostic_only' if unmet>1e-8 else 'Eq80_81_requests_fully_served'),fluid_req)


def _validate_native(c,case,thermal,services,role,fan_electricity_by_zone_kwh,reporting_thermal_cuts=None):
    from . import epb_building
    if not isinstance(case,epb_building.Building):raise ValueError('Active AHU requires the current typed native Building.')
    if c.moisture_network is not None or case.directed_airflow is not None or any(z.pressure_infiltration is not None for z in case.zones)or any(link.flow_m3_h for link in case.air_links):
        from . import penb_active_moisture_network
        penb_active_moisture_network.validate(c,case,services)
    if c.role!=role:raise ValueError('Active AHU profile belongs to another server-selected actual/reference role.')
    native=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    if reporting_thermal_cuts is not None and role!='actual':
        raise ValueError('Reporting boundary cuts need an actual AHU.')
    from . import penb_boundary_intervention
    expected_thermal_input=penb_boundary_intervention.result_input(case,thermal,reporting_thermal_cuts)
    if native!=c.physical_input_sha256 or thermal.get('input_sha256')!=expected_thermal_input:
        raise ValueError('Active AHU must bind the exact current thermal input and result.')
    expected_engine,expected_sha=epb_building.result_implementation(case)
    if thermal.get('engine')!=expected_engine or thermal.get('implementation_sha256')!=expected_sha:
        raise ValueError('Active AHU requires the current native thermal engine and implementation.')
    if thermal.get('hours_calculated')!=YEAR or thermal.get('warmup_hours')!=WARMUP:
        raise ValueError('Active AHU requires native8760 evaluation plus744 warmup.')
    if digest(services)!=c.services_sha256:raise ValueError('Active AHU service inputs have changed.')
    zone_map={z.id:z for z in case.zones};sz=services.get('zones',{})
    if set(sz)!=set(zone_map):raise ValueError('Service and thermal zone identities differ.')
    if set(z.zone_id for z in c.zones)-set(zone_map):raise ValueError('Active AHU serves a zone absent from the current building.')
    expected=[(m,h) for m in range(1,13) for _ in range(calendar.monthrange(2001,m)[1]) for h in range(1,25)]
    for z in case.zones:
        if len(z.hours)!=YEAR+WARMUP or [(h.month,h.hour_ending) for h in z.hours[WARMUP:]]!=expected:
            raise ValueError('Active AHU requires an exact9504 native nonleap standard-time input.')
        if any(a.model_dump(mode='python')!=b.model_dump(mode='python') for a,b in zip(z.hours[:WARMUP],z.hours[-WARMUP:])):
            raise ValueError('Native AHU warmup does not repeat the final744 annual hours.')
    rows=thermal.get('hourly')
    if not isinstance(rows,list) or len(rows)!=YEAR:raise ValueError('Active AHU needs all native hourly zone temperatures.')
    for row in rows:
        if set(row.get('zones',{}))!=set(zone_map):raise ValueError('Thermal output lost a current zone identity.')
        for z in zone_map:_finite(row['zones'][z].get('air_temperature_c'),'Native hourly air temperature')
    from . import penb_active_central_ahu as central
    central_inventory=central.validate(c,case,services,fan_electricity_by_zone_kwh)
    for z in c.zones:
        if not math.isclose(z.air_volume_m3,_finite(sz[z.zone_id].get('volume_m3'),'Source zone air volume'),rel_tol=1e-12,abs_tol=1e-12):
            raise ValueError('Active AHU moisture volume differs from the current source-bound zone volume.')
        if role!='actual' and z.reference_annual_heating_recovery_efficiency!=(0. if sz[z.zone_id].get('residential') else .30):
            raise ValueError('Reference active AHU must preserve the source-verified Czech sensible-recovery choice0/30percent.')
        for key in ('mechanical_flow_m3_h','outdoor_flow_m3_h'):
            vec=sz[z.zone_id].get(key)
            if not isinstance(vec,list) or len(vec)!=YEAR or any(_finite(v,key)<0 for v in vec):
                raise ValueError('Active AHU requires exact current8760 mechanical and outdoor-ventilation operands.')
        if sz[z.zone_id].get('mechanical_ventilation') is not True:
            raise ValueError('Selected active AHU requires documented mechanical ventilation; a natural flow is not a mechanical device.')
        if any(not math.isclose(m,o,rel_tol=1e-12,abs_tol=1e-12) for m,o in zip(sz[z.zone_id]['mechanical_flow_m3_h'],sz[z.zone_id]['outdoor_flow_m3_h'])):
            raise ValueError('Selected balanced all-outdoor AHU requires identical mechanical and outdoor ventilation streams; infiltration is separate.')
        current=zone_map[z.zone_id]
        original_ventilation = current.active_ground_airflow_seed is None
        if original_ventilation and (current.ventilation_heat_recovery is not None or current.reference_ventilation_recovery is not None
                or current.ventilation_supply_profile is not None or current.passive_balanced_heat_recovery is not None):
            raise ValueError('Active AHU must replace the former passive/scalar recovered supply before its thermal prediction.')
        for i,h in enumerate(current.hours[WARMUP:]):
            duplicate_flow = original_ventilation and (h.mechanical_airflow_m3_h or h.reference_ventilation_airflow_m3_h)
            group=central_inventory.get(z.zone_id)
            if group is not None and group.recirculation is not None and current.active_ahu_supply is not None:
                p=current.active_ahu_supply
                if (p.recirculation_device_id!=group.physical_device_id or p.recirculated_flow_m3_h is None
                        or not math.isclose(p.eligible_flow_m3_h[i]+p.recirculated_flow_m3_h[i],group.recirculation.actual_supply_flow_by_zone[z.zone_id][i],rel_tol=1e-12,abs_tol=1e-12)):
                    raise ValueError('Current recirculated supply lost its exact physical source flow/device.')
                if duplicate_flow or not math.isclose(background_airflow(current,h,i+WARMUP),p.eligible_flow_m3_h[i]+z.unrecovered_flow_m3_h[i],rel_tol=1e-12,abs_tol=1e-12):
                    raise ValueError('Actual fresh native flow differs from its source-owned recirculated supply.')
                continue
            if duplicate_flow or not math.isclose(
                    background_airflow(current,h,i+WARMUP),sz[z.zone_id]['mechanical_flow_m3_h'][i]+z.unrecovered_flow_m3_h[i],rel_tol=1e-12,abs_tol=1e-12):
                raise ValueError('Active AHU thermal input must preserve explicit full mechanical plus unrecovered flow without another recovery multiplier.')
        if z.fan_heat_method=='existing_fan_book_sensible_fraction' and z.zone_id not in central_inventory:
            book=fan_electricity_by_zone_kwh.get(z.zone_id) if isinstance(fan_electricity_by_zone_kwh,dict) else None
            if not isinstance(book,list) or len(book)!=YEAR:
                raise ValueError('Nonzero active supply fan heat needs the exact existing8760 ventilation electricity book.')
            rho=1.204*(1-.00651*z.site_altitude_m/293.)**4.255
            for i,(electricity,q) in enumerate(zip(book,sz[z.zone_id]['mechanical_flow_m3_h'])):
                electricity=_finite(electricity,'Existing fan electricity')
                if electricity<0:raise ValueError('Existing fan electricity cannot be negative.')
                expected=electricity*z.fan_heat_fraction_to_supply/(rho*q*moisture.AHU_AIR_CAPACITY_KWH_KG_K) if q else 0.
                if not math.isclose(expected,z.supply_fan_temperature_rise_k[i],rel_tol=1e-10,abs_tol=1e-10):
                    raise ValueError('Active fan temperature rise does not reproduce the exact existing fan electricity and declared supply fraction.')
    return zone_map,sz,rows


def heating_hour(coil:HeatingCoil | None,*,index,flow_m3_h,density_kg_m3,cooled_c,humidity_temperature_drop_k,target_c,
        position='after_humidifier'):
    """Eq69/84 actual heater input is downstream of the humidifier.

    The supplied product effectiveness compares the actual post-humidifier
    air inlet against the actual hot-fluid inlet. Nameplate useful capacity
    remains an independent source limit.
    """
    mcp=density_kg_m3*flow_m3_h*moisture.AHU_AIR_CAPACITY_KWH_KG_K
    if position not in ('before_humidifier','after_humidifier'):raise ValueError('Unknown physical heater position.')
    inlet=cooled_c if position=='before_humidifier' else cooled_c-humidity_temperature_drop_k
    requested=mcp*max(target_c+humidity_temperature_drop_k-cooled_c,0.)
    served=0.;fluid_capacity=0.
    if coil is not None:
        fluid_capacity=mcp*max(coil.temperature_efficiency*(coil.maximum_fluid_inlet_c[index]-inlet),0.)
        served=min(requested,coil.available_useful_capacity_kw[index],fluid_capacity)
    return dict(requested_kwh=requested,served_kwh=served,unmet_kwh=max(requested-served,0.),
        actual_air_inlet_temperature_c=inlet,fluid_limited_available_kwh=fluid_capacity)


def calculate(profile:AnnualAHU | dict,*,case,thermal:dict,services:dict,role:Role,fan_electricity_by_zone_kwh:dict | None=None,
        source_origin_profile_sha256:str | None=None,reporting_thermal_cuts=None,local_humidity=None):
    """Predict9504 moisture/coil steps and return distinct8760 thermal ports.

    Native air temperatures are the preceding thermal iterate. Its final744
    annual air temperatures initialize the corresponding repeated climate;
    source-declared initial water content is never inferred from a future RH.
    The caller must close the sensible/moisture fixed point before acceptance.
    """
    from . import penb_detailed_ahu_models as detailed
    if detailed.selected(profile):
        if fan_electricity_by_zone_kwh is not None:
            raise ValueError('A detailed physical unit owns its actual supply/extract fan budget; external room-fan copies are not allowed.')
        from .penb_detailed_ahu_annual import calculate as calculate_detailed
        return calculate_detailed(profile,case=case,thermal=thermal,services=services,role=role,
            source_origin_profile_sha256=source_origin_profile_sha256,reporting_thermal_cuts=reporting_thermal_cuts,local_humidity=local_humidity)
    c=AnnualAHU.model_validate(profile.model_dump(mode='python') if isinstance(profile,AnnualAHU) else profile)
    zone_map,sz,rows=_validate_native(c,case,thermal,services,role,fan_electricity_by_zone_kwh,reporting_thermal_cuts)
    effective_sha=digest(c.model_dump(mode='json'))
    if source_origin_profile_sha256 is not None and not re.fullmatch('[0-9a-f]{64}',source_origin_profile_sha256):
        raise ValueError('The source-origin profile hash must be the exact server-preserved raw-intake digest.')
    profile_sha=source_origin_profile_sha256 or effective_sha;results={};supplies={};all_requirements=[]
    if c.moisture_network is not None:
        from . import penb_active_moisture_network
        return penb_active_moisture_network.calculate(c,case=case,thermal=thermal,services=services,
            role=role,profile_sha=profile_sha,effective_sha=effective_sha,local_humidity=local_humidity)
    local_humidity=local_humidity or {}
    for z in c.zones:
        controls=local_humidity.get(z.zone_id)
        native=zone_map[z.zone_id];s=sz[z.zone_id];q=s['mechanical_flow_m3_h'];extra=z.unrecovered_flow_m3_h
        rho=1.204*(1-.00651*z.site_altitude_m/293.)**4.255
        prev=z.initial_humidity_ratio_kg_kg;annual=[];warmup_last=None
        for n in range(YEAR+WARMUP):
            k=(n-WARMUP)%YEAR;h=native.hours[n];tair=rows[k]['zones'][z.zone_id]['air_temperature_c']
            record,actual=_predict_hour(c,z,h,tair,q,extra,prev,k,rho,role,residual_control=controls[k] if controls else None)
            prev=actual['actual_humidity_ratio_kg_kg']
            if n<WARMUP:warmup_last=prev
            else:annual.append(record)
        _finish_zone(c,z,native,q,extra,annual,prev,warmup_last,profile_sha,role,results,supplies,all_requirements)
    return _result(c,effective_sha,profile_sha,thermal,role,results,supplies,all_requirements)


def _predict_hour(c,z,h,tair,q,extra,prev,k,rho,role,*,adjacent_air=None,residual_control=None):
    boundary=moisture.ZoneHour(zone_id=z.zone_id,hour=k+1,source_basis=z.source_basis,
        air_volume_m3=z.air_volume_m3,site_altitude_m=z.site_altitude_m,air_temperature_c=tair,
        previous_humidity_ratio_kg_kg=prev,minimum_relative_humidity_percent=z.minimum_zone_rh_percent[k],
        maximum_relative_humidity_percent=z.maximum_zone_rh_percent[k],
        outdoor=moisture.OutdoorAir(temperature_c=h.temperature_c,relative_humidity_percent=c.outdoor_relative_humidity_percent[k],source_basis=c.humidity_climate_basis),
        mechanical_flow_m3_h=q[k],infiltration_and_other_outdoor_flow_m3_h=extra[k],adjacent_air=adjacent_air or [],
        internal_water_kg_h=z.internal_water_kg_h[k],material_absorption=(residual_control.material if residual_control else moisture.MaterialAbsorption(method='ISO52016-B20-default-zero',water_kg_h=0.)))
    need=moisture.zone_need(boundary);xe=need['outdoor_humidity_ratio_kg_kg'];r=z.recovery_operation_fraction[k]
    before_t=h.temperature_c+z.sensible_recovery_efficiency*r*(tair-h.temperature_c)
    before_x=xe+z.moisture_recovery_efficiency*r*(prev-xe)
    if before_x>moisture.humidity_ratio(before_t,100.,101325.)+1e-10:
        raise ValueError('The selected recovery outlet is supersaturated; a documented condensation/frost recovery stage is required before downstream reheating.')
    required_min=need['required_mechanical_supply_minimum_x'];required_max=need['required_mechanical_supply_maximum_x']
    if q[k] and residual_control is not None and residual_control.acts_before_supply:
        from .penb_fitout_active_humidity import supply_limits
        baseline = cooling_hour(z.cooling_coil, index=k, flow_m3_h=q[k], density_kg_m3=rho,
            before_c=before_t, before_x=before_x, ahu_target_c=z.supply_target_temperature_c[k]-z.supply_fan_temperature_rise_k[k],
            maximum_supply_x=.5)
        (required_min, required_max), residual_control = supply_limits(boundary, q[k],
            control=residual_control, baseline_x=baseline['humidity_ratio_kg_kg'])
    if q[k]==0:
        actual=moisture.zone_actual(moisture.ActualZoneHour(boundary=boundary,treatment='unconditioned'),residual_control=residual_control)
        record=dict(hour_of_year=k+1,month=h.month,hour_ending=h.hour_ending,operation='off',
            supply_temperature_c=h.temperature_c,supply_humidity_ratio_kg_kg=xe,
            requested_heating_kwh=0.,served_heating_kwh=0.,requested_cooling_kwh=0.,served_cooling_kwh=0.,
            coil_useful_heat_by_service_kwh=dict(heating=0.,humidity=0.),coil_cooling_by_service_kwh=dict(cooling=0.,humidity=0.),
            coil_unallocated_reheat_kwh=0.,
            steam_electricity_kwh=0.,humidifier_pump_electricity_kwh=0.,unmet_heating_kwh=0.,unmet_cooling_kwh=0.,unmet_humidification_water_kg=0.,
            auxiliary_ventilation_electricity_kwh=z.auxiliary_electricity_kwh[k] if z.auxiliary_accounting=='additional_ventilation_electricity' else 0.,
            actual_zone=actual,purpose_allocation_accepted=True)
    else:
        if required_min is None or required_max is None or min(required_min,required_max)<0 or max(required_min,required_max)>.5:
            raise ValueError('Mechanical moisture request is outside physical single-stream range; provide another selected device/airflow method.')
        target=z.supply_target_temperature_c[k]-z.supply_fan_temperature_rise_k[k]
        cold=cooling_hour(z.cooling_coil,index=k,flow_m3_h=q[k],density_kg_m3=rho,before_c=before_t,before_x=before_x,
            ahu_target_c=target,maximum_supply_x=required_max)
        if z.cooling_coil is None:
            # No fictitious device: unmet moisture is visible in achieved zone state.
            cold['unmet_cooling_kwh']=0.
        xcooled=cold['humidity_ratio_kg_kg'];tcooled=cold['temperature_c'];mass=rho*q[k]
        water_need=mass*max(required_min-xcooled,0.) if z.humidifier is not None else 0.
        water_served=min(water_need,z.humidifier.maximum_water_kg_h) if z.humidifier is not None else 0.
        achieved_min=xcooled+water_served/mass
        delta_hu=water_served*moisture.AHU_EVAPORATION_KWH_KG/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K) if isinstance(z.humidifier,moisture.AdiabaticHumidifier) else 0.
        heater=heating_hour(z.heating_coil,index=k,flow_m3_h=q[k],density_kg_m3=rho,
            cooled_c=tcooled,humidity_temperature_drop_k=delta_hu,target_c=target,
            position=z.heating_coil_position or 'after_humidifier')
        heat_request=heater['requested_kwh'];heat=heater['served_kwh']
        before_humidity_t=tcooled+heat/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K) if z.heating_coil_position=='before_humidifier' else tcooled
        component_before=moisture.AirState(temperature_c=before_humidity_t if z.heating_coil_position=='before_humidifier' else before_t,
            humidity_ratio_kg_kg=xcooled if z.heating_coil_position=='before_humidifier' else before_x)
        ahu=moisture.AirTreatmentHour(zone_id=z.zone_id,hour=k+1,source_basis=z.source_basis,
            site_altitude_m=z.site_altitude_m,airflow_m3_h=q[k],flow_scope=z.flow_scope,
            before_cooling=component_before,
            cooling_outlet=None if z.heating_coil_position=='before_humidifier' else moisture.AirState(temperature_c=tcooled,humidity_ratio_kg_kg=xcooled),
            cooling_outlet_source=None if z.heating_coil_position=='before_humidifier' else z.source_basis,
            minimum_supply_humidity_ratio_kg_kg=achieved_min,humidifier=z.humidifier,
            heater_target_temperature_c=before_humidity_t-delta_hu if z.heating_coil_position=='before_humidifier' else max(target,tcooled-delta_hu),
            actual_heater_thermal_kwh=0. if z.heating_coil_position=='before_humidifier' else heat,heater_result_source=z.source_basis,
            supply_fan_temperature_rise_k=z.supply_fan_temperature_rise_k[k],fan_heat_result_source=z.fan_heat_basis,
            fan_heat_boundary='downstream_of_heater_not_in_upstream_states',fan_energy_accounting='separate_existing_ventilation_ledger',generator_energy=[])
        treated=moisture.air_treatment(ahu)
        supply_t=treated['final_supply_temperature_c'];supply_x=treated['final_supply_humidity_ratio_kg_kg']
        actual_input=moisture.ActualZoneHour(boundary=boundary,treatment='central',
            actual_mechanical_supply_humidity_ratio_kg_kg=supply_x,actual_device_source=z.source_basis)
        actual=moisture.zone_actual(actual_input,residual_control=residual_control)
        steam_electric=0.;steam_receipt=None
        if z.steam_generation is not None:
            sg=z.steam_generation;steam_role='actual' if role=='actual' else role+'_reference'
            recovery=(steam.ActualRecoveryBoundary(method='source-prescribed-actual-moisture-recovery-boundary',role='actual',
                applied_moisture_recovery_efficiency=z.moisture_recovery_efficiency,before_steam_humidity_ratio_kg_kg=xcooled,source_basis=z.recovery_basis)
                if role=='actual' else steam.ReferenceRecoveryBoundary(method='source-prescribed-reference-moisture-recovery-boundary',role=steam_role,
                    applied_moisture_recovery_efficiency=.20,before_steam_humidity_ratio_kg_kg=xcooled,source_basis=z.recovery_basis))
            sr=steam.calculate(steam.ElectricSteamHour(role=steam_role,generator_component_id=c.system_id+':'+z.zone_id+':steam',
                source_basis=sg.source_basis,actual_moisture=actual_input,performance=sg.performance,energy_method=sg.energy_method,
                moisture_recovery=recovery,air_boundary=steam.PrescribedAirBoundary(method='conventional-AHU-isothermal-steam-source-prescribed-supply-air',
                    role=steam_role,zone_id=z.zone_id,hour=k+1,flow_scope=z.flow_scope,
                    steam_stage_temperature_c=before_humidity_t,final_zone_supply_temperature_c=supply_t,source_basis=z.source_basis,
                    additional_room_sensible_gain_w=z.additional_room_convective_gain_w[k],room_sensible_gain_source=z.room_heat_basis),
                auxiliaries=[],generator_accounting='standalone_humidity_generator_excludes_other_AHU_energy'))
            if sr['requirements']:raise ValueError('Incomplete selected steam generation/room boundary: '+str(sr['requirements']))
            steam_electric=sr['generator_electricity_kwh']
            steam_receipt=dict(method=sr['energy_method'],applied_efficiency=sr['performance_parameter']['applied_efficiency'],
                generated_water_kg=sr['water_ledger']['en16798_generated_steam_kg'])
        # Purpose is not inferred from the physical symbol Q_H. A
        # controlled-RH coil can require a subsequent external reheat;
        # until its end-use boundary is sourced, keep it unallocated.
        dehum_reheat_request=mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K*max(min(before_t,target)-tcooled,0.)
        dehum_reheat_request=min(heat_request,dehum_reheat_request) if cold['dehumidification_kwh']>1e-12 else 0.
        delivered_ratio=heat/heat_request if heat_request else 0.
        dehum_reheat=dehum_reheat_request*delivered_ratio
        adiabatic_reheat=min(max(heat_request-dehum_reheat_request,0.),water_served*moisture.AHU_EVAPORATION_KWH_KG)*delivered_ratio
        humidity_reheat=(adiabatic_reheat if z.adiabatic_reheat_service=='humidity' else 0.)
        if z.dehumidification_reheat_service=='humidity':humidity_reheat+=dehum_reheat
        unallocated=dehum_reheat if z.dehumidification_reheat_service is None else 0.
        ordinary_heat=heat-humidity_reheat-unallocated
        if -1e-12<ordinary_heat<0:ordinary_heat=0. # binary subtraction of exact request partitions only
        if ordinary_heat<0:raise ValueError('Useful AHU heat was assigned to end uses more than once.')
        record=dict(hour_of_year=k+1,month=h.month,hour_ending=h.hour_ending,operation='active',
            supply_temperature_c=supply_t,supply_humidity_ratio_kg_kg=supply_x,
            before_coils_temperature_c=before_t,before_coils_humidity_ratio_kg_kg=before_x,
            requested_heating_kwh=heat_request,served_heating_kwh=heat,
            requested_cooling_kwh=cold['requested_total_kwh'],served_cooling_kwh=cold['total_coil_kwh'],
            coil_useful_heat_by_service_kwh=dict(heating=ordinary_heat,humidity=humidity_reheat),
            coil_unallocated_reheat_kwh=unallocated,
            coil_cooling_by_service_kwh=dict(cooling=cold['cooling_kwh'],humidity=cold['dehumidification_kwh']),
            steam_electricity_kwh=steam_electric,steam_generation_receipt=steam_receipt,
            humidifier_pump_electricity_kwh=treated['humidifier_auxiliary_electricity_kwh'],
            auxiliary_ventilation_electricity_kwh=z.auxiliary_electricity_kwh[k] if z.auxiliary_accounting=='additional_ventilation_electricity' else 0.,
            unmet_heating_kwh=max(heat_request-heat,0.),unmet_cooling_kwh=cold['unmet_cooling_kwh'],
            unmet_humidification_water_kg=water_need-water_served,actual_zone=actual,
            purpose_allocation_accepted=cold['purpose_allocation_accepted'],cooling_request_details=cold)
    return record,actual


def _finish_zone(c,z,native,q,extra,annual,prev,warmup_last,profile_sha,role,results,supplies,all_requirements):
    fields=['requested_heating_kwh','served_heating_kwh','requested_cooling_kwh','served_cooling_kwh',
        'steam_electricity_kwh','humidifier_pump_electricity_kwh','auxiliary_ventilation_electricity_kwh',
        'unmet_heating_kwh','unmet_cooling_kwh','unmet_humidification_water_kg','coil_unallocated_reheat_kwh']
    totals={key:math.fsum(h[key] for h in annual) for key in fields}
    totals['coil_useful_heat_by_service_kwh']={u:math.fsum(h['coil_useful_heat_by_service_kwh'][u] for h in annual) for u in ('heating','humidity')}
    totals['coil_cooling_by_service_kwh']={u:math.fsum(h['coil_cooling_by_service_kwh'][u] for h in annual) for u in ('cooling','humidity')}
    totals['maximum_water_balance_residual_kg']=max(abs(h['actual_zone']['water_balance_residual_kg']) for h in annual)
    unmet_hours=[h['hour_of_year'] for h in annual if (h['unmet_heating_kwh']>1e-8 or h['unmet_cooling_kwh']>1e-8
        or h['unmet_humidification_water_kg']>1e-8 or h['actual_zone']['below_minimum'] or h['actual_zone']['above_maximum'])]
    unresolved=sorted({req for h in annual for req in h['actual_zone']['unresolved_requirements']})
    if unmet_hours:unresolved.append('capacity_or_humidity_target_not_met')
    if any(not h['purpose_allocation_accepted'] for h in annual):unresolved.append('capacity_shortfall_purpose_allocation_not_accepted')
    if totals['coil_unallocated_reheat_kwh']>1e-8:unresolved.append('dehumidification_reheat_end_use_source_required')
    all_requirements.extend(dict(zone_id=z.zone_id,requirement=req,
        scope='calculation' if req=='capacity_or_humidity_target_not_met' else 'engine') for req in unresolved)
    results[z.zone_id]=dict(hourly=annual,annual=totals,warmup_hours=WARMUP,moisture_steps=YEAR+WARMUP,
        initial_humidity_ratio=z.initial_humidity_ratio_kg_kg,post_warmup_humidity_ratio=warmup_last,
        final_humidity_ratio=prev,unmet_hours=unmet_hours,requirements=unresolved)
    result_sha=digest(results[z.zone_id])
    supplies[z.zone_id]=BoundActiveSupply(method='freshly-calculated-active-AHU-signed-supply-v1',
        source_basis=z.source_basis,thermal_iteration_basis=z.initialization_basis,role=role,zone_id=z.zone_id,
        climate_sha256=climate_signature(native.hours[WARMUP:]),source_profile_sha256=profile_sha,
        upstream_result_sha256=result_sha,calendar=c.calendar,warmup=c.warmup,
        supply_temperature_c=[h['supply_temperature_c'] for h in annual],eligible_flow_m3_h=q,
        unrecovered_flow_m3_h=extra,additional_room_convective_gain_w=z.additional_room_convective_gain_w,
        fan_energy_accounting=z.fan_energy_accounting,active_treatment=True)


def _result(c,effective_sha,profile_sha,thermal,role,results,supplies,all_requirements):
    return dict(method=METHOD,implementation_sha256=IMPLEMENTATION_SHA256,role=role,system_id=c.system_id,
        physical_input_sha256=c.physical_input_sha256,services_sha256=c.services_sha256,period_id=c.period_id,
        source_profile_sha256=profile_sha,effective_profile_sha256=effective_sha,thermal_hourly_sha256=digest(thermal['hourly']),calendar=c.calendar,hours=YEAR,warmup_hours=WARMUP,
        zones=results,bound_supply_by_zone=supplies,requirements=all_requirements,
        all_requested_states_met=not any(z['unmet_hours'] for z in results.values()),
        thermal_and_carrier_ports_complete=not all_requirements,
        fan_electricity_owner='existing_ventilation_ledger_once',
        reference_recovery_application='Annual legal parameters and declared hourly operating effectiveness are distinct; caller must independently accept their selected composition, especially combined heating/cooling.',
        heating_cooling_carrier_energy_calculated=False,
        thermal_coupling='caller_must_iterate_actual_native_temperature_and_these_attained_supply_ports',
        density_convention='EN16798 denominator293 for AHU; ISO52016 denominator288 for room moisture; same volumetric flow, no false dry-mass identity',
        full_PENB_accepted=False,can_issue=False)
