"""Full working assessment orchestration; verification is reported, never inferred."""
import copy
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from . import penb_mixed_boundary_area
from . import epb_building,epb_ground,penb_systems,penb_czech,penb_normative,penb_standards_review,penb_constructions,penb_ground_allocation,penb_reference_values,penb_shading,penb_capacity,penb_ground_basement,penb_internal_gains


def reference_value_audit(compiled,configuration):
    from . import penb_reference_calculation as refs
    if configuration.reference_selection_policy=='source_checked_geometry':
        selections=refs.geometry_selections(compiled,configuration,
            boundary_contexts=configuration.reference_boundary_contexts)
        return refs.audit_selections(compiled,configuration,selections)
    return refs.audit_selections(compiled,configuration)


def reference(compiled,configuration):
    """Backward-compatible classification reference plus its explicit audit."""
    from . import penb_reference_calculation as refs
    row=refs.build_reference(compiled,configuration,purpose='classification',
        requirement_regime='nzeb_2022',selection_policy=configuration.reference_selection_policy,
        boundary_contexts=configuration.reference_boundary_contexts)
    compiled.update({key:row['audit'][key] for key in refs.AUDIT_KEYS})
    return row['case'],row['limits']


def reference_plan(compiled,configuration):
    """Resolve legal purpose before constructing or running either reference.

    A declared diagnostic reference without a legal route is retained as
    such. A declared legal route cannot be weakened by a different fR or
    by substituting the sum of room floor areas for the explicit EVP.
    """
    from . import penb_requirements
    route=configuration.requirement_route
    if route is None:
        return dict(requirement_applicable=configuration.requirement_reference_regime is not None,
            requirement_regime=configuration.requirement_reference_regime or 'nzeb_2022',
            evaluation='diagnostic_only_no_legal_route',can_issue=False)
    contract=penb_requirements.reference_contract(route,requested_regime=configuration.requirement_reference_regime)
    if route.change is not None:
        if configuration.document_data is None:
            raise ValueError('Změna budovy vyžaduje explicitní energeticky vztažnou plochu document_data; plocha místností ji nenahrazuje.')
        actual_area=compiled['energy_reference_area_m2']
        scope_area=route.change.resulting_energy_reference_area_m2
        if not math.isclose(actual_area,scope_area,rel_tol=1e-10,abs_tol=1e-8):
            raise ValueError('Výsledná energeticky vztažná plocha změny neodpovídá hodnocené budově.')
    if configuration.requirement_exemption_scope is not None:
        from . import penb_requirement_context
        contract=dict(contract,statutory_requirement_exemption=penb_requirement_context.exemption(configuration),
            statutory_requirements_applicable=False,requirement_computation_is_diagnostic=True)
    return contract


def retrofit(compiled,configuration):
    raw=compiled['actual'].model_dump(mode='json');lookup={e['id']:e for e in compiled['envelope']}
    for z in raw['zones']:
        for surface in z['surfaces']:
            e=lookup[surface['id']]
            if e.get('construction_kind',e['construction'])=='wall' and e['boundary']=='Outdoors':surface['resistance_m2k_w']+=configuration.retrofit_wall_insulation_mm/1000/configuration.retrofit_lambda_w_mk
    raw['name']+=' · zateplení a účinnější zdroj'
    return epb_building.Building.model_validate(raw)


def coupled_systems(case,services,configuration,*,is_reference=False,reference_purpose=None,progress=None):
    if is_reference:
        from .penb_project_adapter import reference_service_flows
        services=reference_service_flows(services)
    if getattr(configuration,'heating_emissions_by_zone',None) is not None:
        from . import penb_emission_network
        return penb_emission_network.coupled_systems(case,services,configuration,
            legacy_calculator=_coupled_systems_legacy,recoverable_case=recoverable_case,
            recovery_audit=recovery_audit,is_reference=is_reference,reference_purpose=reference_purpose,progress=progress)
    if getattr(configuration,'heating_emission',None) is not None:
        from . import penb_emission_main
        return penb_emission_main.coupled_systems(case,services,configuration,
            legacy_calculator=_coupled_systems_legacy,recoverable_case=recoverable_case,
            recovery_audit=recovery_audit,is_reference=is_reference,
            reference_purpose=reference_purpose,progress=progress)
    return _coupled_systems_legacy(case,services,configuration,is_reference=is_reference,
        reference_purpose=reference_purpose,progress=progress)


def recoverable_case(original,gains,configuration):
    """Preserve the original same-hour recoverable-heat mixture operator."""
    if any(z.ground_source_packages is not None for z in original.zones):
        if set(gains)!={z.id for z in original.zones} or any(float(value)!=0. for values in gains.values() for value in values):
            raise ValueError('Source-owned ground packages do not yet support nonzero system-to-room recovery feedback; rebuild and independently verify that composition instead of rebinding its source hash.')
        return original
    raw=original.model_dump(mode='json')
    for z in raw['zones']:
        for n,h in enumerate(z['hours']):
            recovered=float(gains[z['id']][(n-744)%8760])*1000
            if configuration.pv.thermal_preheater is not None and recovered<0:
                from .penb_thermal_store_acceptance import signed_gain_fraction
                h['internal_convective_fraction']=signed_gain_fraction(h['internal_gains_w'],
                    h['internal_convective_fraction'],recovered,z['internal_convective_fraction'])
            elif h['internal_convective_fraction'] is not None:
                h['internal_convective_fraction']=penb_internal_gains.with_recoverable(
                    h['internal_gains_w'],h['internal_convective_fraction'],recovered)
            h['internal_gains_w']+=recovered
    return epb_building.Building.model_validate(raw)


def recovery_audit(original,current,gains):
    return {z.id:dict(method=penb_internal_gains.METHOD,
        recoverable_convective_fraction=.4 if any(h.internal_convective_fraction is not None for h in original.zones[i].hours) else z.internal_convective_fraction,
        explicit_base_mix=any(h.internal_convective_fraction is not None for h in original.zones[i].hours),
        annual_added_recoverable_heat_kwh=float(gains[z.id].sum()),
        annual_final_convective_heat_kwh=math.fsum(h.internal_gains_w*(
            z.internal_convective_fraction if h.internal_convective_fraction is None else h.internal_convective_fraction)
            for h in z.hours[744:])/1000,
        annual_final_radiant_heat_kwh=math.fsum(h.internal_gains_w*(1-(
            z.internal_convective_fraction if h.internal_convective_fraction is None else h.internal_convective_fraction))
            for h in z.hours[744:])/1000,
        physical_hourly_input_contains_final_mixture=True,
        recoverable_heat_amount_and_iteration_unchanged=True,
        full_normative_validation=False) for i,z in enumerate(current.zones)}


def _coupled_systems_legacy(case,services,configuration,*,is_reference=False,reference_purpose=None,progress=None):
    from . import penb_cold_store_floor,penb_refrigerated_envelope
    floors=tuple(spec.protected_floor.element_id for spec in penb_refrigerated_envelope.zones(configuration).values()
                 if spec.protected_floor is not None)
    role=reference_purpose if is_reference else 'actual'
    if floors and role is None:
        raise ValueError('Hodinová bilance ochrany podlahy potřebuje výslovnou referenční roli.')
    if floors and not is_reference and configuration.pv.thermal_preheater is not None:
        raise ValueError('Souběh ochrany podlahy s elektrickým předehřevem z FVE vyžaduje společnou přejímku účtování.')
    original=case;gains={z.id:np.zeros(8760) for z in case.zones}
    for iteration in range(14):
        if progress:progress(iteration)
        current=recoverable_case(original,gains,configuration)
        if floors:
            thermal=epb_building.calculate(current,include_hourly=True,boundary_conduction_surface_ids=floors)
            book=penb_cold_store_floor.electrical_book(configuration,current,thermal,role)
            role_services=dict(services,cold_store_floor_power=book)
        else:
            thermal=epb_building.calculate(current,include_hourly=True)
            role_services=services
        systems=penb_systems.calculate(thermal,role_services,configuration,reference=is_reference,reference_purpose=reference_purpose)
        next_gains={z:np.array(systems['recoverable_zone_kwh'][z]) for z in gains}
        error=max(float(np.max(abs(next_gains[z]-gains[z]))) for z in gains)
        if error<1e-6:
            mix_audit=recovery_audit(original,current,gains)
            return dict(thermal=thermal,systems=systems,physical_input=current,
                internal_gain_recovery_audit=mix_audit,
                applied_recoveries_kwh={z:values.tolist() for z,values in gains.items()},
                recoverable_loss_iterations=iteration+1,maximum_recoverable_iteration_difference_kwh=error)
        gains=next_gains
    raise ArithmeticError('Vazba vratných ztrát soustav se neustálila; výsledný dokument se nesmí vydávat za uzavřený výpočet.')


