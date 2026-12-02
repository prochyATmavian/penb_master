"""Fresh audit of one source-declared seasonal sensible compressor service.

This verifies the existing main calculator's conversion of independently
supplied room cooling loads, two aggregate loss factors and electrical input.
The seasonal operating EER is an INPUT. It is neither label EER/SEER copied
without applicability nor a new EN16798-9/13 compressor-performance model.

The current selected ČSN730331 A.2.1/A25 branch accepts a constant ratio of
documented MEAN output and MEAN electrical input for the same operating period
and conditions. A26 auxiliary ownership is explicit, with only zero external
auxiliary energy supported by the existing system ledger. Missing these facts
keeps the legacy supplied-factor audit pending. Neither caller approval nor a
saved result receipt can replace the current source/clock/ledger checks.
"""
import calendar
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .models import Model
from .penb_normative import Basis


METHOD = 'source-declared-seasonal-sensible-electric-compressor-v1'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
YEAR = 8760
WARMUP = 744
ROLES = ('actual', 'classification', 'requirement')
REFERENCE = dict(eer=2.7, distribution_efficiency=.85, emission_efficiency=.85)
SOURCE_REVIEW = [
    dict(source='ČSN 73 0331-1:2020, current catalogue511032',
        primary='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511032',
        locator='A.2.1 printed29 EqA25; A.2.2–A.2.4 printed32–33; EqA26/A27',
        primary_reading_receipt_sha256='85cf1f6ba57f42288bca79f71d03dc54fd982dae92af3568e932c378f9b2bc2b',
        established='Selected simplified constant generation factor is average cooling output/average electrical input; separate distribution/emission; auxiliary mean power times operating time and explicit ownership.',
        not_established='All typical numeric tables, arbitrary label-point EER/SCOP/SEER or detailed EN16798-13/EN14825 source prediction.'),
    dict(source='Vyhláška264/2020 effective2024-09-01 after222/2024',
        primary='https://e-sbirka.gov.cz/sb/2020/264/2024-09-01',
        locator='§3(7), §4(1)/(4), Annex1 table1 Cooling',
        established='Hourly cooling; source consumption plus auxiliaries; reference EER2.7, inside distribution.85, emission.85 and residential reference delivered cooling0.',
        not_established='Actual equipment seasonal-factor selection or detailed compressor/coil method.'),
    dict(source='DEKSOFT publisher cooling explanation',
        primary='https://deksoft.eu/technicke-forum/technicka-knihovna/energetika/chlazeni/story-216',
        locator='Updated2025-02-06, section A seasonal cooling conversion',
        established='Q_C/(eta_em*eta_dis*seasonal_EER), actual example.86/.90/3.908, reference.85/.85/2.7.',
        not_established='A primary normative text, equipment applicability or a new native vendor result.'),
]
SOURCE_SELECTION_GAP = dict(code='actual_seasonal_EER_national_selection_pending',
    detail='Dodaný sezonní EER a jeho účet byly ověřeny, ale česká normová volba faktoru pro konkrétní kategorii zařízení a typický provoz dosud není tímto komponentem přijata.',
    proposed_resolution='Doložit sezonní EER/SEER pro český typický provoz a hranici všech pomocných příkonů, nebo ověřit příslušnou aktuální tabulku/vztah ČSN 73 0331 pro danou kategorii; jmenovitý štítkový EER se nepřebírá automaticky jako sezonní.',
    source_required='Konkrétní aktuální normový článek/tabulka a jeho aplikační podmínky, nebo zdrojově doložený sezonní výpočet pro shodné podmínky; nejde o nové podklady geometrie budovy.')


class SeasonalCompressor(Model):
    equipment_id: str = Field(min_length=1, max_length=100)
    equipment_basis: Basis
    generator_kind: Literal['electric_vapour_compression']
    carrier: Literal['electricity']
    factor_kind: Literal['declared_seasonal_operating_EER']
    seasonal_eer: float = Field(strict=True, gt=0, le=20)
    factor_basis: Basis
    operating_conditions_basis: Basis
    assigned_service_fraction: float = Field(strict=True, ge=1, le=1)
    allocation_basis: Basis
    electricity_boundary: Literal['compressor_and_all_internal_cooling_auxiliaries_in_seasonal_EER']
    auxiliary_boundary: Literal['no_external_cooling_auxiliaries']
    auxiliary_basis: Basis
    room_service: Literal['sensible_only']
    humidity_control: Literal['none']
    active_supply_air_cooling_coils: Literal['none']
    free_cooling: Literal['none']
    other_cooling_sources: Literal['none']
    equipment_scope_basis: Basis


