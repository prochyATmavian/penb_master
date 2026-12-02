"""Report the existing source-bound reference design operand, never infer one.

Only the single constant-MPO residential all-outdoors branch is supported when
no explicit DesignConditions exists. Other missing design data stay missing.
No source configuration, numerical cases, coefficients or gates are modified.
"""
from copy import deepcopy
import hashlib,math
from .epb_workbench import canonical
METHOD='current-reference-constant-Obyt2-outdoor-design-report-v1'
ROLES={'actual':None,'reference':'classification','reference_requirement':'requirement'}
def digest(v):return hashlib.sha256(canonical(v)).hexdigest()
def _num(v):return type(v)in(int,float)and math.isfinite(v)
def _profile(cfg):
    if cfg.envelope_design is not None:return None
    if len(cfg.zones)!=1 or cfg.zone_coupling!='uncoupled_iso52016':return None
    zid,use=next(iter(cfg.zones.items()))
    if (use.profile_id!='Obyt2' or use.declared_profile is not None or not use.heating_enabled
            or use.cooling_enabled or use.mechanical_ventilation or cfg.directed_airflow is not None
            or cfg.heating.recoverable_distribution_fraction or cfg.hot_water.recoverable_loss_fraction
            or cfg.pv.capacity_kwp or cfg.pv.battery_kwh or cfg.pv.immersion_kw):return None
    from .penb_declared_profiles import resolve
    p=resolve(use);hours=p['hours']
    values=[h['heating_c']for h in hours]
    if len(values)!=8760 or not all(_num(x)for x in values)or len(set(values))!=1:return None
    # This is the single explicitly sourced constant operand, not max/default20
    # for an arbitrary building. The unchanged reference builder uses that same
    # scalar via its existing max-enabled-heating-point branch.
    from .penb_profiles import PROFILE_SHA,CALENDAR_SHA
    return zid,float(values[0]),dict(profile_id=use.profile_id,hours=8760,
        heating_points_sha256=digest(values),profile_sha256=PROFILE_SHA,calendar_sha256=CALENDAR_SHA)
def _case_scope(case,zid,temp):
    if (len(case.zones)!=1 or case.zones[0].id!=zid or case.partitions or case.internal_masses
            or case.air_links or case.thermal_links or case.external_unconditioned or case.directed_airflow is not None):raise ValueError('Design reporting requires its complete bounded single-zone physical context.')
    z=case.zones[0]
    if (z.unconditioned or z.ground is not None or z.cooling_capacity_w!=0 or z.heating_capacity_w<=0
            or z.warmup_hours!=744 or len(z.hours)!=9504 or not z.surfaces
            or any(s.boundary!='outdoors' or s.kind!='opaque'for s in z.surfaces)
            or any(not h.heating_enabled or h.cooling_enabled or h.heating_setpoint_c!=temp for h in z.hours)):
        raise ValueError('No source-audited constant all-outdoors design operand exists in this physical context.')
