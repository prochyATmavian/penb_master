"""Source-bound construction operands for the existing PENB intake/compiler.

This preparation step calculates values; it does not change the closed solver,
approve documents or substitute a manufacturer's Uw with Ug. Its returned
Input is validated by the real intake model and retains the source/calculation
identity. The unmodified workflow subsequently checks the source and U again.
"""
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis
from .penb_assessment_models import Construction, GlazingOptics, SkyView
from .penb_capacity import Capacity
from .penb_glazing_inclination import WindowU
from . import penb_constructions as opaque
from . import penb_construction_boundaries as boundaries
from . import penb_opening_transmittance as opening
from . import penb_opening_variants as variants
from . import penb_opening_record as opening_record
from .penb_window_shutters import ShutterControl
from .penb_product_application import Application as ProductApplication,Exact as ExactProduct,ExactOutline

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
Kind=Literal['wall','roof','floor','window','door','internal','attic-ceiling']


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),
        ensure_ascii=False,allow_nan=False).encode()).hexdigest()


class Declared(Model):
    method: Literal['documented_whole_element_U']
    source_basis: Basis
    u_w_m2k: Annotated[float,Field(gt=0,le=10)]
    scope: Literal['whole_element_air_to_air_including_surface_films']
    installation_bridge_included: Literal[False]
    glazing_presence: Literal['none','present']
    glazing_optics: GlazingOptics | None = None

    @model_validator(mode='after')
    def declared_optics(self):
        if (self.glazing_presence=='present')!=(self.glazing_optics is not None):
            raise ValueError('Přítomné zasklení vyžaduje doloženou optiku; neprůsvitný výrobek ji nepřebírá.')
        return self


class Opaque(Model):
    method: Literal['ISO6946-assembly']
    assembly: opaque.Assembly


class Ventilated(Model):
    method: Literal['ISO6946-ventilated-assembly']
    calculation: boundaries.VentilatedAssembly


class Opening(Model):
    method: Literal['ISO10077-component-sum']
    calculation: opening.Opening


class WindowSystem(Model):
    method: Literal['ISO10077-window-system']
    calculation: Annotated[variants.DoubleOpening | variants.CoupledOpening, Field(discriminator='method')]


class CapacityInput(Model):
    source_basis: Basis
    value_j_m2k: Annotated[float,Field(ge=0,le=1e7)] | None = None
    mass_class: Literal['I','E','IE','D','M'] | None = None
    calculation: Capacity | None = None

    @model_validator(mode='after')
    def exactly_one(self):
        if self.calculation is not None:
            if self.value_j_m2k is not None or self.mass_class is not None:
                raise ValueError('Kapacita se zadává doloženou hodnotou a třídou, nebo výpočtem; nikoli souběžně.')
        elif self.value_j_m2k is None or self.mass_class is None:
            raise ValueError('Doložená kapacita vyžaduje hodnotu i rozložení hmoty; U neurčuje tepelnou kapacitu.')
        return self


class WindowApplication(Model):
    source_basis: Basis
    declaration: Literal['installed_inclination','vertical_double_glazing','vertical_triple_glazing']
    tilt_deg: Annotated[float,Field(ge=0,le=180)]

    @model_validator(mode='after')
    def inclination_scope(self):
        if self.declaration!='installed_inclination' and self.tilt_deg>90:
            raise ValueError('Orientační přírůstky poznámky2 nejsou doložené pro převrácené zasklení; dodejte U pro skutečný sklon.')
        return self


class Absorptance(Model):
    value: Annotated[float,Field(ge=0,le=1)]
    source_basis: Basis


