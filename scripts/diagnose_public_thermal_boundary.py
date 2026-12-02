"""Conditional temperature-trace diagnostic, never independent PENB validation.

Native operative temperatures are deliberately prescribed to inspect the
power residual at the same controlled temperature trajectory. Diagnostic
variants must not replace source-backed physical boundary choices.
"""
import copy,gzip,hashlib,json,math,sys
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import epb_building
from scripts.validate_public_penb_native import read_export,series,dump

def run(base,export,output):
 output.mkdir(exist_ok=False)
 raw=json.loads(gzip.decompress(base.read_bytes()));data=read_export(export)
 op=series(data,'Z1','theta_int_op3_ztc_t','°C');air=series(data,'Z1','theta_int_a_ztc_t (3)','°C')
 power=series(data,'Z1','Phi_HC_ld_un_ztc_t','W')
 annual=raw['zones'][0]['hours'][-8760:]
 for h,t in zip(annual,op):
  h.update(heating_setpoint_c=t,cooling_setpoint_c=t,heating_enabled=True,cooling_enabled=True)
 raw['zones'][0]['hours']=copy.deepcopy(annual[-744:])+annual
 raw['zones'][0]['heating_capacity_w']=raw['zones'][0]['cooling_capacity_w']=1e7
 results={}
 for name,sky,cp in [('declared',11,.3364511111111111),('diagnostic_no_sky',0,.3364511111111111),('diagnostic_no_sky_cp033',0,.33)]:
  candidate=copy.deepcopy(raw);z=candidate['zones'][0];z['sky_temperature_difference_k']=sky;z['air_capacity_wh_m3k']=cp
  model=epb_building.Building.model_validate(candidate);r=epb_building.calculate(model,include_hourly=True)
  (output/(name+'-input.json.gz')).write_bytes(gzip.compress(model.model_dump_json().encode(),mtime=0))
  (output/(name+'-result.json.gz')).write_bytes(gzip.compress(json.dumps(r,separators=(',',':')).encode(),mtime=0))
  diff=np.array([h['zones']['Z1']['power_w']-p for h,p in zip(r['hourly'],power)])
  ta=np.array([h['zones']['Z1']['air_temperature_c']-t for h,t in zip(r['hourly'],air)])
  results[name]=dict(mean_signed_power_difference_w=float(diff.mean()),rms_power_difference_w=float(np.sqrt(np.mean(diff**2))),
   max_power_difference_w=float(np.max(abs(diff))),max_air_difference_k=float(np.max(abs(ta))),monthly=[])
  for m in range(1,13):
   delta=diff[[h['month']==m for h in annual]]
   results[name]['monthly'].append(dict(month=m,mean_w=float(delta.mean()),minimum_w=float(delta.min()),maximum_w=float(delta.max())))
 dump(output/'summary.json',dict(purpose=__doc__,variants=results,can_issue=False,native_output_used_as_boundary=True,
  base_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),native_sha256=hashlib.sha256(export.read_bytes()).hexdigest(),
  source_code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
 print(json.dumps(results))
if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser();p.add_argument('--base',type=Path,required=True);p.add_argument('--export',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
 a=p.parse_args();run(a.base,a.export,a.output)
