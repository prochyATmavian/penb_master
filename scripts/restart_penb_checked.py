"""Activate the current workspace backend only when its user jobs are idle."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
COMMAND = '-m uvicorn backend.app:app --host 127.0.0.1 --port 8765 --no-access-log'


def documents():
    with sqlite3.connect('file:' + str(ROOT / 'data/projects.sqlite3') + '?mode=ro', uri=True) as db:
        rows = {key: hashlib.sha256(value.encode()).hexdigest()
                for key, value in db.execute('select id,document from projects')}
        jobs = [json.loads(value) for value, in db.execute('select document from jobs')]
    if any(row['status'] in ('queued', 'running') for row in jobs):
        raise RuntimeError('Active user job prevents activation; no signal sent')
    return rows


def sources():
    paths = sorted((ROOT / 'backend').glob('*.py')) + [ROOT / 'integrations/mcp_server.py']
    return {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def get(path, timeout=4):
    with urllib.request.urlopen('http://127.0.0.1:8765' + path, timeout=timeout) as response:
        return json.load(response)


def activate(output, schema_kind='penb', start_if_stopped=False):
    started=time.perf_counter()
    if output.exists():
        raise RuntimeError('Keep the original activation receipt; select a fresh output path')
    before, source_before = documents(), sources()
    result = subprocess.run(['lsof', '-nP', '-t', '-iTCP:8765', '-sTCP:LISTEN'],
                            text=True,capture_output=True)
    if result.returncode not in (0,1):
        raise RuntimeError('Could not inspect loopback listeners; no process started')
    pids=result.stdout.split()
    if len(pids) != 1 and not (not pids and start_if_stopped):
        raise RuntimeError('Expected exactly one current loopback backend; no signal sent')
    pid = int(pids[0]) if pids else None
    if pid is not None:
        command = subprocess.check_output(['ps', '-p', str(pid), '-o', 'command='], text=True).strip()
        if not command.endswith(COMMAND):
            raise RuntimeError('Unexpected process command; no signal sent')
        cwd = subprocess.check_output(['lsof', '-a', '-p', str(pid), '-d', 'cwd', '-Fn'], text=True)
        if '\nn' + str(ROOT) + '\n' not in cwd:
            raise RuntimeError('Foreign workspace process; no signal sent')
    if documents() != before or sources() != source_before:
        raise RuntimeError('User data or source changed before activation; no signal sent')
    if pid is not None:
        os.kill(pid, signal.SIGTERM)
        for _ in range(300):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(.1)
        else:
            raise RuntimeError('Graceful shutdown did not finish; no force kill attempted')
    environment = dict(os.environ)
    for key in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'MKL_NUM_THREADS'):
        environment[key] = '1'
    log = ROOT / 'data/logs/full-chain-api.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open('ab') as stream:
        child = subprocess.Popen([str(ROOT / '.venv/bin/python'), '-m', 'uvicorn', 'backend.app:app',
            '--host', '127.0.0.1', '--port', '8765', '--no-access-log'], cwd=ROOT, env=environment,
            stdin=subprocess.DEVNULL, stdout=stream, stderr=stream, start_new_session=True)
    for _ in range(100):
        try:
            # Keep repeated startup checks small. A client timeout does not
            # cancel an already-running large schema serialization.
            reconstruction = get('/api/reconstruction/schema', timeout=15)
            assert reconstruction['recipe']['properties']['partitions']['maxItems'] >= 1200
            break
        except Exception:
            if child.poll() is not None:
                raise RuntimeError('New backend stopped; inspect ' + str(log))
            time.sleep(.2)
    else:
        raise RuntimeError('New schema did not become ready; inspect ' + str(log))
    if schema_kind == 'penb':
        # A single bounded large-schema check; do not enqueue100 retries.
        schema_book = get('/api/penb/assessment-schema', timeout=300)
        schema = schema_book['configuration']
        assert {'internal_mass_inventories_by_role', 'ground_property_packages_by_role'} <= set(schema['properties'])
        assert 'include_explicit_operand_contexts' in schema_book['run']['properties']
    after, source_after = documents(), sources()
    if after != before or source_before != source_after:
        raise RuntimeError('User data or sources changed across activation; inspect before proceeding')
    receipt = dict(previous_pid=pid, pid=child.pid, project_count=len(before),
        server_was_stopped=pid is None,activation_elapsed_seconds=time.perf_counter()-started,
        project_document_hashes=before, project_documents_unchanged=True, active_user_jobs=0,
        backend_sources=source_after, backend_sources_unchanged=True, schema_kind=schema_kind,
        reconstruction_schema_verified=True, new_operand_schema_verified=schema_kind=='penb',
        preview_context_flag_verified=schema_kind=='penb', log=str(log), user_calculation_started=False,
        universal_PENB_accepted=False, can_issue=False)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({key: value for key, value in receipt.items()
                     if key not in ('backend_sources', 'project_document_hashes')}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--schema-kind', choices=['penb','reconstruction'], default='penb')
    parser.add_argument('--start-if-stopped', action='store_true',
                        help='Explicit recovery only when loopback has no listener and user jobs are idle')
    args = parser.parse_args()
    activate(args.output.resolve(), args.schema_kind, args.start_if_stopped)
