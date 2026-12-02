"""Product rating inputs for changed-system checks under Annex 1, table 3."""
import math
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .models import Model
from . import penb_fuel_basis
from .penb_energy_carriers import COMBUSTIBLE, InputCarrier
from .penb_equipment_metadata import Branch, _known_nameplate, _source, generator_inventory
from .penb_normative import Basis
from .penb_seasonal_gas import BoilerFacts


Temperature = Annotated[float, Field(strict=True, ge=-80, le=100)]
Factor = Annotated[float, Field(strict=True, gt=0)]
ADDED_GAS_BOILER_LIMIT = 1.03  # ČSN 73 0331-1:2020, A.1.1, table A.4, selected gas boiler row.


class AirToAirRating(Model):
    method: Literal['EN14511-2:2022-air-to-air-outdoor-recirculated', 'EN14511-2:2022-air-cooled-multisplit',
                    'EN14511-2:2022-air-to-air-specific-configuration']
    product_model: str = Field(min_length=1, max_length=200)
    mode: Literal['heating', 'cooling']
    outdoor_dry_c: Temperature
    outdoor_wet_c: Temperature | None = None
    indoor_dry_c: Temperature
    indoor_wet_c: Temperature
    evaporates_condensate: bool | None = Field(default=None, strict=True)
    factor_w_per_w: Factor
    tested_indoor_combination: str | None = Field(default=None, min_length=1, max_length=300,
        exclude_if=lambda value: value is None)
    air_configuration: Literal['exhaust_recirculated', 'exhaust_outdoor', 'single_duct',
                               'control_cabinet', 'close_control'] | None = Field(
                                   default=None, exclude_if=lambda value: value is None)
    test_setup: Literal['air_enthalpy', 'calorimeter_with_balancing_air_at_rating_conditions'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    calorimeter_pressure_difference_pa: float | None = Field(
        default=None, strict=True, ge=0, exclude_if=lambda value: value is None)


class LiquidLoadApplication(Model):
    product_model: str = Field(min_length=1, max_length=200)
    mode: Literal['heating', 'cooling']
    application: Literal['low', 'intermediate', 'medium', 'high', 'comfort', 'mild']
    application_basis: Basis
    factor_w_per_w: Factor


class LiquidLoadRating(LiquidLoadApplication):
    method: Literal['EN14511-2:2022-liquid-load']
    source_medium: Literal['outdoor_air', 'exhaust_air', 'water', 'brine']
    source_inlet_c: Temperature
    source_wet_bulb_c: Temperature | None = None
    source_outlet_c: Temperature | None = None
    source_brine_designation: str | None = Field(default=None, min_length=1, max_length=200)
    load_medium: Literal['water', 'brine']
    load_inlet_c: Temperature
    load_outlet_c: Temperature
    load_brine_designation: str | None = Field(default=None, min_length=1, max_length=200)


class NamedLiquidLoadRating(LiquidLoadApplication):
    method: Literal['EN14511-2:2022-liquid-load-catalogue-point']
    source_medium: Literal['outdoor_air', 'water', 'brine']
    catalogue_point: str = Field(min_length=1, max_length=40)


class WaterToAirRating(Model):
    method: Literal['EN14511-2:2022-water-to-air', 'EN14511-2:2022-water-cooled-multisplit']
    product_model: str = Field(min_length=1, max_length=200)
    mode: Literal['heating', 'cooling']
    application: Literal['source_water', 'source_brine', 'water_loop', 'cooling_tower_or_water_loop',
                         'ground_coupled', 'control_cabinet', 'close_control', 'multisplit_cooling']
    application_basis: Basis
    source_medium: Literal['water', 'brine']
    source_brine_designation: str | None = Field(default=None, min_length=1, max_length=200)
    source_inlet_c: Temperature
    source_outlet_c: Temperature
    indoor_dry_c: Temperature
    indoor_wet_c: Temperature
    factor_w_per_w: Factor
    tested_indoor_combination: str | None = Field(default=None, min_length=1, max_length=300)


class ChillerRating(Model):
    product_model: str = Field(min_length=1, max_length=200)
    application_basis: Basis
    factor_w_per_w: Factor
    efficiency_boundary: Literal['cooling_output_over_corresponding_electric_input']


class RemoteCondenserRating(ChillerRating):
    method: Literal['EN14511-2:2022-chiller-remote-condenser']
    application: Literal['comfort', 'mild']
    load_medium: Literal['water', 'brine']
    load_brine_designation: str | None = Field(default=None, min_length=1, max_length=200)
    load_inlet_c: Temperature
    load_outlet_c: Temperature
    refrigerant_bubble_point_c: Temperature
    refrigerant_liquid_temperature_c: Temperature


class FlowComparison(Model):
    tested: Factor
    required: Factor
    unit: Literal['m3/h', 'l/s', 'kg/s']

    def matches(self):
        return math.isclose(self.tested, self.required, rel_tol=1e-9)


class HeatRecoveryChillerRating(ChillerRating):
    method: Literal['EN14511-2:2022-chiller-heat-recovery-condenser']
    application: Literal['comfort', 'mild']
    condenser: Literal['unducted_air', 'ducted_air', 'water']
    condenser_inlet_c: Temperature
    condenser_manufacturer_minimum_flow: FlowComparison | None = None
    evaporator_outlet_c: Temperature
    evaporator_flow_at_standard_cooling_point: FlowComparison
    recovery_water_inlet_c: Temperature
    recovery_water_outlet_c: Temperature


class ProcessChillerRating(ChillerRating):
    method: Literal['EN14511-2:2022-process-chiller']
    service: Literal['building_cooling']
    application: Literal['high', 'medium', 'low']
    condenser_medium: Literal['outdoor_air', 'water', 'brine']
    condenser_inlet_c: Temperature
    condenser_outlet_c: Temperature | None = None
    condenser_brine_designation: str | None = Field(default=None, min_length=1, max_length=200)
    load_medium: Literal['water', 'brine']
    load_brine_designation: str | None = Field(default=None, min_length=1, max_length=200)
    load_inlet_c: Temperature
    load_outlet_c: Temperature
    manufacturer_minimum_load_flow_when_6k_unavailable: FlowComparison | None = None


class SeasonalHeatGenerationRating(Model):
    method: Literal['CZ264:2024-replacement-seasonal-generation-balance']
    branch: Branch
    source_id: str | None = Field(default=None, min_length=1, max_length=100)
    services: Literal['heating', 'dhw', 'heating_and_dhw']
    carrier: InputCarrier
    input_basis: Literal['net_calorific_value', 'gross_calorific_value', 'electricity']
    fuel_hhv_lhv_ratio: float | None = Field(default=None, strict=True, ge=1, le=1.5)
    fuel_conversion_basis: Basis | None = None
    season_input_kwh: Factor
    season_heat_output_kwh: float = Field(strict=True, ge=0)

    @model_validator(mode='after')
    def energy_basis(self):
        if self.carrier not in COMBUSTIBLE and self.carrier != 'electricity':
            raise ValueError('Sezónní bilance výroby vyžaduje palivo nebo elektřinu na vstupu vlastního zdroje.')
        if (self.input_basis == 'electricity') != (self.carrier == 'electricity'):
            raise ValueError('Základ energie musí odpovídat energonositelům zdroje.')
        converted = self.input_basis == 'gross_calorific_value'
        if any((value is not None) != converted for value in (self.fuel_hhv_lhv_ratio, self.fuel_conversion_basis)):
            raise ValueError('Pouze převod ze spalného tepla vyžaduje poměr HHV/LHV a jeho podklad.')
        if self.input_basis != 'net_calorific_value' and self.season_heat_output_kwh > self.season_input_kwh:
            raise ValueError('Výstup tepla nesmí překročit vstup elektřiny nebo energii na spalné teplo.')
        return self

    def efficiency(self):
        if self.input_basis == 'electricity':
            return self.season_heat_output_kwh / self.season_input_kwh
        net, _ = penb_fuel_basis.to_net([self.season_input_kwh], self.input_basis, self.fuel_hhv_lhv_ratio)
        return self.season_heat_output_kwh / float(net[0])


class AddedGasBoilerRating(SeasonalHeatGenerationRating):
    method: Literal['CZ264:2024-added-gas-boiler-CSN730331-A4']
    carrier: Literal['gas']
    services: Literal['heating']
    boiler: BoilerFacts
    installation_basis: Basis


class BalancedHeatRecoveryRating(Model):
    method: Literal['EN308:2022-dry-component']
    product_model: str = Field(min_length=1, max_length=200)
    balanced_airflow: Literal[True]
    nominal_flow_m3_h: Factor
    tested_flow_m3_h: Factor
    efficiency: float = Field(strict=True, ge=0, le=1)


EquipmentRating = Annotated[
    AirToAirRating | LiquidLoadRating | NamedLiquidLoadRating | WaterToAirRating |
    RemoteCondenserRating | HeatRecoveryChillerRating | ProcessChillerRating | SeasonalHeatGenerationRating |
    AddedGasBoilerRating | BalancedHeatRecoveryRating,
    Field(discriminator='method'),
]


# EN 14511-2:2022 standard rating conditions only. The columns are source
# inlet dry bulb/liquid, source wet bulb, source liquid outlet, all in °C.
HEATING_SOURCE = {
    'outdoor_air': (7, 6, None), 'exhaust_air': (20, 12, None),
    'water': (10, None, 7), 'brine': (0, None, -3),
}
COOLING_SOURCE = {'outdoor_air': (35, None, None), 'water': (30, None, 35), 'brine': (30, None, 35)}
HEATING_LOAD = {'low': (30, 35), 'intermediate': (40, 45), 'medium': (47, 55), 'high': (55, 65)}
COOLING_LOAD = {'comfort': (12, 7), 'mild': (23, 18)}
PROCESS_LOAD = {'high': (12, 7), 'medium': (-2, -8), 'low': (-19, -25)}

# Tables 5 and 22 share heating points. The cooling points in table 6
# depend on the application, while table 23 has its own multisplit point.
# Values are (permitted source fluids, source inlet/outlet, indoor dry/wet).
WATER_TO_AIR_HEATING = {
    'source_water': ({'water'}, (10, 7), (20, 15)),
    'source_brine': ({'brine'}, (0, -3), (20, 15)),
    'water_loop': ({'water'}, (20, 17), (20, 15)),
}
WATER_TO_AIR_COOLING = {
    'cooling_tower_or_water_loop': ({'water'}, (30, 35), (27, 19)),
    'ground_coupled': ({'water', 'brine'}, (10, 15), (27, 19)),
    'control_cabinet': ({'water', 'brine'}, (15, 20), (35, 24)),
    'close_control': ({'water', 'brine'}, (30, 35), (24, 17)),
}
WATER_MULTISPLIT_COOLING = {'multisplit_cooling': ({'water', 'brine'}, (30, 35), (27, 19))}

# Tables 3 and 4, outside the outdoor/recirculated air row.
AIR_CONFIGURATIONS = {
    'heating': {'exhaust_recirculated': (20, 12, 20, 12), 'exhaust_outdoor': (20, 12, 7, 6)},
    'cooling': {'exhaust_recirculated': (27, 19, 27, 19), 'exhaust_outdoor': (27, 19, 35, 24),
                'single_duct': (35, 24, 35, 24), 'control_cabinet': (35, 24, 35, 24),
                'close_control': (35, 24, 24, 17)},
}


def _air_to_air_conditions(rating, mode):
    if rating.mode != mode:
        return False
    pressure = rating.calorimeter_pressure_difference_pa
    single_duct = rating.air_configuration == 'single_duct'
    if single_duct:
        if rating.test_setup == 'calorimeter_with_balancing_air_at_rating_conditions':
            if pressure is None or pressure > 1.25:
                return False
        elif rating.test_setup != 'air_enthalpy' or pressure is not None:
            return False
    elif rating.test_setup is not None or pressure is not None:
        return False
    specific = rating.method == 'EN14511-2:2022-air-to-air-specific-configuration'
    if specific:
        return (rating.evaporates_condensate is None and
            AIR_CONFIGURATIONS[mode].get(rating.air_configuration) ==
            (rating.outdoor_dry_c, rating.outdoor_wet_c, rating.indoor_dry_c, rating.indoor_wet_c))
    if rating.air_configuration is not None:
        return False
    # Tables 3 and 4 (split) and 19 and 20 (air-cooled multisplit).
    if mode == 'heating':
        return (rating.outdoor_dry_c == 7 and rating.outdoor_wet_c == 6
            and rating.indoor_dry_c == 20 and rating.indoor_wet_c <= 15
            and rating.evaporates_condensate is None)
    return (rating.outdoor_dry_c == 35 and rating.indoor_dry_c == 27 and rating.indoor_wet_c == 19
        and (rating.outdoor_wet_c == 24 or
             (rating.outdoor_wet_c is None and rating.evaporates_condensate is False)))


def _water_to_air_conditions(rating, mode):
    multisplit = rating.method == 'EN14511-2:2022-water-cooled-multisplit'
    if rating.mode != mode:
        return False
    if mode == 'heating':
        applications = WATER_TO_AIR_HEATING
    else:
        applications = WATER_MULTISPLIT_COOLING if multisplit else WATER_TO_AIR_COOLING
    point = applications.get(rating.application)
    if point is None:
        return False
    media, source, indoor = point
    indoor_wet = rating.indoor_wet_c <= indoor[1] if mode == 'heating' else rating.indoor_wet_c == indoor[1]
    return (rating.source_medium in media and (rating.source_inlet_c, rating.source_outlet_c) == source
        and rating.indoor_dry_c == indoor[0] and indoor_wet
        and bool((rating.source_brine_designation or '').strip()) == (rating.source_medium == 'brine'))


def _liquid_load_conditions(rating, mode):
    # Tables 7–10 and 12–15 for heating, 11 and 16 for cooling.
    if mode == 'heating':
        source, load = HEATING_SOURCE, HEATING_LOAD
    else:
        source, load = COOLING_SOURCE, COOLING_LOAD
    if isinstance(rating, NamedLiquidLoadRating):
        designation = {'outdoor_air': 'A', 'water': 'W', 'brine': 'B'}[rating.source_medium]
        temperatures = load.get(rating.application)
        return (rating.mode == mode and temperatures is not None
            and rating.catalogue_point.strip().upper()
            == f'{designation}{source[rating.source_medium][0]}/W{temperatures[1]}')
    return (rating.mode == mode
        and source.get(rating.source_medium) == (rating.source_inlet_c, rating.source_wet_bulb_c, rating.source_outlet_c)
        and load.get(rating.application) == (rating.load_inlet_c, rating.load_outlet_c)
        and bool((rating.source_brine_designation or '').strip()) == (rating.source_medium == 'brine')
        and bool((rating.load_brine_designation or '').strip()) == (rating.load_medium == 'brine'))


def _chiller_conditions(rating):
    if isinstance(rating, RemoteCondenserRating):
        # Table 17: both load regimes use the same refrigerant conditions.
        return ((rating.load_inlet_c, rating.load_outlet_c) == COOLING_LOAD[rating.application]
            and (rating.refrigerant_bubble_point_c, rating.refrigerant_liquid_temperature_c) == (45, 40)
            and bool((rating.load_brine_designation or '').strip()) == (rating.load_medium == 'brine'))
    if isinstance(rating, HeatRecoveryChillerRating):
        # Table 18: ducted air and water condensers use the manufacturer minimum.
        minimum_flow = rating.condenser_manufacturer_minimum_flow
        if rating.condenser == 'unducted_air':
            minimum_flow_matches = minimum_flow is None
        else:
            minimum_flow_matches = minimum_flow is not None and minimum_flow.matches()
        return (rating.condenser_inlet_c == (30 if rating.condenser == 'water' else 35)
            and minimum_flow_matches and rating.evaporator_outlet_c == COOLING_LOAD[rating.application][1]
            and rating.evaporator_flow_at_standard_cooling_point.matches()
            and (rating.recovery_water_inlet_c, rating.recovery_water_outlet_c) == (40, 45))

    # Table 25: for medium/low temperature a manufacturer minimum load
    # flow replaces the prescribed 6 K difference only when unattainable.
    condenser = (35, None) if rating.condenser_medium == 'outdoor_air' else (30, 35)
    inlet, outlet = PROCESS_LOAD[rating.application]
    minimum_flow = rating.manufacturer_minimum_load_flow_when_6k_unavailable
    if minimum_flow is None:
        inlet_matches = rating.load_inlet_c == inlet
    else:
        inlet_matches = (rating.application != 'high' and minimum_flow.matches()
                         and rating.load_inlet_c > outlet and rating.load_inlet_c != inlet)
    return ((rating.condenser_inlet_c, rating.condenser_outlet_c) == condenser
        and bool((rating.condenser_brine_designation or '').strip()) == (rating.condenser_medium == 'brine')
        and (rating.application == 'high' or rating.load_medium == 'brine')
        and bool((rating.load_brine_designation or '').strip()) == (rating.load_medium == 'brine')
        and inlet_matches and rating.load_outlet_c == outlet)


def issue(criterion):
    indicator, rating = criterion.indicator, criterion.equipment_rating
    if indicator in ('replacement_seasonal_heat_generation_efficiency', 'added_seasonal_heat_generation_efficiency'):
        added = indicator == 'added_seasonal_heat_generation_efficiency'
        if added and not isinstance(rating, AddedGasBoilerRating):
            return 'Pro dodatečně instalovaný zdroj doložte výběr normového typu a jeho použití.'
        if not isinstance(rating, SeasonalHeatGenerationRating) or added != isinstance(rating, AddedGasBoilerRating):
            return 'Doložte tepelný výstup a energetický vstup měněného zdroje za stejnou sezónu.'
        scale = 100 if criterion.unit == '%' else 1
        efficiency = rating.efficiency()
        if not math.isclose(criterion.actual, efficiency * scale, rel_tol=1e-10, abs_tol=1e-10):
            return 'Sezónní účinnost neodpovídá bilanci zdroje na výhřevnost paliva nebo na vstup elektřiny.'
        limit = ADDED_GAS_BOILER_LIMIT if added else .80
        if (criterion.actual >= limit * scale) != (efficiency >= limit):
            return 'Zadaná a vypočtená účinnost leží na opačných stranách zákonné meze.'
        return None
    if indicator == 'other_cooling_eer':
        return 'Zkušební postup pro tento typ nekompresorového zdroje chladu vyžaduje samostatné ověření.'
    if indicator in ('heat_pump_cop', 'compressor_cooling_eer'):
        if not isinstance(rating, (AirToAirRating, LiquidLoadApplication, WaterToAirRating, ChillerRating)):
            return 'Doložte jmenovitý zkušební bod COP/EER pro zvolený typ jednotky a zkušební média.'
        if rating.factor_w_per_w != criterion.actual:
            return 'Hodnota COP/EER nesouhlasí s deklarovaným zkušebním bodem výrobku.'
        if isinstance(rating, (AirToAirRating, WaterToAirRating)):
            multisplit = rating.method in ('EN14511-2:2022-air-cooled-multisplit',
                                           'EN14511-2:2022-water-cooled-multisplit')
            if multisplit and not (rating.tested_indoor_combination or '').strip():
                return 'Pro multisplit doložte zkoušenou kombinaci venkovní a vnitřních jednotek.'
            if not multisplit and rating.tested_indoor_combination is not None:
                return 'Zkoušená sestava multisplitu nepatří k zadanému typu jednotky.'
        mode = 'heating' if indicator == 'heat_pump_cop' else 'cooling'
        if isinstance(rating, LiquidLoadApplication):
            valid = _liquid_load_conditions(rating, mode)
        elif isinstance(rating, WaterToAirRating):
            valid = _water_to_air_conditions(rating, mode)
        elif isinstance(rating, ChillerRating):
            valid = mode == 'cooling' and _chiller_conditions(rating)
        else:
            valid = _air_to_air_conditions(rating, mode)
        if not valid:
            return 'Zadané teploty a režim neodpovídají jmenovitému bodu podle ČSN EN 14511-2.'
    elif indicator == 'balanced_heat_recovery_dry_efficiency_at_half_flow':
        if not isinstance(rating, BalancedHeatRecoveryRating):
            return 'Doložte suchou účinnost samotného výměníku bez vlivu ventilátorů a jednotky podle EN 308.'
        if not math.isclose(rating.tested_flow_m3_h, rating.nominal_flow_m3_h * .5, rel_tol=1e-9):
            return 'Suchá účinnost musí být doložena při 50 % jmenovitého průtoku.'
        scale = 100 if criterion.unit == '%' else 1
        if not math.isclose(rating.efficiency * scale, criterion.actual, rel_tol=1e-10, abs_tol=1e-10):
            return 'Zadaná účinnost nesouhlasí s doloženou hodnotou samotného výměníku.'
        if (rating.efficiency >= .60) != (criterion.actual >= .60 * scale):
            return 'Zadaná a doložená účinnost leží na opačných stranách zákonné meze.'
    elif rating is not None:
        return 'Tento druh zkoušky nepatří k zadanému ukazateli.'
    return None


def seasonal_generator_issue(rating, configuration, *, calculated_systems=None):
    """Bind the seasonal ledger to the installed generator and service scope."""
    services = {'heating_and_dhw': {'heating', 'dhw'}, 'heating': {'heating'}, 'dhw': {'dhw'}}
    kind = 'resistance' if rating.carrier == 'electricity' else 'boiler'
    cfg = configuration.model_dump(mode='json') if hasattr(configuration, 'model_dump') else configuration
    for item in generator_inventory(cfg):
        if ((item['branch'], item['source_id']) == (rating.branch, rating.source_id)
                and item['carrier'] == rating.carrier and item['kind'] == kind
                and set(item['services']) == services[rating.services]):
            source = _source(cfg, rating.branch, rating.source_id)
            if isinstance(rating, AddedGasBoilerRating):
                problem = _added_boiler_issue(rating, cfg, item, source)
                if problem is not None:
                    return problem
            modeled = source.get('performance')
            if modeled is None:
                profile = source.get('boiler_profile') or source.get('boiler')
                if profile is not None and calculated_systems is not None:
                    return _hourly_boiler_issue(rating, source, profile['equipment'],
                        services[rating.services], calculated_systems)
                return None
            if kind == 'boiler':
                basis = source.get('performance_basis', source.get('fuel_energy_basis'))
                net, _ = penb_fuel_basis.to_net([1.], basis, source.get('fuel_hhv_lhv_ratio'))
                modeled /= float(net[0])
            if not math.isclose(modeled, rating.efficiency(), rel_tol=1e-10, abs_tol=1e-10):
                return 'Sezónní účinnost nesouhlasí se souhrnnou účinností tohoto zdroje v modelu.'
            return None
    return 'Sezónní bilance neodpovídá zdroji, energonositelům a službám v hodnoceném modelu.'


def _added_boiler_issue(rating, cfg, item, source):
    boiler = rating.boiler.model_dump(mode='json')
    typed_boiler = (source.get('seasonal_gas_heating') or {}).get('boiler')
    profile = source.get('boiler_profile') or source.get('boiler')
    if ((typed_boiler is not None and typed_boiler != boiler)
            or (profile is not None and profile['equipment']['boiler_type'] != 'condensing')):
        return 'Typ kotle v hodnoceném modelu neodpovídá doloženému řádku tabulky A.4.'
    nameplate = _known_nameplate(cfg, item)
    if nameplate is None:
        metadata = (cfg.get('document_data') or {}).get('equipment_metadata') or {}
        nameplate = next(({'value': row['nominal_output_kw']} for row in metadata.get('generators', [])
            if (row['branch'], row['source_id']) == (rating.branch, rating.source_id)), None)
    if nameplate is None or nameplate['value'] != rating.boiler.nominal_output_kw:
        return 'Jmenovitý výkon kotle nesouhlasí s modelem nebo s doloženými údaji zdroje.'
    return None


def _hourly_boiler_issue(rating, source, equipment, services, systems):
    from . import penb_boiler

    invalid = 'Chybí uzavřená hodinová bilance paliva a tepla pro zvolený podrobný kotel a jeho služby.'
    if not isinstance(systems.get('hourly'), list) or len(systems['hourly']) != 8760:
        return invalid
    ratio = equipment['fuel_hhv_lhv_ratio']
    heat, fuel = [], []
    try:
        for use in sorted(services):
            dispatch = systems[use + '_source_dispatch']
            row, = [item for item in dispatch['sources'] if item['id'] == rating.source_id]
            detail = row['equipment_calculation']
            audit = row['fuel_basis_audit']
            if (row['kind'] != 'boiler' or row['carrier'] != rating.carrier
                    or row['source_basis'] != source['source_basis']
                    or detail['implementation_sha256'] != penb_boiler.IMPLEMENTATION_SHA256
                    or detail['equipment_source_basis'] != equipment['source_basis']
                    or audit['input_basis'] != 'gross_calorific_value'
                    or audit['output_basis'] != 'net_calorific_value'
                    or audit['fuel_hhv_lhv_ratio'] != ratio):
                return invalid
            if rating.branch == 'shared_heating_dhw_supply':
                shared = systems['shared_heating_dhw_dispatch']
                plant, = [item for item in shared['sources'] if item['id'] == rating.source_id]
                if shared['shared_device_time_counted_once'] is not True or plant['services'][use] != row:
                    return invalid
            flows = detail['annual_flows_kwh']
            output, net, gross = row['useful_output_kwh'], row['carrier_input_kwh'], flows['fuel_input_hhv_kwh']
            auxiliary, recoverable, unrecoverable = (
                flows[k] for k in ('auxiliary_electricity_kwh','recoverable_to_room_kwh','unrecoverable_kwh'))
            pairs = ((output, flows['output_kwh']), (net, gross / ratio), (gross, audit['input_kwh']),
                (net, audit['output_kwh']), (auxiliary, row['auxiliary_kwh']),
                (gross + auxiliary, math.fsum((output, recoverable, unrecoverable))))
            if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0
                    for x in (output, net, gross, auxiliary, recoverable, unrecoverable)):
                return invalid
            if not all(type(a) in (int,float) and type(b) in (int,float)
                    and math.isfinite(a) and math.isfinite(b)
                    and math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-8) for a, b in pairs):
                return invalid
            heat.append(output)
            fuel.append(net)
        total_fuel = math.fsum(fuel)
        total_heat = math.fsum(heat)
    except (KeyError, TypeError, ValueError, OverflowError):
        return invalid
    if total_fuel <= 0:
        return invalid
    seasonal = total_heat / total_fuel
    declared = rating.efficiency()
    limit = ADDED_GAS_BOILER_LIMIT if isinstance(rating, AddedGasBoilerRating) else .80
    if (not math.isclose(seasonal, declared, rel_tol=1e-10, abs_tol=1e-10)
            or (seasonal >= limit) != (declared >= limit)):
        return 'Doložená sezónní účinnost se liší od výstupu podrobného modelu kotle.'
    return None
