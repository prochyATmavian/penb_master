"""Bounded two/three-zone operator checks; no annual or vendor calculation.

The kernel probes stop after a few actual implicit steps. Expected matrices,
energy balances and absent cross-zone response are independently assembled;
no tolerance is fitted to a commercial result or the norm's annual tables.
"""
from copy import deepcopy

import numpy as np
import pytest

from backend import epb_building as kernel
from backend import penb_multizone_acceptance as acceptance
from backend import penb_multizone_core_preservation as current
from backend import penb_reference_calculation as reference
from backend import penb_zone_coupling
from backend.models import Document, Room
from backend.penb_project_adapter import compile_project
from penb_examples import candidate
from test_epb_building import analytic_case, BASIS


@pytest.fixture(scope='module')
def compiled_pair():
    rooms = [Room(id='z1', name='Synthetic west', height=2.7,
                  polygon=[(0, 0), (5, 0), (5, 4), (0, 4)], floor_boundary='outdoors'),
             Room(id='z2', name='Synthetic east', height=2.7,
                  polygon=[(5, 0), (10, 0), (10, 4), (5, 4)], floor_boundary='outdoors')]
    doc = Document(id='uncoupled-multizone-fixture', name='Synthetic two rooms', rooms=rooms)
    cfg = candidate(doc)
    cfg.zone_coupling = acceptance.METHOD
    compiled = compile_project(doc, cfg)
    refs = reference.build_references(compiled, cfg, requirement_regime='existing_or_changed')
    return cfg, compiled, refs


def short_case(cls='D', capacity=120000):
    case = analytic_case(wall_capacity=capacity)
    case.partition_coupling = acceptance.METHOD
    case.partitions[0].mass_class = cls
    for z in case.zones:
        z.initial_temperature_c = z.hours[0].heating_setpoint_c
    return case


def test_real_compiler_and_both_purpose_contexts_are_observed(compiled_pair):
    cfg, compiled, refs = compiled_pair
    before = acceptance.digest(compiled['actual'].model_dump(mode='json'))
    row = current.evaluate(cfg, compiled, refs)
    assert row['uncoupled_operator_mapping_verified']
    assert row['compiler_partition_binding_verified']
    assert row['hour_clock_verified'] and row['reference_contexts_verified']
    assert row['references']['classification']['input_sha256'] != row['references']['requirement']['input_sha256']
    assert before == acceptance.digest(compiled['actual'].model_dump(mode='json'))
    # A partition operator never certifies real zoning, C_R or whole-PENB.
    assert not row['normative_zone_delineation_verified']
    assert not row['reference_capacity_convention_verified']
    assert not row['full_thermal_solver_verified']
    assert not row['full_czech_penb_validated'] and not row['can_issue']


@pytest.mark.parametrize('cls,shares,classes', [
    ('I', (0, 1), ('I', 'I')), ('E', (1, 0), ('I', 'I')),
    ('IE', (.5, .5), ('I', 'I')), ('D', (.5, .5), ('D', 'D'))])
def test_independent_four_standard_class_and_film_orientations(cls, shares, classes):
    case = short_case(cls)
    case.partitions[0].hci_a_w_m2k = 1.7
    case.partitions[0].hci_b_w_m2k = 3.2
    row = acceptance.inspect_case(case)
    assert row['uncoupled_operator_mapping_verified']
    prepared, _ = penb_zone_coupling.prepare(case)
    for z, share, kind, film in zip(prepared.zones, shares, classes, (1.7, 3.2)):
        half = z.surfaces[0]
        assert half.capacity_j_m2k == 120000*share
        assert half.mass_class == kind and half.hci_w_m2k == film
        assert half.resistance_m2k_w == 1
        assert half.hce_w_m2k == half.hre_w_m2k == half.sky_view == half.solar_absorptance == 0
    assert sum(z.surfaces[0].area_m2*z.surfaces[0].capacity_j_m2k for z in prepared.zones) == 1200000


@pytest.mark.parametrize('field,value', [
    ('resistance_m2k_w', 2.), ('hci_w_m2k', 1.), ('hce_w_m2k', 1.),
    ('capacity_j_m2k', 120001.), ('mass_class', 'I'), ('id', 'wrong-cut')])
