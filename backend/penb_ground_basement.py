"""Explicit ISO 13370:2017 basement components, authored from reviewed clauses.

Steady heated/unheated/partly heated paths and their periodic coefficients
are available. The combined basement U is not a stand-alone wall U and must
not be assigned independently to every wall. No protected text is retained.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal
from pydantic import Field,model_validator
from .epb_ground import ISOSlab,hourly_resistance_audit,selected_hourly_resistance

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Basement(ISOSlab):
    method: Literal['ISO-13370:2017-basement']
    # A declared construction U, the ISO13370 equivalent thickness and the
    # ISO52016 hourly surface have different film-resistance contexts. Keep
    # them explicit, as for ISOSlab, instead of forcing .17 == 1/5.83.
    floor_u_exterior_surface_resistance_m2k_w: float | None = Field(default=None,ge=0,le=2)
    wall_u_exterior_surface_resistance_m2k_w: float | None = Field(default=None,ge=0,le=2)
    hourly_interior_surface_resistance_m2k_w: float | None = Field(default=None,gt=0,le=2)
    hourly_wall_interior_surface_resistance_m2k_w: float | None = Field(default=None,gt=0,le=2)
    floor_resistance_m2k_w: float = Field(ge=0,le=100)
    basement_depth_m: float = Field(ge=0,le=30)
    wall_resistance_m2k_w: float = Field(ge=0,le=100)
    wall_interior_surface_resistance_m2k_w: float = Field(gt=0,le=2)
    wall_exterior_surface_resistance_m2k_w: float = Field(ge=0,le=2)
    operation: Literal['heated','unheated','partly_heated']
    heated_floor_fraction: float | None = Field(default=None,gt=0,lt=1)
    ceiling_u_w_m2k: float | None = Field(default=None,gt=0,le=20)
    above_ground_wall_height_m: float | None = Field(default=None,ge=0,le=10)
    above_ground_wall_u_w_m2k: float | None = Field(default=None,gt=0,le=20)
    basement_volume_m3: float | None = Field(default=None,gt=0,le=1e7)
    basement_air_changes_h: float | None = Field(default=None,ge=0,le=50)
    ventilation_air_capacity_wh_m3k: float | None = Field(default=None,gt=0,le=1)

    @model_validator(mode='after')
    def operating_inputs(self):
        fields=['ceiling_u_w_m2k','above_ground_wall_height_m','above_ground_wall_u_w_m2k',
            'basement_volume_m3','basement_air_changes_h','ventilation_air_capacity_wh_m3k']
        if self.operation!='heated' and any(getattr(self,k) is None for k in fields):
            raise ValueError('Nevytápěná část suterénu vyžaduje výslovné U stropu a nadzemních stěn, výšku, objem a větrání.')
        if self.operation=='heated' and any(getattr(self,k) is not None for k in fields):
            raise ValueError('Parametry nevytápěného suterénu nejsou vstupem vytápěné větve.')
        if (self.operation=='partly_heated') != (self.heated_floor_fraction is not None):
            raise ValueError('Podíl vytápěné plochy se zadává výhradně pro částečně vytápěný suterén.')
        return self


def calculate(c:Basement):
    a,p,lam,z=c.area_m2,c.exposed_perimeter_m,c.ground_conductivity_w_mk,c.basement_depth_m
    b=2*a/p
    df=c.wall_thickness_m+lam*(c.interior_surface_resistance_m2k_w+c.floor_resistance_m2k_w+c.exterior_surface_resistance_m2k_w)
    dw=lam*(c.wall_interior_surface_resistance_m2k_w+c.wall_resistance_m2k_w+c.wall_exterior_surface_resistance_m2k_w)
    d=df+.5*z
    uf=2*lam/(math.pi*b+d)*math.log1p(math.pi*b/d) if d<b else lam/(.457*b+d)
    # §7.3.3 replaces df by dw in equation 16 only, not in the floor
    # equation, penetration depth or the periodic coefficients.
    wall_df=min(df,dw)
    uw=(2*lam/(math.pi*z)*(1+.5*wall_df/(wall_df+z))*math.log1p(z/dw)
        if z else 3*lam/(math.pi*dw))
    hf,hw=a*uf,z*p*uw
    h_heated=hf+hw+p*c.perimeter_bridge_w_mk
    u_heated=(hf+hw)/(a+z*p)
    h_unheated=None;u_unheated=None;unheated_path=None
    if c.operation!='heated':
        air=c.ventilation_air_capacity_wh_m3k*c.basement_air_changes_h*c.basement_volume_m3
        above=c.above_ground_wall_height_m*p*c.above_ground_wall_u_w_m2k
        out=hf+hw+above+air
        # §7.4 eq.19 excludes a separately modelled wall/floor bridge from
        # the series denominator; report it independently, never hide it.
        u_unheated=1/(1/c.ceiling_u_w_m2k+a/out)
        h_unheated=a*u_unheated+p*c.perimeter_bridge_w_mk
        unheated_path=dict(ceiling_w_k=a*c.ceiling_u_w_m2k,floor_ground_w_k=hf,
            wall_ground_w_k=hw,wall_outdoor_w_k=above,ventilation_w_k=air,outside_total_w_k=out)
    fraction=1. if c.operation=='heated' else 0. if c.operation=='unheated' else c.heated_floor_fraction
    h=fraction*h_heated+(1-fraction)*(h_unheated or 0)
    delta=c.periodic_penetration_depth_m
    hpi=a*lam/df*math.sqrt(2/((1+delta/df)**2+1))+z*p*lam/dw*math.sqrt(2/((1+delta/dw)**2+1))
    hpe=.37*p*lam*(math.exp(-z/delta)*math.log1p(delta/df)+2*(1-math.exp(-z/delta))*math.log1p(delta/dw))
    hpi_unheated=hpe_unheated=None
    if c.operation!='heated':
        ceiling=a*c.ceiling_u_w_m2k
        # H.10/H.11 explicitly use 0.33, independently of the declared
        # volumetric capacity in the steady equation 19.
        air_periodic=.33*c.basement_air_changes_h*c.basement_volume_m3
        sink=(a+z*p)*lam/delta+above+air_periodic
        hpi_unheated=1/(1/ceiling+1/sink)
        hpe_unheated=ceiling*(.37*p*lam*(2-math.exp(-z/delta))*math.log1p(delta/df)+above+air_periodic)/(sink+ceiling)
    effective_hpi=fraction*hpi+(1-fraction)*(hpi_unheated or 0)
    effective_hpe=fraction*hpe+(1-fraction)*(hpe_unheated or 0)
    monthly=[]
    for m in range(1,13):
        phase=2*math.pi*(m-c.minimum_temperature_month)/12
        steady=h*(c.internal_mean_c-c.external_mean_c)
        # Heated basement phase alpha=0, beta=1, verified visually in H.2.
        periodic_i=-effective_hpi*c.internal_amplitude_k*math.cos(phase)
        periodic_e=effective_hpe*c.external_amplitude_k*math.cos(phase-2*math.pi/12)
        harmonic=steady+periodic_i+periodic_e
        ti=c.internal_mean_c-c.internal_amplitude_k*math.cos(phase)
        te=c.external_mean_c-c.external_amplitude_k*math.cos(phase)
        if c.monthly_internal_temperatures_c is not None:
            ti=c.monthly_internal_temperatures_c[m-1];te=c.monthly_external_temperatures_c[m-1]
        periodic_i=-effective_hpi*(c.internal_mean_c-ti)
        periodic_e=effective_hpe*(c.external_mean_c-te)
        bridge=c.exposed_perimeter_m*c.perimeter_bridge_w_mk
        total=steady+bridge*((ti-te)-(c.internal_mean_c-c.external_mean_c))+periodic_i+periodic_e
        monthly.append(dict(month=m,steady_flow_w=steady,heat_flow_w=total,
            harmonic_c3_heat_flow_w=harmonic,internal_temperature_c=ti,external_monthly_c=te,
            internal_periodic_flow_w=periodic_i,external_periodic_flow_w=periodic_e))
    return dict(method=c.method,operation=c.operation,source_basis=c.source_basis.model_dump(),
        implementation_sha256=IMPLEMENTATION_SHA256,input_sha256=hashlib.sha256(c.model_dump_json().encode()).hexdigest(),
        characteristic_dimension_m=b,equivalent_floor_thickness_m=df,equivalent_wall_thickness_m=dw,
        wall_formula_floor_thickness_m=wall_df,basement_floor_u_w_m2k=uf,basement_wall_u_w_m2k=uw,
        heated_effective_u_w_m2k=u_heated,heated_steady_coefficient_w_k=h_heated,
        unheated_u_w_m2k=u_unheated,unheated_steady_coefficient_w_k=h_unheated,unheated_series_path=unheated_path,
        heated_floor_fraction=fraction,steady_coefficient_w_k=h,
        heated_internal_periodic_coefficient_w_k=hpi,heated_external_periodic_coefficient_w_k=hpe,
        unheated_internal_periodic_coefficient_w_k=hpi_unheated,unheated_external_periodic_coefficient_w_k=hpe_unheated,
        internal_periodic_coefficient_w_k=effective_hpi,external_periodic_coefficient_w_k=effective_hpe,
        periodic_penetration_depth_m=delta,monthly=monthly,
        monthly_periodic_available=True,monthly_flow_method='C.4',
        reviewed_clause_scope=['ISO 13370:2017 §7.3–7.5, C.2/C.3, F.1/F.2, H.1/H.2/H.7/H.8'],
        warnings=['Nadzemní stěny vytápěného suterénu se vyhodnocují samostatně.',
            'Součinitel celého suterénu nelze přidělit zvlášť každé stěně; hodinová vazba podporuje jednu fyzickou vytápěnou zónu s oddělenou podlahou a podzemními stěnami bez samostatného obvodového mostu.']+
            ([] if c.operation=='heated' else ['Periodická větev H.8 používá předepsanou kapacitu vzduchu 0,33 Wh/(m³K); ustálená větev používá výslovně zadanou hodnotu.']),
        independent_full_case_validated=False,full_czech_penb_validated=False,can_issue=False,energyplus_used=False)


def interior_resistance(c:Basement,role,*,hourly=False):
    if role not in ['floor','wall']:raise ValueError('Neznámý druh zemního prvku suterénu.')
    steady=c.interior_surface_resistance_m2k_w if role=='floor' else c.wall_interior_surface_resistance_m2k_w
    selected=c.hourly_interior_surface_resistance_m2k_w if role=='floor' else c.hourly_wall_interior_surface_resistance_m2k_w
    return selected if hourly and selected is not None else steady


def declared_exterior_resistance(c:Basement,role):
    if role not in ['floor','wall']:raise ValueError('Neznámý druh zemního prvku suterénu.')
    selected=c.floor_u_exterior_surface_resistance_m2k_w if role=='floor' else c.wall_u_exterior_surface_resistance_m2k_w
    soil=c.exterior_surface_resistance_m2k_w if role=='floor' else c.wall_exterior_surface_resistance_m2k_w
    return selected if selected is not None else soil


def element(c:Basement,role):
    """Heated physical floor/wall paths, split BEFORE assigning to surfaces.

    H.7 terms are additive by component; their sum reproduces the original
    whole basement. The combined U is never assigned independently to walls.
    """
    if c.operation!='heated' or c.perimeter_bridge_w_mk:
        raise ValueError('Hodinové prvky suterénu vyžadují vytápěnou fyzickou větev bez duplicitního samostatného obvodového mostu.')
    if role not in ['floor','wall']:raise ValueError('Chybí skutečný druh zemního prvku suterénu.')
    r=calculate(c);lam=c.ground_conductivity_w_mk;delta=c.periodic_penetration_depth_m
    df,dw,z=r['equivalent_floor_thickness_m'],r['equivalent_wall_thickness_m'],c.basement_depth_m
    area=c.area_m2 if role=='floor' else c.exposed_perimeter_m*z
    if area<=0:raise ValueError('Stěna suterénu vyžaduje kladnou podzemní hloubku.')
    u=r['basement_floor_u_w_m2k'] if role=='floor' else r['basement_wall_u_w_m2k']
    resistance=c.floor_resistance_m2k_w if role=='floor' else c.wall_resistance_m2k_w
    rsi=interior_resistance(c,role)
    hourly_rsi=interior_resistance(c,role,hourly=True)
    d=df if role=='floor' else dw
    hpi=area*lam/d*math.sqrt(2/((1+delta/d)**2+1))
    hpe=(.37*c.exposed_perimeter_m*lam*math.exp(-z/delta)*math.log1p(delta/df) if role=='floor' else
         .74*c.exposed_perimeter_m*lam*(1-math.exp(-z/delta))*math.log1p(delta/dw))
    virtual=1/u-rsi-resistance-.5/lam
    nodal=selected_hourly_resistance(c,physical_r=resistance,effective_r=1/u-rsi)
    if resistance<=0 or virtual<=0:raise ValueError('Hodinový suterén vyžaduje kladné fyzické i virtuální odpory bez náhradního ořezu.')
    months=[]
    for m in range(1,13):
        phase=2*math.pi*(m-c.minimum_temperature_month)/12
        ti=c.internal_mean_c-c.internal_amplitude_k*math.cos(phase)
        te=c.external_mean_c-c.external_amplitude_k*math.cos(phase)
        if c.monthly_internal_temperatures_c is not None:
            ti=c.monthly_internal_temperatures_c[m-1];te=c.monthly_external_temperatures_c[m-1]
        steady=area*u*(c.internal_mean_c-c.external_mean_c)
        qi=-hpi*(c.internal_mean_c-ti);qe=hpe*(c.external_mean_c-te)
        q=steady+qi+qe
        months.append(dict(month=m,heat_flow_w=q,steady_flow_w=steady,internal_periodic_flow_w=qi,external_periodic_flow_w=qe,
            virtual_temperature_c=ti-q/(area*u)))
    return dict(method='ISO-13370:2017-basement-element',role=role,area_m2=area,u_ground_w_m2k=u,
        nodal_floor_resistance_m2k_w=nodal,half_metre_ground_resistance_m2k_w=.5/lam,
        half_metre_ground_capacity_j_m2k=.5*c.ground_volumetric_capacity_j_m3k,
        virtual_layer_resistance_m2k_w=virtual,monthly=months,source_basis=c.source_basis.model_dump(mode='json'),
        hourly_resistance_audit=hourly_resistance_audit(u=u,interior_r=rsi,
            physical_r=resistance,ground_r=.5/lam,virtual_r=virtual,
            nodal_r=nodal,area=area,
            u_scope='approximate_basement_'+role+'_component_not_aggregate_F_scope',
            mapping=c.hourly_resistance_mapping,mapping_basis=c.hourly_interface_basis,
            hourly_interior_r=hourly_rsi),
        whole_basement_effective_u_w_m2k=r['heated_effective_u_w_m2k'],
        whole_basement_effective_u_area_m2=c.area_m2+c.exposed_perimeter_m*z,
        component_split_normative_mapping_verified=False,
        surface_resistance_audit=dict(steady_interior_m2k_w=interior_resistance(c,role),
            hourly_interior_m2k_w=hourly_rsi,eq20_F1_interior_m2k_w=rsi,
            declared_construction_exterior_m2k_w=declared_exterior_resistance(c,role),
            equivalent_soil_exterior_m2k_w=c.exterior_surface_resistance_m2k_w if role=='floor' else c.wall_exterior_surface_resistance_m2k_w),
        virtual_boundary_method='F.2-from-C.4',
        independent_full_case_validated=False,can_issue=False,warnings=[])
