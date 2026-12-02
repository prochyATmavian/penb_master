import assert from 'node:assert/strict';
import test from 'node:test';
import * as THREE from 'three';
import {containsPoint,walkSpawn,createWalkthrough} from '../web/walkthrough.js';

const room={id:'r1',name:'Lower',polygon:[[0,0],[8,0],[8,8],[0,8]],elevation:0,story:0};
class Surface extends EventTarget {focus(){this.focused=true;}setPointerCapture(){} }
function setup(parts=[]){
  globalThis.window=new EventTarget();globalThis.document=new EventTarget();document.hidden=false;
  const element=new Surface(),camera=new THREE.PerspectiveCamera(38,1,.1,1000);camera.position.set(18,16,20);
  const orbit={target:new THREE.Vector3(1,1,1),enabled:true,enableDamping:true,update(){}},original=camera.position.clone();
  const floor=new THREE.Mesh(new THREE.BoxGeometry(30,.1,30),new THREE.MeshBasicMaterial({side:THREE.DoubleSide}));floor.position.y=-.05;floor.userData.kind='slab';
  const meshes=[floor,...parts];meshes.forEach(m=>m.updateMatrixWorld());
  let latest;const doc={id:'test',revision:7,rooms:[room],zone_view:{base_rooms:[room],labels:[{zone_id:'r1',point:[2,2,.06],code:'Z01'}]}};
  const walk=createWalkthrough({camera,orbit,element,getDocument:()=>doc,getMeshes:()=>meshes,onChange:s=>latest=s});
  let time=1000;
  const move=(code,seconds=1)=>{const e=new Event('keydown',{cancelable:true});Object.defineProperty(e,'code',{value:code});element.dispatchEvent(e);walk.tick(time);for(let i=1;i<=seconds*100;i++)walk.tick(time+i*10);time+=seconds*1000;const up=new Event('keyup');Object.defineProperty(up,'code',{value:code});window.dispatchEvent(up);};
  return {walk,camera,orbit,original,element,move,get latest(){return latest;}};
}

test('safe floor spawn respects concavity and courtyards without changing model',()=>{
  for(const r of [{...room,polygon:[[0,0],[6,0],[6,1],[1,1],[1,6],[0,6]]},{...room,holes:[[[1,1],[7,1],[7,7],[1,7]]]}]){
    const before=JSON.stringify(r),p=walkSpawn(r,[3,3,0]);assert.equal(containsPoint(p,r),true);assert.equal(JSON.stringify(r),before);
  }
});

test('orbit annotation viewpoint restores the real viewing direction in person mode',()=>{
  const a=setup();a.camera.lookAt(-3,4,2);const direction=a.camera.getWorldDirection(new THREE.Vector3());
  const view=a.walk.state();assert.equal(view.active,false);assert.ok(Math.abs(view.pitch_deg)>10);
  a.walk.restoreView(view);assert.ok(a.camera.getWorldDirection(new THREE.Vector3()).distanceTo(direction)<.002);
  assert.deepEqual(a.camera.position,a.original);a.walk.destroy();
});

test('entry under stairs finds actual headroom instead of placing eyes inside the stair',()=>{
  const ceiling=new THREE.Mesh(new THREE.BoxGeometry(4,.15,8),new THREE.MeshBasicMaterial({side:THREE.DoubleSide}));
  ceiling.position.set(2,1.2,-4);ceiling.userData.kind='stair';
  const a=setup([ceiling]);a.walk.start('r1');
  assert(a.walk.state().position[0]>4,'moves from the low ceiling to the standing-height portion of the same room');
  assert.equal(a.walk.state().room_id,'r1');assert.equal(a.walk.state().position[2],0);a.walk.destroy();
});

test('walking is metric, diagonal speed is normalized, input blur stops motion and exit restores orbit',()=>{
  const a=setup();a.walk.start('r1');assert.equal(a.camera.fov,68);assert.equal(a.orbit.enabled,false);assert.equal(a.latest.zone,'Z01');
  a.move('KeyW');assert.ok(Math.abs(a.camera.position.z+5.4)<.02);assert.ok(Math.abs(a.camera.position.y-1.65)<.001);
  a.element.dispatchEvent(new Event('blur'));const p=a.camera.position.clone();a.walk.tick(3000);assert.deepEqual(a.camera.position,p);
  a.walk.stop();assert.deepEqual(a.camera.position,a.original);assert.equal(a.camera.fov,38);assert.equal(a.orbit.enabled,true);a.walk.destroy();
  const b=setup();b.walk.start('r1');b.walk.move('forward',true);b.walk.move('right',true);b.walk.tick(1000);for(let i=1;i<=100;i++)b.walk.tick(1000+i*10);
  assert.ok(Math.abs(Math.hypot(b.camera.position.x-2,b.camera.position.z+2)-3.4)<.02);b.walk.destroy();
});

