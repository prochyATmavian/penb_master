"""Source-owned actual duct flow at the current native pressure/heat boundary.

Only all-outdoor room supply/extract without recirculation is bound here.
The existing thermal port owns supply state/conductance; this port supplies
the separately missing pressure imbalance, not a second sensible room gain.
"""
import hashlib,json,math
from typing import Annotated,Literal
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis
from .penb_pv15316 import Number
from . import penb_duct_leakage_flow as flow
from . import penb_pressure_airflow as pressure

YEAR,WARMUP=8760,744
METHOD='M5-detailed-actual-duct-room-pressure-binding-v1'
Digest=Annotated[str,Field(pattern=r'^[0-9a-f]{64}$')]
Flow=Annotated[Number,Field(ge=0,le=1e7)]
Vector=Annotated[list[Flow],Field(min_length=YEAR,max_length=YEAR)]


def _digest(v):
    return hashlib.sha256(json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


class Bound(Model):
    method:Literal['M5-detailed-actual-duct-room-pressure-binding-v1']
    source_basis:Basis
    role:Literal['actual','classification','requirement']
    zone_id:str=Field(min_length=1,max_length=100)
    physical_network_id:str=Field(min_length=1,max_length=100)
    climate_sha256:Digest
    source_profile_sha256:Digest
    hourly_flow_recipe_sha256:Digest
    source_flow_boundary:Literal['M5_Table27_common_reference_volume_and_density']
    site_altitude_m:Annotated[Number,Field(ge=-500,le=9000)]
    reference_density_kg_m3:Annotated[Number,Field(gt=0,le=10)]
    actual_room_supply_reference_m3_h:Vector
    actual_room_extract_reference_m3_h:Vector


class Preparation(Model):
    method:Literal['prepare-native-detailed-duct-pressure-v1']
    source_basis:Basis
    role:Literal['actual','classification','requirement']
    climate_sha256:Digest
    source_profile_sha256:Digest
    hourly_requests:list[flow.Request]=Field(min_length=YEAR,max_length=YEAR)

    @model_validator(mode='after')
    def clock_and_source(self):
        first=self.hourly_requests[0]
        for k,r in enumerate(self.hourly_requests):
            if r.hour_of_year!=k+1 or r.role!=self.role:
                raise ValueError('Potrubní roční recept musí mít vlastní roli a přesných8760 navazujících hodin bez přehazování.')
            if (r.physical_network_id,r.site_altitude_m,r.physical_thermal_zone_ids)!=(first.physical_network_id,first.site_altitude_m,first.physical_thermal_zone_ids):
                raise ValueError('Roční port musí zachovat fyzickou síť, hustotu a inventář jejích místností.')
        return self


def prepare(value):
    r=Preparation.model_validate_json(value.model_dump_json())if isinstance(value,Preparation)else Preparation.model_validate(value)
    first=r.hourly_requests[0];rows={z:dict(sup=[],eta=[])for z in first.physical_thermal_zone_ids}
    recipe_sha=_digest([q.model_dump(mode='json')for q in r.hourly_requests])
    for req in r.hourly_requests:
        book=flow.calculate(req)
        for zid,row in book['rooms'].items():
            rows[zid]['sup'].append(math.fsum([row['terminal_supply_m3_h'],row['supply_leak_into_room_m3_h']]))
            rows[zid]['eta'].append(math.fsum([row['terminal_extract_m3_h'],row['extract_leak_from_room_m3_h']]))
    rho=book['reference_density_kg_m3']
    return dict(method=r.method,input_identity_sha256=_digest(r.model_dump(mode='json')),
        bound_by_zone={z:Bound(method=METHOD,source_basis=r.source_basis,role=r.role,zone_id=z,
            physical_network_id=first.physical_network_id,climate_sha256=r.climate_sha256,
            source_profile_sha256=r.source_profile_sha256,hourly_flow_recipe_sha256=recipe_sha,
            source_flow_boundary=first.source_flow_boundary,site_altitude_m=first.site_altitude_m,
            reference_density_kg_m3=rho,actual_room_supply_reference_m3_h=v['sup'],actual_room_extract_reference_m3_h=v['eta']).model_dump(mode='json')for z,v in rows.items()},
        actual_AHU_water_coils_and_fans_calculated=False,full_normative_network_accepted=False,can_issue=False)


def validate(zone,p):
    d=p.duct_pressure_airflow
    if d is None:return
    if (d.role,d.zone_id,d.climate_sha256,d.source_profile_sha256)!=(p.role,p.zone_id,p.climate_sha256,p.source_profile_sha256):
        raise ValueError('Nejnovější tlakový potrubní port musí patřit stejnému zdroji, roli, místnosti a hodinovému klimatu jako skutečný přívod.')
    if p.recirculated_flow_m3_h is not None:
        raise ValueError('Tato nevyvážená potrubní vazba je celá venkovní; oběhový tok vyžaduje vlastní navazující metodu.')
    if zone.pressure_infiltration is None:
        raise ValueError('Nejnovější nevyvážený potrubní port potřebuje skutečný tlakový okraj místnosti, nikoli odhad doplňujícího vzduchu.')
    envelope=zone.pressure_infiltration.envelope
    altitude=envelope.altitude_density.altitude_m if envelope.altitude_density is not None else 0.
    if altitude!=d.site_altitude_m or not math.isclose(pressure.reference_density(envelope),d.reference_density_kg_m3,rel_tol=0.,abs_tol=1e-12):
        raise ValueError('Tlakové známé průtoky musí mít shodnou zdrojovou výšku a referenční hustotu.')
    if d.actual_room_supply_reference_m3_h!=p.eligible_flow_m3_h:
        raise ValueError('Tepelný přívod musí obsahovat stejné skutečné terminálové a unikající proudy jako tlaková bilance; nesmí je přidat dvakrát ani vynechat.')


def selected(zone):
    p=zone.active_ahu_supply
    return p is not None and p.duct_pressure_airflow is not None


def solve_hour(zone,hour,n,air_temperature_c,solver):
    p=zone.active_ahu_supply;d=p.duct_pressure_airflow if p is not None else None;k=(n-WARMUP)%YEAR
    return solver(pressure.Hour(outdoor_c=hour.temperature_c,indoor_c=float(air_temperature_c),
        site_wind_m_s=hour.wind_speed_m_s*zone.pressure_infiltration.wind_speed_multiplier,
        other_supply_reference_m3_h=d.actual_room_supply_reference_m3_h[k]if d is not None else 0.,
        other_extract_reference_m3_h=d.actual_room_extract_reference_m3_h[k]if d is not None else 0.))


def audit(zones):
    return {z.id:dict(physical_network_id=z.active_ahu_supply.duct_pressure_airflow.physical_network_id,
        hourly_flow_recipe_sha256=z.active_ahu_supply.duct_pressure_airflow.hourly_flow_recipe_sha256,
        source_profile_sha256=z.active_ahu_supply.duct_pressure_airflow.source_profile_sha256,
        actual_known_flow_is_not_guessed_makeup=True,second_sensible_room_gain_added=False,
        source=z.active_ahu_supply.duct_pressure_airflow.model_dump(mode='json'))for z in zones if selected(z)}


def contract():
    return dict(method=METHOD,preparation_request=Preparation.model_json_schema(),bound_schema=Bound.model_json_schema(),
        native_pressure_and_current_thermal_iteration_integrated=True,
        selected_scope='Actual all-outdoor room supply/extract from source M5 leakage books, current native pressure/temperature feedback, separate existing sensible supply port; no recirculation or annual AHU source production inferred.',
        annual_AHU_source_integration_complete=False,full_normative_network_accepted=False,can_issue=False)
