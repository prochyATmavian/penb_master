"""Bind a converged service-to-room heat transformation to its base model.

Only the two hourly internal-gain operands may change. The current source
book is recalculated from the same thermal rows/services; a caller's saved
PASS, acceptance flag or replacement physical-input hash has no authority.
This verifies composition, not the individual source's normative method.
"""
from copy import deepcopy
import hashlib
import json
import math
from numbers import Real

from .epb_building import Building

METHOD='exact-current-service-room-recovery-binding-v1'


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _series(value,label):
    if not isinstance(value,(list,tuple)) or len(value)!=8760:
        raise ValueError(label+' requires exactly8760 source hours.')
    if any(isinstance(x,bool) or not isinstance(x,Real) or not math.isfinite(float(x)) for x in value):
        raise ValueError(label+' contains an invalid signed heat value.')
    return value


def evaluate(configuration,compiled,case,*,reference=False,purpose=None):
    """Reproduce the allowed transformation without running a thermal solver."""
    role=purpose if reference else 'actual'
    if role in (set(compiled.get('pipeline_active_systems',{}).get('ahu',{})) |
                set(compiled.get('pipeline_active_systems',{}).get('chp',{}))):
        from . import penb_active_acceptance
        return penb_active_acceptance.evaluate(configuration,compiled,case,reference=reference,purpose=purpose)
    from .penb_fitout_humidity import feedback_zones
    if feedback_zones(configuration):
        from . import penb_fitout_humidity_coupling
        return penb_fitout_humidity_coupling.review(configuration,compiled,case,role)
    from . import penb_systems,penb_internal_gains
    result=dict(method=METHOD,verified=False,identity=False,source_book_recomputed=False,
        unchanged_non_gain_operands_verified=False,scope='hourly_service_heat_into_existing_internal_gain_ports',
        source_methods_accepted=False,whole_PENB_accepted=False,can_issue=False,reasons=[])
    try:
        base=compiled.get('actual')
        physical=case.get('physical_input')
        if not isinstance(base,Building) or not isinstance(physical,Building):
            raise ValueError('Both original and final current typed physical inputs are required.')
        base=Building.model_validate(base.model_dump(mode='python'))
        physical=Building.model_validate(physical.model_dump(mode='python'))
        original=base.model_dump(mode='json');final=physical.model_dump(mode='json')
        identity=original==final
        if digest(configuration.model_dump(mode='json'))!=compiled.get('configuration_sha256'):
            raise ValueError('The service heat correction is not bound to the current configuration.')
        if hashlib.sha256(physical.model_dump_json().encode()).hexdigest()!=case.get('thermal',{}).get('input_sha256'):
            raise ValueError('The thermal result belongs to a different final physical input.')
        ids={z.id for z in base.zones}
        applied=case.get('applied_recoveries_kwh')
        if not isinstance(applied,dict) or set(applied)!=ids:
            raise ValueError('The exact applied recovery must cover every current zone once.')
        applied={z:_series(v,'Applied room heat '+z) for z,v in applied.items()}
        system=case.get('systems')
        if not isinstance(system,dict):raise ValueError('The current service book is missing.')
        services=compiled.get('services')
        if not isinstance(services,dict):raise ValueError('The original current services are missing.')
        if 'services' in case and digest(case['services'])!=digest(services):
            raise ValueError('The result changed the original service boundary.')
        role=purpose if reference else 'actual'
        from . import penb_solar_shared_reference
        reference_store = penb_solar_shared_reference.selected(compiled) if reference else None
        solar_recovery = None
        if not reference and (solar := compiled.get('pipeline_solar_thermal')) is not None:
            from . import penb_solar_thermal_main, penb_solar_thermal_services
            context = penb_solar_thermal_main.context(configuration, solar)
            solar_recovery = penb_solar_thermal_main.room_recovery_case
            fresh = penb_solar_thermal_services.calculate(case['thermal'], services, configuration, solar_context=context)
        elif reference_store is not None:
            fresh = penb_solar_shared_reference.services(case['thermal'], services, configuration, reference_store, purpose)
        elif role in compiled.get('pipeline_cooling_profiles',{}) or any(
                compiled.get('pipeline_active_systems',{}).get(k) for k in ('local_generation','cold_storage','local_generation_network')):
            from . import penb_pipeline_services
            fresh=penb_pipeline_services.recalculate_bound(configuration,compiled,case,reference=reference,purpose=purpose)
        else:
            if reference:
                from .penb_project_adapter import reference_service_flows
                services = reference_service_flows(services)
            fresh=penb_systems.calculate(case['thermal'],services,configuration,
                reference=reference,reference_purpose=purpose)
        fresh_sha256 = digest(fresh)
        if fresh_sha256!=digest(system):
            raise ValueError('The supplied service book differs from a fresh current calculation.')
        current=fresh.get('recoverable_zone_kwh')
        if not isinstance(current,dict) or set(current)!=ids:
            raise ValueError('The current source heat must cover exactly the same zones.')
        maximum=0.
        for zid in ids:
            values=_series(current[zid],'Current source heat '+zid)
            maximum=max(maximum,max(abs(float(a)-float(b)) for a,b in zip(values,applied[zid])))
        if maximum>=1e-6:
            raise ValueError('The last applied room heat and recalculated source book are not converged.')
        reported=case.get('maximum_recoverable_iteration_difference_kwh')
        if (isinstance(reported,bool) or not isinstance(reported,Real) or not math.isfinite(reported)
                or reported<0 or reported>=1e-6 or abs(reported-maximum)>1e-12):
            raise ValueError('The declared convergence error does not reproduce the current source rows.')
        iterations=case.get('recoverable_loss_iterations')
        if type(iterations) is not int or not 1<=iterations<=14:
            raise ValueError('The declared iteration count is invalid.')
        if solar_recovery is not None:
            expected = solar_recovery(base, applied, configuration, context['system']).model_dump(mode='json')
        else:
            expected=deepcopy(original)
            for zone in expected['zones']:
                if len(zone['hours'])!=9504:
                    raise ValueError('The base physical model requires744warmup plus8760reporting hours.')
                for n,h in enumerate(zone['hours']):
                    recovered=float(applied[zone['id']][(n-744)%8760])*1000
                    if recovered<0:
                        if not reference and compiled.get('pipeline_active_systems',{}).get('cold_storage'):
                            from . import penb_local_cold_main
                            h['internal_convective_fraction']=penb_local_cold_main.recovery_fraction(h['internal_gains_w'],
                                h['internal_convective_fraction'],recovered,zone['internal_convective_fraction'])
                        elif reference or configuration.pv.thermal_preheater is None:
                            raise ValueError('A signed thermal sink requires its separately accepted actual source method.')
                        else:
                            from .penb_thermal_store_acceptance import signed_gain_fraction
                            h['internal_convective_fraction']=signed_gain_fraction(h['internal_gains_w'],
                                h['internal_convective_fraction'],recovered,zone['internal_convective_fraction'])
                    elif not reference and (compiled.get('pipeline_active_systems',{}).get('local_generation') or compiled.get('pipeline_active_systems',{}).get('cold_storage')):
                        from . import penb_local_cold_main
                        h['internal_convective_fraction']=penb_local_cold_main.recovery_fraction(h['internal_gains_w'],
                            h['internal_convective_fraction'],recovered,zone['internal_convective_fraction'])
                    elif h['internal_convective_fraction'] is not None:
                        h['internal_convective_fraction']=penb_internal_gains.with_recoverable(
                            h['internal_gains_w'],h['internal_convective_fraction'],recovered)
                    h['internal_gains_w']+=recovered
            expected=Building.model_validate(expected).model_dump(mode='json')
        if expected!=final:
            raise ValueError('Final physical input contains a change outside the exact source-derived internal-gain transformation.')
        result.update(verified=True,identity=identity,source_book_recomputed=True,
            unchanged_non_gain_operands_verified=True,
            base_input_sha256=digest(original),final_input_sha256=digest(final),
            applied_recoveries_sha256=digest(applied),source_book_sha256=fresh_sha256,
            maximum_fixed_point_difference_kwh=maximum,
            annual_applied_heat_kwh={z:math.fsum(v) for z,v in applied.items()})
    except (ValueError,KeyError,TypeError,AttributeError,ArithmeticError) as error:
        result['reasons'].append(str(error))
    return result
