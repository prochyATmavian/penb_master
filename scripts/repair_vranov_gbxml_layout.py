"""User-corrected derivative of the Vranov gbXML, without editing source scans.

Constraints are the user's 17 Nov review, not an independent measured plan.
Room dimensions stay working values inferred from the existing shell/scans.
The stair solid itself is from the registered native preview/apply (r58).
"""
import copy
import json
import math
import shutil
import zipfile
from pathlib import Path

import numpy as np
from lxml import etree as E
from shapely.geometry import Polygon, box, LineString
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

from backend.models import Document, Room, Opening
from backend.geometry import wall_edges
from backend.energy_surfaces import compile_surfaces, enclosure, spatial_cells
from scripts import export_vranov_gbxml_rooms as exchange

ROOT=exchange.ROOT
OUT=exchange.OUT
WORK=exchange.EVIDENCE/'rooms-v5'
WEB=ROOT/'web/verification/vranov-gbxml-v5'


def main():
    WORK.mkdir(parents=True,exist_ok=True)
    source=exchange.EVIDENCE/'model-snapshot-r58.json'
    original=Document.model_validate_json(source.read_bytes())
    doc=original.model_copy(deep=True)
    zones=doc.thermal_zones
    ids={f'Z{i+1:02}':r.id for i,r in enumerate(zones)}
    original_by_code={f'Z{i+1:02}':r.model_copy(deep=True) for i,r in enumerate(zones)}
    # Outer-plane constraints: retain existing west/east source datums. The
    # centre-band internal ends are the public model's roof-band inner faces.
    front=-6.189;back=6.187
    centre=next(r for r in doc.rooms if r.id=='hz-central')
    ys=min(y for x,y in centre.polygon)+.3
    yn=max(y for x,y in centre.polygon)-.3
    low=min(y for x,y in original_by_code['Z01'].polygon)
    high=max(y for x,y in original_by_code['Z03'].polygon)
    corridor_left=-.858;corridor_right=1.336
    six_west=-4.794;six_north=.376
    wc5_depth=abs(-.908-(-2.465));wc8_depth=abs(2.353-1.514)
    shapes={
        'Z01':box(front,low,back,ys),
        'Z02':box(corridor_left,ys,corridor_right,yn),
        'Z03':box(front,yn,back,high),
        'Z06':box(six_west,ys,corridor_left,six_north),
        'Z05':box(4.864,ys,back,ys+wc5_depth),
        'Z08':box(4.880,yn-wc8_depth,back,yn),
    }
    shapes['Z04']=box(front,ys,corridor_left,yn).difference(shapes['Z06'])
    shapes['Z07']=box(corridor_right,ys,back,yn).difference(unary_union([shapes['Z05'],shapes['Z08']]))
    for code,p in shapes.items():
        assert p.geom_type=='Polygon' and p.is_valid and not p.interiors
        room=next(r for r in zones if r.id==ids[code])
        room.polygon=list(orient(p,sign=1).exterior.coords)[:-1]
        room.holes=[];room.openings=[];room.volume_override_m3=None
        room.notes=[*room.notes,
            'Dispozice opravena podle konkrétní uživatelské kontroly17.11.2026; společné roviny, průchody a totožnost dveří jsou zadání uživatele. Pracovní rozměry a kolmé hrany jsou odvozené z dosavadního modelu, nikoli nové zaměření.']
    zmap={code:next(r for r in zones if r.id==rid) for code,rid in ids.items()}
    # Z02 was an aggregate envelope of a low corridor plus a stray tall scan
    # strip. Its actual centre-band cell ended at the existing upper floor.
    zmap['Z02'].height=3.35

    # All footprints tile the existing internal rectangle exactly, with no
    # artificial strips, missing slivers, overlapping rooms or hidden islands.
    actual=unary_union(list(shapes.values()))
    assert actual.symmetric_difference(box(front,low,back,high)).area<1e-8
    assert abs(sum(p.area for p in shapes.values())-actual.area)<1e-8

    door_receipt=[]
    def door(code,oid,x,y,width,height,source_ids,basis):
        r=zmap[code];p=np.array([x,y],float)
        found=[]
        for index,(a,b) in enumerate(wall_edges(r)):
            a,b=np.array(a),np.array(b);axis=(b-a)/np.linalg.norm(b-a)
            offset=float((p-a)@axis)-width/2
            if LineString([a,b]).distance(LineString([p,p]))<1e-6 and offset>=-1e-7 and offset+width<=np.linalg.norm(b-a)+1e-7:
                found.append((index,max(0,offset)))
        assert len(found)==1,(code,oid,p.tolist(),found)
        index,offset=found[0]
        r.openings.append(Opening(id=oid,kind='door',wall=index,offset=offset,width=width,height=height,sill=0))
        door_receipt.append(dict(id=oid,zone_id=r.id,code=code,center_xy=[x,y],width_m=width,height_m=height,source_opening_ids=source_ids,basis=basis))
    apertures={a['id']:a for a in original.building['apertures']}
    north=apertures['so-00b9ba04-door4']
    center_x=float(north['source_geometry']['center'][0])
    width=north['width'];height=north['height']
    door('Z03','so-00b9ba04-door4',center_x,yn,width,height,
         ['so-00b9ba04-door4','so-76eb5a24-door3'],'one physical door, identity explicitly confirmed by user; width/height from scan')
    door('Z01','review-door-z01-z04',center_x,ys,width,height,
         ['so-00b9ba04-door4'],'existence and aligned position confirmed by user; working dimensions copied from the opposite door, not measured')
    for code,oid,x in [('Z06','so-00b9ba04-door1',corridor_left),('Z04','so-00b9ba04-door2',corridor_left),('Z02','so-00b9ba04-door0',corridor_right)]:
        a=apertures[oid];y=float(a['source_geometry']['center'][1])
        door(code,oid,x,y,a['width'],a['height'],[oid],'existing scan side door retained on the common corrected partition plane')
    for code in ['Z05','Z08']:
        p=shapes[code];x,y0,x1,y1=p.bounds
        door(code,'review-door-'+code.lower()+'-z07',x,(y0+y1)/2,.7,2.,[],
             'existence confirmed by user; position on west partition to Z07 and clear size0.70x2.00 m are explicit working estimates')

    # User-confirmed open links remain separate labelled spaces with virtual
    # Air boundaries, never a newly invented opaque wall or a huge fake door.
    links=[('Z01','Z02',[[corridor_left,ys],[corridor_right,ys]],'Průchod Z01–Z02 bez stěny a dveří'),
           ('Z02','Z03',[[corridor_left,yn],[corridor_right,yn]],'Průchod Z02–Z03 bez stěny a dveří'),
           ('Z04','Z06',[[six_west,ys],[six_west,six_north]],'Odstraněná západní stěna Z06 proti vstupu – potvrzeno uživatelem')]
    virtual=[dict(id='review-air-'+a+'-'+b,points=p,zone_ids=[ids[a],ids[b]],status='air',note=note) for a,b,p,note in links]

    # Native source stair already moved through MCP at r58. Extend just its
    # well above the low hall ceiling to the upper floor. No measured slab
    # thickness or general raising of all other rooms is invented.
    stair=copy.deepcopy(next(p for p in original.building['parts'] if p['kind']=='stair'))
    connection=original.zoning['vertical_circulation']['stair_openings'][0]
    stair_foot=Polygon(connection['polygon'])
    assert shapes['Z04'].covers(stair_foot)
    assert Polygon(zmap['Z12'].polygon).covers(stair_foot)
    main_cell=zmap['Z04'].model_copy(deep=True);main_cell.id='review-z04-lower'
    shaft=main_cell.model_copy(deep=True);shaft.id='review-z04-stairwell'
    shaft.polygon=list(orient(stair_foot,sign=1).exterior.coords)[:-1]
    shaft.openings=[];shaft.elevation=main_cell.height;shaft.height=3.35-shaft.elevation
    main_cell.height=round(main_cell.height,6)
    zmap['Z04'].height=3.35
    zmap['Z04'].volume_override_m3=shapes['Z04'].area*main_cell.height+stair_foot.area*shaft.height
    base=[c.model_copy(deep=True) for c in zones if c.id!=ids['Z04']]+[main_cell,shaft]
    doc.zoning={**doc.zoning,
        'base_zones':[c.model_dump(mode='json') for c in base],
        'merge_groups':[dict(id=ids['Z04'],member_ids=[main_cell.id,shaft.id],name=zmap['Z04'].name,reason='Dolní hala a výškový prostor nad pracovním schodištěm',preserve_level_parts=True,surface_export_version='prismatic-cells-1')],
        'composite_zones':[dict(zone_id=ids['Z04'],member_ids=[main_cell.id,shaft.id])],
        'virtual_boundaries':virtual,'base_virtual_boundaries':virtual,
        'internal_mass':[],'removed_internal_openings':[]}
    doc.reconstruction=copy.deepcopy(doc.reconstruction)
    correction=dict(version=1,source_revision=58,original_scan_source_cells=14,scope='user-corrected gbXML derivative; source scans preserved',
        native_stair_revision=58,
        constraints=[
            'Z02 connects Z01 and Z03 without walls or doors at either end.',
            'One Z03/Z04 door, combining the two scans of the same physical doorway.',
            'Z01/Z04 door has the same x station as the opposite Z03/Z04 door.',
            'West facade inner planes of Z01, Z03 and Z04 are collinear.',
            'East rear planes of Z01, Z03 and Z07 are collinear.',
            'Z05 and Z08 have doors from Z07.',
            'West wall between Z04 and Z06 is removed, explicitly confirmed by user.',
            'Existing straight stair is positioned inside Z04, source flight geometry from native r58.',
            'West is the garage-door facade; north is up in the plan and Z is vertical in gbXML.'],
        working_dimensions=dict(front_inner_x_m=front,rear_inner_x_m=back,core_south_y_m=ys,core_north_y_m=yn,
            rationale='West/east planes from retained scan datums; centre band from original exterior roof bands with the user-stated300 mm wall. Plane alignment and remaining doorway sizes are working reconstruction, not measured dimensions.'),
        doors=door_receipt,air_links=virtual,stair_air_cell_ids=[shaft.id],
        stair_dimensions_status='estimated, not surveyed',
        human_source={'date':'2026-11-17','garage_facade':'west','remove_z06_west_wall':True},
        source_scan_files_modified=False,complete_for_simulation=False)
    doc.reconstruction['room_corrections']=correction
    derived=WORK/'user-corrected-model-r58-v5.json'
    derived.write_text(doc.model_dump_json(indent=2))
    recipe=OUT/'opravy-dispozice-v5.json';recipe.write_text(json.dumps(correction,ensure_ascii=False,indent=2)+'\n')

    # Save actual native stair triangles (Z-up) plus north-rotated preview
    # triangles. gbXML has no semantic stair-solid node: don't disguise the
    # steps as exterior shading/energy surfaces.
    angle=math.radians(doc.site_context['registration']['rotation_deg'])
    rot=np.array([[math.cos(angle),-math.sin(angle)],[math.sin(angle),math.cos(angle)]])
    vv=np.array(stair['vertices']);vv[:,:2]=vv[:,:2]@rot.T
    stair['vertices']=vv.tolist();stair['owner_space_id']=ids['Z04']
    stair['upper_space_id']=ids['Z12']
    stair['coordinate_system']='East/North/Up, metres; same as gbXML v5'
    stair_json=OUT/'schodiste-v5.json';stair_json.write_text(json.dumps(stair,ensure_ascii=False,indent=2)+'\n')
    obj=OUT/'schodiste-v5.obj'
    obj.write_text('# Native r58 estimated stair; Z-up, East/North/Up, metres\no stair_Z04\n'+
        ''.join('v '+' '.join(f'{v:.8f}' for v in p)+'\n' for p in vv)+
        ''.join('f '+' '.join(str(int(i)+1) for i in f)+'\n' for f in stair['faces']))
    # Retain the already reconstructed physical exterior for the whole-house
    # preview. It is context, never additional overlapping analytical spaces.
    exterior_parts=[]
    for part in original.building['parts']:
        if part.get('details',{}).get('fusion_role') not in ['exterior','exterior-detail']:
            continue
        v=np.array(part['vertices'],dtype=float);v[:,:2]=v[:,:2]@rot.T
        exterior_parts.append(dict(id=part['id'],kind=part['kind'],color=part.get('color','#b8cec1'),vertices=v.tolist(),faces=part['faces']))
    exterior_json=OUT/'puvodni-vnejsi-plast-v5.json'
    exterior_json.write_text(json.dumps(dict(source_revision=58,role='visual_context_only',coordinate_system='East/North/Up, metres',parts=exterior_parts),ensure_ascii=False))

    compiled=compile_surfaces(doc);assert enclosure(doc,compiled)['closed']
    cells,_=spatial_cells(doc)
    for i,a in enumerate(cells):
        for b in cells[i+1:]:
            overlap_height=min(a.elevation+a.height,b.elevation+b.height)-max(a.elevation,b.elevation)
            assert overlap_height<=1e-7 or Polygon(a.polygon,a.holes).intersection(Polygon(b.polygon,b.holes)).area*overlap_height<1e-7,(a.id,b.id)
    # Independent topology acceptance against *compiled shared surfaces*.
    audit=[]
    for a,b,points,note in links:
        requested_line=LineString(points)
        matches=[f for f in compiled['walls'] if f['room']==ids[a] and f['adjacent'] and
                 next(p for p in compiled['walls'] if p['id']==f['adjacent'])['room']==ids[b] and
                 requested_line.buffer(1e-7).covers(LineString([f['a'],f['b']]))]
        assert matches and all(f['air_boundary'] and not f['openings'] for f in matches),(a,b)
        audit.append(dict(test=note,passed=True,shared_area_m2=sum(np.linalg.norm(exchange.vector_area(np.array(f['vertices']))) for f in matches)))
    for a,b,oid in [('Z03','Z04','so-00b9ba04-door4'),('Z01','Z04','review-door-z01-z04'),('Z05','Z07','review-door-z05-z07'),('Z08','Z07','review-door-z08-z07')]:
        matches=[f for f in compiled['walls'] if f['room']==ids[a] and f['adjacent'] and any(s==oid for s in f['opening_sources'].values())]
        assert matches and all(next(p for p in compiled['walls'] if p['id']==f['adjacent'])['room']==ids[b] for f in matches),(a,b,oid)
        audit.append(dict(test=a+'/'+b+' – one shared door',passed=True,opening_id=oid))
    assert all(o.id!='so-76eb5a24-door3' for r in zones for o in r.openings)
    assert all(abs(shapes[c].bounds[0]-front)<1e-9 for c in ['Z01','Z03','Z04'])
    assert all(abs(shapes[c].bounds[2]-back)<1e-9 for c in ['Z01','Z03','Z07'])
    top_audit=OUT/'dispozice-kontrola-v5.json'
    top_audit.write_text(json.dumps(dict(checks=audit,footprint_tiles_without_overlaps_or_gaps=True,
        no_overlapping_room_air_volumes=True,common_west_plane=True,common_east_plane=True,stair_inside_Z04=True,
        source_stair_upper_opening_over_Z12=True,door_pair_same_x=True,source_scan_files_unchanged=True),ensure_ascii=False,indent=2)+'\n')
    exchange.main(source_path=derived,output_stem='hasicska-zbrojnice-vranov-opravene-mistnosti-v5',web_path=WEB,
        support_files=[recipe,top_audit,stair_json,obj,exterior_json])
    written=E.parse(str(OUT/'hasicska-zbrojnice-vranov-opravene-mistnosti-v5.gbxml'))
    door_checks=[]
    for d in door_receipt:
        ops=written.xpath('//g:Opening[g:CADObjectId=$id]',namespaces=exchange.N,id=d['id'])
        area=sum(float(np.linalg.norm(exchange.vector_area(exchange.points(o)))) for o in ops)
        assert abs(area-d['width_m']*d['height_m'])<1e-6,(d['id'],area)
        assert all(o.getparent().get('surfaceType')=='InteriorWall' and len(o.getparent().findall('g:AdjacentSpaceId',namespaces=exchange.N))==2 for o in ops)
        door_checks.append(dict(id=d['id'],area_m2=area,one_canonical_doorway=True))
    assert not written.xpath('//g:Opening[g:CADObjectId="so-76eb5a24-door3"]',namespaces=exchange.N)
    azimuths=[]
    for s in written.xpath('//g:Surface[@surfaceType="ExteriorWall"][g:Opening]',namespaces=exchange.N):
        if any(o.get('openingType')=='NonSlidingDoor' for o in s.findall('g:Opening',namespaces=exchange.N)):
            n=exchange.norm(exchange.points(s));az=math.degrees(math.atan2(n[0],n[1]))%360
            assert abs(az-270)<.5
            azimuths.append(az)
    check=OUT/'dvere-orientace-kontrola-v5.json'
    check.write_text(json.dumps(dict(doors=door_checks,west_facade_azimuths_deg=azimuths,duplicate_Z03_Z04_removed=True),ensure_ascii=False,indent=2)+'\n')
    archive=OUT/'hasicska-zbrojnice-vranov-opravene-mistnosti-v5.zip'
    with zipfile.ZipFile(archive,'a',compression=zipfile.ZIP_DEFLATED) as z:
        z.write(check,check.name)
    shutil.copyfile(check,WEB/check.name);shutil.copyfile(archive,WEB/'hasicka-vranov-v5.zip')
    print('Topology acceptance:',len(audit),'checks passed; west and east facade planes aligned.')


if __name__=='__main__':
    main()
