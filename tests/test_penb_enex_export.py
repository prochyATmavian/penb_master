"""Transport/units regressions, deliberately not ENEX import acceptance."""
import copy
import hashlib
from xml.etree import ElementTree as ET
import pytest
from backend import penb_enex, penb_document


def result():
    return dict(project_id='synthetic-export', created='2026-10-25T12:00:00Z',
        energy_reference_area_m2=80, configuration_sha256='a'*64,
        configuration={'zones': {'z1': {'mechanical_ventilation': False}}},
        protocol=dict(metadata=None, geometry={'external_conditioned_volume_m3': 216}),
        envelope_actual=dict(area_m2=200, elements=[dict(id='wall1', zone_id='z1',
            construction='Stěna & <okno>', area_m2=200, u_assessed_w_m2k=.3)]),
        zones=[dict(zone_id='z1', name='Zóna & <1>')],
        indicators={'actual': {key: dict(actual=value, reference=ref, energy_class='B', provisional=True)
            for key, value, ref in [('delivered', 125, 150), ('nonrenewable_primary', 130, 90),
                                   ('mean_u', .3, .4), ('heating', 100, 120), ('dhw', 25, 30)]}},
        cases=dict(actual=dict(thermal=dict(annual_heating_need_kwh=6400),
            systems=dict(annual_delivered_kwh=10000, carriers={'electricity': 1000, 'gas': 9000})),
            reference=dict(thermal=dict(annual_heating_need_kwh=7200))))


def test_export_uses_specific_indicators_and_classification_reference_without_area_rescaling():
    r=result();before=copy.deepcopy(r)
    xml,audit=penb_enex.export(r);root=ET.fromstring(xml)
    assert root.tag=='penb' and root.findtext('celkovaDodanaEnergie')=='125'
    assert root.findtext('neobnovitelnaPrimarniEnergieRef')=='90'
    assert root.findtext('mernaPotrebaTeplaVyt')=='80.0'
    assert root.findtext('mernaPotrebaTeplaVytRef')=='90.0'
    assert root.findtext('soucinitelProstupuTepla')=='0.30'
    assert root.find('celkovaDodanaEnergie').attrib=={'zatrideni':'B'}
    assert r==before and audit['xml_sha256']==hashlib.sha256(xml).hexdigest()
    assert not audit['can_submit'] and not audit['can_issue']
    assert not audit['xsd_validation_performed'] and not audit['official_import_test_performed']
    assert audit['verification_status']=='active_export_implementation'
    assert audit['portal_submission']=='TODO_deferred_by_user'
    assert audit['deferred_scope']=='authenticated_portal_submission_only'
    assert audit['classifications_are_provisional']
    assert penb_enex.export(r)==(xml,audit)


def test_ground_element_exports_construction_u_with_legacy_replay():
    r = result()
    floor = r['envelope_actual']['elements'][0]
    floor.update(id='floor1', boundary='Ground', u_w_m2k=.40, u_assessed_w_m2k=.22)
    xml, audit = penb_enex.export(r)
    path = 'zona/konstrukceObalky/soucinitelProstupuTepla'
    assert ET.fromstring(xml).findtext(path)=='0.400000'
    assert any(row['source']=='envelope.elements.floor1.u_w_m2k' for row in audit['emitted_fields'])

    r['protocol']['enex'] = dict(export=dict(version=penb_enex.PREVIOUS_CONSTRUCTION_VERSION))
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).findtext(path)=='0.220000'
    assert audit['version']==penb_enex.PREVIOUS_CONSTRUCTION_VERSION

    r['protocol'].pop('enex')
    floor.pop('u_w_m2k')
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find(path) is None
    assert any(row['xml_path']=='/penb/zona[z1]/konstrukceObalky[floor1]/soucinitelProstupuTepla'
               and 'U_g nebylo dosazeno' in row['reason'] for row in audit['omitted_fields'])


def test_unknowns_are_omitted_not_filled_with_vendor_contacts_years_or_verdicts():
    r=result();r['indicators']['actual']['dhw']['energy_class']=None
    xml,audit=penb_enex.export(r);root=ET.fromstring(xml)
    assert root.find('splneniVyhlasky') is None
    assert root.find('rokUvedeniProvozu') is None
    assert root.find('typBudovy') is None
    assert root.find('.//jmenovityPrikon') is None
    assert root.find('identProgramu/email') is None
    assert root.find('teplaVoda').attrib=={}
    assert root.find('zona').attrib['nazev']=='Zóna & <1>'
    assert root.find('zona/konstrukceObalky').attrib['nazevKonstrukce']=='Stěna & <okno>'
    assert audit['omitted_fields'] and not audit['complete_payload']


def test_invalid_xml_characters_are_rejected_instead_of_creating_a_broken_file():
    r=result();r['zones'][0]['name']='Zóna\x01'
    with pytest.raises(ValueError,match='XML'):penb_enex.export(r)


