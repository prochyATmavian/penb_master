"""Explicit inputs for a reproducible, unsigned WORKING Czech assessment."""
import math
from typing import Annotated, Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_limits import MAX_THERMAL_ZONES
from . import penb_constructions,epb_ground,penb_boiler,penb_ground_allocation,penb_distribution,penb_capacity,penb_ground_basement,penb_heat_pump,penb_ground_hourly
from .penb_normative import Basis
from .penb_temperature_control import TemperatureControl
from .penb_airflow import DirectedNetwork
from .penb_dhw_distribution import Distribution as DhwDistribution
from .penb_stratified_dhw import CombinedStoreInput, StoreInput as StratifiedDhwStore
from . import penb_glazing_inclination
from .penb_auxiliary import Auxiliary
from .penb_pressure_airflow import ThermalEnvelope
from .penb_lighting import ProjectLighting, ReferenceOnlyParameters
from .penb_lighting_basis import ReferenceLightingBasis, require_new_building_route
from .penb_future_fitout import FutureFitout, ResidentialHeatCoverage
from .penb_lighting_regions import Region as LightingRegion
from .penb_declared_profiles import Profile as DeclaredProfile, UnoperatedExistingUse
from .penb_heat_pump_seasonal import SeasonalHeatPump
from .penb_air_properties import SiteAirProperties
from .penb_seasonal_gas import SeasonalGasHeatingEvidence, ReferenceHeatingEvidence
from .penb_reference_ventilation import CurrentHeatingReferenceConvention
from .penb_shared_constant_gas_proof import SharedConstantGasEvidence
from .penb_seasonal_heat_pump_acceptance import SeasonalHeatPumpEvidence
from .penb_pv15316 import HourlyProductionSpec, ArrayHourlyProductionSpec
from .penb_pv_accounting import AccountingEvidence
from .penb_pv_export import GridExportEvidence
from .penb_battery_book import BatterySubsystemSpec
from .penb_thermal_store_project import PreheaterSpec
from .penb_renewable_project import ProjectHub
from .penb_solar_acceptance import SolarEvidence
from .penb_emission_main import HeatingEmission
from .penb_emission_czech import FloorEmissionEvidence
from .penb_reference_mass_inventory import ZoneInventory as InternalMassInventory
from .penb_ground_property_package import Package as SourceGroundPackage
from .penb_thermal_bridge_inventory import Inventory as ThermalBridgeInventory
from .penb_bridge_coupling import ProjectInventory as CoupledBridgeInventory
from .penb_window_shutters import ShutterControl
from .penb_legal_scope import Request as LegalScope
from .penb_product_application import Application as ProductApplication,check_product_value
from .penb_projected_skylight import ProjectedSkylight
from .penb_curtain_wall import CurtainWall
from .penb_energy_carriers import InputCarrier,COMBUSTIBLE,DELIVERED_HEAT,ADDITIONAL


class GlazingOptics(Model):
    source_basis: Basis
    glass_solar_transmittance: float = Field(ge=0,le=1)
    glazing_fraction: float = Field(gt=0,le=1)
    glass_g_basis: Literal['already_angle_corrected','normal_incidence'] = 'already_angle_corrected'
    incidence_correction_factor: float | None = Field(default=None,gt=0,le=1)
    incidence_correction_basis: Basis | None = None

    @model_validator(mode='after')
    def correction_is_explicit(self):
        if self.glass_g_basis=='normal_incidence':
            if self.incidence_correction_factor is None or self.incidence_correction_basis is None:
                raise ValueError('g pro kolmý dopad vyžaduje výslovný doložený činitelFw podleE.2.2; nelze jej zaměnit za již korigované g.')
        elif self.incidence_correction_factor is not None or self.incidence_correction_basis is not None:
            raise ValueError('Již korigované g nesmí dostat druhou korekci dopadu.')
        return self


class SkyView(Model):
    """A declared exposure parameter, distinct from short-wave solar shading.

    Use separate assigned construction IDs when otherwise identical elements
    have different exposure. Zero is a real declared value, never 'missing'.
    """
    factor: float = Field(ge=0,le=1)
    source_basis: Basis


class ReferenceGlazingOptics(Model):
    """Declared interpretation of reference g_R, not the actual glass type.

    Actual glass fraction and fixed surroundings remain geometrical inputs;
    actual incidence correction must not silently become a reference rule.
    """
    source_basis: Basis
    solar_factor_basis: Literal['normal_incidence','already_angle_corrected']
    incidence_correction_factor: float = Field(gt=0,le=1)

    @model_validator(mode='after')
    def once_only(self):
        if self.solar_factor_basis=='already_angle_corrected' and self.incidence_correction_factor!=1:
            raise ValueError('Již korigovaný referenční solární faktor nesmí dostat další korekci dopadu.')
        return self


class Construction(Model):
    kind: Literal['wall','roof','floor','window','door','internal','attic-ceiling'] | None = None
    effective_solar_transmittance: float | None = Field(default=None,ge=0,le=1)
    glazing_optics: GlazingOptics | None = None
    u_w_m2k: float | None = Field(default=None,gt=0,le=10)
    assembly: penb_constructions.Assembly | None = None
    glazing_u_input: penb_glazing_inclination.WindowU | None = None
    capacity_j_m2k: float | None = Field(default=None,ge=0,le=1e7)
    capacity_input: penb_capacity.Capacity | None = None
    mass_class: Literal['I','E','IE','D','M'] = 'D'
    absorptance: float = Field(default=.6,ge=0,le=1)
    sky_view_input: SkyView | None = None
    thermal_shutter: ShutterControl | None = Field(default=None,exclude_if=lambda value:value is None)
    opening_product_application: ProductApplication | None = Field(default=None,exclude_if=lambda value:value is None)
    @model_validator(mode='after')
    def transmittance(self):
        if self.thermal_shutter is not None and self.kind!='window':
            raise ValueError('Hodinová okenice vyžaduje výslovný druh konstrukce window.')
        if self.glazing_optics is not None:
            effective=self.glazing_optics.glass_solar_transmittance*self.glazing_optics.glazing_fraction*(self.glazing_optics.incidence_correction_factor or 1.)
            if self.effective_solar_transmittance is not None and abs(self.effective_solar_transmittance-effective)>1e-10:
                raise ValueError('Propustnost celé výplně nesouhlasí s g zasklení a podílem prosklení; rám se nesmí započítat podruhé.')
            self.effective_solar_transmittance=effective
        if self.glazing_u_input is not None:
            if self.assembly is not None or self.kind not in [None,'window']:
                raise ValueError('Korekce U proskleného okna se nekombinuje s neprůsvitnou skladbou nebo jiným druhem prvku.')
            u=penb_glazing_inclination.calculate(self.glazing_u_input)['installed_u_w_m2k']
            if not 0<u<=10:raise ValueError('Výsledné U okna je mimo podporovaný rozsah.')
            if self.u_w_m2k is not None and abs(self.u_w_m2k-u)>1e-9:
                raise ValueError('Vnější U okna musí být hodnotou pro skutečný sklon; svislé U patří do glazing_u_input a korekce se nesmí započítat dvakrát.')
            self.u_w_m2k=u
        if self.capacity_input is not None:
            calculated_capacity=penb_capacity.calculate(self.capacity_input)
            if self.capacity_j_m2k is not None and not abs(self.capacity_j_m2k-calculated_capacity['capacity_j_m2k'])<=1e-8:
                raise ValueError('Zadaná kapacita odporuje doloženému výpočtu nebo třídě; rozpor se nesmí přepsat.')
            if 'mass_class' in self.model_fields_set and self.mass_class!=self.capacity_input.mass_class:
                raise ValueError('Třída rozložení hmoty odporuje doloženému kapacitnímu vstupu.')
            self.capacity_j_m2k=calculated_capacity['capacity_j_m2k']
            self.mass_class=self.capacity_input.mass_class
        if self.capacity_j_m2k is None:
            raise ValueError('Konstrukce vyžaduje doloženou kapacitu nebo explicitní výběr kapacitní metody.')
        if self.assembly is not None:
            calculated=penb_constructions.calculate(self.assembly)
            if not calculated['czech_requirement_method_applicable']:
                raise ValueError('České průkazné hodnocení nepřijme přibližnou skladbu s poměrem mezí nad 1,25 podle NP5; použijte podrobný výpočet.')
            u=calculated['corrected_u_w_m2k']
            if u is None:raise ValueError('Skladbu nelze použít do výpočtu budovy bez výslovného posouzení všech korekcí.')
            if not 0<u<=10:raise ValueError('Výsledné U skladby je mimo podporovaný rozsah budovy.')
            if self.u_w_m2k is not None and abs(self.u_w_m2k-u)>1e-9:
                raise ValueError('Zadané U neodpovídá přiložené skladbě; rozporné hodnoty se nepřepisují potichu.')
            self.u_w_m2k=u
        if self.u_w_m2k is None:raise ValueError('Konstrukce vyžaduje doložené U nebo výslovně popsanou skladbu.')
        if self.opening_product_application is not None:
            if self.kind not in ['window','door']:
                raise ValueError('Výrobkový podklad pro rozměr otvoru patří pouze celému oknu nebo dveřím.')
            check_product_value(self.opening_product_application,self)
        return self


