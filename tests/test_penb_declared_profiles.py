"""Input identity and safety of full-path vendor comparison profiles."""
import calendar
import copy
from hashlib import sha256
import pytest
from backend.penb_assessment_models import ZoneUse
from backend.penb_declared_profiles import Profile,resolve
from backend.models import Document,Room
from backend.geometry import horizontal_faces,partitioned_horizontal_faces

BASIS=dict(title='Synthetic control inputs',edition='2026-10-22',sha256='1'*64,locator='Controlled validation only, no normative-use claim')


def profile():
    return dict(id='DECLARED:vendor-80m2',label='Controlled constant20C input',purpose='controlled_validation',source_basis=BASIS,
        hours=[dict(month=m,day=d,hour_ending=h,heating_c=20,cooling_c=None)
               for m in range(1,13) for d in range(1,calendar.monthrange(2001,m)[1]+1) for h in range(1,25)])


def test_declared_inputs_are_not_mpo_and_have_independent_content_hash():
    raw=profile();use=ZoneUse(profile_id=raw['id'],declared_profile=raw)
    first=resolve(use)
    assert len(first['hours'])==8760 and not first['source']['normative_use_verified']
    assert first['source']['kind']=='declared_hourly_profile'
    assert first['hours'][0]['heating_c']==20 and first['hours'][-1]['month']==12
    use.declared_profile.hours[17].heating_c=19
    assert resolve(use)['source']['payload_sha256']!=first['source']['payload_sha256']
    assert first['hours'][17]['heating_c']==20


@pytest.mark.parametrize('mutate',[
    lambda r:r['hours'].pop(),
    lambda r:r['hours'][0].update(hour_ending=2),
    lambda r:r['hours'][1].update(day=29,month=2),
    lambda r:r['hours'][3].update(heating_c=30,cooling_c=25),
    lambda r:r['hours'][0].update(air_changes_h=.5,flow_m3_h_unit=25),
    lambda r:r['hours'][0].update(equipment_w_m2=float('nan')),
    lambda r:r.update(id='Obyt1'),
])
def test_invalid_or_masquerading_profiles_rejected(mutate):
    raw=profile();mutate(raw)
    with pytest.raises(ValueError):Profile.model_validate(raw)


def test_identity_mismatch_and_missing_full_profile_rejected():
    with pytest.raises(ValueError):ZoneUse(profile_id='Obyt1',declared_profile=profile())
    with pytest.raises(ValueError):ZoneUse(profile_id='DECLARED:missing')
    assert resolve(ZoneUse(profile_id='Obyt1'))['source']['profile_sha256']


def individual_profile(basis=BASIS):
    raw=profile()
    raw.update(purpose='building_specific_use',label='Syntetická neobytná zóna',source_basis=basis,
        design_occupancy_m2_unit=20.,
        individual_use=dict(method='CZ264-annex-5-D2-individual-typical-use',
            operating_hours=[h['hour_ending'] in range(8,17) for h in raw['hours']],
            operating_schedule_basis=basis,occupancy_basis=basis,technical_systems_basis=basis,
            indoor_environment_basis=basis,ventilation_method='Hodinový průtok na přítomnou osobu podle návrhu.',
            technical_gains_method='detailed_technology_and_schedule',technical_gains_basis=basis,
            design_heating_temperature_c=20.))
    for hour,operating in zip(raw['hours'],raw['individual_use']['operating_hours']):
        hour.update(air_changes_h=0.,flow_m3_h_unit=30. if operating else 0.,
            occupancy_m2_person=40. if operating else None,people_sensible_w_m2=2. if operating else 0.,
            equipment_w_m2=3. if operating else 0.,equipment_electricity_w_m2=6. if operating else 0.,
            lighting_usage=1. if operating else 0.,illuminance_lx=300.,dhw_l_h_unit=0.,
            rh_min_percent=None,rh_max_percent=None,moisture_g_h_m2=0.)
    return raw


def register_profile_source(doc, tmp_path, monkeypatch):
    from backend import store
    payload=b'{"design":"synthetic occupancy, equipment, controls and indoor conditions"}'
    digest=sha256(payload).hexdigest()
    original=tmp_path/'evidence'/doc.id/'profile-input'/'design.json'
    original.parent.mkdir(parents=True)
    original.write_bytes(payload)
    doc.evidence.append(dict(id='profile-input',filename='design.json',kind='document',sha256=digest))
    monkeypatch.setattr(store,'DATA',tmp_path)
    return dict(BASIS,sha256=digest,locator='Synthetic design schedule and sizing'),original


