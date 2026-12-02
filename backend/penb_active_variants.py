"""Preserve a declared plant while recompiling a documented envelope measure.

Only server-derived origin bindings change. Replacing a plant needs a new
variant design; changing a legacy field must not silently delete an AHU/CHP.
"""
from copy import deepcopy
from .penb_active_systems import ActiveSystems,digest
from .penb_active_composition import physical_sha


def derive(active,compiled,configuration,package):
    design = next(iter(package.chp_designs.values()), None)
    if design is not None:
        from . import penb_alternative_chp, penb_chp_alternative
        if not isinstance(design, penb_chp_alternative.CHPAlternativeProposal):
            if active is not None:
                raise ValueError('The selected CHP installation requires a baseline without active systems.')
            return penb_alternative_chp._installation_design(design, compiled)
        if active is None:
            raise ValueError('The selected CHP upgrade requires an existing CHP.')
    if active is None:return None
    safe={'constructions','surface_constructions','opening_constructions','thermal_bridge_delta_u','detailed_thermal_bridges',
        'element_shading','fixed_shading_factor','whole_window_transmittance','solar_evidence',
        'ground_slabs','ground_basements','ground_assemblies','pv'}
    light={'lighting_hourly','lighting_w_m2_lx','lighting_source_factor','lighting_daylight_factor','lighting_heat_fraction'}
    for item in package.changes:
        path=item.path.split('.')
        if path[0] not in safe and not (path[0]=='zones' and len(path)>2 and path[2] in light):
            raise ValueError('A measure changing the installed plant/air boundary requires its own active-system design: '+item.path)
    from .penb_assessment_calc import reference_plan
    from .penb_reference_calculation import build_references
    plan=reference_plan(compiled,configuration)
    refs=build_references(compiled,configuration,requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],selection_policy=configuration.reference_selection_policy,
        boundary_contexts=configuration.reference_boundary_contexts)
    raw=deepcopy(active.model_dump(mode='json'));changes=[]
    for key in ['ahu','chp','supply_ducts']:
        for role,value in raw.get(key,{}).items():
            target=compiled['actual'] if role=='actual' else (refs.get(role) or {}).get('case')
            if target is None:raise ValueError('A derived plant design has an inapplicable reference role.')
            before=digest(value);value['physical_input_sha256']=physical_sha(target)
            value['services_sha256']=digest(compiled['services'])
            changes.append(dict(subsystem=key,role=role,original_profile_sha256=before,
                derived_profile_sha256=digest(value)))
    for ident,proposal in raw.get('alternative_chp',{}).items():
        value=proposal['after_chp'];before=digest(value)
        value['physical_input_sha256']=physical_sha(compiled['actual'])
        value['services_sha256']=digest(compiled['services'])
        changes.append(dict(subsystem='alternative_chp.'+ident,role='actual',
            original_profile_sha256=before,derived_profile_sha256=digest(value)))
    derived=ActiveSystems.model_validate(raw)
    if design is not None:
        origin = dict(compiled, pipeline_active_original_services=compiled['services'])
        penb_chp_alternative._source_alternative(configuration, design)
        _, derived = penb_chp_alternative._candidate_design(design, derived, origin)
    compiled['active_variant_derivation']=dict(method=('selected-CHP-upgrade-1' if design is not None
                else 'same-installed-plant-recompiled-envelope-and-services-1'),
        original_design_sha256=digest(active.model_dump(mode='json')),derived_design_sha256=digest(derived.model_dump(mode='json')),
        changes=changes,equipment_parameters_changed=design is not None,package_sha256=digest(package.model_dump(mode='json')))
    return derived


class CounterfactualConvergenceError(ArithmeticError):
    """The reporting variant did not reach a fresh active supply state."""


def thermal_counterfactual(case,active,configuration,services,*,reporting_thermal_cuts=None,
        initial_ahu_result=None):
    """Re-predict the AHU for a reporting variant, retaining its equipment."""
    from . import epb_building
    from . import penb_active_composition as composition
    raw=case.model_dump(mode='json')
    if 'actual' in getattr(active,'supply_ducts',{}):
        from .penb_ahu_duct_main import strip_own_room_ports
        strip_own_room_ports(raw,active.supply_ducts['actual'])
    from .penb_fitout_humidity import feedback_zones
    from .penb_fitout_humidity_coupling import _recipe
    from .penb_signed_room_heat import strip
    humidity=feedback_zones(configuration)
    for zone in raw['zones']:
        zone['active_ahu_supply']=None
        design=humidity.get(zone['id'])
        if design is not None:
            strip(zone,_recipe(zone['id'],design))
    original=epb_building.Building.model_validate(raw)
    from . import penb_detailed_ahu_models as detailed
    if detailed.selected(active.ahu.get('actual')):
        original=composition.normalize_active_base(original,active,services,'actual')
    zeros={z.id:[0.]*8760 for z in original.zones}
    applied=initial_ahu_result
    reporting=dict(reporting_thermal_cuts=reporting_thermal_cuts) if reporting_thermal_cuts is not None else {}
    for _ in range(40):
        current=composition.physical_with_ports(original,applied,zeros,configuration)
        thermal=epb_building.calculate(current,include_hourly=True,**(reporting_thermal_cuts or {}))
        fresh=composition.predict_ahu(active,configuration,services,current,thermal,'actual',**reporting)
        error=composition.supply_difference(applied,fresh)
        if (error['temperature_k']<1e-7 and error['flow_m3_h']<1e-9
                and error['direct_gain_w']<1e-6 and error['humidity_kg_kg']<1e-10):
            from . import penb_active_counterfactual
            thermal['active_counterfactual_witness']=penb_active_counterfactual.capture(
                original,current,thermal,applied,active,services)
            return thermal
        applied=fresh
    raise CounterfactualConvergenceError(
        'The counterfactual active AHU did not converge; its actual supply cannot be frozen as a substitute.')
