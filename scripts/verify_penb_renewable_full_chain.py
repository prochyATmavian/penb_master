"""Independently calculate the preserved native renewable box and its references.

Preparation reads native INPUT-form readbacks and authored geometry only.
Native result arrays are restricted to the later comparison stage.
"""
import argparse
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'artifacts/penb-renewable-full-chain-2026-11-12'
BASE=ROOT/'artifacts/penb-pipeline-2026-10-28/e2e009/replay.zip'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(path,value):
    b=json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False,
        default=lambda item:item.model_dump(mode='json')).encode()
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(gzip.compress(b,mtime=0)if path.suffix=='.gz'else b)


def lighting(basis):
    from backend import penb_profiles,penb_climate,penb_lighting as light
    profile=penb_profiles.expand('Obyt2');weather=penb_climate.hourly()
    point=dict(source_basis=basis,source_point_id='Z1-declared-uniform-light-control',
        point_role='artificial_light_control_reference_point_on_workplane',coordinate_frame='project_model_xy_m',
        x_m=5.,y_m=4.,height_m=.8)
    rows=[]
    for h,w in zip(profile['hours'],weather):
        required=float((h['illuminance_lx']or 0)*(h['lighting_usage']or 0))
        interior=w['illuminance_lx']*.01
        day=required>0 and 0<interior<required
        night=required>0 and interior<=0
        rows.append(dict(month=int(w['month']),day=int(w['day']),hour_ending=int(w['hour_end']),
            daylight_supply_factor=.6 if w['illuminance_lx']>0 else 0.,daylight_control_factor=.8,
            daylight_time_fraction=float(day),night_time_fraction=float(night),required_illuminance_lx=required))
    factors=dict(method='EN15193-1+A1:2021-supplied-hourly-FDS-FDC',purpose='actual',
        input_definition='daylight_portion_supply_factor_FDS_before_FDC_and_tD',source_basis=basis,
        external_daylight_method='EN15193-1+A1:2021-source-prepared-hourly-FDS-FDC',
        external_method_source_basis=basis,control_point=point,control_source_basis=basis,
        time_basis='EN15193-Eq10-operating-times-before-FD-FO-FC',operating_time_source_basis=basis,
        source_zone_id='Z1',evaluated_area_m2=80.,working_plane_height_m=.8,
        spatial_basis='single_uniform_control_zone',shading_source_basis=basis,
        climate_sha256=penb_climate.EXPECTED_SHA256,profile_sha256=profile['source']['profile_sha256'],
        calendar_sha256=profile['source']['calendar_sha256'],clock='MPO-2001-hour-ending-UTC+1-no-DST',hours=rows)
    reference=deepcopy(factors);reference['purpose']='reference'
    # Inherited unlisted hourly daylight/control operands under Annex1(2);
    # the native input explicitly declares FDS=.6, FDC=.8 and DF=1 percent.
    p=dict(source_basis=basis,specific_power_w_m2_lx=.023321637426900584,light_source_factor=1.7,
        maintenance_factor=1.,constant_illuminance_factor=1.,occupancy_control_factor=1.,
        occupancy_dependency='standard_piecewise',daylight_method='declared_factors',
        controls_standby_power_w=0.,emergency_charging_power_w=0.)
    return light.ProjectLighting(parameters=p,daylight_basis=basis,daylight_factors=factors,
        reference_daylight_factors=reference,absence_method='profile_occupancy')


