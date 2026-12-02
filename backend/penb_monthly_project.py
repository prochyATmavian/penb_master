"""Bind explicitly sourced monthly inputs to the current closed project geometry."""
import math
from lxml import etree
from pydantic import Field, model_validator

from .models import Model
from . import penb_monthly_boundaries
from . import penb, penb_czech, penb_exchange, penb_monthly_balance, penb_reference_values, source_data
from .penb_normative import Basis
from .penb_energy_carriers import InputCarrier
from .penb_equipment_metadata import VentilationMetadata
from .penb_document import BuildingDocumentIdentity, RecommendedMeasure
from .penb_alternative_models import SourceRef, Family, FAMILIES
from . import penb_alternative_intake as intake, store
from . import penb_envelope, penb_requirements
from .penb_solar_weather import (DistantShading, RectangularWindowShading, direct_shading,
                                rectangular_window_sunlit_fraction, rectangular_window_dimensions as dimensions_from_points,
                                validate_skyline_datum)
from .penb_solar_acceptance import SolarSourceValue
from .penb_assessment_models import GlazingOptics
from .penb_solar_shading import (ObstacleCoefficient, annex_f_weighted_factor,
                                c5_aggregate_coefficient, fixed_obstacle_irradiance,
                                monthly_irradiance_ratios)
from typing import Annotated, Literal


class ExteriorReference(Model):
    source_basis: Basis
    design_outdoor_c: float = Field(strict=True, ge=-60, le=5)
    zone_design_temperatures_c: dict[str, float]
    vertical_window_area_m2: float | None = Field(default=None, strict=True, ge=0, le=1e6)
    vertical_facade_area_m2: float | None = Field(default=None, strict=True, gt=0, le=1e6)
    selections: dict[str, penb_reference_values.Selection] | None = None


Positive = Annotated[float, Field(strict=True, gt=0, le=1e8)]


class GroundConstructionU(Model):
    source_basis: Basis
    u_w_m2k: float = Field(strict=True, gt=0, le=20)


class MeanEnvelope(Model):
    source_basis: Basis
    exterior_areas_m2: dict[str, Positive]
    ground_areas_m2: dict[str, Positive]
    ground_construction_u: dict[str, GroundConstructionU] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    ground_design_conductance_by_case_w_k: dict[Literal['actual', 'classification', 'requirement'], dict[str, Positive]]
    ground_boundary: Literal['source_design_conductance_with_reference_floor_minimum_included']
    actual_bridge_boundary: Literal['monthly_outdoor_bridge_sum_covers_all_design_envelope_bridges_once']


    @model_validator(mode='after')
    def known_ground_constructions(self):
        if self.ground_construction_u is not None and not self.ground_construction_u.keys() <= self.ground_areas_m2.keys():
            raise ValueError('Doklad U zemní konstrukce odkazuje na neznámou zemní plochu.')
        return self


REGISTRY = 'monthly_source_cases'


class MonthlyTechnicalExclusion(Model):
    family: Family
    conclusion: Literal['installation_or_connection_not_feasible']
    finding: str = Field(min_length=20, max_length=3000)
    assessor: str = Field(min_length=3, max_length=400)
    source_basis: Basis


class MonthlyExclusions(Model):
    baseline_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    assessments: list[MonthlyTechnicalExclusion] = Field(min_length=4, max_length=4)

    @model_validator(mode='after')
    def all_families(self):
        if {assessment.family for assessment in self.assessments} != FAMILIES:
            raise ValueError('Doložte právě jedno technické posouzení pro každou ze čtyř alternativ.')
        return self


class MonthlyDiscountTiming(Model):
    source_basis: Basis
    real_annual_rate: float = Field(strict=True, ge=0, le=1)
    convention: Literal['repeat_source_year_month_end_energy_and_year_end_maintenance']


class MonthlyFeasibleAlternative(Model):
    family: Literal['district_heat', 'heat_pump']
    conclusion: Literal['technically_feasible']
    finding: str = Field(min_length=20, max_length=3000)
    assessor: str = Field(min_length=3, max_length=400)
    source_basis: Basis
    building: penb_monthly_balance.Building
    replacement: penb_monthly_balance.Building | None = None
    investment_czk: float = Field(strict=True, ge=0, le=1e14)
    lifetime_years: float = Field(strict=True, gt=0, le=500)
    annual_fixed_om_delta_czk: float = Field(strict=True, ge=-1e14, le=1e14)
    before_prices_czk_kwh: dict[str, penb_monthly_balance.MonthSeries]
    after_prices_czk_kwh: dict[str, penb_monthly_balance.MonthSeries]

    before_fixed_energy_charges_czk: penb_monthly_balance.MonthSeries | None = Field(
        default=None, exclude_if=lambda value: value is None)
    after_fixed_energy_charges_czk: penb_monthly_balance.MonthSeries | None = Field(
        default=None, exclude_if=lambda value: value is None)

    discount_timing: MonthlyDiscountTiming | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def comparison_roles(self):
        if (self.before_fixed_energy_charges_czk is None) != (self.after_fixed_energy_charges_czk is None):
            raise ValueError('Stálé energetické platby vyžadují samostatný rozpis pro obě porovnávané varianty.')
        if (self.replacement is not None) != (self.family == 'district_heat'):
            raise ValueError('Dálkové teplo vyžaduje samostatný návrh náhradního zdroje.')
        return self


class HourlyMonthlyAlternative(Model):
    family: Literal['renewables', 'cogeneration']
    conclusion: Literal['technically_feasible_hourly']
    source_basis: Basis
    study_id: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    candidate_id: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    hourly_baseline_configuration_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class MonthlyAlternatives(Model):
    baseline_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    assessments: list[Annotated[MonthlyTechnicalExclusion | MonthlyFeasibleAlternative | HourlyMonthlyAlternative,
        Field(discriminator='conclusion')]] = Field(min_length=4, max_length=4)

    @model_validator(mode='after')
    def all_families(self):
        if {item.family for item in self.assessments} != FAMILIES:
            raise ValueError('Měsíční část H vyžaduje právě jeden závěr pro každou alternativu.')
        return self


class MonthlyRecommendation(Model):
    baseline_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    source_basis: Basis
    measures: list[RecommendedMeasure] = Field(min_length=1, max_length=100)
    realization: str = Field(min_length=10, max_length=4000)
    costs: str = Field(min_length=10, max_length=4000)
    financing: str = Field(min_length=10, max_length=4000)
    building: penb_monthly_balance.Building

    @model_validator(mode='after')
    def measure_inventory(self):
        if len({measure.id for measure in self.measures}) != len(self.measures):
            raise ValueError('Měsíční soubor vyžaduje jedinečná ID opatření.')
        return self


class MonthlyGeneratorRating(Model):
    service: Literal['heating', 'dhw', 'shared']
    zone_id: str | None = None
    source_id: str | None = None
    kind: Literal['boiler', 'resistance', 'heat_pump', 'district']
    carrier: InputCarrier
    nominal_output_kw: float = Field(strict=True, gt=0, le=1e6)
    source_basis: Basis

    @model_validator(mode='after')
    def target(self):
        if self.service == 'shared':
            valid = bool(self.source_id) and self.zone_id is None
        else:
            valid = bool(self.zone_id) and self.source_id is None
        if not valid:
            raise ValueError('Jmenovitý údaj vyžaduje zónu a službu nebo ID společného zdroje.')
        return self

    def key(self):
        return self.service, self.source_id if self.service == 'shared' else self.zone_id


def _monthly_generator_ratings(building, declared, binding, *, future_services=None):
    expected = {}
    if building.shared_supply is not None:
        expected = {('shared', source.id): (source.carrier, source.kind)
                    for source in building.shared_supply.sources}
    shared = building.shared_owners()
    for zone_id, zone in building.zones.items():
        future = (future_services or {}).get(zone_id, {})
        if zone_id not in shared['heating'] and 'heating' not in future:
            expected['heating', zone_id] = zone.services.heating.carrier, None
        if zone_id not in shared['dhw'] and zone.services.dhw is not None and 'dhw' not in future:
            expected['dhw', zone_id] = zone.services.dhw.supply.carrier, None
    rows = {}
    hashes = set(binding['source_hashes'].values()) if binding else set()
    for item in declared:
        key = item.key()
        if key in rows or key not in expected:
            raise ValueError('Jmenovitý údaj zdroje je duplicitní nebo nepatří aktivní větvi.')
        carrier, kind = expected[key]
        if item.carrier != carrier or (kind is not None and item.kind != kind):
            raise ValueError('Jmenovitý údaj neodpovídá druhu nebo energonositelu aktivního zdroje.')
        if item.source_basis.sha256 not in hashes:
            raise ValueError('Jmenovitý údaj zdroje vyžaduje originál v přezkoumaných měsíčních podkladech.')
        rows[key] = item.model_dump(mode='json')
    return dict(records=list(rows.values()), missing=[dict(service=service, target=target)
        for service,target in sorted(expected.keys()-rows.keys())])


class MonthlyLightingMetadata(Model):
    light_source_type: str = Field(min_length=1, max_length=500, pattern=r'\S')
    average_required_illuminance_lx: float = Field(strict=True, gt=0, le=1e5)
    source_basis: Basis


def _monthly_fan_nominal_flow(fans):
    if isinstance(fans, penb_monthly_balance.MonthlyFanSystems):
        designs = [unit.fans.operating_design for unit in fans.systems.values()]
        if all(design is not None for design in designs):
            return math.fsum(design.nominal_flow_m3_h for design in designs)
        return None
    design = getattr(fans, 'operating_design', None)
    return design.nominal_flow_m3_h if design is not None else None


def _monthly_fan_source_hashes(fans):
    if isinstance(fans, penb_monthly_balance.MonthlyFanSystems):
        hashes = {fans.source_basis.sha256}
        for unit in fans.systems.values():
            hashes.update((unit.source_basis.sha256, unit.fans.source_basis.sha256))
            hashes.update(_monthly_fan_source_hashes(unit.fans))
        return hashes
    design = getattr(fans, 'operating_design', None)
    return design.source_hashes() | {fans.source_basis.sha256} if design is not None else set()


def _monthly_zone_equipment(building, ventilation, lighting, binding, *,
        reference_lighting_zones=(), future_ventilation_zones=()):
    active = dict(ventilation={zid for zid, zone in building.zones.items()
                               if zone.fans is not None and zid not in future_ventilation_zones},
                  lighting={zid for zid, zone in building.zones.items() if zone.services.lighting is not None} | set(reference_lighting_zones))
    hashes = set(binding['source_hashes'].values()) if binding else set()
    ventilation = dict(ventilation)
    for zone_id in active['ventilation'] - ventilation.keys():
        fans = building.zones[zone_id].fans
        nominal_flow = _monthly_fan_nominal_flow(fans)
        if nominal_flow is not None:
            ventilation[zone_id] = VentilationMetadata(
                nominal_flow_m3_h=nominal_flow, source_basis=fans.source_basis)
    result = {}
    for service, declared in (('ventilation', ventilation), ('lighting', lighting)):
        if not declared.keys() <= active[service]:
            raise ValueError('Údaj zařízení nepatří aktivní měsíční službě zóny.')
        if any(item.source_basis.sha256 not in hashes for item in declared.values()):
            raise ValueError('Údaj zařízení vyžaduje originál v přezkoumaných měsíčních podkladech.')
        result[service] = dict(records={zid: item.model_dump(mode='json') for zid,item in declared.items()},
                               missing=sorted(active[service]-declared.keys()))
    for zone_id, metadata in ventilation.items():
        fans = building.zones[zone_id].fans
        nominal_flow = _monthly_fan_nominal_flow(fans)
        if nominal_flow is not None and not math.isclose(
                metadata.nominal_flow_m3_h, nominal_flow,
                rel_tol=1e-10, abs_tol=1e-8):
            raise ValueError('Jmenovitý průtok v části G neodpovídá doloženému návrhu ventilátoru.')
    return result


class ClosedShadeInterval(Model):
    first_hour: int = Field(strict=True, ge=1, le=8760)
    last_hour: int = Field(strict=True, ge=1, le=8760)


class HourlyWindowShade(Model):
    source_basis: Basis
    closed_to_open_solar_transmittance: float = Field(strict=True, ge=0, le=1)
    closed_intervals: list[ClosedShadeInterval] | None = Field(
        default=None, max_length=4380, exclude_if=lambda value: value is None)
    iso_manual_initial_closed: bool | None = Field(
        default=None, strict=True, exclude_if=lambda value: value is None,
        description='Počáteční stav při řízení podle ISO 52016. Zavření nad 300 W/m², otevření pod 200 W/m².')

    @model_validator(mode='after')
    def ordered(self):
        if (self.closed_intervals is None) == (self.iso_manual_initial_closed is None):
            raise ValueError('Clona vyžaduje právě jeden rozvrh nebo počáteční stav řízení podle ozáření.')
        previous_end = 0
        for interval in self.closed_intervals or ():
            if not previous_end < interval.first_hour <= interval.last_hour:
                raise ValueError('Rozvrh clony vyžaduje vzestupné nepřekrývající se intervaly.')
            previous_end = interval.last_hour
        return self