def envelope_indicator(compiled,case,*,reference_u=None,configuration=None,reference_bridge_delta_u=None,reference_purpose=None):
    from . import penb_ground_characterization,penb_ground_numerical_domain
    if configuration is not None and configuration.envelope_design is not None:
        return explicit_envelope_indicator(compiled,case,configuration,reference_u=reference_u,
            reference_bridge_delta_u=reference_bridge_delta_u,reference_purpose=reference_purpose)
    by_zone={z.id:z for z in case.zones};surface_by_id={s.id:s for z in case.zones for s in z.surfaces}
    h=0.;a=0.;parts=[]
    for e in compiled['envelope']:
        z=by_zone[e['zone_id']];s=surface_by_id[e['id']]
        if z.heating_capacity_w<=0:continue
        films=.17 if s.kind=='window' else 1/(s.hci_w_m2k+s.hri_w_m2k)+1/24.14
        u=reference_u[e['id']] if reference_u else 1/(s.resistance_m2k_w+films)
        if 'projected_skylight' in e:
            e=dict(e,area_m2=e['projected_skylight']['heat_transfer_area_m2'],
                system_boundary_area_m2=e['projected_skylight']['projected_area_m2'])
            if reference_u is None:u=e['u_w_m2k']
        normative_ground=e['boundary']=='Ground' and isinstance(z.ground,(epb_ground.ISOSlab,penb_ground_allocation.AllocatedSlab,penb_ground_basement.Basement,penb_ground_numerical_domain.Domain))
        characterization=None
        if normative_ground:
            characterization=penb_ground_characterization.element(z.ground,s.ground_role,face_id=s.id)
            u=characterization['u_ground_w_m2k']
        b=0 if e['boundary']=='Adiabatic' else .5 if e['boundary']=='Ground' and not normative_ground else 1
        unheated_characterization=None
        if e['boundary']=='ExternalUnconditioned':
            from .penb_unconditioned_main import characterization as neighbour_characterization
            unheated_characterization=neighbour_characterization(case,configuration.external_unconditioned_neighbours,e['external_unconditioned_id'])
            b=unheated_characterization['reduction_b'];u=reference_u[e['id']] if reference_u else e['u_w_m2k']
        if b:
            h+=e['area_m2']*u*b;a+=e.get('system_boundary_area_m2',e['area_m2'])
        parts.append(dict(**e,u_assessed_w_m2k=u,reduction_b=b,
            **({'unconditioned_characterization':unheated_characterization} if unheated_characterization is not None else {}),
            **({'ground_characterization_audit':characterization['characterization_audit']} if characterization is not None else {}),
            **({'reference_construction_u_w_m2k':reference_u[e['id']]} if reference_u is not None else {})))
    if a<=0:raise ValueError('Chybí ochlazovaná plocha hodnocených zón.')
    bridges=sum(z.thermal_bridges_w_k for z in case.zones if z.heating_capacity_w>0)
    if configuration is not None and configuration.external_unconditioned_neighbours is not None:
        from .penb_unconditioned_main import characterization as neighbour_characterization
        heated={z.id for z in case.zones if z.heating_capacity_w>0}
        bridges+=sum(sum(g for zid,g in item.junction_conductance_w_k.items() if zid in heated)*
            neighbour_characterization(case,configuration.external_unconditioned_neighbours,item.id)['reduction_b'] for item in case.external_unconditioned)
    result=dict(mean_u_w_m2k=(h+bridges)/a,area_m2=a,htr_w_k=h+bridges,elements=parts,
        scope=('Whole uniform slab or its Annex E rooms use explicit ISO13370 equivalent U at b=1; unheated-zone envelope and complete Czech classification still need verification' if any(isinstance(z.ground,(epb_ground.ISOSlab,penb_ground_allocation.AllocatedSlab,penb_ground_basement.Basement,penb_ground_numerical_domain.Domain)) for z in case.zones) else
            'Working outer-boundary indicator; ground b=0.5 and unheated-zone envelope need normative review'))
    if reference_u is None and configuration is not None and configuration.detailed_thermal_bridges is not None:
        result.update(thermal_bridge_delta_u=bridges/a,thermal_bridges_w_k=bridges,
            htr_constructions_w_k=h,thermal_bridge_method='source-bound-exterior-psi-chi-inventory',
            delta_U_is_equivalent_for_reporting_only=True)
    return result


def _deksoft_uem_buffer_bridges(case,design,role,comparison,delta_u):
    """Use the same interface bridges in the buffer balance and in b·Htr."""
    balances=design.unconditioned_balance_by_role or {}
    spec=balances.get(role)
    if not comparison or spec is None or delta_u is None:
        return design,{}
    from .penb_envelope import UnconditionedDesignLink
    areas={}
    for p in case.partitions:
        pair=tuple(sorted((p.zone_a,p.zone_b)))
        if set(pair)&comparison.keys() and set(pair)&spec.rooms.keys():
            areas[pair]=areas.get(pair,0.)+p.area_m2
    if not areas:
        return design,{}
    links={tuple(sorted((link.zone_a,link.zone_b))):link for link in spec.links}
    physical_links={tuple(sorted((link.zone_a,link.zone_b)))
        for link in [*case.air_links,*case.thermal_links,*(case.operative_bridge_links or [])] if link.zone_b is not None}
    if (areas.keys() & physical_links) - links.keys():
        raise ValueError('Hodinová vazba nevytápěné zóny potřebuje vlastní návrhovou hodnotu přenosu.')
    extra=[UnconditionedDesignLink(zone_a=a,zone_b=b,bridges_w_k=area*delta_u,ventilation_w_k=0.)
        for (a,b),area in areas.items() if (a,b) not in links and delta_u>0]
    if extra:
        design=design.model_copy(update={'unconditioned_balance_by_role':{
            **balances,role:spec.model_copy(update={'links':[*spec.links,*extra]})}})
    return design,{pair:(links[pair].bridges_w_k/area if pair in links else delta_u)
        for pair,area in areas.items()}


