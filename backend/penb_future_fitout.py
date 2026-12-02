"""Zone-local application of § 4(9)(f) for systems selected after completion."""
from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from .models import Model
from .penb_auxiliary import Auxiliary
from .penb_energy_carriers import COMBUSTIBLE, InputCarrier
from .penb_normative import Basis
from .penb_reference_ventilation import ReferenceFanDesign
from .penb_cooling_generation import Compressor, ExternalControls
from .penb_fitout_cold_storage import SharedColdWaterStorage
from .penb_fitout_stove_buffer import Buffer

LAW = 'Vyhláška 264/2020 Sb., § 4 odst. 9 písm. f) a příloha 1 tabulka 1'
REFERENCE_STATES = frozenset({'unspecified', 'distribution_only'})
Service = Literal['heating', 'cooling', 'ventilation', 'humidity', 'dhw', 'lighting']
COOLING_REFERENCE = (2.7, .85, .85)


class ThermalServiceDesign(Model):
    carrier: InputCarrier
    auxiliary: Auxiliary


class HeatingDesign(ThermalServiceDesign):
    distribution_boundary: Literal['inside', 'outside', 'inside_and_outside']
    indoor_distribution_recovery_fraction: float = Field(ge=0, le=1)

    @model_validator(mode='after')
    def recovery_boundary(self):
        if self.distribution_boundary == 'outside' and self.indoor_distribution_recovery_fraction:
            raise ValueError('Rozvod mimo budovu nemůže vracet ztráty do obsloužené zóny.')
        return self


class SharedWaterStorage(Model):
    id: str = Field(min_length=1, max_length=100)
    ambient_zone_id: str = Field(min_length=1, max_length=100)
    standing_loss_share: float = Field(gt=0, le=1)
    source_basis: Basis


class WaterDesign(ThermalServiceDesign):
    hot_c: float = Field(ge=10, le=90)
    cold_c: float = Field(ge=0, le=30)
    storage_l: float = Field(ge=0, le=1e5)
    pipe_inside_m: float = Field(ge=0, le=1e4)
    pipe_outside_m: float = Field(ge=0, le=1e4)
    pipe_operation: Literal['continuous', 'draw_hours']
    storage_recovery_fraction: float = Field(ge=0, le=1)
    indoor_pipe_recovery_fraction: float = Field(ge=0, le=1)
    shared_storage: SharedWaterStorage | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Společný fyzický zásobník. storage_l je celkový objem skupiny, podíly ztrát musí dát 1. Zdrojový podklad určuje umístění a rozdělení ztrát.')

    @model_validator(mode='after')
    def physical(self):
        if self.hot_c <= self.cold_c:
            raise ValueError('Teplota budoucí TV musí být vyšší než teplota studené vody.')
        if (not self.storage_l and self.storage_recovery_fraction
                or not self.pipe_inside_m and self.indoor_pipe_recovery_fraction):
            raise ValueError('Vratné ztráty vyžadují příslušný zásobník nebo vnitřní rozvod.')
        if self.shared_storage is not None and not self.storage_l:
            raise ValueError('Společný zásobník TV vyžaduje doložený kladný celkový objem.')
        return self


class HumidityRoomEffect(Model):
    convective_kwh_per_kg: float = Field(ge=-10.,le=10.)
    radiant_kwh_per_kg: float = Field(ge=-10.,le=10.)


