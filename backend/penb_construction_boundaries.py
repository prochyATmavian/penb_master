"""ČSN EN ISO6946:2020 boundary and air-space operators, original code.

Reviewed from user-supplied catalogue510854 photographic text, pp20–22,
28–32. Only equations and data needed for these operators are implemented;
no material, installation quality or building evidence is invented.
Existing opaque-assembly equations and all legacy input defaults are intact.
"""
import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Annotated, Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_constructions as opaque,penb_tapered

SOURCE = dict(standard='ČSN EN ISO 6946:2020',catalogue='510854',
    supplied_pdf_sha256='831877ab1b25ea617f01fe15a01ee67afaec5f00089dce0345e0006c06f33845',
    reviewed_pages=[20,21,22,28,29,30,31,32])
Positive = Annotated[float, Field(gt=0, le=1e9)]
Fraction = Annotated[float, Field(ge=0, le=1)]
Temperature = Annotated[float, Field(ge=-100, le=150)]
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


class Protrusion(Model):
    source_basis: Basis
    material_conductivity_w_mk: Positive
    thermally_insulated: bool
    projected_area_m2: Positive
    actual_surface_area_m2: Positive

    @model_validator(mode='after')
    def areas(self):
        if self.projected_area_m2>self.actual_surface_area_m2:
            raise ValueError('Průmět výstupku nesmí přesahovat jeho skutečný povrch.')
        return self


class Surface(Model):
    method: Literal['ISO6946-table7','ISO6946-annexC']
    source_basis: Basis
    side: Literal['internal','external','still_air_at_ventilated_cavity']
    heat_flow: Literal['upward','horizontal','downward']
    mean_temperature_c: Temperature | None = None
    hemispherical_emissivity: Fraction | None = None
    surface_wind_m_s: Annotated[float, Field(ge=0,le=100)] | None = None
    protrusion: Protrusion | None = None

    @model_validator(mode='after')
    def choices(self):
        if self.method=='ISO6946-table7':
            if any(v is not None for v in [self.mean_temperature_c,self.hemispherical_emissivity,
                    self.surface_wind_m_s,self.protrusion]):
                raise ValueError('Tabulka7 nesmí potichu ignorovat zadané fyzikální podmínky povrchu.')
        else:
            if self.mean_temperature_c is None or self.hemispherical_emissivity is None:
                raise ValueError('PřílohaC vyžaduje střední teplotu a emisivitu.')
            if (self.side=='external')!=(self.surface_wind_m_s is not None):
                raise ValueError('Rychlost větru je potřebná právě pro vnější exponovaný povrch.')
        return self


def surface(raw):
    s=Surface.model_validate(raw)
    if s.method=='ISO6946-table7':
        resistance=.04 if s.side=='external' else dict(upward=.10,horizontal=.13,downward=.17)[s.heat_flow]
        convection=radiation=None;ratio=1.
        clauses=['6.8 / table7']
    else:
        convection=(4+4*s.surface_wind_m_s if s.side=='external'
            else dict(upward=5.,horizontal=2.5,downward=.7)[s.heat_flow])
        radiation=s.hemispherical_emissivity*4*5.67e-8*(s.mean_temperature_c+273.15)**3
        ratio=1.
        if s.protrusion is not None and s.protrusion.material_conductivity_w_mk>2.5 and not s.protrusion.thermally_insulated:
            ratio=s.protrusion.projected_area_m2/s.protrusion.actual_surface_area_m2
        resistance=ratio/(convection+radiation)
        clauses=['C.1 / C1–C6','C.2 / C7']
    return dict(method=s.method,input=s.model_dump(mode='json'),input_sha256=digest(s.model_dump(mode='json')),
        resistance_m2k_w=resistance,convective_coefficient_w_m2k=convection,
        radiative_coefficient_w_m2k=radiation,protrusion_projection_ratio=ratio,
        source=SOURCE,clauses=clauses,implementation_sha256=IMPLEMENTATION_SHA256,
        whole_PENB_accepted=False,can_issue=False)


