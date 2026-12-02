"""Bounded predictive passive plate model, not national M5-6 acceptance.

Source: original EPB Center demo2026-05-12 Method_calculation39a,40–43,
30b/31 and72; ISO52016 Eq61 and6.5.10.2 interface. Only the explicitly
declared no-control, design-flow, dry/no-frost domain is implemented.
"""
import math
import hashlib
import json
from typing import Annotated, Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_supply_air import climate_signature, YEAR, WARMUP
from .penb_ventilation_fans import per_fan_power_w
from . import penb_ventilation_standard as csn

METHOD = 'EPB-EN16798-5-1:2026-passive-plate-no-control-no-frost'
SOURCE = 'https://epb.center/document/demo-en-16798-5-1/'
SOURCE_SHA256 = '2dea94cb5d8f253444e0b3ea86fce8294c8d0934e41ea7f29e8a7602e65e9c8c'
Role = Literal['actual','classification_reference','requirement_reference']
FiniteTemperature = Annotated[float,Field(strict=True,ge=-80,le=80)]
Flow = Annotated[float,Field(strict=True,ge=0,le=1e6)]


class FrostFreeDomain(Model):
    source_basis: Basis
    minimum_outdoor_c: FiniteTemperature
    maximum_outdoor_c: FiniteTemperature
    minimum_return_air_c: FiniteTemperature
    maximum_return_air_c: FiniteTemperature
    dry_sensible_no_condensation_confirmed: Literal[True]
    frost_free_confirmed: Literal[True]

    @model_validator(mode='after')
    def ordered(self):
        if self.minimum_outdoor_c>self.maximum_outdoor_c or self.minimum_return_air_c>self.maximum_return_air_c:
            raise ValueError('Provozní rozsah pasivního výměníku musí mít správné pořadí mezí.')
        return self


class FanHeatAllocation(Model):
    source_basis: Basis
    downstream_supply_fraction: float = Field(strict=True,ge=0,le=1)
    upstream_extract_fraction: float = Field(strict=True,ge=0,le=1)
    remaining_heat_boundary: Literal['outdoors_or_downstream_extract','included_in_unit_test_efficiency']

    @model_validator(mode='after')
    def one_power(self):
        if self.downstream_supply_fraction+self.upstream_extract_fraction>1:
            raise ValueError('Teplo ventilátorů nesmí překročit tentýž jednou započtený celkový příkon.')
        return self


class PassiveBalancedHeatRecovery(Model):
    method: Literal['EPB-EN16798-5-1:2026-passive-plate-no-control-no-frost','CSN-EN16798-5-1:2020-selected-passive-dry-design-flow']
    source_basis: Basis
    applicability_basis: Basis
    design_flow_m3_h: float = Field(strict=True,gt=0,le=1e6)
    design_temperature_efficiency: float = Field(strict=True,ge=0,le=1)
    frost_free_domain: FrostFreeDomain
    fan_heat_allocation: FanHeatAllocation
    efficiency_test_standard: Literal['EN308_core','EN13141-7_unit','EN13141-8_unit','declared_core_only'] | None = None
    choices_basis: Basis | None = None
    zero_other_treatments_basis: Basis | None = None

    @model_validator(mode='after')
    def efficiency_boundary(self):
        native=self.method==csn.METHOD
        if native and (self.efficiency_test_standard is None or self.choices_basis is None or self.zero_other_treatments_basis is None):
            raise ValueError('Vybraná ČSN větev vyžaduje podklad zkušební hranice účinnosti, všech voleb a nulových ostatních úprav vzduchu/adiabatických rozvodů a pláště.')
        unit=self.efficiency_test_standard in ('EN13141-7_unit','EN13141-8_unit')
        fan=self.fan_heat_allocation
        if unit:
            if fan.downstream_supply_fraction!=0 or fan.upstream_extract_fraction!=0:
                raise ValueError('EN13141-7/-8: vztah30a stanoví nulové zvýšení teploty ventilátorem SUP i ETA; teplo nelze přidat znovu k účinnosti jednotky.')
            if fan.remaining_heat_boundary!='included_in_unit_test_efficiency':
                raise ValueError('Účinnost celé jednotky EN13141 musí výslovně uvádět hranici již zahrnutého účinku ventilátorů.')
        elif fan.remaining_heat_boundary=='included_in_unit_test_efficiency':
            raise ValueError('Hranice účinnosti celé jednotky je vyhrazena doložené zkoušce EN13141-7/-8.')
        return self


