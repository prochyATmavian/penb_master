import * as THREE from 'three';

const rings=room=>[room.polygon,...(room.holes||[])];
function inRing([x,y],ring){let inside=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){
  const a=ring[i],b=ring[j];if((a[1]>y)!==(b[1]>y)&&x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0])inside=!inside;
}return inside;}
const inside=(p,room)=>inRing(p,room.polygon)&&!(room.holes||[]).some(r=>inRing(p,r));

// Distance to a boundary in a scaled square metric gives the largest centered
// rectangle of this aspect ratio. Checking every ring also respects courtyards.
function rectangleScale(room,point,aspect,angle){
  const c=Math.cos(angle),s=Math.sin(angle),local=p=>{const x=p[0]-point[0],y=p[1]-point[1];return [(x*c+y*s)/(aspect/2),(-x*s+y*c)/.5];};
  let scale=Infinity;
  for(const ring of rings(room))for(let i=0;i<ring.length;i++){
    const a=local(ring[i]),b=local(ring[(i+1)%ring.length]),dx=b[0]-a[0],dy=b[1]-a[1],ts=[0,1];
    for(const [n,d] of [[a[0],dx],[a[1],dy],[a[0]-a[1],dx-dy],[a[0]+a[1],dx+dy]])if(Math.abs(d)>1e-12){const t=-n/d;if(t>0&&t<1)ts.push(t);}
    for(const t of ts)scale=Math.min(scale,Math.max(Math.abs(a[0]+dx*t),Math.abs(a[1]+dy*t)));
  }
  return scale;
}

export function floorLabelPlacement(room,anchor,aspect){
  const xs=room.polygon.map(p=>p[0]),ys=room.polygon.map(p=>p[1]),xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys);
  const points=[anchor.slice(0,2)];
  for(let i=1;i<8;i++)for(let j=1;j<8;j++)points.push([xmin+(xmax-xmin)*i/8,ymin+(ymax-ymin)*j/8]);
  let best=null;
  for(const point of points){if(!inside(point,room))continue;
    for(const angle of [0,Math.PI/2]){const height=rectangleScale(room,point,aspect,angle)*.84,width=height*aspect,score=width*height*(angle===0?1.15:1);
      if(Number.isFinite(score)&&score>0&&(!best||score>best.score))best={point,width,height,angle,score};}
  }
  return best;
}

function captionLines(text){
  const lines=[];let line='';
  for(const word of text.replace(/místnost\s+([0-9]+)/g,'místnost\u00a0$1').split(/[ \t\n\r]+/)){if(line&&line.length+word.length>23){lines.push(line);line=word;}else line+=(line?' ':'')+word;}
  if(line)lines.push(line);return lines;
}
function lettering(code,caption,selected){
  const lines=captionLines(caption),canvas=document.createElement('canvas');canvas.width=768;canvas.height=130+lines.length*65;
  const ctx=canvas.getContext('2d');ctx.textAlign='center';ctx.textBaseline='middle';ctx.lineJoin='round';ctx.strokeStyle='rgba(255,255,255,.85)';ctx.lineWidth=5;ctx.fillStyle=selected?'#99400b':'#173b2c';
  const text=(value,y,font)=>{ctx.font=font;ctx.strokeText(value,384,y,730);ctx.fillText(value,384,y,730);};
  text(code,64,'700 92px system-ui, sans-serif');lines.forEach((line,i)=>text(line,142+i*65,'600 55px system-ui, sans-serif'));
  const texture=new THREE.CanvasTexture(canvas);texture.colorSpace=THREE.SRGBColorSpace;texture.anisotropy=4;
  return {texture,aspect:canvas.width/canvas.height};
}

// Text is actual horizontal scene geometry, fitted inside its own room.
export function createZoneLabels(group){
  const entries=new Map(),placements=new Map();
  function remove(id){const entry=entries.get(id);if(!entry)return;entry.mesh.geometry.dispose();entry.mesh.material.map.dispose();entry.mesh.material.dispose();entry.mesh.removeFromParent();entries.delete(id);placements.delete(id);}
  function set(doc,mode){
    const spatialMode=['building','context'].includes(mode);
    group.visible=mode==='model'||spatialMode;
    const byId=new Map((doc.zone_view?.labels||[]).map(l=>[l.zone_id,l])),visible=new Set();
    const visibleBlocks=new Set(doc.rooms.map(r=>r.id));
    const pairs=spatialMode?(doc.building?.room_spaces||[]).filter(r=>visibleBlocks.has(r.block_id)).map((room,i)=>({owner:room,room,label:{zone_id:room.id,code:`M${room.story}.${String(i+1).padStart(2,'0')}`,name:room.name,caption:room.name,point:room.point}})):doc.rooms.flatMap(owner=>{const label=byId.get(owner.id);if(!label)return [];return label.parts?.length?label.parts.map(part=>({owner,label:{...label,point:part.point},room:doc.zone_view.base_rooms.find(r=>r.id===part.source_zone_id)})):[{owner,label,room:owner}];});
    for(const {room,owner,label} of pairs){if(!room||doc.zoning?.display_floor_regions?.[room.id]?.length===0)continue;const entryId=owner.id+':'+room.id;visible.add(entryId);
      const caption=owner.name===label.name?(label.caption||label.name):owner.name,selected=doc.zone_view.selection.includes(owner.id);
      const key=JSON.stringify([room.polygon,room.holes,room.elevation,caption,label.code,selected]);if(entries.get(entryId)?.key===key)continue;
      const {texture,aspect}=lettering(label.code,caption,selected),placementKey=JSON.stringify([room.polygon,room.holes,aspect]);
      const cached=placements.get(entryId),placement=cached?.key===placementKey?cached.value:floorLabelPlacement(room,label.point,aspect);
      const old=entries.get(entryId);if(old){old.mesh.geometry.dispose();old.mesh.material.map.dispose();old.mesh.material.dispose();old.mesh.removeFromParent();entries.delete(entryId);}
      if(!placement){texture.dispose();continue;}
      placements.set(entryId,{key:placementKey,value:placement});
      const scale=Math.min(1,6/placement.width);
      const mesh=new THREE.Mesh(new THREE.PlaneGeometry(placement.width*scale,placement.height*scale),new THREE.MeshBasicMaterial({map:texture,transparent:true,depthWrite:false,side:THREE.DoubleSide,toneMapped:false,polygonOffset:true,polygonOffsetFactor:-2,polygonOffsetUnits:-2}));
      mesh.position.set(placement.point[0],room.elevation+.055,-placement.point[1]);mesh.rotation.set(-Math.PI/2,0,placement.angle);mesh.renderOrder=1;mesh.userData={zoneId:owner.id,zoneCode:label.code,zoneName:owner.name};group.add(mesh);entries.set(entryId,{mesh,key});
    }
    for(const id of entries.keys())if(!visible.has(id))remove(id);
    return entries.size;
  }
  return {set,hover(raycaster){return group.visible?raycaster.intersectObjects(group.children)[0]?.object.userData:null;},destroy(){for(const id of entries.keys())remove(id);}};
}
