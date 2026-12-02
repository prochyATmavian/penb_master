// Display existing correspondences only. Navigation never saves or confirms one.
export function sectionWallLinks(workspace,sectionId,planId=null){
 const views=new Map((workspace?.views||[]).map(v=>[v.id,v])),features=new Map((workspace?.features||[]).map(f=>[f.id,f]));
 if(views.get(sectionId)?.kind!=='section')return [];
 return (workspace?.links||[]).filter(l=>{
  const wall=features.get(l.plan_wall_id);
  return l.section_view_id===sectionId&&l.status!=='rejected'&&wall?.kind==='wall'&&views.get(wall.view_id)?.kind==='plan'&&(!planId||wall.view_id===planId);
 });
}
export function displayedSectionLink(workspace,sectionId,planId,current,strictPlan=false){
 const choices=sectionWallLinks(workspace,sectionId),own=choices.filter(l=>workspace.features.find(f=>f.id===l.plan_wall_id)?.view_id===planId);
 return own.find(l=>l.id===current?.id)||own.find(l=>l.plan_wall_id===current?.plan_wall_id)||own[0]||(!strictPlan?choices[0]:null)||null;
}

export function wallSectionLinks(workspace,wallId){
 return (workspace?.views||[]).filter(v=>v.kind==='section').flatMap(v=>sectionWallLinks(workspace,v.id)).filter(l=>l.plan_wall_id===wallId);
}
export function perimeterWallFeatures(workspace,planId,perimeters){
 return (perimeters?.[planId]||[]).flatMap(entry=>{
  const f=workspace.features.find(f=>f.id===entry.feature_id);if(!f||f.view_id!==planId)return [];
  return [{...f,points:entry.parts[0],display_parts:entry.parts,segments:entry.parts.map((p,i)=>({index:i,a:p[0],b:p[p.length-1],dimension:{value_m:null,method:'derived',source_note:'Vnější úsek obvodu půdorysu.'}}))}];
 });
}
export function preciseWallHighlight(workspace,link,wallId=link?.plan_wall_id,viewId=link?.section_view_id){
 if(!link?.section_highlight||link.plan_wall_id!==wallId||link.section_view_id!==viewId||link.section_highlight.plan_wall_id!==wallId||link.section_highlight.section_view_id!==viewId)return null;
 const view=workspace.views.find(v=>v.id===link.section_view_id);
 return view&&workspace.source_hashes?.[view.asset_id]===link.section_highlight.source_sha256?link.section_highlight:null;
}

export function sectionShapePath(shape){
 return [shape.points,...(shape.holes||[])].map(ring=>'M'+ring.map(p=>p.join(' ')).join(' L')+' Z').join(' ');
}
export function displayedWallLink(workspace,wallId,currentId=null,point=null){
 const wall=workspace?.features.find(f=>f.id===wallId),a=wall?.points?.[0],b=wall?.points?.[1];
 const covered=l=>{
  if(!point||!l.plan_segments?.length||!a||!b)return true;
  const dx=b[0]-a[0],dy=b[1]-a[1],n=Math.hypot(dx,dy);if(!n)return false;
  const station=p=>((p[0]-a[0])*dx+(p[1]-a[1])*dy)/n,s=station(point);
  return l.plan_segments.some(segment=>{const ends=segment.map(station);return s>=Math.min(...ends)-1&&s<=Math.max(...ends)+1;});
 };
 const choices=wallSectionLinks(workspace,wallId).filter(covered);
 return choices.find(l=>l.id===currentId)||choices.find(l=>l.section_highlight)||choices[0]||null;
}
