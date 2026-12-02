"""Bounded source-bound short-wave solar transport; no annual solver.

The statutory C.5(a) aggregate simplification is a separate route from the
detailed C.5(b)/Annex F calculation, not an identity of coefficient symbols.
"""
import hashlib
import json
import math
from numbers import Real
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from .models import Model
from .penb_normative import Basis


class SolarSourceValue(Model):
    value: float = Field(strict=True, ge=0, le=1)
    source_basis: Basis


class SolarEvidence(Model):
    method: Literal['cz264_annex5_c5_simplified', 'iso52016_eq69_constant_direct_obstacle', 'iso52016_detailed']
    fixed_shading_factor: SolarSourceValue
    opaque_absorptance_by_construction: dict[str, SolarSourceValue] = Field(max_length=100)

    @model_validator(mode='after')
    def simplified_bound(self):
        if self.method == 'cz264_annex5_c5_simplified' and self.fixed_shading_factor.value > .75:
            raise ValueError('Zjednodušený souhrnný Fsh podle přílohy5 C.5 nesmí překročit0.75; rám ani další geometrický horizont se do něj nepřidávají podruhé.')
        return self


METHOD = 'explicit_distinct_obstacle_operator_MPO52010_constant_optics_single_zone'
ROLE_FOR_PURPOSE = {'classification':'reference', 'requirement':'reference_requirement'}
SOURCE_REVIEW = 'artifacts/penb-solar-2026-10-27/source001/primary-clause-review.json'
C5_SOURCE_CHOICE_REVIEW = 'artifacts/penb-solar-bridge-2026-10-28/source-review/source-bridge-review.json'
KERNEL_REVIEW = 'artifacts/penb-solar-2026-10-27/acceptance001/kernel-witness006.json'
YEAR, WARMUP = 8760, 744
PEREZ = (
    (-.008,.588,-.062,-.060,.072,-.022), (.130,.683,-.151,-.019,.066,-.029),
    (.330,.487,-.221,.055,-.064,-.026), (.568,.187,-.295,.109,-.152,-.014),
    (.873,-.392,-.362,.226,-.462,.001), (1.132,-1.237,-.412,.288,-.823,.056),
    (1.060,-1.600,-.359,.264,-1.127,.131), (.678,-.327,-.250,.156,-1.377,.251))
REVIEWED_SOURCES = {
    'epb_building.py':'6dfd4276c04b746769db9d360e08f91d5e11984c73a45e9a6717074a931e95f3',
    'penb_solar.py':'ce5484c10959285bcdec6d6c9501dcbc4d823dab19ef5855f743807df24fe78c',
    'penb_solar_iso.py':'e54f02b2a568a3de3dfcdf07ab8d9abeaec9fb372208d57765178277a3431ffa',
    'penb_shading.py':'3cc65ff7b94c56179d7c8073bb2d33f26437c31fa26682b7e4749bcd27fdbe84',
    'penb_project_adapter.py':'0327953f4cafa22d02ac9aa97ca1ae92352c74f4a9663e2428d9aed055880c6c',
    'penb_reference_calculation.py':'1b85f2a5ecffdb5c10c08a911aedeefbc226ab07dbc0b4b53ba8e78a6ca794db',
    'penb_solar_shading.py':'d01ec5a156cc56dd05a3bd421e0180fd0fd665fd3b0cd61a9d4747d86b8d64d3',
}


class _Rejected(ValueError):
    def __init__(self, code, detail, *, method=False):
        super().__init__(detail)
        self.code, self.detail, self.method = code, detail, method


def _need(condition, code, detail, *, method=False):
    if not condition:
        raise _Rejected(code, detail, method=method)


def _raw(value, *, python=False):
    return value.model_dump(mode='python' if python else 'json') if hasattr(value, 'model_dump') else value


def _sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _real(value):
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)


def _close(value, wanted):
    return _real(value) and math.isclose(value, wanted, rel_tol=2e-12, abs_tol=1e-8)


def _building(value):
    from .epb_building import Building
    from .penb_hourly import MONTH_HOURS
    raw = _raw(value, python=True)
    _need(isinstance(raw, dict) and isinstance(raw.get('zones'), list), 'physical_clock', 'Missing physical zone/hour input.')
    months = [12]*WARMUP+[m for m,n in enumerate(MONTH_HOURS,1) for _ in range(n)]
    for z in raw['zones']:
        _need(type(z.get('warmup_hours')) is int and z['warmup_hours'] == WARMUP and
            isinstance(z.get('hours'), list) and len(z['hours']) == WARMUP+YEAR,
            'physical_clock', 'Expected strict integer744 warmup and9504 physical rows.')
        for n,(h,month) in enumerate(zip(z['hours'], months)):
            _need(type(h.get('month')) is int and type(h.get('hour_ending')) is int and
                (h['month'],h['hour_ending']) == (month,n%24+1),
                'physical_clock', f'Invalid raw month/hour clock at physical row{n+1}.')
    return Building.model_validate(raw)


