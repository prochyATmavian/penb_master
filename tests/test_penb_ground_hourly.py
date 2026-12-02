"""Independent static/C4/declared-boundary/capacity circuit checks, no annuals.

These do not assert that the per-face mapping is the literal whole-basementF2
procedure or invent an additional mandatory ČSN numerical tolerance.
"""
import copy
import hashlib
import math
import importlib.util
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError
from backend import epb_ground,penb_ground_basement,penb_ground_hourly as hourly

BASIS=dict(title='Explicit synthetic ground alternate-method test inputs',edition='2026-10-26',
    locator='Af80 P36 z1.5 w.35 lambda1.5 Cv1.8e6; independent formulas and finite circuit',
    sha256=hashlib.sha256(b'independent physical ground network').hexdigest())


def case(depth=1.5):
    return penb_ground_basement.Basement.model_validate(dict(method='ISO-13370:2017-basement',source_basis=BASIS,
        area_m2=80.,exposed_perimeter_m=36.,wall_thickness_m=.35,
        basement_depth_m=depth,floor_resistance_m2k_w=4.,wall_resistance_m2k_w=2.5,
        ground_conductivity_w_mk=1.5,ground_volumetric_capacity_j_m3k=1.8e6,
        interior_surface_resistance_m2k_w=.17,exterior_surface_resistance_m2k_w=.04,
        wall_interior_surface_resistance_m2k_w=.13,wall_exterior_surface_resistance_m2k_w=.04,
        hourly_interior_surface_resistance_m2k_w=1/5.83,hourly_wall_interior_surface_resistance_m2k_w=1/7.63,
        perimeter_bridge_w_mk=0.,internal_mean_c=20.,internal_amplitude_k=1.,external_mean_c=8.,external_amplitude_k=10.,
        internal_lead_months=0,minimum_temperature_month=1,operation='heated',
        monthly_internal_temperatures_c=[20.-math.cos(2*math.pi*n/12) for n in range(12)],
        monthly_external_temperatures_c=[8.-10*math.cos(2*math.pi*n/12) for n in range(12)],monthly_temperature_basis=BASIS))


def faces(c):
    values=[dict(id='floor',ground_role='floor',area_m2=80.,resistance_m2k_w=4.,capacity_j_m2k=175000.,mass_class='I',hci_w_m2k=.7,hri_w_m2k=5.13)]
    if c.basement_depth_m:
        values += [dict(id='wall'+str(n),ground_role='wall',area_m2=9*c.basement_depth_m,resistance_m2k_w=2.5,capacity_j_m2k=150000.,mass_class='D',hci_w_m2k=2.5,hri_w_m2k=5.13) for n in range(4)]
    return [hourly.Face.model_validate(x) for x in values]


def oracle(c):
    """Closed equations, no calls to either production ground calculator."""
    a,p,z,lam=80.,36.,c.basement_depth_m,1.5;b=2*a/p
    df=.35+lam*(.17+4.+.04);dw=lam*(.13+2.5+.04)
    d=df+.5*z
    uf=2*lam/(math.pi*b+d)*math.log(1+math.pi*b/d) if d<b else lam/(.457*b+d)
    uw=2*lam/(math.pi*z)*(1+.5*min(df,dw)/(min(df,dw)+z))*math.log(1+z/dw) if z else 3*lam/(math.pi*dw)
    penetration=math.sqrt(3.15e7*lam/(math.pi*1.8e6))
    terms={}
    for name,area,thickness in [('floor',a,df),('wall',p*z,dw)]:
        hpi=area*lam/thickness*math.sqrt(2/((1+penetration/thickness)**2+1))
        hpe=(.37*p*lam*math.exp(-z/penetration)*math.log(1+penetration/df) if name=='floor' else
             .74*p*lam*(1-math.exp(-z/penetration))*math.log(1+penetration/dw))
        terms[name]={'area':area,'U':uf if name=='floor' else uw,'Hpi':hpi,'Hpe':hpe}
    return terms


def build(c=None,fs=None):
    c=case() if c is None else c
    return hourly.build(c,faces(c) if fs is None else fs,hourly.Selection(method=hourly.METHOD,source_basis=BASIS),zone_id='Z1')


