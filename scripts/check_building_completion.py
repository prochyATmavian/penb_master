"""Compile or apply an evidence-reviewed building recipe to a selected local draft."""
import argparse,hashlib,json
from pathlib import Path
import httpx

parser=argparse.ArgumentParser();parser.add_argument('--project',required=True);parser.add_argument('--recipe',required=True);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
root=Path(__file__).resolve().parents[1];recipe=json.loads(Path(args.recipe).read_text())
with httpx.Client(base_url='http://127.0.0.1:8765/api',timeout=90) as c:
    base=f'/projects/{args.project}'
    def get(route):
        r=c.get(base+route);r.raise_for_status();return r.json()
    def post(route,body):
        r=c.post(base+route,json=body)
        if r.is_error:raise RuntimeError(r.text)
        return r.json()
    original=get('');initial_revision=original['revision'];original_rooms=original['rooms'];source_sha={e['id']:e['sha256'] for e in original['evidence'] if not e.get('generated')}
    if args.apply:
        saved_bindings=[{k:b[k] for k in ['asset_id','part_ids','purpose','note']} for b in (original.get('reconstruction') or {}).get('photo_bindings',[])]
        d=original if saved_bindings==recipe['bindings'] else post('/building/photo-bindings',dict(revision=original['revision'],bindings=recipe['bindings']))
        d=post('/building/recipe',dict(revision=d['revision'],parameters=recipe['parameters'],decisions=recipe['decisions'],reviewed_by=recipe.get('reviewed_by','Codex')))
    else:d=original
    before=get('/history');preview=post('/building/preview',dict(revision=d['revision']));assert get('/history')==before
    assert preview['envelope_closure']['boundary_edges']==preview['envelope_closure']['nonmanifold_edges']==0
    assert all(p['closure']['boundary_edges']==p['closure']['nonmanifold_edges']==0 for p in preview['parts'])
    if args.apply:d=post('/building/apply',dict(revision=d['revision']))
    assert d['rooms']==original_rooms and d['approved_revision'] is None
    for e in d['evidence']:
        if e['id'] in source_sha:
            assert e['sha256']==source_sha[e['id']]
            r=c.get(base+f'/assets/{e["id"]}');r.raise_for_status();assert hashlib.sha256(r.content).hexdigest()==e['sha256']
    state=get('/building');assert state['building_current'] and state['recipe_current']
    exports={}
    for kind in ['ifc','obj']:
        r=c.get(base+'/building/'+kind);r.raise_for_status();path=root/'artifacts'/f'oct15-completed-r{d["revision"]}.{kind}';path.write_bytes(r.content);exports[kind]=str(path)
    audit=dict(project_id=d['id'],initial_revision=initial_revision,revision=d['revision'],parts=len(preview['parts']),compiler_seconds=preview['compiler_seconds'],envelope=preview['envelope_closure'],
               kind_counts={kind:sum(p['kind']==kind for p in preview['parts']) for kind in {p['kind'] for p in preview['parts']}},level_connections=preview['level_connections'],source_sha_preserved=source_sha,
               floors_preserved=True,unapproved=d['approved_revision'] is None,warnings=preview['warnings'],energy_validation=get('/validation'),exports=exports)
    (root/'artifacts/oct15-completion-audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2))
    print(json.dumps({k:v for k,v in audit.items() if k not in ['source_sha_preserved','energy_validation']},ensure_ascii=False,indent=2))
