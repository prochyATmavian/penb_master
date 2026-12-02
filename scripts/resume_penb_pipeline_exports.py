"""Retry a failed PDF/XML export from its complete, same-engine checkpoint."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.penb_pipeline import resume_exports

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('job_id')
    job=resume_exports(parser.parse_args().job_id)
    print(json.dumps(dict(id=job['id'],status=job['status'],
        result_files=job.get('result',{}).get('files',{}),can_issue=False),ensure_ascii=False,indent=2))
