"""Audit readable stair detections without turning bounding boxes into steps."""
import json
import math
import numpy as np
from . import store,building_completion
from . import glb_stairs
from .models import Model
from pydantic import Field


class Request(Model):
    revision:int
    stairs:list[glb_stairs.Stair]=Field(max_length=20)
    preview_sha256:str|None=None


def schema(doc):
    from .geometry import thermal_rooms
    return dict(project_id=doc.id,revision=doc.revision,schema=Request.model_json_schema(),glb=glb_stairs.detect(doc),levels=glb_stairs.levels(thermal_rooms(doc)),saved=(doc.zoning or {}).get('parameters',{}).get('stairs',[]),method='Preview/apply regenerate the saved registered-scan thermal recipe; originals and manual merge groups remain preserved.',limitations=['Geometry candidates are not confirmed stair identity.','An estimated straight flight requires an explicit shape source, endpoints, width, riser count and uncertainty.','A display slab opening does not establish an analytical air connection; thermal verification remains required.'])


def preview(doc,request):
    from . import scan_thermal,zone_editing,thermal_zoning,scan_assembly
    from .models import Document,Room
    from .geometry import validate
    if (doc.zoning or {}).get('kind')!=scan_thermal.VERSION:raise ValueError('Nejdříve vytvořte společné stavební a tepelné zóny ze sestavy GLB.')
    parameters={**doc.zoning['parameters'],'stairs':[s.model_dump(mode='json') for s in request.stairs]}
    result=scan_thermal.preview(doc,scan_thermal.Request(revision=request.revision,**parameters));draft=Document.model_validate(result['preview_document'])
    if doc.zoning.get('merge_groups')!=draft.zoning.get('merge_groups'):
        base=[Room.model_validate(r) for r in draft.zoning.get('base_zones',result['zones'])]
        draft=zone_editing.compose(draft,base,doc.zoning.get('merge_groups',[]))
    result.update(preview_document=draft.model_dump(mode='json'),zones=[r.model_dump(mode='json') for r in draft.thermal_zones],report=draft.zoning,validation=validate(draft))
    result['preview_sha256']=scan_assembly.stamp(dict(compiled_preview=result['preview_sha256'],zones=result['zones'],groups=draft.zoning.get('merge_groups',[])))
    return result