def test_static_floor_wall_sum_and_all_twelve_C4_F2_months_match_independent_equations():
    c=case();v=build(c);o=oracle(c)
    expected_H=math.fsum(t['area']*t['U'] for t in o.values())
    assert v['audit']['floor_area_m2']==80.
    assert v['audit']['buried_wall_area_m2']==54.
    assert v['audit']['combined_area_m2']==134.
    assert v['audit']['normative_static_H_w_k']==pytest.approx(expected_H,rel=0,abs=1e-12)
    assert v['audit']['reported_whole_effective_U_w_m2k']==pytest.approx(expected_H/134.,rel=0,abs=1e-14)
    assert not v['audit']['extra_aggregate_ground_path_created']
    for n in range(12):
        whole=0.
        for name,e in v['elements'].items():
            t=o[name];H=t['area']*t['U'];ti=c.monthly_internal_temperatures_c[n];te=c.monthly_external_temperatures_c[n]
            expected=H*(20.-8.)-t['Hpi']*(20.-ti)+t['Hpe']*(8.-te);whole+=expected
            m=e['monthly'][n]
            assert m['heat_flow_w']==pytest.approx(expected,rel=0,abs=1e-11)
            assert H*(ti-m['virtual_temperature_c'])==pytest.approx(expected,rel=0,abs=1e-11)
            r=e['static_rsi_m2k_w']+e['physical_construction_resistance_m2k_w']+e['half_metre_ground_resistance_m2k_w']+e['virtual_layer_resistance_m2k_w']
            assert t['area']/r==pytest.approx(H,rel=0,abs=1e-12)
            assert e['nodal_floor_resistance_m2k_w']==(4. if name=='floor' else 2.5)
        assert abs(v['audit']['monthly_C4_component_errors_w'][n])<1e-10


@pytest.mark.parametrize('mass_class,expected', [('I',[0,0,1]),('E',[1,0,0]),('IE',[.5,0,.5]),('D',[.25,.5,.25]),('M',[0,1,0])])
def test_node_capacity_and_physical_resistance_are_conserved(mass_class,expected):
    n=hourly.node_parameters(4.,1/3,175000.,900000.,mass_class)
    assert n['node_capacity_j_m2k']==[0.,900000.,*[175000*w for w in expected]]
    assert math.fsum(n['node_capacity_j_m2k'])==1075000.
    assert math.fsum(1/x for x in n['inter_node_conductance_w_m2k'])==pytest.approx(4.+1/3,rel=0,abs=1e-14)


def test_one_physical_capacity_per_face_and_hourly_films_are_explicit_not_fitted():
    v=build();a=v['audit'];assert len(a['faces'])==5
    assert a['physical_construction_capacity_j_k']==80*175000+54*150000
    assert a['selected_soil_network_capacity_j_k']==134*.5*1.8e6
    assert a['virtual_capacity_j_k']==0
    for e in v['elements'].values():
        expected=e['area_m2']/(1/e['u_ground_w_m2k']+e['hourly_rsi_m2k_w']-e['static_rsi_m2k_w'])
        assert e['expected_hourly_network_DC_w_k']==expected
        assert e['expected_static_coefficient_w_k']!=expected


