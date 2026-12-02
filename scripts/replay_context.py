"""Offline replay of the attributed, registered context snapshot."""
import argparse,hashlib,json,shutil,sys
from pathlib import Path


def replay(root,output):
    root=Path(root).resolve();output=Path(output).resolve()
    manifest=json.loads((root/'package-manifest.json').read_text())
    for name,digest in manifest.items():
        p=(root/name).resolve()
        if not p.is_relative_to(root) or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:raise ValueError('Neshoda hashe: '+name)
    sys.path.insert(0,str(root))
    from backend import store,site_context as s,building_completion as b
    from backend.models import Document
    doc=Document.model_validate_json((root/'project.json').read_text());reg=doc.site_context['registration']
    output.mkdir(parents=True,exist_ok=True);store.DATA=output/'data';out=s.folder(doc.site_context['bundle_id']);out.mkdir(parents=True,exist_ok=True)
    for p in (root/'sources').iterdir():shutil.copyfile(p,out/p.name)
    proposal=s.preview(doc,doc.site_context['bundle_id'],doc.site_context['target_id'],reg['front_edge'],reg['source_points'],reg['target_points_sjtsk'],reg['vertical_offset_bpv_m'],reg.get('ground_anchor'))
    expected=json.loads((root/'scene.json').read_text());matches=b.stamp(proposal['scene'])==b.stamp(expected)
    if not matches:raise ValueError('Přepočet okolí se neshoduje se snapshotem.')
    (output/'scene.json').write_text(json.dumps(proposal['scene'],ensure_ascii=False))
    report=dict(geometry_matches=matches,verified_files=len(manifest),neighbors=expected['neighbors'],canopy_candidates=expected['canopy_patches'],north_deg=reg['north_deg'],rmse_m=reg['rmse_m'])
    (output/'report.json').write_text(json.dumps(report,indent=2));return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--bundle',required=True);p.add_argument('--output',required=True);args=p.parse_args()
    print(json.dumps(replay(args.bundle,args.output),indent=2))
