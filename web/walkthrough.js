import * as THREE from 'three';

export function containsPoint(point,room){
  const inRing=ring=>{let inside=false;for(let i=0,j=ring.length-1;i<ring.length;j=i++){
    const a=ring[i],b=ring[j];if((a[1]>point[1])!==(b[1]>point[1])&&point[0]<(b[0]-a[0])*(point[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;
  }return inside;};
  return inRing(room.polygon)&&!(room.holes||[]).some(inRing);
}

// A centroid of a real triangulated floor stays inside concave rooms and holes.
export function walkSpawn(room,anchor){
  if(anchor&&containsPoint(anchor,room))return [anchor[0],anchor[1],room.elevation];
  const rings=[room.polygon,...room.holes||[]].map(r=>r.map(p=>new THREE.Vector2(...p))),points=rings.flat();
  const faces=THREE.ShapeUtils.triangulateShape(rings[0],rings.slice(1));let best=null;
  for(const ids of faces){const [a,b,c]=ids.map(i=>points[i]),area=Math.abs((b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x));
    const p=[(a.x+b.x+c.x)/3,(a.y+b.y+c.y)/3,room.elevation];
    if(containsPoint(p,room)&&(!best||area>best.area))best={p,area};
  }
  if(!best)throw Error('Místnost nemá použitelnou podlahu pro vstup.');return best.p;
}

export function createWalkthrough({camera,orbit,element,getDocument,getMeshes,onChange}){
  const keys=new Set(),ray=new THREE.Raycaster(),down=new THREE.Vector3(0,-1,0);
  let active=false,saved=null,drag=null,yaw=0,pitch=0,stamp=0,lastPublish=0;
  let collisions=true,followFloor=true,eyeHeight=1.65,speedMps=3.4;
  element.tabIndex=0;
  const rooms=()=>getDocument()?.zone_view?.base_rooms||getDocument()?.rooms||[];
  const normalY=hit=>hit.face?hit.face.normal.clone().applyNormalMatrix(new THREE.Matrix3().getNormalMatrix(hit.object.matrixWorld)).y:0;
  const outside=p=>!(getDocument()?.building?.input_rooms||rooms()).some(r=>containsPoint([p.x,-p.z],r));
  function state(){const d=getDocument(),p=[camera.position.x,-camera.position.z,camera.position.y-eyeHeight];
    // An annotation can also be picked in orbit view. Capture the actual camera
    // orientation there, rather than the last person's stale yaw and pitch.
    const rotation=active?null:new THREE.Euler().setFromQuaternion(camera.quaternion,'YXZ');
    const r=rooms().filter(r=>containsPoint(p,r)&&Math.abs(r.elevation-p[2])<.8).sort((a,b)=>Math.abs(a.elevation-p[2])-Math.abs(b.elevation-p[2]))[0];
    const label=d?.zone_view?.labels.find(l=>l.zone_id===r?.id||l.parts?.some(p=>p.source_zone_id===r?.id));
    return {active,collisions,followFloor,eyeHeight,speedMps,outside:outside(camera.position),ground_basis:d?.site_context?'saved-terrain':'preview-plane',project_id:d?.id,revision:d?.revision,room_id:r?.id||null,zone:label?.code||'',room:r?.name||(outside(camera.position)?'Exteriér / okolí':'Mimo určenou místnost'),position:p.map(v=>+v.toFixed(3)),yaw_deg:+THREE.MathUtils.radToDeg(rotation?.y??yaw).toFixed(1),pitch_deg:+THREE.MathUtils.radToDeg(rotation?.x??pitch).toFixed(1)};
  }
  const publish=()=>onChange(state());
  function orientation(){camera.rotation.set(pitch,yaw,0,'YXZ');camera.updateMatrixWorld();}
  function roomSpawn(room,anchor){
    const primary=walkSpawn(room,anchor),candidates=[primary];
    const xs=room.polygon.map(p=>p[0]),ys=room.polygon.map(p=>p[1]);
    for(let i=1;i<8;i++)for(let j=1;j<8;j++){
      const p=[Math.min(...xs)+(Math.max(...xs)-Math.min(...xs))*i/8,
        Math.min(...ys)+(Math.max(...ys)-Math.min(...ys))*j/8,room.elevation];
      if(containsPoint(p,room))candidates.push(p);
    }
    candidates.sort((a,b)=>Math.hypot(a[0]-primary[0],a[1]-primary[1])-Math.hypot(b[0]-primary[0],b[1]-primary[1]));
    const caps=getMeshes().filter(m=>['slab','stair','ceiling','roof','floor'].includes(m.userData.kind));
    for(const p of candidates){
      const position=new THREE.Vector3(p[0],room.elevation,-p[1]),floor=floorHeight(position,room.elevation);
      if(floor===undefined)continue;
      ray.set(new THREE.Vector3(p[0],floor+.025,-p[1]),new THREE.Vector3(0,1,0));ray.near=0;ray.far=eyeHeight+.1;
      if(!ray.intersectObjects(caps,false).length)return [p[0],p[1],floor];
    }
    throw Error('V místnosti nebylo nalezené místo s podlahou a dostatečnou výškou pro nastavenou výšku očí.');
  }
  function jump(roomId){const area=r=>Math.abs(r.polygon.reduce((s,p,i)=>s+p[0]*r.polygon[(i+1)%r.polygon.length][1]-p[1]*r.polygon[(i+1)%r.polygon.length][0],0));
    const r=rooms().find(r=>r.id===roomId)||rooms().slice().sort((a,b)=>a.elevation-b.elevation||area(b)-area(a))[0];
    if(!r)throw Error('Nejprve vytvořte místnosti modelu.');
    const label=getDocument().zone_view?.labels.find(l=>l.zone_id===r.id||l.parts?.some(p=>p.source_zone_id===r.id));
    const anchor=label?.parts?.find(p=>p.source_zone_id===r.id)?.point||label?.point;
    const p=roomSpawn(r,anchor);camera.position.set(p[0],p[2]+eyeHeight,-p[1]);pitch=0;
    // Face open space rather than a wall immediately in front of the entry point.
    const walls=getMeshes().filter(m=>['facade','partition'].includes(m.userData.kind));let distance=-1;
    for(let i=0;i<16;i++){const angle=i*Math.PI/8;ray.set(camera.position,new THREE.Vector3(-Math.sin(angle),0,-Math.cos(angle)));ray.near=0;ray.far=12;
      const length=ray.intersectObjects(walls,false)[0]?.distance??12;if(length>distance){distance=length;yaw=angle;}
    }orientation();publish();
  }
  function stop(){if(!active)return;active=false;keys.clear();drag=null;stamp=0;orbit.enabled=true;
    camera.position.copy(saved.position);camera.quaternion.copy(saved.quaternion);camera.fov=saved.fov;camera.near=saved.near;camera.updateProjectionMatrix();orbit.target.copy(saved.target);orbit.update();publish();
  }
  function start(roomId){if(active){jump(roomId);return;}
    saved={position:camera.position.clone(),quaternion:camera.quaternion.clone(),target:orbit.target.clone(),fov:camera.fov,near:camera.near};
    // Drain OrbitControls damping before disabling it; otherwise exit can jump.
    const damping=orbit.enableDamping;orbit.enableDamping=false;orbit.update();orbit.enableDamping=damping;
    orbit.enabled=false;active=true;camera.fov=68;camera.near=.035;camera.updateProjectionMatrix();yaw=0;pitch=0;
    try{jump(roomId);element.focus({preventScroll:true});}catch(e){stop();throw e;}
  }
  function floorHeight(p,oldFoot){ray.set(new THREE.Vector3(p.x,oldFoot+.46,p.z),down);ray.near=0;ray.far=.95;
    const floors=getMeshes().filter(m=>['slab','stair','terrain','map-terrain','floor'].includes(m.userData.kind));
    const hit=ray.intersectObjects(floors,false).find(h=>Math.abs(normalY(h))>.45);
    if(hit)return hit.point.y;
    // An exterior doorway may meet terrain below the slab rather than another
    // room's floor. Only real terrain outside the envelope gets the longer ray.
    if(outside(p)){ray.far=2;return ray.intersectObjects(getMeshes().filter(m=>['terrain','map-terrain','preview-ground'].includes(m.userData.kind)),false).find(h=>Math.abs(normalY(h))>.45)?.point.y;}
  }
  function goOutside(){const d=getDocument(),reg=d.site_context?.registration,points=reg?.source_points||d.building?.input_rooms?.[0]?.polygon||rooms()[0]?.polygon;
    if(!points?.length)throw Error('Chybí obrys pro umístění venkovního pohledu.');
    const i=(reg?.front_edge||0)%points.length,a=points[i],b=points[(i+1)%points.length],length=Math.hypot(b[0]-a[0],b[1]-a[1]);
    if(!length)throw Error('Nelze určit směr průčelí.');
    const sign=Math.sign(points.reduce((s,p,i)=>s+p[0]*points[(i+1)%points.length][1]-p[1]*points[(i+1)%points.length][0],0))||1;
    const nx=(b[1]-a[1])/length*sign,ny=-(b[0]-a[0])/length*sign,x=(a[0]+b[0])/2+nx*2,y=(a[1]+b[1])/2+ny*2;
    ray.set(new THREE.Vector3(x,1000,-y),down);ray.near=0;ray.far=2000;
    const hit=ray.intersectObjects(getMeshes().filter(m=>['terrain','map-terrain','preview-ground'].includes(m.userData.kind)),false).find(h=>Math.abs(normalY(h))>.45);
    if(!hit)throw Error('Pod vybraným venkovním místem není terén. Použijte volnou kontrolu výšky nebo doplňte okolí.');
    camera.position.set(x,hit.point.y+eyeHeight,-y);yaw=Math.atan2(nx,-ny);pitch=0;followFloor=true;orientation();publish();element.focus({preventScroll:true});
  }
  function blocked(from,to){if(!collisions)return false;const delta=to.clone().sub(from),distance=delta.length();if(distance<1e-8)return false;
    const direction=delta.normalize(),side=new THREE.Vector3(direction.z,0,-direction.x).multiplyScalar(.16);
    const walls=getMeshes().filter(m=>['facade','partition','window','neighbor'].includes(m.userData.kind));
    for(const h of [.25,1.05])for(const offset of [new THREE.Vector3(),side,side.clone().negate()]){
      ray.set(new THREE.Vector3(from.x,from.y-eyeHeight+h,from.z).add(offset),direction);ray.near=0;ray.far=distance+.18;
      if(ray.intersectObjects(walls,false).some(hit=>hit.face&&Math.abs(normalY(hit))<.65))return true;
    }return false;
  }
  function tick(now){if(!active)return;const dt=stamp?Math.max(0,Math.min(.05,(now-stamp)/1000)):0;stamp=now;
    if(keys.has('ArrowLeft'))yaw+=dt*1.5;if(keys.has('ArrowRight'))yaw-=dt*1.5;orientation();
    let f=Number(keys.has('KeyW')||keys.has('ArrowUp')||keys.has('forward'))-Number(keys.has('KeyS')||keys.has('ArrowDown')||keys.has('back'));
    let s=Number(keys.has('KeyD')||keys.has('right'))-Number(keys.has('KeyA')||keys.has('left'));
    const n=Math.max(1,Math.hypot(f,s)),speed=speedMps*(keys.has('ShiftLeft')||keys.has('ShiftRight')?2.5:1)*dt;
    const delta=new THREE.Vector3((-Math.sin(yaw)*f+Math.cos(yaw)*s)/n*speed,0,(-Math.cos(yaw)*f-Math.sin(yaw)*s)/n*speed);
    const vertical=Number(keys.has('KeyE')||keys.has('up'))-Number(keys.has('KeyQ')||keys.has('down'));
    if(vertical){followFloor=false;camera.position.y+=vertical*speed;}
    // Small independent axis steps allow sliding along walls without tunnelling.
    const steps=Math.max(1,Math.ceil(delta.length()/.08));
    for(let step=0;step<steps;step++)for(const axis of ['x','z']){const next=camera.position.clone();next[axis]+=delta[axis]/steps;if(!blocked(camera.position,next)){
      if(followFloor&&delta[axis]){const h=floorHeight(next,camera.position.y-eyeHeight);if(h===undefined)continue;next.y=h+eyeHeight;}
      camera.position.copy(next);
    }}
    if(now-lastPublish>150){lastPublish=now;publish();}
  }
  const editable=e=>e.target?.closest?.('input,textarea,select,[contenteditable="true"]');
  const keydown=e=>{if(!active||editable(e))return;if(e.code==='Escape'){e.preventDefault();stop();return;}
    if(/^(Key[WASDQE]|Arrow(Up|Down|Left|Right)|Shift(Left|Right))$/.test(e.code)){keys.add(e.code);e.preventDefault();}};
  const keyup=e=>keys.delete(e.code),clear=()=>{keys.clear();drag=null;stamp=0;};
  const escape=e=>{if(active&&e.code==='Escape'){e.preventDefault();stop();}};
  const pointerdown=e=>{if(!active||e.button!==0)return;element.focus({preventScroll:true});drag=[e.clientX,e.clientY];element.setPointerCapture(e.pointerId);e.preventDefault();};
  const pointermove=e=>{if(!active||!drag)return;yaw-=(e.clientX-drag[0])*.004;pitch=THREE.MathUtils.clamp(pitch-(e.clientY-drag[1])*.004,-1.4,1.4);drag=[e.clientX,e.clientY];orientation();};
  const pointerup=()=>{drag=null;};
  element.addEventListener('keydown',keydown);window.addEventListener('keydown',escape);window.addEventListener('keyup',keyup);window.addEventListener('blur',clear);element.addEventListener('blur',clear);
  element.addEventListener('pointerdown',pointerdown);element.addEventListener('pointermove',pointermove);element.addEventListener('pointerup',pointerup);element.addEventListener('pointercancel',pointerup);
  const visibility=()=>{if(document.hidden)clear();};document.addEventListener('visibilitychange',visibility);
  return {start,stop,jump,goOutside,restoreView(view){if(!active)start();eyeHeight=view.eyeHeight||1.65;camera.position.set(view.position[0],view.position[2]+eyeHeight,-view.position[1]);yaw=THREE.MathUtils.degToRad(view.yaw_deg);pitch=THREE.MathUtils.degToRad(view.pitch_deg||0);orientation();publish();element.focus({preventScroll:true});},tick,state,get active(){return active;},move(key,pressed){if(pressed){keys.add(key);element.focus({preventScroll:true});}else keys.delete(key);},
    configure(options){if(options.speedMps!==undefined)speedMps=THREE.MathUtils.clamp(Number(options.speedMps)||3.4,1,8);if(options.collisions!==undefined)collisions=!!options.collisions;if(options.followFloor!==undefined)followFloor=!!options.followFloor;if(options.eyeHeight!==undefined){const foot=camera.position.y-eyeHeight;eyeHeight=THREE.MathUtils.clamp(Number(options.eyeHeight)||1.65,1.1,2.1);camera.position.y=foot+eyeHeight;}publish();},
    destroy(){stop();element.removeEventListener('keydown',keydown);window.removeEventListener('keydown',escape);window.removeEventListener('keyup',keyup);window.removeEventListener('blur',clear);element.removeEventListener('blur',clear);element.removeEventListener('pointerdown',pointerdown);element.removeEventListener('pointermove',pointermove);element.removeEventListener('pointerup',pointerup);element.removeEventListener('pointercancel',pointerup);document.removeEventListener('visibilitychange',visibility);}};
}
