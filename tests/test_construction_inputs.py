import copy
import pytest
from backend import construction_inputs as ci,source_data as sd,document_building as db,building_completion as bc
from backend.models import Document,Variant
from test_document_building import fixture

@pytest.fixture
def model(monkeypatch):
 d,r=fixture();d=db.save(d,r);d.building=bc.build(d)
 monkeypatch.setattr(sd,'inventory',lambda d:[dict(asset_id='plan',page=1,sha256='abc',visual_required=True,read_error=None,filename='plan.txt')])
 return d

def request(d):
 ref=dict(asset_id='plan',page=1,locator='Verified table on source page',method='visual')
 def t(name,kind,u):return dict(name=name,kind=kind,u_w_m2k=u,layers=[dict(name='Concrete',thickness_m=.15,lambda_w_mk=1.58,c_j_kgk=1020,rho_kg_m3=2400,mu=29)],source_refs=[ref],note='Verified distinct source construction, not a building-wide default.')
 return ci.Request(revision=d.revision,types={'roof':t('Roof','roof',.195),'wall':t('Wall','wall',.822),'unused':t('Other roof','roof',.67)},assignments={'ground-roof':dict(construction_id='roof',basis='documented',note='Roof belongs to this source block.'),'ground-wall-0':dict(construction_id='wall',basis='inferred',note='Spatial assignment inferred from the documented facade.')})

def applied(d):
 q=request(d);p=ci.preview(d,q);return ci.apply(d,ci.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))

def test_normative_geometry_preserves_catalogue_identity_separately_from_role(model,monkeypatch):
 from backend import thermal_zoning,penb_exchange,penb_surface_assignments
 from penb_examples import candidate
 from backend.penb_assessment_models import Construction
 monkeypatch.setattr(sd,'require_ready',lambda d:None)
 d=Document.model_validate(thermal_zoning.preview(model,infer_doorways=False)['preview_document'])
 d=applied(d)
 exported=penb_exchange.geometry_exchange(d)
 assert exported['xml'] is not None
 typed=[f for f in exported['audit']['surfaces'] if 'source_construction_id' in f]
 assert typed and {f['source_construction_id'] for f in typed}=={'roof','wall'}
 assert all(f['construction']==d.construction_inputs['types'][f['source_construction_id']]['kind'] for f in typed)
 cfg=candidate(d)
 for key in ['roof','wall']:
  c=d.construction_inputs['types'][key]
  cfg.constructions[key]=Construction(kind=c['kind'],u_w_m2k=c['u_w_m2k'],capacity_j_m2k=ci.equivalent(c)['capacity_j_m2k'])
 assigned=penb_surface_assignments.resolve(exported['audit'],cfg)
 assert all(f['assigned_construction']==f['source_construction_id'] for f in assigned['surfaces'] if 'source_construction_id' in f)

def test_seasonal_ground_checks_the_final_heterogeneous_catalog(model,monkeypatch):
 from backend import energy,ground,thermal_zoning
 monkeypatch.setattr(sd,'require_ready',lambda d:None)
 d=Document.model_validate(thermal_zoning.preview(model,infer_doorways=False)['preview_document'])
 d=applied(d);native,weather=energy.epjson(d,apply_ground=False)
 d.settings.ground_mode='seasonal-foundation'
 d.ground_model=dict(method=ground.SLAB_METHOD,soil=ground.soil(d),weather=dict(sha256=ground.file_hash(weather['path'])),profiles=dict(baseline=dict(converged=True,input_model_sha256=ground.model_hash(native),floor_monthly_c=[15]*12)))
 emitted,_=energy.epjson(d)
 assert emitted['Material']['source-wall']==native['Material']['source-wall']
 assert any(s['outside_boundary_condition']=='OtherSideCoefficients' for s in emitted['BuildingSurface:Detailed'].values())
 d.construction_inputs['types']['wall']['u_w_m2k']=.9
 with pytest.raises(ValueError,match='zastaralá'):energy.epjson(d)

def test_real_faces_heterogeneous_u_capacity_and_unchanged_geometry(model):
 before=ci.geometry_signature(model);d=applied(model);r=ci.assess(d)
 assert set(r['consumption']['used_types'])=={'roof','wall'}
 assert r['equivalents']['roof']['capacity_j_m2k']==pytest.approx(.15*2400*1020)
 p={k:{} for k in ['Material','Construction','WindowMaterial:SimpleGlazingSystem']};p.update({'BuildingSurface:Detailed':{id:{} for id in r['consumption']['surfaces']},'FenestrationSurface:Detailed':{}})
 ci.apply_operational_model(d,p)
 assert p['Material']['source-roof']['conductivity']==pytest.approx(.15/(1/.195-.14))
 assert p['Material']['source-wall']['conductivity']==pytest.approx(.15/(1/.822-.17))
 assert ci.geometry_signature(d)==before and d.settings.roof_u==model.settings.roof_u
 assert all(v['construction_name'].startswith('source-') for v in p['BuildingSurface:Detailed'].values())
 ci.apply_operational_model(d,p,Variant(id='v',name='Measure',roof_insulation_mm=100,wall_insulation_mm=0))
 assert p['Construction']['source-roof']==dict(outside_layer='source-roof-measure',layer_2='source-roof')

