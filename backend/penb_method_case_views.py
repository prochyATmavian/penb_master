"""Exact named views of complete cases; no physics or method approval.

Rows are returned by identity. Prefix selection never rewrites their native
inputs, result hashes, configuration, source documents or verification flags.
"""
ROLE_KEYS={
    'baseline':{'actual':'actual','reference':'reference','reference_requirement':'reference_requirement'},
    'recommended_package':{'actual':'recommended_package','reference':'recommended_package_reference',
        'reference_requirement':'recommended_package_reference_requirement'},
    'before_alternatives':{'actual':'before_alternatives','reference':'before_alternatives_reference',
        'reference_requirement':'before_alternatives_reference_requirement'},
}


def _need(condition,code):
    if not condition:raise ValueError(code)


def _get(value,key,default=None):
    return value.get(key,default) if isinstance(value,dict) else getattr(value,key,default)


def selected(configuration,compiled):
    actual=_get(compiled,'actual')
    return (type(compiled) is dict and compiled.get('pipeline_active_systems') is None and
        len(_get(actual,'zones',[]))==2 and len(_get(configuration,'zones',{}))==2 and
        _get(configuration,'zone_coupling')=='uncoupled_iso52016' and
        _get(_get(configuration,'solar_evidence'),'method')=='cz264_annex5_c5_simplified')


def _role_keys(prefix,requirement_applicable):
    _need(type(requirement_applicable) is bool,
        'case_view_current_reference_plan_boolean_required')
    return {role:key for role,key in ROLE_KEYS[prefix].items()
        if requirement_applicable or role!='reference_requirement'}


def inventory(cases,*,requirement_applicable=True):
    baseline_mapping=_role_keys('baseline',requirement_applicable)
    if cases is None:
        return dict(input_only=True,baseline_keys=[],variant_role_keys_by_prefix={},
            separate_variant_review_required=False,variant_acceptance_granted=False)
    _need(type(cases) is dict,'case_view_mapping_required')
    keys=set(cases)
    _need(all(type(k) is str for k in keys),'case_view_string_keys_required')
    allowed={key for group in ROLE_KEYS.values() for key in group.values()}
    _need(not keys-allowed,'case_view_unknown_role:'+','.join(sorted(keys-allowed)))
    requirement_keys={group['reference_requirement'] for group in ROLE_KEYS.values()}
    _need(requirement_applicable or not keys & requirement_keys,
        'case_view_requirement_role_not_in_current_reference_plan')
    baseline=set(baseline_mapping.values())
    _need(baseline<=keys,'case_view_incomplete_baseline_roles')
    variants={}
    recommended_mapping=_role_keys('recommended_package',requirement_applicable)
    recommended=set(recommended_mapping.values())
    if keys & recommended:
        _need(recommended<=keys,'case_view_incomplete_recommended_package_roles')
        variants['recommended_package']=recommended_mapping
    before_mapping=_role_keys('before_alternatives',requirement_applicable)
    before=set(before_mapping.values())
    alias=False
    if keys & before:
        _need('recommended_package' in variants,'case_view_orphan_before_alternatives')
        if keys & before=={'before_alternatives'}:
            alias=True
            variants['before_alternatives']={'actual':'before_alternatives'}
        else:
            _need(before<=keys,'case_view_incomplete_before_alternatives_roles')
            variants['before_alternatives']=before_mapping
    _need(all(type(value) is dict for value in cases.values()),'case_view_result_rows_required')
    return dict(input_only=False,baseline_keys=list(baseline_mapping.values()),
        variant_role_keys_by_prefix=variants,before_alternatives_reuses_baseline_candidate=alias,
        separate_variant_review_required=bool(variants),variant_acceptance_granted=False)


def role_view(cases,prefix='baseline',*,requirement_applicable=True):
    info=inventory(cases,requirement_applicable=requirement_applicable)
    if cases is None:return None
    _need(prefix in ROLE_KEYS,'case_view_unknown_prefix')
    if prefix=='baseline':mapping=_role_keys(prefix,requirement_applicable)
    else:
        mapping=info['variant_role_keys_by_prefix'].get(prefix)
        _need(mapping is not None and set(mapping)==set(_role_keys('baseline',requirement_applicable)),
            'case_view_complete_selected_variant_roles_required')
    # A legitimate unexpanded case set follows its exact original route.
    if prefix=='baseline' and set(cases)==set(mapping.values()):return cases
    return {role:cases[key] for role,key in mapping.items()}


def baseline_view(cases,*,requirement_applicable=True):
    return role_view(cases,'baseline',requirement_applicable=requirement_applicable)


def require_variant_request(cases,package,*,requirement_applicable=True):
    info=inventory(cases,requirement_applicable=requirement_applicable)
    if info['input_only']:
        _need(package is None,'case_view_variant_results_required')
        return info
    variants=info['variant_role_keys_by_prefix']
    if package is None:
        _need(not variants,'case_view_recommended_roles_require_source_package')
        return info
    _need('recommended_package' in variants,'case_view_source_package_requires_recommended_roles')
    alternatives=_get(package,'included_alternative_ids',[])
    if not alternatives:
        _need('before_alternatives' not in variants,'case_view_unselected_before_alternatives')
    else:
        excluded={ident for values in _get(package,'alternative_measure_ids',{}).values() for ident in values}
        retained=[change for change in _get(package,'changes',[]) if _get(change,'id') not in excluded]
        _need('before_alternatives' in variants,'case_view_selected_before_alternatives_missing')
        alias=info['before_alternatives_reuses_baseline_candidate']
        _need(alias == (not retained),'case_view_wrong_before_alternatives_shape')
    return info
