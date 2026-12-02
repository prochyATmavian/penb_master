"""Actual central return mixing, fresh-only need and total-flow treatment.

The thermal node port, water node port and product/coil/fan source books
remain distinct. An informative EPB interpretation is never an official
Czech corrigendum or a method acceptance token.
"""
from copy import deepcopy
import math
from . import penb_humidity_path as moisture,penb_steam_humidity as steam
from . import penb_ahu_recirculation as mixing
from . import penb_recirculation_design as rca
from . import penb_ahu_frost_preheat as preheater
from .penb_active_ahu_models import digest


def controlled_preheat_fraction(*, request, minimum, demand, ret, outdoor, eta, capacity_k,
        inlet_rise_request, core, mix_for):
    """Solve the bounded 38b fraction on each affine heat-flow segment."""
    knots={minimum,1.}
    # Supply temperature changes branch at each of these inlet temperatures.
    thresholds=[outdoor+inlet_rise_request,ret,demand]
    if eta<1.:
        thresholds.append((demand-eta*ret)/(1.-eta))
    for threshold in thresholds:
        rise=threshold-outdoor
        if rise>0.:
            fraction=capacity_k/rise
            if minimum<fraction<1.:
                knots.add(fraction)
    # The proposal can select the mixture at the minimum fraction.
    # In that branch only the minimum or the equal-temperature endpoint
    # can satisfy 38. Both are already among the candidates.
    requested=demand if request.controlled_temperature_interpretation=='printed_Eq36b' else max(demand,request.required_AHU_temperature_c)
    needed=requested-ret
    candidates=set(knots)
    samples=[(f,f*(core(f)[3]-ret)-needed) for f in sorted(knots)]
    for (a,ra),(b,rb) in zip(samples,samples[1:]):
        if (ra<0.<rb) or (rb<0.<ra):
            candidates.add(a+(b-a)*(-ra)/(rb-ra))
        elif ra==rb==0.:
            candidates.add((a+b)/2.)
    matches=[]
    for fraction in sorted(candidates):
        result=mix_for(core(fraction)[3])
        if math.isclose(result['actual_outdoor_fraction'],fraction,rel_tol=0.,abs_tol=1e-12):
            if not matches or not math.isclose(matches[-1],fraction,rel_tol=0.,abs_tol=1e-12):
                matches.append(fraction)
    if len(matches)!=1:
        raise ValueError('Řízený předehřev nemá jediný doložený bod 38 v mezích výměníku.')
    return matches[0]


def frost_mixture(frost, arguments, *, k, outdoor_c, total, eta, operation):
    request=mixing.Request.model_validate(arguments)
    minimum=mixing.minimum_outdoor_fraction(request)
    rho=moisture._density(request.site_altitude_m,293.)
    cp=moisture.AHU_AIR_CAPACITY_KWH_KG_K
    ret=request.actual_return.temperature_c
    rx=request.actual_return.humidity_ratio_kg_kg
    x=request.actual_after_recovery.humidity_ratio_kg_kg
    if frost.method=='DIRECT' and operation:
        if outdoor_c<frost.direct_lower_outdoor_limit_c:
            eta=frost.direct_effectiveness_at_minus15*operation
        elif outdoor_c<frost.direct_upper_outdoor_limit_c:
            eta=frost.direct_effectiveness_at_minus7*operation
    arguments['operating_sensible_recovery_effectiveness']=eta
    # Determine the 34 demand independently of the attained frost state.
    demand=mixing.calculate(arguments)['required_after_recovery_temperature_c']
    controlled=request.heat_recovery_control=='controlled'
    frost_limit=None
    if frost.method=='INDIRECT_BYPASS':
        frost_limit=outdoor_c+max(0.,ret-frost.minimum_exhaust_leaving_temperature_c)

    def core(fraction):
        flow=total*fraction
        fp=None
        if frost.preheater is not None and flow and operation:
            if not minimum or demand is None:
                raise ValueError('Protimrazový předehřev nemá konečný požadavek 34 a kladný jmenovatel 47b.')
            # Equal whole SUP/ETA reduces the printed 47b ratio to 1.
            # The resistance body treats only the equal fresh/core flows.
            fp=preheater.hour(frost.preheater,k=k,before_c=outdoor_c,required_hr_supply_c=demand,
                extract_inlet_c=ret,minimum_exhaust_c=frost.minimum_exhaust_leaving_temperature_c,
                supply_m3_h=flow,extract_m3_h=flow,rho_kg_m3=rho,cp_kwh_kgk=cp)
        inlet=fp['numeric_after_preheater_temperature_c'] if fp is not None else outdoor_c
        supply=ret if eta==1. else inlet+eta*(ret-inlet)
        if controlled:
            if demand is None or not operation:
                supply=inlet
            elif inlet<ret and inlet<demand:
                supply=min(supply,demand)
                if frost_limit is not None:
                    supply=min(supply,frost_limit)
            elif inlet>ret and inlet>demand:
                supply=max(supply,demand)
            else:
                supply=inlet
        return flow,fp,inlet,supply

    def mix_for(supply):
        return mixing.calculate(dict(arguments,actual_after_recovery=dict(temperature_c=supply,humidity_ratio_kg_kg=x)),
            physical_frost_boundary=True)

    fraction=minimum
    coupled=controlled and frost.preheater is not None and total and operation and minimum and demand is not None
    if coupled:
        heater=frost.preheater
        runtime=heater.operation_fraction[k] if isinstance(heater.operation_fraction,list) else heater.operation_fraction
        fraction=controlled_preheat_fraction(request=request,minimum=minimum,demand=demand,ret=ret,
            outdoor=outdoor_c,eta=eta,capacity_k=heater.maximum_electric_input_kw*runtime/(rho*cp*total),
            inlet_rise_request=max(0.,demand-max(0.,ret-frost.minimum_exhaust_leaving_temperature_c)-outdoor_c),
            core=core,mix_for=mix_for)
    flow,fp,inlet,supply=core(fraction)
    # Equal temperatures select the printed38a minimum, not a fictitious
    # all-outdoor mode. Keep the same actual core flow and water mixture.
    mix=mix_for(supply)
    if controlled and total and not coupled:
        # DIRECT and BYPASS have no flow-dependent heater in this branch.
        # The actual core temperature is already known, so 38 is explicit.
        fraction=mix['actual_outdoor_fraction']
        flow,fp,inlet,supply=core(fraction)
        mix=mix_for(supply)
    if total and not math.isclose(mix['actual_outdoor_fraction'],fraction,rel_tol=0.,abs_tol=1e-12):
        raise ArithmeticError('Výpočet 38 a skutečný průtok protimrazovým výměníkem se rozcházejí.')
    requirements=list(fp['requirements']) if fp is not None else []
    if flow:
        exhaust=ret-(supply-inlet)
        if operation and exhaust<frost.minimum_exhaust_leaving_temperature_c-1e-10:
            requirements.append('RCA_frost_actual_exhaust_below_documented_limit')
        if rx>moisture.humidity_ratio(exhaust,100.,101325.)+1e-12:
            requirements.append('RCA_frost_actual_exhaust_needs_condensation_or_ice_method')
    mix['requirements'].extend(requirements)
    book=dict(method=frost.method,whole_supply_m3_h=total,
        whole_extract_before_diversion_m3_h=total,actual_core_supply_and_extract_m3_h=flow,
        actual_recirculated_flow_m3_h=total-flow,printed_frost_ratio47_48=1. if total and minimum else None,
        actual_frost_inlet_temperature_c=inlet,
        recovered_sensible77_kwh=rho*cp*flow*(supply-outdoor_c),
        recirculated_sensible79_kwh=rho*cp*(total-flow)*(ret-outdoor_c),
        actual_electricity90_kwh=fp['electricity90_kwh'] if fp is not None else 0.)
    if controlled:
        book['frost_bypass_temperature_limit48c']=frost_limit
        book['requested_minus_attained36_temperature_k']=mix['requested_minus_attained_temperature_c']
        book['solved_coupled_preheat_38']=bool(coupled)
    return mix,book


