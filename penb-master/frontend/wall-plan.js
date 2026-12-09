// The editor uses metres and zero-based wall indices. SVG has a downward Y axis.
const areaFormat = new Intl.NumberFormat("cs-CZ", {minimumFractionDigits:2, maximumFractionDigits:2});
export const formatArea = value => Number.isFinite(value) ? areaFormat.format(value) : "–";

export function wallPlan(room) {
  const ring = room?.polygon;
  const valid = points => points.length >= 3 && points.every(p => p.length === 2 && p.every(Number.isFinite));
  if (!ring || !valid(ring) || !(room.height > 0)) return null;
  const bounds = axis => {
    const values = ring.map(p => p[axis]);
    const lo = Math.min(...values), hi = Math.max(...values);
    return {size:hi-lo, center:(hi+lo)/2};
  };
  const x = bounds(0), y = bounds(1);
  const signed = ring.reduce((sum,[a,b],i) => {
    const [c,d] = ring[(i+1)%ring.length];
    return sum + a*d - b*c;
  },0);
  if (!signed || !x.size || !y.size) return null;
  const scale = Math.min(232/x.size, 146/y.size);
  const project = ([a,b]) => [140+(a-x.center)*scale, 96-(b-y.center)*scale];
  const outline = [ring,...(room.holes||[]).filter(valid)].map(
    points => "M"+points.map(project).join(" L")+" Z"
  ).join(" ");
  const labels = [], slots = [];
  const walls = ring.map((point,i) => {
    const [a,b] = project(point), [c,d] = project(ring[(i+1)%ring.length]);
    const length = Math.hypot(c-a,d-b);
    const gross = length/scale*room.height;
    const dx = length ? (c-a)/length : 0, dy = length ? (d-b)/length : 0;
    const gap = 14*Math.sign(signed);
    const tx = (a+c)/2 - dy*gap, ty = (b+d)/2 + dx*gap;
    if (length>10 && !labels.some(l=>Math.abs(l.x-tx)<23 && Math.abs(l.y-ty)<15))
      labels.push({x:tx,y:ty,number:i+1});
    let cut = 0, invalid = !length;
    for (const o of room.openings) {
      if (o.wall !== i) continue;
      const start = o.offset*scale, end = start+o.width*scale;
      if (!(o.width>0 && o.height>0 && Number.isFinite(o.offset) && start>=0 &&
          end<=length+1e-5*scale && o.sill+o.height<=room.height+1e-5)) {
        invalid = true;
        continue;
      }
      cut += o.width*o.height;
      slots.push({id:o.id, x1:a+start*dx,y1:b+start*dy,x2:a+end*dx,y2:b+end*dy});
    }
    return {gross,cut,net:gross-cut,invalid:invalid || cut>gross+1e-6};
  });
  return {outline, labels, slots, walls};
}

export const WallPlan = {
  props:["room"],
  computed:{ plan(){ return wallPlan(this.room); } },
  methods:{formatArea},
  template:`
    <section v-if="plan" class="wall-plan" aria-label="Půdorys a plochy stěn">
      <figure>
        <svg viewBox="0 0 280 192" role="img" aria-label="Půdorys zóny s čísly stěn a polohou otvorů">
          <path :d="plan.outline" fill="#f3f5f8" fill-rule="evenodd" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/>
          <line v-for="slot in plan.slots" :key="slot.id" :x1="slot.x1" :y1="slot.y1" :x2="slot.x2" :y2="slot.y2" stroke="var(--blue)" stroke-width="5"/>
          <text v-for="l in plan.labels" :key="l.number" :x="l.x" :y="l.y" dy=".35em" text-anchor="middle" fill="currentColor" font-size="12">{{l.number}}</text>
        </svg>
        <figcaption v-if="plan.slots.length">Okna a dveře</figcaption>
      </figure>
      <div class="wall-data">
        <table>
          <caption>Plochy stěn v m²</caption>
          <thead><tr><th scope="col">Stěna</th><th scope="col">Celkem</th><th scope="col">Otvory</th><th scope="col">Čistá</th></tr></thead>
          <tbody><tr v-for="(w,i) in plan.walls" :key="i">
            <th scope="row">{{i+1}}</th><td>{{formatArea(w.gross)}}</td>
            <td v-if="w.invalid" colspan="2" class="inline-error">Ověřte rozměry</td>
            <template v-else><td>{{formatArea(w.cut)}}</td><td>{{formatArea(w.net)}}</td></template>
          </tr></tbody>
        </table>
        <p>Orientační plochy před zohledněním sousedních zón.</p>
      </div>
    </section>
    <p v-else class="section-hint">Pro náhled zkontrolujte rohy půdorysu a výšku zóny.</p>
  `
};
