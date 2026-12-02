"""Configuration applicability and bounded evidence, not a user approval API.

Only typed physical inputs can establish an absent physical branch. A mapped
standard component is distinct from acceptance of the complete calculation.
There is deliberately no input flag that promotes a method or legal issuance.
"""
import math
from typing import Literal
from pydantic import Field, StrictBool, StrictInt
from .models import Model

Presence = Literal['present', 'absent', 'unknown']
ComponentStatus = Literal['not_applicable', 'verified_component_for_declared_scope',
                          'method_evidence_missing', 'input_context_missing',
                          'active_reference_floor_minimum_interpretation_disclosed']
REFERENCE_FLOOR_MINIMUM_ID = 'reference_ground_hourly_minimum'
REFERENCE_FLOOR_MINIMUM_NOTICE = 'active_reference_floor_minimum_interpretation_disclosed'
REFERENCE_FLOOR_MINIMUM_SCOPE = 'design_floor_minimum_scalar_with_declared_hourly_ground_model'


class Scope(Model):
    physical_input_known: StrictBool = False
    zone_count: StrictInt | None = Field(default=None, ge=1)
    single_zone_outdoor: StrictBool = False
    ground: Presence = 'unknown'
    interzone: Presence = 'unknown'
    cooling: Presence = 'unknown'
    mechanical_ventilation: Presence = 'unknown'
    directed_airflow: Presence = 'unknown'
    pressure_infiltration: Presence = 'unknown'
    supply_air: Presence = 'unknown'
    actual_supply_air: Presence = 'unknown'
    reference_supply_air: Presence = 'unknown'
    passive_heat_recovery: Presence = 'unknown'
    actual_passive_heat_recovery: Presence = 'unknown'
    reference_passive_heat_recovery: Presence = 'unknown'
    internal_mass: Presence = 'unknown'
    solar: Presence = 'unknown'
    glazing: Presence = 'unknown'
    lighting: Presence = 'unknown'
    humidity: Presence = 'unknown'
    pv: Presence = 'unknown'
    storage: Presence = 'unknown'


class Component(Model):
    id: str
    applicability: Presence
    status: ComponentStatus
    scope: str
    reason: str
    evidence: list[str] = Field(default_factory=list)


def _presence(value):
    return 'present' if value else 'absent'


def reference_floor_minimum_notice_is_disclosed(row, interpretation):
    """Specific nonverified notice, not a generic method-acceptance shortcut.

    Callers must supply the current server-recomputed scalar interpretation.
    Completion additionally reproduces it from the typed configuration/model;
    this predicate never reads a client or cached approval flag.
    """
    if not isinstance(row, dict) or not isinstance(interpretation, dict):
        return False
    references = interpretation.get('references')
    return (row.get('id') == REFERENCE_FLOOR_MINIMUM_ID
        and row.get('status') == REFERENCE_FLOOR_MINIMUM_NOTICE
        and row.get('applicability') == 'present'
        and row.get('scope') == REFERENCE_FLOOR_MINIMUM_SCOPE
        and interpretation.get('status') == REFERENCE_FLOOR_MINIMUM_NOTICE
        and interpretation.get('scope') == REFERENCE_FLOOR_MINIMUM_SCOPE
        and interpretation.get('active') is True
        and interpretation.get('blocking') is False
        and interpretation.get('scalar_requirement_verified') is True
        and interpretation.get('hourly_minimum_transform_verified') is False
        and interpretation.get('specialist_interpretation_review_required') is True
        and interpretation.get('numerical_ground_operands_changed') is False
        and interpretation.get('can_issue') is False
        and interpretation.get('reasons') == []
        and isinstance(interpretation.get('disclosure'), str)
        and bool(interpretation['disclosure'].strip())
        and row.get('reason') == interpretation['disclosure']
        and isinstance(references, dict)
        and 'classification' in references
        and any(role.get('active') is True for role in references.values()
                if isinstance(role, dict)))


def physical_scope(configuration, compiled):
    from .epb_building import Building
    actual = compiled.get('actual')
    scope = Scope()
    if isinstance(actual, Building):
        zones = actual.zones
        surfaces = [s for z in zones for s in z.surfaces]
        interzone = bool(actual.partitions or actual.air_links or actual.thermal_links)
        scope = Scope(physical_input_known=True, zone_count=len(zones),
            ground=_presence(any(z.ground is not None or any(s.boundary == 'ground' for s in z.surfaces) for z in zones)),
            interzone=_presence(interzone),
            cooling=_presence(any(z.cooling_capacity_w > 0 and any(h.cooling_enabled for h in z.hours) for z in zones)),
            mechanical_ventilation=_presence(any(use.mechanical_ventilation for use in configuration.zones.values()) or
                any(h.mechanical_airflow_m3_h > 0 for z in zones for h in z.hours)),
            directed_airflow=_presence(actual.directed_airflow is not None),
            pressure_infiltration=_presence(any(z.pressure_infiltration is not None for z in zones)),
            actual_supply_air=_presence(any(z.ventilation_supply_profile is not None for z in zones)),
            reference_supply_air=_presence(bool(configuration.reference_ventilation_supply_profiles)),
            actual_passive_heat_recovery=_presence(any(getattr(z, 'passive_balanced_heat_recovery', None) is not None for z in zones)),
            reference_passive_heat_recovery=_presence(bool(getattr(configuration, 'reference_passive_balanced_heat_recovery', None))),
            internal_mass=_presence(bool(actual.internal_masses)),
            pv=_presence(bool(configuration.pv.capacity_kwp or configuration.pv.normative_production is not None or
                configuration.pv.accounting_evidence is not None or configuration.renewable_hub is not None)),
            storage=_presence(bool(configuration.pv.battery_kwh or configuration.pv.immersion_kw or configuration.pv.battery_subsystem is not None or configuration.pv.thermal_preheater is not None or
                configuration.renewable_hub is not None and(any(p.battery is not None for p in configuration.renewable_hub.producers)or configuration.renewable_hub.thermal_stores))),
            solar=_presence(any(s.solar_absorptance > 0 or s.window_solar_transmittance > 0 for s in surfaces)),
            glazing='unknown',
            single_zone_outdoor=bool(len(zones) == 1 and surfaces and not interzone and
                not actual.internal_masses and actual.directed_airflow is None and
                all(z.pressure_infiltration is None and z.ground is None for z in zones) and
                all(s.boundary == 'outdoors' for s in surfaces)))
        scope.supply_air = _presence(scope.actual_supply_air == 'present' or scope.reference_supply_air == 'present')
        scope.passive_heat_recovery = _presence(scope.actual_passive_heat_recovery == 'present' or scope.reference_passive_heat_recovery == 'present')
        envelope = compiled.get('envelope')
        if isinstance(envelope, list) and envelope and all(isinstance(e, dict) and
                e.get('construction') in configuration.constructions for e in envelope):
            scope.glazing = _presence(any(e.get('construction_kind', e.get('construction')) == 'window' or
                e.get('construction_kind', e.get('construction')) == 'door' and
                configuration.constructions[e['construction']].glazing_optics is not None for e in envelope))
        if scope.glazing == 'present':
            scope.solar = 'present'  # referenceg_R can be nonzero when actualg is zero
        services = compiled.get('services', {}).get('zones', {})
        if set(services) == {z.id for z in zones}:
            arrays = [services[z.id].get(key) for z in zones for key in ['lighting_kwh', 'reference_lighting_kwh']]
            if all(isinstance(a, list) and len(a) == 8760 and all(
                    type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in a) for a in arrays):
                scope.lighting = _presence(any(any(a) for a in arrays))
    declared = (compiled.get('input_review') or {}).get('features', {}).get('humidity')
    if type(declared) is bool:
        scope.humidity = _presence(declared)
    return scope


