"""Selected EN15316-4-5 network indicators, separate from building consumption.

The legacy ports cover literal equations1/2/17/22; the repaired-source
extension adds generation-mode separation3-8 and alternative generation14.
No boiler model, legal Czech carrier selection or building H/TV/C hook lives
here. Upstream weights are explicit sourced inputs, never AnnexB defaults.
"""
import calendar
from datetime import date
import hashlib
import math
from pathlib import Path
from typing import Literal

from pydantic import Field,model_validator

from .models import Model
from .penb_normative import Basis

METHOD='CSN-EN15316-4-5:2018-selected-network-Eq1-2-17-22'
SOURCE_SHA256='b9e899660aca8ae9bc76fbf03f078374be3c39f17ac96ded1f58bbd76365786a'
CURRENT_SOURCE_SHA256='f99f347e5a73dbdfe3b8704941bdc896700f7509481483cee46c1d9452e4cd45'
CORRIGENDUM_SHA256='de6ad3bcf6120a43f692c4b13178dbab1d2c1fb08fd4a75d48ece2e9f282efed'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Weighting=Literal['nonrenewable_primary','renewable_primary','total_primary','CO2']


class DataPeriod(Model):
    start: date
    end_exclusive: date
    most_recent_applicable_data_end: date
    selection: Literal['existing_unchanged_three_years','existing_changed_last_year',
        'new_or_refurbished_design_conditions']
    source_basis: Basis
    latest_applicable_data_basis: Basis
    changed_layout_or_fuel_basis: Basis | None=None
    design_or_manufacturer_conditions_basis: Basis | None=None

    @model_validator(mode='after')
    def selected_window(self):
        if self.end_exclusive<=self.start:
            raise ValueError('Network input period must have a positive duration.')
        if self.end_exclusive!=self.most_recent_applicable_data_end:
            raise ValueError('Use the explicitly sourced most recent applicable network data period.')
        years={'existing_unchanged_three_years':3,'existing_changed_last_year':1}.get(self.selection)
        if years:
            year=self.start.year+years
            end=date(year,self.start.month,min(self.start.day,calendar.monthrange(year,self.start.month)[1]))
            if self.end_exclusive!=end:
                raise ValueError('The selected existing-network route requires exactly '+str(years)+' calendar years.')
        if (self.selection=='existing_changed_last_year')!=(self.changed_layout_or_fuel_basis is not None):
            raise ValueError('The one-year route needs its own documented layout or fuel-mix change.')
        if (self.selection=='new_or_refurbished_design_conditions')!=(self.design_or_manufacturer_conditions_basis is not None):
            raise ValueError('The design route needs its own design/manufacturer conditions source.')
        return self


class NetworkBoundary(Model):
    id: str=Field(min_length=1,max_length=100)
    description: str=Field(min_length=10,max_length=5000)
    location: str=Field(min_length=3,max_length=1000)
    delivered_carrier: Literal['heat','cold']
    period: DataPeriod
    report_date: date
    source_basis: Basis

    @model_validator(mode='after')
    def report_period(self):
        if self.report_date<self.period.end_exclusive:
            raise ValueError('The network report date precedes its complete input period.')
        return self


class EnergyPort(Model):
    id: str=Field(min_length=1,max_length=100)
    boundary_id: str=Field(min_length=1,max_length=100)
    period_start: date
    period_end_exclusive: date
    energy_kwh: float=Field(strict=True,ge=0)
    source_basis: Basis


class WeightedInput(EnergyPort):
    carrier: str=Field(min_length=1,max_length=100)
    weighting: Weighting
    # A factor previously obtained from another network can be signed.
    # Do not clip the literal Eq2 result or silently replace it by an eta.
    weight: float=Field(strict=True)
    factor_basis: Basis


class Delivery(EnergyPort):
    recipient_id: str=Field(min_length=1,max_length=100)
    carrier: Literal['heat','cold']


class ExternalExport(WeightedInput):
    destination: Literal['external_system_or_region']
    external_destination_id: str=Field(min_length=1,max_length=100)