@pytest.mark.parametrize(('mutate','error'),[
    (lambda raw:raw['hours'][0].pop('air_changes_h'), 'výslovné operandy'),
    (lambda raw:raw['hours'][0].update(equipment_electricity_w_m2=None), 'výslovné operandy'),
    (lambda raw:raw['hours'][0].update(occupancy_m2_person=20.), 'obsazená zóna'),
    (lambda raw:raw.update(design_occupancy_m2_unit=None), 'návrhovou hustotu'),
    (lambda raw:raw.update(purpose='controlled_validation'), 'kontrolní profil'),
])
def test_individual_profile_rejects_implicit_operands_and_control_profiles(mutate,error):
    raw=individual_profile()
    mutate(raw)
    with pytest.raises(ValueError,match=error):
        Profile.model_validate(raw)


def test_individual_profile_heating_and_source_guards(tmp_path,monkeypatch):
    from backend.penb_declared_profiles import resolve_project,verified_individual_use
    doc=Document(id='individual-profile-source',name='Synthetic')
    basis,original=register_profile_source(doc,tmp_path,monkeypatch)
    raw=individual_profile(basis)
    raw['hours'][0]['heating_c']=18.
    use=ZoneUse(profile_id=raw['id'],declared_profile=raw)
    for automatic in (False,True):
        with pytest.raises(ValueError,match='útlum vyžaduje'):
            resolve_project(doc,use,automatic_setback=automatic)
    use.declared_profile.individual_use.automatic_setback_basis=use.declared_profile.source_basis
    bound=resolve_project(doc,use,automatic_setback=True)
    assert verified_individual_use(use,bound['source']) and bound['hours'][0]['heating_c']==18.
    use.declared_profile.hours[7].heating_c=18.
    assert not verified_individual_use(use,bound['source'])
    with pytest.raises(ValueError,match='Hodina 8'):
        resolve_project(doc,use,automatic_setback=True)
    use.declared_profile.hours[7].heating_c=20.
    use.residential=True
    with pytest.raises(ValueError,match='jiné než obytné'):
        resolve_project(doc,use,automatic_setback=True)
    use.residential=False
    original.write_bytes(b'changed original')
    with pytest.raises(ValueError,match='aktuální původní podklady'):
        resolve_project(doc,use,automatic_setback=True)


def test_main_workflow_applies_individual_operands_and_preserves_reference_uses(tmp_path,monkeypatch):
    from backend import penb,penb_workflow,penb_reference_calculation,penb_document_contract,penb_lighting_acceptance
    from backend.penb_assessment_models import Assessment
    from backend.penb_project_adapter import compile_project
    from backend.penb_pv_accounting import _a_non_epb
    from backend.models import demo_document
    from test_penb_workflow import supplied

    doc=demo_document('individual-workflow');doc.rooms=doc.rooms[:1]
    doc=supplied(doc)
    basis,_=register_profile_source(doc,tmp_path,monkeypatch)
    raw=individual_profile(basis);zid=doc.rooms[0].id
    raw['hours'][7]['heating_c']=21.
    records=penb.input_map(doc)
    zones=records['zones']['value'];profiles=records['profiles']['value']
    zones['assignments'][0]['profile_id']=raw['id']
    lighting=dict(parameters=dict(source_basis=basis,specific_power_w_m2_lx=.03,
        light_source_factor=1.1,maintenance_factor=.8,constant_illuminance_factor=1.,
        occupancy_control_factor=1.,occupancy_dependency='forced_one',
        daylight_method='explicit_indoor_lux_shortfall',controls_standby_power_w=0.,emergency_charging_power_w=0.),
        daylight_basis=basis,unshaded_daylight_factor_percent=0.,shading_multiplier=1.,
        absence_method='constant',constant_absence_factor=0.)
    zones['calculation']['zones'][zid].update(profile_id=raw['id'],declared_profile=raw,lighting_hourly=lighting)
    records['purpose']['value']['calculation']['requirement_route']=dict(
        method='CZ264:2024-explicit-requirement-route',source_basis=basis,
        purpose='existing_sale_or_rent',exemptions_claimed=False)
    profiles['profile_ids']=[raw['id']]
    doc=penb.save_inputs(doc,penb.Configuration(revision=doc.revision,inputs=list(records.values())))
    review=penb_workflow.report(doc)
    assert review['calculation']['ready_for_working_preview'],review['building_inputs']['conflicts']
    cfg=Assessment.model_validate(review['calculation']['configuration'])
    compiled=compile_project(doc,cfg)
    reference=penb_reference_calculation.build_references(compiled,cfg,requirement_regime='nzeb_2022')
    zone=compiled['actual'].zones[0]
    service=compiled['services']['zones'][zid]
    af=zone.floor_area_m2
    assert zone.hours[744].heating_setpoint_c==20.
    assert zone.hours[751].heating_setpoint_c==21.
    assert service['outdoor_flow_m3_h'][7]==pytest.approx(af/40*30.)
    assert service['hourly_gain_sources_w']['equipment'][7]==pytest.approx(af*3.)
    other,_=_a_non_epb(cfg,compiled)
    assert other[7]==pytest.approx(af*6/1000)
    assert service['source']['normative_use_verified']
    assert compiled['quantities'][0]['profile_basis']['statutory_use']['typical_operating_hours']==9*365
    assert compiled['quantities'][0]['annual_technical_sensible_gain_kwh']==pytest.approx(af*3*9*365/1000)
    for ref in reference.values():
        if ref is not None:
            assert ref['case'].zones[0].hours[751].heating_setpoint_c==21.
    light_review=penb_lighting_acceptance.evaluate(cfg,compiled,dict(classification=reference['classification']))
    assert light_review['selected_lighting_component_verified'],(
        light_review['reasons'],light_review['normative_reasons'],[row['reasons'] for row in light_review['zones']])

    source=dict(zones=compiled['quantities'],envelope_elements=[],energy_reference_area_m2=90.,
        protocol=dict(geometry=dict(external_conditioned_volume_m3=300.,envelope_area_m2=0.,envelope_to_volume_m_inv=0.)))
    form,_=penb_document_contract.formal_data(source,cfg.model_dump(mode='json'),
        dict(metadata=dict(external_conditioned_volume_m3=300.,zone_reference_areas_m2={zid:90.})))
    row,=form['A']['zones']
    assert row['design_temperature_c']==20.
    assert row['profile_basis']['statutory_use']['ventilation_method']==raw['individual_use']['ventilation_method']


