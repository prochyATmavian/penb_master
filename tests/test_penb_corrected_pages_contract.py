"""Corrected source identities and reachable typed heater ports, without DB/PDE."""
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from scripts.penb_six_methods_test_api import app
from backend import penb_local_generation15316 as local
from backend import penb_cooling_storage_state as cold
from backend import penb_six_standards_sources as sources
from backend import penb_extended_methods as methods
from test_penb_local_generation_derived15316 import losses, derived, modulation, mod_generator, BASIS


def test_companion_photos_register_selected_annex_without_claiming_a_complete_standard():
    from backend import penb_compliance
    row=sources.user_document_observation('505310')
    assert row['printed_pages_read']==list(range(31,36))
    assert row['photographed_page_count']==5
    assert row['source_identity_kind']=='private_photo_intake_manifest_sha256'
    assert row['private_photos_retained'] and not row['public_redistribution']
    assert row['companion_report_is_not_normative_corrigendum']
    assert not row['complete_document_supplied'] and not row['full_text_read']
    assert not row['whole_PENB_accepted'] and not row['can_issue']
    standard=next(x for x in penb_compliance.register()['standards'] if x['catalogue_number']=='505310')
    assert standard['effective_from']=='2018-11-01'
    assert standard['access']['selected_user_source_locally_available']
    assert not standard['access']['full_text_locally_available']


@pytest.mark.parametrize('catalogue,expected_original,expected_new,module', [
    ('507306',[23,31],local.REPAIRED_SOURCE_SHA256,local),
    ('514567',[15],cold.REPAIRED_SOURCE_SHA256,cold),
])
def test_repaired_source_closes_only_identified_gaps_and_preserves_original_history(
        catalogue,expected_original,expected_new,module):
    row=sources.user_document_observation(catalogue)
    assert row['source_sha256']==expected_new
    assert row['known_photo_gaps_closed']
    assert row['missing_printed_pages']==row['duplicate_printed_pages']==[]
    assert row['original_source_quality']['missing_printed_pages']==expected_original
    original=getattr(module,'SOURCE_SHA256',getattr(module,'ORIGINAL_SOURCE_SHA256',None))
    assert row['original_source_quality']['source_sha256']==original
    assert set(expected_original)<=set(row['printed_pages_read'])
    assert len(row['repair_manifest_sha256'])==64
    assert not row['full_text_read'] and not row['whole_PENB_accepted'] and not row['can_issue']
    assert not row['complete_content_inventory_verified']
    # Callers cannot rewrite a retained observation by editing their response.
    row['missing_printed_pages'].append(999)
    assert sources.user_document_observation(catalogue)['missing_printed_pages']==[]


@pytest.mark.parametrize('operation,factory,calculate', [
    ('local_generator_loss_factors',losses,local.derive_loss_factors),
    ('local_generator_derived_onoff',derived,local.calculate_derived_onoff),
    ('local_generator_modulation_corrections',modulation,local.derive_modulation_corrections),
    ('local_generator_modulating',mod_generator,local.calculate_modulating),
    ('local_generator_fuel_rating',lambda:dict(source_basis=BASIS,quantity_unit='m3',
        measured_quantity_per_hour=1.5,net_calorific_value_kwh_per_quantity=10.,
        fuel_energy_basis='net_calorific_value'),local.fuel_input_rating),
])
def test_new_heater_ports_are_reachable_and_preserve_typed_calculation(operation,factory,calculate):
    payload=factory();before=deepcopy(payload)
    response=TestClient(app).post('/api/penb/extended-methods/calculate',
        json=dict(operation=operation,payload=payload))
    assert response.status_code==200,response.text
    assert response.json()==calculate(payload)
    assert payload==before
    assert not response.json()['can_issue']


@pytest.mark.parametrize('mutation',['extra_acceptance','missing_eq61_choice','wrong_power_basis'])
def test_new_heater_HTTP_refuses_silent_approval_interpretation_or_fuel_power_substitution(mutation):
    payload=mod_generator()
    if mutation=='extra_acceptance':payload['whole_PENB_accepted']=True
    elif mutation=='missing_eq61_choice':payload.pop('eq61_iteration')
    else:payload['corrections']['maximum']['nominal_power_basis']='useful_room_output'
    response=TestClient(app).post('/api/penb/extended-methods/calculate',
        json=dict(operation='local_generator_modulating',payload=payload))
    assert response.status_code==422,response.text


def test_all_new_operations_have_identical_MCP_HTTP_enums_and_keep_acceptance_separate():
    from integrations import mcp_server as bridge
    from typing import get_args,get_type_hints
    enum=set(get_args(get_type_hints(bridge.calculate_penb_extended_method)['operation']))
    assert len(enum)==26
    assert enum==set(methods.OPERATIONS)==set(get_args(methods.Operation))
    c=methods.contract()
    assert c['disclosed_source_interpretations_are_not_normative_acceptance']
    assert c['nonzero_energy_balance_residual_prevents_downstream_use']
    assert not c['whole_PENB_accepted'] and not c['can_issue']