def test_mutated_prepared_half_never_reuses_audit_flags(field, value):
    case = short_case()
    prepared, _ = penb_zone_coupling.prepare(case)
    setattr(prepared.zones[0].surfaces[0], field, value)
    row = acceptance.inspect_case(case, prepared_case=prepared)
    assert not row['uncoupled_operator_mapping_verified']
    assert 'production_midplane_transform_mismatch' in row['reasons']


def test_transform_cannot_change_local_gains_or_existing_weather():
    case = short_case()
    prepared, _ = penb_zone_coupling.prepare(case)
    prepared.zones[0].hours[0].internal_gains_w = 12.
    row = acceptance.inspect_case(case, prepared_case=prepared)
    assert not row['uncoupled_operator_mapping_verified']


def test_saved_production_audit_cannot_approve_a_changed_transform(monkeypatch):
    case = short_case()
    production = penb_zone_coupling.prepare

    def changed(source):
        prepared, audit = production(source)
        prepared.zones[0].surfaces[0].resistance_m2k_w *= 2
        audit['normative_zoning_verified'] = True
        return prepared, audit

    monkeypatch.setattr(penb_zone_coupling, 'prepare', changed)
    row = acceptance.inspect_case(case)
    assert not row['uncoupled_operator_mapping_verified']
    assert 'production_midplane_transform_mismatch' in row['reasons']


@pytest.mark.parametrize('mutation,reason', [
    ('hour', 'hour_clock_mismatch:Z1'), ('weather', 'zone_weather_clock_mismatch:Z2'),
    ('warmup', 'hour_clock_mismatch:Z1'), ('length', 'hour_clock_mismatch:Z1')])
def test_in_process_clock_mutations_are_detected(mutation, reason):
    case = short_case()
    if mutation == 'hour':
        case.zones[0].hours[745].hour_ending = 24
    elif mutation == 'weather':
        case.zones[1].hours[745].temperature_c = 1
    elif mutation == 'warmup':
        case.zones[0].warmup_hours = 0
    else:
        case.zones[0].hours.pop()
    row = acceptance.inspect_case(case)
    assert not row['uncoupled_operator_mapping_verified']
    assert reason in row['reasons']


@pytest.mark.parametrize('mode', ['simultaneous_research', 'annex_d_iterated', 'annex_d_previous_surface'])
def test_simultaneous_and_incomplete_annex_d_are_not_approved_by_relabelling(mode):
    case = short_case()
    case.partition_coupling = mode
    row = acceptance.inspect_case(case)
    assert not row['uncoupled_operator_mapping_verified']
    assert 'unsupported_partition_coupling:' + mode in row['reasons']


def test_centered_mass_alternative_does_not_gain_standard_class_acceptance():
    row = acceptance.inspect_case(short_case('M'))
    assert not row['uncoupled_operator_mapping_verified']
    assert 'nonstandard_partition_mass_class:wall' in row['reasons']


@pytest.mark.parametrize('explicit_unconditioned', [True, False])
def test_unconditioned_neighbour_is_not_silently_made_adiabatic(explicit_unconditioned):
    case = short_case()
    case.zones[1].unconditioned = explicit_unconditioned
    case.zones[1].heating_capacity_w = case.zones[1].cooling_capacity_w = 0
    row = acceptance.inspect_case(case)
    assert not row['uncoupled_operator_mapping_verified']
    assert 'conditioned_adjacent_zone_required:Z2' in row['reasons']


@pytest.mark.parametrize('kind', ['air_links', 'thermal_links', 'directed_airflow'])
def test_hidden_zero_interzone_paths_are_rejected(kind):
    case = short_case()
    if kind == 'air_links':
        case.air_links = [kernel.AirLink(id='air', zone_a='Z1', zone_b='Z2', flow_m3_h=0,
            air_capacity_wh_m3k=.34, source_basis=BASIS)]
    elif kind == 'thermal_links':
        case.thermal_links = [kernel.ThermalLink(id='bridge', zone_a='Z1', zone_b='Z2',
            conductance_w_k=1, source_basis=BASIS)]
    else:
        # Bypass typed assignment deliberately to test that a current source
        # object, rather than a historical successful validation, is checked.
        case.directed_airflow = {'hidden': True}
    if kind == 'directed_airflow':
        with pytest.warns(UserWarning, match='Pydantic serializer warnings'):
            row = acceptance.inspect_case(case)
    else:
        row = acceptance.inspect_case(case)
    assert not row['uncoupled_operator_mapping_verified']
    assert 'unsupported_' + kind in row['reasons']


