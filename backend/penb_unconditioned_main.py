"""Source-bound outside-envelope ztue inputs in the ordinary project path.

The neighbour is outside the assessed thermal geometry. Its source He and
direct gains are not inferred from a room name, guessed b or a duplicated
capacitive zone. Existing within-geometry unconditioned rooms are a separate
case. Actual/references rebuild Hiu from their own opaque interface U.
"""
import math,hashlib,json
from typing import Literal
from pydantic import Field
from .models import Model
from .penb_normative import Basis
from .penb_unconditioned import Buffer


class Films(Model):
    declared_own_film_m2k_w:float=Field(gt=0,le=2,allow_inf_nan=False)
    declared_neighbour_film_m2k_w:float=Field(gt=0,le=2,allow_inf_nan=False)
    hourly_neighbour_surface_coefficient_w_m2k:float=Field(gt=0,le=1000,allow_inf_nan=False)
    source_basis:Basis


class Interface(Model):
    source_basis:Basis
    actual:Films
    reference:dict[Literal['classification','requirement'],Films]=Field(min_length=1,max_length=2)
    adjacent:Literal['unheated_attic_uninsulated_roof','unheated_external']


class BoundNeighbour(Model):
    method:Literal['source-bound-external-unconditioned-neighbour-1']
    source_basis:Basis
    neighbour:Buffer
    interfaces:dict[str,Interface]=Field(min_length=1,max_length=1000)
    # ISO13789 characterization can differ from annual soil conditions.
    standardized_external_conductance_w_k:float=Field(ge=0,le=1e9,allow_inf_nan=False)
    standardized_external_conductance_basis:Basis
    outside_assessed_geometry_basis:Basis


def _layers(u,films):
    r=1/u-films.declared_own_film_m2k_w-films.declared_neighbour_film_m2k_w
    if r<=0:raise ValueError('Výplň hranice k nevytápěnému prostoru nemá kladný doložený odpor vrstev.')
    return r


def apply_actual(raw,envelope,neighbours,bridge_delta):
    meta={e['id']:e for e in envelope};zones={z['id']:z for z in raw['zones']}
    faces={s['id']:s for z in raw['zones'] for s in z['surfaces']};seen=set();models=[];rows=[]
    if len({n.neighbour.id for n in neighbours})!=len(neighbours):raise ValueError('Vnější nevytápění sousedé musejí mít jedinečná ID.')
    for item in neighbours:
        model=item.neighbour.model_copy(deep=True);hi={z:0. for z in model.zone_conductance_w_k}
        if set(hi)-set(zones):raise ValueError('Vnější nevytápěný soused odkazuje na neznámou upravovanou zónu.')
        for ident,binding in item.interfaces.items():
            if ident in seen or ident not in meta:raise ValueError('Rozhraní vnějšího nevytápěného souseda chybí nebo je přiřazené dvakrát.')
            seen.add(ident);e=meta[ident];s=faces[ident];zid=e['zone_id']
            if zid not in hi or e['boundary'] not in ('Outdoors','Adiabatic') or s['kind']!='opaque':
                raise ValueError('Tato větev vyžaduje skutečné neprůsvitné vnější rozhraní, bez přepisu zeminy nebo sluneční zahrady.')
            hi[zid]+=e['area_m2']*e['u_w_m2k']
            if e['boundary']!='Adiabatic':zones[zid]['thermal_bridges_w_k']-=e['area_m2']*bridge_delta
            s.update(boundary='external_unconditioned',buffer_id=model.id,
                resistance_m2k_w=_layers(e['u_w_m2k'],binding.actual),
                hce_w_m2k=binding.actual.hourly_neighbour_surface_coefficient_w_m2k,hre_w_m2k=0.,
                solar_absorptance=0.,window_solar_transmittance=0.,sky_view=0.,
                monthly_boundary_c=None,boundary_basis=None)
            e.update(boundary='ExternalUnconditioned',external_unconditioned_id=model.id,
                adjacent=binding.adjacent,interface_source_basis=binding.source_basis.model_dump(mode='json'))
            rows.append(dict(surface_id=ident,zone_id=zid,neighbour_id=model.id,
                own_layers_resistance_m2k_w=s['resistance_m2k_w'],source_basis=binding.source_basis.model_dump(mode='json')))
        for zid,total in hi.items():
            if total<=0:raise ValueError('Každá upravovaná zóna tohoto vnějšího souseda potřebuje své explicitní plošné rozhraní; samotná dodatečná vazba vyžaduje samostatné referenční vymezení.')
            expected=total+model.junction_conductance_w_k.get(zid,0.)
            if expected<=0 or any(not math.isclose(h,expected,rel_tol=0,abs_tol=1e-7) for h in model.zone_conductance_w_k[zid]):
                raise ValueError('Zdrojové Hiu nevytápěného souseda neodpovídá skutečným rozhraním A*U a samostatným tepelným vazbám; skrytý přenos vzduchu se nesmí doplnit odhadem.')
        models.append(model.model_dump(mode='json'))
    raw['external_unconditioned']=models
    return dict(method='source-bound-external-ztue-project-1',interfaces=rows,
        neighbour_count=len(models),second_capacitive_neighbour_created=False,
        national_or_independent_source_acceptance=False,can_issue=False)


