"""Independent9504-step air/water/plant witness for35a/b+B.5 and36b.

No production controller or recovery formula is used for expected values.
The source, network and calendar are synthetic; no project is overwritten.
"""
import math
from copy import deepcopy
import pytest
from backend import penb_active_coupling as coupled,penb_pipeline_calculation as pipeline
from backend.penb_active_systems import ActiveSystems
from backend import penb_prescribed_recirculation as rca
from test_penb_detailed_ahu_core import BASIS
from test_penb_multizone_ahu_cooling_humidity import _case,_references
from test_penb_recovery_flow_correction import spec
from test_penb_detailed_heat_recovery import spec as recovery_spec
from test_penb_other_heat_recovery import spec as moisture_spec


def attach(active,kind,roles=('actual',)):
    raw=active.model_dump(mode='json')
    for role in roles:
        p=raw['ahu'][role];d=p['devices'][0];n=d['network']
        method_basis=p['source_basis']if role=='actual'else d['reference_recovery_design']['source_basis']
        n['actual_supply_duct_inlet_m3_h']=[94.]*8760
        n['actual_extract_duct_outlet_m3_h']=[96.]*8760
        for side in ('supply_fan','extract_fan'):d[side]['nominal_flow_m3_h']=200.
        control=dict(role=role,control=kind,source_basis=method_basis,nominal_supply_m3_h=200.,boundary=rca.BOUNDARY,
            branches=[dict(ventilation_zone_id=t['ventilation_zone_id'],source_basis=p['source_basis'],
                actual_supply_distribution_m3_h=q,required_outdoor_m3_h=req,design_required_outdoor_m3_h=des)
                for t,q,req,des in zip(n['terminals'],[20.,60.],[10.,30.],[30.,90.],strict=True)])
        d['recovery_flow_correction']=spec(recirculation_boundary='intentional_recirculation_printed35a_b_standardized_M5_ports',
            recirculation=control,**(dict(controlled_temperature_interpretation=rca.CONTROL,
                controlled_temperature_basis=p['source_basis'])if role=='actual'else {}))
        f=.6 if kind=='FIX'else .5;qs=94.*(1.+f*.02);qe=96.*(1.+f*.02)
        # Reference nominal coefficient owns its30% effective heating design;
        # it is not the product copied from actual nor applied twice.
        c2=1. if role=='actual'else (1.+(qe-qs)/(qs*f))**(-.4)
        d['heat_recovery']=recovery_spec(source_basis=method_basis,velocity_factor_C2=c2,
            heat_recovery_control='controlled_bypass'if role=='actual'else 'NO_CTRL',
            **(dict(controlled39_temperature_symbols='source_declared_required_supply_limit_and_fp_equals_preheat_normative_review_required')if role=='actual'else {}),
            air_boundary='normative_M5_ports_tight_core_all_outdoor_no_internal_dry_air_leakage_exterior_exhaust_phase_not_claimed')
        if role!='actual':
            d['heat_recovery']=moisture_spec(source_basis=method_basis,velocity_factor_C2=c2,
                nominal_moisture_effectiveness=.20)
            for point in d['heat_recovery']['moisture_function']['points']:point['moisture_factor45b']=1.
            correction=d['recovery_flow_correction'];correction['recovery_type']='OTHER'
            correction['source_basis']=method_basis
            correction['coefficients']=dict(selection='documented_product_correction_factors',source_basis=method_basis,
                supply_recovery_leakage_factor=1.02,extract_recovery_leakage_factor=1.02,
                outdoor_factor_after_recovery=1.02,operating_domain_basis=method_basis)
        d['unit_air_boundary']='standardized_M5_recovery_corrections_on_owned_core_no_microscopic_internal_path_claim'
    return ActiveSystems.model_validate(raw)


def ratio(t,rh):
    p=rh*611.2*math.exp(17.62*t/(243.12+t));return .622*p/(101325.-p)


