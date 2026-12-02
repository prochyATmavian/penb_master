"""Fresh bounded ground-interface review, separate from physical evidence.

Only the explicitly selected physical-component alternative is covered.
Literal/default and other soil, unheated, bridge and zoning routes retain
their existing status. No native output or caller approval is a parameter.
"""
import math
import hashlib
from pathlib import Path
from . import penb_ground_hourly

# Fixed after independent closed-form/network review, not auto-refreshed
# from the current filesystem. Changes require renewed arithmetic review.
REVIEWED_CORE_SHA256={
    # Independent AST/operand review: disclosure-only A.10 declaration;
    # all numerical build/node operations match the previously reviewed core.
    # Receipt: penb-ground-normative-closure-2026-10-26/acceptance/explicit-alternative001.
    'penb_ground_hourly.py':'1514f8a6618c7c9961b053d29ed34ad2a60b82d0187f85a1b9dcb31a2963fd9f',
    'penb_ground_basement.py':'59d6b33b5e9ec826f0144da971aaeede203f4365dd950ec55307c4f446c18005',
    'epb_ground.py':'ad24d80a8e2004b143ad01b9378b1dea7ace7ff0dba3ad8467bd49304315e6de'}


def case_observation(case):
    reasons=[]; observations={}
    if any(hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest()!=expected
            for name,expected in REVIEWED_CORE_SHA256.items()):
        reasons.append('independently_reviewed_ground_core_changed')
    if len(case.zones)!=1 or any(getattr(case,k) for k in
            ['partitions','internal_masses','external_unconditioned','air_links','thermal_links']):
        reasons.append('one_conditioned_zone_without_shared_or_separate_mass_required')
    if case.directed_airflow is not None:reasons.append('directed_airflow_outside_scope')
    for zone in case.zones:
        if zone.unconditioned or zone.heating_capacity_w<=0:reasons.append('heated_conditioned_zone_required')
        if zone.pressure_infiltration is not None:reasons.append('pressure_infiltration_outside_scope')
        if zone.ground_hourly_interface is None:
            reasons.append('explicit_hourly_ground_method_required');continue
        if not zone.surfaces or any(s.boundary not in ['outdoors','ground'] for s in zone.surfaces):
            reasons.append('unsupported_surface_boundary')
        if any(s.mass_class not in ['I','E','IE','D'] or s.kind!='opaque' for s in zone.surfaces):
            reasons.append('ordinary_opaque_standard_capacity_required')
        try:
            observation=penb_ground_hourly.build(zone.ground,zone.surfaces,
                zone.ground_hourly_interface,zone_id=zone.id)
            audit=observation['audit']; observations[zone.id]=audit
            if (abs(audit['static_H_error_w_k'])>1e-8 or
                    max(map(abs,audit['monthly_C4_component_errors_w']))>1e-7 or
                    audit['extra_aggregate_ground_path_created'] or
                    not audit['physical_faces_unique']):
                reasons.append('physical_static_periodic_invariants_failed')
            if any(not math.isfinite(e['expected_hourly_network_DC_w_k']) or
                    e['expected_hourly_network_DC_w_k']<=0 for e in observation['elements'].values()):
                reasons.append('invalid_ground_network')
        except (ValueError,TypeError,AttributeError,KeyError) as error:
            reasons.append('ground_interface_context:'+str(error))
    return dict(status='verified_component_for_declared_scope' if not reasons else 'method_evidence_missing',
        method=penb_ground_hourly.METHOD,reasons=reasons,zones=observations,
        method_is_explicit_alternative=True,mandatory_czech_default_claimed=False,
        source_clauses=penb_ground_hourly.SOURCE_CLAUSES,
        evidence=['tests/test_penb_ground_hourly.py; independent closed forms, storage and no-double-count network',
            'ISO52016 §6.5.6.3.1/7.3; unchanged outdoor7.2 operator and preserved six-case reports'],
        full_universal_ground_coverage=False,can_issue=False)


def evaluate(configuration,compiled):
    case=compiled.get('actual')
    if case is None:return dict(status='input_context_missing',reasons=['typed_actual_required'])
    observation=case_observation(case)
    if set(configuration.ground_hourly_interfaces)!={z.id for z in case.zones if z.ground_hourly_interface is not None}:
        observation.update(status='input_context_missing',reasons=['configuration_interface_zone_binding_mismatch'])
    else:
        for z in case.zones:
            selection=configuration.ground_hourly_interfaces.get(z.id)
            ground=configuration.ground_basements.get(z.id)
            if (selection is None or ground is None or
                    selection.model_dump(mode='json')!=z.ground_hourly_interface.model_dump(mode='json') or
                    ground.model_dump(mode='json')!=z.ground.model_dump(mode='json')):
                observation.update(status='input_context_missing',reasons=['configuration_physical_ground_binding_mismatch'])
    return observation


