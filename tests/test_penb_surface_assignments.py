"""Different real elements keep their own material and optics in the solver."""
from copy import deepcopy
import pytest
from backend.models import demo_document
from backend.penb_assessment_models import Assessment, Construction
from backend.penb_project_adapter import compile_project
from backend import penb_exchange, penb_surface_assignments as bind
from backend.penb_assessment_calc import reference, retrofit
from penb_examples import candidate


def fixture():
    doc=demo_document('heterogeneous')
    cfg=candidate(doc)
    cfg.constructions.update(
        insulated=Construction(kind='wall',u_w_m2k=.2,capacity_j_m2k=130000),
        old=Construction(kind='wall',u_w_m2k=1.2,capacity_j_m2k=250000),
        triple=Construction(kind='window',u_w_m2k=.7,capacity_j_m2k=0,effective_solar_transmittance=.38),
        double=Construction(kind='window',u_w_m2k=1.4,capacity_j_m2k=0,effective_solar_transmittance=.55),
        partition=Construction(kind='internal',u_w_m2k=1,capacity_j_m2k=90000))
    cfg.reference_un20.update(insulated=.3,old=.3,triple=1.5,double=1.5,partition=1.3)
    cfg.surface_constructions={'living_wall_0_0':'insulated','bedroom_wall_0_0':'old','bedroom_wall_3_0':'partition'}
    cfg.opening_constructions={'w1':'triple','w3':'double'}
    return doc,Assessment.model_validate(cfg.model_dump(mode='json'))


def test_element_identity_areas_and_optics_survive_without_averaging():
    doc,cfg=fixture();original=penb_exchange.geometry_exchange(doc)['audit']
    compiled=compile_project(doc,cfg)
    selected=set(cfg.surface_constructions.values())|set(cfg.opening_constructions.values())
    rows={e['construction']:e for e in compiled['envelope'] if e['construction'] in selected}
    # Two south-facing windows retain two different g and U values.
    assert rows['triple']['azimuth_deg']==rows['double']['azimuth_deg']
    assert rows['triple']['u_w_m2k']==.7 and rows['double']['u_w_m2k']==1.4
    surfaces={s.id:s for z in compiled['actual'].zones for s in z.surfaces}
    assert surfaces[rows['triple']['id']].window_solar_transmittance==pytest.approx(.38*cfg.fixed_shading_factor)
    assert surfaces[rows['double']['id']].window_solar_transmittance==pytest.approx(.55*cfg.fixed_shading_factor)
    assert rows['insulated']['source_ids']==['living_wall_0_0']
    assert rows['old']['source_ids']==['bedroom_wall_0_0']
    assert rows['insulated']['area_m2']==pytest.approx(12.6)
    assert rows['old']['area_m2']==pytest.approx(8.1)
    assert sum(e['area_m2'] for e in compiled['envelope'])==pytest.approx(sum(f['gross_area_m2'] for f in original['surfaces'] if len(f['space_ids'])==1))
    assignment=compiled['geometry_audit']['construction_assignments']
    assert assignment['surfaces']['living_wall_1_0']=='partition'
    partition=next(p for p in compiled['actual'].partitions if compiled['partition_constructions'][p.id]=='partition')
    assert partition.area_m2==pytest.approx(10.8)
    assert partition.resistance_m2k_w==pytest.approx(1-2/7.63)
    # Resolving is pure and does not alter geometry or the building document.
    assert penb_exchange.geometry_exchange(doc)['audit']==original


def test_reference_and_retrofit_use_physical_kind_and_actual_partition_material():
    doc,cfg=fixture();compiled=compile_project(doc,cfg)
    ref,limits=reference(compiled,cfg);improved=retrofit(compiled,cfg)
    actual={s.id:s for z in compiled['actual'].zones for s in z.surfaces}
    proposed={s.id:s for z in improved.zones for s in z.surfaces}
    for e in compiled['envelope']:
        delta=cfg.retrofit_wall_insulation_mm/1000/cfg.retrofit_lambda_w_mk if e['construction_kind']=='wall' and e['boundary']=='Outdoors' else 0
        assert proposed[e['id']].resistance_m2k_w==pytest.approx(actual[e['id']].resistance_m2k_w+delta)
        assert limits[e['id']]==pytest.approx(.7*cfg.reference_un20[e['construction']])
    part=next(p for p in ref.partitions if compiled['partition_constructions'][p.id]=='partition')
    assert part.resistance_m2k_w==pytest.approx(1/1.3-2/7.63)


