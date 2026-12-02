"""Reproduce selected seasonal arithmetic and authored provenance records.

No vendor UI, network retrieval, acceptance target or shared backend edits.
Public-source observations were read on 2026-10-25; their original bytes are
not copied here. The local publisher export and captured form are hashed.
"""
import csv
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_heat_pump_seasonal as hp

OUT = ROOT / 'artifacts/penb-seasonal-completion-2026-10-25/systems'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(name, data):
    path = OUT / name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    assert json.loads(path.read_text(encoding='utf-8')) == data
    return path


def run():
    OUT.mkdir(parents=True, exist_ok=True)
    source_paths = [
        'validation/penb/kcad-current-2026-10-21/help-export.csv',
        'validation/penb/kcad-current-2026-10-21/energie-2026.11-help.mdb',
        'validation/penb/kcad-current-2026-10-21/source-registry.json',
        'validation/penb/deksoft-e2e-2026-10-22/rd1-heatpump-pump-detail-controls.json',
        'validation/penb/deksoft-e2e-2026-10-22/rd1-heatpump-pump-detail.json']
    hashes = {path: sha(ROOT / path) for path in source_paths}
    registry = json.loads((ROOT / source_paths[2]).read_text())
    registered = {v['file']: v['sha256'] for v in registry['files']}
    assert registered['help-export.csv'] == hashes[source_paths[0]]
    assert registered['energie-2026.11-help.mdb'] == hashes[source_paths[1]]
    rows = list(csv.DictReader((ROOT / source_paths[0]).read_text(encoding='utf-8-sig').splitlines()))
    topics = {v['HelpIndex']: v for v in rows if v['HelpIndex'] in ['194', '199', '348']}
    assert set(topics) == {'194', '199', '348'}
    controls = json.loads((ROOT / source_paths[3]).read_text())
    captured = {v['model']: v['value'] for v in controls if v.get('model') in ['row[8]', 'row[61]', 'row[10]', 'row[52]', 'row[62]']}
    assert captured == {'row[8]': '2.91', 'row[61]': '2.10', 'row[10]': '1.00', 'row[52]': '2.91', 'row[62]': '2.10'}
    source_audit = dict(schema='penb-seasonal-heat-pump-source-audit-1', reviewed_at='2026-10-25',
        scope='Selected simplified seasonal electric unit accounting, not general numerical tables or complete Czech PENB acceptance',
        source_hashes=hashes,
        local_publisher_help=dict(version='Energie2026.11', export_matches_preserved_registry=True,
            topics={key: row['HelpTitle'] for key, row in topics.items()},
            documented_method='Separate H/W operating factors, directly declared or nominal COP times a sourced seasonal coefficient.',
            allocation_limitation='Topic194 requires explicit shares; constant SPF and capacity do not by themselves authorize100% residential heating coverage. No share or backup is inferred by this helper.',
            numerical_tables_implemented_as_defaults=False),
        captured_dek_form=dict(path=source_paths[3], values=captured,
            meaning='Separate seasonal H/W factors, a regulation field and resulting factors are present.',
            limitation='Saved form only; not a new vendor run, derivation of coefficients or acceptance of that building.'),
        public_sources=[
            dict(url='https://csnonline.agentura-cas.cz/Detailnormy.aspx?k=511032',
                source_kind='primary_current_catalogue_metadata',
                finding='ČSN730331-1 edition2020, catalogue511032, has no termination date in the inspected current record.',
                limitation='Metadata is not a fresh full reading of A.1.1.5 or numerical tables.'),
            dict(url='https://sei.gov.cz/?page_id=3476', source_kind='primary_public_regulator_response',
                locator='Seasonal COP example, lines1451–1459 in the inspected page',
                finding='Public checked example uses COPnom4.6 at A2/W35: H coefficient0.83 yields3.818; DHW coefficient0.685 yields3.151 at55°C.',
                limitation='Selected example only. No generic coefficient lookup or independent reconstruction of all interpolation-table rows.'),
            dict(url='https://deksoft.eu/technicke-forum/pdf?id=152', source_kind='primary_publisher_method_documentation',
                locator='Činitel typu regulace tepelného zdroje,3.12.2020,pp1–2',
                finding='Avoid a second A.2 regulation correction when regulation is already represented; table seasonal values are recommended without an extra correction.',
                limitation='Publisher explanation including a reported author response, not fresh authenticated complete normative text.'),
            dict(url='https://www.zakonyprolidi.cz/cs/2020-264', source_kind='secondary_current_consolidated_legal_text',
                locator='§4(9)d and annex5 D.1(2), inspected current version3 from1.9.2024',
                finding='Environmental input is assigned heat minus heat-pump energy input; residential source shares require their own assessment.',
                limitation='Secondary consolidation, not an authenticated primary legislative full-text audit.')],
        public_original_bytes_retained=False,
        boundaries=dict(unit_internal_auxiliary_electricity_in_factor='Mandatory explicit input confirmation; not inferred for every catalogue/table value.',
            external_auxiliary='Added once only when explicitly supplied to this component; its thermal feedback belongs to caller.',
            regulation='Explicitly located, with no additional numerical multiplier inside helper.',
            catalogue_scop='No automatic catalogue SCOP, ecodesign label or seasonal efficiency conversion.',
            source_dispatch='Generator heat has already been allocated. Capacity, service sharing, backup and residential eligibility stay separate.'),
        detailed_cycling_is_not_a_general_completion_gate_for_this_selected_method=True,
        complete_normative_tables_verified=False, complete_czech_penb_validated=False, can_issue=False)
    audit_path = save('source-audit.json', source_audit)
    basis = dict(title='Authored selected seasonal source audit and explicit arithmetic operands', edition='2026-10-25',
                 sha256=sha(audit_path), locator='source-audit.json; examples are source arithmetic or synthetic, not whole-building acceptance')

    def factor(value=None, coefficient=None):
        fields = dict(source_basis=basis, applicability_basis=basis,
            input_definition='czech_penb_seasonal_operating_factor', catalogue_scop_used=False,
            unit_internal_auxiliaries_included=True, regulation_treatment='included_in_operating_factor', regulation_basis=basis)
        if coefficient is None:
            fields.update(method='declared_operating_factor', seasonal_factor=value)
        else:
            fields.update(method='nominal_cop_times_seasonal_coefficient', nominal_cop=4.6,
                nominal_rating_conditions='A2/W35; selected published SEI example',
                seasonal_coefficient=coefficient, seasonal_coefficient_basis=basis)
        return hp.SeasonalFactor.model_validate(fields)

    p = hp.SeasonalHeatPump(method=hp.METHOD, heating=factor(coefficient=.83), dhw=factor(coefficient=.685))
    source_cases = {}
    for service, output, expected_factor in [('heating', 3818., 3.818), ('dhw', 3151., 3.151)]:
        request = hp.Request(profile=p, service=service, required_output_kwh=[output])
        r = hp.calculate(request)
        assert abs(r['seasonal_operating_factor'] - expected_factor) < 1e-12
        assert abs(r['period_totals_kwh']['unit_electricity_input_kwh'] - 1000.) < 1e-10
        source_cases[service] = dict(input=request.model_dump(mode='json'), result=r,
            expected_factor=expected_factor, expected_unit_electricity_kwh=1000.,
            scope='Public multiplication example, with independently selected output=1000*factor to check accounting; no vendor annual target')
    h = hp.SeasonalHeatPump(method=hp.METHOD, heating=factor(4.), dhw=factor(2.))
    qh = np.tile([0., 4., 8., 12.], 2190)
    qw = np.full(8760, 2.)
    aux = np.where(qh > 0, .0136, 0.)
    rh = hp.calculate(hp.Request(profile=h, service='heating', required_output_kwh=qh.tolist(),
        auxiliary=hp.AuxiliaryAccounting(source_basis=basis, additional_external_kwh=aux.tolist(),
                                        external_thermal_effects_handled_by_caller=True)))
    rw = hp.calculate(hp.Request(profile=h, service='dhw', required_output_kwh=qw.tolist()))
    assert abs(rh['period_totals_kwh']['unit_electricity_input_kwh'] - 13140) < 1e-9
    assert abs(rh['period_totals_kwh']['electricity_input_kwh'] - (13140 + 89.352)) < 1e-9
    assert rw['period_totals_kwh']['unit_electricity_input_kwh'] == 8760
    examples = dict(schema='penb-seasonal-selected-arithmetic-1', source_examples=source_cases,
        annual_synthetic=dict(hours=8760, heating_output_kwh=52560, dhw_output_kwh=17520,
            heating_unit_electricity_kwh=rh['period_totals_kwh']['unit_electricity_input_kwh'],
            heating_external_auxiliary_kwh=rh['period_totals_kwh']['external_auxiliary_electricity_kwh'],
            dhw_unit_electricity_kwh=rw['period_totals_kwh']['unit_electricity_input_kwh'],
            environmental_input_kwh=rh['period_totals_kwh']['source_heat_kwh'] + rw['period_totals_kwh']['source_heat_kwh'],
            heat_pump_and_external_electricity_kwh=rh['period_totals_kwh']['electricity_input_kwh'] + rw['period_totals_kwh']['electricity_input_kwh'],
            maximum_energy_balance_error_kwh=max(rh['maximum_energy_balance_error_kwh'], rw['maximum_energy_balance_error_kwh']),
            no_building_thermal_solver_executed=True, independent_vendor_calculation=False),
        full_czech_penb_validated=False, can_issue=False)
    save('arithmetic-examples.json', examples)
    contract = dict(schema='penb-seasonal-integration-contract-1', owner_of_shared_integration='root',
        helper='backend.penb_heat_pump_seasonal', class_name='SeasonalHeatPump',
        call="evaluate(profile, already_allocated_generator_output_kwh, service='heating'|'dhw', auxiliary=None)",
        generator=dict(field='seasonal_heat_pump', legacy_placeholder='performance=1', carrier='electricity', kind='heat_pump',
            behavior='Select service-specific seasonal factor after upstream emission/distribution/storage needs; do not divide by legacy performance again.'),
        heating_source=dict(field='seasonal_heat_pump', performance=None, performance_basis='seasonal_operating_factor',
            auxiliary_operation='continuous_modulation_when_supplying',
            behavior='Keep declared dispatch/capacity; evaluate allocated source output. External source aux is separate from unit-internal electricity; common distribution aux stays on Generator.',
            mutually_exclusive_with=['heat_pump_profile', 'boiler_profile']),
        auxiliary='Default integration leaves helper auxiliary=None and adds existing external devices once. Passing AuxiliaryAccounting transfers its additional electricity ownership into helper electricity_input_kwh. Included auxiliary quantities are diagnostic only.',
        reference='Clear actual seasonal profiles and choose complete independent reference systems. Never copy actual H/TV SPF into reference boiler efficiencies.',
        shared_device='Allocate output and any shared external auxiliary electricity between H and DHW once. This helper neither duplicates available time nor establishes shared-plant capacity.',
        allocation='No implicit100% residential eligibility, source-share normalization or inferred backup. Nonresidential test scope does not establish those residential choices.',
        regression_policy='Without the new field, preserve legacy calculations. No original targets/tolerances or normative issue flags are changed.',
        tests=['tests/test_penb_heat_pump_seasonal.py', 'tests/test_penb_heat_pump_seasonal_integration.py'])
    save('integration-contract.json', contract)
    suites = {}
    for name in ['seasonal-heat-pump-junit.xml', 'seasonal-integration-junit.xml', 'seasonal-combined-junit.xml']:
        path = OUT / name
        if path.exists():
            suite = ET.parse(path).getroot().find('testsuite')
            suites[name] = {k: int(suite.attrib[k]) for k in ['tests', 'failures', 'errors', 'skipped']}
    implementation = ['backend/penb_heat_pump_seasonal.py', 'tests/test_penb_heat_pump_seasonal.py',
                      'tests/test_penb_heat_pump_seasonal_integration.py', 'scripts/verify_penb_heat_pump_seasonal.py']
    verification = dict(schema='penb-seasonal-component-verification-1', reviewed_at='2026-10-25',
        implementation_hashes={p: sha(ROOT / p) for p in implementation}, junit=suites,
        current_test_evidence='seasonal-combined-junit.xml',
        local_source_hashes=hashes, source_examples_checked=2, synthetic_annual_steps_per_service=8760,
        utf8_json_reread_valid=True, detailed_cycling_not_called=True,
        original_targets_or_tolerances_changed=False, complete_czech_penb_validated=False, can_issue=False)
    save('verification.json', verification)
    print(json.dumps(dict(source_examples_checked=2, annual_steps_per_service=8760, junit=suites,
                          full_czech_penb_validated=False), ensure_ascii=False))


if __name__ == '__main__':
    run()
