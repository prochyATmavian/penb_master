"""Portable replay of a reviewed reconstruction, without another AI inference."""
import hashlib
import importlib.metadata
import json
import platform
import zipfile
from pathlib import Path
import shapely
from . import store,building_completion as completion

SOURCES=['backend/__init__.py','backend/models.py','backend/store.py','backend/geometry.py','backend/roomplan.py','backend/scan_repair.py','backend/building_completion.py','backend/thermal_zoning.py','backend/zone_editing.py','backend/zone_labels.py','backend/roof_geometry.py','backend/plan_stairs.py','backend/plan_repair.py','backend/thermal_boundaries.py','backend/replay.py','backend/document_building.py','backend/reconstruction_review.py','backend/environment.py','scripts/replay_building.py']
SOURCES += ['backend/public_sources.py','backend/public_geodata.py','backend/energy_surfaces.py','backend/thermal_mesh.py']
SOURCES += ['backend/scan_assembly.py','backend/scan_thermal.py','backend/glb_structure.py','backend/glb_stairs.py','backend/building_fusion.py','backend/site_context.py']
SOURCES += ['backend/model_diagnostics.py','backend/model_feedback.py']
SOURCES += ['backend/drawing_stairs.py','backend/drawing_comparison.py']
SOURCES += ['backend/drawing_workspace.py','backend/material_audit.py']
SOURCES += ['backend/physical_integrity.py']
SOURCES += ['backend/physical_sealing.py']
SOURCES += ['backend/photo_evidence.py']
SOURCES += ['backend/data_collection.py','backend/intake_flow.py']
# IFC property resolution and snapshot validation retain the same preset catalogue.
SOURCES += ['backend/building_presets.py','backend/building_preset_catalogue.py','backend/model_review.py','backend/penb_profiles.py','backend/penb_climate.py','backend/penb_normative.py']
SOURCES += ['validation/penb/mpo-2022/ENB2023-profily.xlsx','validation/penb/mpo-2022/ENB2023-kalendar_profily.xlsx']
SOURCES += ['backend/source_data.py','backend/penb_input_coverage.py']
SOURCES += ['backend/construction_inputs.py','backend/construction_check.py']
SOURCES += ['backend/roof_openings.py','backend/document_openings.py']
SOURCES += ['backend/document_circulation.py','backend/zone_conditions.py']
SOURCES += ['backend/ground_slab.py']
# site_context is imported by document_openings even without a map snapshot.
SOURCES += ['scripts/fetch_cuzk_context.py']


def shape_signature(building):
    return completion.stamp({k:v for k,v in building.items() if k not in {'compiler_seconds','source_revision'}})


def verify_raw_roomplan(doc):
    source=next((e for e in doc.evidence if e['kind']=='roomplan' and e['id'] in (doc.reconstruction or {}).get('source_ids',[])),None)
    if not source:return dict(available=False,reason='No RoomPlan source; structural replay starts from the saved geometry snapshot.')
    from .geometry import import_roomplan
    from .scan_repair import preview
    raw=json.loads((store.DATA/'evidence'/doc.id/source['id']/source['filename']).read_text())
    rooms,report=import_roomplan(raw,True);draft=doc.model_copy(deep=True);draft.rooms=rooms
    draft.reconstruction={**doc.reconstruction,'roomplan_report':report,'scan_repair_history':[]}
    for room in draft.rooms:room.source_ids=[source['id']]
    steps=[]
    for h in doc.reconstruction.get('scan_repair_history',[]):
        if h.get('assumption')!='Storeys share approximately the same external outline, confirmed by user':
            raise ValueError('Historie neobsahuje zaznamenaný souhlas s předpokladem společného obrysu.')
        draft=type(doc).model_validate(preview(draft,h['reference_room_id'],True)['preview_document'])
        steps.append(dict(reference_room_id=h['reference_room_id'],same_outline=True))
    same=completion.room_snapshot(draft)==completion.room_snapshot(doc)
    if not same:raise ValueError('Import a zarovnání neobnovily uloženou geometrii; chybí zaznamenání dalších úprav.')
    return dict(available=True,source_id=source['id'],roomplan_import_matches=True,registration_steps=steps,aligned_geometry_matches=True)


