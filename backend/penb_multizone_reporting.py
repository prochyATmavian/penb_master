"""Fresh multi-zone observations for the main calculation's evidence layer.

This module has no annual solver or public approval input. It assembles the
current two reference purposes and delegates independent operator/capacity
checks. Existing single-zone results and all service methods are untouched.
"""


def observe(configuration, compiled, *, source_document=None, references=None):
    from .epb_building import Building
    from . import penb_multizone_acceptance

    case = compiled.get('actual')
    # Several independent zones alone do not use a solid interzone operator.
    # Their other source/capacity contexts retain the existing separate gate.
    if not isinstance(case, Building) or len(case.zones) < 2 or not case.partitions:
        return None
    try:
        if references is None:
            from . import penb_assessment_calc, penb_reference_calculation
            plan = penb_assessment_calc.reference_plan(compiled, configuration)
            references = penb_reference_calculation.build_references(
                compiled, configuration,
                requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
                requirement_applicable=plan['requirement_applicable'],
                selection_policy=configuration.reference_selection_policy,
                boundary_contexts=configuration.reference_boundary_contexts)
        from . import penb_multizone_core_preservation
        observation=penb_multizone_core_preservation.evaluate(configuration, compiled,
            references, source_document=source_document)
        from . import penb_zone_delineation
        try:
            delineation=penb_zone_delineation.evaluate(configuration, compiled,
                source_document=source_document)
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            delineation=dict(data_binding_verified=False,selected_zoning_criteria_verified=False,
                status='building_input_required', requests=[dict(category='building_input',
                    code='zoning_source_context_failed',message=str(exc))],
                can_issue=False)
        observation['zone_delineation']=delineation
        observation['selected_zone_delineation_criteria_verified']=bool(
            delineation['data_binding_verified'] and delineation['selected_zoning_criteria_verified'])
        # The live transform is compared with independently reconstructed
        # half-partitions even when the historical whole-kernel pin differs.
        if len(case.zones) == 2 and all(partition.mass_class == 'D' for partition in case.partitions):
            roles = {'actual': observation.get('actual', {})}
            roles.update({purpose: row.get('operator', {}) for purpose, row in
                          observation.get('references', {}).items() if row.get('applicable', True)})
            topology_verified = (
                observation.get('compiler_partition_binding_verified') is True
                and observation.get('reference_contexts_verified') is True
                and observation['selected_zone_delineation_criteria_verified']
                and all(row.get('uncoupled_operator_mapping_verified') is True
                        and row.get('hour_clock_verified') is True
                        and row.get('physical_partition_bookkeeping_verified') is True
                        and row.get('capacity_observation', {}).get('standard_class_scope') is True
                        for row in roles.values()))
            observation['two_zone_partition_topology'] = dict(
                verified=topology_verified,
                input_sha256_by_role={role: row.get('input_sha256') for role, row in roles.items()},
                prepared_sha256_by_role={role: row.get('prepared_sha256') for role, row in roles.items()},
                thermal_recurrence_verified=False)
        return observation
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        # Input errors stay visible; they never promote a partial receipt.
        return dict(method=penb_multizone_acceptance.VERSION,
            scope=penb_multizone_acceptance.SCOPE,
            status='input_context_missing',
            uncoupled_operator_mapping_verified=False,
            reference_contexts_verified=False,
            reference_capacity_convention_verified=False,
            full_thermal_solver_verified=False,
            reasons=['current_multizone_context_failed:' + type(exc).__name__ + ':' + str(exc)],
            reference_reasons=[], can_issue=False,
            full_czech_penb_validated=False)


def reference_capacity_observations(configuration, compiled, references, *, source_document=None):
    """Select the live case's proof, retaining the single-zone API verbatim.

    The top-level preview/result and completion must describe the proof for
    the actually used multi-zone case, rather than retain a negative result
    from an evaluator whose intentional domain was exactly one zone.
    """
    from .epb_building import Building
    case = compiled.get('actual')
    if isinstance(case, Building) and len(case.zones) > 1:
        from . import penb_multizone_capacity_acceptance as capacity
        result = {}
        for purpose,reference in references.items():
            if reference is None:
                continue
            row=capacity.evaluate(configuration,compiled,reference,source_document=source_document)
            # Legacy consumers read these two presentation keys. The full
            # independent observation and its separate source/physics flags
            # are preserved; no boolean is promoted during adaptation.
            result[purpose]={**row,
                'reference_internal_aggregate_mapping_verified':row['reference_zone_areal_capacity_mapping_verified'],
                'accepted_scope_sha256':row['observation_sha256']}
        return result
    from . import penb_capacity_acceptance
    return {purpose:penb_capacity_acceptance.evaluate(configuration,compiled,item,
        source_document=source_document) for purpose,item in references.items() if item is not None}


def operator_verified(observation):
    return bool(observation and
        observation.get('uncoupled_operator_mapping_verified') is True and
        observation.get('reference_contexts_verified') is True and
        observation.get('dependencies', {}).get('reviewed_core_match') is True)


def physical_capacity_verified(observation):
    """Physical inventory only; this does not certify reference C_R meaning."""
    if not operator_verified(observation):
        return False
    roles = [observation.get('actual', {})]
    roles += [row.get('operator', {})
        for row in observation.get('references', {}).values()
        if row.get('applicable', True)]
    return bool(roles and all(
        row.get('physical_partition_bookkeeping_verified') is True and
        row.get('capacity_observation', {}).get('standard_class_scope') is True
        for row in roles))


def pending_details(observation):
    if not observation:
        return []
    details = [*observation.get('reasons', []),
        *observation.get('reference_reasons', [])]
    if observation.get('selected_czech_default_route_verified') is not True:
        details.append('selected_Czech_default_route_not_verified')
    if observation.get('selected_zone_delineation_criteria_verified') is not True:
        details.append('source_zone_delineation_not_verified')
    if observation.get('reference_capacity_convention_verified') is not True:
        for role, row in observation.get('reference_capacity_contexts', {}).items():
            details += [role + ':' + item for item in (
                row.get('reasons', []) + row.get('inheritance_reasons', []) +
                row.get('effective_mass_overlap_reasons', []))]
            if row.get('useful_internal_area_source_verified') is not True:
                details.append(role + ':useful_internal_area_source_not_verified')
        if not observation.get('reference_capacity_contexts'):
            details.append('live_source_document_capacity_context_not_supplied')
    return list(dict.fromkeys(details))
