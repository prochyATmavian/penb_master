"""Verify the exact 0.8.74 ZIP bridge after an explicit API deployment.

Default preparation is offline. Live mode needs both frozen package/server
hashes and an explicit --execute-after-deploy. No installer, API launcher,
project write, project calculation, vendor result or acceptance flag is used.
"""
import argparse
import asyncio
import copy
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import sqlite3
import stat
import traceback
from urllib.parse import urlparse
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.8.74'
METHOD = 'CSN730331-1:2020-explicit-seasonal-electric'


def sha_bytes(blob):
    return hashlib.sha256(blob).hexdigest()


def sha(path):
    return sha_bytes(path.read_bytes())


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2,
                               allow_nan=False) + '\n', encoding='utf-8')
    if json.loads(path.read_text(encoding='utf-8')) != value:
        raise AssertionError('JSON readback differs: ' + str(path))


def projects(database, expected_count):
    # Do not import backend.store: its normal connector enables WAL/writes.
    uri = database.resolve().as_uri() + '?mode=ro'
    with sqlite3.connect(uri, uri=True, timeout=10) as db:
        db.execute('PRAGMA query_only=ON')
        rows = db.execute('SELECT id, document FROM projects ORDER BY id').fetchall()
    if len(rows) != expected_count:
        raise AssertionError(f'Expected {expected_count} protected projects, got {len(rows)}')
    return {key: sha_bytes(text.encode('utf-8')) for key, text in rows}


def selected_cases():
    basis = dict(title='Synthetic packaged MCP arithmetic input; no building defaults',
                 edition='2026-10-25', sha256=sha_bytes(b'explicit H4 W2 auxiliary test operands'),
                 locator='verify_penb_seasonal_packaged_mcp.py:selected_cases')

    def factor(value):
        return dict(method='declared_operating_factor', source_basis=basis,
                    applicability_basis=basis,
                    input_definition='czech_penb_seasonal_operating_factor',
                    catalogue_scop_used=False, unit_internal_auxiliaries_included=True,
                    regulation_treatment='included_in_operating_factor',
                    regulation_basis=basis, seasonal_factor=value)

    profile = dict(method=METHOD, heating=factor(4.0), dhw=factor(2.0))
    operands = dict(
        heating=dict(q=[4.0, 0.0, 8.0], internal=[0.2, 0.0, 0.4], external=[0.1, 0.05, 0.2]),
        dhw=dict(q=[0.0, 2.0, 4.0], internal=[0.0, 0.2, 0.4], external=[0.03, 0.04, 0.05]))
    return {service: dict(profile=copy.deepcopy(profile), service=service,
        required_output_kwh=row['q'], auxiliary=dict(source_basis=basis,
        included_in_factor_kwh=row['internal'], additional_external_kwh=row['external'],
        external_thermal_effects_handled_by_caller=True)) for service, row in operands.items()}


def expected(case):
    """Rational arithmetic oracle, independent of production helper/model."""
    f = Fraction(str(case['profile'][case['service']]['seasonal_factor']))
    q = [Fraction(str(v)) for v in case['required_output_kwh']]
    external = [Fraction(str(v)) for v in case['auxiliary']['additional_external_kwh']]
    unit = [v / f for v in q]
    return dict(required_output_kwh=list(map(float, q)),
                unit_electricity_input_kwh=list(map(float, unit)),
                source_heat_kwh=[float(v - e) for v, e in zip(q, unit)],
                electricity_input_kwh=[float(e + a) for e, a in zip(unit, external)],
                external_auxiliary_electricity_kwh=list(map(float, external)),
                included_auxiliary_electricity_kwh=case['auxiliary']['included_in_factor_kwh'])


