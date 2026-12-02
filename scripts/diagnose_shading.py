"""Reproducible, isolated native clipping diagnostic; never edits an app model."""
import argparse,hashlib,json,re,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import energy,solver_runner


def diagnose(source,algorithm,output):
    source=Path(source).resolve();output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    if algorithm not in ('ConvexWeilerAtherton','SutherlandHodgman','SlaterBarskyandSutherlandHodgman'):raise ValueError('Unknown native clipping algorithm')
    raw=(source/'input.epJSON').read_bytes();weather=source/'weather.epw';model=json.loads(raw)
    assert sum(len(model.get(k,{})) for k in ['Shading:Building:Detailed','Shading:Site:Detailed'])>0
    next(iter(model['ShadowCalculation'].values()))['polygon_clipping_algorithm']=algorithm
    model['RunPeriod']={'two-day-diagnostic':dict(begin_month=1,begin_day_of_month=1,begin_year=2025,end_month=1,end_day_of_month=2,end_year=2025,use_weather_file_holidays_and_special_days='No',use_weather_file_daylight_saving_period='No')}
    native_input=output/'input.epJSON';native_input.write_text(json.dumps(model,indent=2))
    receipt=dict(function='scripts.diagnose_shading.diagnose',source=str(source),source_input_sha256=hashlib.sha256(raw).hexdigest(),weather_sha256=hashlib.sha256(weather.read_bytes()).hexdigest(),algorithm=algorithm,period='two-days',scope='full',annual_result=False,input_sha256=hashlib.sha256(native_input.read_bytes()).hexdigest())
    (output/'receipt.json').write_text(json.dumps(receipt,indent=2))
    native=solver_runner.run([str(energy.binary()),'-w',str(weather),'-d',str(output),str(native_input)],output,stage='Isolated clipping diagnostic')
    diagnostic=(output/'eplusout.err').read_text();receipt.update(returncode=native['returncode'],supervision=native['supervision'],
        severe=len(re.findall(r'\*\*\s+(?:Severe|Fatal)\s+\*\*',diagnostic)),
        overflow=bool(re.search(r'Too many (?:figures|vertices).*?(?:shadow|overlap)|(?:shadow|overlap).*?Too many (?:figures|vertices)',diagnostic,re.I)))
    (output/'receipt.json').write_text(json.dumps(receipt,indent=2));return receipt


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--algorithm',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    print(json.dumps(diagnose(a.source,a.algorithm,a.output),ensure_ascii=False))
