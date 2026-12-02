"""Couple the room moisture book to the native signed sensible heat input."""
from functools import partial
import hashlib
import math

import numpy as np

from . import epb_building, penb_fitout_humidity, penb_signed_room_heat, penb_systems
from .penb_pipeline_document_inputs import digest


TOLERANCE_KWH = 1e-6
MAX_ITERATIONS = 40


def _recipe(zone_id,spec):
    return digest(dict(zone_id=zone_id,method=spec.method,
        room_effects={key:value.model_dump(mode='json') for key,value in spec.room_effects.items()},
        source=spec.room_effects_basis.model_dump(mode='json')))


def bind_room_heat(zone,spec,role,convective,radiant):
    zid=zone['id']
    recipe=_recipe(zid,spec)
    result=digest(dict(role=role,recipe=recipe,convective_w=convective,radiant_w=radiant))
    penb_signed_room_heat.bind(zone,penb_signed_room_heat.Port(method='source-owned-signed-room-system-heat-v1',
        source_basis=spec.room_effects_basis,physical_recipient_zone_id=zid,role=role,
        source_recipe_sha256=recipe,source_result_sha256=result,calendar='hourly_nonleap_local_standard_time_no_DST',
        warmup='repeat_final_744_hours_of_same_year',convective_w=convective,radiant_w=radiant))
    return recipe,result


def _with_ports(case, design, role, applied):
    raw=case.model_dump(mode='json')
    identities={}
    for zone in raw['zones']:
        zid=zone['id']
        if zid not in design:
            continue
        convective,radiant=applied[zid].tolist()
        identities[zid]=bind_room_heat(zone,design[zid],role,convective,radiant)
    return epb_building.Building.model_validate(raw),identities


def _operators(configuration,services,role,*,solar_context=None,reference_solar_system=None):
    from .penb_assessment_calc import recoverable_case
    from .penb_project_adapter import reference_service_flows

    if role not in ('actual','classification','requirement'):
        raise ValueError('Citelné teplo úpravy vlhkosti vyžaduje vlastní roli hodnocené nebo referenční budovy.')
    is_reference=role!='actual'
    if (solar_context is not None and is_reference) or (reference_solar_system is not None and not is_reference):
        raise ValueError('Solární část tepelné bilance musí odpovídat výpočtové roli.')
    role_services=reference_service_flows(services) if is_reference else services
    role_services=dict(role_services,fitout_humidity_feedback_role=role)
    prepare=recoverable_case
    calculate=partial(penb_systems.calculate,configuration=configuration,
        reference=is_reference,reference_purpose=role if is_reference else None)
    if solar_context is not None:
        from . import penb_solar_thermal_main, penb_solar_thermal_services
        prepare=partial(penb_solar_thermal_main.room_recovery_case,system=solar_context['system'])
        calculate=partial(penb_solar_thermal_services.calculate,configuration=configuration,solar_context=solar_context)
    elif reference_solar_system is not None:
        from . import penb_solar_shared_reference, penb_solar_shared_store
        prepare=penb_solar_shared_store.recoverable_case
        calculate=partial(penb_solar_shared_reference.services,actual=configuration,
                          system=reference_solar_system,purpose=role)
    return partial(prepare,configuration=configuration),lambda thermal: calculate(thermal,role_services)


def _balance(systems,recoveries,room_heat):
    next_recoveries={zid:np.asarray(systems['recoverable_zone_kwh'][zid]) for zid in recoveries}
    room_audit={zid:systems['fitout_humidity_by_zone'][zid]['room_effects'] for zid in room_heat}
    next_heat={zid:np.asarray([row['convective_w'],row['radiant_w']]) for zid,row in room_audit.items()}
    error_recoveries=max(float(np.max(abs(next_recoveries[zid]-values))) for zid,values in recoveries.items())
    error_room=max(float(np.max(abs(next_heat[zid]-values)))/1000 for zid,values in room_heat.items())
    supersaturated=any(row['supersaturated_hours_without_condensation_model'] for row in room_audit.values()) or any(
        any(row.get('air_network',{}).get('supersaturated_hours_by_zone',{}).values())
        for row in systems['fitout_humidity_by_zone'].values())
    return next_recoveries,next_heat,error_recoveries,error_room,supersaturated