class Generator(Model):
    kind: Literal['none','boiler','resistance','heat_pump','district'] = 'boiler'
    carrier: InputCarrier = 'gas'
    performance: float = Field(default=.9,gt=0,le=15)
    seasonal_heat_pump: SeasonalHeatPump | None = None
    seasonal_gas_heating: SeasonalGasHeatingEvidence | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Opt-in source-bound seasonal natural-gas heating facts; omission preserves existing inputs and does not assert method acceptance.')
    distribution_efficiency: float = Field(default=.9,gt=0,le=1)
    emission_efficiency: float = Field(default=.88,gt=0,le=1)
    auxiliary_active_w: float = Field(default=30,ge=0,le=1e5)
    auxiliary_input: Auxiliary | None = None
    fuel_energy_basis: Literal['net_calorific_value','gross_calorific_value'] = 'net_calorific_value'
    fuel_hhv_lhv_ratio: float | None = Field(default=None,ge=1,le=1.5)
    recoverable_distribution_fraction: float = Field(default=0,ge=0,le=1)
    @model_validator(mode='after')
    def physical(self):
        if self.carrier in ADDITIONAL and self.kind!=('boiler'if self.carrier in COMBUSTIBLE else'district'):
            raise ValueError('Nový palivový nebo tepelný energonositel vyžaduje odpovídající spalovací zdroj nebo předání tepla.')
        if self.seasonal_heat_pump is not None and (self.kind!='heat_pump' or self.carrier!='electricity' or self.performance!=1):
            raise ValueError('Doložený sezonní profil nahrazuje souhrnný COP elektrického TČ; performance musí být1.')
        if self.kind=='boiler':
            from .penb_fuel_basis import to_net
            to_net([0],self.fuel_energy_basis,self.fuel_hhv_lhv_ratio)
            if self.fuel_energy_basis=='gross_calorific_value' and self.performance>1:
                raise ValueError('Účinnost na spalné teplo nesmí překročit 1.')
        elif self.fuel_energy_basis!='net_calorific_value' or self.fuel_hhv_lhv_ratio is not None:
            raise ValueError('Převod palivové výhřevnosti přísluší spalovacímu zdroji.')
        if self.auxiliary_input is not None and self.auxiliary_active_w!=0:
            raise ValueError('Výslovná pomocná zařízení nahrazují souhrnný příkon; auxiliary_active_w musí být nula.')
        if self.kind=='heat_pump' and (self.carrier!='electricity' or self.performance<1):raise ValueError('Tepelné čerpadlo vyžaduje elektřinu a COP nejméně 1.')
        if self.seasonal_gas_heating is not None:
            from .penb_seasonal_gas import validate_generator
            validate_generator(self)
        if self.kind in ['boiler','resistance','district'] and self.performance>1.2:raise ValueError('Tento faktor není účinnost běžného zdroje.')
        if self.kind=='resistance' and (self.carrier!='electricity' or self.performance>1):raise ValueError('Odporový zdroj vyžaduje elektřinu a účinnost nejvýše 1.')
        return self


class IndependentDhwScope(Model):
    source_basis: Basis
    zone_ids: list[str] = Field(min_length=1,max_length=100)

    @model_validator(mode='after')
    def unique_zones(self):
        if len(set(self.zone_ids))!=len(self.zone_ids) or any(not zid.strip() for zid in self.zone_ids):
            raise ValueError('Samostatná soustava TV vyžaduje neprázdné a jedinečné identifikátory zón.')
        return self


class AggregateDhwRecovery(Model):
    source_basis: Basis
    storage_zone_id: str | None = Field(default=None,min_length=1)
    storage_recoverable_fraction: float = Field(default=0.,ge=0.,le=1.)
    pipe_recoverable_fractions_by_zone: dict[str,Annotated[float,Field(gt=0.,le=1.)]] = Field(default_factory=dict)

    @model_validator(mode='after')
    def physical(self):
        if bool(self.storage_zone_id) != bool(self.storage_recoverable_fraction):
            raise ValueError('Vratná stálá ztráta zásobníku TV vyžaduje podíl i zónu jeho umístění.')
        if math.fsum(self.pipe_recoverable_fractions_by_zone.values())>1.+1e-12:
            raise ValueError('Podíly vratné ztráty potrubí TV v zónách nesmějí dohromady překročit 100 %.')
        return self


class SharedDhwSolarStore(Model):
    physical_store_id: str = Field(min_length=1,max_length=100)
    volume_l: float = Field(gt=0.,le=1e5)


class SharedDetailedDhwScope(Model):
    source_basis: Basis
    existing_zone_ids: list[str] = Field(min_length=1,max_length=100)
    future_zone_ids: list[str] = Field(min_length=1,max_length=100)
    reference_circulation_auxiliary: Auxiliary | None = None
    aggregate_recovery: AggregateDhwRecovery | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Umístění vratných ztrát souhrnného zásobníku a potrubí v rolích s vyhláškovými nebo souhrnnými ztrátami. Podrobná skutečná soustava používá vlastní tepelné toky.')
    solar_store: SharedDhwSolarStore | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Vazba na jediný fyzický solární zásobník. Identita a objem se ověří proti doloženému solárnímu zapojení.')

    @model_validator(mode='after')
    def unique_zones(self):
        zones = [*self.existing_zone_ids,*self.future_zone_ids]
        if len(set(zones))!=len(zones) or any(not zid.strip() for zid in zones):
            raise ValueError('Společná podrobná TV vyžaduje oddělené a jedinečné identifikátory stávajících a budoucích zón.')
        if self.reference_circulation_auxiliary is not None:
            if self.reference_circulation_auxiliary.pump_power_basis != 'unregulated_rated':
                raise ValueError('Referenční čerpadlo společné TV vyžaduje doložený jmenovitý příkon před regulací.')
            if not self.reference_circulation_auxiliary.pump_rated_power_w:
                raise ValueError('Doložené referenční čerpadlo musí mít kladný jmenovitý příkon.')
        return self


class HotWater(Model):
    local_loss_zone_id: str | None = Field(default=None,min_length=1,exclude_if=lambda v:v is None)
    enabled: bool = True
    generator: Generator = Field(default_factory=lambda:Generator(distribution_efficiency=1,emission_efficiency=1,auxiliary_active_w=5))
    hot_c: float = Field(default=60,ge=10,le=90)
    cold_c: float = Field(default=10,ge=0,le=30)
    storage_l: float = Field(default=200,ge=0,le=1e5)
    storage_loss_wh_l_day: float = Field(default=7,ge=0,le=50)
    pipe_length_m: float = Field(default=10,ge=0,le=1e4)
    pipe_loss_wh_m_day: float = Field(default=100,ge=0,le=2000)
    pipe_loss_operation: Literal['continuous','draw_hours'] = 'continuous'
    pipe_loss_basis: Basis | None = None
    recoverable_loss_fraction: float = Field(default=0,ge=0,le=1)
    independent_scope: IndependentDhwScope | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Doložené zóny skutečné podrobné přípravy TV oddělené od budoucích soustav, včetně hranice délky pro referenci.')
    shared_detailed_scope: SharedDetailedDhwScope | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Budoucí odběry připojené ke stejné, projektem technicky definované soustavě TV. Délka uvnitř hranice pro obě reference je pipe_length_m.')
    @model_validator(mode='after')
    def temperatures(self):
        if self.independent_scope is not None and self.shared_detailed_scope is not None:
            raise ValueError('Podrobná příprava TV má jeden doklad o hranici odběrů.')
        if self.shared_detailed_scope is not None and self.recoverable_loss_fraction:
            raise ValueError('Společná podrobná TV potřebuje samostatné fyzické příjemce ztrát místo souhrnného podílu podle odběrů.')
        if self.generator.seasonal_gas_heating is not None:
            raise ValueError('Zdrojové podmínky pouze pro vytápění nelze přiřadit zdroji TV.')
        if self.generator.seasonal_heat_pump is not None and self.generator.seasonal_heat_pump.dhw is None:
            raise ValueError('Zdroj TV potřebuje vlastní doložený sezonní faktor TV; faktor vytápění se nesmí převzít.')
        if self.pipe_loss_operation=='draw_hours' and self.pipe_loss_basis is None:
            raise ValueError('Ztráty rozvodů pouze při odběru TV vyžadují doložený provozní režim.')
        if self.hot_c<=self.cold_c:raise ValueError('Teplá voda musí být teplejší než studená.')
        if self.enabled and self.generator.kind=='none':raise ValueError('Zapnutá příprava TV vyžaduje zdroj.')
        if self.generator.emission_efficiency!=1 or self.generator.distribution_efficiency!=1:raise ValueError('Ztráty TV se zadávají zásobníkem a rozvody, nikoli druhým souhrnným koeficientem.')
        return self


