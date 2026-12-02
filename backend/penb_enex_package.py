"""Reproducible local ENEX handoff; no portal session or submission client."""
import hashlib,io,json,zipfile
from xml.etree import ElementTree as ET

VERSION='local-ENEX-handoff-package-v1'


def canonical(value):
    return (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()


def build(xml,audit):
    digest=hashlib.sha256(xml).hexdigest()
    if audit.get('xml_sha256')!=digest:
        raise ValueError('XML a audit ENEX nepatří stejnému místnímu exportu.')
    try:
        root=ET.fromstring(xml)
    except ET.ParseError as error:
        raise ValueError('XML místního balíčku nelze načíst.')from error
    if root.tag!='penb':
        raise ValueError('Místní balíček vyžaduje XML s kořenem penb.')
    local=audit.get('local_xsd_check')
    if local is not None and local.get('xml_sha256')!=digest:
        raise ValueError('Místní kontrola schématu nepatří exportovanému XML.')
    omitted=audit.get('omitted_fields',[])
    files={'enex-draft.xml':xml,'enex-export-audit.json':canonical(audit),
        'missing-fields.json':canonical(dict(omitted_fields=omitted,
            official_required_field_inventory_verified=False))}
    readme=('RE:BUILD — místní předání ENEX\n\n'
        'XML používá doloženou pozorovanou strukturu exportů Energie/DEKSOFT.\n'
        'Není potvrzen aktuálním oficiálním XSD ani importem do portálu ENEX.\n'
        f'Vynechané nedoložené položky: {len(omitted)}; seznam je v missing-fields.json.\n'
        'Chybějící údaje se nedoplňují z jiného domu ani z výrobního příkladu.\n'
        'Případná místní kontrola dokládá jen dodané schéma a stejné bajty XML.\n'
        'Pro další test použijte python -m backend.penb_enex XML VSTUPNI_XSD.\n'
        'TODO: autentizované předání do ENEX; žádné přihlášení ani odeslání tento balíček neprovádí.\n')
    files['README.txt']=readme.encode()
    manifest=dict(version=VERSION,format_version=audit.get('version'),xml_sha256=digest,
        files={name:hashlib.sha256(data).hexdigest()for name,data in sorted(files.items())},
        local_schema_checked=local is not None,local_schema_valid=local.get('valid')if local else None,
        official_schema_verified=False,official_import_test_performed=False,
        source_payload_complete=audit.get('complete_payload') is True,
        payload_omission_count=len(omitted),can_submit=False,can_issue=False,
        portal_submission='TODO_deferred_by_user')
    files['manifest.json']=canonical(manifest)
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9)as archive:
        for name,data in sorted(files.items()):
            entry=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0))
            entry.compress_type=zipfile.ZIP_DEFLATED;entry.external_attr=0o100600<<16
            archive.writestr(entry,data)
    return output.getvalue(),manifest
