"""Independent rational oracles for selected network equations, no building run."""
from copy import deepcopy
from fractions import Fraction

import pytest

from backend import penb_district as district


BASIS=dict(title='Independent synthetic district-network ports',edition='test-2026',
    sha256='7'*64,locator='Explicit network boundary and common measured interval; no real supplier claim')


def boundary(**changes):
    value=dict(id='network-A',description='Synthetic whole-network energy assessment boundary',
        location='Synthetic test location',delivered_carrier='heat',
        period=dict(start='2022-01-01',end_exclusive='2025-01-01',most_recent_applicable_data_end='2025-01-01',
            selection='existing_unchanged_three_years',source_basis=BASIS,latest_applicable_data_basis=BASIS),
        report_date='2025-02-01',source_basis=BASIS)
    value.update(changes)
    return value


def port(id_,energy,**changes):
    value=dict(id=id_,boundary_id='network-A',period_start='2022-01-01',period_end_exclusive='2025-01-01',
        energy_kwh=float(energy),source_basis=BASIS)
    value.update(changes)
    return value


def factor(*,export=False,**changes):
    value=dict(method='EN15316-4-5-Eq2-external-export' if export else 'EN15316-4-5-Eq1-single-output',
        boundary=boundary(),weighting='nonrenewable_primary',
        inputs=[port('gas-input',1000,carrier='gas',weighting='nonrenewable_primary',weight=1.2,factor_basis=BASIS),
                port('pump-input',100,carrier='electricity',weighting='nonrenewable_primary',weight=2.,factor_basis=BASIS)],
        deliveries=[port('consumer-1',600,recipient_id='consumer-1',carrier='heat'),
                    port('consumer-2',200,recipient_id='consumer-2',carrier='heat')],
        complete_network_inputs_basis=BASIS,network_auxiliaries_in_input_boundary_basis=BASIS)
    if export:
        value['external_export']=port('external-export',50,carrier='electricity',weighting='nonrenewable_primary',
            weight=2.,factor_basis=BASIS,destination='external_system_or_region',external_destination_id='external-grid')
    value.update(changes)
    return district.NetworkFactor.model_validate(value)


def distribution():
    return district.DistributionPorts(method='EN15316-4-5-Eq17-distribution-balance',boundary=boundary(),
        delivered=port('network-delivery',800),distribution_loss=port('network-loss',200))


def chp(**changes):
    value=dict(method='EN15316-4-5-Eq22-CHP-heat-fraction',boundary=boundary(),
        CHP_mode_heat=port('CHP-heat',300),total_generated_heat=port('all-generated-heat',500))
    value.update(changes)
    return district.CHPHeatPorts.model_validate(value)


@pytest.mark.parametrize('export,expected',[(False,Fraction(7,4)),(True,Fraction(13,8))])
def test_literal_network_equations_match_independent_fraction_witness(export,expected):
    c=factor(export=export);before=c.model_dump(mode='json')
    result=district.calculate_factor(c)
    weighted=Fraction(1000)*Fraction(6,5)+Fraction(100)*2
    bonus=Fraction(50)*2 if export else 0
    assert result['network_weighting_factor']==pytest.approx(float(expected))
    assert result['weighted_input']==float(weighted)
    assert result['weighted_external_export']==float(bonus)
    assert result['network_delivery_kwh']==800.
    assert result['weighted_net_input']==float(weighted-bonus)
    assert result['equation']==(2 if export else 1)
    assert c.model_dump(mode='json')==before
    assert result['input_basis']==before


def test_distribution_and_CHP_share_have_separate_physical_boundaries():
    d=district.distribution_balance(distribution())
    h=district.chp_heat_fraction(chp())
    assert d['generation_output_kwh']==float(Fraction(800)+200)
    assert h['CHP_heat_fraction']==float(Fraction(300,500))
    assert d['equation']==17 and h['equation']==22
    assert 'network_weighting_factor' not in d and 'network_weighting_factor' not in h
    assert d['input_basis']['distribution_loss']['source_basis']==BASIS


@pytest.mark.parametrize('carrier',['heat','cold'])
def test_network_indicator_does_not_become_building_cop_or_consumption(carrier):
    c=factor();c.boundary.delivered_carrier=carrier
    for p in c.deliveries:p.carrier=carrier
    result=district.calculate_factor(c)
    assert result['network_weighting_factor']==1.75
    assert not result['building_consumption_calculated']
    assert not result['building_generator_efficiency_selected']
    assert not result['factor_is_building_consumption']
    assert not result['Czech_legal_factor_verified']
    assert not result['original_sources_authenticated']
    assert not result['whole_PENB_verified'] and not result['can_issue']