def upstream_frost_mixture(source, arguments, *, k, total, operation):
    request=mixing.Request.model_validate(arguments)
    rho=moisture._density(request.site_altitude_m,293.)
    rho_water=moisture._density(request.site_altitude_m,288.)
    cp=moisture.AHU_AIR_CAPACITY_KWH_KG_K
    outdoor=request.preheated_outdoor_temperature_c
    outdoor_x=request.actual_after_recovery.humidity_ratio_kg_kg
    ret=request.actual_return.temperature_c
    ret_x=request.actual_return.humidity_ratio_kg_kg
    diversion=source.diverted_return_fraction
    diversion=diversion[k] if isinstance(diversion,list) else diversion
    fraction=1.-diversion
    core_extract=total*fraction
    curve=source.dry_core_curve
    product=source.core_product
    liquid=source.liquid_loop_88b_actual_core_basis is not None
    corrections=None
    if product is not None:
        rated=0.
        if operation not in (0.,1.):
            raise ValueError('Výrobkový model potřebuje hodinové zapnutí jednotky. Dobu chodu pohonu zadává vlastní výrobek.')
    elif curve is None:
        rated=source.supply_temperature_effectiveness_at_actual_flows
        rated=rated[k] if isinstance(rated,list) else rated
    elif total and core_extract and operation:
        from .penb_detailed_heat_recovery import operating_corrections
        ratio=core_extract/total
        if (not curve.minimum_supply_flow_m3_h<=total<=curve.maximum_supply_flow_m3_h
            or not curve.minimum_extract_to_supply_ratio<=ratio<=curve.maximum_extract_to_supply_ratio):
            raise ValueError('Průtoky před výměníkem jsou mimo doloženou oblast výrobkové křivky.')
        corrections=operating_corrections(curve,supply_m3_h=total,extract_m3_h=core_extract)
        rated=curve.nominal_temperature_effectiveness*corrections['flow_ratio_correction41']*corrections['velocity_correction42']
        if not 0<=rated<=fraction:
            raise ValueError('Výrobková křivka překračuje pasivní tepelnou kapacitu skutečného odvodu.')
    else:
        rated=0.
    eta=rated*operation
    requirements=[]
    inlet=outdoor+diversion*(ret-outdoor)
    inlet_x=outdoor_x+diversion*(ret_x-outdoor_x)
    if total and eta>fraction:
        raise ValueError('Účinnost ZZT při skutečných průtocích překračuje dostupnou kapacitu odvodního proudu.')
    exhaust=None
    gain=0.
    core_residual=0.
    supply=inlet
    supply_x=inlet_x
    exhaust_x=ret_x
    water_transfer=water_core_residual=aux=0.
    wet=source.moisture_recovery
    product_result=None
    rotor_control=None
    other_control=None
    if product is not None and core_extract and operation:
        from . import penb_rotary_heat_recovery as rotor,penb_other_heat_recovery as other,penb_liquid_loop_recovery as loop
        operands=dict(k=k,outdoor_c=outdoor,before_temperature_c=inlet,before_x=inlet_x,
            return_temperature_c=ret,return_x=ret_x,supply_m3_h=total,extract_m3_h=core_extract,
            extract_fan_electricity_kwh=0.,rho_kg_m3=rho,cp_kwh_kgk=cp,
            required_upstream_c=request.required_AHU_temperature_c if liquid else ret)
        if isinstance(product,rotor.Source):
            speed_args={}
            if source.rotary_upstream_D2_basis is not None:
                from .penb_detailed_heat_recovery import operating_corrections
                factors=operating_corrections(product,supply_m3_h=total,extract_m3_h=core_extract)
                maximum=product.maximum_rotor_speed_rpm
                full=(product.nominal_temperature_effectiveness*factors['flow_ratio_correction41']
                      *factors['velocity_correction42']*rotor.rotation_factor(product.constants,maximum,maximum))
                req=rotor.preheat_control.required34_all_outdoor(before_ODApreh_c=outdoor,
                    extract_HR_inlet_c=ret,full_effectiveness=full,
                    required_AHU_supply_c=request.required_AHU_temperature_c if request.supply_temperature_control=='controlled' else None)
                target=req['required_HR_supply_temperature_c']
                operands['required_upstream_c']=target
                speed_args=dict(_upstream_D2_before_c=outdoor,
                    _owned_D2_full_capability=req['equation']!='34e' and target==req['full_post_correction_capability_temperature_c'])
                rotor_control=dict(required34=req,D2_prefrost_inlet_temperature_c=outdoor,
                    actual_mixed_inlet_temperature_c=inlet)
            product_result=rotor.hour(product,outdoor_x=outdoor_x,**speed_args,**operands)
            if rotor_control is not None:
                rotor_control['actual_rotor_speed_rpm']=product_result['actual_rotor_speed_rpm']
            eta_x=product_result['actual_moisture_effectiveness45a']
            aux=product_result['rotor_auxiliary_electricity88a_kwh']
        elif isinstance(product,other.Source):
            if product.heat_recovery_control=='controlled_bypass':
                operands['required_upstream_c']=request.required_AHU_temperature_c
            product_result=other.hour(product,**operands)
            if product.heat_recovery_control=='controlled_bypass':
                other_control=dict(
                    actual_recovery_air_path_fraction=product_result['actual_recovery_air_path_fraction'],
                    required_supply_temperature_c=operands['required_upstream_c'],
                    attained_supply_temperature_c=product_result['selected_upstream_temperature_c'],
                    full_available_supply_temperature_c=inlet+product_result['actual_temperature_effectiveness']*(ret-inlet),
                    moisture_equation=product_result['moisture_equation'])
            eta_x=product_result['effective_moisture_efficiency45b']
        else:
            product_result=loop.hour(product,**operands)
            eta_x=0.
            aux=product_result['pump_auxiliary_electricity88b_kwh']
        eta=product_result['actual_temperature_effectiveness']
        if (not liquid and other_control is None and not 0<=eta<=fraction) or not 0<=eta_x<=fraction:
            raise ValueError('Výrobek překračuje pasivní tepelnou nebo vlhkostní kapacitu skutečného odvodu.')
        supply_x=product_result['selected_upstream_humidity_ratio_kg_kg']
        exhaust_x=ret_x-eta_x*(ret_x-outdoor_x)
        water_transfer=rho_water*total*(supply_x-inlet_x)
        water_core_residual=math.fsum([rho_water*core_extract*(ret_x-exhaust_x),-water_transfer])
        requirements.extend(product_result['requirements'])
    if wet is not None:
        aux=wet.auxiliary_electricity_kwh[k]
        if aux and not (total and core_extract and operation):
            raise ValueError('Pomocná elektřina vlhkostního ZZT vyžaduje chod obou proudů výměníku.')
        if core_extract and operation:
            rated_x=wet.running_supply_moisture_effectiveness
            rated_x=rated_x[k] if isinstance(rated_x,list) else rated_x
            if rated_x>fraction:
                raise ValueError('Vlhkostní účinnost překračuje dostupnou kapacitu skutečného odvodu.')
            eta_x=rated_x*operation
            supply_x=inlet_x+eta_x*(ret_x-inlet_x)
            exhaust_x=ret_x-eta_x*(ret_x-outdoor_x)
            water_transfer=rho_water*total*(supply_x-inlet_x)
            water_core_residual=math.fsum([rho_water*core_extract*(ret_x-exhaust_x),-water_transfer])
    if core_extract:
        if product_result is not None and (liquid or other_control is not None):
            supply=product_result['selected_upstream_temperature_c']
            delta=supply-inlet
            available=fraction*(ret-inlet)
            if not min(0.,available)-1e-10<=delta<=max(0.,available)+1e-10:
                raise ValueError('Řízený výměník překračuje pasivní tepelnou kapacitu skutečného odvodu.')
            exhaust=ret-delta/fraction
            eta=delta/(ret-inlet) if ret!=inlet else 0.
        else:
            delta=eta*(ret-inlet)
            supply+=delta
            exhaust=ret-eta*(ret-outdoor)
        gain=rho*cp*total*delta
        core_residual=math.fsum([rho*cp*core_extract*(ret-exhaust),-gain])
        if operation and exhaust<source.minimum_exhaust_leaving_temperature_c-1e-10:
            requirements.append('RCA_upstream_attained_exhaust_frost_limit_unmet')
        if exhaust_x>moisture.humidity_ratio(exhaust,100.,101325.)+1e-12:
            requirements.append('RCA_frost_actual_exhaust_needs_condensation_or_ice_method')
    if total and (inlet_x>moisture.humidity_ratio(inlet,100.,101325.)+1e-12
            or supply_x>moisture.humidity_ratio(supply,100.,101325.)+1e-12):
        requirements.append('mixed_air_needs_explicit_condensation_or_fog_treatment')
    branches=[]
    for branch in request.branches:
        fresh=branch.actual_supply_flow_m3_h*fraction
        branches.append(dict(zone_id=branch.zone_id,outdoor_flow_m3_h=fresh))
        if branch.required_outdoor_flow_m3_h-fresh>1e-10:
            requirements.append('outdoor_ventilation_requirement_not_met:'+branch.zone_id)
    water_residual=rho_water*math.fsum([core_extract*outdoor_x,(total-core_extract)*ret_x,-total*inlet_x])
    heat_residual=rho*cp*math.fsum([core_extract*outdoor,(total-core_extract)*ret,-total*inlet])
    if max(abs(water_residual),abs(heat_residual),abs(core_residual),abs(water_core_residual))>1e-8:
        raise ArithmeticError('Recirkulace před výměníkem neuzavřela směšovací bilanci nebo přenos tepla jádrem.')
    mix=dict(minimum_outdoor_fraction=None,actual_outdoor_fraction=fraction,
        required_after_recovery_temperature_c=None,requested_after_recirculation_temperature_c=None,
        attained_mixture_temperature_c=supply,attained_mixture_humidity_ratio_kg_kg=supply_x,
        requirements=requirements,branches=branches,mass_balance_residual_kg_h=0.,
        water_balance_residual_kg_h=water_residual,sensible_balance_residual_kwh=heat_residual)
    book=dict(topology=source.topology,whole_supply_and_extract_m3_h=total,
        core_supply_m3_h=total,core_extract_m3_h=core_extract,return_diverted_m3_h=total-core_extract,
        core_inlet_temperature_c=inlet,core_inlet_humidity_ratio_kg_kg=inlet_x,
        attained_exhaust_temperature_c=exhaust,actual_core_sensible_heat_kwh=gain,
        core_sensible_balance_residual_kwh=core_residual,
        frost_limit_unmet='RCA_upstream_attained_exhaust_frost_limit_unmet' in requirements)
    if curve is not None:
        book.update(effectiveness_source=curve.method,corrections40_43=corrections,
            running_temperature_effectiveness=rated)
    if wet is not None or (product is not None and not liquid):
        book['moisture_recovery']=dict(method=(wet or product).method,attained_exhaust_humidity_ratio_kg_kg=exhaust_x if core_extract else None,
            signed_water_transfer_kg=water_transfer,water_balance_residual_kg=water_core_residual,
            water_density_kg_m3=rho_water,auxiliary_electricity_kwh=aux)
    if liquid:
        book['liquid_loop']=dict(method=product.method,
            pump_auxiliary_electricity_kwh=aux,
            actual_pump_part_load88b=product_result['actual_pump_part_load88b'] if product_result is not None else 0.)
    if product_result is not None:
        if not math.isclose(supply,product_result['selected_upstream_temperature_c'],rel_tol=0.,abs_tol=1e-10):
            raise ArithmeticError('Teplota jádra neodpovídá skutečnému výrobkovému výpočtu.')
        book['core_product']=dict(method=product.method,
            actual_temperature_effectiveness=eta,actual_moisture_effectiveness=eta_x)
        if 'condensation_potential_correction_D5' in product_result:
            book['core_product']['condensation_potential_correction_D5']=product_result['condensation_potential_correction_D5']
    if rotor_control is not None:
        book['rotor_control']=rotor_control
    if other_control is not None:
        book['other_control']=other_control
    return mix,book


