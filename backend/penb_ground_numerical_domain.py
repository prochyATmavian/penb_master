"""ISO13370 5.2/F input route for an externally evaluated physical domain.

Heterogeneous floors do not become independent rectangular slabs or one
averaged physical layer. Each source-owned component has its real R/C/area,
numerically derived U/monthly boundary and a separate standardized-soil U.
The existing hourly kernel consumes those parameters; this is not a new
ISO10211 field solver or a declaration that a supplied report is authentic.
"""
import hashlib,json,math
from typing import Literal
from pydantic import Field,model_validator,AliasChoices
from .models import Model
from .penb_normative import Basis
from .penb_bridge_coupling import Request as StationaryRuns


class StandardizedComponent(Model):
    member_face_ids:list[str]=Field(min_length=1,max_length=10000)
    area_m2:float=Field(gt=0,le=1e6,allow_inf_nan=False)
    u_ground_w_m2k:float=Field(gt=0,le=20,allow_inf_nan=False)
    ground_conductivity_w_mk:Literal[2.]
    source_basis:Basis


class PhysicalDeclaration(Model):
    whole_construction_u_w_m2k:float=Field(gt=0,le=20,allow_inf_nan=False)
    declared_interior_film_m2k_w:float=Field(gt=0,le=2,allow_inf_nan=False)
    declared_exterior_film_m2k_w:float=Field(ge=0,le=2,allow_inf_nan=False)
    ground_role:Literal['floor','wall']
    physical_boundary_category:Literal['direct_ground','ceiling_above_unheated_basement']='direct_ground'
    source_basis:Basis

    @property
    def resistance_m2k_w(self):
        return 1/self.whole_construction_u_w_m2k-self.declared_interior_film_m2k_w-self.declared_exterior_film_m2k_w

    @model_validator(mode='after')
    def positive_layers(self):
        if self.resistance_m2k_w<=0:raise ValueError('Skutečné fyzické zemní vrstvy musí mít kladný odpor, oddělený od deklarovaných filmů.')
        if self.physical_boundary_category=='ceiling_above_unheated_basement' and self.ground_role!='floor':
            raise ValueError('Souhrnný nevytápěný suterén patří ke stropu, nikoli k nezávislé zemní stěně.')
        return self


class Domain(Model):
    method:Literal['ISO13370-source-numerical-ground-domain-1']
    id:str=Field(min_length=1,max_length=100)
    source_basis:Basis
    geometry_and_materials_basis:Basis
    allocation_basis:Basis
    ground_property_method:Literal['ISO10211-full-3D-actual-geometry','ISO10211-2D-characteristic-width','ISO13370-7.4-unheated-basement'] = Field(
        validation_alias=AliasChoices('ground_property_method','numerical_method'))
    physical_domain_description:str=Field(min_length=10,max_length=4000)
    ground_conductivity_w_mk:float=Field(gt=0,le=20,allow_inf_nan=False)
    ground_volumetric_capacity_j_m3k:float=Field(gt=0,le=1e8,allow_inf_nan=False)
    # This identifies the physical whole, not each room's independent P.
    whole_domain_floor_area_m2:float=Field(gt=0,le=1e6,allow_inf_nan=False)
    whole_domain_exposed_perimeter_m:float=Field(gt=0,le=1e5,allow_inf_nan=False)
    participating_zone_ids:list[str]=Field(min_length=1,max_length=20)
    physical_declarations:dict[str,PhysicalDeclaration]=Field(min_length=1,max_length=10000)
    standardized_components:list[StandardizedComponent]=Field(min_length=1,max_length=10000)

    @model_validator(mode='after')
    def unique_standardized_faces(self):
        ids=[key for c in self.standardized_components for key in c.member_face_ids]
        if len(ids)!=len(set(ids)) or any(not key for key in ids):
            raise ValueError('Standardizované numerické zemní plochy musejí být neprázdné a právě jednou.')
        if len(set(self.participating_zone_ids))!=len(self.participating_zone_ids) or any(not key for key in self.participating_zone_ids):
            raise ValueError('Numerická fyzická doména musí uvést všechny své zóny právě jednou.')
        return self