def test_external_export_credit_can_be_signed_without_a_silent_zero_floor():
    c=factor(export=True)
    c.inputs=c.inputs[:1];c.inputs[0].weight=.5
    c.external_export.energy_kwh=100.;c.external_export.weight=10.
    result=district.calculate_factor(c)
    assert result['network_weighting_factor']==float(Fraction(-5,8))
    assert not result['negative_factor_clipped']
    # Physical output900 is below physical input1000; the signed result
    # comes from sourced weights, not energy creation or negative demand.
    assert result['network_delivery_kwh']+c.external_export.energy_kwh<c.inputs[0].energy_kwh


def test_CO2_and_primary_dimensions_are_not_silently_interchanged():
    c=factor();c.weighting='CO2'
    for p,w in zip(c.inputs,[200.,300.]):p.weighting='CO2';p.weight=w
    result=district.calculate_factor(c)
    expected=(Fraction(1000)*200+Fraction(100)*300)/800
    assert result['network_weighting_factor']==float(expected)
    assert result['factor_unit']=='gCO2/kWh' and result['weighted_unit']=='gCO2'
    c.inputs[0].weighting='nonrenewable_primary'
    with pytest.raises(ValueError,match='cannot be mixed'):district.calculate_factor(c)


@pytest.mark.parametrize('scale',[.01,2.,1000000.])
def test_common_energy_scaling_preserves_network_factor(scale):
    c=factor(export=True)
    for p in [*c.inputs,*c.deliveries,c.external_export]:p.energy_kwh*=scale
    assert district.calculate_factor(c)['network_weighting_factor']==pytest.approx(float(Fraction(13,8)))


def test_split_input_and_recipient_ports_preserve_factor_without_averaging_ratios():
    c=factor();first=c.inputs[0];first.energy_kwh=250.
    second=first.model_copy(deep=True);second.id='gas-input-part2';second.energy_kwh=750.;c.inputs.append(second)
    first=c.deliveries[0];first.energy_kwh=100.
    second=first.model_copy(deep=True);second.id='consumer-3';second.recipient_id='consumer-3';second.energy_kwh=500.;c.deliveries.append(second)
    assert district.calculate_factor(c)['network_weighting_factor']==1.75


@pytest.mark.parametrize('change',['boundary','period_start','period_end','duplicate_id','duplicate_recipient','wrong_carrier'])
def test_mixed_boundary_period_or_double_counted_delivery_is_rejected(change):
    c=factor()
    if change=='boundary':c.inputs[0].boundary_id='another-network'
    elif change=='period_start':c.inputs[0].period_start=c.inputs[0].period_start.replace(year=2021)
    elif change=='period_end':c.deliveries[0].period_end_exclusive=c.deliveries[0].period_end_exclusive.replace(year=2024)
    elif change=='duplicate_id':c.deliveries[0].id=c.inputs[0].id
    elif change=='duplicate_recipient':c.deliveries[1].recipient_id=c.deliveries[0].recipient_id
    else:c.deliveries[0].carrier='cold'
    with pytest.raises(ValueError):district.calculate_factor(c)


@pytest.mark.parametrize('change',['zero_delivery','negative_energy','boolean_energy','nan_weight','infinite_energy','numeric_text'])
def test_undefined_or_nonphysical_numeric_inputs_are_not_defaulted(change):
    d=factor().model_dump(mode='json')
    if change=='zero_delivery':
        for p in d['deliveries']:p['energy_kwh']=0.
    elif change=='negative_energy':d['inputs'][0]['energy_kwh']=-1.
    elif change=='boolean_energy':d['inputs'][0]['energy_kwh']=True
    elif change=='nan_weight':d['inputs'][0]['weight']=float('nan')
    elif change=='infinite_energy':d['inputs'][0]['energy_kwh']=float('inf')
    else:d['inputs'][0]['energy_kwh']='1000'
    with pytest.raises(ValueError):district.NetworkFactor.model_validate(d)


def test_export_requires_an_explicit_separate_external_boundary_and_source():
    d=factor(export=True).model_dump(mode='json')
    d['external_export']=None
    with pytest.raises(ValueError,match='Eq2 needs'):district.NetworkFactor.model_validate(d)
    d=factor(export=True).model_dump(mode='json');d['method']='EN15316-4-5-Eq1-single-output'
    with pytest.raises(ValueError,match='Eq2 needs'):district.NetworkFactor.model_validate(d)
    d=factor(export=True).model_dump(mode='json');d['external_export']['destination']='same_building_PV'
    with pytest.raises(ValueError):district.NetworkFactor.model_validate(d)
    d=factor(export=True).model_dump(mode='json');del d['external_export']['factor_basis']
    with pytest.raises(ValueError):district.NetworkFactor.model_validate(d)


