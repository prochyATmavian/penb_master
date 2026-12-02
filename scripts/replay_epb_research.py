"""Verify hashes, recompute both EPB cases and compare all exported hours."""
import argparse
import csv
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import sys
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import epb_workbench,epb_research,epb_building,penb_hourly


def compare_tree(saved, actual, path='result'):
    """Check every reported value, not just favourable annual totals."""
    if isinstance(actual,dict):
        if not isinstance(saved,dict) or set(saved)!=set(actual):raise ValueError('Recomputed result fields differ: '+path)
        for key in actual:compare_tree(saved[key],actual[key],path+'.'+key)
    elif isinstance(actual,list):
        if not isinstance(saved,list) or len(saved)!=len(actual):raise ValueError('Recomputed result length differs: '+path)
        for i,(a,b) in enumerate(zip(saved,actual)):compare_tree(a,b,path+f'[{i}]')
    elif isinstance(actual,(float,int)) and not isinstance(actual,bool):
        if not isinstance(saved,(float,int)) or not math.isfinite(saved) or not math.isfinite(actual) or abs(saved-actual)>1e-9:
            raise ValueError('Recomputed numeric result differs: '+path)
    elif saved!=actual:raise ValueError('Recomputed result differs: '+path)


def compare_number(saved,actual):
    if not math.isfinite(saved) or not math.isfinite(actual) or abs(saved-actual)>1e-9:
        raise ValueError('Recomputed hourly result differs or is not finite')


def replay(path):
    with zipfile.ZipFile(path) as archive:
        if sum(x.file_size for x in archive.infolist())>50*1024*1024:
            raise ValueError('Unexpected research archive size')
        manifest=json.loads(archive.read('manifest.json'))
        required={'input.json.gz','scenario-input.json.gz','hourly.csv','result.json','report.html'}
        if 'partitions.csv' in manifest['files']: required.add('partitions.csv')
        if set(manifest['files'])!=required: raise ValueError('Unexpected research archive manifest')
        files={name:archive.read(name) for name in required}
    for name,body in files.items():
        if hashlib.sha256(body).hexdigest()!=manifest['files'][name]: raise ValueError('SHA256 mismatch: '+name)
    recorded=json.loads(files['result.json'])
    if recorded['workbench_implementation_sha256']!=epb_workbench.IMPLEMENTATION_SHA256 or recorded['runtime']!=epb_workbench.RUNTIME:
        raise ValueError('Different implementation/runtime; reproducibility requires the recorded version')
    calculated={}
    for name,filename in [('baseline','input.json.gz'),('scenario','scenario-input.json.gz')]:
        raw=json.loads(gzip.decompress(files[filename]))
        model=epb_building.Building if raw['method']=='EPB-Center-3.00-coupled-research' else epb_research.Zone if raw['method']=='EPB-Center-3.00-research' else penb_hourly.HourlyZone
        result=epb_workbench.compute(model.model_validate(raw))
        if result['input_sha256']!=recorded[name]['input_sha256']: raise ValueError('Normalized input hash differs')
        compact={k:v for k,v in result.items() if k not in ['hourly','partition_hourly']}
        compare_tree(recorded[name],compact,name)
        calculated[name]=result
    hours=list(csv.DictReader(io.StringIO(files['hourly.csv'].decode())))
    zone_ids=[z['id'] for z in calculated['baseline'].get('zones',[])]
    if len(hours)!=8760*max(1,len(zone_ids)): raise ValueError('Hourly export must have 8760 rows per zone')
    for index,row in enumerate(hours):
        hour=index//len(zone_ids) if zone_ids else index
        if int(row['hour_of_year'])!=hour+1: raise ValueError('Non-contiguous hourly export')
        if zone_ids and row['zone_id']!=zone_ids[index%len(zone_ids)]: raise ValueError('Zone export order differs')
        for name in ['baseline','scenario']:
            actual=calculated[name]['hourly'][hour]
            if zone_ids: actual=actual['zones'][row['zone_id']]
            for label,key in [('power_W','power_w'),('operative_C','operative_temperature_c'),('air_C','air_temperature_c'),('radiant_C','radiant_temperature_c')]:
                compare_number(float(row[name+'_'+label]),actual[key])
    if zone_ids:
        if 'partitions.csv' not in files: raise ValueError('Missing partition export')
        contacts=list(csv.DictReader(io.StringIO(files['partitions.csv'].decode())))
        expected=[(name,i+1,c) for name in ['baseline','scenario'] for i,cs in enumerate(calculated[name]['partition_hourly']) for c in cs]
        if len(contacts)!=len(expected): raise ValueError('Incomplete partition export')
        for row,(name,hour,c) in zip(contacts,expected):
            if row['case']!=name or int(row['hour_of_year'])!=hour or row['partition_id']!=c['id'] or row['zone_a']!=c['zone_a'] or row['zone_b']!=c['zone_b']:
                raise ValueError('Partition export identity differs')
            for key in ['into_a_w','into_b_w','storage_change_w','distributed_gains_w','balance_error_w']:
                compare_number(float(row[key]),c[key])
    return dict(status='reproduced',hours_per_case=8760,months_per_case=12,cases=2,
        project_id=recorded['project_id'],revision=recorded['revision'],
        baseline_heating_kwh=calculated['baseline']['annual_heating_need_kwh'],
        scenario_heating_kwh=calculated['scenario']['annual_heating_need_kwh'],
        zones_per_case=max(1,len(zone_ids)),
        energyplus_used=False,full_czech_penb_validated=False,
        meaning='Reproduction of this saved run, not independent normative validation.')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('archive',type=Path)
    print(json.dumps(replay(parser.parse_args().archive),ensure_ascii=False,indent=2))