def applied_room_heat(thermal,identities,room_heat):
    applied={}
    for zid,(recipe,result) in identities.items():
        observed=thermal['signed_room_system_heat_audit'][zid]
        rows=observed.get('sources',[observed])
        convective=math.fsum(room_heat[zid][0])/1000
        radiant=math.fsum(room_heat[zid][1])/1000
        expected=dict(method='source-owned-signed-room-system-heat-v1',source_recipe_sha256=recipe,
            source_result_sha256=result,convective_kwh=convective,radiant_kwh=radiant)
        if sum(all(row.get(key)==value for key,value in expected.items()) for row in rows)!=1:
            raise ArithmeticError('Tepelný model nepoužil právě jednou zdrojový tok úpravy vlhkosti.')
        applied[zid]=dict(recipe_sha256=recipe,result_sha256=result,convective_kwh=convective,radiant_kwh=radiant)
    return applied


def _audit(thermal,role,iterations,relaxation,error_room,identities,room_heat):
    return dict(role=role,iterations=iterations,maximum_hourly_room_heat_difference_kwh=error_room,
        relaxation=relaxation,applied_heat_ports=applied_room_heat(thermal,identities,room_heat))


def coupled_systems(case,services,configuration,*,is_reference=False,reference_purpose=None,progress=None,
                    solar_context=None,reference_solar_system=None):
    from .penb_assessment_calc import recovery_audit

    role=reference_purpose if is_reference else 'actual'
    if (is_reference and reference_purpose not in ('classification','requirement')) or (
            not is_reference and reference_purpose is not None):
        raise ValueError('Citelné teplo úpravy vlhkosti vyžaduje platný účel výpočtu.')
    design=penb_fitout_humidity.feedback_zones(configuration)
    if not design or set(design)-{zone.id for zone in case.zones}:
        raise ValueError('Citelné teplo úpravy vlhkosti musí mít vlastní tepelnou zónu.')
    prepare,calculate=_operators(configuration,services,role,
        solar_context=solar_context,reference_solar_system=reference_solar_system)
    recoveries={z.id:np.zeros(8760) for z in case.zones}
    room_heat={zid:np.zeros((2,8760)) for zid in design}
    previous_error=math.inf
    relaxation=1.
    for iteration in range(MAX_ITERATIONS):
        if progress:progress(iteration)
        current,identities=_with_ports(prepare(case,recoveries),design,role,room_heat)
        thermal=epb_building.calculate(current,include_hourly=True)
        systems=calculate(thermal)
        next_recoveries,next_heat,error_recoveries,error_room,supersaturated=_balance(systems,recoveries,room_heat)
        error=max(error_recoveries,error_room)
        if error<TOLERANCE_KWH:
            if supersaturated:
                raise ValueError('Ustálená vlhkostní bilance vyžaduje doložený model kondenzace nebo odvlhčení.')
            systems['fitout_humidity_coupling']=_audit(thermal,role,iteration+1,relaxation,error_room,identities,room_heat)
            return dict(thermal=thermal,systems=systems,physical_input=current,
                internal_gain_recovery_audit=recovery_audit(case,current,recoveries),
                applied_recoveries_kwh={zid:values.tolist() for zid,values in recoveries.items()},
                recoverable_loss_iterations=iteration+1,maximum_recoverable_iteration_difference_kwh=error_recoveries)
        if error>=.9*previous_error:
            relaxation=max(.125,relaxation/2.)
        previous_error=error
        recoveries={zid:values+relaxation*(next_recoveries[zid]-values) for zid,values in recoveries.items()}
        room_heat={zid:values+relaxation*(next_heat[zid]-values) for zid,values in room_heat.items()}
    raise ArithmeticError('Hodinová bilance teplot a úpravy vlhkosti se neustálila.')


