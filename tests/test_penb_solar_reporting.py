"""Author-created heat-port/reporting witnesses; no annual M2 acceptance."""
from copy import deepcopy
import math
import pytest
from backend import penb_solar_reporting as report,penb_solar_thermal_hourly as solar
from backend.penb_document_contract import digest
from test_penb_solar_shared_store import system
from test_penb_solar_electric_composition import prepared
from test_penb_stratified_store15316 import basis


def reporting():
    return dict(source_basis=basis(),collector_type='Autorský test: plochý zasklený kolektor',
        collector_count=3,total_aperture_area_m2=5.4,coefficient_reference_area='gross',
        gain_boundary='method3_store_inlet',gain_boundary_basis=basis())


def fixture():
    cfg,services,_=prepared();cfg.hot_water.pipe_length_m=5.
    raw=cfg.model_dump(mode='json');raw['zones']={'z':{}}
    s=system(8760);s.reporting=solar.Reporting.model_validate(reporting())
    # Each authored hour:solar.4+rod.7=draw.9+loss.2. An external
    # backup supplies.2:1tap+.1pipe+.2tank=1.3thermal input.
    row=dict(collector_kwh=.45,accepted_solar_kwh=.4,heating_kwh=0.,dhw_kwh=.9,
        store_loss_kwh=.2,storage_change_kwh=0.,resistance_input_kwh=.7,
        ambient_heat_gain_kwh=0.,heater_electricity_kwh_by_source={'one physical resistance':.7})
    book=dict(input=s.model_dump(mode='json'),hourly=[deepcopy(row) for _ in range(8760)],
        annual={k:8760*v for k,v in row.items() if k.endswith('_kwh')},periodic_temperature_error_k=0.,
        original_useful_DHW_kwh=8760.,residual_DHW_generator_need_kwh=.2*8760)
    systems=dict(solar_thermal=book,carrier_end_uses_kwh={'onsite_solar_thermal':{'dhw':.4*8760}},
        dhw_aggregate_loss_audit=dict(annual_pipe_loss_kwh=.1*8760,annual_tank_loss_kwh=0.),
        zones={'z':dict(dhw_generator_input_kwh=.4*8760)})
    zones={z:{k:values[k] for k in ('mechanical_flow_m3_h','dhw_l','lighting_kwh')}
        for z,values in services['zones'].items()}
    port=dict(configuration_sha256=digest(raw),zones=zones,payload_sha256=digest(zones),
        hot_water={k:raw['hot_water'][k] for k in ('enabled','hot_c','cold_c')},version='current-service-document-operands-v1')
    equipment=[dict(services=['dhw'],nominal_output_kw=8.,binding_id='hot_water.generator')]
    return raw,dict(systems=systems),port,equipment


def test_solar_product_facts_and_method3_boundary_are_not_mixed_water_or_rod():
    _,case,_,_=fixture();before=deepcopy(case);got=report.installation(case['systems'])
    assert got['collector_count']==3 and got['store_volume_l']==300
    assert got['annual_total_collector_gain_kwh']==pytest.approx(.45*8760)
    assert got['annual_reported_used_gain_kwh']==pytest.approx(.4*8760)
    assert got['annual_reported_used_gain_kwh']!=case['systems']['solar_thermal']['annual']['dhw_kwh']
    assert got['specific_reported_used_gain_kwh_m2']==pytest.approx(.4*8760/5.4)
    assert got['mixed_tank_total_withdrawal_not_reported_as_solar']
    assert not got['calculation_methods_accepted'] and case==before


def test_shared_DHW_uses_one_physical_volume_and_all_thermal_inputs_not_fuel_or_PV():
    cfg,case,p,e=fixture();before=deepcopy((cfg,case,p,e));got=report.shared_dhw(cfg,case,p,e)
    assert got['physical_store_volume_l']==300 and cfg['hot_water']['storage_l']==0
    common=got['common_need_summary']
    assert common['distribution_storage_efficiency']==pytest.approx(1/1.3)
    assert common['useful_need_heat_kwh']==pytest.approx(8760)
    assert common['need_coverage_percent']==100
    rod,backup=got['generation_sources']
    assert rod['annual_carrier_input_kwh']==pytest.approx(.7*8760)
    assert backup['thermal_outlet_kwh']==pytest.approx(.2*8760)
    assert backup['annual_carrier_input_kwh']==pytest.approx(.4*8760)
    assert backup['generation_efficiency']==pytest.approx(.5)
    assert all(s['generator_need_coverage_percent'] is None for s in got['generation_sources'])
    assert got['heat_port_denominator_kwh']==pytest.approx(1.3*8760)
    assert (cfg,case,p,e)==before and not got['can_issue']


