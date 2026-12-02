"""Rebuild the reviewed Vranov fire-station massing from public geodata.

Uses the saved RUIAN outline and disclosed DMP-derived roof interpretation.
No fabricated scan, interior, openings, approval or energy simulation.
The standard RE:BUILD replay ZIP reproduces the compiled model offline.
"""
import argparse
import json
import math
from pathlib import Path

import httpx
import numpy as np
from shapely.geometry import Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts/vranov-hasicka-model'
SOURCE = ROOT / 'artifacts/research/vranov-hasicka'


def recipe(doc):
    assets = {e['filename']: e['id'] for e in doc['evidence']}
    ortho = assets['ortho.png']
    profile = assets['DMP-profil-strechy.png']
    derived = json.loads((OUT / 'geometry-derivation.json').read_text())
    geo = json.loads((SOURCE / 'cuzk-context/manifest.json').read_text())
    rotation = np.array(derived['rotation_sjtsk_to_local'])
    origin = np.array(derived['origin_sjtsk'])
    extent = geo['datasets']['dmp']['extent']
    width = extent['xmax'] - extent['xmin']
    height = extent['ymax'] - extent['ymin']
    polygon = Polygon(derived['footprint_local'])

    def image_point(local):
        x, y = origin + np.array(local) @ rotation
        return [(x - extent['xmin']) / width, (extent['ymax'] - y) / height]

    def ref(asset, observation, uncertainty, basis='inferred'):
        return dict(asset_id=asset, page=1, observation=observation,
                    uncertainty=uncertainty, basis=basis)

    floor_bpv = derived['ground_anchor_candidate']['dmr_bpv_m']
    fit = derived['roof_fit']
    low, high = derived['proposed_central_band_y_m']
    rise = (fit['south_slope'] + fit['north_slope']) / 2 * (high - low) / 2
    # Compiler adds a disclosed 0.15 m roof slab above the input profile.
    central_eave = fit['ridge_bpv_m'] - rise - .15
    settings = [
        ('south', 'Jižní nižší část · vnitřek nezjištěn', -100., low,
         fit['flat_sections']['south']['median_bpv_m'] - .15, 'flat', '#c1b59d'),
        ('central', 'Střední zvýšená část · sedlová střecha', low, high,
         central_eave, 'gable', '#d8cbb2'),
        ('north', 'Severní nižší část · vnitřek nezjištěn', high, 100.,
         fit['flat_sections']['north']['median_bpv_m'] - .15, 'flat', '#c1b59d'),
    ]
    polygons, blocks = [], []
    for key, name, y0, y1, cap, kind, color in settings:
        p = orient(polygon.intersection(box(-100, y0, 100, y1)), sign=1)
        polygons.append(p)
        block_ref = ref(ortho,
            'Obrys je přesný průnik polygonu ČÚZK RÚIAN 30419620 se střešními pásy; '
            'metrická georeference je v CUZK-georeference-ortofoto-DMP-DMR.txt.',
            'Rozdělení na tři hmoty popisuje zastřešení, nikoli tři místnosti nebo podlaží. '
            'Nula podlahy je pracovní rovnost s bodem DMR před západním průčelím. '
            'Vnitřní výška a skladba stěny nejsou zaměřené.')
        roof_ref = ref(profile,
            ('Střední sedlový pás z DMP: dvě šikmé plochy, hřeben přibližně '
             f"{fit['ridge_bpv_m']:.2f} m Bpv. " if kind == 'gable' else
             f'Nižší přibližně rovinný pás DMP: {cap + .15:.2f} m Bpv. ') +
            'Plný výpočet a vstupy: DMP-odvozeni-strechy-a-vysek.txt.',
            'Hranice pásů jsou odhady z ortofota a přechodů DMP v rastru 1 m. '
            'Sedlový profil je symetrická náhrada dvou mírně odlišných sklonů; '
            'střešní deska 0,15 m je grafický předpoklad, nikoli skladba konstrukce.')
        blocks.append(dict(id='hz-' + key, name=name,
            trace=dict(sheet_id='ortho-sjtsk', points=[image_point(v) for v in list(p.exterior.coords)[:-1]]),
            elevation=0., height=cap - floor_bpv, story=0, reference=block_ref,
            openings=[], roof_kind=kind, roof_reference=roof_ref,
            roof_rise_m=rise if kind == 'gable' else 0., ridge_axis='x',
            wall_thickness_m=.3, color=color))
    assert abs(unary_union(polygons).area - polygon.area) < 1e-7
    return dict(address='Vranov č.p. 279, 664 32 Vranov u Brna',
        state_date='Veřejná data stažená 17. 10. 2026; datum snímkování DMP/ortofota neověřeno',
        scope='TEST Z VEŘEJNÝCH DAT: vnější hmota podle skutečného polygonu RÚIAN '
              '220,355 m², tři střešní pásy odvozené z ortofota a DMP. '
              'Hřeben ~442,30 m Bpv; místní nula je pracovní úroveň dvora ~433,80 m Bpv. '
              'Bloky jsou agregovaná hmota, nikoli doložené místnosti či skutečný počet podlaží. '
              'Bez doplněných oken, vrat, příček a schodišť; jejich poloha není doložená.',
        sheets=[dict(**ref(ortho,
            'Plný obraz 1200×1200 px odpovídá georeferencovanému výřezu '
            '160×160 m EPSG:5514. Vektorové body RÚIAN jsou do něj promítnuté výpočtem.',
            'Měřítko je odvozené ze souřadnic požadavku ČÚZK, ne z vizuálního odhadu. '
            'Není nezávisle kontrolně zaměřené.', 'dimension'),
            id='ortho-sjtsk', image_size=[1200, 1200], anchor=[[0., 1.], [1., 1.]],
            length_m=width, origin=[(origin[0] - extent['xmin']) / width,
                                   (extent['ymax'] - origin[1]) / height],
            rotation_deg=math.degrees(math.atan2(rotation[1, 0], rotation[0, 0])))],
        blocks=blocks, partitions=[], rooflights=[], reviewed_by='Codex · veřejné podklady',
        warnings=[
            'Geometrický test z veřejných dat; model není zaměření ani schválený tepelný model.',
            'Vnější polygon zachován, vnitřní dispozice, okna, vrata a schodiště chybějí.',
            'Počet skutečných podlaží nezjištěn. Tři hmoty vyjadřují členění střech, ne místnosti.',
            'Nula podlahy = DMR bod dvora; skutečná úroveň podlahy a hloubka zapuštění nejsou změřené.',
            'Tepelné vlastnosti, konstrukční tloušťky a provoz jsou neověřené. Simulace se nespouští.',
            'Datum snímkování neověřeno; FVE z roku 2023 nemusí být v použitém ortofotu zachycena.',
        ])


