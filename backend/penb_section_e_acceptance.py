"""Review annual and legacy daily H-only reporting conventions.

The current statutory Annex4 specifies the E balance's reported categories.
DEKSOFT's current EVO2 explanation describes the second annual calculation
and explicitly calls the daily split between gain sources approximate. This
review accepts that named reporting convention only; it does not claim it is
a uniquely prescribed ISO algorithm or broaden any thermal method's scope.
"""
import hashlib
import math
from functools import cache
from itertools import combinations
from pathlib import Path

from . import epb_building, penb_gain_attribution as gains

VERSION = 'section-E-H-only-EVO2-reporting-review-1'
ANNUAL_VERSION = 'section-E-source-replayed-annual-heating-review-1'
SOURCES = [
    dict(url='https://e-sbirka.gov.cz/sb/2020/264?zalozka=text',
         locator='Current wording amended222/2024; Annex4 protocol E',
         role='Required reporting categories, not a unique hourly attribution algorithm'),
    dict(url=gains.SOURCE, locator='HOD modul, EVO2, updated2025-02-28',
         role='Second annual calculation without interior gains; daily proportional source allocation is approximate'),
]


def _sha(case):
    return hashlib.sha256(case.model_dump_json().encode()).hexdigest()


def _near(a, b):
    return (type(a) in (int, float) and type(b) in (int, float)
            and math.isfinite(a) and math.isfinite(b)
            and abs(a-b) <= 1e-8 + 64*8760*math.ulp(1.)*max(1., abs(a), abs(b)))


