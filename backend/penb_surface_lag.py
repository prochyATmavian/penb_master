"""ISO 52016 D.2 adjacent SURFACE boundary and optional relaxed iteration.

Every adjacent zone owns a full element copy. Its remote surface is a
prescribed temperature, with no added room film or solved capacity balance.
Interior states remain separate; the original physical inventory counts the
construction once. Local algorithm storage and delayed boundary reservoirs
are reported separately from physical external flows. Optional note-2
iteration retains these local copies and freezes old storage states. Neither
a half-wall cut, capacity renormalisation nor an acceptance claim occurs.
"""
import hashlib
from pathlib import Path
from .penb_temperature_control import operator as control_operator, audit as control_audit
import numpy as np
from scipy.linalg import lu_factor,lu_solve
from . import epb_ground,penb_ground_basement,penb_capacity,epb_research,penb_reference_ventilation,penb_supply_air,penb_passive_heat_recovery
from .penb_hourly import _nodes
from . import penb_window_shutters
from . import penb_unconditioned,penb_ground_numerical_domain,penb_ground_property_package
from . import penb_pressure_airflow
from . import penb_active_ahu_models
from . import penb_duct_native
from . import penb_signed_room_heat
from . import penb_boundary_intervention

VERSION='iso52016-previous-surface-1'
METHOD='annex_d_previous_surface'
SOURCE='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=508210'
ACCOUNTING='zone_local_algorithm_with_delayed_boundary_reservoirs'
FLOW_KEYS=['ventilation_net_kwh','thermal_bridges_net_kwh','surface_conduction_net_kwh',
           'absorbed_solar_kwh','longwave_sky_net_kwh','lagged_partition_boundary_net_kwh']
REPORT_KEYS=['transmission_loss_kwh','ventilation_loss_kwh','thermal_bridges_loss_kwh','internal_gains_kwh',
             'solar_gains_kwh','air_furniture_storage_kwh','heating_kwh','cooling_kwh']


def contract():
    """Stateless transport contract; implementation scope is not acceptance."""
    return dict(method=METHOD,engine=VERSION,accounting_scope=ACCOUNTING,
        supported=dict(zone_count=[1,20],local_node_limit_including_prescribed_surfaces=2500,
            reported_hours=8760,warmup_hours=744,separate_connected_components=True,
            solid_partitions='Full opaque elements or two-node zero-capacity doors/windows with adjacent SURFACE Dirichlet boundary; no additional film. Interzone optical redistribution is not inferred from thermal U.',
            mass_classes=['I','E','IE','D','M'],surface_boundaries=['outdoors','ground','adiabatic','prescribed'],
            internal_mass='One full physical element with two own-zone faces, existing model equations.',
            directed_airflow='Explicit mass-balanced acyclic network; receiver uses donor current-hour air in topological order.',
            mechanical_recovery_extract_basis=['current_air','previous_hour_air'],
            reference_recovery='Explicit separate annual heating case; current/previous own-zone air; physical flow unchanged.',
            external_unconditioned='Existing ISO52016 equations58/59 evaluated once per hour from all previous operative temperatures; face and junction flows retained.',
            source_ground_packages='Source-owned current face U/R/C/Tv operands; same per-face ground network as the direct consumer.',
            pressure_infiltration='Current-air local Picard iteration of the existing EN16798-7 mass/pressure solver; numerical temperature and flow residuals retained.',
            grounds=['ISOSlab','AllocatedSlab','Slab','heated Basement','SourceGroundDomain'],
            ground_method_acceptance='Existing ground networks/audits retained; unresolved normative mapping is not approved.'),
        rejected=dict(air_links='Bidirectional/open-passage zones must first be merged; even zero-flow link entries are not solid elements.',
            thermal_links='No prescribed adjacent-surface contract for a lumped air-node junction.'),
        state_accounting=dict(physical_inventory='Each original construction counted once.',
            local_copies='Two full element copies; prescribed remote surface is excluded from solved capacity balance.',
            active_capacity_relative_to_physical=dict(I=1.,E=1.,IE=1.,D=1.75,M=2.),
            storage='Zone-local algorithm states; not one unique physical shared-wall state.',
            initial='Each full partition copy starts at the arithmetic mean of explicit adjacent-zone initial temperatures; air remains explicit.'),
        annual_balance_added_keys=['lagged_partition_boundary_net_kwh'],
        boundary_flow_added_keys=['lagged_partition_boundary_net_kwh'],
        existing_model_constraints=['Directed airflow cannot combine with separate mechanical heat recovery.',
            'Unconditioned zones have no active heating/cooling; ground input must satisfy existing surface/area/film checks.'],
        previous_surface_boundary_implemented=True,complete_annex_d_implemented=False,
        strong_interaction_relaxation_implemented=True,
        strong_interaction_configuration_path='surface_boundary_iteration',
        strong_interaction_storage_policy='Full local copies; old storage state fixed during every same-hour relaxation iteration.',
        national_default=dict(source='ČSN EN ISO52016-1:2019 B.7 p154',method='uncoupled_iso52016',
            coupled_branch_requires_separately_applicable_choice=True),
        normative_acceptance=False,
        national_method_selection_verified=False,full_czech_penb_validated=False,can_issue=False)


def validate_supported(case):
    """Pure preflight shared by Building validation and calculation entry."""
    penb_reference_ventilation.validate_case(case)
    penb_supply_air.validate_case(case)
    penb_passive_heat_recovery.validate_case(case)
    penb_active_ahu_models.validate_case(case)
    if case.air_links:
        raise ValueError('D.2 previous_surface: obousměrné proudění vyžaduje nejdříve sloučit propojené prostory do jedné zóny; air_links nejsou podporované.')
    if case.thermal_links:
        raise ValueError('D.2 previous_surface: thermal_links nemají doložený sousední povrch; podporované jsou explicitní celé pevné příčky.')


def _ground(z):
    if z.ground_source_packages is not None:
        source=penb_ground_property_package.build_for_zone(z,calculation_role=z.ground_source_packages[0].calculation_role)
        result=(penb_ground_numerical_domain.calculate(z) if isinstance(z.ground,penb_ground_numerical_domain.Domain) else
            penb_ground_basement.calculate(z.ground) if isinstance(z.ground,penb_ground_basement.Basement) else epb_ground.calculate(z.ground))
        result.update(source_property_package_audit=source['audit'],source_hourly_elements=source['elements'])
        return result
    if isinstance(z.ground,penb_ground_basement.Basement):
        result=penb_ground_basement.calculate(z.ground)
        result['hourly_elements']={role:penb_ground_basement.element(z.ground,role)
            for role in sorted({s.ground_role for s in z.surfaces if s.boundary=='ground'})}
        return result
    return epb_ground.calculate(z.ground) if z.ground else None


