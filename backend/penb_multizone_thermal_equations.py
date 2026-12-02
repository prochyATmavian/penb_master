"""Independent full-case two-zone D-family recurrence; no producer/artifact imports.

Selectors address numeric rows of one whole-case operator. They do not construct
smaller building models, projects, assessments, or reference buildings.
"""
from copy import deepcopy
import hashlib
import math
import warnings

import numpy as np
from scipy.linalg import lu_factor, lu_solve, LinAlgWarning

EPS = 2.0 ** -52
CONTROL_W = 1e-7
CONTROL_K = 1e-8
STEPS = 9504
WARMUP = 744
MONTH_HOURS = (744,672,744,720,744,720,744,744,720,744,720,744)

class Rejected(ValueError):
    def __init__(self, code, detail=None):
        self.code, self.detail = code, detail
        super().__init__(code + (': ' + str(detail) if detail is not None else ''))

def require(condition, code, detail=None):
    if not bool(condition):
        raise Rejected(code, detail)

def finite(value, code, low=None, high=None):
    require(isinstance(value, (int,float)) and not isinstance(value,bool) and math.isfinite(value), code)
    require(low is None or value >= low, code)
    require(high is None or value <= high, code)
    return value

def build(physical):
    require(physical['partition_coupling'] == 'uncoupled_iso52016', 'assembly_domain_rejected', "physical['partition_coupling'] == 'uncoupled_iso52016'")
    require(len(physical['zones']) == 2 and physical['partitions'], 'assembly_domain_rejected', "len(physical['zones']) == 2 and physical['partitions']")
    require(not any((physical[k] for k in ('internal_masses', 'air_links', 'thermal_links', 'external_unconditioned'))), 'assembly_domain_rejected', "not any((physical[k] for k in ('internal_masses', 'air_links', 'thermal_links', 'external_unconditioned')))")
    require(physical.get('directed_airflow') is None, 'assembly_domain_rejected', "physical.get('directed_airflow') is None")
    zones = deepcopy(physical['zones'])
    zi = {z['id']: i for (i, z) in enumerate(zones)}
    cuts = []
    for z in zones:
        require(not z['unconditioned'] and z['cooling_capacity_w'] == 0, 'assembly_domain_rejected', "not z['unconditioned'] and z['cooling_capacity_w'] == 0")
        require(all((z.get(k) is None for k in ('ground', 'ground_hourly_interface', 'ground_source_packages', 'pressure_infiltration', 'active_ahu_supply', 'ventilation_supply_profile', 'passive_balanced_heat_recovery', 'ventilation_heat_recovery'))), 'assembly_domain_rejected', "all((z.get(k) is None for k in ('ground', 'ground_hourly_interface', 'ground_source_packages', 'pressure_infiltration', 'active_ahu_supply', 'ventilation_supply_profile', 'passive_balanced_heat_recovery', 'ventilation_heat_recovery')))")
        require(z.get('reference_ventilation_recovery') is None or z['reference_ventilation_recovery']['sensible_efficiency'] == 0.0, 'assembly_domain_rejected', "z.get('reference_ventilation_recovery') is None or z['reference_ventilation_recovery']['sensible_efficiency'] == 0.0")
        require(len(z['hours']) == 9504, 'assembly_domain_rejected', "len(z['hours']) == 9504")
        require(all((h['mechanical_airflow_m3_h'] == 0.0 and (not h['cooling_enabled']) for h in z['hours'])), 'assembly_domain_rejected', "all((h['mechanical_airflow_m3_h'] == 0.0 and (not h['cooling_enabled']) for h in z['hours']))")
        require(all((s['boundary'] in ('outdoors', 'adiabatic') and s.get('nodal_conductance') is None for s in z['surfaces'])), 'assembly_domain_rejected', "all((s['boundary'] in ('outdoors', 'adiabatic') and s.get('nodal_conductance') is None for s in z['surfaces']))")
    for p in physical['partitions']:
        require(p['kind'] == 'opaque' and p['mass_class'] == 'D', 'assembly_domain_rejected', "p['kind'] == 'opaque' and p['mass_class'] == 'D'")
        for side in ('a', 'b'):
            z = zones[zi[p['zone_' + side]]]
            s = dict(id='cut_' + hashlib.sha256((p['id'] + '_' + side).encode()).hexdigest()[:24], kind='opaque', boundary='adiabatic', area_m2=p['area_m2'], resistance_m2k_w=p['resistance_m2k_w'] / 2, capacity_j_m2k=p['capacity_j_m2k'] / 2, mass_class='D', hci_w_m2k=p['hci_' + side + '_w_m2k'], hri_w_m2k=p['hri_' + side + '_w_m2k'], hce_w_m2k=0.0, hre_w_m2k=0.0, solar_absorptance=0.0, window_solar_transmittance=0.0, sky_view=0.0, solar_plane=next(iter(z['hours'][0]['irradiation_w_m2'])))
            z['surfaces'].append(s)
            cuts.append((z['id'], s['id']))
    nz = len(zones)
    N = nz + sum((2 if s['kind'] == 'window' else 5 for z in zones for s in z['surfaces']))
    (C, K, Kscale) = (np.zeros(N), np.zeros((N, N)), np.zeros((N, N)))
    (radiant, operative) = (np.zeros((nz, N)), np.zeros((nz, N)))
    owners = list(range(nz))
    blocks = [[i] for i in range(nz)]
    (surfaces, faces) = ([], [])
    start = nz

    def add(a, b, value):
        K[a, b] += value
        Kscale[a, b] += abs(value)
    for (i, z) in enumerate(zones):
        C[i] = z['floor_area_m2'] * z['air_furniture_capacity_j_m2k']
        local = []
        for s in z['surfaces']:
            (area, R) = (s['area_m2'], s['resistance_m2k_w'])
            require(area > 0.0 and R > 0.0, 'assembly_domain_rejected', 'area > 0.0 and R > 0.0')
            size = 2 if s['kind'] == 'window' else 5
            if size == 2:
                require(s['capacity_j_m2k'] == 0.0, 'assembly_domain_rejected', "s['capacity_j_m2k'] == 0.0")
                (caps, conductance) = ([0.0, 0.0], [area / R])
            else:
                require(s['kind'] == 'opaque' and s['mass_class'] == 'D', 'assembly_domain_rejected', "s['kind'] == 'opaque' and s['mass_class'] == 'D'")
                caps = [area * s['capacity_j_m2k'] * w for w in (0.125, 0.25, 0.25, 0.25, 0.125)]
                conductance = [area * g / R for g in (6.0, 3.0, 3.0, 6.0)]
            indices = list(range(start, start + size))
            C[indices] = caps
            owners.extend([i] * size)
            blocks[i].extend(indices)
            for (a, b, g) in zip(indices[:-1], indices[1:], conductance):
                add(a, a, g)
                add(b, b, g)
                add(a, b, -g)
                add(b, a, -g)
            (hc, hr) = (s['hci_w_m2k'], s['hri_w_m2k'])
            require(hc > 0.0 and hr > 0.0, 'assembly_domain_rejected', 'hc > 0.0 and hr > 0.0')
            local.append((indices[-1], area, hc, hr))
            coefficient = area * (s['hce_w_m2k'] + s['hre_w_m2k'])
            if s['boundary'] == 'adiabatic':
                require(coefficient == s['solar_absorptance'] == s['window_solar_transmittance'] == s['sky_view'] == 0.0, 'assembly_domain_rejected', "coefficient == s['solar_absorptance'] == s['window_solar_transmittance'] == s['sky_view'] == 0.0")
            add(start, start, coefficient)
            surfaces.append(dict(zone=i, zone_id=z['id'], surface=s, indices=indices, outer=start, inner=indices[-1], coefficient=coefficient, cut=(z['id'], s['id']) in cuts))
            start += size
        faces.append(local)
        require(len({f[3] for f in local}) == 1, 'assembly_domain_rejected', 'len({f[3] for f in local}) == 1')
        total = math.fsum((f[1] for f in local))
        for (node, area, hc, hr) in local:
            add(i, i, area * hc)
            add(i, node, -area * hc)
            add(node, i, -area * hc)
            add(node, node, area * (hc + hr))
            for (other, other_area, _, _) in local:
                add(node, other, -area * hr * other_area / total)
            radiant[i, node] = area / total
        add(i, i, z['thermal_bridges_w_k'])
        operative[i] = 0.5 * radiant[i]
        operative[i, i] = 0.5
    require(start == N and len(owners) == N, 'assembly_domain_rejected', 'start == N and len(owners) == N')
    D = C / 3600.0
    (base, base_scale) = (K + np.diag(D), Kscale + np.diag(abs(D)))
    owner = np.asarray(owners)
    cross = owner[:, None] != owner[None, :]
    require(np.count_nonzero(base[cross]) == 0, 'assembly_domain_rejected', 'np.count_nonzero(base[cross]) == 0')

    def gains(fractions):
        G = np.zeros((N, nz))
        for (i, f) in enumerate(fractions):
            require(0.0 <= f <= 1.0, 'assembly_domain_rejected', '0.0 <= f <= 1.0')
            G[i, i] = f
            G[:, i] += (1 - f) * radiant[i]
        return G
    static_gains = {name: gains([z[name] for z in zones]) for name in ('internal_convective_fraction', 'solar_convective_fraction', 'heating_convective_fraction', 'cooling_convective_fraction')}
    x_initial = np.asarray([zones[o]['initial_temperature_c'] for o in owners])
    k = 64 * N + 256
    gamma = k * EPS / (1 - k * EPS)
    return dict(zones=zones, N=N, C=C, D=D, K=K, base=base, base_scale=base_scale, radiant=radiant, operative=operative, owners=owner, blocks=blocks, surfaces=surfaces, faces=faces, gains=gains, static=static_gains, x_initial=x_initial, cross=cross, gamma=gamma, operation_ceiling=k)