def explicit_envelope_indicator(compiled,case,configuration,*,reference_u=None,reference_bridge_delta_u=None,reference_purpose=None):
    from . import penb_envelope,penb_ground_characterization,penb_ground_numerical_domain,penb_refrigerated_envelope
    from .penb_reference_calculation import _conditioned,unconditioned_zones
    design=configuration.envelope_design
    protected_floors=compiled.get('cold_store_floor_audit',{})
    zones={z.id:z for z in case.zones}
    refrigerated=penb_refrigerated_envelope.zones(configuration)
    if refrigerated and 'refrigerated_envelope_audit' not in compiled:
        raise ValueError('Chybí ověřené podklady ČSN 14 8102 pro obálku chladírny nebo mrazírny.')
    # Act 406/2000 § 2(1)(p),(r),(x) places ordinary space cooling within
    # the conditioned building boundary, even without a heating system.
    conditioned={z.id for z in case.zones if _conditioned(z)}
    for z in case.zones:
        if (z.id in conditioned and z.heating_capacity_w<=0 and z.id not in refrigerated
                and design.zone_temperatures_c.get(z.id,design.outdoor_temperature_c)<=design.outdoor_temperature_c):
            raise ValueError(f'{z.id}: běžně chlazená zóna vyžaduje doloženou vnitřní návrhovou teplotu nad zimním venkem.')
    role='actual' if reference_u is None else reference_purpose
    table_rooms=design.unconditioned_na4_by_zone or {}
    if design.unconditioned_balance_by_role is not None or table_rooms:
        _,unconditioned=unconditioned_zones(case,compiled.get('quantities',()))
        role_balance=(design.unconditioned_balance_by_role or {}).get(role)
        if role_balance is not None and set(role_balance.rooms)-unconditioned:
            raise ValueError('Bilanční návrhová teplota patří pouze doloženým nevytápěným prostorům.')
        if set(table_rooms)-unconditioned:
            raise ValueError('Návrhová teplota NA.4 patří pouze doloženým nevytápěným prostorům.')
    table_temperatures={zid:spec.temperature(design.outdoor_temperature_c) for zid,spec in table_rooms.items()}
    comparison=penb_refrigerated_envelope.uem_comparison(configuration)
    delta=(.7*.02 if reference_bridge_delta_u is None else reference_bridge_delta_u) if reference_u is not None else configuration.thermal_bridge_delta_u
    detailed=(math.fsum(z.thermal_bridges_w_k for z in case.zones if z.id in conditioned)
        if reference_u is None and configuration.detailed_thermal_bridges is not None else None)
    numerical_bridges=compiled.get('coupled_thermal_bridge_inventory')
    uem_design=design
    if comparison:
        uem_design=design.model_copy(update={'zone_temperatures_c': {
            **design.zone_temperatures_c, **{zid: row['uem_indoor_c'] for zid,row in comparison.items()}}})
    uem_design,comparison_bridges=_deksoft_uem_buffer_bridges(case,uem_design,role,comparison,
        delta if detailed is None else None)
    vendor_design_zones = {zid for zid, selection in comparison.items() if selection['method']=='deksoft_design_c'}
    cold_zone_ids = {zid for zid in refrigerated.keys()-vendor_design_zones
        if uem_design.zone_temperatures_c[zid] <= design.outdoor_temperature_c}
    temps,balance_audit=penb_envelope.resolve_design_temperatures(case,uem_design,conditioned,role,
        tabular_temperatures=table_temperatures,cold_zone_ids=cold_zone_ids,refrigerated_ids=refrigerated.keys())
    if set(temps)!=set(zones):raise ValueError('Návrhové teploty nesouhlasí s aktuální geometrií obálky.')
    design_balance=balance_audit or {}
    cold_buffers=design_balance.get('cold_buffer_reductions',{})
    cold_fixed=design_balance.get('cold_fixed_neighbour_responses',{})
    conditioned_ground=design_balance.get('conditioned_ground_by_face',{})
    if cold_fixed:
        adjacent_to_freezer={zid for p in case.partitions for a,zid in ((p.zone_a,p.zone_b),(p.zone_b,p.zone_a))
            if a in cold_zone_ids}
        reached_by_buffer={zid for row in cold_buffers.values() for zid in row['fixed_boundary_temperature_response_by_zone']}
        if cold_fixed.keys()-(adjacent_to_freezer|reached_by_buffer):
            raise ValueError('Doložená odezva pevného souseda musí být součástí hranice nebo návrhové sítě mrazírny.')
    elements=[]
    for e in compiled['envelope']:
        z=zones[e['zone_id']]
        if z.id not in conditioned:continue
        s=next(s for s in z.surfaces if s.id==e['id'])
        films=.17 if s.kind=='window' else 1/(s.hci_w_m2k+s.hri_w_m2k)+1/24.14
        u=reference_u[e['id']] if reference_u else 1/(s.resistance_m2k_w+films)
        if 'projected_skylight' in e:
            e=dict(e,area_m2=e['projected_skylight']['heat_transfer_area_m2'],
                system_boundary_area_m2=e['projected_skylight']['projected_area_m2'])
            if reference_u is None:u=e['u_w_m2k']
        b=0. if e['boundary']=='Adiabatic' else 1.
        minimum=0.;characterization=None
        unheated_characterization=None
        if e['boundary']=='ExternalUnconditioned':
            from .penb_unconditioned_main import characterization as neighbour_characterization
            unheated_characterization=neighbour_characterization(case,configuration.external_unconditioned_neighbours,e['external_unconditioned_id'])
            b=unheated_characterization['reduction_b'];u=reference_u[e['id']] if reference_u else e['u_w_m2k']
        if e['boundary']=='Ground':
            if e['id'] in protected_floors:
                role='actual' if reference_u is None else reference_purpose
                characterization=protected_floors[e['id']]['roles'].get(role,{}).get('passive_ground')
                if characterization is None:
                    raise ValueError('Obálkový Uem vyžaduje doloženou celou pasivní podlahu a odpovídající výpočtovou roli.')
            elif not isinstance(z.ground,(epb_ground.ISOSlab,penb_ground_allocation.AllocatedSlab,penb_ground_basement.Basement,penb_ground_numerical_domain.Domain)):
                raise ValueError('Výslovná obálka vyžaduje pro styk se zeminou doložený model ISO13370, nikoli pevnou redukci 0,5.')
            else:
                characterization=penb_ground_characterization.element(z.ground,s.ground_role,face_id=s.id)
            u=characterization['u_ground_w_m2k']
            if e['id'] in conditioned_ground:
                coupled_face=conditioned_ground[e['id']]
                direct_h=e['area_m2']*u
                u=(direct_h+coupled_face['htr_via_buffers_w_k'])/e['area_m2']
                characterization['characterization_audit'].update(coupled_ground_face=dict(
                    coupled_face,direct_htr_w_k=direct_h,combined_htr_before_reference_minimum_w_k=e['area_m2']*u))
            ground_design_c=design.zone_temperatures_c.get(z.id,temps[z.id])
            if reference_u is not None and s.ground_role!='wall' and ground_design_c>5 and e.get('physical_boundary_category')!='ceiling_above_unheated_basement':
                if ground_design_c<=design.outdoor_temperature_c:raise ValueError('Nelze stanovit minimální referenční tok do zeminy.')
                minimum=e['area_m2']*reference_u[e['id']]*(ground_design_c-5)/(ground_design_c-design.outdoor_temperature_c)
        elements.append(dict(e,u_assessed_w_m2k=u,reduction_b=b,minimum_reference_ground_h_w_k=minimum,
            **({'unconditioned_characterization':unheated_characterization} if unheated_characterization is not None else {}),
            **({'ground_characterization_audit':characterization['characterization_audit']} if characterization is not None else {}),
            **({'reference_construction_u_w_m2k':reference_u[e['id']]} if reference_u is not None else {})))
    partition_meta={e['id']:e for e in compiled.get('reference_elements',()) if e['boundary']=='Internal'}
    for p in case.partitions:
        za,zb=zones[p.zone_a],zones[p.zone_b]
        inside_pair=(za.id in conditioned,zb.id in conditioned)
        if sum(inside_pair)!=1:continue
        inside,adjacent=(za,zb) if inside_pair[0] else (zb,za)
        if adjacent.id in table_rooms and (inside.id in refrigerated or inside.heating_capacity_w<=0):
            raise ValueError('Tabulku NA.4 nelze použít k redukci prostupu z čistě chlazené zóny nebo chladírny.')
        # Match the construction U used to form this partition's resistance.
        # The hourly nodal films still act on the two real interior faces.
        u=penb_envelope.partition_transmittance(p)
        reference_partition_u=reference_u.get(p.id) if reference_u is not None else None
        if reference_partition_u is not None and not math.isclose(u,reference_partition_u,rel_tol=1e-10):
            raise ValueError('Referenční U konstrukce k nevytápěné zóně nesouhlasí s odporem výpočtové příčky.')
        construction=compiled['partition_constructions'][p.id]
        meta=partition_meta[p.id]
        response=cold_buffers.get(adjacent.id) or cold_fixed.get(adjacent.id)
        cold_audit=None
        comparison_zero_area=False
        if inside.id in vendor_design_zones:
            difference=temps[inside.id]-design.outdoor_temperature_c
            comparison_zero_area=difference==0.
            b=0. if comparison_zero_area else max(0.,(temps[inside.id]-temps[adjacent.id])/difference)
        elif response is not None:
            b=response['reduction_b']
            design_flow=p.area_m2*u*(temps[inside.id]-temps[adjacent.id])
            design_b=response.get('design_outdoor_response_b',b)
            outdoor_flow=p.area_m2*u*design_b*(temps[inside.id]-design.outdoor_temperature_c)
            gain_flow=-p.area_m2*u*response.get('direct_gain_temperature_shift_k',0.)
            ground_flow=p.area_m2*u*math.fsum(weight*(temps[inside.id]-response['design_ground_temperatures_c'][member])
                for member,weight in response.get('ground_temperature_response_by_zone',{}).items())
            cold_audit=dict(method=response.get('method','sourced-steady-outdoor-temperature-response'),
                design_outdoor_response_b=design_b,
                signed_design_construction_flow_w=design_flow, signed_outdoor_part_w=outdoor_flow,
                signed_direct_gain_part_w=gain_flow, signed_other_boundary_part_w=design_flow-outdoor_flow-gain_flow-ground_flow)
            if inside.id in cold_zone_ids:
                cold_audit['design_indoor_minus_outdoor_k'] = temps[inside.id] - design.outdoor_temperature_c
            if 'characterization_grounded_buffer_b' in response:
                ground_h=p.area_m2*u*response['characterization_grounded_buffer_b']
                cold_audit.update(signed_ground_part_w=ground_flow, ground_htr_via_buffer_w_k=ground_h,
                    soil_only_htr_via_buffer_w_k=p.area_m2*u*response['characterization_ground_only_b'],
                    other_htr_via_buffer_w_k=p.area_m2*u*b-ground_h)
        elif inside.id in cold_zone_ids:
            raise ValueError(f'{inside.id} → {adjacent.id}: Uem mrazírny při teplotě nejvýše jako venku '
                'vyžaduje doloženou návrhovou bilanci nebo dva návrhové stavy pro stanovení odezvy souseda. '
                'Po doplnění lze připravit pracovní výpočet. Vystavení PENB u této kombinace zatím nepodporujeme.')
        else:
            b = penb_envelope.reduction(temps[inside.id], temps[adjacent.id], design.outdoor_temperature_c)
        bridge_u=comparison_bridges.get(tuple(sorted((p.zone_a,p.zone_b))))
        if comparison_zero_area and bridge_u is None:
            bridge_u=0.
        elements.append(dict(id=p.id,zone_id=inside.id,adjacent_zone_id=adjacent.id,boundary='UnheatedZone',
            construction=construction,construction_kind=meta['element_kind'],source_ids=meta['source_ids'],
            area_m2=p.area_m2,u_assessed_w_m2k=u,reduction_b=b,minimum_reference_ground_h_w_k=0.,
            **(dict(deksoft_keep_zero_conductance_area=True) if comparison_zero_area else {}),
            **(dict(comparison_bridge_conductance_w_k=p.area_m2*bridge_u,
                    bridge_htr_w_k=p.area_m2*bridge_u*b) if bridge_u is not None else {}),
            **(dict(cold_envelope_response=cold_audit) if cold_audit is not None else {}),
            **(dict(reference_construction_u_w_m2k=reference_partition_u) if reference_partition_u is not None else {})))
    if configuration.external_unconditioned_neighbours is not None:
        from .penb_unconditioned_main import characterization as neighbour_characterization
        outside_rows=[e for e in elements if e['boundary']!='ExternalUnconditioned' and e['reduction_b']>0]
        outer=detailed if detailed is not None else penb_envelope.area_bridge_conductance(outside_rows,delta)
        adjacent=math.fsum(math.fsum(g for zid,g in item.junction_conductance_w_k.items() if zid in conditioned)*
            neighbour_characterization(case,configuration.external_unconditioned_neighbours,item.id)['reduction_b'] for item in case.external_unconditioned)
        detailed=outer+adjacent;delta=0.
    coupled_paths = []
    if numerical_bridges is not None and reference_u is None:
        detail_by_link = {link_id:identifier for identifier, detail in numerical_bridges['details'].items()
                          for link_id in detail['link_ids']}
        links = case.operative_bridge_links or []
        if {link.id for link in links} != detail_by_link.keys():
            raise ValueError('Uem vyžaduje úplný použitý soupis numerických tepelných vazeb.')
        for link in links:
            h = link.incremental_conductance_w_k
            to_c = design.outdoor_temperature_c if link.zone_b is None else temps[link.zone_b]
            coupled_paths.append(dict(link_id=link.id, detail_id=detail_by_link[link.id], zone_a=link.zone_a,
                zone_b=link.zone_b, incremental_conductance_w_k=h,
                design_heat_from_a_w=h*(temps[link.zone_a]-to_c),
                envelope_conductance_w_k=h if link.zone_b is None else 0.))
        detailed = math.fsum([detailed or 0., *(path['envelope_conductance_w_k'] for path in coupled_paths)])
    result=penb_envelope.aggregate(elements,delta,detailed_bridge_conductance_w_k=detailed)
    if coupled_paths:
        result.update(thermal_bridge_method='source-bound-coupled-psi-chi-inventory',
            coupled_thermal_bridge_paths=coupled_paths)
    result['design_conditions']=design.model_dump(mode='json')
    if comparison:
        result['refrigerated_uem_comparison']=comparison
    if balance_audit is not None:result['unconditioned_design_balance']=balance_audit
    if table_rooms:
        result['unconditioned_design_tabular']=dict(role=role,temperatures_c=table_temperatures,
            source_locator='ČSN EN 12831-1:2018, NA.3, tabulka NA.4',
            rooms={zid:spec.model_dump(mode='json') for zid,spec in table_rooms.items()})
    if reference_u is None:
        omissions=compiled.get('actual_thermal_bridge_inventory',{}).get('omission_audit')
        if omissions is not None:
            result['thermal_bridge_omission_audit']=omissions
    return result


