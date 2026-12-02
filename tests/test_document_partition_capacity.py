"""Retain source panels when extending a three-entrance source recipe."""
import copy
import pytest
from pydantic import ValidationError
from backend.document_building import Recipe
from backend import document_building
from backend.models import Room
from test_document_building import fixture


def test_three_entrance_panel_inventory_is_retained_without_collapsing_panels():
    _, recipe = fixture()
    ref = recipe.blocks[0].reference.model_dump()
    raw = recipe.model_dump(mode='json')
    raw['partitions'] = [dict(id=f'panel-{i}', block_id='ground', reference=ref,
        trace=dict(sheet_id='ground', points=[[.2, .7], [.3, .7]]),
        thickness_m=.1) for i in range(950)]
    parsed = Recipe.model_validate(raw)
    assert len(parsed.partitions) == 950
    assert [p.id for p in parsed.partitions] == [p['id'] for p in raw['partitions']]
    excessive = copy.deepcopy(raw)
    excessive['partitions'] += [dict(excessive['partitions'][0], id=f'extra-{i}') for i in range(251)]
    with pytest.raises(ValidationError, match='at most 1200'):
        Recipe.model_validate(excessive)


def test_uploaded_plain_text_confirmation_has_one_logical_source_page():
    doc, recipe = fixture()
    doc.evidence[0]['pages'] = 0
    # TXT uploads have no rendered PDF pages. Logical page1 follows the
    # SourceRef contract already used by the rest of the evidence intake.
    document_building.prepare(doc, recipe)
    recipe.blocks[0].reference.page = 2
    with pytest.raises(ValueError, match='strana dokumentace'):
        document_building.prepare(doc, recipe)


def test_assembled_room_keeps_119_vertices_without_simplifying_source_jambs():
    import math
    polygon=[(math.cos(i*2*math.pi/119),math.sin(i*2*math.pi/119)) for i in range(119)]
    room=Room(id='assembled',name='Assembled source outline',polygon=polygon)
    assert room.polygon==polygon
    with pytest.raises(ValidationError, match='at most 256'):
        Room(id='too-many',name='Finite bound',polygon=polygon*3)