def test_solar_only_buffer_reports_outlet_without_its_storage_loss():
    from test_penb_solar_thermal_hourly import spec
    _,case,_,_=fixture();systems=case['systems'];b=systems['solar_thermal']
    r=reporting();r['gain_boundary']='solar_only_store_outlet'
    s=spec();s.reporting=solar.Reporting.model_validate(r);b['input']=s.model_dump(mode='json')
    for h in b['hourly']:h.update(resistance_input_kwh=0.,dhw_kwh=.3,store_loss_kwh=.1)
    b['annual']={k:math.fsum(h[k] for h in b['hourly']) for k in b['annual']}
    systems['carrier_end_uses_kwh']['onsite_solar_thermal']['dhw']=.3*8760
    got=report.installation(systems)
    assert got['annual_reported_used_gain_kwh']==pytest.approx(.3*8760)
    assert got['annual_accepted_store_heat_kwh']==pytest.approx(.4*8760)
    assert not got['mixed_tank_total_withdrawal_not_reported_as_solar']


@pytest.mark.parametrize('field',['collector_count','collector_type','total_aperture_area_m2','gain_boundary_basis'])
def test_missing_product_and_gain_definition_is_not_filled_by_guess(field):
    raw=system().model_dump(mode='json');raw['reporting']=reporting();raw['reporting'].pop(field)
    with pytest.raises(ValueError):solar.System.model_validate(raw)


@pytest.mark.parametrize('kind',['wrong_aperture','aperture_larger_than_gross','mixed_outlet','float_count'])
def test_inconsistent_area_and_mixed_heat_claims_rejected(kind):
    raw=system().model_dump(mode='json');raw['reporting']=reporting();r=raw['reporting']
    if kind=='wrong_aperture':r['coefficient_reference_area']='aperture'
    if kind=='aperture_larger_than_gross':r['total_aperture_area_m2']=7
    if kind=='mixed_outlet':r['gain_boundary']='solar_only_store_outlet'
    if kind=='float_count':r['collector_count']=3.
    with pytest.raises(ValueError):solar.System.model_validate(raw)


@pytest.mark.parametrize('mutation',['annual','hour','carrier','clock','unperiodic','missing_metadata'])
def test_stale_solar_report_inputs_cannot_look_complete(mutation):
    _,case,_,_=fixture();s=case['systems'];b=s['solar_thermal']
    if mutation=='annual':b['annual']['accepted_solar_kwh']+=1
    if mutation=='hour':b['hourly'][0]['resistance_input_kwh']+=1
    if mutation=='carrier':s['carrier_end_uses_kwh']['onsite_solar_thermal']['dhw']+=1
    if mutation=='clock':b['hourly'].pop()
    if mutation=='unperiodic':b['periodic_temperature_error_k']=1
    if mutation=='missing_metadata':b['input'].pop('reporting')
    with pytest.raises(ValueError):report.installation(s)


@pytest.mark.parametrize('mutation',['duplicate_tank','source_budget','tap','pipe','backup','metadata_hash'])
def test_inconsistent_common_DHW_ports_do_not_become_reporting_efficiency(mutation):
    cfg,case,p,e=fixture();s=case['systems'];b=s['solar_thermal']
    if mutation=='duplicate_tank':cfg['hot_water']['storage_l']=300
    if mutation=='source_budget':b['hourly'][0]['heater_electricity_kwh_by_source']['one physical resistance']+=1
    if mutation=='tap':p['zones']['z']['dhw_l'][0]+=1;p['payload_sha256']=digest(p['zones'])
    if mutation=='pipe':s['dhw_aggregate_loss_audit']['annual_pipe_loss_kwh']+=1
    if mutation=='backup':s['zones']['z']['dhw_generator_input_kwh']+=1
    if mutation=='metadata_hash':p['configuration_sha256']='0'*64
    with pytest.raises(ValueError):report.shared_dhw(cfg,case,p,e)


