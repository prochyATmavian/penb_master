"""Publish an explicit allowlist of this campaign's non-sensitive evidence.

Protected standard pages, native vendor files, account URLs, private building
data and working databases are never selected for publication.
"""
import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import shutil
from urllib.parse import urlsplit, unquote

ROOT=Path(__file__).resolve().parents[1]


class Links(HTMLParser):
    def __init__(self):super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            for key,value in attrs:
                if key=='href':self.links.append(value)


def publish(campaign,destination):
    allowed=[
        'verification.html','verification.json','verified-hourly-evidence.json',
        'printed-comparison-ledger.csv','PENB_Hlusickova_A_pracovni.pdf',
        'public-project/published-penb-A.pdf','public-project/floorplans-A.pdf',
        'public-calculation-v2/comparison.json','public-input-attribution/summary.json',
        'software-regression-summary.json','source-review.json',
        'http-mcp-e2e-final/verification.json','http-mcp-e2e-final/replay.json',
        'frozen-regression/artifacts/http-mcp-e2e-release/verification.json',
        'frozen-regression/artifacts/http-mcp-e2e-release/replay.json',
    ]
    allowed += [f'confirmed/comparison-{c}/hourly-comparison.csv'
                for c in ['940','600','640','900','600FF','900FF']]
    parser=Links();parser.feed((campaign/'verification.html').read_text())
    local=[unquote(urlsplit(x).path) for x in parser.links
           if not urlsplit(x).scheme and not x.startswith(('#','/'))]
    if any(x not in allowed for x in local):raise ValueError('Unapproved report link')
    if any(not (campaign/x).is_file() for x in local):raise ValueError('Broken report link')
    destination.mkdir(parents=True,exist_ok=True)
    copied={}
    for name in allowed:
        source=campaign/name
        if not source.is_file():continue
        if source.suffix in ['.json','.html','.csv']:
            content=source.read_text()
            if 'access_key=' in content or 'Bearer ' in content:
                raise ValueError('Potential account secret in '+name)
        target=destination/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(source,target)
        copied[name]=hashlib.sha256(target.read_bytes()).hexdigest()
    manifest=dict(files_sha256=copied,local_links_checked=len(local),
        protected_standards_included=False,native_vendor_files_included=False,
        account_urls_included=False,can_issue=False)
    (destination/'publication-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps(dict(files=len(copied),local_links=len(local),destination=str(destination))))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--campaign',type=Path,required=True)
    p.add_argument('--destination',type=Path,required=True)
    a=p.parse_args();publish(a.campaign.resolve(),a.destination.resolve())
