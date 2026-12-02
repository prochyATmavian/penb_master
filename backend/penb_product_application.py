"""Adopt a whole-product declaration only within its sourced application.

Exact specimens and explicitly declared rectangular product ranges are
different routes. No EN14351 range, size tolerance or component Uf/Ug is
invented. An area-only application for a nonrectangular product requires its
own exact source outline; equal area alone does not establish applicability.
"""
import math
from typing import Annotated,Literal
from numbers import Real
from pydantic import Field,model_validator,BeforeValidator
from shapely.geometry import Polygon
from shapely.ops import unary_union
from shapely.affinity import translate
import numpy as np
from .models import Model
from .penb_normative import Basis

def number(value):
    if isinstance(value,bool) or not isinstance(value,Real) or not math.isfinite(float(value)):
        raise ValueError('Výrobkový rozměr nebo součinitel musí být konečné číslo, nikoli text či logická hodnota.')
    return float(value)


Number=Annotated[float,BeforeValidator(number)]
Positive=Annotated[Number,Field(gt=0,le=10000)]


class Common(Model):
    source_basis:Basis
    product_identifier:str=Field(min_length=1,max_length=500)
    actual_product_identity_basis:Basis
    declared_u_w_m2k:Annotated[Number,Field(gt=0,le=10)]
    value_scope:Literal['whole_product_U_including_surface_resistances']
    area_convention:Literal['overall_projected_opening_area']
    application_conditions_basis:Basis


class Exact(Common):
    method:Literal['source-exact-product-geometry']
    width_m:Positive
    height_m:Positive
    dimensions_basis:Basis


class DeclaredRange(Common):
    method:Literal['source-declared-product-size-range']
    minimum_width_m:Positive
    maximum_width_m:Positive
    minimum_height_m:Positive
    maximum_height_m:Positive
    # This must be a source declaration of fixed whole-product Uw for this
    # entire range/family, not the dimensions of a marketing illustration.
    fixed_U_across_declared_range_basis:Basis

    @model_validator(mode='after')
    def limits(self):
        if self.minimum_width_m>self.maximum_width_m or self.minimum_height_m>self.maximum_height_m:
            raise ValueError('Přípustný rozsah rozměrů výrobku má obrácené meze.')
        return self


class ExactOutline(Common):
    method:Literal['source-exact-product-outline']
    outline_m:list[tuple[float,float]]=Field(min_length=3,max_length=100)
    width_axis_world:tuple[float,float,float]
    height_axis_world:tuple[float,float,float]
    installed_axes_and_outline_basis:Basis

    @model_validator(mode='after')
    def coherent(self):
        a=np.array(self.width_axis_world);b=np.array(self.height_axis_world)
        if abs(float(a@a)-1)>1e-10 or abs(float(b@b)-1)>1e-10 or abs(float(a@b))>1e-10:
            raise ValueError('Zdrojové osy skutečného výrobku musí být ortonormální; přepis os nesmí změnit měřítko.')
        p=Polygon(self.outline_m)
        if not p.is_valid or p.area<=0:raise ValueError('Výrobkový podklad má neplatný skutečný obrys.')
        return self


Application=Annotated[Exact|DeclaredRange|ExactOutline,Field(discriminator='method')]


def check_product_value(application,construction):
    actual=(construction.glazing_u_input.declared_u_w_m2k if construction.glazing_u_input is not None
        else construction.u_w_m2k)
    if not math.isclose(application.declared_u_w_m2k,actual,rel_tol=1e-10,abs_tol=1e-10):
        raise ValueError('Deklarace použitelnosti uvádí jiné celé výrobkové U než přiřazená konstrukce; Ug ani zaokrouhlený údaj je nenahrazuje.')