class Inputs(Model):
    geometry_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    comparison: penb_monthly_balance.Comparison
    mpo_hygienic_airflow: dict[str, Annotated[float, Field(strict=True, ge=0, le=1e6)] | None] = Field(
        default_factory=dict, max_length=100, exclude_if=lambda value: not value,
        description='Zóny pro odvození průtoku z profilu MPO. Zadejte návrhový počet osob, pro Zdr1 počet lůžek, pro Sport5, Vzd8 nebo Zdr7 doloženou plochu v m², pro profil ACH null.')
    mpo_unshaded_horizontal_planes: list[str] = Field(default_factory=list, max_length=50,
        exclude_if=lambda value: not value,
        description='Roviny s globálním vodorovným ozářením MPO před započtením stínění.')
    mpo_unshaded_tilted_planes: list[str] = Field(default_factory=list, max_length=50,
        exclude_if=lambda value: not value,
        description='Roviny s ozářením MPO přepočteným existující Perezovou metodou bez stínění.')
    mpo_distant_shading_by_plane: dict[str, DistantShading] = Field(default_factory=dict, max_length=50,
        exclude_if=lambda value: not value,
        description='Doložené překážky podle azimutu, společné pro všechny plochy dané šikmé či svislé roviny.')
    mpo_c5_shading_by_plane: dict[str, SolarSourceValue] = Field(default_factory=dict, max_length=50,
        exclude_if=lambda value: not value,
        description='Samostatná souhrnná volba C.5(a) pro ověřené roviny, bez současné geometrické korekce.')
    mpo_eq69_direct_shading_by_plane: dict[str, SolarSourceValue] = Field(default_factory=dict, max_length=50,
        exclude_if=lambda value: not value,
        description='Doložený přímý činitel rovnice 69 pro samostatnou šikmou nebo svislou rovinu oken.')
    mpo_near_shading_by_plane: dict[str, RectangularWindowShading] = Field(default_factory=dict, max_length=50,
        exclude_if=lambda value: not value,
        description='Kolmý přesah a boční clony s volitelným odsazením od hran jednoho svislého obdélníkového okna.')
    mpo_aperture_fixed_shading_by_role: dict[Literal['actual', 'classification', 'requirement'],
        dict[str, bool]] = Field(default_factory=dict,exclude_if=lambda value: not value,
        description='Pro každou plochu určete, zda její solární apertura již zahrnuje pevné stínění.')
    mpo_unshaded_window_optics_by_role: dict[Literal['actual', 'classification', 'requirement'],
        dict[str, GlazingOptics]] = Field(default_factory=dict,exclude_if=lambda value: not value,
        description='Doložená optika skla bez pevného stínění pro numerickou kontrolu apertury.')
    mpo_hourly_window_shades: dict[Literal['actual', 'classification', 'requirement'],
                                  dict[str, HourlyWindowShade]] = Field(default_factory=dict,
        exclude_if=lambda value: not value,
        description='Rozvrh zavření podle ID okna a výpočtové role v hodinách standardního kalendáře MPO.')
    exterior_reference: ExteriorReference | None = None
    requirement_route: penb_requirements.Route | None = None
    mean_envelope: MeanEnvelope | None = None
    ventilation_ratings: dict[str, VentilationMetadata] = Field(default_factory=dict, max_length=200,
        exclude_if=lambda value: not value)
    lighting_ratings: dict[str, MonthlyLightingMetadata] = Field(default_factory=dict, max_length=200,
        exclude_if=lambda value: not value)
    generator_ratings: list[MonthlyGeneratorRating] = Field(default_factory=list, max_length=200,
        exclude_if=lambda value: not value)
    technical_exclusions: MonthlyExclusions | None = Field(default=None, exclude_if=lambda v:v is None)
    alternatives: MonthlyAlternatives | None = Field(default=None, exclude_if=lambda v:v is None)
    document_identity: BuildingDocumentIdentity | None = Field(default=None, exclude_if=lambda v:v is None)
    recommendation: MonthlyRecommendation | None = Field(default=None, exclude_if=lambda v:v is None)


class Request(Inputs):
    revision: int = Field(strict=True, ge=0)
    source_ref: SourceRef | None = Field(default=None, exclude_if=lambda value: value is None)


class ProtocolVerification(Model):
    request: Request
    protocol_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class Registration(Model):
    revision: int = Field(strict=True, ge=0)
    case_id: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    inputs: Inputs


def register(doc, request):
    from copy import deepcopy

    intake._revision(doc, request.revision)
    audit = penb_exchange.geometry_exchange(doc)['audit']
    if not audit['schema_valid'] or request.inputs.geometry_sha256 != audit.get('xml_sha256'):
        raise ValueError('Zdrojové měsíční zadání musí patřit aktuální geometrii.')
    value = request.inputs.model_dump(mode='json')
    data = deepcopy(doc.penb or {})
    cases = data.setdefault(REGISTRY, {})
    previous = cases.get(request.case_id)
    if previous is not None and intake.digest(previous) != intake.digest(value):
        raise ValueError('Zdrojové zadání s tímto ID už existuje; zvolte ID nové varianty.')
    if previous is None:
        cases[request.case_id] = value
        draft = doc.model_copy(update={'penb': data})
        doc = store.save(draft, expected=request.revision, actor='penb-monthly-source',
                         description='Registrace úplných měsíčních vstupů PENB')
    return dict(project_id=doc.id, revision=doc.revision,
        target_path=f'/penb/{REGISTRY}/{request.case_id}', inputs_sha256=intake.digest(value),
        inputs=value, source_fact_created=False, can_issue=False)


def _source_binding(doc, request, source_review):
    ref = request.source_ref
    if ref is None:
        return None
    prefix = f'/penb/{REGISTRY}/'
    case_id = ref.target_path.removeprefix(prefix)
    if case_id == ref.target_path or '/' in case_id or case_id not in (doc.penb or {}).get(REGISTRY, {}):
        raise ValueError('Odkaz musí mířit na celé registrované měsíční zadání projektu.')
    raw, binding = intake._ref(doc, source_review, ref)
    supplied = request.model_dump(mode='json', exclude={'revision', 'source_ref'})
    digest = intake.digest(supplied)
    if intake.digest(raw) != digest:
        raise ValueError('Předané měsíční vstupy se liší od doloženého zdrojového zadání.')
    return dict(binding, inputs_sha256=digest, source_page_binding_verified=True)


def _reference_heating_auxiliary_sources(comparison, binding):
    inputs = comparison.reference_heating_auxiliary
    if inputs is None:
        return None
    hashes = set(binding['source_hashes'].values()) if binding is not None else set()
    by_purpose = {}
    for purpose, zones in inputs.items():
        by_purpose[purpose] = {}
        for zone_id, spec in zones.items():
            source = spec.source_basis
            matched = source.sha256 in hashes
            if binding is not None and not matched:
                raise ValueError(f'Referenční pomocná energie {purpose}/{zone_id} vyžaduje originál v přezkoumaných měsíčních podkladech.')
            by_purpose[purpose][zone_id] = dict(source_basis=source.model_dump(mode='json'),
                                                matched_reviewed_source=matched)
    return dict(by_purpose=by_purpose, verified=binding is not None)


def _technical_assessments(doc, request, binding, actual_result, effective_actual):
    from .penb_measures import Alternative, calculate

    if request.technical_exclusions is not None and request.alternatives is not None:
        raise ValueError('Zadejte jen jeden soupis měsíční části H.')
    exclusions = request.alternatives or request.technical_exclusions
    if exclusions is None:
        return None
    if binding is None:
        raise ValueError('Technické závěry části H vyžadují doložený úplný zdrojový údaj.')
    baseline_sha = intake.digest(request.comparison.actual.model_dump(mode='json'))
    effective_sha = intake.digest(effective_actual.model_dump(mode='json'))
    if exclusions.baseline_sha256 not in (baseline_sha, effective_sha):
        raise ValueError('Technické posouzení patří k jinému měsíčnímu výchozímu stavu.')
    hashes = set(binding['source_hashes'].values())
    rows = []
    evaluated = False
    for item in exclusions.assessments:
        if item.source_basis.sha256 not in hashes:
            raise ValueError('Zdroj technického závěru chybí mezi originály přezkoumaného měsíčního zadání.')
        if isinstance(item, HourlyMonthlyAlternative):
            rows.append(_hourly_alternative(doc, request, item))
            evaluated = True
            continue
        if isinstance(item, MonthlyFeasibleAlternative):
            if item.discount_timing is not None and item.discount_timing.source_basis.sha256 not in hashes:
                raise ValueError('Zdroj měsíčního diskontování chybí mezi přezkoumanými originály.')
            rows.append(_feasible_alternative(effective_actual, actual_result, item,
                inherited_shades=request.mpo_hourly_window_shades.get('actual'),comparison=request.comparison))
            evaluated = True
            continue
        row = calculate(Alternative(id=item.family, system=item.family,
            technically_feasible=False, technical_basis=item.source_basis))
        rows.append(dict(row, documented_technical_finding=item.model_dump(mode='json')))
    return dict(assessments=rows, baseline_sha256=exclusions.baseline_sha256, evidence_binding_verified=True,
                annual_alternative_calculation_performed=evaluated, can_issue=False)


def _hourly_alternative(doc, request, item):
    from . import penb_alternative_study as studies

    preview_request = studies.PreviewRequest(revision=request.revision, study_id=item.study_id)
    source_doc, study, source = studies._source(doc.id, preview_request)
    if (source_doc.model_dump_json() != doc.model_dump_json() or not source['source_intake_complete']):
        raise ValueError('Hodinová alternativa vyžaduje aktuální zdrojovou studii stejného projektu.')
    proposal = next((c for c in study.candidates if c.id == item.candidate_id), None)
    if (proposal is None or proposal.family != item.family or proposal.source_basis != item.source_basis
            or proposal.technical.declaration != 'proposed_feasible'):
        raise ValueError('Hodinový návrh neodpovídá doložené měsíční části H.')
    preview = studies.preview(doc.id, preview_request)
    row = next(r for r in preview['candidates'] if r['id'] == proposal.id)
    if not row['ready_to_calculate']:
        raise ValueError('Hodinový návrh není připravený: '+str(row.get('reason') or row['state']))
    binding = row['binding']
    if binding['before_configuration_sha256'] != item.hourly_baseline_configuration_sha256:
        raise ValueError('Hodinový výchozí stav se liší od doložené vazby části H.')
    provider = studies._provider(proposal.design.provider_id)
    prepared = provider.prepare(doc.id, request.revision, item.study_id, proposal.id)
    if prepared['binding'] != binding:
        raise ValueError('Hodinový návrh se po přípravě změnil.')
    baseline = prepared['before']['compiled']
    if baseline['geometry_audit']['xml_sha256'] != request.geometry_sha256:
        raise ValueError('Hodinový výchozí stav musí vycházet ze stejné analytické geometrie.')
    hourly_zones = {zone.id: zone for zone in baseline['actual'].zones}
    area = math.fsum(z.energy_reference_area_m2 for z in request.comparison.zones.values())
    if (not math.isclose(baseline['energy_reference_area_m2'], area, rel_tol=1e-8, abs_tol=1e-8)
            or hourly_zones.keys() != request.comparison.zones.keys()):
        raise ValueError('Hodinový a měsíční výchozí stav musí mít shodnou EVP a identifikátory zón.')
    zone_services = baseline['services']['zones']
    for zone_id, monthly_zone in request.comparison.actual.zones.items():
        if (not math.isclose(hourly_zones[zone_id].floor_area_m2, monthly_zone.floor_area_m2,
                            rel_tol=1e-8, abs_tol=1e-8)
                or zone_services[zone_id]['residential'] != request.comparison.zones[zone_id].residential):
            raise ValueError('Hodinový a měsíční výchozí stav se liší plochou nebo obytným využitím zóny '+zone_id+'.')
    calculated = provider.run(doc.id, request.revision, item.study_id, proposal.id)
    fresh = studies._review_pair(doc.id, preview_request, proposal, calculated)
    if fresh['binding'] != binding:
        raise ValueError('Výsledný hodinový návrh se liší od doloženého zadání.')
    return dict(fresh['comparison']['derived_assessment'],
        calculation_interval='hourly', hourly_study_id=item.study_id,
        hourly_candidate_id=proposal.id, hourly_source_binding=binding,
        before_and_after_calculated_hourly=True)