class HeatingSource(Model):
    """Available output at the actual conditions; no nameplate substitution."""
    id: str = Field(min_length=1,max_length=100)
    source_basis: 'Basis'
    dedicated_to_heating: Literal[True]
    kind: Literal['boiler','resistance','heat_pump','district']
    carrier: InputCarrier
    performance: float | None = Field(default=None,gt=0,le=15)
    performance_basis: Literal['cop','seasonal_operating_factor','gross_calorific_value','net_calorific_value','delivered_heat_ratio']
    fuel_hhv_lhv_ratio: float | None = Field(default=None,ge=1,le=1.5)
    available_power_kw: float | list[float]
    auxiliary_active_w: float = Field(ge=0,le=1e5)
    auxiliary_operation: Literal['continuous_modulation_when_supplying','boiler_test_point_interpolation','heat_pump_continuous_included_auxiliary']
    boiler_profile: penb_boiler.Profile | None = None
    heat_pump_profile: penb_heat_pump.Profile | None = None
    seasonal_heat_pump: SeasonalHeatPump | None = None

    @model_validator(mode='after')
    def valid_source(self):
        import math
        values=self.available_power_kw if isinstance(self.available_power_kw,list) else [self.available_power_kw]
        if isinstance(self.available_power_kw,list) and len(values)!=8760:raise ValueError('Dostupný výkon zdroje vyžaduje právě 8760 hodin.')
        if any(not math.isfinite(v) or not 0<=v<=1e6 for v in values):raise ValueError('Neplatný dostupný výkon zdroje.')
        if sum(v is not None for v in [self.boiler_profile,self.heat_pump_profile,self.seasonal_heat_pump])>1:
            raise ValueError('Jeden zdroj musí mít právě jednu výpočetní cestu, nikoli souběžné modely kotle nebo TČ.')
        if self.seasonal_heat_pump is not None:
            if self.kind!='heat_pump' or self.carrier!='electricity' or self.performance is not None or self.seasonal_heat_pump.heating is None:
                raise ValueError('Sezonní zdroj vytápění vyžaduje elektrické TČ s faktorem vytápění bez druhého souhrnnéhoCOP.')
            if self.auxiliary_operation!='continuous_modulation_when_supplying':
                raise ValueError('Vnější pomocná zařízení sezonního zdroje se zadávají odděleně od elektřiny obsažené v provozním faktoru.')
        elif self.boiler_profile is None and self.heat_pump_profile is None:
            if self.performance is None:raise ValueError('Zdroj bez podrobného modelu vyžaduje doloženou účinnost nebo COP.')
            if self.auxiliary_operation!='continuous_modulation_when_supplying':raise ValueError('Interpolace pomocné energie vyžaduje podrobný model kotle.')
            Generator(kind=self.kind,carrier=self.carrier,performance=self.performance)
        elif self.boiler_profile is not None:
            if self.kind!='boiler' or self.performance is not None:raise ValueError('Podrobný model kotle nahrazuje souhrnnou účinnost a přísluší jen kotli.')
            if self.auxiliary_active_w!=0 or self.auxiliary_operation!='boiler_test_point_interpolation':raise ValueError('Podrobný model kotle již obsahuje pomocnou elektřinu; souhrnný příkon by ji započetl dvakrát.')
            if any(npower>self.boiler_profile.equipment.nominal_output_kw*hours+1e-9 for npower,hours in zip(
                values if len(values)>1 else values*8760,self.boiler_profile.array('operating_hours'))):
                raise ValueError('Dostupný výkon překračuje jmenovitý výkon kotle a jeho hodinovou dobu provozu.')
        else:
            if self.kind!='heat_pump' or self.carrier!='electricity' or self.performance is not None:
                raise ValueError('Podrobná modulace TČ vyžaduje elektrické tepelné čerpadlo bez souhrnnéhoCOP.')
            if self.auxiliary_active_w!=0 or self.auxiliary_operation!='heat_pump_continuous_included_auxiliary':
                raise ValueError('Pomocná energie v podrobnémCOP se nesmí přičíst podruhé; společný pomocný příkon zdroje musí být0.')
            for i,v in enumerate(values if len(values)>1 else values*8760):
                point=self.heat_pump_profile.at(i)
                if v>(point.full_load_output_kw if point.powered else 0)+1e-9:
                    raise ValueError('Dostupný výkon odporuje doloženému provoznímu bodu nebo vypnutí TČ.')
        expected=['seasonal_operating_factor'] if self.seasonal_heat_pump is not None else ['cop'] if self.kind=='heat_pump' else ['gross_calorific_value','net_calorific_value'] if self.kind=='boiler' else ['delivered_heat_ratio']
        if self.performance_basis not in expected:raise ValueError('Účinnost musí mít doložený základ: '+str(expected))
        if self.kind=='boiler':
            from .penb_fuel_basis import to_net
            if self.boiler_profile is not None:
                if self.performance_basis!='gross_calorific_value':raise ValueError('Podrobný kotel má vlastní bilanci na spalné teplo.')
                ratio=self.boiler_profile.equipment.fuel_hhv_lhv_ratio
                if self.fuel_hhv_lhv_ratio is not None and self.fuel_hhv_lhv_ratio!=ratio:raise ValueError('Rozporné poměry HHV/LHV zdroje a podrobného kotle.')
            else:ratio=self.fuel_hhv_lhv_ratio
            to_net([0],self.performance_basis,ratio)
        elif self.fuel_hhv_lhv_ratio is not None:raise ValueError('Nespalovací zdroj nemá převod HHV/LHV.')
        if self.kind=='boiler' and self.carrier not in COMBUSTIBLE:
            raise ValueError('Spalovací zdroj vyžaduje palivo, nikoli elektřinu nebo dodané teplo.')
        if self.kind=='district' and self.carrier not in DELIVERED_HEAT:
            raise ValueError('Dodané teplo vyžaduje odpovídající energonositel tepelné sítě.')
        if self.kind!='heat_pump' and self.performance_basis!='net_calorific_value' and self.performance is not None and self.performance>1:
            raise ValueError('Účinnost na základě spalného tepla nebo poměru dodaného tepla nesmí převýšit 1; údaj podle výhřevnosti se musí nejprve doloženě převést.')
        return self


class HeatingSupply(Model):
    dispatch: Literal['priority','parallel']
    source_basis: 'Basis'
    common_auxiliary_basis: Literal['heating.auxiliary_active_w_is_distribution_only']
    sources: list[HeatingSource] = Field(min_length=1,max_length=20)
    below_minimum_heat_pump_control: Literal['reject','use_following_sources'] = 'reject'
    minimum_load_control_basis: Basis | None = None

    @model_validator(mode='after')
    def unique_sources(self):
        if len({s.id for s in self.sources})!=len(self.sources):raise ValueError('Identifikátory zdrojů musí být jedinečné.')
        if self.below_minimum_heat_pump_control=='use_following_sources':
            if self.dispatch!='priority' or self.minimum_load_control_basis is None:
                raise ValueError('Přepnutí na další zdroj pod minimem modulace vyžaduje doložené prioritní řízení.')
            if not any(s.heat_pump_profile is not None for s in self.sources):
                raise ValueError('Řízení minima modulace se týká výslovného podrobného TČ.')
        return self


from .penb_pv_arrays import ArrayPlane


