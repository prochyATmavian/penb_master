"""Reproduce captured ISO reporting evidence; never run or approve a solver.

Usage: python scripts/validate_penb_iso_reporting.py --report REPORT.json
       --manifest MANIFEST.json --output NEW_REPORT.json
The runtime/source root is fixed by this script's installation directory.
A successful exit certifies only the checked read-only reporting evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import penb_iso_reporting_adjudication as reporting


PHYSICS_MODULES = ('backend.penb_hourly', 'backend.epb_arithmetic',
    'backend.penb_hourly_trace', 'backend.epb_building')


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--report', required=True, type=Path,
        help='Existing JSON/gzip six-case report or hourly_verification_suite object.')
    result.add_argument('--manifest', required=True, type=Path,
        help='Existing captured native-row/source manifest; no execution is started.')
    result.add_argument('--output', required=True, type=Path,
        help='A new JSON file; existing files and symlinks are never overwritten.')
    return result


def main(argv=None):
    arguments = parser()
    args = arguments.parse_args(argv)
    if args.output.exists() or args.output.is_symlink():
        arguments.error('Output must be a new file; refusing to overwrite ' + str(args.output))
    if not args.output.parent.is_dir():
        arguments.error('Output parent directory must already exist.')
    try:
        original = reporting.read_json(args.report)
        manifest = reporting.read_json(args.manifest)
        if not isinstance(original, dict) or not isinstance(manifest, dict):
            raise ValueError('Report and manifest must be JSON objects.')
        suite = original.get('hourly_verification_suite', original)
        if not isinstance(suite, dict):
            raise ValueError('hourly_verification_suite must be a JSON object.')
        result = reporting.evaluate(suite, manifest, root=ROOT)
        result['whole_method_accepted'] = False
        result['utility'] = dict(
            schema='rebuild.current-ISO-reporting-readonly-CLI/v1',
            source_module=reporting.__name__, source_module_sha256=hashlib.sha256(
                Path(reporting.__file__).read_bytes()).hexdigest(),
            report_sha256=hashlib.sha256(args.report.read_bytes()).hexdigest(),
            manifest_sha256=hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
            native_solver_called=False,
            physics_modules_imported=[name for name in PHYSICS_MODULES if name in sys.modules],
            success_is_reporting_integrity_only=True,
            input_files_modified=False, original_target_comparisons_reclassified=False,
            runtime_root_is_fixed_to_scripts_parent=True)
        # Exclusive creation remains atomic even if another process creates
        # the selected path after the earlier existence check.
        with args.output.open('x', encoding='utf-8') as output:
            json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write('\n')
    except (OSError, ValueError, KeyError, TypeError) as error:
        arguments.error(str(error))
    return 0 if (result.get('mandatory_execution_reporting_verified') is True
        and result.get('complete_readonly_evidence_integrity_verified') is True) else 1


if __name__ == '__main__':
    raise SystemExit(main())