class Request(Model):
    id: str = Field(min_length=1,max_length=100)
    kind: Kind
    source: Declared | Opaque | Ventilated | Opening | WindowSystem = Field(discriminator='method')
    capacity: CapacityInput
    absorptance: Absorptance
    sky_view: SkyView | None = None
    window_application: WindowApplication | None = None
    opening_record_metadata: opening_record.Metadata | None = None
    thermal_shutter: ShutterControl | None = None
    opening_product_application: ProductApplication | None = Field(default=None,exclude_if=lambda value:value is None)
    zone_ids: list[str] = Field(max_length=1000)
    opening_ids: list[str] = Field(max_length=10000)
    uncertainty: str = Field(min_length=5,max_length=4000)
    existing_input_entry: dict | None = None

    @model_validator(mode='after')
    def real_element(self):
        if self.thermal_shutter is not None and self.kind!='window':
            raise ValueError('Tepelně-optické řízení okenice patří pouze skutečnému oknu.')
        if self.opening_product_application is not None:
            if self.kind not in ['window','door']:
                raise ValueError('Výrobkový podklad pro rozměr patří k oknu nebo dveřím.')
            if isinstance(self.source,(Opening,WindowSystem)):
                a=self.opening_product_application
                if not isinstance(a,(ExactProduct,ExactOutline)):
                    raise ValueError('Výpočet jedné velikosti nesmí vytvořit deklaraci stejného U pro celý rozměrový rozsah.')
                c=self.source.calculation
                area=c.outer_window.overall_projected_area_m2 if isinstance(c,variants.DoubleOpening) else c.overall_projected_area_m2
                from shapely.geometry import Polygon
                declared_area=a.width_m*a.height_m if isinstance(a,ExactProduct) else Polygon(a.outline_m).area
                if abs(area-declared_area)>1e-8:
                    raise ValueError('Celá plocha vypočtené výplně nesouhlasí se skutečnými zdrojovými rozměry výrobku.')
        if len(set(self.zone_ids))!=len(self.zone_ids) or len(set(self.opening_ids))!=len(self.opening_ids):
            raise ValueError('ID zón a otvorů se nesmějí opakovat.')
        if self.kind in ['window','door']:
            if not self.opening_ids or self.zone_ids:
                raise ValueError('Výplň se váže na skutečná ID otvorů, neprůsvitná plocha na ID zón.')
            if isinstance(self.source,(Opaque,Ventilated)):
                raise ValueError('Metoda ISO6946 se nepoužije pro celá okna ani dveře.')
        elif not self.zone_ids or self.opening_ids:
            raise ValueError('Neprůsvitná konstrukce vyžaduje skutečné zóny bez seznamu otvorů.')
        if isinstance(self.source,Opening) and self.source.calculation.kind!=self.kind:
            raise ValueError('Druh výplně v ISO10077 musí odpovídat konstrukci.')
        if isinstance(self.source,WindowSystem) and self.kind!='window':
            raise ValueError('Dvojitý nebo zdvojený okenní systém musí být přiřazen oknu.')
        if self.opening_record_metadata is not None:
            if not isinstance(self.source,(Opening,WindowSystem)):
                raise ValueError('Výpočtový záznam ISO10077 patří k vypočtené výplni; doložený výrobkový U má vlastní původní protokol.')
            opening_record.Request(calculation=self.source.calculation,metadata=self.opening_record_metadata)
            if self.thermal_shutter is not None and self.opening_record_metadata.shutter.applicability!='documented':
                raise ValueError('Zapojená hodinová okenice odporuje záznamu výrobku, který její přítomnost nedokládá.')
        if isinstance(self.source,Declared) and self.source.glazing_optics is not None and self.kind not in ['window','door']:
            raise ValueError('Optika průsvitné výplně nepatří do neprůsvitné konstrukce.')
        if (self.kind=='window')!=(self.window_application is not None):
            raise ValueError('Okno vyžaduje výslovné podmínky deklarace U a skutečný sklon; ostatní prvky nepřebírají korekci skla.')
        return self


