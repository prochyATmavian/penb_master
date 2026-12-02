"""New authored D2 documentary source E; no physical change to case D1."""
from copy import deepcopy
import hashlib
import json

from backend import penb, source_data, store, penb_profiles
from backend.penb_document import DocumentData
from penb_shared_floor_store_sources import prepared_shared_case, SOURCE_ID


ADDRESS = 'SYNTHETIC TEST STREET TEST-B7-D2, 00000 fictional municipality'
ASSET = 'D2-authored-document-source-E'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def physical_intake(records):
    """Only the expressly authorized documentary/requirement groups differ."""
    return {r['key']: deepcopy(r['value'].get('calculation', {})) for r in records if r['key'] not in ('identity', 'purpose')}


def prepared_documented_shared_case(tmp_path, monkeypatch):
    client, doc, body, prior = prepared_shared_case(tmp_path, monkeypatch)
    before = doc.model_dump(mode='json')
    records = deepcopy(list(penb.input_map(doc).values()))
    groups = {row['key']: row for row in records}
    physical_before = physical_intake(records)
    prior_document = deepcopy(groups['identity']['value']['calculation']['document_data'])
    heating = groups['heating']['value']['calculation']
    physical_source = heating['shared_heating_dhw_supply']['sources'][0]
    assert physical_source['id'] == SOURCE_ID
    # Report the illuminance of the actual unchanged MPO usage profile; no
    # lighting calculation or observed consumption is used to invent a label.
    lighting = {}
    for zid, use in groups['zones']['value']['calculation']['zones'].items():
        hours = penb_profiles.load()[use['profile_id']]['hours']
        active = [(h['illuminance_lx'] or 0., h['lighting_usage'] or 0.) for h in hours]
        denominator = sum(weight for value, weight in active if value > 0)
        assert denominator > 0
        lux = sum(value * weight for value, weight in active if value > 0) / denominator
        lighting[zid] = dict(active_choice='explicit_hourly', light_source_type='SYNTHETIC authored LED installation',
            average_required_illuminance_lx=float(lux))
    # A possible authored module arrangement consistent with the same3.8kWp.
    # These documentary choices never enter PV production or temperature math.
    photovoltaic = dict(module_type='SYNTHETIC monocrystalline silicon380W module', module_count=10,
        effective_total_area_m2=19., module_efficiency=.20)
    declared_generator = dict(id=SOURCE_ID, fuel='gas', efficiency=physical_source['heating_performance'],
        nominal_output_kw=30., services=['heating', 'dhw'])
    legal = deepcopy(body['legal_scope'])
    assert legal['purpose'] == 'new_building' and legal['building_state'] == 'proposed'
    assert legal['energy_reference_area_m2'] == 140.
    documentary = dict(authored_hypothetical=True, case='B7-shared-D2-document-source-E',
        no_real_building_or_product_authentication=True,
        adoption='The exact numerical geometry, zones, climate, systems and sourceD efficiencies are adopted unchanged as a proposed fictional design; no earlier run or source is rewritten.',
        prior_physical_calculation_groups_sha256=digest(physical_before),
        prior_source_D=prior, identity=dict(address=ADDRESS, building_identifier='SYNTHETIC-B7-SHARED-D2',
            predominant_use='Hypothetical proposed residential test', construction_period='Proposed authored2026 design'),
        legal_facts={k: v for k, v in legal.items() if not isinstance(v, dict)},
        legal_route='new_building/proposed; request-bound CZ264 new_building_from_2022 route, not sale or rent',
        heating_device_inventory=[declared_generator], lighting=lighting,
        lighting_illuminance_definition='Usage-weighted mean of nonzero required illuminance of the unchanged selected MPO profile; reporting-only metadata.',
        photovoltaic=photovoltaic, photovoltaic_consistency='10x380W=3.8kWp and19m2x0.20x1kW/m2=3.8kWp; all three are authored documentary facts, never inferred from output.',
        withheld=dict(annual_dhw_distribution_storage_efficiency='Needs an explicit source/model definition and actual annual boundary; no value invented before calculation.',
            alternatives='Four assessments and any combined package require their own authored source and calculated comparisons; no source or savings invented.',
            specialist='No specialist identity, license, signature or ENEX evidence is fabricated.'))
    raw = ('AUTHORED FICTIONAL SOURCE E BEFORE ANY CALCULATION OUTPUT; DOCUMENTARY D2 SUCCESSOR TO D1.\n' +
        json.dumps(documentary, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()
    source_sha = hashlib.sha256(raw).hexdigest()
    basis = dict(title='Authored fictional D2 documentary source E before output', edition='2026-10-29',
        sha256=source_sha, locator='SourceE documentary identity, proposed design adoption, one shared30kW device, two lighting records and declared3.8kWp module inventory; not real building/product authentication.')
    path = store.DATA / 'evidence' / doc.id / ASSET / 'source.txt'
    path.parent.mkdir(parents=True, exist_ok=False)
    path.write_bytes(raw)
    doc.evidence.append(dict(id=ASSET, filename='source.txt', kind='document', pages=1, sha256=source_sha))
    identity = groups['identity']['value']
    identity.update(address=ADDRESS, building_identifier='SYNTHETIC-B7-SHARED-D2', scope='whole building')
    identity['calculation']['address'] = ADDRESS
    data = deepcopy(prior_document)
    data.update(source_basis=basis, street='SYNTHETIC TEST STREET', house_number='TEST-B7-D2',
        predominant_use=documentary['identity']['predominant_use'],
        construction_period=documentary['identity']['construction_period'],
        building_description='Authored fictional proposed two-zone residential design D2. Exact caseD1 physical geometry, climate, floor heating, shared sourceD and PV/preheater operands are retained; this source completes documentary identity and equipment inventory only.')
    equipment = deepcopy(data['equipment_metadata'])
    assert len(equipment['generators']) == 1 and equipment['generators'][0]['source_id'] == SOURCE_ID
    equipment['lighting'] = {zid: dict(values, source_basis=basis) for zid, values in lighting.items()}
    data['equipment_metadata'] = equipment
    data['template_facts'] = dict(photovoltaic=dict(photovoltaic, source_basis=basis))
    identity['calculation']['document_data'] = DocumentData.model_validate(data).model_dump(mode='json')
    groups['heating']['value']['generators'] = [declared_generator]
    groups['purpose']['value'].update(purpose='new_building', assessed_state='proposed')
    groups['purpose']['value']['calculation']['purpose'] = 'new_building / proposed'
    # Keep request-driven requirement derivation, which is already legitimate.
    # None here is not a missing/invalid requirement route.
    for key in ('identity', 'purpose', 'heating'):
        row = groups[key]
        row.update(status='documented', basis='document', source_refs=[*row.get('source_refs', []), dict(asset_id=ASSET, page=1)],
            source_note='SourceE adopts the unchanged numeric design as proposed and completes documentary identity/device inventory before any output.')
    assert physical_intake(records) == physical_before
    doc.name = 'SYNTHETIC D2 proposed two-zone shared-gas floor PV/store design'
    doc = penb.save_inputs(doc, penb.Configuration(revision=doc.revision, engine='custom', goal_enabled=True, inputs=records))
    positions = {r['key']: i for i, r in enumerate(doc.penb['inputs'])}
    target_values = [
        ('identity-address', 'document_identity', identity['address'], 'identity', 'address'),
        ('calculation-address', 'document_identity', identity['calculation']['address'], 'identity', 'calculation/address'),
        ('document-AKG', 'document_metadata', identity['calculation']['document_data'], 'identity', 'calculation/document_data'),
        ('purpose', 'assessment_purpose', groups['purpose']['value']['purpose'], 'purpose', 'purpose'),
        ('state', 'assessment_state', groups['purpose']['value']['assessed_state'], 'purpose', 'assessed_state'),
        ('purpose-calculation', 'assessment_purpose', groups['purpose']['value']['calculation']['purpose'], 'purpose', 'calculation/purpose'),
        ('one-device-list', 'heating_device_inventory', [declared_generator], 'heating', 'generators'),
    ]
    targets = {f'/penb/inputs/{positions[group]}/value/' + key for ident, prop, value, group, key in target_values}
    # Existing extraction facts remain visible. A documentary parent updated
    # by sourceE supersedes only old claims whose current target value changed.
    updates = []
    tree = doc.model_dump(mode='json')
    for old in (doc.source_data or {}).get('facts', []):
        value = {key: deepcopy(old[key]) for key in source_data.Fact.model_fields if key in old}
        if value.get('disposition') == 'use' and value.get('targets'):
            mismatch = any(source_data.pointer(doc, target, tree) != value['value'] for target in value['targets'])
            if mismatch:
                value.update(disposition='exclude', targets=[], note=value['note'] + ' Superseded only in the new D2 documentary sourceE; original claim/value/source remains retained.')
            else:
                value.update(state='proposed', source_refs=[*value['source_refs'], dict(asset_id=ASSET, page=1, method='text', locator='SourceE unchanged numerical design adoption')],
                    note=value['note'] + ' SourceE explicitly adopts these unchanged numeric facts as the proposed fictional design.')
        updates.append(value)
    fresh = []
    for ident, prop, value, group, key in target_values:
        fresh.append(dict(id='D2-E-' + ident, subject='Authored fictional D2 design sourceE', property=prop,
            status='documented', state='proposed', value=value, unit='record', scope='whole_building', element_ids=[],
            targets=[f'/penb/inputs/{positions[group]}/value/' + key], disposition='use',
            source_refs=[dict(asset_id=ASSET, page=1, method='text', locator='SourceE documentary ' + ident)],
            note='Authored before output; identity, profile-compatible reporting facts and exact single shared-source inventory only.'))
    updates.extend(fresh)
    doc = source_data.record(doc, source_data.Record(revision=doc.revision, facts=updates,
        pages=[dict(asset_id=ASSET, page=1, status='extracted', method='text',
            fact_ids=[f['id'] for f in updates if any(r['asset_id'] == ASSET for r in f.get('source_refs', []))],
            note='SourceE authors the proposed design identity and reporting-only equipment; prior numeric physics adopted unchanged, absent annual comparisons are not invented.')],
        model_context=dict(state='proposed', note='The authored sourceE expressly adopts the exact prior numerical fictional geometry and system inputs as this proposed design before any output.',
            source_refs=[dict(asset_id=ASSET, page=1, method='text', locator='SourceE proposed fictional design adoption')])))
    doc = store.save(doc, expected=doc.revision)
    for key in ('source_basis', 'state_basis', 'geometry_basis', 'use_basis', 'exemption_review_basis', 'decision_date_basis'):
        if key in legal:
            legal[key] = dict(basis, locator='SourceE explicit hypothetical legal fact: ' + key)
    after = doc.model_dump(mode='json')
    assert before['rooms'] == after['rooms'] and before['settings'] == after['settings']
    assert physical_intake(list(penb.input_map(doc).values())) == physical_before
    return client, doc, dict(body, revision=doc.revision, legal_scope=legal), dict(
        new_case='B7-shared-D2', source_asset=ASSET, source_sha256=source_sha,
        original_D1_preserved=prior, physical_calculation_groups_exactly_preserved=True,
        physical_calculation_groups_sha256=digest(physical_before),
        geometry_settings_climate_and_system_operands_unchanged=True,
        documentary_lighting_zone_ids=sorted(lighting), one_shared_generator_id=SOURCE_ID,
        proposed_state_authored_before_output=True, no_annual_eta_or_alternative_result_fabricated=True,
        annual_called=False, whole_PENB_accepted=False, can_issue=False)
