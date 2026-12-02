"""Explicit air-to-air opaque assemblies; no material or national defaults.

ISO 6946 simplified homogeneous/combined resistance method. Sections describe
the ACTUAL joint layout across all layers; independent layer fractions must not
be multiplied unless their crossing topology is known. Corrections are explicit
external inputs or bounded Annex F calculations. Full Czech release remains
unverified. Source notes contain no protected standard text.
"""
import hashlib
import json
import math
from pathlib import Path
from typing import Literal
from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from . import penb_construction_corrections as corrections
from . import penb_tapered
from decimal import Decimal,ROUND_HALF_UP

VERSION='iso6946-explicit-opaque-assembly-2'
SOURCE_HASHES={name:hashlib.sha256((Path(__file__).parent/name).read_bytes()).hexdigest() for name in ['penb_constructions.py','penb_construction_corrections.py','penb_tapered.py']}
IMPLEMENTATION_SHA256=hashlib.sha256(json.dumps(SOURCE_HASHES,sort_keys=True,separators=(',',':')).encode()).hexdigest()
ISO_URL='https://www.iso.org/standard/65708.html'
REFERENCE_URL='https://assets.gov.ie/static/documents/technical-guidance-document-l-conservation-of-fuel-and-energy-dwellings-2022.pdf'


class Layer(Model):
    id: str = Field(min_length=1,max_length=100)
    name: str = Field(min_length=1,max_length=200)
    thickness_m: float | None = Field(default=None,gt=0,le=5)


class DeclaredInsulation(Model):
    """Public Czech annex 5 C.1(c); category must come from product evidence."""
    method: Literal['cz264_annex5_simplified']
    declared_lambda_w_mk: float = Field(gt=0,le=10)
    moisture_category: Literal['absorbent','less_absorbent','non_absorbent']
    uplift_fraction: float = Field(ge=0,le=5)
    basis: Basis
    @model_validator(mode='after')
    def minimum(self):
        minimum={'absorbent':.07,'less_absorbent':.03,'non_absorbent':0}[self.moisture_category]
        if self.uplift_fraction<minimum:raise ValueError('Přirážka k deklarované vodivosti nedosahuje minima přílohy 5 C.1(c) vyhlášky 264/2020 Sb.')
        return self

    def design_lambda(self):return self.declared_lambda_w_mk*(1+self.uplift_fraction)


class Material(Model):
    name: str = Field(min_length=1,max_length=200)
    kind: Literal['solid_nonmetal','solid_metal','declared_resistance','air_layer']
    conductivity_w_mk: float | None = Field(default=None,gt=0,le=1000)
    resistance_m2k_w: float | None = Field(default=None,gt=0,le=200)
    declared_insulation: DeclaredInsulation | None = None
    basis: Basis
    @model_validator(mode='after')
    def value(self):
        if self.declared_insulation is not None:
            if self.kind!='solid_nonmetal' or self.resistance_m2k_w is not None:
                raise ValueError('Převod deklarované vodivosti vyžaduje pevnou nekovovou izolaci zadanou vodivostí.')
            calculated=self.declared_insulation.design_lambda()
            if self.conductivity_w_mk is not None and not math.isclose(self.conductivity_w_mk,calculated,rel_tol=0,abs_tol=1e-12):
                raise ValueError('Návrhová vodivost neodpovídá doložené deklarované hodnotě a přirážce; rozpor nelze přepsat.')
            self.conductivity_w_mk=calculated
        if (self.conductivity_w_mk is None)==(self.resistance_m2k_w is None):
            raise ValueError('Materiál vyžaduje právě jednu návrhovou vodivost nebo doložený tepelný odpor.')
        if self.kind in ['air_layer','declared_resistance'] and self.resistance_m2k_w is None:
            raise ValueError('Vzduchová nebo deklarovaná vrstva vyžaduje doložený odpor; vodivost vzduchu jej nenahrazuje.')
        return self


class Section(Model):
    id: str = Field(min_length=1,max_length=100)
    area_fraction: float = Field(gt=0,le=1)
    materials: dict[str,Material] = Field(min_length=1,max_length=50)