class CoupledBufferDomain(Model):
    """One physical domain with independent steady and transient source results."""
    exterior_boundary_id: str = Field(min_length=1,max_length=100)
    design_exterior_temperature_c: float = Field(ge=-60,le=60)
    standardized_ground_conductivity_w_mk: Literal[2.]
    design: StationaryRuns
    characterization: StationaryRuns
    conditioned_face_to_buffer_w_k: dict[str,dict[str,float]] | None = Field(default=None,min_length=1,
        exclude_if=lambda value: value is None,
        description='Standardizované vazby z jednotlivých zemních ploch upravované zóny do nevytápěných zón, ze stejného 3D podkladu jako characterization.')
    hourly_source_basis: Basis
    hourly_ground_net_without_edge_w: list[float] = Field(min_length=8760,max_length=8760)
    hourly_balance_tolerance_w: float = Field(gt=0,le=10)

    @model_validator(mode='after')
    def scope(self):
        if (self.design.boundaries!=self.characterization.boundaries
                or self.design.dimension_system!=self.characterization.dimension_system):
            raise ValueError('Návrhové a standardizované běhy musí mít stejné tepelné hranice zemní domény.')
        if ({key for key,kind in self.design.boundaries.items() if kind=='outdoor_air'}!={self.exterior_boundary_id}
                or len(self.zone_ids)<2):
            raise ValueError('Společná zemní doména vyžaduje právě jednu vnější a nejméně dvě zónové hranice.')
        for source in (self.design,self.characterization):
            if (source.flow_unit!='W' or source.accounted_paths or source.operating_states or not source.check_runs):
                raise ValueError('Společná zemina vyžaduje celé 3D toky ve W a nezávislý kontrolní běh bez odečítání jiné cesty.')
        if self.conditioned_face_to_buffer_w_k is not None and any(
                not 0.<=h<=1e8 for row in self.conditioned_face_to_buffer_w_k.values() for h in row.values()):
            raise ValueError('Vazba zemní plochy na nevytápěnou zónu musí být nezáporná a konečná.')
        return self

    @property
    def zone_ids(self):
        return {key for key,kind in self.design.boundaries.items() if kind=='indoor_operative'}

    def source_hashes(self):
        hashes={self.hourly_source_basis.sha256}
        for source in (self.design,self.characterization):
            hashes.update(getattr(source,field).sha256 for field in ('source_basis',
                'numerical_model_validation_basis','geometry_and_boundary_basis','tolerance_source_basis'))
            hashes.update(run.source_basis.sha256 for run in [*source.runs,*source.check_runs])
        return hashes