def fan_book(profile,base_book,services,*,reference):
    """One source-owned Eq25/26 fan budget, not one fan copy per room."""
    # Import the exact already-used fan owner rather than a guessed SFP rule.
    from .penb_ventilation_fans import per_fan_power_w
    result=deepcopy(base_book)
    for g in profile.central_groups or []:
        d=g.recirculation
        design=g.reference_fan_design
        if d is None and design is None:continue
        if design is not None and not reference:
            raise ValueError('Referenční ventilátor patří samostatné referenční roli.')
        flows={z:rca.branch_flow(g,services,z) for z in g.room_ids}
        totals=[math.fsum(q[k] for q in flows.values()) for k in range(8760)]
        nominal=design.nominal_flow_m3_h if design is not None else d.nominal_supply_flow_m3_h
        count=design.fan_count if design is not None else d.fan_count
        sfp=d.per_fan_specific_power_ws_m3 if d is not None else 0.
        energy=[count*per_fan_power_w(q,nominal,sfp,reference=reference)/1000 for q in totals]
        for z in g.room_ids:
            result[z]=[energy[k]*(flows[z][k]/totals[k]) if totals[k] else 0. for k in range(8760)]
    return result


def reporting_summary(profile,result,services):
    """Consumed annual recirculation book, separate from nominal G facts."""
    fans=fan_book(profile,{z.zone_id:[0.]*8760 for z in profile.zones},services,reference=profile.role!='actual')
    rows=[]
    for g in profile.central_groups or []:
        if g.recirculation is None:continue
        d=g.recirculation
        streams = {z: result['zones'][z]['hourly'] for z in g.room_ids}
        outdoor_shortfall = {}
        for z, hours in streams.items():
            shortfalls = []
            required_outdoor = services['zones'][z]['mechanical_flow_m3_h']
            for index, (hour, supply, required) in enumerate(
                    zip(hours, rca.branch_flow(g, services, z), required_outdoor, strict=True), start=1):
                fresh = hour['actual_fresh_flow_m3_h']
                actual_supply = math.fsum((fresh, hour['actual_recirculated_flow_m3_h']))
                if not math.isclose(actual_supply, supply, abs_tol=1e-8, rel_tol=1e-10):
                    raise ValueError('Venkovní a recirkulovaný vzduch neuzavírají skutečný přívod zóny '+z+'.')
                if fresh + 1e-10 < required:
                    shortfalls.append((index, required-fresh))
            if shortfalls:
                outdoor_shortfall[z] = dict(hours=len(shortfalls), first_hour=shortfalls[0][0],
                    annual_missing_outdoor_air_m3=math.fsum(value for _, value in shortfalls))
        annual_fresh = math.fsum(hour['actual_fresh_flow_m3_h']
            for hours in streams.values() for hour in hours)
        annual_return = math.fsum(hour['actual_recirculated_flow_m3_h']
            for hours in streams.values() for hour in hours)
        rows.append(dict(physical_device_id=g.physical_device_id,source_group_sha256=digest(g.model_dump(mode='json')),
            source_basis=d.source_basis.model_dump(mode='json'),served_zone_ids=list(g.room_ids),
            nominal_supply_flow_m3_h=d.nominal_supply_flow_m3_h,fan_count=d.fan_count,
            fan_flow_boundary=d.fan_flow_boundary,fan_product_basis=d.fan_product_basis.model_dump(mode='json'),
            annual_fan_electricity_kwh=math.fsum(math.fsum(fans[z])for z in g.room_ids),
            annual_actual_fresh_air_m3=annual_fresh,
            annual_actual_recirculated_air_m3=annual_return,
            annual_total_supply_air_m3=math.fsum((annual_fresh, annual_return)),
            **(dict(outdoor_air_shortfall_by_zone=outdoor_shortfall) if outdoor_shortfall else {}),
            controlled_temperature_interpretation=d.controlled_temperature_interpretation,
            EPB_proposal_is_not_official_corrigendum=True,
            fresh_and_return_streams_are_not_duplicate_outdoor_air=True))
        if d.frost_protection is not None:
            records=[h['central_frost'] for h in result['zones'][g.equipment_owner_room_id]['hourly']]
            rows[-1]['frost_protection']=dict(method=d.frost_protection.method,
                annual_core_air_m3=math.fsum(h['actual_core_supply_and_extract_m3_h'] for h in records),
                **{name:math.fsum(h[name] for h in records) for name in (
                    'recovered_sensible77_kwh','recirculated_sensible79_kwh','actual_electricity90_kwh')})
        if d.upstream_frost_return is not None:
            records=[h['upstream_frost_return'] for h in result['zones'][g.equipment_owner_room_id]['hourly']]
            rows[-1]['upstream_frost_return']=dict(topology=d.upstream_frost_return.topology,
                annual_supply_through_core_m3=math.fsum(h['core_supply_m3_h'] for h in records),
                annual_extract_through_core_m3=math.fsum(h['core_extract_m3_h'] for h in records),
                annual_actual_core_sensible_heat_kwh=math.fsum(h['actual_core_sensible_heat_kwh'] for h in records),
                hours_with_unmet_frost_limit=sum(h['frost_limit_unmet'] for h in records))
            if d.upstream_frost_return.dry_core_curve is not None:
                rows[-1]['upstream_frost_return']['effectiveness_source']=d.upstream_frost_return.dry_core_curve.method
            source=d.upstream_frost_return
            wet=source.moisture_recovery or source.core_product
            if source.liquid_loop_88b_actual_core_basis is not None:
                rows[-1]['upstream_frost_return']['liquid_loop']=dict(method=source.core_product.method,
                    pump_auxiliary_electricity_kwh=math.fsum(h['liquid_loop']['pump_auxiliary_electricity_kwh'] for h in records))
            elif wet is not None:
                rows[-1]['upstream_frost_return']['moisture_recovery']=dict(
                    method=wet.method,
                    signed_water_transfer_kg=math.fsum(h['moisture_recovery']['signed_water_transfer_kg'] for h in records),
                    auxiliary_electricity_kwh=math.fsum(h['moisture_recovery']['auxiliary_electricity_kwh'] for h in records))
            if source.rotary_upstream_D2_basis is not None:
                speeds=[h['rotor_control']['actual_rotor_speed_rpm'] for h in records if 'rotor_control' in h]
                rows[-1]['upstream_frost_return']['rotor_speed']=dict(
                    method='D2_prefrost_air_and_actual_mixed_core',evaluated_hours=len(speeds),
                    hours_at_maximum=sum(speed==source.core_product.maximum_rotor_speed_rpm for speed in speeds),
                    maximum_attained_rpm=max(speeds,default=0.))
            controls=[h['other_control'] for h in records if 'other_control' in h]
            if controls:
                paths=[h['actual_recovery_air_path_fraction'] for h in controls]
                rows[-1]['upstream_frost_return']['other_control']=dict(
                    moisture_equation=controls[0]['moisture_equation'],evaluated_hours=len(paths),
                    minimum_recovery_air_path_fraction=min(paths),maximum_recovery_air_path_fraction=max(paths))
    return dict(source_profile_sha256=result['source_profile_sha256'],role=profile.role,devices=rows,
        implementation_sha256=result['recirculation_implementation_sha256'],full_normative_network_accepted=False,can_issue=False)


