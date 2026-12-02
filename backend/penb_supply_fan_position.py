"""One actual SUP fan heat budget at32 or70, never both.

Printed32 names UP_HR while70 has no explicit location condition. This
opt-in physical source convention stays labelled for normative review;
the pre-existing downstream-only route is not silently changed.
"""
import math
from typing import Literal
from pydantic import model_validator
from .models import Model
from .penb_normative import Basis

METHOD='EN16798-source-owned-SUP-fan-one-position32-70-v1'


class Source(Model):
    method:Literal['EN16798-source-owned-SUP-fan-one-position32-70-v1']
    source_basis:Basis
    SUP_FAN_LOC:Literal['UP_HR','DOWN_HR']
    heat_boundary:Literal['source_declared_one_physical_fan_heat32_or70_not_twice_normative_review_required']
    interpretation_basis:Basis
    ground_bypass_boundary:Literal['source_declared_full_ground_performance_then_actual_mixing_before_same_upstream_fan'] | None=None
    ground_bypass_basis:Basis | None=None

    @model_validator(mode='after')
    def own_ground(self):
        if (self.ground_bypass_boundary is None)!=(self.ground_bypass_basis is None)or(self.SUP_FAN_LOC=='DOWN_HR'and self.ground_bypass_boundary is not None):
            raise ValueError('Společný zemní bypass potřebuje vlastní skutečný podklad právě u horního přívodního ventilátoru.')
        return self


def allocation(source,*,electricity_kwh,air_heat_fraction,flow_m3_h,rho_kg_m3,cp_kwh_kgk):
    nums=(electricity_kwh,air_heat_fraction,flow_m3_h,rho_kg_m3,cp_kwh_kgk)
    if not all(type(v)in(int,float)and math.isfinite(v)for v in nums)or min(electricity_kwh,flow_m3_h)<0 or not 0<=air_heat_fraction<=1 or min(rho_kg_m3,cp_kwh_kgk)<=0:
        raise ValueError('Poloha ventilátoru potřebuje vlastní skutečnou konečnou elektřinu, průtok a tepelný podíl.')
    heat=electricity_kwh*air_heat_fraction;capacity=flow_m3_h*rho_kg_m3*cp_kwh_kgk
    if heat and not capacity:raise ValueError('Bez vzduchu nelze předat skutečné teplo ventilátoru do proudu.')
    rise=heat/capacity if capacity else 0.
    if not math.isfinite(rise)or rise>30:raise ValueError('Skutečný nárůst teploty ventilátoru překročil doloženou implementační oblast0–30K.')
    upstream=source.SUP_FAN_LOC=='UP_HR'
    return dict(method=METHOD,SUP_FAN_LOC=source.SUP_FAN_LOC,
        actual_same_fan_electricity_kwh=electricity_kwh,actual_same_fan_air_heat_kwh=heat,
        upstream32_temperature_rise_k=rise if upstream else 0.,downstream70_temperature_rise_k=0. if upstream else rise,
        upstream32_heat_kwh=heat if upstream else 0.,downstream70_heat_kwh=0. if upstream else heat,
        heat_allocation_residual_kwh=0.,additional_purchased_electricity_kwh=0.,
        one_physical_position_interpretation_review_required=True)


def after_ground(source,receipt,*,ground,ground_source,outdoor_c,outdoor_x,required_upstream_c,
                 rho_kg_m3,flow_m3_h,cp_kwh_kgk):
    """Actual GND mixing and fan port, distinct from formal32b/c clipping."""
    rise=receipt['upstream32_temperature_rise_k'];requirements=[]
    before=ground['selected_upstream_temperature_c']if ground is not None else outdoor_c
    x=ground['selected_upstream_humidity_ratio_kg_kg']if ground is not None else outdoor_x
    formal=before+rise
    if ground is not None and ground_source.ground_preheat_control=='BYPASS':
        if source.ground_bypass_boundary is None:raise ValueError('Horní ventilátor a zemní bypass potřebují svůj společný skutečný zdroj.')
        full=ground['full_exchanger_temperature_c'];full_x=ground['full_exchanger_humidity_ratio_kg_kg']
        total=full+rise
        formal=min(required_upstream_c,total)if required_upstream_c>outdoor_c else max(required_upstream_c,total)
        delta=full-outdoor_c
        requested=(formal-outdoor_c-rise)/delta if delta else 0.
        fraction=min(1.,max(0.,requested))
        before=outdoor_c+fraction*delta;x=outdoor_x+fraction*(full_x-outdoor_x)
        actual=before+rise
        if not math.isclose(actual,formal,rel_tol=0.,abs_tol=1e-10):requirements.append('upstream_SUP_fan_ground_bypass_formal32_not_attained')
        ground=dict(ground,selected_upstream_temperature_c=before,selected_upstream_humidity_ratio_kg_kg=x,
            selected_exchanger_air_fraction=fraction,bypass_fraction=1.-fraction,
            actual_condensate_drain_kg_h=rho_kg_m3*flow_m3_h*(outdoor_x-x),
            signed_sensible_ground_heat_kwh=rho_kg_m3*flow_m3_h*cp_kwh_kgk*(before-outdoor_c),
            actual_ground_mixing_before_same_upstream_fan=True)
    after=before+rise
    if not -80<=after<=80:raise ValueError('Skutečný stav po horním ventilátoru je mimo teplotní oblast vzduchových metod.')
    receipt.update(actual_before_fan_temperature_c=before,actual_after_fan_temperature_c=after,
        formal_upstream32_temperature_c=formal,actual_upstream32_temperature_c=after,
        same_ground_heat_not_inferred_from_fan=True,requirements=requirements)
    if not flow_m3_h:
        for key in ('actual_before_fan_temperature_c','actual_after_fan_temperature_c','formal_upstream32_temperature_c','actual_upstream32_temperature_c'):receipt[key]=None
        receipt['no_airflow_fan_state_not_attained']=True
    return after,x,ground
