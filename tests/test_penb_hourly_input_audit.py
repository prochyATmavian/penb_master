"""Input-control independence and deliberate evidence-corruption checks."""
import ast
import copy
import gzip
import json
from pathlib import Path
from scripts import verify_penb_hourly_inputs as audit


def test_input_reviewer_does_not_import_solver_extractor_or_targets():
    tree=ast.parse(Path(audit.__file__).read_text())
    imported=[n.module for n in ast.walk(tree) if isinstance(n,ast.ImportFrom)]
    imported += [a.name for n in ast.walk(tree) if isinstance(n,ast.Import) for a in n.names]
    assert not any('backend' in n or 'extract' in n for n in imported if n)
    assert 'published-targets' not in Path(audit.__file__).read_text()


def test_review_rejects_changed_weather_schedule_and_capacity():
    case=json.loads(gzip.decompress((audit.DATA/'940-input.json.gz').read_bytes()))
    # Build a fake weather sheet only for testing the audit's failure detection;
    # the real audit reads the SHA-checked original XLS independently.
    weather=[]
    for h in case['hours']:
        row=[None]*14;row[1]=h['month'];row[5]=h['temperature_c']
        row[6:14]=[h['irradiation_w_m2'][p] for p in ('NV','EV','SV','WV','N45','S45','VOID','HOR')]
        weather.append(row)
    original=audit.check_case(case,'940',weather)
    assert original['passed'] and not original['whole_input_specification_accepted']
    changed=copy.deepcopy(case)
    changed['surfaces'][1]['capacity_j_m2k']*=2
    changed['hours'][744]['irradiation_w_m2']['SV']+=1
    changed['hours'][751]['heating_setpoint_c']=10
    result=audit.check_case(changed,'940',weather)
    assert not result['passed']
    assert not next(c['passed'] for c in result['scalar_checks'] if c['locator'].endswith('south-wall/capacity_j_m2k'))
    assert {r['metric'] for r in result['hourly_input_differences']}=={'irradiation/SV','heating_setpoint_c'}
