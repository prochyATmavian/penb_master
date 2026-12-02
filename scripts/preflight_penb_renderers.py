"""Render the exact checkpoint as a preview client and development annex.

No simulation, input reconstruction, DB write or method approval is allowed.
Both renderers run independently so a failing annex cannot hide a client
schema error. PDF rasterization is mechanical; human visual QA stays separate.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
import gzip
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys
import traceback

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
MAX_INPUT_BYTES=768*1024*1024
DOCUMENT_PROJECTION_FILE='penb_active_reporting.py'
DOCUMENT_PROJECTION_ORIGINAL_SHA256='7e1a36cfc2ca75ea9d2c47312f7052d81385c8bf841738b8971b48280c338389'
DOCUMENT_PROJECTION_REVIEWED_SHA256='594113c7f6413ac196279d29862940821c1cdf28ce0bcbf6aa786451bb9f8544'
DOCUMENT_PROJECTION_REVIEW_RECEIPT='artifacts/penb-active-systems-2026-10-28/active-reporting056/implementation-receipt003.json'
DOCUMENT_PROJECTION_REVIEW_RECEIPT_SHA256='c0b722f5563d29fe87f11c3f886ffe4931675266756a0a4f19cdd97f123b2d1f'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def source_snapshot():
    return {p.name:sha(p.read_bytes()) for p in sorted((ROOT/'backend').glob('*.py'))}


def runtime_identity():
    import numpy,scipy
    return dict(python=sys.version.split()[0],numpy=numpy.__version__,scipy=scipy.__version__,
        blas_threads={k:os.environ.get(k) for k in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','VECLIB_MAXIMUM_THREADS','MKL_NUM_THREADS']})


def implementation_identity(files=None,runtime=None):
    files=source_snapshot() if files is None else files
    runtime=runtime_identity() if runtime is None else runtime
    raw=json.dumps(dict(files=files,runtime=runtime),sort_keys=True,ensure_ascii=False,
        separators=(',',':'),allow_nan=False).encode()
    return dict(sha256=sha(raw),files=files,runtime=runtime)


def preview_compatibility(original,current,*,allow_renderer_source_change=False,
        allow_document_projection_source_change=False):
    """Separate explicit preview permissions never admit a compute change."""
    if (not isinstance(original,dict) or not isinstance(original.get('files'),dict)
            or not isinstance(original.get('runtime'),dict)
            or original.get('sha256')!=implementation_identity(original['files'],original['runtime'])['sha256']):
        raise ValueError('Checkpoint original implementation fingerprint is invalid.')
    if current['runtime']!=original['runtime']:
        raise ValueError('Preflight runtime differs from original compute runtime; source-only preview compatibility cannot waive this.')
    if set(current['files'])!=set(original['files']):
        raise ValueError('Preflight added/removed backend source files; existing reporting-file permissions cannot waive this.')
    changed={name:dict(original_compute_sha256=before,current_report_sha256=current['files'][name])
        for name,before in original['files'].items() if before!=current['files'][name]}
    allowed=set()
    if allow_renderer_source_change:allowed.add('penb_assessment_pdf.py')
    if allow_document_projection_source_change:allowed.add(DOCUMENT_PROJECTION_FILE)
    if set(changed)-allowed:
        raise ValueError('Unpermitted compute/report source difference: '+', '.join(sorted(changed)))
    if DOCUMENT_PROJECTION_FILE in changed:
        row=changed[DOCUMENT_PROJECTION_FILE]
        review_receipt=ROOT/DOCUMENT_PROJECTION_REVIEW_RECEIPT
        if (row['original_compute_sha256']!=DOCUMENT_PROJECTION_ORIGINAL_SHA256 or
                row['current_report_sha256']!=DOCUMENT_PROJECTION_REVIEWED_SHA256 or
                not review_receipt.is_file() or sha(review_receipt.read_bytes())!=DOCUMENT_PROJECTION_REVIEW_RECEIPT_SHA256):
            raise ValueError('Document projection substitution is not the exact separately reviewed source transition.')
    return dict(verified=True,mode='preview_only',explicit_renderer_substitution='penb_assessment_pdf.py' in changed,
        allowed_source_change='penb_assessment_pdf.py' if allow_renderer_source_change else None,
        allowed_source_changes=sorted(allowed),
        explicit_document_projection_substitution=DOCUMENT_PROJECTION_FILE in changed,
        document_projection_review=(dict(path=DOCUMENT_PROJECTION_REVIEW_RECEIPT,
            sha256=DOCUMENT_PROJECTION_REVIEW_RECEIPT_SHA256,
            original_source_sha256=DOCUMENT_PROJECTION_ORIGINAL_SHA256,
            reviewed_source_sha256=DOCUMENT_PROJECTION_REVIEWED_SHA256) if DOCUMENT_PROJECTION_FILE in changed else None),
        changed_source_files=changed,original_compute=original,current_report=current,
        numerical_or_method_acceptance_granted=False)


def load_checkpoint(path,*,allow_renderer_source_change=False,allow_document_projection_source_change=False):
    """Accept a complete result object or an explicit {'result': object} wrapper."""
    path=Path(path)
    raw=path.read_bytes()
    if len(raw)>MAX_INPUT_BYTES:raise ValueError('Checkpoint exceeds768MiB.')
    payload=gzip.decompress(raw) if path.suffix=='.gz' else raw
    if len(payload)>MAX_INPUT_BYTES:raise ValueError('Expanded checkpoint exceeds768MiB.')
    value=json.loads(payload)
    if not isinstance(value,dict):raise ValueError('Checkpoint must be a JSON object.')
    typed=value.get('version')=='penb-private-calculation-checkpoint-v1'
    compatibility=None
    if typed:
        if value.get('phase')!='render_ready' or path.name!='render_ready.json.gz':
            raise ValueError('Renderer preflight requires the exact render_ready checkpoint phase/file.')
        from backend import penb_pipeline_checkpoint
        original=value.get('implementation')
        decoded=penb_pipeline_checkpoint.load(path.parent,implementation=original,phase='render_ready')
        compatibility=preview_compatibility(original,implementation_identity(),
            allow_renderer_source_change=allow_renderer_source_change,
            allow_document_projection_source_change=allow_document_projection_source_change)
        if not isinstance(decoded,dict) or not isinstance(decoded.get('result'),dict):
            raise ValueError('Typed render_ready payload must contain the complete original result object.')
        result=decoded['result']
        if result.get('implementation_sha256')!=original['sha256']:
            raise ValueError('Typed result does not retain its original compute implementation.')
    else:
        result=value.get('result') if isinstance(value.get('result'),dict) else value
    if not isinstance(result.get('cases'),dict) or 'actual' not in result['cases']:
        raise ValueError('Full result.cases.actual is required; partial CSV/schema fixtures are not reconstructed.')
    if not isinstance(result.get('configuration'),dict) and not (typed and hasattr(result.get('configuration'),'model_dump')):
        raise ValueError('Full original result.configuration is required.')
    for key,row in result['cases'].items():
        if not isinstance(row,dict) or not isinstance(row.get('thermal'),dict) or not isinstance(row.get('systems'),dict):
            raise ValueError('Case '+str(key)+' lacks its actual thermal/system result books.')
    # Reject nonfinite JavaScript extensions before any renderer can hide them.
    if not typed:json.dumps(result,allow_nan=False)
    # The native codec has already validated finite numbers, array bytes and
    # exact Pydantic native JSON. Re-serializing typed objects would lose this
    # boundary and reintroduce the BoundActiveSupply JSON failure.
    return result,dict(path=str(path.resolve()),stored_sha256=sha(raw),expanded_sha256=sha(payload),
        stored_bytes=len(raw),expanded_bytes=len(payload),wrapper='result' if result is not value else 'root',
        source_values_synthesized=False,typed_native_codec_verified=typed,
        implementation_compatibility=compatibility,
        method_acceptance_from_checkpoint=False)


@contextmanager
def prohibit_annual_calculation():
    names=[('backend.epb_building','calculate'),('backend.epb_research','calculate'),
        ('backend.penb_assessment','calculate'),('backend.penb_assessment_calc','calculate'),
        ('backend.penb_pipeline_calculation','calculate'),('backend.penb_active_coupling','coupled_systems'),
        ('backend.penb_gain_attribution','calculate'),
        ('backend.store','connect'),('backend.store','init'),('backend.store','save'),
        ('backend.store','approve'),('backend.store','new_job'),('backend.store','put_job'),
        ('backend.store','request_job_cancel')]
    originals=[];attempts=[]
    for module_name,name in names:
        module=importlib.import_module(module_name)
        original=getattr(module,name,None)
        if not callable(original):continue
        def forbidden(*args,_label=module_name+'.'+name,**kwargs):
            attempts.append(_label)
            raise RuntimeError('Renderer preflight prohibits simulation/database access: '+_label)
        originals.append((module,name,original));setattr(module,name,forbidden)
    try:yield attempts
    finally:
        for module,name,original in reversed(originals):setattr(module,name,original)


def inspect_and_rasterize(path,destination):
    import fitz
    raw=Path(path).read_bytes()
    if not raw.startswith(b'%PDF-'):raise ValueError('Renderer did not produce a PDF header.')
    destination.mkdir(parents=True,exist_ok=False)
    pages=[]
    with fitz.open(path) as document:
        if len(document)==0:raise ValueError('Renderer produced no PDF pages.')
        for i,page in enumerate(document,1):
            image=destination/f'page-{i:03}.png'
            page.get_pixmap(matrix=fitz.Matrix(1,1)).save(image)
            pages.append(dict(page=i,characters=len(page.get_text()),PNG=str(image.resolve()),PNG_sha256=sha(image.read_bytes())))
    return dict(path=str(Path(path).resolve()),sha256=sha(raw),bytes=len(raw),page_count=len(pages),pages=pages,
        all_pages_rasterized=True,all_pages_visually_reviewed=False,content_and_layout_QA_accepted=False)


def _default_renderers():
    from backend import penb_assessment_pdf
    return dict(annex=penb_assessment_pdf.create_development_annex,
        client=lambda path,result:penb_assessment_pdf.create_client_pdf(path,result,preview=True))


def run(checkpoint,destination,*,allow_renderer_source_change=False,allow_document_projection_source_change=False,
        renderers=None,inspector=None,guard=None,snapshot=None):
    """Injection hooks are only for isolated harness tests, never CLI options."""
    result,input_record=load_checkpoint(checkpoint,allow_renderer_source_change=allow_renderer_source_change,
        allow_document_projection_source_change=allow_document_projection_source_change)
    output=Path(destination)
    output.mkdir(parents=True,exist_ok=False)
    snapshot=snapshot or source_snapshot
    before=snapshot()
    compatibility=input_record.get('implementation_compatibility')
    if compatibility is not None and before!=compatibility['current_report']['files']:
        raise ValueError('Backend sources changed between typed checkpoint compatibility review and render start.')
    receipt=dict(schema_version='rebuild.penb.exact-result-renderer-preflight/v1',
        input=input_record,result_implementation_sha256=result.get('implementation_sha256'),
        mode='exact_checkpoint_render_only_preview_and_development_annex',
        full_client_mode_requested=False,source_values_synthesized=False,
        annual_solver_runs=0,production_database_mutations=0,
        sources_before=before,renderers={},all_pages_visually_reviewed=False,
        full_PDF_QA_accepted=False,whole_PENB_accepted=False,can_issue=False)
    renderers=renderers or _default_renderers()
    inspector=inspector or inspect_and_rasterize
    guard=guard or prohibit_annual_calculation
    with guard() as attempts:
        for kind,filename in [('annex','calculation-annex-preflight.pdf'),('client','client-preview-preflight.pdf')]:
            path=output/filename
            try:
                # Isolate renderer-side mutations; neither input nor the other
                # renderer can acquire a filled-in value from a failing call.
                renderers[kind](path,deepcopy(result))
                observed=inspector(path,output/'rasterized'/kind)
                receipt['renderers'][kind]=dict(status='rendered_and_rasterized',**observed)
            except Exception as error:
                receipt['renderers'][kind]=dict(status='failed',error_type=type(error).__name__,error=str(error),
                    traceback=traceback.format_exc(limit=18),partial_file_present=path.is_file(),
                    full_PDF_QA_accepted=False)
        receipt['blocked_prohibited_calls']=list(attempts)
        receipt['blocked_solver_attempts']=[s for s in attempts if not s.startswith('backend.store.')]
        receipt['blocked_database_attempts']=[s for s in attempts if s.startswith('backend.store.')]
    receipt['sources_after']=snapshot()
    receipt['sources_stable_during_render']=before==receipt['sources_after']
    receipt['rendering_completed_for_both']=all(r['status']=='rendered_and_rasterized' for r in receipt['renderers'].values())
    receipt['preflight_success']=(receipt['rendering_completed_for_both'] and receipt['sources_stable_during_render']
        and not receipt['blocked_prohibited_calls'])
    receipt['status']='render_only_success_not_QA_or_PENB_acceptance' if receipt['preflight_success'] else 'render_preflight_failed'
    (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    return receipt


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkpoint',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--allow-renderer-source-change',action='store_true',
        help='Preview only: permit exactly penb_assessment_pdf.py to differ from original typed checkpoint; runtime and every compute file stay exact.')
    parser.add_argument('--allow-document-projection-source-change',action='store_true',
        help='Preview only: separately permit the exact source-audited penb_active_reporting.py transition; no compute/runtime change or new method acceptance.')
    args=parser.parse_args()
    result=run(args.checkpoint,args.output,allow_renderer_source_change=args.allow_renderer_source_change,
        allow_document_projection_source_change=args.allow_document_projection_source_change)
    print(json.dumps(dict(status=result['status'],preflight_success=result['preflight_success'],
        renderers={k:v['status'] for k,v in result['renderers'].items()},
        solver_runs=0,full_PDF_QA_accepted=False,whole_PENB_accepted=False),ensure_ascii=False))
    raise SystemExit(0 if result['preflight_success'] else 1)


if __name__=='__main__':main()
