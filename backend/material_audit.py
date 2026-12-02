"""Read-only coverage of materials on actual 3D parts and source-only elements.

A material label, an assigned construction and a complete measured assembly
are separate claims. Defaults, colour and generic U values do not identify a
material. This check never fills missing data or approves an energy model.
"""
from collections import Counter,defaultdict
from . import construction_inputs
from .drawing_workspace import digest,geometry_hash
from .source_data import model_state

KINDS={'facade':'wall','wall':'wall','partition':'partition','slab':'floor_ceiling','roof':'roof','window':'window','door':'door','stair':'stair'}
LABELS={'wall':'Obvodové stěny','partition':'Vnitřní stěny','floor_ceiling':'Podlahy a stropy','roof':'Střechy','window':'Okna','door':'Dveře','stair':'Schodiště'}
PLACEHOLDERS={'','unknown','missing','neurčeno','neznámý','neznámé','nezjištěno','nedoloženo','materiál neurčen','unknown material','tbd'}

def known_name(value):return str(value or '').strip().casefold() not in PLACEHOLDERS

def assess(doc):
    from .building_presets import element_property_map,combine_properties
    preset_properties=element_property_map(doc) if doc.building_presets else {}
    ws=(doc.reconstruction or {}).get('drawing_workspace') or {}
    raw=doc.construction_inputs or {};features=ws.get('features',[])
    evidence={e['id']:e for e in doc.evidence};by_part=defaultdict(list)
    for f in features:
        for id_ in f.get('native_part_ids',[]):by_part[id_].append(f)
    ws_current=not ws or ws['geometry_sha256']==geometry_hash(doc)
    ws_sources_current=not any(evidence.get(id_,{}).get('sha256')!=sha for id_,sha in ws.get('source_hashes',{}).items())
    catalog_current=not raw or (raw['geometry_signature']==construction_inputs.geometry_signature(doc) and not any(evidence.get(id_,{}).get('sha256')!=sha for id_,sha in raw.get('source_hashes',{}).items()))
    current_state=model_state(doc);rows=[];excluded=[]
    for part in (doc.building or {}).get('parts',[]):
        if part['kind'] not in KINDS or part.get('details',{}).get('visual_only'):
            excluded.append(dict(part_id=part['id'],reason='Zdrojový nebo zobrazovací detail; není celý fyzický stavební prvek.'));continue
        candidates=[f for f in by_part[part['id']] if known_name(f.get('properties',{}).get('material'))]
        props=candidates[0]['properties'] if candidates else {};feature_ids=[f['id'] for f in by_part[part['id']]]
        status='missing';reason='K tomuto skutečnému dílu není přiřazený materiál.';material=props.get('material') or None
        props=combine_properties(props,preset_properties.get(part['id']))
        material=props.get('material') or material
        refs=props.get('source_refs',[]);basis=props.get('basis','unknown');assignment=props.get('assignment_basis','unknown');state=props.get('state','unknown')
        detail=props.get('detail_level','classification');layers=props.get('layers',[])
        catalog_id=(raw.get('assignments',{}).get(part['id']) or {}).get('construction_id')
        catalog=raw.get('types',{}).get(catalog_id)
        if not candidates and catalog and catalog.get('layers'):
            named=[l['name'] for l in catalog['layers'] if known_name(l.get('name'))]
            if named:
                material=' / '.join(named);refs=catalog.get('source_refs',[]);basis=catalog.get('u_basis','unknown');assignment=raw['assignments'][part['id']]['basis'];state=catalog['state'];layers=catalog['layers'];detail='partial_assembly'
        if material:
            valid_refs=bool(refs) and all(r.get('asset_id') in evidence and 1<=r.get('page',0)<=(evidence[r['asset_id']].get('pages') or 1) for r in refs)
            if props.get('additional',{}).get('Rozpor s předvolbou'):
                status='conflict';reason='Doložená vlastnost a předvolba se liší: '+props['additional']['Rozpor s předvolbou']
            elif len({digest(f['properties']) for f in candidates})>1:
                status='conflict';reason='Více prvků přiřazuje tomuto dílu rozdílné vlastnosti.'
            elif candidates and (not ws_current or not ws_sources_current) or not candidates and not catalog_current:
                status='stale';reason='Změnila se geometrie nebo podklad přiřazení.'
            elif state!=current_state:
                status='conflict' if state!='unknown' else 'unverified';reason='Stav materiálu není doložen pro modelovaný stav '+current_state+'.'
            elif basis=='estimated':
                status='estimated';reason='Materiál je pouze pracovní odhad.'
            elif basis=='documented' and not valid_refs:
                status='unverified';reason='Chybí platný odkaz na materiálový podklad.'
            elif assignment=='inferred':
                status='inferred';reason='Materiálový údaj existuje, přiřazení ke konkrétnímu dílu je odvozené.'
            elif basis=='manual' and props.get('source_note','').strip():
                status='manual';reason='Výslovné ruční zadání; nenahrazuje nezávislé zaměření.'
            elif basis=='documented' and assignment=='documented' and valid_refs:
                status='documented';reason='Materiál a konkrétní přiřazení mají zdrojový odkaz.'
            else:
                status='unverified';reason='Chybí původ materiálu, konkrétní zdroj nebo způsob přiřazení.'
        assembly=detail=='assembly' and bool(layers) and all(known_name(l.get('name')) and isinstance(l.get('thickness_m'),(float,int)) and l['thickness_m']>0 for l in layers)
        rows.append(dict(part_id=part['id'],name=part['name'],kind=KINDS[part['kind']],feature_ids=feature_ids,material=material,status=status,reason=reason,basis=basis,assignment_basis=assignment,state=state,source_refs=refs,source_note=props.get('source_note',catalog.get('note','') if catalog else ''),detail_level=detail,assembly_complete=assembly,layers=layers,catalog_id=catalog_id))
    counts=Counter(r['status'] for r in rows)
    accepted={'documented','manual'}
    groups=[dict(kind=k,label=label,total=sum(r['kind']==k for r in rows),described=sum(r['kind']==k and bool(r['material']) for r in rows),identified=sum(r['kind']==k and r['status'] in accepted for r in rows),missing=sum(r['kind']==k and r['status']=='missing' for r in rows),unresolved=sum(r['kind']==k and r['status'] not in accepted for r in rows)) for k,label in LABELS.items()]
    source_gaps=[dict(feature_id=f['id'],kind=f['kind'],view_id=f['view_id'],model_use=f.get('model_use'),reason='Celý otvor ještě není přenesený do 3D; není zahrnutý do úplnosti fyzických materiálů.') for f in features if f['kind'] in ('window','door') and f.get('model_use')!='applied']
    unmodeled=[dict(kind='roof',block_id=r['block_id'],reason='Nad odkrytou částí bloku chybí střešní těleso; nulový počet střešních dílů nedokládá materiál střechy.') for r in (doc.building or {}).get('drawing_audit',{}).get('roof_coverage',[]) if r.get('uncovered_area_m2',0)>.005]
    native_complete=bool(rows) and all(r['status'] in accepted for r in rows)
    complete=bool(native_complete and not source_gaps and not unmodeled)
    return dict(project_id=doc.id,revision=doc.revision,version=1,applicable=bool((doc.building or {}).get('parts')),model_state=current_state,complete=complete,verified_material_assignments_complete=complete,native_parts_materials_complete=native_complete,identified=sum(r['status'] in accepted for r in rows),total=len(rows),counts=dict(counts),groups=groups,parts=rows,unresolved_parts=[r['part_id'] for r in rows if r['status'] not in accepted],source_only_openings=source_gaps,unmodeled_construction_gaps=unmodeled,excluded_visual_parts=excluded,workspace_current=ws_current and ws_sources_current,assembly_complete=bool(rows) and not unmodeled and all(r['assembly_complete'] for r in rows if r['kind'] not in ('window','door')),energy_inputs_applied=False,meaning='Kontrola materiálů skutečných dílů a neprovedených zdrojových prvků. Obecné označení, úplná skladba, geometrie, přiřazení a výpočetní vstupy jsou samostatné údaje. Chybějící materiály ani odhady se nevyplňují automaticky; barva a samotné U materiál nedokládají.')
