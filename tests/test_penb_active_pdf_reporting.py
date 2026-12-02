"""Renderer contracts over actual v4 consumed source ports, no annual solver.

The independently extracted fixture is deliberately NOT a reconstructed full
result. It preserves the consumed source-port SUMMARY and its OUTER role,
actual full design from the genuine v4 calculated checkpoint and G rows from
its stored pipeline readiness. The source projection is not a full result.
"""
from copy import deepcopy
from fractions import Fraction
import gzip
import hashlib
import json
from pathlib import Path

import pytest

from backend import penb_assessment_pdf as pdf


ARTIFACTS=Path(__file__).resolve().parents[1]/'artifacts/penb-active-systems-2026-10-28'
FIXTURE=ARTIFACTS/'pdf-renderer-fix002/observed-changed-fixture-0be09.json'
FIXTURE_SHA='0be09ce21bc0f3a8600d029b96c62ec9047bb227ef9c651a2b68a86d9ff459ef'


@pytest.fixture
def partial():
    data=FIXTURE.read_bytes()
    assert hashlib.sha256(data).hexdigest()==FIXTURE_SHA
    value=json.loads(data)
    assert value['provenance']['checkpoint_sha256']=='5e20924ee26b911cc839c8a267144acdc5975b934ded6cb608e61b0236832671'
    assert value['provenance']['job_id']=='8bb9d4b5-006a-48cb-821a-9fded34bad62'
    assert value['provenance']['verbatim_stored_subtrees'] is True
    assert value['provenance']['role_added_or_inferred'] is False
    return value


def partial_result(value):
    return {'cases':{'actual':{'systems':{k:value[k] for k in ('active_systems_design','active_systems_source_ports')}}}}


def test_canonical_immutable_render_ready002_has_the_same_actual_consumed_operands(partial):
    from backend.penb_active_systems import digest
    path=ARTIFACTS/'intake-e2e/v4-full-checkpoint-independent-review001/actual-renderer-fixture002.json'
    data=path.read_bytes()
    assert hashlib.sha256(data).hexdigest()=='96238da541f2883cacf147302563384efb812a7b53d797c1a2b547dc817542a9'
    canonical=json.loads(data)
    assert canonical['checkpoint_phase']=='render_ready'
    assert canonical['checkpoint_sha256']=='855713971a295e0f773e973eb75680249d5323f914bd3612e5b36be39e97190e'
    assert canonical['source_engine_sha256']=='4e2cbf72de770d895cb8bc6deaef1519f711d195971fe1acc35ea6976bed0b85'
    source={k:partial[k] for k in ('active_systems_design','active_systems_source_ports')}
    assert digest(source)==digest(canonical['actual_systems'])
    assert digest(partial['Gtechnical'])==digest(canonical['Gtechnical'])
    full={'cases':{'actual':{'systems':canonical['actual_systems']}}}
    assert 'role' not in canonical['actual_systems']['active_systems_source_ports']['active_AHU']
    assert pdf.active_coil_heat_distribution_rows(full)==pdf.active_coil_heat_distribution_rows(partial_result(partial))


def test_actual_active_recovery_ignores_inherited_passive_annotation(partial):
    table=partial['Gtechnical'];row=table['ventilation'][0]
    assert row['heat_recovery_active_choice']=='source_bound_active_AHU'
    row['nominal_component_heat_recovery_efficiency']=.999
    row['heat_recovery_parameter_label']='WRONG OLD PASSIVE LABEL'
    row['heat_recovery_limitation']='WRONG OLD PASSIVE LIMITATION'
    row['heat_recovery_source_basis']={'title':'WRONG OLD PASSIVE SOURCE'}
    before=deepcopy(table)
    cell=pdf.ventilation_recovery_cell(row)
    notes=pdf.ventilation_recovery_notes(row,table)
    assert cell=='Hodinová aktivní VZT; vlastní bilance'
    assert len(notes)==1 and 'provozní teplotní parametr 0,000' in notes[0][0]
    assert 'WRONG OLD' not in repr(notes) and '0,999' not in cell+repr(notes)
    assert notes[0][1]==table['active_AHU'][0]['zones'][0]['recovery_source_basis']
    assert table==before


@pytest.mark.parametrize('field,value',[('active_system_id','other-unit'),('active_AHU_source_profile_sha256','0'*64),('zone_id','other-zone')])
def test_active_recovery_rejects_wrong_source_or_zone(partial,field,value):
    table=partial['Gtechnical'];row=table['ventilation'][0];row[field]=value
    with pytest.raises(ValueError):pdf.ventilation_recovery_notes(row,table)


def test_active_recovery_does_not_fall_back_to_passive_basis(partial):
    table=partial['Gtechnical'];table['active_AHU'][0]['zones'][0]['recovery_source_basis']=None
    with pytest.raises(ValueError,match='vlastní zdroj'):pdf.ventilation_recovery_notes(table['ventilation'][0],table)


