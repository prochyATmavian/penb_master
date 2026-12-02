"""Evidence-bound protocol A–K data and honest per-section completion.

No ENEX identifiers, specialist identity, signature or legally issued state
are fabricated. A complete data structure is not a validated calculation.
"""
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_equipment_metadata import EquipmentMetadata
from . import penb_enex
from copy import deepcopy
import re
import math

PROTOCOL='https://e-sbirka.gov.cz/sbr-cache/souborove-dokumenty/874753/ORIGINAL/ZOBRAZ/sbcr2020c098z0264p004u002'
ENEX='https://enex.mpo.gov.cz/'


class RecommendedMeasure(Model):
    id: str = Field(min_length=1,max_length=100)
    description: str = Field(min_length=10,max_length=3000)
    technical_feasibility_basis: Basis
    reporting_step: Literal['envelope','recovery','systems'] | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Krok1/2/3 přílohy4; není-li zadán, lze jej odvodit pouze ze svázaných fyzikálních změn, nikoli odhadem z názvu.')


class RecommendedPackage(Model):
    """Reporting input; effects come from a combined calculated case."""
    source_basis: Basis
    measures: list[RecommendedMeasure] = Field(min_length=1,max_length=100)
    combined_case_key: Literal['retrofit','heat_pump','recommended_package']
    combined_case_input_sha256: str = Field(pattern='^[0-9a-f]{64}$')
    included_alternative_ids: list[str] = Field(default_factory=list,max_length=4)
    indoor_environment_and_cost_effectiveness_basis: Basis

    @model_validator(mode='after')
    def unique_measures(self):
        if len({row.id for row in self.measures})!=len(self.measures):
            raise ValueError('Doporučená opatření mají duplicitní identifikátory.')
        if len(set(self.included_alternative_ids))!=len(self.included_alternative_ids):
            raise ValueError('Alternativy v souboru opatření mají duplicitní identifikátory.')
        return self


class SourcedReportingValue(Model):
    """Documentary scalar; never substitutes for an energy calculation."""
    value: float = Field(ge=0,le=1e9)
    source_basis: Basis


class ReportingDesignTemperatures(Model):
    source_basis: Basis
    zone_temperatures_c: dict[str, float] = Field(min_length=1, max_length=20)
    estimated: Literal[True]

    @model_validator(mode='after')
    def temperature_range(self):
        if any(not -50 <= value <= 60 for value in self.zone_temperatures_c.values()):
            raise ValueError('Návrhová teplota zóny je mimo podporovaný rozsah.')
        return self


class PhotovoltaicReportingFacts(Model):
    source_basis: Basis
    module_type: str | None = Field(default=None,min_length=1,max_length=200)
    module_count: int | None = Field(default=None,gt=0,le=1000000)
    effective_total_area_m2: float | None = Field(default=None,gt=0,le=1e7)
    module_efficiency: float | None = Field(default=None,gt=0,le=1)
    battery_type: str | None = Field(default=None,min_length=1,max_length=200)


