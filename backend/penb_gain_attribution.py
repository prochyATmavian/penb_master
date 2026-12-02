"""Counterfactual interior gains and bounded H-only sectionE reporting data.

The total is a difference of two full annual thermal calculations. Daily
allocation between internal/system heat and transmitted window solar is only
an attribution convention. No hourly/monthly clipping or invented gain
utilisation coefficient is permitted. A complete named reporting payload is
available only for the supported H-only scope with reconciled source data;
opaque solar/sky remain in its loss boundary. This is not normative acceptance
of statutory sectionE or a supported cooling attribution method.
"""
import hashlib
import math
from copy import deepcopy
from pathlib import Path
import numpy as np
from . import epb_building

SOURCE='https://deksoft.eu/technicke-forum/technicka-knihovna/story-204'
IMPLEMENTATION_SHA256=hashlib.sha256(Path(__file__).read_bytes()+epb_building.IMPLEMENTATION_SHA256.encode()).hexdigest()
SOURCE_KEYS=('people','equipment','lighting','applied_system_recoveries')
SECTION_E_METHOD='interior-counterfactual-heating-active-hours-with-storage-1'
ACCOUNTING_EPSILON=1e-8


def _roundoff(scale,terms=8760):
    """Float bookkeeping bound; never a physical or normative tolerance."""
    return ACCOUNTING_EPSILON+8*terms*math.ulp(1.)*max(1.,abs(scale))


def _series(values,label):
    if not isinstance(values,(list,tuple,np.ndarray)) or len(values)!=8760:
        raise ValueError('Zdroj zisků musí obsahovat úplných8760hodin: '+label)
    if any(isinstance(v,(bool,np.bool_)) or not isinstance(v,(int,float,np.number)) or not math.isfinite(float(v)) for v in values):
        raise ValueError('Nekonečný nebo nečíselný zdroj zisků: '+label)
    return [float(v) for v in values]


def build_source_ledger(base_case,physical_case,services,applied_recoveries_kwh):
    """Bind separately sourced heat to the actual applied9504-hour input.

    Recoveries are the profile USED by the converged thermal solve, not its
    next iteration or a residual arbitrarily assigned to a gain source.
    Older replay services without source vectors remain a bounded diagnostic.
    """
    digest=hashlib.sha256(physical_case.model_dump_json().encode()).hexdigest()
    zones={z.id:z for z in physical_case.zones};base={z.id:z for z in base_case.zones}
    if set(zones)!=set(base):raise ValueError('Zdroje zisků neodpovídají skutečným zónám.')
    missing=[z for z in zones if 'hourly_gain_sources_w' not in services.get('zones',{}).get(z,{})]
    if missing:return dict(complete=False,actual_input_sha256=digest,zones={},missing_zone_sources=missing)
    output={}
    for zid,zone in zones.items():
        meta=services['zones'][zid];provided=meta['hourly_gain_sources_w']
        if set(provided)!=set(SOURCE_KEYS):raise ValueError('Chybí přesné samostatné zdroje vnitřních zisků: '+zid)
        sources={k:_series(provided[k],zid+'.'+k) for k in SOURCE_KEYS[:3]}
        recoveries=_series(applied_recoveries_kwh.get(zid),zid+'.applied_system_recoveries')
        sources['applied_system_recoveries']=[v*1000 for v in recoveries]
        saved_base=_series(meta.get('base_internal_gains_w'),zid+'.base_internal_gains_w')
        maximum=0.;maximum_bound=ACCOUNTING_EPSILON
        for n,(before,current) in enumerate(zip(base[zid].hours,zone.hours)):
            i=(n-744)%8760
            base_sum=math.fsum(sources[k][i] for k in SOURCE_KEYS[:3])
            error=max(abs(base_sum-before.internal_gains_w),abs(base_sum-saved_base[i]),
                abs(math.fsum(sources[k][i] for k in SOURCE_KEYS)-current.internal_gains_w))
            bound=_roundoff(max(abs(current.internal_gains_w),math.fsum(abs(sources[k][i]) for k in SOURCE_KEYS)),4)
            maximum=max(maximum,error)
            maximum_bound=max(maximum_bound,bound)
            if error>bound:raise ValueError('Samostatné zdroje nesouhlasí se skutečným hodinovým vstupem: '+zid)
        output[zid]=dict(sources_w=sources,hours=8760,warmup_and_year_hours_reconciled=9504,
            maximum_hourly_reconciliation_error_w=maximum,maximum_hourly_roundoff_bound_w=maximum_bound,
            applied_recoveries_not_next_iteration=True)
    return dict(complete=True,actual_input_sha256=digest,zones=output,
        source_period='8760annualhours; warmup uses index(n-744)%8760',
        accounting_epsilon_w=ACCOUNTING_EPSILON,accounting_epsilon_is_normative_tolerance=False)


