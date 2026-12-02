"""Original whole-opening area/edge thermal-transmittance calculation.

ISO10077-1:2017 component sum is cross-checked against a primary laboratory
report and ILNAS2024; the Czech catalogue confirms its2019 adoption. This
does not certify unread normative variants, component Uf/Up/Ug derivation,
the installation junction, or the completed constructions/PENB module.
"""
import hashlib
import json
import math
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Annotated, Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis

Positive=Annotated[float,Field(gt=0,le=1e6)]
Unit=Annotated[float,Field(ge=0,le=1)]
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCES=[dict(kind='Czech adoption identity',catalogue='507732',standard='ČSN EN ISO10077-1:2019 / idt ISO10077-1:2017',
    url='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=507732'),
    dict(kind='Current corrected normative preview',standard='ISO10077-1:2017, corrected2020-02',
        clauses=['1','6.3.1','6.3.2/table4'],
        url='https://standards.iteh.ai/catalog/standards/sist/82458b84-f4e5-43d1-b3f7-25121087c371/sist-en-iso-10077-1-2017'),
    dict(kind='Independent primary test report',title='ENSATEC247577, ENERGY70,2019-04-30',
        url='https://grupoayuso.org/wp-content/uploads/2021/12/Ensayo-Serie-ENERGY-70-CE-Termico-EN_ISO_10077-1.pdf',
        sha256='990645cf0028f674106045ff1fbf2a19e66134ce6b7ce7b94c421f97ea380b3b',pages=[2,3,4,5]),
    dict(kind='National standardization-body explanation',title='ILNAS, Research-driven approach to standardization2024,3.4.1',
        url='https://portail-qualite.public.lu/dam-assets/publications/normalisation/2024/technical-reports-research-driven-approach-to-standardization-october-2024.pdf',page=39)]


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def product_report_u(value):
    """ISO10077-1 §7.2.3: report two significant digits, retain raw physics.

    Decimal half-up is the explicit reporting tie convention used here; it
    is not an additional national choice and never changes a solver operand.
    """
    if not math.isfinite(value) or value <= 0:
        raise ValueError('Vykazované U musí být konečné a kladné.')
    number = Decimal(str(value))
    rounded = number.quantize(Decimal(1).scaleb(number.adjusted() - 1), rounding=ROUND_HALF_UP)
    # A carry (0.999 -> 1.0) changes the significant-digit exponent.
    rounded = rounded.quantize(Decimal(1).scaleb(rounded.adjusted() - 1), rounding=ROUND_HALF_UP)
    return dict(value_w_m2k=float(rounded), text_w_m2k=format(rounded, 'f'),
        significant_digits=2, rounding='decimal_half_up_for_reporting_only',
        unrounded_u_w_m2k=value, calculation_uses_unrounded_value=True,
        standard_clause='ČSN EN ISO10077-1:2019 §7.2.3')


class Frame(Model):
    id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    projected_area_m2: Positive
    u_w_m2k: Annotated[float,Field(gt=0,le=100)]


class Infill(Frame):
    kind: Literal['glazing','opaque_panel']
    solar_factor: Unit | None = None
    solar_factor_basis: Basis | None = None

    @model_validator(mode='after')
    def optics(self):
        if self.kind=='opaque_panel' and self.solar_factor is not None:
            raise ValueError('Neprůsvitný panel nemá solární propustnost zasklení.')
        if (self.solar_factor is None)!=(self.solar_factor_basis is None):
            raise ValueError('Solární činitel i jeho původ musí být zadané společně; chybějící g není nula.')
        return self


class Junction(Model):
    id: str = Field(min_length=1,max_length=100)
    source_basis: Basis
    kind: Literal['glazing_frame','panel_frame','glazing_bar']
    infill_id: str = Field(min_length=1,max_length=100)
    length_m: Positive
    # psi is a residual relative to the declared Uf/Ug areas. Its sign is
    # not constrained by the sum equation; total product conductance is.
    psi_w_mk: Annotated[float,Field(ge=-100,le=100)]
    already_in_component_u: Literal[False]


