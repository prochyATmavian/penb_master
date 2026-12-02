"""Independent units/eligible-storage proofs; no vendor totals or annual solve."""
from copy import deepcopy

import pytest
from pydantic import ValidationError

from backend import penb_reference_mass_inventory as inventory


BASIS = dict(title='Synthetic source-bound mass inventory', edition='2026-10-29',
    locator='Independent useful area 40 m2; identified mass parts in J/K', sha256='a'*64)


def case():
    return dict(zone_id='Z1', useful_area_m2=40., useful_area_basis=BASIS,
        air_furniture_capacity_j_m2k=10000., air_furniture_basis=BASIS,
        parts=[dict(id='accessible_internal_part', zone_id='Z1', scope='intrazonal',
            capacity_j_k=6_200_000., access_resistance_m2k_w=0.,
            storage_owner='environment_aggregate', source_basis=BASIS)],
        selected_reference_budget_kj_m2k=165., selected_reference_budget_basis=BASIS,
        selected_reference_representation='lumped_accessible_internal')


def test_explicit_lumped_budget_units_useful_area_and_no_automatic_mass_allocation():
    c = case(); result = inventory.calculate(c, represented_node_capacity_j_k={})
    # Hand independent arithmetic, rather than another production helper.
    assert result['air_furniture_capacity_j_k'] == 400_000.
    assert result['directly_accessible_internal_capacity_j_k'] == 6_200_000.
    assert result['environment_capacity_j_k'] == 6_600_000.
    assert result['environment_areal_capacity_j_m2k'] == 165_000.
    assert result['selected_reference_budget_j_k'] == 6_600_000.
    assert result['selected_budget_accounting_closed']
    assert not result['mandatory_Czech_CR165_embedding_proven']
    assert not result['whole_PENB_acceptance'] and not result['can_issue']
    assert not result['source_bases_authenticated']


@pytest.mark.parametrize('scope', ['interzone', 'exterior', 'ground'])
def test_a_room_facing_boundary_is_not_an_eligible_intrazonal_mass(scope):
    c = case(); c['parts'][0]['scope'] = scope
    with pytest.raises(ValidationError, match='directly accessible'):
        inventory.calculate(c, represented_node_capacity_j_k={})


@pytest.mark.parametrize('resistance', [1e-15, .001, 2.])
def test_no_tolerance_silently_moves_mass_behind_a_finite_resistance_to_air_node(resistance):
    c = case(); c['parts'][0]['access_resistance_m2k_w'] = resistance
    with pytest.raises(ValidationError, match='without thermal resistance'):
        inventory.calculate(c, represented_node_capacity_j_k={})


def test_lumped_and_separate_storage_cannot_own_the_same_part():
    c = case(); c['parts'][0]['node_id'] = 'node-one'
    with pytest.raises(ValidationError, match='same storage'):
        inventory.calculate(c, represented_node_capacity_j_k={'node-one': 6_200_000.})


def test_explicit_budget_can_keep_source_defined_internal_nodes_without_claiming_equal_dynamics():
    c = case(); c['selected_reference_representation'] = 'explicit_internal_inventory'
    c['parts'][0].update(storage_owner='separate_nodes', node_id='internal', access_resistance_m2k_w=.2)
    result = inventory.calculate(c, represented_node_capacity_j_k={'internal': 6_200_000.})
    assert result['environment_capacity_j_k'] == 400_000.
    assert result['represented_reference_internal_budget_j_k'] == 6_600_000.
    assert result['selected_budget_accounting_closed']
    assert not result['different_mass_distributions_claimed_dynamically_equivalent']


def test_lumped165_cannot_conceal_additional_intrazonal_storage():
    c = case(); part = deepcopy(c['parts'][0]); part.update(id='extra',
        capacity_j_k=100., storage_owner='separate_nodes', node_id='internal-extra')
    c['parts'].append(part)
    with pytest.raises(ValueError, match='unexplained intra-zone storage'):
        inventory.calculate(c, represented_node_capacity_j_k={'internal-extra': 100.})