class StratifiedDhwCoverage(Model):
    source_basis: Basis
    allocation_method: Literal['documented_external','closed_physical_draw'] = Field(
        default='documented_external',exclude_if=lambda v:v=='documented_external')
    allocation_basis: Basis | None = Field(default=None,exclude_if=lambda v:v is None)
    zone_id: str | None = Field(default=None,min_length=1,max_length=100,exclude_if=lambda v:v is None)
    store_result_sha256: str | None = Field(default=None,pattern='^[0-9a-f]{64}$',exclude_if=lambda v:v is None)
    primary_source_id: str = Field(min_length=1,max_length=100)
    supplemental_categories: dict[str, Literal['local_manual_combustion',
        'local_automatic_combustion', 'other_combined_fixed_row', 'other_combined_runtime_power', 'hourly_bivalent_heat_pump']]
    useful_heat_kwh_by_source: dict[str,float] | None = Field(default=None,exclude_if=lambda v:v is None)
    useful_heat_kwh_by_zone_and_source: dict[str,dict[str,float]] | None = Field(
        default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def sources(self):
        if not self.supplemental_categories or self.primary_source_id in self.supplemental_categories:
            raise ValueError('Rozdělení pokrytí vyžaduje oddělený hlavní a doložené doplňkové zdroje.')
        by_zone=self.useful_heat_kwh_by_zone_and_source
        single=self.useful_heat_kwh_by_source
        if self.allocation_method=='closed_physical_draw':
            if single is not None or by_zone is not None or self.allocation_basis is not None:
                raise ValueError('Fyzické rozdělení vyžaduje uzavřenou bilanci bez externích podílů.')
            return self
        if self.allocation_basis is None or self.store_result_sha256 is None:
            raise ValueError('Doložené rozdělení vyžaduje podklad a vazbu na výsledek zásobníku.')
        if self.zone_id is not None and single is not None and by_zone is None:
            rows=[single]
        elif self.zone_id is None and single is None and by_zone:
            rows=by_zone.values()
        else:
            raise ValueError('Zadejte jednu zónu s jejími podíly nebo samostatnou bilanci více zón.')
        ids={self.primary_source_id,*self.supplemental_categories}
        if any(row.keys()!=ids or any(not math.isfinite(v) or v<0 for v in row.values()) for row in rows):
            raise ValueError('Doložené rozdělení musí v každé zóně uvést právě všechny zdroje s nezáporným teplem.')
        return self


class CombinedStoreCoverage(Model):
    source_basis: Basis
    store_result_sha256: str = Field(pattern='^[0-9a-f]{64}$')
    useful_heat_kwh_by_zone_and_source: dict[str, dict[str, float]] = Field(min_length=1)

    @model_validator(mode='after')
    def nonnegative_heat(self):
        if any(not row or any(not math.isfinite(v) or v < 0 for v in row.values())
               for row in self.useful_heat_kwh_by_zone_and_source.values()):
            raise ValueError('Doložené pokrytí vyžaduje nezáporné konečné teplo každého zdroje.')
        return self


class CombinedStoreHeatingCoverage(CombinedStoreCoverage):
    chp_result_sha256: str | None = Field(default=None, pattern='^[0-9a-f]{64}$',
        exclude_if=lambda value: value is None)

    solar_result_sha256: str | None = Field(default=None, pattern='^[0-9a-f]{64}$',
        exclude_if=lambda value: value is None)


class TemplateFacts(Model):
    estimated_zone_design: ReportingDesignTemperatures | None = Field(default=None,exclude_if=lambda v:v is None)
    translucent_vertical_share_percent: SourcedReportingValue | None = None
    seasonal_recovery_efficiency_by_zone: dict[str,SourcedReportingValue] = Field(default_factory=dict)
    photovoltaic: PhotovoltaicReportingFacts | None = None
    dhw_distribution_storage_efficiency: SourcedReportingValue | None = None
    combined_store_heating_distribution_storage_efficiency: SourcedReportingValue | None = Field(
        default=None,exclude_if=lambda v:v is None)
    stratified_dhw_coverage: StratifiedDhwCoverage | None = Field(default=None,
        exclude_if=lambda value:value is None)

    combined_store_dhw_coverage: CombinedStoreCoverage | None = Field(
        default=None, exclude_if=lambda value: value is None)

    combined_store_heating_coverage: CombinedStoreHeatingCoverage | None = Field(
        default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def ranges(self):
        if self.translucent_vertical_share_percent and self.translucent_vertical_share_percent.value>100:
            raise ValueError('Podíl průsvitných konstrukcí musí být v procentech 0 až100.')
        if any(v.value>1 for v in self.seasonal_recovery_efficiency_by_zone.values()):
            raise ValueError('Sezonní účinnost ZZT musí být v rozsahu0 až1.')
        return self


class BuildingDocumentIdentity(Model):
    source_basis: Basis
    municipality: str = Field(min_length=1,max_length=200)
    municipality_part: str = Field(max_length=200)
    street: str = Field(max_length=200)
    postal_code: str | None = Field(default=None,pattern=r'^\d{3}\s?\d{2}$',exclude_if=lambda value:value is None,
        description='PSČ grafické části; chybějící hodnota dovoluje pracovní výstup, nikoli úplný klientský dokument.')
    house_number: str = Field(min_length=1,max_length=100)
    cadastral_territory: str = Field(min_length=1,max_length=200)
    parcel_numbers: list[str] = Field(min_length=1,max_length=100)
    predominant_use: str = Field(min_length=1,max_length=200)
    construction_period: str = Field(min_length=1,max_length=200)
    building_heritage_protected: bool
    territory_heritage_protected: bool
    building_description: str = Field(min_length=10,max_length=10000)
    external_conditioned_volume_m3: float = Field(gt=0,le=1e9)
    zone_reference_areas_m2: dict[str,float]
    part_of_project_documentation: bool
    project_documentation: dict[str,str] = Field(default_factory=dict,max_length=20)
    @model_validator(mode='after')
    def document_fields(self):
        import math
        if not self.zone_reference_areas_m2 or any(not math.isfinite(a) or a<0 for a in self.zone_reference_areas_m2.values()):
            raise ValueError('Plochy zón musejí být konečné, nezáporné a doložené ve vnějších rozměrech.')
        if self.part_of_project_documentation and not {'building_name','documentation_stage','developer','general_designer','responsible_designer','authorization_number'}<=self.project_documentation.keys():
            raise ValueError('PENB v projektové dokumentaci vyžaduje údaje o stavbě, stupni, stavebníkovi a projektantech podle části J.')
        if not self.part_of_project_documentation and self.project_documentation:
            raise ValueError('Údaje projektové dokumentace odporují výslovně zadanému stavu, že průkaz není její součástí.')
        return self


class DocumentData(BuildingDocumentIdentity):
    implementation_information_sources: list[Basis] = Field(default_factory=list,max_length=20,exclude_if=lambda value:not value,
        description='§9(2)(i): doložené zdroje informací k realizaci, nákladům a financování navržených opatření; nepřidávají se odhadované investice.')
    recommended_package: RecommendedPackage | None = Field(default=None,exclude_if=lambda value:value is None,
        description='§8: doložená opatření a odkaz na vlastní společný přepočet; nejedná se o schválení použitých metod ani součet samostatných úspor.')
    template_facts: TemplateFacts | None = Field(default=None,exclude_if=lambda value:value is None,
        description='Doložené doplňující vykazovací údaje přílohy4; neudělují přijetí fyzikálního výpočtu ani vzhledu PDF.')
    enex_export: penb_enex.Metadata | None = None
    equipment_metadata: EquipmentMetadata | None = Field(default=None,
        description='Source-bound reporting-only nameplate data for protocol G. Exact active branch/source/zone bindings are validated against Assessment; these values never replace physical calculation inputs.')

def enex_status():
    from . import penb_energie_live
    native_manifest=None
    if (penb_energie_live.BASE/'manifest.json').exists():
        native_manifest, _=penb_energie_live.verified()
    sample='run-001/Demo LT 2026_DataProENEX.xml'
    return dict(checked_on='2026-10-31',portal=ENEX,access='specialist_authorization_number_and_password',
        public_current_xsd_found=False,official_import_test_available=False,xml_adapter_implemented=True,
        automated_submission=False,can_submit=False,
        export=penb_enex.contract(),development_blocking=False,verification_status='active_export_implementation',
        deferred_scope='authenticated_portal_submission_only',
        portal_submission='TODO_deferred_by_user',
        availability_scope='source_evidence_when_this_status_was_created',
        current_vendor_example=dict(available=native_manifest is not None,observed_on='2026-10-21',program='Energie2026.0LT',root_element='penb',sha256=native_manifest['files'][sample] if native_manifest else None,schema_verified=False,import_verified=False),
        evidence=[dict(url=ENEX,finding='Veřejná vstupní stránka požaduje číslo oprávnění a heslo; veřejné API ani aktuální XSD zde nebylo zpřístupněno.'),
            dict(url='https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/nzu/story-174',
                finding='Primární dokumentace výrobce potvrzuje import XML a obdržení XSD od MPO dne 9.12.2021; neobsahuje aktuální veřejné schéma pro rok 2026.')],
        reason='Lokální XML používá pozorovanou strukturu Energie2026LT a DEKSOFT8.1.4; pouze odeslání do portálu je odložené, kontrola úplnosti a oficiálního formátu zůstává aktivní.',
        proposed_resolution='Doplnit zdrojové mapování soustav a jmenovitých údajů a získat aktuální oficiální XSD/číselníky; odeslání vynechat, protože nemáme přístup do ENEX.',
        acceptance_criteria='Oficiální schéma i autorizovaný zkušební import zachovají hodnoty protokolu; přijetí XML se nepovažuje za validaci výpočtové metody.')


def protocol_enex_snapshot(result):
    """Replay generation-time metadata without requiring vendor test files.

    These are discovery observations, not physical calculation operands. The
    replay archive authenticates their bytes; neither a snapshot nor a missing
    local fixture can grant submission, schema approval or legal issuance.
    """
    snapshot=result.get('protocol',{}).get('enex')
    if snapshot is None:return enex_status()
    if not isinstance(snapshot,dict):raise ValueError('Neplatný uložený stav předání ENEX.')
    if any(snapshot.get(k) is not False for k in ['public_current_xsd_found','official_import_test_available','automated_submission','can_submit']):
        raise ValueError('Uložený pracovní podklad nesmí přisoudit neověřené oprávnění ENEX.')
    if snapshot.get('xml_adapter_implemented') not in [True,False]:
        raise ValueError('Chybí stav lokálního exportéru ENEX.')
    if snapshot.get('xml_adapter_implemented') is True:
        export=snapshot.get('export',{})
        if export.get('version') not in (*penb_enex.REPORTING_VERSIONS,'enex-observed-energie2026-draft-1') or any(export.get(k) is not False for k in
                ['xsd_validation_performed','official_import_test_performed','official_codebook_verified','can_submit','can_issue']):
            raise ValueError('Pracovní export nesmí přisoudit neověřenou validaci ENEX.')
    sample=snapshot.get('current_vendor_example',{})
    if sample.get('schema_verified') is not False or sample.get('import_verified') is not False:
        raise ValueError('Lokální vzorek nepotvrzuje normovou správnost ani přijetí ENEX.')
    if sample.get('available') and not re.fullmatch('[0-9a-f]{64}',str(sample.get('sha256',''))):
        raise ValueError('Uložený doklad vzorku XML nemá platný otisk.')
    return deepcopy(snapshot)


def thermal_preheater_summary(record):
    """Presentation of current norm ports; never a second source calculation."""
    from .penb_thermal_store_project import digest
    spec=record['specification'];store=spec['store'];heater=spec['heater']
    totals=record['totals'];calculation=record['calculation']
    actual=record.get('actual_dhw_l');virtual=record.get('residual_virtual_dhw_l')
    volume_summary=lambda values:({z:math.fsum(row) for z,row in values.items()} if values is not None else None)
    return dict(method=record['method'],zone_id=spec['zone_id'],source_review=record['source_review'],
        source_input_sha256=record['source_input_sha256'],volume_l=store['volume_l'],
        water_heat_capacity_kwh_per_k=calculation['capacity_kwh_per_k'],
        heater_ac_power_kw=spec['heater_ac_power_kw'],heater_thermal_power_kw=heater['thermal_power_kw'],
        heater_on_c=heater['on_c'],heater_off_c=heater['off_c'],
        electricity_to_heat_efficiency=spec['electricity_to_heat_efficiency'],
        heat_loss_w_k=store['heat_loss_w_k'],connection_factor=store['connection_factor'],
        additional_connection_loss_w_k=store['additional_connection_loss_w_k'],
        recoverable_fraction=store['recoverable_fraction'],loss_basis=deepcopy(store['loss_basis']),
        annual_heater_ac_input_kwh=totals['heater_ac_kwh'],
        annual_heater_thermal_input_kwh=totals['heater_input_heat_kwh'],
        annual_useful_preheat_kwh=totals['preheat_delivered_kwh'],
        annual_remaining_useful_dhw_kwh=totals['remaining_dhw_useful_kwh'],
        annual_signed_water_to_room_kwh=totals['preheat_signed_loss_kwh'],
        annual_recoverable_to_room_kwh=totals['recoverable_to_room_kwh'],
        annual_room_to_water_gain_kwh=totals['ambient_heat_gain_kwh'],
        initial_temperature_c=calculation['initial_temperature_c'],
        final_temperature_c=calculation['final_temperature_c'],
        state_boundary=calculation['state_solver']['boundary'],
        actual_dhw_annual_l_by_zone=volume_summary(actual),
        residual_virtual_dhw_annual_l_by_zone=volume_summary(virtual),
        actual_dhw_profile_sha256=digest(actual) if actual is not None else None,
        residual_virtual_dhw_profile_sha256=digest(virtual) if virtual is not None else None,
        actual_water_profiles_unchanged=record.get('actual_water_profiles_unchanged',False),
        residual_virtual_litres_are_not_actual_water_consumption=True,
        signed_room_heat_is_internal_transfer_not_PV_generation=True,
        useful_preheat_is_not_a_PV_origin_energy_meter=True,
        calculation_accepted_by_summary=False,can_issue=False)


def _monthly_graphical_data(result, delivered_by_carrier):
    import math
    from .penb_normative import CZ_CLASS_LIMITS, classify

    scales = {'nonrenewable_primary': 'nonrenewable_primary', 'delivered': 'delivered',
              'mean_u': 'mean_u', 'heating': 'heating_cooling', 'cooling': 'heating_cooling',
              'ventilation': 'lighting_ventilation', 'humidity': 'dhw_humidity',
              'dhw': 'dhw_humidity', 'lighting': 'lighting_ventilation'}
    actual_delivery = result['actual']['delivered_energy']
    reference_case = result['references']['classification']
    reference_delivery = reference_case['building']['delivered_energy']
    native_values = {
        'delivered': (actual_delivery['annual_delivered_kwh'], reference_delivery['annual_delivered_kwh']),
        'nonrenewable_primary': (actual_delivery['annual_nonrenewable_primary_kwh'],
                                 reference_case['primary']['nonrenewable_primary_reference_kwh']),
    }
    for service in ('heating', 'cooling', 'ventilation', 'humidity', 'dhw', 'lighting'):
        native_values[service] = tuple(math.fsum(delivery['annual_carrier_kwh_by_service'].get(service, {}).values())
                                       for delivery in (actual_delivery, reference_delivery))
    classified = {}
    for name, scale in scales.items():
        row = result['indicators'].get(name)
        suffix = 'w_m2k' if name == 'mean_u' else 'kwh_m2a'
        unit = 'W/(m²·K)' if name == 'mean_u' else 'kWh/(m²·rok)'
        if row is None:
            classified[name] = dict(unit=unit, status='not_calculated')
            continue
        actual, reference = row['actual_'+suffix], row['reference_'+suffix]
        unscaled = native_values.get(name, (actual, reference))
        divisor = 1. if name == 'mean_u' else result['energy_reference_area_m2']
        if any(not math.isclose(value, raw/divisor, rel_tol=1e-10, abs_tol=1e-8)
               for value, raw in zip((actual, reference), unscaled)):
            raise ValueError('Měsíční ukazatel neodpovídá roční bilanci: '+name)
        classification = classify(scale, *unscaled)
        if classification['energy_class'] != row['energy_class']:
            raise ValueError('Třída měsíčního ukazatele neodpovídá klasifikační referenci: '+name)
        limits = ({chr(ord('A')+i): reference*factor for i, factor in enumerate(CZ_CLASS_LIMITS[scale])}
                  if reference else None)
        classified[name] = dict(unit=unit, actual=actual, classification_reference=reference,
            energy_class=classification['energy_class'], upper_bounds_A_to_F=limits,
            status='classified' if limits is not None else 'zero_reference')
    total = result['actual']['delivered_energy']['annual_delivered_kwh']
    totals = {carrier: math.fsum(uses.values()) for carrier, uses in delivered_by_carrier.items()}
    if not math.isclose(math.fsum(totals.values()), total, rel_tol=1e-10, abs_tol=1e-8):
        raise ValueError('Měsíční členění po energonositelích neodpovídá celkové dodané energii.')
    return dict(energy_reference_area_m2=result['energy_reference_area_m2'],
        classification_indicators=classified, annual_delivered_kwh=total,
        heating_need_kwh_m2a=result['actual']['annual_heating_need_kwh']/result['energy_reference_area_m2'],
        delivered_by_carrier={carrier: dict(annual_kwh=kwh, share_percent=100*kwh/total if total else None)
                              for carrier,kwh in totals.items()},
        source_basis='264/2020 Sb. § 8 odst. 5 a 6, přílohy č. 2 a 4',
        complete_graphical_document=False)


def _monthly_gain_operands(monthly_zones):
    """Summarize the signed inputs to the monthly utilization calculation."""
    fields = ('solar_kwh', 'sky_loss_kwh', 'declared_internal_kwh', 'lighting_internal_kwh',
              'recoverable_dhw_internal_gain_kwh', 'recoverable_heating_pump_gain_kwh',
              'recoverable_heating_pipe_gain_kwh')
    solar_gain = 'recoverable_solar_system_gain_kwh'
    return {
        role: {zone_id: {
            **{field: math.fsum(row.get(field, 0.) for row in months) for field in fields},
            **({solar_gain: math.fsum(row.get(solar_gain, 0.) for row in months)}
               if any(solar_gain in row for row in months) else {}),
            'monthly_gain_balance_checked': all(math.isclose(
                math.fsum(row.get(field, 0.) for field in (*fields, solar_gain) if field != 'sky_loss_kwh')
                - row['sky_loss_kwh'], row['gains_kwh'], rel_tol=1e-10, abs_tol=1e-8)
                for row in months),
        } for zone_id, months in zones.items()}
        for role, zones in monthly_zones.items()
    }


def _monthly_utilized_gain_sources(months):
    """Apply the already calculated monthly utilization factor to each signed operand."""
    rows = []
    for month in months:
        if (states := month.get('occupancy_states')) is not None:
            parts = [(state['fraction'], _monthly_utilized_gain_sources([state['balance']])[0])
                     for state in states]
            values = {key: math.fsum(fraction*part['utilized_kwh'][key] for fraction,part in parts)
                      for key in parts[0][1]['utilized_kwh']}
            rows.append(dict(month=month['month'], utilized_kwh=values,
                source_split_available=all(part['source_split_available'] for _,part in parts),
                reconciled=math.isclose(math.fsum(values.values()), month['utilized_net_gains_kwh'],
                                        rel_tol=1e-10, abs_tol=1e-8)))
            continue
        if (modes := month.get('occupancy_modes')) is not None:
            fraction = modes['unoccupied_fraction']
            occupied, empty = (_monthly_utilized_gain_sources([modes[key]])[0]
                               for key in ('occupied', 'unoccupied'))
            values = {key: math.fsum(((1.-fraction)*value, fraction*empty['utilized_kwh'][key]))
                      for key,value in occupied['utilized_kwh'].items()}
            rows.append(dict(month=month['month'], utilized_kwh=values,
                source_split_available=(fraction == 1. or occupied['source_split_available'])
                and empty['source_split_available'],
                reconciled=math.isclose(math.fsum(values.values()), month['utilized_net_gains_kwh'],
                                        rel_tol=1e-10, abs_tol=1e-8)))
            continue
        people = month.get('declared_people_kwh', 0.)
        equipment = month.get('declared_lighting_and_equipment_kwh', 0.)
        gross = dict(window_solar=month['window_solar_kwh'],
            opaque_solar=month['solar_kwh']-month['window_solar_kwh'],
            sky=-month['sky_loss_kwh'], people=people,
            lighting_and_equipment=equipment+month['lighting_internal_kwh'],
            recovered_system_heat=math.fsum(month.get(key, 0.) for key in (
                'recoverable_dhw_internal_gain_kwh', 'recoverable_heating_pump_gain_kwh',
                'recoverable_heating_pipe_gain_kwh', 'recoverable_solar_system_gain_kwh')),
            unclassified_internal=month['declared_internal_kwh']-math.fsum((people,equipment)))
        utilized = {key: value*month['gain_utilization'] for key,value in gross.items()}
        rows.append(dict(month=month['month'], utilized_kwh=utilized,
            source_split_available=('declared_people_kwh' in month or month['declared_internal_kwh'] == 0.),
            reconciled=math.isclose(math.fsum(utilized.values()), month['utilized_net_gains_kwh'],
                                    rel_tol=1e-10, abs_tol=1e-8)))
    return rows


def _monthly_heating_flow_summary(zones):
    fields = ('outdoor_transmission_kwh', 'ground_transmission_kwh', 'interzone_transmission_kwh',
              'ventilation_kwh', 'losses_kwh', 'utilized_net_gains_kwh',
              'zero_floor_adjustment_kwh', 'heating_cutoff_adjustment_kwh', 'heating_need_kwh')

    def closes(row):
        losses = math.fsum(row.get(key, 0.) for key in fields[:4])
        demand = math.fsum((losses, -row['utilized_net_gains_kwh'],
                            row['zero_floor_adjustment_kwh'], -row['heating_cutoff_adjustment_kwh']))
        return (math.isclose(losses, row['losses_kwh'], rel_tol=1e-10, abs_tol=1e-8)
                and math.isclose(demand, row['heating_need_kwh'], rel_tol=1e-10, abs_tol=1e-8))

    annual_by_zone = {zone_id: {key: math.fsum(row.get(key, 0.) for row in months) for key in fields}
                      for zone_id, months in zones.items()}
    annual_building = {key: math.fsum(zone[key] for zone in annual_by_zone.values()) for key in fields}
    coupled = any('interzone_calculation_to_mean_correction_kwh' in row
                  for months in zones.values() for row in months)
    correction = math.fsum(row.get('interzone_calculation_to_mean_correction_kwh', 0.)
                           for months in zones.values() for row in months) if coupled else 0.
    return dict(annual_by_zone=annual_by_zone, annual_building=annual_building,
        monthly_balances_checked=all(closes(row) for months in zones.values() for row in months),
        annual_building_balance_checked=closes(annual_building) and math.isclose(
            annual_building['interzone_transmission_kwh'], correction, abs_tol=1e-5 if coupled else 1e-8),
        **(dict(annex_d_calculation_to_mean_interzone_correction_kwh=correction,
                physical_interzone_transmission_kwh=annual_building['interzone_transmission_kwh']-correction)
           if coupled else {}))


def _monthly_section_e_working(protocol):
    """Map documented categories and retain the signed terms outside those categories."""
    months = [row for zone in protocol['monthly_thermal_balance_by_zone']['actual'].values() for row in zone]
    utilized = [row for zone in protocol['utilized_gain_sources_by_case_and_zone']['actual'].values()
                for row in zone]
    flow = protocol['heating_flow_by_case']['actual']['annual_building']
    losses = dict(envelope=math.fsum((flow['outdoor_transmission_kwh'], flow['ground_transmission_kwh'])),
                  ventilation=math.fsum(value for row in months
                      for value in (row['mechanical_ventilation_kwh'], row.get('natural_ventilation_kwh', 0.))),
                  infiltration=math.fsum(row['infiltration_kwh'] for row in months))
    losses['total'] = math.fsum(losses.values())
    split_available = all(row['source_split_available'] for row in utilized)
    sources = {key: math.fsum(row['utilized_kwh'][key] for row in utilized)
               for key in ('window_solar', 'people', 'lighting_and_equipment', 'recovered_system_heat',
                           'opaque_solar', 'sky', 'unclassified_internal')}
    reported_gains = dict(solar=sources['window_solar'],
        people=sources['people'] if split_available else None,
        lighting_technology=math.fsum((sources['lighting_and_equipment'], sources['recovered_system_heat']))
        if split_available else None)
    adjustments = dict(opaque_solar_kwh=sources['opaque_solar'], sky_kwh=sources['sky'],
        unclassified_internal_kwh=sources['unclassified_internal'],
        interzone_transmission_kwh=flow['interzone_transmission_kwh'],
        zero_floor_adjustment_kwh=flow['zero_floor_adjustment_kwh'],
        heating_cutoff_adjustment_kwh=flow['heating_cutoff_adjustment_kwh'])
    need = flow['heating_need_kwh']
    reconstructed = math.fsum((losses['total'], -math.fsum(sources.values()),
        adjustments['interzone_transmission_kwh'], adjustments['zero_floor_adjustment_kwh'],
        -adjustments['heating_cutoff_adjustment_kwh']))
    return dict(losses_kwh=losses, known_useful_gains_kwh=reported_gains,
        signed_adjustments=adjustments, heating_need_kwh=need,
        heating_need_kwh_m2=need/protocol['energy_reference_area_m2'],
        reconciled=math.isclose(need, reconstructed, rel_tol=1e-10, abs_tol=1e-8),
        formal_attribution_accepted=False)


def _monthly_service_transfer(zone, service, heating_transfer, dhw_pumps=None, dhw_components=()):
    if service == 'heating' and heating_transfer is not None:
        monthly_need = [row['heating_need_kwh'] for row in zone['monthly']]
        need = math.fsum(monthly_need)
        emission_loss = math.fsum(heating_transfer['emission_loss_kwh'])
        distribution_loss = math.fsum(heating_transfer['distribution_loss_kwh'])
        pump_heat = math.fsum(heating_transfer.get('pump_heat_used_kwh', ()))
        generator_need = math.fsum(heating_transfer['generator_output_required_kwh'])
        distribution_input = math.fsum((need, emission_loss, distribution_loss))
        return dict(useful_heat_kwh=need, emission_loss_kwh=emission_loss,
            distribution_loss_kwh=distribution_loss, applied_pump_heat_kwh=pump_heat,
            generator_output_required_kwh=generator_need,
            declared_emission_efficiency=heating_transfer['emission_efficiency'],
            declared_distribution_efficiency=heating_transfer['distribution_efficiency'],
            distribution_method=heating_transfer['distribution_method'],
            calculated_annual_distribution_ratio=(need+emission_loss)/distribution_input if distribution_input else None,
            source_basis=heating_transfer['source_basis'],
            reconciled=_monthly_transfer_conserved(
                (monthly_need, heating_transfer['emission_loss_kwh'], heating_transfer['distribution_loss_kwh']),
                (heating_transfer.get('pump_heat_used_kwh', [0.]*12),
                 heating_transfer['generator_output_required_kwh']))
                and _monthly_heating_pump_mode_balance(zone['monthly'], heating_transfer))
    if service == 'dhw' and (water := zone.get('dhw_thermal_operands')) is not None:
        useful = math.fsum(water['useful_draw_kwh'])
        loss = math.fsum(water['gross_loss_kwh'])
        trace = math.fsum(water.get('electric_trace_kwh', ()))
        pump = math.fsum(water.get('pump_heat_to_water_kwh', ()))
        required = math.fsum(water['generator_need_kwh'])
        return dict(useful_heat_kwh=useful, gross_storage_and_distribution_loss_kwh=loss,
            electric_trace_kwh=trace, applied_pump_heat_kwh=pump,
            generator_output_required_kwh=required,
            reconciled=_monthly_transfer_conserved(
                (water['useful_draw_kwh'], water['gross_loss_kwh']),
                (water.get('electric_trace_kwh', [0.]*12), water.get('pump_heat_to_water_kwh', [0.]*12),
                 water['generator_need_kwh']))
                and _monthly_dhw_pump_mode_balance(zone, water, dhw_pumps, dhw_components)
                and _monthly_documented_dhw_losses(zone, water))
    return None


def _monthly_transfer_conserved(inflows, outflows):
    """Check each interval so opposite month errors cannot mask each other."""
    series = inflows+outflows
    return (all(len(values) == 12 and all(math.isfinite(value) and value >= 0. for value in values)
                for values in series)
            and all(math.isclose(math.fsum(incoming), math.fsum(outgoing), rel_tol=1e-10, abs_tol=1e-8)
                    for incoming, outgoing in zip(zip(*inflows), zip(*outflows))))


def _monthly_documented_dhw_losses(zone, water):
    """Reconcile the documented actual loss input even without a pump."""
    declared = ((zone.get('service_inputs') or {}).get('dhw') or {}).get(
        'documented_full_month_loss_modes', {})
    reported = water.get('documented_full_month_loss_modes', {})
    declared = {str(month): values for month, values in declared.items()}
    if declared != {str(month): values for month, values in reported.items()}:
        return False
    try:
        for month, values in declared.items():
            index = int(month)-1
            if not 0 <= index < 12:
                return False
            vacant = _monthly_vacant_fraction(zone['monthly'][index])
            if vacant is None:
                return False
            for field in ('gross_loss_kwh', 'electric_trace_kwh'):
                occupied, unoccupied = (values[mode][field] for mode in ('occupied', 'unoccupied'))
                combined = math.fsum(((1.-vacant)*occupied, vacant*unoccupied))
                if not math.isclose(combined, water[field][index], rel_tol=1e-10, abs_tol=1e-8):
                    return False
    except (KeyError, ValueError, TypeError, IndexError):
        return False
    return True


def _monthly_vacant_fraction(row):
    if states := row.get('occupancy_states'):
        return math.fsum(state['fraction'] for state in states if state['unoccupied'])
    if modes := row.get('occupancy_modes'):
        return modes['unoccupied_fraction']
    return None


def _monthly_heating_pump_mode_balance(monthly, transfer):
    """Reconcile useful heat, available pump heat and generator output per state."""
    mode_balance = {str(month): rows for month, rows in
                    transfer.get('pump_occupancy_mode_thermal_balance', {}).items()}
    used = transfer.get('pump_heat_used_kwh', [0.]*12)
    unused = transfer.get('pump_heat_unused_kwh', [0.]*12)
    checked = set()

    def close(left, right):
        return math.isclose(left, right, rel_tol=1e-10, abs_tol=1e-8)

    try:
        for index, month in enumerate(monthly):
            states = month.get('occupancy_states')
            if states is None and (modes := month.get('occupancy_modes')) is not None:
                vacant = modes['unoccupied_fraction']
                states = [dict(fraction=1.-vacant, unoccupied=False, balance=modes['occupied']),
                          dict(fraction=vacant, unoccupied=True, balance=modes['unoccupied'])]
            if states is None or not (used[index] or unused[index]):
                continue
            key = str(month['month'])
            checked.add(key)
            rows = mode_balance[key]
            totals = dict(useful_heat_kwh=month['heating_need_kwh'],
                          emission_loss_kwh=transfer['emission_loss_kwh'][index],
                          distribution_loss_kwh=transfer['distribution_loss_kwh'][index],
                          pump_heat_used_kwh=used[index], pump_heat_unused_kwh=unused[index],
                          generator_need_kwh=transfer['generator_output_required_kwh'][index])
            active = [state for state in states if state['fraction'] > 0.]
            if len(rows) != len(active) or not close(math.fsum(row['weight'] for row in rows), 1.):
                return False
            for row, state in zip(rows, active, strict=True):
                need = math.fsum(row[field] for field in
                                 ('useful_heat_kwh', 'emission_loss_kwh', 'distribution_loss_kwh'))
                available = row['pump_heat_to_water_kwh']
                applied = row['pump_heat_used_kwh']
                if (row['unoccupied'] != state['unoccupied'] or not close(row['weight'], state['fraction'])
                        or any(not math.isfinite(row[field]) or row[field] < 0. for field in totals)
                        or not math.isfinite(available) or available < 0.
                        or not close(row['useful_heat_kwh'], state['balance']['heating_need_kwh'])
                        or not close(applied, min(need, available))
                        or not close(row['pump_heat_unused_kwh'], available-applied)
                        or not close(row['generator_need_kwh'], need-applied)):
                    return False
            if any(not close(math.fsum(row['weight']*row[field] for row in rows), value)
                   for field, value in totals.items()):
                return False
    except (KeyError, ValueError, TypeError, IndexError):
        return False
    return checked == mode_balance.keys()


def _monthly_dhw_pump_mode_balance(zone, water, pumps, components):
    """Check mode balances and their weighted projection to monthly TV."""
    energy_fields = ('useful_draw_kwh', 'gross_loss_kwh', 'electric_trace_kwh',
                     'pump_heat_to_water_kwh', 'generator_need_kwh')

    def close(left, right):
        return math.isclose(left, right, rel_tol=1e-10, abs_tol=1e-8)

    try:
        mode_balance = water.get('pump_occupancy_mode_thermal_balance') or {}
        devices = (pumps or {}).get('devices', ())
        required_months = {str(month)
                           for device in devices
                           if device['input']['to_water_fraction'] > 0.
                           for month in device['input'].get('unoccupied_full_month_operation', {})}
        source = ((zone.get('service_inputs') or {}).get('dhw') or {})
        vacant_draws = {str(month): litres for month, litres in source.get('unoccupied_full_month_drawn_l', {}).items()}
        loss_modes = {str(month): row for key in ('documented_full_month_loss_modes', 'reference_full_month_loss_modes')
                      for month, row in water.get(key, {}).items()}
        for index, row in enumerate(zone['monthly']):
            month = str(row.get('month', index+1))
            fraction = _monthly_vacant_fraction(row)
            if not fraction or fraction >= 1. or not water.get('pump_heat_to_water_kwh', [0.]*12)[index]:
                continue
            losses = loss_modes.get(month)
            if (month in vacant_draws and vacant_draws[month] != source['drawn_l'][index]
                    or losses is not None and any(losses['occupied'][key] != losses['unoccupied'][key]
                                                  for key in ('gross_loss_kwh', 'electric_trace_kwh'))
                    or any(str(component_month) == month and values['occupied_kwh'] != values['unoccupied_kwh']
                           for component in components
                           for component_month, values in component.get('occupancy_mode_loss', {}).items())):
                required_months.add(month)
        if {str(month) for month in mode_balance} != required_months:
            return False
        for month, modes in mode_balance.items():
            index = int(month)-1
            if not 0 <= index < 12 or not modes or set(modes) - {'occupied', 'unoccupied'}:
                return False
            rows = tuple(modes.values())
            if not close(math.fsum(row['weight'] for row in rows), 1.):
                return False
            vacant = _monthly_vacant_fraction(zone['monthly'][index])
            if vacant is None or set(modes) != ({'occupied', 'unoccupied'} if vacant < 1. else {'unoccupied'}):
                return False
            if not close(modes['unoccupied']['weight'], vacant):
                return False
            for name, row in modes.items():
                occupied_draw = source['drawn_l'][index]
                draw = vacant_draws.get(str(month), occupied_draw) if name == 'unoccupied' else occupied_draw
                pump_heat = math.fsum(
                    device['input']['to_water_fraction'] * next(
                        (values[name+'_kwh'] for key, values in device.get('occupancy_mode_electricity', {}).items()
                         if str(key) == str(month)), device['electricity_kwh'][index])
                    for device in devices)
                resolved = loss_modes.get(str(month))
                if (not 0. < row['weight'] <= 1.
                        or any(not math.isfinite(row[key]) or row[key] < 0. for key in energy_fields)
                        or not close(row['useful_draw_kwh'], draw*4.18*source['temperature_lift_k']/3600)
                        or not close(row['pump_heat_to_water_kwh'], pump_heat)
                        or (resolved is not None and any(not close(row[key], resolved[name][key])
                                                       for key in ('gross_loss_kwh', 'electric_trace_kwh')))
                        or not close(row['useful_draw_kwh']+row['gross_loss_kwh'],
                                     row['electric_trace_kwh']+row['pump_heat_to_water_kwh']+row['generator_need_kwh'])):
                    return False
            for key in energy_fields:
                monthly = water.get(key, [0.]*12) if key == 'electric_trace_kwh' else water[key]
                if not close(math.fsum(row['weight']*row[key] for row in rows), monthly[index]):
                    return False
    except (KeyError, ValueError, TypeError, IndexError):
        return False
    return True


def _monthly_shared_source_balance(shared):
    if shared is None:
        return True
    required = shared.get('generator_output_required_kwh_by_service')
    sources = shared['sources']
    if not required or not sources:
        return False
    annual_fields = {'generator_output_kwh': 'useful_output_kwh', 'carrier_input_kwh': 'carrier_input_kwh',
                     'ambient_input_kwh': 'ambient_input_kwh', 'auxiliary_kwh': 'auxiliary_kwh',
                     'active_hours': 'active_hours'}

    def close(left, right):
        return math.isclose(left, right, rel_tol=1e-10, abs_tol=1e-8)

    for source in sources:
        budgets = source.get('period_available_hours', ())
        if len(budgets) != 12 or not close(math.fsum(budgets), source['available_hours']):
            return False
        runtimes = []
        for service in required:
            row = source['services'][service]
            flows = row.get('period_flows', {})
            if any(len(flows.get(period, ())) != 12 or not close(math.fsum(flows[period]), row[annual])
                   for period, annual in annual_fields.items()):
                return False
            efficiency = (source.get('monthly_availability') or {}).get(service+'_efficiency')
            if efficiency is not None:
                from .penb_fuel_basis import to_net

                basis = row.get('performance_basis')
                maximum_efficiency = 1.2 if basis == 'net_calorific_value' else 1.
                if (not isinstance(efficiency, list) or efficiency != row.get('performance')
                        or len(efficiency) != 12 or any(type(eta) not in (int, float)
                            or not 0. < eta <= maximum_efficiency for eta in efficiency)):
                    return False
                declared_audit = row.get('fuel_basis_audit') or {}
                try:
                    input_on_declared_basis = [heat/eta for heat, eta in zip(
                        flows['generator_output_kwh'], efficiency, strict=True)]
                    net, fresh_audit = to_net(input_on_declared_basis, basis, declared_audit.get('fuel_hhv_lhv_ratio'))
                    audit_matches = all(close(declared_audit[key], fresh_audit[key])
                                        for key in ('conversion_factor', 'input_kwh', 'output_kwh'))
                except (KeyError, TypeError, ValueError):
                    return False
                if (not audit_matches or declared_audit.get('input_basis') != basis
                        or declared_audit.get('output_basis') != 'net_calorific_value'
                        or any(not close(used, expected) for used, expected in zip(
                            flows['carrier_input_kwh'], net, strict=True))):
                    return False
            runtimes.append(flows['active_hours'])
        if any(math.fsum(hours) > budget + 1e-8 for hours, budget in zip(zip(*runtimes), budgets)):
            return False

    for service, demand in required.items():
        outputs = [source['services'][service]['period_flows']['generator_output_kwh'] for source in sources]
        if len(demand) != 12 or any(not close(math.fsum(values), target)
                                    for values, target in zip(zip(*outputs), demand)):
            return False
    if (owners := shared.get('service_zones')) is not None:
        by_zone = shared.get('generator_output_required_kwh_by_zone_and_service') or {}
        if owners.keys() != required.keys() or by_zone.keys() != required.keys():
            return False
        for use, zone_ids in owners.items():
            values = by_zone[use]
            if (set(zone_ids) != values.keys() or any(len(series) != 12 for series in values.values())
                    or any(not close(math.fsum(series[i] for series in values.values()), target)
                           for i,target in enumerate(required[use]))):
                return False
    allocation = shared.get('generation_auxiliary_allocation')
    if allocation is not None:
        from .penb_monthly_balance import MonthlyGenerationAuxiliaryAllocation, generation_auxiliary_allocation
        try:
            specification = MonthlyGenerationAuxiliaryAllocation.model_validate(allocation['input'])
            if generation_auxiliary_allocation(sources, specification) != allocation:
                return False
        except (KeyError, ValueError, TypeError, IndexError):
            return False
    return True


def _monthly_system_schedule(case, solar_source_binding=None):
    """Use the post-allocation energy ledger, including shared generation."""
    from collections import defaultdict

    totals = defaultdict(list)
    auxiliaries = defaultdict(list)
    shared = case.get('shared_supply_audit')
    shared_owners = shared.get('service_zones') if shared is not None else {}
    dhw_audit = case.get('dhw_loss_recovery_audit') or {}
    dhw_pumps_by_owner = dhw_audit.get('pumps_by_owner', {})
    dhw_components_by_owner = dhw_audit.get('physical_components_by_owner', {})
    rows = []
    for zone_id, zone in case['zones'].items():
        inputs = zone['service_inputs']
        delivery = zone['delivered_energy']
        shared_heating = shared is not None and (shared_owners is None or zone_id in shared_owners['heating'])
        heating_transfer = (shared['heating_transfer_by_zone'].get(zone_id)
                            if shared_heating else zone.get('heating_thermal_operands'))
        for service, carriers in delivery['annual_carrier_kwh_by_service'].items():
            auxiliary = delivery['annual_auxiliary_kwh_by_service'].get(service, 0.)
            shared_generation = shared is not None and service in {'heating','dhw'} and (
                shared_owners is None or zone_id in shared_owners[service])
            if service == 'heating':
                source = inputs['heating'] if not shared_generation else None
            elif service == 'dhw':
                source = inputs['dhw']['supply'] if inputs['dhw'] and not shared_generation else None
            elif service == 'ventilation':
                source = (zone.get('fan_electricity') or {}).get('fan_inputs')
            else:
                source = inputs['lighting']
            if source is not None or any(carriers.values()) or auxiliary:
                rows.append(dict(zone_id=zone_id, service=service, source_inputs=source,
                    shared_generation=shared_generation,
                    annual_carrier_kwh=carriers, annual_auxiliary_kwh=auxiliary,
                    thermal_transfer=_monthly_service_transfer(zone, service, heating_transfer,
                        dhw_pumps_by_owner.get(zone_id), dhw_components_by_owner.get(zone_id, ()))))
            for carrier, energy in carriers.items():
                totals[service, carrier].append(energy)
            auxiliaries[service].append(auxiliary)
    expected = case['delivered_energy']
    expected_carriers = {(service, carrier): value
                         for service, carriers in expected['annual_carrier_kwh_by_service'].items()
                         for carrier, value in carriers.items()}
    expected_aux = expected['annual_auxiliary_kwh_by_service']

    def reconcile(grouped, reported):
        return all(math.isclose(math.fsum(grouped.get(key, ())), reported.get(key, 0.),
                                rel_tol=1e-10, abs_tol=1e-8)
                   for key in grouped.keys() | reported.keys())

    allocation = shared.get('generation_auxiliary_allocation') if shared is not None else None
    solar = case.get('solar_thermal_audit')
    tested_solar = case.get('solar_thermal_method1_audit')
    tested_declared = (solar_source_binding or {}).get('source_field') == 'solar_thermal_method1'
    solar_fields = {}
    if tested_solar is not None or tested_declared:
        verified = (tested_solar is not None and solar is None
                    and _monthly_tested_solar_matches(case, tested_solar, solar_source_binding))
        solar_fields = dict(solar_thermal=tested_solar, solar_thermal_method='tested_system_method1',
                            monthly_solar_thermal_balance_checked=verified)
        if verified and tested_solar.get('served_zone_ids'):
            fields = _monthly_solar_zonal_port_fields(tested_solar['method1']['layout'] == 'PAR',
                'backup_pipe_loss_basis' in tested_solar, tested_solar.keys())
            solar_fields['solar_thermal_by_zone'] = _monthly_solar_annual_by_zone(
                case, tested_solar['served_zone_ids'], {'dhw'}, fields)
    elif solar is not None:
        verified = _monthly_solar_thermal_matches(case, solar, solar_source_binding)
        solar_fields = dict(solar_thermal=solar, monthly_solar_thermal_balance_checked=verified)
        if verified and solar.get('served_zone_ids'):
            solar_fields['solar_thermal_by_zone'] = _monthly_solar_zonal_totals(case, solar)
    elif not _monthly_solar_ownership_matches(case):
        solar_fields['monthly_solar_thermal_balance_checked'] = False
    return dict(rows=rows, shared_sources=shared['sources'] if shared is not None else [],
        **(dict(shared_generation_auxiliary_allocation=allocation) if allocation is not None else {}),
        **solar_fields,
        monthly_shared_source_balances_checked=_monthly_shared_source_balance(shared)
        and (allocation is None or _monthly_allocated_electricity_matches(case, shared, allocation)),
        annual_thermal_transfer_balances_checked=all(row['thermal_transfer']['reconciled']
            for row in rows if row['thermal_transfer'] is not None),
        annual_carrier_and_auxiliary_balances_checked=reconcile(totals, expected_carriers)
        and reconcile(auxiliaries, expected_aux), formal_equipment_metadata_accepted=False)


def _monthly_tested_solar_matches(case, audit, source_binding=None):
    from .penb_alternative_intake import digest
    from .penb_solar_thermal_method1 import calculate

    try:
        owner_id = audit['zone_id']
        zone = case['zones'][owner_id]
        saved = audit['method1']
        fresh = calculate(saved['source_input'])
        shared = case.get('shared_supply_audit')
        if (saved != fresh or fresh['resolution'] != 'monthly' or audit.get('monthly_building_integration') is not True
                or (shared is not None) != (audit.get('shared_backup') is True)):
            return False
        method_input = fresh['source_input']
        parallel = fresh['layout'] == 'PAR'
        served = audit.get('served_zone_ids')
        if served is None and audit.get('zonal_distribution_basis') is not None:
            return False
        if served is not None and shared is None:
            return False
        recipients = served if served is not None else [owner_id]
        future = audit.get('future_service_handoff')
        registered_input = future['source_input'] if future is not None else method_input
        if not _monthly_solar_fitout_matches(case, future, recipients, {'dhw'}, method_input,
                source_binding, 'method1_input_sha256', 'effective_method1_input_sha256'):
            return False
        components = set()
        for component, used in (
                ('backup_storage_loss_basis', parallel),
                ('backup_pipe_loss_basis', bool(method_input['backup_pipe_loss_factor'])),
                ('backup_auxiliary_basis', any(row['nominal_backup_auxiliary_kwh'] for row in method_input['periods'])),
                ('backup_thermal_loss_basis', any(row['nominal_backup_losses_kwh'] for row in method_input['periods'])),
                ('recoverable_heat_basis', bool(method_input['recovery_fraction']))):
            if used:
                Basis.model_validate(audit[component])
                components.add(component)
            elif audit.get(component) is not None:
                return False
            if source_binding is not None and source_binding.get(component) != audit.get(component):
                return False
        has_recovery = 'recoverable_heat_basis' in components
        if audit.get('recoverable_heat_receiving_zone_id') != (owner_id if served and has_recovery else None):
            return False
        if not _monthly_solar_ownership_matches(case, owner_id, {'dhw'}, allows_gain=has_recovery, served_zone_ids=served):
            return False
        if parallel:
            if method_input['storage_location'] != 'OUTSIDE' and any(
                    period['backup_storage_loss_kwh'] < 0. for period in fresh['periods']):
                return False
        for zone_id in recipients:
            water = case['zones'][zone_id]['dhw_thermal_operands']
            if (('solar_backup_store_exchange_kwh' in water) != parallel
                    or ('solar_backup_pipe_loss_kwh' in water) != ('backup_pipe_loss_basis' in components)
                    or ('solar_backup_auxiliary_electricity_kwh' in water) != ('backup_auxiliary_basis' in components)
                    or ('solar_backup_thermal_loss_kwh' in water) != ('backup_thermal_loss_basis' in components)
                    or ('solar_recoverable_heat_kwh' in water) != (has_recovery and zone_id == owner_id)):
                return False
        if source_binding is not None and (source_binding.get('zone_id') != owner_id
                or source_binding.get('source_field') != 'solar_thermal_method1'
                or source_binding.get('source_group') != 'renewables'
                or source_binding.get('matched_registered_installation') is not True
                or source_binding.get('served_zone_ids') != served
                or source_binding.get('zonal_distribution_basis') != audit.get('zonal_distribution_basis')
                or source_binding.get('recoverable_heat_receiving_zone_id') != (owner_id if served and has_recovery else None)
                or source_binding.get('zero_demand_flow_owner_zone_id') != audit.get('zero_demand_flow_owner_zone_id')
                or source_binding.get('method1_input_sha256') != digest(registered_input)):
            return False
        if has_recovery:
            if not _monthly_tested_solar_recovery_matches(audit, zone, method_input, fresh['periods']):
                return False
        elif any(key in audit for key in ('initial_heating_need_kwh', 'recalculated_heating_need_kwh')):
            return False
        # Eq5 uses net backup from the system test. Eq9 is separately checked above and in Eq11.
        ports = [dict(services={'dhw': dict(period, backup_store_loss_kwh=0.)}) for period in fresh['periods']]
        if shared is not None:
            if ({'solar_backup_eq46_source_id', 'solar_backup_auxiliary_eq46_kwh_by_service',
                        'solar_backup_eq48_source_id', 'solar_backup_thermal_loss_eq48_kwh_by_service'} & shared.keys()
                    or not _monthly_tested_solar_shared_auxiliary_matches(
                        case, shared, recipients, fresh['periods'], components, source_binding)
                    or not _monthly_solar_shared_loss_reservation_matches(
                        {'monthly': ports}, shared, components, source_binding, equation=13)
                    or not _monthly_solar_shared_supply_matches(case, shared, owner_id, served)):
                return False
            if (source_binding is not None and source_binding.get('shared_backup_source_ids') !=
                    [source['id'] for source in shared['sources']]):
                return False
        elif source_binding is not None and any(source_binding.get(key) is not None
                for key in ('shared_backup_source_ids', 'solar_backup_eq12_source_id', 'solar_backup_eq13_source_id')):
            return False
        if served is not None:
            distributed = dict(input={'months': [dict(services={'dhw': {
                'required_distribution_heat_kwh': period['dhw_need_kwh']}}) for period in fresh['periods']]},
                monthly=[dict(services={'dhw': dict(period, backup_store_loss_kwh=period['backup_storage_loss_kwh'])})
                         for period in fresh['periods']])
            return _monthly_solar_zonal_matches(case, audit, distributed, parallel,
                'backup_pipe_loss_basis' in components, {'dhw'}, components, tested_storage_boundary=True)
        if audit.get('zero_demand_flow_owner_zone_id') is not None or audit.get('zero_demand_flow_months') is not None:
            return False
        if parallel and not all(math.isclose(reported, period['backup_storage_loss_kwh'],
                rel_tol=1e-10, abs_tol=1e-8) for reported, period in zip(
                    zone['dhw_thermal_operands']['solar_backup_store_exchange_kwh'], fresh['periods'], strict=True)):
            return False
        return _monthly_solar_service_matches(case, zone, ports, False, 'dhw',
            'backup_pipe_loss_basis' in components, shared is not None, components)
    except (ArithmeticError, KeyError, TypeError, ValueError, IndexError):
        return False


def _monthly_tested_solar_recovery_matches(audit, zone, method_input, solar_months):
    if method_input['storage_location'] != 'HS':
        return False
    return all(
        source['month'] == thermal['month']
        and (source['heating_need_kwh'] > 0.) == (before > 1e-8) == (after > 1e-8)
        and 0. <= after <= before + 1e-8 and math.isfinite(before)
        and math.isclose(after, thermal['heating_need_kwh'], rel_tol=1e-10, abs_tol=1e-8)
        and period['recoverable_loss_kwh'] >= 0.
        and all(math.isclose(value, period['recoverable_loss_kwh'], rel_tol=1e-10, abs_tol=1e-8)
                for value in (gain, thermal['recoverable_solar_system_gain_kwh']))
        for source, period, thermal, before, after, gain in zip(
            method_input['periods'], solar_months, zone['monthly'], audit['initial_heating_need_kwh'],
            audit['recalculated_heating_need_kwh'], zone['dhw_thermal_operands']['solar_recoverable_heat_kwh'],
            strict=True))


def _monthly_solar_fitout_matches(case, handoff, served, services, effective, source_binding, source_key, effective_key,
                                   *, initial_heating=None):
    from .penb_alternative_intake import digest
    from .penb_monthly_balance import solar_service_input

    if handoff is None:
        return source_binding is None or not {'future_zones_by_service', effective_key} & source_binding.keys()
    zones = handoff['zones_by_service']
    original = handoff['source_input']
    if not zones or zones.keys() - services or any(
            not ids or ids != sorted(set(ids)) or not set(ids) <= set(served) for ids in zones.values()):
        return False
    if source_binding is not None and (
            source_binding.get('future_zones_by_service') != zones or source_binding.get(source_key) != digest(original)
            or source_binding.get(effective_key) != digest(effective)):
        return False
    model_zones = case['zones']
    if 'heating' in zones and initial_heating is not None:
        model_zones = dict(model_zones)
        for zid in served:
            row = model_zones[zid]
            transfer = row['heating_thermal_operands']
            model_zones[zid] = dict(row, heating_thermal_operands=dict(
                generator_output_required_kwh=[q/transfer['emission_efficiency']/transfer['distribution_efficiency']
                                               for q in initial_heating[zid]]))
    return solar_service_input(original, model_zones, served, zones) == effective


def _monthly_solar_thermal_matches(case, audit, source_binding=None):
    from .penb_solar_thermal15316 import calculate

    try:
        owner_id = audit['zone_id']
        if source_binding is not None and source_binding.get('zone_id') != owner_id:
            return False
        zone = case['zones'][owner_id]
        saved = audit['method2']
        fresh = calculate(saved['input'])
        if any(saved[key] != fresh[key] for key in ('input_sha256', 'monthly', 'annual_by_service')):
            return False
        parallel = fresh['input']['system']['layout'] == 'PAR'
        has_backup_pipe = bool(fresh['input']['system']['backup_pipe_loss_factor'])
        if has_backup_pipe:
            Basis.model_validate(audit['backup_pipe_loss_basis'])
        backup_components = set()
        for component, nominal in (('backup_auxiliary_basis', 'nominal_backup_auxiliary_kwh'),
                                   ('backup_thermal_loss_basis', 'nominal_backup_losses_kwh')):
            expected = any(port[nominal] for month in fresh['input']['months']
                           for port in month['services'].values())
            if expected:
                Basis.model_validate(audit[component])
                backup_components.add(component)
                if source_binding is not None and source_binding.get(component) != audit[component]:
                    return False
            elif audit.get(component) is not None:
                return False
        services = fresh['monthly'][0]['services'].keys()
        if services not in ({'dhw'}, {'heating'}, {'heating', 'dhw'}) or any(
                month['services'].keys() != services for month in fresh['monthly']):
            return False
        if source_binding is not None and (
                source_binding.get('services') is not None or services == {'heating'}):
            if set(source_binding.get('services') or ()) != services:
                return False
        recovery_expected = bool(fresh['input']['system']['recoverable_loss_fraction'])
        served = audit.get('served_zone_ids')
        future = audit.get('future_service_handoff')
        before_recovery = audit.get('method2_source_input', fresh['input'])
        initial_heating = (audit.get('initial_heating_need_kwh_by_zone') or {owner_id:audit['initial_heating_need_kwh']}
                           if 'recovery_iteration' in audit else None)
        if not _monthly_solar_fitout_matches(case, future, served or [owner_id], services, before_recovery,
                source_binding, 'fitout_method2_original_sha256', 'fitout_method2_effective_sha256',
                initial_heating=initial_heating):
            return False
        heating_scope = audit.get('recovery_heating_zone_ids')
        if source_binding is not None and source_binding.get('served_zone_ids') != served:
            return False
        if source_binding is not None and any(source_binding.get(key) != audit.get(key)
                for key in ('recovery_heating_zone_ids', 'recovery_heating_basis')):
            return False
        if heating_scope is not None and not recovery_expected:
            return False
        if not _monthly_solar_ownership_matches(
                case, owner_id, services, allows_gain=recovery_expected, served_zone_ids=served):
            return False
        shared = case.get('shared_supply_audit')
        if (shared is not None) != (audit.get('shared_backup') is True):
            return False
        if shared is not None:
            if 'backup_auxiliary_basis' in backup_components and (
                    set(served if served is not None else [owner_id]) != case['zones'].keys()
                    or 'heating' not in services
                    or ('dhw' in services) != any(zone['service_inputs']['dhw'] is not None
                                                for zone in case['zones'].values())):
                return False
            if not _monthly_solar_shared_eq46_matches(fresh, shared, backup_components, source_binding):
                return False
            if not _monthly_solar_shared_loss_reservation_matches(fresh, shared, backup_components, source_binding):
                return False
        elif source_binding is not None and any(source_binding.get(key) is not None
                for key in ('solar_backup_eq46_source_id', 'solar_backup_eq48_source_id')):
            return False
        if source_binding is not None and shared is not None and source_binding.get(
                'shared_backup_source_ids') != [source['id'] for source in shared['sources']]:
            return False
        if served is not None:
            if (shared is None
                    or not _monthly_solar_zonal_matches(
                        case, audit, fresh, parallel, has_backup_pipe, services, backup_components)):
                return False
            if (source_binding is not None
                    and source_binding.get('zonal_distribution_basis') != audit['zonal_distribution_basis']):
                return False
            if (source_binding is not None and recovery_expected
                    and source_binding.get('recoverable_heat_receiving_zone_id') != owner_id):
                return False
        else:
            for service in services:
                if not _monthly_solar_service_matches(
                        case, zone, fresh['monthly'], parallel, service, has_backup_pipe, shared is not None,
                        backup_components):
                    return False
        if shared is not None and not _monthly_solar_shared_supply_matches(case, shared, owner_id, served):
            return False
        recovery_audited = audit.get('recoverable_heat_basis') is not None
        if recovery_expected != recovery_audited or (recovery_audited
                and not _monthly_solar_recovery_matches(case, zone, fresh, audit, services)):
            return False
        if source_binding is not None and recovery_audited and (
                'heating' in services or heating_scope is not None):
            from .penb_alternative_intake import digest

            original = future['source_input'] if future is not None else audit['method2_source_input']
            if (source_binding.get('registered_method2_input_sha256') != digest(original)
                    or source_binding.get('effective_method2_input_sha256') != digest(fresh['input'])):
                return False
    except (ArithmeticError, KeyError, TypeError, ValueError, IndexError):
        return False
    return True


def _monthly_solar_ownership_matches(case, owner_id=None, services=(), *, allows_gain=False, served_zone_ids=None):
    ports = {'solar_output_kwh', 'backup_generator_need_kwh', 'solar_auxiliary_electricity_kwh',
             'solar_backup_store_exchange_kwh', 'solar_backup_pipe_loss_kwh',
             'solar_backup_auxiliary_electricity_kwh', 'solar_backup_thermal_loss_kwh'}
    served = served_zone_ids if served_zone_ids is not None else (owner_id,)
    for zone_id, zone in case['zones'].items():
        authorized = services if zone_id in served else ()
        for service in ('heating', 'dhw'):
            fields = (zone.get(service+'_thermal_operands') or {}).keys()
            if service not in authorized and ports & fields:
                return False
            if 'solar_recoverable_heat_kwh' in fields and (
                    zone_id != owner_id or not allows_gain or service not in authorized):
                return False
        if not (zone_id == owner_id and allows_gain) and any(
                'recoverable_solar_system_gain_kwh' in row for row in zone['monthly']):
            return False
        delivery = zone['delivered_energy']
        ledgers = [delivery['annual_carrier_kwh_by_service']]
        ledgers.extend(row['carrier_kwh_by_service'] for row in delivery['monthly'])
        if any('onsite_solar_thermal' in carriers for ledger in ledgers
                for service, carriers in ledger.items() if service not in authorized):
            return False
    return True


def _monthly_solar_recovery_matches(case, zone, fresh, audit, services):
    from .penb_normative import Basis

    Basis.model_validate(audit['recoverable_heat_basis'])
    ambient = fresh['input']['system'].get('storage_ambient') or {}
    if ambient.get('location') != 'HS':
        return False
    serves_heating = 'heating' in services
    served = audit.get('served_zone_ids')
    heating_scope = audit.get('recovery_heating_zone_ids')
    if heating_scope is not None:
        if (serves_heating or served is None or not heating_scope or len(set(heating_scope)) != len(heating_scope)
                or not set(heating_scope) <= case['zones'].keys()):
            return False
        Basis.model_validate(audit['recovery_heating_basis'])
    elif served is not None and not serves_heating:
        return False
    heating_zones = heating_scope if heating_scope is not None else served
    if heating_zones is not None:
        if not _monthly_solar_recovery_zonal_needs_match(case, audit, heating_zones):
            return False
        actual_needs = [math.fsum(case['zones'][zone_id]['monthly'][index]['heating_need_kwh']
                                 for zone_id in heating_zones) for index in range(12)]
    else:
        actual_needs = [row['heating_need_kwh'] for row in zone['monthly']]
    if (serves_heating or heating_scope is not None) and not _monthly_solar_recovery_source_matches(
            case, fresh, audit, serves_heating):
        return False
    operands = {service: zone[service+'_thermal_operands']['solar_recoverable_heat_kwh']
                for service in services}
    residuals = []
    for index, (method, supplied, thermal, initial, recalculated, actual) in enumerate(zip(
            fresh['monthly'], fresh['input']['months'], zone['monthly'],
            audit['initial_heating_need_kwh'], audit['recalculated_heating_need_kwh'], actual_needs, strict=True)):
        recovered = math.fsum(port['recoverable_heat_kwh'] for port in method['services'].values())
        for service in services:
            port_recovery = method['services'][service]['recoverable_heat_kwh']
            if len(operands[service]) != 12 or not math.isclose(
                    operands[service][index], port_recovery, rel_tol=1e-10, abs_tol=1e-8):
                return False
        actual_gain = thermal['recoverable_solar_system_gain_kwh']
        residuals.append(abs(actual_gain-recovered))
        heating_active = supplied['heating_distribution_heat_kwh'] > 0.
        if (method['month'] != thermal['month'] or not math.isfinite(initial) or initial < 0
                or recovered < 0 or not math.isfinite(actual_gain) or actual_gain < 0.
                or heating_active != (initial > 1e-8)
                or heating_active != (recalculated > 1e-8)
                or recalculated > initial + 1e-8
                or not math.isclose(recalculated, actual, rel_tol=1e-10, abs_tol=1e-8)):
            return False
    residual = max(residuals)
    if not serves_heating:
        return residual <= 1e-8
    convergence = audit['recovery_iteration']
    iterations = convergence['iterations']
    tolerance = convergence['tolerance_kwh']
    return (type(iterations) is int and 1 <= iterations <= 128
            and 0. < tolerance <= 1e-9 and residual <= tolerance
            and math.isclose(residual, convergence['maximum_residual_kwh'], rel_tol=0., abs_tol=1e-12))


def _monthly_solar_recovery_zonal_needs_match(case, audit, served):
    initial = audit['initial_heating_need_kwh_by_zone']
    final = audit['recalculated_heating_need_kwh_by_zone']
    if initial.keys() != final.keys() or initial.keys() != set(served):
        return False
    for zone_id in served:
        actual = case['zones'][zone_id]['monthly']
        for before, after, month in zip(initial[zone_id], final[zone_id], actual, strict=True):
            if (not math.isfinite(before) or before < 0. or after > before+1e-8
                    or not math.isclose(after, month['heating_need_kwh'], rel_tol=1e-10, abs_tol=1e-8)
                    or (zone_id != audit['zone_id']
                        and not math.isclose(before, after, rel_tol=1e-10, abs_tol=1e-8))):
                return False
    for name, zonal in (('initial', initial), ('recalculated', final)):
        aggregate = audit[name+'_heating_need_kwh']
        if any(not math.isclose(total, math.fsum(parts), rel_tol=1e-10, abs_tol=1e-8)
               for total, parts in zip(aggregate, zip(*zonal.values(), strict=True), strict=True)):
            return False
    return True


def _monthly_solar_recovery_source_matches(case, fresh, audit, serves_heating):
    from .penb_solar_thermal15316 import Request

    source = Request.model_validate(audit['method2_source_input']).model_dump(mode='json')
    final = deepcopy(fresh['input'])
    owner = audit['zone_id']
    heating_scope = audit.get('recovery_heating_zone_ids')
    served = heating_scope if heating_scope is not None else audit.get('served_zone_ids') or [owner]
    initial = audit.get('initial_heating_need_kwh_by_zone', {owner: audit['initial_heating_need_kwh']})
    transfers = ([case['shared_supply_audit']['heating_transfer_by_zone'][zone_id] for zone_id in served]
                 if heating_scope is not None else
                 [case['zones'][zone_id]['heating_thermal_operands'] for zone_id in served])
    initial_at_supply = [
        math.fsum(initial[zone_id][index]/(transfer['emission_efficiency']*transfer['distribution_efficiency'])
                  for zone_id, transfer in zip(served, transfers, strict=True)) for index in range(12)]
    final_at_supply = [math.fsum(parts) for parts in zip(
        *(transfer['generator_output_required_kwh'] for transfer in transfers), strict=True)]
    for original, effective, initial, output in zip(source['months'], final['months'],
            initial_at_supply, final_at_supply, strict=True):
        if not (math.isclose(original.pop('heating_distribution_heat_kwh'), initial,
                             rel_tol=1e-12, abs_tol=1e-8)
                and math.isclose(effective.pop('heating_distribution_heat_kwh'), output,
                                 rel_tol=1e-12, abs_tol=1e-8)):
            return False
        if serves_heating:
            original['services']['heating'].pop('required_distribution_heat_kwh')
            effective['services']['heating'].pop('required_distribution_heat_kwh')
            if original['services'].keys() != effective['services'].keys():
                return False
            for service in effective['services']:
                if ('allocation_fraction' in original['services'][service]) != (
                        'allocation_fraction' in effective['services'][service]):
                    return False
                original['services'][service].pop('allocation_fraction', None)
                effective['services'][service].pop('allocation_fraction', None)
    return source == final


def _monthly_solar_service_matches(case, zone, solar_months, parallel, service, has_backup_pipe, shared_backup,
                                   backup_components):
    if service == 'dhw':
        operands = zone['dhw_thermal_operands']
        needs = operands['generator_need_kwh']
        supply = zone['service_inputs']['dhw']['supply']
    else:
        operands = zone['heating_thermal_operands']
        needs = operands['generator_output_required_kwh']
        supply = zone['service_inputs']['heating']
    exchange = operands['solar_backup_store_exchange_kwh'] if parallel else [0.]*12
    backup_pipe = operands['solar_backup_pipe_loss_kwh'] if has_backup_pipe else [0.]*12
    components = (('solar_backup_auxiliary_electricity_kwh', 'backup_auxiliary_basis'),
                  ('solar_backup_thermal_loss_kwh', 'backup_thermal_loss_basis'))
    if any((field in operands) != (basis in backup_components) for field, basis in components):
        return False
    backup_auxiliary, backup_losses = (operands.get(field, [0.]*12) for field, _ in components)
    if len(backup_auxiliary) != 12 or len(backup_losses) != 12:
        return False
    for index, (solar, zonal, building) in enumerate(zip(
            solar_months, zone['delivered_energy']['monthly'],
            case['delivered_energy']['monthly'], strict=True)):
        port = solar['services'][service]
        heat, backup, auxiliary = (port['solar_output_kwh'], port['backup_output_kwh'], port['solar_auxiliary_kwh'])
        source_output = math.fsum((backup, port['backup_pipe_loss_kwh'], port['backup_losses_kwh']))
        carriers = zonal['carrier_kwh_by_service'][service]
        building_carriers = building['carrier_kwh_by_service'][service]
        checks = [(needs[index]+exchange[index], heat+backup),
                  (exchange[index], port['backup_store_loss_kwh']),
                  (operands['solar_output_kwh'][index], heat),
                  (backup_pipe[index], port['backup_pipe_loss_kwh']),
                  (backup_auxiliary[index], port['backup_auxiliary_kwh']),
                  (backup_losses[index], port['backup_losses_kwh']),
                  (operands['backup_generator_need_kwh'][index], source_output),
                  (operands['solar_auxiliary_electricity_kwh'][index], auxiliary),
                  (carriers.get('onsite_solar_thermal', 0.), heat),
                  (building_carriers.get('onsite_solar_thermal', 0.), heat)]
        if not shared_backup:
            efficiency = supply['efficiency']
            fuel = source_output/(efficiency[index] if isinstance(efficiency, list) else efficiency)
            auxiliary_total = math.fsum((auxiliary, port['backup_auxiliary_kwh'],
                                         supply['auxiliary_electricity_kwh'][index]))
            carrier = supply['carrier']
            electricity = auxiliary_total+(fuel if carrier == 'electricity' else 0.)
            all_zones = [item['delivered_energy']['monthly'][index] for item in case['zones'].values()]
            checks.extend([(zonal['auxiliary_kwh_by_service'][service], auxiliary_total),
                           (carriers.get('electricity', 0.), electricity),
                           (building['auxiliary_kwh_by_service'][service], math.fsum(
                               item['auxiliary_kwh_by_service'].get(service, 0.) for item in all_zones))])
            for key in {'electricity', carrier}:
                checks.append((building_carriers.get(key, 0.), math.fsum(
                    item['carrier_kwh_by_service'][service].get(key, 0.) for item in all_zones)))
            if carrier != 'electricity':
                checks.append((carriers.get(carrier, 0.), fuel))
        if not all(math.isclose(value, expected, rel_tol=1e-10, abs_tol=1e-8) for value, expected in checks):
            return False
    return True


def _monthly_solar_zonal_port_fields(parallel, has_backup_pipe, backup_components=()):
    fields = {'solar_output_kwh': 'solar_output_kwh',
              'solar_auxiliary_electricity_kwh': 'solar_auxiliary_kwh'}
    if parallel:
        fields['solar_backup_store_exchange_kwh'] = 'backup_store_loss_kwh'
    if has_backup_pipe:
        fields['solar_backup_pipe_loss_kwh'] = 'backup_pipe_loss_kwh'
    if 'backup_auxiliary_basis' in backup_components:
        fields['solar_backup_auxiliary_electricity_kwh'] = 'backup_auxiliary_kwh'
    if 'backup_thermal_loss_basis' in backup_components:
        fields['solar_backup_thermal_loss_kwh'] = 'backup_losses_kwh'
    return fields


def _monthly_solar_zonal_matches(case, audit, fresh, parallel, has_backup_pipe, services, backup_components,
                                *, tested_storage_boundary=False):
    from .penb_normative import Basis

    served = audit['served_zone_ids']
    if (len(served) < 2 or len(set(served)) != len(served) or audit['zone_id'] not in served
            or not set(served) <= case['zones'].keys()):
        return False
    Basis.model_validate(audit['zonal_distribution_basis'])
    fields = _monthly_solar_zonal_port_fields(parallel, has_backup_pipe, backup_components)
    zero_demand_months = []
    for service in services:
        need_key = 'generator_need_kwh' if service == 'dhw' else 'generator_output_required_kwh'
        zones = [case['zones'][zone_id] for zone_id in served]
        operands = [zone[service+'_thermal_operands'] for zone in zones]
        if any(len(entry[key]) != 12 for entry in operands
               for key in (need_key, 'backup_generator_need_kwh', *fields)):
            return False
        for index, (declared, calculated, building) in enumerate(zip(
                fresh['input']['months'], fresh['monthly'], case['delivered_energy']['monthly'], strict=True)):
            needs = [entry[need_key][index] for entry in operands]
            total = math.fsum(needs)
            port = calculated['services'][service]
            heat, backup, pipe_loss = (port[key] for key in ('solar_output_kwh', 'backup_output_kwh', 'backup_pipe_loss_kwh'))
            unallocated = tested_storage_boundary and total == 0. and (backup or any(port[key] for key in fields.values()))
            if unallocated:
                zero_demand_months.append(index+1)
            distribution_exchange = 0. if tested_storage_boundary else port['backup_store_loss_kwh']
            checks = [(total, declared['services'][service]['required_distribution_heat_kwh']),
                      (total+distribution_exchange, heat+backup),
                      (building['carrier_kwh_by_service'][service].get('onsite_solar_thermal', 0.), heat)]
            for zone_id, zone, entry, need in zip(served, zones, operands, needs, strict=True):
                share = need/total if total else float(unallocated and zone_id == audit['zone_id'])
                ledger = zone['delivered_energy']['monthly'][index]['carrier_kwh_by_service'][service]
                checks.extend((entry[field][index], port[key]*share) for field, key in fields.items())
                checks.extend([(entry['backup_generator_need_kwh'][index],
                                math.fsum((backup, pipe_loss, port['backup_losses_kwh']))*share),
                               (ledger.get('onsite_solar_thermal', 0.), heat*share)])
            if not all(math.isclose(value, expected, rel_tol=1e-10, abs_tol=1e-8) for value, expected in checks):
                return False
    if tested_storage_boundary:
        return (audit.get('zero_demand_flow_owner_zone_id') == (audit['zone_id'] if zero_demand_months else None)
                and audit.get('zero_demand_flow_months') == (zero_demand_months or None))
    return True


def _monthly_solar_zonal_totals(case, audit):
    system = audit['method2']['input']['system']
    fields = _monthly_solar_zonal_port_fields(
        system['layout'] == 'PAR', bool(system['backup_pipe_loss_factor']), audit.keys())
    return _monthly_solar_annual_by_zone(case, audit['served_zone_ids'],
        audit['method2']['monthly'][0]['services'], fields)


def _monthly_solar_annual_by_zone(case, served, services, fields):
    return {zone_id: {service: {
            **{key: math.fsum(case['zones'][zone_id][service+'_thermal_operands'][field])
               for field, key in fields.items()},
            'backup_source_output_kwh': math.fsum(
                case['zones'][zone_id][service+'_thermal_operands']['backup_generator_need_kwh'])}
        for service in services}
        for zone_id in served}


def _monthly_solar_shared_eq46_matches(fresh, shared, backup_components, source_binding):
    source_id = shared.get('solar_backup_eq46_source_id')
    if source_binding is not None and source_binding.get('solar_backup_eq46_source_id') != source_id:
        return False
    if 'backup_auxiliary_basis' not in backup_components:
        return source_id is None and 'solar_backup_auxiliary_eq46_kwh_by_service' not in shared
    selected = [source for source in shared['sources'] if source['id'] == source_id]
    if source_id is None or shared.get('generation_auxiliary_allocation') is None or len(selected) != 1:
        return False
    source = selected[0]
    if (source['kind'] not in ('boiler', 'resistance') or source['standby_auxiliary_kwh'] != 0.
            or source['auxiliary_active_w'] != 0. or source['auxiliary_standby_w'] != 0.):
        return False
    calculated = {use: [month['services'].get(use, {}).get('backup_auxiliary_kwh', 0.)
                        for month in fresh['monthly']] for use in ('heating', 'dhw')}
    declared = shared['solar_backup_auxiliary_eq46_kwh_by_service']
    return (declared.keys() == calculated.keys()
            and all(auxiliary <= 1e-8 or output > 0.
                    for use, values in calculated.items()
                    for auxiliary, output in zip(
                        values, source['services'][use]['period_flows']['generator_output_kwh'], strict=True))
            and all(math.isclose(recorded, expected, rel_tol=1e-10, abs_tol=1e-8)
                    for use, values in calculated.items()
                    for series in (declared[use], source['services'][use]['period_flows']['auxiliary_kwh'])
                    for recorded, expected in zip(series, values, strict=True))
            and all(_monthly_other_shared_auxiliary_matches(other)
                    for other in shared['sources'] if other['id'] != source_id))


def _monthly_tested_solar_shared_auxiliary_matches(case, shared, recipients, solar_months, components, source_binding):
    source_id = shared.get('solar_backup_eq12_source_id')
    ledger_key = 'solar_backup_auxiliary_eq12_kwh_by_service'
    if source_binding is not None and source_binding.get('solar_backup_eq12_source_id') != source_id:
        return False
    if 'backup_auxiliary_basis' not in components:
        return source_id is None and ledger_key not in shared
    selected = [source for source in shared['sources'] if source['id'] == source_id]
    if (source_id is None or shared.get('generation_auxiliary_allocation') is None or len(selected) != 1
            or {zone_id for zone_id, zone in case['zones'].items()
                if zone['service_inputs']['dhw'] is not None} != set(recipients)):
        return False
    source = selected[0]
    if (source['kind'] not in ('boiler', 'resistance')
            or any(port.get('equipment_calculation') is not None for port in source['services'].values())):
        return False
    expected = [period['backup_auxiliary_kwh'] for period in solar_months]
    declared = shared[ledger_key]
    dhw = source['services']['dhw']['period_flows']
    if (declared.keys() != {'heating', 'dhw'} or declared['heating'] != [0.]*12
            or not all((target == 0. or output > 0.)
                and math.isclose(recorded, target, rel_tol=1e-10, abs_tol=1e-8)
                and math.isclose(actual, target, rel_tol=1e-10, abs_tol=1e-8)
                for target, recorded, actual, output in zip(expected, declared['dhw'], dhw['auxiliary_kwh'],
                    dhw['generator_output_kwh'], strict=True))):
        return False
    return all(_monthly_other_shared_auxiliary_matches(item, override_service='dhw' if item is source else None)
               for item in shared['sources'])


def _monthly_other_shared_auxiliary_matches(source, *, override_service=None):
    active_w, standby_w = (source[key] for key in ('auxiliary_active_w', 'auxiliary_standby_w'))
    if any(not math.isfinite(power) or power < 0. for power in (active_w, standby_w)):
        return False
    heating, dhw = (source['services'][use]['period_flows'] for use in ('heating', 'dhw'))
    fractions = source['standby_heating_fraction']
    budget = source['period_available_hours']
    if len(budget) != 12 or any(not 0. <= share <= 1. for share in fractions):
        return False
    standby = [max(0., available-heating_hours-dhw_hours)*standby_w/1000.
        for available, heating_hours, dhw_hours in zip(
            budget, heating['active_hours'], dhw['active_hours'], strict=True)]
    return (math.isclose(math.fsum(standby), source['standby_auxiliary_kwh'], rel_tol=1e-10, abs_tol=1e-8)
            and all(math.isclose(actual, active_w*hours/1000.+idle*share, rel_tol=1e-10, abs_tol=1e-8)
                    for use, flows, shares in (('heating', heating, fractions),
                                               ('dhw', dhw, [1.-share for share in fractions]))
                    for actual, hours, idle, share in zip(
                        flows['native_auxiliary_before_solar_override_kwh' if use == override_service else 'auxiliary_kwh'],
                        flows['active_hours'], standby, shares, strict=True)))


def _monthly_solar_shared_loss_reservation_matches(fresh, shared, backup_components, source_binding, *, equation=48):
    source_key = f'solar_backup_eq{equation}_source_id'
    loss_key = f'solar_backup_thermal_loss_eq{equation}_kwh_by_service'
    source_id = shared.get(source_key)
    reserved_fields = {'reserved_solar_backup_loss_kwh', 'reserved_solar_backup_loss_hours'}
    if source_binding is not None and source_binding.get(source_key) != source_id:
        return False
    if 'backup_thermal_loss_basis' not in backup_components:
        return (source_id is None and loss_key not in shared
                and not any(reserved_fields & row['period_flows'].keys()
                            for source in shared['sources'] for row in source['services'].values()))
    if source_id is None:
        return (len(shared['sources']) == 1 and loss_key not in shared
                and not any(reserved_fields & row['period_flows'].keys()
                            for row in shared['sources'][0]['services'].values()))
    selected = [source for source in shared['sources'] if source['id'] == source_id]
    if len(selected) != 1:
        return False
    if equation == 13 and selected[0]['kind'] not in ('boiler', 'resistance'):
        return False
    if any(reserved_fields & row['period_flows'].keys()
            for source in shared['sources'] if source['id'] != source_id
            for row in source['services'].values()):
        return False
    owner = selected[0]
    calculated = {use: [month['services'].get(use, {}).get('backup_losses_kwh', 0.)
                        for month in fresh['monthly']] for use in ('heating', 'dhw')}
    declared = shared[loss_key]
    if declared.keys() != calculated.keys():
        return False
    for use, values in calculated.items():
        flows = owner['services'][use]['period_flows']
        scheduled_power = (owner.get('monthly_availability') or {}).get(use+'_available_kw')
        if scheduled_power is not None and scheduled_power != flows['period_available_power_kw']:
            return False
        for expected, recorded, reserved, reserved_hours, output, hours, power in zip(
                values, declared[use], flows['reserved_solar_backup_loss_kwh'],
                flows['reserved_solar_backup_loss_hours'], flows['generator_output_kwh'],
                flows['active_hours'], flows['period_available_power_kw'], strict=True):
            if (not math.isclose(expected, recorded, rel_tol=1e-10, abs_tol=1e-8)
                    or not math.isclose(expected, reserved, rel_tol=1e-10, abs_tol=1e-8)
                    or not math.isfinite(power) or power < 0.
                    or not 0. <= reserved_hours <= hours+1e-8 or reserved > output+1e-8
                    or not math.isclose(reserved_hours*power, reserved, rel_tol=1e-10, abs_tol=1e-8)
                    or not math.isclose(hours*power, output, rel_tol=1e-10, abs_tol=1e-8)
                    or (reserved > 0.) != (reserved_hours > 0.)):
                return False
    reservations = (owner['services'][use]['period_flows']['reserved_solar_backup_loss_hours'] for use in calculated)
    return all(math.fsum(hours) <= budget+1e-8 for budget, hours in zip(
        owner['period_available_hours'], zip(*reservations, strict=True), strict=True))


def _monthly_solar_shared_supply_matches(case, shared, owner_id, served=None):
    from collections import defaultdict

    if shared['solar_backup_owner_zone'] != owner_id:
        return False
    zones = case['zones']
    for zone_id in served if served is not None else (owner_id,):
        heating = zones[zone_id].get('heating_thermal_operands') or {}
        if 'backup_generator_need_kwh' in heating:
            shared_transfer = shared['heating_transfer_by_zone'].get(zone_id)
            if not shared_transfer or any(heating.get(key) != value for key, value in shared_transfer.items()):
                return False
    zonal_needs = shared['generator_output_required_kwh_by_zone_and_service']
    allocation = shared.get('generation_auxiliary_allocation')
    for use in ('heating', 'dhw'):
        needs = zonal_needs[use]
        owners = set((shared.get('service_zones') or {}).get(use,zones))
        totals = shared['generator_output_required_kwh_by_service'][use]
        if (needs.keys() != owners or len(totals) != 12
                or any(len(values) != 12 for values in needs.values())):
            return False
        sources = [row['services'][use] for row in shared['sources']]
        for index, total in enumerate(totals):
            if not math.isclose(total, math.fsum(values[index] for values in needs.values()),
                                rel_tol=1e-10, abs_tol=1e-8):
                return False
            raw = defaultdict(float)
            raw_auxiliary = 0.
            for source in sources:
                flows = source['period_flows']
                raw[source['carrier']] += flows['carrier_input_kwh'][index]
                raw['ambient'] += flows['ambient_input_kwh'][index]
                raw_auxiliary += flows['auxiliary_kwh'][index]
            generation_aux = (raw_auxiliary if allocation is None
                              else allocation['allocated_kwh_by_service'][use][index])
            building_carriers = defaultdict(float)
            building_auxiliary = []
            for zone_id, zone in zones.items():
                delivered = zone['delivered_energy']['monthly'][index]
                if zone_id not in owners:
                    for carrier, value in delivered['carrier_kwh_by_service'][use].items():
                        building_carriers[carrier] += value
                    building_auxiliary.append(delivered['auxiliary_kwh_by_service'].get(use,0.))
                    continue
                operands = zone.get(use+'_thermal_operands') or {}
                if 'backup_generator_need_kwh' in operands:
                    expected_need = operands['backup_generator_need_kwh'][index]
                elif use == 'heating':
                    transfer = shared['heating_transfer_by_zone'].get(zone_id)
                    expected_need = (transfer['generator_output_required_kwh'][index] if transfer is not None
                                     else zone['monthly'][index]['heating_need_kwh'])
                else:
                    expected_need = operands.get('generator_need_kwh', [0.]*12)[index]
                if not math.isclose(needs[zone_id][index], expected_need, rel_tol=1e-10, abs_tol=1e-8):
                    return False
                standby = shared.get('standby_owner_by_service', {}).get(use,shared['standby_owner_zone'])
                share = expected_need/total if total else float(zone_id == standby)
                auxiliary = generation_aux*share+_monthly_local_auxiliary(case, zone_id, use, index)
                expected = {carrier: value*share for carrier, value in raw.items()}
                expected['electricity'] = expected.get('electricity', 0.)+auxiliary
                expected['onsite_solar_thermal'] = operands.get('solar_output_kwh', [0.]*12)[index]
                if (not _monthly_carriers_match(expected, delivered['carrier_kwh_by_service'][use])
                        or not math.isclose(auxiliary, delivered['auxiliary_kwh_by_service'][use],
                                            rel_tol=1e-10, abs_tol=1e-8)):
                    return False
                for carrier, value in expected.items():
                    building_carriers[carrier] += value
                building_auxiliary.append(auxiliary)
            delivered = case['delivered_energy']['monthly'][index]
            if (not _monthly_carriers_match(building_carriers, delivered['carrier_kwh_by_service'][use])
                    or not math.isclose(math.fsum(building_auxiliary), delivered['auxiliary_kwh_by_service'][use],
                                        rel_tol=1e-10, abs_tol=1e-8)):
                return False
    return True


def _monthly_carriers_match(expected, recorded):
    return all(math.isclose(expected.get(key, 0.), recorded.get(key, 0.), rel_tol=1e-10, abs_tol=1e-8)
               for key in expected.keys() | recorded.keys())


def _monthly_local_auxiliary(case, zone_id, use, index):
    operands = case['zones'][zone_id].get(use+'_thermal_operands') or {}
    keys = ['solar_auxiliary_electricity_kwh']
    values = []
    downstream = case.get('shared_supply_audit', {}).get('downstream_auxiliary_kwh_by_service', {})
    if zone_id in downstream.get(use, {}):
        values.append(downstream[use][zone_id][index])
    if use == 'dhw':
        keys.extend(('electric_trace_kwh', 'pump_electricity_kwh'))
    else:
        pumps = (case.get('heating_pump_audit') or {}).get('owners', {})
        if zone_id in pumps:
            values.append(pumps[zone_id]['electricity_kwh'][index])
    values.extend(operands[key][index] for key in keys if key in operands)
    return math.fsum(values)


def _monthly_allocated_electricity_matches(case, shared, allocation):
    monthly_building = case['delivered_energy']['monthly']
    monthly_zones = {key: zone['delivered_energy']['monthly'] for key, zone in case['zones'].items()}
    if any([row.get('month') for row in rows] != list(range(1, 13))
           for rows in (monthly_building, *monthly_zones.values())):
        return False
    try:
        for use, allocated in allocation['allocated_kwh_by_service'].items():
            owners = set((shared.get('service_zones') or {}).get(use,case['zones']))
            electric_sources = [source['services'][use]['period_flows']['carrier_input_kwh']
                                for source in shared['sources'] if source['services'][use]['carrier'] == 'electricity']
            for index, generator_auxiliary in enumerate(allocated):
                local_auxiliary, zonal_auxiliary, zonal_electricity = [], [], []
                independent_auxiliary, independent_electricity = [], []
                for zone_id in case['zones']:
                    row = monthly_zones[zone_id][index]
                    auxiliary = row['auxiliary_kwh_by_service'].get(use, 0.)
                    electricity = row['carrier_kwh_by_service'].get(use, {}).get('electricity', 0.)
                    if zone_id in owners:
                        local_auxiliary.append(_monthly_local_auxiliary(case, zone_id, use, index))
                        zonal_auxiliary.append(auxiliary)
                        zonal_electricity.append(electricity)
                    else:
                        independent_auxiliary.append(auxiliary)
                        independent_electricity.append(electricity)
                auxiliary = math.fsum([generator_auxiliary, *local_auxiliary])
                electricity = math.fsum([auxiliary, *(series[index] for series in electric_sources)])
                building = monthly_building[index]
                pairs = ((math.fsum(zonal_auxiliary), auxiliary),
                         (building['auxiliary_kwh_by_service'].get(use, 0.), auxiliary+math.fsum(independent_auxiliary)),
                         (math.fsum(zonal_electricity), electricity),
                         (building['carrier_kwh_by_service'].get(use, {}).get('electricity', 0.), electricity+math.fsum(independent_electricity)))
                if not all(math.isclose(value, target, rel_tol=1e-10, abs_tol=1e-8) for value, target in pairs):
                    return False
    except (KeyError, ValueError, TypeError, IndexError):
        return False
    return True


def _monthly_reference_auxiliary_matches(audits, references, monthly_by_case):
    def same(a, b):
        return math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-8)

    expected = {purpose: ref['heating_auxiliary_audit'] for purpose, ref in references.items()
                if 'heating_auxiliary_audit' in ref}
    if audits != expected:
        return False
    for purpose, zones in audits.items():
        role = 'reference' if purpose == 'classification' else 'reference_requirement'
        building = references[purpose]['building']
        for index, role_month in enumerate(monthly_by_case[role]):
            month = index + 1
            total = []
            for zone_id, audit in zones.items():
                zone = building['zones'][zone_id]
                source = audit['input']
                pump = .54 * source['pump_base_w'][index] * source['pump_operating_hours'][index] / 1000
                other = source['other_auxiliary_electricity_kwh'][index]
                vacant = source.get('unoccupied_full_month_operation', {}).get(str(month))
                if vacant is not None:
                    thermal = zone['monthly'][index]
                    if 'occupancy_states' in thermal:
                        fraction = math.fsum(state['fraction'] for state in thermal['occupancy_states'] if state['unoccupied'])
                    else:
                        fraction = thermal['occupancy_modes']['unoccupied_fraction']
                    vacant_pump = .54 * vacant['pump_base_w'] * vacant['pump_full_month_operating_hours'] / 1000
                    pump = (1.-fraction)*pump + fraction*vacant_pump
                    other = (1.-fraction)*other + fraction*vacant['other_full_month_auxiliary_electricity_kwh']
                zone_month = zone['delivered_energy']['monthly'][index]
                if not (same(audit['pump_type_factor'], .54)
                        and same(pump, audit['pump_electricity_kwh'][index])
                        and same(pump+other, audit['total_auxiliary_electricity_kwh'][index])
                        and same(pump+other, zone_month['auxiliary_kwh_by_service']['heating'])):
                    return False
                total.append(pump+other)
            if not same(math.fsum(total), role_month['auxiliary_kwh_by_service']['heating']):
                return False
    return True


def _monthly_document_review(protocol, result):
    from .penb_document_contract import SECTION_TITLES, SIGNATURE_FIELDS, SOURCE_URL
    from .penb_normative import CZ_NREN

    def same(a, b):
        return math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-8)

    monthly_by_case = protocol['monthly_delivered_by_case']
    actual_rows = monthly_by_case['actual']
    from collections import defaultdict
    annual = defaultdict(list)
    monthly_totals_match = True
    for row in actual_rows:
        entries = [(carrier, use, value) for use, carriers in row['carrier_kwh_by_service'].items()
                   for carrier, value in carriers.items()]
        monthly_totals_match &= same(math.fsum(value for _,_,value in entries), row['delivered_kwh'])
        for carrier, use, value in entries:
            annual[carrier,use].append(value)
    annual_delivered = {(carrier,use): value for carrier, uses in
        protocol['annual_delivered_by_carrier_and_use_kwh'].items() for use,value in uses.items()}
    annual_primary = {(carrier,use): value for carrier, uses in
        protocol['annual_primary_by_carrier_and_use_kwh'].items() for use,value in uses.items()}
    delivery = result['actual']['delivered_energy']
    energy_ok = (annual.keys() == annual_delivered.keys()
                 and all(same(math.fsum(values), annual_delivered[key]) for key,values in annual.items())
                 and same(math.fsum(annual_delivered.values()), delivery['annual_delivered_kwh']))
    primary_ok = (annual_primary.keys() == annual_delivered.keys()
        and all(same(value, annual_delivered[key]*CZ_NREN[key[0]]) for key,value in annual_primary.items())
        and same(math.fsum(annual_primary.values()), delivery['annual_nonrenewable_primary_kwh']))
    monthly_totals_match &= all(same(math.fsum(value
        for carriers in row['carrier_kwh_by_service'].values() for value in carriers.values()),
        row['delivered_kwh']) for role, months in monthly_by_case.items() if role != 'actual' for row in months)
    calendar = list(range(1,13))
    clock_ok = all([row['month'] for row in values] == calendar for values in monthly_by_case.values())
    thermal_ok = all([row['month'] for row in values] == calendar
        for zones in protocol['monthly_thermal_balance_by_zone'].values() for values in zones.values())
    requirements = protocol.get('requirement_assessment')
    alternative = protocol.get('alternative_review')
    identity = protocol['identification'].get('formal_identity')
    recommendation = protocol.get('recommendation_review')
    signature = protocol['signature_block']
    gain_sources = [row for zones in protocol['utilized_gain_sources_by_case_and_zone'].values()
                    for months in zones.values() for row in months]
    reference_auxiliary_ok = clock_ok and _monthly_reference_auxiliary_matches(
        protocol.get('reference_heating_auxiliary_by_purpose', {}), result['references'], monthly_by_case)
    checks = {
        'A': [] if identity else ['document_identity'],
        'B': [] if energy_ok else ['annual_carrier_service_balance'],
        'C': [] if primary_ok else ['annual_nonrenewable_primary_balance'],
        'D': [] if clock_ok and monthly_totals_match else ['monthly_calendar_and_service_balance'],
        'E': ([] if thermal_ok else ['monthly_zone_calendar'])
             + ([] if all(zone['monthly_gain_balance_checked']
                 for zones in protocol['annual_gain_operands_by_case_and_zone'].values()
                 for zone in zones.values()) else ['monthly_gain_balance'])
             + ([] if all(flow['monthly_balances_checked'] and flow['annual_building_balance_checked']
                 for flow in protocol['heating_flow_by_case'].values()) else ['monthly_heating_flow_balance'])
             + ([] if all(row['source_split_available'] for row in gain_sources) else ['internal_gain_source_split'])
             + ([] if all(row['reconciled'] for row in gain_sources) else ['utilized_gain_source_balance'])
             + ([] if protocol['section_E_working']['reconciled'] else ['annual_section_E_balance'])
             + ['formal_thermal_flow_attribution'],
        'F': ([] if protocol['mean_envelope'] is not None else ['mean_envelope']) + ['formal_envelope_schedule'],
        'G': ([] if all(schedule['annual_carrier_and_auxiliary_balances_checked']
                 for schedule in protocol['system_schedule_by_case'].values()) else ['annual_system_energy_balance'])
             + ([] if all(schedule.get('monthly_solar_thermal_balance_checked', True)
                 for schedule in protocol['system_schedule_by_case'].values()) else ['monthly_solar_thermal_balance'])
             + ([] if all(schedule['monthly_shared_source_balances_checked']
                 for schedule in protocol['system_schedule_by_case'].values()) else ['monthly_shared_source_balance'])
             + ([] if all(schedule['annual_thermal_transfer_balances_checked']
                 for schedule in protocol['system_schedule_by_case'].values()) else ['annual_system_thermal_transfer_balance'])
             + ([] if reference_auxiliary_ok else ['monthly_reference_heating_auxiliary_balance'])
             + (['reference_heating_auxiliary_source_evidence']
                if protocol.get('reference_heating_auxiliary_source_review', {}).get('verified') is False else [])
             + (['generator_nameplate_data'] if protocol['generator_ratings']['missing'] else [])
             + [service+'_nameplate_data' for service, entry in protocol['zone_equipment'].items()
                if entry['missing']]
             + ['formal_equipment_and_service_schedule'],
        'H': ([] if alternative and all(row['status'] != 'incomplete' for row in alternative['assessments'])
              else ['resolved_alternative_assessments']) + ([] if recommendation else ['calculated_recommendation']),
        'I': ([] if requirements and (not requirements['applicable']
             or requirements['all_applicable_requirements_satisfied'] is not None) else ['purpose_and_requirement_outcome']),
        'J': [] if recommendation else ['realization_costs_and_financing'],
        'K': [] if set(signature) == set(SIGNATURE_FIELDS) and not any(signature.values()) else ['blank_specialist_block'],
        'graphic': [] if identity and identity.get('postal_code') else ['graphical_postal_address'],
    }
    return dict(source_url=SOURCE_URL, source_basis='§ 9 a příloha 4 vyhlášky č. 264/2020 Sb.',
        sections={name: dict(title=SECTION_TITLES.get(name, 'Grafické znázornění'),
            status='incomplete' if missing else 'awaiting_specialist' if name=='K' else 'working_data_available',
            missing=missing) for name,missing in checks.items()},
        source_operands_verified=protocol.get('project_source_binding') is not None,
        annual_energy_balances_checked=energy_ok and primary_ok and clock_ok and monthly_totals_match,
        used_methods_independently_accepted=False, complete_unsigned_document_ready=False, can_issue=False)