def _section_E(case,actual,without,source_ledger,services):
    """Bounded reporting data; no method or whole-PENB acceptance inferred."""
    blocked=[]
    if any(z.cooling_capacity_w>0 for z in case.zones):blocked.append('cooling_reporting_not_supported')
    if case.directed_airflow is not None:blocked.append('directed_airflow_reporting_not_supported')
    if any(z.pressure_infiltration is not None for z in case.zones):blocked.append('pressure_infiltration_reporting_not_supported')
    if case.air_links or case.thermal_links or any(p.zone_a!=p.zone_b for p in case.partitions):
        blocked.append('interzone_interface_reporting_not_supported')
    scope_supported=not blocked
    digest=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    if not source_ledger or not source_ledger.get('complete'):
        blocked.append('separate_hourly_gain_sources_missing')
        return dict(method=SECTION_E_METHOD,data_available=False,scope_supported=scope_supported,
            blocking_reasons=blocked,calculation_methods_accepted=False,can_issue=False)
    if source_ledger.get('actual_input_sha256')!=digest or set(source_ledger.get('zones',{}))!={z.id for z in case.zones}:
        raise ValueError('Záznam zdrojů nepatří skutečnému fyzickému zadání.')
    losses=dict(envelope=0.,ventilation=0.,infiltration=0.,total=0.)
    useful=dict(solar=0.,people=0.,lighting_technology=0.,total=0.)
    zone_audits={};daily_rows={};unallocated_absolute=0.;max_reconciliation=0.;maximum_hourly_bound=ACCOUNTING_EPSILON
    for z in case.zones:
        row=source_ledger['zones'][z.id]
        sources={key:_series(row['sources_w'][key],z.id+'.'+key) for key in SOURCE_KEYS}
        for n,h in enumerate(z.hours):
            error=abs(math.fsum(sources[k][(n-744)%8760] for k in SOURCE_KEYS)-h.internal_gains_w)
            bound=_roundoff(max(abs(h.internal_gains_w),math.fsum(abs(sources[k][(n-744)%8760]) for k in SOURCE_KEYS)),4)
            max_reconciliation=max(max_reconciliation,error)
            maximum_hourly_bound=max(maximum_hourly_bound,bound)
            if error>bound:raise ValueError('Záznam zdrojů zisků nesouhlasí s hodinovým vstupem.')
        months=without.get('monthly_zone_balance',{}).get('zones',{}).get(z.id,[])
        if [m.get('month') for m in months]!=list(range(1,13)):
            raise ValueError('Chybí úplná režimová bilance přepočtu bez zisků.')
        sums={key:math.fsum(m['modes']['heating'][key] for m in months) for key in
            ['transmission_loss_kwh','thermal_bridges_loss_kwh','ventilation_loss_kwh','air_furniture_storage_kwh','heating_kwh','internal_gains_kwh','solar_gains_kwh']}
        if abs(sums['internal_gains_kwh'])+abs(sums['solar_gains_kwh'])>ACCOUNTING_EPSILON:
            raise ValueError('Přepočet bez interiérových zisků stále obsahuje zisky.')
        mask=[h['zones'][z.id]['power_w']>1e-7 for h in without['hourly']]
        if sum(mask)!=sum(m['modes']['heating']['hours'] for m in months):raise ArithmeticError('Neshodný výběr hodin přepočtu bez zisků.')
        meta=(services or {}).get('zones',{}).get(z.id,{})
        infiltration=meta.get('infiltration_flow_m3_h')
        if isinstance(infiltration,bool) or not isinstance(infiltration,(int,float)) or not math.isfinite(infiltration) or infiltration<0:
            blocked.append('documented_infiltration_flow_missing:'+z.id);infiltration=0.
        if any(infiltration>h.airflow_m3_h+_roundoff(max(infiltration,h.airflow_m3_h),1) for h in z.hours):
            blocked.append('infiltration_exceeds_physical_unrecovered_airflow:'+z.id)
        infiltration_loss=math.fsum(infiltration*z.air_capacity_wh_m3k*(h['zones'][z.id]['air_temperature_c']-p.temperature_c)/1000
            for active,h,p in zip(mask,without['hourly'],z.hours[744:]) if active)
        envelope=sums['transmission_loss_kwh']+sums['thermal_bridges_loss_kwh']+sums['air_furniture_storage_kwh']
        ventilation=sums['ventilation_loss_kwh']-infiltration_loss
        for key,value in [('envelope',envelope),('ventilation',ventilation),('infiltration',infiltration_loss)]:losses[key]+=value
        residual=envelope+sums['ventilation_loss_kwh']-sums['heating_kwh']
        zone_scale=max(abs(value) for value in sums.values())
        zone_roundoff=_roundoff(zone_scale)
        if abs(residual)>zone_roundoff:blocked.append('unresolved_counterfactual_storage_balance:'+z.id)
        zone_audits[z.id]=dict(counterfactual_heating_hours=sum(mask),
            transmission_kwh=sums['transmission_loss_kwh'],thermal_bridges_kwh=sums['thermal_bridges_loss_kwh'],
            air_furniture_storage_kwh=sums['air_furniture_storage_kwh'],ventilation_net_kwh=sums['ventilation_loss_kwh'],
            infiltration_kwh=infiltration_loss,counterfactual_heating_need_kwh=sums['heating_kwh'],
            energy_scale_kwh=zone_scale,bookkeeping_roundoff_kwh=zone_roundoff,
            physical_balance_residual_kwh=residual)
        solar=[sum(s.area_m2*s.window_solar_transmittance*h.irradiation_w_m2[s.solar_plane]
            for s in z.surfaces if s.boundary=='outdoors')/1000 for h in z.hours[744:]]
        daily=[]
        for day in range(365):
            start=day*24;end=start+24
            gross={key:math.fsum(sources[key][start:end])/1000 for key in SOURCE_KEYS}
            gross['solar']=math.fsum(solar[start:end]);total=math.fsum(gross.values())
            effect=math.fsum(max(0.,w['zones'][z.id]['power_w'])/1000-max(0.,a['zones'][z.id]['power_w'])/1000
                for w,a in zip(without['hourly'][start:end],actual['hourly'][start:end]))
            valid=total>0 and all(v>=0 for v in gross.values())
            allocation={key:effect*value/total if valid else 0. for key,value in gross.items()}
            unallocated=effect-math.fsum(allocation.values());unallocated_absolute+=abs(unallocated)
            useful['people']+=allocation['people'];useful['solar']+=allocation['solar']
            useful['lighting_technology']+=math.fsum(allocation[key] for key in ['equipment','lighting','applied_system_recoveries'])
            daily.append(dict(day=day+1,gross_kwh=gross,attributed_kwh=allocation,
                effective_interior_gains_kwh=effect,unallocated_kwh=unallocated,
                exceeds_same_day_gross_gains=effect>total+ACCOUNTING_EPSILON,
                negative_daily_effect=effect< -ACCOUNTING_EPSILON))
        daily_rows[z.id]=daily
    losses['total']=math.fsum(losses[k] for k in ['envelope','ventilation','infiltration'])
    useful['total']=math.fsum(useful[k] for k in ['solar','people','lighting_technology'])
    measured=without['annual_heating_need_kwh']-actual['annual_heating_need_kwh']
    energy_scale=max(abs(v) for v in [*losses.values(),*useful.values(),actual['annual_heating_need_kwh'],without['annual_heating_need_kwh']])
    annual_roundoff=_roundoff(energy_scale)
    if any(v< -annual_roundoff for v in [*losses.values(),*useful.values(),actual['annual_heating_need_kwh']]):
        blocked.append('negative_reported_annual_bucket')
    if unallocated_absolute>annual_roundoff:blocked.append('unattributed_daily_storage_or_signed_gain')
    if abs(useful['total']-measured)>annual_roundoff:blocked.append('unresolved_useful_gain_allocation')
    if abs(losses['total']-actual['annual_heating_need_kwh']-useful['total'])>annual_roundoff:
        blocked.append('unresolved_reported_energy_balance')
    return dict(method=SECTION_E_METHOD,data_available=not blocked,scope_supported=scope_supported,
        blocking_reasons=blocked,source_url=SOURCE,
        heating=dict(losses_kwh=losses,useful_gains_kwh=useful,heating_need_kwh=actual['annual_heating_need_kwh']),
        cooling=dict(applicable=any(z.cooling_capacity_w>0 for z in case.zones),data_available=scope_supported),
        audit=dict(zones=zone_audits,source_reconciliation=dict(actual_input_sha256=digest,
            maximum_hourly_reconciliation_error_w=max_reconciliation,warmup_and_year_hours=9504),
            source_ledger=deepcopy(source_ledger),daily_source_allocation=daily_rows,
            unallocated_daily_absolute_kwh=unallocated_absolute,
            storage_allocation='Air/furniture storage is included in the reported envelope row, separately retained in this audit.',
            heating_hour_selection='Own counterfactual power_w>1e-7; no original-actual heating mask.',
            accounting_epsilon_kwh=ACCOUNTING_EPSILON,energy_scale_kwh=energy_scale,
            bookkeeping_roundoff_kwh=annual_roundoff,maximum_hourly_roundoff_bound_w=maximum_hourly_bound,
            signed_roundoff_buckets_kwh={group+'.'+key:value for group,rows in [('losses',losses),('useful_gains',useful)] for key,value in rows.items() if -annual_roundoff<=value<0},
            roundoff_formula='1e-8 + 8*n*ulp(1)*max(1,energy_scale); n=8760annual,4hourly source sum',
            accounting_epsilon_is_normative_tolerance=False),
        daily_allocation_is_approximate=True,values_clipped=False,reported_envelope_includes_storage=True,
        source_convention_is_unique_vendor_algorithm_proof=False,
        calculation_methods_accepted=False,full_czech_section_E_validated=False,can_issue=False)


