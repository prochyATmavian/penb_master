"""E2: provenance-only successor of the retained sourceE authored fixture.

SourceE already explicitly adopts the unchanged room/zoning source. This
wrapper registers that same existing source on the zones Input as required
by its stricter consumer. No new building facts, source asset or hash exists.
"""
from copy import deepcopy

from backend import penb, store
from penb_shared_floor_store_document_sources import (
    prepared_documented_shared_case, physical_intake, digest, ASSET,
)


def prepared_documented_shared_case_e2(tmp_path, monkeypatch):
    client, doc, body, source_E = prepared_documented_shared_case(tmp_path, monkeypatch)
    before = doc.model_dump(mode='json')
    records = deepcopy(list(penb.input_map(doc).values()))
    physical_before = physical_intake(records)
    zones = next(row for row in records if row['key'] == 'zones')
    ref = dict(asset_id=ASSET, page=1)
    assert ref not in zones['source_refs']
    original_zone_value = deepcopy(zones['value'])
    zones['source_refs'].append(ref)
    zones['source_note'] += (' E2 provenance correction: existing sourceE expressly adopts these unchanged '
        'current room/zoning records as the proposed design; the same reviewed sourceE page is now '
        'registered on this zones Input. No numerical or factual value is changed.')
    doc = penb.save_inputs(doc, penb.Configuration(revision=doc.revision, engine='custom',
        goal_enabled=True, inputs=[zones]))
    doc = store.save(doc, expected=doc.revision)
    after = doc.model_dump(mode='json')
    assert physical_intake(list(penb.input_map(doc).values())) == physical_before
    assert penb.input_map(doc)['zones']['value'] == original_zone_value
    for key in ('rooms','settings','evidence','source_data','name'):
        assert before[key] == after[key], key
    return client, doc, dict(body, revision=doc.revision), dict(source_E,
        provenance_wrapper='E2-existing-sourceE-to-zones-Input-binding-only',
        original_source_E_preserved=True, new_evidence_asset_created=False,
        all_fact_values_states_hashes_and_page_reviews_preserved=True,
        only_Input_zones_source_ref_and_note_changed=True,
        original_zones_value_preserved=True, physical_calculation_groups_exactly_preserved=True,
        physical_calculation_groups_sha256=digest(physical_before),
        annual_called=False, whole_PENB_accepted=False, can_issue=False)