def verify_thermal_zoning(doc):
    if doc.thermal_zones is None:return dict(available=False)
    from . import thermal_zoning
    if not thermal_zoning.current(doc):raise ValueError('Nejprve přegenerujte rozdělení podle aktuálních příček.')
    if doc.zoning.get('kind')=='registered-scan-thermal-1':
        from . import scan_thermal,zone_editing
        from .models import Room,Document
        result=scan_thermal.preview(doc,scan_thermal.Request(revision=doc.revision,**doc.zoning['parameters']))
        rebuilt=Document.model_validate(result['preview_document'])
        if shape_signature(rebuilt.building)!=shape_signature(doc.building):raise ValueError('Stavební stěny nebo společné otvory neodpovídají opakovanému převodu scanů.')
        if doc.zoning.get('merge_groups')!=rebuilt.zoning.get('merge_groups'):
            base=[Room.model_validate(r) for r in rebuilt.zoning.get('base_zones',result['zones'])]
            rebuilt=zone_editing.compose(rebuilt,base,doc.zoning.get('merge_groups',[]))
        expected=thermal_zoning.stamp([r.model_dump(mode='json') for r in doc.thermal_zones]);actual=thermal_zoning.stamp([r.model_dump(mode='json') for r in rebuilt.thermal_zones])
        if expected!=actual:raise ValueError('Zóny nebo jejich sloučení neodpovídají původním scanům a uloženému receptu.')
        return dict(available=True,zones=len(doc.thermal_zones),geometry_sha256=expected,geometry_matches=True,canonical_openings=len(doc.zoning['canonical_openings']),physical_geometry_matches=True)
    if doc.plan_repair:
        from .plan_repair import rebuild_zones
        result=dict(zones=[r.model_dump(mode='json') for r in rebuild_zones(doc,doc.plan_repair['parameters'])[0].thermal_zones])
    else:result=thermal_zoning.preview(doc,**doc.zoning['parameters'])
    if doc.zoning.get('merge_groups'):
        from .zone_editing import compose
        from .models import Room
        result['zones']=[r.model_dump(mode='json') for r in compose(doc,[Room.model_validate(r) for r in result['zones']],doc.zoning['merge_groups']).thermal_zones]
    expected=thermal_zoning.stamp([r.model_dump(mode='json') for r in doc.thermal_zones])
    actual=thermal_zoning.stamp(result['zones'])
    if expected!=actual:raise ValueError('Zóny neodpovídají uloženým parametrům rozdělení; individuální úpravy vyžadují samostatný záznam.')
    return dict(available=True,zones=len(doc.thermal_zones),geometry_sha256=expected,geometry_matches=True)


def verify_thermal_roof(doc):
    if not doc.thermal_roof:return dict(available=False)
    from . import roof_geometry
    actual=roof_geometry.fit(doc);expected={k:v for k,v in doc.thermal_roof.items() if k not in {'zone_meshes','attic_boundary'}}
    actual.pop('attic_boundary')
    if roof_geometry.stamp(actual)!=roof_geometry.stamp(expected):raise ValueError('Profil střechy neodpovídá uloženému scanu.')
    return dict(available=True,profile_sha256=roof_geometry.stamp(expected),profile_matches=True)


