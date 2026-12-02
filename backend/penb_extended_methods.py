"""Fixed, typed local entry points for selected methods from six supplied sources.

These calculators do not replace the assessment compiler or approve a building.
Every source-derived operand must retain its own basis.  No executable name,
path, URL, or imported vendor result can be supplied as an operation.
"""
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field

from .models import Model
from . import penb_czech_design_properties as materials
from . import penb_material_dynamics as dynamics
from . import penb_emission15316 as emission
from . import penb_emission_m2 as emission_m2
from . import penb_local_generation15316 as local_generation
from . import penb_economics15459 as economics
from . import penb_cooling_storage16798 as cold_storage
from . import penb_cooling_storage_dispatch as cold_dispatch
from . import penb_ahu_duct16798 as ahu_duct
from . import penb_ahu_recirculation as ahu_recirculation
from . import penb_duct_leakage_flow as duct_flow
from . import penb_duct_pressure as duct_pressure
from . import penb_leaky_duct_states as duct_states
from . import penb_leaky_duct_water as duct_water
from . import penb_duct_native as duct_native
from . import penb_unit_treatment as unit_treatment
from . import penb_solar_thermal15316 as solar_thermal
from . import penb_stratified_store15316 as stratified_store
from . import penb_construction_boundaries as construction_boundaries
from . import penb_opening_transmittance as opening_transmittance
from . import penb_opening_variants as opening_variants
from . import penb_opening_record as opening_record
from . import penb_bridge_results as bridge_results
from . import penb_bridge_coupling as bridge_coupling
from . import penb_thermal_bridge_inventory as bridge_inventory
from . import penb_construction_preparation as construction_preparation


class CompleteEmission(Model):
    request: emission.HourlySetpointRequest
    original: emission.ThermalLoadPort
    adjusted: emission.ThermalLoadPort
    outdoor_temperature_c: list[emission.Temperature] = Field(min_length=1, max_length=8760)
    auxiliaries: list[emission.Auxiliary] = Field(max_length=1000)


def _complete(value):
    return emission.complete_hourly(value.request, value.original, value.adjusted,
        outdoor_temperature_c=value.outdoor_temperature_c, auxiliaries=value.auxiliaries)


OPERATIONS = {
    **construction_boundaries.OPERATORS,
    **opening_transmittance.OPERATORS,
    **opening_variants.OPERATORS,
    **opening_record.OPERATORS,
    **bridge_results.OPERATORS,
    'thermal_bridge_boundary_couplings': (bridge_coupling.Request, bridge_coupling.calculate),
    **bridge_inventory.OPERATORS,
    **construction_preparation.OPERATORS,
    'solar_thermal_monthly': (solar_thermal.Request, solar_thermal.calculate),
    'stratified_thermal_store': (stratified_store.Request, stratified_store.calculate),
    'concrete_material': (materials.ConcreteSelection, materials.concrete_material),
    'design_conductivity': (materials.ConductivityConversion, materials.design_conductivity),
    'material_heat_storage': (materials.MaterialHeatStorage, materials.material_heat_storage),
    'winter_design_temperature': (materials.WinterDesignTemperature, materials.winter_design_temperature),
    'periodic_construction': (dynamics.Request, dynamics.calculate),
    'effective_thickness_capacity': (dynamics.EffectiveThicknessRequest, dynamics.simplified_capacity),
    'emission_period': (emission.PeriodHeating, emission.calculate_period),
    'emission_hourly_prepare': (emission.HourlySetpointRequest, emission.prepare_hourly_setpoint),
    'emission_hourly_complete': (CompleteEmission, _complete),
    'emission_hourly_m2_pair': (emission_m2.Request, emission_m2.calculate),
    'local_generator_onoff': (local_generation.CorrectedOnOff, local_generation.calculate_onoff),
    'local_stove': (local_generation.LocalStove, local_generation.calculate_stove),
    'local_generator_fuel_rating': (local_generation.FuelInputRating, local_generation.fuel_input_rating),
    'local_generator_loss_factors': (local_generation.LossFactorRequest, local_generation.derive_loss_factors),
    'local_generator_derived_onoff': (local_generation.DerivedOnOff, local_generation.calculate_derived_onoff),
    'local_generator_modulation_corrections': (local_generation.ModulationCorrections, local_generation.derive_modulation_corrections),
    'local_generator_modulating': (local_generation.ModulatingGenerator, local_generation.calculate_modulating),
    'local_generator_interval': (local_generation.LocalGeneratorInterval, local_generation.calculate_interval),
    'economic_global_cost': (economics.Case, economics.calculate),
    'economic_comparison': (economics.Comparison, economics.compare_cases),
    'cyclic_cooling_storage': (cold_storage.Case, cold_storage.calculate),
    'cooling_storage_product': (cold_storage.Product, cold_storage.product_parameters),
    'cooling_storage_state_trajectory': (cold_storage.Trajectory, cold_storage.calculate_state_trajectory),
    'cooling_storage_interval_losses': (cold_storage.LossRequest, cold_storage.calculate_interval_losses),
    'cooling_storage_pump': (cold_storage.PumpRequest, cold_storage.calculate_pump),
    'cooling_storage_dispatch': (cold_dispatch.Request, cold_dispatch.calculate),
    'tight_supply_duct': (ahu_duct.Request,ahu_duct.calculate),
    'tight_AHU_recirculation': (ahu_recirculation.Request,ahu_recirculation.calculate),
    'detailed_duct_leakage_flow': (duct_flow.Request,duct_flow.calculate),
    'detailed_duct_pressure': (duct_pressure.Request,duct_pressure.calculate),
    'adiabatic_leaky_duct_state': (duct_states.Request,duct_states.calculate),
    'leaky_duct_room_water': (duct_water.Request,duct_water.calculate),
    'native_duct_pressure_prepare': (duct_native.Preparation,duct_native.prepare),
    'central_unit_treatment': (unit_treatment.Request,unit_treatment.calculate),
}

