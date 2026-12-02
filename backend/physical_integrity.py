"""Independent coverage checks on the SAVED physical meshes, not mass prisms.

Scope: calibrated document models. Checks the source block envelopes, every
declared partition's actual span and required top faces. It cannot read omitted source
walls from a PDF and never certifies source completeness or survey accuracy.
"""
import numpy as np
import copy,hashlib,json,threading
from collections import OrderedDict
from shapely.geometry import Polygon,box
from shapely.ops import unary_union

PLANE_TOLERANCE_M=.03  # thin aperture leaves straddle their wall's trace plane
EDGE_TOLERANCE_M=.002  # numeric triangulation / millimetre zoning quantization
WALL_AREA_TOLERANCE_M2=.02
ROOF_AREA_TOLERANCE_M2=.005


def triangles(parts,kinds):
    arrays=[]
    for p in parts:
        if p['kind'] not in kinds or p.get('details',{}).get('visual_only'):continue
        v=np.asarray(p['vertices'],float);f=np.asarray(p['faces'],int)
        if f.size:arrays.append(v[f])
    return np.concatenate(arrays) if arrays else np.empty((0,3,3))


def projected_union(tris):
    shapes=[]
    for t in tris:
        p=Polygon(t)
        if p.is_valid and p.area>1e-10:shapes.append(p)
    return unary_union(shapes)


_cache=OrderedDict()
_cache_lock=threading.RLock()


def assess(doc):
    """Cache by actual mesh/cell/source content, never just a revision/hash label."""
    if (doc.reconstruction or {}).get('method')!='document-building':
        return _assess(doc)
    payload=doc.model_dump(mode='json',include={'building','reconstruction','rooms','thermal_zones','zoning','evidence'})
    key=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    with _cache_lock:
        if key not in _cache:
            _cache[key]=_assess(doc)
            if len(_cache)>8:_cache.popitem(last=False)
        _cache.move_to_end(key)
        return copy.deepcopy(_cache[key])


