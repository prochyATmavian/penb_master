"""Reproducible, explicitly estimated facade interpretation of public photos.

The saved document recipe and standard offline replay contain all geometry.
Photographs establish visible element existence, not survey accuracy or U values.
"""
import argparse
import copy
import json
import math
from pathlib import Path

import httpx
import numpy as np
from shapely.geometry import Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/vranov-hasicka-model/photo-update'
PID='5b25f488-7f78-4dc9-b8f1-5f153a7015c5'
GALLERY='https://www.vranov.cz/volny-cas/fotogalerie/2020-1/hody-2020-397cs.html'


def make_recipe(doc):
    r=copy.deepcopy(doc['reconstruction']['document_recipe']['parameters'])
    assets={e['filename']:e['id'] for e in doc['evidence']}
    front,whole,close=assets['img-1991.jpg'],assets['img-2004.jpg'],assets['img-2002.jpg']
    derived=json.loads((ROOT/'artifacts/vranov-hasicka-model/geometry-derivation.json').read_text())
    polygon=Polygon(derived['footprint_local'])
    geo=json.loads((ROOT/'artifacts/research/vranov-hasicka/cuzk-context/manifest.json').read_text())
    extent=geo['datasets']['dmp']['extent'];rotation=np.array(derived['rotation_sjtsk_to_local']);origin=np.array(derived['origin_sjtsk'])
    def image_point(local):
        x,y=origin+np.array(local)@rotation
        return [(x-extent['xmin'])/(extent['xmax']-extent['xmin']), (extent['ymax']-y)/(extent['ymax']-extent['ymin'])]
    def ref(asset,observation,uncertainty=None,basis='inferred'):
        return dict(asset_id=asset,page=1,basis=basis,observation=observation,
            uncertainty=uncertainty or 'Rozměry jsou odhady z perspektivních, částečně zakrytých fotografií. Nejde o zaměření. '+GALLERY)
    pale,white,green,glass='#c2dbce','#eceee9','#48685b','#526b72'
    color_ref=ref(front,'Světle zelená omítka průčelí a světlé výplně jsou viditelné na originálu https://www.vranov.cz/evt_image.php?img=1991 .',
        'Barva je grafický odhad ovlivněný osvětlením; přenesení na neviditelné fasády je pracovní předpoklad. Skladba a tepelná izolace se z barvy neurčuje.')
    # Near-frontal photo: central edges x≈490/913 against full facade x≈53/1278.
    # 423 / 1225 * 17.01 ≈ 5.87 m. Outer right corner is at image edge; disclose range.
    central_width=5.9;ridge_y=derived['roof_fit']['ridge_local_y_m']
    low,high=ridge_y-central_width/2,ridge_y+central_width/2
    slope=(derived['roof_fit']['south_slope']+derived['roof_fit']['north_slope'])/2
    rise=slope*central_width/2
    datum=derived['ground_anchor_candidate']['dmr_bpv_m']
    for b,y0,y1 in zip(r['blocks'],[-100,low,high],[low,high,100]):
        p=orient(polygon.intersection(box(-100,y0,100,y1)),sign=1)
        b['trace']['points']=[image_point(v) for v in list(p.exterior.coords)[:-1]]
        b['color']=pale;b['color_reference']=color_ref;b['openings']=[]
        if b['id']=='hz-central':
            b['height']=derived['roof_fit']['ridge_bpv_m']-datum-.15-rise
            b['roof_rise_m']=rise;b['roof_color']='#a36b4d'
            b['roof_color_reference']=ref(whole,'Červenohnědé okraje sedlové střechy a zelené prvky štítu jsou vidět na fotografii https://www.vranov.cz/evt_image.php?img=2004 .','Přesný typ ani materiál krytiny není určený; barevnost je odhad.')
            b['roof_reference']['observation']+=' Fotografické průčelí zpřesňuje šířku středního pásu na pracovní 5,9 m (rozsah 5,4–6,4 m); DMP hřeben a průměrný sklon zachovány.'
        b['reference']['observation']+=' Rozdělení pásů upraveno podle proporcí průčelí na img-1991.jpg; původní obrys RÚIAN zachován.'
        b['reference']['uncertainty']+=' Šířka středu 5,9 m je pracovní fotografický poměr, nikoli nový geodetický rozměr.'
    polys={b['id']:orient(polygon.intersection(box(-100,y0,100,y1)),sign=1) for b,y0,y1 in zip(r['blocks'],[-100,low,high],[low,high,100])}
    assert abs(unary_union(list(polys.values())).area-polygon.area)<1e-7
    def opening(bid,oid,center,width,height,sill,color,asset,what):
        b=next(v for v in r['blocks'] if v['id']==bid);xy=list(polys[bid].exterior.coords)[:-1]
        candidates=[(i,a,c) for i,(a,c) in enumerate(zip(xy,xy[1:]+xy[:1])) if max(a[0],c[0])<-6]
        assert len(candidates)==1
        i,a,c=candidates[0];axis=(np.array(c)-a)/math.dist(a,c)
        t=(center-a[1])/axis[1];offset=t-width/2
        b['openings'].append(dict(id=oid,kind='door',wall=i,offset=offset,width=width,height=height,sill=sill,color=color,
            reference=ref(asset,what+' Existence a typ jsou viditelné; metrické rozměry jsou odvozený pracovní návrh.',
                'Šířka ±0,3 m, výška ±0,3 m; mezní poloha a přesnost podlahy nejsou zaměřené. '+GALLERY)))
    opening('hz-north','north-garage-gate',5.0,4.1,3.95,0,white,front,'Severní (na snímku levá) bílá sekční garážová vrata, návrh 4,1 × 3,95 m.')
    opening('hz-south','south-garage-gate',-6.0,4.0,3.95,0,white,front,'Jižní (na snímku pravá) bílá sekční garážová vrata, návrh 4,0 × 3,95 m.')
    opening('hz-central','central-glazed-entry',-.65,2.1,2.25,.02,white,close,'Prostřední dvoukřídlý prosklený vstup, návrh 2,1 × 2,25 m.')
    opening('hz-central','central-balcony-door',-.65,2.05,2.2,3.35,glass,front,'Horní prosklené balkonové dveře, návrh 2,05 × 2,2 m. Nejde o samostatně doložené běžné okno.')
    details=[]
    # Front wall follows the registered RUIAN line, with visual cuboids outside it.
    north=derived['footprint_local'][0];south=derived['footprint_local'][1]
    m=(north[0]-south[0])/(north[1]-south[1]);q=north[0]-m*north[1];yaw=math.degrees(math.atan(-m))
    def add(oid,name,y,z,width,height,depth=.06,out=.045,color=green,kind='frame',asset=front,block='hz-central',rx=0):
        details.append(dict(id=oid,name=name,block_id=block,kind=kind,center=[m*y+q-out,y,z],size=[depth,width,height],
            rotation_deg=[rx,0,yaw],color=color,reference=ref(asset,name+' podle viditelných prvků na veřejné fotografii.',
                'Grafická aproximace z proporcí, ne zaměřená konstrukce. Zjednodušená hloubka; bez tepelného zapojení. '+GALLERY)))
    # White two-leaf framing; glazed entry uses separate visual glass patches.
    for oid,cy,w,h,z0 in [('entry',-.65,2.1,2.25,.02),('balcony-door',-.65,2.05,2.2,3.35)]:
        for side,yy in [('left',cy-w/2+.04),('middle',cy),('right',cy+w/2-.04)]:
            add(oid+'-frame-'+side,'Bílý rám prosklených dveří',yy,z0+h/2,.075,h,.07,.07,white)
        for side,zz in [('bottom',z0+.04),('top',z0+h-.04),('transom',z0+h*.54)]:
            add(oid+'-'+side,'Vodorovný rám prosklení',cy,zz,w,.075,.07,.075,white)
        if oid=='entry':
            for j,yy in enumerate([cy-w/4,cy+w/4]):
                add('entry-glass-'+str(j),'Prosklení vstupních dveří',yy,z0+1.37,.89,1.48,.035,.035,glass,'panel',close)
                add('entry-glass-bar-'+str(j),'Světlá příčle vstupního prosklení',yy,z0+1.4,.89,.04,.05,.06,white,asset=close)
        else:
            for j,yy in enumerate([cy-w/4,cy+w/4]):
                add('balcony-glass-bar-'+str(j),'Svislá příčle horního prosklení',yy,z0+h/2,.025,h,.05,.075,white)
    # Horizontal seams are visual evidence of sectional doors, not extra openings.
    for label,cy,w,block in [('north',5.0,4.1,'hz-north'),('south',-6.0,4.0,'hz-south')]:
        for j in range(1,10):add(label+'-gate-seam-'+str(j),'Spára sekčních vrat',cy,j*3.95/10,w,.014,.025,.035,'#c7ccc8','panel',block=block)
        for side,yy in [('a',cy-w/2-.04),('b',cy+w/2+.04)]:add(label+'-gate-jamb-'+side,'Světlý rám garážových vrat',yy,1.975,.075,3.95,.07,.045,white,block=block)
    add('balcony-slab','Balkonová deska · obdélníková aproximace',-.65,3.22,2.95,.16,.95,.47,pale,'slab')
    add('balcony-rail','Horní madlo balkonového zábradlí',-.65,4.33,2.84,.055,.045,.94,green)
    for j in range(16):add('balcony-post-'+str(j),'Svislá tyč balkonového zábradlí',-.65-1.4+j*2.8/15,3.82,.026,1.0,.028,.94,green)
    for side,yy in [('n',.77),('s',-2.07)]:
        add('balcony-return-'+side,'Boční madlo balkonového zábradlí',yy,4.33,.05,.05,.94,.47,green)
    central=next(b for b in r['blocks'] if b['id']=='hz-central');top=central['height']+.15
    def beam(oid,y0,z0,y1,z1,color=green,width=.13):
        add(oid,'Zelený prvek štítu · vizuální aproximace',(y0+y1)/2,(z0+z1)/2,math.hypot(y1-y0,z1-z0),width,.11,.075,color,asset=whole,rx=math.degrees(math.atan2(z1-z0,y1-y0)))
    beam('gable-bottom',low,top-.18,high,top-.18)
    beam('gable-rafter-s',low,top, ridge_y,top+rise,color='#7c5f49',width=.16)
    beam('gable-rafter-n',ridge_y,top+rise, high,top,color='#7c5f49',width=.16)
    beam('gable-brace-s',ridge_y,top-.18,ridge_y-1.25,top+rise*.55)
    beam('gable-brace-n',ridge_y,top-.18,ridge_y+1.25,top+rise*.55)
    # Visible dark plinth only on opaque front segments (never over openings).
    spans=[(-8.53731,-8.0),(-4.0,-1.7),(.4,2.95),(7.05,8.47358)]
    for j,(a,b) in enumerate(spans):add('front-plinth-'+str(j),'Tmavší sokl průčelí',(a+b)/2,.16,b-a,.32,.045,.03,'#617367','panel',block='hz-central' if a>-3.49 and b<2.41 else 'hz-north' if a>=2.41 else 'hz-south')
    r['visual_details']=details
    r['scope']='TEST Z VEŘEJNÝCH DAT: obrys RÚIAN 220,355 m², DMP střecha, fotograficky zpřesněná šířka středu ~5,9 m. Průčelí podle veřejných snímků obce: dvě garážová vrata, prosklený vstup a horní balkonové dveře, balkon, rámy, světle zelená fasáda a prvky štítu. Rozměry a barevnost jsou odhady. Skryté otvory a interiér nejsou domyšlené; nejde o schválený tepelný model.'
    r['state_date']='Foto 2011 a galerie 2020 / plakát 2019; současnost neověřena. Geodata 17.10.2026.'
    r['warnings']=[
        'Vnější geometrický návrh z veřejných dat, nikoli zaměření nebo schválený tepelný model.',
        'Existence čtyř předních výplní je fotograficky doložená. Jejich rozměry jsou odhady přibližně ±0,3 m; nezávislé ověření chybí.',
        'Balkon a rámy jsou vizuální aproximace. Půlkruhová hrana skutečného balkonu je nahrazena obdélníkem; hloubka není změřená.',
        'Šířka středního pásu upravena z 6,8 na pracovní 5,9 m podle fotografie (rozsah 5,4–6,4 m); hřeben DMP zachován.',
        'Na průčelí jsou dvě viditelné výškové úrovně výplní; skutečné dělení všech podlaží a vnitřní dispozice zůstává neznámé.',
        'Boční a zadní otvory nejsou prohlédnuté. Nula doplněných bočních oken není potvrzení, že tam žádná nejsou.',
        'Zelená barva skrytých fasád je pracovní přenos viditelného nátěru; fotografie neposkytují materiály, tloušťky ani U.',
        'Galerie Hody 2020 obsahuje plakát s rokem 2019; datum pořízení a dnešní stav neověřené. FVE z roku 2023 se z těchto snímků nedoplňuje.',
        'Pracovní nula je podle DMR dvora; skutečná podlaha a zapuštění nejsou zaměřené. Simulace nebyla spuštěna.'
    ]
    return r,dict(central_width_m=central_width,central_width_working_range_m=[5.4,6.4],opening_working_error_m=.3,
        front_photo_width_px=1280,rough_facade_x_px=[53,1278],central_edges_x_px=[490,913],
        method='Approximate near-frontal photo ratio against registered facade length; not camera-calibrated photogrammetry.',
        source_gallery=GALLERY,source_photo='https://www.vranov.cz/evt_image.php?img=1991',visual_details=len(details))


