"""Authored ISO 6946:2017 Annex E arithmetic, reviewed in ČSN 510854.

One homogeneous solid tapered layer over a separately calculated base.
Its geometry is explicit, so the 5% applicability limit is checked rather
than inferred from an average thickness. No copyrighted text is retained.
"""
import math
from decimal import Decimal,localcontext
from typing import Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis


class Rectangle(Model):
    shape: Literal['rectangle']
    length_along_fall_m: float = Field(gt=0,le=1e5)
    width_m: float = Field(gt=0,le=1e5)
    thickness_start_m: float = Field(ge=0,le=5)
    thickness_end_m: float = Field(ge=0,le=5)

    def geometry(self):
        return self.length_along_fall_m*self.width_m,abs(self.thickness_end_m-self.thickness_start_m)/self.length_along_fall_m,[self.thickness_start_m,self.thickness_end_m]


class Triangle(Model):
    shape: Literal['triangle']
    # Each vertex gives (x, y, insulation thickness); no average is substituted.
    vertices_m: list[tuple[float,float,float]] = Field(min_length=3,max_length=3)

    def geometry(self):
        (x0,y0,d0),(x1,y1,d1),(x2,y2,d2)=self.vertices_m
        det=(x1-x0)*(y2-y0)-(x2-x0)*(y1-y0)
        if not all(math.isfinite(v) for p in self.vertices_m for v in p) or abs(det)<1e-12:
            raise ValueError('Spádová trojúhelníková část vyžaduje konečné nekolineární vrcholy.')
        if any(not 0<=d<=5 for d in [d0,d1,d2]):raise ValueError('Tloušťka spádové izolace musí být mezi 0 a 5 m.')
        gx=((d1-d0)*(y2-y0)-(d2-d0)*(y1-y0))/det
        gy=((x1-x0)*(d2-d0)-(x2-x0)*(d1-d0))/det
        return abs(det)/2,math.hypot(gx,gy),[d0,d1,d2]


class Part(Model):
    id: str = Field(min_length=1,max_length=100)
    geometry: Rectangle | Triangle = Field(discriminator='shape')

    @model_validator(mode='after')
    def applicability(self):
        if self.geometry.geometry()[1]>.05+1e-12:
            raise ValueError('Spád přesahuje 5 %; příloha E vyžaduje numerickou metodu namísto těchto uzavřených vztahů.')
        return self


class Tapered(Model):
    method: Literal['iso6946_2017_annex_e']
    id: str = Field(min_length=1,max_length=100)
    name: str = Field(min_length=1,max_length=200)
    design_conductivity_w_mk: float = Field(gt=0,le=10)
    source_basis: Basis
    geometry_basis: Basis
    parts: list[Part] = Field(min_length=1,max_length=500)

    @model_validator(mode='after')
    def unique_parts(self):
        if len({p.id for p in self.parts})!=len(self.parts):raise ValueError('Spádové části vyžadují jedinečná ID.')
        return self


def _u(base,thickness,conductivity,rectangle):
    # Decimal avoids cancellation when E.2/E.3/E.4 approach equal thickness.
    # Precision depends only on inputs, never on an expected test value.
    ds=sorted(Decimal(str(d)) for d in thickness);lam=Decimal(str(conductivity))
    gaps=[d-ds[0] for d in ds if d!=ds[0]]
    with localcontext() as ctx:
        ctx.prec=max(64,40+max([abs(g.adjusted()) for g in gaps]+[0])*3)
        r0=Decimal(str(base))+ds[0]/lam
        r2=(ds[-1]-ds[0])/lam
        if not r2:return float(1/r0),'uniform_limit'
        log2=(1+r2/r0).ln()
        if rectangle:return float(log2/r2),'E.1'
        r1=(ds[1]-ds[0])/lam
        if not r1:return float(2/r2*((1+r0/r2)*log2-1)),'E.2'
        if r1==r2:return float(2/r2*(1-r0/r2*log2)),'E.3'
        log1=(1+r1/r0).ln()
        numerator=r0*r1*log2-r0*r2*log1+r1*r2*((r0+r2)/(r0+r1)).ln()
        return float(2*numerator/(r1*r2*(r2-r1))),'E.4'


def calculate(case:Tapered,base_resistance_m2k_w):
    if not math.isfinite(base_resistance_m2k_w) or base_resistance_m2k_w<=0:
        raise ValueError('Zbývající část konstrukce včetně obou filmů musí mít kladný odpor.')
    rows=[]
    for part in case.parts:
        area,slope,ds=part.geometry.geometry()
        u,clause=_u(base_resistance_m2k_w,ds,case.design_conductivity_w_mk,isinstance(part.geometry,Rectangle))
        average=math.fsum(ds)/len(ds)
        rows.append(dict(id=part.id,area_m2=area,slope_fraction=slope,minimum_thickness_m=min(ds),maximum_thickness_m=max(ds),
            mean_thickness_m=average,u_w_m2k=u,clause=clause,
            average_thickness_shortcut_u_w_m2k=1/(base_resistance_m2k_w+average/case.design_conductivity_w_mk)))
    total_area=math.fsum(p['area_m2'] for p in rows)
    u=math.fsum(p['area_m2']*p['u_w_m2k'] for p in rows)/total_area
    return dict(method=case.method,base_resistance_including_films_m2k_w=base_resistance_m2k_w,
        design_conductivity_w_mk=case.design_conductivity_w_mk,area_m2=total_area,parts=rows,
        uncorrected_u_w_m2k=u,total_resistance_m2k_w=1/u,clause='E.1–E.8',
        source_basis=case.source_basis.model_dump(),geometry_basis=case.geometry_basis.model_dump(),
        films_counted_once=True,average_thickness_substituted=False,
        protected_text_retained=False,full_czech_penb_validated=False,can_issue=False)