def test_unselected_reporting_does_not_change_existing_inputs_or_energy():
    s=system(24);assert 'reporting' not in s.model_dump(mode='json')
    from backend import penb_solar_shared_store as shared
    baseline=shared.calculate(s,[1.]*24,[200.,0.]*12,[10.]*24,[10.]*24)
    s.reporting=solar.Reporting.model_validate(reporting())
    decorated=shared.calculate(s,[1.]*24,[200.,0.]*12,[10.]*24,[10.]*24)
    assert baseline['annual']==decorated['annual'] and baseline['hourly']==decorated['hourly']


def test_formal_G_installed_solar_is_never_silently_X_without_facts():
    from backend.penb_document_contract import formal_data
    cfg,case,p,e=fixture();case['systems']['solar_thermal']['input'].pop('reporting')
    result=dict(cases={'actual':case},document_operands=p)
    data,missing=formal_data(result,cfg,dict(systems={'services':[], 'equipment_sources':e},metadata={}))
    assert data['G']['solar_thermal']==dict(present=True,incomplete=True)
    assert any(m['path']=='solar_thermal.reporting' for m in missing)


def test_actual_formal_G_routes_shared_store_to_common_system_not_zero_aggregate():
    from backend.penb_document_contract import formal_data
    cfg,case,p,e=fixture();s=case['systems'];s['end_uses']={'lighting':0.}
    # This documentary port has no lighting, independent of the other
    # source/dispatch witness. No full energy/PENB acceptance is claimed.
    for row in p['zones'].values():row['lighting_kwh']=[0.]*8760
    p['payload_sha256']=digest(p['zones'])
    result=dict(cases={'actual':case},document_operands=p)
    data,missing=formal_data(result,cfg,dict(systems={'services':[dict(service='dhw',present=True)], 'equipment_sources':e},metadata={}))
    assert data['G']['services']==[]
    one=next(iter(data['G']['dhw_systems'].values()))
    assert one['common_need_summary']['distribution_storage_efficiency']==pytest.approx(1/1.3)
    assert data['G']['solar_thermal']['present']
    assert not any(x['path'] in ('solar_thermal.reporting','used_service_operands/generator_inputs') for x in missing)


def test_actual_store_service_book_reaches_reporter_without_replacing_a_source(monkeypatch):
    """Real8760 store/service calculation; not a whole-building M2 campaign."""
    from backend import penb_solar_thermal_services as services,epb_building
    from backend.penb_assessment_models import ZoneUse
    cfg,meta,thermal=prepared();cfg.zones={'z':ZoneUse(profile_id='Obyt1',residential=True)}
    s=system(8760);s.reporting=solar.Reporting.model_validate(reporting())
    def forbidden(*a,**k):pytest.fail('Reporting cannot run a whole-building M2 solver')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    result=services.calculate(thermal,meta,cfg,solar_context=dict(system=s,irradiance=[0.]*8760,
        outdoor=[10.]*8760,source={'authored_service_book_only':True}))
    raw=cfg.model_dump(mode='json')
    zones={z:{k:values[k] for k in ('mechanical_flow_m3_h','dhw_l','lighting_kwh')} for z,values in meta['zones'].items()}
    port=dict(configuration_sha256=digest(raw),zones=zones,payload_sha256=digest(zones),
        hot_water={k:raw['hot_water'][k] for k in ('enabled','hot_c','cold_c')})
    got=report.shared_dhw(raw,{'systems':result},port,[dict(services=['dhw'],nominal_output_kw=8.)])
    assert got['common_need_summary']['useful_need_heat_kwh']==pytest.approx(8760)
    assert got['heat_ports']['solar_heat_to_store_kwh']==0.
    assert got['generation_sources'][0]['annual_carrier_input_kwh']>8760
    assert got['generation_sources'][1]['annual_carrier_input_kwh']<1e-8
    solar_row=report.installation(result)
    assert solar_row['annual_reported_used_gain_kwh']==0.
    assert not got['can_issue']


