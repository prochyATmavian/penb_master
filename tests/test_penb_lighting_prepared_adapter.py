"""A source-prepared factor import must not impersonate a geometry engine.

The existing complete-clock operands are source inputs; expected energy uses
the stated Eq7/Eq10 scalars or the unchanged older interface, not vendor data.
"""
from copy import deepcopy
from fractions import Fraction
import math
import sys

import pytest

from backend import penb_lighting as lighting
from test_penb_lighting_supplied_factors import operands


def prepared(spec):
    value=deepcopy(spec)
    for factors in [value.daylight_factors,value.reference_daylight_factors]:
        factors.external_daylight_method=lighting.PREPARED_DAYLIGHT_METHOD
    return lighting.ProjectLighting.model_validate(value.model_dump(mode='json'))


def test_typed_prepared_source_keeps_the_same_required_physical_and_source_contract(operands):
    spec,_,_=operands
    source=prepared(spec)
    schema=lighting.SuppliedDaylightFactors.model_json_schema()
    assert lighting.PREPARED_DAYLIGHT_METHOD in schema['properties']['external_daylight_method']['enum']
    assert {'external_method_source_basis','control_point','source_zone_id','evaluated_area_m2',
            'working_plane_height_m','spatial_basis','shading_source_basis','climate_sha256',
            'profile_sha256','calendar_sha256','time_basis','operating_time_source_basis',
            'purpose','hours'}<=set(schema['required'])
    assert source.daylight_factors.external_method_source_basis==spec.daylight_factors.external_method_source_basis
    assert not {'approved','verified','certified','can_issue'}&set(schema['properties'])


@pytest.mark.parametrize('reference',[False,True])
def test_preparation_label_cannot_change_any_of_8760_energy_or_gain_results(operands,reference):
    spec,profile,weather=operands
    before=spec.model_dump_json()
    original=lighting.project(spec,profile,weather,80.,.7,reference=reference,residential=True)
    imported=lighting.project(prepared(spec),profile,weather,80.,.7,reference=reference,residential=True)
    assert imported['hourly']==original['hourly']
    assert imported['total_kwh']==original['total_kwh']
    assert spec.model_dump_json()==before
    meta=imported['supplied_daylight_factors']
    assert meta['purpose']==('reference' if reference else 'actual')
    assert meta['input_adapter']=='source_prepared_hourly_FDS_FDC_operands'
    assert meta['external_daylight_algorithm_executed_by_this_engine'] is False
    assert meta['external_daylight_result_physical_accuracy_verified'] is False
    assert meta['external_preparation_method_certified_by_this_engine'] is False
    assert meta['ray_tracing_or_radiosity_claimed_by_adapter'] is False
    assert imported['can_issue'] is imported['full_daylight_model_executed'] is False


@pytest.mark.parametrize('supply,control,day,night',[
    ('0','0.8','0.3','0.2'),('0.6','0.8','0.3','0.2'),
    ('0.9','0.4','0.7','0.1'),('0.6','0.8','0','0'),
])
def test_prepared_fraction_oracle_has_independent_day_night_and_OFF(operands,supply,control,day,night):
    spec,profile,weather=operands
    spec=prepared(spec)
    n=next(i for i,(hour,row) in enumerate(zip(profile['hours'],weather))
           if row['illuminance_lx']>0 and hour['illuminance_lx'] and hour['lighting_usage'])
    for factors in [spec.daylight_factors,spec.reference_daylight_factors]:
        factors.hours[n].daylight_control_factor=float(control)
        factors.hours[n].daylight_time_fraction=float(day)
        factors.hours[n].night_time_fraction=float(night)
    spec.daylight_factors.hours[n].daylight_supply_factor=float(supply)
    result=lighting.project(spec,profile,weather,80.,.7)
    expected=Fraction(day)*(1-Fraction(supply)*Fraction(control))+Fraction(night)
    actual=result['hourly'][n]['whole_hour_daylight_factor']
    assert math.isclose(actual,float(expected),rel_tol=64*sys.float_info.epsilon,
                        abs_tol=64*sys.float_info.epsilon)


@pytest.mark.parametrize('mutation',['missing_method_source','approval','wrong_reference_control',
                                    'duplicate_clock','composed_FD','parallel_D'])
def test_prepared_source_does_not_bypass_existing_typed_boundaries(operands,mutation):
    raw=prepared(operands[0]).model_dump(mode='json')
    factors=raw['daylight_factors']
    if mutation=='missing_method_source':factors.pop('external_method_source_basis')
    elif mutation=='approval':factors['external_method_verified']=True
    elif mutation=='wrong_reference_control':raw['reference_daylight_factors']['hours'][0]['daylight_control_factor']=1.
    elif mutation=='duplicate_clock':factors['hours'][1]=deepcopy(factors['hours'][0])
    elif mutation=='composed_FD':factors['input_definition']='already_composed_FD'
    else:raw['unshaded_daylight_factor_percent']=1.
    with pytest.raises(ValueError):lighting.ProjectLighting.model_validate(raw)


def test_new_prepared_route_does_not_open_unreviewed_project_standby(operands):
    raw=prepared(operands[0]).model_dump(mode='json')
    raw['parameters']['controls_standby_power_w']=1.
    with pytest.raises(ValueError,match='kalendáře'):
        lighting.ProjectLighting.model_validate(raw)