def _floor_minimum_interpretation(observation):
    """Describe the chosen energy-side interpretation of a fresh scalar check.

    Annex1(4–6) explicitly defines a design steady H minimum for Uem,R.
    A unique hourly5C substitution is not specified there. This disclosure
    neither verifies an undefined transform nor approves the ground method;
    the latter must already pass its own current source/core/scope review.
    Only envelope_observation() supplies this private constructor's operands.
    """
    rows={};unknown=list(observation.get('reasons',[]))
    if observation.get('status')!='verified_component_for_declared_scope':
        unknown.append('fresh_reference_floor_scalar_not_verified')
    for purpose,case in observation.get('cases',{}).items():
        if purpose=='actual':continue
        floors=[row for row in case.get('rows',[]) if row.get('ground_role')=='floor']
        if not floors:
            unknown.append('reference_floor_inventory_missing:'+purpose);continue
        if any(type(row.get('reference_minimum_active')) is not bool for row in floors):
            unknown.append('reference_floor_activation_unknown:'+purpose);continue
        rows[purpose]=dict(active=any(row['reference_minimum_active'] for row in floors),
            floors=[dict(id=row['id'],area_m2=row['area_m2'],
                raw_ground_h_w_k=row['raw_ground_or_outdoor_h_w_k'],
                minimum_h_w_k=row['minimum_h_w_k'],selected_scalar_h_w_k=row['h_w_k'],
                active=row['reference_minimum_active']) for row in floors])
    if 'classification' not in rows:unknown.append('current_classification_floor_scalar_missing')
    active=any(row['active'] for row in rows.values()) if not unknown else None
    status=('input_context_missing' if unknown else
        'active_reference_floor_minimum_interpretation_disclosed' if active else 'not_applicable')
    return dict(status=status,scope='design_floor_minimum_scalar_with_declared_hourly_ground_model',
        active=active,blocking=bool(unknown),reasons=list(dict.fromkeys(unknown)),
        scalar_requirement_verified=not unknown,
        hourly_minimum_transform_verified=False,
        selected_hourly_interpretation=('declared_ISO_ground_model_without_extra_5C_substitution_or_hourly_clamp'
            if active is not None else None),
        specialist_interpretation_review_required=active is True,
        unique_hourly_transform_established_from_cited_source=False,
        energy_side_interpretation_legally_prohibited_claimed=False,
        numerical_ground_operands_changed=False,references=rows,
        source='Vyhl264/2020 amended222/2024 Annex1(4–6); §3(3),(6); §4(3)',
        source_url='https://e-sbirka.gov.cz/sb/2020/264',
        vendor_commentary_is_mandatory_hourly_algorithm=False,
        disclosure=('Referenční návrhové minimum podlahy je aktivní a ve skalárním Uem,R je zahrnuto; '
            'hodinová potřeba používá výslovně zvolený doložený model zeminy bez dodatečné náhrady teplotou 5 °C či hodinového ořezu, '
            'což je zveřejněná interpretace k odbornému přezkumu, nikoli ověřený samostatný hodinový převod tohoto minima.' if active else
            'Referenční návrhové minimum podlahy je prokazatelně neaktivní a nevytváří další hodinovou větev.' if active is False else
            'Aktivaci referenčního návrhového minima podlahy nelze ověřit z aktuálních doložených skalárních vstupů.'),
        can_issue=False)


def _with_floor_minimum_interpretation(observation):
    observation['reference_floor_minimum_interpretation']=_floor_minimum_interpretation(observation)
    observation['hourly_reference_minimum_active']=observation['reference_floor_minimum_interpretation']['active']
    return observation


def reference_floor_minimum_interpretation(configuration,compiled):
    """Always reconstruct current scalar evidence; never consume cached approval."""
    return envelope_observation(configuration,compiled)['reference_floor_minimum_interpretation']