test('walls stop the person; inspection bypass is explicit and does not edit geometry',()=>{
  const wall=new THREE.Mesh(new THREE.BoxGeometry(12,3,.12),new THREE.MeshBasicMaterial({side:THREE.DoubleSide}));wall.position.set(3,1.5,-3);wall.userData.kind='partition';
  const a=setup([wall]);a.walk.start('r1');
  const pointer=(type,x)=>{const e=new Event(type);Object.assign(e,{button:0,clientX:x,clientY:0,pointerId:1});a.element.dispatchEvent(e);};
  pointer('pointerdown',0);pointer('pointermove',THREE.MathUtils.degToRad(a.walk.state().yaw_deg)/.004);pointer('pointerup',0);a.move('KeyW',2);assert.ok(a.camera.position.z>-2.8);
  const source=wall.geometry.attributes.position.array.slice();a.walk.configure({collisions:false});a.move('KeyW',2);assert.ok(a.camera.position.z<-4);assert.deepEqual(wall.geometry.attributes.position.array,source);a.walk.destroy();
});

test('steps raise the viewpoint but upper story slabs do not teleport the person',()=>{
  const step=new THREE.Mesh(new THREE.BoxGeometry(6,.2,6),new THREE.MeshBasicMaterial({side:THREE.DoubleSide}));step.position.set(2,.1,-6);step.userData.kind='stair';
  const upper=new THREE.Mesh(new THREE.BoxGeometry(20,.12,20),new THREE.MeshBasicMaterial({side:THREE.DoubleSide}));upper.position.y=3.35;upper.userData.kind='slab';
  const a=setup([step,upper]);a.walk.start('r1');a.move('KeyW',2);assert.ok(Math.abs(a.camera.position.y-1.85)<.001);
  a.move('KeyE');assert.equal(a.walk.state().followFloor,false);assert.ok(a.camera.position.y>3);a.walk.destroy();
});

test('missing floors block a step and Escape returns the saved overview',()=>{
  const a=setup();a.walk.start('r1');a.move('KeyW',10);assert.ok(a.camera.position.z>=-15.02);
  const e=new Event('keydown',{cancelable:true});Object.defineProperty(e,'code',{value:'Escape'});window.dispatchEvent(e);assert.equal(a.walk.active,false);assert.deepEqual(a.camera.position,a.original);a.walk.destroy();
});

test('a doorway continues onto lower exterior terrain and exterior shortcut uses that terrain',()=>{
  const terrain=new THREE.Mesh(new THREE.PlaneGeometry(40,40),new THREE.MeshBasicMaterial({side:THREE.DoubleSide}));terrain.rotation.x=-Math.PI/2;terrain.position.y=-.8;terrain.userData.kind='map-terrain';
  const a=setup([terrain]);
  // Replace only the synthetic room floor with one ending at the real doorway.
  // The renderer produces world-space model vertices, just like this mesh.
  // The first platform is found via a separate minimal setup here.
  a.walk.destroy();
  globalThis.window=new EventTarget();globalThis.document=new EventTarget();document.hidden=false;
  const slab=new THREE.Mesh(new THREE.BoxGeometry(8,.1,8),new THREE.MeshBasicMaterial({side:THREE.DoubleSide}));slab.position.set(4,-.05,-4);slab.userData.kind='slab';
  const camera=new THREE.PerspectiveCamera(),element=new Surface(),meshes=[slab,terrain];meshes.forEach(m=>m.updateMatrixWorld());
  const doc={id:'terrain',revision:1,rooms:[room],building:{input_rooms:[room]},site_context:{registration:{source_points:room.polygon,front_edge:0}},zone_view:{base_rooms:[room],labels:[{zone_id:'r1',point:[4,7.8,0]}]}};
  const orbit={target:new THREE.Vector3(),enabled:true,update(){}};
  const walk=createWalkthrough({camera,orbit,element,getDocument:()=>doc,getMeshes:()=>meshes,onChange(){}});walk.start('r1');
  walk.move('forward',true);walk.tick(1000);for(let i=1;i<=150;i++)walk.tick(1000+i*10);walk.move('forward',false);
  assert.ok(camera.position.z<-8,'can actually walk out through the floor edge');assert.ok(Math.abs(camera.position.y-.85)<1e-6);assert.equal(walk.state().outside,true);
  walk.goOutside();assert.equal(walk.state().outside,true);assert.ok(Math.abs(walk.state().position[2]+.8)<1e-6);walk.destroy();
});

test('configurable boost remains blocked by a thin wall at low frame rates',()=>{
  const wall=new THREE.Mesh(new THREE.BoxGeometry(12,3,.04),new THREE.MeshBasicMaterial({side:THREE.DoubleSide}));wall.position.set(3,1.5,-3);wall.userData.kind='partition';
  const a=setup([wall]);a.walk.start('r1');a.walk.configure({speedMps:8});
  const angle=THREE.MathUtils.degToRad(a.walk.state().yaw_deg);
  for(const [type,x] of [['pointerdown',0],['pointermove',angle/.004],['pointerup',0]]){const e=new Event(type);Object.assign(e,{button:0,clientX:x,clientY:0,pointerId:1});a.element.dispatchEvent(e);}
  a.walk.move('forward',true);const shift=new Event('keydown');Object.defineProperty(shift,'code',{value:'ShiftLeft'});a.element.dispatchEvent(shift);
  for(let i=0;i<50;i++)a.walk.tick(1000+i*50);
  assert.ok(a.camera.position.z>-2.8);a.walk.destroy();
});