class AggregateLosses(Model):
    distribution_efficiency: float = Field(strict=True, gt=0, le=1)
    distribution_boundary: Literal['inside_system_boundary']
    distribution_basis: Basis
    emission_efficiency: float = Field(strict=True, gt=0, le=1)
    emission_basis: Basis
    loss_model: Literal['seasonal_constant_additional_cooling_load_no_room_feedback']


class A25AverageFactor(Model):
    """Selected simplified mean-power ratio, never a normalized label point."""
    method_choice: Literal['CSN730331-1:2020-A2-simplified-A25-constant-mean-ratio']
    equipment_id: str = Field(min_length=1,max_length=100)
    power_source_kind: Literal['documented_mean_output_and_mean_input_for_typical_operation']
    averaging_period_id: str = Field(min_length=1,max_length=150)
    averaging_hours: float = Field(strict=True,gt=0,le=8760)
    averaging_definition: Literal['same_operating_period_conditions_and_time_weighting_for_both_mean_powers']
    period_basis: Basis
    operating_conditions_basis: Basis
    average_cooling_output_kw: float = Field(strict=True,gt=0,le=1e8)
    output_boundary: Literal['useful_cooling_at_generator_outlet_before_distribution_and_emission']
    average_cooling_output_basis: Basis
    average_electric_input_kw: float = Field(strict=True,gt=0,le=1e8)
    input_boundary: Literal['generator_electricity_including_declared_internal_auxiliaries_excluding_external_A26']
    average_electric_input_basis: Basis


AUXILIARY_CATEGORIES = ('cooling_distribution_circulation','condenser_circulation',
    'condenser_cooling','other_cooling_auxiliaries')


class A26Auxiliary(Model):
    category: Literal['cooling_distribution_circulation','condenser_circulation',
        'condenser_cooling','other_cooling_auxiliaries']
    ownership: Literal['included_in_A25_generator_input','external_A26']
    averaging_period_id: str = Field(min_length=1,max_length=150)
    power_definition: Literal['average_electrical_power_over_device_operating_time']
    average_power_w: float = Field(strict=True,ge=0,le=1e8)
    power_basis: Basis
    operating_hours: float = Field(strict=True,ge=0,le=8760)
    operating_time_basis: Basis
    ownership_basis: Basis


class A26Boundary(Model):
    method: Literal['CSN730331-1:2020-A2-4-A26-mean-power-times-operating-time']
    source_basis: Basis
    categories: list[A26Auxiliary] = Field(min_length=4,max_length=4)

    @model_validator(mode='after')
    def all_categories(self):
        if {row.category for row in self.categories}!=set(AUXILIARY_CATEGORIES):
            raise ValueError('A26 vyžaduje všechny čtyři samostatné kategorie i při doložené nulové spotřebě.')
        return self


class RoleContext(Model):
    role: Literal['actual', 'classification', 'requirement']
    zone_id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    calendar: Literal['hourly_nonleap_2001_no_DST']
    calendar_basis: Basis
    warmup: Literal['repeat_final_744_hours']
    room_humidity_service: Literal['absent']


