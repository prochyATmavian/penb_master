"""Independent saved source/surface readback and actual local XML download."""
import copy,hashlib,json,urllib.request
from pathlib import Path
import numpy as np
from lxml import etree as E
from backend.thermal_mesh import write_vertices,node_rings,enclosure_audit
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'artifacts/vranov-native-zones-2026-11-18';PID='5b25f488-7f78-4dc9-b8f1-5f153a7015c5'
old=json.loads((OUT/'before.json').read_text())
with urllib.request.urlopen(f'http://127.0.0.1:8765/api/projects/{PID}',timeout=20) as response:doc=json.load(response)
g=doc['zoning']['gbxml_geometry'];checks=[]
def check(name,passed):
    checks.append(dict(name=name,passed=bool(passed)))
    assert passed,name
for key in ('rooms','building','exterior','site_context','settings','source_data','construction_inputs','penb','photo_evidence'):
    check('Preserved '+key,doc[key]==old[key])
check('15 current native spaces',len(doc['thermal_zones'])==15)
check('Upper landing has its own source identity',next(i for i,c in g['space_codes'].items() if c=='Z13')=='space_upper_stair_landing_Z13')
check('Z04-Z06 restored physical partition',any(set(p['owners'])=={'Z04','Z06'} and p['to_type']=='InteriorWall' for p in g['partition_changes']))
check('Z01/Z02 and Z02/Z03 remain open',all(any(set(p['codes'])==pair and p['kind']=='air' for p in g['adjacency']) for pair in ({'Z01','Z02'},{'Z02','Z03'})))
codes=g['space_codes']
for oid,owners in [('so-00b9ba04-door2',{'PS','Z02'}),('user-upper-stair-door',{'Z10','Z13'})]:
    op=next(o for o in g['openings'] if o['id']==oid);check('Door '+oid,{codes[i] for i in op['space_ids']}==owners)
check('Reference roof undersides consumed',all(abs(next(r['height']+r['elevation'] for r in doc['thermal_zones'] if codes[r['id']]==v['code'])-v['to_m'])<1e-6 for v in g['height_changes']))
# Independently reconstruct each boundary from actual Surface ownership, not
# the stored Space shell audit or display triangles.
model={}
for f in g['surfaces']:
    for index,rid in enumerate(f['space_ids']):
        v=np.asarray(f['vertices']);v=v if index==0 else v[::-1]
        row=dict(zone_name=rid,surface_type='Wall',outside_boundary_condition='Outdoors');write_vertices(row,v);model[f['id']+'_'+rid]=row
node_rings(model,tolerance=3e-6);closure=enclosure_audit({'BuildingSurface:Detailed':model});check('15 independently closed Surface-owned spaces',closure['closed'] and len(closure['zones'])==15)
expected={r['id']:r['volume_override_m3'] for r in doc['thermal_zones']}
check('Surface and Space volumes agree',all(abs(q['geometric_volume_m3']-expected[q['zone_id']])<2e-5 for q in closure['zones']))
with urllib.request.urlopen(f'http://127.0.0.1:8765/api/projects/{PID}/gbxml-zones/export',timeout=20) as response:xml=response.read()
check('Actual downloaded export matches native geometry',hashlib.sha256(xml).hexdigest()==g['export_sha256'])
E.XMLSchema(E.parse(str(ROOT/'backend/schemas/gbxml-7.03.xsd'))).assertValid(E.fromstring(xml));check('gbXML 7.03 schema',True)
path=ROOT/'output/gbxml/hasicska-zbrojnice-vranov/hasicska-zbrojnice-vranov-nativni-zony-v11.gbxml';path.write_bytes(xml)
result=dict(project_id=PID,revision=doc['revision'],checks=checks,passed=len(checks),failed=0,closure=closure,export_sha256=g['export_sha256'],source_sha256=g['source_sha256'],source_unchanged=hashlib.sha256(Path(doc['zoning']['parameters']['source_path']).read_bytes()).hexdigest()==g['source_sha256'],simulation_run=False)
(OUT/'verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in result.items() if k not in ('checks','closure')},ensure_ascii=False))
