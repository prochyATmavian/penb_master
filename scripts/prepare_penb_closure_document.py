"""Prepare source-only SC1D0 document fixture; no server, DB or annual solve."""
from __future__ import annotations
import argparse,copy,hashlib,json,sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
def canonical(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n')

def prepare(source_case,source_facts,output):
    from backend.models import Document
    from backend.penb_assessment_models import Assessment
    from backend import penb_profiles,penb_workflow
    source_case=Path(source_case).resolve();source_facts=Path(source_facts).resolve();output=Path(output).resolve()
    output.mkdir(parents=True,exist_ok=False)
    doc=Document.model_validate_json((source_case/'document.json').read_text())
    raw=json.loads((source_case/'configuration.json').read_text())
    old=copy.deepcopy(raw);prior=json.loads(source_facts.read_text())
    if len(doc.rooms)!=1 or doc.rooms[0].id!='Z1' or raw['zones']['Z1']['profile_id']!='Obyt2':
        raise ValueError('SC1D0 preparation requires the declared one-zone residential SC1R3 source archetype.')
    doc.id='SC1D0-SOURCE-TEMPLATE';doc.name='SYNTETICKÝ TEST SC1D0 - žádná skutečná nemovitost'
    doc.revision=0;doc.approved_revision=None;doc.evidence=[];doc.penb=None;doc.source_data=None
    doc.rooms[0].name='SYNTETICKÁ obytná zóna Z1';doc.rooms[0].source_ids=[]
    illumination={h['illuminance_lx'] for h in penb_profiles.expand('Obyt2')['hours'] if h['illuminance_lx']>0}
    if len(illumination)!=1:raise ValueError('Review the source profile illuminance before declaring documentary lighting metadata.')
    lux=float(next(iter(illumination)))
    exclusions={
        'renewables':'SYNTETICKÁ testovací podmínka: na tomto smyšleném místě není dovolena další plocha ani zatížení pro OZE. Nejde o posudek skutečné střechy nebo pozemku.',
        'cogeneration':'SYNTETICKÁ testovací podmínka: smyšlená budova nemá povolenou instalační plochu ani spalinovou cestu pro kogeneraci. Nejde o zjištění skutečného technika.',
        'district_heat':'SYNTETICKÁ testovací podmínka: v definovaném smyšleném okolí neexistuje připojitelná tepelná síť. Nejde o rešerši skutečné lokality.',
        'heat_pump':'SYNTETICKÁ testovací podmínka: pro tuto zkoušku je zakázán venkovní zdroj i zemní kolektor a žádná jejich přípustná instalace neexistuje. Nejde o závěr o skutečné budově.',
    }
    shared_evidence_path=ROOT/'artifacts/penb-closure-2026-10-26/systems/SC1R3-shared-constant-gas-evidence.json'
    shared_evidence=json.loads(shared_evidence_path.read_text())
    facts=dict(schema='SC1D0-authored-document-source-fixture/v1',case_id='SC1D0',synthetic=True,real_property_claimed=False,model_state='proposed',
        prior_source=dict(path=str(source_facts.relative_to(ROOT)),sha256=sha(source_facts),facts=prior),
        shared_service_evidence_source=dict(path=str(shared_evidence_path.relative_to(ROOT)),sha256=sha(shared_evidence_path),meaning='Same declared H/TV seasonal efficiencies, loss operands and independently sourced pump schedules; no daylight or energy output enters these service facts.'),
        only_new_physical_calculation_choice=dict(daylight_factor_D_percent=0.,whole_hour_daylight_factor_FD=1.,meaning='No use of daylight; geometry daylight model is not activated.'),
        geometry=dict(useful_internal_floor_polygon_m=doc.rooms[0].model_dump(mode='json')['polygon'],useful_internal_floor_holes_m=[],useful_internal_area_m2=80.,external_energy_reference_area_m2=80.,external_conditioned_volume_m3=216.),
        documentary_test_facts=dict(municipality='SYNTETICKÁ OBEC - TEST SC1D0',house_number='SC1D0',cadastral_territory='SYNTETICKÉ ÚZEMÍ - NEEXISTUJÍCÍ',parcel_numbers=['TEST-SC1D0-1'],construction_period='2026 - syntetický návrh',predominant_use='SYNTETICKÁ obytná zóna - MPO Obyt2',
            nameplate_boiler_kw=15.,nameplate_is_independently_declared_not_inferred_from_available_kw=True,lighting_source='SYNTETICKÁ přímá LED sestava',average_required_illuminance_lx=lux,part_of_project_documentation=False),
        technical_alternative_test_specifications=exclusions,
        recommendation_test_specification='SYNTETICKÝ rozsah: zachovat doloženou regulaci a před reálným rozhodnutím provést individuální odborné posouzení; numerické výzkumné varianty nesmějí předstírat proveditelné opatření.',
        legal_test_purpose='new_building_from_2022; an unsatisfied requirement remains an honest valid test outcome',
        specialist='All specialist, authorization, signature, registration and issuance fields remain blank.',
        ENEX='Deferred schema/import TODO; no portal submission',
        authoring_scope='All additional A/J/G/H facts are explicit authored test specifications, never a real survey or authenticated building documentation.')
    b=dict(title='Explicit synthetic SC1D0 source specifications',edition='2026-10-26',sha256=hashlib.sha256(canonical(facts)).hexdigest(),locator='synthetic-facts.json; controlled fictional source fixture, not an actual building or normative default')
    def cite_current_test(value,path='shared_constant_gas_evidence'):
        if isinstance(value,dict):
            if {'title','edition','sha256','locator'}<=set(value):
                return {**b,'locator':'synthetic-facts.json/shared_service_evidence_source; exact unchanged SC1R3 service operand at '+path+'; explicitly synthetic, not authenticated real equipment'}
            return {k:cite_current_test(v,path+'.'+k) for k,v in value.items()}
        if isinstance(value,list):return [cite_current_test(v,path) for v in value]
        return value
    raw['shared_constant_gas_evidence']=cite_current_test(shared_evidence)
    raw['address']='SYNTETICKÁ OBEC - SC1D0 (neexistující nemovitost)'
    raw['purpose']='SC1D0 source-intake complete unsigned TEST document'
    raw['source_notes']=[]
    raw['include_sensitivity']=False;raw['include_gain_attribution']=True
    light=raw['zones']['Z1']['lighting_hourly'];light['unshaded_daylight_factor_percent']=0.;light['daylight_basis']={**b,'locator':'synthetic-facts.json/only_new_physical_calculation_choice; explicit D=0, hence FD=1, no actual daylight geometry claim'}
    sid=raw['shared_heating_dhw_supply']['sources'][0]['id']
    raw['document_data']=dict(source_basis=b,municipality=facts['documentary_test_facts']['municipality'],municipality_part='',street='Syntetický test',house_number='SC1D0',cadastral_territory=facts['documentary_test_facts']['cadastral_territory'],parcel_numbers=['TEST-SC1D0-1'],predominant_use='SYNTETICKÁ obytná zóna - MPO Obyt2',construction_period='2026 - syntetický návrh',building_heritage_protected=False,territory_heritage_protected=False,
        building_description='SYNTETICKÁ zkouška SC1D0: žádná skutečná nemovitost; zdrojově zadaná testovací geometrie 10x8x2,7m, uzavřená neprůsvitná obálka, jeden kotel pro H+TV a výslovně žádné využití denního světla.',external_conditioned_volume_m3=216.,zone_reference_areas_m2={'Z1':80.},part_of_project_documentation=False,project_documentation={},
        equipment_metadata=dict(generators=[dict(branch='shared_heating_dhw_supply',source_id=sid,kind='boiler',carrier='gas',nominal_output_kw=15.,source_basis={**b,'locator':'synthetic-facts.json/documentary_test_facts/nameplate_boiler_kw; an independently authored reporting datum, not a value inferred from a thermal peak'})],ventilation={},lighting={'Z1':dict(active_choice='explicit_hourly',light_source_type='SYNTETICKÁ přímá LED sestava',average_required_illuminance_lx=lux,source_basis={**b,'locator':'synthetic-facts.json/documentary_test_facts; illuminance matches unchanged MPO Obyt2'})}))
    raw['alternative_assessments']=[dict(id='SC1D0-SYNTHETIC-'+key,system=key,technically_feasible=False,technical_basis={**b,'locator':'synthetic-facts.json/technical_alternative_test_specifications/'+key+'; '+reason}) for key,reason in exclusions.items()]
    cfg=Assessment.model_validate(raw)
    # All source-independent transport ownership is read live; excluded
    # free text is deliberately empty and cannot become a hidden parameter.
    transported={key for fields in penb_workflow.GROUP_FIELDS.values() for key in fields}
    required=set(cfg.model_dump(mode='json'))-set(penb_workflow.EXCLUDED_CONFIGURATION_FIELDS)
    if not required<=transported:raise ValueError('Current evidence owner missing: '+str(sorted(required-transported)))
    dump(output/'document.json',doc.model_dump(mode='json'));dump(output/'configuration.json',cfg.model_dump(mode='json'));dump(output/'synthetic-facts.json',facts)
    from scripts.run_penb_closure_document import records_for
    dump(output/'record-templates.json',records_for(doc,cfg,facts,'__SOURCE_ASSET_ID__','SC1D0'))
    text='SC1D0 - EXPLICITLY SYNTHETIC TEST SOURCE. NOT AN ACTUAL BUILDING OR SURVEY.\n\n'
    text+='SOURCE GEOMETRY AND DECLARED DOCUMENTARY FACTS\n'+json.dumps(facts,ensure_ascii=False,indent=2)+'\n\n'
    text+='EXACT SOURCE CALCULATION PARAMETERS\n'+json.dumps(cfg.model_dump(mode='json'),ensure_ascii=False,indent=2)+'\n'
    (output/'source-specification.txt').write_text(text)
    m=dict(schema='generic-source-to-unsigned-document-fixture/v1',case_id='SC1D0',synthetic=True,
        files={p.name:sha(p) for p in sorted(output.iterdir()) if p.is_file()},source_archetype=dict(directory=str(source_case.relative_to(ROOT)),configuration_sha256=sha(source_case/'configuration.json'),document_sha256=sha(source_case/'document.json')),
        only_new_calculation_method='D=0 lighting, FD=1; all other new fields are reporting, source binding, alternatives test specifications or gain reporting',
        changes_vs_source=dict(daylight_D_percent=[old['zones']['Z1']['lighting_hourly']['unshaded_daylight_factor_percent'],0.],include_gain_attribution=[old['include_gain_attribution'],True],documentary_metadata_added=True,all_four_alternatives_are_explicitly_synthetic_technical_exclusions=True),
        preparer_sha256=sha(Path(__file__)),template_helper_sha256=sha(ROOT/'scripts/run_penb_closure_document.py'),runtime_source_freeze_required_for_annual=True,annual_solver_calls=0,production_DB_used=False,can_issue=False)
    dump(output/'fixture-manifest.json',m)
    print(json.dumps(dict(fixture=str(output),manifest_sha256=sha(output/'fixture-manifest.json'),annual_solver_calls=0,can_issue=False),indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source-case',type=Path,default=ROOT/'artifacts/penb-closure-2026-10-26/systems/own-run003');p.add_argument('--source-facts',type=Path,default=ROOT/'artifacts/penb-closure-2026-10-26/systems/synthetic-SC1R3-facts.json');p.add_argument('--output',type=Path,required=True);a=p.parse_args();prepare(a.source_case,a.source_facts,a.output)
if __name__=='__main__':main()