def common_state(c,g,*,native,thermal,services,background,previous,k,n,incoming,local_humidity=None,room_first_assignments=None):
    rooms={z.zone_id:z for z in c.zones};owner=rooms[g.equipment_owner_room_id];ctl=g.recirculation
    q={z:ctl.actual_supply_flow_by_zone[z][k] for z in g.room_ids};total=math.fsum(q.values())
    h=native[owner.zone_id].hours[n];xe=moisture.humidity_ratio(h.temperature_c,c.outdoor_relative_humidity_percent[k],101325.)
    upstream=ctl.upstream_frost_return
    if ctl.minimum_frost_free_outdoor_temperature_c is not None and h.temperature_c<ctl.minimum_frost_free_outdoor_temperature_c:
        raise ValueError('Current outdoor state is outside the source-declared frost-free recovery domain; a frost/preheater method is required.')
    ret=math.fsum(q[z]*thermal['hourly'][k]['zones'][z]['air_temperature_c']for z in g.room_ids)/total if total else h.temperature_c
    rx=math.fsum(q[z]*previous[z]for z in g.room_ids)/total if total else xe
    operation=owner.recovery_operation_fraction[k];eta=owner.sensible_recovery_efficiency*operation
    full_t=h.temperature_c+eta*(ret-h.temperature_c);full_x=xe+owner.moisture_recovery_efficiency*operation*(rx-xe)
    target=owner.supply_target_temperature_c[k]-owner.supply_fan_temperature_rise_k[k]
    arguments=dict(method=mixing.METHOD,source_basis=ctl.source_basis,physical_device_id=g.physical_device_id,
        role=c.role,hour_of_year=k+1,position='downstream_of_heat_recovery_or_no_recovery',
        flow_boundary='tight_balanced_common_return_no_internal_leakage',recirculation_control=ctl.recirculation_control,
        control_basis=ctl.source_basis,supply_temperature_control=ctl.supply_temperature_control,
        heat_recovery_control=ctl.heat_recovery_control,controlled_temperature_interpretation=ctl.controlled_temperature_interpretation,
        interpretation_basis=ctl.interpretation_basis,nominal_supply_flow_m3_h=ctl.nominal_supply_flow_m3_h,
        branches=[dict(zone_id=z,source_basis=ctl.source_basis,actual_supply_flow_m3_h=q[z],
            required_outdoor_flow_m3_h=services['zones'][z]['mechanical_flow_m3_h'][k],
            design_required_outdoor_flow_m3_h=ctl.design_required_outdoor_flow_by_zone[z])for z in g.room_ids],
        site_altitude_m=owner.site_altitude_m,preheated_outdoor_temperature_c=h.temperature_c,
        required_AHU_temperature_c=target,operating_sensible_recovery_effectiveness=eta,
        actual_after_recovery=dict(temperature_c=full_t,humidity_ratio_kg_kg=full_x),actual_after_recovery_basis=owner.recovery_basis,
        actual_return=dict(temperature_c=ret,humidity_ratio_kg_kg=rx),actual_return_basis=g.return_mixing_basis)
    frost_book=None;upstream_book=None
    if ctl.frost_protection is not None:
        if c.role!='actual' or owner.moisture_recovery_efficiency:
            raise ValueError('Fyzická protimrazová recirkulace potřebuje skutečný suchý výměník a samostatnou referenční metodu.')
        mix,frost_book=frost_mixture(ctl.frost_protection,arguments,k=k,outdoor_c=h.temperature_c,
            total=total,eta=eta,operation=operation)
        actual_t=mix['input']['actual_after_recovery']['temperature_c']
    elif upstream is not None:
        if c.role!='actual' or owner.moisture_recovery_efficiency:
            raise ValueError('Recirkulace před ZZT potřebuje vlastní skutečné jádro, vlastní účet vlhkosti a samostatnou referenci.')
        mix,upstream_book=upstream_frost_mixture(upstream,arguments,k=k,total=total,operation=operation)
        actual_t=mix['attained_mixture_temperature_c']
        full_t=upstream_book.get('other_control',{}).get('full_available_supply_temperature_c',actual_t)
    else:
        mix=mixing.calculate(arguments);actual_t=full_t
    if ctl.frost_protection is None and ctl.heat_recovery_control=='controlled' and mix['required_after_recovery_temperature_c'] is not None:
        # An available passive exchanger and its explicit bypass cannot
        # generate a temperature outside its attained product-bound range.
        required=mix['required_after_recovery_temperature_c']
        actual_t=max(min(h.temperature_c,full_t),min(max(h.temperature_c,full_t),required))
        bypass=(actual_t-h.temperature_c)/(full_t-h.temperature_c)if full_t!=h.temperature_c else 0.
        actual_x=xe+bypass*(full_x-xe)
        arguments['actual_after_recovery']=dict(temperature_c=actual_t,humidity_ratio_kg_kg=actual_x)
        mix=mixing.calculate(arguments)
    reportable={'actual_frost_preheater_capacity_or_runtime_target_unmet'} if frost_book is not None else set()
    if upstream_book is not None:
        reportable.add('RCA_upstream_attained_exhaust_frost_limit_unmet')
    hard=[r for r in mix['requirements']if not r.startswith('outdoor_ventilation_requirement_not_met:') and r not in reportable]
    if hard:raise ValueError('Unusable source recirculation state: '+'; '.join(hard))
    fresh={r['zone_id']:r['outdoor_flow_m3_h']for r in mix['branches']}
    before_t=mix['attained_mixture_temperature_c'];before_x=mix['attained_mixture_humidity_ratio_kg_kg']
    summary={key:mix[key]for key in ['minimum_outdoor_fraction','actual_outdoor_fraction',
        'required_after_recovery_temperature_c','requested_after_recirculation_temperature_c',
        'attained_mixture_temperature_c','attained_mixture_humidity_ratio_kg_kg','requirements',
        'mass_balance_residual_kg_h','water_balance_residual_kg_h','sensible_balance_residual_kwh']}
    summary.update(actual_recovery_temperature_c=actual_t,full_available_recovery_temperature_c=full_t,
        controlled_temperature_interpretation=ctl.controlled_temperature_interpretation,
        EPB_proposal_is_not_official_corrigendum=True)
    if frost_book is not None:
        summary['frost']=frost_book
    if upstream_book is not None:
        summary['upstream_frost_return']=upstream_book
    ports={z:dict(method='source-owned-previous-return-water-recirculation-v1',source_basis=g.return_mixing_basis,
        physical_recipient_zone_id=z,physical_device_id=g.physical_device_id,flow_m3_h=q[z]-fresh[z],
        previous_return_humidity_ratio_kg_kg=rx,
        return_state_boundary='source_owned_previous_actual_return_water_not_current_room_or_outdoor',
        source_result_sha256=digest(dict(summary=summary,fresh=fresh,actual_total=q,return_water=rx))) for z in g.room_ids}
    from .penb_active_central_ahu import _boundary, sensible_baseline_humidity
    from .penb_fitout_active_humidity import supply_limits
    first = {zid: control for zid, control in (local_humidity or {}).items() if zid in q and q[zid]
        and control.acts_before_supply}
    baseline_x = sensible_baseline_humidity(owner, k, total, before_t, before_x) if first else None
    need={}
    for zid in g.room_ids:
        if not q[zid]:continue
        z=rooms[zid];adjacent=[moisture.AdjacentAir(zone_id=d,flow_m3_h=f,
            previous_hour_humidity_ratio_kg_kg=previous[d],source_basis=c.moisture_network.source_basis)for d,f in incoming[zid].items()]
        boundary=_boundary(c,z,native[zid].hours[n],thermal['hourly'][k]['zones'][zid]['air_temperature_c'],fresh[zid],background[zid][k],previous[zid],k,adjacent,(local_humidity or {}).get(zid))
        need[zid], applied = supply_limits(boundary, q[zid], control=first.get(zid), baseline_x=baseline_x, outdoor_x=xe)
        if zid in first and room_first_assignments is not None:
            room_first_assignments[zid] = applied
    chosen=({g.critical_room_id:need[g.critical_room_id]}if g.humidity_control=='source_selected_critical_room'and g.critical_room_id in need else need)
    if total and g.humidity_control=='source_selected_critical_room'and g.critical_room_id not in need:
        raise ValueError('The recirculated central controller has an inactive critical room.')
    low=max((v[0]for v in chosen.values()),default=0.);high=min((v[1]for v in chosen.values()),default=.5)
    if low>high+1e-12:raise ValueError('Conflicting humidity requests for the common recirculated stream.')
    return dict(before_t=before_t,before_x=before_x,required_min=low,required_max=high,total_flow_m3_h=total,
        return_temperature_c=ret,return_humidity_ratio_kg_kg=rx,room_requests=need,fresh_by_zone=fresh,
        return_ports=ports,recirculation=summary)


