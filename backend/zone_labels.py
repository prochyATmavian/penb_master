"""Presentation references for thermal zones, independent of physical geometry."""
import re
from shapely.geometry import Polygon


def codes(doc):
    registry=dict((doc.zoning or {}).get('zone_codes',{}))
    imported=(doc.zoning or {}).get('kind')=='gbxml-room-reconciliation-1'
    def valid(c):return imported and c in ('PS','P') or bool(re.fullmatch(r'Z[0-9]{2,}',c)) and int(c[1:])>=1 and c==f'Z{int(c[1:]):02d}'
    if any(not valid(c) for c in registry.values()) or len(set(registry.values()))!=len(registry):
        raise ValueError('Registr označení zón obsahuje neplatné nebo opakované kódy.')
    next_number=max([int(c[1:]) for c in registry.values() if c.startswith('Z')],default=0)+1
    # The full base list, never the visible floor or current result ordering,
    # anchors references. Keep inactive codes reserved for reversible merges.
    base=(doc.zoning or {}).get('base_zones') or []
    ids=[r['id'] for r in base]+[r.id for r in doc.thermal_zones or []]
    for zone_id in ids:
        if zone_id not in registry:
            registry[zone_id]=f'Z{next_number:02d}';next_number+=1
    return registry


def labels(doc):
    registry=codes(doc);result=[]
    composites={g['zone_id']:g for g in (doc.zoning or {}).get('composite_zones',[])}
    base={r['id']:r for r in (doc.zoning or {}).get('base_zones',[])}
    for room in doc.thermal_zones or []:
        # A centroid can fall outside a concave room or inside a courtyard.
        p=Polygon(room.polygon,room.holes).representative_point()
        match=re.search(r' · místnost ([0-9]+) · úroveň -?[0-9]+$',room.name)
        caption=room.name.split(' · ')[0]+' · místnost '+match[1] if match else room.name
        result.append(dict(zone_id=room.id,code=registry[room.id],name=room.name,caption=caption,
                           story=room.story,point=[p.x,p.y,room.elevation+.06]))
        if room.id in composites:
            parts=[]
            for zone_id in composites[room.id]['member_ids']:
                cell=base[zone_id];anchor=Polygon(cell['polygon'],cell.get('holes',[])).representative_point()
                parts.append(dict(source_zone_id=zone_id,point=[anchor.x,anchor.y,cell['elevation']+.06],elevation=cell['elevation'],height=cell['height']))
            result[-1]['parts']=parts;result[-1]['point']=parts[0]['point']
    return result


def resolve(doc,reference):
    active={r.id for r in doc.thermal_zones or []}
    if reference in active:return reference
    if (doc.zoning or {}).get('kind')=='gbxml-room-reconciliation-1':
        found=next((i for i,c in codes(doc).items() if c==reference.upper() and i in active),None)
        if found:return found
    match=re.fullmatch(r'z\s*0*([0-9]+)',reference.strip(),re.IGNORECASE)
    code=f'Z{int(match[1]):02d}' if match else None
    found=next((i for i,c in codes(doc).items() if c==code and i in active),None)
    if found:return found
    raise ValueError(f'Zóna {reference!r} není v aktuálním členění. Načtěte čerstvé názvy a kódy přes get_thermal_zoning.')