def test_export_maps_homogeneous_material_layers_in_order_and_keeps_complex_assembly_unmapped():
    from test_penb_constructions import fixture
    r = result()
    assembly = fixture(0)
    template = assembly['sections'][0]
    assembly['layers'] = [dict(id='render', name='Render', thickness_m=.005),
                          dict(id='insulation', name='Insulation', thickness_m=.2)]
    template['materials'] = {
        key: dict(name=name, kind='solid_nonmetal', conductivity_w_mk=value, basis=assembly['source_basis'])
        for key, name, value in [('render', 'Omítka', .87), ('insulation', 'Izolace', .042)]}
    r['configuration']['constructions'] = {'wall1': {'assembly': assembly}}
    r['envelope_actual']['elements'][0]['construction'] = 'wall1'
    xml, audit = penb_enex.export(r)
    layers = ET.fromstring(xml).findall('.//skladbaKonstrukce/vrstva')
    assert [(layer.get('nazev'), layer.findtext('tloustka'), layer.findtext('soucTepVodivosti'))
            for layer in layers] == [('Omítka', '5.00', '0.8700'), ('Izolace', '200.00', '0.0420')]
    assert not audit['xsd_validation_performed']
    r['configuration']['constructions']['wall1']['assembly'] = fixture(2)
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('.//skladbaKonstrukce') is None
    assert any(entry['xml_path'].endswith('/skladbaKonstrukce') for entry in audit['omitted_fields'])


def test_carrier_percent_scope_is_not_renormalized_when_ambient_code_is_unknown():
    r=result();xml,_=penb_enex.export(r)
    assert [float(e.text) for e in ET.fromstring(xml).findall('.//energonositelPodil')]==[10,90]
    r['cases']['actual']['systems']['carriers']['ambient']=2000
    xml,audit=penb_enex.export(r)
    assert ET.fromstring(xml).find('podilEnergonositeluDodaneEnergii') is None
    assert any('ambient' in row['reason'] for row in audit['omitted_fields'])


def test_explicit_carrier_aliases_are_summed_before_rounding():
    from test_epb_building import BASIS
    r = result()
    r['protocol']['metadata'] = {'enex_export': dict(source_basis=BASIS,
        carrier_codes={'district_efficient_other': 'Supplied heat', 'district_other': 'Supplied heat'})}
    systems = r['cases']['actual']['systems']
    systems['carriers'] = {'electricity': 3333.34, 'district_efficient_other': 3333.33, 'district_other': 3333.33}
    xml, audit = penb_enex.export(r)
    rows = ET.fromstring(xml).findall('.//energonositelPodil')
    assert {row.get('energonositel'): row.text for row in rows} == {'Supplied heat': '66.67', 'Elektřina': '33.33'}
    assert len(rows) == 2
    assert any('systems.carriers.district_efficient_other + systems.carriers.district_other' in row['source']
               for row in audit['emitted_fields'])


def test_solar_thermal_export_requires_explicit_mapping_and_verified_useful_output_boundary():
    from numpy import float64
    from test_epb_building import BASIS
    r = result()
    systems = r['cases']['actual']['systems']
    systems['solar_thermal'] = dict(input={'serve_heating': True, 'serve_dhw': True},
        hourly=[dict(hour_of_year=hour, heating_kwh=float64(500./8760), dhw_kwh=400./8760)
                for hour in range(1, 8761)],
        annual=dict(collector_kwh=1300., heating_kwh=500., dhw_kwh=400.))
    systems['carrier_end_uses_kwh'] = {'onsite_solar_thermal': dict(heating=500., dhw=400.)}
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('vyrobnaEnergie') is None
    assert any('Solární termika' in row['reason'] for row in audit['omitted_fields'])
    r['protocol']['metadata'] = dict(enex_export=dict(source_basis=BASIS,
        solar_thermal_production=dict(type_code='Synthetic supplied code', source_basis=BASIS,
            reporting_boundary='dedicated_solar_store_useful_output_to_building_services')))
    xml, _ = penb_enex.export(r)
    production = ET.fromstring(xml).find('vyrobnaEnergie')
    assert production.find('vyrobnaEnergieTyp').get('typ') == 'Synthetic supplied code'
    assert production.findtext('vyrobenaEnergie') == '900.0'
    systems['solar_thermal']['hourly'][0]['dhw_kwh'] += 1.
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('vyrobnaEnergie') is None
    assert any('hodinové a roční' in row['reason'] for row in audit['omitted_fields'])
    r['protocol']['enex'] = {'export': {'version': penb_enex.PREVIOUS_SOLAR_VERSION}}
    xml, audit = penb_enex.export(r)
    assert audit['version'] == penb_enex.PREVIOUS_SOLAR_VERSION
    assert ET.fromstring(xml).find('vyrobnaEnergie').findtext('vyrobenaEnergie') == '900.0'
    r['protocol'].pop('enex')
    systems['solar_thermal']['hourly'][0]['dhw_kwh'] -= 1.
    systems['solar_thermal']['hourly'][0]['hour_of_year'] = 2
    xml, _ = penb_enex.export(r)
    assert ET.fromstring(xml).find('vyrobnaEnergie') is None
    systems['solar_thermal']['hourly'][0]['hour_of_year'] = 1
    systems['solar_thermal']['input']['method_a_store'] = {}
    xml, _ = penb_enex.export(r)
    assert ET.fromstring(xml).find('vyrobnaEnergie') is None