class CoolingEvidence(Model):
    method: Literal['source-declared-seasonal-sensible-electric-compressor-v1']
    input_basis: Basis
    actual: SeasonalCompressor
    losses: AggregateLosses
    contexts: dict[Literal['actual', 'classification', 'requirement'], RoleContext]
    average_factor_A25: A25AverageFactor | None = Field(default=None,exclude_if=lambda value:value is None)
    auxiliary_boundary_A26: A26Boundary | None = Field(default=None,exclude_if=lambda value:value is None)

    @model_validator(mode='after')
    def role_metadata(self):
        if 'actual' not in self.contexts or 'classification' not in self.contexts:
            raise ValueError('Chlazení vyžaduje samostatný skutečný a klasifikační kontext.')
        if any(key != row.role for key, row in self.contexts.items()):
            raise ValueError('Účel chladicího kontextu nesouhlasí s jeho klíčem.')
        sources=[(row.source_basis.sha256,row.source_basis.locator) for row in self.contexts.values()]
        if len(sources)!=len(set(sources)):
            raise ValueError('Skutečný a referenční kontext chlazení potřebují samostatné zdrojové vazby.')
        if (self.average_factor_A25 is None)!=(self.auxiliary_boundary_A26 is None):
            raise ValueError('Zvolená A25 větev vyžaduje současně úplnou hranici pomocných zařízení A26.')
        return self


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _number(value, label, *, nonnegative=False):
    if type(value) not in (int,float) or not math.isfinite(value) or nonnegative and value<0:
        raise ValueError('Neplatná konečná chladicí veličina: '+label)
    return value


def _close(value, expected, label):
    _number(value,label)
    # Numerical ledger consistency, not an invented normative/vendor tolerance.
    if not math.isclose(value, float(expected), rel_tol=2e-11, abs_tol=2e-9):
        raise ValueError('Neshodná chladicí bilance: '+label)


def _fraction(value):
    return Fraction(str(value))


def pv_selected(pv):
    return pv.grid_export_evidence is not None and pv.normative_production is not None and not any(
        (pv.battery_kwh, pv.battery_subsystem, pv.immersion_kw, pv.export_credit, pv.accounting_evidence))


def pv_present(pv):
    return bool(pv.capacity_kwp or pv.battery_kwh or pv.battery_subsystem or pv.immersion_kw or pv.export_credit
                or pv.normative_production or pv.accounting_evidence or pv.grid_export_evidence)


def _average_choice(facts):
    """Independently bind the selected A25 ratio and all A26 device ownership."""
    source=facts.average_factor_A25
    boundary=facts.auxiliary_boundary_A26
    if source is None:
        return dict(selected=False,normative_component_source_verified=False,
            reasons=[SOURCE_SELECTION_GAP])
    if source.equipment_id!=facts.actual.equipment_id:
        raise ValueError('Průměrné výkony A25 patří jinému skutečnému generátoru.')
    ratio=_fraction(source.average_cooling_output_kw)/_fraction(source.average_electric_input_kw)
    _close(facts.actual.seasonal_eer,ratio,'A25 ratio of mean powers')
    input_energy=_fraction(source.average_electric_input_kw)*_fraction(source.averaging_hours)
    internal=Fraction(0);external=Fraction(0);devices=[]
    for item in boundary.categories:
        if item.averaging_period_id!=source.averaging_period_id or item.operating_hours>source.averaging_hours:
            raise ValueError('Průměrný příkon a doba A26 nesouhlasí s obdobím průměrného vstupu A25.')
        energy=_fraction(item.average_power_w)*_fraction(item.operating_hours)/1000
        if item.ownership=='included_in_A25_generator_input':internal+=energy
        else:external+=energy
        devices.append(dict(category=item.category,ownership=item.ownership,
            source_period_energy_kwh=float(energy),added_separately_to_project_cooling=False))
    if internal>input_energy:
        raise ValueError('Vnitřní pomocná elektřina A26 překračuje celý doložený elektrický vstup A25 ve stejném období.')
    if external:
        raise ValueError('Nenulovou externí pomocnou elektřinu A26 současná chladicí kniha nepřičítá; tato větev ji nesmí skrýt do EER ani přijmout.')
    return dict(selected=True,method_choice=source.method_choice,
        normative_component_source_verified=True,ratio_of_mean_powers=float(ratio),
        averaging_period_id=source.averaging_period_id,averaging_hours=source.averaging_hours,
        source_period_generator_electricity_kwh=float(input_energy),
        source_period_internal_auxiliary_electricity_kwh=float(internal),
        external_A26_energy_kwh=0.,internal_auxiliary_counted_again=False,devices=devices,
        period_power_energy_is_not_the_project_annual_load=True,
        detailed_SEER_or_EN16798_13_model_performed=False,reasons=[])