class AirGap(Model):
    method: Literal['ISO6946-table8','ISO6946-annexD-layer','ISO6946-annexD-void']
    source_basis: Basis
    thickness_m: Annotated[float, Field(gt=0,le=.3)]
    heat_flow: Literal['upward','horizontal','downward']
    inclination_from_horizontal_deg: Annotated[float, Field(ge=0,le=90)]
    mean_temperature_c: Temperature
    temperature_difference_k: Annotated[float, Field(ge=0,le=200)]
    hot_surface_emissivity: Fraction
    cold_surface_emissivity: Fraction
    width_m: Positive
    length_m: Positive
    no_ventilation: Literal[True]
    glazing_or_frame_cavity: Literal[False]
    parallel_faces: Literal[True]

    @model_validator(mode='after')
    def applicability(self):
        if self.heat_flow=='horizontal' and self.inclination_from_horizontal_deg!=90:
            raise ValueError('Vodorovný tok v tomto operátoru přísluší svislé vzduchové vrstvě.')
        if self.method!='ISO6946-annexD-void' and min(self.width_m,self.length_m)<=10*self.thickness_m:
            raise ValueError('Velká vzduchová vrstva vyžaduje oba rozměry větší než desetinásobek tloušťky; pro dutinu použijteD.4.')
        if self.method=='ISO6946-annexD-void' and self.width_m>10*self.thickness_m:
            raise ValueError('D.4 vyžaduje zadaný malý příčný rozměr; velké vrstvy patří doD.2.')
        if self.method=='ISO6946-table8':
            if min(self.hot_surface_emissivity,self.cold_surface_emissivity)<.8:
                raise ValueError('Tabulka8 neplatí pro povrchy s nízkou emisivitou.')
            if self.inclination_from_horizontal_deg not in (0,90):
                raise ValueError('Pro obecný sklon použijte rovniciD.2 namísto výběru sloupce tabulky8.')
            if self.heat_flow!='horizontal' and self.inclination_from_horizontal_deg!=0:
                raise ValueError('Tabulkový svislý tok vyžaduje vodorovnou vrstvu.')
        return self


def air_gap(raw):
    s=AirGap.model_validate(raw);d=s.thickness_m
    if s.method=='ISO6946-table8':
        # Clause6.9.2 explicitly permits linear interpolation in thickness.
        thickness=[0,.005,.007,.010,.015,.025,.05,.1,.3]
        values=dict(upward=[0,.11,.13,.15,.16,.16,.16,.16,.16],
            horizontal=[0,.11,.13,.15,.17,.18,.18,.18,.18],
            downward=[0,.11,.13,.15,.17,.19,.21,.22,.23])[s.heat_flow]
        i=next(i for i in range(1,len(thickness)) if d<=thickness[i])
        resistance=values[i-1]+(values[i]-values[i-1])*(d-thickness[i-1])/(thickness[i]-thickness[i-1])
        convection=radiation=None;branches=['6.9.1–2 / table8 interpolation']
    else:
        delta=s.temperature_difference_k
        if delta<=5:
            horizontal=1.25;vertical=1.95 if s.heat_flow=='upward' else .12*d**(-.44)
        else:
            horizontal=.73*delta**(1/3)
            vertical=1.14*delta**(1/3) if s.heat_flow=='upward' else .09*delta**.187*d**(-.44)
        angle=s.inclination_from_horizontal_deg/90
        convection=max(.025/d,vertical+(horizontal-vertical)*angle)
        hr0=4*5.67e-8*(s.mean_temperature_c+273.15)**3
        if s.hot_surface_emissivity==0 or s.cold_surface_emissivity==0:
            radiation=0.
        else:
            denominator=1/s.hot_surface_emissivity+1/s.cold_surface_emissivity-1
            if s.method=='ISO6946-annexD-void':
                ratio=d/s.width_m
                # Rationalization avoids cancellation for a very narrow void.
                view=1+1/(math.hypot(1,ratio)+ratio)
                denominator+=2/view-1
            radiation=hr0/denominator
        resistance=1/(convection+radiation)
        branches=['D.1–D.4','tableD.1' if delta<=5 else 'tableD.2']
        if s.method=='ISO6946-annexD-void':branches.append('D.5–D.6')
    request=s.model_dump(mode='json')
    return dict(method=s.method,input=request,input_sha256=digest(request),resistance_m2k_w=resistance,
        convective_coefficient_w_m2k=convection,radiative_coefficient_w_m2k=radiation,
        source=SOURCE,clauses=branches,implementation_sha256=IMPLEMENTATION_SHA256,
        material=dict(name='Calculated air space '+s.method,kind='air_layer',resistance_m2k_w=resistance,
            basis=dict(title='ČSN EN ISO6946 calculated air-space resistance',edition='2020 / original implementation2026-10-31',
                sha256=digest(dict(input=request,implementation=IMPLEMENTATION_SHA256)),
                locator='Catalogue510854, '+', '.join(branches)+'; reproducible input SHA256 '+digest(request))),
        whole_PENB_accepted=False,can_issue=False)