def evaluate(actual_case, attribution, *, configuration=None, compiled=None, _annual_E_review=None):
    section = (attribution or {}).get('section_E') if isinstance(attribution,dict) else None
    if annual_candidate(section) or isinstance(section,dict) and 'cooling_outdoor_air' in section:
        cooling = False
        wet = False
        heating = heating_required(actual_case)
        try:
            review = _annual_E_review or annual_reviewer(dict(cases={'actual':actual_case},
                interior_gain_attribution=attribution),configuration,compiled)
            active_source = (compiled or {}).get('pipeline_active_systems')
            cooling = cooling_required(actual_case)
            wet = bool(section.get('humidity_sensible_balance')) or humidity_required(actual_case,active_source)
            if wet:
                if not has_local_humidity(actual_case) or not section.get('humidity_sensible_balance'):
                    raise ValueError('Pro tuto úpravu vlhkosti chybí doložený společný roční přepočet části E.')
                review('humidity')
            if cooling:
                if 'cooling_outdoor_air' not in section:
                    raise ValueError('Pro deklarované chlazení chybí roční bilance zisků a předchlazení.')
                verify_cooling_balance(actual_case,review('cooling'),compiled['energy_reference_area_m2'])
                if heating:
                    if section.get('heating_annual_gains') is None:
                        raise ValueError('Pro deklarované vytápění chybí souběžná roční bilance.')
                    verify_annual_balance(actual_case,review())
            else:
                if not heating_only(actual_case,configuration,active_source,allow_local_humidity=wet):
                    raise ValueError('Pro případy s chlazením nebo úpravou vlhkosti chybí úplná přejímka části E.')
                verify_annual_balance(actual_case,review())
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError) as error:
            return _annual_result(str(error),cooling=cooling,heating=heating,humidity=wet)
        return _annual_result(cooling=cooling,heating=heating,humidity=wet)
    reasons = []
    try:
        if not isinstance(actual_case, dict):
            raise ValueError('Chybí hodnocený výpočtový případ pro kontrolu části E.')
        physical = actual_case.get('physical_input')
        thermal = actual_case.get('thermal')
        if not isinstance(physical, epb_building.Building):
            raise ValueError('Chybí skutečný typovaný tepelný vstup části E.')
        if not isinstance(thermal, dict):
            raise ValueError('Chybí skutečný tepelný výsledek hodnocené budovy pro část E.')
        if not isinstance(attribution, dict) or not attribution:
            raise ValueError('Chybí interior_gain_attribution: pro část E zapněte include_gain_attribution a proveďte skutečný roční přepočet bez vnitřních a okenních solárních zisků.')
        digest = _sha(physical)
        if thermal.get('input_sha256') != digest or attribution.get('actual_input_sha256') != digest:
            raise ValueError('Část E není svázána s hodnoceným tepelným vstupem.')
        section = attribution.get('section_E')
        if not isinstance(section, dict):
            raise ValueError('Chybí výkaz interior_gain_attribution.section_E ze skutečného přepočtu a samostatných zdrojových řad zisků.')
        if not gains.complete_reporting_data(section,expected_actual_input_sha256=digest):
            details = section.get('blocking_reasons')
            detail = (' Důvody: ' + '; '.join(details) + '.') if (
                isinstance(details, list) and details and all(isinstance(v, str) and v for v in details)) else ''
            raise ValueError('Zdrojová a denní bilance části E není úplná nebo uzavřená.' + detail)
        if section['audit']['source_reconciliation']['actual_input_sha256'] != digest:
            raise ValueError('Zdrojové řady části E patří jinému tepelnému vstupu.')
        without = physical.model_dump(mode='json')
        for zone in without['zones']:
            for hour in zone['hours']:
                hour['internal_gains_w'] = 0.
            for surface in zone['surfaces']:
                if surface['boundary'] == 'outdoors':
                    surface['window_solar_transmittance'] = 0.
        without = epb_building.Building.model_validate(without)
        active = any(z.active_ahu_supply is not None for z in physical.zones)
        if active:
            if attribution.get('active_supply_repredicted_for_counterfactual') is not True:
                raise ValueError('Aktivní přívod části E potřebuje vlastní opakovaně předpovězený stav.')
            from . import penb_active_counterfactual
            without=penb_active_counterfactual.verify(without,attribution,configuration,compiled)
        elif attribution.get('active_counterfactual_witness') is not None:
            raise ValueError('Neaktivní model části E nesmí převzít cizí aktivní přívod.')
        if (attribution['counterfactual_input_sha256'] != _sha(without)
                or attribution['counterfactual_thermal_implementation_sha256'] != thermal['implementation_sha256']
                or attribution['additional_annual_hours_calculated'] != 8760
                or attribution['values_clipped'] is not False
                or attribution['daily_allocation_is_approximate'] is not True
                or section['values_clipped'] is not False
                or section['daily_allocation_is_approximate'] is not True):
            raise ValueError('Chybí nezávislý roční vstup bez zisků nebo je změněna vykazovací konvence.')
        if (not _near(attribution['actual_heating_kwh'], thermal['annual_heating_need_kwh'])
                or not _near(section['heating']['heating_need_kwh'], thermal['annual_heating_need_kwh'])
                or not _near(attribution['effective_interior_gains_kwh'],
                    attribution['heating_without_interior_gains_kwh'] - thermal['annual_heating_need_kwh'])):
            raise ValueError('Část E nesouhlasí s vlastní roční potřebou vytápění.')
        rows = {row['zone_id']: row for row in attribution['zones']}
        if (len(rows) != len(attribution['zones'])
                or set(rows) != {zone.id for zone in physical.zones}
                or len(thermal['hourly']) != 8760):
            raise ValueError('Část E nepokrývá aktuální zóny a celoroční výsledek.')
        for zone in physical.zones:
            days = rows[zone.id]['daily']
            if [day['day'] for day in days] != list(range(1, 366)):
                raise ValueError('Denní kalendář části E není úplný.')
            for n, day in enumerate(days):
                baseline = math.fsum(max(0., hour['zones'][zone.id]['power_w'])
                    for hour in thermal['hourly'][n*24:(n+1)*24])/1000
                if not _near(day['actual_heating_kwh'], baseline):
                    raise ValueError('Denní základ části E neodpovídá skutečným hodinovým výkonům.')
                if (not _near(day['effective_interior_gains_kwh'],
                        day['heating_without_interior_gains_kwh'] - baseline)
                        or not _near(section['audit']['daily_source_allocation'][zone.id][n]['effective_interior_gains_kwh'],
                            day['effective_interior_gains_kwh'])):
                    raise ValueError('Denní rozdělení zisků nesouhlasí s oběma skutečně vykázanými tepelnými průběhy.')
        if not _near(math.fsum(row['counterfactual_heating_need_kwh']
                for row in section['audit']['zones'].values()),
                attribution['heating_without_interior_gains_kwh']):
            raise ValueError('Souhrnná potřeba bez zisků nesouhlasí s bilancemi zón.')
    except (ValueError, TypeError, KeyError, AttributeError) as error:
        reasons.append(str(error))
    return dict(version=VERSION,
        status='verified_component_for_declared_scope' if not reasons else 'method_evidence_missing',
        reporting_convention_verified=not reasons, reasons=reasons, sources=SOURCES,
        source_code_sha256=hashlib.sha256(Path(gains.__file__).read_bytes()).hexdigest(),
        scope='H-only source-reconciled counterfactual and approximate daily attribution',
        daily_source_split_is_approximate=True,
        unique_normative_attribution_algorithm_claimed=False,
        other_used_thermal_methods_accepted_by_this_review=False, can_issue=False)