def _typed(configuration, evidence):
    from .penb_assessment_models import Assessment
    if not isinstance(configuration, Assessment) or not isinstance(evidence, CoolingEvidence):
        raise ValueError('Přejímka chlazení vyžaduje živé typované zadání a zdrojová fakta.')
    # Revalidate mutable Pydantic instances; model_copy(update=...) is not a
    # validation boundary. A forged pass flag is forbidden by Model.extra.
    cfg=Assessment.model_validate(configuration.model_dump(mode='python'))
    facts=CoolingEvidence.model_validate(evidence.model_dump(mode='python'))
    if len(cfg.zones)!=1:
        raise ValueError('Tato vymezená přejímka chladicího účtu podporuje právě jednu zónu.')
    zid=next(iter(cfg.zones))
    if any(row.zone_id!=zid for row in facts.contexts.values()):
        raise ValueError('Zdrojový chladicí kontext patří jiné zóně.')
    if not cfg.zones[zid].cooling_enabled:
        raise ValueError('Ve skutečném zadání není aktivní chladicí služba.')
    for found,expected,label in [(cfg.cooling_eer,facts.actual.seasonal_eer,'seasonalEER'),
            (cfg.cooling_distribution,facts.losses.distribution_efficiency,'distribution'),
            (cfg.cooling_emission,facts.losses.emission_efficiency,'emission')]:
        _close(found,expected,label)
    _average_choice(facts)
    if pv_present(cfg.pv) and not pv_selected(cfg.pv):
        raise ValueError('Přejímka samostatného chlazení nepřebírá následnou alokaci FVE, akumulace ani exportu.')
    return cfg,facts,zid


def _physical_case(case, context, thermal):
    from . import epb_building
    if not isinstance(case, epb_building.Building):
        raise ValueError('Chybí aktuální typovaný fyzický případ pro daný účel chlazení.')
    case=epb_building.Building.model_validate(case.model_dump(mode='python'))
    if len(case.zones)!=1 or case.zones[0].id!=context.zone_id:
        raise ValueError('Fyzická zóna nesouhlasí s chladicím kontextem.')
    zone=case.zones[0]
    if zone.unconditioned or zone.cooling_capacity_w<=0:
        raise ValueError('Fyzický případ nemá aktivní chlazení upravované zóny.')
    if not any(h.cooling_enabled for h in zone.hours[WARMUP:]):
        raise ValueError('Fyzický chladicí kalendář nemá zapnutou službu.')
    expected=[(m,h) for m in range(1,13) for _ in range(calendar.monthrange(2001,m)[1]) for h in range(1,25)]
    annual=zone.hours[WARMUP:]
    if len(annual)!=YEAR or any((h.month,h.hour_ending)!=slot for h,slot in zip(annual,expected)):
        raise ValueError('Chladicí kalendář musí obsahovat všech 8760 souvislých hodin bez DST.')
    if any(a.model_dump(mode='python')!=b.model_dump(mode='python')
            for a,b in zip(zone.hours[:WARMUP],annual[-WARMUP:])):
        raise ValueError('Inicializace chladicího případu neopakuje posledních 744 hodin stejného roku.')
    if thermal.get('hours_calculated')!=YEAR or thermal.get('warmup_hours')!=WARMUP:
        raise ValueError('Chybí rozsah a inicializace hodinového tepelného výsledku.')
    if thermal.get('input_sha256')!=hashlib.sha256(case.model_dump_json().encode()).hexdigest():
        raise ValueError('Tepelný výsledek nepatří aktuálnímu typovanému chladicímu případu.')
    if thermal.get('engine')!=epb_building.VERSION or thermal.get('implementation_sha256')!=epb_building.IMPLEMENTATION_SHA256:
        raise ValueError('Tepelný výsledek nepatří aktuální revizi řešiče.')
    return case,zone,annual