@pytest.mark.parametrize('change',['one_year_unchanged','stale_end','missing_change_source','missing_design_source','future_period'])
def test_period_selection_follows_the_source_selected_5_3_route(change):
    d=boundary();p=d['period']
    if change=='one_year_unchanged':p['start']='2024-01-01'
    elif change=='stale_end':p['most_recent_applicable_data_end']='2026-01-01'
    elif change=='missing_change_source':p['selection']='existing_changed_last_year';p['start']='2024-01-01'
    elif change=='missing_design_source':p['selection']='new_or_refurbished_design_conditions'
    else:d['report_date']='2024-12-31'
    with pytest.raises(ValueError):district.NetworkBoundary.model_validate(d)


@pytest.mark.parametrize('selection',['existing_changed_last_year','new_or_refurbished_design_conditions'])
def test_documented_changed_or_design_route_is_separate_from_unchanged_three_years(selection):
    d=boundary();p=d['period'];p['selection']=selection;p['start']='2024-01-01'
    p['changed_layout_or_fuel_basis' if selection=='existing_changed_last_year' else 'design_or_manufacturer_conditions_basis']=BASIS
    checked=district.NetworkBoundary.model_validate(d)
    assert checked.period.selection==selection


def test_zero_CHP_share_is_explicit_but_zero_total_or_heat_greater_than_total_is_undefined():
    assert district.chp_heat_fraction(chp(CHP_mode_heat=port('zero-CHP',0)))['CHP_heat_fraction']==0.
    with pytest.raises(ValueError):chp(CHP_mode_heat=port('zero-CHP',0),total_generated_heat=port('zero-total',0))
    with pytest.raises(ValueError):chp(CHP_mode_heat=port('too-much-CHP',501))
    with pytest.raises(ValueError,match='not a cold'):chp(boundary=boundary(delivered_carrier='cold'))


def test_distribution_does_not_invent_loss_or_recalculate_source_efficiency():
    d=distribution().model_dump(mode='json');del d['distribution_loss']
    with pytest.raises(ValueError):district.DistributionPorts.model_validate(d)
    c=distribution();c.distribution_loss.energy_kwh=0.
    r=district.distribution_balance(c)
    assert r['generation_output_kwh']==800.
    assert 'performance' not in r and 'fuel_input_kwh' not in r


@pytest.mark.parametrize('name',['normative_accepted','Czech_legal_factor','boiler_performance','reference_factor'])
def test_caller_approval_or_foreign_generator_fields_cannot_override_network_inputs(name):
    d=factor().model_dump(mode='json');d[name]=1.
    with pytest.raises(ValueError):district.NetworkFactor.model_validate(d)


@pytest.mark.parametrize('call,value',[(district.calculate_factor,distribution()),
    (district.distribution_balance,chp()),(district.chp_heat_fraction,factor())])
def test_public_functions_require_their_own_typed_contract(call,value):
    with pytest.raises(ValueError,match='typed'):call(value)


def test_source_receipt_names_missing_pages_and_never_claims_the_whole_standard():
    r=district.source_review()
    assert r['source_sha256']=='b9e899660aca8ae9bc76fbf03f078374be3c39f17ac96ded1f58bbd76365786a'
    assert r['missing_printed_pages']==[] and r['duplicate_printed_pages']==[]
    assert r['original_source_quality']['missing_printed_pages']==[11,13,17]
    assert r['original_source_quality']['duplicate_printed_pages']==[8,12,16]
    assert r['repaired_source_sha256']==district.CURRENT_SOURCE_SHA256
    assert r['corrigendum']['title_only'] and not r['corrigendum']['equations_changed']
    assert not r['full_standard_read'] and not r['detailed_CHP_allocation_verified']
    assert not r['national_defaults_selected'] and not r['Czech_legal_factor_selected']