def test_cold_start_solar_export_uses_delivered_heat_and_excludes_remaining_stock():
    from backend import penb_solar_thermal_hourly as solar
    from test_penb_solar_reporting import reporting
    from test_penb_solar_thermal_hourly import spec

    r = result()
    system = spec(serve_dhw=False)
    system.cold_start_boundary_basis = system.source_basis
    system.reporting = solar.Reporting.model_validate(reporting())
    r['protocol']['metadata'] = {'enex_export': {
        'source_basis': system.source_basis.model_dump(mode='json'),
        'solar_thermal_production': {
            'type_code': 'Synthetic supplied code',
            'source_basis': system.source_basis.model_dump(mode='json'),
            'reporting_boundary': 'dedicated_solar_store_useful_output_to_building_services'}}}
    book = solar.calculate(system, [0.] * 4 + [1.] + [0.] * 8755, [0.] * 8760,
                           [1000.] * 4 + [0.] * 8755 + [600.], [10.] * 8760)
    heat = book['annual']['heating_kwh']
    assert heat > 0. and book['annual']['storage_change_kwh'] > 0.
    systems = r['cases']['actual']['systems']
    systems.update(solar_thermal=book, carrier_end_uses_kwh={
        'onsite_solar_thermal': {'heating': heat, 'dhw': 0.}})
    xml, _ = penb_enex.export(r)
    assert ET.fromstring(xml).findtext('vyrobnaEnergie/vyrobenaEnergie') == f'{heat:.1f}'

    r['protocol']['enex'] = {'export': {'version': penb_enex.PREVIOUS_HOURLY_VERSION}}
    xml, audit = penb_enex.export(r)
    assert audit['version'] == penb_enex.PREVIOUS_HOURLY_VERSION
    assert ET.fromstring(xml).find('vyrobnaEnergie') is None
    r['protocol'].pop('enex')

    book['initial_layer_temperatures_c'][0] += 1.
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('vyrobnaEnergie') is None
    assert any('ověřenou změnu zásoby' in row['reason'] for row in audit['omitted_fields'])


def test_pv_generation_export_uses_physical_annual_kwh_and_grid_export():
    r = result()
    annual = dict(pv_net_production_kwh=1556., pv_epb_kwh=616.176, pv_non_epb_kwh=0.,
                  grid_export_kwh=939.824, assessment_export_kwh=0.)
    r['cases']['actual']['systems']['photovoltaic_accounting'] = {'calculation': {'annual': annual}}
    xml, _ = penb_enex.export(r)
    production = ET.fromstring(xml).find('vyrobnaEnergie')
    assert production.find('vyrobnaEnergieTyp').get('typ') == 'Fotovoltaické panely - elektřina'
    assert production.findtext('vyrobenaEnergie') == '1556.0'
    assert production.findtext('podilVyrobeneEnergieUziteBudove') == '39.6'
    assert production.findtext('podilVyrobeneEnergieDodaneMimoBudovu') == '60.4'
    r['cases']['actual']['systems']['CHP_annual_physical'] = {'annual': dict(
        gross_or_NET_product_electricity_kwh=1200., usable_NET_electricity_kwh=1000.,
        EPB_self_use_kwh=250., non_EPB_self_use_kwh=0., physical_grid_export_kwh=750.)}
    xml, _ = penb_enex.export(r)
    rows = ET.fromstring(xml).findall('vyrobnaEnergie')
    assert len(rows) == 2
    assert rows[1].find('vyrobnaEnergieTyp').get('typ') == 'Kogenerační jednotka - elektřina'
    assert rows[1].findtext('vyrobenaEnergie') == '1000.0'
    assert rows[1].findtext('podilVyrobeneEnergieUziteBudove') == '25.0'
    assert rows[1].findtext('podilVyrobeneEnergieDodaneMimoBudovu') == '75.0'
    chp = r['cases']['actual']['systems']['CHP_annual_physical']
    chp['annual']['useful_heat_output_kwh'] = 2000.
    chp['annual_heat_by_service_kwh'] = {'heating': 1700., 'dhw': 300.}
    chp['audit'] = {'intervals': 8760, 'no_heat_dump': True, 'no_heat_store': True}
    xml, _ = penb_enex.export(r)
    heat = ET.fromstring(xml).findall('vyrobnaEnergie')[2]
    assert heat.find('vyrobnaEnergieTyp').get('typ') == 'Kogenerační jednotka - teplo'
    assert heat.findtext('vyrobenaEnergie') == '2000.0'
    assert heat.findtext('podilVyrobeneEnergieUziteBudove') == '100.0'
    assert heat.findtext('podilVyrobeneEnergieDodaneMimoBudovu') == '0.0'
    chp['annual_heat_by_service_kwh']['dhw'] = 299.
    xml, audit = penb_enex.export(r)
    assert len(ET.fromstring(xml).findall('vyrobnaEnergie')) == 2
    assert any('užitečného tepla kogenerace' in row['reason'] for row in audit['omitted_fields'])
    del r['cases']['actual']['systems']['CHP_annual_physical']
    annual['pv_non_epb_kwh'] = 10.
    annual['grid_export_kwh'] -= 10.
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('vyrobnaEnergie') is None
    assert any(row['xml_path'] == '/penb/vyrobnaEnergie' for row in audit['omitted_fields'])


@pytest.mark.parametrize('area',[0,-1,float('nan'),float('inf')])
def test_invalid_energy_reference_area_is_rejected(area):
    r=result();r['energy_reference_area_m2']=area
    with pytest.raises(ValueError):penb_enex.export(r)


def test_export_status_can_be_replayed_without_promoting_xsd_or_import_acceptance():
    status=penb_document.enex_status()
    assert status['xml_adapter_implemented'] and not status['development_blocking']
    assert penb_document.protocol_enex_snapshot({'protocol':{'enex':status}})==status
    for key in ['can_submit','official_import_test_performed','xsd_validation_performed']:
        tampered=copy.deepcopy(status);tampered['export'][key]=True
        with pytest.raises(ValueError):penb_document.protocol_enex_snapshot({'protocol':{'enex':tampered}})


