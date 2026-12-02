"""Transport guards and real legal OR; prescribed rows are not a solver PASS."""
from copy import deepcopy
import hashlib
import pytest
from backend import penb_pipeline_district as d,penb_pipeline_calculation,penb_recovery_binding,penb_assessment_calc
from backend import penb_workflow,penb_project_adapter,store
from backend.models import Document,Room
from backend.epb_building import Building,Zone
from backend.penb_hourly import MONTH_HOURS
from penb_examples import candidate
from test_penb_legal_scope import request,basis


def physical():
    clock=[(m,n%24+1) for m,count in enumerate(MONTH_HOURS,1) for n in range(count)]
    hours=[dict(month=m,hour_ending=h,temperature_c=0.,irradiation_w_m2={'HOR':0.},heating_setpoint_c=20.,
        cooling_setpoint_c=26.,airflow_m3_h=0.,internal_gains_w=0.) for m,h in clock[-744:]+clock]
    zone=Zone(id='z',name='Prescribed transport zone',method='EPB-Center-3.00-research',
        scope='single_zone_sensible_with_slab_and_internal_mass',source_basis=basis('physical'),
        solar_data_policy='nonnegative',floor_area_m2=100.,air_furniture_capacity_j_m2k=10000.,
        air_capacity_wh_m3k=.34,internal_convective_fraction=.4,solar_convective_fraction=.1,
        heating_convective_fraction=.4,cooling_convective_fraction=.4,heating_capacity_w=1000.,
        cooling_capacity_w=0.,thermal_bridges_w_k=0.,sky_temperature_difference_k=0.,initial_temperature_c=20.,
        warmup_hours=744,surfaces=[dict(id='wall',kind='opaque',boundary='outdoors',area_m2=100.,
            resistance_m2k_w=2.,capacity_j_m2k=10000.,mass_class='D',solar_absorptance=.6,
            window_solar_transmittance=0.,solar_plane='HOR',hci_w_m2k=2.5,hri_w_m2k=5.13,
            hce_w_m2k=20.,hre_w_m2k=4.14,sky_view=.5)],hours=hours)
    return Building(name='Transport-only prescribed physical input',method='EPB-Center-3.00-coupled-research',
        scope='coupled_zones_shared_partitions',source_basis=basis('building'),zones=[zone])


def case(p,delivered=100.,nren=100.):
    return dict(physical_input=p,thermal=dict(input_sha256=hashlib.sha256(p.model_dump_json().encode()).hexdigest(),
        hours_calculated=8760,warmup_hours=744,hourly=[{} for _ in range(8760)]),
        systems=dict(annual_delivered_kwh=delivered,annual_nonrenewable_primary_kwh=nren,
            carriers={'district_other':delivered},hourly=[dict(hour_of_year=i+1) for i in range(8760)]))


@pytest.fixture
def context(monkeypatch):
    after=Document(id='building1',name='After source',rooms=[Room(id='z',name='Room',polygon=[(0,0),(10,0),(10,10),(0,10)])])
    before=after.model_copy(deep=True,update=dict(id='before-project',name='A different address is irrelevant',revision=2))
    before.penb=dict(inputs=[dict(key='purpose',value=dict(assessed_state='existing'))])
    cfg=candidate(before);cfg.energy_reference_area_m2=100.
    cfg.heating.kind='district';cfg.heating.carrier='district_other';cfg.heating.performance=1.
    compiled=dict(actual=physical(),services={'zones':{'z':{}}},configuration_sha256=d.legal.digest(cfg.model_dump(mode='json')),
        source_document_identity=d.document_identity(before),energy_reference_area_m2=100.,energy_reference_area_verified=True)
    workflow=dict(calculation=dict(ready_for_working_preview=True,configuration=cfg.model_dump(mode='json')),engine=dict(unsupported_inputs=[]),building_inputs={})
    def get(pid):
        if pid!='before-project':raise KeyError(pid)
        return before.model_copy(deep=True)
    monkeypatch.setattr(store,'get',get)
    monkeypatch.setattr(penb_workflow,'report',lambda doc:deepcopy(workflow))
    monkeypatch.setattr(penb_workflow,'configuration',lambda doc:cfg.model_copy(deep=True))
    monkeypatch.setattr(penb_project_adapter,'compile_project',lambda doc,cfg:deepcopy(compiled))
    from backend import epb_building
    def forbidden(*args,**kwargs):pytest.fail('Transport tests must not run annual physics.')
    monkeypatch.setattr(epb_building,'calculate',forbidden)
    c=request('district_heating_change');c['variant_id']='after1'
    spec=dict(project_id=before.id,revision=2,variant_id='before1',building_id=after.id,source_basis=basis('cross-project-identity'))
    return dict(after=after,before=before,cfg=cfg,compiled=compiled,workflow=workflow,legal=c,spec=spec)


