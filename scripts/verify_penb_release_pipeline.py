"""Run a fresh current-source PENB pipeline from an authenticated older bundle.

This is a CLI regression runner, not an import endpoint or an override of the
strict same-version replay command. It restores original inputs, asks the new
implementation for its own preview, and executes its normal worker. User
projects and the original bundle are never changed.
"""
import argparse
import hashlib
import json
import shutil
import sys
import threading
import time
import zipfile
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def read_bundle(path):
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries]
        if len(names) != len(set(names)) or any('/' in n or '\\' in n or n in ('', '.', '..') for n in names):
            raise ValueError('The input bundle must have unique flat members.')
        if sum(entry.file_size for entry in entries) > 300 * 1024 * 1024:
            raise ValueError('The input bundle exceeds the ordinary replay limit.')
        manifest = json.loads(archive.read('manifest.json'))
        if set(names) != set(manifest['files']) | {'manifest.json'}:
            raise ValueError('The input bundle inventory differs from its manifest.')
        files = {name: archive.read(name) for name in manifest['files']}
    for name, raw in files.items():
        if hashlib.sha256(raw).hexdigest() != manifest['files'][name]:
            raise ValueError('Changed original bundle member: ' + name)
    return files, manifest


def run(runtime, bundle, output, *, allow_working_draft=False):
    output.mkdir(parents=True, exist_ok=False)
    files, original_manifest = read_bundle(bundle)
    sys.path.insert(0, str(runtime))
    from backend import penb_pipeline as pipeline, penb_pipeline_sources, store
    from backend.models import Document

    if Path(pipeline.__file__).resolve().parent != runtime / 'backend':
        raise ValueError('The imported backend is not the selected source tree.')
    implementation = pipeline.implementation()
    doc = Document.model_validate_json(files['project.json'])
    original_request = json.loads(files['pipeline-request.json'])
    request = pipeline.Request.model_validate({k: v for k, v in original_request.items()
                                               if k != 'preview_sha256'})
    policy = dict(
        status='frozen_before_fresh_pipeline', runtime=str(runtime),
        source_bundle_sha256=sha(bundle), source_members_verified=len(files),
        original_implementation_sha256=original_manifest['implementation_sha256'],
        current_implementation=implementation,
        document_native_sha256=hashlib.sha256(doc.model_dump_json().encode()).hexdigest(),
        original_request=original_request,
        only_request_transport_change='Use the fresh current-implementation preview SHA.',
        criteria=dict(normal_current_preview_required=True,
                      normal_pipeline_worker_required=True,
                      original_document_and_configuration_values_unchanged=True,
                      complete_unsigned_current_template_required=not allow_working_draft,
                      specialist_signature_intentionally_blank=True,
                      originals_and_canonical_user_projects_unchanged=True),
        current_engine_pin_bypass=False, older_saved_PASS_consumed=False,
        new_native_vendor_run=False, universal_PENB_validation_claimed=False, can_issue=False)
    write(output / 'policy-before-run.json', policy)
    start = time.monotonic()
    with penb_pipeline_sources.restore(json.loads(files['source-index.json']), files):
        store.init()
        preview = pipeline.preview(doc, request)
        write(output / 'preview.json', preview)
        if preview['ready_to_calculate'] is not True:
            raise ValueError('Fresh current preview is not ready; see preview.json.')
        raw = request.model_dump(mode='json')
        raw['preview_sha256'] = preview['preview_sha256']
        body = pipeline.RunRequest.model_validate(raw)
        job = dict(id='current-release-regression', project_id=doc.id, status='queued',
                   kind='penb-pipeline', revision=doc.revision, created=store.now(), error=None)
        store.put_job(job)
        thread = threading.Thread(target=pipeline.worker, args=(job, doc, body), daemon=False)
        thread.start()
        previous = None
        progress_events = []
        while thread.is_alive():
            thread.join(1.)
            state = store.get_job(job['id'])
            progress = (state.get('status'), state.get('progress'))
            if progress != previous:
                progress_events.append(dict(seconds=time.monotonic() - start,
                                            status=progress[0], progress=progress[1]))
                write(output / 'progress-events.json', progress_events)
                print(json.dumps(dict(status=progress[0], progress=progress[1]), ensure_ascii=False), flush=True)
                previous = progress
        state = store.get_job(job['id'])
        write(output / 'job.json', state)
        if state['status'] != 'complete':
            # Retain the genuine calculation checkpoint even when a later
            # document gate fails, without promoting that checkpoint to PASS.
            checkpoints = store.DATA / 'penb-checkpoints' / doc.id / job['id']
            if checkpoints.exists():
                shutil.copytree(checkpoints, output / 'failed-checkpoints')
            raise ValueError(state.get('error') or 'The fresh pipeline did not complete.')
        generated = store.DATA / 'penb-pipeline' / doc.id / job['id']
        shutil.copytree(generated, output / 'published')
        checkpoints = store.DATA / 'penb-checkpoints' / doc.id / job['id']
        shutil.copytree(checkpoints, output / 'checkpoints')
        result = state['result']
        if result['configuration'] != preview['configuration']:
            raise ValueError('The output configuration differs from the fresh source preview.')
        if json.loads((output / 'published/project.json').read_text()) != json.loads(files['project.json']):
            raise ValueError('The source project changed during the new pipeline.')
        ready = result['pipeline_readiness']
        write(output / 'receipt.json', dict(
            status='fresh_normal_pipeline_complete' if ready['can_generate_complete_unsigned_penb'] else 'fresh_pipeline_working_draft',
            source_bundle_sha256=sha(bundle), source_members_verified=len(files),
            current_implementation_sha256=implementation['sha256'],
            new_preview_sha256=preview['preview_sha256'],
            original_document_and_source_configuration_preserved=True,
            can_generate_complete_unsigned_penb=ready['can_generate_complete_unsigned_penb'],
            rendered_current_template_verified=ready.get('rendered_current_template_verified'),
            blocking_reasons=ready['blockers'],
            client_pdf_sha256=sha(output / 'published/penb.pdf'),
            case_keys=sorted(p.name.removesuffix('-physical-input.json.gz')
                             for p in generated.glob('*-physical-input.json.gz')),
            reference_purposes=list(result.get('reference_calculations', {})),
            source_tree_unchanged=pipeline.implementation() == implementation,
            seconds=time.monotonic() - start,
            original_bundle_sha256_still_equal=sha(bundle) == policy['source_bundle_sha256'],
            user_projects_touched=False, original_bundle_modified=False,
            new_native_vendor_run=False, universal_PENB_validation_claimed=False,
            can_issue=False))
    if ready['can_generate_complete_unsigned_penb'] is not True and not allow_working_draft:
        raise ValueError('The fresh output remains a working draft; see receipt.json.')
    print(json.dumps(dict(status='complete_unsigned_for_specialist_review' if ready['can_generate_complete_unsigned_penb'] else 'working_draft_with_recorded_blockers',
                          pdf=str(output / 'published/penb.pdf')), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--allow-working-draft', action='store_true')
    args = parser.parse_args()
    run(args.runtime.resolve(), args.bundle.resolve(), args.output.resolve(), allow_working_draft=args.allow_working_draft)
