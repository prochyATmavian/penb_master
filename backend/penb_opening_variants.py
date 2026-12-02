"""ISO 10077-1 window systems, read in the licensed Czech 2019 adoption.

Original implementation of 6.4.2.1.2/(4), 6.4.2.1.3/(5), D.1 and E.1.
The gas space is NOT an ISO 6946 opaque-wall cavity. Product U, edge psi
and combined solar properties remain independently sourced operands.
"""
import hashlib
import math
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_assessment_models import GlazingOptics
from . import penb_opening_transmittance as component

IMPLEMENTATION_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE = dict(standard='ČSN EN ISO 10077-1:2019 / ISO 10077-1:2017',
    catalogue='507732', sha256='495d95fb60be26f39feeee89f2e6e2e5ad7418ae10bb035fb96e178d6c60c66a',
    url='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=507732',
    review_route='Authorised Windows Reader/FileOpen visual reading',
    clauses=['6.4.2.1.2/(4)', '6.4.2.1.3/(5)', '6.4.2.2/(6)', 'C.1', 'D.1', 'E.1'],
    pages=[23, 24, 25, 30, 31, 32])
Positive = Annotated[float, Field(gt=0, le=100)]
Resistance = Annotated[float, Field(ge=0, le=100)]


class TypicalFilms(Model):
    method: Literal['ISO10077-D1-typical-films']
    source_basis: Basis
    glazing_inclination_from_horizontal_deg: Annotated[float, Field(ge=0, le=90)]
    surface_emissivity: Annotated[float, Field(ge=.8, le=1)]


class DeclaredFilms(Model):
    method: Literal['documented-component-surface-films']
    source_basis: Basis
    removed_inner_film_m2k_w: Positive
    removed_outer_film_m2k_w: Positive


Films = Annotated[TypicalFilms | DeclaredFilms, Field(discriminator='method')]


def films(raw):
    from pydantic import TypeAdapter
    r = TypeAdapter(Films).validate_python(raw)
    if isinstance(r, TypicalFilms):
        inner = .13 if r.glazing_inclination_from_horizontal_deg >= 60 else .10
        outer = .04
    else:
        inner, outer = r.removed_inner_film_m2k_w, r.removed_outer_film_m2k_w
    return dict(removed_inner_film_m2k_w=inner, removed_outer_film_m2k_w=outer,
        input=r.model_dump(mode='json'), source=SOURCE,
        low_emissivity_surface_not_approximated=True)


# E.1 nodes only. No unverified interpolation/extrapolation, gas substitution,
# inclined/triple-pane use, or opaque-air-gap fallback is permitted.
_E1 = {
    6: (.211, .191, .163, .132, .127),
    9: (.299, .259, .211, .162, .154),
    12: (.377, .316, .247, .182, .173),
    15: (.447, .364, .276, .197, .186),
    50: (.406, .336, .260, .189, .179),
}
_SURFACES = ('one_coated_e0.1', 'one_coated_e0.2', 'one_coated_e0.4',
    'one_coated_e0.8', 'both_uncoated')


class TableGap(Model):
    method: Literal['ISO10077-E1-air-space']
    source_basis: Basis
    thickness_mm: Literal[6, 9, 12, 15, 50]
    facing_surfaces: Literal['one_coated_e0.1', 'one_coated_e0.2',
        'one_coated_e0.4', 'one_coated_e0.8', 'both_uncoated']
    orientation: Literal['vertical']
    fill: Literal['air']
    ventilation: Literal['unventilated']
    mean_glazing_temperature_k: Literal[283]
    glazing_surface_temperature_difference_k: Literal[15]


class DeclaredGap(Model):
    method: Literal['documented-interglazing-space-resistance']
    source_basis: Basis
    resistance_m2k_w: Positive
    determination: Literal['EN673', 'ISO10292', 'ISO15099',
        'documented_numerical_calculation', 'measurement']
    actual_geometry_and_surface_conditions_basis: Basis
    excludes_surface_films: Literal[True]


Gap = Annotated[TableGap | DeclaredGap, Field(discriminator='method')]


