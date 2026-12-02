"""Source-bound solar-store output on existing emission/generation headers.

EN15316-1 5.1.4/5.1.5,6.6/6.7: source priority is an authored plant
condition. The same downstream emitters retain their M2 pair; the next
producer receives only the residual. This is not a second store simulation
or a promise that a downstream CHP also charges this physical tank.
"""
from typing import Literal
import numpy as np
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_stratified_store15316 import Temperature

METHOD='EN15316-1-source-bound-solar-store-service-handoff-v1'


class PairedEmissionHeader(Model):
    source_basis: Basis
    temperature_basis: Basis
    required_supply_c: Temperature
    zone_ids: list[str] = Field(min_length=1,max_length=100)
    boundary: Literal['store_output_before_same_distribution_and_paired_emitters']

    @model_validator(mode='after')
    def unique(self):
        if len(set(self.zone_ids))!=len(self.zone_ids) or any(not z.strip() for z in self.zone_ids):
            raise ValueError('Párová solární hlavička potřebuje jedinečné skutečné zóny.')
        return self


class FollowingCHP(Model):
    source_basis: Basis
    system_id: str = Field(min_length=1,max_length=150)
    sequence: Literal['solar_store_then_CHP_then_installed_backup']
    boundary: Literal['downstream_residual_headers_no_CHP_charging_of_this_store']


class ServiceHandoff(Model):
    method: Literal['EN15316-1-source-bound-solar-store-service-handoff-v1']
    physical_store_id: str = Field(min_length=1,max_length=150)
    paired_emission_header: PairedEmissionHeader | None = Field(default=None,exclude_if=lambda v:v is None)
    following_chp: FollowingCHP | None = Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='after')
    def used(self):
        if self.paired_emission_header is None and self.following_chp is None:
            raise ValueError('Solární předání musí zvolit skutečnou navazující hlavičku nebo kogeneraci.')
        return self


def validate_store(system):
    h=system.service_handoff
    if h is None:return
    p=system.method_a_store
    if p is None or p.layout.store.physical_store_id!=h.physical_store_id:
        raise ValueError('Solární předání musí vlastnit právě tento jediný zásobník metody A.')
    if h.paired_emission_header is not None:
        ids=set(h.paired_emission_header.zone_ids)
        if not system.serve_heating or (system.project_connections is not None
                and not set(system.project_connections.heating)<=ids):
            raise ValueError('Solární vytápění musí vstupovat do doložených zón párové hlavičky.')
        if p.layout.heating_minimum_c+1e-9<h.paired_emission_header.required_supply_c:
            raise ValueError('Solární topný port nezaručuje doloženou potřebnou teplotu společné hlavičky emitorů.')
    if h.following_chp is not None and h.following_chp.system_id in p.available_fractions_hourly:
        raise ValueError('Navazující CHP nesmí současně vlastnit druhý nabíjecí rozpočet tohoto zásobníku.')


def validate(system,configuration,active_systems=None):
    validate_store(system)
    h=system.service_handoff
    if h is None:return False
    if h.paired_emission_header is not None:
        supplied=configuration.heating_emissions_by_zone or (
            {configuration.heating_emission.zone_id:configuration.heating_emission}
            if configuration.heating_emission is not None else {})
        if set(h.paired_emission_header.zone_ids)!=set(supplied):
            raise ValueError('Solární hlavička neodpovídá úplnému skutečnému párovému sdílení.')
    if active_systems is not None and h.following_chp is not None:
        chp=active_systems.chp.get('actual')
        if chp is None or chp.system_id!=h.following_chp.system_id:
            raise ValueError('Solární pořadí potřebuje právě doloženou navazující skutečnou kogeneraci.')
    return h.paired_emission_header is not None


def require_emission(system,configuration,active_systems):
    if not validate(system,configuration,active_systems):
        raise ValueError('Solární zásobník s párovým sdílením potřebuje doložené předání před stejné emitory a rozvod.')


def require_chp(system,configuration,active_systems):
    validate(system,configuration,active_systems)
    if system.service_handoff is None or system.service_handoff.following_chp is None:
        raise ValueError('Solární zásobník s odpadním teplem a CHP potřebuje doložené pořadí za zásobníkem.')


def receipt(system,zone_ids,before_heating,before_dhw,after_heating,after_dhw):
    """Reconcile header outputs independently of source fuel or efficiencies."""
    h=system.service_handoff
    if h is None:return None
    arrays=[np.asarray(v,dtype=float) for v in (before_heating,before_dhw,after_heating,after_dhw)]
    if (any(a.shape!=(len(zone_ids),8760) or not np.isfinite(a).all() for a in arrays)
            or any(np.any(a < -1e-10) for a in arrays)):
        raise ValueError('Solární předání potřebuje shodné konečné hodinové potřeby skutečných zón.')
    bh,bw,ah,aw=arrays
    if np.any(ah>bh+1e-8) or np.any(aw>bw+1e-8):
        raise ArithmeticError('Solární výstup překročil skutečnou navazující potřebu.')
    return dict(method=METHOD,design=h.model_dump(mode='json'),
        paired_emission_unchanged=h.paired_emission_header is not None,
        store_output_not_an_additional_room_gain=True,
        hourly=[dict(hour_of_year=k+1,
            heating_before_store_kwh=float(bh[:,k].sum()),dhw_before_store_kwh=float(bw[:,k].sum()),
            heating_from_store_kwh=float((bh[:,k]-ah[:,k]).sum()),dhw_from_store_kwh=float((bw[:,k]-aw[:,k]).sum()),
            residual_heating_kwh=float(ah[:,k].sum()),residual_dhw_kwh=float(aw[:,k].sum()))for k in range(8760)],
        before_other_AHU_heating_and_humidity_headers=True,
        downstream_CHP_not_a_second_store_charger=h.following_chp is not None)
