"""Explicit hourly PV carrier/service accounting, separate from generation.

The calculation primitive verifies arithmetic, not legal eligibility by a
caller-supplied flag. National-policy evidence and actual building source
binding are separate fresh reviews. No storage, PVT, campus sharing or export
substitution benefit is silently inferred from a conservative total.
"""
import hashlib
import math
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import Field,model_validator
from .models import Model
from .penb_normative import Basis,CZ_NREN
from .penb_pv15316 import Number

METHOD='CZ264-2024-hourly-PV-no-export-benefit'
USES={'heating','cooling','ventilation','humidity','dhw','lighting','auxiliary'}
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


class Request(Model):
    method:Literal['CZ264-2024-hourly-PV-no-export-benefit']
    source_basis:Basis
    epb_electricity_kwh:dict[str,list[Number]]=Field(min_length=1,max_length=7)
    non_epb_electricity_kwh:list[Number]=Field(min_length=1,max_length=8760)
    pv_net_production_kwh:list[Number]=Field(min_length=1,max_length=8760)
    other_carriers_kwh:dict[str,dict[str,list[Number]]]=Field(default_factory=dict,max_length=30)

    @model_validator(mode='after')
    def exact_carrier_service_clock(self):
        n=len(self.pv_net_production_kwh)
        if set(self.epb_electricity_kwh)-USES:
            raise ValueError('Neznámá služba PENB v elektrické bilanci.')
        if set(self.other_carriers_kwh)-set(CZ_NREN):
            raise ValueError('Chybí platný český faktor zadaného energonositele.')
        if set(self.other_carriers_kwh)&{'electricity','onsite_solar'}:
            raise ValueError('Elektřina ze sítě a FVE mají vlastní hodinovou bilanci; nesmějí být zadány podruhé mezi ostatními nositeli.')
        rows=[self.non_epb_electricity_kwh,*self.epb_electricity_kwh.values()]
        for carrier,services in self.other_carriers_kwh.items():
            if not services or set(services)-USES:
                raise ValueError('Každý ostatní energonositel vyžaduje výslovné známé služby PENB.')
            rows.extend(services.values())
        rows.append(self.pv_net_production_kwh)
        if any(len(a)!=n or any(v<0 for v in a) for a in rows):
            raise ValueError('Energetické řady musí mít stejnou časovou osu a nezáporné konečné hodnoty.')
        for services in [self.epb_electricity_kwh,*self.other_carriers_kwh.values()]:
            if any(v!=0 for v in services.get('auxiliary',[])):
                raise ValueError('Pomocná elektřina patří obsluhovanému účelu; samostatná diagnostika auxiliary se nesmí přičíst podruhé.')
        return self


class AccountingEvidence(Model):
    """Source-valued perimeter facts, never an approval or a cached receipt."""
    method:Literal['CZ264-2024-hourly-PV-no-export-benefit']
    source_basis:Basis
    production_location:Literal['on_assessed_building','inside_assessed_system_boundary']
    producer_allocation:Literal['only_assessed_building']


def _finite(a):
    if not np.isfinite(a).all():
        raise ValueError('Bilance FVE přesáhla podporovaný konečný číselný rozsah.')
    return a


def _total(a):
    try:return math.fsum(a)
    except OverflowError as error:raise ValueError('Součet FVE překročil konečný číselný rozsah.') from error


def calculate(request:Request):
    # Internal callers may have mutated typed arrays after initial validation.
    c=Request.model_validate(request.model_dump(mode='python'))
    n=len(c.pv_net_production_kwh)
    loads={u:np.array(v,dtype=float) for u,v in c.epb_electricity_kwh.items()}
    epb=_finite(sum(loads.values()))
    other=np.array(c.non_epb_electricity_kwh,dtype=float)
    production=np.array(c.pv_net_production_kwh,dtype=float)
    onsite=np.minimum(epb,production)
    assessment_export=production-onsite
    onsite_other=np.minimum(other,assessment_export)
    export=assessment_export-onsite_other
    grid=epb-onsite
    grid_other=other-onsite_other
    share=np.divide(onsite,epb,out=np.zeros(n),where=epb>0)
    service_pv={u:a*share for u,a in loads.items()}
    service_grid={u:a-service_pv[u] for u,a in loads.items()}
    total_other=np.zeros(n);primary_other=np.zeros(n)
    with np.errstate(over='ignore',invalid='ignore'):
        for carrier,services in c.other_carriers_kwh.items():
            q=sum(np.array(v,dtype=float) for v in services.values())
            total_other+=q;primary_other+=q*CZ_NREN[carrier]
        delivered=_finite(epb+total_other)
        primary=_finite(grid*CZ_NREN['electricity']+primary_other)
    series=dict(pv_net_production_kwh=production,pv_epb_kwh=onsite,pv_non_epb_kwh=onsite_other,
        assessment_export_kwh=assessment_export,grid_export_kwh=export,grid_epb_kwh=grid,
        grid_non_epb_kwh=grid_other,epb_electricity_gross_kwh=epb,delivered_kwh=delivered,
        nonrenewable_primary_kwh=primary,export_benefit_kwh=np.zeros(n))
    totals={k:_total(v) for k,v in series.items()}
    maximum=float(np.max(abs(production+grid+grid_other-epb-other-export)))
    if maximum>1e-8:raise ArithmeticError('Neuzavřená hodinová fyzikální bilance FVE.')
    monthly=None
    if n==8760:
        from .penb_hourly import MONTH_HOURS
        monthly=[];start=0
        for month,length in enumerate(MONTH_HOURS,1):
            end=start+length;monthly.append(dict(month=month,**{k:_total(v[start:end]) for k,v in series.items()}));start=end
    return dict(method=METHOD,intervals=n,full8760hour_year=n==8760,
        series={k:v.tolist() for k,v in series.items()},period_totals=totals,
        annual=totals if n==8760 else None,monthly=monthly,
        service_grid_kwh={k:v.tolist() for k,v in service_grid.items()},
        service_pv_kwh={k:v.tolist() for k,v in service_pv.items()},
        factors={k:CZ_NREN[k] for k in ['electricity','onsite_solar',*c.other_carriers_kwh]},
        source_basis=c.source_basis.model_dump(mode='json'),
        maximum_balance_error_kwh=maximum,primary_export_benefit_applied=False,
        assessment_export_is_not_automatically_grid_export=True,
        non_EPB_grid_flows_are_modelled_not_metered=True,
        calculation_is_not_legal_policy_acceptance=True,whole_PENB_accepted=False,
        implementation_sha256=IMPLEMENTATION_SHA256,can_issue=False)