def validate_domain(raw):
    require(type(raw) is dict, 'raw_whole_building_required')
    require(raw.get('partition_coupling') == 'uncoupled_iso52016', 'uncoupled_route_required')
    require(type(raw.get('zones')) is list and len(raw['zones']) == 2, 'exactly_two_zones_required')
    require(type(raw.get('partitions')) is list and len(raw['partitions']) > 0, 'physical_partition_required')
    for key in ('internal_masses','air_links','thermal_links','external_unconditioned'):
        require(type(raw.get(key)) is list and not raw[key], 'inactive_building_port_required', key)
    require(raw.get('directed_airflow') is None, 'strict_none_building_port', 'directed_airflow')
    ids = [z.get('id') for z in raw['zones']]
    require(all(type(v) is str and v for v in ids) and len(set(ids)) == 2, 'unique_source_zone_ownership')
    months = [12]*744 + [m for m,count in enumerate(MONTH_HOURS,1) for _ in range(count)]
    for i,z in enumerate(raw['zones']):
        require(z.get('unconditioned') is False and z.get('warmup_hours') == 744, 'conditioned_zone_warmup_required')
        for key in ('ground','ground_hourly_interface','ground_source_packages','pressure_infiltration',
                    'active_ahu_supply','ventilation_supply_profile','passive_balanced_heat_recovery','ventilation_heat_recovery'):
            require(z.get(key) is None, 'strict_none_zone_port', {'zone':ids[i],'port':key})
        rec=z.get('reference_ventilation_recovery')
        require(rec is None or (type(rec) is dict and finite(rec.get('sensible_efficiency'),'zero_reference_efficiency',0,0)==0), 'zero_equivalent_reference_recovery_only')
        for key in ('floor_area_m2','air_furniture_capacity_j_m2k','air_capacity_wh_m3k'):
            require(finite(z.get(key),'positive_zone_coefficient') > 0, 'positive_zone_coefficient',key)
        finite(z.get('heating_capacity_w'),'heating_capacity',0)
        finite(z.get('cooling_capacity_w'),'heating_only_capacity',0,0)
        finite(z.get('thermal_bridges_w_k'),'thermal_bridge',0)
        finite(z.get('initial_temperature_c'),'initial_temperature',-80,80)
        finite(z.get('sky_temperature_difference_k'),'sky_temperature',0)
        for key in ('internal_convective_fraction','solar_convective_fraction','heating_convective_fraction','cooling_convective_fraction'):
            finite(z.get(key),'gain_fraction',0,1)
        require(type(z.get('surfaces')) is list and z['surfaces'], 'surfaces_required')
        surface_ids=[s.get('id') for s in z['surfaces']]
        require(all(type(s) is str and s for s in surface_ids) and len(set(surface_ids))==len(surface_ids),'unique_surface_ownership')
        for s in z['surfaces']:
            require(s.get('boundary') in ('outdoors','adiabatic'),'outdoor_adiabatic_domain')
            require(s.get('nodal_conductance') is None,'strict_none_nodal_override')
            for key in ('buffer_id','ground_role','monthly_boundary_c','boundary_basis'):
                require(s.get(key) is None,'strict_none_surface_port',key)
            require(s.get('kind') in ('opaque','window'),'surface_family')
            require(s['kind']=='window' or s.get('mass_class')=='D','opaque_D_family_required')
            for key in ('area_m2','resistance_m2k_w','hci_w_m2k','hri_w_m2k'):
                require(finite(s.get(key),'positive_surface_coefficient')>0,'positive_surface_coefficient',key)
            finite(s.get('capacity_j_m2k'),'surface_capacity',0,0 if s['kind']=='window' else None)
            for key in ('hce_w_m2k','hre_w_m2k','solar_absorptance','window_solar_transmittance','sky_view'):
                finite(s.get(key),'external_coefficient',0,1 if key in ('solar_absorptance','window_solar_transmittance','sky_view') else None)
            if s['boundary']=='adiabatic':
                require(all(s[k]==0 for k in ('hce_w_m2k','hre_w_m2k','solar_absorptance','window_solar_transmittance','sky_view')), 'adiabatic_exterior_zero')
            else:
                require(s['hce_w_m2k']+s['hre_w_m2k']>0,'outdoor_film_positive')
        hs=z.get('hours')
        require(type(hs) is list and len(hs)==9504,'full_9504_clock_required')
        for n,h in enumerate(hs):
            require(type(h.get('month')) is int and type(h.get('hour_ending')) is int and h['month']==months[n] and h['hour_ending']==n%24+1,'canonical_source_clock',{'zone':ids[i],'hour':n})
            for key in ('temperature_c','heating_setpoint_c','cooling_setpoint_c'):
                finite(h.get(key),'finite_hour_temperature',-80,80)
            require(h['heating_setpoint_c'] <= h['cooling_setpoint_c'],'ordered_control_band')
            finite(h.get('airflow_m3_h'),'nonnegative_outdoor_airflow',0)
            finite(h.get('mechanical_airflow_m3_h'),'zero_mechanical_airflow',0,0)
            finite(h.get('reference_ventilation_airflow_m3_h'),'reference_airflow',0,h['airflow_m3_h'])
            require(type(h.get('heating_enabled')) is bool and h.get('cooling_enabled') is False,'heating_only_control')
            finite(h.get('internal_gains_w'),'finite_signed_internal_gain')
            if h.get('internal_convective_fraction') is not None:
                finite(h['internal_convective_fraction'],'hour_gain_fraction',0,1)
            require(type(h.get('irradiation_w_m2')) is dict and h['irradiation_w_m2'],'irradiation_map_required')
            for val in h['irradiation_w_m2'].values():finite(val,'nonnegative_irradiation',0)
            require(all(s['solar_plane'] in h['irradiation_w_m2'] for s in z['surfaces']),'solar_plane_clock_binding')
        require(hs[:744]==hs[-744:],'warmup_input_repeat_mismatch',ids[i])
    for n in range(9504):
        a,b=(z['hours'][n] for z in raw['zones'])
        require(a['temperature_c']==b['temperature_c'],'whole_case_outdoor_clock_binding',n)
        shared=set(a['irradiation_w_m2']) & set(b['irradiation_w_m2'])
        require(all(a['irradiation_w_m2'][key]==b['irradiation_w_m2'][key] for key in shared),'shared_irradiation_clock_binding',n)
    pids=[]
    for p in raw['partitions']:
        require(type(p.get('id')) is str and p['id'] not in pids,'unique_partition_id')
        pids.append(p['id'])
        require(p.get('zone_a') in ids and p.get('zone_b') in ids and p['zone_a']!=p['zone_b'],'partition_source_owner')
        require(p.get('kind')=='opaque' and p.get('mass_class')=='D','partition_D_family')
        for key in ('area_m2','resistance_m2k_w','hci_a_w_m2k','hri_a_w_m2k','hci_b_w_m2k','hri_b_w_m2k'):
            require(finite(p.get(key),'positive_partition_coefficient')>0,'positive_partition_coefficient',key)
        finite(p.get('capacity_j_m2k'),'partition_capacity',0)
    return raw


