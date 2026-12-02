"""Explicit NOAA solar geometry and isotropic transposition, research scope.

This is not claimed to implement EN ISO 52010/Perez. Beam input is horizontal.
Six subhour samples avoid dividing sunrise beam by a midpoint near zero.
"""
import math
import numpy as np
from . import penb_climate

SOURCE='https://gml.noaa.gov/grad/solcalc/solareqns.PDF'


def sun_vectors(rows,latitude=49.74,longitude=15.34,utc_offset=1):
    n=len(rows); day=np.arange(n)//24+1; hour=np.array([r['hour_end'] for r in rows])
    times=hour[:,None]-1+(np.arange(6)+.5)/6
    gamma=2*np.pi/365*(day[:,None]-1+(times-12)/24)
    eq=229.18*(.000075+.001868*np.cos(gamma)-.032077*np.sin(gamma)-.014615*np.cos(2*gamma)-.040849*np.sin(2*gamma))
    dec=.006918-.399912*np.cos(gamma)+.070257*np.sin(gamma)-.006758*np.cos(2*gamma)+.000907*np.sin(2*gamma)-.002697*np.cos(3*gamma)+.00148*np.sin(3*gamma)
    angle=np.radians((times*60+eq+4*longitude-60*utc_offset)/4-180)
    lat=math.radians(latitude)
    east=-np.cos(dec)*np.sin(angle)
    north=np.cos(lat)*np.sin(dec)-np.sin(lat)*np.cos(dec)*np.cos(angle)
    up=np.sin(lat)*np.sin(dec)+np.cos(lat)*np.cos(dec)*np.cos(angle)
    return np.stack([east,north,up],axis=-1)


def irradiation(rows,planes,*,albedo=.2):
    if not 0<=albedo<=1:raise ValueError('Albedo musí být 0 až 1.')
    vectors=sun_vectors(rows); up=vectors[:,:,2]; daylight=up>0
    horiz=np.maximum(up,0).mean(axis=1)
    beam=np.array([r['beam_horizontal_w_m2'] for r in rows]); diffuse=np.array([r['diffuse_horizontal_w_m2'] for r in rows])
    global_h=np.array([r['global_horizontal_w_m2'] for r in rows])
    if not rows or any(not np.isfinite(a).all() or np.any(a<0) for a in [beam,diffuse,global_h]):raise ValueError('Neplatný vstup ozáření.')
    output={}; discarded=float(beam[horiz<=0].sum())
    for name,plane in planes.items():
        if not 0<=plane['azimuth_deg']<360 or not 0<=plane['tilt_deg']<=180:raise ValueError('Neplatná orientace roviny.')
        az,tilt=map(math.radians,[plane['azimuth_deg'],plane['tilt_deg']])
        normal=np.array([math.sin(tilt)*math.sin(az),math.sin(tilt)*math.cos(az),math.cos(tilt)])
        incidence=np.maximum(vectors@normal,0)*daylight
        ratio=np.divide(incidence.mean(axis=1),horiz,out=np.zeros(len(rows)),where=horiz>0)
        radiation=beam*ratio+diffuse*(1+math.cos(tilt))/2+albedo*global_h*(1-math.cos(tilt))/2
        if not np.isfinite(radiation).all() or np.any(radiation>3000):raise ValueError('Transponované ozáření překročilo ověřovaný rozsah; nelze skrytě oříznout.')
        output[name]=np.maximum(radiation,0).tolist()
    return dict(planes=output,method='NOAA-six-samples-isotropic-research',source_url=SOURCE,
        climate_sha256=penb_climate.EXPECTED_SHA256,albedo=albedo,beam_below_computed_horizon_wh_m2=discarded,
        normalization='BR is horizontal; sampled projection ratio preserves horizontal BR+DR.',
        verification_gap='Transpozici ozáření nebylo možné potvrdit jako ISO 52010, protože zde použitý izotropní model nebyl ověřen proti normovému Perezovu postupu.')