class Correction(Model):
    kind: Literal['air_voids','mechanical_fasteners','inverted_roof']
    status: Literal['not_applicable','calculated','unknown']
    delta_u_w_m2k: float | None = Field(default=None,ge=0,le=10)
    calculation: corrections.Calculation | None = Field(default=None,discriminator='method')
    note: str = Field(min_length=5,max_length=1500)
    basis: Basis | None = None
    @model_validator(mode='after')
    def known_value(self):
        if self.status=='calculated' and (self.basis is None or (self.delta_u_w_m2k is None)==(self.calculation is None)):
            raise ValueError('Vypočtená korekce vyžaduje zdroj a právě jednu dodanou hodnotu nebo parametry výpočtu.')
        if self.status!='calculated' and (self.delta_u_w_m2k is not None or self.calculation is not None):
            raise ValueError('Neznámá nebo nepoužitelná korekce nemá číselnou hodnotu; neznámé není nula.')
        if self.calculation is not None:
            expected='air_voids' if isinstance(self.calculation,corrections.AirVoids) else 'inverted_roof' if isinstance(self.calculation,corrections.InvertedRoof) else 'mechanical_fasteners'
            if self.kind!=expected:raise ValueError('Výpočtová metoda korekce neodpovídá jejímu druhu.')
        return self


class Assembly(Model):
    name: str = Field(min_length=1,max_length=200)
    scope: Literal['opaque_plane_air_to_air']
    source_basis: Basis
    input_status: Literal['documented','assumed','mixed']
    layout_note: str = Field(min_length=5,max_length=2000)
    surface_resistance_inside_m2k_w: float = Field(gt=0,le=10)
    surface_resistance_outside_m2k_w: float = Field(gt=0,le=10)
    surface_resistance_basis: Basis
    surface_boundary: Literal['explicit','outside_air','well_ventilated_cavity','inside_or_unheated'] = 'explicit'
    heat_flow: Literal['upward','horizontal','downward'] | None = None
    layers_outside_ventilation_excluded: bool | None = None
    layers: list[Layer] = Field(min_length=1,max_length=50)
    sections: list[Section] = Field(min_length=1,max_length=100)
    tapered_layer: penb_tapered.Tapered | None = None
    corrections: list[Correction] = Field(min_length=3,max_length=3)
    correction_policy: Literal['omit_when_below_three_percent','omit_when_not_exceeding_three_percent','apply_all']
    @model_validator(mode='after')
    def topology(self):
        keys={v.id for v in self.layers}
        if len(keys)!=len(self.layers) or len({s.id for s in self.sections})!=len(self.sections):
            raise ValueError('Vrstvy a tepelné cesty musí mít jedinečná ID.')
        if not math.isclose(math.fsum(s.area_fraction for s in self.sections),1,rel_tol=0,abs_tol=1e-10):
            raise ValueError('Plošné podíly skutečných tepelných cest musí mít součet 1; automaticky se nenormalizují.')
        for section in self.sections:
            if set(section.materials)!=keys:raise ValueError('Každá tepelná cesta musí obsahovat právě všechny vrstvy ve stejném uspořádání.')
            for layer in self.layers:
                mat=section.materials[layer.id]
                if mat.conductivity_w_mk is not None and layer.thickness_m is None:
                    raise ValueError('Výpočet z vodivosti vyžaduje tloušťku příslušné vrstvy.')
        if {c.kind for c in self.corrections}!={'air_voids','mechanical_fasteners','inverted_roof'}:
            raise ValueError('Je nutné výslovně posoudit vzduchové mezery, mechanické kotvy i obrácenou střechu.')
        if self.tapered_layer is not None:
            if self.tapered_layer.id in keys:raise ValueError('Spádová vrstva nesmí být zároveň započtená mezi rovnoměrnými vrstvami.')
            if any(c.calculation is not None and not isinstance(c.calculation,corrections.PointFasteners) for c in self.corrections):
                raise ValueError('Korekce spádové izolace vyžaduje samostatné doložené posouzení; nelze použít odpor rovnoměrného základu místo odporu celé spádové konstrukce.')
        if self.surface_boundary!='explicit':
            if self.heat_flow is None:raise ValueError('Konvenční povrchové odpory vyžadují směr tepelného toku.')
            ri={'upward':.10,'horizontal':.13,'downward':.17}[self.heat_flow]
            ro=.04 if self.surface_boundary=='outside_air' else ri
            if not math.isclose(self.surface_resistance_inside_m2k_w,ri,abs_tol=1e-12,rel_tol=0) or not math.isclose(self.surface_resistance_outside_m2k_w,ro,abs_tol=1e-12,rel_tol=0):
                raise ValueError('Povrchové odpory neodpovídají zvolené konvenční hranici a směru toku podle §6.8–6.9.4.')
            if self.surface_boundary=='well_ventilated_cavity' and self.layers_outside_ventilation_excluded is not True:
                raise ValueError('Silně větraná mezera vyžaduje výslovné vyloučení dutiny a všech vnějších vrstev z výpočtu odporu.')
        return self


