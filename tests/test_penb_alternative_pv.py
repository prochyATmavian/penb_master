"""Bounded PV source preparation and cash-port adapters, not a PENB claim."""
from copy import deepcopy
import json
from pathlib import Path
import shutil

import pytest

from backend import penb_alternative_pv as provider,penb_pv_accounting as accounting
from backend.penb_assessment_models import Assessment

ROOT=Path(__file__).resolve().parents[1]


def configuration():
    return Assessment.model_validate(json.loads((ROOT/'artifacts/penb-pv-accounting-2026-10-27/fixture001/configuration.json').read_text()))


def authored_ports():
    cfg=configuration();basis=cfg.pv.accounting_evidence.source_basis
    request=accounting.Request(method=accounting.METHOD,source_basis=basis,
        epb_electricity_kwh={'lighting':[1.]*8760},non_epb_electricity_kwh=[.5]*8760,
        pv_net_production_kwh=[.75]*8760,other_carriers_kwh={'gas':{'heating':[2.]*8760}})
    actual=accounting.calculate(request)
    systems=dict(photovoltaic_accounting=dict(input=request.model_dump(mode='json'),calculation=actual,
        input_stage='Actual source and service demands before PV allocation, not annual imports fitted back into an hourly profile'),
        hourly=[dict(hour_of_year=i+1,grid_all_kwh=.75,export_kwh=0.) for i in range(8760)],
        fuel_energy_output_basis='net_calorific_value')
    return cfg,dict(cases={'actual':{'systems':systems}})


def test_physical_adapter_uses_complete_preallocation_gas_and_final_AC_ports():
    cfg,result=authored_ports();before=deepcopy(result)
    book=provider.physical_book(cfg,result,'owned-test-building')
    ports={p.port_id:p for p in book.ports}
    assert sum(ports['gas'].hourly_kwh)==17520.
    assert sum(ports['grid'].hourly_kwh)==6570.
    assert sum(ports['pv'].hourly_kwh)==0.
    assert book.other_load_profile_kwh==[.5]*8760 and result==before
    assert set((p.direction,p.port_id,p.energy_basis) for p in book.ports)=={
        ('import','gas','fuel_LHV'),('import','grid','electricity_AC'),('actual_export','pv','electricity_AC')}


def test_battery_alternative_prices_physical_meter_ports_without_battery_loss_as_import():
    from backend import penb_battery_book as battery
    from test_penb_battery_book import spec

    cfg = configuration()
    cfg.pv.battery_subsystem = spec()
    physical = battery.physical_request(cfg.pv.battery_subsystem,
        epb_electricity_kwh={'lighting': [.25, .5] * 4380},
        non_epb_electricity_kwh=[.25] * 8760, pv_net_production_kwh=[2., 0.] * 4380,
        other_carriers_kwh={'gas': {'heating': [2.] * 8760}})
    request = battery.Request(method=battery.METHOD, spec=cfg.pv.battery_subsystem, physical=physical)
    calculated = battery.calculate(request)
    # Every pair stores 1.25 kWh AC, releases .5 and loses .75. Export
    # after charging and subsequent non-EPB grid import are each .25 kWh.
    rows = [dict(hour_of_year=n+1, grid_all_kwh=0. if n % 2 == 0 else .25,
                 export_kwh=.25 if n % 2 == 0 else 0.) for n in range(8760)]
    systems = dict(photovoltaic_battery_subsystem=dict(input=request.model_dump(mode='json'),
        calculation=calculated), hourly=rows, fuel_energy_output_basis='net_calorific_value')
    result = {'cases': {'actual': {'systems': systems}}}
    book = provider.physical_book(cfg, result, 'owned-test-building')
    ports = {port.port_id: port.hourly_kwh for port in book.ports}
    assert ports['gas'] == [2.] * 8760
    assert ports['grid'] == pytest.approx([0., .25] * 4380)
    assert ports['pv'] == pytest.approx([.25, 0.] * 4380)
    assert book.other_load_profile_kwh == [.25] * 8760
    assert calculated['annual_battery_loss_kwh'] == pytest.approx(.75 * 4380)

    rows[0]['export_kwh'] -= .01
    rows[1]['export_kwh'] += .01
    with pytest.raises(ValueError, match='actual PV export hour 1'):
        provider.physical_book(cfg, result, 'owned-test-building')