def complete_reporting_data(value, *, expected_actual_input_sha256=None):
    """Check a complete bounded payload, never a whole-PENB method receipt."""
    if isinstance(value,dict) and value.get('method')=='interior-counterfactual-uncoupled-H-signed-daily-reporting-1':
        from . import penb_section_e_signed
        return penb_section_e_signed.complete_reporting_data(value,expected_actual_input_sha256=expected_actual_input_sha256)
    try:
        if not isinstance(value,dict) or value.get('method')!=SECTION_E_METHOD:return False
        if value.get('data_available') is not True or value.get('scope_supported') is not True or value.get('blocking_reasons'):return False
        if value.get('calculation_methods_accepted') is not False or value.get('can_issue') is not False:return False
        if value['cooling']['applicable'] is not False:return False
        heat=value['heating'];losses=heat['losses_kwh'];useful=heat['useful_gains_kwh'];audit=value['audit']
        if set(losses)!=set(['envelope','ventilation','infiltration','total']) or set(useful)!=set(['solar','people','lighting_technology','total']):return False
        numbers=[*losses.values(),*useful.values(),heat['heating_need_kwh'],audit['unallocated_daily_absolute_kwh']]
        if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in numbers):return False
        roundoff=_roundoff(max(abs(v) for v in [*losses.values(),*useful.values(),heat['heating_need_kwh']]))
        if any(v< -roundoff for v in [*losses.values(),*useful.values(),heat['heating_need_kwh']]) or audit['unallocated_daily_absolute_kwh']<0:return False
        if audit['unallocated_daily_absolute_kwh']>roundoff or not audit['zones']:return False
        if abs(math.fsum(losses[k] for k in ['envelope','ventilation','infiltration'])-losses['total'])>roundoff:return False
        if abs(math.fsum(useful[k] for k in ['solar','people','lighting_technology'])-useful['total'])>roundoff:return False
        if abs(losses['total']-useful['total']-heat['heating_need_kwh'])>roundoff:return False
        ledger=audit['source_ledger'];reconciliation=audit['source_reconciliation']
        if ledger['complete'] is not True or set(audit['zones'])!=set(ledger['zones']):return False
        digest=ledger['actual_input_sha256']
        if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):return False
        if reconciliation['actual_input_sha256']!=digest or reconciliation['warmup_and_year_hours']!=9504:return False
        if set(audit['daily_source_allocation'])!=set(audit['zones']):return False
        if not audit['storage_allocation'] or not audit['heating_hour_selection']:return False
        rebuilt_losses={key:0. for key in ['envelope','ventilation','infiltration']}
        rebuilt_gains={key:[] for key in ['solar','people','lighting_technology']}
        unallocated=[];hourly_source_scale=0.
        for zid,z in audit['zones'].items():
            if isinstance(z['counterfactual_heating_hours'],bool) or not isinstance(z['counterfactual_heating_hours'],int) or not 0<=z['counterfactual_heating_hours']<=8760:return False
            signed=[z[k] for k in ['transmission_kwh','thermal_bridges_kwh','air_furniture_storage_kwh','ventilation_net_kwh','infiltration_kwh','counterfactual_heating_need_kwh','physical_balance_residual_kwh']]
            if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in signed):return False
            envelope=z['transmission_kwh']+z['thermal_bridges_kwh']+z['air_furniture_storage_kwh']
            residual=envelope+z['ventilation_net_kwh']-z['counterfactual_heating_need_kwh']
            if abs(residual)>roundoff or abs(residual-z['physical_balance_residual_kwh'])>roundoff:return False
            rebuilt_losses['envelope']+=envelope;rebuilt_losses['ventilation']+=z['ventilation_net_kwh']-z['infiltration_kwh'];rebuilt_losses['infiltration']+=z['infiltration_kwh']
            source_row=ledger['zones'][zid]
            if set(source_row['sources_w'])!=set(SOURCE_KEYS):return False
            if source_row['hours']!=8760 or source_row['warmup_and_year_hours_reconciled']!=9504:return False
            sources={k:_series(source_row['sources_w'][k],zid+'.'+k) for k in SOURCE_KEYS}
            zone_source_scale=max(math.fsum(abs(sources[k][n]) for k in SOURCE_KEYS) for n in range(8760))
            hourly_source_scale=max(hourly_source_scale,zone_source_scale)
            source_error=source_row['maximum_hourly_reconciliation_error_w']
            if isinstance(source_error,bool) or not isinstance(source_error,(int,float)) or not math.isfinite(source_error) or source_error<0 or source_error>_roundoff(zone_source_scale,4):return False
            days=audit['daily_source_allocation'][zid]
            if [d['day'] for d in days]!=list(range(1,366)):return False
            for n,day in enumerate(days):
                gross=day['gross_kwh'];allocation=day['attributed_kwh']
                if set(gross)!=set(SOURCE_KEYS)|{'solar'} or set(allocation)!=set(gross):return False
                if any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in [*gross.values(),*allocation.values(),day['effective_interior_gains_kwh'],day['unallocated_kwh']]):return False
                for key in SOURCE_KEYS:
                    if abs(gross[key]-math.fsum(sources[key][n*24:(n+1)*24])/1000)>roundoff:return False
                total=math.fsum(gross.values());valid=total>0 and all(v>=0 for v in gross.values())
                for key,v in allocation.items():
                    expected=day['effective_interior_gains_kwh']*gross[key]/total if valid else 0.
                    if abs(v-expected)>roundoff:return False
                remainder=day['effective_interior_gains_kwh']-math.fsum(allocation.values())
                if abs(remainder-day['unallocated_kwh'])>roundoff:return False
                unallocated.append(abs(remainder))
                rebuilt_gains['solar'].append(allocation['solar']);rebuilt_gains['people'].append(allocation['people'])
                rebuilt_gains['lighting_technology'].append(math.fsum(allocation[k] for k in ['equipment','lighting','applied_system_recoveries']))
        source_error=reconciliation['maximum_hourly_reconciliation_error_w']
        if not isinstance(source_error,(int,float)) or not math.isfinite(source_error) or source_error<0 or source_error>_roundoff(hourly_source_scale,4):return False
        if abs(math.fsum(unallocated)-audit['unallocated_daily_absolute_kwh'])>roundoff:return False
        if any(abs(v-losses[k])>roundoff for k,v in rebuilt_losses.items()):return False
        if any(abs(math.fsum(v)-useful[k])>roundoff for k,v in rebuilt_gains.items()):return False
        return True
    except (KeyError,TypeError,ValueError):return False