def coupled_buffers(case, rooms, conditioned, selections, role):
    """Verify a numerical domain once and bind its pairwise and exterior paths."""
    from .penb_bridge_coupling import calculate as identify_couplings

    groups={}
    for zone in case.zones:
        if isinstance(zone.ground,Domain) and zone.ground.id in selections:
            groups.setdefault(zone.ground.id,[]).append(zone)
    if groups.keys()!=selections.keys():
        raise ValueError('V projektu chybí fyzická společná zemní doména pro doložený 3D výpočet.')
    result={}
    for domain_id,selection in selections.items():
        members=groups[domain_id]
        buffers=selection.zone_ids & rooms.keys()
        if ({zone.id for zone in members}!=selection.zone_ids or not buffers
                or not selection.zone_ids<=(rooms.keys() | conditioned)):
            raise ValueError(f'{domain_id}: 3D zemní výpočet musí přesně pokrýt zóny jedné fyzické domény včetně bilančních nevytápěných prostorů.')
        hourly_packages=[]
        for zone in members:
            if (zone.ground.ground_property_method!='ISO10211-full-3D-actual-geometry'
                    or any(face.physical_boundary_category!='direct_ground'
                        for face in zone.ground.physical_declarations.values())):
                raise ValueError(f'{domain_id}: společný přenos zeminy potřebuje přímé plochy z jednoho úplného 3D výpočtu.')
            for package in zone.ground_source_packages:
                hourly=package.numerical_hourly
                if (package.calculation_role!=role or hourly is None or hourly.domain_id!=domain_id
                        or hourly.source_basis!=selection.hourly_source_basis):
                    raise ValueError(f'{domain_id}: každá plocha vyžaduje hodinový tok F.3 z téhož podkladu a výpočtové role.')
                hourly_packages.append(hourly.ground_heat_flow_without_edge_w)
        error=max(abs(math.fsum(flows)-whole)
            for flows,whole in zip(zip(*hourly_packages,strict=True),selection.hourly_ground_net_without_edge_w,strict=True))
        if error>selection.hourly_balance_tolerance_w:
            raise ValueError(f'{domain_id}: součet hodinových toků ploch nesouhlasí s tokem celé zemní domény.')

        def extract(source):
            report=identify_couplings(source)
            exterior={}
            internal={}
            for row in report['pair_conductances']:
                a,b=row['boundaries']
                h=row['gross_conductance_w_k']
                if selection.exterior_boundary_id in (a,b):
                    exterior[b if a==selection.exterior_boundary_id else a]=h
                else:
                    internal[a,b]=h
            return exterior,internal,report

        design_ext,design_internal,design_report=extract(selection.design)
        standard_ext,standard_internal,standard_report=extract(selection.characterization)
        declared_faces=selection.conditioned_face_to_buffer_w_k or {}
        consumed_faces=set()
        standard_face_links={}
        for zone in members:
            expected=math.fsum(c.area_m2*c.u_ground_w_m2k for c in zone.ground.standardized_components)
            if not math.isclose(expected,standard_ext[zone.id],abs_tol=1e-7,rel_tol=1e-9):
                raise ValueError(f'{domain_id}: standardizované U ploch musí zachytit pouze vnější člen téže 3D domény.')
            if zone.id not in conditioned:
                continue
            faces=zone.ground.physical_declarations.keys()
            links={zid:standard_internal[tuple(sorted((zone.id,zid)))] for zid in buffers}
            supplied=faces & declared_faces.keys()
            if len(faces)==1 and not supplied:
                standard_face_links[next(iter(faces))]=links
                continue
            if not supplied and not any(h>1e-7 for h in links.values()):
                continue
            if supplied!=faces or any(declared_faces[key].keys()-buffers for key in faces):
                raise ValueError(f'{domain_id}: více zemních ploch upravované zóny vyžaduje doložené rozdělení vazeb po plochách a nevytápěných zónách.')
            for zid,h in links.items():
                if not math.isclose(math.fsum(declared_faces[key].get(zid,0.) for key in faces),h,abs_tol=1e-7,rel_tol=1e-9):
                    raise ValueError(f'{domain_id}: vazby zemních ploch musejí dát součet vazby celé dvojice zón.')
            consumed_faces.update(faces)
            standard_face_links.update({key:declared_faces[key] for key in faces})
        if consumed_faces!=declared_faces.keys():
            raise ValueError(f'{domain_id}: doložené zemní vazby ploch odkazují na neznámou nebo neupravovanou zónu.')
        result[domain_id]=dict(design_exterior=design_ext,design_internal=design_internal,
            characterization_exterior=standard_ext,characterization_internal=standard_internal,
            characterization_conditioned_face_links=standard_face_links,
            design_exterior_temperature_c=selection.design_exterior_temperature_c,
            audit=dict(source_locator='ČSN EN ISO 10211 čl. 10.3; ČSN EN ISO 13370 čl. 5.2 a příloha F.3',
                design_sha256=design_report['input_sha256'],characterization_sha256=standard_report['input_sha256'],
                physical_ground_face_ids_by_zone={zone.id:sorted(zone.ground.physical_declarations) for zone in members},
                design_couplings=design_report['pair_conductances'],
                characterization_couplings=standard_report['pair_conductances'],
                characterization_conditioned_face_to_buffer_w_k=standard_face_links,
                maximum_hourly_domain_balance_error_w=error,hourly_source_basis=selection.hourly_source_basis.model_dump(mode='json'),
                hourly_boundary='F.3 from the one transient numerical result',separate_hourly_cross_link_added=False))
    return result