def prepare_shared_ground_envelopes(compiled,configuration,references):
    """Validate role-bound shared ground inputs before launching any annual solve."""
    design=configuration.envelope_design
    if design is None or not any(balance.coupled_ground_domains
            for balance in (design.unconditioned_balance_by_role or {}).values()):
        return {}
    envelopes={'actual':envelope_indicator(compiled,compiled['actual'],configuration=configuration)}
    for purpose,reference in references.items():
        if reference is not None:
            envelopes[purpose]=envelope_indicator(compiled,reference['case'],reference_u=reference['limits'],
                configuration=configuration,reference_purpose=purpose,
                reference_bridge_delta_u=reference['audit']['parameters']['thermal_bridge_delta_u_w_m2k'])
    return envelopes


def classification(actual,reference,area_m2,*,reference_primary,mean_u_actual,mean_u_reference):
    values=dict(nonrenewable_primary=(actual['annual_nonrenewable_primary_kwh'],reference_primary),
        delivered=(actual['annual_delivered_kwh'],reference['annual_delivered_kwh']),
        mean_u=(mean_u_actual,mean_u_reference))
    map_uses=dict(heating='heating_cooling',cooling='heating_cooling',dhw='dhw_humidity',humidity='dhw_humidity',lighting='lighting_ventilation',ventilation='lighting_ventilation')
    result={}
    for k,(v,r) in values.items():
        result[k]=dict(actual=v if k=='mean_u' else v/area_m2,reference=r if k=='mean_u' else r/area_m2,
            **penb_normative.classify(k,max(0,v),r),provisional=True)
    for use,group in map_uses.items():
        v,r=actual['end_uses'][use],reference['end_uses'][use]
        if use=='cooling':
            nonres=[key for key,z in actual['zones'].items() if not z['residential']]
            if not nonres:
                result[use]=dict(actual=v/area_m2,reference=r/area_m2,energy_class=None,ratio=None,provisional=True,
                    reason='§9(7): Budova obsahuje pouze obytné zóny; třída chlazení se neurčuje.')
                continue
            v=sum(actual['zones'][key]['cooling_kwh'] for key in nonres)
            r=sum(reference['zones'][key]['cooling_kwh'] for key in nonres)
        result[use]=dict(actual=v/area_m2,reference=r/area_m2,**penb_normative.classify(group,v,r),provisional=True)
    return result