def gap(raw):
    from pydantic import TypeAdapter
    r = TypeAdapter(Gap).validate_python(raw)
    resistance = (_E1[r.thickness_mm][_SURFACES.index(r.facing_surfaces)]
        if isinstance(r, TableGap) else r.resistance_m2k_w)
    return dict(resistance_m2k_w=resistance, input=r.model_dump(mode='json'),
        source=SOURCE, interpolated=False, opaque_air_gap_method_used=False)


class PairBoundary(Model):
    source_basis: Basis
    surface_films: Films
    interglazing_space: Gap
    perimeter_gap_mm: Annotated[float, Field(ge=0, le=1000)]
    excess_air_exchange_prevented: bool
    gap_control_basis: Basis
    component_u_conditions: Literal['individual_air_to_air_U_including_the_declared_surface_films']

    @model_validator(mode='after')
    def applicable_gap(self):
        if self.perimeter_gap_mm > 3 and not self.excess_air_exchange_prevented:
            raise ValueError('Mezera přes 3 mm bez doloženého omezení nadměrné výměny vzduchu vylučuje rovnice 4 a 5 ISO10077-1.')
        if isinstance(self.surface_films, TypicalFilms) and isinstance(self.interglazing_space, TableGap):
            if self.surface_films.glazing_inclination_from_horizontal_deg != 90:
                raise ValueError('Tabulka E.1 platí pouze pro svislé zasklení; nelze ji spojit se šikmými povrchy.')
        return self


def _pair(outer_u, inner_u, boundary):
    f = films(boundary.surface_films)
    rs = gap(boundary.interglazing_space)
    outer_r = 1 / outer_u - f['removed_inner_film_m2k_w']
    inner_r = 1 / inner_u - f['removed_outer_film_m2k_w']
    if outer_r <= 0 or inner_r <= 0:
        raise ValueError('U dílčího prvku není slučitelné s odečítaným povrchovým odporem; nelze opravit záporný odpor ořezáním.')
    total = math.fsum([outer_r, rs['resistance_m2k_w'], inner_r])
    return dict(u_w_m2k=1 / total, combined_resistance_m2k_w=total,
        outer_after_inner_film_removal_m2k_w=outer_r,
        inner_after_outer_film_removal_m2k_w=inner_r,
        films=f, interglazing_space=rs,
        formula='1/(1/U_outer-Rsi+R_space-Rse+1/U_inner)')


class GlazingPair(PairBoundary):
    method: Literal['ISO10077-1-coupled-glazing-equation5']
    outer_glazing_u_w_m2k: Positive
    outer_glazing_basis: Basis
    inner_glazing_u_w_m2k: Positive
    inner_glazing_basis: Basis


def glazing_pair(raw):
    r = GlazingPair.model_validate(raw)
    return dict(**_pair(r.outer_glazing_u_w_m2k, r.inner_glazing_u_w_m2k, r),
        method=r.method, result_scope='combined_glazing_Ug_not_whole_window_Uw',
        input=r.model_dump(mode='json'), input_sha256=component.digest(r.model_dump(mode='json')),
        implementation_sha256=IMPLEMENTATION_SHA256, source=SOURCE,
        solar_factor_inferred=False, whole_PENB_accepted=False)


class DoubleOpening(PairBoundary):
    method: Literal['ISO10077-1-double-window-equation4']
    kind: Literal['window'] = 'window'
    outer_window: component.Opening
    inner_window: component.Opening
    common_projected_area_basis: Basis
    solar_optics: GlazingOptics | None = None

    @model_validator(mode='after')
    def matching_windows(self):
        if any(w.kind != 'window' for w in (self.outer_window, self.inner_window)):
            raise ValueError('Rovnice dvojitého okna vyžaduje dvě okna, nikoli dveře.')
        if not math.isclose(self.outer_window.overall_projected_area_m2,
                self.inner_window.overall_projected_area_m2, rel_tol=1e-10, abs_tol=1e-10):
            raise ValueError('Dvojité okno vyžaduje doložený společný průmět; rozdílné plochy nelze skrytě normalizovat.')
        if self.solar_optics is not None and self.solar_optics.glazing_fraction <= 0:
            raise ValueError('Optika dvojitého okna musí obsahovat kladný společný podíl skla.')
        if self.solar_optics is not None:
            available = min(sum(i.projected_area_m2 for i in w.infills if i.kind == 'glazing')
                / w.overall_projected_area_m2 for w in (self.outer_window, self.inner_window))
            if self.solar_optics.glazing_fraction > available + 1e-10:
                raise ValueError('Společný průmět skla nemůže překročit prosklení žádného z dílčích oken.')
        return self