class ContextRequest(Model):
    revision:int=Field(ge=0,strict=True)
    base_configuration:dict
    domains_by_role:dict[Literal['actual','classification','requirement'],dict[str,Domain]]=Field(min_length=2,max_length=3)


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def validate_zone(zone):
    domain=zone.ground
    if not isinstance(domain,Domain):raise ValueError('Chybí výslovná numerická doména zeminy.')
    if zone.id not in domain.participating_zone_ids:raise ValueError('Numerická doména nepatří do této tepelné zóny.')
    if zone.ground_hourly_interface is not None or zone.ground_source_packages is None:
        raise ValueError('Numerická doména vyžaduje vlastní úplné F1/F2 balíčky, bez jiné souběžné mapy odporu.')
    faces={s.id:s for s in zone.surfaces if s.boundary=='ground'}
    if not faces or any(s.kind!='opaque' or s.ground_role not in ('floor','wall') for s in faces.values()):
        raise ValueError('Numerická doména musí pokrýt skutečné neprůsvitné podlahy a zemní stěny.')
    if set(domain.physical_declarations)!=set(faces):
        raise ValueError('Deklarace skutečných vrstev musejí pokrýt přesně všechny zemní plochy této zóny.')
    for key,s in faces.items():
        declared=domain.physical_declarations[key]
        if declared.ground_role!=s.ground_role or not math.isclose(declared.resistance_m2k_w,s.resistance_m2k_w,rel_tol=0,abs_tol=1e-8):
            raise ValueError('Fyzická zemní plocha má jiné vrstvy nebo roli než její vlastní deklarace.')
    source_ids=[key for p in zone.ground_source_packages for key in p.member_face_ids]
    standardized_ids=[key for p in domain.standardized_components for key in p.member_face_ids]
    if len(source_ids)!=len(set(source_ids)) or set(source_ids)!=set(faces) or set(standardized_ids)!=set(faces):
        raise ValueError('Fyzické, roční a standardizované numerické zemní plochy se musejí přesně shodovat.')
    for c in domain.standardized_components:
        if not math.isclose(math.fsum(faces[key].area_m2 for key in c.member_face_ids),c.area_m2,rel_tol=0,abs_tol=1e-7):
            raise ValueError('Standardizovaný numerický podklad má jinou plochu než aktuální geometrie.')
    if any(p.scope!='numerical_ground_component' for p in zone.ground_source_packages):
        raise ValueError('Nerovnoměrná numerická doména vyžaduje zdrojové rozdělení komponent, nikoli souhrnné U suterénu.')
    if any(p.numerical_hourly is not None and p.numerical_hourly.domain_id!=domain.id for p in zone.ground_source_packages):
        raise ValueError('Hodinový zemní podklad F.3 odkazuje na jinou fyzickou doménu.')


def validate_building(case):
    groups={}
    for z in case.zones:
        if isinstance(z.ground,Domain):groups.setdefault(z.ground.id,[]).append(z)
    for members in groups.values():
        d=members[0].ground
        if set(d.participating_zone_ids)!={z.id for z in members}:
            raise ValueError('V budově chybí některá část celé fyzické numerické zemní domény.')
        keys=set(Domain.model_fields)-{'standardized_components','physical_declarations'}
        expected={k:d.model_dump(mode='json')[k] for k in keys}
        if any({k:z.ground.model_dump(mode='json')[k] for k in keys}!=expected for z in members):
            raise ValueError('Zóny jedné numerické zemní domény mají rozpornou celou geometrii nebo materiálový zdroj.')
        packages=[p for zone in members for p in zone.ground_source_packages]
        hourly=[p.numerical_hourly for p in packages if p.numerical_hourly is not None]
        if hourly and (len(hourly)!=len(packages) or any(p.source_basis!=hourly[0].source_basis for p in hourly)):
            raise ValueError('Celá fyzická zemní doména vyžaduje buď společný zdroj F.3 pro všechny plochy, nebo měsíční okraj.')
        area=math.fsum(s.area_m2 for z in members for s in z.surfaces if s.boundary=='ground' and s.ground_role=='floor')
        if not math.isclose(area,d.whole_domain_floor_area_m2,rel_tol=0,abs_tol=1e-7):
            raise ValueError('Součet skutečných podlah neodpovídá celé numerické zemní doméně; B se nesmí vytvořit po místnostech.')


