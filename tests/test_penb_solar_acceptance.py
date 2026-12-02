"""Source-separated short solar port/circuit proofs, no annual PDE.

Closed-form Fraction targets precede scored production probes. The prescribed
plane radiation in these circuit tests is not a new climate/transposition or
real-building claim; source-bound full-year optics receives separate tests.
"""
from fractions import Fraction as F
from functools import lru_cache
import sys
import hashlib
import json
import gzip
from pathlib import Path
from copy import deepcopy
import math

import numpy as np
import pytest

from backend import epb_building as building
from backend import penb_solar_iso as solar_iso,penb_solar_weather as solar_weather,penb_shading
from backend.penb_assessment_models import Construction,GlazingOptics
from backend import penb_solar_acceptance as accept,penb_project_adapter as adapter
from backend import penb_assessment_calc as calc,penb_reference_calculation as references
from backend.penb_assessment_models import Assessment
from backend.models import Document
from test_penb_supply_air import synthetic_case

SOURCE_BASIS=dict(title='Authored source-separated solar boundary',edition='2026-10-27 selected clauses',
    sha256=hashlib.sha256(b'solar-optics-frame-Fw-fixed-separate-source-20261027').hexdigest(),
    locator='Synthetic constant test operands; not a real product declaration or a national default.')


def near(actual,expected):
    expected=float(expected)
    assert abs(float(actual)-expected)<=4096*sys.float_info.epsilon*max(1.,abs(expected))


def circuit_oracle(kind,irradiance,solar_fraction):
    area=F(2);hc=area*F(5,2);hx=area/(F(1,2)+F(1,10));inside=hc+hx
    Henv=hc*hx/inside;Hout=F(15);storage=F(1);A=storage+Hout+Henv
    fH=F(2,5);betaH=fH+hc/inside*(1-fH)
    solar=area*F(3,5)*F(3,4)*F(9,10)*F(4,5)*irradiance if kind=='window' else F(0)
    absorbed=area*F(3,5)*irradiance if kind!='window' else F(0)
    external_forcing=hx/(area*10)*absorbed
    surface_forcing=(1-solar_fraction)*solar+external_forcing
    previous=F(20);result=[]
    for _ in range(2):
        rhs=storage*previous+(Hout+Henv)*5+(solar_fraction+hc/inside*(1-solar_fraction))*solar+hc/inside*external_forcing
        freeair=rhs/A;freesurface=(hc*freeair+hx*5+surface_forcing)/inside
        freeoperative=(freeair+freesurface)/2
        response=F(1,2)*(1+hc/inside)*betaH/A+F(1,2)*(1-fH)/inside
        power=max(F(0),(20-freeoperative)/response)
        air=(rhs+betaH*power)/A
        surface=(hc*air+hx*5+surface_forcing+(1-fH)*power)/inside
        outer=(area*10*5+area/F(1,2)*surface+absorbed)/(area*10+area/F(1,2))
        outside=Hout*(5-air)+area*10*(5-outer)+absorbed
        result.append(dict(A=A,rhs=rhs,freeair=freeair,freesurface=freesurface,
            freeoperative=freeoperative,response=response,power=power,air=air,surface=surface,
            outer=outer,operative=(air+surface)/2,previous=previous,solar=solar,absorbed=absorbed,
            outside=outside,storage=air-previous))
        assert power+solar+outside==air-previous
        previous=air
    return result


@lru_cache(maxsize=1)
def _source_case():
    c=synthetic_case('uncoupled_iso52016',external=False)
    z=c.zones[0];z.initial_temperature_c=20.;z.heating_convective_fraction=.4
    z.cooling_capacity_w=0.;z.solar_convective_fraction=.1
    for h in z.hours:
        h.temperature_c=5.;h.airflow_m3_h=15.;h.cooling_enabled=False
        h.irradiation_w_m2={'sun':0.}
    return c


def solar_case(kind,irradiance,solar_fraction):
    c=_source_case().model_copy(deep=True);z=c.zones[0];z.solar_convective_fraction=float(solar_fraction)
    two_node=kind in ['window','opaque_door_two_nodes']
    z.surfaces=[building.Surface(id='one-source-face',kind='window' if two_node else kind,boundary='outdoors',area_m2=2.,
        resistance_m2k_w=.5,capacity_j_m2k=0.,mass_class='D',hci_w_m2k=2.5,hri_w_m2k=5.13,
        hce_w_m2k=10.,hre_w_m2k=0.,solar_absorptance=0. if kind=='window' else .6,
        window_solar_transmittance=.324 if kind=='window' else 0.,sky_view=0.,solar_plane='sun')]
    for h in z.hours:h.irradiation_w_m2={'sun':float(irradiance)}
    return building.Building.model_validate(c.model_dump(mode='python'))


@pytest.mark.parametrize('kind,irradiance,solar_fraction',[
    ('window',0,F(1,10)),('window',100,F(1,10)),('window',500,F(1,10)),
    ('opaque',100,F(0)),('opaque',100,F(1)),('opaque_door_two_nodes',100,F(1,10))])
