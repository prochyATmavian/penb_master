"""Additive local API for a complete, reproducible unsigned monthly PENB."""
from io import BytesIO
import hashlib
import json
import zipfile

from fastapi import APIRouter,Response
from . import penb_monthly_document as document,store
from .penb_monthly_document_pdf import create

router=APIRouter()


@router.get('/api/penb/monthly-document/schema')
def schema():
    return dict(version=document.VERSION,request=document.Request.model_json_schema(),
        registration=document.Registration.model_json_schema(),verification=document.Verification.model_json_schema(),
        endpoints=dict(register='/api/projects/{project_id}/penb/monthly-document/supplements',
            prepare='/api/projects/{project_id}/penb/monthly-document',
            pdf='/api/projects/{project_id}/penb/monthly-document/pdf',
            bundle='/api/projects/{project_id}/penb/monthly-document/bundle',
            verify='/api/projects/{project_id}/penb/monthly-document/verify'),
        policy=dict(existing_closed_calculations_unchanged=True,requires_current_source_facts=True,
            specialist_fields_blank=True,content_completion_does_not_grant_method_or_legal_acceptance=True,
            enex_official_import='TODO_deferred_by_user',can_issue=False))


@router.post('/api/projects/{project_id}/penb/monthly-document/supplements')
def register(project_id:str,body:document.Registration):
    return document.register(store.get(project_id),body)


@router.post('/api/projects/{project_id}/penb/monthly-document')
def prepare(project_id:str,body:document.Request):
    return document.prepare(store.get(project_id),body)


@router.post('/api/projects/{project_id}/penb/monthly-document/pdf',response_class=Response)
def pdf(project_id:str,body:document.Request):
    package=prepare(project_id,body)
    return Response(create(package),media_type='application/pdf',
        headers={'Content-Disposition':'attachment; filename="penb-mesicni-nepodepsany.pdf"'})


@router.post('/api/projects/{project_id}/penb/monthly-document/verify')
def verify(project_id:str,body:document.Verification):
    package=prepare(project_id,body.request)
    if package['protocol_sha256']!=body.protocol_sha256:
        raise ValueError('Otisk dokumentu se liší od čerstvého výpočtu a zdrojových podkladů.')
    checked=False
    if body.pdf_sha256 is not None:
        if hashlib.sha256(create(package)).hexdigest()!=body.pdf_sha256:
            raise ValueError('PDF se liší od čerstvě vytvořeného dokumentu.')
        checked=True
    return dict(project_id=project_id,protocol_reproduced=True,pdf_reproduced=checked,
        protocol_sha256=package['protocol_sha256'],content_complete=package['content_complete'],
        current_sources_rechecked=True,methods_independently_accepted=False,can_issue=False)


def bundle_bytes(package,request):
    document.require_complete(package)
    pdf=create(package)
    encode=lambda value:json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False).encode()
    files={'penb.pdf':pdf,'request.json':encode(request.model_dump(mode='json')),
        'protocol.json':encode(package['protocol']),'calculation.json':encode(package['calculation']),
        'enex-status.json':encode(package['protocol']['enex'])}
    manifest=dict(version=document.VERSION,protocol_sha256=package['protocol_sha256'],
        sha256={name:hashlib.sha256(data).hexdigest()for name,data in files.items()},
        replay_endpoint='/api/projects/'+package['project_id']+'/penb/monthly-document/verify',
        whole_PENB_accepted=False,can_issue=False,specialist_signature_present=False)
    files['manifest.json']=encode(manifest)
    buf=BytesIO()
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED)as archive:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(info,data)
    return buf.getvalue()


@router.post('/api/projects/{project_id}/penb/monthly-document/bundle',response_class=Response)
def bundle(project_id:str,body:document.Request):
    package=prepare(project_id,body)
    return Response(bundle_bytes(package,body),media_type='application/zip',
        headers={'Content-Disposition':'attachment; filename="penb-mesicni-podklady.zip"'})