def prepare_monthly(result, *, project_name, identity):
    """Project the current calculation and its actual operands into working sections."""
    from .penb_normative import CZ_NREN

    actual = result['actual']
    delivery = actual['delivered_energy']
    carriers_by_use = delivery['annual_carrier_kwh_by_service']
    delivered_by_carrier = {
        carrier: {use: carriers[carrier] for use, carriers in carriers_by_use.items() if carrier in carriers}
        for carrier in sorted({carrier for carriers in carriers_by_use.values() for carrier in carriers})
    }
    primary_by_carrier = {carrier: {use: energy*CZ_NREN[carrier] for use, energy in uses.items()}
                          for carrier, uses in delivered_by_carrier.items()}
    reference_keys = {'classification': 'reference', 'requirement': 'reference_requirement'}
    cases = {'actual': actual}
    cases.update({reference_keys[key]: ref['building'] for key, ref in result['references'].items()})
    dhw_operands = {
        key: dict(
            thermal_operands_by_owner={zid: zone['dhw_thermal_operands'] for zid, zone in case['zones'].items()
                                       if 'dhw_thermal_operands' in zone},
            recovery_audit=case.get('dhw_loss_recovery_audit'),
            reference_loss_audit=(result['references']['classification' if key=='reference' else 'requirement'].get('water_loss_audit')
                                  if key!='actual' else None),
        )
        for key, case in cases.items()
        if any('dhw_thermal_operands' in zone for zone in case['zones'].values())
    }
    heating_distribution = {key: dict(
        distribution=case.get('heating_distribution_audit'), pumps=case.get('heating_pump_audit'),
        shared_transfer=case.get('shared_supply_audit', {}).get('heating_transfer_by_zone'),
        independent_transfer={zid: zone['heating_thermal_operands'] for zid, zone in case['zones'].items()
                              if 'heating_thermal_operands' in zone and zid not in
                              case.get('shared_supply_audit', {}).get('heating_transfer_by_zone', {})})
        for key, case in cases.items() if 'heating_distribution_audit' in case or 'heating_pump_audit' in case
        or any('heating_thermal_operands' in zone for zone in case['zones'].values())}
    from .penb_document_contract import SIGNATURE_FIELDS
    annual_lighting = {zid: zone['annual_lighting_handoff'] for zid, zone in actual['zones'].items()
                       if 'annual_lighting_handoff' in zone}
    reference_lighting_redistribution = {}
    for purpose, reference in result['references'].items():
        audit = {zid: item for zid, item in (reference.get('lighting_audit') or {}).items()
                 if 'monthly_redistribution' in item or 'systems' in item}
        if audit:
            reference_lighting_redistribution[purpose] = audit
    protocol = dict(
        version='penb-monthly-working-protocol-1', calculation_interval='monthly',
        **(dict(module_4_annual_lighting_handoff=annual_lighting) if annual_lighting else {}),
        **(dict(module_4_reference_lighting_redistribution=reference_lighting_redistribution)
           if reference_lighting_redistribution else {}),
        **(dict(heating_distribution_by_case=heating_distribution) if heating_distribution else {}),
        **(dict(reference_heating_auxiliary_by_purpose={purpose: ref['heating_auxiliary_audit']
            for purpose, ref in result['references'].items() if 'heating_auxiliary_audit' in ref})
           if any('heating_auxiliary_audit' in ref for ref in result['references'].values()) else {}),
        **(dict(reference_heating_auxiliary_source_review=result['reference_heating_auxiliary_source_review'])
           if 'reference_heating_auxiliary_source_review' in result else {}),
        calculation_input_sha256=result['input_sha256'], project_id=result['project_id'],
        project_operands_sha256=result.get('project_operands_sha256'),
        project_source_binding=result.get('project_source_binding'),
        **(dict(project_solar_thermal_binding=result['project_solar_thermal_binding'])
           if 'project_solar_thermal_binding' in result else {}),
        revision=result['revision'], geometry_sha256=result['geometry_sha256'],
        identification=dict(project_name=project_name, declared_identity=identity,
            **(dict(formal_identity=result['formal_identity']) if 'formal_identity' in result else {})),
        energy_reference_area_m2=result['energy_reference_area_m2'],
        indicators=result['indicators'],
        graphical_indicator_data=_monthly_graphical_data(result, delivered_by_carrier),
        annual_delivered_by_carrier_and_use_kwh=delivered_by_carrier,
        annual_primary_by_carrier_and_use_kwh=primary_by_carrier,
        monthly_delivered_by_case={key: case['delivered_energy']['monthly'] for key, case in cases.items()},
        monthly_thermal_balance_by_zone={key: {zid: zone['monthly'] for zid, zone in case['zones'].items()}
                                         for key, case in cases.items()},
        envelope_inputs_by_zone={key: {zid: zone['envelope_inputs'] for zid, zone in case['zones'].items()}
                                 for key, case in cases.items()},
        interzone_partition_inputs_by_case={key: case['partition_inputs'] for key, case in cases.items()},
        envelope_schedule=result['envelope_schedule'],
        mean_envelope=result.get('mean_envelope'),
        mean_envelope_basis=result.get('mean_envelope_basis'),
        system_inputs_by_zone={key: {zid: dict(services=zone['service_inputs'], fans=zone.get('fan_electricity'))
                                     for zid, zone in case['zones'].items()} for key, case in cases.items()},
        system_schedule_by_case={role: _monthly_system_schedule(
            case, result.get('project_solar_thermal_binding') if role == 'actual' else None)
            for role, case in cases.items()},
        generator_ratings=result['generator_ratings'], zone_equipment=result['zone_equipment'],
        **(dict(module_3_future_fitout_handoff=result['module_3_future_fitout_handoff'])
           if 'module_3_future_fitout_handoff' in result else {}),
        **(dict(monthly_future_thermal_audit=result['monthly_future_thermal_audit'])
           if 'monthly_future_thermal_audit' in result else {}),
        **(dict(actual_reference_lighting_audit=result['actual_reference_lighting_audit'])
           if 'actual_reference_lighting_audit' in result else {}),
        dhw_loss_operands_by_case=dhw_operands,
        shared_supply_by_case={key: case['shared_supply_audit'] for key, case in cases.items()
                               if 'shared_supply_audit' in case},
        reference_primary_by_purpose={key: ref['primary'] for key, ref in result['references'].items()},
        requirement_assessment=result.get('requirement_assessment'),
        **(dict(alternative_review=result['alternative_review']) if 'alternative_review' in result else {}),
        **(dict(recommendation_review=result['recommendation_review']) if 'recommendation_review' in result else {}),
        working_sections={'A': 'identification',
                          'B': 'annual_delivered_by_carrier_and_use_kwh',
                          'C': 'annual_primary_by_carrier_and_use_kwh',
                          'D': 'monthly_delivered_by_case',
                          'E': 'monthly_thermal_balance_by_zone',
                          'F': 'envelope_inputs_by_zone',
                          'G': 'system_inputs_by_zone',
                          **({'H': 'alternative_review'} if 'alternative_review' in result else {}),
                          **({'I': 'requirement_assessment'} if result.get('requirement_assessment') is not None else {}),
                          **({'J': 'recommendation_review'} if 'recommendation_review' in result else {})},
        signature_block={key: '' for key in SIGNATURE_FIELDS},
        complete_protocol=False, can_issue=False)
    if 'mpo_hygienic_airflow_by_zone' in result:
        protocol['mpo_hygienic_airflow_by_zone'] = deepcopy(result['mpo_hygienic_airflow_by_zone'])
    if 'higher_mechanical_airflow_basis_by_zone' in result:
        protocol['higher_mechanical_airflow_basis_by_zone'] = deepcopy(result['higher_mechanical_airflow_basis_by_zone'])
    if 'mpo_horizontal_irradiation' in result:
        protocol['mpo_horizontal_irradiation'] = deepcopy(result['mpo_horizontal_irradiation'])
    if 'mpo_c5_shading_by_plane' in result:
        protocol['mpo_c5_shading_by_plane'] = deepcopy(result['mpo_c5_shading_by_plane'])
    if 'mpo_eq69_direct_shading_by_plane' in result:
        protocol['mpo_eq69_direct_shading_by_plane'] = deepcopy(result['mpo_eq69_direct_shading_by_plane'])
    if 'mpo_tilted_irradiation' in result:
        protocol['mpo_tilted_irradiation'] = deepcopy(result['mpo_tilted_irradiation'])
    if 'mpo_fixed_shading_aperture_review' in result:
        protocol['mpo_fixed_shading_aperture_review'] = deepcopy(result['mpo_fixed_shading_aperture_review'])
    if 'mpo_window_shade_schedule_sha256' in result:
        protocol['mpo_window_shade_schedule_sha256'] = result['mpo_window_shade_schedule_sha256']
    if 'mpo_window_shade_audit' in result:
        protocol['mpo_window_shade_audit'] = deepcopy(result['mpo_window_shade_audit'])
    protocol['annual_gain_operands_by_case_and_zone'] = _monthly_gain_operands(
        protocol['monthly_thermal_balance_by_zone'])
    protocol['heating_flow_by_case'] = {role: _monthly_heating_flow_summary(zones)
        for role, zones in protocol['monthly_thermal_balance_by_zone'].items()}
    protocol['utilized_gain_sources_by_case_and_zone'] = {
        role: {zone_id: _monthly_utilized_gain_sources(months) for zone_id, months in zones.items()}
        for role, zones in protocol['monthly_thermal_balance_by_zone'].items()}
    protocol['section_E_working'] = _monthly_section_e_working(protocol)
    protocol['document_readiness'] = _monthly_document_review(protocol, result)
    return protocol