@pytest.mark.parametrize('mutation,reason', [
    ('cfg', 'configuration_identity_mismatch'),
    ('construction', 'partition_construction_capacity_binding_mismatch:'),
    ('missing', 'complete_partition_construction_binding_required'),
    ('geometry', 'partition_geometry_binding_mismatch:')])
def test_current_compiler_bindings_cannot_be_replaced_by_saved_booleans(compiled_pair, mutation, reason):
    cfg, compiled, refs = deepcopy(compiled_pair)
    compiled['uncoupled_operator_mapping_verified'] = True
    p = compiled['actual'].partitions[0]
    if mutation == 'cfg':
        cfg.thermal_bridge_delta_u = .001
    elif mutation == 'construction':
        p.capacity_j_m2k += 1
    elif mutation == 'missing':
        compiled['partition_constructions'] = {}
    else:
        next(e for e in compiled['reference_elements'] if e['id'] == p.id)['area_m2'] += 1
    row = current.evaluate(cfg, compiled, refs)
    assert not row['uncoupled_operator_mapping_verified']
    assert any(r.startswith(reason) for r in row['reasons'])


@pytest.mark.parametrize('mutation,reason', [
    ('stale', 'reference_case_identity_mismatch'),
    ('purpose', 'reference_purpose_binding_mismatch'),
    ('area', 'reference_floor_area_not_inherited:'),
    ('weather', 'reference_weather_clock_not_inherited:'),
    ('partition', 'reference_partition_topology_not_inherited')])
def test_reference_context_must_retain_live_identity_topology_and_clock(compiled_pair, mutation, reason):
    cfg, compiled, refs = deepcopy(compiled_pair)
    r = refs['classification']
    if mutation == 'purpose':
        r['purpose'] = 'requirement'
    elif mutation == 'area':
        r['case'].zones[0].floor_area_m2 += 1
    elif mutation == 'weather':
        for z in r['case'].zones:
            z.hours[745].temperature_c += 1
    elif mutation == 'partition':
        r['case'].partitions[0].area_m2 += 1
    else:
        r['case'].zones[0].hours[745].internal_gains_w += 1
    if mutation != 'stale':
        r['thermal_input_sha256'] = acceptance.digest(r['case'].model_dump(mode='json'))
    row = current.evaluate(cfg, compiled, refs)
    assert row['uncoupled_operator_mapping_verified']
    assert not row['reference_contexts_verified']
    assert any(reason in value for value in row['reference_reasons'])


def test_reference_purposes_do_not_share_a_mutable_case(compiled_pair):
    cfg, compiled, refs = deepcopy(compiled_pair)
    refs['requirement'] = refs['classification']
    row = acceptance.evaluate(cfg, compiled, refs)
    assert not row['reference_contexts_verified']
    assert 'reference_purposes_share_mutable_case' in row['reference_reasons']


def test_malformed_reference_receipt_cannot_crash_or_approve_contexts(compiled_pair):
    cfg, compiled, _ = compiled_pair
    row = acceptance.evaluate(cfg, compiled, dict(classification={}, requirement={}))
    assert not row['reference_contexts_verified']
    assert row['reference_reasons'] == ['classification:typed_reference_case_required',
                                       'requirement:typed_reference_case_required']


def test_explicit_not_applicable_requirement_remains_separate(compiled_pair):
    cfg, compiled, refs = compiled_pair
    refs = dict(classification=refs['classification'], requirement=None)
    row = acceptance.evaluate(cfg, compiled, refs)
    assert row['reference_contexts_verified']
    assert row['references']['requirement']['applicable'] is False
    assert not acceptance.evaluate(cfg, compiled)['reference_contexts_verified']


def test_optional_current_document_composes_source_bound_capacity_without_approval_flags(compiled_pair):
    cfg, compiled, refs = compiled_pair
    unrelated = Document(id='wrong-document', name='Unsourced unrelated input',
        rooms=[Room(id='unrelated', name='Other', height=2.7,
            polygon=[(0, 0), (1, 0), (1, 1), (0, 1)], floor_boundary='outdoors')])
    row = current.evaluate(cfg, compiled, refs, source_document=unrelated)
    assert row['uncoupled_operator_mapping_verified']
    assert set(row['reference_capacity_contexts']) == {'classification', 'requirement'}
    assert not row['reference_capacity_convention_verified']
    for value in row['reference_capacity_contexts'].values():
        assert not value['useful_internal_area_source_verified']
        assert not value['reference_internal_aggregate_component_verified']