def test_closed_legacy_and_passive_recovery_meanings_remain_selected():
    row={'present':True,'heat_recovery_active_choice':'legacy_scalar','declared_heat_recovery_efficiency':.7}
    assert pdf.ventilation_recovery_cell(row)=='0,700'
    assert pdf.ventilation_recovery_notes(row,{})==[]
    row.update(heat_recovery_active_choice='predictive_passive_component',nominal_component_heat_recovery_efficiency=.6,
        heat_recovery_parameter_label='Selected passive operand',heat_recovery_limitation='Selected domain',heat_recovery_source_basis={'title':'passive'})
    assert pdf.ventilation_recovery_cell(row)=='Návrhová η komponenty: 0,600'
    assert pdf.ventilation_recovery_notes(row,{})==[('Selected passive operand. Selected domain',{'title':'passive'})]


def test_exact_consumed_M5_ports_and_explicit_network_are_reported_without_room_losses(partial):
    r=partial_result(partial);before=deepcopy(r)
    ports=r['cases']['actual']['systems']['active_systems_source_ports']
    assert ports['role']=='actual' and 'role' not in ports['active_AHU']
    original=r['cases']['actual']['systems']['active_systems_design']['ahu']['actual']
    assert original['physical_input_sha256']!=ports['physical_input_sha256']
    assert ports['active_AHU']['source_profile_sha256']!=ports['active_AHU']['effective_profile_sha256']
    rows=pdf.active_coil_heat_distribution_rows(r)
    assert len(rows)==1 and rows[0]['service']=='heating'
    q=ports['active_AHU']['zones']['Z1']['annual']['coil_useful_heat_by_service_kwh']['heating']
    assert q>0 and rows[0]['useful_coil_heat_kwh']==q
    assert rows[0]['distribution_efficiency']==1.
    assert rows[0]['generator_heat_request_kwh']==q
    assert rows[0]['room_emission_efficiency_applicable'] is False
    # No legacy .89/.88 room multiplier may be applied to this useful coil.
    assert rows[0]['generator_heat_request_kwh']!=pytest.approx(q/.89/.88)
    assert r==before


@pytest.mark.parametrize('mutation',['missing_outer_role','wrong_outer_role','wrong_design_sha','wrong_H_port','wrong_HU_port','extra_summary_zone','duplicate_supply','extra_supply','missing_zero_purpose'])
def test_consumed_summary_requires_its_real_outer_envelope_and_exact_ports(partial,mutation):
    from backend.penb_active_systems import digest
    r=partial_result(partial);s=r['cases']['actual']['systems'];ports=s['active_systems_source_ports'];book=ports['active_AHU']
    if mutation=='missing_outer_role':
        ports.pop('role');book['role']='actual'  # A full-book-looking role cannot repair the envelope.
    elif mutation=='wrong_outer_role':ports['role']='classification'
    elif mutation=='wrong_design_sha':ports['design_sha256']='0'*64
    elif mutation=='wrong_H_port':ports['heating_coil_generator_need_kwh']+=1.
    elif mutation=='wrong_HU_port':ports['humidity_coil_generator_need_kwh']=1.
    elif mutation=='extra_summary_zone':book['zones']['UNSERVED']=deepcopy(book['zones']['Z1'])
    elif mutation in ('duplicate_supply','extra_supply'):
        added=deepcopy(s['active_systems_design']['coil_supplies']['actual'][0])
        if mutation=='extra_supply':added['zone_id']='UNSERVED'
        s['active_systems_design']['coil_supplies']['actual'].append(added)
        ports['design_sha256']=digest(s['active_systems_design'])
    else:book['zones']['Z1']['annual']['coil_useful_heat_by_service_kwh'].pop('humidity')
    with pytest.raises(ValueError):pdf.active_coil_heat_distribution_rows(r)


def test_nonunit_M5_network_uses_own_fraction_witness_not_room_efficiency(partial):
    r=partial_result(partial);s=r['cases']['actual']['systems']
    s['active_systems_design']['coil_supplies']['actual'][0]['heating_distribution_efficiency']=float(Fraction(4,5))
    s['active_systems_source_ports']['active_AHU']['zones']['Z1']['annual']['coil_useful_heat_by_service_kwh']={'heating':float(Fraction(8,5)),'humidity':float(Fraction(4,5))}
    from backend.penb_active_systems import digest
    s['active_systems_source_ports'].update(design_sha256=digest(s['active_systems_design']),heating_coil_generator_need_kwh=2.,humidity_coil_generator_need_kwh=1.)
    # Independently authored finite-interval reporting witness, not a new
    # annual or normative acceptance claim for the modified source design.
    rows=pdf.active_coil_heat_distribution_rows(r)
    assert [x['generator_heat_request_kwh'] for x in rows]==[2.,1.]
    assert [x['service'] for x in rows]==['heating','humidity']


