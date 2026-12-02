"""Read-only calibrated source overlays and physical boundary checks.

A geometric cell edge is not a wall. Shared mass boundaries are removed by the
compiler and need source-backed partitions; an uncovered edge is a finding,
never permission to invent a wall. No automatic plan recognition or approval.
"""
import base64,html,math
import numpy as np
from shapely.geometry import Polygon,LineString,Point
from shapely.ops import unary_union


def lines(geometry):
    if geometry.is_empty:return []
    if geometry.geom_type=='LineString':return [geometry]
    return [g for part in getattr(geometry,'geoms',[]) for g in lines(part)]


def wall_footprints(recipe,polys,z):
    """One-sided wall thickness and real perimeter returns, per compiler axes."""
    from .document_building import points,partition_height
    sheets={s.id:s for s in recipe.sheets};active={b.id for b in recipe.blocks if b.elevation<z<b.elevation+b.height};regions=[]
    blocks={b.id:b for b in recipe.blocks}
    for b in recipe.blocks:
        if b.id not in active:continue
        ring=list(polys[b.id].exterior.coords)
        cuts=unary_union([polys[o.id].boundary for o in recipe.blocks if o.id!=b.id and o.id in active])
        for a,c in zip(ring,ring[1:]):
            for line in lines(LineString([a,c]).difference(cuts)):
                regions.append(line.buffer(b.wall_thickness_m,single_sided=True,cap_style=2))
    for p in recipe.partitions:
        if not p.material_present or p.block_id not in active:continue
        block=blocks[p.block_id];base=block.elevation+p.bottom_m
        if base<z<base+partition_height(p,block):
            regions.append(LineString(points(p.trace,sheets)).buffer(p.thickness_m,single_sided=True,cap_style=2))
    return unary_union(regions)


def contacts(recipe,polys):
    from .document_building import points
    sheets={s.id:s for s in recipe.sheets};result=[]
    for i,b in enumerate(recipe.blocks):
        for other in recipe.blocks[i+1:]:
            if min(b.elevation+b.height,other.elevation+other.height)<=max(b.elevation,other.elevation):continue
            shared=polys[b.id].boundary.intersection(polys[other.id].boundary)
            if shared.length<.001:continue
            low=max(b.elevation,other.elevation);high=min(b.elevation+b.height,other.elevation+other.height)
            walls=wall_footprints(recipe,polys,(low+high)/2).buffer(.002)
            opened=unary_union([LineString(points(p.trace,sheets)).buffer(.002) for p in recipe.open_interfaces
                if set(p.block_ids)=={b.id,other.id} and p.elevation<=low+.002 and p.elevation+p.height>=high-.002])
            missing=shared.difference(walls.union(opened))
            result.append(dict(block_ids=[b.id,other.id],length_m=shared.length,
                uncovered_length_m=missing.length,gaps=[list(g.coords) for g in lines(missing)]))
    return result


def boundary_coverage(doc,recipe,polys):
    from .document_building import points
    from .zone_labels import codes
    sheets={s.id:s for s in recipe.sheets};registry=codes(doc);result=[];footprints={}
    # Keep cross-floor source cells separate: a 2D union is not their 3D boundary.
    cells=(doc.zoning or {}).get('base_zones') or [r.model_dump() for r in doc.thermal_zones or []]
    for cell in cells:
        block=next((b for b in recipe.blocks if b.id==cell.get('source_room_id')),None)
        if not block:continue
        z=cell['elevation']+cell['height']/2
        opened=[LineString(points(p.trace,sheets)) for p in recipe.open_interfaces if block.id in p.block_ids and p.elevation<=z<=p.elevation+p.height]
        if z not in footprints:footprints[z]=wall_footprints(recipe,polys,z)
        walls=unary_union([footprints[z],*opened])
        boundary=Polygon(cell['polygon'],cell.get('holes',[])).boundary
        missing=boundary.difference(walls.buffer(.01))
        result.append(dict(zone_id=cell['id'],code=registry.get(cell['id']),name=cell['name'],story=cell['story'],
            sheet_id=block.trace.sheet_id,sample_elevation_m=z,perimeter_m=boundary.length,uncovered_length_m=missing.length,
            gaps=[list(g.coords) for g in lines(missing)]))
    return result


