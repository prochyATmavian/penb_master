"""Run real independent references; nonzero exit on any failed or blocked check."""
import json
import sys
import argparse
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend.penb_validation import run,report_html


def validation_exit_code(report):
    """A green component subset never means the complete validation passed."""
    if report.get('status')=='fail' or any(c.get('status')=='fail' for c in report.get('cases',[])) or report.get('vendor_evidence',{}).get('status')=='fail':
        return 1
    if report.get('kcad_evidence',{}).get('status')=='fail':return 1
    if (report.get('status')!='pass' or not report.get('full_czech_penb_validated')
            or not report.get('hourly_verification_suite',{}).get('all_cases_accepted')
            or any(c.get('status')!='pass' for c in report.get('cases',[]))
            or report.get('vendor_evidence',{}).get('status')=='blocked'
            or report.get('kcad_evidence',{}).get('status')=='blocked'
            or any(c.get('status')!='pass' for c in report.get('required_hourly_acceptance_tests',[]))):
        return 2
    return 0


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=ROOT/'artifacts/penb-current-validation')
    args=parser.parse_args()
    report=run();out=args.output_dir;out.mkdir(parents=True,exist_ok=True)
    (out/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    (out/'report.html').write_text(report_html(report))
    print(json.dumps(report['summary'],ensure_ascii=False))
    for case in report['cases']:
        print(case['id'],case['status'],case.get('reason',''))
        for c in case['checks']:
            if c['status']=='fail':print(' ',c['metric'],'calculated',c['calculated'],'expected',c['expected'])
    code=validation_exit_code(report)
    print(json.dumps(dict(exit_code=code,complete_validation_passed=code==0,hourly_cases_accepted=report.get('hourly_verification_suite',{}).get('all_cases_accepted',False))))
    sys.exit(code)
