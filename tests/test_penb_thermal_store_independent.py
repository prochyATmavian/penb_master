"""Independent source-first exact witnesses, not production-mirrored targets.

The committed targets precede the first numerical call. Ambient-only heat is
intentionally included to prevent treating all thermal storage output as PV.
"""
from copy import deepcopy
from decimal import Decimal as D,localcontext
from fractions import Fraction as F
from pathlib import Path
import gzip,hashlib,importlib.util,json,math
import pytest
from backend import penb_thermal_store15316 as core

OUT=Path(__file__).resolve().parents[1]/'artifacts/penb-thermal-store-2026-10-28/independent'
spec=importlib.util.spec_from_file_location('independent_store_adapter',OUT/'audit_operator.py')
port=importlib.util.module_from_spec(spec);spec.loader.exec_module(port);port.core=core
TARGETS=json.loads((OUT/'fraction-witnesses001.json').read_text())
VALID=[r for r in TARGETS['cases'] if r['id'] not in ['threshold_gate_cold_tank','connections_and_recovered_loss']]


def close(a,b,scale=1):
    with localcontext() as ctx:
        ctx.prec=60
        q=F(b);w=D(q.numerator)/D(q.denominator)
        assert not isinstance(a,bool) and math.isfinite(a)
        budget=D(512)*(D(2)**-52)*max(D(1),abs(D(str(a))),abs(w),D(str(scale)))
        assert abs(D(str(a))-w)<=budget,(a,str(w),str(budget))


def test_authored_Fraction_targets_are_immutable():
    assert hashlib.sha256((OUT/'fraction-witnesses001.json').read_bytes()).hexdigest()=='eef9b6e58b3b317f49eb0bbd54f70e53039a943005886658add48473c7587677'
    assert TARGETS['production_imported'] is False
    assert TARGETS['production_outputs_used_to_define_targets'] is False


@pytest.mark.parametrize('case',VALID,ids=lambda r:r['id'])
def test_exact_source_first_short_ports(case):
    r=core.calculate(core.Request.model_validate(port.adapt(case)))
    for actual,wanted in zip(r['hourly'],case['expected_fraction']):
        cap=F(wanted['capacity_kwh_k'])
        for key,expected_key in port.MAP.items():close(actual[key],wanted[expected_key],100 if 'temperature' in key else float(cap*100))
        close(actual['stored_energy_change_kwh'],str(F(wanted['closing_stock_above_cold_kwh'])-F(wanted['opening_stock_above_cold_kwh'])),float(cap*100))
    assert r['can_issue'] is False
    assert r['electricity_input_or_PV_origin_inferred'] is False
    assert r['ambient_gain_is_not_PV'] is True
    assert r['dimensional_normalization_is_not_official_erratum'] is True


@pytest.mark.parametrize('index',[0,1],ids=['variable_PV','ambient_only'])
def test_current_full8760_against_frozen_Decimal_map(index):
    freeze=json.loads((OUT/'annual-freeze002.json').read_text())
    for name,key in [('annual-inputs002.json.gz','input_sha256'),('annual-expected002.json.gz','expected_sha256')]:
        assert hashlib.sha256((OUT/name).read_bytes()).hexdigest()==freeze[key]
    cases=json.loads(gzip.decompress((OUT/'annual-inputs002.json.gz').read_bytes()))
    expected=json.loads(gzip.decompress((OUT/'annual-expected002.json.gz').read_bytes()))[index]
    r=core.calculate(core.Request.model_validate(port.adapt(cases[index],True)))
    close(r['initial_temperature_c'],expected['opening_temperature_c'],100)
    close(r['final_temperature_c'],expected['closing_temperature_c'],100)
    close(r['final_temperature_c']-r['initial_temperature_c'],'0',100)
    cap=F(r['capacity_kwh_per_k'])
    for actual,wanted in zip(r['hourly'],expected['hours']):
        for key,expected_key in port.MAP.items():
            if expected_key in wanted:close(actual[key],wanted[expected_key],100 if 'temperature' in key else float(cap*100))
    if index==1:
        assert r['totals']['heater_input_heat_kwh']==0
        assert r['totals']['ambient_heat_gain_kwh']>0
        assert r['totals']['dhw_output_kwh']>0
        # This is heat from ambient; neither this test nor the component may
        # certify its posting as PV or as recovered useful room heating.
        assert not r['electricity_input_or_PV_origin_inferred']


@pytest.fixture
def source_request():
    c=next(x for x in VALID if x['id']=='hot_idle_exact_late_loss')
    return core.Request.model_validate(port.adapt(c))


@pytest.mark.parametrize('value',[4180.,4.18,.00116,0.])
def test_Joule_or_kJ_capacity_cannot_enter_the_declared_Wh_method(source_request,value):
    raw=source_request.model_dump(mode='python');raw['store']['specific_heat_wh_kg_k']=value
    with pytest.raises(ValueError):core.Request.model_validate(raw)


def test_source_invalid_double_connection_fixture_is_rejected_not_retargeted():
    case=next(c for c in TARGETS['cases'] if c['id']=='connections_and_recovered_loss')
    with pytest.raises(ValueError):core.Request.model_validate(port.adapt(case))


@pytest.mark.parametrize('index',[0,1],ids=['variable_PV','ambient_only'])
def test_preserved_first_annual_declaration_is_rejected_not_retargeted(index):
    # The first authored mathematical witnesses combine the aggregate
    # connection penalty with detailed extra H. Preserve that source-invalid
    # input as an explicit rejection rather than silently editing its target.
    cases=json.loads(gzip.decompress((OUT/'annual-inputs001.json.gz').read_bytes()))
    with pytest.raises(ValueError):
        core.Request.model_validate(port.adapt(cases[index],True))