def significant(value,digits=2):
    if value is None:return None
    n=Decimal(str(value))
    if not n:return '0'
    rounded=n.quantize(Decimal(1).scaleb(n.adjusted()-digits+1),rounding=ROUND_HALF_UP)
    return format(rounded.quantize(Decimal(1).scaleb(rounded.adjusted()-digits+1),rounding=ROUND_HALF_UP),'f')


def calculate(case:Assembly):
    films=case.surface_resistance_inside_m2k_w+case.surface_resistance_outside_m2k_w
    grid=[[s.materials[l.id].resistance_m2k_w if s.materials[l.id].resistance_m2k_w is not None
           else l.thickness_m/s.materials[l.id].conductivity_w_mk for l in case.layers] for s in case.sections]
    # A uniform metal sheet is a homogeneous layer; an insulation-bridging metal
    # section requires ISO 10211, and is never handled by this approximation.
    for j,l in enumerate(case.layers):
        materials=[s.materials[l.id] for s in case.sections]
        if any(m.kind=='solid_metal' for m in materials) and any(
                m.kind!='solid_metal' or not math.isclose(grid[i][j],grid[0][j],rel_tol=1e-12,abs_tol=0)
                for i,m in enumerate(materials)):
            raise ValueError('Kovový prvek přerušující izolaci vyžaduje podrobný výpočet ISO 10211; kombinovaná metoda jej nenahrazuje.')
    sections=[dict(id=s.id,area_fraction=s.area_fraction,total_resistance_m2k_w=films+math.fsum(grid[i])) for i,s in enumerate(case.sections)]
    upper=1/math.fsum(s['area_fraction']/s['total_resistance_m2k_w'] for s in sections)
    layers=[dict(id=l.id,name=l.name,equivalent_resistance_m2k_w=1/math.fsum(
        s.area_fraction/grid[i][j] for i,s in enumerate(case.sections))) for j,l in enumerate(case.layers)]
    lower=films+math.fsum(l['equivalent_resistance_m2k_w'] for l in layers)
    ratio=upper/lower
    if ratio>1.5+1e-12:raise ValueError('Poměr horní a dolní meze odporu přesahuje 1,5; je nutný podrobný výpočet místo kombinované metody.')
    if upper<lower-1e-10:raise ArithmeticError('Horní mez odporu je menší než dolní mez; nekonzistentní výpočet.')
    base_total=(upper+lower)/2
    tapered=penb_tapered.calculate(case.tapered_layer,base_total) if case.tapered_layer is not None else None
    base_upper,base_lower=upper,lower
    if tapered:
        upper=penb_tapered.calculate(case.tapered_layer,base_upper)['total_resistance_m2k_w']
        lower=penb_tapered.calculate(case.tapered_layer,base_lower)['total_resistance_m2k_w']
    total=tapered['total_resistance_m2k_w'] if tapered else base_total;u0=1/total
    known=all(c.status!='unknown' for c in case.corrections)
    details=[]
    for c in case.corrections:
        detail=corrections.calculate(c.calculation,case,grid,total) if c.calculation is not None else dict(method='external' if c.status=='calculated' else c.status,delta_u_w_m2k=c.delta_u_w_m2k if c.status=='calculated' else 0 if c.status=='not_applicable' else None)
        details.append(dict(kind=c.kind,status=c.status,basis=c.basis.model_dump() if c.basis else None,**detail))
    delta=math.fsum(c['delta_u_w_m2k'] for c in details if c['status']=='calculated')
    # §6.5.2 permits omission BELOW 3%; include equality conservatively.
    # The old policy spelling is retained as a deprecated input alias only.
    applied=delta if known and (case.correction_policy=='apply_all' or delta>=.03*u0) else 0 if known else None
    uc=u0+applied if known else None
    canonical=json.dumps(case.model_dump(mode='json'),ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    return dict(engine=VERSION,implementation_sha256=IMPLEMENTATION_SHA256,input_sha256=hashlib.sha256(canonical).hexdigest(),
        source_hashes=SOURCE_HASHES.copy(),
        source_basis=case.source_basis.model_dump(),scope=case.scope,input_status=case.input_status,
        upper_resistance_m2k_w=upper,lower_resistance_m2k_w=lower,total_resistance_m2k_w=total,
        base_total_resistance_m2k_w=base_total,tapered_layer_calculation=tapered,
        base_upper_resistance_m2k_w=base_upper,base_lower_resistance_m2k_w=base_lower,
        upper_lower_ratio=ratio,maximum_relative_error_percent=100*(upper-lower)/(2*total),
        uncorrected_u_w_m2k=u0,calculated_correction_sum_w_m2k=delta,
        applied_correction_w_m2k=applied,corrected_u_w_m2k=uc,correction_calculations=details,
        corrected_total_resistance_m2k_w=1/uc if uc is not None else None,
        corrected_component_resistance_m2k_w=1/uc-films if uc is not None else None,
        surface_boundary=case.surface_boundary,surface_convention_checked=case.surface_boundary!='explicit',
        czech_requirement_method_applicable=ratio<=1.25+1e-12,
        czech_requirement_method_basis='ČSN EN ISO 6946:2020 §6.7.2.1 NP5, str. 17; přesnější metoda při poměru nad 1,25.',
        reported=dict(u_w_m2k_two_significant_digits=significant(uc),total_resistance_m2k_w_two_decimals=format(Decimal(str(total)).quantize(Decimal('.01'),rounding=ROUND_HALF_UP),'f'),
            meaning='Výpočet používá nezaokrouhlená čísla; průkazné hodnocení českého požadavku vyžaduje podle NP4 o jedno platné místo více než jeho normová hodnota.'),
        all_corrections_resolved=known,sections=sections,layers=layers,
        conductivity_conversions=[dict(section_id=s.id,layer_id=l.id,design_lambda_w_mk=s.materials[l.id].conductivity_w_mk,
            **s.materials[l.id].declared_insulation.model_dump(mode='json'),source_url='https://e-sbirka.gov.cz/sb/2020/264',source_locator='Příloha 5 C.1(c), znění od 1. 9. 2024')
            for s in case.sections for l in case.layers if s.materials[l.id].declared_insulation is not None],
        full_czech_penb_validated=False,can_issue=False,
        unverified=[dict(id=c.kind,reason='Korekci '+c.kind+' nebylo možné ověřit, protože '+c.note.rstrip('. ')+'.') for c in case.corrections if c.status=='unknown'],
        limitations=['Metoda neřeší okna, dveře, zeminu ani kovové prvky přerušující izolaci; spádová vrstva vyžaduje výslovnou homogenní vodivost a geometrii se spádem nejvýše 5 %.',
            'Návrhové vodivosti, klasifikace provedení, dešťová data, odpory vzduchových vrstev a okrajové podmínky musí mít vlastní doložený původ; zapuštěné šikmé kotvy a souběh spádové vrstvy s přibližnou korekcí zůstávají nepodporované.',
            'Plošná tepelná kapacita a kondenzace se z tohoto výpočtu U neurčují; české národní volby a celý PENB zůstávají neověřené.'])


def schema():
    return dict(version=VERSION,assembly=Assembly.model_json_schema(),standard_url=ISO_URL,
        clauses=['ČSN EN ISO 6946:2020 §6.5–6.9.4, NP4/NP5; příloha E.1–E.8 pro spády nejvýše 5 %; příloha F.2/F.3.1, F.3.2 průchozí kolmé a šikmé a zapuštěné kolmé kotvy, F.4 jen XPS a otopná sezóna','České národní volby celého PENB a celý rozsah příloh zatím neověřeny'],
        independent_reference_url=REFERENCE_URL,full_czech_penb_validated=False,can_issue=False,
        meaning='Výpočet U z výslovných skladeb a skutečných plošných cest; žádné automatické hodnoty materiálů, podíly dřeva, filmy ani nulové neznámé korekce.')
