"""Prepared monthly control -> project API -> M6/protocol/PDF; no fitted inputs.

The zero-gain 80 m² case is a numerical control, not statutory typical use.
DEKSOFT printed targets are read only AFTER our calculation has completed.
"""
import copy
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import penb, penb_climate, penb_exchange, store
from backend.models import Document,Room
from backend.app import app
from fastapi.testclient import TestClient
from test_penb import complete
from test_penb_reviewed_monthly import zone, reviewed_monthly_body
from test_penb_monthly_boundaries import neighbour, coupling, intermittent

BASE_OUT=ROOT/'artifacts/penb-monthly-boundaries-2026-11-12'
OUT=BASE_OUT


def save(path,data):
    p=OUT/path;p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')


def prepare(case='baseline'):
    original=ROOT/'artifacts/penb-vendor-full-chain-2026-10-22/deksoft/normalized-pump/computed.dkp'
    source=dict(title='Synthetic monthly 80 m² comparison, original physical inputs and explicit monthly profile',
        edition='DEKSOFT 8.1.4; controlled case 2026-11-12',sha256=hashlib.sha256(original.read_bytes()).hexdigest(),
        locator='80m²,216m³; wall97.2m² U.3, roof80m² U.2, exposed floor80m² U.4; no gains, no airflow, 20C; medium Cm165kJ/m²K; boiler.95/distribution.89/emission.88, pump13.6W')
    if case in ('buffer','coupled'):
        source['locator'] += '; adjoining unheated annex20m²/54m³; common wall27m² U.3; annex outside wall37.8m² U.3/floor20m² U.4/roof20m² U.2; He23.34W/K, no gains/airflow, zero actual bridges'
    if case=='coupled':
        source['title']='Synthetic monthly coupled two-zone 100 m² control, original physical inputs and explicit weekly setback'
        source['locator'] += '; variant: annex is HEATED 20C, main zone setback15C for8h every night(7/week), both Cm165kJ/m²K, actual partition8.1W/K; reference partition Urec1.8 W/m²K (heated-space deltaT<=5K), explicit comparison junction.02 W/m²K, total49.14W/K; same boiler and transfer; pump only in Z1'
    payload=json.dumps(source,ensure_ascii=False,sort_keys=True).encode()
    basis=dict(source,sha256=hashlib.sha256(payload).hexdigest())
    doc=Document(id='monthly-boundaries-80',name='Syntetická měsíční kontrola 80 m²',rooms=[Room(
        id='Z1',name='Controlled residential zone',polygon=[(0.,0.),(10.,0.),(10.,8.),(0.,8.)],
        height=2.7,elevation=1.,floor_boundary='outdoors')])
    if case in ('buffer','coupled'):
        doc.rooms.append(Room(id='Z2',name='Unheated annex',polygon=[(0.,-2.),(10.,-2.),(10.,0.),(0.,0.)],
            height=2.7,elevation=1.,floor_boundary='outdoors',thermal_role='conditioned' if case=='coupled' else 'unconditioned'))
        if case=='coupled':
            doc.name='Syntetická měsíční kontrola dvou propojených zón 100 m²'
            doc.rooms[-1].name='Coupled heated annex20C'
    template=complete(__import__('backend.models',fromlist=['demo_document']).demo_document('template'),dhw=dict(installed=False))
    rows=list(penb.input_map(template).values())
    for row in rows:
        value=row['value'];key=row['key']
        if key=='reference_area':value['value_m2']=100. if case=='coupled' else 80.
        elif key=='zones':
            value['assignments']=[dict(zone_id='Z1',profile_id='CONTROL_20C_NOT_NORMATIVE',residential=True,conditioned=True)]
            if case=='buffer':value['assignments'].append(dict(zone_id='Z2',profile_id='UNHEATED_NO_GAINS',residential=False,conditioned=False))
            if case=='coupled':value['assignments'].append(dict(zone_id='Z2',profile_id='CONTROL_20C_NOT_NORMATIVE',residential=True,conditioned=True))
        elif key=='profiles':value.update(assignments=['Z1','Z2'] if case=='coupled' else ['Z1'],profile_ids=['CONTROL_20C_NOT_NORMATIVE'])
        elif key=='geometry':value.update(north_deg=0.,opening_inventory_method='Explicit zero-opening synthetic common control.')
        elif key=='openings':row.update(status='not_applicable',value=dict(reason='This controlled box has no windows or doors.'))
        elif key=='opaque':
            for item in value['constructions']:item.update(zone_ids=['Z1','Z2'] if case=='coupled' else ['Z1'],u_w_m2k={'wall':.3,'roof':.2,'floor':.4}[item['id']])
        elif key=='climate':value.update(sha256=penb_climate.EXPECTED_SHA256,dataset_id='MPO hourly derived monthly means')
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=rows))
    audit=penb_exchange.geometry_exchange(doc)['audit']
    raw=zone().model_dump(mode='json')
    raw.update(name='Controlled residential zone',floor_area_m2=80.,capacity_j_m2k=165000.,ground=None,
        climate_basis=dict(basis,title='MPO source climate aggregated over calendar months',sha256=penb_climate.EXPECTED_SHA256))
    raw['surfaces']=[dict(raw['surfaces'][0],id=face['source_surface'],area_m2=face['opaque_area_m2'],
        u_w_m2k={'wall':.3,'roof':.2,'floor':.4,'internal':.3}[face['construction']]) for face in audit['surfaces'] if 'Z1' in face['space_ids'] and (case!='coupled' or face['boundary']!='Surface')]
    for month,temp in zip(raw['climate'],penb_climate.monthly_mean_temperatures()):month['temperature_c']=temp
    auxiliary=[13.6*month['hours']/1000 for month in raw['climate']]
    supply=dict(source_basis=basis,carrier='gas',efficiency=.95,input_boundary='delivered_energy_net_calorific_value_for_fuels',auxiliary_electricity_kwh=auxiliary)
    raw['services']=dict(scope='fixed_efficiency_independent_sources_no_cooling_humidity_or_generation',
        gain_boundary='declared_internal_gains_exclude_this_lighting_and_no_recovered_system_losses',heating=supply,dhw=None,lighting=None)
    building=dict(method='reviewed-monthly-continuous-heating-fixed-interzone-v1',applicability_basis=basis,
        temperature_boundary='both_zones_continuously_maintained_at_their_declared_setpoints',zones={'Z1':raw},partitions=[],
        independent_heating_transfer={'Z1':dict(source_basis=basis,emission_efficiency=.88,distribution_efficiency=.89,
            loss_boundary='distribution_and_emission_losses_unrecovered')})
    if case=='buffer':
        interface_ids=[f['source_surface'] for f in audit['surfaces'] if f['boundary']=='Surface' and set(f['space_ids'])=={'Z1','Z2'}]
        assert len(interface_ids)==1,audit
        for surface in raw['surfaces']:
            if surface['id'] in interface_ids:surface.update(sky_loss_w=0.,solar_aperture_m2=0.)
        building['external_unconditioned']={'annex':dict(neighbour(basis,{'Z1':interface_ids},he=23.34),geometry_zone_id='Z2')}
    if case=='coupled':
        second=copy.deepcopy(raw);second['floor_area_m2']=20.;second['name']='Coupled heated annex20C'
        second['surfaces']=[dict(raw['surfaces'][0],id=f['source_surface'],area_m2=f['opaque_area_m2'],u_w_m2k={'wall':.3,'roof':.2,'floor':.4}[f['construction']]) for f in audit['surfaces'] if f['space_ids']==['Z2'] and f['boundary']!='Surface']
        second['services']['heating']['auxiliary_electricity_kwh']=[0.]*12
        building['zones']['Z2']=second
        building['independent_heating_transfer']['Z2']=copy.deepcopy(building['independent_heating_transfer']['Z1'])
        building['partitions']=[dict(zone_a='Z1',zone_b='Z2',conductance_w_k=8.1,source_basis=basis)]
        intermittent(raw);coupling(building)
    reference=copy.deepcopy(building)
    for transfer in reference['independent_heating_transfer'].values():transfer['distribution_efficiency']=.9
    reference['zones']['Z1']['outdoor_bridges_w_k']=.7*.02*(230.2 if case in ('buffer','coupled') else 257.2)
    reference['zones']['Z1']['services']['heating']['efficiency']=.92
    if case=='coupled':
        reference['zones']['Z2']['outdoor_bridges_w_k']=.7*.02*77.8
        reference['zones']['Z2']['services']['heating']['efficiency']=.92
        from backend.penb_reference_values import Selection,select
        selection=select(Selection(element='wall',adjacent='heated_space',design_temperature_difference_k=0.,source_basis=dict(basis,edition='ČSN 73 0540-2:2025; table1b')))
        reference['partitions'][0]['conductance_w_k']=(selection['recommended_u_w_m2k']+.02)*27.
    comparison=dict(method='monthly-declared-czech-reference-comparison-v1',actual=building,
        classification=dict(source_basis=basis,building=copy.deepcopy(reference)),
        requirement=dict(source_basis=basis,building=reference),requirement_regime='nzeb_2022',
        zones={'Z1':dict(source_basis=basis,residential=True,energy_reference_area_m2=80.)})
    if case=='coupled':comparison['zones']['Z2']=dict(source_basis=basis,residential=True,energy_reference_area_m2=20.)
    extras=dict(exterior_reference=dict(source_basis=dict(basis,edition='ČSN 73 0540-2:2025; documented control inputs'),design_outdoor_c=-15.,zone_design_temperatures_c={'Z1':20.}),
        mean_envelope=dict(source_basis=basis,exterior_areas_m2={s['id']:s['area_m2'] for s in raw['surfaces']},
            ground_areas_m2={},ground_design_conductance_by_case_w_k=dict(actual={},classification={},requirement={}),
            ground_boundary='source_design_conductance_with_reference_floor_minimum_included',
            actual_bridge_boundary='monthly_outdoor_bridge_sum_covers_all_design_envelope_bridges_once'))
    if case=='coupled':
        extras['exterior_reference']['zone_design_temperatures_c']['Z2']=20.
        extras['mean_envelope']['exterior_areas_m2']={s['id']:s['area_m2'] for z in building['zones'].values() for s in z['surfaces']}
    return doc,audit,basis,payload,comparison,extras