def annual_candidate(section):
    row = section.get('heating_annual_gains') if isinstance(section,dict) else None
    return isinstance(row,dict) and any(field in row for field in ('losses_kwh','loss_audit','losses_unavailable_reason'))


def mark_annual_available(protocol, review):
    if (review.get('version')!=ANNUAL_VERSION or not review.get('reporting_convention_verified')):
        return
    for row in protocol['sections']:
        if row['id']=='E':
            row.update(data_available=True,reason=None,status='working_data_available')
    protocol['all_required_data_available']=all(row['data_available'] for row in protocol['sections']
        if row.get('required_for_complete_unsigned',row['id']!='K'))


def cooling_required(actual):
    physical = actual.get('physical_input') if isinstance(actual,dict) else None
    return isinstance(physical,epb_building.Building) and any(z.cooling_capacity_w>0 for z in physical.zones)


def heating_required(actual):
    physical = actual.get('physical_input') if isinstance(actual,dict) else None
    return isinstance(physical,epb_building.Building) and any(z.heating_capacity_w>0 for z in physical.zones)


def _actuators(active_source):
    profile = ((active_source or {}).get('ahu') or {}).get('actual') or {}
    return [*(profile.get('zones') or ()),*(profile.get('devices') or ())]


def _end_use_present(actual, key):
    systems = actual.get('systems') or {}
    books = (systems.get('end_uses') or {},*(systems.get('carrier_end_uses_kwh') or {}).values())
    return any(not _near(book.get(key,0.),0.) for book in books)


def humidity_required(actual, active_source=None):
    systems = actual.get('systems') or {}
    return (bool(systems.get('fitout_humidity_coupling')) or _end_use_present(actual,'humidity')
        or any(item.get('humidifier') is not None for item in _actuators(active_source)))


def has_local_humidity(actual):
    return bool((actual.get('systems') or {}).get('fitout_humidity_coupling'))


def heating_only(actual, configuration, active_source=None, *, allow_local_humidity=False):
    from .penb_assessment_models import Assessment

    if not isinstance(actual,dict) or not isinstance(actual.get('physical_input'),epb_building.Building):
        return False
    configuration = configuration if isinstance(configuration,Assessment) else Assessment.model_validate(configuration)
    thermal = actual.get('thermal') or {}
    return (not cooling_required(actual) and not any(use.cooling_enabled for use in configuration.zones.values())
        and _near(thermal.get('annual_cooling_need_kwh'),0.)
        and (allow_local_humidity or not humidity_required(actual,active_source))
        and not _end_use_present(actual,'cooling')
        and all(item.get('cooling_coil') is None for item in _actuators(active_source)))


def _annual_result(error=None, *, cooling=False, heating=True, humidity=False):
    from . import penb_section_e_heating_gains as annual

    sources = {'heating':hashlib.sha256(Path(annual.__file__).read_bytes()).hexdigest()} if heating else {}
    if cooling:
        from . import penb_section_e_active_air,penb_section_e_outdoor_air
        for key,module in (('cooling',penb_section_e_outdoor_air),('cooling_active',penb_section_e_active_air)):
            sources[key] = hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
    if humidity:
        from . import penb_section_e_humidity
        sources['humidity'] = hashlib.sha256(Path(penb_section_e_humidity.__file__).read_bytes()).hexdigest()
    scope = 'H-only source-reconciled annual gains and losses'
    if cooling:
        scope = ('source-reconciled annual heating and sensible cooling balances' if heating
            else 'source-reconciled annual sensible cooling balance')
    if humidity:
        scope += ' with local humidity effects'
    return dict(version=ANNUAL_VERSION,
        status='method_evidence_missing' if error else 'verified_component_for_declared_scope',
        reporting_convention_verified=error is None, reasons=[error] if error else [],sources=SOURCES[:1],
        source_code_sha256=sources.get('heating',sources.get('cooling')),
        source_code_sha256_by_report=sources,scope=scope,
        daily_source_split_is_approximate=False, unique_normative_attribution_algorithm_claimed=False,
        other_used_thermal_methods_accepted_by_this_review=False, can_issue=False)