def verification_gaps(configuration,compiled,*,system_cases=None,reference_capacity_acceptance=None,
                      source_document=None):
    """Implementation gaps never masquerade as unavailable building documents."""
    review=compiled.get('input_review') or {}
    features=review.get('features',{})
    envelope=compiled.get('envelope')
    ground=any(e['boundary']=='Ground' for e in envelope) if envelope is not None else features.get('ground') is not False
    explicit_ground=bool(configuration.ground_slabs or configuration.ground_assemblies or configuration.ground_basements)
    windows=any(e.get('construction_kind',e['construction'])=='window' for e in envelope) if envelope is not None else True
    gaps=[
        ('norms','Úplnou shodu s českými normami nelze potvrdit, protože i přes ověřený čtecí přístup zbývá kontrola všech potřebných postupů a národních voleb.'),
        ('reference_u',('Přiřazení referenčních U není plně normově uzavřené, protože nový zdrojově ověřený výběr běžných konstrukcí ještě nepokrývá všechny zvláštní hranice a české volby celého objektu.' if configuration.reference_selections else 'Přiřazení referenčních U včetně konstrukcí pod nevytápěnou půdou není doloženo pro jednotlivé hranice, protože nebyl použit úplný výběr reference_selections podle skutečné geometrie.')),
        ('thermal','Úplnou tepelnou metodu nelze potvrdit, protože simultánní příčky a promíchávání nenahrazují zpožděnou pevnou vazbu přílohy D; povinné výkazy šesti venkovních jednozónových případů samy neověřují tyto další větve.'),
        ('capacity','Agregovaná vnitřní kapacita C_R se nesmí přepočítat škálováním hmoty obálky; úplné použití kapacit a jejich vazeb pro příslušnou českou referenci dosud nemá nezávislou přejímku.'),
        ('systems','Úplný normový výpočet soustav nelze potvrdit, protože ani společná alokace doby vytápění a TV, dílčí kotel a výslovné rozvody nenahrazují finální metody všech zařízení, akumulace, regulace a české volby.'),
        ('lighting',('Hodinové osvětlení odděluje údržbu, obsazenost a deficit lx, ale jeho úplná geometrie denního světla, clony a česká referenční přejímka dosud nejsou ověřené.' if any(z.lighting_hourly is not None for z in configuration.zones.values()) else 'Osvětlení dosud používá pracovní konstantní násobitel, protože zadání neobsahuje explicitní hodinovou větev údržby, obsazenosti a denního světla.')),
        ('document','Protokol má měsíční bilance zón, diagnostické rozdělení hodin provozu a explicitní posouzení dvou režimů požadavků, ale využitelné zisky části E a úplnost závazné grafické části ještě nejsou ověřené.'),
        ('enex','Skutečné nahrání do portálu ENEX je odložené TODO, protože nemáme přístup; místní XML, jeho úplnost, XSD a číselníky jsou aktivní práce.'),
        ('alternatives',('Úplné posouzení alternativ zůstává k odbornému ověření, protože předaná strukturovaná posouzení sama nepotvrzují normovou správnost podkladových energetických výpočtů a jejich proveditelnost.' if configuration.alternative_assessments else 'Posouzení alternativ není doložené, protože nebyla předána technická a ekonomická posouzení jednotlivých druhů systémů a automatické výzkumné scénáře je nenahrazují.'))]
    if ground:
        gaps.extend([
            ('ground',('Úplný styk se zeminou nelze potvrdit, protože vedle celé desky a dílčí alokace místností zbývají nenulová vnitřní roční amplituda, nehomogenní desky, suterény, okrajová izolace a úplné české volby.' if explicit_ground else
                'Normový styk se zeminou nelze potvrdit, protože bez výslovného modelu desky používá pracovní cesta harmonickou teplotu a jednorozměrný odpor místo vazby ISO 13370.')),
            ('uem',('Průměrný součinitel prostupu není plně ověřený, protože ani ekvivalentní U celé desky nebo jejích místností nenahrazuje úplnou českou kontrolu hranic nevytápěných zón a referenční budovy.' if explicit_ground else
                'Průměrný součinitel prostupu není plně ověřený, protože engine pro nepřiřazenou zeminu dosud používá pracovní redukční činitel místo obecné normové vazby.'))])
    if windows:
        gaps.append(('reference_shading',('Úplnou shodu referenčního stínění nelze potvrdit, protože i po zapojení zdrojově ověřené ruční hystereze zbývá nezávislé ověření přiřazení všech orientací a celkové solární optiky.' if configuration.reference_blind_control=='iso52016_manual' else 'Referenční aktivní stínění není zapojené, protože zadání výslovně používá starší nekontrolovaný režim.')))
    if configuration.envelope_design is not None:
        gaps=[(key,('Úplné české Uem nelze potvrdit, protože nová bilance výslovných návrhových hranic, příček k nevytápěným zónám a minima zeminy ještě vyžaduje nezávislé ověření národního vymezení a původu teplot.')) if key=='uem' else (key,reason) for key,reason in gaps]
    if configuration.zone_coupling=='uncoupled_iso52016':
        gaps=[(key,'Úplnou tepelnou metodu nelze potvrdit, protože nepropojená větev ještě neuzavírá české volby zónování a všechny příslušné okrajové podmínky; odchylky od původních tabulek ISO se vykazují samostatně bez vymyšlené číselné přejímací tolerance.') if key=='thermal' else (key,reason) for key,reason in gaps]
    if configuration.directed_airflow is not None:
        gaps=[(key,'Jednosměrná vzduchová síť má uzavřenou hmotovou a energetickou bilanci, ale propojení pevných příček zůstává alternativním současným řešením; ověření venkovní jednozónové bilance neuzavírá tuto síť a její provozní kombinace.') if key=='thermal' else (key,reason) for key,reason in gaps]
    if configuration.shared_heating_dhw_supply is not None and any(s.boiler is not None for s in configuration.shared_heating_dhw_supply.sources):
        gaps=[(key,'Společné kotle již počítají zkušební body, teploty obou služeb, jednu pohotovost a vratné teplo, ale nezávislé ověření finálních rozvodů, ostatních zařízení a českých voleb soustav zůstává otevřené.') if key=='systems' else (key,reason) for key,reason in gaps]
    if configuration.zone_coupling=='annex_d_iterated':
        gaps=[(key,'Současná iterovaná fyzikální vazba má jednu příčku a uzavřenou bilanci, ale předchozí hodina je pouze počátečním odhadem, nikoli předepsanou zpožděnou okrajovou podmínkou D.2; její přípustná česká volba a samostatná přejímka zůstávají neověřené.') if key=='thermal' else (key,reason) for key,reason in gaps]
    if configuration.zone_coupling=='annex_d_previous_surface':
        gaps=[(key,'Samostatná větev používá sousední povrch z předchozí hodiny a zónové kopie celé příčky podle D.2, ale její česká volba a úplná nezávislá roční přejímka zůstávají neověřené; venkovní jednozónové zkoušky neověřují mezizónovou vazbu.') if key=='thermal' else (key,reason) for key,reason in gaps]
        if configuration.surface_boundary_iteration is not None:
            gaps=[(key,'Silné vazby používají výslovně řízenou relaxovanou iteraci lokálních kopií při neměnném předchozím kapacitním stavu; přípustnost propojené české volby a nezávislá přejímka zůstávají samostatnou podmínkou, B.7 má jako výchozí nepropojené zóny.') if key=='thermal' else (key,reason) for key,reason in gaps]
    if configuration.ground_basements:
        gaps=[(key,'Podlaha a podzemní stěny jednoho fyzického vytápěného suterénu mají oddělené ustálené i periodické toky zapojené do hodinového modelu, ale okrajové izolace, nehomogenní a další případy i úplná česká přejímka zůstávají otevřené.') if key=='ground' else (key,reason) for key,reason in gaps]
    if any(g.edge_insulation for g in configuration.ground_slabs.values()):
        gaps=[(key,'Doložená okrajová izolace celé desky již vstupuje do hodinové bilance s oddělenými povrchovými odpory, ale nezávislá roční přejímka a další zemní případy zůstávají neověřené.') if key=='ground' else (key,reason) for key,reason in gaps]
    actual=compiled.get('actual')
    if actual is not None and len(actual.zones)==1 and not actual.partitions:
        gaps=[(key,'K dispozici jsou povinné výkazy šesti případů a omezené nezávislé ověření venkovních citelných rovnic; úplnou českou metodu nelze potvrdit bez kontroly příslušných vstupů, dalších hranic a celé referenční budovy.') if key=='thermal' else (key,reason) for key,reason in gaps]
    if any(z.internal_capacity is not None and z.internal_capacity.method=='declared_aggregate_internal' for z in configuration.zones.values()):
        gaps=[(key,'Agregovaná vnitřní kapacita je implementovaná bez škálování obálky, ale úplné české referenční použití a jeho nezávislá roční přejímka zůstávají neověřené.') if key=='capacity' else (key,reason) for key,reason in gaps]
    if configuration.dhw_distribution is not None:
        gaps=[(key,'Rozvod TV již počítá provoz, přestávky, vychladnutí, slepé větve, skutečný příkon čerpadla a nepřetržitý doprovodný ohřev podle přečtených finálních vztahů, ale české poznámky, referenční soustava a další technologie nejsou nezávisle přijaty.') if key=='systems' else (key,reason) for key,reason in gaps]
    if configuration.heating_supply is not None and any(s.heat_pump_profile is not None for s in configuration.heating_supply.sources):
        gaps=[(key,'Nepřetržitá modulace elektrického TČ již používá finální vztahy18–24 a31–32 a teplotní mapy podle5,6,8 s jedním započtením pomocné elektřiny, ale cyklování, společná TV, akumulace, ostatní zařízení a úplné české přijetí soustav zůstávají otevřené.') if key=='systems' else (key,reason) for key,reason in gaps]
    if compiled.get('solar',{}).get('verification_gap'):gaps.append(('solar',compiled['solar']['verification_gap']))
    if features.get('humidity') is not False:
        gaps.append(('humidity','Samostatná vlhkostní bilance ISO52016 je implementovaná, ale hlavní průchod dosud nepropojuje venkovní vlhkost, skutečná zařízení, citelné účinky a dodanou energii úpravy vzduchu.'))
    if configuration.pv.capacity_kwp:
        if configuration.pv.normative_production is not None:
            gaps.append(('pv','Vybraná hodinová výroba a účtování FVE potřebují vlastní aktuální přejímku roviny, zdrojů, hranic, výsledků skutečné budovy i absence zděděné výroby v potřebných referencích.'))
        else:
            gaps.append(('pv','Normovou výrobu a alokaci FVE nelze potvrdit, protože současný model je výzkumný a příslušné systémové metody ještě nejsou úplně implementované a validované.'))
    if configuration.pv.battery_kwh or configuration.pv.immersion_kw:
        gaps.append(('storage','Normové započtení akumulace nelze potvrdit, protože engine dosud nemá ověřené všechny postupy řízení, ztrát a alokace energie.'))
    from . import penb_verification_scope
    gaps=penb_verification_scope.applicable_gaps(gaps,configuration,compiled,system_cases=system_cases,
        reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document)
    result=[dict(id=key,status='deferred' if key=='enex' else 'unverified',
        scope='integration' if key=='enex' else 'engine',reason=reason,
        **(dict(development_blocking=False,verification_status='TODO_deferred_by_user') if key=='enex' else {}))
        for key,reason in gaps]
    for row in result:
        prefix='reference_internal_aggregate_'
        if row['id'].startswith(prefix):
            purpose=row['id'][len(prefix):]
            evidence=(reference_capacity_acceptance or {}).get(purpose, {})
            if evidence.get('reference_internal_aggregate_mapping_verified') and not evidence.get('useful_internal_area_source_verified'):
                row.update(scope='building_input',
                    proposed_resolution='Svázat aktuální vnitřní půdorys a jeho otvory s doloženými metrickými podklady; energeticky vztažná plocha je jiná veličina.',
                    acceptance_criteria='Aktuální zdrojová fakta pro polygon i otvory odpovídají totožnému projektu, revizi a plochám použitým v kompilaci.')
    for zid,use in configuration.zones.items():
        if use.temperature_control is not None and use.temperature_control.kind=='air' and actual is not None and any(
                z.id==zid and (z.heating_capacity_w>0 or z.cooling_capacity_w>0) for z in actual.zones):
            result.append(dict(id='temperature_control.'+zid,status='unverified',scope='engine',
                reason='Vzduchová regulace má výslovný zdroj a kontrolu fyzikálního operátoru, ale přípustnost jejího použití pro tento český PENB vyžaduje samostatnou normovou přejímku.',
                proposed_resolution='Ověřit konkrétní technologický požadavek a přípustnost vzduchové místo operativní teploty podle aktuálních českých voleb, bez přizpůsobení teplot podle výsledku.'))
        if use.declared_profile is not None:
            from .penb_declared_profiles import verified_individual_use
            profile_source=compiled.get('services',{}).get('zones',{}).get(zid,{}).get('source',{})
            if not verified_individual_use(use,profile_source):
                result.append(dict(id='declared_profile.'+zid,status='unverified',scope='building_input',
                    reason='Vlastní hodinový profil zóny '+zid+' je výslovně doložený pro '+use.declared_profile.purpose+', ale jeho přípustné české normové použití nebylo ověřeno.'))
    building=review.get('building_inputs',{})
    for row in building.get('blockers',[]):
        result.append(dict(id=row['code'],status='unverified',scope='building_input',reason=row['label']+' není doloženo pro aktuální zadání, proto je nutné využít podklady nebo se doptat.'))
    blocked={r['code'].removeprefix('input.') for r in building.get('blockers',[])}
    missing_by_group={}
    for row in building.get('missing_parameters',[]):
        if row['group'] not in blocked:missing_by_group.setdefault(row['group'],[]).append(row['path'])
    for group,paths in missing_by_group.items():
        result.append(dict(id='parameters.'+group,status='unverified',scope='building_input',reason='Skupina '+group+' není výpočtově úplná, protože zbývá doložit tyto parametry: '+', '.join(paths)+'.'))
    for i,row in enumerate(building.get('conflicts',[])):
        result.append(dict(id='conflict.'+str(i),status='unverified',scope='building_input',reason=row['reason']))
    if not review and configuration.energy_reference_area_m2 is None:
        result.append(dict(id='reference_area',status='unverified',scope='building_input',reason='Energeticky vztažná plocha není zadaná, proto pracovní výpočet používá čisté plochy zón.'))
    if any(v.assembly is not None and v.assembly.input_status!='documented' for v in configuration.constructions.values()):
        result.append(dict(id='construction_inputs',status='unverified',scope='building_input',reason='Parametry skladeb zůstávají k doložení, protože některá skladba obsahuje výslovně označené předpoklady.'))
    from .penb_resolution import enrich
    return [penb_verification_scope.resolution_details(enrich(row),compiled) for row in result]


