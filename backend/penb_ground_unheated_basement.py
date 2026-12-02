"""Prepare complete ceiling-to-ground operands using ISO13370 7.4/H.8/F.

The assessed thermal geometry contains the heated space above the basement.
The whole source-defined unheated basement is represented once below its
ceiling. Its aggregate Uub is never copied onto basement walls. Original
physical basement inputs and each purpose's own ceiling U are retained.
"""
import hashlib,json,math
from typing import Literal
from pydantic import Field
from .models import Model
from .penb_normative import Basis
from .penb_ground_basement import Basement,calculate
from . import penb_ground_numerical_domain as domain
from . import penb_ground_property_package as package


class CeilingFilms(Model):
    own_m2k_w:float=Field(gt=0,le=2,allow_inf_nan=False)
    basement_side_m2k_w:float=Field(gt=0,le=2,allow_inf_nan=False)
    source_basis:Basis


class Input(Model):
    id:str=Field(min_length=1,max_length=100)
    zone_id:str=Field(min_length=1,max_length=100)
    surface_id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    geometry_basis:Basis
    basement:Basement
    actual_ceiling_films:CeilingFilms
    reference_ceiling_films:dict[Literal['classification','requirement'],CeilingFilms]=Field(min_length=1,max_length=2)


class Request(Model):
    revision:int=Field(ge=0,strict=True)
    base_configuration:dict
    basements:list[Input]=Field(min_length=1,max_length=20)


def _basis(value,role):
    return dict(title='Derived '+role+' whole unheated-basement ceiling ground properties',
        edition='ČSN EN ISO13370:2019 §7.4 Eq19, H.8, C.4, F.1/F.2',
        sha256=hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest(),
        locator='Source basement geometry/layers/ventilation plus current purpose-specific ceiling U; no vendor target.')