def verify_annual_balance(actual, report):
    from . import penb_section_e_heating_gains as annual

    if report is None or report.get('method')!=annual.METHOD:
        raise ValueError('Chybí roční přepočet tepelných toků z doložených vstupů.')
    if not report.get('losses_kwh'):
        raise ValueError(report.get('losses_unavailable_reason') or 'Chybí úplné roční ztráty vytápění.')
    if has_local_humidity(actual) and report.get('humidity_replay_bound') is not True:
        raise ValueError('Roční zisky vytápění postrádají přepočet tepelného účinku úpravy vlhkosti.')
    thermal,zones,digest = _bound_native(actual,report)
    if not heating_required(actual):
        raise ValueError('Přejímka ročního vytápění vyžaduje deklarovanou vytápěnou zónu.')
    hourly = thermal['hourly']
    native = math.fsum(max(0.,row['power_w']) for h in hourly for row in h['zones'].values())/1000
    need = report['actual_heating_need_kwh']
    if not _near(need,native) or not _near(need,thermal['annual_heating_need_kwh']):
        raise ValueError('Vykázaná potřeba vytápění neodpovídá skutečným hodinovým výkonům.')
    losses = report['losses_kwh']
    if set(losses)!={'envelope','ventilation','infiltration','total'} or not _near(
            losses['total'],math.fsum(losses[k] for k in ('envelope','ventilation','infiltration'))):
        raise ValueError('Chybí součet povinných kategorií tepelných ztrát.')
    audit = report['loss_audit']
    if set(audit['zones'])!=zones:
        raise ValueError('Roční výkaz ztrát neobsahuje všechny hodnocené zóny.')
    if any(not _near(losses[k],math.fsum(z[k] for z in audit['zones'].values()))
           for k in ('envelope','ventilation','infiltration')):
        raise ValueError('Souhrn tepelné bilance neodpovídá součtu po zónách.')
    scenarios = {tuple(row['retained_sources']):row for row in report['scenarios']}
    required = {group for n in range(len(annual.GROUPS)+1) for group in combinations(annual.GROUPS,n)}
    if set(scenarios)!=required or len(report['scenarios'])!=len(required):
        raise ValueError('Chybí přepočet některé kombinace zdrojů zisků.')
    without = report['without_gains_heating_need_kwh']
    balance = math.fsum((losses['total'],audit.get('interzone',{}).get('net_kwh',0.),
        audit.get('room_system_exchange',{}).get('net_loss_kwh',0.),audit['below_mode_threshold_kwh']))
    if (scenarios[annual.GROUPS]['input_sha256']!=digest or not _near(need,scenarios[annual.GROUPS]['heating_need_kwh'])
            or audit['input_sha256']!=scenarios[()]['input_sha256']
            or not _near(without,scenarios[()]['heating_need_kwh']) or not _near(without,balance)):
        raise ValueError('Roční výkaz ztrát nesouhlasí s přepočtem bez zisků.')
    useful = report['useful_gains_kwh']
    if set(useful)!=set(annual.GROUPS) or not _near(report['total_useful_gains_kwh'],math.fsum(useful.values())) or not _near(
            without,math.fsum((need,report['total_useful_gains_kwh']))):
        raise ValueError('Využitelné zisky neuzavírají roční potřebu vytápění.')


def _bound_native(actual, report):
    physical = actual['physical_input']
    thermal = actual['thermal']
    engine,implementation = epb_building.result_implementation(physical)
    digest = _sha(physical)
    if (thermal.get('input_sha256'),thermal.get('engine'),thermal.get('implementation_sha256'),
            thermal.get('hours_calculated'),thermal.get('warmup_hours')) != (digest,engine,implementation,8760,744):
        raise ValueError('Roční bilance musí patřit aktuálnímu fyzickému zadání a použitému tepelnému jádru.')
    if report.get('actual_input_sha256')!=digest or len(thermal.get('hourly') or ())!=8760:
        raise ValueError('Chybí úplný hodinový výsledek hodnoceného zadání části E.')
    zones = {z.id for z in physical.zones}
    if any(set(h['zones'])!=zones for h in thermal['hourly']):
        raise ValueError('Hodinový výsledek části E nepokrývá všechny hodnocené zóny.')
    return thermal,zones,digest