def test_excluded_threshold_method_is_not_silently_mapped_to_partial_draw():
    case=next(c for c in TARGETS['cases'] if c['id']=='threshold_gate_cold_tank')
    with pytest.raises(ValueError,match='excludes'):port.adapt(case)


@pytest.mark.parametrize('fault',['turnover','Euler_overshoot','negative_water','state_alias','frame','approval'])
def test_unsupported_source_case_is_rejected(source_request,fault):
    raw=source_request.model_dump(mode='python')
    if fault=='turnover':raw['required_dhw_heat_kwh']=[4.64]
    elif fault=='Euler_overshoot':raw['store']['heat_loss_w_k']=1000.
    elif fault=='negative_water':raw['initial_temperature_c']=-.1
    elif fault=='state_alias':raw['state_boundary']='periodic_temperature'
    elif fault=='frame':raw['ambient_c']=[]
    else:raw['approved']=True
    with pytest.raises(ValueError):core.Request.model_validate(raw)


def test_mutated_typed_source_is_revalidated_before_use(source_request):
    source_request.store.specific_heat_wh_kg_k=4180.
    with pytest.raises(ValueError):core.calculate(source_request)


def test_periodic_discontinuous_control_does_not_invent_a_closed_start(source_request):
    raw=source_request.model_dump(mode='python');raw.update(state_boundary='periodic_temperature',initial_temperature_c=None)
    raw['available_heater_heat_kwh']=[100.];raw['heater'].update(on_c=45.,off_c=60.,thermal_power_kw=100.)
    with pytest.raises(ArithmeticError,match='periodick'):core.calculate(core.Request.model_validate(raw))


@pytest.mark.parametrize('amount,accepted',[
    (math.nextafter(4.64,0.),True),(4.64,False),(math.nextafter(4.64,math.inf),False)])
def test_full_turnover_boundary_uses_source_decimal_quantities(source_request,amount,accepted):
    raw=source_request.model_dump(mode='python');raw['required_dhw_heat_kwh']=[amount]
    if accepted:
        assert core.Request.model_validate(raw).required_dhw_heat_kwh==[amount]
    else:
        with pytest.raises(ValueError):core.Request.model_validate(raw)


OWNERSHIP=json.loads((OUT/'ownership-fraction-witnesses001.json').read_text())


@pytest.mark.parametrize('case',OWNERSHIP['cases'],ids=lambda row:row['id'])
def test_actual_water_owns_retained_losses_against_frozen_Fraction(case):
    from types import SimpleNamespace
    from backend import penb_thermal_store_project as project
    assert hashlib.sha256((OUT/'ownership-fraction-witnesses001.json').read_bytes()).hexdigest()=='5c169fe71a0ea6acae7db52410321042c396d39f9ace7da37ce60fe31213eb33'
    assert not OWNERSHIP['backend_imported'] and not OWNERSHIP['production_outputs_used_to_define_targets']
    repeat=case['repeat'];factor=F(case['water_factor_kwh_l']);eta=F(case['fuel_efficiency'])
    actual={z:[float(F(v)) for v in row]*repeat for z,row in case['actual_period'].items()}
    virtual={z:[float(F(v)) for v in row]*repeat for z,row in case['virtual_period'].items()}
    useful={z:[float(F(v)*factor) for v in row]*repeat for z,row in case['actual_period'].items()}
    loss=F(case['hourly_combined_loss_kwh'])
    source_period=[(sum(F(row[n]) for row in case['virtual_period'].values())*factor+loss)/eta for n in range(2)]
    source=dict(other_carriers_kwh={'gas':{'dhw':[float(v) for v in source_period]*repeat}})
    config=SimpleNamespace(hot_water=SimpleNamespace(**{k:case[k] for k in [
        'storage_l','pipe_length_m','storage_loss_wh_l_day','pipe_loss_wh_m_day']}))
    result=dict(zones={'a':{'dhw_generator_input_kwh':-17.,'heating_kwh':101.},
        'b':{'dhw_generator_input_kwh':-19.,'heating_kwh':103.}},
        carrier_end_uses_kwh={'gas':{'dhw':float(F(case['expected_total_gas_kwh']))}},
        untouched_physical_source='original energy book is not a reallocated generator')
    before=deepcopy({k:v for k,v in result.items() if k!='zones'})
    inputs=deepcopy((actual,useful,virtual,source))
    evidence=project._actual_dhw_source_ownership(result,actual,useful,{'zones':{z:{'dhw_l':r} for z,r in virtual.items()}},source,config)
    for z in ['a','b']:
        wanted=case['expected_annual_zone_gas_kwh'][z]
        close(result['zones'][z]['dhw_generator_input_kwh'],wanted,float(F(case['expected_total_gas_kwh'])))
        close(evidence['retained_central_loss_weights'][z],case['loss_shares'][z])
        close(evidence['actual_annual_tapping_l_by_zone'][z],case['actual_annual_l'][z],20000)
        close(evidence['virtual_residual_annual_l_by_zone'][z],case['virtual_annual_l'][z],20000)
    close(math.fsum(r['dhw_generator_input_kwh'] for r in result['zones'].values()),case['expected_total_gas_kwh'],10000)
    assert {k:v for k,v in result.items() if k!='zones'}==before
    assert result['zones']['a']['heating_kwh']==101. and result['zones']['b']['heating_kwh']==103.
    assert (actual,useful,virtual,source)==inputs
    assert evidence['actual_water_profile_and_loss_ownership_retained']
    assert evidence['virtual_litres_used_only_to_encode_source_heat']
    assert not evidence['aggregate_source_and_energy_books_changed']
    assert not evidence['generator_or_fuel_conversion_recalculated'] and not evidence['source_method_accepted']