def verify_package(package, output):
    canonical = ROOT / 'integrations/mcp_server.py'
    plugin_source = ROOT / 'integrations/plugins/rebuild-assistant'
    with zipfile.ZipFile(package) as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            raise ValueError('Duplicate ZIP members')
        for info in z.infolist():
            p = PurePosixPath(info.filename)
            if p.is_absolute() or '..' in p.parts or '\\' in info.filename:
                raise ValueError('Unsafe ZIP path')
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError('ZIP symlinks are not permitted')
        manifest = json.loads(z.read('package-manifest.json'))
        if manifest['version'] != VERSION or manifest.get('house_data_included') is not False:
            raise AssertionError('Wrong version or package privacy declaration')
        if set(names) != set(manifest['files']) | {'package-manifest.json'}:
            raise AssertionError('ZIP members differ from package manifest')
        for name, digest in manifest['files'].items():
            if sha_bytes(z.read(name)) != digest:
                raise AssertionError('Package member hash differs: ' + name)
            if sha(plugin_source / name) != digest:
                raise AssertionError('Packaged source changed: ' + name)
        server_hash = sha_bytes(z.read('server/mcp_server.py'))
        if server_hash != sha(canonical) or manifest['source_mcp_sha256'] != server_hash:
            raise AssertionError('Packaged MCP is not the exact canonical server')
        for name in ['plugin.json', '.codex-plugin/plugin.json']:
            if json.loads(z.read(name))['version'] != VERSION:
                raise AssertionError('Plugin identity version differs')
        manual = 'skills/rebuild-local/references/manuals/penb.md'
        if z.read(manual) != (ROOT / 'integrations' / manual).read_bytes():
            raise AssertionError('Packaged PENB manual differs from canonical skill')
        text = z.read(manual).decode('utf-8')
        for literal in ['calculate_penb_heat_pump_seasonal',
                        'Sjednocení hodinových srovnávacích případů', '165', 'fyzického průtoku',
                        'reference_lighting_convective_fraction', 'internal_gain_recovery_audit',
                        'Assessment.air_properties', 'air_properties_audit',
                        'document_data.equipment_metadata', 'ČSN EN ISO 52016-1 §7.2.3–7.2.4',
                        'PrescribedPassiveSupplyProfile', 'reference_ventilation_supply_profiles']:
            if literal not in text:
                raise AssertionError('Current documented input convention missing: ' + literal)
        stage = output / 'packaged-plugin'
        stage.mkdir()
        z.extractall(stage)
    return dict(version=VERSION, archive=str(package), archive_sha256=sha(package),
                canonical_mcp_path=str(canonical), canonical_mcp_sha256=server_hash,
                package_manifest_sha256=sha(stage / 'package-manifest.json'),
                manifest_files_verified=len(manifest['files']),
                packaged_mcp_equals_canonical=True, all_packaged_sources_current=True,
                stage=str(stage), cache_changed=False, installation_performed=False,
                auto_start_launcher_executed=False)


