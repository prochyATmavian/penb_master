import * as THREE from 'three';

export function importedZoneClipRange(owners,lookup){
  return {low:Math.min(...owners.map(id=>lookup.get(id).elevation)),
    high:Math.max(...owners.map(id=>lookup.get(id).elevation+lookup.get(id).height))};
}

const contactTolerance=3e-6;
const vectors=part=>part.vertices.map(p=>new THREE.Vector3(...p));
const bounds=part=>new THREE.Box3().setFromPoints(vectors(part));
function pointOnMesh(point,part){
  const v=vectors(part),nearest=new THREE.Vector3();
  return part.faces.some(f=>new THREE.Triangle(...f.map(i=>v[i])).closestPointToPoint(point,nearest)
    .distanceToSquared(point)<contactTolerance**2);
}
function meshesTouch(a,b){
  return bounds(a).expandByScalar(contactTolerance).intersectsBox(bounds(b))&&
    (vectors(a).some(p=>pointOnMesh(p,b))||vectors(b).some(p=>pointOnMesh(p,a)));
}

function clipFacadeBand(part,normal,station,far,low,high){
  // Crop the saved facade triangles, rather than manufacture a connector or
  // change the storey cut of the whole front (including its upper windows).
  const original=vectors(part),vertices=[],faces=[];
  const planes=[p=>normal.dot(p)-station,p=>far-normal.dot(p),p=>p.z-low,p=>high-p.z];
  for(const face of part.faces){
    let polygon=face.map(i=>original[i]);
    for(const distance of planes){
      const next=[];
      for(let i=0;i<polygon.length;i++){
        const a=polygon[i],b=polygon[(i+1)%polygon.length],da=distance(a),db=distance(b);
        if(da>=-1e-9)next.push(a);
        if((da<0&&db>0)||(da>0&&db<0))next.push(a.clone().lerp(b,da/(da-db)));
      }
      polygon=next;if(polygon.length<3)break;
    }
    for(let i=1;i+1<polygon.length;i++){
      const q=[polygon[0],polygon[i],polygon[i+1]];
      if(new THREE.Triangle(...q).getArea()<1e-10)continue;
      faces.push(q.map(p=>{vertices.push(p.toArray());return vertices.length-1;}));
    }
  }
  if(!faces.length||Math.max(...vertices.map(p=>p[2]))-Math.min(...vertices.map(p=>p[2]))<contactTolerance)return null;
  return {...part,vertices,faces};
}

function facadeJointContext(entries,lookup){
  const facades=entries.filter(({part})=>part.kind==='facade'&&part.details?.gbxml_reference_exterior);
  const walls=entries.filter(({part})=>part.kind==='partition'),context=[],seen=new Set();
  for(const base of facades){
    const clip=importedZoneClipRange(base.owners,lookup),source=base.part;
    for(const neighbour of facades){
      if(source.id===neighbour.part.id||base.owners.some(id=>neighbour.owners.includes(id)))continue;
      const adjacentClip=importedZoneClipRange(neighbour.owners,lookup);
      if(adjacentClip.high<=clip.high+contactTolerance||!meshesTouch(source,neighbour.part))continue;
      for(const {part:wall} of walls){
        if(!wall.room_ids?.some(id=>neighbour.owners.includes(id))||
          !wall.room_ids.some(id=>source.room_ids?.includes(id)))continue;
        const wv=vectors(wall),wb=bounds(wall),high=Math.min(wb.max.z,adjacentClip.high,bounds(source).max.z);
        if(high<=clip.high+contactTolerance||!wv.some(p=>p.z>=clip.high-contactTolerance&&pointOnMesh(p,source)))continue;
        const normal=new THREE.Vector3();
        for(const f of wall.faces){new THREE.Triangle(...f.map(i=>wv[i])).getNormal(normal);if(normal.lengthSq()>.9)break;}
        if(Math.abs(normal.z)>1e-6)continue;
        let station=normal.dot(wv[0]),nv=vectors(neighbour.part).map(p=>normal.dot(p));
        if(Math.max(...nv)<station+contactTolerance){normal.negate();station=-station;nv=nv.map(n=>-n);}
        if(Math.min(...nv)<station-contactTolerance)continue;
        const far=Math.max(...vectors(source).map(p=>normal.dot(p)));
        if(far<=station+contactTolerance)continue;
        const key=[source.id,...normal.toArray().map(n=>n.toFixed(6)),station.toFixed(6),clip.high.toFixed(6),high.toFixed(6)].join('|');
        if(seen.has(key))continue;
        const cropped=clipFacadeBand(source,normal,station,far,clip.high,high);if(!cropped)continue;
        seen.add(key);context.push({part:{...cropped,details:{...source.details,cutaway_context:true,
          cutaway_contact_wall_id:wall.id,cutaway_neighbour_id:neighbour.part.id}},owners:base.owners,
          clipBounds:{low:clip.high,high}});
      }
    }
  }
  return context;
}

// Both orbit and first-person inspection consume the same saved room meshes.
// Filtering changes visibility only; source coordinates and exports stay intact.
export function importedZoneParts(doc,{roof=false,walk=false}={}){
  const imported=doc.zoning.gbxml_geometry,lookup=new Map(doc.rooms.map(r=>[r.id,r]));
  const openings=new Map(imported.openings.map(o=>[o.id,o]));
  const closed=roof||walk;
  const entries=[...imported.display_parts,...imported.exterior_parts].flatMap(part=>{
    const opening=openings.get(part.details?.canonical_opening_id);
    const owners=(opening?.space_ids||part.room_ids||[]).filter(id=>lookup.has(id));
    if(!owners.length||part.details?.visual_only||part.kind==='slab')return [];
    if(walk&&(part.kind==='door'||part.details?.glazed_door||
      opening?.kind==='door'&&part.details?.fusion_role==='exterior-detail'&&!part.id.endsWith('-frame')))return [];
    if(!closed){
      if(['roof','ceiling'].includes(part.kind))return [];
      if(part.kind==='floor'&&owners.every(id=>lookup.get(id).thermal_role==='unconditioned')&&
        doc.rooms.some(r=>r.story<Math.min(...owners.map(id=>lookup.get(id).story))))return [];
      if(part.kind==='facade'&&part.details?.gbxml_reference_exterior){
        let total=0,horizontal=0;
        for(const face of part.faces){
          const [a,b,c]=face.map(i=>new THREE.Vector3(...part.vertices[i]));
          const normal=b.sub(a).cross(c.sub(a));total+=normal.length();horizontal+=Math.abs(normal.z);
        }
        // Older source roof liners may carry the generic facade classification.
        if(total&&horizontal/total>.5)return [];
      }
    }
    return [{part,owners}];
  });
  const filtered=doc.building_view?.reference_story!==undefined&&doc.building_view.reference_story!=='all';
  return filtered&&!walk?[...entries,...facadeJointContext(entries,lookup)]:entries;
}
