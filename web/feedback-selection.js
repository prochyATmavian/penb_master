// One selection shared by highlighting, copy and the saved annotation.
export function feedbackParts(target){
  if(target?.targets?.length)return target.targets;
  return target?.part_id?[{part_id:target.part_id,part_name:target.part_name,
    room_id:target.room_id,center:target.center,surface_id:target.surface_id}]:[];
}

export function groupFeedbackParts(parts,view){
  if(!parts.length)return null;
  const last=parts.at(-1),center=[0,1,2].map(axis=>parts.reduce((sum,p)=>sum+p.center[axis],0)/parts.length);
  return {...last,center,view,radius_m:1.5,targets:parts,
    part_name:parts.length>1?`Vybrané prvky: ${parts.length}`:last.part_name};
}

export function toggleFeedbackPart(selection,part){
  const parts=feedbackParts(selection);
  const next=parts.some(p=>p.part_id===part.part_id)?parts.filter(p=>p.part_id!==part.part_id):
    [...parts,{part_id:part.part_id,part_name:part.part_name,room_id:part.room_id,center:part.center,surface_id:part.surface_id}];
  if(next.length>100)throw Error('Jedna připomínka může obsahovat nejvýše 100 prvků.');
  return groupFeedbackParts(next,part.view);
}

export function removeFeedbackPart(selection,id){
  return groupFeedbackParts(feedbackParts(selection).filter(p=>p.part_id!==id),selection?.view);
}