def test_declared_codes_and_year_have_separate_provenance_not_free_text_inference():
    from test_epb_building import BASIS
    r=result();r['protocol']['metadata']=dict(construction_period='před rokem 1980',
        enex_export=dict(source_basis=BASIS,commissioning_year=1970,purpose_code='Nová budova',
                         building_type_code='Rodinný dům',construction_type_codes={'wall1':'Stěny'}))
    xml,_=penb_enex.export(r);root=ET.fromstring(xml)
    assert root.findtext('rokUvedeniProvozu')=='1970'
    assert root.find('ucelZprac').attrib=={'ucel':'Nová budova'}
    assert root.findtext('zona/konstrukceObalky/typKonstrukce')=='Stěny'


def test_current_export_has_all_end_uses_and_explicit_source_metadata():
    from test_epb_building import BASIS
    r=result()
    for key in ['cooling','ventilation','humidity','lighting']:
        r['indicators']['actual'][key]=dict(actual=1.25,reference=2.,energy_class='B')
    generator=dict(source_basis=BASIS,id='heater1',type_code='Plynový kotel',carrier_code='Zemní plyn',
        nominal_power_kw=15.,nominal_quantity='useful_thermal_output',efficiency_percent=95.,coverage_percent=100.)
    water={**generator,'nominal_quantity':'energy_input','nominal_power_kw':15/.95}
    r['protocol']['metadata']=dict(enex_export=dict(source_basis=BASIS,
        zones=dict(z1=dict(source_basis=BASIS,heating_sources=[generator],dhw_sources=[water],
            humidity_control_present=False,installed_lighting_input_kw=.082,envelope_n50_h_1=1.5)),
        construction_type_codes={'wall1':'Stěny vnější'},construction_in_calculation={'wall1':True}))
    xml,audit=penb_enex.export(r);root=ET.fromstring(xml)
    assert root.findtext('zona/typZdrojeTepla/jmenovityTepelnyVykon')=='15.000000'
    assert root.findtext('zona/typZdrojeTeplaTepleVody/jmenovityPrikon')=='15.789474'
    assert root.findtext('zona/upravaVlhkostiVzduchu')=='0'
    assert root.findtext('zona/osvetleniCelkovyPrikon')=='0.082'
    assert root.find('zona').attrib['hodnPruvzdObalkyBudovy']=='1.5'
    assert root.find('zona/konstrukceObalky').attrib['konstrukceVstupujeDoVypoctu']=='Ano'
    assert [row.tag for row in root.find('zona')] == [
        'konstrukceObalky','typZdrojeTepla','typZdrojeTeplaTepleVody','typVetracihoSystemu',
        'upravaVlhkostiVzduchu','osvetleniCelkovyPrikon']
    assert all(root.findtext(tag)=='1' for tag in ['chlazeni','vetrani','uprVlhkosti','osvetleni'])
    fields={row['xml_path']:row['source'] for row in audit['emitted_fields']}
    assert fields['/penb/zona[z1]/typZdrojeTepla[heater1]/@typZdroje'].endswith('heating_sources.heater1.type_code')
    assert fields['/penb/zona[z1]/typZdrojeTeplaTepleVody[heater1]/energonositelZdroje/@energonositel'].endswith('dhw_sources.heater1.carrier_code')
    r['protocol']['enex']={'export':{'version':penb_enex.PREVIOUS_PRESSURE_VERSION}}
    archived_xml,archived_audit=penb_enex.export(r)
    assert archived_audit['version']==penb_enex.PREVIOUS_PRESSURE_VERSION
    assert not any('/@typZdroje' in row['xml_path'] for row in archived_audit['emitted_fields'])
    assert ET.fromstring(archived_xml).findtext('zona/typZdrojeTepla/jmenovityTepelnyVykon')=='15.000000'
    assert not any('/typZdrojeTepla' in x['xml_path'] for x in audit['omitted_fields'])
    assert not audit['official_codebook_verified'] and not audit['complete_payload']


def test_seasonal_heat_pump_export_has_separate_source_bound_factors_for_heating_and_dhw():
    from backend.models import Document, Room
    from backend.penb_assessment_models import Generator
    from penb_examples import candidate
    from test_penb_heat_pump_seasonal import BASIS, factor, profile

    r = result()
    cfg = candidate(Document(id='enex-synthetic-heat-pump',name='Test', rooms=[
        Room(id='z1',name='Zóna',polygon=[(0,0),(5,0),(5,5),(0,5)])]))
    cfg.heating = Generator(kind='heat_pump',carrier='electricity',performance=1.,
        seasonal_heat_pump=profile(heating=factor(3.82)))
    cfg.hot_water.generator = Generator(kind='heat_pump',carrier='electricity',performance=1.,
        seasonal_heat_pump=profile(dhw=factor(3.15)))
    r['configuration'] = cfg.model_dump(mode='json')
    base = dict(source_basis=BASIS,id='tc',type_code='Tepelné čerpadlo (elektřina/elektřina)',
        carrier_code='Elektřina',nominal_power_kw=6.,coverage_percent=100.)
    facts = dict(source_basis=BASIS, heating_sources=[dict(base,nominal_quantity='useful_thermal_output',
        calculation_binding_id='heating',seasonal_heat_pump_factor=3.82)],
        dhw_sources=[dict(base,nominal_quantity='energy_input',nominal_power_kw=2.,
            calculation_binding_id='hot_water.generator',seasonal_heat_pump_factor=3.15)])
    r['protocol']['metadata'] = dict(enex_export=dict(source_basis=BASIS,zones={'z1': facts}))
    xml, audit = penb_enex.export(r)
    root = ET.fromstring(xml)
    assert root.findtext('zona/typZdrojeTepla/ucinnostVyrobyTepla')=='382.000000'
    assert root.findtext('zona/typZdrojeTeplaTepleVody/ucinnostZdrojeTepla')=='315.000000'
    assert any(row['source'].endswith('.seasonal_heat_pump.dhw × 100') for row in audit['emitted_fields'])

    facts['dhw_sources'][0]['calculation_binding_id'] = 'heating'
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('zona/typZdrojeTeplaTepleVody') is None
    assert any(row['xml_path'].endswith('/typZdrojeTeplaTepleVody') and 'aktivním zdrojem' in row['reason']
               for row in audit['omitted_fields'])


