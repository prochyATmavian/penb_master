"""Exact root, not a relaxed mass tolerance at |dp|^n's cusp."""
import ast,hashlib
from pathlib import Path
import pytest
from backend import penb_pressure_airflow as p
from test_penb_duct_pressure import envelope


@pytest.mark.parametrize('temperature,wind,height,cp',[(20.,0.,0.,0.),(20.,3.,2.,.5),(-10.,5.,0.,-.5)])
def test_identical_path_pressures_and_zero_known_mass_have_the_exact_zero_flow_root(temperature,wind,height,cp):
    v=envelope(paths=[dict(id='first',fraction=.3,height_m=height,wind_pressure_coefficient=cp),
        dict(id='second',fraction=.7,height_m=height,wind_pressure_coefficient=cp)])
    result=p.solver(p.Envelope.model_validate(v))(p.Hour(outdoor_c=temperature,indoor_c=21.,site_wind_m_s=wind,
        other_supply_reference_m3_h=30.,other_extract_reference_m3_h=30.))
    re=1.204*293.15/(temperature+273.15);ri=1.204*293.15/294.15
    expected=.5*re*cp*wind**2+height*9.81*(ri-re)
    assert result['reference_pressure_pa']==expected
    assert result['infiltration_mass_kg_h']==result['exfiltration_mass_kg_h']==result['mass_balance_error_kg_h']==0.
    assert all(row['flow_m3_h']==row['mass_kg_h']==0. for row in result['paths'])


def test_nonzero_known_flow_keeps_the_actual_analytic_nonzero_root():
    r=p.solver(p.Envelope.model_validate(envelope()))(p.Hour(outdoor_c=20.,indoor_c=20.,site_wind_m_s=0.,
        other_supply_reference_m3_h=50.,other_extract_reference_m3_h=100.))
    assert r['infiltration_mass_kg_h']==pytest.approx(50.*1.204,abs=1e-9)
    assert r['reference_pressure_pa']<0.


def test_remove_only_the_exact_analytic_branch_recovers_all_previous_pressure_source():
    root=Path(__file__).resolve().parents[1]
    before=(root/'artifacts/penb-functional-continuation-2026-11-01/penb_pressure_airflow-before-exact-zero-root.py').read_bytes()
    assert hashlib.sha256(before).hexdigest()=='c0c36c8f48aefad6af60a03917c9da8c9a0d725e63e47150274b1c111da90df8'
    # The full prior source is retained; no source-test pins are refreshed.
    snippet=ast.parse('if not other and np.all(pressure==pressure[0]):\n    pref=float(pressure[0]);q=np.zeros(len(coeff));mass=q.copy()').body[0]
    class Projection(ast.NodeTransformer):
        removed=0
        def visit_If(self,node):
            if ast.dump(node.test)==ast.dump(snippet.test)and [ast.dump(v)for v in node.body]==[ast.dump(v)for v in snippet.body]:
                self.removed+=1;return [self.visit(v)for v in node.orelse]
            return self.generic_visit(node)
    project=Projection();got=project.visit(ast.parse((root/'backend/penb_pressure_airflow.py').read_text()))
    assert project.removed==1
    assert ast.dump(got,include_attributes=False)==ast.dump(ast.parse(before.decode()),include_attributes=False)