def _local(z,case,grounds):
    """Assemble one zone; remote partition surfaces are eliminated Dirichlet DOF."""
    caps=[z.floor_area_m2*z.air_furniture_capacity_j_m2k];initial=[z.initial_temperature_c]
    elements=[];faces=[];outside=[];copies=[];internal=[]
    def element(kappa,conduct,area,temperature):
        start=len(caps);caps.extend(area*np.asarray(kappa));end=len(caps)-1
        initial.extend([temperature]*len(kappa));elements.append((start,end,area*np.asarray(conduct)))
        return start,end
    ground=grounds.get(z.id)
    for s in z.surfaces:
        eg=(ground['source_hourly_elements'][s.id] if s.boundary=='ground' and 'source_hourly_elements' in ground else
            ground['hourly_elements'][s.ground_role] if s.boundary=='ground' and isinstance(z.ground,penb_ground_basement.Basement) else ground)
        if s.boundary=='ground':
            r=eg['nodal_floor_resistance_m2k_w'];rg=eg['half_metre_ground_resistance_m2k_w']
            w=dict(I=[0,0,1],E=[1,0,0],IE=[.5,0,.5],D=[.25,.5,.25],M=[0,1,0])[s.mass_class]
            kappa=np.r_[0.,eg['half_metre_ground_capacity_j_m2k'],np.array(w)*s.capacity_j_m2k]
            conduct=np.array([2/rg,1/(r/4+rg/2),2/r,4/r]);coefficient=1/eg['virtual_layer_resistance_m2k_w']
        else:
            kappa,conduct=_nodes(s);coefficient=s.hce_w_m2k+s.hre_w_m2k
        first,last=element(kappa,conduct,s.area_m2,z.initial_temperature_c)
        faces.append((last,s.area_m2,s.hci_w_m2k,s.hri_w_m2k))
        outside.append((s,first,coefficient,eg if s.boundary=='ground' else None))
    by_id={other.id:other for other in case.zones}
    for p in case.partitions:
        if z.id not in [p.zone_a,p.zone_b]:continue
        side='a' if z.id==p.zone_a else 'b';other=p.zone_b if side=='a' else p.zone_a
        kappa,conduct=_nodes(p)
        # Stored orientation is always remote -> own face. Reverse the FULL
        # element, including capacity positions, for original side a.
        if side=='a':kappa=kappa[::-1];conduct=conduct[::-1]
        mean=(z.initial_temperature_c+by_id[other].initial_temperature_c)/2
        first,last=element(kappa[1:],conduct[1:],p.area_m2,mean)
        faces.append((last,p.area_m2,getattr(p,'hci_'+side+'_w_m2k'),getattr(p,'hri_'+side+'_w_m2k')))
        copies.append(dict(partition=p,side=side,other_zone=other,other_side='b' if side=='a' else 'a',
            first=first,last=last,boundary_conductance_w_k=float(p.area_m2*conduct[0]),
            prescribed_surface_capacity_j_k=float(p.area_m2*kappa[0]),
            active_capacity_j_k=float(p.area_m2*sum(kappa[1:]))))
    for p in case.internal_masses:
        if p.zone_a!=z.id:continue
        kappa,conduct=_nodes(p);first,last=element(kappa,conduct,p.area_m2,z.initial_temperature_c)
        faces.extend([(first,p.area_m2,p.hci_a_w_m2k,p.hri_a_w_m2k),(last,p.area_m2,p.hci_b_w_m2k,p.hri_b_w_m2k)])
        internal.append((p,first,last))
    size=len(caps);base=np.zeros((size,size));capacity=np.array(caps)
    for first,last,conduct in elements:
        for j,g in enumerate(conduct):
            a,b=first+j,first+j+1
            base[a,a]+=g;base[b,b]+=g;base[a,b]-=g;base[b,a]-=g
    area=sum(f[1] for f in faces)
    if area<=0:raise ValueError('D.2 previous_surface: zóna nemá žádný vnitřní povrch.')
    radiant=np.zeros(size)
    for node,a,hc,hr in faces:
        base[0,0]+=a*hc;base[0,node]-=a*hc;base[node,0]-=a*hc;base[node,node]+=a*(hc+hr)
        for other,b,_,_ in faces:base[node,other]-=a*hr*b/area
        radiant[node]=a/area
    for s,node,h,_ in outside:base[node,node]+=s.area_m2*h
    for copy in copies:base[copy['first'],copy['first']]+=copy['boundary_conductance_w_k']
    base[0,0]+=z.thermal_bridges_w_k
    for b in case.external_unconditioned:base[0,0]+=b.junction_conductance_w_k.get(z.id,0.)
    base[np.diag_indices(size)]+=capacity/3600
    operative=.5*radiant;operative[0]=.5
    def gain(f):
        result=(1-f)*radiant.copy();result[0]=f;return result
    return dict(zone=z,base=base,capacity=capacity,old=np.array(initial),faces=faces,outside=outside,copies=copies,
        internal=internal,radiant=radiant,operative=operative,control=control_operator(operative,z.temperature_control),gain= gain,
        gh=gain(z.heating_convective_fraction),gc=gain(z.cooling_convective_fraction),last_hve=None,
        conduction_cuts={},cut_nodes=[],last_cuts=(),bridge_cut_mask=(),verified_cut_matrices=set(),
        last_shutter=None,shutter_bindings=[(s,first,first+1) for s,first,h,g in outside if s.thermal_shutter is not None],
        full_nodes=size+len(copies),pressure_solver=(penb_pressure_airflow.solver(z.pressure_infiltration.envelope) if z.pressure_infiltration is not None else None),
        pressure_hour_audit=None)


