// Display helpers only; source points stay normalized to the upright image.
export function photoRectangle(a,b){
 const x0=Math.max(0,Math.min(1,Math.min(a[0],b[0]))),x1=Math.max(0,Math.min(1,Math.max(a[0],b[0])));
 const y0=Math.max(0,Math.min(1,Math.min(a[1],b[1]))),y1=Math.max(0,Math.min(1,Math.max(a[1],b[1])));
 return x1-x0>=.004&&y1-y0>=.004?[[x0,y0],[x1,y0],[x1,y1],[x0,y1]]:[];
}
export function photoTarget(targets,partId){return (targets||[]).find(t=>t.part_ids.includes(partId))||null;}
export function photoModelHit(parts,id,point){
 const part=(parts||[]).find(p=>p.id===id),host=part?.details?.host_opening_id;
 if(part?.kind==='frame'&&part.details?.visual_only&&host&&(parts||[]).some(p=>p.id===host&&['window','door'].includes(p.kind)))return {part_id:host,point:null};
 return {part_id:id,point:point||null};
}
export function targetPhotos(annotations,partIds){return new Set((annotations||[]).filter(a=>!a.archived&&a.part_ids.some(id=>partIds.includes(id))).map(a=>a.asset_id));}
// Empty region means a whole-photo correspondence, never a missing building outline.
export function photoRegion(annotation){return annotation.region?.length?annotation.region:[[0,0],[1,0],[1,1],[0,1]];}
export function photoAssignedParts(annotations,assetId){return [...new Set((annotations||[]).filter(a=>a.asset_id===assetId&&!a.archived&&a.current!==false).flatMap(a=>a.part_ids||[]))];}

export function photoPolygon(points){
 const ring=points.map(p=>[...p]),same=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1])<1e-9;
 if(ring.length>1&&same(ring[0],ring.at(-1)))ring.pop();
 if(ring.length<3||ring.length>100||ring.some(p=>p.length!==2||p.some(v=>!Number.isFinite(v)||v<0||v>1)))throw Error('Obrys vyžaduje 3 až 100 bodů uvnitř fotografie.');
 const cross=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]);
 const intersects=(a,b,c,d)=>Math.max(Math.min(a[0],b[0]),Math.min(c[0],d[0]))<=Math.min(Math.max(a[0],b[0]),Math.max(c[0],d[0]))+1e-12&&Math.max(Math.min(a[1],b[1]),Math.min(c[1],d[1]))<=Math.min(Math.max(a[1],b[1]),Math.max(c[1],d[1]))+1e-12&&cross(a,b,c)*cross(a,b,d)<=1e-12&&cross(c,d,a)*cross(c,d,b)<=1e-12;
 for(let i=0;i<ring.length;i++){
  if(same(ring[i],ring[(i+1)%ring.length]))throw Error('Dva sousední body obrysu se překrývají.');
  for(let j=i+1;j<ring.length;j++)if(j!==i+1&&!(i===0&&j===ring.length-1)&&intersects(ring[i],ring[(i+1)%ring.length],ring[j],ring[(j+1)%ring.length]))throw Error('Obrys se protíná. Vraťte poslední bod a opravte jej.');
 }
 const area=Math.abs(ring.reduce((s,p,i)=>s+p[0]*ring[(i+1)%ring.length][1]-ring[(i+1)%ring.length][0]*p[1],0))/2;
 if(area<.00001)throw Error('Vyznačená plocha je příliš malá.');
 return ring;
}