class Photovoltaic(Model):
    array_planes: list[ArrayPlane] | None = Field(default=None, min_length=1, max_length=64, exclude_if=lambda value: value is None)
    capacity_kwp: float = Field(default=0,ge=0,le=1e5)
    inverter_kw: float = Field(default=10,gt=0,le=1e5)
    azimuth_deg: float = Field(default=180,ge=0,lt=360)
    tilt_deg: float = Field(default=35,ge=0,le=90)
    performance_ratio: float = Field(default=.82,gt=0,le=1)
    battery_kwh: float = Field(default=0,ge=0,le=1e6)
    battery_power_kw: float = Field(default=3,ge=0,le=1e5)
    charge_efficiency: float = Field(default=.95,gt=0,le=1)
    discharge_efficiency: float = Field(default=.95,gt=0,le=1)
    immersion_kw: float = Field(default=0,ge=0,le=1e5)
    preheat_capacity_kwh: float = Field(default=8,ge=0,le=1e5)
    preheat_standing_loss_kw: float = Field(default=.03,ge=0,le=1000)
    preheat_operation: Literal['continuous','draw_within_24h'] = Field(default='continuous',
        description='Explicit PV surplus preheater choice; continuous preserves former behavior. draw_within_24h permits charging only if a useful DHW draw occurs in the current or following24 hourly intervals, with periodic year boundary. Does not implement seasonal shutdown of the separate central DHW tank.')
    export_credit: bool = False
    normative_production: HourlyProductionSpec | ArrayHourlyProductionSpec | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Opt-in supplied ČSN EN15316-4-3:2019 method6 net production, separate from legacy PR/inverter clipping. Explicit STC power and mounting; storage or export needs its separately declared reviewed integration, not legacy research toggles.')
    accounting_evidence: AccountingEvidence | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Source-valued single-building PV perimeter facts and explicit no-export-benefit selection. This does not accept the method or approve the building; the server recomputes its own fresh receipt.')
    grid_export_evidence: GridExportEvidence | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Opt-in current hourly PV surplus-to-public-grid benefit. Actual source/connection facts, no battery or preheater; distinct from waived optional benefit and from legacy research export_credit.')
    battery_subsystem: BatterySubsystemSpec | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Source-declared PV-only cyclic battery subsystem and annual common-input/loss allocation. Separate physical ports and allocated input book; no preheater or optional export benefit.')
    thermal_preheater: PreheaterSpec | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Selected current EN15316-5 MethodB homogeneous PV-only immersion preheater; explicit volume, losses, zone and control. Signed room exchange and residual DHW source need their own fresh composition.')
    stored_export_evidence: GridExportEvidence | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Optional current Czech credit for the final PV public-grid export after the declared battery and/or thermal preheater; separate from the historical no-storage export path.')

    @model_validator(mode='after')
    def normative_pv_scope(self):
        if self.array_planes:
            if len({p.id for p in self.array_planes}) != len(self.array_planes):
                raise ValueError('Pole FVE musejí mít jedinečné identifikátory.')
            if not math.isclose(math.fsum(p.capacity_kwp for p in self.array_planes), self.capacity_kwp, rel_tol=1e-9, abs_tol=1e-9):
                raise ValueError('Součet výkonů polí FVE se liší od instalovaného výkonu.')
            if self.normative_production and self.normative_production.shading == 'already_included':
                if any(p.irradiance_retained_fraction is None for p in self.array_planes):
                    raise ValueError('Každé normové pole potřebuje vlastní činitel zastínění a podklad.')
        if self.normative_production and self.normative_production.shading == 'already_included' and not self.array_planes:
            raise ValueError('Ozáření včetně stínění vyžaduje položkový výpočet v rovinách polí.')
        if self.stored_export_evidence is not None:
            if self.normative_production is None or self.accounting_evidence is None:
                raise ValueError('Konečný export po akumulaci vyžaduje normovou výrobu a současnou bilanční knihu FVE.')
            if self.grid_export_evidence is not None or self.export_credit or self.battery_kwh or self.immersion_kw:
                raise ValueError('Konečný export nesmí zdvojit starý exportní či akumulační přepínač.')
        if self.thermal_preheater is not None:
            if self.normative_production is None or self.accounting_evidence is None:
                raise ValueError('Normový předehřev vyžaduje doloženou výrobu FVE a vlastní spotřebu bez benefitu přetoků.')
            if self.grid_export_evidence is not None or self.battery_kwh or self.immersion_kw or self.export_credit:
                raise ValueError('Nový zásobník má vlastní metodu; nesmí se zdvojit starou patronou/baterií ani zápočtem exportu.')
        if self.battery_subsystem is not None:
            if self.normative_production is None or self.accounting_evidence is None:
                raise ValueError('Bateriový subsystém vyžaduje normovou výrobu a doložené hodinové účetnictví s výslovným neuplatněním benefitu přetoků.')
            if self.grid_export_evidence is not None or self.battery_kwh or self.immersion_kw or self.export_credit:
                raise ValueError('Bateriový subsystém má vlastní parametry; nesmí souběžně přebírat starou baterii, tepelný předehřev ani exportní benefit.')
        if self.grid_export_evidence is not None:
            if self.normative_production is None or self.accounting_evidence is not None:
                raise ValueError('Zápočet skutečného přetoku vyžaduje normovou výrobu a vlastní doložené připojení; nelze současně vybrat vzdání se stejného benefitu.')
            if self.battery_kwh or self.immersion_kw or self.export_credit:
                raise ValueError('Vymezený zápočet přetoku nepřijímá akumulaci ani starý výzkumný exportní přepínač.')
        if self.accounting_evidence is not None and self.normative_production is None:
            raise ValueError('Výslovné účetní zadání FVE vyžaduje současně zdrojově doloženou normovou výrobu; pracovní PR není touto volbou přijatý.')
        if self.normative_production is not None:
            if self.battery_kwh or self.immersion_kw or self.export_credit:
                raise ValueError('Vybraná normová výroba FVE nepřijímá současně baterii, přebytkový předehřev ani benefit přetoku; ty vyžadují vlastní metodu a vazbu.')
            if abs(self.capacity_kwp-self.normative_production.peak_power.resolved())>1e-9:
                raise ValueError('Instalovaný výkon FVE musí souhlasit s doloženým STC výkonem normové výroby.')
            # Validate selected mounting/performance even before hourly weather exists.
            from .penb_pv15316 import PVProduction
            PVProduction(method='hourly',source_basis=self.normative_production.source_basis,
                peak_power=self.normative_production.peak_power,performance=self.normative_production.performance,
                azimuth_deg=self.azimuth_deg,tilt_deg=self.tilt_deg,shading=self.normative_production.shading,
                irradiation_kwh_m2=[0.])
        return self


class VentilationProfileArea(Model):
    area_m2: float = Field(gt=0, le=1e6)
    source_basis: Basis


class DhwProfileMeals(Model):
    meals_per_operating_day: float = Field(gt=0, le=1e6)
    source_basis: Basis


class HigherMechanicalAirflow(Model):
    source_basis: Basis
    outdoor_flow_m3_h: list[Annotated[float, Field(ge=0, le=1e7)]] = Field(min_length=8760, max_length=8760)


class LocalExtractOperation(Model):
    source_basis: Basis
    airflow_m3_h: float = Field(gt=0,le=100000)
    hour_end: int = Field(ge=1,le=24)
    day_type: Literal[1,2,3]

class LocalTapDraw(Model):
    source_basis: Basis
    litres_per_operating_day: float = Field(gt=0, le=100000)
    hour_end: int = Field(ge=1, le=24)
    day_type: Literal[1,2,3]


class EmitterOperation(Model):
    source_basis: Basis
    capacity_kw: float = Field(gt=0, le=10000)
    minimum_setpoint_c: float = Field(ge=0, le=35)
    shutdown_months: list[Annotated[int, Field(ge=1, le=12)]] = Field(max_length=11)

class ConstantLightingUse(Model):
    """Room lighting demand on the constant-system path, independently of other uses."""
    source_basis: Basis
    design_illuminance_lx: float = Field(ge=0, le=100000)
    reference_maintenance_factor: float = Field(default=.8, gt=0, le=1)
    hourly_usage: list[Annotated[float, Field(ge=0, le=1)]] | None = Field(
        default=None, min_length=8760, max_length=8760, exclude_if=lambda value: value is None)