def _assess(doc):
    if (doc.reconstruction or {}).get('method')!='document-building':
        return dict(applicable=False,passed=None,scope='Pouze dokumentové modely; ostatní cesty tato kontrola neověřuje.',issues=[])
    from .document_building import Recipe,prepare,exposed_block_tops,status,points,partition_height,aperture_profile
    issues=[];building=doc.building or {};parts=building.get('parts',[])
    result=dict(applicable=True,passed=False,version='saved-physical-assembly-1',issues=issues,
        scope='Nezávislá kontrola uložených fyzických trojúhelníků vůči zdrojovým blokům, skutečným rozsahům jednotlivých příček a exponovaným horním plochám; není to kontrola úplnosti původního půdorysu ani důkaz uzavření všech vnitřních vzduchových prostorů.',
        tolerances=dict(plane_m=PLANE_TOLERANCE_M,edge_m=EDGE_TOLERANCE_M,wall_area_m2=WALL_AREA_TOLERANCE_M2,roof_area_m2=ROOF_AREA_TOLERANCE_M2),
        zone_checks=[],roof_checks=[],floor_checks=[],partition_checks=[])
    if not parts:
        issues.append(dict(code='physical_model_missing',element_id=None,message='Chybí uložený fyzický model; analytické objemy jej nenahrazují.'));return result
    if not status(doc)['building_current']:
        issues.append(dict(code='physical_model_stale',element_id=None,message='Fyzický model neodpovídá aktuálnímu receptu nebo zdrojům.'));return result
    try:
        recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);sheets,polys=prepare(doc,recipe)
    except (ValueError,KeyError) as exc:
        issues.append(dict(code='physical_source_conflict',element_id=None,message=str(exc)));return result
    actual_ids={p['id'] for p in parts if p['vertices'] and p['faces']}
    expected_ids={o.id for b in [*recipe.blocks,*recipe.partitions] for o in b.openings}|{r.id for r in recipe.rooflights}
    for p in recipe.partitions:
        b=next(b for b in recipe.blocks if b.id==p.block_id)
        a,c=np.asarray(points(p.trace,sheets));length=np.linalg.norm(c-a);height=partition_height(p,b)
        base=b.elevation+p.bottom_m
        cuts=unary_union([aperture_profile(o,base)
                          for o in p.openings if o.representation=='aperture'])
        required=box(0,base,float(length),base+height).difference(cuts) if p.material_present else Polygon()
        if p.material_present and required.area>WALL_AREA_TOLERANCE_M2:expected_ids.add(p.id)
        # Check saved triangles independently from the compiler's span metadata.
        # A correct ID alone cannot prove that a raised/short wall has the right Z.
        actual=next((part for part in parts if part['id']==p.id),None)
        cover=Polygon();normal_ok=True
        if actual and actual['vertices'] and actual['faces']:
            vv=np.asarray(actual['vertices'],float);axis=(c-a)/length;normal=np.array([-axis[1],axis[0]])
            depth=(vv[:,:2]-a)@normal
            normal_ok=bool(depth.min()>=-EDGE_TOLERANCE_M and depth.max()<=p.thickness_m+EDGE_TOLERANCE_M)
            station=(vv[:,:2]-a)@axis
            local=np.column_stack([station,vv[:,2]])
            cover=projected_union(local[np.asarray(actual['faces'],int)])
        missing=required.difference(cover.buffer(EDGE_TOLERANCE_M)).area
        excess=cover.difference(required.buffer(EDGE_TOLERANCE_M)).area
        aperture_checks=[]
        for o in p.openings:
            pane=next((part for part in parts if part['id']==o.id),None)
            if not pane or not pane['vertices']:continue  # missing IDs are reported below
            vertices=np.asarray(pane['vertices'],float);axis=(c-a)/length
            station=(vertices[:,:2]-a)@axis
            expected=[o.offset,o.offset+o.width,base+o.sill,base+o.sill+o.height]
            actual_bounds=[float(station.min()),float(station.max()),float(vertices[:,2].min()),float(vertices[:,2].max())]
            matches=bool(np.max(np.abs(np.subtract(actual_bounds,expected)))<=EDGE_TOLERANCE_M)
            aperture_checks.append(dict(opening_id=o.id,expected_station_z_bounds=expected,
                                        actual_station_z_bounds=actual_bounds,matches=matches))
            if not matches:
                issues.append(dict(code='physical_partition_aperture_span_conflict',element_id=o.id,
                    message=f'{o.id}: uložená výplň nesouhlasí s polohou a výškou relativně základně svého segmentu.'))
        result['partition_checks'].append(dict(partition_id=p.id,base_elevation_m=base,top_elevation_m=base+height,
            expected_material_area_m2=required.area,actual_projected_area_m2=cover.area,
            missing_area_m2=missing,excess_area_m2=excess,normal_position_valid=normal_ok,apertures=aperture_checks))
        if missing>WALL_AREA_TOLERANCE_M2 or excess>WALL_AREA_TOLERANCE_M2 or not normal_ok:
            issues.append(dict(code='physical_partition_span_conflict',element_id=p.id,
                message=f'{p.id}: uložená fyzická síť neodpovídá doloženému svislému rozsahu příčky (chybí {missing:.3f} m², přebývá {excess:.3f} m²).'))
    for s in recipe.stairs:
        expected_ids.update(s.id+f'-flight-{i+1}' for i in range(len(s.flights)))
        expected_ids.update(s.id+f'-landing-{i+1}' for i in range(len(s.landings)))
    for id in sorted(expected_ids-actual_ids):
        issues.append(dict(code='physical_element_missing',element_id=id,message='Prvek je v doloženém receptu, ale chybí jeho fyzická síť: '+id))
    wall_tris=triangles(parts,{'facade','partition','door','window'})
    # Physical source blocks and each actual partition span are authoritative.
    # Analytical gross measurement planes can pass through ceiling packages;
    # they must not demand a fictitious full-height physical partition there.
    # All partition bodies (including full-height ones) are checked above.
    # Analytical cells have their own reciprocal/closed-shell audit.
    cells=[r.model_dump() for r in doc.rooms]
    for cell in cells:
        failures=[]
        for ring in [cell['polygon'],*cell.get('holes',[])]:
            for i,a in enumerate(ring):
                b=ring[(i+1)%len(ring)];a=np.asarray(a);axis=np.asarray(b)-a;length=np.linalg.norm(axis)
                if length<.001:continue
                axis/=length;normal=np.array([-axis[1],axis[0]])
                xy=wall_tris[:,:,:2]-a;dist=xy@normal
                mask=(np.max(np.abs(dist),axis=1)<=PLANE_TOLERANCE_M) if len(wall_tris) else []
                selected=wall_tris[mask]
                if len(selected):
                    local=(selected[:,:,:2]-a)@axis
                    candidates=np.stack([local,selected[:,:,2]],axis=2)
                    raw_cover=projected_union(candidates)
                    cover=raw_cover.buffer(EDGE_TOLERANCE_M)
                else:raw_cover=cover=Polygon()
                required=box(0,cell['elevation'],float(length),cell['elevation']+cell['height'])
                opened=[]
                for interface in recipe.open_interfaces:
                    if (cell.get('source_room_id') or cell['id']) not in interface.block_ids:continue
                    q=np.asarray(points(interface.trace,sheets));distance=(q-a)@normal
                    if np.max(np.abs(distance))>EDGE_TOLERANCE_M:continue
                    start,end=sorted((q-a)@axis)
                    region=box(float(start),interface.elevation,float(end),interface.elevation+interface.height).intersection(required)
                    if region.area:opened.append(region)
                # An open contact must be declared explicitly with its source
                # and Z range. It never causes an inferred or fabricated wall.
                required=required.difference(unary_union(opened))
                blocked=unary_union(opened).buffer(-EDGE_TOLERANCE_M).intersection(raw_cover).area
                if blocked>WALL_AREA_TOLERANCE_M2:
                    issues.append(dict(code='physical_open_interface_blocked',element_id=cell['id'],message=f'{cell["name"]}: doložený otevřený styk blokuje {blocked:.2f} m² fyzické konstrukce.'))
                missing=required.difference(cover)
                if missing.area>WALL_AREA_TOLERANCE_M2:
                    failures.append(dict(edge=i,points=[a.tolist(),list(b)],uncovered_area_m2=round(missing.area,6)))
        area=sum(f['uncovered_area_m2'] for f in failures)
        result['zone_checks'].append(dict(zone_id=cell['id'],name=cell['name'],uncovered_wall_area_m2=round(area,6),gaps=failures))
        if failures:issues.append(dict(code='physical_wall_gap',element_id=cell['id'],message=f'{cell["name"]}: {area:.2f} m² hranic buněk nemá odpovídající fyzickou stěnu nebo výplň. Uzavřený analytický objem nestačí.'))
    tops=exposed_block_tops(recipe,polys)
    for b in recipe.blocks:
        holes=unary_union([Polygon(points(s.upper_opening,sheets)) for s in recipe.stairs if not s.external and s.upper_block_id==b.id])
        required=polys[b.id].difference(holes) if b.floor_present else Polygon()
        candidates=[]
        for p in parts:
            if p['kind']!='slab' or p.get('details',{}).get('visual_only'):continue
            v=np.asarray(p['vertices'],float)
            if v[:,2].min()>b.elevation+EDGE_TOLERANCE_M or v[:,2].max()<b.elevation-EDGE_TOLERANCE_M:continue
            candidates.extend(v[np.asarray(p['faces'],int)][:,:,:2])
        cover=projected_union(candidates)
        missing=required.difference(cover.buffer(EDGE_TOLERANCE_M))
        unexpected=cover.intersection(polys[b.id]).area if not b.floor_present else 0.
        result['floor_checks'].append(dict(block_id=b.id,required_area_m2=round(required.area,6),uncovered_area_m2=round(missing.area,6),unexpected_air_floor_area_m2=round(unexpected,6)))
        if missing.area>ROOF_AREA_TOLERANCE_M2:issues.append(dict(code='physical_floor_gap',element_id=b.id,message=f'{b.name}: {missing.area:.2f} m² požadované podlahy nemá fyzickou desku.'))
        if unexpected>ROOF_AREA_TOLERANCE_M2:issues.append(dict(code='unexpected_air_floor',element_id=b.id,message=f'{b.name}: vzduchový objem bez podlahy obsahuje {unexpected:.2f} m² fyzické desky.'))
    for b in recipe.blocks:
        required=tops[b.id]
        external_cuts=unary_union([Polygon(points(s.upper_opening,sheets)) for s in recipe.stairs if s.external and s.upper_block_id==b.id])
        required=required.difference(external_cuts)
        if required.area<1e-7:continue
        top=b.elevation+b.height;candidates=[]
        for p in parts:
            if p['kind'] not in ('roof','window') or p.get('details',{}).get('visual_only'):continue
            v=np.asarray(p['vertices'],float)
            rise=b.roof_rise_m if b.roof_kind=='gable' else 0.
            if v[:,2].min()<top-.02 or v[:,2].min()>top+rise+EDGE_TOLERANCE_M:continue
            candidates.extend(v[np.asarray(p['faces'],int)][:,:,:2])
        cover=projected_union(candidates).buffer(EDGE_TOLERANCE_M)
        missing=required.difference(cover)
        result['roof_checks'].append(dict(block_id=b.id,required_area_m2=round(required.area,6),uncovered_area_m2=round(missing.area,6),external_stair_cut_area_m2=round(tops[b.id].intersection(external_cuts).area,6)))
        if missing.area>ROOF_AREA_TOLERANCE_M2:
            issues.append(dict(code='physical_roof_gap',element_id=b.id,message=f'{b.name}: {missing.area:.2f} m² exponovaného horního povrchu nemá fyzické zastřešení.'))
    try:
        from .roof_openings import compile as compile_rooflights
        result['analytical_rooflights']=compile_rooflights(doc)
    except ValueError as exc:
        issues.append(dict(code='analytical_rooflight_gap',element_id=None,message=str(exc)))
    # Planar coverage can hide a gap in wall depth. Probe actual saved
    # triangles independently on XYZ and across each declared partition body.
    from .physical_sealing import assess as assess_sealing
    from shapely import set_precision
    from shapely.affinity import affine_transform
    required_joints=[]
    for p in recipe.partitions:
        if not p.material_present:continue
        b=next(b for b in recipe.blocks if b.id==p.block_id)
        aa,cc=np.asarray(points(p.trace,sheets));direction=cc-aa;length=float(np.linalg.norm(direction));direction/=length
        # The fixed-axis depth contract covers orthogonal source walls.
        # Other orientations still receive the XYZ exterior flood and the
        # local wall-span checks above.
        if min(abs(direction[0]),abs(direction[1]))>1e-8:continue
        depth_axis=0 if abs(direction[0])<1e-8 else 1
        along=1-depth_axis;normal=np.asarray([-direction[1],direction[0]])
        base=b.elevation+p.bottom_m;height=partition_height(p,b)
        profile=set_precision(box(0,base,length,base+height).difference(unary_union([aperture_profile(o,base) for o in p.openings if o.representation=='aperture'])),.000001)
        profile=set_precision(affine_transform(profile,[float(direction[along]),0,0,1,float(aa[along]),0]),.000001)
        regions=[profile] if profile.geom_type=='Polygon' else list(getattr(profile,'geoms',[]))
        for j,region in enumerate(regions):
            if region.is_empty or region.area<1e-10:continue
            required_joints.append(dict(id=p.id+'-material-'+str(j),axis=depth_axis,
                positions_m=[float(aa[depth_axis]+normal[depth_axis]*p.thickness_m*f) for f in [.1,.5,.9]],
                required_profile=dict(points=list(region.exterior.coords),holes=[list(h.coords) for h in region.interiors])))
    sealing=assess_sealing(doc,expected_joints=required_joints)
    result['sealing']=sealing
    issues.extend(sealing['issues'])
    result['passed']=not issues
    return result