@pytest.mark.parametrize('mutation',['wrong_role','wrong_profile','nan_heat','negative_heat','missing_basis','invalid_eta'])
def test_M5_reporting_rejects_unbound_or_invalid_operand(partial,mutation):
    r=partial_result(partial);s=r['cases']['actual']['systems'];book=s['active_systems_source_ports']['active_AHU'];supply=s['active_systems_design']['coil_supplies']['actual'][0]
    if mutation=='wrong_role':book['role']='classification'
    elif mutation=='wrong_profile':book['source_profile_sha256']='0'*64
    elif mutation=='nan_heat':book['zones']['Z1']['annual']['coil_useful_heat_by_service_kwh']['heating']=float('nan')
    elif mutation=='negative_heat':book['zones']['Z1']['annual']['coil_useful_heat_by_service_kwh']['heating']=-1.
    elif mutation=='missing_basis':supply['heating_distribution_basis']=None
    else:supply['heating_distribution_efficiency']=0.
    with pytest.raises(ValueError):pdf.active_coil_heat_distribution_rows(r)


def test_room_efficiency_label_applies_only_to_M2_heating_when_M5_heat_is_positive(partial):
    table=partial['Gtechnical']
    assert pdf.service_efficiency_label('heating',table)=='Vytápění - místnosti M2'
    assert pdf.service_efficiency_label('dhw',table)=='Teplá voda'
    table['active_AHU'][0]['zones'][0]['annual']['coil_useful_heat_by_service_kwh']['heating']=0.
    assert pdf.service_efficiency_label('heating',table)=='Vytápění'


def chp_fixture():
    return {'iso52000_accounting_audit':{'status':'CHP_source_aware_plus_closed_PV_residual_composition',
            'weighted_result_used_in_primary_indicator':True,'method':'source-bound-CHP-first-residual-PV-composition-1'},
        'CHP_PV_composition':{'method':'source-bound-CHP-first-residual-PV-composition-1'},
        'CHP_annual_physical':{'role':'actual','annual':{'fuel_input_lhv_kwh':9000.}},
        'CHP_national_accounting':{'role':'actual','annual':{'nonrenewable_primary_kwh':99999.}},
        'annual_primary_before_export_kwh':float(Fraction(10001,10)),
        'export_credit_kwh':float(Fraction(1,5)),
        'annual_nonrenewable_primary_kwh':float(Fraction(9999,10))}


def test_CHP_combined_steps_use_current_actual_not_pre_PV_national_baseline():
    s=chp_fixture();before=deepcopy(s);rows=pdf.chp_primary_accounting_rows(s)
    assert [value for label,value in rows]==[1000.1,.2,999.9]
    assert all(value!=99999. for label,value in rows)
    assert 'Krok A' in rows[0][0] and 'krok B' in rows[1][0]
    assert s==before and 'annual' not in s['iso52000_accounting_audit']


@pytest.mark.parametrize('mutation',['missing_physical','missing_national','false_selected','wrong_net','nan_A','missing_final','wrong_method','wrong_role','wrong_matrix'])
def test_CHP_renderer_rejects_missing_or_contradictory_current_book(mutation):
    s=chp_fixture()
    if mutation=='missing_physical':s.pop('CHP_annual_physical')
    elif mutation=='missing_national':s.pop('CHP_national_accounting')
    elif mutation=='false_selected':s['iso52000_accounting_audit']['weighted_result_used_in_primary_indicator']=False
    elif mutation=='wrong_net':s['annual_nonrenewable_primary_kwh']+=1.
    elif mutation=='nan_A':s['annual_primary_before_export_kwh']=float('nan')
    elif mutation=='missing_final':s.pop('annual_nonrenewable_primary_kwh')
    elif mutation=='wrong_method':s['CHP_PV_composition']['method']='PV_alias'
    elif mutation=='wrong_role':s['CHP_national_accounting']['role']='classification'
    else:s['primary_carrier_end_uses_kwh']={'gas':{'heating':123.}}
    with pytest.raises((ValueError,KeyError)):pdf.chp_primary_accounting_rows(s)


def test_existing_non_CHP_accounting_has_no_new_annual_shape_requirement():
    assert pdf.chp_primary_accounting_rows({}) is None
    assert pdf.chp_primary_accounting_rows({'iso52000_accounting_audit':{'annual':{'weighted_net_kwh':1.},'weighted_result_used_in_primary_indicator':True}}) is None


def test_actual_v3_partial_CHP_shape_does_not_subtract_source_export_exclusion_twice():
    path=ARTIFACTS/'chp-accounting-renderer-shape053/v3-joint-reporting-projection001.json.gz'
    data=path.read_bytes()
    assert hashlib.sha256(data).hexdigest()=='d9f2e9108f3be69d22500674ca6d32889d70f95d69babdec07fcfd1ad0792725'
    projection=json.loads(gzip.decompress(data));s=projection['systems']
    assert projection['full_calculated_reconstructed'] is False
    assert projection['new_engine_E2E'] is False
    before=deepcopy(s);rows=pdf.chp_primary_accounting_rows(s)
    assert rows[0][1]==pytest.approx(11962.994534019785)
    assert rows[1][1]==0.
    assert rows[2][1]==pytest.approx(11962.994534019785)
    already_in_A=s['CHP_national_accounting']['annual']['CHP_final_grid_export_credit_kwh']
    assert already_in_A==pytest.approx(3771.602402745248)
    assert rows[2][1]!=pytest.approx(rows[0][1]-already_in_A)
    assert s==before