def review(configuration,compiled,case,role):
    """Reproduce both physical operands and the fresh service book."""
    result=dict(method='fitout-humidity-sensible-room-binding-v1',verified=False,reasons=[],
        source_methods_accepted=False,whole_PENB_accepted=False,can_issue=False)
    try:
        from . import penb_solar_shared_reference, penb_solar_thermal_main
        from .penb_recovery_binding import _series

        original=compiled['actual']
        physical=case['physical_input']
        thermal=case['thermal']
        systems=case['systems']
        audit=systems['fitout_humidity_coupling']
        if not isinstance(original,epb_building.Building) or not isinstance(physical,epb_building.Building):
            raise ValueError('Chybí původní a konečný fyzický model úpravy vlhkosti.')
        if (digest(configuration.model_dump(mode='json'))!=compiled['configuration_sha256']
                or hashlib.sha256(physical.model_dump_json().encode()).hexdigest()!=thermal['input_sha256']):
            raise ValueError('Vlhkostní bilance patří jinému zadání nebo tepelnému výpočtu.')
        design=penb_fitout_humidity.feedback_zones(configuration)
        room_heat={}
        for zone in physical.zones:
            if zone.id in design:
                recipe=_recipe(zone.id,design[zone.id])
                port,=[p for p in penb_signed_room_heat.sources(zone.signed_room_system_heat) if p.source_recipe_sha256==recipe]
                room_heat[zone.id]=np.asarray([port.convective_w,port.radiant_w])
        if set(room_heat)!=set(design) or set(case['applied_recoveries_kwh'])!={z.id for z in original.zones}:
            raise ValueError('Tepelná zpětná vazba neodpovídá zónám výpočtu.')
        gains={zid:np.asarray(_series(values,zid)) for zid,values in case['applied_recoveries_kwh'].items()}
        solar=compiled.get('pipeline_solar_thermal')
        prepare,calculate=_operators(configuration,compiled['services'],role,
            solar_context=penb_solar_thermal_main.context(configuration,solar) if solar is not None and role=='actual' else None,
            reference_solar_system=penb_solar_shared_reference.selected(compiled) if role!='actual' else None)
        expected,identities=_with_ports(prepare(original,gains),design,role,room_heat)
        if expected.model_dump_json()!=physical.model_dump_json():
            raise ValueError('Konečný model mění tepelné vstupy mimo doložené toky úpravy vlhkosti a vratné zisky.')
        fresh=calculate(thermal)
        if digest(fresh)!=digest({key:value for key,value in systems.items() if key!='fitout_humidity_coupling'}):
            raise ValueError('Uložená energie úpravy vlhkosti se liší od nového přepočtu.')
        _,_,error_recoveries,error_room,supersaturated=_balance(fresh,gains,room_heat)
        iterations=case['recoverable_loss_iterations'];relaxation=audit['relaxation']
        if (max(error_room,error_recoveries)>=TOLERANCE_KWH or supersaturated or type(iterations) is not int
                or not 1<=iterations<=MAX_ITERATIONS or relaxation not in (1.,.5,.25,.125)
                or not math.isclose(case['maximum_recoverable_iteration_difference_kwh'],error_recoveries,abs_tol=1e-12,rel_tol=0.)
                or audit!=_audit(thermal,role,iterations,relaxation,error_room,identities,room_heat)):
            raise ValueError('Přepočet nepotvrdil ustálenou tepelnou a vlhkostní bilanci.')
        result.update(verified=True,source_book_recomputed=True,unchanged_non_gain_operands_verified=True,
            maximum_fixed_point_difference_kwh=max(error_room,error_recoveries))
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError) as error:
        result['reasons'].append(str(error))
    return result