def sensitivity(compiled,configuration,baseline,progress=None):
    """OAT working intervals, ranked by heat-need span, not calibrated truth."""
    if not configuration.include_sensitivity:return []
    metadata={e['id']:e for e in compiled['envelope']};result=[]
    for parameter,label,bounds in [('wall_u','Prostup tepla stěnami',(.8,1.2)),('roof_u','Prostup tepla střechou',(.75,1.25)),
        ('ventilation','Výměna venkovního vzduchu',(.7,1.3)),('temperature','Požadovaná teplota',(-1,1))]:
        if parameter=='ventilation' and any(z.passive_balanced_heat_recovery is not None for z in compiled['actual'].zones):
            # This OAT changes only total q and leaves the declared design
            # operating point. Keep the baseline/other scenarios calculable;
            # disclose the local omission in the optional method audit below.
            continue
        if parameter=='ventilation' and any(z.pressure_infiltration is not None for z in compiled['actual'].zones):
            label='Hygienické větrání; n50 se nemění'
        outputs=[]
        for value in bounds:
            if progress:progress('sensitivity_'+parameter,0)
            raw=compiled['actual'].model_dump(mode='json')
            for z in raw['zones']:
                if parameter in ['wall_u','roof_u']:
                    for s in z['surfaces']:
                        e=metadata[s['id']]
                        if e.get('construction_kind',e['construction'])==parameter[:-2] and e['boundary']=='Outdoors':
                            films=1/(s['hci_w_m2k']+s['hri_w_m2k'])+1/24.14
                            s['resistance_m2k_w']=(s['resistance_m2k_w']+films)/value-films
                else:
                    for h in z['hours']:
                        if parameter=='ventilation':h['airflow_m3_h']*=value
                        elif h['heating_enabled']:h['heating_setpoint_c']+=value
            case=epb_building.Building.model_validate(raw);r=coupled_systems(case,compiled['services'],configuration)['thermal']
            outputs.append(dict(value=value,heating_need_kwh=r['annual_heating_need_kwh'],cooling_need_kwh=r['annual_cooling_need_kwh'],input_sha256=r['input_sha256']))
        span=abs(outputs[1]['heating_need_kwh']-outputs[0]['heating_need_kwh'])
        result.append(dict(id=parameter,label=label,baseline_heating_kwh=baseline,span_kwh=span,span_percent=100*span/baseline if baseline else None,
            limits=outputs,method='One parameter at a time, explicit working intervals; no claim of probability or calibration'))
    return sorted(result,key=lambda r:r['span_kwh'],reverse=True)