def test_n50_uses_the_pressure_model_and_refuses_conflicting_enex_value():
    from test_epb_building import BASIS
    from test_penb_duct_pressure import envelope

    r = result()
    pressure = dict(envelope=envelope(), wind_speed_multiplier=1., wind_basis=BASIS,
                    balanced_background_flows_only_confirmed=True)
    pressure['envelope']['n50_air_changes_h'] = .65
    r['configuration']['zones']['z1']['pressure_infiltration'] = pressure
    attr = 'hodnPruvzdObalkyBudovy'
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('zona').get(attr) == '0.65'
    assert any(item['source'].endswith('envelope.n50_air_changes_h') for item in audit['emitted_fields'])
    r['protocol']['metadata'] = dict(enex_export=dict(source_basis=BASIS,
        zones=dict(z1=dict(source_basis=BASIS, envelope_n50_h_1=.8))))
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('zona').get(attr) is None
    assert any(item['xml_path'].endswith(attr) and 'liší' in item['reason'] for item in audit['omitted_fields'])
    r['protocol']['enex'] = dict(export=dict(version=penb_enex.PREVIOUS_EQUIPMENT_VERSION))
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('zona').get(attr) == '0.8'
    assert audit['version'] == penb_enex.PREVIOUS_EQUIPMENT_VERSION


def test_nominal_TV_input_cannot_be_fabricated_from_heating_useful_output():
    from pydantic import ValidationError
    from test_epb_building import BASIS
    r=result()
    r['protocol']['metadata']=dict(enex_export=dict(source_basis=BASIS,zones=dict(z1=dict(source_basis=BASIS,
        dhw_sources=[dict(source_basis=BASIS,id='h',type_code='Plynový kotel',carrier_code='Zemní plyn',
            nominal_power_kw=15.,nominal_quantity='useful_thermal_output',efficiency_percent=95.,coverage_percent=100.)]))))
    with pytest.raises(ValidationError,match='příkon'):penb_enex.export(r)


def test_enex_reuses_documented_lighting_power_and_preserves_archived_export():
    from test_epb_building import BASIS

    r = result()
    metadata = r['protocol']['metadata'] = dict(equipment_metadata=dict(lighting=dict(
        z1=dict(active_choice='explicit_hourly', source_basis=BASIS, installed_input_kw=.190))))
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).findtext('zona/osvetleniCelkovyPrikon') == '0.190'
    assert {'xml_path': 'osvetleniCelkovyPrikon',
            'source': 'document_data.equipment_metadata.lighting.z1.installed_input_kw'} in audit['emitted_fields']
    assert not audit['official_codebook_verified']

    snapshot = penb_document.enex_status()
    snapshot['export']['version'] = penb_enex.PREVIOUS_PRODUCTION_VERSION
    r['protocol']['enex'] = snapshot
    assert penb_document.protocol_enex_snapshot(r) == snapshot
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('zona/osvetleniCelkovyPrikon') is None
    assert audit['version'] == penb_enex.PREVIOUS_PRODUCTION_VERSION

    del r['protocol']['enex']
    metadata['enex_export'] = dict(source_basis=BASIS, zones=dict(z1=dict(
        source_basis=BASIS, installed_lighting_input_kw=.250)))
    xml, audit = penb_enex.export(r)
    assert ET.fromstring(xml).find('zona/osvetleniCelkovyPrikon') is None
    assert any(row['xml_path'] == '/penb/zona[z1]/osvetleniCelkovyPrikon'
               and 'odporují' in row['reason'] for row in audit['omitted_fields'])


def test_archived_version1_export_is_reproduced_with_its_original_contract():
    from backend import penb_enex_legacy
    r=result();r['protocol']['enex']=dict(export=dict(version=penb_enex_legacy.VERSION))
    assert penb_enex.export(r)==penb_enex_legacy.export(r)
    assert penb_enex.export(r)[1]['version']=='enex-observed-energie2026-draft-1'


