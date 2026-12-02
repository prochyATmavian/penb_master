"""Archive the exact recorded local implementation without building/user files."""
import argparse,hashlib,importlib.metadata,json,platform,re,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]


def package(result,destination=None):
    recorded=result['source_hashes'];present={p.name:p for p in (ROOT/'backend').glob('*.py')}
    if set(recorded)!=set(present):raise ValueError('Zdrojový strom se změnil, proto nelze vytvořit věrnou kopii zaznamenané implementace.')
    contents={name:path.read_bytes() for name,path in present.items()}
    for name,data in contents.items():
        if hashlib.sha256(data).hexdigest()!=recorded[name]:raise ValueError('Zdroj '+name+' se změnil, proto nelze archivovat starší výpočet jako současný kód.')
    signature=result['implementation_sha256']
    if not re.fullmatch('[0-9a-f]{64}',signature):raise ValueError('Neplatný otisk implementace.')
    expected=hashlib.sha256(json.dumps(dict(files=recorded,runtime=result['runtime']),ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    if expected!=signature:raise ValueError('Souhrnný otisk zdrojů a runtime se neshoduje s výpočtem.')
    dest=Path(destination) if destination else ROOT/'artifacts/penb-runtime'/signature
    dest.mkdir(parents=True,exist_ok=True);archive=dest/'engine.zip'
    files={'backend/'+name:data for name,data in contents.items()}
    replay_files=['replay_penb_assessment.py','replay_epb_research.py']
    if result.get('version','').startswith('penb-evidence-to-document-pipeline-'):
        replay_files.append('replay_penb_pipeline.py')
    for name in replay_files:
        files['scripts/'+name]=(ROOT/'scripts'/name).read_bytes()
    requirements=sorted({d.metadata['Name']+'=='+d.version for d in importlib.metadata.distributions() if d.metadata.get('Name')})
    files['requirements-runtime.txt']=('\n'.join(requirements)+'\n').encode()
    info=dict(implementation_sha256=signature,runtime=result['runtime'],platform=dict(system=platform.system(),machine=platform.machine()),
        house_data_included=False,files={name:hashlib.sha256(data).hexdigest() for name,data in files.items()})
    files['engine-manifest.json']=json.dumps(info,ensure_ascii=False,indent=2).encode()
    files['README.txt']=('RE:BUILD - přesná zdrojová kopie zaznamenané implementace.\n'
        'Archiv obsahuje pouze backend, replay skripty a verze knihoven; neobsahuje data budovy, normy ani původní sešity EPB.\n'
        'Rozbalte engine.zip do nové složky a použijte stejný Python jako v engine-manifest.json.\n'
        +('V odpovídajícím prostředí spusťte: python scripts/'+('replay_penb_pipeline.py' if result.get('version','').startswith('penb-evidence-to-document-pipeline-') else 'replay_penb_assessment.py')+' /cesta/replay.zip\n')+
        'Přiložený requirements-runtime.txt zaznamenává instalované verze; instalaci na jiném systému je třeba ověřit.\n'
        'Replay archiv budovy je samostatný soukromý soubor; reprodukce neznamená normovou validaci ani platný PENB.\n').encode()
    if archive.exists():
        try:
            with zipfile.ZipFile(archive) as z:
                if len(z.namelist())!=len(files) or set(z.namelist())!=set(files) or any(z.read(name)!=data for name,data in files.items()):
                    raise ValueError('Existující archiv neodpovídá přesným zdrojům a nesmí se přepsat.')
        except (zipfile.BadZipFile,KeyError) as exc:
            raise ValueError('Existující archiv je nečitelný a nesmí se přepsat.') from exc
    else:
        with archive.open('xb') as stream:
            with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as z:
                for name,data in sorted(files.items()):z.writestr(name,data)
    return dict(path=str(archive.resolve()),sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),bytes=archive.stat().st_size,
        implementation_sha256=signature,files=len(files),house_data_included=False)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('result',type=Path);p.add_argument('--destination',type=Path);args=p.parse_args()
    data=json.loads(args.result.read_text());data=data.get('result',data)
    if 'result' in data and 'source_hashes' not in data:data=data['result']
    print(json.dumps(package(data,args.destination),ensure_ascii=False,indent=2))