@pytest.mark.parametrize('mutation',['AC_import','PV_export','hour','gas_basis','saved_account','stage','CHP'])
def test_cash_port_adapter_rejects_changed_physical_port_and_boundary(mutation):
    cfg,result=authored_ports();s=result['cases']['actual']['systems']
    if mutation=='AC_import':s['hourly'][9]['grid_all_kwh']+=.1
    elif mutation=='PV_export':s['hourly'][9]['export_kwh']+=.1
    elif mutation=='hour':s['hourly'][9]['hour_of_year']=9
    elif mutation=='gas_basis':s['fuel_energy_output_basis']='gross_calorific_value'
    elif mutation=='saved_account':s['photovoltaic_accounting']['calculation']['series']['grid_epb_kwh'][9]+=.1
    elif mutation=='stage':s['photovoltaic_accounting']['input_stage']='annual totals allocated backwards'
    else:s['CHP_annual_physical']={}
    with pytest.raises(ValueError):provider.physical_book(cfg,result,'owned-test-building')


@pytest.mark.parametrize('field,value',[('battery_kwh',1.),('immersion_kw',2.),('export_credit',True)])
def test_known_unsupported_PV_coupling_rejected_before_any_year(field,value):
    cfg=configuration();setattr(cfg.pv,field,value)
    with pytest.raises(ValueError,match='no battery'):provider._support(cfg)


@pytest.mark.parametrize('carrier,kind',[('district_other','district'),('wood','boiler'),('electricity','heat_pump')])
def test_unsupported_upstream_scope_rejected_before_expensive_calculation(carrier,kind):
    cfg=configuration();source=cfg.shared_heating_dhw_supply.sources[0]
    source.carrier=carrier;source.kind=kind
    with pytest.raises(ValueError,match='gas/electric'):provider._support(cfg)


def test_adapter_does_not_infer_costs_from_statutory_or_primary_indices():
    cfg,result=authored_ports();s=result['cases']['actual']['systems']
    s['annual_nonrenewable_primary_kwh']=987654321.
    s['annual_delivered_kwh']=876543210.
    s['carriers']={'gas':123456789.,'electricity':234567890.}
    book=provider.physical_book(cfg,result,'owned-test-building')
    assert sum(next(p for p in book.ports if p.port_id=='gas').hourly_kwh)==17520.
    # This arithmetic adapter does not itself accept the inconsistent case;
    # provider.run performs independent current method/result review first.
    assert not hasattr(book,'method_acceptance_granted')


@pytest.fixture
def current_source(tmp_path,monkeypatch,refresh_archived_penb_inputs):
    from backend import store,epb_building,epb_research,penb_hourly,penb_systems,penb_pipeline_calculation
    source=ROOT/'artifacts/penb-h1-implementation-2026-10-30/h2-pv-scenario015/prepared015/data'
    data=tmp_path/'source';shutil.copytree(source,data);monkeypatch.setattr(store,'DATA',data)
    def forbidden(*args,**kwargs):pytest.fail('Source prepare must reject/prepare without any annual solver.')
    for module in (epb_building,epb_research,penb_hourly,penb_systems,penb_pipeline_calculation):
        if hasattr(module,'calculate'):monkeypatch.setattr(module,'calculate',forbidden)
    archived=store.get(store.list_projects()[0]['id'])
    document=store.save(refresh_archived_penb_inputs(archived),expected=archived.revision)
    study=next(iter(document.penb[provider.intake.REGISTRY].values()))
    return store,document,study


def test_real_source_prepare_compiles_both_own_variants_without_any_annual_call(current_source):
    store,doc,study=current_source;before=doc.model_dump_json()
    result=provider.prepare(doc.id,doc.revision,study['id'],study['candidates'][0]['id'])
    assert result['before']['configuration'].pv.capacity_kwp==3.8
    assert result['after']['configuration'].pv.capacity_kwp==5.
    for side in ('before','after'):
        assert result[side]['configuration'].constructions['wall'].u_w_m2k==.2
        assert result[side]['configuration'].ground_basements['Z1'].wall_resistance_m2k_w==4.87
        assert result[side]['operator']['operator_verified']
        assert not result[side]['operator']['results_checked']
    assert result['binding']['before_configuration_sha256']!=result['binding']['after_configuration_sha256']
    assert not result['annual_calculation_performed']
    assert store.get(doc.id).model_dump_json()==before and store.jobs(doc.id)==[]


