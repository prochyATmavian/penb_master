"""Case-specific unsigned-document readiness, separate from legal issuance.

This evaluator is called on server-created calculations and the current typed
configuration/compiled model. It recomputes applicability; it never consumes
an approval flag from a project, a vendor total, or a saved test report.
"""
import hashlib
import json
import math


VERSION = 'penb-case-completion-1'
BASE_COMPONENTS = {
    'ground', 'interzone', 'cooling', 'mechanical_ventilation', 'humidity',
    'lighting', 'solar', 'thermal', 'reference_u', 'capacity',
    'reference_internal_aggregate_classification', 'reference_ventilation',
    'supply_air', 'passive_balanced_heat_recovery',
    'systems_actual_heating', 'systems_reference_classification_heating',
    'systems',
}


def _delivered_energy_consistent(system):
    from .penb_hourly import MONTH_HOURS

    carriers = system.get('carriers')
    end_uses = system.get('end_uses')
    ledger = system.get('carrier_end_uses_kwh')
    hourly = system.get('hourly')
    total = system.get('annual_delivered_kwh')

    def valid(value):
        return type(value) in (int,float) and math.isfinite(value) and value>=0

    def same(left,right):
        return math.isclose(left,right,rel_tol=1e-10,abs_tol=1e-6)

    if (not valid(total) or not isinstance(carriers,dict) or not carriers
            or not isinstance(end_uses,dict) or not end_uses
            or not isinstance(ledger,dict) or not isinstance(hourly,list)
            or any(not valid(value) for value in (*carriers.values(),*end_uses.values()))):
        return False
    def margins_match(total, carriers, end_uses, ledger):
        if (not valid(total) or not isinstance(carriers,dict) or not isinstance(end_uses,dict)
                or not isinstance(ledger,dict) or ledger.keys()-carriers.keys()
                or any(not valid(value) for value in (*carriers.values(),*end_uses.values()))
                or any(not isinstance(row,dict) or row.keys()-end_uses.keys()
                    or any(not valid(value) for value in row.values()) for row in ledger.values())):
            return False
        return (same(math.fsum(carriers.values()),total) and same(math.fsum(end_uses.values()),total)
            and all(same(value,math.fsum(ledger.get(carrier,{}).values())) for carrier,value in carriers.items())
            and all(same(value,math.fsum(row.get(use,0.) for row in ledger.values()))
                for use,value in end_uses.items()))

    delivered = [row.get('delivered_kwh') if isinstance(row,dict) else None for row in hourly]
    monthly = system.get('monthly')
    if (len(delivered)!=sum(MONTH_HOURS) or not all(valid(value) for value in delivered)
            or not same(math.fsum(delivered),total) or not margins_match(total,carriers,end_uses,ledger)
            or not isinstance(monthly,list) or len(monthly)!=len(MONTH_HOURS)):
        return False
    start = 0
    for month,(count,row) in enumerate(zip(MONTH_HOURS,monthly,strict=True),1):
        end = start+count
        if (not isinstance(row,dict) or row.get('month')!=month
                or not margins_match(row.get('delivered_kwh'),row.get('carriers'),row.get('end_uses'),
                    row.get('carrier_end_uses_kwh'))
                or row['carriers'].keys()-carriers.keys() or row['end_uses'].keys()-end_uses.keys()
                or not same(row['delivered_kwh'],math.fsum(delivered[start:end]))):
            return False
        start = end
    return all(same(ledger.get(carrier,{}).get(use,0.),math.fsum(
        row['carrier_end_uses_kwh'].get(carrier,{}).get(use,0.) for row in monthly))
        for carrier in carriers for use in end_uses)


def _primary_energy_consistent(system):
    from .penb_hourly import MONTH_HOURS

    def finite(value):
        return type(value) in (int,float) and math.isfinite(value)

    def same(a,b):
        return math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-6)

    gross = system.get('annual_primary_before_export_kwh')
    credit = system.get('export_credit_kwh')
    net = system.get('annual_nonrenewable_primary_kwh')
    if not all(finite(value) for value in (gross,credit,net)) or gross<0 or credit<0 or not same(gross-credit,net):
        return False
    for key,total in (('primary_carrier_end_uses_kwh',gross),('net_primary_carrier_end_uses_kwh',net)):
        if key.startswith('net_') and (key not in system or
                (system[key] is None and gross==0 and net!=0)):
            continue
        ledger = system.get(key)
        if not isinstance(ledger,dict) or any(not isinstance(row,dict) for row in ledger.values()):
            return False
        values = [value for row in ledger.values() for value in row.values()]
        if not all(finite(value) for value in values) or not same(math.fsum(values),total):
            return False
    hourly = system.get('hourly',[])
    monthly = system.get('monthly',[])
    if len(hourly)!=sum(MONTH_HOURS) or len(monthly)!=len(MONTH_HOURS):
        return False
    values = [row.get('nonrenewable_primary_kwh') for row in hourly]
    if not all(finite(value) for value in values) or not same(math.fsum(values),net):
        return False
    start = 0
    for count,row in zip(MONTH_HOURS,monthly,strict=True):
        end = start+count
        value = row.get('nonrenewable_primary_kwh')
        if not finite(value) or not same(value,math.fsum(values[start:end])):
            return False
        start = end
    return True