class ReferencePassiveBalancedHeatRecovery(Model):
    component: PassiveBalancedHeatRecovery
    annual_heating_recovery_efficiency: float = Field(strict=True,ge=0,le=1)
    reference_parameter_basis: Basis
    component_to_annual_parameter_basis: Basis


class BoundPassiveBalancedHeatRecovery(Model):
    component: PassiveBalancedHeatRecovery
    role: Role
    zone_id: str = Field(min_length=1,max_length=100)
    climate_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    calendar: Literal['hourly_nonleap_2001_no_DST']
    warmup: Literal['repeat_final_744_hours']
    eligible_flow_m3_h: list[Flow] = Field(min_length=YEAR,max_length=YEAR)
    unrecovered_flow_m3_h: Flow
    fan_sfp_ws_m3: float = Field(ge=0,le=10000)
    fan_count: int = Field(ge=1,le=10)
    fan_rated_flow_m3_h: float = Field(ge=0,le=1e6,
        description='Same max-flow context as existing fan ledger; zero for an annual all-off schedule. Component design flow remains separately positive.')
    annual_heating_recovery_efficiency: float | None = Field(default=None,ge=0,le=1)
    reference_parameter_basis: Basis | None = None
    component_to_annual_parameter_basis: Basis | None = None

    @model_validator(mode='after')
    def reference_fields(self):
        values=[self.annual_heating_recovery_efficiency,self.reference_parameter_basis,self.component_to_annual_parameter_basis]
        if (self.role=='actual' and any(v is not None for v in values)) or (self.role!='actual' and any(v is None for v in values)):
            raise ValueError('Roční referenční parametr a jeho převod musí být samostatné a patřit pouze referenčnímu účelu.')
        return self


def _same(a,b):
    return math.isclose(a,b,rel_tol=1e-12,abs_tol=1e-12)


def flow_signature(values):
    return hashlib.sha256(json.dumps([float(v) for v in values],separators=(',',':'),allow_nan=False).encode()).hexdigest()


def validate_configuration(c):
    refs=c.reference_passive_balanced_heat_recovery or {}
    active={zid for zid,u in c.zones.items() if u.passive_balanced_heat_recovery is not None}
    if set(refs)-{'classification','requirement'}:
        raise ValueError('Neznámý účel prediktivní referenční VZT.')
    for purpose,rows in refs.items():
        if not rows or set(rows)-set(c.zones):
            raise ValueError('Prediktivní referenční VZT odkazuje na neznámou zónu nebo prázdný účel.')
        for zid,row in rows.items():
            if row.annual_heating_recovery_efficiency!=(0. if c.zones[zid].residential else .3):
                raise ValueError('Samostatný roční referenční parametr VZT musí odpovídat0/30%; není jmenovitou účinností komponenty.')
            if (c.reference_ventilation_supply_profiles or {}).get(purpose,{}).get(zid) is not None:
                raise ValueError('Referenční prediktor a předepsaný přívod nelze započítat společně.')
            active.add(zid)
    if active and (c.directed_airflow is not None or any(u.pressure_infiltration is not None for u in c.zones.values())):
        raise ValueError('Úzká prediktivní VZT zatím nepodporuje společný tlakový ani jednosměrný model.')
    for zid in active:
        u=c.zones[zid]
        if not u.mechanical_ventilation:
            raise ValueError('Prediktivní rovnotlaký výměník vyžaduje skutečné nucené větrání.')
        if u.passive_balanced_heat_recovery is not None and (u.ventilation_supply_profile is not None or u.heat_recovery_efficiency!=0):
            raise ValueError('Prediktor nahrazuje skalární rekuperaci a předepsaný přívod; dvojí skutečné zadání je nepřípustné.')


