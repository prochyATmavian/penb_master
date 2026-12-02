// A logical multi-level zone keeps its original cells in a floor-specific view.
export function selectFloorView(rooms,baseRooms,groups,labels,floor){
  if(floor==='all')return {rooms,baseRooms,labels};
  const base=baseRooms.filter(r=>String(r.story)===String(floor)),ids=new Set(base.map(r=>r.id));
  const byId=new Map(groups.map(g=>[g.id,g]));
  return {rooms:rooms.filter(r=>String(r.story)===String(floor)||byId.get(r.id)?.member_ids.some(id=>ids.has(id))),
    baseRooms:base,labels:labels.map(l=>l.parts?.length?{...l,parts:l.parts.filter(p=>ids.has(p.source_zone_id))}:l)};
}
