"""Two separately evidenced openings, preserving the north update and the original facade."""
import copy,json,math
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'artifacts/vranov-hasicka-other-facades'

def main():
    d=json.loads((OUT/'before-south-model.json').read_text())['document'];r=copy.deepcopy(d['reconstruction']['document_recipe']['parameters'])
    assets={e['filename']:e['id'] for e in d['evidence']};b=next(b for b in r['blocks'] if b['id']=='hz-south');room=next(b for b in d['rooms'] if b['id']=='hz-south')
    ref=dict(asset_id=assets['school-2024-south-two-windows-crop.png'],page=1,basis='inferred',
        observation='Zachovaný výřez dvou samostatných jižních oken v albu Hasiči – Sovičky 29.5.2024, fotografie 10:16:28. Větší okno má dvě křídla s vodorovným dělením; bližší okno je odděleno plnou stěnou a horní část je v původní fotce uříznutá. Při pohledu ze západu do pravé garáže jde o pravou, jižní obvodovou stěnu. Bílý předmět u podlahy je lednice, ne venkovní dveře.',
        uncertainty='Existence a oddělení dvou otvorů jsou viditelné; absolutní rozměry, poloha od rohu a výška podlahy nebyly změřené. Perspektiva a ořez znemožňují přesné kótování; zadány samostatné pracovní intervaly. Zdroj přes veřejný odkaz školy, prohlížení a ukládání pouze výřezů bez osob výslovně povolil uživatel.')
    specs=[dict(id='south-garage-near-window',wall=3,x=-5.1,width=1.1,height=.9,sill=2.9,cross=False,interval='Blíže průčelí: střed X -5,8 až -4,2 m, šířka 0,7–1,5 m, výška 0,6–1,4 m, parapet 2,4–3,2 m. Horní rám je uříznutý, celková výška zvláště nejistá.'),
           dict(id='south-garage-main-window',wall=4,x=-1.4,width=2.0,height=1.4,sill=2.3,cross=True,interval='Dále od průčelí: střed X -2,8 až 0,5 m, šířka 1,5–2,5 m, výška 1,1–1,8 m, parapet 1,9–2,7 m. Pracovní intervaly nejsou statistická ani geodetická přesnost.')]
    for s in specs:
        a=np.array(room['polygon'][s['wall']]);end=np.array(room['polygon'][(s['wall']+1)%len(room['polygon'])]);axis=(end-a)/np.linalg.norm(end-a);normal=np.array([axis[1],-axis[0]])
        offset=(s['x']-a[0])/axis[0]-s['width']/2;assert offset>=0 and offset+s['width']<np.linalg.norm(end-a)
        source=copy.deepcopy(ref);source['uncertainty']+=' '+s['interval']
        b['openings'].append(dict(id=s['id'],kind='window',wall=s['wall'],offset=float(offset),width=s['width'],height=s['height'],sill=s['sill'],color='#526b72',reference=source))
        center=a+axis*(offset+s['width']/2);yaw=math.degrees(math.atan2(axis[1],axis[0]))
        def frame(id,t,z,w,h):
            xy=center+axis*t+normal*.045
            r['visual_details'].append(dict(id=s['id']+'-'+id,name='Bílý rám jižního okna · fotografický odhad',block_id='hz-south',kind='frame',center=[float(xy[0]),float(xy[1]),z],size=[w,.06,h],rotation_deg=[0,0,yaw],color='#eceee9',reference=copy.deepcopy(source)))
        for id,t in [('a',-s['width']/2+.04),('middle',0),('b',s['width']/2-.04)]:frame(id,t,s['sill']+s['height']/2,.075,s['height'])
        for id,z in [('bottom',s['sill']+.04),('top',s['sill']+s['height']-.04)]:frame(id,0,z,s['width'],.075)
        if s['cross']:frame('transom',0,s['sill']+s['height']/2,s['width'],.065)
    r['scope']+=' Doplněna také dvě samostatná jižní okna z výřezů školní návštěvy 29.5.2024; pohled ukazuje skutečné oddělení otvorů plnou stěnou, horní část předního okna je oříznutá. Model má tři boční okenní otvory, nikoli potvrzeně úplný seznam oken budovy.'
    r['state_date']='Průčelí 2011/2019–2020; severní okno 2022, jižní okna 29.5.2024. Geodata 17.10.2026.'
    r['warnings']=[v for v in r['warnings'] if not v.startswith('Nově doloženo jedno dvoukřídlé severní okno')]
    r['warnings'].append('Fotograficky doložena tři boční okna: jedno severní a dvě jižní. Rozměry/polohy jsou pracovní odhady s intervaly; bližší jižní okno má v původním snímku oříznutý horní okraj. Zadní a vyšší střední fasády nemají úplný pohled, další okna nejsou vyloučena. Uloženy jen schválené výřezy školních snímků bez osob.')
    (OUT/'recipe-south-preview.json').write_text(json.dumps(r,ensure_ascii=False,indent=2))
    (OUT/'preview-south-request.json').write_text(json.dumps([dict(tool='preview_document_building',arguments=dict(project_id=d['id'],expected_revision=d['revision'],recipe=r),output='preview-south')],ensure_ascii=False,indent=2))

if __name__=='__main__':main()
