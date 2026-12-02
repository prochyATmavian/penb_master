"""Preview/apply a reviewed drawing recipe through revision-guarded local API.

Original source files must first be uploaded and visually inspected. This script
replays those human/agent decisions; it does not read drawings autonomously.
"""
import argparse
import json
from pathlib import Path
import httpx


def run(project, recipe_path, output, apply=False, api='http://127.0.0.1:8765'):
    root=Path(output);root.mkdir(parents=True,exist_ok=True)
    recipe=json.loads(Path(recipe_path).read_text())
    with httpx.Client(base_url=api,timeout=180) as c:
        def read(path):
            r=c.get(path);r.raise_for_status();return r.json()
        doc=read(f'/api/projects/{project}')
        body=dict(revision=doc['revision'],recipe=recipe)
        base=f'/api/projects/{project}/building'
        r=c.post(base+'/document-recipe/preview',json=body);r.raise_for_status();preview=r.json()
        (root/'preview.json').write_text(json.dumps(preview,ensure_ascii=False,indent=2))
        if apply:
            r=c.post(base+'/document-recipe/apply',json=body);r.raise_for_status();doc=r.json()
            (root/'snapshot.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2))
            for fmt,path in [('obj','building.obj'),('ifc','building.ifc'),('replay','replay.zip')]:
                r=c.get(base+'/'+fmt);r.raise_for_status();(root/path).write_bytes(r.content)
        result=dict(project_id=project,revision=doc['revision'],applied=apply,parts=len(preview['parts']),
                    openings=len(preview['apertures']),footprint_area_m2=preview['footprint_area_m2'],
                    block_floor_area_m2=preview['block_floor_area_m2'],energy_ready=False,
                    review_url=api+'/?project='+project+'&view=model',warnings=preview['warnings'])
        (root/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',required=True)
    p.add_argument('--recipe',required=True);p.add_argument('--output',required=True)
    p.add_argument('--apply',action='store_true');args=p.parse_args()
    print(json.dumps(run(args.project,args.recipe,args.output,args.apply),ensure_ascii=False,indent=2))
