"""Audit completed case SQL, diagnostics and preserved geometry independently."""
import argparse,json,re,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import energy,ground,store


def main():
    p=argparse.ArgumentParser();p.add_argument('--job',required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    job=store.get_job(args.job)
    if job['kind']!='sensitivity' or job['status']!='complete':raise ValueError('Audit vyžaduje hotovou citlivost.')
    root=store.DATA/'sensitivity'/args.job;r=json.loads((root/'results.json').read_text())
    source=store.DATA/'runs'/r['source_job_id']
    baseline=json.loads((source/'baseline/input.epJSON').read_text())
    immutable=['Zone','BuildingSurface:Detailed','FenestrationSurface:Detailed','GlobalGeometryRules','Building','Site:Location','RunPeriod','Timestep','ShadowCalculation','Shading:Building:Detailed','Shading:Site:Detailed','Shading:Zone:Detailed','ZoneCapacitanceMultiplier:ResearchSpecial']
    references={key:json.loads((source/key/'input.epJSON').read_text()) for key in r['reference']}
    source_results={v['id']:v for v in store.get_job(r['source_job_id'])['result']['variants']}
    for key in references:
        if ground.file_hash(source/key/'input.epJSON')!=source_results[key]['input_sha256']:raise ValueError('Původní reference má změněný vstup.')
    allowed={'wall_u':{'Material'},'floor_u':{'Material'},'door_u':{'Material'},'roof_insulation_mm':{'Material','Construction'},'window_u':{'WindowMaterial:SimpleGlazingSystem'},'shgc':{'WindowMaterial:SimpleGlazingSystem'},'air_changes':{'ZoneInfiltration:DesignFlowRate'},'gains_w_m2':{'OtherEquipment'},'setpoint':{'Schedule:Constant'},'ground_offset_c':{'Schedule:Compact','Site:GroundTemperature:BuildingSurface'},'garage_heating':{'ZoneHVAC:IdealLoadsAirSystem'}}
    checks=[];ids=set()
    for param in r['parameters']:
        if param['low']==param['high']:continue
        for end in ['low','high']:
            name=param['key']+'-'+end
            for variant,desc in r['cases'][name].items():
                cid=desc['cache_id'];ids.add(cid);path=store.DATA/'sensitivity-cache/cases'/cid
                model=json.loads((path/'input.epJSON').read_text());reference=references[variant]
                if ground.file_hash(path/'input.epJSON')!=desc['input_sha256']:raise ValueError('Změnil se vstup '+name)
                same=all(model.get(g)==reference.get(g) for g in immutable)
                if not same:raise ValueError('Změnila se geometrie, slunce nebo časový krok '+name)
                different={g for g in set(model)|set(reference) if model.get(g)!=reference.get(g)}
                if different-allowed[param['key']]:raise ValueError('Změněn další fyzikální vstup '+name)
                actual=energy.read_results(path/'eplusout.sql')
                if any(abs(actual[k]-desc[k])>.011 for k in ['heating_kwh','cooling_kwh']):raise ValueError('Neshoda výsledků se SQL '+name)
                diagnostic=(path/'eplusout.err').read_text();match=re.search(r'Completed Successfully--\s+(\d+) Warning;\s+(\d+) Severe',diagnostic)
                if not match or int(match[2]) or 'not fully enclosed' in diagnostic or '** Fatal **' in diagnostic:raise ValueError('Neplatná diagnostika '+name)
                checks.append(dict(case=name,variant=variant,cache_id=cid,heating_kwh=actual['heating_kwh'],cooling_kwh=actual['cooling_kwh'],months=len(actual['monthly']),warnings=int(match[1]),severe=int(match[2]),geometry_weather_shading_step_unchanged=same,changed_groups=sorted(different),input_sha256=desc['input_sha256']))
    doc=store.get(job['project_id']);original=json.loads((root/'project.json').read_text())
    audit=dict(job_id=args.job,project_id=job['project_id'],revision=r['revision'],current_revision=doc.revision,approved_revision=doc.approved_revision,project_unchanged=doc.model_dump(mode='json')==original,
        endpoint_scenarios=len(checks),distinct_native_inputs_including_reference=len(ids|{v['cache_id'] for v in r['reference'].values()}),parameters=len(r['parameters']),native_binary_sha256=ground.file_hash(energy.binary()),weather_sha256=ground.file_hash(root/'weather.epw'),
        all_geometry_weather_shading_step_preserved=all(c['geometry_weather_shading_step_unchanged'] for c in checks),all_sql_matches=True,total_native_warnings=sum(c['warnings'] for c in checks),total_severe=sum(c['severe'] for c in checks),
        test_mode=r['test_mode'],scope='One-at-a-time annual baseline-house screening with frozen foundation profiles; no joint probability interval.',checks=checks)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(audit,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in audit.items() if k!='checks'},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