def validate_blocks(eq, matrix, gains=None, operative=None):
    require(matrix.shape==(eq['N'],eq['N']) and np.isfinite(matrix).all(),'finite_whole_matrix')
    require(np.count_nonzero(matrix[eq['cross']])==0,'nonzero_cross_owner_matrix')
    if gains is not None:
        require(gains.shape==(eq['N'],2) and np.isfinite(gains).all(),'finite_whole_gain_map')
        for i in range(2):require(np.count_nonzero(gains[eq['owners']!=i,i])==0,'nonzero_cross_owner_gain')
    if operative is not None:
        require(operative.shape==(2,eq['N']) and np.isfinite(operative).all(),'finite_whole_operative_map')
        for i in range(2):require(np.count_nonzero(operative[i,eq['owners']!=i])==0,'nonzero_cross_owner_observation')


def _inverse_bound(B):
    with warnings.catch_warnings():
        warnings.simplefilter('error', LinAlgWarning)
        try:
            factor=lu_factor(B,check_finite=True)
            inv=lu_solve(factor,np.eye(len(B)),check_finite=True)
        except (ValueError,LinAlgWarning) as exc:raise Rejected('singular_independent_block',str(exc)) from exc
    defect=np.eye(len(B))-B@inv
    # Neumann bound for the mathematical inverse, inflated for the residual product.
    g=len(B)*EPS/(1-len(B)*EPS)
    rho=float(np.linalg.norm(abs(defect)+g*(abs(B)@abs(inv)),ord=np.inf))
    require(math.isfinite(rho) and rho<1,'inverse_residual_certificate')
    delta=float(np.linalg.norm(inv,ord=np.inf))*rho/(1-rho)
    bound=abs(inv)+delta
    require(np.isfinite(bound).all(),'finite_inverse_bound')
    return factor,inv,bound


