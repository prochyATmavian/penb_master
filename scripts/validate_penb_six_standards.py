"""Replay selected component comparisons against retained native DEK protocols.

No browser access, source PDF extraction, annual PDE, vendor fitting, or building
approval. Native displayed values are retained observations, not solver inputs.
"""
from pathlib import Path
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_material_dynamics as dynamics
from backend import penb_czech_design_properties as materials

VENDOR = ROOT / 'artifacts/penb-six-standards-2026-10-29/vendor001'


def compare(request, observed):
    normalized = dynamics.Request.model_validate(request)
    input_sha = hashlib.sha256(normalized.model_dump_json().encode()).hexdigest()
    if input_sha != observed['expected_normalized_request_sha256']:
        raise ValueError('Current request differs from the frozen native input readback.')
    result = dynamics.calculate(request)
    values = dict(U=result['steady_u_w_m2k'], Y11=result['inside_admittance']['modulus'],
        Y22=result['outside_admittance']['modulus'], Y12=result['periodic_thermal_transmittance']['modulus'],
        dt11=result['phases']['inside_admittance_lead_s']/3600,
        dt22=result['phases']['outside_admittance_lead_s']/3600,
        dt12_physical_Y12=result['phases']['physical_Y12_response_shift_hours'],
        kappa1=result['inside_areal_heat_capacity_j_m2k']/1000,
        kappa2=result['outside_areal_heat_capacity_j_m2k']/1000,
        decrement=result['decrement_factor'])
    rows = [{**row, 'ours': values[row['quantity']],
        'pass_at_print_precision': abs(values[row['quantity']]-row['vendor_printed']) <= row['tolerance']+1e-12}
        for row in observed['rows']]
    return dict(run_id=observed['run_id'], implementation_sha256=dynamics.IMPLEMENTATION_SHA256,
        native_protocol_sha256=observed['native_protocol_sha256'],
        current_input_sha256=result['input_sha256'], rows=rows,
        all_displayed_quantities_pass=all(r['pass_at_print_precision'] for r in rows),
        source_literal_eq26_phase_is_not_vendor_Y12_phase=True,
        whole_PENB_accepted=False)


def verify():
    cases = []
    for suffix in ('001', '002'):
        original = json.loads((VENDOR/f'comparison{suffix}.json').read_text())
        protocol = VENDOR/original['native_protocol']
        if hashlib.sha256(protocol.read_bytes()).hexdigest() != original['native_protocol_sha256']:
            raise ValueError('Native original protocol changed: '+protocol.name)
        request = json.loads((VENDOR/f'wall-request{suffix}.json').read_text())
        cases.append(compare(request, original))
    material = materials.concrete_material(dict(row='concrete_2300', use='catalogue_row_only',
        actual_material_identification_basis=dict(title='Synthetic source row identity, not an actual building',
            edition='2026-test', sha256='a'*64, locator='A.1 row1.1.3 concrete2300; native DEK catalogue readback')))
    material_match = (material['A1_design_conductivity_w_mk'] == 1.36
        and material['density_kg_m3'] == 2300 and material['specific_heat_j_kgk'] == 1020
        and material['conductivity_w_mk'] is None)
    return dict(schema='rebuild.six-source-native-replay/v1', cases=cases,
        native_material_catalogue_facts_match=material_match,
        material_application_conditions_separately_required=True,
        passed=material_match and all(c['all_displayed_quantities_pass'] for c in cases),
        full_six_standard_or_whole_PENB_validation=False,
        annual_PDE_calls=0, can_issue=False)


if __name__ == '__main__':
    result = verify()
    (VENDOR/'replay-current001.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(dict(passed=result['passed'], native_cases=len(result['cases']),
        compared_quantities=sum(len(c['rows']) for c in result['cases']),
        material_catalogue_match=result['native_material_catalogue_facts_match'],
        full_six_standard_or_whole_PENB_validation=False)))
    raise SystemExit(0 if result['passed'] else 1)