def contract():
    return dict(calculation=Request.model_json_schema(),evidence=AccountingEvidence.model_json_schema(),
        building_configuration_field='pv.accounting_evidence',
        result_path='verification_scope.photovoltaic_accounting_acceptance',
        actual_operands_path='cases.actual.systems.photovoltaic_accounting',
        api_path='/api/penb/accounting/photovoltaic',
        production_is_separate=True,source_property_facts_not_approval_flags=True,
        supported_allocation='Hourly EPB priority then modelled non-EPB, no electrical storage, no export benefit',
        selected_method=METHOD,explicitly_waives_optional_export_substitution=True,
        national_k_exp_default_claimed=False,reference_actual_PV_inheritance=False,
        fresh_source_and_result_checks_required=True,
        missing_national_policy_cannot_be_bypassed_by_conservative_result=True,
        standalone_short_series_are_not_annual_results=True,can_issue=False)


# This pins just the independently reviewed scalar PV transposition oracle,
# not the other chat's evolving window/C.5/thermal acceptance implementation.
PV_PLANE_ORACLE_SHA256='fa1c8b78a75c2ba35d281ebd460872b4c6809c79fa696e15af7f87f32ea1a445'
YEAR=8760


def _national_review():
    """A deliberately limited statutory claim, not a national k_exp default.

    The fixed review is an implementation interpretation of the current
    statutory text, not a ministry ruling. The live operator/result checks
    still have to establish every applicable input and hourly balance.
    """
    return dict(status='reviewed_bounded_selection',verified=True,method=METHOD,
        explicit_assessment_choice='only_epb_self_consumption; export_substitution_benefit_not_claimed_under_decree_5_2',
        source_review_sha256='9cb79f69a5bc45f7390f26efb2853d2d24bda272e8c766c6ea8a0443ce274d23',
        legislation_url='https://e-sbirka.gov.cz/sb/2020/264/2024-09-01',
        legislation_effective_from='2024-09-01',reviewed_on='2026-10-27',
        statutory_source_response_sha256='234a35cca365c18614ffe22039066a81cd2a1743825ceebd7545de595a88b08e',
        statutory_locators=['§4(1),(2),(9)','§5(1)-(4)','Annex3','Annex1 table1; §5(5)'],
        standard='ČSN EN ISO 52000-1:2018 + Opr.1:2023',
        standard_sha256='6728771b1c1debdd781ab1f9283f3a2e50a6114db68b394de154d1acd31d9f2e',
        standard_locators=['§7.3.3.7','§7.4','§11.6.2 equations20,31,33-35,37','A.17; informative B.17'],
        reason='§5(2) permits eligible local-production benefits; this explicit single-building selection claims contemporaneous EPB self-use and declines optional export substitution. §5(3)/(4) single-building and hourly accounting remain enforced. Used local solar stays in delivered EPB energy; non-EPB loads and exports receive no primary credit.',
        k_exp_zero_is_not_claimed_as_Czech_national_default=True,
        interpretation_is_not_a_ministry_ruling=True,complete_CSN730331_review_claimed=False,
        national_export_benefit_method_accepted=False,campus_method_accepted=False,
        storage_or_PVT_method_accepted=False,whole_PENB_accepted=False,can_issue=False)


class _AccountingRejected(ValueError):
    def __init__(self,code,detail,*,method=False):
        super().__init__(detail)
        self.code,self.detail,self.method=code,detail,method


def _a_need(condition,code,detail,*,method=False):
    if not condition:raise _AccountingRejected(code,detail,method=method)


def _a_raw(value):
    return value.model_dump(mode='json') if hasattr(value,'model_dump') else value


def _a_sha(value):
    import json
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _a_real(value):
    from numbers import Real
    return isinstance(value,Real) and not isinstance(value,(bool,np.bool_)) and math.isfinite(value)


def _a_close(value,expected,label):
    # Floating arithmetic consistency, not an adopted normative/vendor tolerance.
    _a_need(_a_real(value) and math.isclose(value,expected,rel_tol=2e-12,abs_tol=1e-8),
        'changed_accounting_result',label+': current result differs from independent hourly accounting.')


def _a_series(value,label,*,zero=False):
    _a_need(isinstance(value,(list,tuple)) and len(value)==YEAR and
        all(_a_real(v) and v>=0 for v in value),'invalid_accounting_series',
        label+': expected8760 finite nonnegative real interval values.')
    if zero:_a_need(all(v==0 for v in value),'inherited_PV_or_storage',label+': an unused PV/storage flow must be exactly zero.')
    return [float(v) for v in value]


def _a_match(values,expected,label):
    values=_a_series(values,label)
    _a_need(len(expected)==YEAR,'invalid_accounting_series',label+': expected current year.')
    for n,(value,wanted) in enumerate(zip(values,expected)):_a_close(value,wanted,f'{label}.hour{n+1}')
    return values


