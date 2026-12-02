"""Exercise installed generic tools on the authorized Vranov case, without changing geometry."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/public-workflow'
PID='5b25f488-7f78-4dc9-b8f1-5f153a7015c5'


async def main(plugin):
    params=StdioServerParameters(command='python3',args=[str(plugin/'scripts/launch_mcp.py')],cwd=str(plugin))
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as client:
            await client.initialize()
            async def call(name,body):
                r=await client.call_tool(name,body)
                if r.isError:raise RuntimeError(name+': '+str(r))
                return json.loads(next(c.text for c in r.content if c.type=='text'))
            d=(await call('get_project',dict(project_id=PID)))['document']
            old_geometry=hashlib.sha256(json.dumps(d['building'],sort_keys=True).encode()).hexdigest()
            old_rooms=json.dumps(d['rooms'],sort_keys=True)
            assets={e['filename']:e['id'] for e in d['evidence']};context=d['site_context'];bid=context['bundle_id'];target=context['target_id']
            angle=-json.loads((ROOT/'artifacts/vranov-hasicka-model/recipe.json').read_text())['sheets'][0]['rotation_deg']
            inspected=await call('inspect_public_building_data',dict(bundle_id=bid,target_id=target,frame_angle_deg=angle))
            recipe=d['reconstruction']['document_recipe']['parameters']
            central=next(r for r in d['rooms'] if r['id']=='hz-central')
            fit=await call('fit_public_roof',dict(bundle_id=bid,target_id=target,frame_angle_deg=angle,roof_kind='gable',ridge_axis='x',polygon_local=central['polygon']))
            assert abs(fit['ridge_bpv_m']-442.3)<.5 and fit['rmse_m']<.5 and not fit['accuracy_verified']
            ref={k:recipe['sheets'][0][k] for k in ['asset_id','page','observation','uncertainty','basis']}
            parameters=dict(bundle_id=bid,target_id=target,frame_angle_deg=angle,address=recipe['address'],state_date=recipe['state_date'],outline_reference=ref,
                ground_sample_local=[-9,0],ground_note='Zachovaná prohlédnutá pracovní kotva otevřeného západního dvora; výška skutečné podlahy nezaměřena.',
                regions=[dict(id=b['id'],name=b['name'],polygon_local=next(r for r in d['rooms'] if r['id']==b['id'])['polygon'],
                    roof_kind=b['roof_kind'],ridge_axis=b['ridge_axis'],reference=b['roof_reference']) for b in recipe['blocks']])
            preview=await call('preview_public_building',dict(project_id=PID,expected_revision=d['revision'],parameters=parameters))
            assert abs(preview['building']['footprint_area_m2']-220.35505)<.01 and not preview['building']['apertures']
            assert not preview['energy_ready'] and not preview['approval_granted']
            unchanged=(await call('get_project',dict(project_id=PID)))['document']
            assert unchanged['revision']==d['revision'] and json.dumps(unchanged['rooms'],sort_keys=True)==old_rooms
            sources=[]
            def src(id,kind,urls,asset_ids,note,use='geometry',captured=None,publisher='ČÚZK',license='CC BY 4.0',bundle=True):
                sources.append(dict(id=id,kind=kind,urls=urls,asset_ids=asset_ids,bundle_id=bid if bundle else None,publisher=publisher,
                    retrieved='2026-10-17',captured=captured,license=license,use=use,
                    identity_basis='Vranov u Brna 279, RÚIAN 30419620 / vybraný polygon BU.2074989; poloha a charakteristický štít/průčelí porovnány s ortofotem.',note=note))
            src('official-footprint','footprint',['https://vdp.cuzk.gov.cz/vdp/ruian/stavebniobjekty/30419620','https://services.cuzk.gov.cz/wfs/inspire-bu-wfs.asp'],[assets['CUZK-RUIAN-pudorys-30419620.txt'],assets['RUIAN-zdrojovy-list.png']], 'Metrický vnější obrys 220,355 m² a identita. Není to vnitřní půdorys nebo zaměření pater.')
            src('official-ortho','ortho',['https://ags.cuzk.gov.cz/arcgis1/rest/services/ORTOFOTO/MapServer/export'],[assets['ortho.png']], 'Georeference, členění střech a okolí. Fasádní okna z ortofota nejsou potvrzena.',use='context')
            src('official-dmp','dmp',['https://ags.cuzk.gov.cz/arcgis2/rest/services/dmp/ImageServer'],[assets['DMP-profil-strechy.png'],assets['DMP-odvozeni-strechy-a-vysek.txt']], 'Výšky a fit střechy s rezidui. Stromy/zařízení mohou ovlivnit rastr; reziduum není přesnost zaměření.')
            src('official-dmr','dmr',['https://ags.cuzk.gov.cz/arcgis2/rest/services/dmr5g/ImageServer'],[], 'Terén a pracovní Bpv dvora; nikoli zaměřená podlaha, základy nebo teplota půdy.',use='context')
            src('municipal-photo-2011','photo',['https://www.vranov.cz/volny-cas/fotogalerie/2011/hody-2492011-23cs.html','https://www.vranov.cz/evt_image.php?img=1351'],[assets['img-1351.jpg']], 'Fotograficky viditelné průčelí, barva, sekční vrata a balkon; lidé zakrývají část stěny.',captured='24.9.2011 podle názvu galerie; nezávisle neověřeno.',publisher='Obec Vranov',license='Veřejná obecní fotografie; licence ČÚZK se na ni nevztahuje.',bundle=False)
            src('municipal-photos-2019-2020','photo',['https://www.vranov.cz/volny-cas/fotogalerie/2020-1/hody-2020-397cs.html']+['https://www.vranov.cz/evt_image.php?img='+str(n) for n in [1991,2002,2003,2004,1972]], [assets['img-'+str(n)+'.jpg'] for n in [1991,2002,2003,2004,1972]], 'Průčelí, čtyři výplně, balkon a štít. Galerie Hody 2020 má plakát 21.9.2019; časový rozpor, současnost neověřena. Neprokazuje skryté strany.',publisher='Obec Vranov',license='Veřejné obecní fotografie; nejsou přelicencované pod CC BY 4.0 ČÚZK.',bundle=False)
            src('municipal-documents','report',['https://www.vranov.cz/urad/adaptacni-strategie-pro-vranov/','https://www.vranov.cz/urad/povinne-informace/povinne-informace-o-obdrzenych-dotacich/'],[assets[n] for n in ['adaptacni-strategie.pdf','zpravodaj-2003-06.pdf','fve-publicita.pdf']], 'Doplňující identita, historie a technický kontext; nebyly metrickým zdrojem otvorů nebo tepelných skladeb.',use='reference_only',publisher='Obec Vranov',license='Veřejné dokumenty; konkrétní podmínky dokumentu nejsou ověřené.',bundle=False)
            state=await call('get_source_coverage',dict(project_id=PID));faces=[]
            for f in state['facades']:
                west=f['direction']=='západ'
                faces.append(dict(face_id=f['id'],visibility='partial' if west else 'unseen',openings='partial' if west else 'unknown',
                    source_ids=['municipal-photo-2011','municipal-photos-2019-2020'] if west else [],
                    observation='Veřejné fotografie ukazují průčelí, ale lidé/akce část stěny zakrývají.' if west else 'Nalezené použitelné snímky neukazují tuto fasádu ve všech výškových úrovních.',
                    uncertainty='Čtyři přední výplně jsou viditelné; úplný inventář všech oken není doložený.' if west else 'Absence otvoru v návrhu není důkaz absence okna ve skutečnosti.',
                    next_action='Při dalším zdroji prověřit nezakryté celé průčelí.' if west else 'Dohledat nebo pořídit pohled na tuto konkrétní stranu, nevkládat okna naslepo.'))
            body=dict(project_id=PID,expected_revision=d['revision'],sources=sources,facades=faces,
                known_gaps=['Uživatel potvrzuje, že skutečná budova má další vynechaná okna. Jejich počet, poloha a rozměry zatím neurčeny.'])
            (OUT/'coverage-request.json').write_text(json.dumps(body,ensure_ascii=False,indent=2))
            final=await call('record_source_coverage',body)
            final_state=await call('get_source_coverage',dict(project_id=PID))
            assert final_state['current'] and not final_state['complete_opening_inventory'] and final_state['known_gaps']
            assert hashlib.sha256(json.dumps(final['building'],sort_keys=True).encode()).hexdigest()==old_geometry
            assert json.dumps(final['rooms'],sort_keys=True)==old_rooms and not final['approved_revision']
            report=dict(installed_plugin=str(plugin),mcp_tools_exercised=['inspect_public_building_data','fit_public_roof','preview_public_building','get_source_coverage','record_source_coverage'],
                source_registry_current=True,sources=len(sources),incomplete_facades=final_state['incomplete_facades'],complete_opening_inventory=False,
                real_raster_roof_fit=fit,readonly_preview_area_m2=preview['building']['footprint_area_m2'],unchanged_building_geometry=True,
                revision=final['revision'],independent_accuracy_verified=False,approval_granted=False,simulation_run=False)
            for name,obj in [('plugin-runtime.json',report),('source-coverage.json',final_state),('public-preview.json',preview),('snapshot.json',final)]:
                (OUT/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2))
            print(json.dumps({k:v for k,v in report.items() if k!='real_raster_roof_fit'},ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--plugin-path',required=True,type=Path);args=p.parse_args();OUT.mkdir(exist_ok=True,parents=True);asyncio.run(main(args.plugin_path))