def bind(component, *, zone_id,role,eligible_flow,unrecovered_flow,hours,service,reference_settings=None):
    raw=dict(component=component,role=role,zone_id=zone_id,climate_sha256=climate_signature(hours),
        calendar='hourly_nonleap_2001_no_DST',warmup='repeat_final_744_hours',
        eligible_flow_m3_h=eligible_flow,unrecovered_flow_m3_h=unrecovered_flow,
        fan_sfp_ws_m3=service['fan_sfp_ws_m3'],fan_count=service['fan_count'],
        fan_rated_flow_m3_h=max(eligible_flow,default=0.))
    if reference_settings is not None:
        for key in ['annual_heating_recovery_efficiency','reference_parameter_basis','component_to_annual_parameter_basis']:
            raw[key]=getattr(reference_settings,key)
    return BoundPassiveBalancedHeatRecovery.model_validate(raw)


def validate_zone(z):
    m=z.passive_balanced_heat_recovery
    if m is None:return
    m=BoundPassiveBalancedHeatRecovery.model_validate(m.model_dump(mode='python'))
    if m.zone_id!=z.id or len(z.hours)!=YEAR+WARMUP:
        raise ValueError('Prediktivní přívod má nesprávné ID zóny nebo hodinový rozsah.')
    if not math.isfinite(z.air_capacity_wh_m3k) or z.air_capacity_wh_m3k<=0:
        raise ValueError('Prediktivní přívod vyžaduje kladnou konečnou objemovou tepelnou kapacitu vzduchu.')
    if any(v is not None for v in [z.ventilation_supply_profile,z.ventilation_heat_recovery,z.reference_ventilation_recovery,z.pressure_infiltration]) or any(h.mechanical_airflow_m3_h or h.reference_ventilation_airflow_m3_h for h in z.hours):
        raise ValueError('Prediktivní přívod nelze zdvojit s předepsanou, mechanickou, referenční nebo tlakovou větví.')
    from datetime import datetime,timedelta
    annual=z.hours[WARMUP:]
    if climate_signature(annual)!=m.climate_sha256:
        raise ValueError('Prediktivní přívod má jiný časový/klimatický podklad.')
    for n,h in enumerate(annual):
        date=datetime(2001,1,1)+timedelta(hours=n)
        if (h.month,h.hour_ending)!=(date.month,date.hour+1):
            raise ValueError('Prediktor vyžaduje úplný nepřestupný hodinový kalendář bez letního času.')
    for n,h in enumerate(z.hours):
        k=(n-WARMUP)%YEAR;q=m.eligible_flow_m3_h[k];a=annual[k]
        if q!=0. and not _same(q,m.component.design_flow_m3_h):
            raise ValueError('Pasivní výměník je ověřen pouze pro doložený návrhový průtok nebo vypnutí.')
        if not _same(h.airflow_m3_h,q+m.unrecovered_flow_m3_h):
            raise ValueError('Prediktivní přívod nesouhlasí s fyzickým větráním a samostatnou infiltrací.')
        if (h.month,h.hour_ending,h.temperature_c)!=(a.month,a.hour_ending,a.temperature_c):
            raise ValueError('Inicializace prediktoru musí opakovat posledních744 vstupních hodin.')
        domain=m.component.frost_free_domain
        if q>0 and not domain.minimum_outdoor_c<=h.temperature_c<=domain.maximum_outdoor_c:
            raise ValueError('Venkovní teplota je mimo doloženou oblast bez námrazy pasivního výměníku.')
    if not _same(m.fan_rated_flow_m3_h,max(m.eligible_flow_m3_h)):
        raise ValueError('Jmenovitý průtok stávajícího ventilátorového ledgeru nesouhlasí s hodinami.')


def validate_case(case):
    present=any(z.passive_balanced_heat_recovery is not None for z in case.zones)
    if present and (case.directed_airflow is not None or any(z.pressure_infiltration is not None for z in case.zones)):
        raise ValueError('Prediktivní pasivní přívod zatím nemá společně ověřenou tlakovou/jednosměrnou síť.')
    for z in case.zones:validate_zone(z)