def _audit(case,locals_):
    rows=[]
    for local in locals_.values():
        for c in local['copies']:
            p=c['partition'];rows.append(dict(partition_id=p.id,zone_id=local['zone'].id,side=c['side'],
                neighbour_zone_id=c['other_zone'],physical_partition_capacity_j_k=p.area_m2*p.capacity_j_m2k,
                declared_full_copy_capacity_j_k=p.area_m2*p.capacity_j_m2k,
                prescribed_remote_surface_capacity_j_k=c['prescribed_surface_capacity_j_k'],
                active_local_copy_capacity_j_k=c['active_capacity_j_k']))
    return dict(method=METHOD,implementation='full_zone_local_elements_with_previous_neighbour_surface',
        annex_d_implemented=False,annex_d_previous_hour_boundary_implemented=True,
        simultaneous_physical_equations_closed=False,previous_hour_surface_used_as_initial_guess=False,
        source_locator='CSN EN ISO52016-1:2019 cat508210 D.2p175;6.5.6.3.1/.6/.7pp78–80;6.5.7.2p81 reviewed2026-10-25',
        source_url=SOURCE,implemented_scope='Previous-hour solid-surface boundary; complete local opaque element copies; DAG one-way donor-current air.',
        complete_annex_d_acceptance=False,normative_zoning_verified=False,national_method_selection_verified=False,
        physical_capacity_duplicated=False,local_element_states_duplicated=True,partitions_counted_once=True,
        accounting_scope=ACCOUNTING,local_copies=rows,
        strong_interaction_relaxation_implemented=False,
        initial_boundary='Both full element copies start at the arithmetic mean of the two explicit zone initial temperatures; their own surface values provide the first prescribed neighbour boundary. December is warm-up.',
        solver_accuracy_is_normative_acceptance_tolerance=False,
        warning='D.2 používá sousední povrch z předchozí hodiny a plné lokální kopie. Jejich algoritmická akumulace a zpožděné hraniční toky nejsou jedinou společnou fyzickou konstrukcí; úplná příloha D, stabilizace silných interakcí a české přijetí nejsou ověřené.')


def _linear_hour_solution(l,case,n,current,previous_faces,buffer_rows=None,additional_pressure_hve=0.):
    """One unchanged local equation solve; never commits an old storage state."""
    z=l['zone'];zid=z.id;h=z.hours[n];old=l['old'];capacity=l['capacity'];directed=case.directed_airflow
    background=penb_active_ahu_models.background_airflow(z,h,n)*z.air_capacity_wh_m3k;recovery_force=0.;mechanical=0.
    if z.active_ahu_supply is not None and z.active_ahu_supply.recirculated_flow_m3_h is not None:
        background+=penb_active_ahu_models.recirculation_conductance(z,n)
    background+=additional_pressure_hve
    supply_force=0.
    if z.active_ground_airflow_seed is None:
        reduction,recovery_force=penb_reference_ventilation.adjustment(z,h,old[0])
        background-=reduction
        if z.passive_balanced_heat_recovery is not None:
            reduction,force=penb_passive_heat_recovery.coefficients(z,h,n)
            background-=reduction;recovery_force+=force
        supply_force=penb_supply_air.forcing(z,h,n)
        if z.ventilation_heat_recovery is not None:
            model=z.ventilation_heat_recovery;mechanical=h.mechanical_airflow_m3_h*z.air_capacity_wh_m3k
            if model.extract_temperature_basis=='current_air':background+=mechanical*(1-model.sensible_efficiency)
            else:background+=mechanical;recovery_force+=mechanical*model.sensible_efficiency*(old[0]-h.temperature_c)
    if z.active_ahu_supply is not None:
        supply_force+=penb_active_ahu_models.forcing(z,h,n)
    cut_hour=(n-744)%8760
    if air_cuts := l['active_air_cuts']:
        removed,forcing=penb_boundary_intervention.active_air_removed(z,h,cut_hour,air_cuts)
        background-=removed
        supply_force-=forcing
    directed_rhs=outgoing=0.
    if directed is not None:
        cp=directed.air_capacity_wh_m3k
        directed_rhs=cp*directed.outdoor_supply_m3_h[zid]*h.temperature_c
        outgoing=cp*directed.outdoor_exhaust_m3_h[zid]
        for link in directed.transfers:
            if link.source_zone==zid:outgoing+=cp*link.flow_m3_h
            if link.target_zone==zid:directed_rhs+=cp*link.flow_m3_h*current[link.source_zone][0]
    hve=background+outgoing
    unit_feedback=penb_active_ahu_models.convective_feedback_conductance(z,n)
    shutter_changes=penb_window_shutters.matrix_deltas(l['shutter_bindings'],n)
    current_cuts=tuple((node,conductance) for node,conductance,mask in l['cut_nodes'] if mask[cut_hour])
    active_buffer_junctions=[(b,conductance) for b in case.external_unconditioned
        if (conductance:=b.junction_conductance_w_k.get(zid,0.)) and zid not in buffer_rows[b.id].get('disconnected_zones',())]
    current_cuts+=tuple((0,g) for b in case.external_unconditioned
        if (g:=b.junction_conductance_w_k.get(zid,0.)) and zid in buffer_rows[b.id].get('disconnected_zones',()))
    bridge_cut=bool(l['bridge_cut_mask'] and l['bridge_cut_mask'][cut_hour])
    if bridge_cut:current_cuts+=((0,z.thermal_bridges_w_k),)
    bridge_conductance=0. if bridge_cut else z.thermal_bridges_w_k
    if l['last_hve']!=hve+unit_feedback or l['last_shutter']!=shutter_changes or l['last_cuts']!=current_cuts:
        matrix=l['base'].copy()
        penb_window_shutters.apply(matrix,shutter_changes)
        for node,conductance in current_cuts:matrix[node,node]-=conductance
        if current_cuts and z.thermal_bridges_w_k < 0:
            key=(current_cuts,tuple(shutter_changes))
            if key not in l['verified_cut_matrices']:
                passive=matrix.copy();passive[np.diag_indices_from(passive)]-=capacity/3600
                penb_boundary_intervention.require_passive(passive)
                l['verified_cut_matrices'].add(key)
        matrix[0,0]+=hve+unit_feedback
        l.update(last_hve=hve+unit_feedback,matrix=matrix,factor=lu_factor(matrix))
        l['last_shutter']=shutter_changes
        l['last_cuts']=current_cuts
        l['rh']=lu_solve(l['factor'],l['gh']);l['rc']=lu_solve(l['factor'],l['gc'])
    fraction=z.internal_convective_fraction if h.internal_convective_fraction is None else h.internal_convective_fraction
    internal=l['gain'](fraction)*h.internal_gains_w
    solar=sum(s.area_m2*s.window_solar_transmittance*h.irradiation_w_m2[s.solar_plane] for s in z.surfaces if s.boundary=='outdoors')
    gain_base=internal+l['gain'](z.solar_convective_fraction)*solar
    if z.signed_room_system_heat is not None:
        cv,rv=penb_signed_room_heat.hour(z,n)
        gain_base+=l['gain'](1.)*cv+l['gain'](0.)*rv
    rhs=capacity/3600*old+gain_base
    rhs[0]+=(background+bridge_conductance)*h.temperature_c+recovery_force+supply_force+directed_rhs
    for b,conductance in active_buffer_junctions:
        rhs[0]+=conductance*buffer_rows[b.id]['temperature_c']
    boundaries=[]
    for s,node,coefficient,ground in l['outside']:
        tb=(penb_ground_property_package.virtual_boundary_temperature(ground,month=h.month,hour_of_year=cut_hour)
            if ground is not None else s.monthly_boundary_c[h.month-1] if s.boundary=='prescribed' else
            buffer_rows[s.buffer_id]['temperature_c'] if s.boundary=='external_unconditioned' else h.temperature_c)
        extra=-s.sky_view*s.hre_w_m2k*z.sky_temperature_difference_k+s.solar_absorptance*h.irradiation_w_m2[s.solar_plane] if s.boundary=='outdoors' else 0.
        if s.id in l['conduction_cuts'] and l['conduction_cuts'][s.id][cut_hour]:coefficient=0.
        rhs[node]+=s.area_m2*(coefficient*tb+extra);boundaries.append((tb,extra,coefficient))
    for c in l['copies']:
        rhs[c['first']]+=c['boundary_conductance_w_k']*previous_faces[c['partition'].id,c['other_side']]
    free=lu_solve(l['factor'],rhs);top=float(l['control']@free);q=0.;response=l['rh'];gvec=l['gh']
    if h.heating_enabled and top<h.heating_setpoint_c:
        q=min(z.heating_capacity_w,(h.heating_setpoint_c-top)/float(l['control']@response))
    elif h.cooling_enabled and top>h.cooling_setpoint_c:
        response=l['rc'];gvec=l['gc'];q=max(-z.cooling_capacity_w,(h.cooling_setpoint_c-top)/float(l['control']@response))
    actual=free+response*q
    return (actual,q,gain_base,gvec,background,recovery_force,supply_force,directed_rhs,outgoing,mechanical,boundaries,rhs,solar,bridge_conductance)