def inspect(c):return d.inspect(c['after'],c['legal'],c['spec'])


def test_inspect_separate_current_inputs_does_not_infer_address_or_accept_methods(context):
    row=inspect(context)
    assert row['before_document'].id=='before-project' and row['public_review']['ready_to_calculate']
    assert not row['public_review']['cross_project_identity_inferred_from_address']
    assert not row['public_review']['energy_methods_accepted'] and not row['public_review']['can_issue']
    assert row['compiled']['district_before_state']==context['spec']
    assert not {'annual_delivered_kwh','annual_nonrenewable_primary_kwh'} & set(d.BeforeState.model_fields)


@pytest.mark.parametrize('field,value,code',[('project_id','building1','district_separate_before_project'),
    ('project_id','missing','district_before_project_missing'),('revision',1,'district_before_revision'),
    ('variant_id','after1','district_distinct_variants'),('building_id','wrong','district_building_identity')])
def test_before_identity_revision_and_roles(context,field,value,code):
    context['spec'][field]=value
    with pytest.raises(d.InspectionError) as error:inspect(context)
    assert error.value.code==code and error.value.scope=='building_input'


@pytest.mark.parametrize('mutation,code',[('proposed','district_before_actual_state'),
    ('incomplete','district_before_intake'),('area','district_before_area'),
    ('source','district_before_heat_source'),('evp','district_before_area_source'),
    ('unsupported','district_before_unsupported_method')])
def test_missing_before_facts_differ_from_unsupported_method(context,mutation,code):
    if mutation=='proposed':context['before'].penb['inputs'][0]['value']['assessed_state']='proposed'
    elif mutation=='incomplete':context['workflow']['calculation']['ready_for_working_preview']=False
    elif mutation=='area':
        context['cfg'].energy_reference_area_m2=90.
        context['workflow']['calculation']['configuration']=context['cfg'].model_dump(mode='json')
    elif mutation=='source':
        context['cfg'].heating.kind='boiler';context['cfg'].heating.carrier='gas'
        context['workflow']['calculation']['configuration']=context['cfg'].model_dump(mode='json')
    elif mutation=='evp':context['compiled']['energy_reference_area_verified']=False
    else:context['workflow']['engine']['unsupported_inputs']=[dict(reason='Unsupported method, not an owner missing document')]
    with pytest.raises(d.InspectionError) as error:inspect(context)
    assert error.value.code==code
    assert error.value.scope==('engine' if mutation=='unsupported' else 'building_input')


def test_no_annual_scalar_or_missing_identity_source_is_accepted(context):
    context['spec']['annual_delivered_kwh']=100.
    with pytest.raises(ValueError):inspect(context)
    context['spec'].pop('annual_delivered_kwh');context['spec'].pop('source_basis')
    with pytest.raises(ValueError):inspect(context)


def calc_context(c,monkeypatch,a=100.,b=100.):
    row=inspect(c);p=row['compiled']['actual']
    before=dict(cases={'actual':case(p)},verification=[])
    after=dict(cases={'actual':case(p.model_copy(deep=True),a,b)},configuration_sha256='e'*64,services_input_sha256='f'*64)
    calls=[]
    def calculate(compiled,cfg,**kw):calls.append(kw);return deepcopy(before)
    monkeypatch.setattr(penb_pipeline_calculation,'calculate',calculate)
    # Explicit transport-only stubs; neither is source-method acceptance.
    monkeypatch.setattr(penb_recovery_binding,'evaluate',lambda *args:dict(verified=True,reasons=[],scope='TEST transport only'))
    monkeypatch.setattr(penb_assessment_calc,'verification_gaps',lambda *args,**kw:deepcopy(before['verification']))
    return row,before,after,calls


def calculate(row,c,after):
    return d.calculate_before(row['before_document'],row['configuration'],row['compiled'],c['legal'],after)