def double_window(raw):
    r = DoubleOpening.model_validate(raw)
    outer, inner = component.calculate(r.outer_window), component.calculate(r.inner_window)
    result = _pair(outer['u_w_m2k'], inner['u_w_m2k'], r)
    area = outer['overall_projected_area_m2']
    implementation = dict(kind='window', u_w_m2k=result['u_w_m2k'])
    effective_g = None
    if r.solar_optics is not None:
        implementation['glazing_optics'] = r.solar_optics.model_dump(mode='json')
        effective_g = (r.solar_optics.glass_solar_transmittance * r.solar_optics.glazing_fraction
            * (r.solar_optics.incidence_correction_factor or 1.))
    return dict(**result, method=r.method, input=r.model_dump(mode='json'),
        product_report_u=component.product_report_u(result['u_w_m2k']),
        input_sha256=component.digest(r.model_dump(mode='json')),
        implementation_sha256=IMPLEMENTATION_SHA256, source=SOURCE,
        outer_window=outer, inner_window=inner, overall_projected_area_m2=area,
        glazing_area_m2=area * r.solar_optics.glazing_fraction if r.solar_optics else None,
        solar_optics_complete=r.solar_optics is not None,
        effective_solar_transmittance=effective_g,
        implementation_fields=implementation, solar_factor_inferred=False,
        full_standard_method_accepted=False, whole_PENB_accepted=False, can_issue=False)


class CoupledInfill(Model):
    id: str = Field(min_length=1, max_length=100)
    source_basis: Basis
    kind: Literal['glazing']
    projected_area_m2: component.Positive
    glazing_pair: GlazingPair
    solar_factor: component.Unit | None = None
    solar_factor_basis: Basis | None = None

    @model_validator(mode='after')
    def paired_optics(self):
        if (self.solar_factor is None) != (self.solar_factor_basis is None):
            raise ValueError('Solární činitel celé dvojice skel vyžaduje vlastní zdroj; násobení dílčích g není odvození.')
        return self

    @property
    def u_w_m2k(self):
        return glazing_pair(self.glazing_pair)['u_w_m2k']


class CoupledOpening(component.Opening):
    method: Literal['ISO10077-1-coupled-window']
    kind: Literal['window']
    infills: list[CoupledInfill] = Field(min_length=1, max_length=100)
    frame_conditions: Literal['Uf_for_the_complete_coupled_frame_not_either_single_frame']
    junction_conditions: Literal['psi_for_the_complete_coupled_glazing_and_frame']


def coupled_window(raw):
    r = CoupledOpening.model_validate(raw)
    result = component.calculate(r)
    result.update(glazing_pairs={row.id: glazing_pair(row.glazing_pair) for row in r.infills},
        source=SOURCE, variant_implementation_sha256=IMPLEMENTATION_SHA256,
        source_scope_verified='6.4.2.1.3 equation5 for Ug, then component area/edge equation for Uw; independently sourced complete-frame Uf and edge psi.',
        complete_frame_u_inferred=False)
    return result


OPERATORS = {
    'opening_surface_films_iso10077': (TypicalFilms, films),
    'opening_air_space_iso10077': (TableGap, gap),
    'opening_coupled_glazing_iso10077': (GlazingPair, glazing_pair),
    'opening_double_window_iso10077': (DoubleOpening, double_window),
    'opening_coupled_window_iso10077': (CoupledOpening, coupled_window),
}
