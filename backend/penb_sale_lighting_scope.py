"""Fresh classification-only lighting context for existing sale/rent.

The pinned closed report passes the unused requirement regime None into its
lighting reference builder. This overlay preserves that raw failure and calls
the unchanged current lighting evaluator with NZEB classification only; it
never changes the legal plan, creates a requirement case or changes a number.
"""
from copy import deepcopy
import hashlib,json
from pathlib import Path

METHOD='existing-sale-classification-only-hourly-lighting-context-v1'
PASS='verified_component_for_declared_scope'
# Exact already-reviewed numerical/input dependencies from freeze021; these
# literals are not learned from the observed current files at runtime.
REVIEWED_DEPENDENCIES={'penb_verification_scope.py': '459cd04019183777f576c0b79eec8ef1e45c1df410848170b26f402695444b2b', 'penb_reference_calculation.py': 'df31c8480b968ab46c57016f87db46bd87f450ccb5f049ee1e8d13af6beb9502', 'penb_lighting_acceptance.py': '1c2221136e97424059dc12158207a4507b1b1a6d8345516639f220136a2dcee7', 'penb_lighting.py': 'ee7165cd4b9192e5968e7ac9b5f13a09c29675f02681b1a9327f1fdce5ab34bb', 'penb_profiles.py': '6597abe86388550d7708bca05a62587abf802eba7d951f39f8e27934d346a67e', 'penb_climate.py': '75a86e8c5860b93aa03b41a759fb3355cc3bd843652c360b96b5c795e00377f5', 'penb_internal_gains.py': '66fe94861b83e39df3daee8baed6b7976d3f0cb1cc53259f4f2fd9ec8327dd98', 'penb_project_adapter.py': '8ea59b5a90677e06cc88916faf8b9671a7ff4aa9919db5635d0d72fc46faf5f2'}


def _hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def selected(configuration,compiled):
    route=configuration.requirement_route
    return(route is not None and route.purpose=='existing_sale_or_rent'
        and compiled.get('pipeline_active_systems')is None
        and any(z.lighting_hourly is not None for z in configuration.zones.values()))