def bind(doc,audit,configuration):
    applications={k:c.opening_product_application for k,c in configuration.constructions.items()
        if c.opening_product_application is not None}
    if not applications:return None
    from .geometry import thermal_rooms
    from . import energy_surfaces
    # Match the same authoritative cells as the surface compiler. Immutable
    # original scans may legitimately differ from subsequently reviewed plans.
    cells=energy_surfaces.spatial_cells(doc)[0] if energy_surfaces.enabled(doc) else thermal_rooms(doc)
    dimensions={};source_polygons={};roof_roots={}
    from .geometry import wall_edges
    for cell in cells:
        for opening in cell.openings:
            value=(opening.width,opening.height)
            if opening.id in dimensions and dimensions[opening.id]!=value:
                raise ValueError('Stejné zdrojové ID výplně má rozporné skutečné rozměry.')
            dimensions[opening.id]=value
            a,b=map(np.array,wall_edges(cell)[opening.wall]);axis=(b-a)/float(np.linalg.norm(b-a))
            left=a+axis*opening.offset;right=left+axis*opening.width;z=cell.elevation+opening.sill
            source_polygons[opening.id]=[[[*left,z],[*right,z],[*right,z+opening.height],[*left,z+opening.height]]]
    if any(isinstance(a,ExactOutline) for a in applications.values()):
        from . import roof_openings
        for pane in roof_openings.compile(doc)['openings']:
            ident=pane['source_opening_id'];roof_roots[pane['id']]=ident
            source_polygons.setdefault(ident,[]).append(pane['vertices'])
    rows=[];used=set()
    for opening in audit['openings']:
        key=opening['assigned_construction']
        if key not in applications:continue
        a=applications[key];check_product_value(a,configuration.constructions[key])
        aliases=opening.get('original_opening_ids',[opening['source_opening']])
        aliases=[*aliases,opening['source_opening'],opening.get('peer_opening')]
        aliases += [roof_roots[ident] for ident in aliases if ident in roof_roots]
        candidates=[ident for ident in aliases if ident in (source_polygons if isinstance(a,ExactOutline) else dimensions)]
        if not candidates:
            raise ValueError('Výrobkový podklad vyžaduje skutečné zdrojové rozměry otvoru, nikoli rozměry jeho numerického fragmentu: '+opening['source_opening'])
        for ident in sorted(set(candidates)):
            if isinstance(a,ExactOutline):
                polygons=[];depth=[];u=np.array(a.width_axis_world);v=np.array(a.height_axis_world);n=np.cross(u,v)
                for pane in source_polygons[ident]:
                    points=np.array(pane);depth.extend(points@n);polygons.append(Polygon(np.c_[points@u,points@v]))
                if max(depth)-min(depth)>1e-7:
                    raise ValueError('Zdrojové osy výrobku neleží ve skutečné rovině otvoru.')
                actual=unary_union(polygons);expected=Polygon(a.outline_m)
                x0,y0,x1,y1=actual.bounds;w,h=x1-x0,y1-y0
                actual=translate(actual,xoff=-x0,yoff=-y0)
                expected=translate(expected,xoff=-expected.bounds[0],yoff=-expected.bounds[1])
                valid=actual.symmetric_difference(expected).area<1e-8 and actual.hausdorff_distance(expected)<1e-8
            elif isinstance(a,Exact):
                w,h=dimensions[ident]
                valid=math.isclose(w,a.width_m,rel_tol=1e-10,abs_tol=1e-8) and math.isclose(h,a.height_m,rel_tol=1e-10,abs_tol=1e-8)
            else:
                w,h=dimensions[ident]
                valid=a.minimum_width_m<=w<=a.maximum_width_m and a.minimum_height_m<=h<=a.maximum_height_m
            if not valid:
                raise ValueError('Skutečné rozměry otvoru '+ident+' ('+str(w)+' × '+str(h)+'m) nejsou pokryté doloženým výrobkovým U; doplňte výpočet/deklaraci pro skutečný rozměr.')
            if (ident,key) not in used:
                used.add((ident,key));rows.append(dict(original_opening_id=ident,construction_id=key,
                    actual_width_m=w,actual_height_m=h,source=a.model_dump(mode='json'),
                    declared_unrounded_U_preserved=True,source_content_authenticated=False))
    return dict(method='source-bound-whole-product-application-1',rows=rows,
        actual_dimensions_checked=True,fragment_bounding_boxes_not_used=True,
        default_size_tolerance_or_adoption_range_inferred=False,
        product_field_model_recomputed=False,whole_PENB_accepted=False,can_issue=False)
