"""EN15316-3:2017 §6.4.3, explicit pipe geometry, equations 3–6.

Selected equations were re-read in the supplied Czech adoption505871;
no national table or guessed diameter, conductivity, heat-transfer coefficient
or equivalent length is selected automatically.
"""
import hashlib,math
from pathlib import Path
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis

SOURCE='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=505871'
USER_SOURCE_SHA256='1088c2ae9ec7d8fa1ee04d77703d35ae111b1d9fd37000896034aceab440eb4d'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def source_review():
    """Selected source reading is not whole-method or whole-PENB approval."""
    return dict(designation='ČSN EN 15316-3:2018 / EN 15316-3:2017',catalogue_number='505871',
        source_kind='user_provided_photographic_pdf',source_sha256=USER_SOURCE_SHA256,
        selected_clauses_read=True,full_text_read=False,reviewed_on='2026-10-27',
        clauses=['6.4.3 equations3–16','6.4.4 equations17–19','6.4.5 equations20–30',
            '6.4.6 equation31','6.4.7 equations32–35','7 quality reporting','Czech national foreword'],
        national_parameter_policy='Annex B defaults only where current Czech law or CSN does not override them; no automatic table selection in this explicit-input branch.',
        unresolved_source_interpretations=['Equation26 uses the reference-power expression in watts despite nearby kW notation; cited EU622/2012 unit convention is explicit.',
            'Printed equation34 has an unresolved sign/complement ambiguity; declared physical heat fractions are preserved and are not claimed as its normative default.'],
        full_method_verified=False,can_issue=False)


class Geometry(Model):
    method:Literal['insulated_air','embedded_insulated','bare_cylindrical','bare_approximate']
    source_basis:Basis
    pipe_outer_diameter_m:float=Field(gt=0,le=5)
    pipe_inner_diameter_m:float|None=Field(default=None,gt=0,le=5)
    insulation_thickness_m:float|None=Field(default=None,gt=0,le=2)
    insulation_conductivity_w_mk:float|None=Field(default=None,gt=0,le=100)
    pipe_conductivity_w_mk:float|None=Field(default=None,gt=0,le=1000)
    external_coefficient_w_m2k:float|None=Field(default=None,gt=0,le=1000)
    embedding_conductivity_w_mk:float|None=Field(default=None,gt=0,le=1000)
    centre_depth_m:float|None=Field(default=None,gt=0,le=100)

    @model_validator(mode='after')
    def complete(self):
        fields={'insulated_air':{'insulation_thickness_m','insulation_conductivity_w_mk','external_coefficient_w_m2k'},
            'embedded_insulated':{'insulation_thickness_m','insulation_conductivity_w_mk','embedding_conductivity_w_mk','centre_depth_m'},
            'bare_cylindrical':{'pipe_inner_diameter_m','pipe_conductivity_w_mk','external_coefficient_w_m2k'},
            'bare_approximate':{'external_coefficient_w_m2k'}}
        needed=fields[self.method]
        optional=set(type(self).model_fields)-{'method','source_basis','pipe_outer_diameter_m'}
        if any(getattr(self,k) is None for k in needed) or any(getattr(self,k) is not None for k in optional-needed):
            raise ValueError('Geometrie potrubí vyžaduje právě parametry zvolené metody: '+', '.join(sorted(needed)))
        if self.pipe_inner_diameter_m is not None and self.pipe_inner_diameter_m>=self.pipe_outer_diameter_m:
            raise ValueError('Vnitřní průměr musí být menší než vnější průměr potrubí.')
        if self.method=='embedded_insulated' and 2*self.centre_depth_m<self.pipe_outer_diameter_m+2*self.insulation_thickness_m:
            raise ValueError('Celé izolované potrubí se musí vejít pod povrch konstrukce.')
        return self


def transmittance(g:Geometry):
    d=g.pipe_outer_diameter_m
    if g.method=='bare_approximate':return math.pi*d*g.external_coefficient_w_m2k
    if g.method=='bare_cylindrical':
        resistance=math.log(d/g.pipe_inner_diameter_m)/(2*g.pipe_conductivity_w_mk)+1/(g.external_coefficient_w_m2k*d)
    else:
        outer=d+2*g.insulation_thickness_m
        resistance=math.log(outer/d)/(2*g.insulation_conductivity_w_mk)
        resistance+=(math.log(4*g.centre_depth_m/outer)/(2*g.embedding_conductivity_w_mk)
            if g.method=='embedded_insulated' else 1/(g.external_coefficient_w_m2k*outer))
    return math.pi/resistance


def calculate(g:Geometry):
    return dict(method=g.method,linear_transmittance_w_mk=transmittance(g),source_basis=g.source_basis.model_dump(mode='json'),
        reviewed_source=SOURCE,reviewed_locator='ČSN EN 15316-3:2018 §6.4.3, equations3–6, printed17; supplied Czech source505871',
        supplied_czech_source_review=source_review(),
        international_equation_reviewed=True,czech_national_choices_verified=False,
        full_czech_penb_validated=False,can_issue=False,implementation_sha256=IMPLEMENTATION_SHA256)