def coefficients(z,h,n):
    """Return diagonal reduction and extra RHS above reduced Hve*Tout."""
    m=z.passive_balanced_heat_recovery
    if m is None:return 0.,0.
    q=m.eligible_flow_m3_h[(n-WARMUP)%YEAR]
    if q==0:return 0.,0.
    p=per_fan_power_w(q,m.fan_rated_flow_m3_h,m.fan_sfp_ws_m3,reference=m.role!='actual')*m.fan_count
    f=m.component.fan_heat_allocation;eta=m.component.design_temperature_efficiency
    return q*z.air_capacity_wh_m3k*eta,(eta*f.upstream_extract_fraction+f.downstream_supply_fraction)*p


def step(z,h,n,air):
    m=z.passive_balanced_heat_recovery;q=m.eligible_flow_m3_h[(n-WARMUP)%YEAR]
    eta=m.component.design_temperature_efficiency;f=m.component.fan_heat_allocation
    p=per_fan_power_w(q,m.fan_rated_flow_m3_h,m.fan_sfp_ws_m3,reference=m.role!='actual')*m.fan_count
    H=q*z.air_capacity_wh_m3k;U=m.unrecovered_flow_m3_h*z.air_capacity_wh_m3k
    domain=m.component.frost_free_domain
    ret=air+(f.upstream_extract_fraction*p/H if H else 0.)
    if q>0 and not domain.minimum_return_air_c<=ret<=domain.maximum_return_air_c:
        raise ValueError('Návratový vzduch je mimo doloženou oblast bez námrazy pasivního výměníku; teplota se nesmí oříznout.')
    sup=h.temperature_c+eta*(ret-h.temperature_c)+(f.downstream_supply_fraction*p/H if H else 0.) if H else h.temperature_c
    hr=H*eta*(ret-h.temperature_c);exh=ret-hr/H if H else air
    forcing=H*(sup-h.temperature_c)
    return dict(supply_c=sup,return_hr_c=ret,exhaust_hr_c=exh,eligible_conductance_w_k=H,
        unrecovered_conductance_w_k=U,fan_electric_power_w=p,heat_recovery_power_w=hr,
        signed_supply_forcing_w=forcing,eligible_net_heat_w=H*(sup-air),
        unrecovered_net_heat_w=U*(h.temperature_c-air),
        component_first_law_residual_w=H*(sup-h.temperature_c)+H*(exh-air)-(f.downstream_supply_fraction+f.upstream_extract_fraction)*p)


def audit_rows(zones):
    return {z.id:dict(method=METHOD,role=z.passive_balanced_heat_recovery.role,
        selected_method=z.passive_balanced_heat_recovery.component.method,
        selected_standard=csn.selection_audit(z.passive_balanced_heat_recovery.component),
        air_capacity_wh_m3k=z.air_capacity_wh_m3k,
        source_basis=z.passive_balanced_heat_recovery.component.source_basis.model_dump(mode='json'),
        applicability_basis=z.passive_balanced_heat_recovery.component.applicability_basis.model_dump(mode='json'),
        component=z.passive_balanced_heat_recovery.component.model_dump(mode='json'),
        fan_ledger_context=dict(flow_sha256=flow_signature(z.passive_balanced_heat_recovery.eligible_flow_m3_h),
            sfp_ws_m3=z.passive_balanced_heat_recovery.fan_sfp_ws_m3,fan_count=z.passive_balanced_heat_recovery.fan_count,
            rated_flow_m3_h=z.passive_balanced_heat_recovery.fan_rated_flow_m3_h,
            reference=z.passive_balanced_heat_recovery.role!='actual'),
        annual_heating_recovery_efficiency=z.passive_balanced_heat_recovery.annual_heating_recovery_efficiency,
        reference_parameter_basis=z.passive_balanced_heat_recovery.reference_parameter_basis.model_dump(mode='json') if z.passive_balanced_heat_recovery.reference_parameter_basis else None,
        component_to_annual_parameter_basis=z.passive_balanced_heat_recovery.component_to_annual_parameter_basis.model_dump(mode='json') if z.passive_balanced_heat_recovery.component_to_annual_parameter_basis else None,
        annual_reference_parameter_is_nominal_component_efficiency=False,
        reference_annual_mapping_normatively_accepted=False,
        source_url=SOURCE,source_sha256=SOURCE_SHA256,
        source_locator='Method_calculation39a,40–43,30b/31,72; ISO52016 Eq61 and6.5.10.2 interface',
        predictive_within_declared_scope=True,current_hour_air_coupled=True,
        predictive_general_M5_6=False,conditional_fixed_boundary=False,
        physical_airflow_changed=False,infiltration_recovered=False,forcing_is_internal_gain=False,
        fan_energy_owner='existing_ventilation_service_once',active_coil_energy_added=False,
        hours=0,eligible_annual_volume_m3=0.,fan_electricity_kwh=0.,
        recovered_heat_kwh=0.,signed_supply_forcing_kwh=0.,eligible_ventilation_net_heat_kwh=0.,
        unrecovered_ventilation_net_heat_kwh=0.,maximum_component_first_law_error_w=0.,
        full_normative_validation=False) for z in zones if z.passive_balanced_heat_recovery is not None}