def test_unconsumed_catalog_is_not_reported_as_used(model):
 d=applied(model)
 f=dict(id='other-roof',subject='Unused distinct roof',property='u_w_m2k',status='documented',value=.67,unit='W/m2K',source_refs=[dict(asset_id='plan',page=1,locator='Other roof table',method='visual')],targets=['/construction_inputs/types/unused/u_w_m2k'],note='Known source roof has not yet been spatially assigned.')
 # Test field reconciliation independently of source PDF inventory/metadata.
 d.evidence[0]['sha256']='abc';d=sd.record(d,sd.Record(revision=d.revision,facts=[f]))
 assert sd.assess(d)['facts'][0]['transfer_status']=='documented_unapplied'

def test_state_kind_hash_thickness_and_source_guards(model):
 q=request(model)
 with pytest.raises(ValueError,match='Náhled'):ci.apply(model,ci.Apply(**q.model_dump(),preview_sha256='invalid'))
 for case in ['proposed','kind','visual']:
  q=request(model)
  if case=='proposed':q.types['roof'].state='proposed'
  if case=='kind':q.types['roof'].kind='wall'
  if case=='visual':q.types['roof'].source_refs[0].method='text'
  with pytest.raises(ValueError):ci.preview(model,q)
 d=applied(model);d.construction_inputs['types']['roof']['nominal_thickness_m']=.42
 assert any(i['code']=='construction_thickness_conflict' for i in ci.assess(d)['issues'])
 d=applied(model);d.evidence[0]['sha256']='changed'
 assert any(i['code']=='construction_source_stale' for i in ci.assess(d)['issues'])
 d=applied(model);d.rooms[0].height+=.1
 assert any(i['code']=='construction_assignment_stale' for i in ci.assess(d)['issues'])
 d=applied(model);d.settings.roof_insulation_mm=100
 assert any(i['code']=='construction_double_insulation' for i in ci.assess(d)['issues'])

def test_unrepresentable_known_u_retained_and_blocks(model):
 d=applied(model);d.construction_inputs['types']['wall']['u_w_m2k']=6.5
 assert d.construction_inputs['types']['wall']['u_w_m2k']==6.5
 assert any(i['code']=='construction_operational_equivalent_unsupported' for i in ci.assess(d)['issues'])
 with pytest.raises(ValueError,match='Neuzavřené'):ci.apply_operational_model(d,{})

def test_explicit_nominal_label_resolution_preserves_discrepancy_layers_u_and_geometry(model):
 q=request(model);c=q.types['wall'];c.nominal_thickness_m=.12
 c.thickness_resolution=ci.ThicknessResolution(method='retain-source-difference-use-layer-sum',note='Retain both differing source values; operational equivalent uses full layer total and separate documented U, without changing physical geometry.')
 p=ci.preview(model,q);assert not p['report']['issues']
 d=ci.apply(model,ci.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))
 assert d.construction_inputs['types']['wall']['nominal_thickness_m']==.12
 assert ci.assess(d)['equivalents']['wall']['thickness_m']==.15
 assert ci.assess(d)['retained_thickness_discrepancies'][0]['nominal_thickness_conflict']
 assert ci.geometry_signature(d)==ci.geometry_signature(model)
 bad=c.model_dump();bad['layers']=None
 with pytest.raises(ValueError):ci.Construction.model_validate(bad)

def test_exact_analytical_face_override_and_rejection(model):
 q=request(model);roof=next(f for f in ci.available_surfaces(model) if f['kind']=='roof' and f['boundary']=='Outdoors')
 q.surface_assignments={roof['id']:ci.Assignment(construction_id='unused',basis='inferred',note='Different documented roof on this actual analytical surface.')}
 p=ci.preview(model,q);d=ci.apply(model,ci.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))
 assert ci.consumption(d)['surfaces'][roof['id']]=='unused'
 assert 'roof' not in ci.consumption(d)['used_types']
 q.surface_assignments={'invented-surface':q.surface_assignments[roof['id']]}
 with pytest.raises(ValueError,match='Neexistující'):ci.preview(model,q)