def verify_document_openings(doc):
    if not (doc.reconstruction or {}).get('document_recipe'):return dict(available=False)
    from .document_openings import audit,opening_records
    try:r=audit(doc)
    except ValueError as exc:
        # A source-incomplete structural draft must remain reproducible even
        # when aggregate blocks cannot form reciprocal analytical surfaces.
        # Never waive a failed check on an already assigned thermal topology.
        if doc.thermal_zones is not None:raise
        from .document_building import Recipe
        physical={p['id']:p for p in (doc.building or {}).get('parts',[])}
        records=opening_records(Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']))
        apertures=[]
        for id_,record in records.items():
            part=physical.get(id_);vertices=(part or {}).get('vertices',[])
            apertures.append(dict(record=record,physical_part_present=bool(vertices),
                physical_kind=(part or {}).get('kind'),
                physical_z_range_m=[min(v[2] for v in vertices),max(v[2] for v in vertices)] if vertices else None))
        return dict(available=False,physical_apertures_available=True,physical_apertures=apertures,
            analytical_status='blocked',analytical_error=str(exc),scope='structural_draft_replay',
            meaning='Replays saved physical geometry and aperture records. Analytical reciprocity is blocked; no thermal approval or source-completeness claim.',not_a_simulation=True)
    from .construction_inputs import conversion,opaque_material,DOOR_REFERENCE
    conversions={}
    for key,c in (doc.construction_inputs or {}).get('types',{}).items():
        if c.get('u_conversion')==DOOR_REFERENCE['id'] and key in r['construction_consumption']['used_types']:
            group,material=opaque_material(c,doc.settings)
            conversions[key]=dict(**conversion(c),material_group=group,material=material)
    from .document_circulation import audit as circulation_audit
    return dict(available=True,document_stair_connections=circulation_audit(doc),opaque_door_conversions=conversions,rooflight_count=len(r['rooflights']['lights']),
        rooflight_subsurfaces=len(r['rooflights']['openings']),projected_rooflight_area_m2=r['rooflights']['projected_area_m2'],
        facade_openings=r['facade_openings'],rooflights=r['rooflights'],construction_consumption=r['construction_consumption'],
        enclosure=r['geometry_enclosure'],apertures=r['apertures'],not_a_simulation=True)


def export_bundle(doc,path):
    if not completion.status(doc)['building_current']:raise ValueError('Nejprve sestavte aktuální stavební návrh.')
    if shape_signature(completion.build(doc))!=shape_signature(doc.building):raise ValueError('Generátor se změnil; přegenerujte stavební návrh před exportem replikace.')
    raw_pipeline=verify_raw_roomplan(doc);zoning_pipeline=verify_thermal_zoning(doc);roof_pipeline=verify_thermal_roof(doc);opening_pipeline=verify_document_openings(doc)
    files={}
    def add(name,data):files[name]=data
    add('snapshot.json',doc.model_dump_json(indent=2).encode())
    from .material_audit import assess as material_assess
    add('material-audit.json',json.dumps(material_assess(doc),ensure_ascii=False,indent=2).encode())
    if (doc.reconstruction or {}).get('drawing_workspace'):
        add('drawing-workspace.json',json.dumps(doc.reconstruction['drawing_workspace'],ensure_ascii=False,indent=2).encode())
    add('analytical-openings.json',json.dumps(opening_pipeline,ensure_ascii=False,indent=2).encode())
    from .reconstruction_review import report as evidence_report
    add('reconstruction-report.json',json.dumps(evidence_report(doc),ensure_ascii=False,indent=2).encode())
    from .source_data import assess as source_data_report
    add('source-data.json',json.dumps(source_data_report(doc),ensure_ascii=False,indent=2).encode())
    from .model_diagnostics import state as diagnostics_state
    add('model-diagnostics.json',json.dumps(diagnostics_state(doc),ensure_ascii=False,indent=2).encode())
    from .public_sources import state as coverage_state
    add('source-coverage.json',json.dumps(coverage_state(doc),ensure_ascii=False,indent=2).encode())
    from .environment import state as environment_state
    add('environment-assessment.json',json.dumps(environment_state(doc),ensure_ascii=False,indent=2).encode())
    for filename in SOURCES:add(filename,(store.ROOT/filename).read_bytes())
    for e in doc.evidence:
        if e.get('generated'):continue
        source=store.DATA/'evidence'/doc.id/e['id']/e['filename'];data=source.read_bytes()
        if hashlib.sha256(data).hexdigest()!=e['sha256']:raise ValueError('Originální podklad neodpovídá uloženému hashi.')
        add('data/evidence/'+doc.id+'/'+e['id']+'/'+e['filename'],data)
        processed=source.parent/'processing.jpg'
        if e.get('processing_image') and processed.exists():
            raw=processed.read_bytes()
            if hashlib.sha256(raw).hexdigest()!=e['processing_image']['sha256']:raise ValueError('Zpracovaná fotografie má odlišný hash.')
            add('data/evidence/'+doc.id+'/'+e['id']+'/processing.jpg',raw)
    dependencies=['numpy','shapely','pydantic','ifcopenshell','scipy','httpx','pyproj','Pillow','openpyxl']
    public=(doc.reconstruction or {}).get('public_geodata')
    if public or doc.site_context:
        from . import site_context
        source,meta,_=site_context.bundle(public['request']['bundle_id'] if public else doc.site_context['bundle_id'],verify=True)
        for filename in [*meta['files_sha256'],'manifest.json']:
            add('data/map-context/'+source.name+'/'+filename,(source/filename).read_bytes())
        for filename in ['backend/site_context.py','scripts/fetch_cuzk_context.py']:
            add(filename,(store.ROOT/filename).read_bytes())
    versions={name:importlib.metadata.version(name) for name in dependencies}
    add('requirements-replay.txt',''.join(f'{name}=={version}\n' for name,version in versions.items()).encode())
    add('README.txt',('RE:BUILD – opakovatelné sestavení uloženého AI návrhu\n'
        'Balíček obsahuje soukromé fotografie a model této budovy.\n'
        'V rozbalené složce vytvořte Python virtualenv a nainstalujte requirements-replay.txt.\n'
        'Spusťte: python scripts/replay_building.py --bundle . --output reproduced\n'
        'Skript ověří hashe všech souborů, zopakuje import RoomPlan a zaznamenané zarovnání a porovná geometrii s manifestem.\n'
        'Nevyžaduje server, síťové volání ani nové AI posouzení; nemění živý projekt.\n'
        'Výstupy: building.json, building.obj, building.ifc, report.json; u rozdělených scanů také thermal-zones.json.\n'
        'Shodná geometrie neprokazuje přesnost budovy. Neověřené anotace a parametry zůstávají neověřené.\n'
        'IFC GUID jsou při novém exportu náhodné; binární shoda IFC není požadována.\n').encode())
    manifest=dict(version=1,project_id=doc.id,revision=doc.revision,created=store.now(),python=platform.python_version(),dependencies=versions,geos=shapely.geos_version_string,
                  raw_pipeline=raw_pipeline,zoning_pipeline=zoning_pipeline,roof_pipeline=roof_pipeline,opening_pipeline=opening_pipeline,geometry_sha256=shape_signature(doc.building),recipe_sha256=completion.stamp(doc.zoning['parameters'] if (doc.zoning or {}).get('kind')=='registered-scan-thermal-1' else doc.reconstruction.get('document_recipe') or doc.reconstruction['completion_recipe']),
                  ai_replay='Stored observations and landmarks; no new inference. Exact provider model version was not recorded in the original review.',
                  files={name:hashlib.sha256(data).hexdigest() for name,data in files.items()})
    with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for name,data in files.items():z.writestr(name,data)
        z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
    return manifest