def steam_generation(z,role,*,supply_x,before_x,total_flow):
    """Same selected Eq82/declared-ratio generator at the actual TOTAL flow."""
    sg=z.steam_generation;delta=supply_x-before_x
    if delta<0:raise ValueError('A recirculated steam source cannot remove water.')
    iso=moisture._density(z.site_altitude_m,288.)*total_flow*delta
    en=moisture._density(z.site_altitude_m,293.)*total_flow*delta
    iso_useful=iso*moisture.ISO_EVAPORATION_J_KG/3.6e6;en_useful=en*moisture.AHU_EVAPORATION_KWH_KG
    if sg.energy_method is None:raise ValueError('Missing explicit recirculated steam useful/input energy boundary.')
    eta=steam.efficiency(sg.performance)
    if isinstance(sg.energy_method,steam.DirectEN16798SteamEnergy):
        if role!='actual':raise ValueError('Reference steam requires its own useful-output/input ratio rather than dividing Eq82 twice.')
        electricity=en_useful;applied=None
    else:
        useful=iso_useful if sg.energy_method.useful_output_definition=='ISO52016-produced-steam-latent-effect' else en_useful
        electricity=useful/eta;applied=eta
    return electricity,dict(method=sg.energy_method.method,applied_efficiency=applied,generated_water_kg=en,
        generated_ISO_water_kg=iso,total_actual_airflow_m3_h=total_flow,
        raw_return_water_is_not_steam=True,full_normative_network_accepted=False)


