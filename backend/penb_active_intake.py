"""Read-only preparation of source designs for the next optimistic save.

Physical hashes contain the geometry's revision locator. Stamping them in a
second save would itself change that locator again. Simulate the ONE next
save, compile its actual/reference contexts, and change only those bindings.
Equipment, schedules, sources and numerical design operands are immutable.
"""
from copy import deepcopy
from pydantic import Field
from .models import Model
from . import penb,penb_legal_scope as legal


class Request(Model):
    revision:int=Field(strict=True,ge=0)
    inputs:list[penb.Input]=Field(min_length=1,max_length=30)
    legal_scope:legal.Request


def prepare(doc,body:Request):
    if body.revision!=doc.revision:raise ValueError('The project changed before active-system preparation; read its current revision.')
    if len(body.inputs)!=len({row.key for row in body.inputs}):raise ValueError('Duplicate pending PENB input groups.')
    if body.legal_scope.building_id!=doc.id:raise ValueError('The legal assessment belongs to a different building.')
    legal_review=legal.evaluate(body.legal_scope)
    if not legal_review['ready_for_assessment']:
        raise ValueError('Resolve the legal assessment scope before preparing active-system roles.')
    from . import penb_active_systems as active,penb_workflow,penb_pipeline,penb_project_adapter
    from . import penb_reference_calculation as refs,penb_active_composition as composition
    from .penb_assessment_calc import reference_plan
    original=doc.model_dump_json();target_revision=doc.revision+1
    supplied={row.key:row for row in body.inputs}
    for old in (doc.penb or {}).get('inputs',[]):
        if old['key'] not in supplied and (old.get('value') or {}).get('pipeline_systems') is not None:
            supplied[old['key']]=penb.Input.model_validate(old)
    pending=penb.Configuration(revision=doc.revision,engine='custom',goal_enabled=True,inputs=list(supplied.values()))
    draft=penb.save_inputs(doc,pending);draft.revision=target_revision
    workflow,selected=active.workflow(draft,penb_workflow.report(draft))
    if selected is None:raise ValueError('No source-owned active-system design was supplied.')
    req=penb_pipeline.Request(revision=target_revision,legal_scope=body.legal_scope)
    cfg,bound=penb_pipeline._configuration(req,workflow)
    if cfg is None or not bound or not workflow['calculation']['ready_for_working_preview']:
        raise ValueError('Complete the actual source facts before binding an active-system design.')
    compiled=penb_project_adapter.compile_project(draft,cfg)
    binding=legal.bind(body.legal_scope,cfg.requirement_route,
        compiled_energy_reference_area_m2=compiled['energy_reference_area_m2'],
        requirement_exemption_scope=cfg.requirement_exemption_scope)
    if not binding['assessment_binding_verified']:
        raise ValueError('The legal scope and current compiled assessment differ: '+', '.join(binding['binding_reasons']))
    plan=reference_plan(compiled,cfg)
    references=refs.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    from . import penb_reference_hvac
    penb_reference_hvac.prepare(compiled,references,active_systems=selected)
    role_cases={'actual':compiled['actual'],**{role:value['case'] for role,value in references.items() if value is not None}}
    services_sha=active.digest(compiled['services']);rows=[];changes=[]
    for item in pending.inputs:
        row=item.model_dump(mode='json');payload=(row.get('value') or {}).get('pipeline_systems')
        if payload is not None:
            for family in ('ahu','chp','local_generation','cold_storage','supply_ducts'):
                for role,profile in payload.get(family,{}).items():
                    if role not in role_cases:raise ValueError('The pending plant includes an inapplicable reference role.')
                    before=deepcopy(profile)
                    profile['physical_input_sha256']=composition.physical_sha(role_cases[role])
                    profile['services_sha256']=services_sha
                    changes.append(dict(group=item.key,subsystem=family,role=role,
                        old_physical_input_sha256=before['physical_input_sha256'],new_physical_input_sha256=profile['physical_input_sha256'],
                        old_services_sha256=before['services_sha256'],new_services_sha256=services_sha,
                        original_design_sha256=active.digest(before),prepared_design_sha256=active.digest(profile)))
                    for field in ('physical_input_sha256','services_sha256'):before.pop(field)
                    after={k:v for k,v in profile.items() if k not in {'physical_input_sha256','services_sha256'}}
                    if before!=after:raise ArithmeticError('Preparation changed a source design operand.')
            for ident,proposal in payload.get('alternative_chp',{}).items():
                profile=proposal['after_chp'];before=deepcopy(profile)
                role='actual'
                if profile['role']!=role:raise ValueError('An H candidate cannot replace a reference source.')
                profile['physical_input_sha256']=composition.physical_sha(role_cases[role])
                profile['services_sha256']=services_sha
                changes.append(dict(group=item.key,subsystem='alternative_chp.'+ident,role=role,
                    old_physical_input_sha256=before['physical_input_sha256'],new_physical_input_sha256=profile['physical_input_sha256'],
                    old_services_sha256=before['services_sha256'],new_services_sha256=services_sha,
                    original_design_sha256=active.digest(before),prepared_design_sha256=active.digest(profile)))
                before.pop('physical_input_sha256');before.pop('services_sha256')
                if before!={k:v for k,v in profile.items() if k not in {'physical_input_sha256','services_sha256'}}:
                    raise ArithmeticError('Preparation changed an H candidate product/control operand.')
            for role,devices in payload.get('local_generation_network',{}).items():
                if role not in role_cases:raise ValueError('Local-network source belongs to an inapplicable physical role.')
                for profile in devices:
                    before=deepcopy(profile)
                    profile['physical_input_sha256']=composition.physical_sha(role_cases[role]);profile['services_sha256']=services_sha
                    changes.append(dict(group=item.key,subsystem='local_generation_network.'+profile['system_id'],role=role,
                        old_physical_input_sha256=before['physical_input_sha256'],new_physical_input_sha256=profile['physical_input_sha256'],
                        old_services_sha256=before['services_sha256'],new_services_sha256=services_sha,
                        original_design_sha256=active.digest(before),prepared_design_sha256=active.digest(profile)))
                    for field in ('physical_input_sha256','services_sha256'):before.pop(field)
                    if before!={k:v for k,v in profile.items()if k not in {'physical_input_sha256','services_sha256'}}:
                        raise ArithmeticError('Preparation changed a local-network equipment/control/source operand.')
        rows.append(penb.Input.model_validate(row))
    prepared=penb.Configuration(revision=doc.revision,engine='custom',goal_enabled=True,inputs=rows)
    check=penb.save_inputs(doc,prepared);check.revision=target_revision
    checked,_=active.selection(check,None)
    # Bind only the exact next revision and source record selection. Nothing
    # is written here, and no result/method approval is accepted as input.
    for role in set(checked.ahu)|set(checked.chp):
        composition.validate_origin(checked,cfg,compiled,role,role_cases[role])
    from . import penb_local_cold_main
    if penb_local_cold_main.selected(checked):
        penb_local_cold_main.validate_role_origins(checked,cfg,compiled,references)
    if doc.model_dump_json()!=original:raise ArithmeticError('Read-only preparation changed the source project.')
    return dict(method='server-derived-next-save-active-system-binding-1',project_id=doc.id,
        expected_revision=doc.revision,expected_stored_revision=target_revision,
        configuration=prepared.model_dump(mode='json'),source_design_changes=changes,
        numeric_equipment_schedules_and_source_operands_unchanged=True,
        project_saved=False,annual_calculation_performed=False,
        instruction='Record this configuration in one optimistic save; if the project changes, prepare again.',
        calculation_methods_accepted=False,can_issue=False)
