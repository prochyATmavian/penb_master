"""Selected supplied ČSN EN ISO 52000-1:2018 accounting, not a generator model.

Explicit carrier/service operands, chosen weights and assessment boundaries
are required. The current Czech PENB uses its legal nonrenewable factors;
informative ISO defaults never replace them. No production, storage, legal
export eligibility or whole-PENB acceptance is inferred by this component.
"""
import hashlib
from numbers import Real
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis

SOURCE_SHA256='6728771b1c1debdd781ab1f9283f3a2e50a6114db68b394de154d1acd31d9f2e'
CORRIGENDUM_SHA256='4850f58e149f944119b6670da30e6ebb5bfe27436502ee241b6c5940cad6d90c'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def source_review():
    return dict(standard='ČSN EN ISO 52000-1:2018 / ISO 52000-1:2017',catalogue_number='506178',
        source_sha256=SOURCE_SHA256,selected_clauses_read=True,full_text_read=False,
        clauses=['9.5 assessment boundary','9.6.1–9.6.2 equations2–3','11.6.2 equations19–38','11.6.3 equations39–40'],
        corrigendum=dict(catalogue_number='516448',edition='Oprava1:2023',source_sha256=CORRIGENDUM_SHA256,
            all_two_pages_read=True,equations_changed=False,corrected_entries=['3.2.6','3.2.7','3.3.13','3.4.4','3.6.10'],
            phrase_replacement_only='automatizace a regulace budovy → automatizace a řízení budovy'),
        national_policy='Current Czech law/CSN choices override informative Annex B defaults.',
        full_method_verified=False,can_issue=False)


def _values(value,n=None,*,name='energy'):
    raw=np.asarray(value)
    has_bool=(isinstance(value,(bool,np.bool_)) or
        isinstance(value,(list,tuple)) and any(isinstance(v,(bool,np.bool_)) for v in value))
    if raw.dtype.kind not in 'iuf' or has_bool:
        raise ValueError(name+': očekávají se skutečné číselné hodnoty, nikoli logické hodnoty nebo text.')
    a=np.asarray(value,dtype=float)
    if a.ndim==0 and n is not None:a=np.full(n,float(a))
    if a.ndim!=1 or not 1<=len(a)<=8760 or (n is not None and a.shape!=(n,)):
        raise ValueError(name+': časové řady musí mít shodnou nenulovou délku nejvýše8760.')
    if not np.isfinite(a).all() or np.any(a<0):
        raise ValueError(name+': hodnoty musí být konečné a nezáporné.')
    return a


def weighted_ledger(delivered,factors,*,exported=None,export_step_a_factors=None,
                    export_step_b_factors=None,k_exp=None):
    """Equations2/3/19/20/39; delivered includes required production inputs.

    Export dictionary keys identify explicitly separated carrier/destination
    streams, so grid and non-EPB destinations may use different B weights.
    A is retained at k_exp=0: callers must include corresponding upstream
    production resources in delivered. No annual netting of imports/exports.
    """
    if not isinstance(delivered,dict) or not delivered:raise ValueError('Chybí matice dodané energie.')
    if set(delivered)!=set(factors):raise ValueError('Faktory musí přesně pokrýt použité energonositele.')
    weighted={};n=None
    for carrier,uses in delivered.items():
        if not isinstance(uses,dict) or not uses:raise ValueError('Chybí účely energie pro energonositel.')
        weighted[carrier]={}
        for use,value in uses.items():
            a=_values(value,n,name=carrier+'/'+use)
            if n is None:n=len(a)
            f=_values(factors[carrier],n,name=carrier+' factor')
            with np.errstate(over='ignore',invalid='ignore'):product=a*f
            if not np.isfinite(product).all():raise ValueError('Vážená energie přesáhla konečný číselný rozsah.')
            weighted[carrier][use]=product
    with np.errstate(over='ignore',invalid='ignore'):
        gross=sum((sum(row.values()) for row in weighted.values()),np.zeros(n))
    step_a=np.zeros(n);step_ab=np.zeros(n)
    streams=exported or {}
    if streams:
        if (export_step_a_factors is None or export_step_b_factors is None
            or set(streams)!=set(export_step_a_factors) or set(streams)!=set(export_step_b_factors)):
            raise ValueError('Každý exportní tok vyžaduje vlastní doložený faktor kroku A i B.')
        if isinstance(k_exp,(bool,np.bool_)) or not isinstance(k_exp,Real) or not np.isfinite(k_exp) or not 0<=k_exp<=1:
            raise ValueError('Export vyžaduje výslovný konečný číselný faktor k_exp od0do1.')
        for stream,value in streams.items():
            e=_values(value,n,name=stream+' export')
            a=_values(export_step_a_factors[stream],n,name=stream+' A')
            b=_values(export_step_b_factors[stream],n,name=stream+' B')
            with np.errstate(over='ignore',invalid='ignore'):
                step_a+=e*a;step_ab+=e*(b-a)
    elif export_step_a_factors is not None or export_step_b_factors is not None or k_exp is not None:
        raise ValueError('Exportní volby bez výslovných exportních toků se nepoužijí.')
    with np.errstate(over='ignore',invalid='ignore'):
        credit=step_a+(k_exp*step_ab if streams else 0)
        series=dict(weighted_delivered_kwh=gross,weighted_export_step_a_kwh=step_a,
            weighted_export_step_ab_kwh=step_ab,weighted_exported_kwh=credit,weighted_net_kwh=gross-credit)
        annual={k:float(v.sum()) for k,v in series.items()}
    if any(not np.isfinite(v).all() for v in series.values()) or any(not np.isfinite(v) for v in annual.values()):
        raise ValueError('Energetická bilance přesáhla konečný číselný rozsah.')
    return dict(series=series,annual=annual,weighted_matrix=weighted,
        audit=dict(intervals=n,full8760hour_year=n==8760,export_stream_ids=list(streams),k_exp=k_exp,
            export_rule='A + k_exp * (B - A); includes assessment exports, not only grid exports.',
            delivered_and_exported_are_separate=True,production_resources_are_caller_input=True,
            national_factor_selection_inferred=False),
        source_review=source_review(),implementation_sha256=IMPLEMENTATION_SHA256,can_issue=False)