def test_opening_nodes_and_standard_film_resistances_do_not_make_doors_transparent():
    from backend.penb_assessment_calc import envelope_indicator
    doc,cfg=fixture();doc.rooms[0].openings[0].kind='door'
    doc.rooms[0].openings[0].sill=0
    cfg.opening_constructions.pop('w1')
    compiled=compile_project(doc,cfg)
    ref,_=reference(compiled,cfg)
    actual={s.id:s for z in compiled['actual'].zones for s in z.surfaces}
    reference_surfaces={s.id:s for z in ref.zones for s in z.surfaces}
    doors=[e for e in compiled['envelope'] if e['construction_kind']=='door']
    assert doors
    for e in compiled['envelope']:
        if e['construction_kind'] not in ['door','window']:continue
        s=actual[e['id']]
        assert s.kind=='window' and s.capacity_j_m2k==0
        assert s.resistance_m2k_w==pytest.approx(1/e['u_w_m2k']-.17)
        if e['construction_kind']=='door':
            assert s.window_solar_transmittance==0
            assert reference_surfaces[e['id']].window_solar_transmittance==0
    indicator=envelope_indicator(compiled,compiled['actual'])
    for e in indicator['elements']:
        assert e['u_assessed_w_m2k']==pytest.approx(e['u_w_m2k'])


@pytest.mark.parametrize('field,values,match',[
    ('surface_constructions',{'foreign':'wall'},'neexistující plochu'),
    ('opening_constructions',{'deleted-window':'window'},'neexistující výplň'),
    ('surface_constructions',{'living_wall_0_0':'absent'},'neexistující konstrukci'),
    ('surface_constructions',{'living_wall_0_0':'triple'},'neodpovídá'),
    ('opening_constructions',{'w1':'old'},'zaměňuje'),
    ('surface_constructions',{'living_wall_1_0':'internal','bedroom_wall_3_0':'partition'},'Protější líce'),
])
def test_foreign_ids_conflicting_faces_and_wrong_material_rejected(field,values,match):
    doc,cfg=fixture();setattr(cfg,field,values)
    with pytest.raises(ValueError,match=match):compile_project(doc,cfg)


def test_alias_of_other_side_resolves_once_and_cannot_cover_air_or_zero_area():
    doc,cfg=fixture();audit=penb_exchange.geometry_exchange(doc)['audit']
    same=deepcopy(cfg.surface_constructions);same['living_wall_1_0']='partition';cfg.surface_constructions=same
    result=bind.resolve(audit,cfg)
    assert sum(f.get('assigned_construction')=='partition' for f in result['surfaces'])==1
    zero=deepcopy(audit);zero['surfaces'][6]['opaque_area_m2']=0
    with pytest.raises(ValueError,match='žádnou skutečnou plochu'):bind.resolve(zero,cfg)
    opened=deepcopy(audit);opened['surfaces'][7]['construction']='open-passage'
    with pytest.raises(ValueError,match='Otevřený průchod'):bind.resolve(opened,cfg)


def test_custom_window_requires_explicit_whole_window_optics():
    doc,cfg=fixture();raw=cfg.model_dump(mode='json')
    raw['constructions']['triple']['effective_solar_transmittance']=None
    with pytest.raises(ValueError,match='transmitance|propustnost|transmittance'):Assessment.model_validate(raw)


def test_reference_incidence_is_declared_once_and_independent_of_actual_glass():
    from backend.penb_assessment_models import GlazingOptics
    doc,cfg=fixture()
    basis=dict(title='Synthetic explicit reference optics',edition='test',sha256='0'*64,locator='Normal g_R and declared Fw, not a full reference acceptance')
    for key,c in cfg.constructions.items():
        if c.kind=='window' or key=='window':
            raw=c.model_dump(mode='json');raw['effective_solar_transmittance']=None
            raw['glazing_optics']=dict(source_basis=basis,glass_solar_transmittance=.6,glazing_fraction=.7,
                glass_g_basis='normal_incidence',incidence_correction_factor=.82,incidence_correction_basis=basis)
            cfg.constructions[key]=Construction.model_validate(raw)
    raw=cfg.model_dump(mode='json')
    raw['reference_glazing_optics']=dict(source_basis=basis,solar_factor_basis='normal_incidence',incidence_correction_factor=.9)
    cfg=Assessment.model_validate(raw);compiled=compile_project(doc,cfg);ref,_=reference(compiled,cfg)
    actual={s.id:s for z in compiled['actual'].zones for s in z.surfaces};reference_surfaces={s.id:s for z in ref.zones for s in z.surfaces}
    for row in compiled['reference_glazing_optics_audit']:
        assert actual[row['surface_id']].window_solar_transmittance==pytest.approx(.6*.82*.7*cfg.fixed_shading_factor)
        assert reference_surfaces[row['surface_id']].window_solar_transmittance==pytest.approx(.5*.9*.7*cfg.fixed_shading_factor)
        assert row['source_basis']==basis and not row['actual_glass_incidence_rule_inherited']
        assert not row['complete_reference_optics_accepted']
    assert compiled['reference_glazing_optics_audit']
    raw['reference_glazing_optics']['solar_factor_basis']='already_angle_corrected'
    with pytest.raises(ValueError,match='další korekci'):Assessment.model_validate(raw)


