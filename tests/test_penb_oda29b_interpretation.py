"""Primary printed29b versus explicit reviewed multiplication, not a corrigendum."""
from copy import deepcopy
import importlib.util
from pathlib import Path
import pytest
from pydantic import TypeAdapter
from backend import penb_ahu_temperature_control as control,penb_detailed_ahu_models as models
from backend import penb_active_coupling as coupling,penb_active_acceptance as acceptance
from test_penb_source_temperature_control import spec,apply,single
from test_penb_detailed_ahu_core import source,BASIS
from test_penb_detailed_ahu_main import context


def selected(law):
    r=spec('ODA_COMP',minimum_setpoint_temperature_c=0.,maximum_setpoint_temperature_c=40.,outdoor_temperature_slope=.5,temperature_offset_k=8.,outdoor_temperature_law=law)
    if law=='source_declared_multiplicative_review_required':r['law_interpretation_basis']=BASIS
    return r


@pytest.mark.parametrize('law,target',[('printed29b_additive',18.5),('source_declared_multiplicative_review_required',13.),('legacy_multiplicative_review_required',13.)])
def test_distinct_unclipped_printed_and_declared_operators_are_not_silently_interchanged(law,target):
    c=TypeAdapter(control.Control).validate_python(selected(law));r=control.requirement(c,k=0,outdoor_c=10.,fan_rise_k=1.25)
    assert r['required_final_supply_temperature_c']==target
    assert r['required_upstream_temperature_c']==target-1.25
    d=r['oda_temperature_law_interpretation'];assert d['primary_printed29b_operator']=='addition'
    assert d['normative_interpretation_review_required']and not d['independent_normative_choice_accepted']and not d['authoritative_corrigendum_inferred']
    assert d['legacy_unlabelled_source_requires_review']==law.startswith('legacy_')


