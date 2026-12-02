"""HTTP contract tests only: these fake results are not normative evidence."""
from copy import deepcopy
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import warnings
from urllib.parse import urlsplit
import zipfile

from scripts import validate_penb_active_intake_e2e as harness


IMPLEMENTATION = 'a' * 64
OLD_PROJECT = 'old-project-uuid'
OLD_ASSET = 'old-source-uuid'
ROLES = ['actual', 'classification', 'requirement']


def zipped(files, implementation=IMPLEMENTATION):
    files = dict(files)
    manifest = dict(implementation_sha256=implementation,
                    files={k: harness.sha(v) for k, v in files.items()}, can_issue=False)
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as archive:
        for key, value in files.items():
            archive.writestr(key, value)
        archive.writestr('manifest.json', harness.canonical(manifest))
    return out.getvalue(), manifest


def fixture(folder):
    original = b'Prepared synthetic building, not a real property.\n'
    new = b'{"synthetic_active_source":true,"values_are_test_doubles":true}\n'
    rows = [dict(key=k, status='documented', value={'number': 21.5}, basis='document',
                 source_refs=[dict(asset_id=OLD_ASSET, page=1)], source_note='Prepared source.',
                 uncertainty='Synthetic fixture only.', next_action='Independent review needed.', availability='available')
            for k in harness.KEYS]
    project = dict(id=OLD_PROJECT, name='SYNTHETIC HTTP CONTRACT TEST', revision=8,
                   approved_revision=None, rooms=[dict(id='Z1', height=2.7)],
                   evidence=[dict(id=OLD_ASSET, filename='original.txt', sha256=harness.sha(original), bytes=len(original))],
                   source_data=dict(facts=[dict(id='baseline_fact', source_hashes={OLD_ASSET: harness.sha(original)})],
                                    model_context=dict(source_hashes={OLD_ASSET: harness.sha(original)})),
                   penb=dict(engine='custom', inputs=rows))
    source_index = dict(files=[dict(project_id=OLD_PROJECT, asset_id=OLD_ASSET, filename='original.txt',
                                    archive_member='source-0000.bin', sha256=harness.sha(original), bytes=len(original))])
    pipeline_request = dict(revision=8, configuration=None, legal_scope=dict(building_id=OLD_PROJECT), active_systems=None)
    data, _ = zipped({'project.json': harness.canonical(project),
                       'pipeline-request.json': harness.canonical(pipeline_request),
                       'source-index.json': harness.canonical(source_index), 'source-0000.bin': original})
    (folder / 'baseline.zip').write_bytes(data)
    (folder / 'active.json').write_bytes(new)
    sidecars = dict(heating=dict(chp={r: dict(role=r, system_id='CHP-test', nominal_heat_kw=60,
                                            physical_input_sha256='1' * 64, services_sha256='2' * 64) for r in ROLES},
                                chp_national={r: dict(assessment_role=r) for r in ROLES}),
                    ventilation=dict(ahu={r: dict(role=r, system_id='AHU-test', zones=[],
                                                physical_input_sha256='1' * 64, services_sha256='2' * 64) for r in ROLES},
                                     coil_supplies={r: [] for r in ROLES}))
    contract = dict(version=harness.VERSION, case_id='synthetic-test', synthetic=True,
                    baseline_archive=dict(path='baseline.zip', sha256=harness.sha(data)),
                    sources=[dict(alias='active', path='active.json', sha256=harness.sha(new),
                                  upload_filename='active-source.txt', groups=['heating', 'ventilation'])],
                    pipeline_systems_by_group=sidecars, required_active=dict(ahu_roles=ROLES, chp_roles=ROLES),
                    expected_cases=['actual', 'reference', 'reference_requirement'], expected_implementation_sha256=IMPLEMENTATION)
    path = folder / 'contract.json'
    path.write_bytes(harness.canonical(contract))
    return path, contract