def _reference_values(configuration, compiled):
    """Recompute the actual supported selection; do not trust a forged audit."""
    if configuration.reference_selection_policy != 'source_checked_geometry' and not configuration.reference_selections:
        return False
    try:
        from . import penb_reference_calculation as refs
        selected = (refs.geometry_selections(compiled, configuration,
            boundary_contexts=configuration.reference_boundary_contexts)
            if configuration.reference_selection_policy == 'source_checked_geometry'
            else configuration.reference_selections)
        checked = refs.audit_selections(compiled, configuration, selected)
        # The audit checks complete coverage of the applicable catalog.
        return bool(checked)
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def report(configuration, compiled, *, system_cases=None, reference_capacity_acceptance=None,
           source_document=None):
    scope = physical_scope(configuration, compiled)
    service_configuration,service_compiled,service_cases=configuration,compiled,system_cases
    battery_view=None
    thermal_preheater=configuration.pv.thermal_preheater is not None
    if thermal_preheater:
        from . import penb_thermal_store_acceptance
        service_configuration,service_compiled,service_cases=penb_thermal_store_acceptance.upstream_view(
            configuration,compiled,system_cases)
    elif configuration.pv.battery_subsystem is not None:
        from . import penb_battery_project
        battery_view=penb_battery_project.upstream_view(configuration,compiled,system_cases)
        service_configuration,service_compiled,service_cases=battery_view
        if configuration.seasonal_heat_pump_evidence is not None:
            service_configuration,service_compiled,service_cases=penb_battery_project.upstream_view(
                configuration,compiled,system_cases,include_direct_PV=False)
    components = []
    def add(id_, applicability, status, boundary, reason, evidence=()):
        components.append(Component(id=id_, applicability=applicability, status=status,
            scope=boundary, reason=reason, evidence=list(evidence)))
    heating_emission_review=None
    if getattr(configuration,'heating_emission',None) is not None:
        from . import penb_emission_main_acceptance
        heating_emission_review=penb_emission_main_acceptance.evaluate(
            configuration,compiled,system_cases=system_cases)
        monthly=configuration.heating_emission.method=='CSN-EN15316-2:2018-project-monthly-heating-v1'
        verified=(heating_emission_review.get('selected_emission_component_verified',False)
            if monthly else heating_emission_review['selected_hourly_emission_component_verified'])
        add('heating_emission','present',
            'verified_component_for_declared_scope' if verified else 'method_evidence_missing',
            heating_emission_review['scope'] if monthly else penb_emission_main_acceptance.SCOPE,
            ('Měsíční sdílení EN15316-2, lineární přenos energie a oddělené české reference prošly nezávislou kontrolou.'
                if monthly else 'Dva zdrojově svázané M2 přepočty, samostatný vstup sdílení a české reference prošly nezávislou výsledkovou kontrolou.')
            if verified else ('Měsíční sdílení vyžaduje aktuální nezávislou výsledkovou přejímku: '
                if monthly else 'Hodinové sdílení vyžaduje aktuální nezávislou výsledkovou přejímku: ')+
                '; '.join(heating_emission_review.get('reasons',[]) or ['výsledky obou M2 přepočtů a soustav zatím nejsou k dispozici']))
    heating_factor_review=None
    if getattr(configuration,'heating_emission_factor',None) is not None:
        from . import penb_emission_czech
        heating_factor_review=penb_emission_czech.evaluate(configuration,compiled,system_cases=system_cases)
        factor_verified=heating_factor_review.get('source_bound_hourly_factor_verified',False)
        add('heating_emission_factor','present',
            'verified_component_for_declared_scope' if factor_verified else 'method_evidence_missing',
            heating_factor_review['scope'],
            'Zdrojově doložená česká účinnost sdílení byla ověřena nad původními hodinovými potřebami a oddělenými referencemi.'
            if factor_verified else 'Česká tabulková účinnost sdílení vyžaduje nezávislou kontrolu aktuálních výsledků: '+
                '; '.join(heating_factor_review.get('reasons',[]) or ['výsledky soustav dosud chybí']))
    for id_, presence in [('ground', scope.ground), ('interzone', scope.interzone),
                          ('cooling', scope.cooling), ('mechanical_ventilation', scope.mechanical_ventilation),
                          ('humidity', scope.humidity), ('lighting', scope.lighting), ('solar', scope.solar),
                          ('pv', scope.pv), ('storage', scope.storage)]:
        add(id_, presence, 'not_applicable' if presence == 'absent' else
            'input_context_missing' if presence == 'unknown' else 'method_evidence_missing',
            'actual_selected_branch', 'Větev není použita.' if presence == 'absent' else
            'Použitelnost není doložena úplným fyzickým nebo službovým kontextem.' if presence == 'unknown' else
            'Ověření se musí vztahovat k této konkrétní použité větvi.')
    cooling_review=None
    cooling_results_verified=False
    if scope.cooling=='present':
        from . import penb_cooling_source
        cooling_review=penb_cooling_source.evaluate(configuration,compiled,
            system_cases=system_cases,source_document=source_document)
        cooling_results_verified=bool(cooling_review.get('normative_cooling_method_accepted') is True
            and cooling_review.get('results_checked') is True
            and cooling_review.get('current_case_binding_verified') is True
            and cooling_review.get('phase')=='results'
            and cooling_review.get('accepted_scope_sha256'))
        item=next(c for c in components if c.id=='cooling')
        item.status=cooling_review['status'];item.scope=cooling_review['scope']
        item.reason=cooling_review['reason']
        if item.status=='verified_component_for_declared_scope' and not cooling_results_verified:
            item.status='input_context_missing'
            item.reason='Chybí aktuální vazba chladicích výsledků na skutečný model a všechny použité referenční případy.'
        item.evidence=['ČSN73 0331-1:2020 A.2/A25/A26; current public-source and role binding',
            'penb_cooling_source: '+(cooling_review.get('accepted_scope_sha256') or cooling_review['observation_sha256'])]
    pv_review=None
    pv_results_verified=False
    if scope.pv=='present':
        from . import penb_pv_accounting
        if thermal_preheater:
            pv_review=penb_thermal_store_acceptance.evaluate(configuration,compiled,system_cases=system_cases)
        elif configuration.pv.battery_subsystem is not None:
            pv_review=penb_battery_project.evaluate(configuration,compiled,
                system_cases=system_cases,view=battery_view)
        elif configuration.pv.grid_export_evidence is not None:
            from . import penb_pv_export_project
            pv_review=penb_pv_export_project.evaluate(configuration,compiled,system_cases=system_cases)
        else:pv_review=penb_pv_accounting.evaluate(configuration,compiled,system_cases=system_cases)
        item=next(c for c in components if c.id=='pv')
        item.status=pv_review['status'];item.scope=pv_review['scope']
        pv_results_verified=bool(item.status=='verified_component_for_declared_scope' and
            pv_review.get('phase')=='results' and pv_review.get('results_checked') is True and
            pv_review.get('accepted_scope_sha256') and (scope.storage=='absent' or configuration.pv.battery_subsystem is not None or thermal_preheater))
        if item.status=='verified_component_for_declared_scope' and not pv_results_verified:
            item.status='input_context_missing'
            item.reason='Zdroje a účetní operátor FVE jsou ověřené; k přijetí použitého případu ještě chybí aktuální výsledkové řady skutečné a všech potřebných referenčních rolí.'
        else:
            item.reason=(('Současný homogenní předehřívač má samostatný normový přepočet, reziduální zdroj TV, skutečnou AC bilanci a znaménkový tepelný port; návrat do tepelného modelu se kontroluje odděleně.' if thermal_preheater else
                'Výroba, samostatné fyzické porty cyklické baterie a přidělení společných ztrát deklarovaným službám byly znovu přepočteny; alokovaný vstup není současná výroba FVE a benefit exportu se neuplatňuje.' if configuration.pv.battery_subsystem is not None else
                'Hodinová výroba a vlastní spotřeba FVE byly znovu přepočteny spolu se skutečným přetokem do veřejné sítě; samostatný zápočet2,1 se nepřiděluje vnitřní nehodnocené spotřebě.' if configuration.pv.grid_export_evidence is not None else
                'Hodinová výroba metody6, rovina FVE, profilové odběry mimo PENB a transformační vazba hrubých elektrických služeb na síť a FVE byly znovu přepočteny; přetok je vykázán bez uplatnění benefitu podle zvoleného doloženého postupu.')
                if pv_results_verified else 'Použitá výroba a účtování FVE nemají úplnou aktuální přejímku: '+
                '; '.join(r['detail'] for r in pv_review.get('reasons',[])))
        item.evidence=['EN15316-4-3:2019 method6; ISO52000 hourly allocation; selected Czech §5 accounting policy',
            'penb_pv_accounting: '+(pv_review.get('accepted_scope_sha256') or pv_review.get('operator_scope_sha256') or 'context_missing')]
        if configuration.pv.grid_export_evidence is not None and pv_review.get('phase')=='results':
            mapped=pv_review.get('net_annual_service_allocation_available') is True
            add('primary_export_service_allocation','present',
                'verified_component_for_declared_scope' if mapped else 'method_evidence_missing',
                'annual_net_primary_ISO52000_AnnexE_E13_E14',
                'Čistá roční primární energie je rozdělena poměremEwe/EweA při zachování hrubé knihy.' if mapped else
                'Souhrnný zápočet přetoku je oddělený od rozdělení po službách; nulová hrubá základna s nenulovým exportem vyžaduje vlastní doloženou volbu místo dělení nulou.')
    if scope.storage=='present':
        item=next(c for c in components if c.id=='storage')
        if thermal_preheater:
            item.status=pv_review['status'] if pv_results_verified else 'method_evidence_missing'
            item.scope='current_homogeneous_DHW_preheater_with_separate_battery_book'
            item.reason='Normové porty, fyzická elektřina a reziduální TV mají současný přepočet; teplo z místnosti není výroba FVE.' if pv_results_verified else '; '.join(r['detail'] for r in pv_review.get('reasons',[]))
            room_ok=pv_results_verified and pv_review.get('room_feedback_verified') is True
            add('thermal_preheater_room_coupling','present','verified_component_for_declared_scope' if room_ok else 'input_context_missing',
                'current_signed_room_port_in_converged_thermal_input',
                'Znaménkový port odpovídá současně aplikovanému toku do vlastní zóny.' if room_ok else
                'Samotná bilance zásobníku nepotvrzuje aplikaci jeho znaménkového toku v uzavřené tepelné iteraci.')
        elif configuration.pv.battery_subsystem is not None:
            item.status=pv_review['status'] if pv_results_verified else 'method_evidence_missing'
            item.scope='declared_PV_only_cyclic_battery_ports_and_annual_common_input_book'
            item.reason=('Zdrojově deklarovaný bateriový subsystém má ověřené porty, uzavřenou zásobu a jediné přidělení vstupů a ztrát účelům; nejde o tvrzení předepsané SOC rovnice ČSN.' if pv_results_verified else
                'Bateriový subsystém potřebuje vlastní aktuální přejímku: '+'; '.join(r['detail'] for r in pv_review.get('reasons',[])))
        else:item.reason='Je použitá elektrická baterie nebo přebytkový ohřev; vybraná přejímka samotné FVE jejich řízení, ztráty a alokaci nepokrývá.'
    solar_review = None
    if scope.solar == 'present' and configuration.solar_evidence is not None:
        from . import penb_solar_acceptance
        solar_review = penb_solar_acceptance.evaluate(configuration, compiled,
            system_cases=system_cases)
        solar_item = next(c for c in components if c.id == 'solar')
        solar_item.status = solar_review['status']
        solar_item.scope = solar_review['scope']
        solar_item.reason = ('Výslovné klima, podíl skla, optika a souhrnné pevné stínění mají samostatně přepočtené skutečné i použité referenční hodinové toky; geometrické překážky se se souhrnným činitelem nezdvojují.'
            if solar_item.status == 'verified_component_for_declared_scope' else
            'Solární řetězec není pokryt vymezenou přejímkou: ' +
            '; '.join(r['detail'] for r in solar_review['reasons']))
        solar_item.evidence = ['ČSN EN ISO52010-1:2022 selected §6.4; ISO52016-1 solar insertion/manual blinds; 264/2020 Annex5 C.5',
            'penb_solar_acceptance: ' + (solar_review.get('accepted_scope_sha256') or 'context_missing')]
        add('reference_shading', 'present', solar_item.status, solar_item.scope,
            solar_item.reason, solar_item.evidence)
        if solar_review.get('legal_operator_choice_fully_verified') is False:
            # Arithmetic witnesses do not resolve a contradictory factor
            # definition or establish the national legal method selection.
            add('solar_obstacle_operator_definition', 'present',
                'method_evidence_missing', 'C5_F1_Eq69_source_choice',
                'Číselný přenos zvoleného operátoru je ověřen, ale návaznost souhrnného Fsh podle C.5 a přílohy F na koeficient rovnice 69 není nezávisle uzavřena; matematický PASS sám tuto normovou volbu nenahrazuje.',
                ['ČSN EN ISO52016-1 §6.5.13.2 Eq69; F.3.1.1 EqF.1; 264/2020 Annex5 C.5',
                 'artifacts/penb-solar-2026-10-27/source001/F1-Eq69-interface-primary-review.json'])
    ground_review=None
    floor_interpretation=None
    if scope.ground=='present':
        from . import penb_ground_acceptance
        ground_review=penb_ground_acceptance.evaluate(configuration,compiled)
        item=next(c for c in components if c.id=='ground')
        item.status=ground_review['status'];item.scope=ground_review.get('method','selected_ground')
        item.reason=('Výslovná fyzická alternativa podlahy a zasypaných stěn zachovává společné H, měsíční C.4 a kapacity bez druhé zemní cesty; nejde o univerzální výchozí metodu.'
            if item.status=='verified_component_for_declared_scope' else '; '.join(ground_review['reasons']))
        item.evidence=ground_review.get('evidence',[])
        envelope_review=penb_ground_acceptance.envelope_observation(configuration,compiled)
        add('uem','present',envelope_review['status'],'explicit_heated_basement_design_envelope',
            'Samostatný skalární přepočet skutečné a obou použitých referenčních obálek zahrnuje zemní H jednou, přirážku vazeb a minimální referenční tok podlahy; fyzická U a ekvivalentní U jsou oddělená.'
            if envelope_review['status']=='verified_component_for_declared_scope' else '; '.join(envelope_review['reasons']),
            ['Vyhl264/2020 amended222/2024 Annex1(4–6); penb_ground_acceptance.envelope_observation'])
        floor_interpretation=envelope_review.get('reference_floor_minimum_interpretation')
        current_scalar=(envelope_review['status']=='verified_component_for_declared_scope'
            and isinstance(floor_interpretation,dict)
            and floor_interpretation.get('scalar_requirement_verified') is True
            and floor_interpretation.get('blocking') is False)
        minimum_active=floor_interpretation.get('active') if current_scalar else None
        status=('not_applicable' if minimum_active is False else
            REFERENCE_FLOOR_MINIMUM_NOTICE if minimum_active is True else 'input_context_missing')
        reason=(floor_interpretation.get('disclosure') if current_scalar else None) or 'Aktivaci referenčního návrhového minima podlahy nelze ověřit z aktuálních doložených skalárních vstupů.'
        candidate=dict(id=REFERENCE_FLOOR_MINIMUM_ID,status=status,
            applicability='absent' if minimum_active is False else 'present' if minimum_active is True else 'unknown',
            scope=REFERENCE_FLOOR_MINIMUM_SCOPE,reason=reason)
        if minimum_active is True and not reference_floor_minimum_notice_is_disclosed(candidate,floor_interpretation):
            candidate.update(status='input_context_missing',applicability='unknown',
                reason='Zveřejnění výkladu minima podlahy nemá úplný aktuální skalární kontext.')
        add(candidate['id'],candidate['applicability'],candidate['status'],candidate['scope'],candidate['reason'],
            ['Vyhl264/2020 amended222/2024 Annex1(4–6); §3(3),(6); §4(3): steady scalar requirement and disclosed energy-side interpretation'])
    lighting_review = None
    if scope.lighting == 'present' and any(z.lighting_hourly is not None for z in configuration.zones.values()):
        try:
            from . import penb_assessment_calc, penb_reference_calculation, penb_lighting_acceptance
            plan = penb_assessment_calc.reference_plan(compiled, configuration)
            references = penb_reference_calculation.build_references(compiled, configuration,
                requirement_regime=plan['requirement_regime'],
                requirement_applicable=plan['requirement_applicable'],
                selection_policy=configuration.reference_selection_policy,
                boundary_contexts=configuration.reference_boundary_contexts)
            lighting_review = penb_lighting_acceptance.evaluate(configuration, compiled,
                {k:v for k,v in references.items() if v is not None})
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            lighting_review = dict(status='input_context_missing',
                reasons=['Aktuální referenční světelný kontext nelze sestavit: '+str(error)])
        item=next(c for c in components if c.id=='lighting')
        item.status=lighting_review['status']
        item.scope=lighting_review.get('scope','MPO8760_A58_A59_FO_no_daylight_D0_no_standby')
        item.reason=(('Zdrojově doložené hodinové FDS/FDC, příkon, obsazenost, kalendář a přenos skutečných i použitých referenčních zisků byly nezávisle přepočteny.'
            if lighting_review.get('supplied_hourly_daylight_accounting_verified') else
            'Doložená větev bez využití denního světla má F_D=1; příkon, obsazenost, kalendář a přenos skutečných i použitých referenčních zisků byly nezávisle přepočteny.')
            if item.status=='verified_component_for_declared_scope' else
            'Použitá světelná větev není pokryta úplnou omezenou přejímkou: '+
            '; '.join(lighting_review.get('reasons',[])+lighting_review.get('normative_reasons',[])))
        item.evidence=['ČSN73 0331-1:2020 A.56/A.58/A.59; vyhláška264/2020 Annex1(2)/Table1',
            'penb_lighting_acceptance: '+lighting_review.get('accepted_scope_sha256','context_missing')]
    actual_ventilation_review = None
    if scope.actual_passive_heat_recovery == 'present':
        from . import penb_actual_ventilation_acceptance
        actual_ventilation_review = penb_actual_ventilation_acceptance.evaluate(
            service_configuration, service_compiled, system_cases=service_cases)
        mechanical = next(c for c in components if c.id == 'mechanical_ventilation')
        mechanical.status = actual_ventilation_review['status']
        mechanical.scope = actual_ventilation_review['scope']
        mechanical.reason = ('Skutečný návrhový proud, účinnost v pracovním bodě a dva ventilátory mají čerstvě ověřený zdrojový operátor; infiltrace zůstává samostatná.'
            if mechanical.status == 'verified_component_for_declared_scope' else
            'Skutečná VZT není pokryta vymezenou přejímkou: ' + '; '.join(r['detail'] for r in actual_ventilation_review['reasons']))
        mechanical.evidence = ['ČSN EN16798-5-1:2020 selected30a/39a/70/72/77; ISO52016 Eq61',
            'penb_actual_ventilation_acceptance: ' + (actual_ventilation_review.get('accepted_scope_sha256') or 'context_missing')]
        add('actual_ventilation_port', 'present', mechanical.status, mechanical.scope,
            ('Aktuální vzduchový člen byl nezávisle přepočten, jeho vložení do tepelné matice je svázané s ověřenou revizí řešiče.' +
             (' Všech 8760 výsledných hodin, měsíční tepelné toky a elektřina ventilátorů byly znovu ověřeny.'
              if actual_ventilation_review.get('room_boundary_results_checked') else ' Roční výsledky zatím nejsou předmětem vstupního náhledu.'))
            if mechanical.status == 'verified_component_for_declared_scope' else mechanical.reason,
            mechanical.evidence)
    physical_thermal_base = bool(scope.physical_input_known and
        (scope.single_zone_outdoor or ground_review is not None and ground_review['status']=='verified_component_for_declared_scope'))
    ventilation_composition = bool(physical_thermal_base and actual_ventilation_review is not None and
        actual_ventilation_review['status']=='verified_component_for_declared_scope' and
        actual_ventilation_review.get('current_hour_matrix_addition_verified') is True and
        actual_ventilation_review.get('actual_fans_verified') is True and
        scope.zone_count==1 and scope.interzone=='absent' and scope.internal_mass=='absent' and
        scope.directed_airflow=='absent' and scope.pressure_infiltration=='absent' and
        scope.cooling=='absent' and scope.actual_supply_air=='absent')
    simple = ((scope.single_zone_outdoor or ground_review is not None and ground_review['status']=='verified_component_for_declared_scope') and scope.cooling == 'absent' and
              scope.mechanical_ventilation == 'absent' and scope.actual_supply_air == 'absent' and
              scope.actual_passive_heat_recovery == 'absent' and
              all(z.ventilation_heat_recovery is None and
                  (z.reference_ventilation_recovery is None or z.reference_ventilation_recovery.sensible_efficiency == 0)
                  for z in compiled['actual'].zones)) if scope.physical_input_known else False
    add('thermal', 'present' if scope.physical_input_known else 'unknown',
        'verified_component_for_declared_scope' if simple or ventilation_composition else 'method_evidence_missing',
        'single_zone_accepted_physical_base_with_verified_actual_ventilation_port' if ventilation_composition else
        ('single_zone_explicit_physical_ground_alternative' if ground_review is not None else 'single_zone_outdoor_sensible_equations') if simple else 'selected_thermal_boundaries',
        'Ověřený jednozónový fyzický základ je složen s doloženým aktuálním vzduchovým členem skutečné VZT; nejde o nové nezávislé odvození všech hodinových povrchových uzlů ani celé AHU.' if ventilation_composition else
        'Doložený rozsah citelných venkovních jednozónových rovnic; neověřuje původ všech operandů, referenci ani soustavy.' if simple else
        'Použitá tepelná hranice vyžaduje vlastní vymezené ověření.',
        ['ISO52016 §6.5, §7.2; current six-case reporting and independent-equation evidence',
         'tests/test_penb_iso_current_suite.py', 'tests/test_epb_building.py'])
    selected = scope.physical_input_known and _reference_values(configuration, compiled)
    add('reference_u', 'present', 'verified_component_for_declared_scope' if selected else 'method_evidence_missing',
        'compiled_source_checked_construction_rows',
        'Všechny skutečně použité referenční prvky mají znovu ověřený výběr podle geometrie.' if selected else
        'Použité referenční prvky dosud nemají úplný ověřitelný výběr.',
        ['penb_reference_values: reviewed ČSN730540-2:2025 rows', 'tests/test_penb_reference_calculation.py'])
    # A new multi-zone receipt observes current typed inputs; no client flag
    # or previously saved acceptance object can certify an operator here.
    from . import penb_multizone_reporting
    multizone_review = penb_multizone_reporting.observe(
        configuration, compiled, source_document=source_document)
    if multizone_review is not None:
        operator_ok = penb_multizone_reporting.operator_verified(multizone_review)
        add('multizone_operator', 'present',
            'verified_component_for_declared_scope' if operator_ok else 'method_evidence_missing',
            multizone_review['scope'],
            'Aktuální skutečnost i použité reference mají nezávisle ověřený nepropojený operátor, adiabatické řezy, hodinové osy a vazby příček; nejde o přijetí celého tepelného výpočtu.'
            if operator_ok else 'Zvolený vícezónový operátor nemá úplnou přejímku: ' +
                '; '.join(multizone_review.get('reasons', []) + multizone_review.get('reference_reasons', [])),
            ['ISO52016 §6.4.7/B.7; §6.5.6.3.6–7; current typed actual/classification/requirement cases'])
        selected_default = operator_ok and multizone_review.get('selected_czech_default_route_verified') is True
        add('multizone_method_selection', 'present',
            'verified_component_for_declared_scope' if selected_default else 'method_evidence_missing',
            'explicit_selected_Czech_uncoupled_default_route',
            'Výslovně zvolená nepropojená metoda odpovídá české výchozí větvi B.7; tento důkaz sám nepotvrzuje věcné vymezení konkrétních zón ani jinou národní alternativu.'
            if selected_default else 'Zvolený vícezónový postup nemá ověřenou vazbu na českou výchozí větev B.7.',
            ['ČSN EN ISO52016-1 national foreword p3; B.7; §6.5.11 Eq63/note2; 264/2020 Annex5 B and Annex1 C_R'])
        zoning = multizone_review.get('zone_delineation', {})
        zoning_ok = multizone_review.get('selected_zone_delineation_criteria_verified') is True
        add('multizone_delineation', 'present',
            'verified_component_for_declared_scope' if zoning_ok else 'input_context_missing',
            'source_bound_homogeneous_rooms_and_declared_technical_solution',
            'Aktuální místnosti, jejich vlastníci, profily užívání a deklarované technické řešení odpovídají doloženým zdrojovým údajům; vymezená kontrola schodiště používá skutečnou geometrii.'
            if zoning_ok else 'Doložte konkrétní vstupy zónování: ' +
                '; '.join(row['message'] for row in zoning.get('requests', [])),
            ['ČSN73 0331-1:2020 D.1/D.2/D.2.1 p82–83; 264/2020 Annex5 B',
             'penb_zone_delineation: ' + zoning.get('observation_sha256', 'current_source_context_missing')])
    used = {e['construction'] for e in compiled.get('envelope', [])
            if e.get('construction_kind', e.get('construction')) not in ['window', 'door'] and e.get('construction')}
    capacity_values = [configuration.constructions[k] for k in used if k in configuration.constructions]
    references = list(configuration.reference_capacity_inputs.values())
    physical_alternative = any(c.capacity_input is not None and c.capacity_input.method == 'physical_layers_alternative' for c in capacity_values)
    physical_alternative |= any(c.method == 'physical_layers_alternative' for c in references)
    # The independently checked standard capacity vector does not depend on
    # ventilation or temperature control. Ground/shared/internal operators
    # retain their separate scope and must not inherit this exterior mapping.
    ordinary_capacity_mapping = bool(scope.physical_input_known and (scope.ground == 'absent' or ground_review is not None and ground_review['status']=='verified_component_for_declared_scope') and
        scope.interzone == 'absent' and scope.internal_mass == 'absent' and
        any(z.surfaces for z in compiled['actual'].zones) and
        all(s.boundary in (['outdoors','ground'] if ground_review is not None and ground_review['status']=='verified_component_for_declared_scope' else ['outdoors']) for z in compiled['actual'].zones for s in z.surfaces))
    mapped = bool(ordinary_capacity_mapping and used and len(capacity_values) == len(used) and
        (not configuration.reference_capacity_inputs or set(configuration.reference_capacity_inputs) == used) and not physical_alternative and
        all(c.mass_class in ['I', 'E', 'IE', 'D'] for c in [*capacity_values, *references]))
    multizone_capacity_mapped = bool(
        penb_multizone_reporting.physical_capacity_verified(multizone_review) and
        used and len(capacity_values) == len(used) and not physical_alternative and
        (not configuration.reference_capacity_inputs or set(configuration.reference_capacity_inputs) == used) and
        all(c.mass_class in ['I','E','IE','D'] for c in [*capacity_values,*references]))
    mapped = mapped or multizone_capacity_mapped
    add('capacity', 'present', 'verified_component_for_declared_scope' if mapped else 'method_evidence_missing',
        'multizone_physical_partition_node_inventory' if multizone_capacity_mapped else 'declared_standard_node_capacity_mapping_no_intrazonal_mass',
        'Fyzický inventář a uzlové kapacity skutečnosti i referencí zachovávají jednu příčku; přijetí vnitřního referenčního agregátu podléhá samostatné zdrojové vazbě každé zóny.' if multizone_capacity_mapped else
        'Zadané fyzické parametry se mapují na standardní uzly; původ vstupů se ověřuje samostatně a vnitřní agregát reference není škálováním obálky ani univerzální volbou I.' if mapped else
        'Použitá kapacitní metoda, zemní či sdílená hranice nebo rozdělení oddělené vnitřní hmoty není pokryto tímto standardním mapováním.',
        ['ISO52016 §6.5.7.2/B.13–14 and §6.5.11; decree Annex1(2), C_R',
         'tests/test_penb_capacity_coupling.py', 'tests/test_penb_average_auxiliary.py'])
    # Internal server evaluator records only: no configuration/API approval
    # parameter or cached compiled 'accepted' boolean is consumed here.
    capacity_review = reference_capacity_acceptance or {}
    if multizone_review is not None:
        # Keep the public legacy envelope and the new detailed observations
        # distinct. A physical inventory PASS never clears an effective-mass
        # overlap or a missing source-area witness.
        capacity_review = {purpose:dict(status=row['status'], scope=row['scope'],
            reference_internal_aggregate_component_verified=row['reference_internal_aggregate_component_verified'],
            accepted_scope_sha256=row['observation_sha256'])
            for purpose,row in multizone_review.get('reference_capacity_contexts', {}).items()
            if all(key in row for key in ('status','scope','observation_sha256'))}
        # A legacy receipt cannot fill a missing current source witness or
        # an inapplicable purpose of this multi-zone case.
        for purpose,row in multizone_review.get('references', {}).items():
            if row.get('applicable', True) and purpose not in capacity_review:
                capacity_review[purpose]=dict(status='input_context_missing',
                    scope='multizone_current_source_area_and_reference_aggregate',
                    reference_internal_aggregate_component_verified=False,
                    accepted_scope_sha256='current_source_document_not_supplied')
    for purpose in ('classification', 'requirement'):
        item = capacity_review.get(purpose)
        if item is None:
            if purpose == 'classification':
                add('reference_internal_aggregate_' + purpose, 'present', 'input_context_missing',
                    'eq63_CR165_inherited_outdoor_no_internal_mass',
                    'Chybí aktuální serverová vazba vnitřní užitné plochy a konkrétního referenčního agregátu.')
            continue
        add('reference_internal_aggregate_' + purpose, 'present', item['status'], item['scope'],
            'Doložený Eq63 agregát C_R165 používá tutéž zdrojově svázanou vnitřní plochu; fyzická obálka zůstává nezměněna. Nejde o přijetí celé reference.'
            if item['reference_internal_aggregate_component_verified'] else
            'Mapování Eq63 a původ konkrétní vnitřní plochy jsou oddělené; úplná vazba pro tento použitý agregát dosud není doložena.',
            ['penb_capacity_acceptance: ' + item['accepted_scope_sha256']])
    known_zones = set(configuration.zones) == {z.id for z in compiled['actual'].zones} if scope.physical_input_known else False
    nonres_mechanical = any(not z.residential and z.mechanical_ventilation
        for z in configuration.zones.values()) if known_zones else None
    from . import penb_reference_ventilation
    coefficient_review = penb_reference_ventilation.coefficient_source_review(configuration, compiled)
    ventilation_review = None
    if coefficient_review is not None and scope.mechanical_ventilation == 'present':
        try:
            from . import penb_assessment_calc, penb_reference_calculation, penb_reference_ventilation_acceptance
            ventilation_plan = penb_assessment_calc.reference_plan(compiled, configuration)
            ventilation_references = penb_reference_calculation.build_references(compiled, configuration,
                requirement_regime=ventilation_plan['requirement_regime'] or 'nzeb_2022',
                requirement_applicable=ventilation_plan['requirement_applicable'],
                selection_policy=configuration.reference_selection_policy,
                boundary_contexts=configuration.reference_boundary_contexts)
            ventilation_review = penb_reference_ventilation_acceptance.evaluate(
                service_configuration, service_compiled, ventilation_references, system_cases=service_cases)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            ventilation_review = dict(status='input_context_missing',
                scope='mechanical_only_annual_H_current_reference_operator_and_source_declared_fan_design',
                reference_operator_verified=False, reference_fans_verified=False, fan_results_checked=False,
                reasons=[dict(code='reference_context_build', detail=str(error))], can_issue=False)
    if coefficient_review is not None:
        add('reference_H_coefficient', 'present', coefficient_review['status'], coefficient_review['scope'],
            'Právní roční H koeficient a mapování Eq38/61 mají zdrojově svázaný výběr účelu a typologie zón; nejde o přijetí přirozené reference, chlazení ani produktové M5-6.'
            if coefficient_review['current_H_coefficient_source_reviewed'] else
            'Zdrojové údaje účelu a typologie nesouhlasí s aktuálním fyzickým a službovým kontextem.',
            [penb_reference_ventilation.LAW_URL, penb_reference_ventilation.ISO_URL + '; ' + penb_reference_ventilation.ISO_LOCATOR])
    add('reference_ventilation', 'present' if nonres_mechanical else 'absent' if known_zones else 'unknown',
        'method_evidence_missing' if nonres_mechanical else 'not_applicable' if known_zones else 'input_context_missing',
        'nonzero_annual_H_reference_recovery',
        ('Vybraný roční H koeficient má samostatný přezkum aktuální bilanční rovnice. Hodinová metoda společného vytápění a chlazení má vlastní rozsah přejímky.'
            if coefficient_review is not None else
            'Roční referenční účinnost 30 % platí pro neobytné nucené větrání. Doložte použitý roční H operátor nebo metodu hodinového přívodu.') if nonres_mechanical else
        'Přirozený přívod používá venkovní teplotu. U obytného nuceného větrání stanoví tabulka 1 roční účinnost ZZT pro vytápění 0 %.' if known_zones else
        'Pro referenční větrání není doložené přiřazení skutečných zón a jejich užívání.',
        ['decree Annex1 Table1 eta_H,hr,R; ISO52016 §6.5.10; M5-6 upstream boundary'])
    if ventilation_review is not None:
        item = next(c for c in components if c.id == 'reference_ventilation')
        item.applicability = 'present'
        item.status = ventilation_review['status']
        item.scope = ventilation_review['scope']
        accepted = item.status == 'verified_component_for_declared_scope'
        detail = '; '.join(r['detail'] for r in ventilation_review.get('reasons', []))
        item.reason = ('Mechanická roční H reference používá zdrojově svázaný aktuální koeficient 0/30 %, beze změny průtoku a bez rekuperace infiltrace; oba použité účely byly znovu sestaveny a ověřeny.'
            if accepted else 'Omezená mechanická roční H reference nemá úplnou aktuální přejímku: ' + detail)
        if accepted and item.scope == penb_reference_ventilation_acceptance.RESIDENTIAL_HC_SCOPE:
            item.reason = ('Obytná reference používá přímý venkovní přívod s 0 % ZZT i v hodinách chlazení. '
                'Výsledková kontrola samostatně ověřuje tepelný tok větráním a nulovou dodanou energii na chlazení.')
        digest = ventilation_review.get('accepted_scope_sha256') or 'context_missing'
        item.evidence.append('penb_reference_ventilation_acceptance: ' + digest)
        add('reference_ventilation_fans', 'present', item.status, item.scope,
            ('Jmenovitý průtok a počet ventilátorů mají vlastní zdroj; SFP používá poměr hodinového a jmenovitého průtoku.' +
             (' Všech 8760 výsledných hodin a roční účtování elektřiny byly nezávisle přepočteny.'
              if ventilation_review.get('fan_results_checked') else ' Zatím je ověřen vstup a operátor, nikoli roční výsledek.'))
            if accepted else 'Referenční ventilátory nemají úplnou vazbu zdroje, operátoru a výsledků: ' + detail,
            ['264/2020 Annex1(8)/(9) equations9/10; 1500 Ws/m³ per fan',
             'penb_reference_ventilation_acceptance: ' + digest])
    add('supply_air', scope.supply_air, 'not_applicable' if scope.supply_air == 'absent' else
        'input_context_missing' if scope.supply_air == 'unknown' else 'method_evidence_missing',
        'prescribed_ventilation_supply_temperature',
        'Předepsaný profil přívodní teploty skutečné nebo referenční budovy je podmíněná hranice; ověření jeho přenosu nenahrazuje přijetí zdrojové metody.' if scope.supply_air == 'present' else
        'Předepsaná přívodní teplota není použita.' if scope.supply_air == 'absent' else 'Kontext přívodní teploty není známý.')
    add('passive_balanced_heat_recovery', scope.passive_heat_recovery,
        'not_applicable' if scope.passive_heat_recovery == 'absent' else
        'input_context_missing' if scope.passive_heat_recovery == 'unknown' else 'method_evidence_missing',
        'parametric_current_air_passive_balanced_component',
        'Použitá skutečná nebo referenční parametrická pasivní větev má samostatný rozsah a zdrojový kontrakt; komponentní prediktor sám nepřijímá úplnou M5-6 ani převod ročního referenčního parametru.' if scope.passive_heat_recovery == 'present' else
        'Parametrická pasivní větev není použita.' if scope.passive_heat_recovery == 'absent' else 'Kontext parametrické pasivní větve není známý.')
    if actual_ventilation_review is not None and scope.reference_passive_heat_recovery == 'absent':
        passive = next(c for c in components if c.id=='passive_balanced_heat_recovery')
        passive.status = actual_ventilation_review['status']
        passive.scope = actual_ventilation_review['scope']
        passive.reason = ('Skutečný pasivní výměník má ověřený současný tepelný port a samostatný elektrický účet v deklarované suché návrhové oblasti; u EN13141 jde o ekvivalentní zkušební teplotní hranici.'
            if passive.status=='verified_component_for_declared_scope' else
            'Použitý pasivní komponent nemá úplnou přejímku: ' + '; '.join(r['detail'] for r in actual_ventilation_review['reasons']))
        passive.evidence = ['penb_actual_ventilation_acceptance: ' + (actual_ventilation_review.get('accepted_scope_sha256') or 'context_missing')]
    from . import penb_seasonal_gas
    systems_review = penb_seasonal_gas.review(service_configuration, service_cases)
    shared_review = None
    heat_pump_review = None
    if configuration.shared_constant_gas_evidence is not None:
        from . import penb_shared_constant_gas_proof
        proof_cases = ({key:{**(row if isinstance(row,dict) else {}),
                            'services':row.get('services',compiled.get('services')) if thermal_preheater else compiled.get('services')}
            for key,row in service_cases.items()} if service_cases is not None else None)
        shared_review=penb_shared_constant_gas_proof.review(service_configuration,proof_cases,
            configuration.shared_constant_gas_evidence,
            solar_system=service_compiled.get('pipeline_solar_thermal'))
        def shared_row(row):
            return dict(status=row['status'],reason=row.get('reason') or
                ('Samostatná omezená bilance doloženého společného konstantního zdroje H+TV, ztrát a provozních středních pomocných příkonů byla znovu ověřena.'
                 if row['status']=='verified_component_for_declared_scope' else
                 'Další skutečně použité soustavy vyžadují vlastní přejímku.'))
        systems_review={**systems_review, 'actual':shared_row(shared_review['actual']),
            'references':{p:shared_row(r) for p,r in shared_review['references'].items()},
            'combined':shared_row(shared_review['combined']),
            'selected_method':'declared_seasonal_constant_shared_H_TV'}
    if configuration.seasonal_heat_pump_evidence is not None:
        from . import penb_seasonal_heat_pump_acceptance
        hp_configuration = configuration if battery_view is not None else service_configuration
        hp_cases = system_cases if battery_view is not None else service_cases
        proof_cases = ({key:{**(row if isinstance(row,dict) else {}),
                            'services':row.get('services',compiled.get('services')) if thermal_preheater else compiled.get('services')}
            for key,row in hp_cases.items()} if hp_cases is not None else None)
        solar_system = service_compiled.get('pipeline_solar_thermal')
        heat_pump_review=penb_seasonal_heat_pump_acceptance.review(hp_configuration,proof_cases,
            **({'solar_system': solar_system} if solar_system is not None else {}),
            **({'pv_review': pv_review} if pv_results_verified else {}))
        # Reuse only the independently verified H/TV component composition;
        # this does not inherit any actual gas source or its acceptance.
        shared_review=heat_pump_review
        def heat_pump_row(row):
            return dict(status=row['status'],reason=row.get('reason') or
                ('Sezonní TČ, okolní teplo, pomocné energie a samostatná referenční role byly znovu přepočteny.'
                 if row['status']=='verified_component_for_declared_scope' else
                 'Použitá sezónní větev H/TV vyžaduje vlastní aktuální přejímku.'))
        systems_review={**systems_review,'actual':heat_pump_row(heat_pump_review['actual']),
            'references':{p:heat_pump_row(r) for p,r in heat_pump_review['references'].items()},
            'combined':heat_pump_row(heat_pump_review['combined']),
            'selected_method':'source_declared_seasonal_electric_H_TV'}
    # Each receipt above was recomputed from this call's current configuration,
    # physical cases and ledgers. Cover only the previously external fan
    # service; do not reinterpret a H/TV component receipt as a whole system.
    ventilation_services_composition = None
    actual_fan_results = bool(actual_ventilation_review is not None and
        actual_ventilation_review['status']=='verified_component_for_declared_scope' and
        actual_ventilation_review.get('phase')=='results' and
        actual_ventilation_review.get('fan_results_checked') is True and
        actual_ventilation_review.get('room_boundary_results_checked') is True)
    reference_fan_results = bool(ventilation_review is not None and
        ventilation_review['status']=='verified_component_for_declared_scope' and
        ventilation_review.get('phase')=='results' and ventilation_review.get('fan_results_checked') is True)
    if actual_fan_results and reference_fan_results:
        ventilation_services_composition = dict(actual_scope_sha256=actual_ventilation_review['accepted_scope_sha256'],
            reference_scope_sha256=ventilation_review['accepted_scope_sha256'],
            required_reference_purposes=ventilation_review['required_purposes'],
            covers_only='separately verified ventilation service',
            shared_H_TV_math_changed=False,can_issue=False)
        if shared_review is not None:
            remaining = [reason for reason in shared_review['unsupported_used_components']
                if reason!='mechanical ventilation needs separate proof']
            h_tv = shared_review['shared_H_TV_component']['status']=='verified_component_for_declared_scope'
            systems_review = {**systems_review,'combined':dict(
                status='verified_component_for_declared_scope' if h_tv and not remaining else 'method_evidence_missing',
                reason='Všechny použité role H+TV byly nezávisle přepočteny a samostatná skutečná i použitá referenční větrací služba má vlastní čerstvý výsledkový důkaz.'
                    if h_tv and not remaining else ' '.join(remaining) if remaining else
                    'Použitým rolím H+TV dosud chybí vlastní platný komponentní důkaz.')}
            ventilation_services_composition.update(shared_H_TV_component_verified=h_tv,
                remaining_used_components=remaining,combined_verified=h_tv and not remaining)
        else:
            remaining = [use for use in systems_review.get('other_used_branches',[]) if use!='ventilation']
            leaves = [systems_review['actual'],*systems_review['references'].values()]
            verified = all(row['status'] in ('verified_component_for_declared_scope','not_applicable') for row in leaves)
            missing = [row['reason'] for row in leaves if row['status'] not in ('verified_component_for_declared_scope','not_applicable')]
            if remaining:missing.append('Samostatné použité soustavové větve: '+', '.join(remaining))
            systems_review = {**systems_review,'other_used_branches':remaining,'combined':dict(
                status='verified_component_for_declared_scope' if verified and not remaining else 'method_evidence_missing',
                reason='Použité zdrojové komponenty a samostatně přepočtené větrání mají odpovídající důkazy.'
                    if verified and not remaining else ' '.join(missing))}
            ventilation_services_composition.update(remaining_used_components=remaining,
                combined_verified=verified and not remaining)
    photovoltaic_services_composition=None
    if pv_results_verified:
        # The receipt was recomputed above from the current inputs/results.
        # Discharge only the separately verified PV transformation, never
        # another source, ventilation, lighting or electrical-storage method.
        if shared_review is not None:
            remaining=[reason for reason in shared_review['unsupported_used_components']
                if reason!='PV/storage needs separate proof' and not
                    (reason=='mechanical ventilation needs separate proof' and actual_fan_results and reference_fan_results)]
            upstream=shared_review['shared_H_TV_component']['status']=='verified_component_for_declared_scope'
            systems_review={**systems_review,'combined':dict(
                status='verified_component_for_declared_scope' if upstream and not remaining else 'method_evidence_missing',
                reason=('Použité role H+TV mají vlastní čerstvé důkazy a samostatná FVE má výsledkovou přejímku; '+
                    ('použitá cyklická baterie má vlastní aktuální portovou a vstupní přejímku.' if configuration.pv.battery_subsystem is not None else
                     'nepoužitá elektrická akumulace není další podmínkou.'))
                    if upstream and not remaining else ' '.join(remaining) if remaining else
                    'Použitým rolím H+TV dosud chybí vlastní platný komponentní důkaz.')}
        else:
            remaining=[use for use in systems_review.get('other_used_branches',[]) if use!='pv']
            leaves=[systems_review['actual'],*systems_review['references'].values()]
            upstream=all(row['status'] in ('verified_component_for_declared_scope','not_applicable') for row in leaves)
            missing=[row['reason'] for row in leaves if row['status'] not in ('verified_component_for_declared_scope','not_applicable')]
            if remaining:missing.append('Samostatné použité soustavové větve: '+', '.join(remaining))
            systems_review={**systems_review,'other_used_branches':remaining,'combined':dict(
                status='verified_component_for_declared_scope' if upstream and not remaining else 'method_evidence_missing',
                reason='Použité zdrojové komponenty mají vlastní důkazy a samostatné hodinové účtování FVE bylo přepočteno.'
                    if upstream and not remaining else ' '.join(missing))}
        photovoltaic_services_composition=dict(PV_scope_sha256=pv_review['accepted_scope_sha256'],
            required_reference_purposes=pv_review['required_reference_purposes'],
            covers_only=('separately verified PV, homogeneous thermal preheater and residual source input book; room coupling checked separately'
                if thermal_preheater else
                'separately verified PV and declared cyclic battery input-book transformation of independently assessed upstream services'
                if configuration.pv.battery_subsystem is not None else
                'separately verified PV transformation of independently assessed upstream services'),
            electrical_storage_used=configuration.pv.battery_subsystem is not None,upstream_source_components_verified=upstream,
            remaining_used_components=remaining,combined_verified=upstream and not remaining,
            HVAC_math_changed=False,can_issue=False)
    cooling_services_composition=None
    if cooling_results_verified:
        from . import penb_cooling_reporting
        systems_review,cooling_services_composition=penb_cooling_reporting.compose(
            systems_review,shared_review,cooling_review,
            ventilation_verified=actual_fan_results and reference_fan_results,
            photovoltaic_verified=pv_results_verified)
    add('systems_actual_heating', 'present', systems_review['actual']['status'],
        'selected_actual_heating', systems_review['actual']['reason'])
    for purpose, row in systems_review['references'].items():
        add('systems_reference_' + purpose + '_heating',
            'absent' if row['status'] == 'not_applicable' else 'present', row['status'],
            purpose + '_reference_heating', row['reason'])
    add('systems', 'present', systems_review['combined']['status'],
        'all_used_system_components', systems_review['combined']['reason'])
    if getattr(configuration,'combined_stratified_store',None) is not None:
        add('combined_stratified_store','present','method_evidence_missing','shared_heating_dhw_storage',
            'Společný zásobník vyžaduje normovou přejímku podílů pokrytí a účinností obou služeb v oddílu G.')
    if getattr(configuration, 'stratified_dhw_store', None) is not None:
        add('stratified_dhw_store', 'present', 'method_evidence_missing',
            'actual_dhw_storage', 'Vrstvený zásobník vyžaduje normovou přejímku vykazovací konvence, zejména pokrytí odběru jednotlivými zdroji přes společnou zásobu.')
    if configuration.renewable_hub is not None:
        from .penb_renewable_project import validate_output
        try:
            current=(system_cases or {})['actual']['systems']
            checked=validate_output(current)
        except (KeyError,ValueError,TypeError,ArithmeticError):checked=False
        add('renewable_hub_current_book','present',
            'verified_component_for_declared_scope'if checked else'input_context_missing',
            'current_hourly_multi_producer_energy_resources_and_storage',
            'Aktuální hodinové porty a nosičová kniha byly přepočteny; přejímka výrobních metod a celého PENB zůstává samostatná.'if checked else
            'Chybí přepočitatelná současná vícezdrojová kniha OZE.',
            ['ČSN EN ISO 52000-1:2018 + Opr.1:2023, příloha E; ČSN EN 15316-5:2026'])
    return dict(version='penb-applicable-verification-scope-1', physical=scope.model_dump(),
        **(dict(heating_emission_acceptance=heating_emission_review) if heating_emission_review is not None else {}),
        **(dict(heating_emission_factor_acceptance=heating_factor_review) if heating_factor_review is not None else {}),
        **(dict(cooling_acceptance=cooling_review) if cooling_review is not None else {}),
        **(dict(cooling_services_composition=cooling_services_composition)
            if cooling_services_composition is not None else {}),
        **(dict(multizone_acceptance=multizone_review) if multizone_review is not None else {}),
        **(dict(photovoltaic_accounting_acceptance=pv_review) if pv_review is not None else {}),
        **(dict(photovoltaic_services_composition=photovoltaic_services_composition)
            if photovoltaic_services_composition is not None else {}),
        **(dict(solar_acceptance=solar_review) if solar_review is not None else {}),
        **(dict(lighting_acceptance=lighting_review) if lighting_review is not None else {}),
        **(dict(shared_constant_gas_acceptance=shared_review) if shared_review is not None and heat_pump_review is None else {}),
        **(dict(seasonal_heat_pump_acceptance=heat_pump_review) if heat_pump_review is not None else {}),
        **(dict(reference_ventilation_coefficient_review=coefficient_review) if coefficient_review is not None else {}),
        **(dict(reference_ventilation_acceptance=ventilation_review) if ventilation_review is not None else {}),
        **(dict(actual_ventilation_acceptance=actual_ventilation_review,
            actual_ventilation_thermal_composition=dict(
                accepted=ventilation_composition, existing_physical_base_verified=physical_thermal_base,
                physical_base='explicit_ground_component' if ground_review is not None else 'single_zone_outdoor',
                actual_port_scope_sha256=actual_ventilation_review.get('accepted_scope_sha256'),
                full_hourly_surface_state_reconstruction_claimed=False,whole_AHU_accepted=False))
            if actual_ventilation_review is not None else {}),
        **(dict(ventilation_services_composition=ventilation_services_composition)
            if ventilation_services_composition is not None else {}),
        **(dict(reference_floor_minimum_interpretation=floor_interpretation) if floor_interpretation is not None else {}),
        reference_capacity_acceptance=capacity_review,
        systems_acceptance=systems_review,
        components=[c.model_dump() for c in components],
        component_verification_is_whole_calculation_acceptance=False,
        source_uncertainties=[dict(id='original_iso_printed_comparisons', numeric_matching_required=False,
            meaning='Původní zdrojové a tabulkové odchylky zůstávají samostatnou evidencí; nejsou dodatečnou numerickou MUST tolerancí.')],
        calculation_methods_accepted=False, can_issue=False)