def test_archived_version2_uses_its_original_export_fields_and_contract():
    r = result()
    r['cases']['actual']['systems']['photovoltaic_accounting'] = {'calculation': {'annual': dict(
        pv_net_production_kwh=100., pv_epb_kwh=60., pv_non_epb_kwh=0., grid_export_kwh=40.)}}
    snapshot = penb_document.enex_status()
    snapshot['export']['version'] = penb_enex.PREVIOUS_VERSION
    r['protocol']['enex'] = snapshot
    assert penb_document.protocol_enex_snapshot(r) == snapshot
    xml, audit = penb_enex.export(r)
    root = ET.fromstring(xml)
    assert root.find('vyrobnaEnergie') is None
    assert root.findtext('identProgramu/nazevProgramu').endswith(penb_enex.PREVIOUS_VERSION)
    assert audit['version'] == penb_enex.PREVIOUS_VERSION
    assert 'solar_thermal_production' not in audit['metadata_schema']['properties']


def test_local_xsd_checks_structure_without_promoting_an_untrusted_schema():
    from backend.penb_enex import validate_local_xsd
    schema = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:element name="penb">
        <xs:complexType><xs:sequence>
          <xs:element name="objemBudovy" type="xs:decimal"/>
        </xs:sequence></xs:complexType>
      </xs:element>
    </xs:schema>'''
    receipt = validate_local_xsd(b'<penb><objemBudovy>120.0</objemBudovy></penb>', schema)
    assert receipt['valid'] and not receipt['official_schema_verified']
    assert receipt['errors'] == [] and len(receipt['xsd_sha256']) == 64
    failure = validate_local_xsd(b'<penb/>', schema)
    assert not failure['valid'] and failure['errors']
    assert failure['xsd_sha256'] == receipt['xsd_sha256']
    assert failure['xml_sha256'] != receipt['xml_sha256']


def test_local_enex_xsd_api_keeps_exact_bytes_and_checks_supplied_dependencies(monkeypatch):
    import asyncio
    import base64
    import hashlib
    from fastapi.testclient import TestClient
    from backend.app import app

    xml = '<?xml version="1.0" encoding="UTF-16"?><penb>Praha</penb>'.encode('utf-16')
    xsd = (b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
           b'<xs:include schemaLocation="types.xsd"/></xs:schema>')
    types = (b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
             b'<xs:element name="penb" type="xs:string"/></xs:schema>')
    encode = lambda value: base64.b64encode(value).decode('ascii')
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    path = '/api/penb/enex/validate-local-xsd'
    body = dict(xml_base64=encode(xml), xsd_base64=encode(xsd),
                dependencies_base64={'types.xsd':encode(types)})
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    audit = response.json()
    assert audit['valid'] and not audit['official_schema_verified']
    assert audit['entry_name'] == '__entry__.xsd'
    renamed = client.post(path, json=dict(body, entry_name='main.xsd')).json()
    assert renamed['valid'] and renamed['xsd_sha256'] == audit['xsd_sha256']
    assert renamed['schema_bundle_sha256'] != audit['schema_bundle_sha256']
    assert audit['xml_sha256'] == hashlib.sha256(xml).hexdigest()
    assert audit['xsd_sha256'] == hashlib.sha256(xsd).hexdigest()
    assert client.post(path, json=dict(body, dependencies_base64={})).status_code == 422
    assert client.post(path, json=dict(body, xml_base64='!!')).status_code == 422
    backref = types.replace(b'<xs:element', b'<xs:include schemaLocation="main.xsd"/><xs:element')
    named = dict(body, entry_name='main.xsd', dependencies_base64={'types.xsd': encode(backref)})
    named_response = client.post(path, json=named)
    assert named_response.status_code == 200, named_response.text
    assert named_response.json()['valid']
    assert named_response.json()['entry_name'] == 'main.xsd'
    assert client.post(path, json=dict(named, entry_name='other.xsd')).status_code == 422
    assert client.post(path, json=dict(named, entry_name='../main.xsd')).status_code == 422
    from integrations import mcp_server

    def forward(route, method, payload):
        assert '/api'+route == path and method == 'POST' and payload in (body, named)
        return client.post(path, json=payload).json()

    monkeypatch.setattr(mcp_server, 'call', forward)
    assert mcp_server.validate_penb_enex_xsd(**body) == audit
    assert mcp_server.validate_penb_enex_xsd(**named) == named_response.json()
    tool = next(tool for tool in asyncio.run(mcp_server.mcp.list_tools())
                if tool.name == 'validate_penb_enex_xsd')
    assert set(tool.inputSchema['required']) == {'xml_base64', 'xsd_base64'}


def test_pipeline_enex_validation_uses_only_manifest_bound_export(monkeypatch, tmp_path):
    import base64
    import json
    from fastapi.testclient import TestClient
    from backend import store
    from backend.app import app

    project_id, job_id = 'enex-project', 'enex-job'
    job = dict(project_id=project_id, kind='penb-pipeline', status='complete')
    monkeypatch.setattr(store, 'DATA', tmp_path)
    monkeypatch.setattr(store, 'get', lambda project: {'id': project})
    monkeypatch.setattr(store, 'get_job', lambda _: job)
    directory = tmp_path / 'penb-pipeline' / project_id / job_id
    directory.mkdir(parents=True)
    xml = '<?xml version="1.0" encoding="UTF-16"?><penb>Praha</penb>'.encode('utf-16')
    expected = hashlib.sha256(xml).hexdigest()
    xml_file = directory / 'enex-draft.xml'
    xml_file.write_bytes(xml)
    manifest_file = directory / 'manifest.json'
    manifest = json.dumps({'files': {'enex-draft.xml': expected}}).encode()
    manifest_file.write_bytes(manifest)

    xsd = (b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
           b'<xs:include schemaLocation="types.xsd"/></xs:schema>')
    types = (b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
             b'<xs:element name="penb" type="xs:string"/></xs:schema>')
    body = dict(xsd_base64=base64.b64encode(xsd).decode('ascii'),
                dependencies_base64={'types.xsd': base64.b64encode(types).decode('ascii')})
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    path = f'/api/projects/{project_id}/penb/pipeline/{job_id}/validate-enex-xsd'
    response = client.post(path, json=body)
    assert response.status_code == 200, response.text
    receipt = response.json()
    assert receipt['valid'] and not receipt['official_schema_verified']
    assert receipt['project_id'] == project_id and receipt['job_id'] == job_id
    assert receipt['xml_sha256'] == receipt['pipeline_export_sha256'] == expected
    assert receipt['dependency_sha256'] == {'types.xsd': hashlib.sha256(types).hexdigest()}
    assert xml_file.read_bytes() == xml and manifest_file.read_bytes() == manifest

    assert client.post(path, json=dict(body, dependencies_base64={})).status_code == 422
    assert client.post(path, json=dict(body, xml_base64=base64.b64encode(xml).decode('ascii'))).status_code == 422
    assert client.post(path.replace(project_id, 'other-project'), json=body).status_code == 404
    job['status'] = 'running'
    assert client.post(path, json=body).status_code == 404
    job['status'] = 'complete'
    xml_file.write_bytes(b'<penb>alternate document</penb>')
    changed = client.post(path, json=body)
    assert changed.status_code == 422 and 'otisku v manifestu' in changed.json()['detail']


def test_local_codebook_distinguishes_xsd_and_observed_code_errors(monkeypatch):
    from base64 import b64encode
    from fastapi.testclient import TestClient
    from backend.app import app
    from test_epb_building import BASIS

    xsd = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:element name="penb" type="xs:anyType"/>
    </xs:schema>'''
    xml = '<penb><ucelZprac ucel="Prodej"/><zona><typZdrojeTepla typZdroje="Kotel"/></zona></penb>'.encode()
    payload = dict(xml_base64=b64encode(xml).decode(), xsd_base64=b64encode(xsd).decode(),
        codebook=dict(source_basis=BASIS, values={'purpose': ['Prodej', 'Pronájem']}))
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    path = '/api/penb/enex/validate-local-xsd'
    response = client.post(path, json=payload)
    assert response.status_code == 200, response.text
    partial = response.json()
    assert partial['xsd_valid'] and not partial['valid']
    assert partial['local_codebook_check']['uncovered_categories'] == ['heating_source_type']
    assert partial['local_codebook_check']['coverage_status']=='partial'
    assert partial['local_codebook_check']['present_entries_by_category']==dict(purpose=1,heating_source_type=1)
    malformed=dict(payload,xml_base64=b64encode(b'<penb><zona><typZdrojeTepla/></zona></penb>').decode())
    missing=client.post(path,json=malformed).json()
    assert missing['xsd_valid'] and not missing['valid']
    assert missing['local_codebook_check']['invalid_entries']==[dict(category='heating_source_type',
        value=None,path='/penb/zona/typZdrojeTepla/@typZdroje')]
    assert missing['local_codebook_check']['unused_supplied_categories']==['purpose']
    payload['codebook']['values']['heating_source_type'] = ['Čerpadlo']
    wrong = client.post(path, json=payload).json()
    assert wrong['xsd_valid'] and not wrong['valid']
    assert wrong['local_codebook_check']['invalid_entries'] == [dict(category='heating_source_type',
        value='Kotel', path='/penb/zona/typZdrojeTepla/@typZdroje')]
    payload['codebook']['values']['heating_source_type'].append('Kotel')
    good = client.post(path, json=payload).json()
    assert good['valid'] and not good['local_codebook_check']['official_codebook_verified']
    assert good['local_codebook_check']['coverage_status']=='complete_for_xml'
    payload['codebook']['values']['heating_source_type'].reverse()
    replay = client.post(path, json=payload).json()
    assert replay['local_codebook_check']['codebook_sha256'] == good['local_codebook_check']['codebook_sha256']
    from integrations import mcp_server

    def forward(route, method, data):
        assert '/api'+route == path and method == 'POST'
        return client.post(path, json=data).json()

    monkeypatch.setattr(mcp_server, 'call', forward)
    assert mcp_server.validate_penb_enex_xsd(**payload) == replay