def prepare():
    from backend.penb_assessment_models import Assessment
    from backend.models import Document
    from backend import penb_project_adapter,penb_pipeline_sources
    with ZipFile(BASE)as z:files={n:z.read(n)for n in z.namelist()}
    cfg=Assessment.model_validate_json(files['configuration.json'])
    doc=Document.model_validate_json(files['project.json'])
    basis=dict(title='Read back synthetic DEKSOFT renewable test controls',edition='2026-11-12',
        sha256=sha(OUT/'native-zone.json'),locator='native input form readbacks; declared synthetic inputs, no real building claim')
    cfg.shared_constant_gas_evidence=None
    from backend.penb_air_properties import SiteAirProperties
    cfg.air_properties=SiteAirProperties(method='ISO52016-1:2017-table20-altitude',altitude_m=300.,source_basis=basis)
    cfg.document_data.source_basis=basis
    cfg.document_data.house_number='REN-TEST'
    cfg.document_data.building_description='SYNTETICKÁ uzavřená zóna 10×8×2,7m; všechny plochy k exteriéru, podlaha nad venkovním prostorem, přirozené větrání 64,8m3/h, nulová infiltrace, nadmořská výška 300m. Pouze srovnávací model, žádná skutečná budova.'
    cfg.document_data.implementation_information_sources=[basis]
    # The inherited exclusion study described another synthetic basement.
    # It cannot serve as an assessment of alternatives for these installed
    # PV/CHP cases; keep H explicitly unavailable rather than invent a study.
    cfg.alternative_assessments=[]
    for source in cfg.shared_heating_dhw_supply.sources:
        source.heating_available_kw=60.;source.dhw_available_kw=60.
    cfg.document_data.equipment_metadata.generators[0].nominal_output_kw=60.
    # A single shared generator owns its .95 efficiency; the terminal legacy
    # records are neutral to avoid applying the same efficiency twice.
    cfg.heating.performance=1.;cfg.hot_water.generator.performance=1.
    for room in doc.rooms:room.floor_boundary='outdoors'
    doc.reconstruction={}
    doc.plan_repair=None
    cfg.ground_basements={};cfg.ground_slabs={};cfg.ground_assemblies={}
    cfg.ground_hourly_interfaces={}
    use=cfg.zones['Z1'];use.mechanical_ventilation=False;use.passive_balanced_heat_recovery=None
    # Native form zoneInfo[66] is explicitly zero (not the older n50=1
    # fixture); do not infer leakage when the authored control says zero.
    use.infiltration_air_changes=0.
    cfg.reference_ventilation_convention=None
    use.heat_recovery_efficiency=0.;use.lighting_hourly=lighting(basis)
    cfg.document_data.equipment_metadata.ventilation={}
    cfg.include_gain_attribution=True
    # No PV/CHP/storage is installed yet in this thermal input readback pilot.
    # The four source configurations are composed only after equal thermal
    # and reference inputs have been established.
    with penb_pipeline_sources.restore(json.loads(files['source-index.json']),files):
        compiled=penb_project_adapter.compile_project(doc,cfg)
    save(OUT/'common-configuration.json',cfg.model_dump(mode='json'))
    save(OUT/'common-project.json',doc.model_dump(mode='json'))
    save(OUT/'common-compiled.json.gz',compiled)
    audit=dict(source=sha(BASE),source_document_unchanged=False,
        source_input_changes=['all exterior floor, no terrain or basement','natural ventilation without AHU','declared native hourly lighting controls','shared boiler nominal 60 kW'],
        upstream_kernels_unchanged=True,vendor_result_arrays_read=False,
        thermal_input_sha256=sha(OUT/'common-compiled.json.gz'),configuration_sha256=sha(OUT/'common-configuration.json'),
        readback_sha256={p.name:sha(p)for p in OUT.glob('native-*.json')})
    save(OUT/'input-audit.json',audit)
    print(json.dumps(audit,ensure_ascii=False),flush=True)


def pilot():
    from backend.penb_assessment_models import Assessment
    from backend import epb_building,penb_assessment_calc as calc,penb_reference_calculation as refs
    cfg=Assessment.model_validate_json((OUT/'common-configuration.json').read_bytes())
    compiled=json.loads(gzip.decompress((OUT/'common-compiled.json.gz').read_bytes()))
    compiled['actual']=epb_building.Building.model_validate(compiled['actual'])
    plan=calc.reference_plan(compiled,cfg)
    references=refs.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'],
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    rows={}
    for role in ['actual','classification','requirement']:
        print(json.dumps(dict(stage='thermal_pilot',role=role)),flush=True)
        case=compiled['actual']if role=='actual'else references[role]['case']
        result=calc.coupled_systems(case,compiled['services'],cfg,is_reference=role!='actual',
            reference_purpose=role if role!='actual'else None)
        save(OUT/'pilot'/(role+'.json.gz'),result)
        rows[role]=dict(heating_need_kwh=result['thermal']['annual_heating_need_kwh'],
            delivered_kwh=result['systems']['annual_delivered_kwh'],primary_kwh=result['systems']['annual_nonrenewable_primary_kwh'])
        save(OUT/'pilot'/(role+'-input.json.gz'),case.model_dump(mode='json'))
    save(OUT/'pilot-summary.json',rows);print(json.dumps(rows,indent=2),flush=True)


