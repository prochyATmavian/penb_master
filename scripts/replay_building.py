"""Offline reconstruction replay from an extracted, hashed RE:BUILD bundle."""
import argparse,hashlib,importlib.metadata,json,sys
from pathlib import Path


def replay(bundle,output):
    root=Path(bundle).resolve();output=Path(output).resolve();manifest=json.loads((root/'manifest.json').read_text())
    # Verify source code as well as input data before importing the bundled compiler.
    for name,expected in manifest['files'].items():
        p=(root/name).resolve()
        if not p.is_relative_to(root):raise ValueError('Manifest obsahuje nepovolenou cestu.')
        if hashlib.sha256(p.read_bytes()).hexdigest()!=expected:raise ValueError('Neshoda hashe: '+name)
    versions={name:importlib.metadata.version(name) for name in manifest['dependencies']}
    sys.path.insert(0,str(root))
    import shapely
    from backend import store,building_completion as completion
    from backend.models import Document
    from backend.replay import shape_signature,verify_raw_roomplan,verify_thermal_zoning,verify_thermal_roof,verify_document_openings
    if versions!=manifest['dependencies'] or shapely.geos_version_string!=manifest['geos']:
        raise ValueError('Pro přesné opakování použijte zaznamenané verze knihoven a GEOS.')
    store.DATA=root/'data';doc=Document.model_validate_json((root/'snapshot.json').read_text())
    raw_pipeline=verify_raw_roomplan(doc)
    if raw_pipeline!=manifest['raw_pipeline']:raise ValueError('Importní a registrační kroky nesouhlasí s manifestem.')
    zoning_pipeline=verify_thermal_zoning(doc)
    if 'zoning_pipeline' in manifest and zoning_pipeline!=manifest['zoning_pipeline']:raise ValueError('Rozdělení podle příček nesouhlasí s manifestem.')
    roof_pipeline=verify_thermal_roof(doc)
    if 'roof_pipeline' in manifest and roof_pipeline!=manifest['roof_pipeline']:raise ValueError('Střecha ze scanu nesouhlasí s manifestem.')
    # Compare the JSON contract: geometry coordinates may be tuples in memory,
    # whereas the hashed manifest necessarily stores them as JSON arrays.
    opening_pipeline=json.loads(json.dumps(verify_document_openings(doc),allow_nan=False))
    if 'opening_pipeline' in manifest and opening_pipeline!=manifest['opening_pipeline']:raise ValueError('Analytické otvory nebo přiřazení konstrukcí nesouhlasí s manifestem.')
    result=completion.build(doc);signature=shape_signature(result)
    if signature!=manifest['geometry_sha256']:raise ValueError('Zopakovaná geometrie neodpovídá manifestu.')
    output.mkdir(parents=True,exist_ok=True);doc.building=result
    completion.write_obj(result,output/'building.obj');completion.write_ifc(doc,output/'building.ifc')
    (output/'building.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    if zoning_pipeline['available']:
        (output/'thermal-zones.json').write_text(json.dumps(dict(zones=[r.model_dump(mode='json') for r in doc.thermal_zones],report=doc.zoning),ensure_ascii=False,indent=2))
    if roof_pipeline['available']:(output/'thermal-roof.json').write_text(json.dumps(doc.thermal_roof,ensure_ascii=False,indent=2))
    (output/'analytical-openings.json').write_text(json.dumps(opening_pipeline,ensure_ascii=False,indent=2))
    report=dict(project_id=doc.id,revision=doc.revision,geometry_sha256=signature,geometry_matches=True,analytical_openings_match=opening_pipeline.get('available',False),physical_aperture_records_match=opening_pipeline.get('physical_apertures_available',opening_pipeline.get('available',False)),analytical_status=opening_pipeline.get('analytical_status','available' if opening_pipeline.get('available') else 'not_applicable'),verified_files=len(manifest['files']),
                raw_pipeline=raw_pipeline,zoning_pipeline=zoning_pipeline,roof_pipeline=roof_pipeline,compiler_seconds=result['compiler_seconds'],parts=len(result['parts']),energy_ready=result['energy_ready'],warnings=result['warnings'])
    (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2));return report


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--bundle',required=True);p.add_argument('--output',required=True);args=p.parse_args()
    print(json.dumps(replay(args.bundle,args.output),ensure_ascii=False,indent=2))
