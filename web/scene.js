import {feedbackParts,toggleFeedbackPart} from './feedback-selection.js?v=2';
import * as THREE from 'three';
import { importedZoneParts,importedZoneClipRange } from './imported-zone-view.js?v=wall-junction-cut-1';
import { createZoneLabels } from './zone-labels.js?v=retained-spaces-1';
import { createWalkthrough,containsPoint } from './walkthrough.js?v=gbxml-headroom-1';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { OBJLoader } from 'three/addons/loaders/OBJLoader.js';
import { PLYLoader } from 'three/addons/loaders/PLYLoader.js';

const colors=[0x849a88,0xba9876,0x8a9fae,0xb9a2b1,0xbab18a];
const edges=room=>[room.polygon,...(room.holes||[])].flatMap(r=>r.map((a,i)=>[a,r[(i+1)%r.length]]));
const coordinate=(p)=>new THREE.Vector3(p[0],p[2],-p[1]);

export function createScene(container,onSelect){
  const scene=new THREE.Scene();scene.background=new THREE.Color('#f1f0e9');
  const renderer=new THREE.WebGLRenderer({antialias:true,alpha:false});renderer.setPixelRatio(Math.min(devicePixelRatio,2));renderer.shadowMap.enabled=true;renderer.shadowMap.type=THREE.PCFSoftShadowMap;renderer.outputColorSpace=THREE.SRGBColorSpace;
  container.appendChild(renderer.domElement);
  const camera=new THREE.PerspectiveCamera(38,1,.1,3000);camera.position.set(17,16,22);
  const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.maxPolarAngle=Math.PI*.49;controls.target.set(5,1,-3.5);
  scene.add(new THREE.HemisphereLight(0xffffff,0xa7aba0,2.0));const sun=new THREE.DirectionalLight(0xffffff,2.1);sun.position.set(8,19,12);sun.castShadow=true;sun.shadow.bias=-.0004;sun.shadow.normalBias=.03;sun.shadow.mapSize.set(2048,2048);sun.shadow.camera.left=-30;sun.shadow.camera.right=30;sun.shadow.camera.top=30;sun.shadow.camera.bottom=-30;scene.add(sun);
  const ground=new THREE.Mesh(new THREE.PlaneGeometry(200,200),new THREE.MeshStandardMaterial({color:0xf1f0e9,roughness:1}));ground.userData.kind='preview-ground';ground.rotation.x=-Math.PI/2;ground.position.y=-.23;ground.receiveShadow=true;scene.add(ground);
  const grid=new THREE.GridHelper(80,80,0xc6c8bd,0xe1e2d9);grid.position.y=-.21;scene.add(grid);
  const model=new THREE.Group();const exterior=new THREE.Group();const surroundings=new THREE.Group();const floorLabels=new THREE.Group();scene.add(model,exterior,surroundings,floorLabels);
  let referenceMetadata=null,referenceMetadataAsset=null;
  const referenceActive=()=>view==='context'&&!!current?.building_view?.reference_model&&!!current?.exterior;
  const activeModel=()=>referenceActive()?exterior:model;
  let contextKey=null,contextToken=0,siteOptions={terrain:true,neighbors:true,canopy:true,ortho:true},siteSun=null,contextTexture=null;
  const feedbackMarker=new THREE.Group();scene.add(feedbackMarker);let feedbackPick=false,feedbackTarget=null;
  function feedbackHighlight(){
    const marked=new Set(feedbackParts(feedbackTarget).map(p=>p.part_id));
    model.traverse(o=>{if(!o.isMesh||!o.material?.color)return;
      if(o.userData.inspectionBaseColor===undefined)o.userData.inspectionBaseColor=o.material.color.getHex();
      o.material.color.setHex(marked.has(o.userData.sourcePartId||o.userData.roomId)?0xf09b35:o.userData.inspectionBaseColor);
    });
    renderer.domElement.dataset.selectedPart=feedbackTarget?.part_id||'';renderer.domElement.dataset.selectedParts=JSON.stringify([...marked]);
  }
  function showFeedbackTarget(target){feedbackTarget=target;disposeGroup(feedbackMarker);feedbackHighlight();if(!target)return;
    for(const selected of feedbackParts(target).length?feedbackParts(target):[target]){
      const m=new THREE.Mesh(new THREE.SphereGeometry(selected.part_id?.12:target.radius_m||1.5,20,12),new THREE.MeshBasicMaterial({color:0xd85a25,wireframe:!selected.part_id,transparent:true,opacity:.7,depthTest:false}));m.position.copy(coordinate(selected.center));m.renderOrder=4;feedbackMarker.add(m);
    }
  }
  function inspectSurface(hit){
    const id=hit.object.userData.sourcePartId||hit.object.userData.roomId,imported=current.zoning?.gbxml_geometry;
    const part=[...(imported?.display_parts||[]),...(imported?.exterior_parts||[]),...(current.building?.parts||[])].find(p=>p.id===id);
    const base=current.zone_view?.base_rooms||current.rooms,owners=hit.object.userData.inspectionRoomIds||part?.room_ids||[];
    const candidates=base.filter(r=>owners.includes(r.id)||containsPoint([hit.point.x,-hit.point.z],r)&&hit.point.y>=r.elevation-.2&&hit.point.y<=r.elevation+r.height+.2);
    const standing=walk.active?walk.state().room_id:null,room=candidates.find(r=>r.id===standing)||candidates.find(r=>owners.includes(r.id))||candidates[0];
    const codes=owners.map(i=>imported?.space_codes[i]||current.zone_view?.labels.find(l=>l.zone_id===i)?.code||'').filter(Boolean);
    const names={partition:'Příčka',facade:'Obvodová stěna',door:'Dveře',window:'Okno',stair:'Schodiště',roof:'Střecha',ceiling:'Strop',floor:'Podlaha',frame:'Rám'};
    const target={center:[hit.point.x,-hit.point.z,hit.point.y],radius_m:1.5,part_id:part?.id||null,room_id:room?.id||null,
      part_name:part?`${names[part.kind]||part.kind}${codes.length?' · '+codes.join(' / '):''}`:'Oblast modelu',surface_id:part?.details?.gbxml_surface_id||null,view:walk.state()};
    const next=view==='model'&&target.part_id?toggleFeedbackPart(feedbackTarget,target):target;showFeedbackTarget(next);feedbackPick=false;container.dispatchEvent(new CustomEvent('feedback-target',{detail:next}));
  }
  let selected=null,current=null,roof=false,view='model',assetKey=null,loadToken=0;
  const pickables=[];
  const zoneLabels=createZoneLabels(floorLabels);
  const walk=createWalkthrough({camera,orbit:controls,element:renderer.domElement,getDocument:()=>current,getMeshes:()=>{const meshes=[];for(const group of [model,surroundings,ground])group.traverseVisible(o=>{if(o.isMesh)meshes.push(o);});return meshes;},onChange:detail=>container.dispatchEvent(new CustomEvent('walk-state',{detail}))});
  const isTop=()=>camera.getWorldDirection(new THREE.Vector3()).y<-.94;

  async function loadContext(doc){
    const token=++contextToken;disposeGroup(surroundings);contextTexture?.dispose();contextTexture=null;
    if(!doc.site_context)return;
    try{
      const ref=referenceActive()&&referenceMetadataAsset===doc.exterior?.asset_id?referenceMetadata?.reference_environment:null;
      if(referenceActive()&&!ref)return;
      if(ref&&(!ref.url.startsWith('/verification/')||ref.url.includes('..')))throw Error('Neplatný místní zdroj referenčního okolí.');
      const response=await fetch(ref?ref.url:`/api/projects/${doc.id}/context/scene`),data=await response.json();if(!response.ok)throw Error(data.detail);
      if(ref&&(data.project_id!==doc.id||data.reference_source_sha256!==ref.source_sha256||!data.visual_reference_only))throw Error('Referenční okolí neodpovídá zdrojovému modelu.');
      const texture=await new THREE.TextureLoader().loadAsync(`/api/context/bundles/${doc.site_context.bundle_id}/ortho.png`);texture.colorSpace=THREE.SRGBColorSpace;
      if(token!==contextToken){texture.dispose();return;}contextTexture=texture;
      for(const part of data.parts){
        const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(part.vertices.flatMap(p=>coordinate(p).toArray()),3));g.setIndex(part.faces.flat());g.computeVertexNormals();if(part.uv)g.setAttribute('uv',new THREE.Float32BufferAttribute(part.uv.flat(),2));
        const material=new THREE.MeshStandardMaterial({color:part.kind==='map-terrain'&&siteOptions.ortho?0xffffff:part.color,side:THREE.DoubleSide,roughness:1,flatShading:true,map:part.kind==='map-terrain'&&siteOptions.ortho?texture:null});
        const m=new THREE.Mesh(g,material);m.userData.kind=part.kind;m.userData.baseColor=part.color;m.castShadow=true;m.receiveShadow=true;surroundings.add(m);
        if(part.kind==='neighbor')m.add(new THREE.LineSegments(new THREE.EdgesGeometry(g,40),new THREE.LineBasicMaterial({color:0x6d6259,transparent:true,opacity:.25})));
      }
      updateSite();container.dispatchEvent(new CustomEvent('context-loaded'));
    }catch(e){if(token===contextToken)container.dispatchEvent(new CustomEvent('scene-warning',{detail:'Okolí: '+e.message}));}
  }
  function updateSite(){
    const active=['context','walk'].includes(view);surroundings.visible=active&&(!!current?.building||referenceActive());ground.visible=!(active&&current?.site_context);
    for(const m of surroundings.children){m.visible=m.userData.kind==='neighbor'?siteOptions.neighbors:m.userData.kind==='canopy'?siteOptions.canopy:(view==='walk'||siteOptions.terrain);
      if(m.userData.kind==='map-terrain'){m.material.map=siteOptions.ortho?contextTexture:null;m.material.color.set(siteOptions.ortho?0xffffff:m.userData.baseColor);m.material.needsUpdate=true;}}
    if(active&&siteSun){const box=framedBox(activeModel()),center=box.getCenter(new THREE.Vector3());sun.target.position.copy(center);sun.target.updateMatrixWorld();const dir=coordinate(siteSun.direction_scan);sun.position.copy(center).addScaledVector(dir,200);sun.intensity=siteSun.altitude_deg>0?2.6:0;sun.shadow.camera.left=-95;sun.shadow.camera.right=95;sun.shadow.camera.top=95;sun.shadow.camera.bottom=-95;sun.shadow.camera.far=450;sun.shadow.camera.updateProjectionMatrix();}
    else{sun.target.position.set(0,0,0);sun.target.updateMatrixWorld();sun.position.set(8,19,12);sun.intensity=2.1;}
  }

  function disposeGroup(group){while(group.children.length){const child=group.children.pop();child.traverse(o=>{o.geometry?.dispose();if(Array.isArray(o.material))o.material.forEach(m=>m.dispose());else o.material?.dispose();});child.removeFromParent();}}
  function mesh(geometry,color,roomId,opacity=1){const m=new THREE.Mesh(geometry,new THREE.MeshStandardMaterial({color,transparent:opacity<1,opacity,side:THREE.DoubleSide,roughness:.85}));m.userData.roomId=roomId;m.castShadow=true;m.receiveShadow=true;model.add(m);if(roomId)pickables.push(m);return m;}
  function polygonGeometry(points,z,depth,holes=[]){const shape=new THREE.Shape(points.map(p=>new THREE.Vector2(p[0],p[1])));for(const ring of holes)shape.holes.push(new THREE.Path(ring.map(p=>new THREE.Vector2(p[0],p[1]))));const g=new THREE.ExtrudeGeometry(shape,{depth,bevelEnabled:false});g.rotateX(-Math.PI/2);g.translate(0,z,0);return g;}
  function roofApplies(r){return current.thermal_roof&&(r.source_room_id||r.id)===current.thermal_roof.source_room_id;}
  function roofHeight(p,uncapped=false){const r=current.thermal_roof;const z=r.ridge_z-r.slope*Math.abs(p[0]*r.axis[0]+p[1]*r.axis[1]-r.center);return uncapped?z:Math.min(r.ceiling_z,z);}
  function wall(room,i,color){const [a,b]=edges(room)[i],length=Math.hypot(b[0]-a[0],b[1]-a[1]);const shape=new THREE.Shape();shape.moveTo(0,0);shape.lineTo(length,0);
    if(roofApplies(room)){const p=current.thermal_roof,da=a[0]*p.axis[0]+a[1]*p.axis[1],db=b[0]*p.axis[0]+b[1]*p.axis[1],d=(p.ridge_z-p.ceiling_z)/p.slope,points=[0,1];if(Math.abs(db-da)>1e-9)for(const cut of (room.roof_uncapped?[p.center]:[p.center-d,p.center+d])){const t=(cut-da)/(db-da);if(t>0&&t<1)points.push(t);}for(const t of points.sort((a,b)=>b-a))shape.lineTo(t*length,roofHeight([a[0]+t*(b[0]-a[0]),a[1]+t*(b[1]-a[1])],room.roof_uncapped)-room.elevation);}
    else{shape.lineTo(length,room.height);shape.lineTo(0,room.height);}shape.closePath();
    for(const o of room.openings.filter(o=>o.wall===i)){const hole=new THREE.Path();hole.moveTo(o.offset,o.sill);hole.lineTo(o.offset,o.sill+o.height);hole.lineTo(o.offset+o.width,o.sill+o.height);hole.lineTo(o.offset+o.width,o.sill);hole.closePath();shape.holes.push(hole);}
    // Keep each room's display wall inside its CCW footprint so adjacent
    // rooms do not create overlapping, flickering wall faces.
    const g=new THREE.ExtrudeGeometry(shape,{depth:.12,bevelEnabled:false});g.translate(0,0,-.12);const m=mesh(g,color,room.id,view==='overlay'?.75:1);m.position.set(a[0],room.elevation,-a[1]);m.rotation.y=Math.atan2(b[1]-a[1],b[0]-a[0]);
    for(const o of room.openings.filter(o=>o.wall===i)){const glass=mesh(new THREE.BoxGeometry(o.width,o.height,.025),o.kind==='window'?0x70a2ac:0x8b755f,room.id,o.kind==='window'?.55:1);const t=(o.offset+o.width/2)/length;glass.position.set(a[0]+(b[0]-a[0])*t,room.elevation+o.sill+o.height/2,-a[1]-(b[1]-a[1])*t);glass.rotation.y=m.rotation.y;}
  }
  function renderBuilding(){
    const visible=new Set(current.rooms.flatMap(r=>[r.id,r.source_room_id]));
    for(const group of current.zone_view?.groups||[])if(visible.has(group.id))for(const id of group.member_ids)visible.add(id);
    const openDoors=new Set(current.building.parts.filter(p=>p.kind==='door').map(p=>p.details?.canonical_opening_id||p.id));
    for(const part of current.building.parts){
      if(view!=='walk'&&part.room_ids.length&&!part.room_ids.some(id=>visible.has(id)))continue;
      if(view!=='walk'&&part.kind==='terrain'&&current.building_view?.terrain===false)continue;
      if(view!=='walk'&&part.kind==='partition'&&current.building_view?.partitions===false)continue;
      if(view!=='walk'&&part.kind==='slab'&&current.building_view?.slabs===false)continue;
      // Showing the envelope must retain the saved interior and floor. The
      // separate partitions/slabs controls above still allow explicit hiding.
      if(view!=='walk'&&part.kind==='roof'&&(!roof||!current.building_view?.shell))continue;
      if(view!=='walk'&&!current.building_view?.shell&&['facade','window','door','frame','panel'].includes(part.kind))continue;
      // Doors are visually open only during inspection; saved geometry is untouched.
      if(view==='walk'&&(part.kind==='door'||part.details?.glazed_door||part.details?.fusion_role==='exterior-detail'&&openDoors.has(part.details.canonical_opening_id)))continue;
      const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(part.vertices.flatMap(p=>coordinate(p).toArray()),3));g.setIndex(part.faces.flat());g.computeVertexNormals();
      const glazing=part.kind==='window'||part.details?.glazed_door;
      const highlighted=selected===part.id||current.building_view?.evidence_highlight_ids?.includes(part.id);
      const m=mesh(g,highlighted?0xef912c:part.color,part.id,highlighted?1:glazing?.6:1);
      m.userData.kind=part.kind;m.castShadow=!glazing;if(part.kind==='terrain'){m.material.flatShading=true;m.material.needsUpdate=true;}
      if(part.kind!=='terrain')m.add(new THREE.LineSegments(new THREE.EdgesGeometry(g,35),new THREE.LineBasicMaterial({color:highlighted?0xad450c:0x3c4b44,transparent:true,opacity:highlighted?1:.27})));
    }
    const evidencePoint=current.building_view?.evidence_point;
    if(evidencePoint&&current.building.parts.some(p=>p.id===selected)){const pin=new THREE.Mesh(new THREE.SphereGeometry(.13,16,10),new THREE.MeshBasicMaterial({color:0xdb4d13,depthTest:false}));pin.position.copy(coordinate(evidencePoint));pin.renderOrder=5;model.add(pin);}
    const spatial=current.building.room_spaces?.find(s=>s.id===selected);
    if(spatial){const marker=mesh(polygonGeometry(spatial.polygon,spatial.elevation+.025,.025,spatial.holes||[]),0xe99332,spatial.id,.85);marker.userData.kind='assignment-highlight';}
  }
  function renderImportedZones(){
    const imported=current.zoning.gbxml_geometry,lookup=new Map(current.rooms.map(r=>[r.id,r]));
    let displayed=0,partitions=0;
    for(const {part,owners,clipBounds} of importedZoneParts(current,{roof,walk:view==='walk'})){
      const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(part.vertices.flatMap(p=>coordinate(p).toArray()),3));g.setIndex(part.faces.flat());g.computeVertexNormals();
      const floor=part.kind==='floor',glazing=part.kind==='window',door=part.kind==='door',active=owners.includes(selected)||owners.some(id=>current.zone_view?.selection.includes(id));
      const color=floor?(current.zone_view?.colors[owners[0]]||colors[0]):part.kind==='stair'?0xd3a25b:glazing?0x91b2bb:door||part.details?.gbxml_reference_exterior?part.color:0xdeddd1;
      const m=mesh(g,floor&&active?0xd2a15b:color,floor?owners[0]:null,glazing?.5:1);m.userData.kind=part.kind;m.userData.sourcePartId=part.id;m.userData.inspectionRoomIds=owners;if(!floor)pickables.push(m);
      if(part.details?.gbxml_reference_exterior&&current.building_view?.reference_story!=='all'){
        const {low,high}=clipBounds||importedZoneClipRange(owners,lookup);
        m.material.clippingPlanes=[new THREE.Plane(new THREE.Vector3(0,1,0),-low),new THREE.Plane(new THREE.Vector3(0,-1,0),high)];renderer.localClippingEnabled=true;
      }
      const e=new THREE.LineSegments(new THREE.EdgesGeometry(g,35),new THREE.LineBasicMaterial({color:part.details?.user_partition?0x88512c:0x4b594d,transparent:true,opacity:part.details?.user_partition?.8:.3,clippingPlanes:m.material.clippingPlanes}));m.add(e);
      displayed++;if(part.details?.user_partition)partitions++;
    }
    renderer.domElement.dataset.zoneGeometry='gbxml';renderer.domElement.dataset.zoneGeometrySha256=imported.export_sha256;renderer.domElement.dataset.zoneMeshParts=String(displayed);renderer.domElement.dataset.userPartitions=String(partitions);
    renderer.domElement.dataset.zoneRoofClosed=String(roof||view==='walk');renderer.domElement.dataset.zoneDoorLeaves=String(model.children.filter(m=>m.userData.kind==='door').length);
    model.visible=true;exterior.visible=false;grid.visible=view!=='walk';
  }
  function renderZoneCutaway(){
    if(current.zoning?.gbxml_geometry){renderImportedZones();return;}
    const visibleIds=new Set();
    const rooflightIds=new Set((current.reconstruction?.document_recipe?.parameters?.rooflights||[]).map(p=>p.id));
    for(const room of current.rooms){
      const group=current.zone_view?.groups.find(g=>g.id===room.id);
      const members=group?(current.zone_view.base_rooms||[]).filter(r=>group.member_ids.includes(r.id)):[room];
      members.forEach(r=>{visibleIds.add(r.id);visibleIds.add(r.source_room_id||r.id);});
      const color=current.zone_view?.colors[room.id]||colors[0];
      const cells=current.zoning?.composite_zones?.some(g=>g.zone_id===room.id)?members:[room];
      for(const cell of cells){
      const floorRegions=current.zoning?.display_floor_regions?.[cell.id]||[{polygon:cell.polygon,holes:cell.holes||[]}];
      for(const region of floorRegions){
      const floor=mesh(polygonGeometry(region.polygon,cell.elevation+.008,.035,region.holes),color,room.id);
      const active=selected===room.id||current.zone_view?.selection.includes(room.id);
      floor.add(new THREE.LineSegments(new THREE.EdgesGeometry(floor.geometry,20),new THREE.LineBasicMaterial({color:active?0xa44d12:0x42564b,transparent:!active,opacity:active?1:.45})));
      }
      if(!current.building)for(let j=0;j<edges(cell).length;j++)wall(cell,j,0xe5e2d5);
      }
    }
    for(const part of current.zoning?.envelope_fusion?.interior_view_parts||current.building?.parts||[]){
      if(rooflightIds.has(part.id))continue; // roof glazing is removed with the ceiling
      if(part.room_ids?.length&&!part.room_ids.some(id=>visibleIds.has(id)))continue;
      if(current.building.scan_thermal&&!part.room_ids?.length)continue;
      if(!['facade','partition','window','door','frame','panel','stair'].includes(part.kind))continue;
      const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(part.vertices.flatMap(p=>coordinate(p).toArray()),3));g.setIndex(part.faces.flat());g.computeVertexNormals();
      const m=mesh(g,part.kind==='stair'?0xd3a25b:part.kind==='window'?0x9abdc6:part.kind==='door'?0xb5a58e:0xdeddd1,null,part.kind==='window'?.38:1);
      m.add(new THREE.LineSegments(new THREE.EdgesGeometry(g,35),new THREE.LineBasicMaterial({color:0x4b594d,transparent:true,opacity:.3})));
    }
    model.visible=true;exterior.visible=false;grid.visible=true;
  }
  function renderModel(){if(!current)return;disposeGroup(model);pickables.length=0;renderer.domElement.dataset.sceneMode=view;for(const key of ['zoneGeometry','zoneGeometrySha256','zoneMeshParts','userPartitions','zoneRoofClosed','zoneDoorLeaves'])delete renderer.domElement.dataset[key];if(['model','walk'].includes(view)&&current.zoning?.gbxml_geometry){renderImportedZones();return;}if(referenceActive()){model.visible=false;exterior.visible=true;grid.visible=false;applyTransform(current);return;}if(view==='model'&&(current.building||current.zoning?.composite_zones?.length)){renderZoneCutaway();return;}if(['building','context','walk'].includes(view)&&current.building){renderBuilding();model.visible=true;exterior.visible=false;grid.visible=!['context','walk'].includes(view)&&(!current.building.terrain?.enabled||current.building_view?.terrain===false);return;}grid.visible=view!=='walk';current.rooms.forEach((r,i)=>{const color=current.zone_view?.colors[r.id]||colors[i%colors.length];mesh(polygonGeometry(r.polygon,r.elevation-.08,.08,r.holes||[]),color,r.id).userData.kind='floor';for(let j=0;j<edges(r).length;j++)wall(r,j,selected===r.id?0xead3aa:0xe5e2d5);if(roof){if(roofApplies(r)){const triangles=current.thermal_roof.zone_meshes?.[r.id]?.ceiling||[];const vertices=[],faces=[];for(const t of triangles){const j=vertices.length;vertices.push(...t,...t.map(([x,y,z])=>[x,y,z+.08]));faces.push([j+2,j+1,j],[j+3,j+4,j+5],[j,j+1,j+4],[j,j+4,j+3],[j+1,j+2,j+5],[j+1,j+5,j+4],[j+2,j,j+3],[j+2,j+3,j+5]);}const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(vertices.flatMap(p=>coordinate(p).toArray()),3));g.setIndex(faces.flat());g.computeVertexNormals();mesh(g,0x69716a,r.id);}else mesh(polygonGeometry(r.polygon,r.elevation+r.height,.18,r.holes||[]),0x69716a,r.id);}});
    if(current.thermal_roof&&current.thermal_roof_view?.shell&&view!=='scan'&&current.rooms.some(roofApplies))for(const part of current.building?.parts.filter(p=>p.kind==='roof')||[]){const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(part.vertices.flatMap(p=>coordinate(p).toArray()),3));g.setIndex(part.faces.flat());g.computeVertexNormals();mesh(g,part.color,null,1);}
    model.visible=view!=='scan';exterior.visible=['scan','overlay'].includes(view);}
  function removeInvalidTriangles(object){let omitted=0;object.traverse(o=>{if(!o.isMesh||!o.geometry)return;const g=o.geometry,p=g.getAttribute('position');if(!p)return;const bad=new Set();for(let i=0;i<p.count;i++)if(!Number.isFinite(p.getX(i))||!Number.isFinite(p.getY(i))||!Number.isFinite(p.getZ(i)))bad.add(i);if(!bad.size)return;const index=g.getIndex(),valid=[];for(let i=0;i<(index?.count??p.count);i+=3){const ids=[0,1,2].map(j=>index?index.getX(i+j):i+j);if(ids.some(id=>bad.has(id)))omitted++;else valid.push(...ids);}g.setIndex(valid);for(const i of bad)p.setXYZ(i,0,0,0);g.computeBoundingBox();g.computeBoundingSphere();});if(omitted)container.dispatchEvent(new CustomEvent('scene-warning',{detail:`GLB obsahuje neplatné souřadnice. V náhledu je vynecháno ${omitted} trojúhelníků; originál zůstává zachován.`}));}
  async function loadExterior(doc){const token=++loadToken;disposeGroup(exterior);const a=doc.exterior;if(!a)return;const evidence=doc.evidence.find(e=>e.id===a.asset_id);if(!evidence)return;const url=`/api/projects/${doc.id}/assets/${evidence.id}`;const suffix=evidence.filename.split('.').pop().toLowerCase();let object;
    try{if(suffix==='glb'){const gltf=await new GLTFLoader().loadAsync(url);object=gltf.scene;referenceMetadata=gltf.parser.json.asset.extras||null;referenceMetadataAsset=a.asset_id;object.traverse(o=>{if(o.isMesh){o.castShadow=o.userData.kind!=='window';o.receiveShadow=true;}});}else if(suffix==='obj')object=await new OBJLoader().loadAsync(url);else if(suffix==='ply'){const geometry=await new PLYLoader().loadAsync(url);if(doc.reconstruction?.method==='graham-hall-benchmark'){const n=geometry.getAttribute('position').count,colors=new Float32Array(n*3),inside=new THREE.Color(0x4d6f58),outside=new THREE.Color(0x9a5433);for(let i=0;i<n;i++){const isInside=evidence.benchmark_role==='interior'||(evidence.benchmark_role==='combined'&&i<doc.reconstruction.indoor_points);(isInside?inside:outside).toArray(colors,i*3);}geometry.setAttribute('color',new THREE.BufferAttribute(colors,3));}object=geometry.index?new THREE.Mesh(geometry,new THREE.MeshStandardMaterial({color:0x9aa9a0,side:THREE.DoubleSide})):new THREE.Points(geometry,new THREE.PointsMaterial({size:doc.reconstruction?.units==='arbitrary'?(evidence.benchmark_role==='reconstructed-exterior'?.02:.012):.035,color:geometry.hasAttribute('color')?0xffffff:0x547e72,vertexColors:geometry.hasAttribute('color')}));}else return;
      if(token!==loadToken)return;removeInvalidTriangles(object);
      if(evidence.generated&&evidence.source?.startsWith('RoomPlan'))object.traverse(o=>{if(!o.isMesh)return;const match=o.name.match(/(?:room-|scan_)(\d+)/);if(!match)return;const index=Number(match[1])-1;o.userData.sourceRoomId='room-'+(index+1);const floor=/floor/.test(o.name);o.material=new THREE.MeshStandardMaterial({color:colors[index%colors.length],roughness:.9,side:THREE.DoubleSide,transparent:floor,opacity:floor?.35:1});o.add(new THREE.LineSegments(new THREE.EdgesGeometry(o.geometry,30),new THREE.LineBasicMaterial({color:0x405449,transparent:true,opacity:.5})));});
      const convert=new THREE.Group();convert.rotation.x=a.up_axis==='Y'?0:-Math.PI/2;convert.add(object);exterior.add(convert);applyTransform(current||doc);if(referenceActive())loadContext(current||doc);container.dispatchEvent(new CustomEvent('scene-loaded'));
    }catch(e){container.dispatchEvent(new CustomEvent('scene-error',{detail:'3D podklad nelze zobrazit: '+e.message}));}
  }
  function applyTransform(doc){if(!doc.exterior)return;const a=doc.exterior;exterior.position.copy(coordinate(a.translation));exterior.rotation.y=a.rotation_deg*Math.PI/180;exterior.scale.setScalar(a.scale);if(exterior.children[0])exterior.children[0].rotation.x=a.up_axis==='Y'?0:-Math.PI/2;
    if(referenceActive())exterior.traverse(o=>{
      const meta=o.userData||{},kind=meta.kind,scope=meta.scope;if(!scope)return;
      let visible=true;
      if(scope==='exterior'&&doc.building_view?.shell===false)visible=false;
      if(kind==='roof'&&!roof)visible=false;
      if(kind==='slab'&&doc.building_view?.slabs===false)visible=false;
      if(kind==='partition'&&doc.building_view?.partitions===false)visible=false;
      const story=doc.building_view?.reference_story;
      if(story!=='all'&&story!==undefined&&meta.storeys?.length&&!meta.storeys.includes(Number(story)===0?'storey_1NP':Number(story)===1?'storey_2NP':'storey_attic'))visible=false;
      o.visible=visible;
    });
    const visibleRooms=new Set(doc.rooms.map(r=>r.source_room_id||r.id));exterior.traverse(o=>{if(o.userData.sourceRoomId)o.visible=visibleRooms.has(o.userData.sourceRoomId);});
    exterior.traverse(o=>{if(!o.material)return;for(const m of Array.isArray(o.material)?o.material:[o.material]){if(m.userData.rebuildOpacity===undefined){m.userData.rebuildOpacity=m.opacity;m.userData.rebuildDepthWrite=m.depthWrite;}m.opacity=view==='overlay'?Math.min(.25,m.userData.rebuildOpacity):m.userData.rebuildOpacity;m.transparent=m.opacity<1;m.depthWrite=view==='overlay'?false:m.userData.rebuildDepthWrite;m.needsUpdate=true;}});
  }
  function framedBox(group){if(group===model&&['building','context','walk'].includes(view)){const visibleBox=new THREE.Box3();group.updateWorldMatrix(true,true);group.traverseVisible(o=>{if(o.isMesh&&o.userData.kind!=='terrain'){o.geometry.computeBoundingBox();visibleBox.union(o.geometry.boundingBox.clone().applyMatrix4(o.matrixWorld));}});return visibleBox;}if(group===exterior&&current?.reconstruction?.roomplan_report){const visibleBox=new THREE.Box3();group.updateWorldMatrix(true,true);group.traverseVisible(o=>{if(o.geometry){o.geometry.computeBoundingBox();visibleBox.union(o.geometry.boundingBox.clone().applyMatrix4(o.matrixWorld));}});return visibleBox;}const box=new THREE.Box3().setFromObject(group);if(current?.reconstruction?.method!=='graham-hall-benchmark')return box;const axes=[[],[],[]];group.updateWorldMatrix(true,true);group.traverse(o=>{if(!o.isPoints)return;const p=o.geometry.getAttribute('position');for(let i=0;i<p.count;i+=2){const v=new THREE.Vector3().fromBufferAttribute(p,i).applyMatrix4(o.matrixWorld);axes[0].push(v.x);axes[1].push(v.y);axes[2].push(v.z);}});if(!axes[0].length)return box;axes.forEach(a=>a.sort((x,y)=>x-y));const q=(a,t)=>a[Math.floor((a.length-1)*t)];return new THREE.Box3(new THREE.Vector3(...axes.map(a=>q(a,.005))),new THREE.Vector3(...axes.map(a=>q(a,.995))));}
  const resize=()=>{const w=container.clientWidth,h=container.clientHeight;if(w&&h){renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();}};const observer=new ResizeObserver(resize);observer.observe(container);
  const raycaster=new THREE.Raycaster();let down;
  renderer.domElement.addEventListener('pointerdown',e=>down=[e.clientX,e.clientY]);renderer.domElement.addEventListener('pointerup',e=>{if(feedbackPick&&down&&Math.hypot(e.clientX-down[0],e.clientY-down[1])<=5){const rect=renderer.domElement.getBoundingClientRect();raycaster.setFromCamera(new THREE.Vector2((e.clientX-rect.left)/rect.width*2-1,-(e.clientY-rect.top)/rect.height*2+1),camera);const objects=[];for(const group of [model,surroundings])group.traverseVisible(o=>{if(o.isMesh)objects.push(o);});const hit=raycaster.intersectObjects(objects,false)[0];if(hit){inspectSurface(hit);}else container.dispatchEvent(new CustomEvent('scene-warning',{detail:'Klikněte na povrch budovy nebo terénu.'}));return;}if(walk.active)return;if(!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>5)return;const r=renderer.domElement.getBoundingClientRect();raycaster.setFromCamera(new THREE.Vector2((e.clientX-r.left)/r.width*2-1,-(e.clientY-r.top)/r.height*2+1),camera);const hit=raycaster.intersectObjects(pickables).find(h=>h.object.userData.roomId||h.object.userData.sourcePartId);if(hit){if(view==='model'&&hit.object.userData.sourcePartId&&hit.object.userData.kind!=='floor')inspectSurface(hit);else onSelect(hit.object.userData.roomId,{point:[hit.point.x,-hit.point.z,hit.point.y]});}});
  renderer.domElement.addEventListener('pointermove',e=>{const r=renderer.domElement.getBoundingClientRect();raycaster.setFromCamera(new THREE.Vector2((e.clientX-r.left)/r.width*2-1,-(e.clientY-r.top)/r.height*2+1),camera);const label=zoneLabels.hover(raycaster);renderer.domElement.title=label?`${label.zoneCode} · ${label.zoneName}`:'';});
  renderer.setAnimationLoop(now=>{if(document.hidden||!container.clientWidth||!container.clientHeight)return;if(walk.active)walk.tick(now);else controls.update();renderer.render(scene,camera);});
  function focusSelection(){
    if(!selected||walk.active)return;model.updateMatrixWorld(true);const box=new THREE.Box3();
    model.traverseVisible(o=>{if(o.isMesh&&o.userData.roomId===selected)box.union(new THREE.Box3().setFromObject(o));});
    if(box.isEmpty())return;const c=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3()).length(),direction=camera.position.clone().sub(controls.target).normalize();
    controls.target.copy(c);camera.position.copy(c).addScaledVector(direction,Math.max(4,size*1.6));controls.update();
  }
  return {focusSelection,update(doc,selection,showRoof,mode){if(walk.active&&(mode!=='walk'||current?.id!==doc.id))walk.stop();current=doc;selected=selection;roof=showRoof;view=mode;const labelCount=zoneLabels.set(doc,mode);renderer.domElement.setAttribute('role','img');renderer.domElement.setAttribute('aria-label',mode==='model'&&labelCount?`3D model · ${labelCount} podlahových popisků tepelných zón přímo na podlaze. Místnosti lze vybírat kliknutím nebo v seznamu zón.`:['building','context'].includes(mode)&&labelCount?`3D model · ${labelCount} pracovních místností s podlahovými popisky. Původ a odhady jsou v přepisu podkladů.`:mode==='walk'?'Procházka budovou. WASD nebo šipky pro pohyb, tažení pro rozhlížení, Escape pro návrat.':'3D model budovy');container.classList.toggle('zone-plan-top',mode==='model'&&!!doc.thermal_zones?.length);renderModel();feedbackHighlight();const ck=(doc.site_context?.scene_sha256||'')+'|'+(referenceActive()?'reference:'+doc.exterior.asset_id:'native');if(ck!==contextKey){contextKey=ck;loadContext(doc);}updateSite();const key=doc.exterior?.asset_id||null;if(key!==assetKey){assetKey=key;loadExterior(doc);}else applyTransform(doc);},walkRestore:view=>walk.restoreView(view),walkOutside:()=>walk.goOutside(),feedbackPick(enabled){feedbackPick=enabled;renderer.domElement.style.cursor=enabled?'crosshair':'';},feedbackTarget:target=>showFeedbackTarget(target),walkStart:roomId=>walk.start(roomId),walkStop:()=>walk.stop(),walkJump:roomId=>walk.jump(roomId),walkConfigure:options=>walk.configure(options),walkMove:(key,pressed)=>walk.move(key,pressed),walkState:()=>walk.state(),setSite(options,position){siteOptions=options;siteSun=position;updateSite();},front(){if(walk.active)return;const r=current?.site_context?.registration,pts=r?.source_points;if(!pts?.length)return;const i=(r.front_edge||0)%pts.length,a=pts[i],b=pts[(i+1)%pts.length],dx=b[0]-a[0],dy=b[1]-a[1],length=Math.hypot(dx,dy);if(!length)return;const area=pts.reduce((v,p,i)=>v+p[0]*pts[(i+1)%pts.length][1]-pts[(i+1)%pts.length][0]*p[1],0),sign=area>=0?1:-1,nx=dy/length*sign,ny=-dx/length*sign;const box=framedBox(activeModel()),c=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3()),distance=Math.max(15,Math.max(Math.hypot(size.x,size.z)/camera.aspect,size.y)/2/Math.tan(THREE.MathUtils.degToRad(camera.fov/2))*1.35);controls.target.copy(c);camera.position.copy(c).add(new THREE.Vector3(nx*distance,distance*.45,-ny*distance));controls.update();},fitSite(bearing=null){
    if(walk.active)return;
    const box=framedBox(activeModel());
    if(box.isEmpty())return;
    const c=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3());
    const distance=referenceActive()?Math.max(28,Math.max(size.x,size.z)*1.65):Math.max(65,Math.max(size.x,size.z)*1.1);
    const offset=new THREE.Vector3(distance*.85,distance*.85,distance*.95);
    if(Number.isFinite(bearing)){
      const angle=THREE.MathUtils.degToRad(bearing-(current.site_context?.registration?.north_deg||0));
      offset.x=Math.sin(angle)*distance*1.25;
      offset.z=-Math.cos(angle)*distance*1.25;
    }
    controls.target.copy(c);
    camera.position.copy(c).add(offset);
    controls.update();
  },fit(){if(walk.active)return;if(!current)return;const box=framedBox((view==='scan'||referenceActive())&&exterior.children.length?exterior:model);if(view==='context'&&!referenceActive()&&surroundings.children.length)box.union(new THREE.Box3().setFromObject(surroundings));if(box.isEmpty())return;ground.position.y=box.min.y-.23;grid.position.y=box.min.y-.21;const c=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3()).length();controls.target.copy(c);camera.position.copy(c).add(new THREE.Vector3(size*.85,size*.75,size*.95));controls.update();},isTop,top(northDeg=0){
    if(walk.active||!current||!(current.rooms.length||current.building?.parts?.length))return;
    resize();
    const box=framedBox(activeModel()),c=box.getCenter(new THREE.Vector3()),s=box.getSize(new THREE.Vector3());
    const diagonal=Math.hypot(s.x,s.z);
    const span=view==='context'?Math.max(diagonal/camera.aspect,diagonal):Math.max(s.x/camera.aspect,s.z);
    const distance=Math.max(5,span/2/Math.tan(THREE.MathUtils.degToRad(camera.fov/2))*1.15);
    const north=THREE.MathUtils.degToRad(northDeg);
    controls.target.copy(c);
    camera.position.set(c.x+Math.sin(north)*.01,c.y+distance,c.z+Math.cos(north)*.01);
    controls.update();
  },destroy(){disposeGroup(feedbackMarker);feedbackMarker.removeFromParent();walk.destroy();zoneLabels.destroy();observer.disconnect();renderer.setAnimationLoop(null);controls.dispose();disposeGroup(model);disposeGroup(exterior);disposeGroup(surroundings);contextTexture?.dispose();renderer.dispose();renderer.domElement.remove();}};
}