def verify_cooling_balance(actual, report, reference_area):
    from . import penb_section_e_active_air as active, penb_section_e_outdoor_air as air

    if report:
        for key in ('air_unavailable_reason','envelope_unavailable_reason','gains_unavailable_reason'):
            if report.get(key):
                raise ValueError(report[key])
    if (not report or report.get('method') not in (air.METHOD,air.PASSIVE_METHOD,air.PRESSURE_METHOD,*active.METHODS)
            or not report.get('gains') or report.get('envelope_active_supply_held_at_actual')):
        raise ValueError('Chybí úplný roční výkaz zisků a předchlazení pro zvolenou soustavu.')
    if has_local_humidity(actual) and report.get('humidity_replay_bound') is not True:
        raise ValueError('Předchlazení postrádá přepočet tepelného účinku úpravy vlhkosti.')
    thermal,_,digest = _bound_native(actual,report)
    if not cooling_required(actual):
        raise ValueError('Přejímka ročního chlazení vyžaduje deklarované zónové chlazení.')
    if not heating_required(actual) and not _near(thermal.get('annual_heating_need_kwh'),0.):
        raise ValueError('Hodinový případ vykazuje vytápění mimo deklarovaný rozsah části E.')
    need = report['actual_cooling_need_kwh']
    native = math.fsum(max(0.,-row['power_w']) for h in thermal['hourly'] for row in h['zones'].values())/1000
    if not _near(need,native) or not _near(need,thermal['annual_cooling_need_kwh']):
        raise ValueError('Vykázaná potřeba chlazení neodpovídá skutečným hodinovým výkonům.')
    scenarios = report['scenarios']
    if set(scenarios)!=set(air.VARIANTS):
        raise ValueError('Chybí přepočet některé kombinace větrání a infiltrace.')
    no_vent,no_infil,both = (scenarios[name]['cooling_need_kwh'] for name in
        ('without_ventilation','without_infiltration','without_both'))
    effects = report['effects_kwh']
    if not all((_near(effects['ventilation'],math.fsum((no_vent-need,both-no_infil))/2),
            _near(effects['infiltration'],math.fsum((no_infil-need,both-no_vent))/2),
            _near(effects['combined'],math.fsum((effects['ventilation'],effects['infiltration']))),
            _near(effects['combined'],both-need))):
        raise ValueError('Přínosy větrání a infiltrace se neuzavírají proti ročním přepočtům.')
    baseline = scenarios['without_both']['input_sha256']
    final,without_precooling,envelope_effect = baseline,both,0.
    if envelope := report.get('envelope'):
        if (report.get('envelope_after_removing_outdoor_air') is not True
                or envelope['actual_input_sha256']!=digest or envelope['comparison_input_sha256']!=baseline
                or not _near(envelope['baseline_need_kwh'],both)
                or not _near(envelope['effect_kwh'],envelope['changed_need_kwh']-both)):
            raise ValueError('Výkaz prostupu není svázán s přepočtem po odebrání předchlazení vzduchem.')
        final,without_precooling,envelope_effect = (envelope[key] for key in ('changed_input_sha256','changed_need_kwh','effect_kwh'))
    else:
        physical = actual['physical_input']
        cooled = [zone for zone in physical.zones if zone.cooling_capacity_w>0]
        cooled_ids = {zone.id for zone in cooled}
        if (any(z.thermal_bridges_w_k or any(s.boundary!='adiabatic' for s in z.surfaces) for z in cooled)
                or any(link.zone_a in cooled_ids and link.zone_b is None for link in physical.operative_bridge_links or ())
                or any(cooled_ids & buffer.zone_conductance_w_k.keys() for buffer in physical.external_unconditioned)):
            raise ValueError('Chybí samostatný přepočet přenosu přes vnější obálku.')
    gains = report['gains']
    if (gains.get('method')!='section-e-cooling-gains-annual-two-removal-orders-v1'
            or gains.get('signed_contributions_retained') is not True
            or not _near(gains['energy_reference_area_m2'],reference_area) or reference_area<=0
            or not _near(gains['actual_cooling_need_kwh_m2'],need/reference_area)
            or not _near(gains['actual_cooling_need_kwh'],need)):
        raise ValueError('Roční a měrná potřeba chlazení neodpovídají vykazované ploše a hodinovým výkonům.')
    precooling = math.fsum((effects['combined'],envelope_effect))
    rows = gains['scenarios']
    if (set(rows)!={'with_all_gains','without_internal','without_solar','without_both'}
            or rows['with_all_gains']['input_sha256']!=final
            or not _near(rows['with_all_gains']['cooling_need_kwh'],without_precooling)):
        raise ValueError('Přepočty zisků nepoužívají stejný základ předchlazení.')
    no_internal,no_solar,other = (rows[key]['cooling_need_kwh'] for key in ('without_internal','without_solar','without_both'))
    expected = dict(internal=math.fsum((without_precooling-no_internal,no_solar-other))/2,
        transmitted_solar=math.fsum((without_precooling-no_solar,no_internal-other))/2,other=other)
    if (set(gains['gains_kwh'])!=set(expected) or any(not _near(gains['gains_kwh'][k],v) for k,v in expected.items())
            or not _near(gains['precooling_kwh'],precooling)
            or not _near(gains['total_gains_kwh'],math.fsum(expected.values()))
            or not _near(gains['total_gains_kwh']-precooling,need)):
        raise ValueError('Zisky a předchlazení neuzavírají roční potřebu chlazení.')
    if report['method'] in active.METHODS:
        book = report['actual_separate_ahu_coil_cooling_kwh']
        expected_coil = active._coil_cooling(actual['applied_ahu_result'])
        if (report.get('fresh_active_supply_in_each_variant') is not True or set(book)!=set(expected_coil)
                or any(not _near(book[k],v) for k,v in expected_coil.items()) or not _near(book['humidity'],0.)):
            raise ValueError('Místní bilance chlazení nedokládá samostatnou energii chladiče VZT.')
        if report['method']==active.SENSIBLE_METHOD and (report.get('active_air_cuts_keep_physical_flows') is not True
                or report.get('active_air_outdoor_share')!='actual_terminal_temperature_times_fresh_volume'):
            raise ValueError('Přepočet předchlazení musí oddělit tepelný účinek venkovní složky a zachovat fyzické průtoky.')


