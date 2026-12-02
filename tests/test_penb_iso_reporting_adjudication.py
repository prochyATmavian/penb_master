"""Portable release tests using captured data, never executing a solver.

Run with: python -I release-tests/test_penb_iso_reporting_adjudication.py
Released layout: backend/penb_iso_reporting_adjudication.py and scripts/...
The fixed captured-data tree may be in the runtime root or an ancestor of
this staging directory. It selects fixtures, never a substitute module path.
"""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

RUNTIME_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path('artifacts/penb-current-target-adjudication-2026-10-29/triage001')
DATA_ROOT = next(parent for parent in (RUNTIME_ROOT, *RUNTIME_ROOT.parents)
    if (parent / FIXTURE / 'native-witness001/manifest.json').is_file())
MODULE = Path('backend/penb_iso_reporting_adjudication.py')
CLI = Path('scripts/validate_penb_iso_reporting.py')
EXACT_REVIEWED_MODULE_SHA256 = '154320feb9339ac8ded7115768a7febba6d7f38702abf08b9e1326fb5b4385fe'
PRIMARY_BASE = Path('artifacts/penb-parity-2026-10-26/coordinator/dek-B0')
PRIMARY = ('cas-7-2-general.txt', 'cas-7-2-reporting.txt', 'cas-7-3-primary.txt',
    'cas-A10-primary.txt', 'cas-B10-primary.txt', 'cas-correction-516447.txt')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PortableReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='penb-reporting-unittest-')
        cls.root = Path(cls.temp.name)
        cls.manifest_relative = FIXTURE / 'native-witness001/manifest.json'
        cls.manifest = json.loads((DATA_ROOT / cls.manifest_relative).read_text())
        cls.report_relative = Path(cls.manifest['original_report'])
        cls.report = json.loads((DATA_ROOT / cls.report_relative).read_text())
        # A temporary filesystem fixture supplies the released directory
        # layout and immutable captured evidence. It is removed after tests;
        # it is not a package, deployment or newly calculated reference case.
        files = set(cls.manifest['source_raw_sha256'])
        files.update({str(cls.manifest_relative), str(cls.report_relative)})
        for row in cls.manifest['cases'].values():
            files.update(row[key] for key in ('native_result_file', 'ordered_rows_file', 'typed_input_file'))
        files.update(str(PRIMARY_BASE / name) for name in PRIMARY)
        cls.original_hashes = {}
        for relative in files:
            # The captured report attests to the engine frozen at execution.
            # Mixing it with today's sources should fail the verifier.
            source = ((DATA_ROOT / cls.manifest['snapshot_root'] / relative)
                      if relative.startswith('backend/') else DATA_ROOT / relative)
            target = cls.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            cls.original_hashes[relative] = (source, sha(source))
        for relative in (MODULE, CLI):
            target = cls.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(RUNTIME_ROOT / relative, target)
        assert sha(cls.root / MODULE) == EXACT_REVIEWED_MODULE_SHA256
        (cls.root / 'output').mkdir()
        (cls.root / 'unrelated-cwd').mkdir()

    @classmethod
    def tearDownClass(cls):
        # Copied evidence and all original project bytes must remain intact.
        assert all(sha(source) == value for source, value in cls.original_hashes.values())
        assert all(sha(cls.root / name) == value for name, (_, value) in cls.original_hashes.items())
        cls.temp.cleanup()

    def invoke(self, name, *, report=None, extra=()):
        target = self.root / 'output' / name
        result = subprocess.run([sys.executable, '-I', str(self.root / CLI),
            '--report', str(self.root / self.report_relative if report is None else report),
            '--manifest', str(self.root / self.manifest_relative),
            '--output', str(target), *extra], cwd=self.root / 'unrelated-cwd',
            capture_output=True, text=True, timeout=30)
        return result, target

    def test_exact_reviewed_module_is_imported_by_canonical_backend_name(self):
        code = "import sys;sys.path.insert(0,sys.argv[1]);from backend import penb_iso_reporting_adjudication as m;print(m.__name__);print(m.__file__)"
        result = subprocess.run([sys.executable, '-I', '-c', code, str(self.root)],
            cwd=self.root / 'unrelated-cwd', capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], 'backend.penb_iso_reporting_adjudication')
        self.assertEqual(Path(result.stdout.splitlines()[1]), self.root / MODULE)

    def test_CLI_preserves_all340_raw_comparisons_and315_failures_without_algorithm_acceptance(self):
        result, target = self.invoke('actual-evidence.json')
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(target.read_text())
        self.assertTrue(value['mandatory_execution_reporting_verified'])
        self.assertTrue(value['complete_readonly_evidence_integrity_verified'])
        ledger = value['optional_printed_target_comparison']
        self.assertEqual(ledger['comparisons'], 340)
        self.assertEqual(ledger['outside_printed_precision'], 315)
        expected = [dict(row, case=case['id']) for case in self.report['hourly_verification_suite']['cases'] for row in case['comparisons']]
        self.assertEqual(ledger['raw_ledger'], expected)
        for key in ('whole_method_accepted', 'whole_czech_method_verified',
                'alternative_algorithm_accepted', 'national_choices_verified', 'can_issue'):
            self.assertFalse(value[key])
        self.assertTrue(all(row['verified'] and row['locator'] for row in value['primary_sources']))
        self.assertTrue(value['utility']['success_is_reporting_integrity_only'])
        self.assertFalse(value['utility']['native_solver_called'])
        self.assertEqual(value['utility']['physics_modules_imported'], [])
        self.assertEqual(value['utility']['source_module'], 'backend.penb_iso_reporting_adjudication')
        self.assertEqual(value['utility']['source_module_sha256'], EXACT_REVIEWED_MODULE_SHA256)

    def test_CLI_rejects_historical_results_with_different_solver_source(self):
        solver = self.root / 'backend/penb_hourly.py'
        captured = solver.read_bytes()
        try:
            solver.write_bytes(captured + b'\n# Different revision\n')
            result, target = self.invoke('wrong-solver-revision.json')
            self.assertEqual(result.returncode, 1, result.stderr)
            reasons = json.loads(target.read_text())['reasons']
            self.assertIn('execution_source_missing_or_stale:backend/penb_hourly.py', reasons)
            self.assertIn('execution_hourly_core_identity_stale', reasons)
        finally:
            solver.write_bytes(captured)

    def test_CLI_rejects_wrong_energy_summary_but_preserves_diagnostic_output(self):
        report = deepcopy(self.report)
        report['hourly_verification_suite']['cases'][0]['monthly'][0]['heating_need_kwh'] += 1.
        path = self.root / 'changed-report.json'
        path.write_text(json.dumps(report))
        result, target = self.invoke('wrong-summary.json', report=path)
        self.assertEqual(result.returncode, 1, result.stderr)
        value = json.loads(target.read_text())
        self.assertFalse(value['mandatory_execution_reporting_verified'])
        self.assertTrue(any('reported_month_HC_not_from_hourly' in reason for reason in value['reasons']))
        self.assertFalse(value['whole_method_accepted'])

    def test_CLI_never_overwrites_a_previous_output(self):
        target = self.root / 'output/existing.json'
        target.write_text('immutable previous evidence\n')
        result, returned = self.invoke(target.name)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(returned.read_text(), 'immutable previous evidence\n')
        self.assertIn('refusing to overwrite', result.stderr)

    def test_CLI_refuses_report_as_output(self):
        source = self.root / self.report_relative
        before = sha(source)
        result = subprocess.run([sys.executable, '-I', str(self.root / CLI),
            '--report', str(source), '--manifest', str(self.root / self.manifest_relative),
            '--output', str(source)], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(sha(source), before)

    def test_CLI_has_no_root_module_or_approval_override_switch(self):
        for flag in ('--root', '--module', '--approve'):
            result, target = self.invoke('unrecognized-' + flag[2:] + '.json', extra=(flag, 'arbitrary'))
            self.assertEqual(result.returncode, 2)
            self.assertFalse(target.exists())
            self.assertIn('unrecognized arguments', result.stderr)

    def test_CLI_rejects_non_object_report_without_creating_output(self):
        path = self.root / 'non-object.json'
        path.write_text('[]')
        result, target = self.invoke('non-object-output.json', report=path)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(target.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