def calculate(case,actual,*,source_ledger=None,services=None,thermal_calculator=None):
    digest=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    if actual.get('input_sha256')!=digest:
        raise ValueError('Bilance zisků vyžaduje skutečný tepelný výsledek přesně stejného fyzického zadání.')
    if len(actual.get('hourly') or [])!=8760:
        raise ValueError('Pro bilanci zisků je nutný úplný roční hodinový výsledek.')
    original=case.model_dump(mode='json');raw=case.model_dump(mode='json')
    for zone in raw['zones']:
        for hour in zone['hours']:hour['internal_gains_w']=0.
        for surface in zone['surfaces']:
            if surface['boundary']=='outdoors':surface['window_solar_transmittance']=0.
    counterfactual=epb_building.Building.model_validate(raw)
    without=(thermal_calculator(counterfactual) if thermal_calculator is not None else
        epb_building.calculate(counterfactual,include_hourly=True))
    reports=[]
    for zone in case.zones:
        internal=np.array([h.internal_gains_w/1000 for h in zone.hours[744:]])
        solar=np.array([sum(s.area_m2*s.window_solar_transmittance*h.irradiation_w_m2[s.solar_plane]
            for s in zone.surfaces if s.boundary=='outdoors')/1000 for h in zone.hours[744:]])
        baseline=np.array([max(0.,h['zones'][zone.id]['power_w'])/1000 for h in actual['hourly']])
        no_gains=np.array([max(0.,h['zones'][zone.id]['power_w'])/1000 for h in without['hourly']])
        days=[]
        for d in range(365):
            selection=slice(d*24,(d+1)*24)
            gi,gs=float(internal[selection].sum()),float(solar[selection].sum())
            useful=float((no_gains[selection]-baseline[selection]).sum())
            total=gi+gs
            # Do not transfer stored gains to an invented source on a zero-gain
            # day, or cap a negative/above100% result just to make a pie chart.
            valid=gi>=0 and gs>=0 and total>0
            ai=useful*gi/total if valid else 0.;ass=useful*gs/total if valid else 0.
            days.append(dict(day=d+1,heating_without_interior_gains_kwh=float(no_gains[selection].sum()),
                actual_heating_kwh=float(baseline[selection].sum()),effective_interior_gains_kwh=useful,
                gross_internal_and_system_kwh=gi,gross_transmitted_solar_kwh=gs,
                attributed_internal_and_system_kwh=ai,attributed_transmitted_solar_kwh=ass,
                unattributed_storage_or_signed_input_kwh=useful-ai-ass,
                exceeds_same_day_gross_gains=useful>total+1e-8,
                negative_daily_effect=useful< -1e-8))
        total=lambda key:float(sum(d[key] for d in days))
        row=dict(zone_id=zone.id,daily=days,
            annual={key:total(key) for key in days[0] if key.endswith('_kwh')},
            anomalous_days=[d['day'] for d in days if d['exceeds_same_day_gross_gains'] or d['negative_daily_effect'] or abs(d['unattributed_storage_or_signed_input_kwh'])>1e-8])
        row['maximum_attribution_balance_error_kwh']=max(abs(d['effective_interior_gains_kwh']-d['attributed_internal_and_system_kwh']-d['attributed_transmitted_solar_kwh']-d['unattributed_storage_or_signed_input_kwh']) for d in days)
        reports.append(row)
    if case.model_dump(mode='json')!=original:raise ArithmeticError('Diagnostický přepočet změnil původní budovu.')
    actual_total=actual['annual_heating_need_kwh'];without_total=without['annual_heating_need_kwh']
    result=dict(method='annual-interior-gain-counterfactual-daily-attribution-1',
        scope='Internal/system heat and transmitted window solar only; not the full statutory sectionE',
        source_url=SOURCE,publisher_convention_not_normative_formula=True,
        actual_input_sha256=digest,counterfactual_input_sha256=without['input_sha256'],
        counterfactual_thermal_implementation_sha256=without['implementation_sha256'],
        implementation_sha256=IMPLEMENTATION_SHA256,additional_annual_hours_calculated=8760,
        heating_without_interior_gains_kwh=without_total,actual_heating_kwh=actual_total,
        effective_interior_gains_kwh=without_total-actual_total,
        zones=reports,original_inputs_unchanged=True,baseline_result_used_as_counterfactual=False,
        opaque_solar_and_longwave_sky_retained=True,systems_feedback_frozen_at_actual_physical_input=True,
        daily_allocation_is_approximate=True,values_clipped=False,
        full_czech_section_E_validated=False,can_issue=False)
    result['section_E']=_section_E(case,actual,without,source_ledger,services)
    if thermal_calculator is not None:
        result.update(active_supply_repredicted_for_counterfactual=True,
            systems_feedback_frozen_at_actual_physical_input=False,
            source_feedback_scope='Predictive AHU recomputed; removed interior/system gains are not restored.')
        result['active_counterfactual_witness']=without.get('active_counterfactual_witness')
    return result