def annual_reviewer(result, configuration, compiled=None):
    """One private replay per case review, shared by calculation and PDF checks."""
    attribution = result.get('interior_gain_attribution') or {}
    section = attribution.get('section_E') or {}
    if not any(section.get(key) is not None for key in ('heating_annual_gains','cooling_outdoor_air')):
        return None

    @cache
    def run(mode):
        try:
            actual = result['cases']['actual']
            if mode=='humidity':
                return (verify_humidity_replay(actual,section.get('humidity_sensible_balance')),None)
            original = result.get('original_services_for_reporting')
            active_source = result.get('section_e_active_source') or result.get('section_e_active_air_source')
            active_services = original
            services = original
            if compiled is not None:
                services = compiled['services']
                compiled_active = compiled.get('pipeline_active_systems')
                if active_source is not None and active_source!=compiled_active:
                    raise ValueError('VZT v části E nepatří k aktuálnímu registrovanému zadání.')
                if any(zone.active_ahu_supply for zone in actual['physical_input'].zones):
                    from .penb_active_systems import ActiveSystems
                    from .penb_active_composition import validate_origin
                    active_services = compiled['pipeline_active_original_services']
                    active_source = compiled_active
                    active = ActiveSystems.model_validate(active_source)
                    if 'actual' not in active.ahu:
                        raise ValueError('Aktivní přívod části E potřebuje aktuální zdrojovou soustavu hodnocené budovy.')
                    validate_origin(active,configuration,
                        dict(services=active_services),'actual',compiled['actual'])
            if mode=='cooling':
                area = compiled['energy_reference_area_m2'] if compiled is not None else result['energy_reference_area_m2']
                return (verify_cooling_replay(actual,section['cooling_outdoor_air'],configuration,
                    active_services if active_source else services,area,active_source=active_source),None)
            return (verify_annual_heating(actual,section['heating_annual_gains'],configuration,services,
                active_source=active_source,active_services=active_services),None)
        except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError) as error:
            return (None,error)

    def review(mode='heating'):
        value,error = run(mode)
        if error is not None:
            raise ValueError(str(error)) from error
        return value

    return review