def _classification_matches_ledger(compiled, calculated):
    from .penb_assessment_calc import classification

    try:
        cases = calculated['cases']
        area = compiled['energy_reference_area_m2']
        if (not math.isfinite(area) or area<=0
                or not math.isclose(calculated['energy_reference_area_m2'],area,rel_tol=0.,abs_tol=1e-8)):
            return False
        expected = classification(cases['actual']['systems'],cases['reference']['systems'],area,
            reference_primary=calculated['reference_calculations']['classification']['nonrenewable_primary_reference_kwh'],
            mean_u_actual=calculated['envelope_actual']['mean_u_w_m2k'],
            mean_u_reference=calculated['envelope_reference']['mean_u_w_m2k'])
        reported = calculated['indicators']['actual']
        if set(reported)!=set(expected):
            return False
        for key, value in expected.items():
            candidate = reported[key]
            if candidate.get('energy_class')!=value['energy_class']:
                return False
            for field in ('actual','reference','ratio'):
                wanted, got = value[field], candidate[field]
                if wanted is None:
                    if got is not None:
                        return False
                elif (type(got) not in (int,float) or
                        not math.isclose(got,wanted,rel_tol=1e-10,abs_tol=1e-8)):
                    return False
        return True
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return False


def _requirement_indicators_match(compiled, calculated, applicable):
    reported = calculated.get('requirement_indicators')
    if applicable is False:
        return reported is None
    if applicable is not True or not isinstance(reported,dict):
        return False
    try:
        area = compiled['energy_reference_area_m2']
        if not math.isfinite(area) or area<=0:
            return False
        actual = calculated['cases']['actual']['systems']
        reference = calculated['cases']['reference_requirement']['systems']
        expected = {
            'nonrenewable_primary': (actual['annual_nonrenewable_primary_kwh']/area,
                calculated['reference_calculations']['requirement']['nonrenewable_primary_reference_kwh']/area),
            'delivered': (actual['annual_delivered_kwh']/area,reference['annual_delivered_kwh']/area),
            'mean_u': (calculated['envelope_actual']['mean_u_w_m2k'],
                calculated['envelope_references_by_purpose']['requirement']['mean_u_w_m2k']),
        }
        if reported.keys()!=expected.keys():
            return False
        for key, values in expected.items():
            for side,wanted in zip(('actual','reference'),values,strict=True):
                value = reported[key][side]
                if type(value) not in (int,float) or not math.isclose(value,wanted,rel_tol=1e-10,abs_tol=1e-8):
                    return False
        return True
    except (KeyError,TypeError,ValueError,OverflowError):
        return False


def _reference_primary_matches(configuration, compiled, expected, case, reported):
    from .penb_reference_calculation import primary_for_reference

    try:
        system = case['systems']
        accounting = system['reference_primary_accounting_kwh']
        uses = dict(system['end_uses'])
        auxiliary = system['auxiliary_by_end_use_kwh']
        served=('heating','dhw','cooling') if 'cooling' in auxiliary else ('heating','dhw')
        for use in served:
            uses[use] -= auxiliary[use]
        uses['auxiliary'] = math.fsum(auxiliary[use] for use in served)
        if (uses.keys()!=accounting.keys() or any(not math.isclose(uses[key],accounting[key],
                rel_tol=1e-10,abs_tol=1e-6) for key in uses)):
            return False
        original = {zone.id:zone for zone in compiled['actual'].zones}
        needs = {zone['id']:zone['annual_heating_need_kwh'] for zone in case['thermal']['zones']}
        zones = []
        for zid, zone in original.items():
            if zone.unconditioned or zone.heating_capacity_w<=0 and zone.cooling_capacity_w<=0:
                continue
            metadata = compiled['services']['zones'][zid]
            area = (configuration.document_data.zone_reference_areas_m2[zid]
                if configuration.document_data is not None else metadata['area_m2'])
            zones.append(dict(id=zid,residential=metadata['residential'],reference_area_m2=area,
                reference_heating_need_kwh=needs[zid]))
        fresh = primary_for_reference(expected,zones,accounting)['nonrenewable_primary_reference_kwh']
        return type(reported) in (int,float) and math.isclose(fresh,reported,rel_tol=1e-10,abs_tol=1e-6)
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return False