def apply_raw(zones,envelope,domains,*,declared_u=None):
    """Apply separately sourced physical declarations before typed validation.

    `declared_u` is the actual construction U or a freshly selected reference
    U. It prevents an external package from changing either one implicitly.
    """
    by_id={z['id']:z for z in zones};meta={e['id']:e for e in envelope}
    if set(domains)-set(by_id):raise ValueError('Numerická doména odkazuje na neznámou zónu.')
    for zid,domain in domains.items():
        d=domain if isinstance(domain,Domain) else Domain.model_validate(domain)
        z=by_id[zid];ids={s['id'] for s in z['surfaces'] if meta[s['id']]['boundary']=='Ground'}
        if set(d.physical_declarations)!=ids:raise ValueError('Numerický zemní podklad nepokrývá přesnou aktuální geometrii zóny.')
        for s in z['surfaces']:
            if s['id'] not in ids:continue
            p=d.physical_declarations[s['id']]
            e=meta[s['id']]
            if declared_u is not None and not math.isclose(p.whole_construction_u_w_m2k,declared_u[s['id']],rel_tol=0,abs_tol=1e-9):
                raise ValueError('Numerická deklarace zemní skladby odporuje skutečnému nebo referenčnímu konstrukčnímu U.')
            if p.ground_role=='floor' and (e['construction_kind']!='floor' or abs(e['tilt_deg']-180)>1e-8):
                raise ValueError('Zemní podlaha musí odpovídat skutečné spodní vodorovné ploše.')
            if p.ground_role=='wall' and (e['construction_kind']!='wall' or not 60<e['tilt_deg']<120):
                raise ValueError('Zemní stěna musí odpovídat skutečné podzemní stěně.')
            s.update(boundary='ground',ground_role=p.ground_role,resistance_m2k_w=p.resistance_m2k_w,
                hce_w_m2k=0.,hre_w_m2k=0.,monthly_boundary_c=None,boundary_basis=None)
            e['physical_boundary_category']=p.physical_boundary_category
            if p.physical_boundary_category=='ceiling_above_unheated_basement':
                e.update(adjacent='unheated_external',interface_source_basis=p.source_basis.model_dump(mode='json'))
        z['ground']=d.model_dump(mode='json')


def calculate(zone):
    validate_zone(zone)
    domain=zone.ground
    packages=zone.ground_source_packages
    months=[]
    for n in range(12):
        months.append(dict(month=n+1,heat_flow_w=math.fsum(p.monthly[n].whole_scope_ground_heat_flow_w for p in packages),
            separately_removed_edge_heat_flow_w=math.fsum(p.monthly[n].separately_removed_edge_heat_flow_w for p in packages)))
    hourly=all(p.numerical_hourly is not None for p in packages)
    return dict(method=domain.method,source_basis=domain.source_basis.model_dump(mode='json'),
        physical_domain_id=domain.id,physical_domain_sha256=digest(domain.model_dump(mode='json')),
        whole_domain_floor_area_m2=domain.whole_domain_floor_area_m2,
        whole_domain_exposed_perimeter_m=domain.whole_domain_exposed_perimeter_m,
        ground_property_method=domain.ground_property_method,
        characteristic_dimension_m=2*domain.whole_domain_floor_area_m2/domain.whole_domain_exposed_perimeter_m,
        steady_coefficient_w_k=math.fsum(p.area_m2*p.u_ground_w_m2k for p in packages),monthly=months,
        **(dict(applied_ground_boundary='ISO13370-Annex-F.3-hourly',monthly_values_are_source_context_only=True)
            if hourly else {}),
        numerical_field_solver_executed=False,independent_numerical_source_authenticated=False,
        source_allocation_not_inferred=True,warnings=['Numerické podklady a rozdělení musí odpovídat celému fyzickému zemnímu modelu; jejich autenticita a externí ISO10211 validace nejsou potvrzené samotným importem.'],
        energyplus_used=False,can_issue=False,full_czech_penb_validated=False)


def characterization(domain,face_id):
    c=next((c for c in domain.standardized_components if face_id in c.member_face_ids),None)
    if c is None:raise ValueError('Pro aktuální numerickou zemní plochu chybí vlastní výsledek při standardizované zemině2W/(mK).')
    return dict(u_ground_w_m2k=c.u_ground_w_m2k,area_m2=c.area_m2,
        characterization_audit=dict(policy='ISO13789:2017-9.2-source-numerical-standardized-ground',
            purpose='standardized_transmission_coefficient_for_Uem',face_id=face_id,
            characterization_ground_conductivity_w_mk=2.,source_basis=c.source_basis.model_dump(mode='json'),
            annual_ground_conductivity_w_mk=domain.ground_conductivity_w_mk,
            actual_numeric_field_not_recomputed_by_relabeling_conductivity=True,
            source_report_authenticated=False,physical_annual_input_changed=False,can_issue=False))