def mpo_perez(rows,planes,*,albedo=.2,include_pure_beam=False):
    """Explicit midpoint BR/sin(alpha) bridge; no horizon discard or DNI cap.

    ISO52010-1 6.4.1.5-6 explicitly uses the hour midpoint, and 6.4.2
    prescribes horizontal beam / sin(altitude) when DNI is unavailable.
    This reviews that conversion, not all Czech application choices. The small
    low-sun Perez horizontal discrepancy is measured and retained, not hidden
    by normalizing the output to a desired annual total.
    """
    from . import penb_solar_iso
    if rows!=penb_climate.hourly():
        raise ValueError('Perezův převod MPO vyžaduje nezměněnou a úplnou zdrojovou sadu s ověřeným otiskem, kalendářem a složkami ozáření.')
    days=[i//24+1 for i in range(8760)];hours=[i%24+1 for i in range(8760)]
    geometry=penb_solar_iso.sun_path(days,hours,49.74,15.34,1)
    up=np.sin(np.radians(geometry['altitude_deg']))
    beam=np.array([r['beam_horizontal_w_m2'] for r in rows],dtype=float)
    diffuse=np.array([r['diffuse_horizontal_w_m2'] for r in rows],dtype=float)
    global_h=np.array([r['global_horizontal_w_m2'] for r in rows],dtype=float)
    if any(not np.isfinite(a).all() or np.any(a<0) for a in [beam,diffuse,global_h]) or np.max(abs(global_h-beam-diffuse))>1e-7:
        raise ValueError('Složky MPO nejsou konečné nezáporné hodnoty s uzavřenou vodorovnou bilancí GR = BR + DR.')
    if np.any((up<=0)&(beam>0)):
        raise ValueError('MPO má přímé záření pod vypočteným horizontem; bez doložené metody časového převodu je nelze zahodit ani převést dělením nulou.')
    dni=np.divide(beam,up,out=np.zeros_like(beam),where=up>0)
    explicit=penb_solar_iso.SolarInput(method='ISO-52010:2017-Perez-component',
        source_basis=dict(title='MPO ENB2023 hourly radiation, explicit midpoint normal conversion',edition='2022 / authored bridge 2026-10-19',sha256=penb_climate.EXPECTED_SHA256,
            locator='BR horizontal / sin(ISO component midpoint altitude); DR horizontal unchanged; epsilon=1.014; full Czech method unverified'),
        epsilon_coefficient=1.014,latitude_deg=49.74,longitude_deg=15.34,utc_offset_hours=1,
        day_of_year=days,hour_ending=hours,diffuse_horizontal_w_m2=diffuse.tolist(),direct_normal_w_m2=dni.tolist(),
        ground_reflectivity=albedo,planes=planes)
    result=penb_solar_iso.calculate(explicit)
    if any(p['negative_total_values'] for p in result['planes'].values()):
        raise ValueError('Perezova transpozice obsahuje záporné ozáření; hlavní výpočet je nesmí skrytě oříznout.')
    horizontal=penb_solar_iso.transpose(**explicit.model_dump(exclude={'source_basis','method','planes'}),planes={'H':dict(azimuth_deg=0,tilt_deg=0)})['planes']['H']['total_w_m2']
    delta=np.array(horizontal)-global_h;high=up>=math.sin(math.radians(5))
    beam_by_plane = {}
    if include_pure_beam:
        from .penb_solar_shading import pure_beam
        beam_by_plane = {'pure_beam_by_plane': {
            key: pure_beam(dni, geometry, plane).tolist() for key, plane in planes.items()}}
    return dict(**{k:v for k,v in result.items() if k!='planes'},planes={k:p['total_w_m2'] for k,p in result['planes'].items()},
        **beam_by_plane,
        plane_components=result['planes'],
        climate_sha256=penb_climate.EXPECTED_SHA256,albedo=albedo,
        input_conversion='DNI = MPO horizontal BR / sin(midpoint altitude), only above horizon; positive BR below horizon is rejected, never discarded.',
        maximum_direct_projection_error_w_m2=float(np.max(abs(dni*up-beam))),
        maximum_high_sun_horizontal_identity_error_w_m2=float(np.max(abs(delta[high]))),
        low_sun_horizontal_identity_difference_wh_m2=float(np.sum(delta[~high])),
        maximum_low_sun_horizontal_identity_error_w_m2=float(np.max(abs(delta[~high]))),
        low_sun_hours_with_positive_beam=int(np.sum((~high)&(beam>0))),
        horizontal_beam_conversion_review=dict(
            method='ISO52010-1:2017-6.4.2-horizontal-beam-over-midpoint-sine',
            verified_for_selected_MPO_source=True,
            source_url='https://www.scribd.com/document/1056255224/BS-EN-ISO-52010-1-2017-2026-06-28-10-55-53-AM',
            source_role='Foreign identical ISO text, publicly readable mirror; not an authenticated Czech national datasheet.',
            czech_identical_adoption_url='https://csnonlinefirmy.agentura-cas.cz/html_nahledy/73/515061/515061_nahled.htm',
            locators=['6.2: hourly integrated data','6.4.1.5-6: middle of hour section',
                      '6.4.2: horizontal beam converted by sin(altitude)',
                      '6.4.4.3 equation29: cos(85 degrees) denominator limit'],
            positive_beam_below_computed_horizon=False,
            DNI_clipped=False,horizontal_Perez_result_renormalized=False,
            ground_reflectivity_choice_accepted=False,whole_solar_chain_accepted=False),
        verification_gap='Převod vodorovného BR podle výšky Slunce uprostřed hodiny a zachování odchylky Perezova modelu za nízkého Slunce mají konkrétní oporu v ISO 52010-1; samostatně zbývá doložit použitou odrazivost okolí, skutečné překážky a použité optické či referenční volby, nikoli znovu hledat obecný algoritmus převodu.')