def test_disappeared_analytical_assignment_cannot_be_reported_as_consumed(model):
 d=applied(model);d.construction_inputs['surface_assignments']={'vanished-parent':dict(construction_id='roof',basis='inferred',note='Previous compiler parent must be reconciled explicitly.')}
 assert any(i['code']=='construction_surface_assignment_missing' for i in ci.assess(d)['issues'])
 with pytest.raises(ValueError,match='Neuzavřené'):ci.apply_operational_model(d,{})

def test_clipped_composite_opening_keeps_original_physical_assignment(model):
 d=model.model_copy(deep=True);d.thermal_zones=[r.model_copy(deep=True) for r in d.rooms]
 d.zoning=dict(base_zones=[r.model_dump(mode='json') for r in d.thermal_zones],opening_assignments=[dict(opening_id='w1',source_opening_id='w1')])
 q=request(d);q.types['glass']=ci.Construction(name='Known existing window',kind='window',u_w_m2k=1.2,source_refs=q.types['roof'].source_refs,note='Known U of this specific source opening.')
 q.assignments['w1']=ci.Assignment(construction_id='glass',basis='documented',note='Exact original physical opening assignment.')
 p=ci.preview(d,q);changed=ci.apply(d,ci.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))
 used=ci.consumption(changed)
 assert 'glass' in used['used_types'] and used['openings']
 assert all(k.startswith('opening_') for k in used['openings'])
 assert set(used['openings'].values())=={'glass'}

def test_catalog_fact_units_and_note_cannot_impersonate_physics(model):
 d=applied(model)
 f=sd.Fact(id='u',subject='Source roof',property='u_w_m2k',status='documented',value=.195,unit='mm',source_refs=[dict(asset_id='plan',page=1,locator='Roof source table',method='visual')],note='Known U must use the declared SI unit.')
 with pytest.raises(ValueError,match='Jednotka'):sd.check_target(f,'/construction_inputs/types/roof/u_w_m2k')
 f.unit='structured'
 with pytest.raises(ValueError,match='poznámka'):sd.check_target(f,'/construction_inputs/types/roof/note')


def test_explicit_proposed_model_requires_matching_catalog_for_parts_and_faces(model):
    q=request(model)
    model.source_data={'model_context':{'state':'proposed'}}
    for c in q.types.values():c.state='proposed'
    actual=next(f for f in ci.available_surfaces(model) if f['kind']=='roof' and f['boundary']=='Outdoors')
    q.surface_assignments={actual['id']:ci.Assignment(construction_id='unused',basis='inferred',note='Explicit proposed roof on a proposed building model.')}
    p=ci.preview(model,q);d=ci.apply(model,ci.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))
    assert not ci.assess(d)['issues'] and ci.consumption(d)['used_types']
    d.source_data=None
    assert any(i['code']=='construction_model_state_mismatch' for i in ci.assess(d)['issues'])
    q.types['wall'].state='existing'
    with pytest.raises(ValueError,match='stav'):ci.preview(model,q)
    q.types['wall'].state='proposed';q.types['unused'].state='existing'
    with pytest.raises(ValueError,match='stavu'):ci.preview(model,q)


def test_retained_u_conflict_requires_consumed_matching_estimated_scenario(model):
    model.evidence[0]['sha256']='abc';q=request(model);q.types['roof'].u_w_m2k=.866;q.types['roof'].u_basis='estimated'
    p=ci.preview(model,q);d=ci.apply(model,ci.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))
    f=dict(id='roof-u-conflict',subject='Conflicting whole rooflight U',property='U',status='conflict',value={'table':.9,'detail':.866},unit='W/m2K',source_refs=[dict(asset_id='plan',page=1,locator='Two conflicting source values',method='visual')],note='Both original whole-element values retained; explicit operational selection of the detailed value only.',operational_resolution=dict(method='explicit-construction-u-scenario',construction_id='roof',selected_u_w_m2k=.866))
    d=sd.record(d,sd.Record(revision=d.revision,facts=[f]))
    assert sd.assess(d)['facts'][0]['transfer_status']=='conflict_operationally_resolved'
    d.construction_inputs['types']['roof']['u_basis']='documented'
    assert sd.assess(d)['facts'][0]['transfer_status']=='conflict'
    d.construction_inputs['types']['roof']['u_basis']='estimated';d.construction_inputs['types']['roof']['u_w_m2k']=.88
    assert sd.assess(d)['facts'][0]['transfer_status']=='conflict'

def test_known_layer_thickness_survives_unknown_heat_capacity(model):
    q=request(model);q.types['roof'].layers[0].rho_kg_m3=None
    p=ci.preview(model,q);d=ci.apply(model,ci.Apply(**q.model_dump(),preview_sha256=p['preview_sha256']))
    c=d.construction_inputs['types']['roof'];group,m=ci.opaque_material(c,d.settings)
    assert m['thickness']==.15 and m['density']==d.settings.wall_density
    assert ci.equivalent(c)['capacity_j_m2k'] is None
