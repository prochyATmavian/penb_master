"""Verify every packaged byte, then run the saved EnergyPlus input on request."""
import argparse,hashlib,json,subprocess,os,re,sqlite3,math,sys
from pathlib import Path


def verify(directory):
    directory=Path(directory).resolve();manifest=json.loads((directory/'manifest.json').read_text())
    for name,expected in manifest['files'].items():
        path=(directory/name).resolve()
        if not path.is_relative_to(directory):raise ValueError('Unsafe manifest path')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:raise ValueError('Changed input: '+name)
    model=json.loads((directory/'building.epJSON').read_text())
    canonical=json.dumps(model,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
    if hashlib.sha256(canonical).hexdigest()!=manifest['epjson_sha256']:raise ValueError('Model hash mismatch')
    return dict(verified=True,files=len(manifest['files']),project_id=manifest['project_id'],revision=manifest['revision'],epjson_sha256=manifest['epjson_sha256'])


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('directory');parser.add_argument('--energyplus');args=parser.parse_args()
    print(json.dumps(verify(args.directory)))
    if args.energyplus:
        root=Path(args.directory).resolve()
        manifest=json.loads((root/'manifest.json').read_text());runtime=manifest.get('runtime') or {}
        binary=Path(args.energyplus).resolve();native=runtime.get('manifest')
        if native:
            if hashlib.sha256(binary.read_bytes()).hexdigest()!=native['files']['energyplus']:raise ValueError('Different native executable')
            if subprocess.check_output([str(binary),'--version'],text=True).strip()!=native['solver']:raise ValueError('Different native version')
            for name,digest in native['files'].items():
                if hashlib.sha256((binary.parent/name).read_bytes()).hexdigest()!=digest:raise ValueError('Different native runtime file: '+name)
        sys.path.insert(0,str(root))
        from backend.solver_runner import run
        from backend.shading_compiler import diagnostic_audit
        model=json.loads((root/'building.epJSON').read_text());out=root/'replayed-output'
        result=run([str(binary),'-w',str(root/'weather.epw'),'-d',str(out),str(root/'building.epJSON')],out,extra_env=runtime.get('environment') or {})
        from backend.runtime_build import verify_execution
        verify_execution(runtime,model,result['stdout'])
        diagnostics=(out/'eplusout.err').read_text(errors='replace')
        if result['returncode'] or re.search(r'\*\*\s+(?:Severe|Fatal)\s+\*\*',diagnostics,re.I) or 'not fully enclosed' in diagnostics.lower():raise ValueError('Native replay failed: '+diagnostics[-3000:])
        audit=diagnostic_audit(model,diagnostics,bool(native and runtime.get('receiver_ids_verified')))
        if not audit['thermal_receivers_valid']:raise ValueError('Shadow capacity failure: '+str(audit))
        with sqlite3.connect(out/'eplusout.sql') as c:
            rows=c.execute("SELECT d.KeyValue,count(*),min(r.Value),max(r.Value) FROM ReportData r JOIN ReportDataDictionary d USING(ReportDataDictionaryIndex) WHERE d.Name='Zone Mean Air Temperature' GROUP BY d.KeyValue").fetchall()
        if {r[0].casefold() for r in rows}!={name.casefold() for name in model['Zone']} or any(r[1]!=8760 or not all(math.isfinite(v) for v in r[2:]) for r in rows):raise ValueError('Incomplete annual temperatures')
        from backend.energy import read_results
        print(json.dumps(dict(native_complete=True,zone_count=len(rows),hourly_values=sum(r[1] for r in rows),shading=audit,energy=read_results(out/'eplusout.sql'))))
