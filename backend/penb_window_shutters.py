"""Source-valued hourly shutter states; ISO52016 §6.5.8.3 and ISO10077 Eq6.

Only the window link changes. Outdoor films, sky exchange and opaque/PV
irradiance keep their own definitions. Optical gain ratio is an independent
whole-opening product input, never inferred from shutter thermal resistance.
"""
import hashlib
from pathlib import Path
from typing import Annotated, Literal
from pydantic import Field, StrictBool
from .models import Model
from .penb_normative import Basis

IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
SOURCE=dict(standard='ČSN EN ISO52016-1:2019 + Opr.1:2023; ČSN EN ISO10077-1:2019',
    clauses=['52016 §6.5.7.4/(51)', '52016 §6.5.8.3/(53)', '52016 G.2.2.1', '10077 §6.4.2.2/(6)'],
    reviewed_source_pages=dict(ISO52016_PDF=[83,84,85,195],ISO10077_PDF=[24,30]),
    closed_state_is_hourly_not_annual_mean=True)


class ShutterControl(Model):
    method: Literal['source-hourly-thermal-optical-shutter']
    source_basis: Basis
    additional_resistance_m2k_w: Annotated[float,Field(ge=0,le=100)]
    resistance_basis: Basis
    closed_to_open_solar_gain_ratio: Annotated[float,Field(ge=0,le=1)]
    solar_gain_ratio_basis: Basis
    thermal_and_optical_states_coincident: Literal[True]
    closed_hours: list[StrictBool] = Field(min_length=8760,max_length=8760)
    schedule_basis: Basis
    actual_product_geometry_and_application_basis: Basis


def closed(control,step):
    if type(step) is not int or not 0<=step<9504:
        raise ValueError('Okenice vyžaduje index0–9503 na společné ose744h předehřevu +8760h roku.')
    return control.closed_hours[(step-744)%8760]


def resistance(surface,step):
    c=getattr(surface,'thermal_shutter',None)
    return surface.resistance_m2k_w+(c.additional_resistance_m2k_w if c is not None and closed(c,step) else 0.)


def matrix_deltas(bindings,step):
    """Symmetric changes relative to the existing open-window base matrix."""
    changes=[]
    for surface,first,last in bindings:
        control=getattr(surface,'thermal_shutter',None)
        if control is None or not control.additional_resistance_m2k_w or not closed(control,step):continue
        delta=surface.area_m2*(1/(surface.resistance_m2k_w+control.additional_resistance_m2k_w)
            -1/surface.resistance_m2k_w)
        changes.append((int(first),int(last),delta))
    return tuple(changes)


def apply(matrix,changes):
    for first,last,delta in changes:
        matrix[first,first]+=delta;matrix[last,last]+=delta
        matrix[first,last]-=delta;matrix[last,first]-=delta


def prepare_project(zone_data,envelope,constructions):
    """Bind material-specific controls; different schedules need separate types."""
    from .penb_opening_transmittance import digest
    audit=[];zones={z['id']:z for z in zone_data}
    for row in envelope:
        control=constructions[row['construction']].thermal_shutter
        if control is None:continue
        if row['boundary']!='Outdoors' or row['construction_kind']!='window':
            raise ValueError('Hodinová venkovní okenice se váže pouze na venkovní okno, nikoli na zeminu nebo vnitřní výplň.')
        zone=zones[row['zone_id']]
        surface=next(s for s in zone['surfaces'] if s['id']==row['id'])
        signature=digest(control.model_dump(mode='json'))
        original=surface['solar_plane'];plane=original+'__actual_shutter_'+signature[:12]
        surface.update(thermal_shutter=control.model_dump(mode='json'),solar_plane=plane)
        for n,hour in enumerate(zone['hours']):
            ratio=control.closed_to_open_solar_gain_ratio if closed(control,n) else 1.
            hour['irradiation_w_m2'][plane]=hour['irradiation_w_m2'][original]*ratio
        base_u=constructions[row['construction']].u_w_m2k
        audit.append(dict(surface_id=row['id'],zone_id=row['zone_id'],construction=row['construction'],
            original_solar_plane=original,controlled_solar_plane=plane,
            input_sha256=signature,source_basis=control.source_basis.model_dump(mode='json'),
            open_u_w_m2k=base_u,closed_u_w_m2k=1/(1/base_u+control.additional_resistance_m2k_w),
            closed_hours=sum(control.closed_hours),warmup='Repeat final744h of the same annual control',
            thermal_link_updated_hourly=True,annual_mean_u_used=False,
            optical_ratio_independently_sourced=True,opaque_and_PV_irradiance_changed=False))
    return audit


def restore_reference_surface(surface,audit):
    if surface.pop('thermal_shutter',None) is None:return
    rows=[r for r in audit if r['surface_id']==surface['id']]
    if len(rows)!=1:raise ValueError('Referenci nelze obnovit bez jednoznačné vazby původní sluneční roviny před skutečnou okenicí.')
    surface['solar_plane']=rows[0]['original_solar_plane']