def actual_witness(case,areas,kind):
    air,book=case['current_ahu_result'],case['systems'];rows=air['detailed_device_records']['U1']
    assert air['all_requested_states_met'],air['requirements']
    assert air['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-10
    f=.6 if kind=='FIX'else .5;qs=94.*(1.+f*.02);qe=96.*(1.+f*.02)
    eta=.3*(1.+(qe-qs)/(qs*f))**.4;mass=qs*1.204
    temperatures=dict.fromkeys(areas,20.);water=dict(Z1=.006,Z2=.008,Z3=.005)
    gas_total=electricity_total=recovered=recirculated=0.;modes=set();fractions=set()
    for k in range(-744,8760):
        mode=k%24//8;outside=(10.,30.,30.)[mode];target=17. if not mode else 22.
        xe=ratio(outside,(.15,.30,.65)[mode]);heat={};cold={}
        for zid,flow,bg in [('Z1',20.,20.*1.204*.279),('Z2',60.,0.),('Z3',2.,5.*.34)]:
            capacity=40.*10000./3600.;h=areas[zid]/(1./2.5+1.+1./20.)+bg
            total=capacity+h+flow*.34;g=500. if mode and zid!='Z3'else 0.
            rhs=capacity*temperatures[zid]+h*outside+flow*.34*target+g
            heat[zid]=max(total*20.-rhs,0.)/1000. if not mode else 0.
            cold[zid]=max(rhs-total*26.,0.)/1000. if mode and zid!='Z3'else 0.
            temperatures[zid]=(rhs+1000.*(heat[zid]-cold[zid]))/total
        tr=(40.*temperatures['Z1']+48.*temperatures['Z2']+8.*outside)/96.
        xr=(40.*water['Z1']+48.*water['Z2']+8.*xe)/96.
        full=outside+eta*(tr-outside)
        if kind=='FIX':req=(target-(1.-f)*tr)/f
        elif outside<tr and outside<target:req=min(target,(1.-f)*tr+f*full)
        elif outside>tr and outside>target:req=max(target,(1.-f)*tr+f*full)
        else:req=outside
        if outside<tr and outside<req:core=min(req,full)
        elif outside>tr and outside>req:core=max(req,full)
        else:core=outside
        fraction=f if core==tr else max(f,min(1.02,(req-tr)/(core-tr)))
        inlet=(1.-fraction)*tr+fraction*core;xi=(1.-fraction)*xr+fraction*xe
        minimum=max(0.,(160.*ratio(temperatures['Z2'],.40)-100.*water['Z2'])/60.)if not mode else 0.
        maximum=(160.*ratio(temperatures['Z2'],.55)-100.*water['Z2'])/60. if mode==2 else .5
        after=min(inlet,target);surface=(after-.1*inlet)/.9
        dx=.9*max(0.,xi-math.exp(11.9083-4110.34/(surface+235.)))
        after_x=min(xi-dx,maximum)
        if maximum<xi:
            surface_wet=4110.34/(11.9083-math.log((maximum-.1*xi)/.9))-235.
            after=min(after,.1*inlet+.9*surface_wet)
        final_x=max(after_x,minimum);added=mass*(final_x-after_x);cond=mass*(xi-after_x)
        water=dict(Z1=(100.*water['Z1']+20.*(xe+final_x))/140.,
            Z2=(100.*water['Z2']+60.*final_x)/160.,Z3=(100.*water['Z3']+5.*xe+2.*final_x)/107.)
        if k<0:continue
        u=rows[k];c=u['recovery_flow_correction'];hr=u['heat_recovery']
        assert c['actual_normative_outdoor_factor38']==pytest.approx(fraction,abs=1e-9)
        assert c['selected_upstream_temperature_c']==pytest.approx(inlet,abs=1e-8)
        assert c['selected_upstream_humidity_ratio_kg_kg']==pytest.approx(xi,abs=1e-10)
        assert hr['flow_ratio_argument41']==pytest.approx(1.+(qe-qs)/(qs*f),abs=1e-11)
        assert hr['selected_upstream_temperature_c']==pytest.approx(core,abs=1e-8)
        assert u['actual_unit_supply_m3_h']==pytest.approx(qs,abs=1e-11)
        assert u['actual_unit_extract_m3_h']==pytest.approx(qe,abs=1e-11)
        assert u['actual_supply_temperature_c']==pytest.approx(target,abs=1e-8)
        assert u['actual_supply_humidity_ratio_kg_kg']==pytest.approx(final_x,abs=1e-10)
        assert u['generated_humidifier_water_kg']==pytest.approx(added,abs=1e-8)
        assert u['condensed_coil_water_kg']==pytest.approx(cond,abs=1e-8)
        assert abs(u['air_side_first_law_residual_kwh'])<1e-10
        sensible=mass*(.000279*max(inlet-target,0.)+.680*dx)
        humidity_cold=mass*(.000279*(min(inlet,target)-after)+.680*(xi-dx-after_x))
        heater=mass*.000279*max(target-inlet,0.);reheat=mass*.000279*(min(target,inlet)-after)
        assert u['served_heating_kwh']==pytest.approx(heater+reheat,abs=1e-8)
        assert u['served_cooling_kwh']==pytest.approx(sensible+humidity_cold,abs=1e-8)
        q77=mass*fraction*.000279*(core-outside)
        q79=qe*1.204*.000279*(1.-fraction)*(tr-outside)
        assert hr['prescribed_energy77']['signed_recovered_total_heat77_kwh']==pytest.approx(q77,abs=1e-9)
        assert c['prescribed_energy79']['signed_prescribed_energy_kwh']==pytest.approx(q79,abs=1e-9)
        extraction=(sensible+humidity_cold)/.85+cold['Z1']/.85+cold['Z2']/(.85*.85)
        electricity=extraction*(max(20.,outside)-7.)/(4.*(35.-7.))+.006
        gas=(sum(heat.values())/.8+(heater+reheat)/.9)/.95
        fans=(qs+qe)*800./3600000.
        steam=.680*added;total_e=electricity+steam+fans
        assert u['total_fan_electricity_kwh']==pytest.approx(fans,abs=1e-12)
        actual_room=case['thermal']['hourly'][k]['zones']
        for zid in areas:
            assert actual_room[zid]['air_temperature_c']==pytest.approx(temperatures[zid],abs=1e-7)
            assert max(actual_room[zid]['power_w'],0.)/1000.==pytest.approx(heat[zid],abs=1e-8)
        gas_total+=gas;electricity_total+=total_e;recovered+=q77;recirculated+=q79
        modes.add(mode);fractions.add(round(fraction,6))
    assert modes=={0,1,2}
    assert book['carriers']['gas']==pytest.approx(gas_total,abs=1e-5)
    assert book['carriers']['electricity']==pytest.approx(electricity_total,abs=1e-5)
    assert book['annual_delivered_kwh']==pytest.approx(gas_total+electricity_total,abs=1e-5)
    assert book['annual_nonrenewable_primary_kwh']==pytest.approx(gas_total+2.1*electricity_total,abs=1e-5)
    from backend import penb_active_reporting as reporting,penb_assessment_pdf as pdf
    from test_penb_active_reporting import closed
    document_row=reporting.systems_table(dict(cases={'actual':case}),closed())['active_AHU'][0]
    assert '35a/b'in pdf.active_ahu_recovery_correction_note(document_row)
    assert 'Instalovaná recirkulace79'in pdf.active_ahu_prescribed_recovery_energy_note(document_row)
    broken=deepcopy(document_row);broken['recovery_flow_correction']['actual38_by_hour'][0]=2.
    with pytest.raises(ValueError,match='Skutečná38'):pdf.active_ahu_recovery_correction_note(broken)
    return dict(hours=8760,gas_kwh=gas_total,electricity_kwh=electricity_total,recovery77_kwh=recovered,
        recirculation79_kwh=recirculated,attained38_fraction_count=len(fractions))


@pytest.mark.parametrize('kind',['FIX','VARIABLE'])
def test_native_wet35_B5_and36b_have_one_shared_boiler_chiller_module6_book(tmp_path,monkeypatch,record_property,kind):
    cfg,compiled,active,areas=_case(tmp_path,monkeypatch);active=attach(active,kind)
    out=coupled.coupled_systems(compiled['actual'],compiled['services'],cfg,active_systems=active,compiled=compiled)
    for key,value in actual_witness(out,areas,kind).items():record_property(key,value)


def test_both_reference_roles_own35_and_B5_ports_through_module6(tmp_path,monkeypatch,record_property):
    units={'classification':'U-class','requirement':'U-req'}
    cfg,compiled,actual,_=_case(tmp_path,monkeypatch,reference_units=units)
    refs,active=_references(cfg,compiled,actual,units)
    # Actual is the previously accepted base plant; only the two new reference
    # boundary receipts are under test here.
    active=attach(active,'VARIABLE',roles=tuple(units))
    result=pipeline.calculate(compiled,cfg,active_systems=active,prepared_references=refs)
    for role,key in [('classification','reference'),('requirement','reference_requirement')]:
        case=result['cases'][key];air=case['current_ahu_result'];book=case['systems'];uid=units[role]
        assert air['all_requested_states_met'],air['requirements']
        assert book['active_systems_source_ports']['role']==role
        assert len(book['hourly'])==8760
        review=air['detailed_reference_recovery_audit'][uid]
        assert review['matches_declared_heating_fraction'],review
        rows=air['detailed_device_records'][uid]
        minimum=.5;qs=94.*1.01;qe=96.*1.01
        gas=electricity=0.
        fan=math.fsum(1500.*q*(1.0547-2.5576*(q/200.)+3.6314*(q/200.)**2-1.1285*(q/200.)**3)/3600000. for q in(qs,qe))
        for k,u in enumerate(rows):
            c=u['recovery_flow_correction'];hr=u['heat_recovery']
            assert c['intentional_recirculation35']['role']==role
            assert c['intentional_recirculation35']['minimum35']==minimum
            assert u['actual_unit_supply_m3_h']==pytest.approx(qs,abs=1e-10)
            assert u['actual_unit_extract_m3_h']==pytest.approx(qe,abs=1e-10)
            assert hr['actual_temperature_effectiveness']==pytest.approx(.30,abs=1e-12)
            assert c['actual_normative_outdoor_factor38']==pytest.approx(.5,abs=1e-10)
            assert abs(u['air_side_first_law_residual_kwh'])<1e-10
            room=case['thermal']['hourly'][k]['zones']
            heat=math.fsum(max(r['power_w'],0.)/1000. for r in room.values())
            cold={z:max(-room[z]['power_w'],0.)/1000. for z in ('Z1','Z2')}
            air_heat=math.fsum(u['coil_useful_heat_by_service_kwh'].values())
            uses=u['coil_cooling_by_service_kwh']
            gas+=(heat/(.88*.90)+air_heat/.90)/.92
            electricity+=(uses['cooling']/.85+cold['Z1']/.85+cold['Z2']/(.85*.85))/2.7
            electricity+=uses['humidity']/(.85*.65)+u['generated_humidifier_water_kg']*(2466000./3600000.)/.70+fan
            assert u['total_fan_electricity_kwh']==pytest.approx(fan,abs=1e-11)
        assert air['moisture_network_audit']['maximum_global_balance_residual_kg']<1e-10
        assert book['annual_delivered_kwh']==pytest.approx(math.fsum(book['carriers'].values()),abs=1e-6)
        assert book['carriers']['gas']==pytest.approx(gas,abs=1e-5)
        assert book['carriers']['electricity']==pytest.approx(electricity,abs=1e-5)
        assert book['annual_nonrenewable_primary_kwh']==pytest.approx(gas+2.1*electricity,abs=1e-5)
        record_property(role+'_hours',8760)
        record_property(role+'_delivered_kwh',book['annual_delivered_kwh'])
