"""Append independently authored synthetic F design facts to frozen SC1D0.

No hourly schedule or climate is read to invent design temperatures. No solver,
database, HTTP call or existing fixture is changed.
"""
import argparse,copy,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import run_penb_closure_document as runner

def prepare(parent,output):
    from backend.penb_assessment_models import Assessment
    from backend import penb_workflow
    parent=Path(parent).resolve();output=Path(output).resolve()
    manifest,doc,cfg,prior=runner.fixture(parent)
    output.mkdir(parents=True,exist_ok=False)
    facts=dict(schema='SC1D0-authored-envelope-design-facts/v1',synthetic=True,real_property_claimed=False,
        parent_fixture_manifest_sha256=runner.sha(parent/'fixture-manifest.json'),
        design_indoor_temperature_c={'Z1':20.},design_outdoor_temperature_c=-15.,
        fact_origin='New independently authored synthetic design-condition specifications for F; neither temperature was inferred from hourly targets, weather or vendor outputs.',
        supported_boundary='All envelope surfaces contact outside air, so these design conditions do not alter any hourly physical input or service profile.',
        purpose='Complete the previously missing F reporting input; not a new annual calculation or a certification of a real building.')
    runner.dump(output/'synthetic-envelope-design-facts.json',facts)
    b=dict(title='Independently authored synthetic SC1D0 design temperatures for F',edition='2026-10-26',sha256=runner.sha(output/'synthetic-envelope-design-facts.json'),locator='synthetic-envelope-design-facts.json; Z1 20degC, outdoor -15degC, both explicitly fictional authored inputs, never inferred from hourly schedules')
    raw=cfg.model_dump(mode='json');raw['envelope_design']=dict(source_basis=b,outdoor_temperature_c=-15.,zone_temperatures_c={'Z1':20.})
    current=Assessment.model_validate(raw)
    if 'envelope_design' not in penb_workflow.GROUP_FIELDS['boundaries']:raise ValueError('Design conditions must remain owned by current boundaries GROUP_FIELDS.')
    runner.dump(output/'configuration.json',current.model_dump(mode='json'))
    (output/'document.json').write_bytes((parent/'document.json').read_bytes())
    (output/'synthetic-facts.json').write_bytes((parent/'synthetic-facts.json').read_bytes())
    templates=runner.read(parent/'record-templates.json')
    boundaries=next(t for t in templates if t['key']=='boundaries')
    boundaries['value']['calculation']['envelope_design']=current.envelope_design.model_dump(mode='json')
    boundaries['source_note']+=' New independent synthetic design specifications for F: indoor Z1=20degC and outdoor=-15degC; no hourly value inferred.'
    runner.dump(output/'record-templates.json',templates)
    extra=[]
    for suffix,prop,value,scope,ids,pointer in [
        ('F-Z1-design','design_indoor_temperature_c',20.,'elements',['Z1'],'/value/calculation/envelope_design/zone_temperatures_c/Z1'),
        ('F-outdoor-design','design_outdoor_temperature_c',-15.,'whole_building',[],'/value/calculation/envelope_design/outdoor_temperature_c')]:
        extra.append(dict(record_key='boundaries',pointer_within_record=pointer,fact=dict(id='SC1D0-'+suffix,subject='Independently authored synthetic envelope design condition',property=prop,status='documented',value=value,unit='degC',scope=scope,element_ids=ids,disposition='use',source_refs=[dict(asset_id='__SOURCE_ASSET_ID__',page=1,locator='source-specification.txt / NEW EXPLICIT F DESIGN FACTS / '+prop,method='text')],note='Explicitly authored synthetic design datum for F, not an actual property condition or a value inferred from an hourly profile.')))
    runner.dump(output/'source-fact-templates.json',extra)
    text='SC1D0 - EXPLICITLY SYNTHETIC TEST SOURCE. NOT AN ACTUAL BUILDING OR SURVEY.\n\n'
    text+='UNCHANGED BASE SOURCE GEOMETRY, SERVICES AND DOCUMENTARY FACTS\n'+json.dumps(prior,ensure_ascii=False,indent=2)+'\n\n'
    text+='NEW EXPLICIT F DESIGN FACTS; AUTHORSHIP IS INDEPENDENT OF THE HOURLY MODEL\n'+json.dumps(facts,ensure_ascii=False,indent=2)+'\n\n'
    text+='EXACT CURRENT SOURCE CALCULATION PARAMETERS; envelope_design IS NOW EXPLICIT\n'+json.dumps(current.model_dump(mode='json'),ensure_ascii=False,indent=2)+'\n'
    (output/'source-specification.txt').write_text(text)
    changed=dict(envelope_design_before=None,envelope_design_after=current.envelope_design.model_dump(mode='json'),only_new_reporting_inputs={'design_indoor_temperature_c':20.,'design_outdoor_temperature_c':-15.},hourly_change_intended=False)
    runner.dump(output/'fixture-manifest.json',dict(schema=manifest['schema'],case_id=manifest['case_id'],synthetic=True,files={p.name:runner.sha(p) for p in sorted(output.iterdir()) if p.is_file()},parent_fixture=dict(path=str(parent.relative_to(ROOT)),manifest_sha256=runner.sha(parent/'fixture-manifest.json')),preparer_sha256=runner.sha(Path(__file__)),changes_vs_parent=changed,runtime_source_freeze_required_for_annual=True,annual_solver_calls=0,production_DB_used=False,can_issue=False))
    print(json.dumps(dict(fixture=str(output),manifest_sha256=runner.sha(output/'fixture-manifest.json'),annual_solver_calls=0),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--parent',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();prepare(a.parent,a.output)