def prepare(document,configuration,inputs):
    from . import penb_project_adapter as adapter,penb_reference_calculation as reference
    from .penb_assessment_calc import reference_plan
    items=[x if isinstance(x,Input) else Input.model_validate(x) for x in inputs]
    if len({x.zone_id for x in items})!=len(items) or len({x.id for x in items})!=len(items):
        raise ValueError('Tato příprava vyžaduje jedinečné celé nevytápěné suterény a právě jeden nadřazený vytápěný prostor na suterén.')
    if configuration.reference_selection_policy!='source_checked_geometry':
        raise ValueError('Nepřímá zemní hranice vyžaduje výběr reference podle skutečného nevytápěného souseda, nikoli univerzální referenční U podlahy na zemině.')
    if configuration.numerical_ground_domains_by_role is not None or configuration.ground_property_packages_by_role is not None or configuration.ground_basements or configuration.ground_slabs or configuration.ground_assemblies:
        raise ValueError('Příprava přijímá základní konfiguraci bez již zavedené zemní cesty; zdrojové vlastnosti se nejdříve připraví, potom uloží.')
    compiled=adapter.compile_project(document,configuration);entries={e['id']:e for e in compiled['envelope']}
    refs={e['id']:e for e in compiled['reference_elements']}
    actual_zones={z.id:z for z in compiled['actual'].zones}
    targets={x.surface_id for x in items}
    if targets!={e['id'] for e in compiled['envelope'] if e['boundary']=='Ground'}:
        raise ValueError('Celé suterény musejí pokrýt právě všechny nepřímé zemní podlahy; další přímá zemina se nezamění za strop suterénu.')
    for item in items:
        b=item.basement
        if b.operation!='unheated' or b.perimeter_bridge_w_mk:
            raise ValueError('Tato větev je pro celý nevytápěný suterén bez zvlášť zdvojeného obvodového mostu; vytápěná větev zůstává samostatná.')
        e=entries[item.surface_id]
        if e['zone_id']!=item.zone_id or e['construction_kind']!='floor' or abs(e['tilt_deg']-180)>1e-8 or actual_zones[item.zone_id].heating_capacity_w<=0:
            raise ValueError('Strop nevytápěného suterénu musí být skutečnou spodní podlahou nadřazeného vytápěného prostoru.')
        if not math.isclose(e['area_m2'],b.area_m2,rel_tol=0,abs_tol=1e-7) or not math.isclose(e['u_w_m2k'],b.ceiling_u_w_m2k,rel_tol=0,abs_tol=1e-9):
            raise ValueError('Plocha nebo skutečné U stropu neodpovídá doloženému celému nevytápěnému suterénu.')
        refs[item.surface_id].update(boundary='IndirectGround',adjacent='unheated_external',interface_source_basis=item.geometry_basis.model_dump(mode='json'))
    plan=reference_plan(compiled,configuration)
    cases={'actual':(compiled['actual'],{e['id']:e['u_w_m2k'] for e in compiled['envelope']})}
    for role in ['classification']+(['requirement'] if plan['requirement_applicable'] else []):
        r=reference.build_reference(compiled,configuration,purpose=role,requirement_regime=plan['requirement_regime'],
            selection_policy=configuration.reference_selection_policy,boundary_contexts=configuration.reference_boundary_contexts)
        cases[role]=(r['case'],r['limits'])
    domains={};sources={}
    for role,(case,limits) in cases.items():
        domains[role]={};sources[role]={};zones={z.id:z for z in case.zones}
        for item in items:
            if role!='actual' and role not in item.reference_ceiling_films:
                raise ValueError('Chybí zdrojové povrchové odpory stropu pro samostatný referenční účel.')
            films=item.actual_ceiling_films if role=='actual' else item.reference_ceiling_films[role]
            b=item.basement.model_copy(deep=True);b.ceiling_u_w_m2k=limits[item.surface_id]
            z=zones[item.zone_id];weather=z.hours[744:]
            outdoor=[math.fsum(h.temperature_c for h in weather if h.month==m)/sum(h.month==m for h in weather) for m in range(1,13)]
            indoor=(list(b.monthly_internal_temperatures_c) if b.monthly_internal_temperatures_c is not None else
                [b.internal_mean_c-b.internal_amplitude_k*math.cos(2*math.pi*(m-b.minimum_temperature_month)/12) for m in range(1,13)])
            b.external_mean_c=math.fsum(h.temperature_c for h in weather)/8760.
            b.external_amplitude_k=(max(outdoor)-min(outdoor))/2
            b.monthly_internal_temperatures_c=indoor;b.monthly_external_temperatures_c=outdoor
            b.monthly_temperature_basis=Basis.model_validate(_basis(dict(weather_sha256=domain.digest([h.temperature_c for h in weather]),
                indoor_source=item.basement.model_dump(mode='json')),role))
            b=Basement.model_validate(b.model_dump(mode='json'));result=calculate(b)
            scalar=b.model_copy(deep=True);scalar.ground_conductivity_w_mk=2.
            standardized=calculate(scalar)['unheated_u_w_m2k'] # steady result only; no altered-soil periodic result consumed
            provenance=dict(basement=b.model_dump(mode='json'),ceiling_films=films.model_dump(mode='json'),role=role,
                surface_id=item.surface_id,ceiling_u_w_m2k=b.ceiling_u_w_m2k)
            basis=_basis(provenance,role);source=Basis.model_validate(basis)
            declaration=domain.PhysicalDeclaration(whole_construction_u_w_m2k=b.ceiling_u_w_m2k,
                declared_interior_film_m2k_w=films.own_m2k_w,declared_exterior_film_m2k_w=films.basement_side_m2k_w,
                ground_role='floor',physical_boundary_category='ceiling_above_unheated_basement',source_basis=source)
            domains[role][item.zone_id]=domain.Domain(method='ISO13370-source-numerical-ground-domain-1',id=item.id,
                source_basis=source,geometry_and_materials_basis=item.geometry_basis,allocation_basis=source,
                ground_property_method='ISO13370-7.4-unheated-basement',
                physical_domain_description='Whole source-defined unheated basement below one assessed ceiling; no basement wall receives the aggregate Uub.',
                ground_conductivity_w_mk=b.ground_conductivity_w_mk,ground_volumetric_capacity_j_m3k=b.ground_volumetric_capacity_j_m3k,
                whole_domain_floor_area_m2=b.area_m2,whole_domain_exposed_perimeter_m=b.exposed_perimeter_m,
                participating_zone_ids=[item.zone_id],physical_declarations={item.surface_id:declaration},
                standardized_components=[domain.StandardizedComponent(member_face_ids=[item.surface_id],area_m2=b.area_m2,
                    u_ground_w_m2k=standardized,ground_conductivity_w_mk=2.,source_basis=_basis(dict(provenance,
                        characterization_ground_conductivity_w_mk=2.,standardized_Uub_w_m2k=standardized),role+' standardized-soil'))])
            sources[role][item.zone_id]=dict(basement=b,result=result,source_basis=basis,static_rsi=films.own_m2k_w)
    contexts=domain.prepare_contexts(document,configuration,domains,include_complete_physical_input=True)
    packages={};audits={}
    for role,rows in contexts['contexts_by_role'].items():
        packages[role]={};audits[role]={}
        for zid,entry in rows.items():
            z=entry['current_physical_zone'];source=sources[role][zid];b=source['basement'];r=source['result']
            s=next(s for s in z['surfaces'] if s['boundary']=='ground');U=r['unheated_u_w_m2k'];rf=s['resistance_m2k_w'];ri=source['static_rsi'];rg=.5/b.ground_conductivity_w_mk
            rv=1/U-ri-rf-rg
            if rv<=0:raise ValueError('Celý nevytápěný suterén neposkytuje kladný virtuální odpor F.1; nesmí se nahradit ořezem.')
            months=[dict(month=row['month'],internal_temperature_c=row['internal_temperature_c'],
                whole_scope_ground_heat_flow_w=row['heat_flow_w'],separately_removed_edge_heat_flow_w=0.,
                virtual_temperature_c=row['internal_temperature_c']-row['heat_flow_w']/(b.area_m2*U)) for row in r['monthly']]
            value=package.Package(id='unheated-'+zid,calculation_role=role,source_model_sha256=entry['source_model_sha256'],
                source_basis=source['source_basis'],scope='numerical_ground_component',ground_role='floor',member_face_ids=[s['id']],
                allocation_description='One complete ISO13370 7.4 ceiling-to-ground Uub and C4/H8 flow, represented once above the unheated basement.',
                allocation_basis=source['source_basis'],area_m2=b.area_m2,u_ground_w_m2k=U,
                static_interior_resistance_m2k_w=ri,physical_construction_resistance_m2k_w=rf,effective_resistance_m2k_w=1/U-ri,
                half_metre_ground_resistance_m2k_w=rg,half_metre_ground_capacity_j_m2k=.5*b.ground_volumetric_capacity_j_m3k,
                virtual_layer_resistance_m2k_w=rv,virtual_layer_capacity_j_m2k=0.,
                construction_capacity_j_m2k=s['capacity_j_m2k'],mass_class=s['mass_class'],monthly=months)
            packages[role][zid]=[value.model_dump(mode='json')]
            audits[role][zid]=dict(source_input=b.model_dump(mode='json'),steady=r['unheated_series_path'],
                Uub_w_m2k=U,characterization_Uub_w_m2k=domains[role][zid].standardized_components[0].u_ground_w_m2k,
                source_clauses=['ISO13370§7.4Eq19','H.8','C.4','F.1/F.2','ISO52016Eq48'],
                outside_temperature_rebuilt_from_current_normative_weather=True,
                source_ceiling_U_rebuilt_for_role=True,aggregate_Uub_assigned_to_basement_walls=False)
    return dict(method='ISO13370-7.4-unheated-basement-prepare-1',
        configuration_fragment=dict(numerical_ground_domains_by_role=contexts['numerical_ground_domains_by_role'],ground_property_packages_by_role=packages),
        source_audit_by_role=audits,annual_solver_calls=0,numerical_field_solver_calls=0,
        current_document_modified=False,source_request=dict(base_configuration=configuration.model_dump(mode='json'),basements=[x.model_dump(mode='json') for x in items]),
        independent_normative_validation_complete=False,whole_PENB_accepted=False,can_issue=False)