class Opening(Model):
    method: Literal['ISO10077-1-component-area-edge-sum']
    source_basis: Basis
    kind: Literal['window','door']
    door_use: Literal['pedestrian'] | None = None
    overall_projected_area_m2: Positive
    projection_convention: Literal['ISO10077-projected-frame-and-visible-infill-areas']
    component_conditions: Literal['all_components_at_the_same_declared_application_conditions']
    frames: list[Frame] = Field(min_length=1,max_length=100)
    infills: list[Infill] = Field(min_length=1,max_length=100)
    junctions: list[Junction] = Field(max_length=1000)
    all_infill_edges_assessed_basis: Basis
    solar_factor_definition: Literal['normal_incidence','already_angle_corrected'] | None = None
    incidence_correction_factor: Annotated[float,Field(gt=0,le=1)] | None = None
    incidence_correction_basis: Basis | None = None

    @model_validator(mode='after')
    def coherent(self):
        ids=[r.id for r in self.frames+self.infills+self.junctions]
        if len(ids)!=len(set(ids)):
            raise ValueError('Rámy, výplně a spáry musí mít jedinečná ID.')
        total=math.fsum(r.projected_area_m2 for r in self.frames+self.infills)
        if not math.isclose(total,self.overall_projected_area_m2,rel_tol=1e-10,abs_tol=1e-10):
            raise ValueError('Součet průmětů rámu a výplní musí odpovídat celé ploše otvoru; zaokrouhlené zdroje se nesmějí skrytě normalizovat.')
        infills={r.id:r for r in self.infills}
        for edge in self.junctions:
            if edge.infill_id not in infills:
                raise ValueError('Lineární spára odkazuje na neexistující výplň.')
            expected='panel_frame' if infills[edge.infill_id].kind=='opaque_panel' else 'glazing_frame'
            if edge.kind!=expected and not (edge.kind=='glazing_bar' and expected=='glazing_frame'):
                raise ValueError('Druh spáry neodpovídá připojené průsvitné či neprůsvitné výplni.')
        if self.kind=='window' and not any(r.kind=='glazing' for r in self.infills):
            raise ValueError('Neprůsvitná sestava není prosklené okno.')
        if (self.kind=='door')!=(self.door_use=='pedestrian'):
            raise ValueError('ISO10077-1 zahrnuje dveře pro pěší, nikoli průmyslová nebo garážová vrata; pro ně dodejte U podle příslušné výrobkové metody.')
        has_g=any(r.solar_factor is not None for r in self.infills)
        if has_g!=(self.solar_factor_definition is not None):
            raise ValueError('Přítomné g vyžaduje definici úhlových podmínek; chybějící g nemá úhlovou korekci.')
        if (self.incidence_correction_factor is None)!=(self.incidence_correction_basis is None):
            raise ValueError('Úhlový činitel a jeho doložený původ musí být zadané společně.')
        if self.incidence_correction_factor is not None and self.solar_factor_definition!='normal_incidence':
            raise ValueError('Korekce dopadu se smí přidat právě jednou, pouze ke g pro kolmý dopad.')
        return self