def envelope_observation(configuration,compiled):
    """Independent scalar Uem check of this exact single-zone boundary scope.

    Annex1(4–6): physical construction reference limits remain separate from
    equivalent soil U. The5°C minimum belongs to the floor, not buried walls.
    No hourly need or vendor energy result is an operand of this check.
    """
    review=evaluate(configuration,compiled)
    reasons=list(review['reasons']);cases={}
    envelope=compiled.get('envelope')
    expected_ids={s.id for z in compiled.get('actual').zones for s in z.surfaces} if compiled.get('actual') is not None else set()
    envelope_ids=[e.get('id') for e in envelope if isinstance(e,dict)] if isinstance(envelope,list) else []
    if len(envelope_ids)!=len(set(envelope_ids)) or set(envelope_ids)!=expected_ids:
        reasons.append('current_envelope_surface_inventory_mismatch')
    design=configuration.envelope_design
    if design is None:reasons.append('explicit_envelope_design_required')
    if reasons:return _with_floor_minimum_interpretation(dict(status='method_evidence_missing',reasons=reasons,cases=cases))
    from . import penb_reference_calculation as refs,penb_assessment_calc as calc,penb_ground_basement
    try:
        plan=calc.reference_plan(compiled,configuration)
        references=refs.build_references(compiled,configuration,requirement_regime=plan['requirement_regime'],
            requirement_applicable=plan['requirement_applicable'],selection_policy=configuration.reference_selection_policy,
            boundary_contexts=configuration.reference_boundary_contexts)
    except (ValueError,KeyError,TypeError,AttributeError) as error:
        return _with_floor_minimum_interpretation(dict(status='method_evidence_missing',reasons=['current_reference_envelope_context:'+str(error)],cases={}))
    selected={'actual':dict(case=compiled['actual'],limits=None,delta=configuration.thermal_bridge_delta_u)}
    for role,r in references.items():
        if r is not None:selected[role]=dict(case=r['case'],limits=r['limits'],delta=r['audit']['parameters']['thermal_bridge_delta_u_w_m2k'])
    for role,item in selected.items():
        case=item['case'];zone=case.zones[0];ti=design.zone_temperatures_c.get(zone.id)
        if ti is None or not 18<=ti<=22 or ti<=design.outdoor_temperature_c:
            reasons.append('ordinary_18_22_design_temperature_scope_required');continue
        # Independently select the primary-source characterization condition;
        # do not borrow the production Uem helper's chosen operands or audit.
        # The original annual case remains at its declared physical lambda.
        original_ground=zone.ground.model_dump_json()
        standardized_ground=zone.ground.model_copy(deep=True,update={'ground_conductivity_w_mk':2.0})
        faces={s.id:s for s in zone.surfaces};static=penb_ground_basement.calculate(standardized_ground)
        rows=[]
        for e in compiled['envelope']:
            face=faces[e['id']];a=e['area_m2'];minimum=0.
            if e['boundary']=='Ground':
                u=static['basement_floor_u_w_m2k' if face.ground_role=='floor' else 'basement_wall_u_w_m2k']
                if item['limits'] is not None and face.ground_role=='floor':
                    minimum=a*item['limits'][e['id']]*(ti-5)/(ti-design.outdoor_temperature_c)
            elif e['boundary']=='Outdoors':
                u=item['limits'][e['id']] if item['limits'] is not None else 1/(face.resistance_m2k_w+1/(face.hci_w_m2k+face.hri_w_m2k)+1/24.14)
            else:
                reasons.append('envelope_boundary_outside_scope');continue
            rows.append(dict(id=e['id'],area_m2=a,h_w_k=max(a*u,minimum),minimum_h_w_k=minimum,
                raw_ground_or_outdoor_h_w_k=a*u,reference_minimum_active=minimum>a*u+1e-10,
                ground_role=face.ground_role if e['boundary']=='Ground' else None))
        area=math.fsum(e['area_m2'] for e in rows);h=math.fsum(e['h_w_k'] for e in rows)+area*item['delta']
        actual=calc.envelope_indicator(compiled,case,configuration=configuration,reference_u=item['limits'],reference_bridge_delta_u=item['delta'])
        if zone.ground.model_dump_json()!=original_ground:
            reasons.append('scalar_ground_characterization_mutated_annual_case:'+role)
        if not math.isclose(h,actual['htr_w_k'],abs_tol=1e-8,rel_tol=1e-12) or not math.isclose(area,actual['area_m2'],abs_tol=1e-8):
            reasons.append('independent_envelope_scalar_mismatch:'+role)
        reported={e['id']:e for e in actual['elements']}
        if any(not math.isclose(e['minimum_h_w_k'],reported[e['id']]['minimum_reference_ground_h_w_k'],abs_tol=1e-9) for e in rows):
            reasons.append('independent_reference_ground_minimum_mismatch:'+role)
        cases[role]=dict(area_m2=area,htr_w_k=h,mean_u_w_m2k=h/area,rows=rows,
            annual_ground_conductivity_w_mk=zone.ground.ground_conductivity_w_mk,
            characterization_ground_conductivity_w_mk=2.0,
            characterization_source='CSN730540-4:2005 H.1/H.2; ISO13789:2017 9.1/9.2')
    return _with_floor_minimum_interpretation(dict(status='verified_component_for_declared_scope' if not reasons else 'method_evidence_missing',
        reasons=reasons,cases=cases,source='Vyhl264/2020 amended222/2024 Annex1(4–6); CSN730540-4:2005 H.1/H.2; ISO13789:2017 9.2 standardized Hg; ČSN730540-2:2025 table1a',
        hourly_reference_minimum_active=any(row['reference_minimum_active'] for role,value in cases.items()
            if role!='actual' for row in value['rows']) if not reasons else None,
        source_url='https://e-sbirka.gov.cz/sb/2020/264?zalozka=text',
        floor_minimum_secondary_primary_explanation='https://deksoft.eu/technicke-forum/pdf?id=245',
        actual_useful_and_external_area_sources_accepted_elsewhere=True,can_issue=False))