def rebuild_reference(raw,envelope,neighbours,limits,purpose,bridge_delta):
    meta={e['id']:e for e in envelope};faces={s['id']:s for z in raw['zones'] for s in z['surfaces']}
    zones={z['id']:z for z in raw['zones']};models={b['id']:b for b in raw['external_unconditioned']};rows=[]
    for item in neighbours:
        b=models[item.neighbour.id];hi={z:0. for z in b['zone_conductance_w_k']};areas={z:0. for z in hi}
        for ident,binding in item.interfaces.items():
            if purpose not in binding.reference:raise ValueError('Pro nevytápěné rozhraní chybí vlastní referenční filmové podklady daného účelu.')
            e=meta[ident];s=faces[ident];f=binding.reference[purpose];zid=e['zone_id']
            s['resistance_m2k_w']=_layers(limits[ident],f)
            s['hce_w_m2k']=f.hourly_neighbour_surface_coefficient_w_m2k
            hi[zid]+=e['area_m2']*limits[ident];areas[zid]+=e['area_m2']
            # The old global reference bridge assignment included this face.
            # Move that contribution to its actual neighbouring environment.
            zones[zid]['thermal_bridges_w_k']-=e['area_m2']*bridge_delta
            rows.append(dict(surface_id=ident,purpose=purpose,reference_u_w_m2k=limits[ident],
                physical_r_m2k_w=s['resistance_m2k_w'],films=f.model_dump(mode='json')))
        b['junction_conductance_w_k']={z:a*bridge_delta for z,a in areas.items() if a*bridge_delta>0}
        b['zone_conductance_w_k']={z:[h+areas[z]*bridge_delta]*12 for z,h in hi.items()}
        basis=dict(original_neighbour_source=item.neighbour.source_basis.model_dump(mode='json'),purpose=purpose,
            reference_Hiu=b['zone_conductance_w_k'],reference_junctions=b['junction_conductance_w_k'],interfaces=rows)
        b['source_basis']=dict(title='Derived '+purpose+' reference neighbour coupling from its own interface U and prescribed bridge allowance',
            edition='264/2020+222/2024; ISO52016-1:2019+Opr1:2023',
            sha256=hashlib.sha256(json.dumps(basis,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest(),
            locator='Separate reference Hiu derivation; source external neighbour envelope and direct-gain facts retained.')
    return dict(purpose=purpose,interfaces=rows,actual_Hiu_not_inherited=True,
        external_neighbour_envelope_not_retrofitted=True,whole_PENB_accepted=False)


def characterization(case,neighbours,neighbour_id):
    source=next((x for x in neighbours if x.neighbour.id==neighbour_id),None)
    if source is None:raise ValueError('Chybí standardizované vymezení nevytápěného souseda.')
    model=next(x for x in case.external_unconditioned if x.id==neighbour_id)
    hi={z:values[0] for z,values in model.zone_conductance_w_k.items()}
    if any(any(abs(v-values[0])>1e-9 for v in values) for values in model.zone_conductance_w_k.values()):
        raise ValueError('Pro skalární Uem musí být samostatně stanovené charakterizační Hiu, nikoli odhad z proměnných ročních hodnot.')
    he=source.standardized_external_conductance_w_k;total=he+sum(hi.values())
    return dict(reduction_b=he/total,source_basis=source.standardized_external_conductance_basis.model_dump(mode='json'),
        external_conductance_w_k=he,internal_conductances_w_k=hi,
        distribution_factors={z:h/sum(hi.values()) for z,h in hi.items()},
        source_locator='ISO13789:2017 §7.5/9.2; ISO52016-1 §6.4.5.4 equations2–5',
        guessed_half_reduction_used=False,source_authenticated=False)