class FakeAPI:
    """Deterministic public API double, never an alternate backend solver."""
    def __init__(self, problem=None, mutate_on_schema=None):
        self.problem = problem
        self.mutate_on_schema = mutate_on_schema
        self.calls = []
        self.doc = None
        self.uploads = []
        self.published = {}
        self.job = None

    def response(self, url, value, status=200, binary=False):
        return harness.Response(status, value if binary else harness.canonical(value), {}, url)

    def bindings(self):
        return dict(source_bindings=[dict(group=r['key'], path='/penb/inputs/%s/value/pipeline_systems' % i,
                                         payload_sha256=harness.sha(harness.canonical(r['value']['pipeline_systems'])),
                                         source_refs=r['source_refs'])
                                    for i, r in enumerate(self.doc['penb']['inputs'])
                                    if isinstance(r.get('value'), dict) and 'pipeline_systems' in r['value']])

    def finish(self, body):
        prefix = '/api/projects/new-project/penb/pipeline/files/job1/'
        pdf = b'%PDF-1.7\nFAKE PDF FOR CONTRACT TESTS ONLY\n%%EOF\n'
        readiness = dict(can_generate_complete_unsigned_penb=True, blockers=[],
                         method_review=dict(can_generate_complete_unsigned_penb=True,
                                            used_method_chain_and_document_complete=True, blockers=[]),
                         document_contract=dict(current_template_verified=True), rendered_current_template_verified=True,
                         current_template_pdf_sha256=harness.sha(pdf))
        if self.problem == 'pipeline_gate':
            readiness['method_review']['used_method_chain_and_document_complete'] = False
        design = dict(method=harness.METHOD)
        for row in self.doc['penb']['inputs']:
            design.update(row.get('value', {}).get('pipeline_systems', {}))
        cases = {}
        for role, case in zip(ROLES, ['actual', 'reference', 'reference_requirement']):
            cases[case] = dict(systems=dict(active_systems_design=design,
                                           active_systems_source_ports=dict(role=role, design_sha256=harness.sha(harness.canonical(design)),
                                                                           physical_input_sha256='e' * 64, services_sha256='f' * 64,
                                                                           active_AHU=dict(all_requested_states_met=True,
                                                                               source_profile_sha256=harness.sha(harness.canonical(design['ahu'][role])))),
                                           CHP_annual_physical=dict(role=role, system_id='CHP-test', physical_input_sha256='e' * 64,
                                                                    services_sha256='f' * 64, audit=dict(intervals=8760)),
                                           CHP_national_accounting=dict(role=role, policy_sha256=harness.sha(harness.canonical(design['chp_national'][role])))))
        if self.problem == 'consumed_source_dropped':
            cases['actual']['systems']['active_systems_source_ports']['design_sha256'] = 'b' * 64
        names = ['penb.pdf', 'calculation-annex.pdf', 'result.json', 'pipeline-readiness.json', 'protocol-data.json', 'replay.zip', 'manifest.json']
        result = dict(project_id=self.doc['id'], revision=self.doc['revision'], implementation_sha256=IMPLEMENTATION,
                      preview_sha256=body['preview_sha256'], pipeline_readiness=readiness, cases=cases,
                      evidence_workflow=dict(active_systems_intake=self.bindings()), can_issue=False,
                      files={n: prefix + n for n in names})
        if self.problem == 'malicious_file':
            result['files']['penb.pdf'] = 'https://example.org/stolen.pdf'
        source_rows, source_bytes = [], {}
        for i, (asset, content) in enumerate(self.uploads):
            member = 'source-%04d.bin' % i
            source_rows.append(dict(project_id=self.doc['id'], asset_id=asset['id'], filename=asset['filename'],
                                    sha256=asset['sha256'], bytes=asset['bytes'], archive_member=member))
            source_bytes[member] = content
        files = dict(source_bytes)
        files.update({'project.json': harness.canonical(self.doc), 'pipeline-request.json': harness.canonical(body),
                      'source-index.json': harness.canonical(dict(files=source_rows)),
                      'penb.pdf': pdf, 'calculation-annex.pdf': pdf, 'protocol-data.json': b'{}',
                      'pipeline-readiness.json': harness.canonical(readiness), 'result.json': harness.canonical(result)})
        for case in cases:
            for suffix in ('-systems.csv.gz', '-zones.csv.gz', '-physical-input.json.gz'):
                files[case + suffix] = b'FAKE archive payload; replay is explicitly injected.'
        bundle, manifest = zipped(files)
        self.published = {name: files[name] for name in names if name not in {'replay.zip', 'manifest.json'}}
        self.published.update({'replay.zip': bundle, 'manifest.json': harness.canonical(manifest)})
        if self.problem == 'bad_zip':
            self.published['replay.zip'] = b'not a zip'
        self.job = dict(id='job1', kind='penb-pipeline', project_id=self.doc['id'], revision=self.doc['revision'],
                        status='complete', result=result)

    def request(self, method, url, *, json_body=None, files=None):
        path = urlsplit(url).path
        self.calls.append((method, path, deepcopy(json_body), files))
        if path == '/api/penb/pipeline/schema':
            if self.mutate_on_schema:
                self.mutate_on_schema()
            return self.response(url, dict(request={}, run={}))
        if path == '/api/projects' and method == 'POST':
            self.doc = dict(id='new-project', revision=0, name=json_body['name'], rooms=[], evidence=[], penb={}, approved_revision=None)
        elif path.endswith('/assets'):
            _, name, content, _ = files[0]
            asset = dict(id='new-source-%s' % len(self.uploads), filename=name, bytes=len(content), sha256=harness.sha(content))
            self.doc['evidence'].append(asset)
            self.uploads.append((asset, content))
            self.doc['revision'] += 1
            if self.problem == 'missing_asset':
                self.doc['evidence'] = []
        elif method == 'PUT':
            self.doc = deepcopy(json_body)
            self.doc['revision'] += 1
            if self.problem == 'bad_state':
                self.doc['approved_revision'] = 3
            if self.problem == 'dropped_geometry_source_ledger':
                self.doc.pop('source_data')
        elif path == '/api/projects/new-project' and method == 'GET':
            pass
        elif path.endswith('/pipeline/prepare-active-inputs'):
            rows = deepcopy(json_body['inputs'])
            changes = []
            for row in rows:
                payload = (row.get('value') or {}).get('pipeline_systems', {})
                for kind in ('ahu', 'chp'):
                    for role, profile in payload.get(kind, {}).items():
                        before = deepcopy(profile)
                        profile.update(physical_input_sha256='e' * 64, services_sha256='f' * 64)
                        changes.append(dict(group=row['key'], subsystem=kind, role=role,
                                            old_physical_input_sha256=before['physical_input_sha256'],
                                            new_physical_input_sha256=profile['physical_input_sha256'],
                                            old_services_sha256=before['services_sha256'], new_services_sha256=profile['services_sha256'],
                                            original_design_sha256=harness.sha(harness.canonical(before)),
                                            prepared_design_sha256=harness.sha(harness.canonical(profile))))
            preparation = dict(project_id=self.doc['id'], expected_revision=self.doc['revision'],
                               expected_stored_revision=self.doc['revision'] + 1,
                               project_saved=False, annual_calculation_performed=False,
                               calculation_methods_accepted=False, can_issue=False,
                               numeric_equipment_schedules_and_source_operands_unchanged=True,
                               source_design_changes=changes,
                               configuration=dict(revision=self.doc['revision'], engine='custom', goal_enabled=True, inputs=rows))
            if self.problem == 'prepared_operand_changed':
                next(r for r in rows if r['key'] == 'heating')['value']['pipeline_systems']['chp']['actual']['nominal_heat_kw'] = 61
            if self.problem == 'prepare_writes_project':
                self.doc['revision'] += 1
            return self.response(url, preparation)
        elif path.endswith('/penb/inputs'):
            self.doc['penb'] = deepcopy(json_body)
            self.doc['penb']['inputs'].sort(key=lambda r: r['key'])
            self.doc['revision'] += 1
            if self.problem == 'dropped_source_fields':
                next(r for r in self.doc['penb']['inputs'] if r['key'] == 'heating')['value'].pop('pipeline_systems')
        elif path.endswith('/pipeline/preview'):
            require_body = json_body
            assert require_body['configuration'] is None and 'active_systems' not in require_body
            preview = dict(project_id=self.doc['id'], revision=self.doc['revision'], implementation_sha256=IMPLEMENTATION,
                           preview_sha256='c' * 64, ready_to_calculate=self.problem != 'blocked_preview',
                           operand_source_binding_verified=True, legal_binding=dict(assessment_binding_verified=True),
                           blockers=[dict(reason='Fake blocked method')] if self.problem == 'blocked_preview' else [],
                           evidence_workflow=dict(active_systems_intake=self.bindings()))
            if self.problem == 'implementation_hash':
                preview['implementation_sha256'] = 'd' * 64
            return self.response(url, preview)
        elif path.endswith('/pipeline/run'):
            if self.problem == 'http_422':
                return self.response(url, dict(detail='Explicit fake source validation error'), status=422)
            self.finish(json_body)
            if self.problem == 'failed_job':
                self.job.update(status='failed', error='Annual CHP capacity left unserved heat without backup')
            pending = deepcopy(self.job)
            pending.update(status='queued', result=None)
            if self.problem == 'wrong_job':
                pending['project_id'] = 'another-project'
            return self.response(url, pending)
        elif path == '/api/jobs/job1':
            return self.response(url, self.job)
        elif '/pipeline/files/' in path:
            return self.response(url, self.published[path.rsplit('/', 1)[1]], binary=True)
        else:
            raise AssertionError('Undocumented API call ' + method + ' ' + path)
        return self.response(url, deepcopy(self.doc))