@pytest.mark.parametrize('damage', ['unknown_node', 'missing_node', 'changed_node_capacity', 'duplicated_part', 'wrong_zone'])
def test_current_physical_node_inventory_must_be_complete_and_exclusive(damage):
    c = case(); c['selected_reference_representation'] = 'explicit_internal_inventory'
    c['parts'][0].update(storage_owner='separate_nodes', node_id='internal')
    nodes = {'internal': 6_200_000.}
    if damage == 'unknown_node': nodes['other'] = 100.
    elif damage == 'missing_node': nodes = {}
    elif damage == 'changed_node_capacity': nodes['internal'] += 1.
    elif damage == 'duplicated_part': c['parts'].append(deepcopy(c['parts'][0]))
    elif damage == 'wrong_zone': c['parts'][0]['zone_id'] = 'Z2'
    with pytest.raises(ValueError): inventory.calculate(c, represented_node_capacity_j_k=nodes)


def test_no_silent_filling_of_reference_budget_or_energy_reference_area_substitution():
    c = case(); c['parts'][0]['capacity_j_k'] -= 1.
    with pytest.raises(ValueError, match='no residual mass'):
        inventory.calculate(c, represented_node_capacity_j_k={})
    c = case(); c['useful_area_m2'] = 50.
    with pytest.raises(ValueError, match='not closed'):
        inventory.calculate(c, represented_node_capacity_j_k={})


def test_no_reference_budget_is_an_explicit_supported_internal_aggregate_not_automatic165():
    c = case()
    for key in ['selected_reference_budget_kj_m2k', 'selected_reference_budget_basis', 'selected_reference_representation']:
        c.pop(key)
    c['parts'] = []
    result = inventory.calculate(c, represented_node_capacity_j_k={})
    assert result['environment_areal_capacity_j_m2k'] == 10000.
    assert not result['selected_budget_accounting_closed']


@pytest.mark.parametrize('budget',[None,120.,200.])
def test_actual_inventory_cannot_override_conditioned_reference_statutory_budget(budget):
    c=case()
    if budget is None:
        for k in ['selected_reference_budget_kj_m2k','selected_reference_budget_basis','selected_reference_representation']:c.pop(k)
    else:
        c['selected_reference_budget_kj_m2k']=budget
        c['parts'][0]['capacity_j_k']=(budget*1000-10000)*40
    raw=dict(zones=[dict(id='Z1',floor_area_m2=40.,air_furniture_capacity_j_m2k=165000.,
        heating_capacity_w=1000.,cooling_capacity_w=0.,surfaces=[])],partitions=[],internal_masses=[])
    # These are valid ACTUAL inventories. They are not a legal reference C_R.
    inventory.apply_to_case(raw,{'Z1':c})
    with pytest.raises(ValueError,match='prescribed C_R=165'):
        inventory.apply_reference_to_case(raw,{'Z1':c})


def test_complete_explicit_reference_budget_retains_original_physical_mass_and_closes_165():
    c=case();c['selected_reference_representation']='explicit_internal_inventory'
    c['parts'][0].update(storage_owner='separate_nodes',node_id='M1',access_resistance_m2k_w=.2)
    raw=dict(zones=[dict(id='Z1',floor_area_m2=40.,air_furniture_capacity_j_m2k=165000.,
        heating_capacity_w=1000.,cooling_capacity_w=0.,surfaces=[])],partitions=[],
        internal_masses=[dict(id='M1',zone_a='Z1',zone_b='Z1',area_m2=20.,capacity_j_m2k=310000.)])
    result,audit=inventory.apply_reference_to_case(raw,{'Z1':c})
    assert result['internal_masses']==raw['internal_masses']
    assert result['zones'][0]['air_furniture_capacity_j_m2k']==10000.
    assert audit['Z1']['represented_reference_internal_budget_j_k']==165000.*40