def retain_dhw_when_replacing_heating(configuration):
    """Replace the H plant only, retain the actual common source for DHW.

    The old plant becomes dedicated to DHW and receives all its standby load;
    it never turns into the unused aggregate Generator placeholder.
    """
    if configuration.shared_heating_dhw_supply is not None:
        water=configuration.shared_heating_dhw_supply.model_dump(mode='json')
        for source in water['sources']:
            source['heating_available_kw']=0.;source['standby_heating_fraction']=0.
        from .penb_shared_supply import Supply
        configuration.dedicated_dhw_supply=Supply.model_validate(water)
        configuration.shared_heating_dhw_supply=None


def heating_gain_reporting(actual, configuration, source_ledger, services):
    """Keep the working entry on the same annual E convention as the pipeline.

    The legacy daily table remains diagnostic for interzone cases.  The
    separate annual report replays the actual source combinations and retains
    interzone losses; its evaluator still has to reproduce those results.
    Neither payload accepts the selected thermal method or building inputs.
    """
    from . import penb_gain_attribution, penb_section_e_heating_gains
    report = penb_gain_attribution.calculate(actual['physical_input'], actual['thermal'],
        source_ledger=source_ledger, services=services)
    annual = penb_section_e_heating_gains.calculate(actual, services,
        light_fractions=penb_section_e_heating_gains.lighting_fractions(configuration))
    if annual is not None:
        report['section_E']['heating_annual_gains'] = annual
    return report