def calculate(raw):
    r=Opening.model_validate(raw)
    frames=[dict(id=s.id,area_m2=s.projected_area_m2,u_w_m2k=s.u_w_m2k,
        conductance_w_k=s.projected_area_m2*s.u_w_m2k) for s in r.frames]
    infills=[dict(id=s.id,kind=s.kind,area_m2=s.projected_area_m2,u_w_m2k=s.u_w_m2k,
        conductance_w_k=s.projected_area_m2*s.u_w_m2k) for s in r.infills]
    edges=[dict(id=s.id,kind=s.kind,infill_id=s.infill_id,length_m=s.length_m,
        psi_w_mk=s.psi_w_mk,conductance_w_k=s.length_m*s.psi_w_mk) for s in r.junctions]
    conductance=math.fsum(s['conductance_w_k'] for s in frames+infills+edges)
    if conductance<=0:raise ValueError('Součinitelé výplně a spár dávají nekladnou tepelnou vodivost celé sestavy.')
    area=r.overall_projected_area_m2;u=conductance/area
    glazing=[s for s in r.infills if s.kind=='glazing']
    glass_area=math.fsum(s.projected_area_m2 for s in glazing)
    supplied_optics=bool(glazing) and all(s.solar_factor is not None for s in glazing)
    raw_g=math.fsum(s.projected_area_m2*s.solar_factor for s in glazing)/area if supplied_optics else None
    optics=supplied_optics and (r.solar_factor_definition=='already_angle_corrected' or r.incidence_correction_factor is not None)
    effective_g=raw_g*(r.incidence_correction_factor or 1) if optics else None
    raw=r.model_dump(mode='json')
    implementation_fields=dict(kind=r.kind,u_w_m2k=u)
    if optics:
        # Main compilation recognizes a glazed door through glazing_optics,
        # not just its effective scalar g. Preserve the physical glass area
        # and the derived once-corrected weighted glass coefficient.
        implementation_fields.update(effective_solar_transmittance=effective_g,
            glazing_optics=dict(source_basis=dict(title='ISO10077 opening component optics transfer',
                edition='2026-10-31',sha256=digest(dict(input=raw,implementation=IMPLEMENTATION_SHA256)),
                locator='Area-weighted supplied glass factors; input SHA256 '+digest(raw)),
                glass_solar_transmittance=effective_g/(glass_area/area),glazing_fraction=glass_area/area,
                glass_g_basis='already_angle_corrected'))
    return dict(method=r.method,input=raw,input_sha256=digest(raw),implementation_sha256=IMPLEMENTATION_SHA256,
        u_w_m2k=u,product_report_u=product_report_u(u),
        total_conductance_w_k=conductance,overall_projected_area_m2=area,
        glazing_area_m2=glass_area,glazing_fraction=glass_area/area,
        frame_fraction=math.fsum(s.projected_area_m2 for s in r.frames)/area,
        opaque_panel_fraction=math.fsum(s.projected_area_m2 for s in r.infills if s.kind=='opaque_panel')/area,
        effective_solar_transmittance=effective_g,solar_optics_complete=optics,
        supplied_solar_transmittance_per_overall_area=raw_g,
        solar_factor_definition=r.solar_factor_definition,
        angular_correction_applied_once=r.incidence_correction_factor is not None,
        frames=frames,infills=infills,junctions=edges,sources=SOURCES,
        formula='U=(sum(A_frame*U_frame)+sum(A_infill*U_infill)+sum(length*psi))/A_total',
        source_scope_verified='Component-sum equation and supplied-operand arithmetic, not all ISO10077 variants.',
        implementation_fields=implementation_fields,
        component_U_or_psi_derived_here=False,installation_bridge_included=False,
        full_standard_method_accepted=False,whole_PENB_accepted=False,can_issue=False)


class Shutter(Model):
    method: Literal['ISO10077-declared-additional-shutter-resistance']
    source_basis: Basis
    opening_u_w_m2k: Annotated[float,Field(gt=0,le=100)]
    additional_resistance_m2k_w: Annotated[float,Field(ge=0,le=100)]
    resistance_basis: Basis
    closed_time_fraction: Unit
    operating_fraction_basis: Basis


def shutter(raw):
    s=Shutter.model_validate(raw)
    closed=1/(1/s.opening_u_w_m2k+s.additional_resistance_m2k_w)
    return dict(method=s.method,input=s.model_dump(mode='json'),
        u_open_w_m2k=s.opening_u_w_m2k,u_closed_w_m2k=closed,
        time_mean_u_w_m2k=(1-s.closed_time_fraction)*s.opening_u_w_m2k+s.closed_time_fraction*closed,
        average_is_not_hourly_main_input=True,actual_hourly_shutter_schedule_required=True,
        component_resistance_or_air_permeability_not_inferred=True,
        implementation_sha256=IMPLEMENTATION_SHA256,source=SOURCES,
        full_standard_method_accepted=False,whole_PENB_accepted=False,can_issue=False)


OPERATORS={'opening_transmittance_iso10077':(Opening,calculate),
    'opening_shutter_declared_resistance':(Shutter,shutter)}


def contract():
    return dict(sources=SOURCES,operations={k:dict(request=t.model_json_schema()) for k,(t,f) in OPERATORS.items()},
        no_component_material_defaults=True,unread_full_normative_variants_not_accepted=True,
        complete_constructions_module=False,can_issue=False)