def _geometry(day, hour, latitude, longitude, utc):
    """Independent scalar literal ISO52010 geometry, not a vector-helper call."""
    d = math.radians(360/365*day)
    dec = math.radians(.33281-22.984*math.cos(d)-.3499*math.cos(2*d)-.1398*math.cos(3*d)
        +3.7872*math.sin(d)+.03205*math.sin(2*d)+.07187*math.sin(3*d))
    eq = (2.6+.44*day if day<21 else 5.2+9*math.cos((day-43)*.0357) if day<136 else
        1.4-5*math.cos((day-135)*.0449) if day<241 else
        -6.3-10*math.cos((day-306)*.036) if day<336 else .45*(day-359))
    omega = math.radians((15*(12.5-(hour-eq/60-(utc-longitude/15)))+180)%360-180)
    lat = math.radians(latitude)
    sine = math.sin(dec)*math.sin(lat)+math.cos(dec)*math.cos(lat)*math.cos(omega)
    altitude = max(0.,math.degrees(math.asin(min(1.,max(-1.,sine)))))
    if altitude < .0001: altitude = 0.
    return dec, omega, lat, altitude


def _plane_irradiance(day, geometry, dhi, dni, albedo, azimuth, tilt):
    """Independent scalar Table8/9 and Eqs26–39; K1.014, solar ALTITUDE."""
    dec, omega, lat, altitude = geometry
    ar = math.radians(altitude)
    zen = math.pi/2-ar
    air_mass = 1/(math.sin(ar)+.15*(altitude+3.885)**-1.253) if altitude<10 else 1/math.sin(ar)
    extra = 1370*(1+.033*math.cos(math.radians(360/365*day)))
    epsilon = 1+(dni/dhi)/(1+1.014*ar**3) if dhi else 999.
    index = sum(epsilon>=edge for edge in (1.065,1.230,1.500,1.950,2.800,4.500,6.200))
    c = PEREZ[index] if dhi else (0.,)*6
    brightness = air_mass*dhi/extra
    f1 = max(0.,c[0]+c[1]*brightness+c[2]*zen)
    f2 = c[3]+c[4]*brightness+c[5]*zen
    gamma, beta = math.radians(180-azimuth), math.radians(tilt)
    incidence = max(0.,math.sin(dec)*math.sin(lat)*math.cos(beta)-math.sin(dec)*math.cos(lat)*math.sin(beta)*math.cos(gamma)
        +math.cos(dec)*math.cos(lat)*math.cos(beta)*math.cos(omega)
        +math.cos(dec)*math.sin(lat)*math.sin(beta)*math.cos(gamma)*math.cos(omega)
        +math.cos(dec)*math.sin(beta)*math.sin(gamma)*math.sin(omega))
    denominator = max(math.cos(math.radians(85)),math.cos(zen))
    sky = dhi*((1-f1)*(1+math.cos(beta))/2+f1*incidence/denominator+f2*math.sin(beta))
    ground = (dhi+dni*math.sin(ar))*albedo*(1-math.cos(beta))/2
    return dni*incidence+sky+ground


def _pure_beam_irradiance(geometry, dni, azimuth, tilt):
    """Independent scalar beam excluding circumsolar, for ISO52016 Eq69."""
    dec,omega,lat,_=geometry
    gamma,beta=math.radians(180-azimuth),math.radians(tilt)
    incidence=max(0.,math.sin(dec)*math.sin(lat)*math.cos(beta)-math.sin(dec)*math.cos(lat)*math.sin(beta)*math.cos(gamma)
        +math.cos(dec)*math.cos(lat)*math.cos(beta)*math.cos(omega)
        +math.cos(dec)*math.sin(lat)*math.sin(beta)*math.cos(gamma)*math.cos(omega)
        +math.cos(dec)*math.sin(beta)*math.sin(gamma)*math.sin(omega))
    return dni*incidence


def _manual(irradiance, initially_closed=False):
    state, factors = initially_closed, []
    for value in irradiance:
        if value>300: state=True
        elif value<200: state=False
        factors.append(.2 if state else 1.)
    return factors


def _eligible(azimuth, tilt):
    _need(tilt in (0.,90.) and (tilt == 0. or azimuth in (0.,90.,180.,270.)),
        'unreviewed_reference_sector', 'Initial reference shade proof covers exact cardinal vertical windows or horizontal windows, not an inferred22.5degree sector boundary.', method=True)
    return tilt == 0. or azimuth in (90.,180.,270.)