def _envelope_matches(configuration, compiled, case, reported, reference=None):
    from .penb_assessment_calc import envelope_indicator

    try:
        options = {}
        if reference is not None:
            options = dict(reference_u=reference['limits'],
                reference_bridge_delta_u=reference['audit']['parameters']['thermal_bridge_delta_u_w_m2k'],
                reference_purpose=reference.get('purpose'))
        fresh = envelope_indicator(compiled,case,configuration=configuration,**options)
        def same_number(value, expected):
            return type(value) in (int,float) and math.isclose(value,expected,rel_tol=1e-10,abs_tol=1e-8)

        if not all(same_number(reported[field],fresh[field]) for field in ('mean_u_w_m2k','area_m2','htr_w_k')):
            return False
        if any(reported.get(field)!=fresh.get(field) for field in
                ('design_conditions','thermal_bridge_delta_u','thermal_bridges_w_k','unconditioned_design_balance',
                 'coupled_thermal_bridge_paths')):
            return False
        supplied = {(row['zone_id'], row['id']):row for row in reported['elements']}
        if len(supplied)!=len(reported['elements']) or len(supplied)!=len(fresh['elements']):
            return False
        fields = ('area_m2','system_boundary_area_m2','u_assessed_w_m2k','reduction_b','reference_construction_u_w_m2k',
                  'minimum_reference_ground_h_w_k','htr_w_k')
        for expected in fresh['elements']:
            row = supplied.pop((expected['zone_id'],expected['id']))
            if any(row.get(field) != expected.get(field) for field in
                    ('projected_skylight','curtain_wall','cold_envelope_response','deksoft_keep_zero_conductance_area')):
                return False
            if any(row.get(field)!=expected.get(field) for field in
                   ('boundary','construction','construction_kind','source_ids','adjacent_zone_id')):
                return False
            if row.get('included_in_area') is not expected.get('included_in_area'):
                return False
            for field in fields:
                if field in expected:
                    if not same_number(row[field],expected[field]):
                        return False
                elif field in row:
                    return False
        return not supplied
    except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
        return False