def _hour_solution(l,case,n,current,previous_faces,buffer_rows=None):
    if l['pressure_solver'] is None:
        return _linear_hour_solution(l,case,n,current,previous_faces,buffer_rows)
    z=l['zone'];h=z.hours[n];model=z.pressure_infiltration
    def row(t):
        if penb_duct_native.selected(z):
            return penb_duct_native.solve_hour(z,h,n,t,l['pressure_solver'])
        return l['pressure_solver'](penb_pressure_airflow.Hour(outdoor_c=h.temperature_c,indoor_c=float(t),
            site_wind_m_s=h.wind_speed_m_s*model.wind_speed_multiplier,
            other_supply_reference_m3_h=0.,other_extract_reference_m3_h=0.))
    if l['pressure_cut_mask'] and l['pressure_cut_mask'][(n-744)%8760]:
        result=_linear_hour_solution(l,case,n,current,previous_faces,buffer_rows)
        solved=row(result[0][0])
        l['pressure_hour_audit']=dict(temperature_error_k=0.,flow_heat_error_w=0.,
            mass_balance_error_kg_h=solved['mass_balance_error_kg_h'],iterations=1,
            thermal_intervention_flow=solved)
        return result
    guess=float(l['old'][0]);previous_delta=None
    for iteration in range(1,101):
        pressure=row(guess)
        result=_linear_hour_solution(l,case,n,current,previous_faces,buffer_rows,pressure['infiltration_heat_transfer_w_k'])
        air=float(result[0][0]);updated=row(air)
        temperature_error=abs(air-guess)
        flow_error=abs(updated['infiltration_heat_transfer_w_k']-pressure['infiltration_heat_transfer_w_k'])*abs(h.temperature_c-air)
        if temperature_error<1e-7 and flow_error<1e-6:
            l['pressure_hour_audit']=dict(temperature_error_k=temperature_error,flow_heat_error_w=flow_error,
                mass_balance_error_kg_h=updated['mass_balance_error_kg_h'],iterations=iteration)
            return result
        delta=air-guess
        relaxation=.5 if previous_delta is not None and delta*previous_delta<0 and abs(delta)>.5*abs(previous_delta) else 1.
        guess+=relaxation*delta;previous_delta=delta
    raise ArithmeticError(f'D.2: tlaková a tepelná bilance zóny {z.id} nekonvergovala v hodině {n+1}.')


