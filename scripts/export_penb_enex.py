"""Export a saved own assessment locally; never submits data to ENEX."""
import argparse
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import penb_enex


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('result',type=Path)
    parser.add_argument('--output-directory',type=Path,required=True)
    parser.add_argument('--xsd',type=Path,help='Validate locally against the supplied entry XSD.')
    parser.add_argument('--dependency',action='append',default=[],metavar='RELATIVE_XSD',
        help='Supply an XSD dependency relative to the entry XSD directory. May be repeated.')
    parser.add_argument('--codebook',type=Path,help='Check observed ENEX code fields against a local JSON codebook.')
    args=parser.parse_args()
    if args.dependency and args.xsd is None:
        parser.error('--dependency requires --xsd')
    if args.codebook is not None and args.xsd is None:
        parser.error('--codebook requires --xsd')
    result=json.loads(args.result.read_text())
    xml,audit=penb_enex.export(result)
    if args.xsd is not None:
        try:
            codes=penb_enex.LocalCodebook.model_validate_json(args.codebook.read_bytes()) if args.codebook else None
            audit['local_xsd_check']=penb_enex.validate_local_xsd_files(xml,args.xsd,args.dependency,codebook=codes)
        except (OSError,ValueError) as error:
            parser.error(str(error))
        audit['xsd_validation_performed']=True
    # A new output directory preserves archived assessment/replay manifests.
    args.output_directory.mkdir(parents=True,exist_ok=False)
    (args.output_directory/'enex-draft.xml').write_bytes(xml)
    (args.output_directory/'enex-export-audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2)+'\n')
    from backend import penb_enex_package
    package,_=penb_enex_package.build(xml,audit)
    (args.output_directory/'enex-local-package.zip').write_bytes(package)
    check=audit.get('local_xsd_check',{})
    print(json.dumps(dict(directory=str(args.output_directory),xml_sha256=audit['xml_sha256'],
        omitted_fields=len(audit['omitted_fields']),local_xsd_valid=check.get('xsd_valid',check.get('valid')),
        **(dict(local_codebook_valid=check['local_codebook_check']['valid']) if args.codebook else {}),
        local_package='enex-local-package.zip',can_submit=False),ensure_ascii=False))
    return int(args.xsd is not None and not audit['local_xsd_check']['valid'])


if __name__=='__main__':sys.exit(main())