def run():
    import csv
    from backend.penb_assessment_models import Assessment
    from backend.models import Document
    from backend import penb_project_adapter,penb_pipeline_sources,penb_pipeline_calculation as pipeline
    from backend.penb_renewable_project import ProjectHub
    from scripts.validate_penb_active_chp import active_design
    from scripts.validate_penb_renewable_live import battery
    with ZipFile(BASE)as z:files={n:z.read(n)for n in z.namelist()}
    base=Assessment.model_validate_json((OUT/'common-configuration.json').read_bytes())
    doc=Document.model_validate_json((OUT/'common-project.json').read_bytes())
    pv_path=ROOT/'artifacts/penb-pv-accounting-2026-10-27/deksoft001/PV_hourly.csv'
    pv=[float(r[1].replace(',','.'))/1000 for r in list(csv.reader(pv_path.read_text().splitlines(),delimiter=';'))[3:8763]]
    basis=dict(title='Common synthetic renewable system input readbacks',edition='2026-11-12',
        sha256=sha(OUT/'native-zone.json'),locator='Preserved native input forms and PV CSV; no native need or result used')
    summary={}
    with penb_pipeline_sources.restore(json.loads(files['source-index.json']),files):
      for case in ['PV_TV','PV_BAT_TV','PV_CHP_TV','PV_CHP_BAT_TV']:
        print(json.dumps(dict(stage='full_pipeline',case=case)),flush=True)
        cfg=base.model_copy(deep=True)
        producers=[dict(id='PV',kind='pv',source_basis=basis,electricity_kwh=pv,
            electricity_boundary='AC_NET_after_internal_auxiliaries',inverter_efficiency=1.,
            available_heat_kwh=[0.]*8760,direct_heat_sinks=['TV'],direct_electric_heat=True,
            direct_heat_tap='AC_after_inverter',electricity_to_heat_efficiency=.99,
            direct_heat_power_kw=1e6,heat_position='before_electricity',
            battery=battery()if'BAT'in case else None,
            electricity_resource_factor=0.,heat_resource_factor=0.)]
        if 'CHP'in case:
            # These native controls declare seasonal .60/.30 efficiencies,
            # not an EN50465 product with a 5 W minimum-running constraint.
            # Build the seasonal heat-led port from OUR current thermal and
            # water calculation, never the native workbook. The generator is
            # outside the zones and has zero auxiliaries, so no gain feedback
            # changes these source requirements.
            pilot=json.loads(gzip.decompress((OUT/'PV_TV/calculated.json.gz').read_bytes()))
            current=pilot['cases']['actual']['systems']['renewable_source_ports']
            heating=current['heating_required_by_zone_kwh']['Z1']
            water=current['dhw_required_by_zone_kwh']['Z1']
            generated=[a+b-min(p*.99,b)for a,b,p in zip(heating,water,pv)]
            fuel=[q/.6 for q in generated]
            producers.append(dict(id='CHP',kind='chp',source_basis=basis,electricity_kwh=[0.]*8760,
                electricity_boundary='AC_NET_after_internal_auxiliaries',inverter_efficiency=1.,
                available_heat_kwh=[0.]*8760,direct_heat_sinks=['H','TV'],heat_position='before_electricity',
                battery=battery(True)if'BAT'in case else None,nominal_heat_output_kw=60.,nominal_electric_output_kw=30.,
                fuel_carrier='gas',fuel_input_lhv_kwh=[0.]*8760,thermal_resource_fraction=2/3,
                electricity_resource_factor=10/9,heat_resource_factor=10/9,zero_output_heat_weights={'heating':1.}))
            producers[-1].update(electricity_kwh=[q*.3 for q in fuel],available_heat_kwh=generated,fuel_input_lhv_kwh=fuel)
        cfg.renewable_hub=ProjectHub(source_basis=basis,producers=producers,
            electricity_priority=['CHP','PV']if'CHP'in case else['PV'],
            heat_priority=['PV','CHP']if'CHP'in case else['PV'],
            heat_bindings=[dict(id=i,service=u,zone_ids=['Z1'],source_basis=basis)for i,u in [('H','heating'),('TV','dhw')]],
            native_CHP_producer_id=None,
            electricity_dispatch_boundary='PENB_assessed_services_only',
            grid_export_benefit_limit='declared_double_gross_step_demand',
            grid_export_benefit=True,grid_connection_basis=basis)
        compiled=penb_project_adapter.compile_project(doc,cfg)
        active=None
        result=pipeline.calculate(compiled,cfg,source_document=doc,active_systems=active)
        save(OUT/case/'configuration.json.gz',cfg.model_dump(mode='json'))
        save(OUT/case/'compiled.json.gz',compiled)
        save(OUT/case/'calculated.json.gz',result)
        if active is not None:save(OUT/case/'active.json',active.model_dump(mode='json'))
        summary[case]={k:dict(heating_need_kwh=v['thermal']['annual_heating_need_kwh'],
            delivered_kwh=v['systems']['annual_delivered_kwh'],primary_kwh=v['systems']['annual_nonrenewable_primary_kwh'])
            for k,v in result['cases'].items()}
        save(OUT/'run-summary.json',summary)
        print(json.dumps(summary[case]),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['prepare','pilot','run']);a=p.parse_args()
    globals()[a.stage]()
