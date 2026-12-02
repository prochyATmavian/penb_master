import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('../web/zone-labels.js',import.meta.url),'utf8').replace("import * as THREE from 'three';",'');
const {floorLabelPlacement}=await import('data:text/javascript;base64,'+Buffer.from(source).toString('base64'));
const fixtures=[
 {name:'rectangular',polygon:[[0,0],[8,0],[8,5],[0,5]],holes:[],anchor:[4,2.5],contains:(x,y)=>x>0&&x<8&&y>0&&y<5},
 {name:'narrow vertical',polygon:[[0,0],[2,0],[2,12],[0,12]],holes:[],anchor:[1,6],contains:(x,y)=>x>0&&x<2&&y>0&&y<12},
 {name:'concave',polygon:[[0,0],[8,0],[8,2],[2,2],[2,8],[0,8]],holes:[],anchor:[1,4],contains:(x,y)=>x>0&&x<8&&y>0&&y<8&&(x<2||y<2)},
 {name:'courtyard',polygon:[[0,0],[10,0],[10,10],[0,10]],holes:[[[3,3],[7,3],[7,7],[3,7]]],anchor:[1.5,5],contains:(x,y)=>x>0&&x<10&&y>0&&y<10&&!(x>=3&&x<=7&&y>=3&&y<=7)},
];
for(const fixture of fixtures)for(const aspect of [2,3.5,5]){
 const p=floorLabelPlacement(fixture,fixture.anchor,aspect);assert(p&&p.width>0&&p.height>0,'Every room has lettering');
 for(let i=0;i<=20;i++)for(let j=0;j<=20;j++){
  const x=(i/20-.5)*p.width,y=(j/20-.5)*p.height,c=Math.cos(p.angle),s=Math.sin(p.angle);
  assert(fixture.contains(p.point[0]+x*c-y*s,p.point[1]+x*s+y*c),`Lettering stays inside ${fixture.name}, including its courtyard`);
 }
 if(fixture.name==='narrow vertical')assert.equal(p.angle,Math.PI/2,'Use the long axis of a narrow room');
 console.log(`${fixture.name}, aspect ${aspect}: lettering fits entirely on its own floor`);
}