def _ports(boundary,ports):
    if len({p.id for p in ports})!=len(ports):
        raise ValueError('Each physical network port may appear only once.')
    for port in ports:
        if port.boundary_id!=boundary.id:
            raise ValueError('All operands must belong to the same network assessment boundary.')
        if (port.period_start,port.period_end_exclusive)!=(boundary.period.start,boundary.period.end_exclusive):
            raise ValueError('All operands must use the same complete network data period.')


class NetworkFactor(Model):
    method: Literal['EN15316-4-5-Eq1-single-output','EN15316-4-5-Eq2-external-export']
    boundary: NetworkBoundary
    weighting: Weighting
    inputs: list[WeightedInput]=Field(min_length=1,max_length=500)
    deliveries: list[Delivery]=Field(min_length=1,max_length=10000)
    external_export: ExternalExport | None=None
    complete_network_inputs_basis: Basis
    network_auxiliaries_in_input_boundary_basis: Basis

    @model_validator(mode='after')
    def selected_ports(self):
        export=self.external_export
        _ports(self.boundary,[*self.inputs,*self.deliveries,*([export] if export else [])])
        if any(p.weighting!=self.weighting for p in [*self.inputs,*([export] if export else [])]):
            raise ValueError('Primary and CO2 weighting conventions cannot be mixed.')
        if any(p.carrier!=self.boundary.delivered_carrier for p in self.deliveries):
            raise ValueError('The selected simplified network has one delivered carrier, heat or cold.')
        if len({p.recipient_id for p in self.deliveries})!=len(self.deliveries):
            raise ValueError('One recipient must have one aggregated delivery port for the selected period.')
        if (self.method=='EN15316-4-5-Eq2-external-export')!=(export is not None):
            raise ValueError('Eq2 needs an explicit external export; Eq1 must not hide an export port.')
        try:
            delivered=math.fsum(p.energy_kwh for p in self.deliveries)
        except OverflowError as exc:
            raise ValueError('Network delivery denominator exceeded a finite numeric range.') from exc
        if not math.isfinite(delivered) or delivered<=0:
            raise ValueError('Network delivery denominator must be positive; zero output is undefined.')
        return self


class DistributionPorts(Model):
    method: Literal['EN15316-4-5-Eq17-distribution-balance']
    boundary: NetworkBoundary
    delivered: EnergyPort
    distribution_loss: EnergyPort

    @model_validator(mode='after')
    def same_boundary(self):
        _ports(self.boundary,[self.delivered,self.distribution_loss])
        return self


class CHPHeatPorts(Model):
    method: Literal['EN15316-4-5-Eq22-CHP-heat-fraction']
    boundary: NetworkBoundary
    CHP_mode_heat: EnergyPort
    total_generated_heat: EnergyPort

    @model_validator(mode='after')
    def heat_scope(self):
        _ports(self.boundary,[self.CHP_mode_heat,self.total_generated_heat])
        if self.boundary.delivered_carrier!='heat':
            raise ValueError('Eq22 is a generated-heat origin share, not a cold or electricity ratio.')
        if self.total_generated_heat.energy_kwh<=0:
            raise ValueError('CHP heat share needs positive total generated heat; zero total is undefined.')
        if self.CHP_mode_heat.energy_kwh>self.total_generated_heat.energy_kwh:
            raise ValueError('CHP-mode heat cannot exceed total generated heat.')
        return self


def _validated(value,expected):
    if not isinstance(value,expected):
        raise ValueError('A typed '+expected.__name__+' network input is required.')
    return expected.model_validate_json(value.model_dump_json())


