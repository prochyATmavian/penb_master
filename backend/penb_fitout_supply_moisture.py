"""Source-bound passive moisture recovery ahead of a local room device."""
from dataclasses import dataclass
import math

from .penb_future_fitout import MoistureSupplyProfile
from .penb_climate import EXPECTED_SHA256
from .penb_moisture import humidity_ratio
from .penb_pipeline_document_inputs import digest


@dataclass(frozen=True)
class Supply:
    zone_id: str
    profile: MoistureSupplyProfile
    effectiveness: list[float]
    audit: dict


def sensible_boundary(configuration,zid,role):
    use=configuration.zones[zid]
    if role=='actual':
        return use.ventilation_supply_profile,use.passive_balanced_heat_recovery is not None
    sensible=(configuration.reference_ventilation_supply_profiles or {}).get(role,{}).get(zid)
    predicted=zid in (configuration.reference_passive_balanced_heat_recovery or {}).get(role,{})
    return sensible,predicted


def bind(configuration,zid,spec,zone,thermal,role):
    profile=spec.ventilation_moisture.get(role)
    if profile is None:
        raise ValueError(f'{zid}: chybí vlastní vlhkostní profil nuceného přívodu pro roli {role}.')
    profile=MoistureSupplyProfile.model_validate(profile.model_dump(mode='json'))
    if profile.outdoor_climate_sha256!=EXPECTED_SHA256:
        raise ValueError(f'{zid}: vlhkostní profil neodpovídá právě použitému hodinovému klimatu MPO.')
    reference_application=profile.reference_parameter_application() if role!='actual' else None
    flow=zone['mechanical_flow_m3_h']
    if (len(flow)!=8760 or len(zone['outdoor_flow_m3_h'])!=8760 or any(
            abs(q-p)>1e-8 or abs(q-total)>1e-8
            for q,p,total in zip(flow,profile.eligible_flow_m3_h,zone['outdoor_flow_m3_h']))):
        raise ValueError(f'{zid}: vlhkostní průtok neodpovídá vykázanému vyváženému nucenému přívodu.')
    sensible,predicted=sensible_boundary(configuration,zid,role)
    if sensible is not None:
        temperature=sensible.supply_temperature_c
    elif predicted:
        temperature=[hour['zones'][zid].get('passive_supply_temperature_c') for hour in thermal['hourly']]
    else:
        raise ValueError(f'{zid}: vlhkostní přívod vyžaduje doloženou hodinovou teplotu přívodu i v tepelné bilanci.')
    if any(q>0 and (actual is None or not math.isclose(declared,actual,abs_tol=1e-7,rel_tol=0.))
           for q,declared,actual in zip(flow,profile.final_supply_temperature_c,temperature,strict=True)):
        raise ValueError(f'{zid}: teplota přívodu vlhkostního profilu nesouhlasí s teplotou v tepelné bilanci.')
    effectiveness=profile.operating_effectiveness
    if effectiveness is None:
        effectiveness=[profile.nominal_effectiveness*factor for factor in profile.hourly_correction_product]
    return Supply(zid,profile,effectiveness,dict(role=role,method=profile.method,
        nominal_effectiveness=profile.nominal_effectiveness,source_basis=profile.source_basis.model_dump(mode='json'),
        statutory_reference_effectiveness=.20 if reference_application is not None else None,
        reference_parameter_application=reference_application,
        outdoor_climate_sha256=profile.outdoor_climate_sha256,
        profile_sha256=digest(profile.model_dump(mode='json')),mechanical_flow_m3=math.fsum(flow),
        recovered_from_previous_room_extract=True,fan_energy_remains_in_ventilation=True))


def recovered_transfer(supply,k,previous_room_x,outdoor_x,density):
    """Eq. 44 adds a water transfer to the outdoor stream, with no added air."""
    profile=supply.profile
    flow=profile.eligible_flow_m3_h[k]
    if not flow:
        return 0.
    transfer=supply.effectiveness[k]*(previous_room_x-outdoor_x)
    supply_x=outdoor_x+transfer
    exhaust_x=previous_room_x-transfer
    points=((supply_x,profile.core_supply_outlet_c[k]),
            (exhaust_x,profile.core_extract_outlet_c[k]),(supply_x,profile.final_supply_temperature_c[k]))
    if any(x>humidity_ratio(temperature,100.,101325.)+1e-12 for x,temperature in points):
        raise ValueError(f'{supply.zone_id}: v hodině {k+1} přívod nebo odvod překračuje sytost; je nutná bilance kondenzace nebo námrazy.')
    if supply.effectiveness[k]>0 and min(profile.core_supply_outlet_c[k],profile.core_extract_outlet_c[k])<0:
        raise ValueError(f'{supply.zone_id}: pro přenos vlhkosti v hodině {k+1} při teplotě výstupu pod bodem mrazu doložte model námrazy.')
    return density*flow*transfer
