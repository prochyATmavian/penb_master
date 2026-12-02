"""Author an explicit synthetic network source; no solver or production DB."""
import argparse,json,hashlib,shutil,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.penb_assessment_models import Assessment
from backend.penb_workflow import GROUP_FIELDS

def prepare(parent,out):
    read=lambda p:json.loads(p.read_text())
    dump=lambda p,x:p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n')
    sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    out.mkdir(parents=True,exist_ok=False)
    raw=read(parent/'configuration.json');zones=list(raw['zones'])
    assert zones==['Z1']
    new=dict(synthetic=True,actual_property=False,authored_on='2026-10-27',
        purpose='New explicit H and DHW networks for source-to-document test; no vendor fitting.',
        geometry_weather_profiles_ground_and_DHW_draw_temperatures_unchanged=True,
        heating_pipe=dict(length_m=10,equivalent_m=2,linear_w_mk=.2,ambient_c=10),
        heating_pump=dict(design_flow_m3_h=1.5,design_pressure_kpa=20,electric_kw=.02,c1=.9,c2=.1,balanced=True),
        dhw_loop=dict(length_m=20,equivalent_m=0,linear_w_mk=.18,water_c=55,ambient_c=10),
        dhw_pump=dict(electric_w=10,hydraulic_w=2,balanced=True),
        physical_scope='Fictional exterior sections at10degC; zero recoverable room heat; pump electricity to water; two separate pumps; actual aggregate pump/pipe losses replaced.',
        reference_scope='Existing independent aggregate working reference; detailed-reference geometry equivalence not asserted.',
        not_a_whole_method_acceptance=True)
    dump(out/'new-explicit-network-facts.json',new)
    basis=dict(title='Synthetic EN15316NET explicit network specification',edition='2026-10-27',
        sha256=sha(out/'new-explicit-network-facts.json'),
        locator='new-explicit-network-facts.json; authored before annual; no real property or vendor targets')
    raw['heating'].update(distribution_efficiency=1.,auxiliary_active_w=0.,auxiliary_input=None,recoverable_distribution_fraction=0.)
    raw['shared_constant_gas_evidence']=None;raw['reference_heating_evidence']=None
    raw['hot_water']['generator'].update(auxiliary_active_w=0.,auxiliary_input=None)
    raw['heating_circuits']=[dict(method='water-heating-distribution-explicit-1',id='explicit-H',source_basis=basis,served_zone_ids=zones,
        pipes=[dict(id='H-outside',length_m=10,equivalent_length_m=2,linear_transmittance_w_mk=.2,ambient_c=10,recoverable_fraction=0)],
        pump=dict(source_basis=basis,design_flow_m3_h=1.5,design_pressure_kpa=20,design_electric_kw=.02,control_c1=.9,control_c2=.1,hydraulic_correction=1,hydraulic_balancing='balanced',to_water_fraction=1,to_room_fraction=0),
        water_capacity_kwh_m3k=1.163,operation_mode='when_emitter_heat_required',operating_hours=1,emitter_supply_c=50,emitter_return_c=30)]
    raw['dhw_distribution']=dict(method='EN-15316-3:2017-explicit-dhw-distribution',source_basis=basis,
        hot_water_c=raw['hot_water']['hot_c'],specific_heat_kwh_kgk=.001163,water_density_kg_m3=990,
        circulation=[dict(id='DHW-outside',length_m=20,equivalent_length_m=0,linear_transmittance_w_mk=.18,ambient_c=10,recoverable_fraction=0,operating_hours=1,mean_water_c=55)],
        stubs=[],pump=dict(source_basis=basis,electrical_power_w=10,operating_hours=1,hydraulic_power_w=2,hydraulic_balancing='balanced',to_water_fraction=1,to_room_fraction=0))
    # General intake owns source evidence in structured records, not this
    # deliberately excluded free-text field. Preserve that exact contract.
    raw['source_notes']=[]
    current=Assessment.model_validate(raw);serialized=current.model_dump(mode='json')
    dump(out/'configuration.json',serialized)
    for name in ['document.json','source-fact-templates.json','geometry-audit.json']:shutil.copyfile(parent/name,out/name)
    facts=read(parent/'synthetic-facts.json');facts['en15316_network_extension']=new;dump(out/'synthetic-facts.json',facts)
    rows=read(parent/'record-templates.json')
    for row in rows:
        if row['key'] not in ('heating','dhw'):continue
        row['value']['calculation']={k:serialized[k] for k in GROUP_FIELDS[row['key']] if k in serialized}
        row['source_note']+=' Superseding new-explicit-network-facts.json: explicit actual pipe/pump values; former aggregate H/DHW distribution/pump descriptions do not apply; no aggregate acceptance inherited.'
    dump(out/'record-templates.json',rows)
    (out/'source-specification.txt').write_text('EXPLICITLY SYNTHETIC EN15316NET. NOT AN ACTUAL BUILDING.\nNEW NETWORK FACTS SUPERSEDE OLD ACTUAL AGGREGATE DISTRIBUTION/PUMP VALUES.\n'+json.dumps(new,ensure_ascii=False,indent=2)+'\nUNCHANGED ORIGINAL GEOMETRY/OTHER FACTS\n'+json.dumps(facts,ensure_ascii=False,indent=2)+'\nEXACT CURRENT CONFIGURATION\n'+json.dumps(serialized,ensure_ascii=False,indent=2)+'\n')
    dump(out/'fixture-manifest.json',dict(schema='generic-source-to-unsigned-document-fixture/v1',case_id='EN15316NET',synthetic=True,
        files={p.name:sha(p) for p in sorted(out.iterdir()) if p.is_file()},annual_solver_calls=0,production_DB_used=False,can_issue=False,
        parent_fixture_manifest_sha256=sha(parent/'fixture-manifest.json'),document_expectation='working',norm_pdf_included=False,preparer_sha256=sha(Path(__file__))))
    return dict(fixture=str(out),circuits=1,DHW=True,annuals=0)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--parent',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    print(json.dumps(prepare(a.parent.resolve(),a.output.resolve())))