def test_pre_correction_source_keeps_all_numbers_and_serialization_but_now_discloses_its_interpretation():
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before34-penb_ahu_temperature_control.py')
    sp=importlib.util.spec_from_file_location('backend._before34_control',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=spec('ODA_COMP');c=TypeAdapter(control.Control).validate_python(raw);prior=TypeAdapter(old.Control).validate_python(raw)
    assert c.model_dump(mode='json')==prior.model_dump(mode='json')
    a=control.requirement(c,k=0,outdoor_c=10.,fan_rise_k=1.25);b=old.requirement(prior,k=0,outdoor_c=10.,fan_rise_k=1.25)
    d=a.pop('oda_temperature_law_interpretation');assert a==b
    assert d['legacy_unlabelled_source_requires_review']


@pytest.mark.parametrize('mode',['CONST','LOAD_COMP','NO_CTRL'])
def test_other_complete_controller_outputs_and_source_are_exactly_unchanged(mode):
    path=Path('artifacts/penb-functional-continuation-2026-11-01/before34-penb_ahu_temperature_control.py')
    sp=importlib.util.spec_from_file_location('backend._before34_unchanged',path);old=importlib.util.module_from_spec(sp);sp.loader.exec_module(old)
    raw=spec(mode);c=TypeAdapter(control.Control).validate_python(raw);prior=TypeAdapter(old.Control).validate_python(raw)
    assert c.model_dump(mode='json')==prior.model_dump(mode='json')
    assert control.requirement(c,k=0,outdoor_c=10.,fan_rise_k=1.25)==old.requirement(prior,k=0,outdoor_c=10.,fan_rise_k=1.25)


@pytest.mark.parametrize('fault',['missing_basis','orphan_basis','official_corrigendum_choice','unknown_operator'])
def test_a_proposed_change_requires_its_own_source_and_cannot_become_an_official_amendment(fault):
    r=selected('source_declared_multiplicative_review_required')
    if fault=='missing_basis':r.pop('law_interpretation_basis')
    elif fault=='orphan_basis':r['outdoor_temperature_law']='printed29b_additive'
    elif fault=='official_corrigendum_choice':r['official_corrigendum_approved']=True
    else:r['outdoor_temperature_law']='automatically_corrected_current_CSN'
    with pytest.raises(ValueError):TypeAdapter(control.Control).validate_python(r)


@pytest.mark.parametrize('law,target',[('printed29b_additive',18.5),('source_declared_multiplicative_review_required',13.)])
def test_actual_source_hour_uses_the_chosen_law_same_current_weather_and_fan(law,target):
    _,p,_=source();raw=apply(p.model_dump(mode='json'),'ODA_COMP');d=raw['devices'][0];d['supply_temperature_control']=selected(law);d['supply_fan_air_heat_fraction']=.6
    r=single(raw);fan=47*800/3600000*.6
    assert r['actual_supply_temperature_c']==pytest.approx(target)
    assert r['served_heating_kwh']==pytest.approx(1.204*47*.000279*(target-10.)-fan)
    assert r['supply_temperature_control']['oda_temperature_law_interpretation']['selected_source_law']==law


@pytest.fixture(scope='module')
def paired():
    from backend.penb_active_systems import ActiveSystems
    cases={}
    for law in ['printed29b_additive','source_declared_multiplicative_review_required']:
        cfg,compiled,active=context(isolated_passive=True);raw=active.model_dump(mode='json');apply(raw['ahu']['actual'],'ODA_COMP')
        raw['ahu']['actual']['devices'][0]['supply_temperature_control']=selected(law)
        active=ActiveSystems.model_validate(raw);compiled['pipeline_active_systems']=active.model_dump(mode='json')
        r=coupling.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
        cases[law]=(cfg,compiled,active,r)
    return cases


@pytest.fixture(scope='module',params=['printed29b_additive','source_declared_multiplicative_review_required'])
def executed(request,paired):
    return paired[request.param]


def test_actual_8760_same_source_has_correct_coil_and_carrier_with_no_new_method_approval(executed):
    cfg,compiled,active,r=executed;c=active.ahu['actual'].devices[0].supply_temperature_control
    target=18.5 if c.outdoor_temperature_law=='printed29b_additive'else 13.
    expected=1.204*47*.000279*(target-10.)*8760
    assert r['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(expected,abs=1e-7)
    assert r['systems']['end_uses']['heating']==pytest.approx((r['thermal']['annual_heating_need_kwh']+expected)/.95,abs=2e-6)
    assert r['systems']['end_uses']['ventilation']==pytest.approx(95*800/3600000*8760,abs=1e-7)
    p=acceptance.evaluate(cfg,compiled,r);assert p['verified'],p
    assert not p['source_methods_accepted']and not p['can_issue']


def test_same_G_PDF_and_fresh_no_gain_do_not_hide_the_open_Czech_normative_interpretation(executed):
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    from test_penb_detailed_ahu_main import test_no_gain_witness_repredicts_source_with_real_passive_room_inventory
    cfg,compiled,active,r=executed;row=reporting.systems_table(dict(cases={'actual':r}),closed())['active_AHU'][0]
    c=row['supply_temperature_control'];law=c['oda_temperature_law_interpretation'];assert law['normative_interpretation_review_required']
    text=pdf.active_ahu_temperature_control_note(row)
    if law['selected_source_law']=='printed29b_additive':assert 'se sčítáním'in text
    else:assert 'nikoli vydané corrigendum'in text
    bad=deepcopy(row);bad['supply_temperature_control']['oda_temperature_law_interpretation']['independent_normative_choice_accepted']=True
    with pytest.raises(ValueError):pdf.active_ahu_temperature_control_note(bad)
    test_no_gain_witness_repredicts_source_with_real_passive_room_inventory(executed)



def test_same_physical_and_service_inputs_differ_only_by_operator_and_explicit_M2_M5_heat_capacities(paired):
    a=paired['printed29b_additive'];b=paired['source_declared_multiplicative_review_required']
    assert a[0].model_dump(mode='json')==b[0].model_dump(mode='json')
    assert a[1]['actual'].model_dump(mode='json')==b[1]['actual'].model_dump(mode='json')
    assert a[1]['services']==b[1]['services']
    pa=a[2].ahu['actual'].model_dump(mode='json');pb=b[2].ahu['actual'].model_dump(mode='json')
    for p in (pa,pb):
        c=p['devices'][0]['supply_temperature_control'];c.pop('outdoor_temperature_law');c.pop('law_interpretation_basis',None)
    assert pa==pb
    # The authored network supplies40m3/h to rooms and heats47m3/h at
    # the unit. The explicit native M2 input uses0.34Wh/m3K, while this M5
    # source uses rho1.204*cp0.279Wh/kgK. Keep both input conventions: it
    # is wrong to explain the entire gas delta using7m3/h leakage alone.
    assert {z.air_capacity_wh_m3k for z in a[1]['actual'].zones}=={.34}
    delta=18.5-13.;unit=1.204*47*.000279*delta*8760
    room=-40*.34*delta*8760/1000
    assert a[3]['thermal']['annual_heating_need_kwh']-b[3]['thermal']['annual_heating_need_kwh']==pytest.approx(room,abs=2e-6)
    assert a[3]['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']-b[3]['systems']['active_systems_source_ports']['heating_coil_generator_need_kwh']==pytest.approx(unit,abs=1e-7)
    assert a[3]['systems']['end_uses']['heating']-b[3]['systems']['end_uses']['heating']==pytest.approx((unit+room)/.95,abs=3e-6)
