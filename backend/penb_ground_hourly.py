"""Explicit physical-layer alternative for a bounded ISO13370 hourly interface.

ISO52016-1 6.5.6.3.1/6.5.7.3 and7.3 provide a declared alternative route with
the7.2 verification/reporting requirements. For this explicit ground choice
the prescribed physical-to-nodal mapping is NOT selected (A.10: NO).
The per-face H.7/C.4 allocation and virtual boundaries below are an authored
modelling alternative, not a claim that AnnexF literally prescribes a unique
whole-basement-to-face allocation. This does not change the literal default.
Uf/Uw/H and whole C4 stay source-derived; no vendor coefficient enters here.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal

from pydantic import Field
from .models import Model
from .penb_normative import Basis

METHOD = 'ISO13370-C4-F2-physical-component-alternative-1'
SOURCE_CLAUSES = ['ISO52016-1:2017 6.5.6.3.1,6.5.7.3,7.2,7.3',
                  'ISO13370:2017 7.1,7.3,7.6,C.4,F.1,F.2,H.7']
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Selection(Model):
    method: Literal['ISO13370-C4-F2-physical-component-alternative-1']
    source_basis: Basis


class Face(Model):
    id: str = Field(min_length=1,max_length=100)
    ground_role: Literal['floor','wall']
    area_m2: float = Field(gt=0,le=1e6)
    resistance_m2k_w: float = Field(gt=0,le=100)
    capacity_j_m2k: float = Field(ge=0,le=1e8)
    mass_class: Literal['I','E','IE','D','M']
    hci_w_m2k: float = Field(gt=0,le=1000)
    hri_w_m2k: float = Field(ge=0,le=1000)


def _digest(value):
    import json
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def method_disclosure():
    """Fresh audit-only declaration; no input approval or numerical selector.

    The independent acceptance layer binds the preserved7.2 report and the
    actual source/model context. Merely emitting this description cannot
    accept a method, waive a missing physical property or issue a PENB.
    """
    return dict(method=METHOD,classification='explicit_ground_modelling_alternative',
        prescribed_ground_physical_to_nodal_mapping_selected=False,
        A10_ground_physical_to_nodal_choice='NO',
        A10_scope='Ground elements using this explicit selection only; other model choices are unaffected.',
        alternative_route_clauses=['ISO52016-1:2017 6.5.6.3.1','ISO52016-1:2017 6.5.7.3','ISO52016-1:2017 7.3 and A.10'],
        source_equations_preserved=['ISO13370:2017 7.3 Eq15/16/17/18 static basement terms',
            'ISO13370:2017 H.7 additive periodic coefficients','ISO13370:2017 C.4 whole monthly heat flow'],
        authored_mapping=dict(
            component_flow='Phi_j=A_j*U_j*(Ti_annual-Te_annual)-Hpi_j*(Ti_annual-Ti_m)+Hpe_j*(Te_annual-Te_m)',
            virtual_boundary='Tvirtual_j=Ti_m-Phi_j/(A_j*U_j)',
            virtual_resistance='Rv_j=1/U_j-Rsi_static_j-Rphysical_j-0.5/lambda',
            nodes='Physical constructionR and its declared mass distribution; one0.5m-soil storage per selected physical ground face; virtual layer has zero storage.',
            roles='Af is the actual floor area; Aw=z*P is the buried-wall area; Ag=Af+Aw is aggregate reporting only.',
            coupling='Approximate coupled Uf/Uw and additive H.7 terms are assigned to the two physical roles; no extra aggregate ground path is created.'),
        literal_whole_basement_Annex_F_allocation_claimed=False,
        validation_contract=dict(required_standard_report='ISO52016-1:2017 7.2, with deviations disclosed per7.3',
            independent_standard_report_binding_required=True,
            six_outdoor_cases_do_not_numerically_exercise_this_ground_branch=True,
            ground_oracles='Independent whole-H/C4 equations, physical R/C inventory and independent circuit energy/storage checks.',
            additional_mandatory_CSN_ground_tolerance_invented=False,
            vendor_parity_is_not_a_normative_acceptance_requirement=True),
        physical_property_definitions_and_source_bindings_required=True,
        missing_ISO13789_reading_not_misrepresented_as_literal_mapping_verification=True,
        national_default_or_global_acceptance_changed=False,
        declaration_is_not_an_approval_flag=True,can_issue=False)


def node_parameters(physical_r, ground_r, construction_capacity, soil_capacity, mass_class):
    """Per-area physical 3+2 node circuit; no effectiveR in physical layers."""
    if any(not math.isfinite(v) or v<0 for v in [physical_r,ground_r,construction_capacity,soil_capacity]) or physical_r<=0 or ground_r<=0:
        raise ValueError('Ground node parameters require positive physical/soil R and nonnegative finite capacities.')
    weights={'I':(0.,0.,1.),'E':(1.,0.,0.),'IE':(.5,0.,.5),'D':(.25,.5,.25),'M':(0.,1.,0.)}
    if mass_class not in weights:raise ValueError('Unsupported ground construction mass class.')
    links=[2/ground_r,1/(physical_r/4+ground_r/2),2/physical_r,4/physical_r]
    capacities=[0.,soil_capacity,*[construction_capacity*w for w in weights[mass_class]]]
    return dict(inter_node_conductance_w_m2k=links,node_capacity_j_m2k=capacities,
        physical_construction_capacity_j_m2k=math.fsum(capacities[2:]),
        soil_capacity_j_m2k=capacities[1],virtual_capacity_j_m2k=capacities[0],
        series_layer_resistance_m2k_w=math.fsum(1/h for h in links))


def _faces(surfaces):
    result=[]
    for surface in surfaces:
        if isinstance(surface,Face):result.append(surface);continue
        raw=surface.model_dump(mode='json') if hasattr(surface,'model_dump') else dict(surface)
        if raw.get('boundary')!='ground':continue
        if raw.get('kind')!='opaque' or raw.get('window_solar_transmittance',0)!=0:
            raise ValueError('The selected ground alternative has no glazed/solar ground path.')
        result.append(Face.model_validate({k:raw[k] for k in Face.model_fields}))
    if not result or len({f.id for f in result})!=len(result):
        raise ValueError('A ground physical face must occur exactly once.')
    return result


def build(ground,surfaces,selection,*,zone_id):
    """Build both numerical operand sets and their fresh source/model audit.

    ``elements`` matches existing ground kernel operands. This function reads
    current physical surfaces, so references must call it after rebuilding R,
    capacities and U, never inherit the actual building's virtual boundary.
    """
    from . import epb_ground,penb_ground_basement
    selection=Selection.model_validate(selection)
    faces=_faces(surfaces)
    if not isinstance(zone_id,str) or not zone_id:raise ValueError('Ground interface requires its actual zone ID.')
    if not isinstance(ground,epb_ground.ISOSlab):raise ValueError('The alternative requires a typed current ISO13370 slab or basement.')
    if ground.perimeter_bridge_w_mk or ground.edge_insulation:
        raise ValueError('This selected interface excludes a separate perimeter psi and edge insulation; ordinary zone deltaU is independent.')
    if ground.hourly_resistance_mapping not in (None,'physical_layers_annex_f'):
        raise ValueError('Conflicting literal-effective and physical-alternative resistance selections.')
    basement=isinstance(ground,penb_ground_basement.Basement)
    if basement and ground.operation!='heated':raise ValueError('This alternative covers only fully heated basements.')
    static=penb_ground_basement.calculate(ground) if basement else epb_ground.calculate(ground)
    targets={'floor':ground.area_m2}
    if basement and ground.basement_depth_m>0:targets['wall']=ground.exposed_perimeter_m*ground.basement_depth_m
    if set(f.ground_role for f in faces)!=set(targets):raise ValueError('Floor/wall inventory differs from the one physical ground group.')
    if any(not math.isclose(math.fsum(f.area_m2 for f in faces if f.ground_role==role),area,rel_tol=0,abs_tol=1e-7) for role,area in targets.items()):
        raise ValueError('Ground face areas do not match Af and the buried wall area zP.')
    soil_r=.5/ground.ground_conductivity_w_mk;soil_c=.5*ground.ground_volumetric_capacity_j_m3k
    elements={};face_audits=[]
    for role,area in targets.items():
        r=ground.floor_resistance_m2k_w if role=='floor' else ground.wall_resistance_m2k_w
        rsi=(ground.interior_surface_resistance_m2k_w if role=='floor' else ground.wall_interior_surface_resistance_m2k_w)
        hourly_rsi=(ground.hourly_interior_surface_resistance_m2k_w if role=='floor' else ground.hourly_wall_interior_surface_resistance_m2k_w)
        if hourly_rsi is None:hourly_rsi=rsi
        for face in [f for f in faces if f.ground_role==role]:
            if not math.isclose(face.resistance_m2k_w,r,rel_tol=0,abs_tol=1e-8) or not math.isclose(1/(face.hci_w_m2k+face.hri_w_m2k),hourly_rsi,rel_tol=0,abs_tol=1e-8):
                raise ValueError('Physical ground R or actual hourly film differs from its selected floor/wall source input.')
            face_audits.append(dict(id=face.id,role=role,area_m2=face.area_m2,
                input_sha256=_digest(face.model_dump(mode='json')),
                physical_r_m2k_w=r,static_rsi_m2k_w=rsi,hourly_rsi_m2k_w=hourly_rsi,
                construction_capacity_j_k=face.area_m2*face.capacity_j_m2k,
                soil_capacity_j_k=face.area_m2*soil_c,
                nodes=node_parameters(r,soil_r,face.capacity_j_m2k,soil_c,face.mass_class)))
        if basement:
            u=static['basement_floor_u_w_m2k' if role=='floor' else 'basement_wall_u_w_m2k']
            d=static['equivalent_floor_thickness_m' if role=='floor' else 'equivalent_wall_thickness_m']
            delta=ground.periodic_penetration_depth_m;lam=ground.ground_conductivity_w_mk;z=ground.basement_depth_m
            hpi=area*lam/d*math.sqrt(2/((1+delta/d)**2+1))
            hpe=(.37*ground.exposed_perimeter_m*lam*math.exp(-z/delta)*math.log1p(delta/static['equivalent_floor_thickness_m']) if role=='floor' else
                 .74*ground.exposed_perimeter_m*lam*(1-math.exp(-z/delta))*math.log1p(delta/static['equivalent_wall_thickness_m']))
            source_months=static['monthly']
        else:
            u=static['u_ground_w_m2k'];hpi=static['internal_periodic_coefficient_w_k'];hpe=static['external_periodic_coefficient_w_k'];source_months=static['monthly']
        virtual=1/u-rsi-r-soil_r
        if r<=0 or virtual<=0:raise ValueError('This physical-layer alternative requires positive construction and F1 virtual resistance, without clipping.')
        months=[]
        for row in source_months:
            ti=row['internal_temperature_c'];te=row.get('external_monthly_c',row.get('external_sinusoid_c'))
            steady=area*u*(ground.internal_mean_c-ground.external_mean_c)
            qi=-hpi*(ground.internal_mean_c-ti);qe=hpe*(ground.external_mean_c-te)
            phi=steady+qi+qe;tv=ti-phi/(area*u)
            months.append(dict(month=row['month'],heat_flow_w=phi,steady_flow_w=steady,
                internal_periodic_flow_w=qi,external_periodic_flow_w=qe,
                internal_temperature_c=ti,external_monthly_c=te,virtual_temperature_c=tv))
        elements[role]=dict(method=METHOD,role=role,area_m2=area,u_ground_w_m2k=u,
            nodal_floor_resistance_m2k_w=r,physical_construction_resistance_m2k_w=r,
            effective_resistance_Eq20_m2k_w=1/u-rsi,
            half_metre_ground_resistance_m2k_w=soil_r,half_metre_ground_capacity_j_m2k=soil_c,
            virtual_layer_resistance_m2k_w=virtual,monthly=months,
            internal_periodic_coefficient_w_k=hpi,external_periodic_coefficient_w_k=hpe,
            source_basis=selection.source_basis.model_dump(mode='json'),
            static_rsi_m2k_w=rsi,hourly_rsi_m2k_w=hourly_rsi,
            expected_static_coefficient_w_k=area*u,
            expected_hourly_network_DC_w_k=area/(1/u+hourly_rsi-rsi),
            no_solar_or_sky_forcing=True,virtual_capacity_j_m2k=0.)
    h=math.fsum(e['area_m2']*e['u_ground_w_m2k'] for e in elements.values())
    whole_h=static['steady_coefficient_w_k']
    monthly_errors=[math.fsum(e['monthly'][i]['heat_flow_w'] for e in elements.values())-static['monthly'][i]['heat_flow_w'] for i in range(12)]
    audit=dict(method=METHOD,zone_id=zone_id,selection=selection.model_dump(mode='json'),source_clauses=SOURCE_CLAUSES,
        implementation_sha256=IMPLEMENTATION_SHA256,source_ground_input_sha256=_digest(ground.model_dump(mode='json')),
        source_face_input_sha256=_digest([f.model_dump(mode='json') for f in faces]),
        floor_area_m2=ground.area_m2,buried_wall_area_m2=targets.get('wall',0.),combined_area_m2=math.fsum(targets.values()),
        reported_whole_effective_U_w_m2k=whole_h/math.fsum(targets.values()),
        normative_static_H_w_k=whole_h,component_static_H_sum_w_k=h,static_H_error_w_k=h-whole_h,
        monthly_C4_component_errors_w=monthly_errors,
        faces=face_audits,physical_construction_capacity_j_k=math.fsum(f['construction_capacity_j_k'] for f in face_audits),
        selected_soil_network_capacity_j_k=math.fsum(f['soil_capacity_j_k'] for f in face_audits),virtual_capacity_j_k=0.,
        physical_faces_unique=True,extra_aggregate_ground_path_created=False,
        area_is_not_substituted_for_floor_characteristic_dimension=True,
        physical_R_never_replaced_by_effective_R=True,film_contexts_not_fitted=True,
        monthly_C4_algebra_is_not_dynamic_RC_monthly_equality=True,
        literal_default_modified=False,alternative_method_not_mandatory_Czech_default=True,
        modelling_alternative_disclosure=method_disclosure(),
        can_issue=False,universal_ground_acceptance=False)
    audit['observation_sha256']=_digest(audit)
    return dict(elements=elements,audit=audit)
