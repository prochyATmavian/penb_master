"""Separate the present ISO test specification from current EPB examples.

An example published in2026 is not automatically the same case prescribed by
the current2017 standard. This module reads inputs only, never expected loads.
It cannot accept a solver, replace targets or tune production parameters.
"""
import gzip
import hashlib
import json
from pathlib import Path
from .penb_input_equivalence import compare

DATA=Path(__file__).resolve().parents[1]/'validation/penb'

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def audit(*,normative=None):
    normative=Path(normative) if normative is not None else DATA/'iso52016-current-2026-10-26'
    examples=DATA/'epb-2026'
    source=json.loads((normative/'source.json').read_text())
    rows=[]
    for name,case_id in [('BEST600','600'),('BEST940','940')]:
        original=next(v for v in source['cases'] if v['id']==case_id)
        meta=json.loads((examples/(name+'-hourly.json')).read_text())
        a=normative/original['input_file'];b=examples/meta['input_file']
        for path,expected in [(a,original['input_sha256']),(b,meta['input_sha256'])]:
            if digest(path)!=expected:raise ValueError('Změněný zdrojový vstup nelze vydávat za audit ISO/EPB.')
        left=json.loads(gzip.decompress(a.read_bytes()));right=json.loads(gzip.decompress(b.read_bytes()))
        # Explicit names of exactly the same seven physical faces, not matching
        # by their resulting U, loads or capacity.
        aliases=dict(zip(['floor','south-wall','south-window','east-wall','west-wall','north-wall','roof'],
                         ['adiabatic floor','wall S','window S','wall E','wall W','wall N','flat roof']))
        result=compare(left,right,surface_aliases=aliases)
        rows.append(dict(case=case_id,normative_input_sha256=original['input_sha256'],
            example_input_sha256=meta['input_sha256'],example_source_url=meta['source_url'],
            example_member_sha256=meta['source_member_sha256'],**result))
    return dict(purpose='Input provenance check before numerical attribution',
        current_standard_catalogue='508210',current_example_edition='EPB3.00 /2026-02-16',
        cases=rows,any_identical_case=any(r['identical_physical_inputs'] for r in rows),
        expected_loads_read=False,originals_modified=False,
        source_conflict_is_not_proven_cause_of_all_discrepancies=True,
        source_mismatch_does_not_accept_normative_suite=True,
        cannot_resolve_by_copying_example_operands_or_outputs=True,
        can_issue=False)