def hour(c,g,*,native,thermal,services,extra,previous,k,n,incoming,branch_views,fractions,local_humidity=None):
    room_first = {}
    state=common_state(c,g,native=native,thermal=thermal,services=services,background=extra,
        previous=previous,k=k,n=n,incoming=incoming,local_humidity=local_humidity,room_first_assignments=room_first)
    controls = {**(local_humidity or {}), **room_first}
    records={};actuals={}
    for zid in g.room_ids:
        z=branch_views[zid]
        if z.humidifier is not None:
            f=fractions[zid][k];changes={'maximum_water_kg_h':z.humidifier.maximum_water_kg_h*f}
            if isinstance(z.humidifier,moisture.AdiabaticHumidifier):
                changes.update(design_water_kg_h=z.humidifier.design_water_kg_h*f,design_airflow_m3_h=z.humidifier.design_airflow_m3_h*f)
            z=z.model_copy(update={'humidifier':z.humidifier.model_copy(update=changes)})
        adjacent=[moisture.AdjacentAir(zone_id=d,flow_m3_h=f,previous_hour_humidity_ratio_kg_kg=previous[d],
            source_basis=c.moisture_network.source_basis)for d,f in incoming[zid].items()]
        record,actual=predict_branch(c,z,native[zid].hours[n],thermal['hourly'][k]['zones'][zid]['air_temperature_c'],
            g.recirculation.actual_supply_flow_by_zone[zid],extra[zid],previous[zid],k,
            moisture._density(z.site_altitude_m,293.),c.role,adjacent_air=adjacent,central_stream=state,residual_control=controls.get(zid))
        record.update(central_device_id=g.physical_device_id,central_actual_flow_fraction=fractions[zid][k],
            actual_fresh_flow_m3_h=state['fresh_by_zone'][zid],actual_recirculated_flow_m3_h=state['return_ports'][zid]['flow_m3_h'])
        if zid==g.equipment_owner_room_id and 'frost' in state['recirculation']:
            frost=state['recirculation']['frost']
            record['central_frost']=frost
            record['auxiliary_ventilation_electricity_kwh']+=frost['actual_electricity90_kwh']
            if 'actual_frost_preheater_capacity_or_runtime_target_unmet' in state['recirculation']['requirements']:
                actual['unresolved_requirements'].append('actual_frost_preheater_capacity_or_runtime_target_unmet')
        if zid==g.equipment_owner_room_id and 'upstream_frost_return' in state['recirculation']:
            upstream=state['recirculation']['upstream_frost_return']
            record['upstream_frost_return']=upstream
            if 'moisture_recovery' in upstream:
                record['auxiliary_ventilation_electricity_kwh']+=upstream['moisture_recovery']['auxiliary_electricity_kwh']
            if 'liquid_loop' in upstream:
                record['auxiliary_ventilation_electricity_kwh']+=upstream['liquid_loop']['pump_auxiliary_electricity_kwh']
            if upstream['frost_limit_unmet']:
                actual['unresolved_requirements'].append('RCA_upstream_attained_exhaust_frost_limit_unmet')
        records[zid]=record;actuals[zid]=actual
    running=[r for r in records.values()if r['operation']=='active']
    for key in ('supply_temperature_c','supply_humidity_ratio_kg_kg'):
        if running and max(r[key]for r in running)-min(r[key]for r in running)>1e-10:
            raise ArithmeticError('Recirculated branches lost their one common attained supply state.')
    owner=next(z for z in c.zones if z.zone_id==g.equipment_owner_room_id)
    heat=math.fsum(r['served_heating_kwh']for r in records.values());cold=math.fsum(r['served_cooling_kwh']for r in records.values())
    water=math.fsum(moisture._density(owner.site_altitude_m,293.)*g.recirculation.actual_supply_flow_by_zone[z][k]*
        (r['supply_humidity_ratio_kg_kg']-r['cooling_request_details']['humidity_ratio_kg_kg'])for z,r in records.items()if r['operation']=='active')
    if heat>(owner.heating_coil.available_useful_capacity_kw[k]if owner.heating_coil else 0.)+1e-9 or cold>(owner.cooling_coil.available_useful_capacity_kw[k]if owner.cooling_coil else 0.)+1e-9 or water>(owner.humidifier.maximum_water_kg_h if owner.humidifier else 0.)+1e-9:
        raise ArithmeticError('A recirculated central physical capacity was duplicated across branches.')
    audit=dict(hour_of_year=k+1,physical_device_id=g.physical_device_id,common=state,
        served_heating_kwh=heat,served_cooling_kwh=cold,generated_humidifier_water_kg=water,
        common_supply_temperature_c=running[0]['supply_temperature_c']if running else None,
        common_supply_humidity_ratio_kg_kg=running[0]['supply_humidity_ratio_kg_kg']if running else None,
        one_physical_capacity_budget=True)
    return records,actuals,audit