def source_review():
    return dict(standard='ČSN EN15316-4-5:2018 / EN15316-4-5:2017',catalogue_number='505873',
        source_sha256=SOURCE_SHA256,selected_clauses_read=True,full_standard_read=False,
        selected_clauses=['5.3','6.1.1-6.1.3 Eq1/2','6.2.3 Eq17','7.3 Eq22','8'],
        missing_printed_pages=[],duplicate_printed_pages=[],
        original_source_quality=dict(source_sha256=SOURCE_SHA256,missing_printed_pages=[11,13,17],
            duplicate_printed_pages=[8,12,16]),
        repaired_source_sha256=CURRENT_SOURCE_SHA256,
        detailed_CHP_allocation_verified=False,
        corrigendum=dict(catalogue_number='506228',edition='2018-11',source_sha256=CORRIGENDUM_SHA256,
            title_only=True,equations_changed=False),
        national_defaults_selected=False,Czech_legal_factor_selected=False,can_issue=False)


def _result(request,equation,values):
    if any(not math.isfinite(v) for v in values.values()):
        raise ValueError('Network arithmetic exceeded a finite numeric range.')
    return dict(method=METHOD,equation=equation,**values,
        boundary=request.boundary.model_dump(mode='json'),
        input_basis=request.model_dump(mode='json'),
        source_review=source_review(),implementation_sha256=IMPLEMENTATION_SHA256,
        component_arithmetic_checked=True,original_sources_authenticated=False,
        building_consumption_calculated=False,building_generator_efficiency_selected=False,
        Czech_legal_factor_verified=False,whole_PENB_verified=False,can_issue=False)


def calculate_factor(request: NetworkFactor):
    c=_validated(request,NetworkFactor)
    try:
        weighted_input=math.fsum(p.energy_kwh*p.weight for p in c.inputs)
        delivered=math.fsum(p.energy_kwh for p in c.deliveries)
        export=c.external_export.energy_kwh*c.external_export.weight if c.external_export else 0.
        numerator=weighted_input-export
        result=_result(c,2 if c.external_export is not None else 1,dict(
            weighted_input=weighted_input,weighted_external_export=export,
            weighted_net_input=numerator,network_delivery_kwh=delivered,network_weighting_factor=numerator/delivered))
    except OverflowError as exc:
        raise ValueError('Network arithmetic exceeded a finite numeric range.') from exc
    return dict(**result,weighting=c.weighting,factor_unit='gCO2/kWh' if c.weighting=='CO2' else '1',
        weighted_unit='gCO2' if c.weighting=='CO2' else 'kWh_primary',factor_is_building_consumption=False,
        export_credit_is_network_boundary_only=True,negative_factor_clipped=False)


def distribution_balance(request: DistributionPorts):
    c=_validated(request,DistributionPorts)
    return _result(c,17,dict(network_delivery_kwh=c.delivered.energy_kwh,
        network_distribution_loss_kwh=c.distribution_loss.energy_kwh,
        generation_output_kwh=c.delivered.energy_kwh+c.distribution_loss.energy_kwh))


def chp_heat_fraction(request: CHPHeatPorts):
    c=_validated(request,CHPHeatPorts)
    return _result(c,22,dict(CHP_mode_heat_kwh=c.CHP_mode_heat.energy_kwh,
        total_generated_heat_kwh=c.total_generated_heat.energy_kwh,
        CHP_heat_fraction=c.CHP_mode_heat.energy_kwh/c.total_generated_heat.energy_kwh))


