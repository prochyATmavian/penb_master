"""Build explicit photographic estimates on top of the preserved fire-station recipe."""
import copy,json,math
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/vranov-hasicka-other-facades'

def make(doc):
    r=copy.deepcopy(doc['reconstruction']['document_recipe']['parameters'])
    assets={e['filename']:e['id'] for e in doc['evidence']}
    b=next(b for b in r['blocks'] if b['id']=='hz-north')
    room=next(b for b in doc['rooms'] if b['id']=='hz-north')
    # This is one observed two-leaf opening. Metrical location/size are declared estimates.
    wall=4;a=np.array(room['polygon'][wall]);end=np.array(room['polygon'][(wall+1)%len(room['polygon'])]);axis=(end-a)/np.linalg.norm(end-a)
    width,height,sill=2.0,0.9,2.5
    center_x=-3.5;offset=(center_x-a[0])/axis[0]-width/2
    ref=dict(asset_id=assets['municipal-2022-north-window-crop.png'],page=1,basis='inferred',
        observation='Jedno dvoukřídlé boční okno je viditelné uvnitř severní (levé) garáže přes otevřená vrata na obecním snímku img=2318, Kácení máje 2022. Zachovaný výřez neobsahuje osoby. Pohled ze západu do garáže ukazuje levou, tedy severní obvodovou stěnu.',
        uncertainty='Perspektivní pohled přes vrata má zakrytý horní okraj. Poloha středu X=-3,5 m, šířka 2,0 m, výška 0,9 m a parapet 2,5 m jsou pracovní odhady, nikoli změřené kóty. Pracovní interval: střed X -5 až -2 m, šířka 1,5–2,5 m, výška 0,6–1,2 m, parapet 2,0–3,0 m. Nejde o statistickou přesnost. https://www.vranov.cz/evt_image.php?img=2318')
    b['openings'].append(dict(id='north-garage-side-window',kind='window',wall=wall,offset=float(offset),width=width,height=height,sill=sill,color='#526b72',reference=ref))
    center=a+axis*(offset+width/2);normal=np.array([axis[1],-axis[0]]);yaw=math.degrees(math.atan2(axis[1],axis[0]))
    def frame(id,t,z,w,h):
        xy=center+axis*t+normal*.045
        r['visual_details'].append(dict(id='north-side-window-'+id,name='Bílý rám severního dvoukřídlého okna',block_id='hz-north',kind='frame',center=[float(xy[0]),float(xy[1]),z],size=[w,.06,h],rotation_deg=[0,0,yaw],color='#eceee9',reference=copy.deepcopy(ref)))
    for id,t in [('a',-width/2+.04),('middle',0),('b',width/2-.04)]:frame(id,t,sill+height/2,.075,height)
    for id,z in [('bottom',sill+.04),('top',sill+height-.04)]:frame(id,0,z,width,.075)
    r['scope']+=' Nově jedno boční dvoukřídlé okno severní garáže podle obecní fotografie z roku 2022; jeho rozměry a hloubková poloha jsou označené pracovní odhady.'
    r['state_date']='Průčelí foto 2011/2019–2020; severní okno 2022. Současnost neověřena; geodata 17.10.2026.'
    r['warnings']=[v for v in r['warnings'] if not v.startswith('Boční a zadní otvory nejsou prohlédnuté.')]
    r['warnings'].append('Nově doloženo jedno dvoukřídlé severní okno přes otevřená vrata. Metrická poloha/rozměry jsou odhady s uvedenými pracovními intervaly. Ostatní boční/zadní části a vyšší střední stěny zůstávají neúplně prohlédnuté; další okna nejsou vyloučena.')
    return r

if __name__=='__main__':
    d=json.loads((OUT/'upload-north-window.json').read_text());r=make(d)
    (OUT/'recipe-north-preview.json').write_text(json.dumps(r,ensure_ascii=False,indent=2))
    (OUT/'preview-request.json').write_text(json.dumps([dict(tool='preview_document_building',arguments=dict(project_id=d['id'],expected_revision=d['revision'],recipe=r),output='preview-north')],ensure_ascii=False,indent=2))
