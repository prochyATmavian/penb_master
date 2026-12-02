"""Own numeric transcription of the public BBA wall targets; no solver import.

The source gives minimum board sizes for rounded target U values, not a
full basement heat-flow test. Extra synthetic inputs are labelled and cannot
affect the wall quantity: the known floor-insulation resistance alone already
puts every selected case in the dw < df branch of ISO 13370 equation 16.
"""
import hashlib,json
from pathlib import Path

BASE=Path(__file__).resolve().parents[1]/'validation/penb/ground-basement-bba-2025'


def extract():
    manifest=json.loads((BASE/'source.json').read_text())
    assert hashlib.sha256((BASE/'original.pdf').read_bytes()).hexdigest()==manifest['sha256']
    rows=[]
    for thickness,target in [(180,.15),(140,.17),(140,.18),(120,.21),(80,.26),(70,.28),(60,.30)]:
        homogeneous=.0125/.25+.3/1.7+.002/.23+thickness/1000/.035
        upper=1/(.8/(homogeneous+.17+.13+.04)+.2/(homogeneous+.015/.43+.13+.04))
        lower=homogeneous+1/(.8/.17+.2/(.015/.43))+.13+.04
        wall_r=(upper+lower)/2-.13-.04
        df_minimum=.3+2*(.17+.2/.033+.04)
        dw=2*(.13+wall_r+.04)
        assert dw<df_minimum
        rows.append(dict(id=f'BBA-wall-{thickness}mm-target-{target:.2f}',insulation_mm=thickness,
            maximum_target_u_w_m2k=target,wall_resistance_m2k_w=wall_r,
            floor_resistance_lower_bound_m2k_w=.2/.033,
            known_floor_insulation_already_makes_dw_less_than_df=True))
    data=dict(source_url=manifest['url'],source_sha256=manifest['sha256'],source_locator='BBA 22/6048 PS3 Issue2, 29 April2025, page7 table7, rows180/140/120/80/70/60mm and footnotes',
        source_kind='independent_public_certification_body_component_targets',
        comparison='Maximum target U, rounded to published 0.01 W/(m²K); raw unrounded target exceedance is also reported',
        source_inputs=dict(basement_depth_m=2.5,wall_thickness_m=.3,ground_conductivity_w_mk=2,
            wall_interior_surface_resistance_m2k_w=.13,wall_exterior_surface_resistance_m2k_w=.04),
        extra_inputs_not_validated='Absolute A100/P50 represents published P/A0.5; floor R is a known lower bound; soil heat capacity and annual temperatures are synthetic and do not enter the validated wall U.',
        scope='Seven maximum wall-U targets only; no independent validation of whole-basement flow, floor U, H.7/H.8, Czech national choices or PENB',rows=rows)
    (BASE/'cases.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    manifest.update(stage='bounded_wall_targets_extracted',cases_file='cases.json',cases_sha256=hashlib.sha256((BASE/'cases.json').read_bytes()).hexdigest())
    (BASE/'source.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':extract()