def _operator(eq,i,hve):
    idx=np.asarray(eq['blocks'][i]);A=eq['base'][np.ix_(idx,idx)].copy();S=eq['base_scale'][np.ix_(idx,idx)].copy()
    A[0,0]+=hve;S[0,0]+=abs(hve)
    D=eq['D'][idx];g=eq['static']['heating_convective_fraction'][idx,i];O=eq['operative'][i,idx]
    control_gain_bound=np.maximum(abs(g),abs(eq['static']['cooling_convective_fraction'][idx,i]))
    factor,inv,ib=_inverse_bound(A)
    u=lu_solve(factor,g);r=float(O@u)
    require(math.isfinite(r) and r>0,'nonpositive_own_control_response')
    B=np.zeros((len(idx)+1,len(idx)+1));B[:-1,:-1]=A;B[:-1,-1]=-g;B[-1,:-1]=O/r
    BS=abs(B);BS[:-1,:-1]=S
    _,bi,bib=_inverse_bound(B)
    DD=np.vstack((np.diag(D),np.zeros((1,len(D)))))
    dA=2*eq['gamma']*S;dB=2*eq['gamma']*BS
    def transition(B,inv,ib,scale,DD):
        T=inv@DD;eta=float(np.linalg.norm(ib@scale,ord=np.inf))
        require(eta<1 and math.isfinite(eta),'perturbation_inverse_certificate')
        v=ib@(abs(B@T-DD)+scale@abs(T)+2*eq['gamma']*abs(DD))
        error=v+(eta/(1-eta))*np.max(v,axis=0)[None,:]
        return T,abs(T)+error,eta
    tf,pf,ef=transition(A,inv,ib,dA,np.diag(D))
    ta,pa,ea=transition(B,bi,bib,dB,DD)
    return dict(idx=idx,A=A,S=S,D=D,g=g,O=O,factor=factor,u=u,r=r,B=B,BS=BS,
        free_inverse_bound=ib,active_inverse_bound=bib,free_transition=pf,active_transition=pa,control_gain_bound=control_gain_bound,
        free_eta=ef,active_eta=ea)


def predict(raw):
    validate_domain(raw)
    eq=build(raw)
    for G in eq['static'].values():validate_blocks(eq,eq['base'],G,eq['operative'])
    cut_capacity=math.fsum(math.fsum(eq['C'][s['indices']]) for s in eq['surfaces'] if s['cut'])
    original_capacity=math.fsum(p['area_m2']*p['capacity_j_m2k'] for p in raw['partitions'])
    require(abs(cut_capacity-original_capacity)<=eq['gamma']*max(1.,abs(original_capacity)),'physical_partition_capacity_conservation')
    require(sum(s['cut'] for s in eq['surfaces'])==2*len(raw['partitions']),'two_midplane_halves_per_physical_partition')
    N=eq['N'];X=np.zeros((9504,N));Q=np.zeros((9504,2));EX=np.zeros_like(X);EQ=np.zeros_like(Q)
    RHS=np.zeros_like(X);HV=np.zeros((9504,2));INT=np.zeros((9504,2));SOL=np.zeros((9504,2));FC=np.zeros_like(X)
    old=eq['x_initial'].copy();err=np.zeros(N);cache={};ambiguities=0;max_residual=0.
    for n in range(9504):
        hs=[z['hours'][n] for z in eq['zones']]
        I=np.array([h['internal_gains_w'] for h in hs]);GI=eq['gains']([z['internal_convective_fraction'] if h.get('internal_convective_fraction') is None else h['internal_convective_fraction'] for z,h in zip(eq['zones'],hs)])
        S=np.array([math.fsum(s['area_m2']*s['window_solar_transmittance']*h['irradiation_w_m2'][s['solar_plane']] for s in z['surfaces'] if s['boundary']=='outdoors') for z,h in zip(eq['zones'],hs)])
        hve=np.array([z['air_capacity_wh_m3k']*h['airflow_m3_h'] for z,h in zip(eq['zones'],hs)])
        forcing=np.zeros(N);forcing_scale=np.zeros(N)
        for i,(z,h) in enumerate(zip(eq['zones'],hs)):
            forcing[i]=(hve[i]+z['thermal_bridges_w_k'])*h['temperature_c']
            forcing_scale[i]=abs(hve[i]*h['temperature_c'])+abs(z['thermal_bridges_w_k']*h['temperature_c'])
        for item in eq['surfaces']:
            i,s=item['zone'],item['surface'];h=hs[i]
            sun=s['area_m2']*s['solar_absorptance']*h['irradiation_w_m2'][s['solar_plane']] if s['boundary']=='outdoors' else 0.
            sky=-s['area_m2']*s['sky_view']*s['hre_w_m2k']*eq['zones'][i]['sky_temperature_difference_k'] if s['boundary']=='outdoors' else 0.
            fixed=item['coefficient']*h['temperature_c']
            forcing[item['outer']]+=fixed+sun+sky;forcing_scale[item['outer']]+=abs(fixed)+abs(sun)+abs(sky)
        rhs=eq['D']*old+forcing+GI@I+eq['static']['solar_convective_fraction']@S
        rhs_scale=abs(eq['D']*old)+forcing_scale+abs(GI)@abs(I)+abs(eq['static']['solar_convective_fraction'])@abs(S)
        validate_blocks(eq,eq['base'],GI,eq['operative'])
        for i,(z,h) in enumerate(zip(eq['zones'],hs)):
            key=(i,float(hve[i]));op=cache.get(key)
            if op is None:op=cache.setdefault(key,_operator(eq,i,hve[i]))
            ix=op['idx'];b=rhs[ix];free=lu_solve(op['factor'],b);lower=h['heating_setpoint_c'];cap=z['heating_capacity_w'] if h['heating_enabled'] else 0.
            qraw=(lower-float(op['O']@free))/op['r'];power=min(cap,max(0.,qraw));state=free+op['u']*power
            require(np.isfinite(state).all() and math.isfinite(power),'finite_independent_prediction')
            afree=2*eq['gamma']*(op['S']@abs(free)+rhs_scale[ix])+abs(op['A']@free-b)+op['control_gain_bound']*CONTROL_W
            vf=op['free_inverse_bound']@afree
            lf=vf+(op['free_eta']/(1-op['free_eta']))*float(np.max(vf))
            za=np.r_[free+op['u']*qraw,qraw];ba=np.r_[b,lower/op['r']]
            sa=np.r_[rhs_scale[ix],abs(lower/op['r'])]
            aa=2*eq['gamma']*(op['BS']@abs(za)+sa)+abs(op['B']@za-ba)
            aa[:-1]+=op['control_gain_bound']*CONTROL_W;aa[-1]+=CONTROL_K/op['r']
            va=op['active_inverse_bound']@aa
            la=va+(op['active_eta']/(1-op['active_eta']))*float(np.max(va))
            ef=op['free_transition']@err[ix]+lf;ea=op['active_transition']@err[ix]+la
            qerr=float(ea[-1])+CONTROL_W
            if cap==0 or qraw < -qerr or qraw > cap+qerr:
                newerr=ef;qe=CONTROL_W+2*eq['gamma']*abs(power)
            elif qraw>qerr and qraw<cap-qerr:
                newerr=ea[:-1];qe=qerr
            else:
                # Integrating a continuous clipped affine map crosses at most its
                # two faces. Componentwise max encloses either Jacobian, locally.
                newerr=np.maximum(ef,ea[:-1]);qe=qerr;ambiguities+=1
            require(np.isfinite(newerr).all() and np.isfinite(qe),'finite_forward_error_enclosure')
            X[n,ix]=state;Q[n,i]=power;EX[n,ix]=newerr;EQ[n,i]=qe
            max_residual=max(max_residual,float(np.max(abs(op['A']@state-b-op['g']*power))))
        RHS[n]=rhs;HV[n]=hve;INT[n]=I;SOL[n]=S;FC[n]=GI@I+eq['static']['solar_convective_fraction']@S+eq['static']['heating_convective_fraction']@Q[n]
        old=X[n];err=EX[n]
    return dict(eq=eq,x=X,q=Q,x_error=EX,q_error=EQ,rhs=RHS,hve=HV,internal=INT,solar=SOL,face_gains=FC,
        prediction_steps=9504,reporting_steps=8760,initial_state=eq['x_initial'].copy(),ambiguity_steps=ambiguities,
        maximum_own_nodal_residual_w=max_residual,operator_patterns=len(cache))


