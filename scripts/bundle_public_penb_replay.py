"""Seal a private-input-free offline replay of the public-house thermal model."""
import hashlib,json,shutil,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
D=ROOT/'artifacts/penb-hlusickova-deksoft-2026-10-23'
O=D/'public-thermal-replay'

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
 O.mkdir(exist_ok=False)
 shutil.copytree(ROOT/'backend',O/'backend',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
 for kind in ['input','result']:
  shutil.copy2(D/f'explicit-heat-recovery-v1/previous_hour_air-{kind}.json.gz',O/f'{kind}.json.gz')
 (O/'replay.py').write_text('''"""Verify hashes BEFORE importing the sealed kernel, then compare all8760hours."""
import gzip,hashlib,json,math
from pathlib import Path
ROOT=Path(__file__).resolve().parent
manifest=json.loads((ROOT/'manifest.json').read_text())
for name,digest in manifest['files_sha256'].items():
 if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('SHA256 mismatch: '+name)
from backend import epb_building
model=epb_building.Building.model_validate(json.loads(gzip.decompress((ROOT/'input.json.gz').read_bytes())))
expected=json.loads(gzip.decompress((ROOT/'result.json.gz').read_bytes()))
actual=epb_building.calculate(model,include_hourly=True)
if actual['implementation_sha256']!=expected['implementation_sha256']:raise ValueError('Kernel changed')
maxima={key:0. for key in ['power_w','air_temperature_c','radiant_temperature_c','operative_temperature_c']}
if len(actual['hourly'])!=8760 or len(expected['hourly'])!=8760:raise ValueError('Incomplete year')
for a,b in zip(actual['hourly'],expected['hourly']):
 if set(a['zones'])!=set(b['zones']):raise ValueError('Zone identity mismatch')
 for zone in a['zones']:
  for key in maxima:
   error=abs(a['zones'][zone][key]-b['zones'][zone][key])
   if not math.isfinite(error):raise ValueError('Nonfinite error')
   maxima[key]=max(maxima[key],error)
for key,error in maxima.items():
 if error>(1e-6 if key=='power_w' else 1e-8):raise ArithmeticError('Hourly replay differs: '+key)
if abs(actual['annual_heating_need_kwh']-expected['annual_heating_need_kwh'])>1e-8:raise ArithmeticError('Annual result differs')
print(json.dumps(dict(hours=8760,all_hashes_verified=True,maximum_differences=maxima,annual_heating_need_kwh=actual['annual_heating_need_kwh'],can_issue=False)))
''')
 import importlib.metadata as md
 (O/'requirements-replay.txt').write_text('\n'.join(n+'=='+md.version(n) for n in ['pydantic','numpy','scipy','shapely'])+'\n')
 (O/'README.txt').write_text('RE:BUILD public house thermal replay, 23.10.2026\n\nThis is an UNVERIFIED WORKING MODEL, not a valid issued PENB.\nPython3.10+; install requirements-replay.txt in a virtual environment.\nRun: OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python replay.py\nThe script verifies every sealed byte before importing the kernel and compares\nall8760 hourly temperatures and powers with the recorded own result.\nNo internet, EnergyPlus, vendor software, user database or protected norm\nfull text is needed at runtime; the input contains public MPO climate values.\nThe declared geometry/material and system boundary assumptions remain assumptions.\nThis replay does not accept the315 printed ISO disagreements or compare a\nfresh vendor run; it only verifies numerical reproduction of our own result.\n')
 files={str(p.relative_to(O)):sha(p) for p in O.rglob('*') if p.is_file()}
 (O/'manifest.json').write_text(json.dumps(dict(files_sha256=files,can_issue=False,native_account_files_included=False,protected_full_standards_included=False),indent=2)+'\n')
 archive=D/'public-thermal-replay.zip'
 with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
  for p in sorted(O.rglob('*')):
   if p.is_file():z.write(p,str(p.relative_to(O)))
 print(json.dumps(dict(files=len(files),zip_sha256=sha(archive),bytes=archive.stat().st_size)))
if __name__=='__main__':main()