async def execute(args, output, package, checks):
    import httpx
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    def check(name, value, **extra):
        checks.append(dict(id=name, passed=bool(value), **extra))
        dump(output / 'checks.json', checks)
        if not value:
            raise AssertionError(name)

    # This check never starts/restarts the API. No new component call reaches
    # an API whose advertised endpoint/schema has not first been checked.
    with httpx.Client(base_url=args.api, timeout=20, trust_env=False) as http:
        status = http.get('/api/status'); status.raise_for_status()
        check('local_api_identity', status.json().get('mode') == 'local-no-sunio-database')
        spec = http.get('/openapi.json'); spec.raise_for_status()
        dump(output / 'openapi.json', spec.json())
        check('deployed_seasonal_endpoint', '/api/penb/heat-pump-seasonal' in spec.json()['paths'])
        readiness = http.get('/api/penb/assessment-schema'); readiness.raise_for_status()
        check('deployed_seasonal_schema', readiness.json().get('seasonal_heat_pump', {}).get('method') == METHOD)
    env = dict(os.environ, REBUILD_API=args.api, REBUILD_WORKSPACE=str(ROOT),
               OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1',
               VECLIB_MAXIMUM_THREADS='1')
    stage = Path(package['stage'])
    params = StdioServerParameters(command=str(ROOT / '.venv/bin/python'),
        args=[str(stage / 'server/mcp_server.py')], cwd=stage, env=env)
    receipts = []
    helper_sha = sha(ROOT / 'backend/penb_heat_pump_seasonal.py')
    with (output / 'mcp-stderr.log').open('w', encoding='utf-8') as log:
      async with stdio_client(params, errlog=log) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()
            listed = await session.list_tools()
            dump(output / 'tools-list.json', listed.model_dump(mode='json'))
            available = {t.name for t in listed.tools}
            check('required_tools_advertised', {'get_penb_schema', 'get_penb_working_schema',
                  'calculate_penb_heat_pump_seasonal'} <= available)

            async def call(name, body, error_expected=False):
                result = await session.call_tool(name, body)
                path = output / f'{len(receipts):02d}-{name}.json'
                dump(path, result.model_dump(mode='json'))
                receipts.append(dict(tool=name, arguments_sha256=sha_bytes(json.dumps(body,
                    sort_keys=True, allow_nan=False).encode()), receipt=path.name,
                    sha256=sha(path), error_expected=error_expected, is_error=bool(result.isError)))
                dump(output / 'receipts.json', receipts)
                check(f'receipt_{len(receipts):02d}_error_contract', bool(result.isError) == error_expected)
                if error_expected:
                    return None
                payload = json.loads('\n'.join(c.text for c in result.content if c.type == 'text'))
                return payload

            component = await call('get_penb_schema', {})
            check('component_schema_current', 'SeasonalFactor' in component['heat_pump_seasonal_component']['$defs'])
            working = await call('get_penb_working_schema', {})
            seasonal = working.get('seasonal_heat_pump', {})
            check('working_seasonal_method', seasonal.get('method') == METHOD)
            check('working_seasonal_reference_independent', seasonal.get('actual_factors_never_inherited_by_reference') is True)
            check('working_source_basis', seasonal.get('heating_source_performance_basis') == 'seasonal_operating_factor')
            for definition in ['Generator', 'HeatingSource']:
                check('working_' + definition + '_profile_field', 'seasonal_heat_pump' in
                      working['configuration']['$defs'][definition]['properties'])
            zone_fields = working['configuration']['$defs']['ZoneUse']['properties']
            check('working_lighting_actual_reference_basis_fields', {
                'lighting_convective_fraction', 'lighting_gain_fraction_basis',
                'reference_lighting_convective_fraction', 'reference_lighting_gain_fraction_basis'} <= set(zone_fields))
            check('working_lighting_legacy_defaults_preserved',
                zone_fields['lighting_convective_fraction'].get('default') == .4 and
                zone_fields['reference_lighting_convective_fraction'].get('default') is None)
            config_fields = working['configuration']['properties']
            air_fields = working['configuration']['$defs']['SiteAirProperties']['properties']
            check('working_air_properties_source_fields',
                {'method', 'altitude_m', 'source_basis'} <= set(air_fields))
            check('working_air_properties_normative_method',
                air_fields['method'].get('const') == 'ISO52016-1:2017-table20-altitude')
            check('working_air_properties_legacy_default_unknown',
                'air_properties' in config_fields and config_fields['air_properties'].get('default') is None)
            reporting = working.get('heating_gain_reporting', {})
            check('working_heating_reporting_configuration',
                reporting.get('enable_configuration_field') == 'include_gain_attribution'
                and reporting.get('result_path') == 'interior_gain_attribution.section_E'
                and config_fields['include_gain_attribution'].get('default') is False)
            check('working_heating_reporting_source_and_storage',
                set(reporting.get('separate_internal_gain_sources', [])) ==
                {'people', 'equipment', 'lighting', 'applied_system_recoveries'}
                and reporting.get('envelope_row_includes_separately_audited_air_furniture_storage') is True)
            check('working_heating_reporting_bounded_scope',
                'configured_cooling' in reporting.get('unsupported_features', [])
                and reporting.get('calculation_methods_accepted') is False
                and reporting.get('can_issue') is False)
            equipment = working.get('documentary_equipment_reporting', {})
            check('working_equipment_documentary_source_contract',
                equipment.get('configuration_field') == 'document_data.equipment_metadata'
                and equipment.get('each_record_requires_source_basis') is True
                and equipment.get('changes_energy_calculation') is False)
            check('working_equipment_binding_contract',
                equipment.get('generators_bound_to_selected_branch_and_source_id') is True
                and equipment.get('ventilation_and_lighting_bound_to_zone_id') is True
                and equipment.get('shared_device_is_one_record_for_multiple_services') is True)
            definitions = working['configuration']['$defs']
            check('working_equipment_schema_available',
                'equipment_metadata' in definitions['DocumentData']['properties']
                and {'GeneratorMetadata','VentilationMetadata','LightingMetadata','EquipmentMetadata'} <= set(definitions))
            check('working_equipment_not_statutory_acceptance',
                equipment.get('data_completeness_is_not_method_acceptance') is True
                and equipment.get('calculation_methods_accepted') is False
                and equipment.get('can_issue') is False)
            supply = working.get('prescribed_ventilation_supply', {})
            check('working_passive_supply_schema',
                supply.get('method') == 'externally_prescribed_passive_balanced_supply'
                and 'PrescribedPassiveSupplyProfile' in definitions
                and 'ventilation_supply_profile' in zone_fields
                and 'reference_ventilation_supply_profiles' in config_fields)
            check('working_passive_supply_independent_reference_roles',
                supply.get('roles') == ['actual','classification_reference','requirement_reference']
                and supply.get('reference_temperatures_inherited_from_actual') is False
                and supply.get('reference_profiles_per_zone_maximum') == 2)
            check('working_passive_supply_calendar_and_energy',
                supply.get('calendar') == 'hourly_nonleap_2001_no_DST'
                and supply.get('warmup') == 'repeat_final_744_hours'
                and supply.get('infiltration_recovered') is False
                and 'physical q and Hve are preserved' in supply.get('thermal_equation',''))
            check('working_passive_supply_conditional_scope',
                supply.get('conditional_boundary') is True
                and supply.get('predictive_M5_6') is False
                and supply.get('upstream_zone_coupling_performed') is False
                and supply.get('can_issue') is False)
            check('working_not_statutory', working['can_issue'] is False and working['full_czech_penb_validated'] is False)
            combined = dict(output=Fraction(0), unit=Fraction(0), ambient=Fraction(0), external=Fraction(0), electricity=Fraction(0))
            for service, case in selected_cases().items():
                result = await call('calculate_penb_heat_pump_seasonal', dict(case=case))
                check(service + '_exact_deployed_component', result['implementation_sha256'] == helper_sha)
                check(service + '_distinct_factor', result['seasonal_operating_factor'] == case['profile'][service]['seasonal_factor'])
                for key, target in expected(case).items():
                    actual = result[key]
                    check(service + '_' + key, len(actual) == len(target) and all(
                        math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12) for a, b in zip(actual, target)),
                        scope='Floating arithmetic check, not a normative tolerance')
                check(service + '_auxiliary_not_added_twice', result['included_auxiliary_is_nonadditive'] is True
                      and result['additional_regulation_multiplier'] == 1
                      and result['external_auxiliary_ownership'] == 'included_in_this_result')
                check(service + '_not_whole_penb', result['can_issue'] is False
                      and result['full_czech_penb_validated'] is False
                      and result['capacity_and_shared_runtime_assessed'] is False)
                for name, key in [('output', 'required_output_kwh'), ('unit', 'unit_electricity_input_kwh'),
                                  ('ambient', 'source_heat_kwh'), ('external', 'external_auxiliary_electricity_kwh'),
                                  ('electricity', 'electricity_input_kwh')]:
                    combined[name] += sum(Fraction(str(v)) for v in result[key])
            check('combined_H_DHW_balance', abs(float(combined['output'] - combined['unit'] - combined['ambient'])) < 1e-12)
            check('combined_external_once', abs(float(combined['electricity'] - combined['unit'] - combined['external'])) < 1e-12)
            dump(output / 'combined-ledger.json', {k: float(v) for k, v in combined.items()})
            invalid = copy.deepcopy(selected_cases()['heating'])
            invalid['profile']['heating']['seasonal_factor'] = '4.0'
            await call('calculate_penb_heat_pump_seasonal', dict(case=invalid), error_expected=True)
            invalid = copy.deepcopy(selected_cases()['dhw']); invalid['profile']['dhw'] = None
            await call('calculate_penb_heat_pump_seasonal', dict(case=invalid), error_expected=True)
            invalid = copy.deepcopy(selected_cases()['heating'])
            invalid['profile']['heating']['regulation_multiplier'] = 1.06
            await call('calculate_penb_heat_pump_seasonal', dict(case=invalid), error_expected=True)
    check('component_source_unchanged_during_calls', sha(ROOT / 'backend/penb_heat_pump_seasonal.py') == helper_sha)
    return dict(mcp_calls=len(receipts), tools_listed=len(available), helper_sha256=helper_sha)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, default=ROOT / 'artifacts/rebuild-assistant-0.8.74.zip')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--api', default='http://127.0.0.1:8765')
    parser.add_argument('--database', type=Path, default=ROOT / 'data/projects.sqlite3')
    parser.add_argument('--expected-project-count', type=int, default=10)
    parser.add_argument('--expected-package-sha256')
    parser.add_argument('--expected-canonical-mcp-sha256')
    parser.add_argument('--execute-after-deploy', action='store_true')
    args = parser.parse_args()
    url = urlparse(args.api)
    if url.scheme != 'http' or url.hostname not in ['127.0.0.1', 'localhost', '::1'] or any(
            [url.username, url.password, url.path, url.query, url.fragment]):
        parser.error('Only a loopback HTTP API without credentials/path is supported')
    if args.execute_after_deploy and not (args.expected_package_sha256 and args.expected_canonical_mcp_sha256):
        parser.error('Live mode requires both explicitly frozen package and canonical MCP SHA256 values')
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'artifacts'):
        parser.error('Use a new stage inside workspace artifacts')
    output.mkdir(parents=True, exist_ok=False)
    before = projects(args.database, args.expected_project_count)
    dump(output / 'project-hashes-before.json', before)
    checks = []; error = None; package = None; execution = None
    try:
        package = verify_package(args.package.resolve(), output)
        dump(output / 'package-audit.json', package)
        for supplied, actual in [(args.expected_package_sha256, package['archive_sha256']),
                                 (args.expected_canonical_mcp_sha256, package['canonical_mcp_sha256'])]:
            if supplied and supplied != actual:
                raise AssertionError('Explicit frozen source hash differs; no API contacted')
        cases = selected_cases()
        dump(output / 'strict-inputs.json', cases)
        dump(output / 'independent-rational-oracles.json', {s: expected(c) for s, c in cases.items()})
        if args.execute_after_deploy:
            execution = asyncio.run(asyncio.wait_for(execute(args, output, package, checks), timeout=120))
    except Exception as exc:
        error = str(exc)
        (output / 'failure-traceback.txt').write_text(traceback.format_exc(), encoding='utf-8')
    finally:
        try:
            after = projects(args.database, args.expected_project_count)
            dump(output / 'project-hashes-after.json', after)
            preserved = before == after
        except Exception as exc:
            preserved = None
            error = (error + '; ' if error else '') + 'Final read-only project snapshot failed: ' + str(exc)
        if preserved is False:
            error = (error + '; ' if error else '') + 'Protected project documents changed during verification'
        package_preserved = package is None or (
            sha(args.package.resolve()) == package['archive_sha256'] and
            sha(ROOT / 'integrations/mcp_server.py') == package['canonical_mcp_sha256'])
        if not package_preserved:
            error = (error + '; ' if error else '') + 'Package/canonical source changed during verification'
        report = dict(reviewed_at=datetime.now(timezone.utc).isoformat(),
            script_sha256=sha(Path(__file__)), package=package, execution=execution,
            prepared=error is None, executed=execution is not None,
            execution_deferred=not args.execute_after_deploy,
            passed=bool(args.execute_after_deploy and execution is not None and error is None),
            checks_passed=sum(c['passed'] for c in checks), checks=len(checks), error=error,
            project_count=len(before), project_documents_unchanged=preserved,
            package_and_canonical_unchanged=package_preserved,
            database_opened_read_only=True, project_write_tools_called=False,
            cache_installation_performed=False, api_started_or_restarted=False,
            whole_building_compared=False, normative_acceptance=False, can_issue=False)
        dump(output / 'summary.json', report)
        print(json.dumps(report, ensure_ascii=False))
    if error:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