def evaluate(configuration,compiled,*,source_document=None):
    from .epb_building import Building
    result=dict(method=METHOD,applicable=selected(configuration,compiled),verified=False,
        whole_PENB_accepted=False,source_semantics_certified=False,annual_solver_calls=0,can_issue=False)
    if not result['applicable']:return dict(result,status='not_applicable')
    reasons=[]
    try:
        folder=Path(__file__).parent
        observed={n:hashlib.sha256((folder/n).read_bytes()).hexdigest()for n in REVIEWED_DEPENDENCIES}
        if observed!=REVIEWED_DEPENDENCIES:raise ValueError('A pinned original lighting/reference dependency changed.')
        if not isinstance(compiled.get('actual'),Building):raise ValueError('Missing current typed actual lighting/geometry source.')
        if compiled.get('configuration_sha256')!=_hash(configuration.model_dump(mode='json')):
            raise ValueError('Lighting wrapper configuration differs from the current compiled source.')
        if source_document is None:raise ValueError('Current source document is required, not a saved lighting PASS.')
        from . import source_data,penb_workflow,penb_useful_area_binding
        if compiled.get('source_document_identity')!=penb_useful_area_binding.document_identity(source_document):
            raise ValueError('The current source document differs from the compiled source identity.')
        if not source_data.assess(source_document)['ready']:raise ValueError('Original source Facts/pages/bytes are not current.')
        original=penb_workflow.configuration(source_document)
        if original.requirement_route is None or original.requirement_route.model_dump_json()!=configuration.requirement_route.model_dump_json():
            raise ValueError('The source legal sale/rent route differs from the lighting wrapper configuration.')
        if set(original.zones)!=set(configuration.zones):raise ValueError('The source lighting zone inventory changed.')
        fields=('profile_id','declared_profile','design_units','residential','lighting_hourly','lighting_w_m2_lx','lighting_source_factor','lighting_daylight_factor','lighting_heat_fraction','lighting_convective_fraction','lighting_gain_fraction_basis','reference_lighting_convective_fraction','reference_lighting_gain_fraction_basis')
        for zid,use in configuration.zones.items():
            raw=use.model_dump(mode='json');base=original.zones[zid].model_dump(mode='json')
            if {k:raw[k]for k in fields}!={k:base[k]for k in fields}:
                raise ValueError('This wrapper does not infer changed lighting/profile measures from a baseline source.')
        # Metadata alone must not authenticate a modified physical/service
        # operand. Recompile from this exact current source/configuration;
        # native JSON also preserves typed values and producer dict order.
        from . import penb_project_adapter
        fresh=penb_project_adapter.compile_project(source_document,configuration)
        actual_native=compiled['actual'].model_dump_json()
        fresh_actual_native=fresh['actual'].model_dump_json()
        if actual_native!=fresh_actual_native:
            raise ValueError('The actual physical lighting/geometry operand differs from a fresh current-source compilation.')
        services_native=json.dumps(compiled['services'],ensure_ascii=False,allow_nan=False,separators=(',',':'))
        fresh_services_native=json.dumps(fresh['services'],ensure_ascii=False,allow_nan=False,separators=(',',':'))
        if services_native!=fresh_services_native:
            raise ValueError('The full service operand differs from a fresh current-source compilation.')
        from . import penb_assessment_calc as assessment,penb_reference_calculation as refs,penb_lighting_acceptance as lighting
        plan=assessment.reference_plan(compiled,configuration)
        if plan['requirement_applicable']is not False or plan['requirement_regime']is not None:
            raise ValueError('An existing-sale legal plan must retain requirement N/A and regime None.')
        references=refs.build_references(compiled,configuration,requirement_regime=plan['requirement_regime']or'nzeb_2022',
            requirement_applicable=False,selection_policy=configuration.reference_selection_policy,boundary_contexts=configuration.reference_boundary_contexts)
        if references.get('classification')is None or references.get('requirement')is not None:
            raise ValueError('The fresh lighting context must contain classification only, with no fabricated requirement role.')
        ref=references['classification'];physical=ref['case']
        native=hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
        canonical=_hash(physical.model_dump(mode='json'))
        if canonical!=ref['thermal_input_sha256']:raise ValueError('Fresh classification canonical input SHA differs from its reference contract.')
        current=lighting.evaluate(configuration,compiled,{'classification':ref})
        if current.get('status')!=PASS:raise ValueError('The unchanged lighting method rejected this current context: '+repr(current.get('reasons'))+'; '+repr(current.get('normative_reasons')))
        result.update(verified=True,status=PASS,legal_reference_plan=plan,required_reference_purposes=['classification'],
            fabricated_requirement_case=False,classification_builder_regime='nzeb_2022',
            classification_native_input_sha256=native,classification_canonical_input_sha256=canonical,source_document_native_sha256=hashlib.sha256(source_document.model_dump_json().encode()).hexdigest(),
            configuration_sha256=compiled['configuration_sha256'],fresh_lighting_acceptance=current,dependency_hashes=observed)
        result.update(fresh_actual_native_sha256=hashlib.sha256(fresh_actual_native.encode()).hexdigest(),
            fresh_services_native_sha256=hashlib.sha256(fresh_services_native.encode()).hexdigest(),
            actual_and_full_services_fresh_native_exact=True)
    except (ValueError,KeyError,TypeError,AttributeError,OSError)as error:
        reasons.append(str(error));result.update(status='input_context_missing',reasons=reasons)
    return result


def report_overlay(original,configuration,compiled,*,source_document=None):
    if not selected(configuration,compiled):return original
    proof=evaluate(configuration,compiled,source_document=source_document)
    result=deepcopy(original);rows=result['components'];matches=[v for v in rows if v['id']=='lighting']
    if len(matches)!=1:raise ValueError('The original lighting component identity is not unique.')
    result['existing_sale_lighting_context_review']=dict(proof,original_lighting_component=deepcopy(matches[0]),
        original_lighting_acceptance=deepcopy(original.get('lighting_acceptance')))
    if not proof['verified']:return result
    row=deepcopy(matches[0]);row.update(status=PASS,scope=METHOD,
        reason='The unchanged current lighting evaluator independently verified actual and NZEB classification with the genuine existing-sale requirement N/A plan; only the unused builder argument was defaulted.',
        evidence=[_hash(proof)])
    result['components']=[row if v['id']=='lighting'else v for v in rows]
    result['lighting_acceptance']=proof['fresh_lighting_acceptance']
    return result


def gaps_overlay(original,configuration,compiled,*,source_document=None):
    if not selected(configuration,compiled):return original
    proof=evaluate(configuration,compiled,source_document=source_document)
    if not proof['verified']:return original
    return [deepcopy(row)for row in original if row.get('id')!='lighting']
