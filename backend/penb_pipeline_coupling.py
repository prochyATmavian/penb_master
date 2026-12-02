"""Same fixed-point gain operator with selected cooling as a source port."""
import numpy as np
import math
import hashlib
from . import epb_building,penb_internal_gains,penb_pipeline_services

def coupled_systems(case,services,configuration,*,is_reference=False,reference_purpose=None,progress=None,cooling=None):
    origin=None
    if cooling is not None:
        from . import penb_pipeline_technologies as tech
        original_sha=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
        if (cooling.role!=(reference_purpose if is_reference else 'actual') or
                cooling.physical_input_sha256!=original_sha or cooling.services_sha256!=tech.network.digest(services)):
            raise ValueError('Původní chladicí profil není svázaný s původním modelem, službami a rolí.')
        origin=dict(source_profile_sha256=tech.network.digest(cooling.model_dump(mode='json')),
            original_physical_input_sha256=original_sha,services_sha256=cooling.services_sha256)
    original=case;gains={z.id:np.zeros(8760) for z in case.zones}
    for iteration in range(14):
        if progress:progress(iteration)
        raw=original.model_dump(mode='json')
        for z in raw['zones']:
            for n,h in enumerate(z['hours']):
                recovered=float(gains[z['id']][(n-744)%8760])*1000
                if configuration.pv.thermal_preheater is not None and recovered<0:
                    from .penb_thermal_store_acceptance import signed_gain_fraction
                    h['internal_convective_fraction']=signed_gain_fraction(h['internal_gains_w'],
                        h['internal_convective_fraction'],recovered,z['internal_convective_fraction'])
                elif h['internal_convective_fraction'] is not None:
                    h['internal_convective_fraction']=penb_internal_gains.with_recoverable(
                        h['internal_gains_w'],h['internal_convective_fraction'],recovered)
                h['internal_gains_w']+=recovered
        current=epb_building.Building.model_validate(raw)
        thermal=epb_building.calculate(current,include_hourly=True)
        current_profile=cooling
        if cooling is not None:
            raw_profile=cooling.model_dump(mode='json')
            raw_profile['physical_input_sha256']=hashlib.sha256(current.model_dump_json().encode()).hexdigest()
            current_profile=tech.AnnualCooling.model_validate(raw_profile)
        systems=penb_pipeline_services.calculate(thermal,services,configuration,case=current,cooling=current_profile,reference=is_reference,reference_purpose=reference_purpose)
        if cooling is not None:systems['selected_cooling_fixed_point_binding']=dict(origin,
            current_physical_input_sha256=current_profile.physical_input_sha256,
            rebinding='Only server-derived internal-gain physical input hash; all declared operation/source operands unchanged.')
        next_gains={z:np.array(systems['recoverable_zone_kwh'][z]) for z in gains}
        error=max(float(np.max(abs(next_gains[z]-gains[z]))) for z in gains)
        if error<1e-6:
            mix_audit={z.id:dict(method=penb_internal_gains.METHOD,
                recoverable_convective_fraction=.4 if any(h.internal_convective_fraction is not None for h in original.zones[i].hours) else z.internal_convective_fraction,
                explicit_base_mix=any(h.internal_convective_fraction is not None for h in original.zones[i].hours),
                annual_added_recoverable_heat_kwh=float(gains[z.id].sum()),
                annual_final_convective_heat_kwh=math.fsum(h.internal_gains_w*(
                    z.internal_convective_fraction if h.internal_convective_fraction is None else h.internal_convective_fraction)
                    for h in z.hours[744:])/1000,
                annual_final_radiant_heat_kwh=math.fsum(h.internal_gains_w*(1-(
                    z.internal_convective_fraction if h.internal_convective_fraction is None else h.internal_convective_fraction))
                    for h in z.hours[744:])/1000,
                physical_hourly_input_contains_final_mixture=True,
                recoverable_heat_amount_and_iteration_unchanged=True,
                full_normative_validation=False) for i,z in enumerate(current.zones)}
            return dict(thermal=thermal,systems=systems,physical_input=current,
                internal_gain_recovery_audit=mix_audit,
                applied_recoveries_kwh={z:values.tolist() for z,values in gains.items()},
                recoverable_loss_iterations=iteration+1,maximum_recoverable_iteration_difference_kwh=error)
        gains=next_gains
    raise ArithmeticError('Vazba vratných ztrát soustav se neustálila; výsledný dokument se nesmí vydávat za uzavřený výpočet.')

