"""Exact physical transformation tests with a real source book, no PDE PASS.

The thermal demand/temperature rows are prescribed integration operands.
These tests establish the source-to-room binding, not room physics or PENB.
"""
from copy import deepcopy
from functools import lru_cache
import hashlib

import pytest

from backend import penb_recovery_binding as binding,penb_internal_gains
from backend.epb_building import Building
from test_penb_thermal_store_integration import context


@lru_cache(maxsize=1)
def fixture():
    cfg,compiled,cases=deepcopy(context(False))
    case=cases['actual'];heat=case['systems']['recoverable_zone_kwh']
    raw=compiled['actual'].model_dump(mode='json')
    for zone in raw['zones']:
        for n,h in enumerate(zone['hours']):
            q=heat[zone['id']][(n-744)%8760]*1000
            if q<0:
                from backend.penb_thermal_store_acceptance import signed_gain_fraction
                h['internal_convective_fraction']=signed_gain_fraction(h['internal_gains_w'],
                    h['internal_convective_fraction'],q,zone['internal_convective_fraction'])
            elif h['internal_convective_fraction'] is not None:
                h['internal_convective_fraction']=penb_internal_gains.with_recoverable(
                    h['internal_gains_w'],h['internal_convective_fraction'],q)
            h['internal_gains_w']+=q
    case['physical_input']=Building.model_validate(raw)
    case['thermal']['input_sha256']=hashlib.sha256(case['physical_input'].model_dump_json().encode()).hexdigest()
    case['applied_recoveries_kwh']=deepcopy(heat)
    case['recoverable_loss_iterations']=2
    case['maximum_recoverable_iteration_difference_kwh']=0.
    return cfg,compiled,case


def test_source_prescribed_converged_transform_is_accepted_without_changing_geometry():
    cfg,compiled,case=fixture()
    r=binding.evaluate(cfg,compiled,case)
    assert r['verified'],r
    assert r['source_book_recomputed'] and r['unchanged_non_gain_operands_verified']
    assert not r['identity'] and not r['source_methods_accepted'] and not r['whole_PENB_accepted']
    assert not r['can_issue']


@pytest.mark.parametrize('mutation',['geometry','surface','climate','setpoint','base_gain',
    'mixture','warmup','applied','source_book','source_clock','configuration','services',
    'convergence','iteration','missing_zone','source_NaN'])
def test_only_exact_fresh_gain_transform_passes(mutation):
    cfg,compiled,case=deepcopy(fixture())
    physical=case['physical_input']
    if mutation=='geometry':physical.zones[0].floor_area_m2+=1
    elif mutation=='surface':physical.zones[0].surfaces[0].resistance_m2k_w+=.1
    elif mutation=='climate':physical.zones[0].hours[744].temperature_c+=1
    elif mutation=='setpoint':physical.zones[0].hours[744].heating_setpoint_c+=1
    elif mutation=='base_gain':physical.zones[0].hours[744].internal_gains_w+=1
    elif mutation=='mixture':physical.zones[0].hours[744].internal_convective_fraction=.99
    elif mutation=='warmup':physical.zones[0].hours[0].internal_gains_w+=1
    elif mutation=='applied':case['applied_recoveries_kwh']['Z1'][0]+=.01
    elif mutation=='source_book':case['systems']['annual_delivered_kwh']+=1
    elif mutation=='source_clock':case['systems']['hourly'][0]['hour_of_year']=2
    elif mutation=='configuration':cfg.hot_water.cold_c+=1
    elif mutation=='services':
        case['services']=deepcopy(compiled['services']);case['services']['zones']['Z1']['dhw_l'][0]+=1
    elif mutation=='convergence':case['maximum_recoverable_iteration_difference_kwh']=1e-3
    elif mutation=='iteration':case['recoverable_loss_iterations']=True
    elif mutation=='missing_zone':case['applied_recoveries_kwh'].pop('Z1')
    else:case['applied_recoveries_kwh']['Z1'][0]=float('nan')
    # An attacker can recalculate a hash; this must not approve other operands.
    case['thermal']['input_sha256']=hashlib.sha256(physical.model_dump_json().encode()).hexdigest()
    r=binding.evaluate(cfg,compiled,case)
    assert not r['verified'],(mutation,r)


def test_identity_cannot_omit_the_actual_nonzero_source_heat():
    cfg,compiled,case=deepcopy(fixture())
    case['physical_input']=compiled['actual'].model_copy(deep=True)
    case.pop('applied_recoveries_kwh')
    r=binding.evaluate(cfg,compiled,case)
    assert not r['verified']
    assert not r['source_methods_accepted']


def test_identity_cannot_hide_source_heat_behind_a_rehashed_physical_input():
    cfg,compiled,case=deepcopy(fixture())
    case['physical_input']=compiled['actual'].model_copy(deep=True)
    case['thermal']['input_sha256']=hashlib.sha256(case['physical_input'].model_dump_json().encode()).hexdigest()
    case['applied_recoveries_kwh']={z.id:[0.]*8760 for z in compiled['actual'].zones}
    assert not binding.evaluate(cfg,compiled,case)['verified']


def test_binding_does_not_mutate_base_or_source_book():
    cfg,compiled,case=deepcopy(fixture())
    old=binding.digest(dict(base=compiled['actual'].model_dump(mode='json'),
        physical=case['physical_input'].model_dump(mode='json'),systems=case['systems']))
    assert binding.evaluate(cfg,compiled,case)['verified']
    assert old==binding.digest(dict(base=compiled['actual'].model_dump(mode='json'),
        physical=case['physical_input'].model_dump(mode='json'),systems=case['systems']))