def mode_request(reference=.75):
    return district.CHPModeRequest(method='EN15316-4-5-repaired-Eq3-8-generation-mode',
        boundary=boundary(),total_fuel=port('source-fuel',1000),
        total_generated_heat=port('source-heat',500),CHP_mode_heat=port('CHP-heat',400),
        total_generated_electricity=port('source-electricity',300),
        total_efficiency_reference=float(reference),mode_reference_basis=BASIS,
        non_CHP_heat_efficiency=.8,non_CHP_heat_efficiency_basis=BASIS,
        CHP_electric_heat_ratio=.6,CHP_ratio_basis=BASIS,
        non_CHP_electric_efficiency=.4,non_CHP_electric_efficiency_basis=BASIS,
        electricity_boundary_basis=BASIS,
        electricity_boundary='source_generation_output_same_auxiliary_convention_for_all_operands')


def allocation_request():
    return district.CHPAlternativeGenerationRequest(method='EN15316-4-5-Eq14-alternative-generation',
        boundary=boundary(),CHP_mode_fuel=port('isolated-CHP-fuel',725),
        CHP_mode_heat=port('isolated-CHP-heat',400),CHP_mode_electricity=port('isolated-CHP-electricity',240),
        reference_heat_efficiency=.9,reference_electric_efficiency=.4,
        reference_heat_basis=BASIS,reference_electric_basis=BASIS,method_selection_basis=BASIS,
        allocation_scope='CHP_mode_only_non_CHP_energy_ports_excluded')


@pytest.mark.parametrize('reference,expected_electric,expected_noncm,expected_fuel',[
    (.75,Fraction(300),Fraction(0),Fraction(875)),
    (.8,Fraction(300),Fraction(0),Fraction(875)),
    (.85,Fraction(240),Fraction(60),Fraction(725))])
def test_repaired_eq3_to_8_match_independent_generation_boundary(reference,expected_electric,expected_noncm,expected_fuel):
    c=mode_request(reference);before=c.model_dump(mode='json')
    r=district.chp_mode_split(c)
    assert r['non_CHP_heat_kwh']==float(Fraction(500)-400)
    assert r['fuel_non_CHP_heat_kwh']==float(Fraction(100)/Fraction(4,5))
    assert r['effective_total_efficiency']==float(Fraction(700)/875)
    assert r['CHP_electricity_kwh']==float(expected_electric)
    assert r['non_CHP_electricity_kwh']==float(expected_noncm)
    assert r['fuel_non_CHP_electricity_kwh']==float(expected_noncm/Fraction(2,5))
    assert r['CHP_fuel_kwh']==float(expected_fuel)
    assert r['fuel_split_residual_kwh']==0.
    assert ('full_CHP' in r['mode'])==(reference<=.8)
    assert c.model_dump(mode='json')==before
    assert r['input_basis']==before
    assert not r['Czech_legal_factor_verified'] and not r['whole_PENB_verified']
    assert r['source']['current_repaired_sha256']==district.CURRENT_SOURCE_SHA256


def test_eq14_uses_isolated_CHP_mode_not_unseparated_source_totals():
    c=allocation_request();r=district.chp_alternative_generation(c)
    alpha=(Fraction(400)/Fraction(9,10))/(Fraction(240)/Fraction(2,5)+Fraction(400)/Fraction(9,10))
    assert alpha==Fraction(20,47)
    assert r['heat_allocation_fraction']==pytest.approx(float(alpha),rel=1e-14)
    assert r['fuel_for_heat_kwh']==pytest.approx(float(Fraction(14500,47)),rel=1e-14)
    assert r['fuel_for_electricity_kwh']==pytest.approx(float(Fraction(19575,47)),rel=1e-14)
    assert r['fuel_split_residual_kwh']==pytest.approx(0.,abs=1e-12)
    # The norm-defined network allocation is not an implicit Czech primary factor.
    assert not r['informative_defaults_selected'] and not r['Czech_legal_factor_verified']
    assert not r['building_consumption_calculated'] and not r['can_issue']


def test_generation_mode_then_alternative_allocation_chain_preserves_source_fuel():
    split=district.chp_mode_split(mode_request(.85));c=allocation_request()
    c.CHP_mode_fuel.energy_kwh=split['CHP_fuel_kwh']
    c.CHP_mode_heat.energy_kwh=split['CHP_heat_kwh']
    c.CHP_mode_electricity.energy_kwh=split['CHP_electricity_kwh']
    allocated=district.chp_alternative_generation(c)
    accounted=sum([split['fuel_non_CHP_heat_kwh'],split['fuel_non_CHP_electricity_kwh'],
        allocated['fuel_for_heat_kwh'],allocated['fuel_for_electricity_kwh']])
    assert accounted==pytest.approx(1000.,abs=1e-12)


