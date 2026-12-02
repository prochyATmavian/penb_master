"""Fresh selected-cooling source book must use its own method and origin."""
from copy import deepcopy
import pytest
from backend import penb_recovery_binding as binding,penb_pipeline_coupling as coupling
from test_penb_pipeline_services import selected_chain


@pytest.fixture(scope='module')
def coupled(selected_chain):
    cfg,case,_,services,profile=selected_chain
    result=coupling.coupled_systems(case,services,cfg,cooling=profile)
    compiled=dict(actual=case,services=deepcopy(services),configuration_sha256=binding.digest(cfg.model_dump(mode='json')),
        pipeline_cooling_profiles={'actual':profile.model_dump(mode='json')},pipeline_cooling_original_services=deepcopy(services))
    return cfg,compiled,result


def test_selected_source_is_recalculated_by_its_own_current_method(coupled):
    cfg,compiled,case=coupled
    r=binding.evaluate(cfg,compiled,case)
    assert r['verified'] and r['source_book_recomputed'],r
    assert not r['source_methods_accepted'] and not r['whole_PENB_accepted']


@pytest.mark.parametrize('drift',['origin','cooling_energy','source_profile','services'])
def test_selected_cooling_cannot_borrow_a_cached_book_or_foreign_origin(coupled,drift):
    cfg,compiled,case=deepcopy(coupled)
    if drift=='origin':case['systems']['selected_cooling_fixed_point_binding']['original_physical_input_sha256']='f'*64
    elif drift=='cooling_energy':case['systems']['end_uses']['cooling']+=1
    elif drift=='source_profile':compiled['pipeline_cooling_profiles']['actual']['services_sha256']='f'*64
    else:compiled['pipeline_cooling_original_services']['other_electricity_kwh'][0]+=1
    assert not binding.evaluate(cfg,compiled,case)['verified']