def test_pv_prepare_uses_the_separately_declared_battery_in_each_variant(current_source, refresh_archived_penb_inputs):
    from backend import penb
    from test_penb_battery_book import spec
    from test_penb_pv_storage import battery

    store, doc, study = current_source
    draft = doc.model_copy(deep=True)
    original = penb.input_map(draft)['renewables']['value']['calculation']['pv']
    before_battery = spec()
    after_battery = spec(battery=battery(rated_capacity_kwh=2., usable_capacity_kwh=2.))
    original['battery_subsystem'] = before_battery.model_dump(mode='json')
    design = study['candidates'][0]['design']['source_ref']
    package_id = design['target_path'].split('/')[-1]
    package = draft.penb['measures_source_packages'][package_id]
    change, = (item for item in package['changes'] if item['path'] == 'pv')
    change['value']['battery_subsystem'] = after_battery.model_dump(mode='json')
    next(fact for fact in draft.source_data['facts'] if fact['id'] == design['fact_id'])['value'] = deepcopy(package)
    document = store.save(refresh_archived_penb_inputs(draft), expected=doc.revision)
    prepared = provider.prepare(document.id, document.revision, study['id'], study['candidates'][0]['id'])
    for side, capacity, specification in [('before', 3.8, before_battery), ('after', 5., after_battery)]:
        cfg = prepared[side]['configuration']
        assert cfg.pv.capacity_kwp == capacity and cfg.pv.battery_subsystem == specification
        assert prepared[side]['operator']['operator_verified']
        assert not prepared[side]['operator']['results_checked']
    assert store.jobs(document.id) == []


@pytest.mark.parametrize('shared_store', [False, True])
def test_pv_prepare_preserves_registered_independent_solar_thermal(
        current_source, refresh_archived_penb_inputs, shared_store):
    from backend import penb
    from test_penb_solar_shared_store import system as shared_system
    from test_penb_solar_thermal_hourly import spec

    store, doc, study = current_source
    installed = shared_system(8760) if shared_store else spec(serve_dhw=False)
    document = doc.model_copy(deep=True)
    renewables = penb.input_map(document)['renewables']['value']
    renewables.update(installed=True, solar_thermal=installed.model_dump(mode='json'))
    document = store.save(refresh_archived_penb_inputs(document), expected=doc.revision)
    args = (document.id, document.revision, study['id'], study['candidates'][0]['id'])
    if shared_store:
        with pytest.raises(ValueError, match='without a shared solar store'):
            provider.prepare(*args)
        return

    result = provider.prepare(*args)
    assert result['binding']['installed_solar_sha256'] == provider.digest(installed)
    for side, capacity in (('before', 3.8), ('after', 5.)):
        case = result[side]
        assert case['configuration'].pv.capacity_kwp == capacity
        assert case['solar_installed'] == installed
        assert case['compiled']['pipeline_solar_thermal'] == installed.model_dump(mode='json')
    assert store.get(document.id).model_dump_json() == document.model_dump_json()


def test_source_features_transport_is_fresh_and_does_not_change_physical_or_service_inputs(current_source):
    _,doc,_=current_source
    from backend import penb_workflow,penb_project_adapter
    cfg=penb_workflow.configuration(doc);workflow=penb_workflow.report(doc)
    bare=penb_project_adapter.compile_project(doc,cfg)
    bound=provider._compile(doc,cfg)
    assert bound['pipeline_input_features']==workflow['features']
    assert bound['input_review']==workflow
    assert bound['pipeline_input_features']['humidity'] is False
    assert bound['actual'].model_dump_json()==bare['actual'].model_dump_json()
    assert bound['services']==bare['services']
    assert bound['configuration_sha256']==bare['configuration_sha256']


