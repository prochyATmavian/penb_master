"""Physical shared DHW tank in the existing Czech reference service method.

The actual aggregate storage switch is zero because MethodA owns that tank.
It is not evidence that the building has no tank. Retain its physical volume
and location while the existing reference calculation replaces technologies
and standing-loss parameters. No actual collector/rod enters the reference.
"""
import math
import numpy as np
from . import epb_building,penb_systems
from .penb_solar_thermal_main import digest


def configuration(actual,system,purpose):
    if purpose not in ('classification','requirement') or system.method_a_store is None:
        raise ValueError('Referenční fyzický zásobník vyžaduje vlastní účel a skutečně vybranou MethodA.')
    connections=system.project_connections
    fitout_owns_storage=bool(connections and connections.dhw_tank_is_fitout_storage)
    from .penb_future_fitout import reference_service
    ordinary_connected=connections is None or any(
        reference_service(actual.zones[zid],'dhw') is None for zid in connections.dhw)
    if (not actual.hot_water.enabled and not fitout_owns_storage
            or ordinary_connected and actual.hot_water.storage_l!=0):
        raise ValueError('Skutečný agregát musí být vypnutý, protože fyzický zásobník vlastní MethodA.')
    result=actual.model_copy(deep=True)
    product=system.method_a_store.layout.store
    volume=float(product.volumes().sum())
    if not fitout_owns_storage:
        result.hot_water.storage_l=volume
    return result,dict(purpose=purpose,physical_store_id=product.physical_store_id,
        physical_volume_l=volume,source_product_sha256=digest(product.model_dump(mode='json')),
        actual_aggregate_switch_l=0.,reference_physical_volume_is_not_actual_aggregate_switch=True,
        **(dict(separate_ordinary_storage_l=actual.hot_water.storage_l)
            if actual.hot_water.enabled and not ordinary_connected else {}),
        **(dict(reference_tank_loss_owner='future_fitout') if fitout_owns_storage else {}),
        reference_loss_formula='Unchanged existing penb_systems reference TV formula:7Wh/(L day) up to400L,5 above400L.',
        actual_collector_and_resistance_heaters_inherited=False,
        physical_water_boundary='direct domestic hot water withdrawal and cold-water replacement',
        actual_store_also_serves_heating=system.serve_heating,
        reference_storage_loss_assigned_to='dhw',
        combined_heating_storage_reference_treatment_verified=False if system.serve_heating else None,
        whole_reference_method_accepted=False)


def selected(compiled):
    from .penb_solar_thermal_hourly import System
    raw = compiled.get('pipeline_solar_thermal')
    system = None if raw is None else System.model_validate(raw)
    return system if system is not None and system.method_a_store is not None else None


def services(thermal,service_inputs,actual,system,purpose,*,calculate=penb_systems.calculate,**kwargs):
    from .penb_project_adapter import reference_service_flows

    c,audit=configuration(actual,system,purpose)
    if calculate is penb_systems.calculate:
        service_inputs = reference_service_flows(service_inputs)
    result=calculate(thermal,service_inputs,c,reference=True,reference_purpose=purpose,**kwargs)
    p=system.method_a_store
    if audit.get('reference_tank_loss_owner')=='future_fitout':
        from .penb_fitout_heat_water import reference_storage_volume

        future=result['fitout_heat_water_by_zone']
        losses={zid:future[zid]['dhw']['tank_loss_kwh'] for zid in system.project_connections.dhw
                if zid in future and 'dhw' in future[zid]}
        loss=math.fsum(losses.values())
        total_volume=reference_storage_volume(c)
        rate=7. if total_volume<=400. else 5.
        if not math.isclose(loss,audit['physical_volume_l']*rate*365/1000,rel_tol=1e-10,abs_tol=1e-8):
            raise ArithmeticError('Referenční odběry TV musejí společně zaúčtovat ztrátu jediného zásobníku.')
        audit.update(annual_reference_tank_loss_kwh=loss,reference_tank_loss_by_zone_kwh=losses,
            reference_total_dhw_storage_volume_l=total_volume,reference_storage_loss_wh_l_day=rate,
            recoverable_location=p.location,thermal_zone_id=p.thermal_zone_id,
            tank_recoverable_fraction=p.layout.store.recoverable_fraction,
            pipe_recoverable_fraction_unchanged=c.hot_water.recoverable_loss_fraction,
            original_tapping_and_pipe_loss_preserved=True)
        result['reference_physical_storage_audit']=audit
        return result
    ids=list(service_inputs['zones']);n=8760
    # Reuse the source method's prescribed reference standby loss, rather
    # than an actual MethodA loss, climate fit or independently recomputed U.
    loss=result['dhw_aggregate_loss_audit']['annual_tank_loss_kwh']/n
    shared_dhw = actual.hot_water.shared_detailed_scope
    from .penb_future_fitout import reference_service
    owners=np.array([reference_service(c.zones.get(z),'dhw') is None for z in ids])
    totals=np.array([math.fsum(service_inputs['zones'][z]['dhw_l']) if owner else 0.
                     for z,owner in zip(ids,owners)])
    shares=totals/totals.sum() if totals.sum()>0 else owners/owners.sum()
    for z,f in zip(ids,shares):
        result['recoverable_zone_kwh'][z]=(np.array(result['recoverable_zone_kwh'][z])-
            loss*c.hot_water.recoverable_loss_fraction*f).tolist()
    if p.location=='thermal_zone_air' and not (shared_dhw is not None and shared_dhw.solar_store is not None):
        if p.thermal_zone_id not in ids:raise ValueError('Fyzické umístění referenčního zásobníku odkazuje na neexistující zónu.')
        z=p.thermal_zone_id
        result['recoverable_zone_kwh'][z]=(np.array(result['recoverable_zone_kwh'][z])+
            loss*p.layout.store.recoverable_fraction).tolist()
    audit.update(annual_reference_tank_loss_kwh=loss*n,
        recoverable_location=p.location,thermal_zone_id=p.thermal_zone_id,
        tank_recoverable_fraction=p.layout.store.recoverable_fraction,
        pipe_recoverable_fraction_unchanged=c.hot_water.recoverable_loss_fraction,
        original_tapping_and_pipe_loss_preserved=True)
    result['reference_physical_storage_audit']=audit
    return result


def coupled_systems(case,service_inputs,actual,*,solar_system,is_reference,reference_purpose,progress=None):
    if not is_reference:raise ValueError('Tento adaptér patří pouze samostatné referenční budově.')
    from .penb_solar_shared_store import recoverable_case
    from .penb_assessment_calc import recovery_audit
    gains={z.id:np.zeros(8760) for z in case.zones}
    for iteration in range(14):
        if progress:progress(iteration)
        current=recoverable_case(case,gains,actual)
        thermal=epb_building.calculate(current,include_hourly=True)
        systems=services(thermal,service_inputs,actual,solar_system,reference_purpose)
        next_gains={z:np.array(systems['recoverable_zone_kwh'][z]) for z in gains}
        error=max(float(np.max(abs(next_gains[z]-gains[z]))) for z in gains)
        if error<1e-6:
            return dict(thermal=thermal,systems=systems,physical_input=current,
                internal_gain_recovery_audit=recovery_audit(case,current,gains),
                applied_recoveries_kwh={z:v.tolist() for z,v in gains.items()},
                recoverable_loss_iterations=iteration+1,maximum_recoverable_iteration_difference_kwh=error)
        gains=next_gains
    raise ArithmeticError('Referenční fyzický zásobník a místnost nedosáhly společné tepelné bilance.')