def verify_cooling_replay(actual, saved, configuration, services, reference_area, *, active_source=None):
    from . import penb_section_e_outdoor_air
    from .penb_assessment_models import Assessment
    from .penb_active_systems import ActiveSystems

    enabled = (configuration.include_gain_attribution if isinstance(configuration,Assessment)
        else configuration.get('include_gain_attribution'))
    active = {}
    if active_source:
        typed = configuration if isinstance(configuration,Assessment) else Assessment.model_validate(configuration)
        active['active_source'] = (typed,ActiveSystems.model_validate(active_source))
    if has_local_humidity(actual):
        from .penb_section_e_humidity import replay_for
        typed = configuration if isinstance(configuration,Assessment) else Assessment.model_validate(configuration)
        active['humidity_replay'] = replay_for(actual,typed,services)
    current = penb_section_e_outdoor_air.calculate(actual,services,include_envelope=True,
        cooling_reference_area_m2=reference_area,**active)
    if not enabled or current is None or current!=saved:
        raise ValueError('Předchlazení a zisky chlazení neodpovídají přepočtu z aktuálního zadání.')
    return current


def verify_annual_heating(actual, heating_annual, configuration, services, *, active_source=None, active_services=None):
    """Rebuild a saved annual report from its current physical and source inputs."""
    from . import penb_section_e_heating_gains
    from .penb_assessment_models import Assessment
    typed = configuration if isinstance(configuration,Assessment) else Assessment.model_validate(configuration)
    solve=None
    options={}
    if has_local_humidity(actual):
        from .penb_section_e_humidity import replay_for
        options['humidity_replay']=replay_for(actual,typed,services)
    if raw := active_source:
        from .penb_active_systems import ActiveSystems
        from .penb_active_variants import thermal_counterfactual
        active=ActiveSystems.model_validate(raw)
        solve=lambda case:thermal_counterfactual(case,active,typed,active_services or services)
    try:
        current=penb_section_e_heating_gains.calculate(actual,services,
            light_fractions=penb_section_e_heating_gains.lighting_fractions(typed),thermal_calculator=solve,**options)
    except ArithmeticError as error:
        raise ValueError(str(error)) from error
    loss_fields={'losses_kwh','loss_audit','losses_unavailable_reason'}
    observed=current
    saved=heating_annual
    if current is not None and loss_fields.isdisjoint(saved):
        current=observed={key:value for key,value in current.items() if key not in loss_fields}
    elif (current is not None and {'loss_audit','losses_kwh'}.isdisjoint(saved)
            and str(saved.get('losses_unavailable_reason')).rsplit(': ',1)[-1] in (
                'Mezizónové proudění nebo tepelné vazby potřebují vlastní výkaz přenosu.',
                'Společné příčky nebo nevytápěné prostory potřebují samostatnou bilanci přenosu a akumulace mezi zónami.',
                'přívod vyžaduje samostatný rozklad vnitřních toků VZT.',
                'samostatný podepsaný tepelný tok vyžaduje vlastní rozklad ztrát.')):
        # An older scope restriction may be replaced by the freshly
        # derived loss rows after all original gain rows still match.
        observed={key:value for key,value in current.items() if key not in loss_fields}
        saved={key:value for key,value in saved.items() if key not in loss_fields}
    elif current is not None and (method := (saved.get('loss_audit') or {}).get('method')):
        observed=penb_section_e_heating_gains.legacy_ventilation_projection(current,method)
    if (observed is not None and saved.get('active_supply_recomputed') is True
            and observed.get('active_supply_recomputed') is False
            and all(row['input_sha256']==observed['actual_input_sha256'] for row in observed['scenarios'])):
        # Older runs marked an active port as replayed even when
        # there were no source gains and only the actual run was used.
        observed={**observed,'active_supply_recomputed':True}
    if not typed.include_gain_attribution or observed is None or observed!=saved:
        raise ValueError('Roční bilance vytápění neodpovídá přepočtu z doložených hodinových zdrojů.')
    return current


def verify_humidity_replay(actual, saved):
    from . import penb_section_e_humidity

    current = penb_section_e_humidity.calculate(actual,include_load_effect=True)
    if current is None or current!=saved:
        raise ValueError('Citelné toky úpravy vlhkosti neodpovídají současnému hodinovému výpočtu.')
    return current
