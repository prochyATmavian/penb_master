"""Exercise prepared synthetic evidence -> public HTTP -> unsigned PENB -> replay.

This is an integrity/execution harness, not a normative solver or vendor-parity
test. All original bytes are frozen before HTTP; executable backend modules are
never imported. Only the fixed repository replay command may recalculate them.
Relative contract paths resolve against the contract's directory.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import io
import ipaddress
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib import error, parse, request
import uuid
import zipfile

VERSION = 'rebuild.penb.active-intake-e2e/v1'
ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 300 * 1024 * 1024
KEYS = ('identity purpose geometry reference_area zones opaque openings bridges '
        'boundaries shading climate profiles heating cooling ventilation humidity '
        'dhw lighting renewables alternatives').split()
INPUT_FIELDS = {'key', 'status', 'value', 'basis', 'source_refs', 'source_note',
                'uncertainty', 'next_action', 'availability'}
ROLES = {'actual', 'classification', 'requirement'}
METHOD = 'source-owned-active-systems-composition-v1'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf-8')


def _pairs(items):
    value = {}
    for key, item in items:
        if key in value:
            raise ValueError('Duplicate JSON key: ' + key)
        value[key] = item
    return value


def decode(data):
    return json.loads(data, object_pairs_hook=_pairs,
                      parse_constant=lambda x: (_ for _ in ()).throw(ValueError('Non-finite JSON ' + x)))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def hash_value(value, label):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value),
            label + ' must be a lowercase SHA256.')
    return value


def filename(name):
    require(isinstance(name, str) and name not in {'', '.', '..'} and
            not any(c in name for c in '/\\\x00\r\n"') and len(name) <= 240,
            'Unsafe flat filename.')
    return name


def exact_remap(value, replacements):
    """Map complete identifiers, including keyed source_hashes, never substrings."""
    if isinstance(value, str):
        return replacements.get(value, value)
    if isinstance(value, list):
        return [exact_remap(v, replacements) for v in value]
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            mapped = replacements.get(key, key)
            require(mapped not in result, 'Identifier mapping would collide.')
            result[mapped] = exact_remap(item, replacements)
        return result
    return value


def read_archive(data):
    """No extraction, duplicate names, extra members, or unverified source bytes."""
    require(len(data) <= MAX_BYTES, 'Archive exceeds the byte limit.')
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        names = [filename(p.filename) for p in entries]
        require(len(names) == len(set(names)), 'Duplicate ZIP members.')
        require(sum(p.file_size for p in entries) <= MAX_BYTES, 'Expanded archive exceeds the byte limit.')
        require(not any(p.flag_bits & 1 or p.is_dir() or (p.external_attr >> 16) & 0o170000 == 0o120000
                        for p in entries), 'Encrypted, directory, or symlink ZIP member.')
        manifest = decode(archive.read('manifest.json'))
        require(isinstance(manifest.get('files'), dict), 'Missing archive file manifest.')
        require(set(names) == set(manifest['files']) | {'manifest.json'}, 'Archive manifest inventory differs.')
        files = {}
        for name, expected in manifest['files'].items():
            filename(name)
            hash_value(expected, name)
            files[name] = archive.read(name)
            require(sha(files[name]) == expected, 'Archive hash differs: ' + name)
    for name in ('project.json', 'pipeline-request.json', 'source-index.json'):
        require(name in files, 'Missing baseline member: ' + name)
    return manifest, files


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes
    headers: dict
    url: str


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('HTTP redirects are forbidden.')


class HTTPTransport:
    """Unauthenticated loopback-only HTTP; no ambient proxy or redirect support."""
    def __init__(self, timeout=30):
        self.timeout = timeout
        self.opener = request.build_opener(request.ProxyHandler({}), _NoRedirect())

    def request(self, method, url, *, json_body=None, files=None):
        headers = {}
        body = None
        if files is not None:
            boundary = 'rebuild-' + uuid.uuid4().hex
            parts = []
            for field, name, content, mime in files:
                filename(name)
                parts.extend([('--' + boundary + '\r\n').encode(),
                              ('Content-Disposition: form-data; name="' + field + '"; filename="' + name + '"\r\n').encode(),
                              ('Content-Type: ' + mime + '\r\n\r\n').encode(), content, b'\r\n'])
            parts.extend([('--' + boundary + '\r\nContent-Disposition: form-data; name="role"\r\n\r\ndocument\r\n').encode(),
                          ('--' + boundary + '--\r\n').encode()])
            body = b''.join(parts)
            headers['Content-Type'] = 'multipart/form-data; boundary=' + boundary
        elif json_body is not None:
            body = canonical(json_body)
            headers['Content-Type'] = 'application/json'
        req = request.Request(url, data=body, method=method, headers=headers)
        try:
            response = self.opener.open(req, timeout=self.timeout)
        except error.HTTPError as exc:
            response = exc
        with response:
            payload = response.read(MAX_BYTES + 1)
            require(len(payload) <= MAX_BYTES, 'HTTP response exceeds the byte limit.')
            return Response(response.code, payload, dict(response.headers), response.geturl())


def safe_origin(api_base):
    parts = parse.urlsplit(api_base)
    require(parts.scheme == 'http' and not parts.username and not parts.password and
            parts.path in {'', '/'} and not parts.query and not parts.fragment,
            'API base must be a plain HTTP loopback origin.')
    host = parts.hostname or ''
    try:
        allowed = ipaddress.ip_address(host).is_loopback
    except ValueError:
        allowed = host.lower() == 'localhost'
    require(allowed and parts.port is not None, 'API must use an explicit loopback port.')
    return parts.scheme + '://' + parts.netloc


def _normal_input(row):
    require(isinstance(row, dict) and row.get('key') in KEYS, 'Invalid PENB input record.')
    result = {k: deepcopy(v) for k, v in row.items() if k in INPUT_FIELDS}
    for key, value in {'value': None, 'basis': 'unknown', 'source_refs': [],
                       'source_note': '', 'availability': 'unknown'}.items():
        result.setdefault(key, deepcopy(value))
    require({'key', 'status', 'uncertainty', 'next_action'} <= set(result), 'Incomplete PENB Input record.')
    return result


def _read_sources(project, files):
    index = decode(files['source-index.json'])
    rows = index.get('files')
    require(isinstance(rows, list) and rows, 'No original sources in baseline archive.')
    assets = {a['id']: a for a in project.get('evidence', [])}
    result = []
    ids = set()
    for row in rows:
        aid = row.get('asset_id')
        require(row.get('project_id') == project['id'] and aid in assets and aid not in ids,
                'Missing, duplicate, or other-project source asset.')
        ids.add(aid)
        asset = assets[aid]
        member = filename(row['archive_member'])
        require(member in files, 'Missing original source member.')
        content = files[member]
        name = filename(row['filename'])
        require(row.get('sha256') == asset.get('sha256') == sha(content) and
                row.get('bytes') == asset.get('bytes') == len(content) and asset.get('filename') == name,
                'Original source index and evidence do not match.')
        require(Path(name).suffix.lower() != '.json',
                'Baseline .json source needs an explicit supported upload filename; cannot silently rename original evidence.')
        result.append(dict(alias='original:' + aid, old_id=aid, filename=name, content=content, groups=[]))
    require(ids == {a['id'] for a in project.get('evidence', []) if not a.get('generated')},
            'Source index omits an original evidence asset.')
    # Geometry may reference a mesh not included among original source bytes.
    used = {v for v in _strings(project.get('exterior')) if v in assets}
    require(used <= ids, 'Exterior references an unarchived generated mesh.')
    return result


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)


def _active_bindings(container, sidecars, inputs):
    active = container.get('evidence_workflow', {}).get('active_systems_intake', {})
    rows = active.get('source_bindings', [])
    for group, payload in sidecars.items():
        matches = [r for r in rows if r.get('group') == group]
        require(len(matches) == 1 and matches[0].get('payload_sha256') == sha(canonical(payload)),
                'Active source-group payload was dropped or rebound: ' + group)
        row = next(x for x in inputs if x['key'] == group)
        require(matches[0].get('source_refs') == row['source_refs'], 'Active source references differ: ' + group)
    return active


def _required_roles(required, sidecars):
    for kind, group in [('ahu', 'ventilation'), ('chp', 'heating')]:
        roles = required.get(kind + '_roles', [])
        require(isinstance(roles, list) and len(roles) == len(set(roles)) and set(roles) <= ROLES,
                'Invalid required active roles.')
        require(set(roles) <= set(sidecars.get(group, {}).get(kind, {})), 'Required active role is missing: ' + kind)
    require(any(required.get(k + '_roles') for k in ('ahu', 'chp')), 'No required active system declared.')


def _merge_source_data(existing, additions, assets):
    """Only explicit authored extraction records, never inferred page approval."""
    require(isinstance(additions, dict) and set(additions) <= {'facts', 'pages'}, 'Invalid explicit source_data_additions.')
    result = deepcopy(existing or dict(version=1, facts=[], pages=[]))
    known = {a['asset_id']: a['sha256'] for a in assets}
    ids = {f['id'] for f in result.get('facts', [])}
    pages = {(p['asset_id'], p['page']) for p in result.get('pages', [])}
    for fact in additions.get('facts', []):
        require(isinstance(fact, dict) and fact.get('id') not in ids and fact.get('source_refs'),
                'Duplicate or unsourced explicit extraction fact.')
        cited = {r.get('asset_id') for r in fact['source_refs']}
        require(cited <= set(known) and fact.get('source_hashes') == {a: known[a] for a in cited},
                'Explicit extraction fact source hashes differ from uploaded bytes.')
        require(all(isinstance(t, str) and t.startswith('/penb/inputs/') for t in fact.get('targets', [])),
                'New prepared extraction facts must target actual PENB inputs.')
        ids.add(fact['id'])
        result.setdefault('facts', []).append(deepcopy(fact))
    for page in additions.get('pages', []):
        require(isinstance(page, dict), 'Invalid explicit page review.')
        key = page.get('asset_id'), page.get('page')
        require(key not in pages and key[0] in known and page.get('sha256') == known[key[0]],
                'Duplicate page review or source-byte hash mismatch.')
        require(page.get('status') == 'extracted' and page.get('fact_ids') and
                set(page['fact_ids']) <= ids, 'Prepared pages need explicit extracted facts; no implicit exclusions.')
        pages.add(key)
        result.setdefault('pages', []).append(deepcopy(page))
    return result


def _prepared_configuration(prepared, inputs, project_id, revision):
    """Independently allow only the documented context-hash metadata transition."""
    require(prepared.get('project_id') == project_id and prepared.get('expected_revision') == revision and
            prepared.get('expected_stored_revision') == revision + 1 and prepared.get('project_saved') is False and
            prepared.get('annual_calculation_performed') is False and prepared.get('can_issue') is False and
            prepared.get('calculation_methods_accepted') is False and
            prepared.get('numeric_equipment_schedules_and_source_operands_unchanged') is True,
            'Active preparation is not the read-only next-save binding contract.')
    configuration = prepared.get('configuration', {})
    require(configuration.get('revision') == revision and configuration.get('engine') == 'custom' and
            configuration.get('goal_enabled') is True, 'Prepared configuration belongs to another optimistic save.')
    after = [_normal_input(r) for r in configuration.get('inputs', [])]
    require(len(after) == len(inputs) and {r['key'] for r in after} == {r['key'] for r in inputs},
            'Preparation dropped or added an input group.')
    expected = {r['key']: deepcopy(r) for r in inputs}
    observed = {r['key']: r for r in after}
    changes = []
    for key, row in expected.items():
        active = (row.get('value') or {}).get('pipeline_systems', {})
        following = (observed[key].get('value') or {}).get('pipeline_systems', {})
        for family in ('ahu', 'chp'):
            for role, profile in active.get(family, {}).items():
                next_profile = following.get(family, {}).get(role, {})
                before = deepcopy(profile)
                for field in ('physical_input_sha256', 'services_sha256'):
                    profile[field] = hash_value(next_profile.get(field), 'Prepared ' + family + ' ' + field)
                changes.append(dict(group=key, subsystem=family, role=role,
                                    old_physical_input_sha256=before['physical_input_sha256'],
                                    new_physical_input_sha256=profile['physical_input_sha256'],
                                    old_services_sha256=before['services_sha256'], new_services_sha256=profile['services_sha256'],
                                    original_design_sha256=sha(canonical(before)), prepared_design_sha256=sha(canonical(profile))))
        for ident, proposal in active.get('alternative_chp', {}).items():
            profile=proposal['after_chp'];before=deepcopy(profile)
            next_profile=following.get('alternative_chp',{}).get(ident,{}).get('after_chp',{})
            for field in ('physical_input_sha256','services_sha256'):
                profile[field]=hash_value(next_profile.get(field),'Prepared CHP H candidate '+field)
            changes.append(dict(group=key,subsystem='alternative_chp.'+ident,role='actual',
                old_physical_input_sha256=before['physical_input_sha256'],new_physical_input_sha256=profile['physical_input_sha256'],
                old_services_sha256=before['services_sha256'],new_services_sha256=profile['services_sha256'],
                original_design_sha256=sha(canonical(before)),prepared_design_sha256=sha(canonical(profile))))
    require(canonical(expected) == canonical(observed),
            'Preparation changed source operands, arrays, enums, sources, or other input fields beyond context hashes.')
    require(sorted(prepared.get('source_design_changes', []), key=lambda r: (r['group'], r['subsystem'], r['role'])) ==
            sorted(changes, key=lambda r: (r['group'], r['subsystem'], r['role'])),
            'Preparation context-change receipt does not match the actual input transition.')
    return dict(configuration, inputs=after)


def _check_ready(result, expected_impl, project_id, revision):
    require(result.get('project_id') == project_id and result.get('revision') == revision,
            'Preview belongs to another project or revision.')
    require(result.get('implementation_sha256') == expected_impl, 'Preview implementation differs from frozen contract.')
    hash_value(result.get('preview_sha256'), 'Preview signature')
    require(result.get('ready_to_calculate') is True and result.get('operand_source_binding_verified') is True and
            result.get('legal_binding', {}).get('assessment_binding_verified') is True and not result.get('blockers'),
            'Preview is not ready with source-bound operands and legal scope.')


def _readiness(result, pdf):
    review = result.get('pipeline_readiness', {})
    methods = review.get('method_review', {})
    require(review.get('can_generate_complete_unsigned_penb') is True and not review.get('blockers') and
            methods.get('can_generate_complete_unsigned_penb') is True and
            methods.get('used_method_chain_and_document_complete') is True and not methods.get('blockers'),
            'Used-method PENB gate has not passed.')
    require(review.get('document_contract', {}).get('current_template_verified') is True and
            review.get('rendered_current_template_verified') is True and
            review.get('current_template_pdf_sha256') == sha(pdf), 'Unsigned PENB template/PDF proof failed.')
    require(pdf.startswith(b'%PDF-') and len(pdf) > 20 and result.get('can_issue') is False,
            'Missing unsigned PDF or unsupported issuance claim.')


def fixed_replay(archive_path, timeout_seconds):
    replay_script = ROOT / 'scripts/replay_penb_pipeline.py'
    process = subprocess.run([sys.executable, str(replay_script), str(archive_path)],
                             cwd=ROOT, capture_output=True, timeout=timeout_seconds, check=False)
    (archive_path.parent / 'fresh-replay.stdout').write_bytes(process.stdout)
    (archive_path.parent / 'fresh-replay.stderr').write_bytes(process.stderr)
    require(process.returncode == 0, 'Fresh replay subprocess failed; inspect fresh-replay.stderr.')
    return decode(process.stdout)


def run_contract(contract_path, output_dir, *, api_base='http://127.0.0.1:8765',
                 prepare_only=False, timeout_seconds=3600, poll_interval=2,
                 transport=None, replay_runner=None):
    """Create a fresh case; every failure leaves a receipt and HTTP action journal.

    Injected transport/replay are for tests and cannot assert a live E2E result.
    A prepare-only blocked preview is a recorded diagnostic, never a PASS.
    """
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=False)
    journal = output / 'http-actions.jsonl'
    journal.write_bytes(b'')
    receipt = dict(version=VERSION, status='started', synthetic=True, e2e_complete=False,
                   vendor_parity_verified=False, can_issue=False, prepare_only=bool(prepare_only),
                   live_http_verified=False, fresh_replay_performed=False)
    test_mode = transport is not None or replay_runner is not None
    receipt['test_mode'] = test_mode
    action_count = 0
    try:
        require(0 < timeout_seconds <= 86400 and 0 <= poll_interval <= 30, 'Invalid timeouts.')
        origin = safe_origin(api_base)
        contract_path = Path(contract_path).resolve()
        contract_bytes = contract_path.read_bytes()
        contract = decode(contract_bytes)
        require(contract.get('version', contract.get('schema')) == VERSION and contract.get('synthetic') is True,
                'Only the versioned explicitly synthetic contract is supported.')
        require(isinstance(contract.get('case_id'), str) and contract['case_id'].strip(), 'Missing case_id.')
        receipt['case_id'] = contract['case_id']
        expected_impl = hash_value(contract.get('expected_implementation_sha256'), 'Expected implementation')
        expected_final_revision = contract.get('expected_final_revision')
        require(expected_final_revision is None or
                (type(expected_final_revision) is int and expected_final_revision > 0),
                'expected_final_revision must be a positive integer when supplied.')
        prepare_active = contract.get('prepare_active_inputs', True)
        require(type(prepare_active) is bool, 'prepare_active_inputs must be boolean.')
        additions = contract.get('source_data_additions')
        if additions is not None:
            require(isinstance(additions, dict) and set(additions) <= {'facts', 'pages'}, 'Invalid source_data_additions.')
        base = contract['baseline_archive']
        base_path = Path(base['path'])
        if not base_path.is_absolute():
            base_path = contract_path.parent / base_path
        archive_bytes = base_path.read_bytes()
        require(sha(archive_bytes) == hash_value(base['sha256'], 'Baseline archive'), 'Baseline archive hash differs.')
        _, archived = read_archive(archive_bytes)
        old = decode(archived['project.json'])
        require(isinstance(old.get('id'), str) and isinstance(old.get('name'), str), 'Invalid baseline project.')
        uploads = _read_sources(old, archived)
        watch = [(contract_path, sha(contract_bytes)), (base_path, sha(archive_bytes))]
        aliases = {u['alias'] for u in uploads}
        for source in contract.get('sources', []):
            alias = source.get('alias')
            require(isinstance(alias, str) and alias and alias not in aliases and not alias.startswith('original:'), 'Duplicate/invalid source alias.')
            aliases.add(alias)
            path = Path(source['path'])
            if not path.is_absolute():
                path = contract_path.parent / path
            content = path.read_bytes()
            require(sha(content) == hash_value(source['sha256'], 'Added source'), 'Added source hash differs: ' + alias)
            name = filename(source['upload_filename'])
            require(Path(name).suffix.lower() != '.json', 'Use an explicit .txt upload filename for JSON source bytes.')
            groups = source.get('groups', [])
            require(isinstance(groups, list) and set(groups) <= {'heating', 'ventilation'} and len(groups) == len(set(groups)), 'Invalid source groups.')
            uploads.append(dict(alias=alias, old_id=None, filename=name, content=content, groups=groups))
            watch.append((path, sha(content)))
        sidecars = deepcopy(contract.get('pipeline_systems_by_group', {}))
        require(isinstance(sidecars, dict) and sidecars and set(sidecars) <= {'heating', 'ventilation'}, 'Missing typed active sidecars.')
        _required_roles(contract.get('required_active', {}), sidecars)
        expected_cases = contract.get('expected_cases')
        require(isinstance(expected_cases, list) and {'actual', 'reference'} <= set(expected_cases) and
                set(expected_cases) <= {'actual', 'reference', 'reference_requirement'}, 'Invalid expected case inventory.')
        inputs = [_normal_input(r) for r in old.get('penb', {}).get('inputs', [])]
        require(len(inputs) == 20 and {r['key'] for r in inputs} == set(KEYS), 'Baseline must contain exactly twenty prepared input groups.')
        overrides = contract.get('input_overrides', [])
        require(len({r.get('key') for r in overrides}) == len(overrides), 'Duplicate input overrides.')
        by_key = {r['key']: r for r in inputs}
        for row in overrides:
            normalized = _normal_input(row)
            require(set(row) == INPUT_FIELDS or set(row) >= {'key', 'status', 'value', 'basis', 'source_refs', 'source_note', 'uncertainty', 'next_action'},
                    'Override must be a complete existing Input record.')
            by_key[normalized['key']] = normalized
        for group, payload in sidecars.items():
            row = by_key[group]
            require(isinstance(row['value'], dict), 'Sidecar owner has no structured value.')
            row['value']['pipeline_systems'] = payload
            added = [u['alias'] for u in uploads if group in u['groups']]
            require(added, 'Active sidecar needs an explicitly assigned added source: ' + group)
            for alias in added:
                ref = dict(asset_id='@source:' + alias, page=1)
                if ref not in row['source_refs']:
                    row['source_refs'].append(ref)
            row['source_note'] += '\nActive-system source aliases: ' + ', '.join(added) + '; original bytes and SHA256 frozen before HTTP.'
        inputs = [by_key[k] for k in KEYS]
        # Freeze ALL input bytes and the fixed replay program before any HTTP.
        frozen = output / 'frozen'
        frozen.mkdir()
        (frozen / 'contract.json').write_bytes(contract_bytes)
        (frozen / 'baseline-replay.zip').write_bytes(archive_bytes)
        sources_manifest = []
        for number, upload in enumerate(uploads):
            member = 'source-%04d.bin' % number
            (frozen / member).write_bytes(upload['content'])
            sources_manifest.append({k: v for k, v in upload.items() if k != 'content'} | dict(member=member, sha256=sha(upload['content']), bytes=len(upload['content'])))
        (frozen / 'source-manifest.json').write_bytes(canonical(sources_manifest))
        replay_script_sha = sha((ROOT / 'scripts/replay_penb_pipeline.py').read_bytes())
        receipt.update(contract_sha256=sha(contract_bytes), baseline_archive_sha256=sha(archive_bytes),
                       replay_script_sha256=replay_script_sha)
        # Preparing three source-bound annual contexts is synchronous and can
        # take over30s under VM/solver load. Keep a bounded network timeout
        # without changing job deadlines or any numerical acceptance checks.
        http = transport if transport is not None else HTTPTransport(min(timeout_seconds, 300))
        mutated = False

        def call(method, path, *, body=None, files=None, binary=False):
            nonlocal action_count, mutated
            target = parse.urljoin(origin + '/', path)
            parts = parse.urlsplit(target)
            require(parts.scheme + '://' + parts.netloc == origin and not parts.query and not parts.fragment and
                    parts.path.startswith('/api/') and '%' not in parts.path and '..' not in parts.path.split('/'),
                    'External, redirected, or unsafe published file URL.')
            if method != 'GET' and not mutated:
                require(all(p.is_file() and sha(p.read_bytes()) == expected for p, expected in watch), 'Source bytes changed before first POST.')
                mutated = True
            action_count += 1
            action = dict(number=action_count, method=method, url=target,
                          request_sha256=sha(canonical(body)) if body is not None else None,
                          uploads=[dict(field=f, filename=n, sha256=sha(v), bytes=len(v)) for f, n, v, _ in files or []])
            try:
                response = http.request(method, target, json_body=body, files=files)
                action.update(status=response.status, response_sha256=sha(response.body), response_bytes=len(response.body))
                require(response.url == target, 'HTTP response was redirected.')
                require(200 <= response.status < 300, 'HTTP request failed (%s): %s' % (response.status, response.body[:400].decode('utf-8', 'replace')))
                return response.body if binary else decode(response.body)
            except Exception as exc:
                action['error'] = str(exc)
                raise
            finally:
                with journal.open('ab') as record:
                    record.write(canonical(action) + b'\n')

        schema = call('GET', '/api/penb/pipeline/schema')
        require(isinstance(schema.get('request'), dict) and isinstance(schema.get('run'), dict), 'Missing public pipeline schema.')
        (output / 'pipeline-schema.json').write_bytes(canonical(schema))
        current = call('POST', '/api/projects', body=dict(name=old['name'], demo=False))
        project_id = current.get('id')
        require(isinstance(project_id, str) and project_id != old['id'] and current.get('name') == old['name'] and
                type(current.get('revision')) is int and not current.get('rooms'), 'New empty project was not created.')
        receipt['project_id'] = project_id
        replacements = {old['id']: project_id}
        uploaded = []
        for upload in uploads:
            existing = {a['id'] for a in current.get('evidence', [])}
            prior_revision = current['revision']
            current = call('POST', '/api/projects/' + project_id + '/assets',
                           files=[('files', upload['filename'], upload['content'], 'application/octet-stream')])
            fresh = [a for a in current.get('evidence', []) if a['id'] not in existing]
            matching = [a for a in fresh if a.get('filename') == upload['filename'] and a.get('sha256') == sha(upload['content']) and a.get('bytes') == len(upload['content'])]
            require(current.get('id') == project_id and current.get('revision', -1) > prior_revision and len(matching) == 1,
                    'Uploaded original missing or has different bytes/state.')
            asset = matching[0]
            replacements['@source:' + upload['alias']] = asset['id']
            if upload['old_id']:
                replacements[upload['old_id']] = asset['id']
            uploaded.append(dict(alias=upload['alias'], asset_id=asset['id'], filename=upload['filename'],
                                 sha256=sha(upload['content']), bytes=len(upload['content'])))
        geometry = exact_remap(deepcopy(old), replacements)
        geometry.update(id=project_id, revision=current['revision'], approved_revision=None,
                        evidence=current.get('evidence', []), penb=current.get('penb', {}))
        if additions is not None:
            geometry['source_data'] = _merge_source_data(geometry.get('source_data'),
                                                       exact_remap(additions, replacements), uploaded)
        current = call('PUT', '/api/projects/' + project_id, body=geometry)
        require(current.get('id') == project_id and current.get('revision', -1) > geometry['revision'] and
                current.get('approved_revision') is None, 'Geometry save returned stale or approved state.')
        for key, value in geometry.items():
            if key not in {'revision', 'approved_revision', 'evidence', 'penb'}:
                require(current.get(key) == value, 'Prepared geometry/source ledger was dropped or changed: ' + key)
        inputs = exact_remap(inputs, replacements)
        sidecars = exact_remap(sidecars, replacements)
        known = {a['asset_id'] for a in uploaded}
        require(all(ref.get('asset_id') in known for r in inputs for ref in r['source_refs']), 'Unmapped source reference remains.')
        configuration = dict(revision=current['revision'], engine='custom', goal_enabled=True, inputs=inputs)
        pipeline_body = deepcopy(contract.get('pipeline_request', decode(archived['pipeline-request.json'])))
        require(isinstance(pipeline_body, dict), 'Invalid pipeline request.')
        pipeline_body.pop('preview_sha256', None)
        require(pipeline_body.get('before_state') is None, 'This synthetic harness does not clone a second before-state project.')
        pipeline_body.pop('active_systems', None)
        pipeline_body = exact_remap(pipeline_body, replacements)
        if prepare_active:
            prepared = call('POST', '/api/projects/' + project_id + '/penb/pipeline/prepare-active-inputs',
                            body=dict(revision=current['revision'], inputs=inputs, legal_scope=pipeline_body['legal_scope']))
            (output / 'active-inputs-preparation.json').write_bytes(canonical(prepared))
            configuration = _prepared_configuration(prepared, inputs, project_id, current['revision'])
            if expected_final_revision is not None:
                require(prepared['expected_stored_revision'] == expected_final_revision,
                        'Prepared next revision differs from explicit expected_final_revision.')
            unchanged = call('GET', '/api/projects/' + project_id)
            require(canonical(unchanged) == canonical(current), 'Read-only active preparation changed the stored project.')
            inputs = configuration['inputs']
            sidecars = {r['key']: deepcopy(r['value']['pipeline_systems']) for r in inputs
                        if isinstance(r.get('value'), dict) and 'pipeline_systems' in r['value']}
            receipt['active_inputs_prepared_for_revision'] = prepared['expected_stored_revision']
        current = call('POST', '/api/projects/' + project_id + '/penb/inputs', body=configuration)
        require(current.get('id') == project_id and current.get('revision', -1) > configuration['revision'], 'PENB intake returned stale state.')
        stored = current.get('penb', {})
        saved_inputs = [_normal_input(r) for r in stored.get('inputs', [])]
        require(stored.get('engine') == 'custom' and len(saved_inputs) == 20 and
                {r['key']: r for r in saved_inputs} == {r['key']: r for r in inputs},
                'Saved prepared inputs or typed active source fields were dropped/changed.')
        (output / 'uploaded-sources.json').write_bytes(canonical(uploaded))
        (output / 'project-after-intake.json').write_bytes(canonical(current))
        revision = current['revision']
        receipt['revision'] = revision
        if expected_final_revision is not None:
            receipt['expected_final_revision'] = expected_final_revision
            require(revision == expected_final_revision,
                    'Final saved revision differs from explicit expected_final_revision; active profile hashes were not rebound automatically.')
        pipeline_body.update(revision=revision, configuration=None)
        (output / 'pipeline-request.json').write_bytes(canonical(pipeline_body))
        preview = call('POST', '/api/projects/' + project_id + '/penb/pipeline/preview', body=pipeline_body)
        (output / 'preview.json').write_bytes(canonical(preview))
        _active_bindings(preview, sidecars, inputs)
        receipt.update(revision=revision, preview_sha256=preview.get('preview_sha256'), ready_to_calculate=preview.get('ready_to_calculate') is True)
        if prepare_only:
            require(preview.get('project_id') == project_id and preview.get('revision') == revision and
                    preview.get('implementation_sha256') == expected_impl, 'Prepared preview context/implementation differs.')
            receipt.update(status='prepared' if preview.get('ready_to_calculate') is True else 'blocked_preview',
                           blockers=preview.get('blockers', []), contract_checks_passed=True)
        else:
            _check_ready(preview, expected_impl, project_id, revision)
            run_body = dict(pipeline_body, preview_sha256=preview['preview_sha256'])
            job = call('POST', '/api/projects/' + project_id + '/penb/pipeline/run', body=run_body)
            job_id = job.get('id')
            require(isinstance(job_id, str) and re.fullmatch('[A-Za-z0-9_-]+', job_id), 'Unsafe job ID.')
            deadline = time.monotonic() + timeout_seconds
            while True:
                require(job.get('project_id') == project_id and job.get('revision') == revision and job.get('kind') == 'penb-pipeline' and job.get('id') == job_id,
                        'Job belongs to another project, revision, or kind.')
                if job.get('status') in {'complete', 'failed'}:
                    break
                require(job.get('status') in {'queued', 'running'}, 'Unknown job status.')
                remaining = deadline - time.monotonic()
                require(remaining > 0, 'Pipeline job timed out.')
                time.sleep(min(poll_interval, remaining, 30))
                job = call('GET', '/api/jobs/' + job_id)
            (output / 'job.json').write_bytes(canonical(job))
            require(job.get('status') == 'complete', 'Pipeline job failed: ' + str(job.get('error')))
            result = job.get('result', {})
            require(result.get('project_id') == project_id and result.get('revision') == revision and
                    result.get('implementation_sha256') == expected_impl and result.get('preview_sha256') == preview['preview_sha256'],
                    'Completed result lost the exact preview context.')
            _active_bindings(result, sidecars, inputs)
            files = result.get('files', {})
            require({'penb.pdf', 'pipeline-readiness.json', 'replay.zip', 'manifest.json', 'result.json', 'protocol-data.json', 'calculation-annex.pdf'} <= set(files), 'Required published output is missing.')
            destination = output / 'published'
            destination.mkdir()
            downloaded = {}
            prefix = '/api/projects/' + project_id + '/penb/pipeline/files/' + job_id + '/'
            for name, url in files.items():
                filename(name)
                require(url == prefix + name or url == origin + prefix + name, 'Published file URL does not belong to this job.')
                downloaded[name] = call('GET', url, binary=True)
                (destination / name).write_bytes(downloaded[name])
            _readiness(result, downloaded['penb.pdf'])
            require(decode(downloaded['pipeline-readiness.json']) == result['pipeline_readiness'], 'Published readiness differs from completed job.')
            require(decode(downloaded['result.json']) == result, 'Published result differs from completed job.')
            new_manifest, bundle = read_archive(downloaded['replay.zip'])
            require(new_manifest.get('implementation_sha256') == expected_impl and
                    decode(downloaded['manifest.json']) == new_manifest, 'Replay implementation/manifest differs.')
            for name, content in downloaded.items():
                if name not in {'replay.zip', 'manifest.json'}:
                    require(bundle.get(name) == content, 'Published file differs from replay archive: ' + name)
            new_project = decode(bundle['project.json'])
            require(new_project.get('id') == project_id and new_project.get('revision') == revision, 'Replay project context differs.')
            originals = _read_sources(new_project, bundle)
            expected_sources = {(r['asset_id'], r['filename'], r['sha256'], r['bytes']) for r in uploaded}
            require({(r['old_id'], r['filename'], sha(r['content']), len(r['content'])) for r in originals} == expected_sources,
                    'Replay archive lost or changed uploaded original sources.')
            archive_result = decode(bundle['result.json'])
            require(set(expected_cases) <= set(archive_result.get('cases', {})), 'Required annual assessment case is missing.')
            for case in archive_result['cases']:
                require(case + '-systems.csv.gz' in bundle and case + '-zones.csv.gz' in bundle and case + '-physical-input.json.gz' in bundle,
                        'Annual case archive lacks hourly or physical input: ' + case)
            for role in set(contract['required_active'].get('ahu_roles', [])) | set(contract['required_active'].get('chp_roles', [])):
                case = {'actual': 'actual', 'classification': 'reference', 'requirement': 'reference_requirement'}[role]
                systems = archive_result['cases'][case].get('systems', {})
                ports = systems.get('active_systems_source_ports', {})
                design = systems.get('active_systems_design')
                require(ports.get('role') == role and isinstance(design, dict) and ports.get('design_sha256') == sha(canonical(design)),
                        'Annual active source consumption witness is missing or inconsistent: ' + case)
                hash_value(ports.get('physical_input_sha256'), 'Consumed physical input')
                hash_value(ports.get('services_sha256'), 'Consumed services')
                for group, payload in sidecars.items():
                    require(all(design.get(k) == v for k, v in payload.items()), 'Consumed design differs from source-owned sidecar: ' + group)
                if role in contract['required_active'].get('ahu_roles', []):
                    ahu = ports.get('active_AHU') or {}
                    require(ahu.get('all_requested_states_met') is True and
                            ahu.get('source_profile_sha256') == sha(canonical(design['ahu'][role])),
                            'AHU request was unmet or consumed another source profile.')
                if role in contract['required_active'].get('chp_roles', []):
                    physical = systems.get('CHP_annual_physical') or {}
                    policy = systems.get('CHP_national_accounting') or {}
                    require(physical.get('role') == role and physical.get('system_id') == design['chp'][role].get('system_id') and
                            physical.get('physical_input_sha256') == ports['physical_input_sha256'] and
                            physical.get('services_sha256') == ports['services_sha256'] and
                            physical.get('audit', {}).get('intervals') == 8760 and
                            policy.get('role') == role and policy.get('policy_sha256') == sha(canonical(design['chp_national'][role])),
                            'CHP annual physical book or national policy is missing or bound to another source.')
            require(sha((ROOT / 'scripts/replay_penb_pipeline.py').read_bytes()) == replay_script_sha, 'Replay program changed during HTTP run.')
            replay = (replay_runner or fixed_replay)(destination / 'replay.zip', timeout_seconds)
            (output / 'fresh-replay.json').write_bytes(canonical(replay))
            flags = ['all_compact_results_equal', 'current_case_readiness_equal', 'original_source_bytes_restored',
                     'source_to_configuration_repeated', 'source_to_compile_repeated', 'can_generate_complete_unsigned_penb']
            require(all(replay.get(k) is True for k in flags) and replay.get('can_issue') is False,
                    'Fresh replay did not repeat source compilation, all case results, and PENB readiness.')
            require(replay.get('archive_sha256') == sha(downloaded['replay.zip']) and
                    set(replay.get('cases', [])) == set(archive_result['cases']) and
                    replay.get('case_hours_checked') == 8760 * len(archive_result['cases']) and
                    replay.get('scalar_values_checked', 0) > 0, 'Fresh replay does not cover every archived case/hour.')
            receipt.update(status='test_passed' if test_mode else 'passed', contract_checks_passed=True,
                           e2e_complete=not test_mode, live_http_verified=not test_mode,
                           fresh_replay_performed=replay_runner is None, job_id=job_id,
                           replay_archive_sha256=sha(downloaded['replay.zip']), cases=replay['cases'],
                           case_hours_checked=replay['case_hours_checked'], unsigned_penb=str(destination / 'penb.pdf'))
    except Exception as exc:
        receipt.update(status='failed', error=str(exc), error_type=type(exc).__name__, contract_checks_passed=False)
    receipt['http_actions'] = action_count
    (output / 'receipt.json').write_bytes(canonical(receipt))
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('contract', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--api', default='http://127.0.0.1:8765')
    parser.add_argument('--prepare-only', action='store_true')
    parser.add_argument('--timeout', type=float, default=3600)
    parser.add_argument('--poll-interval', type=float, default=2)
    args = parser.parse_args()
    result = run_contract(args.contract, args.output, api_base=args.api, prepare_only=args.prepare_only,
                          timeout_seconds=args.timeout, poll_interval=args.poll_interval)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['status'] in {'passed', 'prepared'} else 1


if __name__ == '__main__':
    raise SystemExit(main())