class ElectricityBalance(Model):
    method:Literal['ISO52000-1:2017-hourly-pv-wind-no-storage']
    source_basis:Basis
    weighting:Literal['nonrenewable_primary','renewable_primary','total_primary']
    epb_load_kwh:list[float]=Field(min_length=1,max_length=8760)
    non_epb_load_kwh:list[float]=Field(min_length=1,max_length=8760)
    production_kwh:list[float]=Field(min_length=1,max_length=8760)
    grid_delivered_factor:float|list[float]
    production_factor:float|list[float]
    export_grid_factor:float|list[float]
    export_non_epb_factor:float|list[float]
    k_exp:float=Field(ge=0,le=1)

    @model_validator(mode='before')
    @classmethod
    def numeric_operands(cls,raw):
        if not isinstance(raw,dict):return raw
        if isinstance(raw.get('k_exp'),(bool,np.bool_)):
            raise ValueError('k_exp musí být skutečné číslo, nikoli logická hodnota.')
        for key in ['epb_load_kwh','non_epb_load_kwh','production_kwh','grid_delivered_factor',
                    'production_factor','export_grid_factor','export_non_epb_factor']:
            if key in raw:
                value=raw[key]
                if isinstance(value,(bool,np.bool_)) or isinstance(value,list) and any(isinstance(v,(bool,np.bool_)) for v in value):
                    raise ValueError('Energetické operandy nesmějí obsahovat logické hodnoty.')
        return raw

    @model_validator(mode='after')
    def arrays(self):
        n=len(_values(self.epb_load_kwh))
        for key in ['non_epb_load_kwh','production_kwh','grid_delivered_factor','production_factor',
                    'export_grid_factor','export_non_epb_factor']:
            _values(getattr(self,key),n,name=key)
        return self


def calculate_electricity(c):
    load=_values(c.epb_load_kwh);n=len(load);other=_values(c.non_epb_load_kwh,n);prod=_values(c.production_kwh,n)
    own=np.minimum(load,prod);assessment=prod-own
    other_own=np.minimum(other,assessment);grid_export=assessment-other_own;grid_del=load-own
    weighted=weighted_ledger(dict(grid={'epb':grid_del},onsite_generation={'gross_generation':prod}),
        dict(grid=c.grid_delivered_factor,onsite_generation=c.production_factor),
        exported=dict(grid=grid_export,non_epb=other_own),
        export_step_a_factors=dict(grid=c.production_factor,non_epb=c.production_factor),
        export_step_b_factors=dict(grid=c.export_grid_factor,non_epb=c.export_non_epb_factor),k_exp=c.k_exp)
    physical=dict(production_kwh=prod,epb_self_use_kwh=own,assessment_export_kwh=assessment,
        non_epb_self_use_kwh=other_own,grid_export_kwh=grid_export,grid_delivered_kwh=grid_del)
    error=max(float(np.max(abs(prod-own-other_own-grid_export))),float(np.max(abs(load-own-grid_del))))
    if error>1e-9:raise ArithmeticError('Neuzavřená hodinová bilance elektřiny.')
    series={**physical,**weighted['series']}
    with np.errstate(over='ignore',invalid='ignore'):totals={k:float(v.sum()) for k,v in series.items()}
    if any(not np.isfinite(v) for v in totals.values()):raise ValueError('Součet elektřiny přesáhl konečný číselný rozsah.')
    return dict(method=c.method,weighting=c.weighting,source_basis=c.source_basis.model_dump(mode='json'),
        series={k:v.tolist() for k,v in series.items()},annual=totals,
        maximum_balance_error_kwh=error,matching_factor=1.,interval_hours=1,
        intervals=n,full8760hour_year=n==8760,source_review=source_review(),can_issue=False,
        production_model_used=False,storage_model_used=False,legal_export_eligibility_verified=False,
        scope='Explicit hourly PV/wind production operands, EPB priority and two-step weighted assessment exports; not CHP, storage, production prediction or national export eligibility.')


def irradiation_from_mean_irradiance(irradiance_w_m2,interval_h):
    if isinstance(interval_h,(bool,np.bool_)) or not isinstance(interval_h,Real) or not np.isfinite(interval_h) or interval_h<=0:
        raise ValueError('Průměrné záření vyžaduje kladný explicitní interval v hodinách.')
    raw=[irradiance_w_m2] if np.asarray(irradiance_w_m2).ndim==0 else irradiance_w_m2
    a=_values(raw,name='mean irradiance W/m2')
    with np.errstate(over='ignore',invalid='ignore'):energy=a*interval_h
    if not np.isfinite(energy).all():raise ValueError('Dávka ozáření přesáhla konečný číselný rozsah.')
    return dict(irradiation_wh_m2=energy.tolist(),interval_hours=float(interval_h),
        input_quantity='interval_mean_solar_irradiance_W_m2',output_quantity='solar_irradiation_Wh_m2',
        corrigendum_catalogue_number='516448',equations_changed_by_corrigendum=False)
