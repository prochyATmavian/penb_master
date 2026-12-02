"""Exact geometric/component checks, without an annual building simulation."""
from copy import deepcopy
import pytest
from backend.models import demo_document,Room,Opening
from backend import energy_surfaces as cells,geometry,penb_exchange,penb_surface_assignments
from backend.penb_project_adapter import compile_project
from backend.penb_assessment_models import Construction
from penb_examples import candidate


def document(lower=.8,height=2.5):
    d=demo_document('SYNTHETIC partial vertical contact')
    d.rooms=[Room(id='a',name='A',polygon=[(0,0),(4,0),(4,4),(0,4)],elevation=0,height=4,
        openings=[Opening(id='source-window',kind='window',wall=1,offset=1,width=1,height=2.7,sill=1),
            Opening(id='outside-window',kind='window',wall=0,offset=1,width=1,height=3,sill=.5)]),
        Room(id='b',name='B',polygon=[(4,0),(8,0),(8,4),(4,4)],elevation=lower,height=height)]
    return d


@pytest.mark.parametrize('lower,height,contact',[(0,2.5,10),(.8,2.5,10),(2,4,8),(-1,3,8)])
def test_each_true_contact_is_reciprocal_and_residual_wall_stays_external(lower,height,contact):
    doc=document(lower,height);before=doc.model_dump_json()
    assert cells.enabled(doc)
    result=cells.compile_surfaces(doc)
    faces={f['id']:f for f in result['walls']}
    paired=[f for f in faces.values() if f['adjacent']]
    assert sum((f['end']-f['start'])*f['height'] for f in paired)/2==pytest.approx(contact)
    for f in paired:
        peer=faces[f['adjacent']]
        assert peer['adjacent']==f['id'] and peer['room']!=f['room']
        assert peer['height']==f['height'] and peer['elevation']==f['elevation']
    assert cells.enclosure(doc,result)['closed']
    report=geometry.validate(doc);assert report['valid'],report['errors']
    assert doc.model_dump_json()==before


def test_clipped_original_window_assigns_all_its_fragments_once_in_real_compiler():
    doc=document();cfg=candidate(doc)
    cfg.constructions['special']=Construction(kind='window',u_w_m2k=.8,capacity_j_m2k=0,effective_solar_transmittance=.4)
    cfg.reference_un20['special']=1.5
    cfg.opening_constructions={'source-window':'special','outside-window':'special'}
    exchange=penb_exchange.geometry_exchange(doc)
    assert exchange['audit']['schema_valid'],exchange['audit']
    fragments=exchange['audit']['openings']
    source=[o for o in fragments if 'source-window' in o.get('original_opening_ids',[])]
    outside=[o for o in fragments if 'outside-window' in o.get('original_opening_ids',[])]
    assert len(source)>1 and len(outside)>1
    assert sum(o['area_m2'] for o in source)==pytest.approx(2.7)
    assert sum(o['area_m2'] for o in outside)==pytest.approx(3.)
    compiled=compile_project(doc,cfg)
    assignments=compiled['geometry_audit']['construction_assignments']['openings']
    assert all(assignments[o['source_opening']]=='special' for o in source+outside)
    assert sum(p.area_m2 for p in compiled['actual'].partitions)==pytest.approx(10.)
    assert compiled['geometry_audit']['enclosure']['closed']
    assert doc.rooms[0].openings[0].id=='source-window'


def test_conflicting_fragment_and_source_assignment_cannot_change_one_physical_pane():
    doc=document();audit=penb_exchange.geometry_exchange(doc)['audit'];cfg=candidate(doc)
    cfg.constructions['other']=Construction(kind='window',u_w_m2k=1.2,capacity_j_m2k=0,effective_solar_transmittance=.5)
    cfg.reference_un20['other']=1.5
    pane=next(o['source_opening'] for o in audit['openings'] if 'source-window' in o.get('original_opening_ids',[]))
    cfg.opening_constructions={'source-window':'window',pane:'other'}
    with pytest.raises(ValueError,match='Protější líce'):penb_surface_assignments.resolve(audit,cfg)


def test_uniform_existing_projects_keep_original_compiler_and_geometry_ids():
    doc=demo_document('SYNTHETIC unchanged uniform geometry')
    assert not cells.enabled(doc)
    out=penb_exchange.geometry_exchange(doc)
    assert 'living_wall_0_0' in {f['source_surface'] for f in out['audit']['surfaces']}
    assert not any('original_opening_ids' in o for o in out['audit']['openings'])


def test_noncontacting_rooms_do_not_change_the_legacy_compiler():
    doc=document();doc.rooms[1].polygon=[(14,0),(18,0),(18,4),(14,4)]
    assert not cells.enabled(doc)