@pytest.mark.parametrize('mutation',['missing-gas','wrong-basis','unexpected-port','excluded-candidate'])
def test_unusable_candidate_or_price_inventory_rejected_before_any_year(current_source,mutation):
    store,doc,study=current_source;draft=doc.model_copy(deep=True)
    candidate=draft.penb[provider.intake.REGISTRY][study['id']]['candidates'][0]
    if mutation=='missing-gas':candidate['economics']['tariffs']=[t for t in candidate['economics']['tariffs'] if t['port_id']!='gas']
    elif mutation=='wrong-basis':candidate['economics']['tariffs'][0]['energy_basis']='fuel_HHV'
    elif mutation=='unexpected-port':candidate['economics']['tariffs'][0]['port_id']='unmatched'
    else:
        candidate['technical']['declaration']='source_excluded';candidate.pop('design');candidate.pop('economics')
    # A self-consistent new registry/Fact body cannot waive the independent
    # provider-specific preflight, even if all client hashes are refreshed.
    value=draft.penb[provider.intake.REGISTRY][study['id']]
    next(f for f in draft.source_data['facts'] if f['targets']==[provider.intake.target(study['id'])])['value']=deepcopy(value)
    draft=store.save(draft,expected=doc.revision)
    with pytest.raises(ValueError,match='explicit gas-LHV|proposed feasible'):
        provider.prepare(doc.id,draft.revision,study['id'],study['candidates'][0]['id'])
    assert store.jobs(doc.id)==[]


def test_pv_installation_uses_actual_no_pv_baseline_hourly_book():
    from backend import penb_systems
    from backend.penb_assessment_models import Generator
    from test_penb_assessment import service_fixture

    cfg, services, thermal = service_fixture()
    cfg.zones = dict(list(cfg.zones.items())[:1])
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=1.,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    result = {'cases': {'actual': {'thermal': thermal,
        'systems': penb_systems.calculate(thermal, services, cfg)}}}
    book = provider.physical_book(cfg, result, 'building', compiled={'services': services})
    assert [(p.port_id, p.hourly_kwh[0]) for p in book.ports] == [('gas', 1.), ('grid', 0.), ('pv', 0.)]


def test_independent_solar_heat_stays_out_of_pv_cash_ports(monkeypatch):
    from backend import penb_solar_thermal_main as solar_main, penb_solar_thermal_services
    from backend.penb_assessment_models import Generator
    from test_penb_assessment import service_fixture
    from test_penb_pv15316_integration import selected_pv
    from test_penb_solar_thermal_hourly import spec

    cfg, services, thermal = service_fixture()
    cfg.zones = dict(list(cfg.zones.items())[:1])
    cfg.heating = Generator(kind='boiler', carrier='gas', performance=1.,
        distribution_efficiency=1., emission_efficiency=1., auxiliary_active_w=0.)
    system = spec(serve_dhw=False)
    irradiation = [500. if i % 24 == 12 else 0. for i in range(8760)]
    ctx = dict(system=system, irradiance=irradiation, outdoor=[12.]*8760, source={})
    monkeypatch.setattr(solar_main, 'context', lambda *_: ctx)
    services['pv_irradiation_w_m2'] = irradiation
    compiled = dict(services=services, pipeline_solar_thermal=system.model_dump(mode='json'))
    before = penb_solar_thermal_services.calculate(thermal, services, cfg, solar_context=ctx)
    cfg_after = cfg.model_copy(deep=True)
    cfg_after.pv = selected_pv()
    cfg_after.pv.accounting_evidence = accounting.AccountingEvidence(method=accounting.METHOD,
        source_basis=system.source_basis, production_location='on_assessed_building',
        producer_allocation='only_assessed_building')
    after = penb_solar_thermal_services.calculate(thermal, services, cfg_after, solar_context=ctx)

    def result(systems):
        return {'cases': {'actual': {'thermal': thermal, 'systems': systems}}}

    books = [provider.physical_book(current, result(systems), 'building', compiled=compiled)
             for current, systems in ((cfg, before), (cfg_after, after))]
    before_ports, after_ports = ({port.port_id: port.hourly_kwh for port in book.ports} for book in books)
    assert before['solar_thermal'] == after['solar_thermal']
    assert before['carriers']['onsite_solar_thermal'] > 0.
    assert before_ports['gas'] == after_ports['gas']
    assert sum(after_ports['gas']) == pytest.approx(after['carriers']['gas'])
    assert sum(after_ports['grid']) < sum(before_ports['grid'])
    assert sum(before_ports['pv']) == 0. < sum(after_ports['pv'])
    with pytest.raises(ValueError, match='source-bound installed solar thermal'):
        provider.physical_book(cfg_after, result(after), 'building', compiled={'services': services})
