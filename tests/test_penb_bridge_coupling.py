"""Analytical stationary network and source/run binding for boundary coupling."""
import pytest

from backend import penb_bridge_coupling as coupling
from test_penb_construction_boundaries import BASIS


def request():
    def run(ident, a, b, outdoors):
        # Independent star network with a free solid node and 3, 6, 9 W/(m K).
        node = (3*a + 6*b + 9*outdoors)/18
        return dict(id=ident, source_basis=BASIS, boundary_temperature_c=dict(a=a,b=b,out=outdoors),
            heat_flow_into_detail=dict(a=3*(a-node), b=6*(b-node), out=9*(outdoors-node)))

    return dict(source_basis=BASIS, numerical_model_validation_basis=BASIS, geometry_and_boundary_basis=BASIS,
        dimension_system='external', flow_unit='W/m', section_length_m=4.,
        boundaries=dict(a='indoor_operative', b='indoor_operative', out='outdoor_air'),
        source_balance_tolerance=1e-8, tolerance_source_basis=BASIS,
        runs=[run('first', 19., 8., 8.), run('second', 13., 21., 13.)],
        check_runs=[run('unused_excitation', 23., 21., -8.)],
        accounted_paths_basis=BASIS,
        accounted_paths=[dict(id='partition',boundaries=['b','a'],conductance_w_k=3.,source_basis=BASIS),
            dict(id='façade',boundaries=['a','out'],conductance_w_k=7.,source_basis=BASIS)],
        operating_states=[dict(id='hour',boundaries=dict(a=dict(kind='indoor_operative',air_c=22.,mean_radiant_c=18.),
            b=dict(kind='indoor_operative',air_c=14.,mean_radiant_c=18.),out=dict(kind='outdoor_air',temperature_c=0.)))])


@pytest.mark.parametrize('unit', ['W/m','W'])
def test_star_network_and_operating_ledger(unit):
    raw = request()
    if unit == 'W':
        raw.update(flow_unit=unit, section_length_m=None)
        for run in raw['runs'] + raw['check_runs']:
            run['heat_flow_into_detail'] = {key: value*4 for key,value in run['heat_flow_into_detail'].items()}
    result = coupling.calculate(raw)
    pairs = {tuple(row['boundaries']):row for row in result['pair_conductances']}
    assert {key:row['gross_conductance_w_k'] for key,row in pairs.items()} == pytest.approx({
        ('a','b'):4., ('a','out'):6., ('b','out'):12.})
    assert {key:row['incremental_conductance_w_k'] for key,row in pairs.items()} == pytest.approx({
        ('a','b'):1., ('a','out'):-1., ('b','out'):12.})
    assert pairs['a','b']['already_accounted_path_ids'] == ['partition']
    assert [row['role'] for row in result['source_run_checks']] == ['identification','identification','check']
    assert max(row['maximum_absolute_error'] for row in result['source_run_checks']) < 1e-12
    state, = result['operating_states']
    assert state['boundary_temperature_c'] == dict(a=20., b=16., out=0.)
    assert state['gross_heat_flow_into_detail_w'] == pytest.approx(dict(a=136., b=176., out=-312.))
    assert state['incremental_heat_flow_into_detail_w'] == pytest.approx(dict(a=-16., b=188., out=-172.))
    assert not result['main_assessment_integrated'] and not result['can_issue']


def test_rank_failure_is_explicit():
    raw = request()
    raw['runs'][1] = dict(raw['runs'][0], id='distinct-id-same-excitation')
    with pytest.raises(ValueError, match='rozlišit všechny'):
        coupling.calculate(raw)


def test_four_ports_keep_disconnected_pair_coefficients_zero():
    raw = request()
    raw.update(flow_unit='W', section_length_m=None, accounted_paths=[], operating_states=[], check_runs=[])
    raw['boundaries']['c'] = 'indoor_operative'
    conductances = {('a','b'):2., ('a','out'):3., ('b','c'):5.}
    ids = sorted(raw['boundaries'])
    raw['runs'] = []
    for hot in ('a','b','c'):
        temperatures = {key:20. if key==hot else 10. for key in ids}
        flows = dict.fromkeys(ids, 0.)
        for (left,right), value in conductances.items():
            flow = value*(temperatures[left]-temperatures[right])
            flows[left] += flow
            flows[right] -= flow
        raw['runs'].append(dict(id=hot,source_basis=BASIS,boundary_temperature_c=temperatures,
            heat_flow_into_detail=flows))
    result = coupling.calculate(raw)
    assert {tuple(row['boundaries']):row['gross_conductance_w_k'] for row in result['pair_conductances']} == pytest.approx(
        dict(conductances) | {('a','c'):0., ('b','out'):0., ('c','out'):0.})


