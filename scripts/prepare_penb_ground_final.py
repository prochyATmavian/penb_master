"""Source-only heated-basement fixture, preserving the completed D0 services.

This is an authored fictional source, never a surveyed house or a manufactured
approval. Existing public geometry/terrain compilation creates the split;
every face, dimension and contact is then checked before an annual run.
"""
import copy,hashlib,json,math,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
def canonical(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def digest(x):return hashlib.sha256(canonical(x)).hexdigest()
def dump(p,x):p.write_text(json.dumps(x,indent=2,ensure_ascii=False,allow_nan=False)+'\n')

def prepare(output):
    from backend import thermal_zoning,building_completion,penb_climate,geometry,penb_exchange
    from backend.models import Document
    from backend.penb_assessment_models import Assessment
    source=ROOT/'artifacts/penb-closure-2026-10-26/document/SC1D0-fixture006'
    output=Path(output);output.mkdir(parents=True,exist_ok=False)
    d=json.loads((source/'document.json').read_text());c=json.loads((source/'configuration.json').read_text())
    caseid='BGFINAL';d['id']=caseid+'-SOURCE';d['name']='SYNTETICKÝ TEST BGFINAL – vytápěný suterén';d['rooms'][0]['floor_boundary']='ground'
    # Reuse the existing terrain classifier on an explicitly authored flat
    # grade; no photograph inference, map registration or source measurement.
    recipe={'parameters':{'wall_thickness_m':.35,'terrain':{'enabled':True,'front_facade':'facade-front','front_z':1.5,'back_z':1.5,'clearance_opening_ids':[]}},'source':'authored synthetic source specification'}
    d['reconstruction']={'completion_recipe':recipe};d['building']={'parts':[],'apertures':[]}
    doc=Document.model_validate(d)
    doc.plan_repair=dict(solver_geometry_version=2,source_signature=thermal_zoning.source_signature(doc),
        zone_signature=thermal_zoning.stamp([]),recipe_signature=building_completion.stamp(recipe),stair_openings=[],
        assumptions=['Entirely authored fictional rectangular one-zone ground-contact specification; no scan correction or authentic survey asserted.'])
    climate=penb_climate.hourly(); hours=climate['hours'] if isinstance(climate,dict) else climate
    # Climate row spelling is verified, not guessed or substituted with EPW.
    ts=[float(h['temperature_c']) for h in hours]
    monthly=[math.fsum(t for t,h in zip(ts,hours) if h['month']==m)/sum(h['month']==m for h in hours) for m in range(1,13)]
    mean=math.fsum(ts)/len(ts)
    facts=dict(case_id=caseid,synthetic=True,real_property_claimed=False,
        geometry=dict(useful_internal_floor_polygon_m=d['rooms'][0]['polygon'],useful_internal_floor_holes_m=[],useful_internal_area_m2=80.,external_energy_reference_area_m2=80.,external_conditioned_volume_m3=216.,floor_elevation_m=0.,grade_elevation_m=1.5,exposed_perimeter_m=36.,floor_ground_m2=80.,buried_wall_m2=54.,outdoor_wall_m2=43.2,outdoor_roof_m2=80.),
        ground=dict(wall_thickness_m=.35,ground_conductivity_w_mk=1.5,ground_volumetric_capacity_j_m3k=1800000.,groundwater_factor=1.,perimeter_psi_w_mk=0.,ordinary_building_bridge_delta_u=.02,
            floor_U=.4,wall_U=.3,floor_physical_R=1/.4-.17,wall_physical_R=1/.3-.13,construction_U_exterior_film=0.,
            static_equivalent_thickness_Rse=.04,static_Rsi_floor=.17,static_Rsi_wall=.13,
            hourly_Rsi_floor=1/(.7+5.13),hourly_Rsi_wall=1/(2.5+5.13),
            monthly_internal_c=[20.]*12,annual_internal_c=20.,monthly_external_c=monthly,annual_external_c=mean,
            indoor_monthly_is_explicit_prescribed_ground_boundary_not_an_inverse_fit=True),
        recommendation_test_specification=json.loads((source/'synthetic-facts.json').read_text())['recommendation_test_specification'],
        completed_services_unchanged=True,source_archetype_configuration_sha256=hashlib.sha256((source/'configuration.json').read_bytes()).hexdigest())
    basis=dict(title='Explicit fictional BGFINAL ground/building source specification',edition='2026-10-26',sha256=digest(facts),locator='source-specification.txt; authored control, no actual property or legal issuance')
    g=dict(method='ISO-13370:2017-basement',source_basis=basis,area_m2=80.,exposed_perimeter_m=36.,wall_thickness_m=.35,
        floor_resistance_m2k_w=1/.4-.17,wall_resistance_m2k_w=1/.3-.13,
        ground_conductivity_w_mk=1.5,ground_volumetric_capacity_j_m3k=1800000.,interior_surface_resistance_m2k_w=.17,exterior_surface_resistance_m2k_w=.04,
        thickness_internal_resistance_m2k_w=.17,wall_interior_surface_resistance_m2k_w=.13,wall_exterior_surface_resistance_m2k_w=.04,
        floor_u_exterior_surface_resistance_m2k_w=0.,wall_u_exterior_surface_resistance_m2k_w=0.,
        hourly_interior_surface_resistance_m2k_w=1/5.83,hourly_wall_interior_surface_resistance_m2k_w=1/7.63,
        basement_depth_m=1.5,operation='heated',perimeter_bridge_w_mk=0.,internal_mean_c=20.,internal_amplitude_k=0.,external_mean_c=mean,
        external_amplitude_k=(max(monthly)-min(monthly))/2,internal_lead_months=0.,external_lag_months=1.,minimum_temperature_month=1,
        monthly_internal_temperatures_c=[20.]*12,monthly_external_temperatures_c=monthly,monthly_temperature_basis=basis)
    c['ground_basements']={'Z1':g};c['ground_hourly_interfaces']={'Z1':dict(method='ISO13370-C4-F2-physical-component-alternative-1',source_basis=basis)}
    c['source_notes']=[];c['address']='SYNTETICKÁ OBEC – BGFINAL, neexistující nemovitost';c['purpose']='BGFINAL ground-to-unsigned-PENB control'
    c['document_data']['house_number']=caseid;c['document_data']['building_description']='SYNTETICKÁ uzavřená zóna 10×8×2,7m; podlaha v0m, rovný terén1,5m, plně vytápěný suterén. Žádná skutečná budova ani zaměření.'
    c['document_data']['source_basis']=basis
    cfg=Assessment.model_validate(c)
    check=geometry.validate(doc)
    if not check['valid']:raise ValueError(check['errors'])
    exchange=penb_exchange.geometry_exchange(doc)
    if not exchange['xml']:raise ValueError(exchange['audit'])
    groups={}
    for s in exchange['audit']['surfaces']:
        key=s['boundary']+'/'+s['construction'];groups[key]=groups.get(key,0)+s['opaque_area_m2']
    expected={'Ground/floor':80.,'Ground/wall':54.,'Outdoors/wall':43.2,'Outdoors/roof':80.}
    if set(groups)!=set(expected) or any(abs(groups[k]-v)>1e-7 for k,v in expected.items()):raise ValueError(groups)
    dump(output/'document.json',doc.model_dump(mode='json'));dump(output/'configuration.json',cfg.model_dump(mode='json'));dump(output/'synthetic-facts.json',facts)
    templates=json.loads((source/'record-templates.json').read_text())
    for row in templates:
        row['source_note']=row['source_note'].replace('SC1D0',caseid)
        if row['key']=='identity':row['value']['address']=cfg.address;row['value']['building_identifier']=caseid
        if row['key']=='boundaries':row['value'].update(method='Explicit authored flat grade + physical basement',contacts=['outdoors','ground'],assumptions='Af80+Aw54; grade1.5m, one physical basement, C4/F2 physical-layer alternative; no buried openings or duplicate perimeter.')
    dump(output/'record-templates.json',templates)
    dump(output/'source-fact-templates.json',json.loads((source/'source-fact-templates.json').read_text()))
    (output/'source-specification.txt').write_text('EXPLICITLY SYNTHETIC BGFINAL – no actual property, survey or signature.\n'+json.dumps(dict(facts=facts,configuration=cfg.model_dump(mode='json'),document=doc.model_dump(mode='json')),ensure_ascii=False,indent=2)+'\n')
    dump(output/'geometry-audit.json',dict(groups_m2=groups,expected_m2=expected,closed=exchange['audit']['enclosure']['closed']))
    dump(output/'fixture-manifest.json',dict(schema='generic-source-to-unsigned-document-fixture/v1',case_id=caseid,synthetic=True,files={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.iterdir()) if p.is_file()},annual_solver_calls=0,production_DB_used=False,can_issue=False))
    print(json.dumps(dict(output=str(output),groups_m2=groups,annual_solver_calls=0),indent=2))

if __name__=='__main__':prepare(sys.argv[1])