def test_changed_reviewed_core_does_not_self_refresh_hashes(compiled_pair, monkeypatch):
    monkeypatch.setitem(acceptance.REVIEWED_CORE_SHA256, 'penb_zone_coupling.py', '0'*64)
    cfg, compiled, refs = compiled_pair
    row = acceptance.evaluate(cfg, compiled, refs)
    assert not row['uncoupled_operator_mapping_verified']
    assert 'reviewed_numerical_core_changed' in row['reasons']


def test_changed_boundary_helper_cannot_reuse_uncoupled_review(compiled_pair, monkeypatch):
    cfg, compiled, refs = compiled_pair
    read_bytes = current.Path.read_bytes

    def changed(path):
        content = read_bytes(path)
        return content + b'\n# altered helper\n' if path.name == 'penb_boundary_intervention.py' else content

    monkeypatch.setattr(current.Path, 'read_bytes', changed)
    row = current.evaluate(cfg, compiled, refs)
    assert not row['uncoupled_operator_mapping_verified']
    assert 'reviewed_numerical_core_changed' in row['reasons']
    assert 'unreviewed_current_boundary_intervention_source' in row['inactive_multizone_core_preservation']['reasons']


class ProbeComplete(Exception):
    pass


def first_steps(case, monkeypatch, count=4):
    """Observe the real kernel and stop before an annual simulation occurs."""
    matrices, solves, steps = [], [], []
    factorize, control = kernel.splu, kernel.thermostat

    class Factor:
        def __init__(self, matrix):
            matrices.append(matrix.toarray())
            self.factor = factorize(matrix)

        def solve(self, rhs):
            value = self.factor.solve(rhs)
            solves.append((np.array(rhs), np.array(value)))
            return value

    def stop_control(*args):
        power, temperature, iterations = control(*args)
        # First two solves are the actual heating/cooling gain responses;
        # following solves are actual no-HVAC states for each hourly RHS.
        free = solves[-1][1]
        state = free + solves[0][1] @ np.maximum(power, 0) + solves[1][1] @ np.minimum(power, 0)
        steps.append(dict(power=power, temperature=temperature, state=state,
            rhs=solves[-1][0], matrix=matrices[-1]))
        if len(steps) == count:
            raise ProbeComplete
        return power, temperature, iterations

    with monkeypatch.context() as local:
        local.setattr(kernel, 'splu', Factor)
        local.setattr(kernel, 'thermostat', stop_control)
        with pytest.raises(ProbeComplete):
            kernel.calculate(case)
    return matrices[0], steps


def independent_matrix(case):
    """Hand derived half-wall matrix for the explicit analytic fixture only."""
    nz = len(case.zones)
    caps = np.zeros(nz+5*nz)
    matrix = np.zeros((len(caps), len(caps)))
    blocks = []
    expected_shares = {'I': (0., 1.), 'E': (1., 0.), 'IE': (.5, .5), 'D': (.5, .5)}
    p = case.partitions[0]
    for i, (z, share) in enumerate(zip(case.zones, expected_shares[p.mass_class])):
        nodes = np.arange(nz+5*i, nz+5*(i+1))
        blocks.append(np.r_[i, nodes])
        caps[i] = z.floor_area_m2*z.air_furniture_capacity_j_m2k
        weights = np.array([.125, .25, .25, .25, .125] if p.mass_class == 'D' else [0, 0, 0, 0, 1])
        caps[nodes] = p.area_m2*p.capacity_j_m2k*share*weights
        conductances = p.area_m2*np.array([6., 3., 3., 6.])/(p.resistance_m2k_w/2)
        for left, right, g in zip(nodes[:-1], nodes[1:], conductances):
            matrix[left, left] += g
            matrix[right, right] += g
            matrix[left, right] -= g
            matrix[right, left] -= g
        g = p.area_m2*getattr(p, 'hci_'+('a' if i == 0 else 'b')+'_w_m2k')
        matrix[i, i] += g
        matrix[nodes[-1], nodes[-1]] += g
        matrix[i, nodes[-1]] -= g
        matrix[nodes[-1], i] -= g
        matrix[i, i] += z.hours[0].airflow_m3_h*z.air_capacity_wh_m3k
    matrix[np.diag_indices(len(caps))] += caps/3600
    return matrix, caps, blocks


