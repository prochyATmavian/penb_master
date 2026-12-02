"""Replay one immutable sensitivity case with an explicitly selected E+ binary."""
import argparse,hashlib,json,shutil,subprocess
from pathlib import Path


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--bundle',type=Path,required=True)
    parser.add_argument('--energyplus',type=Path,required=True)
    parser.add_argument('--case',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();root=args.bundle.resolve();manifest=json.loads((root/'manifest.json').read_text())
    for name,expected in manifest['files'].items():
        path=(root/name).resolve()
        if root not in path.parents or sha(path)!=expected:raise ValueError('Neplatný soubor: '+name)
    if sha(args.energyplus)!=manifest['native_binary_sha256']:raise ValueError('Použijte stejný EnergyPlus jako v manifestu.')
    source=(root/'cases'/args.case).resolve()
    if source.parent!=root/'cases' or not source.is_dir():raise ValueError('Neplatný případ.')
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    for name in ['input.epJSON']:shutil.copyfile(source/name,out/name)
    subprocess.run([str(args.energyplus.resolve()),'-w',str(root/'weather.epw'),'-d',str(out),str(out/'input.epJSON')],cwd=out,check=True)
    diagnostic=(out/'eplusout.err').read_text()
    if '** Severe **' in diagnostic or '** Fatal **' in diagnostic or 'not fully enclosed' in diagnostic or 'Completed Successfully' not in diagnostic:raise ValueError('Neplatný výsledek; přečtěte eplusout.err.')


if __name__=='__main__':main()