def test_fallback_to_named_csn_profile_requires_unoperated_existing_building(tmp_path,monkeypatch):
    from backend import penb_profiles,penb
    from backend.models import demo_document
    from backend.penb_declared_profiles import resolve_project
    from test_penb import complete
    doc=complete(demo_document('unoperated-profile-source'))
    basis,_=register_profile_source(doc,tmp_path,monkeypatch)
    use=ZoneUse(profile_id='Adm1',unoperated_existing_use=dict(
        method='CZ264-annex-5-D2-unoperated-existing-without-design',
        nonoperation_basis=basis,unavailable_design_basis=basis,use_assignment_basis=basis))
    selected=resolve_project(doc,use,automatic_setback=False)
    assert selected['hours']==penb_profiles.expand('Adm1')['hours']
    assert selected['source']['statutory_use']['unavailable_design_basis']==basis
    penb.input_map(doc)['purpose']['value']['assessed_state']='proposed'
    with pytest.raises(ValueError,match='doložený stávající stav'):
        resolve_project(doc,use,automatic_setback=False)


def test_zero_bridge_fixture_cannot_enter_ordinary_penb_configuration():
    from backend.penb_assessment_models import Assessment
    from penb_examples import candidate
    from backend.models import demo_document
    raw=candidate(demo_document('bridge-validation')).model_dump(mode='json')
    raw['thermal_bridge_delta_u']=0
    with pytest.raises(ValueError,match='kontrolní'):Assessment.model_validate(raw)
    raw['controlled_bridge_input_basis']=BASIS
    with pytest.raises(ValueError,match='kontrolní'):Assessment.model_validate(raw)
    p=profile()
    for use in raw['zones'].values():use.update(profile_id=p['id'],declared_profile=copy.deepcopy(p))
    assert Assessment.model_validate(raw).thermal_bridge_delta_u==0
    raw['zones']['living']['declared_profile']['purpose']='building_specific_use'
    with pytest.raises(ValueError,match='kontrolní'):Assessment.model_validate(raw)


def test_exposed_floor_choice_preserves_shared_interfaces_and_both_mesh_paths():
    room=Room(id='Z1',name='Synthetic box',polygon=[(0,0),(10,0),(10,8),(0,8)])
    doc=Document(id='explicit-floor',name='Control',rooms=[room])
    assert next(f for f in horizontal_faces(doc) if f['kind']=='Floor')['boundary']=='Ground'
    room.floor_boundary='outdoors'
    assert next(f for f in horizontal_faces(doc) if f['kind']=='Floor')['boundary']=='Outdoors'
    assert {f['boundary'] for f in partitioned_horizontal_faces(doc) if f['kind']=='Floor'}=={'Outdoors'}
    upper=room.model_copy(deep=True);upper.id='Z2';upper.elevation=room.height;upper.floor_boundary='ground'
    doc.rooms.append(upper)
    faces=horizontal_faces(doc)
    assert next(f for f in faces if f['room']=='Z2' and f['kind']=='Floor')['boundary']=='Surface'
