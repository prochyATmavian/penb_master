"""Prepare complete source/geometry/environment reviews after the inspected window change."""
import copy,json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'artifacts/vranov-hasicka-other-facades'

def main():
    d=json.loads((OUT/'before-final-review.json').read_text())['document'];pid=d['id'];rev=d['revision']
    old=json.loads((OUT/'before.json').read_text())['document'];coverage=json.loads((OUT/'coverage-before.json').read_text())
    asset=next(e['id'] for e in d['evidence'] if e['filename']=='municipal-2022-north-window-crop.png')
    sources=copy.deepcopy(coverage['sources'])
    sources.append(dict(id='municipal-north-window-2022',kind='photo',asset_ids=[asset],bundle_id=None,
        urls=['https://www.vranov.cz/volny-cas/fotogalerie/2022-1/kaceni-maje-2022-572cs.html','https://www.vranov.cz/evt_image.php?img=2318'],
        publisher='Obec Vranov',captured='2022 podle názvu galerie; vloženo 31.10.2022, nezávislé EXIF datum neověřeno.',retrieved='2026-10-17',
        license='Veřejná obecní fotografie; místní výřez pro analýzu. Licence ČÚZK nepokrývá tuto fotografii.',
        identity_basis='Stejné světle zelené západní průčelí, levá severní vrata, navazující střední část a okolní dláždění jako na fotografiích 1991/2004. Výřez pochází z konkrétního originálu img=2318.',
        use='geometry',note='Výřez severní stěny viděné přes otevřená severní vrata: jedno dvoukřídlé okno. Původní snímek není severní ortogonální pohled, horní hrana zakrytá vraty; rozměry a vzdálenost od rohu odhadnuté. Uložen pouze výřez bez osob.'))
    school_assets=[e['id'] for e in d['evidence'] if e['filename'].startswith('school-2024-') or e['filename']=='school-crops-provenance.txt']
    primary=next(e['id'] for e in d['evidence'] if e['filename']=='school-2024-south-two-windows-crop.png')
    sources.append(dict(id='school-south-windows-2024',kind='photo',asset_ids=school_assets,bundle_id=None,
        urls=['https://www.skolavranov.cz/materska-skola/fotogalerie-ms/skolni-rok-2023-2024/',
              'https://photos.google.com/share/AF1QipMgfUTjNWcsCtXex6z8R74pi5mAHQuXlMP3Gvy3RzrFjNtlh422-ZdbM3ulUBp4Eg?key=dUFicUhnaVlVbjhCSm41bW9BOHA2N0U3ZWRQc0Fn'],
        publisher='ZŠ a MŠ Vranov · veřejně odkazované album fotografie školka',captured='29.5.2024 podle názvu alba a popisů snímků 10:03:38, 10:11:08, 10:16:28; nezávislý EXIF originálu nearchivován.',retrieved='2026-10-17',
        license='Autorské fotografie školy. Uživatel povolil prohlížení konkrétního alba a lokální výřezy budovy bez osob; nejde o otevřenou licenci k dalšímu zveřejnění.',
        identity_basis='Odkaz přímo ze stránky místní ZŠ/MŠ, stejné zelené průčelí a dláždění, pravá garáž s Tatrou a navazující hlavní vstup jako na ověřených obecních snímcích. Směr dovnitř ze západu určuje pravou jižní stěnu.',
        use='geometry',note='Tři skutečné výřezy bez osob a textové souřadnice ořezů. Poslední záběr prokázal dvě samostatná okna oddělená zděným pilířem: větší čtyřpolové dále od vrat a bližší částečně oříznuté. Celé fotografie se nearchivují. Jedno pole ani jeden záběr nesmí být započítán jako další samostatné okno.'))
    sources.append(dict(id='searched-municipal-galleries',kind='photo',asset_ids=[],bundle_id=None,
        urls=['https://www.vranov.cz/volny-cas/fotogalerie/2019/ostatky-2019-450cs.html','https://www.vranov.cz/volny-cas/fotogalerie/2020-1/ostatky-2020-396cs.html','https://www.vranov.cz/volny-cas/fotogalerie/2020-1/vranov-pod-snehem-414cs.html','https://www.vranov.cz/volny-cas/fotogalerie/fotky-obce/obec-29cs.html','https://www.vranov.cz/volny-cas/fotogalerie/2006/zehnani-praporu-39cs.html','https://www.vranov.cz/obec/panorama-360/'],
        publisher='Obec Vranov',captured=None,retrieved='2026-10-17',license='Různí autoři obecních fotografií; nerepublikováno jako modelová evidence.',
        identity_basis='Prohlédnuty kontaktní přehledy skutečných obecních galerií a panorama u kostela; snímky jiných domů nebyly přisouzeny hasičce.',
        use='rejected',note='Celkem 137 snímků vybraných galerií plus náhled panoramatu; další použitelný metrický pohled na jižní/východní fasádu nenalezen. Kácení máje s použitelným severním oknem je evidováno zvlášť.'))
    faces=copy.deepcopy(coverage['facades'])
    for f in faces:
        f['face_id']=f.pop('id')
        for key in ['a','b','length_m','azimuth_deg','direction','scope']:f.pop(key,None)
        if f['face_id']=='face-73c61d7c3da4':
            f.update(visibility='partial',openings='partial',source_ids=['municipal-north-window-2022'],
                observation='Jedno boční dvoukřídlé okno severní garáže je viditelné přes západní vrata; vloženo jako skutečný otvor a samostatné rámy.',
                uncertainty='Jde o částečný pohled zevnitř, horní hrana je zakrytá. Poloha/rozměry jsou pracovní odhad; celý severní bok ve všech výškách nebyl prohlédnut.',
                next_action='Při dostupnosti ověřit vnější severní pohled, rozměry a vzdálenost okna od rohu.')
        if f['face_id'] in ('face-1b36a37b90d8','face-9c8dfbda6de6'):
            f.update(visibility='partial',openings='partial',source_ids=['school-south-windows-2024'],
                observation='Dvě samostatná jižní okna jsou vidět z pravé garáže, oddělená plnou zděnou stěnou. Bližší leží v kratším západním úseku, větší dále na delším úseku; vloženy skutečné otvory s rámy.',
                uncertainty='Výhled zevnitř není úplný snímek fasády; horní část bližšího okna je oříznutá. Rozměry a poloha od rohu jsou odhady, ne kamera-kalibrované zaměření.',
                next_action='Při možnosti ověřit rozměry a polohu jedním vnějším jižním snímkem; zbývající úrovně a zadní část ponechat neznámé.')
    gaps=['Doplněna tři doložená boční okna: jedno severní a dvě jižní. Úplný počet a poloha zbývajících oken budovy nejsou ověřené.',
          'Východní fasáda a vyšší střední boční stěny nad garážemi nemají úplný dostupný pohled. Nejde o potvrzeně bezokenné plochy.',
          'Podklady jsou historické z více let. Současná podoba a případné změny po květnu 2024 nejsou ověřené.']
    items=copy.deepcopy(old['reconstruction']['evidence_review']['items'])
    missing=next(i for i in items if i['id']=='openings')
    missing.update(description='Úplný seznam bočních a zadních otvorů zůstává nezjištěný; jedno severní a dvě jižní okna jsou nově doložená samostatně.',
        uncertainty='Fotografie přes otevřená vrata dokládají tři boční otvory, nikoli celý inventář oken. Zbylé neviděné části včetně vyššího středu zůstávají neznámé.')
    refs=[dict(asset_id=asset,page=1)]
    items.extend([
        dict(id='north-window-existence',topic='openings',status='documented',description='Na severní obvodové stěně levé garáže je vidět jedno dvoukřídlé okno.',value='Jedno okno se dvěma poli, nikoli dvě doložená samostatná stavební okna.',basis='document',uncertainty='Existence je doložená v zachyceném historickém stavu. Horní okraj a celá fasáda nejsou vidět.',next_action='Při aktuální fotografii ověřit změny a úplnost severní strany.',priority='medium',affects='both',source_refs=refs,element_ids=['north-garage-side-window']),
        dict(id='north-window-dimensions',topic='openings',status='estimated',description='Metrické osazení severního okna podle částečného perspektivního pohledu.',value='Pracovně šířka 2,0 m, výška 0,9 m, parapet 2,5 m, střed X=-3,5 m.',basis='inference',uncertainty='Pracovní intervaly: šířka 1,5–2,5 m, výška 0,6–1,2 m, parapet 2,0–3,0 m, střed X -5 až -2 m. Nejde o statistickou ani zaměřenou přesnost; poloha od zadního rohu není přímo změřitelná. DMR u okna má pracovní terén Z přibližně 0,1–0,2 m, okno není v tomto scénáři zasazené do svahu.',next_action='Jedním vnějším snímkem a kontrolním rozměrem zpřesnit polohu a velikost.',priority='high',affects='both',source_refs=refs,element_ids=['north-garage-side-window'])])
    items.extend([
        dict(id='south-window-existence',topic='openings',status='documented',description='Dvě samostatná okna jižní garáže, oddělená plnou stěnou; počet ověřen více záběry.',value='Dále od vrat větší dvoukřídlé okno s příčlí, blíže vrat druhý samostatný otvor s oříznutým horním rámem. Jednotlivá skla nejsou samostatná okna.',basis='document',uncertainty='Doložený je zachycený stav z 29.5.2024 a oddělení otvorů, nikoli dnešní úplnost. Předmět u podlahy je lednice; další venkovní dveře nebyly domyšlené.',next_action='Později vnějším pohledem ověřit celou jižní fasádu.',priority='medium',affects='both',source_refs=[dict(asset_id=primary,page=1)],element_ids=['south-garage-near-window','south-garage-main-window']),
        dict(id='south-window-dimensions',topic='openings',status='estimated',description='Metrické polohy a velikosti dvou jižních oken jsou odhady z perspektivního interiérového pohledu.',value='Blíže vrat: 1,1 × 0,9 m, parapet 2,9 m, X=-5,1 m. Dále od vrat: 2,0 × 1,4 m, parapet 2,3 m, X=-1,4 m.',basis='inference',uncertainty='Bližší okno: šířka 0,7–1,5 m, výška 0,6–1,4 m, parapet 2,4–3,2 m, X -5,8 až -4,2 m; horní rám je oříznutý. Větší: šířka 1,5–2,5 m, výška 1,1–1,8 m, parapet 1,9–2,7 m, X -2,8 až 0,5 m. Jde o pracovní intervaly, ne přesnost. DMR u odhadnutých poloh Z=-0,05 až 1,46 m, pod parapety.',next_action='Přesnost zlepšit kontrolním rozměrem a vnějším snímkem, nezaměňovat rozměrový odhad za měření.',priority='high',affects='both',source_refs=[dict(asset_id=primary,page=1)],element_ids=['south-garage-near-window','south-garage-main-window'])])
    inspected=copy.deepcopy(old['reconstruction']['evidence_review']['inspected_pages']);inspected.append(dict(asset_id=asset,page=1));inspected.extend(dict(asset_id=e['id'],page=1) for e in d['evidence'] if e['filename'].startswith('school-2024-'))
    env=copy.deepcopy(old['environment_review']['items'])
    for i in env:
        if i['topic']=='site':i['value']+=' Po doplnění severního okna znovu použity stejné čtyři mapové kotvy a pracovní bod DMR, měřítko 1.'
        if i['topic']=='solar':
            i['value']='Stejné okolí: 13 sousedů, DMR terén a 43 kandidátů vegetace. Všechna tři nová boční okna ověřena devíti geometrickými paprsky: 21.6.2026 v 18 h severní 6/9 osluněných vzorků, jižní 0/9; 21.12.2026 ve 12 h všechna 0/9.'
            i['sources']+=['shading-summer.json','shading-winter.json','https://www.vranov.cz/evt_image.php?img=2318']
            i['uncertainty']='Jde o dva geometrické náhledy, nikoli energetické zisky. Čtyři původní přední výplně zůstávají dveřmi/vraty; jejich prosklené části analytika nerozděluje. Rozměry tří nových oken, koruny i okolní střechy jsou aproximace; úplnost dalších oken chybí.'
        if i['topic']=='boundaries':i['uncertainty']+=' U odhadnutých poloh všech oken porovnán DMR terén Z=-0,05 až 1,46 m s modelovými parapety Z=2,3–2,9 m; všechny jsou nad rastrovým terénem. Nejde o zaměření skutečných parapetů nebo kontaktní hranice.'
    steps=[
        dict(tool='record_source_coverage',arguments=dict(project_id=pid,expected_revision=rev,sources=sources,facades=faces,known_gaps=gaps,reviewed_by='Codex · veřejné fasády po doplnění tří bočních oken'),output='coverage-saved'),
        dict(tool='record_reconstruction_review',arguments=dict(project_id=pid,expected_revision=rev+1,scope='Pracovní vnější model z veřejných zdrojů, nově jedno severní a dvě jižní okna podle více pohledů přes garáže. Přesné dimenze a úplný inventář zůstávají neověřené.',items=items,inspected_pages=inspected,reviewed_by='Codex · rekonstrukce přes instalovaný plugin'),output='review-saved'),
        dict(tool='record_environment_assessment',arguments=dict(project_id=pid,expected_revision=rev+2,items=env,reviewed_by='Codex · znovuposouzeno po doplnění tří bočních otvorů a obnově mapy'),output='environment-saved'),
        dict(tool='get_project',arguments=dict(project_id=pid),output='final-project'),
        dict(tool='get_reconstruction_report',arguments=dict(project_id=pid),output='final-report'),
        dict(tool='get_source_coverage',arguments=dict(project_id=pid),output='final-coverage'),
        dict(tool='get_reconstruction_plan',arguments=dict(project_id=pid),output='final-plan')]
    (OUT/'final-review-request.json').write_text(json.dumps(steps,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