def test_explicit_reference_optics_rejects_missing_actual_glazing_fraction():
    from backend.penb_assessment_models import ReferenceGlazingOptics
    doc,cfg=fixture()
    cfg.reference_glazing_optics=ReferenceGlazingOptics(source_basis=dict(title='Explicit source test',edition='test',sha256='0'*64,locator='Missing actual frame area'),
        solar_factor_basis='normal_incidence',incidence_correction_factor=.9)
    with pytest.raises(ValueError,match='podíl prosklení'):reference(compile_project(doc,cfg),cfg)


def test_declared_sky_exposure_survives_actual_reference_and_retrofit():
    doc,cfg=fixture()
    basis=dict(title='Synthetic declared facade exposure',edition='test',sha256='0'*64,locator='Different exposed elements; zero is a value')
    for material,factor in [('insulated',0),('triple',0),('double',.25)]:
        cfg.constructions[material]=Construction.model_validate({
            **cfg.constructions[material].model_dump(mode='json'),
            'sky_view_input':dict(factor=factor,source_basis=basis)})
    compiled=compile_project(doc,cfg)
    ref,_=reference(compiled,cfg)
    improved=retrofit(compiled,cfg)
    expected={'insulated':0,'triple':0,'double':.25}
    for building in [compiled['actual'],ref,improved]:
        surfaces={s.id:s for z in building.zones for s in z.surfaces}
        for e in compiled['envelope']:
            if e['construction'] in expected and e['boundary']=='Outdoors':
                assert surfaces[e['id']].sky_view==expected[e['construction']]
                assert e['sky_view_source']=='declared'
                assert e['sky_view_basis']==basis
    # No override leaves the unobstructed geometric default in place.
    old=next(e for e in compiled['envelope'] if e['construction']=='old')
    assert old['sky_view']==pytest.approx(.5)
    assert old['sky_view_source']=='unobstructed_geometry_default'
    assert old['sky_view_basis'] is None


@pytest.mark.parametrize('sky',[{'factor':0},{'factor':-.01,'source_basis':{'title':'test'}},{'factor':1.01,'source_basis':{'title':'test'}}])
def test_sky_override_requires_a_basis_and_physical_range(sky):
    with pytest.raises(ValueError):
        Construction(kind='wall',u_w_m2k=.3,capacity_j_m2k=110000,sky_view_input=sky)


def test_evidence_workflow_accepts_real_custom_types_and_detects_assignment_conflict():
    from test_penb_workflow import supplied,replace
    from backend import penb,penb_workflow
    doc=supplied(demo_document('mixed-evidence'))
    custom=Construction(kind='window',u_w_m2k=.7,capacity_j_m2k=0,effective_solar_transmittance=.4).model_dump(mode='json')
    def customize(row):
        data=row['value'];old=data['types'][0];old['opening_ids'].remove('w1')
        data['types'].append(dict(id='triple',kind='window',u_w_m2k=.7,g_value=.55,method='SYNTHETIC product evidence',opening_ids=['w1']))
        data['calculation']['constructions']['triple']=custom
        data['calculation']['reference_un20']['triple']=1.5
        data['calculation']['opening_constructions']={'w1':'triple'}
    doc=replace(doc,'openings',customize)
    report=penb_workflow.report(doc)
    assert report['calculation']['ready_for_working_preview'],report['building_inputs']
    assert compile_project(doc,penb_workflow.configuration(doc))['geometry_audit']['construction_assignments']['openings']['w1']=='triple'
    # Keeping evidence but changing the numerical binding is an input conflict.
    doc=replace(doc,'openings',lambda row:row['value']['calculation']['opening_constructions'].update(w1='window'))
    report=penb_workflow.report(doc)
    assert not report['calculation']['ready_for_working_preview']
    assert 'opening_constructions.triple' in {x['path'] for x in report['building_inputs']['conflicts']}