def applicable_gaps(gaps, configuration, compiled, *, system_cases=None, reference_capacity_acceptance=None,
                    source_document=None):
    """Narrow stale warnings without promoting a data or vendor receipt."""
    reviewed = report(configuration, compiled, system_cases=system_cases,
        reference_capacity_acceptance=reference_capacity_acceptance, source_document=source_document)
    physical = reviewed['physical']
    if not physical['physical_input_known']:
        return gaps
    components = {c['id']: c for c in reviewed['components']}
    result = []
    for key, reason in gaps:
        # These are inventory/content concerns, not additional physical methods.
        if key in ['norms', 'document']:
            continue
        if key == 'reference_shading' and physical['glazing'] == 'absent':
            continue
        component = components.get(key)
        if (component is not None and reference_floor_minimum_notice_is_disclosed(
                component,reviewed.get('reference_floor_minimum_interpretation'))):
            continue
        if component is not None and component['status'] in ['not_applicable', 'verified_component_for_declared_scope']:
            continue
        if key == 'systems':
            reason = components['systems']['reason']
        elif key == 'lighting':
            reason = (components['lighting']['reason'] if reviewed.get('lighting_acceptance') is not None else
                'Použité hodinové osvětlení vyžaduje doložené parametry, řízení a referenční volby; platný dodaný činitel denního světla nemusí být znovu odvozován geometrickou metodou.'
                if physical['lighting'] == 'present' else 'Není doloženo, zda je osvětlení zahrnutou službou; jeho použitelnost se nesmí odhadnout z chybějícího profilu.')
        elif key == 'solar':
            reason = 'Použitý převod klimatických dat, orientace a případná skutečná/referenční optika vyžadují zdrojově vymezené ověření; nepřítomné překážky nebo nepoužité optické větve nejsou další podmínkou.'
        elif key in ['pv','storage']:
            reason=components[key]['reason']
        elif key == 'capacity':
            reason = components['capacity']['reason']
        elif key == 'reference_u':
            reason = components['reference_u']['reason']
        elif key == 'thermal' and reviewed.get('multizone_acceptance') is not None:
            from . import penb_multizone_reporting
            reason = ('Nepropojený mezizónový operátor, časové osy a fyzický inventář mají samostatný důkaz; přijetí celé použité tepelné a provozní kombinace je samostatné ověření, které tento dílčí audit nenahrazuje.'
                if penb_multizone_reporting.operator_verified(reviewed['multizone_acceptance']) else
                'Vícezónová větev nemá ověřený zvolený operátor a aktuální referenční kontext: ' +
                '; '.join(reviewed['multizone_acceptance'].get('reasons', []) + reviewed['multizone_acceptance'].get('reference_reasons', [])))
        elif key == 'thermal' and physical['interzone'] == 'absent':
            reason = 'Použitá hranice nebo provozní kombinace samostatných zón potřebuje vymezené ověření; fyzické mezizónové kontakty ani mezizónový operátor zde nejsou použity.'
        elif key == 'alternatives' and configuration.alternative_assessments:
            from . import penb_measures
            if all(penb_measures.calculate(a)['status'] == 'technically_infeasible' for a in configuration.alternative_assessments) and {
                    a.system for a in configuration.alternative_assessments} == {'renewables', 'cogeneration', 'district_heat', 'heat_pump'}:
                continue
        result.append((key, reason))
    for key in ['reference_ventilation', 'reference_ventilation_fans', 'actual_ventilation_port', 'supply_air', 'passive_balanced_heat_recovery']:
        item = components.get(key)
        if item is not None and item['status'] not in ['not_applicable', 'verified_component_for_declared_scope']:
            result.append((key, item['reason']))
    for key in ['multizone_operator', 'multizone_method_selection', 'multizone_delineation']:
        item = components.get(key)
        if item is not None and item['status'] not in ['not_applicable', 'verified_component_for_declared_scope']:
            result.append((key, item['reason']))
    for key in ['pv','storage','cooling','thermal_preheater_room_coupling','stratified_dhw_store','combined_stratified_store']:
        item=components.get(key)
        if item is not None and item['status'] not in ['not_applicable','verified_component_for_declared_scope'] and not any(
                existing==key for existing,_ in result):
            result.append((key,item['reason']))
    for item in reviewed['components']:
        if item['id'].startswith('reference_internal_aggregate_') and item['status'] != 'verified_component_for_declared_scope':
            result.append((item['id'], item['reason']))
    if physical['glazing'] == 'present' and configuration.reference_blind_control != 'iso52016_manual' and not any(
            key == 'reference_shading' for key, _ in result):
        result.append(('reference_shading', 'Použité referenční zasklení má starší neřízenou větev stínění; její volba musí být doložena pro aktuální případ.'))
    return result