class VentilatedAssembly(Model):
    method: Literal['ISO6946-ventilated-assembly']
    source_basis: Basis
    layer_order: Literal['inside_to_outside']
    unventilated_assembly: opaque.Assembly
    air_layer_id: str = Field(min_length=1,max_length=100)
    openings_mm2_per_unit: Annotated[float, Field(ge=0,le=1e8)]
    opening_reference: Literal['per_m_horizontal_length_vertical_layer','per_m2_surface_horizontal_layer']
    heat_flow: Literal['upward','horizontal','downward']
    limited_air_exchange_with_outdoors: Literal[True]
    no_air_exchange_with_inside: Literal[True]
    sheltered_outside_surface: Surface
    tapered_layer_position: Literal['inside_cavity','outside_cavity'] | None = None
    tapered_ventilation_distribution: Literal['uniform_over_assessed_surface'] | None = None
    well_ventilated_corrections: list[opaque.Correction] | None = Field(default=None,min_length=3,max_length=3)
    combined_delta_u_w_m2k: Annotated[float,Field(ge=0,le=10)] | None = None
    combined_correction_basis: Basis | None = None
    combined_correction_policy: Literal['apply_all','omit_when_below_three_percent'] | None = None

    @model_validator(mode='after')
    def layout(self):
        ids=[l.id for l in self.unventilated_assembly.layers]
        if self.air_layer_id not in ids or ids.index(self.air_layer_id)==0:
            raise ValueError('Větraná dutina musí být za alespoň jednou vnitřní vrstvou.')
        if any(s.materials[self.air_layer_id].kind!='air_layer' for s in self.unventilated_assembly.sections):
            raise ValueError('Zvolená větraná vrstva musí být vzduchová ve všech plošných cestách.')
        if self.sheltered_outside_surface.side not in ['internal','still_air_at_ventilated_cavity']:
            raise ValueError('Povrch u větrané mezery používá přestup pro klidný vzduch, nikoli venkovní vítr.')
        if self.sheltered_outside_surface.heat_flow!=self.heat_flow:
            raise ValueError('Směr přestupu u dutiny musí odpovídat směru tepelného toku skladby.')
        if (self.heat_flow=='horizontal')!=(self.opening_reference=='per_m_horizontal_length_vertical_layer'):
            raise ValueError('Otvory svislé vrstvy se vztahují k délce a vodorovné vrstvy k ploše; jednotky nejsou zaměnitelné.')
        tapered=self.unventilated_assembly.tapered_layer is not None
        if tapered!=(self.tapered_layer_position is not None):
            raise ValueError('Spádová vrstva potřebuje výslovnou polohu vůči dutině; bez vrstvy se její poloha nezadává.')
        if tapered!=(self.tapered_ventilation_distribution is not None):
            raise ValueError('Souběh spádu a větrání vyžaduje doložené rovnoměrné větrání po celé posuzované ploše; různé úseky se počítají odděleně.')
        opening=self.openings_mm2_per_unit
        active=any(c.status!='not_applicable' for c in self.unventilated_assembly.corrections)
        if opening>=1500 and active and self.well_ventilated_corrections is None:
            raise ValueError('Po odstranění dutiny a vnějších vrstev znovu posuďte všechny tři korekce; původní hodnoty se nesmějí zkopírovat.')
        if self.well_ventilated_corrections is not None:
            kinds=[c.kind for c in self.well_ventilated_corrections]
            if len(set(kinds))!=3 or set(kinds)!={'air_voids','mechanical_fasteners','inverted_roof'}:
                raise ValueError('Větraná větev vyžaduje úplné samostatné posouzení všech tří korekcí.')
            if any(c.status=='unknown' for c in self.well_ventilated_corrections):
                raise ValueError('Neznámá korekce větrané větve není nula.')
        combined=[self.combined_delta_u_w_m2k,self.combined_correction_basis,self.combined_correction_policy]
        if any(v is not None for v in combined) and not all(v is not None for v in combined):
            raise ValueError('Výsledná korekce slabě větrané skladby vyžaduje hodnotu, zdroj a politiku uplatnění.')
        if self.well_ventilated_corrections is not None:
            active=active or any(c.status!='not_applicable' for c in self.well_ventilated_corrections)
        if opening<=500 and self.well_ventilated_corrections is not None:
            raise ValueError('Nevětraná větev nepoužije druhé posouzení korekcí; nadbytečný vstup se nesmí ignorovat.')
        if 500<opening<1500 and active and self.combined_delta_u_w_m2k is None:
            raise ValueError('Slabé větrání interpoluje neopravované R; vliv kotev či jiných vad vyžaduje samostatné doložené posouzení pro tuto výslednou skladbu.')
        if not 500<opening<1500 and self.combined_delta_u_w_m2k is not None:
            raise ValueError('Souhrnná korekce po interpolaci patří pouze slabě větrané skladbě.')
        return self


