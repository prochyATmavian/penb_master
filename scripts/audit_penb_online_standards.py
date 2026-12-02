"""Bounded arithmetic cross-checks of publicly readable standard candidates.

Only authored notes, locators and synthetic inputs are retained; no standard
file, protected page image or account data is copied into the release.
Third-party copies do not authenticate Czech national choices or certify PENB.
"""
import hashlib
import json
from pathlib import Path
import numpy as np

from backend import penb_solar_iso as solar
from backend.penb_distribution import Hour, calculate

ROOT = Path(__file__).resolve().parents[1]


def audit():
    source = dict(title='Synthetic independent arithmetic, public clause candidate cross-check',
        edition='2026-10-19', sha256='a' * 64, locator='Own synthetic inputs; not a building')
    checks = []

    def check(name, actual, expected, tolerance=1e-10):
        error = float(abs(actual-expected))
        checks.append(dict(name=name, actual=float(actual), expected=float(expected),
            absolute_error=error, tolerance=tolerance, passed=error <= tolerance))

    # A noon sample has independent scalar geometry and a non-horizontal plane;
    # the expected values are evaluated below without calling the sun-path helper.
    day, hour, lat, lon, tz = 172, 13, 50., 15., 1.
    r = np.deg2rad(360*day/365)
    decl = np.deg2rad(.33281-22.984*np.cos(r)-.3499*np.cos(2*r)-.1398*np.cos(3*r)
        +3.7872*np.sin(r)+.03205*np.sin(2*r)+.07187*np.sin(3*r))
    equation_time = 1.4-5*np.cos((day-135)*.0449)
    omega = np.deg2rad(15*(12.5-(hour-equation_time/60-(tz-lon/15))))
    alpha = np.arcsin(np.sin(decl)*np.sin(np.deg2rad(lat))
        +np.cos(decl)*np.cos(np.deg2rad(lat))*np.cos(omega))
    incidence_south = -np.sin(decl)*np.cos(np.deg2rad(lat)) \
        +np.cos(decl)*np.sin(np.deg2rad(lat))*np.cos(omega)
    geometry = solar.sun_path([day], [hour], lat, lon, tz)
    check('ISO52010 eq1-11 solar altitude, synthetic noon', geometry['altitude_deg'][0], np.rad2deg(alpha))
    # Clear index here lies in the fifth row; notably f23 is POSITIVE 0.001.
    dhi, dni, rho = 100., 400., .2
    mass = 1/np.sin(alpha)
    extra = 1370*(1+.033*np.cos(r))
    brightness = mass*dhi/extra
    zenith = np.pi/2-alpha
    epsilon = 1+(dni/dhi)/(1+1.014*alpha**3)
    assert 1.950 <= epsilon < 2.800
    f1 = max(0., .873-.392*brightness-.362*zenith)
    f2 = .226-.462*brightness+.001*zenith
    direct = dni*max(incidence_south, 0.)
    circum = dhi*f1*max(incidence_south, 0.)/max(np.cos(np.deg2rad(85)), np.sin(alpha))
    sky = dhi*((1-f1)/2+f1*max(incidence_south, 0.)/np.sin(alpha)+f2)
    ground = (dhi+dni*np.sin(alpha))*rho/2
    result = solar.transpose([day], [hour], [dhi], [dni], {'S':dict(azimuth_deg=180,tilt_deg=90)},
        latitude_deg=lat,longitude_deg=lon,utc_offset_hours=tz,ground_reflectivity=rho,epsilon_coefficient=1.014)
    plane=result['planes']['S']
    check('ISO52010 table8/9 eq26-39 total on south plane', plane['total_w_m2'][0], direct+sky+ground)
    check('ISO52010 eq36/37 direct and circumsolar', plane['direct_and_circumsolar_w_m2'][0], direct+circum)
    check('ISO52010 eq38 diffuse excludes circumsolar', plane['diffuse_w_m2'][0], sky-circum+ground)

    # EN15316-3 equations 1,7,20,22-24,28,32,34: existing pump with
    # declared label power, explicit control constants, no EEI inference.
    # Two pipes include a declared total/equivalent length, so no guessed layout.
    c = dict(method='water-heating-distribution-explicit-1', id='source-audit',source_basis=source,
        served_zone_ids=['room'], water_capacity_kwh_m3k=1.15,
        operation_mode='declared_schedule',operating_hours=.5,emitter_supply_c=40,emitter_return_c=30,
        pipes=[dict(id='warm',length_m=12,linear_transmittance_w_mk=.2,ambient_zone_id='room',recoverable_fraction=1),
            dict(id='cold',length_m=8,linear_transmittance_w_mk=.3,ambient_c=10,recoverable_fraction=0)],
        pump=dict(source_basis=source,design_flow_m3_h=2,design_pressure_kpa=30,design_electric_kw=.08,
            control_c1=.6,control_c2=.4,hydraulic_correction=1.1,
            to_water_fraction=.9,to_room_fraction=.1,room_zone_id='room'))
    q = 5.75  # Exactly 1 m3/h at 10 K for half an hour, so beta = 0.5.
    out=calculate(Hour(circuit=c,emitter_input_kwh=q,zone_air_c={'room':20}))
    pipe_loss=(.2*12*(35-20)+.3*8*(35-10))*.5/1000
    aux=.08*(.6*.5+.4)*.5*1.1
    check('EN15316-3 eq1 mean water temperature',out['mean_water_c'],35)
    check('EN15316-3 eq7 two explicit pipe sections',out['pipe_loss_kwh'],pipe_loss)
    check('EN15316-3 eq20/22 hydraulic energy',out['hydraulic_kwh'],30*2/3600*.5*.5*1.1)
    check('EN15316-3 eq23/24/28 existing-pump electricity',out['auxiliary_electricity_kwh'],aux)
    check('EN15316-3 eq32 pump heat into room',out['recoverable_auxiliary_kwh'],.1*aux)
    check('EN15316-3 eq34 pump heat into water',out['auxiliary_to_water_kwh'],.9*aux)
    check('Heating generator demand avoids double counting recovered pump heat',out['generator_required_kwh'],q+pipe_loss-.9*aux)
    assert all(c['passed'] for c in checks), checks
    return dict(reviewed_on='2026-10-19', checks=checks, passed=len(checks), failed=0,
        full_czech_penb_validated=False,can_issue=False,full_text_retained=False,
        source_authenticity_independently_verified=False,
        sources=[dict(designation='ISO 52010-1:2017',
            catalogue='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=515061',
            edition_relationship='ČSN EN ISO 52010-1:2022 adopts ISO/EN 2017 identically per official catalogue.',
            candidate='https://www.ieclist.ink/iso/ISO%2052010-1-2017%20PDF.pdf',
            access='public third-party copy; incomplete, 35 PDF pages through printed page 27',
            reviewed_locators=['6.3.5 tables 8/9','6.4.1–6.4.4 equations 1–39','7 quality control'],
            finding='Candidate agrees with K=1.014, positive f23=0.001, horizontal-beam conversion by sine of altitude and the cos85 denominator; the quality clause anticipates small horizontal discrepancies at low sun.',
            limitation='Úplné české volby a věrohodnost kopie nejsou potvrzené, protože veřejný soubor končí na první straně přílohy A a nepochází od vydavatele.',
            remedy='Doplnit autorizované přílohy a českou předmluvu a porovnat národní volby; mezitím používat doložené dílčí srovnání bez vydání PENB.'),
        dict(designation='EN 15316-3:2017',
            catalogue='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=505871',
            edition_relationship='ČSN EN 15316-3:2018 adopts EN 2017 identically per official catalogue.',
            candidate='https://de.scribd.com/document/565734771/DIN-EN-15316-3-2017-09',
            access='publicly readable text of user-uploaded German adoption, 45 pages declared; no download or sign-in bypass',
            reviewed_locators=['6.4.3–6.4.7 equations 1/7/20/22–24/28/32/34','7–8','Annex B headings'],
            finding='Selected final-edition heating pipe and label-powered pump equations agree with the explicit component; the text also has DHW, cooling, alternative pump branches and operating modes not implemented here.',
            limitation='Úplná shoda finální české distribuce není potvrzená, protože čitelný německý uživatelský upload nedokládá české volby ani přesnost extrakce všech rovnic.',
            remedy='Ověřit dotčené rovnice proti autorizovanému finálnímu vydání, doplnit zbývající podporované větve a nezávislé roční příklady.')],
        public_author_support=dict(
            page='https://epb.center/document/case-iso-52010-1/',
            report='https://epb.center/wp-content/uploads/documents/EPB-Center-Case_Study_EN_ISO_52010-1_Climdata_Report_2021-10-31.pdf',
            role='Official author case study and spreadsheet support, not full Czech standard or proof of complete PENB.'),
        implementation_hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [ROOT/'backend/penb_solar_iso.py',ROOT/'backend/penb_distribution.py']})


if __name__ == '__main__':
    result=audit()
    target=ROOT/'artifacts/penb-national/online-standard-audit.json'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(report=str(target),passed=result['passed'],full_penb=False)))