def test_independent_short_BE_network_resolves_energy_and_storage_without_monthly_fitting():
    e=build()['elements']['floor'];r=4.;rg=1/3;ri=1/5.83;rv=e['virtual_layer_resistance_m2k_w'];area=80.
    # Independent finite volumes: outer soil face, soil centre, three physical
    # construction nodes. No production solver or annual loop is called.
    resistances=[rg/2,rg/2+r/4,r/2,r/4];g=np.array([area/x for x in resistances]);C=np.array([0.,area*900000.,0.,0.,area*175000.]);T=np.full(5,8.)
    n=hourly.node_parameters(r,rg,175000.,900000.,'I')
    assert np.array(n['inter_node_conductance_w_m2k'])*area==pytest.approx(g,rel=0,abs=1e-12)
    assert np.array(n['node_capacity_j_m2k'])*area==pytest.approx(C,rel=0,abs=1e-8)
    energies=[]
    for step in range(72):
        ti=21. if 5<=step<29 else 12.;tv=8.;A=np.diag(C/3600);rhs=C/3600*T
        for i,h in enumerate(g):A[i,i]+=h;A[i+1,i+1]+=h;A[i,i+1]-=h;A[i+1,i]-=h
        A[0,0]+=area/rv;rhs[0]+=area/rv*tv;A[-1,-1]+=area/ri;rhs[-1]+=area/ri*ti
        new=np.linalg.solve(A,rhs);qin=area/ri*(ti-new[-1]);qout=area/rv*(new[0]-tv)
        storage=area*900000*(new[1]-T[1])+area*175000*(new[4]-T[4])
        assert (qin-qout)*3600==pytest.approx(storage,rel=0,abs=5e-6)
        energies.append((qin*3600,qout*3600,storage));T=new
    assert abs(math.fsum(x[0]-x[1]-x[2] for x in energies))<1e-4
    assert any(x[2]>0 for x in energies) and any(x[2]<0 for x in energies)


def test_z_zero_has_only_floor_and_reduces_to_ordinary_slab_static_U():
    c=case(0.);v=build(c);o=oracle(c)
    assert set(v['elements'])=={'floor'}
    assert v['audit']['buried_wall_area_m2']==0
    assert v['audit']['normative_static_H_w_k']==pytest.approx(80*o['floor']['U'],rel=0,abs=1e-12)


def test_ordinary_slab_uses_true_floor_area_without_a_basement_aggregate():
    basement=case(0.)
    raw={k:v for k,v in basement.model_dump(mode='json').items() if k in epb_ground.ISOSlab.model_fields}
    raw['method']='ISO-13370:2017-slab-no-edge-insulation'
    slab=epb_ground.ISOSlab.model_validate(raw)
    v=hourly.build(slab,faces(basement),hourly.Selection(method=hourly.METHOD,source_basis=BASIS),zone_id='Z1')
    assert set(v['elements'])=={'floor'}
    assert v['audit']['combined_area_m2']==v['audit']['floor_area_m2']==80.
    assert v['audit']['normative_static_H_w_k']==pytest.approx(80*oracle(basement)['floor']['U'],rel=0,abs=1e-12)
    assert max(abs(x) for x in v['audit']['monthly_C4_component_errors_w'])<1e-10


def test_each_reference_rebuilds_from_its_own_R_capacity_and_temperatures():
    actual=case();actual_faces=faces(actual);a=build(actual,actual_faces)
    reference=actual.model_copy(deep=True);reference.floor_resistance_m2k_w=2.;reference.wall_resistance_m2k_w=1.
    reference_faces=copy.deepcopy(actual_faces)
    for f in reference_faces:
        f.resistance_m2k_w=2. if f.ground_role=='floor' else 1.
        f.capacity_j_m2k=165000.;f.mass_class='D'
    r=build(reference,reference_faces)
    assert r['audit']['source_ground_input_sha256']!=a['audit']['source_ground_input_sha256']
    assert r['audit']['source_face_input_sha256']!=a['audit']['source_face_input_sha256']
    assert r['audit']['physical_construction_capacity_j_k']==134*165000.
    for role in r['elements']:
        assert r['elements'][role]['virtual_layer_resistance_m2k_w']!=a['elements'][role]['virtual_layer_resistance_m2k_w']
        assert r['elements'][role]['monthly']!=a['elements'][role]['monthly']
    with pytest.raises(ValueError):build(reference,actual_faces)


@pytest.mark.parametrize('damage',['duplicate','missing_wall','wrong_R','wrong_hourly_film','extra_ground_area','perimeter_bridge','literal_conflict'])
def test_selected_interface_rejects_wrong_or_duplicated_operands(damage):
    c=case();fs=faces(c)
    if damage=='duplicate':fs.append(fs[0])
    elif damage=='missing_wall':fs=fs[:1]
    elif damage=='wrong_R':fs[0].resistance_m2k_w+=.1
    elif damage=='wrong_hourly_film':fs[0].hci_w_m2k+=1
    elif damage=='extra_ground_area':fs[0].area_m2+=1
    elif damage=='perimeter_bridge':c.perimeter_bridge_w_mk=.1
    elif damage=='literal_conflict':c.hourly_resistance_mapping='effective_iso52016_eq48'
    with pytest.raises(ValueError):build(c,fs)