Operation = Literal['construction_surface_iso6946','construction_air_gap_iso6946','construction_ventilated_assembly_iso6946',
    'opening_transmittance_iso10077','opening_shutter_declared_resistance',
    'opening_calculation_record_iso10077',
    'opening_surface_films_iso10077','opening_air_space_iso10077',
    'opening_coupled_glazing_iso10077','opening_double_window_iso10077','opening_coupled_window_iso10077',
    'thermal_bridge_linear_iso10211','thermal_bridge_point_iso10211','thermal_bridge_boundary_couplings','construction_point_fastener_iso10211',
    'thermal_bridge_inventory','thermal_bridge_prepare_input',
    'construction_prepare_input',
    'solar_thermal_monthly','stratified_thermal_store','concrete_material', 'design_conductivity', 'material_heat_storage',
    'winter_design_temperature', 'periodic_construction', 'effective_thickness_capacity',
    'emission_period', 'emission_hourly_prepare', 'emission_hourly_complete', 'emission_hourly_m2_pair',
    'local_generator_onoff', 'local_stove', 'local_generator_fuel_rating',
    'local_generator_loss_factors', 'local_generator_derived_onoff',
    'local_generator_modulation_corrections', 'local_generator_modulating', 'local_generator_interval',
    'economic_global_cost', 'economic_comparison', 'cyclic_cooling_storage',
    'cooling_storage_product', 'cooling_storage_state_trajectory',
    'cooling_storage_interval_losses', 'cooling_storage_pump', 'cooling_storage_dispatch','tight_supply_duct','tight_AHU_recirculation','detailed_duct_leakage_flow','detailed_duct_pressure','adiabatic_leaky_duct_state','leaky_duct_room_water','native_duct_pressure_prepare','central_unit_treatment']


class Calculation(Model):
    operation: Operation
    payload: dict


def calculate(request: Calculation | dict):
    r = Calculation.model_validate(request)
    model, function = OPERATIONS[r.operation]
    return function(model.model_validate(r.payload))


def contract():
    return dict(version='source-components-2026-10-31-construction-preparation-v1',
        request_schema=Calculation.model_json_schema(),
        operations={name: model.model_json_schema() for name, (model, _) in OPERATIONS.items()},
        emission=emission.contract(), emission_two_pass_M2=emission_m2.contract(),
        local_generation=local_generation.contract(),
        solar_thermal=solar_thermal.contract(),
        stratified_thermal_store=stratified_store.contract(),
        construction_boundaries=construction_boundaries.contract(),
        opening_transmittance=opening_transmittance.contract(),
        construction_preparation=construction_preparation.contract(),
        economics=economics.contract(), cooling_storage=cold_storage.contract(),
        cooling_storage_hourly_state=cold_storage.state_contract(),
        cooling_storage_control=cold_dispatch.contract(),
        tight_supply_duct=ahu_duct.contract(),
        tight_AHU_recirculation=ahu_recirculation.contract(),
        detailed_duct_leakage_flow=duct_flow.contract(),
        detailed_duct_pressure=duct_pressure.contract(),
        adiabatic_leaky_duct_state=duct_states.contract(),
        leaky_duct_room_water=duct_water.contract(),
        native_duct_pressure=duct_native.contract(),
        central_unit_treatment=unit_treatment.contract(),
        input_identity_required=True, mutates_building=False,
        source_registration_is_not_method_acceptance=True,
        periodic_capacity_is_not_ISO52016_air_capacity=True,
        emission_hourly_requires_original_and_adjusted_M2_runs=True,
        economic_global_cost_does_not_replace_statutory_alternative_simple_payback=True,
        disclosed_source_interpretations_are_not_normative_acceptance=True,
        nonzero_energy_balance_residual_prevents_downstream_use=True,
        whole_PENB_accepted=False, native_vendor_parity=False, can_issue=False)


router = APIRouter(prefix='/api/penb/extended-methods', tags=['PENB source methods'])


@router.get('')
def get_contract():
    return contract()


@router.post('/calculate')
def calculate_route(request: Calculation):
    try:
        return calculate(request)
    except (ValueError,ArithmeticError) as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc
