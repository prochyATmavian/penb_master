"""Independent, surface-eliminated check of ISO52016 equations38--43.

This verifier imports no application solver, node builder or expected results.
Each wall is solved by the Thomas algorithm; only air and mean radiant
temperature remain in a two-variable balance. Input transcription is still
shared and must be audited separately. Agreement is NOT normative acceptance.
"""
import math
import numpy as np


def tridiagonal(lower, diagonal, upper, rhs):
    """Independent Thomas elimination, including multiple right hand sides."""
    d=np.asarray(diagonal,dtype=float).copy()
    y=np.asarray(rhs,dtype=float).copy()
    for i in range(1,len(d)):
        multiplier=lower[i-1]/d[i-1]
        d[i]-=multiplier*upper[i-1]
        y[i]-=multiplier*y[i-1]
    result=np.empty_like(y);result[-1]=y[-1]/d[-1]
    for i in range(len(d)-2,-1,-1):result[i]=(y[i]-upper[i]*result[i+1])/d[i]
    return result


def solve(case, *, trace_hours=()):
    """Plain source dictionary; seconds, watts, joules; one hour per step."""
    surfaces=case['surfaces'];area=math.fsum(s['area_m2'] for s in surfaces)
    if len({s['hri_w_m2k'] for s in surfaces})!=1:
        raise ValueError('This independently checked scope requires common hri')
    n=len(surfaces);sizes=[];capacities=[];links=[];responses=[]
    for s in surfaces:
        if s['kind']=='window':
            c=np.zeros(2);g=np.array([1/s['resistance_m2k_w']])
        else:
            weights={'I':(0,0,0,0,1),'E':(1,0,0,0,0),'IE':(.5,0,0,0,.5),
                'M':(0,0,1,0,0),'D':(.125,.25,.25,.25,.125)}[s['mass_class']]
            c=s['capacity_j_m2k']*np.array(weights)
            explicit=s.get('nodal_conductance')
            g=np.array(explicit['conductances_w_m2k'] if explicit else
                [6/s['resistance_m2k_w'],3/s['resistance_m2k_w'],
                 3/s['resistance_m2k_w'],6/s['resistance_m2k_w']])
        d=c/3600;d[:-1]+=g;d[1:]+=g
        d[0]+=s['hce_w_m2k']+s['hre_w_m2k']
        d[-1]+=s['hci_w_m2k']+s['hri_w_m2k']
        inverse=tridiagonal(-g,d,-g,np.eye(len(c)))
        responses.append(inverse);capacities.append(c);links.append(g);sizes.append(len(c))
    # Padding only permits vectorised independent element calculations, without
    # assembling the production solver's complete zone matrix.
    inverse=np.zeros((n,5,5));cap=np.zeros((n,5));previous=np.zeros((n,5))
    for i,size in enumerate(sizes):
        inverse[i,:size,:size]=responses[i];cap[i,:size]=capacities[i]
        previous[i,:size]=case['initial_temperature_c']
    index=np.arange(n);ends=np.array(sizes)-1
    a=np.array([s['area_m2'] for s in surfaces]);w=a/area
    hc=np.array([s['hci_w_m2k'] for s in surfaces]);hr=np.array([s['hri_w_m2k'] for s in surfaces])
    conduct_air=a*hc
    inner_response=inverse[index,:,ends]
    response_air=inner_response*hc[:,None];response_rad=inner_response*hr[:,None]
    ia=response_air[index,ends];ir=response_rad[index,ends];gain_response=inner_response/area
    ca=case['floor_area_m2']*case['air_furniture_capacity_j_m2k']/3600
    old_air=case['initial_temperature_c'];hours=[];traces=[]
    heat=0.;cool=0.;max_residual=0.
    shutter_indices=[i for i,s in enumerate(surfaces) if s.get('thermal_shutter') is not None]
    previous_shutter=None
    for step,hour in enumerate(case['hours']):
        state=tuple(surfaces[i]['thermal_shutter']['closed_hours'][(step-744)%8760] for i in shutter_indices)
        if shutter_indices and state!=previous_shutter:
            for i,is_closed in zip(shutter_indices,state):
                s=surfaces[i];extra=s['thermal_shutter']['additional_resistance_m2k_w'] if is_closed else 0.
                g=np.array([1/(s['resistance_m2k_w']+extra)])
                d=np.array([g[0]+s['hce_w_m2k']+s['hre_w_m2k'],g[0]+s['hci_w_m2k']+s['hri_w_m2k']])
                inverse[i,:2,:2]=tridiagonal(-g,d,-g,np.eye(2));links[i]=g
            inner_response=inverse[index,:,ends]
            response_air=inner_response*hc[:,None];response_rad=inner_response*hr[:,None]
            ia=response_air[index,ends];ir=response_rad[index,ends];gain_response=inner_response/area
            previous_shutter=state
        outside=np.array([(s['hce_w_m2k']+s['hre_w_m2k'])*hour['temperature_c']
            -s['sky_view']*s['hre_w_m2k']*case['sky_temperature_difference_k']
            +s['solar_absorptance']*hour['irradiation_w_m2'][s['solar_plane']] for s in surfaces])
        solar=math.fsum(s['area_m2']*s['window_solar_transmittance']*hour['irradiation_w_m2'][s['solar_plane']] for s in surfaces)
        intg=hour['internal_gains_w']
        radiant=(1-case['internal_convective_fraction'])*intg+(1-case['solar_convective_fraction'])*solar
        rhs=cap/3600*previous;rhs[:,0]+=outside;rhs[index,ends]+=radiant/area
        fixed=np.einsum('ijk,ik->ij',inverse,rhs);inner=fixed[index,ends]
        ve=hour['airflow_m3_h']*case['air_capacity_wh_m3k']+case['thermal_bridges_w_k']
        # Eq38 air balance, and the definition of area-weighted radiation.
        aa=ca+ve+conduct_air.sum()-conduct_air@ia;ab=-conduct_air@ir
        ba=-w@ia;bb=1-w@ir;det=aa*bb-ab*ba
        if not det>0:raise ArithmeticError('Non-positive reduced determinant')
        air_rhs=ca*old_air+ve*hour['temperature_c']+case['internal_convective_fraction']*intg+case['solar_convective_fraction']*solar+conduct_air@inner
        rad_rhs=w@inner
        def pair(x,y):return np.array([(bb*x-ab*y)/det,(-ba*x+aa*y)/det])
        free=pair(air_rhs,rad_rhs);free_op=.5*sum(free);power=0.
        fraction=case['heating_convective_fraction']
        if free_op<hour['heating_setpoint_c']:
            maximum=case['heating_capacity_w'];target=hour['heating_setpoint_c']
        elif free_op>hour['cooling_setpoint_c']:
            maximum=-case['cooling_capacity_w'];target=hour['cooling_setpoint_c'];fraction=case['cooling_convective_fraction']
        else:maximum=0.;target=free_op
        gr=gain_response*(1-fraction);gri=gr[index,ends]
        control=pair(fraction+conduct_air@gri,w@gri)
        if maximum>0:power=min(maximum,(target-free_op)/(.5*sum(control)))
        elif maximum<0:power=max(maximum,(target-free_op)/(.5*sum(control)))
        current=free+control*power
        nodes=fixed+response_air*current[0]+response_rad*current[1]+gr*power
        # Re-evaluate physical rows, independently of either matrix solve.
        residual_air=ca*(current[0]-old_air)+ve*(current[0]-hour['temperature_c'])+conduct_air@(current[0]-nodes[index,ends])-case['internal_convective_fraction']*intg-case['solar_convective_fraction']*solar-fraction*power
        residual_radiant=current[1]-w@nodes[index,ends]
        max_residual=max(max_residual,abs(float(residual_air)),abs(float(residual_radiant))*area)
        annual_index=step-case['warmup_hours']
        if annual_index in trace_hours:
            traces.append(dict(hour_index=annual_index,air_temperature_c=float(current[0]),
                radiant_temperature_c=float(current[1]),surface_nodes_c={s['id']:nodes[i,:sizes[i]].tolist() for i,s in enumerate(surfaces)}))
        if annual_index>=0:
            heat+=max(0,power)/1000;cool+=max(0,-power)/1000
            hours.append(dict(power_w=float(power),air_temperature_c=float(current[0]),
                radiant_temperature_c=float(current[1]),operative_temperature_c=float(.5*sum(current))))
        previous=nodes;old_air=float(current[0])
    if max_residual>1e-6:raise ArithmeticError('Reduced physical balance did not close')
    return dict(hourly=hours,nodal_trace=traces,annual_heating_need_kwh=heat,annual_cooling_need_kwh=cool,
        maximum_reduced_balance_residual_w=max_residual,full_czech_penb_validated=False,can_issue=False,
        method='Independent Thomas surface elimination plus two-scalar air/radiant balance',
        shared_input_transcription=True,production_kernel_imported=False,expected_outputs_used=False)
