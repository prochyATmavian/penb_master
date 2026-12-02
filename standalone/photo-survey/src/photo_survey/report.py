"""Reviewable source overlays, rectified images, CSV and a standalone HTML report."""
from __future__ import annotations

import base64
import csv
import html
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .evidence import implementation_signature, read_json, sha256, verify_manifest, write_json
from .geometry import intrinsics

COLORS = dict(window="#40d9ff",door="#f9ba55",garage="#fa916a",glazed_door="#c398ff")


def render_view(case, item, view):
    case = Path(case)
    photo = next(p for p in read_json(case/"manifest.json")["photos"] if p["id"]==item["photo_id"])
    out = case/"review";out.mkdir(exist_ok=True)
    with Image.open(case/photo["image"]) as source:
        im = source.copy()
    im.thumbnail((1500,1500),Image.Resampling.LANCZOS)
    width,height = im.size
    draw = ImageDraw.Draw(im)
    def pixel(points):return [(x*width,y*height) for x,y in points]
    if item.get("boundary"):
        points=pixel(item["boundary"])
        draw.line(points+[points[0]],fill="#fbe46a",width=4)
    for guide in item["horizontal_guides"]+item["vertical_guides"]:
        draw.line(pixel(guide),fill="#7deb97",width=2)
    for opening in item.get("openings",[]):
        points=pixel(opening["polygon"])
        draw.line(points+[points[0]],fill=COLORS[opening["kind"]],width=4)
        draw.text(points[0],opening["id"],fill=COLORS[opening["kind"]],stroke_width=1,stroke_fill="#111111")
    for name,segment in item.get("segments",{}).items():
        points=pixel(segment)
        draw.line(points,fill="#ff6385",width=3)
        for x,y in points:draw.ellipse((x-4,y-4,x+4,y+4),fill="#ff6385")
        draw.text(points[0],name,fill="white",stroke_width=1,stroke_fill="#111111")
    annotated=out/f"{item['id']}-annotated.jpg"
    im.save(annotated,quality=94)
    # Undistort before the projective transform. Render at review resolution;
    # original oriented pixels and normalized annotations remain unchanged.
    camera=view["plane"]["camera"]
    fx,fy,cx,cy,k=intrinsics(camera)
    sx=width/camera["width"];sy=height/camera["height"]
    K=np.array([[fx*sx,0,cx*sx],[0,fy*sy,cy*sy],[0,0,1.]])
    with Image.open(case/photo["image"]) as source:
        source.thumbnail((1500,1500),Image.Resampling.LANCZOS)
        array=np.asarray(source.convert("RGB"))
    if k:
        array=cv2.undistort(array,K,np.array([k,0,0,0,0.]))
    plane=view["plane"]
    projective=np.array([plane["u"],plane["v"],plane["normal"]])@np.linalg.inv(K)
    points=[]
    if view.get("boundary"):points+=view["boundary"]
    for opening in view["openings"]:points+=opening["polygon"]
    for segment in view["segments"].values():points+=segment["points"]
    points=np.asarray(points)
    if not len(points):raise ValueError("No renderable points")
    low=points.min(0);high=points.max(0);span=high-low
    factor=1200/max(span)
    margin=35
    size=np.ceil(span*factor+2*margin).astype(int)
    offset=np.array([[factor,0,-low[0]*factor+margin],[0,factor,-low[1]*factor+margin],[0,0,1.]])
    transformed=cv2.warpPerspective(array,offset@projective,tuple(size),borderValue=(27,34,44))
    flat=Image.fromarray(transformed);draw=ImageDraw.Draw(flat)
    for opening in view["openings"]:
        coords=(np.asarray(opening["polygon"])-low)*factor+margin
        points=[tuple(p) for p in coords]
        draw.line(points+[points[0]],fill=COLORS[opening["kind"]],width=3)
    rectified=out/f"{item['id']}-rectified.jpg"
    flat.save(rectified,quality=94)
    return dict(annotated=str(annotated.relative_to(case)),rectified=str(rectified.relative_to(case)))