class ZoneUse(ReferenceLightingBasis):
    constant_lighting_use: ConstantLightingUse | None = Field(default=None, exclude_if=lambda value: value is None)
    local_tap_draw: LocalTapDraw | None = Field(default=None,exclude_if=lambda v:v is None)
    local_extract: LocalExtractOperation | None = Field(default=None,exclude_if=lambda v:v is None)
    indirect_heating_basis: Basis | None = Field(default=None, exclude_if=lambda v: v is None)
    emitter_operation: EmitterOperation | None = Field(default=None, exclude_if=lambda v: v is None)
    temperature_control: TemperatureControl | None = Field(default=None, exclude_if=lambda v: v is None)
    profile_id: str
    declared_profile: DeclaredProfile | None = None
    unoperated_existing_use: UnoperatedExistingUse | None = Field(default=None, exclude_if=lambda value: value is None)
    future_fitout: FutureFitout | None = Field(default=None, exclude_if=lambda value: value is None)
    residential: bool = False
    design_units: float | None = Field(default=None,ge=0,le=1e6,
        description='Návrhový počet jednotek obsazenosti; pro profil MPO Zdr1 zadejte doložený počet lůžek.')
    higher_mechanical_airflow: HigherMechanicalAirflow | None = Field(default=None,
        exclude_if=lambda value: value is None,
        description='Doložený hodinový průtok venkovního vzduchu dle regulace v obytné zóně.')
    ventilation_profile_area: VentilationProfileArea | None = Field(default=None,
        exclude_if=lambda value: value is None,
        description='Doložená plocha pro plošný průtok profilů MPO Sport5, Vzd8 a Zdr7.')
    dhw_profile_meals: DhwProfileMeals | None = Field(default=None,
        exclude_if=lambda value: value is None,
        description='Doložený počet jídel na provozní den pro hodinový odběr TV profilů MPO Vzd8 a Zdr7.')
    heating_enabled: bool = True
    cooling_enabled: bool = False
    mechanical_ventilation: bool = False
    heat_recovery_efficiency: float = Field(default=0,ge=0,le=1)
    ventilation_supply_profile: 'PrescribedPassiveSupplyProfile | None' = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Opt-in externally prescribed passive balanced supply boundary for this actual zone. Replaces the scalar thermal recovery correction; no internally predicted M5-6 controls or active coils.')
    passive_balanced_heat_recovery: 'PassiveBalancedHeatRecovery | None' = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Opt-in predictive passive plate, current-hour return air, no-control/design-flow/no-frost documented scope; EPB demonstration method, not full normative M5-6 acceptance.')
    lighting_w_m2_lx: float = Field(default=.032,ge=0,le=1)
    lighting_source_factor: float = Field(default=1.7,gt=0,le=5)
    lighting_daylight_factor: float = Field(default=.8,ge=0,le=1)
    lighting_heat_fraction: float = Field(default=.8,ge=0,le=1)
    lighting_convective_fraction: float = Field(default=.4,ge=0,le=1,
        description='Podíl tepla osvětlení předaný vzduchu, oddělený od lighting_heat_fraction; jiná hodnota než legacy0.4 vyžaduje vlastní podklad.')
    lighting_gain_fraction_basis: Basis | None = None
    reference_lighting_convective_fraction: float | None = Field(default=None,ge=0,le=1,
        description='Samostatný referenční podíl; None znamená nezávislou legacy0.4, nikoli převzetí skutečné hodnoty.')
    reference_lighting_gain_fraction_basis: Basis | None = None
    fan_sfp_ws_m3: float = Field(default=1500,ge=0,le=10000)
    fan_count: int = Field(default=2,ge=1,le=10)
    infiltration_air_changes: float = Field(default=0,ge=0,le=10)
    heating_convective_fraction: float = Field(default=.4,ge=0,le=1)
    cooling_convective_fraction: float = Field(default=.4,ge=0,le=1)
    hvac_gain_fraction_basis: Basis | None = None
    internal_capacity: penb_capacity.InternalCapacity | None = None
    reference_internal_capacity: penb_capacity.InternalCapacity | None = Field(default=None,
        description='Doložené rozdělení referenční vnitřní účinné kapacity, oddělené od fyzické kapacity obálky; nepřebírá automaticky skutečné B.17.')
    pressure_infiltration: ThermalEnvelope | None = None
    lighting_hourly: ProjectLighting | None = None
    lighting_regions:list[LightingRegion] | None=Field(default=None,min_length=1,max_length=100,
        exclude_if=lambda v:v is None)

    def reference_lighting_source(self):
        future = self.future_fitout.reference_for('lighting') if self.future_fitout else None
        return future.source_basis if future is not None else super().reference_lighting_source()

    def reference_lighting_audit(self):
        future = self.future_fitout.reference_for('lighting') if self.future_fitout else None
        if future is None:
            return super().reference_lighting_audit()
        from .penb_future_fitout import LAW
        return dict(future_fitout_source_basis=future.source_basis.model_dump(mode='json'), source_locator=LAW)

    @model_validator(mode='after')
    def hvac_fraction_evidence(self):
        if self.constant_lighting_use is not None and (
                self.lighting_hourly is not None or self.lighting_regions is not None or self.reference_lighting_source() is not None):
            raise ValueError('Samostatný provozní profil konstantního osvětlení vyžaduje konstantní větev hodnocené i referenční soustavy.')
        if self.future_fitout is not None and self.future_fitout.reference_for('lighting') and super().reference_lighting_source() is not None:
            raise ValueError('Pro převzetí referenčního osvětlení vyberte jediný doložený právní důvod.')
        specs = [region.lighting for region in self.lighting_regions or []]
        if self.lighting_hourly is not None:
            specs.append(self.lighting_hourly)
        use_reference = self.reference_lighting_source() is not None
        if use_reference and not specs:
            raise ValueError('Referenční osvětlení hodnocené zóny vyžaduje hodinový podklad pro světelnou bilanci a denní světlo.')
        if not use_reference and any(isinstance(spec.parameters, ReferenceOnlyParameters) for spec in specs):
            raise ValueError('Vynechání skutečných parametrů svítidel vyžaduje doložený důvod použití referenčního osvětlení.')
        if self.lighting_regions is not None:
            if self.lighting_hourly is not None:raise ValueError('Use either one uniform lighting control zone or complete source floor regions, never both.')
            if len({r.id for r in self.lighting_regions})!=len(self.lighting_regions):raise ValueError('Lighting region IDs must be unique within a thermal zone.')
        if self.declared_profile is not None and self.profile_id!=self.declared_profile.id:
            raise ValueError('ID doloženého profilu nesouhlasí s profile_id zóny.')
        if self.profile_id.startswith('DECLARED:') and self.declared_profile is None:
            raise ValueError('Vlastní profil vyžaduje doloženou úplnou hodinovou řadu.')
        if self.pressure_infiltration is not None and self.infiltration_air_changes:
            raise ValueError('Tlakovou infiltraci nelze současně započítat pevným násobkem výměny vzduchu.')
        if self.hvac_gain_fraction_basis is None and (self.heating_convective_fraction!=.4 or self.cooling_convective_fraction!=.4):
            raise ValueError('Odlišný konvektivní podíl od výchozích40% vyžaduje doložený podklad; samotný název otopné soustavy nestačí.')
        if self.lighting_convective_fraction!=.4 and self.lighting_gain_fraction_basis is None:
            raise ValueError('Odlišný konvektivní podíl osvětlení vyžaduje doložený podklad.')
        if self.reference_lighting_convective_fraction not in [None,.4] and self.reference_lighting_gain_fraction_basis is None:
            raise ValueError('Odlišný referenční konvektivní podíl osvětlení vyžaduje samostatný doložený podklad.')
        if self.reference_lighting_convective_fraction is None and self.reference_lighting_gain_fraction_basis is not None:
            raise ValueError('Referenční podklad osvětlení vyžaduje výslovnou hodnotu podílu; skutečná hodnota se nepřebírá.')
        return self


from .penb_reference_values import Selection as ReferenceValueSelection
from .penb_solar_iso import SolarInput
from .penb_solar_weather import DistantShading, RectangularWindowShading
from .penb_measures import Alternative
from .penb_envelope import DesignConditions
from .penb_shared_supply import Supply as SharedSupply
from .penb_document import DocumentData
from .penb_requirements import Route as RequirementRoute
from .penb_reference_calculation import UnheatedBoundaryContext
from .penb_supply_air import PrescribedPassiveSupplyProfile
from .penb_passive_heat_recovery import PassiveBalancedHeatRecovery,ReferencePassiveBalancedHeatRecovery


from .penb_surface_relaxation import Control as SurfaceBoundaryIteration
from .penb_ground_numerical_domain import Domain as NumericalGroundDomain
from .penb_unconditioned_main import BoundNeighbour