def compare_thermal(pred, thermal):
    """Compare fresh predictions and independent physical reporting reductions.

    Error enclosures depend on inputs and this recurrence, never on target errors.
    Producer residual/audit flags cannot establish any acceptance result.
    """
    require(type(thermal) is dict,'thermal_mapping_required')
    eq=pred['eq'];X,Q,EX,EQ=(pred[k] for k in ('x','q','x_error','q_error'))
    gamma=eq['gamma'];k=eq['operation_ceiling']+2*9504+256;gr=k*EPS/(1-k*EPS)
    violations=[];counts={};maxima={};comparisons=0
    def bad(code,detail):
        counts[code]=counts.get(code,0)+1
        if len(violations)<50:violations.append(dict(code=code,**detail))
    def cmp(code,a,b,error=0.,scale=None,where=None,reduction=False):
        nonlocal comparisons
        comparisons+=1
        if not isinstance(a,(int,float)) or isinstance(a,bool) or not math.isfinite(a):
            bad(code,dict(where=where,reason='finite_numeric_output_required'));return
        allowance=float(error)+(gr if reduction else gamma)*max(1.,abs(b) if scale is None else scale)
        require(math.isfinite(allowance) and allowance>=0,'finite_comparison_budget')
        delta=abs(a-b);ratio=delta/allowance if allowance else (0. if delta==0 else math.inf)
        previous=maxima.setdefault(code,dict(max_error=0.,max_allowance=0.,max_ratio=0.))
        previous['max_error']=max(previous['max_error'],delta);previous['max_allowance']=max(previous['max_allowance'],allowance);previous['max_ratio']=max(previous['max_ratio'],ratio)
        if delta>allowance:bad(code,dict(where=where,error=delta,allowance=allowance))
    def exact(code,a,b,where=None):
        nonlocal comparisons
        comparisons+=1
        if type(a) is not type(b) or a!=b:bad(code,dict(where=where,expected=b,observed=a))
    require(type(thermal.get('hourly')) is list and len(thermal['hourly'])==8760,'full_hourly_results_required')
    require(type(thermal.get('zones')) is list and len(thermal['zones'])==2,'two_zone_results_required')
    outids=[v.get('id') for v in thermal['zones']];ids=[z['id'] for z in eq['zones']]
    require(set(outids)==set(ids) and len(set(outids))==2,'reported_zone_ownership')
    expected_surfaces={(v['zone_id'],v['surface']['id']) for v in eq['surfaces']}
    supplied_surfaces=thermal['boundary_flow_audit']['surfaces']
    require(type(supplied_surfaces) is list and len(supplied_surfaces)==len(expected_surfaces) and {(s['zone_id'],s['surface_id']) for s in supplied_surfaces}==expected_surfaces,'reported_surface_ownership')
    quantities=('transmission_loss_kwh','ventilation_loss_kwh','thermal_bridges_loss_kwh','internal_gains_kwh','solar_gains_kwh','air_furniture_storage_kwh','heating_kwh','cooling_kwh')
    V=np.zeros((8760,2,8));EV=np.zeros_like(V);M=np.zeros((8760,2),int)
    AIR=np.zeros((8760,2));RAD=np.zeros_like(AIR);OP=np.zeros_like(AIR);EAIR=np.zeros_like(AIR);ERAD=np.zeros_like(AIR);EOP=np.zeros_like(AIR)
    BV=np.zeros((8760,6));EBV=np.zeros_like(BV);FLOW=np.zeros((8760,5));EFLOW=np.zeros_like(FLOW)
    flowkeys=('ventilation_net_kwh','thermal_bridges_net_kwh','surface_conduction_net_kwh','absorbed_solar_kwh','longwave_sky_net_kwh')
    balancekeys=('heating_kwh','cooling_kwh','internal_gains_kwh','transmitted_solar_kwh','external_boundary_net_kwh','storage_change_kwh')
    surfvals={key:np.zeros((8760,4)) for key in expected_surfaces};surferrs={key:np.zeros((8760,4)) for key in expected_surfaces}
    own_nodal=0.;own_balance=0.;own_cut=0.
    for n in range(9504):
        old=eq['x_initial'] if n==0 else X[n-1];olderr=np.zeros(eq['N']) if n==0 else EX[n-1]
        hs=[z['hours'][n] for z in eq['zones']];rad=eq['radiant']@X[n];op=eq['operative']@X[n]
        er=abs(eq['radiant'])@EX[n]+2*gamma*(abs(eq['radiant'])@abs(X[n]));eo=abs(eq['operative'])@EX[n]+2*gamma*(abs(eq['operative'])@abs(X[n]))
        A=eq['base'].copy();A[np.arange(2),np.arange(2)]+=pred['hve'][n]
        residual=A@X[n]-pred['rhs'][n]-eq['static']['heating_convective_fraction']@Q[n]
        own_nodal=max(own_nodal,float(np.max(abs(residual))))
        require(np.max(abs(residual))<=1e-4,'independent_nodal_residual_ceiling',n)
        ext=[];ee=[];sunlist=[];skylist=[]
        for item in eq['surfaces']:
            i,s=item['zone'],item['surface'];h=hs[i];outer=item['outer']
            sun=s['area_m2']*s['solar_absorptance']*h['irradiation_w_m2'][s['solar_plane']] if s['boundary']=='outdoors' else 0.
            sky=-s['area_m2']*s['sky_view']*s['hre_w_m2k']*eq['zones'][i]['sky_temperature_difference_k'] if s['boundary']=='outdoors' else 0.
            cond=item['coefficient']*(h['temperature_c']-X[n,outer]);value=cond+sun+sky
            ce=item['coefficient']*EX[n,outer]+2*gamma*(abs(item['coefficient']*h['temperature_c'])+abs(item['coefficient']*X[n,outer]))
            se=2*gamma*abs(sun);ke=2*gamma*abs(sky)
            ext.append(value);ee.append(ce+se+ke);sunlist.append(sun);skylist.append(sky)
            if item['cut']:
                indices=item['indices'];stored=eq['C'][indices]*(X[n,indices]-old[indices])/3600
                conv=s['area_m2']*s['hci_w_m2k']*(X[n,item['inner']]-X[n,i]);rr=s['area_m2']*s['hri_w_m2k']*(X[n,item['inner']]-rad[i])
                cuterr=abs(math.fsum(stored)+conv+rr-pred['face_gains'][n,item['inner']]);own_cut=max(own_cut,cuterr)
                require(cuterr<=1e-4,'independent_cut_balance_ceiling',n)
            if n>=744:
                r=n-744;key=(item['zone_id'],s['id'])
                surfvals[key][r]=np.array([cond,sun,sky,value])/1000
                surferrs[key][r]=np.array([ce,se,ke,ce+se+ke])/1000
        whole_air=[];whole_airerr=[]
        for i,(z,h) in enumerate(zip(eq['zones'],hs)):
            idx=eq['blocks'][i];storage=math.fsum(eq['C'][idx]*(X[n,idx]-old[idx]))/3600
            air=(pred['hve'][n,i]+z['thermal_bridges_w_k'])*(h['temperature_c']-X[n,i])
            energy=storage-air-math.fsum(ext[j] for j,s in enumerate(eq['surfaces']) if s['zone']==i)-pred['internal'][n,i]-pred['solar'][n,i]-Q[n,i]
            own_balance=max(own_balance,abs(energy));require(abs(energy)<=1e-4,'independent_zone_energy_ceiling',n)
            require(Q[n,i]>=0 and Q[n,i]<=(z['heating_capacity_w'] if h['heating_enabled'] else 0),'independent_power_bounds')
            if 0<Q[n,i]<z['heating_capacity_w']:
                require(abs(op[i]-h['heating_setpoint_c'])<=CONTROL_K,'independent_heating_complementarity',n)
            whole_air.append(air);whole_airerr.append((pred['hve'][n,i]+z['thermal_bridges_w_k'])*EX[n,i]+2*gamma*(pred['hve'][n,i]+z['thermal_bridges_w_k'])*(abs(h['temperature_c'])+abs(X[n,i])))
            if n<744:continue
            r=n-744;AIR[r,i]=X[n,i];RAD[r,i]=rad[i];OP[r,i]=op[i];EAIR[r,i]=EX[n,i];ERAD[r,i]=er[i];EOP[r,i]=eo[i]
            observed=thermal['hourly'][r]
            require(type(observed) is dict and set(observed.get('zones',{}))==set(ids),'hourly_source_zone_ownership',r)
            observed=observed['zones'][z['id']]
            for field,val,budget in [('power_w',Q[n,i],EQ[n,i]),('air_temperature_c',X[n,i],EX[n,i]),('radiant_temperature_c',rad[i],er[i]),('operative_temperature_c',op[i],eo[i])]:
                cmp('hourly_'+field,observed.get(field),val,budget,where=[r,z['id']])
            tr=0.;tre=0.
            for item in eq['surfaces']:
                if item['zone']!=i:continue
                s=item['surface'];inner=item['inner'];a=s['area_m2'];hc=s['hci_w_m2k'];hr=s['hri_w_m2k'];fg=pred['face_gains'][n,inner]
                tr+=fg-a*(hc*(X[n,inner]-X[n,i])+hr*(X[n,inner]-rad[i]))
                tre+=abs(eq['static']['heating_convective_fraction'][inner,i])*EQ[n,i]+2*gamma*abs(fg)+a*(hc*(EX[n,inner]+EX[n,i])+hr*(EX[n,inner]+er[i]))+2*gamma*a*(hc*(abs(X[n,inner])+abs(X[n,i]))+hr*(abs(X[n,inner])+abs(rad[i])))
            hv=pred['hve'][n,i];tb=z['thermal_bridges_w_k'];airdelta=X[n,i]-h['temperature_c']
            vals=[tr,hv*airdelta,tb*airdelta,pred['internal'][n,i],pred['solar'][n,i],eq['C'][i]*(X[n,i]-old[i])/3600,Q[n,i],0.]
            budgets=[tre,hv*EX[n,i]+2*gamma*hv*(abs(X[n,i])+abs(h['temperature_c'])),tb*EX[n,i]+2*gamma*tb*(abs(X[n,i])+abs(h['temperature_c'])),2*gamma*abs(pred['internal'][n,i]),2*gamma*abs(pred['solar'][n,i]),eq['C'][i]*(EX[n,i]+olderr[i])/3600+2*gamma*eq['C'][i]*(abs(X[n,i])+abs(old[i]))/3600,EQ[n,i],0.]
            V[r,i]=np.array(vals)/1000;EV[r,i]=np.array(budgets)/1000;M[r,i]=1 if Q[n,i]>CONTROL_W else 0
        if n>=744:
            r=n-744
            BV[r]=[math.fsum(Q[n])/1000,0.,math.fsum(pred['internal'][n])/1000,math.fsum(pred['solar'][n])/1000,(math.fsum(ext)+math.fsum(whole_air))/1000,math.fsum(eq['C']*(X[n]-old))/3600000]
            EBV[r]=[math.fsum(EQ[n])/1000,0.,2*gamma*math.fsum(abs(pred['internal'][n]))/1000,2*gamma*math.fsum(abs(pred['solar'][n]))/1000,(math.fsum(ee)+math.fsum(whole_airerr))/1000,math.fsum(eq['C']*(EX[n]+olderr))/3600000+2*gamma*math.fsum(eq['C']*(abs(X[n])+abs(old)))/3600000]
            conds=[v[0] for v in (surfvals[key][r] for key in surfvals)];suns=[v[1] for v in (surfvals[key][r] for key in surfvals)];skys=[v[2] for v in (surfvals[key][r] for key in surfvals)]
            FLOW[r]=[-math.fsum(V[r,:,1]),-math.fsum(V[r,:,2]),math.fsum(conds),math.fsum(suns),math.fsum(skys)]
            EFLOW[r]=[math.fsum(EV[r,:,1]),math.fsum(EV[r,:,2]),math.fsum(v[r,0] for v in surferrs.values()),math.fsum(v[r,1] for v in surferrs.values()),math.fsum(v[r,2] for v in surferrs.values())]
    def reduced(code,observed,values,errors,where):
        cmp(code,observed,math.fsum(values),math.fsum(errors),math.fsum(abs(v) for v in values),where,reduction=True)
    monthidx=np.array([h['month'] for h in eq['zones'][0]['hours'][744:]])
    for i,z in enumerate(eq['zones']):
        zo=next(v for v in thermal['zones'] if v['id']==z['id']);rows=thermal['monthly_zone_balance']['zones'][z['id']]
        require(type(rows) is list and len(rows)==12 and len(zo['monthly'])==12,'monthly_results_shape')
        reduced('annual_zone_heating',zo['annual_heating_need_kwh'],V[:,i,6],EV[:,i,6],z['id'])
        cmp('annual_zone_cooling',zo['annual_cooling_need_kwh'],0.,where=z['id'])
        short=np.array([max(0.,h['heating_setpoint_c']-OP[n,i]) if h['heating_enabled'] and z['heating_capacity_w']>0 else 0. for n,h in enumerate(z['hours'][744:])])
        exact('unmet_heating_hours',zo['unmet_heating_hours'],int(np.count_nonzero(short>1e-6)),z['id']);exact('unmet_cooling_hours',zo['unmet_cooling_hours'],0,z['id'])
        cmp('maximum_heating_shortfall',zo['maximum_heating_shortfall_k'],float(np.max(short)),float(np.max(EOP[:,i]))+CONTROL_K,where=z['id'])
        cmp('maximum_cooling_excess',zo['maximum_cooling_excess_k'],0.,where=z['id'])
        for month,row in enumerate(rows,1):
            mask=monthidx==month;where=[z['id'],month]
            exact('monthly_clock',row['month'],month,where);exact('monthly_hours',row['hours'],int(np.count_nonzero(mask)),where)
            for j,key in enumerate(quantities):reduced('monthly_zone_'+key,row[key],V[mask,i,j],EV[mask,i,j],where)
            for mode,number in [('free',0),('heating',1),('cooling',2)]:
                smask=mask & (M[:,i]==number);mr=row['modes'][mode]
                exact('monthly_mode_hours',mr['hours'],int(np.count_nonzero(smask)),where+[mode])
                for j,key in enumerate(quantities):reduced('monthly_mode_'+key,mr[key],V[smask,i,j],EV[smask,i,j],where+[mode])
            for field,values,errors in [('mean_air_c',AIR[:,i],EAIR[:,i]),('mean_operative_c',OP[:,i],EOP[:,i])]:
                cmp('monthly_'+field,row[field],float(np.mean(values[mask])),float(np.mean(errors[mask])),math.fsum(abs(v) for v in values[mask]),where,reduction=True)
            outdoor=[h['temperature_c'] for h in z['hours'][744:] if h['month']==month]
            cmp('monthly_mean_outdoor',row['mean_outdoor_c'],math.fsum(outdoor)/len(outdoor),scale=math.fsum(abs(v) for v in outdoor),where=where,reduction=True)
            available=all('HOR' in h['irradiation_w_m2'] for h in z['hours'][744:] if h['month']==month)
            exact('monthly_horizontal_available',row['global_horizontal_available'],available,where)
            if available:
                vv=[h['irradiation_w_m2']['HOR'] for h in z['hours'][744:] if h['month']==month]
                cmp('monthly_mean_horizontal',row['mean_global_horizontal_w_m2'],math.fsum(vv)/len(vv),scale=math.fsum(abs(v) for v in vv),where=where,reduction=True)
            else:exact('monthly_mean_horizontal',row['mean_global_horizontal_w_m2'],None,where)
            for key,j in [('heating_need_kwh',6),('cooling_need_kwh',7)]:
                reduced('monthly_per_zone_'+key,zo['monthly'][month-1][key],V[mask,i,j],EV[mask,i,j],where)
    for month in range(1,13):
        mask=monthidx==month
        exact('monthly_whole_clock',thermal['monthly'][month-1]['month'],month,month)
        exact('monthly_boundary_clock',thermal['boundary_flow_audit']['monthly'][month-1]['month'],month,month)
        for key,j in [('heating_need_kwh',6),('cooling_need_kwh',7)]:reduced('monthly_whole_'+key,thermal['monthly'][month-1][key],V[mask,:,j].ravel(),EV[mask,:,j].ravel(),month)
        for j,key in enumerate(flowkeys):reduced('monthly_boundary_'+key,thermal['boundary_flow_audit']['monthly'][month-1][key],FLOW[mask,j],EFLOW[mask,j],month)
    for j,key in enumerate(balancekeys):reduced('annual_balance_'+key,thermal['annual_balance'][key],BV[:,j],EBV[:,j],None)
    for key,j in [('annual_heating_need_kwh',0),('annual_cooling_need_kwh',1)]:reduced(key,thermal[key],BV[:,j],EBV[:,j],None)
    for j,key in enumerate(flowkeys):reduced('annual_boundary_'+key,thermal['boundary_flow_audit']['annual'][key],FLOW[:,j],EFLOW[:,j],None)
    for row in supplied_surfaces:
        key=(row['zone_id'],row['surface_id'])
        for j,field in enumerate(('conduction_net_kwh','absorbed_solar_kwh','longwave_sky_net_kwh','net_kwh')):reduced('annual_surface_'+field,row[field],surfvals[key][:,j],surferrs[key][:,j],list(key))
    return dict(thermal_results_verified=not counts,violation_counts=counts,precise_violations=violations,comparisons=comparisons,
        comparison_maxima=maxima,maximum_predicted_state_enclosure_k=float(np.max(EX)),maximum_predicted_power_enclosure_w=float(np.max(EQ)),
        maximum_own_nodal_residual_w=own_nodal,maximum_own_zone_balance_residual_w=own_balance,maximum_own_cut_balance_residual_w=own_cut,
        gamma=gamma,reduction_gamma=gr,operation_ceiling=eq['operation_ceiling'],reduction_operation_ceiling=k,
        source_control_power_guard_w=CONTROL_W,source_control_temperature_guard_k=CONTROL_K,ambiguous_branch_steps=pred['ambiguity_steps'])