@pytest.mark.parametrize('independent',[False,True])
def test_current_G_renderer_and_field_witness_include_both_solar_and_common_DHW(monkeypatch,tmp_path,independent):
    """Layout-only composition; the archived case is not a new physical case."""
    import fitz
    from backend import penb_document_contract as contract,penb_assessment_pdf as pdf
    from test_penb_document_contract import current_template_case
    result=current_template_case();cfg,case,p,e=fixture()
    shared=report.shared_dhw(cfg,case,p,e);solar_row=report.installation(case['systems'])
    original=contract.formal_data
    def composition(*args,**kwargs):
        data,missing=original(*args,**kwargs)
        data['G']['solar_thermal']=deepcopy(solar_row)
        data['G']['dhw_systems']={shared['system_id']:deepcopy(shared)}
        if independent:
            extra=deepcopy(shared)
            extra.update(system_id='oddeleny',physical_store_volume_l=150.)
            extra['common_need_summary'].update(system_id='oddeleny',zone_ids=['vedlejsi'])
            extra['generation_sources'][0].update(kind='assessed_fitout_reference',system_id='oddeleny')
            data['G']['dhw_systems']['oddeleny']=extra
        data['G']['dhw_volume_m3']=shared['common_need_summary']['actual_DHW_volume_m3']
        data['G']['dhw_useful_kwh']=shared['common_need_summary']['useful_need_heat_kwh']
        data['G']['services']=[r for r in data['G']['services'] if r['service']!='dhw']
        return data,missing
    monkeypatch.setattr(contract,'formal_data',composition)
    path=tmp_path/'solar-shared-DHW-layout-only.pdf'
    proof=pdf.create_client_pdf(path,result,preview=True)
    assert proof['all_expected_text_present'] and proof['sections_a_to_k_ordered']
    assert not proof['can_issue']
    assert any(k.startswith('G.solar_thermal.') for k in proof['field_values_verified'])
    assert any(k.startswith('G.dhw_system.') for k in proof['field_values_verified'])
    with fitz.open(path) as d:
        text=' '.join(pg.get_text() for pg in d)
        assert 'Solární termická soustava: X' not in text
        assert 'Elektrický dohřev solárního zásobníku' in text
        assert 'Přijaté teplo kolektorového okruhu' in text
        if independent:
            assert 'Příprava teplé vody - oddeleny' in text
            assert 'TV / vedlejsi' in text and '150,000 l' in text
            assert proof['field_values_verified']['G.dhw.distribution_efficiency']=='X'
        for pg in d:
            for b in pg.get_text('blocks'):
                assert b[0]>=40 and b[2]<=pg.rect.width-40+.2
                assert b[1]>=20 and b[3]<=pg.rect.height-12


