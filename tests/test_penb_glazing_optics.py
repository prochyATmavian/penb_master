"""Glass, angular correction and frame area are independent factors."""
import pytest
from backend.penb_assessment_models import Construction,GlazingOptics
from backend.penb_project_adapter import compile_project
from backend.models import demo_document
from penb_examples import candidate
from test_epb_building import BASIS


def optics(**changes):
    r=dict(source_basis=BASIS,glass_solar_transmittance=.55,glazing_fraction=.67,
        glass_g_basis='normal_incidence',incidence_correction_factor=.9,incidence_correction_basis=BASIS)
    r.update(changes);return r


def test_normal_incidence_flows_through_project_compiler_once():
    doc=demo_document('glass-angular-test');cfg=candidate(doc)
    cfg.constructions['window']=Construction(kind='window',u_w_m2k=.7,capacity_j_m2k=0,glazing_optics=optics())
    compiled=compile_project(doc,cfg)
    windows=[s for z in compiled['actual'].zones for s in z.surfaces if s.kind=='window']
    assert windows
    assert all(s.window_solar_transmittance==pytest.approx(.55*.67*.9*cfg.fixed_shading_factor) for s in windows)
    assert cfg.constructions['window'].effective_solar_transmittance==pytest.approx(.33165)
    # Serialized replay retains the convention and does not multiply Fw twice.
    second=Construction.model_validate(cfg.constructions['window'].model_dump(mode='json'))
    assert second.effective_solar_transmittance==pytest.approx(.33165)


def test_missing_evidence_and_double_correction_fail_closed():
    with pytest.raises(ValueError,match='Fw'):GlazingOptics.model_validate(optics(incidence_correction_basis=None))
    with pytest.raises(ValueError,match='druhou'):GlazingOptics.model_validate(optics(glass_g_basis='already_angle_corrected'))
    with pytest.raises(ValueError,match='Propustnost'):Construction(kind='window',u_w_m2k=.7,capacity_j_m2k=0,
        glazing_optics=optics(),effective_solar_transmittance=.55*.67)
    legacy=Construction(kind='window',u_w_m2k=.7,capacity_j_m2k=0,
        glazing_optics=dict(source_basis=BASIS,glass_solar_transmittance=.55,glazing_fraction=.67))
    assert legacy.effective_solar_transmittance==pytest.approx(.3685)