@pytest.mark.parametrize('cls', ['I', 'E', 'IE', 'D'])
def test_actual_kernel_matrix_and_short_balances_match_independent_half_walls(cls, monkeypatch):
    case = short_case(cls)
    matrix, steps = first_steps(case, monkeypatch)
    expected, capacity, blocks = independent_matrix(case)
    np.testing.assert_allclose(matrix, expected, rtol=0, atol=1e-12)
    np.testing.assert_array_equal(matrix[np.ix_(blocks[0], blocks[1])], 0)
    np.testing.assert_array_equal(matrix[np.ix_(blocks[1], blocks[0])], 0)
    old = np.r_[[z.initial_temperature_c for z in case.zones],
                np.repeat([z.initial_temperature_c for z in case.zones], 5)]
    for n, step in enumerate(steps):
        storage = float(capacity @ (step['state']-old))/3600
        external = sum(z.hours[n].airflow_m3_h*z.air_capacity_wh_m3k *
            (z.hours[n].temperature_c-step['state'][i]) for i, z in enumerate(case.zones))
        inputs = sum(z.hours[n].internal_gains_w for z in case.zones) + sum(step['power'])
        assert storage == pytest.approx(external+inputs, abs=1e-7)
        old = step['state']
        assert step['power'] == pytest.approx([200, 160], abs=1e-7)


def test_perturbing_one_room_does_not_heat_or_cool_its_neighbour(monkeypatch):
    baseline = short_case()
    _, before = first_steps(baseline, monkeypatch)
    changed = short_case()
    for h in changed.zones[1].hours:
        h.internal_gains_w = 100
    _, after = first_steps(changed, monkeypatch)
    for a, b in zip(before, after):
        assert a['power'][0] == pytest.approx(b['power'][0], abs=1e-9)
        assert a['temperature'][0] == pytest.approx(b['temperature'][0], abs=1e-9)
        assert a['power'][1]-b['power'][1] == pytest.approx(100, abs=1e-7)


def test_third_independent_zone_is_preserved_without_invented_partition():
    case = short_case()
    third = case.zones[1].model_copy(deep=True)
    third.id = 'Z3'
    third.surfaces = [kernel.Surface(id='third-adiabatic', kind='opaque', boundary='adiabatic',
        area_m2=10, resistance_m2k_w=1, capacity_j_m2k=0, mass_class='I',
        hci_w_m2k=2.5, hri_w_m2k=5.13, hce_w_m2k=0, hre_w_m2k=0,
        solar_absorptance=0, window_solar_transmittance=0, solar_plane='dummy', sky_view=0)]
    case.zones.append(third)
    row = acceptance.inspect_case(case)
    assert row['uncoupled_operator_mapping_verified']
    assert len(row['cuts']) == 2


def test_actual_three_zone_chain_has_no_remote_matrix_or_gain_response(monkeypatch):
    case = short_case()
    third = case.zones[1].model_copy(deep=True)
    third.id = 'Z3'
    case.zones.append(third)
    partition = case.partitions[0].model_copy(deep=True)
    partition.id, partition.zone_a, partition.zone_b, partition.mass_class = 'wall2', 'Z2', 'Z3', 'IE'
    case.partitions.append(partition)
    before_matrix, before = first_steps(case, monkeypatch)
    prepared, _ = penb_zone_coupling.prepare(case)
    blocks, index = [], len(case.zones)
    for i, z in enumerate(prepared.zones):
        size = sum(5 if s.kind == 'opaque' else 2 for s in z.surfaces)
        blocks.append(np.r_[i, np.arange(index, index+size)])
        index += size
    for i, block in enumerate(blocks):
        for j, other in enumerate(blocks):
            if i != j:
                np.testing.assert_array_equal(before_matrix[np.ix_(block, other)], 0)
    for h in case.zones[1].hours:
        h.internal_gains_w = 50
    _, after = first_steps(case, monkeypatch)
    for a, b in zip(before, after):
        assert a['power'][[0, 2]] == pytest.approx(b['power'][[0, 2]], abs=1e-9)
        assert a['power'][1]-b['power'][1] == pytest.approx(50, abs=1e-7)