def test_shared_store_report_uses_heat_at_ports_and_reports_fuel_separately():
    cfg,case,port,equipment=fixture()
    book=case['systems']['solar_thermal']
    system_input=book['input']
    system_input['layout']='integrated_solar_declared_sources_DHW_MethodA'
    store=system_input['method_a_store']
    store['heater_conversion']='declared_fixed_output_carrier_conversion'
    sid='one physical resistance'
    store['source_conversions']={sid:dict(source_basis=basis(),carrier='gas',
        efficiency_to_store_ports=.5,external_active_auxiliary_w=0,
        input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
        runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')}
    for row in book['hourly']:
        row.update(resistance_input_kwh=0.,source_heat_kwh=.7,
                   heater_electricity_kwh_by_source={},
                   source_carrier_accounting={sid:dict(carrier='gas',carrier_input_kwh=1.4)})
    book['annual'].update(resistance_input_kwh=0.,source_heat_kwh=.7*8760)
    got=report.shared_dhw(cfg,case,port,equipment)
    source=got['generation_sources'][0]
    assert source['carrier']=='gas'
    assert source['annual_carrier_input_kwh']==pytest.approx(1.4*8760)
    assert source['thermal_outlet_kwh']==pytest.approx(.7*8760)
    assert got['heat_port_denominator_kwh']==pytest.approx(1.3*8760)
    assert report.installation(case['systems'])['annual_reported_used_gain_kwh']==pytest.approx(.4*8760)
    book['hourly'][0]['source_carrier_accounting'][sid]['carrier_input_kwh']+=.1
    with pytest.raises(ValueError,match='hodinové teplo dohřevu'):
        report.shared_dhw(cfg,case,port,equipment)


def test_combined_store_dhw_report_requires_sourced_efficiency_and_filters_heating():
    cfg,case,port,equipment=fixture()
    book=case['systems']['solar_thermal']
    raw=book['input']
    raw.update(serve_heating=True,layout='integrated_solar_declared_sources_H_DHW_MethodA')
    store=raw['method_a_store']
    sid='one physical resistance'
    modes=['heating','dhw']*4380
    store['heater_conversion']='declared_fixed_output_carrier_conversion'
    store['layout']['heating_minimum_c']=raw['heating_minimum_c']
    store['layout']['heaters_in_priority_order'][0]['serves_heating']=True
    store['source_conversions']={sid:dict(source_basis=basis(),carrier='electricity',
        efficiency_to_store_ports=1,external_active_auxiliary_w=0,
        input_boundary='delivered_carrier_on_net_calorific_value_for_fuels',
        runtime_boundary='fixed_output_at_heater_thermal_power_no_standby')}
    store['alternate_source_control']=dict(basis=basis(),service_by_source_hourly={sid:modes},
        collector_service_hourly=modes)
    book.update(shared_service_carrier_allocation_resolved=True,
                original_H_generator_need_kwh=8760.,residual_H_generator_need_kwh=.9*8760)
    for mode,row in zip(modes,book['hourly']):
        row.update(resistance_input_kwh=0.,source_heat_kwh=.7,heating_kwh=.1,store_loss_kwh=.1,
            source_carrier_accounting={sid:dict(carrier='electricity',carrier_input_kwh=.7,controlled_service=mode)})
    book['annual'].update(resistance_input_kwh=0.,source_heat_kwh=.7*8760,
                         heating_kwh=.1*8760,store_loss_kwh=.1*8760)
    with pytest.raises(ValueError,match='doloženou účinnost'):
        report.shared_dhw(cfg,case,port,equipment)
    declared=dict(value=.8,source_basis=basis())
    got=report.shared_dhw(cfg,case,port,equipment,declared)
    assert got['reported_efficiency_evidence']==declared
    assert got['common_need_summary']['distribution_storage_efficiency']==.8
    assert got['heat_port_denominator_kwh']==pytest.approx(8760/.8)
    assert got['generation_sources'][0]['annual_carrier_input_kwh']==pytest.approx(.7*4380)
    assert got['heat_ports']['store_signed_loss_kwh']==pytest.approx(.1*8760)
    assert got['heating_generation_sources'][0]['annual_carrier_input_kwh']==pytest.approx(.7*4380)
    from backend.penb_document_contract import formal_data
    case['thermal']=dict(annual_heating_need_kwh=8760.)
    case['systems']['end_uses']={'lighting':0.}
    port['zones']['z']['lighting_kwh']=[0.]*8760
    port['payload_sha256']=digest(port['zones'])
    case['systems']['zones']['z']['heating_generator_input_kwh']=.9*8760
    technical=dict(services=[
        dict(service='heating',present=True,carrier='gas',kind='boiler',nominal_output_kw=10.,
             generation_factor=.8,distribution_efficiency=1.,emission_efficiency=1.),
        dict(service='dhw',present=True)],equipment_sources=equipment)
    data,missing=formal_data(dict(cases={'actual':case},document_operands=port),cfg,
        dict(systems=technical,metadata={'template_facts':{'dhw_distribution_storage_efficiency':declared}}))
    heat_rows=[r for r in data['G']['services'] if r['service']=='heating']
    assert len(heat_rows)==2
    assert all(r['coverage_percent'] is None for r in heat_rows)
    assert heat_rows[1]['id']==sid and heat_rows[1]['generator_input_kwh']==pytest.approx(.7*4380)
    book['hourly'][0]['source_carrier_accounting'][sid]['controlled_service']='dhw'
    with pytest.raises(ValueError,match='režim zdroje'):
        report.shared_dhw(cfg,case,port,equipment,declared)


def test_cold_start_report_excludes_undelivered_stock_and_rejects_state_changes():
    from test_penb_solar_thermal_hourly import spec
    s = spec(serve_heating=False)
    s.cold_start_boundary_basis = s.source_basis
    metadata = reporting()
    metadata['gain_boundary'] = 'solar_only_store_outlet'
    s.reporting = solar.Reporting.model_validate(metadata)
    b = solar.calculate(s, [0.]*8760, [0.]*8760, [0.]*8759+[600.], [10.]*8760)
    systems = dict(solar_thermal=b, carrier_end_uses_kwh={'onsite_solar_thermal': {'dhw': 0.}})
    row = report.installation(systems)
    assert row['annual_accepted_store_heat_kwh'] > 0.
    assert row['annual_storage_change_kwh'] > 0.
    assert row['auxiliary_equation_comparison']['applied_pump_runtime_h'] > 0.
    b['auxiliary_equation_comparison']['applied_pump_runtime_h'] += 1.
    with pytest.raises(ValueError,match='výkaz solárního čerpadla'):
        report.installation(systems)
    b['auxiliary_equation_comparison']['applied_pump_runtime_h'] -= 1.
    b['hourly'][0]['loop_loss_kwh'] += .01
    with pytest.raises(ValueError,match='Výstup kolektorového okruhu.*hodině 1'):
        report.installation(systems)
    b['hourly'][0]['loop_loss_kwh'] -= .01

    assert row['annual_reported_used_gain_kwh'] == 0.
    # A stale intermediate layer state leaves the annual sum and both
    # boundary snapshots unchanged, but breaks the physical state witness.
    b['hourly'][100]['layer_temperatures_c'][0] += 1.
    with pytest.raises(ValueError, match='teplotám vrstev v hodině 101'):
        report.installation(systems)
    b['hourly'][100]['layer_temperatures_c'][0] -= 1.

    # An equal and opposite edit keeps the annual total and each local
    # balance (loss compensates stock), but breaks adjacent-hour continuity.
    for index, delta in [(100, .1), (101, -.1)]:
        b['hourly'][index]['storage_change_kwh'] += delta
        b['hourly'][index]['store_loss_kwh'] -= delta
    with pytest.raises(ValueError, match='nenavazuje na předchozí hodinu 101'):
        report.installation(systems)
    for index, delta in [(100, .1), (101, -.1)]:
        b['hourly'][index]['storage_change_kwh'] -= delta
        b['hourly'][index]['store_loss_kwh'] += delta
    b['initial_layer_temperatures_c'][0] += 1.
    with pytest.raises(ValueError, match='studenému startu'):
        report.installation(systems)


def test_method_a_initial_stock_closes_annual_balance_without_solar_credit():
    from backend import penb_solar_shared_store as shared

    n = 8760
    raw = system(n).model_dump(mode='json')
    raw['reporting'] = reporting()
    raw['method_a_store']['layout']['heaters_in_priority_order'][0]['layer'] = 4
    raw['method_a_store']['initialization'] = dict(
        source_basis=basis(), heater_id_by_layer={4:'one physical resistance'})
    raw['method_a_store']['available_fractions_hourly']['one physical resistance'] = [0.]*n
    solar_system = solar.System.model_validate(raw)
    result = shared.calculate(solar_system,[.25]+[0.]*(n-1),[0.]*n,[10.]*n,[10.]*n)
    systems = dict(solar_thermal=result,carrier_end_uses_kwh={})
    row = report.installation(systems)
    # Only the upper 75 L starts at the heater setpoint, 50 K above mains.
    assert result['initial_layer_temperatures_c'] == [10.,10.,10.,60.]
    assert result['periodic_cycles'] == 0
    assert row['initial_stored_heat_kwh'] == pytest.approx(75*.00116*50)
    assert row['annual_storage_change_kwh'] == pytest.approx(
        row['final_stored_heat_kwh'] - row['initial_stored_heat_kwh'])
    assert result['annual']['dhw_kwh'] == pytest.approx(.25)
    assert result['annual']['resistance_input_kwh'] == 0.
    assert row['annual_reported_used_gain_kwh'] == 0.
    assert not row['initial_stock_energy_origin_inferred']
    result['initial_stored_heat_kwh'] += .1
    with pytest.raises(ValueError,match='počáteční zásoba'):
        report.installation(systems)


@pytest.mark.parametrize('assignment',[{}, {3:'one physical resistance',4:'one physical resistance'}, {4:'foreign'}])
def test_method_a_initial_stock_requires_a_physical_heater_for_every_affected_layer(assignment):
    raw = system().model_dump(mode='json')
    raw['method_a_store']['layout']['heaters_in_priority_order'][0]['layer'] = 4
    raw['method_a_store']['initialization'] = dict(source_basis=basis(),heater_id_by_layer=assignment)
    with pytest.raises(ValueError,match='Počáteční stav'):
        solar.System.model_validate(raw)