def verify(configuration, case, thermal, services, systems, evidence, *, purpose=None):
    """Recompute a current role ledger; never accept its upstream heat model.

    ``case`` is the typed Building actually used for this role. The thermal
    result must bind its native input hash/revision; system rows have their
    own exact8760clock. No arbitrary annual-total or cached PASS shortcut.
    """
    if purpose not in (None,'classification','requirement'):
        raise ValueError('Neznámý referenční účel chlazení.')
    role='actual' if purpose is None else purpose
    cfg,facts,zid=_typed(configuration,evidence)
    method_choice=_average_choice(facts)
    selected_method=method_choice['normative_component_source_verified']
    if role not in facts.contexts:
        raise ValueError('Chybí samostatný zdrojový a hodinový kontext chlazení: '+role)
    context=facts.contexts[role]
    physical,zone,annual=_physical_case(case,context,thermal)
    if not isinstance(services,dict) or set(services.get('zones',{}))!={zid}:
        raise ValueError('Chybí shodná živá službová zóna chlazení.')
    residential=services['zones'][zid].get('residential')
    if type(residential) is not bool or residential!=cfg.zones[zid].residential:
        raise ValueError('Chybí doložené shodné obytné/neobytné použití zóny.')
    suppressed=purpose is not None and residential
    eer,distribution,emission=([REFERENCE[k] for k in ('eer','distribution_efficiency','emission_efficiency')]
        if purpose else [facts.actual.seasonal_eer,facts.losses.distribution_efficiency,facts.losses.emission_efficiency])
    eer,distribution,emission=map(_fraction,(eer,distribution,emission))
    rows=thermal.get('hourly');output=systems.get('hourly')
    if not isinstance(rows,list) or not isinstance(output,list) or len(rows)!=YEAR or len(output)!=YEAR:
        raise ValueError('Chybí úplné hodinové tepelné a soustavové řady chlazení.')
    pv_loads = None
    if purpose is None and pv_selected(cfg.pv):
        from .penb_pv_accounting import Request, USES
        pv_loads = Request.model_validate(systems['photovoltaic_accounting']['input'])
        if (len(pv_loads.pv_net_production_kwh) != YEAR or set(pv_loads.epb_electricity_kwh) != USES
                or pv_loads.source_basis != cfg.pv.grid_export_evidence.source_basis):
            raise ValueError('Chybí úplná hodinová kniha elektrických služeb před FVE.')
    own_solar=[]
    expected=[];useful=[];emission_losses=[];distribution_losses=[];generator_load=[]
    for i,(row,system,hour) in enumerate(zip(rows,output,annual)):
        if not isinstance(row,dict) or set(row.get('zones',{}))!={zid}:
            raise ValueError('Hodinová potřeba chladu nesouhlasí se skutečnou zónou.')
        power=_number(row['zones'][zid].get('power_w'),'roompower')
        if power < -1e-7 and (not hour.cooling_enabled or -power>zone.cooling_capacity_w+1e-6):
            raise ValueError('Hodinový chlad překračuje zapnutí nebo kapacitu skutečné služby.')
        q=max(Fraction(0),-_fraction(power)/1000)
        room=Fraction(0) if suppressed else q
        em=room/emission;gen=em/distribution;electricity=gen/eer
        if not isinstance(system,dict) or type(system.get('hour_of_year')) is not int or system['hour_of_year']!=i+1:
            raise ValueError('Soustavová řada nemá souvislé hodinové pořadí 1–8760.')
        _close(system.get('cooling_kwh'),electricity,'hour'+str(i+1))
        if pv_loads is not None:
            _close(pv_loads.epb_electricity_kwh['cooling'][i], electricity, 'pre-PV cooling hour'+str(i+1))
            all_load=math.fsum(series[i] for series in pv_loads.epb_electricity_kwh.values())
            fraction=min(pv_loads.pv_net_production_kwh[i],all_load)/all_load if all_load else 0.
            own_solar.append(float(electricity)*fraction)
        useful.append(q);expected.append(electricity);generator_load.append(gen)
        emission_losses.append(em-room);distribution_losses.append(gen-em)
    annual_need=sum(useful,Fraction(0));annual_electric=sum(expected,Fraction(0))
    _close(thermal.get('annual_cooling_need_kwh'),annual_need,'annual room need')
    zone_rows=thermal.get('zones')
    if not isinstance(zone_rows,list) or len(zone_rows)!=1 or zone_rows[0].get('id')!=zid:
        raise ValueError('Chybí odpovídající roční tepelný výkaz zóny.')
    _close(zone_rows[0].get('annual_cooling_need_kwh'),annual_need,'annual zonal room need')
    _close(systems['end_uses'].get('cooling'),annual_electric,'annual delivered cooling')
    _close(systems['zones'][zid].get('cooling_kwh'),annual_electric,'annual zonal delivered cooling')
    carriers=systems.get('carrier_end_uses_kwh')
    if not isinstance(carriers,dict) or 'electricity' not in carriers:
        raise ValueError('Chybí vlastní elektrický energonositel chlazení.')
    if pv_loads is not None and 'onsite_solar' not in carriers:
        raise ValueError('Chybí rozdělení elektrického chlazení na síť a vlastní FVE.')
    def carrier_cooling(carrier, gross, own):
        return float(gross)-own if carrier=='electricity' else own if carrier=='onsite_solar' else 0.
    for carrier,uses in carriers.items():
        _close(uses.get('cooling'),carrier_cooling(carrier,annual_electric,math.fsum(own_solar)), 'carrier '+carrier)
    months=systems.get('monthly');thermal_months=thermal.get('monthly')
    if not isinstance(months,list) or not isinstance(thermal_months,list) or len(months)!=12 or len(thermal_months)!=12:
        raise ValueError('Chybí 12 měsíčních službových a tepelných výkazů chlazení.')
    monthly=[];start=0
    for month in range(1,13):
        stop=start+calendar.monthrange(2001,month)[1]*24
        q=sum(useful[start:stop],Fraction(0));e=sum(expected[start:stop],Fraction(0))
        sm,tm=months[month-1],thermal_months[month-1]
        if sm.get('month')!=month or tm.get('month')!=month:
            raise ValueError('Pořadí měsíčních chladicích výkazů je neplatné.')
        _close(tm.get('cooling_need_kwh'),q,'monthly room need'+str(month))
        _close(sm['end_uses'].get('cooling'),e,'monthly delivery'+str(month))
        if set(sm.get('carrier_end_uses_kwh',{}))!=set(carriers):
            raise ValueError('Měsíční energonositele chlazení se neshodují s roční knihou.')
        for carrier,uses in sm['carrier_end_uses_kwh'].items():
            _close(uses.get('cooling'),carrier_cooling(carrier,e,math.fsum(own_solar[start:stop])),
                'monthly carrier'+carrier+str(month))
        monthly.append(dict(month=month,room_need_kwh=float(q),electricity_kwh=float(e)))
        start=stop
    # This receipt records the fresh operands/results and read source revision,
    # never an accepted boolean supplied by configuration or persisted output.
    digest=_sha(dict(method=METHOD,implementation_sha256=IMPLEMENTATION_SHA256,
        role=role,configuration=cfg.model_dump(mode='json'),
        physical_case_sha256=thermal['input_sha256'],source=facts.model_dump(mode='json'),
        services=services,thermal_rows_sha256=_sha(rows),systems_cooling_rows=[r['cooling_kwh'] for r in output],
        pre_PV_electricity_sha256=_sha(pv_loads.model_dump(mode='json')) if pv_loads is not None else None,
        carrier_rows=carriers,monthly=monthly))
    return dict(method=METHOD,implementation_sha256=IMPLEMENTATION_SHA256,role=role,
        status='verified_component_for_declared_scope' if selected_method else 'method_evidence_missing',
        arithmetic_status='verified_arithmetic_for_declared_boundary',arithmetic_verified=True,
        hours_checked=YEAR,monthly_periods_checked=12,source_review=SOURCE_REVIEW,
        scope='one_zone_source_declared_seasonal_sensible_electric_compressor_inside_distribution_no_external_auxiliary',
        seasonal_operating_factor_is_supplied_input=True,
        actual_seasonal_factor_national_selection_verified=selected_method,
        selected_A25_A26_source_review=method_choice,
        normative_cooling_component_method_accepted=selected_method,
        detailed_EN16798_9_13_compressor_model_performed=False,
        reference_constants_verified=purpose is not None,
        residential_reference_delivered_cooling_excluded=suppressed,
        room_need_kwh=float(annual_need),accounted_room_need_kwh=0. if suppressed else float(annual_need),
        emission_additional_cooling_kwh=float(sum(emission_losses,Fraction(0))),
        distribution_additional_cooling_kwh=float(sum(distribution_losses,Fraction(0))),
        generator_cooling_output_kwh=float(sum(generator_load,Fraction(0))),
        generator_electricity_kwh=float(annual_electric),external_cooling_auxiliary_kwh=0.,
        cooling_electricity_from_onsite_pv_kwh=math.fsum(own_solar),
        internal_auxiliary_ownership='included_once_in_supplied_seasonal_EER',
        recoverable_room_feedback_calculated=False,latent_treatment_calculated=False,
        heat_balance_of_room_verified=False,whole_reference_verified=False,
        physical_case_sha256=thermal['input_sha256'],evidence_sha256=_sha(facts.model_dump(mode='json')),
        input_result_binding_sha256=digest,
        **(dict(accepted_scope_sha256=digest) if selected_method else {}),
        monthly=monthly,reasons=method_choice['reasons'],
        result_rows_recomputed=True,client_approval_or_saved_receipt_consumed=False,
        source_operands_are_declared=True,equipment_authenticity_verified=False,
        calculation_methods_accepted=False,can_issue=False)


