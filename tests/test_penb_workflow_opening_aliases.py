"""A split physical field retains one sourced construction in intake."""
from copy import deepcopy
import pytest
from backend.penb_workflow import _opening_types_match


def fixture():
    return dict(openings=[
        dict(source_opening='lower-fragment',peer_opening='lower-peer',original_opening_ids=['entry']),
        dict(source_opening='upper-fragment',peer_opening=None,original_opening_ids=['entry'])],
        construction_assignments=dict(openings={'lower-fragment':'glazed-door','upper-fragment':'glazed-door'}))


@pytest.mark.parametrize('ident',['entry','lower-fragment','lower-peer','upper-fragment'])
def test_original_canonical_and_peer_identifiers_bind_to_all_their_fragments(ident):
    source=fixture();before=deepcopy(source)
    assert _opening_types_match(source,dict(id='glazed-door',opening_ids=[ident]))
    assert source==before


@pytest.mark.parametrize('damage',['different_upper_type','missing_upper_assignment','unknown_original','wrong_declared_type'])
def test_a_partial_match_or_unknown_id_never_accepts_a_whole_field(damage):
    source=fixture();item=dict(id='glazed-door',opening_ids=['entry'])
    if damage=='different_upper_type':source['construction_assignments']['openings']['upper-fragment']='solid-door'
    elif damage=='missing_upper_assignment':del source['construction_assignments']['openings']['upper-fragment']
    elif damage=='unknown_original':item['opening_ids']=['unknown']
    else:item['id']='solid-door'
    assert not _opening_types_match(source,item)
