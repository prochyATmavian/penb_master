export const extractionCategories={building:'Budova a rozsah',geometry:'Půdorysy a výšky',constructions:'Stěny, střechy a podlahy',openings:'Okna a dveře',systems:'Technická zařízení',operation:'Provoz a spotřeby',other:'Další údaje'};
export function extractionState(f){
 if(f.disposition==='exclude')return 'excluded';
 if(f.transfer_status==='stale')return 'stale';
 return f.status;
}
export function extractionCounts(facts){
 const out={known:0,todo:0,conflict:0};
 for(const f of facts||[]){const s=extractionState(f);if(s==='excluded')continue;if(s==='documented')out.known++;else if(s==='conflict')out.conflict++;else out.todo++;}
 return out;
}
export function extractionFacts(facts,filter='all',category=''){
 return (facts||[]).filter(f=>(!category||(f.category||'other')===category)&&(filter==='all'||filter==='known'&&extractionState(f)==='documented'||filter==='conflict'&&extractionState(f)==='conflict'||filter==='todo'&&['missing','estimated','stale'].includes(extractionState(f))));
}
export function extractionValue(f){
 if(f.display_value)return f.display_value;
 if(f.value==null)return 'V podkladech nedoloženo';
 if(typeof f.value==='boolean')return f.value?'Ano':'Ne';
 if(typeof f.value==='number')return f.value.toLocaleString('cs-CZ')+(f.unit&&!['popis','boolean'].includes(f.unit)?' '+f.unit:'');
 if(typeof f.value==='string')return f.value;
 if(Array.isArray(f.value)&&f.value.every(v=>typeof v!=='object'))return f.value.join(', ');
 return 'Podrobné hodnoty ve zdroji';
}