def analyse(doc):
    if (doc.reconstruction or {}).get('method')=='document-building':
        from .document_building import Recipe,prepare
        from .drawing_stairs import compile as compile_stairs
        recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets,polys=prepare(doc,recipe)
        _,_,connections=compile_stairs(recipe,sheets,polys)
        ls=glb_stairs.levels(doc.rooms)
        ordinary={b.story for b in recipe.blocks if b.vertical_access=='ordinary'}
        required=[level for level in ls if level['story'] in ordinary]
        missing=[dict(lower_story=a['story'],upper_story=b['story'],status='missing') for a,b in zip(required,required[1:]) if not any(c['lower_story']==a['story'] and c['upper_story']==b['story'] for c in connections)]
        maintenance=[dict(block_id=b.id,story=b.story,reference=b.access_reference.model_dump(mode='json'),
            note='Source-bound maintenance access; exact route/openings remain unverified, no ordinary stair or air hole inferred.')
            for b in recipe.blocks if b.vertical_access=='maintenance_only']
        from .document_circulation import audit as circulation_audit
        thermal=circulation_audit(doc)
        return dict(project_id=doc.id,revision=doc.revision,source_kind='calibrated-drawings',detected_count=len(connections),detections=[],connections=[],levels=ls,
            missing_connections=missing,glb=dict(sources=[],candidates=[]),vertical_circulation=dict(connections=connections,missing_connections=missing,maintenance_access=maintenance,thermal_ready=not missing and not thermal['issues'],thermal_audit=thermal),
            message='Schodiště z prohlédnutých půdorysů: poloha, tvar a samostatně citované výškové kóty mají zdroj. Přesné stupně, tloušťky a nezaměřený rozsah otvorů zůstávají odhady. Analytickou návaznost ověřuje samostatná kontrola; proudění není měřené. Nejde o RoomPlan detekci.')
    source=next((e for e in doc.evidence if e['kind']=='roomplan' and e['id'] in (doc.reconstruction or {}).get('source_ids',[])),None)
    raw=json.loads((store.DATA/'evidence'/doc.id/source['id']/source['filename']).read_text()) if source else {}
    items=raw.get('rooms') or ([raw] if raw else [])
    detections=[]
    for detected in building_completion.source_stairs(doc):
        d=dict(detected);width,height,depth=map(float,d['dimensions']);flags=[]
        if 'low' in (d['confidence'] or {}):flags.append('Nízká jistota detekce ve zdrojovém scanu.')
        usable=width>=.25 and height>=.15 and depth>=.15
        if not usable:flags.append('Příliš tenká nebo malá detekce pro odvození schodišťového ramene.')
        axis=np.asarray(d['axis'],float);axis/=np.linalg.norm(axis);normal=np.array([-axis[1],axis[0]])
        center=np.asarray(d['center'][:2]);footprint=[(center+axis*a*depth/2+normal*b*width/2).tolist() for a,b in [(-1,-1),(1,-1),(1,1),(-1,1)]]
        detections.append({**d,'usable_box':usable,'flags':flags,'footprint':footprint,'z_min':d['center'][2]-height/2,'z_max':d['center'][2]+height/2,
                           'geometry_kind':'oriented-bounding-box','individual_steps_available':False})
    levels=sorted({(r.story,round(r.elevation,3)):r for r in doc.rooms}.values(),key=lambda r:r.elevation);connections=[]
    for lower,upper in zip(levels,levels[1:]):
        candidates=[d for d in detections if d['room_id']==lower.id and d['usable_box']]
        main=max(candidates,key=lambda d:('high' in (d['confidence'] or {}),d['dimensions'][1]*d['dimensions'][2])) if candidates else None
        turns=[]
        if main:
            for d in candidates:
                if d is main:continue
                a=np.asarray(main['axis']);b=np.asarray(d['axis']);angle=math.degrees(math.acos(float(np.clip(abs(a@b)/(np.linalg.norm(a)*np.linalg.norm(b)),0,1))))
                if angle>=30:turns.append(dict(identifier=d['identifier'],angle_deg=round(angle,2),low_confidence='low' in (d['confidence'] or {})))
        rise=upper.elevation-lower.elevation
        coverage=max(0,min(upper.elevation,main['z_max'])-max(lower.elevation,main['z_min']))/rise if main else 0
        modeled=next((p for p in (doc.building or {}).get('parts',[]) if p['id']==f'stair-{lower.id}-{upper.id}'),None)
        connections.append(dict(lower_room_id=lower.id,upper_room_id=upper.id,lower_story=lower.story,upper_story=upper.story,rise_m=rise,
                                main_detection_id=main['identifier'] if main else None,box_height_coverage=coverage,possible_turns=turns,
                                shape_from_scan='unresolved',modeled_shape='straight' if modeled else None,
                                modeled_provenance=modeled.get('provenance') if modeled else None,
                                note='Natočené detekce mohou naznačovat zatáčení; neprokazují návaznost ramen ani kosé stupně.' if turns else 'Obalový kvádr neurčuje celý průběh, nástup, výstup ani jednotlivé stupně.'))
    result=dict(project_id=doc.id,revision=doc.revision,source_id=source['id'] if source else None,source_sha256=source['sha256'] if source else None,
                detections=detections,connections=connections,detected_count=len(detections),
                high_confidence_count=sum('high' in (d['confidence'] or {}) for d in detections),
                encoded_core_models=sum(bool(item.get('coreModel')) for item in items),encoded_core_model_decoded=False,
                individual_steps_available=False,automatic_full_stair_reconstruction=False,
                message='Čitelná RoomPlan data obsahují parametrické obalové kvádry. Zakódované coreModel bloky tento importér nedekóduje; jejich obsah se nevydává za chybějící ani za přečtený mesh. Podrobný mesh nebo půdorys může doplnit chybějící tvar.')
    from .geometry import thermal_rooms
    result['levels']=glb_stairs.levels(thermal_rooms(doc));result['glb']=glb_stairs.detect(doc)
    result['vertical_circulation']=(doc.zoning or {}).get('vertical_circulation')
    if result['glb']['sources']:
        result['detected_count']+=len(result['glb']['candidates'])
        result['message']='GLB analýza rozlišuje opakované stupně meshe, pojmenované obaly a vysoký prostor. Kandidát není potvrzené schodiště. Potvrzený tvar a odhadnuté rozměry zůstávají oddělené.'
    result['missing_connections']=((result['vertical_circulation'] or {}).get('missing_connections') if result['vertical_circulation'] else [dict(lower_story=a['story'],upper_story=b['story'],status='missing',note='Svislé propojení není v modelu doložené.') for a,b in zip(result['levels'],result['levels'][1:])])
    return result