def gate(doc):
    """Mandatory backend check; source review and physical assembly stay separate."""
    physical=assess(doc)
    from .source_data import assess as assess_data
    transfer=assess_data(doc)
    from .material_audit import assess as assess_materials
    materials=assess_materials(doc)
    if not physical['applicable']:return dict(project_id=doc.id,revision=doc.revision,physical=physical,source_data=transfer,materials=materials,can_claim_verified_reconstruction=False)
    from .document_building import Recipe,references
    from .drawing_stairs import audit
    from .reconstruction_review import signature,source_hashes
    recipe=Recipe.model_validate(doc.reconstruction['document_recipe']['parameters']);source_audit=audit(recipe)
    saved=(doc.reconstruction or {}).get('evidence_review') or {}
    current=bool(saved and saved['geometry_signature']==signature(doc) and saved['source_hashes']==source_hashes(doc))
    inspected={(p['asset_id'],p['page']) for p in saved.get('inspected_pages',[])}
    missing_pages=[dict(asset_id=s.asset_id,page=s.page) for s in recipe.sheets if (s.asset_id,s.page) not in inspected]
    uncertain=[i for i in saved.get('items',[]) if i['affects'] in ('geometry','both') and i['status'] in ('missing','conflict','estimated')]
    recipe_estimates={json.dumps(r.model_dump(),sort_keys=True) for r in references(recipe) if r.basis in ('inferred','assumed')}
    complete=bool(current and source_audit['complete'] and not missing_pages and not uncertain and not recipe_estimates and transfer['ready'])
    return dict(project_id=doc.id,revision=doc.revision,contract_version=2,physical=physical,source_data=transfer,materials=materials,
        source_review=dict(current=current,complete=complete,missing_inspected_pages=missing_pages,
            drawing_issues=source_audit['issues'],uncertain_geometry_items=uncertain,recipe_estimates_count=len(recipe_estimates)),
        can_claim_verified_reconstruction=bool(physical['passed'] and complete and materials['complete']),
        exact_source_match_automatically_verified=False,
        draft_save_allowed=True,approval_and_calculation_require_physical_pass=True,
        meaning='Drafts and uncertainty exports remain possible. Physical failures block main validation, approval and calculation. Tests/replay do not prove source completeness; exact 1:1 agreement needs independent source review.')