class MoistureSupplyProfile(Model):
    method: Literal['EN16798-5-1-Eq44-declared-operating','EN16798-5-1-Eq44-45-declared-nominal-and-corrections']
    source_basis: Basis
    outdoor_climate_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    calendar: Literal['hourly_nonleap_2001_no_DST']
    boundary: Literal['balanced_outdoor_air_previous_room_extract_no_phase_change_or_active_moisture_in_ahu']
    eligible_flow_m3_h: list[Annotated[float,Field(ge=0.,le=1e6)]] = Field(min_length=8760,max_length=8760)
    core_supply_outlet_c: list[Annotated[float,Field(ge=-80.,le=80.)]] = Field(min_length=8760,max_length=8760)
    core_extract_outlet_c: list[Annotated[float,Field(ge=-80.,le=80.)]] = Field(min_length=8760,max_length=8760)
    final_supply_temperature_c: list[Annotated[float,Field(ge=-80.,le=80.)]] = Field(min_length=8760,max_length=8760)
    operating_effectiveness: list[Annotated[float,Field(ge=0.,le=1.)]] | None = Field(
        default=None,min_length=8760,max_length=8760,exclude_if=lambda value:value is None)
    nominal_effectiveness: float | None = Field(default=None,ge=0.,le=1.,exclude_if=lambda value:value is None)
    hourly_correction_product: list[Annotated[float,Field(ge=0.,le=20.)]] | None = Field(
        default=None,min_length=8760,max_length=8760,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def operand_choice(self):
        if self.method=='EN16798-5-1-Eq44-declared-operating':
            complete=self.operating_effectiveness is not None and self.nominal_effectiveness is None and self.hourly_correction_product is None
        else:
            complete=self.operating_effectiveness is None and self.nominal_effectiveness is not None and self.hourly_correction_product is not None
        if not complete:
            raise ValueError('Doložte buď provozní účinnost, nebo jmenovitou účinnost a hodinový součin korekcí.')
        if self.nominal_effectiveness is not None and any(
                self.nominal_effectiveness*factor>1. for factor in self.hourly_correction_product):
            raise ValueError('Provozní účinnost přenosu vlhkosti musí ležet od 0 do 1.')
        return self

    def reference_parameter_application(self):
        if self.nominal_effectiveness==.20:
            return 'nominal_with_hourly_corrections'
        if self.operating_effectiveness is not None and all(
                not flow or value==.20 for flow,value in zip(self.eligible_flow_m3_h,self.operating_effectiveness,strict=True)):
            return 'operating_during_flow'
        raise ValueError('Doložte referenčních 20 % jako jmenovitou účinnost s korekcemi nebo provozní účinnost při průtoku.')


class RoomHumidityState(Model):
    source_basis: Basis
    initial_humidity_ratio_kg_kg: float = Field(ge=0,le=.5)
    material_exchange: Literal['ISO52016-B20-default-zero','externally_calculated_material_exchange']
    material_absorption_kg_h: list[Annotated[float,Field(ge=-1e6,le=1e6)]] | None = Field(
        default=None,min_length=8760,max_length=8760,exclude_if=lambda value:value is None)
    ventilation_moisture: dict[Literal['actual','classification','requirement'],MoistureSupplyProfile] | None = Field(
        default=None,min_length=2,max_length=3,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def material(self):
        if (self.material_exchange=='externally_calculated_material_exchange')!=(self.material_absorption_kg_h is not None):
            raise ValueError('Doložená absorpce či desorpce materiálu vyžaduje vlastní hodinovou řadu.')
        if self.ventilation_moisture is not None:
            if not {'actual','classification'}<=self.ventilation_moisture.keys():
                raise ValueError('Nucený přívod vyžaduje samostatný skutečný a klasifikační profil vlhkosti.')
            for role,profile in self.ventilation_moisture.items():
                if role!='actual':
                    profile.reference_parameter_application()
        return self


class PassiveRoomHumidity(RoomHumidityState):
    internal_moisture_kg_h: list[Annotated[float,Field(ge=0,le=1e6)]] | None = Field(
        default=None,min_length=8760,max_length=8760,exclude_if=lambda value:value is None)


HumidityRate = Annotated[float, Field(ge=0., le=1e6)]


class RoomFirstHumidity(Model):
    source_basis: Basis
    baseline: Literal['attained_supply_with_sensible_control_only']
    available_water_kg_h: dict[Literal['humidification','dehumidification'], HumidityRate | list[HumidityRate]] = Field(
        min_length=1, max_length=2)
    local_priority_schedule: list[StrictBool] | None = Field(default=None, min_length=8760, max_length=8760,
        exclude_if=lambda value: value is None,
        description='Doložená přednost po hodinách. True znamená nejdřív místní zařízení, False nejdřív VZT. Limity zařízení platí v obou pořadích.')

    @model_validator(mode='after')
    def annual_clock(self):
        if any(isinstance(value, list) and len(value) != 8760 for value in self.available_water_kg_h.values()):
            raise ValueError('Hodinový výkon místní úpravy vlhkosti musí pokrýt 8 760 hodin.')
        return self


class LocalHumidityDesign(RoomHumidityState):
    method: Literal['independent_room_moisture_no_sensible_exchange','independent_room_moisture_with_sensible_exchange']
    humidification_carrier: InputCarrier | None = None
    dehumidification_carrier: InputCarrier | None = None
    room_effects: dict[Literal['humidification','dehumidification'],HumidityRoomEffect] | None = Field(
        default=None,exclude_if=lambda value:value is None)
    room_effects_basis: Basis | None = Field(default=None,exclude_if=lambda value:value is None)
    adjacent_passive_zones: dict[str,PassiveRoomHumidity] | None = Field(
        default=None,min_length=1,max_length=19,exclude_if=lambda value:value is None)
    active_ahu_priority_basis: Basis | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Doložený přednostní přívod aktivní VZT. Místní zařízení upravuje zbytkovou potřebu zóny po dosaženém přívodu.')
    room_first_priority: RoomFirstHumidity | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def shares_active_ahu(self):
        return self.active_ahu_priority_basis is not None or self.room_first_priority is not None

    @model_validator(mode='after')
    def treatment(self):
        if self.humidification_carrier is None and self.dehumidification_carrier is None:
            raise ValueError('Budoucí úprava vlhkosti vyžaduje doložený energonositel alespoň pro jeden směr úpravy.')
        if self.active_ahu_priority_basis is not None and self.room_first_priority is not None:
            raise ValueError('Společná úprava vlhkosti vyžaduje jediné doložené pořadí zařízení.')
        if self.shares_active_ahu and (self.ventilation_moisture is not None
                or self.adjacent_passive_zones is not None):
            raise ValueError('Při společné úpravě se stav přívodu a sousedních zón přebírá z aktivní sítě VZT.')
        directions={key for key in ('humidification','dehumidification') if getattr(self,key+'_carrier') is not None}
        if self.room_first_priority is not None and set(self.room_first_priority.available_water_kg_h) != directions:
            raise ValueError('Přednostní místní zařízení vyžaduje dostupný výkon pro každý zvolený směr úpravy.')
        with_effects=self.method=='independent_room_moisture_with_sensible_exchange'
        if with_effects!=(self.room_effects is not None) or with_effects!=(self.room_effects_basis is not None):
            raise ValueError('Citelné teplo úpravy vlhkosti vyžaduje doložené podepsané účinky do vzduchu a na povrchy.')
        if with_effects:
            if set(self.room_effects)!=directions:
                raise ValueError('Doložte samostatný tepelný účinek pro každý zvolený směr úpravy vlhkosti.')
        return self


class CoolingNameplate(Model):
    nominal_output_kw: float = Field(gt=0, le=1e6)
    source_basis: Basis


class SharedCoolingCompressor(Model):
    source_id: str = Field(min_length=1, max_length=100)
    product: Compressor
    external_controls: ExternalControls
    enabled: bool | list[bool]
    nameplate: CoolingNameplate | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def hour_count(self):
        if isinstance(self.enabled, list) and len(self.enabled) != 8760:
            raise ValueError('Kalendář chladicího zdroje vyžaduje 8 760 hodin.')
        return self


class SharedCoolingGeneration(Model):
    method: Literal['EN16798-13-method1-sequential-priority-air-compressors']
    source_basis: Basis
    sources_in_priority_order: list[SharedCoolingCompressor] = Field(min_length=2, max_length=20)

    @model_validator(mode='after')
    def source_ids(self):
        ids = {source.source_id for source in self.sources_in_priority_order}
        if len(ids) != len(self.sources_in_priority_order):
            raise ValueError('Společná výroba chladu vyžaduje jedinečná ID chladicích zdrojů.')
        return self


class SharedAHUCooling(Model):
    source_basis: Basis
    source_ids: dict[Literal['actual', 'classification', 'requirement'], Annotated[str, Field(min_length=1, max_length=100)]]
    network_boundary: Literal['constant_water_supply_branch_control_no_storage_or_separate_distribution_auxiliary',
        'constant_water_supply_shared_sensible_storage_sensible_cooling_only',
        'constant_water_supply_shared_storage_cooling_and_dehumidification']
    generator_supply_c: float = Field(ge=0, le=30,
        description='Doložená konstantní výstupní teplota společného vodního zdroje s oddělenou regulací spotřebičů.')
    nameplate: CoolingNameplate | None = Field(default=None, exclude_if=lambda value: value is None)
    actual_generation: SharedCoolingGeneration | None = Field(default=None, exclude_if=lambda value: value is None)
    actual_storage: SharedColdWaterStorage | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def actual_source(self):
        if 'actual' not in self.source_ids:
            raise ValueError('Společný chladicí zdroj vyžaduje identifikátor hodnocené soustavy.')
        if self.actual_generation is not None and self.nameplate is not None:
            raise ValueError('U více chladičů dokládejte jmenovité výkony jednotlivých zdrojů.')
        mixed_storage = self.network_boundary == 'constant_water_supply_shared_storage_cooling_and_dehumidification'
        storage_boundary = mixed_storage or self.network_boundary == 'constant_water_supply_shared_sensible_storage_sensible_cooling_only'
        if storage_boundary != (self.actual_storage is not None):
            raise ValueError('Zvolená hranice vodní akumulace vyžaduje skutečný doložený zásobník.')
        if self.actual_storage is not None:
            if mixed_storage != (self.actual_storage.mixed_service_basis is not None):
                raise ValueError('Společné chlazení a odvlhčování ze zásobníku vyžaduje doklad o přiřazení spotřeby službám.')
            sources = self.actual_generation.sources_in_priority_order if self.actual_generation else ()
            if bool(sources) == (self.actual_storage.compressor is not None):
                raise ValueError('Zásobník vyžaduje buď vlastní kompresor, nebo zdroje ze společného pořadí.')
            if self.actual_storage.product.id in {unit.source_id for unit in sources}:
                raise ValueError('ID zásobníku se nesmí shodovat s ID fyzického zdroje chladu.')
        if self.actual_storage is not None and any(abs(row.required_supply_temperature_c-self.generator_supply_c)>1e-8
                for row in self.actual_storage.hourly):
            raise ValueError('Hodinové požadavky zásobníku musejí odpovídat doložené teplotě společného rozdělovače.')
        return self


class ResidentialSharedDHWCoverage(Model):
    method: Literal['CSN730331-1-A1-other-combined-dhw-runtime-and-power',
        'CZ264-D1-2-hourly-bivalent-shared-dhw-curve']
    source_basis: Basis
    primary_source_id: str = Field(min_length=1, max_length=100)
    common_supply_boundary: Literal['fully_mixed_common_header_all_connected_sources']


BIVALENT_CURVE_METHOD = 'CZ264-D1-2-hourly-bivalent-heat-pump-curve'
BIVALENT_DHW_CURVE_METHOD = 'CZ264-D1-2-hourly-bivalent-shared-dhw-curve'
BIVALENT_TABLE_METHOD = 'CSN730331-1-A1-tabular-bivalent-heat-pump-heating'
BIVALENT_HEATING_LIMIT = {'air_to_water': .94, 'water_or_ground_to_water': .96}
HeatFraction = Annotated[float, Field(ge=0., le=1., strict=True, allow_inf_nan=False)]

LOCAL_HEATING_LIMIT = {
    'without_flue': 0.,
    'manual_no_storage': .20,
    'automatic_no_storage': .30,
    'manual_storage': .35,
    'automatic_storage': .40,
    'manual_storage_large_room': .50,
    'automatic_large_room': .70,
    'manual_water_exchanger': .35,
    'automatic_water_exchanger': .50,
}


class LocalWaterExchanger(Model):
    method: Literal['CSN-EN15316-4-8-8.3-room-led-hydronic-terminals', 'CSN-EN15316-4-8-8.3-room-led-hydronic-buffer']
    source_basis: Basis
    nominal_water_output_kw: float = Field(gt=0., le=1e6)
    combustion_efficiency_lhv: float = Field(gt=0., le=1.)
    burner_auxiliary_kw: float = Field(ge=0., le=1e4)
    blower_auxiliary_kw: float = Field(ge=0., le=1e4)
    standby_auxiliary_kw: float = Field(ge=0., le=1e4)
    boundary: Literal['shared_terminal_header_no_storage_no_forced_ventilation_no_useful_auxiliary_heat',
        'shared_terminal_header_via_buffer_no_forced_ventilation_no_useful_auxiliary_heat']
    dispatch_priority: int = Field(ge=1, le=1000)
    water_fraction_by_zone: dict[str, HeatFraction | list[HeatFraction]] = Field(min_length=1, max_length=20)
    buffer: Buffer | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def close_water_routes(self):
        import numpy as np
        storage_selected = self.buffer is not None
        if (storage_selected != self.method.endswith('-buffer')
                or storage_selected != self.boundary.startswith('shared_terminal_header_via_buffer')):
            raise ValueError('Zapojení výměníku musí odpovídat zvolené metodě a skutečnému zásobníku.')
        if storage_selected and abs(self.buffer.layout.heaters_in_priority_order[0].thermal_power_kw-self.nominal_water_output_kw)>1e-9:
            raise ValueError('Nabíjecí port zásobníku musí být doložen pro jmenovitý vodní výkon kamen.')
        fractions = list(self.water_fraction_by_zone.values())
        if any(isinstance(series, list) and len(series) != 8760 for series in fractions):
            raise ValueError('Hodinové rozdělení tepla z výměníku vyžaduje 8 760 hodin.')
        if (any(not np.any(np.asarray(series) > 0.) for series in fractions)
                or not np.allclose(sum(np.asarray(series) for series in fractions), 1., rtol=0., atol=1e-10)):
            raise ValueError('Každá větev musí odebírat teplo a hodinové podíly výměníku musí dát dohromady 1.')
        return self


class LocalSupplementalHeating(Model):
    id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    category: Literal['without_flue', 'manual_no_storage', 'automatic_no_storage',
        'manual_storage', 'automatic_storage', 'manual_storage_large_room', 'automatic_large_room',
        'manual_water_exchanger', 'automatic_water_exchanger']
    carrier: InputCarrier
    nominal_room_output_kw: float = Field(gt=0., le=1e6)
    seasonal_efficiency_lhv: float | None = Field(default=None, gt=0., le=1., exclude_if=lambda value: value is None,
        description='Doložená sezónní účinnost od výhřevnosti paliva k užitečnému teplu přímo v místnosti.')
    available_fraction: HeatFraction | list[HeatFraction]
    requested_fraction: HeatFraction | list[HeatFraction] | None = Field(default=None,
        exclude_if=lambda value: value is None,
        description='Podíl na potřebě koncového vytápění zóny po účinku VZT. Bez zadání je rovnoměrně použita tabulka A.1.')
    room_volume_m3: float | None = Field(default=None, gt=0., le=1e8, exclude_if=lambda value: value is None)
    auxiliary: Auxiliary | None = Field(default=None, exclude_if=lambda value: value is None)
    water_exchanger: LocalWaterExchanger | None = Field(default=None, exclude_if=lambda value: value is None)

    @property
    def maximum_annual_fraction(self):
        return LOCAL_HEATING_LIMIT[self.category]

    @model_validator(mode='after')
    def supported_room_heater(self):
        solid_carriers = {'wood', 'pellets', 'coal'}
        if self.carrier not in (COMBUSTIBLE if self.category == 'without_flue' else solid_carriers):
            raise ValueError('Typ lokálního zdroje podle A.1 neodpovídá jeho doloženému palivu.')
        if self.category.endswith('_large_room') != (self.room_volume_m3 is not None):
            raise ValueError('Podíl pro velkou místnost vyžaduje doložený vnitřní objem místnosti se zdrojem.')
        water = self.category.endswith('_water_exchanger')
        if (water != (self.water_exchanger is not None)
                or (self.seasonal_efficiency_lhv is not None) != (not water)
                or (self.auxiliary is not None) != (not water)):
            raise ValueError('Kamna s výměníkem vyžadují vlastní výkonové a pomocné parametry, přímá kamna sezonní účinnost a pomocnou energii.')
        if water and self.water_exchanger.buffer is not None and (
                self.water_exchanger.buffer.layout.heaters_in_priority_order[0].physical_source_id != self.id
                or self.water_exchanger.buffer.layout.store.physical_store_id == self.id):
            raise ValueError('Zásobník vyžaduje samostatné ID a musí být připojen ke stejným fyzickým kamnům.')
        for schedule in (self.available_fraction, self.requested_fraction,
                         self.auxiliary.operating_fraction if self.auxiliary else None):
            if isinstance(schedule, list) and len(schedule) != 8760:
                raise ValueError('Hodinový provoz lokálního zdroje musí pokrýt 8 760 hodin.')
        if isinstance(self.requested_fraction, float) and self.requested_fraction > self.maximum_annual_fraction:
            raise ValueError('Stálý podíl lokálního zdroje přesahuje mez tabulky A.1.')
        return self


class TabularBivalentHeating(Model):
    source_basis: Basis
    heat_pump_type: Literal['air_to_water', 'water_or_ground_to_water']
    requested_fraction: HeatFraction | list[HeatFraction] | None = Field(default=None, exclude_if=lambda value:value is None,
        description='Doložený stálý nebo hodinový podíl TČ na výstupu společného zdroje. Bez doloženého podílu se mez z tabulky A.1 vztahuje k celé užitečné potřebě včetně předřazených zdrojů. Roční podíl v obytné zóně nesmí překročit mez tabulky.')

    @property
    def maximum_annual_fraction(self):
        return BIVALENT_HEATING_LIMIT[self.heat_pump_type]

    @model_validator(mode='after')
    def complete_fraction(self):
        fraction = self.requested_fraction
        if isinstance(fraction,list) and len(fraction) != 8760:
            raise ValueError('Hodinový podíl bivalentního TČ musí pokrýt 8 760 hodin.')
        if isinstance(fraction,float) and fraction > self.maximum_annual_fraction:
            raise ValueError('Stálý podíl bivalentního TČ přesahuje mez ČSN 73 0331-1, tabulka A.1.')
        return self


class ResidentialHeatCoverage(Model):
    method: Literal['CSN730331-1-A1-central-sources-runtime-and-power',
                    'CZ264-D1-2-hourly-bivalent-heat-pump-curve',
                    'CSN730331-1-A1-tabular-bivalent-heat-pump-heating']
    source_basis: Basis
    residential_zone_ids: list[str] = Field(min_length=1, max_length=20)
    primary_source_id: str = Field(min_length=1, max_length=100)
    supplemental_source_ids: list[str] = Field(min_length=1, max_length=19)
    common_supply_boundary: Literal['fully_mixed_common_header_all_connected_sources']
    shared_dhw: ResidentialSharedDHWCoverage | None = Field(default=None, exclude_if=lambda value: value is None)
    bivalent_control_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None)
    tabular_bivalent: TabularBivalentHeating | None = Field(default=None, exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def distinct_primary(self):
        if any(len(set(ids)) != len(ids) for ids in (self.residential_zone_ids, self.supplemental_source_ids)):
            raise ValueError('Identifikátory zón a doplňkových zdrojů musejí být jedinečné.')
        if self.primary_source_id in self.supplemental_source_ids:
            raise ValueError('Hlavní zdroj se nesmí současně vykázat jako doplňkový.')
        if (self.method == BIVALENT_CURVE_METHOD) != (self.bivalent_control_basis is not None):
            raise ValueError('Hodinová bivalence vyžaduje doložené řízení TČ a dohřevu.')
        if (self.method == BIVALENT_TABLE_METHOD) != (self.tabular_bivalent is not None):
            raise ValueError('Tabulková bivalence vyžaduje doložený typ TČ a podíl podle tabulky A.1.')
        return self


class ServiceStatus(Model):
    status: Literal['specified', 'unspecified', 'distribution_only']
    source_basis: Basis
    separate_ahu_terminal_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Samostatný koncový systém pokrývá zbytkovou potřebu místnosti. VZT upravuje přívod na vlastní doložený teplotní profil a má samostatný zdroj.')
    shared_ahu_heating_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Projekt dokládá, že známá výroba tepla zásobuje ohřívač VZT i budoucí koncové vytápění; koncové sdílení a rozvod se uvažují referenčně.')
    shared_ahu_heating_source_ids: list[Annotated[str, Field(min_length=1, max_length=100)]] | None = Field(
        default=None, min_length=1, max_length=20, exclude_if=lambda value: value is None,
        description='Identifikátory zdrojů společné výroby připojených k vytápění hodnocené budovy.')
    local_supplemental_heating: list[LocalSupplementalHeating] = Field(default_factory=list, max_length=20,
        exclude_if=lambda value: not value,
        description='Nejprve přímé zdroje v pořadí seznamu, potom kamna s vodním výměníkem podle priority zapojení.')
    shared_ahu_cooling: SharedAHUCooling | None = Field(default=None, exclude_if=lambda value: value is None)
    fan_design: ReferenceFanDesign | None = Field(default=None, exclude_if=lambda value: value is None)
    cooling_distribution_boundary: Literal['inside','outside','inside_and_outside'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    heating_design: HeatingDesign | None = Field(default=None, exclude_if=lambda value: value is None)
    dhw_design: WaterDesign | None = Field(default=None, exclude_if=lambda value: value is None)
    humidity_design: LocalHumidityDesign | None = Field(default=None, exclude_if=lambda value: value is None)


class FutureFitout(Model):
    method: Literal['CZ264-4-9-f-post-completion-fitout']
    use_basis: Basis
    intended_profile_id: str = Field(min_length=1, max_length=100)
    services: dict[Service, ServiceStatus] = Field(min_length=1, max_length=6)

    @model_validator(mode='after')
    def equipment_scope(self):
        for service, value in self.services.items():
            if value.separate_ahu_terminal_basis is not None and (
                    service not in {'heating', 'cooling'} or value.status not in REFERENCE_STATES):
                raise ValueError('Oddělení od aktivní VZT patří jen budoucímu koncovému vytápění nebo chlazení.')
            if value.shared_ahu_heating_basis is not None and (service != 'heating'
                    or value.status not in REFERENCE_STATES or value.separate_ahu_terminal_basis is not None):
                raise ValueError('Společný zdroj VZT patří jen budoucímu koncovému vytápění a vylučuje vlastní zdroj.')
            source_ids = value.shared_ahu_heating_source_ids
            if source_ids is not None and (value.shared_ahu_heating_basis is None or len(set(source_ids)) != len(source_ids)):
                raise ValueError('Seznam společných zdrojů tepla vyžaduje doložené zapojení VZT a jedinečné identifikátory.')
            if value.local_supplemental_heating and (service != 'heating' or value.shared_ahu_heating_basis is None):
                raise ValueError('Lokální doplňkové zdroje patří k obytnému koncovému vytápění se společným centrálním zdrojem VZT.')
            if value.shared_ahu_cooling is not None and (service != 'cooling'
                    or value.status not in REFERENCE_STATES or value.separate_ahu_terminal_basis is not None):
                raise ValueError('Společný zdroj chladu patří jen budoucímu koncovému chlazení a vylučuje vlastní zdroj.')
            if value.status == 'distribution_only' and service not in {'heating', 'cooling', 'dhw'}:
                raise ValueError('Samotné rozvody teplonosné látky se deklarují u vytápění, chlazení nebo teplé vody.')
            reference_fan = service == 'ventilation' and value.status in REFERENCE_STATES
            if reference_fan != (value.fan_design is not None):
                raise ValueError('Referenční VZT vyžaduje doložený návrhový průtok a počet ventilátorů; ostatní služby tento údaj nepoužívají.')
            reference_cooling = service == 'cooling' and value.status in REFERENCE_STATES
            if reference_cooling != (value.cooling_distribution_boundary is not None):
                raise ValueError('Referenční chlazení vyžaduje doložené vymezení rozvodu vůči systémové hranici.')
            for key in ('heating','dhw','humidity'):
                needs_design=service==key and value.status in REFERENCE_STATES
                if needs_design != (getattr(value,key+'_design') is not None):
                    raise ValueError(f'Referenční soustava {key} vyžaduje vlastní doložené okrajové podmínky a energonositel.')
        return self

    def reference_for(self, service):
        value = self.services.get(service)
        return value if value is not None and value.status in REFERENCE_STATES else None


def raw_reference(use, service):
    fitout = use.get('future_fitout')
    services = fitout.get('services') if isinstance(fitout, dict) else None
    value = services.get(service) if isinstance(services, dict) else None
    return value if isinstance(value, dict) and value.get('status') in REFERENCE_STATES else None


def detailed_terminal_connections(ahu):
    """Group design terminals by room, excluding incidental network leaks."""
    from .penb_detailed_ahu_models import AnnualDetailedAHU

    if not isinstance(ahu, AnnualDetailedAHU):
        return None
    connections = {}
    for device in ahu.devices:
        for terminal in device.network.terminals:
            supply = any(terminal.requested_supply_flow_m3_h)
            if supply or any(terminal.requested_extract_M5_signed_m3_h):
                connections.setdefault(terminal.served_thermal_zone_id, []).append((device, terminal, supply))
    return connections


def active_terminal_assignments(zones, ahu, role):
    """Identify declared residual room terminals before any AHU or zone solve."""
    assignments = {}
    shared_zones = {zone_id for zone_id, use in zones.items()
        if (future := raw_reference(use, 'heating')) and future.get('shared_ahu_heating_basis') is not None}
    shared_cooling = {zone_id: design for zone_id, use in zones.items()
        if (future := raw_reference(use, 'cooling')) and (design := future.get('shared_ahu_cooling'))
        and role in design['source_ids']}
    shared_humidity = {}
    for zone_id, use in zones.items():
        if future := raw_reference(use, 'humidity'):
            design = future['humidity_design']
            if room_first := design.get('room_first_priority'):
                priority = 'hourly_source_declared_order' if 'local_priority_schedule' in room_first else 'room_then_active_ahu'
                shared_humidity[zone_id] = (priority, room_first['source_basis'])
            elif basis := design.get('active_ahu_priority_basis'):
                shared_humidity[zone_id] = ('active_ahu_then_room', basis)
    if ahu is None:
        if shared_zones:
            raise ValueError('Společný zdroj vytápění vyžaduje doložený aktivní ohřívač VZT příslušné role.')
        if shared_cooling:
            raise ValueError('Společný zdroj chladu vyžaduje doložený aktivní chladič VZT příslušné role.')
        if shared_humidity:
            raise ValueError(f'{role}: zbytková úprava vlhkosti vyžaduje vlastní návrh aktivní VZT.')
        return assignments
    from .penb_active_central_ahu import inventory as central_inventory

    connections = detailed_terminal_connections(ahu)
    simple = connections is None
    groups = central_inventory(ahu) if simple else {}
    supply_zones = {zone.zone_id: zone for zone in ahu.zones}
    served_zone_ids = supply_zones.keys() if simple else connections.keys()
    for zone_id in served_zone_ids:
        zone_use = zones.get(zone_id, {})
        supply_connections = [] if simple else [item for item in connections[zone_id] if item[2]]
        for service in ('ventilation', 'cooling', 'heating', 'humidity'):
            future = raw_reference(zone_use, service)
            if future is None:
                continue
            if not simple and service != 'ventilation' and not supply_connections:
                continue
            if service == 'humidity' and zone_id not in shared_humidity:
                raise ValueError(f'{zone_id}: souběh úpravy vlhkosti vyžaduje doložené pořadí místního zařízení a VZT.')
            shared_basis = future.get('shared_ahu_heating_basis') if service == 'heating' else None
            cold = shared_cooling.get(zone_id) if service == 'cooling' else None
            cold_design = future.get('shared_ahu_cooling') if service == 'cooling' else None
            basis = (shared_humidity[zone_id][1] if service == 'humidity' else
                shared_basis or (cold_design or {}).get('source_basis') or future.get('separate_ahu_terminal_basis'))
            if service == 'ventilation' or basis is None:
                raise ValueError(
                    f'{zone_id}: budoucí služba {service} a aktivní VZT ve stejné zóně '
                    'vyžadují doložené rozdělení průtoku nebo tepelné potřeby.')
            assignment = dict(terminal_scope='residual_room_load',
                source_boundary='building_heating_plant' if shared_basis else 'independent_generator', source_basis=basis)
            if shared_basis and role == 'actual' and (source_ids := future.get('shared_ahu_heating_source_ids')):
                assignment['heating_source_ids'] = source_ids
            if shared_basis and role == 'actual' and (local := future.get('local_supplemental_heating')):
                assignment['local_supplemental_heating'] = local
            if cold is not None:
                assignment.update(source_boundary='shared_hydronic_cooling_plant',
                    cooling_source_id=cold['source_ids'][role], generator_supply_c=cold['generator_supply_c'],
                    network_boundary=cold['network_boundary'])
                if role == 'actual' and (plant := cold.get('actual_generation')) is not None:
                    assignment['generation_dispatch'] = dict(method=plant['method'], source_basis=plant['source_basis'],
                        source_ids=[source['source_id'] for source in plant['sources_in_priority_order']])
                if role == 'actual' and (store := cold.get('actual_storage')) is not None:
                    from .penb_local_cold_main import digest
                    assignment['storage_dispatch'] = dict(method=store['method'], source_basis=store['source_basis'],
                        compressor_id=store.get('compressor_id'), storage_id=store['product']['id'], storage_design_sha256=digest(store),
                        **(dict(mixed_service_basis=store['mixed_service_basis']) if 'mixed_service_basis' in store else {}))
            if service == 'humidity':
                priority = shared_humidity[zone_id][0]
                scope = {'room_then_active_ahu': 'limited_local_moisture_before_active_supply',
                    'active_ahu_then_room': 'residual_room_moisture_after_attained_supply',
                    'hourly_source_declared_order': 'limited_local_moisture_in_source_declared_hourly_order'}
                assignment.update(terminal_scope=scope[priority],
                    source_boundary='independent_local_humidity_device', control_priority=priority,
                    directions=[direction for direction in ('humidification','dehumidification')
                        if future['humidity_design'].get(direction+'_carrier') is not None])
                if priority != 'active_ahu_then_room':
                    assignment['local_capacity'] = future['humidity_design']['room_first_priority']
            if not simple:
                if shared_basis and not any(device.heating_coil is not None for device, _, _ in supply_connections):
                    raise ValueError(f'{zone_id}: společný zdroj vytápění vyžaduje ohřívač přívodu VZT.')
                if cold and not any(device.physical_device_id == assignment['cooling_source_id']
                        and device.cooling_coil is not None for device, _, _ in supply_connections):
                    raise ValueError(f'{zone_id}: společný zdroj chladu vyžaduje identifikovaný chladič přívodu VZT.')
                assignment.update(ahu_scope='detailed_network_supply_air', detailed_supply_connections=[dict(
                    physical_device_id=device.physical_device_id, physical_network_id=device.network.physical_network_id,
                    physical_terminal_id=terminal.physical_terminal_id, equipment_owner_zone_id=device.equipment_owner_room_id,
                    terminal_source_basis=terminal.source_basis.model_dump(mode='json'),
                    ahu_control_basis=(device.supply_temperature_control.source_basis
                        if device.supply_temperature_control is not None else device.temperature_control_basis).model_dump(mode='json'))
                    for device, terminal, _ in supply_connections])
                assignments.setdefault(zone_id, {})[service] = assignment
                continue
            group = groups.get(zone_id)
            control_zone = supply_zones[zone_id]
            shared_supply = {}
            if group is not None:
                control_zone = supply_zones.get(group.equipment_owner_room_id)
                if control_zone is None:
                    raise ValueError(f'{zone_id}: chybí zóna odpovědná za regulaci společného přívodu VZT.')
                shared_supply = dict(physical_device_id=group.physical_device_id,
                    equipment_owner_zone_id=control_zone.zone_id, central_supply_basis=group.source_basis.model_dump(mode='json'))
            if shared_basis and control_zone.heating_coil is None:
                raise ValueError(f'{zone_id}: společný zdroj vytápění vyžaduje ohřívač přívodu VZT.')
            if cold and (control_zone.cooling_coil is None or assignment['cooling_source_id'] !=
                    shared_supply.get('physical_device_id', control_zone.zone_id)):
                raise ValueError(f'{zone_id}: společný zdroj chladu vyžaduje identifikovaný chladič přívodu VZT.')
            assignments.setdefault(zone_id, {})[service] = dict(assignment,
                ahu_scope='shared_central_supply_air' if group is not None else 'independently_controlled_supply_air',
                ahu_control_basis=control_zone.control_basis.model_dump(mode='json'), **shared_supply)
    if any('heating' not in assignments.get(zone_id, {}) for zone_id in shared_zones):
        raise ValueError('Společný zdroj vytápění vyžaduje doložený přívod VZT do všech deklarovaných zón.')
    if any('cooling' not in assignments.get(zone_id, {}) for zone_id in shared_cooling):
        raise ValueError('Společný zdroj chladu vyžaduje doložený přívod VZT do všech deklarovaných zón.')
    if any('humidity' not in assignments.get(zone_id,{}) for zone_id in shared_humidity):
        raise ValueError('Zbytková úprava vlhkosti vyžaduje doložený skutečný přívod aktivní VZT do příslušné zóny.')
    temperatures, generation_by_group, source_owner = {}, {}, {}
    for design in shared_cooling.values():
        source_id = design['source_ids'][role]
        temperature = design['generator_supply_c']
        if temperatures.setdefault(source_id, temperature) != temperature:
            raise ValueError(f'{source_id}: společný zdroj chladu vyžaduje shodnou výstupní teplotu všech větví.')
        if role == 'actual':
            generation = design.get('actual_generation')
            if generation_by_group.setdefault(source_id, generation) != generation:
                raise ValueError(f'{source_id}: větve musejí doložit stejné zapojení chladicích zdrojů.')
            ids = [entry['source_id'] for entry in generation['sources_in_priority_order']] if generation else [source_id]
            for ident in ids:
                if source_owner.setdefault(ident, source_id) != source_id:
                    raise ValueError(f'{ident}: chladicí zdroj má dvě nezávislá přiřazení výkonu.')
    return assignments


def bind_evidence(document, zone_id, fitout, *, profile_id, alternative_profile):
    if alternative_profile or profile_id.startswith('DECLARED:') or fitout.intended_profile_id != profile_id:
        raise ValueError(f'{zone_id}: pozdější volba soustav vyžaduje pojmenovaný profil ČSN pro doložené předpokládané využití zóny.')
    from .penb_measures_proposals import _original_sources
    bases = [fitout.use_basis, *(item.source_basis for item in fitout.services.values()),
             *(item.fan_design.source_basis for item in fitout.services.values() if item.fan_design is not None),
             *(item.separate_ahu_terminal_basis for item in fitout.services.values()
               if item.separate_ahu_terminal_basis is not None),
             *(item.shared_ahu_heating_basis for item in fitout.services.values()
               if item.shared_ahu_heating_basis is not None),
             *(item.shared_ahu_cooling.source_basis for item in fitout.services.values()
               if item.shared_ahu_cooling is not None)]
    bases.extend(design.auxiliary.source_basis for item in fitout.services.values()
        for design in (item.heating_design,item.dhw_design) if design is not None)
    bases.extend(basis for item in fitout.services.values() for source in item.local_supplemental_heating
        for basis in (source.source_basis, (source.water_exchanger or source.auxiliary).source_basis))
    for item in fitout.services.values():
        for source in item.local_supplemental_heating:
            if source.water_exchanger is not None and source.water_exchanger.buffer is not None:
                bases.extend(source.water_exchanger.buffer.source_bases())
    bases.extend(design.nameplate.source_basis for item in fitout.services.values()
        if (design := item.shared_ahu_cooling) is not None and design.nameplate is not None)
    for item in fitout.services.values():
        design = item.shared_ahu_cooling
        if design is not None and design.actual_storage is not None:
            bases.extend(design.actual_storage.source_bases())
        if design is None or design.actual_generation is None:
            continue
        bases.append(design.actual_generation.source_basis)
        for source in design.actual_generation.sources_in_priority_order:
            bases.extend((source.product.source_basis, source.product.performance_basis, source.product.validity_basis,
                source.product.capacity_correction_basis, source.external_controls.source_basis, source.external_controls.ownership_basis))
            if source.nameplate is not None:
                bases.append(source.nameplate.source_basis)
    bases.extend(item.dhw_design.shared_storage.source_basis for item in fitout.services.values()
        if item.dhw_design is not None and item.dhw_design.shared_storage is not None)
    bases.extend(item.humidity_design.source_basis for item in fitout.services.values() if item.humidity_design is not None)
    bases.extend(item.humidity_design.active_ahu_priority_basis for item in fitout.services.values()
        if item.humidity_design is not None and item.humidity_design.active_ahu_priority_basis is not None)
    bases.extend(item.humidity_design.room_first_priority.source_basis for item in fitout.services.values()
        if item.humidity_design is not None and item.humidity_design.room_first_priority is not None)
    bases.extend(item.humidity_design.room_effects_basis for item in fitout.services.values()
        if item.humidity_design is not None and item.humidity_design.room_effects_basis is not None)
    bases.extend(passive.source_basis for item in fitout.services.values() if item.humidity_design is not None
        for passive in (item.humidity_design.adjacent_passive_zones or {}).values())
    for item in fitout.services.values():
        if (design:=item.humidity_design) is not None:
            bases.extend(profile.source_basis for room in [design,*((design.adjacent_passive_zones or {}).values())]
                for profile in (room.ventilation_moisture or {}).values())
    originals = []
    for sha in sorted({basis.sha256 for basis in bases}):
        try:
            originals.extend(_original_sources(document, sha))
        except ValueError as error:
            raise ValueError(f'{zone_id}: doložte původní podklad budoucího využití a rozsahu soustav.') from error
    return dict(fitout.model_dump(mode='json'), legal_source=LAW, original_assets=originals)


def bind(document, zone_id, use, profile, *, conditioned):
    fitout = use.future_fitout
    if fitout is None:
        return None
    evidence = bind_evidence(document, zone_id, fitout, profile_id=use.profile_id,
        alternative_profile=use.declared_profile is not None or use.unoperated_existing_use is not None)
    humidity=fitout.reference_for('humidity')
    if humidity:
        from . import penb_fitout_humidity
        # The completed native topology selects the water solver after all zones are compiled.
        penb_fitout_humidity.profile_operands(zone_id,use,profile,conditioned=conditioned,with_active_graph=True)
    if fitout.reference_for('heating') and (not conditioned or not use.heating_enabled
            or not any(hour['heating_c'] is not None for hour in profile['hours'])):
        raise ValueError(f'{zone_id}: budoucí vytápění vyžaduje upravovanou zónu s vytápěním v normovém profilu.')
    if fitout.reference_for('dhw') and not any(hour['dhw_l_h_unit'] for hour in profile['hours']):
        raise ValueError(f'{zone_id}: budoucí příprava TV vyžaduje odběr vody v přiřazeném normovém profilu.')
    if fitout.reference_for('cooling') and (use.residential or not conditioned or not use.cooling_enabled
            or not any(hour['cooling_c'] is not None for hour in profile['hours'])):
        raise ValueError(f'{zone_id}: referenční chlazení vyžaduje neobytnou zónu s chlazením v přiřazeném normovém profilu.')
    if fitout.reference_for('ventilation') and (not use.mechanical_ventilation or use.ventilation_supply_profile is not None
            or use.passive_balanced_heat_recovery is not None or use.higher_mechanical_airflow is not None):
        raise ValueError(f'{zone_id}: referenční VZT vyžaduje vlastní nucený průtok bez souběžně zadané skutečné soustavy.')
    return evidence


def reference_service(use, service):
    fitout = getattr(use, 'future_fitout', None)
    return fitout.reference_for(service) if fitout is not None else None


def cooling_parameters(boundary):
    eer, distribution, emission = COOLING_REFERENCE
    return eer, 1. if boundary=='outside' else distribution, emission


def replace_cooling_delivery(delivery, useful, zone_ids, configuration):
    for index, zone_id in enumerate(zone_ids):
        future = reference_service(configuration.zones.get(zone_id), 'cooling')
        if future is not None:
            eer, distribution, emission = cooling_parameters(future.cooling_distribution_boundary)
            delivery[index] = useful[index]/(eer*distribution*emission)
    return delivery


def reject_duplicate_cooling(configuration, zone_ids=None):
    zones = configuration.zones
    if any(reference_service(zones.get(zone_id),'cooling') for zone_id in (zones if zone_ids is None else zone_ids)):
        raise ValueError('Již doložený chladicí zdroj nesmí znovu obsluhovat zónu s referenční budoucí soustavou.')


def fan_basis(configuration, zone_id, *, reference, purpose):
    if reference:
        from .penb_reference_ventilation import fan_design_for
        return fan_design_for(configuration, purpose=purpose, zone_id=zone_id)
    future = reference_service(configuration.zones.get(zone_id), 'ventilation')
    return future.fan_design if future is not None else None