def _matched_variant(actual, proposed, *, supply_only=False):
    pairs = lambda building: {frozenset((p.zone_a, p.zone_b)) for p in building.partitions}
    if (actual.zones.keys() != proposed.zones.keys() or pairs(actual) != pairs(proposed)
            or actual.occupancy_calendar != proposed.occupancy_calendar):
        raise ValueError('Srovnávaná varianta musí zachovat zóny a dvojice jejich tepelných kontaktů.')
    if supply_only:
        def conductances(building):
            return {frozenset((p.zone_a, p.zone_b)): p.conductance_w_k for p in building.partitions}

        if conductances(actual) != conductances(proposed):
            raise ValueError('Varianta zdroje musí zachovat vodivosti mezizónových konstrukcí.')
    for zid, zone in proposed.zones.items():
        baseline = actual.zones[zid]
        geometry = lambda z: {surface.id: (surface.kind, surface.area_m2, surface.solar_plane)
                              for surface in z.surfaces}
        if (geometry(zone) != geometry(baseline) or zone.floor_area_m2 != baseline.floor_area_m2
                or (zone.ground is None) != (baseline.ground is None)
                or zone.heating_setpoint_c != baseline.heating_setpoint_c
                or zone.heating_intermittency != baseline.heating_intermittency
                or [m.model_dump(exclude={'system_gain_boundary'}) for m in zone.unoccupied_months]
                   != [m.model_dump(exclude={'system_gain_boundary'}) for m in baseline.unoccupied_months]
                or zone.climate != baseline.climate or zone.climate_basis != baseline.climate_basis
                or zone.profile_basis != baseline.profile_basis
                or [(m.internal_gains_w, m.internal_gain_sources) for m in zone.operation]
                    != [(m.internal_gains_w, m.internal_gain_sources) for m in baseline.operation]):
            raise ValueError('Měsíční srovnání opatření vyžaduje shodnou geometrii, klima a typické užívání.')
        if supply_only:
            unchanged = {'surfaces', 'ground', 'outdoor_bridges_w_k', 'capacity_j_m2k',
                         'air_capacity_wh_m3k', 'utilization_a0', 'utilization_tau0_h',
                         'operation', 'fans', 'window_shades'}
            old_inputs = baseline.model_dump(include=unchanged)
            new_inputs = zone.model_dump(include=unchanged)
            for inputs in (old_inputs, new_inputs):
                inputs['surfaces'].sort(key=lambda surface: surface['id'])
            if old_inputs != new_inputs:
                raise ValueError('Varianta zdroje musí zachovat obálku, větrání a parametry tepelné bilance.')
        if zone.services is None:
            raise ValueError('Srovnávaná varianta vyžaduje měsíční služby každé zóny.')
        if supply_only and zone.services.lighting != baseline.services.lighting:
            raise ValueError('Varianta zdroje musí zachovat osvětlení.')
        water, old_water = zone.services.dhw, baseline.services.dhw
        if (water is None) != (old_water is None) or (water is not None and (
                water.drawn_l != old_water.drawn_l
                or water.unoccupied_full_month_drawn_l != old_water.unoccupied_full_month_drawn_l
                or water.temperature_lift_k != old_water.temperature_lift_k)):
            raise ValueError('Měsíční srovnání opatření vyžaduje shodný odběr teplé vody.')


def _monthly_cost(delivery, prices, fixed_charges):
    result = []
    for i, month in enumerate(delivery['monthly']):
        amount = []
        for carriers in month['carrier_kwh_by_service'].values():
            for carrier, kwh in carriers.items():
                if carrier == 'ambient' or not kwh:
                    continue
                if carrier not in prices:
                    raise ValueError('Chybí měsíční cena nakupovaného energonositele: '+carrier)
                amount.append(kwh*prices[carrier][i])
        variable = math.fsum(amount)
        fixed = fixed_charges[i] if fixed_charges is not None else 0.
        result.append(dict(month=month['month'], variable_czk=variable, fixed_czk=fixed,
                           total_czk=math.fsum((variable, fixed))))
    return result


def _discount_monthly_costs(before, after, item):
    timing = item.discount_timing
    district = item.family == 'district_heat'
    direction = -1. if district else 1.
    flows = [direction*math.fsum((old['total_czk'], -new['total_czk'],
               -item.annual_fixed_om_delta_czk if old['month'] == 12 else 0.))
             for old,new in zip(before, after)]
    remaining = item.investment_czk
    first_month = 0 if remaining == 0. else None
    log_rate = math.log1p(timing.real_annual_rate)
    discounted = []
    for month in range(1, math.floor(item.lifetime_years*12)+1):
        saving = flows[(month-1) % 12]*math.exp(-log_rate*month/12)
        remaining -= saving
        discounted.append(saving)
        if first_month is None and remaining <= 0.:
            first_month = month
    return dict(input=timing.model_dump(mode='json'), supplementary=True,
        comparison='non_alternative_replacement' if district else 'alternative_investment',
        recurring_saving_by_calendar_month_czk=flows, first_recovery_month=first_month,
        discounted_operating_savings_czk=math.fsum(discounted),
        net_present_savings_czk=math.fsum(discounted)-item.investment_czk,
        whole_months_evaluated=len(discounted))


def _inherit_window_shades(actual, proposed, inherited_shades):
    if not inherited_shades:
        return proposed
    zones = {}
    for zone_id, zone in proposed.zones.items():
        shades = dict(zone.window_shades)
        baseline = actual.zones.get(zone_id)
        if baseline is None:
            raise ValueError('Měsíční varianta odkazuje na zónu mimo výchozí stav.')
        for window, shade in baseline.window_shades.items():
            if window not in inherited_shades:
                continue
            if window in shades and shades[window] != shade:
                raise ValueError('Měsíční varianta mění doloženou hodinovou clonu bez samostatného výpočtu řízení.')
            shades[window] = shade
        zones[zone_id] = zone.model_copy(update={'window_shades': shades})
    return proposed.model_copy(update={'zones': zones})


def _feasible_alternative(actual, actual_result, item, *, inherited_shades=None,comparison=None):
    from .penb_energy_carriers import DISTRICT
    from .penb_measures import Alternative, calculate

    building = _inherit_window_shades(actual, item.building, inherited_shades)
    _matched_variant(actual, building, supply_only=True)
    if comparison is not None:
        building,_=penb_monthly_balance.with_assessed_reference_lighting(building,comparison)
    proposed = penb_monthly_balance.calculate_building(building)
    candidate_delivery = proposed['delivered_energy']
    heating = candidate_delivery['annual_carrier_kwh_by_service']['heating']
    replacement_result = None
    if item.family == 'district_heat':
        if not any(heating.get(carrier, 0.) > 0. for carrier in DISTRICT):
            raise ValueError('Varianta dálkového tepla musí obsahovat jeho dodávku pro vytápění.')
        replacement = _inherit_window_shades(actual, item.replacement, inherited_shades)
        _matched_variant(actual, replacement, supply_only=True)
        if comparison is not None:
            replacement,_=penb_monthly_balance.with_assessed_reference_lighting(replacement,comparison)
        replacement_result = penb_monthly_balance.calculate_building(replacement)
        replacement = replacement_result['delivered_energy']
        if not replacement['annual_carrier_kwh_by_service']['heating'].get('gas', 0.):
            raise ValueError('Tato měsíční větev vyžaduje plynový náhradní zdroj.')
        before = replacement
    else:
        if item.building.shared_supply is None or not any(s.kind == 'heat_pump' for s in item.building.shared_supply.sources) or not heating.get('ambient', 0.):
            raise ValueError('Měsíční alternativa TČ vyžaduje doložené sezonní TČ pro vytápění.')
        before = actual_result['delivered_energy']
    before_months = _monthly_cost(before, item.before_prices_czk_kwh, item.before_fixed_energy_charges_czk)
    after_months = _monthly_cost(candidate_delivery, item.after_prices_czk_kwh, item.after_fixed_energy_charges_czk)
    before_cost = math.fsum(month['total_czk'] for month in before_months)
    after_cost = math.fsum(month['total_czk'] for month in after_months)
    saving = before_cost-after_cost-item.annual_fixed_om_delta_czk
    district = item.family == 'district_heat'
    row = calculate(Alternative(id=item.family, system=item.family, technically_feasible=True,
        technical_basis=item.source_basis, energy_calculation_basis=item.source_basis,
        before_nonrenewable_primary_kwh=actual_result['delivered_energy']['annual_nonrenewable_primary_kwh'],
        after_nonrenewable_primary_kwh=candidate_delivery['annual_nonrenewable_primary_kwh'],
        economics=dict(comparison='non_alternative_replacement' if district else 'alternative_investment',
            investment_czk=item.investment_czk, lifetime_years=item.lifetime_years,
            annual_saving_czk=-saving if district else saving, basis=item.source_basis)))
    return dict(row, calculated_case_sha256=proposed['input_sha256'],
        replacement_case_sha256=replacement_result['input_sha256'] if replacement_result else None,
        costs_czk=dict(before=before_cost, after=after_cost),
        monthly_costs_czk=dict(before=before_months, after=after_months,
            annual_fixed_om_delta=item.annual_fixed_om_delta_czk,
            fixed_energy_charges_documented=item.before_fixed_energy_charges_czk is not None),
        **(dict(monthly_discounted_economics=_discount_monthly_costs(before_months, after_months, item))
           if item.discount_timing is not None else {}),
        technical_finding=item.finding, assessor=item.assessor)


def _recommendation(request, binding, actual_result, effective_actual):
    recommendation = request.recommendation
    if recommendation is None:
        return None
    if binding is None:
        raise ValueError('Část J vyžaduje doložené úplné měsíční zadání.')
    hashes = set(binding['source_hashes'].values())
    if {recommendation.source_basis.sha256, *(m.technical_feasibility_basis.sha256
            for m in recommendation.measures)} - hashes:
        raise ValueError('Podklady doporučeného souboru chybějí mezi přezkoumanými originály.')
    actual = request.comparison.actual
    baseline_sha = intake.digest(actual.model_dump(mode='json'))
    effective_sha = intake.digest(effective_actual.model_dump(mode='json'))
    if recommendation.baseline_sha256 not in (baseline_sha, effective_sha):
        raise ValueError('Doporučený soubor patří k jinému měsíčnímu výchozímu stavu.')
    inherited = request.mpo_hourly_window_shades.get('actual')
    proposed = _inherit_window_shades(effective_actual, recommendation.building, inherited)
    _matched_variant(effective_actual, proposed)
    proposed,_=penb_monthly_balance.with_assessed_reference_lighting(proposed,request.comparison)
    result = penb_monthly_balance.calculate_building(proposed)
    before, after = actual_result['delivered_energy'], result['delivered_energy']
    return dict(source_basis=recommendation.source_basis.model_dump(mode='json'),
        measures=[m.model_dump(mode='json') for m in recommendation.measures],
        realization=recommendation.realization, costs=recommendation.costs, financing=recommendation.financing,
        baseline_sha256=recommendation.baseline_sha256, recommended_calculation_sha256=result['input_sha256'],
        **(dict(effective_baseline_sha256=effective_sha,
            inherited_hourly_window_shade_ids=sorted(inherited)) if inherited else {}),
        heating_need_saving_kwh=actual_result['annual_heating_need_kwh']-result['annual_heating_need_kwh'],
        delivered_energy_saving_kwh=before['annual_delivered_kwh']-after['annual_delivered_kwh'],
        nonrenewable_primary_saving_kwh=before['annual_nonrenewable_primary_kwh']-after['annual_nonrenewable_primary_kwh'],
        monthly_delivered=result['delivered_energy']['monthly'], independent_savings_added=False, can_issue=False)


def requirement_assessment(route, comparison, result, purpose_record):
    if route is None:
        return None
    expected_project_purpose = {
        'existing_sale_or_rent': 'sale_rent', 'new_building_from_2022': 'new_building',
        'major_change': 'renovation', 'other_change': 'renovation',
    }[route.purpose]
    if (purpose_record.get('status') not in penb.ACCEPTED
            or (purpose_record.get('value') or {}).get('purpose') != expected_project_purpose):
        raise ValueError('Účel posouzení požadavků neodpovídá doloženému účelu projektu.')
    contract = penb_requirements.reference_contract(route, requested_regime=comparison.requirement_regime)
    if contract['requirement_applicable'] != (comparison.requirement is not None):
        raise ValueError('Samostatná požadavková reference musí odpovídat účelu podle § 6.')
    area = result['energy_reference_area_m2']
    if route.change is not None and not math.isclose(
        route.change.resulting_energy_reference_area_m2, area, rel_tol=1e-8, abs_tol=1e-8
    ):
        raise ValueError('Výsledná plocha změny neodpovídá doložené EVP projektu.')
    indicators = {}
    if contract['requirement_applicable']:
        reference = result['references']['requirement']
        actual_delivery = result['actual']['delivered_energy']
        reference_delivery = reference['building']['delivered_energy']
        indicators = dict(
            delivered=dict(actual=actual_delivery['annual_delivered_kwh']/area,
                           reference=reference_delivery['annual_delivered_kwh']/area),
            nonrenewable_primary=dict(actual=actual_delivery['annual_nonrenewable_primary_kwh']/area,
                reference=reference['primary']['nonrenewable_primary_reference_kwh']/area))
        if (mean := result.get('mean_envelope')) is not None:
            indicators['mean_u'] = dict(actual=mean['actual']['mean_u_w_m2k'],
                                        reference=mean['requirement']['mean_u_w_m2k'])
    return penb_requirements.calculate(route, indicators)


