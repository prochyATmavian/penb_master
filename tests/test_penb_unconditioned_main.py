"""Source ztue geometry/reference/Uem integration without annual PENB jobs."""
from copy import deepcopy
import pytest
from backend import penb_unconditioned_main as n,penb_project_adapter as a,penb_reference_calculation as r
from backend.penb_assessment_models import Assessment
from backend.penb_assessment_calc import envelope_indicator
from backend.models import demo_document
from penb_examples import candidate
from test_penb_ground_property_package import BASIS


def films():
    return dict(declared_own_film_m2k_w=.13,declared_neighbour_film_m2k_w=.13,
        hourly_neighbour_surface_coefficient_w_m2k=7.63,source_basis=BASIS)


def fixture():
    d=demo_document('SYNTHETIC source-owned neighbour');d.rooms=d.rooms[:1]
    c=candidate(d);c.zone_coupling='uncoupled_iso52016';c.stair_mixing_air_changes=0
    compiled=a.compile_project(d,c)
    wall=next(e for e in compiled['envelope'] if e['boundary']=='Outdoors' and e['construction_kind']=='wall')
    hi=wall['area_m2']*wall['u_w_m2k'];zid=wall['zone_id']
    neighbour=dict(method='source-bound-external-unconditioned-neighbour-1',source_basis=BASIS,
        outside_assessed_geometry_basis=BASIS,standardized_external_conductance_w_k=80.,
        standardized_external_conductance_basis=BASIS,
        neighbour=dict(id='source-external-garage',method='ISO52016-1:2017-external-unconditioned-58-59',
            source_basis=BASIS,external_conductance_w_k=[100.]*12,zone_conductance_w_k={zid:[hi]*12},
            temperature_limit_factor=1,temperature_limit_basis=BASIS,
            direct_gains_w=[40.]*9504,direct_gains_basis=BASIS),
        interfaces={wall['id']:dict(source_basis=BASIS,actual=films(),
            reference={'classification':films(),'requirement':films()},adjacent='unheated_external')})
    raw=c.model_dump(mode='json');raw['external_unconditioned_neighbours']=[neighbour]
    return d,c,Assessment.model_validate(raw),wall


def test_actual_and_reference_have_one_neighbour_and_own_interface_coefficients():
    d,base,c,wall=fixture();before=d.model_dump_json();compiled=a.compile_project(d,c)
    actual=compiled['actual'];assert len(actual.external_unconditioned)==1
    e=next(e for e in compiled['envelope'] if e['id']==wall['id'])
    s=next(s for z in actual.zones for s in z.surfaces if s.id==wall['id'])
    assert s.boundary=='external_unconditioned' and s.buffer_id=='source-external-garage'
    assert s.resistance_m2k_w==pytest.approx(1/.8-.26)
    assert s.solar_absorptance==s.sky_view==0
    assert e['boundary']=='ExternalUnconditioned' and d.model_dump_json()==before
    old=a.compile_project(d,base)['actual'].zones[0].thermal_bridges_w_k
    assert actual.zones[0].thermal_bridges_w_k==pytest.approx(old-wall['area_m2']*c.thermal_bridge_delta_u)
    reference=r.build_reference(compiled,c)
    rb=reference['case'].external_unconditioned[0];zid=wall['zone_id']
    u=reference['limits'][wall['id']];g=.7*.02*wall['area_m2']
    assert rb.zone_conductance_w_k[zid]==pytest.approx([wall['area_m2']*u+g]*12)
    assert rb.junction_conductance_w_k[zid]==pytest.approx(g)
    assert rb.zone_conductance_w_k[zid]!=actual.external_unconditioned[0].zone_conductance_w_k[zid]
    assert rb.external_conductance_w_k==[100.]*12
    assert rb.direct_gains_w==actual.external_unconditioned[0].direct_gains_w==[40.]*9504
    assert rb.id not in compiled['services']['zones']
    assert rb.id not in reference['audit']['reference_internal_gain_fraction_audit']
    assert rb.source_basis!=actual.external_unconditioned[0].source_basis
    indicator=envelope_indicator(compiled,actual,configuration=c)
    part=next(e for e in indicator['elements'] if e['id']==wall['id'])
    expected_b=80/(80+wall['area_m2']*.8)
    assert part['reduction_b']==pytest.approx(expected_b)
    assert part['u_assessed_w_m2k']==.8
    assert not part['unconditioned_characterization']['guessed_half_reduction_used']


def test_geometry_reference_selection_uses_documented_unheated_character():
    d,_,c,wall=fixture();compiled=a.compile_project(d,c)
    selections=r.geometry_selections(compiled,c)
    assert selections[wall['id']].adjacent=='unheated_external'
    r.audit_selections(compiled,c,selections)


@pytest.mark.parametrize('damage',['wrong_Hiu','foreign_face','duplicate','wrong_films','missing_reference','interior_neighbour_id'])
def test_incomplete_or_double_source_boundary_is_rejected(damage):
    d,_,cfg,wall=fixture();raw=cfg.model_dump(mode='json');item=raw['external_unconditioned_neighbours'][0]
    if damage=='wrong_Hiu':item['neighbour']['zone_conductance_w_k'][wall['zone_id']][0]+=1
    elif damage=='foreign_face':item['interfaces']['unknown']=item['interfaces'].pop(wall['id'])
    elif damage=='duplicate':raw['external_unconditioned_neighbours'].append(deepcopy(item))
    elif damage=='wrong_films':item['interfaces'][wall['id']]['actual']['declared_own_film_m2k_w']=2
    elif damage=='missing_reference':item['interfaces'][wall['id']]['reference'].pop('classification')
    elif damage=='interior_neighbour_id':item['neighbour']['id']=wall['zone_id']
    with pytest.raises(ValueError):
        c=Assessment.model_validate(raw);compiled=a.compile_project(d,c)
        r.build_reference(compiled,c)


def test_scalar_junction_heat_is_reduced_once_and_not_added_to_outdoor_bridge():
    d,_,cfg,wall=fixture();raw=cfg.model_dump(mode='json');item=raw['external_unconditioned_neighbours'][0]
    zid=wall['zone_id'];g=2.
    item['neighbour']['junction_conductance_w_k']={zid:g}
    item['neighbour']['zone_conductance_w_k']={zid:[wall['area_m2']*.8+g]*12}
    c=Assessment.model_validate(raw);compiled=a.compile_project(d,c);actual=compiled['actual']
    result=envelope_indicator(compiled,actual,configuration=c)
    b=80/(80+wall['area_m2']*.8+g)
    other=sum(z.thermal_bridges_w_k for z in actual.zones)
    conduction=sum(e['area_m2']*e['u_assessed_w_m2k']*e['reduction_b'] for e in result['elements'])
    assert result['htr_w_k']==pytest.approx(conduction+other+g*b)


def test_absent_extension_preserves_old_serialization():
    _,base,_,_=fixture()
    assert 'external_unconditioned_neighbours' not in base.model_dump(mode='json')