def _a_oracle():
    import ast,inspect,json,textwrap
    from . import penb_solar_acceptance as oracle
    witness=dict(functions={name:ast.dump(ast.parse(textwrap.dedent(inspect.getsource(getattr(oracle,name)))))
        for name in ['_geometry','_plane_irradiance']},PEREZ=oracle.PEREZ)
    # The reviewed witness uses JSON's ASCII escaping, including docstrings.
    signature=hashlib.sha256(json.dumps(witness,sort_keys=True,separators=(',',':'),
        allow_nan=False).encode()).hexdigest()
    _a_need(signature==PV_PLANE_ORACLE_SHA256,'unreviewed_PV_plane_oracle',
        'The independent scalar geometry/Perez oracle needs fresh source review.',method=True)
    return oracle,signature


def _a_poa(configuration,compiled):
    from . import penb_climate
    from .penb_solar_iso import SolarInput
    raw=_a_raw(configuration.solar_perez)
    _a_need(isinstance(raw,dict),'missing_PV_plane_source','PV accounting requires the explicit8760 MPO/Perez solar source.')
    for name in ['day_of_year','hour_ending']:
        _a_need(isinstance(raw.get(name),list) and len(raw[name])==YEAR and
            all(type(v) is int for v in raw[name]),'PV_plane_clock','The solar clock requires exact integers, not coerced booleans/floats.')
    explicit=SolarInput.model_validate(raw)
    _a_need(configuration.solar_transposition=='perez_mpo_midpoint_research' and
        explicit.epsilon_coefficient==1.014 and
        (explicit.latitude_deg,explicit.longitude_deg,explicit.utc_offset_hours)==(49.74,15.34,1.),
        'unsupported_PV_plane_method','Only the reviewed MPO midpoint ISO52010 K1.014/location/clock is accepted.',method=True)
    _a_need(explicit.day_of_year==[n//24+1 for n in range(YEAR)] and
        explicit.hour_ending==[n%24+1 for n in range(YEAR)],'PV_plane_clock','PV source must retain the ordered full8760-hour MPO clock.')
    from . import penb_pv_arrays, penb_pv15316
    pv=configuration.pv
    planes=penb_pv_arrays.solar_planes(pv)
    for definitions in (compiled.get('plane_definitions',{}),explicit.planes):
        actual_planes={key:_a_raw(value) for key,value in definitions.items() if key=='PV' or key.startswith('PV_')}
        _a_need(actual_planes==planes,'changed_PV_plane_geometry',
            'Installed PV planes must match the IDs, azimuths and tilts in both solar inputs and the compiled model.')
    _a_need(compiled.get('solar',{}).get('climate_sha256')==penb_climate.EXPECTED_SHA256,
        'PV_climate_source','PV plane must use the current immutable MPO climate.')
    dhi=_a_series(raw.get('diffuse_horizontal_w_m2'),'PV.DHI')
    dni=_a_series(raw.get('direct_normal_w_m2'),'PV.DNI')
    rho=raw.get('ground_reflectivity')
    if isinstance(rho,list):rho=_a_series(rho,'PV.albedo')
    else:
        _a_need(_a_real(rho),'PV_albedo','PV albedo must be a finite source-valued real.');rho=[float(rho)]*YEAR
    _a_need(all(0<=v<=1 for v in rho),'PV_albedo','PV albedo leaves0..1.')
    oracle,signature=_a_oracle();climate=penb_climate.hourly()
    irradiance={key:[] for key in planes}
    for n,row in enumerate(climate):
        geometry=oracle._geometry(n//24+1,n%24+1,49.74,15.34,1.)
        up=math.sin(math.radians(geometry[3]))
        _a_need(dhi[n]==row['diffuse_horizontal_w_m2'] and 0<=dni[n]<=3000,
            'PV_radiation_source','PV.DHI/DNI differ from the source MPO boundary.')
        _a_need(not (up<=0 and row['beam_horizontal_w_m2']>0) and
            (up>0 or dni[n]==0),'PV_horizontal_beam','Positive source beam cannot be discarded below the midpoint horizon.')
        _a_close(dni[n]*up,row['beam_horizontal_w_m2'],f'PV.BR.hour{n+1}')
        _a_close(dhi[n]+row['beam_horizontal_w_m2'],row['global_horizontal_w_m2'],f'PV.GR.hour{n+1}')
        for key,plane in planes.items():
            value=oracle._plane_irradiance(n//24+1,geometry,dhi[n],dni[n],rho[n],plane['azimuth_deg'],plane['tilt_deg'])
            _a_need(_a_real(value) and 0<=value<=3000,'unsupported_PV_plane_domain',
                'The PV plane leaves the reviewed nonnegative irradiance domain; values must not be clipped.',method=True)
            irradiance[key].append(value)
    array_review={}
    if pv.array_planes:
        members=compiled.get('services',{}).get('pv_array_planes') or []
        _a_need([m.get('id') for m in members]==[a.id for a in pv.array_planes],
            'changed_PV_array_inventory','Production requires one service record per installed plane in configuration order.')
        _a_close(sum(a.capacity_kwp for a in pv.array_planes),pv.normative_production.peak_power.resolved(),'PV.STC_total')
        expected=[0.]*YEAR
        for array,member in zip(pv.array_planes,members):
            _a_need(all(member.get(k)==v for k,v in array.model_dump().items()),
                'changed_PV_array_inputs','Compiled array geometry, shading and design basis must match the source.')
            retained=array.irradiance_retained_fraction if array.irradiance_retained_fraction is not None else 1.
            _a_need(pv.normative_production.shading!='documented_absent' or retained==1.,
                'changed_PV_shading_basis','A documented unshaded plane cannot incur a shading loss.')
            flux=[v*retained for v in irradiance['PV_'+array.id]]
            _a_match(member.get('irradiance_w_m2'),flux,'PV.'+array.id+'.irradiance')
            power_factor=pv.normative_production.performance.resolved()*array.capacity_kwp
            production=[v/1000*power_factor for v in flux]
            _a_match(member.get('normative_net_kwh'),production,'PV.'+array.id+'.production')
            _a_close(member.get('annual_net_kwh'),math.fsum(production),'PV.'+array.id+'.annual')
            _a_need(member.get('equation')==68 and member.get('implementation_sha256')==penb_pv15316.IMPLEMENTATION_SHA256,
                'changed_PV_array_production_method','Array results must identify the current method 6 equation 68 implementation.')
            expected=[total+v*array.capacity_kwp/pv.capacity_kwp for total,v in zip(expected,flux)]
            array_review[array.id]=dict(geometry=planes['PV_'+array.id],hours=YEAR,net_kwh=math.fsum(production))
    else:
        expected=irradiance['PV']
    _a_match(compiled.get('services',{}).get('pv_irradiation_w_m2'),expected,'services.PV_plane')
    return expected,dict(oracle_signature_sha256=signature,climate_sha256=penb_climate.EXPECTED_SHA256,
        solar_input_sha256=_a_sha(raw),PV_plane_geometry=planes if array_review else planes['PV'],
        **({'array_review':array_review} if array_review else {}),PV_plane_irradiance_sha256=_a_sha(expected),
        mean_irradiance_W_m2_to_interval_kWh_m2='divide1000 once for one hour',hours_checked=YEAR)


def _a_non_epb(configuration,compiled):
    from datetime import date,timedelta
    from .penb_declared_profiles import resolve, source_matches
    services=compiled['services'];zones=services['zones'];expected=[0.]*YEAR;bindings={}
    physical=compiled['actual'];physical=_a_raw(physical)
    physical_zones={z['id']:z for z in physical['zones']}
    _a_need(set(zones)==set(configuration.zones)==set(physical_zones),'PV_service_zones','Non-EPB profiles must have the current physical zone identities.')
    for zid,use in configuration.zones.items():
        profile=resolve(use);meta=zones[zid];area=meta.get('area_m2')
        _a_need(_a_real(area) and area>0,'PV_profile_area','Profile equipment requires a finite positive source area.')
        _a_close(area,physical_zones[zid]['floor_area_m2'],'PV.profile_area.'+zid)
        _a_need(meta.get('profile_id')==use.profile_id and source_matches(use,meta.get('source') or {},profile['source']),
            'stale_PV_profile_source','Current profile source/scaling was replaced by stale metadata.')
        rows=profile.get('hours')
        _a_need(isinstance(rows,list) and len(rows)==YEAR,'PV_profile_clock','Non-EPB profile requires8760 ordered equipment rows.')
        own=[];gains=[]
        for n,h in enumerate(rows):
            gain=h.get('equipment_w_m2')
            if gain is None:gain=0.
            power=h.get('equipment_electricity_w_m2')
            if power is None:power=gain
            day=date(2001,1,1)+timedelta(days=n//24)
            _a_need(_a_real(gain) and gain>=0 and _a_real(power) and power>=0 and all(type(h.get(k)) is int for k in ['month','day','hour_ending']) and
                (h['month'],h['day'],h['hour_ending'])==(day.month,day.day,n%24+1),
                'PV_profile_equipment','Profile equipment power/clock is invalid.')
            value=area*power/1000;expected[n]+=value;own.append(value);gains.append(area*gain)
        recorded=(meta.get('hourly_gain_sources_w') or {}).get('equipment')
        if recorded is not None:_a_match(recorded,gains,'PV.equipment_gain.'+zid)
        bindings[zid]=dict(area_m2=area,profile_id=use.profile_id,source=profile['source'],
            equipment_kwh_sha256=_a_sha(own),source_rows_sha256=_a_sha(rows))
    _a_match(services.get('other_electricity_kwh'),expected,'services.non_EPB')
    return expected,dict(profiles=bindings,non_EPB_series_sha256=_a_sha(expected),
        modelled_typical_or_declared_profile_not_metered=True)


def _a_physical(row,expected,role):
    import copy
    from .epb_building import Building
    from .penb_hourly import MONTH_HOURS
    physical=Building.model_validate(_a_raw(row['physical_input']))
    expected=Building.model_validate(_a_raw(expected))
    def without_gains(value):
        raw=copy.deepcopy(value.model_dump(mode='json'))
        for z in raw['zones']:
            for h in z['hours']:
                h.pop('internal_gains_w',None);h.pop('internal_convective_fraction',None)
        return raw
    _a_need(_a_sha(without_gains(physical))==_a_sha(without_gains(expected)),
        'stale_PV_physical_role',role+': physical case differs from freshly built role inputs.')
    months=[12]*744+[m for m,n in enumerate(MONTH_HOURS,1) for _ in range(n)]
    raw=_a_raw(row['physical_input'])
    for z in raw['zones']:
        _a_need(type(z.get('warmup_hours')) is int and z['warmup_hours']==744 and len(z['hours'])==9504,
            'PV_physical_clock',role+': expected744 warmup and8760 reporting hours.')
        for n,(h,m) in enumerate(zip(z['hours'],months)):
            _a_need(type(h.get('month')) is int and type(h.get('hour_ending')) is int and
                (h['month'],h['hour_ending'])==(m,n%24+1),'PV_physical_clock',role+': physical clock is not the current ordered year.')
    thermal=row['thermal']
    _a_need(thermal.get('input_sha256')==hashlib.sha256(physical.model_dump_json().encode()).hexdigest(),
        'stale_PV_thermal_binding',role+': result is not bound to this physical input.')
    _a_need(type(thermal.get('hours_calculated')) is int and thermal['hours_calculated']==YEAR,
        'PV_thermal_clock',role+': result requires8760 reporting hours.')
    return dict(physical_input_sha256=thermal['input_sha256'],
        physical_role_without_coupled_gains_sha256=_a_sha(without_gains(expected)),
        coupled_gain_method_accepted_by_this_component=False)


def _a_matrix_totals(systems,role,expected=None):
    """Reconcile the current book; this does not re-derive HVAC generation."""
    matrix=systems.get('carrier_end_uses_kwh');weighted=systems.get('primary_carrier_end_uses_kwh')
    _a_need(isinstance(matrix,dict) and matrix and isinstance(weighted,dict) and set(matrix)==set(weighted),
        'PV_carrier_matrix',role+': current delivered/primary matrices are required.')
    factors=systems.get('carrier_factors')
    _a_need(isinstance(factors,dict) and set(factors)==set(matrix),
        'PV_reporting_factors',role+': reported factor/carrier inventory differs from the energy book.')
    for carrier,uses in matrix.items():
        _a_need(carrier in CZ_NREN and isinstance(uses,dict) and set(uses)==USES and set(weighted[carrier])==USES,
            'PV_carrier_matrix',role+': matrix has unknown/omitted carrier or service.')
        _a_need(_a_real(factors[carrier]) and factors[carrier]==CZ_NREN[carrier],
            'PV_reporting_factors',role+': reported factor differs from the current Czech primary-energy factor.')
        for use,value in uses.items():
            _a_need(_a_real(value) and value>=0,'PV_carrier_matrix',role+': carrier entries must be finite nonnegative.')
            _a_close(weighted[carrier][use],value*CZ_NREN[carrier],role+'.primary.'+carrier+'.'+use)
            if expected is not None:_a_close(value,math.fsum(expected[carrier][use]),role+'.matrix.'+carrier+'.'+use)
        _a_close(systems['carriers'][carrier],math.fsum(uses.values()),role+'.carrier.'+carrier)
    for use in USES:_a_close(systems['end_uses'][use],math.fsum(m[use] for m in matrix.values()),role+'.service.'+use)
    delivered=math.fsum(v for m in matrix.values() for v in m.values())
    primary=math.fsum(v for m in weighted.values() for v in m.values())
    _a_close(systems['annual_delivered_kwh'],delivered,role+'.annual_delivered')
    _a_close(systems['annual_primary_before_export_kwh'],primary,role+'.annual_primary_before_export')
    _a_close(systems['export_credit_kwh'],0.,role+'.waived_export_benefit')
    _a_close(systems['annual_nonrenewable_primary_kwh'],primary,role+'.annual_primary')
    rows=systems.get('hourly');months=systems.get('monthly')
    _a_need(isinstance(rows,list) and len(rows)==YEAR and isinstance(months,list) and len(months)==12,
        'PV_result_clock',role+': current hourly and monthly system results are required.')
    from .penb_hourly import MONTH_HOURS
    summed={k:{u:0. for u in USES} for k in matrix};start=0
    for m,(month,length) in enumerate(zip(months,MONTH_HOURS),1):
        _a_need(type(month.get('month')) is int and month['month']==m and
            set(month['carrier_end_uses_kwh'])==set(matrix),'PV_month_clock',role+': month/matrix identities differ.')
        end=start+length;block=rows[start:end]
        for n,h in enumerate(block,start+1):
            _a_need(type(h.get('hour_of_year')) is int and h['hour_of_year']==n,'PV_result_clock',role+': hourly results are missing or reordered.')
            for use in USES:_a_need(_a_real(h.get(use+'_kwh')) and h[use+'_kwh']>=0,'PV_hourly_service',role+': invalid hourly service demand.')
            _a_close(h['delivered_kwh'],math.fsum(h[u+'_kwh'] for u in USES),role+'.hourly_service_sum')
        for carrier,uses in matrix.items():
            _a_need(set(month['carrier_end_uses_kwh'][carrier])==USES,'PV_month_matrix',role+': monthly services differ.')
            for use in USES:
                value=month['carrier_end_uses_kwh'][carrier][use]
                _a_need(_a_real(value) and value>=0,'PV_month_matrix',role+': invalid monthly energy.')
                summed[carrier][use]+=value
                if expected is not None:_a_close(value,math.fsum(expected[carrier][use][start:end]),role+f'.month{m}.'+carrier+'.'+use)
            _a_close(month['carriers'][carrier],math.fsum(month['carrier_end_uses_kwh'][carrier].values()),role+'.monthly_carriers')
        for use in USES:
            _a_close(month['end_uses'][use],math.fsum(h[use+'_kwh'] for h in block),role+'.monthly_service')
            _a_close(month['end_uses'][use],math.fsum(v[use] for v in month['carrier_end_uses_kwh'].values()),role+'.monthly_service_matrix')
        _a_close(month['delivered_kwh'],math.fsum(h['delivered_kwh'] for h in block),role+'.monthly_delivered')
        _a_close(month['nonrenewable_primary_kwh'],math.fsum(h['nonrenewable_primary_kwh'] for h in block),role+'.monthly_primary')
        _a_close(month['nonrenewable_primary_kwh'],math.fsum(CZ_NREN[k]*v for k,row in month['carrier_end_uses_kwh'].items() for v in row.values()),role+'.monthly_primary_matrix')
        start=end
    for carrier,row in summed.items():
        for use,value in row.items():_a_close(value,matrix[carrier][use],role+'.month_annual_matrix')
    _a_close(math.fsum(h['delivered_kwh'] for h in rows),delivered,role+'.hour_annual_delivered')
    _a_close(math.fsum(h['nonrenewable_primary_kwh'] for h in rows),primary,role+'.hour_annual_primary')
    return dict(carrier_service_matrix_sha256=_a_sha(matrix),monthly_result_sha256=_a_sha(months),
        hourly_result_sha256=_a_sha(rows),annual_delivered_kwh=delivered,annual_nonrenewable_primary_kwh=primary,
        hours_checked=YEAR,months_checked=12)


def _a_zero_storage(systems,role,*,all_pv=False):
    names=['battery_charge_kwh','battery_discharge_kwh','battery_loss_kwh','battery_soc_kwh',
        'immersion_kwh','preheat_delivered_kwh','preheat_loss_kwh','preheat_soc_kwh']
    if all_pv:names+=['pv_kwh','onsite_regulated_kwh','export_kwh']
    rows=systems.get('hourly')
    _a_need(isinstance(rows,list) and len(rows)==YEAR,'PV_result_clock',role+': required8760 dispatch rows.')
    for key in names:_a_series([h.get(key) for h in rows],role+'.'+key,zero=True)
    storage=systems['storage']
    for key in ['initial_battery_kwh','final_battery_kwh','initial_preheat_kwh','final_preheat_kwh']:
        _a_need(_a_real(storage.get(key)) and storage[key]==0,'hidden_storage_state',role+': unmodelled initial/final storage energy.')
    for key in names:
        if key.endswith('_soc_kwh'):continue
        _a_need(storage['totals'].get(key)==0,'PV_dispatch_total',role+': unused production/storage total is not zero.')


def _a_actual(configuration,compiled,row,pv_values,non_epb):
    import json
    systems=row['systems'];record=systems.get('photovoltaic_accounting')
    _a_need(isinstance(record,dict),'missing_PV_accounting_operand','Actual results must retain their explicit pre-PV source/service operands.')
    request=Request.model_validate(record['input'])
    evidence=configuration.pv.accounting_evidence
    _a_need(record.get('source_evidence')==evidence.model_dump(mode='json') and
        request.source_basis.model_dump(mode='json')==evidence.source_basis.model_dump(mode='json'),
        'stale_PV_perimeter_evidence','Actual accounting result differs from current source-valued perimeter facts.')
    _a_need(set(request.epb_electricity_kwh)==USES,'missing_PV_service_operands','The actual integration must retain all seven pre-PV service rows, including explicit zeros.')
    _a_match(request.non_epb_electricity_kwh,non_epb,'actual.non_EPB')
    _a_match(request.pv_net_production_kwh,pv_values,'actual.production')
    _a_need(_a_sha(record.get('calculation'))==_a_sha(calculate(request)),
        'stale_PV_component_calculation','Stored component result differs from a fresh execution using the current source operands.')
    _a_need(record.get('upstream_service_methods_accepted_by_this_record') is False,
        'overbroad_PV_service_approval','The PV transform must not accept its upstream HVAC service methods.')
    _a_zero_storage(systems,'actual')
    expected={k:{u:list(v) for u,v in uses.items()} for k,uses in request.other_carriers_kwh.items()}
    expected['electricity']={u:[] for u in USES};expected['onsite_solar']={u:[] for u in USES}
    totals={key:[] for key in ['pv','epb','self','other_self','boundary_export','grid_export','grid_epb','grid_other','delivered','primary']}
    for n,h in enumerate(systems['hourly']):
        q=math.fsum(request.epb_electricity_kwh[u][n] for u in USES)
        production=pv_values[n];self_use=min(q,production);remaining=production-self_use
        other_self=min(non_epb[n],remaining);export=remaining-other_self;grid=q-self_use
        share=self_use/q if q else 0.
        for use in USES:
            own=request.epb_electricity_kwh[use][n]*share
            expected['onsite_solar'][use].append(own)
            expected['electricity'][use].append(request.epb_electricity_kwh[use][n]-own)
        delivered=math.fsum(v[use][n] for v in expected.values() for use in USES)
        primary=math.fsum(CZ_NREN[k]*v[use][n] for k,v in expected.items() for use in USES)
        values=dict(pv=production,epb=q,self=self_use,other_self=other_self,boundary_export=remaining,
            grid_export=export,grid_epb=grid,grid_other=non_epb[n]-other_self,delivered=delivered,primary=primary)
        for key,value in values.items():totals[key].append(value)
        for key,wanted in dict(pv_kwh=production,onsite_regulated_kwh=self_use,
                grid_regulated_kwh=grid,other_load_kwh=non_epb[n],grid_all_kwh=grid+non_epb[n]-other_self,
                export_kwh=export,delivered_kwh=delivered,nonrenewable_primary_kwh=primary).items():
            _a_close(h[key],wanted,'actual.'+key+f'.hour{n+1}')
        for use in USES:_a_close(h[use+'_kwh'],math.fsum(v[use][n] for v in expected.values()),'actual.'+use+f'.hour{n+1}')
    _a_need(set(expected)==set(systems['carrier_end_uses_kwh']),'PV_carrier_matrix','Actual pre/post PV carrier sets differ.')
    matrix=_a_matrix_totals(systems,'actual',expected)
    stored=systems['storage'];pvprod=stored.get('photovoltaic_production_audit')
    _a_need(isinstance(pvprod,dict) and pvprod.get('configuration')==configuration.pv.normative_production.model_dump(mode='json'),
        'stale_PV_generation_evidence','Production result does not bind current STC/mounting/shading facts.')
    _a_need(pvprod.get('legacy_performance_ratio_used') is False and pvprod.get('legacy_inverter_clipping_used') is False,
        'legacy_PV_production_selected','Selected method6 must not secretly apply the legacy PR or inverter clipping.',method=True)
    from . import penb_pv15316
    _a_need(pvprod.get('method')=='hourly' and pvprod.get('equation')==68 and
        type(pvprod.get('intervals')) is int and pvprod['intervals']==YEAR and
        pvprod.get('electrical_storage_model_used') is False and
        pvprod.get('source_review')==penb_pv15316.source_review() and
        pvprod.get('implementation_sha256')==penb_pv15316.IMPLEMENTATION_SHA256,
        'stale_PV_production_method','Generation result does not identify the reviewed current8760-hour equation68 method.',method=True)
    _a_close(pvprod.get('resolved_peak_power_kw'),configuration.pv.normative_production.peak_power.resolved(),'actual.STC_power')
    _a_close(pvprod.get('resolved_performance_factor'),configuration.pv.normative_production.performance.resolved(),'actual.performance')
    if configuration.pv.array_planes:
        keys=('id','capacity_kwp','azimuth_deg','tilt_deg','annual_net_kwh','equation','basis','implementation_sha256')
        rows=[{k:member[k] for k in keys} for member in compiled['services']['pv_array_planes']]
        _a_need(pvprod.get('array_production')==rows,'changed_PV_array_report',
            'Reported PV production must be traceable to every independently checked plane.')
    _a_close(pvprod.get('azimuth_deg'),configuration.pv.azimuth_deg,'actual.PV_azimuth')
    _a_close(pvprod.get('tilt_deg'),configuration.pv.tilt_deg,'actual.PV_tilt')
    _a_close(pvprod.get('period_total_kwh'),math.fsum(pv_values),'actual.production_total')
    _a_close(pvprod.get('plane_irradiation_total_kwh_m2'),math.fsum(compiled['services']['pv_irradiation_w_m2'])/1000,'actual.POA_total')
    _a_need(pvprod.get('solar_input_sha256')==hashlib.sha256(json.dumps(compiled['services']['pv_irradiation_w_m2'],separators=(',',':'),allow_nan=False).encode()).hexdigest(),
        'stale_PV_generation_clock','Production audit has a different source PV plane array.')
    for key,series in [('pv_kwh',totals['pv']),('onsite_regulated_kwh',totals['self']),('other_load_kwh',non_epb),
            ('grid_all_kwh',[a+b for a,b in zip(totals['grid_epb'],totals['grid_other'])]),('grid_regulated_kwh',totals['grid_epb']),('export_kwh',totals['grid_export'])]:
        _a_close(stored['totals'][key],math.fsum(series),'actual.dispatch_total.'+key)
    return dict(**matrix,role_scope='Selected PV transformation of explicit upstream service/carrier operands',
        upstream_service_methods_accepted=False,full_hourly_carrier_matrix_verified_by_this_component=True,
        pre_PV_input_sha256=_a_sha(request.model_dump(mode='json')),source_evidence_sha256=_a_sha(record['source_evidence']),
        gross_EPB_electricity_kwh=math.fsum(totals['epb']),PV_net_production_kwh=math.fsum(totals['pv']),
        PV_to_EPB_kwh=math.fsum(totals['self']),EPB_grid_import_kwh=math.fsum(totals['grid_epb']),
        modelled_non_EPB_load_kwh=math.fsum(non_epb),PV_to_non_EPB_kwh=math.fsum(totals['other_self']),
        assessment_boundary_export_kwh=math.fsum(totals['boundary_export']),
        modelled_physical_grid_export_kwh=math.fsum(totals['grid_export']),
        export_benefit_kwh=0.,non_EPB_grid_flows_are_modelled_not_metered=True)


def _a_reference(row,non_epb,role):
    systems=row['systems'];_a_zero_storage(systems,role,all_pv=True)
    _a_need('photovoltaic_accounting' not in systems and
        'photovoltaic_production_audit' not in systems['storage'],
        'inherited_actual_PV_evidence',role+': actual PV production/accounting evidence must not be inherited.')
    matrix=systems['carrier_end_uses_kwh']
    _a_need(all(v==0 for v in matrix['onsite_solar'].values()),'reference_onsite_solar',role+': actual onsite PV carrier was inherited.')
    for n,h in enumerate(systems['hourly']):
        _a_close(h['other_load_kwh'],non_epb[n],role+'.non_EPB')
        _a_need(_a_real(h.get('grid_regulated_kwh')) and h['grid_regulated_kwh']>=0,
            'reference_grid_load',role+': grid electricity must remain a nonnegative independent reference load.')
        _a_close(h['grid_all_kwh'],h['grid_regulated_kwh']+non_epb[n],role+'.grid_import')
    observation=_a_matrix_totals(systems,role)
    return dict(**observation,role_scope='absence_of_inherited_PV; upstream reference services checked separately',
        full_reference_hourly_carrier_matrix_verified_by_this_component=False,
        actual_PV_evidence_inherited=False,PV_generation_kwh=0.,PV_self_consumption_kwh=0.,export_kwh=0.)


def evaluate(configuration,compiled,system_cases=None):
    """Fresh scoped PV inputs/results; no cache, solver or approval bit."""
    result=dict(method=METHOD,status='input_context_missing',scope='single_building_hourly_method6_PV_EPB_self_consumption_no_storage_no_export_benefit',
        phase='results' if system_cases is not None else 'inputs_and_operator_only',reasons=[],
        operator_verified=False,results_checked=False,PV_plane_verified=False,production_verified=False,
        non_EPB_profile_verified=False,observations_by_role={},required_reference_purposes=[],
        accepted_scope_sha256=None,operator_scope_sha256=None,whole_PENB_accepted=False,can_issue=False,
        limitations=['Pre-PV HVAC service demands are explicit upstream operands; their source methods need separate acceptance.',
            'Reference checks cover absence of inherited PV and closure of the existing book, not new verification of its full hourly carrier matrix.',
            'Non-EPB loads and physical grid exports are modelled profile estimates, not measured values.',
            'This branch excludes electrical storage, surplus immersion, PVT, campus sharing and export substitution benefit.'])
    try:
        from .penb_assessment_models import Photovoltaic
        from .penb_assessment_calc import reference_plan
        from .penb_reference_calculation import build_references
        from .penb_pv15316 import PVProduction,source_review
        _a_need(compiled.get('configuration_sha256')==_a_sha(configuration.model_dump(mode='json')),
            'stale_PV_configuration','Compiled inputs do not bind the current typed configuration.')
        result['configuration_sha256']=compiled['configuration_sha256']
        pv=Photovoltaic.model_validate(configuration.pv.model_dump(mode='json'))
        if pv.capacity_kwp==0:
            _a_need(pv.normative_production is None and pv.accounting_evidence is None,
                'contradictory_PV_absence','Installed PV absence conflicts with supplied generation/accounting facts.')
            result.update(status='not_applicable',scope='typed_absence_of_installed_PV',
                storage_is_separate_used_branch=bool(pv.battery_kwh or pv.immersion_kw))
            return result
        _a_need(pv.normative_production is not None and pv.accounting_evidence is not None,
            'missing_selected_PV_method','Provide source-valued method6 generation and single-building accounting perimeter; legacy PR is not this method.',method=True)
        _a_need(not any([pv.battery_kwh,pv.immersion_kw,pv.export_credit]),
            'unsupported_PV_storage_or_export','Selected accounting does not accept storage, immersion or export-benefit substitution.',method=True)
        spec=pv.normative_production
        plane,plane_review=_a_poa(configuration,compiled)
        # Validate the complete method6 input and resolve only typed source
        # operands, then independently apply equation68 in scalar arithmetic.
        production=PVProduction(method='hourly',source_basis=spec.source_basis,peak_power=spec.peak_power,
            performance=spec.performance,azimuth_deg=pv.azimuth_deg,tilt_deg=pv.tilt_deg,
            shading=spec.shading,irradiation_kwh_m2=[v/1000 for v in plane])
        power=production.peak_power.resolved();factor=production.performance.resolved()
        expected_production=[v/1000*power*factor for v in plane]
        _a_need(all(_a_real(v) and v>=0 for v in expected_production),'PV_production_domain','Method6 production leaves the finite nonnegative domain.')
        non_epb,profile_review=_a_non_epb(configuration,compiled)
        plan=reference_plan(compiled,configuration)
        references=build_references(compiled,configuration,requirement_regime=plan['requirement_regime'] or 'nzeb_2022',
            requirement_applicable=plan['requirement_applicable'],selection_policy=configuration.reference_selection_policy,
            boundary_contexts=configuration.reference_boundary_contexts)
        purposes=[p for p in ['classification','requirement'] if references.get(p) is not None]
        roles={'actual':compiled['actual'],**{('reference' if p=='classification' else 'reference_requirement'):references[p]['case'] for p in purposes}}
        result.update(operator_verified=True,PV_plane_verified=True,production_verified=True,
            non_EPB_profile_verified=True,required_reference_purposes=purposes,
            plane_source_review=plane_review,non_EPB_profile_review=profile_review,
            production_source_review=source_review(),perimeter_evidence=pv.accounting_evidence.model_dump(mode='json'),
            source_dependency_sha256=dict(PV_plane_oracle=plane_review['oracle_signature_sha256'],
                PV_production_module=hashlib.sha256(Path(__file__).with_name('penb_pv15316.py').read_bytes()).hexdigest(),
                accounting_module=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
        if system_cases is not None:
            _a_need(isinstance(system_cases,dict),'missing_PV_result_context','Current actual and used reference result roles are required.')
            for role,physical in roles.items():
                row=system_cases.get(role)
                _a_need(isinstance(row,dict),'missing_PV_result_role','Missing current result role '+role)
                bound=_a_physical(row,physical,role)
                observed=_a_actual(configuration,compiled,row,expected_production,non_epb) if role=='actual' else _a_reference(row,non_epb,role)
                result['observations_by_role'][role]=dict(**bound,**observed)
            result['results_checked']=True
        result['operator_scope_sha256']=_a_sha(dict(method=METHOD,configuration_sha256=result['configuration_sha256'],
            phase=result['phase'],plane=plane_review,non_EPB=profile_review,
            source_dependencies=result['source_dependency_sha256'],observations=result['observations_by_role']))
        national=_national_review();result['national_policy_review']=national
        _a_need(national.get('verified') is True and national.get('method')==METHOD,
            'unverified_national_PV_policy',national.get('reason') or 'Selected Czech accounting policy requires primary source review.',method=True)
        result['accepted_scope_sha256']=_a_sha(dict(operator=result['operator_scope_sha256'],national=national))
        result['status']='verified_component_for_declared_scope'
    except _AccountingRejected as exc:
        result['status']='method_evidence_missing' if exc.method else 'input_context_missing'
        result['reasons'].append(dict(code=exc.code,detail=exc.detail))
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,OSError) as exc:
        result['status']='input_context_missing'
        result['reasons'].append(dict(code='invalid_or_missing_PV_context',detail=f'{type(exc).__name__}: {str(exc)[:600]}'))
    return result