def predict_branch(c,z,h,tair,q,extra,prev,k,rho,role,*,adjacent_air=None,central_stream=None,residual_control=None):
    from .penb_active_ahu_annual import cooling_hour,heating_hour
    boundary=moisture.ZoneHour(zone_id=z.zone_id,hour=k+1,source_basis=z.source_basis,
        air_volume_m3=z.air_volume_m3,site_altitude_m=z.site_altitude_m,air_temperature_c=tair,
        previous_humidity_ratio_kg_kg=prev,minimum_relative_humidity_percent=z.minimum_zone_rh_percent[k],
        maximum_relative_humidity_percent=z.maximum_zone_rh_percent[k],
        outdoor=moisture.OutdoorAir(temperature_c=h.temperature_c,relative_humidity_percent=c.outdoor_relative_humidity_percent[k],source_basis=c.humidity_climate_basis),
        mechanical_flow_m3_h=central_stream['fresh_by_zone'][z.zone_id],infiltration_and_other_outdoor_flow_m3_h=extra[k],adjacent_air=adjacent_air or [],
        internal_water_kg_h=z.internal_water_kg_h[k],material_absorption=(residual_control.material if residual_control else moisture.MaterialAbsorption(method='ISO52016-B20-default-zero',water_kg_h=0.)))
    need=moisture.zone_need(boundary);xe=need['outdoor_humidity_ratio_kg_kg'];r=z.recovery_operation_fraction[k]
    before_t=central_stream['before_t']
    before_x=central_stream['before_x']
    if before_x>moisture.humidity_ratio(before_t,100.,101325.)+1e-10:
        raise ValueError('The selected recovery outlet is supersaturated; a documented condensation/frost recovery stage is required before downstream reheating.')
    required_min=central_stream['required_min'];required_max=central_stream['required_max']
    if q[k]==0:
        actual=moisture.zone_actual(moisture.ActualZoneHour(boundary=boundary,treatment='unconditioned'),residual_control=residual_control)
        record=dict(hour_of_year=k+1,month=h.month,hour_ending=h.hour_ending,operation='off',
            supply_temperature_c=h.temperature_c,supply_humidity_ratio_kg_kg=xe,
            requested_heating_kwh=0.,served_heating_kwh=0.,requested_cooling_kwh=0.,served_cooling_kwh=0.,
            coil_useful_heat_by_service_kwh=dict(heating=0.,humidity=0.),coil_cooling_by_service_kwh=dict(cooling=0.,humidity=0.),
            coil_unallocated_reheat_kwh=0.,
            steam_electricity_kwh=0.,humidifier_pump_electricity_kwh=0.,unmet_heating_kwh=0.,unmet_cooling_kwh=0.,unmet_humidification_water_kg=0.,
            auxiliary_ventilation_electricity_kwh=z.auxiliary_electricity_kwh[k] if z.auxiliary_accounting=='additional_ventilation_electricity' else 0.,
            actual_zone=actual,purpose_allocation_accepted=True)
    else:
        if required_min is None or required_max is None or min(required_min,required_max)<0 or max(required_min,required_max)>.5:
            raise ValueError('Mechanical moisture request is outside physical single-stream range; provide another selected device/airflow method.')
        target=z.supply_target_temperature_c[k]-z.supply_fan_temperature_rise_k[k]
        cold=cooling_hour(z.cooling_coil,index=k,flow_m3_h=q[k],density_kg_m3=rho,before_c=before_t,before_x=before_x,
            ahu_target_c=target,maximum_supply_x=required_max)
        if z.cooling_coil is None:
            # No fictitious device: unmet moisture is visible in achieved zone state.
            cold['unmet_cooling_kwh']=0.
        xcooled=cold['humidity_ratio_kg_kg'];tcooled=cold['temperature_c'];mass=rho*q[k]
        water_need=mass*max(required_min-xcooled,0.) if z.humidifier is not None else 0.
        water_served=min(water_need,z.humidifier.maximum_water_kg_h) if z.humidifier is not None else 0.
        achieved_min=xcooled+water_served/mass
        delta_hu=water_served*moisture.AHU_EVAPORATION_KWH_KG/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K) if isinstance(z.humidifier,moisture.AdiabaticHumidifier) else 0.
        heater=heating_hour(z.heating_coil,index=k,flow_m3_h=q[k],density_kg_m3=rho,
            cooled_c=tcooled,humidity_temperature_drop_k=delta_hu,target_c=target,
            position=z.heating_coil_position or 'after_humidifier')
        heat_request=heater['requested_kwh'];heat=heater['served_kwh']
        before_humidity_t=tcooled+heat/(mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K) if z.heating_coil_position=='before_humidifier' else tcooled
        component_before=moisture.AirState(temperature_c=before_humidity_t if z.heating_coil_position=='before_humidifier' else before_t,
            humidity_ratio_kg_kg=xcooled if z.heating_coil_position=='before_humidifier' else before_x)
        ahu=moisture.AirTreatmentHour(zone_id=z.zone_id,hour=k+1,source_basis=z.source_basis,
            site_altitude_m=z.site_altitude_m,airflow_m3_h=q[k],flow_scope=z.flow_scope,
            before_cooling=component_before,
            cooling_outlet=None if z.heating_coil_position=='before_humidifier' else moisture.AirState(temperature_c=tcooled,humidity_ratio_kg_kg=xcooled),
            cooling_outlet_source=None if z.heating_coil_position=='before_humidifier' else z.source_basis,
            minimum_supply_humidity_ratio_kg_kg=achieved_min,humidifier=z.humidifier,
            heater_target_temperature_c=before_humidity_t-delta_hu if z.heating_coil_position=='before_humidifier' else max(target,tcooled-delta_hu),
            actual_heater_thermal_kwh=0. if z.heating_coil_position=='before_humidifier' else heat,heater_result_source=z.source_basis,
            supply_fan_temperature_rise_k=z.supply_fan_temperature_rise_k[k],fan_heat_result_source=z.fan_heat_basis,
            fan_heat_boundary='downstream_of_heater_not_in_upstream_states',fan_energy_accounting='separate_existing_ventilation_ledger',generator_energy=[])
        treated=moisture.air_treatment(ahu)
        supply_t=treated['final_supply_temperature_c'];supply_x=treated['final_supply_humidity_ratio_kg_kg']
        actual_input=moisture.ActualZoneHour(boundary=boundary,treatment='central',
            actual_mechanical_supply_humidity_ratio_kg_kg=supply_x,actual_device_source=z.source_basis,
            actual_recirculated_return=central_stream['return_ports'][z.zone_id])
        actual=moisture.zone_actual(actual_input,residual_control=residual_control)
        steam_electric=0.;steam_receipt=None
        if z.steam_generation is not None:
            steam_electric,steam_receipt=steam_generation(z,role,supply_x=supply_x,before_x=xcooled,total_flow=q[k])
        # Purpose is not inferred from the physical symbol Q_H. A
        # controlled-RH coil can require a subsequent external reheat;
        # until its end-use boundary is sourced, keep it unallocated.
        dehum_reheat_request=mass*moisture.AHU_AIR_CAPACITY_KWH_KG_K*max(min(before_t,target)-tcooled,0.)
        dehum_reheat_request=min(heat_request,dehum_reheat_request) if cold['dehumidification_kwh']>1e-12 else 0.
        delivered_ratio=heat/heat_request if heat_request else 0.
        dehum_reheat=dehum_reheat_request*delivered_ratio
        adiabatic_reheat=min(max(heat_request-dehum_reheat_request,0.),water_served*moisture.AHU_EVAPORATION_KWH_KG)*delivered_ratio
        humidity_reheat=(adiabatic_reheat if z.adiabatic_reheat_service=='humidity' else 0.)
        if z.dehumidification_reheat_service=='humidity':humidity_reheat+=dehum_reheat
        unallocated=dehum_reheat if z.dehumidification_reheat_service is None else 0.
        ordinary_heat=heat-humidity_reheat-unallocated
        if -1e-12<ordinary_heat<0:ordinary_heat=0. # binary subtraction of exact request partitions only
        if ordinary_heat<0:raise ValueError('Useful AHU heat was assigned to end uses more than once.')
        record=dict(hour_of_year=k+1,month=h.month,hour_ending=h.hour_ending,operation='active',
            supply_temperature_c=supply_t,supply_humidity_ratio_kg_kg=supply_x,
            before_coils_temperature_c=before_t,before_coils_humidity_ratio_kg_kg=before_x,
            requested_heating_kwh=heat_request,served_heating_kwh=heat,
            requested_cooling_kwh=cold['requested_total_kwh'],served_cooling_kwh=cold['total_coil_kwh'],
            coil_useful_heat_by_service_kwh=dict(heating=ordinary_heat,humidity=humidity_reheat),
            coil_unallocated_reheat_kwh=unallocated,
            coil_cooling_by_service_kwh=dict(cooling=cold['cooling_kwh'],humidity=cold['dehumidification_kwh']),
            steam_electricity_kwh=steam_electric,steam_generation_receipt=steam_receipt,
            humidifier_pump_electricity_kwh=treated['humidifier_auxiliary_electricity_kwh'],
            auxiliary_ventilation_electricity_kwh=z.auxiliary_electricity_kwh[k] if z.auxiliary_accounting=='additional_ventilation_electricity' else 0.,
            unmet_heating_kwh=max(heat_request-heat,0.),unmet_cooling_kwh=cold['unmet_cooling_kwh'],
            unmet_humidification_water_kg=water_need-water_served,actual_zone=actual,
            purpose_allocation_accepted=cold['purpose_allocation_accepted'],cooling_request_details=cold)
    return record,actual