class CHPModeRequest(Model):
    """Source-defined energy split at one CHP generator boundary, Eq3-8."""
    method: Literal['EN15316-4-5-repaired-Eq3-8-generation-mode']
    boundary: NetworkBoundary
    total_fuel: EnergyPort
    total_generated_heat: EnergyPort
    CHP_mode_heat: EnergyPort
    total_generated_electricity: EnergyPort
    total_efficiency_reference: float=Field(strict=True,gt=0,le=1.2)
    mode_reference_basis: Basis
    non_CHP_heat_efficiency: float | None=Field(default=None,strict=True,gt=0,le=1.2)
    non_CHP_heat_efficiency_basis: Basis | None=None
    CHP_electric_heat_ratio: float | None=Field(default=None,strict=True,gt=0,le=100)
    CHP_ratio_basis: Basis | None=None
    non_CHP_electric_efficiency: float | None=Field(default=None,strict=True,gt=0,le=1)
    non_CHP_electric_efficiency_basis: Basis | None=None
    electricity_boundary_basis: Basis
    electricity_boundary: Literal['source_generation_output_same_auxiliary_convention_for_all_operands']

    @model_validator(mode='after')
    def scope(self):
        _ports(self.boundary,[self.total_fuel,self.total_generated_heat,self.CHP_mode_heat,self.total_generated_electricity])
        if self.boundary.delivered_carrier!='heat':
            raise ValueError('CHP mode separation is a heat/electricity generation boundary, not a cold-network proxy.')
        if self.total_fuel.energy_kwh<=0:
            raise ValueError('CHP generation mode needs positive source fuel input.')
        if self.CHP_mode_heat.energy_kwh>self.total_generated_heat.energy_kwh:
            raise ValueError('CHP-mode heat exceeds the same source total generated heat.')
        if self.total_generated_heat.energy_kwh>self.CHP_mode_heat.energy_kwh:
            if self.non_CHP_heat_efficiency is None or self.non_CHP_heat_efficiency_basis is None:
                raise ValueError('Non-CHP heat needs its own source efficiency and basis.')
        for value,basis in [(self.non_CHP_heat_efficiency,self.non_CHP_heat_efficiency_basis),
                            (self.CHP_electric_heat_ratio,self.CHP_ratio_basis),
                            (self.non_CHP_electric_efficiency,self.non_CHP_electric_efficiency_basis)]:
            if (value is None)!=(basis is None):raise ValueError('Each optional generation factor needs its matching source basis.')
        return self


def chp_mode_split(request: CHPModeRequest):
    c=_validated(request,CHPModeRequest)
    heat_total=c.total_generated_heat.energy_kwh;heat_cm=c.CHP_mode_heat.energy_kwh
    electric_total=c.total_generated_electricity.energy_kwh;fuel=c.total_fuel.energy_kwh
    heat_noncm=heat_total-heat_cm  # Eq3
    fuel_heat_noncm=heat_noncm/c.non_CHP_heat_efficiency if heat_noncm else 0.  # Eq4
    effective_fuel=fuel-fuel_heat_noncm
    if not math.isfinite(effective_fuel) or effective_fuel<=0:
        raise ValueError('CHP effective fuel after non-CHP heat separation must be positive.')
    efficiency=(electric_total+heat_cm)/effective_fuel  # Eq5
    if not math.isfinite(efficiency):raise ValueError('Nonfinite CHP effective efficiency.')
    full=efficiency>=c.total_efficiency_reference
    if full:
        electricity_cm=electric_total;electricity_noncm=fuel_electric_noncm=0.
    else:
        if c.CHP_electric_heat_ratio is None or c.non_CHP_electric_efficiency is None:
            raise ValueError('Mixed generation needs a sourced CHP electric/heat ratio and non-CHP electric efficiency.')
        electricity_cm=heat_cm*c.CHP_electric_heat_ratio  # Eq6
        electricity_noncm=electric_total-electricity_cm  # Eq7
        if electricity_noncm<0:
            raise ValueError('Source CHP ratio assigns more electricity than the measured source total; no clipping.')
        fuel_electric_noncm=electricity_noncm/c.non_CHP_electric_efficiency
    fuel_cm=fuel-fuel_electric_noncm-fuel_heat_noncm  # Eq8
    if not math.isfinite(fuel_cm) or fuel_cm<0:
        raise ValueError('Source generation split gives negative or nonfinite CHP fuel; no clipping.')
    values=dict(total_fuel_kwh=fuel,total_heat_kwh=heat_total,total_electricity_kwh=electric_total,
        CHP_heat_kwh=heat_cm,non_CHP_heat_kwh=heat_noncm,
        fuel_non_CHP_heat_kwh=fuel_heat_noncm,effective_total_efficiency=efficiency,
        CHP_electricity_kwh=electricity_cm,non_CHP_electricity_kwh=electricity_noncm,
        fuel_non_CHP_electricity_kwh=fuel_electric_noncm,CHP_fuel_kwh=fuel_cm,
        fuel_split_residual_kwh=fuel-fuel_cm-fuel_electric_noncm-fuel_heat_noncm)
    if any(not math.isfinite(v) for v in values.values()):raise ValueError('Nonfinite CHP generation split.')
    return dict(method=c.method,**values,
        mode='full_CHP_for_electric_generation' if full else 'mixed_CHP_and_non_CHP_electric_generation',
        source=dict(catalogue='505873',current_repaired_sha256=CURRENT_SOURCE_SHA256,
            selected_clauses=['6.2.2.1.2-6.2.2.1.4 Eq3-8 printed17']),
        input_basis=c.model_dump(mode='json'),component_arithmetic_checked=True,
        original_sources_authenticated=False,Czech_legal_factor_verified=False,
        whole_PENB_verified=False,can_issue=False)


