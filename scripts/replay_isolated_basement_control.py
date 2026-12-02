"""Frozen two-surface component diagnostic; never a complete building/PENB."""
import argparse,copy,gzip,hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import epb_building

def run(base,contract,output):
    output.mkdir(parents=True,exist_ok=False)
    raw=json.loads(gzip.decompress(base.read_bytes()));z=raw['zones'][0]
    z['ground']=json.loads(contract.read_text())['parameters']
    z['surfaces']=[s for s in z['surfaces'] if s['boundary']=='ground']
    z.update(thermal_bridges_w_k=0,ventilation_heat_recovery=None)
    for h in z['hours']:
        h.update(internal_gains_w=0,airflow_m3_h=0,mechanical_airflow_m3_h=0,
            heating_setpoint_c=20,cooling_setpoint_c=80,heating_enabled=True,cooling_enabled=False)
    for s in z['surfaces']:
        s.update(solar_absorptance=0,sky_view=0,window_solar_transmittance=0)
    model=epb_building.Building.model_validate(raw)
    def save(name,value):
        p=output/(name+'.json.gz');p.write_bytes(gzip.compress(json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode(),mtime=0));return hashlib.sha256(p.read_bytes()).hexdigest()
    input_sha=save('input',model.model_dump(mode='json'))
    result=epb_building.calculate(model,include_hourly=True)
    result_sha=save('result',result)
    report=dict(component_only=True,can_issue=False,geometry='two ground surfaces only; no retained above-ground capacity',
        input_sha256=input_sha,result_sha256=result_sha,
        producer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        backend_implementation_sha256=epb_building.IMPLEMENTATION_SHA256,
        annual_heating_need_kwh=result['annual_heating_need_kwh'],
        maximum_balance_error_w=result['maximum_whole_zone_balance_error_w'],
        native_targets_used_as_operands=False)
    (output/'verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['base','contract','output']:p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();run(a.base.resolve(),a.contract.resolve(),a.output.resolve())