def prepare(raw):
    r=Request.model_validate(raw)
    values=dict(kind=r.kind,absorptance=r.absorptance.value,sky_view_input=r.sky_view,thermal_shutter=r.thermal_shutter,
        opening_product_application=r.opening_product_application)
    calculation=None
    if isinstance(r.source,Opaque):
        calculation=opaque.calculate(r.source.assembly)
        values['assembly']=r.source.assembly
    elif isinstance(r.source,Ventilated):
        calculation=boundaries.ventilated_assembly(r.source.calculation)
        if not calculation['czech_requirement_method_applicable']:
            raise ValueError('Přenos větrané skladby do českého PENB nepřijme odporové meze nad1,25 podleNP5.')
        values['u_w_m2k']=calculation['u_w_m2k']
    elif isinstance(r.source,(Opening,WindowSystem)):
        calculation=(opening.calculate(r.source.calculation) if isinstance(r.source,Opening) else
            variants.double_window(r.source.calculation) if isinstance(r.source.calculation,variants.DoubleOpening)
            else variants.coupled_window(r.source.calculation))
        if (r.kind=='window' or calculation['glazing_area_m2']>0) and not calculation['solar_optics_complete']:
            raise ValueError('Přenos okna do PENB potřebuje všechna g i podmínky dopadu; nesmí převzít globální výchozí propustnost.')
        values.update(calculation['implementation_fields'])
    else:
        values['u_w_m2k']=r.source.u_w_m2k
        if r.source.glazing_optics is not None:values['glazing_optics']=r.source.glazing_optics
        if r.kind=='window' and r.source.glazing_optics is None:
            raise ValueError('Doložené Uw nestačí pro solární bilanci; doplňte g, podíl skla a úhlové podmínky.')
    if r.capacity.calculation is not None:
        values['capacity_input']=r.capacity.calculation
    else:
        values.update(capacity_j_m2k=r.capacity.value_j_m2k,mass_class=r.capacity.mass_class)
    if r.window_application is not None:
        application=r.window_application
        values['glazing_u_input']=WindowU(declared_u_w_m2k=values.pop('u_w_m2k'),**application.model_dump())
    construction=Construction.model_validate(values)
    technical_record=(opening_record.calculate(dict(calculation=r.source.calculation,
        metadata=r.opening_record_metadata)) if r.opening_record_metadata is not None else None)
    # The existing group is a transport context, never a physical operand.
    # Keep the calculation identity stable when the same preparation is merged
    # again into the source group it already produced.
    request=r.model_dump(mode='json',exclude={'existing_input_entry'});input_sha=digest(request)
    method=r.source.method
    basis=dict(title='Source-bound PENB construction '+r.id,edition='2026-10-31',
        sha256=digest(dict(input_sha256=input_sha,implementation_sha256=IMPLEMENTATION_SHA256)),
        locator=method+'; original request SHA256 '+input_sha+'; no source approval inferred')
    origin=(r.source.assembly.source_basis if isinstance(r.source,Opaque) else
        r.source.calculation.source_basis if isinstance(r.source,(Ventilated,Opening,WindowSystem)) else r.source.source_basis)
    fact=dict(id=r.id,kind='ceiling' if r.kind=='attic-ceiling' else r.kind,
        u_w_m2k=construction.u_w_m2k,method=method,
        source_basis=origin.model_dump(mode='json'),calculation_basis=basis,
        **(dict(opening_ids=r.opening_ids) if r.kind in ['window','door'] else dict(zone_ids=r.zone_ids)))
    if construction.effective_solar_transmittance is not None:
        fact['whole_opening_effective_solar_transmittance']=construction.effective_solar_transmittance
    if construction.glazing_optics is not None:
        optical=construction.glazing_optics
        fact.update(g_value=optical.glass_solar_transmittance,g_value_definition=optical.glass_g_basis,
            glazing_fraction=optical.glazing_fraction,
            incidence_correction_factor=optical.incidence_correction_factor)
        if r.kind=='window' and optical.glass_solar_transmittance==0:
            raise ValueError('Současný příjem proskleného okna vyžaduje kladné g skla; nulový příjem ze zavřené clony patří do řízení stínění, nikoli místo vlastnosti skla.')
    key='openings' if r.kind in ['window','door'] else 'opaque'
    # Import after the typed models: penb -> compliance -> model dependency.
    from .penb import Input
    input_entry=Input.model_validate(dict(key=key,status='derived',basis='calculation',
        value={('types' if key=='openings' else 'constructions'):[fact],
            'calculation':dict(constructions={r.id:construction.model_dump(mode='json')})},
        source_note=json.dumps(dict(calculation_basis=basis,source_request_sha256=input_sha,
            original_source_basis=origin.model_dump(mode='json'),
            absorbed_shortwave_basis=r.absorptance.source_basis.model_dump(mode='json'),
            capacity_basis=r.capacity.source_basis.model_dump(mode='json')),ensure_ascii=False),
        uncertainty=r.uncertainty,next_action='Přiřadit skutečné plochy a otvory, přidat zdroje do revize a ověřit celý použitý řetězec PENB.',
        availability='available'))
    if r.existing_input_entry is not None:
        old=Input.model_validate(r.existing_input_entry)
        if old.key!=key:
            raise ValueError('Novou konstrukci lze slučovat jen se stejnou skupinou podkladů opaque nebo openings.')
        if old.status not in ['documented','derived','normative'] or not isinstance(old.value,dict):
            raise ValueError('Neznámou či konfliktní skupinu nelze přeznačit za dořešenou jednou novou konstrukcí.')
        merged=old.model_dump(mode='json');value=deepcopy(merged['value'])
        list_key='types' if key=='openings' else 'constructions'
        rows=value[list_key];ids=[x.get('id') for x in rows]
        if any(not isinstance(x,str) or not x for x in ids) or len(ids)!=len(set(ids)):
            raise ValueError('Původní soupis konstrukcí vyžaduje jednoznačná neprázdná ID.')
        value[list_key]=[fact if x['id']==r.id else x for x in rows]
        if r.id not in ids:value[list_key].append(fact)
        calculation_fields=value.setdefault('calculation',{})
        if not isinstance(calculation_fields,dict) or not isinstance(calculation_fields.get('constructions',{}),dict):
            raise ValueError('Původní knihovna konstrukcí není platný objekt; nesmí být potichu nahrazena.')
        calculation_fields.setdefault('constructions',{})[r.id]=construction.model_dump(mode='json')
        sources=value.setdefault('construction_preparation_sources',{})
        if not isinstance(sources,dict):raise ValueError('Původní evidence přípravy konstrukcí není platný objekt.')
        sources[r.id]=dict(input_sha256=input_sha,original_source_basis=origin.model_dump(mode='json'),
            calculation_basis=basis,absorptance_basis=r.absorptance.source_basis.model_dump(mode='json'),
            capacity_basis=r.capacity.source_basis.model_dump(mode='json'),uncertainty=r.uncertainty)
        merged.update(value=value,status='derived',basis='calculation')
        # Existing source notes and refs remain intact. New bases reside next
        # to the exact construction ID instead of repeatedly appending prose.
        input_entry=Input.model_validate(merged)
    if technical_record is not None:
        entry=input_entry.model_dump(mode='json')
        records=entry['value'].setdefault('opening_calculation_records',{})
        if not isinstance(records,dict):
            raise ValueError('Evidence výpočtových záznamů výplní není platný objekt; nesmí být přepsána.')
        records[r.id]=technical_record
        input_entry=Input.model_validate(entry)
    return dict(construction_id=r.id,construction=construction.model_dump(mode='json'),
        source_fact=fact,input_entry=input_entry.model_dump(mode='json'),source_request=request,
        input_sha256=input_sha,implementation_sha256=IMPLEMENTATION_SHA256,
        calculation=calculation,technical_record=technical_record,derived_basis=basis,
        real_intake_model_checked=True,ordinary_compiler_operand=True,
        existing_group_merged=r.existing_input_entry is not None,
        preserves_other_constructions=True,
        independent_full_method_validation=False,whole_PENB_accepted=False,can_issue=False)


OPERATORS={'construction_prepare_input':(Request,prepare)}


def contract():
    return dict(operations={name:t.model_json_schema() for name,(t,f) in OPERATORS.items()},
        intake='Pass the returned input_entry to the existing revision-checked record_penb_inputs; preserve the source_request with the evidence.',
        no_project_mutation=True,no_capacity_inferred_from_U=True,
        no_unknown_g_replaced_by_default=True,no_rounded_U_in_calculation=True,
        complete_constructions_module=False,can_issue=False)