class CHPAlternativeGenerationRequest(Model):
    """Eq14 heat/electricity allocation for the isolated CHP-mode source."""
    method: Literal['EN15316-4-5-Eq14-alternative-generation']
    boundary: NetworkBoundary
    CHP_mode_fuel: EnergyPort
    CHP_mode_heat: EnergyPort
    CHP_mode_electricity: EnergyPort
    reference_heat_efficiency: float=Field(strict=True,gt=0,le=1.2)
    reference_electric_efficiency: float=Field(strict=True,gt=0,le=1)
    reference_heat_basis: Basis
    reference_electric_basis: Basis
    method_selection_basis: Basis
    allocation_scope: Literal['CHP_mode_only_non_CHP_energy_ports_excluded']

    @model_validator(mode='after')
    def scope(self):
        _ports(self.boundary,[self.CHP_mode_fuel,self.CHP_mode_heat,self.CHP_mode_electricity])
        if self.boundary.delivered_carrier!='heat':
            raise ValueError('Alternative-generation CHP allocation is not a cold-network shortcut.')
        if not self.CHP_mode_heat.energy_kwh+self.CHP_mode_electricity.energy_kwh>0:
            raise ValueError('CHP allocation requires positive heat or electrical output.')
        if self.CHP_mode_fuel.energy_kwh<=0:
            raise ValueError('CHP allocation requires positive fuel input for this source boundary.')
        return self


def chp_alternative_generation(request: CHPAlternativeGenerationRequest):
    c=_validated(request,CHPAlternativeGenerationRequest)
    heat_basis=c.CHP_mode_heat.energy_kwh/c.reference_heat_efficiency
    electric_basis=c.CHP_mode_electricity.energy_kwh/c.reference_electric_efficiency
    try:
        denominator=math.fsum([heat_basis,electric_basis])
    except OverflowError as exc:
        raise ValueError('Alternative-generation allocation denominator exceeded a finite range.') from exc
    if not math.isfinite(denominator) or denominator<=0:
        raise ValueError('Alternative-generation allocation denominator must be positive and finite.')
    alpha=heat_basis/denominator  # Eq14; not a legal primary factor.
    fuel=c.CHP_mode_fuel.energy_kwh
    heat_fuel=fuel*alpha;electric_fuel=fuel*(1-alpha)  # Eq10/11 split described on18.
    # Eq14 and its explanatory paragraph on19 establish the complementary
    # heat/electricity fuel allocation; no other page18 allocation is selected.
    return dict(method=c.method,heat_allocation_fraction=alpha,
        fuel_for_heat_kwh=heat_fuel,fuel_for_electricity_kwh=electric_fuel,
        fuel_split_residual_kwh=fuel-heat_fuel-electric_fuel,
        source=dict(catalogue='505873',current_repaired_sha256=CURRENT_SOURCE_SHA256,
            selected_clauses=['6.2.2.1.6.4 Eq14 printed19','fuel complement explained in6.2.2.1.6.1 printed18']),
        input_basis=c.model_dump(mode='json'),component_arithmetic_checked=True,
        original_sources_authenticated=False,informative_defaults_selected=False,
        Czech_legal_factor_verified=False,building_consumption_calculated=False,
        whole_PENB_verified=False,can_issue=False)