def test_two_real_kernel_steps_distinguish_inside_transmission_from_outside_opaque_absorption(
        monkeypatch,kind,irradiance,solar_fraction):
    case=solar_case(kind,irradiance,solar_fraction)
    expected=circuit_oracle(kind,F(irradiance),solar_fraction)
    recorded=[];capture={};original_lu=building.splu;original_thermostat=building.thermostat
    class TwoStepsFinished(Exception):pass

    def factorize(matrix):
        assert 'matrix' not in capture
        capture['matrix']=matrix.toarray().copy();factor=original_lu(matrix);capture['response_count']=0
        class Factor:
            def solve(self,rhs):
                solution=factor.solve(rhs)
                if np.asarray(rhs).ndim==2:
                    capture['response_h' if capture['response_count']==0 else 'response_c']=solution.copy()
                    capture['response_count']+=1
                else:
                    capture['rhs']=rhs.copy();capture['free']=solution.copy()
                return solution
        return Factor()

    def thermostat(*args,**kwargs):
        if len(recorded)==2:raise TwoStepsFinished
        power,temp,iterations=original_thermostat(*args,**kwargs)
        state=capture['free']+capture['response_h']@np.maximum(power,0)+capture['response_c']@np.minimum(power,0)
        recorded.append(dict(matrix=capture['matrix'].copy(),rhs=capture['rhs'].copy(),
            free=capture['free'].copy(),state=state.copy(),power=power[0],operative=temp[0],response=args[1][0,0]))
        return power,temp,iterations

    monkeypatch.setattr(building,'splu',factorize);monkeypatch.setattr(building,'thermostat',thermostat)
    with pytest.raises(TwoStepsFinished):building.calculate(case,include_hourly=True)
    assert len(recorded)==2
    previous=20.
    for actual,wanted in zip(recorded,expected):
        matrix=actual['matrix'];rhs=actual['rhs'];state=actual['state']
        assert matrix.shape==((3,3) if kind in ['window','opaque_door_two_nodes'] else (6,6))
        A=matrix[0,0]-matrix[0,1:]@np.linalg.solve(matrix[1:,1:],matrix[1:,0])
        effective_rhs=rhs[0]-matrix[0,1:]@np.linalg.solve(matrix[1:,1:],rhs[1:])
        near(A,wanted['A']);near(effective_rhs,wanted['rhs']);near(actual['response'],wanted['response'])
        near(actual['free'][0],wanted['freeair']);near(actual['free'][-1],wanted['freesurface'])
        near(state[0],wanted['air']);near(state[-1],wanted['surface']);near(state[1],wanted['outer'])
        near(actual['power'],wanted['power']);near(actual['operative'],wanted['operative'])
        # Full two-step physical energy balance, explicitly retaining external
        # absorbed solar and negative convective/radiant state storage.
        boundary=15*(5-state[0])+20*(5-state[1])+float(wanted['absorbed'])
        near(actual['power']+float(wanted['solar'])+boundary,state[0]-previous)
        previous=state[0]


def test_whole_window_frame_and_incidence_correction_are_applied_once():
    normal=dict(source_basis=SOURCE_BASIS,glass_solar_transmittance=.6,glazing_fraction=.75,
        glass_g_basis='normal_incidence',incidence_correction_factor=.9,incidence_correction_basis=SOURCE_BASIS)
    a=Construction(kind='window',u_w_m2k=1.2,capacity_j_m2k=0.,glazing_optics=normal)
    near(a.effective_solar_transmittance,F(81,200))
    near(a.effective_solar_transmittance*.8,F(81,250))
    replay=Construction.model_validate(a.model_dump(mode='python'))
    assert replay.effective_solar_transmittance==a.effective_solar_transmittance
    corrected=dict(source_basis=SOURCE_BASIS,glass_solar_transmittance=.54,
        glazing_fraction=.75,glass_g_basis='already_angle_corrected')
    b=Construction(kind='window',u_w_m2k=1.2,capacity_j_m2k=0.,glazing_optics=corrected)
    near(b.effective_solar_transmittance,F(81,200))
    with pytest.raises(ValueError):
        Construction(kind='window',u_w_m2k=1.2,capacity_j_m2k=0.,glazing_optics=normal,
            effective_solar_transmittance=.405*.75)
    with pytest.raises(ValueError):
        GlazingOptics.model_validate({**corrected,'incidence_correction_factor':.9,'incidence_correction_basis':SOURCE_BASIS})


def test_manual_blind_hysteresis_retains_state_at_both_threshold_equalities():
    irradiance=[0,200,300,301,300,250,200,199,250,301]
    assert penb_shading.manual_factors(irradiance)['factors']==[1,1,1,.2,.2,.2,.2,1,1,.2]
    assert penb_shading.manual_factors([200,300],initial_closed=True)['factors']==[.2,.2]
    assert penb_shading.manual_factors([200,300],initial_closed=False)['factors']==[1.,1.]


@pytest.mark.parametrize('plane,eligible',[(0,False),(90,True),(180,True),(270,True)])
def test_unambiguous_cardinal_reference_windows_have_source_eligible_sectors(plane,eligible):
    assert penb_shading.reference_orientation(plane,90.)['eligible'] is eligible
    # This test deliberately does not accept ambiguous national boundaries
    # of the nearest45degree bins; the runtime exposes their separate limit.
    assert penb_shading.reference_orientation(plane,90.)['national_sector_boundary_validated'] is False


@pytest.mark.parametrize('climate',[0,1])
def test_selected_current_sun_geometry_against_preserved_independent_workbook_points(climate):
    root=Path(__file__).resolve().parents[1]/'validation/penb/solar-2019'
    manifest=json.loads((root/'source.json').read_text());item=manifest['cases'][climate]
    blobs={k:(root/item[k+'_file']).read_bytes() for k in ['input','expected']}
    for kind,blob in blobs.items():assert hashlib.sha256(blob).hexdigest()==item[kind+'_sha256']
    source=json.loads(gzip.decompress(blobs['input']));expected=json.loads(gzip.decompress(blobs['expected']))
    # Source workbook2019 implements the current ISO2017 geometry. Its
    # different epsilon affects Perez, not these independently exported angles.
    positions=[0,1000,4000,8759]
    r=solar_iso.sun_path([source['day_of_year'][i] for i in positions],
        [source['hour_ending'][i] for i in positions],source['latitude_deg'],
        source['longitude_deg'],source['utc_offset_hours'])
    for i,actual in zip(positions,r['altitude_deg']):
        assert abs(actual-expected['altitude_deg'][i])<item['tolerance_degrees']