def build_report(case_dir):
    case=Path(case_dir)
    result=read_json(case/"results.json");recipe=read_json(case/"recipe.json")
    manifest=verify_manifest(case)
    if result["recipe_sha256"]!=sha256(case/"recipe.json") or result["input_signature"]!=manifest["input_signature"] or result["implementation_sha256"]!=implementation_signature():
        raise ValueError("Results are stale; evaluate the current recipe and sources before rendering")
    if recipe.get("map_selection"):
        render_map_selection(case,recipe["map_selection"])
    rendered={item["id"]:render_view(case,item,result["views"][item["id"]]) for item in recipe["views"]}
    write_json(case/"review/images.json",rendered)
    with (case/"measurements.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.writer(stream)
        writer.writerow(["scenario","view","quantity","value","unit","status"])
        for scenario in result["scenarios"]:
            for view_id,view in scenario["views"].items():
                for name,value in (view.get("segments_m") or {}).items():
                    writer.writerow([scenario["id"],view_id,name,value,"m",scenario["status"]])
                for name,value in (view.get("areas") or {}).items():
                    if name.endswith("area") or name.endswith("bound"):
                        writer.writerow([scenario["id"],view_id,name,value,"m²",scenario["status"]])
                for opening in view.get("openings",[]):
                    for key,unit in (("width_m","m"),("height_m","m"),("area_m2","m²")):
                        writer.writerow([scenario["id"],view_id,opening["id"]+":"+key,opening[key],unit,scenario["status"]])
    def esc(value):return html.escape(str(value))
    def img(path):
        encoded=base64.b64encode((case/path).read_bytes()).decode()
        return f'<img loading="lazy" src="data:image/jpeg;base64,{encoded}">'
    cards=[]
    for item in recipe["views"]:
        v=result["views"][item["id"]];paths=rendered[item["id"]]
        cards.append(f'<article><h3>{esc(item["id"])} · {esc(item["photo_id"])}</h3>'
            f'<p>{esc(v["extent_note"])}</p><p class="muted">Odchylka kolmosti vodicích směrů: '
            f'{v["plane"]["orthogonality_deviation_deg"]:.2f}°. Není to odhad přesnosti rozměrů.</p>'
            f'<div class="images">{img(paths["annotated"])}{img(paths["rectified"])}</div>'
            f'<div class="values" data-view="{esc(item["id"])}"></div></article>')
    options="".join(f'<option value="{i}">{esc(s["label"])}</option>' for i,s in enumerate(result["scenarios"]))
    gaps="".join(f"<li>{esc(g)}</li>" for g in result["known_gaps"])
    coverage="".join(f'<tr><td>{esc(c["surface_id"])}</td><td>{esc(c["status"])}</td><td>{esc(c["note"])}</td></tr>' for c in result["coverage"])
    map_data=result.get("map_analysis",{})
    footprint=map_data.get("footprint_area_m2")
    map_html=""
    selection=case/"map/selection-review.jpg"
    if selection.exists():
        map_html=f'<h2>Veřejný půdorys a střecha</h2>{img("map/selection-review.jpg")}<p>© ČÚZK. Vybraný polygon: {esc(map_data.get("target_id"))}. Zastavěná plocha {footprint:.2f} m². Datum snímkování neověřeno. Půdorys není přesný obrys krytiny.</p>'
        plane=map_data.get("roof_plane_candidate",{})
        if plane.get("slope_deg") is not None:
            map_html+=f'<p>DMP: kandidátní rovina se sklonem {plane["slope_deg"]:.1f}° vysvětluje {100*plane["inlier_fraction"]:.0f} % vnitřních vzorků. Nelze ji vztáhnout na celou střechu; skutečná plocha střechy zůstává neurčená.</p>'
    data=json.dumps(result,ensure_ascii=False,allow_nan=False).replace("<","\\u003c")
    document='''<!doctype html><html lang="cs"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Photo Survey – měření budovy</title><style>
body{font:16px/1.5 system-ui,sans-serif;background:#111923;color:#e9eff6;margin:0;padding:30px;max-width:1350px;margin:auto}
h1{font-size:32px}h2{margin-top:36px}article{background:#1c2735;border:1px solid #364658;border-radius:14px;padding:22px;margin:22px 0}
img{max-width:100%;height:auto;border-radius:8px}.images{display:grid;grid-template-columns:1fr 1fr;gap:18px}.images img{max-height:900px;object-fit:contain;background:#111923}
select{font:inherit;padding:12px;width:100%;background:#29394c;color:white;border:1px solid #6e87a4;border-radius:8px}
table{border-collapse:collapse;width:100%;margin:15px 0}th,td{padding:8px;border-bottom:1px solid #405168;text-align:left}a{color:#67d9ff}.muted{color:#aebccc}
.alert{background:#4c2d28;border:1px solid #be7264;padding:18px;border-radius:10px}.alert.ok{background:#203f35;border-color:#6da68d}.grid{display:grid;grid-template-columns:1fr 1fr;gap:20px}code{word-break:break-all}
@media(max-width:750px){body{padding:15px}.images,.grid{grid-template-columns:1fr}h1{font-size:26px}}
</style><h1>Photo Survey · '''+esc(result["address"])+'''</h1>
<p>Samostatný prototyp opakovatelného měření z fotografií. Výsledek je částečný, bez integrace do RE:BUILD. Rozměry jsou pracovní odhady; přesnost není ověřena zaměřením.</p>
<label for="scenario">Zvolit již vypočtený scénář měřítka</label><select id="scenario">'''+options+'''</select><div id="checks" class="alert"></div>
<p class="muted">Žlutě: rozsah vyhodnocované fasády. Zeleně: vodicí přímky pro perspektivu. Růžově: měřené úseky. Modře: okna, fialově: zasklené dveře. Zasklení včetně rámu; nikoli čistá plocha skla.</p>
'''+"".join(cards)+map_html+'''<h2>Pokrytí a chybějící údaje</h2><table><tr><th>Část</th><th>Pokrytí</th><th>Rozsah</th></tr>'''+coverage+'''</table><ul>'''+gaps+'''</ul>
<p>Neúplný inventář: plocha známých otvorů je dolní mez; plocha zbývající stěny je horní mez. Zakryté části nejsou automaticky neprůsvitné. Podíly se vztahují pouze k označenému polygonu.</p>
<p>EXIF ohnisko: provedena citlivost pro ±5 %. Toto rozpětí nezahrnuje chybu označení bodů, reference ani veřejných map a není intervalem spolehlivosti.</p>
<p>Automatické SfM: '''+esc([(c["registered_images"],c["points_count"]) for c in result.get("sfm",{}).get("components",[])])+'''</p>
<p>Zdrojový recept: <a href="recipe.json">recipe.json</a> · <a href="results.json">úplné výsledky</a> · <a href="measurements.csv">CSV</a></p>
<p class="muted">Reprodukční podpis: <code>'''+esc(result["signature"])+'''</code>. Shodný replay ověřuje opakovatelnost, nikoli skutečnou přesnost.</p>
<script>const DATA='''+data+''';
const fmt=(x)=>x==null?'neurčeno':Number(x).toLocaleString('cs-CZ',{maximumFractionDigits:2});
function update(){const s=DATA.scenarios[Number(document.querySelector('#scenario').value)];
const checks=document.querySelector('#checks');checks.classList.toggle('ok',s.checks.length>0&&s.checks.every(c=>c.status==='consistent'));
checks.textContent=s.checks.map(c=>`${c.id}: vypočteno ${fmt(c.predicted_m)} m, srovnávací údaj ${fmt(c.length_m)} m; ${c.status==='conflict'?'ROZPOR':c.status==='consistent'?'soulad v nastavené toleranci':'neurčeno'}.`).join(' ');
for(const el of document.querySelectorAll('[data-view]')){const v=s.views[el.dataset.view];el.replaceChildren();
if(!v.segments_m){el.textContent='Tato rovina není v tomto scénáři propojena s metrickou kotvou.';continue;}
const table=document.createElement('table');for(const [k,n] of Object.entries(v.segments_m)){const r=table.insertRow();r.insertCell().textContent=k;r.insertCell().textContent=fmt(n)+' m';}
if(v.areas){for(const [k,n] of Object.entries({'Celá označená fasáda':v.areas.gross_area,'Známá okna':v.areas.opening_areas.window,'Známé zasklené dveře':v.areas.opening_areas.glazed_door,'Zbývající plocha – horní mez':v.areas.opaque_area_upper_bound})){const r=table.insertRow();r.insertCell().textContent=k;r.insertCell().textContent=fmt(n)+' m²';}
const r=table.insertRow();r.insertCell().textContent='Podíl známých oken / včetně zasklených dveří';r.insertCell().textContent=fmt(v.areas.window_to_wall_ratio*100)+' % / '+fmt(v.areas.window_and_glazed_door_ratio*100)+' %';}
el.append(table);}}
document.querySelector('#scenario').addEventListener('change',update);update();</script></html>'''
    (case/"report.html").write_text(document,encoding="utf-8")
    return str(case/"report.html")


def render_map_selection(case_dir, selection):
    """The same review overlay is produced for every explicitly selected case."""
    from .geodata import inspect_snapshot
    case=Path(case_dir);manifest=read_json(case/"map/manifest.json")
    bbox=manifest["bbox_sjtsk"];width,height=manifest["ortho_size"]
    with Image.open(case/"map/ortho.png") as source:im=source.convert("RGB")
    draw=ImageDraw.Draw(im)
    def pixel(x,y):return ((x-bbox[0])/(bbox[2]-bbox[0])*width,(bbox[3]-y)/(bbox[3]-bbox[1])*height)
    for feature in inspect_snapshot(case):
        selected=feature["id"]==selection["target_id"] and feature["polygon_index"]==selection["polygon_index"]
        color="#ffce39" if selected else "#66f5d2"
        points=[pixel(x,y) for x,y in feature["shell"]]
        draw.line(points+[points[0]],fill=color,width=5 if selected else 3)
        x,y=pixel(*feature["centroid_sjtsk"])
        draw.text((x-24,y),feature["id"],fill=color,stroke_width=1,stroke_fill="black")
    draw.text((25,25),"Selected building: "+selection["target_id"]+" / CUZK",fill="white",stroke_width=1,stroke_fill="black")
    path=case/"map/selection-review.jpg";im.save(path,quality=95)
    return str(path)