def calculate(case,*,include_hourly=False,boundary_conduction_trace=None,exterior_conduction_cuts=None,
              exterior_bridge_cuts=None,buffer_connection_cuts=None,boundary_temperature_trace=None,
              pressure_infiltration_heat_cuts=None,active_outdoor_air_heat_cuts=None):
    validate_supported(case)
    trace=boundary_conduction_trace or {}
    temperature_trace=boundary_temperature_trace or {}
    from . import epb_building
    physical_sha=hashlib.sha256(case.model_dump_json().encode()).hexdigest()
    cuts,zone_bridge_masks,_,buffer_masks,pressure_masks,cut_sha=penb_boundary_intervention.validate(
        case,exterior_conduction_cuts,exterior_bridge_cuts,buffer_connection_cuts,pressure_infiltration_heat_cuts,
        active_outdoor_air_heat_cuts)
    active_air_by_zone=penb_boundary_intervention.active_air_by_zone(
        penb_boundary_intervention.active_air_cuts(case,active_outdoor_air_heat_cuts))
    input_sha=penb_boundary_intervention.input_identity(physical_sha,cut_sha)
    grounds={z.id:g for z in case.zones if (g:=_ground(z)) is not None}
    zone_index={z.id:i for i,z in enumerate(case.zones)}
    locals_={z.id:_local(z,case,grounds) for z in case.zones}
    for local in locals_.values():
        local['conduction_cuts']=cuts
        local['bridge_cut_mask']=zone_bridge_masks.get(local['zone'].id,())
        local['pressure_cut_mask']=pressure_masks.get(local['zone'].id,())
        local['active_air_cuts']=active_air_by_zone.get(local['zone'].id)
        local['cut_nodes']=[(node,s.area_m2*coefficient,cuts[s.id])
            for s,node,coefficient,_ in local['outside'] if s.id in cuts]
    if sum(l['full_nodes'] for l in locals_.values())>2500:
        raise ValueError('D.2 previous_surface podporuje nejvýše2500 lokálních uzlů včetně předepsaných povrchů.')
    coupling=_audit(case,locals_);capacity_audit=penb_capacity.inventory(case)
    capacity_audit['local_algorithm_states']=dict(accounting_scope=ACCOUNTING,
        active_total_j_k=float(sum(l['capacity'].sum() for l in locals_.values())),
        prescribed_remote_surface_capacity_excluded_j_k=sum(c['prescribed_surface_capacity_j_k'] for l in locals_.values() for c in l['copies']),
        physical_inventory_above_counts_each_partition_once=True,ground_soil_in_active_total=bool(grounds))
    initial_audit=dict(air_temperature_c={zid:float(l['old'][0]) for zid,l in locals_.items()},
        local_copies=[dict(partition_id=c['partition'].id,zone_id=zid,side=c['side'],
            active_node_temperatures_c=l['old'][c['first']:c['last']+1].tolist())
            for zid,l in locals_.items() for c in l['copies']],first_prescribed_surfaces_c=[])
    directed=case.directed_airflow;airflow_audit=directed.audit(zone_index) if directed is not None else None
    order=airflow_audit['zone_order'] if directed is not None else list(locals_)
    monthly=[dict(month=m,heating_need_kwh=0.,cooling_need_kwh=0.) for m in range(1,13)]
    per_zone={z.id:dict(id=z.id,name=z.name,annual_heating_need_kwh=0.,annual_cooling_need_kwh=0.,
        unmet_heating_hours=0,unmet_cooling_hours=0,maximum_heating_shortfall_k=0.,maximum_cooling_excess_k=0.,
        monthly=[dict(month=m,heating_need_kwh=0.,cooling_need_kwh=0.) for m in range(1,13)]) for z in case.zones}
    balance={k:0. for k in ['heating_kwh','cooling_kwh','internal_gains_kwh','transmitted_solar_kwh',
        'external_boundary_net_kwh','lagged_partition_boundary_net_kwh','storage_change_kwh']}
    flow_keys=list(FLOW_KEYS)
    if any(z.signed_room_system_heat is not None for z in case.zones):flow_keys.append('signed_room_system_heat_net_kwh')
    flow_months=[dict(month=m,**{k:0. for k in flow_keys}) for m in range(1,13)]
    surface_flows={(zid,s.id):dict(zone_id=zid,surface_id=s.id,boundary=s.boundary,conduction_net_kwh=0.,
        absorbed_solar_kwh=0.,longwave_sky_net_kwh=0.,net_kwh=0.) for zid,l in locals_.items() for s,_,_,_ in l['outside']}
    reports={z.id:[dict(month=m,hours=0,air_sum_c=0.,operative_sum_c=0.,outdoor_sum_c=0.,
        global_horizontal_sum_w_m2=0.,global_horizontal_available=True,**{k:0. for k in REPORT_KEYS},
        modes={mode:dict(hours=0,**{k:0. for k in REPORT_KEYS}) for mode in ['heating','cooling','free']}) for m in range(1,13)] for z in case.zones}
    original_ventilation=[z for z in case.zones if z.active_ground_airflow_seed is None]
    recovery={z.id:dict(model=z.ventilation_heat_recovery.model_dump(mode='json'),recovered_heat_kwh=0.,
        mechanical_net_heat_kwh=0.,operating_hours=0,full_normative_validation=False) for z in original_ventilation if z.ventilation_heat_recovery is not None}
    reference_recovery=penb_reference_ventilation.audit_rows(original_ventilation)
    supply_audit=penb_supply_air.audit_rows(original_ventilation)
    passive_audit=penb_passive_heat_recovery.audit_rows(original_ventilation)
    active_ahu_audit=penb_active_ahu_models.audit_rows(case.zones)
    buffer_audit={b.id:dict(model=b.model_dump(mode='json'),maximum_algebraic_balance_error_w=0.,limited_hours=0,annual_limiting_reduction_kwh=0.) for b in case.external_unconditioned}
    pressure_audit=dict(thermal_feedback_integrated=any(l['pressure_solver'] is not None for l in locals_.values()),
        maximum_temperature_iteration_error_k=0.,maximum_flow_heat_iteration_error_w=0.,maximum_mass_balance_error_kg_h=0.,
        maximum_iterations=0,source_basis={z.id:z.pressure_infiltration.model_dump(mode='json') for z in case.zones if z.pressure_infiltration is not None},full_normative_validation=False)
    if any(penb_duct_native.selected(z) for z in case.zones):
        pressure_audit['known_duct_airflow']=penb_duct_native.audit(case.zones)
    if pressure_masks:
        pressure_audit['thermal_intervention']=penb_boundary_intervention.pressure_cut_audit(pressure_masks)
    hourly=[];partition_hourly=[];max_matrix=max_local=max_global=max_partition=max_air=max_lag=0.
    stabilized=case.surface_boundary_iteration is not None
    iteration_maximum=0;surface_mismatch_maximum=power_mismatch_maximum=0.
    surface_keys=[(c['partition'].id,c['side']) for l in locals_.values() for c in l['copies']]
    receiving_g={key:0. for key in surface_keys}
    for l in locals_.values():
        for c in l['copies']:
            key=(c['partition'].id,c['other_side']);receiving_g[key]=max(receiving_g[key],c['boundary_conductance_w_k'])
    for n in range(9504):
        first_hour=case.zones[0].hours[n]
        previous_operative={key:float(l['operative']@l['old']) for key,l in locals_.items()}
        buffer_rows={b.id:penb_boundary_intervention.buffer_step(b,first_hour.month,n,first_hour.temperature_c,
            {key:previous_operative[key] for key in b.zone_conductance_w_k},buffer_masks.get(b.id,{}))
            for b in case.external_unconditioned}
        for b in case.external_unconditioned:
            row=buffer_rows[b.id];target=buffer_audit[b.id]
            target['maximum_algebraic_balance_error_w']=max(target['maximum_algebraic_balance_error_w'],row['unlimited_algebraic_balance_error_w'])
            if n>=744:
                target['limited_hours']+=int(row['limiting_reduction_w']>1e-9)
                target['annual_limiting_reduction_kwh']+=row['limiting_reduction_w']/1000.
        # Freeze ALL solid boundaries before any current-hour zone solve.
        previous_faces={(c['partition'].id,c['side']):float(l['old'][c['last']]) for l in locals_.values() for c in l['copies']}
        if n==0:
            initial_audit['first_prescribed_surfaces_c']=[dict(partition_id=c['partition'].id,
                zone_id=zid,temperature_c=previous_faces[c['partition'].id,c['other_side']])
                for zid,l in locals_.items() for c in l['copies']]
        if stabilized:
            from .penb_surface_relaxation import solve as relax_surfaces
            def evaluate_surfaces(guess):
                applied=dict(zip(surface_keys,guess));states={};solutions={}
                for zid in order:
                    solution=_hour_solution(locals_[zid],case,n,states,applied,buffer_rows)
                    states[zid]=solution[0];solutions[zid]=solution
                own={(c['partition'].id,c['side']):float(states[zid][c['last']])
                    for zid,l in locals_.items() for c in l['copies']}
                return [own[key] for key in surface_keys],(solutions,applied)
            (solved,previous_faces),iteration=relax_surfaces(
                [previous_faces[key] for key in surface_keys],
                [receiving_g[key] for key in surface_keys],evaluate_surfaces,case.surface_boundary_iteration)
            iteration_maximum=max(iteration_maximum,iteration['iterations'])
            surface_mismatch_maximum=max(surface_mismatch_maximum,iteration['maximum_surface_mismatch_k'])
            power_mismatch_maximum=max(power_mismatch_maximum,iteration['maximum_boundary_mismatch_w'])
        current={};data={};contacts={p.id:dict(id=p.id,zone_a=p.zone_a,zone_b=p.zone_b,copies=[],
            into_a_w=0.,into_b_w=0.,storage_change_w=0.,distributed_gains_w=0.,
            lagged_boundary_net_w=0.,balance_error_w=0.,physical_storage_change_w=None,accounting_scope=ACCOUNTING) for p in case.partitions}
        for zid in order:
            l=locals_[zid];z=l['zone'];h=z.hours[n];old=l['old'];capacity=l['capacity']
            (actual,q,gain_base,gvec,background,recovery_force,supply_force,directed_rhs,outgoing,mechanical,boundaries,rhs,solar,bridge_conductance) = (solved[zid] if stabilized else _hour_solution(l,case,n,current,previous_faces,buffer_rows))
            current[zid]=actual;rad=float(l['radiant']@actual);top=float(l['operative']@actual);controlled=float(l['control']@actual)
            if l['pressure_hour_audit'] is not None:
                pa=l['pressure_hour_audit']
                for target,source in [('maximum_temperature_iteration_error_k','temperature_error_k'),('maximum_flow_heat_iteration_error_w','flow_heat_error_w'),('maximum_mass_balance_error_kg_h','mass_balance_error_kg_h'),('maximum_iterations','iterations')]:
                    pressure_audit[target]=max(pressure_audit[target],pa[source])
            passive_step=penb_passive_heat_recovery.step(z,h,n,float(actual[0])) if zid in passive_audit else None
            face_gain=gain_base+gvec*q
            matrix_error=float(np.max(abs(l['matrix']@actual-rhs-gvec*q)))
            ve=background*(h.temperature_c-actual[0])+recovery_force+supply_force+directed_rhs-outgoing*actual[0]-penb_active_ahu_models.convective_feedback_conductance(z,n)*actual[0]
            bridge=bridge_conductance*(h.temperature_c-actual[0])
            bridge+=sum(b.junction_conductance_w_k.get(zid,0.)*(buffer_rows[b.id]['temperature_c']-actual[0])
                for b in case.external_unconditioned if zid not in buffer_rows[b.id].get('disconnected_zones',()))
            external=ve+bridge;lag=0.
            explicit_room_heat=sum(penb_signed_room_heat.hour(z,n)) if z.signed_room_system_heat is not None else 0.
            if z.signed_room_system_heat is not None:external+=explicit_room_heat
            for (s,node,_,_),(tb,extra,coefficient) in zip(l['outside'],boundaries):external+=s.area_m2*(coefficient*(tb-actual[node])+extra)
            for c in l['copies']:
                p=c['partition'];side=c['side'];first,last=c['first'],c['last']
                prescribed=previous_faces[p.id,c['other_side']]
                incoming=c['boundary_conductance_w_k']*(prescribed-actual[first]);lag+=incoming
                stored=float(capacity[first:last+1]@(actual[first:last+1]-old[first:last+1]))/3600
                flux=p.area_m2*(getattr(p,'hci_'+side+'_w_m2k')*(actual[last]-actual[0])+getattr(p,'hri_'+side+'_w_m2k')*(actual[last]-rad))
                distributed=float(face_gain[last]);error=float(abs(stored+flux-distributed-incoming))
                max_partition=max(max_partition,error);contact=contacts[p.id]
                contact['into_'+side+'_w']=float(flux);contact['storage_change_w']+=stored;contact['distributed_gains_w']+=distributed
                contact['lagged_boundary_net_w']+=float(incoming);contact['balance_error_w']=max(contact['balance_error_w'],error)
                contact['copies'].append(dict(zone_id=zid,side=side,own_surface_temperature_c=float(actual[last]),
                    **({'iterated_neighbour_surface_c':prescribed} if stabilized else {'previous_neighbour_surface_c':prescribed}),active_node_temperatures_c=actual[first:last+1].tolist(),
                    incoming_boundary_w=float(incoming),storage_change_w=stored,into_room_w=float(flux),balance_error_w=error))
            storage=float(capacity@(actual-old))/3600
            error=abs(storage-external-lag-h.internal_gains_w-solar-q)
            tr=sum(float(face_gain[node])-area*(hc*(actual[node]-actual[0])+hr*(actual[node]-rad)) for node,area,hc,hr in l['faces'])
            storage_air=float(capacity[0]*(actual[0]-old[0])/3600)
            air_error=abs(storage_air-(-tr+ve+bridge+h.internal_gains_w+solar+q))
            if z.signed_room_system_heat is not None:
                air_error=abs(storage_air-(-tr+ve+bridge+h.internal_gains_w+solar+q+explicit_room_heat))
            max_matrix=max(max_matrix,matrix_error);max_local=max(max_local,error);max_air=max(max_air,air_error)
            if not np.isfinite(actual).all() or max(matrix_error,error,air_error,max_partition)>1e-4:
                raise ArithmeticError(f'D.2: neuzavřená lokální bilance zóny {zid} v hodině {n+1}; matice {matrix_error}, energie {error} W.')
            data[zid]=dict(h=h,q=float(q),top=top,controlled=controlled,rad=rad,ve=float(ve),bridge=float(bridge),external=float(external),
                lag=float(lag),storage=storage,solar=float(solar),tr=float(tr),storage_air=storage_air,
                boundaries=boundaries,mechanical=mechanical,recovery_force=recovery_force,background=background,passive_step=passive_step)
        sum_lag=sum(d['lag'] for d in data.values());max_lag=max(max_lag,abs(sum_lag))
        global_error=abs(sum(d['storage']-d['external']-d['lag']-d['h'].internal_gains_w-d['solar']-d['q'] for d in data.values()))
        max_global=max(max_global,global_error)
        if n>=744:
            month=case.zones[0].hours[n].month-1;flows=flow_months[month]
            for zid,d in data.items():
                l=locals_[zid];z=l['zone'];h=d['h'];actual=current[zid];q=d['q']
                if l['pressure_hour_audit'] is not None and (intervention := l['pressure_hour_audit'].get('thermal_intervention_flow')):
                    penb_boundary_intervention.record_pressure_cut(pressure_audit['thermal_intervention'][zid],intervention)
                if z.signed_room_system_heat is not None:
                    flows['signed_room_system_heat_net_kwh']=flows.get('signed_room_system_heat_net_kwh',0.)+sum(penb_signed_room_heat.hour(z,n))/1000
                flows['ventilation_net_kwh']+=d['ve']/1000;flows['thermal_bridges_net_kwh']+=d['bridge']/1000
                flows['lagged_partition_boundary_net_kwh']+=d['lag']/1000
                for (s,node,_,_),(tb,extra,coefficient) in zip(l['outside'],d['boundaries']):
                    conduction_w=s.area_m2*coefficient*(tb-actual[node])
                    if s.id in trace:trace[s.id].append(float(conduction_w))
                    if s.id in temperature_trace:temperature_trace[s.id].append(float(tb))
                    conduction=conduction_w/1000
                    absorbed=s.area_m2*s.solar_absorptance*h.irradiation_w_m2[s.solar_plane]/1000 if s.boundary=='outdoors' else 0.
                    sky=-s.area_m2*s.sky_view*s.hre_w_m2k*z.sky_temperature_difference_k/1000 if s.boundary=='outdoors' else 0.
                    for key,value in [('surface_conduction_net_kwh',conduction),('absorbed_solar_kwh',absorbed),('longwave_sky_net_kwh',sky)]:flows[key]+=value
                    row=surface_flows[zid,s.id];row['conduction_net_kwh']+=float(conduction);row['absorbed_solar_kwh']+=float(absorbed);row['longwave_sky_net_kwh']+=float(sky);row['net_kwh']+=float(conduction+absorbed+sky)
                report=reports[zid][month];report['hours']+=1;report['air_sum_c']+=actual[0];report['operative_sum_c']+=d['top'];report['outdoor_sum_c']+=h.temperature_c
                report['global_horizontal_sum_w_m2']+=h.irradiation_w_m2.get('HOR',0.);report['global_horizontal_available'] &= 'HOR' in h.irradiation_w_m2
                mode='heating' if q>1e-7 else 'cooling' if q<-1e-7 else 'free';report['modes'][mode]['hours']+=1
                values=dict(transmission_loss_kwh=d['tr']/1000,ventilation_loss_kwh=-d['ve']/1000,thermal_bridges_loss_kwh=-d['bridge']/1000,
                    internal_gains_kwh=h.internal_gains_w/1000,solar_gains_kwh=d['solar']/1000,air_furniture_storage_kwh=d['storage_air']/1000,
                    heating_kwh=max(0.,q)/1000,cooling_kwh=max(0.,-q)/1000)
                if z.signed_room_system_heat is not None:
                    values['signed_room_system_heat_kwh']=sum(penb_signed_room_heat.hour(z,n))/1000
                    report.setdefault('signed_room_system_heat_kwh',0.)
                    for mode_values in report['modes'].values():mode_values.setdefault('signed_room_system_heat_kwh',0.)
                for key,value in values.items():report[key]+=float(value);report['modes'][mode][key]+=float(value)
                row=per_zone[zid];heat=max(0.,q)/1000;cool=max(0.,-q)/1000
                for target in [row,row['monthly'][month]]:
                    target['annual_heating_need_kwh' if target is row else 'heating_need_kwh']+=heat
                    target['annual_cooling_need_kwh' if target is row else 'cooling_need_kwh']+=cool
                shortfall=max(0.,h.heating_setpoint_c-d['controlled']) if h.heating_enabled and z.heating_capacity_w>0 else 0.
                excess=max(0.,d['controlled']-h.cooling_setpoint_c) if h.cooling_enabled and z.cooling_capacity_w>0 else 0.
                row['unmet_heating_hours']+=int(shortfall>1e-6);row['unmet_cooling_hours']+=int(excess>1e-6)
                row['maximum_heating_shortfall_k']=max(row['maximum_heating_shortfall_k'],shortfall);row['maximum_cooling_excess_k']=max(row['maximum_cooling_excess_k'],excess)
                monthly[month]['heating_need_kwh']+=heat;monthly[month]['cooling_need_kwh']+=cool
                for key,value in dict(heating_kwh=max(0.,q),cooling_kwh=max(0.,-q),internal_gains_kwh=h.internal_gains_w,
                    transmitted_solar_kwh=d['solar'],external_boundary_net_kwh=d['external'],lagged_partition_boundary_net_kwh=d['lag'],storage_change_kwh=d['storage']).items():balance[key]+=float(value)/1000
                if zid in recovery:
                    model=z.ventilation_heat_recovery;extract=actual[0] if model.extract_temperature_basis=='current_air' else l['old'][0]
                    recovered=d['mechanical']*model.sensible_efficiency*(extract-h.temperature_c)
                    recovery[zid]['recovered_heat_kwh']+=float(recovered)/1000
                    recovery[zid]['mechanical_net_heat_kwh']+=float(d['mechanical']*(h.temperature_c-actual[0])+recovered)/1000
                    recovery[zid]['operating_hours']+=int(h.mechanical_airflow_m3_h>0)
                if zid in reference_recovery:
                    penb_reference_ventilation.accumulate(reference_recovery[zid],z,h,l['old'][0],actual[0])
                if zid in supply_audit:
                    penb_supply_air.accumulate(supply_audit[zid],z,h,n,float(actual[0]))
                if zid in passive_audit:
                    penb_passive_heat_recovery.accumulate(passive_audit[zid],z,h,n,float(actual[0]),row=d['passive_step'])
                if zid in active_ahu_audit:
                    penb_active_ahu_models.accumulate(active_ahu_audit[zid],z,h,n,float(actual[0]))
            if include_hourly:
                hourly.append(dict(zones={zid:dict(power_w=d['q'],operative_temperature_c=d['top'],air_temperature_c=float(current[zid][0]),radiant_temperature_c=d['rad'],
                    **(dict(controlled_temperature_c=d['controlled']) if locals_[zid]['zone'].temperature_control is not None else {}),
                    **(dict(passive_supply_temperature_c=d['passive_step']['supply_c'],
                        passive_return_hr_temperature_c=d['passive_step']['return_hr_c']) if d['passive_step'] is not None else {})) for zid,d in data.items()},external_unconditioned=buffer_rows))
                partition_hourly.append(list(contacts.values()))
        # No current solve may change any other zone's frozen solid boundary.
        for zid,l in locals_.items():l['old']=current[zid]
    for months in reports.values():
        for row in months:
            for name,source in [('mean_air_c','air_sum_c'),('mean_operative_c','operative_sum_c'),('mean_outdoor_c','outdoor_sum_c'),('mean_global_horizontal_w_m2','global_horizontal_sum_w_m2')]:row[name]=float(row.pop(source)/row['hours'])
            if not row['global_horizontal_available']:row['mean_global_horizontal_w_m2']=None
    if stabilized:
        coupling.update(strong_interaction_relaxation_implemented=True,
            previous_hour_surface_used_as_initial_guess=True,annex_d_previous_hour_boundary_implemented=False,
            implementation='zone_local_full_copies_with_relaxed_current_surface_fixed_point',
            surface_boundary_iteration=case.surface_boundary_iteration.model_dump(mode='json'),
            maximum_surface_iterations=iteration_maximum,maximum_surface_mismatch_k=surface_mismatch_maximum,
            maximum_boundary_mismatch_w=power_mismatch_maximum,
            legacy_lagged_boundary_output_keys_mean='iterated local-copy boundary reservoirs; not previous-hour prescribed boundaries',
            warning='D.2 note2: lokální celé stavové kopie s iterací povrchů a výslovným relaxačním činitelem; kapacitní stav předchozí hodiny je během iterace neměnný. Česká přípustnost volby a nezávislá přejímka se posuzují samostatně.')
    implementation=hashlib.sha256(epb_building.IMPLEMENTATION_SHA256.encode()+Path(__file__).read_bytes()).hexdigest()
    return dict(engine=VERSION,implementation_sha256=implementation,runtime=epb_research.RUNTIME,input_sha256=input_sha,
        source_basis=case.source_basis.model_dump(),scope=case.scope,capacity_audit=capacity_audit,coupling_audit=coupling,
        initial_state_audit=initial_audit,
        balance_accounting_scope=ACCOUNTING,partition_balance_scope='per_local_copy_including_prescribed_boundary_reservoir',
        annual_heating_need_kwh=sum(r['heating_need_kwh'] for r in monthly),annual_cooling_need_kwh=sum(r['cooling_need_kwh'] for r in monthly),
        monthly=monthly,zones=[per_zone[z.id] for z in case.zones],partitions=[p.model_dump() for p in case.partitions],
        internal_masses=[p.model_dump() for p in case.internal_masses],air_links=[],thermal_links=[],
        directed_airflow=directed.model_dump(mode='json') if directed is not None else None,directed_airflow_audit=airflow_audit,
        heat_recovery_audit=recovery,reference_ventilation_recovery_audit=reference_recovery,
        **(dict(ventilation_supply_audit=supply_audit) if supply_audit else {}),external_unconditioned_audit=buffer_audit,grounds=grounds,
        **(dict(active_ahu_supply_audit=active_ahu_audit) if active_ahu_audit else {}),
        **(dict(signed_room_system_heat_audit=penb_signed_room_heat.audit(case.zones))
            if any(z.signed_room_system_heat is not None for z in case.zones) else {}),
        **(dict(passive_heat_recovery_audit=passive_audit) if passive_audit else {}),
        pressure_airflow_audit=pressure_audit,
        maximum_matrix_residual_w=float(max_matrix),maximum_local_zone_balance_error_w=float(max_local),maximum_whole_zone_balance_error_w=float(max_global),
        maximum_partition_balance_error_w=max_partition,maximum_control_iterations=1,
        maximum_lagged_partition_boundary_net_w=max_lag,annual_balance=balance,hours_calculated=8760,warmup_hours=744,
        monthly_zone_balance=dict(zones=reports,maximum_hourly_balance_error_w=max_air,source_locator='ISO52016 D.2 zone-local own-face air balance',
            mode_definition='Actual hourly power sign; free hours separate; not monthly utilization factors',utilized_gain_factors_computed=False,full_czech_section_E_validated=False),
        boundary_flow_audit=dict(accounting_scope=ACCOUNTING,sign_convention='Positive into zone-local algorithm states; delayed partition reservoirs are separate from real external boundaries.',
            annual={k:float(sum(row[k] for row in flow_months)) for k in flow_keys},monthly=flow_months,surfaces=list(surface_flows.values()),
            scope='Zone-local algorithm storage and lagged boundary reservoirs; not unique physical shared-wall storage or normative utilized gains.'),
        hourly=hourly if include_hourly else None,partition_hourly=partition_hourly if include_hourly else None,
        **(dict(boundary_conduction_hourly_w=trace) if trace else {}),
        **(dict(boundary_temperature_hourly_c=temperature_trace) if temperature_trace else {}),
        **(dict(exterior_conduction_cut_sha256=cut_sha) if cut_sha is not None else {}),
        energyplus_used=False,excel_or_vba_executed=False,can_issue=False,full_czech_penb_validated=False,
        warnings=[coupling['warning'],'Fyzický inventář příček je jednou; plné lokální stavové kopie se v inventáři nesčítají.',
            'Počáteční stavy plných lokálních kopií jsou průměrem výslovných počátečních teplot obou zón; prosinec je inicializace.',
            'Uzavření lokální bilance neověřuje úplný český PENB ani nezávislé roční srovnání.']+
            [f'{key}: {warning}' for key,ground in grounds.items() for warning in ground['warnings']])