def mean_envelope(comparison, evidence, ground_ids):
    from .penb_normative import classify

    cases = {'actual': comparison.actual, 'classification': comparison.classification.building}
    if comparison.requirement is not None:
        cases['requirement'] = comparison.requirement.building
    if evidence.ground_areas_m2.keys() != ground_ids or evidence.ground_design_conductance_by_case_w_k.keys() != cases.keys():
        raise ValueError('Podklady Uem musí pokrýt všechny zemní plochy a výpočetní role.')
    results = {}
    for role, building in cases.items():
        planes = {plane.id: plane for zone in building.zones.values() for plane in zone.surfaces}
        if evidence.exterior_areas_m2.keys() != planes.keys() or any(
            not math.isclose(plane.area_m2, evidence.exterior_areas_m2[sid], rel_tol=1e-8, abs_tol=1e-8)
            for sid, plane in planes.items()
        ):
            raise ValueError('Doložené vnější plochy Uem musí odpovídat plochám měsíčního modelu.')
        ground = evidence.ground_design_conductance_by_case_w_k[role]
        if ground.keys() != ground_ids:
            raise ValueError('Podklady Uem nepokrývají návrhový tok všech zemních ploch.')
        neighbour_b = penb_monthly_boundaries.design_reductions(building)
        rows = [dict(id=sid, area_m2=evidence.exterior_areas_m2[sid],
                     u_assessed_w_m2k=plane.u_w_m2k, reduction_b=neighbour_b.get(sid, 1.))
                for sid, plane in planes.items()]
        rows.extend(dict(id=sid, area_m2=area, u_assessed_w_m2k=ground[sid]/area, reduction_b=1.)
                    for sid, area in evidence.ground_areas_m2.items())
        if role == 'actual':
            bridges = math.fsum(zone.outdoor_bridges_w_k for zone in building.zones.values())
            for spec in building.external_unconditioned.values():
                hi = spec.conductances(building.zones)
                b = spec.design_external_conductance_w_k/(spec.design_external_conductance_w_k+math.fsum(hi.values()))
                bridges += b*math.fsum(item.junction_conductance_w_k for item in spec.interfaces.values())
            results[role] = penb_envelope.aggregate(rows, 0., detailed_bridge_conductance_w_k=bridges)
        else:
            fr = .7 if role == 'classification' or comparison.requirement_regime == 'nzeb_2022' else 1.
            if building.external_unconditioned:
                bridge = math.fsum(zone.outdoor_bridges_w_k for zone in building.zones.values())
                for spec in building.external_unconditioned.values():
                    hi = spec.conductances(building.zones)
                    b = spec.design_external_conductance_w_k/(spec.design_external_conductance_w_k+math.fsum(hi.values()))
                    bridge += b*math.fsum(item.junction_conductance_w_k for item in spec.interfaces.values())
                bridge += .02*fr*math.fsum(evidence.ground_areas_m2.values())
                results[role] = penb_envelope.aggregate(rows, 0., detailed_bridge_conductance_w_k=bridge)
            else:
                results[role] = penb_envelope.aggregate(rows, .02*fr)
    actual = results['actual']['mean_u_w_m2k']
    reference = results['classification']['mean_u_w_m2k']
    return results, dict(actual_w_m2k=actual, reference_w_m2k=reference, **classify('mean_u', actual, reference))