def review(configuration,cases=None,evidence=None):
    """Audit actual and each legally required reference with distinct inputs.

    Cases use main pipeline names actual/reference/reference_requirement; each
    row must contain case (typed Building), thermal, services and systems.
    Omission of a required reference is a failure, never a shortcut to PASS.
    """
    from .penb_assessment_models import Assessment
    if not isinstance(configuration,Assessment):
        raise ValueError('Chybí živé typované zadání chlazení.')
    cfg=Assessment.model_validate(configuration.model_dump(mode='python'))
    if cfg.requirement_route is None:
        contract=dict(requirement_applicable=True,source_locator='No typed route: require both reference roles.')
    else:
        from .penb_requirements import reference_contract
        contract=reference_contract(cfg.requirement_route,requested_regime=cfg.requirement_reference_regime)
    required=['actual','classification']+(['requirement'] if contract['requirement_applicable'] else [])
    results={}
    for role,key in [('actual','actual'),('classification','reference'),('requirement','reference_requirement')]:
        if role not in required:
            results[role]=dict(role=role,status='not_applicable',arithmetic_verified=False,
                reason='Typed legal route has no requirement reference.',can_issue=False)
            continue
        try:
            if cases is None or key not in cases or evidence is None:
                raise ValueError('Chybí zdrojová fakta nebo aktuální případ chlazení: '+role)
            item=cases[key]
            results[role]=verify(cfg,item['case'],item['thermal'],item['services'],item['systems'],evidence,
                purpose=None if role=='actual' else role)
        except (ValueError,KeyError,TypeError,AttributeError) as error:
            results[role]=dict(role=role,status='method_evidence_missing',arithmetic_verified=False,
                reason=str(error),can_issue=False)
    complete=all(results[role].get('arithmetic_verified') is True for role in required)
    selected=complete and all(results[role].get('normative_cooling_component_method_accepted') is True for role in required)
    reasons=[]
    for role in required:
        item=results[role]
        if item.get('reason'):
            reasons.append(dict(code=role+'_current_context_or_ledger',detail=item['reason']))
        for reason in item.get('reasons',[]):
            if reason not in reasons:reasons.append(reason)
    return dict(method=METHOD,implementation_sha256=IMPLEMENTATION_SHA256,
        covers_only='source_and_service_conversion_component_not_room_heat_balance_or_whole_reference',
        required_roles=required,requirement_route_contract=contract,
        actual=results['actual'],references={key:results[key] for key in ('classification','requirement')},
        status='verified_component_for_declared_scope' if selected else 'method_evidence_missing',
        all_required_role_arithmetic_verified=complete,
        normative_cooling_method_accepted=selected,actual_seasonal_factor_national_selection_verified=selected,
        reasons=[] if selected else reasons,
        accepted_scope_sha256=_sha({role:results[role]['accepted_scope_sha256'] for role in required}) if selected else None,
        whole_building_methods_accepted=False,can_issue=False)