def run(project, apply=False):
    OUT.mkdir(exist_ok=True, parents=True)
    with httpx.Client(base_url='http://127.0.0.1:8765', timeout=180) as c:
        def request(method, route, **kwargs):
            response = c.request(method, '/api/projects/' + project + route, **kwargs)
            if response.is_error:
                raise RuntimeError(f'{response.status_code}: {response.text[:2000]}')
            return response.json()
        doc = request('GET', '')
        if doc['rooms']:
            raise ValueError('Projekt už má model. Změnu nejprve znovu posuďte, nepřepisujte automaticky.')
        model_recipe = recipe(doc)
        (OUT / 'recipe.json').write_text(json.dumps(model_recipe, ensure_ascii=False, indent=2))
        result = request('POST', '/building/document-recipe/preview',
                         json=dict(revision=doc['revision'], recipe=model_recipe))
        (OUT / 'preview.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
        assert abs(result['footprint_area_m2'] - 220.35505) < .001
        assert all(p['closure']['boundary_edges'] == 0 and p['closure']['nonmanifold_edges'] == 0
                   for p in result['parts'])
        if apply:
            doc['settings'].update(latitude=49.311226, longitude=16.6123834,
                location_label='Hasičská zbrojnice Vranov č.p. 279', weather_mode='nearest',
                parameter_basis='assumed', parameter_note='Pouze test vnější geometrie z veřejných '
                'dat. Tepelné parametry a 21 °C jsou výchozí hodnoty aplikace, nikoli údaje o zbrojnici.')
            doc['variants'] = []
            doc = request('PUT', '', json=doc)
            doc = request('POST', '/building/document-recipe/apply',
                          json=dict(revision=doc['revision'], recipe=model_recipe))
            (OUT / 'snapshot.json').write_text(json.dumps(doc, ensure_ascii=False, indent=2))
        summary = dict(project_id=project, revision=doc['revision'], applied=apply,
                       parts=len(result['parts']), footprint_area_m2=result['footprint_area_m2'],
                       blocks=len(model_recipe['blocks']), openings=len(result['apertures']),
                       closed_parts=True, approved_revision=doc['approved_revision'], energy_ready=False,
                       review_url='http://127.0.0.1:8765/?project=' + project + '&view=model')
        (OUT / 'model-report.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2))
        print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    run(args.project, args.apply)