def exterior_geometry(exchange):
    from .thermal_mesh import vector_area
    import numpy as np

    ns = {'g': penb_exchange.NS}
    root = etree.fromstring(exchange['xml'].encode())
    tilts = {}
    orientations = {}
    audit = exchange['audit']
    for face in root.findall('g:Campus/g:Surface', ns):
        points = [[float(c.text) for c in point.findall('g:Coordinate', ns)]
                  for point in face.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint', ns)]
        normal = vector_area(np.asarray(points))
        length = math.hypot(*normal)
        if not length:
            raise ValueError('Nelze určit sklon projektové plochy.')
        surface_id = face.findtext('g:Name', namespaces=ns)
        horizontal = math.hypot(*normal[:2])
        tilts[surface_id] = math.degrees(math.atan2(horizontal, abs(normal[2])))
        orientations[surface_id] = dict(
            tilt_deg=math.degrees(math.atan2(horizontal, normal[2])),
            azimuth_deg=(math.degrees(math.atan2(normal[0], normal[1]))+audit['model_north_deg'])%360)
    vertical = {face['source_surface']: face['gross_area_m2'] for face in audit['surfaces']
                if face['boundary']=='Outdoors' and tilts[face['source_surface']] >= 60.-1e-6}
    window_area = math.fsum(o['area_m2'] for o in audit['openings']
                            if o['kind']=='Window' and o['parent_surface'] in vertical)
    return tilts, window_area, math.fsum(vertical.values()), orientations


def rectangular_window_dimensions(exchange, window_id):
    ns = {'g': penb_exchange.NS}
    root = etree.fromstring(exchange['xml'].encode())
    for opening in root.findall('g:Campus/g:Surface/g:Opening', ns):
        if opening.findtext('g:Name', namespaces=ns) != window_id:
            continue
        points = [tuple(float(c.text) for c in point.findall('g:Coordinate', ns))
                  for point in opening.findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint', ns)]
        return dimensions_from_points(points)
    raise ValueError('Blízké stínění vyžaduje v geometrii pravoúhlé svislé okno.')


def derive_exterior_reference(comparison, source, element_kinds, geometry):
    from copy import deepcopy

    zones = comparison.actual.zones
    surface_ids = {p.id for zone in zones.values() for p in zone.surfaces}
    if ((source.selections is not None and source.selections.keys() != surface_ids)
            or source.zone_design_temperatures_c.keys() != zones.keys()):
        raise ValueError('Normové výběry a návrhové teploty musí pokrýt celou venkovní obálku a všechny zóny.')
    tilts, window_area, facade_area = geometry
    for declared, calculated in [(source.vertical_window_area_m2, window_area),
                                 (source.vertical_facade_area_m2, facade_area)]:
        if declared is not None and not math.isclose(declared, calculated, rel_tol=1e-8, abs_tol=1e-8):
            raise ValueError('Doložené plochy fasády nebo oken neodpovídají analytické geometrii projektu.')
    elements = []
    neighbour_interfaces = {sid: item for spec in comparison.actual.external_unconditioned.values()
                            for item in spec.interfaces.values() for sid in item.surface_ids}
    for zone_id, zone in zones.items():
        for plane in zone.surfaces:
            kind = element_kinds[plane.id]
            interface = neighbour_interfaces.get(plane.id)
            adjacent = interface.adjacent if interface is not None else 'outdoors'
            if interface is not None and kind == 'internal':
                kind = 'wall' if tilts[plane.id] >= 60. else 'ceiling'
            if interface is not None and kind == 'roof':
                kind = 'ceiling'
            declared = source.selections[plane.id] if source.selections is not None else None
            if declared is not None and (declared.adjacent != adjacent or declared.element != kind):
                raise ValueError('Normový typ venkovního prvku neodpovídá projektu: '+plane.id)
            tilt = None
            if kind in {'roof', 'window'}:
                tilt = tilts[plane.id]
                if declared is not None and declared.tilt_deg is not None and not math.isclose(
                    min(declared.tilt_deg, 180.-declared.tilt_deg), tilt, abs_tol=1e-4
                ):
                    raise ValueError('Normový sklon neodpovídá projektové ploše: '+plane.id)
                if abs(tilt-90.) < 1e-4:
                    tilt = 90.
            selected = penb_reference_values.Selection(
                element=kind, adjacent=adjacent, tilt_deg=tilt,
                source_basis=declared.source_basis if declared is not None else source.source_basis)
            row = penb_reference_values.select(selected)
            elements.append(penb_czech.ReferenceElement(id=plane.id, area_m2=plane.area_m2,
                un20_w_m2k=row['required_un20_w_m2k'], boundary='unconditioned' if interface is not None else 'outdoors', reduction_b=1.,
                design_indoor_c=source.zone_design_temperatures_c[zone_id]))
    selected_elements = {element.id: element for element in elements}
    prepared = deepcopy(comparison)
    audits = {}
    for purpose, reference in [('classification', prepared.classification), ('requirement', prepared.requirement)]:
        if reference is None:
            continue
        audit = penb_czech.reference_envelope(penb_czech.ReferenceEnvelope(
            purpose=purpose, requirement_regime=comparison.requirement_regime or 'nzeb_2022',
            norm_basis=source.source_basis, norm_catalogue_number=penb_reference_values.CATALOGUE,
            design_outdoor_c=source.design_outdoor_c, vertical_window_area_m2=window_area,
            vertical_facade_area_m2=facade_area, window_un20_w_m2k=1.5, elements=elements))
        values = {row['id']: row['u_reference_w_m2k'] for row in audit['elements']}
        for zone in reference.building.zones.values():
            for plane in zone.surfaces:
                plane.u_w_m2k = values[plane.id]
        if reference.building.external_unconditioned:
            fr = audit['fr']
            neighbour_ids = {sid for spec in reference.building.external_unconditioned.values()
                             for item in spec.interfaces.values() for sid in item.surface_ids}
            for zone in reference.building.zones.values():
                zone.outdoor_bridges_w_k = .02*fr*math.fsum(p.area_m2 for p in zone.surfaces if p.id not in neighbour_ids)
            for spec in reference.building.external_unconditioned.values():
                for zid, item in spec.interfaces.items():
                    areas = {p.id:p.area_m2 for p in reference.building.zones[zid].surfaces}
                    item.junction_conductance_w_k = .02*fr*math.fsum(areas[sid] for sid in item.surface_ids)
        rows = [dict(row, required_un20_w_m2k=selected_elements[row['id']].un20_w_m2k,
                     design_indoor_c=selected_elements[row['id']].design_indoor_c)
                for row in audit['elements']]
        audits[purpose] = dict(elements=rows, fr=audit['fr'],
                               analytic_vertical_window_area_m2=window_area,
                               analytic_vertical_facade_area_m2=facade_area,
                               external_dimensions_independently_verified=False,
                               scope='exterior_surface_U_only')
    return prepared, audits


def _envelope_schedule(comparison, reference_audit, element_kinds, ground_faces, mean_basis):
    by_purpose = {purpose: {row['id']: row for row in audit['elements']}
                  for purpose, audit in (reference_audit or {}).items()}
    unconditioned = {sid: uid for uid, spec in comparison.actual.external_unconditioned.items()
                     for interface in spec.interfaces.values() for sid in interface.surface_ids}
    reductions = penb_monthly_boundaries.design_reductions(comparison.actual) if unconditioned else {}
    exterior = []
    for zone_id, zone in comparison.actual.zones.items():
        for plane in zone.surfaces:
            refs = {purpose: rows[plane.id] for purpose, rows in by_purpose.items()}
            classification = refs.get('classification', {})
            u_reference = classification.get('u_reference_w_m2k')
            exterior.append(dict(id=plane.id, zone_id=zone_id, kind=element_kinds[plane.id],
                boundary='unconditioned' if plane.id in unconditioned else 'outdoors', area_m2=plane.area_m2, construction_u_w_m2k=plane.u_w_m2k,
                design_indoor_c=classification.get('design_indoor_c'),
                required_un20_w_m2k=classification.get('required_un20_w_m2k'),
                reference_u_by_purpose_w_m2k={purpose: row['u_reference_w_m2k'] for purpose, row in refs.items()},
                ratio_actual_to_classification_reference=plane.u_w_m2k/u_reference if u_reference is not None else None))
            if plane.id in unconditioned:
                exterior[-1].update(unconditioned_space_id=unconditioned[plane.id], design_reduction_b=reductions[plane.id])
    ground = []
    for face in ground_faces:
        surface_id = face['source_surface']
        conductance = ({role: values[surface_id] for role, values in
                        mean_basis.ground_design_conductance_by_case_w_k.items()} if mean_basis else {})
        construction = (mean_basis.ground_construction_u or {}).get(surface_id) if mean_basis else None
        ground.append(dict(id=surface_id, zone_id=face['space_ids'][0], kind=face['construction'],
            boundary='ground', area_m2=face['gross_area_m2'],
            construction_u_w_m2k=construction.u_w_m2k if construction else None,
            construction_u_source_basis=construction.source_basis.model_dump(mode='json') if construction else None,
            design_conductance_by_case_w_k=conductance))
    return dict(exterior=exterior, ground=ground, independently_accepted=False)


def _monthly_solar_source(doc, supplied, supplied_method1=None):
    records = penb.input_map(doc)
    declaration = records.get('renewables', {})
    value = declaration.get('value') or {}
    method1 = supplied_method1 is not None or value.get('solar_thermal_method1') is not None
    if method1 and (supplied is not None or value.get('solar_thermal_monthly') is not None):
        raise ValueError('Měsíční solární soustava vyžaduje jedinou výpočetní metodu.')
    source_field = 'solar_thermal_method1' if method1 else 'solar_thermal_monthly'
    raw = value.get(source_field)
    supplied = supplied_method1 if method1 else supplied
    if raw is None and supplied is None:
        return None
    if raw is None or supplied is None:
        raise ValueError('Měsíční výpočet musí výslovně převzít doloženou solární soustavu.')
    if (declaration.get('status') not in penb.ACCEPTED or value.get('installed') is not True
            or value.get('produces_electricity') is not False or value.get('solar_thermal') is not None):
        raise ValueError('Měsíční solární soustava vyžaduje doloženou samostatnou instalaci v OZE.')
    model = penb_monthly_balance.MonthlySolarDhwMethod1 if method1 else penb_monthly_balance.MonthlySolarDhw
    registered = model.model_validate(raw)
    supplied_value = supplied.model_dump(mode='json')
    if registered.model_dump(mode='json') != supplied_value:
        raise ValueError('Měsíční solární soustava neodpovídá doloženému zadání v OZE.')
    climate = records.get('climate', {})
    method_input = registered.method1 if method1 else registered.method2
    if (climate.get('status') not in penb.ACCEPTED
            or (climate.get('value') or {}).get('sha256') != method_input.climate_basis.sha256):
        raise ValueError('Zdroj měsíčního solárního klimatu neodpovídá doloženému projektu.')
    if method1:
        distribution = {}
        if registered.served_zone_ids is not None:
            distribution = dict(served_zone_ids=registered.served_zone_ids,
                zonal_distribution_basis=supplied_value['zonal_distribution_basis'])
            if registered.method1.recovery_fraction:
                distribution['recoverable_heat_receiving_zone_id'] = registered.zone_id
        return dict(zone_id=registered.zone_id, operands_sha256=intake.digest(supplied_value),
                    source_group='renewables', source_field=source_field, matched_registered_installation=True,
                    method1_input_sha256=intake.digest(supplied_value['method1']),
                    **distribution,
                    **{key: supplied_value[key] for key in registered.active_boundaries})
    return dict(zone_id=registered.zone_id, operands_sha256=intake.digest(supplied_value),
                source_group='renewables', source_field='solar_thermal_monthly',
                matched_registered_installation=True,
                **(dict(services=[service for service in ('heating', 'dhw')
                                   if service in registered.method2.months[0].services])
                   if registered.serves_heating else {}),
                **(dict(recoverable_heat_basis=registered.recoverable_heat_basis.model_dump(mode='json'))
                   if registered.recoverable_heat_basis is not None else {}),
                **(dict(served_zone_ids=registered.served_zone_ids,
                        zonal_distribution_basis=registered.zonal_distribution_basis.model_dump(mode='json'))
                   if registered.served_zone_ids is not None else {}),
                **(dict(recoverable_heat_receiving_zone_id=registered.zone_id)
                   if registered.served_zone_ids is not None
                   and registered.method2.system.recoverable_loss_fraction else {}),
                **(dict(recovery_heating_zone_ids=registered.recovery_heating_zone_ids,
                        recovery_heating_basis=registered.recovery_heating_basis.model_dump(mode='json'))
                   if registered.recovery_heating_zone_ids is not None else {}),
                **(dict(backup_auxiliary_basis=supplied_value['backup_auxiliary_basis'])
                   if registered.has_backup_auxiliary else {}),
                **(dict(solar_backup_eq46_source_id=registered.backup_auxiliary_source_id)
                   if registered.backup_auxiliary_source_id is not None else {}),
                **(dict(backup_thermal_loss_basis=supplied_value['backup_thermal_loss_basis'])
                   if registered.has_backup_thermal_loss else {}),
                **(dict(solar_backup_eq48_source_id=registered.backup_thermal_loss_source_id)
                   if registered.backup_thermal_loss_source_id is not None else {}),
                **(dict(registered_method2_input_sha256=intake.digest(supplied_value['method2']))
                   if (registered.serves_heating and registered.method2.system.recoverable_loss_fraction)
                   or registered.recovery_heating_zone_ids is not None else {}))


def _require_monthly_project(doc, request):
    if doc.revision != request.revision:
        raise ValueError('Konflikt revizí: načtěte aktuální projekt.')
    if reasons := penb.hourly_timestep_reasons(doc):
        raise penb_monthly_balance.MonthlyRequiresHourly(
            'Měsíční cesta vyžaduje doloženou nepřítomnost chlazení, úpravy vlhkosti a výroby elektřiny.',
            'penb_project_requires_hourly', service_reasons=reasons)

    actual = request.comparison.actual
    solar_binding = _monthly_solar_source(doc, actual.solar_thermal, getattr(actual, 'solar_thermal_method1', None))
    unsupported = penb.monthly_unsupported_systems(doc)
    if solar_binding is not None:
        unsupported = [key for key in unsupported if key != 'non_electric_renewables']
    if unsupported:
        raise penb_monthly_balance.MonthlyRequiresHourly(
            'Měsíční větev neumí započítat doložené soustavy uvedené v odpovědi. Použijte hodinový náhled.',
            'penb_monthly_system_not_supported', unsupported_systems=unsupported)
    return solar_binding


def _monthly_fitout_ventilation(zid, design, comparison, raw, source_hashes, derived_airflow):
    facts = comparison.zones[zid]
    hygiene = facts.hygienic_airflow
    if (raw.get('mechanical_ventilation') is not True or any(raw.get(key) is not None for key in (
            'ventilation_supply_profile', 'passive_balanced_heat_recovery', 'higher_mechanical_airflow'))):
        raise ValueError(f'{zid}: budoucí měsíční VZT vyžaduje doložený mechanický přívod bez souběžné skutečné soustavy.')
    if hygiene is None or (not derived_airflow and hygiene.source_basis.sha256 not in source_hashes):
        raise ValueError(f'{zid}: doložte měsíční hygienický průtok budoucí VZT z přiřazeného profilu.')
    sfp, control = penb_monthly_balance.REFERENCE_FAN_MONTHLY
    recovery = 0. if facts.residential else .3
    cases = {'actual': comparison.actual, 'classification': comparison.classification.building}
    if comparison.requirement is not None:
        cases['requirement'] = comparison.requirement.building
    for role, case in cases.items():
        zone = case.zones[zid]
        fans = zone.fans
        hygiene.check(zid, zone)
        if (not isinstance(fans, penb_monthly_balance.MonthlyFans) or (fans.count, fans.specific_power_ws_m3, fans.control_factor) != (
                design.fan_count, sfp, control) or (role == 'actual' and fans.source_basis != design.source_basis)):
            raise ValueError(f'{zid}/{role}: budoucí měsíční VZT vyžaduje doložený počet ventilátorů, SFP 1500 a regulaci 0,7.')
        for period in (*zone.operation, *zone.unoccupied_months):
            flow = period.mechanical_flow_m3_h
            if (period.natural_ventilation is not None or flow > design.nominal_flow_m3_h + 1e-8
                    or (flow > 0. and period.heat_recovery_efficiency != recovery)):
                raise ValueError(f'{zid}/{role}: měsíční průtok nebo ZZT budoucí VZT neodpovídá referenčnímu pravidlu.')
    return dict(roles=list(cases), fan_design=design.model_dump(mode='json'),
        hygienic_airflow=hygiene.model_dump(mode='json'), heat_recovery_efficiency=recovery,
        specific_power_ws_m3=sfp, control_factor=control)


def _monthly_future_fitout(doc, comparison, records, assignments, source_binding, *, derived_airflow_zones=()):
    from .penb_future_fitout import FutureFitout, bind_evidence

    profiles = records.get('profiles', {})
    profile_ids = (profiles.get('value') or {}).get('profile_ids', ())
    project_zones = penb._zone_calculation(records)
    source_hashes = set(source_binding['source_hashes'].values()) if source_binding else set()
    handoff = {}
    for zid, facts in comparison.zones.items():
        stored_zone = project_zones.get(zid)
        raw = stored_zone if isinstance(stored_zone, dict) else {}
        request = facts.future_fitout_lighting
        if raw.get('future_fitout') is None:
            if request is not None:
                raise ValueError(f'{zid}: měsíční budoucí osvětlení vyžaduje evidenci rozsahu soustav projektu.')
            continue
        fitout = FutureFitout.model_validate(raw['future_fitout'])
        profile_id = assignments[zid].get('profile_id')
        if (profiles.get('status') not in penb.ACCEPTED or not isinstance(profile_id, str)
                or profile_id not in profile_ids or raw.get('profile_id', profile_id) != profile_id):
            raise ValueError(f'{zid}: měsíční zadání vyžaduje shodný doložený profil ČSN podle předpokládaného využití.')
        evidence = bind_evidence(doc, zid, fitout, profile_id=profile_id,
            alternative_profile=raw.get('declared_profile') is not None or raw.get('unoperated_existing_use') is not None)
        lighting = fitout.reference_for('lighting')
        if (lighting is None) != (request is None) or (request is not None and (
                request.source_basis != lighting.source_basis or request.intended_profile_id != profile_id)):
            raise ValueError(f'{zid}: měsíční podklad budoucího osvětlení neodpovídá doloženému rozsahu a profilu projektu.')
        ventilation = fitout.reference_for('ventilation')
        heating = fitout.reference_for('heating')
        water = fitout.reference_for('dhw')
        if any(item is not None for item in (request, ventilation, heating, water)) and (
                comparison.actual.zones[zid].profile_basis.sha256 not in source_hashes):
            raise ValueError(f'{zid}: doložte měsíční hodnoty normového profilu budoucí zóny mezi zdroji výpočtu.')
        if heating is not None and raw.get('heating_enabled', True) is not True:
            raise ValueError(f'{zid}: budoucí vytápění vyžaduje vytápěnou zónu.')
        if ventilation is not None:
            evidence['monthly_reference_ventilation'] = _monthly_fitout_ventilation(
                zid, ventilation.fan_design, comparison, raw, source_hashes, zid in derived_airflow_zones)
        handoff[zid] = evidence
    return handoff


def _monthly_mpo_airflows(request, records, assignments, audit):
    from . import penb_profiles

    comparison = request.comparison
    if not request.mpo_hygienic_airflow:
        return comparison
    profiles = records.get('profiles', {})
    profile_ids = (profiles.get('value') or {}).get('profile_ids', ())
    if profiles.get('status') not in penb.ACCEPTED or request.mpo_hygienic_airflow.keys() - comparison.zones.keys():
        raise ValueError('Odvození hygienického průtoku vyžaduje doložené profily a známé zóny.')
    quantities = {row['zone_id']: row for row in audit['zone_quantities']}
    payload = comparison.model_dump(mode='json')
    for zone_id, units in request.mpo_hygienic_airflow.items():
        zone = comparison.actual.zones[zone_id]
        profile_id = assignments[zone_id].get('profile_id')
        if comparison.zones[zone_id].hygienic_airflow is not None or zone.unoccupied_months or profile_id not in profile_ids:
            raise ValueError('Odvození MPO vyžaduje jediný doložený profil bez samostatného režimu neobsazenosti.')
        profile = penb_profiles.expand(profile_id)
        q = quantities[zone_id]
        area, volume = q['internal_floor_area_m2'], q['air_volume_m3']
        scale = 1.
        area_source = penb_profiles.AREA_VENTILATION_SOURCE.get(profile_id)
        area_based = area_source is not None and profile['ventilation_unit'] == 'm2'
        bed_based = profile_id == 'Zdr1' and profile['ventilation_unit'] == 'osoba/lůžko'
        if area_based:
            if units is None or units <= 0 or any(hour['air_changes_h'] for hour in profile['hours']):
                raise ValueError(f'Profil {profile_id} vyžaduje doloženou kladnou plochu v m² bez souběžného profilu ACH.')
        elif any(hour['flow_m3_h_unit'] for hour in profile['hours']):
            if profile['ventilation_unit'] != 'osoba' and not bed_based:
                raise ValueError('Pro jednotku '+str(profile['ventilation_unit'])+' doložte měsíční průtok samostatně.')
            if bed_based and (units is None or units <= 0):
                raise ValueError('Profil MPO Zdr1 vyžaduje doložený kladný počet lůžek.')
            density = profile['design_occupancy_m2_unit']
            if units is None or not isinstance(density, (int, float)) or density <= 0:
                raise ValueError('Profil MPO s průtokem na jednotku vyžaduje doložený návrhový počet a hustotu jednotek.')
            scale = units/(area/density)
        months = [[] for _ in range(12)]
        for hour in profile['hours']:
            flow = penb_profiles.outdoor_flow(hour, area, volume, scale, profile_id,
                                             ventilation_area_m2=units if area_based else None)
            months[hour['month']-1].append(flow)
        source = profile['source']
        locator = source['cells']+'; kalendář '+source['calendar_sha256']
        if area_based:
            locator += f'; {area_source}; doložená plocha {units:g} m²'
        if bed_based:
            locator += f'; {penb_profiles.BED_VENTILATION_SOURCE}; doložený počet lůžek {units:g}'
        payload['zones'][zone_id]['hygienic_airflow'] = dict(
            source_basis=dict(title='Hodinový profil a kalendář MPO: '+profile_id, edition='ENB2023',
                sha256=source['profile_sha256'], locator=locator),
            occupied_m3_h=[math.fsum(hours)/len(hours) for hours in months])
    return penb_monthly_balance.Comparison.model_validate(payload)


def _apply_hourly_window_shades(comparison, schedules, hourly_exposure, orientations):
    payload = comparison.model_dump(mode='json')
    audit = {}
    for role, windows in schedules.items():
        audit[role] = {}
        case = payload[role]
        if case is None:
            raise ValueError('Rozvrh clony odkazuje na chybějící výpočtovou roli.')
        building = case if role == 'actual' else case['building']
        by_window = {surface['id']: (zone, surface['solar_plane'])
                     for zone in building['zones'].values()
                     for surface in zone['surfaces'] if surface['kind'] == 'window'}
        for window, spec in windows.items():
            if window not in by_window:
                raise ValueError('Hodinový rozvrh clony vyžaduje známé venkovní okno.')
            zone, plane = by_window[window]
            manual = zone.setdefault('window_shades', {})
            if window in manual or plane not in hourly_exposure:
                raise ValueError('Hodinový rozvrh clony vyžaduje ověřené ozáření okna a nesmí se kombinovat s měsíční clonou.')
            exposure = hourly_exposure[plane]
            if role != 'actual':
                from .penb_shading import reference_orientation
                orientation = reference_orientation(**orientations[window])
                if not orientation['eligible'] or spec.closed_to_open_solar_transmittance != .2:
                    raise ValueError('Referenční řízení clony vyžaduje podporovanou orientaci a součinitel 0,2.')
            if spec.iso_manual_initial_closed is not None:
                from .penb_shading import manual_factors
                control = manual_factors(exposure, initial_closed=spec.iso_manual_initial_closed, closed_factor=0.)
                closed = [factor == 0. for factor in control['factors']]
            else:
                closed = [False]*8760
                for interval in spec.closed_intervals:
                    start, end = interval.first_hour-1, interval.last_hour
                    closed[start:end] = [True]*(end-start)
            fractions = []
            months = []
            start = 0
            for month in zone['climate']:
                end = start+month['hours']
                total = math.fsum(exposure[start:end])
                weighted = math.fsum(exposure[index] for index in range(start, end) if closed[index])
                fractions.append(weighted/total if total else 0.)
                months.append(dict(month=month['month'], closed_hours=sum(closed[start:end]),
                    incident_irradiation_kwh_m2=total/1000.,
                    irradiation_while_closed_kwh_m2=weighted/1000.,
                    effective_irradiation_kwh_m2=(total-weighted*(1.-spec.closed_to_open_solar_transmittance))/1000.))
                start = end
            audit[role][window] = dict(solar_plane=plane, schedule=spec.model_dump(mode='json'), months=months)
            manual[window] = dict(source_basis=spec.source_basis.model_dump(mode='json'),
                aperture_boundary='open_device_aperture_with_other_shading_retained',
                closed_to_open_solar_transmittance=spec.closed_to_open_solar_transmittance,
                closed_irradiation_fraction=fractions)
    return penb_monthly_balance.Comparison.model_validate(payload), audit


def _bind_method1_solar_result(result, solar_binding, shared_supply, auxiliary_source_id=None,
                             thermal_loss_source_id=None):
    solar_result = result['actual']['solar_thermal_method1_audit']
    effective = solar_result['method1']['source_input']
    future = solar_result.get('future_service_handoff')
    registered = future['source_input'] if future is not None else effective
    if (solar_result['zone_id'] != solar_binding['zone_id']
            or intake.digest(registered) != solar_binding['method1_input_sha256']
            or any(solar_result.get(key) != solar_binding.get(key) for key in
                   ('backup_pipe_loss_basis', 'backup_auxiliary_basis', 'backup_thermal_loss_basis',
                    'recoverable_heat_basis', 'backup_storage_loss_basis', 'served_zone_ids',
                    'zonal_distribution_basis', 'recoverable_heat_receiving_zone_id'))):
        raise ValueError('Výpočet solární metody 1 nezachoval doložené vstupy projektu.')
    if future is not None:
        solar_binding['future_zones_by_service'] = future['zones_by_service']
        solar_binding['effective_method1_input_sha256'] = intake.digest(effective)
    if 'zero_demand_flow_owner_zone_id' in solar_result:
        if (not solar_binding.get('served_zone_ids')
                or solar_result['zero_demand_flow_owner_zone_id'] != solar_binding['zone_id']):
            raise ValueError('Společný tok bez odběru neodpovídá doloženému vlastníkovi solární soustavy.')
        solar_binding['zero_demand_flow_owner_zone_id'] = solar_binding['zone_id']
    if shared_supply is not None:
        backup = result['actual']['shared_supply_audit']
        source_ids = [source.id for source in shared_supply.sources]
        if (solar_result.get('shared_backup') is not True
                or backup.get('solar_backup_owner_zone') != solar_binding['zone_id']
                or [source['id'] for source in backup['sources']] != source_ids):
            raise ValueError('Společná záloha solární metody 1 neodpovídá zapojení projektu.')
        solar_binding['shared_backup_source_ids'] = source_ids
        if 'backup_auxiliary_basis' in solar_binding:
            eq12_source = backup.get('solar_backup_eq12_source_id')
            if eq12_source is None or eq12_source != auxiliary_source_id or eq12_source not in source_ids:
                raise ValueError('Pomocná elektřina solární metody 1 neodpovídá doloženému zdroji projektu.')
            solar_binding['solar_backup_eq12_source_id'] = eq12_source
        if 'backup_thermal_loss_basis' in solar_binding:
            eq13_source = backup.get('solar_backup_eq13_source_id')
            declared_owner = thermal_loss_source_id or (source_ids[0] if len(source_ids) == 1 else None)
            if eq13_source is None or eq13_source != declared_owner or eq13_source not in source_ids:
                raise ValueError('Tepelné ztráty solární metody 1 neodpovídají zdroji projektu.')
            solar_binding['solar_backup_eq13_source_id'] = eq13_source
    result['project_solar_thermal_binding'] = solar_binding


def evaluate(doc, request: Request):
    solar_binding = _require_monthly_project(doc, request)
    review = source_data.require_ready(doc)
    binding = _source_binding(doc, request, review)
    source_hashes = set(binding['source_hashes'].values()) if binding else set()
    for building in (request.comparison.actual, request.comparison.classification.building,
                     *([request.comparison.requirement.building] if request.comparison.requirement else [])):
        if not penb_monthly_boundaries.source_hashes(building) <= source_hashes:
            raise ValueError('Měsíční propojení a nevytápění sousedé vyžadují přezkoumané zdrojové podklady.')
    for zone_id, zone in request.comparison.actual.zones.items():
        if not _monthly_fan_source_hashes(zone.fans) <= source_hashes:
            raise ValueError(f'{zone_id}: návrh ventilátoru vyžaduje přezkoumané výrobkové a provozní podklady.')
    for zone_id, reference in (request.comparison.reference_lighting or {}).items():
        if isinstance(reference, penb_monthly_balance.ReferenceLightingSystems):
            required = {reference.source_basis.sha256}
            for system in reference.systems.values():
                required.add(system.source_basis.sha256)
                if system.redistribution_source_basis is not None:
                    required.add(system.redistribution_source_basis.sha256)
            if not required <= source_hashes:
                raise ValueError(f'{zone_id}: referenční osvětlovací soustavy vyžadují přezkoumané podklady.')
        elif reference.redistribution_source_basis is not None and not {
                reference.source_basis.sha256, reference.redistribution_source_basis.sha256} <= source_hashes:
            raise ValueError(f'{zone_id}: referenční redistribuce osvětlení vyžaduje přezkoumané podklady k provozu a činitelům.')
    for zone_id, zone in request.comparison.actual.zones.items():
        lighting = zone.services.lighting
        if isinstance(lighting, (penb_monthly_balance.MonthlyLightingFromAnnual,
                                 penb_monthly_balance.MonthlyLightingSystems)):
            reference_basis = request.comparison.reference_lighting[zone_id].source_basis
            systems = lighting.systems.values() if isinstance(lighting, penb_monthly_balance.MonthlyLightingSystems) else (lighting,)
            required_hashes = {reference_basis.sha256}
            for system in systems:
                required_hashes.add(system.source_basis.sha256)
                if isinstance(system, penb_monthly_balance.MonthlyLightingFromAnnual):
                    required_hashes.add(system.redistribution_source_basis.sha256)
            if not required_hashes <= source_hashes:
                raise ValueError(f'{zone_id}: vstup osvětlení vyžaduje přezkoumané podklady k provozu, rozdělení a referencím.')
        water = zone.services.dhw
        if isinstance(water, penb_monthly_balance.MonthlyWaterFromDemand):
            if not {demand.source_basis.sha256 for demand in water.demands.values()} <= source_hashes:
                raise ValueError(f'{zone_id}: odvozený odběr TV vyžaduje přezkoumané podklady jednotlivých potřeb.')
    assessed_reference_lighting={zid: facts.reference_lighting_source() for zid,facts in request.comparison.zones.items()
                                 if facts.reference_lighting_source() is not None}
    if any(facts.lighting_new_building_no_spec_basis is not None for facts in request.comparison.zones.values()):
        from .penb_lighting_basis import require_new_building_route
        require_new_building_route(request.requirement_route)
    if assessed_reference_lighting:
        reference_inputs=request.comparison.reference_lighting
        if any(basis.sha256 not in source_hashes or reference_inputs[zid].source_basis.sha256 not in source_hashes
               for zid,basis in assessed_reference_lighting.items()):
            raise ValueError('Referenční osvětlení hodnocené zóny vyžaduje přezkoumané měsíční podklady k právnímu důvodu a referenčnímu provozu.')
    auxiliary_sources = _reference_heating_auxiliary_sources(request.comparison, binding)
    exchange = penb_exchange.geometry_exchange(doc)
    audit = exchange['audit']
    if not audit['schema_valid'] or audit.get('xml_sha256') != request.geometry_sha256:
        raise ValueError('Měsíční výpočet vyžaduje aktuální uzavřenou geometrii a její otisk.')
    actual = request.comparison.actual
    records = penb.input_map(doc)
    area = records.get('reference_area', {})
    declared_area = (area.get('value') or {}).get('value_m2')
    if area.get('status') not in penb.ACCEPTED or declared_area is None or not math.isclose(
        declared_area, math.fsum(z.energy_reference_area_m2 for z in request.comparison.zones.values()),
        rel_tol=1e-8, abs_tol=1e-8
    ):
        raise ValueError('Součet zónových EVP musí odpovídat doložené EVP projektu.')
    quantities = {q['zone_id']: q['internal_floor_area_m2'] for q in audit['zone_quantities']}
    unheated_geometry = {spec.geometry_zone_id: spec for spec in actual.external_unconditioned.values()
                         if spec.geometry_zone_id is not None}
    if actual.zones.keys() | unheated_geometry.keys() != quantities.keys():
        raise ValueError('Měsíční výpočet musí přesně pokrýt projektové tepelné zóny.')
    use = records.get('zones', {})
    assignments = {row['zone_id']: row for row in (use.get('value') or {}).get('assignments', [])}
    if any(assignments.get(zid, {}).get('conditioned') is not False for zid in unheated_geometry):
        raise ValueError('Nevytápěná geometrická zóna vyžaduje výslovné nevytápěné užívání bez EVP.')
    if use.get('status') not in penb.ACCEPTED or assignments.keys() != quantities.keys() or any(
        assignments[zid].get('conditioned') is not True
        or assignments[zid].get('residential') is not facts.residential
        for zid, facts in request.comparison.zones.items()
    ):
        raise ValueError('Měsíční zóny vyžadují shodné doložené typické užívání a vytápění.')
    dhw = records.get('dhw', {})
    installed_water = (dhw.get('value') or {}).get('installed')
    from .penb_future_fitout import raw_reference

    project_zones = penb._zone_calculation(records)
    future_water = {zid for zid, declaration in project_zones.items()
                    if isinstance(declaration, dict) and raw_reference(declaration, 'dhw')}
    shared_water = actual.shared_owners()['dhw'] if actual.shared_service_zones is not None else set()
    solar = actual.solar_thermal or actual.solar_thermal_method1
    solar_water = set(solar.served_zones) if solar is not None and getattr(solar,'serves_dhw',True) else set()
    has_water_port = any(zone.services is not None and zone.services.dhw is not None
                         and (zid not in future_water or zid in shared_water or zid in solar_water)
                         for zid, zone in actual.zones.items())
    if (dhw.get('status') in penb.ACCEPTED and isinstance(installed_water, bool)
            and installed_water != has_water_port):
        raise ValueError('Měsíční příprava teplé vody neodpovídá doložené přítomnosti soustavy v projektu.')
    ventilation = records.get('ventilation', {})
    mode = (ventilation.get('value') or {}).get('mode')
    if ventilation.get('status') in penb.ACCEPTED and mode in ('natural', 'windows', 'mechanical'):
        mechanical_zones = []
        for zone_id, zone in actual.zones.items():
            vacant = {month.month: month for month in zone.unoccupied_months}
            if (any(month.mechanical_flow_m3_h > 0 for month in vacant.values())
                    or any(month.mechanical_flow_m3_h > 0
                           and (month.month not in vacant or vacant[month.month].fraction < 1.)
                           for month in zone.operation)):
                mechanical_zones.append(zone_id)
        if mode in ('natural', 'windows') and mechanical_zones:
            raise ValueError('Doložené přirozené větrání je v rozporu s měsíčním mechanickým průtokem v zónách: '
                             + ', '.join(sorted(mechanical_zones)))
        if mode == 'mechanical' and not mechanical_zones:
            raise ValueError('Doložené mechanické větrání vyžaduje měsíční mechanický průtok alespoň v jedné zóně.')
    climate = records.get('climate', {})
    if climate.get('status') not in penb.ACCEPTED or any(
        zone.climate_basis.sha256 != (climate.get('value') or {}).get('sha256')
        for zone in actual.zones.values()
    ):
        raise ValueError('Zdroj měsíčního klimatu neodpovídá doloženému projektu.')
    from . import penb_climate
    if climate['value'].get('sha256') == penb_climate.EXPECTED_SHA256:
        expected_temperatures = penb_climate.monthly_mean_temperatures()
        for zone_id, zone in actual.zones.items():
            for row, expected_temperature in zip(zone.climate, expected_temperatures, strict=True):
                if not math.isclose(row.temperature_c, expected_temperature, rel_tol=0., abs_tol=1e-8):
                    raise ValueError(f'Měsíční teplota zóny {zone_id} v měsíci {row.month} neodpovídá hodinovým datům MPO.')
    expected = {zone_id: {} for zone_id in actual.zones}
    exterior_owners = {}
    element_kinds = {}
    ground_zones = set()
    ground_ids = set()
    partition_pairs = set()
    for face in audit['surfaces']:
        owner = face['space_ids'][0]
        boundary = face['boundary']
        conditioned = [zid for zid in face['space_ids'] if zid in actual.zones]
        unheated = [zid for zid in face['space_ids'] if zid in unheated_geometry]
        if not conditioned:
            continue
        if unheated:
            if len(conditioned) != 1 or len(unheated) != 1:
                raise ValueError('Nevytápěná hranice potřebuje jednoznačné přilehlé zóny.')
            owner = conditioned[0]
            spec = unheated_geometry[unheated[0]]
            interface = spec.interfaces.get(owner)
            if interface is None or face['source_surface'] not in interface.surface_ids:
                raise ValueError('Chybí skutečné rozhraní mezi vytápěnou a nevytápěnou zónou.')
            source = face['source_surface']
            exterior_owners[source] = owner
            if face['opaque_area_m2'] > 1e-8:
                expected[owner][source] = ('opaque', face['opaque_area_m2'])
                element_kinds[source] = face['construction']
            continue
        if face['construction'] == 'open-passage':
            raise ValueError('Měsíční přenos přes otevřený vzduchový průchod vyžaduje samostatný model.')
        if boundary == 'Outdoors':
            source = face['source_surface']
            exterior_owners[source] = owner
            if face['opaque_area_m2'] > 1e-8:
                expected[owner][source] = ('opaque', face['opaque_area_m2'])
                element_kinds[source] = face['construction']
        elif boundary == 'Ground':
            ground_zones.add(owner)
            ground_ids.add(face['source_surface'])
        elif boundary == 'Surface':
            partition_pairs.add(frozenset(face['space_ids']))
        elif boundary != 'Adiabatic':
            raise ValueError('Tepelná hranice projektu nemá v této měsíční metodě vlastní model.')
    for opening in audit['openings']:
        owner = exterior_owners.get(opening['parent_surface'])
        if owner is not None:
            kind = 'window' if opening['kind'] == 'Window' else 'opaque'
            expected[owner][opening['source_opening']] = (kind, opening['area_m2'])
            element_kinds[opening['source_opening']] = 'window' if kind == 'window' else 'door'
    if {frozenset((p.zone_a, p.zone_b)) for p in actual.partitions} != partition_pairs:
        raise ValueError('Dvojice měsíčních příček neodpovídají projektovým tepelným kontaktům.')
    for zone_id, zone in actual.zones.items():
        surfaces = {s.id: s for s in zone.surfaces}
        if surfaces.keys() != expected[zone_id].keys() or any(
            surfaces[sid].kind != kind or not math.isclose(surfaces[sid].area_m2, area, rel_tol=1e-8, abs_tol=1e-8)
            for sid, (kind, area) in expected[zone_id].items()
        ):
            raise ValueError('Měsíční plochy a otvory neodpovídají geometrii zóny '+zone_id+'.')
        if not math.isclose(zone.floor_area_m2, quantities[zone_id], rel_tol=1e-8, abs_tol=1e-8):
            raise ValueError('Vnitřní podlahová plocha neodpovídá geometrii zóny '+zone_id+'.')
        references = [request.comparison.classification, request.comparison.requirement]
        if any((z.ground is not None) != (zone_id in ground_zones) for z in [
            zone, *(ref.building.zones[zone_id] for ref in references if ref is not None)
        ]):
            raise ValueError('Měsíční vazba na zeminu neodpovídá geometrii zóny '+zone_id+'.')
    comparison = _monthly_mpo_airflows(request, records, assignments, audit)
    fitout_handoff = _monthly_future_fitout(doc, comparison, records, assignments, binding,
        derived_airflow_zones=request.mpo_hygienic_airflow)
    from .penb_monthly_fitout_thermal import bind as bind_fitout_thermal

    fitout_thermal = bind_fitout_thermal(comparison, fitout_handoff,
        set(binding['source_hashes'].values()) if binding else set())
    if fitout_thermal and (request.alternatives or request.recommendation):
        raise ValueError('Změna budoucího vytápění nebo TV v měsíční části H vyžaduje samostatné zadání přechodu na skutečnou soustavu.')
    reference_audit = None
    horizontal = request.mpo_unshaded_horizontal_planes
    shading = request.mpo_distant_shading_by_plane
    tilted = [*request.mpo_unshaded_tilted_planes, *shading]
    c5 = request.mpo_c5_shading_by_plane
    eq69 = request.mpo_eq69_direct_shading_by_plane
    near = request.mpo_near_shading_by_plane
    if near.keys() - set(tilted) or near.keys() & (c5.keys() | eq69.keys()):
        raise ValueError('Blízké stínění vyžaduje vlastní ověřenou rovinu bez souběžného souhrnného činitele.')
    if c5.keys() - (set(horizontal) | set(request.mpo_unshaded_tilted_planes)) or c5.keys() & shading.keys():
        raise ValueError('Souhrnné stínění C.5 vyžaduje ověřenou rovinu bez současného stínění překážkami.')
    if eq69.keys() - set(request.mpo_unshaded_tilted_planes) or eq69.keys() & (c5.keys() | shading.keys()):
        raise ValueError('Rovnice 69 vyžaduje samostatnou ověřenou rovinu bez souběžné korekce.')
    if c5 and any(surface.kind != 'window' for zone in actual.zones.values() for surface in zone.surfaces
                  if surface.solar_plane in c5):
        raise ValueError('Souhrnné stínění C.5 patří pouze na roviny průsvitných výplní.')
    if eq69 and any(surface.kind != 'window' for zone in actual.zones.values() for surface in zone.surfaces
                    if surface.solar_plane in eq69):
        raise ValueError('Rovnice 69 vyžaduje rovinu obsahující pouze okna.')
    c5_factors = {plane: c5_aggregate_coefficient(spec.value).values[0] for plane, spec in c5.items()}
    hourly_exposure = {}
    if request.exterior_reference is not None or horizontal or tilted:
        tilts, windows, facade, orientations = exterior_geometry(exchange)
        for opening in audit['openings']:
            tilts[opening['source_opening']] = tilts[opening['parent_surface']]
            orientations[opening['source_opening']] = orientations[opening['parent_surface']]
    if horizontal or tilted:
        if climate['value'].get('sha256') != penb_climate.EXPECTED_SHA256:
            raise ValueError('Kontrola ozáření vyžaduje doložená hodinová data MPO.')
        surfaces_by_plane = {}
        for zone in actual.zones.values():
            for surface in zone.surfaces:
                surfaces_by_plane.setdefault(surface.solar_plane, []).append(surface.id)
    if horizontal:
        if len(set(horizontal)) != len(horizontal) or any(
                plane not in surfaces_by_plane or any(tilts[sid] > 1e-6 for sid in surfaces_by_plane[plane])
                for plane in horizontal):
            raise ValueError('Vodorovné ozáření MPO vyžaduje jedinečné roviny obsahující pouze vodorovné plochy.')
        irradiation = penb_climate.monthly_horizontal_irradiation()
        if request.mpo_hourly_window_shades:
            series = [row['global_horizontal_w_m2'] for row in penb_climate.hourly()]
            hourly_exposure.update({plane: [value*c5_factors[plane] for value in series]
                                    if plane in c5_factors else series for plane in horizontal})
        for zone in actual.zones.values():
            planes = set(horizontal) & {surface.solar_plane for surface in zone.surfaces}
            for month, expected in zip(zone.climate, irradiation, strict=True):
                if any(not math.isclose(month.irradiation_kwh_m2[plane], expected*c5_factors.get(plane, 1.),
                                        rel_tol=0., abs_tol=1e-8)
                       for plane in planes):
                    raise ValueError(f'Vodorovné ozáření v měsíci {month.month} neodpovídá součtu hodinových dat MPO.')
    if tilted:
        from . import penb_solar
        planes = {}
        for plane in tilted:
            ids = surfaces_by_plane.get(plane)
            if not ids or plane in planes or plane in horizontal:
                raise ValueError('Šikmé ozáření MPO vyžaduje jedinečné známé roviny.')
            first = orientations[ids[0]]
            if not 1e-6 < first['tilt_deg'] < 180.-1e-6 or any(
                abs(orientations[sid]['tilt_deg']-first['tilt_deg']) > 1e-6
                or abs(math.remainder(orientations[sid]['azimuth_deg']-first['azimuth_deg'], 360.)) > 1e-6
                for sid in ids
            ):
                raise ValueError('Šikmá rovina MPO musí sdílet sklon a azimut všech svých ploch.')
            planes[plane] = first
        windows_by_id = {surface.id: surface for zone in actual.zones.values() for surface in zone.surfaces
                         if surface.kind == 'window'}
        for plane, spec in near.items():
            ids = surfaces_by_plane[plane]
            if len(ids) != 1 or ids[0] not in windows_by_id or abs(planes[plane]['tilt_deg']-90.) > 1e-6:
                raise ValueError('Blízké stínění vyžaduje vlastní rovinu jednoho svislého okna.')
            width, height = rectangular_window_dimensions(exchange, ids[0])
            if not all(math.isclose(a, b, rel_tol=1e-8, abs_tol=1e-8)
                       for a, b in ((width, spec.width_m), (height, spec.height_m))):
                raise ValueError('Rozměry clony neodpovídají rozměrům obdélníkového okna.')
        declared_datums = {}
        skyline_datum_review = {}
        for plane in shading.keys() | near.keys():
            horizons = [shading[plane]] if plane in shading else []
            if plane in near:
                horizons.extend(near[plane].additional_distant_obstacles)
                if near[plane].sector_overhang is not None:
                    horizons.append(near[plane].sector_overhang)
            if any(horizon.gbxml_to_skyline_datum_offset_m is not None for horizon in horizons):
                declared_datums[plane] = horizons
            if horizons:
                skyline_datum_review[plane] = dict(status='missing_gbxml_datum',
                    source_surface_ids=sorted(surfaces_by_plane[plane]))
        if declared_datums:
            ns = {'g': penb_exchange.NS}
            root = etree.fromstring(exchange['xml'].encode())
            geometry = {item.findtext('g:Name',namespaces=ns): item
                for path in ('g:Campus/g:Surface','g:Campus/g:Surface/g:Opening')
                for item in root.findall(path,ns)}
            for plane,horizons in declared_datums.items():
                for sid in surfaces_by_plane[plane]:
                    elevations = [float(point.findall('g:Coordinate',ns)[2].text)
                        for point in geometry[sid].findall('g:PlanarGeometry/g:PolyLoop/g:CartesianPoint',ns)]
                    for horizon in horizons:
                        validate_skyline_datum(horizon,min(elevations),max(elevations),sid)
                skyline_datum_review[plane].update(status='geometry_checked',
                    geometry_sha256=audit['xml_sha256'])
        weather = penb_climate.hourly()
        solar = penb_solar.mpo_perez(weather, planes, include_pure_beam=bool(eq69))
        month_hours = [month.hours for month in next(iter(actual.zones.values())).climate]
        monthly = {}
        obstacle_ratios = {}
        for plane, series in solar['planes'].items():
            if plane in c5_factors:
                series = [value*c5_factors[plane] for value in series]
            if plane in eq69:
                series = fixed_obstacle_irradiance(series, solar['pure_beam_by_plane'][plane],
                                                    eq69[plane].value)['total_w_m2']
            if plane in shading or plane in near:
                geometry = solar['geometry']
                components = solar['plane_components'][plane]
                altitude = geometry['altitude_deg']
                azimuth = geometry['azimuth_north_clockwise_deg']
                factors = (rectangular_window_sunlit_fraction(near[plane], planes[plane]['azimuth_deg'],
                    altitude, azimuth, distant=shading.get(plane)) if plane in near else
                    direct_shading(shading[plane], altitude, azimuth))
                coefficient = ObstacleCoefficient(tuple(factors), 'direct_component',
                    'monthly_window_geometry' if plane in near else 'monthly_distant_skyline',
                    'beam_and_circumsolar')
                series = annex_f_weighted_factor(components['direct_and_circumsolar_w_m2'],
                    components['diffuse_w_m2'], coefficient)['incident'].total_w_m2
            if request.mpo_hourly_window_shades:
                hourly_exposure[plane] = series
            summary = monthly_irradiance_ratios(solar['planes'][plane], series, month_hours)
            monthly[plane] = [row['shaded_kwh_m2'] for row in summary]
            if plane in near or plane in shading or plane in eq69 or plane in c5:
                obstacle_ratios[plane] = summary
        for zone in actual.zones.values():
            for plane in set(planes) & {surface.solar_plane for surface in zone.surfaces}:
                for row, expected in zip(zone.climate, monthly[plane], strict=True):
                    if not math.isclose(row.irradiation_kwh_m2[plane], expected, rel_tol=0., abs_tol=1e-8):
                        raise ValueError(f'Ozáření šikmé roviny {plane} v měsíci {row.month} neodpovídá přepočtu MPO.')
    if request.mpo_hourly_window_shades:
        comparison, shade_audit = _apply_hourly_window_shades(
            comparison, request.mpo_hourly_window_shades, hourly_exposure,
            orientations if horizontal or tilted else {})
    if request.exterior_reference is not None:
        comparison, reference_audit = derive_exterior_reference(
            comparison, request.exterior_reference, element_kinds, (tilts, windows, facade))
    fixed_planes = shading.keys() | near.keys() | eq69.keys() | c5.keys()
    aperture_review = {}
    optics_by_role = request.mpo_unshaded_window_optics_by_role
    if fixed_planes or request.mpo_aperture_fixed_shading_by_role or optics_by_role:
        buildings = {'actual':comparison.actual,'classification':comparison.classification.building}
        if comparison.requirement is not None:
            buildings['requirement'] = comparison.requirement.building
        if (request.mpo_aperture_fixed_shading_by_role.keys() | optics_by_role.keys())-buildings.keys():
            raise ValueError('Deklarace solární apertury odkazuje na nepoužitou výpočtovou roli.')
        for role, building in buildings.items():
            surfaces = {surface.id:surface for zone in building.zones.values() for surface in zone.surfaces}
            declared = request.mpo_aperture_fixed_shading_by_role.get(role,{})
            optics = optics_by_role.get(role,{})
            if (declared.keys() | optics.keys())-surfaces.keys():
                raise ValueError('Deklarace solární apertury odkazuje na neznámou plochu: '+role)
            shaded_ids = {surface.id for zone in building.zones.values() for surface in zone.surfaces
                if surface.solar_plane in fixed_planes}
            duplicate = sorted(sid for sid in shaded_ids if declared.get(sid) is True)
            if duplicate:
                raise ValueError('Pevné stínění je zadáno v ozáření i solární apertuře: '+role+'/'+', '.join(duplicate))
            checked = {}
            for sid, optical in optics.items():
                surface = surfaces[sid]
                if surface.kind != 'window' or declared.get(sid) is True:
                    raise ValueError('Doložená optika bez stínění patří na nestíněnou aperturu okna: '+role+'/'+sid)
                if role != 'actual':
                    if optical.glass_g_basis != 'normal_incidence' or optical.glass_solar_transmittance != .5:
                        raise ValueError('Referenční zasklení vyžaduje solární faktor g_R = 0,5 při kolmém dopadu: '+role+'/'+sid)
                    actual_optics = optics_by_role.get('actual',{}).get(sid)
                    if actual_optics is not None and optical.glazing_fraction != actual_optics.glazing_fraction:
                        raise ValueError('Referenční výplň musí zachovat doložený skutečný podíl zasklení: '+role+'/'+sid)
                expected = (surface.area_m2*optical.glazing_fraction*optical.glass_solar_transmittance*
                    (optical.incidence_correction_factor or 1.))
                if not math.isclose(surface.solar_aperture_m2,expected,rel_tol=1e-10,abs_tol=1e-8):
                    raise ValueError('Solární apertura neodpovídá doložené optice bez stínění: '+role+'/'+sid)
                checked[sid] = dict(solar_aperture_m2=expected,source_basis=optical.source_basis.model_dump(mode='json'))
            aperture_review[role] = dict(declared_without_fixed_shading=sorted(shaded_ids & declared.keys()),
                undeclared_apertures=sorted(shaded_ids-declared.keys()-checked.keys()),
                numerically_verified_window_apertures=checked)
    result = penb_monthly_balance.compare(comparison,project_requirement_route=request.requirement_route,
        fitout_thermal=fitout_thermal)
    if fitout_handoff:
        result['module_3_future_fitout_handoff'] = fitout_handoff
    if aperture_review:
        result['mpo_fixed_shading_aperture_review'] = aperture_review
    if request.mpo_hourly_window_shades:
        result['mpo_window_shade_schedule_sha256'] = intake.digest(
            request.model_dump(mode='json')['mpo_hourly_window_shades'])
        result['mpo_window_shade_audit'] = shade_audit
    if horizontal:
        result['mpo_horizontal_irradiation'] = dict(
            planes=horizontal, monthly_kwh_m2=irradiation, source_sha256=penb_climate.EXPECTED_SHA256,
            monthly_kwh_m2_by_plane={plane: [value*c5_factors.get(plane, 1.) for value in irradiation]
                                      for plane in horizontal})
    if c5:
        result['mpo_c5_shading_by_plane'] = {
            plane: spec.model_dump(mode='json') for plane, spec in c5.items()}
    if eq69:
        result['mpo_eq69_direct_shading_by_plane'] = {
            plane: spec.model_dump(mode='json') for plane, spec in eq69.items()}
    if tilted:
        result['mpo_tilted_irradiation'] = dict(planes=planes, monthly_kwh_m2_by_plane=monthly,
            method=solar['method'], albedo=solar['albedo'], source_sha256=penb_climate.EXPECTED_SHA256)
        if shading:
            result['mpo_tilted_irradiation']['distant_shading_by_plane'] = {
                plane: spec.model_dump(mode='json') for plane, spec in shading.items()}
        if near:
            result['mpo_tilted_irradiation']['near_shading_by_plane'] = {
                plane: spec.model_dump(mode='json') for plane, spec in near.items()}
        if near.keys() & shading.keys():
            result['mpo_tilted_irradiation']['combined_shading_planes'] = sorted(near.keys() & shading.keys())
        if near or shading:
            result['mpo_tilted_irradiation']['geometric_shading_component_boundary'] = 'Annex F.1 beam and circumsolar; remaining diffuse unchanged'
        if skyline_datum_review:
            result['mpo_tilted_irradiation']['skyline_datum_by_plane'] = skyline_datum_review
        if obstacle_ratios:
            result['mpo_tilted_irradiation']['monthly_obstacle_ratios_by_plane'] = obstacle_ratios
    if request.mpo_hygienic_airflow:
        result['mpo_hygienic_airflow_by_zone'] = {
            zone_id: comparison.zones[zone_id].hygienic_airflow.model_dump(mode='json')
            for zone_id in request.mpo_hygienic_airflow}
    if request.mean_envelope is not None:
        if reference_audit is None:
            raise ValueError('Výpočet Uem vyžaduje odvozenou referenci venkovních konstrukcí.')
        result['mean_envelope'], result['indicators']['mean_u'] = mean_envelope(
            comparison, request.mean_envelope, ground_ids)
        result['mean_envelope_basis'] = request.mean_envelope.model_dump(mode='json')
    result = dict(project_id=doc.id, revision=doc.revision, geometry_sha256=request.geometry_sha256,
                project_geometry_bound=True, exterior_reference_audit=reference_audit,
                envelope_schedule=_envelope_schedule(comparison, reference_audit, element_kinds,
                    [face for face in audit['surfaces'] if face['boundary']=='Ground'], request.mean_envelope),
                **result)
    result['project_operands_sha256'] = intake.digest(
        request.model_dump(mode='json', exclude={'revision', 'source_ref'}))
    identity_data = request.document_identity
    if identity_data is not None:
        if binding is None or identity_data.source_basis.sha256 not in set(binding['source_hashes'].values()):
            raise ValueError('Formální identifikace vyžaduje originál v přezkoumaných podkladech měsíčního zadání.')
        areas = identity_data.zone_reference_areas_m2
        if areas.keys() != comparison.zones.keys() or any(not math.isclose(
                area, comparison.zones[zid].energy_reference_area_m2, rel_tol=1e-8, abs_tol=1e-8)
                for zid,area in areas.items()):
            raise ValueError('Identifikační plochy zón nesouhlasí s měsíčním výpočtem.')
        result['formal_identity'] = identity_data.model_dump(mode='json')
    result['generator_ratings'] = _monthly_generator_ratings(
        comparison.actual, request.generator_ratings, binding, future_services=fitout_thermal)
    future_lighting_zones = {zid for zid, facts in comparison.zones.items() if facts.future_fitout_lighting is not None}
    result['zone_equipment'] = _monthly_zone_equipment(
        comparison.actual, request.ventilation_ratings, request.lighting_ratings, binding,
        reference_lighting_zones=assessed_reference_lighting.keys() - future_lighting_zones,
        future_ventilation_zones={zid for zid, scope in fitout_handoff.items()
                                  if 'monthly_reference_ventilation' in scope})
    result['project_source_binding'] = binding
    if solar_binding is not None and solar_binding['source_field'] == 'solar_thermal_method1':
        _bind_method1_solar_result(result, solar_binding, comparison.actual.shared_supply,
                                   comparison.actual.solar_thermal_method1.backup_auxiliary_source_id,
                                   comparison.actual.solar_thermal_method1.backup_thermal_loss_source_id)
    elif solar_binding is not None:
        solar_result = result['actual']['solar_thermal_audit']
        if any(solar_result.get(key) != solar_binding.get(key)
               for key in ('served_zone_ids', 'zonal_distribution_basis',
                           'recovery_heating_zone_ids', 'recovery_heating_basis',
                           'backup_auxiliary_basis', 'backup_thermal_loss_basis')):
            raise ValueError('Rozdělení solární soustavy neodpovídá doloženým odběrným zónám projektu.')
        if comparison.actual.shared_supply is not None:
            backup = result['actual']['shared_supply_audit']
            source_ids = [source.id for source in comparison.actual.shared_supply.sources]
            if (solar_result.get('shared_backup') is not True
                    or backup.get('solar_backup_owner_zone') != solar_binding['zone_id']
                    or [source['id'] for source in backup['sources']] != source_ids):
                raise ValueError('Společná záloha solární soustavy neodpovídá doloženému zapojení projektu.')
            solar_binding['shared_backup_source_ids'] = source_ids
            if comparison.actual.solar_thermal.has_backup_auxiliary:
                eq46_source = backup.get('solar_backup_eq46_source_id')
                declared_owner = comparison.actual.solar_thermal.backup_auxiliary_source_id
                if declared_owner is None and len(source_ids) == 1:
                    declared_owner = source_ids[0]
                if eq46_source is None or eq46_source != declared_owner or eq46_source not in source_ids:
                    raise ValueError('Pomocná elektřina solární zálohy neodpovídá doloženému vlastníku zdroje.')
                solar_binding['solar_backup_eq46_source_id'] = eq46_source
            if comparison.actual.solar_thermal.has_backup_thermal_loss:
                eq48_source = backup.get('solar_backup_eq48_source_id')
                declared_owner = comparison.actual.solar_thermal.backup_thermal_loss_source_id
                if declared_owner is None and len(source_ids) == 1:
                    declared_owner = source_ids[0]
                if eq48_source is None or eq48_source != declared_owner or eq48_source not in source_ids:
                    raise ValueError('Tepelné ztráty solární zálohy neodpovídají doloženému vlastníku zdroje.')
                solar_binding['solar_backup_eq48_source_id'] = eq48_source
        registered_sha = solar_binding.get('registered_method2_input_sha256')
        future = solar_result.get('future_service_handoff')
        if future is not None:
            solar_binding['future_zones_by_service'] = future['zones_by_service']
            source = comparison.actual.solar_thermal.method2.model_dump(mode='json')
            if future['source_input'] != source:
                raise ValueError('Solární soustava nezachovala původní podklad budoucích odběrů.')
            solar_binding['fitout_method2_original_sha256'] = intake.digest(source)
            before_recovery = solar_result.get('method2_source_input', solar_result['method2']['input'])
            solar_binding['fitout_method2_effective_sha256'] = intake.digest(before_recovery)
        if registered_sha is not None:
            original = future['source_input'] if future is not None else solar_result['method2_source_input']
            if intake.digest(original) != registered_sha:
                raise ValueError('Iterační výpočet solární soustavy nezachoval doložené vstupy.')
            solar_binding['effective_method2_input_sha256'] = intake.digest(solar_result['method2']['input'])
        result['project_solar_thermal_binding'] = solar_binding
    if auxiliary_sources is not None:
        result['reference_heating_auxiliary_source_review'] = auxiliary_sources
    technical_assessments = _technical_assessments(doc, request, binding, result['actual'], comparison.actual)
    if technical_assessments is not None:
        result['alternative_review'] = technical_assessments
    recommendation = _recommendation(request, binding, result['actual'], comparison.actual)
    if recommendation is not None:
        result['recommendation_review'] = recommendation
    result['requirement_assessment'] = requirement_assessment(
        request.requirement_route, comparison, result, records.get('purpose', {}))
    from .penb_document import prepare_monthly
    identity = records.get('identity', {})
    result['protocol_data'] = prepare_monthly(
        result, project_name=doc.name,
        identity=identity.get('value') if identity.get('status') in penb.ACCEPTED else None)
    result['protocol_sha256'] = intake.digest(result['protocol_data'])
    return result


def verify_protocol(doc, verification):
    """Replay the current complete project operands, checking their source first."""
    request = verification.request
    if request.source_ref is None:
        _require_monthly_project(doc, request)
        raise ValueError('Ověření měsíčního protokolu vyžaduje doložené registrované zadání.')
    result = evaluate(doc, request)
    if result['protocol_sha256'] != verification.protocol_sha256:
        raise ValueError('Otisk protokolu se liší od nového výpočtu z aktuálních podkladů.')
    return dict(project_id=result['project_id'], revision=result['revision'],
        project_operands_sha256=result['project_operands_sha256'],
        protocol_sha256=result['protocol_sha256'], project_source_binding=result['project_source_binding'],
        calculation_replayed=True, protocol_reproduced=True, complete_protocol=False, can_issue=False)