def test_local_xsd_rejects_external_dependencies_and_dtd():
    from backend.penb_enex import validate_local_xsd
    external = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:include schemaLocation="file:///private/tmp/other.xsd"/>
    </xs:schema>'''
    with pytest.raises(ValueError, match='externích závislostí'):
        validate_local_xsd(b'<penb/>', external)
    with pytest.raises(ValueError, match='DTD'):
        validate_local_xsd(b'<!DOCTYPE penb SYSTEM "https://example.invalid/test"><penb/>', external)


def test_local_xsd_resolves_only_explicit_nested_bundle_in_memory():
    from backend.penb_enex import validate_local_xsd
    root = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:include schemaLocation="types/penb.xsd"/>
      <xs:element name="penb" type="Penb"/>
    </xs:schema>'''
    nested = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:include schemaLocation="codes.xsd"/>
      <xs:complexType name="Penb"><xs:sequence>
        <xs:element name="ucel" type="Purpose"/>
      </xs:sequence></xs:complexType>
    </xs:schema>'''
    codes = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:simpleType name="Purpose"><xs:restriction base="xs:string">
        <xs:enumeration value="test"/>
      </xs:restriction></xs:simpleType>
    </xs:schema>'''
    files = {'types/penb.xsd': nested, 'types/codes.xsd': codes}
    receipt = validate_local_xsd(b'<penb><ucel>test</ucel></penb>', root, dependencies=files)
    assert receipt['valid'] and not receipt['official_schema_verified']
    assert receipt['dependency_sha256'].keys() == files.keys()
    assert not validate_local_xsd(b'<penb><ucel>unknown</ucel></penb>', root, dependencies=files)['valid']
    for location in (b'file:///tmp/codes.xsd', b'https://example.org/codes.xsd', b'../codes.xsd'):
        with pytest.raises(ValueError, match='externích závislostí'):
            validate_local_xsd(b'<penb/>', root, dependencies=dict(files, **{
                'types/penb.xsd': nested.replace(b'codes.xsd',location)}))
    sibling = nested.replace(b'codes.xsd', b'../codebook/codes.xsd')
    files = {'types/penb.xsd': sibling, 'codebook/codes.xsd': codes}
    assert validate_local_xsd(b'<penb><ucel>test</ucel></penb>', root, dependencies=files)['valid']
    files['types/penb.xsd'] = sibling.replace(b'../codebook/', b'../../codebook/')
    with pytest.raises(ValueError, match='externích závislostí'):
        validate_local_xsd(b'<penb/>', root, dependencies=files)


