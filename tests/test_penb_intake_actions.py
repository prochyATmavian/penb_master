"""Grouping changes the user's work list, never evidence or numerical readiness."""
import copy
from collections import Counter
from backend import penb_input_coverage as coverage
from backend.penb_intake_actions import build

def rows():
    return [{**r,'status':'missing','parts':['Synthetic location '+r['id']],'next_action':r['action']} for r in coverage.CATALOG]

def test_every_requirement_has_one_task_and_user_is_not_asked_for_u_or_efficiency():
    r=rows();before=copy.deepcopy(r);plan=build(r)
    assert Counter(id for a in plan['actions'] for id in a['requirement_ids'])==Counter(coverage.INDEX.keys())
    assert plan['counts']==dict(user=8,model=1,specialist=4)
    owner={id for a in plan['actions'] if a['actor']=='user' for id in a['requirement_ids']}
    assert not owner.intersection({'opaque.walls','openings.windows','openings.doors','heating.performance','climate.dataset'})
    assert r==before

def test_dimensions_are_one_task_with_distinct_places_and_resolved_values_are_not_asked_again():
    r=[x for x in rows() if x['id'] in {'geometry.plans','geometry.levels','geometry.openings','boundaries.ground'}]
    r[1]['status']='documented'
    plan=build(r);assert len(plan['actions'])==1
    action=plan['actions'][0]
    assert action['id']=='dimensions' and len(action['requirement_ids'])==4 and len(action['steps'])==3
    assert not any(s['requirement_id']==r[1]['id'] for s in action['steps'])
    assert all(s['parts']==next(x['parts'] for x in r if x['id']==s['requirement_id']) for s in action['steps'])
    assert not action['complete']
    for x in r:x['status']='documented'
    assert build(r)['counts']['user']==0

def test_future_requirements_remain_visible_and_conditional_items_remain_pending():
    r=[dict(id='future',stage='building',label='New source datum',status='conditional',parts=['New wing'],next_action='Doložit nový podklad.')]
    plan=build(r);assert plan['counts']['user']==1
    action=plan['actions'][0];assert action['id']=='other-user' and action['steps'][0]['conditional']
    assert action['steps'][0]['instruction']=='Doložit nový podklad.'

def test_project_specific_instructions_replace_generic_request_and_keep_one_requirement():
    r=[x for x in rows() if x['id']=='geometry.levels']
    r[0]['followup_steps']=[dict(title='Světlá výška',part='Škola 2. NP',instruction='Změřit od hotové podlahy ke stropu.'),dict(title='Suterén',part='Škola 1. PP',instruction='Doplnit úroveň podlahy suterénu.')]
    a=build(r)['actions'][0]
    assert a['requirement_ids']==['geometry.levels'] and len(a['steps'])==2
    assert [s['parts'] for s in a['steps']]==[['Škola 2. NP'],['Škola 1. PP']]
    assert len({s['key'] for s in a['steps']})==2 and a['steps'][0]['instruction']==r[0]['followup_steps'][0]['instruction']

def test_confirmed_scope_is_not_requested_again_when_only_purpose_is_missing():
    r=[x for x in rows() if x['id'] in {'identity.address','identity.scope','purpose.assessment'}]
    for x in r:
        if x['id']!='purpose.assessment':x['status']='documented'
    a=build(r)['actions'][0]
    assert a['title']=='Upřesněte účel PENB'
    assert [s['requirement_id'] for s in a['steps']]==['purpose.assessment']
    assert 'objekty' not in a['output'] and 'celý areál' not in a['example']