def test_no_client_approval_flag_and_no_source_or_model_mutation():
    with pytest.raises(ValidationError):hourly.Selection.model_validate(dict(method=hourly.METHOD,source_basis=BASIS,approved=True))
    c=case();fs=faces(c);before=c.model_dump_json();before_faces=copy.deepcopy(fs);build(c,fs)
    assert c.model_dump_json()==before and fs==before_faces


def test_ground_alternative_discloses_A10_choice_without_granting_acceptance():
    v=build();d=v['audit']['modelling_alternative_disclosure']
    assert d['method']==hourly.METHOD
    assert d['A10_ground_physical_to_nodal_choice']=='NO'
    assert d['prescribed_ground_physical_to_nodal_mapping_selected'] is False
    assert d['literal_whole_basement_Annex_F_allocation_claimed'] is False
    assert d['physical_property_definitions_and_source_bindings_required'] is True
    assert d['missing_ISO13789_reading_not_misrepresented_as_literal_mapping_verification'] is True
    assert d['national_default_or_global_acceptance_changed'] is False
    assert d['declaration_is_not_an_approval_flag'] is True and d['can_issue'] is False
    validation=d['validation_contract']
    assert validation['independent_standard_report_binding_required'] is True
    assert validation['six_outdoor_cases_do_not_numerically_exercise_this_ground_branch'] is True
    assert validation['additional_mandatory_CSN_ground_tolerance_invented'] is False
    assert validation['vendor_parity_is_not_a_normative_acceptance_requirement'] is True
    assert 'whole' in d['source_equations_preserved'][-1]
    assert not v['audit']['extra_aggregate_ground_path_created']


def test_disclosure_is_fresh_audit_data_and_cannot_be_mutated_into_approval():
    d=hourly.method_disclosure();d['A10_ground_physical_to_nodal_choice']='YES'
    d['validation_contract']['independent_standard_report_binding_required']=False
    fresh=build()['audit']['modelling_alternative_disclosure']
    assert fresh['A10_ground_physical_to_nodal_choice']=='NO'
    assert fresh['validation_contract']['independent_standard_report_binding_required'] is True


@pytest.mark.parametrize('depth',[0.,1.5])
def test_disclosure_change_leaves_every_existing_numerical_operand_unchanged(depth):
    # Immutable previous implementation is the same numeric method, not a
    # vendor target or a redefined acceptance interval. This directly proves
    # that this update changes only disclosure/source-identification fields.
    old_path=Path(__file__).resolve().parents[1]/'artifacts/penb-ground-final-2026-10-26/thermal/norm-alternative-disclosure001/previous-penb_ground_hourly.py'
    assert hashlib.sha256(old_path.read_bytes()).hexdigest()=='56c5b06eed26c13dbee766f2f82884bb6005746324de89cc351481f4a0978d7f'
    spec=importlib.util.spec_from_file_location('backend._ground_disclosure_previous001',old_path)
    old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
    c=case(depth);source_faces=[dict(f.model_dump(),boundary='ground',kind='opaque',window_solar_transmittance=0.) for f in faces(c)]
    source_selection=dict(method=hourly.METHOD,source_basis=BASIS)
    previous=old.build(c,source_faces,source_selection,zone_id='Z1')
    current=hourly.build(c,source_faces,source_selection,zone_id='Z1')
    assert current['elements']==previous['elements']
    new_audit=copy.deepcopy(current['audit']);old_audit=copy.deepcopy(previous['audit'])
    new_audit.pop('modelling_alternative_disclosure')
    for audit in [new_audit,old_audit]:
        audit.pop('implementation_sha256');audit.pop('observation_sha256')
    assert new_audit==old_audit