def fake_replay(path, timeout):
    _, files = harness.read_archive(path.read_bytes())
    cases = list(harness.decode(files['result.json'])['cases'])
    return dict(archive_sha256=harness.sha(path.read_bytes()), cases=cases, case_hours_checked=8760 * len(cases),
                scalar_values_checked=300000, all_compact_results_equal=True, current_case_readiness_equal=True,
                original_source_bytes_restored=True, source_to_configuration_repeated=True, source_to_compile_repeated=True,
                can_generate_complete_unsigned_penb=True, can_issue=False)


class ActiveIntakeHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.path, self.contract = fixture(self.folder)

    def run_case(self, problem=None, **kwargs):
        api = FakeAPI(problem)
        result = harness.run_contract(self.path, self.folder / ('out-' + str(problem)), transport=api,
                                      replay_runner=fake_replay, poll_interval=0, **kwargs)
        return result, api

    def test_normal_new_project_sources_to_unsigned_pdf_and_fresh_replay(self):
        result, api = self.run_case()
        self.assertEqual(result['status'], 'test_passed', result)
        self.assertTrue(result['contract_checks_passed'])
        self.assertFalse(result['e2e_complete'])
        self.assertFalse(result['vendor_parity_verified'])
        self.assertEqual(result['case_hours_checked'], 26280)
        self.assertEqual(api.uploads[1][0]['filename'], 'active-source.txt')
        self.assertEqual(api.uploads[1][1], (self.folder / 'active.json').read_bytes())
        geometry = next(body for method, _, body, _ in api.calls if method == 'PUT')
        self.assertEqual(geometry['source_data']['facts'][0]['source_hashes'], {'new-source-0': harness.sha(api.uploads[0][1])})
        self.assertEqual(geometry['source_data']['model_context']['source_hashes'], {'new-source-0': harness.sha(api.uploads[0][1])})
        heating = next(r for r in api.doc['penb']['inputs'] if r['key'] == 'heating')
        self.assertEqual(heating['value']['number'], 21.5)
        self.assertTrue((self.folder / 'out-None' / 'frozen' / 'baseline-replay.zip').is_file())

    def test_complete_id_mapping_never_changes_numeric_operands_or_substrings(self):
        value = {OLD_ASSET: {'operand': 15.5, 'locator': 'prefix/' + OLD_ASSET, 'id': OLD_ASSET}}
        remapped = harness.exact_remap(value, {OLD_ASSET: 'new'})
        self.assertEqual(remapped, {'new': {'operand': 15.5, 'locator': 'prefix/' + OLD_ASSET, 'id': 'new'}})

    def test_altered_source_before_first_post_rejects_all_mutations(self):
        api = FakeAPI(mutate_on_schema=lambda: (self.folder / 'active.json').write_bytes(b'changed'))
        result = harness.run_contract(self.path, self.folder / 'changed', transport=api, replay_runner=fake_replay)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('changed before first POST', result['error'])
        self.assertTrue(all(method == 'GET' for method, _, _, _ in api.calls))

    def test_missing_source_and_hash_mismatch_fail_before_http(self):
        for problem in ('missing', 'hash'):
            with self.subTest(problem=problem):
                source = self.folder / 'active.json'
                if problem == 'missing':
                    source.unlink()
                else:
                    source.write_bytes(b'wrong SHA256')
                result, api = self.run_case(problem)
                self.assertEqual(result['status'], 'failed')
                self.assertEqual(api.calls, [])

    def test_http_state_and_output_failures_are_not_promoted(self):
        for problem in ('missing_asset', 'bad_state', 'dropped_geometry_source_ledger', 'dropped_source_fields', 'implementation_hash',
                        'wrong_job', 'malicious_file', 'bad_zip', 'pipeline_gate', 'consumed_source_dropped',
                        'http_422', 'failed_job', 'prepared_operand_changed', 'prepare_writes_project'):
            with self.subTest(problem=problem):
                result, api = self.run_case(problem)
                self.assertEqual(result['status'], 'failed', result)
                self.assertFalse(result['e2e_complete'])
                if problem == 'implementation_hash':
                    self.assertFalse(any(path.endswith('/pipeline/run') for _, path, _, _ in api.calls))
                self.assertFalse(any(urlsplit(path).netloc == 'example.org' for _, path, _, _ in api.calls))
                receipt = harness.decode((self.folder / ('out-' + problem) / 'receipt.json').read_bytes())
                self.assertEqual(receipt['status'], 'failed')

    def test_only_explicit_extraction_records_are_merged_and_id_mapped(self):
        digest = self.contract['sources'][0]['sha256']
        fact = dict(id='active_power', subject='Explicit authored test source', property='nominal_heat_kw',
                    status='documented', value=60, unit='kW', state='existing',
                    source_refs=[dict(asset_id='@source:active', page=1, locator='authored capacity', method='text')],
                    element_ids=[], targets=['/penb/inputs/7/value/pipeline_systems/chp/actual/nominal_heat_kw'],
                    scope='whole_building', disposition='use', note='Explicit fictional extraction, no real building claim.',
                    source_hashes={'@source:active': digest})
        page = dict(asset_id='@source:active', page=1, status='extracted', method='text',
                    note='Explicit fictional page extraction supplied by test author.', fact_ids=['active_power'], sha256=digest)
        self.contract['source_data_additions'] = dict(facts=[fact], pages=[page])
        self.path.write_bytes(harness.canonical(self.contract))
        result, api = self.run_case('explicit-ledger')
        self.assertEqual(result['status'], 'test_passed', result)
        ledger = api.doc['source_data']
        stored = next(f for f in ledger['facts'] if f.get('id') == 'active_power')
        self.assertEqual(stored['source_hashes'], {'new-source-1': digest})
        self.assertEqual(stored['source_refs'][0]['asset_id'], 'new-source-1')
        self.assertEqual(stored['value'], 60)
        self.assertEqual(ledger['pages'][0]['status'], 'extracted')

    def test_prepare_only_records_blocked_preview_and_never_runs(self):
        result, api = self.run_case('blocked_preview', prepare_only=True)
        self.assertEqual(result['status'], 'blocked_preview', result)
        self.assertFalse(result['e2e_complete'])
        self.assertFalse(any(path.endswith('/pipeline/run') for _, path, _, _ in api.calls))

    def test_full_run_cannot_accept_blocked_preview(self):
        result, api = self.run_case('blocked_preview')
        self.assertEqual(result['status'], 'failed')
        self.assertFalse(any(path.endswith('/pipeline/run') for _, path, _, _ in api.calls))

    def test_bad_replay_compile_flag_is_failure(self):
        def bad_replay(path, timeout):
            return dict(fake_replay(path, timeout), source_to_compile_repeated=False)
        result = harness.run_contract(self.path, self.folder / 'bad-replay', transport=FakeAPI(), replay_runner=bad_replay, poll_interval=0)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('Fresh replay did not repeat', result['error'])

    def test_manifest_tamper_duplicate_and_path_traversal_rejected(self):
        source = (self.folder / 'baseline.zip').read_bytes()
        _, files = harness.read_archive(source)
        files['project.json'] += b' '
        tampered, _ = zipped(files)
        with zipfile.ZipFile(io.BytesIO(tampered)) as archive:
            manifest = harness.decode(archive.read('manifest.json'))
        manifest['files']['project.json'] = '0' * 64
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w') as archive:
            for name, content in files.items():
                archive.writestr(name, content)
            archive.writestr('manifest.json', harness.canonical(manifest))
        with self.assertRaisesRegex(ValueError, 'hash differs'):
            harness.read_archive(out.getvalue())
        for name in ('../outside', 'source-0000.bin'):
            out = io.BytesIO(source)
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', UserWarning)
                with zipfile.ZipFile(out, 'a') as archive:
                    archive.writestr(name, b'evil')
            with self.assertRaises(ValueError):
                harness.read_archive(out.getvalue())

    def test_external_api_and_reused_output_directory_rejected(self):
        api = FakeAPI()
        result = harness.run_contract(self.path, self.folder / 'external', api_base='https://example.org', transport=api)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(api.calls, [])
        with self.assertRaises(FileExistsError):
            harness.run_contract(self.path, self.folder / 'external', transport=api)

    def test_expected_final_revision_is_explicit_and_checked_before_preview(self):
        for expected, successful in [(4, True), (5, False), (True, False), (0, False)]:
            with self.subTest(expected=expected):
                contract = dict(self.contract, expected_final_revision=expected)
                self.path.write_bytes(harness.canonical(contract))
                api = FakeAPI()
                result = harness.run_contract(self.path, self.folder / ('revision-' + str(expected)),
                                              transport=api, replay_runner=fake_replay, poll_interval=0)
                self.assertEqual(result['status'] == 'test_passed', successful, result)
                if not successful:
                    self.assertFalse(any(path.endswith('/pipeline/preview') for _, path, _, _ in api.calls))