def run(case='baseline'):
    global OUT
    OUT=BASE_OUT/(case if case!='baseline' else '')
    doc,audit,basis,payload,comparison,extras=prepare(case)
    with TemporaryDirectory(prefix='penb-monthly-control-') as temp:
        evidence=Path(temp)/'evidence'/doc.id/'profile-input'/'design.txt'
        evidence.parent.mkdir(parents=True);evidence.write_bytes(payload)
        doc.evidence.append(dict(id='profile-input',filename='design.txt',kind='document',sha256=basis['sha256'],pages=1))
        # reviewed_monthly_body registers the source only; the extra prepared
        # operands must be included in that same source fact, not added later.
        from backend.penb_monthly_project import Inputs
        from backend import source_data
        prepared=dict(geometry_sha256=audit['xml_sha256'],comparison=comparison,**extras)
        inputs=Inputs.model_validate(prepared).model_dump(mode='json')
        path='/penb/monthly_source_cases/control'
        doc=doc.model_copy(update={'penb':dict(doc.penb,monthly_source_cases={'control':inputs})})
        with patch.object(store,'DATA',Path(temp)):
            doc=source_data.record(doc,source_data.Record(revision=doc.revision,facts=[dict(
                id='control',subject='Independent synthetic monthly inputs',property='whole_monthly_case',status='documented',
                value=inputs,unit='JSON',scope='whole_building',disposition='use',
                source_refs=[dict(asset_id='profile-input',page=1,locator='Complete physical control',method='text')],targets=[path],
                note='Numerical comparison only; this zero-gain profile is not statutory typical use.')],
                pages=[dict(asset_id='profile-input',page=1,status='extracted',method='text',note='Reviewed complete control inputs.',fact_ids=['control'])]))
        request=dict(inputs,revision=doc.revision,source_ref=dict(fact_id='control',target_path=path,asset_sha256=basis['sha256'],locator='Complete physical control'))
        save('e2e/project.json',doc.model_dump(mode='json'));save('e2e/request.json',request)
        save('e2e/source.json',json.loads(payload))
        with patch.object(store,'DATA',Path(temp)),patch.object(store,'get',lambda ident:doc),TestClient(app,base_url='http://127.0.0.1:8765') as client:
            url='/api/projects/'+doc.id+'/penb/monthly-comparison'
            response=client.post(url,json=request)
            if response.status_code!=200:raise RuntimeError(response.text)
            result=response.json();save('e2e/result.json',result)
            replay=client.post(url+'/verify',json=dict(request=request,protocol_sha256=result['protocol_sha256']))
            if replay.status_code!=200:raise RuntimeError(replay.text)
            save('e2e/replay.json',replay.json())
            pdf=client.post(url+'/pdf',json=request)
            if pdf.status_code!=200:raise RuntimeError(pdf.text)
            (OUT/'e2e/working-penb.pdf').write_bytes(pdf.content)
    checks=[]
    targets=json.loads((BASE_OUT/(f'vendor-{case}-targets.json' if case!='baseline' else 'vendor-targets.json')).read_text())
    for role,target in targets['roles'].items():
        book=result['actual'] if role=='actual' else result['references'][role]['building']
        series=dict(need=[m['heating_need_kwh'] for m in book['monthly']],
            gas=[m['carrier_kwh_by_service']['heating']['gas'] for m in book['delivered_energy']['monthly']],
            auxiliary=[m['auxiliary_kwh_by_service']['heating'] for m in book['delivered_energy']['monthly']])
        for name,printed in target.items():
            if name not in series:continue
            for month,(calculated,expected) in enumerate(zip(series[name]+[sum(series[name])],printed),1):
                checks.append(dict(role=role,metric=name,month=month if month<13 else 'annual',calculated=calculated,
                    printed=expected,tolerance_kwh=.500001,passed=abs(calculated-expected)<=.500001))
    for role,target in targets.get('overview',{}).items():
        book=result['actual'] if role=='actual' else result['references'][role]['building']
        delivered=book['delivered_energy']
        actual=dict(heating_need_kwh=book['annual_heating_need_kwh'],
            gas_kwh=sum(series['carrier_kwh_by_service']['heating']['gas'] for series in delivered['monthly']),
            auxiliary_kwh=sum(series['auxiliary_kwh_by_service']['heating'] for series in delivered['monthly']),
            delivered_kwh=delivered['annual_delivered_kwh'],
            primary_kwh=delivered['annual_nonrenewable_primary_kwh'] if role=='actual' else
                result['references'][role]['primary']['nonrenewable_primary_reference_kwh'])
        for metric,printed in target.items():
            calculated=actual[metric]
            checks.append(dict(role=role,metric='overview.'+metric,calculated=calculated,printed=printed,
                tolerance_kwh=.5,passed=abs(calculated-printed)<=.5))
    if case=='buffer':
        for role in ('actual','classification','requirement'):
            target=targets['intermediates']['actual' if role=='actual' else 'reference']
            book=result['actual'] if role=='actual' else result['references'][role]['building']
            for index,row in enumerate(book['zones']['Z1']['monthly']):
                state=next(s for s in book['monthly_boundary_audit']['states'] if s['month']==index+1)
                operands=dict(unheated_temperature_c=state['neighbours']['annex']['temperature_without_gains_c'],
                    time_constant_h=row['time_constant_h'],
                    outdoor_and_buffer_conductance_w_k=80.*165000./(3600.*row['time_constant_h']))
                for metric,actual_value in operands.items():
                    expected=target[metric][index] if isinstance(target[metric],list) else target[metric]
                    tolerance=.005001 if metric=='unheated_temperature_c' else .050001
                    checks.append(dict(role=role,metric=metric,month=index+1,calculated=actual_value,
                        printed=expected,tolerance=tolerance,passed=abs(actual_value-expected)<=tolerance))
    report=dict(checks=checks,passed=all(c['passed'] for c in checks),case='80m² '+case+' control',
        protocol_reproduced=replay.json()['protocol_reproduced'],vendor_calculation_id=targets['calculation_id'],
        boundary_extensions_exercised_by_this_vendor_case=case!='baseline',statutory_typical_use=False,
        independent_full_monthly_example_acceptance=False,whole_PENB_accepted=False)
    save('vendor-comparison.json',report)
    print(json.dumps(dict(passed=report['passed'],checks=len(checks),own_heat=result['actual']['annual_heating_need_kwh'],
        own_delivered=result['actual']['delivered_energy']['annual_delivered_kwh'],indicators=result['indicators']),ensure_ascii=False,indent=2))
    if not report['passed']:raise SystemExit(1)

if __name__=='__main__':run(sys.argv[1] if len(sys.argv)>1 else 'baseline')