def weather_case(**changes):
    raw=dict(method='ISO-52010:2017-weather-and-distant-shading',source_basis=SOURCE_BASIS,
        latitude_deg=0.,longitude_deg=0.,utc_offset_hours=0.,day_of_year=[172],hour_ending=[13],
        global_horizontal_w_m2=[350.],beam_input='horizontal',beam_w_m2=[300.],
        diffuse_horizontal_w_m2=[50.],ground_reflectivity=.2,
        planes={'HOR':dict(azimuth_deg=0.,tilt_deg=0.)})
    raw.update(changes)
    return solar_weather.Weather.model_validate(raw)


def test_horizontal_BR_and_normal_DNI_are_distinct_and_not_twice_projected(monkeypatch):
    # Prescribed exact30degree elevation isolates the beam-conversion port.
    # Geometry authenticity has the separate independent workbook test above.
    def geometry(*args):
        return dict(altitude_deg=np.array([30.]),azimuth_north_clockwise_deg=np.array([180.]),
            equation_of_time_minutes=np.array([0.]),day_of_year=np.array([172]),
            declination_rad=np.array([-np.pi/3]),omega_rad=np.array([0.]),latitude_rad=0.)
    monkeypatch.setattr(solar_iso,'sun_path',geometry)
    horizontal=solar_weather.calculate(weather_case())
    normal=solar_weather.calculate(weather_case(beam_input='normal',beam_w_m2=[600.]))
    near(horizontal['weather_preparation']['direct_normal_w_m2'][0],600)
    near(normal['weather_preparation']['direct_normal_w_m2'][0],600)
    near(horizontal['planes']['HOR']['total_w_m2'][0],350)
    near(normal['planes']['HOR']['total_w_m2'][0],350)
    with pytest.raises(ValueError):
        solar_weather.calculate(weather_case(beam_input='normal',beam_w_m2=[300.]))


def test_positive_beam_below_horizon_is_rejected_not_discarded():
    # At this genuine source clock, January midnight solar altitude is zero.
    with pytest.raises(ValueError):
        solar_weather.calculate(weather_case(day_of_year=[1],hour_ending=[1],
            global_horizontal_w_m2=[10.],beam_w_m2=[5.],diffuse_horizontal_w_m2=[5.]))


FIXTURE=Path(__file__).resolve().parents[1]/'artifacts/penb-solar-2026-10-27/fixture005'


METHODS=('cz264_annex5_c5_simplified','iso52016_eq69_constant_direct_obstacle')


@lru_cache(maxsize=2)
def _compiled_fixture(method=METHODS[0]):
    """Complete authored input, not a previously calculated output oracle."""
    manifest=json.loads((FIXTURE/'fixture-manifest.json').read_text())
    for name,wanted in manifest['files'].items():
        assert hashlib.sha256((FIXTURE/name).read_bytes()).hexdigest()==wanted
    doc=Document.model_validate_json((FIXTURE/'document.json').read_text())
    cfg=Assessment.model_validate_json((FIXTURE/'configuration.json').read_text())
    cfg.solar_evidence.method=method
    compiled=adapter.compile_project(doc,cfg)
    plan=calc.reference_plan(compiled,cfg)
    refs=references.build_references(compiled,cfg,requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
        requirement_applicable=plan['requirement_applicable'],selection_policy=cfg.reference_selection_policy,
        boundary_contexts=cfg.reference_boundary_contexts)
    return doc,cfg,compiled,refs


def _context(method=METHODS[0]):return deepcopy(_compiled_fixture(method))