class RealTypedRevisionOriginTests(unittest.TestCase):
    """Use the real prepared intake and compiler, never a fake typed design.

    Only the SQLite/evidence root is replaced by a temporary folder. No annual
    solver, production store, live HTTP server, or native vendor is involved.
    The frozen revision-6 designs must NOT be accepted as revision-9 designs.
    The loaded-process fingerprint alone is pinned against concurrent edits;
    compile, source/origin validation, and readiness are never replaced.
    """
    def test_real_public_preflight_rejects_stale_origin_with_loaded_fingerprint(self):
        self._exercise_real_public_preflight(prepare_active=False)

    def test_real_public_preflight_accepts_prepared_origin_with_loaded_fingerprint(self):
        self._exercise_real_public_preflight(prepare_active=True)

    def _exercise_real_public_preflight(self, *, prepare_active):
        from fastapi.testclient import TestClient
        from backend import store, penb_pipeline, penb_active_systems
        from backend import penb_project_adapter, penb_workflow, epb_building, penb_systems
        from backend.penb_assessment_models import Assessment
        from backend.app import app

        path = harness.ROOT / 'artifacts/penb-active-systems-2026-10-28/intake-e2e/joint-prepared004/intake-contract-draft.json'
        self.assertTrue(path.is_file(), 'The real authored joint-prepared004 extraction fixture is required.')
        contract = harness.decode(path.read_bytes())
        contract['prepare_active_inputs'] = prepare_active
        self.assertEqual(len(contract['source_data_additions']['pages']), 4)
        baseline_bytes = Path(contract['baseline_archive']['path']).read_bytes()
        self.assertEqual(harness.sha(baseline_bytes), contract['baseline_archive']['sha256'])
        _, baseline_files = harness.read_archive(baseline_bytes)
        baseline_project = harness.decode(baseline_files['project.json'])
        self.assertEqual(baseline_project['revision'], 6)
        self.assertEqual(len(harness._read_sources(baseline_project, baseline_files)), 2)
        self.assertEqual(len(contract['sources']), 4)
        # Real typed validation, including all 8760 operands, before public API.
        typed = penb_active_systems.ActiveSystems.model_validate(dict(
            method=harness.METHOD, **contract['pipeline_systems_by_group']['heating'],
            **contract['pipeline_systems_by_group']['ventilation']))
        self.assertEqual(set(typed.ahu), set(ROLES))
        self.assertEqual(set(typed.chp), {'actual'})

        class RealPublicTransport:
            def __init__(self, client):
                self.client = client
                self.paths = []

            def request(self, method, url, *, json_body=None, files=None):
                path = urlsplit(url).path
                self.paths.append((method, path))
                if files is not None:
                    parts = [(field, (name, content, mime)) for field, name, content, mime in files]
                    response = self.client.request(method, path, files=parts, data={'role': 'document'})
                else:
                    response = self.client.request(method, path, json=json_body)
                return harness.Response(response.status_code, response.content, dict(response.headers), url)

        def forbidden_solver(*args, **kwargs):
            raise AssertionError('Prepared intake/compile/preview may not run an annual solver.')

        with tempfile.TemporaryDirectory() as raw:
            temporary = Path(raw)
            # Pin the real loaded process fingerprint for this preflight test:
            # parallel agents may edit on-disk sources while the test runs.
            # This does not approve a method or replace an origin/compiler;
            # neither test claims annual method/PDF acceptance or live E2E.
            implementation = dict(files=deepcopy(penb_pipeline.PROCESS_SOURCE_HASHES),
                                  runtime=penb_pipeline.penb_assessment.RUNTIME)
            implementation['sha256'] = penb_pipeline.digest(implementation)
            contract['expected_implementation_sha256'] = implementation['sha256']
            contract['expected_final_revision'] = 9
            contract_path = temporary / 'real-typed-contract.json'
            contract_path.write_bytes(harness.canonical(contract))
            production_root = store.DATA
            with patch.object(store, 'DATA', temporary / 'isolated-store'), \
                    patch.object(penb_pipeline, 'implementation', return_value=implementation), \
                    patch.object(epb_building, 'calculate', forbidden_solver), \
                    patch.object(penb_systems, 'calculate', forbidden_solver):
                store.init()
                # No application lifespan: do not create demo or meter threads,
                # interrupt jobs, or shut down the shared application executor.
                client = TestClient(app, base_url='http://127.0.0.1:8765')
                try:
                    transport = RealPublicTransport(client)
                    result = harness.run_contract(contract_path, temporary / 'out', prepare_only=True,
                                                  transport=transport)
                finally:
                    client.close()
                self.assertEqual(result['status'], 'prepared' if prepare_active else 'blocked_preview', result)
                self.assertEqual(result['revision'], 9)
                self.assertEqual(result['expected_final_revision'], 9)
                preview = harness.decode((temporary / 'out/preview.json').read_bytes())
                self.assertEqual(preview['ready_to_calculate'], prepare_active)
                self.assertTrue(preview['operand_source_binding_verified'],
                                dict(blockers=preview['blockers'], questions=preview['questions']))
                self.assertTrue(preview['legal_binding']['assessment_binding_verified'])
                if prepare_active:
                    self.assertEqual(preview['blockers'], [])
                    self.assertEqual(result['active_inputs_prepared_for_revision'], 9)
                else:
                    self.assertTrue(any(row['id'] == 'compile' and
                                        'original compiled role' in row['reason']
                                        for row in preview['blockers']), preview['blockers'])
                self.assertFalse(any(p.endswith('/pipeline/run') for _, p in transport.paths))
                self.assertEqual(sum(p.endswith('/penb/inputs') for _, p in transport.paths), 1)
                self.assertEqual(sum(p.endswith('/prepare-active-inputs') for _, p in transport.paths), int(prepare_active))
                document = store.get(result['project_id'])
                self.assertEqual(store.jobs(document.id), [])
                from backend import source_data
                source_review = source_data.assess(document)
                self.assertTrue(source_review['ready'], source_review['issues'])
                workflow, actual_design = penb_active_systems.workflow(document, penb_workflow.report(document))
                cfg = Assessment.model_validate(workflow['calculation']['configuration'])
                current = penb_project_adapter.compile_project(document, cfg)
                old_revision = document.model_copy(deep=True)
                old_revision.revision = 6
                prior = penb_project_adapter.compile_project(old_revision, cfg)
                from backend.penb_active_composition import physical_sha
                expected = current if prepare_active else prior
                self.assertEqual(physical_sha(expected['actual']), actual_design.ahu['actual'].physical_input_sha256)
                self.assertEqual(physical_sha(expected['actual']), actual_design.chp['actual'].physical_input_sha256)
                self.assertNotEqual(physical_sha(current['actual']), physical_sha(prior['actual']))
                from backend.penb_active_composition import validate_origin
                if prepare_active:
                    validate_origin(actual_design, cfg, current, 'actual', current['actual'])
                else:
                    with self.assertRaisesRegex(ValueError, 'original compiled role'):
                        validate_origin(actual_design, cfg, current, 'actual', current['actual'])
                self.assertEqual(harness.sha(harness.canonical(prior['services'])),
                                 harness.sha(harness.canonical(current['services'])))

                def changes(before, after, location=''):
                    if isinstance(before, dict) and isinstance(after, dict):
                        self.assertEqual(set(before), set(after), location)
                        return [entry for key in before for entry in changes(before[key], after[key], location + '/' + key)]
                    if isinstance(before, list) and isinstance(after, list):
                        self.assertEqual(len(before), len(after), location)
                        return [entry for i, (a, b) in enumerate(zip(before, after))
                                for entry in changes(a, b, location + '/' + str(i))]
                    return [] if before == after else [(location, before, after)]

                differences = changes(prior['actual'].model_dump(mode='json'), current['actual'].model_dump(mode='json'))
                self.assertTrue(differences)
                for location, before, after in differences:
                    self.assertTrue(location.endswith('/source_basis/locator'), (location, before, after))
                    self.assertEqual(after, before.replace('project revision 6', 'project revision 9'))
                    self.assertIn('project revision 6', before)
            self.assertEqual(store.DATA, production_root)


if __name__ == '__main__':
    unittest.main()
