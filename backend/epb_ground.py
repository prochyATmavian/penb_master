"""Original implementation of the EPB Center 3.00 slab example equations.

All choices are explicit. This implements the spreadsheet's slab-on-ground
scope; the separately declared ISO branch supports Annex D edge insulation.
Suspended floors and Czech PENB approval are outside this component.
The suspicious Input_GrFl!D28 reference is exposed rather than silently fixed.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis

VERSION = 'epb-center-slab-3'
IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()+(Path(__file__).parent/'penb_ground_allocation.py').read_bytes()).hexdigest()


class Slab(Model):
    method: Literal['EPB-Center-3.00-slab-on-ground']
    source_basis: Basis
    area_m2: float = Field(gt=0, le=1e6)
    exposed_perimeter_m: float = Field(gt=0, le=1e5)
    wall_thickness_m: float = Field(ge=0, le=5)
    floor_resistance_m2k_w: float = Field(gt=0, le=100)
    ground_conductivity_w_mk: float = Field(gt=0, le=20)
    ground_volumetric_capacity_j_m3k: float = Field(gt=0, le=1e8)
    interior_surface_resistance_m2k_w: float = Field(gt=0, le=2)
    exterior_surface_resistance_m2k_w: float = Field(ge=0, le=2)
    # Spreadsheet Calc_GrFl!D7 uses Input_GrFl!D28, which is blank in SFHn.
    # A zero here is a declared reproduction input, never a normative default.
    thickness_internal_resistance_m2k_w: float = Field(ge=0, le=2)
    perimeter_bridge_w_mk: float = Field(ge=0, le=5)
    internal_mean_c: float = Field(ge=-50, le=80)
    internal_amplitude_k: float = Field(ge=0, le=50)
    external_mean_c: float = Field(ge=-80, le=80)
    external_amplitude_k: float = Field(ge=0, le=80)
    internal_lead_months: float = Field(ge=0, le=6)
    external_lag_months: float = Field(ge=0, le=6)
    minimum_temperature_month: Literal[1, 7]
    periodic_penetration_depth_m: float = Field(gt=0, le=30)


class EdgeInsulation(Model):
    """One Annex D alternative, not another wall/floor junction bridge.

    Reviewed in ČAS, current ČSN EN ISO13370:2019, pp37–38, D.1–D.6.
    If several alternatives are supplied only the strongest is used (D.1).
    """
    source_basis: Basis
    orientation: Literal['horizontal', 'vertical']
    horizontal_location: Literal['internal', 'external'] | None = None
    thickness_m: float = Field(gt=0, le=5)
    conductivity_w_mk: float = Field(gt=0, le=20)
    width_or_depth_m: float = Field(gt=0, le=30)
    small_compared_to_building_width_confirmed: Literal[True]
    junction_psi_already_includes_this_insulation: Literal[False]

    @model_validator(mode='after')
    def placement(self):
        if (self.orientation == 'horizontal') != (self.horizontal_location is not None):
            raise ValueError('Vodorovná izolace potřebuje výslovné vnitřní/vnější umístění podle H.2; svislá toto pole nepoužívá.')
        return self


class ISOSlab(Slab):
    """Uniform slab with reviewed Annex D/H.5 edge alternatives.

    Soil and annual temperature statistics are explicit building/climate
    inputs. The original EPB reproduction model remains separate and intact.
    """
    method: Literal['ISO-13370:2017-slab-no-edge-insulation', 'ISO-13370:2017-slab-annex-D-edge-insulation']
    edge_insulation: list[EdgeInsulation] = Field(default_factory=list, max_length=20)
    # Floor-U declaration, soil equivalent thickness and the hourly film
    # are three distinct contexts; none may silently replace another.
    floor_u_exterior_surface_resistance_m2k_w: float | None = Field(default=None,ge=0,le=2)
    hourly_interior_surface_resistance_m2k_w: float | None = Field(default=None,gt=0,le=2)
    floor_resistance_m2k_w: float = Field(ge=0,le=100)
    thickness_internal_resistance_m2k_w: float | None = Field(default=None,ge=0,le=2)
    periodic_penetration_depth_m: float | None = Field(default=None,gt=0,le=30)
    periodic_penetration_method: Literal['H.1_equation', 'H.1_table'] = 'H.1_equation'
    periodic_soil_category: Literal['clay_silt', 'sand_gravel', 'homogeneous_rock'] | None = None
    internal_lead_months: Literal[0] = 0
    external_lag_months: float | None = Field(default=None,ge=0,le=2)
    minimum_temperature_month: float = Field(ge=1,le=12)
    monthly_internal_temperatures_c: list[float] | None = Field(default=None,min_length=12,max_length=12)
    monthly_external_temperatures_c: list[float] | None = Field(default=None,min_length=12,max_length=12)
    monthly_temperature_basis: Basis | None = None
    # Preserve the legacy physical-layer network until the applicable method
    # is selected explicitly. This is a resistance mapping, not a calibration
    # of the ISO13370 U-value or a change of the physical construction layers.
    hourly_resistance_mapping: Literal['physical_layers_annex_f', 'effective_iso52016_eq48'] | None = Field(
        default=None, exclude_if=lambda value: value is None)
    hourly_interface_basis: Basis | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def derived_normative_inputs(self):
        if (self.hourly_resistance_mapping is None) != (self.hourly_interface_basis is None):
            raise ValueError('Výslovná hodinová mapa odporu zeminy vyžaduje současně označenou metodu a její zdroj.')
        if bool(self.edge_insulation) != (self.method == 'ISO-13370:2017-slab-annex-D-edge-insulation'):
            raise ValueError('Okrajová izolace vyžaduje výslovnou větev přílohy D a alespoň jeden doložený detail.')
        if any(e.conductivity_w_mk >= self.ground_conductivity_w_mk for e in self.edge_insulation):
            raise ValueError('Okrajová izolace musí nahrazovat zeminu materiálem s nižší vodivostí; záporný přídavný odpor není izolační detail přílohy D.')
        rsi=self.interior_surface_resistance_m2k_w
        if self.thickness_internal_resistance_m2k_w is not None and abs(self.thickness_internal_resistance_m2k_w-rsi)>1e-12:
            raise ValueError('ISO 13370 vztah (3) používá v ekvivalentní tloušťce skutečné Rsi; prázdný operand příkladu EPB nelze převzít.')
        self.thickness_internal_resistance_m2k_w=rsi
        if (self.periodic_penetration_method=='H.1_table') != (self.periodic_soil_category is not None):
            raise ValueError('Tabulková hloubka průniku H.1 vyžaduje výslovnou kategorii zeminy; rovnicová větev ji nepoužívá.')
        depth=({'clay_silt':2.2,'sand_gravel':3.2,'homogeneous_rock':4.2}[self.periodic_soil_category]
            if self.periodic_penetration_method=='H.1_table' else
            math.sqrt(3.15e7*self.ground_conductivity_w_mk/(math.pi*self.ground_volumetric_capacity_j_m3k)))
        if self.periodic_penetration_depth_m is not None and abs(self.periodic_penetration_depth_m-depth)>1e-10:
            raise ValueError('Hloubka průniku neodpovídá výslovně zvolené rovnici nebo kategorii tabulky H.1.')
        self.periodic_penetration_depth_m=depth
        declared=[self.monthly_internal_temperatures_c,self.monthly_external_temperatures_c,self.monthly_temperature_basis]
        if any(v is not None for v in declared) and not all(v is not None for v in declared):
            raise ValueError('Měsíční metoda C.4 potřebuje obě úplné řady teplot a jejich doložený zdroj.')
        if declared[0] is not None and any(not math.isfinite(x) or not -80<=x<=80 for row in declared[:2] for x in row):
            raise ValueError('Měsíční teploty musí být konečné v podporovaném rozsahu −80 až 80°C.')
        # Basement has its separate H.2 row; this validator also runs in its
        # subclass. Its own calculation still owns the basement coefficients.
        if self.method=='ISO-13370:2017-basement':
            lag=1.
        else:
            df=self.wall_thickness_m+self.ground_conductivity_w_mk*(rsi+self.floor_resistance_m2k_w+self.exterior_surface_resistance_m2k_w)
            alternatives=edge_periodic_coefficients(self,df)
            controlling=min(alternatives,key=lambda e:e['coefficient_w_k']) if alternatives else None
            lag=controlling['external_lag_months'] if controlling else 1.
        if self.external_lag_months is not None and self.external_lag_months!=lag:
            raise ValueError('Časové zpoždění neodpovídá skutečnému umístění izolace a tabulce H.2.')
        self.external_lag_months=lag
        return self


def edge_periodic_coefficients(case,thickness):
    """H.4/H.5, distinct from the steady Annex D correction; read p47."""
    delta=case.periodic_penetration_depth_m
    rows=[]
    for edge in case.edge_insulation:
        extra_d=case.ground_conductivity_w_mk*(edge.thickness_m/edge.conductivity_w_mk-edge.thickness_m/case.ground_conductivity_w_mk)
        span=edge.width_or_depth_m*(2 if edge.orientation=='vertical' else 1)
        centre=math.exp(-span/delta)
        weighted=(1-centre)*math.log1p(delta/(thickness+extra_d))+centre*math.log1p(delta/thickness)
        rows.append(dict(orientation=edge.orientation,horizontal_location=edge.horizontal_location,
            coefficient_w_k=.37*case.exposed_perimeter_m*case.ground_conductivity_w_mk*weighted,
            external_lag_months=2. if edge.orientation=='vertical' or edge.horizontal_location=='external' else 1.,
            equation='H.5' if edge.orientation=='vertical' else 'H.4'))
    return rows


class SteadySlab(Model):
    """Steady branch without invented soil capacity or periodic temperatures."""
    method: Literal['ISO-13370:2017-steady-slab-annex-D']
    source_basis: Basis
    area_m2: float = Field(gt=0,le=1e6)
    exposed_perimeter_m: float = Field(gt=0,le=1e5)
    wall_thickness_m: float = Field(ge=0,le=5)
    floor_resistance_m2k_w: float = Field(ge=0,le=100)
    ground_conductivity_w_mk: float = Field(gt=0,le=20)
    interior_surface_resistance_m2k_w: float = Field(gt=0,le=2)
    exterior_surface_resistance_m2k_w: float = Field(ge=0,le=2)
    edge_insulation: list[EdgeInsulation] = Field(default_factory=list,max_length=20)


def steady_geometry(case):
    """Shared §7.1 and D.1–D.6 arithmetic for steady and periodic branches."""
    a, p, conductivity = case.area_m2, case.exposed_perimeter_m, case.ground_conductivity_w_mk
    characteristic = 2 * a / p
    internal_r = getattr(case,'thickness_internal_resistance_m2k_w',None)
    if internal_r is None:internal_r=case.interior_surface_resistance_m2k_w
    thickness = case.wall_thickness_m + conductivity * (
        internal_r + case.floor_resistance_m2k_w
        + case.exterior_surface_resistance_m2k_w)
    if thickness <= 0:
        raise ValueError('Ekvivalentní tloušťka zeminy musí být kladná.')
    u_base = (2 * conductivity / (math.pi * characteristic + thickness)
         * math.log1p(math.pi * characteristic / thickness)) if thickness < characteristic else (
             conductivity / (.457 * characteristic + thickness))
    edges=[]
    for edge in getattr(case, 'edge_insulation', []):
        if edge.conductivity_w_mk >= conductivity:
            raise ValueError('Okrajová izolace musí mít nižší vodivost než zemina.')
        extra_r=edge.thickness_m/edge.conductivity_w_mk-edge.thickness_m/conductivity
        extra_d=conductivity*extra_r
        span=edge.width_or_depth_m*(2 if edge.orientation=='vertical' else 1)
        psi=-conductivity/math.pi*(math.log1p(span/thickness)-math.log1p(span/(thickness+extra_d)))
        edges.append(dict(orientation=edge.orientation,additional_resistance_m2k_w=extra_r,
            additional_equivalent_thickness_m=extra_d,psi_w_mk=psi,
            source_basis=edge.source_basis.model_dump(mode='json')))
    edge_psi=min((e['psi_w_mk'] for e in edges),default=0.)
    # D.4 embeds the improvement in U. F.1/F.2 then use that SAME U;
    # adding the negative psi once more to a bridge would count it twice.
    u=u_base+p*edge_psi/a
    if u<=0:raise ValueError('Okrajová izolace vede k nekladnému U; detail není v podporovaném rozsahu přílohy D.')
    return dict(characteristic_dimension_m=characteristic,equivalent_thickness_m=thickness,
        uninsulated_edge_u_ground_w_m2k=u_base,edge_insulation=edges,
        edge_insulation_psi_w_mk=edge_psi,u_ground_w_m2k=u)


def calculate_steady(case: SteadySlab):
    geometry=steady_geometry(case)
    return dict(**geometry,method=case.method,engine=VERSION,
        implementation_sha256=IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        source_basis=case.source_basis.model_dump(),
        steady_coefficient_w_k=case.area_m2*geometry['u_ground_w_m2k'],
        periodic_flow_computed=False,edge_insulation_counted_in='distributed_U_once',
        energyplus_used=False,can_issue=False,full_czech_penb_validated=False)


def selected_hourly_resistance(case, *, physical_r, effective_r):
    """Keep the two documented source quantities distinct at assembly time."""
    mapping = getattr(case, 'hourly_resistance_mapping', None)
    return effective_r if mapping == 'effective_iso52016_eq48' else physical_r


def hourly_resistance_audit(*, u, interior_r, physical_r, ground_r, virtual_r,
                            nodal_r, area, u_scope, mapping=None, mapping_basis=None,
                            hourly_interior_r=None):
    """Expose the two ground-interface contracts without selecting a new one.

    ISO13370 F.1 uses the physical construction Rf; ISO52016 equation48
    calls its Rc the effective resistance from ISO13370 equation20. Merely
    replacing Rf by Rc while retaining F.1 adds the ground contribution
    twice. The current physical-layer network and that literal substitution
    are reported separately; neither numerical identity is method acceptance.
    The diagnostic does not select a method. An explicitly source-bound case
    may select either mapping; its actual nodal operand is reported below.
    """
    effective_r=1/u-interior_r
    # ISO13370 §6.4.3 requires the ISO6946 surface resistance in Eq20/F1.
    # The actual ISO52016 indoor film is a separate solver conductance.
    solver_r=interior_r if hourly_interior_r is None else hourly_interior_r
    current_series=math.fsum([solver_r,nodal_r,ground_r,virtual_r])
    literal_series=math.fsum([solver_r,effective_r,ground_r,virtual_r])
    return dict(
        method=('effective_Rc_plus_ground_and_virtual_layer' if mapping == 'effective_iso52016_eq48'
                else 'physical_layers_plus_ground_and_virtual_layer'),
        selected_resistance_mapping=mapping or 'physical_layers_annex_f',
        selection_explicit=mapping is not None,
        selection_basis=mapping_basis.model_dump(mode='json') if mapping_basis is not None else None,
        method_acceptance='unresolved_ISO13370_F1_ISO52016_eq48_interface',
        normative_mapping_verified=False,
        u_scope=u_scope,area_m2=area,u_ground_w_m2k=u,
        physical_construction_resistance_m2k_w=physical_r,
        effective_construction_resistance_eq20_m2k_w=effective_r,
        actual_nodal_construction_resistance_m2k_w=nodal_r,
        interior_surface_resistance_m2k_w=interior_r,
        eq20_F1_interior_surface_resistance_m2k_w=interior_r,
        hourly_solver_interior_surface_resistance_m2k_w=solver_r,
        solver_minus_F1_surface_resistance_m2k_w=solver_r-interior_r,
        half_metre_ground_resistance_m2k_w=ground_r,
        virtual_layer_resistance_m2k_w=virtual_r,
        actual_series_resistance_m2k_w=current_series,
        actual_series_u_w_m2k=1/current_series,
        actual_series_minus_declared_resistance_m2k_w=current_series-1/u,
        literal_effective_R_with_unchanged_F1=dict(
            nodal_construction_resistance_m2k_w=effective_r,
            series_resistance_m2k_w=literal_series,
            series_u_w_m2k=1/literal_series,
            extra_series_resistance_m2k_w=effective_r-nodal_r,
            extra_resistance_vs_physical_layers_m2k_w=effective_r-physical_r,
            used_as_solver_operand=mapping == 'effective_iso52016_eq48',
            accepted_normative_method=False),
        source_locators=['ISO13370:2017 6.4.3; 7.6 eq20; AnnexF eqF.1',
                         'ISO52016-1:2017 6.5.7.3 eq48/49; 6.5.8.2'],
        explanation='Static series closure checks the declared network only; the effective/physical resistance interface and applicable area must be accepted independently.')


def calculate(case: Slab):
    """Calc_GrFl D5:D18 and D21:O29; independent arithmetic, no Excel/VBA."""
    from .penb_ground_allocation import AllocatedSlab,calculate_room
    if isinstance(case,AllocatedSlab):return calculate_room(case)
    a, p, conductivity = case.area_m2, case.exposed_perimeter_m, case.ground_conductivity_w_mk
    geometry=steady_geometry(case)
    characteristic=geometry['characteristic_dimension_m'];thickness=geometry['equivalent_thickness_m']
    u_base=geometry['uninsulated_edge_u_ground_w_m2k'];u=geometry['u_ground_w_m2k']
    edges=geometry['edge_insulation'];edge_psi=geometry['edge_insulation_psi_w_mk']
    hourly_rsi=getattr(case,'hourly_interior_surface_resistance_m2k_w',None)
    if hourly_rsi is None:hourly_rsi=case.interior_surface_resistance_m2k_w
    normative=isinstance(case,ISOSlab)
    # Eq20 and F1 use the ISO13370/ISO6946 film, not the independently
    # specified hourly film used by the ISO52016 air/surface equations.
    f1_rsi=case.interior_surface_resistance_m2k_w if normative else hourly_rsi
    effective_r = 1 / u - f1_rsi
    nodal_r = selected_hourly_resistance(case, physical_r=case.floor_resistance_m2k_w,
                                       effective_r=effective_r)
    ground_r = .5 / conductivity
    virtual_r = effective_r - case.floor_resistance_m2k_w - ground_r
    if effective_r <= 0 or virtual_r <= 0:
        raise ValueError('Tento rozsah tabulky vyžaduje kladný efektivní a virtuální tepelný odpor; nelze nahradit nulou.')
    steady_h = a * u + p * case.perimeter_bridge_w_mk
    hpi = a * conductivity / thickness * math.sqrt(2 / ((1 + case.periodic_penetration_depth_m / thickness) ** 2 + 1))
    hpe = .37 * p * conductivity * math.log1p(case.periodic_penetration_depth_m / thickness)
    periodic_edges=edge_periodic_coefficients(case,thickness) if isinstance(case,ISOSlab) else []
    if periodic_edges:hpe=min(e['coefficient_w_k'] for e in periodic_edges)
    mean_delta = case.internal_mean_c - case.external_mean_c
    steady = steady_h * mean_delta
    monthly = []
    for month in range(1, 13):
        phase = month - case.minimum_temperature_month
        internal = case.internal_mean_c - case.internal_amplitude_k * math.cos(2 * math.pi * phase / 12)
        external = case.external_mean_c - case.external_amplitude_k * math.cos(2 * math.pi * phase / 12)
        periodic_i = -hpi * case.internal_amplitude_k * math.cos(2 * math.pi * (phase + case.internal_lead_months) / 12)
        periodic_e = hpe * case.external_amplitude_k * math.cos(2 * math.pi * (phase - case.external_lag_months) / 12)
        flow = steady + periodic_i + periodic_e
        harmonic_flow=flow
        if normative:
            # F.2 explicitly uses C.4, not the phase-shifted harmonic C.3.
            # When real monthly means are absent, C.1/C.2 define the declared
            # harmonic approximation; no measured monthly data are invented.
            if case.monthly_internal_temperatures_c is not None:
                internal=case.monthly_internal_temperatures_c[month-1]
                external=case.monthly_external_temperatures_c[month-1]
            periodic_i=-hpi*(case.internal_mean_c-internal)
            periodic_e=hpe*(case.external_mean_c-external)
            flow=a*u*mean_delta+p*case.perimeter_bridge_w_mk*(internal-external)+periodic_i+periodic_e
        # Perimeter bridge is separate from the distributed slab in hourly use.
        virtual = internal - (flow - p * case.perimeter_bridge_w_mk * mean_delta) / (a * u)
        monthly.append(dict(month=month, internal_temperature_c=internal, external_sinusoid_c=external,
            steady_flow_w=steady, internal_periodic_flow_w=periodic_i, external_periodic_flow_w=periodic_e,
            heat_flow_w=flow, virtual_temperature_c=virtual,
            harmonic_c3_heat_flow_w=harmonic_flow,
            annual_delta_coefficient_w_k=flow / mean_delta if mean_delta else None))
    return dict(engine=VERSION, method=case.method,implementation_sha256=IMPLEMENTATION_SHA256,
        input_sha256=hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
        source_basis=case.source_basis.model_dump(), characteristic_dimension_m=characteristic,
        uninsulated_edge_u_ground_w_m2k=u_base,edge_insulation=edges,
        edge_insulation_psi_w_mk=edge_psi,edge_insulation_counted_in='distributed_U_once',
        equivalent_thickness_m=thickness, u_ground_w_m2k=u, effective_floor_resistance_m2k_w=effective_r,
        nodal_floor_resistance_m2k_w=nodal_r if normative else effective_r,
        steady_coefficient_w_k=steady_h, internal_periodic_coefficient_w_k=hpi,
        external_periodic_coefficient_w_k=hpe, half_metre_ground_resistance_m2k_w=ground_r,
        edge_periodic_alternatives=periodic_edges,
        periodic_penetration_method=case.periodic_penetration_method if normative else 'EPB_source_declared',
        periodic_penetration_depth_m=case.periodic_penetration_depth_m,
        periodic_phase_lag_months=case.external_lag_months,
        virtual_boundary_method='F.2-from-C.4' if normative else 'EPB-source-harmonic-reproduction',
        monthly_temperature_method=('explicit_monthly_means' if case.monthly_internal_temperatures_c is not None else 'declared_C.1_C.2_harmonic_approximation') if normative else 'EPB_source_sinusoid',
        monthly_temperature_basis=case.monthly_temperature_basis.model_dump(mode='json') if normative and case.monthly_temperature_basis else None,
        half_metre_ground_capacity_j_m2k=.5 * case.ground_volumetric_capacity_j_m3k,
        virtual_layer_resistance_m2k_w=virtual_r, monthly=monthly,
        **(dict(hourly_resistance_audit=hourly_resistance_audit(u=u,interior_r=f1_rsi,
            physical_r=case.floor_resistance_m2k_w,ground_r=ground_r,
            virtual_r=virtual_r,nodal_r=nodal_r,
            area=a,u_scope='whole_uniform_slab',mapping=case.hourly_resistance_mapping,
            mapping_basis=case.hourly_interface_basis,hourly_interior_r=hourly_rsi)) if normative else {}),
        surface_resistance_audit=dict(equivalent_thickness_rsi_m2k_w=case.interior_surface_resistance_m2k_w,
            equivalent_thickness_rse_m2k_w=case.exterior_surface_resistance_m2k_w,
            virtual_layer_hourly_rsi_m2k_w=hourly_rsi,
            virtual_layer_F1_rsi_m2k_w=f1_rsi,
            effective_resistance_eq20_rsi_m2k_w=f1_rsi,
            hourly_film_is_F1_operand=not normative,
            floor_u_rse_m2k_w=getattr(case,'floor_u_exterior_surface_resistance_m2k_w',None)),
        warnings=(['Dílčí model rovnoměrné desky; národní vstupní volby a celý PENB nejsou tímto ověřené.'] if normative else ['EPB Calc_GrFl!D7 odkazuje na Input_GrFl!D28; použitý operand je výslovně zaznamenán. Nulové Rsi neodpovídá ISO 13370 vztahu (3) a slouží pouze reprodukci původního vzoru.']),
        reviewed_clause_scope=(['ISO 13370:2017 §6.7, §7.1, C.2/C.3, F.1/F.2 and H.2–H.5; ČSN508211 pp34–35,42,46–47 read2026-10-21']+(['ČSN EN ISO13370:2019 D.1–D.6, str37–38, čteno 2026-10-21'] if edges else [])) if normative else [],
        energyplus_used=False, can_issue=False, full_czech_penb_validated=False)