def _config_hash(cfg):
    return hashlib.sha256(json.dumps(cfg.model_dump(mode='json'),ensure_ascii=False,
        sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=2)
def _authored_reports(method=METHODS[0]):
    """Fake thermal powers test only source/port/report binding, never prediction.

    Solar heat is independently multiplied from actual input optics and an
    authored manual controller; no acceptance-helper result is an oracle.
    """
    _,cfg,compiled,refs=_context(method);zid=compiled['actual'].zones[0].id
    entries={e['id']:e for e in compiled['envelope']};base=compiled['actual'].zones[0]
    actual_by_id={s.id:s for s in base.surfaces};cases={}
    for role,physical in [('actual',compiled['actual']),('reference',refs['classification']['case']),
                          ('reference_requirement',refs['requirement']['case'])]:
        physical=physical.model_copy(deep=True);zone=physical.zones[0];transmitted=[F(0)]*8760;absorbed=[F(0)]*8760
        for surface in zone.surfaces:
            e=entries[surface.id];kind=e.get('construction_kind',e['construction']);source=cfg.constructions[e['construction']]
            plane=f"a{e['azimuth_deg']:g}t{e['tilt_deg']:g}"
            full=[F(str(h.irradiation_w_m2[plane])) for h in base.hours]
            factors=[F(1)]*9504
            if kind=='window':
                optics=source.glazing_optics
                if role=='actual':g=F(str(optics.glass_solar_transmittance))*F(str(optics.incidence_correction_factor or 1.))
                else:g=F(1,2)*F(str(cfg.reference_glazing_optics.incidence_correction_factor))
                g*=F(str(optics.glazing_fraction))
                fixed=[]
                for n,total in enumerate(full):
                    i=(n-744)%8760
                    altitude=math.radians(compiled['solar']['geometry']['altitude_deg'][i])
                    sun=math.radians(compiled['solar']['geometry']['azimuth_north_clockwise_deg'][i])
                    tilt=math.radians(e['tilt_deg']);azimuth=math.radians(e['azimuth_deg'])
                    cosine=max(0.,math.sin(altitude)*math.cos(tilt)+math.cos(altitude)*math.sin(tilt)*math.cos(sun-azimuth))
                    beam=F(str(cfg.solar_perez.direct_normal_w_m2[i]*cosine))
                    fixed.append(total-(1-F(str(cfg.fixed_shading_factor)))*beam)
                if method==METHODS[1]:
                    full=fixed;control=full
                else:
                    g*=F(str(cfg.fixed_shading_factor))
                    control=[value*F(str(cfg.fixed_shading_factor)) for value in full]
                eligible=e['tilt_deg']==0 or e['azimuth_deg'] in (90.,180.,270.)
                if role!='actual' and eligible:
                    closed=False
                    for n,I in enumerate(control):
                        if I>300:closed=True
                        elif I<200:closed=False
                        factors[n]=F(1,5) if closed else F(1)
                for n in range(8760):transmitted[n]+=F(str(surface.area_m2))*g*full[744+n]*factors[744+n]
            elif surface.boundary=='outdoors':
                alpha=F(str(cfg.solar_evidence.opaque_absorptance_by_construction[e['construction']].value))
                for n in range(8760):absorbed[n]+=F(str(surface.area_m2))*alpha*full[744+n]
        monthly=[];boundary=[]
        for m in range(1,13):
            indices=[n for n,h in enumerate(zone.hours[744:]) if h.month==m]
            heat=sum((transmitted[n] for n in indices),F(0))/1000
            modes={mode:F(0) for mode in ['heating','free','cooling']}
            for n in indices:modes['heating' if n%2==0 else 'free']+=transmitted[n]/1000
            monthly.append(dict(month=m,solar_gains_kwh=float(heat),modes={k:dict(solar_gains_kwh=float(v)) for k,v in modes.items()}))
            boundary.append(dict(month=m,absorbed_solar_kwh=float(sum((absorbed[n] for n in indices),F(0))/1000)))
        thermal=dict(engine=building.VERSION,implementation_sha256=building.IMPLEMENTATION_SHA256,
            input_sha256=hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
            hours_calculated=8760,warmup_hours=744,
            hourly=[dict(zones={zid:dict(power_w=1. if n%2==0 else 0.)}) for n in range(8760)],
            monthly_zone_balance=dict(zones={zid:monthly}),
            annual_balance=dict(transmitted_solar_kwh=float(sum(transmitted,F(0))/1000)),
            boundary_flow_audit=dict(monthly=boundary,annual=dict(absorbed_solar_kwh=float(sum(absorbed,F(0))/1000))))
        cases[role]=dict(physical_input=physical,thermal=thermal,
            systems=dict(recoverable_zone_kwh={zid:[0.]*8760}),applied_recoveries_kwh={zid:[0.]*8760})
    return cfg,compiled,cases


@pytest.mark.parametrize('method',METHODS)
def test_fresh_actual_and_both_reference_optical_sources_are_checked_without_whole_solar_claim(method):
    _,cfg,c,_=_context(method);before=c['actual'].model_dump(mode='json');review=accept.evaluate(cfg,c)
    assert review['status']=='verified_component_for_declared_scope',review['reasons']
    assert review['phase']=='inputs_and_operator_only' and review['heat_results_checked'] is False
    assert review['required_purposes']==['classification','requirement']
    for flag in ['irradiance_source_verified','glazing_optics_verified','reference_shading_verified',
                 'kernel_gain_mapping_verified','hourly_heat_inputs_verified']:assert review[flag] is True
    assert review['whole_room_solver_verified'] is False and review['whole_solar_method_accepted'] is False
    assert review['product_authenticity_verified'] is False and review['can_issue'] is False
    a=review['observations_by_role']['actual']['windows'][0]
    near(a['effective_transmittance'],F(54,125)*(F(3,4) if method==METHODS[0] else 1))
    for role in ['reference','reference_requirement']:
        ref=review['observations_by_role'][role]['windows'][0]
        near(ref['effective_transmittance'],F(9,25)*(F(3,4) if method==METHODS[0] else 1))
        assert ref['active_blind_hours']>0 and a['active_blind_hours']==0
    assert review['legal_operator_choice_fully_verified'] is (method==METHODS[0])
    assert review['Annex_F_weighted_factor_identity_established'] is False
    assert review['full_ISO_detailed_obstacle_choice_verified'] is False
    if method==METHODS[0]:
        assert review['national_operator_identity_independently_established'] is None
        assert review['selected_obstacle_operator']=='cz264_C5_aggregate_total_irradiance'
        assert review['method_route']=='CZ264_Annex5_C5a_simplified_aggregate'
        assert review['detailed_interface_required'] is False
    else:
        assert review['national_operator_identity_independently_established'] is None
        assert review['selected_obstacle_operator']=='ISO52016_Eq69_pure_beam_only'
    assert c['actual'].model_dump(mode='json')==before


@pytest.mark.parametrize('method',METHODS)
def test_author_authored_reports_bind_all_used_purposes_without_claiming_fake_power_is_predicted(method):
    cfg,c,cases=deepcopy(_authored_reports(method));review=accept.evaluate(cfg,c,cases)
    assert review['status']=='verified_component_for_declared_scope',review['reasons']
    assert review['heat_results_checked'] is True and review['whole_room_solver_verified'] is False
    for role,row in review['observations_by_role'].items():
        expected=cases[role]['thermal']['annual_balance']['transmitted_solar_kwh']
        near(row['results']['transmitted_solar_kwh'],expected)
        assert row['results']['coupled_gain_binding_verified'] is True


@pytest.mark.parametrize('method',METHODS)
def test_live_annual_single_zone_solar_ledgers_for_all_reference_purposes(method):
    _,cfg,compiled,refs=_context(method)
    cases={'actual':calc.coupled_systems(compiled['actual'],compiled['services'],cfg)}
    for purpose,role in (('classification','reference'),('requirement','reference_requirement')):
        cases[role]=calc.coupled_systems(refs[purpose]['case'],compiled['services'],cfg,
            is_reference=True,reference_purpose=purpose)
    review=accept.evaluate(cfg,compiled,cases)
    assert review['status']=='verified_component_for_declared_scope',review['reasons']
    assert review['heat_results_checked'] and not review['can_issue']
    assert review['legal_operator_choice_fully_verified'] is (method==METHODS[0])
    assert not review['full_ISO_detailed_obstacle_choice_verified']
    for role,case in cases.items():
        result=review['observations_by_role'][role]['results']
        assert result['transmitted_solar_kwh']==pytest.approx(
            case['thermal']['annual_balance']['transmitted_solar_kwh'],abs=1e-8)


@pytest.mark.parametrize('mutation',['missing_evidence','fixed_source','no_explicit_weather','vendor_K',
    'wrong_albedo','low_sun_DNI','raw_solar_clock_bool','physical_clock_bool','physical_clock_float',
    'warmup_float','climate','wrong_area','wrong_plane','double_frame','double_Fw','absorptance_no_source',
    'missing_reference_rule','legacy_reference_blind','reference_frame_inherit','wrong_solar_fraction',
    'detailed_shading','invalid_shading_over075','opaque_door','stale_geometry_area',
    'reference_Fw_arbitrary','reference_already_effective','fixed_embedded_in_glass_again','missing_fixed_plane'])
def test_current_source_or_operator_tampering_cannot_be_promoted_by_cached_flags(mutation):
    _,cfg,c,_=_context();z=c['actual'].zones[0];w=next(s for s in z.surfaces if s.window_solar_transmittance>0)
    if mutation=='missing_evidence':cfg.solar_evidence=None
    if mutation=='fixed_source':cfg.solar_evidence.fixed_shading_factor.value=.7
    if mutation=='no_explicit_weather':cfg.solar_perez=None
    if mutation=='vendor_K':cfg.solar_perez.epsilon_coefficient=1.041
    if mutation=='wrong_albedo':cfg.solar_perez.ground_reflectivity=.3
    if mutation=='low_sun_DNI':
        i=next(i for i,(a,dni) in enumerate(zip(c['solar']['geometry']['altitude_deg'],cfg.solar_perez.direct_normal_w_m2)) if 0<a<5 and dni>0)
        cfg.solar_perez.direct_normal_w_m2[i]=0.
    if mutation=='raw_solar_clock_bool':cfg.solar_perez.hour_ending[0]=True
    if mutation=='physical_clock_bool':z.hours[744].month=True
    if mutation=='physical_clock_float':z.hours[744].hour_ending=1.0
    if mutation=='warmup_float':z.warmup_hours=744.0
    if mutation=='climate':z.hours[744].temperature_c+=1
    if mutation=='wrong_area':w.area_m2+=.1
    if mutation=='wrong_plane':w.solar_plane='a0t90'
    if mutation=='double_frame':w.window_solar_transmittance*=.8
    if mutation=='double_Fw':w.window_solar_transmittance*=.9
    if mutation=='fixed_embedded_in_glass_again':w.window_solar_transmittance*=cfg.fixed_shading_factor
    if mutation=='missing_fixed_plane':z.hours[744].irradiation_w_m2.pop(w.solar_plane)
    if mutation=='absorptance_no_source':cfg.solar_evidence.opaque_absorptance_by_construction.pop('wall')
    if mutation=='missing_reference_rule':cfg.reference_glazing_optics=None
    if mutation=='reference_Fw_arbitrary':cfg.reference_glazing_optics.incidence_correction_factor=.8
    if mutation=='reference_already_effective':
        cfg.reference_glazing_optics.solar_factor_basis='already_angle_corrected'
        cfg.reference_glazing_optics.incidence_correction_factor=1.
    if mutation=='legacy_reference_blind':cfg.reference_blind_control='legacy_uncontrolled'
    if mutation=='reference_frame_inherit':cfg.constructions['window'].glazing_optics.glazing_fraction=.7
    if mutation=='wrong_solar_fraction':z.solar_convective_fraction=.2
    if mutation=='detailed_shading':cfg.solar_evidence.method='iso52016_detailed'
    if mutation=='invalid_shading_over075':cfg.solar_evidence.fixed_shading_factor.value=.8;cfg.fixed_shading_factor=.8
    if mutation=='opaque_door':
        e=next(e for e in c['envelope'] if e['id']==w.id);e['construction_kind']='door'
        cfg.constructions[e['construction']].glazing_optics=None;cfg.constructions[e['construction']].absorptance=.6
    if mutation=='stale_geometry_area':c['envelope'][0]['area_m2']+=.2
    c['configuration_sha256']=_config_hash(cfg)
    c['solar_accepted']=True;c['glazing_accepted']=True;c['reference_shading_accepted']=True
    observed=accept.evaluate(cfg,c)
    assert observed['status']!='verified_component_for_declared_scope',(mutation,observed)
    if mutation=='low_sun_DNI':assert observed['reasons'][0]['code']=='solar_full_year_BR_identity'


@pytest.mark.parametrize('mutation',['missing_role','purpose_swap','input_sha','kernel_sha','source_plane',
    'monthly_window','annual_window','monthly_opaque','annual_opaque','mode_swap','wrong_gains',
    'wrong_gain_mix','gain_iteration','missing_hour','bool_result_clock','cooling_power','np_infinite'])
def test_result_binding_rejects_stale_role_or_heat_reports(mutation):
    cfg,c,cases=deepcopy(_authored_reports());row=cases['actual'];z=row['physical_input'].zones[0]
    t=row['thermal'];zid=z.id
    if mutation=='missing_role':cases.pop('reference_requirement')
    if mutation=='purpose_swap':cases['reference_requirement']=deepcopy(cases['actual'])
    if mutation=='input_sha':t['input_sha256']='0'*64
    if mutation=='kernel_sha':t['implementation_sha256']='0'*64
    if mutation=='source_plane':z.hours[744].irradiation_w_m2[next(iter(z.hours[744].irradiation_w_m2))]+=1
    if mutation=='monthly_window':t['monthly_zone_balance']['zones'][zid][0]['solar_gains_kwh']+=1
    if mutation=='annual_window':t['annual_balance']['transmitted_solar_kwh']+=1
    if mutation=='monthly_opaque':t['boundary_flow_audit']['monthly'][0]['absorbed_solar_kwh']+=1
    if mutation=='annual_opaque':t['boundary_flow_audit']['annual']['absorbed_solar_kwh']+=1
    if mutation=='mode_swap':
        m=t['monthly_zone_balance']['zones'][zid][0]['modes'];m['heating']['solar_gains_kwh'],m['free']['solar_gains_kwh']=m['free']['solar_gains_kwh'],m['heating']['solar_gains_kwh']
    if mutation=='wrong_gains':z.hours[744].internal_gains_w+=1
    if mutation=='wrong_gain_mix':z.hours[744].internal_convective_fraction=.9
    if mutation in ('wrong_gains','wrong_gain_mix'):
        t['input_sha256']=hashlib.sha256(row['physical_input'].model_dump_json().encode()).hexdigest()
    if mutation=='gain_iteration':row['systems']['recoverable_zone_kwh'][zid][0]=.01
    if mutation=='missing_hour':t['hourly'].pop()
    if mutation=='bool_result_clock':t['hours_calculated']=True
    if mutation=='cooling_power':t['hourly'][0]['zones'][zid]['power_w']=-1.
    if mutation=='np_infinite':t['annual_balance']['transmitted_solar_kwh']=np.float64('inf')
    observed=accept.evaluate(cfg,c,cases)
    assert observed['status']!='verified_component_for_declared_scope',(mutation,observed)


def test_numpy_monthly_reports_preserve_identical_acceptance_and_strict_clock():
    cfg,c,cases=deepcopy(_authored_reports());before=accept.evaluate(cfg,c,cases)
    assert before['status']=='verified_component_for_declared_scope',before['reasons']
    for row in cases.values():
        thermal=row['thermal'];zid=row['physical_input'].zones[0].id
        for month in thermal['monthly_zone_balance']['zones'][zid]:
            month['solar_gains_kwh']=np.float64(month['solar_gains_kwh'])
        for month in thermal['boundary_flow_audit']['monthly']:
            month['absorbed_solar_kwh']=np.float64(month['absorbed_solar_kwh'])
    after=accept.evaluate(cfg,c,cases)
    assert after['status']=='verified_component_for_declared_scope',after['reasons']
    assert after['accepted_scope_sha256']==before['accepted_scope_sha256']


def test_solar_absence_does_not_require_an_unused_reference_optical_method():
    _,cfg,c,_=_context()
    # Recompile genuine absence: remove windows from the authored geometry and
    # use source-declared zero opaque absorption. No missing value means zero.
    doc,_,_,_=_context();doc.rooms[0].openings=[]
    cfg.opening_constructions={}
    cfg.solar_evidence=None;cfg.solar_perez=None;cfg.reference_glazing_optics=None
    absent=adapter.compile_project(doc,cfg)
    observed=accept.evaluate(cfg,absent)
    assert observed['status']=='not_applicable',observed['reasons']
    assert observed['whole_solar_method_accepted'] is False


@pytest.mark.parametrize('port',['opaque_absorption','window_transmission'])
def test_absence_requires_zero_actual_physical_solar_ports_too(port):
    doc,cfg,_,_=_context();doc.rooms[0].openings=[];cfg.opening_constructions={}
    cfg.solar_evidence=None;cfg.reference_glazing_optics=None
    absent=adapter.compile_project(doc,cfg)
    face=next(s for s in absent['actual'].zones[0].surfaces if s.boundary=='outdoors')
    if port=='opaque_absorption':face.solar_absorptance=.6
    else:face.window_solar_transmittance=.3
    observed=accept.evaluate(cfg,absent)
    assert observed['status'] not in ('not_applicable','verified_component_for_declared_scope'),observed


def test_sourced_positive_opaque_only_does_not_need_unused_reference_glass():
    doc,cfg,_,_=_context();doc.rooms[0].openings=[];cfg.opening_constructions={}
    cfg.constructions['wall'].absorptance=.6
    cfg.solar_evidence.opaque_absorptance_by_construction['wall'].value=.6
    cfg.reference_glazing_optics=None
    compiled=adapter.compile_project(doc,cfg)
    observed=accept.evaluate(cfg,compiled)
    assert observed['status']=='verified_component_for_declared_scope',observed['reasons']
    for role,row in observed['observations_by_role'].items():
        assert row['windows']==[] and row['transmitted_solar_kwh']==0
        assert row['exterior_absorbed_solar_kwh']>0


@pytest.mark.parametrize('method,beam,diffuse,fixed,expected',[
    ('iso52016_eq69_constant_direct_obstacle',300,100,F(3,4),F(2106,5)),
    ('iso52016_eq69_constant_direct_obstacle',0,100,F(3,4),F(648,5)),
    ('iso52016_eq69_constant_direct_obstacle',300,100,F(0),F(648,5)),
    ('cz264_annex5_c5_simplified',300,100,F(3,4),F(1944,5)),
    ('cz264_annex5_c5_simplified',0,100,F(3,4),F(486,5)),
    ('cz264_annex5_c5_simplified',300,100,F(0),F(0))])
def test_explicit_obstacle_coefficients_remain_distinct_in_real_compiler(monkeypatch,method,beam,diffuse,fixed,expected):
    """Prescribed radiation boundary isolates Eq69, not Perez/climate validity.

    The total plane heat contains50W/m2 circumsolar in the first case;
    ISO52010's differently named direct+cirumsolar port must not shade it.
    """
    from backend import penb_climate
    doc,cfg,_,_=_context();position=171*24+12;plane='a180t90'
    cfg.solar_evidence.method=method
    cfg.fixed_shading_factor=float(fixed);cfg.solar_evidence.fixed_shading_factor.value=float(fixed)
    geometry=solar_iso.sun_path([172],[13],49.74,15.34,1.)
    altitude=math.radians(float(geometry['altitude_deg'][0]));azimuth=math.radians(float(geometry['azimuth_north_clockwise_deg'][0]))
    incidence=max(0.,math.cos(altitude)*math.cos(azimuth-math.pi));assert incidence>0
    cfg.solar_perez.direct_normal_w_m2[position]=beam/incidence
    climate=deepcopy(penb_climate.hourly())
    climate[position]['beam_horizontal_w_m2']=beam/incidence*math.sin(altitude)
    climate[position]['global_horizontal_w_m2']=climate[position]['diffuse_horizontal_w_m2']+climate[position]['beam_horizontal_w_m2']
    original=solar_iso.calculate
    def source_boundary(case):
        r=original(case);v=r['planes'][plane]
        v['total_w_m2'][position]=beam+diffuse
        v['direct_and_circumsolar_w_m2'][position]=beam+50
        v['diffuse_w_m2'][position]=diffuse-50
        return r
    monkeypatch.setattr(penb_climate,'hourly',lambda:deepcopy(climate))
    monkeypatch.setattr(solar_iso,'calculate',source_boundary)
    compiled=adapter.compile_project(doc,cfg);z=compiled['actual'].zones[0]
    s=next(s for s in z.surfaces if s.kind=='window');h=z.hours[744+position]
    # Geometry3m2 is represented to ordinary floating roundoff, so preserve
    # its measured compiled area while the rational oracle fixes the formula.
    near(s.area_m2*s.window_solar_transmittance*h.irradiation_w_m2[s.solar_plane],expected*F(str(s.area_m2))/3)


def test_c5_legacy_absence_reproduces_the_prechange_physical_services_and_solar_snapshot():
    root=Path(__file__).resolve().parents[1]/'artifacts/penb-solar-2026-10-27/acceptance001/c5-beam-only-fix001'
    p=root/'before-legacy-no-evidence.json.gz'
    assert hashlib.sha256(p.read_bytes()).hexdigest()=='18b3391da491a288218bf156e2a93626299f38cbffcb0039cddf27e2564adb1f'
    before=json.loads(gzip.decompress(p.read_bytes()))
    doc,cfg,_,_=_context();cfg.solar_evidence=None
    compiled=adapter.compile_project(doc,cfg)
    refs=references.build_references(compiled,cfg,requirement_regime='nzeb_2022',
        selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    assert compiled['actual'].model_dump(mode='json')==before['actual']
    for role in ['classification','requirement']:
        assert refs[role]['case'].model_dump(mode='json')==before[role]
    for key in ['services','solar','plane_definitions']:assert compiled[key]==before[key]
    assert 'fixed_obstacle_audit' not in compiled['solar']


@pytest.mark.parametrize('method',METHODS)
def test_c5_opaque_same_orientation_and_PV_stay_unshaded_and_legacy_equal(method):
    doc,cfg,_,_=_context(method)
    cfg.constructions['wall'].absorptance=.6
    cfg.solar_evidence.opaque_absorptance_by_construction['wall'].value=.6
    corrected=adapter.compile_project(doc,cfg)
    cfg.solar_evidence=None;legacy=adapter.compile_project(doc,cfg)
    assert corrected['plane_definitions']==legacy['plane_definitions']
    assert corrected['services']['pv_irradiation_w_m2']==legacy['services']['pv_irradiation_w_m2']
    assert not any('__iso52016_eq69' in key for key in corrected['plane_definitions'])
    window=next(s for s in corrected['actual'].zones[0].surfaces if s.kind=='window')
    assert window.solar_plane==('a180t90__iso52016_eq69_fixed_obstacles' if method==METHODS[1] else 'a180t90')
    for s in corrected['actual'].zones[0].surfaces:
        old=next(v for v in legacy['actual'].zones[0].surfaces if v.id==s.id)
        if s.kind=='opaque':
            assert s.model_dump(mode='json')==old.model_dump(mode='json')
            assert [h.irradiation_w_m2[s.solar_plane] for h in corrected['actual'].zones[0].hours]==[h.irradiation_w_m2[old.solar_plane] for h in legacy['actual'].zones[0].hours]
    same_south=next(s for s in corrected['actual'].zones[0].surfaces if s.kind=='opaque' and s.solar_plane=='a180t90')
    assert same_south.solar_absorptance==.6


@pytest.mark.parametrize('method,beam,diffuse,expected_heat_I',[
    (METHODS[0],300,50,350),(METHODS[1],300,50,275),(None,300,50,70),
    (METHODS[0],0,350,350),(METHODS[1],0,350,70),(None,0,350,70)])
def test_c5_reference_manual_controller_uses_postfixed_pre_active_irradiance(monkeypatch,method,beam,diffuse,expected_heat_I):
    from backend import penb_climate
    doc,cfg,_,_=_context(method or METHODS[0]);position=171*24+12;plane='a180t90'
    if method is None:cfg.solar_evidence=None
    geometry=solar_iso.sun_path([172],[13],49.74,15.34,1.)
    altitude=math.radians(float(geometry['altitude_deg'][0]));azimuth=math.radians(float(geometry['azimuth_north_clockwise_deg'][0]))
    incidence=math.cos(altitude)*math.cos(azimuth-math.pi)
    cfg.solar_perez.direct_normal_w_m2[position]=beam/incidence
    cfg.solar_perez.direct_normal_w_m2[position-1]=0.
    climate=deepcopy(penb_climate.hourly())
    for i,horizontal_beam in [(position,beam/incidence*math.sin(altitude)),(position-1,0.)]:
        climate[i]['beam_horizontal_w_m2']=horizontal_beam
        climate[i]['global_horizontal_w_m2']=climate[i]['diffuse_horizontal_w_m2']+horizontal_beam
    original=solar_iso.calculate
    def boundary(case):
        r=original(case)
        for i,beam_value,diffuse_value in [(position-1,0,100),(position,beam,diffuse)]:
            r['planes'][plane]['total_w_m2'][i]=beam_value+diffuse_value
            r['planes'][plane]['direct_and_circumsolar_w_m2'][i]=beam_value+25
            r['planes'][plane]['diffuse_w_m2'][i]=diffuse_value-25
        return r
    monkeypatch.setattr(penb_climate,'hourly',lambda:deepcopy(climate))
    monkeypatch.setattr(solar_iso,'calculate',boundary)
    compiled=adapter.compile_project(doc,cfg)
    refs=references.build_references(compiled,cfg,requirement_regime='nzeb_2022',
        selection_policy=cfg.reference_selection_policy,boundary_contexts=cfg.reference_boundary_contexts)
    for purpose in ['classification','requirement']:
        z=refs[purpose]['case'].zones[0];s=next(s for s in z.surfaces if s.kind=='window');h=z.hours[744+position]
        # ISO direct:275; aggregate C5 controller:262.5 but heat plane350.
        # Both retain the preceding open state; legacy raw350 closes to70.
        near(h.irradiation_w_m2[s.solar_plane],expected_heat_I)
        near(s.window_solar_transmittance,F(9,25) if method==METHODS[1] else F(27,100))
        audit=refs[purpose]['audit']['reference_shading_audit'][0]
        if method is None:assert 'control_irradiance' not in audit
        else:assert audit['control_irradiance']=='after_fixed_obstacles_before_active_blind'


@pytest.mark.parametrize('total,beam,factor',[
    ([100.],[101.],.75),([100.],[-1.],.75),([float('nan')],[0.],.75),
    ([100.],[float('inf')],.75),([100.,100.],[0.],.75),([100.],[10.],True)])
def test_c5_invalid_radiation_or_factor_is_rejected_without_clipping(total,beam,factor):
    from backend import penb_solar_shading
    with pytest.raises(ValueError):penb_solar_shading.fixed_obstacle_irradiance(total,beam,factor)


@pytest.mark.parametrize('old_method,new_method',[(METHODS[0],METHODS[1]),(METHODS[1],METHODS[0])])
def test_coefficient_definition_swap_cannot_relabel_existing_physical_ports(old_method,new_method):
    _,cfg,compiled,_=_context(old_method)
    cfg.solar_evidence.method=new_method
    compiled['configuration_sha256']=_config_hash(cfg)
    compiled['solar_accepted']=True
    review=accept.evaluate(cfg,compiled)
    assert review['status']!='verified_component_for_declared_scope',review
    assert review['reasons'][0]['code']=='solar_fixed_obstacle_plane'


def test_C5_total_preserves_original_actual_optics_and_raw_planes():
    doc,cfg,compiled,_=_context(METHODS[0])
    cfg.solar_evidence=None
    legacy=adapter.compile_project(doc,cfg)
    assert compiled['actual'].model_dump(mode='json')==legacy['actual'].model_dump(mode='json')
    assert compiled['solar']==legacy['solar']
    assert compiled['services']==legacy['services']
    assert compiled['plane_definitions']==legacy['plane_definitions']