def calculate(compiled,configuration,*,progress=None,source_document=None):
    from . import penb_reference_calculation as refs
    if compiled.get('cold_store_floor_audit'):
        raise ValueError('Pro PENB s ochranou podlahy proti promrzání chybí standardizované Uem a zdrojové zařazení příkonu do služeb.')
    services=compiled['services'];area=compiled['energy_reference_area_m2']
    plan=reference_plan(compiled,configuration)
    references=refs.build_references(compiled,configuration,
        requirement_regime=plan['requirement_regime'] or 'nzeb_2022',requirement_applicable=plan['requirement_applicable'],
        selection_policy=configuration.reference_selection_policy,
        boundary_contexts=configuration.reference_boundary_contexts)
    from . import penb_reference_hvac
    penb_reference_hvac.prepare(compiled,references)
    from . import penb_multizone_reporting
    reference_capacity_acceptance=penb_multizone_reporting.reference_capacity_observations(
        configuration,compiled,references,source_document=source_document)
    classification_reference=references['classification']
    reference_case,reference_u=classification_reference['case'],classification_reference['limits']
    compiled.update({key:classification_reference['audit'][key] for key in refs.AUDIT_KEYS})
    variant_case=retrofit(compiled,configuration)
    cases={}
    planned_cases=[('actual',compiled['actual']),('reference',reference_case)]
    if references['requirement'] is not None:
        planned_cases.append(('reference_requirement',references['requirement']['case']))
    from . import penb_detailed_shading_binding
    penb_detailed_shading_binding.validate(configuration,compiled,planned_cases)
    planned_cases.append(('retrofit',variant_case))
    for key,case in planned_cases:
        cfg=configuration.model_copy(deep=True)
        if key=='retrofit':
            # This explicit research scenario replaces the entire heat source
            # system with one gas boiler; it must not retain a hidden network.
            cfg.heating_supply=None
            retain_dhw_when_replacing_heating(cfg)
            cfg.heating.seasonal_heat_pump=None
            cfg.seasonal_heat_pump_evidence=None
            cfg.heating.seasonal_gas_heating=None
            cfg.heating.kind='boiler';cfg.heating.carrier='gas';cfg.heating.performance=cfg.retrofit_heating_performance
            cfg.heating.fuel_energy_basis='net_calorific_value';cfg.heating.fuel_hhv_lhv_ratio=None
        cases[key]=coupled_systems(case,services,cfg,is_reference=key in ['reference','reference_requirement'],
            reference_purpose='classification' if key=='reference' else 'requirement' if key=='reference_requirement' else None,
            progress=(lambda i,k=key:progress(k,i)) if progress else None)
    penb_detailed_shading_binding.validate_results(configuration,compiled,cases,planned_cases)
    # Source replacement changes room recovery (e.g. boiler envelope losses);
    # solve the unchanged building again with the replacement system rather
    # than retaining the baseline boiler's heat as an unexplained room gain.
    hp=configuration.model_copy(deep=True);hp.heating_supply=None;retain_dhw_when_replacing_heating(hp);hp.heating.kind='heat_pump';hp.heating.carrier='electricity';hp.heating.performance=3.2
    hp.heating.seasonal_heat_pump=None
    hp.seasonal_heat_pump_evidence=None
    hp.heating.seasonal_gas_heating=None
    hp.heating.fuel_energy_basis='net_calorific_value';hp.heating.fuel_hhv_lhv_ratio=None
    cases['heat_pump']=coupled_systems(compiled['actual'],services,hp,
        progress=(lambda i:progress('heat_pump',i)) if progress else None)
    env_actual=envelope_indicator(compiled,cases['actual']['physical_input'],configuration=configuration)
    reference_envelopes={};reference_primaries={};reference_calculations={}
    actual_zones={z.id:z for z in compiled['actual'].zones}
    for purpose,item in references.items():
        if item is None:continue
        key='reference' if purpose=='classification' else 'reference_requirement'
        row=cases[key];zones=[]
        for z in row['thermal']['zones']:
            meta=services['zones'][z['id']];actual_zone=actual_zones[z['id']]
            if not refs._conditioned(actual_zone):continue
            zone_area=configuration.document_data.zone_reference_areas_m2[z['id']] if configuration.document_data is not None else meta['area_m2']
            zones.append(dict(id=z['id'],residential=meta['residential'],reference_area_m2=zone_area,reference_heating_need_kwh=z['annual_heating_need_kwh']))
        reference_primaries[purpose]=refs.primary_for_reference(item,zones,row['systems']['reference_primary_accounting_kwh'])
        reference_envelopes[purpose]=envelope_indicator(compiled,row['physical_input'],reference_u=item['limits'],configuration=configuration,
            reference_bridge_delta_u=item['audit']['parameters']['thermal_bridge_delta_u_w_m2k'],reference_purpose=purpose)
        reference_calculations[purpose]=dict(case_key=key,purpose=purpose,requirement_regime=item['requirement_regime'],
            thermal_input_sha256=item['thermal_input_sha256'],thermal_result_input_sha256=row['thermal']['input_sha256'],
            parameters=item['audit']['parameters'],audit=item['audit'],
            annual_heating_need_kwh=row['thermal']['annual_heating_need_kwh'],annual_cooling_need_kwh=row['thermal']['annual_cooling_need_kwh'],
            annual_delivered_kwh=row['systems']['annual_delivered_kwh'],
            nonrenewable_primary_reference_kwh=reference_primaries[purpose]['nonrenewable_primary_reference_kwh'],
            complete_reference_calculation_accepted=False)
    env_reference=reference_envelopes['classification'];primary=reference_primaries['classification']
    indicators={key:classification(row['systems'],cases['reference']['systems'],area,reference_primary=primary['nonrenewable_primary_reference_kwh'],
        mean_u_actual=(env_reference if key=='reference' else envelope_indicator(compiled,row['physical_input'],
            configuration=configuration))['mean_u_w_m2k'],mean_u_reference=env_reference['mean_u_w_m2k']) for key,row in cases.items() if key!='reference_requirement'}
    requirement_indicators=None
    if references['requirement'] is not None:
        ref_sys=cases['reference_requirement']['systems'];actual_sys=cases['actual']['systems']
        requirement_indicators={
            'nonrenewable_primary':dict(actual=actual_sys['annual_nonrenewable_primary_kwh']/area,reference=reference_primaries['requirement']['nonrenewable_primary_reference_kwh']/area),
            'delivered':dict(actual=actual_sys['annual_delivered_kwh']/area,reference=ref_sys['annual_delivered_kwh']/area),
            'mean_u':dict(actual=env_actual['mean_u_w_m2k'],reference=reference_envelopes['requirement']['mean_u_w_m2k'])}
    savings={}
    for key in ['retrofit','heat_pump']:
        a,b=cases['actual'],cases[key]
        prices=configuration.energy_prices_czk_kwh
        carriers={k:a['systems']['carriers'].get(k,0)-b['systems']['carriers'].get(k,0) for k in set(a['systems']['carriers'])|set(b['systems']['carriers'])}
        priced=bool(prices) and all(k in prices for k,v in carriers.items() if abs(v)>1e-8 and k not in ['ambient','onsite_solar'])
        money=sum(v*prices.get(k,0) for k,v in carriers.items()) if priced else None
        savings[key]=dict(heating_need_kwh=a['thermal']['annual_heating_need_kwh']-b['thermal']['annual_heating_need_kwh'],
            delivered_kwh=a['systems']['annual_delivered_kwh']-b['systems']['annual_delivered_kwh'],
            nonrenewable_primary_kwh=a['systems']['annual_nonrenewable_primary_kwh']-b['systems']['annual_nonrenewable_primary_kwh'],
            annual_czk=money,simple_payback_years=configuration.investment_czk/money if configuration.investment_czk is not None and money and money>0 else None,
            technical_feasibility='not_verified',provisional=True)
    ranked=sensitivity(compiled,configuration,cases['actual']['thermal']['annual_heating_need_kwh'],progress)
    from . import penb_measures
    alternatives=[penb_measures.calculate(item) for item in configuration.alternative_assessments]
    covered={item.system for item in configuration.alternative_assessments}
    alternative_review=dict(assessments=alternatives,
        missing_systems=sorted({'renewables','cogeneration','district_heat','heat_pump'}-covered),
        complete_inputs=len(covered)==4 and all(row['status']!='incomplete' for row in alternatives),
        underlying_energy_methods_validated=False,automatic_research_scenarios_are_normative_assessments=False)
    interior_gains=None
    from . import penb_gain_attribution,penb_verification_scope
    source_ledger=penb_gain_attribution.build_source_ledger(compiled['actual'],cases['actual']['physical_input'],
        services,cases['actual']['applied_recoveries_kwh'])
    if source_ledger['complete']:
        for zid,row in source_ledger['zones'].items():
            services['zones'][zid]['hourly_gain_sources_w']=copy.deepcopy(row['sources_w'])
            services['zones'][zid]['gain_sources_stage']='actually_applied_coupled_actual_input'
    if configuration.include_gain_attribution:
        if progress:progress('gain_counterfactual',0)
        interior_gains=heating_gain_reporting(cases['actual'],configuration,source_ledger,services)
    return dict(cases=cases,indicators=indicators,savings=savings,sensitivity=ranked,envelope_actual=env_actual,envelope_reference=env_reference,envelope_elements=compiled['envelope'],
        **penb_mixed_boundary_area.report_fields(compiled),
        interior_gain_attribution=interior_gains,
        reference_capacity_acceptance_by_purpose=reference_capacity_acceptance,
        alternative_review=alternative_review,reference_capacity_audit=compiled['reference_capacity_audit'],internal_capacity_audit=compiled.get('internal_capacity_audit',{}),
        hvac_gain_fraction_audit=compiled.get('hvac_gain_fraction_audit',{}),glazing_u_audit=compiled.get('glazing_u_audit',{}),
        lighting_audit=compiled.get('lighting_audit',{}),
        internal_gain_fraction_audit=compiled.get('internal_gain_fraction_audit',{}),
        air_properties_audit=compiled.get('air_properties_audit',{}),
        **(dict(zone_method_input_report=compiled['zone_method_input_report']) if 'zone_method_input_report' in compiled else {}),
        **(dict(external_unconditioned_input_audit=compiled['external_unconditioned_input_audit']) if 'external_unconditioned_input_audit' in compiled else {}),
        **(dict(passive_heat_recovery_scope=dict(
            audit=cases['actual']['thermal'].get('passive_heat_recovery_audit',{}),
            ventilation_sensitivity_evaluated=False,
            ventilation_sensitivity_limitation='OAT flow changes are outside the declared design-or-off operating point; other sensitivities and automatic thermal variants are recomputed.',
            current_hour_recomputed_for_variants_and_counterfactual=True,
            full_normative_validation=False)) if any(z.passive_balanced_heat_recovery is not None for z in compiled['actual'].zones) else {}),
        construction_capacity_calculations={k:penb_capacity.calculate(v.capacity_input) for k,v in configuration.constructions.items() if v.capacity_input is not None},
        construction_calculations={k:penb_constructions.calculate(v.assembly) for k,v in configuration.constructions.items() if v.assembly is not None},
        reference_primary=primary,reference_primary_by_purpose=reference_primaries,
        reference_calculations=reference_calculations,envelope_references_by_purpose=reference_envelopes,
        requirement_indicators=requirement_indicators,reference_plan=plan,
        verification=verification_gaps(configuration,compiled,system_cases=cases,
            reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document),energy_reference_area_m2=area,
        verification_scope=penb_verification_scope.report(configuration,compiled,system_cases=cases,
            reference_capacity_acceptance=reference_capacity_acceptance,source_document=source_document),
        reference_value_audit=compiled.get('reference_value_audit',{}),reference_shading_audit=compiled.get('reference_shading_audit',[]),
        **(dict(refrigerated_envelope_audit=compiled['refrigerated_envelope_audit']) if 'refrigerated_envelope_audit' in compiled else {}),
        **(dict(ground_floor_construction_checks=compiled['ground_floor_construction_checks']) if 'ground_floor_construction_checks' in compiled else {}),
        reference_glazing_optics_audit=compiled.get('reference_glazing_optics_audit',[]),solar_audit=compiled.get('solar',{}),
        standards_access_review=penb_standards_review.summary(),
        standards_clause_reviews={k:penb_standards_review.review(k) for k in penb_standards_review.REVIEWS},
        status='unsigned_working_draft',can_issue=False,full_czech_penb_validated=False,energyplus_used=False,
        signature_block=dict(specialist_name='',authorization_number='',preparation_date='',signature=''))