def ventilated_assembly(raw):
    s=VentilatedAssembly.model_validate(raw);base=s.unventilated_assembly
    opening=s.openings_mm2_per_unit
    f=0. if opening<=500 else 1. if opening>=1500 else (opening-500)/1000
    kept=[]
    for layer in base.layers:
        if layer.id==s.air_layer_id:break
        kept.append(layer.id)
    exterior=surface(s.sheltered_outside_surface)
    well_raw=base.model_dump(mode='json')
    well_raw['layers']=[l for l in well_raw['layers'] if l['id'] in kept]
    for part in well_raw['sections']:part['materials']={k:v for k,v in part['materials'].items() if k in kept}
    if s.tapered_layer_position=='outside_cavity':well_raw['tapered_layer']=None
    if s.well_ventilated_corrections is not None:
        well_raw['corrections']=[c.model_dump(mode='json') for c in s.well_ventilated_corrections]
    elif f!=0:
        # Corrections of excluded outer layers are not reusable. For the
        # interpolation only UNCORRECTED R is consumed; its final correction
        # is a separately source-bound operand checked above.
        well_raw['corrections']=[dict(kind=c.kind,status='not_applicable',
            note='Diagnostic uncorrected resistance branch for Eq11, not a claim that final corrections vanish.') for c in base.corrections]
    well_raw.update(surface_resistance_outside_m2k_w=exterior['resistance_m2k_w'],
        surface_boundary='explicit',heat_flow=s.heat_flow,layers_outside_ventilation_excluded=True)
    unventilated=opaque.calculate(base) if f<1 else None
    well=opaque.calculate(opaque.Assembly.model_validate(well_raw)) if f>0 else None
    taper_result=None
    if f==0:
        resistance=unventilated['total_resistance_m2k_w'];u=unventilated['corrected_u_w_m2k']
        applied=unventilated['applied_correction_w_m2k']
    elif f==1:
        resistance=well['total_resistance_m2k_w'];u=well['corrected_u_w_m2k']
        applied=well['applied_correction_w_m2k']
    else:
        resistance=(1-f)*unventilated['total_resistance_m2k_w']+f*well['total_resistance_m2k_w']
        if base.tapered_layer is not None:
            # Eq11 is local R interpolation. Apply it BEFORE the AnnexE
            # area integration; averaging the two equivalent R values would
            # interchange a nonlinear integration and produce a different U.
            base_r=(1-f)*unventilated['base_total_resistance_m2k_w']+f*well['base_total_resistance_m2k_w']
            fraction=1. if s.tapered_layer_position=='inside_cavity' else 1-f
            adjusted=base.tapered_layer.model_copy(update={
                'design_conductivity_w_mk':base.tapered_layer.design_conductivity_w_mk/fraction})
            taper_result=penb_tapered.calculate(adjusted,base_r)
            resistance=taper_result['total_resistance_m2k_w']
            taper_result.update(equivalent_resistance_fraction=fraction,
                original_material_conductivity_w_mk=base.tapered_layer.design_conductivity_w_mk,
                adjusted_coefficient_is_not_a_material_property=True,
                local_R_interpolated_before_area_integration=True)
        delta=s.combined_delta_u_w_m2k or 0
        applied=delta if s.combined_correction_policy=='apply_all' or delta>=.03/resistance else 0
        u=1/resistance+applied
    if u is None:raise ValueError('Použitá větev skladby nemá dořešené korekce U.')
    return dict(method=s.method,input=s.model_dump(mode='json'),
        input_sha256=digest(s.model_dump(mode='json')),implementation_sha256=IMPLEMENTATION_SHA256,
        ventilation_regime='unventilated' if f==0 else 'well_ventilated' if f==1 else 'slightly_ventilated',
        well_ventilated_fraction=f,total_resistance_m2k_w=resistance,u_w_m2k=u,
        uncorrected_u_w_m2k=1/resistance,applied_correction_w_m2k=applied,
        corrected_total_resistance_m2k_w=1/u,
        tapered_ventilation_calculation=taper_result,
        czech_requirement_method_applicable=all(row['czech_requirement_method_applicable'] for row in [unventilated,well] if row is not None),
        retained_layer_ids=kept,excluded_for_well_ventilated=[l.id for l in base.layers if l.id not in kept],
        unventilated_result=unventilated,well_ventilated_result=well,
        sheltered_surface_result=exterior,source=SOURCE,clauses=['6.9.2–4 / Eq11'],
        whole_PENB_accepted=False,can_issue=False)


OPERATORS={'construction_surface_iso6946':(Surface,surface),
    'construction_air_gap_iso6946':(AirGap,air_gap),
    'construction_ventilated_assembly_iso6946':(VentilatedAssembly,ventilated_assembly)}


def contract():
    return dict(source=SOURCE,operations={k:dict(request=t.model_json_schema()) for k,(t,f) in OPERATORS.items()},
        integration='AirGap.material is a real existing opaque.Material operand; films and ventilated U feed explicitly prepared constructions.',
        complete_constructions_module=False,can_issue=False)