def _without_gains(case):
    raw=case.model_dump(mode='json')
    for z in raw['zones']:
        for h in z['hours']:
            h.pop('internal_gains_w');h.pop('internal_convective_fraction')
    return raw


def _check_result(row, expected, role, window_heat, absorbed_heat):
    from . import epb_building
    from .penb_hourly import MONTH_HOURS
    _need(isinstance(row,dict), 'missing_result_role', f'{role}: computed result is missing.')
    physical=_building(row.get('physical_input'))
    _need(_sha(_without_gains(physical))==_sha(_without_gains(expected)),
        'stale_solar_physical_input', f'{role}: result solar/geometry/clock input differs from its fresh physical role.')
    thermal,systems=row.get('thermal'),row.get('systems')
    _need(isinstance(thermal,dict) and isinstance(systems,dict), 'missing_result_context', f'{role}: thermal/system context is missing.')
    _need(thermal.get('input_sha256')==hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
        'stale_solar_result_identity', f'{role}: thermal input hash does not bind the actual physical payload.')
    _need(thermal.get('implementation_sha256')==epb_building.IMPLEMENTATION_SHA256 and thermal.get('engine')==epb_building.VERSION,
        'unreviewed_result_kernel', f'{role}: result kernel differs from the current reviewed implementation.', method=True)
    _need(type(thermal.get('hours_calculated')) is int and thermal['hours_calculated']==YEAR and
        type(thermal.get('warmup_hours')) is int and thermal['warmup_hours']==WARMUP,
        'result_clock', f'{role}: expected integer8760 result hours and744 warmup.')
    zid=expected.zones[0].id
    recovery=row.get('applied_recoveries_kwh')
    returned=systems.get('recoverable_zone_kwh')
    _need(isinstance(recovery,dict) and set(recovery)=={zid} and isinstance(returned,dict) and set(returned)=={zid},
        'missing_coupled_gain_binding', f'{role}: applied and returned gain arrays are required, not arbitrary ignored internal gains.')
    arrays=[]
    for label,values in [('applied',recovery[zid]),('returned',returned[zid])]:
        _need(isinstance(values,(list,tuple)) and len(values)==YEAR and all(_real(v) and v>=0 for v in values),
            'invalid_recoverable_heat', f'{role}: {label} recoveries require8760 nonnegative finite real values.')
        arrays.append([float(v) for v in values])
    applied,following=arrays
    _need(max(abs(a-b) for a,b in zip(applied,following))<1e-6,
        'unclosed_coupled_gains', f'{role}: actual recovered-heat iteration does not close its production stopping criterion.')
    for n,(base,final) in enumerate(zip(expected.zones[0].hours,physical.zones[0].hours)):
        added=applied[(n-WARMUP)%YEAR]*1000
        _need(_close(final.internal_gains_w,base.internal_gains_w+added),
            'changed_coupled_gains', f'{role}: changed nonsolar gain at physical row{n+1}.')
        f=base.internal_convective_fraction
        if f is None:
            _need(final.internal_convective_fraction is None and (not added or expected.zones[0].internal_convective_fraction==.4),
                'changed_gain_mixture', f'{role}: unsupported changed implicit gain mixture at physical row{n+1}.')
        else:
            wanted=f if not added else (base.internal_gains_w*f+.4*added)/(base.internal_gains_w+added)
            _need(_close(final.internal_convective_fraction,wanted), 'changed_gain_mixture',
                f'{role}: wrong explicitly weighted gain mixture at physical row{n+1}.')
    hourly=thermal.get('hourly')
    _need(isinstance(hourly,list) and len(hourly)==YEAR, 'result_clock', f'{role}: full8760 ordered zone results are required.')
    reports=thermal.get('monthly_zone_balance',{}).get('zones',{}).get(zid)
    boundary=thermal.get('boundary_flow_audit')
    _need(isinstance(reports,list) and len(reports)==12 and isinstance(boundary,dict) and
        isinstance(boundary.get('monthly'),list) and len(boundary['monthly'])==12,
        'missing_solar_reports', f'{role}: complete monthly room and exterior boundary reports are required.')
    start=0
    for m,length in enumerate(MONTH_HOURS,1):
        end=start+length
        heat=math.fsum(window_heat[start:end])/1000
        absorbed=math.fsum(absorbed_heat[start:end])/1000
        report,external=reports[m-1],boundary['monthly'][m-1]
        _need(type(report.get('month')) is int and report['month']==m and type(external.get('month')) is int and external['month']==m and
            _close(report.get('solar_gains_kwh'),heat) and _close(external.get('absorbed_solar_kwh'),absorbed),
            'solar_monthly_heat_ledger', f'{role}: window heat or separate opaque exterior absorption differs in month{m}.')
        modes={mode:0. for mode in ('heating','free','cooling')}
        for n in range(start,end):
            state=hourly[n].get('zones',{}) if isinstance(hourly[n],dict) else {}
            _need(set(state)=={zid} and isinstance(state[zid],dict) and _real(state[zid].get('power_w')),
                'result_clock', f'{role}: invalid ordered zone result at hour{n+1}.')
            power=state[zid]['power_w']
            _need(power>=-1e-7,'cooling_outside_scope',f'{role}: active cooling is outside this H-only composition.',method=True)
            mode='heating' if power>1e-7 else 'cooling' if power<-1e-7 else 'free'
            modes[mode]+=window_heat[n]/1000
        _need(isinstance(report.get('modes'),dict) and all(isinstance(report['modes'].get(mode),dict) and
            _close(report['modes'][mode].get('solar_gains_kwh'),value) for mode,value in modes.items()),
            'solar_mode_heat_ledger',f'{role}: heating/free/cooling solar gain grouping differs in month{m}.')
        start=end
    total=math.fsum(window_heat)/1000
    absorption=math.fsum(absorbed_heat)/1000
    _need(_close(thermal.get('annual_balance',{}).get('transmitted_solar_kwh'),total) and
        _close(boundary.get('annual',{}).get('absorbed_solar_kwh'),absorption),
        'solar_annual_heat_ledger',f'{role}: annual window and separate exterior absorbed heat do not close.')
    return dict(transmitted_solar_kwh=total,exterior_absorbed_solar_kwh=absorption,
        physical_input_sha256=thermal['input_sha256'],reporting_hours_checked=YEAR,monthly_reports_checked=12,
        coupled_gain_binding_verified=True,full_hourly_surface_states_reconstructed=False)