def test_local_xsd_files_keep_original_entry_name_for_back_references(tmp_path):
    from backend.penb_enex import validate_local_xsd_files

    entry = tmp_path / 'main.xsd'
    entry.write_bytes(b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:include schemaLocation="types.xsd"/><xs:element name="penb" type="Body"/>
      </xs:schema>''')
    (tmp_path / 'types.xsd').write_bytes(b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:include schemaLocation="main.xsd"/>
      <xs:simpleType name="Body"><xs:restriction base="xs:positiveInteger"/></xs:simpleType>
      </xs:schema>''')
    assert validate_local_xsd_files(b'<penb>1</penb>', entry, ['types.xsd'])['valid']
    assert not validate_local_xsd_files(b'<penb>0</penb>', entry, ['types.xsd'])['valid']


def test_local_xsd_rejects_wrong_import_namespace_even_when_unused():
    from backend.penb_enex import validate_local_xsd

    root = b'''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:import namespace="urn:codebook" schemaLocation="codes.xsd"/>
      <xs:element name="penb" type="xs:string"/>
    </xs:schema>'''
    codes = b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="urn:codebook"/>'
    assert validate_local_xsd(b'<penb/>', root, dependencies={'codes.xsd': codes})['valid']
    wrong = codes.replace(b'urn:codebook', b'urn:wrong')
    with pytest.raises(ValueError, match='jmennému prostoru'):
        validate_local_xsd(b'<penb/>', root, dependencies={'codes.xsd': wrong})
    with pytest.raises(ValueError, match='kořen XSD schématu'):
        validate_local_xsd(b'<penb/>', root, dependencies={'codes.xsd': codes, 'unused.xsd': b'<other/>'})


def test_local_enex_cli_validates_export_and_reports_distinct_failure_codes(tmp_path):
    import json
    import subprocess
    import sys
    from backend.penb_enex import export

    xml = tmp_path / 'enex-draft.xml'
    xsd = tmp_path / 'entry.xsd'
    dependency = tmp_path / 'types.xsd'
    xml.write_bytes(export(result())[0])
    original = xml.read_bytes()
    xsd.write_text('''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:include schemaLocation="types.xsd"/><xs:element name="penb" type="Body"/>
    </xs:schema>''')
    dependency.write_text('''<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">
      <xs:complexType name="Body"><xs:sequence>
        <xs:any minOccurs="1" maxOccurs="unbounded" processContents="skip"/>
      </xs:sequence></xs:complexType>
    </xs:schema>''')
    command = [sys.executable, '-m', 'backend.penb_enex', str(xml), str(xsd)]
    good = subprocess.run(command + ['--dependency', 'types.xsd'], capture_output=True, text=True)
    assert good.returncode == 0, good.stderr
    assert json.loads(good.stdout)['valid'] is True
    assert xml.read_bytes() == original
    missing = subprocess.run(command, capture_output=True, text=True)
    assert missing.returncode == 2 and json.loads(missing.stdout)['valid'] is None
    saved=tmp_path/'result.json'
    saved.write_text(json.dumps(result()))
    destination=tmp_path/'new-export'
    exported=subprocess.run([sys.executable,'scripts/export_penb_enex.py',str(saved),
        '--output-directory',str(destination),'--xsd',str(xsd),'--dependency','types.xsd'],
        capture_output=True,text=True)
    assert exported.returncode==0,exported.stderr
    audit=json.loads((destination/'enex-export-audit.json').read_text())
    assert audit['xsd_validation_performed']
    assert audit['local_xsd_check']==json.loads(good.stdout)
    assert set(audit['local_xsd_check']['dependency_sha256'])=={'types.xsd'}
    assert not audit['local_xsd_check']['official_schema_verified']
    xml.write_text('<penb/>')
    invalid = subprocess.run(command + ['--dependency', 'types.xsd'], capture_output=True, text=True)
    receipt=json.loads(invalid.stdout)
    assert invalid.returncode==1 and receipt['valid'] is False
    assert receipt['errors'][0]['path']=='/penb' and receipt['errors'][0]['type']