def prepare_contexts(document,configuration,domains_by_role,*,include_complete_physical_input=False):
    """Read-only staged intake; no annual solver or guessed numerical U/flow.

    A plain complete configuration supplies the geometry/profiles. The
    numerical source domains are applied to separately rebuilt role inputs
    before requesting their complete source F1/F2 operand packages. This
    avoids requiring a package hash before the user can discover its context.
    """
    from . import penb_project_adapter,penb_reference_calculation,penb_ground_property_package
    from .penb_assessment_calc import reference_plan
    if configuration.numerical_ground_domains_by_role is not None or configuration.ground_property_packages_by_role is not None:
        raise ValueError('Příprava kontextu přijímá základní konfiguraci bez již zvoleného numerického balíčku; vstupní zdroj se nesmí potvrdit sám sebou.')
    if configuration.ground_slabs or configuration.ground_assemblies or configuration.ground_basements:
        raise ValueError('Základní příprava numerické domény nemíchá samostatnou souhrnnou zemní cestu.')
    domains={role:{z:Domain.model_validate(v) for z,v in mapping.items()} for role,mapping in domains_by_role.items()}
    if not domains or set(domains)-{'actual','classification','requirement'} or not domains.get('actual') or not domains.get('classification'):
        raise ValueError('Numerická příprava potřebuje aktuální a klasifikační domény a případnou použitelnou požadavkovou referenci.')
    compiled=penb_project_adapter.compile_project(document,configuration)
    mark_indirect_reference_metadata(compiled,domains['actual'])
    plan=reference_plan(compiled,configuration)
    required={'actual','classification'}|({'requirement'} if plan['requirement_applicable'] else set())
    if set(domains)!=required or any(set(mapping)!=set(domains['actual']) for mapping in domains.values()):
        raise ValueError('Numerické domény musejí přesně pokrýt všechny použitelné skutečné/referenční účely a stejné fyzické zóny.')
    cases={'actual':(compiled['actual'],{e['id']:e['u_w_m2k'] for e in compiled['envelope']})}
    for role in required-{'actual'}:
        r=penb_reference_calculation.build_reference(compiled,configuration,purpose=role,
            requirement_regime=plan['requirement_regime'],selection_policy=configuration.reference_selection_policy,
            boundary_contexts=configuration.reference_boundary_contexts)
        cases[role]=(r['case'],r['limits'])
    result={}
    for role,(case,limits) in cases.items():
        raw=case.model_dump(mode='json')
        apply_raw(raw['zones'],compiled['envelope'],domains[role],declared_u=limits)
        result[role]={z['id']:dict(source_model_sha256=penb_ground_property_package.context_digest(
                calculation_role=role,current_zone=z),
            **(dict(current_physical_zone=z) if include_complete_physical_input else dict(
                current_ground_domain=z['ground'],physical_ground_faces=[s for s in z['surfaces'] if s['boundary']=='ground'],
                complete_hour_count=len(z['hours']),hourly_input_sha256=digest(z['hours']))),
            missing_source_fields=['Complete numerical component allocation, actual ground U, all12ground/edge flows and F1/F2 temperatures; the external ISO10211 source must match this role.'],
            complete_package_generated=False) for z in raw['zones'] if z['id'] in domains[role]}
    return dict(method='source-numerical-ground-intake-context-1',contexts_by_role=result,
        numerical_ground_domains_by_role={r:{z:d.model_dump(mode='json') for z,d in mapping.items()} for r,mapping in domains.items()},
        package_schema=penb_ground_property_package.Package.model_json_schema(),
        annual_solver_calls=0,numerical_field_solver_calls=0,current_document_modified=False,
        source_authenticity_verified=False,whole_PENB_accepted=False,can_issue=False)


def mark_indirect_reference_metadata(compiled,domains):
    """The ceiling over a basement is not a directly soil-adjacent U row."""
    elements={e['id']:e for e in compiled['reference_elements']}
    for domain in domains.values():
        d=domain if isinstance(domain,Domain) else Domain.model_validate(domain)
        for ident,declared in d.physical_declarations.items():
            if declared.physical_boundary_category=='ceiling_above_unheated_basement':
                if ident not in elements:raise ValueError('Nepřímá zemní hranice nemá aktuální referenční prvek.')
                elements[ident].update(boundary='IndirectGround',adjacent='unheated_external',
                    interface_source_basis=declared.source_basis.model_dump(mode='json'))