def evaluate(configuration, compiled, system_cases=None):
    """Fresh source/role solar review; never an approval-flag consumer."""
    result=dict(method=METHOD,status='input_context_missing',scope='single_zone_MPO_explicit_constant_optics_declared_obstacle_operator',
        phase='results' if system_cases is not None else 'inputs_and_operator_only',reasons=[],observations_by_role={},
        irradiance_source_verified=False,glazing_optics_verified=False,reference_shading_verified=False,
        kernel_gain_mapping_verified=False,hourly_heat_inputs_verified=False,heat_results_checked=False,
        accepted_scope_sha256=None,whole_room_solver_verified=False,whole_solar_method_accepted=False,
        product_authenticity_verified=False,can_issue=False,source_review=SOURCE_REVIEW,kernel_review=KERNEL_REVIEW,
        method_route=None,source_choice_review=None,detailed_interface_required=True,
        legal_operator_choice_fully_verified=False,
        limitations=['Two explicit coefficient definitions are checked separately: published C5 aggregate-total convention or a constant direct coefficient in Eq69; they are never implicitly identified.',
            'This checks8760 transmitted heat inputs and separate exterior absorption plus computed monthly/annual reports; it does not reconstruct every dynamic surface state.',
            'Detailed obstacle geometry, actual movable shading, arbitrary angular optics, noncardinal reference sectors and cooling composition require their own reviewed methods.',
            'C5(a) is an independently selected national aggregate simplification; it does not require or establish identity with the alternative detailed AnnexF EqF1-to-Eq69 coefficient composition, which remains unaccepted.',
            'Actual constant incidence corrections are sourced inputs; the reviewed reference subset uses normal-incidence gR0.5 with Fw0.90 under ISO52016 E.3/TableB.22, not arbitrary effective-reference corrections.'])
    try:
        from . import epb_building,penb_climate
        from .penb_solar_iso import SolarInput
        from .penb_assessment_models import GlazingOptics,ReferenceGlazingOptics
        from .penb_assessment_calc import reference_plan
        from .penb_reference_calculation import build_references
        _need(compiled.get('configuration_sha256')==_sha(configuration.model_dump(mode='json')),
            'stale_compiled_configuration','Compiled solar context does not match current typed configuration.')
        actual=_building(compiled['actual'])
        _need(len(actual.zones)==1 and set(configuration.zones)=={actual.zones[0].id},
            'solar_multizone_outside_scope','Initial solar proof is limited to one physical zone.',method=True)
        z=actual.zones[0];zid=z.id
        entries={e['id']:e for e in compiled['envelope']}
        _need(set(entries)=={s.id for s in z.surfaces},'solar_envelope_context','Every physical element needs exactly its current compiler envelope identity.')
        used=any(e['boundary']=='Outdoors' and (e.get('construction_kind')=='window' or
            configuration.constructions[e['construction']].absorptance>0) for e in entries.values())
        if not used:
            _need(all(s.solar_absorptance==0 and s.window_solar_transmittance==0 for s in z.surfaces),
                'solar_absence_physical_context',
                'A source-declared absence cannot hide a positive short-wave port in the actual physical input.')
            result['status']='not_applicable'
            return result
        _need(actual.partition_coupling=='uncoupled_iso52016' and configuration.zone_coupling=='uncoupled_iso52016' and
            not actual.partitions and not actual.air_links and not actual.directed_airflow and not actual.external_unconditioned,
            'solar_kernel_scope','Only the reviewed uncoupled one-zone solar insertion is accepted.',method=True)
        _need(not configuration.zones[zid].cooling_enabled and z.cooling_capacity_w==0 and not any(h.cooling_enabled for h in z.hours),
            'solar_cooling_outside_scope','The current combined scope is H-only.',method=True)
        _need(getattr(z,'active_ahu_supply',None) is None,'solar_active_AHU_outside_reviewed_scope',
            'The independently preserved solar-kernel branch has no active AHU supply.',method=True)
        observed={name:hashlib.sha256((Path(epb_building.__file__).parent/name).read_bytes()).hexdigest() for name in REVIEWED_SOURCES}
        result['reviewed_implementation_hashes']=observed
        result['literal_reviewed_sources_match']=observed==REVIEWED_SOURCES
        result['source_revision_match_basis']='literal_original_solar_source_pins'
        source_preservation=None
        if observed!=REVIEWED_SOURCES:
            from . import penb_solar_core_preservation
            source_preservation=penb_solar_core_preservation.review(configuration,compiled,observed)
            result['source_preservation']=source_preservation
            if not source_preservation['verified']:
                source_preservation=penb_solar_core_preservation.review_current(configuration,compiled,observed)
                result['current_source_review']=source_preservation
            result['source_revision_match_basis']=(source_preservation['preservation_basis']
                if source_preservation['verified'] else 'unreviewed_solar_source_revision')
        _need(observed==REVIEWED_SOURCES or source_preservation is not None and source_preservation['verified'] is True,
            'unreviewed_solar_revision','Solar/compiler/reference/kernel source revision needs an independent review.',method=True)
        evidence=getattr(configuration,'solar_evidence',None)
        _need(evidence is not None,'missing_solar_evidence','Provide source-valued simplified fixed shading and used opaque absorptances.')
        evidence=SolarEvidence.model_validate(_raw(evidence,python=True))
        _need(evidence.method in ('cz264_annex5_c5_simplified','iso52016_eq69_constant_direct_obstacle')
              and not configuration.element_shading and not configuration.element_near_shading,
            'unsupported_or_duplicate_shading','The two explicit constant-coefficient definitions cannot be compounded with detailed skyline/obstacle shading; full detailed AnnexF composition is outside this reviewed subset.',method=True)
        direct_operator=evidence.method=='iso52016_eq69_constant_direct_obstacle'
        operator='ISO52016_Eq69_pure_beam_only' if direct_operator else 'cz264_C5_aggregate_total_irradiance'
        result.update(selected_obstacle_operator=operator,
            method_route='ISO52016_literal_Eq69_constant_direct' if direct_operator else 'CZ264_Annex5_C5a_simplified_aggregate',
            detailed_interface_required=direct_operator,
            national_operator_identity_independently_established=None,
            ISO_operator_primary_definition_verified=direct_operator,
            Annex_F_weighted_factor_identity_established=False,
            full_ISO_detailed_obstacle_choice_verified=False,
            source_choice_review=dict(
                review=C5_SOURCE_CHOICE_REVIEW,
                status='not_accepted_for_detailed_interface' if direct_operator else 'pending_current_operand_checks',
                source_locator='ČSN EN ISO52016-1 §6.5.13.2 Eq69; detailed AnnexF interface not accepted' if direct_operator else
                    '264/2020 Sb. §3(2), příloha5 úvod a C.5(a), aktuální znění od1.9.2024; samostatná alternativa k C.5(b)',
                coefficient_identity_claimed=False,
                accepts_full_detailed_Annex_F=False,
                accepts_heat_result=False),
            source_choice=('Explicit constant coefficient at visually read Eq69 direct port; no AnnexF EqF1 coefficient composition claimed.' if direct_operator else
                'National C5(a) simplified aggregate incident-irradiance route, selected instead of detailed C5(b)/AnnexF. The total factor is used once; no identity with Eq69 direct coefficient is claimed.'))
        _need(evidence.fixed_shading_factor.value==configuration.fixed_shading_factor,
            'fixed_shading_source_context','Source-valued C.5 shading differs from the actual applied scalar.')
        _need(configuration.solar_perez is not None,'missing_explicit_solar_source','Explicit SolarInput source is required for albedo and the full8760 DNI/clock boundary.')
        explicit=SolarInput.model_validate(_raw(configuration.solar_perez,python=True))
        _need(explicit.epsilon_coefficient==1.014 and configuration.solar_transposition=='perez_mpo_midpoint_research',
            'unaccepted_solar_algorithm','NOAA and vendor/EPB coefficient variants remain separate diagnostics.',method=True)
        _need((explicit.latitude_deg,explicit.longitude_deg,explicit.utc_offset_hours)==(49.74,15.34,1.) and
            not isinstance(explicit.ground_reflectivity,list), 'solar_source_geometry','Use the source MPO location/time and explicitly sourced constant albedo.')
        _need(explicit.day_of_year==[i//24+1 for i in range(YEAR)] and explicit.hour_ending==[i%24+1 for i in range(YEAR)],
            'solar_source_clock','Solar source requires the complete ordered nonleap hour-ending year.')
        raw_solar=_raw(configuration.solar_perez,python=True)
        _need(all(type(v) is int for key in ('day_of_year','hour_ending') for v in raw_solar[key]),
            'solar_source_clock','Raw solar day/hour entries must be exact integers, not booleans/floats.')
        planes=compiled['plane_definitions']
        _need({k:_raw(v) for k,v in explicit.planes.items()}==planes,
            'solar_declared_planes_context','Declared solar source planes must agree with current physical plane definitions; ignored contradictory plane operands are not accepted.')
        climate=penb_climate.hourly()
        _need(compiled.get('solar',{}).get('climate_sha256')==penb_climate.EXPECTED_SHA256,
            'solar_climate_identity','Current compiled source is not the immutable MPO dataset.')
        expected_planes={key:[] for key in planes};expected_beams={key:[] for key in planes}
        for n,row in enumerate(climate):
            geometry=_geometry(n//24+1,n%24+1,49.74,15.34,1.)
            dhi=explicit.diffuse_horizontal_w_m2[n];dni=explicit.direct_normal_w_m2[n]
            _need(_real(dhi) and _real(dni) and dhi==row['diffuse_horizontal_w_m2'] and 0<=dni<=3000,
                'solar_component_source','DHI or source-normal DNI differs from the declared MPO boundary.')
            up=math.sin(math.radians(geometry[3]))
            _need(not (up<=0 and row['beam_horizontal_w_m2']>0) and _close(dni*up,row['beam_horizontal_w_m2']) and
                (up>0 or dni==0), 'solar_full_year_BR_identity',
                f'Hour{n+1}: DNI must preserve horizontal BR even below5degrees; no hidden cap/discard/normalization.')
            _need(_close(row['global_horizontal_w_m2'],dhi+row['beam_horizontal_w_m2']),
                'solar_horizontal_balance','The source GR=DR+BR balance is not closed.')
            for key,plane in planes.items():
                value=_plane_irradiance(n//24+1,geometry,dhi,dni,float(explicit.ground_reflectivity),plane['azimuth_deg'],plane['tilt_deg'])
                _need(_real(value) and value>=0 and value<=3000,'solar_plane_domain',f'Hour{n+1}/{key}: projected irradiance leaves the reviewed nonnegative range; never clip.',method=True)
                expected_planes[key].append(value)
                expected_beams[key].append(_pure_beam_irradiance(geometry,dni,plane['azimuth_deg'],plane['tilt_deg']))
        plan=reference_plan(compiled,configuration)
        purposes=['classification']+(['requirement'] if plan['requirement_applicable'] else [])
        refs=build_references(compiled,configuration,requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
            requirement_applicable=plan['requirement_applicable'],selection_policy=configuration.reference_selection_policy,
            boundary_contexts=configuration.reference_boundary_contexts)
        roles={'actual':actual,**{ROLE_FOR_PURPOSE[p]:refs[p]['case'] for p in purposes}}
        has_windows=any(e['boundary']=='Outdoors' and e.get('construction_kind')=='window' for e in entries.values())
        reference_optics=None
        if has_windows:
            _need(configuration.reference_glazing_optics is not None,'missing_reference_optics_source','Reference glazing must have its own gR interpretation and correction source; actual optics are not inherited.')
            reference_optics=ReferenceGlazingOptics.model_validate(_raw(configuration.reference_glazing_optics,python=True))
            _need(reference_optics.solar_factor_basis=='normal_incidence' and reference_optics.incidence_correction_factor==.9,
                'unreviewed_reference_optics_convention',
                'The reviewed reference subset is law gR0.5 interpreted at normal incidence with Fw0.90 from ISO52016 E.3/TableB.22; an arbitrary declared correction is outside this accepted subset.',method=True)
            _need(configuration.reference_blind_control=='iso52016_manual','unsupported_reference_shading','Initial reference proof uses the source-reviewed manual controller, not uncontrolled legacy shading.',method=True)
        actual_surfaces={s.id:s for s in z.surfaces}
        optical_sources={}
        for sid,entry in entries.items():
            if entry['boundary']!='Outdoors':continue
            construction=configuration.constructions[entry['construction']]
            kind=entry.get('construction_kind',entry['construction'])
            if kind=='window':
                _need(construction.glazing_optics is not None,'missing_actual_glazing_source',f'{sid}: actual glass/frame/incidence source values are required; whole-window fallback is not evidence.')
                optics=GlazingOptics.model_validate(_raw(construction.glazing_optics,python=True));optical_sources[sid]=optics
            elif kind=='door':
                _need(construction.glazing_optics is None and construction.absorptance==0,
                    'unsupported_door_solar_mapping','Positive opaque-door absorption or glazed-door optics requires its separately reviewed compiler mapping.',method=True)
            if kind!='window':
                _need(entry['construction'] in evidence.opaque_absorptance_by_construction and
                    evidence.opaque_absorptance_by_construction[entry['construction']].value==construction.absorptance,
                    'missing_opaque_absorptance_source',f'{sid}: source-valued exterior absorptance differs from the actual construction.')
        ledgers={}
        for role,case in roles.items():
            case=_building(case);zone=case.zones[0]
            _need(zone.id==zid and len(case.zones)==1 and zone.solar_convective_fraction==.1,
                'solar_zone_port_context',f'{role}: the reviewed current compiler solar port is10%convective/90%radiant.',method=True)
            transmitted=[0.]*YEAR;absorbed=[0.]*YEAR;windows=[]
            for surface in zone.surfaces:
                entry=entries[surface.id]
                base_surface=actual_surfaces[surface.id]
                _need(surface.area_m2==entry['area_m2']==base_surface.area_m2,
                    'solar_area_context',f'{role}/{surface.id}: source area changed.')
                if surface.boundary!='outdoors':
                    _need(surface.solar_absorptance==0 and surface.window_solar_transmittance==0,
                        'nonoutdoor_solar_port',f'{role}/{surface.id}: nonoutdoor shortwave port is outside scope.',method=True)
                    continue
                plane=f"a{entry['azimuth_deg']:g}t{entry['tilt_deg']:g}"
                _need(plane in planes and planes[plane]==dict(azimuth_deg=entry['azimuth_deg'],tilt_deg=entry['tilt_deg']),
                    'solar_plane_geometry',f'{role}/{surface.id}: physical orientation/plane identity differs.')
                raw_irradiation=expected_planes[plane]
                irradiation=raw_irradiation
                kind=entry.get('construction_kind',entry['construction'])
                _need(surface.kind==('window' if kind in ('window','door') else 'opaque'),
                    'solar_semantic_element_context',f'{role}/{surface.id}: computational element class contradicts its source semantic type.')
                factors=[1.]*(WARMUP+YEAR)
                expected_plane=plane
                if kind=='window':
                    optics=optical_sources[surface.id]
                    actual_g=optics.glass_solar_transmittance*optics.glazing_fraction*(optics.incidence_correction_factor or 1.)
                    g=actual_g if role=='actual' else .5*reference_optics.incidence_correction_factor*optics.glazing_fraction
                    if direct_operator:
                        irradiation=[value-beam+evidence.fixed_shading_factor.value*beam for value,beam in zip(raw_irradiation,expected_beams[plane])]
                        _need(all(_real(v) and v>=0 for v in irradiation),'solar_Eq69_domain',
                            f'{role}/{surface.id}: fixed obstacle corrected radiation leaves the nonnegative reviewed domain.',method=True)
                        expected_plane=plane+'__iso52016_eq69_fixed_obstacles'
                        control_irradiation=irradiation
                    else:
                        g*=evidence.fixed_shading_factor.value
                        control_irradiation=[value*evidence.fixed_shading_factor.value for value in raw_irradiation]
                    _need(base_surface.solar_plane==expected_plane,'solar_fixed_obstacle_plane',
                        f'{role}/{surface.id}: actual window irradiation port does not match the explicitly selected coefficient definition.')
                    if role!='actual' and _eligible(entry['azimuth_deg'],entry['tilt_deg']):
                        full=control_irradiation[-WARMUP:]+control_irradiation
                        factors=_manual(full)
                        _need(factors[WARMUP:]==_manual(full,True)[WARMUP:],
                            'reference_initial_state_dependency','The reference reporting year depends on an unsourced initial blind state.',method=True)
                        expected_plane+='__reference_manual_blind'
                    _need(_close(surface.window_solar_transmittance,g) and surface.solar_absorptance==0 and surface.solar_plane==expected_plane,
                        'solar_optical_once_only',f'{role}/{surface.id}: glass/frame/Fw/fixed shading was duplicated or the selected coefficient definition/active role was changed.')
                    windows.append(dict(surface_id=surface.id,area_m2=surface.area_m2,effective_transmittance=g,
                        glazing_fraction=optics.glazing_fraction,source_basis=optics.source_basis.model_dump(mode='json'),
                        constant_incidence_is_source_input_not_newly_derived=True,
                        fixed_obstacle_factor=evidence.fixed_shading_factor.value,
                        selected_obstacle_operator=operator,
                        fixed_obstacle_applied_to='pure_beam_irradiance_excluding_circumsolar' if direct_operator else 'aggregate_total_irradiance_via_optical_product',
                        diffuse_including_circumsolar_unchanged=direct_operator,
                        fixed_factor_embedded_in_glass_transmittance=not direct_operator,
                        manual_control_input='after_fixed_obstacles_before_active_blind',
                        active_blind_hours=sum(f<1 for f in factors[WARMUP:])))
                else:
                    g=0.
                    alpha=evidence.opaque_absorptance_by_construction[entry['construction']].value
                    _need(surface.window_solar_transmittance==0 and surface.solar_absorptance==alpha and surface.solar_plane==plane,
                        'solar_opaque_exterior_port',f'{role}/{surface.id}: opaque absorption must enter the exterior node separately from transmitted room heat.')
                for n,hour in enumerate(zone.hours):
                    i=(n-WARMUP)%YEAR
                    _need(hour.temperature_c==climate[i]['temperature_c'] and
                        _close(hour.irradiation_w_m2.get(plane),raw_irradiation[i]) and
                        (kind!='window' or not direct_operator or _close(hour.irradiation_w_m2.get(plane+'__iso52016_eq69_fixed_obstacles'),irradiation[i])) and
                        _close(hour.irradiation_w_m2.get(surface.solar_plane),irradiation[i]*factors[n]),
                        'solar_hourly_source_binding',f'{role}/{surface.id}: clock/climate/irradiance/shading differs at physical row{n+1}.')
                    if n>=WARMUP:
                        transmitted[i]+=surface.area_m2*g*irradiation[i]*factors[n]
                        absorbed[i]+=surface.area_m2*surface.solar_absorptance*raw_irradiation[i]
            ledgers[role]=(case,transmitted,absorbed)
            result['observations_by_role'][role]=dict(windows=windows,transmitted_heat_w_sha256=_sha(transmitted),
                exterior_absorbed_heat_w_sha256=_sha(absorbed),transmitted_solar_kwh=math.fsum(transmitted)/1000,
                exterior_absorbed_solar_kwh=math.fsum(absorbed)/1000,physical_hours_checked=WARMUP+YEAR,
                solar_convective_fraction=.1,fixed_factor_is_not_frame_fraction=True,
                no_detailed_shading_compounded=True)
        result.update(irradiance_source_verified=True,glazing_optics_verified=True,
            reference_shading_verified=True,kernel_gain_mapping_verified=True,hourly_heat_inputs_verified=True)
        result['required_purposes']=purposes
        if system_cases is not None:
            _need(isinstance(system_cases,dict),'missing_result_context','Used actual/reference result roles are required.')
            for role,(case,transmitted,absorbed) in ledgers.items():
                result['observations_by_role'][role]['results']=_check_result(system_cases.get(role),case,role,transmitted,absorbed)
            result['heat_results_checked']=True
        result['accepted_scope_sha256']=_sha(dict(method=METHOD,configuration_sha256=compiled['configuration_sha256'],
            sources=observed,phase=result['phase'],observations=result['observations_by_role'],
            method_route=result['method_route'],source_choice_review=C5_SOURCE_CHOICE_REVIEW))
        # Set this only after all present source, operand, port and result checks.
        # It accepts the bounded choice of C5(a), never the alternative detailed
        # interface, the whole solar method, or a preview as computed results.
        if not direct_operator:
            result['legal_operator_choice_fully_verified']=True
            result['source_choice_review']['status']='verified_for_bounded_C5a_aggregate_route'
        result['status']='verified_component_for_declared_scope'
    except _Rejected as exc:
        result['status']='method_evidence_missing' if exc.method else 'input_context_missing'
        result['reasons'].append(dict(code=exc.code,detail=exc.detail))
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,OSError) as exc:
        result['status']='input_context_missing'
        result['reasons'].append(dict(code='invalid_or_missing_typed_context',detail=f'{type(exc).__name__}: {str(exc)[:600]}'))
    return result

# Source-reviewed opt-in EN15316-2 main port; inactive legacy arithmetic is unchanged.
# See artifacts/penb-emission-main-2026-10-29/glue-peer-review001/receipt001.json
# and legacy-service001/receipt.json (six cases,1370488 exact numeric values).
# This refresh preserves only the old reviewed branches, not new-method approval.

# Inactive upstream additions independently checked against pinned originals;
# glue-peer-review002/receipt001.json under penb-emission-main-2026-10-29.
# Energy AST preserved; Document hashes must be refreshed, never inherited.
# No active-AHU or populated-document-metadata method approval is granted.