def evaluate(configuration, compiled, calculated, protocol, *, source_document=None, source_H_request=None,
             _source_H_review=None, _annual_E_review=None):
    from . import penb_assessment_calc, penb_verification_scope, penb_active_scope

    cases = calculated.get('cases') or {}
    capacity = calculated.get('reference_capacity_acceptance_by_purpose') or {}
    extra={}
    if calculated.get('chp_alternative_cases'):
        extra['chp_alternative_context']=penb_active_scope.alternative_context(calculated,
            compiled['pipeline_active_systems'])
    reviewed = penb_active_scope.report(configuration, compiled,
        system_cases=cases, reference_capacity_acceptance=capacity,
        source_document=source_document,**extra)
    # Re-evaluate methods from the current operands, never a cached list of
    # warnings that a caller could shorten to obtain an accepted document.
    verification = penb_active_scope.gaps(configuration,
        compiled, system_cases=cases, reference_capacity_acceptance=capacity,
        source_document=source_document,**extra)
    if source_H_request is not None:
        from . import penb_h_study_document
        fresh_H=(_source_H_review() if _source_H_review is not None else
                 penb_h_study_document.fresh(calculated,configuration,
                     source_document=source_document,expected_request=source_H_request))
        reviewed,verification=penb_h_study_document.project_component_rows(reviewed,verification,fresh_H)
    blockers = []
    deferred = []
    notices = []

    def block(id_, scope, reason):
        blockers.append(dict(id=id_, scope=scope, reason=reason))

    # A typed, equation-consistent package is not an independent approval of
    # a newly selected spatial/nodal method. Recompute this from used inputs.
    from . import penb_explicit_operand_review
    for row in penb_explicit_operand_review.gaps(configuration,compiled=compiled,calculated=calculated):
        block(row['id'], row['scope'], row['reason'])

    if not reviewed['physical']['physical_input_known']:
        block('physical_model', 'calculation', 'Chybí úplný typovaný fyzický model.')
    rows = reviewed['components']
    ids = [row['id'] for row in rows]
    required = set(BASE_COMPONENTS)
    if (reviewed['physical'].get('zone_count') or 0) > 1 and getattr(compiled.get('actual'),'partitions',None):
        required.update({'multizone_operator','multizone_method_selection','multizone_delineation'})
    if reviewed['physical'].get('ground') == 'present':
        # These are current scalar/reporting inventory, not a new hourly
        # method gate. Omitting both rows cannot waive their source review.
        required.update({'uem', penb_verification_scope.REFERENCE_FLOOR_MINIMUM_ID})
    try:
        current_plan = penb_assessment_calc.reference_plan(compiled, configuration)
    except (ValueError, TypeError, KeyError) as error:
        current_plan = {}
        block('reference_purpose', 'building_input', str(error))
    # Applicability comes from the current typed legal route. A previously
    # saved calculation cannot waive a currently required reference.
    requirement = current_plan.get('requirement_applicable')
    if calculated.get('reference_plan') != current_plan:
        block('reference_plan_binding', 'calculation',
              'Uložený referenční plán neodpovídá aktuálnímu účelu hodnocení.')
    if requirement is True:
        required.update({'reference_internal_aggregate_requirement',
                         'systems_reference_requirement_heating'})
    elif requirement is not False:
        block('reference_purpose', 'building_input', 'Není doložen účel požadavkové reference.')
    if len(ids) != len(set(ids)) or not required <= set(ids):
        block('method_inventory', 'calculation', 'Chybí jednoznačné ověření některé použité výpočtové větve.')
    # This is one specific disclosed legal/technical interpretation, not a
    # newly verified hourly method or an exemption for arbitrary warnings.
    # Reproduce its current scalar/source context independently of any saved
    # report, calculated result or client-supplied approval object.
    floor_interpretation = None
    floor_id = penb_verification_scope.REFERENCE_FLOOR_MINIMUM_ID
    if floor_id in ids:
        from . import penb_ground_acceptance
        from . import penb_sale_reference_scope
        try:
            fresh_floor = penb_sale_reference_scope.floor_interpretation_overlay(penb_ground_acceptance.reference_floor_minimum_interpretation(configuration, compiled), configuration, compiled)
            if fresh_floor == reviewed.get('reference_floor_minimum_interpretation'):
                floor_interpretation = fresh_floor
        except (ValueError, TypeError, KeyError, AttributeError):
            pass
    scalar_rows = [row for row in rows if row['id'] == 'uem']
    scalar_verified = (len(scalar_rows) == 1
        and scalar_rows[0]['status'] == 'verified_component_for_declared_scope'
        and scalar_rows[0]['applicability'] == 'present')
    for row in rows:
        if row['id'] == floor_id:
            disclosed = (scalar_verified and
                penb_verification_scope.reference_floor_minimum_notice_is_disclosed(row, floor_interpretation))
            inactive = (scalar_verified and isinstance(floor_interpretation, dict)
                and row['status'] == 'not_applicable' and row['applicability'] == 'absent'
                and row.get('scope') == penb_verification_scope.REFERENCE_FLOOR_MINIMUM_SCOPE
                and floor_interpretation.get('status') == 'not_applicable'
                and floor_interpretation.get('active') is False
                and floor_interpretation.get('blocking') is False
                and floor_interpretation.get('scalar_requirement_verified') is True
                and floor_interpretation.get('hourly_minimum_transform_verified') is False
                and floor_interpretation.get('can_issue') is False)
            if disclosed:
                notices.append(dict(id=floor_id, **floor_interpretation))
            elif not inactive:
                block(floor_id, 'building_input' if row['status'] == 'input_context_missing' else 'calculation',
                    'Výklad minima podlahy není svázán s čerstvým ověřením návrhového skaláru: '+row['reason'])
            continue
        accepted = (row['status'] == 'verified_component_for_declared_scope'
                    and row['applicability'] == 'present')
        unused = (row['status'] == 'not_applicable'
                  and row['applicability'] == 'absent')
        if not (accepted or unused):
            block(row['id'], 'building_input' if row['status'] == 'input_context_missing'
                  else 'calculation', row['reason'])
    for row in verification:
        if (row.get('scope') == 'integration' and row.get('status') == 'deferred'
                and row.get('development_blocking') is False):
            deferred.append(row)
        else:
            block(row['id'], row.get('scope', 'calculation'), row['reason'])

    inputs = compiled.get('input_review') or {}
    if inputs.get('calculation', {}).get('ready_for_working_preview') is not True:
        block('source_intake', 'building_input', 'Aktuální strukturované podklady nejsou úplné pro výpočet.')
    if compiled.get('energy_reference_area_verified') is not True:
        block('energy_reference_area', 'building_input', 'Energeticky vztažná plocha není zdrojově doložená.')
    from . import penb_reference_area_binding
    try:
        area_witness=compiled.get('energy_reference_area_binding')
        penb_reference_area_binding.reproduce_recorded(area_witness,source_document,compiled,configuration)
        if area_witness['energy_reference_area_source_verified'] is not True:
            raise ValueError('Zdrojový doklad nepotvrzuje aktuální použitou vnější plochu.')
    except (ValueError,TypeError,KeyError,AttributeError) as error:
        block('energy_reference_area_binding','building_input',str(error))
    if compiled.get('geometry_audit', {}).get('schema_valid') is not True:
        block('geometry', 'building_input', 'Geometrický výměnný model neprošel kontrolou.')

    config_sha=hashlib.sha256(json.dumps(configuration.model_dump(mode='json'),
        sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    if compiled.get('configuration_sha256') != config_sha:
        block('configuration_binding', 'calculation', 'Aktuální konfigurace není totožná s konfigurací kompilace.')
    actual = cases.get('actual') or {}
    from .epb_building import Building
    physical = actual.get('physical_input')
    if not isinstance(physical, Building) or (
            hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
            != actual.get('thermal', {}).get('input_sha256')):
        block('actual_result_binding', 'calculation', 'Hodnocený výsledek není svázán s vlastním skutečným tepelným vstupem.')
    from . import penb_recovery_binding
    recovery_binding=penb_recovery_binding.evaluate(configuration,compiled,actual)
    if not recovery_binding['verified']:
        block('actual_compiler_binding', 'calculation',
              'Změněný tepelný vstup nemá přesně doloženou současnou vazbu soustav: '+'; '.join(recovery_binding['reasons']))
    if not _envelope_matches(configuration,compiled,physical,calculated.get('envelope_actual')):
        block('envelope_binding_actual','calculation','Vykázaný prostup obálkou neodpovídá hodnocenému tepelnému modelu.')
    if calculated.get('envelope_elements')!=compiled.get('envelope'):
        block('envelope_inventory_binding','calculation',
              'Vykázaný seznam konstrukcí a otvorů neodpovídá vstupu hodnoceného modelu.')

    purposes = ['classification'] + (['requirement'] if requirement is True else [])
    from . import penb_reference_calculation
    try:
        current_references = penb_reference_calculation.build_references(
            compiled, configuration,
            requirement_regime=current_plan.get('requirement_regime') or 'nzeb_2022',
            requirement_applicable=requirement is True,
            selection_policy=configuration.reference_selection_policy,
            boundary_contexts=configuration.reference_boundary_contexts)
    except (ValueError, TypeError, KeyError) as error:
        current_references = {}
        block('reference_compiler_binding', 'calculation', str(error))
    classification_audit = (current_references.get('classification') or {}).get('audit',{})
    if calculated.get('reference_value_audit')!=classification_audit.get('reference_value_audit'):
        block('envelope_reference_value_binding','calculation',
              'Vykázané požadované hodnoty konstrukcí neodpovídají novému výběru pro klasifikační referenci.')
    if calculated.get('refrigerated_envelope_audit')!=compiled.get('refrigerated_envelope_audit'):
        block('refrigerated_envelope_binding','calculation',
              'Vykázané hodnoty chladírny nebo mrazírny neodpovídají aktuálním podkladům a obálce.')
    from . import penb_refrigerated_envelope
    if penb_refrigerated_envelope.uem_comparison(configuration):
        block('refrigerated_uem_deksoft_comparison','calculation',
              'Uem mrazírny byl spočítán ve srovnávacím režimu DEKSOFT. S touto volbou je k dispozici pracovní výpočet. Vystavení PENB zatím nepodporujeme.')
    cold_boundaries = {(row['zone_id'], row['adjacent_zone_id'])
        for row in (calculated.get('envelope_actual') or {}).get('elements', ())
        if 'design_indoor_minus_outdoor_k' in (row.get('cold_envelope_response') or {})}
    if cold_boundaries:
        zone_names = {row['zone_id']: row['name'] for row in compiled.get('quantities', ())}
        for freezer_id, adjacent_id in sorted(cold_boundaries):
            freezer = zone_names.get(freezer_id, freezer_id)
            adjacent = zone_names.get(adjacent_id, adjacent_id)
            block('refrigerated_uem_reference_reduction','calculation',
                  f'Zóna „{freezer}“ sousedí s nevytápěnou zónou „{adjacent}“ a má návrhovou teplotu stejnou nebo nižší než venku. '
                  'Stanovení činitele b pro finální PENB u této kombinace zatím nepodporujeme. K dispozici je pracovní výpočet.')
    if calculated.get('ground_floor_construction_checks')!=compiled.get('ground_floor_construction_checks'):
        block('ground_floor_construction_binding','calculation',
              'Vykázané posouzení podlahy na zemině neodpovídá aktuální geometrii a zdrojovým podkladům.')
    if compiled.get('cold_store_floor_audit'):
        block('cold_store_floor_method_acceptance','calculation',
              'Chybí samostatná přejímka českého Uem a soustavové metody chráněné podlahy mrazírny.')
    from . import penb_special_envelope_acceptance
    coupled_bridge_review = None
    if configuration.coupled_thermal_bridges is not None:
        from .penb_bridge_coupling_project import verify_assessment
        try:
            coupled_bridge_review = verify_assessment(configuration,compiled,calculated,protocol,current_references)
        except (KeyError, TypeError, AttributeError, ValueError, IndexError) as error:
            block('coupled_thermal_bridge_used_chain', 'calculation', str(error))
    selected_assemblies = penb_special_envelope_acceptance.selected(configuration, compiled)
    special_envelope_review = {}
    checked_assemblies = []
    present_assemblies = 0
    for kind, description in (('curtain_wall', 'lehkého obvodového pláště'),
                              ('projected_skylight', 'projekčního světlíku')):
        if not any(kind in row for row in compiled['envelope']):
            continue
        present_assemblies += 1
        if kind not in selected_assemblies:
            block(kind+'_method_acceptance','calculation',
                  f'Použitá varianta {description} vyžaduje nezávislou přejímku prostupu a hodinových solárních zisků.')
            continue
        try:
            penb_special_envelope_acceptance.thermal_review(
                kind, configuration, compiled, calculated, protocol, current_references, source_document)
        except (KeyError, TypeError, AttributeError, IndexError, ValueError, ZeroDivisionError) as error:
            block(kind+'_method_acceptance','calculation',str(error))
        else:
            checked_assemblies.append(kind)
    ordinary_detailed = 'ordinary_openings' in selected_assemblies and not present_assemblies
    if ordinary_detailed or (checked_assemblies and len(checked_assemblies) == present_assemblies):
        try:
            annual_solar = penb_special_envelope_acceptance.solar_review(
                configuration, compiled, calculated, current_references, source_document)
        except (KeyError, TypeError, AttributeError, IndexError, ValueError, ZeroDivisionError) as error:
            if ordinary_detailed:
                block('solar_obstacle_operator_definition', 'calculation', str(error))
            for kind in checked_assemblies:
                block(kind+'_method_acceptance', 'calculation', str(error))
        else:
            detailed = configuration.solar_evidence.method == 'iso52016_detailed'
            solar_ids = {'solar', 'reference_shading', 'solar_obstacle_operator_definition'}
            verified_bridges = bool(checked_assemblies and configuration.detailed_thermal_bridges is not None)
            if verified_bridges:
                solar_ids.add('detailed_thermal_bridge_used_chain')
            blockers = [row for row in blockers if row['id'] not in solar_ids]
            kinds = ['ordinary_openings'] if ordinary_detailed else checked_assemblies
            method = 'declared_assembly_C5a'
            if detailed:
                method = 'openings_AnnexF_C5b' if ordinary_detailed else 'assembly_AnnexF_C5b'
            special_envelope_review = dict(method=method, kind=kinds[0] if len(kinds) == 1 else 'combined',
                kinds=kinds, solar_operator_interpretation_accepted=True,
                thermal_and_part_f_verified=bool(checked_assemblies), annual_solar_by_role=annual_solar)
            if verified_bridges:
                special_envelope_review['declared_external_bridge_inventory_verified'] = True
            if detailed:
                special_envelope_review['fixed_obstacle_operator'] = dict(
                    incident_basis='annex_f_method_1_post_obstacle_total',
                    attenuated_component='beam_and_circumsolar_once',
                    equation_69_operand='post_obstacle_irradiance_without_second_factor')
    else:
        for kind in checked_assemblies:
            block(kind+'_method_acceptance', 'calculation',
                  'Společný průchod solárních zisků vyžaduje ověřený prostup všech zvláštních sestav.')
    from . import penb_changed_requirement_binding
    if current_plan.get('statutory_requirements_applicable') is not False:
        changed_binding_errors = penb_changed_requirement_binding.reasons(configuration, compiled,
            current_references.get('requirement') or {}, source_document,calculated_systems=actual.get('systems') or {})
        if changed_binding_errors:
            block('changed_requirements_binding','calculation',' '.join(changed_binding_errors))
    for purpose in purposes:
        key = 'reference' if purpose == 'classification' else 'reference_requirement'
        case = cases.get(key)
        binding = calculated.get('reference_calculations', {}).get(purpose) or {}
        thermal = case.get('thermal', {}) if case else {}
        reference_physical = case.get('physical_input') if case else None
        expected = current_references.get(purpose) or {}
        expected_physical = expected.get('case')
        if selected_assemblies.intersection({'curtain_wall', 'projected_skylight'}):
            expected_facade = expected.get('audit', {}).get('facade_area_ratio')
            if expected_facade is None or (binding.get('audit') or {}).get('facade_area_ratio') != expected_facade:
                block('facade_area_binding_' + purpose, 'calculation',
                      'Podíl průsvitné fasády neodpovídá přesným plochám a sklonům aktuální geometrie.')
        reference_recovery = penb_recovery_binding.evaluate(configuration,
            dict(compiled,actual=expected_physical),case or {},reference=True,purpose=purpose)
        if (binding.get('purpose') != purpose or binding.get('case_key') != key
                or not isinstance(reference_physical, Building)
                or not isinstance(expected_physical, Building)
                or reference_recovery['verified'] is not True
                or hashlib.sha256(reference_physical.model_dump_json().encode()).hexdigest() != thermal.get('input_sha256')
                or binding.get('thermal_input_sha256') != expected.get('thermal_input_sha256')
                or binding.get('thermal_result_input_sha256') != thermal.get('input_sha256')):
            block('reference_binding_' + purpose, 'calculation',
                  'Výsledek není svázán s odpovídajícím referenčním účelem a tepelným vstupem.')
        if not _reference_primary_matches(configuration,compiled,expected,case,
                binding.get('nonrenewable_primary_reference_kwh')):
            block('reference_primary_' + purpose,'calculation',
                  'Primární energie reference neodpovídá rozpisu služeb, pomocné energie a vytápěných či chlazených zón.')
        envelope = calculated.get('envelope_references_by_purpose',{}).get(purpose)
        if (not _envelope_matches(configuration,compiled,reference_physical,envelope,expected)
                or purpose=='classification' and not _envelope_matches(
                    configuration,compiled,reference_physical,calculated.get('envelope_reference'),expected)):
            block('envelope_binding_'+purpose,'calculation',
                  'Vykázaný prostup obálkou neodpovídá tepelnému modelu příslušné reference.')
    for name in ['actual'] + ['reference' if p == 'classification' else 'reference_requirement'
                               for p in purposes]:
        case = cases.get(name) or {}
        hours = case.get('thermal', {}).get('hourly') or []
        system = case.get('systems') or {}
        system_hours = system.get('hourly') or []
        system_clock = [row.get('hour_of_year') for row in system_hours]
        physical_input = case.get('physical_input')
        # Thermal rows are positional and do not carry a fabricated clock.
        # Validate the actual 9504-hour input (December warmup plus common
        # non-leap year), already bound above to that thermal result.
        from .penb_hourly import MONTH_HOURS
        reporting_clock = [(month, n % 24 + 1)
            for month, count in enumerate(MONTH_HOURS, 1) for n in range(count)]
        expected_clock = reporting_clock[-744:] + reporting_clock
        physical_clock_valid = isinstance(physical_input, Building) and all(
            all(type(h.month) is int and type(h.hour_ending) is int for h in zone.hours)
            and [(h.month, h.hour_ending) for h in zone.hours] == expected_clock
            for zone in physical_input.zones)
        if (len(hours) != 8760 or len(system_hours) != 8760
                or any(type(h) is not int for h in system_clock)
                or system_clock != list(range(1, 8761)) or not physical_clock_valid):
            block('annual_calendar_' + name, 'calculation', 'Chybí úplný celoroční průběh daného účelu.')
        if not _delivered_energy_consistent(system):
            block('energy_ledger_' + name, 'calculation',
                  'Dodaná energie podle hodin, služeb a energonositelů nemá souhlasnou bilanci.')
        if not _primary_energy_consistent(system):
            block('primary_energy_ledger_' + name, 'calculation',
                  'Neobnovitelná primární energie nesouhlasí s hodinami, měsíci nebo kreditem za export.')
    if not actual:
        block('actual_case', 'calculation', 'Chybí vlastní výpočet hodnocené budovy.')
    if not _classification_matches_ledger(compiled,calculated):
        block('classification_ledger_binding','calculation',
              'Klasifikace neodpovídá energetické bilanci, vztažné ploše nebo klasifikační referenci.')
    if not _requirement_indicators_match(compiled,calculated,requirement):
        block('requirement_indicator_binding','calculation',
              'Ukazatele pro posouzení požadavků neodpovídají příslušné požadavkové referenci.')
    from . import penb_section_e_acceptance
    e_args=dict(_annual_E_review=_annual_E_review) if _annual_E_review else {}
    section_e_review = penb_section_e_acceptance.evaluate(
        actual, calculated.get('interior_gain_attribution'),configuration=configuration,compiled=compiled,
        **e_args)
    if not section_e_review['reporting_convention_verified']:
        block('section_E_reporting', 'calculation',
              '; '.join(section_e_review['reasons']))

    sections = protocol.get('sections') or []
    section_ids = [row.get('id') for row in sections]
    if len(section_ids) != 11 or set(section_ids) != set('ABCDEFGHIJK'):
        block('protocol_inventory', 'document', 'Protokol neobsahuje jednoznačné oddíly A až K.')
    for row in sections:
        if row.get('id') != 'K' and row.get('data_available') is not True:
            if (row.get('id')=='E' and section_e_review['reporting_convention_verified']
                    and section_e_review.get('version')==penb_section_e_acceptance.ANNUAL_VERSION):
                continue
            block('protocol_' + str(row.get('id')), 'document',
                  row.get('reason') or 'Chybí povinný obsah oddílu protokolu.')
    signature=protocol.get('signature_block')
    if not isinstance(signature,dict) or not {'specialist','authorization_number','signature'} <= set(signature):
        block('signature_placeholder', 'document', 'Chybí prázdné místo pro oprávněného specialistu a jeho podpis.')
    elif any(signature.values()):
        block('signature_block', 'document', 'Nepodepsaný výstup musí ponechat údaje a podpis specialisty prázdné.')

    # One component can be reported both by the applicability inventory and
    # its more specific warning. Keep a compact, stable list of exact reasons.
    unique = {(r['id'], r['scope'], r['reason']): r for r in blockers}
    blockers = list(unique.values())
    ready = not blockers
    return dict(version=VERSION,
        status='complete_unsigned_penb_ready_for_specialist' if ready else 'incomplete_unsigned_working_document',
        can_generate_complete_unsigned_penb=ready,
        used_method_chain_and_document_complete=ready,
        reviewed_physical_scope=reviewed['physical'],
        section_E_reporting_review=section_e_review,
        service_room_recovery_binding=recovery_binding,
        configuration_sha256=config_sha,
        ready_to_render_only=True, rendered_pdf_verified=False,
        blockers=blockers, deferred_integrations=deferred, notices=notices,
        **({'coupled_thermal_bridge_review':coupled_bridge_review} if coupled_bridge_review is not None else {}),
        **({'special_envelope_review':special_envelope_review} if special_envelope_review else {}),
        specialist_signature_is_not_a_calculation_blocker=True,
        applies_only_to_this_current_case_and_selected_methods=True,
        universal_all_building_method_coverage_claimed=False,
        legal_issuance_requires_authorized_specialist=True,
        can_issue=False)


def verify_rendered_pdf(path, readiness):
    """Check the actual emitted file separately from pre-render data readiness.

    Layout/appearance is regression-tested separately. This per-run guard
    rejects empty, truncated or encrypted output; it cannot approve methods.
    """
    from pathlib import Path
    from pypdf import PdfReader
    path=Path(path)
    reader=PdfReader(path)
    if reader.is_encrypted or not reader.pages:
        raise ValueError('Výstupní PENB PDF je šifrované nebo prázdné.')
    texts=[page.extract_text() or '' for page in reader.pages]
    if any(not text.strip() for text in texts):
        raise ValueError('Výstupní PENB PDF obsahuje prázdnou stranu.')
    return dict(status='rendered_pdf_structure_checked',pages=len(reader.pages),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        every_page_has_text=True,visual_appearance_verified_for_this_file=False,
        calculation_readiness_status=readiness['status'],
        calculation_methods_not_promoted_by_pdf_check=True,can_issue=False)
