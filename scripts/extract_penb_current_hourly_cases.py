"""Author six ISO 52016 §7.2 inputs directly, without EPB demo operands.

Run with .venv-penb/bin/python (xlrd); no workbook code is executed.
An explicit reviewed floor optical contract and a NEW output directory are
required; historical diagnostic fixtures cannot be overwritten.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path

import xlrd
from author_penb_iso_current_floor import checked_optical_decision, apply_floor_decision

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'validation/penb/iso52016-current-2026-10-19'
SOURCE = ROOT / 'validation/penb/iso52016-2017'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def extract(*, destination, optical_contract):
    # The original generator implicitly suppressed optical incidence by
    # changing the floor material absorptance to0. The current literal rule is
    #0.6 for every opaque surface; require an independently reviewed exposure.
    # Never recreate that historical assumption or overwrite its evidence.
    DEST = Path(destination).resolve()
    if DEST.exists():
        raise ValueError('New output directory required; existing ISO evidence is immutable.')
    contract_path = Path(optical_contract).resolve()
    contract = json.loads(contract_path.read_text())
    decision = checked_optical_decision(contract)
    if not contract.get('primary_reviews'):
        raise ValueError('Explicit primary review references are required.')
    for review in contract['primary_reviews']:
        path = ROOT/review['path']
        if not path.is_file() or sha(path.read_bytes()) != review['sha256'] or not review.get('locator'):
            raise ValueError('Missing or stale primary review source.')
    original_source = json.loads((ROOT/'validation/penb/iso52016-current-2026-10-19/source.json').read_text())
    if (contract.get('original_source_sha256') != sha((ROOT/'validation/penb/iso52016-current-2026-10-19/source.json').read_bytes()) or
            contract.get('targets_sha256') != original_source['targets_sha256']):
        raise ValueError('Original source/target review binding differs.')
    climate_path = SOURCE / 'ISO_52016_1_BESTEST_ClimData_2016.08.24.xls'
    previous = json.loads((SOURCE/'source.json').read_text())
    assert sha(climate_path.read_bytes()) == previous['climate_sha256']
    original_targets = ROOT/'validation/penb/iso52016-current-2026-10-19/published-targets.json'
    if sha(original_targets.read_bytes()) != contract['targets_sha256']:
        raise ValueError('Original ISO targets changed.')
    sheet = xlrd.open_workbook(climate_path).sheet_by_index(0)
    climate = [sheet.row_values(i) for i in range(5,9509)]
    basis = dict(title='ISO 52016-1 clause 7.2 independently transcribed input and original ISO electronic climate',
                 edition='ISO 2017 / current ČSN EN ISO 52016-1:2019 catalogue 508210',
                 sha256=sha(Path(__file__).read_bytes()+climate_path.read_bytes()),
                 locator='§7.2.2, Tables 22–27; Tables B.13–B.14; climate rows 6–9509')
    DEST.mkdir(parents=True)
    (DEST/'published-targets.json').write_bytes(original_targets.read_bytes())
    sources = []
    for number in ['600','640','900','940','600FF','900FF']:
        heavy = number.startswith('9')
        surfaces = []
        wall_r = 1.797 if heavy else 1.789
        wall_capacity, wall_mass = (175000.,'I') if heavy else (50000.,'D')
        # The fixed first conductance is the explicit §7.2 floor exception;
        # remaining links represent the actual floor, not its thick insulation.
        floor_body_r = .071 if heavy else .179
        conductance = [.04, 3/floor_body_r, 3/floor_body_r, 6/floor_body_r]
        floor_r = sum(1/h for h in conductance)
        for id_, area, r, capacity, mass, plane, hci, sky in [
            ('floor',48.,floor_r,110000. if heavy else 50000.,'I','HOR',.7,0.),
            ('south-wall',9.6,wall_r,wall_capacity,wall_mass,'SV',2.5,.5),
            ('south-window',12.,1/2.984-.17,0.,'I','SV',2.5,.5),
            ('east-wall',16.2,wall_r,wall_capacity,wall_mass,'EV',2.5,.5),
            ('west-wall',16.2,wall_r,wall_capacity,wall_mass,'WV',2.5,.5),
            ('north-wall',21.6,wall_r,wall_capacity,wall_mass,'NV',2.5,.5),
            ('roof',48.,2.992,50000.,'D','HOR',5.,1.)]:
            window = id_=='south-window'
            s=dict(id=id_,kind='window' if window else 'opaque',boundary='outdoors',area_m2=area,
                   resistance_m2k_w=r,capacity_j_m2k=capacity,mass_class=mass,solar_plane=plane,
                   solar_absorptance=0. if window else .6,
                   window_solar_transmittance=.71 if window else 0.,hci_w_m2k=hci,
                   hri_w_m2k=5.13,hce_w_m2k=20.,hre_w_m2k=4.14,sky_view=sky)
            if id_=='floor':
                s['nodal_conductance']=dict(conductances_w_m2k=conductance,source_basis=dict(basis,
                    locator='§7.2.2.3 Tables 23/24 note a: h1=.04; actual floor R=.179/.071, remaining conductances from §6.5.7.2'))
            surfaces.append(s)
        hours=[]
        for n,w in enumerate(climate):
            ending=n%24+1
            setback=number in ['640','940'] and not 8<=ending<=23
            hours.append(dict(month=int(w[1]),hour_ending=ending,temperature_c=w[5],
                irradiation_w_m2=dict(zip(['NV','EV','SV','WV','N45','S45','VOID','HOR'],w[6:14])),
                heating_setpoint_c=10. if setback else 20.,cooling_setpoint_c=27.,
                airflow_m3_h=53.136,internal_gains_w=200.))
        free=number.endswith('FF')
        case=dict(name='ISO52016 clause 7.2 '+number,method='ISO-52016-1:2017-6.5-sensible',scope='single_zone_outdoor_sensible',
            source_basis=basis,solar_data_policy='signed_published_reference',floor_area_m2=48.,
            air_furniture_capacity_j_m2k=10000.,air_capacity_wh_m3k=1.204*1006/3600,
            internal_convective_fraction=.4,solar_convective_fraction=.1,heating_convective_fraction=1.,cooling_convective_fraction=1.,
            heating_capacity_w=0. if free else 1e6,cooling_capacity_w=0. if free else 1e6,
            thermal_bridges_w_k=0.,sky_temperature_difference_k=11.,initial_temperature_c=20.,warmup_hours=744,
            surfaces=surfaces,hours=hours)
        case=apply_floor_decision(case,contract)
        data=gzip.compress(json.dumps(case,separators=(',',':'),allow_nan=False).encode(),mtime=0)
        file=number+'-input.json.gz';(DEST/file).write_bytes(data)
        sources.append(dict(id=number,input_file=file,input_sha256=sha(data)))
    metadata=dict(standard_catalogue_number='508210',review_date='2026-10-19',
        climate_file=os.path.relpath(climate_path.resolve(),DEST),climate_sha256=previous['climate_sha256'],
        cases=sources,epb_demo_operands_used=False,originals_modified=False,
        targets_file='published-targets.json',targets_sha256=sha((DEST/'published-targets.json').read_bytes()),
        source_text_authorized_review_pending=False,
        authorized_review=dict(access='authenticated_read_only_browser',catalogue_number='508210',reviewed_on='2026-10-19',
            locators=['§6.5.7.2, str. 80–81','§7.2.2, str. 120–126','tabulky 28–34, str. 127–130','B.13–B.14, str. 156'],
            scope='Geometry, prescribed classes, floor h1 exception, operating inputs and published numerical targets; remaining floor-network interpretation stays explicitly unresolved.',
            full_text_retained=False,complete_method_accepted=False),
        source_text_candidate='https://www.scribd.com/document/1072814033/ISO-52016-1-2017-en-1',
        source_locators=['§7.2.2.2 Table22: geometric areas and volume129.6 m³','§7.2.2.3 Tables23–24: prescribed capacity classes and floor first-conductance exception','§7.2.2.4–14: air/furniture, glazing, optical factors, climate, internal gains, air flow and schedules'],
        issues=[dict(id='source_negative_solar',reason='Původní elektronické klima obsahuje 20 záporných hodnot ozáření a ověření nesmí zdroj potichu upravit.',proposed_resolution='Zachovat originál a záporné hodnoty jen ve zdrojové zkoušce a pro skutečné normové klima vyžadovat ověřenou nezápornou řadu.'),
                dict(id='floor_rounded_conductance',reason='České vydání potvrzuje první vodivost 0,04 a oddělení umělé izolace, ale přepočet zbývající sítě ze skutečné podlahy nedává přesně tištěný součet odporů celé konstrukce.',proposed_resolution='Zachovat předepsané h1 a vykázaný ekvivalentní odpor a ověřit výklad zbývajících tří vodivostí nezávislou implementací nebo výkladem vydavatele.'),
                dict(id='historical_result_conflicts',reason='Publikované výsledky lehké konstrukce vycházejí podle autorských připomínek ze starší distribuce kapacit a sloupce případu 900 jsou chybně zkopírované.',proposed_resolution='Výsledky původní tabulky zachovat a vedle odchylek požadovat formální opravu nebo nezávislý kontrolní případ současných rovnic.')],
        floor_optical_correction=dict(contract_path=os.path.relpath(contract_path,ROOT),contract_sha256=sha(contract_path.read_bytes()),
            prescribed_material_absorptance=.6,decision=decision,
            optical_incidence_is_source_explicit=decision['status']=='primary_explicit',
            remaining_optical_source_uncertainty=decision['status']!='primary_explicit',
            target_or_parameter_fit=False,alpha_zero_used_as_implicit_optical_occlusion=False),
        acceptance_tolerance=None,can_issue=False,full_suite_accepted=False)
    (DEST/'source.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(cases=len(sources),output=str(DEST))))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--floor-optical-contract',type=Path,required=True)
    args=parser.parse_args()
    extract(destination=args.output,optical_contract=args.floor_optical_contract)