def document_readiness(section_rows):
    """Content readiness is deliberately weaker than accepted PENB methods."""
    ids = [row.get('id') for row in section_rows]
    complete = len(ids) == len(set(ids)) and set(ids) == set('ABCDEFGHIJK') and all(
        type(row.get('data_available')) is bool and row['data_available'] for row in section_rows if row['id'] != 'K')
    return dict(can_render_complete_working_document=complete,
        calculation_acceptance_status='not_established_for_complete_used_method_chain',
        complete_unsigned_penb_requires_proven_applicable_methods=True,
        data_completeness_is_method_acceptance=False,
        specialist_required_for_working_document=False)


def resolution_details(row, compiled):
    """Legacy inventory instructions must not reintroduce unused methods."""
    from .epb_building import Building
    if row.get('id') == 'multizone_delineation':
        return {**row, 'scope':'building_input',
            'proposed_resolution':'Ze zdrojových podkladů doplnit účel a přiřazení všech místností k zónám a technickému řešení, včetně skutečného inventáře schodišť; agent je uloží jako běžná doložená vstupní fakta.',
            'acceptance_criteria':'Aktuální source_data fakta přesně odpovídají konfiguraci, skutečným buňkám místností, jejich jedinečnému vlastnictví a vymezeným kritériím D.1/D.2.',
            'dependency':'Konkrétní informace o budově; nejde o chybějící implementaci výpočetního operátoru.'}
    if not isinstance(compiled.get('actual'), Building) or row.get('scope') != 'engine':
        return row
    details = {
        'thermal': ('Ověřit právě použité tepelné hranice, řízení a jejich zdrojový přenos; nepožadovat operátory nepřítomných kontaktů.',
                    'Nezávislý kontrolní případ pokryje skutečně vybranou tepelnou větev bez změny původních cílů a mezí.'),
        'systems': ('Ověřit použitou zdrojovou nebo agregovanou metodu, její přípustné parametry a referenci; nezahrnovat nepoužitá zařízení.',
                    'Předepsaná potřeba a nezávislá aritmetika ověří vybranou účinnost či sezonní faktor, distribuci, sdílení a pomocnou energii jednou.'),
        'lighting': ('Ověřit původ dodaných světelných a řídicích parametrů a referenční volby; geometrické odvození DF ověřovat jen při jeho použití.',
                     'Vybraná hodinová metoda souhlasí s nezávislým výpočtem příkonu, obsazenosti a dodaného denního světla bez neaktivních korekcí.'),
        'solar': ('Ověřit časovou osu a význam použitých klimatických složek, skutečné roviny a aktivní optické nebo stínicí korekce.',
                  'Použitá transpozice a optické větve mají zdrojově doložené parametry a nezávislé komponentní kontroly.'),
        'capacity': ('Ověřit právě zvolenou alternativní kapacitní metodu nebo rozdělení zadané vnitřní hmoty bez škálování obálky.',
                     'Fyzický součet a uzlové rozdělení odpovídají zvolené doložené metodě a oddělují předepsaný vnitřní agregát reference.'),
        'multizone_operator': ('Doložit úplnou geometrii pevných příček a jejich zónové i konstrukční vazby; nevynechávat vzduchové cesty nebo nevytápěného souseda.',
                               'Aktuální skutečnost a oba použité referenční účely projdou nezávislým přepočtem řezu, uzlů, ploch a stejné hodinové osy.'),
        'multizone_method_selection': ('Ověřit konkrétní členění podle ČSN730331 a české použití volby B.7; samostatně vyjasnit C_R165 pouze při nenulové oddělené hmotě.',
                                       'Příslušné aktuální české ustanovení a zdrojové údaje budovy potvrdí zónování, zvolenou interakci a případné kapacitní rozdělení bez dvojího započtení.'),
        'reference_ventilation': ('Pro mechanickou H větev doložit účel, typologii a jmenovitý průtok s počtem ventilátorů; jiné větrací režimy vyžadují vlastní metodu.',
                                  'Čerstvě sestavené reference zachovají fyzický průtok a infiltraci a ověří operátor 0/30 % bez záměny za účinnost výrobku.'),
        'reference_ventilation_fans': ('Doložit skutečný jmenovitý průtok a počet ventilátorů pro oba použité účely a vyřešit rozpory vůči údajům zařízení; nepřebírat maximum hodinového profilu.',
                                      'Všech 8760 hodin i roční elektřina souhlasí s nezávislou rovnicí SFP při poměru skutečného a jmenovitého průtoku a se samostatnou bilancí energonositelů.'),
        'supply_air': ('Doložit zdroj, kalendář a rozsah předepsaného profilu přívodní teploty včetně jeho návazné metody.',
                       'Podmíněný přenos profilu zachová fyzický průtok a součinitel, zatímco přijetí upstream metody zůstane oddělené.'),
        'passive_balanced_heat_recovery': ('Ověřit právě použitý parametrický pasivní komponent, jeho omezený provoz a samostatné skutečné či referenční zdroje.',
                                         'Nezávislá bilance ověří prediktor při zachování fyzických průtoků; přípustnost referenčního převodu a širší M5-6 se neposuzuje podle shody ročního výsledku.')}
    if row['id'] not in details:
        return row
    resolution, criteria = details[row['id']]
    return {**row, 'proposed_resolution': resolution, 'acceptance_criteria': criteria,
            'dependency': 'Konkrétní zdrojový kontrakt a nezávislý důkaz skutečně použité větve.'}
