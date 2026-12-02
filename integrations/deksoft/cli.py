"""Local immutable records for prepared DEKSOFT data; no network, UI or solver.

Run ``python -m integrations.deksoft --help``. Existing output directories are
never reused, including failed records. Files retain original bytes and hashes;
this is append-only CLI behavior, not an operating-system immutability claim.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

from .contract import BindingRegistry, Capture, ContractError, PreparedCase, compare_readback, compile_plan
from .gbxml import GeometryInputError, compare_gbxml, export_gbxml
from .coverage import CoverageError, coverage_schema, evaluate_coverage

MAX_INPUT_BYTES = 40 * 1024 * 1024


class CliError(ValueError):
    pass


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')


def _reject_constant(value):
    raise CliError('JSON must not contain non-finite constants: ' + value)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise CliError('Duplicate JSON object key: ' + key)
        result[key] = value
    return result


def _load_json(data):
    try:
        return json.loads(data.decode('utf-8-sig'), parse_constant=_reject_constant, object_pairs_hook=_unique_object)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise CliError('Selected input is not valid UTF-8 JSON: ' + str(exc)) from exc


def _read(path):
    source = Path(path).expanduser()
    if not source.is_file():
        raise CliError('Selected input file does not exist: ' + str(source))
    if not 0 < source.stat().st_size <= MAX_INPUT_BYTES:
        raise CliError('Selected input must contain 1 byte to40MiB: ' + str(source))
    return source.read_bytes()


class Record:
    """Own a fresh directory; never delete or overwrite a previous record."""
    def __init__(self, directory, operation):
        self.path = Path(directory).expanduser()
        # Do not follow a pre-existing symlink into a different new target.
        if self.path.exists() or self.path.is_symlink():
            raise CliError('Output already exists; choose a new record directory: ' + str(self.path))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.path.mkdir(exist_ok=False)
        except FileExistsError as exc:
            raise CliError('Output appeared concurrently; it will not be overwritten.') from exc
        self.files = {}
        self.inputs = {}
        self.operation = operation

    def write(self, name, data):
        if isinstance(data, str):
            data = data.encode('utf-8')
        destination = self.path / name
        # Exclusive creation protects accidental repeated writes within a run.
        with destination.open('xb') as stream:
            stream.write(data)
        self.files[name] = dict(sha256=_sha(data), bytes=len(data))

    def json(self, name, value):
        self.write(name, _json_bytes(value))

    def input(self, name, source):
        data = _read(source)
        self.write(name, data)
        self.inputs[name] = dict(selected_path=str(Path(source).expanduser().resolve()), **self.files[name])
        return data

    def finish(self, status, **details):
        manifest = dict(schema_version='rebuild.deksoft.cli-record/v1', operation=self.operation,
            status=status, created_utc=datetime.now(timezone.utc).isoformat(),
            output_policy='fresh_directory_exclusive_files_no_overwrite', files=dict(self.files),
            selected_inputs=dict(self.inputs), automated_vendor_action=False,
            vendor_calculation_performed=False, live_vendor_verified=False,
            normative_parity_verified=False, can_issue=False, **details)
        self.json('manifest.json', manifest)
        return manifest


def _problem(exc):
    return dict(code='cli.input_invalid', key='', message=str(exc))


def _print(value, *, error=False):
    print(json.dumps(value, ensure_ascii=False, allow_nan=False), file=sys.stderr if error else sys.stdout)


def _prepare(args):
    record = Record(args.output, 'prepare')
    try:
        raw_prepared = record.input('prepared-input.json', args.input)
        raw_bindings = record.input('bindings.json', args.bindings)
        raw_geometry = record.input('geometry-input.json', args.geometry) if args.geometry else None
        prepared, bindings = _load_json(raw_prepared), _load_json(raw_bindings)
        plan = compile_plan(prepared, bindings)
        blockers = list(plan['blockers'])
        exchange = None
        if raw_geometry is not None:
            geometry = _load_json(raw_geometry)
            if not isinstance(geometry, dict) or geometry.get('case_id') != prepared.get('case_id') or geometry.get('model_state') != prepared.get('assessed_state'):
                blockers.append(dict(code='geometry.case_mismatch', key='case_id/model_state',
                                     message='Prepared fields and geometry must identify the same source case and assessed state.'))
            # Validate geometry even for a blocked UI plan, but do not publish
            # any import XML or executable plan until every preflight passes.
            exchange = export_gbxml(geometry)
        ready = not blockers
        preflight = dict(schema_version='rebuild.deksoft.cli-preflight/v1',
            status='prepared' if ready else 'blocked', stage='prepared', blockers=blockers,
            source_case_id=plan['case_id'], target_case_id=plan['target_case_id'],
            assessed_state=plan['assessed_state'], plan_sha256=plan['plan_sha256'],
            expected_counts=plan['expected_counts'], geometry_supplied=raw_geometry is not None,
            executable_plan_created=ready, xml_created=ready and exchange is not None,
            live_vendor_verified=False, normative_parity_verified=False, can_issue=False)
        record.json('preflight.json', preflight)
        if ready:
            record.json('plan.json', plan)
            if exchange is not None:
                record.write('import.xml', exchange['xml'])
                record.json('geometry-transfer.json', exchange['manifest'])
        record.finish(preflight['status'], scope='Prepared data and interchange only; no vendor access or saved-state verification.',
                      executable_plan_created=ready, geometry_supplied=raw_geometry is not None)
        _print(dict(status=preflight['status'], output_dir=str(record.path.resolve()),
                    blockers=blockers, live_vendor_verified=False, can_issue=False))
        return 0 if ready else 2
    except (CliError, ContractError, GeometryInputError, ValueError, TypeError) as exc:
        receipt = dict(status='blocked', stage='prepared', blockers=[_problem(exc)],
                       executable_plan_created=False, xml_created=False,
                       live_vendor_verified=False, normative_parity_verified=False, can_issue=False)
        record.json('preflight.json', receipt)
        record.finish('blocked', scope='Input parsing/validation failed; no executable plan or import XML was published.')
        _print(dict(status='blocked', output_dir=str(record.path.resolve()), blockers=receipt['blockers']), error=True)
        return 2


def _verify(args):
    record = Record(args.output, 'verify')
    try:
        plan = _load_json(record.input('plan-input.json', args.plan))
        capture = _load_json(record.input('capture-input.json', args.capture))
        result = compare_readback(plan, capture)
    except (CliError, ContractError, ValueError, TypeError, KeyError) as exc:
        result = dict(status='blocked', stage='prepared', blockers=[_problem(exc)],
                      live_vendor_verified=False, normative_parity_verified=False, can_issue=False)
    record.json('verification.json', result)
    record.finish(result['status'], scope='Consistency of caller-supplied saved/reopened readback only; evidence authenticity is not established.',
                  persistence_consistency_verified=result['status'] == 'verified')
    _print(dict(status=result['status'], output_dir=str(record.path.resolve()),
                blockers=result.get('blockers', []), normative_parity_verified=False, can_issue=False))
    return 0 if result['status'] == 'verified' else 2


def _verify_geometry(args):
    record = Record(args.output, 'verify-geometry') if args.output else None
    try:
        raw_geometry = record.input('geometry-input.json', args.geometry) if record else _read(args.geometry)
        raw_xml = record.input('interchange-input.xml', args.xml) if record else _read(args.xml)
        result = compare_gbxml(_load_json(raw_geometry), raw_xml)
        result = dict(status='verified' if result['matches'] else 'blocked', **result,
                      vendor_import_verified=False, normative_parity_verified=False, can_issue=False)
    except (CliError, ContractError, GeometryInputError, ValueError, TypeError, KeyError) as exc:
        result = dict(status='blocked', matches=False, blockers=[_problem(exc)],
                      vendor_import_verified=False, normative_parity_verified=False, can_issue=False)
    if record:
        record.json('geometry-verification.json', result)
        record.finish(result['status'], scope='Interchange quantities only; no vendor import, saved-state or calculation verification.')
    _print(result)
    return 0 if result['status'] == 'verified' else 2


def _schema(args):
    schemas = dict(schema_version='rebuild.deksoft.cli-schemas/v1',
        PreparedCase=PreparedCase.model_json_schema(), BindingRegistry=BindingRegistry.model_json_schema(),
        Capture=Capture.model_json_schema(), WorkflowCoverage=coverage_schema())
    if args.output:
        record = Record(args.output, 'schema')
        record.json('schemas.json', schemas)
        record.finish('written', scope='JSON schemas only; no building or vendor action.')
        _print(dict(status='written', output_dir=str(record.path.resolve())))
    else:
        _print(schemas)
    return 0


def _verify_coverage(args):
    record = Record(args.output, 'verify-coverage')
    try:
        manifest = _load_json(record.input('coverage-input.json', args.manifest))
        prepared = _load_json(record.input('prepared-input.json', args.input))
        plan = _load_json(record.input('plan-input.json', args.plan))
        capture = _load_json(record.input('capture-input.json', args.capture))
        # Always derive the field comparison from raw inputs, never from a
        # caller-supplied status=verified receipt.
        result = evaluate_coverage(manifest, prepared, plan, capture)
    except (CliError, ContractError, CoverageError, ValueError, TypeError, KeyError) as exc:
        result = dict(status='blocked', input_coverage_complete=False,
            global_blockers=[_problem(exc)], normative_parity_verified=False,
            whole_penb_verified=False, can_issue=False)
    record.json('coverage-verification.json', result)
    complete = result.get('input_coverage_complete') is True
    record.finish(result['status'],
        scope='Declared section coverage and raw saved/reopened input consistency; no evidence authentication or PENB calculation.',
        input_coverage_complete=complete)
    _print(dict(status=result['status'], output_dir=str(record.path.resolve()),
        input_coverage_complete=complete,
        global_blockers=result.get('global_blockers', []),
        normative_parity_verified=False, whole_penb_verified=False, can_issue=False))
    return 0 if complete else 2


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest='command', required=True)
    schema = commands.add_parser('schema', help='Print prepared/binding/readback JSON schemas; optional fresh-directory record.')
    schema.add_argument('--output')
    schema.set_defaults(handler=_schema)
    prepare = commands.add_parser('prepare', help='Validate and freeze prepared inputs; never operates DEKSOFT.')
    prepare.add_argument('--input', required=True)
    prepare.add_argument('--bindings', required=True)
    prepare.add_argument('--geometry')
    prepare.add_argument('--output', required=True)
    prepare.set_defaults(handler=_prepare)
    verify = commands.add_parser('verify', help='Check supplied saved/reopened input capture against a frozen plan.')
    verify.add_argument('--plan', required=True)
    verify.add_argument('--capture', required=True)
    verify.add_argument('--output', required=True)
    verify.set_defaults(handler=_verify)
    geometry = commands.add_parser('verify-geometry', help='Compare prepared quantities with an XML file; no vendor access.')
    geometry.add_argument('--geometry', required=True)
    geometry.add_argument('--xml', required=True)
    geometry.add_argument('--output')
    geometry.set_defaults(handler=_verify_geometry)
    coverage = commands.add_parser('verify-coverage', help='Require explicit section coverage; a partial field pilot cannot close a whole building.')
    coverage.add_argument('--manifest', required=True)
    coverage.add_argument('--input', required=True)
    coverage.add_argument('--plan', required=True)
    coverage.add_argument('--capture', required=True)
    coverage.add_argument('--output', required=True)
    coverage.set_defaults(handler=_verify_coverage)
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return args.handler(args)
    except (CliError, OSError) as exc:
        _print(dict(status='error', message=str(exc), can_issue=False), error=True)
        return 2