def prepare(result,configuration):
    from . import penb_battery_project
    data=configuration.document_data
    systems=result['cases']['actual']['systems'];thermal=result['cases']['actual']['thermal']
    metadata=data.model_dump(mode='json') if data else None
    from . import penb_requirement_context
    requirements=None
    if configuration.requirement_route is not None:
        if configuration.requirement_exemption_scope is not None:
            requirements=penb_requirement_context.calculate(configuration,None)
        elif configuration.requirement_route.purpose=='existing_sale_or_rent':
            requirements=penb_requirement_context.calculate(configuration,result['indicators']['actual'])
        elif result.get('requirement_indicators') is not None:
            requirements=penb_requirement_context.calculate(configuration,result['requirement_indicators'])
    monthly=thermal.get('monthly_zone_balance')
    section_E=(result.get('interior_gain_attribution') or {}).get('section_E')
    from . import penb_gain_attribution
    section_E_available=penb_gain_attribution.complete_reporting_data(section_E,expected_actual_input_sha256=thermal.get('input_sha256'))
    from . import penb_protocol_acceptance
    technical_input=result if 'configuration' in result else {**result,'configuration':configuration.model_dump(mode='json')}
    technical=penb_protocol_acceptance.systems_table(technical_input)
    envelope=penb_protocol_acceptance.envelope_table(technical_input)
    missing_envelope=sorted({key for row in envelope['rows'] for key in row['missing_fields']})
    selected_grid_export=(systems.get('photovoltaic_grid_export') is not None or
        systems.get('CHP_PV_composition') is not None or
        systems.get('stored_photovoltaic_grid_export') is not None or
        systems.get('renewable_dispatch') is not None)
    net_service_data=not selected_grid_export or systems.get('net_primary_carrier_end_uses_kwh') is not None
    sections=[
        ('A','Identifikační údaje',bool(data),'Chybějí doložené strukturované identifikační údaje a vnější geometrické charakteristiky.'),
        ('B','Celková dodaná energie',True,None),
        ('C','Neobnovitelná primární energie',net_service_data,
         'Souhrnný zápočet skutečného přetoku je dostupný, ale při nulovém hrubém váženém základu není doložené rozdělení čistého výsledku mezi služby.'),
        ('D','Roční průběh dodané energie',True,None),
        ('E','Bilance tepelných toků',section_E_available,'Chybí úplná zdrojová bilance vybrané konvence E; podepsané toky samy nenahrazují využitelné zisky a nepodporované režimy zůstávají výslovné.'),
        ('F','Obálka budovy',envelope['complete_row_data'],
         'Chybějí doložené údaje obálky pro část F: '+', '.join(missing_envelope)),
        ('G','Technické systémy budovy',technical['complete_row_data'],
         'Chybějí doložené údaje technických systémů pro příslušné větve části G; roční energie, dostupný výkon ani tepelná špička nenahrazují jmenovité údaje.'),
        ('H','Doporučení a alternativní systémy',bool(result.get('alternative_review',{}).get('complete_inputs')),'Úplné návrhy a jejich synergické přepočty nejsou doložené.'),
        ('I','Plnění závazných požadavků',requirements is not None and (not requirements['applicable'] or requirements['all_applicable_requirements_satisfied'] is not None),'Pracovní klasifikace nenahrazuje úplné ověření použitelného režimu požadavků a všech povinných ukazatelů.'),
        ('J','Ostatní údaje',bool(data),'Chybějí doložené údaje o zařazení do projektové dokumentace.'),
        ('K','Energetický specialista',False,'Identita, oprávnění, evidence a podpis specialisty zůstávají prázdné pro odborné převzetí.')]
    section_rows=[dict(id=id_,title=title,data_available=available,calculation_validated=False,
        calculation_status='not_applicable' if id_ in ['A','J','K'] else 'method_acceptance_not_established',
        required_for_complete_unsigned=id_!='K',
        status='awaiting_specialist' if id_=='K' else 'working_data_available' if available else 'incomplete',reason=None if available else reason)
        for id_,title,available,reason in sections]
    from . import penb_verification_scope
    readiness=penb_verification_scope.document_readiness(section_rows)
    envelope_area = result['envelope_actual']['area_m2']
    if 'mixed_boundary_area' in result:
        from .penb_mixed_boundary_area import reporting_area
        envelope_area = reporting_area(result['mixed_boundary_area'], 'source_m2')
    geometry=dict(energy_reference_area_m2=result['energy_reference_area_m2'],
        envelope_area_m2=envelope_area,external_conditioned_volume_m3=data.external_conditioned_volume_m3 if data else None,
        envelope_to_volume_m_inv=envelope_area/data.external_conditioned_volume_m3 if data else None)
    shade = (result.get('solar_audit') or {}).get('element_shading_audit') or {}
    near_shading = [row for row in shade.get('planes', ()) if 'near_shading_geometry' in row]
    higher_airflow = {zone_id: zone.higher_mechanical_airflow.source_basis.model_dump(mode='json')
                      for zone_id, zone in configuration.zones.items()
                      if zone.higher_mechanical_airflow is not None}
    from .penb_document_contract import CURRENT_TEMPLATE_SOURCE
    return dict(version='penb-protocol-data-2',source_url=PROTOCOL,source_artwork_current_version_verified=True,
        current_template_source=deepcopy(CURRENT_TEMPLATE_SOURCE),
        source_attestation_is_not_rendered_document_acceptance=True,
        metadata=metadata,geometry=geometry,sections=section_rows,envelope_table=envelope,
        **(dict(near_window_shading=dict(method=shade['near_method'], planes=deepcopy(near_shading)))
           if near_shading else {}),
        **(dict(higher_mechanical_airflow_basis_by_zone=higher_airflow) if higher_airflow else {}),
        monthly_zone_balance=monthly,section_E=deepcopy(section_E),requirement_assessment=requirements,
        reference_calculations=result.get('reference_calculations',{}),
        requirement_indicators=result.get('requirement_indicators'),
        interior_gain_attribution=result.get('interior_gain_attribution'),
        annual_delivered_by_carrier_and_use_kwh=systems['carrier_end_uses_kwh'],
        annual_primary_by_carrier_and_use_kwh=systems['primary_carrier_end_uses_kwh'],
        **(dict(photovoltaic_battery_subsystem_summary=penb_battery_project.presentation(
                systems['photovoltaic_battery_subsystem'])) if systems.get('photovoltaic_battery_subsystem') else {}),
        **(dict(photovoltaic_thermal_preheater_summary=thermal_preheater_summary(
                systems['photovoltaic_thermal_store'])) if systems.get('photovoltaic_thermal_store') else {}),
        **(dict(renewable_source_allocation_summary=deepcopy(systems['renewable_dispatch']['source_summary']))
            if systems.get('renewable_dispatch')else {}),
        **(dict(annual_primary_by_carrier_and_use_scope='gross_before_grid_export_credit',
            annual_net_primary_by_carrier_and_use_kwh=deepcopy(systems.get('net_primary_carrier_end_uses_kwh')),
            annual_net_service_allocation_source='ISO52000 AnnexE E13/E14',
            net_carrier_breakdown_scope='proportional_presentation_not_changed_carrier_factors',
            grid_export_credit_kwh=systems['export_credit_kwh']) if selected_grid_export else {}),
        monthly=systems['monthly'],heating_need_kwh=thermal['annual_heating_need_kwh'],
        **(dict(heating_need_boundary=result['heating_need_views']['actual'])
            if result.get('heating_need_views',{}).get('actual') else {}),
        cooling_need_kwh=thermal['annual_cooling_need_kwh'],
        signature_block=dict(specialist='',authorization_number='',company='',phone='',email='',
            designated_person='',designated_person_authorization_number='',
            signature='',enex_record_number='',issue_date='',valid_until=''),
        all_required_data_available=all(r['data_available'] for r in section_rows if r['required_for_complete_unsigned']),
        **readiness,
        can_generate_complete_unsigned_penb=False,can_issue=False,enex=protocol_enex_snapshot(result))