class Assessment(Model):
    method: Literal['cz-penb-working-assessment-1'] = 'cz-penb-working-assessment-1'
    address: str = Field(default='',max_length=1000)
    purpose: str = Field(default='Pracovní posouzení stávající budovy',max_length=1000)
    residential_units: int = Field(default=1,ge=1,le=1000)
    energy_reference_area_m2: float | None = Field(default=None,gt=0,le=1e6)
    zones: dict[str,ZoneUse] = Field(default_factory=dict,max_length=MAX_THERMAL_ZONES)
    zone_coupling: Literal['simultaneous_research','uncoupled_iso52016','annex_d_iterated','annex_d_previous_surface'] = 'simultaneous_research'
    surface_boundary_iteration: SurfaceBoundaryIteration | None = Field(default=None,exclude_if=lambda value:value is None)
    zone_coupling_basis: Basis | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Recorded justification and applicable source choice for a non-default ISO52016 coupled calculation; source evidence, not a client approval flag.')
    directed_airflow: DirectedNetwork | None = None
    air_properties: SiteAirProperties | None = Field(default=None,
        description='Optional documented building-site altitude for ISO52016 Table20 thermal air properties. None preserves the legacy coefficient and leaves site elevation unknown; independent pressure-network density is not substituted.')
    reference_ventilation_supply_profiles: dict[Literal['classification','requirement'], Annotated[dict[str,PrescribedPassiveSupplyProfile],Field(max_length=20)]] | None = Field(default=None,max_length=2,
        exclude_if=lambda value:value is None,
        description='Separate source-bound reference supply profiles by purpose and actual zone ID, at most2 per zone. No actual temperature-series inheritance. None retains the existing annual-H reference convention; prescribed series do not establish normative M5-6 acceptance.')
    reference_passive_balanced_heat_recovery: dict[Literal['classification','requirement'], Annotated[dict[str,ReferencePassiveBalancedHeatRecovery],Field(max_length=20)]] | None = Field(default=None,max_length=2,
        exclude_if=lambda value:value is None,
        description='Independent source-bound component parameters for each reference purpose. Annual H0/30% remains a separate legal declaration, never a default nominal core efficiency or a cooling efficiency.')
    reference_heating_evidence: dict[Literal['classification','requirement'],ReferenceHeatingEvidence] | None = Field(default=None,max_length=2,
        exclude_if=lambda value:value is None,
        description='Separate source-bound reference H facts by purpose: inside-system distribution, sourced operating-mean pump base and own operating time. No actual acceptance receipt inheritance or rated-to-mean inference.')
    reference_ventilation_convention: CurrentHeatingReferenceConvention | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Source-bound current-air annual heating coefficient for mechanical ventilation. Each selected purpose covers all zones; natural ventilation uses outdoor air without recovery. Combined hourly mechanical air treatment is selected separately.')
    reference_capacity_inputs: dict[str,penb_capacity.Capacity] = Field(default_factory=dict)
    internal_mass_inventories_by_role: dict[Literal['actual','classification','requirement'],dict[str,InternalMassInventory]] | None = Field(
        default=None,exclude_if=lambda value:value is None,
        description='Opt-in explicit physical internal mass owners and useful-area budget per role/zone; source claims do not approve a national CR nodal convention.')
    reference_internal_mass_policy: Literal['require_source_inventory'] | None = Field(
        default=None,exclude_if=lambda value:value is None,
        description='Require a complete source-owned statutory165kJ/(m²K) decomposition where a reference retains explicit intra-zone construction mass; missing operands are requested before a reference calculation, never silently inherited.')
    ground_property_packages_by_role: dict[Literal['actual','classification','requirement'],dict[str,list[SourceGroundPackage]]] | None = Field(
        default=None,exclude_if=lambda value:value is None,
        description='Opt-in complete externally sourced ISO13370/13789 ground R/C/Tv packages per role/zone; whole-basement spatial allocation is never inferred from aggregate U.')
    shared_heating_dhw_supply: SharedSupply | None = None
    dedicated_dhw_supply: SharedSupply | None = None
    dhw_distribution: DhwDistribution | None = None
    stratified_dhw_store: StratifiedDhwStore | None = Field(default=None,exclude_if=lambda value:value is None)
    combined_stratified_store: CombinedStoreInput | None = Field(default=None,exclude_if=lambda value:value is None)
    document_data: DocumentData | None = None
    requirement_route: RequirementRoute | None = None
    requirement_exemption_scope: LegalScope | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Complete matching source-bound §7(5) legal scope; relief is reported as not applicable, never as a passed energy requirement. Classification and energy calculations are preserved.')
    constructions: dict[str,Construction] = Field(min_length=1)
    reference_un20: dict[str,float]
    reference_window_un20: float | None = Field(default=None,gt=0,le=20)
    surface_constructions: dict[str,str] = Field(default_factory=dict,max_length=10000)
    adiabatic_surface_boundaries: dict[str,Basis] = Field(default_factory=dict,max_length=10000,
        exclude_if=lambda value:not value,
        description='Explicit working boundary assumption for exact original exterior opaque surface IDs at a model cut adjoining a heated building. Geometry is retained; openings, shared contacts and unknown IDs are rejected. This is not normative or source acceptance.')
    opening_constructions: dict[str,str] = Field(default_factory=dict,max_length=10000)
    reference_values_basis: str = Field(min_length=5,max_length=3000)
    reference_selections: dict[str,ReferenceValueSelection] = Field(default_factory=dict,max_length=10000,
        description='Compiled element IDs from preview.reference_elements -> explicit source-backed boundary selection; a nonempty map must cover the complete model and is checked against geometry.')
    reference_selection_policy: Literal['declared_legacy','source_checked_geometry'] = Field(default='declared_legacy',
        description='Explicit legacy values preserve previous projects; source_checked_geometry selects reviewed rows from actual geometry and documented adjacent-space context, without inferring it from room names.')
    reference_boundary_contexts: dict[str,UnheatedBoundaryContext] = Field(default_factory=dict,max_length=10000,
        description='Compiled element IDs -> documented character of an adjacent unheated space for source_checked_geometry. Unknown boundaries are rejected rather than guessed.')
    requirement_reference_regime: Literal['existing_or_changed','nzeb_2022'] | None = Field(default=None,
        description='Optional explicit additional requirement reference. It does not establish which legal requirement route applies; the route is assessed separately.')
    solar_perez: SolarInput | None = Field(default=None,
        description='Optional explicit 8760-hour DHI/DNI with the MPO calendar, common climate location and source basis; compiler supplies the actual plane orientations, never interprets BR as DNI.')
    solar_evidence: SolarEvidence | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Source-valued fixed-obstacle method and actual opaque absorptances for fresh solar verification; not an approval. Simplified total Fsh and a detailed obstacle model are separate methods.')
    solar_transposition: Literal['noaa_isotropic_research','perez_mpo_midpoint_research'] = 'perez_mpo_midpoint_research'
    element_shading: dict[str,DistantShading] = Field(default_factory=dict,max_length=10000,
        description='Geometry source_surface/source_opening IDs -> explicit distant-obstacle skyline; an opening inherits its parent unless explicitly assigned. Fixed obstacles affect actual and reference once.')
    reference_blind_control: Literal['legacy_uncontrolled','iso52016_manual'] = 'iso52016_manual'
    element_near_shading: dict[str, RectangularWindowShading] = Field(default_factory=dict, max_length=10000,
        exclude_if=lambda value: not value, description='Blízké geometrické stínění podle ID venkovního okna.')
    reference_glazing_optics: ReferenceGlazingOptics | None = None
    alternative_assessments: list[Alternative] = Field(default_factory=list,max_length=4,
        description='Explicit source-backed technical/economic/environmental assessments for the four alternative system families; arbitrary research variants do not replace these assessments.')
    envelope_design: DesignConditions | None = None
    projected_skylights: dict[str, ProjectedSkylight] | None = Field(default=None, min_length=1, max_length=100,
        exclude_if=lambda value: value is None,
        description='Doložené celé osazené sestavy světlíků podle původního ID v geometrii projektu.')
    curtain_walls: dict[str, CurtainWall] | None = Field(default=None, min_length=1, max_length=100,
        exclude_if=lambda value: value is None,
        description='Doložené sestavy lehkého obvodového pláště podle ID původní plochy hostitele.')
    heating: Generator = Field(default_factory=Generator)
    heating_emission: HeatingEmission | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Opt-in source-bound EN15316-2 hourly actual heating emission: original and equivalent-temperature native M2 runs, explicit finite emitter capacity and independent Czech prescribed reference. Replaces actual aggregate emission efficiency; original room need remains separate.')
    heating_emissions_by_zone: dict[str,HeatingEmission] | None = Field(default=None,exclude_if=lambda value:value is None,min_length=1,max_length=20,
        description='Source-owned hourly EN15316-2 emitters for every heating-enabled zone; the complete physical network is solved twice with simultaneous target corrections, retaining adjacent rooms/ground/pressure/passive ventilation. Not simultaneous with a single aggregate method.')
    heating_emission_factor: FloorEmissionEvidence | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Explicit current Czech A24 typical wet-hydronic-floor/reference-room emission-factor evidence. Uses the existing original hourly M2 need and declared eta_em0.83 exactly once; no Eq20 or monthly disaggregation. Wet construction and controller facts must be supplied, never inferred. Actual factor is not inherited into references.')
    shared_constant_gas_evidence: SharedConstantGasEvidence | None = Field(default=None,
        description='Source-bound seasonal efficiencies, aggregate losses and operating-mean auxiliary facts for the bounded single shared gas H/TV method; never an approval flag.')
    seasonal_heat_pump_evidence: SeasonalHeatPumpEvidence | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Source facts for separately declared seasonal electric heat-pump H/TV factors, annual service allocation, aggregate service losses and external auxiliaries; current actual/reference results are verified independently.')
    heating_supply: HeatingSupply | None = None
    shared_ahu_residential_heating: ResidentialHeatCoverage | None = Field(
        default=None, exclude_if=lambda value: value is None)
    heating_circuits: list[penb_distribution.Circuit] = Field(default_factory=list,max_length=20)
    cooling_eer: float = Field(default=2.7,gt=0,le=20)
    cooling_distribution: float = Field(default=.85,gt=0,le=1)
    cooling_emission: float = Field(default=.85,gt=0,le=1)
    hot_water: HotWater = Field(default_factory=HotWater)
    pv: Photovoltaic = Field(default_factory=Photovoltaic)
    renewable_hub: ProjectHub | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Explicit multi-producer renewable priority bus. Binds native source-side H/TV demands before generators; source-specific batteries and final grid export remain separate physical ports.')
    whole_window_transmittance: float = Field(default=.5,ge=0,le=1)
    fixed_shading_factor: float = Field(default=.75,ge=0,le=1,
        description='Explicit obstacle coefficient: legacy/C5 aggregate remains <=0.75; only the separately named literal ISO Eq69 coefficient permits up to1. These factor definitions are not interchangeable.')
    thermal_bridge_delta_u: float = Field(default=.05,ge=0,le=1)
    detailed_thermal_bridges: ThermalBridgeInventory | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Source-bound actual exterior psi*l + n*chi inventory replacing, never adding to, actual area delta_U. Reference keeps its prescribed delta_U. Ground and other-environment details require their own methods.')
    coupled_thermal_bridges: CoupledBridgeInventory | None = Field(default=None,
        exclude_if=lambda value:value is None,
        description='Numerické detaily mezi upravovanými zónami a venkem. Úplný doložený soupis nahrazuje paušální přirážku hodnocené budovy.')
    controlled_bridge_input_basis: Basis | None = Field(default=None,
        description='Only for a source-backed controlled validation with declared profiles; permits a below-production-range test boundary without accepting it for statutory PENB.')
    soil_conductivity_w_mk: float = Field(default=1.5,gt=0,le=10)
    soil_volumetric_capacity_j_m3k: float = Field(default=1.8e6,gt=0,le=1e8)
    ground_effective_depth_m: float = Field(default=1,gt=0,le=20)
    external_unconditioned_neighbours: list[BoundNeighbour] | None = Field(default=None,exclude_if=lambda value:value is None,min_length=1,max_length=100,
        description='Source-bound outside-envelope unconditioned neighbours; actual/reference opaque films, He/Hiu, direct gains and standardized He are explicit. Not another capacitive room in the same geometry.')
    numerical_ground_domains_by_role: dict[Literal['actual','classification','requirement'],dict[str,NumericalGroundDomain]] | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Externally evaluated ISO13370/ISO10211 nonuniform physical domains, with source-owned allocations and separate current annual/reference/standardized operands. No averaging R or independent-room perimeter is inferred.')
    ground_slabs: dict[str,epb_ground.ISOSlab] = Field(default_factory=dict,max_length=20,
        description='ID zóny -> doložená samostatná celá fyzická deska, případně s výslovným detailem izolace přílohy D; nejde o dělení jedné desky po místnostech a plochy i odpor se ověří proti geometrii a konstrukcím.')
    ground_basements: dict[str,penb_ground_basement.Basement] = Field(default_factory=dict,max_length=1,description='Whole heated physical basement in one thermal zone with exact below-grade floor/wall areas and layers; never one whole-basement U per wall.')
    ground_hourly_interfaces: dict[str,penb_ground_hourly.Selection] = Field(default_factory=dict,max_length=1,
        description='Explicit described ISO52016 alternative physical ground network; absent preserves the original mapping. Not an approval flag.')
    ground_assemblies: dict[str,penb_ground_allocation.Allocation] = Field(default_factory=dict,max_length=1,
        description='ID jedné celé fyzické desky -> vymezení místností a rozdělení podle informativní přílohy E; společný obvod se nikdy nenahradí obvody místností, vnitřní roční amplituda a samostatný obvodový most musí být nulové.')
    stair_mixing_air_changes: float = Field(default=.5,ge=0,le=10)
    # Binning is an explicit research approximation; source shell is unchanged.
    orientation_bin_deg: float = Field(default=5,ge=.1,le=15)
    automatic_setback: bool = False
    include_sensitivity: bool = True
    include_gain_attribution: bool = Field(default=False,
        description='Enable for heating section E reporting: an additional complete annual thermal counterfactual removes internal/system and transmitted window solar gains, reconciles separate sources and audits storage. The bounded heating-only payload is exposed as interior_gain_attribution.section_E; daily attribution remains approximate and does not accept all statutory calculation methods. False preserves the previous calculation scope.')
    retrofit_wall_insulation_mm: float = Field(default=160,ge=0,le=600)
    retrofit_lambda_w_mk: float = Field(default=.039,gt=0,le=.2)
    retrofit_heating_performance: float = Field(default=.98,gt=0,le=1.2)
    investment_czk: float | None = Field(default=None,ge=0,le=1e12)
    energy_prices_czk_kwh: dict[str,float] = Field(default_factory=dict)
    source_notes: list[str] = Field(default_factory=list,max_length=200)
    @model_validator(mode='after')
    def values(self):
        import math
        if self.surface_boundary_iteration is not None and self.zone_coupling!='annex_d_previous_surface':
            raise ValueError('Řízení iterace sousedních povrchů vyžaduje lokální metodu D.2; nesmí se tiše přenést do jiné metody.')
        if self.heating_emission is not None:
            from .penb_emission_main import validate_configuration
            validate_configuration(self)
        if self.heating_emissions_by_zone is not None:
            from .penb_emission_network import specs
            specs(self)
        if self.heating_emission_factor is not None:
            from .penb_emission_czech import validate_configuration
            validate_configuration(self)
        if self.seasonal_heat_pump_evidence is not None and self.shared_constant_gas_evidence is not None:
            raise ValueError('Doklady plynové a sezonní čerpadlové větve nejsou souběžné metody téhož skutečného zdroje H/TV.')
        if self.fixed_shading_factor>.75 and (self.solar_evidence is None or
                self.solar_evidence.method!='iso52016_eq69_constant_direct_obstacle'):
            raise ValueError('Legacy a zjednodušený souhrnný Fsh podle C.5 nesmí překročit0.75; koeficient doslovného portu ISO Eq69 má samostatnou výslovnou definici.')
        from .penb_supply_air import validate_configuration as validate_supply
        validate_supply(self)
        from .penb_passive_heat_recovery import validate_configuration as validate_passive
        validate_passive(self)
        from .penb_reference_ventilation import validate_configuration as validate_reference_ventilation
        validate_reference_ventilation(self)
        if self.air_properties is not None:
            from .penb_air_properties import calculate as air_properties
            properties=air_properties(self.air_properties)
            if any(u.pressure_infiltration is not None for u in self.zones.values()):
                raise ValueError('Výslovné air_properties nelze zatím kombinovat s pressure_infiltration: společná teplotní a objemová konvence ISO52016 /288 a EN16798 /293 není ověřena.')
            if self.directed_airflow is not None and not math.isclose(
                    self.directed_airflow.air_capacity_wh_m3k,properties['air_capacity_wh_m3k'],rel_tol=1e-12,abs_tol=1e-12):
                raise ValueError('Jednosměrná síť musí samostatně deklarovat shodnou air_capacity_wh_m3k jako air_properties; její vstup ani průtok se nesmí potichu přepsat.')
        if self.heating.seasonal_heat_pump is not None:
            if self.heating.seasonal_heat_pump.heating is None:
                raise ValueError('Vytápění potřebuje samostatný doložený sezonní faktor vytápění.')
            if self.heating_supply is not None or self.shared_heating_dhw_supply is not None:
                raise ValueError('Sezonní souhrnný zdroj vytápění nelze zadat současně s jiným seznamem fyzických zdrojů.')
        if self.hot_water.generator.seasonal_heat_pump is not None and (self.shared_heating_dhw_supply is not None or self.dedicated_dhw_supply is not None):
            raise ValueError('Sezonní souhrnný ohřívač nelze zadat současně s jiným rozpočtem zdrojů TV.')
        if self.reference_selection_policy=='declared_legacy' and self.reference_boundary_contexts:
            raise ValueError('Kontexty nevytápěných hranic vyžadují source_checked_geometry, nesmějí se v legacy režimu ignorovat.')
        if self.requirement_route is not None and self.requirement_route.purpose=='new_building_from_2022' and self.requirement_reference_regime not in [None,'nzeb_2022']:
            raise ValueError('Požadavek novostavby od2022 vyžaduje příslušnou referenci nzeb_2022, nikoli referenci změny budovy.')
        if any(use.lighting_new_building_no_spec_basis is not None for use in self.zones.values()):
            require_new_building_route(self.requirement_route)
        if (self.detailed_thermal_bridges is not None or self.coupled_thermal_bridges is not None) and self.thermal_bridge_delta_u != 0:
            raise ValueError('Podrobný soupis tepelných vazeb nahrazuje plošnou přirážku; thermal_bridge_delta_u musí být výslovně0, nikoli přičten podruhé.')
        if self.thermal_bridge_delta_u<.02 and self.detailed_thermal_bridges is None and self.coupled_thermal_bridges is None and not (self.controlled_bridge_input_basis is not None
            and self.zones and all(u.declared_profile is not None and u.declared_profile.purpose=='controlled_validation' for u in self.zones.values())):
            raise ValueError('Přirážka tepelných mostů pod0,02 je přípustná pouze v doložené kontrolní zkoušce s výslovnými validačními profily, nikoli jako běžné zadání PENB.')
        if self.coupled_thermal_bridges is not None and (self.envelope_design is None
                or self.zone_coupling != 'simultaneous_research' or self.reference_selection_policy != 'source_checked_geometry'):
            raise ValueError('Vícezónová tepelná vazba vyžaduje doložené návrhové podmínky, zdrojový výběr referencí a simultánní hodinovou bilanci.')
        from .penb_seasonal_gas import validate_reference_inputs
        validate_reference_inputs(self)
        if self.stratified_dhw_store is not None or self.combined_stratified_store is not None:
            from .penb_stratified_dhw import validate_configuration
            validate_configuration(self)
        if self.dedicated_dhw_supply is not None:
            if self.shared_heating_dhw_supply is not None or not self.hot_water.enabled:
                raise ValueError('Vyhrazené zdroje TV nelze zadat zároveň se společnou výrobou ani vypnutou TV.')
            if self.hot_water.generator.performance!=1 or self.hot_water.generator.auxiliary_active_w!=0:
                raise ValueError('Vyhrazená výroba TV nahrazuje souhrnnou účinnost a pomocnou energii ohřívače.')
            for source in self.dedicated_dhw_supply.sources:
                if source.curve_heat_pump is not None:
                    raise ValueError('Společný model TČ vyžaduje výrobu vytápění a TV.')
                if any(source.array('heating_available_kw')) or any(source.array('standby_heating_fraction')):
                    raise ValueError('Vyhrazený zdroj TV nemá výkon ani pohotovostní elektřinu přiřazenou vytápění.')
            if self.heating_supply is not None and {s.id for s in self.heating_supply.sources}&{s.id for s in self.dedicated_dhw_supply.sources}:
                raise ValueError('Stejný fyzický zdroj obou služeb musí mít společný rozpočet doby, nikoli dvě vyhrazené kopie.')
            if self.pv.immersion_kw:raise ValueError('Vyhrazené zdroje TV s přebytkovým předehřevem zatím nemají ověřenou regulační smyčku.')
        if self.document_data is not None:
            from .penb_equipment_metadata import validate_against_configuration
            validate_against_configuration(self.document_data,self)
            areas=self.document_data.zone_reference_areas_m2
            if set(areas)!=set(self.zones):raise ValueError('Doložené referenční plochy musí přesně pokrývat všechny zóny včetně nevytápěných.')
            total=sum(areas[z] for z,use in self.zones.items() if use.heating_enabled or use.cooling_enabled or use.indirect_heating_basis)
            if self.energy_reference_area_m2 is None or not math.isclose(total,self.energy_reference_area_m2,rel_tol=0,abs_tol=1e-6):
                raise ValueError('Součet doložených ploch upravovaných zón musí odpovídat celkové energeticky vztažné ploše.')
            if any(areas[z]!=0 for z,use in self.zones.items() if not use.heating_enabled and not use.cooling_enabled and use.indirect_heating_basis is None):
                raise ValueError('Nevytápěná a nechlazená zóna mimo upravovanou část nemá energeticky vztažnou plochu.')
        if self.dhw_distribution is not None:
            d=self.dhw_distribution
            if not self.hot_water.enabled or abs(d.hot_water_c-self.hot_water.hot_c)>1e-9:
                raise ValueError('Výslovný rozvod TV vyžaduje zapnutou přípravu a shodnou teplotu vody.')
            referenced={p.ambient_zone_id for p in [*d.circulation,*d.stubs] if p.ambient_zone_id is not None}
            if d.pump and d.pump.room_zone_id is not None:referenced.add(d.pump.room_zone_id)
            if referenced-set(self.zones):raise ValueError('Rozvod TV odkazuje na neznámou tepelnou zónu.')
            if self.pv.immersion_kw:raise ValueError('Podrobný rozvod TV s přebytkovým předehřevem vyžaduje navazující společnou regulační smyčku.')
        if self.shared_heating_dhw_supply is not None:
            if self.heating_supply is not None or self.heating.kind=='none' or not self.hot_water.enabled:
                raise ValueError('Sdílená výroba vyžaduje vytápění i TV a nahrazuje samostatný seznam zdrojů vytápění.')
            if self.heating.performance!=1 or self.heating.auxiliary_active_w!=0 or self.hot_water.generator.performance!=1 or self.hot_water.generator.auxiliary_active_w!=0:
                raise ValueError('Sdílené zdroje nahrazují účinnosti výroby a pomocné příkony obou služeb; souhrnné performance musí být 1 a auxiliary_active_w 0.')
            if self.pv.immersion_kw:
                raise ValueError('Sdílená výroba s přebytkovým předehřevem vyžaduje navazující regulační smyčku; tento souběh se nesmí odhadnout.')
        if self.envelope_design is not None:
            balances=self.envelope_design.unconditioned_balance_by_role
            balanced=set(balances['actual'].rooms) if balances is not None else set()
            tabular=set(self.envelope_design.unconditioned_na4_by_zone or {})
            if (balanced or tabular) and self.reference_selection_policy!='source_checked_geometry':
                raise ValueError('Návrhová teplota nevytápěných prostor z bilance či tabulky vyžaduje zdrojově kontrolovanou systémovou hranici.')
            if set(self.envelope_design.zone_temperatures_c)|balanced|tabular!=set(self.zones):
                raise ValueError('Návrhové teploty obálky musí přesně pokrýt všechny tepelné zóny včetně nevytápěných prostorů.')
            if any(self.zones[z].heating_enabled or self.zones[z].cooling_enabled for z in tabular):
                raise ValueError('Tabulka NA.4 patří pouze nevytápěné a nechlazené zóně.')
            if any(not math.isfinite(v) or not -50<=v<=60 for v in self.envelope_design.zone_temperatures_c.values()):
                raise ValueError('Návrhové teploty zón musejí být konečné a v podporovaném rozsahu.')
            for zone_id in self.envelope_design.refrigerated_zones or {}:
                use=self.zones.get(zone_id)
                if (use is None or use.residential or not use.cooling_enabled or use.declared_profile is None
                        or not any(hour.cooling_c is not None for hour in use.declared_profile.hours)):
                    raise ValueError(f'{zone_id}: chladírna nebo mrazírna potřebuje neobytnou zónu s aktivním chlazením a doloženým hodinovým profilem.')
        if self.solar_perez is not None and self.solar_transposition!='perez_mpo_midpoint_research':
            raise ValueError('Výslovný Perezův vstup odporuje zvolené izotropní transpozici.')
        if len({a.id for a in self.alternative_assessments})!=len(self.alternative_assessments) or len({a.system for a in self.alternative_assessments})!=len(self.alternative_assessments):
            raise ValueError('Posouzení alternativ vyžaduje jedinečná ID i druhy systémů.')
        for values in [self.reference_un20,self.energy_prices_czk_kwh]:
            if any(not math.isfinite(v) or v<=0 for v in values.values()):raise ValueError('Referenční U a ceny musí být kladné konečné hodnoty.')
        from .penb_surface_assignments import kind
        if sum(bool(v) for v in [self.ground_slabs,self.ground_assemblies,self.ground_basements])>1:raise ValueError('Zemina se zadává buď celou deskou jedné zóny, nebo společným vymezením místností, nikoli dvakrát.')
        if set(self.ground_hourly_interfaces)-set(self.ground_basements):
            raise ValueError('Hodinové rozhraní vyžaduje přesný odkaz na fyzický vytápěný suterén.')
        for mapping in (self.internal_mass_inventories_by_role,self.ground_property_packages_by_role,self.numerical_ground_domains_by_role):
            if mapping is not None and (not mapping or any(not zones or set(zones)-set(self.zones) for zones in mapping.values())):
                raise ValueError('Explicit role input maps require nonempty known physical zone inventories.')
        if self.numerical_ground_domains_by_role is not None:
            if self.ground_slabs or self.ground_basements or self.ground_assemblies:
                raise ValueError('Numerická zemní doména a jiná souhrnná zemní cesta se nesmějí překrývat.')
            if self.ground_property_packages_by_role is None:
                raise ValueError('Numerická zemní doména vyžaduje své úplné zdrojové F1/F2 balíčky pro každý účel.')
            if self.zone_coupling not in ('uncoupled_iso52016','simultaneous_research','annex_d_iterated','annex_d_previous_surface'):
                raise ValueError('Numerická zemina se nyní připojuje ke společné nebo nepropojené matici; lokální D.2 kopie vyžadují samostatné propojení.')
        if self.ground_property_packages_by_role is not None:
            if self.pv.thermal_preheater is not None or self.heating.recoverable_distribution_fraction or self.hot_water.recoverable_loss_fraction:
                raise ValueError('Source-owned ground packages do not yet support thermal-preheater or system-to-room recovery feedback.')
            for role,zones in self.ground_property_packages_by_role.items():
                for zone,packages in zones.items():
                    if not packages or any(p.calculation_role!=role for p in packages):
                        raise ValueError('Ground source packages require their own exact calculation role, without inheriting actual packages.')
                    if zone in self.ground_hourly_interfaces:
                        raise ValueError('A source ground package and the separate physical ground alternative cannot both be selected.')
        if self.heating_supply is not None and self.heating.kind=='none':raise ValueError('Soustava více zdrojů je v rozporu s vypnutým vytápěním.')
        if self.heating_circuits:
            if self.heating.auxiliary_input is not None:
                raise ValueError('Čerpadla výslovných otopných okruhů nelze současně zadat do společných pomocných zařízení.')
            if self.heating.kind=='none':raise ValueError('Rozvody vytápění jsou v rozporu s vypnutým vytápěním.')
            if self.heating.distribution_efficiency!=1 or self.heating.recoverable_distribution_fraction!=0 or self.heating.auxiliary_active_w!=0:
                raise ValueError('Výslovné okruhy nahrazují souhrnnou distribuční účinnost, vratné ztráty a společný pomocný příkon; nesmějí se započíst dvakrát.')
            if len({c.id for c in self.heating_circuits})!=len(self.heating_circuits):raise ValueError('Otopné okruhy vyžadují jedinečná ID.')
            served=[z for c in self.heating_circuits for z in c.served_zone_ids]
            required={z for z,use in self.zones.items() if use.heating_enabled}
            if len(served)!=len(set(served)) or set(served)!=required:
                raise ValueError('Otopné okruhy musí právě jednou pokrýt všechny vytápěné zóny.')
            for circuit in self.heating_circuits:
                referenced={p.ambient_zone_id for p in circuit.pipes if p.ambient_zone_id is not None}
                if circuit.pump is not None and circuit.pump.room_zone_id is not None:referenced.add(circuit.pump.room_zone_id)
                if referenced-set(self.zones):raise ValueError('Otopný okruh odkazuje na neznámou tepelnou zónu.')
        if self.heating_supply is not None:
            for source in self.heating_supply.sources:
                if source.boiler_profile is not None and source.boiler_profile.recoverable_zone_id is not None and source.boiler_profile.recoverable_zone_id not in self.zones:
                    raise ValueError('Využitelné ztráty kotle odkazují na neznámou tepelnou zónu.')
        for key,c in self.constructions.items():
            k=kind(key,c)
            if k in ['window','door'] and c.assembly is not None:raise ValueError('ISO 6946 pro neprůsvitné plošné skladby nenahrazuje U oken a dveří.')
            if k not in ['window','door'] and c.effective_solar_transmittance is not None:raise ValueError('Solární propustnost náleží průsvitné výplni, nikoli neprůsvitné konstrukci.')
            if k=='door' and c.effective_solar_transmittance is not None and c.glazing_optics is None:
                raise ValueError('Prosklené dveře vyžadují doložené g zasklení a podíl prosklení; neprůsvitné dveře nemají solární propustnost.')
            if k=='window' and key!='window' and c.effective_solar_transmittance is None:raise ValueError('Vlastní typ okna vyžaduje explicitní efektivní propustnost celé výplně.')
        if any(kind(k,c)=='window' for k,c in self.constructions.items()) and 'window' not in self.reference_un20 and self.reference_window_un20 is None:
            raise ValueError('Pro vlastní typy oken chybí výslovné normové reference_window_un20.')
        if set(self.constructions)-set(self.reference_un20):raise ValueError('Chybí referenční U pro některou skutečně zadanou konstrukci.')
        if any(self.constructions[k].assembly is not None for k in ['window','door'] if k in self.constructions):
            raise ValueError('ISO 6946 pro neprůsvitné plošné skladby nenahrazuje U oken a dveří.')
        if any(z.cooling_enabled for z in self.zones.values()) and any(
                v.assembly is not None and any(c.calculation is not None and c.calculation.method=='inverted_xps_f4' for c in v.assembly.corrections) for v in self.constructions.values()):
            raise ValueError('Korekci obrácené střechy pro otopnou sezónu nelze jedním U použít i pro chlazení; sezónní vazba zatím není implementovaná.')
        return self


class PreviewRequest(Model):
    revision: int
    configuration: Assessment | None = None
    include_explicit_operand_contexts: bool = False


class RunRequest(PreviewRequest):
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    acknowledgement: Literal['unsigned_working_draft']
