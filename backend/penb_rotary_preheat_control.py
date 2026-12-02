"""Literal AnnexD2 request and actual capacity-limited frost/core response.

Primary63 D2 uses ODApreh, not ODAfp. D1 selects the actual speed;
this module does not silently substitute a different D2 or ideal outlet.
It is a pure dependency component, not a public accepted source method.
"""
import math
from . import penb_m5_prescribed_energy as prescribed


def required34_all_outdoor(*,before_ODApreh_c,extract_HR_inlet_c,full_effectiveness,required_AHU_supply_c):
    """Primary37 34b–e at the explicitly all-outdoor f=1 boundary."""
    b=before_ODApreh_c;e=extract_HR_inlet_c;eta=full_effectiveness
    prescribed.finite(b,e,eta)
    if not 0<=eta<=1:raise ValueError('Vlastní34 potřebuje pasivní plnou účinnost před modulací.')
    if required_AHU_supply_c is not None:prescribed.finite(required_AHU_supply_c)
    full=eta*e+(1.-eta)*b
    if required_AHU_supply_c is None:value=full;derivative=eta;eq='34b'
    elif b<e and b<required_AHU_supply_c:
        value=min(required_AHU_supply_c,full);derivative=eta if full<=required_AHU_supply_c else 0.;eq='34c'
    elif b>e and b>required_AHU_supply_c:
        value=max(required_AHU_supply_c,full);derivative=eta if full>=required_AHU_supply_c else 0.;eq='34d'
    else:value=b;derivative=0.;eq='34e'
    return dict(method='printed34_all_outdoor_before_rotor_modulation',equation=eq,
        required_HR_supply_temperature_c=value,required_HR_derivative_by_return=derivative,
        full_temperature_effectiveness_before_modulation=eta,full_post_correction_capability_temperature_c=full,
        external_AHU_temperature_request_present=required_AHU_supply_c is not None,
        discarded_capability_probe_is_not_second_energy_input=True)


def actual_partials(*,before_ODApreh_c,extract_HR_inlet_c,required_HR_c,
        attained_frost_inlet_c,frost_request_partial,frost_return_partial,
        actual_temperature_effectiveness,branch):
    if branch not in('stopped','modulating_literal_D2','maximum','fixed_NO_CTRL'):
        raise ValueError('Rotační47/D2 potřebuje skutečnou vlastní větev řízení.')
    b=before_ODApreh_c;e=extract_HR_inlet_c;r=required_HR_c;f=attained_frost_inlet_c;eta=actual_temperature_effectiveness
    prescribed.finite(b,e,r,f,frost_request_partial,frost_return_partial,eta)
    if not 0<=eta<=1 or not 0<=frost_request_partial<=1:
        raise ValueError('Rotační skutečný47/D2 potřebuje pasivní účinnost a vlastní skutečnou citlivost tělesa.')
    delta=e-b;eta_request=(r-b)/delta if delta else 0.
    prescribed.finite(eta_request)
    eta_r=eta_e=0.
    if branch=='modulating_literal_D2':
        if not delta or not 0<eta_request<1:
            raise ValueError('Modulující D2 nemá vlastní reálnou vnitřní oblast; nulový rozdíl patří D2a.')
        budget=256*math.ulp(max(1.,abs(eta),abs(eta_request)))
        if abs(eta-eta_request)>budget:
            raise ValueError('Skutečný modulující D1 neodpovídá vlastní doslovné D2 před předehřevem.')
        eta_r=1./delta;eta_e=-eta_request/delta
    elif branch=='stopped'and eta!=0.:
        raise ValueError('Zastavený rotor nemá skrytý nenulový přenos.')
    actual=f+eta*(e-f)
    by_request=(1.-eta)*frost_request_partial+eta_r*(e-f)
    by_return=eta+(1.-eta)*frost_return_partial+eta_e*(e-f)
    prescribed.finite(actual,by_request,by_return,eta_r,eta_e)
    return dict(branch=branch,literal_D2_ODApreh_temperature_c=b,
        literal_D2_requested_temperature_effectiveness=eta_request,
        actual_after_frost_inlet_temperature_c=f,actual_core_temperature_c=actual,
        return_at_fixed_core_request=by_return,core_request_at_fixed_return=by_request,
        effectiveness_partial_by_request=eta_r,effectiveness_partial_by_return=eta_e,
        requested_minus_attained_core_temperature_k=r-actual,
        literal_D2_operand_not_silently_changed_to_frost_outlet=True,
        actual_outlet_not_replaced_by_ideal_request=True)