def image_points(xy,sheet):
    """Inverse of document_building.points, retaining the full-page aspect."""
    theta=math.radians(sheet.rotation_deg)
    rotation=np.array([[math.cos(theta),math.sin(theta)],[-math.sin(theta),math.cos(theta)]])
    scale=sheet.length_m/np.linalg.norm((np.array(sheet.anchor[1])-sheet.anchor[0])*sheet.image_size)
    return ((np.asarray(xy)@rotation.T)/[scale,-scale]+np.asarray(sheet.origin)*sheet.image_size).tolist()


def comparison(doc,sheet_id):
    from .document_building import Recipe,prepare
    recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets,polys=prepare(doc,recipe)
    if sheet_id not in sheets:raise ValueError('Neznámý list půdorysu.')
    s=sheets[sheet_id]
    return dict(project_id=doc.id,revision=doc.revision,sheet_id=s.id,asset_id=s.asset_id,page=s.page,
        source_sha256=next(e['sha256'] for e in doc.evidence if e['id']==s.asset_id),image_size=s.image_size,
        scale='Stejná kalibrace zdrojového listu a modelu; žádné samostatné přizpůsobení jednotlivých místností.',
        scope='Překryv přepsaných linií a zón nad originálem; kontrola hran v polovině výšky zóny. Není to automatická kontrola všech čar PDF ani test 3D vzduchotěsnosti.',
        partitions=sum(p.material_present and p.trace.sheet_id==s.id for p in recipe.partitions),
        zones=[r for r in boundary_coverage(doc,recipe,polys) if r['sheet_id']==s.id],shared_contacts=contacts(recipe,polys))


def svg(doc,sheet_id,source_image):
    from .document_building import Recipe,prepare,points,partition_height
    from .zone_labels import codes
    recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets,polys=prepare(doc,recipe);s=sheets[sheet_id]
    w,h=s.image_size;esc=html.escape
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}">',
         f'<title>{esc(doc.name)} · revize {doc.revision} · list {s.page}</title>',
         f'<image width="{w}" height="{h}" href="data:image/jpeg;base64,{base64.b64encode(source_image).decode()}"/>']
    def path(xy,color,width=1,closed=False,fill='none',title=''):
        q=image_points(xy,s);d='M '+' L '.join(f'{x:.4f},{y:.4f}' for x,y in q)+(' Z' if closed else '')
        out.append(f'<path d="{d}" fill="{fill}" stroke="{color}" stroke-width="{width}"><title>{esc(title)}</title></path>')
    registry=codes(doc);cells=(doc.zoning or {}).get('base_zones') or [r.model_dump() for r in doc.thermal_zones or []]
    block_ids={b.id for b in recipe.blocks if b.trace.sheet_id==s.id}
    for cell in cells:
        if cell.get('source_room_id') not in block_ids:continue
        path(cell['polygon'],'#199672',.6,True,'#7adab01a',cell['name'])
        p=Polygon(cell['polygon'],cell.get('holes',[])).representative_point();x,y=image_points([p.coords[0]],s)[0]
        out.append(f'<text x="{x:.4f}" y="{y:.4f}" font-size="5" fill="#06714f">{esc(registry.get(cell["id"],""))}</text>')
    for b in recipe.blocks:
        if b.trace.sheet_id==s.id:path(points(b.trace,sheets),'#2982c5',1,True,title=b.name)
    for p in recipe.partitions:
        if p.trace.sheet_id!=s.id:continue
        title=p.id if p.material_present else p.id+' · otvor bez neprůhledného hostitele'
        block=next(b for b in recipe.blocks if b.id==p.block_id);height=partition_height(p,block)
        if p.bottom_m != 0 or height != block.height:
            base=block.elevation+p.bottom_m
            title+=f' · částečný svislý rozsah Z {base:g}–{base+height:g} m; není celopodlažní bariéra'
        path(points(p.trace,sheets),'#df3030' if p.material_present else '#b06c0e',1,title=title)
    for row in boundary_coverage(doc,recipe,polys):
        if row['sheet_id']==s.id:
            for gap in row['gaps']:path(gap,'#e99000',2,title=f'{row["code"]}: hrana bez doložené fyzické stěny / ověřit otevřený prostor')
    out.append('</svg>');return ''.join(out)