def main(apply=False):
    OUT.mkdir(exist_ok=True,parents=True)
    with httpx.Client(base_url='http://127.0.0.1:8765',timeout=180) as c:
        def request(method,route,**kwargs):
            res=c.request(method,'/api/projects/'+PID+route,**kwargs)
            if res.is_error:raise RuntimeError(res.text[:3000])
            return res.json()
        doc=request('GET','');recipe,derivation=make_recipe(doc)
        (OUT/'recipe.json').write_text(json.dumps(recipe,ensure_ascii=False,indent=2));(OUT/'photo-derivation.json').write_text(json.dumps(derivation,ensure_ascii=False,indent=2))
        preview=request('POST','/building/document-recipe/preview',json=dict(revision=doc['revision'],recipe=recipe))
        (OUT/'preview.json').write_text(json.dumps(preview,ensure_ascii=False,indent=2))
        assert abs(preview['footprint_area_m2']-220.35505)<.001
        assert len(preview['apertures'])==4
        assert all(p['closure']['boundary_edges']==p['closure']['nonmanifold_edges']==0 for p in preview['parts'])
        print(json.dumps(dict(revision=doc['revision'],parts=len(preview['parts']),openings=len(preview['apertures']),area=preview['footprint_area_m2'],details=len(recipe['visual_details']),applied=apply),ensure_ascii=False))
        if apply:
            doc=request('POST','/building/document-recipe/apply',json=dict(revision=doc['revision'],recipe=recipe))
            reg=json.loads((ROOT/'artifacts/vranov-hasicka-model/map-registration-request.json').read_text());reg['revision']=doc['revision']
            request('POST','/context/preview',json=reg)
            doc=request('POST','/context/apply',json=reg)
            (OUT/'snapshot.json').write_text(json.dumps(doc,ensure_ascii=False,indent=2));print('Applied revision',doc['revision'])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--apply',action='store_true');main(p.parse_args().apply)
