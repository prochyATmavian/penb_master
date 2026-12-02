import copy,re,subprocess
from pathlib import Path
import pytest
from backend import energy,ground,ground_slab
from backend.models import demo_document

def sample():
    d=demo_document('slab');m,w=energy.epjson(d);return d,m,w

def test_slab_uses_actual_parallel_assemblies_without_double_insulation():
    d,m,_=sample();faces=[s for s in m['BuildingSurface:Detailed'].values() if s['surface_type']=='Floor']
    m['Material']['other']=copy.deepcopy(m['Material']['floor']);m['Material']['other']['conductivity']*=2
    m['Construction']['other']={'outside_layer':'other'};faces[0]['construction_name']='other'
    a=ground_slab.material(m);g=ground.foundation_geometry(m)
    weights=a['source_areas_m2'];expected=sum(area/ground.equivalent_material(m,k,.2)['resistance_m2k_w'] for k,area in weights.items())/sum(weights.values())
    assert a['conductivity']/a['thickness']==pytest.approx(expected)
    text,_=ground_slab.make_input(d,m,g,[22]*12)
    assert 'Insulation,0,0,0,0,0;' in text and g['foundation_kind']=='slab'
    g['ground_wall_area_m2']=1
    with pytest.raises(ValueError,match='zapuštěné'):ground_slab.make_input(d,m,g,[22]*12)

def test_slab_rejects_unconverged_or_incomplete_output(tmp_path):
    f=tmp_path/'SLABSurfaceTemps.TXT';f.write_text('! Convergence has NOT been gained.')
    with pytest.raises(ValueError,match='konvergence'):ground_slab.read_profile(tmp_path,'')
    f.write_text('! Convergence has been gained.')
    with pytest.raises(ValueError,match='rozvrh'):ground_slab.read_profile(tmp_path,'')

def test_native_slab_returns_converged_twelve_month_outer_face_profile(tmp_path):
    d,m,w=sample();native,idd=ground.native_program('slab');g=ground.foundation_geometry(m)
    text,_=ground_slab.make_input(d,m,g,[22]*12)
    (tmp_path/idd.name).write_bytes(idd.read_bytes());(tmp_path/'in.epw').write_bytes(Path(w['path']).read_bytes());(tmp_path/'GHTIn.idf').write_text(text)
    result=subprocess.run([str(native)],cwd=tmp_path,capture_output=True,text=True,timeout=180)
    assert result.returncode==0,result.stdout+result.stderr
    p=ground_slab.read_profile(tmp_path,result.stdout)
    assert p['converged'] and len(p['floor_monthly_c'])==12
    assert max(p['floor_monthly_c'])>min(p['floor_monthly_c'])
