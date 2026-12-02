"""Read documented current Energie parameters independently of our solver.

First use scripts/extract_energie_public_demo.py's archive-reading approach
to extract Help32.mdb and Energie2026.pdf, then mdbtools1.0.1:
mdb-export energie-2026.11-help.mdb help > help-export.csv
Neither installer nor proprietary code is executed. Historic help rows are
retained in the original but are never promoted to current acceptance.
"""
import csv
import hashlib
import json
import re
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'validation/penb/kcad-current-2026-10-21'


def extract():
    rows={r['HelpIndex']:r for r in csv.DictReader((BASE/'help-export.csv').open())}
    def text(id):
        return '\n'.join(v for k,v in rows[id].items() if k not in ['HelpIndex','HelpTitle','HelpOnly'] and v)
    source=hashlib.sha256((BASE/'energie-2026.11-help.mdb').read_bytes()).hexdigest()
    numbers=re.findall(r'jde o hodnotu (0,[0-9]+) W/\(m2K\) pro vodorovnou polohu, o hodnotu (0,[0-9]+) W/\(m2K\) pro sklon 45° a o hodnotu (0) W/\(m2K\)',text('1010'))
    if len(numbers)!=2:raise ValueError('Current correction source layout changed; review before extraction.')
    anchors=[]
    for declaration,values in zip(['vertical_double_glazing','vertical_triple_glazing'],numbers):
        for angle,value in zip([0,45,90],values):
            anchors.append(dict(id=declaration+'-'+str(angle),declaration=declaration,tilt_deg=angle,
                expected_delta_u_w_m2k=float(value.replace(',','.')),source_locator='HelpIndex1010, ČSN730540-2:2025 5.2.7 note2'))
    fractions={key:float(re.search(symbol+r' = (0,[0-9]+)',text(id)).group(1).replace(',','.'))
        for key,symbol,id in [('heating','fH,c','1020'),('cooling','fC,c','1021')]}
    data=dict(source_file='energie-2026.11-help.mdb',source_sha256=source,reviewed_on='2026-10-21',
        correction_anchors=anchors,hvac_default_fractions=fractions,
        selected_current_help_ids=['1010','1019','1020','1021','1024'],
        excluded_legacy_help_ids=[id for id in rows if 'ISO 13790' in text(id)],
        reference_kind='Published method parameters, not independently computed vendor annual energy outputs',
        full_case_validated=False,can_issue=False)
    (BASE/'current-parameters.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(dict(anchors=len(anchors),default_fractions=fractions,excluded_legacy_rows=len(data['excluded_legacy_help_ids']))))


if __name__=='__main__':extract()
