"""Actual PDF route catches formatting failures invisible to component tests."""
import json
from pathlib import Path
import fitz
from backend.penb_assessment_pdf import distribution_quality_rows,create


def test_quality_rows_use_explicit_document_formatter_and_preserve_undefined():
    quality=dict(operating_hours=1,mean_partial_load_fraction=0,
        pump_energy_effort_factor=None,hydraulic_energy_kwh=0,
        pump_electricity_kwh=.012,hydraulic_balancing='not_documented')
    rows=distribution_quality_rows(quality,lambda v:f'{v:.3f}')
    assert rows[0][1]=='0,0000'
    assert rows[1][1]=='NESTANOVENO'
    assert rows[-1][1]=='NEDOLOŽENO'
    quality['mean_partial_load_fraction']=.030318441273859232
    quality['pump_energy_effort_factor']=10.075974236014886
    corrected=distribution_quality_rows(quality,lambda v:f'{v:.1f}')
    assert corrected[0][1]=='0,0303' and corrected[1][1]=='10,0760'


def test_actual_saved_network_result_renders_both_quality_sections_without_a_solver(tmp_path):
    # A saved source-to-worker output is renderer input, never a numeric
    # oracle, normative proof, or a substitute for the final E2E replay.
    root=Path(__file__).resolve().parents[1]
    paths=list((root/'artifacts/penb-en15316-3-2026-10-27/full002/data/penb-assessments').glob('*/*/result.json'))
    assert len(paths)==1
    result=json.loads(paths[0].read_text())
    target=tmp_path/'distribution-render.pdf';create(target,result)
    with fitz.open(target) as pdf:text='\n'.join(p.get_text() for p in pdf)
    assert 'Kontrola rozvodu podle článku 7' in text
    assert 'Kontrola rozvodu TV podle článku 7' in text
    assert 'Hydraulické vyvážení' in text
    assert 'NELZE VYDAT' in text.upper() or 'NEOVĚŘEN' in text.upper()