def test_fresh_before_and_real_legal_OR_allow_identical_thermal_inputs(context,monkeypatch):
    row,before,after,calls=calc_context(context,monkeypatch,95.,90.)
    r=calculate(row,context,after)
    assert len(calls)==1 and calls[0]['source_document'].id=='before-project' and 'measures_package' not in calls[0]
    assert r['comparison']['condition_satisfied'] and not r['blockers']
    a,b=r['comparison']['before'],r['comparison']['after']
    assert a['physical_input_sha256']==b['physical_input_sha256'] and a['services_configuration_sha256']!=b['services_configuration_sha256']
    assert not r['methods_reproved_by_this_comparison'] and not r['whole_PENB_accepted'] and not r['can_issue']
    fresh=d.review_results(row['before_document'],row['configuration'],row['compiled'],context['legal'],r['before_calculated'],after)
    assert fresh['comparison']==r['comparison'] and len(calls)==1


@pytest.mark.parametrize('a,b,passed',[(100.,100.,True),(101.,99.,True),(99.,101.,True),(101.,101.,False)])
def test_comparison_is_OR_not_sum_or_requirement_reference(context,monkeypatch,a,b,passed):
    row,_,after,_=calc_context(context,monkeypatch,a,b)
    r=calculate(row,context,after)
    assert r['comparison']['condition_satisfied'] is passed
    assert any(v['id']=='district_indicator_increase' for v in r['blockers']) is (not passed)


@pytest.mark.parametrize('mutation',['revision','configuration','source_document','area','physical','services'])
def test_before_snapshot_drift_does_not_start_calculation(context,monkeypatch,mutation):
    row,_,after,calls=calc_context(context,monkeypatch)
    if mutation=='revision':row['before_document'].revision+=1
    elif mutation=='configuration':row['configuration'].heating.performance=.9
    elif mutation=='source_document':row['before_document'].rooms[0].height=3.
    elif mutation=='area':row['compiled']['energy_reference_area_m2']=99.
    elif mutation=='physical':row['compiled']['actual'].zones[0].heating_capacity_w+=1.
    else:row['compiled']['services']['zones']['z']['dhw_l']=[1.]
    with pytest.raises(d.InspectionError):calculate(row,context,after)
    assert not calls


@pytest.mark.parametrize('mutation',['missing_hash','wrong_thermal_hash','missing_hour','duplicate_hour','bad_carrier','missing_thermal'])
def test_after_needs_current_inputs_and_complete_own_energy_clock(context,monkeypatch,mutation):
    row,_,after,_=calc_context(context,monkeypatch)
    if mutation=='missing_hash':after.pop('services_input_sha256')
    elif mutation=='wrong_thermal_hash':after['cases']['actual']['thermal']['input_sha256']='0'*64
    elif mutation=='missing_hour':after['cases']['actual']['systems']['hourly'].pop()
    elif mutation=='duplicate_hour':after['cases']['actual']['systems']['hourly'][1]['hour_of_year']=1
    elif mutation=='bad_carrier':after['cases']['actual']['systems']['carriers']['district_other']=-1.
    else:after['cases']['actual']['thermal']['hourly'].pop()
    with pytest.raises(ValueError):calculate(row,context,after)


def test_fresh_review_ignores_cached_pass_and_propagates_method_gap(context,monkeypatch):
    row,before,after,_=calc_context(context,monkeypatch)
    first=calculate(row,context,after)
    before['verification']=[dict(id='district_source',scope='engine',status='unverified',reason='Current source method has no acceptance')]
    monkeypatch.setattr(penb_recovery_binding,'evaluate',lambda *args:dict(verified=False,reasons=['Wrong source-room flow']))
    r=d.review_results(row['before_document'],row['configuration'],row['compiled'],context['legal'],first['before_calculated'],after)
    assert {v['id'] for v in r['blockers']}=={'before.district_source','before.recovery_binding'}
    assert not r['source_bound_before_after_comparison_verified']


def test_only_explicit_deferred_ENEX_is_excluded_from_before_blockers(context,monkeypatch):
    row,before,after,_=calc_context(context,monkeypatch)
    before['verification']=[dict(id='enex',scope='integration',status='deferred',development_blocking=False,reason='User-deferred export TODO')]
    assert not calculate(row,context,after)['blockers']
    before['verification'][0]['scope']='engine'
    assert calculate(row,context,after)['blockers']