def validate_service_ledger(audit,service,reference):
    context=audit['fan_ledger_context']
    if (context['flow_sha256']!=flow_signature(service['mechanical_flow_m3_h']) or
        context['sfp_ws_m3']!=service['fan_sfp_ws_m3'] or context['fan_count']!=service['fan_count'] or
        context['reference']!=reference or not _same(context['rated_flow_m3_h'],max(service['mechanical_flow_m3_h']))):
        raise ValueError('Tepelné působení ventilátorů neodpovídá témuž elektrickému ledgeru VZT; příkon se nesmí započítat dvakrát ani z jiného případu.')


def accumulate(audit,z,h,n,air,*,row=None):
    if row is None:row=step(z,h,n,air)
    audit['hours']+=1
    audit['eligible_annual_volume_m3']+=z.passive_balanced_heat_recovery.eligible_flow_m3_h[(n-WARMUP)%YEAR]
    for key,value in [('fan_electricity_kwh','fan_electric_power_w'),('recovered_heat_kwh','heat_recovery_power_w'),
        ('signed_supply_forcing_kwh','signed_supply_forcing_w'),('eligible_ventilation_net_heat_kwh','eligible_net_heat_w'),
        ('unrecovered_ventilation_net_heat_kwh','unrecovered_net_heat_w')]:audit[key]+=row[value]/1000
    audit['maximum_component_first_law_error_w']=max(audit['maximum_component_first_law_error_w'],abs(row['component_first_law_residual_w']))


def contract():
    return dict(method=METHOD,configuration_paths=dict(actual='zones.<zone_id>.passive_balanced_heat_recovery',
        reference='reference_passive_balanced_heat_recovery.<classification|requirement>.<zone_id>'),
        compiled_field='Zone.passive_balanced_heat_recovery',
        required_inputs=['source_basis','applicability_basis','design_flow_m3_h','design_temperature_efficiency',
            'frost_free_domain','fan_heat_allocation'],
        temperature_equation='Tsup=a*Tair_current+b; exact affine diagonal/RHS, no previous-hour surrogate',
        fan_electricity_owner='same existing actual/reference service ledger once',
        all_off_schedule_supported=True,off_state_heat_and_fan_power_zero=True,
        flow_scope='design or off only; infiltration unrecovered',
        unsupported=['active coils','humidity/condensation','recirculation','bypass/control','frost outside documented domain',
            'pressure/directed networks','multi-zone shared AHU'],
        source_url=SOURCE,source_sha256=SOURCE_SHA256,
        supplied_CSN_selected_route=dict(method=csn.METHOD,source_review=csn.source_review(),
            required_additional_inputs=['efficiency_test_standard','choices_basis','zero_other_treatments_basis'],
            EN13141_unit_rule='Equation30a: zero extra temperature correction on both SUP and ETA; electrical fan ledger remains unchanged.',
            efficiency_is_not_the_annual_reference_H_parameter=True),
        predictive_within_declared_scope=True,predictive_general_M5_6=False,
        annual_H_reference_parameter_not_nominal_eta=True,
        legacy_none_preserved=True,full_czech_penb_validated=False,can_issue=False)