def prepare(document,configuration,compiled,calculated):
    """Fresh current source/role proof; after the original raw checkpoint only."""
    from . import penb_project_adapter as adapter,penb_workflow,source_data
    from . import penb_reference_calculation as refs,penb_assessment_calc as calc
    from .penb_useful_area_binding import document_identity
    selected=_profile(configuration)
    if selected is None:return calculated
    if compiled.get('pipeline_active_systems')is not None:return calculated
    actual=compiled['actual']
    if (len(actual.zones)!=1 or actual.partitions or actual.internal_masses or actual.air_links
            or actual.thermal_links or actual.external_unconditioned or actual.directed_airflow is not None
            or actual.zones[0].ground is not None or any(s.boundary!='outdoors' or s.kind!='opaque' for s in actual.zones[0].surfaces)):return calculated
    zid,temp,profile=selected
    review=source_data.assess(document);workflow=penb_workflow.report(document)
    if not review['ready']or not workflow['calculation']['ready_for_working_preview']:raise ValueError('Current source Facts/pages are not ready for design reporting.')
    from .penb_assessment_models import Assessment
    if Assessment.model_validate(workflow['calculation']['configuration']).model_dump_json()!=configuration.model_dump_json():raise ValueError('Design reporting configuration differs from the current whole source intake.')
    fresh=adapter.compile_project(document,configuration)
    if (fresh['actual'].model_dump_json()!=compiled['actual'].model_dump_json()
            or compiled.get('source_document_identity')!=document_identity(document)):
        raise ValueError('Design reporting needs the exact current source compilation.')
    plan=calc.reference_plan(fresh,configuration)
    if plan['requirement_applicable']is not True:raise ValueError('Selected design report requires both independently named reference purposes.')
    rr=refs.build_references(fresh,configuration,requirement_regime=plan['requirement_regime']or'nzeb_2022',requirement_applicable=True,selection_policy=configuration.reference_selection_policy,boundary_contexts=configuration.reference_boundary_contexts)
    row_hashes={};base_hashes={}
    for key,purpose in ROLES.items():
        base=fresh['actual']if purpose is None else rr[purpose]['case'];_case_scope(base,zid,temp)
        row=calculated['cases'][key];_case_scope(row['physical_input'],zid,temp)
        native=base.model_dump_json()
        if row['physical_input'].model_dump_json()!=native or row['thermal'].get('input_sha256')!=hashlib.sha256(native.encode()).hexdigest():
            raise ValueError('Current design role/source/native-input binding failed: '+key)
        applied=row.get('applied_recoveries_kwh')
        if not isinstance(applied,dict)or set(applied)!={zid}or len(applied[zid])!=8760 or any(not _num(v)or v!=0 for v in applied[zid]):
            raise ValueError('This report-only identity scope excludes nonzero or missing applied recoveries.')
        row_hashes[key]=row['thermal']['input_sha256'];base_hashes[key]=hashlib.sha256(native.encode()).hexdigest()
    witness=dict(method=METHOD,configuration_sha256=digest(configuration.model_dump(mode='json')),
        source_document_identity=document_identity(document),profile=profile,zone_temperatures_c={zid:temp},
        role_physical_input_sha256=row_hashes,fresh_base_input_sha256=base_hashes,
        source_original_hashes={a['id']:a['sha256']for a in document.evidence if not a.get('generated')},
        reference_operator_locator='penb_reference_calculation.build_reference line262: existing design=envelope_design value else max(enabled heating_setpoint_c); independently constant source branch only',
        no_default_or_general_max_fallback=True,annual_or_source_energy_changed=False,method_acceptance_granted=False,can_issue=False)
    return dict(calculated,report_design_conditions=witness)
def temperatures(result,configuration):
    """One resolver for F and formal geometry; malformed witnesses fail closed."""
    cfg=configuration.model_dump(mode='json')if hasattr(configuration,'model_dump')else configuration
    if cfg.get('envelope_design')is not None:return cfg['envelope_design']['zone_temperatures_c']
    facts = ((cfg.get('document_data') or {}).get('template_facts') or {}).get('estimated_zone_design')
    if facts:
        values = facts['zone_temperatures_c']
        if set(values) != set(cfg['zones']):
            raise ValueError('Odhad návrhových teplot musí pokrýt právě zóny této budovy.')
        return dict(values)
    witness=result.get('report_design_conditions')
    if witness is None:return {}
    from .penb_assessment_models import Assessment
    selected=_profile(Assessment.model_validate(cfg))
    if selected is None:raise ValueError('A design reporting witness names an unsupported source context.')
    zid,temp,profile=selected
    if (witness.get('method')!=METHOD or witness.get('configuration_sha256')!=digest(cfg)
            or witness.get('profile')!=profile or witness.get('zone_temperatures_c')!={zid:temp}
            or set(witness.get('role_physical_input_sha256',{}))!=set(ROLES)):
        raise ValueError('Design reporting witness does not match the current exact source/operator.')
    identity=witness.get('source_document_identity')or{}
    if ('project_id'in result and identity.get('project_id')!=result['project_id']or 'revision'in result and (type(identity.get('revision'))is not int or identity['revision']!=result['revision'])):
        raise ValueError('Design reporting witness names a foreign current source revision.')
    for role in ROLES:
        row=result['cases'][role]
        if row['thermal'].get('input_sha256')!=witness['role_physical_input_sha256'][role]:raise ValueError('Design reporting witness names a foreign role input.')
        if row.get('physical_input')is not None:_case_scope(row['physical_input'],zid,temp)
    return deepcopy(witness['zone_temperatures_c'])