def test_source_balance_and_held_out_prediction_checked_separately():
    raw = request()
    flows = raw['check_runs'][0]['heat_flow_into_detail']
    flows['a'] += .5
    with pytest.raises(ValueError, match='součet toků'):
        coupling.calculate(raw)
    flows['b'] -= .5
    with pytest.raises(ValueError, match='reciproční nezáporné vazby'):
        coupling.calculate(raw)


def physibel_b17_request():
    # Exact L, U and b values from cells I9:K11 of the public B17 workbook.
    # Reconstruct the balanced unit excitations from the published pair L values.
    # The independent expected residuals are the workbook's cells I12:K12.
    basis = dict(title='Physibel B17, Thermal bridge heat loss analysis in case of 3 environments',
        edition='2022', locator='Calculator_L_psi_3_environments.xlsx, I9:K12',
        sha256='47f51eaf9c91dbc53e46d5741973f289abe15a495970216858ef44c8e2b54635')
    length = 4.
    runs = [dict(id=label, source_basis=basis, boundary_temperature_c=dict(zip(('out','a','b'), temperatures)),
        heat_flow_into_detail=dict(zip(('out','a','b'), flows))) for label, temperatures, flows in (
        ('out', (1,0,0), (.5926,-.1928,-.3998)),
        ('a', (0,1,0), (-.1928,.3608,-.168)),
        ('b', (0,0,1), (-.3998,-.168,.5678)),
    )]
    return dict(source_basis=basis, numerical_model_validation_basis=basis, geometry_and_boundary_basis=basis,
        dimension_system='internal', flow_unit='W/m', section_length_m=length,
        boundaries=dict(out='outdoor_air', a='indoor_operative', b='indoor_operative'),
        source_balance_tolerance=1e-8, tolerance_source_basis=basis, runs=runs,
        accounted_paths_basis=basis, accounted_paths=[dict(id=name, boundaries=pair,
            conductance_w_k=u*width*length, source_basis=basis) for name, pair, u, width in (
                ('side-a', ('a','out'), .162, 1.), ('partition', ('a','b'), .159, 1.1),
                ('side-b', ('b','out'), .350, 1.))],
        operating_states=[dict(id='unequal-indoor-temperatures', boundaries=dict(
            out=dict(kind='outdoor_air',temperature_c=0.), a=dict(kind='indoor_operative',air_c=21.,mean_radiant_c=19.),
            b=dict(kind='indoor_operative',air_c=13.,mean_radiant_c=11.)))])


def test_physibel_b17_three_environments_annex_e():
    raw = physibel_b17_request()
    result = coupling.calculate(raw)
    assert {tuple(row['boundaries']): row['incremental_conductance_w_k']/raw['section_length_m']
        for row in result['pair_conductances']} == pytest.approx({('a','out'):.0308, ('a','b'):-.0069, ('b','out'):.0498})
    state, = result['operating_states']
    assert state['gross_heat_flow_into_detail_w'] == pytest.approx(dict(out=-34.6144, a=20.8, b=13.8144))
    assert state['incremental_heat_flow_into_detail_w'] == pytest.approx(dict(out=-4.8544, a=2.2432, b=2.6112))


def test_rejects_nonreciprocal_identification_even_when_total_flows_close():
    raw = request()
    flows = raw['runs'][0]['heat_flow_into_detail']
    flows['b'] += .5
    flows['out'] -= .5
    with pytest.raises(ValueError, match='reciproční nezáporné vazby'):
        coupling.calculate(raw)


def test_outside_temperature_cannot_be_substituted_for_indoor_operative():
    raw = request()
    raw['operating_states'][0]['boundaries']['a'] = dict(kind='outdoor_air', temperature_c=22.)
    with pytest.raises(ValueError, match='druh teploty'):
        coupling.calculate(raw)