@pytest.mark.parametrize('change', ['repeat_zone', 'repeat_part', 'repeat_node'])
def test_multiple_zones_cannot_duplicate_a_shared_physical_owner(change):
    first = case(); second = deepcopy(first); second['zone_id'] = 'Z2'
    second['parts'][0].update(zone_id='Z2', id='second-part')
    nodes = {'Z1': {}, 'Z2': {}}
    if change == 'repeat_zone': second['zone_id'] = 'Z1'; second['parts'][0]['zone_id'] = 'Z1'
    elif change == 'repeat_part': second['parts'][0]['id'] = first['parts'][0]['id']
    else:
        for c in [first, second]:
            c['selected_reference_representation'] = 'explicit_internal_inventory'
            c['parts'][0].update(storage_owner='separate_nodes', node_id='shared')
        nodes = {'Z1': {'shared': 6_200_000.}, 'Z2': {'shared': 6_200_000.}}
    with pytest.raises(ValueError): inventory.validate_zones([first, second], represented_nodes_by_zone=nodes)


def test_two_independent_zones_preserve_original_inputs_and_do_not_normalize_envelope_capacity():
    first = case(); second = deepcopy(first); second['zone_id'] = 'Z2'
    second['parts'][0].update(zone_id='Z2', id='second-part')
    before = deepcopy([first, second]); nodes = {'Z1': {}, 'Z2': {}}
    result = inventory.validate_zones([first, second], represented_nodes_by_zone=nodes)
    assert result['Z1']['environment_capacity_j_k'] == result['Z2']['environment_capacity_j_k'] == 6_600_000.
    assert [first, second] == before and nodes == {'Z1': {}, 'Z2': {}}
    assert all(row['no_boundary_mass_reallocated'] for row in result.values())


def test_case_application_consumes_inventory_and_retains_physical_mass_and_resistance():
    c = case(); c['selected_reference_representation'] = 'explicit_internal_inventory'
    c['parts'][0].update(storage_owner='separate_nodes',node_id='M1',access_resistance_m2k_w=.2)
    raw = dict(zones=[dict(id='Z1',floor_area_m2=40.,air_furniture_capacity_j_m2k=165000.,surfaces=[])],
        partitions=[],internal_masses=[dict(id='M1',zone_a='Z1',zone_b='Z1',area_m2=20.,
            capacity_j_m2k=310000.,resistance_m2k_w=.2)])
    before=deepcopy(raw); result,audit=inventory.apply_to_case(raw,{'Z1':c})
    assert raw==before
    assert result['zones'][0]['air_furniture_capacity_j_m2k']==10000.
    assert result['internal_masses']==raw['internal_masses']
    assert audit['Z1']['represented_reference_internal_budget_j_k']==6_600_000.


@pytest.mark.parametrize('damage',['wrong_actual_scope','missing_inside','wrong_area','wrong_capacity'])
def test_case_source_claim_cannot_change_actual_storage_owner_scope_area_or_capacity(damage):
    c=case();c['selected_reference_representation']='explicit_internal_inventory'
    c['parts'][0].update(storage_owner='separate_nodes',node_id='M1')
    raw=dict(zones=[dict(id='Z1',floor_area_m2=40.,air_furniture_capacity_j_m2k=10000.,surfaces=[])],
        partitions=[],internal_masses=[dict(id='M1',zone_a='Z1',zone_b='Z1',area_m2=20.,capacity_j_m2k=310000.)])
    if damage=='wrong_actual_scope': raw['internal_masses'][0]['zone_b']='Z2'
    elif damage=='missing_inside': c['parts']=[]
    elif damage=='wrong_area': raw['zones'][0]['floor_area_m2']=41.
    elif damage=='wrong_capacity': raw['internal_masses'][0]['capacity_j_m2k']+=1.
    with pytest.raises(ValueError): inventory.apply_to_case(raw,{'Z1':c})
