"""P9 controlled facts stay explicit and cannot imply method acceptance."""
import copy
import hashlib
import pytest
from backend.models import Document
from backend import penb_measures
from scripts import run_penb_parity_document as doc
from scripts import run_penb_parity_systems as sysrun


def report_fixture():
    return {'schema':'helper-unit-test-synthetic-not-run','rows':{'baseline':{'annual_primary_kwh':100.},'combined':{'annual_primary_kwh':40.}},'savings':{'combined':{'annual_cost_czk':1000.}}}


def test_insulation_adds_declared_resistance_and_preserves_capacity():
    c,_=sysrun.build_configuration('S02');facts=doc.authored_facts();new=doc.insulation_config(c,facts)
    old=c.constructions['wall'];wall=new.constructions['wall']
    assert 1/wall.u_w_m2k==pytest.approx(1/old.u_w_m2k+.16/.039)
    assert wall.capacity_j_m2k==old.capacity_j_m2k and wall.mass_class==old.mass_class
    assert new.constructions['roof']==c.constructions['roof']
    assert new.hot_water==c.hot_water and new.heating==c.heating


def test_explicit_requirement_route_does_not_claim_that_building_passes():
    facts=doc.authored_facts();c=doc.authored_configuration(report_fixture(),facts)
    assert c.requirement_route.purpose=='new_building_from_2022'
    assert c.requirement_route.exemptions_claimed is False
    assert c.requirement_reference_regime=='nzeb_2022'
    assert c.include_gain_attribution and not c.include_sensitivity
    assert all('hypothetical' in x.technical_basis.locator or 'synthetic' in x.technical_basis.locator for x in c.alternative_assessments)


def test_alternative_energy_is_bound_to_supplied_comparison_not_fitted():
    r=report_fixture();c=doc.authored_configuration(r,doc.authored_facts())
    selected=next(x for x in c.alternative_assessments if x.system=='heat_pump')
    assert selected.before_nonrenewable_primary_kwh==100. and selected.after_nonrenewable_primary_kwh==40.
    assert selected.energy_calculation_basis.sha256==hashlib.sha256(doc.canonical(r)).hexdigest()
    values=[penb_measures.calculate(x) for x in c.alternative_assessments]
    assert {x['system'] for x in values}=={'renewables','cogeneration','district_heat','heat_pump'}
    assert all(x['status']!='incomplete' and not x['can_issue'] and not x['full_czech_penb_validated'] for x in values)


def test_nonpositive_computed_saving_is_rejected_without_fitting_prices():
    r=report_fixture();r['savings']['combined']['annual_cost_czk']=-1
    with pytest.raises(ValueError,match='nonpositive'):doc.authored_configuration(r,doc.authored_facts())


def test_intake_uses_real_declared_profile_and_explicit_dhw_instead_of_old_absence():
    facts=doc.authored_facts();r=report_fixture();c=doc.authored_configuration(r,facts)
    d=Document.model_validate_json(sysrun.PROJECT.read_text())
    records={x['key']:x for x in doc.records_for(d,c,facts,r)}
    assert records['profiles']['status']=='normative' and records['profiles']['basis']=='norm'
    assert records['profiles']['value']['profile_ids']==['Adm1']
    assert c.zones['Z1'].declared_profile is None
    assert records['profiles']['value']['profile_ids']==[c.zones['Z1'].profile_id]
    assert records['dhw']['value']['installed'] is True
    assert records['ventilation']['value']['mode']=='natural'
    assert records['purpose']['value']['calculation']['requirement_route']['purpose']=='new_building_from_2022'
    assert records['alternatives']['value']['calculation']['alternative_assessments']==[x.model_dump(mode='json') for x in c.alternative_assessments]


def test_real_normative_profile_records_pass_complete_semantic_save():
    from backend import penb
    facts=doc.authored_facts();r=report_fixture();c=doc.authored_configuration(r,facts)
    d=Document.model_validate_json(sysrun.PROJECT.read_text())
    records=doc.records_for(d,c,facts,r)
    saved=penb.save_inputs(d,penb.Configuration(revision=d.revision,engine='custom',inputs=records))
    assert penb.structural_issues(saved,current_only=False)==[]


@pytest.mark.parametrize('technical,economic,ecological,expected',[
    (False,None,None,('NE','NEPOSUZUJE SE','NEPOSUZUJE SE')),
    (True,None,None,('ANO','NEDOLOŽENO','NEDOLOŽENO')),
    (True,False,True,('ANO','NE','ANO')),
    (True,True,False,('ANO','ANO','NE')),
    (None,None,None,('NEDOLOŽENO','NEDOLOŽENO','NEDOLOŽENO')),
])
def test_alternative_table_distinguishes_exclusion_from_missing_data(technical,economic,ecological,expected):
    from backend import penb_assessment_pdf as pdf
    row=dict(technical=technical,economic=economic,ecological=ecological)
    assert tuple(pdf.alternative_outcome_cell(row,key) for key in ('technical','economic','ecological'))==expected


@pytest.mark.parametrize('inherited_threads',[None,'7'])
def test_main_fingerprints_match_worker_without_a_shell_environment_prefix(tmp_path,inherited_threads):
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys
    import textwrap

    manifest=tmp_path/'sources.json'
    source=doc.ROOT/'backend/penb_assessment.py'
    manifest.write_text(json.dumps({'backend/penb_assessment.py':hashlib.sha256(source.read_bytes()).hexdigest()}))
    code=textwrap.dedent('''
        import json,runpy,subprocess,sys
        namespace=runpy.run_path(sys.argv[1])
        def observe(output,guard,reuse):
            from backend import penb_assessment
            child=subprocess.check_output([sys.executable,'-c',
                'import json;from backend import penb_assessment as p;print(json.dumps(dict(hash=p.IMPLEMENTATION_SHA256,runtime=p.RUNTIME)))'],text=True)
            print(json.dumps(dict(parent=dict(hash=penb_assessment.IMPLEMENTATION_SHA256,runtime=penb_assessment.RUNTIME),child=json.loads(child))))
        namespace['main'].__globals__['execute']=observe
        sys.argv=[sys.argv[1],'--source-manifest',sys.argv[2],'--output',sys.argv[3]]
        namespace['main']()
    ''')
    env=os.environ.copy()
    for key in doc.THREAD_ENV:
        if inherited_threads is None:env.pop(key,None)
        else:env[key]=inherited_threads
    result=subprocess.run([sys.executable,'-c',code,str(Path(doc.__file__)),str(manifest),str(tmp_path/'run')],
        cwd=doc.ROOT,env=env,capture_output=True,text=True,timeout=30,check=True)
    identity=json.loads(result.stdout)
    assert identity['parent']==identity['child']
    assert identity['parent']['runtime']['blas_threads']==doc.THREAD_ENV