@pytest.mark.parametrize('scale',[.01,2.,1000000.])
def test_generation_and_allocation_energy_scaling_keeps_source_ratios(scale):
    c=mode_request(.85)
    for p in [c.total_fuel,c.total_generated_heat,c.CHP_mode_heat,c.total_generated_electricity]:p.energy_kwh*=scale
    r=district.chp_mode_split(c)
    assert r['effective_total_efficiency']==pytest.approx(.8)
    assert r['CHP_fuel_kwh']==pytest.approx(725*scale)
    a=allocation_request()
    for p in [a.CHP_mode_fuel,a.CHP_mode_heat,a.CHP_mode_electricity]:p.energy_kwh*=scale
    ra=district.chp_alternative_generation(a)
    assert ra['heat_allocation_fraction']==pytest.approx(float(Fraction(20,47)))
    assert ra['fuel_for_heat_kwh']==pytest.approx(float(Fraction(14500,47))*scale)


@pytest.mark.parametrize('name',['boundary','period','duplicate','heat_over_total','missing_eta_heat',
    'missing_mode_basis','missing_ratio','missing_eta_electric','negative_electric_split','negative_fuel_split',
    'boolean_efficiency','numeric_text','zero_effective_fuel','cold_boundary'])
def test_source_mode_bad_or_mixed_ports_are_rejected(name):
    c=mode_request(.85);d=c.model_dump(mode='json')
    if name=='boundary':d['CHP_mode_heat']['boundary_id']='network-B'
    elif name=='period':d['total_fuel']['period_start']='2023-01-01'
    elif name=='duplicate':d['total_generated_electricity']['id']=d['total_fuel']['id']
    elif name=='heat_over_total':d['CHP_mode_heat']['energy_kwh']=501.
    elif name=='missing_eta_heat':d['non_CHP_heat_efficiency']=None;d['non_CHP_heat_efficiency_basis']=None
    elif name=='missing_mode_basis':del d['mode_reference_basis']
    elif name=='missing_ratio':d['CHP_electric_heat_ratio']=None;d['CHP_ratio_basis']=None
    elif name=='missing_eta_electric':d['non_CHP_electric_efficiency']=None;d['non_CHP_electric_efficiency_basis']=None
    elif name=='negative_electric_split':d['CHP_electric_heat_ratio']=.8
    elif name=='negative_fuel_split':d['non_CHP_electric_efficiency']=.01
    elif name=='boolean_efficiency':d['total_efficiency_reference']=True
    elif name=='numeric_text':d['total_generated_electricity']['energy_kwh']='300'
    elif name=='zero_effective_fuel':d['total_fuel']['energy_kwh']=125.
    else:d['boundary']['delivered_carrier']='cold'
    with pytest.raises(ValueError):district.chp_mode_split(district.CHPModeRequest.model_validate(d))


@pytest.mark.parametrize('name',['boundary','period','duplicate','zero_outputs','zero_fuel','missing_selection',
    'zero_reference','boolean_reference','wrong_scope','cold_boundary'])
def test_eq14_requires_its_own_explicit_allocation_scope_and_sources(name):
    d=allocation_request().model_dump(mode='json')
    if name=='boundary':d['CHP_mode_heat']['boundary_id']='network-B'
    elif name=='period':d['CHP_mode_fuel']['period_end_exclusive']='2024-01-01'
    elif name=='duplicate':d['CHP_mode_electricity']['id']=d['CHP_mode_fuel']['id']
    elif name=='zero_outputs':d['CHP_mode_heat']['energy_kwh']=0.;d['CHP_mode_electricity']['energy_kwh']=0.
    elif name=='zero_fuel':d['CHP_mode_fuel']['energy_kwh']=0.
    elif name=='missing_selection':del d['method_selection_basis']
    elif name=='zero_reference':d['reference_heat_efficiency']=0.
    elif name=='boolean_reference':d['reference_electric_efficiency']=False
    elif name=='wrong_scope':d['allocation_scope']='whole_network_total'
    else:d['boundary']['delivered_carrier']='cold'
    with pytest.raises(ValueError):district.chp_alternative_generation(district.CHPAlternativeGenerationRequest.model_validate(d))


def test_mutated_generation_models_are_revalidated_and_foreign_contracts_rejected():
    c=mode_request(.85);c.CHP_mode_heat.energy_kwh=-10.
    with pytest.raises(ValueError):district.chp_mode_split(c)
    c=allocation_request();c.reference_heat_efficiency=0.
    with pytest.raises(ValueError):district.chp_alternative_generation(c)
    with pytest.raises(ValueError,match='typed'):district.chp_mode_split(allocation_request())
    with pytest.raises(ValueError,match='typed'):district.chp_alternative_generation(mode_request())
