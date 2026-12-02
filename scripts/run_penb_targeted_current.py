"""Run selected current PENB tests using the shared historical exclusions."""
import argparse, hashlib, json, os, subprocess, sys
from pathlib import Path
from run_penb_e2e_regression import selection, ROOT

def run(output, files):
    selected, excluded=selection()
    requested=set(files)
    if any(Path(f).name!=f or not f.startswith('test_') or not f.endswith('.py') for f in requested):
        raise ValueError('Supply test basenames only')
    nodes=[n for n in selected if n.split('::')[0].split('/')[-1] in requested]
    if not nodes:raise ValueError('No current tests selected')
    observed={n.split('::')[0].split('/')[-1] for n in nodes}
    if requested!=observed:raise ValueError('Missing current test modules: '+repr(requested-observed))
    output.mkdir(parents=True,exist_ok=False)
    source={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'backend').glob('*.py')}
    record=dict(selected=nodes,excluded=[e for e in excluded if Path(e['path'].split('::')[0]).name in requested],
        historical_targets_executed=False,source_sha256=source,software_tests_are_normative_acceptance=False)
    (output/'selection.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
    command=[sys.executable,'-m','pytest','-q',*nodes,'--junitxml',str(output/'regression.xml')]
    result=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True)
    (output/'regression.log').write_text(result.stdout+result.stderr)
    unchanged=all(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==digest for n,digest in source.items())
    (output/'execution.json').write_text(json.dumps(dict(exit_code=result.returncode,source_unchanged=unchanged),indent=2)+'\n')
    print(result.stdout)
    if not unchanged:raise RuntimeError('Calculation source changed during verification')
    return result.returncode

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--file',action='append',required=True)
    args=p.parse_args();raise SystemExit(run(args.output.resolve(),args.file))
